"""Phase 1.2 SCADA 后端 API、WebSocket 实时推送、物理联动仿真与分级权限专项测试。"""
from __future__ import annotations

import random
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import auth
import db
import main
from scripts import clear_demo
from simulator import Simulator
from simulator_scada_addon import (
    AHU_CONTROL_SPECS,
    AHU_MONITOR_SPECS,
    DEMO_USER_PASSWORD,
    ensure_scada_baseline,
    tick_scada_simulation,
)


def _login_client(username: str = "admin", password: str = auth.DEFAULT_PASSWORD) -> TestClient:
    client = TestClient(main.app)
    resp = client.post("/api/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return client


def test_scada_tree_five_buildings_five_floors_and_idempotency(ready_db):
    """验证五栋五层空间树初始化、幂等性以及 GET /api/scada/tree 返回结构。"""
    sim = Simulator(300, {})
    sim.ensure_baseline()
    # 再次调用必须幂等
    ctx1 = ensure_scada_baseline()
    ctx2 = ensure_scada_baseline()
    assert ctx1["ahu_device_id"] == ctx2["ahu_device_id"]
    assert len(ctx1["points"]) == 24

    client = _login_client()
    resp = client.get("/api/scada/tree")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    data = body["data"]

    buildings = data["buildings"]
    assert [b["code"] for b in buildings] == ["A", "B", "C", "D", "F"]
    for b in buildings:
        assert [f["floor_no"] for f in b["floors"]] == ["B1", "1F", "2F", "3F", "RF"]

    building_a = buildings[0]
    assert building_a["device_count"] >= 1
    assert building_a["online_count"] >= 1
    assert building_a["alarm_count"] >= 2

    floor_2f = next(f for f in building_a["floors"] if f["floor_no"] == "2F")
    ahu_entries = [d for d in floor_2f["devices"] if d["name"] == "A-AHU-203"]
    assert len(ahu_entries) == 1
    assert ahu_entries[0]["id"] == data["default_device_id"]
    assert ahu_entries[0]["equipment_type"] == "ahu"
    assert ahu_entries[0]["template_id"] == "ahu_v1"

    # 五大专业分组齐全，且 A-AHU-203 归类到 hvac
    disciplines = data["disciplines"]
    assert set(disciplines.keys()) == {"hvac", "chiller_plant", "power_gas", "water", "electrical"}
    assert any(d["name"] == "A-AHU-203" for d in disciplines["hvac"])


def test_scada_device_detail_history_alarms_and_architecture(ready_db):
    """验证 A-AHU-203 24 语义点位、Sparkline、历史曲线、实时告警与通信架构接口。"""
    ctx = ensure_scada_baseline()
    ahu_id = ctx["ahu_device_id"]
    client = _login_client()

    # 1. 设备详情 + 24 语义点位 + Sparklines
    resp = client.get(f"/api/scada/device/{ahu_id}")
    assert resp.status_code == 200
    detail = resp.json()["data"]
    dev = detail["device"]
    assert dev["name"] == "A-AHU-203"
    assert dev["building_code"] == "A"
    assert dev["building_name"] == "A栋"
    assert dev["floor_no"] == "2F"
    assert dev["online"] is True

    points = detail["points"]
    expected_roles = {spec[0] for spec in AHU_MONITOR_SPECS} | {spec[0] for spec in AHU_CONTROL_SPECS}
    assert set(points.keys()) == expected_roles
    assert len(points) == 24
    assert points["temp_sp"]["is_writable"] == 1
    assert points["temp_sp"]["min_write_level"] == 2
    assert points["mode_auto"]["min_write_level"] == 3
    assert points["mode_auto"]["is_critical_control"] == 1
    assert points["sf_cmd"]["mode_point_id"] == points["sf_remote"]["id"]

    sparklines = detail["sparklines"]
    for role in ("supply_temp", "supply_rh", "cw_valve_fb", "sf_freq_fb", "room_dp", "hepa_dp"):
        assert role in sparklines
        assert len(sparklines[role]) == 20

    # 2. 历史曲线接口
    pids = f"{points['supply_temp']['id']},{points['cw_valve_fb']['id']}"
    hist_resp = client.get(f"/api/scada/device/{ahu_id}/history", params={"point_ids": pids, "minutes": 120})
    assert hist_resp.status_code == 200
    hist_data = hist_resp.json()["data"]
    assert len(hist_data["series"]) == 2
    assert all(len(s["points"]) >= 20 for s in hist_data["series"])

    # 3. 实时告警接口（含 2 条 UNACK 示范告警）
    alarm_resp = client.get("/api/scada/alarms")
    assert alarm_resp.status_code == 200
    alarm_data = alarm_resp.json()["data"]
    assert alarm_data["unack_count"] >= 2
    ahu_alarms = [a for a in alarm_data["items"] if a["device_name"] == "A-AHU-203"]
    assert len(ahu_alarms) == 2
    assert all(a["building_code"] == "A" and a["floor_no"] == "2F" for a in ahu_alarms)
    assert all(a["status"] == "firing" and a["ack_status"] == "UNACK" for a in ahu_alarms)

    # 4. 通信架构接口
    arch_resp = client.get("/api/scada/architecture")
    assert arch_resp.status_code == 200
    arch = arch_resp.json()["data"]
    assert arch["data_mode"] == "simulate"
    assert arch["total_devices"] >= 1
    assert arch["online_devices"] >= 1
    assert arch["last_reading_ts"] is not None
    assert any(p["protocol"] == "simulate" and p["online"] >= 1 for p in arch["protocols"])


def test_control_write_triggers_physical_simulation_response(ready_db):
    """验证写控制设定值后同步落库，且 tick_scada_simulation 产生真实物理联动。"""
    ctx = ensure_scada_baseline()
    ahu_id = ctx["ahu_device_id"]
    pts = ctx["points"]
    client = _login_client()
    rng = random.Random(42)

    # 1. 修改送风机频率设定 42 -> 48 Hz 与温度设定 22 -> 18 ℃（期望冷水阀开大、送风温度下降）
    r1 = client.post("/api/control/write", json={"device_id": ahu_id, "point_id": pts["sf_freq_sp"], "value": 48.0})
    assert r1.status_code == 200, r1.text
    r2 = client.post("/api/control/write", json={"device_id": ahu_id, "point_id": pts["temp_sp"], "value": 18.0})
    assert r2.status_code == 200, r2.text

    # 写成功后立即反映到 reading_latest
    latest_sp = db.query_one("SELECT value FROM reading_latest WHERE point_id=?", (pts["temp_sp"],))
    assert latest_sp is not None and float(latest_sp["value"]) == 18.0

    # 运行若干轮仿真 tick
    base_ts = int(time.time()) + 10
    for i in range(6):
        tick_scada_simulation(ctx, rng, ts=base_ts + i * 5)

    detail = client.get(f"/api/scada/device/{ahu_id}").json()["data"]["points"]
    assert detail["sf_freq_fb"]["value"] > 46.5
    assert detail["cw_valve_fb"]["value"] > 65.0
    assert detail["supply_temp"]["value"] < 20.5

    # 2. 停机指令 sf_cmd=0 -> sf_run=0, sf_freq_fb -> 0, cw_valve_fb -> 0, room_dp -> 2.0
    r3 = client.post("/api/control/write", json={"device_id": ahu_id, "point_id": pts["sf_cmd"], "value": 0.0})
    assert r3.status_code == 200, r3.text
    for i in range(8):
        tick_scada_simulation(ctx, rng, ts=base_ts + 100 + i * 5)

    stopped = client.get(f"/api/scada/device/{ahu_id}").json()["data"]["points"]
    assert stopped["sf_run"]["value"] == 0.0
    assert stopped["sf_freq_fb"]["value"] < 1.0
    assert stopped["cw_valve_fb"]["value"] < 1.0
    assert abs(stopped["room_dp"]["value"] - 2.0) < 1.5


def test_ws_telemetry_auth_and_device_switch(ready_db):
    """验证 WebSocket /api/ws/telemetry 未鉴权拒绝(4401)、Cookie/Token 鉴权成功推送与切换设备。"""
    ctx = ensure_scada_baseline()
    ahu_id = ctx["ahu_device_id"]

    # 1. 未鉴权连接必须被 4401 拒绝
    anon_client = TestClient(main.app)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with anon_client.websocket_connect("/api/ws/telemetry"):
            pass
    assert exc_info.value.code == 4401

    # 2. Cookie Session 鉴权后收到首帧推送，并支持 {"device_id": ...} 切换设备
    authed_client = _login_client()
    with authed_client.websocket_connect("/api/ws/telemetry") as ws:
        frame = ws.receive_json()
        assert frame["type"] == "telemetry"
        assert frame["device_id"] == ahu_id
        assert "supply_temp" in frame["points"]
        assert frame["unack_count"] >= 2
        assert len(frame["alarms"]) >= 2

        ws.send_json({"device_id": ahu_id})
        frame2 = ws.receive_json()
        assert frame2["device_id"] == ahu_id

    # 3. 只读 API Token 鉴权成功连接
    tok = auth.create_token("ws-readonly-test")
    with anon_client.websocket_connect(f"/api/ws/telemetry?token={tok['token']}") as ws:
        frame = ws.receive_json()
        assert frame["type"] == "telemetry"
        assert frame["device_id"] == ahu_id


def test_demo_users_multilevel_control_permissions(ready_db):
    """验证 4 个演示账号分级权限：L0/L1 禁写，L2 可调温度不可切手自动，L3 可切手自动。"""
    ctx = ensure_scada_baseline()
    ahu_id = ctx["ahu_device_id"]
    pts = ctx["points"]

    # L0 (viewer) 与 L1 (inspector) 均不能写 temp_sp
    for uname in ("viewer", "inspector"):
        c = _login_client(uname, DEMO_USER_PASSWORD)
        r = c.post("/api/control/write", json={"device_id": ahu_id, "point_id": pts["temp_sp"], "value": 21.0})
        assert r.status_code == 403, f"{uname} 不应拥有写控制权限: {r.text}"

    # L2 (operator) 可以写 temp_sp (min_write_level=2)，但不能写 mode_auto (min_write_level=3)
    op_client = _login_client("operator", DEMO_USER_PASSWORD)
    r_ok = op_client.post("/api/control/write", json={"device_id": ahu_id, "point_id": pts["temp_sp"], "value": 21.5})
    assert r_ok.status_code == 200, r_ok.text
    r_deny = op_client.post("/api/control/write", json={"device_id": ahu_id, "point_id": pts["mode_auto"], "value": 0.0})
    assert r_deny.status_code == 403, r_deny.text

    # L3 (engineer) 可以切手自动并手动调节冷水阀开度
    eng_client = _login_client("engineer", DEMO_USER_PASSWORD)
    r_auto = eng_client.post("/api/control/write", json={"device_id": ahu_id, "point_id": pts["mode_auto"], "value": 0.0})
    assert r_auto.status_code == 200, r_auto.text
    r_valve = eng_client.post("/api/control/write", json={"device_id": ahu_id, "point_id": pts["cw_valve_sp"], "value": 72.0})
    assert r_valve.status_code == 200, r_valve.text


def test_clear_demo_removes_scada_tree_and_alarms_cleanly(ready_db):
    """验证 clear_demo 可干净清理五栋五层树、A-AHU-203 与示范告警，无外键残留。"""
    ensure_scada_baseline()
    exit_code = clear_demo.main(["--db", str(db.DB_PATH)])
    assert exit_code == 0
    for tbl in ("node", "device", "point", "alert_rule"):
        assert int(db.query_one(f"SELECT COUNT(*) AS c FROM {tbl} WHERE is_demo=1")["c"]) == 0, tbl
    assert db.get_conn().execute("PRAGMA foreign_key_check").fetchall() == []


def test_sse_telemetry_stream_auth_and_payload(ready_db):
    """验证 SSE 实时流端点 /api/scada/stream 鉴权与首帧遥测数据结构。"""
    import json

    ctx = ensure_scada_baseline()
    ahu_id = ctx["ahu_device_id"]

    anon_client = TestClient(main.app)
    r_unauth = anon_client.get(f"/api/scada/stream?device_id={ahu_id}&once=1")
    assert r_unauth.status_code == 401

    authed_client = _login_client()
    r = authed_client.get(f"/api/scada/stream?device_id={ahu_id}&once=1")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    data_lines = [line[6:] for line in r.text.splitlines() if line.startswith("data: ")]
    assert len(data_lines) == 1
    frame = json.loads(data_lines[0])
    assert frame["type"] == "telemetry"
    assert frame["device_id"] == ahu_id
    assert "supply_temp" in frame["points"]
    assert "temp_sp" in frame["points"]
    assert frame["unack_count"] >= 2
    assert len(frame["alarms"]) >= 2
