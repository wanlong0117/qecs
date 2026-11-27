"""全局测试夹具：每个测试使用独立的临时 SQLite 文件，不污染工程目录。"""
from __future__ import annotations

import pathlib
import sys
import tempfile

import pytest

import auth
import db
from collector import collector

import artifact_guard

ROOT: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent

_GUARD_BEFORE: dict[str, tuple[bool, int, int, str]] = {}


def pytest_configure(config: pytest.Config) -> None:
    """给每次运行一个**全新且唯一**的 basetemp。

    为什么需要它（实测，不是推测）：在同一个 `TMPDIR` 里连续跑全量，
    **第 3 次开始必然 111 passed / 450 errors**，报错全是

        FileExistsError: [Errno 17] EEXIST: mkdir '.../pytest-of-root'

    根因不是测试有问题，是 pytest 拿 `getpass.getuser()` 拼 basetemp 目录名，而本机
    `LOGNAME=root`、`USER=liubangqiang` 不一致：主进程认成 `pytest-of-root`，
    子进程（`test_uvicorn_logs` 那类起 `main.py` 的）认成 `pytest-of-unknown`。
    一次运行会在同一 TMPDIR 下造出**两个**用户目录，下一次运行的 numbered-dir /
    `pytest-current` 符号链接状态就与它对不上，`mkdir` 撞 EEXIST。

    **危险之处在于它长得像 450 条测试同时坏了。** 谁碰上都会去查代码，
    而真正该做的是换个临时目录。这正是我们反复误判「偶发失败」的典型形态：
    失败信号真实存在，但指向了完全错误的方向。

    显式指定 basetemp 等于绕开「运行身份必须稳定」这个没人声明过的前提。
    """
    if config.option.basetemp is None:
        config.option.basetemp = pathlib.Path(tempfile.mkdtemp(prefix="ems-pytest-"))


def _reset_module_state() -> None:
    """清掉跨用例残留的进程内状态。

    · 事件日志节流：同 (code, ref_id) 60 秒内只落一条，若不清，相邻用例
      断言「本次写入了 READ_FAIL / COLLECTOR_REVIVE」会莫名其妙查不到。
    · 采集器复活退避：device_id 在不同用例间重复，残留的 hold 会让新任务不重建。
    """
    db._log_throttle_at.clear()
    db._log_suppressed.clear()
    collector.tasks.clear()
    collector._revive_hold.clear()
    collector._revive_delay.clear()


# ---------------------------------------------------------------------------
# 仓库根产物泄漏守卫（默认关闭，EMS_TEST_ARTIFACT_GUARD=1 才启用）
# ---------------------------------------------------------------------------
# 为什么用 session 钩子而不是 teardown 里的 fixture：session 级 fixture 抛错会显示成
# `ERROR`，而所有人扫结果时先看 `FAILED` 那一栏。钩子里自己打一行红字 + 置 exitstatus，
# 才真的看得见。默认关闭与其它三条约束见 `tests/artifact_guard.py` 的模块 docstring。
def pytest_sessionstart(session: pytest.Session) -> None:
    """记录跑之前的仓库根状态（仅当守卫启用）。"""
    if not artifact_guard.enabled():
        return
    _GUARD_BEFORE.clear()
    _GUARD_BEFORE.update(artifact_guard.snapshot(ROOT))


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """跑完再拍一次，有变化就报成失败（仅当守卫启用）。"""
    if not _GUARD_BEFORE:
        return
    changes: list[str] = artifact_guard.describe(
        _GUARD_BEFORE, artifact_guard.snapshot(ROOT)
    )
    _GUARD_BEFORE.clear()
    if not changes:
        return
    text: str = artifact_guard.message(changes)
    reporter = session.config.pluginmanager.getplugin("terminalreporter")
    if reporter is not None:
        reporter.write_sep("=", "FAILED: 测试污染了仓库根", red=True)
        reporter.write_line(text, red=True)
    else:
        # 只在没有 terminalreporter（非终端运行）时兜底打到 stderr。
        # 两者都打会让同一行出现两次，读的人会以为泄漏了两份。
        print(text, file=sys.stderr)
    # 已有失败时不要把退出码"降级"，只保证"本来是绿的"变成红的
    if int(session.exitstatus or 0) == 0:
        session.exitstatus = 1


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    """把 db/auth 的运行时路径重定向到 pytest 临时目录，并重置内存会话。"""
    if db._conn is not None:
        db._conn.close()
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "energy.db")
    monkeypatch.setattr(db, "_conn", None)
    monkeypatch.setattr(auth, "CONFIG_PATH", tmp_path / "config.json")
    auth._sessions.clear()
    _reset_module_state()
    db.init_db()
    yield tmp_path
    if db._conn is not None:
        db._conn.close()
    db._conn = None
    auth._sessions.clear()
    _reset_module_state()


@pytest.fixture
def ready_db(isolated_db):
    """已投运实例：默认密码已改过，业务接口不再被强制改密拦截。

    「默认密码状态下业务接口一律 403」由 test_password.py 单独覆盖，
    其余用例测的是业务逻辑，应运行在已完成首次改密的状态下。
    """
    config = auth.load_config()
    config["password_changed"] = True
    auth.save_config(config)
    return isolated_db
