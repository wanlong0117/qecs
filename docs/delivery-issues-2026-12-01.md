# QECS 交付物问题清单（2026-12-01）

> 范围：v2.2.0-rc2 构建/发布修复、v2.3.0 上游补丁审查
> 结论先行：两份交付物都**表面能过、实际有洞**。rc2 的 workflow 在网页端被截断；v2.3.0 补丁 `git apply` 成功、自带测试 4 项全绿，但真实调用会 500，且有一处**静默算错电费**的时区 bug。

## 状态总览

| 编号 | 问题 | 严重度 | 状态 |
|---|---|---|---|
| A-1 | `Copy-Item` 丢失 `-Destination`，rc2 构建必挂 | P0 | ✅ 已修 |
| A-2 | PowerShell 数组漏逗号（语法错误暗雷） | P1 | ✅ 已修 |
| A-3 | 注释仍称 MIT，实际 Apache-2.0 | P3 | ✅ 已修 |
| A-4 | tag `v2.2.0-rc2` 指向坏提交，Release 从未产出 | P1 | ✅ 已重打 |
| B-1 | Modbus 断连测试在 Windows 上必红 | P1 | ✅ 已修 |
| B-2 | CHANGELOG 合规章节位置错乱 + 验收清单退化 | P2 | ✅ 已修 |
| C-1 | 补丁调用 `db.query_all()` / `db.tx()`——函数不存在 | P0 | ✅ 已修 |
| C-2 | 补丁查询不存在的列 `bucket_ts` / `consumption_wh` | P0 | ✅ 已修 |
| C-3 | 用 **UTC 小时**匹配分时电价，东八区电费差近 4 倍 | **P0 静默** | ✅ 已修 |
| C-4 | 表数断言漏改一处，v17 后必挂 | P2 | ✅ 已修 |
| D-1 | 自带测试断言 `in (200, 401)`，401 绕过 handler 等于没测 | P1 | ✅ 已修 |
| **E-1** | **`tariff_policy` 与既有 `tariff` 双数据源并行** | **P1 静默** | ✅ **已修（v2.3.1，方案 A）** |

---

## A. rc2 的 workflow 被网页端编辑截断

来源：GitHub 网页提交 `9640ee1`。证据链：`46535301492`（改前）绿 → `46536470619`（改后）红在「Assemble release folder」。

### A-1 `Copy-Item` 丢失目标路径

```powershell
# 坏：第 72 行
Copy-Item -Path LICENSE, NOTICE, THIRD_PARTY_NOTICES.md
# 正确
Copy-Item -Path LICENSE, NOTICE, THIRD_PARTY_NOTICES.md -Destination "$dist/licenses" -Force
```

省略 `-Destination` 时 PowerShell 把文件写回当前目录，于是把 `LICENSE` 复制到它自己身上：

```
Copy-Item: Cannot overwrite the item D:\a\qecs\qecs\LICENSE with itself.
```

退出码 1，**三个许可文件一个都没进包**——这是 Apache-2.0 分发的合规硬伤。

### A-2 数组漏逗号

```powershell
'^licenses/LICENSE$'
'^licenses/NOTICE$'    # ← 上一行末尾漏了逗号
'^licenses/THIRD_PARTY_NOTICES\.md$',
```

PowerShell 同一行两个字符串字面量之间没有分隔符是语法错误。这是颗暗雷：即便修好 A-1，校验步骤照样解析失败。

### A-3 注释过时

注释仍写「MIT 许可缺失」，`3fa6c1d` 起已是 Apache-2.0。

### A-4 tag 指向坏提交

`v2.2.0-rc2` 指着 `9640ee1`，Release 因此从未创建成功（`gh release view` → not found）。确认无资产丢失后重打到 `0387ff7`，Release 现已上线且 `isPrerelease: true`，包内三件套 SHA256 与源文件逐一吻合。

---

## B. CI 测试与文档的两处问题

### B-1 Modbus 断连断言比项目自己的规格还严

失败：`test_scada_phase3.py::test_modbus_tcp_execute_control_end_to_end`，Windows py3.11/3.12/3.13 三个 job 全红，Ubuntu 与 macOS 通过。

判据来自项目自身文档：

- `README.md:38`：`TIMEOUT` 与 `FAILED` 分开——超时**可能其实写成功了**（回读晚到），FAILED 是明确没成功。
- 验收清单 M-TCP-2：确认审计表落 **`TIMEOUT` 或 `FAILED`**。

平台差异（本地实测）：监听 socket 关闭后，macOS/Linux 立刻回 RST（`ConnectionRefusedError`，0.000s）→ FAILED；Windows loopback 把 SYN 静默丢弃不回 RST，connect 等满 1500ms 超时 → TIMEOUT。

断言改为 `in ("FAILED", "TIMEOUT")`，保住真正要防的点「不得误报 SUCCESS」。**没动实现**——把连接超时并入 FAILED 会让生产上「设备掉线」和「指令超时」分不开。

### B-2 合规文档退化

远端 `c827fd1` 把 rc1 时期的内容套上 rc2 标签：

- CHANGELOG 的「许可证变更：MIT → Apache-2.0」章节被挪到「自动化验证」之后，版本头部前言不提——读者第一眼看不到合规关键点。内容本身比之前更详细，故只做重排 + 补前言声明，未整段替换。
- 验收清单从 `v2.2.0-rc2-...` 退回 `v2.2.0-rc1-...`。rc2 版含 A-4「`licenses/` 三件套包内清点」，rc1 版没有，属合规缺口。已恢复 rc2 版并确认无断链引用。

---

## C. v2.3.0 上游补丁的四处硬缺陷

来源：Google Drive「工厂 QECS 系统设计方案/qecs-v2.3.0.patch」，29,233 字节 / 15 文件 / 703 行，SHA256 `50617cc81b8704593d05a14a510cad5f6a5af92a93fa59cf9ec40f324cd9ea49`，原件归档于 `docs/patches/`。

**`git apply --check` 干净通过、自带测试 4 项全绿，但以上四处问题全在。**

### C-1 调用了不存在的数据库 API

补丁写 `db.query_all()` 和 `db.tx()`。`db.py` 真实 API 是：

```python
db.query() / db.query_one() / db.execute() / db.transaction()  # contextmanager
```

结果：两个新接口直接 `AttributeError: module 'db' has no attribute 'query_all'` → 500。

### C-2 查询不存在的列名

补丁查 `hourly.bucket_ts` 和 `hourly.consumption_wh`。真实表结构：

```
hourly: meter_id, hour_start, energy_wh, avg_power, max_power, sample_cnt
```

结果：`no such column: bucket_ts` → 500。

### C-3 ⚠️ 时区 bug —— 静默算错钱，最严重的一处

补丁把 `hour_start`（**UTC 整点**）直接 `datetime.fromtimestamp(...).strftime("%H:%M")` 匹配时段。在 UTC+8 下：

| 本地时段 | 补丁按 UTC 算成 | 单价 | 偏差 |
|---|---|---|---|
| 本地 10:00（尖峰） | UTC 02:00（低谷） | 1.25 → **0.32** | **少算约 74%** |
| 本地 23:00（低谷） | UTC 15:00（高峰附近） | 0.32 → 0.98 | 多算约 3 倍 |

**不报错、不告警，两个方向互相抵消一部分后账目仍"看着正常"**，只有和电表账单对账时才会发现。修复：经 `settings.local_hour(ts)` 换算本地小时后再匹配。

### C-4 表数断言漏改

Schema v17 新增 `tariff_policy`（22 → 23 张业务表，含 `schema_version` 共 24）。补丁只改了 `test_v020_batch1_qa.py` 的一处断言，同文件第 225 行另一处仍是 23 → 全量测试必挂。

---

## D. 为什么自带测试全部漏过 —— 测试有效性问题

上游把接口测试写成：

```python
r = client.get("/api/report/tariffs")
assert r.status_code in (200, 401)
```

**401 在 `require_auth` 依赖处就返回了，根本进不到 handler。** 于是 C-1、C-2、C-3 三处错误全被这个断言放过，测试还显示"4 passed"。

处理方式：

1. 改为直接调用 handler 并断言返回值结构（不依赖 HTTP 状态码）。
2. 加 `test_cost_summary_uses_local_hour_not_utc` 专项用例，构造本地 10:00 与 23:00 两条数据验证时段匹配。
3. **做变异测试验证回归有效性**：把 C-1 或 C-2 任一改回去，测试立即失败；复原后全绿。不做这步，"测试通过"本身没有可信度。

> 通用教训：**API 测试里的 `in (200, 401)` 等于没测**。要么带真实登录态断言 200，要么直接调 handler。

### 登录测试的两个坑（顺带记录）

- 默认密码 `ems2026`，未改密时其他接口一律 403「请先修改默认密码」。
- 改密路径是 `POST /api/password`（不是 `/api/auth/password`），且**改密后所有会话失效，必须重新 login**。
- 此版 FastAPI 用懒加载 `_IncludedRouter`，遍历 `app.routes` 只能看到 15 条；枚举路由要用 `main.app.openapi()["paths"]`。

---

## E. ✅ 已修：双电价数据源 → 单一真相源（方案 A）

**决策**：强哥拍板方案 A——以 `tariff_policy` 为唯一真相源，接入 `aggregation` 结算链路，退役旧 `tariff` 表。已在 v2.3.1 落地。

### 修复前

```
                    ┌─ 旧：tariff 表（分 / start_hour-end_hour 整点 / 仅电）
                    │      ↓ tariff.py::cost_for_hourly()
daily.cost_cent ────┤
（日报成本）         │
                    └─ 新：tariff_policy 表（元 / HH:MM 时段 / 多能源）
                           ↓ api_report.py::cost_summary()
                          成本核算页
```

**风险**：两张表价格填不一致时，日报成本与成本核算页会对不上。这是**静默不一致**——两边都返回 200，数字都"合理"，只有交叉对账才暴露。

### 修复后

```
                         ┌─ aggregation → tariff.cost_for_hourly()
tariff_policy（唯一源） ──┤       ↓ daily.cost_cent（分）
                         └─ api_report.cost_summary() → 成本核算页
                             共用 tariff.matches_hhmm() 匹配逻辑

旧 tariff 表：DDL 保留（升级兜底 / 回滚核对），代码层不再读写
```

### 实施要点

| 处 | 改动 |
|---|---|
| `tariff.py` | 改读 `tariff_policy`；计价模型升到 HH:MM，支持 `22:00→08:00` 跨午夜；全天兜底规则排最后；未覆盖时段不猜价 |
| `api_report.py` | `/api/report/tariffs` 与 `cost-summary` 统一走 `tariff.load_tariffs()` + `tariff.matches_hhmm()`，不再各自实现匹配 |
| `api_config.py` | `/api/config/tariff` 保持旧字段契约，内部双向映射到新表——**否则 UI 改价仍写旧表，双源问题只是搬到更深的地方** |
| `migrations.py` v18 | 旧表退役；只在新表为空时自动迁入旧规则，避免覆盖现场已配好的分时电价 |
| `scripts/migrate_tariff_legacy.py` | 需保留旧配置时显式迁移，支持 `--dry-run` / `--apply` / `--replace` |

**两个必须注意的语义差异**：
1. 旧表 `is_default=0` 只表示"非兜底价"，规则仍生效；映射到新表时不能写成 `is_active=0`（那是停用）。
2. 全天规则按 `00:00` 排序会抢先匹配所有小时，必须显式排在分时规则之后，否则分时电价形同虚设。

**验证**：专项 5 项测试 + 变异测试（改回旧排序或砍掉跨午夜匹配，测试立即失败）+ 端到端（配置 API 改价 → 新表 `unit_price` 更新 → 结算与成本核算同价）。

---

## 验证记录

| 项 | 结果 |
|---|---|
| 本地 ruff | 0 error |
| 本地 pytest（v2.3.0） | 816 passed, 0 failed |
| 本地 pytest（v2.3.1 统一电价后） | **821 passed, 0 failed** |
| 分支 CI（feat/v2.3.0-tou-tariff） | 10/10 job 全绿 |
| main CI | 10/10 job 全绿（含 windows py3.11/3.12/3.13） |
| rc2 Release 资产 | zip 47,424,339B + `.sha256`，`shasum -c` OK |
| rc2 包内 `licenses/` | 三个文件 SHA256 与源文件逐一吻合，`.sha256` 纯 LF 无 CR |

**未做**：v2.3.0 / v2.3.1 尚未打 tag / 发 Release，等强哥确认。

## 环境注意事项

- GitHub 的 `.github/workflows/*` 受特殊保护，**所有 OAuth token 都改不了**（`gh` 缺 `workflow` scope、GitHub 连接器 403、SSH 公钥未注册）。唯一通道是 `gh auth refresh -h github.com -s workflow` 设备码授权。下次直接走这条，别再试 OAuth。
- 项目路径 `/Volumes/MAC OS/gemini/antigravity/qecs` 含空格，终端操作一律加引号。
