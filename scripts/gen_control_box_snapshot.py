"""生成基础控件盒快照（`tests/data/control_box_snapshot.json`）。

**这个脚本存在的唯一目的：让「这张表」可重复产出，而不是靠人抄。**

原来那张表是三个人分别从 `dashboard/index.html` 原文读出来的。它能压低「值抄错」的概率
（三份独立抄写，错法彼此独立），但**压不掉「条目选错」**——三个人模拟的是同一套收录规则，
一致性信息量为零。所以那次核对的真实样本量是 1，不是 3。

有了脚本之后，表的来源变成「机器读出来的」，于是：
  · 表与 CSS 不一致 → `test_base_control_box_is_unchanged` 红（守桌面布局不变）；
  · 表与**重新生成的结果**不一致 → `test_control_box_snapshot_is_reproducible` 红
    （守「这份表没被人手改过」）。
这两件事是不同的动作，所以两条断言不重复。

用法：
    python scripts/gen_control_box_snapshot.py            # 打印到 stdout
    python scripts/gen_control_box_snapshot.py --write    # 写入 tests/data/
    python scripts/gen_control_box_snapshot.py --check    # 只比对，不一致退出 1

出表规则**不在本文件里**：它 `importlib` 加载守卫文件，直接复用
`_base_rules` / `_control_selectors` / `_norm`。复制一份规则等于造出第二个真源，
两边一旦分叉，就再也没人能判断「哪个才是对的」——而这正是当初手抄表的问题。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUARDS = ROOT / "tests" / "test_v020_mobile_guards.py"
SNAPSHOT = ROOT / "tests" / "data" / "control_box_snapshot.json"

#: 快照文件的格式版本。解析规则变了（例如 `BOX_PROPS` 增项）就升它，
#: 让「表变了」和「规则变了」在 diff 里可以区分——两者的处置完全不同。
SCHEMA = 1


def _load_guards():
    """按路径加载守卫文件，取得它的解析函数。

    为什么 `importlib` 而不是 `import`：`tests/` 不是包（没有 `__init__.py`），
    而且这个脚本要能在仓库任意工作目录下跑。按路径加载对两者都不敏感。
    """
    if not GUARDS.is_file():
        raise SystemExit(f"找不到守卫文件：{GUARDS}")
    spec = importlib.util.spec_from_file_location("_mobile_guards", GUARDS)
    if spec is None or spec.loader is None:
        raise SystemExit(f"无法加载守卫文件：{GUARDS}")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except ModuleNotFoundError as exc:
        raise SystemExit(
            f"加载守卫文件需要 {exc.name}，请在项目虚拟环境里运行：\n"
            f"  .venv/bin/python scripts/gen_control_box_snapshot.py --write"
        ) from None
    return module


def build() -> dict:
    """跑一遍解析器，产出与磁盘快照同构的结构。"""
    guards = _load_guards()
    parsed = guards._control_selectors(guards._base_rules())
    boxes = {guards._norm(selector): box for selector, box in parsed.items()}
    return {
        "schema": SCHEMA,
        "generated_by": "scripts/gen_control_box_snapshot.py",
        "source": "dashboard/index.html <style> 中的基础规则（@media 之前）",
        "note": (
            "空盒 {} 是有意保留的：它表示「这条控件选择器在基础规则里没有盒声明」，"
            "是真实信息。不要用 if box 过滤掉。"
        ),
        "box_props": list(guards.BOX_PROPS),
        "boxes": dict(sorted(boxes.items())),
    }


def dump(payload: dict) -> str:
    """稳定的 JSON 文本：键已排序，`ensure_ascii=False` 保留中文。"""
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


def _display_path(path: Path) -> str:
    """尽量显示仓库相对路径；不在仓库内时退回绝对路径，不因相对化失败而崩。

    `Path.relative_to` 在不是子路径时会抛 ValueError。快照默认就在仓库里，
    但只要有人把路径改到别处（或测试指向临时目录），原来两处调用都会直接
    崩在 except 之外——用户看到的是一堆 traceback，而不是「快照不存在」这种可操作的提示。
    """
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def main() -> int:
    parser = argparse.ArgumentParser(description="生成基础控件盒快照")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--write", action="store_true", help="写入 tests/data/")
    group.add_argument("--check", action="store_true", help="只比对，不一致退出 1")
    args = parser.parse_args()

    text = dump(build())

    if args.write:
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(text, encoding="utf-8")
        print(f"已写入 {_display_path(SNAPSHOT)}")
        return 0

    if args.check:
        if not SNAPSHOT.is_file():
            print(f"快照不存在：{_display_path(SNAPSHOT)}，先跑 --write", file=sys.stderr)
            return 1
        current = SNAPSHOT.read_text(encoding="utf-8")
        if current != text:
            print(
                "快照与重新生成的结果不一致。\n"
                "  先看 `git diff dashboard/index.html`：基础区改了吗？\n"
                "    · 改了且是有意的 → 跑 --write 更新快照，并在提交信息里说明为什么；\n"
                "    · 没改 → 解析规则被动过了（BOX_PROPS / _control_selectors），\n"
                "      那不是表的错，改回解析器。",
                file=sys.stderr,
            )
            return 1
        print("快照可重现：与重新生成的结果逐字一致")
        return 0

    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
