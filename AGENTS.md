# qecs 项目约定

> 通用执行规则见全局 `~/.gemini/config/AGENTS.md`，此处只写本项目特有的。
> 这个项目已经因为上下文爆掉中断过多次（单会话跑到 60 万+ token 后服务端断流）。

## 上下文热点

- `dashboard/index.html`：**2730 行 / 159KB**，单文件装全部前端（样式+模板+脚本）。
  - **禁止整读**。先 `grep -n` 定位（`<style`、`<script`、`id="`、各区段注释），再按行区间读 60~120 行。
  - **禁止整体重写**。改前先 `cp dashboard/index.html dashboard/index.html.bak`。
  - 需要大改前端时，优先建议先拆成 `index.html` + `app.css` + `app.js`，再改——一次性拆完比分十次改便宜得多。
- 大文件（>30KB）：`aggregation.py` 52K、`alert.py` 49K、`schemas.py` 38K、`api_config.py` 35K、`collector.py` 31K、`auth.py` 30K。同样按区间改。
- 测试文件 61 个，一次只跑相关的：`.venv/bin/python -m pytest -q tests/test_xxx.py`，别默认跑全量。

## 验证

- 环境：`python -m venv .venv` 后 `pip install -r requirements-dev.txt`（当前仓库可能没有 `.venv`，先确认）。
- 全量：`.venv/bin/python -m pytest -q`
- 覆盖率：`.venv/bin/python -m pytest -q --cov=.`（门槛见 `.coveragerc`）
- Lint：`ruff check .`（若已装 requirements-dev）
- 常见坑：Windows 相关脚本（`scripts/windows/*.bat`）在 macOS 上跑不了，只能静态检查，标「待真机验证」。
- 长跑命令输出重定向到 `/tmp/qecs.log 2>&1`，别用 `| tail`（缓冲会误判卡死）。

## 分支与提交

- 主分支 `main`。允许自主 commit，**不要** `push --force`、不要动别人的分支（最近有 PR #9 来自 `wanlong0117/feat/ui-redesign`）。
- commit message 用中文，写清修的是哪个问题编号（本项目习惯带 P0/P1、E31 这类标识）。
- 有未提交改动时先看清是什么再动：`git status --porcelain`。

## 不要碰

- `dashboard/vendor/`（swagger-ui 等第三方产物，不手改）
- `docs/` 下的评审报告与路线图（`qecs_review_report.md`、`remediation_roadmap.md`）是决策依据，改前确认
- `.coverage`、`.pytest_cache/`、`__pycache__/`、打包产物
- `config.json` / `.env` 里的真实凭据：不打印到对话，不提交
