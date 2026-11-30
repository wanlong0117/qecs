"""SCADA HMI 实时监控 API 与 WebSocket 遥测推送。

路由清单：
- GET /api/scada/tree                     五栋五层空间树 + 五大专业设备分组 + 默认焦点设备
- GET /api/scada/device/{device_id}       单设备详情 + 完整语义点位字典 + 近 24 点 Sparklines
- GET /api/scada/device/{device_id}/history 多点位历史曲线（1~1440 分钟）
- GET /api/scada/alarms                   实时告警列表与未确认计数
- GET /api/scada/architecture             通信架构与协议在线状态概览
- GET /api/scada/stream                   SSE 1.5 秒周期实时推送（零第三方依赖，WS 不可用时无缝承接）
- WS  /api/ws/telemetry                   1.5 秒周期推送焦点设备快照与最新告警（支持热切设备）
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

import auth
import db
from auth import require_auth
from schemas import fail, ok

router = APIRouter(tags=["scada"])

BUILDING_ORDER: tuple[str, ...] = ("A", "B", "C", "D", "F")
SPARKLINE_ROLES: tuple[str, ...] = (
    "supply_temp",
    "supply_rh",
    "cw_valve_fb",
    "sf_freq_fb",
    "room_dp",
    "hepa_dp",
)
ONLINE_STALE_SEC: int = 900
WS_PUSH_INTERVAL_SEC: float = 1.5

_DISCIPLINE_KEYS: tuple[str, ...] = (
    "hvac",
    "chiller_plant",
    "power_gas",
    "water",
    "electrical",
)


def _classify_discipline(device: dict[str, Any]) -> str:
    eq = str(device.get("equipment_type") or "").lower()
    name = str(device.get("name") or "")
    if eq in ("ahu", "fcu", "hvac", "exhaust", "mau", "ffu") or "AHU" in name.upper():
        return "hvac"
    if eq in ("chiller", "cooling_tower", "pump", "chiller_plant") or "冷却塔" in name or "冷机" in name:
        return "chiller_plant"
    if eq in ("compressor", "boiler", "gas", "power_gas", "cda") or "空压" in name or "注塑" in name:
        return "power_gas"
    if eq in ("water", "ro", "edi", "drain") or "纯水" in name or "排水" in name:
        return "water"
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
    """返回系统通信架构状态：协议分布、在线/离线统计、运行模式、库大小与最近采集时间。"""
    now = int(time.time())
    latest_ts_map = _device_latest_ts_map()

    dev_rows = db.query(
        "SELECT id, protocol, is_enabled, last_ok_at FROM device WHERE is_enabled=1"
    )
    proto_stats: dict[str, dict[str, Any]] = {}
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
