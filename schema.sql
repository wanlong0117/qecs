-- QECS 2.0 · 能量与质量管控系统 · 23 张业务表（schema_version = 17）
-- 前身是「自研能耗管理系统 · 17 张业务表（替代 MyEMS 6.10.0）」，
-- QECS 2.0 在其上增加：device/point 的西门子 S7 寻址与可写控制字段（v12）、
-- control_command_log（v13）、qms_batch（v14）。前 17 张表的语义**一字未改**。
-- 设计约定：主键 INTEGER 自增；时间存 Unix 秒(UTC)；电量存 mWh（毫瓦时）：1 kWh = 1e6，
--           即 1 个整数单位 = 1e-6 kWh；布尔存 0/1
-- 依据：IMA《自研能耗管理系统-替代MyEMS技术方案》v1.0 + 增量 PRD v2 + QECS 2.0 融合方案
-- 全部 CREATE TABLE IF NOT EXISTS：旧库升级重跑本脚本自动补表、原数据不丢
-- 旧库缺列的升级由 migrations.py 的版本化迁移负责（schema.sql 不 ALTER 已存在的表）

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA busy_timeout = 5000;

-- ============ 1. 空间节点（栋/楼层/产线/机房） ============
CREATE TABLE IF NOT EXISTS node (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  name           TEXT    NOT NULL,
  parent_id      INTEGER REFERENCES node(id),
  kind           TEXT    NOT NULL DEFAULT 'area',  -- area|line|room|device_area
  sort_order     INTEGER NOT NULL DEFAULT 0,
  is_active      INTEGER NOT NULL DEFAULT 1,
  is_demo        INTEGER NOT NULL DEFAULT 0,       -- 1=模拟器预置数据（live 模式不参与结算/报表）
  remark         TEXT,
  -- ---- SCADA HMI（v15 迁移对应同名列） ----
  building_code  TEXT    NOT NULL DEFAULT '',
  floor_no       TEXT    NOT NULL DEFAULT '',
  map_image_path TEXT    NOT NULL DEFAULT '',
  map_width      INTEGER NOT NULL DEFAULT 1200,
  map_height     INTEGER NOT NULL DEFAULT 700
);
CREATE INDEX IF NOT EXISTS idx_node_parent ON node(parent_id);

-- ============ 2. 数据源（一台网关/一个串口服务器/一台 PLC = 一个数据源） ============
CREATE TABLE IF NOT EXISTS device (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  name          TEXT    NOT NULL,
  node_id       INTEGER REFERENCES node(id),
  protocol      TEXT    NOT NULL,              -- modbus_tcp | modbus_rtu_tcp | modbus_rtu_serial | siemens_s7 | manual
  host          TEXT    NOT NULL,
  port          INTEGER NOT NULL DEFAULT 502,  -- TCP=端口；rtu_serial=波特率；manual=占位；s7 默认 102
  timeout_ms    INTEGER NOT NULL DEFAULT 3000,
  retry         INTEGER NOT NULL DEFAULT 2,
  parity        TEXT    NOT NULL DEFAULT 'N',  -- 串口校验位 N/E/O（rtu_serial 用，8E1 现场填 E）
  poll_interval INTEGER NOT NULL DEFAULT 60,   -- 秒
  is_enabled    INTEGER NOT NULL DEFAULT 1,
  is_demo       INTEGER NOT NULL DEFAULT 0,
  last_ok_at    INTEGER,
  last_error    TEXT,
  remark        TEXT,
  -- ---- QECS 2.0：西门子 S7（v12 迁移对应同名列） ----
  -- 这四列只对 protocol='siemens_s7' 有意义，其余协议留默认值即可。
  s7_cpu_type     TEXT    NOT NULL DEFAULT 'S71200', -- S71200|S7300|S7400|S71500，决定 TSAP 推导
  s7_rack         INTEGER NOT NULL DEFAULT 0,        -- 机架号（S7-300/400 用，1200/1500 恒 0）
  s7_slot         INTEGER NOT NULL DEFAULT 1,        -- 槽号（1200/1500 通常 1）
  is_controllable INTEGER NOT NULL DEFAULT 0,        -- 1=允许远程写入；默认 0，写控制必须显式开启
  -- ---- SCADA HMI（v15 迁移对应同名列） ----
  equipment_type   TEXT    NOT NULL DEFAULT 'generic',
  building_node_id INTEGER,
  floor_node_id    INTEGER,
  template_id      TEXT    NOT NULL DEFAULT '',
  pos_x            REAL    NOT NULL DEFAULT 0,
  pos_y            REAL    NOT NULL DEFAULT 0,
  options_json     TEXT    NOT NULL DEFAULT '{}'
);

-- ============ 3. 点位（JSON 拆成结构化列，核心改动） ============
CREATE TABLE IF NOT EXISTS point (
  -- ⚠️ 主键必须带 AUTOINCREMENT：`migrations.py` 的 v7 重建判据是「DDL 里含 AUTOINCREMENT 就跳过」。
  -- 写成裸 `INTEGER PRIMARY KEY` 会让新装库在 v7 被重建一次，而 v7 的 DDL 里没有下面的 S7 列，
  -- 于是那几列先被丢掉、再由 v12 的 ALTER 补回来——最终状态对，但白跑一次重建且绕。
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT    NOT NULL,
  device_id    INTEGER NOT NULL REFERENCES device(id),
  slave_id     INTEGER NOT NULL,               -- Modbus 站号；S7 协议下无意义，留默认 1
  func_code    INTEGER NOT NULL DEFAULT 3,     -- 3=保持寄存器 4=输入寄存器
  reg_offset   INTEGER NOT NULL,               -- Modbus 寄存器偏移；S7 协议下复用为**字节偏移**
  reg_count    INTEGER NOT NULL DEFAULT 2,
  data_type    TEXT    NOT NULL,               -- u16|s16|u32|s32|f32|u64|bool（bool 为 QECS 新增）
  byte_order   TEXT    NOT NULL DEFAULT 'ABCD', -- ABCD|CDAB|BADC|DCBA（4 字符格式）
  scale        REAL    NOT NULL DEFAULT 1,
  offset_const REAL    NOT NULL DEFAULT 0,
  min_val      REAL,                           -- 越界判断下限，可空
  max_val      REAL,                           -- 越界判断上限，可空
  unit         TEXT,
  point_role   TEXT    NOT NULL DEFAULT 'energy', -- 已废弃：保留列兼容旧库，采集与聚合只看 meter_point.role
  is_enabled   INTEGER NOT NULL DEFAULT 1,
  is_demo      INTEGER NOT NULL DEFAULT 0,
  remark       TEXT,
  -- ---- QECS 2.0：西门子 S7 寻址与可写控制（v12 迁移对应同名列） ----
  -- S7 的寻址是「区域 + DB 号 + 字节偏移 + 位偏移」，与 Modbus 的「功能码 + 寄存器偏移」不同构，
  -- 所以另起三列而不是复用。`reg_offset` 在 S7 下仍表示字节偏移，保持一个名字一种含义。
  area_code    TEXT    NOT NULL DEFAULT 'DB',  -- DB|M|I|Q：数据块/位存储区/输入/输出
  db_number    INTEGER NOT NULL DEFAULT 0,     -- area_code='DB' 时有效，其余区域为 0
  bit_offset   INTEGER NOT NULL DEFAULT 0,     -- bool 点位用（0-7）；非 bool 恒 0
  is_writable  INTEGER NOT NULL DEFAULT 0,     -- 1=允许写入；默认为 0，写控制必须显式开启
  write_min_val REAL,                          -- 写入安全下限；NULL=不限制下限
  write_max_val REAL,                          -- 写入安全上限；NULL=不限制上限
  -- ---- SCADA HMI 与控制分级（v15 迁移对应同名列） ----
  semantic_role       TEXT    NOT NULL DEFAULT '',
  display_decimals    INTEGER NOT NULL DEFAULT 1,
  mode_point_id       INTEGER,
  min_write_level     INTEGER NOT NULL DEFAULT 2,
  is_critical_control INTEGER NOT NULL DEFAULT 0,
  -- 唯一性必须把 S7 的三列算进去：同一个 DB 字节上的 8 个 bool 点位共用
  -- (device_id, slave_id, func_code, reg_offset)，只有 bit_offset 能区分它们。
  -- 若沿用旧的四列唯一约束，第二条 bool 点位插入就会撞 UNIQUE —— 多 bool 同字节直接不可用。
  UNIQUE(device_id, slave_id, func_code, reg_offset, area_code, db_number, bit_offset)
);
CREATE INDEX IF NOT EXISTS idx_point_device ON point(device_id);

-- ============ 4. 能源分类 ============
CREATE TABLE IF NOT EXISTS energy_category (
  id    INTEGER PRIMARY KEY AUTOINCREMENT,
  name  TEXT NOT NULL,        -- 电 / 水 / 天然气
  unit  TEXT NOT NULL         -- kWh / m3
);

-- ============ 5. 计量表 ============
CREATE TABLE IF NOT EXISTS meter (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  name          TEXT    NOT NULL,
  node_id       INTEGER NOT NULL REFERENCES node(id),
  category_id   INTEGER NOT NULL REFERENCES energy_category(id),
  purpose       TEXT    NOT NULL DEFAULT 'total',  -- total|production|hvac|lighting|other
  is_counted    INTEGER NOT NULL DEFAULT 1,
  daily_8am     INTEGER NOT NULL DEFAULT 1,        -- 已废弃：日切点由 EMS_DAY_START_HOUR 全局配置
  is_enabled    INTEGER NOT NULL DEFAULT 1,
  is_demo       INTEGER NOT NULL DEFAULT 0,        -- 1=模拟器预置表，live 模式下自动停用并排除结算
  shutdown_power_w REAL,                           -- 停机功率阈值(W)；NULL=用全局 EMS_SHUTDOWN_POWER_W
  max_reading_kwh REAL,                            -- 累计电量量程(kWh)；配了才做满量程翻转修正，NULL=不修正
  remark        TEXT
);
CREATE INDEX IF NOT EXISTS idx_meter_node ON meter(node_id);

-- ============ 6. 表-点位关联 ============
CREATE TABLE IF NOT EXISTS meter_point (
  meter_id  INTEGER NOT NULL REFERENCES meter(id),
  point_id  INTEGER NOT NULL REFERENCES point(id),
  role      TEXT    NOT NULL DEFAULT 'reading',  -- reading(累计电量)|power(瞬时功率)
  PRIMARY KEY (meter_id, point_id, role)
);

-- ============ 7. 原始读数（只保留 90 天） ============
CREATE TABLE IF NOT EXISTS reading (
  point_id  INTEGER NOT NULL,
  ts        INTEGER NOT NULL,
  value     REAL    NOT NULL,
  quality   INTEGER NOT NULL DEFAULT 0,  -- 0=正常 1=超时 2=越界 3=人工
  PRIMARY KEY (point_id, ts)
) WITHOUT ROWID;
-- 主键是 (point_id, ts)，按时间扫描（90 天清理、按时段聚合）用不上前缀，单独建 ts 索引
CREATE INDEX IF NOT EXISTS idx_reading_ts ON reading(ts);

-- ============ 8. 最新值（看板轮询只查这张） ============
CREATE TABLE IF NOT EXISTS reading_latest (
  point_id  INTEGER PRIMARY KEY,
  ts        INTEGER NOT NULL,
  value     REAL    NOT NULL,
  quality   INTEGER NOT NULL DEFAULT 0
);

-- ============ 9. 小时汇总 ============
CREATE TABLE IF NOT EXISTS hourly (
  meter_id   INTEGER NOT NULL,
  hour_start INTEGER NOT NULL,
  energy_wh  INTEGER NOT NULL,   -- 1 单位 = 1e-6 × 目标单位（电：mWh）。列名保留历史命名，不代表 Wh
  avg_power  REAL,
  max_power  REAL,
  sample_cnt INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (meter_id, hour_start)
) WITHOUT ROWID;

-- ============ 10. 日汇总（看板主查询表） ============
CREATE TABLE IF NOT EXISTS daily (
  meter_id    INTEGER NOT NULL,
  day_start   INTEGER NOT NULL,   -- 08:00 口径起点
  energy_wh   INTEGER NOT NULL,
  peak_power  REAL,
  avg_power   REAL,
  cost_cent   INTEGER,            -- 电费，单位：分
  is_final    INTEGER NOT NULL DEFAULT 0,
  covered_hours INTEGER NOT NULL DEFAULT 0,  -- 当日有数据的小时数（0~24），报表据此判断可信度
  shutdown_hours INTEGER NOT NULL DEFAULT 0, -- 其中判定为停机的小时数（不计入覆盖率分母）
  price_cent  REAL,               -- 当日加权平均单价（分/kWh），电价快照
  tariff_snapshot TEXT,           -- 计费时实际套用的时段电价明细（JSON）
  PRIMARY KEY (meter_id, day_start)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_daily_day ON daily(day_start);

-- ============ 11. 电价（峰平谷，简化版） ============
CREATE TABLE IF NOT EXISTS tariff (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT NOT NULL,
  price_cent  INTEGER NOT NULL,   -- 分/kWh
  start_hour  INTEGER,
  end_hour    INTEGER,
  is_default  INTEGER NOT NULL DEFAULT 0
);

-- ============ 12. 告警与审计（合一） ============
CREATE TABLE IF NOT EXISTS event_log (
  id        INTEGER PRIMARY KEY,
  ts        INTEGER NOT NULL,
  level     TEXT NOT NULL,       -- info|warn|error
  source    TEXT NOT NULL,       -- collector|api|user
  code      TEXT,
  message   TEXT NOT NULL,
  ref_id    INTEGER
);
CREATE INDEX IF NOT EXISTS idx_event_ts ON event_log(ts);

-- ============ 13. 手动录入（冷却塔机械排水量 / 未来离线表补录） ============
-- UNIQUE(point_id, ts)：重复录入=覆盖；quality=3 同步写入 reading / reading_latest
CREATE TABLE IF NOT EXISTS manual_reading (
  id        INTEGER PRIMARY KEY,
  point_id  INTEGER NOT NULL REFERENCES point(id),
  ts        INTEGER NOT NULL,          -- Unix 秒 UTC，允许历史补录
  value     REAL    NOT NULL,
  operator  TEXT    NOT NULL,
  remark    TEXT,
  UNIQUE (point_id, ts)
);
CREATE INDEX IF NOT EXISTS idx_manual_point_ts ON manual_reading(point_id, ts);

-- ============ 初始数据：三类能源 ============
INSERT OR IGNORE INTO energy_category (id, name, unit) VALUES
  (1, '电', 'kWh'),
  (2, '水', 'm3'),
  (3, '天然气', 'm3');

-- ============ 14. 告警规则（配置；人工维护，低频写） ============
-- 设计约定：规则按「设备 / 表 / 点位」维度配置，协议字段（slave_id/func_code）
-- 一律不进入规则——0.2.1 加 DL/T 645 时规则表不得返工。
CREATE TABLE IF NOT EXISTS alert_rule (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  rule_type       TEXT    NOT NULL,               -- device_offline|power_anomaly|settle_missing|collect_fail
  name            TEXT    NOT NULL,
  -- 目标维度：三列至多填一列，全 NULL = 全局规则（settle_missing 只能全局）
  device_id       INTEGER REFERENCES device(id),
  meter_id        INTEGER REFERENCES meter(id),
  point_id        INTEGER REFERENCES point(id),
  severity        TEXT    NOT NULL DEFAULT 'warn' -- info|warn|error
                  CHECK (severity IN ('info','warn','error')),
  -- 触发参数：按 rule_type 解释，未用到的列留 NULL（不猜默认值）
  threshold_sec   INTEGER,                        -- device_offline: 无数据超过该秒数即触发（NULL=用 link 的窗口）
  fail_count      INTEGER,                        -- collect_fail: 连续失败轮数阈值（NULL=1）
  window_sec      INTEGER,                        -- power_anomaly: 统计窗口（NULL=600）
  min_occurrences INTEGER,                        -- power_anomaly: 窗口内最少异常条数（NULL=1）
  -- 通知控制
  suppress_sec    INTEGER NOT NULL DEFAULT 1800,  -- 抑制窗口：同一 (规则,目标) 内不重复发送
  notify_recovery INTEGER NOT NULL DEFAULT 1,     -- 恢复时是否发通知
  is_enabled      INTEGER NOT NULL DEFAULT 1,
  is_demo         INTEGER NOT NULL DEFAULT 0,
  remark          TEXT,
  created_at      INTEGER NOT NULL,
  updated_at      INTEGER NOT NULL
);
-- 唯一性：SQLite 的 UNIQUE 把 NULL 视为互不相等，「全局规则」会因此可以重复插入。
-- 用表达式唯一索引把 NULL 折叠成 0，才算真正唯一。
CREATE UNIQUE INDEX IF NOT EXISTS uq_alert_rule_target
  ON alert_rule (rule_type, IFNULL(device_id,0), IFNULL(meter_id,0), IFNULL(point_id,0));
CREATE INDEX IF NOT EXISTS idx_alert_rule_enabled ON alert_rule(is_enabled);

-- ============ 15. 告警状态（运行时；每 tick 可能更新） ============
-- 与规则分表：状态是引擎的私有数据，不许被配置 API 的整表 PUT 覆盖。
-- 抑制窗口、重复折叠计数、恢复通知去重全部靠本表，进程重启后仍生效。
CREATE TABLE IF NOT EXISTS alert_state (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  rule_id         INTEGER NOT NULL REFERENCES alert_rule(id) ON DELETE CASCADE,
  target_key      TEXT    NOT NULL,               -- 'device:3' | 'meter:1' | 'point:7' | 'day:1764547200' | 'global'
  state           TEXT    NOT NULL DEFAULT 'normal'
                  CHECK (state IN ('normal','firing','resolved')),
  first_fired_at  INTEGER,                        -- 本轮首次触发时刻（用于「已持续 N 分钟」）
  last_fired_at   INTEGER,                        -- 最近一次判定成立的时刻
  last_notified_at INTEGER,                       -- 最近一次成功入队通知的时刻（抑制窗口基准）
  resolved_at     INTEGER,
  fire_count      INTEGER NOT NULL DEFAULT 0,     -- 本轮累计触发次数（含被抑制的）
  suppressed_count INTEGER NOT NULL DEFAULT 0,    -- 本轮被抑制未发送的次数（折叠进下一条消息）
  last_value      TEXT,                           -- 触发时的现场快照（人话，给通知正文用）
  notify_fail_count INTEGER NOT NULL DEFAULT 0,
  updated_at      INTEGER NOT NULL,
  -- ---- 告警确认闭环（v15 迁移对应同名列） ----
  ack_status      TEXT    NOT NULL DEFAULT 'UNACK',
  ack_by          TEXT    NOT NULL DEFAULT '',
  ack_at          TEXT    NOT NULL DEFAULT '',
  ack_note        TEXT    NOT NULL DEFAULT '',
  UNIQUE (rule_id, target_key)
);
CREATE INDEX IF NOT EXISTS idx_alert_state_state ON alert_state(state, updated_at);

-- ============ 16. 只读 API Token（明文永不落库） ============
-- 只存 SHA-256 与 prefix：energy.db 会进备份、也会被现场整个拷走，
-- 存明文等于「备份即泄漏」。prefix 仅用于列表识别，不是查找键。
CREATE TABLE IF NOT EXISTS api_token (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  label         TEXT    NOT NULL,               -- 人类可读用途，如「组态王只读」
  token_hash    TEXT    NOT NULL UNIQUE,        -- sha256(明文) 小写十六进制，64 字符
  prefix        TEXT    NOT NULL,               -- 明文前 8 位，仅供列表识别（会碰撞，不作唯一键）
  created_at    INTEGER NOT NULL,
  created_ip    TEXT,
  last_used_at  INTEGER,                        -- NULL = 从未使用（首次使用会记审计）
  last_used_ip  TEXT,
  revoked_at    INTEGER,                        -- 软删除：保留审计，不物理删
  expires_at    INTEGER,                        -- NULL = 永久有效
  remark        TEXT
);
-- 不额外建 token_hash 索引：UNIQUE 已经建了唯一索引，再建一份是纯冗余。
CREATE INDEX IF NOT EXISTS idx_api_token_revoked ON api_token(revoked_at);

-- ============ 17. 保留策略（单行表，id 恒为 1） ============
-- 为什么进库而不进 settings/ENV：WinSW 服务模式下改环境变量要改 XML 再重启服务，
-- 现场改不了；为什么进库而不进 config.json：config.json 解析失败是按「失败关闭」
-- 处理的（服务从此登不进去），把一个运维参数塞进那个文件等于放大故障面。
-- 表为空时回落 settings 常量（90 天 / 20000 条），升级后行为与 v0.1.10 完全一致。
CREATE TABLE IF NOT EXISTS retention_policy (
  id                 INTEGER PRIMARY KEY CHECK (id = 1),
  reading_days       INTEGER NOT NULL DEFAULT 90,     -- 原始读数保留天数（7~3650）
  event_log_max_rows INTEGER NOT NULL DEFAULT 20000,  -- event_log 保留条数（1000~1000000）
  updated_at         INTEGER NOT NULL DEFAULT 0
);

-- ============ 18. 远程控制指令审计（QECS 2.0 / v13） ============
-- 为什么必须先落 PENDING 再执行：写 PLC 是**不可撤销**的动作。指令一旦发出去，
-- 电网那头已经动了，程序崩在中间也不会回来。所以审计行必须在写之前就存在，
-- 否则「谁在什么时候把哪个阀门改成了多少」这个问题在最需要答案的时刻没有答案。
-- 状态四态而不是三态：TIMEOUT 与 FAILED 要分开——超时可能其实写成功了（回读晚到），
-- FAILED 是明确没成功。二者的现场处置完全不同（前者要人工确认设备状态）。
CREATE TABLE IF NOT EXISTS control_command_log (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  cmd_uuid       TEXT    NOT NULL UNIQUE,        -- 幂等键，同时写进 event_log 便于串联
  device_id      INTEGER NOT NULL REFERENCES device(id),
  point_id       INTEGER NOT NULL REFERENCES point(id),
  operator       TEXT    NOT NULL,               -- 操作员标识；当前仅 admin，预留
  target_addr    TEXT    NOT NULL,               -- 人话地址（如 DB1.DBX0.2），便于现场核对
  write_value    REAL    NOT NULL,               -- 已过上下限校验的目标值
  readback_value REAL,                           -- 回读值；NULL = 没读到
  status         TEXT    NOT NULL DEFAULT 'PENDING'
                 CHECK (status IN ('PENDING', 'SUCCESS', 'FAILED', 'TIMEOUT')),
  error_msg      TEXT,
  issued_at      INTEGER NOT NULL,               -- 下发时刻（写之前）
  verified_at    INTEGER                         -- 回读确认时刻；NULL = 未确认
);
-- 按设备+时间查（「这台 PLC 昨天被谁动过」）比按时间单列更常用，所以建复合索引。
CREATE INDEX IF NOT EXISTS idx_ctrl_log_ts ON control_command_log(issued_at);
CREATE INDEX IF NOT EXISTS idx_ctrl_log_device ON control_command_log(device_id, issued_at);

-- ============ 19. 生产批次质量追溯（QECS 2.0 / v14） ============
-- 只记批次头 + 数量，不记工艺曲线：曲线数据量是批次头的一万倍，
-- 而且它属于「过程数据」，该进时序表而不是这张关系表。这张表的用途是
-- 「这批货用了多少电、良率多少」，一个批次一行就够。
CREATE TABLE IF NOT EXISTS qms_batch (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_no     TEXT    NOT NULL UNIQUE,          -- 生产批号，现场唯一
  product_code TEXT    NOT NULL,
  node_id      INTEGER NOT NULL REFERENCES node(id),
  meter_id     INTEGER REFERENCES meter(id),     -- 可空：批次可能还没绑定计量表
  plan_qty     INTEGER NOT NULL DEFAULT 0,
  actual_qty   INTEGER NOT NULL DEFAULT 0,
  defect_qty   INTEGER NOT NULL DEFAULT 0,
  start_ts     INTEGER NOT NULL,
  end_ts       INTEGER,                          -- NULL = 仍在生产
  status       TEXT    NOT NULL DEFAULT 'RUNNING'
               CHECK (status IN ('RUNNING', 'COMPLETED', 'ABORTED')),
  remark       TEXT
);
-- 按时间窗查（「这周哪些批次」）与按时间窗关联能耗，所以建 (start_ts, end_ts)。
CREATE INDEX IF NOT EXISTS idx_qms_batch_time ON qms_batch(start_ts, end_ts);

-- ============ 20. 多级权限用户账号（v15） ============
CREATE TABLE IF NOT EXISTS user_account (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  username      TEXT    NOT NULL UNIQUE,
  password_hash TEXT    NOT NULL,
  display_name  TEXT    NOT NULL DEFAULT '',
  level         INTEGER NOT NULL DEFAULT 0,
  is_enabled    INTEGER NOT NULL DEFAULT 1,
  created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
  updated_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- ============ 21. SCADA 组态视图（v15） ============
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
);

-- ============ 22. 按栋/按楼层错峰定时排程（v16） ============
CREATE TABLE IF NOT EXISTS floor_schedule (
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
);

-- ============ 23. 分时电价与能源单价策略（v17） ============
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
);
