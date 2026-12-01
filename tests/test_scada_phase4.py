"""SCADA Phase 4 测试：Schema v16 排程表 + 点表 CSV 导入导出 + 按栋/按楼层错峰定时排程引擎。"""
from __future__ import annotations

import asyncio
import csv
import io
from datetime import datetime
from typing import Any

from fastapi.testclient import TestClient

import api_phase4
import auth
import db
import main
import migrations
from simulator_scada_addon import ensure_scada_baseline


def _prepare_admin() -> str:
    """将默认管理员密码改为非默认密码，绕开强制改密闸门。"""
    new_pw = "Phase4Admin!2026"
    resp = auth.change_password(auth.DEFAULT_PASSWORD, new_pw)
    assert resp.status_code == 200
    return new_pw


def _create_user(username: str, password: str, level: int) -> None:
    db.execute(
        "INSERT INTO user_account (username, password_hash, display_name, level, is_enabled) "
        "VALUES (?,?,?,?,1)",
        (username, auth.hash_password(password), username, level),
    )


def _login_client(username: str, password: str) -> TestClient:
    client = TestClient(main.app)
    resp = client.post("/api/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return client


def test_v16_migration_floor_schedule_table(isolated_db: Any) -> None:
    """v16 迁移幂等建表，floor_schedule 字段与默认值符合规格。"""
    conn = db.get_conn()
    assert migrations.SCHEMA_VERSION == 18
    assert migrations.current_version(conn) == 18

    cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(floor_schedule)").fetchall()}
    assert {
        "id",
        "name",
        "building_code",
        "floor_no",
        "equipment_types",
        "action",
        "time_hhmm",
        "weekdays",
        "stagger_sec",
        "is_enabled",
        "last_run_at",
        "last_result",
        "created_by",
        "updated_at",
    } <= cols

    # 幂等重跑 v16
    db.execute("DELETE FROM schema_version WHERE version>=17")
    assert migrations.apply_migrations(conn) == 2
    assert migrations.current_version(conn) == 18


def test_points_template_and_export_csv(isolated_db: Any) -> None:
    """验证点表 CSV 模板下载（UTF-8 BOM + 18 列 + 2 行示例）与带筛选导出。"""
    admin_pw = _prepare_admin()
    ensure_scada_baseline()

    # 未登录拦截
    anon = TestClient(main.app)
    assert anon.get("/api/scada/points/template").status_code == 401
    assert anon.get("/api/scada/points/export").status_code == 401

    client = _login_client("admin", admin_pw)

    # 1. 下载模板
    tpl_resp = client.get("/api/scada/points/template")
    assert tpl_resp.status_code == 200
    assert "text/csv" in tpl_resp.headers["content-type"]
    raw_bytes = tpl_resp.content
    assert raw_bytes.startswith(b"\xef\xbb\xbf"), "模板必须带 UTF-8 BOM"

    text = raw_bytes.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert tuple(rows[0].keys()) == api_phase4.CSV_COLUMNS
    assert len(rows) == 2

    # 2. 导出全量与筛选
    exp_all = client.get("/api/scada/points/export")
    assert exp_all.status_code == 200
    assert exp_all.content.startswith(b"\xef\xbb\xbf")
    all_rows = list(csv.DictReader(io.StringIO(exp_all.content.decode("utf-8-sig"))))
    assert len(all_rows) > 10

    exp_filtered = client.get(
        "/api/scada/points/export",
        params={"building_code": "A", "floor_no": "2F", "equipment_type": "ahu"},
    )
    assert exp_filtered.status_code == 200
    flt_rows = list(csv.DictReader(io.StringIO(exp_filtered.content.decode("utf-8-sig"))))
    assert len(flt_rows) > 0
    assert all(
        r["building_code"] == "A" and r["floor_no"] == "2F" and r["equipment_type"] == "ahu"
        for r in flt_rows
    )


def test_points_import_permissions_dry_run_validation_and_idempotency(isolated_db: Any) -> None:
    """验证点表导入权限（L2 拒 403 / L3 通）、dry_run 预演、错误拦截与幂等重导。"""
    _prepare_admin()
    _create_user("op_l2", "OpPass!2026", level=2)
    _create_user("eng_l3", "EngPass!2026", level=3)

    c_l2 = _login_client("op_l2", "OpPass!2026")
    c_l3 = _login_client("eng_l3", "EngPass!2026")

    header = ",".join(api_phase4.CSV_COLUMNS)
    bad_csv = "\ufeff" + "\n".join(
        [
            header,
            # 行 2：非法 equipment_type
            "A,3F,A-BAD-1,invalid_type,modbus_tcp,10.0.0.1,502,点1,supply_temp,100,f32,℃,1,0,,,2,0",
            # 行 3：safety_monitor 禁止 is_writable=1
            "A,1F,A-SAFE-1,safety_monitor,modbus_tcp,10.0.0.2,502,消防联动,fire_cmd,101,bool,,1,1,0,1,2,1",
            # 行 4：write_min_val > write_max_val 且 min_write_level 越界
            "A,2F,A-AHU-99,ahu,modbus_tcp,10.0.0.3,502,频率设定,sf_freq_sp,102,f32,Hz,1,1,50,10,9,0",
        ]
    )

    # 1. L2 越权 -> 403
    r_403 = c_l2.post("/api/scada/points/import", json={"csv_text": bad_csv, "dry_run": True})
    assert r_403.status_code == 403

    # 2. L3 dry_run 预演返回全部行级错误且不写库
    r_dry = c_l3.post("/api/scada/points/import", json={"csv_text": bad_csv, "dry_run": True})
    assert r_dry.status_code == 200
    dry_data = r_dry.json()["data"]
    assert dry_data["dry_run"] is True
    assert dry_data["total_rows"] == 3
    assert dry_data["valid_rows"] == 0
    assert dry_data["error_count"] >= 4
    err_fields = {(e["row"], e["field"]) for e in dry_data["errors"]}
    assert (2, "equipment_type") in err_fields
    assert (3, "is_writable") in err_fields
    assert (4, "write_min_val") in err_fields
    assert (4, "min_write_level") in err_fields
    assert int(db.query_one("SELECT COUNT(*) AS c FROM device")["c"]) == 0

    # 3. 含错行真实导入 -> 400 拦截
    r_bad_real = c_l3.post("/api/scada/points/import", json={"csv_text": bad_csv, "dry_run": False})
    assert r_bad_real.status_code == 400
    assert int(db.query_one("SELECT COUNT(*) AS c FROM device")["c"]) == 0

    # 4. 合法 CSV（带 UTF-8 BOM，含 Modbus + S7）真实导入
    good_csv = "\ufeff" + "\n".join(
        [
            header,
            "B,3F,B-AHU-301,ahu,modbus_tcp,10.1.3.11,502,送风温度,supply_temp,40001,f32,℃,1,0,,,2,0",
            "B,3F,B-AHU-301,ahu,modbus_tcp,10.1.3.11,502,送风机启停,sf_cmd,40010,bool,,1,1,0,1,2,1",
            "B,3F,B-MAU-302,mau,siemens_s7,10.1.3.12,102,新风机启停,fan_cmd,DB1.DBX0.2,bool,,1,1,0,1,2,1",
        ]
    )
    r_imp1 = c_l3.post("/api/scada/points/import", json={"csv_text": good_csv, "dry_run": False})
    assert r_imp1.status_code == 200, r_imp1.text
    d1 = r_imp1.json()["data"]
    assert d1["error_count"] == 0
    assert d1["devices_created"] == 2
    assert d1["devices_updated"] == 0
    assert d1["points_created"] == 3
    assert d1["points_updated"] == 0

    # 验证事件日志与可控标志
    ev = db.query_one("SELECT * FROM event_log WHERE code='SCADA_POINTS_IMPORT' ORDER BY id DESC LIMIT 1")
    assert ev is not None
    dev_b = db.query_one("SELECT * FROM device WHERE name='B-AHU-301'")
    assert dev_b is not None and int(dev_b["is_controllable"]) == 1

    # 5. 幂等重复导入：不新增重复设备/点位，全部走更新
    r_imp2 = c_l3.post("/api/scada/points/import", json={"csv_text": good_csv, "dry_run": False})
    assert r_imp2.status_code == 200
    d2 = r_imp2.json()["data"]
    assert d2["devices_created"] == 0
    assert d2["devices_updated"] == 2
    assert d2["points_created"] == 0
    assert d2["points_updated"] == 3
    assert int(db.query_one("SELECT COUNT(*) AS c FROM device")["c"]) == 2
    assert int(db.query_one("SELECT COUNT(*) AS c FROM point")["c"]) == 3


def test_schedule_crud_permissions_and_validation(isolated_db: Any) -> None:
    """验证排程 CRUD 权限边界（L1 拒 / L2 通）与参数校验。"""
    _prepare_admin()
    _create_user("viewer_l1", "ViewPass!2026", level=1)
    _create_user("op_l2", "OpPass!2026", level=2)

    c_l1 = _login_client("viewer_l1", "ViewPass!2026")
    c_l2 = _login_client("op_l2", "OpPass!2026")

    # L1 只读放行，写接口 403
    assert c_l1.get("/api/scada/schedules").status_code == 200
    assert c_l1.post(
        "/api/scada/schedules",
        json={"name": "A栋早启", "building_code": "A"},
    ).status_code == 403

    # L2 参数校验拦截
    for bad_payload in (
        {"name": "坏时间", "building_code": "A", "time_hhmm": "25:00"},
        {"name": "坏动作", "building_code": "A", "action": "restart"},
        {"name": "坏错峰", "building_code": "A", "stagger_sec": 61},
        {"name": "坏星期", "building_code": "A", "weekdays": "1,8"},
        {"name": "坏类型", "building_code": "A", "equipment_types": "ahu,not_exist"},
    ):
        r_bad = c_l2.post("/api/scada/schedules", json=bad_payload)
        assert r_bad.status_code == 400, f"应拦截非法排程参数: {bad_payload}"

    # L2 正常创建
    r_create = c_l2.post(
        "/api/scada/schedules",
        json={
            "name": "A栋2F早班错峰开机",
            "building_code": "a",
            "floor_no": "2F",
            "equipment_types": "ahu,ah",
            "action": "start",
            "time_hhmm": "07:45",
            "weekdays": "5,1,3,2,4",
            "stagger_sec": 10,
            "is_enabled": 1,
        },
    )
    assert r_create.status_code == 200, r_create.text
    created = r_create.json()["data"]
    sid = int(created["id"])
    assert created["building_code"] == "A"
    assert created["weekdays"] == "1,2,3,4,5"
    assert created["created_by"] == "op_l2"

    # 列表查询
    r_list = c_l1.get("/api/scada/schedules")
    assert r_list.status_code == 200
    assert len(r_list.json()["data"]["items"]) == 1

    # L1 改/删/run-now 均 403
    assert c_l1.put(f"/api/scada/schedules/{sid}", json={"is_enabled": 0}).status_code == 403
    assert c_l1.delete(f"/api/scada/schedules/{sid}").status_code == 403
    assert c_l1.post(f"/api/scada/schedules/{sid}/run-now").status_code == 403

    # L2 更新
    r_upd = c_l2.put(
        f"/api/scada/schedules/{sid}",
        json={"time_hhmm": "08:15", "is_enabled": 0, "stagger_sec": 5},
    )
    assert r_upd.status_code == 200
    updated = r_upd.json()["data"]
    assert updated["time_hhmm"] == "08:15"
    assert int(updated["is_enabled"]) == 0
    assert int(updated["stagger_sec"]) == 5

    # L2 删除
    r_del = c_l2.delete(f"/api/scada/schedules/{sid}")
    assert r_del.status_code == 200
    assert c_l2.get("/api/scada/schedules").json()["data"]["items"] == []


def test_schedule_run_now_and_background_due_execution(isolated_db: Any) -> None:
    """验证 run-now 错峰控制模拟设备、回写 last_run_at/last_result 与审计日志，以及后台同分钟去重。"""
    _prepare_admin()
    ensure_scada_baseline()
    _create_user("op_l2", "OpPass!2026", level=2)
    c_l2 = _login_client("op_l2", "OpPass!2026")

    # 创建针对 A 栋 2F AHU 的停机排程
    r_create = c_l2.post(
        "/api/scada/schedules",
        json={
            "name": "A栋2F晚间停机",
            "building_code": "A",
            "floor_no": "2F",
            "equipment_types": "ahu",
            "action": "stop",
            "time_hhmm": "22:30",
            "weekdays": "1,2,3,4,5",
            "stagger_sec": 8,
            "is_enabled": 1,
        },
    )
    assert r_create.status_code == 200
    sid = int(r_create.json()["data"]["id"])

    # 立即执行（stagger_override_sec=0 加速测试）
    r_run = c_l2.post(
        f"/api/scada/schedules/{sid}/run-now",
        json={"stagger_override_sec": 0},
    )
    assert r_run.status_code == 200, r_run.text
    res = r_run.json()["data"]
    assert res["total"] >= 1
    assert res["succeeded"] == res["total"]
    assert res["failed"] == 0
    assert res["operator"] == "op_l2"
    assert all(item["status"] == "SUCCESS" for item in res["details"])

    # 校验 floor_schedule 已回写 last_run_at / last_result
    sched_row = db.query_one("SELECT * FROM floor_schedule WHERE id=?", (sid,))
    assert sched_row is not None
    assert sched_row["last_run_at"] != ""
    assert "停止" in sched_row["last_result"]

    # 校验控制指令审计表与事件日志
    ctrl_logs = db.query(
        "SELECT * FROM control_command_log WHERE operator='op_l2' ORDER BY id DESC"
    )
    assert len(ctrl_logs) >= res["total"]
    assert ctrl_logs[0]["status"] == "SUCCESS"
    assert float(ctrl_logs[0]["write_value"]) == 0.0

    ev = db.query_one(
        "SELECT * FROM event_log WHERE code='SCADA_SCHEDULE_RUN' AND ref_id=? ORDER BY id DESC LIMIT 1",
        (sid,),
    )
    assert ev is not None

    # 验证后台调度循环按星期与 HH:MM 触发，且同分钟不重复触发
    r_auto = c_l2.post(
        "/api/scada/schedules",
        json={
            "name": "A栋2F自动开机",
            "building_code": "A",
            "floor_no": "2F",
            "equipment_types": "ahu",
            "action": "start",
            "time_hhmm": "08:00",
            "weekdays": "1",
            "stagger_sec": 0,
            "is_enabled": 1,
        },
    )
    assert r_auto.status_code == 200
    auto_id = int(r_auto.json()["data"]["id"])

    # 2026-11-30 是星期一 (isoweekday == 1)
    monday_0800 = datetime(2026, 11, 30, 8, 0, 10)
    t1 = asyncio.run(api_phase4._run_due_schedules_once(now=monday_0800))
    assert t1 == 1

    # 将 last_run_at 模拟为该分钟已执行，同分钟再次扫描不应重复触发
    db.execute(
        "UPDATE floor_schedule SET last_run_at=? WHERE id=?",
        ("2026-11-30 08:00:10", auto_id),
    )
    t2 = asyncio.run(api_phase4._run_due_schedules_once(now=datetime(2026, 11, 30, 8, 0, 45)))
    assert t2 == 0
