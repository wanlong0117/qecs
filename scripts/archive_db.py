"""QECS SQLite 历史数据按月归档与空间回收工具。

用法示例:
    python scripts/archive_db.py --db energy.db --days 90 --dry-run
    python scripts/archive_db.py --db energy.db --days 90 --vacuum
"""
from __future__ import annotations

import argparse
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path


def archive_old_readings(
    db_path: Path,
    days: int = 90,
    archive_dir: Path | None = None,
    dry_run: bool = False,
    vacuum: bool = False,
) -> dict[str, int | str]:
    """将早于指定天数的 reading 记录归档至按月切分的独立 SQLite 库并清理主库。"""
    if days < 7:
        raise ValueError("days 至少为 7，避免误删近期生产数据")
    if not db_path.exists():
        raise FileNotFoundError(f"数据库不存在: {db_path}")

    cutoff_ts = int(time.time()) - days * 86400
    target_dir = archive_dir or (db_path.parent / "archives")
    month_tag = datetime.fromtimestamp(cutoff_ts, tz=timezone.utc).strftime("%Y%m")
    archive_path = target_dir / f"energy_archive_{month_tag}.db"

    conn = sqlite3.connect(str(db_path))
    try:
        count_row = conn.execute(
            "SELECT COUNT(*) FROM reading WHERE ts < ?", (cutoff_ts,)
        ).fetchone()
        total = int(count_row[0] if count_row else 0)
        if dry_run or total == 0:
            return {
                "matched_rows": total,
                "archived_rows": 0,
                "archive_path": str(archive_path) if total else "",
                "dry_run": 1 if dry_run else 0,
            }

        target_dir.mkdir(parents=True, exist_ok=True)
        arch = sqlite3.connect(str(archive_path))
        try:
            arch.execute(
                """
                CREATE TABLE IF NOT EXISTS reading_archive (
                    id INTEGER PRIMARY KEY,
                    point_id INTEGER NOT NULL,
                    ts INTEGER NOT NULL,
                    value REAL,
                    quality TEXT,
                    raw_text TEXT
                )
                """
            )
            rows = conn.execute(
                "SELECT id, point_id, ts, value, quality, raw_text FROM reading WHERE ts < ?",
                (cutoff_ts,),
            ).fetchall()
            arch.executemany(
                "INSERT OR IGNORE INTO reading_archive (id, point_id, ts, value, quality, raw_text) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
            arch.commit()
        finally:
            arch.close()

        conn.execute("DELETE FROM reading WHERE ts < ?", (cutoff_ts,))
        conn.commit()
        if vacuum:
            conn.execute("VACUUM")
        return {
            "matched_rows": total,
            "archived_rows": len(rows),
            "archive_path": str(archive_path),
            "dry_run": 0,
        }
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="QECS SQLite 历史读数归档工具")
    parser.add_argument("--db", default="energy.db", help="主库路径（默认 energy.db）")
    parser.add_argument("--days", type=int, default=90, help="保留最近 N 天（默认 90）")
    parser.add_argument("--archive-dir", default="", help="归档目录（默认 <db>/archives）")
    parser.add_argument("--dry-run", action="store_true", help="仅统计待归档行数，不修改数据库")
    parser.add_argument("--vacuum", action="store_true", help="归档删除后执行 VACUUM 回收磁盘空间")
    args = parser.parse_args()

    res = archive_old_readings(
        db_path=Path(args.db),
        days=args.days,
        archive_dir=Path(args.archive_dir) if args.archive_dir else None,
        dry_run=args.dry_run,
        vacuum=args.vacuum,
    )
    print(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
