"""只读 API Token 管理路由：创建 / 列表 / 吊销（v0.2.0 约定 B）。

三个路由都要求**会话登录**：
- Token 自己不能创建另一个 Token（否则一把泄露的只读凭据可以自我续命、无限扩散）；
  中间件 `auth.token_guard` 已经先一步把「带 Bearer 的非 GET」判成 405，这里再做一次
  显式检查——两道防线，删掉任何一道都不该让这条约束失效。
- 明文只在 POST 的响应体里出现一次，之后服务端无复原路径（库里只有 SHA-256 与 prefix）。

响应格式与 api_config 一致：成功 `{"ok": true, "data": ...}`，失败
`{"ok": false, "error": "人话"}` + 状态码（404 不存在 / 405 用 Token 调 / 401 未登录）。
"""
from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request

import auth
from auth import require_auth
from schemas import TokenIn, fail, ok

router = APIRouter(prefix="/api", tags=["token"], dependencies=[Depends(require_auth)])


def _run(action: Callable[[], Any]) -> Any:
    """同步动作统一错误映射（与 api_config._run 的约定保持一致）。"""
    try:
        return ok(action())
    except LookupError as exc:
        return fail(str(exc), 404)
    except (ValueError, TypeError) as exc:
        return fail(str(exc), 400)


def _session_only(request: Request) -> None:
    """Token 管理接口只接受会话登录：用 Bearer 调用一律拒绝。"""
    if auth.bearer_token(request):
        raise HTTPException(
            status_code=405, detail="Token 管理接口需使用会话登录，不能用只读 Token 调用"
        )


@router.get("/token")
def list_tokens(request: Request) -> Any:
    """GET /api/token：列出 Token 摘要（label / prefix / 时间），**不含明文与哈希**。"""

    def action() -> Any:
        _session_only(request)
        return {"items": auth.list_tokens()}

    return _run(action)


@router.post("/token")
def create_token(body: TokenIn, request: Request) -> Any:
    """POST /api/token：创建只读 Token，响应体里的 `token` 字段只出现这一次。"""

    def action() -> Any:
        _session_only(request)
        return auth.create_token(
            body.label,
            body.expires_at,
            auth.client_from_request(request),
            body.remark,
        )

    return _run(action)


@router.delete("/token/{token_id}")
def revoke_token(token_id: int, request: Request) -> Any:
    """DELETE /api/token/{id}：吊销（软删除，保留审计行）；已吊销再调视为成功。"""

    def action() -> Any:
        _session_only(request)
        return auth.revoke_token(int(token_id))

    return _run(action)


__all__ = ["router"]
