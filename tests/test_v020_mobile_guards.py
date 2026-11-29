"""4-3 移动端六项守卫 + 一条校准 —— **预登记**：写于实现之前，先红后绿。

为什么先写：等实现落地再补守卫，守卫会照着实现的写法写，验的是"代码像代码"，
不是"行为对不对"。本文件按需求描述写死断言，实现必须来满足它；实现换了写法但
行为等价时，应当**改守卫的解析方式、不改断言**。

六条守的都不是"尺寸好看"，是六类**屏幕上不报 bug 的错**：

1. 断点顺序 —— 560 档必须写在 860 档**之后**。反了之后窄屏规则被宽屏规则覆盖，
   而这个错在 375 和 800 两个宽度上都看不出来，**只在 500 这类"同时命中两档"的宽度上错**。
2. 560 档内单列 —— `.cards` 在窄屏必须是单列。写成两列不会报错，只是每格窄到放不下。
3a. **基础控件盒快照** —— 560 档整段写进 `@media`，基础区一个字节都不该动。
   它是**回归锁，不挂 xfail**：今天就该是绿的。红了 = 有人动了桌面端的控件尺寸。
3b. 560 档内触控目标 ≥ 44px —— 判**存在性**。原设计那条"每一处 44px 都在 media 内"
   从第一天起就是假的（基础规则里本来就有 `min-height`），它守的前提挪进了校准用例。
4. 图表 `min-width` == `viewBox` 宽，且空态仍画在中点 —— 两个数字联动。防"改了
   viewBox 忘了改 min-width"，那会重新引入缩放；**缩放不可见，只是字小了一点**。
5. 图表滚在**自己的容器**里 —— `min-width` 只在容器允许被撑开时才有用。父级
   `overflow: visible` 时，撑开的是整页：横向滚动条出现在 body 上，图一点没滚。

每条都自带阳性对照：先证明解析器能看见一个**已知存在**的东西，再断言新的那个。
没有阳性对照的"找不到 ⇒ 通过"，等价于"我没找到 ⇒ 没问题"。
文件末尾的 `test_mobile_guard_parser_is_calibrated()` 是这些对照的总闸：它永不 xfail。

**4-3 期间除 3a 与校准外全部挂 `@pytest.mark.xfail(strict=True)`，靠它"先红后绿"：
今天一条都不挂了**——六个预登记标记已随实现落地逐批摘掉，最后一个（快照表 TODO）
在改成机器生成后摘掉。所以本文件现在是 8 条全绿、零 xfail。
`xfail` 不是静音开关，它是一句**可撤销的断言**——"我知道它现在该红"。
实现落地后它们会 `XPASS`，strict 立刻判失败，逼人回来删标记，而不是安静地变成通过。
**代价必须说清**：实现落地的那一次提交会是红的，直到标记被删掉。这不是意外。
现在没有标记可摘，但**机制留着**：`PENDING_GUARDS` 是空集，再挂 xfail 必须同时登记。

**预登记数字：四个时点，不是一个。本文件恒 `8` 条，全量数随其他批次增长。**

| 时点 | 全量 passed | xfailed |
|---|---|---|
| 守卫刚落、实现未落 | **585** | **6** |
| commit 2 落地（摘 1 / 2 / 3b） | **588** | **3** |
| commit 3 落地（摘 4 / 5） | **590** | **1**（只剩 TODO） |
| 快照改机器生成（摘 TODO） | **603** | **0** |

前三行的 585/588/590 是**4-3 当时**的全量数，那之后批次 4-4 与批次 5 又加了 12 条
（告警区 1、服务脚本 7、CI 闭环 2、包校验 1、数据目录 1），所以第四行是 603 而不是 592。
**行与行之间的差不能直接相减**——中间夹着别的批次。本文件自己的条数从头到尾是 8。
`585 = 583（既有）+ 3a + 校准`。看到 585 不是"多了两条测试"；看到 6 不是"守卫退化了"。

**第四个时点之后本文件不再有 xfail。** `PENDING_GUARDS` 现在是空集，而校准用例里的
「装饰器集合 == PENDING_GUARDS」断言因此变成「不许有任何 xfail」——
将来要加预登记，必须同时登记名字，否则那个断言会红。这是刻意的：
空集比删掉常量好，因为它把「偷偷挂 xfail」这件事变成了会红的行为。

口径（本文件所有断言的对象 / 单位 / 粒度）：
- 对象：`dashboard/index.html` 的 `<style>` 块 + 图表 `<svg>` 标签
- 单位：CSS 声明值（px 数值、grid 轨道数）
- 粒度：CSS 规则级（按选择器 + 声明解析），**不是子串包含**
"""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys

import pytest

DASHBOARD_DIR = pathlib.Path(__file__).resolve().parents[1] / "dashboard"
HTML_PATH = DASHBOARD_DIR / "index.html"
#: rc5 起看板拆三件：样式在 app.css、逻辑在 app.js，HTML 外壳只留结构。
CSS_PATH = DASHBOARD_DIR / "app.css"
JS_PATH = DASHBOARD_DIR / "app.js"

#: 期望的窄屏断点（手机档）。860 与 560 之间是平板竖屏。
PHONE_BREAKPOINT = 560


def _stylesheet() -> str:
    """取样式表并去掉注释——注释里出现的 `44px` 不算声明。"""
    css = CSS_PATH.read_text(encoding="utf-8")
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _media_blocks(css: str) -> list[tuple[int, str, int, int]]:
    """所有 `@media (max-width: Npx)` 块，按出现顺序返回 (宽度, 块体, 起, 止)。

    用花括号配平取块体，不用正则截断——块里还有嵌套规则，正则截断会截到第一个 `}`。
    `@media (prefers-color-scheme: dark)` 不含 max-width，自然不入选。
    """
    blocks: list[tuple[int, str, int, int]] = []
    for match in re.finditer(r"@media[^{]*max-width\s*:\s*(\d+)px[^{]*\{", css):
        open_at = match.end() - 1
        depth = 0
        for index in range(open_at, len(css)):
            if css[index] == "{":
                depth += 1
            elif css[index] == "}":
                depth -= 1
                if depth == 0:
                    blocks.append(
                        (int(match.group(1)), css[open_at + 1:index], match.start(), index)
                    )
                    break
    return blocks


def _norm(selector: str) -> str:
    """选择器归一化：逗号统一成 `", "`，每个分段内连续空白压成一个。

    **必须在 `_rules()` 建 key 时调用。** 目的只有一个：让 key 唯一，于是
    「两条写法不同的同一条规则」（`button.primary, button.ghost` 与
    `button.primary,button.ghost`）在快照里是**一条**，而不是两条。

    为什么不能只靠比较时那一行：`_rules()` 里是 `{**old, **new}`，**同 key 合并、不互相覆盖**，
    所以漏归一化**不会**让选择器从快照里消失——它会让两种写法各占一个 key，然后在
    `actual = {_norm(s): box for ...}` 那行塌成一条，**丢掉先写那条的声明**。
    丢的是**值**不是**条目**，所以 `changed` 那条断言会红。

    换句话说：**这条约束买的是「key 唯一」这个语义，不是「少报一次错」。**
    早先我在这里写的是反的（"塌掉的永远是少一条，所以只会更绿"）——`{**old, **new}`
    的合并方向决定了声明不会被吃掉，而丢掉的值会以红的形式出现。
    一个能被发现的错误，比一条说不通的因果链安全：后者会让人下次照错的方向推。

    现在 7 条能对上 `KNOWN_CONTROL_SELECTORS`，靠的是源码恰好写成 `", "`（`:153` 就是）。
    **那是巧合，不是契约。**
    """
    return ", ".join(" ".join(part.split()) for part in selector.split(","))


def _rules(body: str) -> dict[str, dict[str, str]]:
    """块体内的 `选择器 { 声明 }` → {归一化选择器: {属性: 值}}。"""
    out: dict[str, dict[str, str]] = {}
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", body):
        selector = _norm(match.group(1))
        declarations: dict[str, str] = {}
        for chunk in match.group(2).split(";"):
            if ":" in chunk:
                prop, value = chunk.split(":", 1)
                declarations[prop.strip().lower()] = " ".join(value.split())
        out[selector] = {**out.get(selector, {}), **declarations}
    return out


def _track_count(value: str) -> int:
    """`grid-template-columns` 的**轨道数**（不是字符数、不是逗号数）。

    `repeat(4, minmax(0, 1fr))` 是 4 条轨道但不是 4 个逗号；
    `1fr` 是 1 条。这个函数是第 2 条守卫的度量单位，所以单独钉一次。
    """
    value = value.strip()
    repeat = re.match(r"repeat\(\s*(\d+)\s*,", value)
    if repeat:
        return int(repeat.group(1))
    depth = 0
    tracks = 0
    for char in value:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == " " and depth == 0:
            tracks += 1
    return tracks + 1 if value else 0


def _block(blocks: list[tuple[int, str, int, int]], width: int) -> str | None:
    """同宽的所有 media 块**合并**返回。

    按"第一个匹配"取块会让「同一宽度拆成两块」静默漏掉后者。漏掉的后果不是红，
    是**少一条断言**——而少一条断言只会更绿。要实现方按 CSS 分组把 560 拆成
    「布局」和「图表」两块是很自然的事，所以这里按宽度合并，不按位置取首块。
    """
    bodies = [body for candidate_width, body, _, _ in blocks if candidate_width == width]
    return "\n".join(bodies) if bodies else None


#: 控件盒只关心这四个属性。
#:
#: **这份清单决定「记录哪些属性」，不决定「收录哪些规则」**——收录范围由
#: `_control_selectors()` 的选择器判定给出，**空盒也照收**。所以往里加一项不会让某条
#: 规则消失，而是让已有规则的盒里多一个键 → 3a 快照**变红**（这是要的：清单变了，
#: 人得看一眼）。反过来说，若用 `if box` 过滤空盒，加一项就会让若干条规则**静默消失**
#: ——静默是这里唯一不可接受的失败方式。
#:
#: **绝不能加 `width`**，两个反例会立刻进表、且都跟触控尺寸无关：
#:   · `:164 button.block { width: 100%; height: 40px }`
#:   · `:148 label > input, label > select, label > textarea { width: 100% }`
#:     （尾 token 是 `textarea`，所以这条本来就在快照里，盒是 `{}`）
#:
#: 但 `min-width` **必须留**：它是 `input, select, textarea`（`:140`）这条基线的唯一来源。
#: 少了它，「有人把基础 `min-width` 从 130px 改成 44px」就完全没人守——而那正是 3b
#: 想防的「移动端尺寸漏进基础规则」。`min-width` 与 `width` 只差四个字符，
#: 一个是必需基线、一个是两条假控件的来源。
#:
#: 另注：键名是**精确匹配**（`prop in declarations`），不是前缀。所以
#: `:143 select { padding-right: 30px }` 不会被当成 `padding`。
BOX_PROPS: tuple[str, ...] = ("height", "min-height", "min-width", "padding")

_CONTROL_TAGS = ("button", "input", "select", "textarea")


def _strip_media(css: str) -> str:
    """剥掉所有 `@media` 块（含 `prefers-color-scheme` 那个），只留基础规则。

    用花括号配平，不用正则截断——`@media` 块里有嵌套规则，正则截到第一个 `}` 会把
    后面整段基础规则一起吃掉。**这是本文件最危险的一处**：吃多了不报错，只会让基础
    规则变小，于是后面所有 `not in base` 断言**真空通过**。所以校准用例必须验证
    "剥完还剩 `.cards` / `.sidebar` / `button.small` 三条"，而不是用一个长度比例。
    """
    out: list[str] = []
    index = 0
    while True:
        match = re.compile(r"@media[^{]*\{").search(css, index)
        if match is None:
            out.append(css[index:])
            return "".join(out)
        out.append(css[index:match.start()])
        depth = 0
        closed = False
        for cursor in range(match.end() - 1, len(css)):
            if css[cursor] == "{":
                depth += 1
            elif css[cursor] == "}":
                depth -= 1
                if depth == 0:
                    index = cursor + 1
                    closed = True
                    break
        if not closed:
            return "".join(out)


def _base_rules(css: str | None = None) -> dict[str, dict[str, str]]:
    """基础规则（`_strip_media` 之后）→ {选择器: {属性: 值}}。

    `@keyframes fade` 会残留下来：它内部只有 `from` / `to` 两帧，`_rules` 会把这两个
    词当成"选择器"。这不影响控件快照（尾 token 不是控件名），但校准用例要把它摆到
    明面上——否则下一个人看到 `from` 会以为解析器坏了。
    """
    return _rules(_strip_media(_stylesheet() if css is None else css))


def _control_selectors(rules: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """从规则里挑出**控件**（button / input / select / textarea）的盒声明。

    收录范围**只由选择器决定**，与"盒是不是空的"无关：空盒 `{}` 也是真实信息
    （「这条控件选择器在基础规则里没有盒声明」）。若用 `if box` 过滤掉，**这条事实
    就不再被断言**：今后新加一条不带盒声明的控件规则，既不在 expected 也不在 actual，
    两边都空 → 绿。留着空盒，它会以 `extra` 出现。

    排除靠两个机制，各自管的东西不同：
      · **尾 token 不是控件名** → 排掉 `.sidebar nav button .ico`（`:60`，17px 图标盒）
        与 `th, td`（`:173`，带 `padding`）。这两条**盒不空**，只能靠选择器排除。
      · **伪元素** → 排掉 `.sidebar nav button.active::before`（`:63`）。

    判定取**最后一个逗号分段的最后一个 token**，不是子串包含：`.sidebar nav button .ico`
    含 `button`，子串包含会把它收进来。
    """
    found: dict[str, dict[str, str]] = {}
    for selector, declarations in rules.items():
        tail = selector.split(",")[-1].strip()
        if not tail or "::" in tail:
            continue
        token = re.split(r"[.:#\[]", tail.split()[-1])[0]
        if token not in _CONTROL_TAGS:
            continue
        found[selector] = {
            prop: declarations[prop] for prop in BOX_PROPS if prop in declarations
        }
    return found


def _parent_classes(html: str, child_tag: str, element_id: str) -> list[str]:
    """`element_id` 的**直接父级** `div` 的 class 列表；取不到返回 `[]`。

    只认"`div` 紧邻子元素"这一种形状。返回空列表时调用方**必须**先做阳性对照，
    否则 `"x" in []` 恒假，守卫会真空通过。
    """
    match = re.search(
        rf'<div[^>]*\bclass="([\w\- ]+)"[^>]*>\s*<{child_tag}\b[^>]*\bid="{element_id}"',
        html,
    )
    return match.group(1).split() if match else []


#: 图表宽度的**承载者**可能的写法。守卫不能只认实现方恰好选的那种——那就是
#: "依赖实现的写法"（M15 上刚否掉的那种）。三种都认：
#:   `#lineChart`（逐 id）· `.charts svg`（整组）· `.chartscroll svg`（滚动容器内）
CHART_SELECTOR_FRAGMENTS: tuple[str, ...] = (".chartscroll",)


def _owns_chart(selector: str, chart_id: str) -> bool:
    """这条规则是不是在给某张图定宽度。

    放宽接受集的代价是「承载者变多」，所以调用方**必须**同时具备另外两条：
    ① 非 px 值直接判红（不能靠 `if re.search` 过滤掉）；② 比**集合**而不是第一条。
    没有这两条，承载者一多，"只验了其中一个"就会静默通过。
    """
    return chart_id in selector or any(
        fragment in selector for fragment in CHART_SELECTOR_FRAGMENTS
    )


def _function_body(name: str) -> str:
    """取 `function name(...) { … }` 的正文（花括号配平）；函数不存在返回 `""`。

    ⚠️ **仅适用于无默认参数的函数**。签名里有 `{}` 默认值（`opts = {}`）时，
    第一个 `{` 属于默认参数而不是函数体，本函数会返回**半截正文**——它不报错，
    只会让后面所有 `in body` 断言在短文本里找字符串：绿的时候一文不值，
    红的时候指错地方。那种签名请用 `tests/jssource.py` 的 `declaration_block()`。
    """
    js = JS_PATH.read_text(encoding="utf-8")
    match = re.search(rf"function\s+{name}\s*\([^)]*\)\s*\{{", js)
    if match is None:
        return ""
    depth = 0
    for cursor in range(match.end() - 1, len(js)):
        if js[cursor] == "{":
            depth += 1
        elif js[cursor] == "}":
            depth -= 1
            if depth == 0:
                return js[match.end():cursor]
    return ""


def _decorated_test_names(source: str) -> set[str]:
    """源码里**挂了 `xfail` 标记的用例名**集合。

    按"装饰器在行首、其后第一个 `def test_`"配对，不数总数——总数红的时候只说两个数字，
    名字红的时候直接说是谁。

    这里不含自指陷阱：本函数里那串标记文本是 `startswith()` 的参数，**不在行首**，
    所以它不会被自己数进去（搜串式写法之所以永不 XPASS，正是因为它把被搜的串写在了行首）。
    """
    names: set[str] = set()
    pending = False
    for line in source.splitlines():
        if line.startswith("@pytest.mark.xfail"):
            pending = True
        elif pending and line.startswith("def test_"):
            names.add(line[len("def ") :].split("(")[0].strip())
            pending = False
    return names


def test_phone_breakpoint_exists_and_is_declared_after_the_860_one() -> None:
    """第 1 条：560 档存在，且排在 860 档**之后**。

    **阳性对照**：解析器必须先在这份文件里看见 1100 与 860 两档、且顺序是 1100 在前
    ——这是当前已知正确的状态。看不见，说明解析器坏了，后面"没找到 560"的结论不可信。

    为什么顺序要单独守：CSS 同优先级后写的赢。560 档写在 860 档前面，则 860 档里
    与它冲突的规则会盖掉它，而 860 档的规则是给平板写的。
    **这个错在 375 和 800 上都不出现，只在 500 这类同时命中两档的宽度上出现。**
    """
    blocks = _media_blocks(_stylesheet())
    widths = [width for width, _, _, _ in blocks]

    assert 1100 in widths and 860 in widths, (
        f"阳性对照失败：解析器没在样式表里看见 1100/860 两档（实际找到 {widths}）。"
        "先怀疑解析器，不要怀疑断点。"
    )
    assert widths.index(1100) < widths.index(860), (
        f"阳性对照失败：1100 档本应在 860 档之前（实际顺序 {widths}）。解析器顺序错了。"
    )

    assert PHONE_BREAKPOINT in widths, (
        f"缺少 {PHONE_BREAKPOINT}px 断点（现有 {widths}）。"
        f"手机档不存在 ⇒ 560 以下的布局完全走 860 档的平板规则。"
    )
    assert widths.index(PHONE_BREAKPOINT) > widths.index(860), (
        f"{PHONE_BREAKPOINT}px 档写在了 860px 档之前（实际顺序 {widths}）。"
        "同优先级后写的赢，860 档会盖掉它——而 860 档的规则是给平板的。"
        "这个错在 375 和 800 上测不出来，只在 500 左右的宽度上错。"
    )


def test_cards_are_single_column_in_the_phone_breakpoint() -> None:
    """第 2 条：560 档内 `.cards` 是**单列**（1 条轨道）。

    **阳性对照**：同一个 `_track_count()` 必须在 1100 档的 `.cards` 上数出 2 条轨道
    ——那是本文件里已知存在、且已知是两列的规则。若它在该处数不出 2，
    这条守卫对"1 还是 2"根本没有分辨力。

    **为什么数轨道数而不是匹配字符串**：`1fr`、`minmax(0, 1fr)`、`100%` 都是单列，
    `repeat(1, ...)` 也是；写成文本匹配就会把等价写法判成失败。反过来
    `repeat(2, minmax(0, 1fr))` 里没有"2 列"这几个字，文本匹配也抓不到它是两列。
    """
    blocks = _media_blocks(_stylesheet())

    wide_body = _block(blocks, 1100)
    assert wide_body is not None, "阳性对照失败：找不到 1100 档，无法证明轨道计数器可用"
    wide_rules = _rules(wide_body)
    assert ".cards" in wide_rules, (
        f"阳性对照失败：1100 档里没有 `.cards` 规则（该档现有选择器 {sorted(wide_rules)}）"
    )
    assert _track_count(wide_rules[".cards"]["grid-template-columns"]) == 2, (
        "阳性对照失败：1100 档的 `.cards` 已知是两列，"
        f"但计数器数出 {_track_count(wide_rules['.cards']['grid-template-columns'])} 条轨道。"
        "先修计数器，再谈 560 档。"
    )

    phone_body = _block(blocks, PHONE_BREAKPOINT)
    assert phone_body is not None, f"缺少 {PHONE_BREAKPOINT}px 档，第 2 条无从谈起"
    phone_rules = _rules(phone_body)
    assert ".cards" in phone_rules, (
        f"{PHONE_BREAKPOINT} 档里没有 `.cards` 规则（该档现有选择器 {sorted(phone_rules)}）。"
        "缺这条 ⇒ 手机上仍然是 860 档的两列，每格只有 160px 左右。"
    )
    tracks = _track_count(phone_rules[".cards"]["grid-template-columns"])
    assert tracks == 1, (
        f"{PHONE_BREAKPOINT} 档的 `.cards` 是 {tracks} 列，应为 1 列"
        f"（实际值 {phone_rules['.cards']['grid-template-columns']!r}）。"
    )


def test_base_control_box_is_unchanged() -> None:
    """3a：基础规则里的**控件盒快照**——移动端改动不许波及桌面布局。

    **不挂 xfail**：它的对象是基础规则，560 档整段写进 `@media`，基础区一个字节都不该动，
    所以它今天就是绿的。它是 base 区的**回归锁**，不是预登记。

    它红了有三种解释，都要人看一眼：
      ① 有人改了基础控件的尺寸 → 桌面端按钮/输入框跟着变，而**桌面端不会有人报这个 bug**；
      ② `BOX_PROPS` / `_control_selectors` 被改了 → 改的是**排除与记录范围**（见常量注释）；
      ③ 快照文件与 CSS 不同步 —— 这种情况**表可能对、也可能错**，判据不是"谁读过"：
         · **值转录**（`button.small` 的 `28px` / `0 10px`）：这一格已经关了。表由
           `scripts/gen_control_box_snapshot.py` 生成，机器读出 20 条并与最初的手抄表
           逐条逐值一致。手抄版本的历史价值只剩「它证明了当时没抄错」。
         · **条目选择**（哪些选择器算控件、哪些属性进 `BOX_PROPS`、尾 token 怎么切、
           空盒收不收）：这一格**仍然开着**，而且性质变了——不是"抄错"，是
           **「收录规则本身对不对」**。机器跑通只说明规则被一致地执行了，不说明规则对。
           要改它，改的是判定口径，不是数据。

    顺序 ①②③：表与 CSS 里，会被改的是前两个。

    ⚠️ **覆盖面只到 `BOX_PROPS` 的四项**（`height` / `min-height` / `min-width` /
    `padding`）。基础区加 `font-size` / `margin` / `border-radius` 同样会改桌面观感，
    **本条不会红**。丢掉它们的是 `_control_selectors` 循环尾部这一行——注意它遍历的是
    `BOX_PROPS` 而不是 `declarations`：
        found[selector] = {prop: declarations[prop] for prop in BOX_PROPS if prop in declarations}
    这是**第四层，n=0**：上面三层问的都是"规则执行得对不对"，没有一层问"覆盖得够不够"，
    所以再多的人读、再多次机器执行都发现不了它。扩 `BOX_PROPS` 是唯一扩大覆盖面的办法，
    而扩它会让声明里含该属性的那些条目 `box` 多一个键、`changed` 把它们列出来——**那是
    预期的第一次红，不是解析器坏了**；具体几条取决于 `button.*` 那段基础声明，本条不给数字。

    快照保留 13 条空盒是有意的：空盒是真实信息（「没有盒声明」），机制与代价见
    `_control_selectors` 的 docstring，这里不重复。
    """
    parsed = _control_selectors(_base_rules())
    actual = {_norm(selector): box for selector, box in parsed.items()}

    # 注：上面那次 `_norm` 是**第二道网，今天恰好是恒等变换**——`_rules()` 建 key 时已经
    # 归一化过，所以 `parsed` 的 key 已是唯一形式（**主防线在那里**）。留这一道只为一种
    # 情况：上游哪天松了，两种写法会在这儿塌成一条、丢掉先写那条的声明，于是 `changed`
    # 红，而不是静默。

    extra = sorted(set(actual) - set(BASE_CONTROL_BOX))
    missing = sorted(set(BASE_CONTROL_BOX) - set(actual))
    assert not extra and not missing, (
        "基础控件盒的**选择器集**变了。\n"
        f"  多出：{extra}\n"
        f"  少了：{missing}\n"
        f"  解析器实际输出：{actual!r}\n"
        "三种原因，按这个顺序查：\n"
        "  ① 你碰了基础区（真错）→ 改回 CSS；\n"
        "  ② `BOX_PROPS` / `_control_selectors` 被改了 → 红色来自**记录范围**变了，"
        "不是 CSS 变了，改回解析器；\n"
        "  ③ 表抄错了（transcription 错）→ 对照 CSS 原文逐行核这个"
        "选择器的声明，只改表里那一行。参照系是 CSS 原文，不是本消息打印的 actual"
        "——拿 actual 当 expected，这条断言就成了同义反复。\n"
        "③ 的剩余风险按层算，不按「几个人看过」算：值抄错 n=3（三份独立抄写，基本压掉）；"
        "条目选错 n=1（三份同源于同一套规则）；规则本身对不对 n=0（机器一次没跑过）。"
        "所以 ③ 不能默认排除。判 ① 还是 ② 只需一条命令："
        "`git diff dashboard/index.html` 的基础区（`<style>` 之后到第一个 `@media` 之前）"
        "有没有改动。"
    )

    changed = {
        selector: (BASE_CONTROL_BOX[selector], actual[selector])
        for selector in BASE_CONTROL_BOX
        if BASE_CONTROL_BOX[selector] != actual[selector]
    }
    assert not changed, (
        "控件盒的**声明值**变了（选择器: (原, 现)）：\n"
        f"  {changed}\n"
        "这些值决定桌面端控件的实际尺寸，改它们会让桌面布局跟着变。\n"
        "判法取证据，不取先验：先跑 `git diff dashboard/index.html`，再看变了的值的**形状**。\n"
        "  · 值是「本该被过滤掉的属性」（`padding-right` 被当成 `padding`、`width` 混进盒、"
        "`min-width: auto` 没被拦下）→ 解析规则错了，改 `BOX_PROPS` / 精确匹配；\n"
        "  · 值是一个像样的设计改动（`36px`→`32px`、`0 15px`→`0 12px`）→ 基础区被动过，"
        "改回 CSS。\n"
        f"（对照的是 {SNAPSHOT_PATH.name}，由 scripts/gen_control_box_snapshot.py 生成。"
        "若确认基础区是有意改动，跑那个脚本的 --write 更新快照——"
        "不要手改 JSON：手改会被 test_control_box_snapshot_is_reproducible 抓住。）"
    )


def test_touch_targets_are_declared_in_the_phone_breakpoint() -> None:
    """3b：560 档里，四个触控目标都必须有**至少 44px** 的 `min-height`。

    只判**存在性**。原设计还判「每一处 `44px` 都在 `@media` 内」，那条从第一天起就是假的
    ——基础规则里本来就有 `min-height`（`textarea` `:149` 是 64px、`.login` `:183` 是 calc）。
    「基础规则不许出现 44px」这个**前提**改由校准用例守：它今天绿，语义一变先红在那里。

    守 `min-height` 而不是 `height`：`height` 会被内容撑破，`min-height` 才是下限保证。
    判「至少 44」而不是「等于 44」：`button.block` 是 48px，那也是合格。
    **凡是「够不够」的问题写成 `==`，守卫就变成了反对改进的机关**——把按钮从 48 提到 56
    是改进，而 `== 44` 会判它失败。
    """
    phone_body = _block(_media_blocks(_stylesheet()), PHONE_BREAKPOINT)
    assert phone_body is not None, (
        f"缺少 {PHONE_BREAKPOINT}px 档。3b 判的是「窗口内至少 44px」，窗口都没有就无从谈起。"
    )
    phone_rules = _rules(phone_body)

    too_small: list[str] = []
    for selector in TOUCH_TARGETS:
        value = phone_rules.get(selector, {}).get("min-height", "")
        match = re.fullmatch(r"(\d+)px", value.strip())
        if match is None or int(match.group(1)) < 44:
            too_small.append(f"{selector}（min-height: {value or '缺失'}）")

    assert not too_small, (
        f"这些触控目标在 {PHONE_BREAKPOINT} 档里达不到 44px：{too_small}。\n"
        f"该档现有选择器：{sorted(phone_rules)}\n"
        "44px 是触控下限；低于它手指点不中，而桌面上完全看不出来。"
    )


def test_chart_min_width_matches_its_viewbox() -> None:
    """第 4 条：`#lineChart` / `#barChart` 的 `min-width` **等于** `viewBox` 宽，
    且空态文案仍画在 viewBox 的水平中点上。

    `viewBox` 决定用户单位到像素的缩放，`min-width` 决定容器不挤压它。只改一个就会
    重新引入缩放，而**缩放在屏幕上不可见**——字小了一点，没人当成 bug 报。

    **阳性对照**：先证明 `viewBox` 解析得到、两图一致、且是偶数（空态坐标是它的一半）。

    三条会**静默吞掉**的路径，逐一堵掉：
      ① `min-width: auto`（「窄屏别横向滚了」，这是最自然的一行）提取不到 px。若用
         `if re.search(...)` 过滤，这条被跳过，只剩基础规则那条 → 绿。改为**直接判红**。
      ② 只比 `widths[0]`：媒体里再写一条不同值，`[620, 320]` 的第一条仍是 620 → 绿。
         改为比**集合**，封住「少了某个**值**」和「同一个量有两个不同值」这两件事。
         但它**封不住**「少了某**张图**」：只写 `#lineChart` 一条，`#barChart` 照旧被压扁。
         即**值的集合**不等于**覆盖的集合**。修法见 1c；在那之前本条绿不代表两图都有 min-width。
      ③ 只看 media 不看 base：今天两边是**合并后**判的（`rules = {**_base_rules(), **_rules(phone_body)}`）。
         合并的语义是**同 key 时 560 档覆盖基础区**，所以「基础区写了另一个值」这件事
         今天**看不见**。这不是设计，是本条的缺口（修法：按两档分开收）。
         **在它修好之前，本条绿不代表基础区没写 `min-width`。**

    承载者的**接受集**只有两种：`#lineChart` / `#barChart`（逐 id），以及 `.chartscroll`
    （滚动容器内），见 `_owns_chart()`。放宽是必须的：只认实现方恰好选的那种写法，就会在
    另一种**同样合法**的写法上假红；而假红比漏判更贵——它会把下一个人引去改一个没坏的地方。

    但**不是所有写法都合法**：`.charts` 曾经在集内，已去掉。它是 grid 容器，撑开它会把
    `.chartscroll` 和 svg 一起撑到 620，于是滚动容器根本不需要滚——横滚被推回 `<body>`，
    那正是守卫 5 要防的事。所以它不是"另一种合法写法"，是"另一种错法"。

    ⚠️ **本守卫绿，不代表图表不缩放。** 它只验 ≤560 档里 `min-width` 的声明等于 `viewBox` 宽。
    按 `:86` `:92-93` `:105` `:129` `:255` `:269` `:271` 的原文推算，今天仍有两个区间在缩：

      · **561–677px**：单列，可用宽 503–619 → 缩放比 **0.81–1.00**，仍在缩；
      · **1101–1630px**：双列，每图轨道 357–625 → **0.58–1.00**，v=1101 时最难看，**0.58**。

    而且 **1100 → 1101 一个像素，缩放比从 1.24 掉到 0.58**：跨过那条边界 `.charts` 从 1fr
    变成两列、宽度砍半，而 `min-width` 两端都不管。修它要改 `.charts` 的桌面布局，属
    0.2.2「图表响应式重画」，不在 4-3 范围。

    写这句是因为：不写，下一个人看见「守卫 4 绿」就会以为缩放问题解决了——
    **而我们确实刚把它记成"已解决"过一次。**
    """
    html = HTML_PATH.read_text(encoding="utf-8")
    viewboxes: dict[str, int] = {}
    for chart_id in CHART_ELEMENTS:
        match = re.search(
            rf'<svg[^>]*\bid="{chart_id}"[^>]*\bviewBox="0 0 (\d+) \d+"', html
        )
        assert match is not None, (
            f"阳性对照失败：解析不到 `#{chart_id}` 的 `viewBox`（格式应为 `0 0 <宽> <高>`）"
        )
        viewboxes[chart_id] = int(match.group(1))

    assert len(set(viewboxes.values())) == 1, (
        f"两张图的 viewBox 宽度不一致：{viewboxes}。min-width 只能写一个值，"
        "宽的那个会被压。"
    )
    baseline = next(iter(viewboxes.values()))
    assert baseline % 2 == 0, (
        f"viewBox 宽 {baseline} 不是偶数，空态文案的居中坐标不可能是它的半宽。"
    )

    phone_body = _block(_media_blocks(_stylesheet()), PHONE_BREAKPOINT) or ""
    rules = {**_base_rules(), **_rules(phone_body)}

    values: set[int] = set()
    non_px: list[str] = []
    # 这个集合之所以恰好等于 `{baseline}`，**一半靠实现、一半靠下面这个条件足够窄**：
    # 基础区还有 `:140 input, select, textarea { min-width: 130px }` 与
    # `.shell { min-width: 0 }`（`:76`），它们都不命中 `_owns_chart()`。
    # 若哪天有人把条件放宽成 `"min-width" in declarations`，{0, 130, 620} 会立刻混进来判红——
    # 那时要动的是这个条件，不是断言。
    for selector, declarations in rules.items():
        if "min-width" not in declarations:
            continue
        if not any(_owns_chart(selector, chart_id) for chart_id in viewboxes):
            continue
        value = declarations["min-width"]
        match = re.fullmatch(r"(\d+)px", value.strip())
        if match is None:
            non_px.append(f"{selector}（min-width: {value}）")
        else:
            values.add(int(match.group(1)))

    assert not non_px, (
        f"这些图表规则的 min-width 不是像素值：{non_px}。\n"
        "写成 auto / 100% 等于把图表从「不被挤压」改回「跟随容器」——缩放回来了，"
        "而它不可见：坐标轴文字只是小了一点。"
    )
    assert values == {baseline}, (
        f"图表 min-width 取值是 {sorted(values)}，viewBox 宽是 {baseline}。\n"
        "必须恰好一个值且与 viewBox 相等：少了 ⇒ 窄屏被压扁；"
        "多了 ⇒ 某处写了另一个值盖住它。"
    )

    # 空态文案必须仍画在水平中点上。特征用 `text-anchor="middle"`，**不是** `x="(\d+)"`：
    # `svgLine` 的 Y 轴 max/min 标签是 `x="6"`（`:769` / `:770`），没有 text-anchor。
    # 用裸 `x="(\d+)"` 会把它们一起抓进来，守卫就会红在「改 Y 轴左边距」这种无害改动上。
    for function_name in CHART_ELEMENTS.values():
        body = _function_body(function_name)
        assert body, f"阳性对照失败：取不到 `{function_name}` 的函数体"
        halves = {
            int(value)
            for value in re.findall(r'<text x="(\d+)"[^>]*text-anchor="middle"', body)
        }
        assert halves == {baseline // 2}, (
            f"`{function_name}` 里居中的字画在 {sorted(halves)}，"
            f"而 viewBox 宽 {baseline} 的中点是 {baseline // 2}。\n"
            "两个数必须联动：只改 viewBox 会让空态文案偏到一边。"
        )


def test_charts_scroll_inside_their_own_container() -> None:
    """第 5 条：每张图都要有 `overflow-x` 的滚动容器，且它就是 svg 的**直接父级**。

    `min-width` 只在「容器允许被撑开」时才起作用。父级是 `overflow: visible` 时，620px
    的 svg 会把整页撑宽——横向滚动条出现在 `<body>` 上，图本身一点没滚。手机上表现为
    「整页能左右拖动、顶栏跟着跑」。第 4 条保证图不被压扁，这一条保证被撑开的那部分
    **滚在容器里，不是滚在页面上**。

    **阳性对照**：`_parent_classes` 必须先对 `#latestTable` 取到已知父级。那个样本今天
    就在文件里（`:388`），而 `.chartscroll` 是本次要新增的——校准样本不许依赖被测对象。
    """
    html = HTML_PATH.read_text(encoding="utf-8")
    control = _parent_classes(html, "table", "latestTable")
    assert set(control) >= {"tablewrap", "tall"}, (
        f"阳性对照失败：`_parent_classes` 对已知样本取不到父级（实际 {control}）。"
        "先修解析器，再谈图表。"
    )

    # 空是**结构必然**，不是"读了一眼觉得空"：`:379` 的 svg 紧邻的前一个标签是 `</div>`
    # （收 `:378` 的 `.card-head`），而正则要求 `<div[^>]*class="…">` 后面直接跟 `<svg`——
    # `</div>` 里根本不含 `<div` 这个字面量（第 2 个字符是 `/`）。
    #
    # 这个区别不是抠字眼：阳性对照证明的是「解析器能用」，结构证明的是「这里确实没有」。
    # **「能用」+「结果为空」推不出「真的没有」**——中间那一跳要靠"这段 DOM 的形状不可能匹配"。
    # 本条两条证据都有，所以失败消息说"缺 wrapper"是有根据的。
    missing = [
        f"#{chart_id}"
        for chart_id in CHART_ELEMENTS
        if "chartscroll" not in _parent_classes(html, "svg", chart_id)
    ]
    assert not missing, (
        f"这些图没有 `.chartscroll` 父级：{missing}。"
        "没有它，620px 的 svg 会把整页撑宽，横向滚动条出现在 body 上。"
    )

    phone_body = _block(_media_blocks(_stylesheet()), PHONE_BREAKPOINT) or ""
    overflow = _rules(phone_body).get(".chartscroll", {}).get("overflow-x", "")
    assert overflow in ("auto", "scroll"), (
        f"`.chartscroll` 在 {PHONE_BREAKPOINT} 档里的 overflow-x 是 {overflow!r}，"
        "应为 auto 或 scroll。只有容器自己滚，页面才不会跟着滚。"
    )


# ---------------------------------------------------------------------------
# 校准：先证明解析器看得见**今天就已经存在**的东西
# ---------------------------------------------------------------------------
#
# 上面每条守卫都有一条"先看阳性对照，再断言"的顺序，但那是各管各的。这一条管的是
# **解析器本身**：它红了，上面所有"找不到 ⇒ 通过"的结论全部作废。
#
# 它**永不 xfail**。一个会 xfail 的校准用例等于没有校准。

#: 基础规则里今天就有、且必须被 `_control_selectors` 收进快照的 7 条（**有盒声明的那 7 条**）。
#: 这里只做**子集**断言：合法地给某条规则补一个盒属性不该让校准变红——
#: 校准用例最坏的失效方式是"解析器没坏，它却红了，于是下一个人去修解析器"。
#: 精确快照（含 13 条空盒）由守卫 3a 负责，两者分工不同。
KNOWN_CONTROL_SELECTORS: frozenset[str] = frozenset(
    {
        ".sidebar nav button",
        "button.primary, button.ghost",
        "button.small",
        "button.block",
        "input, select, textarea",
        "textarea",
        ".login-card input",
    }
)

#: 含控件字样、但**不是**控件盒的干扰项。三条排掉的机制各不相同，所以要分条列：
#: 前两条只能靠选择器（它们的盒不空），第三条靠 `::`。
NOT_CONTROL_SELECTORS: frozenset[str] = frozenset(
    {
        ".sidebar nav button .ico",
        "th, td",
        ".sidebar nav button.active::before",
    }
)

#: 3b 的触控目标：手机上真要点的四个。`button.block` 是 48px，> 44，所以不列。
#: 字符串必须与 `_rules()` **归一化之后**的选择器一字不差。
TOUCH_TARGETS: tuple[str, ...] = (
    ".sidebar nav button",
    "button.primary, button.ghost",
    "button.small",
    "input, select",
)

#: 图表元素 → 画它的函数。两侧都要用：`viewBox` 在标签上，空态坐标在函数体里。
CHART_ELEMENTS: dict[str, str] = {"lineChart": "svgLine", "barChart": "svgBars"}

#: `_function_body()` 的校准样本：一个存在、**无默认参数**、且**没有守卫用到它**的函数。
#: 选它是因为校准不该依赖被测对象——`svgTable` 不参与 4-3 的任何断言，
#: 所以它红/绿与"560 档有没有落"完全无关。
DEAD_WIDTH_FUNC = "svgTable"

#: 基础规则里的控件盒快照（**含 13 条空盒**）。
#:
#: **这份表由 `scripts/gen_control_box_snapshot.py` 生成，不是人抄的。**
#: 数据在 `tests/data/control_box_snapshot.json`，入库是为了让改动出现在 diff 里。
#:
#: 来历值得记一笔，因为它正好演示了「一致性样本量」怎么算错：
#: 这张表最早由三个人分别从 `dashboard/index.html` 原文读出来，看起来是三份独立核对。
#: 但「值有没有抄错」确实 n=3（各抄各的，错法独立），而「**哪些条目算控件**」是 n=1
#: ——三个人模拟的是同一套收录规则，一致性信息量为零。所以那次核对**压不住条目选错**。
#: 现在改成机器出表后，这一格被真跑过一次：机器读出 20 条，与手抄表逐条逐值一致。
#:
#: **更新它是一次带前置条件的动作，不是消红的手段**：
#:   ① 先 `git diff dashboard/index.html`，并对**每一个** diff 说出它为什么变；
#:   ② 说不出来 = 有真 bug，此时重跑生成脚本等于把发现抹掉，不要跑；
#:   ③ 说得出（解析规则修正，或 CSS 有意改动），才跑 `--write` 更新快照。
#:
#: 空盒 `{}` 是有意保留的：它说的是「这条控件选择器在基础规则里没有盒声明」。
#: 若用 `if box` 过滤掉，这条事实就不再被断言：今后**新加一条不带盒声明的控件规则**
#: 会既不在 expected 也不在 actual（两边都空 → 绿）。留着空盒，它会以 `extra` 出现。
SNAPSHOT_PATH: pathlib.Path = pathlib.Path(__file__).resolve().parent / "data" / "control_box_snapshot.json"


def _load_control_box_snapshot() -> dict[str, dict[str, str]]:
    """读快照文件里的 `boxes`。

    不在这里做「文件坏了就回落到空表」之类的兜底：**读不出来就该红**。
    回落会让「快照文件被删/被写坏」变成「所有条目都 extra」，红得莫名其妙；
    直接抛异常，消息里带路径，人一眼知道该跑 `--write` 还是该查 git。
    """
    if not SNAPSHOT_PATH.is_file():
        raise AssertionError(
            f"控件盒快照不存在：{SNAPSHOT_PATH.relative_to(SNAPSHOT_PATH.parents[2])}\n"
            "生成它：`.venv/bin/python scripts/gen_control_box_snapshot.py --write`"
        )
    payload = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    boxes = payload.get("boxes")
    if not isinstance(boxes, dict) or not boxes:
        raise AssertionError("快照文件里没有 boxes，或它是空的——文件被写坏了，重跑 --write")
    return boxes


BASE_CONTROL_BOX: dict[str, dict[str, str]] = _load_control_box_snapshot()

#: 尚未落地的守卫，**按名字登记**，不数总数。
#:
#: 为什么不用总数常量：标记数是**三段**的（6 → commit 2 摘 3 个 → 3 → commit 3 摘 2 个
#: → 1 → 生成表后 → 0）。一个要求"每次提交手工改一次"的断言，它的红有相当一部分落在
#: **代码是对的、常量没跟上**那一侧——而「红在正确代码上」是最坏的一种红，它训练人无视红。
#: 名字登记的好处：报错直接说「谁多标了 / 谁漏标了」，不用人去数；总数报错只会说两个数字。
#:
#: **现在是空集**：4-3 的 6 条预登记守卫已全部落地，快照表也已改成机器生成。
#: 保留这个空集而不是删掉常量，是因为它守的是「不许偷偷挂 xfail」——
#: 空集让 `test_mobile_guard_parser_is_calibrated` 里的逐名相等断言变成
#: 「装饰器集合必须为空」。将来谁再加一条 xfail 而不登记，会在那里红。
PENDING_GUARDS: frozenset[str] = frozenset()


def test_mobile_guard_parser_is_calibrated() -> None:
    """解析器校准：它必须**先看见今天已经存在的东西**，才配谈"没找到"。

    没有这一条，本文件所有"找不到 ⇒ 通过"的断言都等价于"我没找到 ⇒ 没问题"。
    它永不 xfail：红了就说明解析器坏了，此时上面几条守卫的结论全部不可信。
    """
    css = _stylesheet()
    base_css = _strip_media(css)
    base = _rules(base_css)

    # 1) 剥完 @media 还剩基础规则。用三个**独立幸存者**，不用长度比例：
    #    比例只会说"少了 40%"，说不出"少了哪一条"，而且会随样式表增长而腐坏。
    survivors = [
        selector for selector in (".cards", ".sidebar", "button.small") if selector in base
    ]
    assert len(survivors) == 3, (
        f"`_strip_media` 剥掉了基础规则，幸存的选择器只有 {survivors}。"
        "这会让后面所有 `not in base` 断言真空通过——**静默变绿**，不是红。"
    )

    # 2) 3b 的**前提**：基础规则里今天一个 `44px` 都没有。
    #    3b 只判「560 档里触控目标 ≥ 44px」，它**不管**基础规则。这个前提没人守的话，
    #    有人把 44px 写进基础规则时，3b 照样绿。
    assert not re.search(r"\b44px\b", base_css), (
        "基础规则里出现了 `44px`。这不是「守卫红了」，是**3b 的前提变了**。\n"
        "若是有意的（桌面端也要加高）：把本条改成快照式，并在 PR 里说明；\n"
        "若是漏的：把它挪进 `@media`。"
    )

    # 3) 控件解析器：看得见 7 条已知控件，且看不见 3 条干扰项。
    parsed = set(_control_selectors(base))
    assert parsed >= KNOWN_CONTROL_SELECTORS, (
        f"`_control_selectors` 漏了已知控件：{sorted(KNOWN_CONTROL_SELECTORS - parsed)}。"
        f"实际解析到 {sorted(parsed)}"
    )
    leaked = parsed & NOT_CONTROL_SELECTORS
    assert not leaked, (
        f"`_control_selectors` 把非控件盒收进了快照：{sorted(leaked)}。"
        "`.ico` 与 `th, td` 的盒不空，只能靠选择器排除。"
    )

    # 4) `_parent_classes` 取的是**直接父级**，不是祖先。
    html = HTML_PATH.read_text(encoding="utf-8")
    classes = _parent_classes(html, "table", "latestTable")
    assert set(classes) >= {"tablewrap", "tall"}, (
        f"`_parent_classes` 取不到已知父级（应含 tablewrap / tall）：{classes}"
    )
    assert "card" not in classes, (
        f"`_parent_classes` 返回了祖先的 class（{classes}）：它应当只返回直接父级。"
        "取到祖先会让守卫 5 在真实父级不存在时也通过。"
    )

    # 5) `@keyframes` 的 `from` / `to` 会残留成"选择器"。把它摆到明面上。
    #    读原文推得 2（`@keyframes fade` 单行、无百分比帧），上界 3 只留一帧余量。**未执行**——本守卫自落盘起一次没跑过。
    stray = [
        selector for selector in base if re.fullmatch(r"[\d.]+%|from|to", selector.strip())
    ]
    assert len(stray) <= 3, (
        f"基础规则里出现 {len(stray)} 个类似 keyframes 帧的选择器：{stray[:5]}。"
        "远多于 2 说明 `_rules` 在这个形状上不可靠，控件快照要改成只取已知选择器。"
    )

    # 6) `_function_body` 取得到已知函数，且**花括号配平**。不配平就是「半截正文」——
    #    它不报错，只会让后面所有 `in body` 断言在短文本里找串。用配平而不是字符数：
    #    字符数是个会随实现改动而腐坏的魔数，配平是结构性质。
    body = _function_body(DEAD_WIDTH_FUNC)
    assert body, f"`_function_body({DEAD_WIDTH_FUNC!r})` 返回空——函数名变了就修这里"
    assert "viewBox" in body, (
        f"`{DEAD_WIDTH_FUNC}` 的正文里没有 `viewBox`，`_function_body` 大概取错了函数"
    )
    open_count = body.count("{")
    close_count = body.count("}")
    assert open_count == close_count, (
        f"`{DEAD_WIDTH_FUNC}` 的正文花括号不配平（开 {open_count} / 闭 {close_count}）："
        "这是「半截正文」的典型特征——断言会在短文本里找串，绿的时候一文不值。"
    )

    # 7) 挂 xfail 的用例集必须与 `PENDING_GUARDS` **逐名相等**。不数总数：
    #    标记数是三段的（6 → 摘 3 个 → 3 → 摘 2 个 → 1 → 生成表后 → 0），
    #    总数断言会红在「代码对、常量没跟上」那一侧，而名字断言直接说是谁。
    source = pathlib.Path(__file__).read_text(encoding="utf-8")
    decorated = _decorated_test_names(source)
    assert decorated == set(PENDING_GUARDS), (
        "挂 xfail 的用例与 PENDING_GUARDS 不一致。\n"
        f"  多标了（未登记）：{sorted(decorated - set(PENDING_GUARDS))}\n"
        f"  该标没标（已登记）：{sorted(set(PENDING_GUARDS) - decorated)}\n"
        "摘标记时**同时**从 PENDING_GUARDS 删掉同名条目——两边同进同退。\n"
        "若差集里出现一个你不认识的函数名，多半是改了函数名却没改这里。"
    )


def test_control_box_snapshot_is_reproducible() -> None:
    """快照表必须能由生成脚本**逐字重现**。

    这条守的不是「CSS 有没有变」（那是 3a），而是**「这份表有没有被人手改过」**——
    两个不同的动作：
      · 改 CSS → 3a 红（表与解析不一致）；
      · 直接改快照文件绕过 3a → 这条红（重跑脚本产不出手改后的内容）。

    为什么不是同义反复：3a 比的是「内存里的解析结果 vs 快照」，这条比的是
    **「磁盘上的文件 vs 重新生成的文件」**。前者发现不了「两个都改了、改得一致」，
    后者能——因为生成脚本不读快照，只读 CSS。

    为什么用 `subprocess` 而不是直接 import 脚本：脚本的 `--check` 是它对外承诺的
    唯一入口，直接调函数会绕过「文件编码、JSON 序列化、缩进」这些真实路径。
    一条只测内部函数的断言，会在序列化变化时全绿，而人跑命令行时拿到不同的文本。
    """
    script = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "gen_control_box_snapshot.py"
    assert script.is_file(), (
        "缺少 scripts/gen_control_box_snapshot.py——快照表必须有一个可重复运行的产出方式，"
        "否则它退回成「人抄的表」，而人抄表压不住「条目选错」（三个人的样本量是 1，不是 3）"
    )
    result = subprocess.run(
        [sys.executable, str(script), "--check"],
        capture_output=True, text=True, cwd=str(script.parents[1]),
    )
    assert result.returncode == 0, (
        "快照无法重现：\n"
        f"{result.stdout}{result.stderr}\n"
        "先看 `git diff dashboard/index.html`：\n"
        "  · 基础区改了且是有意的 → 跑 `--write` 更新快照，并在提交信息里说明为什么；\n"
        "  · 基础区没改 → 有人手改了快照文件，或解析规则被动过。两种都不是表的错。"
    )
