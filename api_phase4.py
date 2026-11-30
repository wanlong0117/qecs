"""SCADA Phase 4 后端 API 与后台错峰排程引擎。

路由清单（全部挂载在 /api/scada，统一 require_auth）：
- GET    /api/scada/points/template                下载 UTF-8 BOM 标准点表 CSV 模板
- GET    /api/scada/points/export                  导出当前 SCADA 设备与点位 CSV（支持栋/层/设备类型筛选）
- POST   /api/scada/points/import                  批量导入点表 CSV（L3+，JSON 传 csv_text，支持 dry_run 预演）
- GET    /api/scada/schedules                      查询按栋/按楼层排程列表
- POST   /api/scada/schedules                      新建错峰排程（L2+）
- PUT    /api/scada/schedules/{schedule_id}        更新排程字段或启停开关（L2+）
- DELETE /api/scada/schedules/{schedule_id}        删除排程（L2+）
- POST   /api/scada/schedules/{schedule_id}/run-now 立即执行一次错峰启停（L2+）

后台协程：
- run_schedule_loop(stop_event)                    每 30 秒扫描启用排程，按星期与 HH:MM 错峰执行
"""
from __future__ import annotations

import asyncio
import csv
import io
import math
import re
import sqlite3
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import Response
from pydantic import BaseModel

import control
import db
from auth import require_auth, require_level
from logging_config import get_logger
from schemas import fail, ok
from settings import PROTOCOLS, S7_PROTOCOL, TYPE_COUNT
from siemens_s7 import format_s7_address

logger = get_logger("api_phase4")

router = APIRouter(
    prefix="/api/scada",
    tags=["scada-phase4"],
    dependencies=[Depends(require_auth)],
)

CSV_COLUMNS: tuple[str, ...] = (
    "building_code",
    "floor_no",
    "device_name",
    "equipment_type",
    "protocol",
    "host",
    "port",
    "point_name",
    "semantic_role",
    "reg_addr",
    "data_type",
    "unit",
    "scale",
    "is_writable",
    "write_min_val",
    "write_max_val",
    "min_write_level",
    "is_critical_control",
)

REQUIRED_CSV_COLUMNS: tuple[str, ...] = (
    "building_code",
    "floor_no",
    "device_name",
    "equipment_type",
    "protocol",
    "host",
    "point_name",
    "reg_addr",
    "data_type",
)

VALID_EQUIPMENT_TYPES: tuple[str, ...] = (
    "ahu",
    "chiller",
    "pump_station",
    "ah",
    "mau",
    "cooling_tower",
    "heat_pump",
    "exhaust_scrubber",
    "air_compressor",
    "vacuum_pump",
    "gas_station",
    "pure_water",
    "wastewater",
    "safety_monitor",
    "power_dist",
    "ups_generator",
)

START_STOP_ROLES: tuple[str, ...] = ("sf_cmd", "fan_cmd", "start_stop_cmd", "pump_cmd")

_TIME_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_S7_DB_ADDR_RE = re.compile(r"^DB(\d+)\.DB([XWD])(\d+)(?:\.(\d+))?$", re.IGNORECASE)
_S7_AREA_ADDR_RE = re.compile(r"^([MIQ])([XWD]?)(\d+)(?:\.(\d+))?$", re.IGNORECASE)
_MODBUS_REG_RE = re.compile(r"^(?:REG:)?(\d+)$", re.IGNORECASE)

_TEMPLATE_SAMPLE_ROWS: tuple[dict[str, str], ...] = (
    {
        "building_code": "A",
        "floor_no": "2F",
        "device_name": "A-AHU-201",
        "equipment_type": "ahu",
        "protocol": "modbus_tcp",
        "host": "192.168.10.21",
        "port": "502",
        "point_name": "送风温度",
        "semantic_role": "supply_temp",
        "reg_addr": "40001",
        "data_type": "f32",
        "unit": "℃",
        "scale": "1",
        "is_writable": "0",
        "write_min_val": "",
        "write_max_val": "",
        "min_write_level": "2",
        "is_critical_control": "0",
    },
    {
        "building_code": "A",
        "floor_no": "2F",
        "device_name": "A-AHU-201-S7",
        "equipment_type": "ahu",
        "protocol": "siemens_s7",
        "host": "192.168.10.22",
        "port": "102",
        "point_name": "送风机启停指令",
        "semantic_role": "sf_cmd",
        "reg_addr": "DB1.DBX0.0",
        "data_type": "bool",
        "unit": "",
        "scale": "1",
        "is_writable": "1",
        "write_min_val": "0",
        "write_max_val": "1",
        "min_write_level": "2",
        "is_critical_control": "1",
    },
)


class PointsImportIn(BaseModel):
    csv_text: str
    dry_run: bool = False


class ScheduleCreateIn(BaseModel):
    name: str
    building_code: str
    floor_no: str = ""
    equipment_types: str = "ah,ahu,mau"
    action: str = "start"
    time_hhmm: str = "08:00"
    weekdays: str = "1,2,3,4,5"
    stagger_sec: int = 8
    is_enabled: int = 1


class ScheduleUpdateIn(BaseModel):
    name: str | None = None
    building_code: str | None = None
    floor_no: str | None = None
    equipment_types: str | None = None
    action: str | None = None
    time_hhmm: str | None = None
    weekdays: str | None = None
    stagger_sec: int | None = None
    is_enabled: int | None = None


class ScheduleRunNowIn(BaseModel):
    stagger_override_sec: float | None = None


# ------------------------------------------------------------------ 校验与解析辅助


def _parse_bool_flag(raw: str, default: int = 0) -> int:
    text = (raw or "").strip().lower()
    if not text:
        return default
    if text in ("1", "true", "yes", "y", "on"):
        return 1
    if text in ("0", "false", "no", "n", "off"):
        return 0
    raise ValueError(f"非法布尔值: {raw!r}（应为 0/1）")


def _parse_optional_float(raw: str, field_name: str) -> float | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        val = float(text)
    except ValueError as exc:
        raise ValueError(f"{field_name} 必须为数值") from exc
    if not math.isfinite(val):
        raise ValueError(f"{field_name} 必须为有限数值")
    return val


def _parse_reg_addr(
    protocol: str,
    reg_addr: str,
    data_type: str,
) -> tuple[int, int, str, int, int]:
    """解析 CSV reg_addr 为 (func_code, reg_offset, area_code, db_number, bit_offset)。"""
    raw = (reg_addr or "").strip()
    if not raw:
        raise ValueError("reg_addr 不能为空")

    if protocol == S7_PROTOCOL:
        m_db = _S7_DB_ADDR_RE.match(raw)
        if m_db:
            db_no = int(m_db.group(1))
            offset = int(m_db.group(3))
            bit = int(m_db.group(4)) if m_db.group(4) is not None else 0
            if not (0 <= offset <= 65535):
                raise ValueError("S7 字节偏移超出 0~65535")
            if not (0 <= bit <= 7):
                raise ValueError("S7 位偏移超出 0~7")
            return 0, offset, "DB", db_no, (bit if data_type == "bool" else 0)

        m_area = _S7_AREA_ADDR_RE.match(raw)
        if m_area:
            area = m_area.group(1).upper()
            offset = int(m_area.group(3))
            bit = int(m_area.group(4)) if m_area.group(4) is not None else 0
            if not (0 <= offset <= 65535):
                raise ValueError("S7 字节偏移超出 0~65535")
            if not (0 <= bit <= 7):
                raise ValueError("S7 位偏移超出 0~7")
            return 0, offset, area, 0, (bit if data_type == "bool" else 0)

        m_plain = _MODBUS_REG_RE.match(raw)
        if m_plain:
            offset = int(m_plain.group(1))
            if not (0 <= offset <= 65535):
                raise ValueError("寄存器偏移超出 0~65535")
            return 0, offset, "DB", 1, 0

        raise ValueError(f"非法 S7 地址格式: {raw!r}（如 DB1.DBX0.0 / DB1.DBD4 / M0.1）")

    m_mb = _MODBUS_REG_RE.match(raw)
    if not m_mb:
        raise ValueError(f"非法寄存器地址格式: {raw!r}（应为 0~65535 整数）")
    offset = int(m_mb.group(1))
    if not (0 <= offset <= 65535):
        raise ValueError("寄存器偏移超出 0~65535")
    return 3, offset, "DB", 0, 0


def _ensure_spatial_nodes(
    conn: sqlite3.Connection,
    building_code: str,
    floor_no: str,
) -> tuple[int, int | None, int]:
    """按 building_code / floor_no 幂等关联或创建空间节点，返回 (building_node_id, floor_node_id, device_node_id)。"""
    site_row = conn.execute(
        "SELECT id FROM node WHERE building_code='SITE' AND parent_id IS NULL LIMIT 1"
    ).fetchone()
    if site_row is None:
        cur = conn.execute(
            "INSERT INTO node (name, parent_id, kind, sort_order, is_active, is_demo, building_code, floor_no) "
            "VALUES ('园区总览', NULL, 'area', 0, 1, 0, 'SITE', '')"
        )
        site_id = int(cur.lastrowid or 0)
    else:
        site_id = int(site_row[0])

    b_row = conn.execute(
        "SELECT id FROM node WHERE UPPER(building_code)=? AND (floor_no='' OR floor_no IS NULL) LIMIT 1",
        (building_code.upper(),),
    ).fetchone()
    if b_row is None:
        cur = conn.execute(
            "INSERT INTO node (name, parent_id, kind, sort_order, is_active, is_demo, building_code, floor_no) "
            "VALUES (?, ?, 'area', 0, 1, 0, ?, '')",
            (f"{building_code.upper()}栋", site_id, building_code.upper()),
        )
        building_id = int(cur.lastrowid or 0)
    else:
        building_id = int(b_row[0])

    if not floor_no:
        return building_id, None, building_id

    f_row = conn.execute(
        "SELECT id FROM node WHERE UPPER(building_code)=? AND UPPER(floor_no)=? LIMIT 1",
        (building_code.upper(), floor_no.upper()),
    ).fetchone()
    if f_row is None:
        cur = conn.execute(
            "INSERT INTO node (name, parent_id, kind, sort_order, is_active, is_demo, building_code, floor_no) "
            "VALUES (?, ?, 'room', 0, 1, 0, ?, ?)",
            (floor_no, building_id, building_code.upper(), floor_no),
        )
        floor_id = int(cur.lastrowid or 0)
    else:
        floor_id = int(f_row[0])
    return building_id, floor_id, floor_id


def _validate_schedule_fields(
    *,
    name: str,
    building_code: str,
    floor_no: str,
    equipment_types: str,
    action: str,
    time_hhmm: str,
    weekdays: str,
    stagger_sec: int,
    is_enabled: int,
) -> dict[str, Any]:
    """校验并规范化排程字段，失败抛 ValueError。"""
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("排程名称 name 不能为空")

    clean_bldg = (building_code or "").strip().upper()
    if not clean_bldg:
        raise ValueError("栋号 building_code 不能为空")

    clean_floor = (floor_no or "").strip()

    raw_types = [t.strip().lower() for t in (equipment_types or "").split(",") if t.strip()]
    if not raw_types:
        raise ValueError("equipment_types 不能为空")
    invalid_types = [t for t in raw_types if t not in VALID_EQUIPMENT_TYPES]
    if invalid_types:
        raise ValueError(f"非法 equipment_types: {', '.join(invalid_types)}")
    dedup_types: list[str] = []
    for t in raw_types:
        if t not in dedup_types:
            dedup_types.append(t)

    clean_action = (action or "").strip().lower()
    if clean_action not in ("start", "stop"):
        raise ValueError("action 必须为 start 或 stop")

    clean_time = (time_hhmm or "").strip()
    if not _TIME_HHMM_RE.match(clean_time):
        raise ValueError("time_hhmm 格式必须为 HH:MM（00:00~23:59）")

    raw_days = [d.strip() for d in (weekdays or "").split(",") if d.strip()]
    if not raw_days:
        raise ValueError("weekdays 不能为空（1~7 逗号分隔）")
    parsed_days: set[int] = set()
    for d in raw_days:
        if not d.isdigit():
            raise ValueError(f"weekdays 含非法星期值: {d!r}（应为 1~7）")
        di = int(d)
        if not (1 <= di <= 7):
            raise ValueError(f"weekdays 星期值超出范围: {di}（应为 1~7）")
        parsed_days.add(di)

    try:
        clean_stagger = int(stagger_sec)
    except (TypeError, ValueError) as exc:
        raise ValueError("stagger_sec 必须为整数") from exc
    if not (0 <= clean_stagger <= 60):
        raise ValueError("stagger_sec 必须在 0~60 秒之间")

    clean_enabled = 1 if int(is_enabled) else 0

    return {
        "name": clean_name,
        "building_code": clean_bldg,
        "floor_no": clean_floor,
        "equipment_types": ",".join(dedup_types),
        "action": clean_action,
        "time_hhmm": clean_time,
        "weekdays": ",".join(str(d) for d in sorted(parsed_days)),
        "stagger_sec": clean_stagger,
        "is_enabled": clean_enabled,
    }


# ------------------------------------------------------------------ 1. 点表 CSV 模板/导出/导入


@router.get("/points/template")
def get_points_template() -> Response:
    """下载带 UTF-8 BOM 的标准 SCADA 点表 CSV 模板（含 2 行示例）。"""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(CSV_COLUMNS), lineterminator="\r\n")
    writer.writeheader()
    for row in _TEMPLATE_SAMPLE_ROWS:
        writer.writerow(row)
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="scada_points_template.csv"'},
    )


@router.get("/points/export")
def export_points_csv(
    building_code: str = "",
    floor_no: str = "",
    equipment_type: str = "",
) -> Response:
    """导出当前 SCADA 设备与点位映射 CSV（UTF-8 BOM，支持栋/层/设备类型筛选）。"""
    rows = db.query(
        """
        SELECT
          COALESCE(bn.building_code, fn.building_code, dn.building_code, '') AS building_code,
          COALESCE(fn.floor_no, dn.floor_no, '') AS floor_no,
          d.name AS device_name,
          d.equipment_type,
          d.protocol,
          d.host,
          d.port,
          p.name AS point_name,
          p.semantic_role,
          p.reg_offset,
          p.area_code,
          p.db_number,
          p.bit_offset,
          p.data_type,
          p.unit,
          p.scale,
          p.is_writable,
          p.write_min_val,
          p.write_max_val,
          p.min_write_level,
          p.is_critical_control
        FROM point p
        JOIN device d ON d.id = p.device_id
        LEFT JOIN node bn ON bn.id = d.building_node_id
        LEFT JOIN node fn ON fn.id = d.floor_node_id
        LEFT JOIN node dn ON dn.id = d.node_id
        ORDER BY building_code, floor_no, d.id, p.id
        """
    )

    f_bldg = building_code.strip().upper()
    f_floor = floor_no.strip().upper()
    f_eq = equipment_type.strip().lower()

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(CSV_COLUMNS), lineterminator="\r\n")
    writer.writeheader()

    for r in rows:
        item = dict(r)
        b_code = str(item.get("building_code") or "").strip()
        fl_no = str(item.get("floor_no") or "").strip()
        eq_type = str(item.get("equipment_type") or "").strip().lower()

        if f_bldg and b_code.upper() != f_bldg:
            continue
        if f_floor and fl_no.upper() != f_floor:
            continue
        if f_eq and eq_type != f_eq:
            continue

        if str(item.get("protocol") or "") == S7_PROTOCOL:
            reg_addr = format_s7_address(item)
        else:
            reg_addr = str(item.get("reg_offset", 0))

        writer.writerow(
            {
                "building_code": b_code,
                "floor_no": fl_no,
                "device_name": str(item.get("device_name") or ""),
                "equipment_type": eq_type,
                "protocol": str(item.get("protocol") or ""),
                "host": str(item.get("host") or ""),
                "port": str(item.get("port", "")),
                "point_name": str(item.get("point_name") or ""),
                "semantic_role": str(item.get("semantic_role") or ""),
                "reg_addr": reg_addr,
                "data_type": str(item.get("data_type") or ""),
                "unit": str(item.get("unit") or ""),
                "scale": str(item.get("scale", 1)),
                "is_writable": str(int(item.get("is_writable") or 0)),
                "write_min_val": "" if item.get("write_min_val") is None else str(item["write_min_val"]),
                "write_max_val": "" if item.get("write_max_val") is None else str(item["write_max_val"]),
                "min_write_level": str(int(item.get("min_write_level") if item.get("min_write_level") is not None else 2)),
                "is_critical_control": str(int(item.get("is_critical_control") or 0)),
            }
        )

    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="scada_points_export.csv"'},
    )


@router.post("/points/import")
def import_points_csv(
    payload: PointsImportIn,
    user: dict[str, Any] = Depends(require_level(3)),
) -> Any:
    """批量导入 SCADA 点表 CSV（需 L3+，支持 dry_run 预演与事务内幂等写入）。"""
    raw_text = (payload.csv_text or "").lstrip("\ufeff")
    if not raw_text.strip():
        return fail("CSV 内容不能为空", 400)

    reader = csv.DictReader(io.StringIO(raw_text))
    if not reader.fieldnames:
        return fail("CSV 缺少表头", 400)

    normalized_fields = [f.lstrip("\ufeff").strip() for f in reader.fieldnames if f is not None]
    reader.fieldnames = normalized_fields
    missing_cols = [c for c in REQUIRED_CSV_COLUMNS if c not in normalized_fields]
    if missing_cols:
        return fail(f"CSV 缺少必填列: {', '.join(missing_cols)}", 400)

    errors: list[dict[str, Any]] = []
    parsed_rows: list[dict[str, Any]] = []
    total_rows = 0

    for line_no, raw_row in enumerate(reader, start=2):
        # 跳过纯空行
        if not any(str(v or "").strip() for v in raw_row.values()):
            continue
        total_rows += 1
        row_errors: list[dict[str, Any]] = []

        def _err(field: str, msg: str) -> None:
            row_errors.append({"row": line_no, "field": field, "message": msg})

        bldg = str(raw_row.get("building_code") or "").strip().upper()
        if not bldg:
            _err("building_code", "building_code 不能为空")

        floor_no = str(raw_row.get("floor_no") or "").strip()

        dev_name = str(raw_row.get("device_name") or "").strip()
        if not dev_name:
            _err("device_name", "device_name 不能为空")

        eq_type = str(raw_row.get("equipment_type") or "").strip().lower()
        if eq_type not in VALID_EQUIPMENT_TYPES:
            _err("equipment_type", f"非法设备类型 {eq_type!r}（仅支持 16 类标准设备）")

        proto = str(raw_row.get("protocol") or "").strip().lower()
        if proto not in PROTOCOLS:
            _err("protocol", f"非法协议 {proto!r}（支持: {', '.join(PROTOCOLS)}）")

        host = str(raw_row.get("host") or "").strip()
        if not host:
            if proto == "manual":
                host = "manual"
            else:
                _err("host", "host 不能为空")

        port_raw = str(raw_row.get("port") or "").strip()
        if not port_raw:
            port = 102 if proto == S7_PROTOCOL else 502
        else:
            try:
                port = int(port_raw)
                if not (0 <= port <= 65535) or (proto != "manual" and port < 1):
                    _err("port", f"port 超出范围: {port}")
            except ValueError:
                port = 502
                _err("port", f"port 必须为整数: {port_raw!r}")

        pt_name = str(raw_row.get("point_name") or "").strip()
        if not pt_name:
            _err("point_name", "point_name 不能为空")

        semantic_role = str(raw_row.get("semantic_role") or "").strip()

        dt = str(raw_row.get("data_type") or "").strip().lower()
        if dt not in TYPE_COUNT:
            _err("data_type", f"非法数据类型 {dt!r}（支持: {', '.join(TYPE_COUNT.keys())}）")

        reg_addr_raw = str(raw_row.get("reg_addr") or "").strip()
        func_code, reg_offset, area_code, db_number, bit_offset = 3, 0, "DB", 0, 0
        if proto in PROTOCOLS and dt in TYPE_COUNT:
            try:
                func_code, reg_offset, area_code, db_number, bit_offset = _parse_reg_addr(
                    proto, reg_addr_raw, dt
                )
            except ValueError as exc:
                _err("reg_addr", str(exc))
        elif not reg_addr_raw:
            _err("reg_addr", "reg_addr 不能为空")

        unit = str(raw_row.get("unit") or "").strip()

        scale_raw = str(raw_row.get("scale") or "").strip()
        scale = 1.0
        if scale_raw:
            try:
                scale = float(scale_raw)
                if not math.isfinite(scale) or scale == 0.0:
                    _err("scale", "scale 必须为非零有限数值")
            except ValueError:
                _err("scale", f"scale 必须为数值: {scale_raw!r}")

        is_writable = 0
        try:
            is_writable = _parse_bool_flag(str(raw_row.get("is_writable") or ""), default=0)
        except ValueError as exc:
            _err("is_writable", str(exc))

        if eq_type == "safety_monitor" and is_writable == 1:
            _err("is_writable", "safety_monitor 类别设备禁止配置可写点位 (is_writable=1)")

        write_min: float | None = None
        write_max: float | None = None
        try:
            write_min = _parse_optional_float(str(raw_row.get("write_min_val") or ""), "write_min_val")
        except ValueError as exc:
            _err("write_min_val", str(exc))
        try:
            write_max = _parse_optional_float(str(raw_row.get("write_max_val") or ""), "write_max_val")
        except ValueError as exc:
            _err("write_max_val", str(exc))

        if write_min is not None and write_max is not None and write_min > write_max:
            _err("write_min_val", f"write_min_val({write_min}) 不能大于 write_max_val({write_max})")

        min_write_level = 2
        mwl_raw = str(raw_row.get("min_write_level") or "").strip()
        if mwl_raw:
            try:
                min_write_level = int(mwl_raw)
                if not (0 <= min_write_level <= 4):
                    _err("min_write_level", f"min_write_level 必须在 0~4 之间: {min_write_level}")
            except ValueError:
                _err("min_write_level", f"min_write_level 必须为整数: {mwl_raw!r}")

        is_critical_control = 0
        try:
            is_critical_control = _parse_bool_flag(str(raw_row.get("is_critical_control") or ""), default=0)
        except ValueError as exc:
            _err("is_critical_control", str(exc))

        if row_errors:
            errors.extend(row_errors)
            continue

        parsed_rows.append(
            {
                "building_code": bldg,
                "floor_no": floor_no,
                "device_name": dev_name,
                "equipment_type": eq_type,
                "protocol": proto,
                "host": host,
                "port": port,
                "point_name": pt_name,
                "semantic_role": semantic_role,
                "func_code": func_code,
                "reg_offset": reg_offset,
                "reg_count": TYPE_COUNT[dt],
                "area_code": area_code,
                "db_number": db_number,
                "bit_offset": bit_offset,
                "slave_id": 0 if proto == S7_PROTOCOL else 1,
                "data_type": dt,
                "unit": unit,
                "scale": scale,
                "is_writable": is_writable,
                "write_min_val": write_min,
                "write_max_val": write_max,
                "min_write_level": min_write_level,
                "is_critical_control": is_critical_control,
            }
        )

    summary: dict[str, Any] = {
        "dry_run": bool(payload.dry_run),
        "total_rows": total_rows,
        "valid_rows": len(parsed_rows),
        "error_count": len(errors),
        "errors": errors,
        "devices_created": 0,
        "devices_updated": 0,
        "points_created": 0,
        "points_updated": 0,
    }

    if payload.dry_run:
        return ok(summary)

    if errors:
        return fail(f"点表校验失败，共 {len(errors)} 处错误", status_code=400, data=summary)

    if not parsed_rows:
        return fail("CSV 不包含任何有效数据行", 400, data=summary)

    # 预统计每个设备是否包含可写点位
    dev_writable_map: dict[str, bool] = {}
    for pr in parsed_rows:
        if pr["is_writable"] == 1:
            dev_writable_map[pr["device_name"]] = True

    with db.transaction() as conn:
        device_id_cache: dict[str, int] = {}
        for pr in parsed_rows:
            dev_name = pr["device_name"]
            if dev_name not in device_id_cache:
                bldg_id, floor_id, node_id = _ensure_spatial_nodes(
                    conn, pr["building_code"], pr["floor_no"]
                )
                has_writable = 1 if dev_writable_map.get(dev_name) else 0
                existing_dev = conn.execute(
                    "SELECT id, is_controllable FROM device WHERE name=? LIMIT 1",
                    (dev_name,),
                ).fetchone()
                if existing_dev is None:
                    cur = conn.execute(
                        """
                        INSERT INTO device
                          (name, node_id, protocol, host, port, is_enabled, is_demo,
                           is_controllable, equipment_type, building_node_id, floor_node_id)
                        VALUES (?,?,?,?,?,1,0,?,?,?,?)
                        """,
                        (
                            dev_name,
                            node_id,
                            pr["protocol"],
                            pr["host"],
                            pr["port"],
                            has_writable,
                            pr["equipment_type"],
                            bldg_id,
                            floor_id,
                        ),
                    )
                    device_id_cache[dev_name] = int(cur.lastrowid or 0)
                    summary["devices_created"] += 1
                else:
                    dev_id = int(existing_dev[0])
                    new_ctrl = 1 if (has_writable or int(existing_dev[1] or 0)) else 0
                    if pr["equipment_type"] == "safety_monitor":
                        new_ctrl = 0
                    conn.execute(
                        """
                        UPDATE device
                        SET node_id=?, protocol=?, host=?, port=?, is_enabled=1,
                            is_controllable=?, equipment_type=?, building_node_id=?, floor_node_id=?
                        WHERE id=?
                        """,
                        (
                            node_id,
                            pr["protocol"],
                            pr["host"],
                            pr["port"],
                            new_ctrl,
                            pr["equipment_type"],
                            bldg_id,
                            floor_id,
                            dev_id,
                        ),
                    )
                    device_id_cache[dev_name] = dev_id
                    summary["devices_updated"] += 1

            dev_id = device_id_cache[dev_name]
            existing_pt = conn.execute(
                """
                SELECT id FROM point
                WHERE device_id=? AND slave_id=? AND func_code=? AND reg_offset=?
                  AND area_code=? AND db_number=? AND bit_offset=?
                LIMIT 1
                """,
                (
                    dev_id,
                    pr["slave_id"],
                    pr["func_code"],
                    pr["reg_offset"],
                    pr["area_code"],
                    pr["db_number"],
                    pr["bit_offset"],
                ),
            ).fetchone()

            if existing_pt is None:
                conn.execute(
                    """
                    INSERT INTO point
                      (name, device_id, slave_id, func_code, reg_offset, reg_count,
                       data_type, scale, unit, is_enabled, is_demo,
                       area_code, db_number, bit_offset, is_writable,
                       write_min_val, write_max_val, semantic_role,
                       min_write_level, is_critical_control)
                    VALUES (?,?,?,?,?,?,?,?,?,1,0,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        pr["point_name"],
                        dev_id,
                        pr["slave_id"],
                        pr["func_code"],
                        pr["reg_offset"],
                        pr["reg_count"],
                        pr["data_type"],
                        pr["scale"],
                        pr["unit"],
                        pr["area_code"],
                        pr["db_number"],
                        pr["bit_offset"],
                        pr["is_writable"],
                        pr["write_min_val"],
                        pr["write_max_val"],
                        pr["semantic_role"],
                        pr["min_write_level"],
                        pr["is_critical_control"],
                    ),
                )
                summary["points_created"] += 1
            else:
                conn.execute(
                    """
                    UPDATE point
                    SET name=?, reg_count=?, data_type=?, scale=?, unit=?, is_enabled=1,
                        is_writable=?, write_min_val=?, write_max_val=?,
                        semantic_role=?, min_write_level=?, is_critical_control=?
                    WHERE id=?
                    """,
                    (
                        pr["point_name"],
                        pr["reg_count"],
                        pr["data_type"],
                        pr["scale"],
                        pr["unit"],
                        pr["is_writable"],
                        pr["write_min_val"],
                        pr["write_max_val"],
                        pr["semantic_role"],
                        pr["min_write_level"],
                        pr["is_critical_control"],
                        int(existing_pt[0]),
                    ),
                )
                summary["points_updated"] += 1

        db.log_event_on(
            conn,
            "info",
            "user",
            "SCADA_POINTS_IMPORT",
            (
                f"操作员 {user['username']} 批量导入点表："
                f"设备 +{summary['devices_created']}/~{summary['devices_updated']}，"
                f"点位 +{summary['points_created']}/~{summary['points_updated']}"
            ),
        )

    return ok(summary)


# ------------------------------------------------------------------ 2. 按栋/按楼层错峰排程 CRUD + 执行引擎


def _find_schedule_targets(schedule: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """查询匹配排程条件的全部可控设备及其启停语义点。"""
    target_bldg = str(schedule.get("building_code") or "").strip().upper()
    target_floor = str(schedule.get("floor_no") or "").strip().upper()
    target_types = {
        t.strip().lower()
        for t in str(schedule.get("equipment_types") or "").split(",")
        if t.strip()
    }

    dev_rows = db.query(
        """
        SELECT d.id, d.name, d.equipment_type,
               COALESCE(bn.building_code, fn.building_code, dn.building_code, '') AS building_code,
               COALESCE(fn.floor_no, dn.floor_no, '') AS floor_no
        FROM device d
        LEFT JOIN node bn ON bn.id = d.building_node_id
        LEFT JOIN node fn ON fn.id = d.floor_node_id
        LEFT JOIN node dn ON dn.id = d.node_id
        WHERE d.is_enabled = 1 AND d.is_controllable = 1
        ORDER BY d.id
        """
    )

    matched_devices: list[dict[str, Any]] = []
    for r in dev_rows:
        d = dict(r)
        if str(d.get("building_code") or "").strip().upper() != target_bldg:
            continue
        if target_floor and str(d.get("floor_no") or "").strip().upper() != target_floor:
            continue
        if target_types and str(d.get("equipment_type") or "").strip().lower() not in target_types:
            continue
        matched_devices.append(d)

    if not matched_devices:
        return []

    role_rank = {role: idx for idx, role in enumerate(START_STOP_ROLES)}
    placeholders = ",".join("?" for _ in START_STOP_ROLES)
    targets: list[tuple[dict[str, Any], dict[str, Any]]] = []

    for dev in matched_devices:
        pts = db.query(
            f"""
            SELECT id, name, semantic_role
            FROM point
            WHERE device_id = ? AND is_enabled = 1 AND is_writable = 1
              AND semantic_role IN ({placeholders})
            ORDER BY id
            """,
            (int(dev["id"]), *START_STOP_ROLES),
        )
        if not pts:
            continue
        best_pt = min(
            (dict(p) for p in pts),
            key=lambda p: (role_rank.get(str(p["semantic_role"]), 99), int(p["id"])),
        )
        targets.append((dev, best_pt))

    return targets


async def execute_schedule(
    schedule: dict[str, Any],
    *,
    operator: str,
    user_level: int,
    stagger_sec: float,
    trigger: str = "manual",
) -> dict[str, Any]:
    """按错峰间隔依次对匹配设备执行启停控制，回写 last_run_at/last_result 与 event_log。"""
    targets = await asyncio.to_thread(_find_schedule_targets, schedule)
    action = str(schedule.get("action") or "start").lower()
    target_val = 1.0 if action == "start" else 0.0
    details: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0

    for idx, (dev, pt) in enumerate(targets):
        if idx > 0 and stagger_sec > 0:
            await asyncio.sleep(stagger_sec)
        try:
            res = await control.execute_control(
                device_id=int(dev["id"]),
                point_id=int(pt["id"]),
                value=target_val,
                operator=operator,
                user_level=int(user_level),
            )
            st = str(res.get("status") or "FAILED")
            if st == "SUCCESS":
                succeeded += 1
            else:
                failed += 1
            details.append(
                {
                    "device_id": int(dev["id"]),
                    "device_name": str(dev["name"]),
                    "point_id": int(pt["id"]),
                    "semantic_role": str(pt["semantic_role"]),
                    "status": st,
                    "cmd_uuid": res.get("cmd_uuid"),
                    "error": res.get("error_msg"),
                }
            )
        except Exception as exc:
            failed += 1
            details.append(
                {
                    "device_id": int(dev["id"]),
                    "device_name": str(dev["name"]),
                    "point_id": int(pt["id"]),
                    "semantic_role": str(pt["semantic_role"]),
                    "status": "FAILED",
                    "cmd_uuid": None,
                    "error": str(exc),
                }
            )

    total = len(targets)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    verb = "启动" if action == "start" else "停止"
    if total == 0:
        summary_text = f"{verb} 0/0 台（无匹配可控设备）"
    elif failed == 0:
        summary_text = f"{verb} {succeeded}/{total} 台成功"
    else:
        summary_text = f"{verb} {succeeded}/{total} 台成功，{failed} 台失败"

    schedule_id = int(schedule["id"])

    def _record_result() -> None:
        with db.transaction() as conn:
            conn.execute(
                "UPDATE floor_schedule SET last_run_at=?, last_result=?, updated_at=datetime('now') WHERE id=?",
                (now_str, summary_text, schedule_id),
            )
            db.log_event_on(
                conn,
                "info" if failed == 0 else "warn",
                "api",
                "SCADA_SCHEDULE_RUN",
                f"排程[{schedule['name']}] ({trigger}, {operator})：{summary_text}",
                schedule_id,
            )

    await asyncio.to_thread(_record_result)

    return {
        "schedule_id": schedule_id,
        "name": str(schedule["name"]),
        "action": action,
        "trigger": trigger,
        "operator": operator,
        "run_at": now_str,
        "total": total,
        "succeeded": succeeded,
        "failed": failed,
        "summary": summary_text,
        "details": details,
    }


@router.get("/schedules")
def list_schedules() -> Any:
    """按 building_code, time_hhmm, id 返回全部错峰排程。"""
    rows = db.query("SELECT * FROM floor_schedule ORDER BY building_code, time_hhmm, id")
    return ok({"items": [dict(r) for r in rows]})


@router.post("/schedules")
def create_schedule(
    payload: ScheduleCreateIn,
    user: dict[str, Any] = Depends(require_level(2)),
) -> Any:
    """新建按栋/按楼层错峰排程（需 L2+）。"""
    try:
        clean = _validate_schedule_fields(
            name=payload.name,
            building_code=payload.building_code,
            floor_no=payload.floor_no,
            equipment_types=payload.equipment_types,
            action=payload.action,
            time_hhmm=payload.time_hhmm,
            weekdays=payload.weekdays,
            stagger_sec=payload.stagger_sec,
            is_enabled=payload.is_enabled,
        )
    except ValueError as exc:
        return fail(str(exc), 400)

    with db.transaction() as conn:
        cur = conn.execute(
            """
            INSERT INTO floor_schedule
              (name, building_code, floor_no, equipment_types, action,
               time_hhmm, weekdays, stagger_sec, is_enabled, created_by, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,datetime('now'))
            """,
            (
                clean["name"],
                clean["building_code"],
                clean["floor_no"],
                clean["equipment_types"],
                clean["action"],
                clean["time_hhmm"],
                clean["weekdays"],
                clean["stagger_sec"],
                clean["is_enabled"],
                str(user["username"]),
            ),
        )
        new_id = int(cur.lastrowid or 0)
        db.log_event_on(
            conn,
            "info",
            "user",
            "SCADA_SCHEDULE_CREATE",
            f"操作员 {user['username']} 创建排程[{clean['name']}] ({clean['building_code']}/{clean['floor_no'] or '整栋'} {clean['time_hhmm']} {clean['action']})",
            new_id,
        )
        row = conn.execute("SELECT * FROM floor_schedule WHERE id=?", (new_id,)).fetchone()

    return ok(dict(row) if row else {"id": new_id})


@router.put("/schedules/{schedule_id}")
def update_schedule(
    schedule_id: int,
    payload: ScheduleUpdateIn,
    user: dict[str, Any] = Depends(require_level(2)),
) -> Any:
    """更新排程字段或启停开关（需 L2+）。"""
    existing = db.query_one("SELECT * FROM floor_schedule WHERE id=?", (int(schedule_id),))
    if existing is None:
        return fail(f"排程 id={schedule_id} 不存在", 404)

    cur_data = dict(existing)
    try:
        clean = _validate_schedule_fields(
            name=cur_data["name"] if payload.name is None else payload.name,
            building_code=cur_data["building_code"] if payload.building_code is None else payload.building_code,
            floor_no=cur_data["floor_no"] if payload.floor_no is None else payload.floor_no,
            equipment_types=cur_data["equipment_types"] if payload.equipment_types is None else payload.equipment_types,
            action=cur_data["action"] if payload.action is None else payload.action,
            time_hhmm=cur_data["time_hhmm"] if payload.time_hhmm is None else payload.time_hhmm,
            weekdays=cur_data["weekdays"] if payload.weekdays is None else payload.weekdays,
            stagger_sec=cur_data["stagger_sec"] if payload.stagger_sec is None else payload.stagger_sec,
            is_enabled=cur_data["is_enabled"] if payload.is_enabled is None else payload.is_enabled,
        )
    except ValueError as exc:
        return fail(str(exc), 400)

    with db.transaction() as conn:
        conn.execute(
            """
            UPDATE floor_schedule
            SET name=?, building_code=?, floor_no=?, equipment_types=?, action=?,
                time_hhmm=?, weekdays=?, stagger_sec=?, is_enabled=?, updated_at=datetime('now')
            WHERE id=?
            """,
            (
                clean["name"],
                clean["building_code"],
                clean["floor_no"],
                clean["equipment_types"],
                clean["action"],
                clean["time_hhmm"],
                clean["weekdays"],
                clean["stagger_sec"],
                clean["is_enabled"],
                int(schedule_id),
            ),
        )
        db.log_event_on(
            conn,
            "info",
            "user",
            "SCADA_SCHEDULE_UPDATE",
            f"操作员 {user['username']} 更新排程[{clean['name']}] (enabled={clean['is_enabled']})",
            int(schedule_id),
        )
        row = conn.execute("SELECT * FROM floor_schedule WHERE id=?", (int(schedule_id),)).fetchone()

    return ok(dict(row) if row else {"id": int(schedule_id)})


@router.delete("/schedules/{schedule_id}")
def delete_schedule(
    schedule_id: int,
    user: dict[str, Any] = Depends(require_level(2)),
) -> Any:
    """删除排程（需 L2+）。"""
    existing = db.query_one("SELECT * FROM floor_schedule WHERE id=?", (int(schedule_id),))
    if existing is None:
        return fail(f"排程 id={schedule_id} 不存在", 404)

    with db.transaction() as conn:
        conn.execute("DELETE FROM floor_schedule WHERE id=?", (int(schedule_id),))
        db.log_event_on(
            conn,
            "info",
            "user",
            "SCADA_SCHEDULE_DELETE",
            f"操作员 {user['username']} 删除排程[{existing['name']}]",
            int(schedule_id),
        )

    return ok({"deleted": int(schedule_id)})


@router.post("/schedules/{schedule_id}/run-now")
async def run_schedule_now(
    schedule_id: int,
    payload: ScheduleRunNowIn | None = Body(default=None),
    user: dict[str, Any] = Depends(require_level(2)),
) -> Any:
    """立即执行一次错峰启停（需 L2+，默认按 min(stagger_sec, 1.0) 防 HTTP 超时）。"""
    existing = await asyncio.to_thread(
        db.query_one, "SELECT * FROM floor_schedule WHERE id=?", (int(schedule_id),)
    )
    if existing is None:
        return fail(f"排程 id={schedule_id} 不存在", 404)

    sched = dict(existing)
    if payload is not None and payload.stagger_override_sec is not None:
        override = float(payload.stagger_override_sec)
        if not math.isfinite(override) or not (0.0 <= override <= 60.0):
            return fail("stagger_override_sec 必须在 0~60 秒之间", 400)
        effective_stagger = override
    else:
        effective_stagger = min(float(sched.get("stagger_sec") or 0), 1.0)

    result = await execute_schedule(
        sched,
        operator=str(user["username"]),
        user_level=int(user["level"]),
        stagger_sec=effective_stagger,
        trigger="manual",
    )
    return ok(result)


# ------------------------------------------------------------------ 3. 后台定时调度循环


async def _run_due_schedules_once(now: datetime | None = None) -> int:
    """扫描一次到点排程并错峰执行，返回本次触发的排程条数。"""
    current = now or datetime.now()
    cur_weekday = str(current.isoweekday())
    cur_hhmm = current.strftime("%H:%M")
    cur_minute_prefix = current.strftime("%Y-%m-%d %H:%M")

    rows = await asyncio.to_thread(
        db.query, "SELECT * FROM floor_schedule WHERE is_enabled = 1 ORDER BY id"
    )
    triggered = 0
    for r in rows:
        sched = dict(r)
        if str(sched.get("time_hhmm") or "").strip() != cur_hhmm:
            continue
        days = {d.strip() for d in str(sched.get("weekdays") or "").split(",") if d.strip()}
        if cur_weekday not in days:
            continue
        if str(sched.get("last_run_at") or "").startswith(cur_minute_prefix):
            continue
        try:
            await execute_schedule(
                sched,
                operator="scheduler",
                user_level=4,
                stagger_sec=float(sched.get("stagger_sec") or 0),
                trigger="scheduled",
            )
            triggered += 1
        except Exception as exc:
            logger.error("定时排程 id=%s 执行异常: %s", sched.get("id"), exc)
    return triggered


async def run_schedule_loop(stop_event: asyncio.Event | None = None) -> None:
    """后台错峰排程循环：每 30 秒检查一次启用排程，退出时优雅停止。"""
    while True:
        if stop_event is not None and stop_event.is_set():
            return
        try:
            await _run_due_schedules_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("排程调度循环异常: %s", exc)

        if stop_event is not None:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=30.0)
                return
            except asyncio.TimeoutError:
                continue
        else:
            await asyncio.sleep(30.0)
