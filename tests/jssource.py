"""看板源码的**文本侧**工具：读脚本、剥注释、取函数体、取 i18n 键。

为什么单独一个模块：这类"按文本断言源码"的守卫已经出现在两个消费者里
（`test_v020_units.py` 与 `test_v020_dashboard_b4.py`），而它们各自抄一份剥注释函数
是**同一类病的复发**——同一条规则多处实现，改一处漏两处。

这里只做文本处理，**不跑 node**。跑 node 的唯一入口是 `tests/jsunits.py`
（引擎 `tests/js/dashboard_units.cjs`）。两台机器两个职责：
  · 本模块：把 `index.html` 里的源码**取出来**（纯文本，好读、好测）
  · `jsunits`：把源码**跑起来**拿 JSON（笨适配层，不做判断）

剥注释这件事的坑（都踩过，写在这里免得下一个人重踩）：
  · `/*.*?*/` 正则版遇到注释里再出现 `/*` 会配错对，之后整段代码被当注释吃掉；
    实测把 `async function loadDashboard` 整块吞了，于是"裸调用守卫"报出一个
    **并不存在**的缺失函数。
  · 朴素状态机不认**正则字面量**：`esc()` 里的 `.replace(/[&<>"']/g, …)` 那个 `'`
    会让它误判字符串开始、整份文件失步（实测残留 41 行注释没剥掉）。
  · 所以这里用最小状态机 + "上一个有效字符是运算符/括号/开头才算正则起始"的经典启发式。
"""
from __future__ import annotations

import pathlib
import re

ROOT: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent
DASHBOARD: pathlib.Path = ROOT / "dashboard" / "index.html"


def dashboard_path() -> pathlib.Path:
    """看板文件路径（消费者需要读原始 HTML 做"零外链"之类的全文断言）。"""
    return DASHBOARD


def script_text(path: pathlib.Path | None = None) -> str:
    """看板的**唯一**脚本块内容，跟随 `<script src>` 读外部文件。

    rc5 起看板拆成 `index.html` + `app.js` + `app.css`：外壳只剩
    `<script src="app.js"></script>`。这里必须跟随 src，否则拿到的 inline 是空串，
    下游所有"按文本断言源码"的守卫会在空字符串上做断言——那比报错更糟：
    断言 `not in` 全部真、断言 `in` 全部假，而报错信息会指向"函数没了"。
    """
    base: pathlib.Path = path or DASHBOARD
    text: str = base.read_text(encoding="utf-8")
    blocks: list[tuple[str, str]] = re.findall(
        r'<script(?:\s+src="([^"]+)")?\s*>(.*?)</script>', text, re.S
    )
    assert len(blocks) == 1, f"预期只有一个脚本块，实际 {len(blocks)}"
    src, inline = blocks[0]
    if not src:
        return inline
    assert not re.match(r"^[a-z]+:|^//", src, re.I), f"看板脚本不得引用外部 URL: {src}"
    target: pathlib.Path = (base.parent / src).resolve()
    assert target.is_file(), f"<script src={src!r}> 指向的文件不存在: {target}"
    return target.read_text(encoding="utf-8")


def strip_comments(source: str) -> str:
    """剥掉 `/* */` 与 `//` 注释，**但不动字符串和正则字面量里的内容**。"""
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


def code_text(path: pathlib.Path | None = None) -> str:
    """剥好注释的脚本源码（文本类断言都基于它）。"""
    return strip_comments(script_text(path))


def _body_brace(source: str, start: int) -> int:
    """从 `signature` 的起点往后找**函数体**的开花括号。

    不能直接用 `source.index("{", start)`：`function f(opts = {}) {` 这句里
    第一个 `{` 是**默认参数**的那个空对象字面量。按它配平，`declaration_block()`
    会在 `= {}` 的 `}` 处收尾，返回的"整块"只有签名加几个字符——
    于是所有基于它取函数体的断言都变成"在一段被截断的文本里找字符串"，
    **红的原因与产品无关，绿的时候也没验任何东西**。

    正确判据：括号深度为 0 时的第一个 `{` 才是函数体（`const X = {` 没有括号，
    第一个 `{` 就是它）。字符串与模板字面量里的花括号不算。
    """
    index: int = start
    parens: int = 0
    quote: str = ""
    while index < len(source):
        char: str = source[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "\"'`":
            quote = char
            index += 1
            continue
        if char == "(":
            parens += 1
        elif char == ")":
            parens -= 1
        elif char == "{" and parens <= 0:
            return index
        index += 1
    raise AssertionError(f"从 {source[start:start + 60]!r} 起找不到函数体的开花括号")


def declaration_block(source: str, signature: str) -> str:
    """从 `const X = {` / `function f() {` 之类的签名起做花括号配平，取出整块（含签名）。

    配平时**跳过字符串与模板字面量**：`"}"` 这种字面量在 UI 文案里是有的，
    按裸字符数会让配平提前结束、返回半截函数。
    """
    start: int = source.index(signature)
    brace: int = _body_brace(source, start)
    depth: int = 0
    index: int = brace
    quote: str = ""
    while index < len(source):
        char: str = source[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "\"'`":
            quote = char
            index += 1
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start : index + 1]
        index += 1
    raise AssertionError(f"{signature} 的花括号没有配平")


def function_body(source: str, signature: str) -> str:
    """取出整个函数（含签名行）。"""
    return declaration_block(source, signature)


def i18n_keys(source: str, language: str) -> set[str]:
    """`I18N.<language>` 这一层声明的键名集合。

    为什么不用 `^\\s*(\\w+):` 按行解析：`yes: "是", no: "否",` 一行两个键，按行只能抓到
    第一个——实测 `no` / `saved` 等 27 个键被误报成缺失。这里按"花括号深度 + 字符串状态"
    走一遍，取第 1 层里的 `标识符:`。**调用方必须配阳性对照**（断言一个已知存在的键
    确实被找到），否则解析器坏了会表现为"全部通过"。
    """
    block: str = declaration_block(source, "const I18N = {")
    marker: str = f"\n  {language}: {{"
    start: int = block.index(marker) + len(marker) - 1
    keys: set[str] = set()
    depth: int = 0
    index: int = start
    quote: str = ""
    while index < len(block):
        char: str = block[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "\"'`":
            quote = char
            index += 1
            continue
        if char == "{":
            depth += 1
            index += 1
            continue
        if char == "}":
            depth -= 1
            if depth == 0:
                break
            index += 1
            continue
        if depth == 1 and (char.isalpha() or char in "_$"):
            match = re.match(r"[A-Za-z_$][\w$]*", block[index:])
            assert match is not None
            name: str = match.group(0)
            tail: str = block[index + len(name) :]
            if tail.lstrip().startswith(":"):
                keys.add(name)
            index += len(name)
            continue
        index += 1
    return keys
