"""生产批次质量追溯（QMS）与单品能耗关联服务。

核心设计：
- 不在高频表 reading 中冗余 batch_no，而是通过 qms_batch 的 [start_ts, end_ts] 窗口切片关联；
- 批次耗电量 = 关联计量表 reading 角色点位在窗口内的末读数 - 基准读数（含满量程翻转补偿）；
- 单品能耗 = 批次耗电量 / 合格品数量（actual_qty - defect_qty）；
- 工艺曲线回溯：按 [start_ts, end_ts] 拉取同一空间节点下 PLC/传感器点位的历史读数。
"""
from __future__ import annotations

import time
from typing import Any

import archive
import db


# 批次期初底码允许向前追溯的最大窗口（秒）：覆盖常规 1~60 分钟轮询间隔。
# 超过该窗口的陈旧读数说明批次启动前电表已长期断采，不能把数天前的底码当成本批期初，
# 否则会把断采期间的全厂历史电量一次性算到当前批次头上。
MAX_BASE_LOOKBACK_SEC: int = 7200


def _compute_meter_energy_kwh(meter_id: int | None, start_ts: int, end_ts: int) -> float | None:
    """计算计量表在 [start_ts, end_ts] 区间内的耗电量（kWh）。"""
    if meter_id is None:
        return None
    mp = db.query_one(
        "SELECT mp.point_id, m.max_reading_kwh "
        "FROM meter_point mp JOIN meter m ON m.id=mp.meter_id "
        "WHERE mp.meter_id=? AND mp.role='reading' LIMIT 1",
        (int(meter_id),),
    )
    if mp is None:
        return None

    point_id = int(mp["point_id"])
    max_kwh = mp["max_reading_kwh"]
    s_ts = int(start_ts)
    e_ts = int(end_ts)

    # 期末读数必须真实落在 [start_ts, end_ts] 批次窗口内：若窗口内无任何有效读数，
    # 绝不能退回取批次开始前的旧读数，否则「整批断线无数据」会被谎报成 0.0 kWh。
    end_row = db.query_one(
        "SELECT ts, value FROM reading WHERE point_id=? AND ts>=? AND ts<=? AND quality IN (0,3) "
        "ORDER BY ts DESC LIMIT 1",
        (point_id, s_ts, e_ts),
    )
    if end_row is None:
        return None

    base_row = db.query_one(
        "SELECT ts, value FROM reading WHERE point_id=? AND ts>=? AND ts<=? AND quality IN (0,3) "
        "ORDER BY ts DESC LIMIT 1",
        (point_id, s_ts - MAX_BASE_LOOKBACK_SEC, s_ts),
    )
    if base_row is None:
        base_row = db.query_one(
            "SELECT ts, value FROM reading WHERE point_id=? AND ts>=? AND ts<=? AND quality IN (0,3) "
            "ORDER BY ts ASC LIMIT 1",
            (point_id, s_ts, e_ts),
        )
    if base_row is None:
        return None

    start_val = float(base_row["value"])
    end_val = float(end_row["value"])
    if end_val >= start_val:
        delta = end_val - start_val
    elif max_kwh is not None and float(max_kwh) > 0 and start_val <= float(max_kwh):
        delta = (float(max_kwh) - start_val) + end_val
    else:
        delta = 0.0
    return round(delta, 4)


class QmsService:
    """生产批次管理与能耗/工艺关联查询。"""

    def create_batch(self, body: dict[str, Any]) -> dict[str, Any]:
        batch_no = str(body.get("batch_no") or "").strip()
        product_code = str(body.get("product_code") or "").strip()
        if not batch_no or not product_code:
            raise ValueError("batch_no 与 product_code 为必填项")

        node_id = int(body["node_id"])
        meter_id = int(body["meter_id"]) if body.get("meter_id") is not None else None
        plan_qty = max(0, int(body.get("plan_qty") or 0))
        start_ts = int(body.get("start_ts") or int(time.time()))
        remark = body.get("remark")

        with db.transaction() as conn:
            cur = conn.execute(
                "INSERT INTO qms_batch "
                "(batch_no, product_code, node_id, meter_id, plan_qty, start_ts, status, remark) "
                "VALUES (?,?,?,?,?,?,'RUNNING',?)",
                (batch_no, product_code, node_id, meter_id, plan_qty, start_ts, remark),
            )
            batch_id = int(cur.lastrowid or 0)
            db.log_event_on(
                conn, "info", "user", "QMS_BATCH_START",
                f"开启生产批次 {batch_no}（产品={product_code}，计划={plan_qty}）",
                batch_id,
            )
        return self.get_batch_summary(batch_id)

    def finish_batch(
        self,
        batch_id: int,
        actual_qty: int,
        defect_qty: int = 0,
        end_ts: int | None = None,
        status: str = "COMPLETED",
    ) -> dict[str, Any]:
        if status not in ("COMPLETED", "ABORTED"):
            raise ValueError("status 仅支持 COMPLETED 或 ABORTED")
        if actual_qty < 0 or defect_qty < 0 or defect_qty > actual_qty:
            raise ValueError("产量与不良品数不合法（需满足 0 <= defect_qty <= actual_qty）")

        row = db.query_one("SELECT * FROM qms_batch WHERE id=?", (int(batch_id),))
        if row is None:
            raise LookupError(f"批次 id={batch_id} 不存在")
        if str(row["status"]) != "RUNNING":
            raise ValueError(f"批次 {row['batch_no']} 已处于 {row['status']} 状态，不能重复结单")
        ts_end = int(end_ts or int(time.time()))
        if ts_end < int(row["start_ts"]):
            raise ValueError("end_ts 不能早于 start_ts")

        with db.transaction() as conn:
            conn.execute(
                "UPDATE qms_batch SET actual_qty=?, defect_qty=?, end_ts=?, status=? WHERE id=?",
                (int(actual_qty), int(defect_qty), ts_end, status, int(batch_id)),
            )
            db.log_event_on(
                conn, "info", "user", "QMS_BATCH_FINISH",
                f"批次 {row['batch_no']} 结单：{status}（实产={actual_qty}，不良={defect_qty}）",
                int(batch_id),
            )
        return self.get_batch_summary(int(batch_id))

    def get_batch_summary(self, batch_id: int) -> dict[str, Any]:
        row = db.query_one("SELECT * FROM qms_batch WHERE id=?", (int(batch_id),))
        if row is None:
            raise LookupError(f"批次 id={batch_id} 不存在")
        item = dict(row)
        effective_end = int(item["end_ts"]) if item["end_ts"] is not None else int(time.time())
        energy_kwh = _compute_meter_energy_kwh(item.get("meter_id"), int(item["start_ts"]), effective_end)
        qualified_qty = max(0, int(item["actual_qty"]) - int(item["defect_qty"]))
        yield_rate = round(qualified_qty / item["actual_qty"] * 100.0, 2) if item["actual_qty"] > 0 else None
        unit_energy = round(energy_kwh / qualified_qty, 4) if (energy_kwh is not None and qualified_qty > 0) else None

        item["qualified_qty"] = qualified_qty
        item["yield_rate_pct"] = yield_rate
        item["energy_kwh"] = energy_kwh
        item["unit_energy_kwh"] = unit_energy
        return item

    def list_batches(self, node_id: int | None = None, limit: int = 50) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        if node_id is not None:
            rows = db.query(
                "SELECT id FROM qms_batch WHERE node_id=? ORDER BY start_ts DESC, id DESC LIMIT ?",
                (int(node_id), safe_limit),
            )
        else:
            rows = db.query("SELECT id FROM qms_batch ORDER BY start_ts DESC, id DESC LIMIT ?", (safe_limit,))
        return [self.get_batch_summary(int(r["id"])) for r in rows]

    def process_curve(self, batch_id: int, point_ids: list[int] | None = None) -> dict[str, Any]:
        """按批次时间窗口拉取关联工艺参数历史曲线。"""
        summary = self.get_batch_summary(int(batch_id))
        start_ts = int(summary["start_ts"])
        end_ts = int(summary["end_ts"]) if summary["end_ts"] is not None else int(time.time())

        if not point_ids:
            pts = db.query(
                "SELECT p.id, p.name, p.unit FROM point p "
                "JOIN device d ON d.id=p.device_id "
                "WHERE d.node_id=? AND p.is_enabled=1 ORDER BY p.id LIMIT 10",
                (int(summary["node_id"]),),
            )
        else:
            placeholders = ",".join("?" for _ in point_ids)
            pts = db.query(
                f"SELECT id, name, unit FROM point WHERE id IN ({placeholders}) ORDER BY id",
                tuple(int(pid) for pid in point_ids),
            )

        series: list[dict[str, Any]] = []
        for pt in pts:
            pid = int(pt["id"])
            samples = db.query(
                "SELECT ts, value, quality FROM reading "
                "WHERE point_id=? AND ts>=? AND ts<=? ORDER BY ts ASC LIMIT 2000",
                (pid, start_ts, end_ts),
            )
            series.append({
                "point_id": pid,
                "name": str(pt["name"]),
                "unit": pt["unit"],
                "samples": [dict(s) for s in samples],
            })
        return {"batch": summary, "series": series}


qms_service = QmsService()


# ---------------------------------------------------------------- 批次归档清理
# 为什么需要（评审报告 P0-2）：qms_batch.node_id 是 NOT NULL 外键、meter_id 可空外键，
# 而此前批次只能建不能删——开错一个批号，这条产线节点与计量表就永久删不掉。
# 删除前一律先归档成 CSV（策略 A）：批次是能耗对账依据，不能无痕消失。
# RUNNING 的批次拒绝删除：它还在累计能耗，删掉等于让一段生产凭空没有账。


def purge_batches(
    *,
    batch_id: int | None = None,
    node_id: int | None = None,
    meter_id: int | None = None,
) -> dict[str, Any]:
    """归档并删除生产批次，返回 {deleted, archive}。条件之间是 AND，至少给一个。"""

    clauses: list[str] = []
    params: list[int] = []
    for column, value in (("id", batch_id), ("node_id", node_id), ("meter_id", meter_id)):
        if value is not None:
            clauses.append(f"{column}=?")
            params.append(int(value))
    if not clauses:
        raise ValueError("请至少指定 batch_id、node_id 或 meter_id 之一，不支持一次清空全部批次")
    where: str = " AND ".join(clauses)
    tag: str = "_".join(f"{c.split('=')[0]}{p}" for c, p in zip(clauses, params, strict=True))

    with db.transaction() as conn:
        running = conn.execute(
            f"SELECT batch_no FROM qms_batch WHERE {where} AND status='RUNNING' ORDER BY id LIMIT 5",
            tuple(params),
        ).fetchall()
        if running:
            names = "、".join(f"「{row[0]}」" for row in running)
            raise ValueError(f"批次 {names} 仍在生产中（RUNNING），请先结束批次再删除")
        rows, path = archive.archive_rows(conn, "qms_batch", where, tuple(params), tag)
        if not rows:
            if batch_id is not None:
                raise LookupError(f"批次 id={batch_id} 不存在")
            return {"deleted": 0, "archive": None}
        cursor = conn.execute(f"DELETE FROM qms_batch WHERE {where}", tuple(params))
        deleted: int = int(cursor.rowcount or 0)
        db.log_event_on(
            conn, "warn", "user", "QMS_BATCH_ARCHIVED",
            f"归档并删除生产批次 {deleted} 条（条件 {tag}），归档文件 {path.name if path else '-'}",
            int(batch_id) if batch_id is not None else None,
        )
    return {"deleted": deleted, "archive": str(path) if path else None}
