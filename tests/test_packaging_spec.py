"""打包规格（`energy-ems.spec`）的守门测试：纯字符串／纯结构断言，不依赖平台。

这个文件存在的理由，是一次**在 macOS 上永远复现不了**的现场缺陷：

    rc1 打出来的 Windows 包，S7 一读就报
      「can't find snap7 shared library. This probably means you are installing
        python-snap7 from source」
    而源码运行、CI（linux/macos 上跑 pytest）全都正常。

根因在 spec 的一行里：

    binaries.append((str(_cand), "snap7"))        # ← 目标目录
                        应该改成 "snap7/lib"

python-snap7 的 `snap7.common._find_in_package()` 写死了
`Path(snap7 包目录) / "lib" / <lib名>`。打进 `_internal/snap7/snap7.dll` 时它找不到。
更麻烦的是 `error_text()`（把错误码翻成人话）也要走 `load_library`，于是
**任何一次读失败**都会变成那句「你可能在从源码安装」，把真实原因
（如 DB 不存在时的 `CPU : Item not available`）完全盖掉。

为什么这里用字符串断言而不是「打个包跑一下」：真正的验证需要 Windows + PyInstaller
+ 一台 PLC，任何一项缺了就测不了，而**测不了的检查等于没有**。字符串断言弱，
但它 100% 可执行、不依赖平台、能在每次 CI 上跑——它守的是「那一行有没有被改回去」，
而这个缺陷的形态恰好就是「一行被改回去」。**这种「缺陷修复点是一个字面量」的场景，
字面量断言就是对的粒度**；追求「更真实的测试」的结果通常是什么都不测。
"""
from __future__ import annotations

import pathlib
import re

SPEC_PATH: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent / "energy-ems.spec"


def _spec_text() -> str:
    return SPEC_PATH.read_text(encoding="utf-8")


def _spec_code() -> str:
    """去掉注释后的 spec 源码。

    必须先去注释再断言：本文件的主断言是「目标目录是不是 `snap7/lib`」，
    而解释这个目录**为什么**是 `snap7/lib` 的注释里必然会出现 `snap7.type`、
    `snap7/lib/snap7.dll` 这些字样。不剥注释的话，断言会被自己写的说明文字命中——
    第一版就是这样误报的，两条用例红在一个**已经改对的文件**上。
    「断言对象必须先剥掉解释，否则解释会替实现发言」。
    """
    lines: list[str] = []
    for raw in _spec_text().splitlines():
        code: str = raw.split("#", 1)[0]
        if code.strip():
            lines.append(code)
    return "\n".join(lines)


def test_spec_exists() -> None:
    """spec 文件必须在仓库根。它不在时下面几条会静默变成「没测」。"""
    assert SPEC_PATH.is_file(), f"找不到打包规格：{SPEC_PATH}"


def test_snap7_dll_targets_the_lib_subdirectory() -> None:
    """`binaries` 的目标目录必须是 `snap7/lib`，不能是 `snap7`。

    这是本文件的主断言。目标目录是 `snap7` 时，dll 落在 `_internal/snap7/snap7.dll`，
    而 python-snap7 只认 `_internal/snap7/lib/snap7.dll`。
    """
    code: str = _spec_code()
    matches: list[str] = re.findall(
        # 源表达式里有嵌套括号（`str(_cand)`），所以第一个分组不能是 `[^)]*`
        r"binaries\.append\(\s*\(.*?,\s*[\"']([^\"']+)[\"']\s*\)\s*\)", code
    )
    assert matches, "spec 里找不到 binaries.append(...)，断言方式已失效，请更新本测试"
    snap7_targets: list[str] = [target for target in matches if "snap7" in target]
    assert snap7_targets, (
        f"spec 里没有把 snap7 相关文件放进 binaries；当前目标目录：{matches}"
    )
    assert all(target.replace("\\", "/").rstrip("/") == "snap7/lib" for target in snap7_targets), (
        "snap7 二进制的目标目录必须是 snap7/lib（python-snap7 的 _find_in_package() "
        "写死 `<包目录>/lib/<lib名>`）；"
        f"当前是 {snap7_targets}。改回 snap7 会让打包后的任何 S7 读失败都谎报"
        "「can't find snap7 shared library」，把真实错误盖掉。"
    )


def test_spec_does_not_declare_the_nonexistent_snap7_type_module() -> None:
    """hiddenimports 里不能有 `snap7.type` —— python-snap7 只有 `snap7/types.py`。

    这条不是为了少一条警告，是为了**别把警告训练成噪音**：每次打包都多一条
    `hidden import not found` 之后，真正缺模块的那次就没人看了。
    """
    code: str = _spec_code()
    block: re.Match[str] | None = re.search(
        r"hiddenimports\s*=\s*\[(.*?)\]", code, re.S
    )
    assert block is not None, "spec 里找不到 hiddenimports = [...]，断言方式已失效"
    declared: list[str] = re.findall(r"[\"']([^\"']+)[\"']", block.group(1))
    assert "snap7.type" not in declared, (
        "hiddenimports 里出现了 snap7.type，但这个模块不存在（只有 snap7/types.py）"
    )
    assert "snap7.types" in declared, (
        "hiddenimports 里必须有 snap7.types：Areas / SendTimeout / RecvTimeout 都在这里，"
        "漏了它打包后一碰 S7 就 ImportError"
    )


def test_spec_still_ships_the_qecs_dashboard_page() -> None:
    """`dashboard/qecs.html` 必须仍在 datas 里。

    佐证「字符串断言够用」的一个现成例子：漏掉它的表现是
    「/api/control 正常、点进工作台 404」，而 404 会被误当成权限问题查半天。
    这条与 snap7 那条是同一类：**一行字面量、后果隔着一个打包步骤**。
    """
    text: str = _spec_text()
    assert "dashboard/qecs.html" in text
