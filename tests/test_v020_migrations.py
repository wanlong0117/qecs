"""v0.2.0 批次 1 · schema v11 迁移。

重点锁三件事：
  1. 全新库上迁移 11 必须是 **no-op 而不是报错**（schema.sql 已建好 4 张表）；
  2. v10 旧库升级只新增 4 张表，既有 13 张表的数据一行不少；
  3. **迁移中途失败必须整体回滚**、版本号不落库。这一条专门锁 executescript 的坑：
     executescript 执行前会隐式 COMMIT 掉 BEGIN IMMEDIATE，失败时 rollback 会抛
     "cannot rollback - no transaction is active"，半建的表留在库里。
"""
from __future__ import annotations

import sqlite3

import pytest

import db
import migrations
from helpers import add_reading, create_device, create_point

V11_TABLES: tuple[str, ...] = ("alert_rule", "alert_state", "api_token", "retention_policy")
V11_INDEXES: tuple[str, ...] = (
    "uq_alert_rule_target",
    "idx_alert_rule_enabled",
    "idx_alert_state_state",
    "idx_api_token_revoked",
)


def _downgrade_to_v10() -> None:
    """把 isolated_db 退化成 v10 形态：删掉 4 张表与索引、抹掉 version=11 的记录。

    用「删掉再让迁移重建」而不是「造一个 v10 库文件」，是因为 init_db() 会先跑
    schema.sql（它已经把 4 张表建好了），那样迁移 11 永远是新库上的 no-op，
    测不到「v10 旧库 -> v11」这条路径。
    """
    for table in ("alert_state", "alert_rule", "api_token", "retention_policy"):
        db.execute(f"DROP TABLE IF EXISTS {table}")
    db.execute("DELETE FROM schema_version WHERE version >= 11")


def _table_names() -> set[str]:
    rows = db.query(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )
    return {str(row["name"]) for row in rows}


def _index_names() -> set[str]:
    rows = db.query("SELECT name FROM sqlite_master WHERE type='index'")
    return {str(row["name"]) for row in rows}


def _columns(conn: sqlite3.Connection, table: str) -> list[tuple[str, str, int]]:
    """(列名, 类型, notnull)：用于比对 schema.sql 与迁移 DDL 是否漂移。"""
    return [
        (str(row[1]), str(row[2]), int(row[3]))
        for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    ]


def test_fresh_database_reaches_latest_with_v11_four_tables(isolated_db):
    """全新库：init_db 两次幂等，v11 的 4 表 + 4 索引齐备，版本到最新（QECS 2.0 起为 14）。"""
    db.init_db()
    db.init_db()
    assert migrations.current_version(db.get_conn()) == migrations.SCHEMA_VERSION
    # 显式钉住版本号：上面那条只证明「跑到了自己声称的最新」，
    # 这条证明「最新就是 18」。加版本时它会有意地红一次，那是有用的摩擦。
    assert migrations.SCHEMA_VERSION == 18
    assert set(V11_TABLES) <= _table_names()
    assert set(V11_INDEXES) <= _index_names()
    # 幂等：重复 init 不会重复登记版本
    assert int(
        db.query_one(
            "SELECT COUNT(*) AS c FROM schema_version WHERE version=?",
            (migrations.SCHEMA_VERSION,),
        )["c"]
    ) == 1


def test_migration_11_is_noop_on_fresh_database_and_records_version(isolated_db):
    """新库上重跑最新那条迁移是 no-op：删掉它的版本记录再跑，表已存在也不报错。

    ⚠️ 这里删的是**最新**版本（v14），不是 v11。原因：
    `apply_migrations` 的判据是 `version <= current_version(conn)`，而
    `current_version` 取的是 `MAX(version)`。所以删掉中间某条（例如 v11）时，
    MAX 仍是 14，那条**不会被重跑**——这是既有设计，不是本次合并引入的。
    要验「重跑安全」，必须删当前最高的那一条。
    """
    latest: int = migrations.SCHEMA_VERSION
    db.execute("DELETE FROM schema_version WHERE version=?", (latest,))
    assert migrations.current_version(db.get_conn()) == latest - 1
    applied: int = migrations.apply_migrations(db.get_conn())
    assert applied == 1, f"只该补跑最新那一条，实际 {applied} 条"
    assert migrations.current_version(db.get_conn()) == latest
    assert set(V11_TABLES) <= _table_names()


def test_apply_migrations_is_idempotent(isolated_db):
    """第二次 apply_migrations 返回 0 条，无异常（apply_migrations 按版本短路）。"""
    assert migrations.apply_migrations(db.get_conn()) == 0
    assert migrations.apply_migrations(db.get_conn()) == 0


def test_v10_database_upgrades_and_keeps_existing_data(isolated_db):
    """v10 旧库 -> v11：只新增 4 张表，既有 13 张表的数据一行不少。

    ⚠️ 本用例是「先建 v11 再 DROP 退化」，既有 13 张表仍出自**当前** schema.sql，
    所以 **v2~v10 那条迁移链根本没有跑**，抓不到 v7 AUTOINCREMENT 重建丢列这类问题。
    真正覆盖整条链的是 `tests/test_v020_batch1_qa.py`（用 git 历史里的 schema.sql
    建真旧库，断言 applied=11、逐表行数与抽样值一致）——那边是守卫，这边是快检。
    """
    device_id: int = create_device()
    point_id: int = create_point(device_id)
    add_reading(point_id, 1767225600, 100.0)
    node_id: int = db.execute("INSERT INTO node (name) VALUES ('A栋')")
    db.execute(
        "INSERT INTO meter (name, node_id, category_id) VALUES ('1号表', ?, 1)", (node_id,)
    )
    db.log_event("info", "api", "SMOKE", "迁移前的审计行")
    baseline: dict[str, int] = {
        "reading": int(db.query_one("SELECT COUNT(*) AS c FROM reading")["c"]),
        "node": int(db.query_one("SELECT COUNT(*) AS c FROM node")["c"]),
        "meter": int(db.query_one("SELECT COUNT(*) AS c FROM meter")["c"]),
        "event_log": int(db.query_one("SELECT COUNT(*) AS c FROM event_log")["c"]),
    }

    _downgrade_to_v10()
    assert migrations.current_version(db.get_conn()) == 10
    assert not (set(V11_TABLES) & _table_names())

    # v10 → 最新：会依次补跑 v11~v14 四条（QECS 2.0 起迁移链到 14）。
    assert migrations.apply_migrations(db.get_conn()) == migrations.SCHEMA_VERSION - 10

    assert migrations.current_version(db.get_conn()) == migrations.SCHEMA_VERSION
    assert set(V11_TABLES) <= _table_names()
    assert set(V11_INDEXES) <= _index_names()
    for table, count in baseline.items():
        assert int(db.query_one(f"SELECT COUNT(*) AS c FROM {table}")["c"]) >= count
    assert db.query_one("SELECT COUNT(*) AS c FROM reading")["c"] == baseline["reading"]


def test_v11_ddl_matches_schema_sql_columns(isolated_db):
    """迁移 DDL 与 schema.sql 必须给出同一组列，否则新装库与升级库会悄悄分叉。"""
    fresh: dict[str, list[tuple[str, str, int]]] = {
        table: _columns(db.get_conn(), table) for table in V11_TABLES
    }

    conn: sqlite3.Connection = sqlite3.connect(":memory:")
    try:
        # 依赖 device/meter/point 的外键目标，先建最小骨架
        conn.execute("CREATE TABLE device (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE meter (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE point (id INTEGER PRIMARY KEY)")
        for statement in migrations._V11_DDL:
            conn.execute(statement)
        for table in V11_TABLES:
            assert _columns(conn, table) == fresh[table], f"{table} 的列在两侧不一致"
    finally:
        conn.close()


def test_migration_failure_rolls_back_whole_v11(isolated_db, monkeypatch):
    """中途失败：4 张表一张都不存在、版本仍为 10、异常向上抛。

    第 3 条 DDL（idx_alert_rule_enabled）注入非法 SQL —— 前两条（建 alert_rule 与
    唯一索引）已经执行，只有真的在同一个事务里才会被一起回滚。
    """
    _downgrade_to_v10()
    broken: tuple[str, ...] = (
        migrations._V11_DDL[0],
        migrations._V11_DDL[1],
        "CREATE INDEX IF NOT EXISTS idx_alert_rule_enabled ON alert_rule(no_such_column)",
        *migrations._V11_DDL[3:],
    )
    monkeypatch.setattr(migrations, "_V11_DDL", broken)

    with pytest.raises(sqlite3.Error):
        migrations.apply_migrations(db.get_conn())

    assert migrations.current_version(db.get_conn()) == 10, "失败的迁移绝不能留下版本记录"
    assert not (set(V11_TABLES) & _table_names()), "4 张表必须整体回滚，一张都不许留"
    assert not (set(V11_INDEXES) & _index_names())


def test_migration_failure_does_not_break_next_attempt(isolated_db, monkeypatch):
    """失败后重试能成功：回滚干净，没有残留的表挡住 IF NOT EXISTS 之外的东西。"""
    _downgrade_to_v10()
    original = migrations._V11_DDL
    monkeypatch.setattr(migrations, "_V11_DDL", (*original[:2], "CREATE TABLE ("))
    with pytest.raises(sqlite3.Error):
        migrations.apply_migrations(db.get_conn())

    monkeypatch.setattr(migrations, "_V11_DDL", original)
    # 失败那轮整体回滚，所以重试时 v11~v14 全部仍未应用。
    assert migrations.apply_migrations(db.get_conn()) == migrations.SCHEMA_VERSION - 10
    assert migrations.current_version(db.get_conn()) == migrations.SCHEMA_VERSION
    assert set(V11_TABLES) <= _table_names()


def test_v11_is_not_in_fk_off_migrations():
    """迁移 11 只建新表、不重建既有表，不需要关闭外键。

    盲目把新迁移塞进 FK_OFF_MIGRATIONS 会让外键在整个迁移期间失效，
    多语句写入的约束校验静默跳过——这类"顺手加一行"最难查。
    """
    assert 11 not in migrations.FK_OFF_MIGRATIONS


def test_alert_state_cascades_when_rule_deleted(isolated_db):
    """规则删除级联删状态（ON DELETE CASCADE）：告警引擎与配置 API 都依赖这条。"""
    rule_id: int = db.execute(
        "INSERT INTO alert_rule (rule_type, name, created_at, updated_at) "
        "VALUES ('device_offline', '网关断线', 0, 0)"
    )
    db.execute(
        "INSERT INTO alert_state (rule_id, target_key, updated_at) VALUES (?, 'device:1', 0)",
        (rule_id,),
    )
    db.execute("DELETE FROM alert_rule WHERE id=?", (rule_id,))
    assert int(db.query_one("SELECT COUNT(*) AS c FROM alert_state")["c"]) == 0


def test_unique_rule_target_folds_null_targets(isolated_db):
    """表达式唯一索引把 NULL 折叠成 0：全局规则无法重复插入。"""
    db.execute(
        "INSERT INTO alert_rule (rule_type, name, created_at, updated_at) "
        "VALUES ('settle_missing', '日结缺失', 0, 0)"
    )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO alert_rule (rule_type, name, created_at, updated_at) "
            "VALUES ('settle_missing', '日结缺失-重复', 0, 0)"
        )


def test_retention_policy_single_row_constraint(isolated_db):
    """retention_policy 只允许 id=1 一行（单行表约束）。"""
    db.execute("INSERT INTO retention_policy (id) VALUES (1)")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO retention_policy (id) VALUES (2)")


def test_severity_check_constraint(isolated_db):
    """severity 只允许 info/warn/error：写错级别应该在写库时就炸，而不是发不出通知才发现。"""
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO alert_rule (rule_type, name, severity, created_at, updated_at) "
            "VALUES ('device_offline', '坏级别', 'fatal', 0, 0)"
        )
