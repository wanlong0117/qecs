"""按 tag 生成 Release 正文：从 CHANGELOG 抽取本版段落 + 统一升级须知。

为什么需要（v0.1.3 复审 P1-5）：四个 tag 的 Release 正文是同一段通用启动说明，
而 v0.1.3 改了小时电量口径、必须重算历史，下载页却看不到——用户直接替换 exe，
历史电量会继续按旧口径偏低（300s 轮询下约低 8%）。

用法：
    python scripts/release_notes.py --tag v0.1.4 --out release_notes.md
    python scripts/release_notes.py --tag v0.1.4            # 打印到标准输出
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Windows 控制台默认按 cp1252 编码，打印中文会抛 UnicodeEncodeError，把整个 CI 步骤
# 直接跑挂（本地 macOS/Linux 是 UTF-8，永远复现不出来）。stdout / stderr 都定成 UTF-8 并
# 用 replace 兜底：日志里最多出现问号，不会因为一句话把构建/清理停掉。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent

HEADER = """QECS {tag} · 质量与能源管控系统 · Win11 x64 onedir 完整包（Apache-2.0 许可）

解压后双击 energy_ems.exe 启动（可执行文件名沿用 energy-ems 基线，未随产品改名，
因为 `install-service.bat` / `upgrade-service.bat` / README_DEPLOY 里有一串路径引用它，
改名需要一次带真机验证的独立改动），浏览器打开 http://127.0.0.1:8000/ 。
默认密码 ems2026（首次登录强制修改），也可用 EMS_PASSWORD 指定初始密码。
默认只监听本机；需要手机/其他电脑访问时设置 EMS_ALLOW_LAN=1 后再启动。

本版在能源管理之上增加了**西门子 S7 采集**、**受控写入（默认全禁）**与
**生产批次质量追溯**。「控制工作台」（设备远程控制 / 批次质量 / 全厂告警）已并入
主看板侧栏的一级页签，也可直接打开 http://127.0.0.1:8000/#workbench 。
（`/qecs.html` 从 rc4 起只是兼容提示页，老书签不会 404，但不再承载功能。）
"""

INSTALL = """
## 安装与升级

1. 解压 zip 到任意目录（不要覆盖旧的 energy.db 之外的运行目录结构）；
2. 升级前先备份：`python scripts/backup.py`（或直接复制 energy.db）；
3. 双击 energy_ems.exe 启动，浏览器访问 http://127.0.0.1:8000/ ；
4. 首次启动默认 simulate 演示模式，看板与报表立即可用；
   接真表前请在配置页切到 live（切 live 会自动停用模拟数据）。

## 包内许可

`licenses/LICENSE`（Apache-2.0）、`licenses/NOTICE` 与 `licenses/THIRD_PARTY_NOTICES.md`（第三方组件声明）
随二进制一同分发；再分发时请保留。
"""

RECOMPUTE_BLOCK = """
## ⚠️ 本版必须重算历史数据

本版修改了电量/结算口径，旧库中按旧算法生成的 hourly / daily 不会自动变正确：

```bash
python scripts/recompute.py --db energy.db --dry-run   # 先看影响面
python scripts/recompute.py --db energy.db             # 确认后执行
```

重算前请务必备份 energy.db；重算期间不要同时跑采集。若跳过这一步，
历史日报会继续按旧口径显示（偏低），新旧数字混在一张表里月报永远对不上。
"""


def _base_version(tag: str) -> str:
    """从 tag 里取出与 CHANGELOG 标题对齐的基版本号。

    `v2.0.0-rc1` → `2.0.0`，`v0.1.4` → `0.1.4`。

    **为什么必须剥掉预发布后缀**：CHANGELOG 的标题写的是 `## [2.0.0]`，
    而预发布 tag 是 `v2.0.0-rc1`。原来直接用 `tag.lstrip("v")` 去匹配，
    `2.0.0-rc1` 在 `## [2.0.0]` 里找不到 → 返回空串 → **Release 正文里
    整个「本版变更」小节静默消失**，而脚本退出码仍是 0、日志只说
    「Release 正文已写入」。生成出来只有页眉和安装说明，看起来"正常"。

    这类失败最难发现：产物是合法的 Markdown，只是少了最重要的那一节。
    """
    stripped = tag.lstrip("v")
    return re.split(r"[-+]", stripped, maxsplit=1)[0]


def _section(changelog: str, tag: str) -> str:
    """从 CHANGELOG 里取出本 tag 的段落（到下一个二级标题为止）。"""
    version: str = _base_version(tag)
    pattern = re.compile(
        rf"^##[^\n]*{re.escape(version)}[^\n]*\n(.*?)(?=^##\s|\Z)", re.S | re.M
    )
    match = pattern.search(changelog)
    return match.group(1).strip() if match else ""


def build(tag: str, changelog_path: Path) -> str:
    """拼装 Release 正文：版本段落 + 是否必须重算 + 安装说明。"""
    changelog: str = changelog_path.read_text(encoding="utf-8") if changelog_path.exists() else ""
    section: str = _section(changelog, tag)
    if not section:
        # **不静默继续**。原来取不到段落时只跳过「本版变更」小节，
        # 生成的 Markdown 完全合法、退出码 0，于是 Release 页上
        # 只剩页眉和安装说明——最重要的变更内容不见了，而没有任何信号。
        # 宁可让这一步红，也不要发一个"看不出改了什么"的 Release。
        raise SystemExit(
            f"CHANGELOG 里找不到版本 {_base_version(tag)!r} 的段落"
            f"（tag={tag!r}）。\n"
            "  · 若这是新版本：先在 CHANGELOG 顶部加一节 `## [x.y.z] - 日期`；\n"
            "  · 若已有那一节：检查标题里的版本号是否与 tag 的基版本一致"
            "（预发布后缀 `-rc1/-beta` 会被剥掉再匹配）。\n"
            f"  · 当前 CHANGELOG 的前三个标题："
            f"{[l for l in changelog.splitlines() if l.startswith('## ')][:3]}"
        )
    parts: list[str] = [HEADER.format(tag=tag)]
    parts.append("## 本版变更\n\n" + section)
    # 只在「必须/需要重算」时提示；写了「无需重算」的版本不该出现这段警告
    if re.search(r"(必须|需要)重算|recompute\.py", section, re.IGNORECASE):
        parts.append(RECOMPUTE_BLOCK)
    parts.append(INSTALL)
    return "\n".join(parts).strip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 GitHub Release 正文")
    parser.add_argument("--tag", required=True, help="标签名，如 v0.1.4")
    parser.add_argument("--changelog", default=str(ROOT / "CHANGELOG.md"))
    parser.add_argument("--out", default=None, help="输出文件；省略则打印到 stdout")
    args = parser.parse_args(argv)

    body: str = build(args.tag, Path(args.changelog))
    if args.out:
        Path(args.out).write_text(body, encoding="utf-8")
        print(f"Release 正文已写入 {args.out}")
    else:
        sys.stdout.write(body)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
