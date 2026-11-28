"""`scripts/clear_demo.py` 回归：dry-run 只统计不落删，正式执行只动 is_demo=1，且覆盖 QECS 2.0 全引用链。

为什么值得单独测：这脚本是运维在真实库里跑的「删除」脚本，一次误删就是现场数据
无法对账。历史上：
  · `_counts` 曾误用 DELETE 语句统计行数；
  · v11/v13/v14 新增 `alert_rule`、`alert_state`、`control_command_log`、`qms_batch` 后，
    手工 `_STEP_TEMPLATES` 未同步且 `scripts/*` 被 `.coveragerc` 排除，导致清理必然外键失败（P1-1）；
  · 用户在演示设备上创建的真实告警规则（`is_demo=0`）也会挡住删除（P1-2）。
"""
from __future__ import annotations

import csv
import time
from pathlib import Path

import db
import settings
from helpers import create_device, create_meter, create_node, create_point, link_point
from scripts import clear_demo
from simulator_s7_addon import ensure_s7_baseline

TABLES = ("node", "device", "point", "meter", "meter_point", "reading", "hourly", "daily")


def _counts() -> dict[str, int]:
    return {
        table: int(db.query_one(f"SELECT COUNT(*) AS c FROM {table}")["c"])
        for table in TABLES
    }


def _seed() -> tuple[int, int]:
    """建一条演示链路（is_demo=1）与一条真实链路，返回 (演示表, 真实表)。"""
    real_node = create_node("现场车间")
    real_device = create_device(host="192.0.2.10")
    real_point = create_point(real_device, name="1号总表-累计电量")
    real_meter = create_meter(real_node, name="1号总表")
    link_point(real_meter, real_point)
    db.execute(
        "INSERT INTO reading (point_id, ts, value, quality) VALUES (?,?,?,0)",
        (real_point, 1767225600, 100.0),
    )
    db.execute(
        "INSERT INTO hourly (meter_id, hour_start, energy_wh, sample_cnt) VALUES (?,?,?,12)",
        (real_meter, 1767225600, 1_000_000),
    )
    db.execute(
        "INSERT INTO daily (meter_id, day_start, energy_wh, is_final) VALUES (?,?,?,1)",
        (real_meter, 1767225600, 1_000_000),
    )

    demo_node = create_node("模拟-A栋")
    demo_device = create_device(name="模拟-A栋网关")
    demo_point = create_point(demo_device, name="模拟-A栋-01号电表-累计电量")
    demo_meter = create_meter(demo_node, name="模拟-A栋-01号电表")
    link_point(demo_meter, demo_point)
    for table in ("node", "device", "point", "meter"):
        db.execute(f"UPDATE {table} SET is_demo=1 WHERE id=?", (
            {"node": demo_node, "device": demo_device,
             "point": demo_point, "meter": demo_meter}[table],
        ))
    db.execute(
        "INSERT INTO reading (point_id, ts, value, quality) VALUES (?,?,?,0)",
        (demo_point, 1767225600, 200.0),
    )
    db.execute(
        "INSERT INTO hourly (meter_id, hour_start, energy_wh, sample_cnt) VALUES (?,?,?,12)",
        (demo_meter, 1767225600, 2_000_000),
    )
    db.execute(
        "INSERT INTO daily (meter_id, day_start, energy_wh, is_final) VALUES (?,?,?,1)",
        (demo_meter, 1767225600, 2_000_000),
    )
    return demo_meter, real_meter


def test_dry_run_reports_without_deleting(ready_db, capsys):
    """--dry-run 必须报出待删行数，且一行都不许少。"""
    # Arrange
    _seed()
    before = _counts()

    # Act
    exit_code = clear_demo.main(["--db", str(db.DB_PATH), "--dry-run"])
    output = capsys.readouterr().out

    # Assert
    assert exit_code == 0
    assert "将清理" in output and "meter 1 行" in output
    assert "未删除任何数据" in output
    assert _counts() == before, "dry-run 不允许改动任何表"


def test_clear_keeps_real_meter_and_its_history(ready_db):
    """正式执行：演示链路连历史一起删，真实表与其读数/日报一条不动，并写事件日志。"""
    # Arrange
    demo_meter, real_meter = _seed()

    # Act
    exit_code = clear_demo.main(["--db", str(db.DB_PATH)])
    assert exit_code == 0

    # Assert：真实数据完整
    assert db.query_one("SELECT id FROM meter WHERE id=?", (real_meter,)) is not None
    assert int(db.query_one(
        "SELECT COUNT(*) AS c FROM reading WHERE point_id IN "
        "(SELECT point_id FROM meter_point WHERE meter_id=?)", (real_meter,)
    )["c"]) >= 1
    assert int(db.query_one(
        "SELECT energy_wh FROM daily WHERE meter_id=?", (real_meter,)
    )["energy_wh"]) == 1_000_000

    # 演示数据连历史一起清掉
    assert db.query_one("SELECT id FROM meter WHERE id=?", (demo_meter,)) is None
    assert int(db.query_one("SELECT COUNT(*) AS c FROM meter WHERE is_demo=1")["c"]) == 0
    assert int(db.query_one("SELECT COUNT(*) AS c FROM point WHERE is_demo=1")["c"]) == 0
    assert int(db.query_one("SELECT COUNT(*) AS c FROM node WHERE is_demo=1")["c"]) == 0
    assert int(db.query_one(
        "SELECT COUNT(*) AS c FROM hourly WHERE meter_id=?", (demo_meter,)
    )["c"]) == 0

    # 留痕
    logged = db.query_one(
        "SELECT message FROM event_log WHERE code='DEMO_CLEARED' ORDER BY id DESC LIMIT 1"
    )
    assert logged is not None and "meter" in str(logged["message"])


def test_clear_with_nothing_to_do_is_noop(ready_db, capsys):
    """库里没有演示数据时正常退出，不写 DEMO_CLEARED（避免事件日志噪音）。"""
    # Arrange：只留真实链路
    node = create_node("现场车间")
    meter = create_meter(node, name="1号总表")
    assert meter > 0

    # Act
    exit_code = clear_demo.main(["--db", str(db.DB_PATH)])
    output = capsys.readouterr().out

    # Assert
    assert exit_code == 0
    assert "没有需要清理的演示数据" in output
    assert db.query_one("SELECT id FROM event_log WHERE code='DEMO_CLEARED'") is None


def test_missing_db_returns_exit_code_2(tmp_path, capsys):
    """数据库路径不存在时返回退出码 2，不自动建空库。"""
    missing = tmp_path / "no_such.db"
    assert clear_demo.main(["--db", str(missing)]) == 2
    assert "数据库不存在" in capsys.readouterr().out
    assert not missing.exists()


def test_clear_succeeds_with_s7_baseline_control_log_batch_and_alerts(ready_db, tmp_path, monkeypatch):
    """P1-1 回归：跑过 QECS 2.0 S7 演示基线 + 控制日志 + 演示告警规则/状态后仍能一次清干净。"""
    monkeypatch.setattr(settings, "LOG_DIR", tmp_path / "logs")
    demo_meter, real_meter = _seed()
    s7_ctx = ensure_s7_baseline()
    now = int(time.time())

    # 给演示 S7 设备写一条控制指令日志 + 演示告警规则与状态
    demo_dev = int(s7_ctx["inj_dev"])
    demo_pt = int(s7_ctx["points"]["inj_set_temp"])
    db.execute(
        "INSERT INTO control_command_log (cmd_uuid, device_id, point_id, operator, target_addr, "
        "write_value, status, issued_at) VALUES ('sim-ctrl-1',?,?,'admin','DB1.DBD8',185.0,'SUCCESS',?)",
        (demo_dev, demo_pt, now - 300),
    )
    demo_rule = int(db.execute(
        "INSERT INTO alert_rule (rule_type, name, meter_id, is_demo, created_at, updated_at) "
        "VALUES ('power_anomaly','模拟电表异常',?,1,?,?)",
        (demo_meter, now, now),
    ))
    db.execute(
        "INSERT INTO alert_state (rule_id, target_key, state, updated_at) VALUES (?,'m:demo','firing',?)",
        (demo_rule, now),
    )

    # 同时造真实批次与真实控制日志，确认绝不误伤
    real_node = int(db.query_one("SELECT node_id FROM meter WHERE id=?", (real_meter,))["node_id"])
    real_pt = int(db.query_one("SELECT point_id FROM meter_point WHERE meter_id=?", (real_meter,))["point_id"])
    real_dev = int(db.query_one("SELECT device_id FROM point WHERE id=?", (real_pt,))["device_id"])
    db.execute(
        "INSERT INTO control_command_log (cmd_uuid, device_id, point_id, operator, target_addr, "
        "write_value, status, issued_at) VALUES ('real-ctrl-1',?,?,'admin','40001',1.0,'SUCCESS',?)",
        (real_dev, real_pt, now - 100),
    )
    db.execute(
        "INSERT INTO qms_batch (batch_no, product_code, node_id, meter_id, start_ts, status) "
        "VALUES ('REAL-B01','PROD-A',?,?,?,'RUNNING')",
        (real_node, real_meter, now - 100),
    )

    # dry-run 不改库
    assert clear_demo.main(["--db", str(db.DB_PATH), "--dry-run"]) == 0
    assert db.query_one("SELECT id FROM qms_batch WHERE batch_no='DEMO-B2026-01'") is not None

    # 正式清理
    assert clear_demo.main(["--db", str(db.DB_PATH)]) == 0

    for tbl in ("node", "device", "point", "meter", "alert_rule"):
        assert int(db.query_one(f"SELECT COUNT(*) AS c FROM {tbl} WHERE is_demo=1")["c"]) == 0, tbl
    assert db.query_one("SELECT id FROM qms_batch WHERE batch_no='DEMO-B2026-01'") is None
    assert db.query_one("SELECT id FROM control_command_log WHERE cmd_uuid='sim-ctrl-1'") is None
    assert db.query_one("SELECT 1 FROM alert_state WHERE rule_id=?", (demo_rule,)) is None

    # 真实链路（含真实批次与真实控制日志）分毫无损
    assert db.query_one("SELECT id FROM qms_batch WHERE batch_no='REAL-B01'") is not None
    assert db.query_one("SELECT id FROM control_command_log WHERE cmd_uuid='real-ctrl-1'") is not None
    assert db.get_conn().execute("PRAGMA foreign_key_check").fetchall() == []


def test_clear_handles_user_rules_on_demo_device_both_downgrade_and_dedup(
    ready_db, tmp_path, monkeypatch
):
    """P1-2 回归：用户手建规则（is_demo=0）指向演示实体时，无冲突降级保留、有冲突归档去重。"""
    archive_dir = tmp_path / "logs" / "archive"
    monkeypatch.setattr(settings, "LOG_DIR", tmp_path / "logs")
    demo_meter, _real_meter = _seed()
    demo_dev = int(db.query_one("SELECT id FROM device WHERE is_demo=1 LIMIT 1")["id"])
    now = int(time.time())

    # 规则 1：无同类全局规则 -> 应降级保留
    keep_rule = int(db.execute(
        "INSERT INTO alert_rule (rule_type, name, meter_id, is_demo, created_at, updated_at) "
        "VALUES ('power_anomaly','用户手配-功率告警',?,0,?,?)",
        (demo_meter, now, now),
    ))
    # 规则 2：库里已有同类全局规则 -> 应归档到 alert_rule_dedup_*.csv 后删除
    global_rule = int(db.execute(
        "INSERT INTO alert_rule (rule_type, name, is_demo, created_at, updated_at) "
        "VALUES ('device_offline','既有全局离线告警',0,?,?)",
        (now, now),
    ))
    dedup_rule = int(db.execute(
        "INSERT INTO alert_rule (rule_type, name, device_id, is_demo, created_at, updated_at) "
        "VALUES ('device_offline','演示网关离线告警',?,0,?,?)",
        (demo_dev, now, now),
    ))

    assert clear_demo.main(["--db", str(db.DB_PATH)]) == 0

    kept = db.query_one("SELECT * FROM alert_rule WHERE id=?", (keep_rule,))
    assert kept is not None and kept["meter_id"] is None
    assert db.query_one("SELECT id FROM alert_rule WHERE id=?", (global_rule,)) is not None
    assert db.query_one("SELECT id FROM alert_rule WHERE id=?", (dedup_rule,)) is None

    archives = list(archive_dir.glob("alert_rule_dedup_*.csv"))
    assert len(archives) == 1
    with archives[0].open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1 and int(rows[0]["id"]) == dedup_rule
    assert db.get_conn().execute("PRAGMA foreign_key_check").fetchall() == []
