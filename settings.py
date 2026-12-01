"""全局常量集中地：时区/08:00 口径、毫度换算、采集参数、字节序因子表、路径解析。

设计前提：现场 UTC+8，本地 08:00 == UTC 00:00。
因此 day_start 存 UTC 00:00 的 Unix 秒，hour_start 存 UTC 整点，
每日结算时刻 08:10(本地) == UTC 00:10。

v2 新增 frozen 双路径规则：
  可写数据（config.json / energy.db） -> app_dir()：frozen=exe 同级，源码=项目根；
  只读资源（schema.sql / dashboard）  -> resource_dir()：frozen=_MEIPASS，源码=项目根。
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path
from typing import Any

_SRC_DIR: Path = Path(__file__).resolve().parent
BASE_DIR: Path = _SRC_DIR  # 兼容 v1 引用；新代码一律使用 app_dir()/resource_dir()


def is_frozen() -> bool:
    """是否运行在 PyInstaller 打包后的环境中。"""
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """可写数据目录：frozen = sys.executable 所在目录；源码 = 项目根目录。

    `EMS_DATA_DIR` 可覆盖（批次 5）。为什么需要它：
    装到 `C:\\Program Files\\` 时程序目录**不可写**（UAC 虚拟化对服务无效），
    `energy.db` 建不出来，服务起不来而错误码只是一句「无法打开数据库」。
    而默认的替代方案「把库放到共享盘」是**错的**——服务账号 LocalSystem
    能访问 COM 口，但对网络共享/映射盘不可见（映射盘是用户会话级的），
    放上去会变成「手工启动正常、装成服务就找不到库」。
    所以正确的出路只有一条：指到本机的 `%ProgramData%\\EnergyEMS`。

    覆盖值也要 `resolve()`：`%ProgramData%` 展开后可能带符号链接，
    而后面要拿它跟其他路径比。不解析就会出现「同一个目录、两个字符串」。
    """
    override = (os.environ.get("EMS_DATA_DIR", "") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path(sys.executable).resolve().parent if is_frozen() else _SRC_DIR


def data_dir() -> Path:
    """可写数据目录别名（与 `app_dir()` 等价，用于存放 floor_maps 等运行时文件）。"""
    return app_dir()


def resource_dir() -> Path:
    """只读资源目录：frozen = sys._MEIPASS；源码 = 项目根目录。"""
    meipass: Any = getattr(sys, "_MEIPASS", None)
    return Path(meipass) if meipass else _SRC_DIR


STATIC_DIR: Path = _SRC_DIR / "static"  # v1 兼容保留
DASHBOARD_DIR: Path = resource_dir() / "dashboard"  # v2 单文件看板只读目录

# ---------- 时区与日切点（可配置） ----------
SECONDS_PER_MINUTE: int = 60
SECONDS_PER_HOUR: int = 3600
SECONDS_PER_DAY: int = 86400
SECONDS_PER_WEEK: int = 7 * SECONDS_PER_DAY


def _env_int(name: str, default: int) -> int:
    """读取整数型环境变量，非法值回退默认（配置错误不应让服务起不来）。"""
    try:
        return int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    """读取浮点型环境变量；非法值与 inf/nan 一律回退默认值。

    inf 必须挡住：`EMS_SHUTDOWN_POWER_W=inf` 会让「功率 < 阈值」恒成立，
    全天 24 小时都被判成停机、覆盖率分母变成 0，报表直接失去意义。
    """
    try:
        value: float = float(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


# 时区偏移：现场默认 UTC+8。报表的「本地时刻」「分时电价时段」都按它换算。
TZ_OFFSET_HOURS: int = _env_int("EMS_TZ_OFFSET_HOURS", 8) % 24
# 日切点：本地几点算新的一天，默认 08:00（现场抄表口径）。
# 08:00 本地 = UTC 00:00，故默认值与历史行为完全一致；改成别的整点需重新结算历史。
DAY_START_LOCAL_HOUR: int = _env_int("EMS_DAY_START_HOUR", 8) % 24
# 日切点对应的 UTC 整点：08:00 本地 - 8 小时 = 00:00 UTC
DAY_BOUNDARY_UTC_HOUR: int = (DAY_START_LOCAL_HOUR - TZ_OFFSET_HOURS) % 24
DAY_START_UTC_HOUR: int = DAY_BOUNDARY_UTC_HOUR  # 兼容旧命名
SETTLE_UTC_HOUR: int = DAY_BOUNDARY_UTC_HOUR     # 日结在日切点后 10 分钟
SETTLE_UTC_MINUTE: int = 10
CATCHUP_LOOKBACK_DAYS: int = 30      # 启动时补算最近 30 天遗漏的日结算


def day_floor(ts: int) -> int:
    """返回 ts 所属「日切点」那一天的起点（Unix 秒 UTC）。

    默认日切点 UTC 00:00 时等价于 round-down 到整日，
    因此与 v1/v2 的 day_start 完全一致；改 EMS_DAY_START_HOUR 后才整体平移。
    """
    offset: int = DAY_BOUNDARY_UTC_HOUR * SECONDS_PER_HOUR
    return ((int(ts) - offset) // SECONDS_PER_DAY) * SECONDS_PER_DAY + offset


def local_hour(ts: int) -> int:
    """Unix 秒 -> 现场本地小时（0~23），用于分时电价时段匹配。"""
    return (int(ts) // SECONDS_PER_HOUR + TZ_OFFSET_HOURS) % 24

# ---------- 周 / 月聚合口径 ----------
WEEK_FIRST_WEEKDAY: int = 0          # 0=周一（ISO 周），weekday() 直接可用
MONTH_FIRST_DAY: int = 1             # 自然月 1 日 UTC 00:00
WEEK_BUCKET_LABEL: str = "week"
MONTH_BUCKET_LABEL: str = "month"

# ---------- 电量单位 ----------
# schema.sql 中 energy_wh/cost_cent 为整数，1 kWh = 1,000,000 毫度
MILLI_PER_KWH: int = 1_000_000

# ---------- 采集参数 ----------
DEFAULT_POLL_INTERVAL: int = 60      # 秒
DEFAULT_TIMEOUT_MS: int = 3000
DEFAULT_RETRY: int = 2
PROBE_TIMEOUT_MS: int = 3000         # 试读/连接测试硬性上限，保证 3 秒内返回
RECONNECT_BACKOFF_BASE_SEC: float = 1.0
RECONNECT_BACKOFF_MAX_SEC: float = 60.0
MODBUS_MAX_REGISTERS: int = 125      # 单次读寄存器上限（协议约束）
MODBUS_MAX_BYTE_COUNT: int = 250

# ---------- 人工录入边界 ----------
# 单条人工读数绝对值上限（工程值）。超过这个量级不可能是真实抄见值，
# 且 ×1e6 转毫度后会溢出 SQLite INTEGER，直接把整轮汇总打断。
MANUAL_MAX_ABS_VALUE: float = 1e9

# ---------- 数据质量 ----------
QUALITY_OK: int = 0
QUALITY_TIMEOUT: int = 1
QUALITY_OUT_OF_RANGE: int = 2
QUALITY_MANUAL: int = 3

# ---------- 数据模式（simulate / live 互斥） ----------
DATA_MODE_DEFAULT: str = "simulate"
DATA_MODES: tuple[str, ...] = ("simulate", "live")
SIMULATE_INTERVAL_SEC: int = 300     # 模拟器写读数间隔，默认 5 分钟
SIMULATE_ROLLUP_SEC: int = 600       # 模拟模式小时/日汇总间隔，默认 10 分钟
LIVE_ROLLUP_SEC: int = 300           # 真实模式小时汇总间隔，默认 5 分钟
DEFAULT_BAUDRATE: int = 9600         # modbus_rtu_serial 默认波特率

# ---------- 停机判定（影响日结算覆盖率） ----------
# 现场口径：车间夜间停产时设备照常在线，功率掉到待机值（几十瓦），电量≈0。
# 这种小时不该算进「应有数据」的分母，否则 24 小时里 22 小时停机的一天永远定稿不了。
# 判定依据是 hourly.avg_power（该小时功率点均值）< 阈值 → 该小时计入停机。
# 全局默认 0 表示**关闭**：升级后行为与旧版完全一致，需现场显式给阈值才生效。
# 单表可在「计量表」里填 shutdown_power_w 覆盖（不同产线待机功率差很多）。
SHUTDOWN_POWER_W: float = _env_float("EMS_SHUTDOWN_POWER_W", 0.0)
if SHUTDOWN_POWER_W < 0:
    SHUTDOWN_POWER_W = 0.0
# 缺口推断上限：某段「没有小时数据」的缺口，只有夹在两段已观测停机之间、
# 且连续长度不超过该值时，才按停机处理。超过它的缺口一律算作「采集中断」，
# 记成生产小时、拖住定稿——半天的采集空白本来就不该由系统替人签字。
SHUTDOWN_GAP_MAX_HOURS: int = max(0, _env_int("EMS_SHUTDOWN_GAP_MAX_HOURS", 3))

# ---------- 数据保留与结算门槛 ----------
# RETENTION_DAYS / EVENT_LOG_MAX_ROWS 是「库表无配置行时的兜底值」：
# v0.2.0 起实际生效值来自 retention_policy 单行表（aggregation.load_retention），
# 表为空时回落到这里，因此升级后行为与 v0.1.10 完全一致，不需要回填迁移。
RETENTION_DAYS: int = 90             # 原始读数保留天数（超期按批删除）
RETENTION_BATCH: int = 5000          # 单批删除行数，避免长事务锁库
EVENT_LOG_MAX_ROWS: int = 20000      # 事件日志保留条数上限
SETTLE_MIN_COVERAGE: float = 0.9     # 日结算定稿门槛：小时覆盖与表覆盖均需 ≥90%

# 保留策略的合法区间（库表写入与读取共用同一套 clamp，避免「存进去 0 天」这种
# 把全部原始读数一次删空的配置）：天数 7~3650、事件条数 1000~1000000。
RETENTION_DAYS_MIN: int = 7
RETENTION_DAYS_MAX: int = 3650
RETENTION_EVENT_ROWS_MIN: int = 1000
RETENTION_EVENT_ROWS_MAX: int = 1_000_000

# ---------- 日志落盘（约定 D：单一真源） ----------
# LOG_TO_FILE=1（Windows 服务由 WinSW 的 <env> 注入）时只挂文件 handler、不挂 stdout，
# 否则同一份日志会落两遍（应用一份 + WinSW 一份）。默认 0：源码/桌面裸跑走控制台。
LOG_TO_FILE: bool = os.environ.get("EMS_LOG_TO_FILE", "") not in ("", "0", "false")
# HTTP access log 默认**不落盘**：大屏/组态秒级轮询会把 10MB × 14 份刷满，把真正的
# 错误日志挤掉。排查「谁在调接口」时显式设 EMS_LOG_ACCESS=1 再复现即可。
LOG_ACCESS: bool = os.environ.get("EMS_LOG_ACCESS", "") not in ("", "0", "false")
# 目录可覆盖：EMS_LOG_DIR 主要给测试与「数据目录另放 ProgramData」的部署用。
LOG_DIR: Path = Path(os.environ.get("EMS_LOG_DIR") or (app_dir() / "logs"))
LOG_MAX_MB: int = max(1, _env_int("EMS_LOG_MAX_MB", 10))
LOG_MAX_BYTES: int = LOG_MAX_MB * 1024 * 1024   # 单文件上限，默认 10 MiB
LOG_BACKUP_COUNT: int = max(1, _env_int("EMS_LOG_KEEP", 14))  # 保留份数（跨日期与序号）

# ---------- 只读 API Token（约定 B） ----------
TOKEN_PREFIX: str = "ems_"           # 便于在日志与抓包里一眼认出是本系统签发的
TOKEN_PREFIX_LEN: int = 8            # 明文前 8 位，仅供列表识别（会碰撞，不作唯一键）
TOKEN_MIN_LEN: int = 40              # 长度预检下限：ems_ + token_urlsafe(32) 共 47 字符
TOKEN_MAX_LEN: int = 64              # 长度预检上限（挡住超长垃圾头）
TOKEN_TOUCH_THROTTLE_SEC: int = 60   # last_used_at 写库节流窗口（秒）
TOKEN_LABEL_MAX_LEN: int = 64        # label 长度上限

# ---------- 告警引擎（批次 2） ----------
# 通道凭据一律走环境变量、**不进库**：webhook URL 里带 `key=` / `access_token=`，
# 属于部署级凭据，和 energy.db 一起进备份就会被整个拷走（见架构文档 §2.1 的取舍）。
# 单个实例只推一个群，够用且不引入 alert_channel 表。
#
# **没有 `EMS_ALERT_ENABLED` 这个开关**：唯一开关就是 `ALERT_WEBHOOK` 是否为空。
# 曾经有过一个 `ALERT_ENABLED` 常量，但没有任何代码读它——现场设
# `EMS_ALERT_ENABLED=0` 完全没用（告警照样评估、只是没 webhook 所以不推送），
# 是典型的静默 no-op 配置，已删除。也别把它接成「引擎不启动」：那会变成
# 「规则建了却不评估」的新静默坑，而这类问题界面上一眼看不出。
ALERT_WEBHOOK: str = (os.environ.get("EMS_ALERT_WEBHOOK", "") or "").strip()
# wecom（企业微信，URL 自带 key=）| dingtalk（钉钉，多数现场开了加签）
ALERT_CHANNEL: str = (os.environ.get("EMS_ALERT_CHANNEL", "") or "wecom").strip().lower()
ALERT_SECRET: str = (os.environ.get("EMS_ALERT_SECRET", "") or "").strip()
# 评估周期：30s 对「设备断线」这类分钟级故障足够，也让 SQLite 的读放大可忽略。
ALERT_TICK_SEC: int = max(5, _env_int("EMS_ALERT_TICK_SEC", 30))
# 有界队列：200 条足够覆盖一次「全厂断线」的突发，再大只会推迟真实告警的发送。
ALERT_QUEUE_MAX: int = max(1, _env_int("EMS_ALERT_QUEUE_MAX", 200))
# 每条消息最多**尝试** 3 次（不是「重试 3 次」＝4 次调用）：3 次调用之间只有 2 段退避
# （1s、2s），最坏共等 3 秒。现场按这个值估通道阻塞时长时注意口径——
# 设成 5 是「试 5 次」= 4 段退避 = 1+2+4+8 = 15 秒，不是按「5 次重试」算的 31 秒。
# 无上限重试 + 有界队列 = 毒丸消息把队列堵死，比丢一条消息糟得多：后面的真实告警全被挡住。
ALERT_RETRY_MAX: int = max(1, _env_int("EMS_ALERT_RETRY_MAX", 3))
ALERT_RETRY_BASE_SEC: float = max(0.1, _env_float("EMS_ALERT_RETRY_BASE_SEC", 1.0))
# 熔断：连续 5 条失败 → 静默 300s。期间不排队、不补发（补发会瞬间打空队列、挤掉当下
# 的真实告警，而断网 5 分钟后的补发本身没有信息价值）。
ALERT_CIRCUIT_FAILS: int = max(1, _env_int("EMS_ALERT_CIRCUIT_FAILS", 5))
ALERT_CIRCUIT_SEC: int = max(1, _env_int("EMS_ALERT_CIRCUIT_SEC", 300))
ALERT_HTTP_TIMEOUT_SEC: float = max(1.0, _env_float("EMS_ALERT_HTTP_TIMEOUT_SEC", 5.0))
# 日结缺失的宽限：日切点后 1 小时内不算缺失（结算本身在日切 +10 分钟跑，留足补算时间）。
ALERT_SETTLE_GRACE_SEC: int = max(0, _env_int("EMS_ALERT_SETTLE_GRACE_SEC", 3600))
# 新建规则的默认抑制窗口；库里已有值以库为准（列 NOT NULL DEFAULT 1800）。
ALERT_SUPPRESS_SEC: int = max(0, _env_int("EMS_ALERT_SUPPRESS_SEC", 1800))
ALERT_WINDOW_SEC: int = 600          # power_anomaly 默认统计窗口
ALERT_STATE_KEEP_DAYS: int = 30      # alert_state 里 normal/resolved 行的保留天数
ALERT_STATE_HISTORY_ROWS: int = 100  # GET /api/alert/state 返回的历史条数
# 规则枚举：与 schema.sql 里 alert_rule 的 CHECK / 注释保持一致，改一边必须改另一边。
ALERT_RULE_TYPES: tuple[str, ...] = (
    "device_offline", "power_anomaly", "settle_missing", "collect_fail",
)
ALERT_SEVERITIES: tuple[str, ...] = ("info", "warn", "error")
ALERT_CHANNELS: tuple[str, ...] = ("wecom", "dingtalk", "feishu", "webhook")
ALERT_NAME_MAX_LEN: int = 64
ALERT_REMARK_MAX_LEN: int = 200

# ---------- 查询默认时间窗（无参查询必须收敛，否则整表进内存） ----------
# 100 块表一年 ≈ 87.6 万行 hourly，单次响应可达 180 MB，浏览器与工控机都撑不住。
QUERY_HOURLY_DEFAULT_DAYS: int = 3   # /api/hourly 未给时间窗时默认最近 3 天
# daily 给足一年：既保住「不传参数查年报」的老用法，又能挡住「三年历史一次拉完」
QUERY_DAILY_DEFAULT_DAYS: int = 366
QUERY_MAX_ROWS: int = 50000          # 单次查询行数硬上限，超出按时间倒序截断
EVENT_LOG_THROTTLE_SEC: int = 60     # 同类事件在该窗口内折叠为一条，避免刷爆审计日志

# ---------- 寄存器解析（data_type × byte_order） ----------
TYPE_COUNT: dict[str, int] = {
    "u16": 1, "s16": 1,
    "u32": 2, "s32": 2, "f32": 2,
    "u64": 4,
    # QECS 2.0：S7 的 bool 点位只占**一个字节里的位**，但读写都以字节为单位收发，
    # 所以字节数记 1。真正的取位在 `siemens_s7.decode_s7_bytes` 里按 `bit_offset` 取。
    # 别把它写成 0：`STRUCT_FORMAT` 需要按它切片，0 会让读出的 buffer 长度为 0。
    "bool": 1,
}
STRUCT_FORMAT: dict[str, str] = {
    "u16": ">H", "s16": ">h",
    "u32": ">I", "s32": ">i", "f32": ">f",
    "u64": ">Q",
}
BYTE_ORDERS: tuple[str, ...] = ("ABCD", "CDAB", "BADC", "DCBA")

# 字节序因子表：给定网络字节序(高字节在前)的原始字节，按下标重排后即为标准大端值。
# ABCD=不交换；CDAB=16 位字交换；BADC=字内字节交换；DCBA=整体倒序。
# 单寄存器(2 字节)没有"字交换"概念，CDAB 等价于 ABCD、BADC 等价于 DCBA。
BYTE_ORDER_FACTORS: dict[str, dict[int, tuple[int, ...]]] = {
    "ABCD": {
        2: (0, 1),
        4: (0, 1, 2, 3),
        8: (0, 1, 2, 3, 4, 5, 6, 7),
    },
    "CDAB": {
        2: (0, 1),
        4: (2, 3, 0, 1),
        8: (2, 3, 0, 1, 6, 7, 4, 5),
    },
    "BADC": {
        2: (1, 0),
        4: (1, 0, 3, 2),
        8: (1, 0, 3, 2, 5, 4, 7, 6),
    },
    "DCBA": {
        2: (1, 0),
        4: (3, 2, 1, 0),
        8: (7, 6, 5, 4, 3, 2, 1, 0),
    },
}

# ---------- 协议枚举 ----------
PROTOCOLS: tuple[str, ...] = (
    "modbus_tcp", "modbus_rtu_tcp", "modbus_rtu_serial", "siemens_s7", "manual",
)
MODBUS_PROTOCOLS: tuple[str, ...] = ("modbus_tcp", "modbus_rtu_tcp", "modbus_rtu_serial")
S7_PROTOCOL: str = "siemens_s7"

# ---------- 西门子 S7 寻址枚举（与 schema.sql 的列注释、siemens_s7._resolve_area 严格一致） ----------
# 这三个元组放在这里而不是各 API 里：设备表与点位表的校验必须用同一份，
# 否则「设备能存进去、点位却存不进去」这类半通状态会从两侧分叉出来。
S7_CPU_TYPES: tuple[str, ...] = ("S71200", "S7300", "S7400", "S71500")
# 存储区在全项目里有两种写法：PLC 侧惯用的 M/I/Q，与 S7 协议文档里的 MK/PE/PA。
# `siemens_s7._resolve_area` 两者都收（M→MK、I→PE、Q→PA），这里必须保持同一接受集，
# 少列一个就会让「驱动能读、接口不让存」——这是最难自证的一类不一致。
S7_AREA_CODES: tuple[str, ...] = ("DB", "M", "I", "Q", "PE", "PA", "MK")
S7_FUNC_CODE: int = 0            # S7 无功能码概念，用 0 与 Modbus 的 3/4 区分
MODBUS_FUNC_CODES: tuple[int, ...] = (3, 4)
MAX_BIT_OFFSET: int = 7          # bool 点位在一个字节内的位号 0~7
MAX_S7_RACK: int = 7
MAX_S7_SLOT: int = 31

# ---------- API 共享约定 ----------
RESOURCES: frozenset[str] = frozenset({
    "node", "device", "point", "energy_category",
    "meter", "meter_point", "tariff",
})
PURPOSES: frozenset[str] = frozenset({
    "total", "production", "hvac", "lighting", "other",
})
SESSION_COOKIE_NAME: str = "ems_session"
SESSION_TTL_SEC: int = 7 * SECONDS_PER_DAY
# 会话 Cookie 的 Secure 标志：纯内网 HTTP 下必须为 False，否则浏览器不回传 Cookie；
# 叠反向代理启用 HTTPS 后设 EMS_COOKIE_SECURE=1 即可打开。
SESSION_COOKIE_SECURE: bool = os.environ.get("EMS_COOKIE_SECURE", "") not in ("", "0", "false")
# 反向代理后取真实来源：默认关闭。
# 挂在 Nginx/Caddy 后面时 request.client.host 恒为 127.0.0.1，登录失败锁定会变成
# 「任何人输错 5 次就锁全厂」——包括正在输正确密码的管理员。开启后按
# X-Forwarded-For 第一跳识别来源；只能在后端不可被直连（仅代理可达）时开启，
# 否则伪造该头即可绕过锁定。
TRUST_PROXY_HEADERS: bool = os.environ.get("EMS_TRUST_PROXY_HEADERS", "") not in ("", "0", "false")

# ---------- HTTP 入口（单进程 uvicorn） ----------
# 默认只绑本机：默认密码是公开的，一旦直接监听 0.0.0.0，同一网段任何人都能抢先
# 用默认口令登录并把密码改掉，把现场管理员锁在外面（v0.1.3 复审 P1-6）。
# 需要手机/其他电脑访问时显式设置 EMS_ALLOW_LAN=1 或 EMS_HOST=0.0.0.0。
ALLOW_LAN: bool = os.environ.get("EMS_ALLOW_LAN", "") not in ("", "0", "false")
HTTP_HOST: str = os.environ.get("EMS_HOST") or ("0.0.0.0" if ALLOW_LAN else "127.0.0.1")
HTTP_PORT: int = _env_int("EMS_PORT", 8000)

# ---------- 版本 ----------
# 单一事实源：FastAPI 元信息、/healthz、看板侧栏都读它，避免三处各写一个版本号
#: 应用版本，同时作为 FastAPI 的 `/openapi.json` 里的 version 字段。
#:
#: **这里的值必须与 git tag 一致**，否则 exe 文件属性里的版本（由 CI 的
#: `make_version_info.py --version <tag>` 生成）会与 API 自报的版本对不上，
#: 现场排查时不知道该信哪个。
#:
#: 版本线说明：本产品是 QECS 的独立版本线，**不是** energy-ems 的 0.2.x 补丁。
#: energy-ems v0.2.0 是本仓库的前身基线（见 CHANGELOG 末尾那一节），
#: 而 QECS 2.0 在它之上增加 S7 采集、受控写入与批次质量追溯，属于大版本跃迁。
APP_VERSION: str = "2.3.0"
