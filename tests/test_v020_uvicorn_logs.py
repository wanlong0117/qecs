"""v0.2.0 批次 1 · 服务模式下 uvicorn 日志必须落进同一个文件（子进程级验收）。

单测能证明「handler 挂上了」，但证明不了「真起服务时它是这副样子」。这里的每条用例
都**真起子进程**跑 `main.py` 的 `__main__`（用 runpy 走到 uvicorn.run 那一行），因为
最危险的回归恰恰只在真启动时暴露：

· `uvicorn.run()` 启动时执行 `dictConfig`，会把 setup_logging 的接管整个盖掉；
· 跳过 dictConfig 后不设 level，INFO 全被 WARNING 门槛吃掉。

这两种情况的共同点是「单元测试全绿、服务模式下日志里什么都没有」，只能靠子进程抓。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT: Path = Path(__file__).resolve().parent.parent
BOOT_TIMEOUT_SEC: float = 25.0


def _free_port() -> int:
    """占一个空闲端口号再释放（uvicorn 随后绑不上别人抢走的概率极低）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _child_preamble(tmp_path: Path) -> str:
    """子进程代码前缀：把仓库根塞进 `sys.path`，并把可写数据钉到 `tmp_path`。

    三件事，缺一件就漏：

    1. `sys.path.insert(0, ROOT)`：我们把子进程的 `cwd` 设成 tmp_path 了（防止任何
       相对路径写到仓库根），此时 `python -c` 的 `sys.path[0]` 也跟着变成 tmp_path，
       `import db` 会失败——所以必须显式补回仓库根。
    2. `auth.CONFIG_PATH`：**这一条是真正的修复，不是防御**。`settings.app_dir()` 是
       `Path(settings.__file__).parent`，**只认 `__file__`，与 cwd 和环境变量都无关**。
       所以父进程里 `isolated_db` monkeypatch 的 `auth.CONFIG_PATH` 对子进程完全无效，
       子进程首次 `load_config()` 会在仓库根写一个 `config.json`。只改 cwd 拦不住它
       （`app_dir()` 根本不看 cwd），设环境变量也拦不住（没有这个变量）。
    3. `db.DB_PATH` 由各调用点自己改写（原有逻辑），这里不动。

    这个泄漏之所以长期没被发现，是因为 `config.json` 在 `.gitignore` 里：
    `git status --short` 干净，只有 `git status --short --ignored` 才露出 `!! config.json`。
    守卫见 `tests/artifact_guard.py`（`EMS_TEST_ARTIFACT_GUARD=1` 启用）。
    """
    return (
        "import pathlib, sys\n"
        f"sys.path.insert(0, r'{ROOT}')\n"
        "import auth\n"
        f"auth.CONFIG_PATH = pathlib.Path(r'{tmp_path / 'config.json'}')\n"
    )


def _run_main(
    tmp_path: Path,
    *,
    db_path: Path,
    extra_env: dict[str, str] | None = None,
    timeout: float = 60.0,
) -> tuple[subprocess.CompletedProcess[str], Path]:
    """以 `__main__` 身份跑真实的 main.py，日志写到 tmp_path/logs。

    用 `runpy.run_path(..., run_name="__main__")` 而不是 `python main.py`：这样能在
    **同进程内先改写 `db.DB_PATH`**，让子进程既不碰仓库里那份 energy.db，也仍然完整
    走到 `if __name__ == "__main__": uvicorn.run(...)`（log_config 的判断就在那里，
    换成自写的 uvicorn.run 调用就测不到它了）。
    """
    log_dir: Path = tmp_path / "logs"
    code = _child_preamble(tmp_path) + (
        "import pathlib, runpy\n"
        "import db\n"
        f"db.DB_PATH = pathlib.Path(r'{db_path}')\n"
        f"runpy.run_path(r'{ROOT / 'main.py'}', run_name='__main__')\n"
    )
    env: dict[str, str] = {
        **os.environ,
        "EMS_LOG_TO_FILE": "1",
        "EMS_LOG_DIR": str(log_dir),
        "EMS_HOST": "127.0.0.1",
        "EMS_PORT": str(_free_port()),
        **(extra_env or {}),
    }
    env.pop("EMS_LOG_ACCESS", None)
    if extra_env and "EMS_LOG_ACCESS" in extra_env:
        env["EMS_LOG_ACCESS"] = extra_env["EMS_LOG_ACCESS"]
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return completed, log_dir


def _assert_no_ansi_leak(log_dir: Path) -> None:
    """断言落盘的**每一行**既没有 ANSI 转义，也没有 `color_message` 键。

    为什么必须从 uvicorn 侧验：uvicorn 会给 record 附一份带颜色的 `color_message`
    （`extra={"color_message": ...}`），而 `ColourizedFormatter.formatMessage()` 是在
    `copy(record)` 之后才替换 `msg` —— 只改副本，原记录上那个键一直都在。
    `_RESERVED` 里没有它（由全新 `LogRecord().__dict__` 生成），所以 `_DROP_KEYS` 是
    **唯一**的拦截点：将来 uvicorn 把 key 改名（例如 `styled_message`），`_DROP_KEYS`
    会静默失效、文件里出现 `\\u001b[`，而只测 `ems` logger 的用例仍然全绿。
    """
    for path in sorted(log_dir.glob("ems-*.log")):
        for raw in path.read_text(encoding="utf-8").splitlines():
            assert "\x1b" not in raw, f"日志里出现 ANSI 转义（_DROP_KEYS 失效？）：{raw[:200]!r}"
            assert "color_message" not in json.loads(raw), (
                f"color_message 漏进了 JSON：{raw[:200]!r}"
            )


def _log_lines(log_dir: Path) -> list[dict]:
    """把当天日志文件按行解析成 JSON（文件不存在时返回空）。"""
    files = sorted(log_dir.glob("ems-*.log"))
    if not files:
        return []
    lines: list[dict] = []
    for path in files:
        for raw in path.read_text(encoding="utf-8").splitlines():
            if raw.strip():
                lines.append(json.loads(raw))
    return lines


def test_startup_failure_traceback_lands_in_our_log_file(tmp_path: Path) -> None:
    """启动失败（DB 目录不可写）时，`Application startup failed` 与异常栈必须进文件。

    这是 lead 点名的场景：端口被占、磁盘满、配置坏——任何一种让服务起不来的原因，
    只要落到 uvicorn.error，就必须出现在 logs/ems-*.log 里，否则现场零线索
    （WinSW `<log mode="none"/>` 之后 stdout 没有任何人接）。
    """
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("我是文件，不是目录", encoding="utf-8")

    completed, log_dir = _run_main(tmp_path, db_path=blocker / "energy.db")

    assert completed.returncode != 0, "启动必须失败（DB 目录不可写）"
    records = _log_lines(log_dir)
    messages = [item["message"] for item in records]
    joined = "\n".join(messages)
    assert any("Application startup failed" in message for message in messages), (
        f"日志里没有启动失败文本，实际内容：{joined!r}"
    )
    # 光有 summary 没用，现场要的是那一行异常本身
    assert "FileExistsError" in joined or "NotADirectoryError" in joined, (
        f"异常类型没进日志，实际内容：{joined!r}"
    )
    # 异常栈必须真的落盘。uvicorn 是把 `traceback.format_exc()` 的结果当**正文**写进
    # `logger.error(...)` 的（不是 `exc_info=`），所以栈在 message 里而不是 exc 字段；
    # 我们自己的业务代码走 `logger.exception` 才落在 exc 字段。两处都认，断言的是
    # 「现场能看见栈」这件事本身，不去绑死 uvicorn 的内部实现细节。
    tracebacks = [item["message"] for item in records if "Traceback (most recent call last)" in item["message"]]
    tracebacks += [str(item["exc"]) for item in records if "Traceback" in str(item.get("exc", ""))]
    assert tracebacks, f"异常栈没有落盘，实际内容：{joined!r}"

    # uvicorn.error 的行确实进了**我们的**文件（不是它自己的 stdout），
    # 且落盘模式下 stdout/stderr 一个字都没有 —— 单一真源。
    loggers = {item["logger"] for item in records}
    assert "uvicorn.error" in loggers
    assert completed.stdout == "", f"落盘模式下 stdout 不该有内容：{completed.stdout!r}"
    assert completed.stderr == "", f"落盘模式下 stderr 不该有内容：{completed.stderr!r}"


def test_access_log_is_off_by_default(tmp_path: Path) -> None:
    """EMS_LOG_ACCESS 未设：真发一个请求，文件里**不能**出现 access 行。"""
    port: int = _free_port()
    code = _child_preamble(tmp_path) + (
        "import pathlib, runpy\n"
        "import db\n"
        f"db.DB_PATH = pathlib.Path(r'{tmp_path / 'energy.db'}')\n"
        f"runpy.run_path(r'{ROOT / 'main.py'}', run_name='__main__')\n"
    )
    log_dir: Path = tmp_path / "logs"
    env: dict[str, str] = {
        **os.environ,
        "EMS_LOG_TO_FILE": "1",
        "EMS_LOG_DIR": str(log_dir),
        "EMS_HOST": "127.0.0.1",
        "EMS_PORT": str(port),
    }
    env.pop("EMS_LOG_ACCESS", None)
    process = subprocess.Popen(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline: float = time.time() + BOOT_TIMEOUT_SEC
        ready: bool = False
        while time.time() < deadline and process.poll() is None:
            try:
                if httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=1.0).status_code == 200:
                    ready = True
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        assert ready, "服务没起来，用例无法验证 access log 开关"

        # 再打一次，确保 access 记录产生（若有的话）
        httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=2.0)
        time.sleep(0.3)
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:  # pragma: no cover - 极端情况兜底
            process.kill()

    lines = _log_lines(log_dir)
    loggers = {item["logger"] for item in lines}
    assert "uvicorn.error" in loggers, "启动行必须落盘"
    assert "uvicorn.access" not in loggers, (
        "EMS_LOG_ACCESS 未开启时 access log 不该落盘（秒级轮询会把日志刷满）"
    )
    # 默认关闭时 uvicorn.error 的行照样进文件，同样不能带 ANSI
    _assert_no_ansi_leak(log_dir)


def test_access_log_written_when_env_enabled(tmp_path: Path) -> None:
    """EMS_LOG_ACCESS=1：同一个请求必须能在文件里查到。"""
    port: int = _free_port()
    code = _child_preamble(tmp_path) + (
        "import pathlib, runpy\n"
        "import db\n"
        f"db.DB_PATH = pathlib.Path(r'{tmp_path / 'energy.db'}')\n"
        f"runpy.run_path(r'{ROOT / 'main.py'}', run_name='__main__')\n"
    )
    log_dir: Path = tmp_path / "logs"
    env: dict[str, str] = {
        **os.environ,
        "EMS_LOG_TO_FILE": "1",
        "EMS_LOG_ACCESS": "1",
        "EMS_LOG_DIR": str(log_dir),
        "EMS_HOST": "127.0.0.1",
        "EMS_PORT": str(port),
    }
    process = subprocess.Popen(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline: float = time.time() + BOOT_TIMEOUT_SEC
        ready: bool = False
        while time.time() < deadline and process.poll() is None:
            try:
                if httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=1.0).status_code == 200:
                    ready = True
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        assert ready, "服务没起来，用例无法验证 access log 开关"
        httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=2.0)
        time.sleep(0.3)
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:  # pragma: no cover
            process.kill()

    lines = _log_lines(log_dir)
    access = [item for item in lines if item["logger"] == "uvicorn.access"]
    assert access, "EMS_LOG_ACCESS=1 时 access log 必须落盘"
    assert any("GET /healthz" in item["message"] for item in access), access

    # ANSI 转义与 color_message 的行为级守卫（必须从 uvicorn 侧进来验，理由见 helper）。
    _assert_no_ansi_leak(log_dir)
