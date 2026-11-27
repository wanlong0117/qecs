"""仓库根「产物泄漏」守卫：跑前跑后比对，变了就报出来。

为什么需要它：`tests/test_v020_uvicorn_logs.py` 真起子进程跑 `main.py`，而可写数据目录
由 `settings.app_dir()` 决定——那是 `Path(settings.__file__).parent`，也就是**仓库根**，
**与 cwd 和环境变量都无关**。父进程里 `isolated_db` monkeypatch 的 `auth.CONFIG_PATH`
对子进程无效，于是子进程首次 `load_config()` 会在仓库根写一个 `config.json`。

最要命的不是这个文件，是它**看不见**：`*.db` / `config.json` 都在 `.gitignore` 里，
`git status --short` 干净，只有 `--ignored` 才露出来。**gitignored 的东西最容易漏，
因为它本来就是为了不被看见才被忽略的。**

三条设计约束（都是被踩过之后才定下来的）：

1. **默认关闭**，`EMS_TEST_ARTIFACT_GUARD=1` 才启用。
   我们**真的在同一个仓库里并发跑 pytest**（`.pytest_tmp` 那次 `OSError: Errno 5` 就是
   两个 agent 互相 `rm -rf`）。session 级"跑前跑后比对"在并发下会把对方进程写的文件
   算到你头上——**制造出一类我们最不想要的假红**。守卫的默认值应该在不确定时保持安静，
   因为它唯一的产出是"怀疑"。
2. **快照比 `(exists, size, mtime_ns, sha256[:8])`**。只比 mtime 漏"同秒改写"，
   只比存在性漏"被追加写"，只比 size 漏"同尺寸改写"。
3. **失败信息自己拼**，不指望 teardown 的 `ERROR` 被看见——所有人都会先看 `FAILED` 那一栏。
"""
from __future__ import annotations

import hashlib
import os
import pathlib

# 仓库根上"不该出现"的产物。`logs` 是目录，单独处理。
#
# 本清单只列**我们自己会写出来**的数据产物（`config.json` / `energy.db` / `logs`），
# 不列工具自己的缓存（`.pytest_cache/`、`__pycache__/`）。判据是「这东西**是不是数据的
# 落点**」，不是「是不是多出来的文件」。
#
# 为什么这条区分值得写下来：把工具缓存也算脏，**第一次误报**就会有人加豁免名单；加了
# 豁免名单，下一步就是往里塞业务产物——豁免名单是守卫开始腐烂的第一站。
# 误报是守卫的杀手，这条我们早就定过（见 docstring 约束 1）。
ARTIFACTS: tuple[str, ...] = ("config.json", "energy.db", "logs")

ENV_FLAG: str = "EMS_TEST_ARTIFACT_GUARD"

# 单项快照：(是否存在, 字节数, mtime_ns, sha256 前 8 位)。目录用 (存在, 文件数, 总字节, "")。
Snapshot = dict[str, tuple[bool, int, int, str]]


def enabled() -> bool:
    """守卫是否启用。默认关——并发跑时会误报，见模块 docstring 约束 1。"""
    return os.environ.get(ENV_FLAG) == "1"


def sha8(path: pathlib.Path) -> str:
    """文件内容摘要前 8 位（同尺寸改写只有它抓得住）。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()[:8]


def snapshot(root: pathlib.Path) -> Snapshot:
    """记录仓库根上每个产物的状态。不存在的项也要记，否则"新增"看不出来。"""
    result: Snapshot = {}
    for name in ARTIFACTS:
        path = root / name
        if not path.exists():
            result[name] = (False, 0, 0, "")
            continue
        if path.is_dir():
            files = [item for item in path.rglob("*") if item.is_file()]
            result[name] = (
                True,
                len(files),
                sum(item.stat().st_size for item in files),
                "",
            )
            continue
        stat = path.stat()
        result[name] = (True, stat.st_size, stat.st_mtime_ns, sha8(path))
    return result


def describe(before: Snapshot, after: Snapshot) -> list[str]:
    """列出变化项，人话描述。没有变化返回空列表。"""
    changes: list[str] = []
    for name in ARTIFACTS:
        old = before.get(name)
        new = after.get(name)
        if old is None or new is None or old == new:
            continue
        if not old[0] and new[0]:
            if name == "logs":
                changes.append(f"{name}/ (新增, {new[1]} 个文件, {new[2]}B)")
            else:
                changes.append(f"{name} ({new[1]}B, 新增)")
            continue
        if old[0] and not new[0]:
            changes.append(f"{name} (被删除)")
            continue
        if name == "logs":
            changes.append(
                f"{name}/ (变更: {old[1]}→{new[1]} 个文件, {old[2]}B→{new[2]}B)"
            )
            continue
        detail: str = f"变更: {old[1]}B→{new[1]}B"
        if old[1] == new[1] and old[3] != new[3]:
            detail += f", 内容 {old[3]}→{new[3]}"
        elif old[1] == new[1]:
            detail += ", 仅 mtime 变化"
        changes.append(f"{name} ({detail})")
    return changes


def message(changes: list[str]) -> str:
    """一行到底的失败信息，直接抄进 issue 就能定位。"""
    return (
        "仓库根出现新增/变更产物: "
        + ", ".join(changes)
        + " —— 测试把可写数据写到仓库根了。检查子进程是否显式重定向 "
        "`db.DB_PATH` 与 `auth.CONFIG_PATH`（`settings.app_dir()` 只认 __file__，"
        "改 cwd 或设环境变量都拦不住）。"
    )
