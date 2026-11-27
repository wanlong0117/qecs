"""v0.2.0 批次 1 · 数据保留策略可配（retention_policy 单行表）。

验收重点是「升级后行为零变化」：
  · 表为空 → 回落 settings 常量（90 天 / 20000 条），不需要回填迁移；
  · 改了值 → purge_old_readings 立刻按新值生效，而分批删除与事务结构一行未动；
  · 越界值（0 / -1 / 99999）一律 clamp，不抛——写库前夹紧，读的时候再夹一次，
    挡住「运维用 sqlite3 手改一个 0 上去、第二天把全部原始读数删空」。
"""
from __future__ import annotations

import httpx
import pytest

import db
import main
from aggregation import aggregator, clamp_retention, load_retention, save_retention
from helpers import add_reading, create_device, create_point, run
from settings import (
    EVENT_LOG_MAX_ROWS,
    RETENTION_DAYS,
    RETENTION_DAYS_MAX,
    RETENTION_DAYS_MIN,
    RETENTION_EVENT_ROWS_MAX,
    RETENTION_EVENT_ROWS_MIN,
)

DAY = 86400
BASE = 1_767_225_600  # 2026-01-01 00:00:00 UTC


def _purge_now() -> int:
    """在固定基准日上跑一次清理（避免用真实时钟导致边界漂移）。"""
    return aggregator.purge_old_readings(BASE)


def _add_old_readings(offsets: tuple[tuple[int, float], ...]) -> int:
    device_id: int = create_device()
    point_id: int = create_point(device_id)
    for offset_days, value in offsets:
        add_reading(point_id, BASE - offset_days * DAY, value)
    return point_id


def test_load_retention_falls_back_to_settings_when_table_empty(isolated_db):
    """表为空（老库刚升到 v11）：回落 90 天 / 20000 条，行为与 v0.1.10 一致。"""
    assert int(db.query_one("SELECT COUNT(*) AS c FROM retention_policy")["c"]) == 0
    assert load_retention() == (RETENTION_DAYS, EVENT_LOG_MAX_ROWS)
    assert load_retention() == (90, 20000)


def test_load_retention_falls_back_when_table_missing(isolated_db):
    """表不存在（只读库、旧备份被直接打开）时也必须回落，而不是抛异常。"""
    db.execute("DROP TABLE retention_policy")
    assert load_retention() == (RETENTION_DAYS, EVENT_LOG_MAX_ROWS)


def test_save_and_load_roundtrip(isolated_db):
    """写入后读回同一组值，且只留一行（单行表）。"""
    assert save_retention(30, 5000) == (30, 5000)
    assert load_retention() == (30, 5000)
    assert int(db.query_one("SELECT COUNT(*) AS c FROM retention_policy")["c"]) == 1
    assert save_retention(60, 8000) == (60, 8000)
    assert int(db.query_one("SELECT COUNT(*) AS c FROM retention_policy")["c"]) == 1
    assert load_retention() == (60, 8000)


@pytest.mark.parametrize(
    ("raw_days", "raw_rows", "expected"),
    [
        (0, 0, (RETENTION_DAYS_MIN, RETENTION_EVENT_ROWS_MIN)),
        (-1, -5, (RETENTION_DAYS_MIN, RETENTION_EVENT_ROWS_MIN)),
        (99999, 99_999_999, (RETENTION_DAYS_MAX, RETENTION_EVENT_ROWS_MAX)),
        (30, 5000, (30, 5000)),
        (7, 1000, (7, 1000)),
        (3650, 1_000_000, (3650, 1_000_000)),
    ],
)
def test_clamp_retention_bounds(raw_days, raw_rows, expected):
    """边界值被夹紧而不是抛异常（现场不知道上限，夹紧比拒绝更好用）。"""
    assert clamp_retention(raw_days, raw_rows) == expected


def test_clamp_retention_handles_bad_types():
    """类型非法（None / 字符串）回落默认值，不抛——读配置不能让结算循环崩。"""
    assert clamp_retention(None, "abc") == (RETENTION_DAYS, EVENT_LOG_MAX_ROWS)  # type: ignore[arg-type]


def test_purge_uses_settings_default_when_policy_empty(isolated_db):
    """策略表为空：100 天前的读数被删，80 天前的留着（= 默认 90 天）。"""
    _add_old_readings(((100, 1.0), (80, 2.0)))
    removed = _purge_now()
    assert removed == 1
    remaining = {int(row["ts"]) for row in db.query("SELECT ts FROM reading")}
    assert remaining == {BASE - 80 * DAY}


def test_purge_respects_configured_days(isolated_db):
    """把保留天数改成 30 天：40 天前的读数立刻被删，20 天前的留着。"""
    _add_old_readings(((40, 1.0), (20, 2.0)))
    save_retention(30, EVENT_LOG_MAX_ROWS)
    removed = _purge_now()
    assert removed == 1
    remaining = {int(row["ts"]) for row in db.query("SELECT ts FROM reading")}
    assert remaining == {BASE - 20 * DAY}


def test_purge_trims_event_log_to_configured_rows(isolated_db):
    """事件日志按配置条数裁剪：留最新的，删最旧的。"""
    with db.locked_conn() as conn:
        conn.executemany(
            "INSERT INTO event_log (ts, level, source, code, message) VALUES (?,?,?,?,?)",
            [(BASE + index, "info", "api", "BULK", f"第 {index} 条") for index in range(1500)],
        )
        conn.commit()
    save_retention(RETENTION_DAYS, RETENTION_EVENT_ROWS_MIN)
    _purge_now()
    assert int(db.query_one("SELECT COUNT(*) AS c FROM event_log")["c"]) == RETENTION_EVENT_ROWS_MIN
    messages = {str(row["message"]) for row in db.query("SELECT message FROM event_log")}
    assert "第 1499 条" in messages, "最新的必须留着"
    assert "第 0 条" not in messages, "最旧的必须裁掉"


def test_purge_logs_effective_retention_days(isolated_db):
    """清理事件里要写**实际生效**的天数，否则现场看日志会以为是 90 天。"""
    _add_old_readings(((40, 1.0),))
    save_retention(30, EVENT_LOG_MAX_ROWS)
    _purge_now()
    row = db.query_one("SELECT message FROM event_log WHERE code='RETENTION_PURGE'")
    assert row is not None and "30 天前" in str(row["message"])


def test_purge_uses_clamped_value_even_if_db_was_hand_edited(isolated_db):
    """手改库塞进 0 天：读的时候再夹一次（>=7 天），不能把全部原始读数删空。"""
    _add_old_readings(((3, 1.0), (20, 2.0)))
    db.execute("INSERT INTO retention_policy (id, reading_days, event_log_max_rows) VALUES (1, 0, 0)")
    assert load_retention() == (RETENTION_DAYS_MIN, RETENTION_EVENT_ROWS_MIN)
    # 生效值是 7 天：3 天前的留着（若按 0 天算会被清空），20 天前的删掉
    assert _purge_now() == 1
    remaining = {int(row["ts"]) for row in db.query("SELECT ts FROM reading")}
    assert remaining == {BASE - 3 * DAY}


# ------------------------------ HTTP 层 ------------------------------
def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


async def _login(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/login", json={"password": "ems2026"})
    assert response.status_code == 200, response.text


def test_retention_api_get_and_put(ready_db):
    """GET 给默认值与边界；PUT 落库并写 CONFIG_CHANGE 审计。"""
    async def scenario():
        async with _client() as client:
            await _login(client)

            current = (await client.get("/api/config/retention")).json()["data"]
            assert current["reading_days"] == RETENTION_DAYS
            assert current["event_log_max_rows"] == EVENT_LOG_MAX_ROWS
            assert current["defaults"] == {
                "reading_days": RETENTION_DAYS,
                "event_log_max_rows": EVENT_LOG_MAX_ROWS,
            }
            assert current["bounds"]["reading_days_min"] == RETENTION_DAYS_MIN
            assert current["bounds"]["event_log_max_rows_max"] == RETENTION_EVENT_ROWS_MAX

            updated = await client.put(
                "/api/config/retention",
                json={"reading_days": 30, "event_log_max_rows": 5000},
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["data"] == {"reading_days": 30, "event_log_max_rows": 5000}
            assert db.query_one("SELECT reading_days FROM retention_policy WHERE id=1")["reading_days"] == 30

            audit = db.query_one("SELECT * FROM event_log WHERE code='CONFIG_CHANGE' ORDER BY id DESC")
            assert audit is not None and "30 天" in str(audit["message"])

            again = (await client.get("/api/config/retention")).json()["data"]
            assert again["reading_days"] == 30 and again["event_log_max_rows"] == 5000

    run(scenario())


def test_retention_api_clamps_out_of_range_values(ready_db):
    """越界值走 clamp，不返回 400（现场不知道上限）。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            response = await client.put(
                "/api/config/retention",
                json={"reading_days": 0, "event_log_max_rows": 1},
            )
            assert response.status_code == 200
            assert response.json()["data"] == {
                "reading_days": RETENTION_DAYS_MIN,
                "event_log_max_rows": RETENTION_EVENT_ROWS_MIN,
            }

    run(scenario())


def test_retention_api_rejects_bad_types(ready_db):
    """类型错误必须拦（422，与全项目 RequestValidationError 的口径一致）。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            response = await client.put(
                "/api/config/retention",
                json={"reading_days": "三十天", "event_log_max_rows": 5000},
            )
            assert response.status_code == 422
            assert response.json()["ok"] is False

    run(scenario())


def test_retention_api_requires_session_not_token(ready_db):
    """只读 API Token 不能改保留策略（否则一把只读凭据能把数据删到 7 天）。"""
    async def scenario():
        async with _client() as client:
            await _login(client)
            plain: str = (await client.post("/api/token", json={"label": "只读"})).json()["data"]["token"]
            response = await client.put(
                "/api/config/retention",
                json={"reading_days": 7, "event_log_max_rows": 1000},
                headers={"Authorization": f"Bearer {plain}"},
            )
            assert response.status_code == 405
            assert response.json()["ok"] is False

    run(scenario())


def test_retention_api_requires_login(ready_db):
    """未登录不能读也不能写保留策略。"""
    async def scenario():
        async with _client() as client:
            assert (await client.get("/api/config/retention")).status_code == 401
            assert (await client.put(
                "/api/config/retention", json={"reading_days": 30, "event_log_max_rows": 5000}
            )).status_code == 401

    run(scenario())
