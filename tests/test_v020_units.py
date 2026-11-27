"""v0.2.0 批次 3 · 单位解耦：跨单位求和不得静默出错。

这一批**不改**列名（`energy_wh` 留着历史命名）、不改 `MILLI_PER_KWH`、不改
`reports.HEADERS`、不动 `energy_category` 结构。只干一件事：凡是「把不同单位的数
加在一起」的地方，都要停下来把问题说清楚，而不是给出一个看起来正常的假总数。

三处源头，逐条钉住：

  1. `api_data.daily/hourly` 每行必须带 `unit`（LEFT JOIN `energy_category`）——
     没有它，下游想正确也没数据可用。
  2. `reports._totals()` 按单位分组：单单位给出与改造前**逐字节相同**的原值，
     多单位给 `(None, None)`，单元格落 `"—"`。
  3. 看板 KPI / 趋势 / 用途图：单单位走原表达式，多单位不再相加、图上只画 kWh。

最狠的一条在第 3 节：`LEFT JOIN` 守卫。`INNER JOIN` 会让「分类被删」的表
从报表里**整行消失**——「一行数据不见了」比「单位标错了」难查十倍，而且没人会
想到去怀疑 join。
"""
from __future__ import annotations

import io
import pathlib
from datetime import datetime, timezone

import main
import db
import pytest
from openpyxl import load_workbook

import jsunits
import jssource
from api_data import data_service
from helpers import create_meter, create_node
from reports import HEADERS, TOTAL_PLACEHOLDER, ReportService, report_service

ROOT: pathlib.Path = pathlib.Path(main.__file__).resolve().parent

DAY_START: int = int(datetime(2026, 1, 5, tzinfo=timezone.utc).timestamp())
DAY: int = 86400
HOUR: int = 3600


# ---------------------------------------------------------------------------
# 数据工厂
# ---------------------------------------------------------------------------
def _add_daily(meter_id: int, offset: int, energy_wh: int, cost_cent: int) -> None:
    """写一条日汇总（energy_wh 是「1 单位 = 1e-6」的原始整数，列名不代表 Wh）。"""
    db.execute(
        "INSERT OR REPLACE INTO daily "
        "(meter_id, day_start, energy_wh, peak_power, avg_power, cost_cent, is_final) "
        "VALUES (?,?,?,?,?,?,1)",
        (meter_id, DAY_START + offset, energy_wh, 320.0, 150.0, cost_cent),
    )


def _add_hourly(meter_id: int, offset: int, energy_wh: int) -> None:
    db.execute(
        "INSERT OR REPLACE INTO hourly "
        "(meter_id, hour_start, energy_wh, avg_power, max_power, sample_cnt) "
        "VALUES (?,?,?,?,?,?)",
        (meter_id, DAY_START + offset, energy_wh, 150.0, 320.0, 60),
    )


def _meter(category_id: int = 1, name: str = "1#表", purpose: str = "total") -> int:
    node: int = create_node(name=f"{name}节点")
    return create_meter(node, name=name, category_id=category_id, purpose=purpose)


def _daily_window() -> dict[str, int]:
    """显式时间窗（不依赖用例运行当天的日期，也不吃 366 天默认窗）。"""
    return {"from_ts": DAY_START - DAY, "to_ts": DAY_START + 10 * DAY}


# ---------------------------------------------------------------------------
# 1 · 查询层带出单位
# ---------------------------------------------------------------------------
def test_daily_rows_carry_unit_without_changing_any_number(isolated_db):
    """单单位：每行 `unit == "kWh"`，且 `energy_wh` / `cost_cent` 与写入值完全一致。

    「只加字段、不动数值」是这一批的底线：报表和看板上的数字必须和 v0.1.10 逐位一致。
    """
    meter: int = _meter(category_id=1)
    _add_daily(meter, 0, 1_000_000, 80)
    _add_daily(meter, DAY, 2_000_000, 160)

    rows = data_service.daily(default_days=None, **_daily_window())
    assert len(rows) == 2, rows
    for row in rows:
        assert row["unit"] == "kWh", row
        assert row["category_name"] == "电", row
    assert sorted(row["energy_wh"] for row in rows) == [1_000_000, 2_000_000]
    assert sorted(row["cost_cent"] for row in rows) == [80, 160]


def test_hourly_rows_carry_unit(isolated_db):
    """小时查询同样带单位（趋势折线要靠它决定画不画这一行）。"""
    meter: int = _meter(category_id=2, name="2#水表")
    _add_hourly(meter, 0, 3_000_000)

    rows = data_service.hourly(default_days=None, **_daily_window())
    assert len(rows) == 1
    assert rows[0]["unit"] == "m3"
    assert rows[0]["category_name"] == "水"


def test_rows_from_different_categories_report_their_own_unit(isolated_db):
    """双单位（kWh + m3 各两行）：每行的 unit 必须对得上自己的表。"""
    kwh_meter: int = _meter(category_id=1, name="1#电表")
    water_meter: int = _meter(category_id=2, name="2#水表")
    _add_daily(kwh_meter, 0, 1_000_000, 80)
    _add_daily(kwh_meter, DAY, 2_000_000, 160)
    _add_daily(water_meter, 2 * DAY, 3_000_000, 0)
    _add_daily(water_meter, 3 * DAY, 4_000_000, 0)

    rows = data_service.daily(default_days=None, **_daily_window())
    by_meter: dict[str, set[str]] = {}
    for row in rows:
        by_meter.setdefault(row["meter_name"], set()).add(str(row["unit"]))
    assert by_meter == {"1#电表": {"kWh"}, "2#水表": {"m3"}}, by_meter


# ---------------------------------------------------------------------------
# 2 · LEFT JOIN 守卫（INNER JOIN 会静默丢行）
# ---------------------------------------------------------------------------
def test_rows_survive_when_their_category_no_longer_exists(isolated_db):
    """`category_id` 指向不存在的分类时，这一行**必须仍然返回**（unit 为 None）。

    这就是约束「必须 LEFT JOIN」的可执行版本：`meter.category_id` 是 NOT NULL，
    所以正常路径永远撞不到 INNER 与 LEFT 的差别——只有分类被删/导入脏数据时才暴露，
    而那时候的表现是「某块表从报表里整行消失」，没人会想到是 join 的问题。
    """
    good: int = _meter(category_id=1, name="1#电表")
    _add_daily(good, 0, 1_000_000, 80)
    orphan: int = _meter(category_id=1, name="9#孤儿表")
    _add_daily(orphan, DAY, 5_000_000, 400)

    # 只有这一步需要关外键：造一条「分类已被删掉」的历史数据
    db.execute("PRAGMA foreign_keys=OFF")
    try:
        db.execute("UPDATE meter SET category_id=999 WHERE id=?", (orphan,))
    finally:
        db.execute("PRAGMA foreign_keys=ON")

    rows = data_service.daily(default_days=None, **_daily_window())
    names: list[str] = [str(row["meter_name"]) for row in rows]
    assert names == ["9#孤儿表", "1#电表"] or names == ["1#电表", "9#孤儿表"], names
    assert len(rows) == 2, f"分类缺失的表被 join 吃掉了：{names}"
    orphan_row = next(row for row in rows if row["meter_name"] == "9#孤儿表")
    assert orphan_row["unit"] is None, "查不到分类时单位必须是 None，不能瞎猜成 kWh"
    assert orphan_row["energy_wh"] == 5_000_000, "数值不能因为 join 失败而变"


# ---------------------------------------------------------------------------
# 3 · _totals：单单位原值 / 多单位 None
# ---------------------------------------------------------------------------
def test_totals_single_unit_keeps_original_expression(isolated_db):
    """单单位：`(float, float)`，算法与改造前一致（原始整数累加后一次性折算）。"""
    rows = [
        {"unit": "kWh", "energy_wh": 1_000_000, "cost_cent": 80},
        {"unit": "kWh", "energy_wh": 2_000_000, "cost_cent": 160},
    ]
    energy, cost = ReportService._totals(rows)
    assert (energy, cost) == (3.0, 2.4)
    assert isinstance(energy, float) and isinstance(cost, float)


def test_totals_empty_rows_still_zero(isolated_db):
    """空区间仍是 `(0.0, 0.0)`：这是空报表的原行为，不能因为这次改动变成 `None`。"""
    assert ReportService._totals([]) == (0.0, 0.0)


def test_totals_mixed_units_returns_none(isolated_db):
    """多单位：`(None, None)` —— 不是 0，也不是各自累加后相加。"""
    rows = [
        {"unit": "kWh", "energy_wh": 1_000_000, "cost_cent": 80},
        {"unit": "m3", "energy_wh": 3_000_000, "cost_cent": 0},
    ]
    energy, cost = ReportService._totals(rows)
    assert energy is None and cost is None, (energy, cost)


def test_totals_treats_unknown_unit_as_its_own_group(isolated_db):
    """单位为空的行按「未知单位」独立成组：脏数据 + kWh 也不许被当成单单位累加。"""
    rows = [
        {"unit": "kWh", "energy_wh": 1_000_000, "cost_cent": 80},
        {"unit": "", "energy_wh": 5_000_000, "cost_cent": 400},
    ]
    assert ReportService._totals(rows) == (None, None)


# ---------------------------------------------------------------------------
# 4 · 导出：合计格落 "—" + 脚注说明「不可累加」
# ---------------------------------------------------------------------------
def _xlsx_grid(data: bytes) -> list[list[object]]:
    sheet = load_workbook(io.BytesIO(data)).active
    return [list(row) for row in sheet.iter_rows(values_only=True)]


def _seed_mixed_report() -> list[dict[str, object]]:
    kwh_meter: int = _meter(category_id=1, name="1#电表")
    water_meter: int = _meter(category_id=2, name="2#水表")
    _add_daily(kwh_meter, 0, 1_000_000, 80)
    _add_daily(water_meter, DAY, 3_000_000, 0)
    return report_service.build("daily", _daily_window())


def test_xlsx_mixed_units_writes_placeholder_and_note(isolated_db):
    """多单位导出：合计行的电量/电费格是 `"—"`，且报表上有一句「不可累加」。"""
    rows = _seed_mixed_report()
    assert {row["unit"] for row in rows} == {"kWh", "m3"}, rows

    grid = _xlsx_grid(report_service.to_xlsx(rows))
    total_idx = next(i for i, row in enumerate(grid) if row and row[0] == "合计")
    assert grid[total_idx][4] == TOTAL_PLACEHOLDER == "—", grid[total_idx]
    assert grid[total_idx][5] == TOTAL_PLACEHOLDER, grid[total_idx]

    note_text: str = " ".join(
        str(cell) for row in grid[total_idx + 1:] for cell in row if cell is not None
    )
    assert "合计行不可累加" in note_text, f"报表上必须有一句解释，实际脚注：{note_text!r}"


def test_xlsx_single_unit_total_is_still_a_number(isolated_db):
    """单单位导出：合计仍是数字（不能因为加了单位判断就全部退化成横杠）。"""
    meter: int = _meter(category_id=1)
    _add_daily(meter, 0, 1_000_000, 80)
    _add_daily(meter, DAY, 2_000_000, 160)
    rows = report_service.build("daily", _daily_window())

    grid = _xlsx_grid(report_service.to_xlsx(rows))
    total_idx = next(i for i, row in enumerate(grid) if row and row[0] == "合计")
    assert grid[total_idx][4] == 3.0, grid[total_idx]
    assert grid[total_idx][5] == 2.4, grid[total_idx]


def test_pdf_mixed_units_export_succeeds(isolated_db):
    """多单位 PDF 也要能导出（占位符是文本，不能把 Paragraph 搞崩）。"""
    rows = _seed_mixed_report()
    data = report_service.to_pdf(rows)
    assert data[:4] == b"%PDF"
    assert len(data) > 500


def test_report_headers_are_untouched(isolated_db):
    """`HEADERS` 必须原地不动：本批不改表头，改表头是另一件事（已记进 CHANGELOG 已知限制）。"""
    assert HEADERS[4] == "电量(kWh)"
    assert len(HEADERS) == 10


def test_weekly_and_monthly_rows_also_carry_unit(isolated_db):
    """周/月汇总也要带单位——否则只会「日报正确、周报仍然相加」。

    这一条是防漏的一半：`reports._totals()` 对三种 kind 是同一段代码，如果周/月的行
    没有 `unit`，`{None}` 会被当成「单单位」，合计行照样给出一个假总数。
    而现场对账用的是月报。
    """
    from aggregation import Aggregator

    kwh_meter: int = _meter(category_id=1, name="1#电表")
    water_meter: int = _meter(category_id=2, name="2#水表")
    _add_daily(kwh_meter, 0, 1_000_000, 80)
    _add_daily(water_meter, DAY, 3_000_000, 0)
    window = _daily_window()

    for rows in (
        Aggregator().weekly(**window),
        Aggregator().monthly(**window),
    ):
        units = {row["unit"] for row in rows}
        assert units == {"kWh", "m3"}, f"周/月汇总没带单位：{rows}"
        assert ReportService._totals(rows) == (None, None)


# ---------------------------------------------------------------------------
# 5 · 看板：单单位走原表达式，多单位不相加
# ---------------------------------------------------------------------------
def _dashboard_body() -> str:
    """截出 `loadDashboard()` 的整块函数体（含签名）。

    这里原先自己按「到下一个顶层注释块为止」切片，是**同一件事的第二份实现**：
    签名一改（`loadDashboard()` → `loadDashboard(opts = {})`）它就整条红，
    而红的原因是切片的锚点过期，不是产品坏了。现在统一走 `jssource.function_body()`
    ——按花括号配平取块，不依赖任何注释锚点。
    """
    # 签名只写到函数名：把参数表一起写死，等于让这条守卫在"改了参数"时红，
    # 而那跟它要守的东西（单位分支有没有分叉）毫无关系。批次 4-2 就撞过一次。
    return jssource.function_body(jssource.code_text(), "async function loadDashboard")


def test_dashboard_kpi_has_single_and_mixed_branches():
    """`kpiEnergy` 的赋值被单位分支包住：单单位保留原表达式，多单位写 `"—"`。"""
    body: str = _dashboard_body()
    assert "dailyUnits.length > 1" in body, "必须先算出单位集合再决定走哪条分支"

    guard: int = body.index("if (!mixedUnits) {")
    fork: int = body.index("} else {", guard)
    single_branch: str = body[guard:fork]
    mixed_branch: str = body[fork:]

    # 单单位：与改造前完全相同的 reduce 表达式（不是"差不多"）
    assert 'fmtKwh(state.daily.reduce((sum, row) => sum + (Number(row.energy_wh) || 0), 0))' in single_branch
    assert 'fmtYuan(state.daily.reduce((sum, row) => sum + (Number(row.cost_cent) || 0), 0))' in single_branch
    # 多单位：主数字是横杠，不是求和结果
    assert '$("kpiEnergy").textContent = "—"' in mixed_branch
    assert '$("kpiCost").textContent = "—"' in mixed_branch
    assert "sum + (Number(row.energy_wh) || 0), 0))" not in mixed_branch.replace("entry.energy += Number(row.energy_wh) || 0", "")


def test_hourly_filter_uses_hourly_units_not_daily() -> None:
    """折线过滤必须按 **hourly 自己的**单位集判，不能拿 daily 的结论去管 hourly 的行。

    这是批次 3 遗留下来的口径错位：`mixedUnits` 由 `state.daily` 算出，却同时决定了
    `state.hourly` 过不过滤。而两张表**不是同一批行**——`hourly` 是近 48 小时窗口，
    `daily` 只有今天。所以只要出现

    > daily 全是 kWh（或空） **且** hourly 窗口里有一行非 kWh

    就会 `mixedUnits=false` → hourly 不过滤 → 非 kWh 那行的 `energy_wh` 被直接加进
    `hourlyMap` 再 `/1000000` 画到写着「kWh」的纵轴上。**屏幕上是一个看起来很正常的
    数字，但它是错的**——这类错比空图危险得多，因为没人会去怀疑一个正常的数。

    期望值刻意用**具体数值**（`[1.0]` 而不是"长度是 1"）：只断言条数的话，
    把条件写成 `row.unit !== ""`（丢掉空串、留下 m³）也能让条数从 2 变 1，而那是错的。
    """
    scenarios: dict[str, dict[str, object]] = jsunits.run_units()["scenarios"]  # type: ignore[assignment]
    line: dict[str, object] | None = scenarios["daily_single_hourly_mixed"]["line"]  # type: ignore[assignment]
    assert line is not None, "daily 是单单位，折线不该消失"
    assert line["values"] == [1.0], (
        f"折线画上了非 kWh 的行（hourly 里那条 m³ 的 3.0）：values={line['values']}。"
        "mixedUnits 是 daily 的结论，不能拿来过滤 hourly"
    )
    assert "仅 kWh" in str(line["label"]), (
        f"混画的图例必须标注「仅 kWh」，实际 {line['label']!r}"
    )
    # 对照组：daily 也混单位时，同一份 hourly 仍是 1 个点。
    # 它证明不了缺陷（修与不修都是 1），作用是把上面那个「1」锚定成「过滤的结果」，
    # 而不是「图没画」「只有一行」这类巧合。
    control: dict[str, object] = scenarios["daily_mixed_hourly_mixed"]["line"]  # type: ignore[assignment]
    assert control["n"] == 1 and control["values"] == [1.0], control
    # KPI 走 daily，daily 确实只有一种单位 → 必须仍是正常合计，不许被这轮过滤带成「—」
    assert scenarios["daily_single_hourly_mixed"]["kpiEnergy"] == "10.00"
    assert scenarios["daily_single_hourly_mixed"]["subShown"] is False
    # 反向：hourly 里**一行 kWh 都没有**时，折线不许画（纵轴写着 kWh，画 m³ 是撒谎）。
    # 这条同时保护 `mixed_no_kwh` 那个既有断言不被这轮改动顺手放宽。
    no_kwh: dict[str, object] = scenarios["mixed_no_kwh"]  # type: ignore[assignment]
    assert no_kwh["line"] is None, "hourly 只有 m³ 时不得画在 kWh 轴上"
    assert no_kwh["notices"], "折线不画时必须给出文字说明，不能留一条空轴"


def test_dashboard_charts_only_plot_kwh_when_units_are_mixed():
    """趋势与用途图在多单位时只取 `unit === "kWh"` 的行，并标注「仅 kWh」。"""
    body: str = _dashboard_body()
    assert 'row.unit === "kWh"' in body
    assert 't("unit_kwh_only")' in body
    # 一行 kWh 都没有时要给文字说明，而不是画一条空轴
    assert 't("unit_only_kwh_empty")' in body
    assert "chartNotice(" in body


# ---------------------------------------------------------------------------
# 6 · 跨层守卫：同一份数据，Python 与 JS 必须给出**同一个集合**
# ---------------------------------------------------------------------------
# 为什么必须是「集合相等」而不是「是否多单位的布尔相等」：这次的缺陷形态是**替换**，
# 不是判定写反。`|| "?"` 那种情形两边都判"混合"、布尔相等，集合却是 `{"?", "kWh"}`
# vs `{"", "kWh"}`——只比布尔就漏了，而屏幕会渲染成 `? 12.30 ?`。
CROSS_LAYER_FIXTURES: list[tuple[str, list[dict[str, object]]]] = [
    ("纯 kWh", [{"unit": "kWh"}, {"unit": "kWh"}]),
    ("kWh + m3", [{"unit": "kWh"}, {"unit": "m3"}]),
    # LEFT JOIN `energy_category` 没命中 → 后端给 null（不是 ""）。真实脏数据形态。
    ("kWh + null 脏行", [{"unit": "kWh"}, {"unit": None}]),
    # 连键都没有的行（老快照 / 手工构造的 payload）
    ("kWh + 缺键脏行", [{"unit": "kWh"}, {}]),
]


@pytest.mark.parametrize(
    "label,rows",
    CROSS_LAYER_FIXTURES,
    ids=[item[0] for item in CROSS_LAYER_FIXTURES],
)
def test_units_of_matches_backend_units(
    label: str, rows: list[dict[str, object]]
) -> None:
    """同一份数据：`ReportService._units()` 与 JS 的 `unitsOf()` 必须给出同一个集合。

    这条守卫的价值不在今天，在以后：**任何人单方面改一层的判定，另一层的断言立刻红。**
    今天之所以两边单测全绿却结论相反，正是因为两层各测各的、从来没有人同时问过两遍。

    跑的是**真源码**：`jsunits.run_unitset()` 把行集透传给引擎
    （`tests/js/dashboard_units.cjs --unitset`），引擎从 `index.html` 里取 `unitsOf()`
    的真身来执行。不是照着 Python 侧再抄一遍——抄一遍就变成"两个副本互相比对"，
    看板里那份写错了照样绿。
    """
    backend: set[str] = ReportService._units(list(rows))
    frontend: set[str] = set(jsunits.run_unitset(list(rows)))
    assert backend == frontend, f"{label}: 后端 {sorted(backend)} ≠ 前端 {sorted(frontend)}"


def test_units_collection_is_defined_exactly_once():
    """`Array.from(new Set(` 只许出现在 `unitsOf()` 里——多一份就是又一处会分叉的口径。"""
    code: str = jssource.code_text()
    assert code.count("function unitsOf(rows)") == 1
    assert code.count("Array.from(new Set(") == 1, "单位集合只允许有一个来源"


def test_no_filter_boolean_on_units():
    """`.filter(Boolean)` 不许用于单位集合：它会把空串（量纲未知）丢掉。

    丢掉一条脏行，看板就判成单单位、把未知量纲并进 kWh 求和——报表上是 `—`、
    屏幕上是漂亮总数，而两边单测都绿。这是 `da789be` 里的真缺陷，钉在这里。

    断言基于 `jssource.code_text()`（已剥注释）：注释里会**故意**提到 `.filter(Boolean)`
    解释这个缺陷为什么发生，不剥的话守卫会被自己的说明文字弄红。
    """
    assert ".filter(Boolean)" not in jssource.code_text()


def test_no_placeholder_fallback_in_unit_key():
    """分组键不许用占位符兜底：`row.unit || "?"` 是「在数据层做显示层的事」。

    它会让分组键与后端集合对不上（跨层守卫红），也让脏行渲染成 `? 12.30 ?`。
    兜底值只能出现在渲染那一行（`unitLabel()`）。
    """
    assert 'row.unit || "?"' not in jssource.code_text()


def test_unit_unknown_label_exists_in_both_languages():
    """空单位必须有中文名（中英各一套），否则脏行只剩数字、用户会以为程序坏了。"""
    code: str = jssource.code_text()
    assert len(jssource.i18n_keys(code, "zh") & {"unit_unknown"}) == 1
    assert len(jssource.i18n_keys(code, "en") & {"unit_unknown"}) == 1
