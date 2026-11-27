"""v0.2.0 批次 4 · 看板（`dashboard/index.html`）的守卫。

看板是**单页应用**：`pytest` 一行 JS 都不执行，所以"全套绿 + 看板坏"能同时成立。
`node --check` 也不够——它只查语法。实测过：给 `switchTab()` 加两行调用根本不存在的
函数，`node --check` 照样 PASS（那是运行时错，不是语法错）。这类错误上线后的表现是
"登录成功、除看板外每个页签点得动但内容全空"，看着像后端 403，比白屏更难查。

所以这一批的守卫分三类，各堵一个盲区：

  1. **裸调用必须已声明**（`test_function_bodies_only_call_declared_names`）：
     堵"引用了不存在的函数"。只扫指定函数的函数体，不做全文启发式——全文扫会把
     `"Energy Today (kWh)"` 这类字符串里的括号当成调用，误报一次就会被人删掉这条守卫，
     **而一条会误报的守卫，寿命到它第一次误报为止。**
  2. **跨层一致**（`test_day_start_matches_backend_day_floor`）：`dayStart()` 与后端
     `settings.day_floor` 必须同构。-1 天的偏差在默认日切点下完全不可见。
  3. **口径不漏**（链路汇总 / 标签兜底）与 **i18n 齐**：`linkSummary` 必须数到每一个
     state；`t()` 的兜底不能是死代码；`t("x")` 用到的键中英两套都要有。

**i18n 那条刻意不用正则解析**：`yes: "是", no: "否",` 一行两个键，按行解析只能抓到
第一个——`no` 就会被误报成缺失。改成把真实的 `const I18N = {...}` 交给 node 求值，
用 `Object.keys` 比对。**能跑真代码就别猜格式。**

本文件只做静态与跨层断言，不启动浏览器：真实的渲染回归由 QA 的端到端清单覆盖。
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import shutil
import subprocess

import main
import pytest

import settings

ROOT: pathlib.Path = pathlib.Path(main.__file__).resolve().parent
DASHBOARD: pathlib.Path = ROOT / "dashboard" / "index.html"


# ---------------------------------------------------------------------------
# 取源码 / 剥注释 / 取函数体
# ---------------------------------------------------------------------------
def _js_source() -> str:
    """看板里唯一的内联 `<script>`（HTML 外壳不含逻辑）。"""
    text: str = DASHBOARD.read_text(encoding="utf-8")
    blocks: list[str] = re.findall(r"<script>(.*?)</script>", text, re.S)
    assert len(blocks) == 1, f"预期只有一个内联脚本块，实际 {len(blocks)}"
    return blocks[0]


def _strip_js_comments(source: str) -> str:
    """剥掉 `/* */` 与 `//` 注释，**但不动字符串和正则字面量里的内容**。

    为什么不用正则一把梭：`/*.*?*/` 遇到注释里再出现 `/*`（或字符串里的 `*/`）就会
    配错对，之后整段代码被当成注释吃掉。实测过——正则版把 `async function loadDashboard`
    整块吞了，于是"裸调用守卫"报出一个**并不存在**的缺失函数。会误报的守卫等于没有。

    为什么连正则字面量都要认：`esc()` 里写着 `.replace(/[&<>"']/g, …)`，那个 `'` 会让
    状态机误以为字符串开始、整份文件从此失步（实测残留 41 行注释没被剥掉）。
    判断"`/` 是正则而非除号"用经典启发式：看上一个有效字符，是运算符/括号/逗号/开头
    才算正则起始。
    """
    out: list[str] = []
    index: int = 0
    length: int = len(source)
    quote: str = ""
    previous: str = ""  # 上一个非空白、非注释字符，用于判断 `/` 是否正则起始
    regex_starters: str = "(,=:[!&|?{};+-*%<>"
    while index < length:
        char: str = source[index]
        nxt: str = source[index + 1] if index + 1 < length else ""
        if quote:
            out.append(char)
            if char == "\\" and index + 1 < length:
                out.append(nxt)
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "\"'`":
            quote = char
            out.append(char)
            previous = char
            index += 1
            continue
        if char == "/" and nxt == "*":
            end: int = source.find("*/", index + 2)
            if end == -1:
                break
            # 保留换行数，出错时行号还对得上
            out.append("\n" * source.count("\n", index, end + 2))
            index = end + 2
            continue
        if char == "/" and nxt == "/":
            end = source.find("\n", index)
            if end == -1:
                break
            index = end
            continue
        if char == "/" and (previous == "" or previous in regex_starters):
            cursor: int = index + 1
            in_class: bool = False
            while cursor < length:
                inner: str = source[cursor]
                if inner == "\\":
                    cursor += 2
                    continue
                if inner == "[":
                    in_class = True
                elif inner == "]":
                    in_class = False
                elif inner == "/" and not in_class:
                    cursor += 1
                    break
                elif inner == "\n":
                    break
                cursor += 1
            out.append(source[index:cursor])
            previous = "/"
            index = cursor
            continue
        out.append(char)
        if not char.isspace():
            previous = char
        index += 1
    return "".join(out)


def _declaration_block(source: str, signature: str) -> str:
    """从 `const X = {` 之类的签名起做花括号配平，取出整块（含签名）。"""
    start: int = source.index(signature)
    brace: int = source.index("{", start)
    depth: int = 0
    for index in range(brace, len(source)):
        char: str = source[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start : index + 1]
    raise AssertionError(f"{signature} 的花括号没有配平")


def _function_body(source: str, signature: str) -> str:
    """取出整个函数（含签名行），用于喂给 node 或做局部断言。"""
    return _declaration_block(source, signature)


def _js_text() -> str:
    """剥好注释的脚本源码（断言与提取都基于它）。"""
    return _strip_js_comments(_js_source())


# ---------------------------------------------------------------------------
# node 通道
# ---------------------------------------------------------------------------
def _node_binary() -> str:
    node: str | None = shutil.which("node")
    if node is None:
        pytest.skip("环境里没有 node，跨层守卫无法执行（本仓库 CI 有 node）")
    return node


def _run_node(script: str, arguments: list[str], tmp_path: pathlib.Path, name: str) -> str:
    harness: pathlib.Path = tmp_path / name
    harness.write_text(script, encoding="utf-8")
    done: subprocess.CompletedProcess[str] = subprocess.run(
        [_node_binary(), str(harness), *arguments],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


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
        "async function loadDashboard() {",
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
    source: str = _js_text()
    body: str = _function_body(source, signature)
    missing: list[str] = sorted(_bare_calls(body) - _declared_names(source))
    assert not missing, f"{signature} 调用了文件里不存在的函数: {missing}"


# ---------------------------------------------------------------------------
# 2 · i18n 键齐（跑真代码，不猜格式）
# ---------------------------------------------------------------------------
def test_every_i18n_key_used_is_defined_in_both_languages(tmp_path: pathlib.Path) -> None:
    """`t("x")` 用到的键，中英两套都必须有；缺键时屏幕会出现键名字面量。"""
    source: str = _js_text()
    used: list[str] = sorted(set(re.findall(r'\bt\("([A-Za-z0-9_]+)"\)', source)))
    assert used, "没扫到任何 t(\"...\") 调用，说明正则或源码结构变了"
    script: str = (
        _declaration_block(source, "const I18N = {")
        + "\nconst used = JSON.parse(process.argv[2]);\n"
        + "const missing = {};\n"
        + 'for (const lang of ["zh", "en"]) {\n'
        + "  missing[lang] = used.filter((key) => !(key in I18N[lang]));\n"
        + "}\n"
        + "process.stdout.write(JSON.stringify(missing));\n"
    )
    report: dict[str, list[str]] = json.loads(
        _run_node(script, [json.dumps(used)], tmp_path, "i18n_guard.js")
    )
    assert report["zh"] == [], f"I18N.zh 缺少这些键: {report['zh']}"
    assert report["en"] == [], f"I18N.en 缺少这些键: {report['en']}"


# ---------------------------------------------------------------------------
# 3 · dayStart 与后端 day_floor 必须同构
# ---------------------------------------------------------------------------
def _day_start_via_node(boundary_hour: int, date_text: str, tmp_path: pathlib.Path) -> int:
    """把 `dayStart()` 的真身取出来，用 `state.dayBoundaryUtcHour` 的桩跑一遍。"""
    source: str = _js_text()
    script: str = (
        f"const state = {{ dayBoundaryUtcHour: {boundary_hour} }};\n"
        + _function_body(source, "function dayStart(dateText) {")
        + "\nprocess.stdout.write(String(dayStart(process.argv[2])));\n"
    )
    return int(_run_node(script, [date_text], tmp_path, "day_start_guard.js"))


@pytest.mark.parametrize("boundary_hour", [0, 8, 22])
def test_day_start_matches_backend_day_floor(
    boundary_hour: int, monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """同一份日期 + 同一个日切点，前端 `dayStart()` 与后端 `settings.day_floor` 必须同值。

    旧写法 `ts + b*3600` 少了「先减偏移再向下取整」，在 b=22h 时**整整差 86400 秒**：
    报表筛选窗整体偏一天，导出的数看着正常、日期全错。b=0 时两种写法都退化到 UTC 午夜，
    所以这个缺陷只在改过日切点的现场暴露——这也是它一直没被发现的原因。
    """
    monkeypatch.setattr(settings, "DAY_BOUNDARY_UTC_HOUR", boundary_hour)
    date_text: str = "2026-11-27"
    utc_midnight: int = int(dt.datetime(2026, 11, 27, tzinfo=dt.timezone.utc).timestamp())
    expected: int = settings.day_floor(utc_midnight)
    actual: int = _day_start_via_node(boundary_hour, date_text, tmp_path)
    assert actual == expected, (
        f"日切点 {boundary_hour}h：前端 dayStart()={actual} 后端 day_floor={expected}，"
        f"相差 {actual - expected} 秒"
    )


def test_day_start_is_not_just_ts_plus_offset() -> None:
    """反向守卫：不许退回 `ts + boundary*3600`（少了减偏移与向下取整）。"""
    body: str = _function_body(_js_text(), "function dayStart(dateText) {")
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
    body: str = _function_body(_js_text(), "async function loadDeviceLink() {")
    compact: str = re.sub(r"\s+", " ", body)
    expected: dict[str, str] = {
        "offline": "link_offline_n",
        "never": "link_never_n",
        "disabled": "link_disabled",
        "manual": "link_manual",
        "demo": "link_demo",
    }
    for state_name, label_key in expected.items():
        assert f'count("{state_name}")' in compact, f"汇总没有统计 state={state_name}"
        assert (
            f'if ({state_name}) parts.push(t("{label_key}") + " " + {state_name});' in compact
        ), f"state={state_name} 计数了却没拼进汇总（用户看不到它）"
    assert 'const parts = [t("link_online") + " " + count("online")];' in compact
    # 「全部在线」的判据必须是 devices.length，不是「几个计数都为 0」——
    # 后者每加一个 state 就会悄悄失效一次，这次漏 disabled/manual 就是这么来的。
    assert 'count("online") === devices.length' in compact


def test_link_label_fallback_is_reachable() -> None:
    """`t()` 的兜底必须可到达：`t(...) || item.label` 是死代码（`t` 永不返回假值）。"""
    body: str = _function_body(_js_text(), "async function loadDeviceLink() {")
    assert "|| item.label" not in body, (
        "`t()` 未命中时返回键名（真值），`||` 的右边永远不会执行；应判 `translated === labelKey`"
    )
    assert "translated === labelKey" in body


def test_dashboard_has_no_external_resources() -> None:
    """零外链：工控机现场常常没有外网，任何 `https://` 都会让页面卡在加载中。"""
    text: str = DASHBOARD.read_text(encoding="utf-8")
    external: list[str] = re.findall(r"https?://[^\s\"'<>]+", text)
    assert not external, f"看板不允许引用外部资源: {external[:5]}"


# ---------------------------------------------------------------------------
# 5 · 事件处理器必须是箭头/函数表达式，禁止裸函数引用
# ---------------------------------------------------------------------------
# 右侧是标识符才算命中；`= () =>` / `= (event) =>` / `= async () =>` 天然不命中。
_BARE_HANDLER = re.compile(r"\.on[a-z]+\s*=\s*[A-Za-z_$][\w$]*\s*;")


def test_comment_stripper_ignores_fake_code_in_comments() -> None:
    """先校准仪器：`_strip_js_comments()` 自己的自测。

    上面那条事件处理器的守卫是按文本扫源码的，而**注释里写反面例子是长期存在的做法**
    （解释缺陷成因必须写）。一个会误报的守卫，寿命到它第一次误报为止；而一个剥错了的
    剥注释函数更糟——它的输出会被后面所有断言当成事实。

    这里喂三种"看起来像代码但其实不是"的样本，只有第 4 行是真代码：
      · `//` 行注释里的假赋值
      · `/* */` 块注释里的假赋值
      · 字符串里的 `//`（不能被当成注释吃掉）
      · 正则字面量 `/[&<>"']/g` 里的那个 `'`（它曾让朴素状态机把整份文件拖进字符串态）
    """
    sample: str = "\n".join(
        [
            '// $("fake1").onclick = handler1;',
            '/* $("fake2").onclick = handler2; */',
            'const url = "// not a comment";',
            'const escaped = /[&<>"\']/g;',
            '$("real").onclick = handler3;',
        ]
    )
    stripped: str = _strip_js_comments(sample)
    found: list[str] = _BARE_HANDLER.findall(stripped)
    assert len(found) == 1, f"应只命中真代码那一行，实际命中 {found}"
    assert "handler3" in found[0]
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
    那只证明"赋值了"，不证明"调用时参数对"。本仓的桩子（`tests/js/dashboard_units.cjs`）
    原先既没有 `click()` 也不派发，所以在那种桩子下这整类 bug 是**构造性不可见**的，
    写法一度是唯一的防线。现在 `__mkEl().click()` 已按浏览器语义把 `{type:"click"}` 交给
    `onclick`，模拟点击这条路才算通。
    **桩子的忠实度就是守卫强度的上限**：桩子不派发，守卫就永远只能测到赋值。

    做成"类"而不是"改这 11 行"：文件里另外 10 处 `on*` 本来就是箭头函数，
    所以这 11 处是**偏离了文件自己的约定**。一条类级守卫能钉住约定，11 次手工替换不能。
    """
    source: str = _js_text()
    bare: list[str] = _BARE_HANDLER.findall(source)
    assert not bare, (
        f"发现 {len(bare)} 处裸事件处理器引用（应包成 () => fn()）: "
        + " | ".join(item.strip() for item in bare)
    )


# ===========================================================================
# 桩子忠实度：测试替身的接口面必须跟真实浏览器一致
# ===========================================================================
# 为什么这条守卫本身值得存在：它守的不是产品代码，是**守卫生效的前提**。
# `__mkEl()` 曾经没有 click()、也不派发 onclick，于是「on* 参数错位」这一整类 bug
# 在测试层构造性不可见——所有测试都绿，因为没有任何测试能触发那条路径。
# 一个忠实度不够的桩子会把整批守卫的上限压死，而且压死的时候不会报警。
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
      1. `click` 不存在 → 导出路径一被测试碰到就是 TypeError（潜伏，未触发）。
      2. 裸引用 `el.onclick = fn` 必须让 `fn(silent=false)` 收到 Event。
         这条**必须成立**，它证明模拟点击真的能抓到参数错位——否则
         `test_no_bare_event_handler_references` 就只是文本检查，没有行为底座。
      3. 包成 `() => fn()` 后必须收不到参数（`silent` 保持 false）。
    2 与 3 是一对：只有 2 成立时，3 才是"修好了"而不是"碰巧没参数"。
    """
    node = shutil.which("node")
    if not node:
        pytest.skip("未找到 node，跳过桩子忠实度守卫")
    probe = tmp_path / "probe.cjs"
    probe.write_text(_STUB_PROBE_JS, encoding="utf-8")
    completed = subprocess.run(
        [node, str(probe), str(ROOT / "tests" / "js")],
        capture_output=True, text=True, timeout=60,
    )
    assert completed.returncode == 0, (
        f"桩子探针执行失败 rc={completed.returncode}\n"
        f"stdout={completed.stdout}\nstderr={completed.stderr[:800]}"
    )
    assert "EXTRACT_FAIL" not in completed.stdout, (
        "从 dashboard_units.cjs 里取不到 STUBS —— 提取正则过期了，"
        "本条守卫此刻是装饰：它没验任何东西却显示绿"
    )
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    assert payload["has_click"] is True, "桩子缺 click()，真实导出路径会 TypeError"
    assert payload["unwrapped_received"] == "event", (
        "裸引用的 onclick 没收到 Event —— 桩子不派发，参数错位类 bug 在测试层不可见"
    )
    assert payload["wrapped_received"] == "false", (
        f"包成 () => fn() 后仍收到参数 {payload['wrapped_received']} —— 包裹没起作用"
    )
