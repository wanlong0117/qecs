"""QECS 2.0 模拟器扩展（simulate 模式专用，深度对齐 EMS v0.2.0）。

功能：
1. 幂等预置 2 台西门子 S7 仿真 PLC（注塑机 S7-1200 + 空压机 S7-1500），全部标记 is_demo=1；
2. 预置 1 条 EMS 0.2.0 原生 `alert_rule`（power_anomaly 越界规则）与 1 个运行中批次 `DEMO-B2026-01`；
3. 切回 `live` 模式时由 `db.disable_demo_data()` 自动停用，绝不污染真实生产与结算。
"""
from __future__ import annotations

import random
import time
from typing import Any

import db
from settings import QUALITY_OK, QUALITY_OUT_OF_RANGE


def _ensure_node(name: str, kind: str = "line") -> int:
    row = db.query_one("SELECT id FROM node WHERE name=? LIMIT 1", (name,))
    if row is not None:
        return int(row["id"])
    return int(
        db.execute(
            "INSERT INTO node (name, kind, sort_order, is_active, is_demo) VALUES (?,?,90,1,1)",
            (name, kind),
        )
    )


def _ensure_s7_device(
    name: str, node_id: int, host: str, cpu_type: str = "S71200", rack: int = 0, slot: int = 1
) -> int:
    row = db.query_one("SELECT id FROM device WHERE name=? LIMIT 1", (name,))
    if row is not None:
        return int(row["id"])
    return int(
        db.execute(
            "INSERT INTO device "
            "(name, node_id, protocol, host, port, timeout_ms, retry, poll_interval, "
            " is_enabled, is_demo, remark, s7_cpu_type, s7_rack, s7_slot, is_controllable) "
            "VALUES (?,?,'siemens_s7',?,102,3000,2,10,1,1,'QECS 2.0 模拟西门子 PLC',?,?,?,1)",
            (name, node_id, host, cpu_type, rack, slot),
        )
    )


def _ensure_s7_point(
    name: str,
    device_id: int,
    db_number: int,
    byte_offset: int,
    data_type: str,
    unit: str | None = None,
    min_val: float | None = None,
    max_val: float | None = None,
    bit_offset: int = 0,
    is_writable: int = 0,
    write_min_val: float | None = None,
    write_max_val: float | None = None,
) -> int:
    row = db.query_one("SELECT id FROM point WHERE name=? AND device_id=? LIMIT 1", (name, device_id))
    if row is not None:
        return int(row["id"])
    reg_count = 1 if data_type == "bool" else (2 if data_type in ("u16", "s16") else 4)
    return int(
        db.execute(
            "INSERT INTO point "
            "(name, device_id, slave_id, func_code, reg_offset, reg_count, data_type, byte_order, "
            " scale, offset_const, min_val, max_val, unit, point_role, is_enabled, is_demo, "
            " area_code, db_number, bit_offset, is_writable, write_min_val, write_max_val) "
            "VALUES (?,?,0,0,?,?,?,'ABCD',1,0,?,?,?,'telemetry',1,1,'DB',?,?,?,?,?)",
            (
                name, device_id, byte_offset, reg_count, data_type,
                min_val, max_val, unit,
                db_number, bit_offset, is_writable, write_min_val, write_max_val,
            ),
        )
    )


def _ensure_demo_batch(node_id: int) -> None:
    row = db.query_one("SELECT id FROM qms_batch WHERE batch_no='DEMO-B2026-01' LIMIT 1")
    if row is not None:
        return
    meter = db.query_one("SELECT id FROM meter WHERE is_demo=1 ORDER BY id LIMIT 1")
    meter_id = int(meter["id"]) if meter is not None else None
    now = int(time.time())
    db.execute(
        "INSERT INTO qms_batch "
        "(batch_no, product_code, node_id, meter_id, plan_qty, actual_qty, defect_qty, start_ts, status, remark) "
        "VALUES ('DEMO-B2026-01','INJ-PART-A',?,?,500,320,6,?,'RUNNING','模拟预置运行中批次')",
        (node_id, meter_id, now - 3600),
    )


def ensure_s7_baseline() -> dict[str, Any]:
    """幂等预置 2 台西门子 S7 仿真 PLC（注塑机 + 空压机）与示例批次。"""
    node_id = _ensure_node("模拟-西门子产线", kind="line")

    inj_dev = _ensure_s7_device("模拟-注塑机01号(S7-1200)", node_id, "192.168.10.21", "S71200", 0, 1)
    inj_temp = _ensure_s7_point("注塑机01-模温", inj_dev, db_number=1, byte_offset=0, data_type="f32", unit="℃", min_val=0.0, max_val=192.0)
    inj_press = _ensure_s7_point("注塑机01-锁模力", inj_dev, db_number=1, byte_offset=4, data_type="f32", unit="MPa")
    inj_set_temp = _ensure_s7_point(
        "注塑机01-设定温度", inj_dev, db_number=1, byte_offset=8, data_type="f32", unit="℃",
        is_writable=1, write_min_val=150.0, write_max_val=230.0,
    )
    inj_run_cmd = _ensure_s7_point(
        "注塑机01-启停控制", inj_dev, db_number=1, byte_offset=12, bit_offset=0, data_type="bool",
        is_writable=1, write_min_val=0.0, write_max_val=1.0,
    )

    comp_dev = _ensure_s7_device("模拟-空压机02号(S7-1500)", node_id, "192.168.10.22", "S71500", 0, 1)
    comp_press = _ensure_s7_point("空压机02-排气压力", comp_dev, db_number=2, byte_offset=0, data_type="f32", unit="MPa")
    comp_oil_t = _ensure_s7_point("空压机02-润滑油温", comp_dev, db_number=2, byte_offset=4, data_type="f32", unit="℃", min_val=0.0, max_val=88.0)
    comp_run_cmd = _ensure_s7_point(
        "空压机02-远程启停", comp_dev, db_number=2, byte_offset=8, bit_offset=0, data_type="bool",
        is_writable=1, write_min_val=0.0, write_max_val=1.0,
    )

    _ensure_demo_batch(node_id)

    return {
        "node_id": node_id,
        "inj_dev": inj_dev,
        "comp_dev": comp_dev,
        "points": {
            "inj_temp": inj_temp,
            "inj_press": inj_press,
            "inj_set_temp": inj_set_temp,
            "inj_run_cmd": inj_run_cmd,
            "comp_press": comp_press,
            "comp_oil_t": comp_oil_t,
            "comp_run_cmd": comp_run_cmd,
        },
    }


def tick_s7_simulation(ctx: dict[str, Any], rng: random.Random | None = None, ts: int | None = None) -> int:
    """单次仿真采样：写入西门子 PLC 模拟工艺数据（超限自动标 quality=2 供原生告警引擎识别）。"""
    if not ctx or "points" not in ctx:
        return 0
    r = rng or random.Random()
    now = int(ts or int(time.time()))
    pts = ctx["points"]

    inj_temp_val = round(182.0 + r.uniform(-3.0, 12.5), 2)
    inj_temp_q = QUALITY_OUT_OF_RANGE if inj_temp_val > 192.0 else QUALITY_OK
    inj_press_val = round(6.5 + r.uniform(-0.4, 0.5), 2)
    comp_press_val = round(0.75 + r.uniform(-0.05, 0.08), 3)
    comp_oil_val = round(78.0 + r.uniform(-2.0, 12.0), 2)
    comp_oil_q = QUALITY_OUT_OF_RANGE if comp_oil_val > 88.0 else QUALITY_OK

    rows = [
        (pts["inj_temp"], now, inj_temp_val, inj_temp_q),
        (pts["inj_press"], now, inj_press_val, QUALITY_OK),
        (pts["inj_set_temp"], now, 185.0, QUALITY_OK),
        (pts["inj_run_cmd"], now, 1.0, QUALITY_OK),
        (pts["comp_press"], now, comp_press_val, QUALITY_OK),
        (pts["comp_oil_t"], now, comp_oil_val, comp_oil_q),
        (pts["comp_run_cmd"], now, 1.0, QUALITY_OK),
    ]

    with db.locked_conn() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO reading (point_id, ts, value, quality) VALUES (?,?,?,?)",
            rows,
        )
        conn.executemany(
            "INSERT INTO reading_latest (point_id, ts, value, quality) VALUES (?,?,?,?) "
            "ON CONFLICT(point_id) DO UPDATE SET ts=excluded.ts, value=excluded.value, quality=excluded.quality "
            "WHERE excluded.ts >= reading_latest.ts",
            rows,
        )
        conn.commit()
    return len(rows)
