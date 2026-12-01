"""v0.2.0 批次 1 —— QA 独立验证（新眼睛，不复用工程师用例的断言路径）。

本文件只做加法：不改动 `tests/test_v020_*.py` 里的任何用例。存在意义是「用另一条
路径证明同一件事」，尤其是工程师用例可能自带盲区的三处：

  A. WinSW 把 `<log mode>` 从 roll-by-size-time 改成 none 之后，「服务模式日志
     仍然可查」这条语义是否还有**真正**的断言撑住 —— 不是断言类名，而是断言
     XML 注入的 `EMS_LOG_TO_FILE` 确实被 settings 读到、且 main 用默认参数配置日志。
  B. 迁移原子性：工程师的守卫用例如果换成 `executescript` 会不会也通过？会通过就
     说明守卫是假的。这里断言的是「逐条 execute 下 6 个对象一个不留」+「_V11_DDL
     必须是 8 条 tuple 而非字符串」。
  C. 只读 Token：非 GET 的 405 必须是 JSON；**不带** Bearer 时不能被这条 405 挡掉。

约定：用 `isolated_db` / `ready_db` 夹具（conftest.py），不做会污染仓库的 I/O。
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

import auth
import db
import logging_config
import main
import migrations
from aggregation import aggregator, clamp_retention, load_retention, save_retention
from helpers import add_reading, create_device, create_point, run
from settings import SECONDS_PER_DAY, day_floor

ROOT: Path = Path(__file__).resolve().parent.parent
V11_TABLES: tuple[str, ...] = ("alert_rule", "alert_state", "api_token", "retention_policy")
#: QECS 2.0 在 v13/v14 新增的两张表。单独一个常量而不是并进 V11_TABLES：
#: 那张清单是「v11 建了哪 4 张」的历史事实，混进后加的会让「v11 到底建了什么」说不清。
QECS_TABLES: tuple[str, ...] = ("control_command_log", "qms_batch")
#: v15（SCADA HMI）新增的两张表：多级权限用户表、组态视图表（同时在 node/device/point/alert_state 补列）。
V15_TABLES: tuple[str, ...] = ("user_account", "scada_view")
#: v16（SCADA Phase 4）新增的一张表：按栋/按楼层错峰定时排程表。
V16_TABLES: tuple[str, ...] = ("floor_schedule",)


# ======================================================================
# 工具
# ======================================================================
def _client() -> httpx.AsyncClient:
    """ASGI 直连（不起真实端口）。中间件照常执行，因此能验证 token_guard。"""
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app), base_url="http://qa"
    )


def _bearer(plain: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {plain}"}


async def _login(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/login", json={"password": "ems2026"})
    assert response.status_code == 200, response.text


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {str(row[0]) for row in rows}


def _legacy_schema_sql() -> str | None:
    """取 v0.1.10（批次 1 之前）的 schema.sql；仓库历史不可用时返回 None。"""
    try:
        completed = subprocess.run(
            ["git", "show", "09592b8:schema.sql"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout or None


# ======================================================================
# A. 回归与「测试是否被放宽」
# ======================================================================
def test_winsw_service_mode_logs_are_reachable_end_to_end() -> None:
    """把「日志必须可查」拆成三段链，任何一段断了都必须红。

    `<log mode="none"/>` 本身不再保证有日志；保证来自
    XML `<env EMS_LOG_TO_FILE=1>` -> settings.LOG_TO_FILE -> main.setup_logging()。
    工程师只断言了第 1 段与前两段的字符串存在性，这里补第 2、3 段的行为断言。
    """
    xml = (ROOT / "scripts" / "windows" / "energy-ems-service.xml").read_text(encoding="utf-8")

    # 第 1 段：WinSW 不写日志，且确实注入了 EMS_LOG_TO_FILE=1
    assert re.search(r'<log\s+mode="none"\s*/>', xml), "WinSW 必须关闭 stdout 重定向"
    assert re.search(r'<env\s+name="EMS_LOG_TO_FILE"\s+value="1"\s*/>', xml), (
        "服务模式下必须注入 EMS_LOG_TO_FILE=1，否则 WinSW 不写、应用也不写，日志彻底丢失"
    )

    # 第 2 段：那个环境变量名必须真的是 settings 读的那个（行为验证，不是字符串匹配）
    env: dict[str, str] = {**os.environ, "EMS_LOG_TO_FILE": "1"}
    probe = subprocess.run(
        [sys.executable, "-c", "import settings; print(int(settings.LOG_TO_FILE))"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert probe.returncode == 0, probe.stderr
    assert probe.stdout.strip() == "1", (
        "XML 注入了 EMS_LOG_TO_FILE=1 但 settings.LOG_TO_FILE 仍为假："
        f"两侧变量名已经分叉（settings 输出 {probe.stdout!r}）"
    )

    # 第 3 段：main.py 必须以默认参数调用 setup_logging（不能在调用点硬编码 to_file=False）
    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    calls = re.findall(r"setup_logging\(([^)]*)\)", main_src)
    assert "setup_logging()" in main_src, f"main.py 必须以默认参数调用 setup_logging，实际：{calls}"
    assert not any("to_file" in call for call in calls), (
        f"main.py 在调用点写死了 to_file，会让 EMS_LOG_TO_FILE 失效：{calls}"
    )


# ======================================================================
# B. 迁移
# ======================================================================
def test_real_v0110_database_upgrades_to_v11_without_losing_rows(isolated_db, tmp_path) -> None:
    """用 v0.1.10 的 schema.sql 建**真旧库**再升级。

    工程师的版本是先建 v11 再从库里 DROP 掉 4 张表「退化」成 v10 —— 那 13 张表仍然
    出自当前 schema.sql，绕过了 v2~v10 整条迁移链。这里用的是提交 09592b8 里那份
    真正的旧 schema，从 0 版本一路迁到 11。

    为什么必须带 `isolated_db`：`apply_migrations()` 内部会调 `db.log_event()`，走的是
    **全局** db 连接。若全局连接未初始化，`get_conn()` 会连到 `app_dir()/energy.db`——
    仓库里正好遗留着一个开发库（且被 .gitignore 忽略），于是本地「通过」但实际往开发库
    写脏审计行，而干净克隆/CI 上直接报 `no such table: event_log`。用夹具把全局连接
    锁到临时库才能真正隔离。
    """
    legacy = _legacy_schema_sql()
    if legacy is None:
        pytest.skip("仓库历史不可用（浅克隆/无 git），无法取 v0.1.10 schema.sql")

    dbfile: Path = tmp_path / "legacy.db"
    conn: sqlite3.Connection = sqlite3.connect(dbfile)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(legacy)
        conn.commit()

        names = _table_names(conn)
        assert len(names) == 13, f"v0.1.10 应有 13 张表，实际 {sorted(names)}"
        assert not (set(V11_TABLES) & names), "旧库里不该有 v11 四表"

        now: int = 1767225600
        conn.execute("INSERT INTO node (id,name) VALUES (1,'A栋')")
        conn.execute(
            "INSERT INTO device (id,name,protocol,host,port) VALUES (1,'网关','modbus_tcp','10.0.0.5',502)"
        )
        conn.execute(
            "INSERT INTO point (id,name,device_id,slave_id,reg_offset,data_type) "
            "VALUES (1,'总电量',1,1,0,'u32')"
        )
        conn.execute("INSERT INTO meter (id,name,node_id,category_id) VALUES (1,'1号表',1,1)")
        conn.execute("INSERT INTO meter_point (meter_id,point_id,role) VALUES (1,1,'reading')")
        for index in range(5):
            conn.execute(
                "INSERT INTO reading (point_id,ts,value,quality) VALUES (1,?,?,0)",
                (now + index * 60, 100.0 + index),
            )
        conn.execute(
            "INSERT INTO reading_latest (point_id,ts,value,quality) VALUES (1,?,101.0,0)", (now,)
        )
        for hour in range(3):
            conn.execute(
                "INSERT INTO hourly (meter_id,hour_start,energy_wh) VALUES (1,?,?)",
                (now + hour * 3600, 1000 + hour),
            )
        conn.execute(
            "INSERT INTO daily (meter_id,day_start,energy_wh,is_final) VALUES (1,?,3000,1)", (now,)
        )
        conn.execute("INSERT INTO tariff (id,name,price_cent,is_default) VALUES (1,'平价',80,1)")
        conn.execute(
            "INSERT INTO event_log (ts,level,source,code,message) VALUES (?,'info','api','OLD','老库审计行')",
            (now,),
        )
        conn.execute(
            "INSERT INTO manual_reading (point_id,ts,value,operator) VALUES (1,?,2999,'u')", (now,)
        )
        conn.commit()

        tracked: tuple[str, ...] = (
            "node", "device", "point", "energy_category", "meter", "meter_point",
            "reading", "reading_latest", "hourly", "daily", "tariff", "event_log",
            "manual_reading",
        )
        before: dict[str, int] = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tracked
        }

        applied: int = migrations.apply_migrations(conn)

        # QECS 2.0 + SCADA HMI 迁移链到 v16：老库从 0 一路补齐 16 条。
        assert applied == migrations.SCHEMA_VERSION, (
            f"老库应从 0 一路迁到 {migrations.SCHEMA_VERSION}，实际应用 {applied} 条"
        )
        assert migrations.current_version(conn) == migrations.SCHEMA_VERSION
        names_after = _table_names(conn)
        assert set(V11_TABLES) <= names_after, f"缺表：{set(V11_TABLES) - names_after}"
        assert set(QECS_TABLES) <= names_after, f"缺 QECS 表：{set(QECS_TABLES) - names_after}"
        assert set(V15_TABLES) <= names_after, f"缺 v15 表：{set(V15_TABLES) - names_after}"
        assert set(V16_TABLES) <= names_after, f"缺 v16 表：{set(V16_TABLES) - names_after}"
        assert len(names_after) == 24, (
            f"应为 13 老表 + 4 张 v11 表 + 2 张 QECS 表 + 2 张 v15 表 + 1 张 v16 表 + 1 张 v17 表 + schema_version，实际 {sorted(names_after)}"
        )

        for table, count in before.items():
            after = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            assert after == count, f"{table} 行数变了：{count} -> {after}"

        # 值本身也要还在（不只是行数）
        assert conn.execute(
            "SELECT value FROM reading WHERE point_id=1 ORDER BY ts LIMIT 1"
        ).fetchone()[0] == 100.0
        assert conn.execute("SELECT message FROM event_log WHERE code='OLD'").fetchone()[0] == "老库审计行"
        assert "parity" in {row[1] for row in conn.execute("PRAGMA table_info(device)")}
    finally:
        conn.close()


def test_v11_ddl_is_a_tuple_of_eight_statements() -> None:
    """`_V11_DDL` 必须是 8 条独立语句的 tuple。

    这不是风格洁癖：一旦退回成一个 executescript 字符串，`apply_migrations` 的
    BEGIN IMMEDIATE 会被隐式 COMMIT 掉，中途失败就无法整体回滚（实测泄漏 7 个对象）。
    """
    assert isinstance(migrations._V11_DDL, tuple), "_V11_DDL 必须是 tuple，否则原子性失效"
    assert len(migrations._V11_DDL) == 8, f"应为 8 条语句，实际 {len(migrations._V11_DDL)}"
    for statement in migrations._V11_DDL:
        assert isinstance(statement, str)
        assert ";" not in statement.rstrip().rstrip(";"), f"单条语句内不能含分号：{statement[:40]}"


def test_v11_failure_rolls_back_every_object(isolated_db, tmp_path) -> None:
    """前 6 条正常 + 第 7 条冲突：6 个对象一个不留、版本仍 10、异常上抛。

    独立的数据库文件与独立的注入方案（工程师用的是第 3 条非法列名），
    避免「他的用例本身写错」也被一起放过。带 `isolated_db` 的原因同上一条：
    `apply_migrations` 会顺带写 `event_log`，必须锁到临时库。
    """
    legacy = _legacy_schema_sql()
    if legacy is None:
        pytest.skip("仓库历史不可用（浅克隆/无 git）")

    dbfile: Path = tmp_path / "atomic.db"
    conn: sqlite3.Connection = sqlite3.connect(dbfile)
    try:
        conn.executescript(legacy)
        conn.commit()
        before = {
            (row[0], row[1])
            for row in conn.execute("SELECT type, name FROM sqlite_master")
        }

        original = migrations._V11_DDL
        # 第 7 条故意与第 6 条建的 api_token 表冲突
        broken: tuple[str, ...] = (*original[:6], "CREATE TABLE api_token (id INTEGER)")
        migrations._V11_DDL = broken
        try:
            with pytest.raises(sqlite3.Error):
                migrations.apply_migrations(conn)
        finally:
            migrations._V11_DDL = original

        after = {
            (row[0], row[1])
            for row in conn.execute("SELECT type, name FROM sqlite_master")
        }
        leaked = after - before - {("table", "schema_version")}
        assert not leaked, f"迁移失败后残留了对象（原子性被破坏）：{sorted(leaked)}"
        assert int(
            conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] or 0
        ) == 10, "失败的迁移绝不能留下版本记录"
    finally:
        conn.close()


def test_v11_ddl_and_schema_sql_agree_on_full_definition() -> None:
    """两处 DDL 漂移检查：不只比列，还比外键与索引定义。"""
    def build_from_ddl() -> sqlite3.Connection:
        connection = sqlite3.connect(":memory:")
        for target in ("device", "meter", "point"):
            connection.execute(f"CREATE TABLE {target} (id INTEGER PRIMARY KEY)")
        for statement in migrations._V11_DDL:
            connection.execute(statement)
        return connection

    def fingerprint(connection: sqlite3.Connection, table: str) -> dict[str, Any]:
        columns = [
            (row["cid"], row["name"], row["type"], row["notnull"], row["dflt_value"], row["pk"])
            for row in connection.execute(f"PRAGMA table_info({table})")
        ]
        foreign_keys = sorted(
            (row["from"], row["table"], row["to"], row["on_delete"])
            for row in connection.execute(f"PRAGMA foreign_key_list({table})")
        )
        indexes: list[Any] = []
        for row in connection.execute(f"PRAGMA index_list({table})"):
            info = tuple(col["name"] for col in connection.execute(f"PRAGMA index_info({row['name']})"))
            if row["origin"] == "c":
                sql_row = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE name=?", (row["name"],)
                ).fetchone()
                indexes.append(("explicit", row["name"], row["unique"], info, _normalize(sql_row["sql"])))
            else:
                indexes.append((row["origin"], row["unique"], info))
        return {"columns": columns, "foreign_keys": foreign_keys, "indexes": sorted(indexes, key=str)}

    def _normalize(sql: str | None) -> str:
        without_comments = re.sub(r"--[^\n]*", "", sql or "")
        return re.sub(r"\s+", " ", without_comments).strip()

    fresh = sqlite3.connect(":memory:")
    migrated = build_from_ddl()
    try:
        fresh.row_factory = sqlite3.Row
        migrated.row_factory = sqlite3.Row
        fresh.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))

        for table in V11_TABLES:
            assert fingerprint(fresh, table) == fingerprint(migrated, table), (
                f"{table} 的完整定义在新装库与升级库之间已经分叉"
            )

        explicit = [
            row["name"]
            for row in fresh.execute(
                "SELECT name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
            )
            if any(table in (row["sql"] or "") for table in V11_TABLES)
        ]
        assert len(explicit) == 4, f"v11 应建 4 个显式索引，实际 {explicit}"
        for name in explicit:
            fresh_sql = fresh.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]
            moved_sql = migrated.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()
            assert moved_sql is not None, f"迁移侧缺索引 {name}"
            assert _normalize(fresh_sql) == _normalize(moved_sql[0]), f"索引 {name} 定义漂移"
    finally:
        fresh.close()
        migrated.close()


def test_apply_migrations_is_idempotent_and_survives_version_row_loss(isolated_db) -> None:
    """连续两次返回 0；手工删掉**最新**版本记录后重跑仍然成功（表已存在也不炸）。

    ⚠️ 删的必须是最新那条：`apply_migrations` 用 `version <= MAX(version)` 判是否跳过，
    所以删中间某条不会让它重跑。既有设计如此，本用例只是要验「重跑安全」。
    """
    connection = db.get_conn()
    latest: int = migrations.SCHEMA_VERSION
    assert migrations.current_version(connection) == latest
    assert migrations.apply_migrations(connection) == 0
    assert migrations.apply_migrations(connection) == 0

    db.execute("DELETE FROM schema_version WHERE version=?", (latest,))
    assert migrations.current_version(connection) == latest - 1

    assert migrations.apply_migrations(connection) == 1
    assert migrations.current_version(connection) == latest
    assert set(V11_TABLES) <= _table_names(connection)
    assert set(QECS_TABLES) <= _table_names(connection)


def test_init_db_on_empty_file_reaches_v15_with_21_business_tables(tmp_path, monkeypatch) -> None:
    """空库路径：没有 schema_version、没有任何表，init_db() 一次建全。

    `db._conn` 由本用例**手动**置空与复原，不用 `monkeypatch.setattr(db, "_conn", ...)`：
    monkeypatch 的还原发生在用例函数返回之后，会把先前保存的**连接对象**（可能已被 close）
    重新塞回 `db._conn`，于是后续用例 `get_conn()` 拿到一个已关闭的连接、只在特定用例
    顺序下炸。这类「偶发、换顺序才出现」的失败最难查，所以宁可自己管。
    """
    if db._conn is not None:
        db._conn.close()
    db._conn = None
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "fresh.db")
    try:
        db.init_db()
        connection = db.get_conn()
        names = _table_names(connection)
        assert migrations.current_version(connection) == migrations.SCHEMA_VERSION
        assert len(names) == 24, f"22 张业务表 + schema_version，实际 {sorted(names)}"
        assert set(V11_TABLES) <= names
        assert set(QECS_TABLES) <= names
        assert set(V15_TABLES) <= names
        assert set(V16_TABLES) <= names
    finally:
        if db._conn is not None:
            db._conn.close()
        db._conn = None


# ======================================================================
# C. Token 安全
# ======================================================================
def test_api_token_table_never_stores_plaintext(ready_db) -> None:
    """整表逐列扫明文 + 哈希必须是 64 位 hex，且 prefix 是前 8 位。"""
    created = auth.create_token("组态王只读")
    plain: str = created["token"]

    row = db.query_one("SELECT * FROM api_token WHERE id=?", (created["id"],))
    assert row is not None
    for key in row.keys():
        value = row[key]
        assert value is None or plain not in str(value), f"api_token.{key} 里出现了明文"

    digest: str = str(row["token_hash"])
    assert re.fullmatch(r"[0-9a-f]{64}", digest), f"token_hash 不是 64 位小写 hex：{digest}"
    assert digest == hashlib.sha256(plain.encode("utf-8")).hexdigest()
    assert row["prefix"] == plain[:8]
    assert plain.startswith("ems_") and len(plain) == 47


def test_non_get_with_bearer_is_405_json(ready_db) -> None:
    """POST/PUT/DELETE + Bearer 一律 405，且响应体是 JSON（不是裸 500，更不是 HTML）。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            plain: str = (
                await client.post("/api/token", json={"label": "只读"})
            ).json()["data"]["token"]
            headers = _bearer(plain)

            for method, path, payload in (
                ("POST", "/api/daily", {"x": 1}),
                ("PUT", "/api/config/retention", {"reading_days": 30, "event_log_max_rows": 20000}),
                ("DELETE", "/api/token/1", None),
                ("PATCH", "/api/config/node/1", {"name": "改名"}),
            ):
                response = await client.request(method, path, json=payload, headers=headers)
                assert response.status_code == 405, f"{method} {path} 期望 405，实际 {response.status_code}"
                assert response.headers["content-type"].startswith("application/json"), (
                    f"{method} {path} 的 405 不是 JSON：{response.headers.get('content-type')}"
                )
                body = response.json()
                assert body["ok"] is False and body["error"]

    run(scenario())


def test_non_get_without_bearer_is_not_blocked_by_token_guard(ready_db) -> None:
    """不带 Bearer 时**不能**被这条 405 挡掉，必须走正常鉴权（401）。

    这条用例的意义：防止有人把方法闸门写成「所有非 GET 一律 405」，
    那样匿名用户会拿到误导性的 405，而且真正的鉴权失败被掩盖。
    """
    async def scenario() -> None:
        async with _client() as client:
            for method, path, payload in (
                ("GET", "/api/daily", None),
                ("POST", "/api/settle", {"day_start": None}),
                ("PUT", "/api/config/retention", {"reading_days": 30, "event_log_max_rows": 20000}),
                ("DELETE", "/api/token/1", None),
            ):
                response = await client.request(method, path, json=payload)
                assert response.status_code == 401, (
                    f"{method} {path} 无凭据时期望 401（鉴权失败），实际 {response.status_code}"
                )
                assert response.json()["ok"] is False

    run(scenario())


def test_bearer_is_rejected_while_default_password_is_active(isolated_db) -> None:
    """默认密码状态下，**有效** Token 也必须 403 —— 否则就是绕过强制改密的后门。"""
    assert auth.must_change_password() is True, "夹具应处于「仍用默认密码」状态"
    created = auth.create_token("默认密码下签发")

    async def scenario() -> None:
        async with _client() as client:
            response = await client.get("/api/daily", headers=_bearer(created["token"]))
            assert response.status_code == 403, (
                f"默认密码状态下 Token 应 403，实际 {response.status_code}：{response.text}"
            )
            assert "默认密码" in response.json()["error"]

    run(scenario())


def test_revoked_wrong_and_prefixless_tokens_are_401(ready_db) -> None:
    """吊销后 / 错误 Token / 缺 `ems_` 前缀 —— 三种都要 401，且不泄漏原因。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            created: dict[str, Any] = (
                await client.post("/api/token", json={"label": "待吊销"})
            ).json()["data"]
            plain: str = created["token"]

            assert (await client.get("/api/daily", headers=_bearer(plain))).status_code == 200

            await client.delete(f"/api/token/{created['id']}")
            revoked = await client.get("/api/daily", headers=_bearer(plain))
            assert revoked.status_code == 401, f"吊销后应 401，实际 {revoked.status_code}"

            wrong = await client.get("/api/daily", headers=_bearer("ems_" + "A" * 43))
            assert wrong.status_code == 401

            no_prefix = await client.get("/api/daily", headers=_bearer("A" * 47))
            assert no_prefix.status_code == 401, "缺 ems_ 前缀必须 401（预检就该挡掉）"

            # 三个失败响应的文案必须一致，不给枚举信号
            assert revoked.json()["error"] == wrong.json()["error"] == no_prefix.json()["error"]

    run(scenario())


def test_last_used_at_is_written_at_most_once_per_throttle_window(ready_db, monkeypatch) -> None:
    """同一 Token 连发 5 次，`last_used_at` 的 UPDATE 只允许发生 1 次。

    用「数 SQL 语句」而不是「看时间戳变化」，才能区分「没写」与「写了同一个值」。
    """
    real_execute = db.execute
    updates: list[str] = []

    def counting_execute(sql: str, params: tuple | list = ()) -> int:
        if "UPDATE api_token SET last_used_at" in sql:
            updates.append(sql)
        return real_execute(sql, params)

    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            plain: str = (
                await client.post("/api/token", json={"label": "轮询大屏"})
            ).json()["data"]["token"]
            headers = _bearer(plain)

            auth._TOKEN_TOUCH.clear()
            monkeypatch.setattr(db, "execute", counting_execute)
            for _ in range(5):
                response = await client.get("/api/daily", headers=headers)
                assert response.status_code == 200, response.text

    run(scenario())
    assert len(updates) == 1, f"60 秒窗口内 last_used_at 被写了 {len(updates)} 次，应只写 1 次"
    assert len(auth._TOKEN_TOUCH) == 1


def test_token_cannot_mint_another_token(ready_db) -> None:
    """用只读 Token 调 `POST /api/token` 必须被拒，且库里不能多出一条。"""
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            plain: str = (
                await client.post("/api/token", json={"label": "原始 Token"})
            ).json()["data"]["token"]
            before = int(db.query_one("SELECT COUNT(*) AS c FROM api_token")["c"])

            attempt = await client.post(
                "/api/token", json={"label": "自我续命"}, headers=_bearer(plain)
            )
            assert attempt.status_code == 405, (
                f"Token 自建 Token 必须被拒，实际 {attempt.status_code}"
            )
            after = int(db.query_one("SELECT COUNT(*) AS c FROM api_token")["c"])
            assert after == before, "被拒的请求不得创建 Token 行"

            # GET /api/token 也拒（此时是 api_token.py 的显式检查，中间件放行 GET）
            listing = await client.get("/api/token", headers=_bearer(plain))
            assert listing.status_code == 405
            assert "会话登录" in listing.json()["error"]

    run(scenario())


def test_bearer_takes_priority_over_cookie_in_both_directions(ready_db) -> None:
    """显式声明的 Bearer 必须压过浏览器自动带的 Cookie，两个方向都要成立。

    只测「错 Token + 好 Cookie -> 401」不够：反方向（好 Token + 坏 Cookie -> 200）
    同样是「Bearer 优先」的推论，而且它防止有人把实现改成「Cookie 缺失才看 Bearer」。
    """
    async def scenario() -> None:
        async with _client() as client:
            await _login(client)
            created: dict[str, Any] = (
                await client.post("/api/token", json={"label": "优先性"})
            ).json()["data"]
            good_token = _bearer(created["token"])

            # 方向一：Cookie 有效 + Bearer 无效 -> 401（不得静默回落到 Cookie）
            bad_bearer = await client.get(
                "/api/daily", headers=_bearer("ems_" + "Q" * 43)
            )
            assert bad_bearer.status_code == 401, (
                f"Bearer 存在但不合法时必须 401，实际 {bad_bearer.status_code}（疑似回落到 Cookie）"
            )

            # 方向二：Bearer 有效 + 垃圾 Cookie -> 200（Bearer 单独就够用）
            ok = await client.get(
                "/api/daily",
                headers={**good_token, "Cookie": "ems_session=definitely-not-a-session"},
            )
            assert ok.status_code == 200, f"有效 Bearer 应放行，实际 {ok.status_code}"

            # 方向三：吊销后即使 Cookie 仍然有效也必须 401
            await client.delete(f"/api/token/{created['id']}")
            after_revoke = await client.get("/api/daily", headers=good_token)
            assert after_revoke.status_code == 401
            assert (await client.get("/api/daily")).status_code == 200, "Cookie 会话不该被 Token 吊销影响"

    run(scenario())


# ======================================================================
# D. 日志
# ======================================================================
@pytest.fixture
def clean_logging():
    """把 logging_config 的模块级状态、ems logger 与 uvicorn 三条 logger 全部复原。

    为什么必须连 uvicorn 一起管：`LOG_TO_FILE=1` 时 `setup_logging()` 会接管
    `uvicorn` / `uvicorn.error` / `uvicorn.access`（挂上我们的文件 handler 并置
    `propagate=False`），同时把模块级 `_UVICORN_TAKEOVER` 置为 True。
    早期版本只复原了 `ems` logger，结果是**一条用例把 uvicorn 的 handler 换成已关闭的
    临时文件、并把接管标志留在 True**，污染后续用例（实测确认）。
    """
    logger = logging.getLogger("ems")
    saved_handlers = list(logger.handlers)
    saved_configured = logging_config._CONFIGURED
    saved_reason = logging_config._FALLBACK_REASON
    saved_takeover = logging_config._UVICORN_TAKEOVER
    saved_uvicorn = {
        name: (
            list(logging.getLogger(name).handlers),
            logging.getLogger(name).level,
            logging.getLogger(name).propagate,
        )
        for name in logging_config._UVICORN_LOGGERS_FOR_RESET
    }

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    logging_config._CONFIGURED = False
    logging_config._FALLBACK_REASON = ""
    logging_config._UVICORN_TAKEOVER = False
    yield

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # noqa: BLE001 - 关不掉不影响用例结论
            pass
    for handler in saved_handlers:
        logger.addHandler(handler)
    logging_config._CONFIGURED = saved_configured
    logging_config._FALLBACK_REASON = saved_reason
    logging_config._UVICORN_TAKEOVER = saved_takeover
    for name, (handlers, level, propagate) in saved_uvicorn.items():
        third = logging.getLogger(name)
        for handler in list(third.handlers):
            if handler not in handlers:
                try:
                    handler.close()
                except Exception:  # noqa: BLE001
                    pass
        third.handlers = handlers
        third.setLevel(level)
        third.propagate = propagate


def test_uvicorn_takeover_flag_follows_file_mode(clean_logging, tmp_path, monkeypatch) -> None:
    """接管标志必须跟着「要不要落文件」走，两个方向都要确定。

    这条是防「状态泄漏」的确定性版本：不依赖用例执行顺序，直接验
    `setup_logging()` 对 `_UVICORN_TAKEOVER` 的赋值契约。服务模式下 main.py 靠
    这个标志决定 `uvicorn.run(log_config=...)` 传什么，标志错了整条接管就白做。

    只硬性断言**必须接管的那两条**（`uvicorn` / `uvicorn.error`）——漏掉它们的后果是
    「服务起不来、日志里连 traceback 都没有」。`uvicorn.access` 是否一并接管属于策略选择：
    有 `settings.LOG_ACCESS` 开关时跟随该开关（默认关，避免大屏秒级轮询把 10MB×14 份刷满），
    没有这个开关的版本则是无条件接管。两种都验，不对某一版实现写死。
    """
    import settings as settings_module

    def assert_taken_over(names: tuple[str, ...], handler: logging.Handler) -> None:
        for name in names:
            third = logging.getLogger(name)
            assert third.handlers == [handler], f"{name} 没有接管到同一个 handler 实例"
            assert third.level == logging.INFO, (
                f"{name} 不设级别会继承 root 的 WARNING，INFO 的启动行被静默丢弃"
            )
            assert third.propagate is False, f"{name} 会把同一条记录再往 root 送一遍"

    def reset_state() -> None:
        """模拟「新进程」：上一轮留下的 handler 必须先清掉，否则验的是残留而非本次行为。"""
        logging_config._CONFIGURED = False
        logging_config._FALLBACK_REASON = ""
        logging_config._UVICORN_TAKEOVER = False
        logging.getLogger("ems").handlers = []
        for name in logging_config._UVICORN_LOGGERS_FOR_RESET:
            logging.getLogger(name).handlers = []

    mandatory = ("uvicorn", "uvicorn.error")
    has_access_switch = hasattr(settings_module, "LOG_ACCESS")

    # ---- 落盘模式：必须接管；access 跟随开关（无开关的版本 = 无条件接管）----
    monkeypatch.setattr(settings_module, "LOG_TO_FILE", True)
    for log_access in ((False, True) if has_access_switch else (True,)):
        if has_access_switch:
            monkeypatch.setattr(settings_module, "LOG_ACCESS", log_access)
        reset_state()

        logging_config.setup_logging(log_dir=tmp_path / f"logs-{log_access}")
        assert logging_config.uvicorn_log_takeover() is True, (
            "落盘模式必须置位，否则 main 会传回 LOGGING_CONFIG、接管被 dictConfig 覆盖"
        )
        handler = logging.getLogger("ems").handlers[0]
        assert_taken_over(mandatory, handler)

        if log_access:
            assert_taken_over(("uvicorn.access",), handler)
        else:
            access = logging.getLogger("uvicorn.access")
            assert access.handlers == [], (
                "access 开关关闭时不该接管 uvicorn.access（秒级轮询会刷满日志文件）"
            )
            # 只把 handler 摘掉还不够：`uvicorn.access` 的父 logger `uvicorn` **挂着**我们
            # 的文件 handler，propagate 若仍为 True，record 会绕上去照样落盘、开关形同虚设。
            # 这一步才是让 EMS_LOG_ACCESS 真正生效的一环，必须单独钉住。
            assert access.propagate is False, (
                "access 关闭时必须切断 propagate，否则 record 经父 logger uvicorn 绕回文件"
            )

    # ---- stdout 模式：不得接管，且不能残留上一次的 handler ----
    reset_state()
    monkeypatch.setattr(settings_module, "LOG_TO_FILE", False)
    logging_config.setup_logging(log_dir=tmp_path / "logs-stdout")
    assert logging_config.uvicorn_log_takeover() is False, "stdout 模式不得接管，否则控制台格式会变"
    for name in logging_config._UVICORN_LOGGERS_FOR_RESET:
        third = logging.getLogger(name)
        assert third.handlers == [], f"{name} 仍残留上一次接管的 handler"


def test_file_logging_attaches_only_the_rotating_file_handler(clean_logging, tmp_path, monkeypatch) -> None:
    """`LOG_TO_FILE=1`：只挂 DailySizeRotatingFileHandler，且一个 StreamHandler 都没有。"""
    import settings as settings_module

    monkeypatch.setattr(settings_module, "LOG_TO_FILE", True)
    logging_config.setup_logging(log_dir=tmp_path / "logs")

    handlers = logging.getLogger("ems").handlers
    assert len(handlers) == 1, f"只应有 1 个 handler（单一真源），实际 {handlers}"
    assert isinstance(handlers[0], logging_config.DailySizeRotatingFileHandler)
    assert not any(type(h) is logging.StreamHandler for h in handlers)
    assert logging_config.log_file_active() is True
    assert logging_config.log_file_fallback_reason() == ""


def test_stdout_logging_attaches_only_a_stream_handler(clean_logging, tmp_path, monkeypatch) -> None:
    """`LOG_TO_FILE=0`：只挂 stdout，行为与 v0.1.10 一致。"""
    import settings as settings_module

    monkeypatch.setattr(settings_module, "LOG_TO_FILE", False)
    logging_config.setup_logging(log_dir=tmp_path / "logs")

    handlers = logging.getLogger("ems").handlers
    assert len(handlers) == 1
    assert type(handlers[0]) is logging.StreamHandler
    assert logging_config.log_file_active() is False
    assert not (tmp_path / "logs").exists(), "stdout 模式下不该创建日志目录"


def test_unwritable_dir_falls_back_to_stdout_and_records_event(
    clean_logging, isolated_db, monkeypatch
) -> None:
    """目录建不出来时：setup_logging 不抛、回落 stdout、原因能被 lifespan 记成事件。"""
    import pathlib

    real_mkdir = pathlib.Path.mkdir

    def boom(self, *args: Any, **kwargs: Any) -> None:
        if self.name == "logs":
            raise PermissionError(13, "Permission denied", str(self))
        real_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "mkdir", boom)
    # 正常情况下这里是「日志把服务搞挂」的高危点，必须不抛
    logging_config.setup_logging(to_file=True, log_dir=Path("/nonexistent-root/logs"))

    handlers = logging.getLogger("ems").handlers
    assert len(handlers) == 1
    assert type(handlers[0]) is logging.StreamHandler, "不可写必须回落 stdout"
    reason = logging_config.log_file_fallback_reason()
    assert reason.startswith("PermissionError"), f"回落原因应记录异常类型，实际 {reason!r}"
    assert logging_config.log_file_active() is False

    # lifespan 侧的补记：main._log_destination() 必须在 event_log 留一条可查证据
    # 注意：不要在这里 monkeypatch.undo()——那会把 isolated_db 夹具对 db 路径的补丁
    # 一并撤掉，全局连接会指向一个已关闭的库。
    main._log_destination()
    row = db.query_one(
        "SELECT * FROM event_log WHERE code='LOG_FILE_FALLBACK' ORDER BY id DESC"
    )
    assert row is not None, "日志回落必须在事件日志里留痕，否则现场无从知道日志去哪了"
    assert row["level"] == "warn"
    assert "PermissionError" in str(row["message"])


# ======================================================================
# E. 保留策略
# ======================================================================
def test_retention_defaults_when_table_is_empty(isolated_db) -> None:
    """表为空（老库刚升到 v11）→ 回落 90 天 / 20000 条，与 v0.1.10 一致。"""
    assert db.query_one("SELECT COUNT(*) AS c FROM retention_policy")["c"] == 0
    assert load_retention() == (90, 20000)


def test_retention_hand_edited_values_are_clamped_on_read(isolated_db) -> None:
    """运维直接改库把天数写成 0 / 99999，读出来必须是 7 / 3650 —— 读写共用同一个 clamp。"""
    save_retention(90, 20000)

    db.execute("UPDATE retention_policy SET reading_days=0, event_log_max_rows=0 WHERE id=1")
    assert load_retention() == (7, 1000), "手改成 0 后必须被夹到下限，否则第二天会把原始读数删空"

    db.execute("UPDATE retention_policy SET reading_days=99999, event_log_max_rows=99999999 WHERE id=1")
    assert load_retention() == (3650, 1000000)

    # 写入侧与读取侧必须给出同一结果（同一个函数，不是各写一份）
    assert clamp_retention(0, 0) == (7, 1000)
    assert save_retention(1, 1) == (7, 1000)
    assert load_retention() == (7, 1000)


def test_purge_uses_configured_retention_days(isolated_db) -> None:
    """把天数设成 7 后，8 天前的读数被删、6 天前的留下。"""
    device_id: int = create_device()
    point_id: int = create_point(device_id)

    now: int = 1767225600 + 3600
    base: int = day_floor(now)
    old_ts: int = base - 8 * SECONDS_PER_DAY
    fresh_ts: int = base - 6 * SECONDS_PER_DAY
    add_reading(point_id, old_ts, 10.0)
    add_reading(point_id, fresh_ts, 20.0)
    assert int(db.query_one("SELECT COUNT(*) AS c FROM reading")["c"]) == 2

    save_retention(7, 20000)
    removed: int = aggregator.purge_old_readings(now=now)

    assert removed == 1, f"7 天策略下应只删 8 天前那 1 行，实际删了 {removed}"
    rows = db.query("SELECT ts FROM reading ORDER BY ts")
    assert [int(row["ts"]) for row in rows] == [fresh_ts], "6 天前的读数不该被删"
