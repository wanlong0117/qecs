"""v0.2.0 批次 2 · 独立 QA 验证（告警引擎 + 告警配置 API）。

与 `test_v020_alert_engine.py` / `test_v020_alert_api.py` 的分工：

  · 那两个文件验的是「功能对不对」；
  · 本文件验的是**设计承诺能不能被推翻**——每条用例都先自己构造出攻击场景，
    再断言承诺成立。不看自检报告，不重复实现里的辅助函数（钉钉签名是独立复算的）。

覆盖 lead 点名的 9 条攻击面（A1~A9）与 6 条数据/接口正确性（B10~B15）。
"""
from __future__ import annotations

import ast
import asyncio
import base64
import hashlib
import hmac
import json
import pathlib
import time
import urllib.error
import urllib.parse
from typing import Any

import httpx
import pytest

import db
from alert import (
    RESULT_FAILED,
    RESULT_SENT,
    RESULT_SKIPPED,
    AlertEngine,
    AlertMessage,
    DingtalkTemplate,
    Notifier,
    WecomTemplate,
    alert_engine,
)
from helpers import (
    add_reading,
    create_device,
    create_meter,
    create_node,
    create_point,
    link_point,
    run,
)
from settings import SECONDS_PER_DAY

ROOT: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent
PASSWORD = "ems2026"

WEBHOOK_OK: str = '{"errcode":0,"errmsg":"ok"}'


# ---------------------------------------------------------------------------
# 测试替身（本文件自备，不复用别的测试文件的私有 helper）
# ---------------------------------------------------------------------------
class _Resp:
    """最小 urlopen 返回值：支持 `with ... as r: r.read()`。"""

    def __init__(self, body: str = WEBHOOK_OK) -> None:
        self._body: bytes = body.encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *exc_info: Any) -> bool:
        return False


class _Opener:
    """假 opener：记调用次数与 URL，可指定每次都抛的异常。"""

    def __init__(self, error: Exception | None = None, body: str = WEBHOOK_OK) -> None:
        self.error: Exception | None = error
        self.body: str = body
        self.urls: list[str] = []

    def __call__(self, request: Any, timeout: float | None = None) -> _Resp:
        self.urls.append(str(request.full_url))
        if self.error is not None:
            raise self.error
        return _Resp(self.body)

    @property
    def calls(self) -> int:
        return len(self.urls)


def _notifier(url: str = "http://127.0.0.1:1/hook", **kwargs: Any) -> Notifier:
    """构造不等退避的 Notifier（retry_base_sec=0，用例不真的睡）。"""
    options: dict[str, Any] = {"retry_base_sec": 0.0, "timeout_sec": 1.0}
    options.update(kwargs)
    return Notifier(WecomTemplate(), url, **options)


def _rule(**fields: Any) -> int:
    """直接写库建规则（API 路径由 B 组用例覆盖）。"""
    values: dict[str, Any] = {
        "rule_type": "device_offline",
        "name": "网关断线",
        "severity": "error",
        "suppress_sec": 1800,
        "notify_recovery": 1,
        "is_enabled": 1,
        "created_at": 0,
        "updated_at": 0,
    }
    values.update(fields)
    columns: str = ", ".join(values)
    marks: str = ", ".join("?" for _ in values)
    return int(db.execute(f"INSERT INTO alert_rule ({columns}) VALUES ({marks})", tuple(values.values())))


def _silence(device_id: int, now: int, seconds: int = 7200) -> None:
    """把设备改成「已经 seconds 秒没有成功采集」。"""
    db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now - seconds, device_id))


def _state(rule_id: int, target: str) -> dict[str, Any] | None:
    row = db.query_one(
        "SELECT * FROM alert_state WHERE rule_id=? AND target_key=?", (rule_id, target)
    )
    return dict(row) if row is not None else None


def _msg(target: str, rule_id: int = 1) -> AlertMessage:
    return AlertMessage(
        rule_id=rule_id, rule_type="device_offline", target_key=target, title=target, fired_at=0
    )


def _count_events(code: str) -> int:
    row = db.query_one("SELECT COUNT(*) AS c FROM event_log WHERE code=?", (code,))
    return int(row["c"]) if row is not None else 0


def _client() -> httpx.AsyncClient:
    import main

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


async def _login(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/login", json={"password": PASSWORD})
    assert response.status_code == 200, response.text


# ---------------------------------------------------------------------------
# A1 · 抑制窗口跨重启仍生效（落库，不是内存）
# ---------------------------------------------------------------------------
def test_a1_suppression_window_survives_engine_restart(isolated_db):
    """进程重启后抑制窗口必须继续生效，否则一次重启就把「已通知」全忘掉。

    构造：触发一次 → 换一个全新的 `AlertEngine` + 全新 `Notifier`（= 进程重启）→
    立刻再评估。若抑制窗口只活在实例内存里，新实例会再发一条。
    """
    now: int = 1_767_225_600
    device_id: int = create_device(name="1#网关")
    _silence(device_id, now, 7200)
    rule_id: int = _rule(device_id=device_id, suppress_sec=1800)

    first = AlertEngine(notifier=_notifier())
    messages = first.evaluate_once(now)
    assert [m.target_key for m in messages] == [f"device:{device_id}"], messages

    stored = _state(rule_id, f"device:{device_id}")
    assert stored is not None and stored["state"] == "firing"
    assert stored["last_notified_at"] == now, "抑制基准必须落库"

    # 「重启」：新引擎、新 notifier，进程内没有任何共享内存
    restarted = AlertEngine(notifier=_notifier())
    assert restarted is not first
    assert restarted.notifier is not first.notifier
    replay = restarted.evaluate_once(now + 60)
    assert replay == [], f"重启后 60s 内不得重复通知，实际又发了 {len(replay)} 条"
    assert restarted.notifier.sent_count == 0

    after = _state(rule_id, f"device:{device_id}")
    assert after is not None
    assert after["suppressed_count"] == 1, "窗口内的重复触发要累加折叠计数"
    assert after["last_notified_at"] == now, "不该刷新通知时刻"

    # 窗口过后（1800s）仍应发一条：证明上面「不发」不是因为链路整体哑了
    over = AlertEngine(notifier=_notifier()).evaluate_once(now + 1800)
    assert [m.target_key for m in over] == [f"device:{device_id}"], over
    assert over[0].suppressed == 1, "过窗口那条要带上折叠次数"


# ---------------------------------------------------------------------------
# A2 · 未配置 webhook 时零网络调用 + 折叠日志
# ---------------------------------------------------------------------------
def test_a2_unconfigured_channel_makes_zero_network_calls(isolated_db, monkeypatch):
    """没配 EMS_ALERT_WEBHOOK 时，任何 code path 都不得碰 socket。

    做法：把 `urllib.request.urlopen` 换成「一被调用就 AssertionError」的哨兵，
    然后跑一整轮「评估 → 逐条投递」。抛了就是真发了网络请求。
    """
    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("未配置通道时不得发起任何网络请求")

    monkeypatch.setattr("urllib.request.urlopen", _boom)

    now: int = 1_767_225_600
    device_id: int = create_device()
    _silence(device_id, now, 7200)
    _rule(device_id=device_id)

    notifier = Notifier(WecomTemplate(), "")  # 空 URL = 未配置
    assert notifier.configured is False
    engine = AlertEngine(notifier=notifier)

    messages = engine.evaluate_once(now)
    assert messages, "未配置通道时评估照常进行（看板要能看到告警状态）"

    async def scenario() -> list[bool]:
        return [await notifier.deliver(message) for message in messages * 3]

    results = run(scenario())
    assert results == [False] * (len(messages) * 3), "未配置时必须报告「没发出去」"
    assert notifier.sent_count == 0
    assert notifier.fail_count == 0, "未配置不是发送失败，不该计入熔断"
    assert notifier.fail_streak == 0

    # 状态照写（设计承诺：只评估不推送）
    assert _state(1, f"device:{device_id}")["state"] == "firing"
    # 折叠日志：多条消息只写一条，且写的是 UNCONFIGURED 而不是 SEND_FAIL
    assert _count_events("ALERT_CHANNEL_UNCONFIGURED") == 1, "必须被 throttled 折叠成一条"
    assert _count_events("ALERT_SEND_FAIL") == 0


# ---------------------------------------------------------------------------
# A3 · 队列满丢「最旧」
# ---------------------------------------------------------------------------
def test_a3_queue_full_drops_oldest_not_newest(isolated_db):
    """全厂断线时队列会瞬间满：必须丢最旧的，最新的（正在发生的）要能进来。"""
    engine = AlertEngine(notifier=_notifier(), queue_max=2)
    assert engine.queue.maxsize == 2

    async def scenario() -> list[str]:
        engine._enqueue(_msg("first"))
        engine._enqueue(_msg("second"))
        engine._enqueue(_msg("third"))  # 挤掉 first
        kept: list[str] = []
        while not engine.queue.empty():
            kept.append(engine.queue.get_nowait().target_key)
            engine.queue.task_done()
        return kept

    kept = run(scenario())
    assert kept == ["second", "third"], f"丢的应该是最旧的 first，实际留下了 {kept}"
    assert engine.dropped == 1
    assert _count_events("ALERT_QUEUE_DROP") == 1

    # 再挤一轮：验证 dropped 累计，且日志仍被折叠（不会每丢一条写一行）
    async def push_again() -> None:
        for target in ("a", "b", "c"):
            engine._enqueue(_msg(target))

    run(push_again())
    assert engine.dropped == 2
    assert _count_events("ALERT_QUEUE_DROP") == 1, "丢弃日志必须折叠"


# ---------------------------------------------------------------------------
# A4 · 重试恰好 3 次、退避按 1s→2s 递增
# ---------------------------------------------------------------------------
def test_a4_retry_exactly_three_times_with_exponential_backoff(isolated_db, monkeypatch):
    """一次失败消息必须恰好试 3 次（不是 2 也不是 4），退避 1s→2s。"""
    slept: list[float] = []

    async def _fake_sleep(delay: float, *args: Any, **kwargs: Any) -> None:
        slept.append(float(delay))

    monkeypatch.setattr(asyncio, "sleep", _fake_sleep)

    opener = _Opener(error=urllib.error.URLError("connection refused"))
    notifier = Notifier(
        WecomTemplate(),
        "http://127.0.0.1:1/hook",
        retry_max=3,
        retry_base_sec=1.0,
        timeout_sec=1.0,
        opener=opener,
    )
    sent = run(notifier.deliver(_msg("device:1")))

    assert sent is False
    assert opener.calls == 3, f"必须恰好 3 次尝试，实际 {opener.calls} 次"
    assert slept == [1.0, 2.0], f"3 次尝试之间只有 2 次退避（1s、2s），实际 {slept}"
    assert notifier.fail_count == 1, "一条消息失败只计一次，不是每次尝试计一次"
    assert notifier.fail_streak == 1


def test_a4b_non_retryable_error_breaks_immediately(isolated_db, monkeypatch):
    """配置类错误（钉钉 310000 关键词/加签）重试无意义：只发 1 次、不退避。"""
    slept: list[float] = []

    async def _fake_sleep(delay: float, *args: Any, **kwargs: Any) -> None:
        slept.append(float(delay))

    monkeypatch.setattr(asyncio, "sleep", _fake_sleep)

    opener = _Opener(body='{"errcode":310000,"errmsg":"sign not match"}')
    template = DingtalkTemplate("SECxxxx")
    notifier = Notifier(
        template, "http://127.0.0.1:1/hook", retry_max=3, retry_base_sec=1.0, opener=opener
    )
    assert run(notifier.deliver(_msg("device:1"))) is False
    assert opener.calls == 1, f"不可重试的错误不该重试，实际 {opener.calls} 次"
    assert slept == []
    assert "加签" in notifier.last_error or "关键词" in notifier.last_error


# ---------------------------------------------------------------------------
# A5 · 熔断后不再发请求，且队列不被堵住
# ---------------------------------------------------------------------------
def test_a5_open_circuit_sends_nothing_and_does_not_clog_queue(isolated_db):
    """连续失败到阈值后：第 N+1 条不产生任何 opener 调用，且熔断期间的积压会被立刻排空。"""
    opener = _Opener(error=urllib.error.URLError("network down"))
    notifier = Notifier(
        WecomTemplate(),
        "http://127.0.0.1:1/hook",
        retry_max=1,
        retry_base_sec=0.0,
        circuit_fails=2,
        circuit_sec=300,
        opener=opener,
    )
    engine = AlertEngine(notifier=notifier)
    assert notifier._circuit_open() is False

    async def scenario() -> list[bool]:
        opened1 = await notifier.deliver(_msg("device:1"))
        opened2 = await notifier.deliver(_msg("device:2"))
        assert (opened1, opened2) == (False, False)
        assert opener.calls == 2, "两次失败各发一次（retry_max=1）"
        assert notifier._circuit_open() is True, "达到阈值后必须熔断"

        # 熔断期间：往队列里积压 5 条，逐条投递，应当全部立即失败且零 opener 调用
        for index in range(5):
            engine._enqueue(_msg(f"device:{index}"))
        results: list[bool] = []
        while not engine.queue.empty():
            message = engine.queue.get_nowait()
            engine.queue.task_done()
            results.append(await notifier.deliver(message))
        return results

    results = run(scenario())
    assert results == [False] * 5
    assert opener.calls == 2, f"熔断期间不得再发请求，实际共 {opener.calls} 次"
    assert engine.queue.empty(), "熔断期间不能把队列堵住（deliver 要立即返回）"
    assert notifier.skipped_count == 5
    assert _count_events("ALERT_CIRCUIT_OPEN") == 1
    assert _count_events("ALERT_SEND_FAIL") == 2


# ---------------------------------------------------------------------------
# A6 · 钉钉签名独立复算（不用实现里的函数反算）
# ---------------------------------------------------------------------------
def test_a6_dingtalk_signature_recomputed_independently():
    """用标准库自己算一遍 sign，与 `sign_url()` 逐字符比对。

    钉钉官方算法：`sign = urlencode(base64(HMAC-SHA256(secret, f"{ts}\\n{secret}")))`，
    ts 是毫秒。这里刻意不使用 alert 模块里任何函数，避免同义反复。
    """
    secret: str = "SEC1a2b3c4d5e6f7g8h9i0j"
    timestamp: int = 1_700_000_000_123
    url: str = "https://oapi.dingtalk.com/robot/send?access_token=abcdef012345"

    string_to_sign = f"{timestamp}\n{secret}"
    digest = hmac.new(secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256).digest()
    expected_sign = urllib.parse.quote_plus(base64.b64encode(digest).decode("utf-8"))

    signed = DingtalkTemplate(secret).sign_url(url, timestamp)
    parsed = urllib.parse.urlsplit(signed)

    # ① 原文逐字符比对：`sign=` 后面必须正好是 urlencode 后的 base64
    assert f"timestamp={timestamp}" in signed, signed
    assert f"sign={expected_sign}" in signed, f"签名原文不一致：\n实现 {signed}\n独立 {expected_sign}"
    # ② 解码后比对：确认编码的只是「同一串 base64」，没有被二次处理
    query = urllib.parse.parse_qs(parsed.query)
    raw_base64: str = base64.b64encode(digest).decode("utf-8")
    assert query["sign"] == [raw_base64], query["sign"]
    assert query["timestamp"] == [str(timestamp)], signed
    assert query["access_token"] == ["abcdef012345"], "原 query 必须保留"
    assert signed.startswith(url + "&"), "已有 ? 时必须用 & 追加，不能出现第二个 ?"
    # ③ base64 里有 + / = 时必须被编码，否则网关会把它当分隔符截断
    assert "%2B" in expected_sign and "%2F" in expected_sign and "%3D" in expected_sign


def test_a6b_dingtalk_signature_changes_with_timestamp_and_secret():
    """签名对 (secret, ts) 敏感：换任一个都必须变，否则等于没有鉴权。"""
    url = "https://oapi.dingtalk.com/robot/send?access_token=t"
    base = DingtalkTemplate("SECa").sign_url(url, 1_700_000_000_000)
    other_ts = DingtalkTemplate("SECa").sign_url(url, 1_700_000_001_000)
    other_secret = DingtalkTemplate("SECb").sign_url(url, 1_700_000_000_000)
    assert base != other_ts
    assert base != other_secret


# ---------------------------------------------------------------------------
# A7 · loop 感知：连续 3 次启停不得卡死，队列/任务每次都是新对象
# ---------------------------------------------------------------------------
def test_a7_three_lifespan_cycles_do_not_hang_or_reuse_loop_objects(ready_db):
    """`TestClient` 连进连出 3 次：每次新 loop ⇒ 任务与队列都必须是新对象。

    踩过的坑：await 一个属于已关闭 loop 的 task 会**永远卡住**（不抛错），
    表现是关停时服务不退、整个测试进程被 SIGKILL。uvicorn --reload 同理。

    为什么下面存的是**对象本身**而不是 `id()`：`id()` 只在对象存活期间唯一。
    原先这里存 `id(alert_engine._tasks)`，而列表在下一轮 `start()` 里被换成新的、
    旧对象随即回收，CPython 会把同一块内存再分配给新列表，于是两轮的 id 相同
    （实测一组的 3 轮里出现 id 重复的概率约 1%~3%，取决于当时的分配历史）——断言的「对象不是新的」
    根本没发生，是**假失败**。抓住引用后地址不可能被复用，断言才真正在测身份。
    """
    from fastapi.testclient import TestClient

    import main

    queues: list[Any] = []
    task_lists: list[list[asyncio.Task[None]]] = []
    loops: list[asyncio.AbstractEventLoop] = []
    for round_index in range(3):
        with TestClient(main.app) as client:
            assert client.get("/healthz").status_code == 200
            assert {task.get_name() for task in alert_engine._tasks} == {
                "ems-alert-evaluate",
                "ems-alert-send",
            }, f"第 {round_index + 1} 轮任务没起来"
            assert not alert_engine._tasks[0].done()
            queues.append(alert_engine.queue)
            task_lists.append(alert_engine._tasks)
            loops.append(alert_engine._tasks[0].get_loop())
        # 退出上下文 = 关停；走到这里就说明没有卡在 gather 里
        assert alert_engine._tasks == [], f"第 {round_index + 1} 轮关停后没清空任务"

    # 前提校验必须放在最前：`start()` 只在 `self._loop is not loop` 时才重建队列，
    # 所以「3 个不同的 queue」**依赖**于「3 个不同的 loop」。反过来先断言 queue，
    # 真出现 loop 被复用时会在 queue 那条上红，报「换 loop 必须重建队列」，
    # 而真因是 loop 被复用 —— 正是前提断言要避免的那类误诊。
    assert len({id(loop) for loop in loops}) == 3, "每轮必须跑在不同的事件循环上"
    assert len({id(queue) for queue in queues}) == 3, "换 loop 必须重建队列，否则会跨 loop 用 Queue"
    # 注意这条不变量由 `start()` 和 `shutdown()` **两处**共同维持：`shutdown()` 也会把
    # `self._tasks` 换成新列表。变异测试实测过：只把 `start()` 的 `= []` 改成原地
    # `.clear()`，本用例**仍然是绿的**（shutdown 兜住了）；必须两处都改成原地复用才会红，
    # 且红在这一行（`assert 1 == 3`）。所以下一个人别以为「只改 start() 更省分配」是安全的。
    assert len({id(tasks) for tasks in task_lists}) == 3, "每轮都应是新的任务列表对象"
    assert all(queue.maxsize == alert_engine._queue_max for queue in queues)


# ---------------------------------------------------------------------------
# A8 · 状态机细节
# ---------------------------------------------------------------------------
def test_a8_resolved_returns_to_normal_but_keeps_resolved_at(isolated_db):
    """`resolved → normal` 收尾后 `resolved_at` 必须保留（看板要显示「上次恢复时间」）。"""
    now: int = 1_767_225_600
    device_id: int = create_device()
    _silence(device_id, now, 7200)
    rule_id = _rule(device_id=device_id, suppress_sec=1800)
    engine = AlertEngine(notifier=_notifier())

    assert engine.evaluate_once(now), "先要触发一次"
    db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now + 10, device_id))
    recovered = engine.evaluate_once(now + 10)
    assert [m.is_recovery for m in recovered] == [True], recovered
    assert recovered[0].duration_sec == 10

    mid = _state(rule_id, f"device:{device_id}")
    assert mid is not None and mid["state"] == "resolved"
    assert mid["resolved_at"] == now + 10

    already = engine.evaluate_once(now + 40)
    assert already == [], "resolved 收尾不发通知"
    final = _state(rule_id, f"device:{device_id}")
    assert final is not None and final["state"] == "normal"
    assert final["resolved_at"] == now + 10, "resolved_at 不得被清空"
    # 收尾只写一次：再评估不应再有变化
    again = engine.evaluate_once(now + 70)
    assert again == []
    assert _state(rule_id, f"device:{device_id}")["updated_at"] == final["updated_at"]


def test_a8b_repeated_hits_accumulate_suppressed_count_without_sending(isolated_db):
    """firing 期间窗口内重复命中：只累加 `suppressed_count`，一条都不发。"""
    now: int = 1_767_225_600
    device_id: int = create_device()
    _silence(device_id, now, 7200)
    rule_id = _rule(device_id=device_id, suppress_sec=1800)
    engine = AlertEngine(notifier=_notifier())

    assert len(engine.evaluate_once(now)) == 1
    for offset, expected in ((30, 1), (60, 2), (90, 3)):
        assert engine.evaluate_once(now + offset) == [], f"+{offset}s 不应重复发送"
        assert _state(rule_id, f"device:{device_id}")["suppressed_count"] == expected
        assert _state(rule_id, f"device:{device_id}")["state"] == "firing"


def test_a8c_recovery_notification_only_when_enabled(isolated_db):
    """`notify_recovery=0`：状态照常 firing→resolved→normal，但一条恢复通知都不发。"""
    now: int = 1_767_225_600
    device_id: int = create_device()
    _silence(device_id, now, 7200)
    rule_id = _rule(device_id=device_id, suppress_sec=1800, notify_recovery=0)
    engine = AlertEngine(notifier=_notifier())

    assert len(engine.evaluate_once(now)) == 1, "触发通知不受 notify_recovery 影响"
    db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now + 10, device_id))
    assert engine.evaluate_once(now + 10) == [], "明确不要恢复通知时不得发送"
    # 但状态必须继续推进，不能永远停在 firing
    assert _state(rule_id, f"device:{device_id}")["state"] == "resolved"
    assert engine.evaluate_once(now + 40) == []
    assert _state(rule_id, f"device:{device_id}")["state"] == "normal"


# ---------------------------------------------------------------------------
# A9 · 写放大为 0
# ---------------------------------------------------------------------------
def test_a9_normal_state_writes_nothing(isolated_db, monkeypatch):
    """normal 态连续评估 10 次，`alert_state` 的 INSERT/UPDATE 必须是 0。

    否则 SQLite 写入会从「按需」变成「每 30 秒 × 规则数 × 目标数」。
    """
    writes: list[str] = []
    real_execute = db.execute

    def _spy(sql: str, params: Any = ()) -> Any:
        if "alert_state" in sql.lower():
            writes.append(sql.strip().split()[0].upper())
        return real_execute(sql, params)

    monkeypatch.setattr(db, "execute", _spy)

    now: int = 1_767_225_600
    silent_device = create_device(name="安静设备")
    rule_id = _rule(device_id=silent_device, suppress_sec=1800)
    engine = AlertEngine(notifier=_notifier())

    for tick in range(10):
        # 模拟健康设备：采集器每轮都会刷新 last_ok_at，所以永远 online
        db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now + tick * 30, silent_device))
        assert engine.evaluate_once(now + tick * 30) == []
    assert writes == [], f"normal 态产生了 {len(writes)} 次写：{writes[:5]}"
    assert _state(rule_id, f"device:{silent_device}") is None, "从没响过就不该有状态行"

    # 另一种 normal：历史上响过、已收尾成 normal 的行
    db.execute(
        "INSERT INTO alert_state (rule_id, target_key, state, resolved_at, updated_at)"
        " VALUES (?,?,'normal',?,?)",
        (rule_id, f"device:{silent_device}", now, now),
    )
    writes.clear()
    for tick in range(10):
        moment: int = now + 600 + tick * 30
        db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (moment, silent_device))
        assert engine.evaluate_once(moment) == []
    assert writes == [], f"已收尾的 normal 行也被重复写：{writes[:5]}"
    after = _state(rule_id, f"device:{silent_device}")
    assert after is not None and after["updated_at"] == now, "updated_at 不得被刷新"


# ---------------------------------------------------------------------------
# B10 · 409/400 文案能区分，且预检失败不能真的删掉
# ---------------------------------------------------------------------------
def test_b10_delete_device_blocked_by_rule_names_the_rule(ready_db):
    """删被规则引用的设备：4xx + 文案里出现**规则名** + 设备还在。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device_id: int = create_device(name="2#网关")
            created = await client.post(
                "/api/alert/rules",
                json={"rule_type": "device_offline", "name": "2#网关离线", "device_id": device_id},
            )
            assert created.status_code == 200, created.text

            response = await client.delete(f"/api/config/device/{device_id}")
            assert 400 <= response.status_code < 500, response.text
            error: str = response.json()["error"]
            assert "2#网关离线" in error, f"文案里必须出现规则名，实际：{error}"
            assert "告警规则" in error
            assert error.strip() != "该记录仍被其它数据引用，请先解除关联"
            # 预检失败不能「删一半」
            assert db.query_one("SELECT id FROM device WHERE id=?", (device_id,)) is not None

    run(scenario())


def test_b10b_delete_device_without_rule_succeeds(ready_db):
    """没有规则引用时删除照常成功（预检不得把正常路径堵死）。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device_id: int = create_device()
            response = await client.delete(f"/api/config/device/{device_id}")
            assert response.status_code == 200, response.text
            assert db.query_one("SELECT id FROM device WHERE id=?", (device_id,)) is None

    run(scenario())


# ---------------------------------------------------------------------------
# B11 · /test 与 /state 不泄漏 webhook / secret
# ---------------------------------------------------------------------------
def test_b11_test_and_state_endpoints_never_leak_credentials(ready_db, monkeypatch):
    """响应体（含 snapshot 掩码）里不得出现 webhook、`key=`、secret 原文。"""
    secret_token: str = "SUPERSECRETKEY1234567890"
    hook: str = f"https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key={secret_token}"
    opener = _Opener()
    fake = Notifier(WecomTemplate(), hook, retry_base_sec=0.0, timeout_sec=1.0, opener=opener)
    monkeypatch.setattr(alert_engine, "notifier", fake)

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            state = await client.get("/api/alert/state")
            assert state.status_code == 200, state.text
            tested = await client.post("/api/alert/test")
            assert tested.status_code == 200, tested.text
            assert tested.json()["data"]["delivered"] is True
            assert opener.calls == 1

            for label, payload in (("state", state.text), ("test", tested.text)):
                assert secret_token not in payload, f"{label} 泄漏了 key"
                assert "key=" not in payload, f"{label} 泄漏了 key= 片段"
                assert "webhook/send" not in payload, f"{label} 泄漏了完整路径"

            prefix = state.json()["data"]["channel"]["url_prefix"]
            assert secret_token not in prefix
            assert "key" not in prefix.lower()
            assert prefix.startswith("https://qyapi.weixin.qq.com")
            assert len(prefix) < len(hook), "掩码必须比原 URL 短"

    run(scenario())


def test_b11b_snapshot_reports_configured_without_url(ready_db):
    """`snapshot()` 是配置页的数据源：只能给「配没配/signed」，不能给 URL。"""
    secret_token = "TOPSECRET998877"
    hook = f"https://oapi.dingtalk.com/robot/send?access_token={secret_token}"
    notifier = Notifier(DingtalkTemplate("SECding"), hook)
    snap = notifier.snapshot()
    dumped = json.dumps(snap, ensure_ascii=False)
    assert snap["configured"] is True
    assert snap["signed"] is True
    assert snap["channel"] == "dingtalk"
    assert secret_token not in dumped
    assert "SECding" not in dumped, "secret 本身绝不能进快照"
    assert "access_token" not in dumped


# ---------------------------------------------------------------------------
# B12 · meter_id 被拒（且说明原因，不是静默忽略）
# ---------------------------------------------------------------------------
def test_b12_meter_scope_is_rejected_with_reason(ready_db):
    """传 `meter_id` 必须 400 并说明「当前没有按表维度」，不能静默丢掉。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            node_id: int = create_node()
            meter_id: int = create_meter(node_id)
            response = await client.post(
                "/api/alert/rules",
                json={
                    "rule_type": "device_offline",
                    "name": "按表断线",
                    "meter_id": meter_id,
                },
            )
            assert response.status_code == 400, response.text
            error: str = response.json()["error"]
            assert "meter" in error or "表" in error, f"文案要说明原因，实际：{error}"
            assert db.query_one("SELECT id FROM alert_rule") is None, "非法规则不得落库"

    run(scenario())


# ---------------------------------------------------------------------------
# B13 · device_offline 不认 never
# ---------------------------------------------------------------------------
def test_b13_device_offline_ignores_never_connected(isolated_db):
    """从未成功过的设备不报断线——那是配置没跑通，报断线只会半夜把人叫起来。

    显式阈值（threshold_sec）也不能把这条口径改掉。
    """
    now: int = 1_767_225_600
    fresh: int = create_device(name="新装表")  # last_ok_at 为 NULL
    assert db.query_one("SELECT last_ok_at FROM device WHERE id=?", (fresh,))["last_ok_at"] is None
    stale: int = create_device(name="老表")
    _silence(stale, now, 7200)
    _rule(name="全厂断线", suppress_sec=1800)  # 全局规则：范围内的设备都要判一遍

    plain = AlertEngine(notifier=_notifier()).evaluate_once(now)
    assert [m.target_key for m in plain] == [f"device:{stale}"], plain

    db.execute("DELETE FROM alert_state")
    db.execute("DELETE FROM alert_rule")
    _rule(name="带阈值的断线", threshold_sec=600)
    with_threshold = AlertEngine(notifier=_notifier()).evaluate_once(now)
    assert [m.target_key for m in with_threshold] == [f"device:{stale}"], (
        f"never 设备不得因阈值覆盖而报断线，实际 {[m.target_key for m in with_threshold]}"
    )


# ---------------------------------------------------------------------------
# B14 · purge 只清已结束状态
# ---------------------------------------------------------------------------
def test_b14_purge_keeps_firing_states(ready_db):
    """40 天前的 normal/resolved 被清，40 天前的 firing 必须留着。"""
    from aggregation import aggregator

    base: int = 1_767_225_600
    old: int = base - 40 * SECONDS_PER_DAY
    device_id: int = create_device()
    rule_id: int = _rule(device_id=device_id)
    for target, state, updated in (
        ("device:1", "normal", old),
        ("device:2", "resolved", old),
        ("device:3", "firing", old),
        ("device:4", "resolved", base),
    ):
        db.execute(
            "INSERT INTO alert_state (rule_id, target_key, state, updated_at) VALUES (?,?,?,?)",
            (rule_id, target, state, updated),
        )

    aggregator.purge_old_readings(base)
    kept = [str(row["target_key"]) for row in db.query("SELECT target_key FROM alert_state ORDER BY id")]
    assert kept == ["device:3", "device:4"], f"正在响的告警被清掉了：{kept}"


# ---------------------------------------------------------------------------
# B15 · 采集侧与告警解耦（AST + 源码双重断言）
# ---------------------------------------------------------------------------
def test_b15_collector_stays_decoupled_from_alert_engine():
    """采集侧只维护一个 int：不 import alert/urllib/http，不出现 Queue/put_nowait。

    跨线程 `put_nowait` 会丢事件循环唤醒（表现为「告警有时延迟」），
    所以这条边界必须用语法树钉住，而不是靠 code review。
    """
    source: str = (ROOT / "collector.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    forbidden = {"alert", "urllib", "http", "httpx", "requests"}
    assert not (imported & forbidden), f"collector.py 不该 import {imported & forbidden}"

    # 只看**代码**，不看注释/文档串：注释里提「put_nowait 会丢唤醒」是正常的
    queue_attrs: list[str] = [
        node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
    ]
    queue_names: list[str] = [
        node.id for node in ast.walk(tree) if isinstance(node, ast.Name)
    ]
    assert "put_nowait" not in queue_attrs, "collector.py 里不该真的调用 put_nowait"
    assert "Queue" not in queue_names, "collector.py 里不该构造 asyncio.Queue"
    assert "Queue" not in {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}

    # 反向确认：failure_streak 确实是纯内存读
    assert "def failure_streak" in source
    assert "_fail_streak" in source


# ---------------------------------------------------------------------------
# 附加发现（不在 lead 的 19 条清单内，但属于「现场会被误报叫醒」一类）
# ---------------------------------------------------------------------------
# 已修复（alert.py::_eval_device_offline 只在 online/offline 上重算阈值）：
# 原来这里是 @pytest.mark.xfail(strict=True)，修复后按 QA 的要求摘掉标记，转为正向守卫。
def test_x1_threshold_override_must_not_alarm_disabled_devices(isolated_db):
    """停用的设备不该因为配了 threshold_sec 就被报断线。"""
    now: int = 1_767_225_600
    disabled: int = create_device(name="已停用设备", is_enabled=0)
    db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now - 7200, disabled))
    _rule(device_id=disabled, threshold_sec=600)
    messages = AlertEngine(notifier=_notifier()).evaluate_once(now)
    assert messages == [], (
        "已停用的设备被报断线：" + ", ".join(m.target_key for m in messages)
    )


# 已修复：同 x1，摘掉 xfail 标记转为正向守卫。
def test_x2_threshold_override_must_not_alarm_manual_devices(isolated_db):
    """人工录入设备没有链路概念，配了阈值也不该报断线。"""
    now: int = 1_767_225_600
    manual_id: int = int(db.execute(
        "INSERT INTO device (name, protocol, host, port, poll_interval, is_enabled, last_ok_at)"
        " VALUES ('人工表','manual','-',502,60,1,?)",
        (now - 7200,),
    ))
    _rule(device_id=manual_id, threshold_sec=600)
    messages = AlertEngine(notifier=_notifier()).evaluate_once(now)
    assert messages == [], (
        "人工录入设备被报断线：" + ", ".join(m.target_key for m in messages)
    )


# `threshold_sec` 比内建窗口**小**时，`online` 设备也要报——这条正向要求必须先钉住，
# 否则当前**没有任何用例**保护它：见下面「为什么这条不能省」。
def test_x3_threshold_can_tighten_below_builtin_window_on_online_device(isolated_db):
    """阈值小于内建 ×3 窗口时，`online` 设备提前报警是**设计如此**，不是 bug。

    现象：`poll_interval=60` → 内建窗口 `stale_after_sec(60)=180s`。一台 `stale=100s`
    的设备 `link.classify` 判 **online**（100 < 180，不会报）；但规则配
    `threshold_sec=60` 时，`100 > 60` → 命中。等于**关掉了内建的 ×3 去抖**，
    换来「想更早报」这个合法用法。

    为什么这条不能省 —— 修缺陷① 时把条件写成
    `state in (STATE_ONLINE, STATE_OFFLINE)`，其中 `ONLINE` 是**唯一**让这条成立的项。
    但现有 4 条守卫（Engine 的 `..._narrows_window_for_linkable_devices`、
    `..._never_alarms_devices_without_a_link`，本文件的 `test_x1`/`test_x2`）
    **全部**用 `stale=400s`，而内建窗口是 180s —— 400 > 180 时 classify 已经判
    `offline`，所以它们只压到 `OFFLINE` 分支，`ONLINE` 分支一次都没被走到。
    也就是说：谁把条件收窄成 `state == STATE_OFFLINE`，**这 4 条会全绿**，
    而「想更早报」这个用法被静默禁掉。这条就是补这个洞。
    """
    now: int = 1_767_225_600
    # 同一台设备状态：stale=100s，poll_interval=60 → 内建窗口 180s → classify 判 online
    tight: int = create_device(name="阈值 60", poll_interval=60)
    control: int = create_device(name="同状态但不配阈值", poll_interval=60)
    _silence(tight, now, 100)
    _silence(control, now, 100)

    _rule(device_id=tight, name="阈值 60", threshold_sec=60, suppress_sec=1800)
    _rule(device_id=control, name="不配阈值", suppress_sec=1800)

    hit = {message.target_key for message in AlertEngine(notifier=_notifier()).evaluate_once(now)}
    # 对照设备证明「命中只能来自阈值」：同样 stale=100s，不配阈值就不报。
    assert f"device:{control}" not in hit, (
        f"未配阈值的 online 设备不该命中（内建窗口 180s > 100s）：{hit}"
    )
    assert f"device:{tight}" in hit, (
        "阈值 60s 应让 online 设备（stale=100s）提前命中；若这里变红，"
        f"说明 ONLINE 分支被从 alert.py:_eval_device_offline 的条件里摘掉了。实际命中：{hit}"
    )


# ---------------------------------------------------------------------------
# notify_fail_count：必须由**真实 `_send_loop`** 写出（不能只算 `_record_notify_result`）
# ---------------------------------------------------------------------------
class _StubNotifier:
    """只回答 `deliver()` 的桩：由用例逐次指定这一条消息的结局。

    为什么不用真 `Notifier` + 假 opener：那要把「可重试/不可重试/熔断」全摆对才能
    造出指定结局，而这里要验的是**发送循环有没有把结局写回库**，结局本身由
    `last_result` 表达，直接给最省事、也最不容易误判。
    """

    def __init__(self) -> None:
        self.last_result: str = RESULT_SKIPPED
        self.last_error: str = ""
        self.calls: int = 0
        self.next_result: str = RESULT_FAILED
        self.next_ok: bool = False

    async def deliver(self, message: Any) -> bool:
        self.calls += 1
        self.last_result = self.next_result
        return self.next_ok


def test_b2b_notify_fail_count_is_written_by_the_real_send_loop(isolated_db):
    """`alert_state.notify_fail_count` 三态：failed +1 / skipped 不动 / sent 归零。

    这一列曾经是**死列**（只 INSERT 写 0、此后无人更新），恒 0 等于一个假绿灯。
    所以必须真跑 `_send_loop`：直接把 `_record_notify_result` 调一遍只能证明
    「这个函数能写」，证明不了「循环里到底有没有调它」——而那正是当初漏掉的地方。
    """
    now: int = 1_767_225_600
    device_id: int = create_device(name="网关")
    _silence(device_id, now, 7200)
    rule_id = _rule(device_id=device_id, suppress_sec=1800)
    target: str = f"device:{device_id}"
    stub = _StubNotifier()

    async def scenario() -> tuple[int, int, int, int]:
        engine = AlertEngine(notifier=stub)
        messages = engine.evaluate_once(now)
        assert len(messages) == 1, messages
        message = messages[0]
        assert _state(rule_id, target)["notify_fail_count"] == 0, "新建状态行应为 0"

        async def push(result: str, ok: bool) -> int:
            """把消息塞进队列，让**真的 `_send_loop`** 跑完一遍再读库。"""
            stub.next_result, stub.next_ok = result, ok
            task = asyncio.create_task(engine._send_loop())
            engine._enqueue(message)
            await asyncio.wait_for(engine.queue.join(), timeout=5)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            return int(_state(rule_id, target)["notify_fail_count"])

        failed1 = await push(RESULT_FAILED, False)
        failed2 = await push(RESULT_FAILED, False)
        skipped = await push(RESULT_SKIPPED, False)
        sent = await push(RESULT_SENT, True)
        return failed1, failed2, skipped, sent

    assert run(scenario()) == (1, 2, 2, 0), (
        "期望 (失败+1, 失败再+1, 跳过不动, 成功归零)；"
        "若全是 0，说明 `_send_loop` 没有调 `_record_notify_result`"
    )
    assert stub.calls == 4


def test_b2c_power_anomaly_warning_agrees_with_the_evaluator(ready_db):
    """提示与实际判定必须同口径：**说不会命中就必须真的不命中**，反之亦然。

    三向 + 一致性：
      ① 无 `role=power` 点位 → 保存返回 `warning`，且评估器确实一条都不出；
      ② 此时建 `settle_missing` → **不带** warning（防「所有类型都贴警告」）；
      ③ 补上 power 点位与越界读数 → PUT 后 warning 消失，且评估器真的命中。

    第 ③ 步是关键：只验「warning 消失」不够——若提示的 SQL 与评估器的 SQL 口径
    不一致（例如一边带 `p.is_enabled=1` 另一边不带），就会出现「不提示了但仍然
    永远不命中」，现场下次就不信这个提示了。
    """
    now: int = int(time.time())

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)

            created = await client.post(
                "/api/alert/rules", json={"rule_type": "power_anomaly", "name": "功率越界"}
            )
            assert created.status_code == 200, created.text
            rule = created.json()["data"]
            assert "warning" in rule, "库里没有 role=power 点位时必须给出提示"
            assert "role=power" in rule["warning"]
            # ① 一致性正向：提示说「不会命中」→ 评估器确实不出消息
            assert not [m for m in AlertEngine(notifier=_notifier()).evaluate_once(now)
                        if m.target_key.startswith("point:")], "提示说不会命中，但评估器命中了"

            # ② 别的规则类型不得被贴警告（此时仍无 power 点位，条件对口径敏感）
            other = await client.post(
                "/api/alert/rules", json={"rule_type": "settle_missing", "name": "日结缺失"}
            )
            assert other.status_code == 200, other.text
            assert "warning" not in other.json()["data"], "非 power_anomaly 规则不该带功率提示"

            # ③ 补 power 点位 + 越界读数 → warning 消失且真的命中
            device_id: int = create_device()
            point_id: int = create_point(device_id)
            meter_id: int = create_meter(create_node())
            link_point(meter_id, point_id, role="power")
            add_reading(point_id, now - 60, 123.0, quality=2)

            # PUT 是「整体覆盖 + 必填校验」，不是 PATCH：`rule_type` / `name` 必须带上，
            # 只发 `{}` 会 422（Field required），跟 warning 无关。
            updated = await client.put(
                f"/api/alert/rules/{rule['id']}",
                json={"rule_type": "power_anomaly", "name": "功率越界"},
            )
            assert updated.status_code == 200, updated.text
            assert "warning" not in updated.json()["data"], "有点位之后提示必须消失"
            hit = {m.target_key for m in AlertEngine(notifier=_notifier()).evaluate_once(now)}
            assert f"point:{point_id}" in hit, f"提示已消失但评估器不命中，口径不一致：{hit}"

    run(scenario())
