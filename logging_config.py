"""结构化日志：应用日志输出单行 JSON，便于工控机日志采集与 grep。

v0.2.0（约定 D：日志单一真源）
--------------------------------
· `LOG_TO_FILE=1`：只挂一个「按天 + 按大小」轮转的文件 handler
  （`logs/ems-YYYYMMDD.log`），**不再挂 stdout**。否则同一份日志会落两遍
  （应用一份 + WinSW 一份），排障时无法判断哪份是完整的。
· 落盘模式会一并接管 `uvicorn` / `uvicorn.error`：否则服务模式下（WinSW 已
  `<log mode="none"/>`）`Application startup failed` 的 traceback 谁都接不到，
  现场「服务起不来、日志零线索」。`uvicorn.access` **默认不接管**（秒级轮询会把
  10MB × 14 份刷满、掩埋真正的错误），排查接口调用时设 `EMS_LOG_ACCESS=1`。
· `LOG_TO_FILE=0`（默认）：只挂 stdout，与 v0.1.10 行为完全一致（源码/桌面裸跑）。
· 目录不可写 / 磁盘满 / Program Files 权限不足：**回落 stdout**，绝不让日志把服务搞挂。
  回落原因存模块级 `_FALLBACK_REASON`，由 `main.lifespan` 在 `db.init_db()` 之后补一条
  `LOG_FILE_FALLBACK` 事件——`setup_logging()` 在 import 期执行，那时 `event_log`
  表可能还不存在，不能在这里写库。

必须显式使用 `%` 风格参数或预先拼好 message，不要传 dict，否则 json 序列化失败。
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import settings as _settings

_RESERVED: set[str] = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__)
_EXTRA_KEYS: tuple[str, ...] = ("event", "code", "device_id", "point_id", "meter_id", "day_start")
# 已知的噪声字段：uvicorn 会给每条记录附一份带 ANSI 转义的颜色版 message，
# 落进 JSON 就是 "\u001b[36m...\u001b[0m"，不影响语义但污染 grep 结果，直接丢掉。
_DROP_KEYS: frozenset[str] = frozenset({"color_message"})
_CONFIGURED: bool = False
# 文件日志初始化失败的原因（"OSError: ..."）；空串表示当前没有回落
_FALLBACK_REASON: str = ""
# 是否已接管 uvicorn 的 logger（决定 main.py 要不要给 uvicorn.run 传 log_config=None）
_UVICORN_TAKEOVER: bool = False
# 「必接管」组：启动行、`Application startup failed` 与请求异常栈都走这两条，缺一条现场就没线索。
_UVICORN_REQUIRED: tuple[str, ...] = ("uvicorn", "uvicorn.error")
# 「按需接管」组：access log 默认不落盘（见 _take_over_uvicorn 的说明）。
_UVICORN_OPTIONAL: tuple[str, ...] = ("uvicorn.access",)
# ⚠️ 仅供用例「复原现场」使用（清 handler / 快照 level 与 propagate），
# **实现禁止拿它做接管决策**——它含按需接管的 `uvicorn.access`，拿它遍历就会让 access
# 无条件接管、`EMS_LOG_ACCESS` 形同虚设（0.2.0 就是这么踩的，而且单测全绿）。
# 实现侧只读 `_UVICORN_REQUIRED` 与 `_UVICORN_OPTIONAL`。
_UVICORN_LOGGERS_FOR_RESET: tuple[str, ...] = _UVICORN_REQUIRED + _UVICORN_OPTIONAL

# 日志文件名：ems-YYYYMMDD.log（当天第 1 份）、ems-YYYYMMDD.N.log（同一天的第 N+1 份）
_FILE_RE: re.Pattern[str] = re.compile(r"^ems-(\d{8})(?:\.(\d+))?\.log$")
# 单文件上限的下限：给单元测试留出可用的极小值，同时挡住 0/负数造成的每行一轮转
_MIN_MAX_BYTES: int = 64


def _today() -> str:
    """按**本地**日期取日志文件的日期段（现场看的是墙上时钟，不是 UTC）。"""
    return datetime.now().strftime("%Y%m%d")


class JsonFormatter(logging.Formatter):
    """把 LogRecord 序列化成单行 JSON；附带业务字段与异常栈。"""

    def format(self, record: logging.LogRecord) -> str:
        moment: str = datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat()
        payload: dict[str, object] = {
            "ts": moment,
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in _EXTRA_KEYS:
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        for key, value in record.__dict__.items():
            if key in _RESERVED or key in _EXTRA_KEYS or key in _DROP_KEYS:
                continue
            payload.setdefault(key, value if isinstance(value, (str, int, float, bool, type(None))) else str(value))
        return json.dumps(payload, ensure_ascii=False)


class DailySizeRotatingFileHandler(logging.FileHandler):
    """按天 + 按大小轮转：`ems-YYYYMMDD.log`，同日超限转 `ems-YYYYMMDD.1.log`。

    为什么自己写而不用标准库：`TimedRotatingFileHandler` 只按时间轮转（而且轮转后的
    文件名是 `名字.2026-11-28`，产生不出 `ems-YYYYMMDD.log` 这种命名），
    `RotatingFileHandler` 只按大小。约定 D 要的「按天 + 单文件 10MB 上限 + 保留 14 份」
    标准库没有现成组合。

    轮转策略（与常见实现有意不同：**不 rename 当前文件**）：换一个新的序号文件名继续写。
    好处是根本不存在 `os.replace` 的失败路径——Windows 上日志文件被杀软、日志查看器或
    编辑器占用时 rename 会直接抛 `PermissionError`，而「换个新文件」只依赖 create。
    安全性另由 `logging.Handler.handleError` 兜底：`emit` 内任何异常都被 logging 吞掉
    并打到 stderr，**写日志永远不会把服务搞挂**。
    """

    def __init__(
        self,
        log_dir: str | Path,
        max_bytes: int | None = None,
        keep: int | None = None,
        encoding: str = "utf-8",
    ) -> None:
        """Args:
            log_dir: 日志目录（不存在则创建；不可写会抛 OSError，由调用方回落）。
            max_bytes: 单文件上限；缺省读 `settings.LOG_MAX_BYTES`（调用时读取，
                便于用例/部署脚本在运行期调整，而不是 import 期固化）。
            keep: 保留份数；缺省读 `settings.LOG_BACKUP_COUNT`。
            encoding: 固定 utf-8（中文 message 必须可读）。
        """
        self._log_dir: Path = Path(log_dir)
        self._max_bytes: int = max(
            _MIN_MAX_BYTES, int(max_bytes if max_bytes is not None else _settings.LOG_MAX_BYTES)
        )
        self._keep: int = max(
            1, int(keep if keep is not None else _settings.LOG_BACKUP_COUNT)
        )
        # 目录不可写时这里直接抛 OSError，由 setup_logging 回落 stdout
        self._log_dir.mkdir(parents=True, exist_ok=True)
        self._day: str = _today()
        self._seq: int = self._pick_seq(self._day)
        super().__init__(self._path_for(self._day, self._seq), mode="a", encoding=encoding)
        self._prune()

    # ---------- 对外只读属性（便于运维脚本与用例断言） ----------
    @property
    def log_dir(self) -> Path:
        """日志目录。"""
        return self._log_dir

    @property
    def current_day(self) -> str:
        """当前正在写的日期段 `YYYYMMDD`。"""
        return self._day

    @property
    def current_seq(self) -> int:
        """当前文件序号（0 = 当天第一份）。"""
        return self._seq

    # ---------- 内部实现 ----------
    @staticmethod
    def _name_for(day: str, seq: int) -> str:
        """文件命名规则：序号 0 不带后缀，与「按天命名」的直觉一致。"""
        return f"ems-{day}.log" if seq == 0 else f"ems-{day}.{seq}.log"

    def _path_for(self, day: str, seq: int) -> Path:
        return self._log_dir / self._name_for(day, seq)

    def _list_files(self) -> list[tuple[str, int, Path]]:
        """列出目录内的日志文件并按 (日期, 序号) 升序返回；最旧的在前。"""
        result: list[tuple[str, int, Path]] = []
        try:
            entries = sorted(self._log_dir.glob("ems-*.log"))
        except OSError:  # 目录被删/不可读：当作没有历史文件，不影响写当前文件
            return result
        for path in entries:
            match = _FILE_RE.match(path.name)
            if match is None:
                continue
            result.append((match.group(1), int(match.group(2) or 0), path))
        result.sort(key=lambda item: (item[0], item[1]))
        return result

    def _pick_seq(self, day: str) -> int:
        """启动时挑一个「还没写满」的序号：优先续写当天最后一份，写满则开新的。"""
        seqs: list[int] = [seq for file_day, seq, _path in self._list_files() if file_day == day]
        seq: int = max(seqs) if seqs else 0
        while True:
            path: Path = self._path_for(day, seq)
            try:
                size: int = path.stat().st_size
            except OSError:
                return seq  # 文件不存在 -> 就用这个序号新建
            if size < self._max_bytes:
                return seq
            seq += 1

    def _current_size(self) -> int:
        """当前文件字节数；取不到时返回 0（宁可少轮转一次，也不要抛异常）。"""
        try:
            return int(os.stat(self.baseFilename).st_size)
        except (OSError, ValueError):
            return 0

    def _close_stream(self) -> None:
        """只关底层 stream，不调用 `close()`：`Handler.close()` 会把自己从内部表里摘掉，
        而轮转后这个 handler 还要继续用。"""
        stream = self.stream
        self.stream = None
        if stream is None:
            return
        try:
            stream.flush()
            stream.close()
        except (OSError, ValueError):
            pass

    def _roll(self, day: str, seq: int) -> None:
        """切换到 (day, seq) 对应的文件：关旧 stream -> 找空闲序号 -> 重开 -> 裁剪。"""
        self._close_stream()
        self._day = day
        while self._path_for(day, seq).exists():
            seq += 1
        self._seq = seq
        self.baseFilename = os.path.abspath(str(self._path_for(day, seq)))
        self.stream = self._open()
        self._prune()

    def _roll_if_needed(self) -> None:
        """跨天或写满就轮转；两者都成立时按天优先（避免同一天多出一个空文件）。"""
        today: str = _today()
        if today != self._day:
            self._roll(today, 0)
            return
        if self._current_size() >= self._max_bytes:
            self._roll(today, self._seq + 1)

    def _prune(self) -> None:
        """按 (日期, 序号) 升序删除最旧的，直到文件数 <= keep；绝不删正在写的文件。"""
        files = self._list_files()
        excess: int = len(files) - self._keep
        if excess <= 0:
            return
        current: str = os.path.abspath(self.baseFilename)
        for _day, _seq, path in files:
            if excess <= 0:
                break
            if os.path.abspath(str(path)) == current:
                continue
            try:
                path.unlink()
            except OSError:
                continue  # 被占用就下次再说，删不掉旧文件不影响写新文件
            excess -= 1

    def emit(self, record: logging.LogRecord) -> None:
        """写日志前先判断是否需要轮转；轮转失败只留痕，绝不向上抛。"""
        try:
            self._roll_if_needed()
        except Exception:  # noqa: BLE001 - 日志组件必须吞掉一切，不能把业务搞挂
            self.handleError(record)
        super().emit(record)


def _build_handler(
    stream: object | None,
    to_file: bool,
    log_dir: str | Path | None,
) -> tuple[logging.Handler, str]:
    """按配置造 handler，返回 (handler, 回落原因)。原因非空表示已回落 stdout。"""
    if not to_file:
        return logging.StreamHandler(stream or sys.stdout), ""  # type: ignore[arg-type]
    target: Path = Path(log_dir) if log_dir is not None else _settings.LOG_DIR
    try:
        handler = DailySizeRotatingFileHandler(
            target,
            max_bytes=_settings.LOG_MAX_BYTES,
            keep=_settings.LOG_BACKUP_COUNT,
        )
    except (OSError, ValueError) as exc:
        # 目录不可写、磁盘满、Windows 上 Program Files 权限不足都走这里
        reason: str = f"{type(exc).__name__}: {exc}"
        sys.stderr.write(f"[ems] 日志文件不可写，已回落 stdout：{reason}\n")
        return logging.StreamHandler(stream or sys.stdout), reason  # type: ignore[arg-type]
    return handler, ""


def _take_over_uvicorn(
    handler: logging.Handler,
    level: int,
    access: bool | None = None,
) -> None:
    """把 uvicorn 自己的 logger 接到同一个 handler 上（access log 需显式开启）。

    为什么必须接管：`setup_logging()` 只管 `ems` logger，`uvicorn` / `uvicorn.error` 仍走
    uvicorn 自带的 stdout/stderr handler。而服务模式下 XML 已经 `<log mode="none"/>`
    （不再重定向 stdout），那些输出**没有任何人落盘**，最要命的是
    `Application startup failed` 的 traceback 走 `uvicorn.error`——服务装成 Windows 服务后
    如果起不来，现场零线索，只剩 Windows 事件日志里一个退出码（WinSW 只兜住退出码与
    解释器级崩溃，Python 层异常文本它拿不到）。

    Args:
        handler: `ems` 正在用的 handler，直接复用同一个对象。
        level: 要显式设到这些 logger 上的级别。
        access: 是否接管 `uvicorn.access`；缺省读 `settings.LOG_ACCESS`。

    分组策略：
      · `uvicorn` / `uvicorn.error`：**无条件**接管（启动行、启动失败 traceback、
        未捕获异常栈全在这里，丢一行现场就瞎）。
      · `uvicorn.access`：默认**不接管**。大屏/组态/看板是秒级轮询，一天约 8.6 万条
        access 行，10MB × 14 份的轮转会在一天内被刷满，把真正的错误挤出去——那时文件里
        全是 `GET /api/daily 200`，找一条 traceback 要翻十几个文件。需要排查「谁在调接口」
        时显式设 `EMS_LOG_ACCESS=1` 再复现。

    `propagate=False` 是**三条都必须设**的，不是保险措施：
    `logging.getLogger("uvicorn.error").parent` 就是 `uvicorn`（按名字层级嵌套），
    `uvicorn.access` 同理。只要留一条 `propagate=True`，它就会经父 logger 再走一遍
    **同一个** handler，同一 record 落盘两次（实测：只给 `uvicorn` 设 False、
    `uvicorn.error` 留 True，一句 `uvicorn.error.info(...)` 就写两行）。双写不报错、
    只是每行出现两次——排障时极易误判成「请求打了两遍」。默认不接管 access 时更隐蔽：
    access 自己没 handler、`propagate=True`，于是 record 直接上浮到已接管的 `uvicorn`
    父 logger 落进文件——开关形同虚设（这个坑是被子进程用例抓出来的）。

    另一个必须做的动作是 `setLevel(level)`：uvicorn 跳过 dictConfig 后没人给这些 logger
    设级别，有效级别会从 root 继承到 WARNING，INFO 的启动行会被静默丢弃
    （实测：只换 handler 不设级别，日志文件里一条 uvicorn 行都不会有）。

    同一个 handler 对象挂到多个 logger 上是安全的（Handler 自带锁），也是必须的：
    两套 handler 各自轮转会在同一秒里抢同一个文件名、互相踩。用例断言 `id()` 相同。
    """
    want_access: bool = bool(_settings.LOG_ACCESS) if access is None else bool(access)
    for name in _UVICORN_REQUIRED:
        third = logging.getLogger(name)
        third.handlers = [handler]
        third.setLevel(level)
        third.propagate = False
    access_logger = logging.getLogger("uvicorn.access")
    if want_access:
        access_logger.handlers = [handler]
    # 不接管时**不动** access 自己的 handler（留 uvicorn 原配，它写 stdout，
    # 服务模式下没人重定向 stdout，等于不落盘——这是有意的取舍），但 propagate 必须关，
    # 否则 record 会经父 logger `uvicorn` 绕回同一个 handler，开关白设。
    access_logger.setLevel(level)
    access_logger.propagate = False


def setup_logging(
    level: int = logging.INFO,
    stream: object | None = None,
    to_file: bool | None = None,
    log_dir: str | Path | None = None,
) -> None:
    """幂等配置 `ems` logger：要么只写文件，要么只写 stdout（单一真源）。

    Args:
        level: 日志级别。
        stream: stdout handler 使用的流（缺省 `sys.stdout`，测试可注入）。
        to_file: 是否落文件；缺省读 `settings.LOG_TO_FILE`（用例可显式注入，
            避免 monkeypatch 模块常量）。
        log_dir: 日志目录；缺省 `settings.LOG_DIR`。
    """
    global _CONFIGURED, _FALLBACK_REASON, _UVICORN_TAKEOVER
    logger = logging.getLogger("ems")
    want_file: bool = bool(_settings.LOG_TO_FILE) if to_file is None else bool(to_file)
    if _CONFIGURED:
        logger.setLevel(level)
        return
    handler, reason = _build_handler(stream, want_file, log_dir)
    _FALLBACK_REASON = reason
    handler.setFormatter(JsonFormatter())
    logger.handlers = [handler]
    logger.setLevel(level)
    logger.propagate = False
    # 只在「要落文件」时接管 uvicorn：默认（未落盘）仍留给 uvicorn 自己的配置，
    # 开发者在控制台看到的格式与 v0.1.10 完全一致（access log 也照常打在控制台）。
    # 注意：一旦接管，main.py 必须给 uvicorn.run 传 log_config=None——uvicorn 启动时
    # 会执行 dictConfig，用它自己的 handler 覆盖这里的接管（实测确认），接管等于白做。
    #
    # 这里跟的是 `want_file`（配置意图），**不是** `log_file_active()`（实际结果）。
    # 也就是说「日志目录不可写 → 回落 stdout」时接管照样发生，只是 handler 换成了指向
    # stdout 的 StreamHandler。这样降级后四条 logger 仍共用一个 handler，单一真源仍成立，
    # 也不会出现「文件写不了，uvicorn 的行却各写各的」两套输出。
    # 代价要说清：**这条回落路径下，服务模式里 uvicorn 的行照样看不见**——
    # 接管只是把它们统一到一个 handler，stdout 在 WinSW mode=none 之后没人重定向，
    # 统一到 stdout 等于统一到虚空。别把「接管」误读成「看得见」，真正的兜底是
    # `_FALLBACK_REASON` 落库的 LOG_FILE_FALLBACK 事件。
    _UVICORN_TAKEOVER = want_file
    if want_file:
        _take_over_uvicorn(handler, level)
    _CONFIGURED = True


def uvicorn_log_takeover() -> bool:
    """是否已接管 uvicorn 的 logger（决定 uvicorn.run 的 log_config 传什么）。"""
    return _UVICORN_TAKEOVER


def log_file_fallback_reason() -> str:
    """文件日志初始化失败的原因；空串表示没有发生回落。"""
    return _FALLBACK_REASON


def log_file_active() -> bool:
    """当前是否真的在写文件（未启用或已回落时为 False）。"""
    handlers = logging.getLogger("ems").handlers
    return bool(handlers) and isinstance(handlers[0], DailySizeRotatingFileHandler)


def log_dir_hint() -> str:
    """日志目录提示串，供启动日志使用。"""
    return str(_settings.LOG_DIR)


def get_logger(name: str = "ems") -> logging.Logger:
    """取业务 logger（自动确保已配置）。"""
    if not _CONFIGURED:
        setup_logging()
    return logging.getLogger(name if name == "ems" or name.startswith("ems.") else f"ems.{name}")


__all__ = [
    "DailySizeRotatingFileHandler",
    "JsonFormatter",
    "get_logger",
    "log_dir_hint",
    "log_file_active",
    "log_file_fallback_reason",
    "setup_logging",
    "uvicorn_log_takeover",
]
