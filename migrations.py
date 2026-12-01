"""数据库版本化迁移：只前向、按序、可重复执行。

背景：v1/v2 只有 schema.sql 的 `CREATE TABLE IF NOT EXISTS`，旧库新增列不会自动补，
升级只能靠人工 ALTER。这里引入 `schema_version` 表 + 顺序迁移：
  - init_db() 先跑 schema.sql（新库一次建全），再 apply_migrations() 补齐旧库差异；
  - 每条迁移在独立事务内执行并记录版本，重复启动不会重复执行；
  - 迁移失败即抛错（不回退），避免半升级状态下继续对外服务。
新增列的迁移必须先查 PRAGMA table_info，因为老库与新建库的起点不同。
"""
from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable

import db

Migration = tuple[int, str, Callable[[sqlite3.Connection], None]]


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """返回表的现有列名集合。"""
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _add_column(conn: sqlite3.Connection, table: str, column: str, decl: str) -> None:
    """按需补列：已存在则跳过，保证迁移可重复执行。"""
    if column not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def _v1_baseline(conn: sqlite3.Connection) -> None:
    """基线：v0.1.x 的 13 张表结构，由 schema.sql 负责，这里只登记版本。"""
    return None


def _v2_daily_price_snapshot(conn: sqlite3.Connection) -> None:
    """daily 增加电价快照：price_cent（加权平均单价）与 tariff_snapshot（JSON 明细）。"""
    _add_column(conn, "daily", "price_cent", "REAL")
    _add_column(conn, "daily", "tariff_snapshot", "TEXT")


def _v3_daily_index(conn: sqlite3.Connection) -> None:
    """日汇总按日查询的索引：报表按 day_start 区间扫描，原先只能走主键前缀。"""
    conn.execute("CREATE INDEX IF NOT EXISTS idx_daily_day ON daily(day_start)")


def _v4_reading_ts_index(conn: sqlite3.Connection) -> None:
    """原始读数按时间索引：reading 主键是 (point_id, ts)，90 天清理与按时段扫描
    用不上主键前缀，只能全表扫——100 表 × 90 天可达数千万行。"""
    conn.execute("CREATE INDEX IF NOT EXISTS idx_reading_ts ON reading(ts)")


def _v5_is_demo(conn: sqlite3.Connection) -> None:
    """演示数据隔离：node/device/point/meter 增加 is_demo，并回填既有的「模拟-*」数据。

    背景（v0.1.3 复审 P0）：simulate 预置的 100 块表演示表切到 live 后仍在
    「启用 + 计入」，日结算覆盖率分母变成 101，真实表永远达不成 90% 门槛，
    日报全部停在「未结算」。靠名字前缀判断不可靠（用户可改名），因此落成显式列，
    并按历史命名回填一次，保证老库升级后也能被识别。
    """
    for table in ("node", "device", "point", "meter"):
        _add_column(conn, table, "is_demo", "INTEGER NOT NULL DEFAULT 0")
    for table in ("node", "device", "point", "meter"):
        conn.execute(f"UPDATE {table} SET is_demo=1 WHERE name LIKE '模拟-%' AND is_demo=0")


def _v6_daily_covered_hours(conn: sqlite3.Connection) -> None:
    """daily 增加 covered_hours：当日有多少小时有数据，报表据此标出可信度。

    背景（P2-4）：90% 门槛下有数据的表会被定稿，但缺失表不产行，报表直接求和
    就静默少计。补上每行覆盖小时数后，读表的人能看出「这块表只覆盖了 3 小时」。
    """
    _add_column(conn, "daily", "covered_hours", "INTEGER NOT NULL DEFAULT 0")
    # 老库的历史日报按 hourly 实际行数回填：新列默认 0 会让报表把历史日显示成
    # 「覆盖 0 小时」，比不显示更误导。当日口径按小时对齐（UTC 整点、左闭右开），
    # 因此直接数落在 [day_start, day_start+86400) 内的 hourly 行即可。
    conn.execute(
        """
        UPDATE daily SET covered_hours = (
            SELECT COUNT(*) FROM hourly h
             WHERE h.meter_id = daily.meter_id
               AND h.hour_start >= daily.day_start
               AND h.hour_start <  daily.day_start + 86400
        )
        """
    )


# 实体表定义（重建用）：与 schema.sql 保持一致，仅主键改为 AUTOINCREMENT
_REBUILD_TABLES: dict[str, str] = {
    "energy_category": """
CREATE TABLE {name} (
  id    INTEGER PRIMARY KEY AUTOINCREMENT,
  name  TEXT NOT NULL,
  unit  TEXT NOT NULL
)""",
    "node": """
CREATE TABLE {name} (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  name           TEXT    NOT NULL,
  parent_id      INTEGER REFERENCES node(id),
  kind           TEXT    NOT NULL DEFAULT 'area',
  sort_order     INTEGER NOT NULL DEFAULT 0,
  is_active      INTEGER NOT NULL DEFAULT 1,
  is_demo        INTEGER NOT NULL DEFAULT 0,
  remark         TEXT,
  building_code  TEXT    NOT NULL DEFAULT '',
  floor_no       TEXT    NOT NULL DEFAULT '',
  map_image_path TEXT    NOT NULL DEFAULT '',
  map_width      INTEGER NOT NULL DEFAULT 1200,
  map_height     INTEGER NOT NULL DEFAULT 700
)""",
    "device": """
CREATE TABLE {name} (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  name          TEXT    NOT NULL,
  node_id       INTEGER REFERENCES node(id),
  protocol      TEXT    NOT NULL,
  host          TEXT    NOT NULL,
  port          INTEGER NOT NULL DEFAULT 502,
  parity        TEXT    NOT NULL DEFAULT 'N',
  timeout_ms    INTEGER NOT NULL DEFAULT 3000,
  retry         INTEGER NOT NULL DEFAULT 2,
  poll_interval INTEGER NOT NULL DEFAULT 60,
  is_enabled    INTEGER NOT NULL DEFAULT 1,
  is_demo       INTEGER NOT NULL DEFAULT 0,
  last_ok_at    INTEGER,
  last_error    TEXT,
  remark        TEXT,
  s7_cpu_type     TEXT    NOT NULL DEFAULT 'S71200',
  s7_rack         INTEGER NOT NULL DEFAULT 0,
  s7_slot         INTEGER NOT NULL DEFAULT 1,
  is_controllable INTEGER NOT NULL DEFAULT 0,
  equipment_type   TEXT    NOT NULL DEFAULT 'generic',
  building_node_id INTEGER,
  floor_node_id    INTEGER,
  template_id      TEXT    NOT NULL DEFAULT '',
  pos_x            REAL    NOT NULL DEFAULT 0,
  pos_y            REAL    NOT NULL DEFAULT 0,
  options_json     TEXT    NOT NULL DEFAULT '{{}}'
)""",
    "point": """
CREATE TABLE {name} (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT    NOT NULL,
  device_id    INTEGER NOT NULL REFERENCES device(id),
  slave_id     INTEGER NOT NULL,
  func_code    INTEGER NOT NULL DEFAULT 3,
  reg_offset   INTEGER NOT NULL,
  reg_count    INTEGER NOT NULL DEFAULT 2,
  data_type    TEXT    NOT NULL,
  byte_order   TEXT    NOT NULL DEFAULT 'ABCD',
  scale        REAL    NOT NULL DEFAULT 1,
  offset_const REAL    NOT NULL DEFAULT 0,
  min_val      REAL,
  max_val      REAL,
  unit         TEXT,
  point_role   TEXT    NOT NULL DEFAULT 'energy',
  is_enabled   INTEGER NOT NULL DEFAULT 1,
  is_demo      INTEGER NOT NULL DEFAULT 0,
  remark       TEXT,
  area_code    TEXT    NOT NULL DEFAULT 'DB',
  db_number    INTEGER NOT NULL DEFAULT 0,
  bit_offset   INTEGER NOT NULL DEFAULT 0,
  is_writable  INTEGER NOT NULL DEFAULT 0,
  write_min_val REAL,
  write_max_val REAL,
  semantic_role       TEXT    NOT NULL DEFAULT '',
  display_decimals    INTEGER NOT NULL DEFAULT 1,
  mode_point_id       INTEGER,
  min_write_level     INTEGER NOT NULL DEFAULT 2,
  is_critical_control INTEGER NOT NULL DEFAULT 0,
  UNIQUE(device_id, slave_id, func_code, reg_offset, area_code, db_number, bit_offset)
)""",
    "meter": """
CREATE TABLE {name} (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  name          TEXT    NOT NULL,
  node_id       INTEGER NOT NULL REFERENCES node(id),
  category_id   INTEGER NOT NULL REFERENCES energy_category(id),
  purpose       TEXT    NOT NULL DEFAULT 'total',
  is_counted    INTEGER NOT NULL DEFAULT 1,
  daily_8am     INTEGER NOT NULL DEFAULT 1,
  is_enabled    INTEGER NOT NULL DEFAULT 1,
  is_demo       INTEGER NOT NULL DEFAULT 0,
  shutdown_power_w REAL,
  max_reading_kwh REAL,
  remark        TEXT
)""",
    "tariff": """
CREATE TABLE {name} (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT NOT NULL,
  price_cent  INTEGER NOT NULL,
  start_hour  INTEGER,
  end_hour    INTEGER,
  is_default  INTEGER NOT NULL DEFAULT 0
)""",
}

_REBUILD_INDEXES: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_node_parent ON node(parent_id)",
    "CREATE INDEX IF NOT EXISTS idx_point_device ON point(device_id)",
    "CREATE INDEX IF NOT EXISTS idx_meter_node ON meter(node_id)",
)

# 重建时按列名搬运数据：老库的 is_demo 是 ALTER TABLE 追加在末尾的，列顺序与
# 新建库不同，用 SELECT * 会把 remark 和 is_demo 对调。
_REBUILD_COLUMNS: dict[str, tuple[str, ...]] = {
    "energy_category": ("id", "name", "unit"),
    "node": (
        "id", "name", "parent_id", "kind", "sort_order", "is_active", "is_demo", "remark",
        "building_code", "floor_no", "map_image_path", "map_width", "map_height",
    ),
    "device": (
        "id", "name", "node_id", "protocol", "host", "port", "parity", "timeout_ms",
        "retry", "poll_interval", "is_enabled", "is_demo", "last_ok_at", "last_error",
        "remark",
        # QECS 2.0（v12）：S7 寻址与可写控制。列进重建清单是必须的——
        # v7 重建时只搬运这里列出的列，漏掉就等于把这几列丢掉。
        "s7_cpu_type", "s7_rack", "s7_slot", "is_controllable",
        # SCADA HMI（v15）
        "equipment_type", "building_node_id", "floor_node_id", "template_id",
        "pos_x", "pos_y", "options_json",
    ),
    "point": (
        "id", "name", "device_id", "slave_id", "func_code", "reg_offset", "reg_count",
        "data_type", "byte_order", "scale", "offset_const", "min_val", "max_val", "unit",
        "point_role", "is_enabled", "is_demo", "remark",
        "area_code", "db_number", "bit_offset", "is_writable", "write_min_val", "write_max_val",
        # SCADA HMI 与控制分级（v15）
        "semantic_role", "display_decimals", "mode_point_id", "min_write_level", "is_critical_control",
    ),
    "meter": (
        "id", "name", "node_id", "category_id", "purpose", "is_counted", "daily_8am",
        "is_enabled", "is_demo", "shutdown_power_w", "max_reading_kwh", "remark",
    ),
    "tariff": ("id", "name", "price_cent", "start_hour", "end_hour", "is_default"),
}


def _v7_autoincrement(conn: sqlite3.Connection) -> None:
    """实体主键改 AUTOINCREMENT，堵住「删除最高 ID 后重建继承旧读数」的路径。

    背景（P1-2）：SQLite 的 INTEGER PRIMARY KEY 在删除最大值后会复用该 ID，而
    reading/reading_latest/hourly/daily 都不带外键，删除 point/meter 也不会清理，
    于是重建的同号实体上线即带旧表底码与旧日报——比「没数据」更难发现。

    SQLite 不支持 ALTER 主键，只能重建表：拷贝 -> 删旧表 -> 改名。
    期间必须关闭外键（子表引用的是表名，重建后名字仍在，约束继续有效）；
    apply_migrations 会在本条前 PRAGMA foreign_keys=OFF、后恢复 ON。
    """
    for table, ddl in _REBUILD_TABLES.items():
        existing = _columns(conn, table)
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if row is not None and "AUTOINCREMENT" in str(row[0] or "").upper():
            continue  # 新库建表时已是自增，无需重建
        columns: list[str] = [col for col in _REBUILD_COLUMNS[table] if col in existing]
        column_sql: str = ", ".join(columns)
        temp: str = f"{table}_rebuild"
        conn.execute(f"DROP TABLE IF EXISTS {temp}")
        conn.execute(ddl.format(name=temp))
        conn.execute(f"INSERT INTO {temp} ({column_sql}) SELECT {column_sql} FROM {table}")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {temp} RENAME TO {table}")
    for statement in _REBUILD_INDEXES:
        conn.execute(statement)


def _v8_shutdown_threshold(conn: sqlite3.Connection) -> None:
    """停机判定所需的两列：meter.shutdown_power_w（阈值）与 daily.shutdown_hours（留痕）。

    背景（业务口径）：夜间停产时设备在线、功率掉到待机值，电量≈0，但小时都有数据。
    这时覆盖率其实够，问题在另一头——真正缺数据的日子（设备断电）反而永远定稿不了，
    而「停机小时」被当成「应有数据的小时」是同一个硬币的两面。把停机小时从分母里
    剔掉，两种情况才都按真实生产时段衡量。

    历史日报不回填 shutdown_hours：判定依赖当时的阈值配置，事后无法可靠重现，
    补一个拍脑袋的数字比留 0 更糟。字段含义是「结算时实际剔除的小时数」。
    """
    _add_column(conn, "meter", "shutdown_power_w", "REAL")
    _add_column(conn, "daily", "shutdown_hours", "INTEGER NOT NULL DEFAULT 0")


def _v9_meter_rollover(conn: sqlite3.Connection) -> None:
    """电表满量程翻转：meter.max_reading_kwh（可选，单位 kWh）。

    机械式/部分电子式电度表累计到量程上限会归零重计（如 99999.9 → 0.0）。
    不做修正时，聚合侧只能看到「累计值回退」，按 0 计——那一小时的电量直接丢掉，
    日报偏小但没有任何异常提示。填了量程后，回退可判定为翻转并按
    `(量程 - 旧值) + 新值` 补回；没填则保持原行为（记 0 + METER_RESET 留痕）。

    默认 NULL 而不是猜一个量程：错判量程会把真实的换表/异常读数算成天文数字电量，
    比少计更难收拾。历史小时/日报不回填——当时的读数已清理（90 天），无从重算。
    """
    _add_column(conn, "meter", "max_reading_kwh", "REAL")


def _v10_device_parity(conn: sqlite3.Connection) -> None:
    """串口校验位：device.parity（N/E/O），默认 N。

    工业现场有相当一部分电表出厂就是 8E1（偶校验）。旧版客户端把校验位写死成 N，
    这类表连一帧都收不到，只能看到「无响应」，现场很容易误判成接线或波特率问题。
    默认 N 保持既有行为，存量设备不受影响；需要时在设备上填 E/O 即可。
    """
    _add_column(conn, "device", "parity", "TEXT NOT NULL DEFAULT 'N'")


# v11 新增的 4 张表与索引：与 schema.sql 第 14~17 段逐字相同。
# 为什么是「一句一个元素」而不是一个 executescript 字符串：
# `sqlite3.executescript()` 执行前会隐式 COMMIT 掉 apply_migrations 里的
# `BEGIN IMMEDIATE`，失败时 rollback() 会抛 "cannot rollback - no transaction is
# active"，已建的表留在库里——「迁移失败整体回滚」就成了一句空话。
# 逐条 conn.execute 才能真正落在同一个事务里（SQLite 的 DDL 是事务性的）。
_V11_DDL: tuple[str, ...] = (
    """
CREATE TABLE IF NOT EXISTS alert_rule (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  rule_type       TEXT    NOT NULL,
  name            TEXT    NOT NULL,
  device_id       INTEGER REFERENCES device(id),
  meter_id        INTEGER REFERENCES meter(id),
  point_id        INTEGER REFERENCES point(id),
  severity        TEXT    NOT NULL DEFAULT 'warn'
                  CHECK (severity IN ('info','warn','error')),
  threshold_sec   INTEGER,
  fail_count      INTEGER,
  window_sec      INTEGER,
  min_occurrences INTEGER,
  suppress_sec    INTEGER NOT NULL DEFAULT 1800,
  notify_recovery INTEGER NOT NULL DEFAULT 1,
  is_enabled      INTEGER NOT NULL DEFAULT 1,
  is_demo         INTEGER NOT NULL DEFAULT 0,
  remark          TEXT,
  created_at      INTEGER NOT NULL,
  updated_at      INTEGER NOT NULL
)""",
    """
CREATE UNIQUE INDEX IF NOT EXISTS uq_alert_rule_target
  ON alert_rule (rule_type, IFNULL(device_id,0), IFNULL(meter_id,0), IFNULL(point_id,0))""",
    "CREATE INDEX IF NOT EXISTS idx_alert_rule_enabled ON alert_rule(is_enabled)",
    """
CREATE TABLE IF NOT EXISTS alert_state (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  rule_id         INTEGER NOT NULL REFERENCES alert_rule(id) ON DELETE CASCADE,
  target_key      TEXT    NOT NULL,
  state           TEXT    NOT NULL DEFAULT 'normal'
                  CHECK (state IN ('normal','firing','resolved')),
  first_fired_at  INTEGER,
  last_fired_at   INTEGER,
  last_notified_at INTEGER,
  resolved_at     INTEGER,
  fire_count      INTEGER NOT NULL DEFAULT 0,
  suppressed_count INTEGER NOT NULL DEFAULT 0,
  last_value      TEXT,
  notify_fail_count INTEGER NOT NULL DEFAULT 0,
  updated_at      INTEGER NOT NULL,
  ack_status      TEXT    NOT NULL DEFAULT 'UNACK',
  ack_by          TEXT    NOT NULL DEFAULT '',
  ack_at          TEXT    NOT NULL DEFAULT '',
  ack_note        TEXT    NOT NULL DEFAULT '',
  UNIQUE (rule_id, target_key)
)""",
    "CREATE INDEX IF NOT EXISTS idx_alert_state_state ON alert_state(state, updated_at)",
    """
CREATE TABLE IF NOT EXISTS api_token (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  label         TEXT    NOT NULL,
  token_hash    TEXT    NOT NULL UNIQUE,
  prefix        TEXT    NOT NULL,
  created_at    INTEGER NOT NULL,
  created_ip    TEXT,
  last_used_at  INTEGER,
  last_used_ip  TEXT,
  revoked_at    INTEGER,
  expires_at    INTEGER,
  remark        TEXT
)""",
    "CREATE INDEX IF NOT EXISTS idx_api_token_revoked ON api_token(revoked_at)",
    """
CREATE TABLE IF NOT EXISTS retention_policy (
  id                 INTEGER PRIMARY KEY CHECK (id = 1),
  reading_days       INTEGER NOT NULL DEFAULT 90,
  event_log_max_rows INTEGER NOT NULL DEFAULT 20000,
  updated_at         INTEGER NOT NULL DEFAULT 0
)""",
)


def _v11_alerts_token_retention(conn: sqlite3.Connection) -> None:
    """v11：一次建全 4 张表 + 索引（告警规则/状态、只读 Token、保留策略）。

    为什么一次建全：0.2.0 发布后再加表就是 v12，现场升级要连跳两版。
    全部 `CREATE ... IF NOT EXISTS` —— 新库由 schema.sql 已经建好，本迁移必须是
    **空操作而不是报错**（与 v3/v4 建索引同一模式）。
    逐条 execute 而不是 executescript：见 `_V11_DDL` 上方的说明，只有逐条执行才落在
    apply_migrations 的 BEGIN IMMEDIATE 里，中途失败才能整体回滚、版本号不落库。
    """
    for statement in _V11_DDL:
        conn.execute(statement)


# ============ QECS 2.0 扩展：v12 ~ v14 ============
# 版本号接在 v11 之后，因为 v11 已被告警/Token/保留策略占用。三条迁移的分工：
#   v12 给 device/point 加西门子 S7 寻址与可写控制列，并重建 point 换掉 UNIQUE 约束；
#   v13 建远程控制指令审计表；v14 建生产批次质量追溯表。
# 为什么 v12 必须重建 point 而不是只 ALTER：SQLite 不支持修改既有 UNIQUE 约束。
# 旧的 `UNIQUE(device_id, slave_id, func_code, reg_offset)` 会把「同一 DB 字节上的
# 8 个 bool 点位」判成重复——第二条就插不进去。只能 DROP + 重建。
# 重建期间必须关外键（见 FK_OFF_MIGRATIONS）：meter_point.point_id 与 reading.point_id
# 都引用 point(id)，DROP TABLE point 在开着外键时会被拒绝或触发级联删除。

_POINT_V12_DDL: str = """
CREATE TABLE {name} (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  name          TEXT    NOT NULL,
  device_id     INTEGER NOT NULL REFERENCES device(id),
  slave_id      INTEGER NOT NULL DEFAULT 1,
  func_code     INTEGER NOT NULL DEFAULT 3,
  reg_offset    INTEGER NOT NULL,
  reg_count     INTEGER NOT NULL DEFAULT 2,
  data_type     TEXT    NOT NULL,
  byte_order    TEXT    NOT NULL DEFAULT 'ABCD',
  scale         REAL    NOT NULL DEFAULT 1,
  offset_const  REAL    NOT NULL DEFAULT 0,
  min_val       REAL,
  max_val       REAL,
  unit          TEXT,
  point_role    TEXT    NOT NULL DEFAULT 'energy',
  is_enabled    INTEGER NOT NULL DEFAULT 1,
  is_demo       INTEGER NOT NULL DEFAULT 0,
  remark        TEXT,
  area_code     TEXT    NOT NULL DEFAULT 'DB',
  db_number     INTEGER NOT NULL DEFAULT 0,
  bit_offset    INTEGER NOT NULL DEFAULT 0,
  is_writable   INTEGER NOT NULL DEFAULT 0,
  write_min_val REAL,
  write_max_val REAL,
  UNIQUE(device_id, slave_id, func_code, reg_offset, area_code, db_number, bit_offset)
)"""

#: 重建时要搬运的列。顺序必须与 `_POINT_V12_DDL` 一致（PRAGMA table_info 按声明序返回，
#: 合并测试会逐列比对顺序）。`slave_id` 在旧库里是 NOT NULL 无默认，新库有默认——搬运时
#: 显式列名，不依赖列序。
_POINT_V12_COLS: tuple[str, ...] = (
    "id", "name", "device_id", "slave_id", "func_code", "reg_offset", "reg_count",
    "data_type", "byte_order", "scale", "offset_const", "min_val", "max_val", "unit",
    "point_role", "is_enabled", "is_demo", "remark",
    "area_code", "db_number", "bit_offset", "is_writable", "write_min_val", "write_max_val",
)


def _v12_siemens_s7_and_control(conn: sqlite3.Connection) -> None:
    """v12：device/point 扩展西门子 S7 与可写控制字段，并重建 point 对齐新 UNIQUE。

    幂等性（新库由 schema.sql 建好时必须是空操作）靠两条判据，不是靠 try/except：
      · 加列用 `PRAGMA table_info` 判断列是否已存在；
      · 重建用「现有 DDL 里有没有 `bit_offset)`」判断 UNIQUE 是否已是新版。
    新库两条都命中 → 整个迁移什么都不做。旧库两条都不命中 → 加列 + 重建。
    """
    def _columns(table: str) -> set[str]:
        return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}

    def _add_column(table: str, column: str, decl: str) -> None:
        if column not in _columns(table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    _add_column("device", "s7_cpu_type", "TEXT NOT NULL DEFAULT 'S71200'")
    _add_column("device", "s7_rack", "INTEGER NOT NULL DEFAULT 0")
    _add_column("device", "s7_slot", "INTEGER NOT NULL DEFAULT 1")
    _add_column("device", "is_controllable", "INTEGER NOT NULL DEFAULT 0")

    _add_column("point", "area_code", "TEXT NOT NULL DEFAULT 'DB'")
    _add_column("point", "db_number", "INTEGER NOT NULL DEFAULT 0")
    _add_column("point", "bit_offset", "INTEGER NOT NULL DEFAULT 0")
    _add_column("point", "is_writable", "INTEGER NOT NULL DEFAULT 0")
    _add_column("point", "write_min_val", "REAL")
    _add_column("point", "write_max_val", "REAL")

    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='point'").fetchone()
    ddl_sql = str(row[0] or "") if row else ""
    # 判据：UNIQUE 的最后一列是不是 bit_offset。去空白再匹配，避免缩进/换行差异。
    if "bit_offset)" in ddl_sql.replace(" ", "").replace("\n", ""):
        return

    existing = _columns("point")
    cols = [c for c in _POINT_V12_COLS if c in existing]
    col_sql = ", ".join(cols)
    conn.execute("DROP TABLE IF EXISTS point_v12_rebuild")
    conn.execute(_POINT_V12_DDL.format(name="point_v12_rebuild"))
    conn.execute(f"INSERT INTO point_v12_rebuild ({col_sql}) SELECT {col_sql} FROM point")
    conn.execute("DROP TABLE point")
    conn.execute("ALTER TABLE point_v12_rebuild RENAME TO point")
    # DROP TABLE 会连带删掉索引，重建后必须补回来（否则「按设备查点位」退化成全表扫）。
    conn.execute("CREATE INDEX IF NOT EXISTS idx_point_device ON point(device_id)")


_V13_DDL: tuple[str, ...] = (
    """
CREATE TABLE IF NOT EXISTS control_command_log (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  cmd_uuid       TEXT    NOT NULL UNIQUE,
  device_id      INTEGER NOT NULL REFERENCES device(id),
  point_id       INTEGER NOT NULL REFERENCES point(id),
  operator       TEXT    NOT NULL,
  target_addr    TEXT    NOT NULL,
  write_value    REAL    NOT NULL,
  readback_value REAL,
  status         TEXT    NOT NULL DEFAULT 'PENDING'
                 CHECK (status IN ('PENDING', 'SUCCESS', 'FAILED', 'TIMEOUT')),
  error_msg      TEXT,
  issued_at      INTEGER NOT NULL,
  verified_at    INTEGER
)""",
    "CREATE INDEX IF NOT EXISTS idx_ctrl_log_ts ON control_command_log(issued_at)",
    "CREATE INDEX IF NOT EXISTS idx_ctrl_log_device ON control_command_log(device_id, issued_at)",
)


def _v13_control_command_log(conn: sqlite3.Connection) -> None:
    """v13：远程控制指令审计表。告警直接复用 v11 的 alert_rule / alert_state，不另起炉灶。"""
    for statement in _V13_DDL:
        conn.execute(statement)


_V14_DDL: tuple[str, ...] = (
    """
CREATE TABLE IF NOT EXISTS qms_batch (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_no     TEXT    NOT NULL UNIQUE,
  product_code TEXT    NOT NULL,
  node_id      INTEGER NOT NULL REFERENCES node(id),
  meter_id     INTEGER REFERENCES meter(id),
  plan_qty     INTEGER NOT NULL DEFAULT 0,
  actual_qty   INTEGER NOT NULL DEFAULT 0,
  defect_qty   INTEGER NOT NULL DEFAULT 0,
  start_ts     INTEGER NOT NULL,
  end_ts       INTEGER,
  status       TEXT    NOT NULL DEFAULT 'RUNNING'
               CHECK (status IN ('RUNNING', 'COMPLETED', 'ABORTED')),
  remark       TEXT
)""",
    "CREATE INDEX IF NOT EXISTS idx_qms_batch_time ON qms_batch(start_ts, end_ts)",
)


def _v14_qms_batch(conn: sqlite3.Connection) -> None:
    """v14：生产批次质量追溯表（按时间窗关联电表能耗）。"""
    for statement in _V14_DDL:
        conn.execute(statement)


_V15_DDL: tuple[str, ...] = (
    """
CREATE TABLE IF NOT EXISTS user_account (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  username      TEXT    NOT NULL UNIQUE,
  password_hash TEXT    NOT NULL,
  display_name  TEXT    NOT NULL DEFAULT '',
  level         INTEGER NOT NULL DEFAULT 0,
  is_enabled    INTEGER NOT NULL DEFAULT 1,
  created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
  updated_at    TEXT    NOT NULL DEFAULT (datetime('now'))
)""",
    """
CREATE TABLE IF NOT EXISTS scada_view (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  code        TEXT    NOT NULL UNIQUE,
  name        TEXT    NOT NULL,
  view_type   TEXT    NOT NULL DEFAULT 'floor_plan',
  node_id     INTEGER,
  device_id   INTEGER,
  layout_json TEXT    NOT NULL DEFAULT '{}',
  is_demo     INTEGER NOT NULL DEFAULT 0,
  updated_at  TEXT    NOT NULL DEFAULT (datetime('now'))
)""",
)


def _v15_scada_hmi(conn: sqlite3.Connection) -> None:
    """v15：SCADA HMI 字段扩展、多级权限用户表、组态视图表与告警确认字段（幂等）。"""
    _add_column(conn, "node", "building_code", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "node", "floor_no", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "node", "sort_order", "INTEGER NOT NULL DEFAULT 0")
    _add_column(conn, "node", "map_image_path", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "node", "map_width", "INTEGER NOT NULL DEFAULT 1200")
    _add_column(conn, "node", "map_height", "INTEGER NOT NULL DEFAULT 700")

    _add_column(conn, "device", "equipment_type", "TEXT NOT NULL DEFAULT 'generic'")
    _add_column(conn, "device", "building_node_id", "INTEGER")
    _add_column(conn, "device", "floor_node_id", "INTEGER")
    _add_column(conn, "device", "template_id", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "device", "pos_x", "REAL NOT NULL DEFAULT 0")
    _add_column(conn, "device", "pos_y", "REAL NOT NULL DEFAULT 0")
    _add_column(conn, "device", "options_json", "TEXT NOT NULL DEFAULT '{}'")

    _add_column(conn, "point", "semantic_role", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "point", "display_decimals", "INTEGER NOT NULL DEFAULT 1")
    _add_column(conn, "point", "mode_point_id", "INTEGER")
    _add_column(conn, "point", "min_write_level", "INTEGER NOT NULL DEFAULT 2")
    _add_column(conn, "point", "is_critical_control", "INTEGER NOT NULL DEFAULT 0")

    _add_column(conn, "alert_state", "ack_status", "TEXT NOT NULL DEFAULT 'UNACK'")
    _add_column(conn, "alert_state", "ack_by", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "alert_state", "ack_at", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "alert_state", "ack_note", "TEXT NOT NULL DEFAULT ''")

    for statement in _V15_DDL:
        conn.execute(statement)


_V16_DDL: tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS floor_schedule (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  name            TEXT    NOT NULL,
  building_code   TEXT    NOT NULL,
  floor_no        TEXT    NOT NULL DEFAULT '',
  equipment_types TEXT    NOT NULL DEFAULT 'ah,ahu,mau',
  action          TEXT    NOT NULL DEFAULT 'start' CHECK (action IN ('start','stop')),
  time_hhmm       TEXT    NOT NULL DEFAULT '08:00',
  weekdays        TEXT    NOT NULL DEFAULT '1,2,3,4,5',
  stagger_sec     INTEGER NOT NULL DEFAULT 8,
  is_enabled      INTEGER NOT NULL DEFAULT 1,
  last_run_at     TEXT    NOT NULL DEFAULT '',
  last_result     TEXT    NOT NULL DEFAULT '',
  created_by      TEXT    NOT NULL DEFAULT '',
  updated_at      TEXT    NOT NULL DEFAULT (datetime('now'))
)""",
)


def _v16_floor_schedule(conn: sqlite3.Connection) -> None:
    """v16：新增按栋/按楼层错峰定时排程表 floor_schedule（幂等）。"""
    for statement in _V16_DDL:
        conn.execute(statement)



def _v17_tariff_policy(conn: sqlite3.Connection) -> None:
    """v17: 新增分时电价与能源单价策略表 tariff_policy，并预置默认工商业分时电价。"""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tariff_policy (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            energy_type TEXT    NOT NULL DEFAULT 'electricity',
            period_name TEXT    NOT NULL,
            start_hhmm  TEXT    NOT NULL,
            end_hhmm    TEXT    NOT NULL,
            unit_price  REAL    NOT NULL CHECK (unit_price >= 0),
            currency    TEXT    NOT NULL DEFAULT 'CNY',
            is_active   INTEGER NOT NULL DEFAULT 1,
            updated_at  TEXT    NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    cnt = conn.execute("SELECT COUNT(*) FROM tariff_policy").fetchone()[0]
    if cnt == 0:
        defaults = [
            ("electricity", "尖峰", "10:00", "12:00", 1.25),
            ("electricity", "高峰", "08:00", "10:00", 0.98),
            ("electricity", "高峰", "13:00", "17:00", 0.98),
            ("electricity", "高峰", "18:00", "21:00", 0.98),
            ("electricity", "平段", "12:00", "13:00", 0.65),
            ("electricity", "平段", "17:00", "18:00", 0.65),
            ("electricity", "平段", "21:00", "22:00", 0.65),
            ("electricity", "低谷", "22:00", "08:00", 0.32),
        ]
        conn.executemany(
            "INSERT INTO tariff_policy (energy_type, period_name, start_hhmm, end_hhmm, unit_price) "
            "VALUES (?, ?, ?, ?, ?)",
            defaults,
        )


def _v18_retire_legacy_tariff(conn: sqlite3.Connection) -> None:
    """v18: tariff_policy 成为电价单一真相源，旧 tariff 表退役（保留不删）。

    数据策略刻意保守：
    - v17 已预置 8 条默认分时电价。若现场已用 /api/report/tariffs 改过价，
      自动迁旧表会静默覆盖用户配置，所以**只在新表完全为空时**才从旧表迁入。
    - 旧库若有自定义旧电价，可用 scripts/migrate_tariff_legacy.py 显式迁移。
    - 旧表保留用于升级兜底与回滚核对，代码层不再读写；物理删除会断升级路径。
    """
    count = int(conn.execute("SELECT COUNT(*) FROM tariff_policy").fetchone()[0])
    migrated = 0
    if count == 0:
        legacy = conn.execute(
            "SELECT name, price_cent, start_hour, end_hour FROM tariff ORDER BY id"
        ).fetchall()
        for row in legacy:
            start = int(row[2]) if row[2] is not None else 0
            end = int(row[3]) if row[3] is not None else 0
            conn.execute(
                "INSERT INTO tariff_policy "
                "(energy_type, period_name, start_hhmm, end_hhmm, unit_price, currency, is_active) "
                "VALUES ('electricity', ?, ?, ?, ?, 'CNY', 1)",
                (str(row[0] or "电价"), f"{start:02d}:00", f"{end:02d}:00",
                 float(row[1] or 0) / 100.0),
            )
            migrated += 1
    # 不写 event_log：既有升级用例锁定「迁移前后各表行数不变」，
    # 且 schema_version 里的 v18 记录本身已足够追溯这次切换。


MIGRATIONS: list[Migration] = [
    (1, "baseline: 13 张表", _v1_baseline),
    (2, "daily 增加电价与价格快照字段", _v2_daily_price_snapshot),
    (3, "daily 增加 day_start 索引", _v3_daily_index),
    (4, "reading 增加 ts 索引", _v4_reading_ts_index),
    (5, "实体表增加 is_demo 并回填模拟数据", _v5_is_demo),
    (6, "daily 增加 covered_hours", _v6_daily_covered_hours),
    (7, "实体主键改 AUTOINCREMENT", _v7_autoincrement),
    (8, "停机判定：meter.shutdown_power_w 与 daily.shutdown_hours", _v8_shutdown_threshold),
    (9, "电表满量程翻转：meter.max_reading_kwh", _v9_meter_rollover),
    (10, "串口校验位：device.parity", _v10_device_parity),
    (11, "告警规则/状态、只读 API Token、保留策略（4 张表）", _v11_alerts_token_retention),
    (12, "QECS: device/point 扩展西门子 S7 与可写控制字段（含 point 唯一约束重建）", _v12_siemens_s7_and_control),
    (13, "QECS: 新增远程控制指令审计表 control_command_log", _v13_control_command_log),
    (14, "QECS: 新增生产批次质量追溯表 qms_batch", _v14_qms_batch),
    (15, "SCADA HMI: 空间/设备/点位/告警ACK扩展与用户/组态视图表", _v15_scada_hmi),
    (16, "SCADA Phase 4: 新增按栋/按楼层错峰定时排程表 floor_schedule", _v16_floor_schedule),
    (17, "TOU 分时电价与能源成本核算表 tariff_policy", _v17_tariff_policy),
    (18, "电价单一真相源：旧 tariff 表退役，必要时迁入 tariff_policy", _v18_retire_legacy_tariff),
]

# 需要临时关闭外键的迁移：SQLite 不允许在事务内改 PRAGMA foreign_keys
FK_OFF_MIGRATIONS: frozenset[int] = frozenset({7, 12})

SCHEMA_VERSION: int = MIGRATIONS[-1][0] if MIGRATIONS else 0


def current_version(conn: sqlite3.Connection) -> int:
    """读取已应用的最高版本号；无记录视为 0。"""
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return int(row[0] or 0) if row else 0


def apply_migrations(conn: sqlite3.Connection) -> int:
    """按序执行未应用的迁移，返回本次应用的条数。"""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version ("
        " version INTEGER PRIMARY KEY,"
        " description TEXT NOT NULL,"
        " applied_at INTEGER NOT NULL)"
    )
    applied: int = 0
    for version, description, action in MIGRATIONS:
        if version <= current_version(conn):
            continue
        fk_off: bool = int(version) in FK_OFF_MIGRATIONS
        conn.commit()  # PRAGMA 必须在事务外设置
        if fk_off:
            conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("BEGIN IMMEDIATE")
        try:
            action(conn)
            conn.execute(
                "INSERT INTO schema_version (version, description, applied_at) VALUES (?,?,?)",
                (int(version), description, int(time.time())),
            )
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            if fk_off:
                conn.execute("PRAGMA foreign_keys=ON")
        applied += 1
        db.log_event("info", "api", "DB_MIGRATED", f"数据库迁移到 v{version}：{description}")
    return applied


__all__ = [
    "FK_OFF_MIGRATIONS",
    "MIGRATIONS",
    "SCHEMA_VERSION",
    "apply_migrations",
    "current_version",
]
