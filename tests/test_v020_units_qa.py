"""批次 3（单位解耦）**独立 QA 判据** —— 与 `test_v020_units.py`（实现者判据）分开。

分工：
  · `test_v020_units.py` 验「工程师说它做了什么」；
  · 本文件验**设计承诺能不能被推翻**：每条先自己造攻击场景，再断言承诺成立。

三条方法论上的硬要求（都是被实际问题逼出来的）：

1. **「逐字节不变」必须与旧实现数值对照，不能靠肉眼。**
   旧实现用 `git show <OLD_REV>:reports.py` 现场取，取不到就 skip。
   旧实现的副本**不进仓库**——否则仓库里就有两份实现，比没有对照更糟。

2. **看板语义只能用「跑真实脚本」验，不能用文本切片断言。**
   同一条单位规则被写在 Python 与 JS 两处，文本断言只能证明「这句话还写着」，
   看不见语义分叉。所以看板部分全部走 `jsunits`（引擎 `tests/js/dashboard_units.cjs`），
   与实现者的用例共用同一份机器。

3. **node 缺失一律 skip，不 fail。** 见 `jsunits.require_node` 的说明。

日切点（第 7 节的 `test_daystart_matches_backend_day_floor`）：**曾**是 `xfail(strict=True)`
  的「已知缺陷档案」，`dayStart()` 修好后已摘标记、改为三组切点（0/8/22）的正向守卫。
  **留着 xfail 标记不是「留个备份」，是留一条假装在防的守卫**：缺陷消失了它才红，
  而任何新的日切点回归它照样 xfail 不报红。标记的唯一红信号是「我好了」。
"""
from __future__ import annotations

import importlib.util
import pathlib
import subprocess

import openpyxl
import pytest

import db
import reports
from aggregation import aggregator
from api_data import data_service
from helpers import create_meter, create_node
from reports import HEADERS, TOTAL_PLACEHOLDER, ReportService
from settings import MILLI_PER_KWH, SECONDS_PER_DAY

import jsunits

ROOT: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent
HTML: pathlib.Path = ROOT / "dashboard" / "index.html"

# 单位解耦提交的父提交：唯一用来做数值对照的基线。
OLD_REV: str = "da789be^"

BASE: int = 1_767_225_600  # 2026-01-01 00:00 UTC，且是某周周一


# ---------------------------------------------------------------------------
# 数据工厂（本文件自备，不复用工程侧私有 helper）
# ---------------------------------------------------------------------------
def _category(unit: str, name: str) -> int:
    return int(db.execute("INSERT INTO energy_category (name, unit) VALUES (?,?)", (name, unit)))


def _meter(category_id: int, name: str, node_id: int, purpose: str = "total") -> int:
    return create_meter(node_id, name=name, category_id=category_id, purpose=purpose)


def _daily(meter_id: int, day_start: int, energy_wh: int, cost_cent: int = 0) -> None:
    db.execute(
        "INSERT INTO daily (meter_id, day_start, energy_wh, cost_cent, covered_hours)"
        " VALUES (?,?,?,?,24)",
        (meter_id, day_start, energy_wh, cost_cent),
    )


def _rows(*specs: tuple[str, int, int]) -> list[dict]:
    """构造报表行（`_normalize` 之后的形状）：(unit, energy_wh, cost_cent)。"""
    return [
        {"period": "2026-01-01", "meter_name": f"m{i}", "purpose": "total", "node_name": "n",
         "unit": unit, "energy_wh": wh, "cost_cent": cent,
         "energy_kwh": round(wh / 1_000_000, 2), "cost_yuan": round(cent / 100.0, 2),
         "peak_power": "", "covered_hours": 24, "shutdown_hours": 0, "final_text": "是"}
        for i, (unit, wh, cent) in enumerate(specs)
    ]


def _xlsx_total_row(blob: bytes) -> list:
    import io

    sheet = openpyxl.load_workbook(io.BytesIO(blob)).active
    for row in sheet.iter_rows(values_only=True):
        if row and str(row[0]) == "合计":
            return list(row)
    raise AssertionError("报表里没有合计行")


def _xlsx_note(blob: bytes) -> str:
    import io

    sheet = openpyxl.load_workbook(io.BytesIO(blob)).active
    return " ".join(
        str(cell.value) for row in sheet.iter_rows() for cell in row
        if isinstance(cell.value, str) and cell.value.startswith(("说明", "本报表"))
    )


def _cell_text(cell) -> str:
    """reportlab 的单元格是 Paragraph，`str()` 只会得到对象 repr，得取 .text。"""
    text = getattr(cell, "text", None)
    return str(text) if text is not None else str(cell)


# ---------------------------------------------------------------------------
# 旧实现（`da789be^`）现场取，取不到就 skip；副本不落仓库
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def old_reports(tmp_path_factory):
    """`git show <OLD_REV>:reports.py` 取出旧实现，作为「逐字节不变」的对照基线。"""
    try:
        completed = subprocess.run(
            ["git", "show", f"{OLD_REV}:reports.py"],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:  # 没有 git / 超时
        pytest.skip(f"取不到旧实现，无法做数值对照：{exc}")
    if completed.returncode != 0:
        pytest.skip(
            f"取不到 {OLD_REV} 的 reports.py（浅克隆或历史被改写），跳过数值对照："
            f"{completed.stderr.strip()[:200]}"
        )
    path = tmp_path_factory.mktemp("oldimpl") / "old_reports.py"
    path.write_text(completed.stdout, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("old_reports_snapshot", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ===========================================================================
# 1 · 单单位数值不变（本批硬指标）
# ===========================================================================
def test_s1_totals_identical_to_old_implementation_for_single_unit(isolated_db, old_reports):
    """单单位时 `_totals()` 必须与旧实现**逐值相同**（含空区间与负值）。"""
    cases = [
        [("kWh", 0, 0)],
        [("kWh", 12_300_000, 12345)],
        [("kWh", 1, 1), ("kWh", 2_000_001, 999)],
        [("kWh", -5_000_000, -100)],          # 倒送/回绕修正后的负值
        [("kWh", 999_999_999, 12_345_678)],
        [],                                    # 空区间
    ]
    for specs in cases:
        new_rows = _rows(*specs)
        old_rows = [dict(row) for row in new_rows]  # 旧实现不认识 unit，原样喂进去
        assert ReportService._totals(new_rows) == old_reports.ReportService._totals(old_rows), specs


def test_s1b_xlsx_single_unit_total_cell_identical_to_old(isolated_db, old_reports):
    """单单位时 xlsx 合计**单元格的值**与旧实现完全相同（不是"看起来一样"）。"""
    specs = [("kWh", 12_300_000, 12345), ("kWh", 2_000_000, 555)]
    new_blob = ReportService().to_xlsx(_rows(*specs), {"kind": "daily", "title": "t"})
    old_blob = old_reports.ReportService().to_xlsx(_rows(*specs), {"kind": "daily", "title": "t"})
    new_row, old_row = _xlsx_total_row(new_blob), _xlsx_total_row(old_blob)
    assert new_row[4] == old_row[4], f"电量合计变了: {new_row[4]} != {old_row[4]}"
    assert new_row[5] == old_row[5], f"电费合计变了: {new_row[5]} != {old_row[5]}"
    assert new_row[4] == 14.3 and new_row[5] == 129.0


def test_s1c_header_and_single_unit_footnote_identical_to_old(old_reports):
    """`HEADERS` 未动；单单位脚注与旧实现一致（不多出「不可累加」那句）。"""
    assert HEADERS == old_reports.HEADERS
    assert HEADERS[4] == "电量(kWh)"
    assert ReportService._note(_rows(("kWh", 1, 1))) == old_reports.footnote()
    assert "不可累加" not in ReportService._note(_rows(("kWh", 1, 1)))


# ===========================================================================
# 2 · `_totals` 四态
# ===========================================================================
def test_s2_totals_mixed_units_is_none_not_zero():
    mixed = _rows(("kWh", 1_000_000, 100), ("m3", 3_000_000, 0))
    assert ReportService._totals(mixed) == (None, None)


def test_s2b_totals_empty_range_is_zero_not_none():
    """空区间仍是 `(0.0, 0.0)` —— 防止有人把「不可累加」和「没有用量」统一成 None。"""
    assert ReportService._totals([]) == (0.0, 0.0)
    assert ReportService._totals([]) != (None, None)


def test_s2c_totals_unknown_unit_is_its_own_group():
    """未知单位（空串）不许并进 kWh：`{"", "kWh"}` 判为混合。"""
    assert ReportService._units(_rows(("", 3_000_000, 0))) == {""}
    mixed = _rows(("kWh", 1_000_000, 100), ("", 3_000_000, 0))
    assert ReportService._units(mixed) == {"", "kWh"}
    assert ReportService._totals(mixed) == (None, None)
    # 全是未知单位时它自成一组、量纲一致，可以累加
    assert ReportService._totals(_rows(("", 1_000_000, 0), ("", 2_000_000, 0))) == (3.0, 0.0)


def test_s2d_single_non_kwh_unit_sums_and_header_still_says_kwh(isolated_db):
    """CHANGELOG「已知限制」说的行为：单一水表时合计照常给数，表头仍写 电量(kWh)。"""
    node = create_node()
    meter = _meter(_category("m3", "水"), "水表", node)
    _daily(meter, BASE, 4_500_000, 0)
    rows = ReportService().build("daily", {"from_ts": BASE, "to_ts": BASE + 86400})
    assert len(rows) == 1 and rows[0]["unit"] == "m3"
    assert ReportService._totals(rows) == (4.5, 0.0), "单一非 kWh 单位应照常合计"
    blob = ReportService().to_xlsx(rows, {"kind": "daily", "title": "t"})
    assert _xlsx_total_row(blob)[4] == 4.5
    assert HEADERS[4] == "电量(kWh)", "本批不动表头，这是写在已知限制里的"


# ===========================================================================
# 3 · LEFT JOIN 守卫（孤儿分类不许让整行消失）
# ===========================================================================
def _seed_orphan_meter() -> tuple[int, int]:
    """造一台 `category_id` 指向不存在分类的表，并写日/小时汇总。"""
    node = create_node()
    good = _meter(_category("kWh", "电"), "9#好表", node)
    db.execute("PRAGMA foreign_keys=OFF")
    try:
        orphan = int(db.execute(
            "INSERT INTO meter (name, node_id, category_id, purpose) VALUES (?,?,?,?)",
            ("9#孤儿表", node, 987654, "total"),
        ))
    finally:
        db.execute("PRAGMA foreign_keys=ON")
    _daily(good, BASE, 12_300_000, 12345)
    _daily(orphan, BASE, 3_000_000, 0)
    db.execute(
        "INSERT OR REPLACE INTO hourly (meter_id, hour_start, energy_wh, sample_cnt)"
        " VALUES (?,?,?,1)",
        (orphan, BASE, 1_000_000),
    )
    return good, orphan


def test_s3_orphan_row_survives_daily_and_inner_would_drop_it(isolated_db, monkeypatch):
    """分类被删的表必须仍在结果里；同时证明「换成 INNER 就会少一行」。"""
    _good, orphan = _seed_orphan_meter()
    captured: dict = {}
    real_query = db.query

    def spy(sql: str, params: tuple | list = ()):
        captured["sql"], captured["params"] = sql, tuple(params)
        return real_query(sql, params)

    monkeypatch.setattr(db, "query", spy)
    rows = data_service.daily(from_ts=BASE, to_ts=BASE, default_days=None)
    assert len(rows) == 2, f"孤儿表的行消失了，只剩 {[r['meter_name'] for r in rows]}"
    orphan_row = next(r for r in rows if r["meter_id"] == orphan)
    assert orphan_row["unit"] is None, "LEFT JOIN 未命中时 unit 应为 NULL"
    assert orphan_row["meter_name"] == "9#孤儿表"
    assert "LEFT JOIN energy_category" in captured["sql"], "生产 SQL 必须是 LEFT JOIN"

    # 反向验证：同一条 SQL 改成 INNER，孤儿行应当消失 —— 证明这条守卫是承重的
    inner_sql = captured["sql"].replace("LEFT JOIN energy_category", "JOIN energy_category")
    inner_rows = real_query(inner_sql, list(captured["params"]))
    assert len(inner_rows) == 1, "把 LEFT 换成 INNER 之后仍然两行，说明这条用例抓不到回归"
    assert all(row["meter_id"] != orphan for row in inner_rows)


def test_s3b_orphan_row_survives_hourly(isolated_db):
    _good, orphan = _seed_orphan_meter()
    rows = data_service.hourly(from_ts=BASE, to_ts=BASE, default_days=None)
    assert [r["meter_id"] for r in rows] == [orphan]
    assert rows[0]["unit"] is None


def test_s3c_orphan_row_makes_report_total_unavailable(isolated_db):
    """孤儿行进报表后必须让合计变 `—`，而不是被当成 kWh 累加。"""
    _seed_orphan_meter()
    rows = ReportService().build("daily", {"from_ts": BASE, "to_ts": BASE})
    assert {r["unit"] for r in rows} == {"kWh", ""}
    assert ReportService._totals(rows) == (None, None)
    assert _xlsx_total_row(ReportService().to_xlsx(rows, {"kind": "daily", "title": "t"}))[4] \
        == TOTAL_PLACEHOLDER


# ===========================================================================
# 4 · 周/月汇总也带 unit（「日报修好了、月报还在撒谎」）
# ===========================================================================
def _seed_mixed_week() -> None:
    node = create_node()
    e_meter = _meter(_category("kWh", "电"), "电表", node)
    w_meter = _meter(_category("m3", "水"), "水表", node)
    for offset in (0, 86400, 2 * 86400):
        _daily(e_meter, BASE + offset, 1_000_000, 100)
        _daily(w_meter, BASE + offset, 3_000_000, 0)


def test_s4_weekly_and_monthly_rows_carry_unit(isolated_db):
    _seed_mixed_week()
    for kind, fetch in (("weekly", aggregator.weekly), ("monthly", aggregator.monthly)):
        rows = fetch(from_ts=BASE, to_ts=BASE + 2 * 86400)
        assert rows, f"{kind} 没有返回行"
        assert all("unit" in row for row in rows), f"{kind} 的行缺 unit 键"
        assert {row["unit"] for row in rows} == {"kWh", "m3"}, f"{kind} 的 unit 不对"


def test_s4b_weekly_and_monthly_totals_refuse_to_sum_mixed_units(isolated_db):
    """三种 kind 的报表合计都必须是 `(None, None)`，且合计格不出现假总数 4。"""
    _seed_mixed_week()
    for kind in ("daily", "weekly", "monthly"):
        rows = ReportService().build(kind, {"from_ts": BASE, "to_ts": BASE + 2 * 86400})
        assert rows, f"{kind} 报表没数据"
        assert ReportService._totals(rows) == (None, None), f"{kind} 报表仍在跨单位求和"
        total = _xlsx_total_row(ReportService().to_xlsx(rows, {"kind": kind, "title": "t"}))
        assert total[4] == TOTAL_PLACEHOLDER and total[5] == TOTAL_PLACEHOLDER, kind
        assert total[4] != 4, f"{kind} 合计格出现了 1.0 kWh + 3.0 m3 的假总数"


# ===========================================================================
# 5 · 两个导出出口
# ===========================================================================
def test_s5_xlsx_mixed_units_placeholder_and_note():
    rows = _rows(("kWh", 1_000_000, 100), ("m3", 3_000_000, 0))
    blob = ReportService().to_xlsx(rows, {"kind": "daily", "title": "t"})
    total = _xlsx_total_row(blob)
    assert total[4] == TOTAL_PLACEHOLDER and total[5] == TOTAL_PLACEHOLDER
    assert "合计行不可累加" in _xlsx_note(blob), "脚注没有说明为什么是横杠"


def _spy_pdf(monkeypatch) -> dict:
    """把交给 reportlab 的表格数据与段落抓下来（真跑 to_pdf，不做假渲染）。"""
    seen: dict = {"cells": [], "paragraphs": []}
    real_table, real_para = reports.Table, reports.Paragraph

    class SpyTable(real_table):  # type: ignore[misc,valid-type]
        def __init__(self, data, *args, **kwargs):
            seen["cells"] = [list(row) for row in data]
            super().__init__(data, *args, **kwargs)

    class SpyParagraph(real_para):  # type: ignore[misc,valid-type]
        def __init__(self, text, *args, **kwargs):
            seen["paragraphs"].append(str(text))
            super().__init__(text, *args, **kwargs)

    monkeypatch.setattr(reports, "Table", SpyTable)
    monkeypatch.setattr(reports, "Paragraph", SpyParagraph)
    return seen


def test_s5b_pdf_mixed_units_renders_placeholder_and_note(monkeypatch):
    seen = _spy_pdf(monkeypatch)
    rows = _rows(("kWh", 1_000_000, 100), ("m3", 3_000_000, 0))
    blob = ReportService().to_pdf(rows, {"kind": "daily", "title": "t"})
    assert blob[:5] == b"%PDF-", "没产出合法 PDF"
    assert seen["cells"], "没抓到交给 reportlab 的表格数据"
    total_row = [_cell_text(cell) for cell in seen["cells"][-1]]
    assert total_row[0] == "合计"
    assert total_row[4] == TOTAL_PLACEHOLDER and total_row[5] == TOTAL_PLACEHOLDER, total_row
    assert any("合计行不可累加" in text for text in seen["paragraphs"]), "PDF 里没有不可累加脚注"


def test_s5c_pdf_single_unit_total_is_still_a_number(monkeypatch):
    """单单位时 PDF 合计格必须还是数字，不能因为引入占位符就一律写横杠。"""
    seen = _spy_pdf(monkeypatch)
    blob = ReportService().to_pdf(_rows(("kWh", 12_300_000, 12345)), {"kind": "daily", "title": "t"})
    assert blob[:5] == b"%PDF-"
    total_row = [_cell_text(cell) for cell in seen["cells"][-1]]
    assert total_row[4] == "12.3", total_row
    assert total_row[5] == "123.45", total_row


def test_s5d_no_third_export_path_bypasses_totals():
    source = (ROOT / "api_report.py").read_text(encoding="utf-8")
    assert source.count("report_service.build(") == 1
    assert source.count("report_service.to_xlsx(") == 1
    assert source.count("report_service.to_pdf(") == 1


# ===========================================================================
# 6 · 看板：跑真实脚本（node 缺失则整段 skip）
# ===========================================================================
def test_s6a_single_unit_kpi_and_charts_unchanged():
    scenarios = jsunits.run_units()["scenarios"]
    single = scenarios["single_kwh"]
    assert single["kpiEnergy"] == "14.30"
    assert single["kpiCost"] == "246.90"
    assert single["subShown"] is False, "单单位必须不显示逐单位小计"
    assert single["line"]["label"] == "kWh"
    assert single["notices"] == [], "单单位不该出现图表留空提示"
    empty = scenarios["empty"]
    assert (empty["kpiEnergy"], empty["kpiCost"]) == ("0.00", "0.00")
    assert empty["notices"] == []


def test_s6b_mixed_units_kpi_uses_placeholder_and_shows_per_unit_subtotal():
    mixed = jsunits.run_units()["scenarios"]["mixed_kwh_m3"]
    assert mixed["kpiEnergy"] == TOTAL_PLACEHOLDER, "多单位时主数字必须是 —"
    assert mixed["kpiCost"] == TOTAL_PLACEHOLDER
    assert mixed["subShown"] is True
    assert "电 12.30 kWh" in mixed["subEnergy"]
    assert "水 4.50 m3" in mixed["subEnergy"], f"category_name 没被消费: {mixed['subEnergy']}"


def test_s6c_mixed_units_charts_plot_kwh_only():
    mixed = jsunits.run_units()["scenarios"]["mixed_kwh_m3"]
    assert mixed["line"]["label"] == f"kWh · {'仅 kWh'}", mixed["line"]
    assert mixed["line"]["n"] == 1, "折线只该画 kWh 的那一个小时点"
    assert mixed["bars"]["label"] == "仅 kWh"


def test_s6d_mixed_without_any_kwh_clears_charts_and_explains():
    no_kwh = jsunits.run_units()["scenarios"]["mixed_no_kwh"]
    assert no_kwh["kpiEnergy"] == TOTAL_PLACEHOLDER
    targets = {notice["target"] for notice in no_kwh["notices"]}
    assert targets == {"lineChart", "barChart"}, f"两条图都要给说明，实际 {targets}"
    assert all("没有 kWh" in notice["text"] for notice in no_kwh["notices"])
    assert no_kwh["line"] is None and no_kwh["bars"] is None, "有说明时不得再画图"


def test_s6e_dirty_orphan_rows_must_not_be_summed_into_kwh():
    """脏行（LEFT JOIN 未命中的孤儿表）不许被并进 kWh 求和。

    构造：一条 kWh 行 + 一条 `unit` 为 null 的孤儿行（分类被删）。
    契约：前端与后端同口径——空串是独立的未知单位，判为混合，主数字 `—`。

    缺陷史（`fix(units)` 之前）：前端 `filter(Boolean)` 把空串丢掉，判成单单位，
    把 3.00 未知量纲加进 12.30 kWh 显示 15.30，且小计不显示——用户看不出这个数怎么来的。
    **本用例是那个缺陷的回归守卫**，不是「已知缺陷档案」：它绿了才叫修对了。
    """
    dirty = jsunits.run_units()["scenarios"]["dirty_orphan_plus_kwh"]
    assert dirty["kpiEnergy"] == TOTAL_PLACEHOLDER, (
        f"孤儿行被并进了 kWh 合计：kpiEnergy={dirty['kpiEnergy']!r}"
        f"（应为 {TOTAL_PLACEHOLDER!r}）"
    )
    assert dirty["kpiCost"] == TOTAL_PLACEHOLDER, f"电费卡同样不该给合计：{dirty['kpiCost']!r}"
    assert dirty["subShown"] is True, "混合时必须给出逐单位小计，否则用户看不到拆分"
    # 小计文案要**逐字**验：分组键保留原始空串、显示名在渲染那一行才映射成「未知单位」，
    # 这套设计唯一的验收点就是这里真的出现了中文，而不是漏成空串或回退成 "?"。
    assert dirty["subEnergy"] == "电 12.30 kWh · 未知单位 3.00", (
        f"脏行小计文案不对：{dirty['subEnergy']!r}"
    )
    assert "?" not in dirty["subEnergy"], (
        f"单位位出现了兜底符 '?'，说明判定行又被写了兜底值：{dirty['subEnergy']!r}"
    )


def test_s6i_category_name_still_wins_over_unknown_unit_label():
    """有 `category_name` 的正常行不许被「未知单位」污染。

    `cardLabel(key) = byUnit[key].name || unitLabel(key)` 这个 `||` 一旦写反
    （或者 `unitLabel` 被无条件拼接），现场看到的就是正常数据全变成「未知单位」——
    脏行没有 `category_name`，碰不到这支分支，所以必须**专门造正常行**来压。
    """
    mixed = jsunits.run_units()["scenarios"]["mixed_kwh_m3"]
    assert mixed["subEnergy"] == "电 12.30 kWh · 水 4.50 m3", mixed["subEnergy"]
    assert mixed["subCost"] == "电 123.45 元 · 水 0.00 元", mixed["subCost"]
    assert "未知单位" not in mixed["subEnergy"], (
        f"正常行被渲染成了未知单位（category_name 优先级写反）：{mixed['subEnergy']!r}"
    )
    # 名字在、单位也在时，单位要作为后缀补上（否则「电 12.30」看不出量纲）
    assert "水 4.50 m3" in mixed["subEnergy"], "有 category_name 时丢掉了单位后缀"


def test_s6j_unknown_unit_display_name_exists_in_both_locales():
    """「未知单位」是跨层字面量：中英两份都得在，且不能是同一个串（否则等于没翻译）。"""
    probes = jsunits.run_units()["probes"]
    assert probes["unitUnknownZh"], "i18n 缺 unit_unknown（中文）"
    assert probes["unitUnknownEn"], "i18n 缺 unit_unknown（英文）"
    assert probes["unitUnknownZh"] != probes["unitUnknownEn"], (
        f"中英显示名相同，等于漏翻：{probes['unitUnknownZh']!r}"
    )
    assert probes["unitUnknownZh"] in jsunits.run_units()["scenarios"]["dirty_orphan_plus_kwh"]["subEnergy"], (
        "渲染那一行用的不是 i18n 里的 unit_unknown"
    )


def test_s6f_placeholder_equals_backend_constant():
    """`"—"` 在 Python 是常量、在 JS 是字面量：只能靠行为/取值相等把它钉住。"""
    probes = jsunits.run_units()["probes"]
    mixed = jsunits.run_units()["scenarios"]["mixed_kwh_m3"]
    assert mixed["kpiEnergy"] == TOTAL_PLACEHOLDER
    # 若前端把占位符提升成了 i18n 键，则必须与后端常量逐字符相同
    if probes["placeholderNaZh"] is not None:
        assert probes["placeholderNaZh"] == TOTAL_PLACEHOLDER
        assert probes["placeholderNaEn"] == TOTAL_PLACEHOLDER, "英文界面也必须同一个占位符"


def test_s6g_unit_divisors_still_agree_with_backend_constants():
    """JS 里 `1000000` 与 `/100` 是硬编码的第三方副本：值相等所以永远不会自己暴露。"""
    probes = jsunits.run_units()["probes"]
    assert probes["fmtKwh1000000"] == "1.00", (
        f"前端毫度→kWh 的除数与 MILLI_PER_KWH({MILLI_PER_KWH}) 不一致：{probes['fmtKwh1000000']}"
    )
    assert probes["fmtYuan100"] == "1.00", f"前端分→元的除数不是 100：{probes['fmtYuan100']}"


CROSS_LAYER_ROWS: list[tuple[str, list[dict]]] = [
    ("纯 kWh", [{"unit": "kWh"}, {"unit": "kWh"}]),
    ("kWh + m3", [{"unit": "kWh"}, {"unit": "m3"}]),
    # LEFT JOIN 未命中 → 后端给 None（不是 ""）。真实脏数据形态。
    ("kWh + null 脏行", [{"unit": "kWh"}, {"unit": None}]),
    # 连键都没有的行（老快照 / 手工构造的 payload）
    ("kWh + 缺键脏行", [{"unit": "kWh"}, {}]),
]


@pytest.mark.parametrize("label,rows", CROSS_LAYER_ROWS, ids=[item[0] for item in CROSS_LAYER_ROWS])
def test_s6k_cross_layer_unitset_equals_backend_on_arbitrary_rows(label, rows):
    """任意行集：后端 `_units()` 与前端真身 `unitsOf()` 必须集合相等。

    这条是 `test_v020_units.py` 里参数化矩阵的**同一份判据**，但走的是真身引擎
    （`jsunits.run_unitset` → `tests/js/dashboard_units.cjs --unitset`），
    不是把 `unitsOf()` 正则切出来塞进临时文件跑——切出来的片段换了作用域，
    和真身不是一件事，而两份守卫一旦各自演化就会重新漂移。
    """
    frontend = sorted(jsunits.run_unitset(rows))
    backend = sorted(ReportService._units([dict(row) for row in rows]))
    assert frontend == backend, f"{label}: 前端 {frontend} ≠ 后端 {backend}"


def test_s6h_frontend_unitset_equals_backend_unitset():
    """跨层契约：前端单位集合必须与后端 `_units()` **集合相等**（不是布尔相等）。

    退化比布尔就抓不到 `"" → "?"` 这类**替换**——而这次恰恰是替换不是判反。
    前端未暴露 `unitsOf()` 时 skip：契约本身仍由 `test_s6e` 的行为断言兜住。
    """
    probes = jsunits.run_units()["probes"]
    if probes["unitsOfDirty"] is None:
        pytest.skip("前端尚未暴露 unitsOf()，跨层集合断言暂不可用（行为契约由 test_s6e 覆盖）")
    dirty_rows = _rows(("kWh", 12_300_000, 12345), ("", 3_000_000, 12345))
    backend = sorted(ReportService._units(dirty_rows))
    assert probes["unitsOfDirty"] == backend, (
        f"前端集合 {probes['unitsOfDirty']} != 后端集合 {backend}（空单位必须都是 \"\"）"
    )
    mixed_rows = _rows(("kWh", 1, 1), ("m3", 1, 1))
    assert probes["unitsOfMixed"] == sorted(ReportService._units(mixed_rows))


# ===========================================================================
# 7 · 日切点跨层（三组切点，正向守卫）
# ===========================================================================
# 这条曾经是 `xfail(strict=True)` 的「已知缺陷档案」。它转绿后必须摘掉标记——
# 留着标记的后果是：缺陷消失了它会红，而**任何新的日切点回归它照样是 xfail 不报红**。
# 也就是说 xfail 的唯一红信号是「我好了」，它从来不是回归守卫。
NOT_ZERO_BOUNDARIES: tuple[int, ...] = (0, 8, 22)


@pytest.mark.parametrize("boundary", NOT_ZERO_BOUNDARIES)
def test_daystart_matches_backend_day_floor(boundary: int) -> None:
    """前端 `dayStart(d)` 必须等于后端 `day_floor` 同一 `d` 的值，三个日切点都断。

    为什么必须参数化：`boundary=0`（默认配置）时两个公式恰好相等，
    只在默认配置下验证等于**从来没验证过**。实测过的那次差异只在 b=22 显形：
      后端 `day_floor` = 1795730400（11-26 22:00Z）
      前端 `dayStart`  = 1795816800（11-27 22:00Z）→ 恒定 +24 小时
    """
    payload = jsunits.run_daystart("2026-11-27", boundary)
    entry = payload["dates"][0]
    offset = boundary * 3600
    expected = ((entry["midnightUtc"] - offset) // SECONDS_PER_DAY) * SECONDS_PER_DAY + offset
    assert entry["frontend"] == expected, (
        f"boundary={boundary}：前端 {entry['frontend']} != 后端 {expected}，"
        f"差 {(entry['frontend'] - expected) / 3600:+.0f} 小时"
    )

    # 内建阳性对照：非 0 切点下，「直接把 offset 加到 UTC 午夜」这个错误公式
    # 必须给出**不同**的值。若两者相同，说明这组参数没有判别力，
    # 本条就退化成 `assert x == x` 的装饰——那比没有守卫更糟。
    if boundary != 0:
        naive: int = entry["midnightUtc"] + offset
        assert naive != expected, (
            f"boundary={boundary} 下错误公式与正确公式同值（{naive}），"
            f"这组参数无判别力，换日期或换切点"
        )
