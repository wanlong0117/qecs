"""Phase 2.1 SCADA 专项测试：8 类跨五栋暖通冷热源仿真、底图热替换与安全校验、拖拽布局与冷站群控聚合。"""
from __future__ import annotations

import base64
import random
import time

from fastapi.testclient import TestClient

import auth
import db
import main
from scripts import clear_demo
from simulator_scada_addon import (
    DEMO_USER_PASSWORD,
    PHASE2_DEVICES_SPECS,
    ensure_scada_baseline,
    tick_scada_simulation,
)

# 合法最小 1x1 PNG 字节流
_VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)

_VALID_SVG_BYTES = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">'
    b'<rect x="2" y="2" width="96" height="56" fill="#0d1b2a" stroke="#00d2ff"/>'
    b"</svg>"
)


def _login_client(username: str = "admin", password: str = auth.DEFAULT_PASSWORD) -> TestClient:
    client = TestClient(main.app)
    resp = client.post("/api/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return client


def test_phase2_eight_equipment_types_five_buildings_idempotent_and_clear_demo(ready_db):
    """验证 5 栋 × 8 类暖通冷热源设备幂等生成、点位与 Sparkline 齐全，且 clear_demo 清理干净。"""
    ctx1 = ensure_scada_baseline()
    ctx2 = ensure_scada_baseline()
    assert ctx1["ahu_device_id"] == ctx2["ahu_device_id"]
    assert len(ctx1["devices"]) == len(PHASE2_DEVICES_SPECS) == 16
    assert set(ctx1["devices"].keys()) == set(ctx2["devices"].keys())

    # 8 类设备类型全部覆盖
    eq_types = {d["equipment_type"] for d in ctx1["devices"].values()}
    assert eq_types == {
        "chiller",
        "pump_station",
        "ah",
        "mau",
        "cooling_tower",
        "heat_pump",
        "exhaust_scrubber",
        "ahu",
    }

    # 验证关键标杆设备点位完整且均带历史 Sparkline
    client = _login_client()
    for dev_name, required_roles in (
        ("A-CH-101", {"run", "load_pct", "power_kw", "chw_supply_t", "cop", "start_stop_cmd", "chw_temp_sp"}),
        ("A-PUMP-101", {"pump_1_run", "freq_fb", "diff_press", "flow_rate", "pump_cmd", "freq_sp"}),
        ("A-AH-101", {"supply_temp", "fan_run", "valve_fb", "fan_cmd", "temp_sp"}),
        ("A-MAU-201", {"outdoor_temp", "dew_temp", "supply_temp", "f3_dp", "fan_cmd", "dew_temp_sp"}),
        ("A-CT-01", {"fan_run", "inlet_temp", "outlet_temp", "basin_lvl", "fan_cmd", "outlet_temp_sp"}),
        ("A-HP-01", {"run", "hw_supply_t", "tank_temp", "power_kw", "start_stop_cmd", "tank_temp_sp"}),
        ("A-EXH-01", {"fan_run", "duct_press", "tower_dp", "ph_val", "voc_val", "fan_cmd", "duct_press_sp"}),
        ("B-AHU-201", {"supply_temp", "cw_valve_fb", "sf_cmd", "temp_sp"}),
    ):
        dev_id = ctx1["devices"][dev_name]["device_id"]
        resp = client.get(f"/api/scada/device/{dev_id}")
        assert resp.status_code == 200, dev_name
        data = resp.json()["data"]
        assert required_roles.issubset(set(data["points"].keys())), dev_name
        assert data["sparklines"], f"{dev_name} 应返回 Sparklines"
        assert all(len(series) >= 12 for series in data["sparklines"].values()), dev_name

    # clear_demo 清理全部演示数据（含 scada_view）且无外键残留
    exit_code = clear_demo.main(["--db", str(db.DB_PATH)])
    assert exit_code == 0
    for tbl in ("node", "device", "point", "alert_rule", "scada_view"):
        assert int(db.query_one(f"SELECT COUNT(*) AS c FROM {tbl} WHERE is_demo=1")["c"]) == 0, tbl
    assert db.get_conn().execute("PRAGMA foreign_key_check").fetchall() == []


def test_overview_floor_and_chiller_plant_apis(ready_db):
    """验证 L0 /api/scada/overview、L1 /api/scada/floor/{id} 与 L2 /api/scada/system/chiller-plant。"""
    ctx = ensure_scada_baseline()
    client = _login_client()

    # 1. L0 园区总览
    ov_resp = client.get("/api/scada/overview")
    assert ov_resp.status_code == 200
    ov = ov_resp.json()["data"]
    assert ov["site_node_id"] == ctx["site_id"]
    assert ov["site_map_url"] == ""
    buildings = ov["buildings"]
    assert [b["code"] for b in buildings] == ["A", "B", "C", "D", "F"]
    for b in buildings:
        assert 0.0 <= b["pos_x"] <= 100.0
        assert 0.0 <= b["pos_y"] <= 100.0
        assert b["device_count"] >= 2
        assert b["running_count"] >= 2
        assert len(b["floors"]) == 5

    b_a = buildings[0]
    assert b_a["device_count"] >= 9
    assert b_a["alarm_count"] >= 2
    assert b_a["power_kw"] > 200.0  # A-CH-101 (~185kW) + A-HP-01 (~34kW)

    # 2. L1 楼层详情（A栋 B1 与 2F）
    a_b1_id = ctx["floors"]["A"]["B1"]
    fl_resp = client.get(f"/api/scada/floor/{a_b1_id}")
    assert fl_resp.status_code == 200
    fl = fl_resp.json()["data"]
    assert fl["floor_node_id"] == a_b1_id
    assert fl["building_code"] == "A"
    assert fl["building_name"] == "A栋"
    assert fl["floor_no"] == "B1"
    assert fl["map_url"] == ""
    dev_names = {d["name"] for d in fl["devices"]}
    assert {"A-CH-101", "A-PUMP-101"}.issubset(dev_names)
    for d in fl["devices"]:
        assert d["is_running"] is True
        assert d["has_fault"] is False
        assert len(d["summary_metrics"]) >= 2

    # 3. L2 冷站群控总图聚合（A栋）
    cp_resp = client.get("/api/scada/system/chiller-plant", params={"building_code": "A"})
    assert cp_resp.status_code == 200
    cp = cp_resp.json()["data"]
    assert cp["building_code"] == "A"
    assert [d["name"] for d in cp["chillers"]] == ["A-CH-101"]
    assert [d["name"] for d in cp["pump_stations"]] == ["A-PUMP-101"]
    assert [d["name"] for d in cp["cooling_towers"]] == ["A-CT-01"]
    assert cp["total_power_kw"] > 150.0
    assert cp["avg_cop"] is not None and cp["avg_cop"] > 4.0
    assert cp["chw_supply_t"] is not None and 5.0 <= cp["chw_supply_t"] <= 10.0
    assert cp["chw_return_t"] is not None and cp["chw_return_t"] > cp["chw_supply_t"]
    assert cp["cw_supply_t"] is not None and cp["cw_return_t"] is not None


def test_map_upload_security_read_and_delete(ready_db, tmp_path, monkeypatch):
    """验证底图热替换：权限控制、PNG/SVG 校验、防 XSS、防目录穿越与删除恢复默认。"""
    monkeypatch.setenv("EMS_DATA_DIR", str(tmp_path))
    ctx = ensure_scada_baseline()
    floor_id = ctx["floors"]["A"]["2F"]

    png_b64 = base64.b64encode(_VALID_PNG_BYTES).decode("ascii")
    svg_b64 = base64.b64encode(_VALID_SVG_BYTES).decode("ascii")

    # 1. L2 操作员越权上传 -> 403
    op_client = _login_client("operator", DEMO_USER_PASSWORD)
    r_deny = op_client.post(
        f"/api/scada/maps/{floor_id}",
        json={"filename": "floor2.png", "content_base64": png_b64},
    )
    assert r_deny.status_code == 403

    # 2. L3 工程师上传合法 PNG -> 200，可安全读取，楼层接口返回 map_url
    eng_client = _login_client("engineer", DEMO_USER_PASSWORD)
    r_png = eng_client.post(
        f"/api/scada/maps/{floor_id}",
        json={"filename": "a_2f.png", "content_base64": f"data:image/png;base64,{png_b64}"},
    )
    assert r_png.status_code == 200, r_png.text
    map_url = r_png.json()["data"]["map_url"]
    assert map_url == f"/api/scada/maps/node_{floor_id}.png"

    r_get_png = eng_client.get(map_url)
    assert r_get_png.status_code == 200
    assert r_get_png.headers["content-type"].startswith("image/png")
    assert r_get_png.content == _VALID_PNG_BYTES

    fl_data = eng_client.get(f"/api/scada/floor/{floor_id}").json()["data"]
    assert fl_data["map_url"] == map_url

    # 3. 拒绝非法格式、伪造文件头与含 <script> 的 SVG
    r_bad_ext = eng_client.post(
        f"/api/scada/maps/{floor_id}",
        json={"filename": "evil.exe", "content_base64": png_b64},
    )
    assert r_bad_ext.status_code == 400

    r_bad_magic = eng_client.post(
        f"/api/scada/maps/{floor_id}",
        json={"filename": "fake.png", "content_base64": base64.b64encode(b"NOT_A_PNG").decode("ascii")},
    )
    assert r_bad_magic.status_code == 400

    xss_svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    r_xss = eng_client.post(
        f"/api/scada/maps/{floor_id}",
        json={"filename": "xss.svg", "content_base64": base64.b64encode(xss_svg).decode("ascii")},
    )
    assert r_xss.status_code == 400

    # 4. 热替换为合法 SVG -> 带 Content-Security-Policy: sandbox，且旧 PNG 已清理
    r_svg = eng_client.post(
        f"/api/scada/maps/{floor_id}",
        json={"filename": "clean.svg", "content_base64": svg_b64},
    )
    assert r_svg.status_code == 200
    svg_url = r_svg.json()["data"]["map_url"]
    assert svg_url == f"/api/scada/maps/node_{floor_id}.svg"
    assert not (tmp_path / "floor_maps" / f"node_{floor_id}.png").exists()

    r_get_svg = eng_client.get(svg_url)
    assert r_get_svg.status_code == 200
    assert "sandbox" in r_get_svg.headers.get("content-security-policy", "")

    # 5. 路径穿越与非法文件名被拒
    r_trav = eng_client.get("/api/scada/maps/..%2Fsecret.png")
    assert r_trav.status_code in (400, 404)
    r_bad_name = eng_client.get("/api/scada/maps/other_file.png")
    assert r_bad_name.status_code == 400

    # 6. 删除自定义底图恢复默认
    r_del = eng_client.delete(f"/api/scada/maps/{floor_id}")
    assert r_del.status_code == 200
    assert r_del.json()["data"]["map_url"] == ""
    assert not (tmp_path / "floor_maps" / f"node_{floor_id}.svg").exists()
    fl_after = eng_client.get(f"/api/scada/floor/{floor_id}").json()["data"]
    assert fl_after["map_url"] == ""


def test_layout_devices_and_nodes_permissions_and_persistence(ready_db):
    """验证拖拽坐标保存接口的 L3 权限、边界校验与持久化。"""
    ctx = ensure_scada_baseline()
    ch_id = ctx["devices"]["A-CH-101"]["device_id"]
    a_b1_id = ctx["floors"]["A"]["B1"]

    op_client = _login_client("operator", DEMO_USER_PASSWORD)
    eng_client = _login_client("engineer", DEMO_USER_PASSWORD)

    # L2 被拒
    assert op_client.put(
        "/api/scada/layout/devices",
        json={"items": [{"device_id": ch_id, "pos_x": 35.5, "pos_y": 48.5}]},
    ).status_code == 403
    assert op_client.put(
        "/api/scada/layout/nodes",
        json={"items": [{"code": "A", "pos_x": 18.0, "pos_y": 25.0}]},
    ).status_code == 403

    # 越界坐标被拒
    assert eng_client.put(
        "/api/scada/layout/devices",
        json={"items": [{"device_id": ch_id, "pos_x": 120.0, "pos_y": 40.0}]},
    ).status_code == 400
    assert eng_client.put(
        "/api/scada/layout/nodes",
        json={"items": [{"code": "Z", "pos_x": 20.0, "pos_y": 20.0}]},
    ).status_code == 400

    # L3 合法更新并持久化（再次 ensure_scada_baseline 不覆盖）
    r_dev = eng_client.put(
        "/api/scada/layout/devices",
        json={"items": [{"device_id": ch_id, "pos_x": 37.5, "pos_y": 51.2}]},
    )
    assert r_dev.status_code == 200
    assert r_dev.json()["data"]["updated"] == 1

    r_node = eng_client.put(
        "/api/scada/layout/nodes",
        json={"items": [{"code": "A", "pos_x": 19.5, "pos_y": 27.5}]},
    )
    assert r_node.status_code == 200

    ensure_scada_baseline()

    fl = eng_client.get(f"/api/scada/floor/{a_b1_id}").json()["data"]
    ch_item = next(d for d in fl["devices"] if d["id"] == ch_id)
    assert ch_item["pos_x"] == 37.5
    assert ch_item["pos_y"] == 51.2

    ov = eng_client.get("/api/scada/overview").json()["data"]
    b_a = next(b for b in ov["buildings"] if b["code"] == "A")
    assert b_a["pos_x"] == 19.5
    assert b_a["pos_y"] == 27.5


def test_chiller_heat_pump_and_cooling_tower_control_physics(ready_db):
    """验证冰机、空气源热泵、冷却塔控制写入后的真实物理联动。"""
    ctx = ensure_scada_baseline()
    client = _login_client()
    rng = random.Random(2026)

    ch = ctx["devices"]["A-CH-101"]
    hp = ctx["devices"]["A-HP-01"]
    ct = ctx["devices"]["A-CT-01"]

    # 1. 冰机调低冷冻水出水设定 7.0 -> 5.5℃，期望出水温度下降、负载率与功率上升
    assert client.post(
        "/api/control/write",
        json={"device_id": ch["device_id"], "point_id": ch["points"]["chw_temp_sp"], "value": 5.5},
    ).status_code == 200

    # 2. 热泵提高水箱温度设定 52.0 -> 58.0℃，期望水箱温度上升
    assert client.post(
        "/api/control/write",
        json={"device_id": hp["device_id"], "point_id": hp["points"]["tank_temp_sp"], "value": 58.0},
    ).status_code == 200

    # 3. 冷却塔提高风机频率 39 -> 48Hz 并下调出塔水温设定 30 -> 27.5℃
    assert client.post(
        "/api/control/write",
        json={"device_id": ct["device_id"], "point_id": ct["points"]["fan_freq_sp"], "value": 48.0},
    ).status_code == 200
    assert client.post(
        "/api/control/write",
        json={"device_id": ct["device_id"], "point_id": ct["points"]["outlet_temp_sp"], "value": 27.5},
    ).status_code == 200

    base_ts = int(time.time()) + 20
    for i in range(7):
        tick_scada_simulation(ctx, rng, ts=base_ts + i * 5)

    ch_pts = client.get(f"/api/scada/device/{ch['device_id']}").json()["data"]["points"]
    assert ch_pts["chw_supply_t"]["value"] < 6.0
    assert ch_pts["load_pct"]["value"] > 75.0
    assert ch_pts["power_kw"]["value"] > 195.0

    hp_pts = client.get(f"/api/scada/device/{hp['device_id']}").json()["data"]["points"]
    assert hp_pts["tank_temp"]["value"] > 56.5

    ct_pts = client.get(f"/api/scada/device/{ct['device_id']}").json()["data"]["points"]
    assert ct_pts["fan_freq_fb"]["value"] > 46.0
    assert ct_pts["outlet_temp"]["value"] < 28.5

    # 4. 冰机停机 -> run=0, cop=0, load_pct 显著下降
    assert client.post(
        "/api/control/write",
        json={"device_id": ch["device_id"], "point_id": ch["points"]["start_stop_cmd"], "value": 0.0},
    ).status_code == 200
    for i in range(6):
        tick_scada_simulation(ctx, rng, ts=base_ts + 100 + i * 5)
    ch_stopped = client.get(f"/api/scada/device/{ch['device_id']}").json()["data"]["points"]
    assert ch_stopped["run"]["value"] == 0.0
    assert ch_stopped["cop"]["value"] == 0.0
    assert ch_stopped["load_pct"]["value"] < 5.0
