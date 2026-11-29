"""从数据库自身推导外键依赖图与通用清理引擎（B1 单一事实源）。

为什么需要（评审报告 5.2 / 路线图 B1）：
过去「删除一个实体要处理哪些关联表」在三处各自手抄了一份：
  1. `api_config.py` 的 `_REF_RULES` + `CLEANUP_RULES`
  2. `scripts/clear_demo.py` 的 `_STEP_TEMPLATES`
  3. `schema.sql` 的外键 DDL（唯一真相）
v13 加 `control_command_log`、v14 加 `qms_batch` 时前两处都没同步，直接造成 P0 死锁。

本模块把 `PRAGMA foreign_key_list` 作为唯一事实源，只保留两项无法从 DDL 推导的业务输入：
  · `ENTITY_TABLES`：参与业务层级的实体表，必须按自底向上顺序最后删；
  · `ORPHAN_OWNERS`：为高频写入性能刻意不建外键的时序/汇总表（见 schema.sql:127）。
"""
from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from typing import Any

import archive
import db

# 实体表：参与业务层级，删除时必须自底向上，不能当普通从属表提前删。
ENTITY_TABLES: frozenset[str] = frozenset({
    "node", "device", "point", "meter", "energy_category",
})

# 实体自底向上的删除顺序：point 依赖 device，device/meter 依赖 node，meter 依赖 energy_category。
ENTITY_DELETE_ORDER: tuple[str, ...] = (
    "point", "meter", "device", "node", "energy_category",
)

# 无外键声明但逻辑上从属于实体的「孤儿表」：
# reading / reading_latest / hourly / daily 为写入性能未建 FK（见 schema.sql），PRAGMA 抓不到。
ORPHAN_OWNERS: dict[str, tuple[tuple[str, str], ...]] = {
    "point": (("reading", "point_id"), ("reading_latest", "point_id")),
    "meter": (("hourly", "meter_id"), ("daily", "meter_id")),
}


class ReferenceBlocked(ValueError):
    """删除/清理被其它数据引用挡住：带人话文案 + 结构化阻塞清单 + 应返回的状态码。

    定义在本模块而不是 `api_config`：`purge()` 在删实体前也要抛同一种异常，
    而 `api_config` 已经 import 本模块，反向 import 会循环。

    继承 ValueError：没接住它的老调用点仍按 400 处理，不会退化成 500。
    """

    def __init__(self, message: str, blockers: list[dict[str, Any]], status: int = 409) -> None:
        super().__init__(message)
        self.blockers: list[dict[str, Any]] = blockers
        self.status: int = status


def _scan_fk_edges(conn: sqlite3.Connection) -> tuple[tuple[str, str, str, str], ...]:
    """扫描全库外键，返回排序后的 `(child_table, fk_col, parent_table, on_delete)` 元组。"""
    edges: list[tuple[str, str, str, str]] = []
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    for (child,) in tables:
        child_name = str(child)
        for fk in conn.execute(f"PRAGMA foreign_key_list({child_name})").fetchall():
            # PRAGMA foreign_key_list: (id, seq, table, from, to, on_update, on_delete, match)
            edges.append((child_name, str(fk[3]), str(fk[2]), str(fk[6] or "NO ACTION").upper()))
    return tuple(edges)


# 按 `(数据库文件绝对路径, SQLite PRAGMA schema_version)` 缓存外键图：
# 任何 DDL（CREATE / ALTER / DROP）都会让 SQLite 自动递增 `PRAGMA schema_version`，
# 因此迁移与测试里动态建表都会自动失效重扫，不存在陈旧缓存。
_EDGE_CACHE: dict[tuple[str, int], tuple[tuple[str, str, str, str], ...]] = {}


def _fk_edges(conn: sqlite3.Connection) -> tuple[tuple[str, str, str, str], ...]:
    """读取当前连接的外键边集；文件库按 `(db_file, PRAGMA schema_version)` 缓存，内存库直扫。"""
    db_list = conn.execute("PRAGMA database_list").fetchall()
    db_file: str = str(db_list[0][2]) if db_list else ""
    if not db_file:
        return _scan_fk_edges(conn)
    cookie_row = conn.execute("PRAGMA schema_version").fetchone()
    cookie: int = int(cookie_row[0]) if cookie_row is not None else 0
    key = (db_file, cookie)
    cached = _EDGE_CACHE.get(key)
    if cached is None:
        if len(_EDGE_CACHE) >= 64:
            _EDGE_CACHE.clear()
        cached = _scan_fk_edges(conn)
        _EDGE_CACHE[key] = cached
    return cached


def fk_referrers(
    conn: sqlite3.Connection, table: str, *, include_self: bool = False
) -> list[tuple[str, str, str]]:
    """仅从 `PRAGMA foreign_key_list` 返回引用 `table` 的 `[(引用表, 外键列, on_delete)]`。"""
    out: list[tuple[str, str, str]] = []
    for child, column, parent, on_delete in _fk_edges(conn):
        if parent != table:
            continue
        if not include_self and child == table:
            continue
        out.append((child, column, on_delete))
    return out


def self_refs(conn: sqlite3.Connection, table: str) -> list[tuple[str, str, str]]:
    """返回 `table` 的自引用外键 `[(table, 外键列, on_delete)]`（如 `node.parent_id`）。"""
    return [
        (child, column, on_delete)
        for child, column, parent, on_delete in _fk_edges(conn)
        if parent == table and child == table
    ]


def referrers(
    conn: sqlite3.Connection, table: str, *, include_self: bool = False
) -> list[tuple[str, str, str]]:
    """返回 `[(引用表, 外键列, on_delete)]`，合并真实外键与 `ORPHAN_OWNERS` 孤儿表。

    默认排除自引用（`include_self=False`），与 `self_refs()` 互补。
    """
    out: list[tuple[str, str, str]] = fk_referrers(conn, table, include_self=include_self)
    seen: set[tuple[str, str]] = {(child, col) for child, col, _ in out}
    for child, column in ORPHAN_OWNERS.get(table, ()):
        if (child, column) not in seen and (include_self or child != table):
            out.append((child, column, "NO ACTION"))
            seen.add((child, column))
    return out


def _has_id_column(conn: sqlite3.Connection, table: str) -> bool:
    return any(str(row[1]) == "id" for row in conn.execute(f"PRAGMA table_info({table})").fetchall())


def downgrade_dangling_alert_rules(
    conn: sqlite3.Connection, entity_ids: Mapping[str, Sequence[int]]
) -> dict[str, Any]:
    """清理演示实体前，处理 `is_demo=0` 但指向待删实体的用户告警规则（B1-3）。

    `is_demo` 是实体级标记，不会沿引用链传播：用户给演示设备手建一条规则，`is_demo=0`。
    处理优先级：
      1. 检测目标 `(rule_type, IFNULL(device_id,0), IFNULL(meter_id,0), IFNULL(point_id,0))`
         在 `uq_alert_rule_target` 唯一索引下是否已存在冲突规则；
      2. 无冲突 -> 把指向待删实体的外键列置 NULL（降级为全局规则，保留用户配置与 alert_state）；
      3. 有冲突 -> 同类型全局规则已在生效，先把重复规则整行归档到
         `<LOG_DIR>/archive/alert_rule_dedup_<ts>_<id>.csv`，再删除该规则，并在审计日志中
         明确记录 `alert_state` 随 `ON DELETE CASCADE` 联动清理的后果。
    """
    id_sets: dict[str, set[int]] = {
        col: {int(x) for x in (entity_ids.get(tbl) or ())}
        for col, tbl in (("device_id", "device"), ("meter_id", "meter"), ("point_id", "point"))
    }
    clauses: list[str] = []
    params: list[int] = []
    for col in ("device_id", "meter_id", "point_id"):
        ids = sorted(id_sets[col])
        if ids:
            clauses.append(f"{col} IN ({','.join('?' * len(ids))})")
            params.extend(ids)
    if not clauses:
        return {"downgraded": 0, "dedup_deleted": 0, "cascaded_states": 0, "archive": None}

    candidates = conn.execute(
        f"SELECT id, rule_type, name, device_id, meter_id, point_id FROM alert_rule "
        f"WHERE IFNULL(is_demo, 0) = 0 AND ({' OR '.join(clauses)}) ORDER BY id",
        tuple(params),
    ).fetchall()
    if not candidates:
        return {"downgraded": 0, "dedup_deleted": 0, "cascaded_states": 0, "archive": None}

    downgraded_names: list[str] = []
    # (rule_id, rule_name, rule_type, global_id, global_name)
    conflicts: list[tuple[int, str, str, int, str]] = []

    for row in candidates:
        rid = int(row[0])
        rule_type = str(row[1])
        rname = str(row[2])
        new_dev = None if (row[3] is not None and int(row[3]) in id_sets["device_id"]) else row[3]
        new_meter = None if (row[4] is not None and int(row[4]) in id_sets["meter_id"]) else row[4]
        new_point = None if (row[5] is not None and int(row[5]) in id_sets["point_id"]) else row[5]

        existing = conn.execute(
            "SELECT id, name FROM alert_rule "
            "WHERE rule_type = ? "
            "  AND IFNULL(device_id, 0) = IFNULL(?, 0) "
            "  AND IFNULL(meter_id, 0) = IFNULL(?, 0) "
            "  AND IFNULL(point_id, 0) = IFNULL(?, 0) "
            "  AND id <> ? "
            "LIMIT 1",
            (rule_type, new_dev, new_meter, new_point, rid),
        ).fetchone()

        if existing is None:
            conn.execute(
                "UPDATE alert_rule SET device_id = ?, meter_id = ?, point_id = ? WHERE id = ?",
                (new_dev, new_meter, new_point, rid),
            )
            downgraded_names.append(f"「{rname}」(id={rid})")
        else:
            conflicts.append((rid, rname, rule_type, int(existing[0]), str(existing[1])))

    if downgraded_names:
        db.log_event_on(
            conn, "warn", "api", "ALERT_RULE_DOWNGRADED",
            f"清理关联实体前将 {len(downgraded_names)} 条用户告警规则解绑降级为全局规则："
            + "、".join(downgraded_names),
        )

    archive_path_str: str | None = None
    cascaded_states: int = 0
    if conflicts:
        dedup_ids = [item[0] for item in conflicts]
        ph = ",".join("?" * len(dedup_ids))
        state_row = conn.execute(
            f"SELECT COUNT(*) FROM alert_state WHERE rule_id IN ({ph})",
            tuple(dedup_ids),
        ).fetchone()
        cascaded_states = int(state_row[0]) if state_row is not None else 0
        _rows, path = archive.archive_rows(
            conn, "alert_rule", f"id IN ({ph})", tuple(dedup_ids), "dedup"
        )
        conn.execute(f"DELETE FROM alert_rule WHERE id IN ({ph})", tuple(dedup_ids))
        archive_path_str = str(path) if path is not None else None
        pairs = "、".join(
            f"「{rname}」(id={rid}，与既有全局规则「{gname}」id={gid} 同为 {rtype})"
            for rid, rname, rtype, gid, gname in conflicts
        )
        db.log_event_on(
            conn, "warn", "api", "ALERT_RULE_DEDUP_ARCHIVED",
            f"清理实体时检测到同类型全局规则已存在，为避免 uq_alert_rule_target 唯一约束冲突，"
            f"已将 {len(dedup_ids)} 条重复规则归档至 {path.name if path else '-'} 后删除：{pairs}；"
            f"注意：删除规则会触发 ON DELETE CASCADE 连带清除对应的 alert_state 运行时状态"
            f"（共 {cascaded_states} 条），原有全局规则保留并继续生效",
        )

    return {
        "downgraded": len(downgraded_names),
        "dedup_deleted": len(conflicts),
        "cascaded_states": cascaded_states,
        "archive": archive_path_str,
    }


# 阻塞提示里用的表的中文叫法。缺省回退成表名（新增表不改这里也不会出错）。
_TABLE_LABELS: dict[str, str] = {
    "node": "组织节点",
    "device": "设备",
    "point": "点位",
    "meter": "计量表",
    "energy_category": "能源分类",
    "alert_rule": "告警规则",
    "control_command_log": "控制记录",
    "qms_batch": "生产批次",
}


def find_blockers(
    conn: sqlite3.Connection, entity_ids: Mapping[str, Sequence[int]]
) -> list[dict[str, Any]]:
    """找出「不在本次清理范围内、却仍引用待删实体」的行（B1-2 前置检查）。

    为什么必须在删实体前跑，而不是等 SQLite 抛异常：
    `DELETE FROM device` 失败只会给出 `FOREIGN KEY constraint failed`，一句人话都没有——
    现场既不知道是哪张表挡的，也不知道该去哪个页面清理。这正是 P0 死锁最初的成因。

    两种阻塞来源分开统计：
      · 非实体引用表（如新增的业务表引用了 device）：只要还有行指向待删实体就算阻塞；
      · 实体引用表（point 引用 device 这类）：只统计**不在本次清理名单内**的行，
        名单内的会被一起删掉，不算阻塞。
    """
    normalized: dict[str, set[int]] = {
        table: {int(x) for x in ids} for table, ids in entity_ids.items() if ids
    }
    blockers: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    for parent, ids in normalized.items():
        if parent not in ENTITY_TABLES:
            continue
        sorted_ids = sorted(ids)
        placeholders = ",".join("?" * len(sorted_ids))
        for child, column, on_delete in referrers(conn, parent, include_self=True):
            if on_delete == "CASCADE":
                continue          # 数据库会自己清掉，不构成阻塞
            if (child, column) in seen:
                continue
            seen.add((child, column))

            excluded = normalized.get(child, set()) if child in ENTITY_TABLES else set()
            where = f"{column} IN ({placeholders})"
            params: list[Any] = list(sorted_ids)
            if excluded:
                ex_ids = sorted(excluded)
                where += f" AND id NOT IN ({','.join('?' * len(ex_ids))})"
                params.extend(ex_ids)

            row = conn.execute(f"SELECT COUNT(*) FROM {child} WHERE {where}", tuple(params)).fetchone()
            count = int(row[0]) if row is not None else 0
            if not count:
                continue

            names: list[str] = []
            if _has_id_column(conn, child) and _has_label_column(conn, child):
                label_col = _label_column(conn, child)
                rows = conn.execute(
                    f"SELECT {label_col} FROM {child} WHERE {where} ORDER BY id LIMIT 5", tuple(params)
                ).fetchall()
                names = [str(r[0]) for r in rows if r[0] is not None]

            label = _TABLE_LABELS.get(child, child)
            blockers.append({
                "hint": f"{label}（{child}）",
                "table": child,
                "count": count,
                "names": names,
                "action": f"请先清理这 {count} 条{label}记录",
            })

    return blockers


def _label_column(conn: sqlite3.Connection, table: str) -> str:
    """挑一个能代表该行的可读列：优先 name，其次 batch_no / target_addr / cmd_uuid。"""
    cols = {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for candidate in ("name", "batch_no", "target_addr", "cmd_uuid"):
        if candidate in cols:
            return candidate
    return "id"


def _has_label_column(conn: sqlite3.Connection, table: str) -> bool:
    cols = {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    return bool(cols & {"name", "batch_no", "target_addr", "cmd_uuid"})


def _try_delete(
    conn: sqlite3.Connection, sql: str, params: tuple[Any, ...]
) -> tuple[bool, int]:
    """在独立 SAVEPOINT 内尝试一条 DELETE：被外键挡住则只回滚本步并返回 `(False, 0)`。"""
    conn.execute("SAVEPOINT sp_fk_step")
    try:
        cur = conn.execute(sql, params)
        conn.execute("RELEASE SAVEPOINT sp_fk_step")
        return True, int(cur.rowcount or 0)
    except sqlite3.IntegrityError:
        conn.execute("ROLLBACK TO SAVEPOINT sp_fk_step")
        conn.execute("RELEASE SAVEPOINT sp_fk_step")
        return False, 0


def purge(
    conn: sqlite3.Connection, entity_ids: Mapping[str, Sequence[int]]
) -> dict[str, int]:
    """在同一事务（SAVEPOINT）内清理指定实体及其全部从属数据（B1-2）。

    设计要点：
      · 不手工维护表顺序：从属表在 `SAVEPOINT` 内迭代重试（最多 8 轮），被下一层外键挡住
        就只回滚单步、先清更深层子表，下一轮再来；
      · 实体表（`ENTITY_TABLES`）绝不当从属表提前删，而是在从属表清空后严格按
        `point -> meter -> device -> node -> energy_category` 自底向上删除；
      · 整个 `purge()` 包在外层 `SAVEPOINT sp_fk_purge` 内，末尾强制执行
        `PRAGMA foreign_key_check`——任何一步删不掉或留下悬空外键，整批原子回滚，绝不删一半。
    """
    if not conn.in_transaction:
        conn.execute("PRAGMA foreign_keys = ON")
    else:
        fk_on = conn.execute("PRAGMA foreign_keys").fetchone()
        if not fk_on or int(fk_on[0]) != 1:
            raise RuntimeError("purge() 要求数据库连接已开启 PRAGMA foreign_keys = ON")

    normalized: dict[str, list[int]] = {
        table: [int(x) for x in ids]
        for table, ids in entity_ids.items()
        if ids
    }
    if not normalized:
        return {}

    stats: dict[str, int] = {}
    conn.execute("SAVEPOINT sp_fk_purge")
    try:
        for _ in range(8):
            progressed = 0
            for parent, ids in normalized.items():
                placeholders = ",".join("?" * len(ids))
                params = tuple(ids)
                for child, column, _on_del in referrers(conn, parent):
                    if child in ENTITY_TABLES:
                        continue
                    ok_step, deleted = _try_delete(
                        conn,
                        f"DELETE FROM {child} WHERE {column} IN ({placeholders})",
                        params,
                    )
                    if ok_step:
                        if deleted:
                            stats[child] = stats.get(child, 0) + deleted
                            progressed += deleted
                        continue
                    # 被更深一层无 CASCADE 的子表挡住时，顺着外键图先清孙表，下轮即可删掉 child
                    if _has_id_column(conn, child):
                        sub_sql = f"SELECT id FROM {child} WHERE {column} IN ({placeholders})"
                        for grandchild, gc_col, _gc_od in referrers(conn, child):
                            if grandchild in ENTITY_TABLES:
                                continue
                            _ok_gc, gc_del = _try_delete(
                                conn,
                                f"DELETE FROM {grandchild} WHERE {gc_col} IN ({sub_sql})",
                                params,
                            )
                            if gc_del:
                                stats[grandchild] = stats.get(grandchild, 0) + gc_del
                                progressed += gc_del
            if not progressed:
                break

        # 非实体目标（例如独立传入的全局演示规则 id）先于实体表清理
        for table, ids in normalized.items():
            if table in ENTITY_TABLES:
                continue
            placeholders = ",".join("?" * len(ids))
            cur = conn.execute(f"DELETE FROM {table} WHERE id IN ({placeholders})", tuple(ids))
            stats[table] = stats.get(table, 0) + int(cur.rowcount or 0)

        # 删实体前先查「谁还挡着」。从属表此刻已清空，剩下的都是真正的阻塞者：
        # 抛 ReferenceBlocked 而不是让 SQLite 抛 FK 错误，是为了让调用方和界面
        # 拿得到「哪张表、多少条、叫什么名字」。外层 SAVEPOINT 会整体回滚，数据不变。
        blockers = find_blockers(conn, normalized)
        if blockers:
            parts = "；".join(
                f"{b['hint']}：{b['count']} 条"
                + (f"（{'、'.join(f'「{n}」' for n in b['names'])}）" if b["names"] else "")
                for b in blockers
            )
            raise ReferenceBlocked(
                f"以下数据仍引用待清理的实体，先处理才能继续 —— {parts}", blockers
            )

        # 实体表严格自底向上删除
        for table in ENTITY_DELETE_ORDER:
            ids = normalized.get(table)
            if not ids:
                continue
            placeholders = ",".join("?" * len(ids))
            cur = conn.execute(f"DELETE FROM {table} WHERE id IN ({placeholders})", tuple(ids))
            stats[table] = int(cur.rowcount or 0)

        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            sample = ", ".join(f"{r[0]}(rowid={r[1]})->{r[2]}" for r in violations[:3])
            raise sqlite3.IntegrityError(f"purge 后外键完整性检查未通过: {sample}")

        conn.execute("RELEASE SAVEPOINT sp_fk_purge")
    except BaseException:
        conn.execute("ROLLBACK TO SAVEPOINT sp_fk_purge")
        conn.execute("RELEASE SAVEPOINT sp_fk_purge")
        raise

    return stats


# 兼容路线图文档中的函数命名
purge_demo = purge


def plan_purge(
    conn: sqlite3.Connection, entity_ids: Mapping[str, Sequence[int]]
) -> dict[str, int]:
    """只读统计 `purge()` 将影响的行数（供 `--dry-run` 预览，绝不执行写语句）。

    同一从属表可能同时通过多列引用不同实体（如 `meter_point` 同时引用 `meter` 与 `point`），
    这里按表合并 `OR` 条件做一次 `SELECT COUNT(*)`，避免重复计数。
    """
    normalized: dict[str, list[int]] = {
        table: [int(x) for x in ids]
        for table, ids in entity_ids.items()
        if ids
    }
    if not normalized:
        return {}

    child_clauses: dict[str, list[str]] = {}
    child_params: dict[str, list[int]] = {}
    for parent, ids in normalized.items():
        placeholders = ",".join("?" * len(ids))
        for child, column, _on_del in referrers(conn, parent):
            if child in ENTITY_TABLES:
                continue
            child_clauses.setdefault(child, []).append(f"{column} IN ({placeholders})")
            child_params.setdefault(child, []).extend(ids)

    planned: dict[str, int] = {}
    for child in sorted(child_clauses):
        where = " OR ".join(child_clauses[child])
        # alert_rule 中 is_demo=0 的用户规则走降级保留路径，不计入「将删除」
        if child == "alert_rule" and "alert_rule" in normalized:
            extra_ids = normalized["alert_rule"]
            where = f"(({where}) AND IFNULL(is_demo, 0) = 1) OR id IN ({','.join('?' * len(extra_ids))})"
            params = (*child_params[child], *extra_ids)
        elif child == "alert_rule":
            where = f"({where}) AND IFNULL(is_demo, 0) = 1"
            params = tuple(child_params[child])
        else:
            params = tuple(child_params[child])
        row = conn.execute(f"SELECT COUNT(*) FROM {child} WHERE {where}", params).fetchone()
        count = int(row[0]) if row is not None else 0
        if count:
            planned[child] = count
        if child == "alert_rule" and count:
            st_row = conn.execute(
                f"SELECT COUNT(*) FROM alert_state WHERE rule_id IN "
                f"(SELECT id FROM alert_rule WHERE {where})",
                params,
            ).fetchone()
            if st_row is not None and int(st_row[0]):
                planned["alert_state"] = int(st_row[0])

    for table, ids in normalized.items():
        if table in ENTITY_TABLES or table in planned:
            continue
        placeholders = ",".join("?" * len(ids))
        row = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE id IN ({placeholders})", tuple(ids)
        ).fetchone()
        if row is not None and int(row[0]):
            planned[table] = int(row[0])

    for table in ENTITY_DELETE_ORDER:
        ids = normalized.get(table)
        if ids:
            planned[table] = len(ids)

    return planned
