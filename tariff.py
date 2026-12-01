"""分时电价（峰平谷）：以 tariff_policy 为唯一真相源，接进日结算与成本核算。

计价口径（统一后）：
- 唯一数据源是 tariff_policy 表：energy_type='electricity' 且 is_active=1 的规则；
- 时段用 HH:MM 表示，支持 22:00→08:00 这类跨午夜区间；
- unit_price 单位是**元/kWh**，落 daily.cost_cent 时换算成**分**；
- 未覆盖时段不猜价：计 uncovered_hours，电费记 0，快照里留痕；
- 无小时明细时的 flat_cost 回退到「平段」规则，没有平段则取首条规则。

历史：此前本模块读 tariff 表（分/kWh + 整数小时区间），而 api_report 读
tariff_policy（元/kWh + HH:MM）。两张表价格填不一致时，日报成本与成本
核算页会对不上，且两边都返回 200。现统一到 tariff_policy，旧表退役不再读写。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable

import db
from settings import MILLI_PER_KWH, local_hour

_CENTS_PER_YUAN: float = 100.0


@dataclass
class CostResult:
    """一次日结算的电费计算结果（含可直接落库的价格快照）。"""

    cost_cent: int = 0
    price_cent: float | None = None
    mode: str = "none"
    uncovered_hours: int = 0
    segments: list[dict[str, Any]] = field(default_factory=list)

    def snapshot(self, hours: int) -> dict[str, Any]:
        """价格快照：落 daily.tariff_snapshot，改价后仍能追溯当初按什么价计费。"""
        return {
            "mode": self.mode,
            "price_cent": None if self.price_cent is None else round(self.price_cent, 4),
            "segments": self.segments,
            "hours": int(hours),
            "uncovered_hours": int(self.uncovered_hours),
            "source": "tariff_policy",
        }


def _minutes(hhmm: str) -> int | None:
    """'HH:MM' -> 距零点的分钟数；非法值返回 None。"""
    try:
        text = str(hhmm).strip()
        hour_s, minute_s = text.split(":", 1)
        hour, minute = int(hour_s), int(minute_s)
    except (AttributeError, TypeError, ValueError):
        return None
    if not (0 <= hour <= 24 and 0 <= minute < 60):
        return None
    if hour == 24 and minute != 0:
        return None
    return hour * 60 + minute


def matches_hhmm(hhmm: str, start_hhmm: str, end_hhmm: str) -> bool:
    """时段是否覆盖某时刻；start==end 视为全天，start>end 为跨午夜。

    抽成公开函数供 api_report 复用——结算与成本核算必须共用同一套匹配逻辑，
    否则「单一真相源」只统一了数据表，算法仍是两套。
    """
    cur = _minutes(hhmm)
    start = _minutes(start_hhmm)
    end = _minutes(end_hhmm)
    if cur is None or start is None or end is None:
        return False
    if start == end:
        return True
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end


def load_tariffs(energy_type: str = "electricity") -> list[dict[str, Any]]:
    """读取生效的电价规则，并补出兼容旧调用方的字段。

    对外仍提供 name / price_cent / start_hour / end_hour / is_default，
    其中 price_cent 由 unit_price(元) × 100 得到；start_hour/end_hour 仅供
    快照阅读，跨午夜规则以 start_hhmm/end_hhmm 为准。
    """
    rows = db.query(
        "SELECT id, energy_type, period_name, start_hhmm, end_hhmm, unit_price, "
        "currency, is_active FROM tariff_policy "
        # 全天规则（start==end）是兜底，必须排在分时规则之后；
        # 否则它按 00:00 排序会抢先匹配所有小时，分时电价形同虚设。
        "WHERE energy_type=? AND is_active=1 "
        "ORDER BY (start_hhmm = end_hhmm), start_hhmm, id",
        (energy_type,),
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        item: dict[str, Any] = dict(row)
        start = _minutes(str(item["start_hhmm"]))
        end = _minutes(str(item["end_hhmm"]))
        item["name"] = str(item.get("period_name") or "时段")
        item["price_cent"] = float(item["unit_price"]) * _CENTS_PER_YUAN
        item["start_hour"] = None if start is None else start // 60
        item["end_hour"] = None if end is None else end // 60
        item["is_default"] = 0
        result.append(item)
    return result


def _segments(tariffs: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """挑出合法时段，转成 HH:MM 区间；无 start_hhmm 的旧格式行直接跳过。"""
    result: list[dict[str, Any]] = []
    for row in tariffs:
        start_hhmm = row.get("start_hhmm")
        end_hhmm = row.get("end_hhmm")
        if start_hhmm is None or end_hhmm is None:
            continue
        start = _minutes(str(start_hhmm))
        end = _minutes(str(end_hhmm))
        if start is None or end is None:
            continue
        # start==end 表示全天兜底价，不是「时段」；放 _default_price 处理。
        if start == end:
            continue
        raw_price = row.get("unit_price")
        price_cent = row.get("price_cent")
        if raw_price is None and price_cent is None:
            continue
        yuan = float(raw_price) if raw_price is not None else float(price_cent) / _CENTS_PER_YUAN
        if yuan < 0:
            continue
        result.append(
            {
                "name": str(row.get("period_name") or row.get("name") or "时段"),
                "price_cent": yuan * _CENTS_PER_YUAN,
                "start_hhmm": str(start_hhmm),
                "end_hhmm": str(end_hhmm),
                # 兼容旧快照读者：整点边界仍可读，跨午夜时 start>end 由 flags 标明。
                "start_hour": start // 60,
                "end_hour": end // 60,
                "crosses_midnight": start > end,
            }
        )
    return result


def _default_price(tariffs: Iterable[dict[str, Any]]) -> float | None:
    """兜底价：取 start==end 的全天规则（对应旧表 is_default 行）。

    没有全天规则就返回 None——未覆盖时段不猜价，计 uncovered_hours。
    """
    for row in tariffs:
        start = row.get("start_hhmm")
        end = row.get("end_hhmm")
        if start is None or end is None or str(start) != str(end):
            continue
        price = row.get("price_cent")
        if price is not None:
            return float(price)
    return None


def _flat_price(tariffs: Iterable[dict[str, Any]]) -> float | None:
    """无小时明细时的近似单价：优先「平段」，其次首条规则（分/kWh）。"""
    rows = list(tariffs)
    if not rows:
        return None
    for row in rows:
        if "平" in str(row.get("period_name") or row.get("name") or ""):
            return float(row.get("price_cent") or 0)
    return float(rows[0].get("price_cent") or 0)


def price_at(hour: int, segments: list[dict[str, Any]], fallback: float | None) -> float | None:
    """某本地小时适用的单价（分/kWh）；无覆盖且无兜底时返回 None。

    保留旧签名；内部经 HH:MM 匹配，因此支持跨午夜时段。
    """
    hhmm = f"{int(hour) % 24:02d}:00"
    for segment in segments:
        if matches_hhmm(hhmm, str(segment["start_hhmm"]), str(segment["end_hhmm"])):
            return float(segment["price_cent"])
    return fallback


def cost_for_hourly(
    hourly: Iterable[tuple[int, int]], tariffs: list[dict[str, Any]] | None = None
) -> CostResult:
    """按小时电量计费：hourly 为 (hour_start, energy_wh) 序列。

    tariffs 可由调用方预加载传入：日结算要跑上百块表，每块表都重新查一次电价表
    就是纯浪费（100 表 × 30 天补算 = 3000 次重复查询）。不传则保持原行为。
    """
    loaded: list[dict[str, Any]] = load_tariffs() if tariffs is None else tariffs
    segments: list[dict[str, Any]] = _segments(loaded)
    fallback: float | None = _default_price(loaded)
    result = CostResult(
        mode="tou" if segments else ("flat" if fallback is not None else "none"),
        segments=segments,
    )

    total_cost: float = 0.0
    total_energy_wh: int = 0
    covered_energy_wh: int = 0
    hours: int = 0
    for hour_start, energy_wh in hourly:
        energy: int = int(energy_wh or 0)
        hours += 1
        total_energy_wh += energy
        if energy == 0:
            continue
        # hour_start 是 UTC 整点，先转本地小时再匹配时段。
        price: float | None = price_at(local_hour(int(hour_start)), segments, fallback)
        if price is None:
            result.uncovered_hours += 1
            continue
        total_cost += energy / MILLI_PER_KWH * price
        covered_energy_wh += energy

    result.cost_cent = int(round(total_cost))
    if covered_energy_wh:
        result.price_cent = total_cost / (covered_energy_wh / MILLI_PER_KWH)
    elif total_energy_wh == 0 and fallback is not None and not segments:
        result.price_cent = fallback
    return result


def flat_cost(energy_wh: int) -> CostResult:
    """单一电价计费（无小时明细时的回退路径）。

    tariff_policy 只有分时规则，这里取「平段」单价作为近似；
    没有平段规则时取首条规则，并在 mode 上仍标 flat 以保持既有契约。
    """
    tariffs: list[dict[str, Any]] = load_tariffs()
    fallback: float | None = _flat_price(tariffs)
    if fallback is None:
        return CostResult(mode="none")
    energy: int = int(energy_wh or 0)
    return CostResult(
        cost_cent=int(round(energy / MILLI_PER_KWH * fallback)),
        price_cent=fallback,
        mode="flat",
    )


def dumps(result: CostResult, hours: int) -> str:
    """序列化快照（紧凑 JSON，便于直接存 TEXT 列）。"""
    return json.dumps(result.snapshot(hours), ensure_ascii=False, separators=(",", ":"))


__all__ = [
    "CostResult",
    "cost_for_hourly",
    "dumps",
    "flat_cost",
    "load_tariffs",
    "matches_hhmm",
    "price_at",
]
