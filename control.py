"""设备远程控制闭环服务（安全校验 + 同设备互斥锁 + 事前审计 + 延迟回读确认）。

严格遵循 energy-ems 工程约束：
- 按「事件循环 + device_id」两级缓存 asyncio.Lock（避免 pytest 跨循环 RuntimeError）；
- 事务块内只使用 conn 与 db.log_event_on(conn, ...)，严禁在 transaction() 内调 db.execute（BE-02）；
- 支持 simulate 模式模拟控制回读，便于无硬件演示与自动化测试。
"""
from __future__ import annotations

import asyncio
import math
import time
import uuid
import weakref
from typing import Any

import archive
import auth
import db
from modbus import ModbusError, ModbusTCPClient, ModbusTimeoutError
from siemens_s7 import S7Error, SiemensS7Client, format_s7_address

CONTROL_TIMEOUT_SEC: float = 5.0
READBACK_DELAY_SEC: float = 0.3
FLOAT_TOLERANCE: float = 0.01

_device_locks: weakref.WeakKeyDictionary[Any, dict[int, asyncio.Lock]] = weakref.WeakKeyDictionary()


def _get_device_lock(device_id: int) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    per_loop = _device_locks.get(loop)
    if per_loop is None:
        per_loop = {}
        _device_locks[loop] = per_loop
    lock = per_loop.get(device_id)
    if lock is None:
        lock = asyncio.Lock()
        per_loop[device_id] = lock
    return lock


def validate_control_request(device: dict[str, Any], point: dict[str, Any], value: float) -> float:
    """前置安全校验：设备可控、点位可写、数值有限且在安全上下限内。"""
    if int(device.get("is_enabled") or 0) != 1:
        raise ValueError("目标设备未启用，禁止下发控制指令")
    if int(device.get("is_controllable") or 0) != 1:
        raise PermissionError("目标设备未开启远程控制权限 (is_controllable=0)")
    if int(point.get("is_writable") or 0) != 1:
        raise PermissionError("目标点位为只读点位，禁止写入 (is_writable=0)")

    num = float(value)
    if not math.isfinite(num):
        raise ValueError("写入值必须为有限数值")
    if str(point.get("data_type") or "").lower() == "bool" and num not in (0.0, 1.0):
        raise ValueError("BOOL 点位写入值仅支持 0 或 1")
    w_min = point.get("write_min_val")
    w_max = point.get("write_max_val")
    if w_min is not None and num < float(w_min):
        raise ValueError(f"写入值 {num} 低于安全下限 {float(w_min)}")
    if w_max is not None and num > float(w_max):
        raise ValueError(f"写入值 {num} 高于安全上限 {float(w_max)}")
    return num


def _is_matched(data_type: str, target: float, readback: float, scale: float = 1.0) -> bool:
    """按数据类型与缩放因子判定 PLC 回读值是否与目标工程值一致。

    修复定点数/大浮点两类误判：
    - 整数寄存器（u16/s16/u32/s32/u64）配小数 scale（如 0.01 MPa）时，旧逻辑直接
      `int(round(0.10)) == int(round(0.45))` 会把未写入成功的 0.10 误判成 0 == 0 (SUCCESS)；
      正确容差应为半个工程量化步长 `0.5 * |scale|`。
    - 单精度浮点（f32）只有 24 位尾数（约 7 位有效数字），大数值需叠加 `1e-5 * |target|`
      相对容差，避免 1000000.03 因 IEEE-754 正常舍入被误判为 FAILED。
    """
    dt = str(data_type).lower()
    if dt == "bool":
        return bool(int(round(readback))) == bool(int(round(target)))
    if dt == "f32":
        tol = max(FLOAT_TOLERANCE, 1e-5 * abs(target))
        return abs(readback - target) <= tol
    step = abs(float(scale)) if scale and math.isfinite(scale) and float(scale) != 0.0 else 1.0
    return abs(readback - target) <= (0.5 * step + 1e-9)


async def execute_control(
    device_id: int,
    point_id: int,
    value: float,
    operator: str = "admin",
    user_level: int = 4,
) -> dict[str, Any]:
    """执行五步安全控制闭环并返回最终审计记录。"""
    dev_row = await asyncio.to_thread(db.query_one, "SELECT * FROM device WHERE id=?", (int(device_id),))
    if dev_row is None:
        raise LookupError(f"设备 id={device_id} 不存在")
    pt_row = await asyncio.to_thread(
        db.query_one, "SELECT * FROM point WHERE id=? AND device_id=?", (int(point_id), int(device_id))
    )
    if pt_row is None:
        raise LookupError(f"点位 id={point_id} 不存在或不属于设备 id={device_id}")

    device = dict(dev_row)
    point = dict(pt_row)
    target_val = validate_control_request(device, point, value)

    # 权限级别闸：校验 user_level >= point.min_write_level（默认 2，admin 为 4 自动放行）
    raw_min_level = point.get("min_write_level")
    min_write_level: int = 2 if raw_min_level is None else int(raw_min_level)
    if int(user_level) < min_write_level:
        raise PermissionError(
            f"权限不足：该点位写入需要级别 L{min_write_level} 及以上（当前为 L{int(user_level)}）"
        )

    # 本地/远程模式联锁闸：若配置了 mode_point_id 且其最新值为 0（Local），禁止远程写入
    mode_pid = point.get("mode_point_id")
    if mode_pid is not None and int(mode_pid) > 0:
        mode_row = await asyncio.to_thread(
            db.query_one,
            "SELECT value FROM reading_latest WHERE point_id=?",
            (int(mode_pid),),
        )
        if mode_row is not None and int(round(float(mode_row["value"]))) == 0:
            raise ValueError("设备当前处于现场本地模式，禁止远程写入")

    target_addr = format_s7_address(point) if device.get("protocol") == "siemens_s7" else f"REG:{point['reg_offset']}"
    cmd_uuid = uuid.uuid4().hex
    now = int(time.time())

    lock = _get_device_lock(int(device_id))
    async with lock:
        # 1. 事前审计落库（PENDING）
        def _insert_pending() -> int:
            with db.transaction() as conn:
                cur = conn.execute(
                    "INSERT INTO control_command_log "
                    "(cmd_uuid, device_id, point_id, operator, target_addr, write_value, status, issued_at) "
                    "VALUES (?,?,?,?,?,?,'PENDING',?)",
                    (cmd_uuid, int(device_id), int(point_id), operator, target_addr, target_val, now),
                )
                db.log_event_on(
                    conn, "warn", "user", "CONTROL_ISSUED",
                    f"操作员 {operator} 下发控制指令 {cmd_uuid} -> {device['name']}({target_addr}) = {target_val}",
                    int(device_id),
                )
                return int(cur.lastrowid or 0)

        log_id = await asyncio.to_thread(_insert_pending)

        # 2. 执行写入与延迟回读
        status = "FAILED"
        readback_val: float | None = None
        error_msg: str | None = None

        config = await asyncio.to_thread(auth.load_config)
        data_mode = str(config.get("data_mode", "simulate")).lower()
        is_sim_write = data_mode == "simulate" or device.get("protocol") in ("manual", "simulate")

        try:
            proto = str(device.get("protocol") or "")
            if is_sim_write:
                await asyncio.sleep(0.1)
                readback_val = target_val
                status = "SUCCESS"
            elif proto == "siemens_s7":
                client = SiemensS7Client(
                    host=str(device["host"]),
                    port=int(device.get("port") or 102),
                    rack=int(device.get("s7_rack") or 0),
                    slot=int(device.get("s7_slot") or 1),
                    timeout_ms=int(device.get("timeout_ms") or 3000),
                )
                readback_val = await asyncio.wait_for(
                    client.write_and_readback(point, target_val, READBACK_DELAY_SEC),
                    timeout=CONTROL_TIMEOUT_SEC,
                )
                pt_scale = float(point.get("scale") if point.get("scale") is not None else 1.0)
                if _is_matched(str(point["data_type"]), target_val, readback_val, scale=pt_scale):
                    status = "SUCCESS"
                else:
                    status = "FAILED"
                    error_msg = f"回读校验不一致：期望 {target_val}，实际回读 {readback_val}"
            elif proto == "modbus_tcp":
                timeout_sec = max(0.5, float(device.get("timeout_ms") or 3000) / 1000.0)
                mb_client = ModbusTCPClient(
                    host=str(device["host"]),
                    port=int(device.get("port") or 502),
                    timeout=timeout_sec,
                )
                unit_id = int(point.get("slave_id") or 1)
                readback_val = await asyncio.wait_for(
                    mb_client.write_and_readback(
                        point,
                        target_val,
                        unit_id=unit_id,
                        delay_sec=READBACK_DELAY_SEC,
                    ),
                    timeout=CONTROL_TIMEOUT_SEC,
                )
                pt_scale = float(point.get("scale") if point.get("scale") is not None else 1.0)
                if _is_matched(str(point["data_type"]), target_val, readback_val, scale=pt_scale):
                    status = "SUCCESS"
                else:
                    status = "FAILED"
                    error_msg = f"回读校验不一致：期望 {target_val}，实际回读 {readback_val}"
            else:
                error_msg = f"当前协议 {proto} 暂未开放远程写入"
        except (asyncio.TimeoutError, ModbusTimeoutError):
            status = "TIMEOUT"
            error_msg = f"指令执行与回读超过 {CONTROL_TIMEOUT_SEC}s 超时"
        except (S7Error, ModbusError) as exc:
            status = "FAILED"
            error_msg = str(exc)
        except Exception as exc:
            status = "FAILED"
            error_msg = f"未知异常: {type(exc).__name__}: {exc}"

        # 3. 回写最终状态与审计事件
        verified_at = int(time.time())

        def _update_result() -> None:
            with db.transaction() as conn:
                conn.execute(
                    "UPDATE control_command_log "
                    "SET readback_value=?, status=?, error_msg=?, verified_at=? WHERE id=?",
                    (readback_val, status, error_msg, verified_at, log_id),
                )
                if is_sim_write and status == "SUCCESS":
                    conn.execute(
                        "INSERT OR REPLACE INTO reading (point_id, ts, value, quality) VALUES (?,?,?,0)",
                        (int(point_id), verified_at, target_val),
                    )
                    conn.execute(
                        "INSERT INTO reading_latest (point_id, ts, value, quality) VALUES (?,?,?,0) "
                        "ON CONFLICT(point_id) DO UPDATE SET "
                        "ts=MAX(excluded.ts, reading_latest.ts), value=excluded.value, quality=excluded.quality",
                        (int(point_id), verified_at, target_val),
                    )
                level = "info" if status == "SUCCESS" else "error"
                db.log_event_on(
                    conn, level, "user", f"CONTROL_{status}",
                    f"控制指令 {cmd_uuid} 结束：{status}（回读={readback_val}，说明={error_msg or 'OK'}）",
                    int(device_id),
                )

        await asyncio.to_thread(_update_result)

        return {
            "id": log_id,
            "cmd_uuid": cmd_uuid,
            "device_id": int(device_id),
            "point_id": int(point_id),
            "target_addr": target_addr,
            "write_value": target_val,
            "readback_value": readback_val,
            "status": status,
            "error_msg": error_msg,
            "issued_at": now,
            "verified_at": verified_at,
        }


# ---------------------------------------------------------------- 控制记录归档清理
# 为什么需要（评审报告 P0-1）：control_command_log.device_id / point_id 都是 NOT NULL
# 外键，而后端此前对这张表只有 INSERT / UPDATE / SELECT——用过一次远程控制的点位
# 与设备从此删不掉，界面也没有出口。这里提供唯一的删除出口，并且**先归档再删**
# （策略 A）：控制记录是工控写入的审计证据，不能无痕消失。

# PENDING 记录在这个窗口内视为「指令仍在执行」：execute_control 还会回填它的状态，
# 删掉会让这次写 PLC 的结果无处落账。窗口取超时 + 回读延迟再留足余量；更老的
# PENDING 是断电/崩溃遗留，允许清理（否则又是一条永久死锁）。
INFLIGHT_GRACE_SEC: int = int(CONTROL_TIMEOUT_SEC + READBACK_DELAY_SEC) + 55


def purge_command_logs(
    *,
    log_id: int | None = None,
    device_id: int | None = None,
    point_id: int | None = None,
) -> dict[str, Any]:
    """归档并删除控制记录，返回 {deleted, archive}。

    至少要给一个条件——不提供「一键清空全部控制记录」，防止误操作抹掉全部审计。
    条件之间是 AND。指定 log_id 但不存在时抛 LookupError（404）。
    """

    clauses: list[str] = []
    params: list[int] = []
    for column, value in (("id", log_id), ("device_id", device_id), ("point_id", point_id)):
        if value is not None:
            clauses.append(f"{column}=?")
            params.append(int(value))
    if not clauses:
        raise ValueError("请至少指定 log_id、device_id 或 point_id 之一，不支持一次清空全部控制记录")
    where: str = " AND ".join(clauses)
    tag: str = "_".join(f"{c.split('=')[0]}{p}" for c, p in zip(clauses, params, strict=True))

    with db.transaction() as conn:
        inflight = conn.execute(
            f"SELECT COUNT(*) FROM control_command_log WHERE {where} "
            "AND status='PENDING' AND issued_at>?",
            (*params, int(time.time()) - INFLIGHT_GRACE_SEC),
        ).fetchone()
        if inflight is not None and int(inflight[0]):
            raise ValueError(f"有 {int(inflight[0])} 条控制指令仍在执行中，请稍后再清理")
        rows, path = archive.archive_rows(conn, "control_command_log", where, tuple(params), tag)
        if not rows:
            if log_id is not None:
                raise LookupError(f"控制记录 id={log_id} 不存在")
            return {"deleted": 0, "archive": None}
        cursor = conn.execute(f"DELETE FROM control_command_log WHERE {where}", tuple(params))
        deleted: int = int(cursor.rowcount or 0)
        db.log_event_on(
            conn, "warn", "user", "CTRL_LOG_ARCHIVED",
            f"归档并删除控制记录 {deleted} 条（条件 {tag}），归档文件 {path.name if path else '-'}",
            int(device_id) if device_id is not None else None,
        )
    return {"deleted": deleted, "archive": str(path) if path else None}
