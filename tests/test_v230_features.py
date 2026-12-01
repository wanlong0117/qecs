"""QECS v2.3.0 新增功能单元测试：归档脚本、Schema v17 分时电价、飞书/通用 Webhook、AI 快捷指令。"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import alert
import db
import main
import migrations
import settings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import archive_db  # noqa: E402


def test_archive_old_readings_dry_run_and_execute(tmp_path: Path) -> None:
    """历史读数归档：dry-run 不删库，正式归档切出旧数据并保留近期数据。"""
    db_path = tmp_path / "energy.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE reading (id INTEGER PRIMARY KEY, point_id INTEGER, ts INTEGER, value REAL, quality TEXT, raw_text TEXT)"
    )
    now = int(time.time())
    old_ts = now - 120 * 86400
    recent_ts = now - 5 * 86400
    conn.execute("INSERT INTO reading VALUES (1, 10, ?, 12.3, 'good', '')", (old_ts,))
    conn.execute("INSERT INTO reading VALUES (2, 10, ?, 45.6, 'good', '')", (recent_ts,))
    conn.commit()
    conn.close()

    dry = archive_db.archive_old_readings(db_path, days=90, dry_run=True)
    assert dry["matched_rows"] == 1
    assert dry["archived_rows"] == 0

    res = archive_db.archive_old_readings(db_path, days=90, vacuum=True)
    assert res["archived_rows"] == 1
    arch_path = Path(str(res["archive_path"]))
    assert arch_path.exists()

    conn = sqlite3.connect(db_path)
    remaining = conn.execute("SELECT id FROM reading").fetchall()
    conn.close()
    assert remaining == [(2,)]

    arch = sqlite3.connect(arch_path)
    archived = arch.execute("SELECT id, value FROM reading_archive").fetchall()
    arch.close()
    assert archived == [(1, 12.3)]


def test_v17_tariff_policy_migration_and_cost_api(isolated_db: Path) -> None:
    """Schema v17：默认分时电价落库，且 /api/report/tariffs 与 cost-summary 真能算出结果。

    这里**直接调 handler 函数**而不是走 HTTP 客户端：原稿断言 `status_code in (200, 401)`
    太松——401 在进入 handler 之前就返回了，于是 handler 里的 `db.query_all`（不存在的
    函数）和 `hourly.bucket_ts`（不存在的列）这两处硬错误全被放过去了，接口实际上一点
    数据都返回不了。直接调函数才能把「能不能跑通」这件事真正测到。
    """
    conn = db.get_conn()
    assert migrations.current_version(conn) == 18
    cnt = conn.execute("SELECT COUNT(*) FROM tariff_policy").fetchone()[0]
    assert cnt == 8

    import api_report

    # 1) 电价规则可读，且默认 8 条按时段返回
    tar = api_report.list_tariffs()
    assert tar["ok"] is True
    assert len(tar["data"]["rules"]) == 8
    assert {r["period_name"] for r in tar["data"]["rules"]} == {"尖峰", "高峰", "平段", "低谷"}

    # 2) 成本核算能落到 hourly 的真实列上（hour_start / energy_wh）并分时段累计
    with db.transaction() as c:
        now = int(time.time())
        c.execute(
            "INSERT INTO hourly (meter_id, hour_start, energy_wh, avg_power, max_power, sample_cnt) "
            "VALUES (9001, ?, ?, 0, 0, 1)",
            (now - 3600, 2_000_000),   # 2 kWh
        )
    cost = api_report.cost_summary(days=1)
    assert cost["ok"] is True
    data = cost["data"]
    assert data["currency"] == "CNY"
    assert data["total_kwh"] >= 2.0
    assert data["total_cost"] > 0
    assert data["breakdown"], "必须按时段给出分解，否则分时电价形同虚设"


def test_cost_summary_uses_local_hour_not_utc(isolated_db: Path) -> None:
    """cost-summary 必须把 hourly.hour_start（UTC）换算成本地小时再匹配时段。

    东八区下 UTC 02:00 == 本地 10:00（尖峰）。若直接拿 UTC 小时去比，
    会把尖峰算成低谷，电费差 4 倍——这种错不会报异常，只会让数字悄悄变错。
    """
    import api_report

    with db.transaction() as c:
        c.execute("DELETE FROM hourly")
        # 取当前整点，再平移到「本地 10:00」：local_hour(ts) = (ts//3600 + TZ) % 24
        ts = int(time.time()) // 3600 * 3600
        current_local = (ts // 3600 + settings.TZ_OFFSET_HOURS) % 24
        ts += (10 - current_local) * 3600
        assert settings.local_hour(ts) == 10, "构造失败，本地小时不是 10"
        c.execute(
            "INSERT INTO hourly (meter_id, hour_start, energy_wh, avg_power, max_power, sample_cnt) "
            "VALUES (9002, ?, ?, 0, 0, 1)",
            (ts, 1_000_000),  # 1 kWh
        )

    data = api_report.cost_summary(days=2)["data"]
    # 本地 10:00 属「尖峰」，单价 1.25 元/kWh
    assert "尖峰" in data["breakdown"], f"本地 10:00 应匹配尖峰，实际 {data['breakdown']}"
    assert data["breakdown"]["尖峰"]["unit_price"] == 1.25


def test_feishu_and_generic_webhook_templates(monkeypatch: pytest.MonkeyPatch) -> None:
    """飞书与通用 JSON Webhook 模板可正确组包并判定成功/失败响应。"""
    msg = alert.AlertMessage(
        rule_id=1,
        rule_type="device_offline",
        target_key="device:2",
        severity="error",
        title="空压机断线",
        detail="连续 3 次超时",
    )

    feishu = alert.FeishuTemplate(secret="test-secret")
    body = feishu.build_payload(msg)
    assert body["msg_type"] == "text"
    assert "sign" in body and "timestamp" in body
    assert feishu.parse_response(200, json.dumps({"code": 0}).encode())[0] is True
    assert feishu.parse_response(200, json.dumps({"code": 19021, "msg": "bad sign"}).encode())[0] is False

    generic = alert.GenericWebhookTemplate()
    gbody = generic.build_payload(msg)
    assert gbody["event"] == "qecs_alert"
    assert gbody["severity"] == "error"
    assert generic.parse_response(204, b"")[0] is True
    assert generic.parse_response(502, b"bad gateway") == (False, True, "HTTP 502")

    monkeypatch.setattr(settings, "ALERT_CHANNEL", "feishu")
    assert isinstance(alert.build_notifier().template, alert.FeishuTemplate)
    monkeypatch.setattr(settings, "ALERT_CHANNEL", "webhook")
    assert isinstance(alert.build_notifier().template, alert.GenericWebhookTemplate)


def test_ai_presets_registered() -> None:
    """AI 只读助手预设快捷指令已注册且包含日报与批次对比。"""
    import ai_sidecar

    assert "daily_report" in ai_sidecar.QUICK_PRESETS
    assert "batch_compare" in ai_sidecar.QUICK_PRESETS
