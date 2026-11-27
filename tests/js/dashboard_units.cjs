/* 看板跨层守卫引擎：在 node 里跑 `dashboard/index.html` 里的**真实脚本**，
 * 输出观测值（JSON）供 Python 侧断言。本文件只负责「跑」和「取数」，不做断言。
 *
 * 为什么要有它：`loadDashboard()` 的单位判定与后端 `reports._units()` 是**同一条规则的
 * 两份实现**。用文本切片断言（正则找某个表达式）只能证明「代码里写着这句话」，
 * 无法发现语义分叉——`unit.unit || "?"` 这类兜底写进判定行的问题，文本断言永远看不见。
 * 唯一能看住的办法是：把真实脚本跑起来，喂进去一组行，看它**算出来什么**。
 *
 * 用法：
 *   node dashboard_units.cjs <index.html> --units
 *   node dashboard_units.cjs <index.html> --daystart <YYYY-MM-DD> --boundary <utcHour>
 *
 * 退出码：0 正常；2 参数/读取错误。观测失败（脚本里没有某个函数）不报错，
 * 对应字段返回 null，由 Python 侧决定是 skip 还是 fail。
 */
"use strict";

const fs = require("fs");

/* ------------------------------------------------------------------ */
/* 取脚本                                                              */
/* ------------------------------------------------------------------ */
function extractScript(htmlPath) {
  const html = fs.readFileSync(htmlPath, "utf8");
  const match = html.match(/<script>([\s\S]*?)<\/script>/);
  if (!match) throw new Error("index.html 里没有 <script> 块");
  // 去掉尾部 init()：它会 fetch /healthz 并操作 DOM，对观测无意义
  return match[1].replace(/\ninit\(\);\s*$/, "\n");
}

/* ------------------------------------------------------------------ */
/* 最小 DOM / 浏览器 stub                                              */
/*   只实现 loadDashboard() 真正会碰到的那几个成员；多实现一分            */
/*   就多一分「stub 行为与真实浏览器不一致」的风险。                      */
/* ------------------------------------------------------------------ */
const STUBS = `
const __els = {};
function __mkEl(id) {
  return {
    id: id, textContent: "", innerHTML: "", value: "", hidden: false, style: {},
    dataset: {}, className: "", options: [],
    classList: {
      _s: new Set(),
      toggle(n, on) { if (on) { this._s.add(n); } else { this._s.delete(n); } },
      add(n) { this._s.add(n); }, remove(n) { this._s.delete(n); },
      contains(n) { return this._s.has(n); },
    },
    appendChild() {}, removeChild() {},
    /* click() 必须按**浏览器语义**派发：真实 HTMLElement.click() 会把一个 Event
       当作第一个实参交给 onclick。stub 若只提供 click(){} 空实现，on* 参数错位
       这一整类 bug 在测试层就是**构造性不可见**；若连 click 都不提供（本文件原先如此），
       文件导出路径一被测试碰到就是 TypeError: anchor.click is not a function。
       忠实度不够的桩子会把守卫的上限压死——这比没有桩子更危险，因为你会以为覆盖了。
       注意：本段在 JS 模板字符串里，注释中一律不许出现反引号，否则模板被提前截断。 */
    click() {
      if (typeof this.onclick === "function") {
        this.onclick({ type: "click", target: this });
      }
    },
    querySelectorAll() { return []; }, querySelector() { return null; },
  };
}
const document = {
  getElementById(id) { return __els[id] || (__els[id] = __mkEl(id)); },
  querySelectorAll() { return []; }, querySelector() { return null; },
  createElement(tag) { return __mkEl(tag); },
  documentElement: {}, body: { appendChild() {}, removeChild() {} }, title: "",
};
const window = { setTimeout() { return 0; } };
const fetch = async () => ({ ok: true, json: async () => ({ ok: true, data: [] }) });
const URL = { createObjectURL() { return "blob:x"; }, revokeObjectURL() {} };
`;

/* ------------------------------------------------------------------ */
/* --units：喂 6 种 daily/hourly 组合，取 KPI 文本、小计、图表调用        */
/* ------------------------------------------------------------------ */
function unitsDriver() {
  return `
globalThis.__obs = (async () => {
  const calls = [];
  let feed = { latest: [], hourly: [], daily: [], link: [] };
  const origLine = svgLine, origBars = svgBars, origNotice = chartNotice, origSub = showKpiSub;
  svgLine = (el, points, label) => { calls.push({ fn: "svgLine", label, n: points.length }); return origLine(el, points, label); };
  svgBars = (el, items, label) => { calls.push({ fn: "svgBars", label, n: items.length }); return origBars(el, items, label); };
  chartNotice = (el, text) => { calls.push({ fn: "chartNotice", target: el.id, text }); return origNotice(el, text); };
  showKpiSub = (el, text) => { calls.push({ fn: "showKpiSub", target: el.id, text }); return origSub(el, text); };

  async function scenario(feedData) {
    calls.length = 0;
    for (const key of Object.keys(__els)) { delete __els[key]; }
    state.authed = true; state.lang = "zh"; state.mustChangePassword = false;
    state.daily = []; state.hourly = []; state.latest = [];
    __els["dashNode"] = __mkEl("dashNode"); __els["dashNode"].value = "";
    __els["dashPurpose"] = __mkEl("dashPurpose"); __els["dashPurpose"].value = "";
    feed = feedData;
    api = async (path) => {
      if (path.indexOf("/api/latest") === 0) return feed.latest;
      if (path.indexOf("/api/hourly") === 0) return feed.hourly;
      if (path.indexOf("/api/daily") === 0) return feed.daily;
      if (path.indexOf("/api/devices/link") === 0) return feed.link;
      return [];
    };
    await loadDashboard();
    return {
      kpiEnergy: __els["kpiEnergy"] ? __els["kpiEnergy"].textContent : null,
      kpiCost: __els["kpiCost"] ? __els["kpiCost"].textContent : null,
      subEnergy: __els["kpiEnergySub"] ? __els["kpiEnergySub"].textContent : null,
      subCost: __els["kpiCostSub"] ? __els["kpiCostSub"].textContent : null,
      subShown: __els["kpiEnergySub"] ? __els["kpiEnergySub"].classList.contains("show") : null,
      line: (calls.filter((c) => c.fn === "svgLine")[0] || null),
      bars: (calls.filter((c) => c.fn === "svgBars")[0] || null),
      notices: calls.filter((c) => c.fn === "chartNotice"),
    };
  }

  const kWhRow = (wh) => ({ energy_wh: wh, cost_cent: 12345, unit: "kWh", category_name: "电", purpose: "total" });
  const m3Row = (wh, unit, name) => ({ energy_wh: wh, cost_cent: 0, unit: unit, category_name: name, purpose: "other" });
  const hourRow = (ts, wh, unit) => ({ hour_start: ts, energy_wh: wh, unit: unit, purpose: "total" });
  /* 分类被删 → LEFT JOIN 出 NULL：unit 与 category_name 都是 null */
  const dirtyRow = (wh) => ({ energy_wh: wh, cost_cent: 12345, unit: null, category_name: null, purpose: "total" });

  const dirtyRows = [kWhRow(12300000), dirtyRow(3000000)];
  const obs = {
    scenarios: {},
    probes: {},
  };

  obs.scenarios.single_kwh = await scenario({
    latest: [{ point_id: 1, name: "P", value: 1, unit: "kWh", quality: 0, ts: 1767225600 }],
    hourly: [hourRow(1767225600, 1000000, "kWh"), hourRow(1767229200, 2000000, "kWh")],
    daily: [kWhRow(12300000), kWhRow(2000000)],
  });
  obs.scenarios.empty = await scenario({ latest: [], hourly: [], daily: [] });
  obs.scenarios.mixed_kwh_m3 = await scenario({
    latest: [],
    hourly: [hourRow(1767225600, 1000000, "kWh"), hourRow(1767225600, 3000000, "m3")],
    daily: [kWhRow(12300000), m3Row(4500000, "m3", "水")],
  });
  obs.scenarios.mixed_no_kwh = await scenario({
    latest: [],
    hourly: [hourRow(1767225600, 3000000, "m3")],
    daily: [m3Row(4500000, "m3", "水"), m3Row(1000000, "t", "蒸汽")],
  });
  /* 脏数据：kWh 行 + unit 为 null 的孤儿行。前端判定的分歧就在这里暴露。 */
  obs.scenarios.dirty_orphan_plus_kwh = await scenario({
    latest: [],
    hourly: [hourRow(1767225600, 1000000, "kWh")],
    daily: dirtyRows,
  });
  /* 单一非 kWh 单位（纯水表）：今天 schemas 强制 kWh，这条是「不可达状态」的观测， */
  /* 留着是为了将来放开约束时立刻有判据，不是为了现在修它。                   */
  obs.scenarios.water_only_m3 = await scenario({
    latest: [],
    hourly: [hourRow(1767225600, 3000000, "m3"), hourRow(1767229200, 1500000, "m3")],
    daily: [m3Row(4500000, "m3", "水")],
  });

  /* ---- 跨层契约取数 ---- */
  /* 前端「单位集合」判定入口。抽成 unitsOf() 之前这里是 null，
     Python 侧看到 null 就 skip，不要退化成文本断言。 */
  obs.probes.unitsOfDirty = (typeof unitsOf === "function")
    ? Array.from(unitsOf(dirtyRows)).map(String).sort()
    : null;
  obs.probes.unitsOfMixed = (typeof unitsOf === "function")
    ? Array.from(unitsOf([kWhRow(1), m3Row(1, "m3", "水")])).map(String).sort()
    : null;
  /* 占位符：本批新增的 "—" 在 Python 侧是常量、在 JS 侧是字面量。取 i18n 那一份
     （若前端后来把它提成键），让 Python 断言它等于 reports.TOTAL_PLACEHOLDER。 */
  obs.probes.placeholderNaZh = (I18N.zh && I18N.zh.placeholder_na) || null;
  obs.probes.placeholderNaEn = (I18N.en && I18N.en.placeholder_na) || null;
  /* 「未知单位」的显示名同样是跨层字面量：中英各一份，Python 侧断言两条都在。 */
  obs.probes.unitUnknownZh = (I18N.zh && I18N.zh.unit_unknown) || null;
  obs.probes.unitUnknownEn = (I18N.en && I18N.en.unit_unknown) || null;
  /* 换算除数：JS 里 1000000 与 /100 都是硬编码的，取不到常量就**测行为**——
     喂一个 MILLI_PER_KWH 量级的数，看格式化结果是不是 1.00。 */
  obs.probes.fmtKwh1000000 = fmtKwh(1000000);
  obs.probes.fmtYuan100 = fmtYuan(100);
  return obs;
})();
`;
}

/* ------------------------------------------------------------------ */
/* --daystart：直调 dayStart()，取前端日切点                            */
/* ------------------------------------------------------------------ */
function daystartDriver(dateText, boundary, extraDates) {
  const dates = [dateText].concat(extraDates);
  return `
state.dayBoundaryUtcHour = ${boundary};
globalThis.__obs = {
  boundary: ${boundary},
  dates: ${JSON.stringify(dates)}.map((text) => ({
    text: text,
    midnightUtc: Math.floor(Date.parse(text + "T00:00:00Z") / 1000),
    frontend: Number(dayStart(text)),
  })),
};
`;
}

/* ------------------------------------------------------------------ */
/* --unitset：任意行集喂给真身 unitsOf()，取回单位集合                   */
/*                                                                    */
/* 存在的理由：跨层守卫需要「同一份行、两层各算一遍」的参数化矩阵。      */
/* 没有这个入口，消费者只能把 unitsOf() 正则切出来塞进临时文件里跑——    */
/* 那等于又造了一台机器，切出来的片段换了个作用域，和真身不是一件事。    */
/* ------------------------------------------------------------------ */
function unitsetDriver(rowsJson) {
  return `
globalThis.__obs = Array.from(unitsOf(${rowsJson})).map(String);
`;
}

/* ------------------------------------------------------------------ */
/* main                                                                */
/* ------------------------------------------------------------------ */
function main(argv) {
  const htmlPath = argv[2];
  if (!htmlPath) {
    console.error("用法: node dashboard_units.cjs <index.html> --units | --daystart <date> --boundary <h>");
    process.exit(2);
  }
  const rest = argv.slice(3);
  const src = extractScript(htmlPath);

  if (rest[0] === "--units") {
    eval(STUBS + src + unitsDriver());
    globalThis.__obs.then((obs) => console.log(JSON.stringify(obs)));
    return;
  }
  if (rest[0] === "--daystart") {
    const dateText = rest[1];
    const bIndex = rest.indexOf("--boundary");
    const boundary = bIndex >= 0 ? Number(rest[bIndex + 1]) : 0;
    const extra = rest.slice(2).filter((a, i, arr) => a !== "--boundary" && arr[i - 1] !== "--boundary");
    eval(STUBS + src + daystartDriver(dateText, boundary, extra.filter((d) => /^\d{4}-\d{2}-\d{2}$/.test(d))));
    console.log(JSON.stringify(globalThis.__obs));
    return;
  }
  if (rest[0] === "--unitset") {
    let rows;
    try {
      rows = JSON.parse(rest[1]);
    } catch (error) {
      console.error("--unitset 需要合法 JSON 数组: " + error.message);
      process.exit(2);
    }
    // unitsOf() 不存在就是产品把口径入口删了 —— 让它 ReferenceError 抛出去（rc=2），
    // 消费者看到的是红，不是 skip：这一条恰恰不能靠「取不到就跳过」蒙混过去。
    eval(STUBS + src + unitsetDriver(JSON.stringify(rows)));
    console.log(JSON.stringify(globalThis.__obs));
    return;
  }
  console.error("未知模式: " + rest[0]);
  process.exit(2);
}

try {
  main(process.argv);
} catch (error) {
  console.error("harness 失败: " + error.message);
  process.exit(2);
}
