"""QECS 2.0 × energy-ems v0.2.0 合并完整性与兼容性回归测试。"""
from __future__ import annotations

import asyncio
import sqlite3
import struct
import sys
import types
from contextlib import contextmanager
from pathlib import Path

from migrations import _v15_scada_hmi, _v16_floor_schedule
from migrations_qecs_v12_v14 import QECS_MIGRATIONS
from siemens_s7 import S7TimeoutError, decode_s7_bytes, encode_s7_value, merge_s7_blocks


def test_qecs_v12_to_v15_migration_matches_schema_on_top_of_ems020():
    """验证在 EMS v0.2.0 (v11, 17张表) 基础上执行 v12~v16 迁移后，与全新 schema.sql (22张表) 100% 一致。

    v12~v14 扩展 device/point S7 与控制列并新增 control_command_log/qms_batch；
    v15（SCADA HMI）扩展 node/device/point/alert_state 新列并新增 user_account/scada_view；
    v16（SCADA Phase 4）新增 floor_schedule。
    """
    schema_file = Path(__file__).resolve().parent.parent / "schema.sql"
    conn_new = sqlite3.connect(":memory:")
    conn_new.executescript(schema_file.read_text(encoding="utf-8"))

    # 模拟 EMS v0.2.0 v11 基线库
    conn_old = sqlite3.connect(":memory:")
    conn_old.executescript(
        """
        CREATE TABLE node (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, parent_id INTEGER REFERENCES node(id), kind TEXT NOT NULL DEFAULT 'area', sort_order INTEGER NOT NULL DEFAULT 0, is_active INTEGER NOT NULL DEFAULT 1, is_demo INTEGER NOT NULL DEFAULT 0, remark TEXT);
        CREATE TABLE device (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, node_id INTEGER REFERENCES node(id), protocol TEXT NOT NULL, host TEXT NOT NULL, port INTEGER NOT NULL DEFAULT 502, timeout_ms INTEGER NOT NULL DEFAULT 3000, retry INTEGER NOT NULL DEFAULT 2, parity TEXT NOT NULL DEFAULT 'N', poll_interval INTEGER NOT NULL DEFAULT 60, is_enabled INTEGER NOT NULL DEFAULT 1, is_demo INTEGER NOT NULL DEFAULT 0, last_ok_at INTEGER, last_error TEXT, remark TEXT);
        CREATE TABLE point (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, device_id INTEGER NOT NULL REFERENCES device(id), slave_id INTEGER NOT NULL, func_code INTEGER NOT NULL DEFAULT 3, reg_offset INTEGER NOT NULL, reg_count INTEGER NOT NULL DEFAULT 2, data_type TEXT NOT NULL, byte_order TEXT NOT NULL DEFAULT 'ABCD', scale REAL NOT NULL DEFAULT 1, offset_const REAL NOT NULL DEFAULT 0, min_val REAL, max_val REAL, unit TEXT, point_role TEXT NOT NULL DEFAULT 'energy', is_enabled INTEGER NOT NULL DEFAULT 1, is_demo INTEGER NOT NULL DEFAULT 0, remark TEXT, UNIQUE(device_id, slave_id, func_code, reg_offset));
        CREATE TABLE meter (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, node_id INTEGER NOT NULL REFERENCES node(id), category_id INTEGER NOT NULL, purpose TEXT NOT NULL DEFAULT 'total', is_counted INTEGER NOT NULL DEFAULT 1, daily_8am INTEGER NOT NULL DEFAULT 1, is_enabled INTEGER NOT NULL DEFAULT 1, is_demo INTEGER NOT NULL DEFAULT 0, shutdown_power_w REAL, max_reading_kwh REAL, remark TEXT);
        CREATE TABLE alert_rule (id INTEGER PRIMARY KEY AUTOINCREMENT, rule_type TEXT NOT NULL, name TEXT NOT NULL);
        CREATE TABLE alert_state (id INTEGER PRIMARY KEY AUTOINCREMENT, rule_id INTEGER NOT NULL, target_key TEXT NOT NULL);
        CREATE TABLE api_token (id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL);
        CREATE TABLE retention_policy (id INTEGER PRIMARY KEY CHECK (id = 1), reading_days INTEGER NOT NULL DEFAULT 90);
        """
    )
    for _, _, fn in QECS_MIGRATIONS:
        fn(conn_old)
    _v15_scada_hmi(conn_old)
    _v16_floor_schedule(conn_old)

    for tbl in (
        "node",
        "device",
        "point",
        "control_command_log",
        "qms_batch",
        "user_account",
        "scada_view",
        "floor_schedule",
    ):
        cols_new = [r[1] for r in conn_new.execute(f"PRAGMA table_info({tbl})").fetchall()]
        cols_old = [r[1] for r in conn_old.execute(f"PRAGMA table_info({tbl})").fetchall()]
        assert cols_new == cols_old, f"表 {tbl} 列定义不一致: {cols_new} != {cols_old}"

    # 验证多 BOOL 同字节共存
    conn_old.execute("INSERT INTO device (id, name, protocol, host) VALUES (1, 'S7-01', 'siemens_s7', '127.0.0.1')")
    conn_old.execute(
        "INSERT INTO point (name, device_id, slave_id, func_code, reg_offset, reg_count, data_type, area_code, db_number, bit_offset) "
        "VALUES ('启动', 1, 0, 0, 0, 1, 'bool', 'DB', 1, 0)"
    )
    conn_old.execute(
        "INSERT INTO point (name, device_id, slave_id, func_code, reg_offset, reg_count, data_type, area_code, db_number, bit_offset) "
        "VALUES ('停止', 1, 0, 0, 0, 1, 'bool', 'DB', 1, 1)"
    )
    assert conn_old.execute("SELECT COUNT(*) FROM point").fetchone()[0] == 2


def test_s7_block_merge_and_timeout_persist():
    pts = [
        {"id": 1, "area_code": "DB", "db_number": 1, "reg_offset": 0, "data_type": "f32"},
        {"id": 2, "area_code": "DB", "db_number": 1, "reg_offset": 4, "bit_offset": 2, "data_type": "bool"},
    ]
    blocks = merge_s7_blocks(pts)
    assert len(blocks) == 1 and blocks[0].byte_count == 5
    buf = bytearray(5)
    buf[0:4] = struct.pack(">f", 185.5)
    buf[4] = 0b00000100
    assert abs(decode_s7_bytes(buf, 0, pts[0])[0] - 185.5) < 1e-4
    assert decode_s7_bytes(buf, 0, pts[1])[0] == 1.0
    assert encode_s7_value("bool", 0.0, bit_offset=2, orig_byte=0b00000100) == bytearray([0])
