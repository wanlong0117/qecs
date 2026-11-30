"""Pydantic v2 请求模型 + 点位保存校验规则 + 统一 API 响应辅助。

所有写库请求先经这里的模型做类型/范围校验；point 另需满足四条硬规则并做
寄存器区间重叠检查（见 PointValidator / validate_point）。
"""
from __future__ import annotations

import math
from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

import db
from settings import (
    ALERT_NAME_MAX_LEN,
    ALERT_REMARK_MAX_LEN,
    ALERT_RULE_TYPES,
    ALERT_SEVERITIES,
    BYTE_ORDERS,
    DATA_MODES,
    MANUAL_MAX_ABS_VALUE,
    MAX_BIT_OFFSET,
    MAX_S7_RACK,
    MAX_S7_SLOT,
    MODBUS_FUNC_CODES,
    MODBUS_PROTOCOLS,
    PROTOCOLS,
    PURPOSES,
    S7_AREA_CODES,
    S7_CPU_TYPES,
    S7_FUNC_CODE,
    S7_PROTOCOL,
    TOKEN_LABEL_MAX_LEN,
    TYPE_COUNT,
)
# 只取一张纯常量表：`siemens_s7` 不导入 `schemas`（它只从 settings 取配置），
# 所以这里是单向依赖，不构成循环导入。`tests/test_schemas.py` 里有一条
# `import schemas` 的冒烟断言守着这一点。
from siemens_s7 import S7_TYPE_BYTES


def ok(data: Any = None) -> dict[str, Any]:
    """统一成功响应：无业务数据时省略 data 字段。"""
    if data is None:
        return {"ok": True}
    return {"ok": True, "data": data}


def fail(error: str, status_code: int = 400, data: Any = None) -> JSONResponse:
    """统一失败响应：{ok:false,error[,data]} + 明确 HTTP 状态码。

    `data` 可选，用于给前端结构化的失败细节（如删除被引用时的阻塞清单）。
    `error` 字段始终保留且语义不变——老前端只读 error，照常可用。
    """
    content: dict[str, Any] = {"ok": False, "error": str(error)}
    if data is not None:
        content["data"] = data
    return JSONResponse(status_code=status_code, content=content)


class PointValidator:
    """点位参数的硬性校验规则（失败一律抛 ValueError，便于 API 转 400）。"""

    @staticmethod
    def validate_reg_offset(value: Any) -> int:
        """reg_offset 必须是 [0, 65535] 的整数。"""
        try:
            offset = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("reg_offset 必须为整数") from exc
        if not 0 <= offset <= 65535:
            raise ValueError("reg_offset 必须在 0~65535 之间")
        return offset

    @staticmethod
    def validate_reg_count(value: Any) -> int:
        """reg_count 必须是 [1, 125] 的整数（Modbus 单次读上限）。"""
        try:
            count = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("reg_count 必须为整数") from exc
        if not 1 <= count <= 125:
            raise ValueError("reg_count 必须在 1~125 之间")
        return count

    @staticmethod
    def validate_type_count(data_type: str, reg_count: int) -> None:
        """data_type 与 reg_count 必须严格匹配。"""
        dt = str(data_type).lower()
        if dt not in TYPE_COUNT:
            raise ValueError(f"不支持的 data_type: {data_type}")
        if int(reg_count) != TYPE_COUNT[dt]:
            raise ValueError(
                f"data_type={dt} 要求 reg_count={TYPE_COUNT[dt]}，当前为 {reg_count}"
            )

    @staticmethod
    def check_overlap(
        device_id: int,
        slave_id: int,
        func_code: int,
        offset: int,
        count: int,
        exclude_id: int | None = None,
        db_number: int = 0,
        bit_offset: int = 0,
        data_type: str = "",
    ) -> None:
        """同 device + slave + func（+ DB 号）下，[offset, offset+count) 不得与已有区间重叠。

        **为什么要按 `db_number` 分桶**：S7 的字节偏移是「DB 内偏移」，
        DB1.DBB0 与 DB2.DBB0 是两个完全不同的地址。不分桶就只剩两种做法，
        两种都错：全查（把跨 DB 的合法点位判成重叠）或全跳过（同 DB 内的真重叠放过去）。
        分桶让「同 DB 内真重叠仍被拒」，只有跨 DB 才放行。

        **为什么还要看 `bit_offset`**：同一个 DBB 上可以挂 8 个 bool，
        它们的 `reg_offset`/`reg_count` 完全相同、只有位号不同，字节区间必然重合，
        但在 PLC 里互不干扰。所以「同为 bool 且同字节起始、位号不同」不算冲突。
        这是 DB 那条 UNIQUE
        `(device_id, slave_id, func_code, reg_offset, area_code, db_number, bit_offset)`
        的语义，应用层不该比它更严（否则第二个 bool 就建不出来）。

        Modbus（func 3/4）的 `db_number` 恒为 0，分桶对它等价于原来的行为。
        """
        s7_mode: bool = int(func_code) not in MODBUS_FUNC_CODES
        rows = db.query(
            "SELECT id, reg_offset, reg_count, bit_offset, data_type FROM point "
            "WHERE device_id=? AND slave_id=? AND func_code=? AND COALESCE(db_number,0)=?",
            (int(device_id), int(slave_id), int(func_code), int(db_number if s7_mode else 0)),
        )
        start: int = int(offset)
        end: int = start + int(count)
        mine_is_bool: bool = str(data_type or "").lower() == "bool"
        for row in rows:
            if exclude_id is not None and int(row["id"]) == int(exclude_id):
                continue  # 更新时排除自身
            other_start: int = int(row["reg_offset"])
            other_end: int = other_start + int(row["reg_count"])
            if not (start < other_end and other_start < end):
                continue
            if (
                mine_is_bool
                and str(row["data_type"] or "").lower() == "bool"
                and other_start == start
                and int(row["bit_offset"] or 0) != int(bit_offset)
            ):
                continue  # 同一字节上的不同位：物理上互不干扰
            raise ValueError(
                f"寄存器区间 [{start},{end}) 与点位 id={row['id']} "
                f"的 [{other_start},{other_end}) 重叠"
            )


def validate_protocol_consistency(
    protocol: str,
    func_code: int,
    area_code: str,
    db_number: int,
    bit_offset: int,
) -> None:
    """设备协议与点位寻址字段必须配套；不配套抛 ValueError（API 转 400）。

    为什么必须在**保存时**拒绝，而不是采集时兜底：一对错配的字段存进库之后，
    采集线程只会安静地读错地址或抛一个和现场无关的异常，而配置页上六个字段各自
    都「填了」。到那时没人能看出是配对错了——**静默错配比直接 400 难查一个量级**。

    Modbus 侧只校验功能码：`reg_offset`/`reg_count` 对它是完整寻址，
    `area_code` 等 S7 列留默认值即可，不参与判断。
    """
    proto: str = str(protocol or "").strip()
    func: int = int(func_code)
    if proto == S7_PROTOCOL:
        if func != S7_FUNC_CODE:
            raise ValueError(
                "siemens_s7 设备的点位 func_code 必须为 0（S7 没有功能码概念，"
                f"reg_offset 表示字节偏移），收到 func_code={func}"
            )
        area: str = str(area_code or "").strip().upper()
        if area not in S7_AREA_CODES:
            raise ValueError(
                f"area_code 仅支持 {', '.join(S7_AREA_CODES)}，收到 {area_code!r}"
            )
        if area == "DB" and int(db_number) < 1:
            # DB0 在 S7 上不是合法数据块：读它必然失败，而 PLC 回的是
            # `CPU : Item not available`，看着像 PLC 侧组态问题，实际是录入时漏填。
            raise ValueError("area_code=DB 时 db_number 必须 >= 1（如 DB1 填 1）")
        if int(db_number) < 0:
            raise ValueError("db_number 不能为负数")
        if not 0 <= int(bit_offset) <= MAX_BIT_OFFSET:
            raise ValueError(f"bit_offset 必须在 0~{MAX_BIT_OFFSET} 之间，收到 {bit_offset}")
        return
    if proto in MODBUS_PROTOCOLS:
        if func not in MODBUS_FUNC_CODES:
            raise ValueError(
                f"{proto} 设备的点位 func_code 必须为 3（保持寄存器）或 4（输入寄存器），"
                f"收到 func_code={func}"
            )
        # S7 专用列在 Modbus 点位上必须留默认值。不放行是为了让重叠检查的
        # 「按 db_number 分桶」保持诚实：一条 db_number=5 的 Modbus 点位会落进
        # 一个没人查的桶，与别的点位重叠也不会被发现——那比直接拒更难查。
        if int(db_number) != 0 or int(bit_offset) != 0:
            raise ValueError(
                "db_number / bit_offset 是 S7 专用列，Modbus 点位请留默认值 0"
            )


def _device_protocol(device_id: Any) -> str:
    """取点位所属设备的协议；设备不存在时给出可操作的报错。"""
    try:
        key: int = int(device_id)
    except (TypeError, ValueError) as exc:
        raise ValueError("device_id 必须为整数") from exc
    row: Any = db.query_one("SELECT protocol FROM device WHERE id=?", (key,))
    if row is None:
        raise ValueError(f"device_id={key} 指向的设备不存在（请先创建设备再建点位）")
    return str(row["protocol"])


def validate_point(body: dict[str, Any], exclude_id: int | None = None) -> None:
    """点位保存的四条硬校验 + 协议一致性 + 区间重叠检查，失败抛 ValueError。

    `reg_count` 的单位**随协议不同**，这一点是本节最容易读错的地方：

        Modbus（func 3/4）：reg_count 是 **16 位寄存器个数**（f32 = 2）
        S7（func 0）      ：reg_count 是 **字节数**        （f32 = 4）

    所以类型/数量匹配检查必须放在「已知协议」之后，不能像旧版那样一开始就用
    `TYPE_COUNT` 判——那张表是 Modbus 口径，拿它判 S7 会把正确的 f32(4) 拒掉，
    而放行 f32(2) 之后驱动会按 `point_byte_size` 读 4 字节、`check_overlap` 却按
    2 字节算区间：两个数从此各说各话。
    """
    offset: int = PointValidator.validate_reg_offset(body.get("reg_offset"))
    count: int = PointValidator.validate_reg_count(body.get("reg_count"))
    data_type: str = str(body.get("data_type", "")).lower()
    byte_order: str = str(body.get("byte_order", "ABCD")).upper()

    try:
        func_code = int(body.get("func_code", 3))
    except (TypeError, ValueError) as exc:
        raise ValueError("func_code 必须为整数") from exc
    # 0 是 S7 专用（无功能码概念），3/4 是 Modbus；其余一律拒绝。
    if func_code not in (*MODBUS_FUNC_CODES, S7_FUNC_CODE):
        raise ValueError("func_code 仅支持 0（西门子 S7）、3（保持寄存器）或 4（输入寄存器）")
    if byte_order not in BYTE_ORDERS:
        raise ValueError(f"byte_order 仅支持 {', '.join(BYTE_ORDERS)}")

    device_id: Any = body.get("device_id")
    slave_id: Any = body.get("slave_id")
    if device_id is None or slave_id is None:
        raise ValueError("device_id 与 slave_id 为必填项")

    protocol: str = _device_protocol(device_id)
    area_code: str = str(body.get("area_code") or "DB").upper()
    db_number: int = int(body.get("db_number") or 0)
    bit_offset: int = int(body.get("bit_offset") or 0)

    if protocol == S7_PROTOCOL:
        s7_bytes: int | None = S7_TYPE_BYTES.get(data_type)
        if s7_bytes is None:
            raise ValueError(f"S7 驱动不支持的数据类型: {data_type}")
        if count != s7_bytes:
            raise ValueError(
                "S7 点位的 reg_count 是字节数："
                f"data_type={data_type} 要求 reg_count={s7_bytes}，当前为 {count}"
            )
    else:
        PointValidator.validate_type_count(data_type, count)

    validate_protocol_consistency(protocol, func_code, area_code, db_number, bit_offset)

    is_writable: int = int(body.get("is_writable") or 0)
    if is_writable == 1:
        # 控制写入的四道闸里有一道是「数值在 [write_min_val, write_max_val] 内」，
        # 两个值都可空 → 那道闸对可写点位形同不存在。可写就必须有安全上下限。
        w_min: Any = body.get("write_min_val")
        w_max: Any = body.get("write_max_val")
        if w_min is None or w_max is None:
            raise ValueError(
                "is_writable=1 的点位必须同时填写 write_min_val 与 write_max_val"
                "（否则控制写入没有安全上下限，等于关掉四道闸里的一道）"
            )
        if float(w_min) > float(w_max):
            raise ValueError(
                f"write_min_val({float(w_min)}) 不能大于 write_max_val({float(w_max)})"
            )

    PointValidator.check_overlap(
        device_id, slave_id, func_code, offset, count, exclude_id,
        db_number=db_number, bit_offset=bit_offset, data_type=data_type,
    )


class _BaseIn(BaseModel):
    """所有请求模型共享：忽略多余字段，避免前端多传字段导致 422。"""
    model_config = ConfigDict(extra="ignore")


class LoginIn(_BaseIn):
    password: str
    username: str = ""


class UserCreateIn(_BaseIn):
    username: str
    password: str
    display_name: str = ""
    level: int = 0


class UserUpdateIn(_BaseIn):
    display_name: str | None = None
    level: int | None = None
    is_enabled: int | None = None
    password: str | None = None


class PasswordIn(_BaseIn):
    old_password: str
    new_password: str


class NodeIn(_BaseIn):
    name: str
    parent_id: int | None = None
    kind: str = "area"
    sort_order: int = 0
    is_active: int = 1
    remark: str | None = None


class DeviceIn(_BaseIn):
    name: str
    node_id: int | None = None
    protocol: str = "modbus_tcp"
    host: str
    port: int = 502
    # 串口校验位：现场 8E1 的表必须填 E，旧版写死 N 时连不上且看不出原因
    parity: str = "N"
    timeout_ms: int = 3000
    retry: int = 2
    poll_interval: int = 60
    is_enabled: int = 1
    last_ok_at: int | None = None
    last_error: str | None = None
    remark: str | None = None
    # ---- QECS 2.0：西门子 S7 寻址与远程控制开关 ----
    # 这四个字段原先只存在于 schema.sql，请求模型里没有 → `model_dump()` 会把它们
    # 静默丢掉，于是**通过 API 永远建不出可用的 S7 设备，也永远改不动
    # is_controllable**。后者是安全开关：现场想关掉某台设备的远程写权限时，
    # 开关不可达，等于权限只能开不能关。
    # 默认值必须与 schema.sql 的 DEFAULT 逐字一致（S71200 / 0 / 1 / 0），
    # 否则「不填」在 API 与直连 SQL 两条路径上会落成两个不同的设备。
    s7_cpu_type: str = "S71200"
    s7_rack: int = 0
    s7_slot: int = 1
    # 默认 0 = 默认全禁，这是既有安全模型：要写 PLC 必须显式打开。
    is_controllable: int = 0
    # 演示数据的标记位。原先也只存在于 schema.sql：漏了它，「把演示设备标成非演示」
    # 与「清空演示数据」都会静默失效（请求 200、字段没变）。
    is_demo: int = 0

    @field_validator("s7_cpu_type")
    @classmethod
    def _cpu_type(cls, value: str) -> str:
        cpu: str = str(value or "S71200").strip().upper()
        if cpu not in S7_CPU_TYPES:
            raise ValueError(f"s7_cpu_type 仅支持 {', '.join(S7_CPU_TYPES)}")
        return cpu

    @field_validator("s7_rack")
    @classmethod
    def _rack(cls, value: int) -> int:
        if not 0 <= int(value) <= MAX_S7_RACK:
            raise ValueError(f"s7_rack 必须在 0~{MAX_S7_RACK} 之间")
        return int(value)

    @field_validator("s7_slot")
    @classmethod
    def _slot(cls, value: int) -> int:
        if not 0 <= int(value) <= MAX_S7_SLOT:
            raise ValueError(f"s7_slot 必须在 0~{MAX_S7_SLOT} 之间")
        return int(value)

    @field_validator("is_controllable", "is_demo")
    @classmethod
    def _flags(cls, value: int, info: ValidationInfo) -> int:
        """0/1 标志位统一校验。两个字段共用一条：它们是同一类东西，
        分两条写迟早只改一条（`is_demo` 就是这么被漏掉的）。"""
        flag: int = int(value)
        if flag not in (0, 1):
            raise ValueError(f"{info.field_name} 仅支持 0 或 1")
        return flag

    @field_validator("parity")
    @classmethod
    def _parity(cls, value: str) -> str:
        normalized: str = str(value or "N").strip().upper()[:1] or "N"
        if normalized not in ("N", "E", "O"):
            raise ValueError("parity 仅支持 N / E / O")
        return normalized

    @field_validator("protocol")
    @classmethod
    def _protocol(cls, value: str) -> str:
        if value not in PROTOCOLS:
            raise ValueError(f"protocol 仅支持 {', '.join(PROTOCOLS)}")
        return value

    @field_validator("port")
    @classmethod
    def _port(cls, value: int, info: ValidationInfo) -> int:
        protocol: str = str(info.data.get("protocol", "modbus_tcp"))
        if protocol == "modbus_rtu_serial":
            # 串口设备 port 承载波特率（如 115200），不受 TCP 端口上限约束；
            # 0 或负数不是合法波特率，必须报错而不是静默回退 9600
            if not 50 <= value <= 4_000_000:
                raise ValueError("串口波特率必须在 50~4000000 之间")
            return value
        if not 1 <= value <= 65535:
            raise ValueError("port 必须在 1~65535 之间")
        return value

    @field_validator("timeout_ms")
    @classmethod
    def _timeout(cls, value: int) -> int:
        if not 1 <= value <= 60000:
            raise ValueError("timeout_ms 必须在 1~60000 之间")
        return value

    @field_validator("retry")
    @classmethod
    def _retry(cls, value: int) -> int:
        if not 0 <= value <= 10:
            raise ValueError("retry 必须在 0~10 之间")
        return value

    @field_validator("poll_interval")
    @classmethod
    def _poll(cls, value: int) -> int:
        if value < 1:
            raise ValueError("poll_interval 必须 >= 1 秒")
        return value


class PointIn(_BaseIn):
    name: str
    device_id: int
    slave_id: int
    func_code: int = 3
    reg_offset: int
    reg_count: int = 2
    data_type: str
    byte_order: str = "ABCD"
    scale: float = 1.0
    offset_const: float = 0.0
    min_val: float | None = None
    max_val: float | None = None
    unit: str | None = None
    is_enabled: int = 1
    remark: str | None = None
    # ---- QECS 2.0：西门子 S7 寻址与可写控制 ----
    # 与 DeviceIn 同一个病因：这些列在 schema.sql 里有，请求模型里没有，
    # `model_dump()` 一过就全丢 → **通过 API 根本建不出 S7 点位**，
    # 现场即使修好了协议导入也配不出真 PLC。默认值逐字对齐 schema.sql。
    area_code: str = "DB"
    db_number: int = 0
    bit_offset: int = 0
    is_writable: int = 0
    is_demo: int = 0
    write_min_val: float | None = None   # 写入安全下限；NULL = 不限制（但可写点位必须填，见 validate_point）
    write_max_val: float | None = None
    # 已废弃列：采集与聚合只看 meter_point.role。留在这里是为了让旧库的值能被原样读回、
    # 不被一次「更新名称」抹成默认值；不做取值枚举校验（旧库里存在 energy/power/other/telemetry
    # 等多种历史写法，收紧只会让现场改个名字都失败）。
    point_role: str = "energy"

    @field_validator("reg_offset")
    @classmethod
    def _offset(cls, value: int) -> int:
        return PointValidator.validate_reg_offset(value)

    @field_validator("reg_count")
    @classmethod
    def _count(cls, value: int) -> int:
        return PointValidator.validate_reg_count(value)

    @field_validator("data_type")
    @classmethod
    def _data_type(cls, value: str) -> str:
        dt = str(value).lower()
        if dt not in TYPE_COUNT:
            raise ValueError(f"不支持的 data_type: {value}")
        return dt

    @field_validator("byte_order")
    @classmethod
    def _byte_order(cls, value: str) -> str:
        order = str(value).upper()
        if order not in BYTE_ORDERS:
            raise ValueError(f"byte_order 仅支持 {', '.join(BYTE_ORDERS)}")
        return order

    @field_validator("func_code")
    @classmethod
    def _func(cls, value: int) -> int:
        func: int = int(value)
        if func not in (*MODBUS_FUNC_CODES, S7_FUNC_CODE):
            raise ValueError("func_code 仅支持 0（西门子 S7）、3 或 4（Modbus）")
        return func

    @field_validator("area_code")
    @classmethod
    def _area_code(cls, value: str) -> str:
        area: str = str(value or "DB").strip().upper()
        if area not in S7_AREA_CODES:
            raise ValueError(f"area_code 仅支持 {', '.join(S7_AREA_CODES)}")
        return area

    @field_validator("db_number")
    @classmethod
    def _db_number(cls, value: int) -> int:
        number: int = int(value)
        if number < 0:
            raise ValueError("db_number 不能为负数")
        return number

    @field_validator("bit_offset")
    @classmethod
    def _bit_offset(cls, value: int) -> int:
        bit: int = int(value)
        if not 0 <= bit <= MAX_BIT_OFFSET:
            raise ValueError(f"bit_offset 必须在 0~{MAX_BIT_OFFSET} 之间")
        return bit

    @field_validator("is_writable", "is_demo")
    @classmethod
    def _is_writable(cls, value: int, info: ValidationInfo) -> int:
        flag: int = int(value)
        if flag not in (0, 1):
            raise ValueError(f"{info.field_name} 仅支持 0 或 1")
        return flag

    @field_validator("point_role")
    @classmethod
    def _point_role(cls, value: str) -> str:
        role: str = str(value or "energy").strip()
        return role or "energy"

    @model_validator(mode="after")
    def _check_type_count(self) -> "PointIn":
        """跨字段校验：`reg_count` 必须与 `data_type` 匹配，**两套口径都算匹配**。

        模型层拿不到设备协议（那要查库，模型不该查库），所以这里只能做「不可能对」
        的拦截：`reg_count` 既不是 Modbus 的寄存器数、也不是 S7 的字节数 → 拒。
        真正的口径判定在 `validate_point`（那里知道协议，只认其中一套）。

        为什么不直接照旧用 `TYPE_COUNT`：那张表是 Modbus 口径（f32 = 2 个 16 位寄存器），
        而 S7 的 f32 是 4 个字节。只用 Modbus 口径会把合法的 S7 f32(4) 拒在门口，
        表现出来是「S7 建不了 f32 点位」，而且错误信息（要求 reg_count=2）会把人
        引去改成一个错的值。
        """
        modbus_count: int | None = TYPE_COUNT.get(self.data_type)
        s7_count: int | None = S7_TYPE_BYTES.get(self.data_type)
        allowed: set[int] = {
            value for value in (modbus_count, s7_count) if value is not None
        }
        if not allowed:
            raise ValueError(f"不支持的 data_type: {self.data_type}")
        if self.reg_count not in allowed:
            expected: str = " 或 ".join(str(value) for value in sorted(allowed))
            raise ValueError(
                f"data_type={self.data_type} 要求 reg_count={expected}"
                f"（Modbus 按 16 位寄存器计，S7 按字节计），当前为 {self.reg_count}"
            )
        return self

    @model_validator(mode="after")
    def _check_write_bounds(self) -> "PointIn":
        """可写点位必须带齐安全上下限，且下限不得大于上限。

        请求模型这一层就拦住，是为了让「填了 is_writable 却忘了上下限」当场 400；
        `validate_point` 里还有一道同样的判断，那条管的是**直连服务层**与
        「更新时只改了 is_writable」这两条绕过模型的路径。
        """
        if self.is_writable == 1:
            if self.write_min_val is None or self.write_max_val is None:
                raise ValueError(
                    "is_writable=1 的点位必须同时填写 write_min_val 与 write_max_val"
                )
            if not (math.isfinite(self.write_min_val) and math.isfinite(self.write_max_val)):
                raise ValueError("write_min_val / write_max_val 必须是有限数值")
            if self.write_min_val > self.write_max_val:
                raise ValueError("write_min_val 不能大于 write_max_val")
        return self


class EnergyCategoryIn(_BaseIn):
    """能源分类请求模型。

    v0.1.4 起只接受电（kWh）：聚合、电价与报表都按「累计电量 kWh」口径实现，
    水表/气表接进来会被标成 kWh 并按电价计费，比不支持更危险。
    """

    name: str
    unit: str

    @field_validator("unit")
    @classmethod
    def _unit(cls, value: str) -> str:
        unit: str = str(value).strip()
        if unit != "kWh":
            raise ValueError("当前版本仅支持电（unit=kWh）；水/气计量需等按分类换算的口径实现")
        return unit


class MeterIn(_BaseIn):
    """计量表请求模型。

    daily_8am 已于 v0.1.4 废弃：日切点是全局配置（EMS_DAY_START_HOUR），
    按表设置从未被聚合读取，留着只会让现场以为「这块表单独按 08:00 结算」。
    数据库列保留用于兼容旧库，但接口不再接受该字段。

    shutdown_power_w 是停机判定阈值（W）：该小时平均功率低于它就当停机，
    不计入日结算的覆盖率分母。留空则用全局 EMS_SHUTDOWN_POWER_W（0=不判定）。

    max_reading_kwh 是累计电量量程（kWh）：机械表走到满量程会归零重计，
    填了量程才能把「读数回退」判定为翻转并补回那一小时的用量。留空则维持
    「按 0 计 + METER_RESET 留痕」的保守行为。
    """

    name: str
    node_id: int
    category_id: int
    purpose: str = "total"
    is_counted: int = 1
    is_enabled: int = 1
    shutdown_power_w: float | None = None
    max_reading_kwh: float | None = None
    remark: str | None = None

    @field_validator("purpose")
    @classmethod
    def _purpose(cls, value: str) -> str:
        if value not in PURPOSES:
            raise ValueError(f"purpose 仅支持 {', '.join(sorted(PURPOSES))}")
        return value

    @field_validator("shutdown_power_w")
    @classmethod
    def _shutdown_power(cls, value: float | None) -> float | None:
        """阈值必须有限且非负；inf/nan 会让「功率 < 阈值」恒成立，整天都被判停机。"""
        if value is None:
            return None
        if not math.isfinite(value):
            raise ValueError("停机阈值必须是有限数值")
        if value < 0:
            raise ValueError("停机阈值不能为负（0 表示不判定停机）")
        if value > MANUAL_MAX_ABS_VALUE:
            raise ValueError("停机阈值过大，请确认单位是 W")
        return value

    @field_validator("max_reading_kwh")
    @classmethod
    def _max_reading(cls, value: float | None) -> float | None:
        """量程必须为正有限值。

        填 0 或负数会被聚合侧当成「不修正」，等于静默失效；填 inf/nan 更会让
        「量程 − 旧值」算出 inf，直接污染 hourly。因此在这里就拒掉，让填错的人
        当场看到 400，而不是三个月后发现电量少了。
        """
        if value is None:
            return None
        if not math.isfinite(value):
            raise ValueError("表计量程必须是有限数值")
        if value <= 0:
            raise ValueError("表计量程必须大于 0（留空表示不做翻转修正）")
        if value > MANUAL_MAX_ABS_VALUE:
            raise ValueError("表计量程过大，请确认单位是 kWh")
        return value


class MeterPointIn(_BaseIn):
    meter_id: int
    point_id: int
    role: str = "reading"

    @field_validator("role")
    @classmethod
    def _role(cls, value: str) -> str:
        if value not in ("reading", "power"):
            raise ValueError("role 仅支持 reading 或 power")
        return value


class TariffIn(_BaseIn):
    name: str
    price_cent: int
    start_hour: int | None = None
    end_hour: int | None = None
    is_default: int = 0

    @field_validator("price_cent")
    @classmethod
    def _price(cls, value: int) -> int:
        if value < 0:
            raise ValueError("price_cent 不能为负数")
        return value

    @model_validator(mode="after")
    def _hours(self) -> "TariffIn":
        """时段电价必须成对出现且 0 ≤ start < end ≤ 24（本地小时，右开区间）。"""
        if (self.start_hour is None) != (self.end_hour is None):
            raise ValueError("start_hour 与 end_hour 必须同时填写或同时留空")
        if self.start_hour is not None and self.end_hour is not None:
            if not 0 <= int(self.start_hour) < int(self.end_hour) <= 24:
                raise ValueError("时段电价须满足 0 ≤ start_hour < end_hour ≤ 24")
        return self


class SettleIn(_BaseIn):
    day_start: int | None = None  # 省略则结算最近一个完整日（昨日 UTC 00:00）


class ManualIn(_BaseIn):
    """POST /api/manual 手动录入请求模型。"""

    point_id: int
    ts: int                       # Unix 秒 UTC，允许历史补录
    value: float
    operator: str
    remark: str | None = None

    @field_validator("ts")
    @classmethod
    def _ts(cls, value: int) -> int:
        if int(value) <= 0:
            raise ValueError("ts 必须为正的 Unix 秒时间戳")
        return int(value)

    @field_validator("operator")
    @classmethod
    def _operator(cls, value: str) -> str:
        if not str(value).strip():
            raise ValueError("operator 不能为空")
        return str(value).strip()

    @field_validator("value")
    @classmethod
    def _value(cls, value: float) -> float:
        number: float = float(value)
        if not math.isfinite(number):
            raise ValueError("value 必须为有限数值（不接受 inf/nan）")
        if abs(number) > MANUAL_MAX_ABS_VALUE:
            raise ValueError(
                f"value 超出合理范围（|value| ≤ {MANUAL_MAX_ABS_VALUE:g}），请核对单位与小数点"
            )
        return number


class ReportQueryIn(_BaseIn):
    """报表导出查询模型（GET 用 Query 参数，模型定义供内部组装过滤项复用）。"""

    kind: str = "daily"
    fmt: str = "xlsx"
    meter_id: int | None = None
    from_: int | None = Field(default=None, alias="from")
    to: int | None = None
    purpose: str | None = None
    node_id: int | None = None
    is_final: int | None = None

    @field_validator("kind")
    @classmethod
    def _kind(cls, value: str) -> str:
        if value not in ("daily", "weekly", "monthly"):
            raise ValueError("kind 仅支持 daily/weekly/monthly")
        return value

    @field_validator("fmt")
    @classmethod
    def _fmt(cls, value: str) -> str:
        if value not in ("xlsx", "pdf"):
            raise ValueError("fmt 仅支持 xlsx/pdf")
        return value


class ModeIn(_BaseIn):
    """POST /api/mode/switch 请求模型。"""

    data_mode: str

    @field_validator("data_mode")
    @classmethod
    def _data_mode(cls, value: str) -> str:
        mode: str = str(value).lower()
        if mode not in DATA_MODES:
            raise ValueError(f"data_mode 仅支持 {', '.join(DATA_MODES)}")
        return mode


class TokenIn(_BaseIn):
    """POST /api/token 请求模型：label 必填，expires_at 缺省表示永久有效。"""

    label: str
    expires_at: int | None = None
    remark: str | None = None

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        name: str = str(value).strip()
        if not name:
            raise ValueError("label 不能为空（列表里要靠它区分是哪个 Token）")
        if len(name) > TOKEN_LABEL_MAX_LEN:
            raise ValueError(f"label 最长 {TOKEN_LABEL_MAX_LEN} 字符")
        return name

    @field_validator("expires_at")
    @classmethod
    def _expires_at(cls, value: int | None) -> int | None:
        if value is None:
            return None
        moment: int = int(value)
        if moment <= 0:
            raise ValueError("expires_at 必须是正的 Unix 秒时间戳；永久有效请省略该字段")
        return moment


class RetentionIn(_BaseIn):
    """PUT /api/config/retention 请求模型。

    越界值由 aggregation.clamp_retention 夹到合法区间（天数 7~3650、条数 1000~1000000），
    不在这里抛 400：现场本来就不清楚上限，夹紧比拒绝更好用；但类型错误必须拦。
    """

    reading_days: int
    event_log_max_rows: int


# ---------------------------------------------------------------------------
# 告警规则（v0.2.0 批次 2）
# ---------------------------------------------------------------------------
# 每个 rule_type 允许填哪些目标维度。放在这里而不是散在 API 里：新建与更新
# （更新是「合并后的完整规则」再校验）必须用同一张表，否则两条路径会分叉。
ALERT_TARGET_FIELDS: dict[str, tuple[str, ...]] = {
    "device_offline": ("device_id",),
    "collect_fail": ("device_id",),
    "power_anomaly": ("point_id",),
    "settle_missing": (),
}


def validate_alert_rule(rule: dict[str, Any]) -> dict[str, Any]:
    """校验（并规范化）一条告警规则的完整形态；非法抛 ValueError（API 转 400）。

    为什么必须校验「维度组合」而不是只校验字段类型：`settle_missing` 挂上 `device_id`
    之后，引擎照样每 tick 跑、`alert_state` 照样写，但**永远不会命中**——现场看到的是
    「规则建好了却不报警」，最难排查。宁可在保存时挡掉。
    """
    rule_type: str = str(rule.get("rule_type") or "").strip()
    if rule_type not in ALERT_RULE_TYPES:
        raise ValueError(f"rule_type 必须是 {'/'.join(ALERT_RULE_TYPES)} 之一，收到 {rule_type!r}")

    severity: str = str(rule.get("severity") or "warn").strip()
    if severity not in ALERT_SEVERITIES:
        raise ValueError(f"severity 必须是 {'/'.join(ALERT_SEVERITIES)} 之一")

    name: str = str(rule.get("name") or "").strip()
    if not name:
        raise ValueError("规则名称不能为空（通知标题与列表里都要靠它区分）")
    if len(name) > ALERT_NAME_MAX_LEN:
        raise ValueError(f"规则名称最长 {ALERT_NAME_MAX_LEN} 字符")
    remark: Any = rule.get("remark")
    if remark is not None and len(str(remark)) > ALERT_REMARK_MAX_LEN:
        raise ValueError(f"备注最长 {ALERT_REMARK_MAX_LEN} 字符")

    allowed: tuple[str, ...] = ALERT_TARGET_FIELDS[rule_type]
    filled: dict[str, int] = {}
    for field_name in ("device_id", "meter_id", "point_id"):
        value: Any = rule.get(field_name)
        if value is None or value == "":
            continue
        try:
            number: int = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field_name} 必须是整数") from exc
        if number <= 0:
            raise ValueError(f"{field_name} 必须是正整数")
        filled[field_name] = number
    if "meter_id" in filled and "meter_id" not in allowed:
        raise ValueError("当前版本没有按表（meter）维度的告警规则，请按设备或点位配置")
    for field_name in filled:
        if field_name not in allowed:
            raise ValueError(
                f"{rule_type} 规则不支持 {field_name}（只允许 {', '.join(allowed) or '全局'}）"
            )

    normalized: dict[str, Any] = dict(rule)
    normalized["rule_type"] = rule_type
    normalized["name"] = name
    normalized["severity"] = severity
    normalized["remark"] = None if remark is None else str(remark).strip() or None
    for field_name in ("device_id", "meter_id", "point_id"):
        normalized[field_name] = filled.get(field_name)
    normalized["threshold_sec"] = _bounded_int(rule.get("threshold_sec"), "threshold_sec", 0, 86400)
    normalized["fail_count"] = _bounded_int(rule.get("fail_count"), "fail_count", 1, 1000)
    normalized["window_sec"] = _bounded_int(rule.get("window_sec"), "window_sec", 60, 86400)
    normalized["min_occurrences"] = _bounded_int(
        rule.get("min_occurrences"), "min_occurrences", 1, 100000
    )
    suppress_sec: int | None = _bounded_int(rule.get("suppress_sec"), "suppress_sec", 0, 604800)
    normalized["suppress_sec"] = suppress_sec if suppress_sec is not None else 1800
    normalized["notify_recovery"] = 1 if _as_flag(rule.get("notify_recovery"), 1) else 0
    normalized["is_enabled"] = 1 if _as_flag(rule.get("is_enabled"), 1) else 0
    return normalized


def _bounded_int(value: Any, field_name: str, low: int, high: int) -> int | None:
    """可空整数 + 区间校验；None 表示「用引擎默认值」。"""
    if value is None or value == "":
        return None
    try:
        number: int = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} 必须是整数") from exc
    if number < low or number > high:
        raise ValueError(f"{field_name} 必须在 {low}~{high} 之间")
    return number


def _as_flag(value: Any, default: int) -> int:
    """把各种「真」写法归一成 1/0（前端可能传 true / "1" / 1）。"""
    if value is None or value == "":
        return default
    if isinstance(value, str):
        return 0 if value.strip().lower() in ("0", "false", "no", "off") else 1
    return 1 if value else 0


class AlertRuleIn(_BaseIn):
    """POST /api/alert/rules 与 PUT /api/alert/rules/{id} 的请求模型。

    全部字段可空：更新走「合并后整体校验」（见 `validate_alert_rule`），
    这样只改 `is_enabled` 的请求不必把整条规则重传一遍。
    """

    rule_type: str
    name: str
    device_id: int | None = None
    meter_id: int | None = None
    point_id: int | None = None
    severity: str = "warn"
    threshold_sec: int | None = None
    fail_count: int | None = None
    window_sec: int | None = None
    min_occurrences: int | None = None
    suppress_sec: int | None = None
    notify_recovery: int | None = None
    is_enabled: int | None = None
    remark: str | None = None

    def normalized(self) -> dict[str, Any]:
        """校验并返回可直接落库的字段字典（非法抛 ValueError → 400）。"""
        return validate_alert_rule(self.model_dump())
