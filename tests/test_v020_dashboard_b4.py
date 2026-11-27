"""v0.2.0 批次 4 · 看板（`dashboard/index.html`）的守卫。

看板是**单页应用**：`pytest` 一行 JS 都不执行，所以"全套绿 + 看板坏"能同时成立。
`node --check` 也不够——它只查语法。实测过：给 `switchTab()` 加两行调用根本不存在的
函数，`node --check` 照样 PASS（那是运行时错，不是语法错）。这类错误上线后的表现是
"登录成功、除看板外每个页签点得动但内容全空"，看着像后端 403，比白屏更难查。

所以这一批的守卫分七类，各堵一个盲区：

  1. **裸调用必须已声明**（`test_function_bodies_only_call_declared_names`）：
     堵"引用了不存在的函数"。只扫指定函数的函数体，不做全文启发式——全文扫会把
     `"Energy Today (kWh)"` 这类字符串里的括号当成调用，误报一次就会被人删掉这条守卫，
     **而一条会误报的守卫，寿命到它第一次误报为止。**
  2. **跨层一致**（`test_day_start_matches_backend_day_floor`）：`dayStart()` 与后端
     `settings.day_floor` 必须同构。-1 天的偏差在默认日切点下完全不可见。
  3. **口径不漏**（链路汇总 / 标签兜底）与 **i18n 齐**。
  4. **事件处理器不许是裸函数引用**（`test_no_bare_event_handler_references`）。
  5. **自动刷新三层结构**（`test_dashboard_ui_never_binds_internal_loader` 静态 +
     `test_manual_refresh_is_not_silent` / `test_autorefresh_stops_after_three_consecutive_failures` /
     `test_manual_recovery_restarts_the_clock` 行为）。这一类的**行为断言不是可选项**：
     静默化与停表都是链路上的缺陷，按文本断言只能证明"代码里写着这句话"。
  6. **桩子忠实度**（`test_harness_stub_dispatches_click_like_a_browser`）：
     它守的不是产品代码，是上面几条守卫**能生效的前提**。

**三台机器，三个职责，各只有一份实现**（这条是批次 4 中途吃过亏才定下来的）：
  · `tests/jssource.py`：按文本取出源码（剥注释 / 取函数体 / 取 i18n 键）
  · `tests/jsunits.py`：把源码跑起来拿 JSON（笨适配层，不做判断）
  · 本文件：**只放断言**。不自己起 node、不自己抠函数

本文件只做静态与跨层断言，不启动浏览器：真实的渲染回归由 QA 的端到端清单覆盖。
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import shutil
import subprocess

import pytest

import jsunits
import jssource
import settings

ROOT: pathlib.Path = jssource.ROOT


# ---------------------------------------------------------------------------
# 1 · 裸调用必须已声明
# ---------------------------------------------------------------------------
# 关键字不是函数；内置构造器/全局不是本文件声明的函数。
_JS_KEYWORDS: frozenset[str] = frozenset({
    "if", "for", "while", "switch", "catch", "return", "typeof", "function",
    "async", "await", "new", "delete", "void", "in", "of", "else", "do",
    "throw", "yield", "case", "instanceof", "try", "finally",
})
_JS_GLOBALS: frozenset[str] = frozenset({
    "Set", "Map", "WeakMap", "WeakSet", "Array", "Object", "Number", "String",
    "Boolean", "Date", "JSON", "Math", "Promise", "RegExp", "Error", "Symbol",
    "parseInt", "parseFloat", "isNaN", "isFinite", "encodeURIComponent",
    "decodeURIComponent", "setTimeout", "clearTimeout", "setInterval",
    "clearInterval", "fetch", "alert", "confirm", "prompt", "queueMicrotask",
    "requestAnimationFrame", "cancelAnimationFrame", "structuredClone",
})
# 前面不是 `.`（否则是方法调用）、不是标识符字符（否则是某个名字的后半截）
_BARE_CALL = re.compile(r"(?:^|[^.\w$])([A-Za-z_$][\w$]*)\s*\(")


def _bare_calls(body: str) -> set[str]:
    """函数体里的**裸调用**名单（排除方法调用、关键字、`new X(` 构造）。"""
    without_new: str = re.sub(r"\bnew\s+[A-Za-z_$][\w$]*\s*\(", " new ", body)
    return set(_BARE_CALL.findall(without_new)) - _JS_KEYWORDS - _JS_GLOBALS


def _declared_names(source: str) -> set[str]:
    """文件里声明过的函数名与 `const/let/var` 名字。"""
    names: set[str] = set(re.findall(r"function\s+([A-Za-z_$][\w$]*)", source))
    names |= set(re.findall(r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)", source))
    return names


@pytest.mark.parametrize(
    "signature",
    [
        "function switchTab(name) {",
        # 只写到函数名：这条守卫验的是"函数体里调用的名字都声明过"，
        # 把参数表一起写死会让它在"改了参数"时红——那是另一件事。
        "async function loadDashboard",
        "function dayStart(dateText) {",
        "async function loadDeviceLink() {",
    ],
)
def test_function_bodies_only_call_declared_names(signature: str) -> None:
    """函数体里调用的每个裸名字，都必须在文件里声明过。

    这条守卫的存在理由是一次真实缺陷：`switchTab()` 里加了两行
    `startAutoRefresh()` / `stopAutoRefresh()`，两个函数从没写过。`node --check` 全绿、
    pytest 全绿，而登录后四个页签全部空白（`switchTab` 在 `loadConfig()` 之前就抛
    `ReferenceError`，后面的页签加载器一个都不执行）。
    """
    source: str = jssource.code_text()
    body: str = jssource.function_body(source, signature)
    missing: list[str] = sorted(_bare_calls(body) - _declared_names(source))
    assert not missing, f"{signature} 调用了文件里不存在的函数: {missing}"


# ---------------------------------------------------------------------------
# 2 · i18n 键齐
# ---------------------------------------------------------------------------
def test_every_i18n_key_used_is_defined_in_both_languages() -> None:
    """`t("x")` 用到的键，中英两套都必须有；缺键时屏幕会出现键名字面量。

    为什么不用 `^\\s*(\\w+):` 按行解析：`yes: "是", no: "否",` 一行两个键，按行解析
    只能抓到第一个——实测 `no` / `saved` 等 27 个键被误报成缺失。键集合现在由
    `jssource.i18n_keys()` 用"花括号深度 + 字符串状态"扫出来。

    **所以必须有阳性对照**：一个坏掉的解析器会返回空集合，而"用到的键 ⊆ 空集合"看起来
    像是断言写错了、很容易被顺手放宽。这里先断言一个**已知存在**的键确实被找到，
    解析器一坏就立刻红，而不是静默变成"全部通过"。
    """
    source: str = jssource.code_text()
    used: set[str] = set(re.findall(r'\bt\("([A-Za-z0-9_]+)"\)', source))
    assert used, '没扫到任何 t("...") 调用，说明正则或源码结构变了'
    for language in ("zh", "en"):
        defined: set[str] = jssource.i18n_keys(source, language)
        # 阳性对照：这两个键本轮确定存在（`unitLabel()` 与 `unit_unknown` 一起落地）
        assert "unit_unknown" in defined, f"I18N.{language} 键集合没扫到 unit_unknown，解析器坏了"
        assert len(defined) > 100, f"I18N.{language} 只扫到 {len(defined)} 个键，解析器坏了"
        missing: list[str] = sorted(used - defined)
        assert not missing, f"I18N.{language} 缺少这些键: {missing}"


# ---------------------------------------------------------------------------
# 3 · dayStart 与后端 day_floor 必须同构
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("boundary_hour", [0, 8, 22])
def test_day_start_matches_backend_day_floor(
    boundary_hour: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """同一份日期 + 同一个日切点，前端 `dayStart()` 与后端 `settings.day_floor` 必须同值。

    旧写法 `ts + b*3600` 少了「先减偏移再向下取整」，在 b=22h 时**整整差 86400 秒**：
    报表筛选窗整体偏一天，导出的数看着正常、日期全错。b=0 时两种写法都退化到 UTC 午夜，
    所以这个缺陷只在改过日切点的现场暴露——这也是它一直没被发现的原因。

    三组 boundary 一起测是刻意的：只测非默认值时，将来有人把公式改回"只在 b≠0 时特殊
    处理"也能过；三组一起才压得住"默认档也不能变"。
    """
    monkeypatch.setattr(settings, "DAY_BOUNDARY_UTC_HOUR", boundary_hour)
    date_text: str = "2026-11-27"
    utc_midnight: int = int(dt.datetime(2026, 11, 27, tzinfo=dt.timezone.utc).timestamp())
    expected: int = settings.day_floor(utc_midnight)
    payload: dict[str, object] = jsunits.run_daystart(date_text, boundary_hour)
    actual: int = int(payload["dates"][0]["frontend"])
    assert actual == expected, (
        f"日切点 {boundary_hour}h：前端 dayStart()={actual} 后端 day_floor={expected}，"
        f"相差 {actual - expected} 秒"
    )


def test_day_start_is_not_just_ts_plus_offset() -> None:
    """反向守卫：不许退回 `ts + boundary*3600`（少了减偏移与向下取整）。"""
    body: str = jssource.function_body(jssource.code_text(), "function dayStart(dateText) {")
    assert "(utcMidnight - offset) / 86400" in body, (
        "dayStart() 必须走 ((ts - b) // 86400) * 86400 + b，只加偏移会差整整一天"
    )


# ---------------------------------------------------------------------------
# 4 · 链路汇总与标签兜底
# ---------------------------------------------------------------------------
def test_link_summary_counts_every_state() -> None:
    """`linkSummary` 必须把每一个 state **真正写进汇总**，包括 `disabled` 与 `manual`。

    漏掉这两个的后果不是"显示不清"，是统计口径丢了：50 台 `protocol='manual'` + 1 台
    在线 → 汇总显示「全部在线」，而下面圆点里躺着 50 个灰点。

    断言刻意做成「计数 + 拼进 parts」两段，而不是只查 `count("manual")` 在不在：
    反向验证时只删掉 `parts.push` 那行、保留 `const manual = count("manual")`，
    只查 count 的写法**照样绿**——那种守卫是装饰。**守卫必须能抓住它自己的变异。**
    """
    body: str = jssource.function_body(jssource.code_text(), "async function loadDeviceLink() {")
    compact: str = re.sub(r"\s+", " ", body)
    # 显示名一律走 `stateLabel("<state>", backendLabel(...), true)`——汇总行与圆点
    # 共用一个入口。这里仍按 state 逐个钉，是为了让"漏掉某个 state"能指名道姓；
    # 状态集与后端 `link.LABELS` 的同步由下面第 7 节的 tripwire 负责。
    for state_name in ("offline", "never", "disabled", "manual", "demo"):
        assert f'count("{state_name}")' in compact, f"汇总没有统计 state={state_name}"
        assert (
            f'if ({state_name}) parts.push(stateLabel("{state_name}", '
            f'backendLabel("{state_name}"), true) + " " + {state_name});' in compact
        ), f"state={state_name} 计数了却没拼进汇总（用户看不到它）"
    assert (
        'const parts = [stateLabel("online", backendLabel("online"), true) + " " + count("online")];'
        in compact
    )
    # 「全部在线」的判据必须是 devices.length，不是「几个计数都为 0」——
    # 后者每加一个 state 就会悄悄失效一次，这次漏 disabled/manual 就是这么来的。
    assert 'count("online") === devices.length' in compact


def test_link_label_fallback_is_reachable() -> None:
    """`t()` 的兜底必须可到达：`t(...) || backendLabel` 是死代码（`t` 永不返回假值）。

    兜底的判定位置在**唯一入口** `stateLabel()` 里（批次 4 之后 `loadDeviceLink()`
    不再自己拼标签）。这里钉两件事：判据是"是否未命中"，且返回值真的用到了后端 label。
    """
    body: str = jssource.function_body(jssource.code_text(), "function stateLabel(")
    assert "translated !== key" in body, (
        "`t()` 未命中时返回键名（真值），所以兜底只能判 `translated !== key`；"
        "判真假（`t(key) || ...`）的右边永远不会执行"
    )
    assert "return translated" in body and "backendLabel || stateName" in body, (
        "兜底链必须是「i18n 命中 → 后端 label → 状态名」，不许中途丢掉后端权威值"
    )


def test_summary_and_dots_agree_when_a_label_key_is_missing() -> None:
    """同一屏两条渲染路径必须给出**同一个**标签：删掉 `link_manual` 后，汇总行与圆点
    都要退回后端权威值「人工录入」，谁也不许露出键名 `link_manual`。

    这是批次 3 单位口径那个病的第三例（前两例：`unitsOf()` 之前的三份实现、
    `linkSummary` 的 `count()` 与 `parts.push()`），成因一模一样：同一份数据两条渲染
    路径，改一处漏另一处。所以方子也一样——只留一个入口 `stateLabel()`。

    为什么是**行为**断言：文本断言只能证明"两处都调了 stateLabel"，证明不了
    "两处拿到同一个值"。而这个 bug 的表现恰恰是"两处各自都写着对的代码"。

    ⚠️ 这条刻意用 zh + 删键，因为只有这一组合能把两种实现分开：
      · zh 不删键 → `人工录入`（i18n 命中）
      · zh 删键   → `人工录入`（回退后端 label）——**前者也是这个值**
    所以在 zh 下"不删键"验的是巧合，零信息。要证明 i18n 真的生效必须看 `en`
    （`Manual entry` 才是命中，`人工录入` 就是回退）——见下面第二个断言。
    """
    devices: list[dict[str, object]] = [
        {"device_id": 1, "name": "A", "state": "manual", "label": "人工录入",
         "stale_sec": None, "last_error": None},
    ]
    # 1) 兜底可达：键被删掉时，汇总与圆点都必须是后端 label，且都不许出现键名
    dropped: dict[str, object] = jsunits.run_link(devices, lang="zh", drop_key="link_manual")
    assert dropped["summary"] == "在线 0 · 人工录入 1", dropped
    assert dropped["labels"] == ["人工录入"], dropped
    assert "link_manual" not in str(dropped["summary"]), (
        "汇总行露出了 i18n 键名——它没走 stateLabel()，而是裸调了 t()"
    )
    # 2) i18n 真的生效：只能用 en。zh 下"命中"与"回退"同值，验不出东西。
    english: dict[str, object] = jsunits.run_link(devices, lang="en")
    assert english["labels"] == ["Manual entry"], english
    assert english["summary"] == "Online 0 · Manual entry 1", english


def test_dashboard_has_no_external_resources() -> None:
    """零外链：工控机现场常常没有外网，任何 `https://` 都会让页面卡在加载中。"""
    text: str = jssource.dashboard_path().read_text(encoding="utf-8")
    external: list[str] = re.findall(r"https?://[^\s\"'<>]+", text)
    assert not external, f"看板不允许引用外部资源: {external[:5]}"


# ---------------------------------------------------------------------------
# 5 · 事件处理器必须是箭头/函数表达式，禁止裸函数引用
# ---------------------------------------------------------------------------
# 右侧是标识符才算命中；`= () =>` / `= (event) =>` / `= async () =>` 天然不命中。
_BARE_HANDLER = re.compile(r"\.on[a-z]+\s*=\s*[A-Za-z_$][\w$]*\s*;")


def test_declaration_block_survives_default_object_params() -> None:
    """再校准一次仪器：`declaration_block()` 必须跳过**默认参数里的花括号**。

    这不是假想的边界情况——批次 4-2 把签名改成 `loadDashboard(opts = {})` 之后，
    旧实现用 `source.index("{", start)` 定位函数体，第一个 `{` 恰好是**默认参数**
    那个空对象，于是返回的"整块"只有 `async function loadDashboard(opts = {}` 这 38 个字符。
    后果不是红得明显，而是**别的守卫变成了装饰**：
    `test_v020_units.py` 里"KPI 单单位走原表达式"那些断言，从此是在一段被截断的
    文本里找字符串——找不到就红（这次是红的），可真要有人顺手把断言放宽，
    它就会一直绿且一文不值。

    所以这条自测验三件事，缺一条就等于没验：
      1. 默认参数里的 `{}` 不能让结果提前收尾（函数体必须取全）
      2. 字符串里的 `}` 不能让配平提前结束
      3. `const X = {`（无括号）这种最普通的形态仍然正确
    """
    sample: str = "\n".join(
        [
            "async function f(opts = {}, other = {}) {",
            '  const label = "}";',
            "  if (opts.silent === true) { return 1; }",
            "  return 2;",
            "}",
            "const tail = 0;",
        ]
    )
    block: str = jssource.declaration_block(sample, "async function f(opts = {}, other = {}) {")
    assert block.rstrip().endswith("}"), f"取到的不是完整函数块: {block!r}"
    assert "return 2;" in block, "默认参数里的 {} 让配平提前收尾了 —— 只取到签名"
    assert "const tail = 0;" not in block, "配平越界，把后面的顶层语句也算进来了"

    const_block: str = jssource.declaration_block("const MAP = {\n  a: 1,\n};\nconst b = 2;", "const MAP = {")
    assert const_block == "const MAP = {\n  a: 1,\n}", f"无括号形态取错了: {const_block!r}"


def test_comment_stripper_is_calibrated() -> None:
    """先校准仪器：`jssource.strip_comments()` 自己的自测。

    本文件有多条守卫是按文本扫源码的，而**注释里写反面例子是长期存在的做法**
    （解释缺陷成因必须写）。所以"先剥注释"不是一次性补丁，是这些守卫的**永久前置条件**；
    而一个剥错了的剥注释函数比没有更糟——它的输出会被后面所有断言当成事实。

    样本里只有最后一行是真代码，其余分别验四件事：
      · `//` 行注释里的假赋值不该命中
      · `/* */` 块注释里的假赋值不该命中
      · 字符串里的 `//` 不能被当成注释吃掉
      · 正则字面量 `/[&<>"']/g` 里的那个 `'` 不能让状态机失步
        （它曾把整份文件拖进字符串态，实测残留 41 行注释没剥掉，进而把
        `async function loadDashboard` 整块当注释吞了 —— 于是"裸调用守卫"报出一个
        **并不存在**的缺失函数）

    **失步探针放在正则字面量之后**（`fake3` 那一行）是为了让这条自测真的抓得住失步：
    第一版我把探针放在前面，结果失步之后整段被当成字符串原样保留、`handler` 恰好还在，
    断言照样绿——**那条自测当时只是装饰**。变异验证（把正则分支关掉）现在会红在
    `"fake3" in stripped` 这一行上。
    """
    sample: str = "\n".join(
        [
            '// $("fake1").onclick = handler1;',
            '/* $("fake2").onclick = handler2; */',
            'const url = "// not a comment";',
            'const escaped = /[&<>"\']/g;',
            '// $("fake3").onclick = handler3;',
            '$("real").onclick = handler4;',
        ]
    )
    stripped: str = jssource.strip_comments(sample)
    found: list[str] = _BARE_HANDLER.findall(stripped)
    assert len(found) == 1, f"应只命中真代码那一行，实际命中 {found}"
    assert "handler4" in found[0]
    # 正则字面量之后的注释必须仍被剥掉：剥不掉就说明状态机在 `'` 那里失步了
    assert "fake3" not in stripped, "状态机在正则字面量处失步：它之后的注释没被剥掉"
    # 字符串与正则字面量必须原样保留（它们是代码，不是注释）
    assert '"// not a comment"' in stripped
    assert '/[&<>"\']/g' in stripped


def test_no_bare_event_handler_references() -> None:
    """`on* = 裸函数名` 一条都不许有：浏览器会把 `MouseEvent` 当第一个实参传进去。

    为什么这是缺陷而不是风格问题：现在安全，**只因为那 11 个处理器恰好零参数或零参默认值**。
    一旦 `function loadDashboard(silent = false)` 出现，`onclick = loadDashboard` 会让
    `silent` 收到一个 `MouseEvent`（真值）→ 手动点「刷新」直接走静默分支：
    **不报错、不抛异常，表现是"点刷新没反应"**。

    而且这类回归**只有测试真的派发事件时才抓得住**，光断言 `el.onclick === fn` 不行——
    那只证明"赋值了"，不证明"调用时参数对"。本仓的桩子原先是既没有 `click()` 也不派发的，
    那种情况下这整类 bug **构造性不可见**。现在 `__mkEl().click()` 已按浏览器语义把
    `{type:"click"}` 交给 `onclick`（见文件末尾的桩子忠实度守卫）。
    **桩子的忠实度就是守卫强度的上限**：桩子不派发，守卫就永远只能测到赋值。

    做成"类"而不是"改这 11 行"：文件里另外 10 处 `on*` 本来就是箭头函数，
    所以这 11 处是**偏离了文件自己的约定**。一条类级守卫能钉住约定，11 次手工替换不能。
    """
    bare: list[str] = _BARE_HANDLER.findall(jssource.code_text())
    assert not bare, (
        f"发现 {len(bare)} 处裸事件处理器引用（应包成 () => fn()）: "
        + " | ".join(item.strip() for item in bare)
    )


# ===========================================================================
# 6 · 自动刷新（批次 4-2）：三层结构的行为验收
# ===========================================================================
# 这一节的三条守卫合起来钉住一件事：**手动刷新永远不是静默的，自动刷新一定会停**。
#
# 为什么非要分成「内部实现 / 手动入口 / 自动入口」三个函数：只靠参数区分时，
# 「手动刷新被静默」的防线就是"每个调用点都记得传 silent:false"，漏一处就中；
# 而这种错不报错、不抛异常，表现只是"点刷新没反应"——最难查的那一类。
# 分成两个命名入口之后，同样的错在结构上不可能发生，再由下面第 1 条守卫把结构钉死。
def test_dashboard_ui_never_binds_internal_loader() -> None:
    """UI 只许挂手动入口 `dashRefresh`，**不许**直接挂内部实现 `loadDashboard`。

    这是三层结构的静态那一半：`bind()` 与 `switchTab()` 里只要出现内部实现名，
    "某个入口悄悄绕开手动入口"就重新成为可能，而后面那条行为断言只能覆盖"刷新按钮"
    这一条路径，覆盖不了新增的入口。

    `loadDashboard(opts = {})` 收的是**对象**，所以真发生裸引用时
    `opts` 会收到一个 MouseEvent、`opts.silent` 是 undefined、`=== true` 判假，
    行为上**恰好**落回非静默——也就是说这个错现在不会立刻表现为故障。
    正因为如此，光靠行为断言守不住它（不会红），必须有一条结构守卫。
    """
    source: str = jssource.code_text()
    bind_body: str = jssource.function_body(source, "function bind() {")
    # 阳性对照：接线本身必须在，否则下面那句「不出现 loadDashboard」是空过
    assert '$("dashRefresh").onclick = () => dashRefresh();' in bind_body, (
        "刷新按钮没有接到手动入口 dashRefresh() 上"
    )
    assert "loadDashboard" not in bind_body, (
        "bind() 里出现了内部实现 loadDashboard —— UI 必须只挂手动入口 dashRefresh()"
    )
    switch_body: str = jssource.function_body(source, "function switchTab(name) {")
    assert "dashRefresh()" in switch_body, "switchTab() 进入看板时必须走手动入口"
    assert "loadDashboard" not in switch_body, (
        "switchTab() 里出现了内部实现 loadDashboard —— 切页签也必须走手动入口"
    )


def test_manual_refresh_is_not_silent() -> None:
    """**行为**断言：点一次刷新按钮、接口失败，这一轮必须走到 `toast`。

    刻意不写成"断言 `dashRefresh` 函数体里出现 `silent: false`"：那是文本断言，
    改个变量名就红、真出 bug 却可能不红——它测的是实现细节，而缺陷长在调用链上。

    这里走的是完整链路：真实 `bind()` 接线 → 桩子按浏览器语义派发 click →
    `dashRefresh()` → `loadDashboard({silent:false})` → catch → `toast()`。
    链路任何一环被改坏（接线改成静默入口、catch 里判断写反、静默路径提前 return），
    `toastCount` 就停在 0。

    这个 bug 的形态值得单独写下来：`onclick = loadDashboard` 那种写法下，
    `silent` 会收到一个 MouseEvent（真值）→ 手动刷新走静默分支 →
    **不报错、不抛异常、不写日志**，唯一表现是"点了没反应"，而所有人的第一反应
    是"网络问题"或"后端挂了"。
    """
    payload: dict[str, object] = jsunits.run_refresh()
    manual: dict[str, object] = payload["manual"]  # type: ignore[assignment]
    assert manual["apiCalls"] > 0, (
        "点刷新后一个接口都没打 —— 接线断了，这条用例此刻没验任何东西"
    )
    assert manual["toastCount"] == 1, (
        f"手动刷新失败必须弹一次提示，实际弹了 {manual['toastCount']} 次"
        f"（toasts={manual['toasts']}）—— 0 次就是「点刷新没反应」"
    )
    toasts: list[dict[str, object]] = manual["toasts"]  # type: ignore[assignment]
    assert toasts[0]["isError"] is True, "手动刷新失败必须是错误提示，不是普通提示"
    assert manual["refreshing"] is False, (
        "请求结束后单飞锁没释放 —— 之后所有刷新都会被静默跳过"
    )


def test_autorefresh_stops_after_three_consecutive_failures() -> None:
    """连续失败 3 轮停表：第 4 轮起**不再发起请求**，且不再排定时器。

    为什么要停：一台工控机断网后，定时器会每 30 秒打一次接口打一整晚。日志里是一串
    GET，没人看得出"这台机器从昨晚 11 点起就没成功了"。停表 + 一个不刺眼的角标，
    是唯一能让人发现的办法。

    为什么不去测"失败 1 次、2 次还在刷"：那是实现细节。这里只钉两条不变量——
    **前 3 轮各发起一次、第 4 轮起一次都不发起**，中间怎么计数随便改。

    这条用例能瞬间跑完，靠的是桩子的**手动时钟**（`window.setTimeout` 返回数字句柄
    但永不触发）。用真定时器的话一轮 30 秒，用例会被加超时标 skip，守卫就废了。
    """
    payload: dict[str, object] = jsunits.run_refresh()
    auto: dict[str, object] = payload["auto"]  # type: ignore[assignment]
    per_tick: list[int] = auto["perTick"]  # type: ignore[assignment]
    assert per_tick[:3] == [1, 1, 1], (
        f"前 3 轮都必须真的发起请求，实际 {per_tick[:3]}"
        f"（0 说明自动刷新根本没跑起来——检查 visibilityState 判法）"
    )
    assert per_tick[3:] == [0, 0, 0], f"第 4 轮起必须停止发起请求，实际 {per_tick[3:]}"
    assert auto["autoStopped"] is True, "停表标记没置上，角标不会亮"
    assert auto["refreshTimer"] == 0, (
        f"停表后仍排着定时器（refreshTimer={auto['refreshTimer']}）——"
        "「停」只停了一半，下一轮还会醒过来"
    )
    assert auto["ageTimer"] == 0, "停表后「N 秒前」的重算定时器还在跑"
    assert auto["toastCount"] == 0, (
        f"自动失败弹了 {auto['toastCount']} 次提示 —— 自动刷新必须静默，"
        "弱网抖一下就弹红条，用户会去关机重启"
    )
    # 桩子里没有 visibilityState（undefined）。这条断言把「测试环境的前置条件」
    # 显式写出来：判据必须是 `!== "hidden"`，写成 `=== "visible"` 会让自动刷新
    # 在测试里永远不跑，**而这个 bug 在真浏览器里永远不出现**。
    # 哪天有人"顺手"给桩子补上 visibilityState: "visible"，这里会红，
    # 逼他重新想一遍这条用例到底在验什么。
    assert auto["visibilityState"] == "undefined", (
        f"桩子现在有 document.visibilityState={auto['visibilityState']} 了 —— "
        "本用例对 `!== \"hidden\"` 这个判法的覆盖前提已变，请重新评估"
    )


def test_manual_recovery_restarts_the_clock() -> None:
    """停表之后手动刷新成功：**必须把定时器重新排上**，不能只清标记。

    这是我自己在这个批次里新加的一条行为，加守卫的理由和别处一样：
    **没验过的代码等于没写过。** 只清 `autoStopped` 不上表的后果是
    「角标消失、『N 秒前』还在走、数据再也不更新」——正好是这一批要消灭的
    静默死亡形态换了个触发点：用户点一次刷新把状态"治好了"，然后以为它一直在更新。

    断言只看"有没有"，不看具体句柄值：`refreshTimer`/`ageTimer` 都是内部编号，
    绑死具体数字等于把定时器的实现细节写进测试。
    """
    payload: dict[str, object] = jsunits.run_refresh()
    recovered: dict[str, object] = payload["recovered"]  # type: ignore[assignment]
    assert recovered["loaded"] is True, "这一轮其实没成功加载 —— 用例前提没成立"
    assert recovered["autoStopped"] is False, "成功后停表标记没清，角标会一直亮着"
    assert recovered["refreshTimer"] not in (0, None), (
        "停表标记清了但定时器没重新排上 —— 数据以后不会再自动更新，"
        "而界面上看起来一切正常"
    )
    assert recovered["ageTimer"] not in (0, None), "「N 秒前」的重算定时器没重新上起来"


# ===========================================================================
# 7 · 桩子忠实度：测试替身的接口面必须跟真实浏览器一致
# ===========================================================================
# 为什么这条守卫本身值得存在：它守的不是产品代码，是**上面几条守卫生效的前提**。
# `__mkEl()` 曾经没有 click()、也不派发 onclick，于是「on* 参数错位」这一整类 bug
# 在测试层构造性不可见——所有测试都绿，因为没有任何测试能触发那条路径。
# 一个忠实度不够的桩子会把整批守卫的上限压死，而且压死的时候不会报警。
#
# 这条守卫**刻意自己起 node**，不走 `jsunits`：它验的对象就是 harness 文件本身
# （`tests/js/dashboard_units.cjs`），而 `jsunits` 是"调用 harness"的那一层，
# 让它去验自己调用的东西，等于让被测方给自己出题。
_STUB_PROBE_JS = r"""
const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(process.argv[2], "dashboard_units.cjs"), "utf8");
const m = src.match(/const STUBS = `([\s\S]*?)`;\n/);
if (!m) { console.log("EXTRACT_FAIL"); process.exit(2); }
const sandbox = {};
new Function("exports", m[1] + "\nexports.__mkEl=__mkEl; exports.document=document;")(sandbox);
const mk = sandbox.__mkEl, doc = sandbox.document;

const anchor = doc.createElement("a");
const hasClick = typeof anchor.click === "function";

let unwrapped = "NEVER_CALLED";
const a = mk("a");
a.onclick = (silent = false) => { unwrapped = silent; };
a.click();

let wrapped = "NEVER_CALLED";
const b = mk("b");
const handler = (silent = false) => { wrapped = silent; };
b.onclick = () => handler();
b.click();

console.log(JSON.stringify({
  has_click: hasClick,
  unwrapped_received: typeof unwrapped === "object" && unwrapped && unwrapped.type === "click"
    ? "event" : String(unwrapped),
  wrapped_received: String(wrapped),
}));
"""


def test_harness_stub_dispatches_click_like_a_browser(tmp_path: pathlib.Path) -> None:
    """`__mkEl().click()` 必须像浏览器一样把 Event 交给 `onclick`。

    三个断言各自对应一个曾经的盲区：
      1. `click` 不存在 → 导出路径一被测试碰到就是 TypeError（曾经潜伏未触发）。
      2. 裸引用 `el.onclick = fn` 必须让 `fn(silent=false)` 收到 Event。
         这条**必须成立**，它证明模拟点击真的能抓到参数错位——否则
         `test_no_bare_event_handler_references` 就只是文本检查，没有行为底座。
      3. 包成 `() => fn()` 后必须收不到参数（`silent` 保持 false）。
    2 与 3 是一对：只有 2 成立时，3 才是"修好了"而不是"碰巧没参数"。
    """
    node: str | None = shutil.which("node")
    if not node:
        pytest.skip("未找到 node，跳过桩子忠实度守卫")
    probe: pathlib.Path = tmp_path / "probe.cjs"
    probe.write_text(_STUB_PROBE_JS, encoding="utf-8")
    completed: subprocess.CompletedProcess[str] = subprocess.run(
        [node, str(probe), str(ROOT / "tests" / "js")],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, (
        f"桩子探针执行失败 rc={completed.returncode}\n"
        f"stdout={completed.stdout}\nstderr={completed.stderr[:800]}"
    )
    assert "EXTRACT_FAIL" not in completed.stdout, (
        "从 dashboard_units.cjs 里取不到 STUBS —— 提取正则过期了，"
        "本条守卫此刻是装饰：它没验任何东西却显示绿"
    )
    payload: dict[str, object] = json.loads(completed.stdout.strip().splitlines()[-1])
    assert payload["has_click"] is True, "桩子缺 click()，真实导出路径会 TypeError"
    assert payload["unwrapped_received"] == "event", (
        "裸引用的 onclick 没收到 Event —— 桩子不派发，参数错位类 bug 在测试层不可见"
    )
    assert payload["wrapped_received"] == "false", (
        f"包成 () => fn() 后仍收到参数 {payload['wrapped_received']} —— 包裹没起作用"
    )
