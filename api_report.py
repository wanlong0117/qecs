"""报表导出 / 层级报表 / 手动录入 / 模式切换 API：均需登录，统一 {ok,data,error} 响应。

GET  /api/report/export?kind=daily|weekly|monthly&fmt=xlsx|pdf  -> 文件流
GET  /api/report/hierarchy?kind=daily|weekly|monthly            -> 四级树状能耗报表
POST /api/manual / GET /api/manual                              -> 人工录入与列表
POST /api/mode/switch                                           -> 写 config.data_mode
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError

import auth
import db
from aggregation import aggregator
from api_data import data_service
from auth import require_auth
from manual import manual_service
from reports import KIND_TITLES, report_service
from schemas import ManualIn, ModeIn, fail, ok
from settings import MILLI_PER_KWH, SECONDS_PER_DAY, local_hour

router = APIRouter(prefix="/api", tags=["report"], dependencies=[Depends(require_auth)])

XLSX_MEDIA_TYPE: str = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_MEDIA_TYPE: str = "application/pdf"

EXPORT_DEFAULT_DAYS: int = 31      # 不传时间范围时默认导出最近 31 天
EXPORT_MAX_SPAN_DAYS: int = 366    # 单次导出区间上限
# 行数上限必须容得下「366 天 × 100 块表 = 36600 行」的年报，否则 366 天的跨度上限
# 就是一句空话：旧值 20000 会让 100 块表的年报必然 400，而 55 块表以下却能导完。
# xlsx 单表上限 1,048,576 行，20 万行留足余量同时仍能挡住无参全表导出。
EXPORT_MAX_ROWS: int = 200000

PURPOSE_LABELS: dict[str, str] = {
    "production": "生产用电",
    "process": "制程用电",
    "hvac": "空调用电",
    "lighting": "照明用电",
    "total": "总表计量",
    "other": "其他公用",
}
PURPOSE_ORDER: dict[str, int] = {
    "production": 0,
    "process": 1,
    "hvac": 2,
    "lighting": 3,
    "total": 4,
    "other": 5,
}
PROCESS_KEYWORDS: tuple[str, ...] = (
    "制程", "工艺", "空压", "纯水", "污水", "真空", "制氮",
)
BUILDING_ORDER: dict[str, int] = {"A": 0, "B": 1, "C": 2, "D": 3, "F": 4}
FLOOR_ORDER: dict[str, int] = {
    "B1": 0,
    "1F": 1,
    "2F": 2,
    "3F": 3,
    "RF": 4,
    "公共层": 99,
}
FLOOR_LABELS: dict[str, str] = {
    "B1": "B1 地下室",
    "1F": "1F",
    "2F": "2F",
    "3F": "3F",
    "RF": "RF 楼顶",
    "公共层": "公共层",
}
_BUILDING_RE = re.compile(r"([A-Za-z])\s*栋")
_FLOOR_TAG_RE = re.compile(r"\b(B1|RF|[1-9]F)\b", re.IGNORECASE)
_METER_NUM_RE = re.compile(r"(\d+)\s*号")
_TAIL_NUM_RE = re.compile(r"(\d+)\D*$")


def _classify_purpose(raw_purpose: str, meter_name: str) -> str:
    """将电表用途映射为标准 6 分类；other 且表名含厂务制程关键词时归入 process。"""
    code: str = (raw_purpose or "").strip().lower()
    if code == "other" and any(kw in meter_name for kw in PROCESS_KEYWORDS):
        return "process"
    if code in PURPOSE_LABELS:
        return code
    return "other"


def _normalize_floor(floor_no: str) -> tuple[str, str]:
    """统一楼层编码与展示名。"""
    raw: str = floor_no.strip()
    if not raw:
        return "公共层", "公共层"
    upper: str = raw.upper()
    if upper.startswith("B1"):
        return "B1", FLOOR_LABELS["B1"]
    if upper.startswith("RF"):
        return "RF", FLOOR_LABELS["RF"]
    if upper in FLOOR_LABELS:
        return upper, FLOOR_LABELS[upper]
    return raw, raw


def _resolve_building_floor(
    node_id: int | None,
    node_name: str,
    meter_name: str,
    nodes_by_id: dict[int, dict[str, Any]],
) -> tuple[str, str, str, str]:
    """解析电表归属的 (building_code, building_name, floor_no, floor_name)。"""
    b_code: str = ""
    f_no: str = ""
    cur_id: int | None = node_id
    visited: set[int] = set()
    while cur_id is not None and cur_id not in visited:
        visited.add(cur_id)
        node = nodes_by_id.get(cur_id)
        if not node:
            break
        if not b_code and str(node.get("building_code") or "").strip():
            b_code = str(node["building_code"]).strip()
        if not f_no and str(node.get("floor_no") or "").strip():
            f_no = str(node["floor_no"]).strip()
        parent = node.get("parent_id")
        cur_id = int(parent) if parent is not None else None

    if b_code:
        clean_b: str = b_code.rstrip("栋").strip()
        if len(clean_b) == 1 and clean_b.isalpha():
            b_key: str = clean_b.upper()
            b_name: str = f"{b_key}栋"
        else:
            b_key = clean_b or b_code
            b_name = b_code if b_code.endswith("栋") else f"{b_key}栋"
    else:
        match = _BUILDING_RE.search(node_name) or _BUILDING_RE.search(meter_name)
        if match:
            b_key = match.group(1).upper()
            b_name = f"{b_key}栋"
        else:
            b_key = "其他"
            b_name = "其他"

    if f_no:
        f_key, f_name = _normalize_floor(f_no)
    else:
        tag_match = _FLOOR_TAG_RE.search(node_name) or _FLOOR_TAG_RE.search(meter_name)
        if tag_match:
            f_key, f_name = _normalize_floor(tag_match.group(1))
        else:
            num_match = _METER_NUM_RE.search(meter_name) or _TAIL_NUM_RE.search(meter_name)
            if num_match:
                num: int = int(num_match.group(1))
                if 1 <= num <= 5:
                    f_key, f_name = "B1", FLOOR_LABELS["B1"]
                elif 6 <= num <= 10:
                    f_key, f_name = "1F", FLOOR_LABELS["1F"]
                elif 11 <= num <= 15:
                    f_key, f_name = "2F", FLOOR_LABELS["2F"]
                elif 16 <= num <= 20:
                    f_key, f_name = "3F", FLOOR_LABELS["3F"]
                elif 21 <= num <= 25:
                    f_key, f_name = "RF", FLOOR_LABELS["RF"]
                else:
                    f_key, f_name = "公共层", FLOOR_LABELS["公共层"]
            else:
                f_key, f_name = "公共层", FLOOR_LABELS["公共层"]

    return b_key, b_name, f_key, f_name


def _group_energy_cost(items: list[tuple[str, int, int]]) -> tuple[int, int, bool]:
    """汇总 (purpose, energy_wh, cost_cent)；若同时含 total 与分项，排除 total 防重复累加。"""
    has_sub: bool = any(p != "total" for p, _, _ in items)
    has_tot: bool = any(p == "total" for p, _, _ in items)
    excludes_total: bool = has_sub and has_tot
    if excludes_total:
        used = [(e, c) for p, e, c in items if p != "total"]
    else:
        used = [(e, c) for _, e, c in items]
    return sum(e for e, _ in used), sum(c for _, c in used), excludes_total


def _format_period(item: dict[str, Any], kind: str) -> str:
    """与 ReportService._normalize 保持一致的期间格式。"""
    ts: int = int(item.get("day_start", 0) if kind == "daily" else item.get("period_start", 0))
    period: str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
    if kind == "weekly":
        return f"{period} 起 / ISO Week"
    if kind == "monthly":
        return period[:7]
    return period


def _build_hierarchy(
    raw_rows: list[dict[str, Any]],
    kind: str,
    purpose_filter: str | None = None,
) -> dict[str, Any]:
    """将日/周/月原始汇总行组装为 栋别 -> 楼层 -> 用电类型 -> 计量表 四级树。"""
    node_rows = db.query("SELECT id, name, parent_id, building_code, floor_no FROM node")
    nodes_by_id: dict[int, dict[str, Any]] = {int(r["id"]): dict(r) for r in node_rows}

    # 按 meter 聚合明细行，并记录归属层级
    meters_map: dict[int, dict[str, Any]] = {}
    for item in raw_rows:
        meter_id: int = int(item.get("meter_id") or 0)
        meter_name: str = str(item.get("meter_name") or "")
        node_name: str = str(item.get("node_name") or "")
        node_id_raw: Any = item.get("node_id")
        node_id_val: int | None = int(node_id_raw) if node_id_raw is not None else None
        eff_purpose: str = _classify_purpose(str(item.get("purpose") or ""), meter_name)
        if purpose_filter and eff_purpose != purpose_filter:
            continue

        b_key, b_name, f_key, f_name = _resolve_building_floor(
            node_id_val, node_name, meter_name, nodes_by_id
        )
        energy_wh: int = int(item.get("energy_wh") or 0)
        cost_cent: int = int(item.get("cost_cent") or 0)
        cov_raw: Any = item.get("covered_hours") if kind == "daily" else None
        cov_hours: int | None = int(cov_raw) if cov_raw is not None else None

        meter_entry = meters_map.get(meter_id)
        if meter_entry is None:
            meter_entry = {
                "meter_id": meter_id,
                "meter_name": meter_name,
                "building_code": b_key,
                "building_name": b_name,
                "floor_no": f_key,
                "floor_name": f_name,
                "purpose": eff_purpose,
                "purpose_label": PURPOSE_LABELS[eff_purpose],
                "energy_wh": 0,
                "cost_cent": 0,
                "coverage_hours_sum": 0,
                "coverage_hours_seen": False,
                "rows": [],
            }
            meters_map[meter_id] = meter_entry

        meter_entry["energy_wh"] += energy_wh
        meter_entry["cost_cent"] += cost_cent
        if cov_hours is not None:
            meter_entry["coverage_hours_sum"] += cov_hours
            meter_entry["coverage_hours_seen"] = True
        meter_entry["rows"].append(
            {
                "period": _format_period(item, kind),
                "kwh": round(energy_wh / MILLI_PER_KWH, 2),
                "cost": round(cost_cent / 100.0, 2),
                "coverage_hours": cov_hours,
            }
        )

    # 组织树结构: building -> floor -> category -> meters
    b_tree: dict[str, dict[str, Any]] = {}
    all_items: list[tuple[str, int, int]] = []
    purpose_totals: dict[str, list[int]] = {}

    for m in meters_map.values():
        b_key = m["building_code"]
        f_key = m["floor_no"]
        p_key = m["purpose"]
        all_items.append((p_key, m["energy_wh"], m["cost_cent"]))
        pt = purpose_totals.setdefault(p_key, [0, 0])
        pt[0] += m["energy_wh"]
        pt[1] += m["cost_cent"]

        b_node = b_tree.setdefault(
            b_key,
            {"code": b_key, "name": m["building_name"], "floors": {}, "items": [], "meters": 0},
        )
        b_node["items"].append((p_key, m["energy_wh"], m["cost_cent"]))
        b_node["meters"] += 1

        f_node = b_node["floors"].setdefault(
            f_key,
            {"floor_no": f_key, "name": m["floor_name"], "categories": {}, "items": [], "meters": 0},
        )
        f_node["items"].append((p_key, m["energy_wh"], m["cost_cent"]))
        f_node["meters"] += 1

        c_node = f_node["categories"].setdefault(
            p_key,
            {
                "purpose": p_key,
                "label": PURPOSE_LABELS[p_key],
                "energy_wh": 0,
                "cost_cent": 0,
                "meters": [],
            },
        )
        c_node["energy_wh"] += m["energy_wh"]
        c_node["cost_cent"] += m["cost_cent"]
        c_node["meters"].append(
            {
                "meter_id": m["meter_id"],
                "meter_name": m["meter_name"],
                "building_name": m["building_name"],
                "floor_name": m["floor_name"],
                "purpose": p_key,
                "purpose_label": m["purpose_label"],
                "kwh": round(m["energy_wh"] / MILLI_PER_KWH, 2),
                "cost": round(m["cost_cent"] / 100.0, 2),
                "coverage_hours": (
                    m["coverage_hours_sum"] if m["coverage_hours_seen"] else None
                ),
                "rows": m["rows"],
            }
        )

    total_wh, total_cent, excludes_total = _group_energy_cost(all_items)
    total_kwh: float = round(total_wh / MILLI_PER_KWH, 2)
    total_cost: float = round(total_cent / 100.0, 2)

    by_purpose: list[dict[str, Any]] = []
    for p_key in sorted(purpose_totals.keys(), key=lambda x: PURPOSE_ORDER.get(x, 99)):
        p_wh, p_cent = purpose_totals[p_key]
        p_kwh: float = round(p_wh / MILLI_PER_KWH, 2)
        p_cost: float = round(p_cent / 100.0, 2)
        pct: float = round((p_wh / total_wh) * 100.0, 1) if total_wh > 0 else 0.0
        by_purpose.append(
            {
                "purpose": p_key,
                "label": PURPOSE_LABELS[p_key],
                "kwh": p_kwh,
                "cost": p_cost,
                "pct": pct,
            }
        )

    buildings_out: list[dict[str, Any]] = []
    for b_key in sorted(b_tree.keys(), key=lambda x: (BUILDING_ORDER.get(x, 99), x)):
        b_node = b_tree[b_key]
        b_wh, b_cent, _ = _group_energy_cost(b_node["items"])
        floors_out: list[dict[str, Any]] = []
        for f_key in sorted(b_node["floors"].keys(), key=lambda x: (FLOOR_ORDER.get(x, 50), x)):
            f_node = b_node["floors"][f_key]
            f_wh, f_cent, _ = _group_energy_cost(f_node["items"])
            cats_out: list[dict[str, Any]] = []
            for p_key in sorted(
                f_node["categories"].keys(), key=lambda x: PURPOSE_ORDER.get(x, 99)
            ):
                c_node = f_node["categories"][p_key]
                c_meters = sorted(
                    c_node["meters"], key=lambda m: (m["meter_name"], m["meter_id"])
                )
                cats_out.append(
                    {
                        "purpose": p_key,
                        "label": c_node["label"],
                        "kwh": round(c_node["energy_wh"] / MILLI_PER_KWH, 2),
                        "cost": round(c_node["cost_cent"] / 100.0, 2),
                        "meter_count": len(c_meters),
                        "meters": c_meters,
                    }
                )
            floors_out.append(
                {
                    "floor_no": f_node["floor_no"],
                    "name": f_node["name"],
                    "kwh": round(f_wh / MILLI_PER_KWH, 2),
                    "cost": round(f_cent / 100.0, 2),
                    "meter_count": f_node["meters"],
                    "categories": cats_out,
                }
            )
        buildings_out.append(
            {
                "code": b_node["code"],
                "name": b_node["name"],
                "kwh": round(b_wh / MILLI_PER_KWH, 2),
                "cost": round(b_cent / 100.0, 2),
                "meter_count": b_node["meters"],
                "floors": floors_out,
            }
        )

    return {
        "kind": kind,
        "summary": {
            "total_kwh": total_kwh,
            "total_cost": total_cost,
            "meter_count": len(meters_map),
            "building_count": len(buildings_out),
            "excludes_total_meters": excludes_total,
            "by_purpose": by_purpose,
        },
        "buildings": buildings_out,
    }


def _internal(code: str, action: str, exc: Exception) -> Any:
    """内部错误不回显原文：原文进事件日志，对外只给通用话术。"""
    db.log_event("error", "api", code, f"{action}失败: {type(exc).__name__}: {exc}")
    return fail(f"{action}失败，请查看事件日志", 500)


@router.get("/report/export")
def export_report(
    kind: str = "daily",
    fmt: str = "xlsx",
    meter_id: int | None = None,
    from_: int | None = Query(default=None, alias="from"),
    to: int | None = None,
    purpose: str | None = None,
    node_id: int | None = None,
    is_final: int | None = None,
) -> Any:
    """GET /api/report/export：按过滤项生成 xlsx/pdf 文件流（空区间返回空报表）。

    省略 from/to 时默认最近 31 天；区间跨度与命中行数均有硬上限，
    避免「不传参数就整表读入内存」把工作线程占死。
    """
    try:
        if kind not in ("daily", "weekly", "monthly"):
            return fail("kind 仅支持 daily/weekly/monthly", 400)
        if fmt not in ("xlsx", "pdf"):
            return fail("fmt 仅支持 xlsx/pdf", 400)
        to_ts: int = int(to) if to is not None else int(time.time())
        from_ts: int = (
            int(from_) if from_ is not None else to_ts - EXPORT_DEFAULT_DAYS * SECONDS_PER_DAY
        )
        if from_ts > to_ts:
            return fail("from 不能晚于 to", 400)
        if to_ts - from_ts > EXPORT_MAX_SPAN_DAYS * SECONDS_PER_DAY:
            return fail(f"导出区间不得超过 {EXPORT_MAX_SPAN_DAYS} 天，请缩小范围", 400)
        filters: dict[str, Any] = {
            "meter_id": meter_id,
            "from_ts": from_ts,
            "to_ts": to_ts,
            "purpose": purpose,
            "node_id": node_id,
            "is_final": is_final,
        }
        rows: list[dict[str, Any]] = report_service.build(kind, filters)
        if len(rows) > EXPORT_MAX_ROWS:
            return fail(
                f"命中 {len(rows)} 行，超过单次导出上限 {EXPORT_MAX_ROWS} 行，请缩小时间范围",
                400,
            )
        meta: dict[str, Any] = {
            "kind": kind,
            "title": KIND_TITLES[kind],
            "filters": filters,
            "from_ts": from_ts,
            "to_ts": to_ts,
        }
        if fmt == "xlsx":
            content: bytes = report_service.to_xlsx(rows, meta)
            media_type: str = XLSX_MEDIA_TYPE
            extension: str = "xlsx"
        else:
            content = report_service.to_pdf(rows, meta)
            media_type = PDF_MEDIA_TYPE
            extension = "pdf"
        filename: str = quote(f"energy-{kind}.{extension}")
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
        )
    except ValueError as exc:
        return fail(str(exc), 400)
    except Exception as exc:
        return _internal("REPORT_EXPORT_FAIL", "导出报表", exc)


@router.get("/report/hierarchy")
def report_hierarchy(
    kind: str = "daily",
    from_: int | None = Query(default=None, alias="from"),
    from_ts: int | None = None,
    to: int | None = None,
    to_ts: int | None = None,
    node_id: int | None = None,
    purpose: str | None = None,
) -> Any:
    """GET /api/report/hierarchy：按 栋别 -> 楼层 -> 用电类型 -> 计量表 四级聚合报表。"""
    try:
        if kind not in ("daily", "weekly", "monthly"):
            return fail("kind 仅支持 daily/weekly/monthly", 400)
        eff_from: int | None = from_ if from_ is not None else from_ts
        eff_to: int | None = to if to is not None else to_ts
        if eff_from is not None and eff_to is not None and int(eff_from) > int(eff_to):
            return fail("from 不能晚于 to", 400)

        norm_purpose: str | None = (purpose or "").strip().lower() or None
        # process / other 可能因表名关键词由 other 归入 process，统一在分层归类后过滤
        sql_purpose: str | None = (
            norm_purpose if norm_purpose not in (None, "process", "other") else None
        )

        if kind == "daily":
            raw_rows: list[dict[str, Any]] = data_service.daily(
                from_ts=eff_from,
                to_ts=eff_to,
                purpose=sql_purpose,
                node_id=node_id,
                default_days=None,
            )
        elif kind == "weekly":
            raw_rows = aggregator.weekly(
                from_ts=eff_from,
                to_ts=eff_to,
                purpose=sql_purpose,
                node_id=node_id,
            )
        else:
            raw_rows = aggregator.monthly(
                from_ts=eff_from,
                to_ts=eff_to,
                purpose=sql_purpose,
                node_id=node_id,
            )

        return ok(_build_hierarchy(raw_rows, kind, purpose_filter=norm_purpose))
    except ValueError as exc:
        return fail(str(exc), 400)
    except Exception as exc:
        return _internal("REPORT_HIERARCHY_FAIL", "查询层级报表", exc)


@router.post("/manual")
def create_manual(body: ManualIn) -> Any:
    """POST /api/manual：录入人工读数（事务三表一致 + 回填重算）。"""
    try:
        return ok(manual_service.record(body.model_dump()))
    except LookupError as exc:
        return fail(str(exc), 404)
    except (ValueError, TypeError) as exc:
        return fail(str(exc), 400)
    except Exception as exc:
        return _internal("MANUAL_CREATE_FAIL", "手动录入", exc)


@router.get("/manual")
def list_manual(point_id: int | None = None, limit: int = 100) -> Any:
    """GET /api/manual：最近录入列表。"""
    try:
        return ok(manual_service.list({"point_id": point_id, "limit": limit}))
    except (ValueError, TypeError) as exc:
        return fail(str(exc), 400)
    except Exception as exc:
        return _internal("MANUAL_LIST_FAIL", "查询手动录入", exc)


@router.post("/mode/switch")
def switch_mode(body: ModeIn) -> Any:
    """POST /api/mode/switch：写 config.data_mode，重启后生效。"""
    try:
        mode: str = auth.set_data_mode(body.data_mode)
        return ok({"data_mode": mode, "restart_required": True})
    except (ValueError, ValidationError) as exc:
        return fail(str(exc), 400)
    except Exception as exc:
        return _internal("MODE_SWITCH_FAIL", "切换数据模式", exc)


class TariffRuleIn(BaseModel):
    energy_type: str = Field(default="electricity", min_length=1, max_length=32)
    period_name: str = Field(..., min_length=1, max_length=32)
    start_hhmm: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    end_hhmm: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    unit_price: float = Field(..., ge=0.0)
    currency: str = Field(default="CNY", min_length=1, max_length=8)


class TariffBatchIn(BaseModel):
    rules: list[TariffRuleIn] = Field(..., min_length=1, max_length=64)


def _match_tariff(hhmm: str, rules: list[dict[str, Any]]) -> dict[str, Any] | None:
    for r in rules:
        s, e = str(r["start_hhmm"]), str(r["end_hhmm"])
        if s <= e:
            if s <= hhmm < e:
                return r
        else:
            if hhmm >= s or hhmm < e:
                return r
    return None


@router.get("/report/tariffs")
def list_tariffs(energy_type: str = "electricity") -> Any:
    """GET /api/report/tariffs：查询分时电价/能源单价策略。"""
    rows = db.query(
        "SELECT id, energy_type, period_name, start_hhmm, end_hhmm, unit_price, currency, is_active "
        "FROM tariff_policy WHERE energy_type=? AND is_active=1 ORDER BY start_hhmm, id",
        (energy_type,),
    )
    return ok({"energy_type": energy_type, "rules": [dict(r) for r in rows]})


@router.put("/report/tariffs")
def replace_tariffs(body: TariffBatchIn) -> Any:
    """PUT /api/report/tariffs：批量更新分时电价策略。"""
    with db.transaction() as conn:
        energy_types = {r.energy_type for r in body.rules}
        for et in energy_types:
            conn.execute("DELETE FROM tariff_policy WHERE energy_type=?", (et,))
        for r in body.rules:
            conn.execute(
                "INSERT INTO tariff_policy (energy_type, period_name, start_hhmm, end_hhmm, unit_price, currency) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (r.energy_type, r.period_name, r.start_hhmm, r.end_hhmm, float(r.unit_price), r.currency),
            )
    return ok({"updated": len(body.rules)})


@router.get("/report/cost-summary")
def cost_summary(days: int = Query(default=1, ge=1, le=90)) -> Any:
    """GET /api/report/cost-summary：按尖/峰/平/谷分时电价核算近期用电量与电费成本。"""
    rules = [
        dict(r)
        for r in db.query(
            "SELECT period_name, start_hhmm, end_hhmm, unit_price, currency "
            "FROM tariff_policy WHERE energy_type='electricity' AND is_active=1"
        )
    ]
    cutoff = int(time.time()) - days * SECONDS_PER_DAY
    # hourly 的真实列是 hour_start(UTC 整点) / energy_wh(毫度)，不是 bucket_ts/consumption_wh。
    # 同一整点可能有多块表，按小时汇总后再逐小时匹配时段，避免「日总量乘单一单价」。
    rows = db.query(
        "SELECT hour_start, SUM(energy_wh) AS total_wh FROM hourly "
        "WHERE hour_start >= ? GROUP BY hour_start ORDER BY hour_start",
        (cutoff,),
    )
    breakdown: dict[str, dict[str, float]] = {}
    total_kwh = 0.0
    total_cost = 0.0
    currency = rules[0]["currency"] if rules else "CNY"
    for row in rows:
        kwh = max(0.0, float(row["total_wh"] or 0.0)) / MILLI_PER_KWH
        # hour_start 是 UTC 整点，必须换算成现场本地小时再匹配时段，
        # 否则东八区会把「尖峰 10:00-12:00」错当成 UTC 10:00 去比（差 8 小时）。
        hhmm = f"{local_hour(int(row['hour_start'])):02d}:00"
        matched = _match_tariff(hhmm, rules)
        period = str(matched["period_name"]) if matched else "平段"
        price = float(matched["unit_price"]) if matched else 0.65
        cost = kwh * price
        total_kwh += kwh
        total_cost += cost
        bucket = breakdown.setdefault(period, {"kwh": 0.0, "cost": 0.0, "unit_price": price})
        bucket["kwh"] = round(bucket["kwh"] + kwh, 3)
        bucket["cost"] = round(bucket["cost"] + cost, 2)

    return ok({
        "days": days,
        "currency": currency,
        "total_kwh": round(total_kwh, 3),
        "total_cost": round(total_cost, 2),
        "breakdown": breakdown,
    })
