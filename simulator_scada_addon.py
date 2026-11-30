"""SCADA HMI 仿真扩展（simulate 模式专用，幂等预置五栋五层与 A-AHU-203 物理联动）。

功能：
1. 幂等创建「QECS 制造园区 -> A/B/C/D/F 栋 -> B1/1F/2F/3F/RF 五层」空间树（全部 is_demo=1）；
2. 在 A栋 2F 创建标杆空调机组 `A-AHU-203`（24 个标准语义点位 + 近 1 小时 20 点历史 Sparkline）；
3. 幂等预置 2 条 `A-AHU-203` 示范活动告警（UNACK）与 4 个分级演示账号（L0~L3，口令 qecs1234）；
4. `tick_scada_simulation()` 读取当前控制设定值，按热力学与风量惯性模型平滑更新全部监测反馈点。
"""
from __future__ import annotations

import random
import sqlite3
import time
from typing import Any

import auth
import db
from settings import QUALITY_OK

BUILDINGS_SCADA: tuple[tuple[str, str, int], ...] = (
    ("A", "A栋", 1),
    ("B", "B栋", 2),
    ("C", "C栋", 3),
    ("D", "D栋", 4),
    ("F", "F栋", 5),
)

FLOORS_SCADA: tuple[tuple[str, str, int], ...] = (
    ("B1", "地下室", 0),
    ("1F", "1楼", 1),
    ("2F", "2楼", 2),
    ("3F", "3楼", 3),
    ("RF", "楼顶", 4),
)

# 16 个监测反馈点位定义：(semantic_role, 显示名, data_type, unit, decimals, init_val, min_val, max_val)
AHU_MONITOR_SPECS: tuple[tuple[str, str, str, str, int, float, float | None, float | None], ...] = (
    ("supply_temp", "A-AHU-203-送风温度", "f32", "℃", 1, 21.8, 5.0, 40.0),
    ("supply_rh", "A-AHU-203-送风湿度", "f32", "%", 1, 48.5, 10.0, 95.0),
    ("return_temp", "A-AHU-203-回风温度", "f32", "℃", 1, 25.2, 5.0, 45.0),
    ("return_rh", "A-AHU-203-回风湿度", "f32", "%", 1, 53.0, 10.0, 95.0),
    ("room_dp", "A-AHU-203-房间压差", "f32", "Pa", 1, 18.5, -20.0, 60.0),
    ("sf_run", "A-AHU-203-送风机运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("sf_fault", "A-AHU-203-送风机故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("sf_remote", "A-AHU-203-送风机远程状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("sf_freq_fb", "A-AHU-203-送风机频率反馈", "f32", "Hz", 1, 42.0, 0.0, 55.0),
    ("rf_run", "A-AHU-203-回风机运行", "bool", "", 0, 1.0, 0.0, 1.0),
    ("rf_fault", "A-AHU-203-回风机故障", "bool", "", 0, 0.0, 0.0, 1.0),
    ("rf_remote", "A-AHU-203-回风机远程状态", "bool", "", 0, 1.0, 0.0, 1.0),
    ("rf_freq_fb", "A-AHU-203-回风机频率反馈", "f32", "Hz", 1, 36.0, 0.0, 55.0),
    ("cw_valve_fb", "A-AHU-203-冷水阀开度反馈", "f32", "%", 1, 46.0, 0.0, 100.0),
    ("hepa_dp", "A-AHU-203-高效过滤器压差", "f32", "Pa", 1, 245.0, 0.0, 500.0),
    ("freeze_alarm", "A-AHU-203-防冻开关报警", "bool", "", 0, 0.0, 0.0, 1.0),
)

# 8 个远程控制点位定义：
# (semantic_role, 显示名, data_type, unit, decimals, init_val, write_min, write_max, min_level, is_critical, mode_role)
AHU_CONTROL_SPECS: tuple[
    tuple[str, str, str, str, int, float, float, float, int, int, str], ...
] = (
    ("sf_cmd", "A-AHU-203-送风机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 1, "sf_remote"),
    ("sf_freq_sp", "A-AHU-203-送风机频率设定", "f32", "Hz", 1, 42.0, 0.0, 50.0, 2, 0, "sf_remote"),
    ("rf_cmd", "A-AHU-203-回风机启停指令", "bool", "", 0, 1.0, 0.0, 1.0, 2, 0, "rf_remote"),
    ("rf_freq_sp", "A-AHU-203-回风机频率设定", "f32", "Hz", 1, 36.0, 0.0, 50.0, 2, 0, "rf_remote"),
    ("cw_valve_sp", "A-AHU-203-冷水阀开度设定", "f32", "%", 1, 46.0, 0.0, 100.0, 3, 1, "sf_remote"),
    ("temp_sp", "A-AHU-203-送风温度设定", "f32", "℃", 1, 22.0, 16.0, 28.0, 2, 0, "sf_remote"),
    ("rh_sp", "A-AHU-203-送风湿度设定", "f32", "%", 1, 50.0, 35.0, 65.0, 2, 0, "sf_remote"),
    ("mode_auto", "A-AHU-203-手自动模式切换", "bool", "", 0, 1.0, 0.0, 1.0, 3, 1, "sf_remote"),
)

DEMO_USERS: tuple[tuple[str, str, int], ...] = (
    ("viewer", "大屏只读", 0),
    ("inspector", "值班巡检", 1),
    ("operator", "中控操作员", 2),
    ("engineer", "工艺工程师", 3),
)

DEMO_USER_PASSWORD: str = "qecs1234"


def _ensure_site_node(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT id FROM node WHERE building_code='SITE' AND parent_id IS NULL LIMIT 1"
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO node (name, parent_id, kind, sort_order, is_active, is_demo, building_code, floor_no) "
        "VALUES ('QECS 制造园区', NULL, 'area', 0, 1, 1, 'SITE', '')"
    )
    return int(cur.lastrowid or 0)


def _ensure_building_node(conn: sqlite3.Connection, site_id: int, code: str, name: str, sort_order: int) -> int:
    row = conn.execute(
        "SELECT id FROM node WHERE parent_id=? AND building_code=? AND floor_no='' LIMIT 1",
        (site_id, code),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO node (name, parent_id, kind, sort_order, is_active, is_demo, building_code, floor_no) "
        "VALUES (?, ?, 'building', ?, 1, 1, ?, '')",
        (name, site_id, sort_order, code),
    )
    return int(cur.lastrowid or 0)


def _ensure_floor_node(
    conn: sqlite3.Connection,
    building_id: int,
    building_code: str,
    floor_no: str,
    remark: str,
    sort_order: int,
) -> int:
    row = conn.execute(
        "SELECT id FROM node WHERE parent_id=? AND floor_no=? LIMIT 1",
        (building_id, floor_no),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO node "
        "(name, parent_id, kind, sort_order, is_active, is_demo, remark, building_code, floor_no) "
        "VALUES (?, ?, 'floor', ?, 1, 1, ?, ?, ?)",
        (floor_no, building_id, sort_order, remark, building_code, floor_no),
    )
    return int(cur.lastrowid or 0)


def _ensure_ahu_device(conn: sqlite3.Connection, building_id: int, floor_id: int) -> int:
    row = conn.execute("SELECT id FROM device WHERE name='A-AHU-203' LIMIT 1").fetchone()
    if row is not None:
        dev_id = int(row["id"])
        conn.execute(
            "UPDATE device SET node_id=?, building_node_id=?, floor_node_id=?, "
            "equipment_type='ahu', template_id='ahu_v1', protocol='simulate', "
            "is_controllable=1, is_enabled=1, pos_x=42.0, pos_y=45.0 "
            "WHERE id=?",
            (floor_id, building_id, floor_id, dev_id),
        )
        return dev_id
    now = int(time.time())
    cur = conn.execute(
        "INSERT INTO device "
        "(name, node_id, protocol, host, port, timeout_ms, retry, poll_interval, "
        " is_enabled, is_demo, last_ok_at, remark, is_controllable, "
        " equipment_type, building_node_id, floor_node_id, template_id, pos_x, pos_y) "
        "VALUES ('A-AHU-203', ?, 'simulate', '127.0.0.1', 502, 3000, 2, 10, "
        " 1, 1, ?, 'A栋2F洁净空调组合机组（SCADA示范设备）', 1, "
        " 'ahu', ?, ?, 'ahu_v1', 42.0, 45.0)",
        (floor_id, now, building_id, floor_id),
    )
    return int(cur.lastrowid or 0)


def _ensure_scada_point(
    conn: sqlite3.Connection,
    device_id: int,
    reg_offset: int,
    *,
    name: str,
    semantic_role: str,
    data_type: str,
    unit: str,
    display_decimals: int,
    min_val: float | None = None,
    max_val: float | None = None,
    is_writable: int = 0,
    write_min_val: float | None = None,
    write_max_val: float | None = None,
    min_write_level: int = 2,
    is_critical_control: int = 0,
    mode_point_id: int | None = None,
) -> int:
    row = conn.execute(
        "SELECT id FROM point WHERE device_id=? AND semantic_role=? LIMIT 1",
        (device_id, semantic_role),
    ).fetchone()
    if row is not None:
        return int(row["id"])
    reg_count = 1 if data_type == "bool" else 2
    cur = conn.execute(
        "INSERT INTO point "
        "(name, device_id, slave_id, func_code, reg_offset, reg_count, data_type, byte_order, "
        " scale, offset_const, min_val, max_val, unit, point_role, is_enabled, is_demo, "
        " area_code, db_number, bit_offset, is_writable, write_min_val, write_max_val, "
        " semantic_role, display_decimals, mode_point_id, min_write_level, is_critical_control) "
        "VALUES (?, ?, 1, 3, ?, ?, ?, 'ABCD', 1, 0, ?, ?, ?, 'telemetry', 1, 1, "
        " 'DB', 10, 0, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            name, device_id, reg_offset, reg_count, data_type,
            min_val, max_val, unit,
            is_writable, write_min_val, write_max_val,
            semantic_role, display_decimals, mode_point_id, min_write_level, is_critical_control,
        ),
    )
    return int(cur.lastrowid or 0)


def _seed_ahu_history_if_empty(
    conn: sqlite3.Connection,
    points: dict[str, int],
    init_values: dict[str, float],
    rng: random.Random,
) -> None:
    """若 A-AHU-203 尚无历史读数，写入近 1 小时 20 个间隔 3 分钟的平滑采样点。"""
    probe_pid = points["supply_temp"]
    exists = conn.execute(
        "SELECT 1 FROM reading WHERE point_id=? LIMIT 1", (probe_pid,)
    ).fetchone()
    if exists is not None:
        return

    now = int(time.time())
    steps = 20
    step_sec = 180
    rows: list[tuple[int, int, float, int]] = []
    latest_rows: list[tuple[int, int, float, int]] = []

    for i in range(steps):
        ts = now - (steps - 1 - i) * step_sec
        # 让最后一点逼近初始稳态值，历史曲线平滑自然
        wave = (i - steps + 1) / float(steps)
        for role, pid in points.items():
            base = init_values[role]
            if role == "supply_temp":
                val = round(base + 0.45 * wave + rng.uniform(-0.18, 0.18), 2)
            elif role == "supply_rh":
                val = round(base - 0.8 * wave + rng.uniform(-0.5, 0.5), 2)
            elif role == "return_temp":
                val = round(base + 0.35 * wave + rng.uniform(-0.15, 0.15), 2)
            elif role == "return_rh":
                val = round(base - 0.6 * wave + rng.uniform(-0.5, 0.5), 2)
            elif role == "room_dp":
                val = round(base + rng.uniform(-0.4, 0.4), 2)
            elif role == "sf_freq_fb":
                val = round(base + rng.uniform(-0.3, 0.3), 2)
            elif role == "rf_freq_fb":
                val = round(base + rng.uniform(-0.3, 0.3), 2)
            elif role == "cw_valve_fb":
                val = round(max(0.0, min(100.0, base + 1.5 * wave + rng.uniform(-0.8, 0.8))), 2)
            elif role == "hepa_dp":
                val = round(max(242.0, min(252.0, base + rng.uniform(-2.5, 3.0))), 2)
            else:
                val = float(base)
            rows.append((pid, ts, val, QUALITY_OK))
            if i == steps - 1:
                latest_rows.append((pid, ts, val, QUALITY_OK))

    conn.executemany(
        "INSERT OR REPLACE INTO reading (point_id, ts, value, quality) VALUES (?,?,?,?)",
        rows,
    )
    conn.executemany(
        "INSERT INTO reading_latest (point_id, ts, value, quality) VALUES (?,?,?,?) "
        "ON CONFLICT(point_id) DO UPDATE SET ts=excluded.ts, value=excluded.value, quality=excluded.quality "
        "WHERE excluded.ts >= reading_latest.ts",
        latest_rows,
    )


def _ensure_demo_alarms(conn: sqlite3.Connection, points: dict[str, int]) -> None:
    """幂等预置 2 条 A-AHU-203 示范活动告警（UNACK），供前端底部警报条展示与 ACK 测试。"""
    now = int(time.time())
    specs = (
        (
            "power_anomaly",
            "A-AHU-203 高效过滤器压差偏高预警",
            points["hepa_dp"],
            "warn",
            "高效过滤器压差 248.5 Pa，接近 250 Pa 更换预警线",
            now - 900,
        ),
        (
            "power_anomaly",
            "A-AHU-203 洁净室送风湿度轻微波动",
            points["supply_rh"],
            "info",
            "送风相对湿度 51.8%，请关注表冷除湿工况",
            now - 420,
        ),
    )
    for rule_type, name, point_id, severity, snapshot, fired_at in specs:
        rule_row = conn.execute(
            "SELECT id FROM alert_rule WHERE rule_type=? AND point_id=? LIMIT 1",
            (rule_type, point_id),
        ).fetchone()
        if rule_row is not None:
            rule_id = int(rule_row["id"])
        else:
            cur = conn.execute(
                "INSERT INTO alert_rule "
                "(rule_type, name, point_id, severity, window_sec, min_occurrences, "
                " suppress_sec, notify_recovery, is_enabled, is_demo, remark, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 600, 1, 1800, 1, 1, 1, 'SCADA 示范活动告警', ?, ?)",
                (rule_type, name, point_id, severity, now, now),
            )
            rule_id = int(cur.lastrowid or 0)

        target_key = f"point:{point_id}"
        state_row = conn.execute(
            "SELECT id FROM alert_state WHERE rule_id=? AND target_key=? LIMIT 1",
            (rule_id, target_key),
        ).fetchone()
        if state_row is None:
            conn.execute(
                "INSERT INTO alert_state "
                "(rule_id, target_key, state, first_fired_at, last_fired_at, "
                " fire_count, last_value, updated_at, ack_status) "
                "VALUES (?, ?, 'firing', ?, ?, 1, ?, ?, 'UNACK')",
                (rule_id, target_key, fired_at, now, snapshot, now),
            )


def _ensure_demo_users(conn: sqlite3.Connection) -> None:
    """幂等预置 4 个分级演示账号（仅当 user_account 中不存在该用户名时创建）。"""
    missing: list[tuple[str, str, int]] = []
    for username, display_name, level in DEMO_USERS:
        exists = conn.execute(
            "SELECT 1 FROM user_account WHERE username=? LIMIT 1", (username,)
        ).fetchone()
        if exists is None:
            missing.append((username, display_name, level))
    if not missing:
        return
    for username, display_name, level in missing:
        pw_hash = auth.hash_password(DEMO_USER_PASSWORD)
        conn.execute(
            "INSERT OR IGNORE INTO user_account (username, password_hash, display_name, level, is_enabled) "
            "VALUES (?, ?, ?, ?, 1)",
            (username, pw_hash, display_name, level),
        )


def ensure_scada_baseline(
    conn: sqlite3.Connection | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """幂等预置五栋五层空间树、A-AHU-203（24 语义点位 + Sparkline）、示范告警与演示账号。"""
    r = rng or random.Random(20261130)

    def _run(c: sqlite3.Connection) -> dict[str, Any]:
        site_id = _ensure_site_node(c)
        buildings: dict[str, int] = {}
        floors: dict[str, dict[str, int]] = {}
        for code, b_name, b_sort in BUILDINGS_SCADA:
            b_id = _ensure_building_node(c, site_id, code, b_name, b_sort)
            buildings[code] = b_id
            floors[code] = {}
            for f_no, f_remark, f_sort in FLOORS_SCADA:
                floors[code][f_no] = _ensure_floor_node(c, b_id, code, f_no, f_remark, f_sort)

        a_building_id = buildings["A"]
        a_2f_id = floors["A"]["2F"]
        ahu_device_id = _ensure_ahu_device(c, a_building_id, a_2f_id)

        points: dict[str, int] = {}
        init_values: dict[str, float] = {}
        reg_offset = 0

        for role, name, dtype, unit, decimals, init_val, min_v, max_v in AHU_MONITOR_SPECS:
            pid = _ensure_scada_point(
                c, ahu_device_id, reg_offset,
                name=name, semantic_role=role, data_type=dtype, unit=unit,
                display_decimals=decimals, min_val=min_v, max_val=max_v,
                is_writable=0,
            )
            points[role] = pid
            init_values[role] = init_val
            reg_offset += 2

        for (
            role, name, dtype, unit, decimals, init_val,
            w_min, w_max, min_level, is_crit, mode_role,
        ) in AHU_CONTROL_SPECS:
            pid = _ensure_scada_point(
                c, ahu_device_id, reg_offset,
                name=name, semantic_role=role, data_type=dtype, unit=unit,
                display_decimals=decimals, min_val=w_min, max_val=w_max,
                is_writable=1, write_min_val=w_min, write_max_val=w_max,
                min_write_level=min_level, is_critical_control=is_crit,
                mode_point_id=points.get(mode_role),
            )
            points[role] = pid
            init_values[role] = init_val
            reg_offset += 2

        _seed_ahu_history_if_empty(c, points, init_values, r)
        _ensure_demo_alarms(c, points)
        _ensure_demo_users(c)

        return {
            "site_id": site_id,
            "buildings": buildings,
            "floors": floors,
            "ahu_device_id": ahu_device_id,
            "points": points,
            "init_values": init_values,
        }

    if conn is not None:
        return _run(conn)
    with db.transaction() as txn:
        return _run(txn)


def tick_scada_simulation(
    ctx: dict[str, Any] | None,
    rng: random.Random | None = None,
    ts: int | None = None,
) -> int:
    """读取当前控制设定值并按热力学/风量平滑联动更新 A-AHU-203 监测反馈点。"""
    if not ctx or "points" not in ctx:
        return 0
    r = rng or random.Random()
    now = int(ts if ts is not None else time.time())
    pts: dict[str, int] = ctx["points"]
    init_vals: dict[str, float] = ctx.get("init_values") or {}
    dev_id: int = int(ctx.get("ahu_device_id") or 0)

    pids = list(pts.values())
    placeholders = ",".join("?" for _ in pids)
    latest_map: dict[int, float] = {}
    with db.locked_conn() as conn:
        for row in conn.execute(
            f"SELECT point_id, value FROM reading_latest WHERE point_id IN ({placeholders})",
            tuple(pids),
        ):
            latest_map[int(row["point_id"])] = float(row["value"])

        def _val(role: str, default: float = 0.0) -> float:
            pid = pts[role]
            if pid in latest_map:
                return latest_map[pid]
            return float(init_vals.get(role, default))

        sf_cmd = 1.0 if _val("sf_cmd", 1.0) >= 0.5 else 0.0
        sf_freq_sp = max(0.0, min(50.0, _val("sf_freq_sp", 42.0)))
        rf_cmd = 1.0 if _val("rf_cmd", 1.0) >= 0.5 else 0.0
        rf_freq_sp = max(0.0, min(50.0, _val("rf_freq_sp", 36.0)))
        mode_auto = 1.0 if _val("mode_auto", 1.0) >= 0.5 else 0.0
        cw_valve_sp = max(0.0, min(100.0, _val("cw_valve_sp", 46.0)))
        temp_sp = max(16.0, min(28.0, _val("temp_sp", 22.0)))
        rh_sp = max(35.0, min(65.0, _val("rh_sp", 50.0)))

        cur_supply_temp = _val("supply_temp", 21.8)
        cur_supply_rh = _val("supply_rh", 48.5)
        cur_return_temp = _val("return_temp", 25.2)
        cur_room_dp = _val("room_dp", 18.5)
        cur_sf_freq_fb = _val("sf_freq_fb", 42.0)
        cur_rf_freq_fb = _val("rf_freq_fb", 36.0)
        cur_cw_valve_fb = _val("cw_valve_fb", 46.0)

        # 1. 送风机、冷水阀、压差联动
        if sf_cmd < 0.5:
            sf_run = 0.0
            sf_freq_fb = 0.0 if cur_sf_freq_fb < 0.5 else round(cur_sf_freq_fb * 0.35, 2)
            cw_valve_fb = 0.0 if cur_cw_valve_fb < 0.5 else round(cur_cw_valve_fb * 0.35, 2)
            room_dp = round(cur_room_dp + (2.0 - cur_room_dp) * 0.55 + r.uniform(-0.15, 0.15), 2)
        else:
            sf_run = 1.0
            sf_freq_fb = cur_sf_freq_fb + (sf_freq_sp - cur_sf_freq_fb) * 0.5 + r.uniform(-0.12, 0.12)
            sf_freq_fb = round(max(0.0, min(50.0, sf_freq_fb)), 2)

            if mode_auto >= 0.5:
                # 稳态前馈 + 比例误差调节：确保 temp_sp 改动后冷水阀迅速且平稳响应
                steady_valve = (26.5 - temp_sp) / 0.10
                prop_valve = cur_cw_valve_fb + (cur_supply_temp - temp_sp) * 14.0
                target_valve = max(0.0, min(100.0, 0.5 * steady_valve + 0.5 * prop_valve))
                cw_valve_fb = cur_cw_valve_fb + (target_valve - cur_cw_valve_fb) * 0.45
            else:
                cw_valve_fb = cur_cw_valve_fb + (cw_valve_sp - cur_cw_valve_fb) * 0.55
            cw_valve_fb = round(max(0.0, min(100.0, cw_valve_fb)), 2)

            target_dp = 3.8 + 0.35 * sf_freq_fb
            room_dp = round(cur_room_dp + (target_dp - cur_room_dp) * 0.45 + r.uniform(-0.2, 0.2), 2)

        # 2. 回风机联动
        if rf_cmd < 0.5:
            rf_run = 0.0
            rf_freq_fb = 0.0 if cur_rf_freq_fb < 0.5 else round(cur_rf_freq_fb * 0.35, 2)
        else:
            rf_run = 1.0
            rf_freq_fb = cur_rf_freq_fb + (rf_freq_sp - cur_rf_freq_fb) * 0.5 + r.uniform(-0.12, 0.12)
            rf_freq_fb = round(max(0.0, min(50.0, rf_freq_fb)), 2)

        # 3. 温湿度与高效过滤器压差联动
        target_supply_temp = 26.5 - 0.10 * cw_valve_fb
        supply_temp = round(
            cur_supply_temp + (target_supply_temp - cur_supply_temp) * 0.42 + r.uniform(-0.08, 0.08),
            2,
        )
        return_temp = round(
            cur_return_temp + ((supply_temp + 3.4) - cur_return_temp) * 0.35 + r.uniform(-0.08, 0.08),
            2,
        )
        target_rh = rh_sp + (supply_temp - temp_sp) * 0.6
        supply_rh = round(
            max(25.0, min(80.0, cur_supply_rh + (target_rh - cur_supply_rh) * 0.3 + r.uniform(-0.35, 0.35))),
            2,
        )
        return_rh = round(max(25.0, min(85.0, supply_rh + 4.5 + r.uniform(-0.3, 0.3))), 2)
        hepa_dp = round(max(242.0, min(252.0, 247.0 + r.uniform(-4.5, 4.5))), 2)

        monitor_updates: dict[str, float] = {
            "supply_temp": supply_temp,
            "supply_rh": supply_rh,
            "return_temp": return_temp,
            "return_rh": return_rh,
            "room_dp": room_dp,
            "sf_run": sf_run,
            "sf_fault": 0.0,
            "sf_remote": _val("sf_remote", 1.0),
            "sf_freq_fb": sf_freq_fb,
            "rf_run": rf_run,
            "rf_fault": 0.0,
            "rf_remote": _val("rf_remote", 1.0),
            "rf_freq_fb": rf_freq_fb,
            "cw_valve_fb": cw_valve_fb,
            "hepa_dp": hepa_dp,
            "freeze_alarm": 0.0,
        }

        rows = [(pts[role], now, val, QUALITY_OK) for role, val in monitor_updates.items()]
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
        if dev_id > 0:
            conn.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now, dev_id))
        conn.commit()
    return len(rows)
