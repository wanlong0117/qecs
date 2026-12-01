"""SCADA Phase 3.1 测试：Modbus TCP 远程写回读闭环 + 全部 16 大类设备仿真 + L2 空压站聚合 + 架构拓扑增强。"""
from __future__ import annotations

import asyncio
import random
import struct
import time

import pytest
from fastapi.testclient import TestClient

import auth
import control
import db
import main
from modbus import (
    ModbusError,
    ModbusExceptionResponse,
    ModbusTCPClient,
    decode,
    encode_register_value,
)
from scripts import clear_demo
from simulator_scada_addon import (
    PHASE2_DEVICES_SPECS,
    PHASE3_DEVICES_SPECS,
    ensure_scada_baseline,
    tick_scada_simulation,
)


def _login_client(username: str = "admin", password: str = auth.DEFAULT_PASSWORD) -> TestClient:
    client = TestClient(main.app)
    resp = client.post("/api/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return client


# ------------------------------------------------------------------ 1. Modbus TCP 编码与组帧/解析


def test_encode_register_value_all_types_and_byte_orders():
    """验证 encode_register_value 覆盖 bool/u16/i16/u32/i32/f32、字节序与 scale/offset 互逆。"""
    assert encode_register_value(1, "bool") == [1]
    assert encode_register_value(0, "bool") == [0]
    assert encode_register_value(12.5, "u16", scale=0.1, offset=0.0) == [125]
    assert encode_register_value(25.0, "uint16", scale=0.5, offset=5.0) == [40]
    assert encode_register_value(-15.0, "i16", scale=0.5, offset=0.0) == [0xFFE2]

    # u32 / i32 往返解码校验
    for dt_enc, dt_dec, val in (
        ("u32", "u32", 70000.0),
        ("int32", "s32", -123456.0),
        ("f32", "f32", 22.75),
        ("float32", "f32", -42.5),
    ):
        for order_enc, order_dec in (("big", "ABCD"), ("little", "DCBA"), ("cdab", "CDAB"), ("badc", "BADC")):
            regs = encode_register_value(val, dt_enc, byte_order=order_enc, scale=1.0, offset=0.0)
            assert len(regs) == 2
            decoded, quality = decode(regs, {"data_type": dt_dec, "byte_order": order_dec})
            assert quality == 0
            assert decoded == pytest.approx(val, abs=1e-4)

    # 越界 / 非法类型 / scale=0 必须抛 ModbusError
    with pytest.raises(ModbusError):
        encode_register_value(70000, "u16")
    with pytest.raises(ModbusError):
        encode_register_value(-40000, "i16")
    with pytest.raises(ModbusError):
        encode_register_value(2, "bool")
    with pytest.raises(ModbusError):
        encode_register_value(10, "unknown_type")
    with pytest.raises(ModbusError):
        encode_register_value(10, "u16", scale=0.0)
    with pytest.raises(ModbusError):
        encode_register_value(10, "u16", byte_order="INVALID")


def test_modbus_tcp_write_frame_build_and_parse():
    """验证 FC05/FC06/FC16 组帧与 parse_write_response（正常回显、异常码、事务号校验）。"""
    cli = ModbusTCPClient("127.0.0.1", 502)

    # FC05 ON / OFF
    f5_on = cli.build_write_single_coil(1, 10, True, tx_id=0x0011)
    assert f5_on == struct.pack(">HHHBBHH", 0x0011, 0, 6, 1, 5, 10, 0xFF00)
    parsed5 = cli.parse_write_response(f5_on, expected_func=5, expected_tx_id=0x0011)
    assert parsed5["address"] == 10 and parsed5["value"] == 0xFF00

    f5_off = cli.build_write_single_coil(1, 10, False, tx_id=0x0012)
    assert struct.unpack(">H", f5_off[-2:])[0] == 0x0000

    # FC06 单字写
    f6 = cli.build_write_single_register(2, 100, 0x1234, tx_id=0x0022)
    assert f6 == struct.pack(">HHHBBHH", 0x0022, 0, 6, 2, 6, 100, 0x1234)
    parsed6 = cli.parse_write_response(f6, expected_func=6, expected_tx_id=0x0022)
    assert parsed6["address"] == 100 and parsed6["value"] == 0x1234

    # FC16 多字写 + 响应解析
    f16 = cli.build_write_multiple_registers(3, 200, [0x41B4, 0x0000], tx_id=0x0033)
    assert f16[:7] == struct.pack(">HHHB", 0x0033, 0, 11, 3)
    assert f16[7:] == struct.pack(">BHHBHH", 0x10, 200, 2, 4, 0x41B4, 0x0000)
    resp16 = struct.pack(">HHHBBHH", 0x0033, 0, 6, 3, 0x10, 200, 2)
    parsed16 = cli.parse_write_response(resp16, expected_func=16, expected_tx_id=0x0033)
    assert parsed16["address"] == 200 and parsed16["value"] == 2

    # 异常码（func | 0x80）
    exc_frame = struct.pack(">HHHBBB", 0x0044, 0, 3, 1, 0x86, 0x02)
    with pytest.raises(ModbusExceptionResponse):
        cli.parse_write_response(exc_frame, expected_func=6, expected_tx_id=0x0044)

    # 事务号不匹配
    with pytest.raises(ModbusError):
        cli.parse_write_response(f6, expected_func=6, expected_tx_id=0x9999)


# ------------------------------------------------------------------ 2. Mock Modbus TCP Server 端到端闭环


class _MockModbusTCPServer:
    """最小内存 Modbus TCP 从站，支持 FC01/FC03/FC05/FC06/FC16。"""

    def __init__(self) -> None:
        self.coils: dict[int, int] = {}
        self.regs: dict[int, int] = {}
        self.server: asyncio.AbstractServer | None = None
        self.port: int = 0

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        sock = self.server.sockets[0]
        self.port = int(sock.getsockname()[1])

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()
            self.server = None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                try:
                    header = await reader.readexactly(7)
                except asyncio.IncompleteReadError:
                    break
                tx, proto, length, unit = struct.unpack(">HHHB", header)
                pdu = await reader.readexactly(length - 1)
                func = pdu[0]
                if func == 0x01:  # Read Coils
                    addr, qty = struct.unpack(">HH", pdu[1:5])
                    byte_cnt = (qty + 7) // 8
                    buf = bytearray(byte_cnt)
                    for i in range(qty):
                        if self.coils.get(addr + i, 0):
                            buf[i // 8] |= 1 << (i % 8)
                    resp_pdu = struct.pack(">BB", 0x01, byte_cnt) + bytes(buf)
                elif func == 0x03:  # Read Holding Registers
                    addr, qty = struct.unpack(">HH", pdu[1:5])
                    vals = [self.regs.get(addr + i, 0) for i in range(qty)]
                    resp_pdu = struct.pack(">BB", 0x03, qty * 2) + b"".join(struct.pack(">H", v) for v in vals)
                elif func == 0x05:  # Write Single Coil
                    addr, val = struct.unpack(">HH", pdu[1:5])
                    self.coils[addr] = 1 if val == 0xFF00 else 0
                    resp_pdu = pdu[:5]
                elif func == 0x06:  # Write Single Register
                    addr, val = struct.unpack(">HH", pdu[1:5])
                    self.regs[addr] = val
                    resp_pdu = pdu[:5]
                elif func == 0x10:  # Write Multiple Registers
                    addr, qty, byte_cnt = struct.unpack(">HHB", pdu[1:6])
                    vals = struct.unpack(f">{qty}H", pdu[6:6 + byte_cnt])
                    for i, v in enumerate(vals):
                        self.regs[addr + i] = v
                    resp_pdu = struct.pack(">BHH", 0x10, addr, qty)
                else:
                    resp_pdu = struct.pack(">BB", func | 0x80, 0x01)
                mbap = struct.pack(">HHHB", tx, proto, len(resp_pdu) + 1, unit)
                writer.write(mbap + resp_pdu)
                await writer.drain()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


def test_modbus_tcp_execute_control_end_to_end(ready_db, monkeypatch):
    """端到端验证 execute_control 走 modbus_tcp（FC05/FC06/FC16 成功、超限拒写、权限不足、断开失败）。"""
    # 切换 live 模式以走真实 ModbusTCPClient 路径，并缩短回读延迟加速单测
    monkeypatch.setattr(auth, "load_config", lambda: {"data_mode": "live"})
    monkeypatch.setattr(control, "READBACK_DELAY_SEC", 0.02)

    async def _scenario() -> None:
        srv = _MockModbusTCPServer()
        await srv.start()
        try:
            with db.transaction() as conn:
                node_id = int(
                    conn.execute(
                        "INSERT INTO node (name, building_code, floor_no) VALUES ('MB-Test', 'A', '1F')"
                    ).lastrowid
                    or 0
                )
                dev_id = int(
                    conn.execute(
                        "INSERT INTO device (name, node_id, protocol, host, port, timeout_ms, retry, "
                        "poll_interval, is_enabled, is_controllable) "
                        "VALUES ('MB-PLC-01', ?, 'modbus_tcp', '127.0.0.1', ?, 1500, 1, 10, 1, 1)",
                        (node_id, srv.port),
                    ).lastrowid
                    or 0
                )
                # 1) FC05 线圈点位 (func_code=1, bool, L2)
                p_coil = int(
                    conn.execute(
                        "INSERT INTO point (device_id, name, slave_id, func_code, reg_offset, data_type, "
                        "byte_order, scale, offset_const, is_writable, write_min_val, write_max_val, min_write_level) "
                        "VALUES (?, 'MB-Coil-Cmd', 1, 1, 10, 'bool', 'ABCD', 1.0, 0.0, 1, 0.0, 1.0, 2)",
                        (dev_id,),
                    ).lastrowid
                    or 0
                )
                # 2) FC06 单字寄存器点位 (func_code=3, u16, scale=0.1, L2)
                p_u16 = int(
                    conn.execute(
                        "INSERT INTO point (device_id, name, slave_id, func_code, reg_offset, data_type, "
                        "byte_order, scale, offset_const, is_writable, write_min_val, write_max_val, min_write_level) "
                        "VALUES (?, 'MB-Freq-SP', 1, 3, 20, 'u16', 'ABCD', 0.1, 0.0, 1, 0.0, 50.0, 2)",
                        (dev_id,),
                    ).lastrowid
                    or 0
                )
                # 3) FC16 双字浮点寄存器点位 (func_code=3, f32, CDAB, L3)
                p_f32 = int(
                    conn.execute(
                        "INSERT INTO point (device_id, name, slave_id, func_code, reg_offset, data_type, "
                        "byte_order, scale, offset_const, is_writable, write_min_val, write_max_val, min_write_level) "
                        "VALUES (?, 'MB-Press-SP', 1, 3, 30, 'f32', 'CDAB', 1.0, 0.0, 1, 0.4, 0.9, 3)",
                        (dev_id,),
                    ).lastrowid
                    or 0
                )

            # A. FC05 写线圈成功 + 回读闭环
            r_coil = await control.execute_control(dev_id, p_coil, 1.0, operator="operator", user_level=2)
            assert r_coil["status"] == "SUCCESS"
            assert r_coil["readback_value"] == 1.0
            assert srv.coils[10] == 1

            # B. FC06 写单字 u16（scale=0.1）成功 + 回读闭环
            r_u16 = await control.execute_control(dev_id, p_u16, 42.5, operator="operator", user_level=2)
            assert r_u16["status"] == "SUCCESS"
            assert r_u16["readback_value"] == pytest.approx(42.5, abs=0.05)
            assert srv.regs[20] == 425

            # C. FC16 写双字 f32 (CDAB) 成功 + 回读闭环
            r_f32 = await control.execute_control(dev_id, p_f32, 0.72, operator="engineer", user_level=3)
            assert r_f32["status"] == "SUCCESS"
            assert r_f32["readback_value"] == pytest.approx(0.72, abs=0.005)

            # D. 超限拒写（55.0 > write_max_val=50.0）
            with pytest.raises(ValueError, match="高于安全上限"):
                await control.execute_control(dev_id, p_u16, 55.0, operator="admin", user_level=4)

            # E. 权限不足（L2 操作员尝试写 L3 点位）
            with pytest.raises(PermissionError, match="权限不足"):
                await control.execute_control(dev_id, p_f32, 0.70, operator="operator", user_level=2)

            # F. 断开服务器后写入必须记为失败态（不接受 SUCCESS）
            #
            # 具体落 TIMEOUT 还是 FAILED 取决于操作系统的 TCP 行为，两者都是合法失败态：
            #   - Linux/macOS：监听 socket 关闭后新连接立刻收到 RST → ConnectionRefusedError
            #     → ModbusError → FAILED（明确未成功）
            #   - Windows：loopback 上 SYN 被静默丢弃、不回 RST，connect 阶段等满
            #     device.timeout_ms(1500ms) 才超时 → ModbusTimeoutError → TIMEOUT
            #     （可能写成功但未确认）
            # 依据 README「状态四态」（TIMEOUT 与 FAILED 分开，现场处置不同）与
            # 验收清单 M-TCP-2「确认审计表落 TIMEOUT 或 FAILED」，此处只断言
            # 「绝不能误报 SUCCESS」，不锁死平台相关的具体状态。
            # 原先写死 == "FAILED" 导致 Windows CI 上 py3.11/3.12/3.13 全部失败。
            await srv.stop()
            r_fail = await control.execute_control(dev_id, p_u16, 30.0, operator="admin", user_level=4)
            assert r_fail["status"] in ("FAILED", "TIMEOUT"), (
                f"断连后必须记为失败态，实际 {r_fail['status']}"
            )
            assert r_fail["error_msg"]
        finally:
            await srv.stop()

    asyncio.run(_scenario())


# ------------------------------------------------------------------ 3. 全部 16 大类设备仿真 + 学科分组 + 安全硬锁


def test_phase3_all_16_equipment_types_and_disciplines(ready_db):
    """验证 simulate 模式下完整生成全部 16 大类设备、学科分组正确、物理联动生效且 clear_demo 清理干净。"""
    ctx1 = ensure_scada_baseline()
    ctx2 = ensure_scada_baseline()

    # 兼容 Phase 2（16 台）+ Phase 3.1（16 台）+ A-AHU-203（1 台）= 33 台演示设备
    assert len(ctx1["devices"]) == len(PHASE2_DEVICES_SPECS) == 16
    assert len(ctx1["phase3_devices"]) == len(PHASE3_DEVICES_SPECS) == 16
    assert set(ctx1["phase3_devices"].keys()) == set(ctx2["phase3_devices"].keys())

    all_eq_types = (
        {"ahu"}
        | {d["equipment_type"] for d in ctx1["devices"].values()}
        | {d["equipment_type"] for d in ctx1["phase3_devices"].values()}
    )
    assert all_eq_types == {
        # 原 8 类
        "ahu", "chiller", "pump_station", "ah", "mau", "cooling_tower", "heat_pump", "exhaust_scrubber",
        # 新增 8 类
        "air_compressor", "vacuum_pump", "gas_station", "pure_water",
        "wastewater", "safety_monitor", "power_dist", "ups_generator",
    }
    assert len(all_eq_types) == 16

    client = _login_client()
    # 验证 /api/scada/tree 五大专业均非空且分类正确
    tree_resp = client.get("/api/scada/tree")
    assert tree_resp.status_code == 200
    disciplines = tree_resp.json()["data"]["disciplines"]
    for disc_key in ("hvac", "chiller_plant", "power_gas", "water", "electrical"):
        assert len(disciplines[disc_key]) >= 4, f"{disc_key} 专业设备数不足"

    disc_names = {k: {d["name"] for d in v} for k, v in disciplines.items()}
    assert {"A-AC-101", "A-VP-101", "A-N2-101"}.issubset(disc_names["power_gas"])
    assert {"A-PW-101", "A-WWT-101", "A-SAFE-B1"}.issubset(disc_names["water"])
    assert {"A-TX-101", "A-UPS-101"}.issubset(disc_names["electrical"])

    # 验证新增 8 类物理联动（写入控制点 -> tick -> 监测点响应）
    ac_id = ctx1["phase3_devices"]["A-AC-101"]["device_id"]
    ac_pts = ctx1["phase3_devices"]["A-AC-101"]["points"]
    tx_id = ctx1["phase3_devices"]["A-TX-101"]["device_id"]
    tx_pts = ctx1["phase3_devices"]["A-TX-101"]["points"]
    ups_id = ctx1["phase3_devices"]["A-UPS-101"]["device_id"]
    ups_pts = ctx1["phase3_devices"]["A-UPS-101"]["points"]

    assert client.post("/api/control/write", json={"device_id": ac_id, "point_id": ac_pts["load_unload_cmd"], "value": 0}).status_code == 200
    assert client.post("/api/control/write", json={"device_id": tx_id, "point_id": tx_pts["tx_fan_cmd"], "value": 0}).status_code == 200
    assert client.post("/api/control/write", json={"device_id": ups_id, "point_id": ups_pts["gen_test_cmd"], "value": 1}).status_code == 200

    base_ts = int(time.time()) + 5
    rng = random.Random(42)
    for i in range(6):
        n = tick_scada_simulation(ctx1, rng=rng, ts=base_ts + i * 5)
        assert n > 100

    ac_data = client.get(f"/api/scada/device/{ac_id}").json()["data"]["points"]
    assert ac_data["load_state"]["value"] == 2.0
    assert ac_data["current_a"]["value"] < 80.0

    tx_data = client.get(f"/api/scada/device/{tx_id}").json()["data"]["points"]
    assert tx_data["tx_fan_run"]["value"] == 0.0
    assert tx_data["tx_temp_b"]["value"] > 72.0

    ups_data = client.get(f"/api/scada/device/{ups_id}").json()["data"]["points"]
    assert ups_data["gen_run"]["value"] == 1.0
    assert ups_data["coolant_temp"]["value"] > 55.0

    # 验证 clear_demo 清理全部 33 台演示设备无外键残留
    exit_code = clear_demo.main(["--db", str(db.DB_PATH)])
    assert exit_code == 0
    for tbl in ("node", "device", "point", "alert_rule", "scada_view"):
        assert int(db.query_one(f"SELECT COUNT(*) AS c FROM {tbl} WHERE is_demo=1")["c"]) == 0, tbl
    assert db.get_conn().execute("PRAGMA foreign_key_check").fetchall() == []


def test_safety_monitor_readonly_hard_lock_403(ready_db):
    """验证 safety_monitor 强制 is_controllable=0 只监不控：即使 L4 管理员尝试写入也返回 403。"""
    ctx = ensure_scada_baseline()
    safe_dev = ctx["phase3_devices"]["A-SAFE-B1"]
    safe_id = safe_dev["device_id"]
    any_pid = safe_dev["points"]["fire_tank_lvl"]

    row = db.query_one("SELECT is_controllable FROM device WHERE id=?", (safe_id,))
    assert row is not None and int(row["is_controllable"]) == 0

    client = _login_client("admin")
    resp = client.post(
        "/api/control/write",
        json={"device_id": safe_id, "point_id": any_pid, "value": 1.0},
    )
    assert resp.status_code == 403
    assert resp.json()["ok"] is False


# ------------------------------------------------------------------ 4. L2 空压站聚合 & 增强版通信架构拓扑


def test_air_station_and_enhanced_architecture_apis(ready_db):
    """验证 GET /api/scada/system/air-station 与增强版 GET /api/scada/architecture。"""
    ensure_scada_baseline()
    client = _login_client()

    # 1. L2 空压与气体站总图聚合（A栋：A-AC-101 + A-N2-101）
    air_resp = client.get("/api/scada/system/air-station", params={"building_code": "A"})
    assert air_resp.status_code == 200
    air = air_resp.json()["data"]
    assert air["building_code"] == "A"
    assert [d["name"] for d in air["air_compressors"]] == ["A-AC-101"]
    assert [d["name"] for d in air["gas_stations"]] == ["A-N2-101"]
    assert len(air["devices"]) == 2
    assert air["total_power_kw"] > 50.0
    assert air["header_press"] is not None and 0.5 <= air["header_press"] <= 1.0
    assert air["dryer_dew_t"] is not None
    assert air["n2_purity"] is not None and air["n2_purity"] > 99.0

    # B栋仅含 B-AC-101，D栋仅含 D-N2-101
    air_b = client.get("/api/scada/system/air-station", params={"building_code": "B"}).json()["data"]
    assert [d["name"] for d in air_b["air_compressors"]] == ["B-AC-101"]
    assert air_b["gas_stations"] == []

    air_d = client.get("/api/scada/system/air-station", params={"building_code": "D"}).json()["data"]
    assert air_d["air_compressors"] == []
    assert [d["name"] for d in air_d["gas_stations"]] == ["D-N2-101"]
    assert air_d["header_press"] is not None  # 回退制氮机母管压力

    # 2. 增强版 /api/scada/architecture
    arch_resp = client.get("/api/scada/architecture")
    assert arch_resp.status_code == 200
    arch = arch_resp.json()["data"]
    assert arch["total_devices"] >= 33
    assert arch["online_devices"] == arch["total_devices"]
    assert "disciplines_summary" in arch
    assert set(arch["disciplines_summary"].keys()) == {
        "hvac", "chiller_plant", "power_gas", "water", "electrical",
    }
    assert sum(v["total"] for v in arch["disciplines_summary"].values()) == arch["total_devices"]
    assert "protocol_nodes" in arch
    assert "simulate" in arch["protocol_nodes"]
    assert len(arch["protocol_nodes"]["simulate"]) >= 33
