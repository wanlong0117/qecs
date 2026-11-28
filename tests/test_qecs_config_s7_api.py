"""配置 API 的 S7 可配置性测试（httpx.ASGITransport 直连，走真实中间件与真实校验）。

本文件守的是 v2.0.0-rc1 现场反馈里被列为 P1 的那件事，实际比 P1 严重：

    「无法更新 is_controllable / S7 字段」

它真实的样子不是「字段更新不了」，而是**通过 API 根本建不出 S7 设备与点位**。
请求模型（`DeviceIn` / `PointIn`）里没有 `s7_cpu_type` / `is_controllable` /
`area_code` / `db_number` / `bit_offset` / `is_writable` / `write_*` 这些字段，
而服务层是 `MODEL_MAP[resource](**body).model_dump()`——`model_config` 是
`extra="ignore"`，**未知字段被静默丢弃**。于是：

  · 现场提交的 S7 字段一个都不落库，全部取 schema.sql 的默认值；
  · `is_controllable` 永远停在默认 0 且**改不动**——这是安全开关不可达：
    权限只能开不能关的写法听起来像「更安全」，实际是现场无法按需收回写权限；
  · 即使修好了 `siemens_s7` 的导入链，现场也配不出一台真 PLC。

「静默丢弃」是这里唯一的共同病因：请求 200、返回体看起来正常、库里字段没变。
所以下面每条用例都**读回库**（`db.query_one`）而不只看返回 200——
200 只证明请求被接受，不证明字段落地。
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import db
import httpx
import main
import pytest

PASSWORD = "ems2026"


def _client() -> httpx.AsyncClient:
    """ASGI 直连：不起端口，但中间件（含 token_guard / require_auth）照常执行。"""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://qecs")


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


async def _login(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/login", json={"password": PASSWORD})
    assert response.status_code == 200, response.text


def _envelope(response: httpx.Response, status: int = 200) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body = response.json()
    assert isinstance(body, dict) and isinstance(body.get("ok"), bool), body
    return body


def _s7_device_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "S7-1200 产线",
        "protocol": "siemens_s7",
        "host": "192.168.10.21",
        "port": 102,
        "s7_cpu_type": "S71200",
        "s7_rack": 0,
        "s7_slot": 1,
        "is_controllable": 1,
    }
    payload.update(overrides)
    return payload


def _s7_point_payload(device_id: int, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "模温",
        "device_id": device_id,
        "slave_id": 1,
        # S7 没有功能码概念：0 是「这是 S7 点位」的显式声明，不能省
        "func_code": 0,
        "reg_offset": 0,
        # S7 的 reg_count 是**字节数**（Modbus 才是 16 位寄存器个数）：
        # f32 = 4 字节。这条 payload 是下面所有 S7 用例的底座，
        # 写 2 会先被字节口径拒掉，于是每条用例红的都不是它要验的那件事。
        "reg_count": 4,
        "data_type": "f32",
        "byte_order": "ABCD",
        "area_code": "DB",
        "db_number": 1,
        "bit_offset": 0,
        "unit": "℃",
    }
    payload.update(overrides)
    return payload


# ---------------------------------------------------------------- 设备侧


def test_create_s7_device_persists_s7_fields(ready_db):
    """S7 设备必须能通过 API 建成，且四个 S7 字段真的落库。"""

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            created = _envelope(await client.post(
                "/api/config/device",
                json=_s7_device_payload(s7_cpu_type="S71500", s7_rack=0, s7_slot=2),
            ))["data"]
            assert created["protocol"] == "siemens_s7"
            # 返回体可能来自 `get()` 的整行，但真正的判据是库里的值
            row = db.query_one("SELECT * FROM device WHERE id=?", (int(created["id"]),))
            assert row is not None
            assert row["protocol"] == "siemens_s7"
            assert row["s7_cpu_type"] == "S71500"
            assert row["s7_rack"] == 0
            assert row["s7_slot"] == 2
            assert row["is_controllable"] == 1, (
                "is_controllable 没落库：请求模型缺这个字段时 model_dump() 会静默丢掉它，"
                "结果是「远程写权限开关只能开不能关」"
            )

    _run(scenario())


def test_created_device_defaults_match_schema_defaults(ready_db):
    """不填 S7 字段时，落库值必须与 schema.sql 的 DEFAULT 逐字一致。

    这条防的是「API 与直连 SQL 两条路径落出两个不同的设备」——
    默认值不一致时，现场按文档手写 SQL 建好的设备，与页面建出来的设备行为不同，
    而两者的 DDL 看起来一模一样。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            created = _envelope(await client.post("/api/config/device", json={
                "name": "最小字段 S7", "protocol": "siemens_s7", "host": "10.0.0.9",
            }))["data"]
            row = db.query_one("SELECT * FROM device WHERE id=?", (int(created["id"]),))
            assert row is not None
            assert row["s7_cpu_type"] == "S71200"
            assert row["s7_rack"] == 0
            assert row["s7_slot"] == 1
            assert row["is_controllable"] == 0, "默认必须是 0（默认全禁是既有安全模型）"

    _run(scenario())


def test_is_controllable_can_be_turned_off_via_api(ready_db):
    """把 is_controllable 从 1 改回 0 必须生效，且**读库确认**而不是只看 200。

    这是本文件里最重要的一条：现场「收回某台设备的远程写权限」唯一的操作入口
    就是这次 PUT。它返回 200 但字段没变时，运维会以为已经禁止了，
    而 PLC 照样收得到写入指令。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            created = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            device_id = int(created["id"])
            assert db.query_one(
                "SELECT is_controllable FROM device WHERE id=?", (device_id,)
            )["is_controllable"] == 1

            _envelope(await client.put(
                f"/api/config/device/{device_id}", json={"is_controllable": 0}
            ))
            after = db.query_one(
                "SELECT is_controllable FROM device WHERE id=?", (device_id,)
            )
            assert after is not None
            assert after["is_controllable"] == 0, (
                "PUT 返回了 200 但 is_controllable 仍为 1——安全开关不可达"
            )

    _run(scenario())


# ---------------------------------------------------------------- 点位侧


def test_create_s7_point_persists_addressing_fields(ready_db):
    """S7 点位必须能建成，area_code / db_number / reg_offset 逐项落库。"""

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            created = _envelope(await client.post(
                "/api/config/point",
                json=_s7_point_payload(int(device["id"]), db_number=2, reg_offset=4),
            ))["data"]
            row = db.query_one("SELECT * FROM point WHERE id=?", (int(created["id"]),))
            assert row is not None
            assert row["func_code"] == 0
            assert row["area_code"] == "DB"
            assert row["db_number"] == 2
            assert row["bit_offset"] == 0
            assert row["reg_offset"] == 4
            assert row["is_writable"] == 0

    _run(scenario())


def test_three_bool_points_on_same_dbb_are_all_accepted(ready_db):
    """同一个 DB1.DBB0 上连建 3 个 bool 必须全部成功。

    这条守的是 `check_overlap` 的误拒：它按 `[reg_offset, reg_offset+reg_count)`
    判重叠，而 3 个 bool 全是 `reg_offset=0, reg_count=1` → 区间完全重叠 → 第二个起
    就被拒。但 DB 的 UNIQUE 是
    `(device_id, slave_id, func_code, reg_offset, area_code, db_number, bit_offset)`，
    本来就允许它们共存。**DB 允许、应用层拒绝**，是比两个都拒绝更糟的形态：
    现场会以为「S7 一个字节只能挂一个信号」。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            device_id = int(device["id"])
            ids: list[int] = []
            for bit in (0, 1, 2):
                created = _envelope(await client.post("/api/config/point", json=_s7_point_payload(
                    device_id,
                    name=f"启停位{bit}",
                    reg_offset=0,
                    reg_count=1,
                    data_type="bool",
                    bit_offset=bit,
                )))["data"]
                ids.append(int(created["id"]))
            assert len(set(ids)) == 3
            rows = db.query(
                "SELECT bit_offset FROM point WHERE device_id=? AND db_number=1 "
                "AND reg_offset=0 ORDER BY bit_offset",
                (device_id,),
            )
            assert [int(row["bit_offset"]) for row in rows] == [0, 1, 2], (
                "三个 bool 没有全部落库：区间重叠检查不该管 S7 的唯一性"
            )

    _run(scenario())


def test_overlap_still_rejects_two_modbus_points(ready_db):
    """反向对照：Modbus 的区间重叠必须**仍然**被拒。

    没有这条，上面那条「跳过 S7」可以被实现成「什么都不检查」也照样绿。
    `check_overlap` 的接受域这次缩小了（只对 func 3/4 生效），缩容方向必须用阳性对照钉住。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post("/api/config/device", json={
                "name": "Modbus 网关", "protocol": "modbus_tcp", "host": "127.0.0.1",
            }))["data"]
            device_id = int(device["id"])
            base = {
                "name": "总电量", "device_id": device_id, "slave_id": 1,
                "func_code": 3, "reg_offset": 100, "reg_count": 2,
                "data_type": "u32", "byte_order": "ABCD",
            }
            _envelope(await client.post("/api/config/point", json=base))
            rejected = _envelope(await client.post(
                "/api/config/point", json={**base, "name": "重叠点", "reg_offset": 101}
            ), 400)
            assert "重叠" in rejected["error"]

    _run(scenario())


@pytest.mark.parametrize(
    "overrides,expect",
    [
        # is_writable=1 但没给安全上下限 → 拒（否则四道闸里那道闭区间判定失效）
        ({"is_writable": 1}, "write_min_val"),
        ({"is_writable": 1, "write_min_val": 0.0}, "write_max_val"),
        # 上下限顺序反了 → 拒（区间为空，任何值都写不进去，但看起来「配了」）
        ({"is_writable": 1, "write_min_val": 10.0, "write_max_val": 1.0}, "不能大于"),
        # 位号越界
        ({"data_type": "bool", "reg_count": 1, "bit_offset": 8}, "bit_offset"),
        # 存储区不在白名单
        ({"area_code": "XX"}, "area_code"),
    ],
)
def test_invalid_s7_point_fields_are_rejected(ready_db, overrides, expect):
    """字段层面的错配必须当场 400，且错误文案要点名是哪个字段。"""

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            payload = _s7_point_payload(int(device["id"]), **overrides)
            rejected = _envelope(await client.post("/api/config/point", json=payload), 400)
            assert rejected["ok"] is False
            assert expect in rejected["error"], (
                f"错误文案没点名 {expect}，现场看到 400 也不知道改哪个字段：{rejected['error']}"
            )

    _run(scenario())


def test_s7_point_rejects_modbus_func_code(ready_db):
    """给 S7 设备建 func_code=3 的点位必须被拒。

    放它进去的后果不是「读不到」，而是采集线程按 Modbus 的寄存器语义去拼地址，
    对着 `reg_offset`（其实是字节偏移）发请求——**读回来的数看着像真的**。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            rejected = _envelope(await client.post(
                "/api/config/point",
                json=_s7_point_payload(int(device["id"]), func_code=3),
            ), 400)
            assert "func_code" in rejected["error"]

    _run(scenario())


def test_modbus_point_rejects_s7_func_code(ready_db):
    """反向：给 Modbus 设备建 func_code=0 的点位必须被拒。

    func_code=0 在 Modbus 里不是合法功能码。放它进去后 `collector` 会拿 0 去组装
    MBAP 帧，网关回异常码，采集侧只看到「读失败」——归因会一路指向现场接线。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post("/api/config/device", json={
                "name": "Modbus 网关", "protocol": "modbus_tcp", "host": "127.0.0.1",
            }))["data"]
            rejected = _envelope(await client.post("/api/config/point", json={
                "name": "错配点", "device_id": int(device["id"]), "slave_id": 1,
                "func_code": 0, "reg_offset": 0, "reg_count": 2,
                "data_type": "f32", "byte_order": "ABCD",
            }), 400)
            assert "func_code" in rejected["error"]

    _run(scenario())


def test_writable_s7_point_can_be_created_with_bounds(ready_db):
    """阳性对照：带齐安全上下限的可写点位必须能建成，两个值都要落库。

    没有这条，上面那三条「必须被拒」可以被实现成「凡 is_writable=1 一律拒绝」也照样绿。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            created = _envelope(await client.post("/api/config/point", json=_s7_point_payload(
                int(device["id"]),
                name="设定温度",
                reg_offset=8,
                is_writable=1,
                write_min_val=150.0,
                write_max_val=230.0,
            )))["data"]
            row = db.query_one("SELECT * FROM point WHERE id=?", (int(created["id"]),))
            assert row is not None
            assert row["is_writable"] == 1
            assert float(row["write_min_val"]) == 150.0
            assert float(row["write_max_val"]) == 230.0

    _run(scenario())


# ---------------------------------------------------------------- 两道闸各自的证人
# 「可写必须带上下限」这条规则被写了两遍：`PointIn._check_write_bounds` 与
# `validate_point`。写两遍是故意的（模型层管 API 入参，服务层管直连调用与
# `update()` 的合并结果），但**重复实现会掩盖观测缺口**：
# 走 API 时两道闸串联，删掉任何一道，另一道都会把用例救绿——
# 于是「两条断言都过」看起来是两条都有覆盖，实际是**只有其中一条在被测**。
# 下面两条直接点名每道闸，让它们各自有一个会红的证人。
# 这正是本文件反复出现的那个模式：串联的安全检查里，前一环的红会替后一环背书。


def test_point_in_model_rejects_writable_without_bounds(ready_db):
    """闸 A（模型层）：直接构造 `PointIn` 就必须抛 ValidationError。"""
    from pydantic import ValidationError

    from schemas import PointIn

    with pytest.raises(ValidationError) as excinfo:
        PointIn(
            name="设定温度", device_id=1, slave_id=1, func_code=0,
            reg_offset=8, reg_count=4, data_type="f32",
            area_code="DB", db_number=1, is_writable=1,
        )
    assert "write_min_val" in str(excinfo.value)


def test_validate_point_rejects_writable_without_bounds(ready_db):
    """闸 B（服务层）：绕过模型直接调 `validate_point` 必须抛 ValueError。

    这条同时覆盖了**旧库遗留行**的处置：`update()` 会把整行合并后重新过一遍模型，
    所以一条「历史遗留的 is_writable=1 但没上下限」的点位，连改个名字都会被要求
    先补上下限。那不是误伤——那条点位本来就没有安全边界，只是过去没人拦。
    """
    from schemas import validate_point

    device_id = int(db.execute(
        "INSERT INTO device (name, protocol, host, port) VALUES ('遗留 S7','siemens_s7','10.0.0.7',102)"
    ))
    with pytest.raises(ValueError, match="write_min_val"):
        validate_point({
            "device_id": device_id, "slave_id": 1, "func_code": 0,
            "reg_offset": 8, "reg_count": 4, "data_type": "f32",
            "area_code": "DB", "db_number": 1, "is_writable": 1,
        })
    # 阳性对照：补上上下限后同一个 body 必须通过，否则上面那条可能只是「什么都拒」
    validate_point({
        "device_id": device_id, "slave_id": 1, "func_code": 0,
        "reg_offset": 8, "reg_count": 4, "data_type": "f32",
        "area_code": "DB", "db_number": 1, "is_writable": 1,
        "write_min_val": 150.0, "write_max_val": 230.0,
    })



# ---------------------------------------------------------------- 重叠检查的分桶
# rc1 的 `check_overlap` 对 S7 只有两种活法，两种都错：
#   全查  → 跨 DB 的合法点位被判成重叠（DB1.DBB0 与 DB2.DBB0 是两个地址）
#   全跳过 → 同一 DB 内的真重叠放过去（两个 f32 写同一段字节）
# 正确做法是**加一维分桶**：按 db_number 查，同 DB 内仍按字节区间判。
# 下面两条是一对，缺任一条都会让「跳过」或「全查」看起来是对的：
#   · 跨 DB 必须放行（否则说明没分桶）
#   · 同 DB 真重叠必须被拒（否则说明整块被跳过）


def _create_s7_device(device_id_holder: dict[str, int] | None = None) -> Any:
    """建一台 S7 设备并返回 id（跨用例复用的小工具，走真实 API）。"""

    async def scenario() -> int:
        async with _client() as client:
            await _login(client)
            created = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            return int(created["id"])

    device_id = _run(scenario())
    if device_id_holder is not None:
        device_id_holder["id"] = device_id
    return device_id


def test_s7_same_offset_in_different_db_is_accepted(ready_db):
    """DB1.DBB0 与 DB2.DBB0 是两个地址，都必须建得出来。

    覆盖检查若不分桶，第二条会被判「寄存器区间重叠」——现场看到的是一句
    技术上正确、语义上错误的话，然后他会去改偏移，把点位改错。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            device_id = int(device["id"])
            for db_number in (1, 2):
                _envelope(await client.post("/api/config/point", json=_s7_point_payload(
                    device_id, name=f"DB{db_number} 温度", db_number=db_number, reg_offset=0,
                )))
            rows = db.query(
                "SELECT db_number FROM point WHERE device_id=? ORDER BY db_number", (device_id,)
            )
            assert [int(row["db_number"]) for row in rows] == [1, 2], (
                "跨 DB 的同偏移点位没有全部落库：重叠检查没有按 db_number 分桶"
            )

    _run(scenario())


def test_s7_real_overlap_inside_same_db_is_rejected(ready_db):
    """同一个 DB 内两个 f32 真的抢同一段字节 → 必须被拒。

    f32 在 S7 下是 4 字节：DB1 偏移 0 占 [0,4)，偏移 2 占 [2,6)，交集 [2,4) 非空。
    这一条是上一条的**反向对照**：没有它，「跳过全部 S7 重叠检查」也能让上一条绿。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            device_id = int(device["id"])
            _envelope(await client.post("/api/config/point", json=_s7_point_payload(
                device_id, name="温度1", db_number=1, reg_offset=0,
            )))
            rejected = _envelope(await client.post("/api/config/point", json=_s7_point_payload(
                device_id, name="温度2", db_number=1, reg_offset=2,
            )), 400)
            assert "重叠" in rejected["error"], (
                "同一 DB 内的字节区间重叠没被拒：S7 的重叠检查被整块跳过了"
            )

    _run(scenario())


# ---------------------------------------------------------------- 字节口径与 DB 号


def test_s7_reg_count_is_bytes_not_registers(ready_db):
    """S7 的 `reg_count` 是**字节数**：f32 必须填 4，填 2 要被拒。

    这条守的是一个「两个数各说各话」的隐患：驱动按 `point_byte_size`（字节）读，
    而重叠检查按 `reg_count` 算区间。若放 f32 填 2 进去，读的是 4 字节、
    区间按 2 字节算，于是紧跟着的另一条点位会被漏判。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            rejected = _envelope(await client.post("/api/config/point", json=_s7_point_payload(
                int(device["id"]), name="字节数填错", reg_count=2,
            )), 400)
            assert "字节数" in rejected["error"], (
                f"错误文案没说清 reg_count 是字节数：{rejected['error']}"
            )
            assert "4" in rejected["error"], "文案里应给出正确值 4"

    _run(scenario())


def test_s7_db_area_requires_positive_db_number(ready_db):
    """`area_code=DB` 且 `db_number=0` → 拒。

    DB0 在 S7 上不是合法数据块，读它 PLC 回 `CPU : Item not available`，
    看着像 PLC 侧组态问题，实际是录入时漏填了一格。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload()
            ))["data"]
            rejected = _envelope(await client.post("/api/config/point", json=_s7_point_payload(
                int(device["id"]), name="漏填 DB 号", db_number=0,
            )), 400)
            assert "db_number" in rejected["error"]

    _run(scenario())


def test_modbus_point_rejects_s7_only_columns(ready_db):
    """Modbus 点位不许填 `db_number` / `bit_offset`。

    分桶查的是 `COALESCE(db_number,0)`。一条 `db_number=5` 的 Modbus 点位会落进
    一个没人查的桶，与别的点位重叠也不会被发现——那比直接拒更难查。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post("/api/config/device", json={
                "name": "Modbus 网关", "protocol": "modbus_tcp", "host": "127.0.0.1",
            }))["data"]
            rejected = _envelope(await client.post("/api/config/point", json={
                "name": "越界填了 S7 列", "device_id": int(device["id"]), "slave_id": 1,
                "func_code": 3, "reg_offset": 0, "reg_count": 2,
                "data_type": "f32", "db_number": 5,
            }), 400)
            assert "db_number" in rejected["error"]

    _run(scenario())


# ---------------------------------------------------------------- is_demo


def test_is_demo_can_be_set_through_the_api(ready_db):
    """`is_demo` 必须能从 API 写进去（设备与点位两处）。

    它与 `is_controllable` 是同一个病因：列在 schema.sql 里有、请求模型里没有，
    `model_dump()` 静默丢弃。后果不是报错，是「演示数据清不掉」。
    """

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            device = _envelope(await client.post(
                "/api/config/device", json=_s7_device_payload(is_demo=1)
            ))["data"]
            device_id = int(device["id"])
            assert db.query_one(
                "SELECT is_demo FROM device WHERE id=?", (device_id,)
            )["is_demo"] == 1

            point = _envelope(await client.post("/api/config/point", json=_s7_point_payload(
                device_id, name="演示点位", is_demo=1,
            )))["data"]
            assert db.query_one(
                "SELECT is_demo FROM point WHERE id=?", (int(point["id"]),)
            )["is_demo"] == 1

    _run(scenario())


# ---------------------------------------------------------------- 导入依赖方向


def test_schemas_import_does_not_create_a_cycle() -> None:
    """`schemas` 导入 `siemens_s7` 不能形成环。

    `validate_point` 要用 `S7_TYPE_BYTES` 判字节口径，所以 `schemas` 依赖
    `siemens_s7`。当前方向是单向的（`siemens_s7` 只从 `settings` 取常量），
    但「当前单向」和「永远不会成环」不是同一件事——所以用**全新解释器**跑一次
    `import schemas`，并且要求它能在 `import main` 之前单独成功。
    进程内 import 证明不了这一点：本测试进程里两个模块早就都加载好了。
    """
    import subprocess
    import sys

    root = str(Path(__file__).resolve().parent.parent)
    for module in ("schemas", "siemens_s7", "main"):
        result = subprocess.run(
            [sys.executable, "-c", f"import {module}"],
            cwd=root, capture_output=True, text=True,
        )
        assert result.returncode == 0, (
            f"全新解释器里 `import {module}` 失败（循环导入或副作用）：\n{result.stderr}"
        )
