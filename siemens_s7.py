"""西门子 S7 PLC 采集与写入驱动（基于 python-snap7 + 动态加载 snap7.dll）。

设计原则（严格对齐 energy-ems 的 modbus.py 风格）：
1. 惰性导入 snap7：未安装 python-snap7 时不影响 Modbus 设备运行，仅在连接 S7 设备时报错；
2. 兼容 PyInstaller frozen 打包：`ensure_snap7_loaded()` **返回** dll 路径，
   由 `Client(lib_location=...)` 显式喂给 python-snap7（它自己的 `_find_in_package()`
   只认 `<snap7包>/lib/snap7.dll`，而打包后包目录里没有我们需要的那份）；
3. DB 块连续区间合并批量读：避免单点轮询打满 PLC 通信资源；
4. 所有阻塞 Socket/DLL 调用均通过 `asyncio.to_thread` 移出 FastAPI 主事件循环（BE-07）。
"""
from __future__ import annotations

import asyncio
import math
import os
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from settings import (
        DEFAULT_TIMEOUT_MS,
        QUALITY_OK,
        QUALITY_OUT_OF_RANGE,
        is_frozen,
        resource_dir,
    )
except ImportError:  # 独立单元测试兜底
    DEFAULT_TIMEOUT_MS = 3000
    QUALITY_OK = 0
    QUALITY_OUT_OF_RANGE = 2
    def is_frozen() -> bool: return False
    def resource_dir():
        from pathlib import Path
        return Path(__file__).resolve().parent

# python-snap7 1.4.1 的真实形状（已实测，别再凭印象写）：
#   · 模块只有 `snap7/types.py`，**没有** `snap7/type.py`——写 `from snap7.type import ...`
#     必然 ImportError；
#   · `snap7.types` 里有 `class Areas(Enum)`，但没有 `Parameter`；
#   · 超时是**模块级 int 常量** `SendTimeout = 4` / `RecvTimeout = 5`，
#     直接传给 `client.set_param(number: int, value: int)`。
# 旧写法把这三个名字塞进「先试 snap7.type 再退回 snap7.types」的双层 try，
# 内层 ImportError 被外层 `except ImportError` 吞掉 → `snap7` 被置 None。
# 后果不是「降级」，而是**装了 python-snap7 也用不了 S7**，而报错文案还写着「未安装」，
# 把现场引向「去 pip install」——包其实早就装好了。诊断缺陷比功能缺陷更难查。
_SNAP7_IMPORT_ERROR: str | None = None
try:
    import snap7  # type: ignore[import-untyped]
    from snap7.types import (  # type: ignore[import-untyped]
        Areas,
        RecvTimeout,
        SendTimeout,
    )
except ImportError as _exc:  # pragma: no cover - 取决于运行环境是否装了 python-snap7
    snap7 = None  # type: ignore[assignment]
    Areas = None  # type: ignore[assignment]
    RecvTimeout = None  # type: ignore[assignment]
    SendTimeout = None  # type: ignore[assignment]
    # 原文必须留住：它是「没装」与「装了但导入链坏了」之间唯一的区分依据
    _SNAP7_IMPORT_ERROR = f"{type(_exc).__name__}: {_exc}"


class S7Error(Exception):
    """西门子 S7 通信或配置错误。"""


class S7TimeoutError(S7Error):
    """西门子 S7 通信超时（对应 quality=1）。"""


# S7 数据类型对应的字节长度与大端 struct 格式（西门子 PLC 原生大端序）
S7_TYPE_BYTES: dict[str, int] = {
    "bool": 1,
    "u16": 2,
    "s16": 2,
    "u32": 4,
    "s32": 4,
    "f32": 4,
}

S7_STRUCT_FMT: dict[str, str] = {
    "u16": ">H",
    "s16": ">h",
    "u32": ">I",
    "s32": ">i",
    "f32": ">f",
}

DEFAULT_S7_MAX_GAP_BYTES: int = 16
DEFAULT_S7_MAX_PDU_BYTES: int = 200  # S7-1200 单次安全读上限（保守值）

_DLL_LOADED: bool = False
_DLL_PATH: str | None = None

# python-snap7 内部按平台认死文件名（见 `snap7.common._find_in_package`：
# darwin → libsnap7.dylib、win32 → snap7.dll、其余 → libsnap7.so）。
# 我们自己的候选路径必须用同一套名字，否则「文件明明在、就是不认」。
_SNAP7_LIB_NAME: str = (
    "libsnap7.dylib" if sys.platform == "darwin"
    else "snap7.dll" if sys.platform == "win32"
    else "libsnap7.so"
)
# 打包后 dll 可能落在这几处。**第一项必须是 `snap7/lib/`**：
# python-snap7 的 `_find_in_package()` 写死 `Path(包目录)/"lib"/<lib名>`，
# 而 `error_text()`（把错误码翻成人话）也要走 `load_library` —— 位置不对时
# **任何一次读失败**都会变成「can't find snap7 shared library, 你可能在从源码安装」,
# 把真实的 "CPU : Item not available" 完全盖掉，现场会照着去重装包。
_DLL_RELATIVE_CANDIDATES: tuple[tuple[str, ...], ...] = (
    ("snap7", "lib"),        # spec 的 binaries 目标目录（python-snap7 自己认的位置）
    ("snap7",),              # 老布局 / 手工放置
    ("_internal", "snap7"),  # 1.x onedir 的旧布局
)


def _dll_candidates() -> tuple[Path, ...]:
    """按优先级列出 dll 候选路径（frozen 时由 `resource_dir()` 起算）。

    末项是 **exe 同级** 的 `snap7/`：现场经常把自编译的 dll 直接丢在 exe 旁边，
    那种放置不该要求重打包。
    """
    res = resource_dir()
    found: list[Path] = [
        res.joinpath(*parts, _SNAP7_LIB_NAME) for parts in _DLL_RELATIVE_CANDIDATES
    ]
    found.append(res.parent / "snap7" / _SNAP7_LIB_NAME)
    return tuple(found)


def ensure_snap7_loaded() -> str | None:
    """确保 python-snap7 可用；frozen 时返回要喂给 `Client(lib_location=)` 的 dll 路径。

    返回值的用途是**唯一**的：`snap7.common.load_library()` 是纯函数
    （`return cdll.LoadLibrary(path)`），**不设置任何模块级全局状态**。
    所以「拿到路径 → 调它 → 丢掉返回值」等于什么都没做——源码环境因为
    `_find_in_package()` 恰好命中了 site-packages 里的那份而看不出问题，
    只有打包后才暴露为「任何读失败都谎报找不到 dll」。
    真正生效的做法是把路径交给 `Client(lib_location=...)`。

    不可用时抛出的 `S7Error` 必须带上**真实的 ImportError 原文**：只有
    「ModuleNotFoundError: No module named 'snap7'」才能证明是没装包；
    而「ImportError: cannot import name 'SendTimeout'」说明包装了、是我们自己的导入链坏了。
    两种情况都回「未安装请 pip install」时，后者会被引向一条永远修不好的路。
    """
    global _DLL_LOADED, _DLL_PATH
    if snap7 is None:
        detail: str = (
            f"；实际导入错误：{_SNAP7_IMPORT_ERROR}"
            if _SNAP7_IMPORT_ERROR
            else ""
        )
        raise S7Error(
            "python-snap7 不可用，S7 功能无法使用。若尚未安装请执行 "
            f"pip install python-snap7==1.4.1{detail}"
        )
    if _DLL_LOADED:
        return _DLL_PATH
    if is_frozen():
        candidates: tuple[Path, ...] = _dll_candidates()
        for dll_path in candidates:
            if dll_path.is_file():
                _DLL_PATH = str(dll_path)
                break
        # 找不到也**不抛**：dll 缺失时让 python-snap7 自己去报它那句原文，
        # 我们只在 EMS_DEBUG_DLL=1 时把候选清单打出来——现场排查时这句话
        # 一次就能区分「dll 没打进包」与「打进去了但路径不对」。
        if os.environ.get("EMS_DEBUG_DLL"):
            print(
                f"[s7-debug] frozen={is_frozen()} resource_dir={resource_dir()} "
                f"candidates={[(str(c), c.is_file()) for c in candidates]} "
                f"picked={_DLL_PATH}",
                file=sys.stderr,
                flush=True,
            )
    _DLL_LOADED = True
    return _DLL_PATH


@dataclass(frozen=True)
class S7ReadBlock:
    """合并后的单次 S7 连续字节读取区间。"""
    area_code: str
    db_number: int
    start_byte: int
    byte_count: int
    points: tuple[dict[str, Any], ...]


def point_byte_size(point: dict[str, Any]) -> int:
    """返回点位占用的字节长度。"""
    dt = str(point.get("data_type", "f32")).lower()
    if dt not in S7_TYPE_BYTES:
        raise ValueError(f"S7 驱动不支持的数据类型: {dt}")
    return S7_TYPE_BYTES[dt]


def merge_s7_blocks(
    points: list[dict[str, Any]],
    max_gap: int = DEFAULT_S7_MAX_GAP_BYTES,
    max_bytes: int = DEFAULT_S7_MAX_PDU_BYTES,
) -> list[S7ReadBlock]:
    """将同一设备的点位按 (area_code, db_number) 分组并合并为连续字节读取块。

    相邻点位间隔 <= max_gap 且总长 <= max_bytes 时合并，大幅减少 PLC 通信帧数。
    """
    grouped: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for pt in points:
        area = str(pt.get("area_code") or "DB").upper()
        db_no = int(pt.get("db_number") or 0) if area == "DB" else 0
        grouped.setdefault((area, db_no), []).append(pt)

    blocks: list[S7ReadBlock] = []
    for (area, db_no), group_pts in sorted(grouped.items()):
        sorted_pts = sorted(group_pts, key=lambda p: (int(p["reg_offset"]), int(p.get("bit_offset") or 0)))
        cur_start: int | None = None
        cur_end: int = 0
        cur_pts: list[dict[str, Any]] = []

        for pt in sorted_pts:
            p_start = int(pt["reg_offset"])
            p_end = p_start + point_byte_size(pt)
            if cur_start is None:
                cur_start, cur_end, cur_pts = p_start, p_end, [pt]
                continue

            gap = p_start - cur_end
            new_end = max(cur_end, p_end)
            if gap <= max_gap and (new_end - cur_start) <= max_bytes:
                cur_end = new_end
                cur_pts.append(pt)
            else:
                blocks.append(S7ReadBlock(area, db_no, cur_start, cur_end - cur_start, tuple(cur_pts)))
                cur_start, cur_end, cur_pts = p_start, p_end, [pt]

        if cur_start is not None:
            blocks.append(S7ReadBlock(area, db_no, cur_start, cur_end - cur_start, tuple(cur_pts)))
    return blocks


def decode_s7_bytes(buf: bytes | bytearray, block_start: int, point: dict[str, Any]) -> tuple[float, int]:
    """从整块字节数组中按偏移解码单个点位，返回 (工程值, quality)。"""
    dt = str(point.get("data_type", "f32")).lower()
    rel_offset = int(point["reg_offset"]) - int(block_start)
    size = point_byte_size(point)
    if rel_offset < 0 or rel_offset + size > len(buf):
        raise S7Error(f"字节切片越界: rel_offset={rel_offset}, size={size}, buf_len={len(buf)}")

    if dt == "bool":
        bit = int(point.get("bit_offset") or 0)
        if not 0 <= bit <= 7:
            raise ValueError(f"BOOL bit_offset 必须在 0~7 之间，当前为 {bit}")
        raw_val = 1.0 if ((buf[rel_offset] >> bit) & 1) else 0.0
        return raw_val, QUALITY_OK

    raw_slice = bytes(buf[rel_offset : rel_offset + size])
    raw_val = float(struct.unpack(S7_STRUCT_FMT[dt], raw_slice)[0])
    scale = float(point.get("scale") if point.get("scale") is not None else 1.0)
    offset_const = float(point.get("offset_const") if point.get("offset_const") is not None else 0.0)
    value = raw_val * scale + offset_const

    if not math.isfinite(value):
        return 0.0, QUALITY_OUT_OF_RANGE
    min_val = point.get("min_val")
    max_val = point.get("max_val")
    if (min_val is not None and value < float(min_val)) or (max_val is not None and value > float(max_val)):
        return value, QUALITY_OUT_OF_RANGE
    return value, QUALITY_OK


def encode_s7_value(data_type: str, value: float, bit_offset: int = 0, orig_byte: int = 0) -> bytearray:
    """将工程写入值编码为西门子大端字节序列。"""
    dt = str(data_type).lower()
    if dt == "bool":
        if not 0 <= bit_offset <= 7:
            raise ValueError(f"BOOL bit_offset 必须在 0~7 之间，当前为 {bit_offset}")
        b = (orig_byte | (1 << bit_offset)) if bool(int(round(value))) else (orig_byte & ~(1 << bit_offset))
        return bytearray([b & 0xFF])
    if dt not in S7_STRUCT_FMT:
        raise ValueError(f"不支持写入的数据类型: {dt}")
    packed = struct.pack(S7_STRUCT_FMT[dt], float(value) if dt == "f32" else int(round(value)))
    return bytearray(packed)


def format_s7_address(point: dict[str, Any]) -> str:
    """格式化可读的西门子地址，供审计日志与前端展示（如 DB1.DBD4 / DB1.DBX0.2）。"""
    area = str(point.get("area_code") or "DB").upper()
    db_no = int(point.get("db_number") or 0)
    offset = int(point["reg_offset"])
    dt = str(point.get("data_type", "f32")).lower()
    prefix = f"DB{db_no}.DB" if area == "DB" else area[0]
    if dt == "bool":
        return f"{prefix}X{offset}.{int(point.get('bit_offset') or 0)}"
    if dt in ("u16", "s16"):
        return f"{prefix}W{offset}"
    return f"{prefix}D{offset}"


def _resolve_area(area_code: str) -> Any:
    ensure_snap7_loaded()
    if Areas is None:  # 装了个残缺的 python-snap7 才会到这
        raise S7Error("python-snap7 缺少 Areas 枚举，无法解析 S7 存储区")
    mapping = {
        "DB": Areas.DB,
        "MK": Areas.MK,
        "M": Areas.MK,
        "PE": Areas.PE,
        "I": Areas.PE,
        "PA": Areas.PA,
        "Q": Areas.PA,
    }
    code = str(area_code or "DB").upper()
    if code not in mapping:
        raise S7Error(f"不支持的 S7 存储区: {area_code}")
    return mapping[code]


class SiemensS7Client:
    """西门子 S7 短连接/按需连接客户端（所有方法均为同步阻塞，供 asyncio.to_thread 调用）。"""

    def __init__(
        self,
        host: str,
        port: int = 102,
        rack: int = 0,
        slot: int = 1,
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
    ) -> None:
        self.host = host
        self.port = int(port or 102)
        self.rack = int(rack)
        self.slot = int(slot)
        self.timeout_ms = int(timeout_ms or DEFAULT_TIMEOUT_MS)

    def _open_client(self) -> Any:
        dll_path: str | None = ensure_snap7_loaded()
        # 把 dll 路径**显式**交给 Client：python-snap7 默认走 `_find_in_package()`，
        # 那只认 `<snap7包>/lib/<lib名>`，打包后不命中。
        client = (
            snap7.client.Client(lib_location=dll_path) if dll_path
            else snap7.client.Client()
        )
        try:
            # SendTimeout / RecvTimeout 是 snap7.types 里的模块级 int 常量（4 / 5），
            # set_param 要的就是这个 number，不是枚举成员。
            if SendTimeout is not None:
                client.set_param(SendTimeout, self.timeout_ms)
            if RecvTimeout is not None:
                client.set_param(RecvTimeout, self.timeout_ms)
            client.connect(self.host, self.rack, self.slot, self.port)
            return client
        except Exception as exc:
            msg = str(exc)
            if "timed out" in msg.lower() or "timeout" in msg.lower():
                raise S7TimeoutError(f"连接 S7 PLC ({self.host}:{self.port}) 超时: {msg}") from exc
            raise S7Error(f"连接 S7 PLC ({self.host}:{self.port}) 失败: {msg}") from exc

    def test_connect(self) -> None:
        """真实建立 TCP 102 + S7 握手后关闭（杜绝空实现假成功）。"""
        client = self._open_client()
        try:
            client.get_cpu_state()
        finally:
            try:
                client.disconnect()
            finally:
                client.destroy()

    def read_block_sync(self, block: S7ReadBlock) -> list[tuple[int, float, int]]:
        """同步读取单个合并字节块并解析全部点位，返回 [(point_id, value, quality), ...]。"""
        client = self._open_client()
        try:
            area = _resolve_area(block.area_code)
            buf = client.read_area(area, block.db_number, block.start_byte, block.byte_count)
            results: list[tuple[int, float, int]] = []
            for pt in block.points:
                val, quality = decode_s7_bytes(buf, block.start_byte, pt)
                results.append((int(pt["id"]), val, quality))
            return results
        except S7Error:
            raise
        except Exception as exc:
            raise S7Error(f"读取 S7 块 {block.area_code}{block.db_number}[{block.start_byte}+{block.byte_count}] 失败: {exc}") from exc
        finally:
            try:
                client.disconnect()
            finally:
                client.destroy()

    def write_and_readback_sync(
        self, point: dict[str, Any], value: float, readback_delay_sec: float = 0.3
    ) -> float:
        """写入单个点位并延迟回读，返回 PLC 实际回读值。"""
        import time

        client = self._open_client()
        try:
            area_code = str(point.get("area_code") or "DB").upper()
            area = _resolve_area(area_code)
            db_no = int(point.get("db_number") or 0) if area_code == "DB" else 0
            offset = int(point["reg_offset"])
            dt = str(point.get("data_type", "f32")).lower()
            bit_offset = int(point.get("bit_offset") or 0)

            orig_byte = 0
            if dt == "bool":
                orig_buf = client.read_area(area, db_no, offset, 1)
                orig_byte = int(orig_buf[0])

            # 反算工程缩放（写入原始值 = (工程值 - offset_const) / scale）
            scale = float(point.get("scale") if point.get("scale") is not None else 1.0)
            offset_const = float(point.get("offset_const") if point.get("offset_const") is not None else 0.0)
            raw_write = value if dt == "bool" else ((value - offset_const) / scale if scale != 0 else value)

            payload = encode_s7_value(dt, raw_write, bit_offset=bit_offset, orig_byte=orig_byte)
            client.write_area(area, db_no, offset, payload)

            time.sleep(max(0.05, readback_delay_sec))
            verify_buf = client.read_area(area, db_no, offset, point_byte_size(point))
            readback_val, _ = decode_s7_bytes(verify_buf, offset, point)
            return readback_val
        except S7Error:
            raise
        except Exception as exc:
            raise S7Error(f"写入 S7 点位 {format_s7_address(point)} 失败: {exc}") from exc
        finally:
            try:
                client.disconnect()
            finally:
                client.destroy()

    async def read_block(self, block: S7ReadBlock) -> list[tuple[int, float, int]]:
        return await asyncio.to_thread(self.read_block_sync, block)

    async def write_and_readback(
        self, point: dict[str, Any], value: float, readback_delay_sec: float = 0.3
    ) -> float:
        return await asyncio.to_thread(self.write_and_readback_sync, point, value, readback_delay_sec)
