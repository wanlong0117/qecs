"""v0.2.0 批次 2 · 告警引擎（判定 / 状态机 / 队列 / 通道）。

这里钉住的是「现场会不会被漏报或轰炸」，而不是「函数存在」：

  1. **抑制窗口**：同一 (规则,目标) 在窗口内只发一条，其余折叠计数；窗口过了再发一条，
     正文里明说「此前 N 次已折叠」——否则一次持续 8 小时的断线会发 960 条消息。
  2. **恢复只发一次**，且带「已持续多久」；`notify_recovery=0` 时状态照常推进但不发。
  3. **不写放大**：`normal` 态每 tick 不写库（200 条规则 × UPDATE = 200 次/30s）。
  4. **队列有界丢最旧**、**重试有上限**、**熔断后不再发请求**：这三条共同保证
     「一个坏掉/断网的通道不会把队列堵死、把真实告警挤掉」。
  5. **采集侧零接触通知**：`collector.py` 不 import alert、不碰队列（AST 断言），
     只维护一个 int 计数器——跨线程 put_nowait 会丢事件循环唤醒，表现为「有时延迟」。
"""
from __future__ import annotations

import ast
import asyncio
import pathlib
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

import db
from alert import (
    RESULT_SENT,
    RESULT_SKIPPED,
    AlertEngine,
    AlertMessage,
    DingtalkTemplate,
    Notifier,
    WecomTemplate,
    _check_errcode,
    alert_engine,
)
from collector import collector
from helpers import add_reading, create_device, create_meter, create_node, create_point, link_point, run
from settings import SECONDS_PER_DAY, day_floor

ROOT: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------
class _FakeResponse:
    """最小可用的 urlopen 返回值（`with ... as response: response.read()`）。"""

    def __init__(self, body: str) -> None:
        self._body: bytes = body.encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc_info: Any) -> bool:
        return False


def _opener(
    calls: list[dict[str, Any]],
    *,
    body: str = '{"errcode":0,"errmsg":"ok"}',
    error: Exception | None = None,
) -> Any:
    """假 opener：记录每次请求（含 URL 与 payload），按需抛错。"""

    def opener(request: Any, timeout: float | None = None) -> _FakeResponse:
        calls.append({"url": request.full_url, "data": request.data, "timeout": timeout})
        if error is not None:
            raise error
        return _FakeResponse(body)

    return opener


def _notifier(url: str = "http://127.0.0.1:1/hook", **kwargs: Any) -> Notifier:
    """构造一个不等退避的 Notifier（retry_base_sec=0，避免用例真的等 7 秒）。"""
    options: dict[str, Any] = {
        "retry_base_sec": 0.0,
        "timeout_sec": 1.0,
    }
    options.update(kwargs)
    return Notifier(WecomTemplate(), url, **options)


def _engine(notifier: Notifier | None = None, queue_max: int | None = None) -> AlertEngine:
    return AlertEngine(notifier=notifier if notifier is not None else _notifier(), queue_max=queue_max)


def _create_rule(**fields: Any) -> int:
    """直接写库建规则（走 API 的路径由 test_v020_alert_api.py 覆盖）。"""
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
    placeholders: str = ", ".join("?" for _ in values)
    return int(db.execute(
        f"INSERT INTO alert_rule ({columns}) VALUES ({placeholders})", tuple(values.values())
    ))


def _silence_device(device_id: int, now: int, *, offline_sec: int = 7200) -> None:
    """把设备改成「已经 offline_sec 秒没有成功采集」。"""
    db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now - offline_sec, device_id))


def _state(rule_id: int, target_key: str) -> dict[str, Any] | None:
    row = db.query_one(
        "SELECT * FROM alert_state WHERE rule_id=? AND target_key=?", (rule_id, target_key)
    )
    return dict(row) if row is not None else None


class _Collector:
    """本地 webhook 桩：起一个真 HTTP 服务收 POST，验证端到端报文。"""

    def __init__(self) -> None:
        self.bodies: list[str] = []
        self.paths: list[str] = []
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - http.server 的接口名
                length: int = int(self.headers.get("Content-Length") or 0)
                outer.bodies.append(self.rfile.read(length).decode("utf-8"))
                outer.paths.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"errcode":0,"errmsg":"ok"}')

            def log_message(self, *args: Any) -> None:
                """吞掉 http.server 的访问日志（否则 stdout 全是 200 行）。"""

        self._server = HTTPServer(("127.0.0.1", 0), _Handler)
        self.port: int = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "_Collector":
        self._thread.start()
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/hook"


async def _drain(engine: AlertEngine) -> list[tuple[AlertMessage, bool]]:
    """把队列里的消息按发送循环的方式逐条投递（不启后台任务，便于断言）。"""
    results: list[tuple[AlertMessage, bool]] = []
    while not engine.queue.empty():
        message: AlertMessage = engine.queue.get_nowait()
        engine.queue.task_done()
        results.append((message, await engine.notifier.deliver(message)))
    return results


# ---------------------------------------------------------------------------
# 端到端：断线 → 通知 → 抑制 → 恢复
# ---------------------------------------------------------------------------
def test_device_offline_end_to_end_notification_suppression_and_recovery(isolated_db):
    """真起一个 webhook 桩：断线发一条 → 窗口内不发 → 恢复发一条（含持续时长）。"""
    now: int = int(time.time())
    device_id: int = create_device(name="1#车间网关")
    _silence_device(device_id, now)
    rule_id: int = _create_rule(device_id=device_id)

    with _Collector() as server:
        engine = _engine(_notifier(server.url))

        # 第 1 次评估：命中 → 入队 1 条
        first = engine.evaluate_once(now)
        assert len(first) == 1, first
        for message in first:
            engine._enqueue(message)
        sent = run(_drain(engine))
        assert [ok for _message, ok in sent] == [True]
        assert "1#车间网关" in server.bodies[0], "通知正文必须含设备名（现场靠它定位）"
        assert "告警" in server.bodies[0] and "设备断线" in server.bodies[0]
        state = _state(rule_id, f"device:{device_id}")
        assert state is not None and state["state"] == "firing"
        assert state["fire_count"] == 1

        # 第 2 次评估（窗口内）：不发通知，只把折叠计数加一
        second = engine.evaluate_once(now + 30)
        assert second == [], "抑制窗口内不该产生通知"
        state = _state(rule_id, f"device:{device_id}")
        assert state["suppressed_count"] == 1 and state["fire_count"] == 2
        assert len(server.bodies) == 1, "窗口内不能再发一条"

        # 恢复：发恢复通知，带持续时长
        db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now + 60, device_id))
        third = engine.evaluate_once(now + 60)
        assert len(third) == 1 and third[0].is_recovery is True
        for message in third:
            engine._enqueue(message)
        run(_drain(engine))
        assert "已恢复" in server.bodies[-1]
        assert "已持续" in server.bodies[-1]
        state = _state(rule_id, f"device:{device_id}")
        assert state["state"] == "resolved" and state["resolved_at"] == now + 60

        # 再下一 tick：resolved → normal，写一次库（保留 resolved_at 供查询）
        assert engine.evaluate_once(now + 90) == []
        state = _state(rule_id, f"device:{device_id}")
        assert state["state"] == "normal"
        assert state["resolved_at"] == now + 60, "恢复时间要留着，看板要显示「上次恢复」"


def test_repeats_inside_window_are_folded_into_one_message(isolated_db):
    """窗口内连触发 5 次 → suppressed_count == 4；过窗口后那条正文写「此前 4 次」。"""
    now: int = int(time.time())
    device_id: int = create_device()
    _silence_device(device_id, now)
    rule_id: int = _create_rule(device_id=device_id, suppress_sec=1800)
    engine = _engine(_notifier())

    assert len(engine.evaluate_once(now)) == 1  # 第 1 次：发
    for offset in (30, 60, 90, 120):
        assert engine.evaluate_once(now + offset) == [], "窗口内不该发"
    state = _state(rule_id, f"device:{device_id}")
    assert state["suppressed_count"] == 4
    assert state["fire_count"] == 5

    over: int = now + 1800
    messages = engine.evaluate_once(over)
    assert len(messages) == 1, "过了抑制窗口要再提醒一次（故障还在）"
    assert messages[0].suppressed == 4
    markdown: str = WecomTemplate().build_payload(messages[0])["markdown"]["content"]
    assert "此前 4 次触发已折叠" in markdown
    assert _state(rule_id, f"device:{device_id}")["suppressed_count"] == 0


def test_recovery_is_silent_when_notify_recovery_disabled(isolated_db):
    """`notify_recovery=0`：状态照样到 resolved，但不发通知（配置成静默就真的静默）。"""
    now: int = int(time.time())
    device_id: int = create_device()
    _silence_device(device_id, now)
    rule_id: int = _create_rule(device_id=device_id, notify_recovery=0)
    engine = _engine(_notifier())

    assert len(engine.evaluate_once(now)) == 1
    db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now + 60, device_id))
    assert engine.evaluate_once(now + 60) == []
    assert _state(rule_id, f"device:{device_id}")["state"] == "resolved"


def test_normal_state_never_writes_state_rows(isolated_db):
    """连跑 10 次评估在 normal 态：alert_state 的 UPDATE/INSERT 必须是 0 次。

    这是写放大的量化门槛：200 条规则 × 每 30 秒一次 UPDATE = 每天 57.6 万次写，
    会把 SQLite 的写锁一直占着，采集批量写开始出现 database is locked。
    """
    device_id: int = create_device()  # last_ok_at 为 NULL -> never，不命中 offline
    _create_rule(device_id=device_id)
    engine = _engine(_notifier())

    writes: list[str] = []
    original = db.execute

    def counting(sql: str, params: tuple | list = ()) -> int:
        if "alert_state" in sql and sql.lstrip().upper().startswith(("UPDATE", "INSERT")):
            writes.append(sql)
        return original(sql, params)

    db.execute = counting  # type: ignore[assignment]
    try:
        for tick in range(10):
            assert engine.evaluate_once(16_000 + tick * 30) == []
    finally:
        db.execute = original  # type: ignore[assignment]
    assert writes == [], f"normal 态不该写 alert_state，实际写了 {len(writes)} 次"
    assert int(db.query_one("SELECT COUNT(*) AS c FROM alert_state")["c"]) == 0


# ---------------------------------------------------------------------------
# 队列 / 重试 / 熔断
# ---------------------------------------------------------------------------
def test_queue_full_drops_oldest_and_counts(isolated_db):
    """塞满 +1 条：丢最旧、`dropped` 计数、event_log 里有一条折叠记录。"""
    engine = _engine(_notifier(), queue_max=3)
    for index in range(4):
        engine._enqueue(AlertMessage(rule_id=1, rule_type="device_offline", target_key=f"device:{index}"))

    assert engine.dropped == 1
    assert engine.queue.qsize() == 3
    remaining: list[str] = []
    while not engine.queue.empty():
        remaining.append(engine.queue.get_nowait().target_key)
    assert "device:0" not in remaining, "丢的必须是最旧的那条"
    assert remaining == ["device:1", "device:2", "device:3"]

    row = db.query_one("SELECT * FROM event_log WHERE code='ALERT_QUEUE_DROP'")
    assert row is not None and row["level"] == "warn"
    assert "丢弃" in row["message"]


def test_retry_stops_at_max_attempts(isolated_db):
    """通道一直失败：每条消息最多试 3 次就放弃（不无限重试堵死队列）。"""
    calls: list[dict[str, Any]] = []
    notifier = _notifier(opener=_opener(calls, error=urllib.error.URLError("拒绝连接")))
    message = AlertMessage(rule_id=1, rule_type="device_offline", target_key="device:1", title="t")

    assert run(notifier.deliver(message)) is False
    assert len(calls) == 3, f"应当正好试 3 次，实际 {len(calls)} 次"
    assert notifier.fail_streak == 1
    row = db.query_one("SELECT * FROM event_log WHERE code='ALERT_SEND_FAIL'")
    assert row is not None and "拒绝连接" in row["message"]


def test_circuit_opens_after_consecutive_failures_and_stops_sending(isolated_db):
    """连续 5 次失败 → 熔断；第 6 条**不再发起请求**，并写 ALERT_CIRCUIT_OPEN。"""
    calls: list[dict[str, Any]] = []
    notifier = _notifier(
        opener=_opener(calls, error=urllib.error.URLError("断网")),
        retry_max=1,
        circuit_fails=5,
        circuit_sec=300,
    )
    message = AlertMessage(rule_id=1, rule_type="device_offline", target_key="device:1", title="t")
    for _ in range(5):
        assert run(notifier.deliver(message)) is False
    assert len(calls) == 5
    assert notifier._circuit_open() is True

    assert run(notifier.deliver(message)) is False
    assert len(calls) == 5, "熔断期间不该再发请求（否则重试本身就是拒绝服务）"
    assert notifier.skipped_count == 1
    row = db.query_one("SELECT * FROM event_log WHERE code='ALERT_CIRCUIT_OPEN'")
    assert row is not None and "暂停推送" in row["message"]


def test_success_resets_fail_streak(isolated_db):
    """成功一次就把连续失败清零：偶发抖动不该攒到熔断。"""
    calls: list[dict[str, Any]] = []
    notifier = _notifier(opener=_opener(calls), retry_max=1, circuit_fails=2)
    notifier.fail_streak = 1
    message = AlertMessage(rule_id=1, rule_type="device_offline", target_key="device:1", title="t")
    assert run(notifier.deliver(message)) is True
    assert notifier.fail_streak == 0 and notifier.sent_count == 1


def test_unconfigured_channel_makes_zero_network_calls(isolated_db, monkeypatch):
    """没配 webhook：不重试、不熔断、一行网络请求都不发，只写一条折叠提示。"""
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("未配置通道时绝不允许发起网络请求")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    notifier = _notifier(url="")
    message = AlertMessage(rule_id=1, rule_type="device_offline", target_key="device:1", title="t")

    assert notifier.configured is False
    assert run(notifier.deliver(message)) is False
    assert notifier.skipped_count == 1 and notifier.fail_streak == 0
    row = db.query_one("SELECT * FROM event_log WHERE code='ALERT_CHANNEL_UNCONFIGURED'")
    assert row is not None and "EMS_ALERT_WEBHOOK" in row["message"]


def test_timeout_is_swallowed_and_retried(isolated_db):
    """超时（socket.timeout 家族）走失败路径，不向调用方冒泡。"""
    calls: list[dict[str, Any]] = []
    notifier = _notifier(opener=_opener(calls, error=TimeoutError("timed out")), retry_max=2)
    message = AlertMessage(rule_id=1, rule_type="device_offline", target_key="device:1", title="t")
    assert run(notifier.deliver(message)) is False
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# notify_fail_count（看板批次 4 要显示的那一列）
# ---------------------------------------------------------------------------
class _SwitchableOpener:
    """可切换成功/失败的 opener（同一个 Notifier 上验证「失败累加 → 成功归零」）。"""

    def __init__(self) -> None:
        self.fail: bool = True
        self.calls: int = 0

    def __call__(self, request: Any, timeout: float | None = None) -> _FakeResponse:
        self.calls += 1
        if self.fail:
            raise urllib.error.URLError("断网")
        return _FakeResponse('{"errcode":0,"errmsg":"ok"}')


def _drain_via_send_loop(engine: AlertEngine) -> None:
    """同步包装：单独一轮就新开一个事件循环（本文件只在需要时用它）。"""
    run(_flush(engine))


async def _flush(engine: AlertEngine) -> None:
    """真的跑一次 `_send_loop` 把队列清空。

    为什么不直接调 `_record_notify_result`：那样测的是「函数本身对不对」，测不到
    「发送循环里到底有没有调它」——而这一列此前的毛病恰恰是「定义了但没人写」。

    必须与 `evaluate_once` 在**同一个**事件循环里：`queue` 内部的 `_finished` 事件
    绑定首个 await 它的 loop，跨 `asyncio.run` 复用就报
    「bound to a different event loop」（这个坑在引擎本体上也踩过一次）。
    """
    task = asyncio.create_task(engine._send_loop())
    try:
        await asyncio.wait_for(engine.queue.join(), timeout=10)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_notify_fail_count_increments_on_failure_and_resets_on_success(isolated_db):
    """通知失败 +1、成功归 0——这一列原来只在 INSERT 时写 0，永远显示 0（假绿灯）。"""
    now: int = int(time.time())
    device_id: int = create_device()
    _silence_device(device_id, now)
    rule_id: int = _create_rule(device_id=device_id, suppress_sec=60)

    opener = _SwitchableOpener()
    notifier = _notifier(opener=opener, retry_max=1)
    engine = _engine(notifier)

    async def scenario() -> None:
        # 第 1 轮：通道断网 → 这条通知最终失败 → +1
        for message in engine.evaluate_once(now):
            engine._enqueue(message)
        await _flush(engine)
        assert _state(rule_id, f"device:{device_id}")["notify_fail_count"] == 1

        # 第 2 轮（过了抑制窗口，故障还在）：还是失败 → 2
        for message in engine.evaluate_once(now + 120):
            engine._enqueue(message)
        await _flush(engine)
        assert _state(rule_id, f"device:{device_id}")["notify_fail_count"] == 2

        # 第 3 轮：通道恢复，这条发出去了 → 归 0（历史失败数不该永远挂着）
        opener.fail = False
        for message in engine.evaluate_once(now + 240):
            engine._enqueue(message)
        await _flush(engine)
        assert _state(rule_id, f"device:{device_id}")["notify_fail_count"] == 0
        assert notifier.last_result == RESULT_SENT

    run(scenario())


def test_notify_fail_count_ignores_skips(isolated_db):
    """没配通道 / 熔断期间的「没发出去」不是这条通知的失败，不能累加。"""
    now: int = int(time.time())
    device_id: int = create_device()
    _silence_device(device_id, now)
    rule_id: int = _create_rule(device_id=device_id)

    engine = _engine(_notifier(url=""))  # 未配置 webhook

    async def scenario() -> None:
        for message in engine.evaluate_once(now):
            engine._enqueue(message)
        await _flush(engine)

    run(scenario())

    state = _state(rule_id, f"device:{device_id}")
    assert state["state"] == "firing", "状态照写（设计承诺：只评估不推送）"
    assert state["notify_fail_count"] == 0, "未配置通道不是「这条通知失败」"
    assert engine.notifier.last_result == RESULT_SKIPPED
    assert engine.notifier.fail_count == 0


# ---------------------------------------------------------------------------
# 报文与成功判定
# ---------------------------------------------------------------------------
def _sample_message() -> AlertMessage:
    return AlertMessage(
        rule_id=7,
        rule_type="device_offline",
        target_key="device:3",
        severity="error",
        title="网关断线｜1#车间网关",
        detail="设备断线规则「网关断线」触发。",
        value="已 2 小时 0 分钟 无数据（阈值 3 分钟）",
        fired_at=1_767_225_600,
    )


def test_wecom_payload_structure():
    """企微：`msgtype=markdown` + `markdown.content`，正文含对象与现场值。"""
    payload = WecomTemplate().build_payload(_sample_message())
    assert payload["msgtype"] == "markdown"
    assert set(payload["markdown"]) == {"content"}
    content: str = payload["markdown"]["content"]
    assert "1#车间网关" in content and "设备断线" in content and "阈值" in content


def test_dingtalk_payload_has_title_and_signature():
    """钉钉：`markdown.title` 必须有；加签的 sign 与手工 HMAC 完全一致。"""
    import base64
    import hashlib
    import hmac
    import urllib.parse

    template = DingtalkTemplate(secret="SECdeadbeef")
    payload = template.build_payload(_sample_message())
    assert payload["markdown"]["title"].startswith("【严重】")
    assert "text" in payload["markdown"]

    timestamp = 1_767_225_600_000
    signed: str = template.sign_url("https://oapi.dingtalk.com/robot/send?access_token=t", timestamp)
    expected: str = urllib.parse.quote_plus(base64.b64encode(hmac.new(
        b"SECdeadbeef", f"{timestamp}\nSECdeadbeef".encode(), hashlib.sha256
    ).digest()).decode())
    assert f"timestamp={timestamp}" in signed
    assert f"sign={expected}" in signed


def test_dingtalk_without_secret_leaves_url_untouched():
    """没配 secret 时原样返回（现场有些机器人没开加签）。"""
    url = "https://oapi.dingtalk.com/robot/send?access_token=t"
    assert DingtalkTemplate().sign_url(url, 1) == url


def test_errcode_non_zero_is_failure_and_rate_limit_is_retryable():
    """errcode≠0 判失败；限流可重试，关键词不匹配（310000）不该重试。

    三元的含义是 `(成功, 可重试, 错误描述)`——把「可重试」与「失败」分开，
    是因为关键词不匹配重试 3 次也是白等 7 秒，而限流应该退避后再试。
    """
    assert _check_errcode('{"errcode":0,"errmsg":"ok"}') == (True, False, "")
    success, retryable, error = _check_errcode('{"errcode":93000,"errmsg":"invalid webhook"}')
    assert success is False and retryable is True and "93000" in error
    success, retryable, _error = _check_errcode('{"errcode":45009}', rate_limit_codes=("45009",))
    assert success is False and retryable is True
    success, retryable, error = _check_errcode(
        '{"errcode":310000,"errmsg":"keywords not in content"}',
        fatal_codes={"310000": "钉钉拒绝：关键词不匹配"},
    )
    assert success is False and retryable is False and "关键词" in error


def test_non_json_response_is_retryable():
    """反代返回 HTML 错误页：按可重试处理，不当成「配置错」。"""
    success, retryable, error = _check_errcode("<html>502 Bad Gateway</html>")
    assert success is False and retryable is True and "不是 JSON" in error


# ---------------------------------------------------------------------------
# 其余三类评估器
# ---------------------------------------------------------------------------
def test_collect_fail_reads_collector_memory_counter(isolated_db):
    """`collect_fail` 读内存计数器，不查库（event_log 的 60s 折叠会让计数失真）。"""
    device_id: int = create_device(name="2#网关")
    rule_id: int = _create_rule(rule_type="collect_fail", fail_count=2, device_id=device_id)
    engine = _engine(_notifier())
    now: int = int(time.time())

    collector._fail_streak[device_id] = 1
    assert engine.evaluate_once(now) == [], "1 轮失败不该触发阈值 2 的规则"
    collector._fail_streak[device_id] = 2
    messages = engine.evaluate_once(now)
    assert len(messages) == 1 and "连续失败 2 轮" in messages[0].value
    assert _state(rule_id, f"device:{device_id}")["state"] == "firing"


def test_power_anomaly_counts_out_of_range_within_window(isolated_db):
    """窗口内 quality=2 条数达阈值即命中；窗口外的不算。"""
    node_id: int = create_node()
    meter_id: int = create_meter(node_id)
    device_id: int = create_device()
    point_id: int = create_point(device_id, name="总有功功率")
    link_point(meter_id, point_id, role="power")
    rule_id: int = _create_rule(
        rule_type="power_anomaly", point_id=point_id, window_sec=600, min_occurrences=2
    )
    engine = _engine(_notifier())
    now: int = int(time.time())

    add_reading(point_id, now - 60, -3.2, quality=2)
    assert engine.evaluate_once(now) == [], "只有 1 条异常，未达阈值 2"
    add_reading(point_id, now - 30, -1.0, quality=2)
    add_reading(point_id, now - 1200, -9.9, quality=2)  # 窗口外，不该计入
    messages = engine.evaluate_once(now)
    assert len(messages) == 1 and "异常 2 次" in messages[0].value
    assert _state(rule_id, f"point:{point_id}")["state"] == "firing"


def test_settle_missing_reports_missing_and_unfinalized_meters(isolated_db):
    """昨日缺行或未定稿的表 → 一条 `day:<ts>` 状态，正文列出表名。"""
    node_id: int = create_node()
    ready: int = create_meter(node_id, name="1号表")
    missing: int = create_meter(node_id, name="2号表")
    pending: int = create_meter(node_id, name="3号表")
    now: int = int(time.time())
    yesterday: int = day_floor(now) - SECONDS_PER_DAY
    db.execute(
        "INSERT INTO daily (meter_id, day_start, energy_wh, is_final) VALUES (?,?,?,1)",
        (ready, yesterday, 100),
    )
    db.execute(
        "INSERT INTO daily (meter_id, day_start, energy_wh, is_final) VALUES (?,?,?,0)",
        (pending, yesterday, 100),
    )
    rule_id: int = _create_rule(
        rule_type="settle_missing", name="日结缺失", severity="warn", threshold_sec=0
    )
    messages = _engine(_notifier()).evaluate_once(now)
    assert len(messages) == 1, messages
    value: str = messages[0].value
    assert "2号表" in value and "3号表" in value and "1号表" not in value
    assert messages[0].target_key == f"day:{yesterday}"

    # 都不缺失时不命中（把缺口补齐）
    db.execute(
        "INSERT INTO daily (meter_id, day_start, energy_wh, is_final) VALUES (?,?,?,1)",
        (missing, yesterday, 100),
    )
    db.execute("UPDATE daily SET is_final=1 WHERE meter_id=? AND day_start=?", (pending, yesterday))
    assert _engine(_notifier()).evaluate_once(now) == []
    assert rule_id > 0


def test_settle_missing_stays_quiet_inside_grace_window(isolated_db):
    """宽限期内不判缺失（结算本身在日切 +10 分钟跑，抢在它前面报警就是每天误报一次）。"""
    node_id: int = create_node()
    create_meter(node_id, name="1号表")
    _create_rule(rule_type="settle_missing", name="日结缺失", threshold_sec=3600)
    now: int = day_floor(int(time.time())) + 60  # 刚过日切点 1 分钟，宽限 1 小时
    assert _engine(_notifier()).evaluate_once(now) == []


# ---------------------------------------------------------------------------
# 规则被禁用 / 删除
# ---------------------------------------------------------------------------
def test_disabled_rule_closes_firing_states_without_recovery_notice(isolated_db):
    """规则禁用：firing 状态一次性置 resolved，且**不发**恢复通知。"""
    now: int = int(time.time())
    device_id: int = create_device()
    _silence_device(device_id, now)
    rule_id: int = _create_rule(device_id=device_id)
    engine = _engine(_notifier())
    assert len(engine.evaluate_once(now)) == 1

    closed: int = engine.resolve_rule(rule_id)
    assert closed == 1
    row = _state(rule_id, f"device:{device_id}")
    assert row["state"] == "resolved"
    # 禁用之后再评估也不会重新命中（引擎只查 is_enabled=1）
    db.execute("UPDATE alert_rule SET is_enabled=0 WHERE id=?", (rule_id,))
    assert engine.evaluate_once(now + 30) == []


def test_deleting_rule_cascades_states(isolated_db):
    """删除规则：`alert_state` 由 FK CASCADE 一起清掉，不留孤儿行。"""
    now: int = int(time.time())
    device_id: int = create_device()
    _silence_device(device_id, now)
    rule_id: int = _create_rule(device_id=device_id)
    assert len(_engine(_notifier()).evaluate_once(now)) == 1
    assert int(db.query_one("SELECT COUNT(*) AS c FROM alert_state")["c"]) == 1

    db.execute("DELETE FROM alert_rule WHERE id=?", (rule_id,))
    assert int(db.query_one("SELECT COUNT(*) AS c FROM alert_state")["c"]) == 0


def test_reset_rule_zeroes_state(isolated_db):
    """手动归零：状态回 normal 且计数清零（现场修完故障不想等下一 tick 的抑制窗口）。"""
    now: int = int(time.time())
    device_id: int = create_device()
    _silence_device(device_id, now)
    rule_id: int = _create_rule(device_id=device_id)
    engine = _engine(_notifier())
    assert len(engine.evaluate_once(now)) == 1

    assert engine.reset_rule(rule_id) == 1
    row = _state(rule_id, f"device:{device_id}")
    assert row["state"] == "normal" and row["fire_count"] == 0
    assert row["last_notified_at"] is None


# ---------------------------------------------------------------------------
# 采集侧解耦（AST 守卫）
# ---------------------------------------------------------------------------
def test_collector_does_not_import_alert_or_touch_queue():
    """`collector.py` 不许 import alert / asyncio.Queue / urllib.

    跨线程 `put_nowait` 会丢事件循环唤醒，表现为「告警有时延迟有时不延迟」——
    不可复现、日志里也看不出来。这条用 AST 钉死，比注释可靠。
    """
    source: str = (ROOT / "collector.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    forbidden_modules = ("alert", "urllib", "http")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] not in forbidden_modules, alias.name
        elif isinstance(node, ast.ImportFrom):
            module: str = node.module or ""
            assert module.split(".")[0] not in forbidden_modules, module
        elif isinstance(node, ast.Attribute):
            # 不用字符串搜 "Queue"：注释里正好提到了它（解释为什么不能用），
            # 断言会变成「解释得越清楚越失败」。改成看真实的属性访问。
            assert node.attr not in ("Queue", "put_nowait", "urlopen"), node.attr


def test_failure_streak_is_cleared_when_device_disappears(isolated_db):
    """删设备/改配置重建时必须清掉失败计数，否则同 ID 重建会继承旧计数。"""
    import asyncio

    async def scenario() -> None:
        device_id: int = create_device()
        collector.tasks[device_id] = asyncio.create_task(asyncio.sleep(30))
        collector._sigs[device_id] = "stale"
        collector._fail_streak[device_id] = 5
        db.execute("DELETE FROM device WHERE id=?", (device_id,))
        collector._sync_tasks()
        assert collector.failure_streak(device_id) == 0
        assert device_id not in collector._fail_streak

    run(scenario())


def test_failure_streak_counts_rounds(isolated_db):
    """`_mark_round` 的语义：成功清零、失败累加（引擎读的就是这个值）。"""
    assert collector.failure_streak(999) == 0
    collector._mark_round(999, False)
    collector._mark_round(999, False)
    assert collector.failure_streak(999) == 2
    collector._mark_round(999, True)
    assert collector.failure_streak(999) == 0


def test_evaluate_all_is_synchronous_and_returns_messages(isolated_db):
    """`_evaluate_all` 必须是**同步函数**且只返回数据（入队只允许在事件循环线程）。"""
    import inspect

    assert not inspect.iscoroutinefunction(AlertEngine._evaluate_all)
    signature: str = str(inspect.signature(AlertEngine._evaluate_all))
    assert "queue" not in signature, "评估器不得接收队列参数"
    result = AlertEngine._evaluate_all(_engine(_notifier()), int(time.time()))
    assert isinstance(result, list)


@pytest.mark.parametrize("rule_type", ["device_offline", "power_anomaly", "settle_missing", "collect_fail"])
def test_unknown_rule_type_is_reported_not_crashing(isolated_db, rule_type: str):
    """每条规则单独 try：一条坏规则的评估失败不能连累其它规则。"""
    _create_rule(rule_type=rule_type, name=f"规则-{rule_type}")
    assert isinstance(_engine(_notifier()).evaluate_once(int(time.time())), list)


# ---------------------------------------------------------------------------
# 与保留策略 / 服务生命周期的接缝
# ---------------------------------------------------------------------------
def test_purge_cleans_only_finished_alert_states(isolated_db):
    """保留策略追加项：只清 30 天前已收尾的 normal/resolved，**绝不动 firing**。

    动 firing 的后果是：正在响的告警被删掉，下一 tick 重新发一条通知——
    现场会觉得「这个告警一直在重复报」，而看板上红点会闪一下消失。
    """
    from aggregation import aggregator

    base: int = 1_767_225_600
    old: int = base - 40 * SECONDS_PER_DAY
    device_id: int = create_device()
    rule_id: int = _create_rule(device_id=device_id)
    for target, state, updated in (
        ("device:1", "normal", old),
        ("device:2", "resolved", old),
        ("device:3", "firing", old),
        ("device:4", "normal", base),
    ):
        db.execute(
            "INSERT INTO alert_state (rule_id, target_key, state, updated_at) VALUES (?,?,?,?)",
            (rule_id, target, state, updated),
        )
    aggregator.purge_old_readings(base)
    kept: list[str] = [
        str(row["target_key"]) for row in db.query("SELECT target_key FROM alert_state ORDER BY id")
    ]
    assert kept == ["device:3", "device:4"], kept


def test_lifespan_starts_and_stops_the_alert_engine(ready_db):
    """服务启停要把两个协程真的起起来、再收干净（否则关停时卡在 finally）。"""
    from fastapi.testclient import TestClient

    import main

    assert alert_engine._tasks == []
    with TestClient(main.app) as client:
        assert client.get("/healthz").status_code == 200
        names = {task.get_name() for task in alert_engine._tasks}
        assert names == {"ems-alert-evaluate", "ems-alert-send"}, names
    assert alert_engine._tasks == [], "关停后必须清空，否则下一个事件循环会 await 到死"


# ---------------------------------------------------------------------------
# threshold_sec 的边界：只改「窗口多长」，不改「这类设备有没有链路概念」
# ---------------------------------------------------------------------------
def test_threshold_override_narrows_window_for_linkable_devices(isolated_db):
    """阈值确实生效（这是功能本身），但只在 online/offline 两种状态上重算。

    背景：QA 报的缺陷是 `hit = int(stale) > int(threshold)` **无条件**覆盖成功，
    于是 `disabled`（检修停用、`last_ok_at` 保留原值）与 `manual`（人工录入）设备
    只要配了阈值就每 tick 都报断线。修法是让它只覆盖窗口、不覆盖「有没有链路」。
    这条用例同时守住两个方向：阈值**不能被吃掉**，也不能**越权**。
    """
    now: int = int(time.time())
    # 三种「有链路」的设备，stale 都是 400 秒；默认窗口 = poll_interval(60) × 3 = 180 秒
    wide: int = create_device(name="阈值 600")
    narrow: int = create_device(name="阈值 300")
    default: int = create_device(name="不配阈值")
    for device_id in (wide, narrow, default):
        _silence_device(device_id, now, offline_sec=400)
    _create_rule(device_id=wide, name="阈值 600", threshold_sec=600)   # 400 < 600 → 不报
    _create_rule(device_id=narrow, name="阈值 300", threshold_sec=300)  # 400 > 300 → 报
    _create_rule(device_id=default, name="不配阈值")                    # 400 > 180 → 报

    hit_targets = {message.target_key for message in _engine(_notifier()).evaluate_once(now)}
    assert hit_targets == {f"device:{narrow}", f"device:{default}"}, (
        f"阈值要么没生效、要么把不该报的报了：{hit_targets}"
    )


def test_threshold_override_never_alarms_devices_without_a_link(isolated_db):
    """停用 / 人工录入 / 演示 / 从未连通：配了阈值也一律不报（by design）。

    现场最典型的触发路径：一台在跑的设备因检修改成 `is_enabled=0`，`last_ok_at`
    不会清空。若阈值分支只看 `stale_sec`，这台「已经停用」的设备会从那一刻起每 tick
    都报断线，直到有人去删规则——而且只报这一台，最难联想到是阈值分支。
    """
    now: int = int(time.time())
    disabled: int = create_device(name="检修停用", is_enabled=0)
    _silence_device(disabled, now, offline_sec=7200)
    manual_id: int = int(db.execute(
        "INSERT INTO device (name, protocol, host, port, poll_interval, is_enabled, last_ok_at)"
        " VALUES ('人工表','manual','-',502,60,1,?)",
        (now - 7200,),
    ))
    demo_id: int = int(db.execute(
        "INSERT INTO device (name, protocol, host, port, poll_interval, is_enabled, is_demo,"
        " last_ok_at) VALUES ('演示网关','modbus_tcp','127.0.0.1',502,60,1,1,?)",
        (now - 7200,),
    ))
    never_id: int = create_device(name="从未连通")  # last_ok_at 为 NULL
    for device_id in (disabled, manual_id, demo_id, never_id):
        _create_rule(
            device_id=device_id, name=f"规则-{device_id}", threshold_sec=600
        )
    assert _engine(_notifier()).evaluate_once(now) == [], (
        "没有链路概念的设备（停用/人工/演示/从未连通）不该被报断线"
    )
