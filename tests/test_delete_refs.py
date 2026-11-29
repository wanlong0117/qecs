"""B0 删除死锁急救回归：评审报告 P0-1 / P0-2 / P0-3 与路线图 B0 验收表。

每条用例对应一个曾经「界面上永久删不掉」的现场场景：
  · 点位/设备用过远程控制（control_command_log NOT NULL 外键）；
  · 节点/计量表开过生产批次（qms_batch）；
  · 节点有子节点（node.parent_id 自引用）。

修复前三者都只回一句「常见于告警规则、表-点位关联」的兜底 409，把人指错方向；
且控制记录/批次没有任何删除接口。这里锁定：预检报出具体引用方与清理路径、
结构化 blockers、归档后删除的出口、以及全部清理后实体可删且外键完整。
"""
from __future__ import annotations

import csv
import itertools
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

import db
import main
import settings
from helpers import create_device, create_meter, create_node, create_point, link_point, run

PASSWORD = "ems2026"


@pytest.fixture
def archive_root(tmp_path, monkeypatch) -> Path:
    """归档目录指到临时目录：既验证「从 settings 推导」，也不污染仓库 logs/。"""
    root: Path = tmp_path / "logs"
    monkeypatch.setattr(settings, "LOG_DIR", root)
    return root / "archive"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://qecs")


async def _login(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/login", json={"password": PASSWORD})
    assert response.status_code == 200, response.text


_LOG_SEQ = itertools.count(1)


def _next_log_seq() -> int:
    """单调递增序号，替代时钟做唯一性来源。

    见 `_control_log` 里的注释：`time.time_ns()` 在 Windows py3.11/3.12 上精度不足，
    连续插入会撞 `UNIQUE(cmd_uuid)`。计数器与平台时钟无关，永远单调。
    """
    return next(_LOG_SEQ)


def _control_log(device_id: int, point_id: int, *, status: str = "SUCCESS",
                 issued_at: int | None = None, addr: str = "DB1.DBD0") -> int:
    return int(db.execute(
        "INSERT INTO control_command_log (cmd_uuid, device_id, point_id, operator, target_addr, "
        "write_value, status, issued_at) VALUES (?,?,?,?,?,?,?,?)",
        # 唯一性必须靠计数器，不能用 `time.time_ns()`：
        # Windows 上 py3.11/3.12 的时钟精度会退化到毫秒级，同一个列表推导里连续
        # 插三条会拿到相同的纳秒值 → `UNIQUE constraint failed:
        # control_command_log.cmd_uuid`。这个 bug 只在 Windows 旧版本 CI 上现形
        # （Linux 与 py3.13 的时钟更细，本地和 ubuntu 全绿），是典型的
        # "works on my machine"。计数器与平台时钟无关。
        (f"uuid-{_next_log_seq()}", device_id, point_id, "admin", addr, 1.5, status,
         int(issued_at if issued_at is not None else time.time() - 3600)),
    ))


def _batch(node_id: int, *, meter_id: int | None = None, batch_no: str = "B20261128-01",
           status: str = "COMPLETED") -> int:
    return int(db.execute(
        "INSERT INTO qms_batch (batch_no, product_code, node_id, meter_id, start_ts, end_ts, status) "
        "VALUES (?,?,?,?,?,?,?)",
        (batch_no, "P-01", node_id, meter_id, 1767225600,
         None if status == "RUNNING" else 1767229200, status),
    ))


def _fk_clean() -> bool:
    return not db.get_conn().execute("PRAGMA foreign_key_check").fetchall()


async def _delete(client: httpx.AsyncClient, url: str) -> tuple[int, dict[str, Any]]:
    response = await client.delete(url)
    return response.status_code, response.json()


def _tables(body: dict[str, Any]) -> set[str]:
    return {b["table"] for b in body["data"]["blockers"]}


# ---------------------------------------------------------------- P0-1 控制记录


def test_point_with_control_log_is_blocked_with_actionable_hint(ready_db, archive_root):
    """验收①：点位有 1 条控制日志 → 不再是笼统 409，而是指明控制记录 + 清理接口。"""
    device = create_device()
    point = create_point(device)
    _control_log(device, point, addr="DB1.DBX0.2")

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            status, body = await _delete(client, f"/api/config/point/{point}")
            assert status == 409, body
            assert "设备控制记录" in body["error"]
            assert "DB1.DBX0.2" in body["error"]
            assert f"/api/control/logs?point_id={point}" in body["error"]
            assert "常见于告警规则" not in body["error"]
            assert body["data"]["code"] == "FK_CONFLICT"
            blocker = body["data"]["blockers"][0]
            assert blocker["table"] == "control_command_log"
            assert blocker["count"] == 1
            assert blocker["route"]

    run(scenario())
    assert db.query_one("SELECT id FROM point WHERE id=?", (point,)) is not None


def test_archive_then_delete_point_and_device_succeeds(ready_db, archive_root):
    """验收②：归档清理控制记录后，点位与设备都能删除，CSV 内容与被删行一致。"""
    device = create_device()
    point = create_point(device)
    log_ids = [_control_log(device, point) for _ in range(3)]

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            status, body = await _delete(client, f"/api/config/device/{device}")
            assert status == 409 and {"control_command_log", "point"} <= _tables(body), body

            status, body = await _delete(client, f"/api/control/logs?device_id={device}")
            assert status == 200, body
            assert body["data"]["deleted"] == 3
            archived = Path(body["data"]["archive"])
            assert archived.parent == archive_root
            with archived.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            assert sorted(int(r["id"]) for r in rows) == sorted(log_ids)
            assert all(r["readback_value"] == "" for r in rows), "NULL 必须输出为空列"

            assert (await _delete(client, f"/api/config/point/{point}"))[0] == 200
            assert (await _delete(client, f"/api/config/device/{device}"))[0] == 200

    run(scenario())
    assert db.query_one("SELECT id FROM device WHERE id=?", (device,)) is None
    assert db.query_one("SELECT 1 FROM event_log WHERE code='CTRL_LOG_ARCHIVED'") is not None
    assert _fk_clean()


def test_control_log_delete_endpoints_guard_rails(ready_db, archive_root):
    """单条删除 404 / 无条件 400 / 执行中的 PENDING 400；陈旧 PENDING 允许清理。"""
    device = create_device()
    point = create_point(device)
    fresh = _control_log(device, point, status="PENDING", issued_at=int(time.time()))
    stale = _control_log(device, point, status="PENDING", issued_at=int(time.time()) - 86400)

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            assert (await _delete(client, "/api/control/logs/999999"))[0] == 404
            status, body = await _delete(client, "/api/control/logs")
            assert status == 400 and "至少指定" in body["error"]
            status, body = await _delete(client, f"/api/control/logs/{fresh}")
            assert status == 400 and "执行中" in body["error"]
            status, body = await _delete(client, f"/api/control/logs/{stale}")
            assert status == 200 and body["data"]["deleted"] == 1

    run(scenario())
    assert db.query_one("SELECT id FROM control_command_log WHERE id=?", (fresh,)) is not None
    assert db.query_one("SELECT id FROM control_command_log WHERE id=?", (stale,)) is None


def test_delete_endpoints_require_login_and_reject_readonly_token(ready_db, archive_root):
    """新增的删除接口同样受 require_auth 与只读 Token 方法闸门保护。"""
    async def scenario() -> None:
        async with _client() as client:
            assert (await client.delete("/api/control/logs/1")).status_code == 401
            assert (await client.delete("/api/qms/batches/1")).status_code == 401
            bearer = {"Authorization": "Bearer ems_fake"}
            assert (await client.delete("/api/control/logs/1", headers=bearer)).status_code == 405
            assert (await client.delete("/api/qms/batches/1", headers=bearer)).status_code == 405

    run(scenario())


# ---------------------------------------------------------------- P0-2 生产批次


def test_node_and_meter_with_batch_are_blocked_with_batch_no(ready_db, archive_root):
    """验收③：节点/计量表下有批次 → 提示里出现批号与清理接口。"""
    node = create_node("2号产线")
    meter = create_meter(node, name="产线表")
    _batch(node, meter_id=meter, batch_no="B20261128-01")

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            status, body = await _delete(client, f"/api/config/meter/{meter}")
            assert status == 409, body
            assert "「B20261128-01」" in body["error"]
            assert f"/api/qms/batches?meter_id={meter}" in body["error"]
            status, body = await _delete(client, f"/api/config/node/{node}")
            assert status == 409, body
            assert {"qms_batch", "meter"} <= _tables(body)
            assert "「B20261128-01」" in body["error"]

    run(scenario())


def test_batch_delete_rejects_running_and_archives_null_as_empty(ready_db, archive_root):
    """D2：RUNNING 拒绝；其余归档后删除，可空的 meter_id 在 CSV 里是空列而不是 "None"。"""
    node = create_node("3号产线")
    running = _batch(node, batch_no="RUN-1", status="RUNNING")
    done = _batch(node, batch_no="DONE-1", status="COMPLETED")

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            status, body = await _delete(client, f"/api/qms/batches/{running}")
            assert status == 400 and "RUN-1" in body["error"] and "结束批次" in body["error"]
            status, body = await _delete(client, f"/api/qms/batches?node_id={node}")
            assert status == 400, "批量删除里混有 RUNNING 也必须整体拒绝"
            assert (await _delete(client, "/api/qms/batches/999999"))[0] == 404
            assert (await _delete(client, "/api/qms/batches"))[0] == 400

            status, body = await _delete(client, f"/api/qms/batches/{done}")
            assert status == 200 and body["data"]["deleted"] == 1
            with Path(body["data"]["archive"]).open(encoding="utf-8-sig", newline="") as handle:
                row = next(csv.DictReader(handle))
            assert row["batch_no"] == "DONE-1"
            assert row["meter_id"] == "" and row["remark"] == ""
            assert "None" not in row.values()

    run(scenario())
    assert db.query_one("SELECT id FROM qms_batch WHERE id=?", (running,)) is not None
    assert db.query_one("SELECT id FROM qms_batch WHERE id=?", (done,)) is None
    assert db.query_one("SELECT 1 FROM event_log WHERE code='QMS_BATCH_ARCHIVED'") is not None


# ---------------------------------------------------------------- P0-3 子节点


def test_node_with_children_is_blocked_with_child_names(ready_db, archive_root):
    """验收④：节点有子节点 → 指明「组织树子节点」并列出名字。"""
    parent = create_node("1号楼")
    create_node("1F", parent_id=parent)
    create_node("2F", parent_id=parent)

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            status, body = await _delete(client, f"/api/config/node/{parent}")
            assert status == 409, body
            assert "组织树子节点" in body["error"] and "「1F」" in body["error"]
            blocker = body["data"]["blockers"][0]
            assert blocker["table"] == "node" and blocker["count"] == 2

    run(scenario())


# ---------------------------------------------------------------- 既有行为 + 完整清理


def test_alert_rule_only_keeps_v020_contract(ready_db, archive_root):
    """验收⑤：只被告警规则挡住时，400 + 文案与 v0.2.0 逐字一致，并附 blockers。"""
    device = create_device()
    db.execute(
        "INSERT INTO alert_rule (rule_type, name, device_id, created_at, updated_at) "
        "VALUES ('device_offline', 'R1', ?, ?, ?)",
        (device, int(time.time()), int(time.time())),
    )

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            status, body = await _delete(client, f"/api/config/device/{device}")
            assert status == 400, body
            assert body["error"] == "该记录仍被告警规则引用：「R1」；请先到「告警配置」删除或改绑这些规则"
            assert _tables(body) == {"alert_rule"}

    run(scenario())


def test_full_chain_cleanup_then_delete_leaves_fk_clean(ready_db, archive_root):
    """验收⑥：控制记录 + 批次 + 子节点全部按提示处理后，整条链可删，外键检查无输出。"""
    root = create_node("总厂")
    line = create_node("产线", parent_id=root)
    device = create_device()
    db.execute("UPDATE device SET node_id=? WHERE id=?", (line, device))
    point = create_point(device)
    meter = create_meter(line, name="产线表")
    link_point(meter, point)
    _control_log(device, point)
    _batch(line, meter_id=meter)

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            assert (await _delete(client, f"/api/control/logs?device_id={device}"))[0] == 200
            assert (await _delete(client, f"/api/qms/batches?node_id={line}"))[0] == 200
            for url in (f"/api/config/meter/{meter}", f"/api/config/point/{point}",
                        f"/api/config/device/{device}", f"/api/config/node/{line}",
                        f"/api/config/node/{root}"):
                status, body = await _delete(client, url)
                assert status == 200, (url, body)

    run(scenario())
    for table in ("node", "device", "point", "meter", "qms_batch", "control_command_log"):
        assert int(db.query_one(f"SELECT COUNT(*) AS c FROM {table}")["c"]) == 0, table
    assert _fk_clean()
