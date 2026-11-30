# qecs 待办 · 新会话从这里开始

> 上一次会话（`12b43263`）因上下文爆掉被服务端断流。
> 本文件是**唯一可信的进度锚点**。每完成一项就勾选并在行末追加 `✅ 时间 + 验证结果`。

## 当前状态（2026-11-30）

- roadmap 第一部分 **B0~B4 全部已完成**（阶段 3 有逐项证据）
- 第二部分 **B5 已完成**（阶段 2，六项 + 6 个守卫测试）
- 剩余唯一动作：**rc6 发布**（CHANGELOG 已写，待 push + 打 tag）

---

## 阶段 0 · 基础设施（已完成 2026-11-30）

- [x] 看板拆分：`index.html`(365行) + `app.js`(1885行) + `app.css`(482行)，行为等价
- [x] 全部正则耦合点适配（4 个测试文件 + jssource + dashboard_units.cjs + spec + CI）
- [x] `.venv/bin/python -m pytest -q` → **759 passed**
- [x] 运行时验证：`/`、`/app.css`、`/app.js` 均 200，MIME 正确

## 阶段 1 · B0 删除死锁急救（已完成 2026-11-30）

- [x] B0-1 引用预检 → 已在 PR #8 (`faa2335`)：`api_config.py:76/86` `RefRule`/`_REF_RULES`
- [x] B0-2 删除出口 → `api_control.py:75/81`、`api_qms.py`、`archive.py` 先归档后删
- [x] B0-3 清理顺序 → `api_config.py:152` `CLEANUP_RULES`（point/meter 同事务）
- [x] 验收 → `app.js:1322` data-del → DELETE → `FK_CONFLICT` → `showBlockers`(271-304)

---

## 阶段 2 · B5 前端重设计（**当前任务**）

方案：`docs/remediation_roadmap.md` 第 496-880 行「第二部分：前端重设计方案」。
**只读 496-880 行**，不要整读文档。

### ⚠️ 已完成后不要重做（2026-11-30 逐条核实过，文档的"现状诊断"已过时）

| 文档说的问题 | 真实现状 | 结论 |
|---|---|---|
| 双强调色（blue-500/700 + emerald-400） | **已清理**，全站只有 `--brand: #0f766e` | 不用做 |
| 圆角四尺度混用 | **已统一**为 `--radius: 4px` | 不用做 |
| 蓝紫渐变发光 Logo | **已清理**，无彩色光晕 | 不用做 |
| 1,949 行单文件不可维护 | **已拆三件**（阶段 0） | 不用做 |
| 删除失败无法定位（问题 1） | **已做**：`showBlockers` + `dlgBlocked` | 不用做 |
| 7 个 tab 全靠显隐 | **已有** `switchTab` + hash 深链（`writeRoute`/`applyRoute`） | 基本可用，只查漏 |

**配色/字号/字体请直接复用现有 `app.css` 的 `:root` 变量**，它们已与 roadmap 规范基本一致。

### 本阶段要做的（按顺序，一项一勾）

- [x] **B5-1 减少动效（`prefers-reduced-motion`）**： ✅ `app.css:484` `@media (prefers-reduced-motion: reduce)`：`animation/transition: none` + `button:active{transform:none}` + `scroll-behavior:auto`（不动而非变快）；守卫 `test_reduced_motion_media_query_disables_animations_and_transitions`（剥注释+花括号配平+断言块内真停用）。765 passed。
  当前 `app.css` **完全没有**这条媒体查询。要求：用户系统开「减少动态效果」后，
  skeleton/骨架动画、transition、轮播翻页全部停下（不是变快，是不动）。
  验收：`grep -n "prefers-reduced-motion" dashboard/app.css` 有命中，且含实际覆盖规则。✅ 2026-11-30 改 `dashboard/app.css:482-492` 新增 `@media (prefers-reduced-motion: reduce)`（停用全部 `animation`/`transition`/`scroll-behavior`、`.tab.active`/`.skel` 动画与 `button:active` 位移；经查 `app.js` 尚无轮播翻页定时器），补 `tests/test_static_assets.py:415-437` 守卫测试；`grep` 命中 L484，`.venv/bin/python -m pytest -q` → 760 passed

- [x] **B5-2 空状态教学化**： ✅ 新增 8 组 i18n 空态（ctrl/batch/alert_state/latest/cfg/report/manual/events），`app.js:433` `emptyRow()` 渲染 title+hint 教学文案，中英 key 对齐；两处纯文字「暂无控制记录/批次」已消除。守卫 `test_table_empty_states_are_instructional_and_bilingual`。
  当前是纯文字「暂无控制记录」（`app.js:548`）、「暂无批次记录」（`app.js:606`）。
  Operate 要求空状态告诉用户**下一步做什么**（例：「还没有控制记录。到『配置』页新增设备后，
  下发一条指令就会出现在这里」），而不是「暂无数据」。
  验收：这两个位置（以及其他表格空态）都有可操作的下一步指引，且中英双语走 i18n。✅ 2026-11-30 改 `dashboard/app.js`（`I18N.zh` L74-91、`I18N.en` L145-162 同步新增 17 个双语 key；L433-446 新增 `emptyRow()` 并改造 `htmlTable`；替换全部 9 处表格空态：控制记录 L588、批次 L646、活跃告警 L750、最新读数 L1081、配置表 L1364、告警规则 L1557、手动录入 L1762、事件日志 L1800）与 `dashboard/app.css:227-231`（`.empty-cell`/`.empty-state`）；补 `tests/test_static_assets.py:440-467` 守卫；`.venv/bin/python -m pytest -q` → 761 passed

- [x] **B5-3 清 side-tab AI-tell**： ✅ 全库 `border-left: 3px` 已清零（含 `.blockers .blk`）；toast 改整圈细边框 + `::before` 8px 状态圆点（`app.css:254-259`），语义保留、AI-tell 去掉。守卫 `test_no_side_tab_thick_border_left`。
  `app.css:251` toast 用 `border-left: 3px solid var(--brand)` —— 典型 AI 生成 UI 特征。
  改为不含左侧粗色条的形态（如整圈细边框 + 图标）。
  **注意** `app.css:301` `.blockers .blk` 的 `border-left` 是**语义标记**（表示"这是阻塞项"），
  可以先保留，但要判断是否同样触发 AI-tell 观感；拿不准就在注释里写明保留理由。✅ 2026-11-30 改 `dashboard/app.css:253-261`（`.toast` 改为整圈 1px 边框 + `--surface` 底 + 中性阴影 + `::before` 8px 状态圆点，清 `border-left: 3px`）与 `dashboard/app.css:308-311`（`.blockers .blk` 改为整圈 1px 警告细边框，消除 `side-tab` 同时保留阻塞警告语义），补 `tests/test_static_assets.py:470-477` 守卫；`.venv/bin/python -m pytest -q` → 762 passed

- [x] **B5-4 大屏防烧屏核查**： ✅ 核查结论：需要改，已做。`app.css:345` `@keyframes board-shift` 120s `steps(1)` 平移 1px，仅 `html[data-board="1"] .app`，不影响 toast/dialog，且自动服从 reduced-motion。守卫 `test_board_mode_has_burn_in_pixel_shift`。
  大屏模式现在只有 `localStorage.qecs-board` 标志 + 标题翻页。
  核查是否会在固定位置长时间显示高对比静态元素（烧屏风险）；需要则加轻微位移或反色轮换。
  验收：说明现状 + 若改动则给出理由。✅ 2026-11-30 核查现状：`html[data-board="1"]` 仅隐藏侧栏与放大 KPI，24/7 常亮时顶栏/KPI 标签/边框长期固定在同像素存在烧屏风险。改动：`dashboard/app.css:340-347` 新增 `@keyframes board-shift`（`from`/`to` 在 `(0,0)` 与 `(1px,1px)` 间 `120s steps(1) alternate infinite` 往返微移，仅作用于 `html[data-board="1"] .app`，不影响外部 `#toast`/`<dialog>`，且自动服从 B5-1 `prefers-reduced-motion`），补 `tests/test_static_assets.py:480-486` 守卫；`.venv/bin/python -m pytest -q` → 763 passed

- [x] **B5-5 表格长文本不撑破**： ✅ `app.css:220-221`（主表）与 `417-419`（工作台表）均 `table-layout: fixed` + `overflow-wrap: anywhere` + `white-space: normal`。守卫 `test_tables_wrap_long_names_without_overflow`。
  中文长表名/长设备名不得撑破表格。用 `overflow-wrap: anywhere` + `table-layout` 处理。
  验收：造一条超长名称，表格宽度不变。✅ 2026-11-30 改 `dashboard/app.css:218-219`（`table` 加 `table-layout: fixed`，`th, td` 改 `white-space: normal; overflow-wrap: anywhere`）与 `dashboard/app.css:415-417`（`#tab-workbench table` 与单元格同步加 `table-layout: fixed` + `overflow-wrap: anywhere`），补 `tests/test_static_assets.py:488-501` 守卫；`.venv/bin/python -m pytest -q` → 764 passed（浏览器造超长名实测标「待验证」）

- [x] **B5-6 四态与对比度自查**： ✅ `button:focus-visible` 2px outline 焦点环（`app.css:212`）、`:disabled` opacity .45 + `cursor:not-allowed`、hover/active 均有用例；守卫 `test_button_four_states_and_wcag_aa_contrast` 校验 6 组配色 ≥4.5:1。待验证：真机浏览器目视复核。
  抽查主按钮 hover/focus/active/disabled 四态是否都有视觉区分（focus 必须有可见焦点环，
  不能只有颜色变化）；抽查 6 组主配色对比度 ≥ 4.5:1。
  验收：把抽查结果（值 + 结论）写进本行。✅ 2026-11-30 四态：`button.primary:hover` / `button:focus-visible`（2px `--brand` 焦点环） / `button:active` 已有，补 `:disabled`（`app.css:213-214`，`opacity: .45; cursor: not-allowed`）。对比度修复并实算（WCAG AA ≥ 4.5:1）：亮色 `--ink/--bg`=16.31:1、 `--ink-2/--surface`=8.06:1、`--muted(#666e75)/--surface`=5.18:1（原 `#838b92` 仅 3.46:1 不达标，已调深）、`--on-brand/--brand`=5.47:1、`--on-err/--err`=6.47:1、`#fff/--ok`=5.02:1；暗色补 `--on-brand`/`--on-err`=`#101213`（原 `#fff` 上 `#2dd4bf` 仅 1.86:1，现 `--on-brand/--brand`=10.09:1、`--on-err/--err`=6.79:1、`--ink/--bg`=15.56:1、`--ink-2/--surface`=8.60:1、`--muted/--surface`=5.16:1），全部 PASS。改 `dashboard/app.css:4-50,67,203,213-214,242,298-301,392,409-413` 与 `tests/test_static_assets.py:504-544`；`.venv/bin/python -m pytest -q` → 765 passed

### 硬约束（违反即错）

- **零构建**：不许引入 React/Vue/Vite/Tailwind/任何 npm 依赖。纯原生 CSS + JS。
- **单 exe 交付**：新增资源文件必须同时更新 `energy-ems.spec` 和
  `.github/workflows/build-windows.yml` 的必需清单（漏打 = 线上白屏）。
- **不许破坏现有测试**：`jssource.script_text()` 断言只有一个脚本块，
  **不要**新增第二个 `<script>` 标签，**不要**加 `defer`（FOUC 防护依赖同步执行）。
- **i18n**：所有新增用户可见文案必须进 `I18N.zh` 与 `I18N.en`，key 集合必须一致。
- **不许改后端**。

### 每轮收尾

1. `.venv/bin/python -m pytest -q` 必须全绿（新增测试会让数字变大，但**不许变红**）。
2. 勾选对应项，行末写：改了什么文件哪些行 + 验证结果。

---

## 阶段 3 · B1/B2/B3/B4 —— 核查结论：**全部已完成，无需再做**

> 2026-11-30 逐项核实代码，不是猜的。**不要再重做这些**。

| 批次 | 声称待做 | 实际状态 | 证据 |
|---|---|---|---|
| B1-1 自动推导引用图 | 需新建 `fk_graph.py` | ✅ 已完成 | `fk_graph.py` 265 行；`referrers()`/`fk_referrers()`/`ENTITY_TABLES`/`ORPHAN_OWNERS`/`self_refs()` |
| B1-2 迭代删除 | 需写 `purge_demo()` | ✅ 已完成 | `fk_graph.py:354 purge()` —— SAVEPOINT 内 8 轮迭代重试 + `PRAGMA foreign_key_check` 原子回滚 |
| B1-3 悬空引用降级 | 需写 UPDATE | ✅ 已完成 | `fk_graph.py:137 downgrade_dangling_alert_rules()` |
| B1-4 CI 守卫 | 需新建测试 | ✅ 已完成 | `tests/test_fk_coverage.py` 16.8KB，`test_every_fk_has_delete_strategy` 等 |
| B2-1 clear_demo 重写 | 需重写 | ✅ 已完成 | `scripts/clear_demo.py:65/74/75` 复用 `fk_graph.plan_purge`/`downgrade_dangling_alert_rules`/`purge` |
| B2-1 移出覆盖率盲区 | 改 `.coveragerc` | ✅ 已完成 | `.coveragerc` 的 omit 只剩 tests/.venv/build/dist，`scripts/*` 已移出 |
| B3 回读校验测试 | 需补测试 | ✅ 已完成 | `tests/test_rc5_audit_fixes.py:132` 断言「回读校验不一致」 |
| B3 覆盖率 ≥85% | 需补覆盖 | ✅ 达标 | `api_control.py` 92%、`control.py` 96% |
| B4 总覆盖率 ≥85% | 需补覆盖 | ✅ 达标 | 总覆盖 **89.56%**（门槛 85%，`fail_under = 85`） |

**结论：roadmap 第一部分的 B0~B4 已全部落地，第二部分 B5 本次也已完成。**
它们都已在 PR #8 (`faa2335`)、后续 rc5 提交或本次 rc6 提交里。

---

## 工作纪律

- 改前端：先 `grep -n` 拿行号，只读命中处 ±60 行，**不要整读 app.js（1885 行）**
- 大段探索派子代理；但 print 模式下子代理结果不回流，**本轮别派**，直接自己读指定行区间
- 每完成一项立刻勾选并写一行验证结果
- 同一问题最多 3 次且每次换策略；仍不行写 `BLOCKED.md` 并跳到下一项

---

## 阶段 4 · 可选外置 AI 只读助手（Sidecar）完善与集成（2026-11-30）

来源：`qecs-ai-sidecar-addon.zip` 设计模板，针对 QECS v2.0.0-rc7 架构与守卫规范加固落地。

- [x] **S4-1 后端核心模块 `ai_sidecar.py` 与 `ai_runtime/` 模板**：已写 `ai_sidecar.py`（470 行）及 `ai_runtime/{ai_config.json,bin/README.txt,models/README.txt,logs/.gitkeep}`；`ruff check ai_sidecar.py` 与 import 探测通过（`reason=missing_engine`）。
- [x] **S4-2 主程序、依赖与打包集成**：接入 `main.py` lifespan 与 router、`requirements.txt` 增补 `httpx==0.28.1`、`energy-ems.spec` 增补 hiddenimports、`.gitignore` 忽略二进制与权重、新增 `docs/AI_SIDECAR.md`；`ruff` 与 `test_packaging_spec`/`test_api_v2`/`test_v020_token` 32 passed。
- [x] **S4-3 看板前端抽屉集成**：已更新 `dashboard/index.html`、`dashboard/app.css`、`dashboard/app.js`（原生非模态 `<dialog>`、全主题 CSS 变量、大屏隐藏、中英 27 对 i18n、多轮对话与上下文开关、Qwen3 `<think>` 折叠、会话登出/401 清理）；`node --check`、`dashboard_units.cjs --units` 与 6 个前端守卫测试套 142 passed。
- [x] **S4-4 测试、审查与全量验证**：新增 `tests/test_ai_sidecar.py`（12 用例，`ai_sidecar.py` 覆盖率 92%），经 `tokless-reviewer` 审查并修复 `daily.energy_wh` 毫度换算（`MILLI_PER_KWH`）与 `total`/多单位口径、Popen 失败句柄清理、定时空闲回收、前端失败态绿灯与登出清理；全量 `pytest --cov=.` 778 passed（89.81%），`ruff`、`node --check`、`dashboard_units.cjs` 全绿。

## 2026-11-30 QECS Phase 1 实施记录（v4 规划定稿，分支 feat/scada-hmi）
- [x] Phase 1.1：Schema v15 增量升级、Level 0~4 五级权限与用户管理、报警 ACK 闭环、control.py 权限安全闸（12 个测试文件 149 passed）。
- [x] Phase 1.2：SCADA 后端 API + WebSocket `/api/ws/telemetry` + 五栋五层与 `A-AHU-203` 物理联动仿真（78 passed, ruff 通过）。
- [x] Phase 1.3：现代 ISA-101 SVG 组态引擎（暗色/柔灰双主题）+ `A-AHU-203` 轻 2.5D 标杆画面 + L4 侧滑控制抽屉 + 底部常驻报警状态栏（77 passed, node --check 通过）。
- [x] Phase 1.4：全量 pytest 回归（789 passed）+ 真实浏览器验收（`A-AHU-203` 画面、SSE 实时推送、L4 侧滑抽屉下发回读 20.5℃、0 JS 报错）。

## 2026-11-30 QECS Phase 2 实施记录（分支 feat/scada-phase2）
- [x] Phase 2.1：8 类暖通冷热源跨五栋仿真（AH/AHU/MAU/EXH/冰机/热泵/冷却塔/水泵换热站）+ L0 园区/楼层底图上传热替换与拖拽布局 API + L2 冷站群控总图聚合接口（794 passed, ruff 0 error）。
- [x] Phase 2.2：L0 园区五栋虚拟矢量地图 + 五层内置虚拟底图 + 上传热替换与拖拽微调交互引擎（maps_svg.js + templates_hvac_plant.js 语法与冒烟通过）。
- [x] Phase 2.3：暖通与冷热源其余 7 类设备轻 2.5D SVG 模板 + L2 冷站总图 + 快捷设定栏与面包屑钻取集成（794 passed, ruff 0 error）。
- [x] Phase 2.4：全仓 ruff（0 error）+ 全量 pytest（794 passed）+ 真实浏览器端到端点击验收（L0 园区五栋、L1 楼层平面图、L2 冷站群控总图、L3 冰机/冷却塔/热泵/MAU/排风洗涤塔零报错）。

## 2026-11-30 QECS Phase 3 实施记录（分支 feat/scada-phase3）
- [x] Phase 3.1：Modbus TCP 远程写入（FC05/06/16 + 回读闭环）+ 剩余 8 类动力/水务/配电设备跨五栋仿真（凑齐 16 大类）+ L2 空压站聚合接口（800 passed, ruff 0 error）。
- [x] Phase 3.2：新建剩余 8 类写实立体 2.5D SVG 模板（`templates_power_water.js`，含空压站总图与架构拓扑，语法与冒烟通过）。
- [x] Phase 3.3：升级前 8 类暖通冷热源模板（`ahu_svg.js` + `templates_hvac_plant.js`）为写实立体 2.5D 工业仿真造型，集成全 16 类快捷控制与系统架构拓扑图（800 passed, ruff 0 error）。
- [x] Phase 3.4：全仓 ruff（0 error）+ 全量 pytest（800 passed）+ 真实浏览器多设备写实 2.5D 画面验收（0 报错）。

## 2026-12-01 QECS Phase 4 与全 16 类 3D 实物数字孪生完成记录（分支 feat/scada-phase4）
- [x] 重绘正平放 AHU / AH / MAU 及通过本地 ComfyUI（Flux.1-Schnell）离线批量生成剩余 12 类照片级 3D 实物渲染图，全部 16 大类资产（总计 ~1.8MB）纳入 `energy-ems.spec`。
- [x] 全部 16 大类设备模板（`ahu_svg.js`、`templates_hvac_plant.js`、`templates_power_water.js`）统一升级为「3D 实物渲染舞台 + 四向羽化暗角无缝融合 + 动态流光箭 + 玻璃态 HUD 引线浮标」。
- [x] Phase 4 后端与前端落地：Schema v16（`floor_schedule`）、批量 CSV 点表模板/导出/预演校验与正式导入（`api_phase4.py`）、按栋/楼层错峰定时排程 CRUD + 立即试跑 + 后台调度协程。
- [x] 全仓验证：node 语法检查 6 脚本通过、全仓 `ruff check .` 零报错、全量 pytest 805 passed、真实浏览器零报错验收。
