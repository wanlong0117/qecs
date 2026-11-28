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
import os
import pathlib
import re
import shutil
import subprocess

import pytest

import jsunits
import jssource
import link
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


# ---------------------------------------------------------------------------
# 4 · 链路汇总：状态集契约 / 每个 state 都被计入 / 文案口径
# ---------------------------------------------------------------------------
# 这一节反复吃过同一个亏：**靠人记得去更新清单，漏了照样静默。**
# 所以拆成三条，各管一件事，谁也不兼任：
#   · `test_backend_state_set_is_pinned`              —— 契约变了（tripwire，故意写死一份）
#   · `test_every_backend_state_reaches_the_summary`   —— 真缺陷（从 LABELS 参数化）
#   · `test_summary_counts_manual_and_disabled` /
#     `test_summary_all_online_still_uses_the_short_form` —— 文案口径（含对照组）
# 判据不是"红几条"，而是**每条红能不能指到一个不同的、且只属于它的缺口**。
EXPECTED_BACKEND_STATES: frozenset[str] = frozenset(
    {"demo", "disabled", "manual", "never", "offline", "online"}
)

#: 汇总行里**用户实际看到的那几个字**（`short=true` 时 `stateLabel()` 先试
#: `link_<state>_n`、没有再退 `link_<state>`）。
#:
#: **写死**是有意的：这条验的是文案契约，改文案时就该有人拍一下。
#: 从 `link.LABELS` 或 `I18N` 派生看着"更不容易过时"，代价是**断言会跟着实现一起改**
#: ——那是自证，不是验证。
#:
#: 五个值里只有 `never` 与 `LABELS` 不同：后端是「从未连通」，汇总行用的是短一档的
#: `link_never_n`「未连通」。其余四个（断线/已停用/人工录入/演示数据）与 label 同值。
SUMMARY_WORDING: dict[str, str] = {
    "offline": "断线",
    "never": "未连通",
    "disabled": "已停用",
    "manual": "人工录入",
    "demo": "演示数据",
}


def _device(
    device_id: int, state: str, label: str, stale: int | None = None
) -> dict[str, object]:
    """`/api/devices/link` 一行的形状（与 `link.py` 的输出一致）。"""
    return {
        "device_id": device_id,
        "name": f"设备{device_id}",
        "state": state,
        "label": label,
        "stale_sec": stale,
        "last_error": None,
    }


def test_backend_state_set_is_pinned() -> None:
    """**契约快照，不是实现清单**：后端状态集变了，必须同步复核三处。

    (a) `I18N.zh/en` 的 `link_<state>` 键
    (b) `loadDeviceLink()` 汇总行的 `count("<state>")` 与 `parts.push(...)`
    (c) 本文件的 `EXPECTED_BACKEND_STATES`

    这是**唯一允许写死状态清单的地方**。理由：参数化那条必须从 `link.LABELS` 派生
    才能自动跟随，而"自动跟随"意味着新增状态**永远不会自己红**——它会安静地多出一个
    用例、然后那个用例红。tripwire 的作用是把变化说成"契约变了"，而不是让人从
    `[degraded] 没进汇总` 这句话里去猜发生了什么。

    ⚠️ 这一条红了**不代表实现坏了**，只代表"有人改了状态集"。先看另外两条。
    """
    assert set(link.LABELS) == EXPECTED_BACKEND_STATES, (
        f"后端状态集变了：多出 {sorted(set(link.LABELS) - EXPECTED_BACKEND_STATES)}，"
        f"少了 {sorted(EXPECTED_BACKEND_STATES - set(link.LABELS))}。"
        "请同步复核三处：① 中英 i18n 键 ② index.html 汇总行的 count + parts.push "
        "③ 本文件的 EXPECTED_BACKEND_STATES ④ 本文件的 SUMMARY_WORDING。"
    )
    # 第二个同步点：`SUMMARY_WORDING` 是写死的文案表，它**不会**随后端自动跟。
    # 刻意放在这里而不是塞进参数化的每条 case 里：塞进去的话，加第 7 个状态会红 6 条
    # （5 条参数化各撞同一个缺口 + 这里），读者得从 6 条红里猜"有 5 条是同一个原因"。
    # 一个缺口只报一次。
    #
    # 反过来说，因为参数化的枚举源是这张表（不是 `link.LABELS`），**新增状态不会自己
    # 长出一个 case**——所以这一句不是"防落后的装饰"，它是写死表这个设计里
    # "后端多了状态"的唯一探测手段。删了它，V8 那类缺口就彻底没人接了。
    assert set(SUMMARY_WORDING) == set(link.LABELS) - {link.STATE_ONLINE}, (
        f"SUMMARY_WORDING 与后端状态集不同步：多 "
        f"{sorted(set(SUMMARY_WORDING) - (set(link.LABELS) - {link.STATE_ONLINE}))}，"
        f"少 {sorted((set(link.LABELS) - {link.STATE_ONLINE}) - set(SUMMARY_WORDING))}。"
        "请同步四处：① I18N.zh/en 的 link_<state> 键 ② 汇总行的 count + parts.push "
        "③ EXPECTED_BACKEND_STATES ④ 本文件的 SUMMARY_WORDING（写用户看到的字）"
    )


@pytest.mark.parametrize(
    "state", sorted(name for name in link.LABELS if name != link.STATE_ONLINE)
)
def test_every_backend_state_reaches_the_summary(state: str) -> None:
    """后端 `link.LABELS` 里的每个非在线状态，都必须被汇总行数进去。

    参数化自 `link.LABELS`（**数据源**），不抄清单：后端一加状态，框架自动多出一个
    用例并红，不需要任何自觉。这正是这一节前半段那个洞的修法——硬编码 5 个 state 时，
    给后端加第 7 个状态、前端不数它，**全量一条都不红**。

    断言只看分隔符个数，不看文案：`link_offline_n` / `link_never_n` 带 `_n` 后缀，
    派生不出文本；而"有没有被数进去"完全可以用 `parts` 的条数判定。文案由
    `test_summary_counts_manual_and_disabled` 负责，两条互不兼任。

    **精度边界（实测过，别高估这条）**：它验的是「是否被计入」，不是「标签键对不对」。
    把 `if (manual) parts.push(stateLabel("manual", ...))` 改成推 `link_demo`，
    这条仍然全绿（分隔符还是 1）。

    `count(" · ") == 1` 里的 `==` **不许放宽成 `>=`**：删掉汇总里在线那一段时，
    正是靠它归零才被抓住的（一台在线 + 一台某状态 → 0 个分隔符）。
    """
    devices: list[dict[str, object]] = [
        _device(1, link.STATE_ONLINE, "在线", stale=5),
        _device(2, state, link.LABELS[state]),
    ]
    summary: str = str(jsunits.run_link(devices)["summary"])
    assert summary != "全部在线", f"state={state} 被当成了在线: {summary}"
    assert summary.count(" · ") == 1, f"state={state} 没进汇总: {summary}"


def test_summary_counts_manual_and_disabled() -> None:
    """文案口径：50 台人工录入 + 1 台在线 → `在线 1 · 人工录入 50`。

    这是用户实际看到的那一行，也是"统计口径丢了"最直观的证据：漏掉 `manual` 时它会
    变成 `在线 1` 甚至 `全部在线`，而下面圆点里躺着 50 个灰点。

    这条**刻意不删 i18n 键**（它验的是口径，不是 i18n）。真有人删了 `link_manual`
    它也会红——那是对的，但它不是"i18n 生效"的证据，别让它兼任。
    """
    devices: list[dict[str, object]] = [
        _device(100 + index, "manual", "人工录入") for index in range(1, 51)
    ]
    devices.append(_device(999, "online", "在线", stale=30))
    observed: dict[str, object] = jsunits.run_link(devices)
    assert observed["summary"] == "在线 1 · 人工录入 50", observed
    assert list(observed["labels"]).count("人工录入") == 50, observed


def test_summary_all_online_still_uses_the_short_form() -> None:
    """对照组：全部在线时仍走 `全部在线` 这个短形式。

    没有它，上面那条断言 `在线 1 · 人工录入 50` 就不能证明"判据还在"——
    一个永远输出 `parts.join(" · ")` 的实现也能过。
    """
    devices: list[dict[str, object]] = [
        _device(index, "online", "在线", stale=5) for index in range(1, 4)
    ]
    assert jsunits.run_link(devices)["summary"] == "全部在线"


def test_disabled_also_counted() -> None:
    """`disabled` 的**计数**要准：3 台已停用 + 1 台在线 → 末段是「已停用 3」。

    与 `test_summary_text_names_each_state_correctly[disabled]` 是**互不重叠**的两条
    （实测过两个方向，各自只红一条）：
      · 把 state 名抄成 `"demo"` → 只有 `[disabled]` 红，本条**绿**（数字还是 3）；
      · 把计数写成 `count("online")` → 只有本条红，`[disabled]` **绿**（文案还是「已停用」）。

    所以这里**只断言数字那一段**，不重复断言文案：两条同红的话，其中一条就是噪声
    ——「一个缺口报两次」会让读者从两条红里去猜是不是两件事。

    **`endswith` 的边界（别把它当万能）**：某段被 `parts.push()` 两次时，末段仍是
    「已停用 3」，本条**看不见**。那种变异由
    `test_every_backend_state_reaches_the_summary` 的 `count(" · ") == 1` 承接。
    之所以记下来：万一哪天有人把那条数分隔符的守卫放宽成 `>= 1` 或改成"只数状态段"，
    push 两次就会同时失去两个接住者——这件事现在只存在于对话里，写进代码才留得住。

    **报错消息分两种世界写**（照 team-lead 的规格）：`rsplit(" · ", 1)` 在 **disabled
    段整个消失**时会退化成在线段，于是"段没了"被报成"计数不对"，读者会去改
    `count("disabled")` —— 而那个函数一行没错，改法是补 `parts.push`。
    所以消息里必须同时列出"段丢了"和"数字错了"两条分支，各自指向谁。
    这一段**不能**靠加断言解决：先断言"末段是已停用"会把本条从数字守卫变成文案守卫，
    `link_disabled` 被抄成 `demo` 时它就会红——而它必须绿（见上面那段互补性）。
    """
    devices: list[dict[str, object]] = [
        _device(10 + index, "disabled", "已停用") for index in range(1, 4)
    ]
    devices.append(_device(1, link.STATE_ONLINE, "在线", stale=5))
    observed: dict[str, object] = jsunits.run_link(devices)
    last_segment: str = str(observed["summary"]).rsplit(" · ", 1)[-1]
    assert last_segment.endswith(" 3"), (
        f"末段不是「已停用 3」：{observed}\n"
        f"  末段实为 {last_segment!r}。\n"
        f"  · 若它压根不是「已停用」段 → 整段丢失，归 "
        f"test_summary_text_names_each_state_correctly[disabled] 与 "
        f"test_every_backend_state_reaches_the_summary，不是计数错；\n"
        f"  · 若它是「已停用 N」而 N≠3 → 才是本条唯一职责。"
    )


@pytest.mark.parametrize("state", sorted(SUMMARY_WORDING))
def test_summary_text_names_each_state_correctly(state: str) -> None:
    """汇总行的**文案**逐状态钉死：`stateLabel("<state>", …)` 抄错一个 state 必须红。

    这条是为了一个实测出来的真空洞：把
    `if (disabled) parts.push(stateLabel("disabled", …))` 里的 `"disabled"` 抄成
    `"demo"`，渲染变成 `在线 1 · 演示数据 1`——**停用的设备被写成演示数据，用户看得见**，
    而当时的 28 条守卫**一条都不红**：
      · tripwire 只管状态集变没变，不管标签键；
      · `test_every_backend_state_reaches_the_summary` 只数分隔符个数；
      · i18n 那条只管键在不在。

    成因是结构性的：汇总行有 5 处**并列的 state 字面量**，而能验文案的只有一条、
    只盖 `manual` 一个。5 个非在线 state，文案层原来只覆盖了 1 个。

    期望值取自 `SUMMARY_WORDING`（写死的文案契约），**不取自 `link.LABELS` 或 `I18N`**
    ——派生会让断言跟着实现一起改。

    **为什么是整串精确相等，而不是「含这个字 + 不含别的字」**：弱写法漏掉的变异里
    有一条是**真没人接**的，其余的都是实测出来的、"守卫在自己写明的边界上失效"：
      · `never` 掉了 `short=true`（`未连通`→`从未连通`）：
        `"未连通" in "在线 1 · 从未连通 1"` → **True**（子串），排除循环也不撞，
        于是用户看到「从未连通」而整批守卫全绿。**子串包含看不见"多了字"。**
        ——这是唯一的真空洞，也是换成整串比对的唯一理由。
      · 某段被 `parts.push()` 两次：`在线 1 · 已停用 1 · 已停用 1`，
        `in` 成立、排除循环也不撞，**本条**看不见它。但这一条**不归本条负责**：
        `test_every_backend_state_reaches_the_summary` 数 `" · "` 的个数，push 两次
        立刻红。写到这里的目的是别让下一个人以为"换了整串比对才补上 push 两次"——
        那是冗余覆盖，不是真空洞的补丁。
    整串比对对这两类天然敏感，且比"包含 + 排除循环"更短——原先那个写法是为了
    绕开精确相等才付的复杂度，而这里不需要付。

    **本用例的边界：只抓「键在但内容错」，抓不到「键被删」。** 夹具的 label 取
    `link.LABELS[state]`，而 `SUMMARY_WORDING` 与它 **4/5 同字符串**——删掉
    `link_manual` 时 `stateLabel()` 走兜底返回后端 label，**恰好等于期望文案**，
    整串照样相等、照样绿。`[never]` 在那种变异下会顺带红，那是因为它的期望是短形式
    （`未连通` vs `从未连通`）——**属于巧合，别当成覆盖**；哪天给 `offline` 也加个
    短形式，`[offline]` 会跟着"看起来有覆盖"，实际是同一个巧合。
    键是否齐全由 `test_every_state_has_an_i18n_label[zh|en]` 负责。
    写清边界比扩展边界更值钱：不写的话，下一个人只看到"整串精确相等"，删掉 i18n
    那条时不会有任何阻力。
    """
    devices: list[dict[str, object]] = [
        _device(1, link.STATE_ONLINE, "在线", stale=5),
        _device(2, state, link.LABELS[state]),
    ]
    observed: str = str(jsunits.run_link(devices)["summary"])
    expected: str = f"在线 1 · {SUMMARY_WORDING[state]} 1"
    assert observed == expected, (
        f"state={state} 的汇总文案不对：{observed!r}，期望 {expected!r}"
        "（注意 never 用的是短形式「未连通」，不是后端 label「从未连通」）"
    )


@pytest.mark.parametrize("language", ["zh", "en"])
def test_every_state_has_an_i18n_label(language: str) -> None:
    """中英两套 i18n 都必须给**每个**后端状态一个 `link_<state>` 键。

    键名从 `link.LABELS` 枚举，**不从调用点反推**：圆点用的是动态键
    `"link_" + item.state`，按 `t("([A-Za-z0-9_]+)")` 这种只认字面量键的正则根本扫不到它
    ——实测删掉
    只被动态键用到的 `link_never`，旧守卫**照样绿**。那个洞的成因是"从使用处找键"，
    所以修法是换方向：从**数据源**列键。

    按语言参数化而不是在一个函数里断言两次：缺 `en` 的键时，失败的名字自己就写着
    `[en]`；同一函数里堆两条断言，先红的会盖住后面的。

    ⚠️ 这一条**不**验 i18n 在页面上真的生效（那只在 en 下看得见，zh 的 i18n 值与
    后端 label 同值），也不验兜底可达——见
    `test_summary_and_dots_agree_when_a_label_key_is_missing`。
    """
    source: str = jssource.code_text()
    defined: set[str] = jssource.i18n_keys(source, language)
    # 阳性对照：解析器坏了会返回空集合，那时"缺键"的断言红得似是而非
    assert "link_manual" in defined, (
        f"I18N.{language} 里连 link_manual 都没扫到，i18n_keys() 解析器坏了"
    )
    required: list[str] = [f"link_{name}" for name in sorted(link.LABELS)]
    missing: list[str] = [key for key in required if key not in defined]
    assert not missing, f"I18N.{language} 缺少这些状态标签键: {missing}"


# ---------------------------------------------------------------------------
# 4b · 同一屏两条渲染路径（汇总行 / 圆点）必须同源。两条:一条验**兜底可达**、
#      一条验**i18n 生效**。它们原本是一个函数，拆开的理由是这两件事的
#      证明方式互斥（见各自 docstring），混在一起时"用哪种语言、删不删键"
#      这个选择只能满足一半。
# ---------------------------------------------------------------------------
_MANUAL_ONLY_DEVICES: list[dict[str, object]] = [
    {"device_id": 1, "name": "A", "state": "manual", "label": "人工录入",
     "stale_sec": None, "last_error": None},
]


def test_fallback_reaches_backend_label() -> None:
    """删掉 `link_manual` 后，汇总行与圆点都要退回后端权威值「人工录入」，
    谁也不许露出键名 `link_manual`。

    这是批次 3 单位口径那个病的第三例（前两例：`unitsOf()` 之前的三份实现、
    `linkSummary` 的 `count()` 与 `parts.push()`），成因一模一样：同一份数据两条渲染
    路径，改一处漏另一处。所以方子也一样——只留一个入口 `stateLabel()`。

    为什么是**行为**断言：文本断言只能证明"两处都调了 stateLabel"，证明不了
    "两处拿到同一个值"。而这个 bug 的表现恰恰是"两处各自都写着对的代码"。

    ⚠️ 这条刻意用 **zh + 删键**，因为只有这一组合能把"兜底"和"命中"分开：
      · zh 不删键 → `人工录入`（i18n 命中）
      · zh 删键   → `人工录入`（回退后端 label）——**前者也是这个值**
    所以在 zh 下"不删键"验的是巧合，零信息。**兜底可达**这件事只能在
    "键不在"语料上验，而 `zh` 是唯一一个"回退值与命中值恰好在人眼里无法区分、
    但对断言而言必须由回退路径产出"的语言。i18n 是否真的生效见
    `test_i18n_effective_in_english`——那是另一条，别指望这条兼任。
    """
    dropped: dict[str, object] = jsunits.run_link(
        _MANUAL_ONLY_DEVICES, lang="zh", drop_key="link_manual"
    )
    assert dropped["labels"] == ["人工录入"], dropped
    summary: str = str(dropped["summary"])
    assert "link_" not in summary, (
        f"汇总行露出了 i18n 键名：{summary!r} —— 它没走 stateLabel()，而是裸调了 t()。"
        "同一屏上圆点显示的会是后端 label，两处不一致"
    )
    # 刻意**不**钉整行文案（`在线 0 · 人工录入 1`）：那会把这条守卫和"汇总里拼了哪几段"
    # 绑在一起，于是删掉 `parts.push(manual)` 时它跟着红——而那是 G2/文案守卫的职责。
    # 实测过：钉整行时同一次变异 3 条红、其中 2 条指向同一个修法（补 parts.push），
    # 按"每条红必须指到只属于它的缺口"的判据，多出来的那条是噪声。


def test_i18n_effective_in_english() -> None:
    """`en` 界面下圆点必须显示 `Manual entry`（i18n **命中**），汇总行不许出现
    中文后端 label `人工录入`。

    ⚠️ 这条刻意用 **en + 键在**：要证明 i18n 真的生效必须看 `en`——`Manual entry`
    才是命中，`人工录入` 就是回退。用 `zh` 验，命中和回退同值，验的是巧合。
    （兜底可达是另一件事，见 `test_fallback_reaches_backend_label`。）

    第二条断言（汇总里不许有中文 label）验的是"两处同源"：同一个 `stateLabel()`
    出来的值不可能一边英文一边中文，所以一旦两处各自走自己的路径，这里就会分开。
    """
    english: dict[str, object] = jsunits.run_link(_MANUAL_ONLY_DEVICES, lang="en")
    assert english["labels"] == ["Manual entry"], english
    assert "人工录入" not in str(english["summary"]), english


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
    断言照样绿——**那条自测当时只是装饰**。

    变异验证（拆掉剥注释里的正则分支）：红在
    `assert len(found) == 1`（用这串原文去搜，**别用行号**——那次改动在它上方插了 9 行，
    行号当场就漂了，而断言原文只在断言被改过时才失效，那时"判断依据可能已不成立"
    正是你想知道的事）——`handler3` 从没被剥掉的注释里泄漏出来，命中数变成 2。
    **不是**红在下面那条 `fake3` 上。
    那条 `"fake3" not in stripped` 是同一失步的第二道，**单独也承重**（实测该式为
    `False`），只是因为上面先失败而未被执行到。

    写清楚这一点是为了溯源：下一个做同样变异的人看到红在 `assert len(found) == 1`，
    如果 docstring 描述的是另一处，他会判定"描述的失步路径不准"，然后去"修"那条
    `fake3` 断言或者干脆删掉它——而它是独立承重的第二道。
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
// 换行符必须容错：Windows 上 git 默认 autocrlf 会把 LF 转成 CRLF，
// 写死 \n 会让探针在 Windows 上拿到 EXTRACT_FAIL —— 而报错说"正则过期"，
// 会把人引去查正则，真因是换行符。macOS/Linux 永远复现不出来。
const m = src.match(/const STUBS = `([\s\S]*?)`;\r?\n/);
if (!m) {
  // 把"为什么没匹配上"直接说出来，别让人猜。
  const marker = src.includes("const STUBS = `") ? "找到 STUBS 声明但结尾不匹配" : "完全没有 STUBS 声明";
  console.log("EXTRACT_FAIL: " + marker + "（首行换行符: " +
    (src.includes("\r\n") ? "CRLF" : "LF") + "）");
  process.exit(2);
}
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


def _node_binary() -> str:
    """本仓库 CI 有 node；没有 node 时跨层守卫会**静默 skip**，视为失败。

    为什么默认 fail 而不是 skip：删掉静态反向守卫之后，`dayStart()` 的同构性只剩
    node 这一条路。node 一不在（换机器 / CI 镜像改 / PATH 变），`[0]/[8]/[22]` 三条会
    **全部 skip**——报告是绿的、覆盖是零。**误报会有人来吵架，弃权不会。**

    `jsunits.require_node()` 当初写 skip 的理由（"整批红会让人把守卫删掉"）没错，
    但它假设了"没 node 是常态"。现在改成显式声明：真在无 node 环境的人设一次
    `EMS_ALLOW_NO_NODE=1`，一次性把话说清，而不是让它安静地跳过。

    `tests/jsunits.py::require_node()` 是同一策略的另一份，**两处必须同步**：
    同一个"没 node"在两条路径上有两种结局，比两处都错更难查。
    """
    node: str | None = shutil.which("node")
    if node:
        return node
    if os.environ.get("EMS_ALLOW_NO_NODE") == "1":
        pytest.skip(
            "EMS_ALLOW_NO_NODE=1 → 本机没有 node，桩子忠实度守卫跳过。"
            "注意它守的是**别的守卫能不能生效**：跳过之后「桩子是否按浏览器语义派发事件」"
            "这一条没有答案，而下面那批基于 node 的断言也就没有可信的底座。"
        )
    pytest.fail(
        "找不到 node：跨层守卫会静默 skip（报告全绿、覆盖为零），默认视为失败。"
        "确需在无 node 环境跑，设 EMS_ALLOW_NO_NODE=1。"
    )


@pytest.mark.parametrize("eol", ["lf", "crlf"])
def test_harness_stub_dispatches_click_like_a_browser(tmp_path: pathlib.Path, eol: str) -> None:
    """`__mkEl().click()` 必须像浏览器一样把 Event 交给 `onclick`。

    三个断言各自对应一个曾经的盲区：
      1. `click` 不存在 → 导出路径一被测试碰到就是 TypeError（曾经潜伏未触发）。
      2. 裸引用 `el.onclick = fn` 必须让 `fn(silent=false)` 收到 Event。
         这条**必须成立**，它证明模拟点击真的能抓到参数错位——否则
         `test_no_bare_event_handler_references` 就只是文本检查，没有行为底座。
      3. 包成 `() => fn()` 后必须收不到参数（`silent` 保持 false）。
    2 与 3 是一对：只有 2 成立时，3 才是"修好了"而不是"碰巧没参数"。

    **为什么参数化成 lf / crlf 两种**：探针用正则从
    `tests/js/dashboard_units.cjs` 里提取被测代码，那个正则原本写死 `` `;\n ``。
    Windows 上 git 默认 `core.autocrlf=true`，检出时 LF 全变 CRLF →
    匹配失败 → 探针 `exit 2` → **只在 Windows 上红**，而 macOS/Linux 永远绿。
    这次是 QECS 的 CI 首次在 Windows 上跑才暴露出来。

    只测 LF 是**空壳**：它在这个平台上必然绿，证明不了跨平台可用。
    所以把 CRLF 构造出来一起跑——`.gitattributes` 已经把仓库固定成 LF 了，
    那条属性防的是"复发"，这条测试防的是"将来又有人写死换行符"。
    """
    node: str = _node_binary()
    # CRLF 版本：把探针要读的源文件临时复制一份并转成 CRLF，
    # 模拟 Windows 的检出结果。不改仓库里的原件（那会污染其他测试）。
    src_dir: pathlib.Path = ROOT / "tests" / "js"
    if eol == "crlf":
        work = tmp_path / "js_crlf"
        work.mkdir()
        raw = (src_dir / "dashboard_units.cjs").read_bytes()
        raw = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        (work / "dashboard_units.cjs").write_bytes(raw)
        assert b"\r\n" in (work / "dashboard_units.cjs").read_bytes(), "构造 CRLF 失败"
        src_dir = work

    probe: pathlib.Path = tmp_path / "probe.cjs"
    probe.write_text(_STUB_PROBE_JS, encoding="utf-8")
    completed: subprocess.CompletedProcess[str] = subprocess.run(
        [node, str(probe), str(src_dir)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, (
        f"桩子探针执行失败 rc={completed.returncode}（换行符={eol}）\n"
        f"stdout={completed.stdout}\nstderr={completed.stderr[:800]}\n"
        "若 stdout 是 EXTRACT_FAIL，先看它报的换行符——"
        "写死 \\n 的正则在 CRLF 文件上永远匹配不上"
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
