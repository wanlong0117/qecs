"""SCADA HMI 实时监控 API 与 WebSocket 遥测推送。

路由清单：
- GET    /api/scada/tree                     五栋五层空间树 + 五大专业设备分组 + 默认焦点设备
- GET    /api/scada/overview                 园区 L0 总览（五栋坐标、运行/告警/功率聚合、底图）
- GET    /api/scada/floor/{floor_node_id}    楼层 L1 详情（楼层底图 + 设备坐标 + 摘要指标）
- POST   /api/scada/maps/{node_id}           上传/热替换园区或楼层底图（L3+，JSON base64）
- DELETE /api/scada/maps/{node_id}           删除自定义底图并恢复默认底图（L3+）
- GET    /api/scada/maps/{filename}          安全读取已上传底图（防目录穿越 + SVG sandbox）
- PUT    /api/scada/layout/devices           批量保存设备平面图拖拽坐标（L3+）
- PUT    /api/scada/layout/nodes             保存园区五栋建筑坐标到 scada_view（L3+）
- GET    /api/scada/system/chiller-plant     L2 冷站群控总图聚合（冰机/水泵/冷却塔 + 整站能效）
- GET    /api/scada/device/{device_id}       单设备详情 + 完整语义点位字典 + 近 24 点 Sparklines
- GET    /api/scada/device/{device_id}/history 多点位历史曲线（1~1440 分钟）
- GET    /api/scada/alarms                   实时告警列表与未确认计数
- GET    /api/scada/architecture             通信架构与协议在线状态概览
- GET    /api/scada/stream                   SSE 1.5 秒周期实时推送（零第三方依赖，WS 不可用时无缝承接）
- WS     /api/ws/telemetry                   1.5 秒周期推送焦点设备快照与最新告警（支持热切设备）
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import re
import time
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

import auth
import db
import settings
from auth import require_auth, require_level
from schemas import fail, ok

router = APIRouter(tags=["scada"])

BUILDING_ORDER: tuple[str, ...] = ("A", "B", "C", "D", "F")
DEFAULT_SITE_NODES: dict[str, dict[str, float]] = {
    "A": {"pos_x": 22.0, "pos_y": 32.0},
    "B": {"pos_x": 52.0, "pos_y": 28.0},
    "C": {"pos_x": 80.0, "pos_y": 32.0},
    "D": {"pos_x": 34.0, "pos_y": 70.0},
    "F": {"pos_x": 68.0, "pos_y": 70.0},
}
SPARKLINE_ROLES: tuple[str, ...] = (
    "supply_temp",
    "supply_rh",
    "cw_valve_fb",
    "sf_freq_fb",
    "room_dp",
    "hepa_dp",
    "chw_supply_t",
    "load_pct",
    "power_kw",
    "cop",
    "freq_fb",
    "diff_press",
    "flow_rate",
    "fan_freq_fb",
    "valve_fb",
    "dew_temp",
    "outlet_temp",
    "tank_temp",
    "hw_supply_t",
    "duct_press",
    "ph_val",
    "voc_val",
    # Phase 3.1 新增 8 大类动力/水务/配电关键趋势点
    "discharge_press",
    "discharge_temp",
    "header_press",
    "current_a",
    "dryer_dew_t",
    "header_vac",
    "pump_temp",
    "oil_or_water_lvl",
    "n2_purity",
    "o2_ppm",
    "flow_nm3h",
    "tank_lvl",
    "cond_us",
    "res_mohm",
    "prod_flow",
    "ro_dp",
    "pure_tank_lvl",
    "cod_mgl",
    "nh3n_mgl",
    "orp_mv",
    "eff_flow",
    "eq_tank_lvl",
    "fire_tank_lvl",
    "sprinkler_press",
    "hydrant_press",
    "gas_lel_pct",
    "p_kw",
    "u_ab",
    "i_a",
    "tx_temp_a",
    "tx_temp_b",
    "pf",
    "batt_soc",
    "batt_volt",
    "fuel_lvl",
    "coolant_temp",
)
ONLINE_STALE_SEC: int = 900
WS_PUSH_INTERVAL_SEC: float = 1.5

MAX_MAP_SIZE_BYTES: int = 5 * 1024 * 1024
ALLOWED_MAP_EXTS: dict[str, str] = {
    "svg": "image/svg+xml",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}
_SAFE_MAP_FILENAME_RE = re.compile(r"^node_\d+\.(svg|png|jpg|jpeg|webp)$")
_SVG_DANGEROUS_RE = re.compile(r"<\s*script\b|javascript\s*:|\bon[a-z]+\s*=", re.IGNORECASE)

_DISCIPLINE_KEYS: tuple[str, ...] = (
    "hvac",
    "chiller_plant",
    "power_gas",
    "water",
    "electrical",
)

# 楼层设备卡片摘要指标配置：equipment_type -> ((role, label), ...)
_SUMMARY_METRIC_SPECS: dict[str, tuple[tuple[str, str], ...]] = {
    "ahu": (("supply_temp", "送风温度"), ("supply_rh", "送风湿度"), ("sf_freq_fb", "送风频率")),
    "chiller": (("chw_supply_t", "冷冻出水"), ("load_pct", "负载率"), ("cop", "COP")),
    "pump_station": (("diff_press", "供回压差"), ("flow_rate", "瞬时流量"), ("freq_fb", "运行频率")),
    "ah": (("supply_temp", "送风温度"), ("fan_freq_fb", "风机频率"), ("valve_fb", "水阀开度")),
    "mau": (("supply_temp", "送风温度"), ("dew_temp", "露点温度"), ("fan_freq_fb", "风机频率")),
    "cooling_tower": (("outlet_temp", "出塔水温"), ("fan_freq_fb", "风机频率"), ("basin_lvl", "水盘液位")),
    "heat_pump": (("tank_temp", "水箱温度"), ("hw_supply_t", "热水出水"), ("power_kw", "功率")),
    "exhaust_scrubber": (("duct_press", "风管负压"), ("ph_val", "循环pH"), ("voc_val", "VOC浓度")),
    "air_compressor": (("header_press", "母管压力"), ("discharge_temp", "排气温度"), ("power_kw", "功率")),
    "vacuum_pump": (("header_vac", "母管真空度"), ("pump_temp", "泵体温度"), ("power_kw", "功率")),
    "gas_station": (("n2_purity", "氮气纯度"), ("header_press", "供气压力"), ("flow_nm3h", "产气流量")),
    "pure_water": (("res_mohm", "电阻率"), ("prod_flow", "产水流量"), ("pure_tank_lvl", "纯水箱液位")),
    "wastewater": (("ph_val", "出水pH"), ("cod_mgl", "COD浓度"), ("eff_flow", "排放流量")),
    "safety_monitor": (("fire_tank_lvl", "消防水箱"), ("sprinkler_press", "喷淋压力"), ("gas_lel_pct", "可燃气")),
    "power_dist": (("p_kw", "有功功率"), ("tx_temp_b", "绕组温度"), ("pf", "功率因数")),
    "ups_generator": (("load_pct", "负载率"), ("batt_soc", "电池SOC"), ("fuel_lvl", "油箱液位")),
}


class MapUploadIn(BaseModel):
    filename: str
    content_base64: str


class DeviceLayoutItemIn(BaseModel):
    device_id: int
    pos_x: float
    pos_y: float


class DeviceLayoutBatchIn(BaseModel):
    items: list[DeviceLayoutItemIn]


class NodeLayoutItemIn(BaseModel):
    code: str
    pos_x: float
    pos_y: float


class NodeLayoutBatchIn(BaseModel):
    items: list[NodeLayoutItemIn]


def _classify_discipline(device: dict[str, Any]) -> str:
    eq = str(device.get("equipment_type") or "").lower()
    name = str(device.get("name") or "")
    if eq in ("ahu", "ah", "fcu", "hvac", "exhaust", "exhaust_scrubber", "mau", "ffu") or "AHU" in name.upper():
        return "hvac"
    if (
        eq in ("chiller", "cooling_tower", "pump", "pump_station", "heat_pump", "chiller_plant")
        or "冷却塔" in name
        or "冷机" in name
    ):
        return "chiller_plant"
    if (
        eq in ("air_compressor", "vacuum_pump", "gas_station", "compressor", "boiler", "gas", "power_gas", "cda")
        or "空压" in name
        or "制氮" in name
        or "真空" in name
        or "注塑" in name
    ):
        return "power_gas"
    if (
        eq in ("pure_water", "wastewater", "safety_monitor", "water", "ro", "edi", "drain")
        or "纯水" in name
        or "污水" in name
        or "排水" in name
        or "消防" in name
    ):
        return "water"
    if eq in ("power_dist", "ups_generator", "electrical", "transformer", "ups"):
        return "electrical"
    return "electrical"


def _device_latest_ts_map() -> dict[int, int]:
    rows = db.query(
        "SELECT p.device_id, MAX(rl.ts) AS max_ts "
        "FROM point p JOIN reading_latest rl ON rl.point_id = p.id "
        "GROUP BY p.device_id"
    )
    return {int(r["device_id"]): int(r["max_ts"]) for r in rows if r["max_ts"] is not None}


def _is_device_online(device: dict[str, Any], latest_ts_map: dict[int, int], now: int) -> bool:
    dev_id = int(device["id"])
    last_ok = device.get("last_ok_at")
    max_ts = latest_ts_map.get(dev_id)
    candidates = [int(t) for t in (last_ok, max_ts) if t is not None]
    if not candidates:
        return str(device.get("protocol") or "").lower() == "simulate"
    newest = max(candidates)
    if str(device.get("protocol") or "").lower() == "simulate":
        return True
    return (now - newest) <= ONLINE_STALE_SEC


def _device_alarm_counts() -> dict[int, int]:
    """统计每台设备当前 firing 状态活动告警数（覆盖 device_id 与 point_id 两种规则）。"""
    rows = db.query(
        "SELECT COALESCE(r.device_id, p.device_id) AS dev_id, COUNT(*) AS cnt "
        "FROM alert_state s "
        "JOIN alert_rule r ON r.id = s.rule_id "
        "LEFT JOIN point p ON p.id = r.point_id "
        "WHERE s.state = 'firing' AND COALESCE(r.device_id, p.device_id) IS NOT NULL "
        "GROUP BY COALESCE(r.device_id, p.device_id)"
    )
    return {int(r["dev_id"]): int(r["cnt"]) for r in rows if r["dev_id"] is not None}


def _default_focus_device_id() -> int | None:
    row = db.query_one("SELECT id FROM device WHERE name='A-AHU-203' AND is_enabled=1 LIMIT 1")
    if row is not None:
        return int(row["id"])
    row = db.query_one(
        "SELECT id FROM device WHERE is_enabled=1 "
        "ORDER BY (building_node_id IS NOT NULL) DESC, id ASC LIMIT 1"
    )
    return int(row["id"]) if row is not None else None


def _build_device_points_dict(device_id: int) -> dict[str, dict[str, Any]]:
    rows = db.query(
        "SELECT p.id, p.name, p.semantic_role, p.unit, p.display_decimals, p.data_type, "
        "       p.is_writable, p.write_min_val, p.write_max_val, p.min_write_level, "
        "       p.is_critical_control, p.mode_point_id, "
        "       rl.value, rl.ts, rl.quality "
        "FROM point p "
        "LEFT JOIN reading_latest rl ON rl.point_id = p.id "
        "WHERE p.device_id = ? AND p.is_enabled = 1 "
        "ORDER BY p.id ASC",
        (int(device_id),),
    )
    points: dict[str, dict[str, Any]] = {}
    for r in rows:
        role = str(r["semantic_role"] or "").strip()
        key = role if role else f"point_{int(r['id'])}"
        points[key] = {
            "id": int(r["id"]),
            "name": str(r["name"]),
            "semantic_role": role,
            "value": float(r["value"]) if r["value"] is not None else None,
            "ts": int(r["ts"]) if r["ts"] is not None else None,
            "quality": int(r["quality"]) if r["quality"] is not None else None,
            "unit": str(r["unit"] or ""),
            "display_decimals": int(r["display_decimals"] if r["display_decimals"] is not None else 1),
            "data_type": str(r["data_type"] or "f32"),
            "is_writable": int(r["is_writable"] or 0),
            "write_min_val": float(r["write_min_val"]) if r["write_min_val"] is not None else None,
            "write_max_val": float(r["write_max_val"]) if r["write_max_val"] is not None else None,
            "min_write_level": int(r["min_write_level"] if r["min_write_level"] is not None else 2),
            "is_critical_control": int(r["is_critical_control"] or 0),
            "mode_point_id": int(r["mode_point_id"]) if r["mode_point_id"] is not None else None,
        }
    return points


def _query_alarms(limit: int = 100) -> dict[str, Any]:
    rows = db.query(
        "SELECT s.id AS state_id, s.rule_id, s.target_key, s.state, s.last_value, "
        "       s.first_fired_at, s.last_fired_at, s.updated_at, "
        "       s.ack_status, s.ack_by, s.ack_at, s.ack_note, "
        "       r.name AS rule_name, r.severity, r.rule_type, "
        "       COALESCE(r.device_id, p.device_id) AS device_id, "
        "       d.name AS device_name, "
        "       bn.building_code AS b_code, fn.floor_no AS f_no, "
        "       dn.building_code AS dn_b_code, dn.floor_no AS dn_f_no "
        "FROM alert_state s "
        "JOIN alert_rule r ON r.id = s.rule_id "
        "LEFT JOIN point p ON p.id = r.point_id "
        "LEFT JOIN device d ON d.id = COALESCE(r.device_id, p.device_id) "
        "LEFT JOIN node bn ON bn.id = d.building_node_id "
        "LEFT JOIN node fn ON fn.id = d.floor_node_id "
        "LEFT JOIN node dn ON dn.id = d.node_id "
        "ORDER BY (s.state = 'firing') DESC, "
        "         (s.ack_status = 'UNACK') DESC, "
        "         COALESCE(s.last_fired_at, s.first_fired_at, s.updated_at) DESC, "
        "         s.id DESC "
        "LIMIT ?",
        (max(1, min(int(limit), 500)),),
    )
    items: list[dict[str, Any]] = []
    for r in rows:
        b_code = str(r["b_code"] or r["dn_b_code"] or "")
        f_no = str(r["f_no"] or r["dn_f_no"] or "")
        val_text = str(r["last_value"] or "")
        rule_name = str(r["rule_name"] or "")
        message = val_text if val_text else rule_name
        fired_at = r["last_fired_at"] or r["first_fired_at"] or r["updated_at"]
        items.append({
            "state_id": int(r["state_id"]),
            "rule_id": int(r["rule_id"]),
            "target_key": str(r["target_key"]),
            "rule_name": rule_name,
            "severity": str(r["severity"] or "warn"),
            "building_code": b_code,
            "floor_no": f_no,
            "device_id": int(r["device_id"]) if r["device_id"] is not None else None,
            "device_name": str(r["device_name"] or ""),
            "message": message,
            "value": val_text,
            "status": str(r["state"]),
            "ack_status": str(r["ack_status"] or "UNACK"),
            "ack_by": str(r["ack_by"] or ""),
            "ack_at": str(r["ack_at"] or ""),
            "ack_note": str(r["ack_note"] or ""),
            "fired_at": int(fired_at) if fired_at is not None else None,
        })

    unack_row = db.query_one(
        "SELECT COUNT(*) AS cnt FROM alert_state WHERE state='firing' AND ack_status='UNACK'"
    )
    firing_row = db.query_one(
        "SELECT COUNT(*) AS cnt FROM alert_state WHERE state='firing'"
    )
    return {
        "items": items,
        "unack_count": int(unack_row["cnt"]) if unack_row else 0,
        "firing_count": int(firing_row["cnt"]) if firing_row else 0,
    }


@router.get("/api/scada/tree", dependencies=[Depends(require_auth)])
def get_scada_tree() -> Any:
    """返回五栋五层空间树、五大专业设备分组及默认焦点设备 ID。"""
    now = int(time.time())
    latest_ts_map = _device_latest_ts_map()
    alarm_counts = _device_alarm_counts()

    b_rows = db.query(
        "SELECT id, name, building_code, sort_order FROM node "
        "WHERE is_active=1 AND building_code IN ('A','B','C','D','F') AND (floor_no='' OR floor_no IS NULL)"
    )
    b_by_code: dict[str, dict[str, Any]] = {}
    for row in b_rows:
        code = str(row["building_code"])
        if code not in b_by_code:
            b_by_code[code] = dict(row)

    f_rows = db.query(
        "SELECT id, parent_id, name, building_code, floor_no, map_image_path, sort_order "
        "FROM node WHERE is_active=1 AND floor_no != '' "
        "ORDER BY sort_order ASC, id ASC"
    )
    floors_by_parent: dict[int, list[dict[str, Any]]] = {}
    for row in f_rows:
        pid = int(row["parent_id"]) if row["parent_id"] is not None else 0
        floors_by_parent.setdefault(pid, []).append(dict(row))

    dev_rows = db.query(
        "SELECT id, name, node_id, building_node_id, floor_node_id, protocol, "
        "       equipment_type, template_id, is_controllable, is_enabled, last_ok_at, pos_x, pos_y "
        "FROM device WHERE is_enabled=1 ORDER BY id ASC"
    )

    devices_by_floor: dict[int, list[dict[str, Any]]] = {}
    disciplines: dict[str, list[dict[str, Any]]] = {k: [] for k in _DISCIPLINE_KEYS}

    for row in dev_rows:
        d = dict(row)
        dev_id = int(d["id"])
        online = _is_device_online(d, latest_ts_map, now)
        a_cnt = alarm_counts.get(dev_id, 0)
        summary = {
            "id": dev_id,
            "name": str(d["name"]),
            "equipment_type": str(d.get("equipment_type") or "generic"),
            "template_id": str(d.get("template_id") or ""),
            "protocol": str(d.get("protocol") or ""),
            "is_controllable": int(d.get("is_controllable") or 0),
            "online": online,
            "alarm_count": a_cnt,
            "pos_x": float(d.get("pos_x") or 0.0),
            "pos_y": float(d.get("pos_y") or 0.0),
        }
        floor_id = d.get("floor_node_id") or d.get("node_id")
        if floor_id is not None:
            devices_by_floor.setdefault(int(floor_id), []).append(summary)
        disc = _classify_discipline(d)
        disciplines[disc].append(summary)

    buildings_out: list[dict[str, Any]] = []
    for code in BUILDING_ORDER:
        b = b_by_code.get(code)
        if b is None:
            continue
        b_id = int(b["id"])
        b_floors: list[dict[str, Any]] = []
        b_dev_count = 0
        b_online_count = 0
        b_alarm_count = 0
        for fl in floors_by_parent.get(b_id, []):
            f_id = int(fl["id"])
            f_devs = devices_by_floor.get(f_id, [])
            f_alarm = sum(int(x["alarm_count"]) for x in f_devs)
            b_dev_count += len(f_devs)
            b_online_count += sum(1 for x in f_devs if x["online"])
            b_alarm_count += f_alarm
            b_floors.append({
                "id": f_id,
                "floor_no": str(fl["floor_no"]),
                "name": str(fl["name"]),
                "map_image_path": str(fl.get("map_image_path") or ""),
                "alarm_count": f_alarm,
                "devices": f_devs,
            })
        buildings_out.append({
            "id": b_id,
            "code": code,
            "name": str(b["name"]),
            "device_count": b_dev_count,
            "online_count": b_online_count,
            "alarm_count": b_alarm_count,
            "floors": b_floors,
        })

    return ok({
        "buildings": buildings_out,
        "disciplines": disciplines,
        "default_device_id": _default_focus_device_id(),
    })


@router.get("/api/scada/device/{device_id}", dependencies=[Depends(require_auth)])
def get_scada_device(device_id: int) -> Any:
    """返回单台设备详情、完整点位字典与关键点位近 24 条 Sparklines。"""
    dev_row = db.query_one("SELECT * FROM device WHERE id=?", (int(device_id),))
    if dev_row is None:
        return fail(f"设备 id={device_id} 不存在", 404)
    device = dict(dev_row)
    now = int(time.time())
    latest_ts_map = _device_latest_ts_map()
    alarm_counts = _device_alarm_counts()

    building_code = ""
    building_name = ""
    floor_no = ""
    floor_name = ""

    if device.get("building_node_id"):
        bn = db.query_one(
            "SELECT name, building_code FROM node WHERE id=?", (int(device["building_node_id"]),)
        )
        if bn is not None:
            building_name = str(bn["name"] or "")
            building_code = str(bn["building_code"] or "")
    if device.get("floor_node_id"):
        fn = db.query_one(
            "SELECT name, floor_no FROM node WHERE id=?", (int(device["floor_node_id"]),)
        )
        if fn is not None:
            floor_name = str(fn["name"] or "")
            floor_no = str(fn["floor_no"] or "")
    elif device.get("node_id"):
        dn = db.query_one(
            "SELECT name, building_code, floor_no FROM node WHERE id=?", (int(device["node_id"]),)
        )
        if dn is not None:
            floor_name = str(dn["name"] or "")
            floor_no = str(dn["floor_no"] or "")
            if not building_code:
                building_code = str(dn["building_code"] or "")

    points = _build_device_points_dict(int(device_id))

    sparklines: dict[str, list[dict[str, Any]]] = {}
    for role in SPARKLINE_ROLES:
        pt = points.get(role)
        if pt is None:
            continue
        hist_rows = db.query(
            "SELECT ts, value FROM reading WHERE point_id=? ORDER BY ts DESC LIMIT 24",
            (int(pt["id"]),),
        )
        sparklines[role] = [
            {"ts": int(r["ts"]), "value": float(r["value"])}
            for r in reversed(hist_rows)
        ]

    return ok({
        "device": {
            "id": int(device["id"]),
            "name": str(device["name"]),
            "equipment_type": str(device.get("equipment_type") or "generic"),
            "template_id": str(device.get("template_id") or ""),
            "protocol": str(device.get("protocol") or ""),
            "host": str(device.get("host") or ""),
            "port": int(device.get("port") or 0),
            "is_enabled": int(device.get("is_enabled") or 0),
            "is_controllable": int(device.get("is_controllable") or 0),
            "online": _is_device_online(device, latest_ts_map, now),
            "alarm_count": alarm_counts.get(int(device["id"]), 0),
            "last_ok_at": device.get("last_ok_at"),
            "pos_x": float(device.get("pos_x") or 0.0),
            "pos_y": float(device.get("pos_y") or 0.0),
            "remark": str(device.get("remark") or ""),
            "building_node_id": device.get("building_node_id"),
            "floor_node_id": device.get("floor_node_id"),
            "building_code": building_code,
            "building_name": building_name,
            "floor_no": floor_no,
            "floor_name": floor_name,
        },
        "points": points,
        "sparklines": sparklines,
    })


@router.get("/api/scada/device/{device_id}/history", dependencies=[Depends(require_auth)])
def get_scada_device_history(
    device_id: int,
    point_ids: str = "",
    minutes: int = 60,
) -> Any:
    """查询指定设备下若干点位的历史时间序列（默认 60 分钟，最大 1440 分钟）。"""
    dev_row = db.query_one("SELECT id, name FROM device WHERE id=?", (int(device_id),))
    if dev_row is None:
        return fail(f"设备 id={device_id} 不存在", 404)

    safe_minutes = max(1, min(int(minutes), 1440))
    since_ts = int(time.time()) - safe_minutes * 60

    requested_ids: list[int] = []
    if point_ids.strip():
        for raw in point_ids.split(","):
            raw = raw.strip()
            if not raw:
                continue
            try:
                requested_ids.append(int(raw))
            except ValueError:
                return fail(f"非法点位 ID: {raw}", 400)

    if requested_ids:
        placeholders = ",".join("?" for _ in requested_ids)
        pt_rows = db.query(
            f"SELECT id, name, semantic_role, unit FROM point "
            f"WHERE device_id=? AND id IN ({placeholders}) ORDER BY id ASC",
            (int(device_id), *requested_ids),
        )
    else:
        pt_rows = db.query(
            "SELECT id, name, semantic_role, unit FROM point "
            "WHERE device_id=? AND is_enabled=1 AND is_writable=0 ORDER BY id ASC LIMIT 6",
            (int(device_id),),
        )

    series: list[dict[str, Any]] = []
    for pt in pt_rows:
        pid = int(pt["id"])
        r_rows = db.query(
            "SELECT ts, value FROM reading WHERE point_id=? AND ts>=? ORDER BY ts ASC",
            (pid, since_ts),
        )
        series.append({
            "point_id": pid,
            "name": str(pt["name"]),
            "semantic_role": str(pt["semantic_role"] or ""),
            "unit": str(pt["unit"] or ""),
            "points": [{"ts": int(r["ts"]), "value": float(r["value"])} for r in r_rows],
        })

    return ok({
        "device_id": int(device_id),
        "device_name": str(dev_row["name"]),
        "minutes": safe_minutes,
        "since_ts": since_ts,
        "series": series,
    })


@router.get("/api/scada/alarms", dependencies=[Depends(require_auth)])
def get_scada_alarms(limit: int = 100) -> Any:
    """返回实时告警列表（含空间位置、设备信息与确认状态）及未确认计数。"""
    return ok(_query_alarms(limit=limit))


@router.get("/api/scada/architecture", dependencies=[Depends(require_auth)])
def get_scada_architecture() -> Any:
    """返回系统通信架构状态：协议分布、五大专业统计、协议节点列表、在线/离线统计与采集状态。"""
    now = int(time.time())
    latest_ts_map = _device_latest_ts_map()

    dev_rows = db.query(
        "SELECT id, name, equipment_type, protocol, host, port, is_enabled, last_ok_at "
        "FROM device WHERE is_enabled=1 ORDER BY id ASC"
    )
    proto_stats: dict[str, dict[str, Any]] = {}
    protocol_nodes: dict[str, list[dict[str, Any]]] = {}
    disciplines_summary: dict[str, dict[str, int]] = {
        k: {"total": 0, "online": 0, "offline": 0} for k in _DISCIPLINE_KEYS
    }
    total_devices = 0
    online_devices = 0

    for row in dev_rows:
        d = dict(row)
        total_devices += 1
        online = _is_device_online(d, latest_ts_map, now)
        if online:
            online_devices += 1
        proto = str(d.get("protocol") or "unknown")
        bucket = proto_stats.setdefault(proto, {"protocol": proto, "total": 0, "online": 0, "offline": 0})
        bucket["total"] += 1
        if online:
            bucket["online"] += 1
        else:
            bucket["offline"] += 1

        disc = _classify_discipline(d)
        disc_bucket = disciplines_summary.setdefault(disc, {"total": 0, "online": 0, "offline": 0})
        disc_bucket["total"] += 1
        if online:
            disc_bucket["online"] += 1
        else:
            disc_bucket["offline"] += 1

        protocol_nodes.setdefault(proto, []).append({
            "id": int(d["id"]),
            "name": str(d.get("name") or ""),
            "equipment_type": str(d.get("equipment_type") or ""),
            "host": str(d.get("host") or ""),
            "port": int(d.get("port") or 0),
            "online": online,
        })

    try:
        cfg = auth.load_config()
        data_mode = str(cfg.get("data_mode", "simulate"))
    except Exception:
        data_mode = "unknown"

    try:
        db_size_bytes = int(db.DB_PATH.stat().st_size) if db.DB_PATH.exists() else 0
    except OSError:
        db_size_bytes = 0

    last_row = db.query_one("SELECT MAX(ts) AS ts FROM reading_latest")
    last_reading_ts = int(last_row["ts"]) if last_row and last_row["ts"] is not None else None

    pt_row = db.query_one("SELECT COUNT(*) AS cnt FROM point WHERE is_enabled=1")
    total_points = int(pt_row["cnt"]) if pt_row else 0

    alarm_row = db.query_one("SELECT COUNT(*) AS cnt FROM alert_state WHERE state='firing'")
    active_alarms = int(alarm_row["cnt"]) if alarm_row else 0

    return ok({
        "data_mode": data_mode,
        "db_size_bytes": db_size_bytes,
        "last_reading_ts": last_reading_ts,
        "total_devices": total_devices,
        "online_devices": online_devices,
        "offline_devices": total_devices - online_devices,
        "total_points": total_points,
        "active_alarms": active_alarms,
        "protocols": sorted(proto_stats.values(), key=lambda x: x["protocol"]),
        "disciplines_summary": disciplines_summary,
        "protocol_nodes": protocol_nodes,
    })


def _floor_maps_dir() -> Path:
    return settings.data_dir() / "floor_maps"


def _map_url_for_path(map_image_path: Any) -> str:
    raw = str(map_image_path or "").strip()
    if raw and _SAFE_MAP_FILENAME_RE.match(raw):
        return f"/api/scada/maps/{raw}"
    return ""


def _load_site_nodes_layout() -> dict[str, dict[str, float]]:
    merged: dict[str, dict[str, float]] = {
        code: {"pos_x": float(pos["pos_x"]), "pos_y": float(pos["pos_y"])}
        for code, pos in DEFAULT_SITE_NODES.items()
    }
    row = db.query_one("SELECT layout_json FROM scada_view WHERE code='site_overview' LIMIT 1")
    if row is None or not row["layout_json"]:
        return merged
    try:
        parsed = json.loads(str(row["layout_json"]))
    except (TypeError, ValueError):
        return merged
    nodes = parsed.get("nodes") if isinstance(parsed, dict) else None
    if isinstance(nodes, dict):
        for code, pos in nodes.items():
            c = str(code).upper()
            if c in merged and isinstance(pos, dict):
                try:
                    merged[c] = {
                        "pos_x": max(0.0, min(100.0, float(pos["pos_x"]))),
                        "pos_y": max(0.0, min(100.0, float(pos["pos_y"]))),
                    }
                except (KeyError, TypeError, ValueError):
                    continue
    return merged


def _device_role_latest_map(device_ids: list[int]) -> dict[int, dict[str, dict[str, Any]]]:
    if not device_ids:
        return {}
    placeholders = ",".join("?" for _ in device_ids)
    rows = db.query(
        f"SELECT p.device_id, p.semantic_role, p.unit, p.display_decimals, rl.value "
        f"FROM point p "
        f"LEFT JOIN reading_latest rl ON rl.point_id = p.id "
        f"WHERE p.device_id IN ({placeholders}) AND p.is_enabled = 1 AND p.semantic_role != ''",
        tuple(device_ids),
    )
    out: dict[int, dict[str, dict[str, Any]]] = {}
    for r in rows:
        did = int(r["device_id"])
        role = str(r["semantic_role"])
        out.setdefault(did, {})[role] = {
            "value": float(r["value"]) if r["value"] is not None else None,
            "unit": str(r["unit"] or ""),
            "decimals": int(r["display_decimals"] if r["display_decimals"] is not None else 1),
        }
    return out


def _infer_running_and_fault(
    role_map: dict[str, dict[str, Any]],
    online: bool,
) -> tuple[bool, bool]:
    run_roles = (
        "run",
        "sf_run",
        "fan_run",
        "pump_1_run",
        "pump_2_run",
        "raw_pump_run",
        "hp_pump_run",
        "lift_pump_run",
        "breaker_state",
    )
    fault_roles = (
        "fault",
        "sf_fault",
        "rf_fault",
        "fan_fault",
        "freeze_alarm",
        "trip_fault",
        "fire_pump_fault",
        "leak_zone_alarm",
        "bypass_alarm",
        "gen_fault",
    )

    run_vals = [
        role_map[r]["value"]
        for r in run_roles
        if r in role_map and role_map[r]["value"] is not None
    ]
    is_running = any(v >= 0.5 for v in run_vals) if run_vals else online

    fault_vals = [
        role_map[r]["value"]
        for r in fault_roles
        if r in role_map and role_map[r]["value"] is not None
    ]
    has_fault = any(v >= 0.5 for v in fault_vals)
    return is_running, has_fault


def _validate_map_payload(filename: str, content_base64: str) -> tuple[str, bytes] | tuple[None, str]:
    clean_name = Path(str(filename or "")).name.strip()
    if "." not in clean_name:
        return None, "文件名缺少扩展名"
    ext = clean_name.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_MAP_EXTS:
        return None, f"不支持的底图格式 .{ext}，仅允许 svg/png/jpg/jpeg/webp"

    raw_b64 = str(content_base64 or "").strip()
    if raw_b64.startswith("data:") and "," in raw_b64:
        raw_b64 = raw_b64.split(",", 1)[1].strip()
    if not raw_b64:
        return None, "底图内容不能为空"
    try:
        data = base64.b64decode(raw_b64, validate=True)
    except (binascii.Error, ValueError):
        return None, "底图 Base64 编码非法"

    if not data:
        return None, "底图文件内容为空"
    if len(data) > MAX_MAP_SIZE_BYTES:
        return None, f"底图体积超过限制（最大 {MAX_MAP_SIZE_BYTES // (1024 * 1024)} MB）"

    if ext == "png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            return None, "PNG 文件头校验失败"
    elif ext in ("jpg", "jpeg"):
        if not data.startswith(b"\xff\xd8\xff"):
            return None, "JPEG 文件头校验失败"
    elif ext == "webp":
        if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
            return None, "WebP 文件头校验失败"
    elif ext == "svg":
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return None, "SVG 必须为合法 UTF-8 文本"
        if "<svg" not in text.lower():
            return None, "文件内容不是有效的 SVG 文档"
        if _SVG_DANGEROUS_RE.search(text):
            return None, "SVG 包含不安全脚本或事件属性，已拒绝上传"

    return ext, data


@router.get("/api/scada/overview", dependencies=[Depends(require_auth)])
def get_scada_overview() -> Any:
    """返回园区 L0 总览：园区底图、五栋厂房百分比坐标与运行/告警/功率聚合。"""
    now = int(time.time())
    latest_ts_map = _device_latest_ts_map()
    alarm_counts = _device_alarm_counts()
    nodes_layout = _load_site_nodes_layout()

    site_row = db.query_one(
        "SELECT id, name, map_image_path FROM node "
        "WHERE building_code='SITE' AND parent_id IS NULL LIMIT 1"
    )
    site_node_id = int(site_row["id"]) if site_row is not None else None
    site_map_url = _map_url_for_path(site_row["map_image_path"]) if site_row is not None else ""

    b_rows = db.query(
        "SELECT id, name, building_code, sort_order FROM node "
        "WHERE is_active=1 AND building_code IN ('A','B','C','D','F') AND (floor_no='' OR floor_no IS NULL)"
    )
    b_by_code = {str(r["building_code"]): dict(r) for r in b_rows}

    f_rows = db.query(
        "SELECT id, parent_id, name, building_code, floor_no, map_image_path, sort_order "
        "FROM node WHERE is_active=1 AND floor_no != '' ORDER BY sort_order ASC, id ASC"
    )
    floors_by_parent: dict[int, list[dict[str, Any]]] = {}
    for r in f_rows:
        pid = int(r["parent_id"]) if r["parent_id"] is not None else 0
        floors_by_parent.setdefault(pid, []).append(dict(r))

    dev_rows = db.query(
        "SELECT id, name, node_id, building_node_id, floor_node_id, protocol, "
        "       equipment_type, is_enabled, last_ok_at "
        "FROM device WHERE is_enabled=1 ORDER BY id ASC"
    )
    dev_ids = [int(r["id"]) for r in dev_rows]
    role_latest = _device_role_latest_map(dev_ids)

    devs_by_floor: dict[int, list[dict[str, Any]]] = {}
    for r in dev_rows:
        d = dict(r)
        fid = d.get("floor_node_id") or d.get("node_id")
        if fid is not None:
            devs_by_floor.setdefault(int(fid), []).append(d)

    buildings_out: list[dict[str, Any]] = []
    for code in BUILDING_ORDER:
        b = b_by_code.get(code)
        if b is None:
            continue
        b_id = int(b["id"])
        pos = nodes_layout.get(code, DEFAULT_SITE_NODES[code])
        b_dev_count = 0
        b_run_count = 0
        b_alarm_count = 0
        b_power_kw = 0.0
        floors_summary: list[dict[str, Any]] = []

        for fl in floors_by_parent.get(b_id, []):
            f_id = int(fl["id"])
            f_devs = devs_by_floor.get(f_id, [])
            f_alarm = 0
            for d in f_devs:
                did = int(d["id"])
                b_dev_count += 1
                online = _is_device_online(d, latest_ts_map, now)
                rmap = role_latest.get(did, {})
                is_run, _ = _infer_running_and_fault(rmap, online)
                if is_run:
                    b_run_count += 1
                a_cnt = alarm_counts.get(did, 0)
                f_alarm += a_cnt
                b_alarm_count += a_cnt
                pwr = rmap.get("power_kw", {}).get("value")
                if pwr is not None:
                    b_power_kw += float(pwr)
            floors_summary.append({
                "id": f_id,
                "floor_no": str(fl["floor_no"]),
                "name": str(fl["name"]),
                "device_count": len(f_devs),
                "alarm_count": f_alarm,
                "map_url": _map_url_for_path(fl.get("map_image_path")),
            })

        buildings_out.append({
            "id": b_id,
            "code": code,
            "name": str(b["name"]),
            "pos_x": float(pos["pos_x"]),
            "pos_y": float(pos["pos_y"]),
            "device_count": b_dev_count,
            "running_count": b_run_count,
            "alarm_count": b_alarm_count,
            "power_kw": round(b_power_kw, 1),
            "floors": floors_summary,
        })

    return ok({
        "site_node_id": site_node_id,
        "site_map_url": site_map_url,
        "buildings": buildings_out,
    })


@router.get("/api/scada/floor/{floor_node_id}", dependencies=[Depends(require_auth)])
def get_scada_floor(floor_node_id: int) -> Any:
    """返回指定楼层详情、自定义底图 URL 及该层全部设备坐标与摘要实时指标。"""
    fl_row = db.query_one(
        "SELECT id, parent_id, name, building_code, floor_no, map_image_path "
        "FROM node WHERE id=? LIMIT 1",
        (int(floor_node_id),),
    )
    if fl_row is None:
        return fail(f"楼层节点 id={floor_node_id} 不存在", 404)

    building_code = str(fl_row["building_code"] or "")
    building_name = ""
    if fl_row["parent_id"] is not None:
        bn = db.query_one(
            "SELECT name, building_code FROM node WHERE id=? LIMIT 1",
            (int(fl_row["parent_id"]),),
        )
        if bn is not None:
            building_name = str(bn["name"] or "")
            if not building_code:
                building_code = str(bn["building_code"] or "")

    now = int(time.time())
    latest_ts_map = _device_latest_ts_map()
    alarm_counts = _device_alarm_counts()

    dev_rows = db.query(
        "SELECT id, name, equipment_type, template_id, protocol, is_enabled, last_ok_at, pos_x, pos_y "
        "FROM device "
        "WHERE is_enabled=1 AND (floor_node_id=? OR (floor_node_id IS NULL AND node_id=?)) "
        "ORDER BY id ASC",
        (int(floor_node_id), int(floor_node_id)),
    )
    dev_ids = [int(r["id"]) for r in dev_rows]
    role_latest = _device_role_latest_map(dev_ids)

    devices_out: list[dict[str, Any]] = []
    for r in dev_rows:
        d = dict(r)
        did = int(d["id"])
        eq_type = str(d.get("equipment_type") or "generic")
        online = _is_device_online(d, latest_ts_map, now)
        rmap = role_latest.get(did, {})
        is_running, has_fault = _infer_running_and_fault(rmap, online)

        metrics: list[dict[str, Any]] = []
        for role, label in _SUMMARY_METRIC_SPECS.get(eq_type, ()):
            info = rmap.get(role)
            if info is None:
                continue
            metrics.append({
                "role": role,
                "label": label,
                "value": info["value"],
                "unit": info["unit"],
                "decimals": info["decimals"],
            })

        devices_out.append({
            "id": did,
            "name": str(d["name"]),
            "equipment_type": eq_type,
            "pos_x": float(d.get("pos_x") or 0.0),
            "pos_y": float(d.get("pos_y") or 0.0),
            "is_running": is_running,
            "has_fault": has_fault,
            "alarm_count": alarm_counts.get(did, 0),
            "summary_metrics": metrics,
        })

    return ok({
        "floor_node_id": int(fl_row["id"]),
        "building_code": building_code,
        "building_name": building_name,
        "floor_no": str(fl_row["floor_no"] or ""),
        "floor_name": str(fl_row["name"] or ""),
        "map_url": _map_url_for_path(fl_row["map_image_path"]),
        "devices": devices_out,
    })


@router.post("/api/scada/maps/{node_id}")
def upload_scada_map(
    node_id: int,
    payload: MapUploadIn,
    user: dict[str, Any] = Depends(require_level(3)),
) -> Any:
    """上传或热替换园区/楼层底图（需 L3+，JSON Base64 传输，严格校验扩展名/魔数/大小与 SVG XSS）。"""
    node_row = db.query_one(
        "SELECT id, name, map_image_path FROM node WHERE id=? LIMIT 1",
        (int(node_id),),
    )
    if node_row is None:
        return fail(f"节点 id={node_id} 不存在", 404)

    ext_or_none, data_or_err = _validate_map_payload(payload.filename, payload.content_base64)
    if ext_or_none is None:
        return fail(str(data_or_err), 400)

    ext = ext_or_none
    raw_bytes = data_or_err
    assert isinstance(raw_bytes, bytes)

    maps_dir = _floor_maps_dir()
    maps_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"node_{int(node_id)}.{ext}"
    target_path = maps_dir / stored_name

    # 若之前存过不同扩展名的旧底图，安全清理避免残留
    old_name = str(node_row["map_image_path"] or "").strip()
    if old_name and old_name != stored_name and _SAFE_MAP_FILENAME_RE.match(old_name):
        old_path = maps_dir / old_name
        try:
            if old_path.is_file():
                old_path.unlink()
        except OSError:
            pass

    target_path.write_bytes(raw_bytes)
    db.execute("UPDATE node SET map_image_path=? WHERE id=?", (stored_name, int(node_id)))
    db.log_event(
        "info",
        "api",
        "SCADA_MAP_UPLOAD",
        f"节点 {node_id}（{node_row['name']}）更新底图 {stored_name}，操作人 {user.get('username', '')}",
        ref_id=int(node_id),
    )
    return ok({
        "node_id": int(node_id),
        "map_url": f"/api/scada/maps/{stored_name}",
    })


@router.delete("/api/scada/maps/{node_id}")
def delete_scada_map(
    node_id: int,
    user: dict[str, Any] = Depends(require_level(3)),
) -> Any:
    """删除节点自定义底图并恢复默认内置矢量底图（需 L3+）。"""
    node_row = db.query_one(
        "SELECT id, name, map_image_path FROM node WHERE id=? LIMIT 1",
        (int(node_id),),
    )
    if node_row is None:
        return fail(f"节点 id={node_id} 不存在", 404)

    old_name = str(node_row["map_image_path"] or "").strip()
    if old_name and _SAFE_MAP_FILENAME_RE.match(old_name):
        old_path = _floor_maps_dir() / old_name
        try:
            if old_path.is_file():
                old_path.unlink()
        except OSError:
            pass

    db.execute("UPDATE node SET map_image_path='' WHERE id=?", (int(node_id),))
    db.log_event(
        "info",
        "api",
        "SCADA_MAP_DELETE",
        f"节点 {node_id}（{node_row['name']}）已删除自定义底图，操作人 {user.get('username', '')}",
        ref_id=int(node_id),
    )
    return ok({
        "node_id": int(node_id),
        "map_url": "",
    })


@router.get("/api/scada/maps/{filename}", dependencies=[Depends(require_auth)])
def get_scada_map_file(filename: str) -> Any:
    """安全读取已上传底图（严格文件名正则防目录穿越，SVG 强制 sandbox 响应头）。"""
    if not _SAFE_MAP_FILENAME_RE.match(filename):
        return fail("非法底图文件名", 400)
    maps_dir = _floor_maps_dir().resolve()
    target = (maps_dir / filename).resolve()
    if target.parent != maps_dir or not target.is_file():
        return fail("底图文件不存在", 404)

    ext = filename.rsplit(".", 1)[-1].lower()
    media_type = ALLOWED_MAP_EXTS.get(ext, "application/octet-stream")
    headers: dict[str, str] = {"Cache-Control": "no-cache"}
    if ext == "svg":
        headers["Content-Security-Policy"] = "sandbox"
    return FileResponse(path=target, media_type=media_type, headers=headers)


@router.put("/api/scada/layout/devices")
def update_scada_devices_layout(
    payload: DeviceLayoutBatchIn,
    user: dict[str, Any] = Depends(require_level(3)),
) -> Any:
    """批量保存平面图上设备的拖拽百分比坐标（0~100，需 L3+）。"""
    if not payload.items:
        return fail("坐标列表不能为空", 400)
    for item in payload.items:
        if not (0.0 <= item.pos_x <= 100.0 and 0.0 <= item.pos_y <= 100.0):
            return fail(f"设备 id={item.device_id} 坐标越界，必须在 0~100 之间", 400)

    updated = 0
    with db.transaction() as conn:
        for item in payload.items:
            cur = conn.execute(
                "UPDATE device SET pos_x=?, pos_y=? WHERE id=?",
                (round(float(item.pos_x), 2), round(float(item.pos_y), 2), int(item.device_id)),
            )
            updated += cur.rowcount
    db.log_event(
        "info",
        "api",
        "SCADA_LAYOUT_DEVICES",
        f"批量更新 {updated} 台设备平面图坐标，操作人 {user.get('username', '')}",
    )
    return ok({"updated": updated})


@router.put("/api/scada/layout/nodes")
def update_scada_nodes_layout(
    payload: NodeLayoutBatchIn,
    user: dict[str, Any] = Depends(require_level(3)),
) -> Any:
    """保存园区 L0 总览五栋建筑坐标到 scada_view（code='site_overview'，需 L3+）。"""
    if not payload.items:
        return fail("建筑坐标列表不能为空", 400)

    nodes_map = _load_site_nodes_layout()
    for item in payload.items:
        code = str(item.code or "").strip().upper()
        if code not in BUILDING_ORDER:
            return fail(f"非法楼栋编号: {item.code}", 400)
        if not (0.0 <= item.pos_x <= 100.0 and 0.0 <= item.pos_y <= 100.0):
            return fail(f"楼栋 {code} 坐标越界，必须在 0~100 之间", 400)
        nodes_map[code] = {
            "pos_x": round(float(item.pos_x), 2),
            "pos_y": round(float(item.pos_y), 2),
        }

    layout_json = json.dumps({"nodes": nodes_map}, ensure_ascii=False)
    site_row = db.query_one(
        "SELECT id FROM node WHERE building_code='SITE' AND parent_id IS NULL LIMIT 1"
    )
    site_id = int(site_row["id"]) if site_row is not None else None

    with db.transaction() as conn:
        exists = conn.execute(
            "SELECT id FROM scada_view WHERE code='site_overview' LIMIT 1"
        ).fetchone()
        if exists is not None:
            conn.execute(
                "UPDATE scada_view SET layout_json=?, updated_at=datetime('now') WHERE id=?",
                (layout_json, int(exists["id"])),
            )
        else:
            conn.execute(
                "INSERT INTO scada_view (code, name, view_type, node_id, layout_json, is_demo) "
                "VALUES ('site_overview', '园区总览', 'site_overview', ?, ?, 0)",
                (site_id, layout_json),
            )
    db.log_event(
        "info",
        "api",
        "SCADA_LAYOUT_NODES",
        f"更新园区五栋坐标布局，操作人 {user.get('username', '')}",
    )
    return ok({"nodes": nodes_map})


@router.get("/api/scada/system/chiller-plant", dependencies=[Depends(require_auth)])
def get_scada_chiller_plant(building_code: str = "A") -> Any:
    """L2 冷站群控总图聚合接口：按楼栋聚合冰机、水泵换热站、冷却塔实时点位与整站能效。"""
    b_code = str(building_code or "A").strip().upper() or "A"
    now = int(time.time())
    latest_ts_map = _device_latest_ts_map()
    alarm_counts = _device_alarm_counts()

    rows = db.query(
        "SELECT d.id, d.name, d.equipment_type, d.template_id, d.protocol, "
        "       d.is_enabled, d.last_ok_at, d.pos_x, d.pos_y, "
        "       COALESCE(fn.floor_no, dn.floor_no, '') AS floor_no "
        "FROM device d "
        "LEFT JOIN node bn ON bn.id = d.building_node_id "
        "LEFT JOIN node fn ON fn.id = d.floor_node_id "
        "LEFT JOIN node dn ON dn.id = d.node_id "
        "WHERE d.is_enabled = 1 "
        "  AND d.equipment_type IN ('chiller', 'pump_station', 'cooling_tower') "
        "  AND COALESCE(bn.building_code, dn.building_code, '') = ? "
        "ORDER BY d.id ASC",
        (b_code,),
    )

    chillers: list[dict[str, Any]] = []
    pump_stations: list[dict[str, Any]] = []
    cooling_towers: list[dict[str, Any]] = []

    total_power_kw = 0.0
    cop_vals: list[float] = []
    chw_supply_vals: list[float] = []
    chw_return_vals: list[float] = []
    cw_supply_vals: list[float] = []
    cw_return_vals: list[float] = []

    for r in rows:
        d = dict(r)
        did = int(d["id"])
        eq_type = str(d["equipment_type"])
        pts = _build_device_points_dict(did)
        entry = {
            "id": did,
            "name": str(d["name"]),
            "equipment_type": eq_type,
            "floor_no": str(d["floor_no"] or ""),
            "online": _is_device_online(d, latest_ts_map, now),
            "alarm_count": alarm_counts.get(did, 0),
            "points": pts,
        }
        pwr = pts.get("power_kw", {}).get("value")
        if pwr is not None:
            total_power_kw += float(pwr)

        if eq_type == "chiller":
            chillers.append(entry)
            cop_v = pts.get("cop", {}).get("value")
            if cop_v is not None and float(cop_v) > 0:
                cop_vals.append(float(cop_v))
            for role, bucket in (
                ("chw_supply_t", chw_supply_vals),
                ("chw_return_t", chw_return_vals),
                ("cw_supply_t", cw_supply_vals),
                ("cw_return_t", cw_return_vals),
            ):
                v = pts.get(role, {}).get("value")
                if v is not None:
                    bucket.append(float(v))
        elif eq_type == "pump_station":
            pump_stations.append(entry)
        elif eq_type == "cooling_tower":
            cooling_towers.append(entry)

    # 若该栋无冰机，则回退水泵二次侧温与冷却塔进出水温
    if not chw_supply_vals:
        for p in pump_stations:
            v = p["points"].get("sec_supply_t", {}).get("value")
            if v is not None:
                chw_supply_vals.append(float(v))
    if not chw_return_vals:
        for p in pump_stations:
            v = p["points"].get("sec_return_t", {}).get("value")
            if v is not None:
                chw_return_vals.append(float(v))
    if not cw_supply_vals:
        for ct in cooling_towers:
            v = ct["points"].get("outlet_temp", {}).get("value")
            if v is not None:
                cw_supply_vals.append(float(v))
    if not cw_return_vals:
        for ct in cooling_towers:
            v = ct["points"].get("inlet_temp", {}).get("value")
            if v is not None:
                cw_return_vals.append(float(v))

    def _avg(vals: list[float], decimals: int = 1) -> float | None:
        return round(sum(vals) / len(vals), decimals) if vals else None

    return ok({
        "building_code": b_code,
        "chillers": chillers,
        "pump_stations": pump_stations,
        "cooling_towers": cooling_towers,
        "total_power_kw": round(total_power_kw, 1),
        "avg_cop": _avg(cop_vals, 2),
        "chw_supply_t": _avg(chw_supply_vals, 1),
        "chw_return_t": _avg(chw_return_vals, 1),
        "cw_supply_t": _avg(cw_supply_vals, 1),
        "cw_return_t": _avg(cw_return_vals, 1),
    })


@router.get("/api/scada/system/air-station", dependencies=[Depends(require_auth)])
def get_scada_air_station(building_code: str = "A") -> Any:
    """L2 空压与气体站总图聚合接口：按楼栋聚合空压机与制氮机实时数据（功率/母管压力/露点/纯度）。"""
    b_code = str(building_code or "A").strip().upper() or "A"
    now = int(time.time())
    latest_ts_map = _device_latest_ts_map()
    alarm_counts = _device_alarm_counts()

    rows = db.query(
        "SELECT d.id, d.name, d.equipment_type, d.template_id, d.protocol, "
        "       d.is_enabled, d.last_ok_at, d.pos_x, d.pos_y, "
        "       COALESCE(fn.floor_no, dn.floor_no, '') AS floor_no "
        "FROM device d "
        "LEFT JOIN node bn ON bn.id = d.building_node_id "
        "LEFT JOIN node fn ON fn.id = d.floor_node_id "
        "LEFT JOIN node dn ON dn.id = d.node_id "
        "WHERE d.is_enabled = 1 "
        "  AND d.equipment_type IN ('air_compressor', 'gas_station') "
        "  AND COALESCE(bn.building_code, dn.building_code, '') = ? "
        "ORDER BY d.id ASC",
        (b_code,),
    )

    air_compressors: list[dict[str, Any]] = []
    gas_stations: list[dict[str, Any]] = []
    devices: list[dict[str, Any]] = []

    total_power_kw = 0.0
    header_press_vals: list[float] = []
    dew_vals: list[float] = []
    n2_purity_vals: list[float] = []
    n2_flow_vals: list[float] = []
    n2_dew_vals: list[float] = []

    for r in rows:
        d = dict(r)
        did = int(d["id"])
        eq_type = str(d["equipment_type"])
        pts = _build_device_points_dict(did)
        entry = {
            "id": did,
            "name": str(d["name"]),
            "equipment_type": eq_type,
            "floor_no": str(d["floor_no"] or ""),
            "online": _is_device_online(d, latest_ts_map, now),
            "alarm_count": alarm_counts.get(did, 0),
            "points": pts,
        }
        devices.append(entry)

        pwr = pts.get("power_kw", {}).get("value")
        if pwr is not None:
            total_power_kw += float(pwr)

        if eq_type == "air_compressor":
            air_compressors.append(entry)
            hp = pts.get("header_press", {}).get("value")
            if hp is not None:
                header_press_vals.append(float(hp))
            dew = pts.get("dryer_dew_t", {}).get("value")
            if dew is not None:
                dew_vals.append(float(dew))
        elif eq_type == "gas_station":
            gas_stations.append(entry)
            pur = pts.get("n2_purity", {}).get("value")
            if pur is not None:
                n2_purity_vals.append(float(pur))
            flw = pts.get("flow_nm3h", {}).get("value")
            if flw is not None:
                n2_flow_vals.append(float(flw))
            n2_dew = pts.get("dew_temp", {}).get("value")
            if n2_dew is not None:
                n2_dew_vals.append(float(n2_dew))

    if not header_press_vals:
        for g in gas_stations:
            hp = g["points"].get("header_press", {}).get("value")
            if hp is not None:
                header_press_vals.append(float(hp))

    def _avg(vals: list[float], decimals: int = 2) -> float | None:
        return round(sum(vals) / len(vals), decimals) if vals else None

    return ok({
        "building_code": b_code,
        "air_compressors": air_compressors,
        "gas_stations": gas_stations,
        "devices": devices,
        "total_power_kw": round(total_power_kw, 1),
        "header_press": _avg(header_press_vals, 2),
        "dryer_dew_t": _avg(dew_vals, 1),
        "n2_purity": _avg(n2_purity_vals, 2),
        "n2_flow_nm3h": round(sum(n2_flow_vals), 1) if n2_flow_vals else None,
        "n2_dew_temp": _avg(n2_dew_vals, 1),
    })


def _authenticate_ws(websocket: WebSocket) -> bool:
    """校验 WebSocket 连接鉴权：Cookie Session 或 query 只读 token。"""
    if auth.current_user(websocket):  # type: ignore[arg-type]
        return True
    token = str(websocket.query_params.get("token") or "").strip()
    if token and auth.verify_token(token) is not None:
        return True
    return False


def _build_ws_payload(device_id: int | None) -> dict[str, Any]:
    target_id = device_id if device_id is not None else _default_focus_device_id()
    points = _build_device_points_dict(target_id) if target_id is not None else {}
    alarm_info = _query_alarms(limit=10)
    return {
        "type": "telemetry",
        "ts": int(time.time()),
        "device_id": target_id,
        "points": points,
        "unack_count": alarm_info["unack_count"],
        "alarms": alarm_info["items"],
    }


@router.websocket("/api/ws/telemetry")
async def ws_telemetry(websocket: WebSocket) -> None:
    """实时遥测推送：鉴权失败直接 4401 拒绝；支持 {"device_id": N} 切换设备，每 1.5s 推送。"""
    if not _authenticate_ws(websocket):
        await websocket.close(code=4401)
        return

    await websocket.accept()

    raw_dev = websocket.query_params.get("device_id")
    current_device_id: int | None = None
    if raw_dev:
        try:
            current_device_id = int(raw_dev)
        except ValueError:
            current_device_id = None

    try:
        while True:
            payload = await asyncio.to_thread(_build_ws_payload, current_device_id)
            await websocket.send_json(payload)
            try:
                msg = await asyncio.wait_for(websocket.receive_json(), timeout=WS_PUSH_INTERVAL_SEC)
                if isinstance(msg, dict) and "device_id" in msg and msg["device_id"] is not None:
                    try:
                        current_device_id = int(msg["device_id"])
                    except (TypeError, ValueError):
                        pass
            except asyncio.TimeoutError:
                continue
    except (WebSocketDisconnect, asyncio.CancelledError):
        return


@router.get("/api/scada/stream", dependencies=[Depends(require_auth)])
async def stream_scada_telemetry(
    request: Request,
    device_id: int | None = None,
    once: int = 0,
) -> StreamingResponse:
    """轻量 SSE 实时遥测流（零第三方依赖），每 1.5s 推送与 WS 同构的实时快照。"""

    async def event_gen() -> AsyncIterator[str]:
        try:
            while True:
                if await request.is_disconnected():
                    break
                payload = await asyncio.to_thread(_build_ws_payload, device_id)
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                if once:
                    break
                await asyncio.sleep(WS_PUSH_INTERVAL_SEC)
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


__all__ = ["router"]
