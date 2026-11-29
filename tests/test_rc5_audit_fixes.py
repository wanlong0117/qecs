"""v2.0.0-rc5 深度审计修复回归集：控制回读安全闭环、QMS 核算边界、归档防注入与升级脚本守卫。"""
from __future__ import annotations

import asyncio
import csv
from pathlib import Path
from typing import Any

import httpx
import pytest

import archive
import auth
import control
import db
import main
import qms
import settings
from helpers import create_device, create_meter, create_node, create_point, link_point, run
from siemens_s7 import S7Error


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://qecs")


async def _login(client: httpx.AsyncClient) -> None:
    resp = await client.post("/api/login", json={"password": "ems2026"})
    assert resp.status_code == 200, resp.text


def _s7_controllable_device(name: str = "S7-产线PLC") -> int:
    return int(db.execute(
        "INSERT INTO device (name, protocol, host, port, s7_cpu_type, s7_rack, s7_slot, "
        "is_enabled, is_controllable) VALUES (?,?,?,?,?,?,?,1,1)",
        (name, "siemens_s7", "192.0.2.50", 102, "S71200", 0, 1),
    ))


def _s7_writable_point(
    device_id: int,
    *,
    name: str = "压力设定",
    data_type: str = "u16",
    reg_offset: int = 0,
    reg_count: int = 2,
    scale: float = 1.0,
    w_min: float = 0.0,
    w_max: float = 1000.0,
) -> int:
    return int(db.execute(
        "INSERT INTO point (name, device_id, slave_id, func_code, reg_offset, reg_count, "
        "data_type, byte_order, scale, offset_const, area_code, db_number, bit_offset, "
        "is_enabled, is_writable, write_min_val, write_max_val) "
        "VALUES (?,?,1,0,?,?,?,'ABCD',?,0.0,'DB',1,0,1,1,?,?)",
        (name, device_id, reg_offset, reg_count, data_type, scale, w_min, w_max),
    ))


# ------------------------------------------------------------------ P0-BE-1 控制回读闭环


def test_is_matched_catches_scaled_integer_mismatch_and_allows_large_f32() -> None:
    """定点数（u16, scale=0.01）回读未变时必须判不匹配；大数值 f32 允许 IEEE-754 舍入误差。"""
    # 旧缺陷：0.10 MPa 改写 0.45 MPa 失败仍回读 0.10，int(round) 判 0 == 0 为 True
    assert control._is_matched("u16", 0.45, 0.10, scale=0.01) is False
    assert control._is_matched("u16", 0.45, 0.45, scale=0.01) is True
    assert control._is_matched("s16", 25.4, 25.0, scale=0.1) is False
    assert control._is_matched("s16", 25.4, 25.4, scale=0.1) is True
    # IEEE-754 f32 在百万量级的单步精度约 0.0625，不应被固定 0.01 误杀
    assert control._is_matched("f32", 1_000_000.03, 1_000_000.0) is True
    assert control._is_matched("f32", 1_000_000.0, 1_000_500.0) is False
    assert control._is_matched("bool", 1.0, 1.0) is True
    assert control._is_matched("bool", 1.0, 0.0) is False


def test_bool_point_rejects_non_binary_write_before_touching_plc(ready_db) -> None:
    """BOOL 点位写入 2 应在前置校验拦截，不能先把 PLC 线圈置 1 再报回读不一致。"""
    dev = _s7_controllable_device()
    pt = _s7_writable_point(dev, name="启停线圈", data_type="bool", reg_count=1, w_min=0.0, w_max=5.0)
    dev_row = dict(db.query_one("SELECT * FROM device WHERE id=?", (dev,)))
    pt_row = dict(db.query_one("SELECT * FROM point WHERE id=?", (pt,)))
    with pytest.raises(ValueError, match="BOOL"):
        control.validate_control_request(dev_row, pt_row, 2.0)


def test_live_s7_execute_control_covers_success_mismatch_timeout_and_error(ready_db, monkeypatch) -> None:
    """覆盖 live 模式下 S7 真实写入分支：匹配成功 / 回读不符 FAILED / 超时 TIMEOUT / S7Error。"""
    cfg = auth.load_config()
    cfg["data_mode"] = "live"
    auth.save_config(cfg)

    dev = _s7_controllable_device()
    pt = _s7_writable_point(dev, data_type="u16", scale=0.01, w_min=0.0, w_max=2.0)

    mode_state = {"mode": "ok"}

    class _StubS7Client:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def write_and_readback(self, point: dict[str, Any], value: float, delay: float) -> float:
            if mode_state["mode"] == "ok":
                return value
            if mode_state["mode"] == "mismatch":
                return 0.10  # 模拟 PLC 拒写仍停在 0.10 MPa
            if mode_state["mode"] == "timeout":
                await asyncio.sleep(0.2)
                return value
            raise S7Error("CPU : Item not available")

    monkeypatch.setattr(control, "SiemensS7Client", _StubS7Client)

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            # 1) 回读一致 -> 200 SUCCESS
            r_ok = await client.post(
                "/api/control/write",
                json={"device_id": dev, "point_id": pt, "value": 0.45, "operator": "eng1"},
            )
            assert r_ok.status_code == 200, r_ok.text
            assert r_ok.json()["data"]["status"] == "SUCCESS"

            # 2) 定点数回读不一致 -> 400 FAILED（绝不能静默混过）
            mode_state["mode"] = "mismatch"
            r_mis = await client.post(
                "/api/control/write",
                json={"device_id": dev, "point_id": pt, "value": 0.45, "operator": "eng1"},
            )
            assert r_mis.status_code == 400
            assert "回读校验不一致" in r_mis.json()["error"]

            # 3) 超时 -> 400 TIMEOUT
            mode_state["mode"] = "timeout"
            monkeypatch.setattr(control, "CONTROL_TIMEOUT_SEC", 0.03)
            r_to = await client.post(
                "/api/control/write",
                json={"device_id": dev, "point_id": pt, "value": 0.45, "operator": "eng1"},
            )
            assert r_to.status_code == 400
            assert "超时" in r_to.json()["error"]

            # 4) 驱动异常 -> 400 FAILED
            mode_state["mode"] = "s7err"
            monkeypatch.setattr(control, "CONTROL_TIMEOUT_SEC", 5.0)
            r_err = await client.post(
                "/api/control/write",
                json={"device_id": dev, "point_id": pt, "value": 0.45, "operator": "eng1"},
            )
            assert r_err.status_code == 400
            assert "Item not available" in r_err.json()["error"]

            # 5) 日志查询按设备过滤
            logs_resp = await client.get("/api/control/logs", params={"device_id": dev, "limit": 10})
            assert logs_resp.status_code == 200
            statuses = [item["status"] for item in logs_resp.json()["data"]]
            assert {"SUCCESS", "FAILED", "TIMEOUT"} <= set(statuses)

    run(scenario())


# ------------------------------------------------------------------ P1-BE-1 QMS 批次核算与曲线


def test_qms_energy_rollover_silent_window_and_outage_bound(ready_db) -> None:
    """验证批次耗电量：正常差值、电表翻转补偿、窗口断采返回 None（不谎报 0）、长断采不串历史账。"""
    node = create_node("注塑线")
    dev = create_device()
    db.execute("UPDATE device SET node_id=? WHERE id=?", (node, dev))
    pt_e = create_point(dev, name="注塑总表读数")
    pt_t = create_point(dev, name="料筒温度", reg_offset=10)
    meter = create_meter(node, name="注塑电表")
    db.execute("UPDATE meter SET max_reading_kwh=1000.0 WHERE id=?", (meter,))
    link_point(meter, pt_e, role="reading")

    # 场景 A：电表在窗口内完全无读数（仅 3 天前有一条 500 kWh）-> 应为 None 而非 0.0
    t0 = 1_767_200_000
    db.execute("INSERT INTO reading (point_id, ts, value, quality) VALUES (?,?,500.0,0)", (pt_e, t0 - 250_000))
    assert qms._compute_meter_energy_kwh(meter, t0, t0 + 3600) is None

    # 场景 B：断采 3 天后在批次中途恢复（t0+600 读到 900.0，t0+3000 读到 912.5）-> 只算窗口内 12.5 kWh
    db.execute("INSERT INTO reading (point_id, ts, value, quality) VALUES (?,?,900.0,0)", (pt_e, t0 + 600))
    db.execute("INSERT INTO reading (point_id, ts, value, quality) VALUES (?,?,912.5,0)", (pt_e, t0 + 3000))
    assert qms._compute_meter_energy_kwh(meter, t0, t0 + 3600) == pytest.approx(12.5)

    # 场景 C：满量程 1000.0 翻转（期初前 5 分钟 995.0 -> 期末 8.5 => 13.5 kWh）
    t1 = t0 + 10_000
    db.execute("INSERT INTO reading (point_id, ts, value, quality) VALUES (?,?,995.0,0)", (pt_e, t1 - 300))
    db.execute("INSERT INTO reading (point_id, ts, value, quality) VALUES (?,?,8.5,0)", (pt_e, t1 + 1800))
    db.execute("INSERT INTO reading (point_id, ts, value, quality) VALUES (?,?,215.0,0)", (pt_t, t1 + 600))
    db.execute("INSERT INTO reading (point_id, ts, value, quality) VALUES (?,?,218.5,0)", (pt_t, t1 + 1200))

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            c_resp = await client.post("/api/qms/batches", json={
                "batch_no": "B-ROLL-01",
                "product_code": "GEAR-A",
                "node_id": node,
                "meter_id": meter,
                "plan_qty": 100,
                "start_ts": t1,
            })
            assert c_resp.status_code == 200, c_resp.text
            bid = c_resp.json()["data"]["id"]

            f_resp = await client.post(f"/api/qms/batches/{bid}/finish", json={
                "actual_qty": 100,
                "defect_qty": 0,
                "end_ts": t1 + 1800,
            })
            assert f_resp.status_code == 200, f_resp.text
            summary = f_resp.json()["data"]
            assert summary["energy_kwh"] == pytest.approx(13.5)
            assert summary["unit_energy_kwh"] == pytest.approx(0.135)
            assert summary["yield_rate_pct"] == pytest.approx(100.0)

            # 重复结单必须被 400 拒绝，保护已定稿台账
            dup_finish = await client.post(f"/api/qms/batches/{bid}/finish", json={
                "actual_qty": 50,
                "defect_qty": 10,
                "end_ts": t1 + 1900,
            })
            assert dup_finish.status_code == 400

            # 工艺曲线接口验证（默认取节点下点位 + 指定 point_ids）
            curve_all = await client.get(f"/api/qms/batches/{bid}/curve")
            assert curve_all.status_code == 200
            series_all = curve_all.json()["data"]["series"]
            assert any(s["point_id"] == pt_t and len(s["samples"]) == 2 for s in series_all)

            curve_one = await client.get(f"/api/qms/batches/{bid}/curve", params={"point_ids": str(pt_t)})
            assert curve_one.status_code == 200
            assert [s["point_id"] for s in curve_one.json()["data"]["series"]] == [pt_t]

    run(scenario())


# ------------------------------------------------------------------ 归档 CSV 防注入与升级脚本


def test_archive_neutralizes_spreadsheet_formula_injection(ready_db, tmp_path, monkeypatch) -> None:
    """归档 CSV 被 Excel 打开时，以 =/+/@ 开头的文本必须前置单引号，数字与 NULL 保持原义。"""
    monkeypatch.setattr(settings, "LOG_DIR", tmp_path / "logs")
    node = create_node("防注入产线")
    bid = int(db.execute(
        "INSERT INTO qms_batch (batch_no, product_code, node_id, start_ts, end_ts, status, remark) "
        "VALUES ('B-CSV-1', '+CMD|calc', ?, 1767225600, 1767229200, 'COMPLETED', '=HYPERLINK(\"x\")')",
        (node,),
    ))
    with db.transaction() as conn:
        _rows, path = archive.archive_rows(conn, "qms_batch", "id=?", (bid,), "csvsafe")
    assert path is not None and path.is_file()
    with path.open(encoding="utf-8-sig", newline="") as fh:
        row = next(csv.DictReader(fh))
    assert row["product_code"].startswith("'+")
    assert row["remark"].startswith("'=")
    assert row["meter_id"] == ""


def test_upgrade_script_self_elevation_and_wal_backup_guards() -> None:
    """upgrade-service.bat 自提权必须走 $env:SRC 防空格与尾反斜杠拆参，且备份包含 -wal。"""
    bat = (Path(settings.__file__).resolve().parent / "scripts" / "windows" / "upgrade-service.bat").read_text(
        encoding="ascii"
    )
    uac_raw = bat.split("rem --- UAC", 1)[1].split("echo [energy-ems] upgrading", 1)[0]
    uac_code = "\n".join(
        line for line in uac_raw.splitlines() if not line.lstrip().lower().startswith("rem")
    )
    assert "'%SELF%'" in uac_code and "$env:SRC" in uac_code
    assert "TrimEnd" in uac_code
    assert "-PassThru" in uac_code and "$p.ExitCode" in uac_code
    assert "'/src:%SRC%'" not in uac_code

    backup_block = bat.split("rem --- 2. backup", 1)[1].split("rem --- 3. replace", 1)[0]
    assert "energy.db-wal" in backup_block
    assert "energy.db-shm" in backup_block
