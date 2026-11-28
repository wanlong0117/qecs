"""B1 单一事实源回归测试：外键自动推导、SAVEPOINT 迭代清理、悬空规则降级/去重归档、CI 守卫。

覆盖目标：
  · B1-1：`fk_graph.referrers` / `self_refs` 从 `PRAGMA foreign_key_list` 自动推导的依赖图
          与评审报告附录 B 完全一致；
  · B1-2：`purge()` 在单事务 SAVEPOINT 内迭代清理从属表 + 自底向上删实体，遇阻原子回滚；
  · B1-3：`downgrade_dangling_alert_rules()` 无冲突时置 NULL 降级保留，与既有全局规则冲突时
          先归档 `alert_rule_dedup_*.csv` 再删除并写明 `alert_state` CASCADE 后果；
  · B1-4：新加外键表未登记 `_REF_RULES` 时，`ConfigService._check_alert_refs` 自动兜底拦截；
  · B1-5：全库外键必须 100% 在 `_REF_RULES` 或 `CLEANUP_RULES` 有明确删除策略，且无过期陈旧规则。
"""
from __future__ import annotations

import csv
import sqlite3
import time
from pathlib import Path

import httpx
import pytest

import api_config
import db
import fk_graph
import main
import settings
from api_config import ConfigService, _REF_RULES
from helpers import create_device, create_meter, create_node, create_point, link_point, run

PASSWORD = "ems2026"

# 若未来确有「不经由配置删除、也不需连带清理」的外键，必须显式登记 `(表, 列): 原因`。
ALLOWED_UNHANDLED: dict[tuple[str, str], str] = {}


@pytest.fixture
def archive_root(tmp_path, monkeypatch) -> Path:
    root: Path = tmp_path / "logs"
    monkeypatch.setattr(settings, "LOG_DIR", root)
    return root / "archive"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://qecs")


async def _login(client: httpx.AsyncClient) -> None:
    resp = await client.post("/api/login", json={"password": PASSWORD})
    assert resp.status_code == 200, resp.text


def _find_missing_fks(
    conn: sqlite3.Connection,
    ref_rules: dict[str, tuple[api_config.RefRule, ...]],
    cleanup_rules: dict[str, tuple[tuple[str, str], ...]],
) -> list[str]:
    known: set[tuple[str, str, str]] = {
        (rule.table, rule.column, parent)
        for parent, rules in ref_rules.items()
        for rule in rules
    }
    for parent, pairs in cleanup_rules.items():
        known |= {(tbl, col, parent) for tbl, col in pairs}

    missing: list[str] = []
    for (table,) in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ):
        for fk in conn.execute(f"PRAGMA foreign_key_list({table})").fetchall():
            parent, column, on_delete = str(fk[2]), str(fk[3]), str(fk[6] or "").upper()
            if on_delete == "CASCADE":
                continue
            if (table, column) in ALLOWED_UNHANDLED:
                continue
            if (table, column, parent) not in known:
                missing.append(f"{table}.{column} -> {parent}")
    return missing


# ---------------------------------------------------------------- B1-1 外键图推导


def test_fk_graph_matches_schema_truth(ready_db):
    """自动推导的外键 + 孤儿表依赖图必须与评审报告附录 B 完全一致。"""
    conn = db.get_conn()
    expected: dict[str, set[tuple[str, str]]] = {
        "node": {("device", "node_id"), ("meter", "node_id"), ("qms_batch", "node_id")},
        "device": {
            ("point", "device_id"),
            ("alert_rule", "device_id"),
            ("control_command_log", "device_id"),
        },
        "point": {
            ("meter_point", "point_id"),
            ("manual_reading", "point_id"),
            ("reading", "point_id"),
            ("reading_latest", "point_id"),
            ("alert_rule", "point_id"),
            ("control_command_log", "point_id"),
        },
        "meter": {
            ("meter_point", "meter_id"),
            ("hourly", "meter_id"),
            ("daily", "meter_id"),
            ("alert_rule", "meter_id"),
            ("qms_batch", "meter_id"),
        },
        "energy_category": {("meter", "category_id")},
        "alert_rule": {("alert_state", "rule_id")},
    }
    for table, want in expected.items():
        got = {(child, col) for child, col, _ in fk_graph.referrers(conn, table)}
        assert got == want, f"{table} 引用图不符：实际 {got} != 期望 {want}"

    assert [(t, c) for t, c, _ in fk_graph.self_refs(conn, "node")] == [("node", "parent_id")]


# ---------------------------------------------------------------- B1-5 CI 覆盖守卫


def test_every_fk_has_delete_strategy(ready_db):
    """任何非 CASCADE 外键都必须在 `_REF_RULES` 或 `CLEANUP_RULES` 里有交代；漏一条即红。"""
    conn = db.get_conn()
    missing = _find_missing_fks(conn, _REF_RULES, ConfigService.CLEANUP_RULES)
    assert not missing, "以下外键没有删除策略：" + ", ".join(missing)

    # 反向自检：模拟有人漏掉一条规则时，守卫必须真的报红
    trimmed = dict(_REF_RULES)
    trimmed["device"] = tuple(r for r in _REF_RULES["device"] if r.table != "control_command_log")
    simulated = _find_missing_fks(conn, trimmed, ConfigService.CLEANUP_RULES)
    assert simulated == ["control_command_log.device_id -> device"]


def test_rules_have_no_stale_tables_or_columns(ready_db):
    """反向检查：`_REF_RULES` 与 `CLEANUP_RULES` 里不得残留已删除的表、列或错误的标签列。"""
    conn = db.get_conn()
    ConfigService.validate_cleanup_rules(conn)

    for parent, rules in _REF_RULES.items():
        live_pairs = {
            (tbl, col) for tbl, col, _ in fk_graph.fk_referrers(conn, parent, include_self=True)
        }
        for rule in rules:
            assert (rule.table, rule.column) in live_pairs, (
                f"_REF_RULES[{parent!r}] 登记了不存在的外键 {rule.table}.{rule.column}"
            )
            cols = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({rule.table})").fetchall()}
            assert rule.column in cols
            if rule.label is not None:
                assert rule.label in cols, f"{rule.table} 不存在标签列 {rule.label!r}"


# ---------------------------------------------------------------- B1-4 未登记外键自动兜底


def test_unregistered_fk_falls_back_to_generic_blocker(ready_db):
    """新增外键表但尚未加进 `_REF_RULES` 时，`_check_alert_refs` 仍能靠 PRAGMA 自动拦截。"""
    device = create_device()
    conn = db.get_conn()
    conn.execute(
        "CREATE TABLE temp_maint_ticket ("
        "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "  device_id INTEGER NOT NULL REFERENCES device(id)"
        ")"
    )
    conn.execute("INSERT INTO temp_maint_ticket (device_id) VALUES (?),(?)", (device, device))
    conn.commit()

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            resp = await client.delete(f"/api/config/device/{device}")
            assert resp.status_code == 409, resp.text
            body = resp.json()
            assert "temp_maint_ticket.device_id" in body["error"]
            blocker = next(b for b in body["data"]["blockers"] if b["table"] == "temp_maint_ticket")
            assert blocker["count"] == 2

    run(scenario())


# ---------------------------------------------------------------- B1-2 / B1-3 purge 与降级


def _seed_full_demo_graph() -> dict[str, list[int]]:
    """构造覆盖全部 14 张关联表的演示实体链（含父子节点、告警状态、控制记录、批次、读数）。"""
    now = int(time.time())
    parent_node = create_node("模拟-总厂")
    child_node = create_node("模拟-1车间", parent_id=parent_node)
    device = create_device(name="模拟-网关")
    db.execute("UPDATE device SET node_id=? WHERE id=?", (child_node, device))
    point = create_point(device, name="模拟-电量点")
    meter = create_meter(child_node, name="模拟-总表")
    link_point(meter, point)

    for tbl, ids in (("node", (parent_node, child_node)), ("device", (device,)),
                     ("point", (point,)), ("meter", (meter,))):
        for item_id in ids:
            db.execute(f"UPDATE {tbl} SET is_demo=1 WHERE id=?", (item_id,))

    db.execute(
        "INSERT INTO manual_reading (point_id, ts, value, operator) VALUES (?,?,12.5,'op')",
        (point, now),
    )
    db.execute("INSERT INTO reading (point_id, ts, value, quality) VALUES (?,?,12.5,0)", (point, now))
    db.execute(
        "INSERT INTO reading_latest (point_id, ts, value, quality) VALUES (?,?,12.5,0)",
        (point, now),
    )
    db.execute(
        "INSERT INTO hourly (meter_id, hour_start, energy_wh, sample_cnt) VALUES (?,?,1000,6)",
        (meter, 1767225600),
    )
    db.execute(
        "INSERT INTO daily (meter_id, day_start, energy_wh, is_final) VALUES (?,?,24000,1)",
        (meter, 1767225600),
    )
    db.execute(
        "INSERT INTO control_command_log (cmd_uuid, device_id, point_id, operator, target_addr, "
        "write_value, status, issued_at) VALUES ('demo-cmd-1',?,?,'admin','DB1.DBD0',1.0,'SUCCESS',?)",
        (device, point, now - 600),
    )
    db.execute(
        "INSERT INTO qms_batch (batch_no, product_code, node_id, meter_id, start_ts, status) "
        "VALUES ('DEMO-B01','P1',?,?,?,'RUNNING')",
        (child_node, meter, now - 600),
    )
    rule_id = int(db.execute(
        "INSERT INTO alert_rule (rule_type, name, meter_id, is_demo, created_at, updated_at) "
        "VALUES ('power_anomaly','模拟功率告警',?,1,?,?)",
        (meter, now, now),
    ))
    db.execute(
        "INSERT INTO alert_state (rule_id, target_key, state, updated_at) VALUES (?,'m:1','firing',?)",
        (rule_id, now),
    )
    return {
        "node": [parent_node, child_node],
        "device": [device],
        "point": [point],
        "meter": [meter],
    }


def test_purge_scenario_a_cleans_all_14_tables(ready_db):
    """场景 A：引用链全为演示数据时，单事务清空全部从属表与实体表，外键校验干净。"""
    entity_ids = _seed_full_demo_graph()
    planned = fk_graph.plan_purge(db.get_conn(), entity_ids)
    assert planned["alert_rule"] == 1 and planned["alert_state"] == 1
    assert planned["control_command_log"] == 1 and planned["qms_batch"] == 1

    with db.transaction() as conn:
        fk_graph.downgrade_dangling_alert_rules(conn, entity_ids)
        stats = fk_graph.purge(conn, entity_ids)

    assert stats["node"] == 2 and stats["device"] == 1
    assert stats["point"] == 1 and stats["meter"] == 1
    for table in (
        "node", "device", "point", "meter", "meter_point", "manual_reading",
        "reading", "reading_latest", "hourly", "daily",
        "control_command_log", "qms_batch", "alert_rule", "alert_state",
    ):
        assert int(db.query_one(f"SELECT COUNT(*) AS c FROM {table}")["c"]) == 0, table
    assert db.get_conn().execute("PRAGMA foreign_key_check").fetchall() == []


def test_purge_scenario_b_downgrades_user_rule_to_global(ready_db, archive_root):
    """场景 B（无冲突）：用户给演示设备手配的规则（is_demo=0）降级为全局规则，规则与状态均保留。"""
    entity_ids = _seed_full_demo_graph()
    now = int(time.time())
    demo_dev = entity_ids["device"][0]
    user_rule = int(db.execute(
        "INSERT INTO alert_rule (rule_type, name, device_id, is_demo, created_at, updated_at) "
        "VALUES ('device_offline','用户手配-离线告警',?,0,?,?)",
        (demo_dev, now, now),
    ))
    db.execute(
        "INSERT INTO alert_state (rule_id, target_key, state, updated_at) VALUES (?,'d:1','normal',?)",
        (user_rule, now),
    )

    with db.transaction() as conn:
        dg = fk_graph.downgrade_dangling_alert_rules(conn, entity_ids)
        fk_graph.purge(conn, entity_ids)

    assert dg == {"downgraded": 1, "dedup_deleted": 0, "cascaded_states": 0, "archive": None}
    kept = db.query_one("SELECT * FROM alert_rule WHERE id=?", (user_rule,))
    assert kept is not None and kept["name"] == "用户手配-离线告警"
    assert kept["device_id"] is None and kept["meter_id"] is None and kept["point_id"] is None
    assert db.query_one("SELECT 1 FROM alert_state WHERE rule_id=?", (user_rule,)) is not None
    assert db.get_conn().execute("PRAGMA foreign_key_check").fetchall() == []


def test_purge_scenario_b_dedups_and_archives_when_global_rule_already_exists(ready_db, archive_root):
    """场景 B（撞唯一索引）：库里已有同 rule_type 全局规则时，归档至 alert_rule_dedup_*.csv 后删除。"""
    entity_ids = _seed_full_demo_graph()
    now = int(time.time())
    demo_dev = entity_ids["device"][0]

    global_rule = int(db.execute(
        "INSERT INTO alert_rule (rule_type, name, device_id, meter_id, point_id, is_demo, "
        "created_at, updated_at) VALUES ('device_offline','全局设备离线',NULL,NULL,NULL,0,?,?)",
        (now, now),
    ))
    dup_user_rule = int(db.execute(
        "INSERT INTO alert_rule (rule_type, name, device_id, is_demo, created_at, updated_at) "
        "VALUES ('device_offline','演示设备-离线重复规则',?,0,?,?)",
        (demo_dev, now, now),
    ))
    db.execute(
        "INSERT INTO alert_state (rule_id, target_key, state, updated_at) "
        "VALUES (?,'d:demo','firing',?)",
        (dup_user_rule, now),
    )

    with db.transaction() as conn:
        dg = fk_graph.downgrade_dangling_alert_rules(conn, entity_ids)
        fk_graph.purge(conn, entity_ids)

    assert dg["downgraded"] == 0
    assert dg["dedup_deleted"] == 1
    assert dg["cascaded_states"] == 1
    assert dg["archive"] is not None

    csv_path = Path(dg["archive"])
    assert csv_path.exists() and csv_path.parent == archive_root
    assert csv_path.name.startswith("alert_rule_dedup_") and csv_path.name.endswith(".csv")
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1 and int(rows[0]["id"]) == dup_user_rule
    assert rows[0]["name"] == "演示设备-离线重复规则"
    assert rows[0]["meter_id"] == "" and rows[0]["point_id"] == ""

    # 原有全局规则完好，重复规则及其 alert_state 已清，演示实体全部清空，外键无违规
    assert db.query_one("SELECT id FROM alert_rule WHERE id=?", (global_rule,)) is not None
    assert db.query_one("SELECT id FROM alert_rule WHERE id=?", (dup_user_rule,)) is None
    assert db.query_one("SELECT 1 FROM alert_state WHERE rule_id=?", (dup_user_rule,)) is None
    for tbl in ("node", "device", "point", "meter"):
        assert int(db.query_one(f"SELECT COUNT(*) AS c FROM {tbl}")["c"]) == 0
    note = db.query_one(
        "SELECT message FROM event_log WHERE code='ALERT_RULE_DEDUP_ARCHIVED' ORDER BY id DESC LIMIT 1"
    )
    assert note is not None
    assert "ON DELETE CASCADE" in str(note["message"]) and "alert_state" in str(note["message"])
    assert db.get_conn().execute("PRAGMA foreign_key_check").fetchall() == []


def test_purge_rolls_back_atomically_when_blocked(ready_db):
    """SAVEPOINT 原子性：若某实体仍被未纳入清理集合的真实记录引用，不得出现「删一半」。

    同时校验阻塞异常是可读的 ReferenceBlocked（而不是裸 IntegrityError）：
    它必须带 blockers 明细，且仍是 ValueError 子类（老调用点按 400 处理不会退化成 500）。
    """
    entity_ids = _seed_full_demo_graph()
    # 在演示节点下挂一个未纳入清理名单的真实子节点 -> 删到最后一步 node 时必然触发 FK 失败
    real_child = create_node("现场真实子车间", parent_id=entity_ids["node"][0])
    assert real_child > 0

    tracked = ("node", "device", "point", "meter", "reading", "hourly", "daily", "qms_batch")
    before = {t: int(db.query_one(f"SELECT COUNT(*) AS c FROM {t}")["c"]) for t in tracked}

    # 直接在裸连接上调用 purge()（不靠外层 db.transaction），也必须靠内部 SAVEPOINT 完整回滚
    raw_conn = sqlite3.connect(db.DB_PATH)
    try:
        with pytest.raises(fk_graph.ReferenceBlocked) as excinfo:
            fk_graph.purge(raw_conn, entity_ids)
    finally:
        raw_conn.close()

    blocked = excinfo.value
    assert isinstance(blocked, ValueError), "必须仍是 ValueError 子类，避免老调用点退化成 500"
    assert blocked.blockers, "阻塞异常必须带结构化明细"
    assert any(b["table"] == "node" for b in blocked.blockers), "应指出是 node 上的子节点挡着"
    assert "现场真实子车间" in str(blocked), "文案里要能看见具体是哪条记录"

    after = {t: int(db.query_one(f"SELECT COUNT(*) AS c FROM {t}")["c"]) for t in tracked}
    assert after == before, f"purge 失败后发生半删：{before} -> {after}"
