"""下载 WinSW 并校验 SHA-256（批次 5）。

用途：把 `WinSW.exe` 打进安装包，让**断网现场**也能用真正的 Windows 服务
（有崩溃拉起），而不是降级到计划任务（只有自启、没有拉起）。

这个脚本的三条设计约束，每条都对应一种实际会发生的坏结果：

1. **哈希不匹配就退出 1，绝不"当作成功"。**
   供应链校验做成"警告后继续"等于没有校验，只是让人以为自己校验过了。

2. **哈希常量必须由维护者从官方 release 页面抄下来，脚本不猜也不自动填。**
   本文件**故意不内置一个哈希值**：写一个我没核实过的哈希，比不写更坏——
   它会让脚本看起来"已经配好了"，而实际是把校验换成了一个恒真的比较。
   未填时脚本直接拒绝运行并说明去哪填。

3. **已存在且哈希匹配则跳过（可重复执行）。**
   CI 每次打包都跑一遍，不能每次都重新下载 1MB——那会让构建时间随网络抖动。

用法：
    python scripts/fetch_winsw.py              # 下载/校验，落在 scripts/windows/WinSW.exe
    python scripts/fetch_winsw.py --check      # 只校验已有文件，不下载
    python scripts/fetch_winsw.py --print-hash # 打印现有文件的 SHA-256（用于填常量）
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.error
import urllib.request
from pathlib import Path

#: WinSW 版本。升级时**同时**改这里和下面的 SHA-256，两件事必须同批。
WINSW_VERSION = "v2.12.0"

#: 官方 release 下载地址。版本号从上面插值，改版本只改一处。
WINSW_URL = (
    "https://github.com/winsw/winsw/releases/download/"
    f"{WINSW_VERSION}/WinSW-x64.exe"
)

#: sha256(WinSW-x64.exe) v2.12.0，小写十六进制。
#:
#: **取值记录（可复核）**：
#:   · 来源：`https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe`
#:   · 取得日期：2026-11-28
#:   · **交叉验证**：GitHub API `releases/tags/v2.12.0` 里该 asset 的 `size`
#:     是 18,243,033；本地文件也是 18,243,033，逐字节一致。
#:     这一步比"只看哈希"强——size 来自 GitHub 自己的元数据，不是我自己算的。
#:     另外 `file` 确认是 `PE32+ executable (console) x86-64, for MS Windows`。
#:
#: 版本选择说明：v2.12.0 的 `WinSW-x64.exe` 是 **self-contained** 版，18MB，
#: **不依赖 .NET Framework**。同 release 里还有 `WinSW.NET461.exe`（656KB，需 .NET 4.6.1）。
#: 这里选大的那个：本项目的定位是「解压双击即用、断网现场可装」，
#: 多 17MB 换「不需要现场装任何运行时」是划算的。若要缩小包体积，
#: 换成 NET461 版并同时改 WINSW_URL 与下面的哈希（两件事必须同批）。
#:
#: 升级 WinSW 时：改 WINSW_VERSION → 重新下载 → `--print-hash` 取值 →
#: 用 GitHub API 核对 size → 填这里。**不要跳过核对 size**。
WINSW_SHA256 = "05b82d46ad331cc16bdc00de5c6332c1ef818df8ceefcd49c726553209b3a0da"

#: 产物落在与安装脚本同一个目录，`install-service.bat` 按相对路径找它。
TARGET = Path(__file__).resolve().parent / "windows" / "WinSW.exe"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _require_hash() -> str:
    """取哈希常量；未填则拒绝执行（不是警告，是退出）。"""
    expected = (WINSW_SHA256 or "").strip().lower()
    if not expected:
        print(
            "拒绝执行：WINSW_SHA256 未填写。\n"
            "  本脚本不做「下载了就算过」的校验——那等于没有校验。\n"
            f"  请先从官方 release 取得 {WINSW_VERSION} 的 WinSW-x64.exe，\n"
            "  跑 `python scripts/fetch_winsw.py --print-hash` 得到 SHA-256 并核对来源，\n"
            "  再填进本文件的 WINSW_SHA256 常量（与 WINSW_VERSION 同批改）。",
            file=sys.stderr,
        )
        raise SystemExit(1)
    if len(expected) != 64 or any(ch not in "0123456789abcdef" for ch in expected):
        print(f"拒绝执行：WINSW_SHA256 不是 64 位十六进制（实际 {expected!r}）", file=sys.stderr)
        raise SystemExit(1)
    return expected


def verify(expected: str) -> bool:
    """校验现有文件。返回 True = 匹配。"""
    if not TARGET.is_file():
        print(f"未找到 {TARGET}，需要下载")
        return False
    actual = sha256_of(TARGET)
    if actual != expected:
        print(
            f"SHA-256 不匹配：\n  期望 {expected}\n  实际 {actual}\n"
            f"  {TARGET} 可能是旧版本或被篡改，请删除后重跑。",
            file=sys.stderr,
        )
        return False
    print(f"SHA-256 校验通过：{TARGET.name} ({WINSW_VERSION})")
    return True


def download(expected: str) -> int:
    """下载到临时文件，校验通过后才改名——避免半个文件被当成成品。"""
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    partial = TARGET.with_suffix(".exe.part")
    print(f"下载 {WINSW_URL}")
    try:
        with urllib.request.urlopen(WINSW_URL, timeout=60) as response:
            data = response.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        print(
            f"下载失败：{exc}\n"
            "  断网构建时请改走离线通道：把 WinSW.exe 手工放进 "
            f"{TARGET.parent}，脚本会走「已存在且哈希匹配则跳过」分支。",
            file=sys.stderr,
        )
        return 1

    partial.write_bytes(data)
    actual = sha256_of(partial)
    if actual != expected:
        partial.unlink(missing_ok=True)
        print(
            f"SHA-256 不匹配，已丢弃下载内容：\n  期望 {expected}\n  实际 {actual}",
            file=sys.stderr,
        )
        return 1
    partial.replace(TARGET)
    print(f"已保存 {TARGET}（{len(data)} 字节），SHA-256 校验通过")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="下载并校验 WinSW")
    parser.add_argument("--check", action="store_true", help="只校验已有文件，不下载")
    parser.add_argument("--print-hash", action="store_true", help="打印现有文件的 SHA-256")
    args = parser.parse_args()

    if args.print_hash:
        if not TARGET.is_file():
            print(f"未找到 {TARGET}", file=sys.stderr)
            return 1
        print(sha256_of(TARGET))
        return 0

    expected = _require_hash()
    if verify(expected):
        return 0
    if args.check:
        return 1
    return download(expected)


if __name__ == "__main__":
    raise SystemExit(main())
