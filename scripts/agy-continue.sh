#!/usr/bin/env bash
# 让 Antigravity 接手 qecs 未完成的工作，**多轮循环推进**直到完成或卡死。
#
# 为什么不是一条命令跑到底：实测 `agy -p` 是**单轮**语义——主 agent 派了子代理
# 就立刻返回（输出"I am waiting for the research subagent..."），子代理的结果
# 不会回流到同一个 print 轮次。所以必须用 `-c`（continue 同一会话）反复推进：
# 每一轮做一小步、写回 PLAN.md，下一轮从 PLAN.md 接着做。
#
# 这个设计还有个副作用是好的：每轮都是独立进程，某一轮崩了/被断流，
# 下一轮从 PLAN.md 恢复，不会像单会话那样一路烂到底。
#
# 用法：
#   ./scripts/agy-continue.sh               # 后台循环推进
#   ./scripts/agy-continue.sh --fg          # 前台循环（能看实时输出）
#   ./scripts/agy-continue.sh --rounds 3    # 最多 3 轮（默认 8）
#   ./scripts/agy-continue.sh --dry-run     # 只看首轮指令
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="${QECS_AGY_LOG:-/tmp/qecs-agy.log}"
MAX_ROUNDS=8
MODE=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --fg) MODE="fg" ;;
    --rounds) MAX_ROUNDS="${2:?--rounds 需要数字}"; shift ;;
    --dry-run) MODE="dry" ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
  shift
done

FIRST_PROMPT="$(cat <<'EOF'
接手 qecs 前端重设计（B5）。上一次会话因上下文超限被服务端断流，那不是你的错。

【第一步，必做】读 PLAN.md 与 NOTES.md。它们是唯一可信的进度锚点。
特别读 PLAN.md「阶段 2」里那张「已完成后不要重做」的表——文档的现状诊断已过时，
配色/圆角/删文件/删除阻塞可视化都已经做完了，别再重做一遍。

【本轮任务】只做 PLAN.md「阶段 2 · B5」的第一个未勾选项（- [ ] 开头的第一条）。
设计规范在 docs/remediation_roadmap.md 第 496-880 行，**只读这一段**，不要整读文档。
不要派子代理（print 模式下子代理结果不回流，等于白跑）。

【纪律】这是运维在用的工业仪表盘，不是作品集。判断标准只有一个：
「一个熟悉这类系统的运维，能不能不用犹豫直接操作」。
配色只用现有 CSS 变量（--brand 已是唯一 accent），圆角只用 --radius。
禁一切装饰性效果：彩色发光、渐变按钮、左侧粗色条、多余阴影。
新增文案必须进 I18N.zh 和 I18N.en，两边 key 必须一致。

【每轮收尾，必须做】
1. 跑 .venv/bin/python -m pytest -q，确认全绿。
2. 把该项在 PLAN.md 里改成 - [x]，行末追加：改了哪个文件哪些行 + 验证结果。
3. 做不下去：最多试 3 次且每次换策略，仍不行就在该项后标 ⚠️ 并写 BLOCKED.md，本轮结束。

【红线】不许删测试、跳过测试、降低断言。不许引入任何 npm 依赖/构建链。
不许新增第二个 <script> 标签、不许加 defer。不许改后端。
改前端先 grep -n 拿行号，只读命中处 ±60 行，不要整读 app.js。
EOF
)"

CONT_PROMPT="$(cat <<'EOF'
继续 B5：按 PLAN.md「阶段 2」顺序，做下一个 - [ ] 开头的项。
只读 docs/remediation_roadmap.md 第 496-880 行，不派子代理。
同样的纪律：单 accent、单圆角、无装饰性 AI-tell、文案双语气 key 一致。
收尾：跑 .venv/bin/python -m pytest -q → 勾选 PLAN.md 并写验证结果。
阶段 2 全部勾完就回一句「B5 全部完成」并停下，不要自己开阶段 3。
EOF
)"

if [[ "$MODE" == "dry" ]]; then
  printf '%s\n' "$FIRST_PROMPT"
  exit 0
fi

command -v agy >/dev/null || { echo "找不到 agy" >&2; exit 1; }
[[ -x .venv/bin/pytest ]] || {
  echo "缺少 .venv：python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt" >&2
  exit 1
}

cd "$ROOT"
: >"$LOG"

# 清掉上一轮的阻塞记录，让本轮从干净状态开始（历史留在 git 里）
rm -f BLOCKED.md

# 阶段 2 全部勾完 = 该区块内没有未勾选项（阶段 3 是暂缓项，不算待办）
b5_done() {
  awk '/^## 阶段 2/{f=1} /^## 阶段 3/{f=0} f' PLAN.md | grep -q -- '- \[ \]' && return 1 || return 0
}

run_agy() {  # $1=prompt  $2=是否续接(1/0)
  # 必须 --dangerously-skip-permissions：
  #   headless（-p）模式下没人能点「允许」，run_command 会被**自动拒绝**，
  #   agent 连 pytest 和 git 都跑不了，只能写 BLOCKED.md 收场。
  #   官方给出的唯一解就是这个开关（或 settings.json 里逐条 allow 白名单，
  #   但白名单永远漏——漏一次整轮就废）。
  # 兜底不靠这个开关，靠：git 提交点 + 759 个测试 + AGENTS.md 的「动手前先 commit」。
  if [[ "$2" == "1" ]]; then
    agy -c -p "$1" --mode accept-edits --effort medium --dangerously-skip-permissions
  else
    agy -p "$1" --mode accept-edits --effort medium --dangerously-skip-permissions
  fi
}

for ((i = 1; i <= MAX_ROUNDS; i++)); do
  if b5_done; then
    echo "[$i] PLAN.md 阶段 2（B5）已全部勾选，停止。" | tee -a "$LOG"
    break
  fi
  if [[ "$i" == "1" ]]; then
    echo "=== 第 1 轮（新会话） ===" | tee -a "$LOG"
    run_agy "$FIRST_PROMPT" 0 2>&1 | tee -a "$LOG"
  else
    echo "=== 第 $i 轮（续接会话） ===" | tee -a "$LOG"
    run_agy "$CONT_PROMPT" 1 2>&1 | tee -a "$LOG"
  fi
  echo "[$i] 本轮结束，退出码 ${PIPESTATUS[0]:-?}" | tee -a "$LOG"
done

echo "== 结束 ==" | tee -a "$LOG"
awk '/^## 阶段 2/{f=1} /^## 阶段 3/{f=0} f' PLAN.md | tee -a "$LOG"
