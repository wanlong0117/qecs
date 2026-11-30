"""清理模拟器预置的演示数据（表 / 点位 / 设备 / 节点）及其全部从属数据。

为什么需要：simulate 模式预置 4 栋×25 块「模拟-*」电表及 QECS 2.0 西门子 S7 演示产线/批次，
切到 live 后即使已自动停用，历史日报、原始读数、演示批次与控制日志仍留在库里；报表一旦混入
演示数据，现场对账会直接失真。本脚本按 `is_demo` 标记整条链路删除，不依赖名称前缀。

架构约定（B1 / B2 单一事实源）：
  · 不再手写 `_STEP_TEMPLATES` 表清单：从属表与外键顺序一律由 `fk_graph` 从数据库
    `PRAGMA foreign_key_list` 自动推导；
  · `is_demo` 是实体级标记，不沿引用链传播：用户手配在演示实体上的告警规则（`is_demo=0`）
    由 `fk_graph.downgrade_dangling_alert_rules()` 自动解绑降级为全局规则（若已有同类全局规则
    则先归档至 CSV 再去重删除），绝不静默误删用户配置；
  · 单事务执行，失败整体回滚；执行前请先备份（`scripts/backup.py`）；
  · 清理后用 `scripts/recompute.py` 重算受影响的统计日。

用法：
    python scripts/clear_demo.py --db energy.db --dry-run   # 先看会删掉什么（纯只读）
    python scripts/clear_demo.py --db energy.db             # 真正清理
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

# Windows 控制台默认按 cp1252 编码，打印中文会抛 UnicodeEncodeError，把整个 CI 步骤
# 直接跑挂（本地 macOS/Linux 是 UTF-8，永远复现不出来）。stdout / stderr 都定成 UTF-8 并
# 用 replace 兜底：日志里最多出现问号，不会因为一句话把构建/清理停掉。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import db  # noqa: E402
import fk_graph  # noqa: E402

_DEMO_TABLES: tuple[str, ...] = ("node", "device", "point", "meter", "alert_rule", "scada_view")


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(str(row[1]) == column for row in rows)


def _demo_entity_ids(conn: sqlite3.Connection) -> dict[str, list[int]]:
    """收集全库 `is_demo=1` 的实体与演示规则 ID（兼容未迁移旧库的只读 `--dry-run`）。"""
    entity_ids: dict[str, list[int]] = {}
    for table in _DEMO_TABLES:
        if not _has_column(conn, table, "is_demo"):
            continue
        ids = [
            int(row[0])
            for row in conn.execute(f"SELECT id FROM {table} WHERE is_demo=1 ORDER BY id")
        ]
        if ids:
            entity_ids[table] = ids
    return entity_ids


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
    """统计将被清理的行数（纯只读，复用 `fk_graph.plan_purge` 单一事实源）。"""
    return fk_graph.plan_purge(conn, _demo_entity_ids(conn))


def clear(conn: sqlite3.Connection) -> dict[str, int]:
    """在同一事务连接上先降级悬空用户规则，再按外键图清理全部演示数据。"""
    entity_ids = _demo_entity_ids(conn)
    if not any(entity_ids.values()):
        return {}
    dedup = fk_graph.downgrade_dangling_alert_rules(conn, entity_ids)
    stats = fk_graph.purge(conn, entity_ids)
    if int(dedup.get("dedup_deleted") or 0):
        stats["alert_rule"] = stats.get("alert_rule", 0) + int(dedup["dedup_deleted"])
    if int(dedup.get("cascaded_states") or 0):
        stats["alert_state"] = stats.get("alert_state", 0) + int(dedup["cascaded_states"])
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="清理模拟器预置的演示数据")
    parser.add_argument("--db", default=str(ROOT / "energy.db"), help="数据库文件路径")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不删除")
    args = parser.parse_args(argv)

    db_path = Path(args.db).resolve()
    if not db_path.exists():
        print(f"数据库不存在: {db_path}")
        return 2
    db.DB_PATH = db_path
    if args.dry_run:
        # dry-run 承诺只统计。原先先 init_db() 会把 schema.sql 与迁移跑一遍，
        # 「先看看会删多少」的动作本身就在改库结构。
        db.use_readonly(db_path)
    else:
        if db._conn is not None:
            db._conn.close()
            db._conn = None
        db.init_db()

    conn = db.get_conn()
    real_meters: int = 0
    if _has_column(conn, "meter", "is_demo"):
        real_row = db.query_one(
            "SELECT COUNT(*) AS cnt FROM meter WHERE is_demo=0 AND is_enabled=1 AND is_counted=1"
        )
        real_meters = int(real_row["cnt"] or 0) if real_row is not None else 0

    planned = _counts(conn)
    summary = "，".join(f"{table} {count} 行" for table, count in planned.items()) or "无"
    print(f"数据库      : {db_path}")
    print(f"真实表数量  : {real_meters}（不会被清理）")
    print(f"将清理      : {summary}")
    if args.dry_run:
        print("\n--dry-run：未删除任何数据。去掉该参数即可执行清理。")
        return 0
    if not any(planned.values()):
        print("没有需要清理的演示数据。")
        return 0

    with db.transaction() as txn:
        stats = clear(txn)
    cleaned_text = "，".join(f"{table} {count} 行" for table, count in stats.items() if count)
    db.log_event("warn", "api", "DEMO_CLEARED", f"已清理演示数据：{cleaned_text}")
    print(f"清理完成    : {cleaned_text}")
    if real_meters:
        print("提示：受影响的统计日请执行 scripts/recompute.py 按新口径重算。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
