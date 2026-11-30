"""认证与用户管理路由：POST /api/login、POST /api/logout、GET /api/session 及 /api/users CRUD。

除 login/session 外，其它 API 路由均在各自 router 上挂 require_auth 依赖。
"""
from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse

import auth
import db
from auth import require_auth, require_level
from schemas import LoginIn, PasswordIn, UserCreateIn, UserUpdateIn, fail, ok

router = APIRouter(prefix="/api", tags=["auth"])

_USER_PUBLIC_COLS: str = "id, username, display_name, level, is_enabled, created_at, updated_at"


def _require_admin_session(request: Request) -> dict[str, Any]:
    """用户管理接口守卫：需 level >= 4 且仅允许 Cookie 会话（拒绝 Bearer Token）。"""
    if auth.bearer_token(request):
        raise HTTPException(
            status_code=403,
            detail="用户管理接口仅允许会话登录访问，不能使用只读 API Token",
        )
    info = require_level(4)(request)
    if info.get("via") != "session":
        raise HTTPException(status_code=403, detail="用户管理接口仅允许会话登录访问")
    return info


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response) -> JSONResponse:
    """登录（兼容单口令 admin 与 user_account 多级账号），成功写 ems_session cookie。"""
    return auth.login(
        body.password,
        response,
        auth.client_from_request(request),
        username=body.username,
    )


@router.post("/logout", dependencies=[Depends(require_auth)])
def logout(request: Request) -> JSONResponse:
    """登出：清除内存会话与 cookie（需登录）。"""
    return auth.logout(request)


@router.post("/password", dependencies=[Depends(require_auth)])
def change_password(body: PasswordIn) -> JSONResponse:
    """修改登录密码（需登录）；成功后所有会话失效。"""
    return auth.change_password(body.old_password, body.new_password)


@router.get("/session")
def session(request: Request) -> dict:
    """会话状态查询（无需登录，始终 ok:true）。

    配置损坏时不抛 503：前端仍要知道「服务活着但登录被禁用」，
    否则只会看到一个语焉不详的失败提示。
    """
    info = auth.current_session_info(request)
    try:
        return ok({
            "authenticated": info["via"] != "none",
            "must_change_password": auth.must_change_password(),
            "username": info["username"],
            "level": info["level"],
        })
    except auth.ConfigError:
        return ok({
            "authenticated": False,
            "must_change_password": False,
            "username": "",
            "level": 0,
            "config_error": True,
        })


@router.get("/users")
def list_users(request: Request, _admin: dict[str, Any] = Depends(_require_admin_session)) -> Any:
    """GET /api/users：列出多级账号（不含 password_hash，需 L4 会话）。"""
    rows = db.query(f"SELECT {_USER_PUBLIC_COLS} FROM user_account ORDER BY id")
    return ok({"items": [dict(r) for r in rows]})


@router.post("/users")
def create_user(
    body: UserCreateIn,
    request: Request,
    admin: dict[str, Any] = Depends(_require_admin_session),
) -> Any:
    """POST /api/users：创建多级账号（level 0~4，username 不能为 admin）。"""
    username: str = (body.username or "").strip()
    if not username:
        return fail("用户名不能为空", 400)
    if username.lower() == "admin":
        return fail("不能使用保留用户名 admin", 400)
    if not body.password:
        return fail("密码不能为空", 400)
    if not 0 <= int(body.level) <= 4:
        return fail("权限级别 level 必须在 0~4 之间", 400)

    pw_hash: str = auth.hash_password(body.password)
    try:
        user_id: int = db.execute(
            "INSERT INTO user_account (username, password_hash, display_name, level, is_enabled) "
            "VALUES (?, ?, ?, ?, 1)",
            (username, pw_hash, (body.display_name or "").strip(), int(body.level)),
        )
    except sqlite3.IntegrityError:
        return fail(f"用户名 '{username}' 已存在", 400)

    row = db.query_one(f"SELECT {_USER_PUBLIC_COLS} FROM user_account WHERE id=?", (user_id,))
    db.log_event(
        "info", "api", "USER_CREATED",
        f"管理员 {admin['username']} 创建用户 {username}（L{int(body.level)}）",
        ref_id=user_id,
    )
    return ok(dict(row) if row is not None else {})


@router.put("/users/{user_id}")
def update_user(
    user_id: int,
    body: UserUpdateIn,
    request: Request,
    admin: dict[str, Any] = Depends(_require_admin_session),
) -> Any:
    """PUT /api/users/{user_id}：更新 display_name / level / is_enabled，可选重置 password。"""
    existing = db.query_one(f"SELECT {_USER_PUBLIC_COLS} FROM user_account WHERE id=?", (int(user_id),))
    if existing is None:
        return fail(f"用户 id={user_id} 不存在", 404)

    display_name: str = (
        existing["display_name"] if body.display_name is None else body.display_name.strip()
    )
    level: int = int(existing["level"]) if body.level is None else int(body.level)
    if not 0 <= level <= 4:
        return fail("权限级别 level 必须在 0~4 之间", 400)
    is_enabled: int = int(existing["is_enabled"]) if body.is_enabled is None else int(body.is_enabled)
    if is_enabled not in (0, 1):
        return fail("is_enabled 仅支持 0 或 1", 400)

    if body.password is not None and body.password != "":
        pw_hash: str = auth.hash_password(body.password)
        db.execute(
            "UPDATE user_account SET display_name=?, level=?, is_enabled=?, password_hash=?, "
            "updated_at=datetime('now') WHERE id=?",
            (display_name, level, is_enabled, pw_hash, int(user_id)),
        )
    else:
        db.execute(
            "UPDATE user_account SET display_name=?, level=?, is_enabled=?, "
            "updated_at=datetime('now') WHERE id=?",
            (display_name, level, is_enabled, int(user_id)),
        )

    if is_enabled == 0 or (body.password is not None and body.password != ""):
        auth.revoke_user_sessions(str(existing["username"]))

    updated = db.query_one(f"SELECT {_USER_PUBLIC_COLS} FROM user_account WHERE id=?", (int(user_id),))
    db.log_event(
        "info", "api", "USER_UPDATED",
        f"管理员 {admin['username']} 更新用户 {existing['username']}（L{level}, enabled={is_enabled}）",
        ref_id=int(user_id),
    )
    return ok(dict(updated) if updated is not None else {})


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    request: Request,
    admin: dict[str, Any] = Depends(_require_admin_session),
) -> Any:
    """DELETE /api/users/{user_id}：删除用户并清理其活跃会话。"""
    existing = db.query_one(f"SELECT {_USER_PUBLIC_COLS} FROM user_account WHERE id=?", (int(user_id),))
    if existing is None:
        return fail(f"用户 id={user_id} 不存在", 404)
    db.execute("DELETE FROM user_account WHERE id=?", (int(user_id),))
    auth.revoke_user_sessions(str(existing["username"]))
    db.log_event(
        "info", "api", "USER_DELETED",
        f"管理员 {admin['username']} 删除用户 {existing['username']}",
        ref_id=int(user_id),
    )
    return ok({"deleted": int(user_id)})


__all__ = ["router", "require_auth"]
