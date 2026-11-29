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
const path = require("path");

/* ------------------------------------------------------------------ */
/* 取脚本                                                              */
/*   v0.2.0-rc5 起看板拆成 index.html + app.js + app.css：            */
/*   外壳只留 `<script src="app.js"></script>`，逻辑在外部文件里。      */
/*   所以这里必须**跟随 src**读文件，否则正则取到空串、整套行为用例     */
/*   会以"函数不存在"的形式静默降级成 null。                            */
/* ------------------------------------------------------------------ */
function extractScript(htmlPath) {
  const html = fs.readFileSync(htmlPath, "utf8");
  const match = html.match(/<script(?:\s+src="([^"]+)")?\s*>([\s\S]*?)<\/script>/);
  if (!match) throw new Error("index.html 里没有 <script> 块");

  const [, src, inline] = match;
  let code = inline;
  if (src) {
    // 相对 index.html 所在目录解析；只允许同目录相对路径（不允许 http/CDN）
    if (/^[a-z]+:/i.test(src) || src.startsWith("//")) {
      throw new Error("看板脚本不允许引用外部 URL: " + src);
    }
    const target = path.join(path.dirname(htmlPath), src);
    code = fs.readFileSync(target, "utf8");
  }
  // 去掉尾部 init()：它会 fetch /healthz 并操作 DOM，对观测无意义
  return code.replace(/\ninit\(\);\s*$/, "\n");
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
/* 定时器桩：必须能返回**数字句柄**，但**永不自己触发**。
   理由：自动刷新的验收要求「连续失败 3 轮后第 4 轮不再发起」。若用真定时器，
   一轮就是 REFRESH_SEC=30 秒，这条用例得 sleep 90 秒——带 sleep 的用例迟早会被
   加超时或标 skip，于是守卫变成摆设（本仓已经因为「误报 / 太慢」删过守卫了）。
   改成「排上了但不跑」，每一轮就变成一次函数调用，测试瞬间完成且完全确定。
   句柄必须非 0：产品代码里有 "if (state.refreshTimer)" 这种真值判断，
   返回 0 会让「已排上」与「没排」不可区分。
   （本段在模板字符串里，注释中一律不许出现反引号。） */
const __clock = { next: 1, pending: {} };
const window = {
  setTimeout(fn) { const id = __clock.next; __clock.next += 1; __clock.pending[id] = fn; return id; },
  clearTimeout(id) { if (id) { delete __clock.pending[id]; } },
  setInterval(fn) { const id = __clock.next; __clock.next += 1; __clock.pending[id] = fn; return id; },
  clearInterval(id) { if (id) { delete __clock.pending[id]; } },
};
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
  svgLine = (el, points, label) => {
    /* 除了条数，还要**被画上去的值**：只断言 n 无法区分"过滤掉了 m³ 行"和
       "过滤掉了那条 null 行"——两者都能让 n 从 2 变 1，而只有前者是对的。
       有人把条件写成 row.unit !== ""（丢空串、留下 m³）时，n 照样是 1。 */
    calls.push({ fn: "svgLine", label, n: points.length, values: points.map((p) => p.value) });
    return origLine(el, points, label);
  };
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

  /* ---- 取样行集缺口（批次 4 补）：daily 单单位 + hourly 混单位 ---- */
  /* 上面 6 组**没有一组**构造出这个组合，所以在它们眼里「拿 daily 的结论去过滤
     hourly」这个缺陷是不可见的。两张表不是同一批行：hourly 近 48 小时、daily 只有今天，
     所以这个组合是**日常可能发生**的，不是脏数据。
       daily 全是 kWh → 旧代码 mixedUnits=false → hourly 不过滤 → m³ 的 3.0 被画进
       「kWh」轴。屏幕上是一个看起来很正常的数字，但它是错的。
     期望：折线只有 1 个点、值是 1.0（kWh 那一行），图例含「仅 kWh」；
           而 KPI 仍是单单位正常合计（daily 确实只有一种单位，不该变成「—」）。 */
  obs.scenarios.daily_single_hourly_mixed = await scenario({
    latest: [],
    hourly: [hourRow(1767225600, 1000000, "kWh"), hourRow(1767229200, 3000000, "m3")],
    daily: [kWhRow(10000000)],
  });
  /* 对照组：daily 也混单位。这一组在**修与不修**下折线都是 1 个点，
     所以它证明不了那个缺陷——它的作用是证明上一条的「1」来自**过滤**，
     而不是来自「图没画」或「只有一行」。两条必须成对读。 */
  obs.scenarios.daily_mixed_hourly_mixed = await scenario({
    latest: [],
    hourly: [hourRow(1767225600, 1000000, "kWh"), hourRow(1767229200, 3000000, "m3")],
    daily: [kWhRow(10000000), m3Row(4500000, "m3", "水")],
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
/* --refresh：行为层验收「手动刷新不静默」「连续失败停表」                 */
/*                                                                    */
/* 为什么必须在真身里跑而不是按文本断言：这两条都是**行为**。             */
/* 「函数体里出现 silent: false 字符串」那种断言，改个变量名就红、真出     */
/* bug 却可能不红——它测的是实现细节，而缺陷长在调用链上。               */
/* 这里走完整条链：bind() 真实接线 -> 桩子按浏览器语义派发 click ->        */
/* dashRefresh() -> loadDashboard({silent:false}) -> catch -> toast()。   */
/* 任何一环被改坏（接线改成静默入口、catch 里判断写反、静默路径提前        */
/* return 掉），toasts 数组就不动了 —— 这才是能抓住 bug 的断言。          */
/* ------------------------------------------------------------------ */
function refreshDriver() {
  return `
globalThis.__obs = (async () => {
  const obs = { manual: {}, auto: {} };

  /* toast 是失败路径唯一可观测的出口：静默分支一条都不该走到它。 */
  const toasts = [];
  const origToast = toast;
  toast = (message, isError) => {
    toasts.push({ message: String(message), isError: isError === true });
    return origToast(message, isError);
  };

  function resetState() {
    for (const key of Object.keys(__els)) { delete __els[key]; }
    state.lang = "zh";
    state.authed = true;
    state.mustChangePassword = false;
    state.activeTab = "dashboard";
    state.refreshing = false;
    state.autoStopped = false;
    state.failStreak = 0;
    state.lastLoadedAt = 0;
    state.refreshTimer = 0;
    state.ageTimer = 0;
    state.daily = []; state.hourly = []; state.latest = [];
    toasts.length = 0;
  }

  /* dashRefresh() 的返回值没有被 onclick 持有，是 fire-and-forget。
     必须自己让出宏任务让它落地，否则读到的还是"还没失败"的中间态。 */
  const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

  /* ---- (1) 手动路径：点按钮，失败必须被**看见** ---- */
  resetState();
  let manualCalls = 0;
  api = async () => { manualCalls += 1; throw new Error("BOOM"); };
  bind();                      // 用真实接线，不手工赋 onclick
  $("dashRefresh").click();    // 桩子按浏览器语义派发 {type:"click"}
  await settle(); await settle();
  obs.manual = {
    /* 一次 loadDashboard 并发打 3 个接口（latest/hourly/daily），
       所以这里数的是**请求数**而不是轮数；断言只看"有没有"，不看具体值。 */
    apiCalls: manualCalls,
    toastCount: toasts.length,
    toasts: toasts.slice(),
    refreshing: state.refreshing === true,
  };

  /* ---- (2) 自动路径：连续失败 3 轮停表，第 4 轮不再发起 ---- */
  resetState();
  let autoCalls = 0;
  api = async () => { autoCalls += 1; throw new Error("BOOM"); };
  const perTick = [];
  for (let i = 0; i < 6; i += 1) {
    const before = autoCalls;
    await autoRefreshTick();
    /* 记「这一轮有没有发起请求」而不是请求条数：条数会随 loadDashboard
       内部接口个数变化，那种数字一改就红，是伪精确。 */
    perTick.push(autoCalls > before ? 1 : 0);
  }
  obs.auto = {
    perTick: perTick,
    apiCalls: autoCalls,
    autoStopped: state.autoStopped === true,
    failStreak: state.failStreak,
    refreshTimer: state.refreshTimer,
    ageTimer: state.ageTimer,
    /* 自动失败必须**静默**：弱网抖一下就弹红条，用户会去关机重启。 */
    toastCount: toasts.length,
    /* 桩子里没有 visibilityState（取值 undefined）。自动轮询能跑起来这件事
       本身就是判据 "!== hidden" 的证据：若写成 === "visible"，这里是 0 轮。 */
    visibilityState: String(document.visibilityState),
  };

  /* ---- (3) 停表之后手动刷新成功：必须把表**重新上起来** ---- */
  /* 只清 autoStopped 不上表的后果是「角标消失、『N 秒前』还在走、数据再也不更新」——
     跟这一批要消灭的静默死亡是同一个形态，只是换了个触发点（用户点一次刷新把它
     "治好"了，然后以为好了）。 */
  resetState();
  state.autoStopped = true;
  state.failStreak = MAX_AUTO_FAILURES;
  api = async () => [];
  bind();
  $("dashRefresh").click();
  await settle(); await settle();
  obs.recovered = {
    autoStopped: state.autoStopped === true,
    refreshTimer: state.refreshTimer,
    ageTimer: state.ageTimer,
    loaded: state.lastLoadedAt > 0,
    toastCount: toasts.length,
  };
  return obs;
})();
`;
}

/* ------------------------------------------------------------------ */
/* --link：喂一组设备，取汇总行文案与每个圆点的标签文本                  */
/*                                                                    */
/* 为什么需要它：汇总行与圆点曾经是**两条渲染路径**，删掉一个 `link_*` 键时 */
/* 汇总显示键名、圆点显示后端 label——同一屏上两种答案。这类缺陷只能靠"把两 */
/* 处一起读出来比较"发现，文本断言看不见（两处代码各自都"看起来对"）。       */
/* dropKey 用来模拟"i18n 少一个键"，是验兜底是否可达的唯一办法。           */
/* ------------------------------------------------------------------ */
function linkDriver(devicesJson, lang, dropKey) {
  const drop = dropKey ? `delete I18N[state.lang][${JSON.stringify(dropKey)}];` : "";
  return `
globalThis.__obs = (async () => {
  state.authed = true;
  state.lang = ${JSON.stringify(lang)};
  ${drop}
  api = async (path) => (String(path).indexOf("/api/devices/link") === 0 ? ${devicesJson} : []);
  await loadDeviceLink();
  const html = __els["linkList"] ? __els["linkList"].innerHTML : "";
  const labels = [];
  const re = /link-state">([^<]*)</g;
  let match;
  while ((match = re.exec(html)) !== null) { labels.push(match[1]); }
  return {
    summary: __els["linkSummary"] ? __els["linkSummary"].textContent : null,
    labels: labels,
    hintHidden: __els["linkHint"] ? __els["linkHint"].hidden === true : null,
    lang: state.lang,
  };
})();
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
  if (rest[0] === "--link") {
    let devices;
    try {
      devices = JSON.parse(rest[1]);
    } catch (error) {
      console.error("--link 需要合法 JSON 数组: " + error.message);
      process.exit(2);
    }
    const langIndex = rest.indexOf("--lang");
    const lang = langIndex >= 0 ? rest[langIndex + 1] : "zh";
    const dropIndex = rest.indexOf("--drop");
    const dropKey = dropIndex >= 0 ? rest[dropIndex + 1] : "";
    eval(STUBS + src + linkDriver(JSON.stringify(devices), lang, dropKey));
    globalThis.__obs.then((obs) => console.log(JSON.stringify(obs)));
    return;
  }
  if (rest[0] === "--refresh") {
    // 自动刷新是**异步**的，观测值要等 promise；与 --units 同一种收尾方式。
    eval(STUBS + src + refreshDriver());
    globalThis.__obs.then((obs) => console.log(JSON.stringify(obs)));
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
