"""配置后台 API：7 类资源 CRUD、点位试读、设备连接测试、事件日志、采集热生效。

全部路由挂 require_auth 依赖；成功 {ok:true,data?}，失败 {ok:false,error} + 状态码。
"""
from __future__ import annotations

import sqlite3
import time
from typing import Any, Callable, Coroutine, NamedTuple

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError

import db
import fk_graph
from aggregation import load_retention, save_retention
from auth import require_auth
from collector import collector
from collector_s7_bridge import test_siemens_s7_connection
from modbus import ModbusError
from siemens_s7 import S7Error
from schemas import (
    DeviceIn,
    EnergyCategoryIn,
    MeterIn,
    MeterPointIn,
    NodeIn,
    PointIn,
    RetentionIn,
    TariffIn,
    fail,
    ok,
    validate_point,
)
from settings import (
    DEFAULT_TIMEOUT_MS,
    EVENT_LOG_MAX_ROWS,
    PROBE_TIMEOUT_MS,
    RESOURCES,
    RETENTION_DAYS,
    RETENTION_DAYS_MAX,
    RETENTION_DAYS_MIN,
    RETENTION_EVENT_ROWS_MAX,
    RETENTION_EVENT_ROWS_MIN,
)

router = APIRouter(prefix="/api", tags=["config"], dependencies=[Depends(require_auth)])

MODEL_MAP: dict[str, type[BaseModel]] = {
    "node": NodeIn,
    "device": DeviceIn,
    "point": PointIn,
    "energy_category": EnergyCategoryIn,
    "meter": MeterIn,
    "meter_point": MeterPointIn,
    "tariff": TariffIn,
}

# 删除前的引用预检规则：被引用实体 -> 谁引用了它、在界面上该去哪清理。
#
# 历史：v0.2.0 只登记了 alert_rule 一张表（原 `_ALERT_REF_COLUMNS`），v13 加的
# control_command_log、v14 加的 qms_batch、以及 node.parent_id 自引用都没跟上，
# 结果是「用过一次远程控制的点位 / 开过一次批次的节点，界面上永久删不掉」，
# 409 兜底文案还把人指向告警配置（评审报告 P0-1~3）。
#
# 每条规则自带「标签列」：不是每张表都有 name——control_command_log 用 target_addr，
# qms_batch 用 batch_no，meter_point 没有可读列（只计数）。
#
# 状态码：只被告警规则挡住时沿用 400（v0.2.0 起的既有契约，已有用例锁定）；
# 其它引用沿用「约束冲突」语义的 409。两种情况都带结构化 blockers（见 _run）。
#
# 不登记在这里的外键都在 CLEANUP_RULES 里随实体一起清理（meter 名下的 meter_point）。
# 控制日志 / 生产批次**不**自动连带删除：它们是审计与对账依据，必须走各自的
# 「归档后删除」接口（策略 A，见 archive.py）。
class RefRule(NamedTuple):
    table: str
    column: str
    label: str | None   # 用于列举的可读列；None = 只计数
    hint: str           # 界面上的叫法
    action: str         # 让人照着做的下一步；{id} 会替换成被删实体的 id
    route: str          # 前端跳转（B5 前端用）；{id} 同上
    status: int         # 400 / 409，见上方说明


_REF_RULES: dict[str, tuple[RefRule, ...]] = {
    "device": (
        RefRule("alert_rule", "device_id", "name", "告警规则",
                "请先到「告警配置」删除或改绑这些规则", "#config/alert", 400),
        RefRule("control_command_log", "device_id", "target_addr", "设备控制记录",
                "请先归档清理（DELETE /api/control/logs?device_id={id}）",
                "#workbench/control", 409),
        RefRule("point", "device_id", "name", "该设备下的点位",
                "请先删除这些点位", "#config/point", 409),
    ),
    "point": (
        RefRule("alert_rule", "point_id", "name", "告警规则",
                "请先到「告警配置」删除或改绑这些规则", "#config/alert", 400),
        RefRule("control_command_log", "point_id", "target_addr", "设备控制记录",
                "请先归档清理（DELETE /api/control/logs?point_id={id}）",
                "#workbench/control", 409),
        RefRule("meter_point", "point_id", None, "表-点位关联",
                "请先到「表-点位关联」解除", "#config/meter_point", 409),
    ),
    "meter": (
        RefRule("alert_rule", "meter_id", "name", "告警规则",
                "请先到「告警配置」删除或改绑这些规则", "#config/alert", 400),
        RefRule("qms_batch", "meter_id", "batch_no", "生产批次",
                "请先结束并归档清理（DELETE /api/qms/batches?meter_id={id}）",
                "#workbench/qms", 409),
    ),
    "node": (
        RefRule("node", "parent_id", "name", "组织树子节点",
                "请先删除或移走这些子节点", "#config/node", 409),
        RefRule("device", "node_id", "name", "挂在该节点下的设备",
                "请先删除或改挂这些设备", "#config/device", 409),
        RefRule("meter", "node_id", "name", "挂在该节点下的计量表",
                "请先删除或改挂这些计量表", "#config/meter", 409),
        RefRule("qms_batch", "node_id", "batch_no", "生产批次",
                "请先结束并归档清理（DELETE /api/qms/batches?node_id={id}）",
                "#workbench/qms", 409),
    ),
    "energy_category": (
        RefRule("meter", "category_id", "name", "使用该分类的计量表",
                "请先把这些计量表改到其它能源分类", "#config/meter", 409),
    ),
}

# 列举名称时最多展示几条（其余以「等 N 条」概括）
_REF_NAME_LIMIT: int = 5


# ReferenceBlocked 定义在 fk_graph：purge() 也要抛它，而本模块已 import fk_graph，
# 反向定义会循环。这里重新导出，保持 `api_config.ReferenceBlocked` 这个老引用点可用。
ReferenceBlocked = fk_graph.ReferenceBlocked


class ConfigService:
    """配置资源服务层：通用 CRUD + 点位校验 + 设备连接测试。"""

    # 电价资源的物理表：统一到 tariff_policy，旧 tariff 表退役不再读写。
    # 对外仍沿用 /api/config/tariff 的旧字段契约（name/price_cent/...），
    # 前端与既有调用方无需改动，由 _to_storage/_to_api 做双向映射。
    PHYSICAL_TABLE: dict[str, str] = {"tariff": "tariff_policy"}

    @classmethod
    def _table(cls, resource: str) -> str:
        return cls.PHYSICAL_TABLE.get(resource, resource)

    @staticmethod
    def _hhmm(hour: Any) -> str:
        """旧整数小时 -> HH:MM；None 归一为 00:00（配合 start=end 表示全天）。"""
        if hour is None:
            return "00:00"
        value = int(hour)
        if not 0 <= value <= 24:
            raise ValueError(f"小时必须在 0~24 之间，实际 {value}")
        return f"{value:02d}:00"

    @classmethod
    def _to_storage(
        cls, resource: str, data: dict[str, Any], *, defaults: bool = True
    ) -> dict[str, Any]:
        """旧 API 字段 -> 物理表字段（仅 tariff 需要映射）。

        defaults=False 用于局部更新：不要把固定的 energy_type/currency 混进
        UPDATE 的 SET 列表，否则每次改价都顺手重写这两列。
        """
        if resource != "tariff":
            return data
        out: dict[str, Any] = {}
        if "name" in data:
            out["period_name"] = data["name"]
        if "price_cent" in data:
            out["unit_price"] = float(data["price_cent"]) / 100.0
        if "start_hour" in data:
            out["start_hhmm"] = cls._hhmm(data["start_hour"])
        if "end_hour" in data:
            out["end_hhmm"] = cls._hhmm(data["end_hour"])
        if "is_default" in data:
            out["is_active"] = 1
        if defaults:
            out.setdefault("energy_type", "electricity")
            out.setdefault("currency", "CNY")
        return out

    @classmethod
    def _to_api(cls, resource: str, row: dict[str, Any]) -> dict[str, Any]:
        """物理表行 -> 旧 API 字段（仅 tariff 需要映射）。"""
        if resource != "tariff":
            return row
        result: dict[str, Any] = dict(row)
        result["name"] = str(row.get("period_name") or "时段")
        result["price_cent"] = int(round(float(row.get("unit_price") or 0) * 100))
        start_text = str(row.get("start_hhmm") or "00:00")
        end_text = str(row.get("end_hhmm") or "00:00")
        # 旧契约用 start_hour=end_hour=None 表示「无区间 / 全天兜底」，
        # 不能回成 0/0——TariffIn 的校验器要求 start<end，会让更新操作 400。
        if start_text == end_text:
            result["start_hour"] = None
            result["end_hour"] = None
            result["is_default"] = 1
        else:
            for key, text in (("start_hour", start_text), ("end_hour", end_text)):
                try:
                    result[key] = int(text.split(":", 1)[0])
                except (TypeError, ValueError):
                    result[key] = 0
            result["is_default"] = 0
        return result

    # 外键前置校验表：字段 -> 被引用表。写入前显式查一次，错误码从 500 降到 400。
    FK_RULES: dict[str, dict[str, str]] = {
        "node": {"parent_id": "node"},
        "device": {"node_id": "node"},
        "point": {"device_id": "device"},
        "meter": {"node_id": "node", "category_id": "energy_category"},
        "meter_point": {"meter_id": "meter", "point_id": "point"},
    }

    # 删除实体时要一起清掉的历史数据（表, 关联列）：reading/hourly/daily 这些表
    # 都不带外键，删了实体不清理就会变成孤儿行；ID 复用后新实体直接继承旧读数。
    CLEANUP_RULES: dict[str, tuple[tuple[str, str], ...]] = {
        # 注意这里**不含 meter_point**：点位/表仍被关联时，直接删关联会让计量表
        # 静默失去读数点（表还在、数不再更新），比报错难发现得多。保持 409
        # 「请先解除关联」，让操作员显式决定。
        "point": (
            ("manual_reading", "point_id"),
            ("reading", "point_id"),
            ("reading_latest", "point_id"),
        ),
        # 删表可以连关联一起删：表没了，映射本身没有意义。
        # （反之删点位不行——那会让还活着的表失去数据源，所以保持 409。）
        "meter": (
            ("meter_point", "meter_id"),
            ("hourly", "meter_id"),
            ("daily", "meter_id"),
        ),
    }

    # 审计重点关注字段：改动这些会改变账单或采集行为
    SENSITIVE_FIELDS: frozenset[str] = frozenset({
        "scale", "offset_const", "byte_order", "data_type", "reg_count", "reg_offset",
        "min_val", "max_val", "purpose", "is_counted", "is_enabled", "category_id",
        "meter_id", "point_id", "role", "host", "port", "protocol", "poll_interval",
        "price_cent", "start_hour", "end_hour", "is_default", "node_id", "device_id",
        "parent_id",
        # 停机阈值直接决定「哪天算已结算」，改它必须连新旧值一起留痕，
        # 否则事后只能看到「shutdown_power_w 变了」，查不出改成多少。
        "shutdown_power_w",
        # 量程决定翻转修正是否生效：改错会让某小时电量翻倍或归零，同样要留痕。
        "max_reading_kwh",
    })
    AUDIT_MAX_FIELDS: int = 12

    @classmethod
    def _audit(cls, action: str, resource: str, item_id: int, detail: str) -> None:
        """配置变更审计：谁在什么时候把哪个字段改成了什么（P2-2）。

        旧实现只有采集任务重载会写 COLLECTOR_RELOAD，改 scale / 改表计用途
        这类直接影响账单的操作完全无痕，事后对不上账无法追溯。
        """
        db.log_event(
            "warn" if resource in ("meter", "point", "tariff") else "info",
            "user", "CONFIG_CHANGE",
            f"{action} {resource} id={item_id} {detail}".strip(),
            int(item_id),
        )

    @classmethod
    def _diff_text(cls, before: dict[str, Any], after: dict[str, Any]) -> str:
        """把变更压成「字段 旧值→新值」，敏感字段全部列出，其余只给字段名。

        遍历两侧键的并集：只遍历 after 时，payload 里被去掉的字段（旧值→缺失）
        永远不出现，而删除操作传的就是空 after，于是恒返回「（无字段变化）」。
        """
        parts: list[str] = []
        for key in sorted(set(before.keys()) | set(after.keys())):
            if key in ("id", "rowid"):
                continue
            old_value: Any = before.get(key)
            new_value: Any = after.get(key)
            if old_value == new_value:
                continue
            if len(parts) < cls.AUDIT_MAX_FIELDS:
                if key in cls.SENSITIVE_FIELDS:
                    parts.append(f"{key}: {old_value!r}→{new_value!r}")
                else:
                    parts.append(f"{key}*")
        if not parts:
            return "（无字段变化）"
        text: str = "，".join(parts)
        return text if len(text) <= 600 else text[:600] + "…"

    @classmethod
    def _snapshot_text(cls, record: dict[str, Any]) -> str:
        """删除时的审计快照：连值一起留痕，而不是只说「字段变没了」。

        删掉一台设备后，审计里只剩「同时清理 reading 1200 行」这类痕迹，
        查不出删的是哪台（name/host/port）、哪块表（量程多少）。事后追责与
        误删恢复都靠这一行，所以这里逐个字段留值。
        """
        parts: list[str] = []
        for key in sorted(record.keys()):
            if key in ("id", "rowid"):
                continue
            value: Any = record[key]
            if value is None or value == "":
                continue
            parts.append(f"{key}={value!r}")
            if len(parts) >= cls.AUDIT_MAX_FIELDS:
                break
        text: str = "，".join(parts)
        return text if len(text) <= 600 else text[:600] + "…"

    @classmethod
    def _check_refs(cls, resource: str, data: dict[str, Any]) -> None:
        """校验被引用记录是否存在；不存在抛 ValueError（映射为 400）。"""
        for field, table in cls.FK_RULES.get(resource, {}).items():
            if field not in data:
                continue
            value: Any = data.get(field)
            if value is None:
                continue
            if db.query_one(f"SELECT 1 FROM {table} WHERE id=?", (int(value),)) is None:
                raise ValueError(f"{field} 指向的 {table} id={value} 不存在")

    @staticmethod
    def _check_resource(resource: str) -> None:
        if resource not in RESOURCES:
            raise ValueError(
                f"不支持的资源: {resource}，可选 {', '.join(sorted(RESOURCES))}"
            )

    @staticmethod
    def _id_col(resource: str) -> str:
        # meter_point 为复合主键表，用隐式 rowid 作为对外 id
        return "rowid" if resource == "meter_point" else "id"

    @staticmethod
    def _cols(resource: str) -> str:
        return "rowid AS id, meter_id, point_id, role" if resource == "meter_point" else "*"

    @staticmethod
    def _order(resource: str) -> str:
        if resource == "meter_point":
            return " ORDER BY meter_id, point_id, role"
        return " ORDER BY id"

    def list(self, resource: str) -> list[dict[str, Any]]:
        """列出某资源的全部记录。"""
        self._check_resource(resource)
        table = self._table(resource)
        rows = db.query(f"SELECT {self._cols(resource)} FROM {table}{self._order(resource)}")
        return [self._to_api(resource, dict(row)) for row in rows]

    def get(self, resource: str, item_id: int) -> dict[str, Any]:
        """按 id 读取单条记录。"""
        self._check_resource(resource)
        table = self._table(resource)
        row = db.query_one(
            f"SELECT {self._cols(resource)} FROM {table} WHERE {self._id_col(resource)}=?",
            (int(item_id),),
        )
        if row is None:
            raise LookupError(f"{resource} id={item_id} 不存在")
        return self._to_api(resource, dict(row))

    def create(self, resource: str, body: dict[str, Any]) -> dict[str, Any]:
        """新增记录；point 保存时执行硬性校验，写入前校验外键存在性。"""
        self._check_resource(resource)
        data: dict[str, Any] = MODEL_MAP[resource](**body).model_dump()
        if resource == "point":
            validate_point(data)
        if resource == "meter":
            self._check_meter_category(data.get("category_id"))
        self._check_refs(resource, data)
        data = self._to_storage(resource, data)
        columns: list[str] = list(data.keys())
        placeholders: str = ", ".join("?" for _ in columns)
        table = self._table(resource)
        sql: str = (
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
        )
        new_id: int = db.execute(sql, tuple(data[column] for column in columns))
        if resource in ("device", "point"):
            collector.reload()  # 采集配置变更热生效
        created: dict[str, Any] = self.get(resource, new_id)
        self._audit("新增", resource, new_id, self._diff_text({}, created))
        return created

    @staticmethod
    def _check_meter_category(category_id: Any) -> None:
        """计量表只能挂电（kWh）分类。

        聚合按毫度换算、电价按分/kWh 计、报表列头写死 kWh——把水表挂到
        「水 m3」分类下，读数会被当成 kWh 并按电价算钱，比不支持更糟。
        """
        if category_id is None:
            return
        row: Any = db.query_one(
            "SELECT unit FROM energy_category WHERE id=?", (int(category_id),)
        )
        if row is not None and str(row["unit"]) != "kWh":
            raise ValueError(
                "当前版本仅支持电（kWh）计量，水/气分类暂不能挂表；"
                "如需多能源请先实现按分类的单位换算与计价口径"
            )

    def update(self, resource: str, item_id: int, body: dict[str, Any]) -> dict[str, Any]:
        """局部更新记录；point 校验时排除自身 id 的区间。"""
        self._check_resource(resource)
        old: dict[str, Any] = self.get(resource, item_id)
        merged: dict[str, Any] = dict(old)
        merged.update(body)
        data: dict[str, Any] = MODEL_MAP[resource](**merged).model_dump()
        if resource == "point":
            validate_point(merged, exclude_id=int(item_id))
        if resource == "meter":
            self._check_meter_category(merged.get("category_id"))

        fields: dict[str, Any] = {
            key: value for key, value in data.items() if key in body and key != "id"
        }
        self._check_refs(resource, fields)
        fields = self._to_storage(resource, fields, defaults=False)
        if fields:
            assignments: str = ", ".join(f"{key}=?" for key in fields)
            table = self._table(resource)
            db.execute(
                f"UPDATE {table} SET {assignments} WHERE {self._id_col(resource)}=?",
                (*fields.values(), int(item_id)),
            )
        if resource in ("device", "point"):
            collector.reload()
        updated: dict[str, Any] = self.get(resource, item_id)
        if fields:
            self._audit("修改", resource, item_id, self._diff_text(old, updated))
        return updated

    def _check_alert_refs(self, resource: str, item_id: int) -> None:
        """删除前预检**全部**外部引用：以 `fk_graph` 自动推导为准，`_REF_RULES` 提供人话元数据。

        为什么由 `fk_graph` 驱动（B1-4 单一事实源）：
        `_REF_RULES` 负责「界面怎么称呼这张表、取哪个标签列、跳哪个路由」；
        「到底有哪些表引用了当前实体」由 `fk_graph.fk_referrers()` 从 SQLite
        `PRAGMA foreign_key_list` 实时读取。若未来新增外键表而漏填 `_REF_RULES`，
        这里仍会自动拦截并报出表名/列名/条数，不会退化成无提示死锁。

        函数名沿用 v0.2.0（当时只查告警规则），避免改动调用点。
        只被告警规则挡住时，文案与 v0.2.0 逐字一致（现场与用例都依赖这句话）。
        """
        conn = db.get_conn()
        cleanup_pairs: set[tuple[str, str]] = set(self.CLEANUP_RULES.get(resource, ()))
        live_fks = fk_graph.fk_referrers(conn, resource, include_self=True)
        active_pairs: set[tuple[str, str]] = {
            (tbl, col)
            for tbl, col, on_del in live_fks
            if on_del not in ("CASCADE", "SET NULL") and (tbl, col) not in cleanup_pairs
        }
        registered: dict[tuple[str, str], RefRule] = {
            (r.table, r.column): r for r in _REF_RULES.get(resource, ())
        }
        # 先按 _REF_RULES 声明顺序检查（保持提示顺序稳定），再追加 PRAGMA 发现但未登记元数据的新外键
        rules_to_check: list[RefRule] = [
            r for r in _REF_RULES.get(resource, ()) if (r.table, r.column) in active_pairs
        ]
        for tbl, col in sorted(active_pairs - set(registered)):
            rules_to_check.append(RefRule(
                tbl, col, None, f"关联数据（{tbl}.{col}）",
                f"请先清理 {tbl} 表中 {col}={{id}} 的关联记录",
                "/config", 409,
            ))

        blockers: list[dict[str, Any]] = []
        key: int = int(item_id)
        for rule in rules_to_check:
            count_row = db.query_one(
                f"SELECT COUNT(*) AS c FROM {rule.table} WHERE {rule.column}=?", (key,)
            )
            count: int = int(count_row["c"]) if count_row is not None else 0
            if not count:
                continue
            names: list[str] = []
            if rule.label is not None:
                rows = db.query(
                    f"SELECT {rule.label} AS label FROM {rule.table} "
                    f"WHERE {rule.column}=? ORDER BY rowid LIMIT ?",
                    (key, _REF_NAME_LIMIT),
                )
                names = [str(row["label"]) for row in rows]
            purge_url: str | None = None
            if rule.table == "control_command_log":
                purge_url = f"/api/control/logs?{rule.column}={key}"
            elif rule.table == "qms_batch":
                purge_url = f"/api/qms/batches?{rule.column}={key}"
            blockers.append({
                "table": rule.table,
                "column": rule.column,
                "hint": rule.hint,
                "count": count,
                "names": names,
                "action": rule.action.format(id=key),
                "route": rule.route.format(id=key),
                "purge_url": purge_url,
                "status": rule.status,
            })
        if not blockers:
            return
        status: int = max(int(b["status"]) for b in blockers)
        if len(blockers) == 1 and blockers[0]["table"] == "alert_rule":
            only = blockers[0]
            head: str = "、".join(f"「{name}」" for name in only["names"])
            more: str = f" 等 {only['count']} 条" if only["count"] > len(only["names"]) else ""
            raise ReferenceBlocked(
                f"该记录仍被告警规则引用：{head}{more}；请先到「告警配置」删除或改绑这些规则",
                blockers, status,
            )
        parts: list[str] = []
        for item in blockers:
            listed: str = "、".join(f"「{name}」" for name in item["names"])
            more = f" 等 {item['count']} 条" if item["count"] > len(item["names"]) else ""
            detail: str = f"{listed}{more}" if listed else f"{item['count']} 条"
            parts.append(f"{item['hint']}：{detail}，{item['action']}")
        raise ReferenceBlocked("该记录仍被引用，处理完才能删除 —— " + "；".join(parts), blockers, status)

    @classmethod
    def validate_cleanup_rules(cls, conn: sqlite3.Connection) -> None:
        """校验 `CLEANUP_RULES` 的每一项都属于 `fk_graph.referrers()` 的真实子集。"""
        for resource, rules in cls.CLEANUP_RULES.items():
            valid: set[tuple[str, str]] = {
                (tbl, col) for tbl, col, _ in fk_graph.referrers(conn, resource, include_self=True)
            }
            unknown = [f"{tbl}.{col}" for tbl, col in rules if (tbl, col) not in valid]
            if unknown:
                raise AssertionError(
                    f"CLEANUP_RULES[{resource!r}] 含未知引用关系: {', '.join(unknown)}"
                )

    def delete(self, resource: str, item_id: int) -> bool:
        """删除记录，并在同事务内清掉挂在它名下的历史数据。

        reading / reading_latest / hourly / daily / manual_reading 都没有外键，
        删除实体时不会自动清理；配合「主键复用」就会出现新表一上线就带着
        旧表底码与旧日报（实测重建 point 后 reading_latest 立即返回旧值 42）。
        """
        self._check_resource(resource)
        old: dict[str, Any] = self.get(resource, item_id)  # 不存在则抛 LookupError -> 404
        self._check_alert_refs(resource, item_id)
        cleaned: dict[str, int] = {}
        with db.transaction() as conn:
            for table, column in self.CLEANUP_RULES.get(resource, ()):
                cursor = conn.execute(
                    f"DELETE FROM {table} WHERE {column}=?", (int(item_id),)
                )
                cleaned[table] = int(cursor.rowcount or 0)
            conn.execute(
                f"DELETE FROM {self._table(resource)} WHERE {self._id_col(resource)}=?",
                (int(item_id),),
            )
        if resource in ("device", "point"):
            collector.reload()
        detail: str = self._snapshot_text(old)
        if cleaned:
            detail += "；同时清理 " + "、".join(
                f"{table} {count} 行" for table, count in cleaned.items() if count
            )
        self._audit("删除", resource, item_id, detail)
        return True

    async def test_device(self, device_id: int) -> dict[str, Any]:
        """连接测试：有点位则实际读一次寄存器，无点位只验证链路可达。

        必须按 device.protocol 分派客户端（走 collector._client_for）：
        旧实现固定用 ModbusClient(host, port)，串口设备（host=COM3、port=4800 波特率）
        会被当成 TCP 去连 COM3:4800，报「nodename nor servname provided」，
        现场只会以为串口线坏了——而同一台设备的「点位试读」走的是正确分派，
        两处结果不一致最难排查。
        """
        row: Any = db.query_one("SELECT * FROM device WHERE id=?", (int(device_id),))
        if row is None:
            raise LookupError(f"device id={device_id} 不存在")
        device: dict[str, Any] = dict(row)
        timeout_ms: int = min(
            int(device.get("timeout_ms") or DEFAULT_TIMEOUT_MS), PROBE_TIMEOUT_MS
        )
        probe_device: dict[str, Any] = dict(device)
        probe_device["timeout_ms"] = timeout_ms
        probe_device["retry"] = 0

        # ---- QECS 2.0：S7 走独立握手，不能进 _client_for ----
        # `_client_for` 是 Modbus 客户端工厂，S7 走到那里会抛「不支持的协议」，
        # 而那个报错看起来像「设备配错了协议」，实际只是分派没接上。
        # 返回值结构与下面的 Modbus 分支保持一致（device_id / ok / message /
        # raw_regs / elapsed_ms），前端不需要分辨两种协议。
        if str(device.get("protocol") or "").lower() == "siemens_s7":
            started_s7: float = time.monotonic()
            try:
                result: dict[str, Any] = await test_siemens_s7_connection(probe_device)
                db.execute(
                    "UPDATE device SET last_ok_at=?, last_error=NULL WHERE id=?",
                    (int(time.time()), int(device_id)),
                )
            except (S7Error, OSError, ValueError) as exc:
                db.execute(
                    "UPDATE device SET last_error=? WHERE id=?", (str(exc), int(device_id))
                )
                db.log_event("error", "api", "DEVICE_TEST_FAIL", str(exc), int(device_id))
                raise RuntimeError(f"设备连接测试失败: {exc}") from exc
            return {
                "device_id": int(device_id),
                "ok": True,
                "message": str(result.get("message") or "S7 握手成功"),
                # S7 没有「寄存器」这个概念，给空列表而不是伪造一个：
                # 伪造会让前端的「原始寄存器」表格显示一堆看不懂的数。
                "raw_regs": [],
                "elapsed_ms": int((time.monotonic() - started_s7) * 1000),
            }

        client = collector._client_for(probe_device)
        is_serial: bool = str(device.get("protocol") or "").lower() == "modbus_rtu_serial"
        started: float = time.monotonic()
        try:
            point_row: Any = db.query_one(
                "SELECT * FROM point WHERE device_id=? AND is_enabled=1 ORDER BY id LIMIT 1",
                (int(device_id),),
            )
            if point_row is None:
                await client.connect()  # 无点位：只验证链路可达
                registers: list[int] = []
                link: str = "串口已打开" if is_serial else "TCP 连接成功"
                message: str = f"{link}（该设备未配置点位，未读取寄存器）"
            else:
                point: dict[str, Any] = dict(point_row)
                registers = await client.read_registers(
                    int(point["slave_id"]), int(point["func_code"]),
                    int(point["reg_offset"]), int(point["reg_count"]),
                )
                message = f"读取成功，返回 {len(registers)} 个寄存器"
            db.execute(
                "UPDATE device SET last_ok_at=?, last_error=NULL WHERE id=?",
                (int(time.time()), int(device_id)),
            )
        except (ModbusError, OSError, ValueError) as exc:
            db.execute(
                "UPDATE device SET last_error=? WHERE id=?", (str(exc), int(device_id))
            )
            db.log_event("error", "api", "DEVICE_TEST_FAIL", str(exc), int(device_id))
            raise RuntimeError(f"设备连接测试失败: {exc}") from exc
        finally:
            await client.close()

        return {
            "device_id": int(device_id),
            "ok": True,
            "message": message,
            "raw_regs": registers,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }


config_service: ConfigService = ConfigService()


def _err_text(exc: Exception) -> str:
    """Pydantic 错误只取首条简明信息，避免把模型内部细节暴露给前端。"""
    if isinstance(exc, ValidationError):
        errors: list[dict[str, Any]] = exc.errors()
        if errors:
            return str(errors[0].get("msg", str(exc)))
    return str(exc)


def _fail_internal(code: str, exc: Exception) -> JSONResponse:
    """内部错误统一对外话术：原文只进事件日志，不回显给调用方。"""
    db.log_event("error", "api", code, f"未预期的内部错误: {type(exc).__name__}: {exc}")
    return fail("服务器内部错误", 500)


def _conflict_text(exc: sqlite3.IntegrityError) -> tuple[str, str]:
    """把 sqlite3.IntegrityError 拆成 (事件码, 人话)。

    同一个异常类覆盖两种完全不同的现场问题：
      · UNIQUE  —— 重复关联（同一 meter 重复挂同一 point），操作员要的是「已存在」；
      · FOREIGN KEY —— 删除/改键被别的表引用，操作员要的是「先解除关联」。
    旧实现一律回「该记录仍被其它数据引用」，重复关联时人会被引到完全错误的方向。
    """
    text: str = str(exc).upper()
    if "UNIQUE" in text:
        return "DUPLICATE_CONFLICT", "该关联已存在，请勿重复添加"
    if "FOREIGN KEY" in text:
        # 正常删除路径已由 _check_alert_refs 预检并给出具体引用方；走到这里说明是
        # 预检没覆盖到的竞态或新外键。旧文案「常见于告警规则、表-点位关联」会把人
        # 指错方向（评审报告 P0-1），所以只说事实 + 去哪查原文。
        return (
            "FK_CONFLICT",
            "该记录仍被其它数据引用，请先处理引用它的数据后再操作（原始信息见事件日志 FK_CONFLICT）",
        )
    return "CONSTRAINT_CONFLICT", "数据约束冲突，请检查关联关系"


def _blocked(exc: ReferenceBlocked) -> JSONResponse:
    """删除被引用挡住：error 保持人话（老前端只读它），data 给结构化阻塞清单。"""
    return fail(str(exc), exc.status, {"code": "FK_CONFLICT", "blockers": exc.blockers})


def _run(action: Callable[[], Any]) -> Any:
    """同步动作统一错误映射。"""
    try:
        return ok(action())
    except LookupError as exc:
        return fail(str(exc), 404)
    except sqlite3.IntegrityError as exc:
        # 不把 SQLite 原文抛给前端，但保留事件码与原文方便运维定位
        code, text = _conflict_text(exc)
        db.log_event("warn", "api", code, f"约束冲突: {exc}")
        return fail(text, 409)
    except ReferenceBlocked as exc:
        return _blocked(exc)
    except (ValueError, TypeError, ValidationError) as exc:
        return fail(_err_text(exc), 400)
    except RuntimeError as exc:
        return fail(str(exc), 502)
    except Exception as exc:
        return _fail_internal("CONFIG_OP_FAIL", exc)


async def _arun(action: Callable[[], Coroutine[Any, Any, Any]]) -> Any:
    """异步动作统一错误映射。"""
    try:
        return ok(await action())
    except LookupError as exc:
        return fail(str(exc), 404)
    except sqlite3.IntegrityError as exc:
        code, text = _conflict_text(exc)
        db.log_event("warn", "api", code, f"约束冲突: {exc}")
        return fail(text, 409)
    except ReferenceBlocked as exc:
        return _blocked(exc)
    except (ValueError, TypeError, ValidationError) as exc:
        return fail(_err_text(exc), 400)
    except RuntimeError as exc:
        return fail(str(exc), 502)
    except Exception as exc:
        return _fail_internal("CONFIG_OP_FAIL", exc)


@router.get("/config/retention")
def get_retention() -> Any:
    """GET /api/config/retention：当前生效的保留策略（表为空时回落到默认值）。

    注意注册顺序：本路由与下面的 `PUT /config/retention` 必须写在
    `GET /config/{resource}` **之前**，否则会被它当成 resource="retention" 吃掉。
    """

    def action() -> dict[str, Any]:
        reading_days, event_log_max_rows = load_retention()
        return {
            "reading_days": reading_days,
            "event_log_max_rows": event_log_max_rows,
            "defaults": {
                "reading_days": RETENTION_DAYS,
                "event_log_max_rows": EVENT_LOG_MAX_ROWS,
            },
            "bounds": {
                "reading_days_min": RETENTION_DAYS_MIN,
                "reading_days_max": RETENTION_DAYS_MAX,
                "event_log_max_rows_min": RETENTION_EVENT_ROWS_MIN,
                "event_log_max_rows_max": RETENTION_EVENT_ROWS_MAX,
            },
        }

    return _run(action)


@router.put("/config/retention")
def update_retention(body: RetentionIn) -> Any:
    """PUT /api/config/retention：修改保留策略（越界值夹到合法区间，不报 400）。

    不走 `ConfigService` 通用 CRUD：单行表用通用 CRUD 会暴露「新增第二条」这种
    无意义操作，`RESOURCES` 与 `SENSITIVE_FIELDS` 也会被污染。
    """

    def action() -> dict[str, Any]:
        reading_days, event_log_max_rows = save_retention(
            body.reading_days, body.event_log_max_rows
        )
        return {"reading_days": reading_days, "event_log_max_rows": event_log_max_rows}

    return _run(action)


@router.get("/config/{resource}")
def list_config(resource: str) -> Any:
    """GET /api/config/{resource}：资源列表。"""
    return _run(lambda: config_service.list(resource))


@router.get("/config/{resource}/{item_id}")
def get_config(resource: str, item_id: int) -> Any:
    """GET /api/config/{resource}/{id}：单条详情。"""
    return _run(lambda: config_service.get(resource, item_id))


@router.post("/config/{resource}")
def create_config(resource: str, body: dict[str, Any]) -> Any:
    """POST /api/config/{resource}：新增（point 自动校验）。"""
    return _run(lambda: config_service.create(resource, body))


@router.put("/config/{resource}/{item_id}")
def update_config(
    resource: str, item_id: int, body: dict[str, Any]
) -> Any:
    """PUT /api/config/{resource}/{id}：更新（point 校验 + 热生效）。"""
    return _run(lambda: config_service.update(resource, item_id, body))


@router.delete("/config/{resource}/{item_id}")
def delete_config(resource: str, item_id: int) -> Any:
    """DELETE /api/config/{resource}/{id}：删除。"""
    return _run(lambda: config_service.delete(resource, item_id))


@router.post("/point/{item_id}/read")
async def read_point(item_id: int) -> Any:
    """POST /api/point/{id}/read：试读原始寄存器与解析值。"""
    return await _arun(lambda: collector.probe_point(item_id))


@router.post("/device/{item_id}/test")
async def test_device(item_id: int) -> Any:
    """POST /api/device/{id}/test：设备连接测试。"""
    return await _arun(lambda: config_service.test_device(item_id))


@router.post("/collector/reload")
def reload_collector() -> Any:
    """POST /api/collector/reload：采集配置热生效。"""
    def action() -> bool:
        collector.reload()
        return True

    return _run(action)


@router.get("/events")
def list_events(
    level: str | None = None,
    source: str | None = None,
    since: int | None = None,
    limit: int = 100,
) -> Any:
    """GET /api/events：事件日志（level/source/since/limit 过滤）。"""
    def action() -> list[dict[str, Any]]:
        conditions: list[str] = []
        params: list[Any] = []
        if level:
            conditions.append("level=?")
            params.append(level)
        if source:
            conditions.append("source=?")
            params.append(source)
        if since is not None:
            conditions.append("ts>=?")
            params.append(int(since))
        sql: str = "SELECT * FROM event_log"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY ts DESC, id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        return [dict(row) for row in db.query(sql, tuple(params))]

    return _run(action)
