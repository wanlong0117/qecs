"""告警配置 API：规则 CRUD / 状态查询 / 通道测试（v0.2.0 批次 2）。

鉴权：全部走会话登录（`require_auth`）。只读 Token 能 GET 规则与状态（大屏要显示红点），
但 POST/PUT/DELETE 已经被中间件 `auth.token_guard` 先一步判成 405——只读凭据不该能改
告警配置（改错了现场就不报警了，比看不到还危险）。

响应格式与 api_config 一致：成功 `{"ok":true,"data":...}`；失败
`{"ok":false,"error":"人话"}` + 状态码（404 不存在 / 400 参数非法 / 409 重复规则）。

**规则维度组合的校验统一在 `schemas.validate_alert_rule`**：新建与更新（合并后）都走它，
否则两条路径迟早分叉成「建的时候拦住了、改的时候能改成非法组合」。
"""
from __future__ import annotations

from datetime import datetime, timezone
import sqlite3
import time
from typing import Any, Callable

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel, ConfigDict

import db
import settings as _settings
from alert import (
    RULE_TYPE_LABELS,
    STATE_FIRING,
    STATE_RESOLVED,
    AlertMessage,
    alert_engine,
)
from auth import require_auth, require_level
from schemas import AlertRuleIn, fail, ok, validate_alert_rule

router = APIRouter(prefix="/api/alert", tags=["alert"], dependencies=[Depends(require_auth)])

# 可写列（更新语句按这个顺序拼，避免把 id/created_at 写进去）
_RULE_COLUMNS: tuple[str, ...] = (
    "rule_type", "name", "device_id", "meter_id", "point_id", "severity",
    "threshold_sec", "fail_count", "window_sec", "min_occurrences",
    "suppress_sec", "notify_recovery", "is_enabled", "remark",
)

_SELECT_RULE: str = (
    "SELECT r.*, d.name AS device_name, m.name AS meter_name, p.name AS point_name "
    "FROM alert_rule r "
    "LEFT JOIN device d ON d.id=r.device_id "
    "LEFT JOIN meter m ON m.id=r.meter_id "
    "LEFT JOIN point p ON p.id=r.point_id "
)


def _target_name(row: dict[str, Any]) -> str:
    """规则的展示目标：给前端直接显示，不必自己再联表猜。"""
    for key in ("device_name", "meter_name", "point_name"):
        if row.get(key):
            return str(row[key])
    rule_type: str = str(row.get("rule_type") or "")
    if rule_type == "settle_missing":
        return "全部计量表"
    if rule_type == "power_anomaly":
        return "全部功率点位"
    return "全部设备"


def _decorate(row: dict[str, Any]) -> dict[str, Any]:
    """补上 target_name 与人类可读类型（列表页少一次前端映射）。"""
    item: dict[str, Any] = dict(row)
    item["target_name"] = _target_name(item)
    item["rule_type_label"] = RULE_TYPE_LABELS.get(str(item.get("rule_type")), "")
    return item


def _run(action: Callable[[], Any]) -> Any:
    """同步动作统一错误映射（与 api_config._run 同一套约定）。"""
    try:
        return ok(action())
    except LookupError as exc:
        return fail(str(exc), 404)
    except sqlite3.IntegrityError as exc:
        text: str = str(exc).upper()
        if "UNIQUE" in text:
            db.log_event("warn", "api", "DUPLICATE_CONFLICT", f"告警规则重复: {exc}")
            return fail("已存在同类型、同目标的告警规则，请直接修改那一条", 409)
        db.log_event("warn", "api", "FK_CONFLICT", f"告警规则外键冲突: {exc}")
        return fail("规则引用的设备/表/点位不存在，请刷新后重选", 409)
    except (ValueError, TypeError) as exc:
        return fail(str(exc), 400)
    except Exception as exc:  # noqa: BLE001
        db.log_event("error", "api", "ALERT_OP_FAIL", f"未预期的内部错误: {type(exc).__name__}: {exc}")
        return fail("服务器内部错误", 500)


def _load(rule_id: int) -> dict[str, Any]:
    """取一条规则（不存在抛 LookupError → 404）。"""
    row = db.query_one(_SELECT_RULE + "WHERE r.id=?", (int(rule_id),))
    if row is None:
        raise LookupError(f"告警规则 id={rule_id} 不存在")
    return dict(row)


# 「配了但永远不命中」是本项目最难查的一类故障：界面一切正常、规则也确实建成了，
# 只是现场从来没把任何点位标成 role=power。这里只提示、不阻断——因为点位可以在
# 建规则之后再补，挡掉创建反而逼着现场先去改别的表。
# 前半句是给现场看结论，括号里那句是给出路：只说「不会命中」会让人不知道该改哪里。
_POWER_ROLE_WARNING: str = (
    "当前没有 role=power 的点位，该规则不会命中任何数据"
    "（请先在计量点里把功率点关联到计量表并标记 role=power）"
)


def _has_power_role_point() -> bool:
    """是否存在「启用中、且被标成 role=power」的点位（与评估器的 SQL 口径一致）。

    必须与 `_eval_power_anomaly` 完全对齐（JOIN meter_point role='power'
    AND p.is_enabled=1）：口径差一点，提示就会在「其实能命中」时跳出来，
    现场下次就不信这个提示了。
    """
    row = db.query_one(
        "SELECT COUNT(*) AS c FROM point p "
        "JOIN meter_point mp ON mp.point_id=p.id AND mp.role='power' "
        "WHERE p.is_enabled=1"
    )
    return int((dict(row).get("c") if row is not None else 0) or 0) > 0


def _attach_warning(item: dict[str, Any]) -> dict[str, Any]:
    """给保存后的规则补一个 `warning`（没有就整个字段不出现，前端按「有没有」判断）。"""
    if str(item.get("rule_type") or "") == "power_anomaly" and not _has_power_role_point():
        item["warning"] = _POWER_ROLE_WARNING
    return item


def _has_enabled_power_anomaly_rule() -> bool:
    """库里是否存在**启用中**的 `power_anomaly` 规则（列表横幅的与条件）。

    为什么列表横幅要多这一个条件：新装环境一条告警规则都没有，进去就弹
    「你的功率规则不会命中」是纯噪声——**第一次见就学会忽略横幅的人，
    第二次真的需要时也不会看**。逐条保存时的提示不需要它（那时规则刚存在）。
    """
    row = db.query_one(
        "SELECT COUNT(*) AS c FROM alert_rule WHERE rule_type='power_anomaly' AND is_enabled=1"
    )
    return int((dict(row).get("c") if row is not None else 0) or 0) > 0


def _warnings() -> list[str]:
    """列表页顶层的提示数组。**永远返回 list**（无提示时是 `[]`，不省略键）。

    为什么统一成数组而不是「有没有 `warning` 键」：前端判据只能有一套。
    两套判据（`length` 与 `key in data`）迟早分叉，而分叉的表现是「某类提示
    永远不显示」，且只在特定数据组合下才复现。
    """
    messages: list[str] = []
    if _has_enabled_power_anomaly_rule() and not _has_power_role_point():
        messages.append(_POWER_ROLE_WARNING)
    return messages


def _audit(action: str, rule: dict[str, Any]) -> None:
    """审计：规则变更必须留痕（「昨天谁把断线告警关了」是真实场景）。"""
    db.log_event(
        "info", "api", "CONFIG_CHANGE",
        f"{action}告警规则：{rule.get('name')}"
        f"（{rule.get('rule_type')} / 目标 {_target_name(rule)}）",
        int(rule.get("id") or 0) or None,
    )


@router.get("/rules")
def list_rules() -> Any:
    """GET /api/alert/rules：规则列表（含 target_name，前端不必再联表）。

    `data` 是 `{items: [...], warnings: [...]}`：`items` 与以前一字不差，
    `warnings` 是列表级提示（当前只有「启用中的功率规则一条都不会命中」）。
    放在顶层而不是逐行重复，是因为同一条信息出现在 N 行规则上是噪声，
    而前端渲染方式一样（顶部 banner），第三方读 API 也能自解释。
    """

    def action() -> dict[str, Any]:
        rows = db.query(_SELECT_RULE + "ORDER BY r.id")
        return {
            "items": [_decorate(dict(row)) for row in rows],
            "warnings": _warnings(),
        }

    return _run(action)


@router.post("/rules")
def create_rule(body: AlertRuleIn) -> Any:
    """POST /api/alert/rules：新建规则。

    不自动创建任何默认规则：升级后不会突然开始报警，规则由现场自己在配置页建。
    """

    def action() -> dict[str, Any]:
        rule: dict[str, Any] = body.normalized()
        now: int = int(time.time())
        columns: str = ", ".join(_RULE_COLUMNS)
        placeholders: str = ", ".join("?" for _ in _RULE_COLUMNS)
        cursor = db.execute(
            f"INSERT INTO alert_rule ({columns}, created_at, updated_at) "
            f"VALUES ({placeholders}, ?, ?)",
            tuple(rule[column] for column in _RULE_COLUMNS) + (now, now),
        )
        # 单条与列表用同一套补全（target_name / rule_type_label）：前端不必为
        # 「新建后直接渲染」和「列表刷新」写两套取值逻辑。
        created: dict[str, Any] = _decorate(_load(int(cursor)))
        _audit("新增", created)
        return _attach_warning(created)

    return _run(action)


@router.put("/rules/{rule_id}")
def update_rule(rule_id: int, body: AlertRuleIn) -> Any:
    """PUT /api/alert/rules/{id}：更新（合并后整体校验，支持只传要改的字段）。

    禁用规则时把它的 `firing` 状态一次性置 `resolved`：规则没了就不再谈「恢复」，
    留着 firing 只会让看板永远亮一个红点、谁也不知道该修什么。
    """

    def action() -> dict[str, Any]:
        existing: dict[str, Any] = _load(int(rule_id))
        changes: dict[str, Any] = body.model_dump(exclude_unset=True)
        rule: dict[str, Any] = _merge(existing, changes)
        assignments: str = ", ".join(f"{column}=?" for column in _RULE_COLUMNS)
        db.execute(
            f"UPDATE alert_rule SET {assignments}, updated_at=? WHERE id=?",
            tuple(rule[column] for column in _RULE_COLUMNS) + (int(time.time()), int(rule_id)),
        )
        if int(existing.get("is_enabled") or 0) and not int(rule["is_enabled"]):
            closed: int = alert_engine.resolve_rule(int(rule_id))
            if closed:
                db.log_event(
                    "info", "api", "ALERT_RULE_DISABLED",
                    f"规则「{rule['name']}」已禁用，{closed} 条进行中的状态置为已恢复（不发送恢复通知）",
                    int(rule_id),
                )
        updated: dict[str, Any] = _decorate(_load(int(rule_id)))
        _audit("更新", updated)
        # 更新也要提示：现场完全可能先把规则建好、过两天才去配 role=power 点位；
        # 只在创建时提示，这条规则从此就没人再提醒了。
        return _attach_warning(updated)

    return _run(action)


def _merge(existing: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    """把补丁合并进现有规则并整体校验（空值可用来清空目标维度）。"""
    merged: dict[str, Any] = dict(existing)
    for key, value in changes.items():
        merged[key] = value
    return validate_alert_rule(merged)


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int) -> Any:
    """DELETE /api/alert/rules/{id}：删除规则（`alert_state` 由 FK CASCADE 一起清）。

    不发恢复通知：规则删了就没有「恢复」这回事了，发一条「已恢复」只会让人以为
    故障自己好了——而实际上再也收不到那条规则的通知了。
    """

    def action() -> dict[str, Any]:
        rule: dict[str, Any] = _load(int(rule_id))
        db.execute("DELETE FROM alert_rule WHERE id=?", (int(rule_id),))
        _audit("删除", rule)
        return {"id": int(rule_id), "deleted": True}

    return _run(action)


@router.post("/rules/{rule_id}/reset")
def reset_rule(rule_id: int) -> Any:
    """POST /api/alert/rules/{id}/reset：手动把状态归零（现场修好故障后不想等下一 tick）。"""

    def action() -> dict[str, Any]:
        rule: dict[str, Any] = _load(int(rule_id))
        changed: int = alert_engine.reset_rule(int(rule_id))
        db.log_event(
            "info", "api", "ALERT_RULE_RESET",
            f"手动归零规则「{rule.get('name')}」的 {changed} 条状态", int(rule_id),
        )
        return {"id": int(rule_id), "reset": changed}

    return _run(action)


@router.get("/state")
def list_state() -> Any:
    """GET /api/alert/state：进行中（firing）与刚恢复（resolved）的状态。

    只返回 firing/resolved：`normal` 行是「历史上响过、现在正常」，数量随设备数增长，
    全返回会让看板每次轮询多拉几百行无用数据。`normal` 的清理在保留策略里做。
    """

    def action() -> dict[str, Any]:
        rows = db.query(
            "SELECT s.*, r.name AS rule_name, r.rule_type AS rule_type, r.severity AS severity "
            "FROM alert_state s JOIN alert_rule r ON r.id=s.rule_id "
            "WHERE s.state IN (?, ?) ORDER BY s.updated_at DESC LIMIT ?",
            (STATE_FIRING, STATE_RESOLVED, int(_settings.ALERT_STATE_HISTORY_ROWS)),
        )
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item.setdefault("ack_status", "UNACK")
            item.setdefault("ack_by", "")
            item.setdefault("ack_at", "")
            item.setdefault("ack_note", "")
            items.append(item)
        return {
            "items": items,
            "firing": sum(1 for item in items if item.get("state") == STATE_FIRING),
            "resolved": sum(1 for item in items if item.get("state") == STATE_RESOLVED),
            "channel": alert_engine.notifier.snapshot(),
            # 引擎健康度：看板批次 4 靠它显示「告警引擎还活着吗」。
            # `last_evaluated_at` 是时间戳不是次数；`queued` 长期等于队列上限说明
            # 通道发不出去（此时 dropped 也会涨）。
            "engine": {
                "last_evaluated_at": alert_engine.last_evaluated_at,
                "queued": alert_engine.queue.qsize(),
                "dropped": alert_engine.dropped,
            },
        }

    return _run(action)


@router.post("/test")
async def send_test() -> Any:
    """POST /api/alert/test：真发一条测试消息，返回耗时与错误原因。

    未配置通道时回 400 + 明确提示（而不是 500）：现场最常见的问题就是「忘了配
    EMS_ALERT_WEBHOOK」，回 500 会让人以为是程序坏了，去翻日志找 bug。

    **响应体里绝不出现完整 URL**：URL 带 `key=` / `access_token=`，日志与响应都可能
    被截图发到群里，等于把机器人凭据发出去。
    """
    notifier = alert_engine.notifier
    if not notifier.configured:
        return fail(
            "未配置告警通道：请先设置环境变量 EMS_ALERT_WEBHOOK（企微/钉钉机器人地址）"
            "与 EMS_ALERT_CHANNEL，重启服务后再测试",
            400,
        )
    message = AlertMessage(
        rule_id=0,
        rule_type="test",
        target_key="test",
        severity="info",
        title="告警通道测试",
        detail="这是一条来自 energy_ems 的通道测试消息，收到即表示配置正确。",
        value="",
        fired_at=int(time.time()),
    )
    started: float = time.monotonic()
    delivered: bool = await notifier.deliver(message)
    elapsed_ms: int = int((time.monotonic() - started) * 1000)
    body: dict[str, Any] = {
        "channel": notifier.template.name,
        "configured": True,
        "elapsed_ms": elapsed_ms,
        "delivered": delivered,
    }
    if not delivered:
        body["error"] = notifier.last_error or "通道未接受消息（详见 event_log）"
        return ok(body)
    db.log_event("info", "api", "ALERT_CHANNEL_TEST", f"告警通道测试成功（{notifier.template.name}）")
    return ok(body)


class AlertAckIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    state_id: int | None = None
    rule_id: int | None = None
    target_key: str | None = None
    ack_note: str = ""
    note: str = ""


class AlertAckAllIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ack_note: str = ""
    note: str = ""


@router.post("/ack")
def ack_alert(
    body: AlertAckIn,
    session_info: dict[str, Any] = Depends(require_level(1)),
) -> Any:
    """POST /api/alert/ack：确认单条告警（需 L1 及以上），支持 state_id 或 rule_id+target_key。"""

    def action() -> dict[str, Any]:
        if body.state_id is not None:
            row = db.query_one("SELECT * FROM alert_state WHERE id=?", (int(body.state_id),))
        elif body.rule_id is not None and body.target_key is not None:
            row = db.query_one(
                "SELECT * FROM alert_state WHERE rule_id=? AND target_key=?",
                (int(body.rule_id), str(body.target_key)),
            )
        else:
            raise ValueError("请提供 state_id 或 rule_id 与 target_key")
        if row is None:
            raise LookupError("告警状态记录不存在")

        sid: int = int(row["id"])
        ack_by: str = str(session_info.get("username") or "admin")
        ack_at: str = datetime.now(timezone.utc).isoformat(timespec="seconds")
        ack_note: str = (body.ack_note or body.note or "").strip()
        now: int = int(time.time())
        db.execute(
            "UPDATE alert_state SET ack_status='ACK', ack_by=?, ack_at=?, ack_note=?, updated_at=? "
            "WHERE id=?",
            (ack_by, ack_at, ack_note, now, sid),
        )
        db.log_event(
            "info", "api", "ALERT_ACK",
            f"用户 {ack_by} 确认告警 state_id={sid}（rule={row['rule_id']}, target={row['target_key']}）"
            + (f"：{ack_note}" if ack_note else ""),
            ref_id=sid,
        )
        updated = db.query_one("SELECT * FROM alert_state WHERE id=?", (sid,))
        return dict(updated) if updated is not None else {}

    return _run(action)


@router.post("/ack-all")
def ack_all_alerts(
    body: AlertAckAllIn | None = Body(default=None),
    session_info: dict[str, Any] = Depends(require_level(1)),
) -> Any:
    """POST /api/alert/ack-all：一键确认所有 firing 且 UNACK 的告警（需 L1 及以上）。"""

    def action() -> dict[str, Any]:
        ack_by: str = str(session_info.get("username") or "admin")
        ack_at: str = datetime.now(timezone.utc).isoformat(timespec="seconds")
        ack_note: str = ((body.ack_note or body.note) if body else "").strip()
        now: int = int(time.time())
        with db.transaction() as conn:
            cur = conn.execute(
                "UPDATE alert_state SET ack_status='ACK', ack_by=?, ack_at=?, ack_note=?, updated_at=? "
                "WHERE state=? AND ack_status='UNACK'",
                (ack_by, ack_at, ack_note, now, STATE_FIRING),
            )
            acked: int = int(cur.rowcount)
        db.log_event(
            "info", "api", "ALERT_ACK_ALL",
            f"用户 {ack_by} 一键确认 {acked} 条进行中告警"
            + (f"：{ack_note}" if ack_note else ""),
        )
        return {"acked": acked, "ack_by": ack_by, "ack_at": ack_at}

    return _run(action)


__all__ = ["router"]
