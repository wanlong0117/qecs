#!/usr/bin/env node
/**
 * 375×812 视口下的真实渲染验收（需要本机有 Chrome + 已启动的服务）。
 *
 * 为什么要有它：`pytest` 里的移动端守卫读的是 **CSS 文本**——它只能证明
 * 「560 档里写了对的规则」，证明不了「浏览器在 375px 时真的用了这些规则」。
 * 两者之间隔着 CSS 解析、层叠、以及 media query 是否命中，任何一环坏掉，
 * 守卫都是绿的。
 *
 * 为什么带自校验：写这个脚本时踩过一次——服务已经退出，`Page.navigate` 落到
 * Chrome 的错误页，于是取到一堆 `overflowX: "visible"` / `minWidth: "0px"`，
 * 看起来像「560 档完全失效」，实际是「页面根本没加载」。**测了一个不是目标的页面，
 * 比不测更危险，因为它会产出一个有说服力的假结论。** 所以第一段永远先验页面。
 *
 * 用法：
 *   node scripts/verify_layout_375.mjs                 # 自动找 Chrome，自动开关
 *   EMS_CHROME="/path/to/Chrome" node scripts/verify_layout_375.mjs
 *   EMS_URL=http://127.0.0.1:8000/ node scripts/verify_layout_375.mjs
 *
 * 退出码：0 = 全部符合；1 = 有不符合项或环境不满足。
 */
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const URL_TARGET = process.env.EMS_URL || "http://127.0.0.1:8000/";
const PORT = Number(process.env.EMS_CDP_PORT || 9333);
const VIEWPORT = { width: 375, height: 812 };

const CHROME_CANDIDATES = [
  process.env.EMS_CHROME,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
].filter(Boolean);

function findChrome() {
  for (const p of CHROME_CANDIDATES) if (existsSync(p)) return p;
  return null;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitPort(deadlineMs) {
  const end = Date.now() + deadlineMs;
  while (Date.now() < end) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`, { signal: AbortSignal.timeout(1000) });
      if (r.ok) return true;
    } catch { /* 还没起来 */ }
    await sleep(300);
  }
  return false;
}

/** 极简 CDP 客户端：只用到 enable / navigate / evaluate。 */
async function connect(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let id = 0;
  const pending = new Map();
  await new Promise((ok, bad) => {
    ws.onopen = ok;
    ws.onerror = () => bad(new Error("CDP WebSocket 连接失败"));
  });
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      const { ok, bad } = pending.get(m.id);
      pending.delete(m.id);
      m.error ? bad(new Error(JSON.stringify(m.error))) : ok(m.result);
    }
  };
  const send = (method, params = {}) => new Promise((ok, bad) => {
    const mid = ++id;
    pending.set(mid, { ok, bad });
    ws.send(JSON.stringify({ id: mid, method, params }));
  });
  return { ws, send };
}

/** 页面内执行的探针。返回 [实测值, 期望判定] 表。 */
const PROBE = `(() => {
  // ---- 第一段永远是自校验 ----
  const guard = {
    title: document.title,
    isErrorPage: !!document.querySelector("#main-frame-error"),
    hasTabs: !!document.querySelector("#tabs"),
    hasInlineStyle: [...document.querySelectorAll("style")].some(s => (s.textContent||"").includes(".chartscroll")),
  };
  if (guard.isErrorPage || !guard.hasTabs || !guard.hasInlineStyle) {
    return JSON.stringify({ ABORT: "页面不是看板，取值无意义", guard });
  }

  const host = document.createElement("div");
  host.style.cssText = "position:absolute;left:-9999px;top:0;width:360px";
  document.body.appendChild(host);
  // 用**真实类名组合**重建：.cards 必须同时有 .grid（display:grid 来自 .grid，
  // 只给 .cards 会得到 display:block，那时 grid-template-columns 算出来是 1fr 但不生效——
  // 一个"看起来对、实际没生效"的假阳性）。
  host.innerHTML = [
    '<aside class="sidebar"><nav><button type="button">nav</button></nav></aside>',
    '<button class="primary" type="button">p</button>',
    '<button class="ghost" type="button">g</button>',
    '<button class="small" type="button">s</button>',
    '<button class="block" type="button">b</button>',
    '<input type="text"><select><option>o</option></select>',
    '<div class="grid cards"><div class="card">a</div><div class="card">b</div></div>',
    '<div class="charts grid"><div class="card"><div class="chartscroll"><svg viewBox="0 0 620 260"></svg></div></div></div>',
  ].join("");

  const minHeight = (sel) => { const e = host.querySelector(sel); return e ? getComputedStyle(e).minHeight : "(missing)"; };
  const cards = host.querySelector(".cards");
  const cardsCs = getComputedStyle(cards);
  const wrap = host.querySelector(".chartscroll");
  const d = document.documentElement;

  const out = {
    guard,
    viewport: innerWidth + "x" + innerHeight,
    touch: {
      "nav button": minHeight(".sidebar nav button"),
      "button.primary": minHeight("button.primary"),
      "button.ghost": minHeight("button.ghost"),
      "button.small": minHeight("button.small"),
      "button.block": minHeight("button.block"),
      "input": minHeight("input"),
      "select": minHeight("select"),
    },
    cards: {
      display: cardsCs.display,
      template: cardsCs.gridTemplateColumns,
      columns: cardsCs.gridTemplateColumns === "none" ? 0 : cardsCs.gridTemplateColumns.split(" ").length,
    },
    chart: {
      overflowX: getComputedStyle(wrap).overflowX,
      scrollable: wrap.scrollWidth > wrap.clientWidth,
      scrollWidth: wrap.scrollWidth,
      clientWidth: wrap.clientWidth,
      svgMinWidth: getComputedStyle(wrap.querySelector("svg")).minWidth,
    },
    page: {
      scrollWidth: d.scrollWidth,
      clientWidth: d.clientWidth,
      noHorizontalScroll: d.scrollWidth === d.clientWidth,
    },
  };
  host.remove();
  return JSON.stringify(out);
})()`;

function judge(m) {
  const checks = [];
  const add = (name, ok, actual, expect) => checks.push({ name, ok, actual, expect });

  add("整页无横向滚动", m.page.noHorizontalScroll, `${m.page.scrollWidth} == ${m.page.clientWidth}`, "scrollWidth == clientWidth");
  add(".cards 单列", m.cards.display === "grid" && m.cards.columns === 1, `${m.cards.display} / ${m.cards.columns} 列`, "grid / 1 列");

  for (const [sel, val] of Object.entries(m.touch)) {
    const px = parseInt(val, 10);
    const want = sel === "button.block" ? 48 : 44;
    add(`${sel} min-height ≥ ${want}px`, Number.isFinite(px) && px >= want, val, `≥ ${want}px`);
  }

  add(".chartscroll overflow-x", ["auto", "scroll"].includes(m.chart.overflowX), m.chart.overflowX, "auto | scroll");
  add(".chartscroll 真能横向滚", m.chart.scrollable === true, `${m.chart.scrollWidth} > ${m.chart.clientWidth}`, "scrollWidth > clientWidth");
  add("svg min-width 锁 620", m.chart.svgMinWidth === "620px", m.chart.svgMinWidth, "620px");
  return checks;
}

async function main() {
  // 1) 服务可达性——先验它，否则后面测的是错误页
  try {
    const r = await fetch(URL_TARGET, { signal: AbortSignal.timeout(3000) });
    const body = await r.text();
    if (!body.includes("app_title")) {
      console.error(`✗ ${URL_TARGET} 返回的内容不像看板（没有 app_title）`);
      return 1;
    }
  } catch (e) {
    console.error(`✗ 服务不可达：${URL_TARGET}`);
    console.error("  先启动：.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000");
    return 1;
  }

  const chrome = findChrome();
  if (!chrome) {
    console.error("✗ 找不到 Chrome。用 EMS_CHROME=/path/to/Chrome 指定。");
    return 1;
  }

  const profile = mkdtempSync(join(tmpdir(), "ems-cdp-"));
  const proc = spawn(chrome, [
    "--headless=new", "--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage",
    "--disable-crashpad", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
    "--no-first-run", "--no-default-browser-check", "about:blank",
  ], { stdio: "ignore" });

  const cleanup = () => { try { proc.kill("SIGKILL"); } catch {} try { rmSync(profile, { recursive: true, force: true }); } catch {} };
  process.on("exit", cleanup);

  try {
    if (!(await waitPort(15000))) {
      console.error(`✗ Chrome 的 CDP 端口 ${PORT} 没起来`);
      return 1;
    }
    const tab = await (await fetch(`http://127.0.0.1:${PORT}/json/new?${encodeURIComponent(URL_TARGET)}`, { method: "PUT" })).json();
    const { ws, send } = await connect(tab.webSocketDebuggerUrl);
    await send("Page.enable");
    await send("Runtime.enable");
    await send("Emulation.setDeviceMetricsOverride", { ...VIEWPORT, deviceScaleFactor: 1, mobile: true });
    await send("Page.navigate", { url: URL_TARGET });
    await sleep(3000);

    const ev = await send("Runtime.evaluate", { expression: PROBE, returnByValue: true });
    ws.close();
    const raw = ev.result.value;
    const parsed = JSON.parse(raw);
    if (parsed.ABORT) {
      console.error(`✗ ${parsed.ABORT}`);
      console.error(JSON.stringify(parsed.guard, null, 1));
      return 1;
    }

    console.log(`页面：${parsed.guard.title}　视口：${parsed.viewport}\n`);
    const checks = judge(parsed);
    let failed = 0;
    for (const c of checks) {
      const mark = c.ok ? "✓" : "✗";
      if (!c.ok) failed += 1;
      console.log(`${mark} ${c.name.padEnd(28)} 实测 ${String(c.actual).padEnd(18)} 期望 ${c.expect}`);
    }
    console.log(`\n${failed === 0 ? "全部通过" : `${failed} 项不符合`}（${checks.length} 项）`);
    return failed === 0 ? 0 : 1;
  } finally {
    cleanup();
  }
}

process.exit(await main());
