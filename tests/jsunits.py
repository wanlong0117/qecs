"""看板跨层守卫的 Python 适配层：唯一入口是 `tests/js/dashboard_units.cjs`。

这一层只做三件事：找 node、调引擎、把 JSON 交回来。**不做断言，也不复刻任何逻辑**——
一旦这里有第二份实现，「一份机器、两个消费者」就退化回两份守卫各自漂移。

两个消费者：
  · `tests/test_v020_units_qa.py`（QA 独立判据）
  · `tests/test_v020_units.py`（实现者判据，原先用文本切片，应改为调本模块）

node 缺失时 `require_node()` 走 `pytest.skip`，不是 fail：
CI 某条腿没装 node 是常态，而「因为没装 node 所以整批红」会让下一个人
直接把这条守卫删掉——守卫的寿命以第一次误报为限。
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
from typing import Any

HARNESS: pathlib.Path = pathlib.Path(__file__).resolve().parent / "js" / "dashboard_units.cjs"
DEFAULT_HTML: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent / "dashboard" / "index.html"

# 允许用环境变量指定（CI/现场 node 不在 PATH 时），否则按 PATH 找。
NODE: str | None = os.environ.get("EMS_NODE") or shutil.which("node")

TIMEOUT_SEC: int = 60

# 同一个 html 在同一次 pytest 会话里只跑一次引擎：6 个场景一次全出，
# 免得每个用例各起一个 node 进程。
_CACHE: dict[tuple[str, float, str], dict[str, Any]] = {}


def require_node() -> None:
    """node 不可用则 skip（不是 fail）。"""
    if not NODE:
        import pytest

        pytest.skip("未找到 node，跳过看板跨层守卫（不是失败：CI 某条腿没装 node 属常态）")
    if not HARNESS.exists():
        import pytest

        pytest.skip(f"缺 harness: {HARNESS}")


def _run(html: pathlib.Path, args: list[str], cache_key: str) -> dict[str, Any]:
    """调引擎并解析 JSON。node 在但引擎报错 → 真失败，不吞。"""
    require_node()
    html = pathlib.Path(html)
    key = (str(html), html.stat().st_mtime, cache_key)
    if key in _CACHE:
        return _CACHE[key]

    completed = subprocess.run(
        [str(NODE), str(HARNESS), str(html), *args],
        capture_output=True, text=True, timeout=TIMEOUT_SEC,
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"看板 harness 执行失败（rc={completed.returncode}）\n"
            f"  stdout: {completed.stdout.strip()[:800]}\n"
            f"  stderr: {completed.stderr.strip()[:800]}"
        )
    payload = json.loads(completed.stdout)
    _CACHE[key] = payload
    return payload


def run_units(html: pathlib.Path | None = None) -> dict[str, Any]:
    """跑 6 组单位场景，返回 `{"scenarios": {...}, "probes": {...}}`。

    scenarios 的键：single_kwh / empty / mixed_kwh_m3 / mixed_no_kwh /
                    dirty_orphan_plus_kwh / water_only_m3
    每个场景：kpiEnergy / kpiCost / subEnergy / subShown / line / bars / notices

    probes：unitsOfDirty / unitsOfMixed（前端单位集合，未抽出 unitsOf() 时为 None）、
            placeholderNaZh / placeholderNaEn、fmtKwh1000000 / fmtYuan100
    """
    return _run(html or DEFAULT_HTML, ["--units"], "units")


def run_daystart(date_text: str, boundary: int, html: pathlib.Path | None = None) -> dict[str, Any]:
    """直调前端 `dayStart(date_text)`，返回 `{"boundary": h, "dates": [{text, midnightUtc, frontend}]}`。"""
    return _run(
        html or DEFAULT_HTML,
        ["--daystart", date_text, "--boundary", str(int(boundary))],
        f"daystart:{date_text}:{boundary}",
    )


def run_unitset(rows: list[dict[str, Any]], html: pathlib.Path | None = None) -> list[str]:
    """把任意行集**原样**透传给看板真身 `unitsOf()`，返回它算出来的列表。

    纯透传：本函数不筛选、不排序、不填默认值——一填就是第二份实现。
    行的形状与后端 `ReportService.build()` 的输出一致（`unit` 可为 `None` 或缺键）。
    """
    payload: str = json.dumps(rows, ensure_ascii=False, sort_keys=True)
    return _run(html or DEFAULT_HTML, ["--unitset", payload], f"unitset:{payload}")


def run_refresh(html: pathlib.Path | None = None) -> dict[str, Any]:
    """走一遍刷新链路，返回**行为**观测值（不是源码文本）。

    两次观测：
      · `manual`：调真实 `bind()` 接线后**点一次刷新按钮**（桩子按浏览器语义派发
        click），让 `api` 抛错，看这一轮有没有走到 `toast`。
        ——静默分支没走到 toast 就是"点刷新没反应"。
      · `auto`：让 `api` 连续抛错，连调 6 次 `autoRefreshTick()`，看每轮有没有发起
        请求、第几轮停表、停表后还有没有排定时器。

    字段见 `tests/js/dashboard_units.cjs` 的 `refreshDriver()`，本层不解读、不加工。
    """
    return _run(html or DEFAULT_HTML, ["--refresh"], "refresh")


def run_link(
    devices: list[dict[str, Any]],
    lang: str = "zh",
    drop_key: str | None = None,
    html: pathlib.Path | None = None,
) -> dict[str, Any]:
    """喂一组设备给真身 `loadDeviceLink()`，取汇总行文案与每个圆点的标签文本。

    返回 `{"summary", "labels", "hintHidden", "lang"}`。

    `drop_key` 模拟「i18n 少一个键」（`delete I18N[lang][key]`），是验兜底是否可达的
    唯一办法；`lang` 用来把"i18n 命中"与"回退到后端 label"分开——**在 zh 下这两者
    同值**（`I18N.zh.link_manual` 与 `link.py LABELS["manual"]` 都是「人工录入」），
    所以要证明 i18n 真的生效必须用 `en`。
    """
    payload: str = json.dumps(devices, ensure_ascii=False, sort_keys=True)
    args: list[str] = ["--link", payload, "--lang", lang]
    if drop_key:
        args += ["--drop", drop_key]
    return _run(html or DEFAULT_HTML, args, f"link:{payload}:{lang}:{drop_key or ''}")


def clear_cache() -> None:
    _CACHE.clear()
