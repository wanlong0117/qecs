"""自写轻量 Modbus 客户端（禁用 pymodbus）：MBAP TCP / RTU-over-TCP / RTU 串口。

三段式：build_adu 组帧 -> read_registers 短连接读写+超时重试 -> parse_response 校验并解寄存器；
decode 按 data_type/byte_order/scale/offset/min-max 把原始寄存器转成工程值与 quality。

v2：新增 BaseModbusClient 抽象与 ModbusRTUTCPClient（CRC16）、ModbusRTUSerialClient（pyserial）；
    保留全部 v1 兼容符号：ModbusClient 别名、模块级 read_registers()/decode()、ModbusError。
"""
from __future__ import annotations

import asyncio
import math
import os
import struct
import time
import weakref
from abc import ABC, abstractmethod
from typing import Any

from settings import (
    BYTE_ORDER_FACTORS,
    BYTE_ORDERS,
    DEFAULT_BAUDRATE,
    DEFAULT_RETRY,
    DEFAULT_TIMEOUT_MS,
    MODBUS_MAX_BYTE_COUNT,
    MODBUS_MAX_REGISTERS,
    QUALITY_OK,
    QUALITY_OUT_OF_RANGE,
    STRUCT_FORMAT,
    TYPE_COUNT,
)

try:  # pyserial 为可选依赖：仅 modbus_rtu_serial 协议需要
    import serial  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - 未安装时惰性报错，不影响 TCP 协议
    serial = None  # type: ignore[assignment]


# ---------------------------------------------------------------- 串口总线互斥
# 一个 COM 口（一根 RS485 线）上通常挂多台从站，各点位在 collector 里是独立任务。
# 两帧交错写下去，从站会回错帧或干脆不回：CRC 校验可能通过、站号校验也可能通过
# （同一总线上确有该站），最终表现为「某台表读数偶尔乱跳」这种最难查的现场故障。
# 因此按端口做进程内互斥，并保证帧间静默 ≥ 3.5 字符时间（Modbus RTU 规范要求）。
#
# 锁按「事件循环 + 端口」两级缓存：asyncio.Lock 首次 await 时会绑定当前循环，
# 之后在另一个循环里再用会抛 RuntimeError（「is bound to a different event loop」）。
# 生产环境只有一个循环，但脚本、测试、以及任何 asyncio.run() 包裹的调用都会换循环，
# 届时一把跨循环缓存的锁就是启动即崩的隐藏地雷。用 WeakKeyDictionary 按循环分组，
# 循环被回收后对应的锁自然释放。
_serial_port_locks: "weakref.WeakKeyDictionary[Any, dict[str, asyncio.Lock]]" = weakref.WeakKeyDictionary()
_serial_last_io: dict[str, float] = {}


def _serial_port_key(port_name: str) -> str:
    """端口键：去空白 + normcase（Windows 上 COM3/com3 视为同一口）。"""
    return os.path.normcase(str(port_name).strip())


def _serial_port_lock(port_name: str) -> asyncio.Lock:
    """取该端口在当前事件循环内的互斥锁（同循环同端口跨客户端实例共享同一把）。"""
    key: str = _serial_port_key(port_name)
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    per_loop: dict[str, asyncio.Lock] | None = _serial_port_locks.get(loop)
    if per_loop is None:
        per_loop = {}
        _serial_port_locks[loop] = per_loop
    lock: asyncio.Lock | None = per_loop.get(key)
    if lock is None:
        lock = asyncio.Lock()
        per_loop[key] = lock
    return lock


def serial_frame_gap_sec(baudrate: int, parity: str = "N") -> float:
    """RTU 帧间静默时间（秒）：3.5 个字符时间。

    一个字符 = 1 起始位 + 8 数据位 +（有校验时 1 位）+ 1 停止位，即 10 或 11 位。
    9600-8N1 约 3.6ms，115200-8N1 约 0.3ms。

    配套计时必须用 `time.perf_counter()` 而不是 `time.monotonic()`：Windows 上
    Python 3.11/3.12 的 monotonic 走 `GetTickCount64`，分辨率 15.6ms，毫秒级的
    帧间隔会被整体量化掉（两次写都落在同一个 tick 里 → 差值为 0 → 帧间静默等于没做）。
    perf_counter 走 QPC，亚微秒分辨率，跨平台可用。
    """
    bits: int = 11 if str(parity or "N").upper() in ("E", "O") else 10
    return 3.5 * bits / float(max(1, int(baudrate)))


class ModbusError(Exception):
    """Modbus 读写失败（含异常响应、校验失败、连接失败）。"""


class ModbusTimeoutError(ModbusError):
    """读取超时（用于区分 quality=1）。"""


class ModbusExceptionResponse(ModbusError):
    """设备返回 Modbus 异常码（func|0x80 + code）。

    异常码是设备对「地址非法/功能不支持」的确定性答复，重试只会再收一次同样的
    异常帧，徒增一轮超时等待，因此单独成类并在读循环中直接抛出、不重试。
    """


def _check_unit(received: int, expected: int | None, frame_name: str) -> None:
    """校验响应单元号（站号）与请求一致，防止多站总线/网关串包被当成自己的数据。"""
    if expected is None:
        return
    if int(received) != int(expected):
        raise ModbusError(
            f"{frame_name} 单元号不匹配：请求 {int(expected)}，响应 {int(received)}"
        )


def decode(registers: list[int], point: dict[str, Any]) -> tuple[float, int]:
    """原始寄存器 -> (工程值, quality)。

    1) 每个寄存器按大端拆 2 字节；2) 按 byte_order 因子表重排；
    3) struct 按 data_type 解包；4) value = raw*scale + offset_const；
    5) 超出 min/max 或非有限数标记 quality=2。
    """
    data_type: str = str(point.get("data_type", "u16")).lower()
    byte_order: str = str(point.get("byte_order", "ABCD")).upper()
    if data_type not in TYPE_COUNT:
        raise ValueError(f"不支持的 data_type: {data_type}")
    if byte_order not in BYTE_ORDERS:
        raise ValueError(f"不支持的 byte_order: {byte_order}")

    need: int = TYPE_COUNT[data_type]
    if len(registers) < need:
        raise ValueError(f"寄存器数量不足：需要 {need}，实际 {len(registers)}")

    raw: bytes = b"".join(struct.pack(">H", int(reg) & 0xFFFF) for reg in registers[:need])
    width: int = len(raw)
    factor: tuple[int, ...] = BYTE_ORDER_FACTORS[byte_order][width]
    ordered: bytes = bytes(raw[index] for index in factor)
    raw_value: float = float(struct.unpack(STRUCT_FORMAT[data_type], ordered)[0])

    def number(key: str, default: float) -> float:
        value: Any = point.get(key, default)
        return default if value is None else float(value)

    value: float = raw_value * number("scale", 1.0) + number("offset_const", 0.0)
    low: Any = point.get("min_val")
    high: Any = point.get("max_val")
    out_of_range: bool = not math.isfinite(value)
    if low is not None and value < float(low):
        out_of_range = True
    if high is not None and value > float(high):
        out_of_range = True
    if out_of_range:
        # 非有限数无法写入 JSON/DB，统一归零并用 quality 标记
        return (0.0 if not math.isfinite(value) else value), QUALITY_OUT_OF_RANGE
    return value, QUALITY_OK


_ENCODE_TYPE_ALIASES: dict[str, str] = {
    "bool": "bool",
    "u16": "u16",
    "uint16": "u16",
    "i16": "s16",
    "int16": "s16",
    "s16": "s16",
    "u32": "u32",
    "uint32": "u32",
    "i32": "s32",
    "int32": "s32",
    "s32": "s32",
    "f32": "f32",
    "float32": "f32",
}

_ENCODE_INT_BOUNDS: dict[str, tuple[int, int]] = {
    "u16": (0, 0xFFFF),
    "s16": (-0x8000, 0x7FFF),
    "u32": (0, 0xFFFFFFFF),
    "s32": (-0x80000000, 0x7FFFFFFF),
}

_BYTE_ORDER_ALIASES: dict[str, str] = {
    "BIG": "ABCD",
    "ABCD": "ABCD",
    "LITTLE": "DCBA",
    "DCBA": "DCBA",
    "CDAB": "CDAB",
    "BADC": "BADC",
}


def _normalize_byte_order(byte_order: str) -> str:
    key = str(byte_order or "ABCD").strip().upper()
    canonical = _BYTE_ORDER_ALIASES.get(key)
    if canonical is None:
        raise ModbusError(f"不支持的 byte_order: {byte_order}")
    return canonical


def encode_register_value(
    value: float | int | bool,
    data_type: str,
    byte_order: str = "big",
    scale: float = 1.0,
    offset: float = 0.0,
) -> list[int]:
    """工程值 -> Modbus 16 位寄存器整数列表（decode 的严格逆变换）。

    1) 反向换算 raw = (value - offset) / scale；
    2) 校验数据类型与上下界并按大端打包；
    3) 按 byte_order 因子表逆重排并拆分为 16 位无符号寄存器列表；
    4) 越界、非有限数或非法类型均抛 ModbusError。
    """
    dtype_raw = str(data_type or "").strip().lower()
    canonical_type = _ENCODE_TYPE_ALIASES.get(dtype_raw)
    if canonical_type is None:
        raise ModbusError(f"不支持的写入 data_type: {data_type}")

    canonical_order = _normalize_byte_order(byte_order)

    try:
        num = float(value)
        sc = float(scale)
        off = float(offset)
    except (TypeError, ValueError) as exc:
        raise ModbusError(f"非法的写入数值或换算参数: {exc}") from exc

    if not (math.isfinite(num) and math.isfinite(sc) and math.isfinite(off)):
        raise ModbusError("写入值及 scale/offset 必须为有限数值")
    if sc == 0.0:
        raise ModbusError("scale 不能为 0")

    raw = (num - off) / sc
    if not math.isfinite(raw):
        raise ModbusError("反向换算结果非有限数值")

    if canonical_type == "bool":
        if raw not in (0.0, 1.0):
            raise ModbusError(f"bool 类型仅支持 0 或 1，收到 {value}")
        return [1 if int(raw) else 0]

    if canonical_type == "f32":
        try:
            ordered = struct.pack(">f", raw)
        except OverflowError as exc:
            raise ModbusError(f"f32 写入值溢出: {raw}") from exc
    else:
        lo, hi = _ENCODE_INT_BOUNDS[canonical_type]
        int_val = int(round(raw))
        if int_val < lo or int_val > hi:
            raise ModbusError(
                f"{canonical_type} 写入值越界: {int_val} 不在 [{lo}, {hi}] 范围内"
            )
        ordered = struct.pack(STRUCT_FORMAT[canonical_type], int_val)

    width = len(ordered)
    factor = BYTE_ORDER_FACTORS[canonical_order][width]
    wire = bytearray(width)
    for pos, src_idx in enumerate(factor):
        wire[src_idx] = ordered[pos]
    return [int(reg) for reg in struct.unpack(f">{width // 2}H", bytes(wire))]


def _crc16(data: bytes) -> int:
    """CRC-16/Modbus：多项式 0xA001，初值 0xFFFF，低字节在前。"""
    crc: int = 0xFFFF
    for byte in data:
        crc ^= int(byte) & 0xFF
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
            crc &= 0xFFFF
    return crc & 0xFFFF


def _rtu_adu(slave: int, pdu: bytes) -> bytes:
    """RTU ADU = 地址(1) + PDU + CRC16(低字节在前)。"""
    crc: int = _crc16(bytes([int(slave) & 0xFF]) + pdu)
    return bytes([int(slave) & 0xFF]) + pdu + bytes([crc & 0xFF, (crc >> 8) & 0xFF])


def _parse_rtu_response(data: bytes, expect_slave: int | None = None) -> list[int]:
    """校验 RTU 响应 CRC 与站号并解 >H 寄存器列表；异常响应抛 ModbusError。"""
    if len(data) < 5:
        raise ModbusError("RTU 响应长度过短")
    frame: bytes = data[:-2]
    received: int = int(data[-2]) | (int(data[-1]) << 8)
    if _crc16(frame) != received:
        raise ModbusError("RTU CRC16 校验失败")
    _check_unit(frame[0], expect_slave, "RTU 响应")
    func: int = frame[1]
    if func & 0x80:
        code: int = frame[2] if len(frame) > 2 else 0
        raise ModbusExceptionResponse(f"Modbus 异常响应 func=0x{func:02X} code={code}")
    if func not in (3, 4):
        raise ModbusError(f"非预期功能码: {func}")
    byte_count: int = frame[2]
    if byte_count < 1 or byte_count > MODBUS_MAX_BYTE_COUNT or byte_count % 2 != 0:
        raise ModbusError(f"非法寄存器字节数: {byte_count}")
    payload: bytes = frame[3:3 + byte_count]
    if len(payload) != byte_count:
        raise ModbusError("响应数据长度与字节数不符")
    registers: tuple[int, ...] = struct.unpack(f">{byte_count // 2}H", payload)
    return [int(value) for value in registers]


class BaseModbusClient(ABC):
    """三协议共用基类：连接参数 + decode + TCP 连接管理 + 抽象帧方法。"""

    def __init__(
        self,
        host: str,
        port: int,
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
        retry: int = DEFAULT_RETRY,
        timeout: float | None = None,
    ) -> None:
        self.host: str = str(host)
        self.port: int = int(port)
        if timeout is not None:
            timeout_ms = max(1, int(round(float(timeout) * 1000)))
        self.timeout_ms: int = int(timeout_ms)
        self.retry: int = int(retry)
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._tx_id: int = 0
        # 最近一次 build_adu 写入的事务号/单元号，供 parse_response 校验回包归属
        self._pending_tx: int | None = None
        self._pending_unit: int | None = None

    async def connect(self) -> None:
        """建立 TCP 连接；已有可用连接时直接复用（串口子类覆盖为空实现）。"""
        if self._writer is not None and not self._writer.is_closing():
            return
        timeout: float = self.timeout_ms / 1000.0
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), timeout=timeout
            )
        except asyncio.TimeoutError as exc:
            raise ModbusTimeoutError(f"连接 {self.host}:{self.port} 超时") from exc
        except OSError as exc:
            raise ModbusError(f"连接 {self.host}:{self.port} 失败: {exc}") from exc
        self._reader, self._writer = reader, writer

    async def close(self) -> None:
        """关闭连接并等待底层资源释放（串口子类覆盖为空实现）。"""
        writer: asyncio.StreamWriter | None = self._writer
        self._writer, self._reader = None, None
        if writer is None:
            return
        writer.close()
        try:
            await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
        except (asyncio.TimeoutError, OSError):
            pass  # 关闭超时不影响业务，连接已标记释放

    def decode(self, registers: list[int], point: dict[str, Any]) -> tuple[float, int]:
        """按点位配置解析寄存器（委托模块级 decode，便于试读复用）。"""
        return decode(registers, point)

    @abstractmethod
    def build_adu(self, slave: int, func: int, offset: int, count: int) -> bytes:
        """组帧：由子类实现 MBAP 或 RTU ADU。"""

    @abstractmethod
    def parse_response(self, data: bytes) -> list[int]:
        """解析响应：由子类实现 MBAP/CRC 校验。"""

    @abstractmethod
    async def read_registers(self, slave: int, func: int, offset: int, count: int) -> list[int]:
        """读取寄存器：由子类实现帧边界与重试。"""


class ModbusTCPClient(BaseModbusClient):
    """最小 Modbus TCP 客户端：每次读毕即关，短连接避免占用网关连接数。"""

    def build_adu(self, slave: int, func: int, offset: int, count: int) -> bytes:
        """组 MBAP(7B) + PDU：事务 ID 自增，协议 ID=0，长度=单元号+PDU。"""
        if func not in (3, 4):
            raise ValueError("func 仅支持 3 或 4")
        if not 1 <= count <= MODBUS_MAX_REGISTERS:
            raise ValueError(f"count 必须在 1~{MODBUS_MAX_REGISTERS} 之间")
        transaction_id: int = self._tx_id & 0xFFFF
        self._tx_id = (self._tx_id + 1) & 0xFFFF
        pdu: bytes = struct.pack(">BHH", func, int(offset) & 0xFFFF, int(count) & 0xFFFF)
        mbap: bytes = struct.pack(">HHHB", transaction_id, 0, len(pdu) + 1, int(slave) & 0xFF)
        self._pending_tx, self._pending_unit = transaction_id, int(slave) & 0xFF
        return mbap + pdu

    def parse_response(
        self, data: bytes, expect_tx: int | None = None, expect_unit: int | None = None
    ) -> list[int]:
        """校验 MBAP/PDU 并解析 >H 寄存器列表；异常响应抛 ModbusError。"""
        if len(data) < 9:
            # 最短合法响应：MBAP 7B + 异常 PDU 2B（func|0x80 + code）
            raise ModbusError("Modbus 响应长度过短")
        tx, protocol, length, unit = struct.unpack(">HHHB", data[:7])
        if protocol != 0:
            raise ModbusError("Modbus 协议标识非 0")
        if expect_tx is not None and int(tx) != int(expect_tx):
            raise ModbusError(f"MBAP 事务号不匹配：请求 {int(expect_tx)}，响应 {int(tx)}")
        _check_unit(unit, expect_unit, "MBAP 响应")
        if length < 3 or len(data) < 6 + length:
            raise ModbusError("Modbus 响应字节数不合法")
        pdu: bytes = data[7:6 + length]
        func: int = pdu[0]
        if func & 0x80:
            code: int = pdu[1] if len(pdu) > 1 else 0
            raise ModbusExceptionResponse(f"Modbus 异常响应 func=0x{func:02X} code={code}")
        if func not in (3, 4):
            raise ModbusError(f"非预期功能码: {func}")
        byte_count: int = pdu[1]
        if byte_count < 1 or byte_count > MODBUS_MAX_BYTE_COUNT or byte_count % 2 != 0:
            raise ModbusError(f"非法寄存器字节数: {byte_count}")
        payload: bytes = pdu[2:2 + byte_count]
        if len(payload) != byte_count:
            raise ModbusError("响应数据长度与字节数不符")
        registers: tuple[int, ...] = struct.unpack(f">{byte_count // 2}H", payload)
        return [int(value) for value in registers]

    async def read_registers(self, slave: int, func: int, offset: int, count: int) -> list[int]:
        """短连接读取寄存器，失败按 retry 次数指数退避重试；读毕必定关闭连接。"""
        if func not in (3, 4):
            raise ValueError("func 仅支持 3 或 4")
        if not 1 <= count <= MODBUS_MAX_REGISTERS:
            raise ValueError(f"count 必须在 1~{MODBUS_MAX_REGISTERS} 之间")
        timeout: float = self.timeout_ms / 1000.0
        last_error: ModbusError = ModbusError("未知读取错误")

        for attempt in range(self.retry + 1):
            try:
                await self.connect()
                assert self._reader is not None and self._writer is not None
                self._writer.write(self.build_adu(slave, func, offset, count))
                expected_tx, expected_unit = self._pending_tx, self._pending_unit
                await self._writer.drain()
                header: bytes = await asyncio.wait_for(self._reader.readexactly(7), timeout=timeout)
                # MBAP.length 计入了单元号，而单元号已在这 7 字节头里，故剩余 PDU 为 length-1
                length: int = struct.unpack(">H", header[4:6])[0]
                # 先校验再读：length=0 会让 readexactly(-1) 抛 ValueError（最后变成一句
                # 看不出所以然的「参数错误」），length=65535 则会一直等到超时白占 64KB。
                # 合法上界：单元号 1B + PDU(功能码 1B + 字节数 1B + 250B 数据)。
                if not 3 <= length <= MODBUS_MAX_BYTE_COUNT + 3:
                    raise ModbusError(f"MBAP 长度字段非法: {length}（合法 3~{MODBUS_MAX_BYTE_COUNT + 3}）")
                body: bytes = await asyncio.wait_for(
                    self._reader.readexactly(length - 1), timeout=timeout
                )
                registers: list[int] = self.parse_response(
                    header + body, expected_tx, expected_unit
                )
                if len(registers) < count:
                    raise ModbusError(f"返回寄存器数量不足：需要 {count}，实际 {len(registers)}")
                return registers[:count]
            except asyncio.TimeoutError:
                last_error = ModbusTimeoutError(f"读取 {self.host}:{self.port} 超时")
            except asyncio.IncompleteReadError as exc:
                last_error = ModbusError(f"响应不完整: {exc}")
            except (OSError, ValueError, struct.error) as exc:
                last_error = ModbusError(str(exc))
            except ModbusExceptionResponse:
                # 异常码是设备的确定性答复，重试只会再收一次同样的帧
                raise
            except ModbusError as exc:
                last_error = exc
            finally:
                await self.close()  # 每次读毕即关，包括失败路径
            if attempt < self.retry:
                await asyncio.sleep(min(0.05 * (2 ** attempt), 1.0))
        raise last_error

    def _next_tx_id(self, tx_id: int | None) -> int:
        if tx_id is None:
            tx = self._tx_id & 0xFFFF
            self._tx_id = (self._tx_id + 1) & 0xFFFF
            return tx
        return int(tx_id) & 0xFFFF

    def build_write_single_coil(
        self,
        unit_id: int,
        address: int,
        on: bool | int,
        tx_id: int | None = None,
    ) -> bytes:
        """组 FC05 写单线圈帧（0xFF00=ON / 0x0000=OFF）。"""
        tx = self._next_tx_id(tx_id)
        coil_val = 0xFF00 if bool(on) else 0x0000
        pdu = struct.pack(">BHH", 0x05, int(address) & 0xFFFF, coil_val)
        mbap = struct.pack(">HHHB", tx, 0, len(pdu) + 1, int(unit_id) & 0xFF)
        self._pending_tx, self._pending_unit = tx, int(unit_id) & 0xFF
        return mbap + pdu

    def build_write_single_register(
        self,
        unit_id: int,
        address: int,
        reg_val: int,
        tx_id: int | None = None,
    ) -> bytes:
        """组 FC06 写单个保持寄存器帧。"""
        val = int(reg_val)
        if not 0 <= val <= 0xFFFF:
            raise ModbusError(f"FC06 寄存器值越界: {val}（需在 0~65535）")
        tx = self._next_tx_id(tx_id)
        pdu = struct.pack(">BHH", 0x06, int(address) & 0xFFFF, val)
        mbap = struct.pack(">HHHB", tx, 0, len(pdu) + 1, int(unit_id) & 0xFF)
        self._pending_tx, self._pending_unit = tx, int(unit_id) & 0xFF
        return mbap + pdu

    def build_write_multiple_registers(
        self,
        unit_id: int,
        address: int,
        regs: list[int] | tuple[int, ...],
        tx_id: int | None = None,
    ) -> bytes:
        """组 FC16 (0x10) 写多个连续保持寄存器帧。"""
        reg_list = [int(r) for r in regs]
        if not 1 <= len(reg_list) <= 123:
            raise ModbusError(f"FC16 寄存器数量须在 1~123 之间，收到 {len(reg_list)}")
        for r in reg_list:
            if not 0 <= r <= 0xFFFF:
                raise ModbusError(f"FC16 寄存器值越界: {r}（需在 0~65535）")
        tx = self._next_tx_id(tx_id)
        byte_count = len(reg_list) * 2
        pdu = struct.pack(">BHHB", 0x10, int(address) & 0xFFFF, len(reg_list), byte_count) + b"".join(
            struct.pack(">H", r) for r in reg_list
        )
        mbap = struct.pack(">HHHB", tx, 0, len(pdu) + 1, int(unit_id) & 0xFF)
        self._pending_tx, self._pending_unit = tx, int(unit_id) & 0xFF
        return mbap + pdu

    def parse_write_response(
        self,
        frame: bytes,
        expected_func: int,
        expected_tx_id: int | None = None,
        expected_unit: int | None = None,
        expected_address: int | None = None,
        expected_value: int | None = None,
    ) -> dict[str, int]:
        """校验 FC05/FC06/FC16 写响应：异常码、事务 ID、单元号及回显地址与值/数量。"""
        if len(frame) < 9:
            raise ModbusError("Modbus 写响应长度过短")
        tx, protocol, length, unit = struct.unpack(">HHHB", frame[:7])
        if protocol != 0:
            raise ModbusError("Modbus 协议标识非 0")
        if expected_tx_id is not None and int(tx) != int(expected_tx_id):
            raise ModbusError(f"MBAP 事务号不匹配：请求 {int(expected_tx_id)}，响应 {int(tx)}")
        _check_unit(unit, expected_unit, "MBAP 写响应")
        if length < 3 or len(frame) < 6 + length:
            raise ModbusError("Modbus 写响应字节数不合法")
        pdu = frame[7:6 + length]
        func = pdu[0]
        if func & 0x80:
            code = pdu[1] if len(pdu) > 1 else 0
            raise ModbusExceptionResponse(f"Modbus 写异常响应 func=0x{func:02X} code={code}")
        if func != int(expected_func):
            raise ModbusError(f"非预期写功能码: 期望 {int(expected_func)}，响应 {func}")
        if len(pdu) < 5:
            raise ModbusError("Modbus 写响应 PDU 长度不足")
        resp_addr, resp_val = struct.unpack(">HH", pdu[1:5])
        if expected_address is not None and resp_addr != (int(expected_address) & 0xFFFF):
            raise ModbusError(
                f"写响应地址不匹配：期望 {int(expected_address) & 0xFFFF}，响应 {resp_addr}"
            )
        if expected_value is not None and resp_val != (int(expected_value) & 0xFFFF):
            raise ModbusError(
                f"写响应回显值/数量不匹配：期望 {int(expected_value) & 0xFFFF}，响应 {resp_val}"
            )
        return {
            "tx_id": int(tx),
            "unit_id": int(unit),
            "func": int(func),
            "address": int(resp_addr),
            "value": int(resp_val),
        }

    async def _send_write_adu(
        self,
        adu: bytes,
        expected_func: int,
        expected_address: int,
        expected_value: int,
    ) -> dict[str, int]:
        """短连接发送单次写帧并校验响应（写操作不做盲目重试以避免重复动作）。"""
        timeout = self.timeout_ms / 1000.0
        expected_tx, expected_unit = self._pending_tx, self._pending_unit
        try:
            await self.connect()
            assert self._reader is not None and self._writer is not None
            self._writer.write(adu)
            await self._writer.drain()
            header = await asyncio.wait_for(self._reader.readexactly(7), timeout=timeout)
            length = struct.unpack(">H", header[4:6])[0]
            if not 3 <= length <= 6:
                raise ModbusError(f"MBAP 写响应长度字段非法: {length}")
            body = await asyncio.wait_for(self._reader.readexactly(length - 1), timeout=timeout)
            return self.parse_write_response(
                header + body,
                expected_func=expected_func,
                expected_tx_id=expected_tx,
                expected_unit=expected_unit,
                expected_address=expected_address,
                expected_value=expected_value,
            )
        except asyncio.TimeoutError as exc:
            raise ModbusTimeoutError(f"写入 {self.host}:{self.port} 超时") from exc
        except asyncio.IncompleteReadError as exc:
            raise ModbusError(f"写响应不完整: {exc}") from exc
        except (OSError, ValueError, struct.error) as exc:
            raise ModbusError(str(exc)) from exc
        finally:
            await self.close()

    async def write_coil(self, unit_id: int, address: int, on: bool | int) -> dict[str, int]:
        """异步 FC05 写单个线圈。"""
        adu = self.build_write_single_coil(unit_id, address, on)
        return await self._send_write_adu(adu, 0x05, address, 0xFF00 if bool(on) else 0x0000)

    async def write_single_register(self, unit_id: int, address: int, reg_val: int) -> dict[str, int]:
        """异步 FC06 写单个保持寄存器。"""
        adu = self.build_write_single_register(unit_id, address, reg_val)
        return await self._send_write_adu(adu, 0x06, address, int(reg_val) & 0xFFFF)

    async def write_registers(
        self, unit_id: int, address: int, regs: list[int] | tuple[int, ...]
    ) -> dict[str, int]:
        """异步 FC16 写多个保持寄存器。"""
        adu = self.build_write_multiple_registers(unit_id, address, regs)
        return await self._send_write_adu(adu, 0x10, address, len(regs))

    async def read_coils(self, unit_id: int, address: int, count: int = 1) -> list[int]:
        """异步 FC01 读线圈状态（用于 FC05 写后回读闭环）。"""
        if not 1 <= count <= 2000:
            raise ValueError("count 必须在 1~2000 之间")
        timeout = self.timeout_ms / 1000.0
        tx = self._next_tx_id(None)
        pdu = struct.pack(">BHH", 0x01, int(address) & 0xFFFF, int(count) & 0xFFFF)
        mbap = struct.pack(">HHHB", tx, 0, len(pdu) + 1, int(unit_id) & 0xFF)
        try:
            await self.connect()
            assert self._reader is not None and self._writer is not None
            self._writer.write(mbap + pdu)
            await self._writer.drain()
            header = await asyncio.wait_for(self._reader.readexactly(7), timeout=timeout)
            r_tx, protocol, length, r_unit = struct.unpack(">HHHB", header)
            if protocol != 0:
                raise ModbusError("Modbus 协议标识非 0")
            if int(r_tx) != tx:
                raise ModbusError(f"MBAP 事务号不匹配：请求 {tx}，响应 {r_tx}")
            _check_unit(r_unit, int(unit_id) & 0xFF, "MBAP 线圈响应")
            if not 3 <= length <= MODBUS_MAX_BYTE_COUNT + 3:
                raise ModbusError(f"MBAP 线圈响应长度非法: {length}")
            body = await asyncio.wait_for(self._reader.readexactly(length - 1), timeout=timeout)
            func = body[0]
            if func & 0x80:
                code = body[1] if len(body) > 1 else 0
                raise ModbusExceptionResponse(f"Modbus 异常响应 func=0x{func:02X} code={code}")
            if func != 0x01:
                raise ModbusError(f"非预期线圈功能码: {func}")
            byte_count = body[1]
            payload = body[2:2 + byte_count]
            if len(payload) != byte_count or byte_count < (count + 7) // 8:
                raise ModbusError("线圈响应字节数不足")
            return [1 if (payload[i // 8] & (1 << (i % 8))) else 0 for i in range(count)]
        except asyncio.TimeoutError as exc:
            raise ModbusTimeoutError(f"读取线圈 {self.host}:{self.port} 超时") from exc
        except asyncio.IncompleteReadError as exc:
            raise ModbusError(f"线圈响应不完整: {exc}") from exc
        except (OSError, ValueError, struct.error) as exc:
            raise ModbusError(str(exc)) from exc
        finally:
            await self.close()

    async def write_and_readback(
        self,
        point: dict[str, Any],
        value: float,
        unit_id: int = 1,
        delay_sec: float = 0.3,
    ) -> float:
        """按点位配置自动选择 FC05/FC06/FC16 写入，延迟后回读并换算为工程值。"""
        uid = int(unit_id if unit_id is not None else (point.get("slave_id") or 1))
        func_code = int(point.get("func_code") or 3)
        addr = int(point["reg_offset"] if point.get("reg_offset") is not None else point.get("address", 0))
        dtype = str(point.get("data_type") or "u16").strip().lower()
        byte_order = str(point.get("byte_order") or "ABCD")
        scale = float(point["scale"]) if point.get("scale") is not None else 1.0
        offset = (
            float(point["offset_const"])
            if point.get("offset_const") is not None
            else float(point.get("offset") or 0.0)
        )

        # FC01 线圈写走 FC05，寄存器写（如 FC03）则走 FC06/FC16
        if func_code == 1:
            encoded = encode_register_value(value, "bool")
            await self.write_coil(uid, addr, bool(encoded[0]))
            if delay_sec > 0:
                await asyncio.sleep(delay_sec)
            coils = await self.read_coils(uid, addr, 1)
            return 1.0 if coils[0] else 0.0

        regs = encode_register_value(value, dtype, byte_order=byte_order, scale=scale, offset=offset)
        if len(regs) == 1:
            await self.write_single_register(uid, addr, regs[0])
        else:
            await self.write_registers(uid, addr, regs)

        if delay_sec > 0:
            await asyncio.sleep(delay_sec)

        read_func = func_code if func_code in (3, 4) else 3
        rb_regs = await self.read_registers(uid, read_func, addr, len(regs))
        canonical_type = _ENCODE_TYPE_ALIASES.get(dtype, dtype)
        if canonical_type == "bool":
            return 1.0 if rb_regs[0] != 0 else 0.0

        decode_pt = {
            "data_type": canonical_type,
            "byte_order": _normalize_byte_order(byte_order),
            "scale": scale,
            "offset_const": offset,
        }
        rb_val, _ = decode(rb_regs, decode_pt)
        return float(rb_val)


class ModbusRTUTCPClient(BaseModbusClient):
    """RTU 帧（地址+PDU+CRC16）走 TCP；响应按 head(3)+payload+crc 定长解析。"""

    @staticmethod
    def crc16(data: bytes) -> int:
        """CRC-16/Modbus 多项式 0xA001（低字节在前由 build_adu 处理）。"""
        return _crc16(data)

    def build_adu(self, slave: int, func: int, offset: int, count: int) -> bytes:
        """组 RTU ADU：addr + func/offset/count + CRC(低字节在前)。"""
        if func not in (3, 4):
            raise ValueError("func 仅支持 3 或 4")
        if not 1 <= count <= MODBUS_MAX_REGISTERS:
            raise ValueError(f"count 必须在 1~{MODBUS_MAX_REGISTERS} 之间")
        pdu: bytes = struct.pack(">BHH", func, int(offset) & 0xFFFF, int(count) & 0xFFFF)
        self._pending_unit = int(slave) & 0xFF
        return _rtu_adu(slave, pdu)

    def parse_response(self, data: bytes, expect_slave: int | None = None) -> list[int]:
        """校验 CRC16 与站号后解析寄存器列表；异常响应抛 ModbusExceptionResponse。"""
        return _parse_rtu_response(data, expect_slave)

    async def read_registers(self, slave: int, func: int, offset: int, count: int) -> list[int]:
        """短连接读取 RTU-over-TCP，按帧头字节数定长读取，失败重试。"""
        if func not in (3, 4):
            raise ValueError("func 仅支持 3 或 4")
        if not 1 <= count <= MODBUS_MAX_REGISTERS:
            raise ValueError(f"count 必须在 1~{MODBUS_MAX_REGISTERS} 之间")
        timeout: float = self.timeout_ms / 1000.0
        last_error: ModbusError = ModbusError("未知读取错误")

        for attempt in range(self.retry + 1):
            try:
                await self.connect()
                assert self._reader is not None and self._writer is not None
                self._writer.write(self.build_adu(slave, func, offset, count))
                expected_unit: int | None = self._pending_unit
                await self._writer.drain()
                head: bytes = await asyncio.wait_for(self._reader.readexactly(3), timeout=timeout)
                if head[1] & 0x80:
                    tail: bytes = await asyncio.wait_for(self._reader.readexactly(2), timeout=timeout)
                else:
                    byte_count: int = head[2]
                    if byte_count < 1 or byte_count > MODBUS_MAX_BYTE_COUNT or byte_count % 2:
                        raise ModbusError(f"非法寄存器字节数: {byte_count}")
                    tail = await asyncio.wait_for(
                        self._reader.readexactly(byte_count + 2), timeout=timeout
                    )
                registers: list[int] = self.parse_response(head + tail, expected_unit)
                if len(registers) < count:
                    raise ModbusError(f"返回寄存器数量不足：需要 {count}，实际 {len(registers)}")
                return registers[:count]
            except asyncio.TimeoutError:
                last_error = ModbusTimeoutError(f"读取 {self.host}:{self.port} 超时")
            except asyncio.IncompleteReadError as exc:
                last_error = ModbusError(f"响应不完整: {exc}")
            except (OSError, ValueError, struct.error) as exc:
                last_error = ModbusError(str(exc))
            except ModbusExceptionResponse:
                raise
            except ModbusError as exc:
                last_error = exc
            finally:
                await self.close()
            if attempt < self.retry:
                await asyncio.sleep(min(0.05 * (2 ** attempt), 1.0))
        raise last_error


class ModbusRTUSerialClient(BaseModbusClient):
    """pyserial COM 口客户端；同步串口 I/O 用 asyncio.to_thread 包装，不阻塞事件循环。

    字段约定（沿用 device 表）：host = COM 口名，port = 波特率（如 9600/115200）。
    """

    def __init__(
        self,
        host: str,
        port: int,
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
        retry: int = DEFAULT_RETRY,
        baudrate: int | None = None,
        parity: str = "N",
    ) -> None:
        super().__init__(host, port, timeout_ms, retry)
        self.port_name: str = str(host)  # 类图中 str port：COM 口
        self.baudrate: int = int(baudrate if baudrate is not None else (port or DEFAULT_BAUDRATE))
        self._parity: str = str(parity or "N").upper()[:1]

    def parity(self) -> str:
        """串口校验位（N/E/O），默认 N。"""
        return self._parity if self._parity in ("N", "E", "O") else "N"

    @staticmethod
    def crc16(data: bytes) -> int:
        """与 RTU-over-TCP 共用 CRC-16/Modbus。"""
        return _crc16(data)

    def build_adu(self, slave: int, func: int, offset: int, count: int) -> bytes:
        """组 RTU ADU（同 ModbusRTUTCPClient）。"""
        if func not in (3, 4):
            raise ValueError("func 仅支持 3 或 4")
        if not 1 <= count <= MODBUS_MAX_REGISTERS:
            raise ValueError(f"count 必须在 1~{MODBUS_MAX_REGISTERS} 之间")
        pdu: bytes = struct.pack(">BHH", func, int(offset) & 0xFFFF, int(count) & 0xFFFF)
        self._pending_unit = int(slave) & 0xFF
        return _rtu_adu(slave, pdu)

    def parse_response(self, data: bytes, expect_slave: int | None = None) -> list[int]:
        """校验 CRC16 与站号后解析寄存器列表。"""
        return _parse_rtu_response(data, expect_slave)

    async def connect(self) -> None:
        """真实打开一次 COM 口再关掉，用于「连接测试」校验驱动与端口。

        旧实现是 `return None` 空实现：设备还没配点位时，连接测试直接回
        「串口已打开（该设备未配置点位，未读取寄存器）」并刷新 last_ok_at——
        端口号写错、USB 转 485 没插、机器上根本没装 pyserial，全都报成功。
        只在这条路径做实际打开：采集路径每帧自己开合，多一次探测纯属浪费。

        **开端口本身也是一次独占访问**，必须与读取共用同一把端口锁：Windows 上
        同一个 COM 口已被别的线程持有句柄时，CreateFile 直接回 PermissionError
        (Access is denied)。读路径有锁而这里没有，就等于「后台正在轮询 COM3 时，
        前端点一下连接测试」能把整台设备打成读取失败——而且报的是「串口打开失败」，
        现场只会去查线，查不出是自家页面上那个按钮干的。
        本类 read_registers 全程持锁且内部不调 connect()，不存在重入死锁。
        """
        if serial is None:
            raise ModbusError("未安装 pyserial，无法使用 modbus_rtu_serial 协议")
        async with _serial_port_lock(self.port_name):
            await asyncio.to_thread(self._probe_open)

    def _probe_open(self) -> None:
        """同步打开并立即关闭串口；失败统一转成人话的 ModbusError。"""
        try:
            with serial.Serial(
                port=self.port_name,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=getattr(serial, f"PARITY_{self.parity()}", serial.PARITY_NONE),
                stopbits=serial.STOPBITS_ONE,
                timeout=0.05,
            ):
                pass
        except Exception as exc:  # pyserial 的 SerialException 继承 OSError，这里统一兜住
            raise ModbusError(
                f"串口 {self.port_name} 打开失败（波特率 {self.baudrate}，校验 {self.parity()}）: {exc}"
            ) from exc

    async def close(self) -> None:
        """串口帧读毕即关，空实现以兼容统一接口。"""
        return None

    def _read_sync(self, adu: bytes) -> bytes:
        """同步打开 COM 口、写一帧并读取响应帧（运行在线程池）。"""
        if serial is None:
            raise ModbusError("未安装 pyserial，无法使用 modbus_rtu_serial 协议")
        try:
            with serial.Serial(
                port=self.port_name,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=getattr(serial, f"PARITY_{self.parity()}", serial.PARITY_NONE),
                stopbits=serial.STOPBITS_ONE,
                timeout=self.timeout_ms / 1000.0,
            ) as handle:
                handle.reset_input_buffer()
                handle.write(adu)
                head: bytes = handle.read(3)
                if not head:
                    # 从站无应答时 read() 等满 timeout 返回 b""。这里必须报超时，
                    # 否则会被上层归到 READ_FAIL（「设备故障」），现场查错方向全反。
                    raise ModbusTimeoutError(
                        f"串口 {self.port_name} 无响应（等待 {self.timeout_ms}ms）"
                    )
                if len(head) < 3:
                    raise ModbusError(f"串口响应头不完整: {head.hex()}")
                if head[1] & 0x80:
                    tail = handle.read(2)
                    if len(tail) < 2:
                        raise ModbusError(f"串口异常响应不完整: {(head + tail).hex()}")
                else:
                    byte_count: int = head[2]
                    if byte_count < 1 or byte_count > MODBUS_MAX_BYTE_COUNT or byte_count % 2:
                        raise ModbusError(f"非法寄存器字节数: {byte_count}")
                    tail = handle.read(byte_count + 2)
                    if len(tail) < byte_count + 2:
                        # 只收到半帧：CRC 必然校验不过，但要区分「慢表」与「错帧」
                        raise ModbusTimeoutError(
                            f"串口 {self.port_name} 响应不完整：期望 {byte_count + 2} 字节，"
                            f"实收 {len(tail)} 字节"
                        )
                return head + tail
        except ModbusError:
            raise
        except Exception as exc:
            raise ModbusError(f"串口读取失败: {exc}") from exc

    async def read_registers(self, slave: int, func: int, offset: int, count: int) -> list[int]:
        """线程池内完成串口 I/O，失败按 retry 重试。

        整段（含重试）持有该 COM 口的互斥锁：同一条 485 总线上的多台从站必须排队
        发帧，否则两帧会交错写进同一根线。锁内先补足帧间静默（3.5 字符时间）再发。
        """
        if func not in (3, 4):
            raise ValueError("func 仅支持 3 或 4")
        if not 1 <= count <= MODBUS_MAX_REGISTERS:
            raise ValueError(f"count 必须在 1~{MODBUS_MAX_REGISTERS} 之间")
        adu: bytes = self.build_adu(slave, func, offset, count)
        expected_unit: int | None = self._pending_unit
        last_error: ModbusError = ModbusError("未知读取错误")
        key: str = _serial_port_key(self.port_name)
        gap: float = serial_frame_gap_sec(self.baudrate, self.parity())
        async with _serial_port_lock(self.port_name):
            for attempt in range(self.retry + 1):
                # 帧间静默：距上一帧（本口任意从站）不足 3.5 字符时间就等够再发
                wait: float = gap - (time.perf_counter() - _serial_last_io.get(key, 0.0))
                if wait > 0:
                    await asyncio.sleep(wait)
                try:
                    frame: bytes = await asyncio.wait_for(
                        asyncio.to_thread(self._read_sync, adu),
                        timeout=max(0.1, self.timeout_ms / 1000.0 + 0.5),
                    )
                    registers: list[int] = self.parse_response(frame, expected_unit)
                    if len(registers) < count:
                        raise ModbusError(f"返回寄存器数量不足：需要 {count}，实际 {len(registers)}")
                    return registers[:count]
                except asyncio.TimeoutError:
                    last_error = ModbusTimeoutError(f"串口 {self.port_name} 读取超时")
                except (OSError, ValueError, struct.error) as exc:
                    last_error = ModbusError(str(exc))
                except ModbusExceptionResponse:
                    raise
                except ModbusError as exc:
                    last_error = exc
                finally:
                    _serial_last_io[key] = time.perf_counter()
                if attempt < self.retry:
                    await asyncio.sleep(min(0.05 * (2 ** attempt), 1.0))
        raise last_error


# v1 兼容符号：旧代码/测试仍以 ModbusClient 构造 MBAP TCP 客户端
ModbusClient = ModbusTCPClient


async def read_registers(
    host: str,
    port: int,
    slave: int,
    func: int,
    offset: int,
    count: int,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    retry: int = DEFAULT_RETRY,
) -> list[int]:
    """v1 兼容模块级便捷函数：短连接读取 MBAP TCP 寄存器。"""
    client: ModbusTCPClient = ModbusTCPClient(host, port, timeout_ms, retry)
    try:
        return await client.read_registers(slave, func, offset, count)
    finally:
        await client.close()


__all__ = [
    "BaseModbusClient",
    "ModbusClient",
    "ModbusError",
    "ModbusExceptionResponse",
    "ModbusRTUSerialClient",
    "ModbusRTUTCPClient",
    "ModbusTCPClient",
    "ModbusTimeoutError",
    "decode",
    "encode_register_value",
    "read_registers",
]
