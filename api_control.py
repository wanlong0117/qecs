"""设备远程控制 API：POST /api/control/write、GET/DELETE /api/control/logs。

全部路由挂载 require_auth 依赖，沿用 {ok, data, error} 统一响应格式。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

import auth
import db
from auth import require_auth
from control import execute_control, purge_command_logs
from schemas import fail, ok

router = APIRouter(prefix="/api/control", tags=["control"], dependencies=[Depends(require_auth)])


class ControlWriteIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    device_id: int
    point_id: int
    value: float
    operator: str = "admin"


@router.post("/write")
async def write_point(body: ControlWriteIn, request: Request) -> Any:
    """下发西门子 PLC 远程控制指令（含权限/上下限校验、并发锁与回读确认）。"""
    session_info = auth.current_session_info(request)
    real_operator: str = str(session_info.get("username") or "admin")
    user_level: int = int(session_info.get("level", 0))
    try:
        result = await execute_control(
            device_id=body.device_id,
            point_id=body.point_id,
            value=body.value,
            operator=real_operator,
            user_level=user_level,
        )
        if result["status"] != "SUCCESS":
            return fail(result.get("error_msg") or f"控制失败 ({result['status']})", 400)
        return ok(result)
    except LookupError as exc:
        return fail(str(exc), 404)
    except PermissionError as exc:
        return fail(str(exc), 403)
    except (ValueError, TypeError) as exc:
        return fail(str(exc), 400)


@router.get("/logs")
def list_control_logs(device_id: int | None = None, limit: int = 100) -> Any:
    """查询最近远程控制指令审计记录。"""
    safe_limit = max(1, min(int(limit), 500))
    if device_id is not None:
        rows = db.query(
            "SELECT * FROM control_command_log WHERE device_id=? ORDER BY issued_at DESC, id DESC LIMIT ?",
            (int(device_id), safe_limit),
        )
    else:
        rows = db.query(
            "SELECT * FROM control_command_log ORDER BY issued_at DESC, id DESC LIMIT ?",
            (safe_limit,),
        )
    return ok([dict(r) for r in rows])


def _purge(**filters: int | None) -> Any:
    try:
        return ok(purge_command_logs(**filters))
    except LookupError as exc:
        return fail(str(exc), 404)
    except (ValueError, TypeError) as exc:
        return fail(str(exc), 400)


@router.delete("/logs/{log_id}")
def delete_control_log(log_id: int) -> Any:
    """归档并删除单条控制记录（CSV 落到 <LOG_DIR>/archive/）。"""
    return _purge(log_id=log_id)


@router.delete("/logs")
def delete_control_logs(device_id: int | None = None, point_id: int | None = None) -> Any:
    """按设备/点位归档并删除控制记录：删设备或点位之前的前置动作。

    至少给一个条件；不提供清空全表。仍在执行中的 PENDING 指令会被拒绝（400）。
    """
    return _purge(device_id=device_id, point_id=point_id)
