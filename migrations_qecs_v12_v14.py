"""QECS 2.0 数据库前向迁移扩展（接在 energy-ems v0.2.0 的 v11 之后：v12 ~ v14）。

重要对齐说明（已解决与 EMS 0.2.0 的版本冲突）：
- EMS 0.2.0 已使用 v11 建立 alert_rule / alert_state / api_token / retention_policy；
- 因此 QECS 扩展顺延为 v12（S7 与控制列 + point 表重建）、v13（control_command_log）、v14（qms_batch）；
- 需将 12 加入 `FK_OFF_MIGRATIONS = frozenset({7, 12})`，并同步更新 `_REBUILD_TABLES` 与 `_REBUILD_COLUMNS`。
"""
from __future__ import annotations

import sqlite3

QECS_FK_OFF_MIGRATIONS: frozenset[int] = frozenset({12})

_POINT_V12_DDL: str = """
CREATE TABLE {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    device_id INTEGER NOT NULL REFERENCES device(id),
    slave_id INTEGER NOT NULL DEFAULT 1,
    func_code INTEGER NOT NULL DEFAULT 3,
    reg_offset INTEGER NOT NULL,
    reg_count INTEGER NOT NULL DEFAULT 2,
    data_type TEXT NOT NULL,
    byte_order TEXT NOT NULL DEFAULT 'ABCD',
    scale REAL NOT NULL DEFAULT 1,
    offset_const REAL NOT NULL DEFAULT 0,
    min_val REAL,
    max_val REAL,
    unit TEXT,
    point_role TEXT NOT NULL DEFAULT 'energy',
    is_enabled INTEGER NOT NULL DEFAULT 1,
    is_demo INTEGER NOT NULL DEFAULT 0,
    remark TEXT,
    area_code TEXT NOT NULL DEFAULT 'DB',
    db_number INTEGER NOT NULL DEFAULT 0,
    bit_offset INTEGER NOT NULL DEFAULT 0,
    is_writable INTEGER NOT NULL DEFAULT 0,
    write_min_val REAL,
    write_max_val REAL,
    UNIQUE(device_id, slave_id, func_code, reg_offset, area_code, db_number, bit_offset)
)"""

_POINT_V12_COLS: tuple[str, ...] = (
    "id", "name", "device_id", "slave_id", "func_code", "reg_offset", "reg_count",
    "data_type", "byte_order", "scale", "offset_const", "min_val", "max_val", "unit",
    "point_role", "is_enabled", "is_demo", "remark",
    "area_code", "db_number", "bit_offset", "is_writable", "write_min_val", "write_max_val",
)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _add_column(conn: sqlite3.Connection, table: str, column: str, decl: str) -> None:
    if column not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def _v12_siemens_s7_and_control(conn: sqlite3.Connection) -> None:
    """v12：device/point 扩展西门子 S7 协议与可写控制字段，并重建 point 对齐新 UNIQUE 约束。"""
    _add_column(conn, "device", "s7_cpu_type", "TEXT NOT NULL DEFAULT 'S71200'")
    _add_column(conn, "device", "s7_rack", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "device", "s7_slot", "INTEGER NOT NULL DEFAULT 1")
    _add_column(conn, "device", "is_controllable", "INTEGER NOT NULL DEFAULT 0")

    _add_column(conn, "point", "area_code", "TEXT NOT NULL DEFAULT 'DB'")
    _add_column(conn, "point", "db_number", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "point", "bit_offset", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "point", "is_writable", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "point", "write_min_val", "REAL")
    _add_column(conn, "point", "write_max_val", "REAL")

    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='point'").fetchone()
    ddl_sql = str(row[0] or "") if row else ""
    if "bit_offset)" not in ddl_sql.replace(" ", ""):
        existing = _columns(conn, "point")
        cols = [c for c in _POINT_V12_COLS if c in existing]
        col_sql = ", ".join(cols)
        conn.execute("DROP TABLE IF EXISTS point_v12_rebuild")
        conn.execute(_POINT_V12_DDL.format(name="point_v12_rebuild"))
        conn.execute(f"INSERT INTO point_v12_rebuild ({col_sql}) SELECT {col_sql} FROM point")
        conn.execute("DROP TABLE point")
        conn.execute("ALTER TABLE point_v12_rebuild RENAME TO point")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_point_device ON point(device_id)")


def _v13_control_command_log(conn: sqlite3.Connection) -> None:
    """v13：新增设备远程控制指令审计表（告警直接复用 EMS 0.2.0 的 alert_rule / alert_state）。"""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS control_command_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cmd_uuid TEXT NOT NULL UNIQUE,
            device_id INTEGER NOT NULL REFERENCES device(id),
            point_id INTEGER NOT NULL REFERENCES point(id),
            operator TEXT NOT NULL,
            target_addr TEXT NOT NULL,
            write_value REAL NOT NULL,
            readback_value REAL,
            status TEXT NOT NULL DEFAULT 'PENDING'
                CHECK (status IN ('PENDING', 'SUCCESS', 'FAILED', 'TIMEOUT')),
            error_msg TEXT,
            issued_at INTEGER NOT NULL,
            verified_at INTEGER
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ctrl_log_ts ON control_command_log(issued_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ctrl_log_device ON control_command_log(device_id, issued_at)")


def _v14_qms_batch(conn: sqlite3.Connection) -> None:
    """v14：新增生产批次质量追溯表 qms_batch（按时间窗关联电表能耗与工艺曲线）。"""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS qms_batch (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            batch_no TEXT NOT NULL UNIQUE,
            product_code TEXT NOT NULL,
            node_id INTEGER NOT NULL REFERENCES node(id),
            meter_id INTEGER REFERENCES meter(id),
            plan_qty INTEGER NOT NULL DEFAULT 0,
            actual_qty INTEGER NOT NULL DEFAULT 0,
            defect_qty INTEGER NOT NULL DEFAULT 0,
            start_ts INTEGER NOT NULL,
            end_ts INTEGER,
            status TEXT NOT NULL DEFAULT 'RUNNING'
                CHECK (status IN ('RUNNING', 'COMPLETED', 'ABORTED')),
            remark TEXT
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_qms_batch_time ON qms_batch(start_ts, end_ts)")


QECS_MIGRATIONS = [
    (12, "QECS: device/point 扩展西门子 S7 与可写控制字段（含 point 唯一约束重建）", _v12_siemens_s7_and_control),
    (13, "QECS: 新增远程控制指令审计表 control_command_log", _v13_control_command_log),
    (14, "QECS: 新增生产批次质量追溯表 qms_batch", _v14_qms_batch),
]
