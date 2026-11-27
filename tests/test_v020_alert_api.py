"""v0.2.0 批次 2 · 告警配置 API（规则 CRUD / 状态查询 / 通道测试）。

重点不是「接口能通」，而是现场最容易踩的几条：

  1. **维度组合校验**：`settle_missing` 挂 `device_id` 会「建成功但永远不命中」，
     现场看到的是「规则建好了却不报警」——必须在保存时挡掉（400）。
  2. **重复规则**：靠 `uq_alert_rule_target` 表达式唯一索引（不是 UNIQUE 约束，
     SQLite 把 NULL 视为互不相等，全局规则会因此能重复插入）→ 409。
  3. **删设备时要说清为什么**：`alert_rule` 的外键会让删除失败，文案必须给出
     **具体规则名**，否则现场会去 `meter_point` 里翻，永远找不到。
  4. **未配置通道时 `/test` 回 400 而不是 500**，且响应体里**不出现完整 URL**
     （URL 带 key=，响应会被截图发群）。
"""
from __future__ import annotations

import time
import urllib.error
from typing import Any

import httpx
import pytest

import db
import main
from alert import AlertEngine, alert_engine
from helpers import create_device, create_meter, create_node, create_point, link_point, run

PASSWORD = "ems2026"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


async def _login(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/login", json={"password": PASSWORD})
    assert response.status_code == 200, response.text


def _rule_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"rule_type": "device_offline", "name": "网关断线", "severity": "error"}
    body.update(overrides)
    return body


async def _create_rule(client: httpx.AsyncClient, **overrides: Any) -> dict[str, Any]:
    response = await client.post("/api/alert/rules", json=_rule_body(**overrides))
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ok"] is True
    return payload["data"]


class _FakeResponse:
    def __init__(self, body: str) -> None:
        self._body: bytes = body.encode("utf-8")

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc_info: Any) -> bool:
        return False


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------
def test_rule_crud_roundtrip_is_audited(ready_db):
    """建 → 查 → 改 → 删，每一步都留 CONFIG_CHANGE 审计。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device_id: int = create_device(name="1#网关")

            created = await _create_rule(client, device_id=device_id)
            assert created["device_id"] == device_id
            assert created["target_name"] == "1#网关"
            assert created["rule_type_label"] == "设备断线"
            assert created["suppress_sec"] == 1800
            assert created["notify_recovery"] == 1 and created["is_enabled"] == 1

            listed = (await client.get("/api/alert/rules")).json()
            assert [item["id"] for item in listed["data"]["items"]] == [created["id"]]

            updated = (
                await client.put(
                    f"/api/alert/rules/{created['id']}",
                    json=_rule_body(device_id=device_id, severity="info", suppress_sec=60),
                )
            ).json()["data"]
            assert updated["severity"] == "info" and updated["suppress_sec"] == 60

            deleted = (await client.delete(f"/api/alert/rules/{created['id']}")).json()
            assert deleted["data"]["deleted"] is True
            assert (await client.get("/api/alert/rules")).json()["data"]["items"] == []

        codes: list[str] = [
            str(row["code"]) for row in db.query("SELECT code FROM event_log ORDER BY id")
        ]
        assert codes.count("CONFIG_CHANGE") >= 3, codes

    run(scenario())


def test_invalid_rule_type_is_rejected_with_400(ready_db):
    """未知 rule_type → 400（不是静默建成功、然后永远不命中）。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            response = await client.post(
                "/api/alert/rules", json={"rule_type": "nope", "name": "随便"}
            )
            assert response.status_code == 400, response.text
            assert "rule_type" in response.json()["error"]

    run(scenario())


def test_settle_missing_rejects_device_scope(ready_db):
    """`settle_missing` 带 device_id → 400（这条规则是全局的，挂了设备永远不命中）。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device_id: int = create_device()
            response = await client.post(
                "/api/alert/rules",
                json={"rule_type": "settle_missing", "name": "日结缺失", "device_id": device_id},
            )
            assert response.status_code == 400, response.text
            assert "settle_missing" in response.json()["error"]

    run(scenario())


def test_meter_scope_is_rejected_explicitly(ready_db):
    """按表（meter）维度当前不支持：明确报错，而不是「存了但不生效」。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            node_id: int = create_node()
            meter_id: int = create_meter(node_id)
            response = await client.post(
                "/api/alert/rules",
                json={"rule_type": "device_offline", "name": "x", "meter_id": meter_id},
            )
            assert response.status_code == 400 and "meter" in response.json()["error"]

    run(scenario())


def test_duplicate_rule_target_is_rejected_with_409(ready_db):
    """同一 (rule_type, 目标) 重复新建 → 409（靠表达式唯一索引，NULL 折叠为 0）。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device_id: int = create_device()
            await _create_rule(client, device_id=device_id)
            again = await client.post("/api/alert/rules", json=_rule_body(device_id=device_id))
            assert again.status_code == 409, again.text
            assert "已存在" in again.json()["error"]

    run(scenario())


def test_global_rule_cannot_be_duplicated_either(ready_db):
    """三列全 NULL 的全局规则也只能有一条——这是 UNIQUE 约束做不到的那一半。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            body = {"rule_type": "settle_missing", "name": "日结缺失"}
            assert (await client.post("/api/alert/rules", json=body)).status_code == 200
            second = await client.post("/api/alert/rules", json=body)
            assert second.status_code == 409, second.text

    run(scenario())


def test_update_rule_to_disabled_closes_firing_states(ready_db):
    """把规则改成禁用：状态被一次性置 resolved（不发恢复通知），看板红点随之消失。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            now: int = int(time.time())
            device_id: int = create_device()
            db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now - 7200, device_id))
            created = await _create_rule(client, device_id=device_id)
            AlertEngine(notifier=alert_engine.notifier).evaluate_once(now)
            assert db.query_one("SELECT state FROM alert_state")["state"] == "firing"

            response = await client.put(
                f"/api/alert/rules/{created['id']}",
                json=_rule_body(device_id=device_id, is_enabled=0),
            )
            assert response.status_code == 200, response.text
            assert db.query_one("SELECT state FROM alert_state")["state"] == "resolved"

    run(scenario())


def test_missing_rule_returns_404(ready_db):
    """对不存在的规则做 PUT/DELETE → 404（而不是 500 或静默成功）。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            assert (await client.put("/api/alert/rules/999", json=_rule_body())).status_code == 404
            assert (await client.delete("/api/alert/rules/999")).status_code == 404

    run(scenario())


# ---------------------------------------------------------------------------
# 状态查询
# ---------------------------------------------------------------------------
def test_state_endpoint_returns_only_firing_and_resolved(ready_db):
    """`normal` 行不进结果：数量随设备数增长，全返回会让看板每次轮询多拉几百行。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            now: int = int(time.time())
            bad: int = create_device(name="断线的")
            good: int = create_device(name="正常的")
            db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now - 7200, bad))
            db.execute("UPDATE device SET last_ok_at=? WHERE id=?", (now, good))
            rule_id: int = (await _create_rule(client, device_id=bad))["id"]
            AlertEngine(notifier=alert_engine.notifier).evaluate_once(now)
            db.execute(
                "INSERT INTO alert_state (rule_id, target_key, state, updated_at) VALUES (?,?,?,?)",
                (rule_id, f"device:{good}", "normal", now),
            )

            body = (await client.get("/api/alert/state")).json()["data"]
            states = {item["state"] for item in body["items"]}
            assert states == {"firing"}
            assert body["firing"] == 1 and body["resolved"] == 0
            assert body["channel"]["configured"] is False, "默认没配 webhook，前端据此提示"

    run(scenario())


def test_state_endpoint_exposes_engine_health(ready_db):
    """`engine` 块：看板要能区分「没告警」和「引擎死了」。

    `last_evaluated_at` 是**时间戳**——旧字段名 `evaluated` 让人以为是次数，
    改名就是为了这一眼不留歧义。如果这个时间停在 10 分钟前，说明评估循环卡死了，
    而看板上的告警状态会「看起来一切正常」，所以这是个廉价的心跳信号。
    """
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            body = (await client.get("/api/alert/state")).json()["data"]
            engine: dict[str, Any] = body["engine"]
            assert set(engine) == {"last_evaluated_at", "queued", "dropped"}
            assert engine["last_evaluated_at"] == alert_engine.last_evaluated_at
            assert isinstance(engine["queued"], int) and engine["queued"] >= 0

    run(scenario())


def test_state_items_carry_notify_fail_count(ready_db):
    """每条状态都要带 `notify_fail_count`：批次 4 看板显示「这条告警通知失败过几次」。

    这一列此前只在 INSERT 写 0、之后无人更新，看板拿到的是一个恒 0 的假绿灯。
    这里的断言分两步：先确认字段**在**返回体里（看板拿得到），再确认它跟着发送结果变
    （引擎侧的行为由 test_v020_alert_engine.py 真跑发送循环覆盖）。
    """
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device_id: int = create_device(name="断线的")
            rule_id: int = (await _create_rule(client, device_id=device_id))["id"]
            db.execute(
                "INSERT INTO alert_state (rule_id, target_key, state, notify_fail_count, updated_at)"
                " VALUES (?,?,?,?,?)",
                (rule_id, f"device:{device_id}", "firing", 3, int(time.time())),
            )
            body = (await client.get("/api/alert/state")).json()["data"]
            assert body["items"], "刚插了一条 firing，必须能查到"
            assert body["items"][0]["notify_fail_count"] == 3, body["items"][0]

    run(scenario())


def test_power_anomaly_warns_when_no_power_role_point_exists(ready_db):
    """没有 `role=power` 点位时建 `power_anomaly` 规则要提示「不会命中」。

    这类「建成功了、界面上一切正常、就是永远不报警」的问题最难查，
    所以不阻断创建（点位可以后补），但必须当场说一句。
    """
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            created = await _create_rule(client, rule_type="power_anomaly", name="功率越界")
            assert "warning" in created, created
            # 钉住给人看的那半句结论（不只是「有个 warning」）：现场据此判断该去配什么
            assert "role=power 的点位" in created["warning"], created["warning"]
            assert "不会命中" in created["warning"], created["warning"]

            # 补上一个 role=power 的点位后，再更新这条规则就不该再提示
            node_id: int = create_node("1#节点")
            device_id: int = create_device(name="1#电表")
            meter_id: int = create_meter(node_id, name="1#表")
            point_id: int = create_point(
                device_id, name="总有功功率", unit="kW", point_role="power"
            )
            link_point(meter_id, point_id, role="power")
            updated = (
                await client.put(
                    f"/api/alert/rules/{created['id']}",
                    json={"rule_type": "power_anomaly", "name": "功率越界"},
                )
            ).json()["data"]
            assert "warning" not in updated, updated

            # 这条提示只对 power_anomaly 成立：别的规则类型不能跟着挂上
            settle = await _create_rule(client, rule_type="settle_missing", name="日结缺失")
            assert "warning" not in settle, settle

    run(scenario())


# ---------------------------------------------------------------------------
# 通道测试
# ---------------------------------------------------------------------------
def test_test_endpoint_without_webhook_returns_400_with_hint(ready_db, monkeypatch):
    """未配置通道 → 400 + 明确提示怎么配（不是 500，否则现场会以为是程序坏了）。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            response = await client.post("/api/alert/test")
            assert response.status_code == 400, response.text
            error: str = response.json()["error"]
            assert "EMS_ALERT_WEBHOOK" in error

    monkeypatch.setattr(alert_engine, "notifier", AlertEngine().notifier)
    run(scenario())


def test_test_endpoint_sends_and_hides_url(ready_db, monkeypatch):
    """配了 webhook：真发一条测试消息，返回 elapsed_ms，响应体里**不含完整 URL**。"""
    calls: list[dict[str, Any]] = []

    def opener(request: Any, timeout: float | None = None) -> _FakeResponse:
        calls.append({"url": request.full_url, "data": request.data})
        return _FakeResponse('{"errcode":0,"errmsg":"ok"}')

    webhook = "http://127.0.0.1:9999/hook?key=SUPERSECRET"
    monkeypatch.setattr(
        alert_engine,
        "notifier",
        AlertEngine(notifier=None).notifier.__class__(
            alert_engine.notifier.template, webhook, retry_base_sec=0.0, opener=opener
        ),
    )

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            response = await client.post("/api/alert/test")
            assert response.status_code == 200, response.text
            data = response.json()["data"]
            assert data["delivered"] is True and data["channel"] == "wecom"
            assert data["elapsed_ms"] >= 0
            assert "SUPERSECRET" not in response.text, "响应体绝不能回显 webhook 凭据"
            assert webhook not in response.text

    run(scenario())
    assert len(calls) == 1
    assert "告警通道测试" in calls[0]["data"].decode("utf-8")


def test_test_endpoint_reports_channel_failure(ready_db, monkeypatch):
    """通道拒绝时回 ok=false 结构 + 错误原因（现场据此判断是网络还是配置）。"""
    def opener(request: Any, timeout: float | None = None) -> _FakeResponse:
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(
        alert_engine,
        "notifier",
        alert_engine.notifier.__class__(
            alert_engine.notifier.template,
            "http://127.0.0.1:9/hook",
            retry_max=1,
            retry_base_sec=0.0,
            opener=opener,
        ),
    )

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            data = (await client.post("/api/alert/test")).json()["data"]
            assert data["delivered"] is False
            assert "URLError" in data["error"] or "Name or service" in data["error"]

    run(scenario())


# ---------------------------------------------------------------------------
# 鉴权与「删设备」文案
# ---------------------------------------------------------------------------
def test_alert_endpoints_require_login(ready_db):
    """未登录一律 401（告警配置改了就不报警了，比看不到更危险）。"""
    async def scenario() -> None:
        async with _client() as client:
            assert (await client.get("/api/alert/rules")).status_code == 401
            assert (await client.get("/api/alert/state")).status_code == 401
            assert (await client.post("/api/alert/rules", json=_rule_body())).status_code == 401
            assert (await client.post("/api/alert/test")).status_code == 401

    run(scenario())


def test_deleting_device_referenced_by_rule_names_the_rule(ready_db):
    """删被规则引用的设备 → 400，且文案里必须有**规则名**。

    只回「该记录仍被其它数据引用，请先解除关联」的话，现场会去 meter_point 里翻，
    永远找不到那条告警规则（这是本批次最容易踩的一条）。
    """
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device_id: int = create_device()
            await _create_rule(client, device_id=device_id, name="1#网关断线")
            response = await client.delete(f"/api/config/device/{device_id}")
            assert response.status_code == 400, response.text
            error: str = response.json()["error"]
            assert "1#网关断线" in error
            assert "告警规则" in error
            # 设备必须还在（预检在删除之前，不能删一半）
            assert db.query_one("SELECT id FROM device WHERE id=?", (device_id,)) is not None

    run(scenario())


def test_deleting_device_without_rule_still_works(ready_db):
    """没有被规则引用时删除照常成功（预检不能把正常路径堵住）。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device_id: int = create_device()
            response = await client.delete(f"/api/config/device/{device_id}")
            assert response.status_code == 200, response.text
            assert db.query_one("SELECT id FROM device WHERE id=?", (device_id,)) is None

    run(scenario())


@pytest.mark.parametrize("case", ["power_anomaly_with_device", "collect_fail_with_point"])
def test_alert_scope_validation_matches_rule_type(case: str, ready_db):
    """`power_anomaly` 挂 device_id、`collect_fail` 挂 point_id 都要被挡成 400。

    这两种错配的共同点是「建得进去、永远不命中」，现场只会觉得「规则没用」。
    """
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device_id: int = create_device()
            point_id: int = create_point(device_id)
            body: dict[str, Any] = (
                {"rule_type": "power_anomaly", "name": "错配", "device_id": device_id}
                if case == "power_anomaly_with_device"
                else {"rule_type": "collect_fail", "name": "错配", "point_id": point_id}
            )
            response = await client.post("/api/alert/rules", json=body)
            assert response.status_code == 400, response.text
            assert "不支持" in response.json()["error"]

    run(scenario())
