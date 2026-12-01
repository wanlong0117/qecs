"""把已退役的 tariff 表配置显式迁入 tariff_policy（单一真相源）。

背景：v18 迁移只在 tariff_policy 为空时自动迁入，避免覆盖现场已经配置好的
分时电价。若现场在 v17 之后仍通过旧界面 /api/config/tariff 配过价，这些配置
留在旧表里，需要人工确认后用本脚本迁过来。

用法：
    python scripts/migrate_tariff_legacy.py --db energy.db --dry-run
    python scripts/migrate_tariff_legacy.py --db energy.db --apply
    python scripts/migrate_tariff_legacy.py --db energy.db --apply --replace

--replace 会先删掉现有 electricity 规则再写入，等价于「以旧表为准」。
默认不删，旧表规则追加到新表（可能与默认时段重叠，务必先 --dry-run 核对）。
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


def _minutes(hour: int) -> int:
    return hour * 60


def migrate(db_path: Path, *, dry_run: bool, replace: bool) -> dict[str, int]:
    if not db_path.exists():
        raise FileNotFoundError(f"数据库不存在: {db_path}")
    conn = sqlite3.connect(str(db_path))
    try:
        legacy = conn.execute(
            "SELECT id, name, price_cent, start_hour, end_hour, is_default "
            "FROM tariff ORDER BY id"
        ).fetchall()
        current = int(conn.execute(
            "SELECT COUNT(*) FROM tariff_policy WHERE energy_type='electricity'"
        ).fetchone()[0])
        if not legacy:
            return {"legacy": 0, "current": current, "to_insert": 0, "deleted": 0}
        if dry_run:
            return {"legacy": len(legacy), "current": current,
                    "to_insert": len(legacy), "deleted": current if replace else 0}
        with conn:
            deleted = 0
            if replace:
                cursor = conn.execute(
                    "DELETE FROM tariff_policy WHERE energy_type='electricity'"
                )
                deleted = int(cursor.rowcount or 0)
            for row in legacy:
                start = int(row[3]) if row[3] is not None else 0
                end = int(row[4]) if row[4] is not None else 0
                if not (0 <= start <= 24 and 0 <= end <= 24):
                    raise ValueError(f"旧电价 id={row[0]} 小时越界: {start}~{end}")
                conn.execute(
                    "INSERT INTO tariff_policy "
                    "(energy_type, period_name, start_hhmm, end_hhmm, unit_price, "
                    "currency, is_active, updated_at) "
                    "VALUES ('electricity', ?, ?, ?, ?, 'CNY', 1, datetime('now'))",
                    (str(row[1] or "电价"), f"{start:02d}:00", f"{end:02d}:00",
                     float(row[2] or 0) / 100.0),
                )
            conn.execute(
                "INSERT INTO event_log (ts, level, source, code, message, ref_id) "
                "VALUES (strftime('%s','now'), 'warn', 'user', 'TARIFF_LEGACY_IMPORT', ?, 0)",
                (f"从旧 tariff 表迁入 {len(legacy)} 条电价规则"
                 f"（replace={replace}，删除 {deleted} 条现有规则）",),
            )
        return {"legacy": len(legacy), "current": current,
                "to_insert": len(legacy), "deleted": deleted}
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True, help="数据库文件路径")
    parser.add_argument("--dry-run", action="store_true", help="只报告，不写入")
    parser.add_argument("--apply", action="store_true", help="实际写入")
    parser.add_argument("--replace", action="store_true", help="先删除现有 electricity 规则")
    args = parser.parse_args()
    if not args.dry_run and not args.apply:
        parser.error("必须指定 --dry-run 或 --apply 之一")
    stats = migrate(args.db, dry_run=args.dry_run, replace=args.replace)
    action = "预览" if args.dry_run else "完成"
    print(f"{action}：旧表 {stats['legacy']} 条，新表原有 {stats['current']} 条，"
          f"待写入 {stats['to_insert']} 条，删除 {stats['deleted']} 条")


if __name__ == "__main__":
    main()
