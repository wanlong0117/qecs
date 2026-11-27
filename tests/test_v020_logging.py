"""v0.2.0 批次 1 · 日志落盘（约定 D：单一真源）。

覆盖的关键契约：
  1. `LOG_TO_FILE=1` 只挂文件 handler，stdout **一个字都不写**（否则 WinSW 那份是重复的）；
  2. 目录不可写必须回落 stdout，且不能抛异常（日志不能把服务搞挂）；
  3. 文件名按天 `ems-YYYYMMDD.log`，同日超限转 `.1.log`，保留份数按 (日期, 序号) 从旧到新删。
"""
from __future__ import annotations

import json
import logging

import pytest

import logging_config
from logging_config import DailySizeRotatingFileHandler


@pytest.fixture
def clean_logging():
    """还原 `ems` logger 的 handler 与模块状态，避免用例之间互相污染。"""
    logger = logging.getLogger("ems")
    saved_handlers = list(logger.handlers)
    saved_configured = logging_config._CONFIGURED
    saved_reason = logging_config._FALLBACK_REASON
    logger.handlers = []
    logging_config._CONFIGURED = False
    logging_config._FALLBACK_REASON = ""
    try:
        yield logger
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.handlers = saved_handlers
        logging_config._CONFIGURED = saved_configured
        logging_config._FALLBACK_REASON = saved_reason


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
