# qecs 待办 · 新会话从这里开始

> 上一次会话（`12b43263`）因上下文爆掉被服务端断流，任务未完成。
> 本文件是**唯一可信的进度锚点**。每完成一项就在本行末尾追加 `✅ 时间 + 验证命令结果`。

## 阶段 0 · 前置（已完成 2026-11-30）

- [x] 看板拆分：`index.html`(365行) + `app.js`(1885行) + `app.css`(482行)，行为等价
- [x] 全部耦合点适配（4 个测试文件 + jssource + dashboard_units.cjs + spec + CI）
- [x] `.venv/bin/python -m pytest -q` → **759 passed**
- [x] 运行时验证：`/`、`/app.css`、`/app.js` 均 200，MIME 正确

## 阶段 1 · B0 删除死锁急救（P0，最高优先）

来源：`docs/remediation_roadmap.md` 第 27 行起。三个 P0 同根因：能创建、不能删除、界面不说在哪。

- [ ] B0-1 扩展引用预检：`api_config.py` 的 `_ALERT_REF_COLUMNS` 改成结构化 `[(引用表, 外键列, 清理路径提示)]`
- [ ] B0-2 给 `control_command_log` / `qms_batch` 提供删除出口（`api_control.py` 追加）
- [ ] B0-3 `CLEANUP_RULES` 补全实体删除前的清理顺序
- [ ] 验收：P0-1/2/3 三个删除路径在界面可用，409 返回结构化引用清单

## 阶段 2 · B1 单一事实源重构（治根）

- [ ] 与 B0 **分开做**，不要合并提交（B0 是止血要小、B1 动架构风险大）

## 阶段 3 · B5 前端重设计（分两阶段）

来源：`docs/remediation_roadmap.md` 第 496 行起「第二部分：前端重设计方案」。

- [ ] 阶段1：可与 B2 并行
- [ ] 阶段2：需 B0 的 409 结构化响应先落地

## 已知未提交/待处理

- `docs/qecs_review_report.md`、`docs/remediation_roadmap.md`、`tests/test_rc5_audit_fixes.py` 已入库（commit `f1081ce`）
- `dashboard/index.html.bak-pre-split` 是拆分前备份，确认稳定后可删

## 工作纪律（详见 AGENTS.md）

- 改前端：先 `grep -n` 拿行号，只读命中处 ±60 行，**不要整读 app.js**
- 大任务派子代理（`tokless-coder` / `research`），主会话不扛读文件的活
- 每完成一项立刻回来勾选并写一行验证结果
