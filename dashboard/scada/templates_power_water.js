/* QECS Power, Water, Gas, Safety & Air-Station SVG Templates (Zero-Build Vanilla JS IIFE)
 * Realistic 2.5D Industrial Digital-Twin visual language compatible with dark & light SCADA themes
 * Exports window.QecsPowerWaterTemplates:
 *   - supports(equipmentType)
 *   - render(container, deviceData, onSelectControl)
 *   - update(container, deviceData)
 *   - renderAirStation(container, data, handlers)
 *   - updateAirStation(container, data)
 *   - renderArchitectureSvg(archData)
 */
(function () {
  "use strict";

  var SUPPORTED_TYPES = {
    air_compressor: true,
    vacuum_pump: true,
    gas_station: true,
    pure_water: true,
    wastewater: true,
    safety_monitor: true,
    power_dist: true,
    ups_generator: true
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

  function boolVal(points, role) {
    return numVal(points, role, 0) >= 0.5;
  }

  function clamp(v, lo, hi) {
    if (isNaN(v)) return lo;
    return Math.max(lo, Math.min(hi, v));
  }

  function getEqType(deviceData) {
    if (!deviceData) return "";
    if (deviceData.equipment_type) return String(deviceData.equipment_type);
    if (deviceData.device && deviceData.device.equipment_type) {
      return String(deviceData.device.equipment_type);
    }
    return "";
  }

  function getDeviceName(deviceData, fallback) {
    if (!deviceData) return fallback || "";
    if (deviceData.name) return String(deviceData.name);
    if (deviceData.device && deviceData.device.name) return String(deviceData.device.name);
    return fallback || "";
  }

  function getSparkSamples(deviceData, role) {
    if (!deviceData) return [];
    if (deviceData.sparklines && Array.isArray(deviceData.sparklines[role])) {
      return deviceData.sparklines[role];
    }
    var pt = deviceData.points && deviceData.points[role];
    if (pt && Array.isArray(pt.history)) return pt.history;
    if (pt && Array.isArray(pt.samples)) return pt.samples;
    return [];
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
    if (el) el.setAttribute(attr, String(val));
  }

  function setAttrAll(root, bind, attr, val) {
    var list = root.querySelectorAll('[data-bind="' + bind + '"]');
    for (var i = 0; i < list.length; i++) {
      list[i].setAttribute(attr, String(val));
    }
  }

  function setSpark(root, prefix, samples, x, y, w, h) {
    var sp = buildSparklinePath(samples, x, y, w, h);
    setAttr(root, prefix + "-line", "d", sp.line);
    setAttr(root, prefix + "-area", "d", sp.area);
  }

  function setTankLevel(root, prefix, pct, topY, maxH, x, w) {
    var p = clamp(pct, 0, 100) / 100;
    var h = Math.max(2, p * maxH);
    var y = topY + (maxH - h);
    setAttr(root, prefix + "-fill", "y", y.toFixed(1));
    setAttr(root, prefix + "-fill", "height", h.toFixed(1));
    var wave = root.querySelector('[data-bind="' + prefix + '-wave"]');
    if (wave && x !== undefined && w !== undefined) {
      var mid = x + w * 0.5;
      var q1 = x + w * 0.25;
      var q3 = x + w * 0.75;
      var d =
        "M " + x.toFixed(1) + "," + y.toFixed(1) +
        " Q " + q1.toFixed(1) + "," + (y - 3).toFixed(1) + " " + mid.toFixed(1) + "," + y.toFixed(1) +
        " T " + (x + w).toFixed(1) + "," + y.toFixed(1);
      wave.setAttribute("d", d);
      wave.setAttribute("opacity", p > 0.03 ? "0.95" : "0");
    }
  }

  function setGaugeNeedle(root, prefix, val, min, max, cx, cy) {
    var ratio = clamp((val - min) / (max - min || 1), 0, 1);
    var deg = -130 + ratio * 260;
    setAttr(root, prefix + "-needle", "transform", "rotate(" + deg.toFixed(1) + " " + cx + " " + cy + ")");
  }

  function setBarWidth(root, bind, val, maxVal, maxW, warnRatio, alarmRatio) {
    var r = clamp(val / (maxVal || 1), 0, 1);
    var w = Math.max(2, r * maxW);
    var el = root.querySelector('[data-bind="' + bind + '"]');
    if (!el) return;
    el.setAttribute("width", w.toFixed(1));
    if (alarmRatio && r >= alarmRatio) {
      el.setAttribute("fill", "var(--sc-red)");
    } else if (warnRatio && r >= warnRatio) {
      el.setAttribute("fill", "var(--sc-amber)");
    } else {
      el.setAttribute("fill", el.getAttribute("data-base-fill") || "var(--sc-cyan)");
    }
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

  function fmtBytes(bytes) {
    var n = Number(bytes || 0);
    if (isNaN(n) || n <= 0) return "0 B";
    if (n < 1024) return n + " B";
    if (n < 1048576) return (n / 1024).toFixed(1) + " KB";
    return (n / 1048576).toFixed(2) + " MB";
  }

  /* -------------------- Shared 2.5D Industrial SVG Defs & Primitives -------------------- */

  function svgDefs() {
    return [
      "  <defs>",
      "    <style>",
      "      @keyframes pw-bubble-rise { 0% { transform: translateY(0); opacity: 0.85; } 100% { transform: translateY(-48px); opacity: 0.05; } }",
      "      @keyframes pw-pulse { 0%,100% { opacity: 0.95; } 50% { opacity: 0.35; } }",
      "      .pw-bubbles[data-active='1'] circle { animation: pw-bubble-rise 1.9s ease-in infinite; }",
      "      .pw-bubbles[data-active='0'] { opacity: 0.08; }",
      "      .pw-blink[data-alarm='1'] { animation: pw-pulse 0.95s ease-in-out infinite; }",
      "      @media (prefers-reduced-motion: reduce) { .pw-bubbles circle, .pw-blink { animation: none !important; } }",
      "    </style>",
      /* Realistic Metallic & Enclosure Gradients */
      '    <linearGradient id="pwSteelH" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#334155"/>',
      '      <stop offset="22%" stop-color="#94A3B8"/>',
      '      <stop offset="40%" stop-color="#CBD5E1"/>',
      '      <stop offset="68%" stop-color="#64748B"/>',
      '      <stop offset="100%" stop-color="#1E293B"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwSteelV" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#475569"/>',
      '      <stop offset="24%" stop-color="#CBD5E1"/>',
      '      <stop offset="45%" stop-color="#94A3B8"/>',
      '      <stop offset="78%" stop-color="#475569"/>',
      '      <stop offset="100%" stop-color="#1E293B"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwDarkMetalV" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#334155"/>',
      '      <stop offset="35%" stop-color="#1E293B"/>',
      '      <stop offset="100%" stop-color="#0F172A"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwBlueBody" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#1D4ED8"/>',
      '      <stop offset="22%" stop-color="#2563EB"/>',
      '      <stop offset="65%" stop-color="#1E3A8A"/>',
      '      <stop offset="100%" stop-color="#0F172A"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwTankCyanH" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#0C4A6E"/>',
      '      <stop offset="25%" stop-color="#0284C7"/>',
      '      <stop offset="45%" stop-color="#38BDF8"/>',
      '      <stop offset="75%" stop-color="#0369A1"/>',
      '      <stop offset="100%" stop-color="#082F49"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwTankGreenH" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#14532D"/>',
      '      <stop offset="26%" stop-color="#16A34A"/>',
      '      <stop offset="46%" stop-color="#4ADE80"/>',
      '      <stop offset="76%" stop-color="#15803D"/>',
      '      <stop offset="100%" stop-color="#052E16"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwTankAmberH" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#78350F"/>',
      '      <stop offset="28%" stop-color="#D97706"/>',
      '      <stop offset="46%" stop-color="#FCD34D"/>',
      '      <stop offset="78%" stop-color="#B45309"/>',
      '      <stop offset="100%" stop-color="#451A03"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwVesselFrp" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#64748B"/>',
      '      <stop offset="24%" stop-color="#F1F5F9"/>',
      '      <stop offset="48%" stop-color="#CBD5E1"/>',
      '      <stop offset="82%" stop-color="#64748B"/>',
      '      <stop offset="100%" stop-color="#334155"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwCopperH" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#7C2D12"/>',
      '      <stop offset="28%" stop-color="#EA580C"/>',
      '      <stop offset="46%" stop-color="#FDBA74"/>',
      '      <stop offset="76%" stop-color="#C2410C"/>',
      '      <stop offset="100%" stop-color="#431407"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwYellowGen" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#FBBF24"/>',
      '      <stop offset="35%" stop-color="#D97706"/>',
      '      <stop offset="100%" stop-color="#78350F"/>',
      "    </linearGradient>",
      /* Fluids & Glass */
      '    <linearGradient id="pwWaterBlue" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.78"/>',
      '      <stop offset="100%" stop-color="#0369A1" stop-opacity="0.92"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwRawWater" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0EA5E9" stop-opacity="0.62"/>',
      '      <stop offset="100%" stop-color="#1E3A5F" stop-opacity="0.88"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwWasteWater" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#D97706" stop-opacity="0.62"/>',
      '      <stop offset="100%" stop-color="#78350F" stop-opacity="0.88"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwBioWater" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#14B8A6" stop-opacity="0.65"/>',
      '      <stop offset="100%" stop-color="#0F766E" stop-opacity="0.90"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwOilAmber" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#FBBF24" stop-opacity="0.85"/>',
      '      <stop offset="100%" stop-color="#B45309" stop-opacity="0.95"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwUvGlow" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#6D28D9"/>',
      '      <stop offset="50%" stop-color="#C084FC"/>',
      '      <stop offset="100%" stop-color="#6D28D9"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwGlass" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.24"/>',
      '      <stop offset="28%" stop-color="#FFFFFF" stop-opacity="0.06"/>',
      '      <stop offset="78%" stop-color="#FFFFFF" stop-opacity="0.02"/>',
      '      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.16"/>',
      "    </linearGradient>",
      /* Sparkline Area Gradients */
      '    <linearGradient id="pwSparkCyan" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.34"/>',
      '      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.0"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwSparkGreen" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#4ADE80" stop-opacity="0.32"/>',
      '      <stop offset="100%" stop-color="#4ADE80" stop-opacity="0.0"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwSparkAmber" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#FBBF24" stop-opacity="0.32"/>',
      '      <stop offset="100%" stop-color="#FBBF24" stop-opacity="0.0"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwSparkPurple" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#A855F7" stop-opacity="0.34"/>',
      '      <stop offset="100%" stop-color="#A855F7" stop-opacity="0.0"/>',
      "    </linearGradient>",
      /* Filters & Markers */
      '    <filter id="pwShadow" x="-12%" y="-12%" width="128%" height="132%">',
      '      <feDropShadow dx="0" dy="5" stdDeviation="4" flood-color="#020617" flood-opacity="0.42"/>',
      "    </filter>",
      '    <filter id="pwGlowPurple" x="-30%" y="-30%" width="160%" height="160%">',
      '      <feGaussianBlur stdDeviation="4" result="blur"/>',
      '      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>',
      "    </filter>",
      '    <marker id="pwArrCyan" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 0 1 L 8 5 L 0 9 z" fill="#38BDF8"/>',
      "    </marker>",
      '    <marker id="pwArrGreen" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 0 1 L 8 5 L 0 9 z" fill="#4ADE80"/>',
      "    </marker>",
      '    <marker id="pwArrAmber" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 0 1 L 8 5 L 0 9 z" fill="#FBBF24"/>',
      "    </marker>",
      "  </defs>"
    ].join("\n");
  }

  function svgHeaderBar(title, subtitle, extraRightSvg) {
    return [
      '  <g id="pw-header">',
      '    <rect x="14" y="10" width="1172" height="44" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <rect x="24" y="19" width="5" height="26" rx="2.5" fill="var(--sc-cyan)"/>',
      '    <text data-bind="dev-name" x="38" y="32" fill="var(--sc-text)" font-size="15" font-weight="700">' + escHtml(title) + "</text>",
      '    <text x="38" y="47" fill="var(--sc-text-dim)" font-size="10.5">' + escHtml(subtitle) + "</text>",
      extraRightSvg || [
        '    <rect data-bind="hdr-run-bg" x="894" y="19" width="84" height="26" rx="13" fill="var(--sc-green-soft)" stroke="var(--sc-green)" stroke-width="1.2"/>',
        '    <circle data-bind="hdr-run-dot" cx="910" cy="32" r="4.5" fill="var(--sc-green)"/>',
        '    <text data-bind="hdr-run-txt" x="922" y="36" fill="var(--sc-green)" font-size="11.5" font-weight="700">运行中</text>',
        '    <rect data-bind="hdr-rem-bg" x="988" y="19" width="86" height="26" rx="13" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
        '    <text data-bind="hdr-rem-txt" x="1031" y="36" text-anchor="middle" fill="var(--sc-cyan)" font-size="11.5" font-weight="700">远程可控</text>',
        '    <rect data-bind="hdr-flt-bg" x="1084" y="19" width="88" height="26" rx="13" fill="var(--sc-panel-2)" stroke="var(--sc-border)" stroke-width="1.2"/>',
        '    <text data-bind="hdr-flt-txt" x="1128" y="36" text-anchor="middle" fill="var(--sc-text-dim)" font-size="11.5" font-weight="700">无故障</text>'
      ].join("\n"),
      "  </g>"
    ].join("\n");
  }

  function updateHeaderStatus(svg, deviceData, runRole) {
    var pts = (deviceData && deviceData.points) || {};
    var name = getDeviceName(deviceData, "");
    if (name) setText(svg, "dev-name", name);

    var isRun = runRole ? boolVal(pts, runRole) : boolVal(pts, "run");
    var isRemote = pts.remote ? boolVal(pts, "remote") : true;
    var isFault = boolVal(pts, "fault") || boolVal(pts, "trip_fault") || boolVal(pts, "gen_fault");

    setAttr(svg, "hdr-run-bg", "fill", isRun ? "var(--sc-green-soft)" : "var(--sc-panel-2)");
    setAttr(svg, "hdr-run-bg", "stroke", isRun ? "var(--sc-green)" : "var(--sc-border)");
    setAttr(svg, "hdr-run-dot", "fill", isRun ? "var(--sc-green)" : "var(--sc-slate)");
    setAttr(svg, "hdr-run-txt", "fill", isRun ? "var(--sc-green)" : "var(--sc-text-dim)");
    setText(svg, "hdr-run-txt", isRun ? "运行中" : "已停机");

    setAttr(svg, "hdr-rem-bg", "fill", isRemote ? "var(--sc-cyan-soft)" : "var(--sc-amber-soft)");
    setAttr(svg, "hdr-rem-bg", "stroke", isRemote ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "hdr-rem-txt", "fill", isRemote ? "var(--sc-cyan)" : "var(--sc-amber)");
    setText(svg, "hdr-rem-txt", isRemote ? "远程可控" : "就地锁定");

    setAttr(svg, "hdr-flt-bg", "fill", isFault ? "var(--sc-red-soft)" : "var(--sc-panel-2)");
    setAttr(svg, "hdr-flt-bg", "stroke", isFault ? "var(--sc-red)" : "var(--sc-border)");
    setAttr(svg, "hdr-flt-txt", "fill", isFault ? "var(--sc-red)" : "var(--sc-text-dim)");
    setText(svg, "hdr-flt-txt", isFault ? "故障告警" : "无故障");
  }

  function pipe3D(points, opts) {
    var o = opts || {};
    var width = o.width || 10;
    var wall = o.wall || "#1E293B";
    var core = o.core || "#475569";
    var flow = o.flow || "#38BDF8";
    var bind = o.bind ? ' data-bind="' + o.bind + '"' : "";
    var active = o.active === false ? "0" : "1";
    var marker = o.marker ? ' marker-end="url(#' + o.marker + ')"' : "";
    return [
      '    <polyline points="' + points + '" fill="none" stroke="' + wall + '" stroke-width="' + (width + 2) + '" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <polyline points="' + points + '" fill="none" stroke="' + core + '" stroke-width="' + width + '" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <polyline points="' + points + '" fill="none" stroke="#FFFFFF" stroke-opacity="0.18" stroke-width="' + Math.max(2, width * 0.25) + '" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <polyline class="scada-flow-line"' + bind + ' data-active="' + active + '" points="' + points + '" fill="none" stroke="' + flow + '" stroke-width="' + Math.max(2.6, width * 0.36) + '" stroke-linecap="round" stroke-linejoin="round"' + marker + "/>"
    ].join("\n");
  }

  function flange(cx, cy, vertical) {
    if (vertical) {
      return [
        '    <rect x="' + (cx - 10) + '" y="' + (cy - 3) + '" width="20" height="6" rx="1.5" fill="url(#pwSteelH)" stroke="#1E293B" stroke-width="0.9"/>',
        '    <circle cx="' + (cx - 6) + '" cy="' + cy + '" r="1.2" fill="#0F172A"/>',
        '    <circle cx="' + (cx + 6) + '" cy="' + cy + '" r="1.2" fill="#0F172A"/>'
      ].join("\n");
    }
    return [
      '    <rect x="' + (cx - 3) + '" y="' + (cy - 10) + '" width="6" height="20" rx="1.5" fill="url(#pwSteelV)" stroke="#1E293B" stroke-width="0.9"/>',
      '    <circle cx="' + cx + '" cy="' + (cy - 6) + '" r="1.2" fill="#0F172A"/>',
      '    <circle cx="' + cx + '" cy="' + (cy + 6) + '" r="1.2" fill="#0F172A"/>'
    ].join("\n");
  }

  function pump3D(cx, cy, r, bindPrefix, label, role) {
    var hitOpen = role
      ? '  <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="' + role + '">'
      : "  <g>";
    var b = r * 0.58;
    return [
      hitOpen,
      /* Base plate */
      '    <rect x="' + (cx - r - 6) + '" y="' + (cy + r - 2) + '" width="' + (r * 2 + 12) + '" height="7" rx="2" fill="url(#pwDarkMetalV)" stroke="#475569" stroke-width="0.9"/>',
      /* Discharge nozzle */
      '    <rect x="' + (cx - 6) + '" y="' + (cy - r - 8) + '" width="12" height="12" rx="1.5" fill="url(#pwSteelH)" stroke="#1E293B" stroke-width="0.9"/>',
      /* Motor housing with cooling ribs */
      '    <rect x="' + (cx - r - 12) + '" y="' + (cy - r * 0.65) + '" width="' + (r * 0.85) + '" height="' + (r * 1.3) + '" rx="4" fill="url(#pwBlueBody)" stroke="#60A5FA" stroke-width="0.9"/>',
      '    <line x1="' + (cx - r - 10) + '" y1="' + (cy - r * 0.3) + '" x2="' + (cx - r + 2) + '" y2="' + (cy - r * 0.3) + '" stroke="#93C5FD" stroke-opacity="0.45" stroke-width="1.2"/>',
      '    <line x1="' + (cx - r - 10) + '" y1="' + cy + '" x2="' + (cx - r + 2) + '" y2="' + cy + '" stroke="#93C5FD" stroke-opacity="0.45" stroke-width="1.2"/>',
      '    <line x1="' + (cx - r - 10) + '" y1="' + (cy + r * 0.3) + '" x2="' + (cx - r + 2) + '" y2="' + (cy + r * 0.3) + '" stroke="#93C5FD" stroke-opacity="0.45" stroke-width="1.2"/>',
      /* Volute casing */
      '    <circle class="scada-ctrl-box" data-bind="' + bindPrefix + '-ring" cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="url(#pwSteelV)" stroke="#64748B" stroke-width="2" filter="url(#pwShadow)"/>',
      '    <circle cx="' + cx + '" cy="' + cy + '" r="' + (r - 4) + '" fill="#0F172A" stroke="#334155" stroke-width="1"/>',
      /* Spinning Impeller */
      '    <g class="scada-impeller" data-bind="' + bindPrefix + '-imp" data-running="1">',
      '      <line x1="' + (cx - b) + '" y1="' + cy + '" x2="' + (cx + b) + '" y2="' + cy + '" stroke="#38BDF8" stroke-width="2.6" stroke-linecap="round"/>',
      '      <line x1="' + cx + '" y1="' + (cy - b) + '" x2="' + cx + '" y2="' + (cy + b) + '" stroke="#38BDF8" stroke-width="2.6" stroke-linecap="round"/>',
      '      <line x1="' + (cx - b * 0.72) + '" y1="' + (cy - b * 0.72) + '" x2="' + (cx + b * 0.72) + '" y2="' + (cy + b * 0.72) + '" stroke="#7DD3FC" stroke-width="2" stroke-linecap="round"/>',
      '      <line x1="' + (cx + b * 0.72) + '" y1="' + (cy - b * 0.72) + '" x2="' + (cx - b * 0.72) + '" y2="' + (cy + b * 0.72) + '" stroke="#7DD3FC" stroke-width="2" stroke-linecap="round"/>',
      '      <circle cx="' + cx + '" cy="' + cy + '" r="4" fill="#CBD5E1"/>',
      "    </g>",
      label ? '    <text x="' + cx + '" y="' + (cy + r + 18) + '" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5" font-weight="700">' + escHtml(label) + "</text>" : "",
      "  </g>"
    ].join("\n");
  }

  function gaugeDial(cx, cy, r, bindPrefix, label, unit, minLabel, maxLabel) {
    return [
      "  <g>",
      '    <circle cx="' + cx + '" cy="' + cy + '" r="' + (r + 3) + '" fill="url(#pwSteelV)" stroke="#334155" stroke-width="1.2" filter="url(#pwShadow)"/>',
      '    <circle cx="' + cx + '" cy="' + cy + '" r="' + (r - 1) + '" fill="#0B1220" stroke="#475569" stroke-width="1"/>',
      '    <path d="M ' + (cx - r * 0.72).toFixed(1) + "," + (cy + r * 0.48).toFixed(1) + " A " + (r * 0.84).toFixed(1) + "," + (r * 0.84).toFixed(1) + " 0 1 1 " + (cx + r * 0.72).toFixed(1) + "," + (cy + r * 0.48).toFixed(1) + '" fill="none" stroke="#334155" stroke-width="3.5" stroke-linecap="round"/>',
      '    <path d="M ' + (cx - r * 0.72).toFixed(1) + "," + (cy + r * 0.48).toFixed(1) + " A " + (r * 0.84).toFixed(1) + "," + (r * 0.84).toFixed(1) + " 0 0 1 " + (cx + r * 0.48).toFixed(1) + "," + (cy - r * 0.68).toFixed(1) + '" fill="none" stroke="#38BDF8" stroke-width="2.2" stroke-linecap="round"/>',
      '    <g data-bind="' + bindPrefix + '-needle" transform="rotate(0 ' + cx + " " + cy + ')">',
      '      <polygon points="' + (cx - 2) + "," + (cy + 4) + " " + (cx + 2) + "," + (cy + 4) + " " + cx + "," + (cy - r * 0.72) + '" fill="#F87171"/>',
      "    </g>",
      '    <circle cx="' + cx + '" cy="' + cy + '" r="4" fill="#CBD5E1" stroke="#0F172A" stroke-width="1"/>',
      minLabel ? '    <text x="' + (cx - r * 0.62) + '" y="' + (cy + r * 0.68) + '" text-anchor="middle" fill="#94A3B8" font-size="8">' + escHtml(minLabel) + "</text>" : "",
      maxLabel ? '    <text x="' + (cx + r * 0.62) + '" y="' + (cy + r * 0.68) + '" text-anchor="middle" fill="#94A3B8" font-size="8">' + escHtml(maxLabel) + "</text>" : "",
      '    <text data-bind="' + bindPrefix + '-val" class="scada-num" x="' + cx + '" y="' + (cy + r * 0.42) + '" text-anchor="middle" fill="#38BDF8" font-size="11.5" font-weight="700">--</text>',
      '    <text x="' + cx + '" y="' + (cy + r + 15) + '" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5" font-weight="700">' + escHtml(label) + (unit ? " (" + escHtml(unit) + ")" : "") + "</text>",
      "  </g>"
    ].join("\n");
  }

  function ctrlPill(x, y, w, h, role, label, bindVal, accent) {
    var stroke = accent === "danger" ? "var(--sc-red)" : (accent === "amber" ? "var(--sc-amber)" : "var(--sc-cyan)");
    var fill = accent === "danger" ? "var(--sc-red-soft)" : (accent === "amber" ? "var(--sc-amber-soft)" : "var(--sc-cyan-soft)");
    return [
      '  <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="' + role + '">',
      '    <rect class="scada-ctrl-box" x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="' + Math.round(h / 2) + '" fill="' + fill + '" stroke="' + stroke + '" stroke-width="1.3"/>',
      '    <text x="' + (x + 12) + '" y="' + (y + Math.round(h * 0.63)) + '" fill="var(--sc-text)" font-size="11" font-weight="700">' + escHtml(label) + "</text>",
      '    <text data-bind="' + bindVal + '" class="scada-num" x="' + (x + w - 12) + '" y="' + (y + Math.round(h * 0.63)) + '" text-anchor="end" fill="' + stroke + '" font-size="11.5" font-weight="700">--</text>',
      "  </g>"
    ].join("\n");
  }

  function sparkBox(x, y, w, h, prefix, strokeColor, gradId) {
    return [
      '    <rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="4" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="0.8"/>',
      '    <path data-bind="' + prefix + '-area" d="" fill="url(#' + gradId + ')"/>',
      '    <path data-bind="' + prefix + '-line" d="" fill="none" stroke="' + strokeColor + '" stroke-width="1.6" stroke-linejoin="round"/>'
    ].join("\n");
  }

  function verticalVessel(x, y, w, h, opts) {
    var o = opts || {};
    var grad = o.grad || "pwSteelH";
    var rx = w / 2;
    var ry = Math.min(18, Math.round(w * 0.22));
    var bodyY = y + ry;
    var bodyH = h - ry * 2;
    var out = [
      '  <g filter="url(#pwShadow)">',
      /* Skirt / legs */
      '    <rect x="' + (x + 8) + '" y="' + (y + h - 8) + '" width="8" height="18" rx="1.5" fill="url(#pwDarkMetalV)" stroke="#475569" stroke-width="0.8"/>',
      '    <rect x="' + (x + w - 16) + '" y="' + (y + h - 8) + '" width="8" height="18" rx="1.5" fill="url(#pwDarkMetalV)" stroke="#475569" stroke-width="0.8"/>',
      '    <rect x="' + (x + 3) + '" y="' + (y + h + 8) + '" width="' + (w - 6) + '" height="4" rx="2" fill="#334155"/>',
      /* Bottom & Body & Top dome */
      '    <ellipse cx="' + (x + rx) + '" cy="' + (bodyY + bodyH) + '" rx="' + rx + '" ry="' + ry + '" fill="url(#' + grad + ')" stroke="#1E293B" stroke-width="1.2"/>',
      '    <rect x="' + x + '" y="' + bodyY + '" width="' + w + '" height="' + bodyH + '" fill="url(#' + grad + ')" stroke="#1E293B" stroke-width="1.2"/>',
      '    <ellipse cx="' + (x + rx) + '" cy="' + bodyY + '" rx="' + rx + '" ry="' + ry + '" fill="url(#' + grad + ')" stroke="#64748B" stroke-width="1.2"/>'
    ];
    if (o.bind) {
      var wx = x + Math.round(w * 0.14);
      var ww = Math.round(w * 0.72);
      var wy = bodyY + 10;
      var wh = Math.max(20, bodyH - 20);
      var clipId = "clip-" + o.bind;
      out.push('    <clipPath id="' + clipId + '"><rect x="' + wx + '" y="' + wy + '" width="' + ww + '" height="' + wh + '" rx="4"/></clipPath>');
      out.push('    <rect x="' + wx + '" y="' + wy + '" width="' + ww + '" height="' + wh + '" rx="4" fill="#0B1220" stroke="#475569" stroke-width="1"/>');
      out.push('    <g clip-path="url(#' + clipId + ')">');
      out.push('      <rect data-bind="' + o.bind + '-fill" x="' + wx + '" y="' + (wy + wh * 0.3) + '" width="' + ww + '" height="' + (wh * 0.7) + '" fill="url(#' + (o.fluidGrad || "pwWaterBlue") + ')"/>');
      out.push('      <path data-bind="' + o.bind + '-wave" d="" fill="none" stroke="#E0F2FE" stroke-width="1.6"/>');
      out.push("    </g>");
      out.push('    <rect x="' + wx + '" y="' + wy + '" width="' + ww + '" height="' + wh + '" rx="4" fill="url(#pwGlass)" pointer-events="none"/>');
    }
    if (o.label) {
      out.push('    <text x="' + (x + rx) + '" y="' + (y + h + 25) + '" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">' + escHtml(o.label) + "</text>");
    }
    out.push("  </g>");
    return out.join("\n");
  }

  /* ==================== 1. AIR COMPRESSOR (air_compressor) ==================== */

  function tplAirCompressor() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="air_compressor" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("螺杆式空气压缩机系统", "AIR COMPRESSOR · 螺杆主机 → 油气分离 → 后冷却 → 冷干机 → 储气罐"),

      /* Main Process Stage */
      '  <rect x="14" y="62" width="1172" height="316" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',

      /* 3D Piping Network */
      pipe3D("308,195 398,195", { width: 11, core: "#64748B", flow: "#FBBF24", bind: "ac-flow-hot", marker: "pwArrAmber" }),
      flange(342, 195, false),
      pipe3D("460,136 460,104 606,104 606,142", { width: 10, core: "#64748B", flow: "#FBBF24", bind: "ac-flow-hot2", marker: "pwArrAmber" }),
      pipe3D("668,210 762,210", { width: 10, core: "#475569", flow: "#38BDF8", bind: "ac-flow-cool", marker: "pwArrCyan" }),
      flange(712, 210, false),
      pipe3D("886,210 976,210", { width: 10, core: "#475569", flow: "#38BDF8", bind: "ac-flow-dry", marker: "pwArrCyan" }),
      flange(928, 210, false),
      pipe3D("1084,190 1168,190", { width: 11, core: "#334155", flow: "#4ADE80", bind: "ac-flow-out", marker: "pwArrGreen" }),
      '  <text x="1128" y="176" text-anchor="middle" fill="var(--sc-green)" font-size="10.5" font-weight="700">至供气母管</text>',

      /* 1. 2.5D Screw Air Compressor Cabinet */
      '  <g id="ac-cabinet" filter="url(#pwShadow)">',
      '    <polygon points="48,118 70,102 308,102 286,118" fill="#1E3A8A" stroke="#60A5FA" stroke-width="1"/>',
      '    <polygon points="286,118 308,102 308,306 286,322" fill="#0F172A" stroke="#334155" stroke-width="1"/>',
      '    <rect x="48" y="118" width="238" height="204" rx="5" fill="url(#pwBlueBody)" stroke="#60A5FA" stroke-width="1.3"/>',
      '    <rect x="40" y="322" width="256" height="12" rx="3" fill="url(#pwDarkMetalV)" stroke="#475569" stroke-width="1"/>',
      /* Control Display on Cabinet */
      '    <rect x="64" y="132" width="96" height="58" rx="4" fill="#0B1220" stroke="#38BDF8" stroke-width="1.1"/>',
      '    <text x="72" y="148" fill="#94A3B8" font-size="9.5" font-weight="700">PLC 主机控制器</text>',
      '    <text data-bind="ac-load-state" x="112" y="176" text-anchor="middle" fill="#4ADE80" font-size="14" font-weight="700">加载运行</text>',
      /* Cooling Louvers */
      '    <rect x="176" y="132" width="94" height="170" rx="4" fill="#0F172A" stroke="#334155" stroke-width="1"/>',
      '    <line x1="184" y1="146" x2="262" y2="146" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="158" x2="262" y2="158" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="170" x2="262" y2="170" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="182" x2="262" y2="182" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="194" x2="262" y2="194" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="206" x2="262" y2="206" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="218" x2="262" y2="218" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="230" x2="262" y2="230" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="242" x2="262" y2="242" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="254" x2="262" y2="254" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="266" x2="262" y2="266" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      '    <line x1="184" y1="278" x2="262" y2="278" stroke="#475569" stroke-width="3" stroke-linecap="round"/>',
      /* Screw Impeller Window */
      '    <circle cx="112" cy="248" r="42" fill="#0B1220" stroke="#64748B" stroke-width="2.2"/>',
      '    <g class="scada-impeller" data-bind="ac-imp" data-running="1">',
      '      <path d="M 112,214 C 132,214 142,234 112,248 C 142,262 132,282 112,282 C 92,282 82,262 112,248 C 82,234 92,214 112,214 Z" fill="#38BDF8" fill-opacity="0.72"/>',
      '      <circle cx="112" cy="248" r="9" fill="#E2E8F0"/>',
      "    </g>",
      '    <text x="167" y="354" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">螺杆空压主机 SCREW AIR-END</text>',
      "  </g>",

      /* 2. Oil-Gas Separator Vessel */
      verticalVessel(406, 138, 108, 184, { grad: "pwSteelH", label: "立式油气分离桶" }),
      gaugeDial(460, 214, 30, "ac-dis-p", "排气压力", "MPa", "0", "1.2"),
      '  <rect x="414" y="276" width="92" height="24" rx="4" fill="#0B1220" stroke="#FBBF24" stroke-width="1"/>',
      '  <text data-bind="ac-dis-t" class="scada-num" x="460" y="292" text-anchor="middle" fill="#FBBF24" font-size="11.5" font-weight="700">-- ℃</text>',

      /* 3. Finned Aftercooler */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="556" y="144" width="112" height="148" rx="6" fill="url(#pwDarkMetalV)" stroke="#64748B" stroke-width="1.3"/>',
      '    <rect x="568" y="156" width="88" height="102" rx="3" fill="#0F172A" stroke="#38BDF8" stroke-width="1"/>',
      '    <line x1="578" y1="158" x2="578" y2="256" stroke="#94A3B8" stroke-width="2"/>',
      '    <line x1="590" y1="158" x2="590" y2="256" stroke="#94A3B8" stroke-width="2"/>',
      '    <line x1="602" y1="158" x2="602" y2="256" stroke="#94A3B8" stroke-width="2"/>',
      '    <line x1="614" y1="158" x2="614" y2="256" stroke="#94A3B8" stroke-width="2"/>',
      '    <line x1="626" y1="158" x2="626" y2="256" stroke="#94A3B8" stroke-width="2"/>',
      '    <line x1="638" y1="158" x2="638" y2="256" stroke="#94A3B8" stroke-width="2"/>',
      '    <line x1="650" y1="158" x2="650" y2="256" stroke="#94A3B8" stroke-width="2"/>',
      '    <text x="612" y="278" text-anchor="middle" fill="#38BDF8" font-size="10.5" font-weight="700">翅片后冷却器</text>',
      '    <text x="612" y="314" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">AFTERCOOLER</text>',
      "  </g>",

      /* 4. Refrigerated Air Dryer */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="762" y="138" width="124" height="168" rx="6" fill="url(#pwSteelV)" stroke="#64748B" stroke-width="1.3"/>',
      '    <rect x="774" y="152" width="100" height="62" rx="5" fill="#0B1220" stroke="#38BDF8" stroke-width="1.1"/>',
      '    <text x="824" y="170" text-anchor="middle" fill="#94A3B8" font-size="10" font-weight="700">冷干机露点</text>',
      '    <text data-bind="ac-dew-t" class="scada-num" x="824" y="201" text-anchor="middle" fill="#38BDF8" font-size="20" font-weight="700">-- ℃</text>',
      '    <rect x="774" y="226" width="100" height="66" rx="4" fill="#1E293B" stroke="#475569" stroke-width="1"/>',
      '    <text x="824" y="254" text-anchor="middle" fill="#CBD5E1" font-size="10.5" font-weight="700">冷冻式干燥机</text>',
      '    <text x="824" y="274" text-anchor="middle" fill="#38BDF8" font-size="9.5">AIR DRYER</text>',
      "  </g>",

      /* 5. Compressed Air Receiver Tank */
      verticalVessel(976, 118, 108, 206, { grad: "pwTankCyanH", label: "主储气罐 RECEIVER" }),
      gaugeDial(1030, 212, 32, "ac-hdr-p", "母管压力", "MPa", "0", "1.2"),

      /* Bottom Row: 3-Filter DP Bars + Power/Current Sparkline + Controls */
      '  <rect x="14" y="388" width="372" height="158" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="410" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">三滤压差健康监测 (MPa)</text>',
      /* Oil Filter DP */
      '  <text x="28" y="438" fill="var(--sc-text-dim)" font-size="11">油滤压差</text>',
      '  <rect x="96" y="427" width="204" height="13" rx="6.5" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="0.9"/>',
      '  <rect data-bind="ac-oil-dp-bar" data-base-fill="var(--sc-cyan)" x="96" y="427" width="40" height="13" rx="6.5" fill="var(--sc-cyan)"/>',
      '  <text data-bind="ac-oil-dp" class="scada-num" x="372" y="438" text-anchor="end" fill="var(--sc-text)" font-size="11.5" font-weight="700">--</text>',
      /* Air Filter DP */
      '  <text x="28" y="476" fill="var(--sc-text-dim)" font-size="11">空滤压差</text>',
      '  <rect x="96" y="465" width="204" height="13" rx="6.5" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="0.9"/>',
      '  <rect data-bind="ac-air-dp-bar" data-base-fill="var(--sc-green)" x="96" y="465" width="30" height="13" rx="6.5" fill="var(--sc-green)"/>',
      '  <text data-bind="ac-air-dp" class="scada-num" x="372" y="476" text-anchor="end" fill="var(--sc-text)" font-size="11.5" font-weight="700">--</text>',
      /* Separator DP */
      '  <text x="28" y="514" fill="var(--sc-text-dim)" font-size="11">油分压差</text>',
      '  <rect x="96" y="503" width="204" height="13" rx="6.5" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="0.9"/>',
      '  <rect data-bind="ac-sep-dp-bar" data-base-fill="var(--sc-amber)" x="96" y="503" width="52" height="13" rx="6.5" fill="var(--sc-amber)"/>',
      '  <text data-bind="ac-sep-dp" class="scada-num" x="372" y="514" text-anchor="end" fill="var(--sc-text)" font-size="11.5" font-weight="700">--</text>',

      /* Power & Current Card + Sparkline */
      '  <rect x="398" y="388" width="304" height="158" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="412" y="410" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">主机电力负荷与近1h趋势</text>',
      '  <text x="412" y="434" fill="var(--sc-text-dim)" font-size="10.5">实时功率</text>',
      '  <text data-bind="ac-pwr" class="scada-num" x="412" y="462" fill="var(--sc-amber)" font-size="22" font-weight="700">-- <tspan font-size="12" fill="var(--sc-text-dim)">kW</tspan></text>',
      '  <text x="568" y="434" fill="var(--sc-text-dim)" font-size="10.5">主机电流</text>',
      '  <text data-bind="ac-cur" class="scada-num" x="568" y="462" fill="var(--sc-cyan)" font-size="22" font-weight="700">-- <tspan font-size="12" fill="var(--sc-text-dim)">A</tspan></text>',
      sparkBox(412, 476, 276, 56, "ac-sp", "#FBBF24", "pwSparkAmber"),

      /* Controls Panel */
      '  <rect x="714" y="388" width="472" height="158" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="728" y="410" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">远程设定与联控操作</text>',
      ctrlPill(728, 422, 214, 34, "start_stop_cmd", "启停指令", "ac-cmd-ss", "cyan"),
      ctrlPill(956, 422, 214, 34, "load_unload_cmd", "加卸载指令", "ac-cmd-lu", "cyan"),
      ctrlPill(728, 464, 214, 34, "load_press_sp", "加载压力设定", "ac-sp-load", "cyan"),
      ctrlPill(956, 464, 214, 34, "unload_press_sp", "卸载压力设定", "ac-sp-unload", "cyan"),
      ctrlPill(728, 504, 442, 32, "lead_lag_mode", "主备联控模式", "ac-cmd-ll", "amber"),
      "</svg>"
    ].join("\n");
  }

  function updAirCompressor(svg, data) {
    var pts = (data && data.points) || {};
    updateHeaderStatus(svg, data, "run");

    var isRun = boolVal(pts, "run");
    var loadSt = Math.round(numVal(pts, "load_state", isRun ? 1 : 0));
    var loadTxt = !isRun ? "停机待命" : (loadSt === 2 ? "卸载空转" : "加载产气");
    var loadCol = !isRun ? "#94A3B8" : (loadSt === 2 ? "#FBBF24" : "#4ADE80");
    setText(svg, "ac-load-state", loadTxt);
    setAttr(svg, "ac-load-state", "fill", loadCol);
    setAttr(svg, "ac-imp", "data-running", isRun ? "1" : "0");

    var flowAct = isRun ? "1" : "0";
    setAttr(svg, "ac-flow-hot", "data-active", flowAct);
    setAttr(svg, "ac-flow-hot2", "data-active", flowAct);
    setAttr(svg, "ac-flow-cool", "data-active", flowAct);
    setAttr(svg, "ac-flow-dry", "data-active", flowAct);
    setAttr(svg, "ac-flow-out", "data-active", flowAct);

    var disP = numVal(pts, "discharge_press", 0);
    var hdrP = numVal(pts, "header_press", 0);
    setGaugeNeedle(svg, "ac-dis-p", disP, 0, 1.2, 460, 214);
    setText(svg, "ac-dis-p-val", fmtVal(pts.discharge_press));
    setGaugeNeedle(svg, "ac-hdr-p", hdrP, 0, 1.2, 1030, 212);
    setText(svg, "ac-hdr-p-val", fmtVal(pts.header_press));

    setText(svg, "ac-dis-t", fmtVal(pts.discharge_temp) + " ℃");
    setText(svg, "ac-dew-t", fmtVal(pts.dryer_dew_t) + " ℃");

    var oilDp = numVal(pts, "oil_filter_dp", 0);
    var airDp = numVal(pts, "air_filter_dp", 0);
    var sepDp = numVal(pts, "sep_dp", 0);
    setBarWidth(svg, "ac-oil-dp-bar", oilDp, 0.35, 204, 0.55, 0.8);
    setBarWidth(svg, "ac-air-dp-bar", airDp, 0.35, 204, 0.55, 0.8);
    setBarWidth(svg, "ac-sep-dp-bar", sepDp, 0.35, 204, 0.55, 0.8);
    setText(svg, "ac-oil-dp", fmtVal(pts.oil_filter_dp) + " MPa");
    setText(svg, "ac-air-dp", fmtVal(pts.air_filter_dp) + " MPa");
    setText(svg, "ac-sep-dp", fmtVal(pts.sep_dp) + " MPa");

    setText(svg, "ac-pwr", fmtVal(pts.power_kw) + " kW");
    setText(svg, "ac-cur", fmtVal(pts.current_a) + " A");
    setSpark(svg, "ac-sp", getSparkSamples(data, "power_kw"), 416, 480, 268, 48);

    setText(svg, "ac-cmd-ss", boolVal(pts, "start_stop_cmd") ? "启动" : "停止");
    setText(svg, "ac-cmd-lu", boolVal(pts, "load_unload_cmd") ? "加载" : "卸载");
    setText(svg, "ac-sp-load", fmtVal(pts.load_press_sp) + " MPa");
    setText(svg, "ac-sp-unload", fmtVal(pts.unload_press_sp) + " MPa");
    setText(svg, "ac-cmd-ll", boolVal(pts, "lead_lag_mode") ? "自动主备轮换" : "单机独立运行");
  }

  /* ==================== 2. VACUUM PUMP (vacuum_pump) ==================== */

  function tplVacuumPump() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="vacuum_pump" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("干式真空泵组与负压缓冲站", "VACUUM PUMP · 车间工艺抽气 → 气动蝶阀 → 卧式真空缓冲罐 → 双联真空泵组"),

      '  <rect x="14" y="62" width="1172" height="316" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',

      /* Vacuum Suction 3D Piping */
      pipe3D("36,228 180,228", { width: 12, core: "#475569", flow: "#38BDF8", bind: "vp-flow-in", marker: "pwArrCyan" }),
      '  <text x="98" y="210" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">工艺真空抽气母管</text>',
      pipe3D("248,228 338,228", { width: 12, core: "#475569", flow: "#38BDF8", bind: "vp-flow-tank", marker: "pwArrCyan" }),
      flange(294, 228, false),
      pipe3D("672,228 764,228 764,174 842,174", { width: 10, core: "#475569", flow: "#38BDF8", bind: "vp-flow-p1", marker: "pwArrCyan" }),
      pipe3D("764,228 764,296 842,296", { width: 10, core: "#475569", flow: "#38BDF8", bind: "vp-flow-p2", marker: "pwArrCyan" }),
      pipe3D("964,174 1084,174 1084,236 1166,236", { width: 9, core: "#334155", flow: "#94A3B8", bind: "vp-flow-exh", marker: "pwArrAmber" }),
      pipe3D("964,296 1084,296 1084,236", { width: 9, core: "#334155", flow: "#94A3B8", bind: "vp-flow-exh2" }),
      '  <text x="1132" y="220" text-anchor="middle" fill="var(--sc-text-dim)" font-size="10.5" font-weight="700">尾气排放</text>',

      /* Pneumatic Butterfly Valve (Clickable -> inlet_valve_cmd) */
      '  <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="inlet_valve_cmd" filter="url(#pwShadow)">',
      '    <rect x="198" y="148" width="32" height="36" rx="4" fill="url(#pwSteelH)" stroke="#38BDF8" stroke-width="1.1"/>',
      '    <rect x="210" y="184" width="8" height="22" fill="#94A3B8"/>',
      '    <circle class="scada-ctrl-box" cx="214" cy="228" r="24" fill="url(#pwDarkMetalV)" stroke="#64748B" stroke-width="2"/>',
      '    <line data-bind="vp-valve-disc" x1="196" y1="228" x2="232" y2="228" stroke="#4ADE80" stroke-width="4.5" stroke-linecap="round"/>',
      '    <circle cx="214" cy="228" r="4" fill="#E2E8F0"/>',
      '    <text x="214" y="270" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5" font-weight="700">进气气动蝶阀</text>',
      '    <text data-bind="vp-valve-txt" x="214" y="286" text-anchor="middle" fill="var(--sc-green)" font-size="10.5" font-weight="700">已开启</text>',
      "  </g>",

      /* Horizontal Cylindrical Vacuum Buffer Tank */
      '  <g filter="url(#pwShadow)">',
      '    <polygon points="402,300 424,300 432,334 394,334" fill="url(#pwDarkMetalV)" stroke="#475569" stroke-width="1"/>',
      '    <polygon points="586,300 608,300 616,334 578,334" fill="url(#pwDarkMetalV)" stroke="#475569" stroke-width="1"/>',
      '    <ellipse cx="366" cy="228" rx="30" ry="74" fill="url(#pwSteelV)" stroke="#334155" stroke-width="1.3"/>',
      '    <ellipse cx="644" cy="228" rx="30" ry="74" fill="url(#pwSteelV)" stroke="#334155" stroke-width="1.3"/>',
      '    <rect x="366" y="154" width="278" height="148" fill="url(#pwSteelV)" stroke="#334155" stroke-width="1.3"/>',
      '    <rect x="366" y="166" width="278" height="16" fill="#FFFFFF" fill-opacity="0.16"/>',
      '    <text x="505" y="346" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">卧式金属真空缓冲罐 VACUUM RECEIVER</text>',
      "  </g>",
      /* Large Vacuum Pressure Dial on Buffer Tank */
      gaugeDial(505, 224, 52, "vp-vac-dial", "母管真空度", "kPa", "-101", "0"),

      /* Dual Vacuum Pumps */
      pump3D(902, 174, 34, "vp-p1", "1# 干式真空主泵", "start_stop_cmd"),
      pump3D(902, 296, 34, "vp-p2", "2# 真空备用泵", "auto_rotate"),

      /* Oil/Water Level Sight Glass beside pumps */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="984" y="124" width="66" height="196" rx="7" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.1"/>',
      '    <text x="1017" y="144" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5" font-weight="700">油/液位</text>',
      '    <rect x="1002" y="156" width="30" height="122" rx="4" fill="#0B1220" stroke="#475569" stroke-width="1"/>',
      '    <rect data-bind="vp-lvl-fill" x="1004" y="180" width="26" height="96" rx="2" fill="url(#pwOilAmber)"/>',
      '    <rect x="1002" y="156" width="30" height="122" rx="4" fill="url(#pwGlass)"/>',
      '    <text data-bind="vp-lvl-val" class="scada-num" x="1017" y="302" text-anchor="middle" fill="var(--sc-amber)" font-size="12.5" font-weight="700">--%</text>',
      "  </g>",

      /* Bottom Row: Telemetry + Sparkline + Controls */
      '  <rect x="14" y="388" width="406" height="158" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="410" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">母管真空度趋势 (近1h)</text>',
      '  <text data-bind="vp-vac-big" class="scada-num" x="404" y="414" text-anchor="end" fill="var(--sc-cyan)" font-size="18" font-weight="700">-- kPa</text>',
      sparkBox(28, 424, 378, 108, "vp-sp", "#38BDF8", "pwSparkCyan"),

      '  <rect x="432" y="388" width="278" height="158" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="446" y="410" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">泵组电气与热状态</text>',
      '  <text x="446" y="440" fill="var(--sc-text-dim)" font-size="11">泵体温度</text>',
      '  <text data-bind="vp-temp" class="scada-num" x="694" y="442" text-anchor="end" fill="var(--sc-amber)" font-size="17" font-weight="700">-- ℃</text>',
      '  <text x="446" y="482" fill="var(--sc-text-dim)" font-size="11">运行电流</text>',
      '  <text data-bind="vp-cur" class="scada-num" x="694" y="484" text-anchor="end" fill="var(--sc-cyan)" font-size="17" font-weight="700">-- A</text>',
      '  <text x="446" y="524" fill="var(--sc-text-dim)" font-size="11">实时功率</text>',
      '  <text data-bind="vp-pwr" class="scada-num" x="694" y="526" text-anchor="end" fill="var(--sc-green)" font-size="17" font-weight="700">-- kW</text>',

      '  <rect x="722" y="388" width="464" height="158" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="736" y="410" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">真空泵远程控制设定</text>',
      ctrlPill(736, 422, 210, 34, "start_stop_cmd", "启停指令", "vp-cmd-ss", "cyan"),
      ctrlPill(960, 422, 210, 34, "inlet_valve_cmd", "进气阀控制", "vp-cmd-vlv", "cyan"),
      ctrlPill(736, 464, 210, 34, "vac_start_sp", "启泵真空度", "vp-sp-start", "cyan"),
      ctrlPill(960, 464, 210, 34, "vac_stop_sp", "停泵真空度", "vp-sp-stop", "cyan"),
      ctrlPill(736, 504, 434, 32, "auto_rotate", "自动轮换模式", "vp-cmd-rot", "amber"),
      "</svg>"
    ].join("\n");
  }

  function updVacuumPump(svg, data) {
    var pts = (data && data.points) || {};
    updateHeaderStatus(svg, data, "run");

    var isRun = boolVal(pts, "run");
    var vlvOpen = boolVal(pts, "inlet_valve_fb");
    var flow = isRun && vlvOpen ? "1" : "0";
    setAttr(svg, "vp-flow-in", "data-active", flow);
    setAttr(svg, "vp-flow-tank", "data-active", flow);
    setAttr(svg, "vp-flow-p1", "data-active", isRun ? "1" : "0");
    setAttr(svg, "vp-flow-p2", "data-active", isRun && boolVal(pts, "auto_rotate") ? "1" : "0");
    setAttr(svg, "vp-flow-exh", "data-active", isRun ? "1" : "0");
    setAttr(svg, "vp-flow-exh2", "data-active", isRun && boolVal(pts, "auto_rotate") ? "1" : "0");

    setAttr(svg, "vp-p1-imp", "data-running", isRun ? "1" : "0");
    setAttr(svg, "vp-p2-imp", "data-running", isRun && boolVal(pts, "auto_rotate") ? "1" : "0");
    setAttr(svg, "vp-p1-ring", "stroke", isRun ? "#4ADE80" : "#64748B");

    setAttr(svg, "vp-valve-disc", "transform", vlvOpen ? "rotate(0 214 228)" : "rotate(90 214 228)");
    setAttr(svg, "vp-valve-disc", "stroke", vlvOpen ? "#4ADE80" : "#F87171");
    setAttr(svg, "vp-valve-txt", "fill", vlvOpen ? "var(--sc-green)" : "var(--sc-red)");
    setText(svg, "vp-valve-txt", vlvOpen ? "已开启" : "已关闭");

    var vac = numVal(pts, "header_vac", -80);
    setGaugeNeedle(svg, "vp-vac-dial", vac, -101, 0, 505, 224);
    setText(svg, "vp-vac-dial-val", fmtVal(pts.header_vac));
    setText(svg, "vp-vac-big", fmtVal(pts.header_vac) + " kPa");
    setSpark(svg, "vp-sp", getSparkSamples(data, "header_vac"), 32, 428, 370, 100);

    var lvl = clamp(numVal(pts, "oil_or_water_lvl", 0), 0, 100);
    var lh = Math.max(2, (lvl / 100) * 118);
    setAttr(svg, "vp-lvl-fill", "y", (276 - lh).toFixed(1));
    setAttr(svg, "vp-lvl-fill", "height", lh.toFixed(1));
    setText(svg, "vp-lvl-val", fmtVal(pts.oil_or_water_lvl) + "%");

    setText(svg, "vp-temp", fmtVal(pts.pump_temp) + " ℃");
    setText(svg, "vp-cur", fmtVal(pts.current_a) + " A");
    setText(svg, "vp-pwr", fmtVal(pts.power_kw) + " kW");

    setText(svg, "vp-cmd-ss", boolVal(pts, "start_stop_cmd") ? "启动" : "停止");
    setText(svg, "vp-cmd-vlv", boolVal(pts, "inlet_valve_cmd") ? "开启" : "关闭");
    setText(svg, "vp-sp-start", fmtVal(pts.vac_start_sp) + " kPa");
    setText(svg, "vp-sp-stop", fmtVal(pts.vac_stop_sp) + " kPa");
    setText(svg, "vp-cmd-rot", boolVal(pts, "auto_rotate") ? "自动轮换" : "手动固定");
  }

  /* ==================== 3. GAS STATION (gas_station) ==================== */

  function tplGasStation() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="gas_station" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("PSA 变压吸附制氮机与工业气体站", "GAS STATION · 进气程控阀阵 → A/B 双碳分子筛吸附塔 → 氮气缓冲 → 在线氧分析 → 液氮储罐"),

      '  <rect x="14" y="62" width="1172" height="316" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',

      /* Process 3D Pipes */
      pipe3D("30,118 176,118 176,154", { width: 10, core: "#475569", flow: "#38BDF8", bind: "gs-flow-a", marker: "pwArrCyan" }),
      pipe3D("176,118 338,118 338,154", { width: 10, core: "#475569", flow: "#FBBF24", bind: "gs-flow-b", marker: "pwArrAmber" }),
      '  <text x="86" y="104" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">原料压缩空气</text>',
      pipe3D("176,330 176,348 486,348 486,290", { width: 10, core: "#475569", flow: "#4ADE80", bind: "gs-flow-buf", marker: "pwArrGreen" }),
      pipe3D("338,330 338,348", { width: 10, core: "#475569", flow: "#4ADE80", bind: "gs-flow-buf2" }),
      pipe3D("534,218 626,218", { width: 10, core: "#475569", flow: "#4ADE80", bind: "gs-flow-ana", marker: "pwArrGreen" }),
      pipe3D("844,218 936,218", { width: 10, core: "#475569", flow: "#38BDF8", bind: "gs-flow-ln2", marker: "pwArrCyan" }),
      pipe3D("1070,218 1170,218", { width: 11, core: "#334155", flow: "#4ADE80", bind: "gs-flow-out", marker: "pwArrGreen" }),
      '  <text x="1126" y="204" text-anchor="middle" fill="var(--sc-green)" font-size="10.5" font-weight="700">工艺供氮母管</text>',

      /* Top Programmed Valve Array */
      '  <g>',
      '    <rect x="148" y="96" width="56" height="28" rx="5" fill="url(#pwDarkMetalV)" stroke="#38BDF8" stroke-width="1.2"/>',
      '    <text data-bind="gs-vlv-a" x="176" y="114" text-anchor="middle" fill="#4ADE80" font-size="10" font-weight="700">A阀·通</text>',
      '    <rect x="310" y="96" width="56" height="28" rx="5" fill="url(#pwDarkMetalV)" stroke="#FBBF24" stroke-width="1.2"/>',
      '    <text data-bind="gs-vlv-b" x="338" y="114" text-anchor="middle" fill="#FBBF24" font-size="10" font-weight="700">B阀·排</text>',
      "  </g>",

      /* PSA Tower A */
      '  <g filter="url(#pwShadow)">',
      '    <ellipse cx="176" cy="316" rx="50" ry="15" fill="url(#pwSteelH)" stroke="#1E293B" stroke-width="1.2"/>',
      '    <rect data-bind="gs-tower-a-body" x="126" y="168" width="100" height="148" fill="url(#pwTankGreenH)" stroke="#4ADE80" stroke-width="1.6"/>',
      '    <ellipse cx="176" cy="168" rx="50" ry="15" fill="url(#pwSteelH)" stroke="#64748B" stroke-width="1.2"/>',
      '    <rect x="142" y="196" width="68" height="92" rx="5" fill="#0B1220" fill-opacity="0.72" stroke="#4ADE80" stroke-width="1"/>',
      '    <text x="176" y="220" text-anchor="middle" fill="#F8FAFC" font-size="13" font-weight="700">A 吸附塔</text>',
      '    <text data-bind="gs-tower-a-st" x="176" y="248" text-anchor="middle" fill="#4ADE80" font-size="12" font-weight="700">吸附产氮</text>',
      '    <text x="176" y="272" text-anchor="middle" fill="#94A3B8" font-size="9.5">CMS 分子筛</text>',
      "  </g>",

      /* PSA Tower B */
      '  <g filter="url(#pwShadow)">',
      '    <ellipse cx="338" cy="316" rx="50" ry="15" fill="url(#pwSteelH)" stroke="#1E293B" stroke-width="1.2"/>',
      '    <rect data-bind="gs-tower-b-body" x="288" y="168" width="100" height="148" fill="url(#pwTankAmberH)" stroke="#FBBF24" stroke-width="1.6"/>',
      '    <ellipse cx="338" cy="168" rx="50" ry="15" fill="url(#pwSteelH)" stroke="#64748B" stroke-width="1.2"/>',
      '    <rect x="304" y="196" width="68" height="92" rx="5" fill="#0B1220" fill-opacity="0.72" stroke="#FBBF24" stroke-width="1"/>',
      '    <text x="338" y="220" text-anchor="middle" fill="#F8FAFC" font-size="13" font-weight="700">B 吸附塔</text>',
      '    <text data-bind="gs-tower-b-st" x="338" y="248" text-anchor="middle" fill="#FBBF24" font-size="12" font-weight="700">解吸再生</text>',
      '    <text x="338" y="272" text-anchor="middle" fill="#94A3B8" font-size="9.5">CMS 分子筛</text>',
      "  </g>",

      /* N2 Buffer Tank */
      verticalVessel(444, 146, 84, 178, { grad: "pwSteelH", label: "氮气缓冲罐" }),
      '  <text x="486" y="228" text-anchor="middle" fill="#0F172A" font-size="14" font-weight="800">N₂</text>',
      '  <text x="486" y="246" text-anchor="middle" fill="#1E293B" font-size="9.5" font-weight="700">BUFFER</text>',

      /* Online Oxygen & Purity Analyzer Cabinet */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="626" y="102" width="218" height="236" rx="8" fill="url(#pwDarkMetalV)" stroke="#38BDF8" stroke-width="1.4"/>',
      '    <text x="735" y="126" text-anchor="middle" fill="#38BDF8" font-size="11.5" font-weight="700">在线氮气纯度 / 氧分析仪</text>',
      '    <rect x="640" y="138" width="190" height="62" rx="6" fill="#0B1220" stroke="#4ADE80" stroke-width="1.1"/>',
      '    <text x="652" y="156" fill="#94A3B8" font-size="10">氮气纯度 N₂ PURITY</text>',
      '    <text data-bind="gs-purity" class="scada-num" x="735" y="188" text-anchor="middle" fill="#4ADE80" font-size="25" font-weight="700">--%</text>',
      '    <rect x="640" y="210" width="90" height="52" rx="5" fill="#0B1220" stroke="#334155" stroke-width="1"/>',
      '    <text x="685" y="227" text-anchor="middle" fill="#94A3B8" font-size="9.5">残氧含量</text>',
      '    <text data-bind="gs-o2" class="scada-num" x="685" y="250" text-anchor="middle" fill="#FBBF24" font-size="13.5" font-weight="700">-- ppm</text>',
      '    <rect x="740" y="210" width="90" height="52" rx="5" fill="#0B1220" stroke="#334155" stroke-width="1"/>',
      '    <text x="785" y="227" text-anchor="middle" fill="#94A3B8" font-size="9.5">露点温度</text>',
      '    <text data-bind="gs-dew" class="scada-num" x="785" y="250" text-anchor="middle" fill="#38BDF8" font-size="13.5" font-weight="700">-- ℃</text>',
      '    <rect x="640" y="272" width="190" height="52" rx="5" fill="#0B1220" stroke="#334155" stroke-width="1"/>',
      '    <text x="652" y="292" fill="#94A3B8" font-size="10">供气压力 / 瞬时流量</text>',
      '    <text data-bind="gs-pf" class="scada-num" x="735" y="314" text-anchor="middle" fill="#F8FAFC" font-size="13" font-weight="700">-- MPa · -- Nm³/h</text>',
      "  </g>",

      /* Cryogenic Liquid Nitrogen Storage Tank */
      verticalVessel(936, 108, 134, 218, { grad: "pwSteelH", bind: "gs-tank", fluidGrad: "pwWaterBlue", label: "液氮储罐 LN₂ TANK" }),
      '  <text data-bind="gs-tank-val" class="scada-num" x="1003" y="232" text-anchor="middle" fill="#F8FAFC" font-size="18" font-weight="700">--%</text>',

      /* Bottom Row: Purity Sparkline + Controls */
      '  <rect x="14" y="388" width="520" height="158" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="410" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">产气纯度与瞬时流量趋势 (近1h)</text>',
      '  <text data-bind="gs-flow-big" class="scada-num" x="518" y="414" text-anchor="end" fill="var(--sc-cyan)" font-size="16" font-weight="700">-- Nm³/h</text>',
      sparkBox(28, 424, 492, 108, "gs-sp", "#4ADE80", "pwSparkGreen"),

      '  <rect x="546" y="388" width="640" height="158" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="560" y="410" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">制氮系统远程控制与纯度联锁设定</text>',
      ctrlPill(562, 428, 294, 42, "start_stop_cmd", "制氮机启停指令", "gs-cmd-ss", "cyan"),
      ctrlPill(874, 428, 294, 42, "vent_valve_cmd", "不合格排空阀控制", "gs-cmd-vent", "amber"),
      ctrlPill(562, 486, 294, 42, "purity_low_sp", "纯度下限联锁设定", "gs-sp-pur", "cyan"),
      ctrlPill(874, 486, 294, 42, "press_sp", "供气压力目标设定", "gs-sp-press", "cyan"),
      "</svg>"
    ].join("\n");
  }

  function updGasStation(svg, data) {
    var pts = (data && data.points) || {};
    updateHeaderStatus(svg, data, "run");

    var isRun = boolVal(pts, "run");
    var towerA = boolVal(pts, "tower_state");
    var act = isRun ? "1" : "0";
    setAttr(svg, "gs-flow-a", "data-active", isRun && towerA ? "1" : "0");
    setAttr(svg, "gs-flow-b", "data-active", isRun && !towerA ? "1" : "0");
    setAttr(svg, "gs-flow-buf", "data-active", act);
    setAttr(svg, "gs-flow-buf2", "data-active", act);
    setAttr(svg, "gs-flow-ana", "data-active", act);
    setAttr(svg, "gs-flow-ln2", "data-active", act);
    setAttr(svg, "gs-flow-out", "data-active", act);

    setAttr(svg, "gs-tower-a-body", "fill", towerA ? "url(#pwTankGreenH)" : "url(#pwTankAmberH)");
    setAttr(svg, "gs-tower-a-body", "stroke", towerA ? "#4ADE80" : "#FBBF24");
    setText(svg, "gs-tower-a-st", towerA ? "吸附产氮" : "解吸再生");
    setAttr(svg, "gs-tower-a-st", "fill", towerA ? "#4ADE80" : "#FBBF24");

    setAttr(svg, "gs-tower-b-body", "fill", !towerA ? "url(#pwTankGreenH)" : "url(#pwTankAmberH)");
    setAttr(svg, "gs-tower-b-body", "stroke", !towerA ? "#4ADE80" : "#FBBF24");
    setText(svg, "gs-tower-b-st", !towerA ? "吸附产氮" : "解吸再生");
    setAttr(svg, "gs-tower-b-st", "fill", !towerA ? "#4ADE80" : "#FBBF24");

    setText(svg, "gs-vlv-a", towerA ? "A阀·进气" : "A阀·排空");
    setAttr(svg, "gs-vlv-a", "fill", towerA ? "#4ADE80" : "#FBBF24");
    setText(svg, "gs-vlv-b", !towerA ? "B阀·进气" : "B阀·排空");
    setAttr(svg, "gs-vlv-b", "fill", !towerA ? "#4ADE80" : "#FBBF24");

    setText(svg, "gs-purity", fmtVal(pts.n2_purity) + "%");
    setText(svg, "gs-o2", fmtVal(pts.o2_ppm) + " ppm");
    setText(svg, "gs-dew", fmtVal(pts.dew_temp) + " ℃");
    setText(svg, "gs-pf", fmtVal(pts.header_press) + " MPa · " + fmtVal(pts.flow_nm3h) + " Nm³/h");
    setText(svg, "gs-flow-big", fmtVal(pts.flow_nm3h) + " Nm³/h");

    var lvl = numVal(pts, "tank_lvl", 0);
    setTankLevel(svg, "gs-tank", lvl, 136, 162, 955, 96);
    setText(svg, "gs-tank-val", fmtVal(pts.tank_lvl) + "%");

    setSpark(svg, "gs-sp", getSparkSamples(data, "n2_purity"), 32, 428, 484, 100);

    setText(svg, "gs-cmd-ss", boolVal(pts, "start_stop_cmd") ? "启动" : "停止");
    setText(svg, "gs-cmd-vent", boolVal(pts, "vent_valve_cmd") ? "排空开启" : "正常关闭");
    setText(svg, "gs-sp-pur", fmtVal(pts.purity_low_sp) + "%");
    setText(svg, "gs-sp-press", fmtVal(pts.press_sp) + " MPa");
  }

  /* ==================== 4. PURE WATER SYSTEM (pure_water) ==================== */

  function tplPureWater() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="pure_water" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("RO / EDI 超纯水制备与供水系统", "PURE WATER · 原水箱 → 原水泵 → 多介质/炭滤 → 高压泵 → 玻璃钢 RO 膜壳 → EDI 堆栈 → 纯水箱 → UV 杀菌"),

      '  <rect x="14" y="62" width="1172" height="314" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',

      /* 3D Process Piping */
      pipe3D("122,262 178,262", { width: 9, core: "#1E3A5F", flow: "#38BDF8", bind: "pw-f-raw" }),
      pipe3D("214,230 214,198 258,198", { width: 9, core: "#1E3A5F", flow: "#38BDF8", bind: "pw-f-flt" }),
      pipe3D("372,262 426,262", { width: 9, core: "#1E3A5F", flow: "#38BDF8", bind: "pw-f-hp" }),
      pipe3D("462,230 462,196 516,196", { width: 9, core: "#0369A1", flow: "#38BDF8", bind: "pw-f-ro", marker: "pwArrCyan" }),
      pipe3D("682,196 734,196", { width: 9, core: "#0369A1", flow: "#38BDF8", bind: "pw-f-edi", marker: "pwArrCyan" }),
      pipe3D("826,196 878,196", { width: 9, core: "#0369A1", flow: "#4ADE80", bind: "pw-f-pure", marker: "pwArrGreen" }),
      pipe3D("968,262 1018,262", { width: 9, core: "#0369A1", flow: "#4ADE80", bind: "pw-f-sup" }),
      pipe3D("1050,232 1050,156 1168,156", { width: 9, core: "#0369A1", flow: "#C084FC", bind: "pw-f-uv", marker: "pwArrCyan" }),
      /* RO Concentrate / Flush Branch */
      pipe3D("668,274 668,318 756,318", { width: 7, core: "#475569", flow: "#FBBF24", bind: "pw-f-conc", marker: "pwArrAmber" }),
      '  <text data-bind="pw-conc-lbl" x="720" y="336" text-anchor="middle" fill="var(--sc-amber)" font-size="10" font-weight="700">浓水/冲洗 -- m³/h</text>',

      /* 1. Raw Water Tank */
      verticalVessel(32, 128, 90, 178, { grad: "pwSteelH", bind: "pw-raw-tank", fluidGrad: "pwRawWater", label: "原水箱" }),
      '  <text data-bind="pw-raw-lvl" class="scada-num" x="77" y="230" text-anchor="middle" fill="#F8FAFC" font-size="14" font-weight="700">--%</text>',

      /* 2. Raw Water Pump */
      pump3D(196, 262, 24, "pw-raw-p", "原水泵", "raw_pump_cmd"),

      /* 3. Dual Media & Carbon Filter Vessels */
      verticalVessel(258, 146, 52, 142, { grad: "pwTankCyanH", label: "多介质" }),
      verticalVessel(320, 146, 52, 142, { grad: "pwSteelH", label: "活性炭" }),

      /* 4. High Pressure Pump */
      pump3D(444, 262, 24, "pw-hp-p", "高压泵", "hp_pump_cmd"),

      /* 5. FRP RO Pressure Vessels (3 parallel glossy cylinders) */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="514" y="132" width="168" height="142" rx="7" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1"/>',
      '    <rect x="526" y="148" width="144" height="24" rx="12" fill="url(#pwVesselFrp)" stroke="#64748B" stroke-width="1.1"/>',
      '    <rect x="526" y="184" width="144" height="24" rx="12" fill="url(#pwVesselFrp)" stroke="#64748B" stroke-width="1.1"/>',
      '    <rect x="526" y="220" width="144" height="24" rx="12" fill="url(#pwVesselFrp)" stroke="#64748B" stroke-width="1.1"/>',
      '    <rect x="536" y="146" width="6" height="100" rx="2" fill="#334155"/>',
      '    <rect x="654" y="146" width="6" height="100" rx="2" fill="#334155"/>',
      '    <text x="598" y="264" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">玻璃钢 RO 反渗透膜壳</text>',
      "  </g>",
      '  <text data-bind="pw-ro-p" class="scada-num" x="598" y="122" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5" font-weight="700">进 -- / 浓 -- / ΔP -- MPa</text>',

      /* 6. EDI Stack Module */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="734" y="142" width="92" height="126" rx="6" fill="url(#pwDarkMetalV)" stroke="#38BDF8" stroke-width="1.3"/>',
      '    <rect x="744" y="156" width="72" height="14" rx="2" fill="#1E3A8A" stroke="#60A5FA" stroke-width="0.8"/>',
      '    <rect x="744" y="176" width="72" height="14" rx="2" fill="#0F766E" stroke="#2DD4BF" stroke-width="0.8"/>',
      '    <rect x="744" y="196" width="72" height="14" rx="2" fill="#1E3A8A" stroke="#60A5FA" stroke-width="0.8"/>',
      '    <rect x="744" y="216" width="72" height="14" rx="2" fill="#0F766E" stroke="#2DD4BF" stroke-width="0.8"/>',
      '    <text x="780" y="254" text-anchor="middle" fill="#4ADE80" font-size="11" font-weight="700">EDI 堆栈</text>',
      '    <text x="780" y="286" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5" font-weight="700">电去离子</text>',
      "  </g>",

      /* 7. Pure Water Tank */
      verticalVessel(878, 128, 90, 178, { grad: "pwSteelH", bind: "pw-pure-tank", fluidGrad: "pwWaterBlue", label: "纯水箱" }),
      '  <text data-bind="pw-pure-lvl" class="scada-num" x="923" y="230" text-anchor="middle" fill="#F8FAFC" font-size="14" font-weight="700">--%</text>',

      /* 8. Supply Pump + Purple Glowing UV Sterilizer */
      pump3D(1036, 262, 24, "pw-sup-p", "供水泵", "supply_pump_cmd"),
      '  <g filter="url(#pwShadow)">',
      '    <rect data-bind="pw-uv-tube" x="1074" y="138" width="84" height="36" rx="18" fill="url(#pwUvGlow)" stroke="#E9D5FF" stroke-width="1.4" filter="url(#pwGlowPurple)"/>',
      '    <text x="1116" y="160" text-anchor="middle" fill="#FFFFFF" font-size="11" font-weight="800">UV 杀菌</text>',
      '    <text data-bind="pw-uv-st" x="1116" y="192" text-anchor="middle" fill="#C084FC" font-size="10" font-weight="700">照射中</text>',
      "  </g>",

      /* Bottom Row: Quality KPIs + Sparkline + Controls */
      '  <rect x="14" y="386" width="540" height="160" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="408" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">超纯水水质与产水流量监控</text>',
      '  <text x="28" y="432" fill="var(--sc-text-dim)" font-size="10.5">产水电导率</text>',
      '  <text data-bind="pw-cond" class="scada-num" x="28" y="458" fill="var(--sc-cyan)" font-size="20" font-weight="700">-- μS/cm</text>',
      '  <text x="206" y="432" fill="var(--sc-text-dim)" font-size="10.5">EDI 电阻率</text>',
      '  <text data-bind="pw-res" class="scada-num" x="206" y="458" fill="var(--sc-green)" font-size="20" font-weight="700">-- MΩ·cm</text>',
      '  <text x="392" y="432" fill="var(--sc-text-dim)" font-size="10.5">产水流量</text>',
      '  <text data-bind="pw-prod" class="scada-num" x="392" y="458" fill="var(--sc-amber)" font-size="20" font-weight="700">-- m³/h</text>',
      sparkBox(28, 474, 512, 60, "pw-sp", "#38BDF8", "pwSparkCyan"),

      '  <rect x="566" y="386" width="620" height="160" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="580" y="408" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">纯水系统远程操作与模式控制</text>',
      ctrlPill(580, 420, 192, 34, "sys_mode", "运行模式", "pw-cmd-mode", "amber"),
      ctrlPill(782, 420, 192, 34, "raw_pump_cmd", "原水泵", "pw-cmd-raw", "cyan"),
      ctrlPill(984, 420, 192, 34, "hp_pump_cmd", "高压泵", "pw-cmd-hp", "cyan"),
      ctrlPill(580, 464, 192, 34, "supply_pump_cmd", "供水泵", "pw-cmd-sup", "cyan"),
      ctrlPill(782, 464, 192, 34, "flush_valve_cmd", "冲洗阀", "pw-cmd-fls", "amber"),
      ctrlPill(984, 464, 192, 34, "cond_alarm_sp", "电导上限", "pw-sp-cond", "cyan"),
      '  <text x="580" y="528" fill="var(--sc-text-dim)" font-size="10.5">提示：点击工艺图中的水泵或右侧药丸按钮可下发远程控制指令（含二次确认与回读校验）</text>',
      "</svg>"
    ].join("\n");
  }

  function updPureWater(svg, data) {
    var pts = (data && data.points) || {};
    var anyRun = boolVal(pts, "raw_pump_run") || boolVal(pts, "hp_pump_run") || boolVal(pts, "supply_pump_run");
    updateHeaderStatus(svg, data, anyRun ? (boolVal(pts, "hp_pump_run") ? "hp_pump_run" : "raw_pump_run") : "hp_pump_run");

    var rawRun = boolVal(pts, "raw_pump_run");
    var hpRun = boolVal(pts, "hp_pump_run");
    var supRun = boolVal(pts, "supply_pump_run");
    var uvRun = boolVal(pts, "uv_run");

    setAttr(svg, "pw-raw-p-imp", "data-running", rawRun ? "1" : "0");
    setAttr(svg, "pw-raw-p-ring", "stroke", rawRun ? "#4ADE80" : "#64748B");
    setAttr(svg, "pw-hp-p-imp", "data-running", hpRun ? "1" : "0");
    setAttr(svg, "pw-hp-p-ring", "stroke", hpRun ? "#4ADE80" : "#64748B");
    setAttr(svg, "pw-sup-p-imp", "data-running", supRun ? "1" : "0");
    setAttr(svg, "pw-sup-p-ring", "stroke", supRun ? "#4ADE80" : "#64748B");

    setAttr(svg, "pw-f-raw", "data-active", rawRun ? "1" : "0");
    setAttr(svg, "pw-f-flt", "data-active", rawRun ? "1" : "0");
    setAttr(svg, "pw-f-hp", "data-active", hpRun ? "1" : "0");
    setAttr(svg, "pw-f-ro", "data-active", hpRun ? "1" : "0");
    setAttr(svg, "pw-f-edi", "data-active", hpRun ? "1" : "0");
    setAttr(svg, "pw-f-pure", "data-active", hpRun ? "1" : "0");
    setAttr(svg, "pw-f-sup", "data-active", supRun ? "1" : "0");
    setAttr(svg, "pw-f-uv", "data-active", supRun ? "1" : "0");
    setAttr(svg, "pw-f-conc", "data-active", hpRun || boolVal(pts, "flush_valve_cmd") ? "1" : "0");

    setAttr(svg, "pw-uv-tube", "opacity", uvRun ? "1" : "0.35");
    setText(svg, "pw-uv-st", uvRun ? "UV 杀菌运行" : "UV 待机");

    setTankLevel(svg, "pw-raw-tank", numVal(pts, "raw_tank_lvl", 0), 156, 122, 45, 64);
    setText(svg, "pw-raw-lvl", fmtVal(pts.raw_tank_lvl) + "%");
    setTankLevel(svg, "pw-pure-tank", numVal(pts, "pure_tank_lvl", 0), 156, 122, 891, 64);
    setText(svg, "pw-pure-lvl", fmtVal(pts.pure_tank_lvl) + "%");

    setText(
      svg,
      "pw-ro-p",
      "进 " + fmtVal(pts.ro_in_press) + " / 浓 " + fmtVal(pts.ro_out_press) + " / ΔP " + fmtVal(pts.ro_dp) + " MPa"
    );
    setText(svg, "pw-conc-lbl", "浓水/冲洗 " + fmtVal(pts.conc_flow) + " m³/h");

    setText(svg, "pw-cond", fmtVal(pts.cond_us) + " μS/cm");
    setText(svg, "pw-res", fmtVal(pts.res_mohm) + " MΩ·cm");
    setText(svg, "pw-prod", fmtVal(pts.prod_flow) + " m³/h");
    setSpark(svg, "pw-sp", getSparkSamples(data, "cond_us"), 32, 478, 504, 52);

    var mode = Math.round(numVal(pts, "sys_mode", 1));
    var modeTxt = mode === 0 ? "停机" : (mode === 2 ? "冲洗" : "制水");
    setText(svg, "pw-cmd-mode", modeTxt);
    setText(svg, "pw-cmd-raw", boolVal(pts, "raw_pump_cmd") ? "运行" : "停止");
    setText(svg, "pw-cmd-hp", boolVal(pts, "hp_pump_cmd") ? "运行" : "停止");
    setText(svg, "pw-cmd-sup", boolVal(pts, "supply_pump_cmd") ? "运行" : "停止");
    setText(svg, "pw-cmd-fls", boolVal(pts, "flush_valve_cmd") ? "开启" : "关闭");
    setText(svg, "pw-sp-cond", fmtVal(pts.cond_alarm_sp) + " μS");
  }

  /* ==================== 5. WASTEWATER TREATMENT (wastewater) ==================== */

  function tplWastewater() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="wastewater" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("工业污水处理站 (WWT) 全流程监控", "WASTEWATER · 调节池 → 提升泵 → 混凝加药池 → 斜管沉淀池 → 生化曝气池 → 清水排放池 → 电动排放阀"),

      '  <rect x="14" y="62" width="1172" height="314" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',

      /* Process Piping */
      pipe3D("166,274 218,274", { width: 9, core: "#78350F", flow: "#FBBF24", bind: "ww-f-lift" }),
      pipe3D("250,242 250,186 306,186", { width: 9, core: "#78350F", flow: "#FBBF24", bind: "ww-f-mix", marker: "pwArrAmber" }),
      pipe3D("464,196 520,196", { width: 9, core: "#334155", flow: "#FBBF24", bind: "ww-f-sed", marker: "pwArrAmber" }),
      pipe3D("682,196 736,196", { width: 9, core: "#0F766E", flow: "#2DD4BF", bind: "ww-f-bio", marker: "pwArrCyan" }),
      pipe3D("906,196 958,196", { width: 9, core: "#0369A1", flow: "#38BDF8", bind: "ww-f-eff", marker: "pwArrCyan" }),
      pipe3D("1076,270 1172,270", { width: 10, core: "#0369A1", flow: "#4ADE80", bind: "ww-f-out", marker: "pwArrGreen" }),

      /* 1. Equalization Basin */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="34" y="152" width="132" height="162" rx="6" fill="url(#pwDarkMetalV)" stroke="#64748B" stroke-width="1.4"/>',
      '    <clipPath id="clip-ww-eq"><rect x="42" y="164" width="116" height="142" rx="3"/></clipPath>',
      '    <rect x="42" y="164" width="116" height="142" rx="3" fill="#0B1220"/>',
      '    <g clip-path="url(#clip-ww-eq)">',
      '      <rect data-bind="ww-eq-fill" x="42" y="214" width="116" height="92" fill="url(#pwWasteWater)"/>',
      '      <path data-bind="ww-eq-wave" d="" fill="none" stroke="#FDE68A" stroke-width="1.6"/>',
      "    </g>",
      '    <rect x="42" y="164" width="116" height="142" rx="3" fill="url(#pwGlass)"/>',
      '    <text data-bind="ww-eq-lvl" class="scada-num" x="100" y="246" text-anchor="middle" fill="#F8FAFC" font-size="16" font-weight="700">--%</text>',
      '    <text x="100" y="334" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">调节池 EQ BASIN</text>',
      "  </g>",

      /* Lift Pump */
      pump3D(234, 274, 24, "ww-lift-p", "提升泵", "lift_pump_cmd"),

      /* 2. Coagulation & Dosing Basin with Spinning Mixer */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="306" y="152" width="158" height="162" rx="6" fill="url(#pwDarkMetalV)" stroke="#64748B" stroke-width="1.4"/>',
      '    <rect x="314" y="176" width="142" height="130" rx="3" fill="url(#pwWasteWater)"/>',
      '    <rect x="314" y="164" width="142" height="142" rx="3" fill="url(#pwGlass)"/>',
      /* Mixer Motor & Blades */
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="mixer_cmd">',
      '      <rect class="scada-ctrl-box" x="366" y="114" width="38" height="28" rx="4" fill="url(#pwBlueBody)" stroke="#60A5FA" stroke-width="1.1"/>',
      '      <line x1="385" y1="142" x2="385" y2="256" stroke="#CBD5E1" stroke-width="4"/>',
      '      <g class="scada-impeller" data-bind="ww-mix-imp" data-running="1">',
      '        <rect x="351" y="251" width="68" height="9" rx="4" fill="#38BDF8"/>',
      '        <rect x="380" y="236" width="10" height="38" rx="4" fill="#7DD3FC"/>',
      "      </g>",
      "    </g>",
      /* Chemical Dosing Tank & Metering Pump */
      '    <rect x="424" y="92" width="44" height="46" rx="5" fill="url(#pwTankAmberH)" stroke="#FBBF24" stroke-width="1"/>',
      '    <text x="446" y="119" text-anchor="middle" fill="#0F172A" font-size="9.5" font-weight="800">加药</text>',
      '    <circle data-bind="ww-dose-led" cx="446" cy="146" r="5" fill="#4ADE80"/>',
      '    <text x="385" y="334" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">混凝加药反应池</text>',
      "  </g>",

      /* 3. Inclined Tube Sedimentation Tank */
      '  <g filter="url(#pwShadow)">',
      '    <polygon points="520,152 682,152 682,268 622,314 580,314 520,268" fill="url(#pwDarkMetalV)" stroke="#64748B" stroke-width="1.4"/>',
      '    <polygon points="528,176 674,176 674,264 618,306 584,306 528,264" fill="url(#pwRawWater)"/>',
      /* Inclined Lamella Tubes */
      '    <line x1="544" y1="242" x2="574" y2="188" stroke="#94A3B8" stroke-width="2.2"/>',
      '    <line x1="564" y1="242" x2="594" y2="188" stroke="#94A3B8" stroke-width="2.2"/>',
      '    <line x1="584" y1="242" x2="614" y2="188" stroke="#94A3B8" stroke-width="2.2"/>',
      '    <line x1="604" y1="242" x2="634" y2="188" stroke="#94A3B8" stroke-width="2.2"/>',
      '    <line x1="624" y1="242" x2="654" y2="188" stroke="#94A3B8" stroke-width="2.2"/>',
      '    <text x="601" y="334" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">斜管沉淀池</text>',
      "  </g>",

      /* 4. Biological Aeration Basin with Rising Bubbles + Roots Blower */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="736" y="152" width="170" height="162" rx="6" fill="url(#pwDarkMetalV)" stroke="#64748B" stroke-width="1.4"/>',
      '    <rect x="744" y="176" width="154" height="130" rx="3" fill="url(#pwBioWater)"/>',
      '    <rect x="756" y="294" width="130" height="7" rx="3" fill="#CBD5E1"/>',
      '    <g class="pw-bubbles" data-bind="ww-bubbles" data-active="1">',
      '      <circle cx="772" cy="284" r="3.5" fill="#CCFBF1" style="animation-delay:0s"/>',
      '      <circle cx="798" cy="288" r="4.2" fill="#99F6E4" style="animation-delay:0.4s"/>',
      '      <circle cx="824" cy="282" r="3.2" fill="#CCFBF1" style="animation-delay:0.9s"/>',
      '      <circle cx="850" cy="286" r="4.5" fill="#99F6E4" style="animation-delay:0.2s"/>',
      '      <circle cx="874" cy="284" r="3.4" fill="#CCFBF1" style="animation-delay:1.1s"/>',
      "    </g>",
      '    <rect x="744" y="164" width="154" height="142" rx="3" fill="url(#pwGlass)"/>',
      '    <text x="821" y="334" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">生化曝气池</text>',
      "  </g>",
      pump3D(821, 108, 22, "ww-blow-p", "", "blower_cmd"),
      '  <text x="876" y="112" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">曝气鼓风机</text>',

      /* 5. Effluent Discharge Basin + Motorized Valve */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="958" y="152" width="118" height="162" rx="6" fill="url(#pwDarkMetalV)" stroke="#64748B" stroke-width="1.4"/>',
      '    <clipPath id="clip-ww-eff"><rect x="966" y="164" width="102" height="142" rx="3"/></clipPath>',
      '    <rect x="966" y="164" width="102" height="142" rx="3" fill="#0B1220"/>',
      '    <g clip-path="url(#clip-ww-eff)">',
      '      <rect data-bind="ww-eff-fill" x="966" y="232" width="102" height="74" fill="url(#pwWaterBlue)"/>',
      '      <path data-bind="ww-eff-wave" d="" fill="none" stroke="#E0F2FE" stroke-width="1.6"/>',
      "    </g>",
      '    <rect x="966" y="164" width="102" height="142" rx="3" fill="url(#pwGlass)"/>',
      '    <text data-bind="ww-eff-lvl" class="scada-num" x="1017" y="246" text-anchor="middle" fill="#F8FAFC" font-size="16" font-weight="700">--%</text>',
      '    <text x="1017" y="334" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">清水排放池</text>',
      "  </g>",
      '  <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="discharge_valve_cmd">',
      '    <circle class="scada-ctrl-box" cx="1124" cy="270" r="19" fill="url(#pwDarkMetalV)" stroke="#4ADE80" stroke-width="1.8"/>',
      '    <line data-bind="ww-vlv-disc" x1="1110" y1="270" x2="1138" y2="270" stroke="#4ADE80" stroke-width="4" stroke-linecap="round"/>',
      '    <text data-bind="ww-vlv-txt" x="1124" y="306" text-anchor="middle" fill="var(--sc-green)" font-size="10" font-weight="700">排放阀开</text>',
      "  </g>",

      /* Bottom Row: Online Water Quality Analyzers + Controls */
      '  <rect x="14" y="386" width="548" height="160" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="408" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">在线环保水质监测仪表</text>',
      '  <text x="28" y="432" fill="var(--sc-text-dim)" font-size="10">出水 pH</text>',
      '  <text data-bind="ww-ph" class="scada-num" x="28" y="456" fill="var(--sc-green)" font-size="19" font-weight="700">--</text>',
      '  <text x="128" y="432" fill="var(--sc-text-dim)" font-size="10">ORP 电位</text>',
      '  <text data-bind="ww-orp" class="scada-num" x="128" y="456" fill="var(--sc-cyan)" font-size="18" font-weight="700">-- mV</text>',
      '  <text x="242" y="432" fill="var(--sc-text-dim)" font-size="10">COD 浓度</text>',
      '  <text data-bind="ww-cod" class="scada-num" x="242" y="456" fill="var(--sc-amber)" font-size="18" font-weight="700">-- mg/L</text>',
      '  <text x="358" y="432" fill="var(--sc-text-dim)" font-size="10">氨氮 NH₃-N</text>',
      '  <text data-bind="ww-nh3" class="scada-num" x="358" y="456" fill="var(--sc-cyan)" font-size="18" font-weight="700">-- mg/L</text>',
      '  <text x="466" y="432" fill="var(--sc-text-dim)" font-size="10">排放流量</text>',
      '  <text data-bind="ww-flow" class="scada-num" x="466" y="456" fill="var(--sc-green)" font-size="18" font-weight="700">-- m³/h</text>',
      sparkBox(28, 474, 520, 60, "ww-sp", "#4ADE80", "pwSparkGreen"),

      '  <rect x="574" y="386" width="612" height="160" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="588" y="408" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">污水处理远程控制与加药设定</text>',
      ctrlPill(588, 420, 188, 32, "lift_pump_cmd", "提升泵", "ww-cmd-lift", "cyan"),
      ctrlPill(786, 420, 188, 32, "blower_cmd", "曝气风机", "ww-cmd-blow", "cyan"),
      ctrlPill(984, 420, 188, 32, "mixer_cmd", "搅拌机", "ww-cmd-mix", "cyan"),
      ctrlPill(588, 460, 188, 32, "dosing_freq_sp", "加药频率", "ww-sp-dose", "amber"),
      ctrlPill(786, 460, 188, 32, "discharge_valve_cmd", "排放阀", "ww-cmd-vlv", "cyan"),
      ctrlPill(984, 460, 188, 32, "ph_low_sp", "pH下限", "ww-sp-phl", "cyan"),
      ctrlPill(588, 500, 188, 32, "ph_high_sp", "pH上限", "ww-sp-phh", "cyan"),
      "</svg>"
    ].join("\n");
  }

  function updWastewater(svg, data) {
    var pts = (data && data.points) || {};
    var liftRun = boolVal(pts, "lift_pump_run");
    var blowRun = boolVal(pts, "blower_run");
    var mixRun = boolVal(pts, "mixer_run");
    var doseRun = boolVal(pts, "dosing_pump_run");
    var vlvOpen = boolVal(pts, "discharge_valve_fb");

    updateHeaderStatus(svg, data, liftRun ? "lift_pump_run" : (blowRun ? "blower_run" : "lift_pump_run"));

    setAttr(svg, "ww-lift-p-imp", "data-running", liftRun ? "1" : "0");
    setAttr(svg, "ww-lift-p-ring", "stroke", liftRun ? "#4ADE80" : "#64748B");
    setAttr(svg, "ww-blow-p-imp", "data-running", blowRun ? "1" : "0");
    setAttr(svg, "ww-blow-p-ring", "stroke", blowRun ? "#4ADE80" : "#64748B");
    setAttr(svg, "ww-mix-imp", "data-running", mixRun ? "1" : "0");
    setAttr(svg, "ww-bubbles", "data-active", blowRun ? "1" : "0");
    setAttr(svg, "ww-dose-led", "fill", doseRun ? "#4ADE80" : "#64748B");

    setAttr(svg, "ww-f-lift", "data-active", liftRun ? "1" : "0");
    setAttr(svg, "ww-f-mix", "data-active", liftRun ? "1" : "0");
    setAttr(svg, "ww-f-sed", "data-active", liftRun ? "1" : "0");
    setAttr(svg, "ww-f-bio", "data-active", liftRun || blowRun ? "1" : "0");
    setAttr(svg, "ww-f-eff", "data-active", liftRun ? "1" : "0");
    setAttr(svg, "ww-f-out", "data-active", vlvOpen ? "1" : "0");

    setAttr(svg, "ww-vlv-disc", "transform", vlvOpen ? "rotate(0 1124 270)" : "rotate(90 1124 270)");
    setAttr(svg, "ww-vlv-disc", "stroke", vlvOpen ? "#4ADE80" : "#F87171");
    setAttr(svg, "ww-vlv-txt", "fill", vlvOpen ? "var(--sc-green)" : "var(--sc-red)");
    setText(svg, "ww-vlv-txt", vlvOpen ? "排放阀开" : "排放阀关");

    setTankLevel(svg, "ww-eq", numVal(pts, "eq_tank_lvl", 0), 164, 142, 42, 116);
    setText(svg, "ww-eq-lvl", fmtVal(pts.eq_tank_lvl) + "%");
    setTankLevel(svg, "ww-eff", numVal(pts, "eff_tank_lvl", 0), 164, 142, 966, 102);
    setText(svg, "ww-eff-lvl", fmtVal(pts.eff_tank_lvl) + "%");

    setText(svg, "ww-ph", fmtVal(pts.ph_val));
    setText(svg, "ww-orp", fmtVal(pts.orp_mv) + " mV");
    setText(svg, "ww-cod", fmtVal(pts.cod_mgl) + " mg/L");
    setText(svg, "ww-nh3", fmtVal(pts.nh3n_mgl) + " mg/L");
    setText(svg, "ww-flow", fmtVal(pts.eff_flow) + " m³/h");
    setSpark(svg, "ww-sp", getSparkSamples(data, "ph_val"), 32, 478, 512, 52);

    setText(svg, "ww-cmd-lift", boolVal(pts, "lift_pump_cmd") ? "运行" : "停止");
    setText(svg, "ww-cmd-blow", boolVal(pts, "blower_cmd") ? "运行" : "停止");
    setText(svg, "ww-cmd-mix", boolVal(pts, "mixer_cmd") ? "运行" : "停止");
    setText(svg, "ww-sp-dose", fmtVal(pts.dosing_freq_sp) + " Hz");
    setText(svg, "ww-cmd-vlv", boolVal(pts, "discharge_valve_cmd") ? "开启" : "关闭");
    setText(svg, "ww-sp-phl", fmtVal(pts.ph_low_sp));
    setText(svg, "ww-sp-phh", fmtVal(pts.ph_high_sp));
  }

  /* ==================== 6. SAFETY MONITOR (safety_monitor - READ ONLY) ==================== */

  function tplSafetyMonitor() {
    var lockBadge = [
      '    <rect x="876" y="17" width="296" height="30" rx="15" fill="var(--sc-amber-soft)" stroke="var(--sc-amber)" stroke-width="1.5"/>',
      '    <rect x="892" y="27" width="12" height="10" rx="2" fill="none" stroke="var(--sc-amber)" stroke-width="1.6"/>',
      '    <path d="M 895,27 V 24 A 3,3 0 0 1 901,24 V 27" fill="none" stroke="var(--sc-amber)" stroke-width="1.6"/>',
      '    <text x="914" y="36" fill="var(--sc-amber)" font-size="12" font-weight="800">只监不控 · 安全硬件锁定 (READ-ONLY)</text>'
    ].join("\n");

    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="safety_monitor" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("消防水务与漏液 / 气体安全监测站", "SAFETY MONITOR · 依据消防与安防规范：本模块仅提供实时监视与联锁告警，无任何远程写入接口", lockBadge),

      /* Left Zone: Fire Water Pool, Pumps & Dual Pressure Dials */
      '  <rect x="14" y="64" width="602" height="482" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="32" y="90" fill="var(--sc-red)" font-size="12.5" font-weight="800">消防水务与管网稳压监测 FIRE WATER SYSTEM</text>',

      /* Fire Water Tank (2.5D Stainless Steel Panel Pool) */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="34" y="114" width="222" height="218" rx="8" fill="url(#pwSteelH)" stroke="#64748B" stroke-width="1.5"/>',
      '    <clipPath id="clip-sf-tank"><rect x="44" y="128" width="202" height="194" rx="4"/></clipPath>',
      '    <rect x="44" y="128" width="202" height="194" rx="4" fill="#0B1220"/>',
      '    <g clip-path="url(#clip-sf-tank)">',
      '      <rect data-bind="sf-tank-fill" x="44" y="144" width="202" height="178" fill="url(#pwWaterBlue)"/>',
      '      <path data-bind="sf-tank-wave" d="" fill="none" stroke="#E0F2FE" stroke-width="2"/>',
      "    </g>",
      '    <rect x="44" y="128" width="202" height="194" rx="4" fill="url(#pwGlass)"/>',
      '    <text x="145" y="196" text-anchor="middle" fill="#E0F2FE" font-size="12" font-weight="700">消防高位 / 储备水池</text>',
      '    <text data-bind="sf-tank-val" class="scada-num" x="145" y="232" text-anchor="middle" fill="#FFFFFF" font-size="28" font-weight="800">--%</text>',
      "  </g>",

      /* Fire Pipe & Pump Status Panel */
      pipe3D("256,266 334,266", { width: 11, core: "#991B1B", flow: "#F87171", bind: "sf-flow", active: false }),
      pump3D(364, 266, 28, "sf-pump", "消防主泵", null),
      pipe3D("394,266 472,266 472,208", { width: 10, core: "#991B1B", flow: "#F87171", bind: "sf-flow2", active: false }),

      /* Dual Fire Network Pressure Dials */
      gaugeDial(472, 166, 44, "sf-spk", "喷淋管网压力", "MPa", "0", "1.6"),
      gaugeDial(548, 316, 44, "sf-hyd", "消火栓管网压力", "MPa", "0", "1.6"),

      /* Fire Pump 3 Status Lamps */
      '  <rect x="34" y="390" width="562" height="136" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="50" y="414" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">消防泵组控制柜状态指示（硬件直采）</text>',
      '  <rect x="50" y="432" width="166" height="76" rx="8" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="1"/>',
      '  <circle data-bind="sf-led-auto" cx="80" cy="470" r="11" fill="#4ADE80"/>',
      '  <text x="104" y="465" fill="var(--sc-text-dim)" font-size="10.5">自动巡检状态</text>',
      '  <text data-bind="sf-txt-auto" x="104" y="486" fill="var(--sc-green)" font-size="14" font-weight="700">自动就绪</text>',

      '  <rect x="232" y="432" width="166" height="76" rx="8" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="1"/>',
      '  <circle data-bind="sf-led-run" cx="262" cy="470" r="11" fill="#64748B"/>',
      '  <text x="286" y="465" fill="var(--sc-text-dim)" font-size="10.5">消防泵运行</text>',
      '  <text data-bind="sf-txt-run" x="286" y="486" fill="var(--sc-text-dim)" font-size="14" font-weight="700">待命静止</text>',

      '  <rect x="414" y="432" width="166" height="76" rx="8" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="1"/>',
      '  <circle data-bind="sf-led-flt" cx="444" cy="470" r="11" fill="#64748B"/>',
      '  <text x="468" y="465" fill="var(--sc-text-dim)" font-size="10.5">消防泵故障</text>',
      '  <text data-bind="sf-txt-flt" x="468" y="486" fill="var(--sc-text-dim)" font-size="14" font-weight="700">正常无故障</text>',

      /* Right Zone: Leak Detection & Gas Safety Monitors */
      '  <rect x="630" y="64" width="556" height="482" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="648" y="90" fill="var(--sc-amber)" font-size="12.5" font-weight="800">楼层漏液与气体安全监测 LEAK &amp; GAS SAFETY</text>',

      /* Leak Zone Card */
      '  <g class="pw-blink" data-bind="sf-leak-box" data-alarm="0">',
      '    <rect data-bind="sf-leak-bg" x="650" y="108" width="516" height="106" rx="9" fill="var(--sc-panel)" stroke="var(--sc-green)" stroke-width="1.5"/>',
      '    <text x="670" y="136" fill="var(--sc-text-sub)" font-size="12" font-weight="700">楼层区域漏液感应绳回路 LEAK DETECTION</text>',
      '    <polyline points="670,174 716,174 734,158 756,190 778,158 800,190 818,174 920,174" fill="none" data-bind="sf-leak-wire" stroke="#4ADE80" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <text data-bind="sf-leak-txt" x="1146" y="178" text-anchor="end" fill="var(--sc-green)" font-size="20" font-weight="800">回路干燥正常</text>',
      "  </g>",

      /* Combustible Gas Detector (%LEL) */
      '  <rect x="650" y="230" width="516" height="148" rx="9" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="670" y="256" fill="var(--sc-text-sub)" font-size="12" font-weight="700">可燃气体在线检测仪 COMBUSTIBLE GAS (%LEL)</text>',
      '  <text data-bind="sf-lel-val" class="scada-num" x="1146" y="262" text-anchor="end" fill="var(--sc-green)" font-size="24" font-weight="800">-- %LEL</text>',
      '  <rect x="670" y="276" width="476" height="14" rx="7" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="0.9"/>',
      '  <rect data-bind="sf-lel-bar" data-base-fill="var(--sc-green)" x="670" y="276" width="10" height="14" rx="7" fill="var(--sc-green)"/>',
      sparkBox(670, 302, 476, 62, "sf-sp", "#38BDF8", "pwSparkCyan"),

      /* Toxic Gas Detector (ppm) */
      '  <rect x="650" y="394" width="516" height="132" rx="9" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="670" y="422" fill="var(--sc-text-sub)" font-size="12" font-weight="700">有毒气体在线检测仪 TOXIC GAS (ppm)</text>',
      '  <text data-bind="sf-tox-val" class="scada-num" x="1146" y="430" text-anchor="end" fill="var(--sc-cyan)" font-size="24" font-weight="800">-- ppm</text>',
      '  <rect x="670" y="452" width="476" height="16" rx="8" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="0.9"/>',
      '  <rect data-bind="sf-tox-bar" data-base-fill="var(--sc-cyan)" x="670" y="452" width="10" height="16" rx="8" fill="var(--sc-cyan)"/>',
      '  <text x="670" y="498" fill="var(--sc-text-dim)" font-size="11">一级预警阈值：10% LEL / 10 ppm · 二级紧急联锁阈值：25% LEL / 25 ppm</text>',
      "</svg>"
    ].join("\n");
  }

  function updSafetyMonitor(svg, data) {
    var pts = (data && data.points) || {};
    var name = getDeviceName(data, "");
    if (name) setText(svg, "dev-name", name);

    var tankLvl = numVal(pts, "fire_tank_lvl", 0);
    setTankLevel(svg, "sf-tank", tankLvl, 128, 194, 44, 202);
    setText(svg, "sf-tank-val", fmtVal(pts.fire_tank_lvl) + "%");

    var spk = numVal(pts, "sprinkler_press", 0);
    var hyd = numVal(pts, "hydrant_press", 0);
    setGaugeNeedle(svg, "sf-spk", spk, 0, 1.6, 472, 166);
    setText(svg, "sf-spk-val", fmtVal(pts.sprinkler_press));
    setGaugeNeedle(svg, "sf-hyd", hyd, 0, 1.6, 548, 316);
    setText(svg, "sf-hyd-val", fmtVal(pts.hydrant_press));

    var pAuto = boolVal(pts, "fire_pump_auto");
    var pRun = boolVal(pts, "fire_pump_run");
    var pFlt = boolVal(pts, "fire_pump_fault");

    setAttr(svg, "sf-pump-imp", "data-running", pRun ? "1" : "0");
    setAttr(svg, "sf-pump-ring", "stroke", pFlt ? "#EF4444" : (pRun ? "#4ADE80" : "#64748B"));
    setAttr(svg, "sf-flow", "data-active", pRun ? "1" : "0");
    setAttr(svg, "sf-flow2", "data-active", pRun ? "1" : "0");

    setAttr(svg, "sf-led-auto", "fill", pAuto ? "#4ADE80" : "#FBBF24");
    setText(svg, "sf-txt-auto", pAuto ? "自动就绪" : "手动模式");
    setAttr(svg, "sf-txt-auto", "fill", pAuto ? "var(--sc-green)" : "var(--sc-amber)");

    setAttr(svg, "sf-led-run", "fill", pRun ? "#EF4444" : "#64748B");
    setText(svg, "sf-txt-run", pRun ? "应急启动" : "待命静止");
    setAttr(svg, "sf-txt-run", "fill", pRun ? "var(--sc-red)" : "var(--sc-text-dim)");

    setAttr(svg, "sf-led-flt", "fill", pFlt ? "#EF4444" : "#4ADE80");
    setText(svg, "sf-txt-flt", pFlt ? "泵组故障" : "正常无故障");
    setAttr(svg, "sf-txt-flt", "fill", pFlt ? "var(--sc-red)" : "var(--sc-green)");

    var leak = boolVal(pts, "leak_zone_alarm");
    setAttr(svg, "sf-leak-box", "data-alarm", leak ? "1" : "0");
    setAttr(svg, "sf-leak-bg", "stroke", leak ? "var(--sc-red)" : "var(--sc-green)");
    setAttr(svg, "sf-leak-wire", "stroke", leak ? "#EF4444" : "#4ADE80");
    setAttr(svg, "sf-leak-txt", "fill", leak ? "var(--sc-red)" : "var(--sc-green)");
    setText(svg, "sf-leak-txt", leak ? "漏液报警触发!" : "回路干燥正常");

    var lel = numVal(pts, "gas_lel_pct", 0);
    var tox = numVal(pts, "gas_toxic_ppm", 0);
    setText(svg, "sf-lel-val", fmtVal(pts.gas_lel_pct) + " %LEL");
    setAttr(svg, "sf-lel-val", "fill", lel >= 25 ? "var(--sc-red)" : (lel >= 10 ? "var(--sc-amber)" : "var(--sc-green)"));
    setBarWidth(svg, "sf-lel-bar", lel, 50, 476, 0.2, 0.5);

    setText(svg, "sf-tox-val", fmtVal(pts.gas_toxic_ppm) + " ppm");
    setAttr(svg, "sf-tox-val", "fill", tox >= 25 ? "var(--sc-red)" : (tox >= 10 ? "var(--sc-amber)" : "var(--sc-cyan)"));
    setBarWidth(svg, "sf-tox-bar", tox, 50, 476, 0.2, 0.5);

    setSpark(svg, "sf-sp", getSparkSamples(data, "gas_lel_pct"), 674, 306, 468, 54);
  }

  /* ==================== 7. POWER DISTRIBUTION & DRY TRANSFORMER (power_dist) ==================== */

  function tplPowerDist() {
    function tempColumn(x, bindPrefix, label) {
      return [
        "  <g>",
        '    <rect x="' + x + '" y="128" width="44" height="172" rx="8" fill="#0B1220" stroke="#475569" stroke-width="1.2"/>',
        '    <rect data-bind="' + bindPrefix + '-bar" x="' + (x + 6) + '" y="210" width="32" height="84" rx="5" fill="#4ADE80"/>',
        '    <rect x="' + x + '" y="128" width="44" height="172" rx="8" fill="url(#pwGlass)"/>',
        '    <text data-bind="' + bindPrefix + '-val" class="scada-num" x="' + (x + 22) + '" y="118" text-anchor="middle" fill="var(--sc-text)" font-size="12" font-weight="700">--℃</text>',
        '    <text x="' + (x + 22) + '" y="320" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5" font-weight="700">' + escHtml(label) + "</text>",
        "  </g>"
      ].join("\n");
    }

    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="power_dist" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("10kV / 0.4kV 干式变压器与低压配电监测", "POWER DISTRIBUTION · 10kV 一次母线 → 高压断路器 → 三相环氧干式变压器 → 0.4kV 低压配电母排"),

      '  <rect x="14" y="62" width="1172" height="314" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',

      /* 10kV Incoming Busbar & HV Breaker */
      '  <rect x="34" y="96" width="236" height="10" rx="4" fill="#EA580C" stroke="#FDBA74" stroke-width="1"/>',
      '  <text x="152" y="88" text-anchor="middle" fill="#FDBA74" font-size="11" font-weight="700">10kV 高压进线铜母排</text>',
      pipe3D("152,106 152,166", { width: 8, core: "#EA580C", flow: "#FBBF24", bind: "pd-f-hv" }),
      /* Breaker Cabinet */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="92" y="166" width="120" height="114" rx="8" fill="url(#pwDarkMetalV)" stroke="#64748B" stroke-width="1.4"/>',
      '    <text x="152" y="188" text-anchor="middle" fill="#CBD5E1" font-size="10.5" font-weight="700">主高压断路器</text>',
      '    <circle cx="152" cy="208" r="5" fill="#FBBF24"/>',
      '    <circle cx="152" cy="252" r="5" fill="#FBBF24"/>',
      '    <line data-bind="pd-brk-arm" x1="152" y1="252" x2="152" y2="208" stroke="#4ADE80" stroke-width="5" stroke-linecap="round"/>',
      '    <text data-bind="pd-brk-txt" x="152" y="272" text-anchor="middle" fill="#4ADE80" font-size="11" font-weight="700">合闸带电</text>',
      "  </g>",
      pipe3D("152,280 152,326 306,326 306,124 446,124", { width: 8, core: "#EA580C", flow: "#FBBF24", bind: "pd-f-in" }),

      /* 2.5D Three-Phase Cast-Resin Dry-Type Transformer */
      '  <g id="pd-transformer" filter="url(#pwShadow)">',
      /* Top Porcelain Insulators (3 phases) */
      '    <rect x="440" y="96" width="16" height="30" rx="4" fill="url(#pwSteelH)" stroke="#94A3B8" stroke-width="1"/>',
      '    <rect x="524" y="96" width="16" height="30" rx="4" fill="url(#pwSteelH)" stroke="#94A3B8" stroke-width="1"/>',
      '    <rect x="608" y="96" width="16" height="30" rx="4" fill="url(#pwSteelH)" stroke="#94A3B8" stroke-width="1"/>',
      /* Upper Silicon Steel Core Yoke */
      '    <rect x="394" y="126" width="276" height="24" rx="4" fill="url(#pwSteelV)" stroke="#334155" stroke-width="1.2"/>',
      /* Three Copper Cast-Resin Coils (A, B, C) */
      '    <rect x="412" y="150" width="72" height="126" rx="10" fill="url(#pwCopperH)" stroke="#FDBA74" stroke-width="1.3"/>',
      '    <rect x="496" y="150" width="72" height="126" rx="10" fill="url(#pwCopperH)" stroke="#FDBA74" stroke-width="1.3"/>',
      '    <rect x="580" y="150" width="72" height="126" rx="10" fill="url(#pwCopperH)" stroke="#FDBA74" stroke-width="1.3"/>',
      /* Cooling Duct Grooves & Phase Labels */
      '    <text x="448" y="220" text-anchor="middle" fill="#FEF3C7" font-size="18" font-weight="800">A相</text>',
      '    <text x="532" y="220" text-anchor="middle" fill="#FEF3C7" font-size="18" font-weight="800">B相</text>',
      '    <text x="616" y="220" text-anchor="middle" fill="#FEF3C7" font-size="18" font-weight="800">C相</text>',
      /* Lower Core Yoke & Base Rail */
      '    <rect x="394" y="276" width="276" height="24" rx="4" fill="url(#pwSteelV)" stroke="#334155" stroke-width="1.2"/>',
      /* Cooling Fan Assembly (Clickable -> tx_fan_cmd) */
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="tx_fan_cmd">',
      '      <rect class="scada-ctrl-box" x="412" y="306" width="240" height="36" rx="6" fill="url(#pwDarkMetalV)" stroke="#38BDF8" stroke-width="1.3"/>',
      '      <g class="scada-impeller" data-bind="pd-fan-1" data-running="1">',
      '        <circle cx="448" cy="324" r="11" fill="#0B1220" stroke="#38BDF8" stroke-width="1.4"/>',
      '        <line x1="440" y1="324" x2="456" y2="324" stroke="#38BDF8" stroke-width="2.2"/>',
      '        <line x1="448" y1="316" x2="448" y2="332" stroke="#38BDF8" stroke-width="2.2"/>',
      "      </g>",
      '      <g class="scada-impeller" data-bind="pd-fan-2" data-running="1">',
      '        <circle cx="532" cy="324" r="11" fill="#0B1220" stroke="#38BDF8" stroke-width="1.4"/>',
      '        <line x1="524" y1="324" x2="540" y2="324" stroke="#38BDF8" stroke-width="2.2"/>',
      '        <line x1="532" y1="316" x2="532" y2="332" stroke="#38BDF8" stroke-width="2.2"/>',
      "      </g>",
      '      <g class="scada-impeller" data-bind="pd-fan-3" data-running="1">',
      '        <circle cx="616" cy="324" r="11" fill="#0B1220" stroke="#38BDF8" stroke-width="1.4"/>',
      '        <line x1="608" y1="324" x2="624" y2="324" stroke="#38BDF8" stroke-width="2.2"/>',
      '        <line x1="616" y1="316" x2="616" y2="332" stroke="#38BDF8" stroke-width="2.2"/>',
      "      </g>",
      '      <text data-bind="pd-fan-txt" x="532" y="362" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">底部横流冷却风机：运行中</text>',
      "    </g>",
      "  </g>",

      /* 0.4kV Outgoing Busbar */
      pipe3D("670,214 776,214", { width: 10, core: "#0284C7", flow: "#38BDF8", bind: "pd-f-lv", marker: "pwArrCyan" }),
      '  <text x="724" y="198" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">0.4kV 母排</text>',

      /* Right Panel: 4 Vertical Thermal Columns */
      '  <rect x="786" y="84" width="380" height="270" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="976" y="102" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">三相绕组与母排温升监测 (℃)</text>',
      tempColumn(816, "pd-ta", "A相绕组"),
      tempColumn(906, "pd-tb", "B相绕组"),
      tempColumn(996, "pd-tc", "C相绕组"),
      tempColumn(1086, "pd-tbus", "母排温度"),

      /* Bottom Row: 3-Phase Voltage, Current, Power + Sparkline + Fan Control */
      '  <rect x="14" y="386" width="290" height="160" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="408" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">三相线电压 LINE VOLTAGE (V)</text>',
      '  <text x="28" y="446" fill="var(--sc-amber)" font-size="12" font-weight="700">Uab</text>',
      '  <text data-bind="pd-uab" class="scada-num" x="288" y="448" text-anchor="end" fill="var(--sc-text)" font-size="18" font-weight="700">-- V</text>',
      '  <text x="28" y="486" fill="var(--sc-green)" font-size="12" font-weight="700">Ubc</text>',
      '  <text data-bind="pd-ubc" class="scada-num" x="288" y="488" text-anchor="end" fill="var(--sc-text)" font-size="18" font-weight="700">-- V</text>',
      '  <text x="28" y="526" fill="var(--sc-red)" font-size="12" font-weight="700">Uca</text>',
      '  <text data-bind="pd-uca" class="scada-num" x="288" y="528" text-anchor="end" fill="var(--sc-text)" font-size="18" font-weight="700">-- V</text>',

      '  <rect x="316" y="386" width="290" height="160" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="330" y="408" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">三相负荷电流 CURRENT (A)</text>',
      '  <text x="330" y="446" fill="var(--sc-amber)" font-size="12" font-weight="700">Ia</text>',
      '  <text data-bind="pd-ia" class="scada-num" x="590" y="448" text-anchor="end" fill="var(--sc-cyan)" font-size="18" font-weight="700">-- A</text>',
      '  <text x="330" y="486" fill="var(--sc-green)" font-size="12" font-weight="700">Ib</text>',
      '  <text data-bind="pd-ib" class="scada-num" x="590" y="488" text-anchor="end" fill="var(--sc-cyan)" font-size="18" font-weight="700">-- A</text>',
      '  <text x="330" y="526" fill="var(--sc-red)" font-size="12" font-weight="700">Ic</text>',
      '  <text data-bind="pd-ic" class="scada-num" x="590" y="528" text-anchor="end" fill="var(--sc-cyan)" font-size="18" font-weight="700">-- A</text>',

      '  <rect x="618" y="386" width="568" height="160" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="634" y="408" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">总有功功率与功率因数</text>',
      '  <text data-bind="pd-pkw" class="scada-num" x="634" y="448" fill="var(--sc-amber)" font-size="24" font-weight="800">-- kW</text>',
      '  <text x="820" y="432" fill="var(--sc-text-dim)" font-size="10.5">总功率因数 PF</text>',
      '  <text data-bind="pd-pf" class="scada-num" x="820" y="454" fill="var(--sc-green)" font-size="20" font-weight="800">--</text>',
      ctrlPill(954, 412, 216, 40, "tx_fan_cmd", "冷却风机控制", "pd-cmd-fan", "cyan"),
      sparkBox(634, 472, 536, 62, "pd-sp", "#FBBF24", "pwSparkAmber"),
      "</svg>"
    ].join("\n");
  }

  function updPowerDist(svg, data) {
    var pts = (data && data.points) || {};
    updateHeaderStatus(svg, data, "breaker_state");

    var brk = boolVal(pts, "breaker_state");
    var trip = boolVal(pts, "trip_fault");
    var fan = boolVal(pts, "tx_fan_run");

    setAttr(svg, "pd-f-hv", "data-active", "1");
    setAttr(svg, "pd-f-in", "data-active", brk ? "1" : "0");
    setAttr(svg, "pd-f-lv", "data-active", brk ? "1" : "0");

    setAttr(svg, "pd-brk-arm", "x2", brk ? "152" : "178");
    setAttr(svg, "pd-brk-arm", "stroke", trip ? "#EF4444" : (brk ? "#4ADE80" : "#94A3B8"));
    setAttr(svg, "pd-brk-txt", "fill", trip ? "#EF4444" : (brk ? "#4ADE80" : "#94A3B8"));
    setText(svg, "pd-brk-txt", trip ? "跳闸故障!" : (brk ? "合闸带电" : "已分闸"));

    setAttr(svg, "pd-fan-1", "data-running", fan ? "1" : "0");
    setAttr(svg, "pd-fan-2", "data-running", fan ? "1" : "0");
    setAttr(svg, "pd-fan-3", "data-running", fan ? "1" : "0");
    setText(svg, "pd-fan-txt", "底部横流冷却风机：" + (fan ? "运行中" : "已停机"));

    function setTempCol(prefix, val, warn, alarm) {
      var h = Math.max(6, (clamp(val, 0, 140) / 140) * 160);
      setAttr(svg, prefix + "-bar", "y", (294 - h).toFixed(1));
      setAttr(svg, prefix + "-bar", "height", h.toFixed(1));
      setAttr(svg, prefix + "-bar", "fill", val >= alarm ? "#EF4444" : (val >= warn ? "#FBBF24" : "#4ADE80"));
      setText(svg, prefix + "-val", fmtNum(val, 1) + "℃");
    }
    setTempCol("pd-ta", numVal(pts, "tx_temp_a", 0), 85, 110);
    setTempCol("pd-tb", numVal(pts, "tx_temp_b", 0), 85, 110);
    setTempCol("pd-tc", numVal(pts, "tx_temp_c", 0), 85, 110);
    setTempCol("pd-tbus", numVal(pts, "busbar_temp", 0), 70, 90);

    setText(svg, "pd-uab", fmtVal(pts.u_ab) + " V");
    setText(svg, "pd-ubc", fmtVal(pts.u_bc) + " V");
    setText(svg, "pd-uca", fmtVal(pts.u_ca) + " V");
    setText(svg, "pd-ia", fmtVal(pts.i_a) + " A");
    setText(svg, "pd-ib", fmtVal(pts.i_b) + " A");
    setText(svg, "pd-ic", fmtVal(pts.i_c) + " A");
    setText(svg, "pd-pkw", fmtVal(pts.p_kw) + " kW");
    setText(svg, "pd-pf", fmtVal(pts.pf));
    setText(svg, "pd-cmd-fan", boolVal(pts, "tx_fan_cmd") ? "运行" : "停止");
    setSpark(svg, "pd-sp", getSparkSamples(data, "p_kw"), 638, 476, 528, 54);
  }

  /* ==================== 8. UPS & DIESEL GENERATOR (ups_generator) ==================== */

  function tplUpsGenerator() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="ups_generator" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("UPS 不间断电源与应急柴油发电机组", "UPS & GENERATOR · 双变换 UPS 能量流 + 蓄电池组 + ATS 双电源切换 + 应急柴发与日用油箱"),

      /* Left Panel: UPS Cabinet & Dynamic Energy Flow */
      '  <rect x="14" y="62" width="606" height="484" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="32" y="88" fill="var(--sc-cyan)" font-size="12.5" font-weight="800">UPS 双变换工业机柜与动态能量流</text>',
      '  <rect data-bind="ug-mode-bg" x="434" y="72" width="168" height="26" rx="13" fill="var(--sc-green-soft)" stroke="var(--sc-green)" stroke-width="1.2"/>',
      '  <text data-bind="ug-mode-txt" x="518" y="89" text-anchor="middle" fill="var(--sc-green)" font-size="11.5" font-weight="700">在线双变换模式</text>',

      /* UPS Energy Flow Bus Lines */
      pipe3D("52,188 158,188", { width: 8, core: "#1E3A8A", flow: "#38BDF8", bind: "ug-f-mains", marker: "pwArrCyan" }),
      pipe3D("108,188 108,128 498,128 498,188", { width: 7, core: "#475569", flow: "#FBBF24", bind: "ug-f-bypass", active: false, marker: "pwArrAmber" }),
      '  <text data-bind="ug-byp-lbl" x="304" y="118" text-anchor="middle" fill="var(--sc-text-dim)" font-size="10.5" font-weight="700">静态旁路支路 STATIC BYPASS</text>',
      pipe3D("252,188 344,188", { width: 8, core: "#1E3A8A", flow: "#4ADE80", bind: "ug-f-dc", marker: "pwArrGreen" }),
      pipe3D("298,188 298,274", { width: 8, core: "#14532D", flow: "#4ADE80", bind: "ug-f-batt" }),
      pipe3D("438,188 536,188", { width: 9, core: "#14532D", flow: "#4ADE80", bind: "ug-f-load", marker: "pwArrGreen" }),

      /* Rectifier & Inverter 2.5D Modules inside UPS Cabinet */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="158" y="152" width="94" height="72" rx="7" fill="url(#pwDarkMetalV)" stroke="#38BDF8" stroke-width="1.4"/>',
      '    <text x="205" y="182" text-anchor="middle" fill="#38BDF8" font-size="12" font-weight="800">AC / DC</text>',
      '    <text x="205" y="204" text-anchor="middle" fill="#CBD5E1" font-size="10.5">整流充电器</text>',

      '    <rect x="344" y="152" width="94" height="72" rx="7" fill="url(#pwDarkMetalV)" stroke="#4ADE80" stroke-width="1.4"/>',
      '    <text x="391" y="182" text-anchor="middle" fill="#4ADE80" font-size="12" font-weight="800">DC / AC</text>',
      '    <text x="391" y="204" text-anchor="middle" fill="#CBD5E1" font-size="10.5">高频逆变器</text>',
      "  </g>",

      /* Mains & Load Terminal Badges */
      '  <rect x="26" y="166" width="54" height="44" rx="6" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '  <text x="53" y="192" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">市电</text>',
      '  <rect x="536" y="162" width="68" height="52" rx="6" fill="var(--sc-panel)" stroke="var(--sc-green)" stroke-width="1.3"/>',
      '  <text x="570" y="184" text-anchor="middle" fill="var(--sc-text-dim)" font-size="9.5">关键负载</text>',
      '  <text data-bind="ug-load-pct" class="scada-num" x="570" y="204" text-anchor="middle" fill="var(--sc-green)" font-size="13.5" font-weight="800">--%</text>',

      /* Battery Bank Cabinet with Segmented Charge Cells */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="134" y="274" width="330" height="106" rx="8" fill="url(#pwDarkMetalV)" stroke="#4ADE80" stroke-width="1.3"/>',
      '    <text x="150" y="298" fill="#CBD5E1" font-size="11.5" font-weight="700">蓄电池组 BATTERY BANK</text>',
      '    <text data-bind="ug-batt-soc" class="scada-num" x="448" y="300" text-anchor="end" fill="#4ADE80" font-size="18" font-weight="800">--%</text>',
      '    <rect x="150" y="312" width="298" height="24" rx="5" fill="#0B1220" stroke="#475569" stroke-width="1"/>',
      '    <rect data-bind="ug-soc-bar" data-base-fill="var(--sc-green)" x="154" y="316" width="240" height="16" rx="3" fill="var(--sc-green)"/>',
      '    <text data-bind="ug-batt-vt" class="scada-num" x="299" y="362" text-anchor="middle" fill="#94A3B8" font-size="11.5" font-weight="700">电池电压 -- V · 环境温度 -- ℃</text>',
      "  </g>",

      /* UPS Load Power Sparkline */
      '  <rect x="30" y="396" width="574" height="134" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="46" y="420" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">UPS 输出有功功率趋势 (近1h)</text>',
      '  <text data-bind="ug-pwr" class="scada-num" x="588" y="422" text-anchor="end" fill="var(--sc-amber)" font-size="18" font-weight="800">-- kW</text>',
      sparkBox(46, 434, 542, 82, "ug-sp", "#4ADE80", "pwSparkGreen"),

      /* Right Panel: ATS + Diesel Generator + Day Fuel Tank */
      '  <rect x="634" y="62" width="552" height="484" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="652" y="88" fill="var(--sc-amber)" font-size="12.5" font-weight="800">应急柴油发电机组与 ATS 双电源切换</text>',

      /* ATS Dual Power Switch Box */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="652" y="106" width="170" height="106" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="737" y="128" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">ATS 双电源位置</text>',
      '    <text x="678" y="156" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">市电</text>',
      '    <text x="796" y="156" text-anchor="end" fill="var(--sc-amber)" font-size="10.5" font-weight="700">柴发</text>',
      '    <circle cx="696" cy="168" r="5" fill="#38BDF8"/>',
      '    <circle cx="778" cy="168" r="5" fill="#FBBF24"/>',
      '    <circle cx="737" cy="192" r="5" fill="#E2E8F0"/>',
      '    <line data-bind="ug-ats-arm" x1="737" y1="192" x2="696" y2="168" stroke="#38BDF8" stroke-width="4" stroke-linecap="round"/>',
      '    <text data-bind="ug-ats-txt" x="737" y="206" text-anchor="middle" fill="var(--sc-cyan)" font-size="10" font-weight="700">市电主供</text>',
      "  </g>",

      /* Day Fuel Tank (Vertical Tank with Amber Diesel Level) */
      verticalVessel(1038, 108, 126, 198, { grad: "pwSteelH", bind: "ug-fuel", fluidGrad: "pwOilAmber", label: "日用柴油箱" }),
      '  <text data-bind="ug-fuel-val" class="scada-num" x="1101" y="220" text-anchor="middle" fill="#0F172A" font-size="17" font-weight="800">--%</text>',

      /* 2.5D Diesel Generator Body */
      '  <g filter="url(#pwShadow)">',
      /* Exhaust Silencer & Stack */
      '    <rect x="854" y="106" width="110" height="22" rx="11" fill="url(#pwSteelV)" stroke="#475569" stroke-width="1.1"/>',
      '    <rect x="936" y="128" width="12" height="24" fill="#64748B"/>',
      /* Main Generator Canopy & Engine Block */
      '    <rect x="840" y="152" width="174" height="132" rx="8" fill="url(#pwYellowGen)" stroke="#FDE68A" stroke-width="1.4"/>',
      '    <rect x="832" y="284" width="190" height="14" rx="3" fill="url(#pwDarkMetalV)" stroke="#475569" stroke-width="1"/>',
      /* Radiator Grille & Spinning Cooling Fan */
      '    <rect x="854" y="168" width="66" height="96" rx="5" fill="#0F172A" stroke="#78350F" stroke-width="1.2"/>',
      '    <g class="scada-impeller" data-bind="ug-gen-fan" data-running="0">',
      '      <circle cx="887" cy="216" r="24" fill="#1E293B" stroke="#FBBF24" stroke-width="1.4"/>',
      '      <line x1="868" y1="216" x2="906" y2="216" stroke="#FBBF24" stroke-width="3"/>',
      '      <line x1="887" y1="197" x2="887" y2="235" stroke="#FBBF24" stroke-width="3"/>',
      "    </g>",
      '    <rect x="930" y="168" width="72" height="96" rx="5" fill="#0B1220" stroke="#F59E0B" stroke-width="1"/>',
      '    <text x="966" y="190" text-anchor="middle" fill="#94A3B8" font-size="9.5">冷却液温度</text>',
      '    <text data-bind="ug-cool-t" class="scada-num" x="966" y="216" text-anchor="middle" fill="#38BDF8" font-size="16" font-weight="800">-- ℃</text>',
      '    <text data-bind="ug-gen-st" x="966" y="248" text-anchor="middle" fill="#94A3B8" font-size="11.5" font-weight="700">待机就绪</text>',
      '    <text x="927" y="318" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">柴油发电机组 DIESEL GENSET</text>',
      "  </g>",

      /* Generator Status Badges + L3 High-Risk Test Button */
      '  <rect x="652" y="344" width="516" height="186" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="670" y="368" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">柴发状态与高危空载试机控制 (L3)</text>',
      '  <rect x="670" y="384" width="148" height="48" rx="7" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="1"/>',
      '  <text x="684" y="403" fill="var(--sc-text-dim)" font-size="10">自动模式</text>',
      '  <text data-bind="ug-gen-auto" x="684" y="422" fill="var(--sc-green)" font-size="13" font-weight="700">自动就绪</text>',

      '  <rect x="832" y="384" width="148" height="48" rx="7" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="1"/>',
      '  <text x="846" y="403" fill="var(--sc-text-dim)" font-size="10">运行状态</text>',
      '  <text data-bind="ug-gen-run" x="846" y="422" fill="var(--sc-text-dim)" font-size="13" font-weight="700">静止待命</text>',

      '  <rect x="994" y="384" width="156" height="48" rx="7" fill="var(--sc-duct-front)" stroke="var(--sc-border)" stroke-width="1"/>',
      '  <text x="1008" y="403" fill="var(--sc-text-dim)" font-size="10">机组故障</text>',
      '  <text data-bind="ug-gen-flt" x="1008" y="422" fill="var(--sc-green)" font-size="13" font-weight="700">无故障</text>',

      ctrlPill(670, 452, 480, 46, "gen_test_cmd", "⚠ L3 高危操作 · 柴油发电机空载试机指令", "ug-cmd-test", "danger"),
      "</svg>"
    ].join("\n");
  }

  function updUpsGenerator(svg, data) {
    var pts = (data && data.points) || {};
    var genRun = boolVal(pts, "gen_run");
    var genAuto = boolVal(pts, "gen_auto");
    var genFlt = boolVal(pts, "gen_fault");
    var bypAlarm = boolVal(pts, "bypass_alarm");
    var upsMode = Math.round(numVal(pts, "ups_mode", 1));
    var atsMains = boolVal(pts, "ats_pos");

    updateHeaderStatus(svg, data, "ats_pos");

    var modeMap = { 1: "在线双变换模式", 2: "蓄电池逆变供电", 3: "静态旁路供电" };
    var modeCol = upsMode === 3 || bypAlarm ? "var(--sc-amber)" : (upsMode === 2 ? "var(--sc-cyan)" : "var(--sc-green)");
    setText(svg, "ug-mode-txt", modeMap[upsMode] || "在线双变换模式");
    setAttr(svg, "ug-mode-txt", "fill", modeCol);
    setAttr(svg, "ug-mode-bg", "stroke", modeCol);

    setAttr(svg, "ug-f-mains", "data-active", upsMode !== 2 ? "1" : "0");
    setAttr(svg, "ug-f-dc", "data-active", upsMode !== 3 ? "1" : "0");
    setAttr(svg, "ug-f-batt", "data-active", upsMode === 2 ? "1" : "0");
    setAttr(svg, "ug-f-bypass", "data-active", upsMode === 3 || bypAlarm ? "1" : "0");
    setAttr(svg, "ug-byp-lbl", "fill", upsMode === 3 || bypAlarm ? "var(--sc-amber)" : "var(--sc-text-dim)");
    setAttr(svg, "ug-f-load", "data-active", "1");

    setText(svg, "ug-load-pct", fmtVal(pts.load_pct) + "%");
    setText(svg, "ug-pwr", fmtVal(pts.power_kw) + " kW");
    setSpark(svg, "ug-sp", getSparkSamples(data, "power_kw"), 50, 438, 534, 74);

    var soc = clamp(numVal(pts, "batt_soc", 0), 0, 100);
    setText(svg, "ug-batt-soc", fmtVal(pts.batt_soc) + "%");
    setBarWidth(svg, "ug-soc-bar", soc, 100, 290, 0, 0);
    setAttr(svg, "ug-soc-bar", "fill", soc < 30 ? "var(--sc-red)" : (soc < 60 ? "var(--sc-amber)" : "var(--sc-green)"));
    setText(svg, "ug-batt-vt", "电池电压 " + fmtVal(pts.batt_volt) + " V · 环境温度 " + fmtVal(pts.batt_temp) + " ℃");

    setAttr(svg, "ug-ats-arm", "x2", atsMains ? "696" : "778");
    setAttr(svg, "ug-ats-arm", "stroke", atsMains ? "#38BDF8" : "#FBBF24");
    setAttr(svg, "ug-ats-txt", "fill", atsMains ? "var(--sc-cyan)" : "var(--sc-amber)");
    setText(svg, "ug-ats-txt", atsMains ? "市电主供" : "柴发备供");

    setTankLevel(svg, "ug-fuel", numVal(pts, "fuel_lvl", 0), 136, 142, 1055, 92);
    setText(svg, "ug-fuel-val", fmtVal(pts.fuel_lvl) + "%");

    setAttr(svg, "ug-gen-fan", "data-running", genRun ? "1" : "0");
    setText(svg, "ug-cool-t", fmtVal(pts.coolant_temp) + " ℃");
    setText(svg, "ug-gen-st", genFlt ? "机组故障" : (genRun ? "运行发电中" : "待机就绪"));
    setAttr(svg, "ug-gen-st", "fill", genFlt ? "#EF4444" : (genRun ? "#4ADE80" : "#94A3B8"));

    setText(svg, "ug-gen-auto", genAuto ? "自动就绪" : "手动模式");
    setAttr(svg, "ug-gen-auto", "fill", genAuto ? "var(--sc-green)" : "var(--sc-amber)");
    setText(svg, "ug-gen-run", genRun ? "正在运行" : "静止待命");
    setAttr(svg, "ug-gen-run", "fill", genRun ? "var(--sc-green)" : "var(--sc-text-dim)");
    setText(svg, "ug-gen-flt", genFlt ? "存在故障!" : "无故障");
    setAttr(svg, "ug-gen-flt", "fill", genFlt ? "var(--sc-red)" : "var(--sc-green)");
    setText(svg, "ug-cmd-test", boolVal(pts, "gen_test_cmd") ? "试机中" : "点击发起试机");
  }

  /* ==================== L2 AIR & GAS STATION OVERVIEW ==================== */

  function buildAirStationSvg(data) {
    var d = data || {};
    var bCode = escHtml(d.building_code || "A");
    var comps = Array.isArray(d.air_compressors) ? d.air_compressors : [];
    var gases = Array.isArray(d.gas_stations) ? d.gas_stations : [];

    var compActive = comps.some(function (c) {
      return c.points && c.points.run && Number(c.points.run.value) >= 0.5;
    }) ? "1" : "0";
    var gasActive = gases.some(function (g) {
      return g.points && g.points.run && Number(g.points.run.value) >= 0.5;
    }) ? "1" : "0";

    var compNodes = [];
    if (comps.length === 0) {
      compNodes.push(
        '    <rect x="34" y="214" width="268" height="128" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border)" stroke-dasharray="5 4"/>',
        '    <text x="168" y="282" text-anchor="middle" fill="var(--sc-text-dim)" font-size="12">该楼栋暂无空压机组</text>'
      );
    } else {
      var cStep = comps.length > 1 ? Math.min(132, Math.floor(296 / comps.length)) : 140;
      for (var i = 0; i < Math.min(comps.length, 3); i++) {
        var c = comps[i];
        var cy = 196 + i * cStep;
        var cp = c.points || {};
        var cRun = cp.run && Number(cp.run.value) >= 0.5;
        var cStroke = c.alarm_count > 0 ? "var(--sc-red)" : (cRun ? "var(--sc-green)" : "var(--sc-border-strong)");
        compNodes.push(
          '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-device-id="' + c.id + '">',
          '      <rect class="scada-ctrl-box" x="34" y="' + cy + '" width="268" height="114" rx="8" fill="var(--sc-panel)" stroke="' + cStroke + '" stroke-width="1.5" filter="url(#pwShadow)"/>',
          '      <rect x="46" y="' + (cy + 14) + '" width="56" height="84" rx="5" fill="url(#pwBlueBody)" stroke="#60A5FA" stroke-width="1"/>',
          '      <circle cx="74" cy="' + (cy + 56) + '" r="18" fill="#0B1220" stroke="' + (cRun ? "#4ADE80" : "#64748B") + '" stroke-width="1.6"/>',
          '      <g class="scada-impeller" data-running="' + (cRun ? "1" : "0") + '">',
          '        <line x1="62" y1="' + (cy + 56) + '" x2="86" y2="' + (cy + 56) + '" stroke="#38BDF8" stroke-width="2.5"/>',
          '        <line x1="74" y1="' + (cy + 44) + '" x2="74" y2="' + (cy + 68) + '" stroke="#38BDF8" stroke-width="2.5"/>',
          "      </g>",
          '      <text x="114" y="' + (cy + 28) + '" fill="var(--sc-text)" font-size="13" font-weight="700">' + escHtml(c.name) + "</text>",
          '      <text x="290" y="' + (cy + 28) + '" text-anchor="end" fill="' + (cRun ? "var(--sc-green)" : "var(--sc-text-dim)") + '" font-size="11" font-weight="700">' + (cRun ? "运行" : "停机") + "</text>",
          '      <text class="scada-num" x="114" y="' + (cy + 56) + '" fill="var(--sc-cyan)" font-size="12">排气 ' + fmtVal(cp.discharge_press) + " MPa · " + fmtVal(cp.discharge_temp) + " ℃</text>",
          '      <text class="scada-num" x="114" y="' + (cy + 78) + '" fill="var(--sc-amber)" font-size="12">功率 ' + fmtVal(cp.power_kw) + " kW · 电流 " + fmtVal(cp.current_a) + " A</text>",
          '      <text x="114" y="' + (cy + 98) + '" fill="var(--sc-text-dim)" font-size="10">点击进入 L3 详细工艺监控 →</text>',
          "    </g>"
        );
      }
    }

    var gasNodes = [];
    if (gases.length === 0) {
      gasNodes.push(
        '    <rect x="876" y="214" width="290" height="128" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border)" stroke-dasharray="5 4"/>',
        '    <text x="1021" y="282" text-anchor="middle" fill="var(--sc-text-dim)" font-size="12">该楼栋暂无制氮 / 气体站</text>'
      );
    } else {
      var gStep = gases.length > 1 ? Math.min(132, Math.floor(296 / gases.length)) : 140;
      for (var j = 0; j < Math.min(gases.length, 3); j++) {
        var g = gases[j];
        var gy = 196 + j * gStep;
        var gp = g.points || {};
        var gRun = gp.run && Number(gp.run.value) >= 0.5;
        var gStroke = g.alarm_count > 0 ? "var(--sc-red)" : (gRun ? "var(--sc-cyan)" : "var(--sc-border-strong)");
        gasNodes.push(
          '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-device-id="' + g.id + '">',
          '      <rect class="scada-ctrl-box" x="876" y="' + gy + '" width="290" height="114" rx="8" fill="var(--sc-panel)" stroke="' + gStroke + '" stroke-width="1.5" filter="url(#pwShadow)"/>',
          /* Mini Dual PSA Towers */
          '      <rect x="890" y="' + (gy + 16) + '" width="24" height="78" rx="10" fill="url(#pwTankGreenH)" stroke="#4ADE80" stroke-width="1"/>',
          '      <rect x="920" y="' + (gy + 16) + '" width="24" height="78" rx="10" fill="url(#pwTankAmberH)" stroke="#FBBF24" stroke-width="1"/>',
          '      <text x="956" y="' + (gy + 28) + '" fill="var(--sc-text)" font-size="13" font-weight="700">' + escHtml(g.name) + "</text>",
          '      <text x="1154" y="' + (gy + 28) + '" text-anchor="end" fill="' + (gRun ? "var(--sc-green)" : "var(--sc-text-dim)") + '" font-size="11" font-weight="700">' + (gRun ? "产氮中" : "停机") + "</text>",
          '      <text class="scada-num" x="956" y="' + (gy + 56) + '" fill="var(--sc-green)" font-size="12.5" font-weight="700">纯度 ' + fmtVal(gp.n2_purity) + "% · 流量 " + fmtVal(gp.flow_nm3h) + " Nm³/h</text>",
          '      <text class="scada-num" x="956" y="' + (gy + 78) + '" fill="var(--sc-cyan)" font-size="12">压力 ' + fmtVal(gp.header_press) + " MPa · 液位 " + fmtVal(gp.tank_lvl) + "%</text>",
          '      <text x="956" y="' + (gy + 98) + '" fill="var(--sc-text-dim)" font-size="10">点击进入 L3 制氮站监控 →</text>',
          "    </g>"
        );
      }
    }

    return [
      '<svg class="scada-plant-svg scada-air-station-svg" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      /* Header */
      '  <rect x="16" y="10" width="1168" height="44" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <rect x="26" y="19" width="5" height="26" rx="2.5" fill="var(--sc-cyan)"/>',
      '  <text x="40" y="34" fill="var(--sc-text)" font-size="15" font-weight="700">' + bCode + '栋 · L2 空压与工业气体站群控总图</text>',
      '  <text x="1168" y="36" text-anchor="end" fill="var(--sc-text-dim)" font-size="11">空压机 → 冷干机 → 主储气罐 → 车间供气 &amp; PSA 制氮站 · 点击任意设备节点下钻 L3</text>',

      /* Top 4 KPI Cards */
      '  <g id="as-kpis">',
      '    <rect x="16" y="64" width="282" height="70" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="32" y="86" fill="var(--sc-text-sub)" font-size="11" font-weight="700">空压与气体站总功率 TOTAL POWER</text>',
      '    <text class="scada-num" x="32" y="120" fill="var(--sc-amber)" font-size="25" font-weight="700">' + fmtNum(d.total_power_kw, 1) + ' <tspan font-size="13" fill="var(--sc-text-sub)">kW</tspan></text>',

      '    <rect x="312" y="64" width="282" height="70" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="328" y="86" fill="var(--sc-text-sub)" font-size="11" font-weight="700">压缩空气母管压力 HEADER PRESS</text>',
      '    <text class="scada-num" x="328" y="120" fill="var(--sc-cyan)" font-size="25" font-weight="700">' + fmtNum(d.header_press, 2) + ' <tspan font-size="13" fill="var(--sc-text-sub)">MPa</tspan></text>',

      '    <rect x="608" y="64" width="282" height="70" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="624" y="86" fill="var(--sc-text-sub)" font-size="11" font-weight="700">冷干机压力露点 DRYER DEW POINT</text>',
      '    <text class="scada-num" x="624" y="120" fill="var(--sc-cyan)" font-size="25" font-weight="700">' + fmtNum(d.dryer_dew_t, 1) + ' <tspan font-size="13" fill="var(--sc-text-sub)">℃</tspan></text>',

      '    <rect x="904" y="64" width="280" height="70" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="920" y="86" fill="var(--sc-text-sub)" font-size="11" font-weight="700">氮气纯度 / 产气量 N₂ PURITY</text>',
      '    <text class="scada-num" x="920" y="120" fill="var(--sc-green)" font-size="24" font-weight="700">' + fmtNum(d.n2_purity, 2) + '% <tspan font-size="12.5" fill="var(--sc-text-sub)">' + fmtNum(d.n2_flow_nm3h, 1) + " Nm³/h</tspan></text>",
      "  </g>",

      /* Central 3D Closed-Loop Air & Gas Network */
      '  <rect x="16" y="146" width="1168" height="400" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.3"/>',
      '  <text x="168" y="176" text-anchor="middle" fill="var(--sc-cyan)" font-size="12" font-weight="700">螺杆空压机群 COMPRESSORS</text>',
      '  <text x="588" y="176" text-anchor="middle" fill="var(--sc-amber)" font-size="12" font-weight="700">干燥净化与主储气缓冲站</text>',
      '  <text x="1021" y="176" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">PSA 制氮机与气体站 GAS STATIONS</text>',

      /* Connecting 3D Pipelines */
      pipe3D("302,254 398,254", { width: 11, core: "#475569", flow: "#FBBF24", active: compActive === "1", marker: "pwArrAmber" }),
      flange(350, 254, false),
      pipe3D("534,254 624,254", { width: 11, core: "#475569", flow: "#38BDF8", active: compActive === "1", marker: "pwArrCyan" }),
      flange(580, 254, false),
      pipe3D("756,254 872,254", { width: 11, core: "#475569", flow: "#4ADE80", active: compActive === "1" || gasActive === "1", marker: "pwArrGreen" }),
      flange(814, 254, false),
      /* Branch to Plant Utility Header */
      pipe3D("690,396 690,468 418,468", { width: 10, core: "#334155", flow: "#38BDF8", active: compActive === "1", marker: "pwArrCyan" }),
      pipe3D("1021,396 1021,468 784,468", { width: 10, core: "#334155", flow: "#4ADE80", active: gasActive === "1", marker: "pwArrGreen" }),

      /* Center Dryer Unit */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="398" y="200" width="136" height="162" rx="8" fill="url(#pwSteelV)" stroke="#64748B" stroke-width="1.3"/>',
      '    <rect x="412" y="216" width="108" height="62" rx="5" fill="#0B1220" stroke="#38BDF8" stroke-width="1.1"/>',
      '    <text x="466" y="236" text-anchor="middle" fill="#94A3B8" font-size="10">压力露点</text>',
      '    <text class="scada-num" x="466" y="264" text-anchor="middle" fill="#38BDF8" font-size="18" font-weight="700">' + fmtNum(d.dryer_dew_t, 1) + " ℃</text>",
      '    <text x="466" y="314" text-anchor="middle" fill="#0F172A" font-size="12" font-weight="800">冷冻式干燥机</text>',
      '    <text x="466" y="334" text-anchor="middle" fill="#1E293B" font-size="10" font-weight="700">精密过滤除水</text>',
      "  </g>",

      /* Center Master Air Receiver Tank */
      verticalVessel(624, 194, 132, 198, { grad: "pwTankCyanH", label: "主储气缓冲罐" }),
      '  <rect x="646" y="256" width="88" height="44" rx="6" fill="#0B1220" stroke="#38BDF8" stroke-width="1.1"/>',
      '  <text class="scada-num" x="690" y="284" text-anchor="middle" fill="#38BDF8" font-size="15" font-weight="800">' + fmtNum(d.header_press, 2) + " MPa</text>",

      /* Bottom Distribution Header Bars */
      '  <rect x="34" y="446" width="382" height="48" rx="8" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '  <text x="225" y="475" text-anchor="middle" fill="var(--sc-cyan)" font-size="11.5" font-weight="700">压缩空气主母管 → 至各楼层工艺气动设备</text>',

      '  <rect x="434" y="446" width="348" height="48" rx="8" fill="var(--sc-panel)" stroke="var(--sc-green)" stroke-width="1.2"/>',
      '  <text x="608" y="475" text-anchor="middle" fill="var(--sc-green)" font-size="11.5" font-weight="700">高纯氮气主母管 → 至洁净车间保护气终端</text>',

      compNodes.join("\n"),
      gasNodes.join("\n"),
      "</svg>"
    ].join("\n");
  }

  /* ==================== SYSTEM ARCHITECTURE TOPOLOGY SVG ==================== */

  function renderArchitectureSvg(archData) {
    var a = archData || {};
    var totalDev = Number(a.total_devices || 0);
    var onlineDev = Number(a.online_devices || 0);
    var offlineDev = Number(a.offline_devices || Math.max(0, totalDev - onlineDev));
    var rate = totalDev > 0 ? Math.round((onlineDev / totalDev) * 100) : 0;
    var protos = Array.isArray(a.protocols) && a.protocols.length
      ? a.protocols
      : [{ protocol: a.data_mode || "simulate", total: totalDev, online: onlineDev, offline: offlineDev }];
    var protoNodes = a.protocol_nodes || {};
    var discMap = a.disciplines_summary || {};

    var discLabels = {
      hvac: "暖通空调",
      air_gas: "空压气体",
      water: "纯水污水",
      power: "变配电UPS",
      safety: "消防安全"
    };
    var discKeys = Object.keys(discMap);
    if (!discKeys.length) {
      discKeys = ["hvac", "air_gas", "water", "power", "safety"];
    }
    var discPills = [];
    var dCount = Math.min(discKeys.length, 5);
    var dW = 112;
    var dGap = 10;
    var dStart = 356;
    for (var di = 0; di < dCount; di++) {
      var dk = discKeys[di];
      var dv = discMap[dk] || { total: 0, online: 0 };
      var dx = dStart + di * (dW + dGap);
      discPills.push(
        '    <rect x="' + dx + '" y="46" width="' + dW + '" height="44" rx="7" fill="var(--sc-panel-2)" stroke="var(--sc-border-strong)" stroke-width="1"/>',
        '    <text x="' + (dx + dW / 2) + '" y="64" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10" font-weight="700">' + escHtml(discLabels[dk] || dk) + "</text>",
        '    <text class="scada-num" x="' + (dx + dW / 2) + '" y="82" text-anchor="middle" fill="var(--sc-green)" font-size="11.5" font-weight="700">' + (dv.online || 0) + " / " + (dv.total || 0) + "</text>"
      );
    }

    var protoCards = [];
    var pCount = Math.min(protos.length, 4);
    var pAreaW = 900;
    var pCardW = Math.min(276, Math.floor((pAreaW - (pCount - 1) * 18) / Math.max(1, pCount)));
    var pStartX = Math.round((960 - (pCount * pCardW + (pCount - 1) * 18)) / 2);

    for (var pi = 0; pi < pCount; pi++) {
      var p = protos[pi];
      var px = pStartX + pi * (pCardW + 18);
      var pcx = px + pCardW / 2;
      var pName = String(p.protocol || "unknown").toUpperCase();
      var pOnline = Number(p.online || 0);
      var pTotal = Number(p.total || 0);
      var pRate = pTotal > 0 ? Math.round((pOnline / pTotal) * 100) : 0;
      var pCol = p.offline > 0 ? "var(--sc-amber)" : "var(--sc-cyan)";

      /* Uplink Bus Line */
      protoCards.push(
        '    <polyline points="' + pcx + ",172 " + pcx + ',132" fill="none" stroke="#334155" stroke-width="5"/>',
        '    <polyline class="scada-flow-line" data-active="1" points="' + pcx + ",172 " + pcx + ',132" fill="none" stroke="#38BDF8" stroke-width="2.4"/>',
        '    <rect x="' + px + '" y="172" width="' + pCardW + '" height="62" rx="8" fill="var(--sc-panel)" stroke="' + pCol + '" stroke-width="1.4" filter="url(#pwShadow)"/>',
        '    <text x="' + (px + 14) + '" y="196" fill="' + pCol + '" font-size="12.5" font-weight="800">' + escHtml(pName) + " 总线</text>",
        '    <text class="scada-num" x="' + (px + pCardW - 14) + '" y="196" text-anchor="end" fill="var(--sc-green)" font-size="11.5" font-weight="700">' + pRate + "% 在线</text>",
        '    <text class="scada-num" x="' + (px + 14) + '" y="220" fill="var(--sc-text-dim)" font-size="10.5">在线 ' + pOnline + " · 离线 " + (p.offline || 0) + " · 共 " + pTotal + " 台</text>"
      );

      /* Downlink to Device Nodes */
      var nodes = Array.isArray(protoNodes[p.protocol]) ? protoNodes[p.protocol] : [];
      protoCards.push(
        '    <line x1="' + pcx + '" y1="234" x2="' + pcx + '" y2="262" stroke="#475569" stroke-width="2" stroke-dasharray="4 3"/>',
        '    <rect x="' + px + '" y="262" width="' + pCardW + '" height="156" rx="8" fill="var(--sc-panel-2)" stroke="var(--sc-border)" stroke-width="1"/>'
      );

      var maxShow = 5;
      for (var ni = 0; ni < Math.min(nodes.length, maxShow); ni++) {
        var nd = nodes[ni];
        var ny = 276 + ni * 25;
        var dotCol = nd.online ? "#4ADE80" : "#EF4444";
        protoCards.push(
          '    <circle cx="' + (px + 18) + '" cy="' + (ny + 7) + '" r="4" fill="' + dotCol + '"/>',
          '    <text x="' + (px + 30) + '" y="' + (ny + 11) + '" fill="var(--sc-text)" font-size="11" font-weight="600">' + escHtml(nd.name || ("#" + nd.id)) + "</text>",
          '    <text x="' + (px + pCardW - 12) + '" y="' + (ny + 11) + '" text-anchor="end" fill="var(--sc-text-dim)" font-size="9.5">' + escHtml(nd.equipment_type || "") + "</text>"
        );
      }
      if (nodes.length > maxShow) {
        protoCards.push(
          '    <text x="' + pcx + '" y="408" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">+ 其余 ' + (nodes.length - maxShow) + " 台协议节点在线汇聚</text>"
        );
      } else if (nodes.length === 0) {
        protoCards.push(
          '    <text x="' + pcx + '" y="344" text-anchor="middle" fill="var(--sc-text-dim)" font-size="11">暂无已登记节点</text>'
        );
      }
    }

    return [
      '<svg class="scada-arch-svg" viewBox="0 0 960 436" width="100%" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      '  <rect x="8" y="8" width="944" height="420" rx="10" fill="var(--sc-duct-front)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',

      /* Layer 1: QECS Platform Core + SQLite WAL + 5 Disciplines */
      '  <rect x="24" y="20" width="912" height="94" rx="9" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.4" filter="url(#pwShadow)"/>',
      '  <rect x="38" y="34" width="196" height="66" rx="7" fill="url(#pwBlueBody)" stroke="#60A5FA" stroke-width="1.2"/>',
      '  <text x="136" y="56" text-anchor="middle" fill="#FFFFFF" font-size="13" font-weight="800">QECS 中控监测平台</text>',
      '  <text class="scada-num" x="136" y="75" text-anchor="middle" fill="#BAE6FD" font-size="10.5">模式: ' + escHtml(a.data_mode || "simulate") + " · 在线率 " + rate + "%</text>",
      '  <text class="scada-num" x="136" y="91" text-anchor="middle" fill="#4ADE80" font-size="10">点位 ' + Number(a.total_points || 0) + " · 告警 " + Number(a.active_alarms || 0) + "</text>",

      /* SQLite WAL 3D Cylinder */
      '  <g>',
      '    <ellipse cx="294" cy="86" rx="34" ry="9" fill="url(#pwSteelH)" stroke="#475569" stroke-width="1"/>',
      '    <rect x="260" y="44" width="68" height="42" fill="url(#pwSteelH)" stroke="#475569" stroke-width="1"/>',
      '    <ellipse cx="294" cy="44" rx="34" ry="9" fill="#CBD5E1" stroke="#64748B" stroke-width="1"/>',
      '    <text x="294" y="66" text-anchor="middle" fill="#0F172A" font-size="10" font-weight="800">SQLite WAL</text>',
      '    <text class="scada-num" x="294" y="80" text-anchor="middle" fill="#1E293B" font-size="9" font-weight="700">' + escHtml(fmtBytes(a.db_size_bytes)) + "</text>",
      "  </g>",
      '  <text x="356" y="37" fill="var(--sc-text-dim)" font-size="10.5" font-weight="700">五大厂务专业实时汇聚统计 (在线 / 总数)</text>',
      discPills.join("\n"),

      /* Horizontal Bus Trunk */
      '  <line x1="110" y1="132" x2="850" y2="132" stroke="#38BDF8" stroke-width="4" stroke-linecap="round"/>',
      '  <line x1="480" y1="114" x2="480" y2="132" stroke="#38BDF8" stroke-width="4"/>',
      '  <text x="480" y="152" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">工业协议采集总线 (Modbus TCP / Siemens S7 / Simulate)</text>',

      /* Layer 2 & 3: Protocol Gateways & Device Nodes */
      protoCards.join("\n"),
      "</svg>"
    ].join("\n");
  }

  /* ==================== Registry & Event Delegation ==================== */

  var TEMPLATE_BUILDERS = {
    air_compressor: { build: tplAirCompressor, update: updAirCompressor },
    vacuum_pump: { build: tplVacuumPump, update: updVacuumPump },
    gas_station: { build: tplGasStation, update: updGasStation },
    pure_water: { build: tplPureWater, update: updPureWater },
    wastewater: { build: tplWastewater, update: updWastewater },
    safety_monitor: { build: tplSafetyMonitor, update: updSafetyMonitor },
    power_dist: { build: tplPowerDist, update: updPowerDist },
    ups_generator: { build: tplUpsGenerator, update: updUpsGenerator }
  };

  function ensureDelegatedEvents(container) {
    if (!container || container._qecsPwDelegatedBound) return;
    container._qecsPwDelegatedBound = true;

    var activate = function (ev) {
      if (container._qecsPwMode === "air_station") {
        var devHit = findHitEl(ev.target, container, "data-device-id");
        if (!devHit) return;
        var devId = Number(devHit.getAttribute("data-device-id"));
        var handlers = container._qecsAirHandlers || {};
        if (!isNaN(devId) && typeof handlers.onSelectDevice === "function") {
          ev.stopPropagation();
          handlers.onSelectDevice(devId);
        }
        return;
      }

      var roleHit = findHitEl(ev.target, container, "data-role");
      if (!roleHit) return;
      var role = roleHit.getAttribute("data-role");
      var pt = resolvePointByRole(container._qecsPwLatestData, role);
      var cb = container._qecsPwOnSelectControl;
      if (pt && typeof cb === "function") {
        ev.stopPropagation();
        cb(pt);
      }
    };

    container.addEventListener("click", activate);
    container.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") {
        var attr = container._qecsPwMode === "air_station" ? "data-device-id" : "data-role";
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
    container._qecsPwMode = "device";
    container._qecsPwType = eqType;
    container._qecsPwLatestData = deviceData;
    container._qecsPwOnSelectControl = onSelectControl;
    ensureDelegatedEvents(container);

    var svg = container.querySelector(".scada-pw-svg");
    if (svg) {
      entry.update(svg, deviceData);
    }
  }

  function update(container, deviceData) {
    if (!container || !deviceData) return;
    var eqType = getEqType(deviceData);
    var entry = TEMPLATE_BUILDERS[eqType];
    if (!entry) return;

    var svg = container.querySelector(".scada-pw-svg");
    if (!svg || svg.getAttribute("data-eq-type") !== eqType) {
      render(container, deviceData, container._qecsPwOnSelectControl);
      return;
    }

    entry.update(svg, deviceData);
    container._qecsPwLatestData = deviceData;
  }

  function renderAirStation(container, data, handlers) {
    if (!container) return;
    container._qecsPwMode = "air_station";
    container._qecsAirData = data;
    container._qecsAirHandlers = handlers || {};
    container.innerHTML = buildAirStationSvg(data);
    ensureDelegatedEvents(container);
  }

  function updateAirStation(container, data) {
    if (!container || !data) return;
    renderAirStation(container, data, container._qecsAirHandlers);
  }

  window.QecsPowerWaterTemplates = {
    supports: supports,
    render: render,
    update: update,
    renderAirStation: renderAirStation,
    updateAirStation: updateAirStation,
    renderArchitectureSvg: renderArchitectureSvg
  };
})();
