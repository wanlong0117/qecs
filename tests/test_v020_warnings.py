"""v0.2.0 批次 4 · `GET /api/alert/rules` 的列表级 `warnings`。

这一条修的是「提示只在保存那一刻可见」：建完 `power_anomaly` 规则后关掉页面，
再打开列表提示就没了，而规则依然永远不会命中——和 `threshold_sec` 那个 bug 同类
（提示只在瞬间出现，之后一切看起来正常）。

三条判定纪律，都写成了用例：

1. **键恒在、恒是 list**：判断依据只能有一套（`length`），不能让「键在不在」
   变成第二套判据——两套判据迟早分叉，而分叉的表现是「某类提示永远不显示」。
2. **多一个与条件**：必须「存在**启用中**的 `power_anomaly` 规则」才提示。
   新装环境一条规则都没有就弹横幅，只会训练用户忽略横幅。
3. 有规则但 `is_enabled=0` 时不提示——禁用中的规则本来就不会跑。
"""
from __future__ import annotations

import time

import httpx

import db
import main
from alert import RULE_POWER_ANOMALY
from helpers import create_device, create_meter, create_node, create_point, link_point, run

PASSWORD = "ems2026"

# 与 api_alert._POWER_ROLE_WARNING 的结论句一致（提示文案是给人看的，值得逐字钉住）
EXPECTED: str = "当前没有 role=power 的点位，该规则不会命中任何数据"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


async def _login(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/login", json={"password": PASSWORD})
    assert response.status_code == 200, response.text


def _create_rule(*, rule_type: str, name: str, is_enabled: int = 1) -> int:
    """直接写库建规则（列表只读，不需要走保存路径）。"""
    now: int = int(time.time())
    return int(db.execute(
        "INSERT INTO alert_rule (rule_type, name, severity, is_enabled, created_at, updated_at)"
        " VALUES (?,?,?,?,?,?)",
        (rule_type, name, "warn", is_enabled, now, now),
    ))


def _add_power_point() -> int:
    """造一个「启用中、且 role=power」的点位（横幅该消失的条件）。"""
    node_id: int = create_node("A栋")
    device_id: int = create_device(name="1#电表")
    meter_id: int = create_meter(node_id, name="1#表")
    point_id: int = create_point(device_id, name="总有功功率", unit="kW", point_role="power")
    link_point(meter_id, point_id, role="power")
    return point_id


async def _warnings(client: httpx.AsyncClient) -> list[str]:
    response = await client.get("/api/alert/rules")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "warnings" in data, "`warnings` 键必须恒在（前端判据只能有一套）"
    assert isinstance(data["warnings"], list)
    assert "items" in data, "`items` 不能被这次改动碰掉"
    return data["warnings"]


def test_no_rules_at_all_yields_empty_warnings(ready_db):
    """新装环境：一条告警规则都没有 → `warnings: []`，进去不该弹任何横幅。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            assert await _warnings(client) == []

    run(scenario())


def test_enabled_power_rule_without_power_point_warns(ready_db):
    """有启用中的功率规则 + 库里没有 role=power 点位 → 1 条中文提示。"""
    _create_rule(rule_type=RULE_POWER_ANOMALY, name="功率越界")

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            warnings = await _warnings(client)
            assert len(warnings) == 1, warnings
            assert EXPECTED in warnings[0], warnings[0]

    run(scenario())


def test_warning_disappears_once_a_power_point_exists(ready_db):
    """补上点位后 → `[]`（提示必须会消失，否则它就是个不回头的噪音）。"""
    _create_rule(rule_type=RULE_POWER_ANOMALY, name="功率越界")

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            assert len(await _warnings(client)) == 1
            _add_power_point()
            assert await _warnings(client) == []

    run(scenario())


def test_disabled_power_rule_warns_nothing(ready_db):
    """规则存在但 `is_enabled=0` → 不提示（禁用的规则本来就不会跑）。"""
    _create_rule(rule_type=RULE_POWER_ANOMALY, name="功率越界（已停用）", is_enabled=0)

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            assert await _warnings(client) == []

    run(scenario())


def test_other_rule_types_never_produce_this_warning(ready_db):
    """别的规则类型不触发这条提示（防「所有类型都贴」的过度实现）。"""
    _create_rule(rule_type="settle_missing", name="日结缺失")
    device_id: int = create_device()
    _create_rule(rule_type="device_offline", name="网关断线")
    db.execute("UPDATE alert_rule SET device_id=? WHERE rule_type='device_offline'", (device_id,))

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            assert await _warnings(client) == []

    run(scenario())
