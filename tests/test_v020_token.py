"""v0.2.0 批次 1 · 只读 API Token（约定 B）。

这里钉住的是**安全底线**，而不是「功能能跑」：
  1. 明文只返回一次，库里只有 SHA-256 与 prefix（备份被拷走不等于凭据泄漏）；
  2. 带 Bearer 的非 GET 一律 405，且响应体是 JSON 而不是裸 500（中间件里抛
     HTTPException 就得不到这个结果）；
  3. **默认密码状态下 Token 一律 403**：否则 POST /api/token 就是绕过强制改密的通道；
  4. Bearer 优先于 Cookie：Cookie 已登录却用错 Token 必须 401，不能静默成功；
  5. last_used_at 60 秒内最多写一次（大屏每秒轮询不能把 SQLite 写锁打满）。
"""
from __future__ import annotations

import hashlib

import httpx
import pytest

import auth
import db
import main
from helpers import run


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


@pytest.fixture(autouse=True)
def _clean_token_state():
    """清掉节流表：否则相邻用例会因为 60 秒窗口内的缓存看不到「更新了 last_used_at」。"""
    auth._TOKEN_TOUCH.clear()
    yield
    auth._TOKEN_TOUCH.clear()


async def _login(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/login", json={"password": "ems2026"})
    assert response.status_code == 200, response.text


async def _create(client: httpx.AsyncClient, label: str = "组态王只读") -> dict:
    response = await client.post("/api/token", json={"label": label})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    return body["data"]


def _bearer(plain: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {plain}"}


def test_create_returns_plaintext_once_and_stores_only_hash(ready_db):
    """创建返回明文；库里是 sha256、prefix 是前 8 位，全库搜不到明文。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            data = await _create(client)

            plain: str = data["token"]
            assert plain.startswith("ems_")
            assert len(plain) == 47
            assert data["prefix"] == plain[:8]
            assert data["label"] == "组态王只读"

            row = db.query_one("SELECT * FROM api_token WHERE id=?", (data["id"],))
            assert row["token_hash"] == hashlib.sha256(plain.encode("utf-8")).hexdigest()
            assert len(row["token_hash"]) == 64
            assert row["prefix"] == plain[:8]
            assert row["revoked_at"] is None and row["expires_at"] is None

            # 明文不得出现在任何一列里（备份被拷走 = 凭据泄漏，这是本用例的重点）
            for column in ("label", "token_hash", "prefix", "created_ip", "remark"):
                value = row[column]
                assert value is None or plain not in str(value), f"{column} 里出现了明文"

            # 列表接口不回明文、不回哈希，只给 prefix
            listing = (await client.get("/api/token")).json()["data"]["items"]
            assert len(listing) == 1
            item = listing[0]
            assert "token" not in item and "token_hash" not in item
            assert item["prefix"] == plain[:8]

            # 再创建一把，明文互不相同
            other = await _create(client, "大屏只读")
            assert other["token"] != plain
            assert other["prefix"] != plain[:8] or other["id"] != data["id"]

    run(scenario())


def test_token_can_read_but_never_write(ready_db):
    """有效 Token：GET 放行；POST/PUT/DELETE 一律 405，且响应体是 JSON。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            plain: str = (await _create(client))["token"]
            headers: dict[str, str] = _bearer(plain)

            read = await client.get("/api/daily", headers=headers)
            assert read.status_code == 200, read.text
            assert read.json()["ok"] is True

            write_calls = [
                ("POST", "/api/settle", {"day_start": None}),
                ("POST", "/api/config/node", {"name": "只读Token不许建节点"}),
                ("PUT", "/api/config/node/1", {"name": "只读Token不许改名"}),
                ("DELETE", "/api/config/node/1", None),
                ("POST", "/api/token", {"label": "Token 自己签发 Token"}),
                ("OPTIONS", "/api/daily", None),
            ]
            for method, path, payload in write_calls:
                response = await client.request(method, path, json=payload, headers=headers)
                assert response.status_code == 405, f"{method} {path} 期望 405，实际 {response.status_code}"
                assert response.headers["content-type"].startswith("application/json")
                body = response.json()
                assert body["ok"] is False and "Token" in body["error"]

    run(scenario())


def test_anonymous_health_check_is_not_forced_to_carry_token(ready_db):
    """中间件只做方法闸门、不校验有效性：/healthz 匿名（甚至带错 Token）仍 200。"""
    async def scenario():
        async with _client() as client:
            assert (await client.get("/healthz")).status_code == 200
            assert (await client.get("/healthz", headers=_bearer("ems_" + "x" * 40))).status_code == 200

    run(scenario())


def test_invalid_or_expired_or_revoked_token_is_401(ready_db):
    """无效 / 过期 / 已吊销 → 401，且不透露具体原因（避免枚举）。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            data = await _create(client)
            plain: str = data["token"]

            bad = await client.get("/api/daily", headers=_bearer("ems_not_a_real_token_at_all_1234567890"))
            assert bad.status_code == 401, bad.text
            assert bad.json()["ok"] is False

            garbage = await client.get("/api/daily", headers=_bearer("whatever"))
            assert garbage.status_code == 401

            # 过期
            db.execute("UPDATE api_token SET expires_at=? WHERE id=?", (1, data["id"]))
            expired = await client.get("/api/daily", headers=_bearer(plain))
            assert expired.status_code == 401

            # 吊销
            db.execute("UPDATE api_token SET expires_at=NULL WHERE id=?", (data["id"],))
            revoke = await client.delete(f"/api/token/{data['id']}")
            assert revoke.status_code == 200
            assert revoke.json()["data"]["already_revoked"] is False
            revoked = await client.get("/api/daily", headers=_bearer(plain))
            assert revoked.status_code == 401

            # 已吊销的再吊销一次视为成功（幂等，不报 404）
            again = await client.delete(f"/api/token/{data['id']}")
            assert again.status_code == 200 and again.json()["data"]["already_revoked"] is True

    run(scenario())


def test_revoke_unknown_token_is_404(ready_db):
    """吊销不存在的 Token → 404（风格与 api_config 的 LookupError→404 一致）。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            response = await client.delete("/api/token/9999")
            assert response.status_code == 404
            assert response.json()["ok"] is False

    run(scenario())


def test_token_rejected_while_default_password_in_use(isolated_db):
    """B-3 核心用例：默认密码状态下有效 Token 必须 403。

    否则「默认密码 -> POST /api/token -> 永久只读凭据」就绕开了强制改密，
    而且改密后旧 Token 仍然有效（改密不吊销 Token 是刻意设计）。
    """
    async def scenario():
        assert auth.must_change_password() is True
        data = auth.create_token("默认密码下签发")
        async with _client() as client:
            response = await client.get("/api/daily", headers=_bearer(data["token"]))
            assert response.status_code == 403, response.text
            assert "默认密码" in response.json()["error"]

    run(scenario())


def test_bearer_takes_priority_over_valid_cookie(ready_db):
    """Cookie 已登录 + Bearer 无效 → 401（不得静默回落到 Cookie）。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            assert (await client.get("/api/daily")).status_code == 200  # Cookie 有效
            response = await client.get(
                "/api/daily", headers=_bearer("ems_invalid_token_for_priority_test_000000")
            )
            assert response.status_code == 401, "Bearer 存在但不合法时不能静默使用 Cookie"

    run(scenario())


def test_last_used_at_is_written_and_throttled(ready_db):
    """首次使用写 last_used_at + TOKEN_FIRST_USE；60 秒窗口内再请求不重复写。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            data = await _create(client)
            headers: dict[str, str] = _bearer(data["token"])
            token_id: int = data["id"]

            assert (await client.get("/api/daily", headers=headers)).status_code == 200
            first = db.query_one("SELECT last_used_at, last_used_ip FROM api_token WHERE id=?", (token_id,))
            assert first["last_used_at"] is not None
            assert first["last_used_ip"] == "127.0.0.1" or first["last_used_ip"] == "testclient"
            assert db.query_one(
                "SELECT COUNT(*) AS c FROM event_log WHERE code='TOKEN_FIRST_USE'"
            )["c"] == 1

            # 埋一个哨兵值：节流窗口内的请求不得覆盖它
            db.execute("UPDATE api_token SET last_used_at=11111 WHERE id=?", (token_id,))
            assert (await client.get("/api/daily", headers=headers)).status_code == 200
            assert int(db.query_one("SELECT last_used_at FROM api_token WHERE id=?", (token_id,))["last_used_at"]) == 11111

            # 模拟 60 秒已过（清掉进程内节流记录）
            auth._TOKEN_TOUCH.clear()
            assert (await client.get("/api/daily", headers=headers)).status_code == 200
            refreshed = int(db.query_one("SELECT last_used_at FROM api_token WHERE id=?", (token_id,))["last_used_at"])
            assert refreshed != 11111

            # 第二次及以后的使用不再写 TOKEN_FIRST_USE
            assert db.query_one(
                "SELECT COUNT(*) AS c FROM event_log WHERE code='TOKEN_FIRST_USE'"
            )["c"] == 1

    run(scenario())


def test_touch_failure_does_not_break_authentication(ready_db, monkeypatch):
    """记录使用时间失败必须只吞掉：一次 SQLite 抖动不能让整块大屏 401。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            plain: str = (await _create(client))["token"]

            def broken_execute(sql: str, params: tuple | list = ()) -> int:
                raise db.sqlite3.OperationalError("database is locked")

            monkeypatch.setattr(db, "execute", broken_execute)
            auth._TOKEN_TOUCH.clear()
            response = await client.get("/api/daily", headers=_bearer(plain))
            assert response.status_code == 200, "写 last_used_at 失败不得影响鉴权"

    run(scenario())


def test_auth_failures_are_audited(ready_db):
    """鉴权失败记 TOKEN_AUTH_FAIL（不含明文）；创建/吊销记 TOKEN_CREATED/TOKEN_REVOKED。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            data = await _create(client)
            plain: str = data["token"]

            await client.get("/api/daily", headers=_bearer("ems_" + "z" * 42))
            fail_row = db.query_one("SELECT * FROM event_log WHERE code='TOKEN_AUTH_FAIL' ORDER BY id DESC")
            assert fail_row is not None and fail_row["level"] == "warn"
            assert plain not in str(fail_row["message"])

            await client.delete(f"/api/token/{data['id']}")
            revoked = db.query_one("SELECT * FROM event_log WHERE code='TOKEN_REVOKED' ORDER BY id DESC")
            assert revoked is not None and revoked["ref_id"] == data["id"]
            assert plain not in str(revoked["message"])

            created = db.query_one("SELECT * FROM event_log WHERE code='TOKEN_CREATED' ORDER BY id DESC")
            assert created is not None and created["ref_id"] == data["id"]
            assert plain[:8] in str(created["message"])
            assert plain not in str(created["message"]), "审计日志绝不能出现明文"

    run(scenario())


def test_token_management_requires_login(ready_db):
    """未登录不能列出/创建/吊销 Token。"""
    async def scenario():
        async with _client() as client:
            assert (await client.get("/api/token")).status_code == 401
            assert (await client.post("/api/token", json={"label": "x"})).status_code == 401
            assert (await client.delete("/api/token/1")).status_code == 401

    run(scenario())


def test_token_label_is_validated(ready_db):
    """label 必填且非空（列表里只能靠 label 区分是哪个 Token）。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            empty = await client.post("/api/token", json={"label": "   "})
            assert empty.status_code == 422
            missing = await client.post("/api/token", json={})
            assert missing.status_code == 422
            too_long = await client.post("/api/token", json={"label": "x" * 65})
            assert too_long.status_code == 422

    run(scenario())


def test_create_token_rejects_blank_label_at_service_layer(isolated_db):
    """服务层也要拦：不经过 HTTP 层（脚本/内部调用）时不能建出空 label 的 Token。"""
    with pytest.raises(ValueError):
        auth.create_token("   ")
    with pytest.raises(ValueError):
        auth.create_token("x" * 65)
    assert int(db.query_one("SELECT COUNT(*) AS c FROM api_token")["c"]) == 0


def test_token_hash_is_deterministic_and_salted_by_entropy_only(ready_db):
    """哈希口径固定：同一明文必须得到同一哈希（唯一查找键依赖这一点）。"""
    data = auth.create_token("哈希口径")
    assert auth.token_hash(data["token"]) == db.query_one(
        "SELECT token_hash FROM api_token WHERE id=?", (data["id"],)
    )["token_hash"]
    assert auth.verify_token(data["token"]) is not None
    assert auth.verify_token(data["token"] + "x") is None


def test_token_management_rejects_bearer_even_on_get(ready_db):
    """纵深防御：带 Bearer 的 GET /api/token 也要被拒（中间件只拦非 GET）。

    一把泄露的只读凭据如果能列出/吊销其它 Token，就能自我续命、无限扩散；
    这里断言的是 api_token.py 里的显式检查，而不是中间件（中间件放行 GET）。
    """
    async def scenario():
        async with _client() as client:
            await _login(client)
            plain: str = (await _create(client))["token"]
            headers: dict[str, str] = _bearer(plain)
            for method, path in (("GET", "/api/token"),):
                response = await client.request(method, path, headers=headers)
                assert response.status_code == 405, response.text
                assert "会话登录" in response.json()["error"]

    run(scenario())

