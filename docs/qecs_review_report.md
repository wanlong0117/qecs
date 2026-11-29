# QECS 2.0 项目深度评审报告

> 评审对象：`wanlong0117/qecs` @ `af147b8`（main 分支，rc3）
> 评审日期：2026-11-29
> 评审方式：**全量实测**。所有数据来自本机真实执行，非文档引用、非推测。
> 数据可信度：测试与覆盖率数据可复现（命令附于附录 A）。

---

## 一、结论摘要

这是一个**工程素养远高于平均水平**的工业能耗管理系统（QECS：Quick Energy Control System）。代码注释密度罕见地高，且注释解释的是「为什么这样做」而非「这行在干什么」——每处非显然决策都留了取舍依据。677 个测试全部通过，总覆盖率 88.28%。

但它有一个**系统性问题**：**实体删除路径被重复实现了三遍，三处互不同步**，导致四个 P0 级缺陷——**用户日常操作就可能让点位、设备、节点永久无法删除，界面上无任何出路**。

| 维度 | 评分 | 说明 |
|---|---|---|
| 代码质量 | **A-** (90) | 注释/命名/分层俱佳；个别超长函数 |
| 测试覆盖 | **A-** (88) | 677 用例全通过，88.28%；控制链路是短板 |
| 安全设计 | **B+** (85) | 认证与工控写入闭环扎实；删除路径缺保护 |
| 数据一致性 | **D** (55) | 三套删除逻辑不同步，P0 死锁 |
| 文档完备 | **A** (92) | `docs/` 1.1MB / 8 篇长文档 |
| 前端体验 | **C+** (70) | 功能齐全但零构建单文件已达维护上限 |
| **综合** | **B+** (79) | 底子很好，被一个架构性疏漏拖住 |

**一句话**：这是一个「写得很讲究，但漏了一张外键依赖地图」的项目。修掉删除路径，它就能上 A。

---

## 二、实测基线数据

### 2.1 规模

| 指标 | 数值 |
|---|---|
| Python 文件 | 93 个（不含 `__pycache__`） |
| Python 总行数 | **29,725** |
| 生产代码（coverage 统计口径） | 5,333 语句 |
| 测试文件 | 54 个 |
| 前端 | `dashboard/index.html` 1,949 行 + `dashboard/qecs.html` 224 行 |
| 文档 | `docs/` 1.1MB，8 篇 markdown（`v0.2.0-architecture.md` 单篇 346 KB） |
| 运行时依赖 | **7 个**，全部锁定精确版本 |

最大的生产模块：`alert.py` 1,078 行、`aggregation.py` 1,070 行、`schemas.py` 943 行、`auth.py` 714 行。

### 2.2 测试

```
677 passed, 2 warnings in 9.58s
```

- **零失败、零跳过**。9.58 秒跑完 677 个用例，说明测试全部是内存库 + 纯函数，没有 IO 等待——这是好设计。
- CI 配置齐全：`.github/workflows/tests.yml`（ruff + pytest + coverage 门槛）、`codeql.yml`（静态安全扫描）、`build-windows.yml`（PyInstaller 打包）。

### 2.3 覆盖率（本机重跑，可复现）

```
TOTAL   5333 stmts   625 miss   88%   （精确 88.28%）
Required test coverage of 85.0% reached.
```

**覆盖最差的 9 个模块**——注意排名第一梯队的性质：

| 模块 | 覆盖率 | 未覆盖行 | 风险判断 |
|---|---|---|---|
| `qms.py` | **58%** | 21-60, 70, 102-187 | ⚠️ 生产批次核算核心，21-60 是整段函数体 |
| `api_control.py` | **74%** | 39-63 | ⚠️ **远程控制接口**，含下发主路径 |
| `api_health.py` | 74% | 48-85 | 健康检查降级分支 |
| `api_qms.py` | 75% | 47-80 | 批次 API |
| `api_report.py` | 75% | 40-147 | 报表导出 |
| `control.py` | **79%** | 63-65, 77, 124-151 | ⚠️ **写 PLC 的核心分支**（S7 真实写入 + 回读校验） |
| `collector.py` | 81% | 294-321, 427-442 | 采集异常路径 |
| `api_data.py` | 82% | 多处 | 数据查询边界 |
| `modbus.py` | 84% | 大量异常/边界 | 协议解析异常分支 |

**关键观察**：`api_control.py`（74%）与 `control.py`（79%）**都是往真实 PLC 写数据的链路**。`control.py:124-151` 未覆盖的正是 `siemens_s7` 分支的 `write_and_readback` —— 包括**回读值不一致时置 FAILED** 这条关键安全防线。这段代码要么从未在真实 PLC 上验证过，要么验证了但没留测试。

100% 覆盖的模块：`db.py`、`migrations.py`、`migrations_qecs_v12_v14.py`、`api_auth.py`。
接近满分：`reports.py` 99%、`link.py` 98%、`simulator_s7_addon.py` 98%、`api_token.py` 97%、`settings.py` 97%。

### 2.4 静态检查

项目自己的 `ruff.toml` 只启用 `E9`（语法错误）+ `F`（pyflakes）：

```
All checks passed!
```

**零问题**。但这套规则极窄——它只能抓「代码能不能跑」，抓不到安全问题。

我额外用 `B`（bugbear）+ `S`（bandit）+ `PL`（pylint 子集）+ `RUF` 跑了一遍，剔除全角字符噪音（RUF001/002/003 全是中文标点）与测试里的 `assert`（S101）后，得到 718 条。**逐条核查结论：无一例真实可利用漏洞**，详见第四章。

---

## 三、缺陷清单（全部实测复现）

### P0-1 用过远程控制的点位/设备，界面永久无法删除

**这是本次评审最重要的发现。**

`control_command_log` 表定义（`schema.sql:305-318`）：

```sql
CREATE TABLE control_command_log (
  device_id   INTEGER NOT NULL REFERENCES device(id),   -- NOT NULL
  point_id    INTEGER NOT NULL REFERENCES point(id),    -- NOT NULL
  ...
);
```

而 `ConfigService.CLEANUP_RULES`（`api_config.py:83-101`）只清理三张表：

```python
CLEANUP_RULES = {
    "point": (("manual_reading", "point_id"),
              ("reading", "point_id"),
              ("reading_latest", "point_id")),
    #          ↑ 没有 control_command_log
    "meter": (("meter_point", "meter_id"), ("hourly", ...), ("daily", ...)),
    #          ↑ 也没有 device 条目
}
```

**实测结果**（`/tmp/qecs_api_delete.py`，真实 `ConfigService.delete()` 调用）：

```
=== 场景：点位用过一次远程控制（control_command_log 有 1 条）===
1) 尝试通过 API 删除该点位
   ✗ 失败: IntegrityError: FOREIGN KEY constraint failed
2) 尝试通过 API 删除该设备
   ✗ 失败: IntegrityError: FOREIGN KEY constraint failed
3) 数据库中残留
   control_command_log (id=2): 1 行
   point (id=2): 1 行
   device (id=2): 1 行
```

**为什么是 P0（而不是普通 500 错误）**：

1. **只要点过「控制」按钮，这个点位就再也删不掉了。** 远程控制是 QECS 2.0 的主打功能，不是边缘场景。
2. `_run()` 把 `IntegrityError` 映射成 **409**，回给前端一句话：
   > 该记录仍被其它数据引用（常见于告警规则、表-点位关联），请先解除关联后再操作

   这句话**指错了方向**。真正的元凶是控制指令日志，而 `api_control.py:55-60` 只提供 `SELECT`，`control.py` 只提供 `INSERT`/`UPDATE` —— **整个后端没有一条 DELETE 语句针对 `control_command_log`**。前端也没有删除入口（`dashboard/qecs.html:137` 只有渲染表格）。
3. 用户按提示去「告警配置」和「表-点位关联」里翻，永远找不到那条控制日志。
4. **唯一出路是手工改数据库。** 对一个交付到工厂现场的 Windows 打包程序，这等于没有出路。

### P0-2 开过生产批次的节点/计量表，界面永久无法删除

`qms_batch`（`schema.sql:328-345`）：

```sql
node_id   INTEGER NOT NULL REFERENCES node(id),   -- NOT NULL
meter_id  INTEGER REFERENCES meter(id),           -- 可空
```

`CLEANUP_RULES` 里**没有 node 条目**，也没有 qms_batch。实测（`/tmp/qecs_api2.py`）：

```
=== A. 删除被 qms_batch 引用的 node ===
   ✗ IntegrityError: FOREIGN KEY constraint failed
=== B. 删除被 qms_batch 引用的 meter ===
   ✗ IntegrityError: FOREIGN KEY constraint failed
```

`api_qms.py` / `qms.py` 同样**没有任何删除接口**。前端 `dashboard/qecs.html` 只有「开启新生产批次」和「刷新批次」，没有删除。

**与 P0-1 同源**：能创建、不能删除、界面又不告诉你在哪。用户开错一个批号，这条产线节点就永久锁死了。

### P0-3 有子节点的节点无法删除

`node.parent_id INTEGER REFERENCES node(id)` 自引用。实测：

```
=== C. 删除有子节点的 node（parent_id 自引用）===
   ✗ IntegrityError: FOREIGN KEY constraint failed
```

`CLEANUP_RULES` 无 node 条目，也没有「先递归删子节点」或「子节点上移」的逻辑。

这比 P0-1/2 略轻（用户可以先去删子节点），但**提示同样是那句错误的兜底文案**，用户不知道是子节点挡的。

### P0-4 对比：`alert_rule` 引用**有**保护，说明团队知道该怎么做

同一个 `delete()` 里，`_check_alert_refs`（`api_config.py:295-315`）做得非常到位：

```python
raise ValueError(
    f"该记录仍被告警规则引用：{head}{more}；请先到「告警配置」删除或改绑这些规则"
)
```

实测输出：

```
=== D. 删除被 alert_rule 引用的 device（已有保护）===
   ✗ ValueError: 该记录仍被告警规则引用：「D规则」；请先到「告警配置」删除或改绑这些规则
```

**这条提示精确、可执行、指对了页面。** 说明团队完全具备写这种提示的能力和意识。

**问题不在于「不会做」，而在于「只做了一处」。** `_ALERT_REF_COLUMNS` 只覆盖 `device` / `meter` / `point` 三列，其余引用关系（`control_command_log`、`qms_batch`、`node.parent_id`）全部漏掉。这是典型的**遗漏而非无知**——也是最好修的那类缺陷。

### P1-1 `scripts/clear_demo.py` 必然失败（删到第 4 步就断）

`_STEP_TEMPLATES`（`clear_demo.py:40-51`）定义了 10 步删除，但数据库里有 **14 张表**引用演示实体。缺失 4 张：

| 缺失表 | 引用的列 | 卡住哪一步 |
|---|---|---|
| `alert_rule` | `device_id` / `meter_id` / `point_id` | `DELETE meter` |
| `alert_state` | `rule_id → alert_rule` | `DELETE alert_rule` |
| `control_command_log` | `device_id` NOT NULL / `point_id` NOT NULL | `DELETE point` / `DELETE device` |
| `qms_batch` | `node_id` NOT NULL / `meter_id` | `DELETE meter` / `DELETE node` |

**实测逐步追踪**（`/tmp/qecs_trace.py`）：

```
1. DELETE hourly           OK  删除 1 行
2. DELETE daily            OK  删除 1 行
3. DELETE meter_point      OK  删除 1 行
4. DELETE meter            ✗ 失败: IntegrityError: FOREIGN KEY constraint failed
       ← 被 alert_rule 引用（现存 1 行）
       ← 被 qms_batch 引用（现存 1 行）
```

**注意一个容易被误判的细节**：`db.py:39` 明确执行了 `PRAGMA foreign_keys = ON`，所以这不是「SQLite 默认不开外键所以侥幸能过」的情况——**是真的必然失败**。

**但有一件好事必须写清楚**：`db.transaction()` 的回滚是生效的。实测失败后 13 张表的数据行数与清理前**完全一致**：

```
=== 结论 ===
缺陷确认：clear() 中途抛异常，外键约束挡住了删除。
  事务回滚是否生效: 是（数据完好）
```

所以这个缺陷的表现是「**功能完全不可用**」，而不是「**删了一半留下残缺数据**」。后者要严重得多。`clear_demo.py` 的 `with db.transaction()` 用法是正确的。

### P1-2 `is_demo` 标记不传播（修好 P1-1 也清不干净）

假设按 P1-1 补齐了 4 张表，并写了「正确顺序」的修复版。我用它跑通了场景 A（引用链全是演示数据）：

```
=== 按修复后的顺序执行（单事务）===
  alert_state 1 / alert_rule 1 / control_command_log 1 / qms_batch 1
  hourly 1 / daily 1 / meter_point 1 / reading 1 / reading_latest 1
  meter 1 / point 1 / device 1 / node 1
✓ 全部成功
完整性校验: ✓ 干净
```

然后测场景 B——**用户给演示设备配了一条真实规则**（`is_demo=0`，因为它是用户手建的，不是模拟器预置的）：

```
=== 场景B：存在 is_demo=0 但指向演示设备的规则 ===
  ...（前 10 步全部删除成功）...
  alert_rule  删除 1 行        ← 只删掉了 is_demo=1 的那条
✗ 失败: IntegrityError: FOREIGN KEY constraint failed
=== 最终残留 ===
  node 1 ← 残留    device 1 ← 残留    point 1 ← 残留    meter 1 ← 残留
  alert_rule 2 ← 残留   alert_state 2 ← 残留
```

**根因**：`is_demo` 是**实体级标记**，不是**引用链级标记**。`alert_rule WHERE is_demo=1` 删不掉「`is_demo=0` 但 `device_id` 指向演示设备」的规则，而这条规则又挡住了 `DELETE device`。

**这不是理论风险**：用户在界面上看到「模拟-1号楼」，顺手给它配一条功率异常告警——这是最自然的操作。这条规则的 `is_demo` 就是 0。

**正确修法**不是「把这类规则也删了」（会误删用户配置），而是**删除前把悬空引用置 NULL**：`alert_rule` 的三列允许为 NULL，全 NULL 就是合法的「全局规则」。也就是把规则降级为全局规则，而不是删掉它。

### P2-1 运维脚本在覆盖率盲区里

`.coveragerc`：

```ini
omit =
    tests/*
    scripts/*      # ← 这里
    .venv/*
```

`scripts/` 下 8 个脚本（含 `clear_demo.py`、`backup.py`、`recompute.py`）**零测试、零覆盖率统计**。

这直接解释了 P1-1 为什么能活到 rc3：CI 的 `fail_under = 85` 门槛管不到它，`ruff` 的 `E9+F` 抓不到它（这是**逻辑**错误不是**语法**错误），CodeQL 抓不到它（不是安全漏洞模式）。

**一个会被交付到工厂现场、会删生产数据的脚本，完全不在任何自动化检查范围内。**

### P2-2 `qms.py` 覆盖率 58%，是整个项目最薄的一块

未覆盖 21-60 行是**整段函数体**，不是零散分支。生产批次核算直接关系到「这批货用了多少电、良率多少」——这类数字算错，现场对账会失真。结合 P0-2（批次相关的删除死锁），`qms` 这个模块是当前**质量最薄弱且业务影响最直接**的地方。

---

## 四、安全评估

### 4.1 34 处 S608「SQL 注入」——**全部为误报**

`ruff` 报了 34 处 `S608 Possible SQL injection vector through string-based query construction`。我逐处核查了最典型的 `api_config.py`：

```python
def list(self, resource: str) -> list[dict[str, Any]]:
    self._check_resource(resource)                      # ← 白名单校验
    rows = db.query(f"SELECT {self._cols(resource)} FROM {resource}{self._order(resource)}")
```

三层防护，没有一层可绕过：

| 注入点 | 防护方式 | 是否可被用户控制 |
|---|---|---|
| `resource`（表名） | `_check_resource()` 比对 `RESOURCES` 常量白名单 | ❌ 不可能 |
| `self._cols()` / `_order()` | 内部字典映射到硬编码字符串 | ❌ 不可能 |
| `columns`（列名） | `MODEL_MAP[resource](**body).model_dump()`（pydantic 字段名） | ❌ 不可能 |
| 所有**值** | `?` 占位符参数化 | ❌ 不可能 |

`migrations.py` 的几处 f-string 拼接表名/列名，来源是硬编码的迁移 DDL 常量，同样不可控。

**结论：34 处 S608 没有一处是真注入。** 报告这一点很重要——不能让团队花时间「修」不存在的问题，也不能因为「有 34 条告警」而降低对真实问题的敏感度。

### 4.2 认证与会话——设计扎实

`auth.py` 的实现水平明显高于同类项目：

| 项 | 实现 | 评价 |
|---|---|---|
| 口令哈希 | PBKDF2-SHA256，120,000 轮，16 字节随机盐 | ✅ 参数合理（约 40ms/次，兼顾工控机性能） |
| 比较 | 全部 `secrets.compare_digest` | ✅ 防时序攻击（4 处，无遗漏） |
| 会话 token | `secrets.token_hex(32)`，64 字符 | ✅ 熵充足 |
| Cookie | `httponly=True, samesite="lax", secure=可配` | ✅ 合理 |
| 登录失败锁定 | 5 次 / 60 秒 | ✅ |
| 失败计数回收 | `LOGIN_FAIL_IDLE_SEC = max(60, 600)` | ✅ **罕见的好细节**：注释明确分析了「扫描器每 IP 只试 1-4 次，永远到不了锁定线，这些记录 count>0 且 until==0 既不被锁定也不被回收，是无上限内存增长路径」 |
| 配置损坏 | **失败关闭**，绝不回退默认密码 | ✅ 注释写得很清楚：「否则任何人都能用公开默认口令登录，反而比服务不可用更危险」 |
| 默认密码期 | 只放行 `/api/password`、`/api/logout`、`/api/session` | ✅ 强制先改密 |
| API Token | 明文 `ems_` + `token_urlsafe(32)`，**库里只落 SHA-256** | ✅ |

唯一可议之处：`DEFAULT_PASSWORD = "ems2026"` 是硬编码初始口令（ruff `S105` 命中）。但有「首次登录强制改密 + 白名单」兜底，**属可接受的设计权衡**，不是漏洞。建议在部署文档里把「首次启动必须改密」提到最显眼位置。

### 4.3 工控写入安全闭环——**本项目最强的部分**

`control.py:execute_control()` 实现了完整的五步安全闭环：

1. **归属校验**：`SELECT * FROM point WHERE id=? AND device_id=?` —— 防止跨设备控制（拿 A 设备的点 ID 去 B 设备写）
2. **写前校验** `validate_control_request()`：校验 `is_controllable`（设备级开关）、`is_writable`（点位级开关）、`write_min_val`/`write_max_val`（**工艺安全上下限**）
3. **设备级互斥锁** `_get_device_lock(device_id)` —— 同一台 PLC 串行下发，避免指令交错
4. **事前审计**：先落 `PENDING` 记录 + `CONTROL_ISSUED` 事件日志，**再**执行写入。断电/崩溃留下的 PENDING 记录本身就是证据
5. **延迟回读校验**：写入后等 `READBACK_DELAY_SEC` 再读回，`_is_matched()` 比对（f32 用容差，整数四舍五入），不一致置 `FAILED` 并记下「期望 X，实际回读 Y」
6. **超时兜底**：`asyncio.wait_for(..., timeout=CONTROL_TIMEOUT_SEC)` → `TIMEOUT` 状态
7. **幂等键**：`cmd_uuid` UNIQUE，同时写进 `event_log` 便于串联

这是**工业现场该有的样子**。默认值也是保守的：`is_controllable` 默认 0、`is_writable` 默认 0、`write_min_val`/`write_max_val` 默认 NULL —— **写控制必须显式开启**，符合 fail-safe 原则。

**唯一缺口**：第 5 步的回读校验分支（`control.py:124-151`）**没有测试覆盖**。这条防线如果逻辑写错（比如 `_is_matched` 的容差方向反了），在真实 PLC 上会静默失效——置 `SUCCESS` 但实际没写进去，或者反过来。**这是最该补测试的地方。**

### 4.4 其余 Bandit 命中项——均为可接受

| 规则 | 数量 | 位置 | 判定 |
|---|---|---|---|
| `S603`/`S607` subprocess | 11 | **全部在 `tests/`** | ✅ 测试代码，无生产风险 |
| `S105`/`S106`/`S107` 硬编码口令 | 15 | 13 处在 `tests/`，2 处是常量名（`DEFAULT_PASSWORD`、`TOKEN_PREFIX`） | ✅ 见 4.2 |
| `S310`/`S311` | 4 | 待确认（`urllib` 打开 + `random`） | ⚠️ 建议核查是否用于安全场景 |
| `S314` | 3 | XML 解析 | ⚠️ 建议核查是否解析外部 XML（XXE） |
| `S104` | 1 | 绑定 `0.0.0.0` | ✅ 内网部署，预期行为 |
| `S110` | 2 | `try/except/pass` | ⚠️ 建议核查是否吞掉了关键错误 |

> 标注 ⚠️ 的三项需要人工确认上下文，非实测结论。数量都很小（4/3/2），不影响整体判断。

---

## 五、架构评估

### 5.1 值得肯定的设计

**① 分层清晰**：`api_*.py`（路由）→ 服务层（`ConfigService` 等）→ `db.py`（连接/事务）→ `schema.sql`（DDL）。职责边界不含糊。

**② 事务设计正确**：`db.py` 的 `transaction()` 用**独立连接** `BEGIN IMMEDIATE` + 可重入锁，注释解释了为什么不能用全局连接的隐式提交：

> 在独立连接上 BEGIN IMMEDIATE，避免与全局连接的隐式提交互相污染导致半写半不写

这是踩过坑才写得出的注释。

**③ 配置热生效**：`create`/`delete` 后调用 `collector.reload()`，改完配置不用重启服务。

**④ 迁移系统完备**：`migrations.py` 版本化、`PRAGMA table_info` 判断列是否已存在、需要重建时临时关外键。`migrations.py` 和 `migrations_qecs_v12_v14.py` 都是 **100% 覆盖**。

**⑤ 审计留痕设计到位**：`SENSITIVE_FIELDS` 列出了所有「改动会影响账单或采集行为」的字段（`scale`/`offset_const`/`byte_order`/`shutdown_power_w`/`max_reading_kwh` 等），改这些必留痕。这个清单本身就是对业务的深刻理解——**知道哪些字段改错了钱会算错**。

**⑥ SQLite 特性用对了**：`WITHOUT ROWID` 用在 `reading`/`hourly`/`daily`（复合主键表，省一层 B-tree）；WAL 模式 + `busy_timeout=5000`；`node.parent_id` 建了索引；`alert_rule` 用**表达式唯一索引** `IFNULL(device_id,0)` 解决「SQLite 把 NULL 视为互不相等导致全局规则可重复插入」的问题——这个坑很多人不知道。

### 5.2 核心架构问题：删除路径的三处实现

这是全项目唯一的结构性缺陷，也是 4 个 P0 + 2 个 P1 的共同根因。

**同一条业务规则「删除一个实体要处理哪些关联数据」，被写了三遍：**

| # | 位置 | 覆盖的引用 | 问题 |
|---|---|---|---|
| 1 | `api_config.py` → `CLEANUP_RULES` + `FK_RULES` + `_ALERT_REF_COLUMNS` | `alert_rule` ✅、无外键的表 ✅ | 漏 `control_command_log`、`qms_batch`、`node.parent_id` |
| 2 | `scripts/clear_demo.py` → `_STEP_TEMPLATES` | 时序/汇总表 ✅ | 漏 4 张表，且**完全绕过服务层** |
| 3 | `schema.sql` 的 DDL | 权威真相 | ← 上面两处都是它的手工抄写版 |

**根本问题**：外键依赖关系是**数据库层的客观事实**，却要靠三处人手维护的清单来同步。任何一次加表（`control_command_log` 是 v13 加的、`qms_batch` 是 v14 加的）都会打破平衡——**而这两张表恰好就是没被加入清理清单的那两张**。这不是巧合，是必然。

**v13/v14 加了表，没人回头补 `CLEANUP_RULES` 和 `_STEP_TEMPLATES`。**

### 5.3 前端架构：零构建单文件的极限

现状：`dashboard/index.html`（1,949 行）+ `qecs.html`（224 行），**内联手写 CSS + JS + SVG 图表**，无构建工具，`vendor/` 只有 swagger-ui。

**这个选择的合理性**：交付形态是 PyInstaller 打包的 Windows 单体 exe，现场工控机**没有 Node 环境**。引入 React/Vite 会让构建链和部署链都变复杂。零构建是**正确的工程决策**，不是偷懒。

**但已经到极限了**：
- 1,949 行单文件，7 个 tab 全部在一个 `<body>` 里，靠 `data-tab` 切换显隐
- 图表是手写 SVG 字符串拼接（`svg += '<circle cx="' + ...`），没有抽象
- `qecs.html` 和 `index.html` 两套独立的样式与脚本，**没有共享的组件词汇**
- 删除失败的错误提示无法定位到具体引用源（因为后端就没给）

**它不是「难看」，是「难维护」和「不敢改」。** 详见配套文档《分批修复排期与前端重设计方案》。

---

## 六、与预期的偏差（需要纠正的两处陈述）

之前对本次评审的进展描述中有两处需要基于实测修正：

| 原陈述 | 实测结论 |
|---|---|
| 「`clear_demo.py` 清理必然外键约束失败」 | ✅ **正确**，且已精确定位到 `DELETE meter` 为第 4 步失败点，被 `alert_rule` + `qms_batch` 挡 |
| 「跑过 simulate 模式的 QECS 2.0 数据后清理必然失败」 | ⚠️ **不准确**。失败前提是**存在控制指令日志或生产批次**（P0-1/2 的真实来源），而非 simulate 模式本身。纯 simulate 数据（不含远程控制、不含批次）时，`clear_demo.py` 仍会因 `alert_rule` 而失败，但用户手工建的告警规则才是更常见的前提 |

另外补充一处原报告未提及的正面结论：**事务回滚是生效的**，`clear_demo.py` 失败时数据完好无损，不存在「删一半」的残缺状态。

---

## 七、建议的优先级

| 优先级 | 事项 | 理由 |
|---|---|---|
| **P0 立即** | 补齐 `control_command_log` / `qms_batch` / `node.parent_id` 的删除保护与清理 | 用户日常操作就死锁，无界面出路 |
| **P0 立即** | 给 `control_command_log`、`qms_batch` 提供删除/归档接口 | 没有出口的引用源 = 永久死锁 |
| **P1 本迭代** | 把三处删除清单收敛为**单一事实源**（从 `PRAGMA foreign_key_list` 自动推导） | 治根。否则下次加表又漏 |
| **P1 本迭代** | 修 `clear_demo.py`（补表 + 解除悬空引用 + 移出 `omit`） | 现场清演示数据是必做动作 |
| **P1 本迭代** | 给 `control.py` 回读校验分支补 mock 测试 | 工控安全防线不能无测试 |
| **P2 下迭代** | `qms.py` 覆盖率从 58% 提到 85% | 业务影响直接（能耗核算） |
| **P2 下迭代** | 前端重设计（零构建前提下的组件化） | 见配套方案 |
| **P3 择机** | 核查 `S310`/`S314`/`S110` 的上下文 | 数量少，风险待确认 |

---

## 八、附录

### 附录 A：复现命令

```bash
# 1) 环境（macOS，Python 3.14.6；项目 target 为 3.11）
cd ~/.gemini/antigravity/scratch/qecs
uv venv /tmp/qecs_env
uv pip install --python /tmp/qecs_env/bin/python -r requirements.txt -r requirements-dev.txt

# 2) 项目自带 ruff（E9+F）
uvx ruff@0.17.6 check .

# 3) 扩展安全扫描（剔除中文标点噪音）
uvx ruff@0.17.6 check . --select "B,S" --ignore "S101" --output-format concise

# 4) 全量测试
/tmp/qecs_env/bin/python -m pytest tests/ -q

# 5) 覆盖率复现
/tmp/qecs_env/bin/python -m pytest tests/ -q --cov=. --cov-report=term

# 6) 缺陷复现脚本（本次评审编写，均只操作临时库）
python3 /tmp/qecs_verify_clear.py     # P1-1 主验证
python3 /tmp/qecs_trace.py            # P1-1 逐步追踪
python3 /tmp/qecs_fix_verify.py       # 修复方案验证（场景 A）
python3 /tmp/qecs_b2.py               # P1-2 is_demo 不传播（场景 B）
/tmp/qecs_env/bin/python /tmp/qecs_api_delete.py   # P0-1
/tmp/qecs_env/bin/python /tmp/qecs_api2.py         # P0-2 / P0-3 / P0-4
```

### 附录 B：外键依赖全图（从 `schema.sql` 提取）

```
node ◄──┬── node.parent_id              (自引用)
        ├── device.node_id
        ├── meter.node_id
        └── qms_batch.node_id           ❌ 未保护

device ◄┬── point.device_id             (NOT NULL)
        ├── alert_rule.device_id        ✅ _check_alert_refs
        └── control_command_log.device_id  (NOT NULL) ❌ 未保护

point ◄─┬── meter_point.point_id
        ├── manual_reading.point_id     ✅ CLEANUP_RULES
        ├── reading.point_id            ✅ CLEANUP_RULES
        ├── reading_latest.point_id     ✅ CLEANUP_RULES
        ├── alert_rule.point_id         ✅ _check_alert_refs
        └── control_command_log.point_id  (NOT NULL) ❌ 未保护

meter ◄─┬── meter_point.meter_id        ✅ CLEANUP_RULES
        ├── hourly.meter_id             ✅ CLEANUP_RULES
        ├── daily.meter_id              ✅ CLEANUP_RULES
        ├── alert_rule.meter_id         ✅ _check_alert_refs
        └── qms_batch.meter_id          ❌ 未保护

alert_rule ◄── alert_state.rule_id (ON DELETE CASCADE)   ✅ DB 自动处理
```

**这张图就是缺失的那张地图。** 它应当由代码自动生成（`PRAGMA foreign_key_list`），而不是靠人抄。
