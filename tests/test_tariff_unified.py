"""电价单一真相源：结算链路与成本核算同源、跨午夜时段、升级与显式迁移。"""
from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

import pytest

import api_report
import db
import migrations
import tariff
from settings import MILLI_PER_KWH, local_hour

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import migrate_tariff_legacy  # noqa: E402


def _set_rules(rows: list[tuple[str, str, str, float]]) -> None:
    db.execute("DELETE FROM tariff_policy WHERE energy_type='electricity'")
    for name, start, end, yuan in rows:
        db.execute(
            "INSERT INTO tariff_policy "
            "(energy_type, period_name, start_hhmm, end_hhmm, unit_price) "
            "VALUES ('electricity', ?, ?, ?, ?)",
            (name, start, end, yuan),
        )


def test_cross_midnight_segment_matches_both_sides(isolated_db: Path) -> None:
    """22:00→08:00 低谷必须同时覆盖 23:00 与 03:00（旧整点模型表达不了）。"""
    assert tariff.matches_hhmm("23:00", "22:00", "08:00")
    assert tariff.matches_hhmm("03:00", "22:00", "08:00")
    assert not tariff.matches_hhmm("12:00", "22:00", "08:00")
    assert tariff.matches_hhmm("15:00", "00:00", "00:00")  # 全天兜底

    _set_rules([("低谷", "22:00", "08:00", 0.32), ("其他", "08:00", "22:00", 0.98)])
    segments = tariff._segments(tariff.load_tariffs())
    assert {s["name"] for s in segments} == {"低谷", "其他"}
    low = next(s for s in segments if s["name"] == "低谷")
    assert low["crosses_midnight"] is True
    assert tariff.price_at(23, segments, None) == pytest.approx(32.0)
    assert tariff.price_at(3, segments, None) == pytest.approx(32.0)
    assert tariff.price_at(12, segments, None) == pytest.approx(98.0)


def test_settlement_and_cost_summary_share_one_price(isolated_db: Path) -> None:
    """同一小时数据，日结算与 /api/report/cost-summary 必须算出同一个价。"""
    _set_rules([("尖峰", "10:00", "12:00", 1.25), ("平段", "00:00", "00:00", 0.65)])
    # 构造本地 10:00 的整点（hour_start 存 UTC）
    ts = int(time.time())
    hour = (10 - 8) % 24
    hour_start = (ts // 86400) * 86400 + hour * 3600
    energy = MILLI_PER_KWH  # 1 kWh
    db.execute(
        "INSERT INTO hourly (meter_id, hour_start, energy_wh, avg_power, max_power, sample_cnt) "
        "VALUES (9001, ?, ?, 0, 0, 1)", (hour_start, energy)
    )
    assert local_hour(hour_start) == 10

    cost = tariff.cost_for_hourly([(hour_start, energy)])
    assert cost.cost_cent == 125  # 1 kWh × 1.25 元 = 125 分

    data = api_report.cost_summary(days=90)["data"]
    assert data["breakdown"]["尖峰"]["kwh"] == pytest.approx(1.0)
    assert data["breakdown"]["尖峰"]["unit_price"] == 1.25
    assert data["total_cost"] == pytest.approx(1.25)


def test_legacy_config_api_writes_new_source(ready_db: Path) -> None:
    """旧契约 /api/config/tariff 改价后，结算必须立刻读到新价。"""
    from fastapi.testclient import TestClient
    import main

    db.execute("DELETE FROM tariff_policy WHERE energy_type='electricity'")
    with TestClient(main.app) as client:
        assert client.post("/api/login", json={"password": "ems2026"}).status_code == 200
        resp = client.post("/api/config/tariff", json={
            "name": "平价", "price_cent": 80,
        })
        assert resp.status_code == 200, resp.text
        created = resp.json()["data"]
        assert created["price_cent"] == 80
        assert created["start_hour"] is None  # 全天兜底的旧契约表示

        changed = client.put(f"/api/config/tariff/{created['id']}",
                             json={"price_cent": 90}).json()["data"]
        assert changed["price_cent"] == 90

    row = db.query_one("SELECT unit_price FROM tariff_policy WHERE id=?", (created["id"],))
    assert float(row["unit_price"]) == pytest.approx(0.9)
    assert tariff.cost_for_hourly([]).mode == "flat"


def test_v18_migration_imports_legacy_only_when_new_table_empty(isolated_db: Path) -> None:
    """v18 只在新表为空时迁旧表，避免覆盖现场已配好的分时电价。"""
    assert migrations.current_version(db.get_conn()) == migrations.SCHEMA_VERSION

    # 场景一：新表已有配置 -> 不迁
    db.execute("DELETE FROM tariff_policy WHERE energy_type='electricity'")
    db.execute(
        "INSERT INTO tariff_policy (energy_type, period_name, start_hhmm, end_hhmm, unit_price) "
        "VALUES ('electricity','自建','00:00','00:00',0.42)"
    )
    db.execute("INSERT INTO tariff (name, price_cent, is_default) VALUES ('旧价', 80, 1)")
    conn = db.get_conn()
    migrations._v18_retire_legacy_tariff(conn)
    assert db.query_one(
        "SELECT COUNT(*) AS c FROM tariff_policy WHERE energy_type='electricity'"
    )["c"] == 1
    assert float(db.query_one(
        "SELECT unit_price FROM tariff_policy WHERE period_name='自建'"
    )["unit_price"]) == pytest.approx(0.42)

    # 场景二：新表为空 -> 迁入，分转元、整数小时转 HH:MM
    db.execute("DELETE FROM tariff_policy WHERE energy_type='electricity'")
    migrations._v18_retire_legacy_tariff(db.get_conn())
    rows = db.query("SELECT * FROM tariff_policy ORDER BY id")
    assert len(rows) == 1
    assert rows[0]["period_name"] == "旧价"
    assert rows[0]["start_hhmm"] == "00:00" and rows[0]["end_hhmm"] == "00:00"
    assert float(rows[0]["unit_price"]) == pytest.approx(0.8)
    # v18 不写 event_log（避免破坏既有升级用例的「行数不变」约定），
    # 版本切换由 schema_version 记录。
    assert db.query_one("SELECT 1 FROM schema_version WHERE version=18") is not None


def test_explicit_legacy_import_script(tmp_path: Path) -> None:
    """手动迁移脚本：dry-run 不写库，--replace 以旧表为准覆盖。"""
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        "CREATE TABLE tariff (id INTEGER PRIMARY KEY, name TEXT, price_cent INTEGER, "
        "start_hour INTEGER, end_hour INTEGER, is_default INTEGER);"
        "CREATE TABLE tariff_policy (id INTEGER PRIMARY KEY, energy_type TEXT, period_name TEXT, "
        "start_hhmm TEXT, end_hhmm TEXT, unit_price REAL, currency TEXT, is_active INTEGER, "
        "updated_at TEXT);"
        "CREATE TABLE event_log (id INTEGER PRIMARY KEY, ts INTEGER, level TEXT, source TEXT, "
        "code TEXT, message TEXT, ref_id INTEGER);"
        "INSERT INTO tariff VALUES (1,'旧峰',120,10,12,0);"
        "INSERT INTO tariff_policy VALUES (1,'electricity','默认','00:00','00:00',0.65,'CNY',1,'');"
    )
    conn.commit()
    conn.close()

    dry = migrate_tariff_legacy.migrate(db_path, dry_run=True, replace=False)
    assert dry["legacy"] == 1 and dry["to_insert"] == 1
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT COUNT(*) FROM tariff_policy").fetchone()[0] == 1
    conn.close()

    result = migrate_tariff_legacy.migrate(db_path, dry_run=False, replace=True)
    assert result["deleted"] == 1
    conn = sqlite3.connect(db_path)
    rows = conn.execute("SELECT period_name, start_hhmm, end_hhmm, unit_price FROM tariff_policy").fetchall()
    conn.close()
    assert rows == [("旧峰", "10:00", "12:00", pytest.approx(1.2))]
