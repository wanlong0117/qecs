"""v0.2.0 批次 1 · 日志落盘（约定 D：单一真源）。

覆盖的关键契约：
  1. `LOG_TO_FILE=1` 只挂文件 handler，stdout **一个字都不写**（否则 WinSW 那份是重复的）；
  2. 目录不可写必须回落 stdout，且不能抛异常（日志不能把服务搞挂）；
  3. 文件名按天 `ems-YYYYMMDD.log`，同日超限转 `.1.log`，保留份数按 (日期, 序号) 从旧到新删；
  4. 落盘模式必须**同时接管 `uvicorn` / `uvicorn.error`**（启动行与启动失败 traceback 只在
     那一份文件里），但 `uvicorn.access` 默认**不接管**（秒级轮询会刷满轮转、掩埋真错误），
     仅 `EMS_LOG_ACCESS=1` 时接管；无论开关如何都必须 `propagate=False`，否则 access
     record 会经父 logger `uvicorn` 绕进文件。
"""
from __future__ import annotations

import json
import logging
import pathlib

import pytest

import db
import logging_config
from logging_config import DailySizeRotatingFileHandler


@pytest.fixture
def clean_logging():
    """还原 `ems` 与 uvicorn 三条 logger 的 handler/级别，避免用例之间互相污染。"""
    logger = logging.getLogger("ems")
    saved_handlers = list(logger.handlers)
    saved_configured = logging_config._CONFIGURED
    saved_reason = logging_config._FALLBACK_REASON
    saved_takeover = logging_config._UVICORN_TAKEOVER
    saved_uvicorn = {
        name: (list(logging.getLogger(name).handlers), logging.getLogger(name).level,
               logging.getLogger(name).propagate)
        for name in logging_config._UVICORN_LOGGERS_FOR_RESET
    }
    logger.handlers = []
    logging_config._CONFIGURED = False
    logging_config._FALLBACK_REASON = ""
    logging_config._UVICORN_TAKEOVER = False
    try:
        yield logger
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.handlers = saved_handlers
        logging_config._CONFIGURED = saved_configured
        logging_config._FALLBACK_REASON = saved_reason
        logging_config._UVICORN_TAKEOVER = saved_takeover
        for name, (handlers, level, propagate) in saved_uvicorn.items():
            third = logging.getLogger(name)
            third.handlers = handlers
            third.setLevel(level)
            third.propagate = propagate


def _record(message: str = "hello") -> logging.LogRecord:
    return logging.LogRecord("ems.test", logging.INFO, __file__, 1, message, (), None)


def test_stream_only_when_file_logging_disabled(clean_logging, tmp_path, capsys):
    """to_file=False：只有一个 StreamHandler，stdout 有输出，目录一个文件都不建。"""
    logging_config.setup_logging(to_file=False, log_dir=tmp_path)
    handlers = clean_logging.handlers
    assert len(handlers) == 1
    assert type(handlers[0]) is logging.StreamHandler
    assert logging_config.log_file_active() is False
    assert logging_config.log_file_fallback_reason() == ""

    clean_logging.info("控制台可见")
    assert "控制台可见" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []


def test_file_only_when_file_logging_enabled(clean_logging, tmp_path, capsys):
    """to_file=True：只有一个文件 handler，stdout 无输出（单一真源的验收点）。"""
    logging_config.setup_logging(to_file=True, log_dir=tmp_path)
    handlers = clean_logging.handlers
    assert len(handlers) == 1
    assert isinstance(handlers[0], DailySizeRotatingFileHandler)
    assert not any(type(h) is logging.StreamHandler for h in handlers)
    assert logging_config.log_file_active() is True

    clean_logging.info("只写文件")
    handlers[0].flush()
    assert capsys.readouterr().out == ""

    log_file = tmp_path / f"ems-{handlers[0].current_day}.log"
    assert log_file.is_file()
    payload = json.loads(log_file.read_text(encoding="utf-8").strip())
    assert payload["message"] == "只写文件"
    assert payload["logger"] == "ems"
    assert payload["level"] == "INFO"
    assert payload["ts"]


def test_setup_logging_is_idempotent(clean_logging, tmp_path):
    """重复调用不再叠加 handler（uvicorn reload 与多次 import 都不该翻倍写）。"""
    logging_config.setup_logging(to_file=True, log_dir=tmp_path)
    logging_config.setup_logging(to_file=True, log_dir=tmp_path)
    assert len(clean_logging.handlers) == 1


def test_fallback_to_stdout_when_dir_not_writable(clean_logging, tmp_path, capsys):
    """目录不可写 → 回落 stdout，记录原因，绝不抛异常。"""
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("我是文件不是目录", encoding="utf-8")
    logging_config.setup_logging(to_file=True, log_dir=blocker / "logs")

    handlers = clean_logging.handlers
    assert len(handlers) == 1
    assert type(handlers[0]) is logging.StreamHandler
    assert logging_config.log_file_active() is False
    reason = logging_config.log_file_fallback_reason()
    assert reason, "回落必须留下原因，供 lifespan 写 LOG_FILE_FALLBACK 事件"
    assert "Error" in reason

    clean_logging.info("回落也要能看")
    assert "回落也要能看" in capsys.readouterr().out


def test_daily_filename_rotates_on_date_change(clean_logging, tmp_path, monkeypatch):
    """跨天自动换新文件，旧文件原地保留（按天命名，而不是 rename）。"""
    monkeypatch.setattr(logging_config, "_today", lambda: "20260101")
    handler = DailySizeRotatingFileHandler(tmp_path, max_bytes=1024 * 1024, keep=14)
    handler.emit(_record("第一天"))
    assert (tmp_path / "ems-20260101.log").is_file()

    monkeypatch.setattr(logging_config, "_today", lambda: "20260102")
    handler.emit(_record("第二天"))
    handler.close()

    assert (tmp_path / "ems-20260102.log").is_file()
    day_one = (tmp_path / "ems-20260101.log").read_text(encoding="utf-8")
    assert "第一天" in day_one and "第二天" not in day_one
    day_two = (tmp_path / "ems-20260102.log").read_text(encoding="utf-8")
    assert "第二天" in day_two


def test_same_day_size_limit_rolls_with_sequence_suffix(clean_logging, tmp_path, monkeypatch):
    """同日写满上限 → 序号递增（ems-YYYYMMDD.1.log），不覆盖已写内容。"""
    monkeypatch.setattr(logging_config, "_today", lambda: "20260101")
    handler = DailySizeRotatingFileHandler(tmp_path, max_bytes=200, keep=14)
    try:
        for index in range(20):
            handler.emit(_record(f"第 {index} 条，故意写长一点凑字节数" + "x" * 40))
    finally:
        handler.close()

    files = sorted(path.name for path in tmp_path.glob("ems-*.log"))
    assert files[0] == "ems-20260101.1.log"
    assert "ems-20260101.log" in files
    assert len(files) >= 2
    for path in tmp_path.glob("ems-20260101*.log"):
        assert path.stat().st_size <= 400, f"{path.name} 超过上限仍在写"


def test_keep_limit_prunes_oldest_files(clean_logging, tmp_path, monkeypatch):
    """保留份数按 (日期, 序号) 升序裁掉最旧的，只留最新 keep 份。"""
    monkeypatch.setattr(logging_config, "_today", lambda: "20260111")
    for day in range(1, 11):
        (tmp_path / f"ems-202601{day:02d}.log").write_text(f"day {day}", encoding="utf-8")
    (tmp_path / "unrelated.txt").write_text("别动我", encoding="utf-8")

    handler = DailySizeRotatingFileHandler(tmp_path, max_bytes=1024 * 1024, keep=3)
    handler.close()

    kept = sorted(path.name for path in tmp_path.glob("ems-*.log"))
    assert kept == ["ems-20260109.log", "ems-20260110.log", "ems-20260111.log"]
    assert (tmp_path / "unrelated.txt").is_file(), "裁剪不得误删非日志文件"


def test_prune_never_deletes_the_file_being_written(clean_logging, tmp_path):
    """keep=1 时当前文件必须保得住：宁可多留一份，也不删正在写的文件。"""
    (tmp_path / "ems-20000101.log").write_text("很久以前", encoding="utf-8")
    handler = DailySizeRotatingFileHandler(tmp_path, max_bytes=1024 * 1024, keep=1)
    current = handler.baseFilename
    handler.emit(_record("必须写进当前文件"))
    handler.close()

    assert (tmp_path / logging_config.os.path.basename(current)).is_file()
    content = (tmp_path / logging_config.os.path.basename(current)).read_text(encoding="utf-8")
    assert "必须写进当前文件" in content
    assert not (tmp_path / "ems-20000101.log").exists(), "最旧的旧文件应被裁掉"


def test_emit_swallows_rotation_errors(clean_logging, tmp_path, monkeypatch):
    """轮转内部异常不能让调用方看到（写日志失败 ≠ 业务失败）。"""
    handler = DailySizeRotatingFileHandler(tmp_path, max_bytes=1024 * 1024, keep=14)

    def boom() -> None:
        raise OSError("磁盘满了")

    monkeypatch.setattr(handler, "_roll_if_needed", boom)
    handler.emit(_record("轮转失败也要写完"))  # 不抛异常即为通过
    handler.flush()
    path = tmp_path / f"ems-{handler.current_day}.log"
    assert "轮转失败也要写完" in path.read_text(encoding="utf-8")
    handler.close()


def test_resume_appends_to_todays_file_instead_of_creating_new_one(clean_logging, tmp_path, monkeypatch):
    """服务重启后应续写当天文件，而不是每重启一次多一个序号文件。"""
    monkeypatch.setattr(logging_config, "_today", lambda: "20260101")
    first = DailySizeRotatingFileHandler(tmp_path, max_bytes=1024 * 1024, keep=14)
    first.emit(_record("重启前"))
    first.close()

    second = DailySizeRotatingFileHandler(tmp_path, max_bytes=1024 * 1024, keep=14)
    assert second.current_seq == 0
    second.emit(_record("重启后"))
    second.close()

    content = (tmp_path / "ems-20260101.log").read_text(encoding="utf-8")
    assert "重启前" in content and "重启后" in content
    assert not (tmp_path / "ems-20260101.1.log").exists()


def test_formatter_keeps_business_fields_and_exception():
    """格式化契约不变：业务字段进 payload，异常栈进 exc（现场靠它定位故障）。"""
    formatter = logging_config.JsonFormatter()
    try:
        raise RuntimeError("采集线程炸了")
    except RuntimeError:
        import sys

        exc_info = sys.exc_info()
        record = logging.LogRecord(
            "ems.collector", logging.ERROR, __file__, 1, "读取失败 device=%s", (3,), exc_info
        )
        record.code = "READ_FAIL"
        record.device_id = 3
        record.payload = {"nested": 1}
    payload = json.loads(formatter.format(record))
    assert payload["message"] == "读取失败 device=3"
    assert payload["level"] == "ERROR"
    assert payload["code"] == "READ_FAIL"
    assert payload["device_id"] == 3
    assert "采集线程炸了" in payload["exc"]
    # 非基本类型转成字符串，保证单行 JSON 永远可解析
    assert payload["payload"] == "{'nested': 1}"


def test_handler_exposes_log_dir(tmp_path):
    """handler 暴露日志目录，供运维脚本与部署文档对齐（不靠猜路径）。"""
    handler = DailySizeRotatingFileHandler(tmp_path, max_bytes=1024 * 1024, keep=14)
    try:
        assert handler.log_dir == tmp_path
        assert handler.current_seq == 0
    finally:
        handler.close()


def test_size_probe_failure_never_rotates_or_raises(clean_logging, tmp_path, monkeypatch):
    """取文件大小失败（stat 报错）时按 0 处理：宁可少轮转一次，也不抛异常。"""

    def boom(path):
        raise OSError("stat 失败")

    handler = DailySizeRotatingFileHandler(tmp_path, max_bytes=1024 * 1024, keep=14)
    monkeypatch.setattr(logging_config.os, "stat", boom)
    assert handler._current_size() == 0
    handler.emit(_record("stat 失败也要写"))  # 不抛
    handler.close()


def test_prune_protects_current_file_on_clock_rollback(clean_logging, tmp_path, monkeypatch):
    """系统时钟回拨产生「未来文件」时，正在写的当前文件仍受保护（不删当前）。"""
    monkeypatch.setattr(logging_config, "_today", lambda: "20260101")
    (tmp_path / "ems-20260102.log").write_text("时钟回拨前写的", encoding="utf-8")
    handler = DailySizeRotatingFileHandler(tmp_path, max_bytes=1024 * 1024, keep=1)
    handler.emit(_record("当前文件"))
    handler.close()
    assert (tmp_path / "ems-20260101.log").is_file(), "正在写的文件必须保住"
    assert "当前文件" in (tmp_path / "ems-20260101.log").read_text(encoding="utf-8")


def test_lifespan_records_log_file_fallback_event(clean_logging, isolated_db, monkeypatch):
    """回落原因由 lifespan 在 init_db() 之后落库（import 期不能写 event_log）。"""
    import main

    monkeypatch.setattr(main, "log_file_fallback_reason", lambda: "PermissionError: 拒绝访问")
    main._log_destination()
    row = db.query_one("SELECT * FROM event_log WHERE code='LOG_FILE_FALLBACK' ORDER BY id DESC")
    assert row is not None and row["level"] == "warn"
    assert "PermissionError" in str(row["message"])


def test_lifespan_is_silent_when_logging_to_stdout(clean_logging, isolated_db, monkeypatch):
    """默认（未落盘）时既不写回落事件也不打 info，避免每次启动多一条噪声审计。"""
    import main

    monkeypatch.setattr(main, "log_file_fallback_reason", lambda: "")
    monkeypatch.setattr(main, "log_file_active", lambda: False)
    main._log_destination()
    assert db.query_one("SELECT * FROM event_log WHERE code='LOG_FILE_FALLBACK'") is None


# ---------------------------------------------------------------------------
# uvicorn 自己的日志：服务模式下 stdout 不再被 WinSW 重定向，必须一并接到文件 handler
# ---------------------------------------------------------------------------
def test_file_mode_takes_over_uvicorn_loggers(clean_logging, tmp_path, capsys):
    """LOG_TO_FILE=1：`uvicorn` / `uvicorn.error` 指向同一个文件 handler，且 stdout 无输出。

    漏掉这一步的后果是 QA 实测出来的：「Application startup failed」的 traceback 全丢，
    而 WinSW 已经 mode=none、没人接 stdout。
    """
    logging_config.setup_logging(to_file=True, log_dir=tmp_path)
    handler = clean_logging.handlers[0]
    assert logging_config.uvicorn_log_takeover() is True

    for name in ("uvicorn", "uvicorn.error"):
        third = logging.getLogger(name)
        assert third.handlers == [handler], f"{name} 没有接管到文件 handler"
        assert third.propagate is False, f"{name} 会把同一条记录再往 root 送一遍"
        assert third.level == logging.INFO, (
            f"{name} 没有设级别时会从 root 继承 WARNING，INFO 的启动行被静默丢弃"
        )

    # 四条 logger 必须共用**同一个 handler 对象**：两套 handler 各自轮转会在同一秒里
    # 抢同一个文件名、互相踩（本次修复回归的正是这种「看起来接管了」的假象）。
    ems_handler = logging.getLogger("ems").handlers[0]
    assert id(ems_handler) == id(handler)
    assert id(logging.getLogger("uvicorn.error").handlers[0]) == id(handler)

    logging.getLogger("uvicorn.error").error("Application startup failed. Exiting.")
    handler.flush()
    assert capsys.readouterr().out == "", "落盘模式不得再写 stdout"

    lines = [
        json.loads(line)
        for line in (tmp_path / f"ems-{handler.current_day}.log").read_text(encoding="utf-8").splitlines()
    ]
    messages = {item["logger"]: item["message"] for item in lines}
    assert messages["uvicorn.error"] == "Application startup failed. Exiting."
    for item in lines:
        assert isinstance(item["ts"], str) and "color_message" not in item


def test_access_log_is_not_taken_over_by_default(clean_logging, tmp_path, capsys):
    """access log 默认**不落盘**：秒级轮询会把 10MB × 14 份刷满、掩埋真正的错误。

    但同时必须 `propagate=False`——`uvicorn.access` 的父 logger 就是已接管的 `uvicorn`，
    留 True 的话 record 会直接上浮进文件，开关形同虚设（子进程用例抓到的就是这个）。
    """
    logging_config.setup_logging(to_file=True, log_dir=tmp_path)
    handler = clean_logging.handlers[0]
    access_logger = logging.getLogger("uvicorn.access")
    assert access_logger.handlers == [], "默认不该给 access 挂文件 handler"
    assert access_logger.propagate is False, (
        "propagate=True 会让 access record 经父 logger `uvicorn` 落进文件，默认关闭等于白关"
    )

    access_logger.info('127.0.0.1:9999 - "GET /api/daily HTTP/1.1" 200')
    handler.flush()
    assert capsys.readouterr().out == "", "默认关闭时也不该落到 stdout"
    path = tmp_path / f"ems-{handler.current_day}.log"
    content = path.read_text(encoding="utf-8") if path.exists() else ""
    assert "GET /api/daily" not in content, "access 行不该出现在日志文件里"


def test_access_log_taken_over_when_explicitly_enabled(clean_logging, tmp_path, capsys, monkeypatch):
    """`EMS_LOG_ACCESS=1`（settings.LOG_ACCESS）时 access 才接管到同一个 handler。"""
    monkeypatch.setattr(logging_config._settings, "LOG_ACCESS", True)
    logging_config.setup_logging(to_file=True, log_dir=tmp_path)
    handler = clean_logging.handlers[0]
    access_logger = logging.getLogger("uvicorn.access")
    assert access_logger.handlers == [handler]
    assert access_logger.propagate is False
    assert access_logger.level == logging.INFO

    access_logger.info('127.0.0.1:9999 - "GET /healthz HTTP/1.1" 200')
    handler.flush()
    assert capsys.readouterr().out == "", "落盘模式仍不得写 stdout"
    lines = [
        json.loads(line)
        for line in (tmp_path / f"ems-{handler.current_day}.log").read_text(encoding="utf-8").splitlines()
    ]
    assert any(item["logger"] == "uvicorn.access" and "GET /healthz" in item["message"] for item in lines)


def test_stdout_mode_keeps_uvicorn_native_handlers(clean_logging, tmp_path):
    """LOG_TO_FILE=0：不接管 uvicorn，开发者控制台格式与 v0.1.10 一致。"""
    logging_config.setup_logging(to_file=False, log_dir=tmp_path)
    assert logging_config.uvicorn_log_takeover() is False
    ems_handler = logging.getLogger("ems").handlers[0]
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        assert ems_handler not in logging.getLogger(name).handlers, f"{name} 不该被接管"


def test_color_message_is_dropped_from_json():
    """uvicorn 附带的 ANSI 颜色版 message 不进 JSON（否则 grep 结果里全是转义序列）。"""
    formatter = logging_config.JsonFormatter()
    record = logging.LogRecord("uvicorn.error", logging.INFO, __file__, 1, "Started server process [1]", (), None)
    record.color_message = "Started server process [\x1b[36m%d\x1b[0m]"
    payload = json.loads(formatter.format(record))
    assert "color_message" not in payload
    assert payload["message"] == "Started server process [1]"


def test_uvicorn_run_passes_log_config_none_when_taken_over():
    """入口必须把 log_config 传成「接管时 None」——uvicorn 启动的 dictConfig 会覆盖接管。

    这条是静态守卫：真实后果是「代码看起来接管了、运行时被 uvicorn 重置回 stdout」，
    只有服务模式下才暴露，且表现是「日志里什么都没有」，极难联想。
    """
    import ast

    source = (pathlib.Path(__file__).parent.parent / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "run"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "uvicorn"
    ]
    assert len(calls) == 1, "main.py 应当只有一处 uvicorn.run"
    keywords = {keyword.arg: keyword.value for keyword in calls[0].keywords}
    assert "log_config" in keywords, "必须显式传 log_config，否则落盘模式下接管会被 dictConfig 覆盖"
    value = keywords["log_config"]
    assert isinstance(value, ast.IfExp), "log_config 必须是条件表达式（接管 -> None）"
    assert isinstance(value.body, ast.Constant) and value.body.value is None
