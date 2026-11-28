"""collector.py 接入西门子 S7 协议的桥接模块（深度适配 EMS v0.2.0 架构）。

设计对齐 EMS 0.2.0：
- 遵循 alert.py 的线程安全边界：采集侧不直接触碰告警队列，越界读数标记 quality=2 (QUALITY_OUT_OF_RANGE)，
  离线/超时由 collector._mark_round() 更新连续失败轮数与 device.last_ok_at，由 EMS 0.2.0 原生 alert.py 统一评估推送；
- 部分 DB 块超时时，先将已读数据与 QUALITY_TIMEOUT 保底值完整落库，再抛出异常触发退避重连。
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

import db
from settings import QUALITY_TIMEOUT
from siemens_s7 import S7Error, S7TimeoutError, SiemensS7Client, merge_s7_blocks


async def test_siemens_s7_connection(device: dict[str, Any]) -> dict[str, Any]:
    """真实建立 TCP 102 + S7 握手测试连接。"""
    client = SiemensS7Client(
        host=str(device["host"]),
        port=int(device.get("port") or 102),
        rack=int(device.get("s7_rack") or 0),
        slot=int(device.get("s7_slot") or 1),
        timeout_ms=int(device.get("timeout_ms") or 3000),
    )
    t0 = time.perf_counter()
    await asyncio.to_thread(client.test_connect)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    return {"ok": True, "elapsed_ms": elapsed_ms, "message": f"S7 PLC ({device['host']}) 握手成功"}


async def poll_siemens_s7_device(
    device: dict[str, Any],
    points: list[dict[str, Any]],
    persist: Any | None = None,
) -> int:
    """按合并后的 DB 块批量读取西门子 PLC 点位，返回本轮落库的读数条数。

    **`persist` 参数为什么存在**（原始补丁版的缺陷）：
    它原本自己写 `reading` / `reading_latest`，但**不更新 `device.last_ok_at`**。
    而 `link.py` 判设备在线的唯一依据就是 `last_ok_at`：
    `last_ok_at IS NULL → 从未连通`。于是 S7 设备就算每秒都在采，看板上也永远显示
    「从未连通」——这个错不会让任何测试红，只会让现场以为线没接好。

    `collector.write_batch(rows, device_id)` 已经把「写读数 + 写最新值 + 刷新 last_ok_at」
    放在同一个事务里（那段注释写得很清楚：这三件事该同生共死）。所以正确做法不是
    在这里补一条 UPDATE，而是**把落库这一步交回去**，复用它已有的实现。
    不传 `persist` 时保留原来的自写库路径，供独立调用（例如脚本、单元测试）使用。
    """
    if not points:
        return 0
    client = SiemensS7Client(
        host=str(device["host"]),
        port=int(device.get("port") or 102),
        rack=int(device.get("s7_rack") or 0),
        slot=int(device.get("s7_slot") or 1),
        timeout_ms=int(device.get("timeout_ms") or 3000),
    )
    blocks = merge_s7_blocks(points)
    now = int(time.time())
    readings: list[tuple[int, int, float, int]] = []
    last_error: Exception | None = None

    for block in blocks:
        try:
            items = await client.read_block(block)
            for pid, val, quality in items:
                readings.append((pid, now, val, quality))
        except S7TimeoutError as exc:
            last_error = exc
            for pt in block.points:
                prev = await asyncio.to_thread(
                    db.query_one, "SELECT value FROM reading_latest WHERE point_id=?", (int(pt["id"]),)
                )
                if prev is not None:
                    readings.append((int(pt["id"]), now, float(prev["value"]), QUALITY_TIMEOUT))
        except S7Error as exc:
            last_error = exc

    if readings:
        if persist is not None:
            # 交给 collector.write_batch：同一个事务里写读数、写最新值、刷新 last_ok_at。
            await asyncio.to_thread(persist, readings, int(device["id"]))
        else:
            def _persist() -> None:
                with db.locked_conn() as conn:
                    conn.executemany(
                        "INSERT OR REPLACE INTO reading (point_id, ts, value, quality) VALUES (?,?,?,?)",
                        readings,
                    )
                    conn.executemany(
                        "INSERT INTO reading_latest (point_id, ts, value, quality) VALUES (?,?,?,?) "
                        "ON CONFLICT(point_id) DO UPDATE SET ts=excluded.ts, value=excluded.value, quality=excluded.quality "
                        "WHERE excluded.ts >= reading_latest.ts",
                        readings,
                    )
                    conn.commit()

            await asyncio.to_thread(_persist)

    if last_error is not None:
        raise last_error
    return len(readings)
