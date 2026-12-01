# 上游补丁归档

这里存放第三方交付的原始补丁文件，供事后审计「当初究竟应用了什么」。
应用后的实际代码与原始补丁的差异，以本目录 README 与对应提交信息为准。

## qecs-v2.3.0.patch

- **来源**：Google Drive「工厂 QECS 系统设计方案 / qecs-v2.3.0.patch」
- **SHA256**：`50617cc81b8704593d05a14a510cad5f6a5af92a93fa59cf9ec40f324cd9ea49`
- **大小**：29,233 字节，15 个文件，703 行
- **落地提交**：`17137a6`（`feat(v2.3.0): 分时电价成本核算、飞书/通用 Webhook 告警、AI 快捷指令与历史归档`）

### 应用时修正的 4 处缺陷

原补丁**无法直接运行**——自带测试写成了 `status_code in (200, 401)`，
401 在进入 handler 之前就返回，于是下面两处硬错误完全没被拦住：

| # | 位置 | 原始写法 | 实际应为 |
|---|---|---|---|
| 1 | `api_report.py` 4 处 | `db.query_all(...)` / `db.tx()` | `db.query(...)` / `db.transaction()` |
| 2 | `api_report.py` cost_summary | `hourly.bucket_ts` / `consumption_wh` | `hour_start` / `energy_wh` |
| 3 | `api_report.py` cost_summary | 直接用 UTC 小时匹配时段 | 经 `settings.local_hour()` 换成本地小时 |
| 4 | `tests/test_v020_batch1_qa.py` | 另一处表数断言仍为 23 | 24（v17 后新增 `tariff_policy`） |

第 1 条会让两个新接口直接 500；第 2 条报 `no such column: bucket_ts`；
第 3 条不会报错，但东八区下会把尖峰（1.25 元）算成低谷（0.32 元），电费差近 4 倍——
**静默算错钱**，比报错更危险。

### 测试加严

`tests/test_v230_features.py` 改为**直接调用 handler 函数**并断言真实返回值，
另加 `test_cost_summary_uses_local_hour_not_utc` 专项用例。
已做变异测试验证：把上述任一 bug 改回去，该测试立即失败。

### 未解决的架构问题

`tariff_policy`（元/时段，支持电水气多能源）与仓库既有的 `tariff` 表
（分/整点区间，仅电）**并行存在两套电价数据源**：

- `daily.cost_cent` 由 `tariff.py` 读**旧表**结算
- `GET /api/report/cost-summary` 读**新表**

两边价格填得不一致时，日报成本与成本核算页会对不上。需二选一：
把 `tariff_policy` 接入 `aggregation` 结算链路，或合并掉旧 `tariff` 表。
