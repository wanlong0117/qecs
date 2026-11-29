"""删除前归档：把即将删除的审计/业务行导出成 CSV，再允许删库。

为什么需要（评审报告 P0-1 / P0-2，修复策略 A）：
`control_command_log` 是工控写入的安全审计证据，`qms_batch` 是能耗对账依据。
它们以 NOT NULL 外键挂在点位/设备/节点上，不给删除出口就会让实体永久删不掉；
直接硬删又会断掉追溯链。折中是「先落 CSV、再删库」：不改表结构（不需要新迁移），
证据仍可追。

约定：
  · 目录从 `settings.LOG_DIR` 推导（`<LOG_DIR>/archive/`），**调用时**读取，
    这样 `EMS_LOG_DIR` 覆盖与测试里的 monkeypatch 都能生效；
  · NULL 输出为空列，而不是字符串 "None"（`qms_batch.meter_id` 等可空列）；
  · UTF-8 带 BOM：现场多用 Excel 打开，无 BOM 时中文会乱码；
  · 先写临时文件再 rename，进程中途被杀不会留下半截 CSV。
"""
from __future__ import annotations

import csv
import os
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

import settings


def archive_dir() -> Path:
    """归档目录（不存在则创建）。"""
    path: Path = Path(settings.LOG_DIR) / "archive"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _cell(value: Any) -> Any:
    # NULL 输出为空串；以 =/+/@ 开头的文本加前导单引号，防 Excel 打开归档 CSV 时触发公式注入。
    if value is None:
        return ""
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "@")):
        return "'" + value
    return value


def archive_rows(
    conn: sqlite3.Connection,
    table: str,
    where: str,
    params: tuple[Any, ...],
    tag: str,
) -> tuple[list[sqlite3.Row], Path | None]:
    """把 `SELECT * FROM table WHERE where` 的结果写成 CSV，返回 (行, 文件路径)。

    `table` / `where` 只能由调用方传入硬编码字符串，值一律走 `params` 占位符。
    没有命中行时不建文件，返回 ([], None)。

    应在删除所用的**同一事务连接**上调用：先归档、后删除，二者看到的是同一快照，
    归档内容与被删行严格一致。若之后事务回滚，CSV 会多出一份「没删成的行」，
    这是安全方向的冗余，不会丢证据。
    """
    cursor = conn.execute(f"SELECT * FROM {table} WHERE {where} ORDER BY id", params)
    rows: list[sqlite3.Row] = cursor.fetchall()
    if not rows:
        return [], None
    header: list[str] = [str(col[0]) for col in cursor.description]
    stamp: str = time.strftime("%Y%m%d-%H%M%S")
    safe_tag: str = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in tag)
    target: Path = archive_dir() / f"{table}_{safe_tag}_{stamp}_{uuid.uuid4().hex[:6]}.csv"
    tmp: Path = target.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for row in rows:
            writer.writerow([_cell(row[col]) for col in header])
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)
    return rows, target
