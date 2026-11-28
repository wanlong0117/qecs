"""生产批次质量追溯与单品能耗 API：/api/qms/batches。"""
from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from auth import require_auth
from qms import purge_batches, qms_service
from schemas import fail, ok

router = APIRouter(prefix="/api/qms", tags=["qms"], dependencies=[Depends(require_auth)])


class BatchCreateIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    batch_no: str
    product_code: str
    node_id: int
    meter_id: int | None = None
    plan_qty: int = 0
    start_ts: int | None = None
    remark: str | None = None


class BatchFinishIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    actual_qty: int
    defect_qty: int = 0
    end_ts: int | None = None
    status: str = "COMPLETED"


@router.get("/batches")
def list_batches(node_id: int | None = None, limit: int = 50) -> Any:
    return ok(qms_service.list_batches(node_id=node_id, limit=limit))


@router.post("/batches")
def create_batch(body: BatchCreateIn) -> Any:
    try:
        return ok(qms_service.create_batch(body.model_dump()))
    except sqlite3.IntegrityError:
        return fail("批次号已存在，或关联的节点/电表不存在", 409)
    except (ValueError, TypeError) as exc:
        return fail(str(exc), 400)


@router.post("/batches/{batch_id}/finish")
def finish_batch(batch_id: int, body: BatchFinishIn) -> Any:
    try:
        return ok(
            qms_service.finish_batch(
                batch_id=batch_id,
                actual_qty=body.actual_qty,
                defect_qty=body.defect_qty,
                end_ts=body.end_ts,
                status=body.status,
            )
        )
    except LookupError as exc:
        return fail(str(exc), 404)
    except (ValueError, TypeError) as exc:
        return fail(str(exc), 400)


@router.get("/batches/{batch_id}/curve")
def get_batch_curve(
    batch_id: int,
    point_ids: str | None = Query(default=None, description="逗号分隔的点位ID列表，留空自动取产线前10点"),
) -> Any:
    try:
        ids = [int(x.strip()) for x in point_ids.split(",") if x.strip()] if point_ids else None
        return ok(qms_service.process_curve(batch_id, ids))
    except LookupError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc), 400)


def _purge(**filters: int | None) -> Any:
    try:
        return ok(purge_batches(**filters))
    except LookupError as exc:
        return fail(str(exc), 404)
    except (ValueError, TypeError) as exc:
        return fail(str(exc), 400)


@router.delete("/batches/{batch_id}")
def delete_batch(batch_id: int) -> Any:
    """归档并删除单个批次；RUNNING 拒绝（400，请先结束批次）。"""
    return _purge(batch_id=batch_id)


@router.delete("/batches")
def delete_batches(node_id: int | None = None, meter_id: int | None = None) -> Any:
    """按节点/计量表归档并删除批次：删节点或计量表之前的前置动作。至少给一个条件。"""
    return _purge(node_id=node_id, meter_id=meter_id)
