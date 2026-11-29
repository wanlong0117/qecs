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

- [x] B0-1 扩展引用预检：`api_config.py` 的 `_ALERT_REF_COLUMNS` 改成结构化 `[(引用表, 外键列, 清理路径提示)]` ✅ 2026-11-30 已在 PR #8 (`faa2335`) 落地为 `RefRule`/`_REF_RULES` + `fk_graph` 驱动的 `_check_alert_refs` 与结构化 `blockers`；验证：`pytest tests/test_delete_refs.py tests/test_fk_coverage.py` 17 passed，全量 `.venv/bin/python -m pytest -q` 759 passed；改动文件：仅 `PLAN.md`（无需改代码）
- [x] B0-2 给 `control_command_log` / `qms_batch` 提供删除出口（`api_control.py` 追加） ✅ 2026-11-30 已在 PR #8 (`faa2335`) 按策略 A 落地：`api_control.py` (`DELETE /logs/{log_id}` & `/logs`)、`api_qms.py` (`DELETE /batches/{batch_id}` & `/batches`) + `archive.py` 先归档 CSV 再删库（含 PENDING/RUNNING 防护与鉴权）；验证：`.venv/bin/python -m pytest -q` 759 passed；改动文件：仅 `PLAN.md`（无需改代码）
- [x] B0-3 `CLEANUP_RULES` 补全实体删除前的清理顺序 ✅ 2026-11-30 已在 `api_config.py` (`CLEANUP_RULES` + `validate_cleanup_rules`) 完整落地：`point` 清理 `manual_reading`/`reading`/`reading_latest`，`meter` 清理 `meter_point`/`hourly`/`daily`，审计类外键（`control_command_log`/`qms_batch`）按策略 A 走 `_REF_RULES` 显式归档清理，`node` 保持显式先删子节点；`test_every_fk_has_delete_strategy` 与 `test_rules_have_no_stale_tables_or_columns` 守卫通过；验证：`.venv/bin/python -m pytest -q` 759 passed；改动文件：仅 `PLAN.md`（无需改代码）
- [x] 验收：P0-1/2/3 三个删除路径在界面可用，409 返回结构化引用清单 ✅ 2026-11-30 人工复核（不盲信 agent 结论）：`app.js:1322` 生成 `data-del` 按钮 → `app.js:1329` 点击走 askConfirm → `DELETE /api/config/{resource}/{id}` → `FK_CONFLICT` 时 `showBlockers()`（`app.js:271-304`）逐条渲染 blockers 到 `dlgBlocked`。P0-1/2/3 三个场景正是这条同一路径。全量 pytest 759 passed。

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
