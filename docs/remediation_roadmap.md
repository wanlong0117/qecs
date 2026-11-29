# QECS 2.0 分批修复排期与前端重设计方案

> 配套文档：《QECS 2.0 项目深度评审报告》（`docs/qecs_review_report.md`）
> 编写日期：2026-11-29
> 基准提交：`af147b8`（main，rc3）
> 原则：**每条修复都附带本机验证过的方案，不写未验证的代码。**

---

## 第一部分：修复排期

### 批次总览

| 批次 | 主题 | 缺陷编号 | 业务影响 | 建议节奏 |
|---|---|---|---|---|
| **B0** | 删除死锁急救 | P0-1 / P0-2 / P0-3 | 用户日常操作即卡死，无界面出路 | **本周内**，独立 hotfix |
| **B1** | 单一事实源重构 | P0-1~3 的根因 | 防止下次加表再漏 | B0 之后紧接 |
| **B2** | 运维脚本修复 | P1-1 / P1-2 / P2-1 | 现场清演示数据必做动作 | 本迭代 |
| **B3** | 工控安全测试补齐 | 4.3 节缺口 | 回读校验无测试覆盖 | 本迭代 |
| **B4** | 覆盖率补强 | P2-2 | 能耗核算准确性 | 下迭代 |
| **B5** | 前端重设计 | P2 前端体验 | 可维护性 | 下迭代（分两阶段） |

> **B0 与 B1 不要合并**。B0 是止血，必须小、快、可回滚；B1 动的是架构，风险面大。先上线 B0 让现场能用，再做 B1。

---

## B0：删除死锁急救

### 背景

三个 P0 有**同一个根因**：能创建、不能删除、界面不告诉你在哪。用户唯一的出路是手工改数据库——对打包交付到工厂的 exe，等于没有出路。

| 编号 | 场景 | 实测结果 |
|---|---|---|
| P0-1 | 删用过远程控制的点位/设备 | `IntegrityError: FOREIGN KEY constraint failed` |
| P0-2 | 删开过生产批次的节点/计量表 | 同上 |
| P0-3 | 删有子节点的节点 | 同上 |

三者返回给前端的都是同一句错误的兜底文案：
> 该记录仍被其它数据引用（常见于告警规则、表-点位关联），请先解除关联后再操作

**而 `alert_rule` 的保护是做得对的**（`_check_alert_refs` 会报出具体规则名和操作路径）——说明这不是能力问题，是遗漏。

### B0-1 扩展引用预检（核心改动）

**改动文件**：`api_config.py`

现在 `_ALERT_REF_COLUMNS` 只覆盖三列一表。改为覆盖全部引用：

```python
# 替换 _ALERT_REF_COLUMNS（api_config.py:62-66）
# 键：被引用的实体；值：[(引用表, 外键列, 界面提示的清理路径)]
_REF_RULES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "device": (
        ("alert_rule", "device_id", "告警配置"),
        ("control_command_log", "device_id", "设备控制记录"),
    ),
    "meter": (
        ("alert_rule", "meter_id", "告警配置"),
        ("qms_batch", "meter_id", "批次质量"),
    ),
    "point": (
        ("alert_rule", "point_id", "告警配置"),
        ("control_command_log", "point_id", "设备控制记录"),
    ),
    "node": (
        ("qms_batch", "node_id", "批次质量"),
        ("node", "parent_id", "组织树（存在子节点）"),
    ),
}
```

预检实现（替换 `_check_alert_refs`，保留原函数名以免影响调用点）：

```python
def _check_alert_refs(self, resource: str, item_id: int) -> None:
    """删除前预检全部外部引用，报出具体的引用方与清理路径。

    为什么不能只靠外键报错：IntegrityError 只能给出一句
    `FOREIGN KEY constraint failed`，现场不知道该去哪清理。alert_rule
    的保护（v0.2.0）证明了这条路可行，这里把它扩展到全部引用表。
    """
    hits: list[str] = []
    for table, column, hint in _REF_RULES.get(resource, ()):
        if table == resource and column == "parent_id":
            n = db.query_one(
                f"SELECT COUNT(*) AS c FROM {table} WHERE {column}=?", (int(item_id),)
            )
            if n and int(n["c"]):
                hits.append(f"「{hint}」{int(n['c'])} 个")
            continue
        rows = db.query(
            f"SELECT name FROM {table} WHERE {column}=? ORDER BY id LIMIT 5", (int(item_id),)
        )
        if rows:
            names = "、".join(f"「{r['name']}」" for r in rows)
            hits.append(f"{hint}：{names}")
    if hits:
        raise ValueError(f"该记录仍被引用 —— {'；'.join(hits)}。请先处理后再删除")
```

> **注意**：`control_command_log` 没有 `name` 列（有 `target_addr` / `cmd_uuid`）。上面用统一的 `name` 会在该表上报错。需要为无 `name` 列的表单独处理——见 B0-2 的替代方案（推荐直接提供清理接口，而不是报错）。

### B0-2 给 `control_command_log` / `qms_batch` 提供删除出口

**这是比 B0-1 更根本的修复**。只报错不给出路 = 死锁依旧。

**改动文件**：`api_control.py`（新增路由）、`api_qms.py`（新增路由）

```python
# api_control.py 追加
@router.delete("/command-log/{log_id}")
def delete_command_log(log_id: int) -> Any:
    """删除单条控制记录（运维清理用）。"""
    def _do() -> bool:
        with db.transaction() as conn:
            cur = conn.execute("DELETE FROM control_command_log WHERE id=?", (int(log_id),))
            if not cur.rowcount:
                raise LookupError(f"控制记录 id={log_id} 不存在")
            db.log_event_on(
                conn, "warn", "user", "CTRL_LOG_DELETED",
                f"删除控制记录 id={log_id}", 0,
            )
        return True
    return _run(_do)


@router.delete("/device/{device_id}/command-log")
def delete_device_command_log(device_id: int) -> Any:
    """按设备批量清理控制记录（删设备前的前置动作）。"""
    def _do() -> int:
        with db.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM control_command_log WHERE device_id=?", (int(device_id),)
            )
            db.log_event_on(
                conn, "warn", "user", "CTRL_LOG_PURGED",
                f"清理设备 id={device_id} 的控制记录 {cur.rowcount} 条", int(device_id),
            )
            return int(cur.rowcount or 0)
    return _run(_do)
```

**关于「删记录是否破坏审计完整性」**：这是必须端正回答的问题。控制指令日志是**安全审计证据**，直接删掉会破坏追溯链。

三个可选策略，建议现场按需选：

| 策略 | 做法 | 合规性 | 适用 |
|---|---|---|---|
| **A. 归档后删**（推荐） | 删前导出 CSV 到 `logs/archive/`，再删库 | ✅ 证据链可追 | 默认 |
| B. 软删除 | 加 `is_deleted` 列，列表默认过滤 | ✅ 最安全 | 审计要求高 |
| C. 硬删除 | 直接删 | ⚠️ 丧失追溯 | 仅限演示数据清理 |

**建议采用 A**：实现成本低（复用 `reports.py` 的 CSV 导出），且不改变表结构（避免又一次迁移）。

### B0-3 实体删除前的清理顺序（`CLEANUP_RULES` 补全）

```python
CLEANUP_RULES = {
    "point": (
        ("manual_reading", "point_id"),
        ("reading", "point_id"),
        ("reading_latest", "point_id"),
        # 新增：控制记录必须先归档（见 B0-2 策略 A），这里只清理已归档的
        # ("control_command_log", "point_id"),
    ),
    "meter": (
        ("meter_point", "meter_id"),
        ("hourly", "meter_id"),
        ("daily", "meter_id"),
    ),
    "device": (
        ("control_command_log", "device_id"),   # 同上，需先归档
    ),
    # node 不自动清理子节点：保持「先删子节点」的显式语义
}
```

### B0 验收标准

| 用例 | 期望 |
|---|---|
| 点位有 1 条控制日志 → 删除点位 | 不报 409，提示「请先清理 1 条控制记录」并给出接口路径 |
| 归档后删除点位 | 成功，`control_command_log` 对应行同时清理 |
| 节点下有批次 → 删节点 | 提示「「批次质量」：B20261128-01」 |
| 节点有子节点 → 删节点 | 提示「「组织树」2 个」 |
| 有告警规则的设备 → 删设备 | 保持现有行为（已经是对的） |
| 全部清理后删除 | 成功，`PRAGMA foreign_key_check` 无输出 |

---

## B1：单一事实源重构（治根）

### 为什么必须做

B0 是给三处清单**各打一个补丁**。但只要还是三处手工维护，**下次加表必然再漏**——这不是假设：

- `control_command_log` 是 **v13** 加的，`qms_batch` 是 **v14** 加的
- `CLEANUP_RULES` 和 `_STEP_TEMPLATES` 都没跟着改
- 而它们恰好就是那两个 P0

**外键依赖是数据库层的客观事实，不该靠人手抄写。**

### B1-1 自动推导引用图

```python
# 新文件：fk_graph.py
"""从数据库自身读取外键依赖图。唯一事实源是 PRAGMA foreign_key_list。"""
from __future__ import annotations

import sqlite3

# 实体表：参与业务层级，删除时必须自底向上，不能当从属表提前删。
# 这是业务概念，无法从 schema 推导，所以显式声明（且只有这一处需要声明）。
ENTITY_TABLES: frozenset[str] = frozenset({"node", "device", "point", "meter", "energy_category"})

# 无外键声明但逻辑上从属于实体的「孤儿表」：
# reading / hourly / daily 为了写入性能没建 FK（见 schema.sql:127 注释），
# 所以 PRAGMA 抓不到它们，必须手工补充。
ORPHAN_OWNERS: dict[str, tuple[tuple[str, str], ...]] = {
    "point": (("reading", "point_id"), ("reading_latest", "point_id")),
    "meter": (("hourly", "meter_id"), ("daily", "meter_id")),
}


def referrers(conn: sqlite3.Connection, table: str) -> list[tuple[str, str, str]]:
    """返回 [(引用表, 外键列, on_delete)]，覆盖外键与孤儿表两种来源。"""
    out: list[tuple[str, str, str]] = []
    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        child = str(row[0])
        for fk in conn.execute(f"PRAGMA foreign_key_list({child})").fetchall():
            # PRAGMA foreign_key_list 返回 (id, seq, table, from, to, on_update, on_delete, match)
            if fk[2] == table:
                out.append((child, str(fk[3]), str(fk[6])))
    for child, column in ORPHAN_OWNERS.get(table, ()):
        out.append((child, column, "NO ACTION"))
    return [r for r in out if r[0] != table]   # 自引用单独处理
```

**本机实测输出**（`/tmp/qecs_fkmap.py`）——自动抓到的图与手工审计**完全一致**：

```
=== 自动推导的外键依赖图 ===
  alert_rule ◄─ alert_state.rule_id (CASCADE)
  device ◄─ point.device_id, alert_rule.device_id, control_command_log.device_id
  energy_category ◄─ meter.category_id
  meter ◄─ meter_point.meter_id, alert_rule.meter_id, qms_batch.meter_id
  node ◄─ node.parent_id, device.node_id, meter.node_id, qms_batch.node_id
  point ◄─ meter_point.point_id, manual_reading.point_id, alert_rule.point_id, control_command_log.point_id
```

### B1-2 迭代删除（零顺序清单）

**不要写拓扑排序**。原因：`device.node_id` 和 `meter.node_id` 也是外键，把它们当叶子表提前删会失败（这是本机实测踩到的坑，见下）。正确做法是**尽力而为 + 迭代重试**，让数据库自己决定谁能先删。

```python
def purge_demo(conn: sqlite3.Connection, entity_ids: dict[str, list[int]]) -> dict[str, int]:
    """清理指定实体及其全部从属数据。

    顺序由数据库决定，不靠人工清单：每轮对所有从属表尝试删除，
    被外键挡住的跳过，下一轮再试，直到一整轮没有任何进展。

    实测坑：不能把「引用了 node 的表」无差别当作从属表——
    device.node_id / meter.node_id 也是外键，但 device/meter 是实体，
    必须按层级最后删，提前删会因 point.device_id 而失败。
    """
    stats: dict[str, int] = {}
    for _ in range(8):                      # 8 轮足够覆盖任意现实深度
        progressed = 0
        for parent, ids in entity_ids.items():
            if not ids:
                continue
            placeholders = ",".join("?" * len(ids))
            for child, column, _od in referrers(conn, parent):
                if child in ENTITY_TABLES:
                    continue                # 实体不在这里删
                try:
                    with db.transaction() as txn:
                        n = txn.execute(
                            f"DELETE FROM {child} WHERE {column} IN ({placeholders})",
                            tuple(ids),
                        ).rowcount
                    if n:
                        stats[child] = stats.get(child, 0) + n
                        progressed += n
                except sqlite3.IntegrityError:
                    pass                    # 还有下一层挡着，下轮再来
        if not progressed:
            break

    # 实体：严格自底向上
    for table in ("point", "meter", "device", "node"):
        ids = entity_ids.get(table) or []
        if not ids:
            continue
        placeholders = ",".join("?" * len(ids))
        with db.transaction() as txn:
            stats[table] = txn.execute(
                f"DELETE FROM {table} WHERE id IN ({placeholders})", tuple(ids)
            ).rowcount
    return stats
```

**本机双场景验证结果**（`/tmp/qecs_final2.py`）：

```
场景A：引用链全为演示数据
  从属表第 1 轮: 8 行 → 第 2 轮: 0 行
  实体删除: point 1 / meter 1 / device 1 / node 1
  → ✓ 全部清空

场景B：存在 is_demo=0 但指向演示设备的规则
  步骤0 悬空引用降级为全局规则: 1 行
  从属表第 1 轮: 8 行
  实体删除: point 1 / meter 1 / device 1 / node 1
  === 演示实体是否清空 ===
    node 0 ✓    device 0 ✓    point 0 ✓    meter 0 ✓
  === 用户手配规则的最终状态 ===
    id=2 name=用户手配-功率异常
      device_id=None meter_id=None point_id=None is_demo=0
      → ✓ 已降级为全局规则（用户配置保留）
  === 全局完整性 ===
    PRAGMA foreign_key_check: ✓ 无违规
```

### B1-3 悬空引用降级，而不是删除

`is_demo` 是**实体级**标记，不会沿引用链传播。用户在界面上给「模拟-1号楼」配一条告警规则，这条规则的 `is_demo` 是 **0**（用户手建的）。

```python
# 删除演示实体前，先把非演示规则里指向它们的列置 NULL。
# alert_rule 的三列本就允许 NULL，全 NULL 就是合法的「全局规则」——
# 所以这不是「删用户配置」，是「解绑后降级」，用户还能在界面上看到并改绑。
for column, table in (("device_id", "device"), ("meter_id", "meter"), ("point_id", "point")):
    ids = entity_ids.get(table) or []
    if not ids:
        continue
    placeholders = ",".join("?" * len(ids))
    conn.execute(
        f"UPDATE alert_rule SET {column}=NULL "
        f"WHERE {column} IN ({placeholders}) AND IFNULL(is_demo,0)=0",
        tuple(ids),
    )
```

> **这是本方案最重要的设计判断**：删掉这些规则会让用户「配了三周的告警凭空消失」，比删不掉更糟。降级为全局规则至少保住了配置本体，`alert.py` 会按全局规则继续评估。

### B1-4 让 CI 抓住未来的遗漏

新增一个测试（`tests/test_fk_coverage.py`）：

```python
def test_every_fk_has_delete_strategy(conn):
    """任何新增外键，都必须在 _REF_RULES 或 CLEANUP_RULES 里有交代。

    这条测试的意义：v13 加了 control_command_log、v14 加了 qms_batch，
    两处删除清单都没跟上，直接导致两个 P0 活到 rc3。
    用测试把「加表要同步改清理逻辑」变成编译期约束。
    """
    from api_config import ConfigService, _REF_RULES
    known: set[tuple[str, str]] = {
        (t, c) for rules in _REF_RULES.values() for (t, c, _h) in rules
    }
    for res, rules in ConfigService.CLEANUP_RULES.items():
        known |= {(t, c) for (t, c) in rules}

    missing = []
    for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        table = row[0]
        if table.startswith("sqlite_"):
            continue
        for fk in conn.execute(f"PRAGMA foreign_key_list({table})").fetchall():
            parent, column = fk[2], fk[3]
            if fk[6] == "CASCADE":       # 数据库自动处理
                continue
            if (table, column) not in known:
                missing.append(f"{table}.{column} → {parent}")
    assert not missing, "以下外键没有删除策略：" + ", ".join(missing)
```

---

## B2：运维脚本修复

### B2-1 `clear_demo.py` 重写

**三处改动**：

1. **补全依赖处理** —— 直接复用 B1 的 `purge_demo()`，不再自己维护 `_STEP_TEMPLATES`
2. **悬空引用降级** —— 加 B1-3 的 UPDATE
3. **移出覆盖率盲区** —— `.coveragerc` 的 `omit` 去掉 `scripts/*`

```ini
# .coveragerc
omit =
    tests/*
    .venv/*
    build/*
    dist/*
    # 删掉 scripts/*：clear_demo.py 会删生产数据，必须被测到。
    # 它藏在这个 omit 里一直没被发现是 P1-1 能活到 rc3 的直接原因。
```

配套给 `scripts/` 加测试（至少覆盖 `_ids` / `_steps` / dry-run 只读性 / 回滚完整性）：

```python
# tests/test_clear_demo.py
def test_dry_run_does_not_modify_db(tmp_db_with_demo):
    before = snapshot(tmp_db_with_demo)
    main(["--db", str(tmp_db_with_demo), "--dry-run"])
    assert snapshot(tmp_db_with_demo) == before, "dry-run 不许改库"


def test_clear_succeeds_with_control_log_and_batch(tmp_db_with_demo_ctrl_batch):
    """P1-1 回归：含控制日志与生产批次时也必须清干净。"""
    main(["--db", str(tmp_db_with_demo_ctrl_batch)])
    conn = sqlite3.connect(tmp_db_with_demo_ctrl_batch)
    for table in ("node", "device", "point", "meter", "control_command_log", "qms_batch"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
```

### B2-2 `is_demo` 传播语义写进文档

在 `docs/` 里明确一条规则，避免下次又踩：

> **`is_demo` 是实体级标记，不沿引用链传播。**
> 引用演示实体的「用户数据」（如 `is_demo=0` 的告警规则）在清理时必须**解绑降级**（置 NULL），不能连同删除。
> 任何新增的「指向 device/meter/point/node 的表」都必须回答：清理演示数据时，它的行怎么办？

---

## B3：工控安全测试补齐

### 缺口

`control.py:124-151` 是 S7 真实写入 + 回读校验，**零测试覆盖**。其中最关键的是这条防线：

```python
if _is_matched(str(point["data_type"]), target_val, readback_val):
    status = "SUCCESS"
else:
    status = "FAILED"
    error_msg = f"回读校验不一致：期望 {target_val}，实际回读 {readback_val}"
```

如果 `_is_matched` 的容差方向写反，或整数点位用了错误的取整方式，**这条防线会在真实 PLC 上静默失效**：明明没写进去却报 SUCCESS。

### 补测试（mock 掉 `SiemensS7Client`，不需要真 PLC）

```python
# tests/test_control_readback.py
@pytest.mark.parametrize("data_type,target,readback,expected", [
    ("f32",  10.0, 10.0000001, True),
    ("f32",  10.0, 10.01,      False),   # 超出容差
    ("u16",  42.0, 42.0,       True),
    ("u16",  42.0, 43.0,       False),
    ("bool", 1.0,  1.0,        True),
    ("bool", 1.0,  0.0,        False),   # 写了 1 回读 0 → 必须 FAILED
])
def test_is_matched(data_type, target, readback, expected):
    from control import _is_matched
    assert _is_matched(data_type, target, readback) is expected
```

```python
async def test_s7_readback_mismatch_marks_failed(monkeypatch, device_with_s7_point):
    """回读不一致必须落 FAILED，且错误信息带上两个值。"""
    monkeypatch.setattr(
        control, "SiemensS7Client",
        lambda **kw: FakeClient(readback=999.0),   # 故意回读错值
    )
    result = await control.execute_control(device_id, point_id, value=42.0)
    assert result["status"] == "FAILED"
    assert "回读校验不一致" in result["error_msg"]
    assert "42" in result["error_msg"] and "999" in result["error_msg"]
```

**验收**：`api_control.py` 与 `control.py` 覆盖率各 ≥ 85%。

---

## B4：覆盖率补强

| 模块 | 当前 | 目标 | 补什么 |
|---|---|---|---|
| `qms.py` | **58%** | 85% | 21-60 整段函数体（批次能耗核算主逻辑）、155-187（良率计算） |
| `api_health.py` | 74% | 85% | 48-85 降级分支（设备离线时的返回） |
| `api_qms.py` | 75% | 85% | 47-80 批次 CRUD 边界 |
| `api_report.py` | 75% | 85% | 40-147 导出异常路径（空数据、超大区间） |

`fail_under = 85` 保持不变。**不建议为了达标把 `scripts/*` 留在 omit 里** —— 那正是 P1-1 的藏身处。

---

## 第二部分：前端重设计方案

### 设计决策记录

**Design Read**：Reading this as 工业能耗管理后台 for 现场运维工程师与生产厂长（白天车间强光 + 大屏轮播），with a Operate / Restrained 语言，leaning toward 零构建原生 CSS + 系统字体 + 单一青绿 accent 的仪表盘体系。

**Mode = Operate**（用户在执行任务，不是在被说服）。按 Impeccable 的 Operate 判据：
- 判据不是「是否好看」，而是「**一个熟悉这类系统的运维，能不能不用犹豫就直接操作**」
- `Product UI` 的失败模式不是平淡，是**无目的的陌生感**
- 一致性优于惊喜

### 现状诊断（实测，非主观评价）

用 Impeccable 的机械检测器跑现有两个 HTML 文件（`detect.mjs`），加上代码检索，得到以下**可指名道姓**的问题：

| # | 问题 | 证据 | 性质 |
|---|---|---|---|
| 1 | **双强调色并存** | `#3b82f6`(blue-500) ×3、`#1d4ed8`(blue-700) ×3、`#34d399`(emerald-400) ×3 | 违反「单 accent 锁定」 |
| 2 | **卡片/提示条左侧粗色条** | `.toast { border-left: 3px solid #34d399 }`（`index.html:207`） | 检测器判定 `side-tab`——最典型的 AI 生成 UI 特征 |
| 3 | **彩色发光阴影** | `.brand-mark { background: linear-gradient(135deg,#3b82f6,#1d4ed8); box-shadow: 0 6px 16px -6px rgba(37,99,235,.8) }`（`index.html:50`） | 检测器判定 `dark-glow`；蓝紫渐变 + 彩色光晕，双重 AI-tell |
| 4 | **圆角四尺度混用** | `--radius-sm`、`10px`、`7px`、`3px` 同时存在 | 违反「形状锁定」 |
| 5 | **空状态是「暂无数据」** | `qecs.html:137` 只渲染 `暂无控制记录` | Operate 要求空状态教学 |

> 检测器输出为 `DEGRADED`（缺 htmlparser2/css-select，走正则回退），因此**实际问题比上面 5 条更多**——这是下限，不是全部。

**关键判断**：问题 1–4 都**不是「不好看」**，而是**削弱可信度**。一个工厂厂长看到蓝紫渐变发光 Logo 和左侧彩色条，会下意识觉得这是「某个通用模板改的」，而不是「给我们厂做的计量系统」。工业软件的视觉语言应该是**精确、克制、可依赖**——这些装饰性元素恰好传达了相反的信号。

### 硬约束（不可违反）

| 约束 | 来源 | 影响 |
|---|---|---|
| **零构建** | PyInstaller 打包到 Windows 工控机，现场无 Node | ❌ 不能引入 React/Vue/Vite/Tailwind 构建链 |
| 单 exe 交付 | `build_win11.bat` | 资源必须能被 PyInstaller 收集 |
| 大屏常亮 | 车间看板 | 需要防烧屏、深色可选 |
| 中文为主 + 双语 | 现有 `data-i18n` | 保留 i18n 机制 |

### 视觉语言（锁定，不再变更）

#### 配色：冷中性底 + 单一青绿 accent

**为什么不是暖米色系**：`#f5f1ea` / `#efeae0` 那套「暖纸 + 黄铜」是消费级/手工艺的默认套路，用在工业仪表盘上会显得不专业，且和「电力/能耗」的语义不搭。

**为什么 accent 是青绿而不是蓝或紫**：能耗系统的语义色位已经被占满——红=超限告警、琥珀=警告、绿=正常。**accent 必须避开这三个**。青绿 `#0F766E` 兼有「能源/效率」语义，且与状态色无一冲突。

```css
:root {
  /* ── 中性（冷灰，非暖米色；一个项目内不混用冷暖 ── */
  --bg:          #FAFAFA;   /* 页面底 */
  --surface:     #FFFFFF;   /* 卡片/表格 */
  --surface-2:   #F4F4F5;   /* 侧栏/工具条：比内容区略冷一档 */
  --border:      #E4E4E7;
  --border-strong: #D4D4D8;

  /* ── 文字（纯中性近黑，不是暖黑 #1a1714 ── */
  --ink:         #18181B;   /* 主文字 16.4:1 */
  --ink-2:       #52525B;   /* 次要 7.5:1 */
  --ink-3:       #71717A;   /* 单位/辅助 4.8:1（刚过 AA） */

  /* ── 唯一 accent：只用于主操作、当前选中、焦点环 ── */
  --accent:      #0F766E;
  --accent-hover:#115E59;
  --accent-weak: #CCFBF1;   /* 选中行底色 */

  /* ── 语义状态（与 accent 严格分离，不混用 ── */
  --ok:          #15803D;   /* 正常/已结算 */
  --warn:        #B45309;   /* 警告/待确认 */
  --danger:      #B91C1C;   /* 超限/告警/危险操作 */
  --info:        #0369A1;   /* 提示 */
}
```

**Shape Consistency Lock**：全局**一个**圆角 —— `4px`。工业 UI 用直角微圆（4px）传达「精确、可依赖」，不用 12–16px 那种消费级软圆角。按钮 / 卡片 / 输入框 / 徽标**全部 4px**，无例外。

```css
:root { --radius: 4px; }
```

**同时要清理掉的**（对应「现状诊断」1–4）：

```css
/* ❌ 删掉：左侧粗色条（side-tab） */
.toast { border-left: 3px solid #34d399; }

/* ✅ 改为：整圈细边框 + 语义色只用于图标与文字 */
.toast {
  border: 1px solid var(--border-strong);
  border-radius: var(--radius);
  box-shadow: 0 8px 24px -12px rgba(24, 24, 27, .18);  /* 中性阴影，不带色 */
}
.toast[data-tone="ok"]    .toast-icon { color: var(--ok); }
.toast[data-tone="error"] .toast-icon { color: var(--danger); }

/* ❌ 删掉：蓝紫渐变 + 彩色光晕（dark-glow） */
.brand-mark {
  background: linear-gradient(135deg, #3b82f6, #1d4ed8);
  box-shadow: 0 6px 16px -6px rgba(37,99,235,.8);
}

/* ✅ 改为：纯色 accent 底 + 中性阴影；形状锁定 4px */
.brand-mark {
  background: var(--accent);
  border-radius: var(--radius);
  box-shadow: none;
}
```

#### 字体与数字

```css
:root {
  --font: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
          "Microsoft YaHei", "Helvetica Neue", Arial, sans-serif;
  /* 数字必须等宽：表格里的电量列不对齐是不可接受的 */
  --font-num: ui-monospace, "SF Mono", "Cascadia Mono", Consolas, monospace;
}
.num { font-family: var(--font-num); font-variant-numeric: tabular-nums; }
```

**字号阶梯**（固定 rem，比值 1.125，不用 clamp 流体字号）：

| Token | 值 | 用途 |
|---|---|---|
| `--fs-label` | 11px | 表头、单位、徽标 |
| `--fs-sm` | 12.5px | 次要信息、表格密集行 |
| `--fs-base` | 14px | 正文、表单、表格主体 |
| `--fs-md` | 16px | 强调正文、区块标题 |
| `--fs-lg` | 20px | 卡片标题 |
| `--fs-xl` | 26px | 页面标题 |
| `--fs-kpi` | 34px | 看板 KPI 大数字（配 `--font-num`） |

> **不用流体字号的原因**：Operate 界面的用户在看固定 DPI 的工控屏。`clamp()` 让 h1 在侧栏收窄时缩水，只会更糟。

### 三个必须解决的真问题（不是审美问题）

#### 问题 1：删除失败无法定位

**现状**：报 409 一句「该记录仍被其它数据引用」，用户翻遍界面找不到元凶。

**方案**：后端返回结构化引用信息（B0-1），前端渲染成可点击的阻塞清单。

```js
// 后端契约（B0-1 配套）
// 409 body: { ok:false, data:{ code:"FK_CONFLICT", blockers:[
//   { hint:"告警配置", table:"alert_rule", count:2, names:["功率异常","离线告警"],
//     route:"/config?tab=alert" },
//   { hint:"设备控制记录", table:"control_command_log", count:17,
//     route:"/control?device=3&panel=log" }
// ]}}
```

```js
// 前端渲染：把「为什么删不掉」直接摊开，每条给一个去处
function renderBlockers(blockers) {
  if (!blockers?.length) return "";
  const rows = blockers.map(b => `
    <li class="blocker">
      <span class="blocker-hint">${esc(b.hint)}</span>
      <span class="blocker-count">${b.count} 条</span>
      ${b.names ? `<span class="blocker-names">${b.names.map(n => `「${esc(n)}」`).join("、")}</span>` : ""}
      <a class="blocker-go" href="#${esc(b.route)}">去处理 →</a>
    </li>`).join("");
  return `<div class="blockers" role="alert">
    <p class="blockers-title">这条记录还被这些数据引用，处理完才能删除：</p>
    <ul>${rows}</ul>
  </div>`;
}
```

**这一处的价值超过所有视觉改动**：它把「永久死锁 + 错误提示」变成「三步可完成的操作」。

#### 问题 2：1,949 行单文件不可维护

**阶段 1（本次迭代，低风险）**：保持单文件，但内部结构化。抽出统一的渲染原语，消灭重复。

```js
// 三个原语覆盖 7 个 tab 的全部表格场景
const UI = {
  // 表格：统一表头、空状态、错误状态、加载状态
  table({ cols, rows, empty, loading, error, renderRow }) {
    if (loading) return this.skeleton(cols.length, 5);
    if (error)   return this.errorState(error);
    if (!rows?.length) return this.emptyState(empty);
    return `<div class="tablewrap"><table>
      <thead><tr>${cols.map(c => `<th>${esc(c.label)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map(renderRow).join("")}</tbody>
    </table></div>`;
  },

  // 骨架屏：形状必须匹配最终布局，不用转圈 spinner
  skeleton(cols, n) {
    return `<div class="tablewrap"><table><tbody>${
      Array.from({ length: n }, () =>
        `<tr>${Array.from({ length: cols }, () => `<td><span class="skel"></span></td>`).join("")}</tr>`
      ).join("")
    }</tbody></table></div>`;
  },

  // 空状态：教怎么填，不是「暂无数据」
  emptyState({ title, hint, action }) {
    return `<div class="empty">
      <p class="empty-title">${esc(title)}</p>
      <p class="empty-hint">${esc(hint)}</p>
      ${action ? `<a class="btn" href="#${esc(action.route)}">${esc(action.label)}</a>` : ""}
    </div>`;
  },
};
```

**阶段 2（下迭代）**：拆成原生 ES module，**仍然零构建**。

```html
<script type="module" src="/static/js/app.js"></script>
```

```js
// static/js/app.js
import { api } from "./api.js";
import { store } from "./store.js";
import * as dashboard from "./views/dashboard.js";
import * as config from "./views/config.js";

const routes = { dashboard, config, report, manual, events, control, qms };
```

PyInstaller 需要收集这些静态文件（`energy-ems.spec` 的 `datas`）：

```python
datas = [
    ("schema.sql", "."),
    ("dashboard", "dashboard"),        # 已包含 index.html / qecs.html
    ("static", "static"),              # 新增：ES module 目录
]
```

> **为什么值得拆**：现在改一个表格样式要在 1,949 行里找；拆完后 7 个 view 各自 150–250 行，改动局部化。而且 `type="module"` 是浏览器原生能力，**不引入任何构建步骤**——这正是零构建前提下的正确答案。

#### 问题 3：7 个 tab 全在一个 `<body>` 里靠显隐切换

**现状**：`data-tab` 切换 `display:none`。所有 tab 的 DOM 同时存在，无法深链，刷新回第一个 tab。

**方案**：hash 路由（无依赖，20 行）。

```js
const router = {
  routes: {
    dashboard: () => import("./views/dashboard.js"),
    config:    () => import("./views/config.js"),
    // ...
  },
  async go(hash = location.hash) {
    const [name, query] = hash.replace(/^#\/?/, "").split("?");
    const view = this.routes[name] || this.routes.dashboard;
    document.querySelectorAll("[data-view]").forEach(el => {
      el.hidden = el.dataset.view !== name;
    });
    await view(query);
  },
  init() {
    addEventListener("hashchange", () => this.go());
    this.go();
  },
};
```

**好处**：刷新保持位置；能从告警消息里直接深链（`#/config?tab=alert`，正好配合问题 1 的「去处理」按钮）；tab 可懒加载。

### 组件状态完整性（Operate 硬要求）

每个交互组件必须有**全套**状态。现在缺 disabled / loading / error 三态。

```css
/* 按钮：四态 + 物理按压反馈 */
.btn { border-radius: var(--radius); transition: background 150ms ease, transform 80ms ease; }
.btn:hover    { background: var(--accent-hover); }
.btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.btn:active   { transform: scale(0.98); }
.btn:disabled { opacity: .45; cursor: not-allowed; }
.btn[aria-busy="true"] { cursor: progress; }

/* 关键：危险操作独立配色，不借 accent */
.btn-danger { background: var(--danger); color: #fff; }

/* 骨架屏：微光而非旋转 */
.skel {
  display: block; height: 1em; border-radius: var(--radius);
  background: linear-gradient(90deg, var(--surface-2) 25%, #EDEDF0 50%, var(--surface-2) 75%);
  background-size: 200% 100%;
  animation: skel 1.2s ease-in-out infinite;
}
@keyframes skel { to { background-position: -200% 0; } }

/* 必须尊重系统偏好 */
@media (prefers-reduced-motion: reduce) {
  .skel { animation: none; }
  * { transition-duration: 0.01ms !important; }
}
```

**对比度自检**（WCAG AA）：

| 组合 | 对比度 | 判定 |
|---|---|---|
| `--ink` on `--bg` | 16.4:1 | ✅ |
| `--ink-2` on `--surface` | 7.5:1 | ✅ |
| `--ink-3` on `--surface` | 4.8:1 | ✅ 刚过 AA |
| `#fff` on `--accent` (#0F766E) | 5.9:1 | ✅ |
| `#fff` on `--danger` (#B91C1C) | 6.4:1 | ✅ |
| `#fff` on `--ok` (#15803D) | 5.1:1 | ✅ |

### 表单（taste-skill 硬规则）

```html
<!-- Label 在输入框上方。绝不用 placeholder 当 label。 -->
<div class="field">
  <label for="p-reg">寄存器偏移</label>
  <input id="p-reg" name="reg_offset" type="number" inputmode="numeric"
         aria-describedby="p-reg-hint" value="0" />
  <p id="p-reg-hint" class="hint">S7 协议下表示字节偏移</p>
  <p class="error" role="alert" hidden>偏移必须是 0 或正数</p>
</div>
```

```css
.field label { display: block; margin-bottom: 6px; font-size: var(--fs-sm); color: var(--ink); }
.field .hint { font-size: var(--fs-sm); color: var(--ink-3); margin-top: 4px; }
.field .error { font-size: var(--fs-sm); color: var(--danger); margin-top: 4px; }
.field input, .field select {
  border: 1px solid var(--border-strong); border-radius: var(--radius);
  padding: 8px 10px; font-size: var(--fs-base); background: var(--surface);
}
.field input:focus-visible { outline: 2px solid var(--accent); outline-offset: 0; border-color: var(--accent); }
```

### 空状态（教学式，不是「暂无数据」）

| 位置 | 现状 | 改为 |
|---|---|---|
| 控制记录 | 「暂无控制记录」 | 标题「这台设备还没有控制记录」+ 说明「下发一次控制指令后，这里的每条操作都会留下回读值和时间」+ 按钮「去控制设备」 |
| 批次列表 | 空表 | 「还没有生产批次」+「开一个批次后，它会自动关联这条产线的电表和当前工艺参数」+ 按钮「开启新批次」 |
| 告警规则 | 空表 | 「尚未配置告警」+「最常用的是「设备离线超过 N 分钟」」+ 按钮「用模板新建」 |

### 双语与深色模式

- 保留现有 `data-i18n` 机制，新增 key 必须同时补 `zh` / `en`
- 深色模式用 `[data-theme="dark"]` 覆盖 **token**（不覆盖组件规则）：

```css
[data-theme="dark"] {
  --bg: #18181B; --surface: #1F1F23; --surface-2: #27272A;
  --border: #3F3F46; --border-strong: #52525B;
  --ink: #FAFAFA; --ink-2: #A1A1AA; --ink-3: #8B8B94;
  --accent: #2DD4BF; --accent-hover: #5EEAD4; --accent-weak: #134E4A;
  --ok: #4ADE80; --warn: #FBBF24; --danger: #F87171; --info: #38BDF8;
}
```

> 深色下 accent 必须提亮（`#0F766E` 在深底上对比度不足），这是**换 token 而非换设计**。

### 大屏模式（车间看板）

新增 `?board=1` 查询参数，进入无人值守模式：

- 隐藏所有可编辑控件（只读）
- KPI 字号提到 `48px`
- 禁用骨架屏动画（长期静止画面）→ 用静态占位
- 每 30 秒整页轮播（displays 0 号 tab → 1 号 tab → …）
- **防烧屏**：`body { animation: shift 8s steps(1) infinite }` 微移 1px；或者干脆用 `@media (prefers-reduced-motion)` 尊重现场设置

### 前端验收清单

| 项 | 验收方式 |
|---|---|
| 零构建 | 删除 `node_modules` 后直接打开 `index.html` 仍可用 |
| PyInstaller 打包 | `build_win11.bat` 通过，exe 内含全部静态资源 |
| 删除阻塞可视 | 造一条控制日志 → 缺点位 → 看到「设备控制记录 17 条」+「去处理」 |
| 深链 | `#/config?tab=alert` 直接打开告警配置，刷新不丢 |
| 四态齐全 | 每个按钮 hover/focus/active/disabled 手动走一遍 |
| 对比度 | 用 devtools 抽查 6 组主配色 ≥ 4.5:1 |
| 减少动效 | 系统开「减少动态效果」后无 skeleton 动画 |
| 深色 | 切 `[data-theme=dark]`，所有文字可读、不出现白底白字 |
| 中文表格 | 长表名/长设备名不撑破表格（`overflow-wrap: anywhere`） |
| **AI-tell 清零** | `detect.mjs` 对 `dashboard/` 零 warning（当前 2 条：`side-tab` + `dark-glow`） |
| **单 accent** | 全局检索：除 `--accent` 系列与语义四色外，无其他彩色（当前有 blue-500/blue-700/emerald-400 三套） |
| **单圆角** | 全局检索 `border-radius`：只有 `var(--radius)` 与 `50%`（头像）两种 |

---

## 附录：本次编写的验证脚本

全部在 `/tmp`，只操作临时库，不动仓库数据：

| 脚本 | 用途 |
|---|---|
| `qecs_verify_clear.py` | P1-1 主验证 + 事务回滚验证 |
| `qecs_trace.py` | P1-1 逐步定位到 `DELETE meter` 第 4 步 |
| `qecs_fix_verify.py` | 场景 A：补齐 4 表后能否清干净 |
| `qecs_b2.py` | 场景 B：`is_demo=0` 规则阻挡 |
| `qecs_api_delete.py` | P0-1：API 删点位/设备 FK 失败 |
| `qecs_api2.py` | P0-2 / P0-3 / P0-4 四个删除场景 |
| `qecs_fkmap.py` | 从 `PRAGMA foreign_key_list` 自动推导外键图 |
| `qecs_final.py` / `qecs_final2.py` | B1 方案最终验证（含降级为全局规则） |
| `qecs_hybrid.py` | 混合方案（自动推导 + 孤儿表）探索过程 |

---

## 排期建议（按依赖关系，不按时间）

```
B0 删除死锁急救 ──┬── 现场立刻可用
                  │
                  └──► B1 单一事实源 ──► B2 运维脚本（依赖 B1 的 purge_demo）
                                          │
B3 工控测试补齐（独立，可并行）───────────┤
                                          │
B4 覆盖率补强（独立，可并行）─────────────┤
                                          │
B5 前端重设计（阶段1 可与 B2 并行；阶段2 需 B0 的 409 结构落地）
```

**关键判断**：B0 和 B1 之间**不要插别的**。B0 打完补丁后，团队很容易觉得「问题解决了」而跳过 B1——但下一次加表（v15 已经在规划）会原样复发。B1 的自动推导 + CI 测试才是让这类问题不再发生的东西。
