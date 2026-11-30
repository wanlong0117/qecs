/* QECS HVAC & Chiller Plant SVG Templates (Zero-Build Vanilla JS IIFE)
 * Unified ISA-101 light-2.5D visual language matching ahu_svg.js (var(--sc-*))
 * Supports L3 unit schematics: ah, mau, exhaust_scrubber, chiller, heat_pump, cooling_tower, pump_station
 * Supports L2 plant overview: renderChillerPlant / updateChillerPlant
 */
(function () {
  "use strict";

  var SUPPORTED_TYPES = {
    ah: true,
    mau: true,
    exhaust_scrubber: true,
    chiller: true,
    heat_pump: true,
    cooling_tower: true,
    pump_station: true
  };

  /* -------------------- Shared Helpers -------------------- */

  function escHtml(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtVal(pt, fallback) {
    if (!pt || pt.value === null || pt.value === undefined || isNaN(Number(pt.value))) {
      return fallback !== undefined ? fallback : "--";
    }
    var dec = typeof pt.decimals === "number" ? pt.decimals : 1;
    return Number(pt.value).toFixed(dec);
  }

  function fmtNum(val, dec, fallback) {
    if (val === null || val === undefined || isNaN(Number(val))) {
      return fallback !== undefined ? fallback : "--";
    }
    return Number(val).toFixed(typeof dec === "number" ? dec : 1);
  }

  function numVal(points, role, fallback) {
    if (!points || !points[role] || points[role].value === null || points[role].value === undefined) {
      return fallback;
    }
    var n = Number(points[role].value);
    return isNaN(n) ? fallback : n;
  }

  function getEqType(deviceData) {
    if (!deviceData) return "";
    if (deviceData.equipment_type) return String(deviceData.equipment_type);
    if (deviceData.device && deviceData.device.equipment_type) {
      return String(deviceData.device.equipment_type);
    }
    return "";
  }

  function buildSparklinePath(samples, x, y, w, h) {
    if (!Array.isArray(samples) || samples.length < 2) {
      return { line: "", area: "" };
    }
    var vals = [];
    for (var i = 0; i < samples.length; i++) {
      var raw = samples[i];
      var v = typeof raw === "number" ? raw : Number(raw && raw.value);
      if (!isNaN(v)) vals.push(v);
    }
    if (vals.length < 2) return { line: "", area: "" };
    var min = vals[0];
    var max = vals[0];
    for (var j = 1; j < vals.length; j++) {
      if (vals[j] < min) min = vals[j];
      if (vals[j] > max) max = vals[j];
    }
    var span = max - min;
    if (span < 0.001) span = 1;
    var pts = [];
    for (var k = 0; k < vals.length; k++) {
      var px = x + (k / (vals.length - 1)) * w;
      var py = y + h - ((vals[k] - min) / span) * h;
      pts.push(px.toFixed(1) + "," + py.toFixed(1));
    }
    var line = "M " + pts.join(" L ");
    var area =
      line +
      " L " + (x + w).toFixed(1) + "," + (y + h).toFixed(1) +
      " L " + x.toFixed(1) + "," + (y + h).toFixed(1) + " Z";
    return { line: line, area: area };
  }

  function setText(root, bind, text) {
    var el = root.querySelector('[data-bind="' + bind + '"]');
    if (el) el.textContent = text;
  }

  function setAttr(root, bind, attr, val) {
    var el = root.querySelector('[data-bind="' + bind + '"]');
    if (el) el.setAttribute(attr, val);
  }

  function setStyle(root, bind, prop, val) {
    var el = root.querySelector('[data-bind="' + bind + '"]');
    if (el) el.style[prop] = val;
  }

  function setSpark(root, prefix, samples, x, y, w, h) {
    var sp = buildSparklinePath(samples, x, y, w, h);
    setAttr(root, prefix + "-line", "d", sp.line);
    setAttr(root, prefix + "-area", "d", sp.area);
  }

  function resolvePointByRole(latest, role) {
    if (!latest || !latest.points || !role) return null;
    if (latest.points[role]) return latest.points[role];
    var keys = Object.keys(latest.points);
    for (var i = 0; i < keys.length; i++) {
      var candidate = latest.points[keys[i]];
      if (candidate && candidate.semantic_role === role) {
        return candidate;
      }
    }
    return null;
  }

  function findHitEl(target, stopAt, attrName) {
    var cur = target;
    while (cur && cur !== stopAt) {
      if (
        cur.getAttribute &&
        cur.getAttribute(attrName) &&
        cur.classList &&
        cur.classList.contains("scada-ctrl-hit")
      ) {
        return cur;
      }
      cur = cur.parentNode;
    }
    return null;
  }

  /* -------------------- Shared SVG Building Blocks -------------------- */

  function svgDefs() {
    return [
      "  <defs>",
      '    <linearGradient id="hpSparkCyan" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.32"/>',
      '      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.0"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpSparkGreen" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#4ADE80" stop-opacity="0.28"/>',
      '      <stop offset="100%" stop-color="#4ADE80" stop-opacity="0.0"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpSparkAmber" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#FBBF24" stop-opacity="0.30"/>',
      '      <stop offset="100%" stop-color="#FBBF24" stop-opacity="0.0"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpWaterFill" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.55"/>',
      '      <stop offset="100%" stop-color="#0284C7" stop-opacity="0.82"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpHotWaterFill" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#FBBF24" stop-opacity="0.62"/>',
      '      <stop offset="100%" stop-color="#EF4444" stop-opacity="0.78"/>',
      "    </linearGradient>",
      '    <marker id="hpArrCyan" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 1 1 L 9 5 L 1 9 z" fill="#38BDF8"/>',
      "    </marker>",
      '    <marker id="hpArrAmber" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 1 1 L 9 5 L 1 9 z" fill="#FBBF24"/>',
      "    </marker>",
      '    <marker id="hpArrGreen" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 1 1 L 9 5 L 1 9 z" fill="#4ADE80"/>',
      "    </marker>",
      '    <marker id="hpArrRed" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 1 1 L 9 5 L 1 9 z" fill="#F87171"/>',
      "    </marker>",
      "  </defs>"
    ].join("\n");
  }

  function svgHeader(defaultTitle, defaultSubtitle, hintText) {
    return [
      '  <g id="hp-header">',
      '    <rect x="16" y="12" width="1168" height="48" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <circle data-bind="online-dot" cx="38" cy="36" r="6" fill="var(--sc-green)"/>',
      '    <text data-bind="dev-name" x="54" y="34" fill="var(--sc-text)" font-size="16" font-weight="700">' + escHtml(defaultTitle) + "</text>",
      '    <text data-bind="dev-loc" x="54" y="50" fill="var(--sc-text-sub)" font-size="11.5">' + escHtml(defaultSubtitle) + "</text>",
      '    <g data-bind="hdr-status-pill">',
      '      <rect data-bind="hdr-status-bg" x="456" y="21" width="136" height="30" rx="15" fill="var(--sc-green-soft)" stroke="var(--sc-green)" stroke-width="1.3"/>',
      '      <circle data-bind="hdr-status-dot" cx="474" cy="36" r="4.5" fill="var(--sc-green)"/>',
      '      <text data-bind="hdr-status-txt" x="530" y="40" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">运行中 RUN</text>',
      "    </g>",
      '    <g data-bind="hdr-mode-pill">',
      '      <rect data-bind="hdr-mode-bg" x="606" y="21" width="156" height="30" rx="15" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '      <text data-bind="hdr-mode-txt" x="684" y="40" text-anchor="middle" fill="var(--sc-cyan)" font-size="12" font-weight="700">● 自动联控 AUTO</text>',
      "    </g>",
      '    <text x="1168" y="40" text-anchor="end" fill="var(--sc-text-sub)" font-size="11.5">' + escHtml(hintText || "点击设备部件或下方设定卡片打开 L4 控制抽屉") + "</text>",
      "  </g>"
    ].join("\n");
  }

  function svgImpeller(cx, cy, r, bindName, bladeColor, running) {
    var c = bladeColor || "var(--sc-cyan)";
    var runAttr = running === false ? "0" : "1";
    var b = r * 0.72;
    var s = r * 0.42;
    var d1 = "M" + cx + " " + cy + " C" + cx + " " + (cy - b) + ", " + (cx + s) + " " + (cy - b) + ", " + (cx + s * 0.6) + " " + (cy - s * 0.45) + " Z";
    var d2 = "M" + cx + " " + cy + " C" + (cx + b) + " " + cy + ", " + (cx + b) + " " + (cy + s) + ", " + (cx + s * 0.45) + " " + (cy + s * 0.6) + " Z";
    var d3 = "M" + cx + " " + cy + " C" + cx + " " + (cy + b) + ", " + (cx - s) + " " + (cy + b) + ", " + (cx - s * 0.6) + " " + (cy + s * 0.45) + " Z";
    var d4 = "M" + cx + " " + cy + " C" + (cx - b) + " " + cy + ", " + (cx - b) + " " + (cy - s) + ", " + (cx - s * 0.45) + " " + (cy - s * 0.6) + " Z";
    return [
      '      <g class="scada-impeller" data-bind="' + bindName + '" data-running="' + runAttr + '">',
      '        <path d="' + d1 + '" fill="' + c + '"/>',
      '        <path d="' + d2 + '" fill="' + c + '"/>',
      '        <path d="' + d3 + '" fill="' + c + '"/>',
      '        <path d="' + d4 + '" fill="' + c + '"/>',
      '        <circle cx="' + cx + '" cy="' + cy + '" r="' + Math.max(4, Math.round(r * 0.16)) + '" fill="var(--sc-panel)" stroke="' + c + '" stroke-width="2"/>',
      "      </g>"
    ].join("\n");
  }

  function svgCtrlCard(cfg) {
    var x = cfg.x;
    var y = cfg.y;
    var w = cfg.w;
    var h = cfg.h;
    var cx = x + w / 2;
    var pillW = Math.min(w - 20, 96);
    var pillX = cx - pillW / 2;
    var pillY = y + h - 32;
    var bgBind = cfg.bgBind ? ' data-bind="' + cfg.bgBind + '"' : "";
    return [
      '    <g class="scada-ctrl-hit" data-role="' + cfg.role + '" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box"' + bgBind + ' x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="8" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      '      <text x="' + (x + 12) + '" y="' + (y + 22) + '" fill="var(--sc-text-sub)" font-size="11" font-weight="700">' + escHtml(cfg.title) + "</text>",
      '      <text data-bind="' + cfg.valBind + '" class="scada-num" x="' + cx + '" y="' + (y + 58) + '" text-anchor="middle" fill="' + (cfg.valColor || "var(--sc-cyan)") + '" font-size="' + (cfg.fontSize || 20) + '" font-weight="700">' + escHtml(cfg.valText || "--") + "</text>",
      '      <rect x="' + pillX + '" y="' + pillY + '" width="' + pillW + '" height="24" rx="12" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '      <text x="' + cx + '" y="' + (pillY + 16) + '" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">' + escHtml(cfg.pillText || "⚙ 设置") + "</text>",
      "    </g>"
    ].join("\n");
  }

  function updateHeader(svg, deviceData, subtitleTag, isRun, isFault, modeText, isModeWarn) {
    var dev = deviceData.device || {};
    setText(svg, "dev-name", dev.name || subtitleTag);
    var loc =
      (dev.building_name || dev.building_code || "A栋") +
      " · " +
      (dev.floor_no || "--") +
      " " +
      subtitleTag +
      " · ISA-101 轻2.5D工艺画面";
    setText(svg, "dev-loc", loc);
    setAttr(svg, "online-dot", "fill", dev.online === false ? "var(--sc-red)" : "var(--sc-green)");

    var stColor = isFault ? "var(--sc-red)" : isRun ? "var(--sc-green)" : "var(--sc-slate)";
    var stSoft = isFault ? "var(--sc-red-soft)" : isRun ? "var(--sc-green-soft)" : "var(--sc-panel-2)";
    var stTxt = isFault ? "故障 ALARM" : isRun ? "运行中 RUN" : "停机 STOP";
    setAttr(svg, "hdr-status-bg", "fill", stSoft);
    setAttr(svg, "hdr-status-bg", "stroke", stColor);
    setAttr(svg, "hdr-status-dot", "fill", stColor);
    setAttr(svg, "hdr-status-txt", "fill", stColor);
    setText(svg, "hdr-status-txt", stTxt);

    var mColor = isModeWarn ? "var(--sc-amber)" : "var(--sc-cyan)";
    var mSoft = isModeWarn ? "var(--sc-amber-soft)" : "var(--sc-cyan-soft)";
    setAttr(svg, "hdr-mode-bg", "fill", mSoft);
    setAttr(svg, "hdr-mode-bg", "stroke", mColor);
    setAttr(svg, "hdr-mode-txt", "fill", mColor);
    setText(svg, "hdr-mode-txt", modeText);
  }

  /* ========================================================================
   * 1. AH (空调箱 / 风柜)
   * Roles: supply_temp, return_temp, fan_run, fan_fault, fan_remote,
   *        fan_freq_fb, valve_fb, filter_dp
   * Ctrl : fan_cmd, fan_freq_sp, valve_cmd, temp_sp, mode_auto
   * ====================================================================== */
  function tplAh() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="ah" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="空调箱工艺流程图">',
      svgDefs(),
      svgHeader("A-AH-101", "生产车间空调箱 · ISA-101 轻2.5D工艺画面"),

      /* 2.5D Air Handling Casing */
      '  <g id="ah-casing">',
      '    <polygon points="122,126 154,100 1076,100 1044,126" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <polygon points="1044,126 1076,100 1076,326 1044,352" fill="var(--sc-duct-side)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <rect x="122" y="126" width="922" height="226" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.8"/>',
      '    <line x1="396" y1="126" x2="396" y2="352" stroke="var(--sc-border-strong)" stroke-width="1.2" stroke-dasharray="4 4"/>',
      '    <line x1="704" y1="126" x2="704" y2="352" stroke="var(--sc-border-strong)" stroke-width="1.2" stroke-dasharray="4 4"/>',
      '    <text x="259" y="117" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">01 · 进风过滤段 FILTER</text>',
      '    <text x="550" y="117" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">02 · 表冷盘管与水阀 COIL</text>',
      '    <text x="874" y="117" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">03 · 变频送风段 SUPPLY FAN</text>',

      /* Left Intake Duct */
      '    <rect x="20" y="196" width="102" height="82" rx="4" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <text x="71" y="185" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">回风/进风</text>',
      '    <text data-bind="ah-ret-duct" class="scada-num" x="71" y="298" text-anchor="middle" fill="var(--sc-amber)" font-size="12" font-weight="700">25.4 ℃</text>',
      '    <line data-bind="ah-flow-1" class="scada-flow-line" x1="28" y1="224" x2="112" y2="224" stroke="var(--sc-cyan)" stroke-width="2.4" marker-end="url(#hpArrCyan)"/>',
      '    <line data-bind="ah-flow-2" class="scada-flow-line" x1="28" y1="250" x2="112" y2="250" stroke="var(--sc-cyan)" stroke-width="2.4" marker-end="url(#hpArrCyan)"/>',

      /* Internal Airflow */
      '    <line data-bind="ah-flow-3" class="scada-flow-line" x1="322" y1="236" x2="452" y2="236" stroke="var(--sc-cyan)" stroke-width="2.4" marker-end="url(#hpArrCyan)"/>',
      '    <line data-bind="ah-flow-4" class="scada-flow-line" x1="628" y1="236" x2="778" y2="236" stroke="var(--sc-cyan)" stroke-width="2.4" marker-end="url(#hpArrCyan)"/>',

      /* Right Outlet Duct */
      '    <rect x="1076" y="196" width="104" height="82" rx="4" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <text x="1128" y="185" text-anchor="middle" fill="var(--sc-cyan)" font-size="11.5" font-weight="700">车间送风</text>',
      '    <text data-bind="ah-sup-duct" class="scada-num" x="1128" y="298" text-anchor="middle" fill="var(--sc-cyan)" font-size="12" font-weight="700">22.6 ℃</text>',
      '    <line data-bind="ah-flow-5" class="scada-flow-line" x1="1084" y1="224" x2="1170" y2="224" stroke="var(--sc-cyan)" stroke-width="2.5" marker-end="url(#hpArrCyan)"/>',
      '    <line data-bind="ah-flow-6" class="scada-flow-line" x1="1084" y1="250" x2="1170" y2="250" stroke="var(--sc-cyan)" stroke-width="2.5" marker-end="url(#hpArrCyan)"/>',
      "  </g>",

      /* Sec 01: Primary Filter */
      '  <g id="ah-filter">',
      '    <rect x="182" y="148" width="54" height="176" rx="4" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.6"/>',
      '    <path d="M192 158 L226 176 L192 194 L226 212 L192 230 L226 248 L192 266 L226 284 L192 302 L226 314" fill="none" stroke="var(--sc-cyan)" stroke-width="2.2" stroke-linejoin="round"/>',
      '    <rect x="250" y="184" width="128" height="96" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="262" y="205" fill="var(--sc-text-sub)" font-size="11" font-weight="700">初效滤网压差</text>',
      '    <text data-bind="ah-filter-dp" class="scada-num" x="262" y="236" fill="var(--sc-cyan)" font-size="20" font-weight="700">118.0 Pa</text>',
      '    <rect x="262" y="252" width="104" height="8" rx="4" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="ah-filter-bar" x="262" y="252" width="40" height="8" rx="4" fill="var(--sc-cyan)"/>',
      '    <text x="262" y="272" fill="var(--sc-text-dim)" font-size="10">堵塞预警 ≥240 Pa</text>',
      "  </g>",

      /* Sec 02: Cooling Coil + Motorized Valve */
      '  <g id="ah-coil">',
      '    <rect x="466" y="152" width="152" height="154" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.6"/>',
      '    <path d="M484 172 H600 M484 196 H600 M484 220 H600 M484 244 H600 M484 268 H600 M484 290 H600" stroke="var(--sc-cyan)" stroke-width="3" stroke-linecap="round" opacity="0.82"/>',
      '    <path d="M600 172 C610 172 610 196 600 196 M484 196 C474 196 474 220 484 220 M600 220 C610 220 610 244 600 244 M484 244 C474 244 474 268 484 268 M600 268 C610 268 610 290 600 290" fill="none" stroke="var(--sc-cyan)" stroke-width="2.4"/>',
      '    <line data-bind="ah-water-flow" class="scada-flow-line" x1="542" y1="306" x2="542" y2="394" stroke="var(--sc-cyan)" stroke-width="3.2" marker-end="url(#hpArrCyan)"/>',
      '    <g class="scada-ctrl-hit" data-role="valve_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="456" y="362" width="172" height="54" rx="7" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      '      <text x="468" y="381" fill="var(--sc-text-sub)" font-size="11" font-weight="700">表冷电动水阀</text>',
      '      <text data-bind="ah-valve-fb" class="scada-num" x="616" y="382" text-anchor="end" fill="var(--sc-cyan)" font-size="15" font-weight="700">42.0%</text>',
      '      <rect x="468" y="392" width="148" height="8" rx="4" fill="var(--sc-panel-2)"/>',
      '      <rect data-bind="ah-valve-bar" x="468" y="392" width="62" height="8" rx="4" fill="var(--sc-cyan)"/>',
      "    </g>",
      "  </g>",

      /* Sec 03: Supply Fan + VFD */
      '  <g id="ah-fan">',
      '    <rect data-bind="ah-rem-bg" x="832" y="138" width="88" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="ah-rem-txt" x="876" y="153" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">远程 REMOTE</text>',
      '    <g class="scada-ctrl-hit" data-role="fan_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="ah-fan-ring" cx="876" cy="224" r="50" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.8"/>',
      '      <circle cx="876" cy="224" r="39" fill="none" stroke="var(--sc-border-strong)" stroke-width="1.1" stroke-dasharray="3 3"/>',
      svgImpeller(876, 224, 38, "ah-fan-impeller", "var(--sc-cyan)"),
      '      <text data-bind="ah-fan-txt" x="876" y="292" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">送风机 · 运行</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" data-role="fan_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="794" y="302" width="164" height="40" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      '      <text x="806" y="318" fill="var(--sc-text-sub)" font-size="10.5" font-weight="600">变频频率 VFD</text>',
      '      <text data-bind="ah-freq-fb" class="scada-num" x="948" y="319" text-anchor="end" fill="var(--sc-cyan)" font-size="14" font-weight="700">38.0 Hz</text>',
      '      <text x="806" y="335" fill="var(--sc-text-dim)" font-size="10">设定 SP</text>',
      '      <text data-bind="ah-freq-sp" class="scada-num" x="948" y="335" text-anchor="end" fill="var(--sc-text-sub)" font-size="11" font-weight="600">38.0 Hz</text>',
      "    </g>",
      "  </g>",

      /* Bottom Row: Metrics + Sparklines + Control Cards */
      '  <g id="ah-bottom">',
      '    <rect x="16" y="434" width="268" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="30" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">送风温度 SUPPLY TEMP</text>',
      '    <text data-bind="ah-sup-temp" class="scada-num" x="30" y="490" fill="var(--sc-cyan)" font-size="26" font-weight="700">22.6 ℃</text>',
      '    <text x="270" y="456" text-anchor="end" fill="var(--sc-text-dim)" font-size="10.5">回风 <tspan data-bind="ah-ret-temp" fill="var(--sc-text)">25.4 ℃</tspan></text>',
      '    <path data-bind="ah-sp-temp-area" d="" fill="url(#hpSparkCyan)"/>',
      '    <path data-bind="ah-sp-temp-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="2"/>',

      '    <rect x="296" y="434" width="252" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="310" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">风机频率 VFD FREQ</text>',
      '    <text data-bind="ah-freq-big" class="scada-num" x="310" y="490" fill="var(--sc-green)" font-size="26" font-weight="700">38.0 Hz</text>',
      '    <text x="534" y="456" text-anchor="end" fill="var(--sc-text-dim)" font-size="10.5">近1h趋势</text>',
      '    <path data-bind="ah-sp-freq-area" d="" fill="url(#hpSparkGreen)"/>',
      '    <path data-bind="ah-sp-freq-line" d="" fill="none" stroke="var(--sc-green)" stroke-width="2"/>',

      svgCtrlCard({ x: 560, y: 434, w: 146, h: 112, role: "fan_cmd", title: "风机启停 CMD", valBind: "ah-card-fan", valText: "运行", valColor: "var(--sc-green)", pillText: "⚙ 启停控制" }),
      svgCtrlCard({ x: 718, y: 434, w: 146, h: 112, role: "valve_cmd", title: "水阀开度 SP", valBind: "ah-card-valve", valText: "42.0 %", valColor: "var(--sc-cyan)", pillText: "⚙ 设置开度" }),
      svgCtrlCard({ x: 876, y: 434, w: 148, h: 112, role: "temp_sp", title: "送风温度 SP", valBind: "ah-card-tsp", valText: "22.5 ℃", valColor: "var(--sc-cyan)", pillText: "⚙ 设置温度" }),
      svgCtrlCard({ x: 1036, y: 434, w: 148, h: 112, role: "mode_auto", title: "控制模式 MODE", valBind: "ah-card-mode", bgBind: "ah-card-mode-bg", valText: "自动 PID", fontSize: 18, pillText: "⚙ 切换模式" }),
      "  </g>",
      "</svg>"
    ].join("\n");
  }

  function updAh(svg, data) {
    var pts = data.points || {};
    var sparks = data.sparklines || {};
    var run = numVal(pts, "fan_run", 0) >= 0.5;
    var fault = numVal(pts, "fan_fault", 0) >= 0.5;
    var remote = numVal(pts, "fan_remote", 1) >= 0.5;
    var isAuto = numVal(pts, "mode_auto", 1) >= 0.5;

    updateHeader(svg, data, "空调箱 AH", run, fault, isAuto ? "● 自动 PID 联控" : "✋ 手动覆写 MANUAL", !isAuto);

    var fColor = fault ? "var(--sc-red)" : run ? "var(--sc-green)" : "var(--sc-slate)";
    setAttr(svg, "ah-fan-ring", "stroke", fColor);
    setAttr(svg, "ah-fan-impeller", "data-running", run && !fault ? "1" : "0");
    setAttr(svg, "ah-fan-txt", "fill", fColor);
    setText(svg, "ah-fan-txt", fault ? "送风机 · 故障" : run ? "送风机 · 运行" : "送风机 · 停机");

    setText(svg, "ah-rem-txt", remote ? "远程 REMOTE" : "本地 LOCAL");
    setAttr(svg, "ah-rem-txt", "fill", remote ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "ah-rem-bg", "fill", remote ? "var(--sc-cyan-soft)" : "var(--sc-amber-soft)");
    setAttr(svg, "ah-rem-bg", "stroke", remote ? "var(--sc-cyan)" : "var(--sc-amber)");

    for (var i = 1; i <= 6; i++) {
      setAttr(svg, "ah-flow-" + i, "data-active", run ? "1" : "0");
    }

    var dp = numVal(pts, "filter_dp", 0);
    var dpCol = dp >= 300 ? "var(--sc-red)" : dp >= 240 ? "var(--sc-amber)" : "var(--sc-cyan)";
    setText(svg, "ah-filter-dp", fmtVal(pts.filter_dp, "--") + " Pa");
    setAttr(svg, "ah-filter-dp", "fill", dpCol);
    setAttr(svg, "ah-filter-bar", "fill", dpCol);
    setAttr(svg, "ah-filter-bar", "width", (Math.max(0, Math.min(1, dp / 350)) * 104).toFixed(1));

    var vFb = Math.max(0, Math.min(100, numVal(pts, "valve_fb", 0)));
    setText(svg, "ah-valve-fb", fmtVal(pts.valve_fb, "--") + "%");
    setAttr(svg, "ah-valve-bar", "width", ((vFb / 100) * 148).toFixed(1));
    setAttr(svg, "ah-water-flow", "data-active", vFb > 1 ? "1" : "0");

    setText(svg, "ah-freq-fb", fmtVal(pts.fan_freq_fb, "--") + " Hz");
    setText(svg, "ah-freq-sp", fmtVal(pts.fan_freq_sp, "--") + " Hz");
    setText(svg, "ah-freq-big", fmtVal(pts.fan_freq_fb, "--") + " Hz");
    setText(svg, "ah-sup-temp", fmtVal(pts.supply_temp, "--") + " ℃");
    setText(svg, "ah-ret-temp", fmtVal(pts.return_temp, "--") + " ℃");
    setText(svg, "ah-sup-duct", fmtVal(pts.supply_temp, "--") + " ℃");
    setText(svg, "ah-ret-duct", fmtVal(pts.return_temp, "--") + " ℃");

    setText(svg, "ah-card-fan", fault ? "故障" : run ? "运行中" : "已停机");
    setAttr(svg, "ah-card-fan", "fill", fColor);
    setText(svg, "ah-card-valve", fmtVal(pts.valve_cmd || pts.valve_fb, "--") + " %");
    setText(svg, "ah-card-tsp", fmtVal(pts.temp_sp, "--") + " ℃");
    setText(svg, "ah-card-mode", isAuto ? "自动 PID" : "✋ 手动");
    setAttr(svg, "ah-card-mode", "fill", isAuto ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "ah-card-mode-bg", "stroke", isAuto ? "var(--sc-cyan)" : "var(--sc-amber)");

    setSpark(svg, "ah-sp-temp", sparks.supply_temp, 30, 502, 240, 32);
    setSpark(svg, "ah-sp-freq", sparks.fan_freq_fb, 310, 502, 224, 32);
  }

  /* ========================================================================
   * 2. MAU (新风机组)
   * Roles: outdoor_temp, outdoor_rh, dew_temp, supply_temp, supply_rh,
   *        oa_damper_fb, f1_dp, f2_dp, f3_dp, fan_run, fan_fault, fan_remote,
   *        fan_freq_fb, precool_fb, reheat_fb, hum_fb
   * Ctrl : oa_damper_cmd, fan_cmd, fan_freq_sp, dew_temp_sp, supply_temp_sp, mode_auto
   * ====================================================================== */
  function tplMau() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="mau" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="新风机组工艺流程图">',
      svgDefs(),
      svgHeader("A-MAU-201", "洁净新风机组 · 三级过滤与露点温湿度控制"),

      /* 2.5D MAU Casing */
      '  <g id="mau-casing">',
      '    <polygon points="138,124 166,98 1084,98 1056,124" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <polygon points="1056,124 1084,98 1084,334 1056,360" fill="var(--sc-duct-side)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <rect x="138" y="124" width="918" height="236" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.8"/>',
      '    <line x1="280" y1="124" x2="280" y2="360" stroke="var(--sc-border-strong)" stroke-width="1.1" stroke-dasharray="4 4"/>',
      '    <line x1="516" y1="124" x2="516" y2="360" stroke="var(--sc-border-strong)" stroke-width="1.1" stroke-dasharray="4 4"/>',
      '    <line x1="816" y1="124" x2="816" y2="360" stroke="var(--sc-border-strong)" stroke-width="1.1" stroke-dasharray="4 4"/>',
      '    <text x="209" y="115" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">01 · 新风阀 OA</text>',
      '    <text x="398" y="115" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">02 · 三级过滤段 F1/F2/F3</text>',
      '    <text x="666" y="115" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">03 · 预冷 / 再热 / 加湿段</text>',
      '    <text x="936" y="115" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">04 · 变频送风机 FAN</text>',

      /* Outdoor Intake */
      '    <rect x="16" y="170" width="122" height="140" rx="6" fill="var(--sc-panel)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      '    <text x="77" y="192" text-anchor="middle" fill="var(--sc-amber)" font-size="11" font-weight="700">室外新风 OA</text>',
      '    <text data-bind="mau-oa-t" class="scada-num" x="77" y="222" text-anchor="middle" fill="var(--sc-text)" font-size="17" font-weight="700">31.2 ℃</text>',
      '    <text data-bind="mau-oa-rh" class="scada-num" x="77" y="244" text-anchor="middle" fill="var(--sc-cyan)" font-size="14" font-weight="700">68.0 %</text>',
      '    <line data-bind="mau-flow-1" class="scada-flow-line" x1="30" y1="274" x2="132" y2="274" stroke="var(--sc-amber)" stroke-width="2.4" marker-end="url(#hpArrAmber)"/>',

      /* Supply Outlet */
      '    <rect x="1084" y="186" width="100" height="106" rx="4" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <text x="1134" y="176" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">洁净新风</text>',
      '    <line data-bind="mau-flow-2" class="scada-flow-line" x1="1092" y1="224" x2="1174" y2="224" stroke="var(--sc-cyan)" stroke-width="2.4" marker-end="url(#hpArrCyan)"/>',
      '    <line data-bind="mau-flow-3" class="scada-flow-line" x1="1092" y1="256" x2="1174" y2="256" stroke="var(--sc-cyan)" stroke-width="2.4" marker-end="url(#hpArrCyan)"/>',
      "  </g>",

      /* Sec 01: OA Damper (Clickable) */
      '  <g class="scada-ctrl-hit" data-role="oa_damper_cmd" role="button" tabindex="0" pointer-events="all">',
      '    <rect class="scada-ctrl-box" x="164" y="160" width="90" height="164" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      '    <g data-bind="mau-damper-blades" stroke="var(--sc-green)" stroke-width="3" stroke-linecap="round">',
      '      <line x1="184" y1="186" x2="234" y2="186"/>',
      '      <line x1="184" y1="214" x2="234" y2="214"/>',
      '      <line x1="184" y1="242" x2="234" y2="242"/>',
      '      <line x1="184" y1="270" x2="234" y2="270"/>',
      "    </g>",
      '    <text data-bind="mau-damper-txt" x="209" y="308" text-anchor="middle" fill="var(--sc-green)" font-size="11.5" font-weight="700">全开 OPEN</text>',
      "  </g>",

      /* Sec 02: 3-Stage Filters */
      '  <g id="mau-filters">',
      '    <rect x="298" y="148" width="60" height="192" rx="5" fill="var(--sc-card-svg)" stroke="var(--sc-border-strong)" stroke-width="1.3"/>',
      '    <text x="328" y="168" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5" font-weight="700">F1 初效</text>',
      '    <path d="M312 180 L344 196 L312 212 L344 228 L312 244 L344 260" fill="none" stroke="var(--sc-cyan)" stroke-width="1.8"/>',
      '    <text data-bind="mau-f1-dp" class="scada-num" x="328" y="294" text-anchor="middle" fill="var(--sc-cyan)" font-size="12.5" font-weight="700">65 Pa</text>',
      '    <rect x="308" y="308" width="40" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-f1-bar" x="308" y="308" width="12" height="6" rx="3" fill="var(--sc-cyan)"/>',

      '    <rect x="368" y="148" width="60" height="192" rx="5" fill="var(--sc-card-svg)" stroke="var(--sc-border-strong)" stroke-width="1.3"/>',
      '    <text x="398" y="168" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5" font-weight="700">F2 中效</text>',
      '    <path d="M382 180 L414 192 L382 204 L414 216 L382 228 L414 240 L382 252 L414 264" fill="none" stroke="var(--sc-green)" stroke-width="1.8"/>',
      '    <text data-bind="mau-f2-dp" class="scada-num" x="398" y="294" text-anchor="middle" fill="var(--sc-green)" font-size="12.5" font-weight="700">132 Pa</text>',
      '    <rect x="378" y="308" width="40" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-f2-bar" x="378" y="308" width="18" height="6" rx="3" fill="var(--sc-green)"/>',

      '    <rect x="438" y="148" width="62" height="192" rx="5" fill="var(--sc-card-svg)" stroke="var(--sc-border-strong)" stroke-width="1.3"/>',
      '    <text x="469" y="168" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5" font-weight="700">F3 亚高效</text>',
      '    <path d="M452 180 L486 190 L452 200 L486 210 L452 220 L486 230 L452 240 L486 250 L452 260" fill="none" stroke="var(--sc-amber)" stroke-width="1.8"/>',
      '    <text data-bind="mau-f3-dp" class="scada-num" x="469" y="294" text-anchor="middle" fill="var(--sc-amber)" font-size="12.5" font-weight="700">215 Pa</text>',
      '    <rect x="449" y="308" width="40" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-f3-bar" x="449" y="308" width="24" height="6" rx="3" fill="var(--sc-amber)"/>',
      "  </g>",

      /* Sec 03: Precool / Reheat / Humidifier */
      '  <g id="mau-coils">',
      '    <rect x="534" y="148" width="84" height="156" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      '    <text x="576" y="168" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">预冷盘管</text>',
      '    <path d="M550 186 H602 M550 206 H602 M550 226 H602 M550 246 H602" stroke="var(--sc-cyan)" stroke-width="2.6" stroke-linecap="round"/>',
      '    <text data-bind="mau-precool-fb" class="scada-num" x="576" y="276" text-anchor="middle" fill="var(--sc-cyan)" font-size="13.5" font-weight="700">58.0%</text>',
      '    <rect x="546" y="286" width="60" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-precool-bar" x="546" y="286" width="35" height="6" rx="3" fill="var(--sc-cyan)"/>',

      '    <rect x="628" y="148" width="84" height="156" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-amber)" stroke-width="1.5"/>',
      '    <text x="670" y="168" text-anchor="middle" fill="var(--sc-amber)" font-size="11" font-weight="700">再热盘管</text>',
      '    <path d="M644 186 H696 M644 206 H696 M644 226 H696 M644 246 H696" stroke="var(--sc-amber)" stroke-width="2.6" stroke-linecap="round"/>',
      '    <text data-bind="mau-reheat-fb" class="scada-num" x="670" y="276" text-anchor="middle" fill="var(--sc-amber)" font-size="13.5" font-weight="700">22.0%</text>',
      '    <rect x="640" y="286" width="60" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-reheat-bar" x="640" y="286" width="14" height="6" rx="3" fill="var(--sc-amber)"/>',

      '    <rect x="722" y="148" width="80" height="156" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="1.5"/>',
      '    <text x="762" y="168" text-anchor="middle" fill="var(--sc-green)" font-size="11" font-weight="700">蒸汽加湿</text>',
      '    <line data-bind="mau-hum-spray" class="scada-flow-line" x1="762" y1="184" x2="762" y2="250" stroke="var(--sc-green)" stroke-width="3"/>',
      '    <text data-bind="mau-hum-fb" class="scada-num" x="762" y="276" text-anchor="middle" fill="var(--sc-green)" font-size="13.5" font-weight="700">15.0%</text>',
      '    <rect x="734" y="286" width="56" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-hum-bar" x="734" y="286" width="10" height="6" rx="3" fill="var(--sc-green)"/>',

      /* Dew Point Pill */
      '    <rect x="556" y="316" width="220" height="32" rx="16" fill="var(--sc-panel-2)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text x="666" y="336" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">表冷露点温度 <tspan data-bind="mau-dew-pill" class="scada-num" fill="var(--sc-cyan)">13.2 ℃</tspan></text>',
      "  </g>",

      /* Sec 04: Supply Fan */
      '  <g id="mau-fan">',
      '    <rect data-bind="mau-rem-bg" x="892" y="134" width="88" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="mau-rem-txt" x="936" y="149" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">远程 REMOTE</text>',
      '    <g class="scada-ctrl-hit" data-role="fan_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="mau-fan-ring" cx="936" cy="222" r="48" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.8"/>',
      svgImpeller(936, 222, 36, "mau-fan-impeller", "var(--sc-cyan)"),
      '      <text data-bind="mau-fan-txt" x="936" y="288" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">送风机 · 运行</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" data-role="fan_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="854" y="300" width="164" height="44" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      '      <text x="866" y="317" fill="var(--sc-text-sub)" font-size="10.5" font-weight="600">变频器 VFD</text>',
      '      <text data-bind="mau-freq-fb" class="scada-num" x="1008" y="318" text-anchor="end" fill="var(--sc-cyan)" font-size="14" font-weight="700">44.0 Hz</text>',
      '      <text x="866" y="336" fill="var(--sc-text-dim)" font-size="10">频率设定 SP</text>',
      '      <text data-bind="mau-freq-sp" class="scada-num" x="1008" y="336" text-anchor="end" fill="var(--sc-text-sub)" font-size="11" font-weight="600">44.0 Hz</text>',
      "    </g>",
      "  </g>",

      /* Bottom Row */
      '  <g id="mau-bottom">',
      '    <rect x="16" y="434" width="268" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="30" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">送风温度 / 湿度 SUPPLY</text>',
      '    <text data-bind="mau-sup-temp" class="scada-num" x="30" y="490" fill="var(--sc-cyan)" font-size="25" font-weight="700">20.4 ℃</text>',
      '    <text data-bind="mau-sup-rh" class="scada-num" x="270" y="490" text-anchor="end" fill="var(--sc-green)" font-size="20" font-weight="700">46.5 %</text>',
      '    <path data-bind="mau-sp-sup-area" d="" fill="url(#hpSparkCyan)"/>',
      '    <path data-bind="mau-sp-sup-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="2"/>',

      '    <rect x="296" y="434" width="248" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="310" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">露点温度 DEW POINT</text>',
      '    <text data-bind="mau-dew-big" class="scada-num" x="310" y="490" fill="var(--sc-green)" font-size="25" font-weight="700">13.2 ℃</text>',
      '    <text x="530" y="456" text-anchor="end" fill="var(--sc-text-dim)" font-size="10.5">近1h趋势</text>',
      '    <path data-bind="mau-sp-dew-area" d="" fill="url(#hpSparkGreen)"/>',
      '    <path data-bind="mau-sp-dew-line" d="" fill="none" stroke="var(--sc-green)" stroke-width="2"/>',

      svgCtrlCard({ x: 556, y: 434, w: 148, h: 112, role: "dew_temp_sp", title: "露点设定 SP", valBind: "mau-card-dewsp", valText: "13.0 ℃", valColor: "var(--sc-green)", pillText: "⚙ 设置露点" }),
      svgCtrlCard({ x: 716, y: 434, w: 148, h: 112, role: "supply_temp_sp", title: "送风温度 SP", valBind: "mau-card-supsp", valText: "20.5 ℃", valColor: "var(--sc-cyan)", pillText: "⚙ 设置温度" }),
      svgCtrlCard({ x: 876, y: 434, w: 148, h: 112, role: "fan_freq_sp", title: "风机频率 SP", valBind: "mau-card-fsp", valText: "44.0 Hz", valColor: "var(--sc-cyan)", pillText: "⚙ 设置频率" }),
      svgCtrlCard({ x: 1036, y: 434, w: 148, h: 112, role: "mode_auto", title: "控制模式 MODE", valBind: "mau-card-mode", bgBind: "mau-card-mode-bg", valText: "自动 PID", fontSize: 18, pillText: "⚙ 切换模式" }),
      "  </g>",
      "</svg>"
    ].join("\n");
  }

  function updMau(svg, data) {
    var pts = data.points || {};
    var sparks = data.sparklines || {};
    var run = numVal(pts, "fan_run", 0) >= 0.5;
    var fault = numVal(pts, "fan_fault", 0) >= 0.5;
    var remote = numVal(pts, "fan_remote", 1) >= 0.5;
    var isAuto = numVal(pts, "mode_auto", 1) >= 0.5;
    var oaOpen = numVal(pts, "oa_damper_fb", 1) >= 0.5;

    updateHeader(svg, data, "新风机组 MAU", run, fault, isAuto ? "● 自动露点联控" : "✋ 手动覆写 MANUAL", !isAuto);

    setText(svg, "mau-oa-t", fmtVal(pts.outdoor_temp, "--") + " ℃");
    setText(svg, "mau-oa-rh", fmtVal(pts.outdoor_rh, "--") + " %");

    setAttr(svg, "mau-damper-blades", "stroke", oaOpen ? "var(--sc-green)" : "var(--sc-amber)");
    setText(svg, "mau-damper-txt", oaOpen ? "全开 OPEN" : "关闭 CLOSED");
    setAttr(svg, "mau-damper-txt", "fill", oaOpen ? "var(--sc-green)" : "var(--sc-amber)");

    var f1 = numVal(pts, "f1_dp", 0);
    var f2 = numVal(pts, "f2_dp", 0);
    var f3 = numVal(pts, "f3_dp", 0);
    setText(svg, "mau-f1-dp", fmtVal(pts.f1_dp, "--") + " Pa");
    setAttr(svg, "mau-f1-bar", "width", (Math.max(0, Math.min(1, f1 / 300)) * 40).toFixed(1));
    setText(svg, "mau-f2-dp", fmtVal(pts.f2_dp, "--") + " Pa");
    setAttr(svg, "mau-f2-bar", "width", (Math.max(0, Math.min(1, f2 / 400)) * 40).toFixed(1));
    setText(svg, "mau-f3-dp", fmtVal(pts.f3_dp, "--") + " Pa");
    setAttr(svg, "mau-f3-bar", "width", (Math.max(0, Math.min(1, f3 / 500)) * 40).toFixed(1));

    var pc = Math.max(0, Math.min(100, numVal(pts, "precool_fb", 0)));
    var rh = Math.max(0, Math.min(100, numVal(pts, "reheat_fb", 0)));
    var hm = Math.max(0, Math.min(100, numVal(pts, "hum_fb", 0)));
    setText(svg, "mau-precool-fb", fmtVal(pts.precool_fb, "--") + "%");
    setAttr(svg, "mau-precool-bar", "width", ((pc / 100) * 60).toFixed(1));
    setText(svg, "mau-reheat-fb", fmtVal(pts.reheat_fb, "--") + "%");
    setAttr(svg, "mau-reheat-bar", "width", ((rh / 100) * 60).toFixed(1));
    setText(svg, "mau-hum-fb", fmtVal(pts.hum_fb, "--") + "%");
    setAttr(svg, "mau-hum-bar", "width", ((hm / 100) * 56).toFixed(1));
    setAttr(svg, "mau-hum-spray", "data-active", hm > 2 ? "1" : "0");

    var fColor = fault ? "var(--sc-red)" : run ? "var(--sc-green)" : "var(--sc-slate)";
    setAttr(svg, "mau-fan-ring", "stroke", fColor);
    setAttr(svg, "mau-fan-impeller", "data-running", run && !fault ? "1" : "0");
    setAttr(svg, "mau-fan-txt", "fill", fColor);
    setText(svg, "mau-fan-txt", fault ? "送风机 · 故障" : run ? "送风机 · 运行" : "送风机 · 停机");

    setText(svg, "mau-rem-txt", remote ? "远程 REMOTE" : "本地 LOCAL");
    setAttr(svg, "mau-rem-txt", "fill", remote ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "mau-rem-bg", "fill", remote ? "var(--sc-cyan-soft)" : "var(--sc-amber-soft)");
    setAttr(svg, "mau-rem-bg", "stroke", remote ? "var(--sc-cyan)" : "var(--sc-amber)");

    setAttr(svg, "mau-flow-1", "data-active", run && oaOpen ? "1" : "0");
    setAttr(svg, "mau-flow-2", "data-active", run ? "1" : "0");
    setAttr(svg, "mau-flow-3", "data-active", run ? "1" : "0");

    setText(svg, "mau-dew-pill", fmtVal(pts.dew_temp, "--") + " ℃");
    setText(svg, "mau-dew-big", fmtVal(pts.dew_temp, "--") + " ℃");
    setText(svg, "mau-sup-temp", fmtVal(pts.supply_temp, "--") + " ℃");
    setText(svg, "mau-sup-rh", fmtVal(pts.supply_rh, "--") + " %");
    setText(svg, "mau-freq-fb", fmtVal(pts.fan_freq_fb, "--") + " Hz");
    setText(svg, "mau-freq-sp", fmtVal(pts.fan_freq_sp, "--") + " Hz");

    setText(svg, "mau-card-dewsp", fmtVal(pts.dew_temp_sp, "--") + " ℃");
    setText(svg, "mau-card-supsp", fmtVal(pts.supply_temp_sp, "--") + " ℃");
    setText(svg, "mau-card-fsp", fmtVal(pts.fan_freq_sp, "--") + " Hz");
    setText(svg, "mau-card-mode", isAuto ? "自动 PID" : "✋ 手动");
    setAttr(svg, "mau-card-mode", "fill", isAuto ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "mau-card-mode-bg", "stroke", isAuto ? "var(--sc-cyan)" : "var(--sc-amber)");

    setSpark(svg, "mau-sp-sup", sparks.supply_temp, 30, 502, 240, 32);
    setSpark(svg, "mau-sp-dew", sparks.dew_temp, 310, 502, 220, 32);
  }

  /* ========================================================================
   * 3. EXHAUST_SCRUBBER (排风机与废气洗涤塔)
   * Roles: fan_run, fan_fault, fan_remote, fan_freq_fb, duct_press,
   *        tower_dp, circ_pump_run, sump_lvl, ph_val, voc_val
   * Ctrl : fan_cmd, fan_freq_sp, duct_press_sp, circ_pump_cmd, dosing_cmd, lead_lag_mode
   * ====================================================================== */
  function tplExhaustScrubber() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="exhaust_scrubber" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="排风机与废气洗涤塔工艺流程图">',
      svgDefs(),
      svgHeader("A-EXH-01", "工艺排风机与湿式废气洗涤塔 · 负压与喷淋联控"),

      /* Left Exhaust Duct + Static Pressure */
      '  <g id="exh-duct">',
      '    <rect x="20" y="218" width="236" height="68" rx="4" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.6"/>',
      '    <text x="138" y="206" text-anchor="middle" fill="var(--sc-amber)" font-size="11.5" font-weight="700">工艺废气收集总管 EXHAUST</text>',
      '    <line data-bind="exh-flow-in" class="scada-flow-line" x1="30" y1="252" x2="246" y2="252" stroke="var(--sc-amber)" stroke-width="2.8" marker-end="url(#hpArrAmber)"/>',
      '    <g class="scada-ctrl-hit" data-role="duct_press_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="40" y="100" width="192" height="82" rx="7" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.4"/>',
      '      <text x="54" y="122" fill="var(--sc-text-sub)" font-size="11" font-weight="700">风管负压 STATIC PRESS</text>',
      '      <text data-bind="exh-duct-p" class="scada-num" x="54" y="152" fill="var(--sc-cyan)" font-size="22" font-weight="700">-185.0 Pa</text>',
      '      <text x="54" y="172" fill="var(--sc-text-dim)" font-size="10.5">设定 SP <tspan data-bind="exh-duct-psp" fill="var(--sc-text-sub)">-180.0 Pa</tspan></text>',
      "    </g>",
      "  </g>",

      /* Center: 2.5D Wet Scrubber Tower */
      '  <g id="exh-tower">',
      '    <polygon points="274,104 302,84 532,84 504,104" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <polygon points="504,104 532,84 532,374 504,394" fill="var(--sc-duct-side)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <rect x="274" y="104" width="230" height="290" rx="6" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.8"/>',
      '    <text x="389" y="97" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">湿式洗涤塔 SCRUBBER TOWER</text>',

      /* Spray Header & Animated Spray */
      '    <line x1="296" y1="142" x2="482" y2="142" stroke="var(--sc-cyan)" stroke-width="4" stroke-linecap="round"/>',
      '    <line data-bind="exh-spray-1" class="scada-flow-line" x1="322" y1="146" x2="322" y2="210" stroke="var(--sc-cyan)" stroke-width="2.4"/>',
      '    <line data-bind="exh-spray-2" class="scada-flow-line" x1="366" y1="146" x2="366" y2="210" stroke="var(--sc-cyan)" stroke-width="2.4"/>',
      '    <line data-bind="exh-spray-3" class="scada-flow-line" x1="412" y1="146" x2="412" y2="210" stroke="var(--sc-cyan)" stroke-width="2.4"/>',
      '    <line data-bind="exh-spray-4" class="scada-flow-line" x1="456" y1="146" x2="456" y2="210" stroke="var(--sc-cyan)" stroke-width="2.4"/>',

      /* Packing Media Layer */
      '    <rect x="292" y="212" width="194" height="66" rx="4" fill="var(--sc-panel-2)" stroke="var(--sc-border-strong)" stroke-width="1.3"/>',
      '    <path d="M298 220 L330 270 M326 220 L358 270 M354 220 L386 270 M382 220 L414 270 M410 220 L442 270 M438 220 L470 270 M330 220 L298 270 M358 220 L326 270 M386 220 L354 270 M414 220 L382 270 M442 220 L410 270 M470 220 L438 270" stroke="var(--sc-border-strong)" stroke-width="1.1" opacity="0.7"/>',
      '    <rect x="332" y="232" width="114" height="24" rx="12" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.1"/>',
      '    <text x="389" y="248" text-anchor="middle" fill="var(--sc-text)" font-size="11" font-weight="700">塔压差 <tspan data-bind="exh-tower-dp" fill="var(--sc-cyan)">320 Pa</tspan></text>',

      /* Sump Dynamic Water Level */
      '    <rect x="284" y="294" width="210" height="90" rx="4" fill="var(--sc-panel-2)" stroke="var(--sc-border)" stroke-width="1.1"/>',
      '    <rect data-bind="exh-sump-rect" x="286" y="320" width="206" height="62" rx="3" fill="url(#hpWaterFill)"/>',
      '    <text x="389" y="346" text-anchor="middle" fill="#FFFFFF" font-size="12" font-weight="700">循环液位 <tspan data-bind="exh-sump-lvl">72.0%</tspan></text>',
      '    <text x="389" y="368" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="600">pH <tspan data-bind="exh-ph-in">7.40</tspan></text>',
      "  </g>",

      /* Circulation Pump + Pipe Loop */
      '  <g id="exh-circ-pump">',
      '    <polyline data-bind="exh-circ-pipe" class="scada-flow-line" points="504,352 612,352 612,142 504,142" fill="none" stroke="var(--sc-cyan)" stroke-width="3" marker-end="url(#hpArrCyan)"/>',
      '    <g class="scada-ctrl-hit" data-role="circ_pump_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="exh-pump-ring" cx="612" cy="272" r="34" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.5"/>',
      svgImpeller(612, 272, 24, "exh-pump-impeller", "var(--sc-green)"),
      '      <text data-bind="exh-pump-txt" x="612" y="322" text-anchor="middle" fill="var(--sc-green)" font-size="11.5" font-weight="700">喷淋循环泵 · 运行</text>',
      "    </g>",
      "  </g>",

      /* Top Outlet Pipe to Exhaust Fan */
      '  <g id="exh-fan">',
      '    <polyline data-bind="exh-flow-out1" class="scada-flow-line" points="416,84 416,74 824,74 824,186" fill="none" stroke="var(--sc-green)" stroke-width="2.8" marker-end="url(#hpArrGreen)"/>',
      '    <rect data-bind="exh-rem-bg" x="780" y="102" width="88" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="exh-rem-txt" x="824" y="117" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">远程 REMOTE</text>',
      '    <g class="scada-ctrl-hit" data-role="fan_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="exh-fan-ring" cx="824" cy="236" r="50" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.8"/>',
      svgImpeller(824, 236, 38, "exh-fan-impeller", "var(--sc-cyan)"),
      '      <text data-bind="exh-fan-txt" x="824" y="304" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">变频排风机 · 运行</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" data-role="fan_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="742" y="316" width="164" height="44" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      '      <text x="754" y="333" fill="var(--sc-text-sub)" font-size="10.5" font-weight="600">排风变频 VFD</text>',
      '      <text data-bind="exh-freq-fb" class="scada-num" x="896" y="334" text-anchor="end" fill="var(--sc-cyan)" font-size="14" font-weight="700">41.0 Hz</text>',
      '      <text x="754" y="352" fill="var(--sc-text-dim)" font-size="10">频率设定 SP</text>',
      '      <text data-bind="exh-freq-sp" class="scada-num" x="896" y="352" text-anchor="end" fill="var(--sc-text-sub)" font-size="11" font-weight="600">41.0 Hz</text>',
      "    </g>",

      /* Clean Discharge Stack */
      '    <rect x="976" y="128" width="196" height="230" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.3"/>',
      '    <text x="1074" y="154" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">达标排放监测 STACK</text>',
      '    <line data-bind="exh-flow-out2" class="scada-flow-line" x1="876" y1="236" x2="972" y2="236" stroke="var(--sc-green)" stroke-width="2.8" marker-end="url(#hpArrGreen)"/>',
      '    <text x="994" y="190" fill="var(--sc-text-sub)" font-size="11">排放 VOC 浓度</text>',
      '    <text data-bind="exh-voc-big" class="scada-num" x="994" y="224" fill="var(--sc-green)" font-size="24" font-weight="700">18.5</text>',
      '    <text x="1074" y="222" fill="var(--sc-text-sub)" font-size="12">mg/m³</text>',
      '    <line x1="994" y1="242" x2="1154" y2="242" stroke="var(--sc-border)" stroke-width="1"/>',
      '    <text x="994" y="268" fill="var(--sc-text-sub)" font-size="11">循环液酸碱度 pH</text>',
      '    <text data-bind="exh-ph-big" class="scada-num" x="994" y="302" fill="var(--sc-cyan)" font-size="24" font-weight="700">7.40</text>',
      '    <text x="1074" y="300" fill="var(--sc-text-sub)" font-size="12">pH</text>',
      '    <text x="994" y="338" fill="var(--sc-text-dim)" font-size="10.5">环保达标阈值 VOC &lt; 60</text>',
      "  </g>",

      /* Bottom Row */
      '  <g id="exh-bottom">',
      '    <rect x="16" y="434" width="268" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="30" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">风管负压趋势 DUCT PRESS</text>',
      '    <text data-bind="exh-duct-p2" class="scada-num" x="30" y="490" fill="var(--sc-cyan)" font-size="24" font-weight="700">-185.0 Pa</text>',
      '    <path data-bind="exh-sp-dp-area" d="" fill="url(#hpSparkCyan)"/>',
      '    <path data-bind="exh-sp-dp-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="2"/>',

      '    <rect x="296" y="434" width="248" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="310" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">VOC 排放趋势 VOC</text>',
      '    <text data-bind="exh-voc-2" class="scada-num" x="310" y="490" fill="var(--sc-green)" font-size="24" font-weight="700">18.5 mg/m³</text>',
      '    <path data-bind="exh-sp-voc-area" d="" fill="url(#hpSparkGreen)"/>',
      '    <path data-bind="exh-sp-voc-line" d="" fill="none" stroke="var(--sc-green)" stroke-width="2"/>',

      svgCtrlCard({ x: 556, y: 434, w: 148, h: 112, role: "duct_press_sp", title: "风管负压 SP", valBind: "exh-card-psp", valText: "-180.0 Pa", fontSize: 18, pillText: "⚙ 设置负压" }),
      svgCtrlCard({ x: 716, y: 434, w: 148, h: 112, role: "circ_pump_cmd", title: "喷淋循环泵", valBind: "exh-card-pump", valText: "运行中", valColor: "var(--sc-green)", fontSize: 18, pillText: "⚙ 启停控制" }),
      svgCtrlCard({ x: 876, y: 434, w: 148, h: 112, role: "dosing_cmd", title: "加药泵控制", valBind: "exh-card-dose", valText: "待机", valColor: "var(--sc-amber)", fontSize: 18, pillText: "⚙ 启停控制" }),
      svgCtrlCard({ x: 1036, y: 434, w: 148, h: 112, role: "lead_lag_mode", title: "主备轮换 MODE", valBind: "exh-card-ll", bgBind: "exh-card-ll-bg", valText: "自动轮换", fontSize: 18, pillText: "⚙ 切换模式" }),
      "  </g>",
      "</svg>"
    ].join("\n");
  }

  function updExhaustScrubber(svg, data) {
    var pts = data.points || {};
    var sparks = data.sparklines || {};
    var fanRun = numVal(pts, "fan_run", 0) >= 0.5;
    var fanFault = numVal(pts, "fan_fault", 0) >= 0.5;
    var remote = numVal(pts, "fan_remote", 1) >= 0.5;
    var pumpRun = numVal(pts, "circ_pump_run", 0) >= 0.5;
    var dosingOn = numVal(pts, "dosing_cmd", 0) >= 0.5;
    var leadLag = numVal(pts, "lead_lag_mode", 1) >= 0.5;

    updateHeader(svg, data, "排风机与废气洗涤塔", fanRun, fanFault, leadLag ? "● 自动主备轮换" : "● 固定主泵运行", false);

    var fCol = fanFault ? "var(--sc-red)" : fanRun ? "var(--sc-green)" : "var(--sc-slate)";
    setAttr(svg, "exh-fan-ring", "stroke", fCol);
    setAttr(svg, "exh-fan-impeller", "data-running", fanRun && !fanFault ? "1" : "0");
    setAttr(svg, "exh-fan-txt", "fill", fCol);
    setText(svg, "exh-fan-txt", fanFault ? "排风机 · 故障" : fanRun ? "变频排风机 · 运行" : "变频排风机 · 停机");

    setText(svg, "exh-rem-txt", remote ? "远程 REMOTE" : "本地 LOCAL");
    setAttr(svg, "exh-rem-txt", "fill", remote ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "exh-rem-bg", "fill", remote ? "var(--sc-cyan-soft)" : "var(--sc-amber-soft)");
    setAttr(svg, "exh-rem-bg", "stroke", remote ? "var(--sc-cyan)" : "var(--sc-amber)");

    var pCol = pumpRun ? "var(--sc-green)" : "var(--sc-slate)";
    setAttr(svg, "exh-pump-ring", "stroke", pCol);
    setAttr(svg, "exh-pump-impeller", "data-running", pumpRun ? "1" : "0");
    setAttr(svg, "exh-pump-txt", "fill", pCol);
    setText(svg, "exh-pump-txt", pumpRun ? "喷淋循环泵 · 运行" : "喷淋循环泵 · 停机");

    setAttr(svg, "exh-circ-pipe", "data-active", pumpRun ? "1" : "0");
    for (var i = 1; i <= 4; i++) {
      setAttr(svg, "exh-spray-" + i, "data-active", pumpRun ? "1" : "0");
    }
    setAttr(svg, "exh-flow-in", "data-active", fanRun ? "1" : "0");
    setAttr(svg, "exh-flow-out1", "data-active", fanRun ? "1" : "0");
    setAttr(svg, "exh-flow-out2", "data-active", fanRun ? "1" : "0");

    var lvl = Math.max(0, Math.min(100, numVal(pts, "sump_lvl", 0)));
    var lh = (lvl / 100) * 86;
    setAttr(svg, "exh-sump-rect", "y", (382 - lh).toFixed(1));
    setAttr(svg, "exh-sump-rect", "height", lh.toFixed(1));
    setText(svg, "exh-sump-lvl", fmtVal(pts.sump_lvl, "--") + "%");

    var voc = numVal(pts, "voc_val", 0);
    var vocCol = voc >= 60 ? "var(--sc-red)" : voc >= 40 ? "var(--sc-amber)" : "var(--sc-green)";
    setText(svg, "exh-voc-big", fmtVal(pts.voc_val, "--"));
    setAttr(svg, "exh-voc-big", "fill", vocCol);
    setText(svg, "exh-voc-2", fmtVal(pts.voc_val, "--") + " mg/m³");
    setAttr(svg, "exh-voc-2", "fill", vocCol);

    setText(svg, "exh-ph-in", fmtVal(pts.ph_val, "--"));
    setText(svg, "exh-ph-big", fmtVal(pts.ph_val, "--"));
    setText(svg, "exh-tower-dp", fmtVal(pts.tower_dp, "--") + " Pa");
    setText(svg, "exh-duct-p", fmtVal(pts.duct_press, "--") + " Pa");
    setText(svg, "exh-duct-p2", fmtVal(pts.duct_press, "--") + " Pa");
    setText(svg, "exh-duct-psp", fmtVal(pts.duct_press_sp, "--") + " Pa");
    setText(svg, "exh-freq-fb", fmtVal(pts.fan_freq_fb, "--") + " Hz");
    setText(svg, "exh-freq-sp", fmtVal(pts.fan_freq_sp, "--") + " Hz");

    setText(svg, "exh-card-psp", fmtVal(pts.duct_press_sp, "--") + " Pa");
    setText(svg, "exh-card-pump", pumpRun ? "运行中" : "已停机");
    setAttr(svg, "exh-card-pump", "fill", pCol);
    setText(svg, "exh-card-dose", dosingOn ? "加药中" : "待机");
    setAttr(svg, "exh-card-dose", "fill", dosingOn ? "var(--sc-green)" : "var(--sc-slate)");
    setText(svg, "exh-card-ll", leadLag ? "自动轮换" : "手动固定");
    setAttr(svg, "exh-card-ll", "fill", leadLag ? "var(--sc-cyan)" : "var(--sc-amber)");

    setSpark(svg, "exh-sp-dp", sparks.duct_press, 30, 502, 240, 32);
    setSpark(svg, "exh-sp-voc", sparks.voc_val, 310, 502, 220, 32);
  }

  /* ========================================================================
   * 4. CHILLER (冰机 / 离心式冷水机组)
   * Roles: run, fault, remote, load_pct, power_kw, chw_supply_t, chw_return_t,
   *        cw_supply_t, cw_return_t, chw_flow_sw, cw_flow_sw, evap_press, cond_press, cop
   * Ctrl : start_stop_cmd, chw_temp_sp, demand_limit_sp, group_mode
   * ====================================================================== */
  function tplChiller() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="chiller" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="冷水机组工艺流程图">',
      svgDefs(),
      svgHeader("A-CH-101", "离心式冷水机组 · 蒸发器 / 压缩机 / 冷凝器联控"),

      /* Refrigerant Piping (Background) */
      '  <g id="ch-ref-pipes">',
      '    <polyline data-bind="ch-ref-1" class="scada-flow-line" points="280,248 280,152 466,152" fill="none" stroke="var(--sc-cyan)" stroke-width="3" marker-end="url(#hpArrCyan)"/>',
      '    <polyline data-bind="ch-ref-2" class="scada-flow-line" points="734,152 920,152 920,248" fill="none" stroke="var(--sc-amber)" stroke-width="3" marker-end="url(#hpArrAmber)"/>',
      '    <line data-bind="ch-ref-3" class="scada-flow-line" x1="744" y1="336" x2="456" y2="336" stroke="var(--sc-cyan)" stroke-width="2.6" marker-end="url(#hpArrCyan)"/>',
      '    <polygon points="588,324 612,336 588,348 612,324 588,336 612,348" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.6"/>',
      '    <text x="600" y="366" text-anchor="middle" fill="var(--sc-text-dim)" font-size="10.5">电子膨胀阀 EXV</text>',
      "  </g>",

      /* Top-Center: Compressor Unit (Clickable start_stop_cmd) */
      '  <g id="ch-compressor">',
      '    <rect data-bind="ch-rem-bg" x="556" y="76" width="88" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="ch-rem-txt" x="600" y="91" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">远程 REMOTE</text>',
      '    <g class="scada-ctrl-hit" data-role="start_stop_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <polygon points="466,118 488,104 756,104 734,118" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      '      <rect class="scada-ctrl-box" data-bind="ch-comp-box" x="466" y="118" width="268" height="128" rx="8" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.2"/>',
      '      <circle data-bind="ch-comp-ring" cx="526" cy="182" r="38" fill="var(--sc-panel)" stroke="var(--sc-green)" stroke-width="2.4"/>',
      svgImpeller(526, 182, 28, "ch-comp-impeller", "var(--sc-cyan)"),
      '      <text x="580" y="142" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">离心压缩机 COMPRESSOR</text>',
      '      <text x="580" y="168" fill="var(--sc-text-dim)" font-size="10.5">负载率</text>',
      '      <text data-bind="ch-load-pct" class="scada-num" x="720" y="169" text-anchor="end" fill="var(--sc-cyan)" font-size="16" font-weight="700">68.0%</text>',
      '      <rect x="580" y="177" width="140" height="8" rx="4" fill="var(--sc-panel-2)"/>',
      '      <rect data-bind="ch-load-bar" x="580" y="177" width="95" height="8" rx="4" fill="var(--sc-cyan)"/>',
      '      <text x="580" y="206" fill="var(--sc-text-dim)" font-size="10.5">实时功率</text>',
      '      <text data-bind="ch-pwr-in" class="scada-num" x="720" y="206" text-anchor="end" fill="var(--sc-text)" font-size="13.5" font-weight="700">185.0 kW</text>',
      '      <text x="580" y="228" fill="var(--sc-text-dim)" font-size="10.5">能效比 COP</text>',
      '      <text data-bind="ch-cop-in" class="scada-num" x="720" y="228" text-anchor="end" fill="var(--sc-green)" font-size="14" font-weight="700">5.40</text>',
      "    </g>",
      "  </g>",

      /* Left: Evaporator (Chilled Water) */
      '  <g id="ch-evap">',
      '    <rect x="134" y="252" width="318" height="148" rx="16" fill="var(--sc-duct-front)" stroke="var(--sc-cyan)" stroke-width="2"/>',
      '    <text x="293" y="276" text-anchor="middle" fill="var(--sc-cyan)" font-size="12" font-weight="700">蒸发器 EVAPORATOR · 冷冻水侧</text>',
      '    <line x1="158" y1="296" x2="428" y2="296" stroke="var(--sc-cyan)" stroke-width="2" opacity="0.5"/>',
      '    <line x1="158" y1="312" x2="428" y2="312" stroke="var(--sc-cyan)" stroke-width="2" opacity="0.5"/>',
      '    <text x="158" y="344" fill="var(--sc-text-sub)" font-size="11">蒸发压力</text>',
      '    <text data-bind="ch-evap-p" class="scada-num" x="266" y="344" fill="var(--sc-text)" font-size="14" font-weight="700">0.36 MPa</text>',
      '    <circle data-bind="ch-chw-sw-dot" cx="164" cy="374" r="5" fill="var(--sc-green)"/>',
      '    <text data-bind="ch-chw-sw-txt" x="176" y="378" fill="var(--sc-green)" font-size="11.5" font-weight="700">冷冻水流开关: 正常</text>',
      /* CHW Pipes Left */
      '    <line data-bind="ch-chw-sup-flow" class="scada-flow-line" x1="134" y1="302" x2="24" y2="302" stroke="var(--sc-cyan)" stroke-width="3.2" marker-end="url(#hpArrCyan)"/>',
      '    <text x="26" y="292" fill="var(--sc-cyan)" font-size="11" font-weight="700">冷冻出水 <tspan data-bind="ch-chw-st" class="scada-num">7.2 ℃</tspan></text>',
      '    <line data-bind="ch-chw-ret-flow" class="scada-flow-line" x1="24" y1="358" x2="130" y2="358" stroke="var(--sc-cyan)" stroke-width="2.6" marker-end="url(#hpArrCyan)"/>',
      '    <text x="26" y="348" fill="var(--sc-text-sub)" font-size="11" font-weight="700">冷冻回水 <tspan data-bind="ch-chw-rt" class="scada-num">12.1 ℃</tspan></text>',
      "  </g>",

      /* Right: Condenser (Cooling Water) */
      '  <g id="ch-cond">',
      '    <rect x="748" y="252" width="318" height="148" rx="16" fill="var(--sc-duct-front)" stroke="var(--sc-amber)" stroke-width="2"/>',
      '    <text x="907" y="276" text-anchor="middle" fill="var(--sc-amber)" font-size="12" font-weight="700">冷凝器 CONDENSER · 冷却水侧</text>',
      '    <line x1="772" y1="296" x2="1042" y2="296" stroke="var(--sc-amber)" stroke-width="2" opacity="0.5"/>',
      '    <line x1="772" y1="312" x2="1042" y2="312" stroke="var(--sc-amber)" stroke-width="2" opacity="0.5"/>',
      '    <text x="772" y="344" fill="var(--sc-text-sub)" font-size="11">冷凝压力</text>',
      '    <text data-bind="ch-cond-p" class="scada-num" x="880" y="344" fill="var(--sc-text)" font-size="14" font-weight="700">0.92 MPa</text>',
      '    <circle data-bind="ch-cw-sw-dot" cx="778" cy="374" r="5" fill="var(--sc-green)"/>',
      '    <text data-bind="ch-cw-sw-txt" x="790" y="378" fill="var(--sc-green)" font-size="11.5" font-weight="700">冷却水流开关: 正常</text>',
      /* CW Pipes Right */
      '    <line data-bind="ch-cw-ret-flow" class="scada-flow-line" x1="1066" y1="302" x2="1176" y2="302" stroke="var(--sc-amber)" stroke-width="3.2" marker-end="url(#hpArrAmber)"/>',
      '    <text x="1174" y="292" text-anchor="end" fill="var(--sc-amber)" font-size="11" font-weight="700">冷却出水 <tspan data-bind="ch-cw-rt" class="scada-num">35.2 ℃</tspan></text>',
      '    <line data-bind="ch-cw-sup-flow" class="scada-flow-line" x1="1176" y1="358" x2="1070" y2="358" stroke="var(--sc-cyan)" stroke-width="2.6" marker-end="url(#hpArrCyan)"/>',
      '    <text x="1174" y="348" text-anchor="end" fill="var(--sc-text-sub)" font-size="11" font-weight="700">冷却进水 <tspan data-bind="ch-cw-st" class="scada-num">30.5 ℃</tspan></text>',
      "  </g>",

      /* Bottom Row */
      '  <g id="ch-bottom">',
      '    <rect x="16" y="434" width="268" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="30" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">主机实时功率 POWER</text>',
      '    <text data-bind="ch-pwr-big" class="scada-num" x="30" y="490" fill="var(--sc-cyan)" font-size="25" font-weight="700">185.0 kW</text>',
      '    <path data-bind="ch-sp-pwr-area" d="" fill="url(#hpSparkCyan)"/>',
      '    <path data-bind="ch-sp-pwr-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="2"/>',

      '    <rect x="296" y="434" width="248" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="310" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">综合能效比 COP</text>',
      '    <text data-bind="ch-cop-big" class="scada-num" x="310" y="490" fill="var(--sc-green)" font-size="25" font-weight="700">5.40</text>',
      '    <path data-bind="ch-sp-cop-area" d="" fill="url(#hpSparkGreen)"/>',
      '    <path data-bind="ch-sp-cop-line" d="" fill="none" stroke="var(--sc-green)" stroke-width="2"/>',

      svgCtrlCard({ x: 556, y: 434, w: 148, h: 112, role: "start_stop_cmd", title: "主机启停 CMD", valBind: "ch-card-run", valText: "运行中", valColor: "var(--sc-green)", fontSize: 18, pillText: "⚙ 启停控制" }),
      svgCtrlCard({ x: 716, y: 434, w: 148, h: 112, role: "chw_temp_sp", title: "冷冻出水 SP", valBind: "ch-card-tsp", valText: "7.0 ℃", pillText: "⚙ 设置温度" }),
      svgCtrlCard({ x: 876, y: 434, w: 148, h: 112, role: "demand_limit_sp", title: "需量限载 SP", valBind: "ch-card-dlim", valText: "85.0 %", valColor: "var(--sc-amber)", pillText: "⚙ 设置限载" }),
      svgCtrlCard({ x: 1036, y: 434, w: 148, h: 112, role: "group_mode", title: "群控模式 MODE", valBind: "ch-card-grp", bgBind: "ch-card-grp-bg", valText: "群控联锁", fontSize: 18, pillText: "⚙ 切换模式" }),
      "  </g>",
      "</svg>"
    ].join("\n");
  }

  function updChiller(svg, data) {
    var pts = data.points || {};
    var sparks = data.sparklines || {};
    var run = numVal(pts, "run", 0) >= 0.5;
    var fault = numVal(pts, "fault", 0) >= 0.5;
    var remote = numVal(pts, "remote", 1) >= 0.5;
    var grp = numVal(pts, "group_mode", 1) >= 0.5;
    var chwSw = numVal(pts, "chw_flow_sw", 1) >= 0.5;
    var cwSw = numVal(pts, "cw_flow_sw", 1) >= 0.5;

    updateHeader(svg, data, "冷水机组 CHILLER", run, fault, grp ? "● 群控联锁 GROUP" : "✋ 单机独立 LOCAL", !grp);

    var cCol = fault ? "var(--sc-red)" : run ? "var(--sc-green)" : "var(--sc-slate)";
    setAttr(svg, "ch-comp-box", "stroke", cCol);
    setAttr(svg, "ch-comp-ring", "stroke", cCol);
    setAttr(svg, "ch-comp-impeller", "data-running", run && !fault ? "1" : "0");

    setText(svg, "ch-rem-txt", remote ? "远程 REMOTE" : "本地 LOCAL");
    setAttr(svg, "ch-rem-txt", "fill", remote ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "ch-rem-bg", "fill", remote ? "var(--sc-cyan-soft)" : "var(--sc-amber-soft)");
    setAttr(svg, "ch-rem-bg", "stroke", remote ? "var(--sc-cyan)" : "var(--sc-amber)");

    var load = Math.max(0, Math.min(110, numVal(pts, "load_pct", 0)));
    setText(svg, "ch-load-pct", fmtVal(pts.load_pct, "--") + "%");
    setAttr(svg, "ch-load-bar", "width", ((Math.min(load, 100) / 100) * 140).toFixed(1));
    setAttr(svg, "ch-load-bar", "fill", load >= 92 ? "var(--sc-amber)" : "var(--sc-cyan)");

    setText(svg, "ch-pwr-in", fmtVal(pts.power_kw, "--") + " kW");
    setText(svg, "ch-pwr-big", fmtVal(pts.power_kw, "--") + " kW");
    setText(svg, "ch-cop-in", fmtVal(pts.cop, "--"));
    setText(svg, "ch-cop-big", fmtVal(pts.cop, "--"));

    setText(svg, "ch-chw-st", fmtVal(pts.chw_supply_t, "--") + " ℃");
    setText(svg, "ch-chw-rt", fmtVal(pts.chw_return_t, "--") + " ℃");
    setText(svg, "ch-cw-st", fmtVal(pts.cw_supply_t, "--") + " ℃");
    setText(svg, "ch-cw-rt", fmtVal(pts.cw_return_t, "--") + " ℃");
    setText(svg, "ch-evap-p", fmtVal(pts.evap_press, "--") + " MPa");
    setText(svg, "ch-cond-p", fmtVal(pts.cond_press, "--") + " MPa");

    setAttr(svg, "ch-chw-sw-dot", "fill", chwSw ? "var(--sc-green)" : "var(--sc-red)");
    setAttr(svg, "ch-chw-sw-txt", "fill", chwSw ? "var(--sc-green)" : "var(--sc-red)");
    setText(svg, "ch-chw-sw-txt", chwSw ? "冷冻水流开关: 正常" : "冷冻水流开关: 断流!");
    setAttr(svg, "ch-cw-sw-dot", "fill", cwSw ? "var(--sc-green)" : "var(--sc-red)");
    setAttr(svg, "ch-cw-sw-txt", "fill", cwSw ? "var(--sc-green)" : "var(--sc-red)");
    setText(svg, "ch-cw-sw-txt", cwSw ? "冷却水流开关: 正常" : "冷却水流开关: 断流!");

    setAttr(svg, "ch-ref-1", "data-active", run ? "1" : "0");
    setAttr(svg, "ch-ref-2", "data-active", run ? "1" : "0");
    setAttr(svg, "ch-ref-3", "data-active", run ? "1" : "0");
    setAttr(svg, "ch-chw-sup-flow", "data-active", run && chwSw ? "1" : "0");
    setAttr(svg, "ch-chw-ret-flow", "data-active", run && chwSw ? "1" : "0");
    setAttr(svg, "ch-cw-sup-flow", "data-active", run && cwSw ? "1" : "0");
    setAttr(svg, "ch-cw-ret-flow", "data-active", run && cwSw ? "1" : "0");

    setText(svg, "ch-card-run", fault ? "故障" : run ? "运行中" : "已停机");
    setAttr(svg, "ch-card-run", "fill", cCol);
    setText(svg, "ch-card-tsp", fmtVal(pts.chw_temp_sp, "--") + " ℃");
    setText(svg, "ch-card-dlim", fmtVal(pts.demand_limit_sp, "--") + " %");
    setText(svg, "ch-card-grp", grp ? "群控联锁" : "单机独立");
    setAttr(svg, "ch-card-grp", "fill", grp ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "ch-card-grp-bg", "stroke", grp ? "var(--sc-cyan)" : "var(--sc-amber)");

    setSpark(svg, "ch-sp-pwr", sparks.power_kw, 30, 502, 240, 32);
    setSpark(svg, "ch-sp-cop", sparks.cop, 310, 502, 220, 32);
  }

  /* ========================================================================
   * 5. HEAT_PUMP (空气源热泵机组)
   * Roles: run, fault, remote, defrost_state, hw_supply_t, hw_return_t,
   *        tank_temp, tank_level, ambient_temp, power_kw
   * Ctrl : start_stop_cmd, work_mode, tank_temp_sp, circ_pump_cmd, makeup_valve_cmd
   * ====================================================================== */
  function tplHeatPump() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="heat_pump" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="空气源热泵机组工艺流程图">',
      svgDefs(),
      svgHeader("A-HP-01", "空气源热泵热水机组 · 保温水箱与循环泵联控"),

      /* Left: Outdoor Air-Source Heat Pump Unit */
      '  <g id="hp-unit">',
      '    <polygon points="48,118 78,94 428,94 398,118" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <polygon points="398,118 428,94 428,364 398,388" fill="var(--sc-duct-side)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <rect x="48" y="118" width="350" height="270" rx="6" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.8"/>',
      '    <text x="223" y="110" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">空气源热泵主机 HEAT PUMP</text>',

      /* Outdoor Finned Coil */
      '    <rect x="68" y="142" width="112" height="170" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-border-strong)" stroke-width="1.4"/>',
      '    <path d="M84 160 H164 M84 182 H164 M84 204 H164 M84 226 H164 M84 248 H164 M84 270 H164 M84 292 H164" stroke="var(--sc-cyan)" stroke-width="2.4" opacity="0.75"/>',
      '    <text x="124" y="336" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11">室外环温</text>',
      '    <text data-bind="hp-amb-t" class="scada-num" x="124" y="362" text-anchor="middle" fill="var(--sc-cyan)" font-size="17" font-weight="700">18.5 ℃</text>',

      /* Outdoor Fan / Compressor (Clickable start_stop_cmd) */
      '    <rect data-bind="hp-defrost-bg" x="220" y="132" width="144" height="24" rx="12" fill="var(--sc-panel-2)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text data-bind="hp-defrost-txt" x="292" y="148" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">除霜状态: 正常</text>',
      '    <g class="scada-ctrl-hit" data-role="start_stop_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="hp-comp-ring" cx="292" cy="232" r="54" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.8"/>',
      svgImpeller(292, 232, 40, "hp-comp-impeller", "var(--sc-amber)"),
      '      <text data-bind="hp-comp-txt" x="292" y="306" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">主机压缩机 · 运行</text>',
      "    </g>",
      '    <text x="292" y="346" text-anchor="middle" fill="var(--sc-text-dim)" font-size="11">实时功率 <tspan data-bind="hp-pwr-in" class="scada-num" fill="var(--sc-text)" font-weight="700">34.2 kW</tspan></text>',
      "  </g>",

      /* Center: Hot Water Supply/Return Pipes + Circulation Pump */
      '  <g id="hp-pipes">',
      '    <line data-bind="hp-flow-sup" class="scada-flow-line" x1="428" y1="184" x2="774" y2="184" stroke="var(--sc-amber)" stroke-width="3.6" marker-end="url(#hpArrAmber)"/>',
      '    <rect x="524" y="144" width="156" height="30" rx="15" fill="var(--sc-panel)" stroke="var(--sc-amber)" stroke-width="1.2"/>',
      '    <text x="602" y="163" text-anchor="middle" fill="var(--sc-amber)" font-size="11.5" font-weight="700">热水供水 <tspan data-bind="hp-hw-sup" class="scada-num">51.8 ℃</tspan></text>',

      '    <line data-bind="hp-flow-ret" class="scada-flow-line" x1="778" y1="322" x2="432" y2="322" stroke="var(--sc-cyan)" stroke-width="3.2" marker-end="url(#hpArrCyan)"/>',
      '    <rect x="524" y="336" width="156" height="30" rx="15" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text x="602" y="355" text-anchor="middle" fill="var(--sc-cyan)" font-size="11.5" font-weight="700">热水回水 <tspan data-bind="hp-hw-ret" class="scada-num">46.2 ℃</tspan></text>',

      '    <g class="scada-ctrl-hit" data-role="circ_pump_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="hp-pump-ring" cx="602" cy="252" r="36" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.4"/>',
      svgImpeller(602, 252, 26, "hp-pump-impeller", "var(--sc-green)"),
      '      <text data-bind="hp-pump-txt" x="602" y="304" text-anchor="middle" fill="var(--sc-green)" font-size="11.5" font-weight="700">循环水泵 · 运行</text>',
      "    </g>",
      "  </g>",

      /* Right: 2.5D Insulated Hot Water Tank */
      '  <g id="hp-tank">',
      '    <polygon points="782,126 812,102 1036,102 1006,126" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <polygon points="1006,126 1036,102 1036,364 1006,388" fill="var(--sc-duct-side)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <rect x="782" y="126" width="224" height="262" rx="8" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.8"/>',
      '    <text x="894" y="117" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">保温热水箱 HOT WATER TANK</text>',
      '    <rect x="796" y="146" width="196" height="226" rx="6" fill="var(--sc-panel-2)" stroke="var(--sc-border)" stroke-width="1.1"/>',
      '    <rect data-bind="hp-tank-fill" x="798" y="186" width="192" height="184" rx="5" fill="url(#hpHotWaterFill)"/>',
      '    <text x="894" y="256" text-anchor="middle" fill="#FFFFFF" font-size="24" font-weight="700"><tspan data-bind="hp-tank-t" class="scada-num">52.5</tspan> ℃</text>',
      '    <text x="894" y="286" text-anchor="middle" fill="#FEF3C7" font-size="13" font-weight="700">水箱液位 <tspan data-bind="hp-tank-lvl" class="scada-num">82.0%</tspan></text>',

      /* Makeup Valve Control on Right */
      '    <g class="scada-ctrl-hit" data-role="makeup_valve_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="1056" y="220" width="124" height="86" rx="8" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.4"/>',
      '      <text x="1118" y="244" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">自动补水阀</text>',
      '      <text data-bind="hp-makeup-st" x="1118" y="272" text-anchor="middle" fill="var(--sc-slate)" font-size="16" font-weight="700">关闭</text>',
      '      <text x="1118" y="294" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="600">⚙ 点击控制</text>',
      "    </g>",
      '    <line data-bind="hp-makeup-flow" class="scada-flow-line" x1="1056" y1="262" x2="1036" y2="262" stroke="var(--sc-cyan)" stroke-width="3"/>',
      "  </g>",

      /* Bottom Row */
      '  <g id="hp-bottom">',
      '    <rect x="16" y="434" width="268" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="30" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">水箱温度趋势 TANK TEMP</text>',
      '    <text data-bind="hp-tank-t2" class="scada-num" x="30" y="490" fill="var(--sc-amber)" font-size="25" font-weight="700">52.5 ℃</text>',
      '    <path data-bind="hp-sp-tank-area" d="" fill="url(#hpSparkAmber)"/>',
      '    <path data-bind="hp-sp-tank-line" d="" fill="none" stroke="var(--sc-amber)" stroke-width="2"/>',

      '    <rect x="296" y="434" width="248" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="310" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">主机功率趋势 POWER</text>',
      '    <text data-bind="hp-pwr-big" class="scada-num" x="310" y="490" fill="var(--sc-cyan)" font-size="25" font-weight="700">34.2 kW</text>',
      '    <path data-bind="hp-sp-pwr-area" d="" fill="url(#hpSparkCyan)"/>',
      '    <path data-bind="hp-sp-pwr-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="2"/>',

      svgCtrlCard({ x: 556, y: 434, w: 148, h: 112, role: "start_stop_cmd", title: "主机启停 CMD", valBind: "hp-card-run", valText: "运行中", valColor: "var(--sc-green)", fontSize: 18, pillText: "⚙ 启停控制" }),
      svgCtrlCard({ x: 716, y: 434, w: 148, h: 112, role: "work_mode", title: "运行模式 MODE", valBind: "hp-card-mode", bgBind: "hp-card-mode-bg", valText: "制热模式", valColor: "var(--sc-amber)", fontSize: 18, pillText: "⚙ 切换模式" }),
      svgCtrlCard({ x: 876, y: 434, w: 148, h: 112, role: "tank_temp_sp", title: "目标水温 SP", valBind: "hp-card-tsp", valText: "52.0 ℃", valColor: "var(--sc-amber)", pillText: "⚙ 设置温度" }),
      svgCtrlCard({ x: 1036, y: 434, w: 148, h: 112, role: "makeup_valve_cmd", title: "水箱补水阀", valBind: "hp-card-mk", valText: "关闭", valColor: "var(--sc-slate)", fontSize: 18, pillText: "⚙ 阀门控制" }),
      "  </g>",
      "</svg>"
    ].join("\n");
  }

  function updHeatPump(svg, data) {
    var pts = data.points || {};
    var sparks = data.sparklines || {};
    var run = numVal(pts, "run", 0) >= 0.5;
    var fault = numVal(pts, "fault", 0) >= 0.5;
    var defrost = numVal(pts, "defrost_state", 0) >= 0.5;
    var isHeat = numVal(pts, "work_mode", 1) >= 0.5;
    var pumpOn = numVal(pts, "circ_pump_cmd", 1) >= 0.5;
    var mkOn = numVal(pts, "makeup_valve_cmd", 0) >= 0.5;

    updateHeader(svg, data, "空气源热泵 HEAT PUMP", run, fault, isHeat ? "● 制热模式 HEATING" : "● 制冷模式 COOLING", defrost);

    var cCol = fault ? "var(--sc-red)" : run ? "var(--sc-green)" : "var(--sc-slate)";
    setAttr(svg, "hp-comp-ring", "stroke", cCol);
    setAttr(svg, "hp-comp-impeller", "data-running", run && !fault ? "1" : "0");
    setAttr(svg, "hp-comp-txt", "fill", cCol);
    setText(svg, "hp-comp-txt", fault ? "主机 · 故障" : run ? "主机压缩机 · 运行" : "主机压缩机 · 停机");

    setText(svg, "hp-defrost-txt", defrost ? "❄ 正在除霜 DEFROST" : "除霜状态: 正常");
    setAttr(svg, "hp-defrost-txt", "fill", defrost ? "var(--sc-amber)" : "var(--sc-text-sub)");
    setAttr(svg, "hp-defrost-bg", "stroke", defrost ? "var(--sc-amber)" : "var(--sc-border-strong)");

    var pCol = pumpOn ? "var(--sc-green)" : "var(--sc-slate)";
    setAttr(svg, "hp-pump-ring", "stroke", pCol);
    setAttr(svg, "hp-pump-impeller", "data-running", pumpOn ? "1" : "0");
    setAttr(svg, "hp-pump-txt", "fill", pCol);
    setText(svg, "hp-pump-txt", pumpOn ? "循环水泵 · 运行" : "循环水泵 · 停机");

    setAttr(svg, "hp-flow-sup", "data-active", run || pumpOn ? "1" : "0");
    setAttr(svg, "hp-flow-ret", "data-active", run || pumpOn ? "1" : "0");
    setAttr(svg, "hp-makeup-flow", "data-active", mkOn ? "1" : "0");

    var lvl = Math.max(0, Math.min(100, numVal(pts, "tank_level", 0)));
    var h = (lvl / 100) * 222;
    setAttr(svg, "hp-tank-fill", "y", (370 - h).toFixed(1));
    setAttr(svg, "hp-tank-fill", "height", h.toFixed(1));
    setText(svg, "hp-tank-lvl", fmtVal(pts.tank_level, "--") + "%");
    setText(svg, "hp-tank-t", fmtVal(pts.tank_temp, "--"));
    setText(svg, "hp-tank-t2", fmtVal(pts.tank_temp, "--") + " ℃");
    setText(svg, "hp-hw-sup", fmtVal(pts.hw_supply_t, "--") + " ℃");
    setText(svg, "hp-hw-ret", fmtVal(pts.hw_return_t, "--") + " ℃");
    setText(svg, "hp-amb-t", fmtVal(pts.ambient_temp, "--") + " ℃");
    setText(svg, "hp-pwr-in", fmtVal(pts.power_kw, "--") + " kW");
    setText(svg, "hp-pwr-big", fmtVal(pts.power_kw, "--") + " kW");

    setText(svg, "hp-makeup-st", mkOn ? "补水中" : "关闭");
    setAttr(svg, "hp-makeup-st", "fill", mkOn ? "var(--sc-cyan)" : "var(--sc-slate)");

    setText(svg, "hp-card-run", fault ? "故障" : run ? "运行中" : "已停机");
    setAttr(svg, "hp-card-run", "fill", cCol);
    setText(svg, "hp-card-mode", isHeat ? "制热模式" : "制冷模式");
    setAttr(svg, "hp-card-mode", "fill", isHeat ? "var(--sc-amber)" : "var(--sc-cyan)");
    setText(svg, "hp-card-tsp", fmtVal(pts.tank_temp_sp, "--") + " ℃");
    setText(svg, "hp-card-mk", mkOn ? "开启补水" : "关闭");
    setAttr(svg, "hp-card-mk", "fill", mkOn ? "var(--sc-cyan)" : "var(--sc-slate)");

    setSpark(svg, "hp-sp-tank", sparks.tank_temp || sparks.hw_supply_t, 30, 502, 240, 32);
    setSpark(svg, "hp-sp-pwr", sparks.power_kw, 310, 502, 220, 32);
  }

  /* ========================================================================
   * 6. COOLING_TOWER (冷却塔)
   * Roles: fan_run, fan_fault, fan_remote, fan_freq_fb, inlet_temp, outlet_temp,
   *        basin_lvl, cond_us, inlet_valve_fb, freeze_heater_run
   * Ctrl : fan_cmd, fan_freq_sp, outlet_temp_sp, blowdown_valve_cmd, makeup_valve_cmd
   * ====================================================================== */
  function tplCoolingTower() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="cooling_tower" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="冷却塔工艺流程图">',
      svgDefs(),
      svgHeader("A-CT-01", "楼顶变频冷却塔 · 喷淋散热与水质排污控制"),

      /* Left: Warm Inlet Pipe */
      '  <g id="ct-inlet">',
      '    <polyline data-bind="ct-flow-in" class="scada-flow-line" points="28,200 356,200" fill="none" stroke="var(--sc-amber)" stroke-width="3.6" marker-end="url(#hpArrAmber)"/>',
      '    <rect x="34" y="128" width="212" height="54" rx="7" fill="var(--sc-panel)" stroke="var(--sc-amber)" stroke-width="1.4"/>',
      '    <text x="48" y="148" fill="var(--sc-text-sub)" font-size="11" font-weight="700">进塔冷却水温 INLET</text>',
      '    <text data-bind="ct-in-t" class="scada-num" x="48" y="173" fill="var(--sc-amber)" font-size="20" font-weight="700">35.2 ℃</text>',
      '    <text data-bind="ct-in-v" x="234" y="170" text-anchor="end" fill="var(--sc-green)" font-size="11" font-weight="700">进水阀: 开</text>',
      "  </g>",

      /* Center: 2.5D Cooling Tower Casing + Top VFD Fan */
      '  <g id="ct-tower">',
      /* Fan Shroud */
      '    <polygon points="486,118 510,80 656,80 680,118" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.6"/>',
      '    <g class="scada-ctrl-hit" data-role="fan_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="ct-fan-ring" cx="583" cy="118" r="36" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.6"/>',
      svgImpeller(583, 118, 26, "ct-fan-impeller", "var(--sc-cyan)"),
      "    </g>",

      /* Tower Body */
      '    <polygon points="356,144 388,120 806,120 774,144" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <polygon points="774,144 806,120 806,368 774,392" fill="var(--sc-duct-side)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <rect x="356" y="144" width="418" height="248" rx="6" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.8"/>',

      /* Spray Header & Animated Spray Water */
      '    <line x1="382" y1="196" x2="748" y2="196" stroke="var(--sc-amber)" stroke-width="4" stroke-linecap="round"/>',
      '    <line data-bind="ct-spray-1" class="scada-flow-line" x1="416" y1="200" x2="416" y2="290" stroke="var(--sc-cyan)" stroke-width="2.6"/>',
      '    <line data-bind="ct-spray-2" class="scada-flow-line" x1="498" y1="200" x2="498" y2="290" stroke="var(--sc-cyan)" stroke-width="2.6"/>',
      '    <line data-bind="ct-spray-3" class="scada-flow-line" x1="582" y1="200" x2="582" y2="290" stroke="var(--sc-cyan)" stroke-width="2.6"/>',
      '    <line data-bind="ct-spray-4" class="scada-flow-line" x1="664" y1="200" x2="664" y2="290" stroke="var(--sc-cyan)" stroke-width="2.6"/>',
      '    <line data-bind="ct-spray-5" class="scada-flow-line" x1="726" y1="200" x2="726" y2="290" stroke="var(--sc-cyan)" stroke-width="2.6"/>',

      /* Fill / Heat Exchange Pack */
      '    <rect x="376" y="226" width="378" height="48" rx="4" fill="var(--sc-panel-2)" stroke="var(--sc-border-strong)" stroke-width="1.2" opacity="0.88"/>',
      '    <text x="565" y="254" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">高效换热填料 / 闭式盘管 HEAT EXCHANGE PACK</text>',

      /* Collection Basin Dynamic Water Level */
      '    <rect x="368" y="294" width="394" height="86" rx="5" fill="var(--sc-panel-2)" stroke="var(--sc-border)" stroke-width="1.1"/>',
      '    <rect data-bind="ct-basin-fill" x="370" y="314" width="390" height="64" rx="4" fill="url(#hpWaterFill)"/>',
      '    <text x="565" y="346" text-anchor="middle" fill="#FFFFFF" font-size="13" font-weight="700">集水盘液位 <tspan data-bind="ct-basin-lvl" class="scada-num">78.0%</tspan></text>',
      '    <text data-bind="ct-heater-txt" x="565" y="368" text-anchor="middle" fill="#E2E8F0" font-size="10.5">电伴热防冻: 待机</text>',
      "  </g>",

      /* Right: Cold Outlet + Conductivity + VFD */
      '  <g id="ct-outlet">',
      '    <line data-bind="ct-flow-out" class="scada-flow-line" x1="806" y1="346" x2="1172" y2="346" stroke="var(--sc-cyan)" stroke-width="3.6" marker-end="url(#hpArrCyan)"/>',
      '    <rect x="852" y="106" width="320" height="74" rx="8" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.4"/>',
      '    <text x="868" y="128" fill="var(--sc-text-sub)" font-size="11" font-weight="700">出塔冷却水温 OUTLET</text>',
      '    <text data-bind="ct-out-t" class="scada-num" x="868" y="162" fill="var(--sc-cyan)" font-size="24" font-weight="700">30.4 ℃</text>',
      '    <text x="1028" y="128" fill="var(--sc-text-sub)" font-size="11" font-weight="700">循环水电导率</text>',
      '    <text data-bind="ct-cond-us" class="scada-num" x="1028" y="162" fill="var(--sc-green)" font-size="20" font-weight="700">620 μS/cm</text>',

      '    <g class="scada-ctrl-hit" data-role="fan_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="852" y="196" width="320" height="58" rx="8" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      '      <text x="868" y="218" fill="var(--sc-text-sub)" font-size="11" font-weight="700">塔顶变频风机 VFD</text>',
      '      <text data-bind="ct-freq-fb" class="scada-num" x="1156" y="222" text-anchor="end" fill="var(--sc-cyan)" font-size="18" font-weight="700">39.0 Hz</text>',
      '      <text x="868" y="242" fill="var(--sc-text-dim)" font-size="10.5">频率设定 SP <tspan data-bind="ct-freq-sp" fill="var(--sc-text-sub)">39.0 Hz</tspan></text>',
      '      <text data-bind="ct-rem-txt" x="1156" y="242" text-anchor="end" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">远程 REMOTE</text>',
      "    </g>",
      "  </g>",

      /* Bottom Row */
      '  <g id="ct-bottom">',
      '    <rect x="16" y="434" width="236" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="30" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">出塔水温趋势 OUTLET</text>',
      '    <text data-bind="ct-out-t2" class="scada-num" x="30" y="490" fill="var(--sc-cyan)" font-size="24" font-weight="700">30.4 ℃</text>',
      '    <path data-bind="ct-sp-out-area" d="" fill="url(#hpSparkCyan)"/>',
      '    <path data-bind="ct-sp-out-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="2"/>',

      '    <rect x="264" y="434" width="224" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="278" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">风机频率趋势 FREQ</text>',
      '    <text data-bind="ct-freq-big" class="scada-num" x="278" y="490" fill="var(--sc-green)" font-size="24" font-weight="700">39.0 Hz</text>',
      '    <path data-bind="ct-sp-freq-area" d="" fill="url(#hpSparkGreen)"/>',
      '    <path data-bind="ct-sp-freq-line" d="" fill="none" stroke="var(--sc-green)" stroke-width="2"/>',

      svgCtrlCard({ x: 500, y: 434, w: 128, h: 112, role: "fan_cmd", title: "风机启停", valBind: "ct-card-fan", valText: "运行中", valColor: "var(--sc-green)", fontSize: 17, pillText: "⚙ 启停" }),
      svgCtrlCard({ x: 638, y: 434, w: 128, h: 112, role: "fan_freq_sp", title: "频率设定 SP", valBind: "ct-card-fsp", valText: "39.0 Hz", fontSize: 17, pillText: "⚙ 设置" }),
      svgCtrlCard({ x: 776, y: 434, w: 132, h: 112, role: "outlet_temp_sp", title: "出塔水温 SP", valBind: "ct-card-tsp", valText: "30.0 ℃", fontSize: 17, pillText: "⚙ 设置" }),
      svgCtrlCard({ x: 918, y: 434, w: 128, h: 112, role: "makeup_valve_cmd", title: "补水阀控制", valBind: "ct-card-mk", valText: "关闭", valColor: "var(--sc-slate)", fontSize: 17, pillText: "⚙ 切换" }),
      svgCtrlCard({ x: 1056, y: 434, w: 128, h: 112, role: "blowdown_valve_cmd", title: "排污阀控制", valBind: "ct-card-bd", valText: "关闭", valColor: "var(--sc-slate)", fontSize: 17, pillText: "⚙ 切换" }),
      "  </g>",
      "</svg>"
    ].join("\n");
  }

  function updCoolingTower(svg, data) {
    var pts = data.points || {};
    var sparks = data.sparklines || {};
    var run = numVal(pts, "fan_run", 0) >= 0.5;
    var fault = numVal(pts, "fan_fault", 0) >= 0.5;
    var remote = numVal(pts, "fan_remote", 1) >= 0.5;
    var inV = numVal(pts, "inlet_valve_fb", 1) >= 0.5;
    var heater = numVal(pts, "freeze_heater_run", 0) >= 0.5;
    var mk = numVal(pts, "makeup_valve_cmd", 0) >= 0.5;
    var bd = numVal(pts, "blowdown_valve_cmd", 0) >= 0.5;

    updateHeader(svg, data, "冷却塔 COOLING TOWER", run, fault, remote ? "● 远程变频控制" : "✋ 本地控制 LOCAL", !remote);

    var fCol = fault ? "var(--sc-red)" : run ? "var(--sc-green)" : "var(--sc-slate)";
    setAttr(svg, "ct-fan-ring", "stroke", fCol);
    setAttr(svg, "ct-fan-impeller", "data-running", run && !fault ? "1" : "0");

    setAttr(svg, "ct-flow-in", "data-active", inV ? "1" : "0");
    setAttr(svg, "ct-flow-out", "data-active", inV ? "1" : "0");
    for (var i = 1; i <= 5; i++) {
      setAttr(svg, "ct-spray-" + i, "data-active", inV ? "1" : "0");
    }

    var lvl = Math.max(0, Math.min(100, numVal(pts, "basin_lvl", 0)));
    var bh = (lvl / 100) * 82;
    setAttr(svg, "ct-basin-fill", "y", (378 - bh).toFixed(1));
    setAttr(svg, "ct-basin-fill", "height", bh.toFixed(1));
    setText(svg, "ct-basin-lvl", fmtVal(pts.basin_lvl, "--") + "%");
    setText(svg, "ct-heater-txt", heater ? "电伴热防冻: 运行中" : "电伴热防冻: 待机");

    setText(svg, "ct-in-t", fmtVal(pts.inlet_temp, "--") + " ℃");
    setText(svg, "ct-in-v", inV ? "进水阀: 开" : "进水阀: 关");
    setAttr(svg, "ct-in-v", "fill", inV ? "var(--sc-green)" : "var(--sc-amber)");
    setText(svg, "ct-out-t", fmtVal(pts.outlet_temp, "--") + " ℃");
    setText(svg, "ct-out-t2", fmtVal(pts.outlet_temp, "--") + " ℃");
    var cond = numVal(pts, "cond_us", 0);
    setText(svg, "ct-cond-us", fmtVal(pts.cond_us, "--") + " μS/cm");
    setAttr(svg, "ct-cond-us", "fill", cond >= 1500 ? "var(--sc-amber)" : "var(--sc-green)");

    setText(svg, "ct-freq-fb", fmtVal(pts.fan_freq_fb, "--") + " Hz");
    setText(svg, "ct-freq-sp", fmtVal(pts.fan_freq_sp, "--") + " Hz");
    setText(svg, "ct-freq-big", fmtVal(pts.fan_freq_fb, "--") + " Hz");
    setText(svg, "ct-rem-txt", remote ? "远程 REMOTE" : "本地 LOCAL");
    setAttr(svg, "ct-rem-txt", "fill", remote ? "var(--sc-cyan)" : "var(--sc-amber)");

    setText(svg, "ct-card-fan", fault ? "故障" : run ? "运行中" : "已停机");
    setAttr(svg, "ct-card-fan", "fill", fCol);
    setText(svg, "ct-card-fsp", fmtVal(pts.fan_freq_sp, "--") + " Hz");
    setText(svg, "ct-card-tsp", fmtVal(pts.outlet_temp_sp, "--") + " ℃");
    setText(svg, "ct-card-mk", mk ? "补水中" : "关闭");
    setAttr(svg, "ct-card-mk", "fill", mk ? "var(--sc-cyan)" : "var(--sc-slate)");
    setText(svg, "ct-card-bd", bd ? "排污中" : "关闭");
    setAttr(svg, "ct-card-bd", "fill", bd ? "var(--sc-amber)" : "var(--sc-slate)");

    setSpark(svg, "ct-sp-out", sparks.outlet_temp, 30, 502, 208, 32);
    setSpark(svg, "ct-sp-freq", sparks.fan_freq_fb, 278, 502, 196, 32);
  }

  /* ========================================================================
   * 7. PUMP_STATION (水泵组与换热站)
   * Roles: pump_1_run, pump_2_run, pump_3_run, fault, remote, freq_fb,
   *        inlet_press, outlet_press, diff_press, flow_rate, sec_supply_t, sec_return_t
   * Ctrl : pump_cmd, freq_sp, press_sp, auto_rotate
   * ====================================================================== */
  function tplPumpStation() {
    var pumps = [
      { idx: 1, y: 146, label: "1# 主泵" },
      { idx: 2, y: 242, label: "2# 主泵" },
      { idx: 3, y: 338, label: "3# 备用泵" }
    ];
    var pumpSvg = [];
    for (var i = 0; i < pumps.length; i++) {
      var p = pumps[i];
      pumpSvg.push(
        '    <line data-bind="ps-branch-l-' + p.idx + '" class="scada-flow-line" x1="156" y1="' + p.y + '" x2="348" y2="' + p.y + '" stroke="var(--sc-cyan)" stroke-width="2.8"/>',
        '    <line data-bind="ps-branch-r-' + p.idx + '" class="scada-flow-line" x1="428" y1="' + p.y + '" x2="620" y2="' + p.y + '" stroke="var(--sc-cyan)" stroke-width="2.8" marker-end="url(#hpArrCyan)"/>',
        '    <g class="scada-ctrl-hit" data-role="pump_cmd" role="button" tabindex="0" pointer-events="all">',
        '      <circle class="scada-ctrl-box" data-bind="ps-p' + p.idx + '-ring" cx="388" cy="' + p.y + '" r="34" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.6"/>',
        svgImpeller(388, p.y, 24, "ps-p" + p.idx + "-imp", "var(--sc-cyan)"),
        '      <rect x="442" y="' + (p.y - 24) + '" width="136" height="32" rx="6" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.1"/>',
        '      <text x="454" y="' + (p.y - 4) + '" fill="var(--sc-text)" font-size="11.5" font-weight="700">' + p.label + '</text>',
        '      <text data-bind="ps-p' + p.idx + '-st" x="568" y="' + (p.y - 4) + '" text-anchor="end" fill="var(--sc-green)" font-size="11" font-weight="700">运行</text>',
        "    </g>"
      );
    }

    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="pump_station" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="水泵组与换热站工艺流程图">',
      svgDefs(),
      svgHeader("A-PUMP-101", "三联变频水泵组与板式换热站 · 恒压差联控"),

      /* Left Collector Header */
      '  <g id="ps-headers">',
      '    <rect x="116" y="106" width="40" height="278" rx="12" fill="var(--sc-duct-front)" stroke="var(--sc-cyan)" stroke-width="2"/>',
      '    <text x="136" y="96" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">集水器</text>',
      '    <rect x="16" y="210" width="90" height="64" rx="6" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="61" y="232" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5">入口压力</text>',
      '    <text data-bind="ps-in-p" class="scada-num" x="61" y="258" text-anchor="middle" fill="var(--sc-cyan)" font-size="15" font-weight="700">0.22 MPa</text>',

      /* Right Distributor Header */
      '    <rect x="624" y="106" width="40" height="278" rx="12" fill="var(--sc-duct-front)" stroke="var(--sc-cyan)" stroke-width="2"/>',
      '    <text x="644" y="96" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">分水器</text>',
      '    <rect x="684" y="114" width="166" height="114" rx="8" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.3"/>',
      '    <text x="698" y="136" fill="var(--sc-text-sub)" font-size="11" font-weight="700">出口压力 / 压差</text>',
      '    <text data-bind="ps-out-p" class="scada-num" x="698" y="164" fill="var(--sc-text)" font-size="18" font-weight="700">0.54 MPa</text>',
      '    <text x="698" y="188" fill="var(--sc-text-dim)" font-size="10.5">供回水压差 ΔP</text>',
      '    <text data-bind="ps-diff-p" class="scada-num" x="698" y="214" fill="var(--sc-cyan)" font-size="19" font-weight="700">0.32 MPa</text>',

      '    <rect x="684" y="242" width="166" height="126" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.3"/>',
      '    <text x="698" y="264" fill="var(--sc-text-sub)" font-size="11" font-weight="700">总瞬时流量 FLOW</text>',
      '    <text data-bind="ps-flow-rate" class="scada-num" x="698" y="294" fill="var(--sc-green)" font-size="20" font-weight="700">245.0 m³/h</text>',
      '    <line x1="698" y1="310" x2="836" y2="310" stroke="var(--sc-border)" stroke-width="1"/>',
      '    <text x="698" y="332" fill="var(--sc-text-dim)" font-size="10.5">变频反馈 VFD</text>',
      '    <text data-bind="ps-freq-in" class="scada-num" x="698" y="356" fill="var(--sc-cyan)" font-size="17" font-weight="700">43.5 Hz</text>',
      "  </g>",

      /* 3 Parallel Pumps */
      '  <g id="ps-pumps">',
      pumpSvg.join("\n"),
      "  </g>",

      /* Right: Plate Heat Exchanger (PHE) */
      '  <g id="ps-phe">',
      '    <line data-bind="ps-phe-pipe" class="scada-flow-line" x1="664" y1="242" x2="896" y2="242" stroke="var(--sc-cyan)" stroke-width="2.6" opacity="0.5"/>',
      '    <polygon points="896,132 924,108 1172,108 1144,132" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <polygon points="1144,132 1172,108 1172,356 1144,380" fill="var(--sc-duct-side)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <rect x="896" y="132" width="248" height="248" rx="6" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.8"/>',
      '    <text x="1020" y="123" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">板式换热器 PHE 二次侧</text>',
      '    <path d="M926 158 V238 M944 158 V238 M962 158 V238 M980 158 V238 M998 158 V238 M1016 158 V238 M1034 158 V238 M1052 158 V238 M1070 158 V238 M1088 158 V238 M1106 158 V238" stroke="var(--sc-cyan)" stroke-width="3" opacity="0.65"/>',
      '    <rect x="916" y="258" width="208" height="46" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text x="928" y="286" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">二次侧供水</text>',
      '    <text data-bind="ps-sec-st" class="scada-num" x="1112" y="287" text-anchor="end" fill="var(--sc-cyan)" font-size="18" font-weight="700">8.1 ℃</text>',
      '    <rect x="916" y="314" width="208" height="46" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-amber)" stroke-width="1.2"/>',
      '    <text x="928" y="342" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">二次侧回水</text>',
      '    <text data-bind="ps-sec-rt" class="scada-num" x="1112" y="343" text-anchor="end" fill="var(--sc-amber)" font-size="18" font-weight="700">13.0 ℃</text>',
      "  </g>",

      /* Bottom Row */
      '  <g id="ps-bottom">',
      '    <rect x="16" y="434" width="268" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="30" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">供回水压差趋势 ΔP</text>',
      '    <text data-bind="ps-diff-big" class="scada-num" x="30" y="490" fill="var(--sc-cyan)" font-size="24" font-weight="700">0.32 MPa</text>',
      '    <path data-bind="ps-sp-dp-area" d="" fill="url(#hpSparkCyan)"/>',
      '    <path data-bind="ps-sp-dp-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="2"/>',

      '    <rect x="296" y="434" width="248" height="112" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="310" y="456" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">瞬时流量趋势 FLOW</text>',
      '    <text data-bind="ps-flow-big" class="scada-num" x="310" y="490" fill="var(--sc-green)" font-size="24" font-weight="700">245.0 m³/h</text>',
      '    <path data-bind="ps-sp-flow-area" d="" fill="url(#hpSparkGreen)"/>',
      '    <path data-bind="ps-sp-flow-line" d="" fill="none" stroke="var(--sc-green)" stroke-width="2"/>',

      svgCtrlCard({ x: 556, y: 434, w: 148, h: 112, role: "pump_cmd", title: "泵组启停 CMD", valBind: "ps-card-run", valText: "2台运行", valColor: "var(--sc-green)", fontSize: 18, pillText: "⚙ 启停控制" }),
      svgCtrlCard({ x: 716, y: 434, w: 148, h: 112, role: "freq_sp", title: "水泵频率 SP", valBind: "ps-card-fsp", valText: "44.0 Hz", pillText: "⚙ 设置频率" }),
      svgCtrlCard({ x: 876, y: 434, w: 148, h: 112, role: "press_sp", title: "目标压差 SP", valBind: "ps-card-psp", valText: "0.32 MPa", fontSize: 18, pillText: "⚙ 设置压差" }),
      svgCtrlCard({ x: 1036, y: 434, w: 148, h: 112, role: "auto_rotate", title: "自动轮换 MODE", valBind: "ps-card-rot", bgBind: "ps-card-rot-bg", valText: "自动轮换", fontSize: 18, pillText: "⚙ 切换模式" }),
      "  </g>",
      "</svg>"
    ].join("\n");
  }

  function updPumpStation(svg, data) {
    var pts = data.points || {};
    var sparks = data.sparklines || {};
    var p1 = numVal(pts, "pump_1_run", 0) >= 0.5;
    var p2 = numVal(pts, "pump_2_run", 0) >= 0.5;
    var p3 = numVal(pts, "pump_3_run", 0) >= 0.5;
    var fault = numVal(pts, "fault", 0) >= 0.5;
    var rot = numVal(pts, "auto_rotate", 1) >= 0.5;
    var runCnt = (p1 ? 1 : 0) + (p2 ? 1 : 0) + (p3 ? 1 : 0);

    updateHeader(svg, data, "水泵组与换热站", runCnt > 0, fault, rot ? "● 自动轮换联控" : "✋ 手动编组运行", !rot);

    var runs = [p1, p2, p3];
    for (var i = 0; i < 3; i++) {
      var idx = i + 1;
      var on = runs[i];
      var col = fault && on ? "var(--sc-red)" : on ? "var(--sc-green)" : "var(--sc-slate)";
      setAttr(svg, "ps-p" + idx + "-ring", "stroke", col);
      setAttr(svg, "ps-p" + idx + "-imp", "data-running", on && !fault ? "1" : "0");
      setText(svg, "ps-p" + idx + "-st", on ? "运行" : "备用");
      setAttr(svg, "ps-p" + idx + "-st", "fill", col);
      setAttr(svg, "ps-branch-l-" + idx, "data-active", on ? "1" : "0");
      setAttr(svg, "ps-branch-r-" + idx, "data-active", on ? "1" : "0");
    }

    setAttr(svg, "ps-phe-pipe", "data-active", runCnt > 0 ? "1" : "0");
    setText(svg, "ps-in-p", fmtVal(pts.inlet_press, "--") + " MPa");
    setText(svg, "ps-out-p", fmtVal(pts.outlet_press, "--") + " MPa");
    setText(svg, "ps-diff-p", fmtVal(pts.diff_press, "--") + " MPa");
    setText(svg, "ps-diff-big", fmtVal(pts.diff_press, "--") + " MPa");
    setText(svg, "ps-flow-rate", fmtVal(pts.flow_rate, "--") + " m³/h");
    setText(svg, "ps-flow-big", fmtVal(pts.flow_rate, "--") + " m³/h");
    setText(svg, "ps-freq-in", fmtVal(pts.freq_fb, "--") + " Hz");
    setText(svg, "ps-sec-st", fmtVal(pts.sec_supply_t, "--") + " ℃");
    setText(svg, "ps-sec-rt", fmtVal(pts.sec_return_t, "--") + " ℃");

    setText(svg, "ps-card-run", runCnt > 0 ? runCnt + "台运行" : "全停");
    setAttr(svg, "ps-card-run", "fill", runCnt > 0 ? "var(--sc-green)" : "var(--sc-slate)");
    setText(svg, "ps-card-fsp", fmtVal(pts.freq_sp, "--") + " Hz");
    setText(svg, "ps-card-psp", fmtVal(pts.press_sp, "--") + " MPa");
    setText(svg, "ps-card-rot", rot ? "自动轮换" : "固定运行");
    setAttr(svg, "ps-card-rot", "fill", rot ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "ps-card-rot-bg", "stroke", rot ? "var(--sc-cyan)" : "var(--sc-amber)");

    setSpark(svg, "ps-sp-dp", sparks.diff_press, 30, 502, 240, 32);
    setSpark(svg, "ps-sp-flow", sparks.flow_rate, 310, 502, 220, 32);
  }

  /* ========================================================================
   * L2 CHILLER PLANT OVERVIEW (冷站群控总图)
   * Data: { building_code, chillers[], pump_stations[], cooling_towers[],
   *         total_power_kw, avg_cop, chw_supply_t, chw_return_t, cw_supply_t, cw_return_t }
   * ====================================================================== */
  function buildPlantSvg(plantData) {
    var d = plantData || {};
    var bCode = escHtml(d.building_code || "A");
    var towers = Array.isArray(d.cooling_towers) ? d.cooling_towers : [];
    var chillers = Array.isArray(d.chillers) ? d.chillers : [];
    var pumps = Array.isArray(d.pump_stations) ? d.pump_stations : [];

    var anyChRun = false;
    for (var ci = 0; ci < chillers.length; ci++) {
      if (numVal(chillers[ci].points, "run", 0) >= 0.5) anyChRun = true;
    }
    var anyCtRun = false;
    for (var ti = 0; ti < towers.length; ti++) {
      if (numVal(towers[ti].points, "fan_run", 0) >= 0.5) anyCtRun = true;
    }
    var anyPumpRun = false;
    for (var pi = 0; pi < pumps.length; pi++) {
      var pp = pumps[pi].points || {};
      if (numVal(pp, "pump_1_run", 0) >= 0.5 || numVal(pp, "pump_2_run", 0) >= 0.5 || numVal(pp, "pump_3_run", 0) >= 0.5) {
        anyPumpRun = true;
      }
    }

    var cwFlowActive = anyChRun || anyCtRun ? "1" : "0";
    var chwFlowActive = anyChRun || anyPumpRun ? "1" : "0";

    var nodesSvg = [];

    /* Left Column: Cooling Towers (RF) */
    if (towers.length === 0) {
      nodesSvg.push(
        '    <rect x="34" y="218" width="270" height="120" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border)" stroke-dasharray="4 4"/>',
        '    <text x="169" y="282" text-anchor="middle" fill="var(--sc-text-dim)" font-size="12">该楼栋暂无冷却塔设备</text>'
      );
    } else {
      var ctH = towers.length === 1 ? 156 : Math.min(130, Math.floor(320 / towers.length));
      var ctGap = 14;
      var ctStartY = 200;
      for (var t = 0; t < Math.min(towers.length, 3); t++) {
        var ct = towers[t];
        var cpt = ct.points || {};
        var ctRun = numVal(cpt, "fan_run", 0) >= 0.5;
        var ctFault = numVal(cpt, "fan_fault", 0) >= 0.5;
        var ctCol = ctFault ? "var(--sc-red)" : ctRun ? "var(--sc-green)" : "var(--sc-slate)";
        var cy = ctStartY + t * (ctH + ctGap);
        nodesSvg.push(
          '    <g class="scada-ctrl-hit" data-device-id="' + ct.id + '" role="button" tabindex="0" pointer-events="all">',
          '      <rect class="scada-ctrl-box" x="34" y="' + cy + '" width="276" height="' + ctH + '" rx="9" fill="var(--sc-card-svg)" stroke="' + ctCol + '" stroke-width="1.8"/>',
          '      <circle cx="76" cy="' + (cy + 56) + '" r="28" fill="var(--sc-panel)" stroke="' + ctCol + '" stroke-width="2.2"/>',
          svgImpeller(76, cy + 56, 20, "pl-ct-imp-" + ct.id, "var(--sc-cyan)", ctRun && !ctFault),
          '      <text x="116" y="' + (cy + 30) + '" fill="var(--sc-text)" font-size="13.5" font-weight="700">' + escHtml(ct.name) + "</text>",
          '      <text x="296" y="' + (cy + 30) + '" text-anchor="end" fill="' + ctCol + '" font-size="11" font-weight="700">' + (ctFault ? "故障" : ctRun ? "运行" : "停机") + "</text>",
          '      <text x="116" y="' + (cy + 54) + '" fill="var(--sc-text-sub)" font-size="11">进/出水 <tspan class="scada-num" fill="var(--sc-amber)">' + fmtVal(cpt.inlet_temp, "--") + '</tspan> / <tspan class="scada-num" fill="var(--sc-cyan)">' + fmtVal(cpt.outlet_temp, "--") + " ℃</tspan></text>",
          '      <text x="116" y="' + (cy + 76) + '" fill="var(--sc-text-sub)" font-size="11">频率 <tspan class="scada-num" fill="var(--sc-cyan)">' + fmtVal(cpt.fan_freq_fb, "--") + ' Hz</tspan> · 液位 ' + fmtVal(cpt.basin_lvl, "--") + "%</text>",
          '      <rect x="116" y="' + (cy + ctH - 34) + '" width="112" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.1"/>',
          '      <text x="172" y="' + (cy + ctH - 19) + '" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">点击下钻 L3 →</text>',
          "    </g>"
        );
      }
    }

    /* Center Column: Chillers (B1) */
    if (chillers.length === 0) {
      nodesSvg.push(
        '    <rect x="406" y="218" width="388" height="120" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border)" stroke-dasharray="4 4"/>',
        '    <text x="600" y="282" text-anchor="middle" fill="var(--sc-text-dim)" font-size="12">该楼栋暂无冷水机组</text>'
      );
    } else {
      var chH = chillers.length === 1 ? 196 : 148;
      var chGap = 16;
      var chStartY = chillers.length === 1 ? 228 : 200;
      for (var c = 0; c < Math.min(chillers.length, 2); c++) {
        var ch = chillers[c];
        var chp = ch.points || {};
        var chRun = numVal(chp, "run", 0) >= 0.5;
        var chFault = numVal(chp, "fault", 0) >= 0.5;
        var chCol = chFault ? "var(--sc-red)" : chRun ? "var(--sc-green)" : "var(--sc-slate)";
        var loadPct = Math.max(0, Math.min(100, numVal(chp, "load_pct", 0)));
        var y0 = chStartY + c * (chH + chGap);
        nodesSvg.push(
          '    <g class="scada-ctrl-hit" data-device-id="' + ch.id + '" role="button" tabindex="0" pointer-events="all">',
          '      <polygon points="406,' + y0 + ' 428,' + (y0 - 14) + ' 816,' + (y0 - 14) + ' 794,' + y0 + '" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.2"/>',
          '      <rect class="scada-ctrl-box" x="406" y="' + y0 + '" width="388" height="' + chH + '" rx="9" fill="var(--sc-card-svg)" stroke="' + chCol + '" stroke-width="2"/>',
          '      <circle cx="464" cy="' + (y0 + 70) + '" r="36" fill="var(--sc-panel)" stroke="' + chCol + '" stroke-width="2.4"/>',
          svgImpeller(464, y0 + 70, 26, "pl-ch-imp-" + ch.id, "var(--sc-cyan)", chRun && !chFault),
          '      <text x="516" y="' + (y0 + 34) + '" fill="var(--sc-text)" font-size="15" font-weight="700">' + escHtml(ch.name) + "</text>",
          '      <text x="778" y="' + (y0 + 34) + '" text-anchor="end" fill="' + chCol + '" font-size="12" font-weight="700">' + (chFault ? "● 故障" : chRun ? "● 运行中" : "● 停机") + "</text>",
          '      <text x="516" y="' + (y0 + 60) + '" fill="var(--sc-text-sub)" font-size="11.5">负载 <tspan class="scada-num" fill="var(--sc-cyan)" font-weight="700">' + fmtVal(chp.load_pct, "--") + '%</tspan> · 功率 <tspan class="scada-num" fill="var(--sc-text)" font-weight="700">' + fmtVal(chp.power_kw, "--") + ' kW</tspan> · COP <tspan class="scada-num" fill="var(--sc-green)" font-weight="700">' + fmtVal(chp.cop, "--") + "</tspan></text>",
          '      <rect x="516" y="' + (y0 + 72) + '" width="262" height="8" rx="4" fill="var(--sc-panel-2)"/>',
          '      <rect x="516" y="' + (y0 + 72) + '" width="' + ((loadPct / 100) * 262).toFixed(1) + '" height="8" rx="4" fill="var(--sc-cyan)"/>',
          '      <text x="516" y="' + (y0 + 102) + '" fill="var(--sc-text-sub)" font-size="11">冷冻供/回 <tspan class="scada-num" fill="var(--sc-cyan)">' + fmtVal(chp.chw_supply_t, "--") + " / " + fmtVal(chp.chw_return_t, "--") + ' ℃</tspan> · 冷却 <tspan class="scada-num" fill="var(--sc-amber)">' + fmtVal(chp.cw_supply_t, "--") + " / " + fmtVal(chp.cw_return_t, "--") + " ℃</tspan></text>",
          '      <rect x="516" y="' + (y0 + chH - 38) + '" width="136" height="24" rx="12" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
          '      <text x="584" y="' + (y0 + chH - 22) + '" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">⚙ 下钻单机工艺 →</text>',
          "    </g>"
        );
      }
    }

    /* Right Column: Pump Stations & Manifold (B1) */
    if (pumps.length === 0) {
      nodesSvg.push(
        '    <rect x="890" y="218" width="276" height="120" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border)" stroke-dasharray="4 4"/>',
        '    <text x="1028" y="282" text-anchor="middle" fill="var(--sc-text-dim)" font-size="12">该楼栋暂无冷冻水泵站</text>'
      );
    } else {
      var psH = pumps.length === 1 ? 186 : 144;
      var psGap = 16;
      var psStartY = 200;
      for (var s = 0; s < Math.min(pumps.length, 2); s++) {
        var ps = pumps[s];
        var psp = ps.points || {};
        var r1 = numVal(psp, "pump_1_run", 0) >= 0.5;
        var r2 = numVal(psp, "pump_2_run", 0) >= 0.5;
        var r3 = numVal(psp, "pump_3_run", 0) >= 0.5;
        var pCnt = (r1 ? 1 : 0) + (r2 ? 1 : 0) + (r3 ? 1 : 0);
        var pFault = numVal(psp, "fault", 0) >= 0.5;
        var psCol = pFault ? "var(--sc-red)" : pCnt > 0 ? "var(--sc-green)" : "var(--sc-slate)";
        var py = psStartY + s * (psH + psGap);
        nodesSvg.push(
          '    <g class="scada-ctrl-hit" data-device-id="' + ps.id + '" role="button" tabindex="0" pointer-events="all">',
          '      <rect class="scada-ctrl-box" x="890" y="' + py + '" width="276" height="' + psH + '" rx="9" fill="var(--sc-card-svg)" stroke="' + psCol + '" stroke-width="1.8"/>',
          '      <circle cx="932" cy="' + (py + 62) + '" r="28" fill="var(--sc-panel)" stroke="' + psCol + '" stroke-width="2.2"/>',
          svgImpeller(932, py + 62, 20, "pl-ps-imp-" + ps.id, "var(--sc-green)", pCnt > 0 && !pFault),
          '      <text x="972" y="' + (py + 32) + '" fill="var(--sc-text)" font-size="13.5" font-weight="700">' + escHtml(ps.name) + "</text>",
          '      <text x="1152" y="' + (py + 32) + '" text-anchor="end" fill="' + psCol + '" font-size="11" font-weight="700">' + pCnt + "台运行</text>",
          '      <text x="972" y="' + (py + 56) + '" fill="var(--sc-text-sub)" font-size="11">压差 <tspan class="scada-num" fill="var(--sc-cyan)">' + fmtVal(psp.diff_press, "--") + ' MPa</tspan> · ' + fmtVal(psp.freq_fb, "--") + " Hz</text>",
          '      <text x="972" y="' + (py + 78) + '" fill="var(--sc-text-sub)" font-size="11">流量 <tspan class="scada-num" fill="var(--sc-green)">' + fmtVal(psp.flow_rate, "--") + " m³/h</tspan></text>",
          '      <circle cx="980" cy="' + (py + 102) + '" r="5" fill="' + (r1 ? "var(--sc-green)" : "var(--sc-slate)") + '"/><text x="990" y="' + (py + 106) + '" fill="var(--sc-text-sub)" font-size="10">1#</text>',
          '      <circle cx="1024" cy="' + (py + 102) + '" r="5" fill="' + (r2 ? "var(--sc-green)" : "var(--sc-slate)") + '"/><text x="1034" y="' + (py + 106) + '" fill="var(--sc-text-sub)" font-size="10">2#</text>',
          '      <circle cx="1068" cy="' + (py + 102) + '" r="5" fill="' + (r3 ? "var(--sc-green)" : "var(--sc-slate)") + '"/><text x="1078" y="' + (py + 106) + '" fill="var(--sc-text-sub)" font-size="10">3#</text>',
          '      <rect x="972" y="' + (py + psH - 36) + '" width="124" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.1"/>',
          '      <text x="1034" y="' + (py + psH - 21) + '" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">点击下钻 L3 →</text>',
          "    </g>"
        );
      }
    }

    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="chiller_plant" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="冷站群控总图">',
      svgDefs(),

      /* Header Bar */
      '  <g id="pl-header">',
      '    <rect x="16" y="10" width="1168" height="44" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <circle cx="36" cy="32" r="5.5" fill="var(--sc-cyan)"/>',
      '    <text x="52" y="37" fill="var(--sc-text)" font-size="15.5" font-weight="700">' + bCode + '栋 · L2 制冷机房群控总图 CHILLER PLANT</text>',
      '    <text x="1168" y="36" text-anchor="end" fill="var(--sc-text-sub)" font-size="11.5">点击任意冷却塔 / 冰机 / 水泵组节点下钻至 L3 单机精细工艺图</text>',
      "  </g>",

      /* Top 4 Plant KPI Cards */
      '  <g id="pl-kpis">',
      '    <rect x="16" y="64" width="282" height="70" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="32" y="86" fill="var(--sc-text-sub)" font-size="11" font-weight="700">冷站总实时功率 TOTAL POWER</text>',
      '    <text data-bind="pl-total-pwr" class="scada-num" x="32" y="120" fill="var(--sc-cyan)" font-size="25" font-weight="700">' + fmtNum(d.total_power_kw, 1) + ' <tspan font-size="13" fill="var(--sc-text-sub)">kW</tspan></text>',

      '    <rect x="312" y="64" width="282" height="70" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="328" y="86" fill="var(--sc-text-sub)" font-size="11" font-weight="700">综合能效比 SYSTEM COP</text>',
      '    <text data-bind="pl-avg-cop" class="scada-num" x="328" y="120" fill="var(--sc-green)" font-size="25" font-weight="700">' + fmtNum(d.avg_cop, 2) + "</text>",

      '    <rect x="608" y="64" width="282" height="70" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="624" y="86" fill="var(--sc-text-sub)" font-size="11" font-weight="700">冷冻水供 / 回水温 CHW</text>',
      '    <text data-bind="pl-chw-t" class="scada-num" x="624" y="120" fill="var(--sc-cyan)" font-size="23" font-weight="700">' + fmtNum(d.chw_supply_t, 1) + " / " + fmtNum(d.chw_return_t, 1) + ' <tspan font-size="13" fill="var(--sc-text-sub)">℃</tspan></text>',

      '    <rect x="904" y="64" width="280" height="70" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="920" y="86" fill="var(--sc-text-sub)" font-size="11" font-weight="700">冷却水供 / 回水温 CW</text>',
      '    <text data-bind="pl-cw-t" class="scada-num" x="920" y="120" fill="var(--sc-amber)" font-size="23" font-weight="700">' + fmtNum(d.cw_supply_t, 1) + " / " + fmtNum(d.cw_return_t, 1) + ' <tspan font-size="13" fill="var(--sc-text-sub)">℃</tspan></text>',
      "  </g>",

      /* Central Hydraulic Loop Frame */
      '  <g id="pl-network">',
      '    <rect x="16" y="146" width="1168" height="400" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.3"/>',
      '    <text x="172" y="172" text-anchor="middle" fill="var(--sc-amber)" font-size="12" font-weight="700">RF · 冷却塔群 COOLING TOWERS</text>',
      '    <text x="600" y="172" text-anchor="middle" fill="var(--sc-cyan)" font-size="12" font-weight="700">B1 · 冷水机组主体 CHILLERS</text>',
      '    <text x="1028" y="172" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">B1 · 冷冻水泵组与分集水器</text>',

      /* CW Closed Loop Pipes (Cooling Tower <-> Chiller) */
      '    <polyline class="scada-flow-line" data-active="' + cwFlowActive + '" points="406,272 356,272 356,232 314,232" fill="none" stroke="var(--sc-amber)" stroke-width="3.4" marker-end="url(#hpArrAmber)"/>',
      '    <polyline class="scada-flow-line" data-active="' + cwFlowActive + '" points="310,318 356,318 356,348 402,348" fill="none" stroke="var(--sc-cyan)" stroke-width="3.4" marker-end="url(#hpArrCyan)"/>',
      '    <text x="356" y="218" text-anchor="middle" fill="var(--sc-amber)" font-size="10.5" font-weight="700">冷却回水</text>',
      '    <text x="356" y="370" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">冷却供水</text>',

      /* CHW Closed Loop Pipes (Chiller <-> Pump Station) */
      '    <polyline class="scada-flow-line" data-active="' + chwFlowActive + '" points="794,272 842,272 842,248 886,248" fill="none" stroke="var(--sc-cyan)" stroke-width="3.6" marker-end="url(#hpArrCyan)"/>',
      '    <polyline class="scada-flow-line" data-active="' + chwFlowActive + '" points="890,342 842,342 842,356 798,356" fill="none" stroke="var(--sc-green)" stroke-width="3.2" marker-end="url(#hpArrGreen)"/>',
      '    <text x="842" y="234" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">冷冻供水</text>',
      '    <text x="842" y="376" text-anchor="middle" fill="var(--sc-green)" font-size="10.5" font-weight="700">冷冻回水</text>',

      /* Bottom Manifold Bar */
      '    <rect x="890" y="424" width="276" height="96" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="1028" y="448" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">分 / 集水器母管 MANIFOLD</text>',
      '    <rect x="912" y="460" width="232" height="14" rx="7" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text x="1028" y="471" text-anchor="middle" fill="var(--sc-cyan)" font-size="9.5" font-weight="700">供水母管 → 至各楼层 AHU / MAU / AH 末端</text>',
      '    <rect x="912" y="484" width="232" height="14" rx="7" fill="var(--sc-green-soft)" stroke="var(--sc-green)" stroke-width="1.2"/>',
      '    <text x="1028" y="495" text-anchor="middle" fill="var(--sc-green)" font-size="9.5" font-weight="700">回水母管 ← 来自各楼层空调末端回水</text>',

      /* Dynamic Clickable Device Nodes */
      nodesSvg.join("\n"),
      "  </g>",
      "</svg>"
    ].join("\n");
  }

  /* -------------------- Registry & Event Delegation -------------------- */

  var TEMPLATE_BUILDERS = {
    ah: { build: tplAh, update: updAh },
    mau: { build: tplMau, update: updMau },
    exhaust_scrubber: { build: tplExhaustScrubber, update: updExhaustScrubber },
    chiller: { build: tplChiller, update: updChiller },
    heat_pump: { build: tplHeatPump, update: updHeatPump },
    cooling_tower: { build: tplCoolingTower, update: updCoolingTower },
    pump_station: { build: tplPumpStation, update: updPumpStation }
  };

  function ensureDelegatedEvents(container) {
    if (!container || container._qecsHvacDelegatedBound) return;
    container._qecsHvacDelegatedBound = true;

    var activate = function (ev) {
      if (container._qecsHvacMode === "chiller_plant") {
        var devHit = findHitEl(ev.target, container, "data-device-id");
        if (!devHit) return;
        var devId = Number(devHit.getAttribute("data-device-id"));
        var handlers = container._qecsPlantHandlers || {};
        if (!isNaN(devId) && typeof handlers.onSelectDevice === "function") {
          ev.stopPropagation();
          handlers.onSelectDevice(devId);
        }
        return;
      }

      var roleHit = findHitEl(ev.target, container, "data-role");
      if (!roleHit) return;
      var role = roleHit.getAttribute("data-role");
      var pt = resolvePointByRole(container._qecsLatestData, role);
      var cb = container._qecsOnSelectControl;
      if (pt && typeof cb === "function") {
        ev.stopPropagation();
        cb(pt);
      }
    };

    container.addEventListener("click", activate);
    container.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") {
        var attr = container._qecsHvacMode === "chiller_plant" ? "data-device-id" : "data-role";
        if (findHitEl(ev.target, container, attr)) {
          ev.preventDefault();
          activate(ev);
        }
      }
    });
  }

  function supports(equipmentType) {
    return Boolean(equipmentType && SUPPORTED_TYPES[String(equipmentType)]);
  }

  function render(container, deviceData, onSelectControl) {
    if (!container) return;
    var eqType = getEqType(deviceData);
    var entry = TEMPLATE_BUILDERS[eqType];
    if (!entry) return;

    container.innerHTML = entry.build();
    container._qecsHvacMode = "device";
    container._qecsHvacType = eqType;
    container._qecsLatestData = deviceData;
    container._qecsOnSelectControl = onSelectControl;
    ensureDelegatedEvents(container);
    var svg = container.querySelector(".scada-hvac-svg");
    if (svg) {
      entry.update(svg, deviceData);
    }
  }

  function update(container, deviceData) {
    if (!container || !deviceData) return;
    var eqType = getEqType(deviceData);
    var entry = TEMPLATE_BUILDERS[eqType];
    if (!entry) return;

    var svg = container.querySelector(".scada-hvac-svg");
    if (!svg || svg.getAttribute("data-eq-type") !== eqType) {
      render(container, deviceData, container._qecsOnSelectControl);
      return;
    }

    entry.update(svg, deviceData);
    container._qecsLatestData = deviceData;
  }

  function renderChillerPlant(container, plantData, handlers) {
    if (!container) return;
    container._qecsHvacMode = "chiller_plant";
    container._qecsPlantData = plantData;
    container._qecsPlantHandlers = handlers || {};
    container.innerHTML = buildPlantSvg(plantData);
    ensureDelegatedEvents(container);
  }

  function updateChillerPlant(container, plantData) {
    if (!container || !plantData) return;
    renderChillerPlant(container, plantData, container._qecsPlantHandlers);
  }

  window.QecsHvacTemplates = {
    supports: supports,
    render: render,
    update: update,
    renderChillerPlant: renderChillerPlant,
    updateChillerPlant: updateChillerPlant
  };
})();
