"""告警引擎：四类规则判定 → 状态机 → 有界队列 → 企微/钉钉推送（v0.2.0 批次 2）。

## 为什么是这个形状

采集侧的数据库写在线程池里跑，而 `asyncio.Queue` **不是线程安全的**。如果让采集线程
`put_nowait`，事件循环的唤醒会丢，表现是「告警有时延迟、有时不延迟」——最难受的一类
故障：不可复现、日志里也看不出来。所以这里有一条硬边界：

    collector.py 只维护 `_fail_streak` 一个 int，**不 import alert、不碰队列、不发网络**；
    判定与入队全部发生在 `_evaluate_loop`（事件循环线程）里；
    `_evaluate_all()` 是**纯同步函数**，在 `asyncio.to_thread` 里跑，只 `return list`。

## 三段流水线

    每 ALERT_TICK_SEC：asyncio.to_thread(_evaluate_all, now) -> list[AlertMessage]
                     -> _enqueue()（事件循环线程）
                     -> _send_loop()：await notifier.deliver(msg)

## 三条不可省的保护

1. **队列有界 + 丢最旧**：全厂断线时告警会瞬间堆满，宁可丢最旧的也要保证最新的能进来；
   丢弃计数用 `log_event_throttled(window_sec=60)` 折叠，避免「队列满」把审计日志刷爆。
2. **每条消息最多试 3 次**（即 2 次退避：1s、2s，最坏总共等 3 秒）。无上限重试 + 有界队列 = 毒丸消息把队列堵死，
   比丢一条消息糟得多：后面的真实告警全被挡住，而且看日志只会看到「一直在重试」。
3. **熔断**：连续 5 条失败静默 300s。断网 5 分钟后的补发没有信息价值，而补发会瞬间
   打空一个 200 容量的队列、挤掉当下的真实告警。

## 没配 webhook 时照常跑

评估与 `alert_state` 写入照做（看板要能看到告警状态），只是 `Notifier` 直接返回 False
并写一条 `ALERT_CHANNEL_UNCONFIGURED`（60s 折叠），**不重试、不熔断、不发网络请求**。
默认部署（没有任何环境变量）因此与 v0.1.10 一样安静：只有 `event_log` 里多几条状态变化。

## 状态机

    normal --触发--> firing                      发通知，记 first_fired_at
    firing --持续、窗口内--> firing               只 suppressed_count += 1，不发
    firing --持续、过窗口--> firing               发「仍未恢复」，正文带折叠次数
    firing --条件消失、notify_recovery=1--> resolved   发恢复通知（含已持续时长）
    firing --条件消失、notify_recovery=0--> resolved   不发
    resolved --下一 tick 仍正常--> normal          写一次库（保留 resolved_at 供查询）
    normal --条件不成立--> 不写库                  每 tick 全量 UPDATE 会把写入放大到 ~200 次/30s

抑制窗口用 `alert_state.last_notified_at + rule.suppress_sec`，**落库**：服务重启后
窗口继续生效，否则一次重启就会把「已经通知过」全忘掉，现场被重复轰炸一遍。
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import db
import settings as _settings
from collector import collector
from link import STATE_OFFLINE, STATE_ONLINE, classify, stale_after_sec
from logging_config import get_logger
from settings import SECONDS_PER_DAY, SECONDS_PER_MINUTE, day_floor

logger = get_logger("alert")

# 规则类型（与 schema.sql 里 alert_rule 的注释、settings.ALERT_RULE_TYPES 一致）
RULE_DEVICE_OFFLINE: str = "device_offline"
RULE_POWER_ANOMALY: str = "power_anomaly"
RULE_SETTLE_MISSING: str = "settle_missing"
RULE_COLLECT_FAIL: str = "collect_fail"

RULE_TYPE_LABELS: dict[str, str] = {
    RULE_DEVICE_OFFLINE: "设备断线",
    RULE_POWER_ANOMALY: "功率异常",
    RULE_SETTLE_MISSING: "日结缺失",
    RULE_COLLECT_FAIL: "采集连续失败",
}

SEVERITY_LABELS: dict[str, str] = {"info": "提示", "warn": "警告", "error": "严重"}

# 状态机三态（与 alert_state.state 的 CHECK 一致）
STATE_NORMAL: str = "normal"
STATE_FIRING: str = "firing"
STATE_RESOLVED: str = "resolved"

# 审计事件码：现场按 code 过滤 event_log 就能还原一次告警的完整生命周期
CODE_SENT: str = "ALERT_SENT"
CODE_RECOVERED: str = "ALERT_RECOVERED"
CODE_SEND_FAIL: str = "ALERT_SEND_FAIL"
CODE_CIRCUIT_OPEN: str = "ALERT_CIRCUIT_OPEN"
CODE_UNCONFIGURED: str = "ALERT_CHANNEL_UNCONFIGURED"
CODE_QUEUE_DROP: str = "ALERT_QUEUE_DROP"
CODE_EVAL_FAIL: str = "ALERT_EVAL_FAIL"

# 一次投递的三种结局（`Notifier.last_result`）。`_send_loop` 据此决定
# `alert_state.notify_fail_count` 怎么变：
#
#   sent    → 归 0（通道恢复过，历史失败数不该继续挂在看板上）
#   failed  → +1（重试耗尽，或配置错误不可重试——这是「这条通知没发出去」）
#   skipped → 不动（没配 webhook / 熔断期间：那是「通道现在不发」，按条累加只会
#             把看板上的数字变成噪声，一条断网期间全厂告警都 +1，看不出是哪台的问题）
#
# 为什么不把三种结局塞进 `deliver()` 的返回值：`deliver` 的 bool 语义（「发出去了吗」）
# 已经被 API 与用例按 `is True` / `is False` 断言，加第三个状态会把每条断言变成歧义。
RESULT_SENT: str = "sent"
RESULT_FAILED: str = "failed"
RESULT_SKIPPED: str = "skipped"


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------
@dataclass(slots=True)
class AlertMessage:
    """一条待发送的告警（或恢复）通知。

    为什么单独一个 dataclass 而不是直接传 dict：它是「线程池」与「事件循环」之间
    唯一的跨界载荷，字段固定住才能一眼看出跨界数据里有什么（不允许夹带连接、游标、
    asyncio 原语——那些在线程池里用就是 bug）。
    """

    rule_id: int
    rule_type: str
    target_key: str
    severity: str = "warn"
    title: str = ""
    detail: str = ""
    value: str = ""
    fired_at: int = 0
    is_recovery: bool = False
    suppressed: int = 0
    duration_sec: int = 0


def _human_duration(seconds: int) -> str:
    """秒 → 现场看得懂的时长（「1 天 2 小时 3 分钟」）。"""
    total: int = max(0, int(seconds))
    days, rest = divmod(total, SECONDS_PER_DAY)
    hours, rest = divmod(rest, 3600)
    minutes = rest // SECONDS_PER_MINUTE
    parts: list[str] = []
    if days:
        parts.append(f"{days} 天")
    if hours:
        parts.append(f"{hours} 小时")
    if minutes or not parts:
        parts.append(f"{minutes} 分钟")
    return " ".join(parts)


def _clock(ts: int) -> str:
    """Unix 秒 → 本地墙上时间（现场对时用的是本地时钟，不是 UTC）。"""
    return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------------------
# 通道模板：只负责「长什么样」和「怎么算成功」
# ---------------------------------------------------------------------------
class ChannelTemplate:
    """通道模板基类。

    分工：`Notifier` 独占退避/熔断/超时/审计（一份代码），模板只管报文形态与成功判定。
    加第三个通道（邮件、飞书）只需再写一个子类，发送器一行不动。
    """

    name: str = "base"

    def build_payload(self, message: AlertMessage) -> dict[str, Any]:
        """把 AlertMessage 转成本通道的请求体。"""
        raise NotImplementedError

    def check_response(self, body: str) -> tuple[bool, bool, str]:
        """判定响应：返回 (成功, 可重试, 错误描述)。

        「可重试」与「失败」必须分开：关键词不匹配（钉钉 310000）是配置错误，重试 100 次
        也还是失败，白占 2 次退避、白白多等 3 秒；限流（45009 / 130101）则应该退避后再试。
        """
        raise NotImplementedError

    def sign_url(self, url: str, timestamp: int | None = None) -> str:
        """给 URL 追加鉴权参数。默认原样返回（企微的 key 已经在 URL 里）。"""
        return url

    def _render_markdown(self, message: AlertMessage) -> str:
        """两种通道共用的 markdown 正文。

        内容顺序按「现场最快能判断要不要起床」排：状态 → 对象 → 现场值 → 时间 → 详情。
        """
        status: str = "已恢复" if message.is_recovery else "告警"
        level: str = SEVERITY_LABELS.get(message.severity, message.severity)
        lines: list[str] = [
            f"### 【{level}】{status}：{message.title}",
            f"- 规则：{RULE_TYPE_LABELS.get(message.rule_type, message.rule_type)}",
        ]
        if message.value:
            lines.append(f"- 现场：{message.value}")
        lines.append(f"- 时间：{_clock(message.fired_at)}")
        if message.is_recovery:
            lines.append(f"- 已持续：{_human_duration(message.duration_sec)}")
        if message.suppressed:
            lines.append(f"- 折叠：此前 {message.suppressed} 次触发已折叠未重复通知")
        if message.detail:
            lines.append("")
            lines.append(message.detail)
        return "\n".join(lines)

    def _title(self, message: AlertMessage) -> str:
        """钉钉的 markdown 需要一个独立的 title 字段（会话列表里显示的那一行）。"""
        status: str = "已恢复" if message.is_recovery else "告警"
        return f"【{SEVERITY_LABELS.get(message.severity, message.severity)}】{status}：{message.title}"


class WecomTemplate(ChannelTemplate):
    """企业微信群机器人：`{"msgtype":"markdown","markdown":{"content": md}}`。

    URL 自带 `key=`，没有加签概念，所以不覆盖 `sign_url()`。
    """

    name = "wecom"

    def build_payload(self, message: AlertMessage) -> dict[str, Any]:
        return {
            "msgtype": "markdown",
            "markdown": {"content": self._render_markdown(message)},
        }

    def check_response(self, body: str) -> tuple[bool, bool, str]:
        return _check_errcode(body, rate_limit_codes=("45009",))


class DingtalkTemplate(ChannelTemplate):
    """钉钉群机器人：markdown 需要 `title`；开了加签就必须带 `timestamp` 与 `sign`。

    加签算法（钉钉官方）：`sign = urlencode(base64(HMAC-SHA256(secret, f"{ts}\\n{secret}")))`，
    `ts` 是**毫秒**时间戳。现场钉钉多数开了加签，不实现直接 400「sign 不匹配」。
    """

    name = "dingtalk"

    def __init__(self, secret: str = "") -> None:
        self.secret: str = (secret or "").strip()

    def build_payload(self, message: AlertMessage) -> dict[str, Any]:
        return {
            "msgtype": "markdown",
            "markdown": {
                "title": self._title(message),
                "text": self._render_markdown(message),
            },
        }

    def check_response(self, body: str) -> tuple[bool, bool, str]:
        return _check_errcode(
            body,
            rate_limit_codes=("130101",),
            # 310000 是「关键词不匹配 / 签名不对」，属于配置错误：重试无意义，改配置才行
            fatal_codes={"310000": "钉钉拒绝：关键词不匹配或加签错误，请检查机器人安全设置"},
        )

    def sign_url(self, url: str, timestamp: int | None = None) -> str:
        """按钉钉要求追加 `timestamp` 与 `sign`；没配 secret 时原样返回。"""
        if not self.secret:
            return url
        moment: int = int(timestamp if timestamp is not None else time.time() * 1000)
        string_to_sign: str = f"{moment}\n{self.secret}"
        digest: bytes = hmac.new(
            self.secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256
        ).digest()
        sign: str = urllib.parse.quote_plus(base64.b64encode(digest).decode("utf-8"))
        joiner: str = "&" if "?" in url else "?"
        return f"{url}{joiner}timestamp={moment}&sign={sign}"


def _check_errcode(
    body: str,
    rate_limit_codes: tuple[str, ...] = (),
    fatal_codes: dict[str, str] | None = None,
) -> tuple[bool, bool, str]:
    """解析企微/钉钉共用的 `{"errcode":0,"errmsg":"ok"}` 响应。"""
    text: str = (body or "").strip()
    try:
        payload: Any = json.loads(text) if text else {}
    except json.JSONDecodeError:
        # 网关/反代返回 HTML 错误页时走到这里：按可重试处理（多为 502/504）
        return False, True, f"响应不是 JSON：{text[:120]}"
    if not isinstance(payload, dict):
        return False, True, f"响应格式异常：{text[:120]}"
    code: str = str(payload.get("errcode", "")).strip()
    message: str = str(payload.get("errmsg", "")).strip()
    if code in ("0", ""):
        return True, False, ""
    if fatal_codes and code in fatal_codes:
        return False, False, fatal_codes[code]
    if code in rate_limit_codes:
        return False, True, f"通道限流 errcode={code} {message}"
    return False, True, f"errcode={code} {message}".strip()




class FeishuTemplate(ChannelTemplate):
    name = "feishu"
    """飞书群机器人自定义 Webhook（可选 HMAC-SHA256 签名）。"""

    def __init__(self, secret: str = "") -> None:
        self.secret: str = (secret or "").strip()

    def build_url(self, base_url: str) -> str:
        return base_url

    def build_payload(self, message: AlertMessage) -> dict[str, Any]:
        text = self._render_markdown(message)
        body: dict[str, Any] = {
            "msg_type": "text",
            "content": {"text": text},
        }
        if self.secret:
            ts = str(int(time.time()))
            string_to_sign = f"{ts}\n{self.secret}"
            hmac_code = hmac.new(
                string_to_sign.encode("utf-8"), digestmod=hashlib.sha256
            ).digest()
            body["timestamp"] = ts
            body["sign"] = base64.b64encode(hmac_code).decode("utf-8")
        return body

    def parse_response(self, status: int, body_bytes: bytes) -> tuple[bool, bool, str]:
        if status >= 500 or status == 429:
            return False, True, f"HTTP {status}"
        if status >= 400:
            return False, False, f"HTTP {status}"
        try:
            payload = json.loads(body_bytes.decode("utf-8", errors="replace"))
        except Exception:
            return False, True, "飞书响应非 JSON"
        code = payload.get("code", payload.get("StatusCode", 0))
        if int(code or 0) == 0:
            return True, False, ""
        return False, False, str(payload.get("msg", f"code={code}"))


class GenericWebhookTemplate(ChannelTemplate):
    name = "webhook"
    """通用 JSON Webhook（兼容自建 MES/OA/Webhook 接收端，HTTP 2xx 即视为成功）。"""

    def build_url(self, base_url: str) -> str:
        return base_url

    def build_payload(self, message: AlertMessage) -> dict[str, Any]:
        return {
            "event": "qecs_alert",
            "rule_type": message.rule_type,
            "severity": message.severity,
            "title": message.title,
            "detail": message.detail,
            "target": message.target_key,
            "markdown": self._render_markdown(message),
            "ts": int(time.time()),
        }

    def parse_response(self, status: int, body_bytes: bytes) -> tuple[bool, bool, str]:
        if 200 <= status < 300:
            return True, False, ""
        if status >= 500 or status == 429:
            return False, True, f"HTTP {status}"
        return False, False, f"HTTP {status}"


def build_notifier() -> "Notifier":
    """按环境变量造发送器（支持 wecom / dingtalk / feishu / webhook）。"""
    channel: str = _settings.ALERT_CHANNEL if _settings.ALERT_CHANNEL in _settings.ALERT_CHANNELS else "wecom"
    if channel == "dingtalk":
        template: ChannelTemplate = DingtalkTemplate(_settings.ALERT_SECRET)
    elif channel == "feishu":
        template = FeishuTemplate(_settings.ALERT_SECRET)
    elif channel == "webhook":
        template = GenericWebhookTemplate()
    else:
        template = WecomTemplate()
    return Notifier(template, _settings.ALERT_WEBHOOK)


# ---------------------------------------------------------------------------
# 发送器：退避 / 熔断 / 超时 / 审计
# ---------------------------------------------------------------------------
class Notifier:
    """单个通道的发送器：`deliver()` 是唯一对外入口。"""

    def __init__(
        self,
        template: ChannelTemplate,
        url: str = "",
        retry_max: int | None = None,
        retry_base_sec: float | None = None,
        circuit_fails: int | None = None,
        circuit_sec: int | None = None,
        timeout_sec: float | None = None,
        opener: Any = None,
    ) -> None:
        """Args:
            template: 通道模板（决定报文与成功判定）。
            url: webhook 地址；空串表示未配置（引擎照常评估，只是不发送）。
            retry_max / retry_base_sec / circuit_fails / circuit_sec / timeout_sec:
                缺省读 settings，用例可注入极小值避免真的等满退避（默认最坏 3 秒）。
            opener: 发送函数，缺省 `urllib.request.urlopen`；用例注入假 opener 计调用次数。
        """
        self.template: ChannelTemplate = template
        self.url: str = (url or "").strip()
        self.retry_max: int = int(retry_max if retry_max is not None else _settings.ALERT_RETRY_MAX)
        self.retry_base_sec: float = float(
            retry_base_sec if retry_base_sec is not None else _settings.ALERT_RETRY_BASE_SEC
        )
        self.circuit_fails: int = int(
            circuit_fails if circuit_fails is not None else _settings.ALERT_CIRCUIT_FAILS
        )
        self.circuit_sec: int = int(
            circuit_sec if circuit_sec is not None else _settings.ALERT_CIRCUIT_SEC
        )
        self.timeout_sec: float = float(
            timeout_sec if timeout_sec is not None else _settings.ALERT_HTTP_TIMEOUT_SEC
        )
        self._opener: Any = opener
        self.fail_streak: int = 0
        self.open_until: float = 0.0
        self.sent_count: int = 0
        self.fail_count: int = 0
        self.skipped_count: int = 0
        # 最近一次发送失败的原始描述：`POST /api/alert/test` 要把它回给现场，
        # 否则「测试失败」只有一个 bool，人只能去翻 event_log。
        self.last_error: str = ""
        # 最近一次 `deliver()` 的结局（sent / failed / skipped）。只由 `_send_loop` 读，
        # 且读的时刻紧挨着 `await deliver()`、中间不 await，所以不存在交叉写入。
        self.last_result: str = RESULT_SKIPPED

    @property
    def configured(self) -> bool:
        """是否配了 webhook（空串 = 只评估不发送）。"""
        return bool(self.url)

    def snapshot(self) -> dict[str, Any]:
        """给 `POST /api/alert/test` 与配置页用的状态快照。**绝不回显完整 URL**。"""
        return {
            "channel": self.template.name,
            "configured": self.configured,
            "url_prefix": self._masked_url(),
            "signed": getattr(self.template, "secret", "") != "",
            "circuit_open": self._circuit_open(),
            "open_until": int(self.open_until) if self.open_until else None,
            "fail_streak": self.fail_streak,
            "sent_count": self.sent_count,
            "fail_count": self.fail_count,
            "skipped_count": self.skipped_count,
            "last_result": self.last_result,
        }

    def _masked_url(self) -> str:
        """只露「域名 + 前 4 位路径」，够现场确认配没配错，又不足以被抄走。"""
        if not self.url:
            return ""
        parsed = urllib.parse.urlsplit(self.url)
        head: str = f"{parsed.scheme}://{parsed.netloc}"
        return head if not parsed.path else f"{head}{parsed.path[:4]}…"

    def _circuit_open(self) -> bool:
        return time.monotonic() < self.open_until

    async def deliver(self, message: AlertMessage) -> bool:
        """发送一条消息；失败按退避重试，达到上限则熔断。返回是否真的发出去了。

        三种结局写进 `last_result`（见 `RESULT_*` 的说明）：调用方据此区分
        「没发出去」与「压根没打算发」，避免把熔断期的跳过记成通知失败。
        """
        if not self.configured:
            # 未配置通道：不重试、不熔断、不发网络请求。
            # 用折叠日志而不是每条一条，否则「一天 8 万次评估 × 每条规则」会把审计刷爆。
            self.last_result = RESULT_SKIPPED
            self.skipped_count += 1
            db.log_event_throttled(
                "warn", "api", CODE_UNCONFIGURED,
                "未配置告警通道（EMS_ALERT_WEBHOOK 为空），告警只写 alert_state 不推送",
            )
            return False
        if self._circuit_open():
            # 熔断期间直接丢弃：补发会打空队列、挤掉当下的真实告警
            self.last_result = RESULT_SKIPPED
            self.skipped_count += 1
            return False

        payload: dict[str, Any] = self.template.build_payload(message)
        error: str = ""
        for attempt in range(1, self.retry_max + 1):
            success, retryable, error = await asyncio.to_thread(self._post_once, payload)
            if success:
                self.fail_streak = 0
                self.sent_count += 1
                self.last_error = ""
                self.last_result = RESULT_SENT
                return True
            if not retryable:
                break  # 配置错误：重试无意义，直接走失败收尾
            if attempt < self.retry_max:
                # 第 3 次尝试之后不再退避（没有第 4 次调用可等）：3 次尝试 = 2 段退避
                await asyncio.sleep(self.retry_base_sec * (2 ** (attempt - 1)))

        self.fail_streak += 1
        self.fail_count += 1
        self.last_result = RESULT_FAILED
        self.last_error = error or "未知原因"
        db.log_event(
            # 「共尝试」而不是「已重试」：retry_max 是**调用次数**，写成「重试 3 次」
            # 会让现场按 4 次调用估关停窗口
            "error", "api", CODE_SEND_FAIL,
            f"告警推送失败（共尝试 {self.retry_max} 次）：{error or '未知原因'}",
            message.rule_id,
        )
        if self.fail_streak >= self.circuit_fails:
            self.open_until = time.monotonic() + self.circuit_sec
            db.log_event(
                "error", "api", CODE_CIRCUIT_OPEN,
                f"告警通道连续失败 {self.fail_streak} 次，暂停推送 {self.circuit_sec}s"
                "（此期间的告警直接丢弃，不补发）",
            )
        return False

    def _post_once(self, payload: dict[str, Any]) -> tuple[bool, bool, str]:
        """真发一次 HTTP（在线程池里跑）。返回 (成功, 可重试, 错误)。"""
        url: str = self.template.sign_url(self.url)
        data: bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )
        opener: Any = self._opener or urllib.request.urlopen
        try:
            with opener(request, timeout=self.timeout_sec) as response:
                body: str = response.read().decode("utf-8", errors="replace")
            return self.template.check_response(body)
        except urllib.error.HTTPError as exc:
            # 429/5xx 可重试；4xx（除 429）是报文或凭据问题，重试也没用
            retryable: bool = exc.code == 429 or int(exc.code) >= 500
            return False, retryable, f"HTTP {exc.code}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # 断网、DNS 失败、超时：全部按可重试处理
            return False, True, f"{type(exc).__name__}: {exc}"


# ---------------------------------------------------------------------------
# 引擎
# ---------------------------------------------------------------------------
class AlertEngine:
    """告警引擎：判定 + 状态机 + 有界队列 + 发送协程。"""

    def __init__(self, notifier: Notifier | None = None, queue_max: int | None = None) -> None:
        self.notifier: Notifier = notifier if notifier is not None else build_notifier()
        self._queue_max: int = int(queue_max if queue_max is not None else _settings.ALERT_QUEUE_MAX)
        self.queue: asyncio.Queue[AlertMessage] = asyncio.Queue(maxsize=self._queue_max)
        self.dropped: int = 0
        # 最近一次评估完成的**时间戳**（不是次数）：看板显示「引擎还活着吗」用得上，
        # 所以名字必须说清它是时间，否则下一个人会以为它是计数器。
        self.last_evaluated_at: int = 0
        self._tasks: list[asyncio.Task[None]] = []
        # 引擎是模块级单例，但事件循环可能换（测试里每个 TestClient 一个 loop、
        # uvicorn reload 也是）。记下建任务时的 loop，换 loop 时必须重建队列：
        # `asyncio.Queue` 绑定首个使用它的 loop，跨 loop 用会直接 RuntimeError；
        # 而 await 一个属于已关闭 loop 的 task 会**永远卡住**（不是抛错）。
        self._loop: asyncio.AbstractEventLoop | None = None

    # ---------- 生命周期 ----------
    async def start(self) -> None:
        """启动两个常驻协程（同一事件循环内重复调用无副作用）。"""
        loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._tasks = []
            self.queue = asyncio.Queue(maxsize=self._queue_max)
            self._loop = loop
        if self._tasks:
            return
        self._tasks.append(asyncio.create_task(self._evaluate_loop(), name="ems-alert-evaluate"))
        self._tasks.append(asyncio.create_task(self._send_loop(), name="ems-alert-send"))

    async def shutdown(self) -> None:
        """取消两个协程并等它们退出（与 collector.shutdown 同一写法）。"""
        tasks: list[asyncio.Task[None]] = self._tasks
        self._tasks = []
        for task in tasks:
            if not task.done():
                task.cancel()
        # 只 await 属于**当前** loop 的任务：换过 loop 的旧任务 await 下去就是死等，
        # 而那正是「关停时服务卡住不退」的经典成因（lifespan 卡在 finally 里）。
        try:
            loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:  # pragma: no cover - 没有运行中的 loop
            loop = None
        mine = [task for task in tasks if task.get_loop() is loop]
        if mine:
            await asyncio.gather(*mine, return_exceptions=True)

    # ---------- 评估循环（事件循环线程） ----------
    async def _evaluate_loop(self) -> None:
        """每 ALERT_TICK_SEC 评估一次；判定在 to_thread 里跑，入队只在这里做。"""
        while True:
            try:
                now: int = int(time.time())
                messages: list[AlertMessage] = await asyncio.to_thread(self._evaluate_all, now)
                self.last_evaluated_at = now
                for message in messages:
                    self._enqueue(message)
            except asyncio.CancelledError:
                raise  # 关停/热重启必须让取消穿透，否则 lifespan 会卡在 gather
            except Exception as exc:  # noqa: BLE001 - 评估失败绝不能把后台任务搞死
                db.log_event_throttled("error", "api", CODE_EVAL_FAIL, f"告警评估失败: {exc}")
            await asyncio.sleep(max(5, int(_settings.ALERT_TICK_SEC)))

    async def _send_loop(self) -> None:
        """从队列取消息发送；单条发送失败不影响后续消息。"""
        while True:
            try:
                message: AlertMessage = await self.queue.get()
                try:
                    sent: bool = await self.notifier.deliver(message)
                    self._record_notify_result(message, sent)
                    if sent:
                        self._audit_sent(message)
                finally:
                    self.queue.task_done()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                db.log_event_throttled(
                    "error", "api", CODE_SEND_FAIL, f"告警发送协程异常: {exc}"
                )

    def _record_notify_result(self, message: AlertMessage, sent: bool) -> None:
        """把这次投递的结局写回 `alert_state.notify_fail_count`。

        这一列从批次 2 落地起就在 INSERT 时写 0、**此后没人更新**，于是永远显示 0——
        看板批次 4 要拿它显示「这条告警的通知失败过几次」，恒 0 等于一个假绿灯。
        语义按 `RESULT_*` 分三种（sent 归零 / failed +1 / skipped 不动），
        判断依据取 `notifier.last_result`，而不是 `not sent`：熔断期与没配通道的
        「没发出去」与「通道坏了」是两件事，混在一起会把数字变成噪声。

        写库成本可忽略：只在真的要发一条通知时走到这里（抑制窗口内的复用不经过
        发送循环），且成功分支带 `notify_fail_count>0` 条件，常态下 0 行受影响。
        """
        if sent:
            db.execute(
                "UPDATE alert_state SET notify_fail_count=0"
                " WHERE rule_id=? AND target_key=? AND notify_fail_count>0",
                (int(message.rule_id), message.target_key),
            )
            return
        if self.notifier.last_result != RESULT_FAILED:
            return  # 没配通道 / 熔断：不算这条通知的失败
        db.execute(
            "UPDATE alert_state SET notify_fail_count=notify_fail_count+1"
            " WHERE rule_id=? AND target_key=?",
            (int(message.rule_id), message.target_key),
        )

    @staticmethod
    def _audit_sent(message: AlertMessage) -> None:
        """发送成功才记 ALERT_SENT / ALERT_RECOVERED（失败由 Notifier 自己记）。"""
        if message.is_recovery:
            db.log_event(
                "info", "api", CODE_RECOVERED,
                f"已发送恢复通知：{message.title}（持续 {_human_duration(message.duration_sec)}）",
                message.rule_id,
            )
        else:
            db.log_event(
                "warn", "api", CODE_SENT,
                f"已发送告警：{message.title}"
                + (f"（折叠 {message.suppressed} 次）" if message.suppressed else ""),
                message.rule_id,
            )

    # ---------- 入队（只在事件循环线程调用） ----------
    def _enqueue(self, message: AlertMessage) -> None:
        """有界队列：满了就丢最旧的，并折叠记一条 ALERT_QUEUE_DROP。"""
        try:
            self.queue.put_nowait(message)
            return
        except asyncio.QueueFull:
            pass
        try:
            self.queue.get_nowait()
            self.queue.task_done()
        except (asyncio.QueueEmpty, ValueError):  # pragma: no cover - 竞态兜底
            pass
        self.dropped += 1
        db.log_event_throttled(
            "warn", "api", CODE_QUEUE_DROP,
            f"告警队列已满（上限 {self.queue.maxsize}），已丢弃最旧消息，累计丢弃 {self.dropped} 条",
            window_sec=60,
        )
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:  # pragma: no cover - 刚腾出位置，理论不可达
            self.dropped += 1

    # ---------- 判定（纯同步，线程池里跑） ----------
    def _evaluate_all(self, now: int) -> list[AlertMessage]:
        """跑一遍全部启用的规则，返回**待发送**的消息（不入队、不碰 asyncio）。

        只返回「这次需要发通知」的消息：被抑制窗口吃掉的、状态没变化的都不返回。
        """
        rows = db.query("SELECT * FROM alert_rule WHERE is_enabled=1 ORDER BY id")
        messages: list[AlertMessage] = []
        for row in rows:
            rule: dict[str, Any] = dict(row)
            try:
                hits = self._evaluate_rule(rule, now)
            except (sqlite3.Error, ValueError) as exc:
                db.log_event_throttled(
                    "error", "api", CODE_EVAL_FAIL,
                    f"规则 {rule.get('id')}({rule.get('name')}) 评估失败: {exc}",
                    int(rule.get("id") or 0),
                )
                continue
            for target_key, target_label, hit, value_text in hits:
                message = self._transition(rule, target_key, target_label, hit, value_text, now)
                if message is not None:
                    messages.append(message)
        return messages

    def _evaluate_rule(
        self, rule: dict[str, Any], now: int
    ) -> list[tuple[str, str, bool, str]]:
        """按 rule_type 分派到四个评估器；每个返回 (target_key, 展示名, 是否命中, 现场值)。"""
        rule_type: str = str(rule.get("rule_type") or "")
        if rule_type == RULE_DEVICE_OFFLINE:
            return self._eval_device_offline(rule, now)
        if rule_type == RULE_POWER_ANOMALY:
            return self._eval_power_anomaly(rule, now)
        if rule_type == RULE_SETTLE_MISSING:
            return self._eval_settle_missing(rule, now)
        if rule_type == RULE_COLLECT_FAIL:
            return self._eval_collect_fail(rule, now)
        raise ValueError(f"未知的规则类型: {rule_type}")

    # --- 评估器 1：设备断线 ---
    def _eval_device_offline(
        self, rule: dict[str, Any], now: int
    ) -> list[tuple[str, str, bool, str]]:
        """`link.classify` 判 offline 即命中；`threshold_sec` 可覆盖 link 的窗口。

        注意只认 `offline`，不认 `never`（从未连通）：那是「配置还没跑通」，
        正确处置是去配 IP/端口，而不是每 30 秒报一次断线把人叫起来。
        """
        device_id: Any = rule.get("device_id")
        sql: str = (
            "SELECT d.id, d.name, d.protocol, d.poll_interval, d.is_enabled, d.is_demo, "
            "d.last_ok_at, d.last_error, "
            "(SELECT MAX(rl.ts) FROM reading_latest rl JOIN point p ON p.id=rl.point_id "
            " WHERE p.device_id=d.id) AS last_data_at "
            "FROM device d WHERE 1=1"
        )
        params: list[Any] = []
        if device_id is not None:
            sql += " AND d.id=?"
            params.append(int(device_id))
        sql += " ORDER BY d.id"

        threshold: Any = rule.get("threshold_sec")
        results: list[tuple[str, str, bool, str]] = []
        for row in db.query(sql, tuple(params)):
            device: dict[str, Any] = dict(row)
            info: dict[str, Any] = classify(device, now)
            state: str = str(info["state"])
            hit: bool = state == STATE_OFFLINE
            stale: Any = info.get("stale_sec")
            # 显式阈值只覆盖「窗口多长」，**不覆盖「这类设备有没有链路概念」**。
            #
            # 只在 online / offline 两种真正有链路的状态上重算：disabled（检修停用）、
            # manual（人工录入）、demo（演示数据）、never（从未连通）必须保持
            # `link.classify` 的结论。否则一台「在跑的设备被停用、last_ok_at 保留原值」的
            # 设备会从停用那一刻起每 tick 都报断线，直到有人去删规则——而这类规则配
            # threshold_sec 恰恰是文档推荐用法（「轮询 60s 但要求 10 分钟才报」）。
            #
            # 含 online 是**有意的**：阈值比内建窗口（3×poll_interval）小时，还没被
            # classify 判成 offline 的设备也能更早报出来——这是合法需求，代价是绕过
            # 了 ×3 去抖。改成只认 offline 会把这个用法悄悄禁掉。
            if threshold is not None and stale is not None and state in (STATE_ONLINE, STATE_OFFLINE):
                hit = int(stale) > int(threshold)
            window: int = int(threshold) if threshold is not None else stale_after_sec(
                device.get("poll_interval")
            )
            value: str = (
                f"已 {_human_duration(int(stale))} 无数据（阈值 {_human_duration(window)}）"
                if stale is not None
                else f"从未成功采集（阈值 {_human_duration(window)}）"
            )
            results.append((f"device:{int(device['id'])}", str(device.get("name") or ""), hit, value))
        return results

    # --- 评估器 2：功率异常 ---
    def _eval_power_anomaly(
        self, rule: dict[str, Any], now: int
    ) -> list[tuple[str, str, bool, str]]:
        """窗口内 `quality=2`（越界/负功率）条数 ≥ `min_occurrences` 即命中。

        只看挂在 `meter_point.role='power'` 上的点位：越界语义只对功率点成立，
        累计电量点的「回退」属于翻转/换表，另有处置，混进告警只会误报。
        """
        window: int = int(rule.get("window_sec") or _settings.ALERT_WINDOW_SEC)
        min_occurrences: int = int(rule.get("min_occurrences") or 1)
        point_id: Any = rule.get("point_id")
        sql: str = (
            "SELECT p.id AS point_id, p.name AS point_name, COUNT(r.ts) AS bad_count "
            "FROM point p "
            "JOIN meter_point mp ON mp.point_id=p.id AND mp.role='power' "
            "LEFT JOIN reading r ON r.point_id=p.id AND r.ts>=? AND r.ts<=? AND r.quality=2 "
            "WHERE p.is_enabled=1"
        )
        params: list[Any] = [now - window, now]
        if point_id is not None:
            sql += " AND p.id=?"
            params.append(int(point_id))
        sql += " GROUP BY p.id ORDER BY p.id"

        results: list[tuple[str, str, bool, str]] = []
        for row in db.query(sql, tuple(params)):
            item: dict[str, Any] = dict(row)
            count: int = int(item.get("bad_count") or 0)
            hit: bool = count >= min_occurrences
            value: str = (
                f"最近 {_human_duration(window)} 内异常 {count} 次（阈值 {min_occurrences} 次）"
            )
            results.append(
                (f"point:{int(item['point_id'])}", str(item.get("point_name") or ""), hit, value)
            )
        return results

    # --- 评估器 3：日结缺失 ---
    def _eval_settle_missing(
        self, rule: dict[str, Any], now: int
    ) -> list[tuple[str, str, bool, str]]:
        """昨日 `daily` 缺行或 `is_final=0` 的表 → 一条 `day:<day_start>` 状态。

        为什么把一整天折成**一个** target：现场要的是「昨天的报表全了没」这一个结论，
        逐表报警会在换季加表时变成 20 条消息刷屏；具体是哪几块表缺失写在正文里。
        """
        yesterday: int = day_floor(now) - SECONDS_PER_DAY
        grace: int = int(
            rule.get("threshold_sec")
            if rule.get("threshold_sec") is not None
            else _settings.ALERT_SETTLE_GRACE_SEC
        )
        # 结算本身在日切点 +10 分钟跑，宽限期内不算缺失（否则每天都会误报一次）
        if now < yesterday + SECONDS_PER_DAY + grace:
            return []

        guard: str = db.demo_guard("m")
        rows = db.query(
            "SELECT m.id, m.name, d.meter_id AS settled, d.is_final AS is_final "
            "FROM meter m LEFT JOIN daily d ON d.meter_id=m.id AND d.day_start=? "
            "WHERE m.is_enabled=1 AND m.is_counted=1" + guard + " ORDER BY m.id",
            (yesterday,),
        )
        missing: list[str] = []
        pending: list[str] = []
        for row in rows:
            item: dict[str, Any] = dict(row)
            if item.get("settled") is None:
                missing.append(str(item.get("name") or item.get("id")))
            elif not int(item.get("is_final") or 0):
                pending.append(str(item.get("name") or item.get("id")))
        if not missing and not pending:
            return []

        parts: list[str] = []
        if missing:
            parts.append(f"缺日结 {len(missing)} 块：" + _join_names(missing))
        if pending:
            parts.append(f"未定稿 {len(pending)} 块：" + _join_names(pending))
        day_text: str = _clock(yesterday)
        return [(
            f"day:{yesterday}",
            f"{day_text} 的日结",
            True,
            "；".join(parts),
        )]

    # --- 评估器 4：采集连续失败 ---
    def _eval_collect_fail(
        self, rule: dict[str, Any], now: int
    ) -> list[tuple[str, str, bool, str]]:
        """读 `collector.failure_streak()`——**内存计数器，不查库**。

        为什么不数 `event_log` 的 READ_FAIL：那个有 60 秒节流折叠，数出来是「折叠后的
        条数」，与「连续失败了几轮」不是一回事（长间隔设备永远数不够）。
        """
        need: int = int(rule.get("fail_count") or 1)
        device_id: Any = rule.get("device_id")
        sql: str = (
            "SELECT id, name FROM device WHERE is_enabled=1 AND protocol!='manual'"
        )
        params: list[Any] = []
        if device_id is not None:
            sql += " AND id=?"
            params.append(int(device_id))
        sql += " ORDER BY id"
        results: list[tuple[str, str, bool, str]] = []
        for row in db.query(sql, tuple(params)):
            item: dict[str, Any] = dict(row)
            current: int = collector.failure_streak(int(item["id"]))
            results.append((
                f"device:{int(item['id'])}",
                str(item.get("name") or ""),
                current >= need,
                f"已连续失败 {current} 轮（阈值 {need} 轮）",
            ))
        return results

    # ---------- 状态机 ----------
    def _transition(
        self,
        rule: dict[str, Any],
        target_key: str,
        target_label: str,
        hit: bool,
        value_text: str,
        now: int,
    ) -> AlertMessage | None:
        """推进一个 (规则, 目标) 的状态，返回**需要发送**的消息（不需要则 None）。

        写库原则：只在状态真的变化、或需要发通知时写。`normal` 且无需发通知时**不写**，
        否则每 tick 200 条规则 × UPDATE 会把 SQLite 写入放大到 ~200 次/30s。
        """
        rule_id: int = int(rule.get("id") or 0)
        state_row = db.query_one(
            "SELECT * FROM alert_state WHERE rule_id=? AND target_key=?", (rule_id, target_key)
        )
        row: dict[str, Any] | None = dict(state_row) if state_row is not None else None
        suppress_sec: int = int(
            rule.get("suppress_sec") if rule.get("suppress_sec") is not None else _settings.ALERT_SUPPRESS_SEC
        )
        notify_recovery: bool = bool(int(rule.get("notify_recovery", 1)))
        title: str = f"{rule.get('name') or ''}｜{target_label}" if target_label else str(rule.get("name") or "")

        if hit:
            return self._transition_firing(
                rule, row, rule_id, target_key, title, value_text, now, suppress_sec
            )
        return self._transition_clear(
            rule, row, rule_id, target_key, title, value_text, now, notify_recovery
        )

    def _transition_firing(
        self,
        rule: dict[str, Any],
        row: dict[str, Any] | None,
        rule_id: int,
        target_key: str,
        title: str,
        value_text: str,
        now: int,
        suppress_sec: int,
    ) -> AlertMessage | None:
        """条件成立的那一支：normal/resolved → firing 或 firing 内折叠。"""
        if row is None:
            db.execute(
                "INSERT INTO alert_state (rule_id, target_key, state, first_fired_at, last_fired_at,"
                " last_notified_at, resolved_at, fire_count, suppressed_count, last_value,"
                " notify_fail_count, updated_at) "
                "VALUES (?,?,'firing',?,?,?,NULL,1,0,?,0,?)",
                (rule_id, target_key, now, now, now, value_text, now),
            )
            return self._message(rule, target_key, title, value_text, now, is_recovery=False)

        state: str = str(row.get("state") or STATE_NORMAL)
        fire_count: int = int(row.get("fire_count") or 0)
        suppressed: int = int(row.get("suppressed_count") or 0)
        first_fired_at: int = int(row.get("first_fired_at") or now)
        last_notified_at: Any = row.get("last_notified_at")

        if state != STATE_FIRING:
            # normal/resolved → firing（复发或新触发）：重新起一轮，折叠计数归零并重置 ACK 状态
            db.execute(
                "UPDATE alert_state SET state='firing', first_fired_at=?, last_fired_at=?,"
                " last_notified_at=?, resolved_at=NULL, fire_count=?, suppressed_count=0,"
                " last_value=?, updated_at=?,"
                " ack_status='UNACK', ack_by='', ack_at='', ack_note='' WHERE id=?",
                (now, now, now, fire_count + 1, value_text, now, int(row["id"])),
            )
            return self._message(rule, target_key, title, value_text, now, is_recovery=False)

        # 已在 firing：先记一次触发，再看要不要发（抑制窗口）
        over_window: bool = last_notified_at is None or now - int(last_notified_at) >= suppress_sec
        if not over_window:
            db.execute(
                "UPDATE alert_state SET last_fired_at=?, fire_count=?, suppressed_count=?,"
                " last_value=?, updated_at=? WHERE id=?",
                (now, fire_count + 1, suppressed + 1, value_text, now, int(row["id"])),
            )
            return None
        db.execute(
            "UPDATE alert_state SET last_fired_at=?, last_notified_at=?, fire_count=?,"
            " suppressed_count=0, last_value=?, updated_at=? WHERE id=?",
            (now, now, fire_count + 1, value_text, now, int(row["id"])),
        )
        return self._message(
            rule, target_key, title, value_text, now,
            is_recovery=False, suppressed=suppressed, duration_sec=max(0, now - first_fired_at),
        )

    def _transition_clear(
        self,
        rule: dict[str, Any],
        row: dict[str, Any] | None,
        rule_id: int,
        target_key: str,
        title: str,
        value_text: str,
        now: int,
        notify_recovery: bool,
    ) -> AlertMessage | None:
        """条件不成立的那一支：firing → resolved（可选发恢复），resolved → normal。"""
        if row is None:
            # 从来没响过：不写库。否则「每台正常设备每 30 秒一行 alert_state」
            return None
        state: str = str(row.get("state") or STATE_NORMAL)
        if state == STATE_FIRING:
            first_fired_at: int = int(row.get("first_fired_at") or now)
            suppressed: int = int(row.get("suppressed_count") or 0)
            db.execute(
                "UPDATE alert_state SET state='resolved', resolved_at=?, updated_at=?,"
                " suppressed_count=0, last_value=? WHERE id=?",
                (now, now, value_text, int(row["id"])),
            )
            if not notify_recovery:
                # 现场明确不要恢复通知：状态照常推进，避免「配置成不发就永远停在 firing」
                return None
            return self._message(
                rule, target_key, title, value_text, now,
                is_recovery=True, suppressed=suppressed,
                duration_sec=max(0, now - first_fired_at),
            )
        if state == STATE_RESOLVED:
            # 过渡态收尾：写一次库回 normal，`resolved_at` 留着供看板显示「上次恢复时间」
            db.execute(
                "UPDATE alert_state SET state='normal', updated_at=? WHERE id=?",
                (now, int(row["id"])),
            )
            return None
        return None

    def _message(
        self,
        rule: dict[str, Any],
        target_key: str,
        title: str,
        value_text: str,
        now: int,
        *,
        is_recovery: bool,
        suppressed: int = 0,
        duration_sec: int = 0,
    ) -> AlertMessage:
        """组装一条待发送消息；severity/detail 从规则里取。"""
        rule_type: str = str(rule.get("rule_type") or "")
        status: str = "已恢复" if is_recovery else "触发"
        detail: str = (
            f"{RULE_TYPE_LABELS.get(rule_type, rule_type)}规则"
            f"「{rule.get('name') or ''}」{status}。"
        )
        remark: Any = rule.get("remark")
        if remark:
            detail += f"\n处置提示：{remark}"
        return AlertMessage(
            rule_id=int(rule.get("id") or 0),
            rule_type=rule_type,
            target_key=target_key,
            severity=str(rule.get("severity") or "warn"),
            title=title,
            detail=detail,
            value=value_text,
            fired_at=now,
            is_recovery=is_recovery,
            suppressed=suppressed,
            duration_sec=duration_sec,
        )

    # ---------- 供 API 调用 ----------
    def resolve_rule(self, rule_id: int) -> int:
        """把某规则所有 firing 状态一次性置 resolved（规则被禁用时用），返回影响行数。

        为什么不发恢复通知：规则没了（被禁用）就不再谈「恢复」，发一条「已恢复」只会
        让人以为故障自己好了。删除规则走 FK CASCADE 直接删状态行，同理不发。
        """
        cursor = db.execute(
            "UPDATE alert_state SET state='resolved', resolved_at=?, updated_at=?"
            " WHERE rule_id=? AND state='firing'",
            (int(time.time()), int(time.time()), int(rule_id)),
        )
        return int(cursor)

    def reset_rule(self, rule_id: int) -> int:
        """手动归零某规则的全部状态（现场处理完故障、不想等下一 tick 时用）。

        `notify_fail_count` 一起归零：手动归零的语义就是「这一轮从头开始」，
        留着上次的失败数会让看板一直挂着一条「通知失败过 N 次」的历史。
        """
        cursor = db.execute(
            "UPDATE alert_state SET state='normal', first_fired_at=NULL, last_fired_at=NULL,"
            " last_notified_at=NULL, resolved_at=NULL, fire_count=0, suppressed_count=0,"
            " notify_fail_count=0, ack_status='UNACK', ack_by='', ack_at='', ack_note='',"
            " updated_at=? WHERE rule_id=?",
            (int(time.time()), int(rule_id)),
        )
        return int(cursor)

    def evaluate_once(self, now: int | None = None) -> list[AlertMessage]:
        """同步跑一次评估并返回消息（不发送，供用例与运维接口用）。"""
        return self._evaluate_all(int(now if now is not None else time.time()))


def _join_names(names: list[str], limit: int = 5) -> str:
    """把表名列表压成一行人话（超过 limit 块就省略，避免通知正文上千字）。"""
    head: list[str] = names[:limit]
    text: str = "、".join(head)
    if len(names) > limit:
        text += f" 等 {len(names)} 块"
    return text


alert_engine: AlertEngine = AlertEngine()


__all__ = [
    "AlertEngine",
    "AlertMessage",
    "ChannelTemplate",
    "DingtalkTemplate",
    "Notifier",
    "RULE_COLLECT_FAIL",
    "RULE_DEVICE_OFFLINE",
    "RULE_POWER_ANOMALY",
    "RULE_SETTLE_MISSING",
    "RULE_TYPE_LABELS",
    "RESULT_FAILED",
    "RESULT_SENT",
    "RESULT_SKIPPED",
    "STATE_FIRING",
    "STATE_NORMAL",
    "STATE_RESOLVED",
    "WecomTemplate",
    "alert_engine",
    "build_notifier",
]
