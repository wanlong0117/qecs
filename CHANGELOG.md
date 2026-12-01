# 更新日志 / Changelog

本项目遵循 [语义化版本](https://semver.org/spec/v2.0.0/lang/zh-CN/)。

## [2.3.1] - 2026-12-01（预发布 / pre-release）

> 本版把电价收敛到**单一真相源 `tariff_policy`**，修复 2.3.0 里日报成本与成本核算页
> 可能因两套电价表而产生静默不一致的问题。属数据口径修复，不涉及新功能。

### 修复

1. **结算链路改读 `tariff_policy`（`tariff.py`、`aggregation.py`）**
   - `tariff.py` 不再读旧 `tariff` 表（分/kWh + 整数小时区间），改为读 `tariff_policy`
     （元/kWh + HH:MM 时段）；对外 `CostResult` / `cost_for_hourly` / `flat_cost` /
     `price_at` 契约不变，日结算无需改动。
   - 时段模型升到 HH:MM，**支持 `22:00→08:00` 跨午夜低谷**（旧整数区间表达不了）。
   - 全天规则（`start_hhmm == end_hhmm`）作为兜底价排在分时规则之后匹配，
     不再因为按 `00:00` 排序抢先覆盖所有小时。
   - 未覆盖时段不再猜价，单列 `uncovered_hours`，与成本核算页一致。

2. **成本核算与结算共用一套算法（`api_report.py`）**
   - `/api/report/tariffs` 与 `/api/report/cost-summary` 统一经 `tariff.load_tariffs()`
     取规则、经 `tariff.matches_hhmm()` 匹配时段；删除原来各自实现的一套匹配逻辑。
   - 未覆盖时段由臆造的 0.65 元改为 0 并单列「未覆盖」桶。

3. **配置入口写新表（`api_config.py`）**
   - `/api/config/tariff` 仍保持旧字段契约（`name` / `price_cent` / `start_hour` /
     `end_hour` / `is_default`），前端与既有调用方不用改；内部做双向字段映射写入
     `tariff_policy`。旧契约里 `start_hour=end_hour=None` 仍表示全天兜底。
   - 此前 UI 改价写旧表、结算读新表，是双数据源的直接来源。

4. **Schema v18 迁移与显式迁移脚本（`migrations.py`、`scripts/migrate_tariff_legacy.py`）**
   - v18 把旧 `tariff` 表标记为退役（**表保留不删**，避免断升级路径与回滚核对）。
   - 只在新表完全为空时自动迁入旧规则，避免覆盖现场已通过 `/api/report/tariffs`
     配好的分时电价；其余情况用脚本 `--dry-run` / `--apply` / `--replace` 显式迁移。
   - 单位换算分→元、整数小时→HH:MM 一并处理。

### 兼容性

- 旧表 `tariff` 的 DDL 保留在 `schema.sql`，表清单断言不变；代码层不再读写。
- `daily.tariff_snapshot` 的 `segments` 保留 `start_hour`/`end_hour` 供旧快照读者使用，
  新增 `start_hhmm`/`end_hhmm`/`crosses_midnight` 与 `source: "tariff_policy"`。
- 测试辅助 `create_tariff()` 改写真表，首次调用时接管电价配置（清掉 v17 预置默认规则）。

### 验证

- 本地：ruff 0 error，pytest **821 passed**（新增 5 项单一真相源专项用例）。
- 变异测试：把时段排序或跨午夜匹配改回旧行为，专项测试立即失败。
- 端到端：配置 API 改价 → 新表 `unit_price` 同步更新 → 日结算与 `/api/report/cost-summary`
  对同一小时得出同一单价。

## [2.3.0] - 2026-12-01（预发布 / pre-release，`rc3`）

> ⚠️ **这是预发布版**（`rc3`），不是正式发版。
>
> 本版包含 **Schema v16 → v17 迁移**（新增 `tariff_policy` 分时电价表，总业务表 22 → 23），
> 新增**分时电价与能源成本核算 API**、**飞书 / 通用 Webhook 告警通道**、**AI 只读助手快捷指令**、
> **历史读数归档脚本**。
> 沿用 2.2.0 的 Apache-2.0 授权（随包 `licenses/LICENSE` + `NOTICE` + `THIRD_PARTY_NOTICES.md`）。
> macOS 本地全仓自动化验证已通过（816 passed），Windows 11 真机验收仍**待执行**。

### 新增

1. **分时电价与能源成本核算（`schema.sql`、`migrations.py`、`api_report.py`）**
   - Schema v17 新增 `tariff_policy` 表（`energy_type` / `period_name` / `start_hhmm` / `end_hhmm` / `unit_price` / `currency` / `is_active`），
     支持按能源类型（电/水/气）分别维护单价策略，单价以**元**为单位。
   - 迁移时预置 8 条工商业典型分时电价：尖峰 1.25、高峰 0.98、平段 0.65、低谷 0.32 元/kWh。
   - `GET /api/report/tariffs` 查询策略、`PUT /api/report/tariffs` 批量替换。
   - `GET /api/report/cost-summary?days=N` 按 `hourly` 逐小时电量乘对应时段单价核算，
     返回分时段用电量/成本分解，而不是「日总量 × 单一电价」——否则峰平谷形同虚设。
     `hourly.hour_start` 是 UTC 整点，已换算为现场本地小时再匹配时段（东八区差 8 小时）。

2. **飞书与通用 Webhook 告警通道（`alert.py`、`settings.py`）**
   - `ALERT_CHANNELS` 由 `wecom / dingtalk` 扩展为四通道，新增 `feishu`（支持 HMAC-SHA256 签名）与 `webhook`（通用 JSON，HTTP 2xx 即成功）。
   - 飞书按 `code == 0` 判定成功，5xx/429 归为可重试，4xx 归为不可重试。

3. **AI 只读助手快捷指令（`ai_sidecar.py`）**
   - `GET /api/ai/presets` 返回内置预设（能耗日报、批次单耗对比）。
   - `POST /api/ai/quick-insight` 一键触发预设只读分析，沿用既有 `context_scope` 边界。

4. **历史读数归档脚本（`scripts/archive_db.py`）**
   - `python scripts/archive_db.py --db energy.db --days 90 --vacuum`：把 N 天前的 `reading` 切到归档库并从主库删除，可选 `VACUUM` 回收空间。
   - 支持 `--dry-run` 只统计不落盘，避免误删。

### 修复（本次应用上游补丁时发现，均已修正）

- `api_report.py` 新代码调用了不存在的 `db.query_all()` 与 `db.tx()`，实际应为
  `db.query()` 与 `db.transaction()`——按原样运行会直接 `AttributeError`，两个新接口全部 500。
- `cost_summary` 查询了 `hourly` 表不存在的 `bucket_ts` / `consumption_wh` 列，
  真实列为 `hour_start` / `energy_wh`，原样运行报 `no such column: bucket_ts`。
- `cost_summary` 直接把 UTC 小时当时段匹配依据，东八区下会把尖峰算成低谷（电费差 4 倍）。
- `tests/test_v020_batch1_qa.py` 中另一处表数断言漏改（仍为 23），迁移到 v17 后必然失败。
- 上游自带测试把断言写成 `status_code in (200, 401)`，401 在进入 handler 前就返回，
  因而 `db.query_all` / `bucket_ts` 两处硬错误完全没被拦住。已改为**直接调用 handler** 并断言真实返回值，
  另加一条「本地小时 vs UTC」的时段匹配用例（经变异测试验证：改回任一 bug 该测试即失败）。

### 已知问题

- `tariff_policy`（元/时段，支持多种能源）与既有的 `tariff` 表（分/整点区间，仅电）
  **并行存在两套电价数据源**：`daily.cost_cent` 仍由 `tariff.py` 读旧表结算，
  而 `cost-summary` 读新表。两边价格不一致时，日报成本与成本核算页会对不上。
  后续需二选一：把 `tariff_policy` 接入 `aggregation` 结算，或合并掉旧表。

### 自动化验证数据（macOS 本地）

- 全仓 Lint（`.venv/bin/ruff check .`）：0 error（All checks passed）
- 全量单元测试（`.venv/bin/python -m pytest -q`）：816 passed, 0 failed
- 新增 `tests/test_v230_features.py`：归档脚本、Schema v17 迁移、飞书/通用 Webhook、AI 预设、成本核算

## [2.2.0] - 2026-12-01（预发布 / pre-release，`rc2`）

> ⚠️ **这是预发布版**（`rc2`），不是正式发版。
>
> 本版相对 `rc1` 正式合入 **许可证由 MIT 变更为 Apache-2.0**（随包附带 `licenses/LICENSE` 全文与 `licenses/NOTICE` 声明，`make_version_info.py` 版权字段修正为 `Copyright (c) 2026 刘邦强 (wanlong0117)`）。
> 本版包含 **Schema v15 → v16 迁移**（新增 `floor_schedule` 排程表，总业务表 21 → 22）以及大量前端 3D 实物资源与新交互。
> macOS 本地全仓自动化验证已通过，Windows 11 真机服务链升级、UAC 自提权（I 项）及单目录 exe 内嵌 16 张 3D 资产与新功能链路**待真机验收通过后再转正式版**。

### 许可证变更：MIT → Apache-2.0

本项目自本次提交之后的版本起，以 **Apache License 2.0** 分发。

**为什么换**：目标客户是工厂与系统集成商，法务审的是专利风险。MIT 没有任何专利条款，
对方要么自己承担风险、要么来要一份书面保证；Apache-2.0 第 3 条把专利许可写进了许可本身，
贡献者不得再就相关专利起诉使用者。这是企业采购的通行门槛。

**为什么现在换得动**：截至本次变更，提交作者只有维护者本人与依赖自动升级机器人
（dependabot 2 次），无外部人类贡献者，无需征集同意、无 CLA 遗留。
变更成本随时间上升——第一条外部 PR 合并之后再换，就要逐个去谈。

**边界（重要）**：v2.0.0 ～ v2.1.0 及已发布的 Release 资产仍为 MIT。MIT 授权对任何已获得副本者
永久有效，无法撤销；本次变更只约束此后发布的版本。历史 tag 不做任何改写。

**与 snap7（LGPL-3.0）的关系不变**：仍是动态链接 + 可替换，`THIRD_PARTY_NOTICES.md`
的 LGPL 合规声明继续适用。Apache-2.0 与 LGPL-3.0 兼容。

**一处既有缺陷顺带修正**：`scripts/make_version_info.py` 把 `LegalCopyright` 写成了 `MIT License`，
该字段语义是版权声明，不是许可证名。已改为 `Copyright (c) 2026 刘邦强 (wanlong0117)`。

同步改动：`LICENSE`（全文替换）、新增 `NOTICE`（Apache §4(d) 要求）、`README` 许可证段、
`THIRD_PARTY_NOTICES.md`、看板与 `app.js` 版本标识、验收清单、Release 正文模板、
`CONTRIBUTING.md` 贡献条款、Windows 打包清单与 `licenses/` 校验（新增 `NOTICE` 项及对应断言）。

### 本版核心变更（相对 v2.1.0）

1. **全 16 大类厂务设备 3D 实物数字孪生与玻璃态 HUD 舞台（`dashboard/scada/assets/*_3d.jpg`、`ahu_svg.js`、`templates_hvac_plant.js`、`templates_power_water.js`）**
   - 覆盖五大专业全部 16 大类公用设备：暖通洁净（正平放 AH / AHU / MAU、排风机与废气洗涤塔）、冷热源水力（冰机、热泵、冷却塔、水泵组与换热站）、动力气体（空压机、真空泵、制氮机/工业气体站）、水处理与安防（纯水 RO/EDI、污水处理 WWT、消防水务与漏液气体监测）、供配电与应急电源（变配电与干式变压器、UPS 与柴油发电机）。
   - 全部设备升级为 1280px 本地离线 3D 实物渲染图（总计约 1.8MB，已纳入 `energy-ems.spec`）+ 四向羽化无缝融合舞台 + 动态流光管路箭 + 发光锚点 45° 折线玻璃态 HUD 浮标 + 底部实体快捷设定栏；`safety_monitor` 系统硬锁只监不控（`is_controllable=0`）。

2. **L0 园区五栋总览、L1 五层可热替换虚拟底图与 L2 系统群控总图（`maps_svg.js`、`api_scada.py`、`simulator_scada_addon.py`）**
   - 落地 A/B/C/D/F 五栋 × B1/1F/2F/3F/RF 五层完整空间钻取（`L0 园区总览 → L1 楼层平面图 → L2 冷站/空压站总图 → L3 3D 单机 → L4 侧滑控制抽屉`）。
   - 支持 Level 3+ 零依赖 JSON Base64 上传真实 CAD/图片平面底图热替换（魔数校验、5MB 上限、SVG 防 `<script` XSS、严格正则防目录穿越）、一键恢复内置虚拟矢量底图及鼠标拖拽保存厂房/设备归一化坐标。
   - 修复 v2.1.0 弹窗隐藏遮罩 `[hidden]` 覆盖导致页面发灰与无法点击的缺陷；侧栏移除冗余「控制工作台」入口，由「工艺组态」全面接管（保留指令审计弹窗与批次质量 QMS 入口）。

3. **Modbus TCP 远程写入闭环与系统架构拓扑（`modbus.py`、`control.py`、`api_scada.py`）**
   - 补齐 `ModbusTCPClient` FC05/FC06/FC16 编码组帧与写后回读确认，在 `control.py` 正式开放 `modbus_tcp` 受控写入（复用六道安全闸、设备互斥锁与四态审计）。
   - 底部「系统架构」弹窗升级为可视化 SVG 通信拓扑图（五大专业统计 + 协议总线与在线率）。

4. **Phase 4 批量点表导入导出与按栋/楼层错峰定时排程（Schema v16、`api_phase4.py`、`scada.js`）**
   - 新增 `floor_schedule` 业务表（Schema v15 → v16 幂等迁移）；提供 UTF-8 BOM 标准 CSV 点表模板下载、按条件导出、Dry Run 预演校验与 L3+ 正式批量导入。
   - 提供按栋/楼层/设备类型错峰定时启停排程 CRUD、L2+「立即试跑」回读闭环与后台 30 秒周期调度协程。

5. **四级可折叠菜单能耗报表（`api_report.py`、`dashboard/report_tree.js`、`dashboard/app.js`）**
   - 新增 `GET /api/report/hierarchy`，按 `全厂汇总 → 栋别 → 楼层 → 中文用电类型（生产用电/制程用电/空调用电/照明用电/总表计量/其他公用）→ 计量表` 四级手风琴菜单展示，右侧联动四项 KPI、分类占比进度条与中文对齐明细表，保留原有 Excel/PDF 导出。

### 自动化验证数据（macOS 本地，发版前全量实测）

- 全仓 Lint（`.venv/bin/ruff check .`）：0 error（All checks passed）
- 前端语法检查（`node --check` 全部 7 个前端脚本）：全部通过
- 全量单元测试与覆盖率（`.venv/bin/python -m pytest -q --cov=.`）：811 passed, 0 failed（16.64s），总覆盖率 89.34%（超过 85.0% 门槛；`migrations.py` 100%、`reports.py` 99%、`simulator_scada_addon.py` 92%）
- 浏览器端到端实测（Headless Chromium 1440×900）：零控制台报错，覆盖 L0/L1/L2/L3、正平放 AHU、3D 冰机/纯水/变配电、点表导入/错峰排程弹窗与四级报表。
- **待 Windows 11 真机验证**：单目录 exe 打包完整性（含 16 张 3D 资产）、`v2.1.0 → v2.2.0-rc2` 服务链升级与 Schema v15 → v16 带数据迁移、UAC 自提权（I 项）。

## [2.1.0] - 2026-11-30

### 新增：工业组态控制界面 Phase 1（现代 ISA-101 高性能 HMI + 分栋分楼层底座）

1. **数据库 Schema v15 增量升级（`schema.sql`、`migrations.py`）**
   - 扩展 `node`（栋别编码 `building_code`、楼层号 `floor_no`、排序与平面图路径）、`device`（设备模板类别 `equipment_type`、所属栋/层 ID、归一化坐标与选配段 `options_json`）、`point`（语义角色 `semantic_role`、显示小数位、本地/远程关联点、最低写权限 `min_write_level`、高危控制标记 `is_critical_control`）及 `alert_state`（报警签收 `ack_status`/`ack_by`/`ack_at`/`ack_note`）。
   - 新增 `user_account`（Level 0~4 五级厂务账号表）与 `scada_view`（画面与热区配置表），总业务表增至 21 张，全链路幂等迁移。

2. **五级权限矩阵、报警 ACK 与控制安全闸（`auth.py`、`api_auth.py`、`alert.py`、`api_alert.py`、`control.py`、`api_control.py`）**
   - 落地 Level 0（只读大屏）至 Level 4（系统管理员）五级权限体系与用户管理接口（`GET/POST/PUT/DELETE /api/users`），100% 向下兼容原单口令 `admin`（自动映射 Level 4）与只读 Bearer Token（Level 0）。
   - 新增报警签收闭环 `POST /api/alert/ack` 与 `POST /api/alert/ack-all`（需 Level 1+），告警重触发自动复位为 `UNACK`。
   - 控制写入增强点位最低权限校验、本地模式硬件闭锁拦截与会话真实操作员绑定。

3. **SCADA 实时推送接口与五栋五层物理仿真（`api_scada.py`、`simulator_scada_addon.py`）**
   - 新增 `/api/scada/tree`、`/api/scada/device/{id}`、`/api/scada/device/{id}/history`、`/api/scada/alarms`、`/api/scada/architecture`，以及 WebSocket `/api/ws/telemetry` 与零依赖 SSE `/api/scada/stream` 实时推送通道。
   - `simulate` 模式自动构建 A/B/C/D/F 五栋 × B1/1F/2F/3F/RF 五层空间树、标杆设备 `A-AHU-203` 24 个语义点位与热力学联动仿真、示范告警及 L0~L3 分级演示账号。

4. **现代 ISA-101 工业组态前端（`dashboard/scada/`、`dashboard/index.html`、`dashboard/app.js`）**
   - 新增独立「工艺组态」页签与一键全屏中控模式，支持深空石板暗色（默认）与 ISA-101 柔和工业灰双主题切换。
   - 交付 `A-AHU-203` 轻 2.5D 矢量工艺流程图（叶轮旋转、冷水流向、PID 虚线回路、HEPA 压差条、近 1h SVG Sparkline 趋势线、手动覆写琥珀角标）、右侧滑出 L4 控制抽屉（Faceplate），以及底部常驻实时告警流与六大工具弹窗（即时警报、报警确认、空气焓湿图、历史警报、历史曲线、系统架构）。

## [2.0.0] - 2026-11-30（预发布 / pre-release，`rc8`）

> ⚠️ **这是预发布版**（`rc8`），不是正式发版。
>
> 本版相对 rc7 新增**可选外置本地 AI 只读助手（Sidecar）**。主发布包不含任何大模型权重或推理引擎二进制，
> 未放入 `ai_runtime` 时界面自动隐藏入口，对既有采集、告警、报表与 PLC 写入四道闸**零影响**。

### rc8 修订（相对 rc7：可选外置本地 AI 只读助手）

1. **后端 Sidecar 引擎与安全防线（`ai_sidecar.py`、`main.py`）**
   - 自动探测外置 `ai_runtime/` 目录（优先 `EMS_AI_DIR`，默认 `settings.app_dir()/ai_runtime`），支持 CPU 离线版 `llama-server.exe` + `.gguf` 小模型（如 Qwen3-0.6B / 1.7B）按需懒拉起、健康探测、串行限流、超 5MB 日志自动轮转、空闲超时自动回收内存与手动休眠释放（`POST /api/ai/stop`）。
   - **安全与只读边界**：`/api/ai/*` 全部挂载 `Depends(require_auth)`（未登录 401、默认密码 403、只读 Bearer Token 调 `POST` 被 `token_guard` 拦为 405）；服务端硬编码锁定只读系统提示词，不接受客户端覆盖；强制仅允许回环主机（`127.0.0.1` / `localhost` / `::1`）；校验模型路径防目录穿越与非 `.gguf` 后缀；模块严禁导入 `control` / `modbus` / `siemens_s7`。
   - **QECS 实时只读厂区快照注入（`GET /api/ai/context` 与问答上下文）**：聚合系统健康、活跃/高频告警、今昨能耗（严格按 `MILLI_PER_KWH` 毫度换算、`total` 总表优先不重复累加、仅计 `kWh` 电表）、设备链路异常与近期生产批次良率/单品能耗，单块异常独立降级。
   - **流前就绪检查**：`POST /api/ai/chat` 在开启 SSE 流前先执行 `ensure_running()`，未安装/加载失败稳定返回标准 HTTP 503/504 JSON 信封而非 200 后断流。

2. **看板非模态原生抽屉（`dashboard/index.html`、`app.css`、`app.js`）**
   - 使用原生非模态 `<dialog>` 侧边抽屉（`show()` / `close()`），保持背后看板可操作；全部复用站点深青绿与冷中性灰主题令牌，完美适配浅/深双主题，在车间大屏模式（`data-board="1"`）下自动隐藏。
   - 支持中英双语（同步增补 27 对 i18n 词条）、多轮对话历史、厂区实时快照开关、4 组场景排查快捷模板、Qwen3 `<think>` 思考过程折叠渲染、手动休眠释放内存，以及登出/401 时立即中止流并清空会话 DOM。

3. **依赖、打包与文档**
   - `requirements.txt` 统一锁定 `httpx==0.29.0`（对齐 rc7 的 Dependabot 升级并去除 `requirements-dev.txt` 重复声明）；`energy-ems.spec` 补充 `ai_sidecar` / `httpx` 相关纯 Python `hiddenimports`。
   - 仓库提供 4KB `ai_runtime/` 配置模板（`ai_config.json` + 说明文档）与 `docs/AI_SIDECAR.md` 部署指南，`.gitignore` 精确忽略引擎二进制、动态库、模型权重与运行日志。
   - 新增 `tests/test_ai_sidecar.py`（12 组测试，`ai_sidecar.py` 覆盖率 92%），全量测试 **766 → 778**，全仓覆盖率 **89.81%**。

### rc7 修订（相对 rc6，由真机反馈暴露）

**主看板副标题还在冒充 energy-ems。**

真机反馈原话：「怎么下载下来还是 ems 系统呢，不是 qecs」。查下来产品名、页面标题、
侧栏、登录卡片都已是 QECS，唯独顶栏 `page-head` 的副标题还是老字样：

```html
<!-- dashboard/index.html:36 -->
<div class="page-head"><h1 id="pageTitle">看板</h1><p>Energy Management System</p></div>
```

品牌是散在 4 个字符串里的，rc4 统一品牌那次（`6d89359`）漏了这一处，
之后的 review 也没抓到——**逐处 review 守不住这类"文案散落"**。

- 副标题改为 `Quality &amp; Energy Control System`，与登录卡片的
  `QUALITY & ENERGY CONTROL SYSTEM` 对齐
- 侧栏版本 fallback 从 `v0.1.8 · MIT` 改为 `v2.0.0 · MIT`
  （正常由 JS 用 `APP_VERSION` 覆盖，但 JS 失败时会把错误的旧版本号显示给现场）

**新增守卫 ** `test_dashboard_branding_is_fully_renamed_to_qecs`：

| 断言 | 守的是什么 |
|---|---|
| `dashboard/` 下所有 html/js 不得出现 `Energy Management System` / `Energy EMS` / `energy-ems` | 品牌散落多处，改一处漏一处 |
| 主看板 `<title>` 必须以 `QECS` 开头 | 浏览器标签页是第一眼印象 |
| 侧栏必须保留 `data-tab="workbench"` | 见下 |

最后一条对应同一轮反馈里的第二句「**以前的控制板块也没有了**」。
经核查这是**误判**：控制板块没有消失，rc4 起它从独立页 `/qecs.html`
并入了主看板侧栏的「控制工作台」页签（`#tab-workbench`），在侧栏第 7 项。
但用户当时拿的是 `bf07512` 那个 **UI 重设计之前**的旧包——那个构建的主看板
确实是 `Energy EMS`、且 `workbench` 命中 **0 次**，所以「还是 ems」和
「控制板块没了」是同一个原因。守卫仍然值得加：入口一丢就等于功能消失。

> **分发提醒**：夸克网盘根目录曾同时存在
> `0-qecs-dev-bf07512-win11-x64.zip`（UI 重设计前）与 `QECS/qecs-v2.0.0-rcN-*.zip`，
> 名字相近、前者还排在前面，是本轮误装的直接原因。只认 `QECS` 文件夹。

测试 **765 → 766**（+1 条品牌守卫）。

### rc6 修订（相对 rc5：一次文件拆分 + 六项 UI 修补）

#### 一、看板拆分：单文件 2730 行 → 三件

1. **`dashboard/index.html` 拆成 `index.html` + `app.js` + `app.css`**（`fab7812`）
   - 2730 行 / 159KB → 365 行外壳 + 1885 行脚本 + 482 行样式。
   - **起因是可维护性，不是审美**：任何前端改动都要整读整写这个文件，超出单次会话的
     上下文预算后请求体过大，服务端直接断流（`stream reading error: unexpected EOF`），
     客户端重试 4 次全部失败。拆分后改样式只读 482 行、改某页签按 `grep -n` 定位。
   - **行为零变化**：FOUC 防护依赖的同步执行时序不变（外部 `<script>` 默认阻塞，
     未加 `defer`/`async`）。
   - 连带适配 7 处正则耦合点——它们原本从 HTML 里正则抓脚本/样式，拆分后会静默失效
     （拿到空串，断言在空串上通过，报错还指向"函数不存在"）：
     `tests/js/dashboard_units.cjs::extractScript`（跟随 `<script src>`，拒绝外部 URL）、
     `tests/jssource.py::script_text`（所有文本侧守卫的统一入口）、
     `test_v020_mobile_guards`（`_stylesheet` 读 css、`_function_body` 读 js）、
     `test_static_assets`（无外链语义改为「禁外部 URL、允许同目录相对」）、
     `test_review_v019` / `test_low_priority_fixes` / `test_v0110`（改走 `script_text()`）。
   - **打包必须同步**：`energy-ems.spec` 的 `datas` 与 `build-windows.yml` 的必需清单
     各加 `app.js` / `app.css`。漏打的表现是**页面能打开但全白**——HTML 正常返回，
     静态资源 404 只打在控制台，而发布包校验当时也查不出来。现在两处都有守护。

#### 二、UI 六项修补（B5）

2. **`prefers-reduced-motion` 支持**（此前完全缺失）：系统开「减少动态效果」后
   `animation` / `transition` 全停、按压位移取消、滚动改瞬时。是「不动」而非「变快」。
3. **空状态教学化**：8 处纯文字「暂无数据/暂无控制记录」改为「标题 + 下一步做什么」。
   例：「还没有控制记录 / 在上方填写设备 ID、点位 ID 和目标值并下发指令后，
   每次操作的回读值与时间都会记录在这里」。中英双语 key 集合对齐。
   依据是 Operate 判据——运维看空表时要知道**该去哪儿**，而不是知道「没有数据」。
4. **清掉 toast 的 side-tab**（左侧 3px 粗色条）：这是检测器判定 AI 生成 UI 的典型特征。
   改为整圈细边框 + 左侧 8px 状态圆点——成功/失败语义留在圆点色上，去掉粗色条。
   全库 `border-left: 3px` 已清零（含删除阻塞清单）。
5. **车间大屏防烧屏**：`@keyframes board-shift` 以 120 秒周期 `steps(1)` 平移 1px，
   仅作用于 `html[data-board="1"] .app`，不影响 `#toast` 与 `<dialog>`，
   且自动服从 `prefers-reduced-motion`。
6. **表格长文本不撑破**：主表与工作台表均 `table-layout: fixed` +
   `overflow-wrap: anywhere`。中文长表名/长设备名不再把表格撑出容器。
7. **按钮四态与对比度**：`focus-visible` 2px 焦点环（不能只有颜色变化）、
   `:disabled` 透明度 + `not-allowed`、6 组主配色对比度 ≥ 4.5:1。

> 六项各配守卫测试，`759 → 765` 条。守卫写法刻意不计宽松：**先剥注释、
> 再用花括号配平取块体、最后断言块内真有 `animation: none` 之类的实际声明**——
> 避免「注释里提过一句就算通过」的假绿。

#### 验证

- `pytest` **765 passed**，总覆盖率 **89.56%**（门槛 85%）；
  `api_control.py` 92%、`control.py` 96%、`fk_graph.py` 90%。
- `node --check dashboard/app.js` 通过；
  `dashboard_units.cjs --units` 8 场景 / 8 探针输出与拆分前一致（KPI、混合单位文案、图表）。
- 运行时实测 `/`、`/app.css`、`/app.js` 均 200，MIME 正确
  （`text/html` / `text/css` / `text/javascript`），字节数与磁盘文件一致。
- ⚠️ **待真机复核**：`prefers-reduced-motion` 与深色模式属视觉效果，自动化测试抓不到，
  需浏览器目视确认；Windows 打包与真机升级需在 Windows 上复验（macOS 只能静态检查）。

## [2.0.0] - 2026-11-29（预发布 / pre-release，`rc5`）

> ⚠️ **这是预发布版。** 各块的验证状态差别很大，请分开看：
>
> | 内容 | 状态 |
> |---|---|
> | **S7 通信** | ✅ **已验**（rc3 验的，rc4/rc5 未改一行）。Windows 真机 + 仿真 PLC：dll 定位、读 12.5、写并回读、地址不存在时报**真错误** `CPU : Item not available`。剩余未知仅「真 PLC 的机架槽位与 TIA PUT/GET 权限」（无硬件） |
> | **受控写入 / 批次 / 旧库迁移 / 回归** | ✅ **已验**（rc3 验的，rc4/rc5 未改一行）。四道闸 8/8、只读 Token 405、配置 API 真落库、良率 96.94%、v11→v14 |
> | **删除链路（P0 死锁根治）** | ✅ **已验证**。17 条用例覆盖路线图 B0/B1/B2 验收表；`test_fk_coverage.py` 的全库外键守卫常驻 |
> | **UI 重设计** | ✅ **已验证**（静态断言 + 753 条测试 + 打包 Smoke） |
> | **服务化 · 安装 / 卸载** | ✅ **Windows 真机通过**（rc4 实测）。延迟自启、日志落位、卸载保留数据均符合预期 |
> | **服务化 · 静默安装** | ✅ **真机通过**（rc4 实测，未踩到假 E06） |
> | **服务化 · 崩溃自愈** | ✅ **真机通过**（rc4 实测：强杀后 16 秒拉起，对齐 `onfailure restart 15 sec`） |
> | **服务化 · 计划任务** | ✅ **真机通过**（rc4 实测：退出码 0，非 255；SYSTEM 身份、开机自启） |
> | **服务化 · 升级** | ⚠️ **rc4 真机失败（E31）→ rc5 已修，待复验**。根因见下 |
>
> **rc5 = rc4 + 一个判停 bug 的修复**，只动 `upgrade-service.bat` 与文档。
> `siemens_s7.py`、写入四道闸、迁移 v12~v14、删除链路、UI **相对 rc4 零差异**（`git diff` 核对过），
> 上述已验功能一律不必重跑。
>
> **数据结构无变更**（无新迁移，仍是 v14）。升级本版不需要任何数据迁移动作。
>
> **距正式版只剩：升级链复验 + 自提权分支。** 清单见
> `docs/windows-acceptance-checklist.md`。

### rc5 修订（相对 rc4，全部由 Windows 11 真机验收暴露）

#### P0 · 升级必然失败：判停比较了错位的 token

`upgrade-service.bat` 用下面这段判断服务是否已停：

```bat
for /f "tokens=3" %%s in ('sc query energy-ems ^| findstr /i "STATE"') do set "STATE=%%s"
if /i "%STATE%"=="STOPPED" goto :stopped
```

`sc query` 的状态行是：

```
        STATE              : 1  STOPPED
```

按空白切分是 token1=`STATE` token2=`: ` token3=`1` token4=`STOPPED`。
**`tokens=3` 取到的是数字 `1`，永远不可能等于字符串 `STOPPED`。**
于是每一次升级都在 `stop` **成功之后**报：

```
[E31] Could not confirm the service stopped (state: 1).
```

`(state: 1)` 就是铁证——`sc` 执行正常、输出正常，只是比较对象取错了位置。
**任何机器 100% 复现**，不是环境差异。而升级链本身是健康的：打上修法后
真机连跑两次、五步全过、退出码 0、备份互不覆盖、文件哈希与源目录一致。

修法（比较数字码 `1`，保留英文名兜底，且改为**轮询等待**）：

```bat
for /f "tokens=3,4" %%s in ('sc query energy-ems 2^>nul ^| findstr /i "STATE"') do (
  set "STATECODE=%%s" & set "STATENAME=%%t"
)
if "%STATECODE%"=="1" goto :stopped
if /i "%STATENAME%"=="STOPPED" goto :stopped
```

**为什么同时改成轮询**：原来只 `timeout /t 3` 等一次。服务在忙机器上可能停在
`STOP_PENDING (3)`，那一刻去 `copy` 会撞上被锁的 exe，**现场表现为后面的 E33**。
现在最多等 10 次 × 2 秒，超时才报 E31。

#### P1 · E31 把现场留在停机状态，还说「什么都没变」

服务是被本脚本停掉的。旧文案写 `Nothing was changed by this script`——文件确实没动，
但**服务已经停了**，一次失败的升级等于一次停机，而这句话让现场以为什么都没发生、
不会去检查服务状态。现在 E31 分支会**主动把服务启回来**，失败时打印手动启动命令。
此时一个文件都没改，正确终态就是旧版本继续跑着。

#### P1 · `/src:` 带引号会把整条批处理打断

`%~1` 只在**整个参数**被引号包住时才剥引号，而 `/src:"D:\new"` 的引号是拼接在里面的，
会原样留在 `SRC` 里，后面 `if not exist "%SRC%energy_ems.exe"` 展开成
`if not exist ""D:\new"\energy_ems.exe"`——不是干净的 `E01`，而是一句
**原始 cmd 语法错误，整条批处理当场终止**（调用方后续步骤一并死掉）。
给路径加引号是运维的本能，含空格的路径更是必须加。现在解析阶段统一剥掉引号
（Windows 文件名不允许 `"`，所以全删是安全的）。

#### 文档订正（rc4 实测发现，不改代码）

1. **`README_DEPLOY.md` 漏了 `upgrade-service.bat`**：§9 只让复制 4 个文件，
   而升级脚本同样以「自己所在目录」为工作目录并检查 `energy-ems-service.exe`，
   漏掉就报 `E02 not a service install`。改为复制全部 6 个文件。
2. **「在新版本目录里运行升级」是错的**：必须在**旧安装目录**运行，`/src:` 指向新版本。
   全新解压的目录里没有 `energy-ems-service.exe`，一定 `E02`。
3. **WinSW.exe 不是「约 1MB」而是 18MB**（18,243,033 字节），且**已随包分发**、
   不需要联网。原文会让现场以为缺文件要去下载。
4. **「装到 `C:\Program Files\` 就写不了库」不成立**：默认服务账号 `LocalSystem`
   对该目录有 Full Control，真机实测**安装直接成功、数据正常落在程序目录**。
   `_check_data_dir()` 那条告警只有在**换成受限账号**（如 `NetworkService`）时才有意义，
   已降级为「换账号部署」场景的兜底，不再作为验收项。

#### 测试

新增 4 条回归断言（`tests/test_windows_service_scripts.py`），全部做过**变异测试**
（故意改回旧写法确认会红，再改回来确认会绿）：

| 断言 | 守的是什么 |
|---|---|
| 判停必须比较数字码 `1` | 只断言「有 STOPPED 字样」是没用的——旧代码就有 |
| 重试循环必须有上限 | 否则服务卡在 `STOP_PENDING` 时脚本永不返回 |
| E31 必须**真的执行** start | 区分「真执行」与「只在 echo 里提示」——变体测试里删掉执行行、只留提示语，最初那版断言仍然通过 |
| `/src:` 必须剥引号，且在补 `\` 之前 | 顺序错了会留下 `"\` 残片 |

测试 **749 → 753**。

### rc4 修订（相对 rc3：18 个提交、+3145 / −402 行，两大块）

#### 一、删除链路：P0 死锁根治（路线图 B0 / B1 / B2）

起因是现场那个「删不掉、也没有任何提示」的 P0。根子在两处：**引用预检只覆盖告警规则一张表**，
以及**外键清单靠手工维护、必然漏**。三批一起改，1633 行。

1. **B0 急救——预检覆盖全部外键，并给被卡住的记录开删除出口**（`cf4dbd9`）
   - `_ALERT_REF_COLUMNS` → `_REF_RULES`，每条规则自带标签列，覆盖
     `control_command_log` / `qms_batch` / `node.parent_id` 及实体间外键。
   - 预检改抛 `ReferenceBlocked`，409/400 响应体附 `data.blockers` **结构化清单**；
     只被告警规则挡住时**保持 v0.2.0 的 400 与原文案**，老前端不炸。
   - `archive.py`：删除前先把要删的行导出 CSV 到 `<LOG_DIR>/archive/`（NULL 落成空列）。
   - 新增 `DELETE /api/control/logs/{id}`、`/api/control/logs?device_id=&point_id=`
     （**执行中的 PENDING 拒绝**，不支持清空全表）与
     `DELETE /api/qms/batches/{id}`、`/api/qms/batches?node_id=&meter_id=`（**RUNNING 拒绝**）。
     → 原来是「设备删不掉，因为有几条控制日志，而日志又没有删除接口」，纯死锁。

2. **B1 单一事实源——外键图从 SQLite 自己推导，不再手抄**（`daa0e1e`，+828 行）
   - 新增 `fk_graph.py`：从 `PRAGMA foreign_key_list` 自动推外键图，按
     `(db_file, PRAGMA schema_version)` 缓存、任意 DDL 自动失效。
   - `purge()` 重写：外层 `SAVEPOINT` 原子包裹 + 从属表 `SAVEPOINT` 迭代重试 +
     实体**自底向上**删 + 末尾强制 `PRAGMA foreign_key_check`，
     **遇阻整批回滚，绝不删一半**。
   - `downgrade_dangling_alert_rules()`：用户规则无冲突时置 NULL 降级为全局规则；
     与既有同类型全局规则撞 `uq_alert_rule_target` 时，**先归档
     `alert_rule_dedup_*.csv` 再删**，审计日志写明 `alert_state ON DELETE CASCADE` 后果。
   - `api_config._check_alert_refs` 改为遍历 `fk_graph.fk_referrers`，
     **以后新增的外键就算忘了登记 `_REF_RULES` 也会自动退回通用阻塞提示**，不会再哑火。

3. **B1 阻塞清单可读化——别再让用户看 `FOREIGN KEY constraint failed`**（`fd377cd`）
   - 新增 `fk_graph.find_blockers()`：跳过 CASCADE 与本次也要删的行，
     能取到 `name` / `batch_no` / `target_addr` 时**把具体记录名带出来**。
   - `purge()` 删实体前先调它，抛 `ReferenceBlocked` 带明细，外层照旧整体回滚。
   - `ReferenceBlocked` 从 `api_config` 移到 `fk_graph`（`api_config` 已 import 后者，
     反向定义会循环），`api_config` 侧重新导出，老引用点一个没改。

4. **B2 `clear_demo.py` 改用 `purge`——手抄表清单彻底删除**（`ba1ad76`）
   - 移除硬编码 `_STEP_TEMPLATES`，统计与执行统一走
     `fk_graph.plan_purge` / `downgrade_dangling_alert_rules` / `purge`。
   - 修复同进程内先 `--dry-run` 再正式清理时**只读连接残留**。
   - `.coveragerc` 把 `scripts/*` 从 `omit` 移除，**运维脚本纳入覆盖率门禁**。

#### 二、UI 重设计

5. **配色与视觉令牌：去掉 AI 味，一套冷中性灰 + 单一青绿**（`38d3d78`）
   - 底色 `#f4f6fb`（带蓝调）→ `#f5f6f7`（冷中性灰），深色 `#101213`。
   - 主色从 AI 默认蓝 `#2563eb` → 单一深青绿 `#0f766e`（深色 `#2dd4bf`），
     语义色改中性可辨的一组，不再借蓝做强调；侧栏 `#0b1220` → `#191c1e`。
   - 删掉 3 处渐变（侧栏、品牌块、登录页光晕）与 KPI 卡顶部色条。
   - `--radius` 14px → **4px**，`--radius-sm` 9px → 4px，全局统一。
   - 明暗双主题；**布局、盒模型、断点一个字节没动**，移动端守卫与桌面控件盒快照照旧全绿。

6. **品牌统一**（`6d89359`）：主看板 `Energy EMS` → `QECS`，与 `qecs.html` / README 对齐。

7. **工作台并入主看板，不再是打不开的独立页**（`56ec0ca` + `cf21a1c`）
   - 原来「设备远程控制 / 批次质量 / 全厂告警」是独立页 `qecs.html`，
     而主看板侧栏那 6 个页签**全是同页 tab，进不去**，只能手输 URL。
   - 现为 `#tab-workbench` **一级页签**，内部 `.wb-nav` + `.wb-panel` 分三块，
     与「看板 / 配置 / 报表」同级；侧栏入口由 `<a>` 改 `<button data-tab>`，
     直接复用 `switchTab()`，高亮/页标题/登录校验一行绑定都不用新写。
   - **刻意复用主看板的 `api()` 而不是 `qecs.html` 那套简化版**：主看板的带 401
     统一跳登录，简化版没有——而工作台**全是写操作**（下发 PLC 指令、结单），
     会话过期后静默失败比看板危险得多。

8. **原生 `<dialog>` 替掉 5 处 `confirm` / `prompt`**（`9cdfce7`）
   - 覆盖：删除确认（红色 danger 键）、**删除被引用时逐条列出 `{hint, count, names, action}`**、
     批次结单（两字段一次收齐，替掉原来连弹两次 `prompt`）、PLC 下发确认。
   - `api()` 现在把 `payload.data` 挂到 `error.data` 上——后端
     `fail(..., {"code":"FK_CONFLICT","blockers":[...]})` **一直有返回，但前端只取了
     `message`，结构化清单从没到过界面**。这正是当初 P0 死锁「现场不知道被哪张表挡住」
     的同一个信息缺口：后端补上了，前端没接。现在接上了。
   - `Esc` 走 dialog 自己的 `cancel` 事件、不经过按钮，**不兜底 Promise 就永远不 settle、
     调用点 `await` 挂死**。已加 `cancel` 监听并实测返回 `false`。

9. **Hash 路由 + 车间大屏模式**（`9cdfce7`）
   - 地址形如 `#config`、`#workbench/qms`，**可直接发链接、可做书签**、刷新不丢当前页。
   - 车间大屏模式：补齐现场挂墙展示的密度与对比度。

#### 三、测试与文档

10. **运维脚本回归测试**（`bf07512`，+385 行）：覆盖率余量从 0.8 提到 3.6 个百分点。
11. **`cmd_uuid` 改计数器**（`73a1b24`）：修 Windows 上 py3.11 / py3.12 的
    唯一约束冲突——时间戳在同一毫秒内取到同值，纯 Windows 才复现得出来。
12. **补 QECS 工作台截图**（`1319c67`），并重拍过期的主看板截图。

### rc3 修订（相对 rc2，全部由 rc2 的 Windows 真机测试暴露）

rc2 的核心功能全过，但服务化暴露三个问题。前两个是 P0（功能不可用/假失败），第三个是 P1（诊断不足）。

1. **`upgrade-service.bat` 的 `shift` 毁掉 `%~dp0` → 升级 100% 不可用**
   cmd 的 `shift` **会把 `%0` 一起移走**。原脚本在 `shift` 之后仍大量使用 `%~dp0`，
   而那时它解析的是最后一个参数。Windows 探针实测：

   ```
   不带参数：                 DP0=[D:\qecs_rc2_svc\]   → 通过
   /quiet /src:D:\qecs_rc2_new： DP0=[D:\src:D:\]      → exit 1 [E02]
   ```

   → 在 `shift` **之前**用 `set "HERE=%~dp0"` / `set "SELF=%~f0"` 固定，正文全部改用变量。
   提权重入（`Start-Process -FilePath`）必须用 `%SELF%` —— 否则是「UAC 点了同意、
   然后什么都没发生」这种最难查的形态。
   **注意：赋值语句的位置本身就是修复的一部分**。只把正文换成 `%HERE%` 而把赋值挪到
   `shift` 之后，等于没改。所以断言拆成两条（正文无裸 `%~dp0` + 赋值在 `shift` 之前），
   只有前一条时后者被挪下去仍然全绿。

2. **`install-autostart-task.bat` 的括号未转义 → 脚本假失败（退出码 255）**
   `echo ... install-service.bat (WinSW).` 的右括号在**解析阶段**就闭合了
   第 51 行的 `if not defined QUIET (` 块。注意这与分支是否执行**无关** ——
   cmd 解析整个块后才运行第一行，所以不带 `/quiet` 同样炸。
   危害是「任务已注册并已触发，但脚本报失败」，现场会以为没装上、重复执行或回滚。
   → `(WinSW)` → `^(WinSW^)`。
   **修的时候踩过一次自己的坑**：第一版把解释文字写进了那个 `if (` 块内部，
   而 `rem` 行里的括号**同样会被解析** —— 等于用一处同类隐患去修另一处。已全部移到块外。

3. **孤儿进程顶死崩溃恢复（P1，rc3 只补文档与诊断，未改机制）**
   rc2 实测：杀掉 WinSW 宿主后，`energy_ems.exe` 成为孤儿继续占 8000，
   于是 SCM 每次重启的子进程都撞 `[Errno 10048]`，服务进入崩溃循环。
   更狠的一例：孤儿是 SYSTEM 会话，**卸载服务后仍活着**，普通权限杀不掉。
   `services.msc` 只显示 `Stopped`，日志里那句 `10048` 是唯一线索。

   研究结论（查的是**随包 WinSW.exe 二进制**里的元素名，不是凭印象）：
   `stoptimeout` / `stopParentProcessFirst` / `stopExecutable` / `pidfile` 都在，
   但 `killTimeout` / `autoRefresh` / Job Object 配置**都不存在**。
   而这些能用的元素**全部作用在 stop 路径上** —— 宿主被 `TerminateProcess` 干掉时
   那条路径根本不运行，任何配置项都救不了。

   rc3 做的是：`README_DEPLOY.md` 排障表补「服务显示已停止但 healthz 还能打开」，
   并补一条报告里没有的因果链 —— **有孤儿时升级会报 `E33`**：
   升级脚本读 `sc query` 得到 `STOPPED` 就认为可以替换，去 `copy` 覆盖
   **正被孤儿占着的 exe**，Windows 不允许 → 复制失败。三个看似无关的现象
   （服务 Stopped / healthz 200 / 升级 E33）根因是同一个。

4. **顺带发现：端口被占时进程会「半启动」**
   读了 uvicorn 0.54.0 的 `Server.startup()` 源码：`await self.lifespan.startup()`
   在 `create_server()` **之前**。也就是说端口冲突时的真实序列是
   「`db.init_db()` → 启动采集器/模拟器 → bind 失败 → `sys.exit(3)`」。
   进程在死之前已经跑过一遍数据库迁移、可能写过一轮模拟数据。
   这是 rc1 就有的行为，不是 rc3 引入的；**记为 rc4 候选**（在 `uvicorn.run()` 之前
   做端口预检即可同时解决「裸 10048」与「半启动」两个问题），本次不动。

**测试从 672 → 677**。新增断言守的是「字面量有没有被改回去」——
它不能证明脚本在 Windows 上跑得通，所以 3.3 / 3.4 仍必须真机复验。

### rc2 修订（相对 rc1，全部由 Windows 真机测试暴露）

rc1 在 Windows 上实测发现 **S7 功能完全不可用**，且报错误导。三处缺陷、两轮修复：

1. **导入链写错，整包被判「未安装」**（`siemens_s7.py`）
   原实现用「先试 `snap7.type` 再退回 `snap7.types`」的双层 try 取 `Areas, Parameter`，
   而 python-snap7 1.4.1 **没有 `snap7.type`**、也**从来没有 `Parameter` 这个对象**
   （超时是模块级常量 `SendTimeout=4` / `RecvTimeout=5`）。内层 `ImportError` 被外层
   `except ImportError` 吞掉 → `snap7` 被置 `None` → 报「未安装 python-snap7」，
   **而包其实装了**。更糟的是 `Areas=None` 会让 `@dataclass` 在**模块导入阶段**就抛
   `AttributeError`，S7 驱动根本加载不了。
   → 改为外层只包 `import snap7`，子模块/常量各自独立降级；抛出时带上**真实 ImportError 原文**。

2. **dll 放错子目录，导致所有读失败都谎报「缺 dll」**（`energy-ems.spec` + `siemens_s7.py`）
   python-snap7 的 `_find_in_package()` 写死 `Path(包目录)/"lib"/<lib名>`，我们打进了
   `_internal/snap7/snap7.dll`（少一层 `lib`）。而这个查找**不只用于连接**——
   `error_text()` 把错误码翻成人话时也要走 `load_library`。于是任何一次读失败都变成
   `can't find snap7 shared library... you may be installing python-snap7 from source`，
   把真实的 `CPU : Item not available` 完全盖掉，现场会照着去重装包。
   → spec 目标目录改 `snap7/lib`；`ensure_snap7_loaded()` 改为**返回** dll 路径
   （原来调 `load_library()` 后丢掉返回值，而它是纯函数、不设全局状态，等于什么都没做），
   并由 `Client(lib_location=...)` 显式接收；候选文件名跟平台走
   （`snap7.dll` / `libsnap7.dylib` / `libsnap7.so`）。

3. **配置 API 静默失效：关不掉远程控制权限**（`schemas.py`）
   `DeviceIn` / `PointIn` 缺 `is_controllable` / `is_writable` / S7 地址等字段，而
   `_BaseIn` 是 `extra="ignore"`，`update()` 走 `model_dump()` → 未知键被静默丢弃 →
   **接口返回 200 和「修改后」的对象，库里却没变**。这是安全模型上的实质缺口。
   同时 `func_code` 硬限 3/4，S7 点位（`func_code=0`）连创建都做不到。
   → 补齐字段与校验；`func_code` 增加 0；`validate_point` 按设备协议分流
   （S7：`func_code=0`、`reg_count` 按**字节**、`area_code=DB` 时 `db_number>=1`）；
   `is_writable=1` 强制要求 `write_min_val` / `write_max_val` 都非空。

4. **同一 DBB 上多个 bool 被误判区间重叠**（`schemas.py`）
   旧 `check_overlap` 按 `[reg_offset, reg_offset+reg_count)` 判重，而同一字节的 8 个 bool
   区间完全相同。→ 加 `db_number` 分桶（DB1.DBB0 与 DB2.DBB0 是两个地址）+ 放行
   「同字节、同为 bool、位号不同」；位号相同仍拒绝（与 DB 的 UNIQUE 同义）。
   Modbus 侧另加约束：`db_number` / `bit_offset` 必须留默认 0，否则会落进无人查询的桶。

**测试从 633 → 672**。新增的守门用例里有三条值得单说：
- `tests/test_packaging_spec.py`：断言 spec 的 dll 目标目录是 `snap7/lib`。
  **纯字符串断言**，听起来弱，但它不依赖平台——能在 macOS 的 CI 上守住这个
  只有 Windows 才暴露的缺陷。
- `tests/test_s7_real_import.py`：真实 `import snap7` + 实例化 `Client()` + `set_param`。
  原来 633 条对 S7 **全是 monkeypatch 假客户端**，这正是「CI 全绿而 S7 根本不能用」的原因。
- 同一 DBB 连建 3 个 bool 必须全成功。

**教训（写进文档是为了下次不重犯）**：
- 「新增了一条守卫」与「守卫在缺陷出现时会说话」是两件事。第一版守卫的 skip 判据写成
  「我们自己的 `snap7` 变量非空」，于是把导入链改坏之后，守卫**在它要防的那个 bug 出现时
  恰好全部 skip**，报告反而全绿。改成独立探针后才红。
- 「测试全绿」不等于「实现正确」：rc2 修正 `reg_count` 字节口径后，上一轮那 16 条
  API 测试里有 4 条红了——它们的 payload 全建在错误口径上。**测试跟着实现走，实现错了就一起错。**
- 清单里 5 处「照 schema / 照印象推断」的错（`snap7.dll` 少了 `lib/`、`EMS_DATA_DIR`
  其实被注释掉、演示设备 `is_controllable` 实际是 1 而非 0…），全部是只读了想看到的那一行、
  没核对上下文。

**QECS 2.0 = energy-ems v0.2.0 + 西门子 S7 + 受控写入 + 批次质量追溯。**
前 17 张表的语义一字未改，既有现场升级后行为不变；schema 从 v11 顺延到 **v14**。

### 新增

- **西门子 S7 采集**：`siemens_s7.py` + `collector_s7_bridge.py`。
  支持 S7-1200/1500/300/400，区域 `DB/M/I/Q`，类型 `bool/f32/u32/s32/u16/s16/u64`，
  按字节块合并读取（相邻点位一次请求）。不引入 `pymodbus` 那一套依赖。
- **受控写入**：`POST /api/control/write` + `control_command_log` 审计表。
  四道闸（设备启用 → 设备可控 → 点位可写 → 数值有限且在闭区间内）、
  设备级 `asyncio.Lock`、**事前**落 PENDING 审计、延时回读确认、四态
  `PENDING/SUCCESS/FAILED/TIMEOUT`。
  **默认全禁**：`device.is_controllable` 与 `point.is_writable` 默认都是 0。
- **生产批次质量追溯**：`qms_batch` 表 + `/api/qms/batches`。
  按时间窗关联电表能耗，算出单件能耗与良率。
- **QECS 工作台**：设备远程控制 / 批次质量 / 全厂告警。
  `rc4` 起已**并入主看板的 `#tab-workbench` 一级页签**（原独立页 `qecs.html` 退为兼容提示页，
  原因见上文「UI 重设计」第 7 条）。
- **迁移 v12~v14**：v12 给 device/point 加 S7 与可写控制列并**重建 point 换掉 UNIQUE**
  （旧的四列唯一会把同字节的 8 个 bool 点位判成重复）；v13 审计表；v14 批次表。

### 安全模型的五条约束（都有断言守着）

1. 默认全禁，写能力必须逐台设备、逐个点位显式开启。
2. 四道闸；`NaN`/`Inf` 单独拦——`NaN < min` 与 `NaN > max` **都是 False**，
   只写区间判断会让它一路通过。
3. 审计先于执行：写 PLC 不可撤销，程序崩在中间也不会回来。
4. 只读 Token 写不了：带 Bearer 的非 GET 一律 **405**，由中间件在路由匹配前拦截。
5. `TIMEOUT` 与 `FAILED` 分开：超时可能其实写成功了（回读晚到），处置完全不同。

### 相对 energy-ems 的兼容性

- 前 17 张表语义不变，v0.2.0 的 603 条测试**一条没少**（名字改了两条，见测试文件）。
- 新库 `init_db()` 一次到 v14；旧库（任意 v≤11）自动补齐 v12~v14。
- `snap7` 未安装时**只有 S7 功能不可用**，其余一切正常（`S7Error` 带 pip 命令提示）。

### CI 验证记录

| 项 | 结果 |
|---|---|
| 测试（macOS / Ubuntu / Windows × py3.11/3.12/3.13） | **全绿 744 passed, 5 skipped**（rc3 是 630） |
| 覆盖率 | **89%**，门禁 `fail_under = 85`；`rc4` 起 `scripts/*` 也纳入统计 |
| ruff 静态检查 | All checks passed |
| Windows 打包（PyInstaller onedir） | **成功**，产物 `qecs-v2.0.0-rc4-win11-x64.zip` |
| 打包后 Smoke test（真启 exe + 打 `/healthz`） | **通过** |
| CodeQL | 私有仓库需 GHAS，公开后自动启用 |

首轮 CI 暴露了两个**本机 macOS 永远测不出来**的问题，都已修（详见 commit `5ae943d`）：
ruff F401；以及桩子探针的正则写死 `\n`，在 Windows 的 CRLF 检出下匹配失败。
后者连带新增 `.gitattributes`（`* text=auto eol=lf`，`.bat` 单独 `eol=crlf`）。

### 已知限制

- **S7 只验证到「仿真 PLC」**：真实 PLC（机架槽位、TIA PUT/GET 权限）无硬件可测。
  通信库本身是 Windows 真 dll 跑的，但 PLC 端是仿真器。
- **Windows 服务化脚本：rc3 修了，至今仍未在真机复验**——这是本版最大的未决项。
  `upgrade-service.bat` 的 `shift` 毁 `%~dp0`（→ 升级 100% 不可用）与计划任务失败
  在两个 P0 都在 rc3 改过，但**只有静态断言守着**（纯 ASCII、步骤顺序、错误码唯一、
  提权透传退出码），**没有一次真实执行**。`rc4` 这 18 个提交没碰过任何 `.bat`。
  正式版 `v2.0.0` 的前置条件仍是：真机走一遍
  安装 → **升级** → 卸载，外加计划任务注册与「装到 `C:\Program Files\` 后设 `EMS_DATA_DIR`」。
- **删除前的 CSV 归档会写盘**：`rc4` 起删除控制日志 / 生产批次前，会先在
  `<LOG_DIR>/archive/` 落一份 CSV。数据量大时该目录需要纳入备份与清理策略。

---

## [0.2.0] - energy-ems 基线（批次 1~5 已完成）

**主题：从「能看」到「能托管」。批次 1 打地基——日志落盘、schema v11、只读 API Token、
保留策略可配；批次 2 接上告警引擎与告警配置 API；批次 3 修掉跨单位求和的假总数；
批次 4 做看板自动刷新、手机适配与告警配置区；批次 5 收口 Windows 服务化。**

这一批全部是「出事时能不能查、能不能接、能不能调」的问题，不涉及任何业务口径变化：
升级后日报、看板、报表的数字与 v0.1.10 逐位一致（保留策略表为空时回落原常量）。

**唯一的例外，而且是故意的**：配了多种计量单位（如电 + 水）的现场，以前「电量合计」
会把 kWh 与 m³ 加成一个假总数，现在显示 `"—"` 并说明不可累加。只用电的现场数字一个
都不变——那是绝大多数现场，也是「逐位一致」这句话的适用范围。

### 新增

- **Windows 服务化收口**（批次 5）：断网可用、一键静默安装、可升级。
  - **`WinSW.exe` 打进发布包**（v2.12.0 / MIT）。以前必须现场联网下载，断网就只能降级到
    计划任务——那只有自启、**没有崩溃拉起**。二进制不入仓库，由 `scripts/fetch_winsw.py`
    下载并校验固定 SHA-256；已存在且哈希匹配则跳过，断网可手工放入（**校验不跳过**）。
  - **`install-service.bat` 自带 UAC 提权**（不必再右键），并支持 `/quiet` 无交互 + 退出码。
    静默模式的提权重入用 `-PassThru` 透传子进程退出码——只用 `Start-Process -Wait`
    拿到的是 PowerShell 自己的退出码，会把「装成功」报成失败。
  - **新增 `upgrade-service.bat`**：停服务 → 备份数据库 → 替换 exe 与 `_internal` →
    启动 → `/healthz` 探活。备份落在 `backup\upgrade-<时间戳>\`，不会被下一次覆盖。
    顺序不可调：先替换再停服务会留下「服务活着但文件半新」，备份排在替换之后就等于
    **跳过备份的那一次恰好是出问题的那一次**。
  - **`EMS_DATA_DIR`**：装到 `C:\Program Files\` 时程序目录不可写，库建不出来，而现场
    只看到 `unable to open database file`。启动自检现在会在日志里给出明确提示（含变量名）。
    变量默认**不启用**（启用会让老现场「升级后库空了」），XML 里以注释形式留用法。
    ⚠️ 不可指向网络共享/映射盘：服务账号是 LocalSystem，看不到映射盘，表现为
    「手工双击能跑、装成服务就找不到库」。
  - **错误码分段**：升级用 `E31–E35`，不复用 `uninstall-service.bat` 的 `E11/E12`——
    一个码只能指一件事，否则现场拿到码也无法判断该做什么。

- **只读 API Token**（`api_token` 表 + `POST/GET/DELETE /api/token`）：给组态、大屏、
  客户自有平台一个只读入口，不必再爬页面。
  - 明文是 `ems_` + 32 字节随机串（47 字符），**只在创建响应里出现一次**；库里只存
    SHA-256 与 `prefix`（前 8 位，仅供列表识别）。`energy.db` 会进备份、也会被现场整个
    拷走，存明文等于「备份即泄漏」。
  - **服务端硬限制 GET**：带 `Bearer` 的非 GET（含 PUT/DELETE/OPTIONS）一律 405，
    由中间件在路由匹配前拦截——放依赖层会漏掉 `/healthz`、`/docs`、静态资源和未来忘了
    挂依赖的新路由。
  - **默认密码状态下 Token 一律 403**：否则「默认密码 → 签发永久只读凭据」就绕开了强制
    改密（而改密不吊销 Token 是刻意设计：设备侧凭据不该因管理员改密而集体掉线，泄露靠
    显式吊销处理）。
  - **Bearer 优先于 Cookie**：Cookie 已登录时用错 Token 必须明确 401，不能静默成功。
  - `last_used_at` 写库按 Token 60 秒节流，写失败只吞掉：大屏每秒轮询不该把 SQLite
    写锁打满、拖慢采集；「记录使用时间失败」也绝不能把鉴权搞挂。
  - 审计：`TOKEN_CREATED` / `TOKEN_REVOKED` / `TOKEN_FIRST_USE` / `TOKEN_AUTH_FAIL`
    （最后一条 60 秒折叠），**日志里绝不出现明文**。
- **数据保留策略可配**（`retention_policy` 单行表 + `GET/PUT /api/config/retention`）：
  原始读数默认 90 天（可改 7~3650 天），事件日志默认 2 万条（可改 1000~100 万）。
  为什么进库而不是进环境变量：WinSW 服务模式下改 ENV 要改 XML 再重启服务，现场改不了。
  为什么进库而不是进 `config.json`：那个文件解析失败是「失败关闭」（服务从此登不进去），
  把一个运维参数塞进去等于放大故障面。越界值一律夹到区间，写入与读取共用同一套 clamp——
  只在写入时校验挡不住「运维用 sqlite3 手改一个 0 上去、第二天把原始读数删空」。
- **日志落盘**（`logs/ems-YYYYMMDD.log`）：按天 + 单文件 10MB 上限 + 保留 14 份，同日
  超限转 `ems-YYYYMMDD.1.log`。`EMS_LOG_TO_FILE=1` 时**只挂文件 handler、不挂 stdout**
  （单一真源，避免与 WinSW 双写），默认 `0` 保留控制台输出。目录不可写回落 stdout 并记
  `LOG_FILE_FALLBACK` 事件——日志绝不能把服务搞挂。
  - 落盘模式下**一并接管 `uvicorn` / `uvicorn.error`**（共用同一个 handler）：否则
    `<log mode="none"/>` 之后「Application startup failed」的 traceback 没有任何人落盘，
    现场表现是「服务起不来、日志零线索」。三条 logger 都必须 `propagate=False`——
    `uvicorn.error` 的父 logger 就是 `uvicorn`，漏设就会同一 record 落盘两行。
  - **HTTP access log 默认不落盘**，需要时设 `EMS_LOG_ACCESS=1`：大屏/组态秒级轮询一天约
    8.6 万条 access 行，10MB × 14 份的轮转会在一天内被刷满，把真正的错误挤出去。
    关闭时同时置 `propagate=False`，否则 record 会经父 logger 绕进文件、开关形同虚设。
- **schema v11**：新增 `alert_rule` / `alert_state` / `api_token` / `retention_policy`
  四张表（告警两张的引擎见下）。一次进全，避免 0.2.0 之后再加表就是 v12、
  现场升级要连跳两版。
- **告警引擎**（`alert.py` + `/api/alert/*`）：四类规则——设备断线、功率异常
  （窗口内 `quality=2` 计数）、日结缺失（昨日缺行或未定稿）、采集连续失败。
  - **采集侧零接触通知**：`collector.py` 只维护一个「连续失败轮数」int，不 import alert、
    不碰 `asyncio.Queue`。队列非线程安全，从线程池入队会丢事件循环唤醒，表现是
    「告警有时延迟有时不延迟」——不可复现、日志里也看不出来。判定与入队全部在事件循环线程。
  - **有界队列 + 重试上限 + 熔断**：队列满丢最旧（折叠日志 60s 一条）；每条消息最多
    **尝试** 3 次（= 2 段退避 1s、2s，最坏共等 3 秒；`EMS_ALERT_RETRY_MAX` 是调用次数，
    不是「重试次数」）；连续 5 条失败静默 300s 且期间不排队不补发。三者合起来保证
    「一个断网的通道不会把队列堵死、把真实告警挤掉」。
  - **`alert_state.notify_fail_count` 真的会动**：发送最终失败 +1、发送成功归 0、
    熔断/未配通道期间的跳过不动（那是「通道现在不发」，不是「这条通知失败」）。
    看板据此显示「这条告警的通知失败过几次」。
  - **抑制窗口落库**（`alert_state.last_notified_at + suppress_sec`），重启后继续生效；
    窗口内重复触发只累加 `suppressed_count`，下次发送时正文写「此前 N 次已折叠」。
    `normal` 态**不写库**——200 条规则 × 每 30 秒一次 UPDATE = 每天 57.6 万次写。
  - **通道凭据不进库**：webhook 走 `EMS_ALERT_WEBHOOK` / `EMS_ALERT_CHANNEL`（wecom|dingtalk）/
    `EMS_ALERT_SECRET`。URL 带 `key=`，和 `energy.db` 一起进备份就会被拷走。
    没配 webhook 时引擎照常评估、照常写状态（看板要看得到），只是不推送、不重试、零网络请求。
  - 钉钉必须实现加签（`HMAC-SHA256(secret, f"{ts}\n{secret}")` 再 base64+urlencode），
    现场多数机器人开了加签，不做直接 400。
  - **不自动创建默认规则**：升级后不会突然开始报警。
- **告警配置 API**：`GET/POST /api/alert/rules`、`PUT/DELETE /api/alert/rules/{id}`、
  `POST /api/alert/rules/{id}/reset`、`GET /api/alert/state`、`POST /api/alert/test`。
  维度组合在保存时校验（`settle_missing` 不许带目标、`power_anomaly` 只认点位），
  否则会「建得进去、永远不命中」。禁用规则时把 `firing` 状态一次性置 `resolved` 且不发
  恢复通知（规则没了就不再谈恢复）。
  - **`power_anomaly` 建规则时提示「配了也不会命中」**：该规则只统计
    `meter_point.role='power'` 的点位，而现场常常一个都没标。此时保存成功但响应体里带
    `warning`（不阻断创建——点位完全可以在建规则之后再补）。这类「界面上一切正常、
    就是永远不报警」的故障最难查。

### 变更

- **跨单位求和不再给出假总数（单位解耦）**：`daily`/`hourly`/周月汇总的每一行现在带
  `unit`（来自 `energy_category`，**LEFT JOIN**——`INNER` 会让「分类被删或导入脏数据」
  的表从报表里整行消失，比单位标错难查十倍）。报表合计（`reports._totals()`）按单位分组：
  单单位给出与改造前**逐字节一致**的原值，多种单位给 `"—"` 并在脚注写明
  「合计行不可累加」——空单元格没人看得懂，等于把一个问题换成另一个问题。
  看板同理：KPI 主数字写 `"—"`、卡内按单位分别小计（形如「电 12.3 kWh · 水 4.5 m³」），
  趋势折线与用途柱状图只画 kWh 并在图上标注「仅 kWh」，一行 kWh 都没有就留空并给文字提示。
  **列名 `energy_wh`、常量 `MILLI_PER_KWH`、`reports.HEADERS` 一律未动**（178 处引用，
  改名风险远大于收益）。
- **删掉 `EMS_ALERT_ENABLED`**：这个常量定义了但全仓库没有一行代码读它，现场设
  `EMS_ALERT_ENABLED=0` 完全没用（告警照样评估、只是没配 webhook 所以不推送），
  是典型的静默 no-op 配置——关不掉、不报错、现场以为关了。**唯一开关就是
  `EMS_ALERT_WEBHOOK` 是否为空**。也刻意不把它接成「引擎不启动」：那会变成
  「规则建了却不评估、界面看起来正常」的新静默坑。
- **`GET /api/alert/state` 多带一个 `engine` 块**（`last_evaluated_at` / `queued` / `dropped`）：
  看板要能显示「告警引擎还活着吗」。字段名叫 `last_evaluated_at` 而不是原来的
  `evaluated`——它存的一直是**时间戳**，旧名字让人以为是次数。
- **删设备/表/点位时会报出具体规则名**：`alert_rule` 的外键会让 `DELETE /api/config/device/{id}`
  失败，`delete()` 现在先查一次并按规则名报 400。只回「请先解除关联」的话，现场会去
  `meter_point` 里翻，永远找不到那条告警规则。
- **保留策略追加清理 `alert_state`**：只清 30 天前已收尾的 `normal`/`resolved`，
  `firing` 绝不动（删了正在响的告警会让下一 tick 重新发一条通知，现场会以为在重复报）。
- **WinSW 配置改为 `<log mode="none"/>`** + `<env EMS_LOG_TO_FILE="1"/>`：应用自己落盘，
  WinSW 不再重定向 stdout。取舍明确——牺牲「WinSW 文件里的解释器级崩溃栈」，换来单一
  真源；解释器级崩溃改用 `Get-WinEvent -ProviderName energy-ems` 查 Windows 事件日志。
- `schema.sql` 与文档里的电量口径注释从「毫度」改为 **mWh**（1 单位 = 1e-6 kWh）。
  列名 `energy_wh` 与常量名 `MILLI_PER_KWH` 一律不动（178 处引用，改名风险远大于收益）。

### 修复（顺手堵掉的坑）

- **`threshold_sec` 不再把「没有链路概念」的设备报成断线**：`device_offline` 配了显式
  阈值时，原实现无条件用 `stale_sec` 重算命中，绕过了 `link.classify` 的
  `disabled`/`manual`/`demo`/`never` 判定。于是一台「在跑的设备因检修改成 `is_enabled=0`、
  `last_ok_at` 保留原值」的设备，从停用那一刻起**每 30 秒报一次断线**，直到有人去删规则；
  而「轮询 60s 但要求 10 分钟才报」恰恰是阈值的设计用法。现在阈值只覆盖「窗口多长」，
  不覆盖「这类设备有没有链路」。
- **迁移失败不再留半张表**：`sqlite3.executescript()` 执行前会隐式 COMMIT 掉
  `apply_migrations` 的 `BEGIN IMMEDIATE`，失败时 `rollback()` 抛
  `cannot rollback - no transaction is active`，已建的表留在库里。迁移 11 改为逐条
  `conn.execute`，DDL 是事务性的，中途失败才真的整体回滚、版本号不落库。
- `alert_rule` 的唯一性用**表达式唯一索引**而非 `UNIQUE` 约束：SQLite 视 NULL 互不相等，
  全局规则（三列全 NULL）会因此可以重复插入，现场就会出现两条一样的「日结缺失」规则
  各发一遍告警。

### 已知限制（本版明确接受，不是待修 bug）

- **表头「电量(kWh)」不随计量单位变化**：报表列名是模块级常量
  （`reports.HEADERS`，若干用例与导出格式依赖它），本批只做「不再跨单位求和」，
  不改表头。所以一块水表（`unit=m3`）的报表里，那列仍写着「电量(kWh)」而数值是 m³。
  单一单位时合计行照常给出数字，**看数字前请先确认该表的计量单位**。
  计划在 0.2.2（schema v12 多能源）一并把表头做成按单位动态渲染。
- **看板的单位标签同样是写死的**：KPI 卡脚注固定写 `ENERGY · kWh`、趋势图的 Y 轴
  标注固定写 `kWh`（`svgLine(..., "kWh")`），与上一条同根因——标签是静态字符串。
  多单位时图表只画 kWh 行并加「仅 kWh」标注，单单位的水表现场会出现「标签写 kWh、
  数值是 m³」。**0.2.0 的保证是「数值对、只有标签错」**：若发现单水表的数值被折算成
  kWh 口径（而不是仅标签写错），那不是已知限制，是缺陷，请按缺陷报。
  同样留到 0.2.2 随 schema v12 一起动态化。

### 验证进度

- **375×812 视口已验证**（`scripts/verify_layout_375.mjs`，Chrome headless 实测 12 项）：
  整页无横向滚动、`.cards` 单列、7 个触控目标 min-height（44/48px）、
  `.chartscroll` 可横向滚且能滚、svg `min-width` 锁 620。**这是浏览器算出来的值，
  不是从 CSS 文本推的。**
- **测试基线**：603 passed，0 failed，0 xfailed，0 skipped。

### 待办（后续版本）

- **真机验证 Windows 服务化**：批次 5 的脚本与文档已落，但 `install-service.bat` /
  `upgrade-service.bat` 的提权重入、`sc query` 状态判读、`robocopy` 替换、`/healthz`
  探活**只在代码层面校验过，没有在 Windows 上跑过**。发布前需在真机走一遍：
  全新安装 → 升级 → 卸载，外加「装到 `C:\Program Files\` 后设 `EMS_DATA_DIR`」一例。
- **WinSW 的 SHA-256 需维护者填写**：`scripts/fetch_winsw.py` 的 `WINSW_SHA256` 是空串，
  未填时脚本**拒绝执行**（不下载、不跳过校验）。首次打包前从官方 release 取得
  `WinSW-x64.exe`、核对来源、用 `--print-hash` 取值填入。
- 桌面 / NAS / 夸克三处分发渠道一次性铺开（等 0.2.0 打包完成后）。

## [0.1.10] - 2026-11-27

**四条现场口径落地：断电=断线、负功率=异常、日结查询合并、报表预览补覆盖/停机小时。**

前两条是「别拿坏数据当正常数据」：断电的设备原来在报表上和「停产」长得一模一样，
负功率原来会被平均进 `avg_power` 再拿去跟停机阈值比较。第三条只是性能，但 100 表×30 天
补算白跑约 6000 次查询。第四条补的是解释力：报表里只有「覆盖小时=3」而没有任何
「停机小时」，对账的人没法判断这天的数能不能用。

### 修复

- **断电不再被当成停机（会带着缺口定稿）**：日结里「夹在两段停机之间的短缺口」
  一直按停机推断，于是「上午待机 + 中午整段断电 3 小时 + 下午待机」会被算成
  全天停机、`shutdown_hours=21`、覆盖率 3/3 达标 → 定稿。可那 3 小时是设备断电，
  不是停产。现在结算会对缺口做一次「设备在这一小时里到底有没有任何读数」的核对
  （`Aggregator._device_silent_hours`），整台设备静默的小时不计入停机推断，
  该拖住定稿就拖住。**设备还活着、只是这台表没数据**的缺口仍按停机推断——
  这一条由 `test_device_alive_gap_still_settles` 反向钉住，避免矫枉过正。
- **负功率污染功率统计**：现场断路、CT 反接、寄存器错位都会给出负值。旧实现照常
  记 `quality=0`，该值会进 `hourly.avg_power/max_power`，再被日结拿去和停机阈值比，
  等于用坏数据判停机。现在功率点（`meter_point.role='power'`）的负值记
  `quality=2`（越界/异常）并留 `POWER_NEGATIVE` 事件，**原始值照常入库**
  （现场要看到 -12.5 才知道是反接），只是不进功率统计；看板质量列显示「异常」。
  累计电量点的回退不受影响：那是翻转/换表，另有 `METER_*` 处置。

### 性能

- **日结 `_warn_if_reprice` 的 N+1**：`previous` 参数用 `None` 同时表示「没预加载」
  和「预加载后确认这天没有日报」，导致每块还没有日报的表都补查一次库，
  100 表 × 30 天补算约 6000 次重复查询、结论还都是「不存在」。改用哨兵
  `_UNLOADED` 区分两者，补算降到每天 1 次。

### 新增

- **`GET /api/devices/link`**：逐设备链路状态。判定口径写在 `link.py`：
  停用 / 演示 / 人工录入 / 从未连通 / 断线 / 在线，`stale` 窗口取
  `poll_interval × 3` 并夹在 [120s, 3600s]。取的是 `device.last_ok_at` 与
  `reading_latest` 最新时间的**较晚者**——只认前者会让模拟实例整片显示
  「从未连通」，而模拟器根本不写 `last_ok_at`。
- **看板「设备链路」卡片**：断电的设备显示成红色「断线 · 137m」，并给出一句
  「断线按缺数据计，不算停机豁免」。旧版没有任何地方把这件事说出来：最新读数表
  停在几小时前，报表却照常显示「已结算」，只能靠盯时间戳发现。
- **看板报表预览补「覆盖小时 / 停机小时」两列**，并在表下给出两句口径说明。
  周/月汇总没有小时概念，显示 `—`（与 Excel 导出留空一致，避免看起来像 24 小时齐全）。
- **看板质量列改人话**：0/1/2/3 → 正常 / 超时 / 异常 / 人工，异常与超时带底色。
  原来是一列裸数字，现场不会把它和「这块表的数据能不能用」联系起来。

### v0.1.9 复审的 3 项残留（R-01/R-02/R-03）

- **R-01 串口「连接测试」绕过了端口锁**（真 bug，v0.1.9 新引入）：`read_registers`
  整段持锁，但新增的 `ModbusRTUSerialClient.connect()` 直接 `to_thread(_probe_open)`
  开端口，把锁绕开了。现场路径很具体——后台正在轮询 COM3，前端对同口另一台
  （尚未配点位）设备点「连接测试」，Windows 上 `CreateFile` 撞上已占用的句柄
  直接 `PermissionError (Access denied)`，整台设备被打成读取失败。实测并发发起
  1 次读 + 2 次探测，同一时刻打开 3 个句柄。现在探测与读取共用同一把端口锁；
  本类 `read_registers` 内部不调 `connect()`，不存在重入死锁。
- **R-02 零散登录失败记录永不回收**（内存慢漏）：`_prune_sessions` 原来只清
  「`until` 已过期 **且** `count<=0`」。扫描器或写错的脚本每个源 IP 只试 1~4 次，
  永远到不了 5 次锁定线，于是 `count>0`、`until==0`，一条都清不掉——扫一个 /24
  就是 256 条常驻，扫十遍两千多条，且没有任何日志提示。改成按「最近一次活动」
  回收：记录里加 `last_at`，仍在锁定期的一律留着，锁定已过期且距最近一次失败
  超过 `LOGIN_FAIL_IDLE_SEC`（600s）的不论 count 是否为 0 都丢弃。取
  `max(until, last_at)` 而不是只取 `last_at`——否则「锁一解封就被当成闲置回收」，
  等于把 60 秒锁定变成 60 秒一次的重置，阈值形同虚设。
- **R-03 文档漂移**：`SECURITY.md` 与 `README.md` 仍写着「Swagger 资源取自 CDN」，
  而 v0.1.9 已内置离线 Swagger UI 5.17.14。两处都改为「随包内置、运行时不请求
  外部域名」。（报告的 R-03 只点了 `SECURITY.md`，`README.md` 里同样的过期描述
  是核对时顺带发现的。）

### 测试

309 项（新增 `tests/test_v0110.py` 11 项：stale 窗口两端夹取、六种链路状态、
断电缺口不定稿 vs 设备在线缺口照样定稿、负功率记异常而累计电量回退不受影响、
reprice 不再补查、报表预览两列；复审 3 项各一组回归：探测与读取共用端口锁、
零散失败记录按空闲窗口回收、刚失败与仍在锁定的记录不被误回收）。

## [0.1.9] - 2026-11-27

**落地两份第三方审计的整改项。** 架构评审：串口总线互斥（真 bug）、Windows 服务化、
电表满量程翻转与换表补偿、离线 Swagger、仓库展示信息；代码级审计（v0.1.8 基线，19 项）：
首次登录被 403 卡死（阻断）、串口连接测试假成功、配置「重置」后静默覆盖旧记录、
热重载跨线程置事件、删除审计丢字段、日结 N+1、`--dry-run` 改库结构等。
测试 241 → 295 项，覆盖率 88.32% → 88.76%。

### 修复

- **同一 COM 口没有互斥（现场静默错数据）**：`ModbusRTUSerialClient` 每帧
  `with serial.Serial(...)` 开-写-读-关，但同一根 RS485 线上通常挂多台从站，
  各点位在 collector 里是**独立任务**，两个 `read_registers` 会同时打开同一个口、
  两帧交错写下去。更麻烦的是它不报错：错帧里恰好有该站的 CRC 与站号都可能通过
  （同一总线上确实存在这个站），最终表现是「某台表读数偶尔乱跳」。
  现在按端口做进程内互斥（`_serial_port_locks`，键做 `normcase` 归一，同端口
  跨客户端实例共享一把锁），整段重试都在锁内，并在发帧前补足 RTU 规范要求的
  **3.5 字符帧间静默**（`serial_frame_gap_sec`，9600-8N1 约 3.6ms）。
  计时用 `time.perf_counter()` 而非 `time.monotonic()`：Windows 上 Python 3.11/3.12
  的 monotonic 走 `GetTickCount64`，分辨率 15.6ms，毫秒级帧间隔会被整体量化成 0，
  等于白做。

### 新增

- **电表满量程翻转修正**：`meter.max_reading_kwh`（可选，kWh）。机械表走到
  99999.9 归零是硬件行为，旧实现只能判成「累计值回退」按 0 计——那一小时的电量
  直接丢掉，而日报照常定稿（偏小无声）。填了量程后按 `(量程 − 旧值) + 新值` 补回，
  记 `METER_ROLLOVER` 事件；留空则维持保守路径，`METER_RESET` 事件里带上旧/新读数
  并提示该填哪个字段。
- **换表不再整小时记 0**：旧表被拆、新表底数更小，旧实现一律按 0 计。现在用
  「本小时窗口内新表首条读数 → 收口读数」当基准，把可测的那一段记上，记
  `METER_SWAP` 事件。旧表末段用量不可知，明确不计入并在事件里说明。
- **Windows 服务化脚本**（`scripts/windows/`，随包分发）：WinSW 配置模板 +
  一键安装/卸载批处理，开机延迟自启、崩溃 15s→30s→60s 三级重启、stdout 日志按天
  轮转保留 14 天；另附零依赖的 `schtasks` 开机自启方案（现场断网带不进 WinSW 时用）。
  部署文档新增第 9 节，双击 exe 明确降级为「试用方式」。
- **离线 Swagger**：`/docs` 的 js/css 改为随包内置的
  `dashboard/vendor/swagger-ui/`（Swagger UI 5.17.14，Apache-2.0，已补进
  `THIRD_PARTY_NOTICES.md`），favicon 用 `data:,` 占位。纯内网工控机不再看到空白页。

### 变更

- 事件码分工：`METER_ROLLOVER`（已按量程修正）/ `METER_SWAP`（按新表基准重算）/
  `METER_RESET`（无法判定，按 0 计）。三个码都可按 `ref_id` 定位到表。
- `max_reading_kwh` 纳入配置审计重点字段（改错会让某小时电量翻倍或归零），
  并在看板表计表单中提供输入框。
- `schema_version` → 9；`meter` 重建白名单、`schema.sql` 与迁移三方同步，
  由 `test_schema_consistency.py` 继续钉住。

### 修复（代码级审计，2026-11-27）

按 `energy-ems-code-audit-report.pdf`（v0.1.8 基线，19 项）逐条核对后的整改。
报告里有 17 项与代码一致，2 项（`sample_cnt` 窗口、重算整段事务）给出了会导致新问题的
修法，按下述方式另行处理。

- **首次登录被 403 卡死（阻断，FE-01）**：`doLogin()` 先 `loadFilters()` 再 `loadSession()`。
  默认密码状态下后端对 `/api/config/*` 一律 403，于是 `loadFilters()` 抛错进 catch，
  `loadSession()` 永不执行，用户只看到「登录失败: 请先修改默认密码」，必须手动刷新
  才能看到改密卡片。改为先查会话，`mustChangePassword` 时不再拉业务数据。
- **「重置」后保存会静默覆盖旧记录（FE-02）**：点「编辑」记下 `state.editing[res]`，
  再点「重置」只清空了输入框、没清编辑态，随后「保存」发的是
  `PUT /api/config/{res}/{旧ID}`，把刚才那条记录整行覆盖。重置现在同时清编辑态。
- **串口连接测试假成功（BE-01）**：`ModbusRTUSerialClient.connect()` 是空实现
  （`return None`）。设备还没配点位时，连接测试直接回「串口已打开」并刷新
  `last_ok_at`——COM 口号写错、USB 转 485 没插、机器上没装 pyserial 全都报成功。
  现在 `connect()` 真实打开一次端口再关掉，失败带端口/波特率/校验位信息。
- **串口无应答被归类成读取失败（BE-05）**：`handle.read(3)` 超时返回 `b""`，
  旧实现抛 `ModbusError("串口响应头不完整")`，采集侧一律记 `READ_FAIL`。
  现在报 `ModbusTimeoutError` → `READ_TIMEOUT`；半帧响应也单独提示期望/实收字节数。
- **热重载跨线程置事件（BE-03）**：配置 CRUD 是同步路由（AnyIO 线程池），
  直接 `reload_event.set()` 不会唤醒事件循环，全靠 `start()` 里 1 秒轮询兜着，
  表现为「点了保存，配置过一会儿才生效」。`Collector.start()` 记下运行中的循环，
  `reload()` 跨线程时走 `call_soon_threadsafe`。
- **删除配置的审计内容恒为「（无字段变化）」（BE-04）**：`_diff_text` 只遍历 `after`，
  删除时传的是空字典，循环直接跳过。现在删除走 `_snapshot_text`，把被删记录的
  字段连值一起留痕（名称、地址、端口、量程…），并保留「清理了哪些历史表」的说明。
- **事务块内误用全局连接会自锁 5 秒（BE-02）**：`transaction()` 在独立连接上
  `BEGIN IMMEDIATE`，此时同线程再调 `db.execute` / `db.log_event` 会卡满
  `busy_timeout` 后报 `database is locked`，而旧注释写的是「可继续调用，不会自锁」。
  注释改正，并加线程内标记：这类误用立刻抛 `RuntimeError` 并指向 `log_event_on(conn, ...)`；
  嵌套 `transaction()` 同样直接报错。
- **采集在事件循环线程里做同步 DB 操作（BE-07）**：报表导出、日结补算持锁期间，
  `poll_device` 在事件循环线程等锁会把整个循环按住（`/healthz` 变慢、其它设备停摆）。
  采集路径的点位查询、保底补点、写库、状态更新全部改 `asyncio.to_thread`。
- **MBAP 长度未前置校验（BE-06）**：`length=0` 会走到 `readexactly(-1)` 抛
  `ValueError`（最终只剩一句「参数错误」），`65535` 则白等一个超时并预留 64KB。
  现在先校验 `3 ≤ length ≤ 253` 再读。
- **串口校验位不可配（BE-06 后半）**：新增 `device.parity`（N/E/O，默认 N，`schema_version` → 10）。
  现场不少电表出厂是 8E1，旧实现把校验位写死成 N，这类表一帧都收不到。
- **认证状态并发与反代误锁（BE-09）**：`_sessions` / `_fail_state` 加进程内锁；
  配置文件临时名改为 `mkstemp` 唯一名（固定 `config.json.tmp` 时并发写会互相踩，
  Windows 上还会 `FileNotFoundError`，落下半截 JSON 就等于全厂登不进去）；
  失败计数随会话清理一起过期回收；新增 `EMS_TRUST_PROXY_HEADERS`，开启后按
  `X-Forwarded-For` 首跳识别来源——挂在反代后面时不开启，任何人输错 5 次就锁全厂。
- **日结 N+1 与逐行提交（BE-08）**：电价表与当天已有日报改成各查一次，
  日报写入改 `executemany` 单事务（100 块表从 100 次提交变 1 次）。
- **持续离线日志文案（BE-10）**：第 2 轮起没有可保持的正常值，日志仍写
  「0 个点位保持上一值并标记超时」，现场会以为只处理了 0 个点位。改为
  「持续离线（本轮没有可保持的正常值）」。
- **折线图与报表日期时区（FE-03）**：趋势图标签用 `toISOString()`（UTC），
  UTC+8 现场整体早 8 小时；报表 `dayStart()` 写死 `T00:00:00Z`，改过
  `EMS_DAY_START_HOUR` 的现场会与后端日切点错位。`/api/mode` 增加
  `day_boundary_utc_hour`，前端按它对齐。
- **手工录入空值变 0（FE-04）**：`Number("") === 0`，数值留空会写入 0 并覆盖
  同时间点的真实读数。现在空值直接拦下。
- **登出后按钮残留（FE-05）**、**试读未选点位提示「请先登录」（FE-06）**：一并修正。
- **`--dry-run` 不老实（OPS-01）**：`recompute.py` / `clear_demo.py` 在判断 `--dry-run`
  之前就调 `db.init_db()`，等于「先看影响面」的动作本身把 schema.sql 与迁移跑了一遍。
  现在 dry-run 走 `db.use_readonly()`（`file:...?mode=ro`），由 SQLite 保证只读。
- **重算漏掉跨小时的整点区间（OPS-02）**：`_hours_to_rebuild()` 只按 `ts // 3600` 归档，
  「08:30 与 10:00 各一条读数」时 09:00 那个小时（真实有电量）不在重建名单里。
  改为按相邻读数区间扫过途经的整点。`--from/--to` 也改为「日 00:00 UTC + 日切点偏移」，
  与报表里的日期标签一致。
- **备份中断留下残file（OPS-03）**：直接写正式文件名，磁盘满或中途异常会留下
  0 字节/半截 `.db`，而 `prune()` 按 mtime 保留最新 N 份——正好把坏的当最新留下、
  删掉最老的好备份。改为先写 `*.db.tmp`、`quick_check` 通过后再 `os.replace`。

### 未采纳

- **目录分层重构（src/energy_ems/{api,core,drivers,storage}）**：评审建议在 v0.2 前完成。
  当前 20 个模块平铺确实偏挤，但分层边界要等服务化/多协议插件的真实形态定了才有依据；
  现在改等于用 261 项测试和 `energy-ems.spec` 的冻结路径去换一个纯美学收益。
  留到 v0.2 引入第二个协议驱动时再做，那时 `drivers/` 里放什么是一目了然的。
- **`sample_cnt` 改成与电量同窗（左开右闭）**：报告指出 `sample_cnt` 用
  `[hour_start, hour_end)`、电量用 `(hour_start, hour_end]`，只在整点采到数的小时
  会算出 `sample_cnt=0`。前半句属实，但 `sample_cnt` 的用途是给 `avg_power`
  当日加权当「时长代理」，而功率聚合本来就是左闭右开——把它改成右闭反而与功率
  的取样窗错开。改为在日结侧 `max(samples, 1)`：该小时有功率值就至少计一份权重，
  不会因为窗口边界被悄悄从当日平均功率里抹掉。
- **重算整段包成一个事务**：报告建议把 `DELETE FROM hourly` + 逐小时重建 + 日结
  包进单个事务，避免中断后留下半清空的汇总表。但整段包起来会让脚本长时间持有
  写锁，正在跑的服务端采集写 `reading` 会连吃 `busy_timeout`（5 秒）失败——
  用「采集停摆」换「可重跑了但没有数据损失的状态」不划算。改为捕 `KeyboardInterrupt`
  并明确提示：hourly 已部分重建、重跑本脚本即可补齐（按小时幂等）。

## [0.1.8] - 2026-11-26

**修复一个让 Windows 安装包彻底不可用的缺陷：exe 启动即退出（退出码 3），
日志只有一行 `ERROR: Error loading ASGI app. Could not import module "main".`**
v0.1.1 ~ v0.1.7 的包全部中招（源码运行正常，只有打包产物坏），
**已部署旧包的现场必须升级**。测试 238 → 241 项，覆盖率 88.36%。

### 修复

- **冻结后 uvicorn 找不到 main 模块（阻断）**：入口写的是
  `uvicorn.run("main:app", ...)`。PyInstaller 冻结后，入口脚本在 `sys.modules`
  里只注册为 `__main__`，并不存在名叫 `main` 的可导入模块，uvicorn 按名字
  `importlib.import_module("main")` 必然失败并退出码 3。改为直接传 `app` 对象
  （`workers=1` 时是 uvicorn 官方支持的用法）。已在本地用 PyInstaller 实打包验证：
  修复前 `退出码 3 / Could not import module "main"`，修复后服务正常起来、
  `/healthz` 返回 200、匿名 `/openapi.json` 仍被 401 拦下。
- **CI 增加 exe 实跑冒烟**：打包后真正启动 `energy_ems.exe`，30 秒内请求
  `/healthz` 必须返回 200，否则构建失败并打印 exe 的 stdout/stderr 与退出码。
  这之前的构建只做「压缩包里有 exe / 许可文本 / schema.sql」的静态核对，
  所以 v0.1.1 起七个版本「CI 全绿、双击闪退」一直没被拦下。
- **新增入口契约测试**（`tests/test_entrypoint.py`）：AST 解析 `main.py`，
  断言 `uvicorn.run` 首参是本模块的 `app` 对象而非字符串字面量，且 `workers` 不得 >1。
  另加静态测试要求工作流保留冒烟步骤（含 `/healthz`、`Start-Process`、退出码回传）。

### 为什么没有采用「在 exe 同目录放一个 main.py 存根」的绕法

那样能跑，但依赖「运行时 cwd 恰好在 `sys.path` 里」这一隐含前提，用户换个启动方式
（计划任务、服务、快捷方式的工作目录不同）就会再次失败，而且多一个必须随包维护的文件。
传 `app` 对象是从根上不依赖「按名字导入」，零额外文件、零启动参数变化。

## [0.1.7] - 2026-11-26

**只修发布资产的校验文件：`.sha256` 由 CRLF 改纯 LF。程序功能与 0.1.6 完全一致
（除版本号），已部署 0.1.6 的现场不必升级。** 测试 237 → 238 项，覆盖率 88.36%。

### 修复

- **`.sha256` 行尾为 CRLF，让校验命令误报包损坏**：构建用
  `"$hash  $zip" | Set-Content ...` 生成，Windows 上默认追加 CRLF。
  `sha256sum -c` / `shasum -c` 会把行尾的 `\r` 当成文件名的一部分，去找一个叫
  `energy-ems-v0.1.6-win11-x64.zip\r` 的文件，报 `FAILED open or read`。
  哈希值本身一直是对的，纯属误导用户以为下载损坏。改用
  `[IO.File]::WriteAllText` + `UTF8Encoding($false)`：不做行尾转换、不写 BOM。
- **构建内加字节自检**：写成 CRLF 时 `WriteAllText` 同样不会报错、步骤照样绿，
  所以紧接着 `ReadAllBytes` 回读，命中 CR(13) 就 `throw`。把「步骤没报错」
  升级成「字节确实干净」。
- **新增测试** `test_checksum_file_uses_lf_endings`：锁死四条契约（显式 `` `n ``、
  用 `WriteAllText`、不得用 `Set-Content "$zip.sha256"`、必须有 CR 自检）。

### 说明

Windows 用户按部署文档用 `certutil -hashfile` 校验，0.1.6 起就没受影响；
本版只是让 macOS / Linux 侧的 `sha256sum -c` 也能直接用。

## [0.1.6] - 2026-11-26

**修复 0.1.5 覆盖率门槛的分子分母不同源：停机小时只从分母剔除、却仍算作
「有生产数据的小时」，比值被凭空放大。** 测试 231 → 237 项，覆盖率 88.36%。
阈值仍默认关闭；但只要现场给了阈值，本版会改变一部分历史日的定稿结果，**建议重算**。

### 修复

- **覆盖率门槛失效（阻断）**：分母是 `24 − 停机小时`，分子却是「有数据的小时数」
  （含停机小时），两边不同源。停机占比过半的表上门槛完全失效，最坏情况是
  「12 小时待机有数 + 12 小时生产时段全缺」也能算出 `12/12 = 1.0` 并定稿，
  等于给一次采集中断发「已结算」证书。现在分子改为「有数据且非停机」的小时数，
  由 `tests/test_shutdown.py` 的三条新用例钉住（日界缺口、长缺口、缺口推断开关）。
- **新增缺口推断（有界）**：待机时段本来可能没有数据（设备随产线断电）。当一段缺口
  左右两侧最近的有数据小时都判定为停机、且连续长度不超过
  `EMS_SHUTDOWN_GAP_MAX_HOURS`（默认 3，填 0 关闭）时，才把缺口一并当停机；
  贴着日界的长缺口一律按生产小时算。这样「0 度停产日」在采数有零星缺口时仍能定稿，
  而「采集器挂了半天」的日子照旧不许定稿。
- **报表 xlsx 列宽少一个值**：10 列表头只给了 9 个宽度，「已结算」列退回默认宽度。
- **审计白名单漏 `shutdown_power_w`**：改阈值会改变哪天算已结算，此前只记录
  「字段变了」而不记录新旧值。
- **新增结构一致性测试**（`tests/test_schema_consistency.py`）：校验迁移的重建 DDL、
  列名白名单、`schema.sql` 三方列集合一致。0.1.5 加列时白名单差点漏 `shutdown_power_w`，
  漏了会在未来某次重建时静默丢列。

### 行为变化

- 已启用停机阈值的实例，重新结算后原本「已结算」的日子可能变回「未结算」——
  这些日子的缺口贴着生产时段或超过 3 小时，本来就该人工核查。
- 日报 `shutdown_hours` 现在包含推断出来的缺口小时，`SETTLE_SHUTDOWN` 事件消息里
  会写明「含缺口 N」。

## [0.1.5] - 2026-11-26

**新增停机判定：功率低于阈值的小时不计入日结算覆盖率分母。**
测试 221 → 231 项，覆盖率 88.27%。**默认关闭**（阈值 0），升级后结算行为与 0.1.4 完全一致，
需要现场显式给阈值才生效；不改电量与电费口径，**无需重算历史**。

### 新增

- **停机小时判定（`meter.shutdown_power_w` / `EMS_SHUTDOWN_POWER_W`）**：某个小时的平均功率
  低于阈值即判为停机，日结算的覆盖率分母改为 `24 − 停机小时`；整日停机时分母按 1 兜底，
  于是「夜间停产、当天 0 度」的日子也能正常定稿，不再永远停在「未结算」。
  阈值支持表级覆盖（`shutdown_power_w`），`NULL` 回退全局，`0` 表示关闭。
- **日报新增「停机小时」列**（`daily.shutdown_hours`，迁移 v8）：报表与接口都能看到
  「这天剔除了几个小时」，配 `SETTLE_SHUTDOWN` 事件可解释「为什么只有 3 小时数据也算已结算」。

### 约定（避免把新规则用成漏洞）

- 只认**有功率读数**的小时：表没配功率点、或该小时没采到功率，一律不当停机——
  否则「采集断了」会被伪装成「停机」，真正缺数据的日子反而被放过；
- 停机只改覆盖率口径，**不改电量与电费**，待机那点电照样计费；
- **无数据的小时无从判定**，仍计入分母。设备彻底断电时既无电量也无功率，属于这种情况。

## [0.1.4] - 2026-11-26

**复审加固：一个阻断级 + 六个高优先级 + 六个中优先级问题全修。**
测试 188 → 221 项，覆盖率 88.30%。本版不改计量口径，**无需重算历史**，但升级前请备份数据库
（含一次实体表重建迁移）。

> ⚠️ **升级必读（两处行为变化）**
> 1. **默认只监听 127.0.0.1**：此前默认绑 `0.0.0.0`，配合公开的默认口令存在「同网段抢先改密
>    把管理员锁在门外」的风险。需要用手机/其他电脑访问时，先改掉默认密码，再设
>    `EMS_ALLOW_LAN=1`（或 `EMS_HOST=0.0.0.0`）启动。
> 2. **切 live 会自动停用演示数据**：simulate 预置的 100 块「模拟-*」表会被置为停用，
>    日结算覆盖率只按真实表计算。确认不再需要演示后，用
>    `python scripts/clear_demo.py --db energy.db` 彻底清理历史读数与旧日报。

### 修复（阻断级）

- **演示表不再拖死 live 日结**：`node/device/point/meter` 新增 `is_demo` 列（迁移 v5 按历史
  命名回填），切换 live 时自动停用演示数据；`settle_day` 与报表/接口查询在有真表时排除
  演示表。此前 1 块真表 + 100 块演示表时覆盖率为 1/101，日报永远「未结算」——而这正是
  文档推荐的「先演示、再接真表」路径。

### 修复（高优先级）

- **整点补录不再漏算上一小时/上一日**：`manual.recompute` 改按「受影响小时集合」重算——
  ts 落在整点时连上一小时一起算（左开右闭窗口下它属于上一小时收口），并连带重算下一小时
  （它的基准可能变成这条值），再分别结算所属日。此前用 00:00/08:00 补录会静默错账
  （实测应 10 kWh 仍显示 2 kWh）。
- **实体 ID 不再复用**：实体主键改 `AUTOINCREMENT`（迁移 v7 重建表），删点位/表时同事务
  清理 `reading`/`reading_latest`/`manual_reading`/`hourly`/`daily`。此前删除后重建会继承
  旧表底码与旧日报，看板「有数」但对不上账。仍被关联时会返回 409「请先解除关联」，
  不会静默删掉别人的数据源。
- **人工录入量程校验**：请求模型与服务层都校验有限性、`|value| ≤ 1e9` 以及点位
  `min_val/max_val`；小时汇总结算改为逐表异常隔离（`METER_ROLLUP_FAIL`），单表脏数据
  不再中断整轮，避免「每 5 分钟重复失败一次」。
- **发布包合规**：zip 内新增 `licenses/LICENSE` 与 `licenses/THIRD_PARTY_NOTICES.md`
  （补全 Python/OpenSSL/SQLite 等运行时声明），并随包附带 `scripts/` 运维脚本；
  CI 解压清单校验缺文件即失败。
- **Release 正文按 tag 生成**：从 CHANGELOG 抽取本版段落，含重算要求与安装/校验说明，
  不再四个版本共用一段通用文案。
- **默认安全**：默认绑定 127.0.0.1；`EMS_ALLOW_LAN`/`EMS_HOST`/`EMS_PORT` 可覆盖；
  SECURITY 明确写出「默认口令 + 监听局域网 = 可被抢先接管」。

### 修复（中优先级）

- **设备配置热生效**：按 `protocol/host/port/timeout_ms/retry/poll_interval` 计算设备签名，
  变化即取消并重建采集任务（`COLLECTOR_HOT_RELOAD`）。此前改 IP/端口后接口返回成功，
  采集仍连旧地址直到重启。
- **配置变更审计**：CRUD 成功路径统一写 `CONFIG_CHANGE`，敏感字段记录「旧值→新值」，
  删表/删点还会附上清理行数。此前改 scale、改表计用途无痕可查。
- **死字段收口**：`meter.daily_8am`（日切点由 `EMS_DAY_START_HOUR` 全局配置）与
  `point.point_role`（实际以 `meter_point.role` 为准）不再出现在接口与表单；
  能源分类只接受 `kWh`，水/气表挂进来会被拒绝，而不是被当成电计费。
- **缺失表落零行**：正式结算时为「应结算但整日无数据」的表写零值行并标 `is_final=0`，
  `daily` 新增 `covered_hours`，报表增加「覆盖小时」列——不再出现「已结算但总量静默少计」。
- **发布资产命名与校验**：资产名含 tag（`energy-ems-v0.1.4-win11-x64.zip`），生成
  `.sha256`，exe 通过 `scripts/make_version_info.py` 写入版本资源（文件属性可见版本号）。

### 工程与治理

- CI 矩阵扩到 Ubuntu/Windows/macOS × Python 3.11/3.12/3.13；新增 CodeQL 与 Dependabot；
- **Actions 全部按 commit SHA 固定**（`@<40位sha>  # vX`）：发布 job 持有 `contents: write`，
  上游 tag 一旦被移动或重打，未经审阅的代码就能拿到本仓库写权限。固定 SHA 不影响
  Dependabot 自动提升级 PR，并加了一条静态测试防止被改回 tag；
- 新增 issue 模板（Bug/Feature）、PR 模板、CODEOWNERS；
- 修正 CONTRIBUTING（迁移机制、日切点口径）、OPEN_SOURCE_ASSESSMENT（按 v0.1.4 复核数字）、
  README_DEPLOY（许可目录、默认监听、clear_demo 流程）；
- 公开文档与测试中的个人称谓统一改为「现场运维 / operator-1」；
- 看板侧栏版本号改为读取 `/healthz`，不再手写静态版本；
- **构建脚本适配 Windows 控制台**：`scripts/*.py` 统一把 stdout/stderr 定为 UTF-8，
  构建 job 加 `PYTHONUTF8=1`。v0.1.4 首次构建就挂在「生成 exe 版本资源」——控制台
  是 cp1252，`print` 一句中文直接 `UnicodeEncodeError`，而本地 UTF-8 环境复现不出来；
  已补 `tests/test_release_scripts.py` 用 `PYTHONIOENCODING=cp1252` 显式回放这一环境；
- **发布包校验适配 PyInstaller 6 的 onedir 布局**：资源在 `_internal/` 下（实测 v0.1.3
  的 zip：`energy_ems.exe` 在根、`schema.sql` 与 `dashboard/index.html` 在 `_internal/`），
  校验改为按路径结尾匹配；顺带发现旧包里**没有任何顶层许可文本**，只有依赖自带的
  `*.dist-info/licenses/LICENSE`，因此 `licenses/LICENSE` 这条只认我们自己的顶层目录；
- **主干构建的 `dev-<sha>` 不再被当成版本号**：旧解析抓所有数字，`dev-2120610` 变成
  `filevers=(2120610,0,0,0)`，超过 Windows 版本资源的 WORD 上限——于是出现「推 tag 的
  构建成功、推主干的构建失败」这种最误导的组合。现只认 `x.y.z`，其余退回 0.0.0.0。

## [0.1.3] - 2026-11-26

**计量口径修复：三处会让电量悄悄偏少、而系统照旧标记「已结算」的缺陷。**
自带重算脚本，升级后必须重跑历史；测试 175 → 188 项。

> ⚠️ **升级必读**：本版修正了小时电量的取窗方式，历史 `hourly` / `daily` 的数字是在旧口径下
> 生成的。请先备份数据库，再执行
> `python scripts/recompute.py --db energy.db --dry-run` 看影响面，
> 去掉 `--dry-run` 正式重算。实测 300s 轮询的数据电量会上浮约 8.8%。

### 修复（计量正确性）

- **整点读数不再丢失**：小时电量窗口由 `[hour_start, hour_end)` 改为左开右闭
  `(hour_start, hour_end]`。旧口径下正好落在整点的读数只被下一小时当作基准，本小时收口
  看不到它，跨整点的一个采样间隔两边都不算——300s 轮询实测每小时少计 8.3%，且日/月/年
  汇总层层放大。现在相邻小时首尾相接，24 小时合计严格等于首末读数差。
- **日结算定稿门槛改为按表判定**：原先用「所有表的小时并集」判断覆盖率，拦不住
  「99 块表满 24 小时、1 块只有 1 小时」也被整体定稿。现在逐表判断，覆盖不足的表单独
  保留 `is_final=0` 并记 `SETTLE_METER_INCOMPLETE`；表数覆盖仍作为整日门槛。
- **掉线不再被记成「用电 0」**：本小时窗口内没有任何有效读数时不再产出 `hourly` 行。
  旧实现退化成「取几小时前的旧值相减 = 0」，日结算再把这个 0 定稿为最终值。
- **批量写读数失败整批回滚**：`reading` 与 `reading_latest` 改在同一事务内写入。
  旧实现第二条语句失败时不回滚，随后任意线程的提交都会把「原始读数写进去了、
  最新值没写」的半截状态提交，导致看板最新值与历史读数长期不一致。

### 修复（高优先级）

- **查询默认时间窗**：`/api/hourly`、`/api/daily` 不传 `from/to` 时分别收敛到最近 3 天 /
  366 天，并统一按 `QUERY_MAX_ROWS`（5 万行）截断。此前无参查询会把整表读进内存
  （100 块表一年约 87 万行、单次响应 180 MB）。
- **看板 KPI 口径明确为「今日」**：按后端返回的日切点取当天数据，趋势图看最近 48 小时，
  不再把全部历史求和当作「区间」。前端显式传时间窗，避免与接口默认窗各自为政。
- **设备连接测试按协议分派**：串口设备（`host=COM3`、`port=4800` 波特率）不再被当成
  TCP 去连 `COM3:4800`。此前会报 `nodename nor servname provided`，现场只会以为串口线坏了。
- **周/月起点跟随可配置日切点**：`week_start()` / `month_start()` 先换算本地日历再取周一/月初，
  改 `EMS_DAY_START_HOUR` 后周报不再比日报少一天、月报不会错位到上月末。

### 修复（中低优先级）

- 采集任务复活加指数退避（1s→60s）：配置本身有错时任务秒崩，旧实现每秒重建一次并写一条日志。
- 事件日志按 `(code, ref_id)` 在 60 秒窗口内折叠重复项，并注明折叠条数；采集失败、
  读取超时这类事件在故障态下是每秒一条的量级，几小时就能把 2 万条审计上限冲干净。
- 人工录入覆盖**现场采集值**时单独记 `MANUAL_OVERWRITE_RAW`（含原值与操作员），
  此前只在覆盖人工记录时留痕，真实计量数据可被无痕改写。
- 导出上限 `EXPORT_MAX_ROWS` 20000 → 200000：366 天跨度 × 100 块表的年报此前必然 400。
- `reading(ts)` 增加索引（迁移 v4）：90 天清理与按时段扫描此前只能扫全表。
- 重复关联 `meter_point` 返回「该关联已存在」，不再一律回吐「仍被其它数据引用」。
- 报表页脚的日切点说明改为按 `EMS_DAY_START_HOUR` 动态生成，不再写死 08:00。
- `pyinstaller` 从运行时依赖移到 `requirements-build.txt`，部署环境不再拉构建工具链。

### 新增

- `scripts/recompute.py`：按当前口径从 `reading` 重建 `hourly`、重结算 `daily`，
  支持 `--dry-run` / `--from` / `--to` / `--strict-coverage`，输出重算前后电量对比。

### 测试

- 新增 `tests/test_measurement_integrity.py`（13 项）：整点闭合、按表覆盖率、掉线不产出行、
  批量写回滚、默认时间窗、连接测试分派、周月起点的日切点对齐、人工覆盖审计、
  日志节流、索引存在性、约束文案、重算脚本。
- 三条阻断缺陷均通过**突变检验**验证：把取窗改回旧口径、去掉按表门槛、把事务换回全局连接，
  对应用例立即翻红。

## [0.1.2] - 2026-11-26

审计报告「中低优先级与一致性」12 项全部处理，看板单位统一为 kWh / 元，测试 153 → 175 项。

### 新增

- **分时电价（峰平谷）**：`tariff.start_hour/end_hour` 真正参与日结算，按当天各小时电量
  逐段计价；未覆盖时段回退 `is_default` 单一电价，两者都没有则电费记 0 并标记 `none`。
- **电价快照**：`daily` 新增 `price_cent`（当日加权单价）与 `tariff_snapshot`（时段明细 JSON）；
  已定稿日按新电价重算会记 `TARIFF_REPRICE` 事件，历史电费变动可追溯。
- **数据库版本化迁移**：`schema_version` 表 + `migrations.py` 顺序迁移，旧库启动自动补列补索引，
  重复启动不重复执行，失败即中止。
- **健康检查**：`GET /healthz`（匿名、最小信息、数据库异常 503）与 `GET /api/health`
  （模式、采集任务数、迁移版本、配置错误）。
- **结构化日志**：应用日志改为单行 JSON（`logging_config.py`），便于现场收集与检索。
- **在线备份**：`scripts/backup.py` 用 SQLite backup API 复制数据库并按份数清理旧备份。
- **CI 门槛**：`ruff check` 静态检查 + `pytest-cov` 覆盖率门槛（`.coveragerc`），依赖全部锁定版本。

### 修复

- 看板 KPI 与报表预览统一显示 kWh 与 元（此前 KPI 仍显示毫度整数、分）。
- 串口波特率原样使用配置值，4800/2400 等低速率不再被静默改写为 9600；非法值配置接口返回 400。
- Modbus 响应校验 MBAP 事务号与单元号（RTU 校验站号），防串包；设备异常码不再重试。
- 采集任务异常退出后每秒巡检自动复活，并记 `COLLECTOR_REVIVE`（此前只在配置变更时重建）。
- `config.json` 解析失败改为**拒绝登录**（503）并停用后台任务，不再回退公开默认密码。
- 日切点可配置：`EMS_DAY_START_HOUR` / `EMS_TZ_OFFSET_HOURS`，默认 08:00 / UTC+8 与旧行为一致；
  报表与分时电价均按配置时区换算本地小时。
- 会话过期时看板统一处理 401 并跳回登录页（此前只弹提示，页面仍停在业务页）。

### 文档

- README 增补分时电价、环境变量、运维（探活/日志/备份/升级/恢复）与安全项；
- CHANGELOG、版本号与 FastAPI 元信息统一由 `settings.APP_VERSION` 提供。

## [0.1.1] - 2026-11-26

针对第三方审计报告（真实投运可用性、计量口径与安全）的修复版本。
审计的 5 项阻断级与 8 项高优先级问题全部处理，测试从 137 项增至 153 项。

### 修复（阻断级）

- **live 模式补小时汇总任务**：此前真实采集模式下 `hourly` 无写入者，日/周/月与报表全空。
  新增 `Aggregator.run_hourly_loop()`，`main.lifespan` 在 live 分支注册 `ems-hourly-rollup`。
- **服务端强制改密**：`require_auth` 增加 403 拦截，默认密码状态下仅放行
  `/api/password`、`/api/logout`、`/api/session`，杜绝脚本绕过前端引导。
- **数据库并发安全**：`db` 增加进程内可重入锁，所有读写成套持锁；
  多语句事务改用 `db.transaction()` 在独立连接上 `BEGIN IMMEDIATE`，
  修复「其他线程提交时把本线程未提交写入一并提交、回滚失效」的静默数据损坏。
- **小时电量改间隔法**：以整点前最后一条读数为基准、小时结束前最后一条为收口，
  不再每小时丢弃一个采样间隔（60s 轮询约少计 1.7%，300s 约 8.3%）；
  基准缺失时回退窗口首条并记 `ROLLUP_NO_BASE`。
- **接口文档需鉴权**：关闭 FastAPI 默认 `docs_url`/`redoc_url`/`openapi_url`，
  `/docs` 与 `/openapi.json` 改为带 `require_auth` 的入口。

### 修复（高优先级）

- 读超时/读失败按「保持上一值 + 质量码 1」落库，`quality=1` 不再是死代码；
  分组级失败隔离，一个分组掉线不再导致整轮无读数。
- 日结算按覆盖率定稿：小时覆盖与表覆盖均需 ≥90%，否则保留 `is_final=0` 并记 `SETTLE_INCOMPLETE`。
- 配置/数据接口内部异常不再回显 SQLite 原文；删除被引用记录返回 409，创建时外键不存在返回 400。
- 原始读数按 90 天滚动清理（分批 5000 行），事件日志裁剪至 2 万条。
- 认证加固：PBKDF2-SHA256 加盐哈希（旧明文自动升级）、登录失败 5 次锁定 60 秒、
  配置原子写入 + 0600、会话定期清理、`EMS_COOKIE_SECURE` 控制 Cookie Secure 标志。
- 手动录入时间戳限制在最近 90 天至当前 5 分钟，禁止结算未来日期。
- 报表导出默认最近 31 天，区间上限 366 天、行数上限 2 万；电量改 kWh、电费改 元（两位小数），
  并在表尾固定输出口径说明。
- 聚合并发：日结算、模拟汇总、小时汇总均放入线程执行，避免阻塞事件循环。

### 新增测试

- live 链路端到端（读数 → 小时 → 日 → 报表）与 lifespan 任务注册
- 默认密码业务接口 403、`/docs` 与 `/openapi.json` 匿名 401
- 双线程事务隔离（一方回滚不留痕）、超时落库质量码
- 间隔法与基准缺失回退、覆盖率定稿、90 天清理
- 登录失败锁定、口令哈希存储、手动录入时间边界、报表默认区间与跨度上限

### 文档

- README / SECURITY 同步为修复后的真实行为，删除已不成立的描述

## [0.1.0] - 2026-11-26

首个公开版本。

### 新增

- Modbus TCP / RTU-over-TCP / RTU 串口三协议采集（自研，无 `pymodbus`）
- 100 电表 + 5 组冷却塔电极 + 5 个机械排水手动点的预置模型
- 小时 / 日 / 周 / 月汇总，日结算按本地 08:00（UTC 00:00）口径
- 报表导出：Excel（openpyxl）、PDF（ReportLab，内置中文字体）
- 单文件看板：KPI、趋势、分项、最新读数、配置、报表、手动录入、事件日志
- 模拟器：`simulate` 模式无硬件演示
- Windows onedir 免安装包（PyInstaller + GitHub Actions）
- 暗色模式与移动端响应式
- 首次登录强制修改默认密码
- `EMS_PASSWORD` 环境变量指定初始密码

### 安全

- 会话 cookie 使用 `httponly` + `SameSite=Lax`
- 改密后清空全部会话
- 新增 [SECURITY.md](SECURITY.md)

### 文档

- 中英双语安装配置说明
- PRD、系统设计、开源可行性评估
- MIT 许可证与第三方依赖声明

[0.1.3]: https://github.com/wanlong0117/energy-ems/releases/tag/v0.1.3
[0.1.2]: https://github.com/wanlong0117/energy-ems/releases/tag/v0.1.2
[0.1.1]: https://github.com/wanlong0117/energy-ems/releases/tag/v0.1.1
[0.1.0]: https://github.com/wanlong0117/energy-ems/releases/tag/v0.1.0
