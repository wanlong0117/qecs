"""Phase 1.1 专项验证：Schema v15 增量升级、L0~L4 五级权限、报警 ACK 闭环、控制安全闸。"""
from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
import pytest

import auth
import control
import db
import main
import migrations
from alert import AlertEngine


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app),
        base_url="http://testserver",
    )


async def _login(client: httpx.AsyncClient, password: str = "NewPass123!", username: str = "") -> httpx.Response:
    payload: dict[str, Any] = {"password": password}
    if username:
        payload["username"] = username
    return await client.post("/api/login", json=payload)


def _prepare_admin(isolated_db: Any) -> str:
    """将默认密码改为非默认密码以通过强制改密闸门。"""
    new_pw = "AdminPass123!"
    resp = auth.change_password(auth.DEFAULT_PASSWORD, new_pw)
    assert resp.status_code == 200
    return new_pw


def test_v15_migration_columns_and_tables(isolated_db: Any) -> None:
    """v15/v16 迁移幂等，node/device/point/alert_state 新列与 user_account/scada_view/floor_schedule 表齐全。"""
    conn = db.get_conn()
    assert migrations.SCHEMA_VERSION == 17
    assert migrations.current_version(conn) == 17

    # 幂等重跑 v15/v16
    db.execute("DELETE FROM schema_version WHERE version>=15")
    assert migrations.apply_migrations(conn) == 3
    assert migrations.current_version(conn) == 17

    node_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(node)").fetchall()}
    assert {"building_code", "floor_no", "sort_order", "map_image_path", "map_width", "map_height"} <= node_cols

    dev_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(device)").fetchall()}
    assert {"equipment_type", "building_node_id", "floor_node_id", "template_id", "pos_x", "pos_y", "options_json"} <= dev_cols

    pt_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(point)").fetchall()}
    assert {"semantic_role", "display_decimals", "mode_point_id", "min_write_level", "is_critical_control"} <= pt_cols

    st_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(alert_state)").fetchall()}
    assert {"ack_status", "ack_by", "ack_at", "ack_note"} <= st_cols

    tables = {
        str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert {"user_account", "scada_view", "floor_schedule"} <= tables


def test_rbac_user_crud_and_session_info(isolated_db: Any) -> None:
    """多级用户管理 CRUD、密码哈希不外泄、会话信息与只读 Token 权限边界。"""
    admin_pw = _prepare_admin(isolated_db)

    async def scenario() -> None:
        async with _client() as client:
            # 1. 未登录 session
            s0 = (await client.get("/api/session")).json()["data"]
            assert s0["authenticated"] is False
            assert s0["username"] == ""
            assert s0["level"] == 0

            # 2. 兼容原单口令登录 -> admin, L4
            r = await _login(client, admin_pw)
            assert r.status_code == 200
            s_admin = (await client.get("/api/session")).json()["data"]
            assert s_admin["authenticated"] is True
            assert s_admin["username"] == "admin"
            assert s_admin["level"] == 4

            # 3. 创建 L0 观摩、L1 值班员、L2 操作员
            bad = await client.post("/api/users", json={"username": "admin", "password": "pw1", "level": 4})
            assert bad.status_code == 400

            u0 = await client.post("/api/users", json={"username": "viewer", "password": "pw0", "display_name": "观摩", "level": 0})
            assert u0.status_code == 200
            assert "password_hash" not in u0.json()["data"]

            u1 = await client.post("/api/users", json={"username": "duty", "password": "pw1", "display_name": "值班员", "level": 1})
            assert u1.status_code == 200

            u2 = await client.post("/api/users", json={"username": "op1", "password": "pw2", "display_name": "操作员", "level": 2})
            assert u2.status_code == 200
            u2_id = u2.json()["data"]["id"]

            # 列表不泄露 password_hash
            lst = (await client.get("/api/users")).json()["data"]["items"]
            assert len(lst) == 3
            assert all("password_hash" not in item for item in lst)

            # 更新用户
            upd = await client.put(f"/api/users/{u2_id}", json={"display_name": "高级操作员", "level": 3, "password": "pw2_new"})
            assert upd.status_code == 200
            assert upd.json()["data"]["level"] == 3
            assert upd.json()["data"]["display_name"] == "高级操作员"

            # 签发只读 Token 验证 GET /api/session 与 /api/users 拦截
            tok = (await client.post("/api/token", json={"label": "ro"})).json()["data"]["token"]
            s_tok = (await client.get("/api/session", headers={"Authorization": f"Bearer {tok}"})).json()["data"]
            assert s_tok["authenticated"] is True
            assert s_tok["username"] == "token"
            assert s_tok["level"] == 0
            assert (await client.get("/api/users", headers={"Authorization": f"Bearer {tok}"})).status_code == 403

            # 登出并用 op1 新密码登录
            await client.post("/api/logout")
            assert (await _login(client, "pw2", username="op1")).status_code == 401
            assert (await _login(client, "pw2_new", username="op1")).status_code == 200
            s_op = (await client.get("/api/session")).json()["data"]
            assert s_op["username"] == "op1"
            assert s_op["level"] == 3

            # 非 L4 不能管理用户
            assert (await client.get("/api/users")).status_code == 403

            # 切回 admin 删除 op1
            await client.post("/api/logout")
            assert (await _login(client, admin_pw, username="admin")).status_code == 200
            assert (await client.delete(f"/api/users/{u2_id}")).status_code == 200
            assert (await _login(client, "pw2_new", username="op1")).status_code == 401

    _run(scenario())


def test_alert_ack_loop_and_refire_reset(isolated_db: Any) -> None:
    """报警 ACK（单条 + 一键确认）、L0 拦截、复发重置 UNACK。"""
    # 只取副作用（改掉默认密码以通过强制改密闸门），返回值本用例不用
    _prepare_admin(isolated_db)
    now = int(time.time())
    rule_id = db.execute(
        "INSERT INTO alert_rule (rule_type, name, severity, suppress_sec, notify_recovery, is_enabled, created_at, updated_at) "
        "VALUES ('device_offline', '设备离线测试', 'warn', 60, 1, 1, ?, ?)",
        (now, now),
    )
    st1 = db.execute(
        "INSERT INTO alert_state (rule_id, target_key, state, first_fired_at, last_fired_at, updated_at) "
        "VALUES (?, 'device:1', 'firing', ?, ?, ?)",
        (rule_id, now, now, now),
    )
    st2 = db.execute(
        "INSERT INTO alert_state (rule_id, target_key, state, first_fired_at, last_fired_at, updated_at) "
        "VALUES (?, 'device:2', 'firing', ?, ?, ?)",
        (rule_id, now, now, now),
    )

    # 建 L0 和 L1 账号
    db.execute(
        "INSERT INTO user_account (username, password_hash, level) VALUES ('viewer0', ?, 0)",
        (auth.hash_password("pw0"),),
    )
    db.execute(
        "INSERT INTO user_account (username, password_hash, level) VALUES ('duty1', ?, 1)",
        (auth.hash_password("pw1"),),
    )

    async def scenario() -> None:
        async with _client() as client:
            # L0 被拒 403
            assert (await _login(client, "pw0", username="viewer0")).status_code == 200
            assert (await client.post("/api/alert/ack", json={"state_id": st1, "ack_note": "try"})).status_code == 403
            assert (await client.post("/api/alert/ack-all")).status_code == 403

            # L1 确认单条（按 state_id）
            await client.post("/api/logout")
            assert (await _login(client, "pw1", username="duty1")).status_code == 200
            r1 = await client.post("/api/alert/ack", json={"state_id": st1, "ack_note": "已派人巡检"})
            assert r1.status_code == 200
            d1 = r1.json()["data"]
            assert d1["ack_status"] == "ACK"
            assert d1["ack_by"] == "duty1"
            assert d1["ack_at"] != ""
            assert d1["ack_note"] == "已派人巡检"

            # GET /api/alert/state 包含 ACK 字段
            states = (await client.get("/api/alert/state")).json()["data"]["items"]
            by_id = {s["id"]: s for s in states}
            assert by_id[st1]["ack_status"] == "ACK"
            assert by_id[st1]["ack_by"] == "duty1"
            assert by_id[st2]["ack_status"] == "UNACK"

            # 一键确认剩余 firing+UNACK（只应确认 st2 共 1 条）
            r_all = await client.post("/api/alert/ack-all", json={"ack_note": "批量确认"})
            assert r_all.status_code == 200
            assert r_all.json()["data"]["acked"] == 1

            # 模拟恢复后再次触发 -> ack_status 重置为 UNACK
            db.execute("UPDATE alert_state SET state='resolved' WHERE id=?", (st1,))
            engine = AlertEngine()
            rule = dict(db.query_one("SELECT * FROM alert_rule WHERE id=?", (rule_id,)))
            row = dict(db.query_one("SELECT * FROM alert_state WHERE id=?", (st1,)))
            engine._transition_firing(rule, row, rule_id, "device:1", "设备离线", "离线 120s", now + 100, 60)
            after = db.query_one("SELECT * FROM alert_state WHERE id=?", (st1,))
            assert after["state"] == "firing"
            assert after["ack_status"] == "UNACK"
            assert after["ack_by"] == ""
            assert after["ack_at"] == ""
            assert after["ack_note"] == ""

            # 按 rule_id + target_key 再次确认
            r2 = await client.post("/api/alert/ack", json={"rule_id": rule_id, "target_key": "device:1", "ack_note": "二次确认"})
            assert r2.status_code == 200
            assert r2.json()["data"]["ack_status"] == "ACK"
            assert r2.json()["data"]["ack_by"] == "duty1"

    _run(scenario())


def test_control_level_gate_operator_binding_and_local_mode_interlock(isolated_db: Any) -> None:
    """控制安全闸：分级权限校验、operator 强制绑定会话用户名、本地模式(mode_point_id=0)拦截。"""
    _prepare_admin(isolated_db)
    dev_id = db.execute(
        "INSERT INTO device (name, protocol, host, port, is_enabled, is_controllable) "
        "VALUES ('PLC-1', 'siemens_s7', '127.0.0.1', 102, 1, 1)"
    )
    mode_pt_id = db.execute(
        "INSERT INTO point (name, device_id, slave_id, func_code, reg_offset, reg_count, data_type, area_code, db_number, bit_offset) "
        "VALUES ('手自动模式', ?, 1, 0, 0, 1, 'bool', 'DB', 1, 0)",
        (dev_id,),
    )
    ctrl_pt_id = db.execute(
        "INSERT INTO point (name, device_id, slave_id, func_code, reg_offset, reg_count, data_type, "
        "area_code, db_number, bit_offset, is_writable, write_min_val, write_max_val, mode_point_id, min_write_level) "
        "VALUES ('阀门开度', ?, 1, 0, 4, 4, 'f32', 'DB', 1, 0, 1, 0.0, 100.0, ?, 2)",
        (dev_id, mode_pt_id),
    )

    db.execute(
        "INSERT INTO user_account (username, password_hash, level) VALUES ('duty1', ?, 1)",
        (auth.hash_password("pw1"),),
    )
    db.execute(
        "INSERT INTO user_account (username, password_hash, level) VALUES ('op2', ?, 2)",
        (auth.hash_password("pw2"),),
    )

    now = int(time.time())
    # 模式点为 0（现场本地模式 Local）
    db.execute(
        "INSERT INTO reading_latest (point_id, ts, value, quality) VALUES (?, ?, 0.0, 0)",
        (mode_pt_id, now),
    )

    async def scenario() -> None:
        async with _client() as client:
            # 1. L1 写入 min_write_level=2 的点 -> 403
            assert (await _login(client, "pw1", username="duty1")).status_code == 200
            r_low = await client.post(
                "/api/control/write",
                json={"device_id": dev_id, "point_id": ctrl_pt_id, "value": 50.0, "operator": "spoofed"},
            )
            assert r_low.status_code == 403
            assert "L2" in r_low.json()["error"]

            # 2. L2 写入，但当前处于本地模式(0) -> 400 拦截
            await client.post("/api/logout")
            assert (await _login(client, "pw2", username="op2")).status_code == 200
            r_local = await client.post(
                "/api/control/write",
                json={"device_id": dev_id, "point_id": ctrl_pt_id, "value": 50.0, "operator": "spoofed"},
            )
            assert r_local.status_code == 400
            assert "设备当前处于现场本地模式，禁止远程写入" in r_local.json()["error"]

            # 3. 切为远程模式(1) -> L2 写入成功，且审计日志 operator 强制为真实会话用户名 op2
            db.execute("UPDATE reading_latest SET value=1.0 WHERE point_id=?", (mode_pt_id,))
            r_ok = await client.post(
                "/api/control/write",
                json={"device_id": dev_id, "point_id": ctrl_pt_id, "value": 50.0, "operator": "spoofed"},
            )
            assert r_ok.status_code == 200
            assert r_ok.json()["data"]["status"] == "SUCCESS"
            log_row = db.query_one("SELECT operator FROM control_command_log ORDER BY id DESC LIMIT 1")
            assert log_row is not None
            assert log_row["operator"] == "op2"

    _run(scenario())

    # 4. 直接调用 execute_control 未传 user_level 时默认 4（向后兼容）
    res = _run(control.execute_control(device_id=dev_id, point_id=ctrl_pt_id, value=60.0, operator="unit"))
    assert res["status"] == "SUCCESS"
