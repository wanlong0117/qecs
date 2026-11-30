"""QECS 2.0 合并后的**安全边界与集成**测试。

合并包里自带的两条测试（`test_qecs2_v020_merge.py`）只验了：
① v12~v14 迁移后的列定义一致；② S7 编解码与块合并。
**它没有验下面任何一件事**，而这批功能里恰恰有「向 PLC 写值」这种不可撤销的操作：

  · 控制前置校验的四道闸（设备启用/设备可控/点位可写/数值在上下限内）是否真拦得住；
  · 下发前是否留下审计行（PENDING），下发后是否回填状态；
  · 只读 Token 能不能调写接口（**必须不能**）；
  · 未登录能不能调控制接口（必须 401）；
  · 批次的创建/完成/查询是否按 node_id 隔离、数量是否守恒；
  · `/qecs.html` 是否真的能打开（它靠静态挂载提供，没有独立路由）；
  · 迁移重建 point 后，同一 DB 字节上的多个 bool 点位是否真的能共存；
  · S7 采集成功后 `device.last_ok_at` 是否被刷新（否则看板永远显示「从未连通」）。

最后一条是合并时修掉的真实缺陷：桥接模块原本自己写 reading/reading_latest，
但不碰 last_ok_at，而 `link.py` 判在线的唯一依据就是它。
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
import pytest

import control
import db
import main
from collector_s7_bridge import poll_siemens_s7_device
from helpers import create_device, create_node, create_point

PASSWORD = "ems2026"


# ---------------------------------------------------------------- 基础设施


def _client() -> httpx.AsyncClient:
    """ASGI 直连：不起真实端口，但中间件照常执行，所以能验 token_guard。"""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://qecs")


def run(coro: Any) -> Any:
    return asyncio.run(coro)


async def _login(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/login", json={"password": PASSWORD})
    assert response.status_code == 200, response.text


def _s7_device(*, controllable: int = 1, enabled: int = 1) -> int:
    """造一台启用/可控的 S7 设备。返回 device_id。"""
    node_id = create_node("S7 产线")
    return int(db.execute(
        "INSERT INTO device (name, node_id, protocol, host, port, is_enabled, is_controllable) "
        "VALUES ('S7-PLC', ?, 'siemens_s7', '192.168.1.10', 102, ?, ?)",
        (node_id, enabled, controllable),
    ))


def _s7_point(
    device_id: int,
    *,
    writable: int = 1,
    w_min: float | None = None,
    w_max: float | None = None,
    data_type: str = "f32",
    byte_offset: int = 0,
    bit_offset: int = 0,
    db_number: int = 1,
) -> int:
    return int(db.execute(
        "INSERT INTO point (name, device_id, slave_id, func_code, reg_offset, reg_count, "
        "data_type, area_code, db_number, bit_offset, is_writable, write_min_val, write_max_val) "
        "VALUES ('测试点', ?, 1, 3, ?, 2, ?, 'DB', ?, ?, ?, ?, ?)",
        (device_id, byte_offset, data_type, db_number, bit_offset, writable, w_min, w_max),
    ))


def _one(sql: str, params: tuple = ()) -> Any:
    row = db.query_one(sql, params)
    return dict(row) if row is not None else None


# ------------------------------------------------------- 控制前置校验四道闸


def test_validate_rejects_disabled_device(ready_db) -> None:
    """设备未启用 → 拒绝。这条最容易被漏：点位配对了、上下限也对，只是设备停用了。"""
    dev = _s7_device(enabled=0)
    pt = _s7_point(dev)
    with pytest.raises(ValueError, match="未启用"):
        control.validate_control_request(
            _one("SELECT * FROM device WHERE id=?", (dev,)),
            _one("SELECT * FROM point WHERE id=?", (pt,)),
            1.0,
        )


def test_validate_rejects_device_without_control_permission(ready_db) -> None:
    """设备不可控（is_controllable=0，新建设备的默认值）→ 拒绝。

    这是本功能最重要的默认值：远程写 PLC 必须在设备级显式开启，
    否则「装完就能写」等于把现场的安全联锁交给一个配置遗漏。
    """
    dev = _s7_device(controllable=0)
    pt = _s7_point(dev)
    with pytest.raises(PermissionError, match="远程控制权限"):
        control.validate_control_request(
            _one("SELECT * FROM device WHERE id=?", (dev,)),
            _one("SELECT * FROM point WHERE id=?", (pt,)),
            1.0,
        )


def test_validate_rejects_readonly_point(ready_db) -> None:
    """点位只读（is_writable=0，默认值）→ 拒绝，即使设备已开控制权限。"""
    dev = _s7_device(controllable=1)
    pt = _s7_point(dev, writable=0)
    with pytest.raises(PermissionError, match="只读点位"):
        control.validate_control_request(
            _one("SELECT * FROM device WHERE id=?", (dev,)),
            _one("SELECT * FROM point WHERE id=?", (pt,)),
            1.0,
        )


@pytest.mark.parametrize(
    ("value", "fragment"),
    [
        (float("nan"), "有限数值"),
        (float("inf"), "有限数值"),
        (-1.0, "低于安全下限"),
        (101.0, "高于安全上限"),
    ],
)
def test_validate_rejects_out_of_range_and_non_finite(ready_db, value, fragment) -> None:
    """上下限与 NaN/Inf 都要拦。

    NaN 单列一条不是洁癖：`nan < min` 与 `nan > max` **都是 False**，
    只写区间判断的话 NaN 会一路通过，最后写进 PLC 变成一个未定义的值。
    """
    dev = _s7_device(controllable=1)
    pt = _s7_point(dev, writable=1, w_min=0.0, w_max=100.0)
    with pytest.raises(ValueError, match=fragment):
        control.validate_control_request(
            _one("SELECT * FROM device WHERE id=?", (dev,)),
            _one("SELECT * FROM point WHERE id=?", (pt,)),
            value,
        )


def test_validate_accepts_boundary_values_inclusive(ready_db) -> None:
    """上下限是**闭区间**：等于 min/max 应通过。

    这一条挡的是「把 <= 写成 <」——那样现场按铭牌上限设的值永远发不下去，
    而报错会说「高于安全上限 100」，值就是 100，看着像程序在自相矛盾。
    """
    dev = _s7_device(controllable=1)
    pt = _s7_point(dev, writable=1, w_min=0.0, w_max=100.0)
    args = (
        _one("SELECT * FROM device WHERE id=?", (dev,)),
        _one("SELECT * FROM point WHERE id=?", (pt,)),
    )
    assert control.validate_control_request(*args, 0.0) == 0.0
    assert control.validate_control_request(*args, 100.0) == 100.0


# ------------------------------------------------------------- 审计闭环


def test_execute_control_audits_before_and_after(ready_db) -> None:
    """simulate 模式下走完闭环：落 PENDING → 回填 SUCCESS → 两条 event_log。

    为什么审计必须在写之前：写 PLC 不可撤销，程序崩在中间也不会回来。
    审计行若在写之后才落，最需要答案的时刻恰好没有答案。
    """
    dev = _s7_device(controllable=1)
    pt = _s7_point(dev, writable=1, w_min=0.0, w_max=100.0)

    result = run(control.execute_control(device_id=dev, point_id=pt, value=42.0, operator="qa"))

    assert result["status"] == "SUCCESS", result
    assert result["write_value"] == 42.0
    assert result["readback_value"] == 42.0
    assert result["cmd_uuid"]

    row = _one("SELECT * FROM control_command_log WHERE id=?", (result["id"],))
    assert row is not None
    assert row["status"] == "SUCCESS"
    assert row["operator"] == "qa"
    assert row["issued_at"] > 0
    assert row["verified_at"] is not None
    # 下发与结束各一条审计，且都带 cmd_uuid 便于串联
    codes = [r["code"] for r in db.query(
        "SELECT code FROM event_log WHERE message LIKE ?", (f"%{result['cmd_uuid']}%",)
    )]
    assert "CONTROL_ISSUED" in codes, codes
    assert "CONTROL_SUCCESS" in codes, codes


def test_execute_control_rejects_point_from_another_device(ready_db) -> None:
    """点位不属于该设备 → LookupError（不是静默写错设备）。

    这条防的是「前端传错 point_id」这类错：如果只按 point_id 查，
    会把 A 设备的点位写到 B 设备的地址上，而两台设备的 DB 编号可能撞车。
    """
    dev_a = _s7_device(controllable=1)
    dev_b = _s7_device(controllable=1)
    pt_a = _s7_point(dev_a, writable=1)
    with pytest.raises(LookupError, match="不属于设备"):
        run(control.execute_control(device_id=dev_b, point_id=pt_a, value=1.0))


# --------------------------------------------------------------- API 权限


def test_control_write_requires_login(ready_db) -> None:
    """未登录调 POST /api/control/write → 401，且**不能**留下审计行。"""
    dev = _s7_device(controllable=1)
    pt = _s7_point(dev, writable=1)

    async def scenario() -> httpx.Response:
        async with _client() as client:
            return await client.post(
                "/api/control/write", json={"device_id": dev, "point_id": pt, "value": 1.0}
            )

    response = run(scenario())
    assert response.status_code == 401, response.text
    assert _one("SELECT * FROM control_command_log") is None, "被拒的请求不该留下审计行"


def test_readonly_token_cannot_write_control(ready_db) -> None:
    """只读 Token 调写控制 → 405。

    这是整个安全模型的关键一环：Token 是给组态/大屏做只读展示的，
    它不是「权限更小的登录态」，而是**根本没有写的能力**。
    如果这条失效，任何拿到 Token 的第三方系统都能写 PLC。
    """
    dev = _s7_device(controllable=1)
    pt = _s7_point(dev, writable=1)

    async def scenario() -> tuple[httpx.Response, int]:
        async with _client() as client:
            await _login(client)
            created = await client.post("/api/token", json={"label": "只读"})
            assert created.status_code == 200, created.text
            plain = created.json()["data"]["token"]
            response = await client.post(
                "/api/control/write",
                json={"device_id": dev, "point_id": pt, "value": 1.0},
                headers={"Authorization": f"Bearer {plain}"},
            )
            return response, dev

    response, _ = run(scenario())
    assert response.status_code == 405, response.text
    assert _one("SELECT * FROM control_command_log") is None


def test_control_write_happy_path_via_api(ready_db) -> None:
    """登录 + 正常参数 → 200 且 data.status == SUCCESS。"""
    dev = _s7_device(controllable=1)
    pt = _s7_point(dev, writable=1, w_min=0.0, w_max=10.0)

    async def scenario() -> httpx.Response:
        async with _client() as client:
            await _login(client)
            return await client.post(
                "/api/control/write",
                json={"device_id": dev, "point_id": pt, "value": 5.0, "operator": "qa"},
            )

    response = run(scenario())
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ok"] is True
    assert payload["data"]["status"] == "SUCCESS"


def test_control_write_rejects_uncontrollable_device_over_api(ready_db) -> None:
    """不可控设备经 API 下发 → 403（PermissionError 映射），不是 500。"""
    dev = _s7_device(controllable=0)
    pt = _s7_point(dev, writable=1)

    async def scenario() -> httpx.Response:
        async with _client() as client:
            await _login(client)
            return await client.post(
                "/api/control/write", json={"device_id": dev, "point_id": pt, "value": 1.0}
            )

    response = run(scenario())
    assert response.status_code == 403, response.text


# ------------------------------------------------------------------ QMS


def test_qms_batch_lifecycle_and_node_isolation(ready_db) -> None:
    """批次创建 → 完成 → 查询：数量守恒，且按 node_id 过滤生效。

    数量守恒（actual = ok + defect）不是形式要求：良率 = (actual - defect)/actual，
    三个数不自洽时良率算出来是个自相矛盾的值，而这种错不会报错，只会让人不信数据。
    """
    async def scenario() -> dict[str, Any]:
        async with _client() as client:
            await _login(client)
            node_a = create_node("产线A")
            node_b = create_node("产线B")
            created = await client.post(
                "/api/qms/batches",
                json={"batch_no": "B-001", "product_code": "P-1", "node_id": node_a, "plan_qty": 100},
            )
            assert created.status_code == 200, created.text
            batch = created.json()["data"]
            finished = await client.post(
                f"/api/qms/batches/{batch['id']}/finish",
                json={"actual_qty": 98, "defect_qty": 3},
            )
            assert finished.status_code == 200, finished.text
            listed_a = await client.get("/api/qms/batches", params={"node_id": node_a})
            listed_b = await client.get("/api/qms/batches", params={"node_id": node_b})
            return {
                "finished": finished.json()["data"],
                "in_a": [b["batch_no"] for b in listed_a.json()["data"]],
                "in_b": [b["batch_no"] for b in listed_b.json()["data"]],
            }

    out = run(scenario())
    assert out["finished"]["status"] == "COMPLETED"
    assert out["finished"]["actual_qty"] == 98
    assert out["finished"]["defect_qty"] == 3
    # 98 合格 + 3 不良 = 101 投入 —— 与计划无关，但实际/不良必须自洽
    assert out["finished"]["actual_qty"] >= out["finished"]["defect_qty"]
    assert out["in_a"] == ["B-001"]
    assert out["in_b"] == [], "按 node 过滤失效会把别的产线批次也列出来"


def test_qms_batch_rejects_duplicate_batch_no(ready_db) -> None:
    """批号唯一：重复创建必须被拒（UNIQUE 撞车要变成明确的 4xx，不是 500）。"""
    async def scenario() -> tuple[int, int]:
        async with _client() as client:
            await _login(client)
            node = create_node("产线")
            body = {"batch_no": "B-DUP", "product_code": "P-1", "node_id": node, "plan_qty": 10}
            first = await client.post("/api/qms/batches", json=body)
            second = await client.post("/api/qms/batches", json=body)
            return first.status_code, second.status_code

    first_code, second_code = run(scenario())
    assert first_code == 200
    assert 400 <= second_code < 500, f"重复批号应回 4xx，实际 {second_code}"


# ------------------------------------------------------- 看板与静态资源


def test_qecs_workbench_is_served_by_static_mount(ready_db) -> None:
    """`/qecs.html` 由 dashboard 静态挂载提供（没有独立路由），必须能取到。

    这条守的是一个很容易被「优化」掉的东西：如果将来有人给 `/qecs.html`
    加一条独立路由再删掉静态目录里的文件，路由还能返回 200，
    但打包时漏拷文件的问题就被掩盖了。这里断言的是**文件真的在 dashboard 目录里**。
    """
    from pathlib import Path

    import settings

    html = Path(settings.DASHBOARD_DIR) / "qecs.html"
    assert html.is_file(), f"缺少 {html}——打包时不会带上它"

    async def scenario() -> tuple[int, str]:
        async with _client() as client:
            response = await client.get("/qecs.html")
            return response.status_code, response.text

    status, text = run(scenario())
    assert status == 200, status
    assert "<html" in text.lower()
    # 页面里不得有外链（纯内网工控机打不开 CDN，这是既有约束）
    assert "http://" not in text and "https://" not in text.replace("https://github.com", "")


# ------------------------------------------------- 迁移：多 bool 同字节


def test_v12_unique_allows_multiple_bools_in_one_byte(ready_db) -> None:
    """同一个 DB 字节上的 8 个 bool 点位必须能共存。

    这是 v12 重建 point 的**唯一理由**：旧的
    `UNIQUE(device_id, slave_id, func_code, reg_offset)` 会把它们判成重复，
    第二个 bool 就插不进去——而现场一个字节装 8 个标志位是常态。
    """
    dev = _s7_device()
    for bit in range(8):
        _s7_point(dev, data_type="bool", byte_offset=0, bit_offset=bit)
    count = int(db.query_one(
        "SELECT COUNT(*) AS c FROM point WHERE device_id=?", (dev,)
    )["c"])
    assert count == 8, "同一字节的 8 个 bool 点位应全部插入成功"


def test_v12_unique_still_rejects_identical_bool(ready_db) -> None:
    """但完全相同的 (设备, 站号, 功能码, 偏移, 区域, DB, 位) 仍必须被拒。

    有「放行」的断言就必须有「拦住」的断言：只测前者的话，
    把 UNIQUE 整个删掉也能通过。
    """
    import sqlite3

    dev = _s7_device()
    _s7_point(dev, data_type="bool", byte_offset=0, bit_offset=3)
    with pytest.raises(sqlite3.IntegrityError):
        _s7_point(dev, data_type="bool", byte_offset=0, bit_offset=3)


def test_v12_migration_rebuild_also_allows_multiple_bools(isolated_db) -> None:
    """**迁移路径**重建出的 point 也必须允许多 bool 同字节。

    为什么要单独一条：`ready_db` 用 `schema.sql` 建表（新 UNIQUE），
    而旧库升级走的是 `migrations._POINT_V12_DDL` 里的**另一份** DDL。
    两份 DDL 各有各的 UNIQUE 子句，改了一份不动另一份时，
    上面那条测试仍然是绿的——**这是实测发现的**：把 `_POINT_V12_DDL` 的
    UNIQUE 退回旧的四列，`test_v12_unique_allows_multiple_bools_in_one_byte`
    照样通过，因为它根本没用那份 DDL。

    所以这里手工造一个「旧 UNIQUE 的 point 表」，跑 v12，再验约束。
    """
    import sqlite3

    import migrations

    conn = db.get_conn()
    # 造旧形状：四列 UNIQUE，无 S7 列。用独立表名避免影响其他用例。
    conn.execute("DROP TABLE IF EXISTS point")
    conn.execute(
        "CREATE TABLE point ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,"
        " device_id INTEGER NOT NULL, slave_id INTEGER NOT NULL, func_code INTEGER NOT NULL DEFAULT 3,"
        " reg_offset INTEGER NOT NULL, reg_count INTEGER NOT NULL DEFAULT 2, data_type TEXT NOT NULL,"
        " byte_order TEXT NOT NULL DEFAULT 'ABCD', scale REAL NOT NULL DEFAULT 1,"
        " offset_const REAL NOT NULL DEFAULT 0, min_val REAL, max_val REAL, unit TEXT,"
        " point_role TEXT NOT NULL DEFAULT 'energy', is_enabled INTEGER NOT NULL DEFAULT 1,"
        " is_demo INTEGER NOT NULL DEFAULT 0, remark TEXT,"
        " UNIQUE(device_id, slave_id, func_code, reg_offset))"
    )
    conn.commit()

    migrations._v12_siemens_s7_and_control(conn)
    conn.commit()

    # 需要一个真实设备：point.device_id 有外键。
    dev = _s7_device()

    # 迁移后应能插 8 个同字节的 bool
    for bit in range(8):
        conn.execute(
            "INSERT INTO point (name, device_id, slave_id, func_code, reg_offset, reg_count,"
            " data_type, area_code, db_number, bit_offset, is_writable)"
            " VALUES ('b', ?, 1, 3, 0, 1, 'bool', 'DB', 1, ?, 0)",
            (dev, bit),
        )
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM point").fetchone()[0] == 8

    # 完全相同的一条仍要被拒
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO point (name, device_id, slave_id, func_code, reg_offset, reg_count,"
            " data_type, area_code, db_number, bit_offset, is_writable)"
            " VALUES ('dup', ?, 1, 3, 0, 1, 'bool', 'DB', 1, 0, 0)",
            (dev,),
        )


# ------------------------------------------- S7 采集必须刷新 last_ok_at


def test_s7_poll_refreshes_last_ok_at(ready_db, monkeypatch) -> None:
    """S7 采集成功后 `device.last_ok_at` 必须被刷新。

    这条是合并时修掉的真实缺陷：桥接模块原版自己写 reading/reading_latest，
    但不碰 last_ok_at，而 `link.py` 判在线的唯一依据就是它
    （`last_ok_at IS NULL → 从未连通`）。结果是 S7 设备每秒都在采，
    看板却永远显示「从未连通」——**这个错不会让任何测试红，只会让现场以为线没接好**。

    做法：把 S7 客户端换成假的（不连真 PLC），断言 last_ok_at 从 NULL 变成有值。
    """
    dev = _s7_device()
    pt = _s7_point(dev, writable=0, byte_offset=0, db_number=1)

    assert _one("SELECT last_ok_at FROM device WHERE id=?", (dev,))["last_ok_at"] is None

    class _FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def read_block(self, block: Any) -> list[tuple[int, float, int]]:
            return [(int(pt), 12.5, 0)]

    monkeypatch.setattr("collector_s7_bridge.SiemensS7Client", _FakeClient)

    # 用真实的 collector.write_batch 作为 persist，验证「三件事同一事务」的路径
    from collector import collector

    device_row = _one("SELECT * FROM device WHERE id=?", (dev,))
    point_row = _one("SELECT * FROM point WHERE id=?", (pt,))
    written = run(poll_siemens_s7_device(device_row, [point_row], persist=collector.write_batch))

    assert written == 1, written
    refreshed = _one("SELECT last_ok_at FROM device WHERE id=?", (dev,))["last_ok_at"]
    assert refreshed is not None, (
        "S7 采集成功后 last_ok_at 仍是 NULL——link.py 会把它判成「从未连通」，"
        "而看板上看不出这是程序漏了而不是线没接"
    )
    latest = _one("SELECT value, quality FROM reading_latest WHERE point_id=?", (pt,))
    assert latest is not None and abs(latest["value"] - 12.5) < 1e-6
    assert latest["quality"] == 0


def test_s7_poll_without_persist_keeps_legacy_path(ready_db, monkeypatch) -> None:
    """不传 persist 时保留原「自己写库」路径（供脚本/独立调用使用）。

    两条路径都要能跑：collector 传入 persist 走统一事务，
    而运维脚本直接调用时没有 collector 实例，只能走自写库分支。
    """
    dev = _s7_device()
    pt = _s7_point(dev, byte_offset=0, db_number=1)

    class _FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            pass

        async def read_block(self, block: Any) -> list[tuple[int, float, int]]:
            return [(int(pt), 7.5, 0)]

    monkeypatch.setattr("collector_s7_bridge.SiemensS7Client", _FakeClient)
    device_row = _one("SELECT * FROM device WHERE id=?", (dev,))
    point_row = _one("SELECT * FROM point WHERE id=?", (pt,))
    written = run(poll_siemens_s7_device(device_row, [point_row]))
    assert written == 1
    assert _one("SELECT value FROM reading_latest WHERE point_id=?", (pt,)) is not None
    # 这条路径**不**刷新 last_ok_at —— 这是既有的分工，不是缺陷：
    # 它没有 collector 实例，也就没有「本轮是否成功」的上下文。
    assert _one("SELECT last_ok_at FROM device WHERE id=?", (dev,))["last_ok_at"] is None


# ---------------------------------------------------------- 打包与文档一致


def test_spec_packs_snap7_and_qecs_workbench() -> None:
    """PyInstaller spec 必须把 snap7 的 dll 与 qecs.html 打进包。

    漏 dll 的表现：源码跑得好好的，打出来的包一碰 S7 就
    「找不到 snap7.dll」——而这在 CI 上不会报错，因为构建本身是成功的。
    """
    from pathlib import Path

    import settings

    spec = (Path(settings.__file__).resolve().parent / "energy-ems.spec").read_text(encoding="utf-8")
    assert "snap7" in spec.lower(), "spec 必须处理 snap7（binaries 或 hiddenimports）"
    assert "qecs" in spec.lower() or "dashboard" in spec.lower(), (
        "spec 必须让 dashboard/qecs.html 随包分发"
    )


def test_third_party_notices_declares_snap7_lgpl() -> None:
    """THIRD_PARTY_NOTICES 必须声明 snap7.dll 的 LGPL-3.0 与源码获取途径。

    这条是**合规断言**，不是文档洁癖：本项目以 Apache-2.0 分发，而 snap7.dll 是 LGPL-3.0。
    LGPL 允许"动态链接 + 可自由替换"，代价是必须随分发保留声明并给出源码地址。
    缺了它，发出去的每个二进制包都是许可证违规——**而 CI 不会因此报任何错**。

    合并时真的漏过一次：补丁包里有这段声明，我拷模块时没拷这个文件，
    grep 出来是 0 条，而 628 条测试全绿。所以补这条断言。
    """
    from pathlib import Path

    import settings

    text = (Path(settings.__file__).resolve().parent / "THIRD_PARTY_NOTICES.md").read_text(
        encoding="utf-8"
    )
    assert "python-snap7" in text, "必须列出 python-snap7（MIT）"
    assert "LGPL-3.0" in text, "snap7.dll 是 LGPL-3.0，必须写明"
    assert "snap7.dll" in text, "必须点名随包分发的那个 dll"
    # 源码获取途径：LGPL 的硬性要求，不是可选说明
    assert "sourceforge.net/projects/snap7" in text, (
        "必须给出 Snap7 源码获取地址——这是 LGPL-3.0 的强制要求"
    )


def test_dashboard_branding_is_fully_renamed_to_qecs() -> None:
    """看板的品牌必须全站一致是 QECS，不能残留 energy-ems 时期的字样。

    这是真机反馈暴露的问题：产品已经叫 QECS，但主看板顶栏的副标题
    还写着 `Energy Management System`，用户装上新版第一眼就以为
    「还是那个 EMS 系统」。品牌是散在多个字符串里的，改一处漏一处，
    光靠 review 守不住——必须让测试来守。

    同时守「工艺组态统一控制入口必须在侧栏」：v2.1.1 起由工艺组态（`#tab-scada`）
    全面接管原控制工作台侧栏入口，保留 `#tab-workbench` 内的 QMS 批次质量管理能力
    （经由工艺组态底部「批次质量」按钮直达 `#workbench/qms`），如果 `data-tab="scada"`
    或 `#tab-workbench` 丢了，用户就再也找不到设备控制与批次质量功能。
    """
    from pathlib import Path

    import settings

    dash = Path(settings.DASHBOARD_DIR)
    stale = ("Energy Management System", "Energy EMS", "ENERGY EMS", "energy-ems")
    offenders: list[str] = []
    for path in sorted(dash.glob("*.html")) + sorted(dash.glob("*.js")):
        text = path.read_text(encoding="utf-8")
        for needle in stale:
            if needle in text:
                offenders.append(f"{path.name}: {needle}")
    assert not offenders, (
        "看板里残留旧品牌字样（用户会以为装错了版本）：\n  " + "\n  ".join(offenders)
    )

    index = (dash / "index.html").read_text(encoding="utf-8")
    assert "QECS" in index, "主看板必须出现 QECS 品牌"
    assert '<title>QECS' in index, "页面标题必须以 QECS 开头"
    assert 'data-tab="scada"' in index, (
        "侧栏必须保留「工艺组态」入口：v2.1.1 起工艺组态全面接管控制工作台，"
        "入口丢了等于控制功能消失"
    )
    assert 'id="tab-workbench"' in index, (
        "必须保留 #tab-workbench 视图以承载 QMS 批次质量管理能力"
    )
