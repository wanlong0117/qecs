"""四级层级能耗报表接口 GET /api/report/hierarchy 专项测试。"""
from __future__ import annotations

from datetime import datetime, timezone

import db
import httpx
import pytest

import main
from helpers import create_meter, create_node, run

DAY_START = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp())
DAY = 86400


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app), base_url="http://test"
    )


async def _login(client: httpx.AsyncClient) -> None:
    resp = await client.post("/api/login", json={"password": "ems2026"})
    assert resp.status_code == 200


def _seed_hierarchy_data() -> None:
    """构造多栋、多楼层（含父子继承与名称推导）、多用电类型的真实日汇总数据。"""
    # A栋：无 floor_no，靠表号推导楼层；同时含制程关键词 other->process 与 total 总表
    node_a = create_node(name="模拟-A栋")
    m_a_prod = create_meter(node_a, name="模拟-A栋-07号电表", purpose="production")   # 1F
    m_a_hvac = create_meter(node_a, name="模拟-A栋-14号电表", purpose="hvac")         # 2F
    m_a_proc = create_meter(node_a, name="模拟-A栋-02号空压电表", purpose="other")    # B1 -> process
    m_a_tot = create_meter(node_a, name="模拟-A栋-总进线表", purpose="total")          # 公共层

    # B栋：显式 building_code / floor_no 经 parent_id 继承
    node_b = create_node(name="B栋厂房")
    db.execute("UPDATE node SET building_code='B' WHERE id=?", (node_b,))
    node_b_3f = create_node(name="三楼车间", parent_id=node_b)
    db.execute("UPDATE node SET floor_no='3F' WHERE id=?", (node_b_3f,))
    m_b_light = create_meter(node_b_3f, name="B栋照明配电箱", purpose="lighting")

    rows = [
        (m_a_prod, DAY_START, 10_000_000, 800, 12),        # 10.00 kWh, 8.00 元
        (m_a_prod, DAY_START + DAY, 15_000_000, 1200, 24), # 15.00 kWh, 12.00 元
        (m_a_hvac, DAY_START, 20_000_000, 1600, 20),       # 20.00 kWh, 16.00 元
        (m_a_proc, DAY_START, 5_000_000, 400, 10),         # 5.00 kWh, 4.00 元
        (m_a_tot, DAY_START, 50_000_000, 4000, 24),        # 总表 50.00 kWh（不与分项重复累加）
        (m_b_light, DAY_START, 8_000_000, 640, 24),        # 8.00 kWh, 6.40 元
    ]
    for meter_id, day_ts, energy_wh, cost_cent, cov in rows:
        db.execute(
            "INSERT OR REPLACE INTO daily "
            "(meter_id, day_start, energy_wh, peak_power, avg_power, cost_cent, covered_hours, is_final) "
            "VALUES (?,?,?,?,?,?,?,1)",
            (meter_id, day_ts, energy_wh, 100.0, 50.0, cost_cent, cov),
        )


def test_hierarchy_requires_auth(ready_db):
    """未登录访问 /api/report/hierarchy 必须返回 401。"""
    async def scenario():
        async with _client() as client:
            resp = await client.get("/api/report/hierarchy?kind=daily")
            assert resp.status_code == 401

    run(scenario())


@pytest.mark.parametrize("kind", ["daily", "weekly", "monthly"])
def test_hierarchy_four_levels_and_chinese_labels(ready_db, kind):
    """日/周/月均返回完整四级树结构、中文用途标签，且总表不与分项重复累加。"""
    _seed_hierarchy_data()

    async def scenario():
        async with _client() as client:
            await _login(client)
            resp = await client.get(f"/api/report/hierarchy?kind={kind}")
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["ok"] is True
            data = body["data"]
            assert data["kind"] == kind

            summary = data["summary"]
            # 分项合计 = 10 + 15 + 20 + 5 + 8 = 58.0 kWh；总表 50 kWh 不重复累加
            assert summary["total_kwh"] == 58.0
            assert summary["total_cost"] == 46.4
            assert summary["meter_count"] == 5
            assert summary["building_count"] == 2
            assert summary["excludes_total_meters"] is True

            purpose_labels = {item["purpose"]: item["label"] for item in summary["by_purpose"]}
            assert purpose_labels["production"] == "生产用电"
            assert purpose_labels["process"] == "制程用电"
            assert purpose_labels["hvac"] == "空调用电"
            assert purpose_labels["lighting"] == "照明用电"
            assert purpose_labels["total"] == "总表计量"

            buildings = data["buildings"]
            assert [b["code"] for b in buildings] == ["A", "B"]
            assert [b["name"] for b in buildings] == ["A栋", "B栋"]

            # 验证 A 栋楼层排序: B1 -> 1F -> 2F -> 公共层
            a_floors = buildings[0]["floors"]
            assert [f["floor_no"] for f in a_floors] == ["B1", "1F", "2F", "公共层"]
            assert a_floors[0]["name"] == "B1 地下室"

            # 验证 B 栋经 parent_id 继承 building_code='B' 与 floor_no='3F'
            b_floors = buildings[1]["floors"]
            assert len(b_floors) == 1
            assert b_floors[0]["floor_no"] == "3F"
            b_cat = b_floors[0]["categories"][0]
            assert b_cat["purpose"] == "lighting"
            assert b_cat["label"] == "照明用电"
            assert b_cat["meters"][0]["purpose_label"] == "照明用电"
            assert b_cat["meters"][0]["rows"], "电表应包含期间明细 rows"

    run(scenario())


def test_hierarchy_empty_range_returns_empty_tree(ready_db):
    """无数据日期区间正常返回 200 与空树结构。"""
    _seed_hierarchy_data()
    future = DAY_START + 365 * DAY

    async def scenario():
        async with _client() as client:
            await _login(client)
            resp = await client.get(
                f"/api/report/hierarchy?kind=daily&from={future}&to={future + DAY}"
            )
            assert resp.status_code == 200, resp.text
            data = resp.json()["data"]
            assert data["buildings"] == []
            assert data["summary"]["total_kwh"] == 0.0
            assert data["summary"]["meter_count"] == 0
            assert data["summary"]["building_count"] == 0

    run(scenario())


def test_hierarchy_purpose_filter_and_invalid_kind(ready_db):
    """按 purpose 筛选（含推导出的 process）正确过滤；非法 kind 返回 400。"""
    _seed_hierarchy_data()

    async def scenario():
        async with _client() as client:
            await _login(client)
            # 筛选 process（由 other + 空压关键词推导）
            r_proc = await client.get("/api/report/hierarchy?kind=daily&purpose=process")
            assert r_proc.status_code == 200, r_proc.text
            d_proc = r_proc.json()["data"]
            assert d_proc["summary"]["meter_count"] == 1
            assert d_proc["summary"]["total_kwh"] == 5.0
            assert d_proc["buildings"][0]["floors"][0]["categories"][0]["label"] == "制程用电"

            # 筛选 hvac
            r_hvac = await client.get("/api/report/hierarchy?kind=daily&purpose=hvac")
            assert r_hvac.status_code == 200, r_hvac.text
            d_hvac = r_hvac.json()["data"]
            assert d_hvac["summary"]["meter_count"] == 1
            assert d_hvac["summary"]["total_kwh"] == 20.0

            # 非法 kind -> 400
            r_bad = await client.get("/api/report/hierarchy?kind=yearly")
            assert r_bad.status_code == 400
            assert r_bad.json()["ok"] is False

    run(scenario())
