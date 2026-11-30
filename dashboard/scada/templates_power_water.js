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
      '      <feDropShadow dx="0" dy="5" stdDeviation="4" flood-color="#020617" flood-opacity="0.46"/>',
      "    </filter>",
      '    <filter id="pwGlowPurple" x="-30%" y="-30%" width="160%" height="160%">',
      '      <feGaussianBlur stdDeviation="4" result="blur"/>',
      '      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>',
      "    </filter>",
      '    <filter id="pwHudGlowCyan" x="-40%" y="-40%" width="180%" height="180%">',
      '      <feGaussianBlur stdDeviation="3.2" result="blur"/>',
      '      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>',
      "    </filter>",
      '    <filter id="pwHudGlowAmber" x="-40%" y="-40%" width="180%" height="180%">',
      '      <feGaussianBlur stdDeviation="3.2" result="blur"/>',
      '      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>',
      "    </filter>",
      '    <filter id="pwHudGlowGreen" x="-40%" y="-40%" width="180%" height="180%">',
      '      <feGaussianBlur stdDeviation="3.2" result="blur"/>',
      '      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>',
      "    </filter>",
      '    <filter id="pwHudGlowRed" x="-40%" y="-40%" width="180%" height="180%">',
      '      <feGaussianBlur stdDeviation="3.2" result="blur"/>',
      '      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>',
      "    </filter>",
      /* 3D Stage Seamless Edge Feathering & Glass HUD Gradients */
      '    <linearGradient id="pwHudGlass" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#111F38" stop-opacity="0.88"/>',
      '      <stop offset="100%" stop-color="#081020" stop-opacity="0.94"/>',
      "    </linearGradient>",
      '    <radialGradient id="pwStageVignette" cx="50%" cy="50%" r="54%">',
      '      <stop offset="58%" stop-color="#0B1220" stop-opacity="0"/>',
      '      <stop offset="86%" stop-color="#0B1220" stop-opacity="0.62"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="0.98"/>',
      "    </radialGradient>",
      '    <linearGradient id="pwFadeL" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="1"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="0"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwFadeR" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="0"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="1"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwFadeT" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="1"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="0"/>',
      "    </linearGradient>",
      '    <linearGradient id="pwFadeB" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="0"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="1"/>',
      "    </linearGradient>",
      '    <clipPath id="pwStageClip">',
      '      <rect x="14" y="62" width="1172" height="356" rx="10"/>',
      "    </clipPath>",
      '    <marker id="pwArrCyan" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 0 1 L 8 5 L 0 9 z" fill="#38BDF8"/>',
      "    </marker>",
      '    <marker id="pwArrGreen" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 0 1 L 8 5 L 0 9 z" fill="#4ADE80"/>',
      "    </marker>",
      '    <marker id="pwArrAmber" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 0 1 L 8 5 L 0 9 z" fill="#FBBF24"/>',
      "    </marker>",
      '    <marker id="pwArrRed" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 0 1 L 8 5 L 0 9 z" fill="#F87171"/>',
      "    </marker>",
      '    <marker id="pwArrPurple" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 0 1 L 8 5 L 0 9 z" fill="#C084FC"/>',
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

  /* ---- 3D Digital Twin Stage + Callout + Glowing Flow Helpers ---- */

  function stage3D(imgFile) {
    return [
      '  <g id="pw-stage-3d">',
      '    <rect x="14" y="62" width="1172" height="356" rx="10" fill="#0B1220" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <g clip-path="url(#pwStageClip)">',
      '      <g stroke="#38BDF8" stroke-opacity="0.06" stroke-width="1">',
      '        <line x1="14" y1="382" x2="1186" y2="382"/><line x1="14" y1="402" x2="1186" y2="402"/>',
      '        <line x1="274" y1="62" x2="274" y2="418"/><line x1="926" y1="62" x2="926" y2="418"/>',
      "      </g>",
      '      <image href="/scada/assets/' + imgFile + '" x="225" y="62" width="750" height="356" preserveAspectRatio="xMidYMid meet"/>',
      '      <rect x="225" y="62" width="96" height="356" fill="url(#pwFadeL)"/>',
      '      <rect x="879" y="62" width="96" height="356" fill="url(#pwFadeR)"/>',
      '      <rect x="225" y="62" width="750" height="44" fill="url(#pwFadeT)"/>',
      '      <rect x="225" y="370" width="750" height="48" fill="url(#pwFadeB)"/>',
      '      <rect x="225" y="62" width="750" height="356" fill="url(#pwStageVignette)"/>',
      "    </g>",
      "  </g>"
    ].join("\n");
  }

  function hudCallout(ax, ay, ex, ey, tx, ty, color, glowId) {
    var col = color || "#38BDF8";
    var gId = glowId || "pwHudGlowCyan";
    return [
      "  <g>",
      '    <polyline points="' + ax + "," + ay + " " + ex + "," + ey + " " + tx + "," + ty + '" fill="none" stroke="' + col + '" stroke-opacity="0.78" stroke-width="1.6" stroke-linejoin="round"/>',
      '    <circle cx="' + ax + '" cy="' + ay + '" r="8.5" fill="' + col + '" fill-opacity="0.22" filter="url(#' + gId + ')"/>',
      '    <circle cx="' + ax + '" cy="' + ay + '" r="4" fill="' + col + '" stroke="#F8FAFC" stroke-width="1.2"/>',
      "  </g>"
    ].join("\n");
  }

  function glowFlow(points, opts) {
    var o = opts || {};
    var color = o.color || "#38BDF8";
    var halo = o.halo || color;
    var glow = o.glow || "pwHudGlowCyan";
    var marker = o.marker || "pwArrCyan";
    var bind = o.bind ? ' data-bind="' + o.bind + '"' : "";
    var active = o.active === false ? "0" : "1";
    var sw = o.width || 3.0;
    return [
      '  <g filter="url(#' + glow + ')">',
      '    <polyline points="' + points + '" fill="none" stroke="' + halo + '" stroke-opacity="0.38" stroke-width="' + (sw + 4.5) + '" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <polyline class="scada-flow-line"' + bind + ' data-active="' + active + '" points="' + points + '" fill="none" stroke="' + color + '" stroke-width="' + sw + '" stroke-linecap="round" stroke-linejoin="round" marker-end="url(#' + marker + ')"/>',
      "  </g>"
    ].join("\n");
  }

  /* ==================== 1. AIR COMPRESSOR (air_compressor) ==================== */

  function tplAirCompressor() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="air_compressor" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("螺杆式空气压缩机系统", "AIR COMPRESSOR · 3D 数字孪生 · 螺杆主机 / 油气分离 / 冷干机 / 储气罐联控"),

      stage3D("air_compressor_3d.jpg"),

      /* Glowing Animated Compressed Air Flow Arrows (Left Inlet -> Center -> Right Header) */
      glowFlow("262,256 322,256", { color: "#FBBF24", halo: "#D97706", glow: "pwHudGlowAmber", marker: "pwArrAmber", bind: "ac-flow-hot" }),
      '  <text x="292" y="244" text-anchor="middle" fill="#FDE68A" font-size="10.5" font-weight="700">高温压缩气</text>',
      glowFlow("520,118 680,118", { color: "#38BDF8", halo: "#0284C7", glow: "pwHudGlowCyan", marker: "pwArrCyan", bind: "ac-flow-cool", width: 2.6 }),
      '  <text x="600" y="108" text-anchor="middle" fill="#7DD3FC" font-size="10" font-weight="700">油分 · 后冷 · 冷干净化</text>',
      glowFlow("876,256 936,256", { color: "#4ADE80", halo: "#16A34A", glow: "pwHudGlowGreen", marker: "pwArrGreen", bind: "ac-flow-out" }),
      '  <text x="906" y="244" text-anchor="middle" fill="#86EFAC" font-size="10.5" font-weight="700">至供气母管</text>',

      /* 45° Glowing Callout Anchors */
      hudCallout(454, 162, 412, 120, 254, 120, "#38BDF8", "pwHudGlowCyan"),
      hudCallout(414, 324, 372, 366, 254, 366, "#FBBF24", "pwHudGlowAmber"),
      hudCallout(748, 162, 790, 120, 946, 120, "#4ADE80", "pwHudGlowGreen"),
      hudCallout(784, 324, 826, 366, 946, 366, "#38BDF8", "pwHudGlowCyan"),

      /* HUD 1 (Top-Left): Screw Compressor Running & Discharge (Clickable: start_stop_cmd) */
      '  <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="start_stop_cmd" filter="url(#pwShadow)">',
      '    <rect class="scada-ctrl-box" data-bind="ac-run-box" x="24" y="74" width="230" height="162" rx="9" fill="url(#pwHudGlass)" stroke="var(--sc-green)" stroke-width="1.5"/>',
      '    <rect x="24" y="74" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.09)"/>',
      '    <circle data-bind="ac-run-dot" cx="40" cy="88" r="4.8" fill="var(--sc-green)"/>',
      '    <text x="52" y="92" fill="#E2E8F0" font-size="11.5" font-weight="700">螺杆主机 · 运行态</text>',
      '    <text x="244" y="92" text-anchor="end" fill="#38BDF8" font-size="10" font-weight="600">⚙ 启停</text>',
      '    <line x1="34" y1="102" x2="244" y2="102" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="126" fill="#94A3B8" font-size="11">加载状态</text>',
      '    <text data-bind="ac-load-state" x="242" y="127" text-anchor="end" fill="#4ADE80" font-size="14" font-weight="800">加载产气</text>',
      '    <text x="36" y="158" fill="#94A3B8" font-size="11">排气压力</text>',
      '    <text data-bind="ac-dis-p-val" class="scada-num" x="242" y="159" text-anchor="end" fill="#38BDF8" font-size="15" font-weight="700">-- MPa</text>',
      '    <text x="36" y="190" fill="#94A3B8" font-size="11">排气温度</text>',
      '    <text data-bind="ac-dis-t" class="scada-num" x="242" y="191" text-anchor="end" fill="#FBBF24" font-size="15" font-weight="700">-- ℃</text>',
      '    <line x1="34" y1="204" x2="244" y2="204" stroke="#334155" stroke-width="1"/>',
      '    <text x="36" y="224" fill="#94A3B8" font-size="10.5">主机电流 / 功率</text>',
      '    <text data-bind="ac-cur-pwr" class="scada-num" x="242" y="224" text-anchor="end" fill="#F8FAFC" font-size="11.5" font-weight="700">-- A · -- kW</text>',
      "  </g>",

      /* HUD 2 (Bottom-Left): Electrical Load Telemetry */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="248" width="230" height="156" rx="9" fill="url(#pwHudGlass)" stroke="#F59E0B" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="24" y="248" width="230" height="28" rx="9" fill="rgba(245, 158, 11, 0.10)"/>',
      '    <circle cx="40" cy="262" r="4.5" fill="#FBBF24"/>',
      '    <text x="52" y="266" fill="#FEF3C7" font-size="11.5" font-weight="700">主机电气负荷</text>',
      '    <line x1="34" y1="276" x2="244" y2="276" stroke="#F59E0B" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="302" fill="#94A3B8" font-size="11">实时功率</text>',
      '    <text data-bind="ac-pwr" class="scada-num" x="242" y="304" text-anchor="end" fill="#FBBF24" font-size="18" font-weight="800">-- kW</text>',
      '    <text x="36" y="338" fill="#94A3B8" font-size="11">运行电流</text>',
      '    <text data-bind="ac-cur" class="scada-num" x="242" y="340" text-anchor="end" fill="#38BDF8" font-size="18" font-weight="800">-- A</text>',
      '    <line x1="34" y1="358" x2="244" y2="358" stroke="#334155" stroke-width="1"/>',
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="load_unload_cmd">',
      '      <rect class="scada-ctrl-box" x="34" y="366" width="210" height="28" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <text x="44" y="384" fill="#94A3B8" font-size="10.5">加卸载切换</text>',
      '      <text data-bind="ac-hud-lu" x="234" y="384" text-anchor="end" fill="#38BDF8" font-size="11" font-weight="700">加载 ⚙</text>',
      "    </g>",
      "  </g>",

      /* HUD 3 (Top-Right): Header Pressure & Refrigerated Dryer Dewpoint */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="74" width="230" height="142" rx="9" fill="url(#pwHudGlass)" stroke="#4ADE80" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="946" y="74" width="230" height="28" rx="9" fill="rgba(74, 222, 128, 0.10)"/>',
      '    <circle cx="962" cy="88" r="4.5" fill="#4ADE80"/>',
      '    <text x="974" y="92" fill="#DCFCE7" font-size="11.5" font-weight="700">供气母管与冷干机</text>',
      '    <line x1="956" y1="102" x2="1166" y2="102" stroke="#4ADE80" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="132" fill="#94A3B8" font-size="11">母管压力</text>',
      '    <text data-bind="ac-hdr-p-val" class="scada-num" x="1164" y="135" text-anchor="end" fill="#4ADE80" font-size="18" font-weight="800">-- MPa</text>',
      '    <text x="958" y="176" fill="#94A3B8" font-size="11">冷干机露点</text>',
      '    <text data-bind="ac-dew-t" class="scada-num" x="1164" y="179" text-anchor="end" fill="#38BDF8" font-size="18" font-weight="800">-- ℃</text>',
      '    <text x="958" y="204" fill="#64748B" font-size="9.5">标准压力露点范围：2 ~ 10 ℃</text>',
      "  </g>",

      /* HUD 4 (Bottom-Right): 3-Filter DP Health Bars */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="228" width="230" height="176" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="946" y="228" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle cx="962" cy="242" r="4.5" fill="#38BDF8"/>',
      '    <text x="974" y="246" fill="#BAE6FD" font-size="11.5" font-weight="700">三滤压差健康监测</text>',
      '    <line x1="956" y1="256" x2="1166" y2="256" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="278" fill="#94A3B8" font-size="10.5">油滤压差</text>',
      '    <text data-bind="ac-oil-dp" class="scada-num" x="1164" y="278" text-anchor="end" fill="#F8FAFC" font-size="11" font-weight="700">-- MPa</text>',
      '    <rect x="958" y="286" width="206" height="8" rx="4" fill="#1E293B"/>',
      '    <rect data-bind="ac-oil-dp-bar" data-base-fill="#38BDF8" x="958" y="286" width="40" height="8" rx="4" fill="#38BDF8"/>',
      '    <text x="958" y="322" fill="#94A3B8" font-size="10.5">空滤压差</text>',
      '    <text data-bind="ac-air-dp" class="scada-num" x="1164" y="322" text-anchor="end" fill="#F8FAFC" font-size="11" font-weight="700">-- MPa</text>',
      '    <rect x="958" y="330" width="206" height="8" rx="4" fill="#1E293B"/>',
      '    <rect data-bind="ac-air-dp-bar" data-base-fill="#4ADE80" x="958" y="330" width="30" height="8" rx="4" fill="#4ADE80"/>',
      '    <text x="958" y="366" fill="#94A3B8" font-size="10.5">油分压差</text>',
      '    <text data-bind="ac-sep-dp" class="scada-num" x="1164" y="366" text-anchor="end" fill="#F8FAFC" font-size="11" font-weight="700">-- MPa</text>',
      '    <rect x="958" y="374" width="206" height="8" rx="4" fill="#1E293B"/>',
      '    <rect data-bind="ac-sep-dp-bar" data-base-fill="#FBBF24" x="958" y="374" width="52" height="8" rx="4" fill="#FBBF24"/>',
      "  </g>",

      /* Bottom Row: Power Sparkline + Remote Controls */
      '  <rect x="14" y="428" width="416" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">主机电力负荷趋势 (近1h)</text>',
      '  <text data-bind="ac-pwr-big" class="scada-num" x="414" y="452" text-anchor="end" fill="var(--sc-amber)" font-size="16" font-weight="800">-- kW</text>',
      sparkBox(28, 462, 388, 74, "ac-sp", "#FBBF24", "pwSparkAmber"),

      '  <rect x="442" y="428" width="744" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="456" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">远程设定与联控操作</text>',
      ctrlPill(456, 462, 232, 34, "start_stop_cmd", "启停指令", "ac-cmd-ss", "cyan"),
      ctrlPill(700, 462, 232, 34, "load_unload_cmd", "加卸载指令", "ac-cmd-lu", "cyan"),
      ctrlPill(944, 462, 228, 34, "lead_lag_mode", "主备联控", "ac-cmd-ll", "amber"),
      ctrlPill(456, 504, 352, 34, "load_press_sp", "加载压力设定", "ac-sp-load", "cyan"),
      ctrlPill(820, 504, 352, 34, "unload_press_sp", "卸载压力设定", "ac-sp-unload", "cyan"),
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
    setAttr(svg, "ac-run-dot", "fill", isRun ? "var(--sc-green)" : "var(--sc-slate)");
    setAttr(svg, "ac-run-box", "stroke", isRun ? "var(--sc-green)" : "#475569");

    var flowAct = isRun ? "1" : "0";
    setAttr(svg, "ac-flow-hot", "data-active", flowAct);
    setAttr(svg, "ac-flow-cool", "data-active", flowAct);
    setAttr(svg, "ac-flow-out", "data-active", flowAct);

    setText(svg, "ac-dis-p-val", fmtVal(pts.discharge_press) + " MPa");
    setText(svg, "ac-hdr-p-val", fmtVal(pts.header_press) + " MPa");
    setText(svg, "ac-dis-t", fmtVal(pts.discharge_temp) + " ℃");
    setText(svg, "ac-dew-t", fmtVal(pts.dryer_dew_t) + " ℃");

    var oilDp = numVal(pts, "oil_filter_dp", 0);
    var airDp = numVal(pts, "air_filter_dp", 0);
    var sepDp = numVal(pts, "sep_dp", 0);
    setBarWidth(svg, "ac-oil-dp-bar", oilDp, 0.35, 206, 0.55, 0.8);
    setBarWidth(svg, "ac-air-dp-bar", airDp, 0.35, 206, 0.55, 0.8);
    setBarWidth(svg, "ac-sep-dp-bar", sepDp, 0.35, 206, 0.55, 0.8);
    setText(svg, "ac-oil-dp", fmtVal(pts.oil_filter_dp) + " MPa");
    setText(svg, "ac-air-dp", fmtVal(pts.air_filter_dp) + " MPa");
    setText(svg, "ac-sep-dp", fmtVal(pts.sep_dp) + " MPa");

    setText(svg, "ac-pwr", fmtVal(pts.power_kw) + " kW");
    setText(svg, "ac-pwr-big", fmtVal(pts.power_kw) + " kW");
    setText(svg, "ac-cur", fmtVal(pts.current_a) + " A");
    setText(svg, "ac-cur-pwr", fmtVal(pts.current_a) + " A · " + fmtVal(pts.power_kw) + " kW");
    setSpark(svg, "ac-sp", getSparkSamples(data, "power_kw"), 32, 466, 380, 66);

    var luTxt = boolVal(pts, "load_unload_cmd") ? "加载" : "卸载";
    setText(svg, "ac-cmd-ss", boolVal(pts, "start_stop_cmd") ? "启动" : "停止");
    setText(svg, "ac-cmd-lu", luTxt);
    setText(svg, "ac-hud-lu", luTxt + " ⚙");
    setText(svg, "ac-sp-load", fmtVal(pts.load_press_sp) + " MPa");
    setText(svg, "ac-sp-unload", fmtVal(pts.unload_press_sp) + " MPa");
    setText(svg, "ac-cmd-ll", boolVal(pts, "lead_lag_mode") ? "自动轮换" : "单机独立");
  }

  /* ==================== 2. VACUUM PUMP (vacuum_pump) ==================== */

  function tplVacuumPump() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="vacuum_pump" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("干式真空泵组与负压缓冲站", "VACUUM PUMP · 3D 数字孪生 · 进气蝶阀 / 真空缓冲罐 / 双联干式真空泵"),

      stage3D("vacuum_pump_3d.jpg"),

      /* Glowing Animated Suction & Exhaust Flow Arrows */
      glowFlow("262,256 322,256", { color: "#38BDF8", halo: "#0284C7", glow: "pwHudGlowCyan", marker: "pwArrCyan", bind: "vp-flow-in" }),
      '  <text x="292" y="244" text-anchor="middle" fill="#7DD3FC" font-size="10.5" font-weight="700">工艺抽气进气</text>',
      glowFlow("520,118 680,118", { color: "#38BDF8", halo: "#0284C7", glow: "pwHudGlowCyan", marker: "pwArrCyan", bind: "vp-flow-p1", width: 2.6 }),
      '  <text x="600" y="108" text-anchor="middle" fill="#7DD3FC" font-size="10" font-weight="700">负压缓冲 · 双泵抽吸</text>',
      glowFlow("876,256 936,256", { color: "#FBBF24", halo: "#D97706", glow: "pwHudGlowAmber", marker: "pwArrAmber", bind: "vp-flow-exh" }),
      '  <text x="906" y="244" text-anchor="middle" fill="#FDE68A" font-size="10.5" font-weight="700">尾气排放</text>',

      /* 45° Glowing Callout Anchors */
      hudCallout(456, 162, 414, 120, 254, 120, "#38BDF8", "pwHudGlowCyan"),
      hudCallout(414, 326, 372, 368, 254, 368, "#FBBF24", "pwHudGlowAmber"),
      hudCallout(746, 162, 788, 120, 946, 120, "#38BDF8", "pwHudGlowCyan"),
      hudCallout(784, 326, 826, 368, 946, 368, "#4ADE80", "pwHudGlowGreen"),

      /* HUD 1 (Top-Left): Dual Vacuum Pumps & Thermal/Electrical Status (Clickable: start_stop_cmd) */
      '  <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="start_stop_cmd" filter="url(#pwShadow)">',
      '    <rect class="scada-ctrl-box" data-bind="vp-p1-box" x="24" y="74" width="230" height="162" rx="9" fill="url(#pwHudGlass)" stroke="var(--sc-green)" stroke-width="1.5"/>',
      '    <rect x="24" y="74" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.09)"/>',
      '    <circle data-bind="vp-p1-ring" cx="40" cy="88" r="4.8" fill="var(--sc-green)"/>',
      '    <text x="52" y="92" fill="#E2E8F0" font-size="11.5" font-weight="700">双联真空泵组</text>',
      '    <text x="244" y="92" text-anchor="end" fill="#38BDF8" font-size="10" font-weight="600">⚙ 启停</text>',
      '    <line x1="34" y1="102" x2="244" y2="102" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="124" fill="#94A3B8" font-size="11">1# 主泵 / 2# 备泵</text>',
      '    <text data-bind="vp-pumps-st" x="242" y="125" text-anchor="end" fill="#4ADE80" font-size="12" font-weight="700">主泵运行 · 备泵待命</text>',
      '    <text x="36" y="156" fill="#94A3B8" font-size="11">泵体温度</text>',
      '    <text data-bind="vp-temp" class="scada-num" x="242" y="157" text-anchor="end" fill="#FBBF24" font-size="15" font-weight="700">-- ℃</text>',
      '    <text x="36" y="188" fill="#94A3B8" font-size="11">运行电流</text>',
      '    <text data-bind="vp-cur" class="scada-num" x="242" y="189" text-anchor="end" fill="#38BDF8" font-size="15" font-weight="700">-- A</text>',
      '    <text x="36" y="220" fill="#94A3B8" font-size="11">实时功率</text>',
      '    <text data-bind="vp-pwr" class="scada-num" x="242" y="221" text-anchor="end" fill="#4ADE80" font-size="15" font-weight="700">-- kW</text>',
      "  </g>",

      /* HUD 2 (Bottom-Left): Oil/Water Level & Inlet Butterfly Valve */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="248" width="230" height="156" rx="9" fill="url(#pwHudGlass)" stroke="#F59E0B" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="24" y="248" width="230" height="28" rx="9" fill="rgba(245, 158, 11, 0.10)"/>',
      '    <circle cx="40" cy="262" r="4.5" fill="#FBBF24"/>',
      '    <text x="52" y="266" fill="#FEF3C7" font-size="11.5" font-weight="700">油液位与进气蝶阀</text>',
      '    <line x1="34" y1="276" x2="244" y2="276" stroke="#F59E0B" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="302" fill="#94A3B8" font-size="11">润滑油 / 工作液位</text>',
      '    <text data-bind="vp-lvl-val" class="scada-num" x="242" y="303" text-anchor="end" fill="#FBBF24" font-size="15.5" font-weight="800">--%</text>',
      '    <rect x="36" y="314" width="206" height="10" rx="5" fill="#1E293B"/>',
      '    <rect data-bind="vp-lvl-bar" data-base-fill="#FBBF24" x="36" y="314" width="140" height="10" rx="5" fill="#FBBF24"/>',
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="inlet_valve_cmd">',
      '      <rect class="scada-ctrl-box" x="34" y="344" width="210" height="44" rx="7" fill="rgba(15, 23, 42, 0.75)" stroke="#334155" stroke-width="1.1"/>',
      '      <circle data-bind="vp-valve-dot" cx="50" cy="366" r="5" fill="var(--sc-green)"/>',
      '      <text x="64" y="370" fill="#CBD5E1" font-size="11.5" font-weight="700">进气气动蝶阀</text>',
      '      <text data-bind="vp-valve-txt" x="234" y="370" text-anchor="end" fill="var(--sc-green)" font-size="12.5" font-weight="800">已开启 ⚙</text>',
      "    </g>",
      "  </g>",

      /* HUD 3 (Top-Right): Header Vacuum Pressure */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="74" width="230" height="148" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="946" y="74" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle cx="962" cy="88" r="4.5" fill="#38BDF8"/>',
      '    <text x="974" y="92" fill="#BAE6FD" font-size="11.5" font-weight="700">母管真空度监测</text>',
      '    <line x1="956" y1="102" x2="1166" y2="102" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="128" fill="#94A3B8" font-size="10.5">当前负压 VACUUM</text>',
      '    <text data-bind="vp-vac-dial-val" class="scada-num" x="1164" y="158" text-anchor="end" fill="#38BDF8" font-size="24" font-weight="800">-- kPa</text>',
      '    <rect x="958" y="176" width="206" height="10" rx="5" fill="#1E293B"/>',
      '    <rect data-bind="vp-vac-bar" x="958" y="176" width="150" height="10" rx="5" fill="#38BDF8"/>',
      '    <text x="958" y="204" fill="#64748B" font-size="9.5">0 kPa</text>',
      '    <text x="1164" y="204" text-anchor="end" fill="#64748B" font-size="9.5">-101 kPa</text>',
      "  </g>",

      /* HUD 4 (Bottom-Right): Start/Stop Vacuum Thresholds & Auto-Rotate */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="234" width="230" height="170" rx="9" fill="url(#pwHudGlass)" stroke="#4ADE80" stroke-opacity="0.52" stroke-width="1.4"/>',
      '    <rect x="946" y="234" width="230" height="28" rx="9" fill="rgba(74, 222, 128, 0.09)"/>',
      '    <circle cx="962" cy="248" r="4.5" fill="#4ADE80"/>',
      '    <text x="974" y="252" fill="#DCFCE7" font-size="11.5" font-weight="700">启停阈值与轮换</text>',
      '    <line x1="956" y1="262" x2="1166" y2="262" stroke="#4ADE80" stroke-opacity="0.22" stroke-width="1"/>',
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="vac_start_sp">',
      '      <rect class="scada-ctrl-box" x="956" y="272" width="210" height="36" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <text x="966" y="294" fill="#94A3B8" font-size="11">启泵真空度</text>',
      '      <text data-bind="vp-hud-start" class="scada-num" x="1156" y="294" text-anchor="end" fill="#38BDF8" font-size="12.5" font-weight="700">-- kPa</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="vac_stop_sp">',
      '      <rect class="scada-ctrl-box" x="956" y="316" width="210" height="36" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <text x="966" y="338" fill="#94A3B8" font-size="11">停泵真空度</text>',
      '      <text data-bind="vp-hud-stop" class="scada-num" x="1156" y="338" text-anchor="end" fill="#4ADE80" font-size="12.5" font-weight="700">-- kPa</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="auto_rotate">',
      '      <rect class="scada-ctrl-box" x="956" y="360" width="210" height="34" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <text x="966" y="381" fill="#94A3B8" font-size="11">轮换模式</text>',
      '      <text data-bind="vp-hud-rot" x="1156" y="381" text-anchor="end" fill="#FBBF24" font-size="12" font-weight="700">自动轮换 ⚙</text>',
      "    </g>",
      "  </g>",

      /* Bottom Row: Vacuum Sparkline + Controls */
      '  <rect x="14" y="428" width="416" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">母管真空度趋势 (近1h)</text>',
      '  <text data-bind="vp-vac-big" class="scada-num" x="414" y="452" text-anchor="end" fill="var(--sc-cyan)" font-size="16" font-weight="800">-- kPa</text>',
      sparkBox(28, 462, 388, 74, "vp-sp", "#38BDF8", "pwSparkCyan"),

      '  <rect x="442" y="428" width="744" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="456" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">真空泵远程控制设定</text>',
      ctrlPill(456, 462, 232, 34, "start_stop_cmd", "启停指令", "vp-cmd-ss", "cyan"),
      ctrlPill(700, 462, 232, 34, "inlet_valve_cmd", "进气阀控制", "vp-cmd-vlv", "cyan"),
      ctrlPill(944, 462, 228, 34, "auto_rotate", "轮换模式", "vp-cmd-rot", "amber"),
      ctrlPill(456, 504, 352, 34, "vac_start_sp", "启泵真空度", "vp-sp-start", "cyan"),
      ctrlPill(820, 504, 352, 34, "vac_stop_sp", "停泵真空度", "vp-sp-stop", "cyan"),
      "</svg>"
    ].join("\n");
  }

  function updVacuumPump(svg, data) {
    var pts = (data && data.points) || {};
    updateHeaderStatus(svg, data, "run");

    var isRun = boolVal(pts, "run");
    var autoRot = boolVal(pts, "auto_rotate");
    var vlvOpen = boolVal(pts, "inlet_valve_fb");
    var flow = isRun && vlvOpen ? "1" : "0";
    setAttr(svg, "vp-flow-in", "data-active", flow);
    setAttr(svg, "vp-flow-p1", "data-active", isRun ? "1" : "0");
    setAttr(svg, "vp-flow-exh", "data-active", isRun ? "1" : "0");

    setAttr(svg, "vp-p1-ring", "fill", isRun ? "var(--sc-green)" : "var(--sc-slate)");
    setAttr(svg, "vp-p1-box", "stroke", isRun ? "var(--sc-green)" : "#475569");
    setText(svg, "vp-pumps-st", !isRun ? "双泵停机" : (autoRot ? "双泵联运/轮换" : "1#运行 · 2#待命"));
    setAttr(svg, "vp-pumps-st", "fill", isRun ? "#4ADE80" : "#94A3B8");

    setAttr(svg, "vp-valve-dot", "fill", vlvOpen ? "var(--sc-green)" : "var(--sc-red)");
    setAttr(svg, "vp-valve-txt", "fill", vlvOpen ? "var(--sc-green)" : "var(--sc-red)");
    setText(svg, "vp-valve-txt", (vlvOpen ? "已开启" : "已关闭") + " ⚙");

    var vac = numVal(pts, "header_vac", -80);
    setText(svg, "vp-vac-dial-val", fmtVal(pts.header_vac) + " kPa");
    setText(svg, "vp-vac-big", fmtVal(pts.header_vac) + " kPa");
    setBarWidth(svg, "vp-vac-bar", Math.abs(vac), 101, 206, 0, 0);
    setSpark(svg, "vp-sp", getSparkSamples(data, "header_vac"), 32, 466, 380, 66);

    var lvl = clamp(numVal(pts, "oil_or_water_lvl", 0), 0, 100);
    setBarWidth(svg, "vp-lvl-bar", lvl, 100, 206, 0, 0);
    setAttr(svg, "vp-lvl-bar", "fill", lvl < 25 ? "#EF4444" : (lvl < 45 ? "#FBBF24" : "#F59E0B"));
    setText(svg, "vp-lvl-val", fmtVal(pts.oil_or_water_lvl) + "%");

    setText(svg, "vp-temp", fmtVal(pts.pump_temp) + " ℃");
    setText(svg, "vp-cur", fmtVal(pts.current_a) + " A");
    setText(svg, "vp-pwr", fmtVal(pts.power_kw) + " kW");

    setText(svg, "vp-cmd-ss", boolVal(pts, "start_stop_cmd") ? "启动" : "停止");
    setText(svg, "vp-cmd-vlv", boolVal(pts, "inlet_valve_cmd") ? "开启" : "关闭");
    setText(svg, "vp-sp-start", fmtVal(pts.vac_start_sp) + " kPa");
    setText(svg, "vp-sp-stop", fmtVal(pts.vac_stop_sp) + " kPa");
    setText(svg, "vp-hud-start", fmtVal(pts.vac_start_sp) + " kPa");
    setText(svg, "vp-hud-stop", fmtVal(pts.vac_stop_sp) + " kPa");
    var rotTxt = autoRot ? "自动轮换" : "手动固定";
    setText(svg, "vp-cmd-rot", rotTxt);
    setText(svg, "vp-hud-rot", rotTxt + " ⚙");
  }

  /* ==================== 3. GAS STATION (gas_station) ==================== */

  function tplGasStation() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="gas_station" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("PSA 变压吸附制氮机与工业气体站", "GAS STATION · 3D 数字孪生 · PSA 双吸附塔 / 在线氧分析 / 液氮储罐联控"),

      stage3D("gas_station_3d.jpg"),

      /* Glowing Animated Nitrogen Process Flow Arrows */
      glowFlow("262,256 322,256", { color: "#38BDF8", halo: "#0284C7", glow: "pwHudGlowCyan", marker: "pwArrCyan", bind: "gs-flow-a" }),
      '  <text x="292" y="244" text-anchor="middle" fill="#7DD3FC" font-size="10.5" font-weight="700">原料压缩空气</text>',
      glowFlow("520,118 680,118", { color: "#4ADE80", halo: "#16A34A", glow: "pwHudGlowGreen", marker: "pwArrGreen", bind: "gs-flow-buf", width: 2.6 }),
      '  <text x="600" y="108" text-anchor="middle" fill="#86EFAC" font-size="10" font-weight="700">PSA 变压吸附 · 氮气缓冲提纯</text>',
      glowFlow("876,256 936,256", { color: "#4ADE80", halo: "#16A34A", glow: "pwHudGlowGreen", marker: "pwArrGreen", bind: "gs-flow-out" }),
      '  <text x="906" y="244" text-anchor="middle" fill="#86EFAC" font-size="10.5" font-weight="700">工艺供氮母管</text>',

      /* 45° Glowing Callout Anchors */
      hudCallout(454, 162, 412, 120, 254, 120, "#4ADE80", "pwHudGlowGreen"),
      hudCallout(414, 326, 372, 368, 254, 368, "#FBBF24", "pwHudGlowAmber"),
      hudCallout(748, 162, 790, 120, 946, 120, "#4ADE80", "pwHudGlowGreen"),
      hudCallout(784, 326, 826, 368, 946, 368, "#38BDF8", "pwHudGlowCyan"),

      /* HUD 1 (Top-Left): PSA Nitrogen Generator & Tower A/B Switch Status (Clickable: start_stop_cmd) */
      '  <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="start_stop_cmd" filter="url(#pwShadow)">',
      '    <rect class="scada-ctrl-box" data-bind="gs-run-box" x="24" y="74" width="230" height="162" rx="9" fill="url(#pwHudGlass)" stroke="var(--sc-green)" stroke-width="1.5"/>',
      '    <rect x="24" y="74" width="230" height="28" rx="9" fill="rgba(74, 222, 128, 0.09)"/>',
      '    <circle data-bind="gs-run-dot" cx="40" cy="88" r="4.8" fill="var(--sc-green)"/>',
      '    <text x="52" y="92" fill="#E2E8F0" font-size="11.5" font-weight="700">PSA 制氮 · 双塔切换</text>',
      '    <text x="244" y="92" text-anchor="end" fill="#38BDF8" font-size="10" font-weight="600">⚙ 启停</text>',
      '    <line x1="34" y1="102" x2="244" y2="102" stroke="#4ADE80" stroke-opacity="0.22" stroke-width="1"/>',
      '    <rect data-bind="gs-tower-a-body" x="34" y="112" width="210" height="52" rx="7" fill="rgba(22, 163, 74, 0.14)" stroke="#4ADE80" stroke-width="1.2"/>',
      '    <text x="46" y="132" fill="#E2E8F0" font-size="11.5" font-weight="700">A 吸附塔</text>',
      '    <text data-bind="gs-vlv-a" x="234" y="132" text-anchor="end" fill="#4ADE80" font-size="10.5" font-weight="700">A阀·进气</text>',
      '    <text data-bind="gs-tower-a-st" x="46" y="154" fill="#4ADE80" font-size="13" font-weight="800">吸附产氮</text>',
      '    <rect data-bind="gs-tower-b-body" x="34" y="172" width="210" height="52" rx="7" fill="rgba(217, 119, 6, 0.14)" stroke="#FBBF24" stroke-width="1.2"/>',
      '    <text x="46" y="192" fill="#E2E8F0" font-size="11.5" font-weight="700">B 吸附塔</text>',
      '    <text data-bind="gs-vlv-b" x="234" y="192" text-anchor="end" fill="#FBBF24" font-size="10.5" font-weight="700">B阀·排空</text>',
      '    <text data-bind="gs-tower-b-st" x="46" y="214" fill="#FBBF24" font-size="13" font-weight="800">解吸再生</text>',
      "  </g>",

      /* HUD 2 (Bottom-Left): Supply Pressure & Vent Interlock */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="248" width="230" height="156" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="24" y="248" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle cx="40" cy="262" r="4.5" fill="#38BDF8"/>',
      '    <text x="52" y="266" fill="#BAE6FD" font-size="11.5" font-weight="700">供气参数与排空联锁</text>',
      '    <line x1="34" y1="276" x2="244" y2="276" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="302" fill="#94A3B8" font-size="10.5">供气压力 / 瞬时流量</text>',
      '    <text data-bind="gs-pf" class="scada-num" x="242" y="328" text-anchor="end" fill="#F8FAFC" font-size="13.5" font-weight="700">-- MPa · -- Nm³/h</text>',
      '    <line x1="34" y1="342" x2="244" y2="342" stroke="#334155" stroke-width="1"/>',
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="vent_valve_cmd">',
      '      <rect class="scada-ctrl-box" x="34" y="352" width="210" height="40" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <text x="44" y="376" fill="#94A3B8" font-size="11">不合格排空阀</text>',
      '      <text data-bind="gs-hud-vent" x="234" y="376" text-anchor="end" fill="#FBBF24" font-size="12" font-weight="700">正常关闭 ⚙</text>',
      "    </g>",
      "  </g>",

      /* HUD 3 (Top-Right): Online N2 Purity, O2 ppm, Dewpoint, Flow */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="74" width="230" height="196" rx="9" fill="url(#pwHudGlass)" stroke="#4ADE80" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="946" y="74" width="230" height="28" rx="9" fill="rgba(74, 222, 128, 0.10)"/>',
      '    <circle cx="962" cy="88" r="4.5" fill="#4ADE80"/>',
      '    <text x="974" y="92" fill="#DCFCE7" font-size="11.5" font-weight="700">氮气纯度与氧分析</text>',
      '    <line x1="956" y1="102" x2="1166" y2="102" stroke="#4ADE80" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="124" fill="#94A3B8" font-size="10.5">氮气纯度 N₂ PURITY</text>',
      '    <text data-bind="gs-purity" class="scada-num" x="1164" y="154" text-anchor="end" fill="#4ADE80" font-size="24" font-weight="800">--%</text>',
      '    <line x1="956" y1="166" x2="1166" y2="166" stroke="#334155" stroke-width="1"/>',
      '    <text x="958" y="192" fill="#94A3B8" font-size="11">残氧含量</text>',
      '    <text data-bind="gs-o2" class="scada-num" x="1164" y="193" text-anchor="end" fill="#FBBF24" font-size="14" font-weight="700">-- ppm</text>',
      '    <text x="958" y="224" fill="#94A3B8" font-size="11">露点温度</text>',
      '    <text data-bind="gs-dew" class="scada-num" x="1164" y="225" text-anchor="end" fill="#38BDF8" font-size="14" font-weight="700">-- ℃</text>',
      '    <text x="958" y="256" fill="#94A3B8" font-size="11">瞬时产气流量</text>',
      '    <text data-bind="gs-flow-hud" class="scada-num" x="1164" y="257" text-anchor="end" fill="#F8FAFC" font-size="14" font-weight="700">-- Nm³/h</text>',
      "  </g>",

      /* HUD 4 (Bottom-Right): Cryogenic LN2 Tank Level Bar */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="282" width="230" height="122" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="946" y="282" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle cx="962" cy="296" r="4.5" fill="#38BDF8"/>',
      '    <text x="974" y="300" fill="#BAE6FD" font-size="11.5" font-weight="700">液氮储罐 LN₂ 液位</text>',
      '    <line x1="956" y1="310" x2="1166" y2="310" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="340" fill="#94A3B8" font-size="11">储罐液位</text>',
      '    <text data-bind="gs-tank-val" class="scada-num" x="1164" y="343" text-anchor="end" fill="#38BDF8" font-size="20" font-weight="800">--%</text>',
      '    <rect x="958" y="360" width="206" height="12" rx="6" fill="#1E293B"/>',
      '    <rect data-bind="gs-tank-bar" data-base-fill="#38BDF8" x="958" y="360" width="136" height="12" rx="6" fill="#38BDF8"/>',
      '    <text x="958" y="392" fill="#64748B" font-size="9.5">低液位补液预警：25%</text>',
      "  </g>",

      /* Bottom Row: Purity Sparkline + Controls */
      '  <rect x="14" y="428" width="456" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">产气纯度与瞬时流量趋势 (近1h)</text>',
      '  <text data-bind="gs-flow-big" class="scada-num" x="454" y="452" text-anchor="end" fill="var(--sc-cyan)" font-size="15.5" font-weight="800">-- Nm³/h</text>',
      sparkBox(28, 462, 428, 74, "gs-sp", "#4ADE80", "pwSparkGreen"),

      '  <rect x="482" y="428" width="704" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="496" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">制氮系统远程控制与纯度联锁设定</text>',
      ctrlPill(496, 462, 330, 34, "start_stop_cmd", "制氮机启停指令", "gs-cmd-ss", "cyan"),
      ctrlPill(842, 462, 330, 34, "vent_valve_cmd", "不合格排空阀控制", "gs-cmd-vent", "amber"),
      ctrlPill(496, 504, 330, 34, "purity_low_sp", "纯度下限联锁设定", "gs-sp-pur", "cyan"),
      ctrlPill(842, 504, 330, 34, "press_sp", "供气压力目标设定", "gs-sp-press", "cyan"),
      "</svg>"
    ].join("\n");
  }

  function updGasStation(svg, data) {
    var pts = (data && data.points) || {};
    updateHeaderStatus(svg, data, "run");

    var isRun = boolVal(pts, "run");
    var towerA = boolVal(pts, "tower_state");
    var act = isRun ? "1" : "0";
    setAttr(svg, "gs-flow-a", "data-active", act);
    setAttr(svg, "gs-flow-buf", "data-active", act);
    setAttr(svg, "gs-flow-out", "data-active", act);

    setAttr(svg, "gs-run-dot", "fill", isRun ? "var(--sc-green)" : "var(--sc-slate)");
    setAttr(svg, "gs-run-box", "stroke", isRun ? "var(--sc-green)" : "#475569");

    setAttr(svg, "gs-tower-a-body", "fill", towerA ? "rgba(22, 163, 74, 0.16)" : "rgba(217, 119, 6, 0.14)");
    setAttr(svg, "gs-tower-a-body", "stroke", towerA ? "#4ADE80" : "#FBBF24");
    setText(svg, "gs-tower-a-st", towerA ? "吸附产氮" : "解吸再生");
    setAttr(svg, "gs-tower-a-st", "fill", towerA ? "#4ADE80" : "#FBBF24");

    setAttr(svg, "gs-tower-b-body", "fill", !towerA ? "rgba(22, 163, 74, 0.16)" : "rgba(217, 119, 6, 0.14)");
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
    setText(svg, "gs-flow-hud", fmtVal(pts.flow_nm3h) + " Nm³/h");
    setText(svg, "gs-flow-big", fmtVal(pts.flow_nm3h) + " Nm³/h");

    var lvl = clamp(numVal(pts, "tank_lvl", 0), 0, 100);
    setBarWidth(svg, "gs-tank-bar", lvl, 100, 206, 0, 0);
    setAttr(svg, "gs-tank-bar", "fill", lvl < 25 ? "#EF4444" : (lvl < 40 ? "#FBBF24" : "#38BDF8"));
    setText(svg, "gs-tank-val", fmtVal(pts.tank_lvl) + "%");

    setSpark(svg, "gs-sp", getSparkSamples(data, "n2_purity"), 32, 466, 420, 66);

    var ventTxt = boolVal(pts, "vent_valve_cmd") ? "排空开启" : "正常关闭";
    setText(svg, "gs-cmd-ss", boolVal(pts, "start_stop_cmd") ? "启动" : "停止");
    setText(svg, "gs-cmd-vent", ventTxt);
    setText(svg, "gs-hud-vent", ventTxt + " ⚙");
    setText(svg, "gs-sp-pur", fmtVal(pts.purity_low_sp) + "%");
    setText(svg, "gs-sp-press", fmtVal(pts.press_sp) + " MPa");
  }

  /* ==================== 4. PURE WATER SYSTEM (pure_water) ==================== */

  function tplPureWater() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="pure_water" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("RO / EDI 超纯水制备与供水系统", "PURE WATER · 3D 数字孪生 · 原水预处理 / RO 反渗透 / EDI 堆栈 / UV 杀菌供水"),

      stage3D("pure_water_3d.jpg"),

      /* Glowing Animated Water Flow Arrows (Inlet -> RO/EDI -> Pure Water Supply) */
      glowFlow("262,256 322,256", { color: "#38BDF8", halo: "#0284C7", glow: "pwHudGlowCyan", marker: "pwArrCyan", bind: "pw-f-raw" }),
      '  <text x="292" y="244" text-anchor="middle" fill="#7DD3FC" font-size="10.5" font-weight="700">原水进水</text>',
      glowFlow("520,118 680,118", { color: "#38BDF8", halo: "#0284C7", glow: "pwHudGlowCyan", marker: "pwArrCyan", bind: "pw-f-ro", width: 2.6 }),
      '  <text x="600" y="108" text-anchor="middle" fill="#7DD3FC" font-size="10" font-weight="700">RO 反渗透 · EDI 电去离子</text>',
      glowFlow("876,256 936,256", { color: "#4ADE80", halo: "#16A34A", glow: "pwHudGlowGreen", marker: "pwArrGreen", bind: "pw-f-uv" }),
      '  <text x="906" y="244" text-anchor="middle" fill="#86EFAC" font-size="10.5" font-weight="700">超纯水供水</text>',

      /* 45° Glowing Callout Anchors */
      hudCallout(454, 162, 412, 120, 254, 120, "#38BDF8", "pwHudGlowCyan"),
      hudCallout(414, 326, 372, 368, 254, 368, "#FBBF24", "pwHudGlowAmber"),
      hudCallout(748, 162, 790, 120, 946, 120, "#C084FC", "pwGlowPurple"),
      hudCallout(784, 326, 826, 368, 946, 368, "#4ADE80", "pwHudGlowGreen"),

      /* HUD 1 (Top-Left): Raw Water Tank, Raw Pump & HP Pump */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="74" width="230" height="162" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="24" y="74" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle cx="40" cy="88" r="4.5" fill="#38BDF8"/>',
      '    <text x="52" y="92" fill="#BAE6FD" font-size="11.5" font-weight="700">原水箱与前端泵组</text>',
      '    <line x1="34" y1="102" x2="244" y2="102" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="124" fill="#94A3B8" font-size="11">原水箱液位</text>',
      '    <text data-bind="pw-raw-lvl" class="scada-num" x="242" y="125" text-anchor="end" fill="#38BDF8" font-size="15" font-weight="800">--%</text>',
      '    <rect x="36" y="133" width="206" height="8" rx="4" fill="#1E293B"/>',
      '    <rect data-bind="pw-raw-bar" data-base-fill="#38BDF8" x="36" y="133" width="130" height="8" rx="4" fill="#38BDF8"/>',
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="raw_pump_cmd">',
      '      <rect class="scada-ctrl-box" x="34" y="150" width="210" height="34" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <circle data-bind="pw-raw-p-ring" cx="48" cy="167" r="4.5" fill="var(--sc-green)"/>',
      '      <text x="60" y="171" fill="#CBD5E1" font-size="11">原水提升泵</text>',
      '      <text data-bind="pw-raw-p-st" x="234" y="171" text-anchor="end" fill="#4ADE80" font-size="11.5" font-weight="700">运行中 ⚙</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="hp_pump_cmd">',
      '      <rect class="scada-ctrl-box" x="34" y="192" width="210" height="34" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <circle data-bind="pw-hp-p-ring" cx="48" cy="209" r="4.5" fill="var(--sc-green)"/>',
      '      <text x="60" y="213" fill="#CBD5E1" font-size="11">RO 高压泵</text>',
      '      <text data-bind="pw-hp-p-st" x="234" y="213" text-anchor="end" fill="#4ADE80" font-size="11.5" font-weight="700">运行中 ⚙</text>',
      "    </g>",
      "  </g>",

      /* HUD 2 (Bottom-Left): RO Membrane Differential Pressure & Concentrate */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="248" width="230" height="156" rx="9" fill="url(#pwHudGlass)" stroke="#F59E0B" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="24" y="248" width="230" height="28" rx="9" fill="rgba(245, 158, 11, 0.10)"/>',
      '    <circle cx="40" cy="262" r="4.5" fill="#FBBF24"/>',
      '    <text x="52" y="266" fill="#FEF3C7" font-size="11.5" font-weight="700">RO 反渗透压差监测</text>',
      '    <line x1="34" y1="276" x2="244" y2="276" stroke="#F59E0B" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="302" fill="#94A3B8" font-size="11">RO 进水 / 浓水</text>',
      '    <text data-bind="pw-ro-io" class="scada-num" x="242" y="303" text-anchor="end" fill="#E2E8F0" font-size="12.5" font-weight="700">-- / -- MPa</text>',
      '    <text x="36" y="334" fill="#94A3B8" font-size="11">膜段跨膜压差 ΔP</text>',
      '    <text data-bind="pw-ro-dp" class="scada-num" x="242" y="336" text-anchor="end" fill="#FBBF24" font-size="16" font-weight="800">-- MPa</text>',
      '    <rect x="36" y="346" width="206" height="8" rx="4" fill="#1E293B"/>',
      '    <rect data-bind="pw-ro-dp-bar" data-base-fill="#38BDF8" x="36" y="346" width="54" height="8" rx="4" fill="#38BDF8"/>',
      '    <text data-bind="pw-conc-lbl" class="scada-num" x="36" y="384" fill="#FBBF24" font-size="11" font-weight="700">浓水/冲洗 -- m³/h</text>',
      "  </g>",

      /* HUD 3 (Top-Right): Pure Water Tank, Supply Pump & UV Sterilizer */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="74" width="230" height="162" rx="9" fill="url(#pwHudGlass)" stroke="#C084FC" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="946" y="74" width="230" height="28" rx="9" fill="rgba(192, 132, 252, 0.11)"/>',
      '    <circle cx="962" cy="88" r="4.5" fill="#C084FC"/>',
      '    <text x="974" y="92" fill="#F3E8FF" font-size="11.5" font-weight="700">纯水箱 · 供水与 UV</text>',
      '    <line x1="956" y1="102" x2="1166" y2="102" stroke="#C084FC" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="124" fill="#94A3B8" font-size="11">纯水箱液位</text>',
      '    <text data-bind="pw-pure-lvl" class="scada-num" x="1164" y="125" text-anchor="end" fill="#4ADE80" font-size="15" font-weight="800">--%</text>',
      '    <rect x="958" y="133" width="206" height="8" rx="4" fill="#1E293B"/>',
      '    <rect data-bind="pw-pure-bar" data-base-fill="#4ADE80" x="958" y="133" width="150" height="8" rx="4" fill="#4ADE80"/>',
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="supply_pump_cmd">',
      '      <rect class="scada-ctrl-box" x="956" y="150" width="210" height="34" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <circle data-bind="pw-sup-p-ring" cx="970" cy="167" r="4.5" fill="var(--sc-green)"/>',
      '      <text x="982" y="171" fill="#CBD5E1" font-size="11">纯水供水泵</text>',
      '      <text data-bind="pw-sup-p-st" x="1156" y="171" text-anchor="end" fill="#4ADE80" font-size="11.5" font-weight="700">运行中 ⚙</text>',
      "    </g>",
      '    <rect data-bind="pw-uv-tube" x="956" y="192" width="210" height="34" rx="17" fill="url(#pwUvGlow)" stroke="#E9D5FF" stroke-width="1.2" filter="url(#pwGlowPurple)"/>',
      '    <text data-bind="pw-uv-st" x="1061" y="213" text-anchor="middle" fill="#FFFFFF" font-size="11.5" font-weight="800">UV 杀菌运行</text>',
      "  </g>",

      /* HUD 4 (Bottom-Right): Conductivity, EDI Resistivity & Product Flow */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="248" width="230" height="156" rx="9" fill="url(#pwHudGlass)" stroke="#4ADE80" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="946" y="248" width="230" height="28" rx="9" fill="rgba(74, 222, 128, 0.10)"/>',
      '    <circle cx="962" cy="262" r="4.5" fill="#4ADE80"/>',
      '    <text x="974" y="266" fill="#DCFCE7" font-size="11.5" font-weight="700">超纯水水质指标</text>',
      '    <line x1="956" y1="276" x2="1166" y2="276" stroke="#4ADE80" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="304" fill="#94A3B8" font-size="11">产水电导率</text>',
      '    <text data-bind="pw-cond" class="scada-num" x="1164" y="306" text-anchor="end" fill="#38BDF8" font-size="16" font-weight="800">-- μS/cm</text>',
      '    <text x="958" y="344" fill="#94A3B8" font-size="11">EDI 电阻率</text>',
      '    <text data-bind="pw-res" class="scada-num" x="1164" y="346" text-anchor="end" fill="#4ADE80" font-size="16" font-weight="800">-- MΩ·cm</text>',
      '    <text x="958" y="384" fill="#94A3B8" font-size="11">产水流量</text>',
      '    <text data-bind="pw-prod" class="scada-num" x="1164" y="386" text-anchor="end" fill="#FBBF24" font-size="15.5" font-weight="700">-- m³/h</text>',
      "  </g>",

      /* Bottom Row: Conductivity Sparkline + Controls */
      '  <rect x="14" y="428" width="456" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">产水电导率趋势 (近1h)</text>',
      '  <text data-bind="pw-cond-big" class="scada-num" x="454" y="452" text-anchor="end" fill="var(--sc-cyan)" font-size="15.5" font-weight="800">-- μS/cm</text>',
      sparkBox(28, 462, 428, 74, "pw-sp", "#38BDF8", "pwSparkCyan"),

      '  <rect x="482" y="428" width="704" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="496" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">纯水系统远程操作与模式控制</text>',
      ctrlPill(496, 462, 218, 34, "sys_mode", "运行模式", "pw-cmd-mode", "amber"),
      ctrlPill(726, 462, 218, 34, "raw_pump_cmd", "原水泵", "pw-cmd-raw", "cyan"),
      ctrlPill(956, 462, 216, 34, "hp_pump_cmd", "高压泵", "pw-cmd-hp", "cyan"),
      ctrlPill(496, 504, 218, 34, "supply_pump_cmd", "供水泵", "pw-cmd-sup", "cyan"),
      ctrlPill(726, 504, 218, 34, "flush_valve_cmd", "冲洗阀", "pw-cmd-fls", "amber"),
      ctrlPill(956, 504, 216, 34, "cond_alarm_sp", "电导上限", "pw-sp-cond", "cyan"),
      "</svg>"
    ].join("\n");
  }

  function updPureWater(svg, data) {
    var pts = (data && data.points) || {};
    var rawRun = boolVal(pts, "raw_pump_run");
    var hpRun = boolVal(pts, "hp_pump_run");
    var supRun = boolVal(pts, "supply_pump_run");
    var uvRun = boolVal(pts, "uv_run");
    updateHeaderStatus(svg, data, hpRun ? "hp_pump_run" : (rawRun ? "raw_pump_run" : "hp_pump_run"));

    setAttr(svg, "pw-raw-p-ring", "fill", rawRun ? "var(--sc-green)" : "var(--sc-slate)");
    setText(svg, "pw-raw-p-st", (rawRun ? "运行中" : "已停机") + " ⚙");
    setAttr(svg, "pw-raw-p-st", "fill", rawRun ? "#4ADE80" : "#94A3B8");

    setAttr(svg, "pw-hp-p-ring", "fill", hpRun ? "var(--sc-green)" : "var(--sc-slate)");
    setText(svg, "pw-hp-p-st", (hpRun ? "运行中" : "已停机") + " ⚙");
    setAttr(svg, "pw-hp-p-st", "fill", hpRun ? "#4ADE80" : "#94A3B8");

    setAttr(svg, "pw-sup-p-ring", "fill", supRun ? "var(--sc-green)" : "var(--sc-slate)");
    setText(svg, "pw-sup-p-st", (supRun ? "运行中" : "已停机") + " ⚙");
    setAttr(svg, "pw-sup-p-st", "fill", supRun ? "#4ADE80" : "#94A3B8");

    setAttr(svg, "pw-f-raw", "data-active", rawRun ? "1" : "0");
    setAttr(svg, "pw-f-ro", "data-active", hpRun ? "1" : "0");
    setAttr(svg, "pw-f-uv", "data-active", supRun ? "1" : "0");

    setAttr(svg, "pw-uv-tube", "opacity", uvRun ? "1" : "0.35");
    setText(svg, "pw-uv-st", uvRun ? "UV 杀菌运行中" : "UV 杀菌待机");

    var rawLvl = clamp(numVal(pts, "raw_tank_lvl", 0), 0, 100);
    setBarWidth(svg, "pw-raw-bar", rawLvl, 100, 206, 0, 0);
    setText(svg, "pw-raw-lvl", fmtVal(pts.raw_tank_lvl) + "%");

    var pureLvl = clamp(numVal(pts, "pure_tank_lvl", 0), 0, 100);
    setBarWidth(svg, "pw-pure-bar", pureLvl, 100, 206, 0, 0);
    setText(svg, "pw-pure-lvl", fmtVal(pts.pure_tank_lvl) + "%");

    var roDp = numVal(pts, "ro_dp", 0);
    setText(svg, "pw-ro-io", fmtVal(pts.ro_in_press) + " / " + fmtVal(pts.ro_out_press) + " MPa");
    setText(svg, "pw-ro-dp", fmtVal(pts.ro_dp) + " MPa");
    setBarWidth(svg, "pw-ro-dp-bar", roDp, 0.4, 206, 0.55, 0.8);
    setText(svg, "pw-conc-lbl", "浓水/冲洗 " + fmtVal(pts.conc_flow) + " m³/h");

    setText(svg, "pw-cond", fmtVal(pts.cond_us) + " μS/cm");
    setText(svg, "pw-cond-big", fmtVal(pts.cond_us) + " μS/cm");
    setText(svg, "pw-res", fmtVal(pts.res_mohm) + " MΩ·cm");
    setText(svg, "pw-prod", fmtVal(pts.prod_flow) + " m³/h");
    setSpark(svg, "pw-sp", getSparkSamples(data, "cond_us"), 32, 466, 420, 66);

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
      svgHeaderBar("工业污水处理站 (WWT) 全流程监控", "WASTEWATER · 3D 数字孪生 · 调节池 / 混凝加药 / 生化曝气 / 清水达标排放"),

      stage3D("wastewater_3d.jpg"),

      /* Glowing Animated Wastewater Process Flow Arrows (Inlet -> Bio Aeration -> Discharge) */
      glowFlow("262,256 322,256", { color: "#FBBF24", halo: "#D97706", glow: "pwHudGlowAmber", marker: "pwArrAmber", bind: "ww-f-lift" }),
      '  <text x="292" y="244" text-anchor="middle" fill="#FDE68A" font-size="10.5" font-weight="700">污水提升进水</text>',
      glowFlow("520,118 680,118", { color: "#38BDF8", halo: "#0284C7", glow: "pwHudGlowCyan", marker: "pwArrCyan", bind: "ww-f-bio", width: 2.6 }),
      '  <text x="600" y="108" text-anchor="middle" fill="#7DD3FC" font-size="10" font-weight="700">混凝沉淀 · 生化曝气处理</text>',
      glowFlow("876,256 936,256", { color: "#4ADE80", halo: "#16A34A", glow: "pwHudGlowGreen", marker: "pwArrGreen", bind: "ww-f-out" }),
      '  <text x="906" y="244" text-anchor="middle" fill="#86EFAC" font-size="10.5" font-weight="700">达标排放出水</text>',

      /* 45° Glowing Callout Anchors */
      hudCallout(454, 162, 412, 120, 254, 120, "#FBBF24", "pwHudGlowAmber"),
      hudCallout(414, 326, 372, 368, 254, 368, "#38BDF8", "pwHudGlowCyan"),
      hudCallout(748, 162, 790, 120, 946, 120, "#4ADE80", "pwHudGlowGreen"),
      hudCallout(784, 326, 826, 368, 946, 368, "#38BDF8", "pwHudGlowCyan"),

      /* HUD 1 (Top-Left): Equalization Tank & Lift Pump */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="74" width="230" height="142" rx="9" fill="url(#pwHudGlass)" stroke="#F59E0B" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="24" y="74" width="230" height="28" rx="9" fill="rgba(245, 158, 11, 0.10)"/>',
      '    <circle cx="40" cy="88" r="4.5" fill="#FBBF24"/>',
      '    <text x="52" y="92" fill="#FEF3C7" font-size="11.5" font-weight="700">调节池与提升泵</text>',
      '    <line x1="34" y1="102" x2="244" y2="102" stroke="#F59E0B" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="128" fill="#94A3B8" font-size="11">调节池液位</text>',
      '    <text data-bind="ww-eq-lvl" class="scada-num" x="242" y="130" text-anchor="end" fill="#FBBF24" font-size="16" font-weight="800">--%</text>',
      '    <rect x="36" y="140" width="206" height="9" rx="4.5" fill="#1E293B"/>',
      '    <rect data-bind="ww-eq-bar" data-base-fill="#F59E0B" x="36" y="140" width="120" height="9" rx="4.5" fill="#F59E0B"/>',
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="lift_pump_cmd">',
      '      <rect class="scada-ctrl-box" x="34" y="164" width="210" height="40" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <circle data-bind="ww-lift-p-ring" cx="48" cy="184" r="4.5" fill="var(--sc-green)"/>',
      '      <text x="60" y="188" fill="#CBD5E1" font-size="11.5">污水提升泵</text>',
      '      <text data-bind="ww-lift-p-st" x="234" y="188" text-anchor="end" fill="#4ADE80" font-size="12" font-weight="700">运行中 ⚙</text>',
      "    </g>",
      "  </g>",

      /* HUD 2 (Bottom-Left): Mixer, Chemical Dosing & Aeration Blower */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="228" width="230" height="176" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="24" y="228" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle cx="40" cy="242" r="4.5" fill="#38BDF8"/>',
      '    <text x="52" y="246" fill="#BAE6FD" font-size="11.5" font-weight="700">搅拌 · 加药与曝气风机</text>',
      '    <line x1="34" y1="256" x2="244" y2="256" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="mixer_cmd">',
      '      <rect class="scada-ctrl-box" x="34" y="266" width="210" height="36" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <circle data-bind="ww-mix-dot" cx="48" cy="284" r="4.5" fill="var(--sc-green)"/>',
      '      <text x="60" y="288" fill="#CBD5E1" font-size="11">混凝搅拌机</text>',
      '      <text data-bind="ww-mix-st" x="234" y="288" text-anchor="end" fill="#4ADE80" font-size="11.5" font-weight="700">运行中 ⚙</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="dosing_freq_sp">',
      '      <rect class="scada-ctrl-box" x="34" y="310" width="210" height="36" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <circle data-bind="ww-dose-led" cx="48" cy="328" r="4.5" fill="var(--sc-green)"/>',
      '      <text x="60" y="332" fill="#CBD5E1" font-size="11">加药计量泵</text>',
      '      <text data-bind="ww-dose-st" x="234" y="332" text-anchor="end" fill="#FBBF24" font-size="11.5" font-weight="700">加药中 ⚙</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="blower_cmd">',
      '      <rect class="scada-ctrl-box" x="34" y="354" width="210" height="38" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <circle data-bind="ww-blow-p-ring" cx="48" cy="373" r="4.5" fill="var(--sc-green)"/>',
      '      <text x="60" y="377" fill="#CBD5E1" font-size="11">曝气鼓风机</text>',
      '      <text data-bind="ww-blow-p-st" x="234" y="377" text-anchor="end" fill="#38BDF8" font-size="11.5" font-weight="700">运行中 ⚙</text>',
      "    </g>",
      "  </g>",

      /* HUD 3 (Top-Right): Effluent Basin & Motorized Discharge Valve */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="74" width="230" height="142" rx="9" fill="url(#pwHudGlass)" stroke="#4ADE80" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="946" y="74" width="230" height="28" rx="9" fill="rgba(74, 222, 128, 0.10)"/>',
      '    <circle cx="962" cy="88" r="4.5" fill="#4ADE80"/>',
      '    <text x="974" y="92" fill="#DCFCE7" font-size="11.5" font-weight="700">清水排放池与排放阀</text>',
      '    <line x1="956" y1="102" x2="1166" y2="102" stroke="#4ADE80" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="128" fill="#94A3B8" font-size="11">清水池液位</text>',
      '    <text data-bind="ww-eff-lvl" class="scada-num" x="1164" y="130" text-anchor="end" fill="#38BDF8" font-size="16" font-weight="800">--%</text>',
      '    <rect x="958" y="140" width="206" height="9" rx="4.5" fill="#1E293B"/>',
      '    <rect data-bind="ww-eff-bar" data-base-fill="#38BDF8" x="958" y="140" width="110" height="9" rx="4.5" fill="#38BDF8"/>',
      '    <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="discharge_valve_cmd">',
      '      <rect class="scada-ctrl-box" x="956" y="164" width="210" height="40" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1"/>',
      '      <circle data-bind="ww-vlv-dot" cx="970" cy="184" r="4.5" fill="var(--sc-green)"/>',
      '      <text x="982" y="188" fill="#CBD5E1" font-size="11.5">电动排放阀</text>',
      '      <text data-bind="ww-vlv-txt" x="1156" y="188" text-anchor="end" fill="var(--sc-green)" font-size="12" font-weight="700">排放阀开 ⚙</text>',
      "    </g>",
      "  </g>",

      /* HUD 4 (Bottom-Right): Online Environmental Water Quality Analyzers */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="228" width="230" height="176" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="946" y="228" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle cx="962" cy="242" r="4.5" fill="#38BDF8"/>',
      '    <text x="974" y="246" fill="#BAE6FD" font-size="11.5" font-weight="700">在线环保水质监测</text>',
      '    <line x1="956" y1="256" x2="1166" y2="256" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="280" fill="#94A3B8" font-size="11">出水 pH</text>',
      '    <text data-bind="ww-ph" class="scada-num" x="1164" y="281" text-anchor="end" fill="#4ADE80" font-size="15.5" font-weight="800">--</text>',
      '    <text x="958" y="308" fill="#94A3B8" font-size="11">ORP 电位</text>',
      '    <text data-bind="ww-orp" class="scada-num" x="1164" y="309" text-anchor="end" fill="#38BDF8" font-size="14" font-weight="700">-- mV</text>',
      '    <text x="958" y="336" fill="#94A3B8" font-size="11">COD 浓度</text>',
      '    <text data-bind="ww-cod" class="scada-num" x="1164" y="337" text-anchor="end" fill="#FBBF24" font-size="14" font-weight="700">-- mg/L</text>',
      '    <text x="958" y="364" fill="#94A3B8" font-size="11">氨氮 NH₃-N</text>',
      '    <text data-bind="ww-nh3" class="scada-num" x="1164" y="365" text-anchor="end" fill="#38BDF8" font-size="14" font-weight="700">-- mg/L</text>',
      '    <text x="958" y="392" fill="#94A3B8" font-size="11">排放流量</text>',
      '    <text data-bind="ww-flow" class="scada-num" x="1164" y="393" text-anchor="end" fill="#4ADE80" font-size="14" font-weight="700">-- m³/h</text>',
      "  </g>",

      /* Bottom Row: pH Sparkline + Remote Controls */
      '  <rect x="14" y="428" width="416" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">出水 pH 在线趋势 (近1h)</text>',
      '  <text data-bind="ww-ph-big" class="scada-num" x="414" y="452" text-anchor="end" fill="var(--sc-green)" font-size="16" font-weight="800">--</text>',
      sparkBox(28, 462, 388, 74, "ww-sp", "#4ADE80", "pwSparkGreen"),

      '  <rect x="442" y="428" width="744" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="456" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">污水处理远程控制与加药设定</text>',
      ctrlPill(456, 462, 172, 34, "lift_pump_cmd", "提升泵", "ww-cmd-lift", "cyan"),
      ctrlPill(638, 462, 172, 34, "blower_cmd", "曝气风机", "ww-cmd-blow", "cyan"),
      ctrlPill(820, 462, 172, 34, "mixer_cmd", "搅拌机", "ww-cmd-mix", "cyan"),
      ctrlPill(1002, 462, 170, 34, "discharge_valve_cmd", "排放阀", "ww-cmd-vlv", "cyan"),
      ctrlPill(456, 504, 232, 34, "dosing_freq_sp", "加药频率", "ww-sp-dose", "amber"),
      ctrlPill(700, 504, 232, 34, "ph_low_sp", "pH下限", "ww-sp-phl", "cyan"),
      ctrlPill(944, 504, 228, 34, "ph_high_sp", "pH上限", "ww-sp-phh", "cyan"),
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

    setAttr(svg, "ww-lift-p-ring", "fill", liftRun ? "var(--sc-green)" : "var(--sc-slate)");
    setText(svg, "ww-lift-p-st", (liftRun ? "运行中" : "已停机") + " ⚙");
    setAttr(svg, "ww-lift-p-st", "fill", liftRun ? "#4ADE80" : "#94A3B8");

    setAttr(svg, "ww-mix-dot", "fill", mixRun ? "var(--sc-green)" : "var(--sc-slate)");
    setText(svg, "ww-mix-st", (mixRun ? "运行中" : "已停机") + " ⚙");
    setAttr(svg, "ww-mix-st", "fill", mixRun ? "#4ADE80" : "#94A3B8");

    setAttr(svg, "ww-dose-led", "fill", doseRun ? "var(--sc-green)" : "var(--sc-slate)");
    setText(svg, "ww-dose-st", (doseRun ? "加药中" : "待机") + " ⚙");
    setAttr(svg, "ww-dose-st", "fill", doseRun ? "#FBBF24" : "#94A3B8");

    setAttr(svg, "ww-blow-p-ring", "fill", blowRun ? "var(--sc-green)" : "var(--sc-slate)");
    setText(svg, "ww-blow-p-st", (blowRun ? "运行中" : "已停机") + " ⚙");
    setAttr(svg, "ww-blow-p-st", "fill", blowRun ? "#38BDF8" : "#94A3B8");

    setAttr(svg, "ww-f-lift", "data-active", liftRun ? "1" : "0");
    setAttr(svg, "ww-f-bio", "data-active", liftRun || blowRun ? "1" : "0");
    setAttr(svg, "ww-f-out", "data-active", vlvOpen ? "1" : "0");

    setAttr(svg, "ww-vlv-dot", "fill", vlvOpen ? "var(--sc-green)" : "var(--sc-red)");
    setAttr(svg, "ww-vlv-txt", "fill", vlvOpen ? "var(--sc-green)" : "var(--sc-red)");
    setText(svg, "ww-vlv-txt", (vlvOpen ? "排放阀开" : "排放阀关") + " ⚙");

    var eqLvl = clamp(numVal(pts, "eq_tank_lvl", 0), 0, 100);
    setBarWidth(svg, "ww-eq-bar", eqLvl, 100, 206, 0, 0);
    setText(svg, "ww-eq-lvl", fmtVal(pts.eq_tank_lvl) + "%");

    var effLvl = clamp(numVal(pts, "eff_tank_lvl", 0), 0, 100);
    setBarWidth(svg, "ww-eff-bar", effLvl, 100, 206, 0, 0);
    setText(svg, "ww-eff-lvl", fmtVal(pts.eff_tank_lvl) + "%");

    setText(svg, "ww-ph", fmtVal(pts.ph_val));
    setText(svg, "ww-ph-big", "pH " + fmtVal(pts.ph_val));
    setText(svg, "ww-orp", fmtVal(pts.orp_mv) + " mV");
    setText(svg, "ww-cod", fmtVal(pts.cod_mgl) + " mg/L");
    setText(svg, "ww-nh3", fmtVal(pts.nh3n_mgl) + " mg/L");
    setText(svg, "ww-flow", fmtVal(pts.eff_flow) + " m³/h");
    setSpark(svg, "ww-sp", getSparkSamples(data, "ph_val"), 32, 466, 380, 66);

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
      svgHeaderBar("消防水务与漏液 / 气体安全监测站", "SAFETY MONITOR · 3D 数字孪生 · 消防水池稳压 / 漏液感应 / 可燃有毒气体监测（只读隔离）", lockBadge),

      stage3D("safety_monitor_3d.jpg"),

      /* Glowing Animated Fire Water Network Flow Arrows */
      glowFlow("262,256 322,256", { color: "#F87171", halo: "#DC2626", glow: "pwHudGlowRed", marker: "pwArrRed", bind: "sf-flow", active: false }),
      '  <text x="292" y="244" text-anchor="middle" fill="#FCA5A5" font-size="10.5" font-weight="700">消防水池引水</text>',
      glowFlow("876,256 936,256", { color: "#F87171", halo: "#DC2626", glow: "pwHudGlowRed", marker: "pwArrRed", bind: "sf-flow2", active: false }),
      '  <text x="906" y="244" text-anchor="middle" fill="#FCA5A5" font-size="10.5" font-weight="700">喷淋 / 消火栓管网</text>',

      /* 45° Glowing Callout Anchors */
      hudCallout(454, 162, 412, 120, 254, 120, "#38BDF8", "pwHudGlowCyan"),
      hudCallout(414, 326, 372, 368, 254, 368, "#F87171", "pwHudGlowRed"),
      hudCallout(748, 162, 790, 120, 946, 120, "#4ADE80", "pwHudGlowGreen"),
      hudCallout(784, 326, 826, 368, 946, 368, "#FBBF24", "pwHudGlowAmber"),

      /* HUD 1 (Top-Left): Fire Water Pool & Pump Auto/Run/Fault Status (READ-ONLY) */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="74" width="230" height="162" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="24" y="74" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle cx="40" cy="88" r="4.5" fill="#38BDF8"/>',
      '    <text x="52" y="92" fill="#BAE6FD" font-size="11.5" font-weight="700">消防水池与泵组态</text>',
      '    <line x1="34" y1="102" x2="244" y2="102" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="124" fill="#94A3B8" font-size="11">消防高位水池液位</text>',
      '    <text data-bind="sf-tank-val" class="scada-num" x="242" y="125" text-anchor="end" fill="#38BDF8" font-size="15.5" font-weight="800">--%</text>',
      '    <rect x="36" y="133" width="206" height="8" rx="4" fill="#1E293B"/>',
      '    <rect data-bind="sf-tank-bar" data-base-fill="#38BDF8" x="36" y="133" width="180" height="8" rx="4" fill="#38BDF8"/>',
      '    <circle data-bind="sf-led-auto" cx="44" cy="164" r="4.8" fill="#4ADE80"/>',
      '    <text x="56" y="168" fill="#94A3B8" font-size="10.5">自动巡检</text>',
      '    <text data-bind="sf-txt-auto" x="242" y="168" text-anchor="end" fill="var(--sc-green)" font-size="11.5" font-weight="700">自动就绪</text>',
      '    <circle data-bind="sf-led-run" cx="44" cy="192" r="4.8" fill="#64748B"/>',
      '    <text x="56" y="196" fill="#94A3B8" font-size="10.5">消防主泵</text>',
      '    <text data-bind="sf-txt-run" x="242" y="196" text-anchor="end" fill="var(--sc-text-dim)" font-size="11.5" font-weight="700">待命静止</text>',
      '    <circle data-bind="sf-led-flt" cx="44" cy="220" r="4.8" fill="#4ADE80"/>',
      '    <text x="56" y="224" fill="#94A3B8" font-size="10.5">泵组故障</text>',
      '    <text data-bind="sf-txt-flt" x="242" y="224" text-anchor="end" fill="var(--sc-green)" font-size="11.5" font-weight="700">正常无故障</text>',
      "  </g>",

      /* HUD 2 (Bottom-Left): Sprinkler & Hydrant Network Pressure (READ-ONLY) */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="248" width="230" height="156" rx="9" fill="url(#pwHudGlass)" stroke="#F87171" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="24" y="248" width="230" height="28" rx="9" fill="rgba(248, 113, 113, 0.11)"/>',
      '    <circle cx="40" cy="262" r="4.5" fill="#F87171"/>',
      '    <text x="52" y="266" fill="#FEE2E2" font-size="11.5" font-weight="700">消防管网稳压监测</text>',
      '    <line x1="34" y1="276" x2="244" y2="276" stroke="#F87171" stroke-opacity="0.24" stroke-width="1"/>',
      '    <text x="36" y="304" fill="#94A3B8" font-size="11">喷淋管网压力</text>',
      '    <text data-bind="sf-spk-val" class="scada-num" x="242" y="306" text-anchor="end" fill="#38BDF8" font-size="16" font-weight="800">-- MPa</text>',
      '    <rect x="36" y="316" width="206" height="8" rx="4" fill="#1E293B"/>',
      '    <rect data-bind="sf-spk-bar" data-base-fill="#38BDF8" x="36" y="316" width="120" height="8" rx="4" fill="#38BDF8"/>',
      '    <text x="36" y="356" fill="#94A3B8" font-size="11">消火栓管网压力</text>',
      '    <text data-bind="sf-hyd-val" class="scada-num" x="242" y="358" text-anchor="end" fill="#FBBF24" font-size="16" font-weight="800">-- MPa</text>',
      '    <rect x="36" y="368" width="206" height="8" rx="4" fill="#1E293B"/>',
      '    <rect data-bind="sf-hyd-bar" data-base-fill="#FBBF24" x="36" y="368" width="110" height="8" rx="4" fill="#FBBF24"/>',
      "  </g>",

      /* HUD 3 (Top-Right): Floor Leak Detection Alarm Loop (READ-ONLY) */
      '  <g class="pw-blink" data-bind="sf-leak-box" data-alarm="0" filter="url(#pwShadow)">',
      '    <rect data-bind="sf-leak-bg" x="946" y="74" width="230" height="136" rx="9" fill="url(#pwHudGlass)" stroke="var(--sc-green)" stroke-width="1.5"/>',
      '    <rect x="946" y="74" width="230" height="28" rx="9" fill="rgba(74, 222, 128, 0.10)"/>',
      '    <circle cx="962" cy="88" r="4.5" fill="#4ADE80"/>',
      '    <text x="974" y="92" fill="#DCFCE7" font-size="11.5" font-weight="700">楼层漏液感应回路</text>',
      '    <line x1="956" y1="102" x2="1166" y2="102" stroke="#4ADE80" stroke-opacity="0.22" stroke-width="1"/>',
      '    <polyline data-bind="sf-leak-wire" points="962,138 994,138 1008,124 1024,152 1040,124 1056,152 1070,138 1160,138" fill="none" stroke="#4ADE80" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <text data-bind="sf-leak-txt" x="1061" y="190" text-anchor="middle" fill="var(--sc-green)" font-size="16" font-weight="800">回路干燥正常</text>',
      "  </g>",

      /* HUD 4 (Bottom-Right): Combustible Gas (%LEL) & Toxic Gas (ppm) (READ-ONLY) */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="222" width="230" height="182" rx="9" fill="url(#pwHudGlass)" stroke="#F59E0B" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="946" y="222" width="230" height="28" rx="9" fill="rgba(245, 158, 11, 0.10)"/>',
      '    <circle cx="962" cy="236" r="4.5" fill="#FBBF24"/>',
      '    <text x="974" y="240" fill="#FEF3C7" font-size="11.5" font-weight="700">可燃与有毒气体监测</text>',
      '    <line x1="956" y1="250" x2="1166" y2="250" stroke="#F59E0B" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="278" fill="#94A3B8" font-size="11">可燃气体 (%LEL)</text>',
      '    <text data-bind="sf-lel-val" class="scada-num" x="1164" y="280" text-anchor="end" fill="var(--sc-green)" font-size="16" font-weight="800">-- %LEL</text>',
      '    <rect x="958" y="290" width="206" height="10" rx="5" fill="#1E293B"/>',
      '    <rect data-bind="sf-lel-bar" data-base-fill="var(--sc-green)" x="958" y="290" width="10" height="10" rx="5" fill="var(--sc-green)"/>',
      '    <text x="958" y="334" fill="#94A3B8" font-size="11">有毒气体 (ppm)</text>',
      '    <text data-bind="sf-tox-val" class="scada-num" x="1164" y="336" text-anchor="end" fill="var(--sc-cyan)" font-size="16" font-weight="800">-- ppm</text>',
      '    <rect x="958" y="346" width="206" height="10" rx="5" fill="#1E293B"/>',
      '    <rect data-bind="sf-tox-bar" data-base-fill="var(--sc-cyan)" x="958" y="346" width="10" height="10" rx="5" fill="var(--sc-cyan)"/>',
      '    <text x="958" y="388" fill="#64748B" font-size="9.5">预警: 10%LEL / 10ppm · 联锁: 25</text>',
      "  </g>",

      /* Bottom Row: Gas Trend Sparkline + Read-Only Hardware Lockout Banner (ZERO WRITE CONTROLS) */
      '  <rect x="14" y="428" width="572" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">可燃气体浓度在线趋势 (%LEL · 近1h)</text>',
      sparkBox(28, 462, 544, 74, "sf-sp", "#38BDF8", "pwSparkCyan"),

      '  <rect x="598" y="428" width="588" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-amber)" stroke-opacity="0.55" stroke-width="1.2"/>',
      '  <text x="616" y="454" fill="var(--sc-amber)" font-size="12.5" font-weight="800">🔒 消防与安防硬件只读隔离声明 (ZERO WRITE CONTROLS)</text>',
      '  <text x="616" y="482" fill="var(--sc-text-sub)" font-size="11.5">依据 GB 50974 消防规范，本界面全部点位为 PLC / 消防主机硬件直采只读信号，</text>',
      '  <text x="616" y="504" fill="var(--sc-text-sub)" font-size="11.5">严禁上位机下发任何启停或屏蔽指令；如触发漏液或气体联锁，请立即按应急预案处置。</text>',
      '  <text x="616" y="532" fill="var(--sc-text-dim)" font-size="10.5">一级预警阈值：10% LEL / 10 ppm · 二级紧急联锁阈值：25% LEL / 25 ppm</text>',
      "</svg>"
    ].join("\n");
  }

  function updSafetyMonitor(svg, data) {
    var pts = (data && data.points) || {};
    var name = getDeviceName(data, "");
    if (name) setText(svg, "dev-name", name);

    var tankLvl = clamp(numVal(pts, "fire_tank_lvl", 0), 0, 100);
    setBarWidth(svg, "sf-tank-bar", tankLvl, 100, 206, 0, 0);
    setAttr(svg, "sf-tank-bar", "fill", tankLvl < 50 ? "#EF4444" : (tankLvl < 75 ? "#FBBF24" : "#38BDF8"));
    setText(svg, "sf-tank-val", fmtVal(pts.fire_tank_lvl) + "%");

    var spk = numVal(pts, "sprinkler_press", 0);
    var hyd = numVal(pts, "hydrant_press", 0);
    setText(svg, "sf-spk-val", fmtVal(pts.sprinkler_press) + " MPa");
    setBarWidth(svg, "sf-spk-bar", spk, 1.6, 206, 0, 0);
    setText(svg, "sf-hyd-val", fmtVal(pts.hydrant_press) + " MPa");
    setBarWidth(svg, "sf-hyd-bar", hyd, 1.6, 206, 0, 0);

    var pAuto = boolVal(pts, "fire_pump_auto");
    var pRun = boolVal(pts, "fire_pump_run");
    var pFlt = boolVal(pts, "fire_pump_fault");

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
    setBarWidth(svg, "sf-lel-bar", lel, 50, 206, 0.2, 0.5);

    setText(svg, "sf-tox-val", fmtVal(pts.gas_toxic_ppm) + " ppm");
    setAttr(svg, "sf-tox-val", "fill", tox >= 25 ? "var(--sc-red)" : (tox >= 10 ? "var(--sc-amber)" : "var(--sc-cyan)"));
    setBarWidth(svg, "sf-tox-bar", tox, 50, 206, 0.2, 0.5);

    setSpark(svg, "sf-sp", getSparkSamples(data, "gas_lel_pct"), 32, 466, 536, 66);
  }

  /* ==================== 7. POWER DISTRIBUTION & DRY TRANSFORMER (power_dist) ==================== */

  function tplPowerDist() {
    function tempColumn(x, bindPrefix, label) {
      return [
        "  <g>",
        '    <rect x="' + x + '" y="136" width="38" height="114" rx="6" fill="#0B1220" stroke="#475569" stroke-width="1.1"/>',
        '    <rect data-bind="' + bindPrefix + '-bar" x="' + (x + 5) + '" y="190" width="28" height="56" rx="4" fill="#4ADE80"/>',
        '    <rect x="' + x + '" y="136" width="38" height="114" rx="6" fill="url(#pwGlass)"/>',
        '    <text data-bind="' + bindPrefix + '-val" class="scada-num" x="' + (x + 19) + '" y="128" text-anchor="middle" fill="#F8FAFC" font-size="10.5" font-weight="700">--℃</text>',
        '    <text x="' + (x + 19) + '" y="268" text-anchor="middle" fill="#94A3B8" font-size="9.5" font-weight="700">' + escHtml(label) + "</text>",
        "  </g>"
      ].join("\n");
    }

    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="power_dist" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("10kV / 0.4kV 干式变压器与低压配电监测", "POWER DISTRIBUTION · 3D 数字孪生 · 10kV 进线断路器 / 环氧干式变压器 / 0.4kV 配电母排"),

      stage3D("power_dist_3d.jpg"),

      /* Glowing Animated Power Flow Arrows (10kV HV In -> Transformer -> 0.4kV LV Out) */
      glowFlow("262,256 322,256", { color: "#FBBF24", halo: "#D97706", glow: "pwHudGlowAmber", marker: "pwArrAmber", bind: "pd-f-hv" }),
      '  <text x="292" y="244" text-anchor="middle" fill="#FDE68A" font-size="10.5" font-weight="700">10kV 高压进线</text>',
      glowFlow("520,118 680,118", { color: "#FBBF24", halo: "#D97706", glow: "pwHudGlowAmber", marker: "pwArrAmber", bind: "pd-f-in", width: 2.6 }),
      '  <text x="600" y="108" text-anchor="middle" fill="#FDE68A" font-size="10" font-weight="700">干式变压器降压 · 磁耦合传能</text>',
      glowFlow("876,256 936,256", { color: "#38BDF8", halo: "#0284C7", glow: "pwHudGlowCyan", marker: "pwArrCyan", bind: "pd-f-lv" }),
      '  <text x="906" y="244" text-anchor="middle" fill="#7DD3FC" font-size="10.5" font-weight="700">0.4kV 低压出线</text>',

      /* 45° Glowing Callout Anchors */
      hudCallout(454, 162, 412, 120, 254, 120, "#FBBF24", "pwHudGlowAmber"),
      hudCallout(414, 326, 372, 368, 254, 368, "#38BDF8", "pwHudGlowCyan"),
      hudCallout(748, 162, 790, 120, 946, 120, "#FBBF24", "pwHudGlowAmber"),
      hudCallout(784, 326, 826, 368, 946, 368, "#38BDF8", "pwHudGlowCyan"),

      /* HUD 1 (Top-Left): HV Breaker, Active Power & Power Factor */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="74" width="230" height="156" rx="9" fill="url(#pwHudGlass)" stroke="#F59E0B" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="24" y="74" width="230" height="28" rx="9" fill="rgba(245, 158, 11, 0.10)"/>',
      '    <circle data-bind="pd-brk-dot" cx="40" cy="88" r="4.8" fill="#4ADE80"/>',
      '    <text x="52" y="92" fill="#FEF3C7" font-size="11.5" font-weight="700">高压断路器与负荷</text>',
      '    <line x1="34" y1="102" x2="244" y2="102" stroke="#F59E0B" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="128" fill="#94A3B8" font-size="11">主高压断路器</text>',
      '    <text data-bind="pd-brk-txt" x="242" y="129" text-anchor="end" fill="#4ADE80" font-size="13.5" font-weight="800">合闸带电</text>',
      '    <text x="36" y="168" fill="#94A3B8" font-size="11">总有功功率</text>',
      '    <text data-bind="pd-pkw" class="scada-num" x="242" y="170" text-anchor="end" fill="#FBBF24" font-size="18" font-weight="800">-- kW</text>',
      '    <text x="36" y="208" fill="#94A3B8" font-size="11">总功率因数 PF</text>',
      '    <text data-bind="pd-pf" class="scada-num" x="242" y="210" text-anchor="end" fill="#4ADE80" font-size="17" font-weight="800">--</text>',
      "  </g>",

      /* HUD 2 (Bottom-Left): Three-Phase Line Voltage & Current */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="242" width="230" height="162" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="24" y="242" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle cx="40" cy="256" r="4.5" fill="#38BDF8"/>',
      '    <text x="52" y="260" fill="#BAE6FD" font-size="11.5" font-weight="700">三相线电压与电流</text>',
      '    <line x1="34" y1="270" x2="244" y2="270" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="294" fill="#FBBF24" font-size="11" font-weight="700">A相</text>',
      '    <text data-bind="pd-uab" class="scada-num" x="148" y="295" text-anchor="end" fill="#F8FAFC" font-size="12.5" font-weight="700">-- V</text>',
      '    <text data-bind="pd-ia" class="scada-num" x="242" y="295" text-anchor="end" fill="#38BDF8" font-size="12.5" font-weight="700">-- A</text>',
      '    <line x1="34" y1="308" x2="244" y2="308" stroke="#1E293B" stroke-width="1"/>',
      '    <text x="36" y="334" fill="#4ADE80" font-size="11" font-weight="700">B相</text>',
      '    <text data-bind="pd-ubc" class="scada-num" x="148" y="335" text-anchor="end" fill="#F8FAFC" font-size="12.5" font-weight="700">-- V</text>',
      '    <text data-bind="pd-ib" class="scada-num" x="242" y="335" text-anchor="end" fill="#38BDF8" font-size="12.5" font-weight="700">-- A</text>',
      '    <line x1="34" y1="348" x2="244" y2="348" stroke="#1E293B" stroke-width="1"/>',
      '    <text x="36" y="374" fill="#F87171" font-size="11" font-weight="700">C相</text>',
      '    <text data-bind="pd-uca" class="scada-num" x="148" y="375" text-anchor="end" fill="#F8FAFC" font-size="12.5" font-weight="700">-- V</text>',
      '    <text data-bind="pd-ic" class="scada-num" x="242" y="375" text-anchor="end" fill="#38BDF8" font-size="12.5" font-weight="700">-- A</text>',
      "  </g>",

      /* HUD 3 (Top-Right): Three-Phase Winding & Busbar Thermal Columns */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="74" width="230" height="214" rx="9" fill="url(#pwHudGlass)" stroke="#F59E0B" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="946" y="74" width="230" height="28" rx="9" fill="rgba(245, 158, 11, 0.10)"/>',
      '    <circle cx="962" cy="88" r="4.5" fill="#FBBF24"/>',
      '    <text x="974" y="92" fill="#FEF3C7" font-size="11.5" font-weight="700">三相绕组与母排温升</text>',
      '    <line x1="956" y1="102" x2="1166" y2="102" stroke="#F59E0B" stroke-opacity="0.22" stroke-width="1"/>',
      tempColumn(958, "pd-ta", "A相"),
      tempColumn(1012, "pd-tb", "B相"),
      tempColumn(1066, "pd-tc", "C相"),
      tempColumn(1120, "pd-tbus", "母排"),
      "  </g>",

      /* HUD 4 (Bottom-Right): Dry Transformer Cooling Fan (Clickable: tx_fan_cmd) */
      '  <g class="scada-ctrl-hit" role="button" tabindex="0" pointer-events="all" data-role="tx_fan_cmd" filter="url(#pwShadow)">',
      '    <rect class="scada-ctrl-box" data-bind="pd-fan-box" x="946" y="300" width="230" height="104" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="946" y="300" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle data-bind="pd-fan-dot" cx="962" cy="314" r="4.8" fill="var(--sc-cyan)"/>',
      '    <text x="974" y="318" fill="#BAE6FD" font-size="11.5" font-weight="700">干变横流冷却风机</text>',
      '    <text x="1166" y="318" text-anchor="end" fill="#38BDF8" font-size="10" font-weight="600">⚙ 控制</text>',
      '    <line x1="956" y1="328" x2="1166" y2="328" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text data-bind="pd-fan-txt" x="1061" y="362" text-anchor="middle" fill="var(--sc-cyan)" font-size="14" font-weight="800">冷却风机：运行中</text>',
      '    <text x="1061" y="388" text-anchor="middle" fill="#64748B" font-size="9.5">绕组≥85℃ 自动启风 · ≥110℃ 跳闸</text>',
      "  </g>",

      /* Bottom Row: Active Power Sparkline + Cooling Fan Control */
      '  <rect x="14" y="428" width="690" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">总有功功率负荷趋势 (近1h)</text>',
      '  <text data-bind="pd-pkw-big" class="scada-num" x="688" y="452" text-anchor="end" fill="var(--sc-amber)" font-size="16" font-weight="800">-- kW</text>',
      sparkBox(28, 462, 662, 74, "pd-sp", "#FBBF24", "pwSparkAmber"),

      '  <rect x="716" y="428" width="470" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="732" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">干式变压器远程联控</text>',
      ctrlPill(732, 466, 438, 40, "tx_fan_cmd", "干变底部横流冷却风机控制", "pd-cmd-fan", "cyan"),
      '  <text x="732" y="532" fill="var(--sc-text-dim)" font-size="10.5">告警整定：三相绕组 85℃ 预警 / 110℃ 超温跳闸 · 低压母排 70℃ 预警</text>',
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

    setAttr(svg, "pd-brk-dot", "fill", trip ? "#EF4444" : (brk ? "#4ADE80" : "#94A3B8"));
    setAttr(svg, "pd-brk-txt", "fill", trip ? "#EF4444" : (brk ? "#4ADE80" : "#94A3B8"));
    setText(svg, "pd-brk-txt", trip ? "跳闸故障!" : (brk ? "合闸带电" : "已分闸"));

    setAttr(svg, "pd-fan-dot", "fill", fan ? "var(--sc-cyan)" : "var(--sc-slate)");
    setAttr(svg, "pd-fan-box", "stroke", fan ? "#38BDF8" : "#475569");
    setText(svg, "pd-fan-txt", "冷却风机：" + (fan ? "运行中" : "已停机"));
    setAttr(svg, "pd-fan-txt", "fill", fan ? "var(--sc-cyan)" : "var(--sc-text-dim)");

    function setTempCol(prefix, val, warn, alarm) {
      var h = Math.max(6, (clamp(val, 0, 140) / 140) * 106);
      setAttr(svg, prefix + "-bar", "y", (246 - h).toFixed(1));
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
    setText(svg, "pd-pkw-big", fmtVal(pts.p_kw) + " kW");
    setText(svg, "pd-pf", fmtVal(pts.pf));
    setText(svg, "pd-cmd-fan", boolVal(pts, "tx_fan_cmd") ? "运行" : "停止");
    setSpark(svg, "pd-sp", getSparkSamples(data, "p_kw"), 32, 466, 654, 66);
  }

  /* ==================== 8. UPS & DIESEL GENERATOR (ups_generator) ==================== */

  function tplUpsGenerator() {
    return [
      '<svg class="scada-hvac-svg scada-pw-svg" data-eq-type="ups_generator" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg">',
      svgDefs(),
      svgHeaderBar("UPS 不间断电源与应急柴油发电机组", "UPS & GENERATOR · 3D 数字孪生 · 双变换 UPS 能量流 / 蓄电池组 / ATS / 应急柴发"),

      stage3D("ups_generator_3d.jpg"),

      /* Glowing Animated Mains / Battery / Inverter Energy Flow Arrows */
      glowFlow("262,240 322,240", { color: "#38BDF8", halo: "#0284C7", glow: "pwHudGlowCyan", marker: "pwArrCyan", bind: "ug-f-mains" }),
      '  <text x="292" y="228" text-anchor="middle" fill="#7DD3FC" font-size="10.5" font-weight="700">市电整流</text>',
      glowFlow("262,290 322,290", { color: "#4ADE80", halo: "#16A34A", glow: "pwHudGlowGreen", marker: "pwArrGreen", bind: "ug-f-batt", active: false }),
      '  <text x="292" y="310" text-anchor="middle" fill="#86EFAC" font-size="10" font-weight="700">电池逆变</text>',
      glowFlow("520,118 680,118", { color: "#FBBF24", halo: "#D97706", glow: "pwHudGlowAmber", marker: "pwArrAmber", bind: "ug-f-bypass", active: false, width: 2.6 }),
      '  <text data-bind="ug-byp-lbl" x="600" y="108" text-anchor="middle" fill="var(--sc-text-dim)" font-size="10" font-weight="700">静态旁路支路 STATIC BYPASS</text>',
      glowFlow("876,256 936,256", { color: "#4ADE80", halo: "#16A34A", glow: "pwHudGlowGreen", marker: "pwArrGreen", bind: "ug-f-load" }),
      '  <text x="906" y="244" text-anchor="middle" fill="#86EFAC" font-size="10.5" font-weight="700">逆变稳压输出</text>',

      /* 45° Glowing Callout Anchors */
      hudCallout(454, 162, 412, 120, 254, 120, "#4ADE80", "pwHudGlowGreen"),
      hudCallout(414, 326, 372, 368, 254, 368, "#4ADE80", "pwHudGlowGreen"),
      hudCallout(748, 162, 790, 120, 946, 120, "#38BDF8", "pwHudGlowCyan"),
      hudCallout(784, 326, 826, 368, 946, 368, "#FBBF24", "pwHudGlowAmber"),

      /* HUD 1 (Top-Left): UPS Mode, Load Rate & Output Power */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="74" width="230" height="156" rx="9" fill="url(#pwHudGlass)" stroke="#4ADE80" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="24" y="74" width="230" height="28" rx="9" fill="rgba(74, 222, 128, 0.10)"/>',
      '    <circle cx="40" cy="88" r="4.5" fill="#4ADE80"/>',
      '    <text x="52" y="92" fill="#DCFCE7" font-size="11.5" font-weight="700">UPS 双变换运行态</text>',
      '    <line x1="34" y1="102" x2="244" y2="102" stroke="#4ADE80" stroke-opacity="0.22" stroke-width="1"/>',
      '    <rect data-bind="ug-mode-bg" x="36" y="112" width="206" height="26" rx="13" fill="var(--sc-green-soft)" stroke="var(--sc-green)" stroke-width="1.2"/>',
      '    <text data-bind="ug-mode-txt" x="139" y="129" text-anchor="middle" fill="var(--sc-green)" font-size="11.5" font-weight="800">在线双变换模式</text>',
      '    <text x="36" y="168" fill="#94A3B8" font-size="11">关键负载率</text>',
      '    <text data-bind="ug-load-pct" class="scada-num" x="242" y="170" text-anchor="end" fill="#4ADE80" font-size="18" font-weight="800">--%</text>',
      '    <text x="36" y="206" fill="#94A3B8" font-size="11">输出有功功率</text>',
      '    <text data-bind="ug-pwr" class="scada-num" x="242" y="208" text-anchor="end" fill="#FBBF24" font-size="17" font-weight="800">-- kW</text>',
      "  </g>",

      /* HUD 2 (Bottom-Left): Battery Bank SOC Cells, Voltage & Temperature */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="24" y="242" width="230" height="162" rx="9" fill="url(#pwHudGlass)" stroke="#4ADE80" stroke-opacity="0.55" stroke-width="1.4"/>',
      '    <rect x="24" y="242" width="230" height="28" rx="9" fill="rgba(74, 222, 128, 0.09)"/>',
      '    <circle cx="40" cy="256" r="4.5" fill="#4ADE80"/>',
      '    <text x="52" y="260" fill="#DCFCE7" font-size="11.5" font-weight="700">蓄电池组 SOC 电量</text>',
      '    <line x1="34" y1="270" x2="244" y2="270" stroke="#4ADE80" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="36" y="298" fill="#94A3B8" font-size="11">剩余电量 SOC</text>',
      '    <text data-bind="ug-batt-soc" class="scada-num" x="242" y="301" text-anchor="end" fill="#4ADE80" font-size="20" font-weight="800">--%</text>',
      '    <rect x="36" y="314" width="202" height="22" rx="5" fill="#0B1220" stroke="#475569" stroke-width="1.1"/>',
      '    <rect x="238" y="320" width="5" height="10" rx="1.5" fill="#64748B"/>',
      '    <rect data-bind="ug-soc-bar" data-base-fill="var(--sc-green)" x="40" y="318" width="160" height="14" rx="3" fill="var(--sc-green)"/>',
      '    <g stroke="#081020" stroke-width="2">',
      '      <line x1="80" y1="316" x2="80" y2="334"/><line x1="120" y1="316" x2="120" y2="334"/>',
      '      <line x1="160" y1="316" x2="160" y2="334"/><line x1="200" y1="316" x2="200" y2="334"/>',
      "    </g>",
      '    <text data-bind="ug-batt-vt" class="scada-num" x="139" y="368" text-anchor="middle" fill="#CBD5E1" font-size="11" font-weight="700">电池电压 -- V · 温度 -- ℃</text>',
      '    <text x="139" y="392" text-anchor="middle" fill="#64748B" font-size="9.5">SOC &lt; 30% 低电量告警 · 浮充监控中</text>',
      "  </g>",

      /* HUD 3 (Top-Right): ATS Position & Diesel Generator Auto/Run/Fault Status */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="74" width="230" height="162" rx="9" fill="url(#pwHudGlass)" stroke="#38BDF8" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="946" y="74" width="230" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '    <circle data-bind="ug-ats-dot" cx="962" cy="88" r="4.5" fill="#38BDF8"/>',
      '    <text x="974" y="92" fill="#BAE6FD" font-size="11.5" font-weight="700">ATS 切换与柴发状态</text>',
      '    <line x1="956" y1="102" x2="1166" y2="102" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="126" fill="#94A3B8" font-size="11">ATS 双电源位置</text>',
      '    <text data-bind="ug-ats-txt" x="1164" y="127" text-anchor="end" fill="var(--sc-cyan)" font-size="13" font-weight="800">市电主供</text>',
      '    <line x1="956" y1="138" x2="1166" y2="138" stroke="#1E293B" stroke-width="1"/>',
      '    <text x="958" y="160" fill="#94A3B8" font-size="11">柴发自动模式</text>',
      '    <text data-bind="ug-gen-auto" x="1164" y="161" text-anchor="end" fill="var(--sc-green)" font-size="12" font-weight="700">自动就绪</text>',
      '    <text x="958" y="188" fill="#94A3B8" font-size="11">柴发运行状态</text>',
      '    <text data-bind="ug-gen-run" x="1164" y="189" text-anchor="end" fill="var(--sc-text-dim)" font-size="12" font-weight="700">静止待命</text>',
      '    <text x="958" y="216" fill="#94A3B8" font-size="11">机组故障诊断</text>',
      '    <text data-bind="ug-gen-flt" x="1164" y="217" text-anchor="end" fill="var(--sc-green)" font-size="12" font-weight="700">无故障</text>',
      "  </g>",

      /* HUD 4 (Bottom-Right): Day Fuel Tank Level & Coolant Temperature */
      '  <g filter="url(#pwShadow)">',
      '    <rect x="946" y="248" width="230" height="156" rx="9" fill="url(#pwHudGlass)" stroke="#F59E0B" stroke-opacity="0.58" stroke-width="1.4"/>',
      '    <rect x="946" y="248" width="230" height="28" rx="9" fill="rgba(245, 158, 11, 0.10)"/>',
      '    <circle cx="962" cy="262" r="4.5" fill="#FBBF24"/>',
      '    <text x="974" y="266" fill="#FEF3C7" font-size="11.5" font-weight="700">日用油箱与冷却水温</text>',
      '    <line x1="956" y1="276" x2="1166" y2="276" stroke="#F59E0B" stroke-opacity="0.22" stroke-width="1"/>',
      '    <text x="958" y="304" fill="#94A3B8" font-size="11">日用柴油箱液位</text>',
      '    <text data-bind="ug-fuel-val" class="scada-num" x="1164" y="306" text-anchor="end" fill="#FBBF24" font-size="17" font-weight="800">--%</text>',
      '    <rect x="958" y="316" width="206" height="10" rx="5" fill="#1E293B"/>',
      '    <rect data-bind="ug-fuel-bar" data-base-fill="#F59E0B" x="958" y="316" width="150" height="10" rx="5" fill="#F59E0B"/>',
      '    <text x="958" y="356" fill="#94A3B8" font-size="11">冷却液水温</text>',
      '    <text data-bind="ug-cool-t" class="scada-num" x="1164" y="358" text-anchor="end" fill="#38BDF8" font-size="16" font-weight="800">-- ℃</text>',
      '    <text x="958" y="388" fill="#94A3B8" font-size="10.5">柴发就绪状态</text>',
      '    <text data-bind="ug-gen-st" x="1164" y="388" text-anchor="end" fill="#94A3B8" font-size="11" font-weight="700">待机就绪</text>',
      "  </g>",

      /* Bottom Row: UPS Power Sparkline + L3 High-Risk Generator Test Button */
      '  <rect x="14" y="428" width="632" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="28" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">UPS 输出有功功率趋势 (近1h)</text>',
      '  <text data-bind="ug-pwr-big" class="scada-num" x="630" y="452" text-anchor="end" fill="var(--sc-amber)" font-size="16" font-weight="800">-- kW</text>',
      sparkBox(28, 462, 604, 74, "ug-sp", "#4ADE80", "pwSparkGreen"),

      '  <rect x="658" y="428" width="528" height="122" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '  <text x="674" y="450" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">应急柴发高危空载试机控制 (L3)</text>',
      ctrlPill(674, 464, 496, 44, "gen_test_cmd", "⚠ L3 高危操作 · 柴油发电机空载试机指令", "ug-cmd-test", "danger"),
      '  <text x="674" y="534" fill="var(--sc-text-dim)" font-size="10.5">注：L3 级高危指令需经管理员二次口令确认并记录审计日志</text>',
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
    setAttr(svg, "ug-f-batt", "data-active", upsMode === 2 ? "1" : "0");
    setAttr(svg, "ug-f-bypass", "data-active", upsMode === 3 || bypAlarm ? "1" : "0");
    setAttr(svg, "ug-byp-lbl", "fill", upsMode === 3 || bypAlarm ? "var(--sc-amber)" : "var(--sc-text-dim)");
    setAttr(svg, "ug-f-load", "data-active", "1");

    setText(svg, "ug-load-pct", fmtVal(pts.load_pct) + "%");
    setText(svg, "ug-pwr", fmtVal(pts.power_kw) + " kW");
    setText(svg, "ug-pwr-big", fmtVal(pts.power_kw) + " kW");
    setSpark(svg, "ug-sp", getSparkSamples(data, "power_kw"), 32, 466, 596, 66);

    var soc = clamp(numVal(pts, "batt_soc", 0), 0, 100);
    setText(svg, "ug-batt-soc", fmtVal(pts.batt_soc) + "%");
    setBarWidth(svg, "ug-soc-bar", soc, 100, 194, 0, 0);
    setAttr(svg, "ug-soc-bar", "fill", soc < 30 ? "var(--sc-red)" : (soc < 60 ? "var(--sc-amber)" : "var(--sc-green)"));
    setText(svg, "ug-batt-vt", "电池电压 " + fmtVal(pts.batt_volt) + " V · 温度 " + fmtVal(pts.batt_temp) + " ℃");

    setAttr(svg, "ug-ats-dot", "fill", atsMains ? "#38BDF8" : "#FBBF24");
    setAttr(svg, "ug-ats-txt", "fill", atsMains ? "var(--sc-cyan)" : "var(--sc-amber)");
    setText(svg, "ug-ats-txt", atsMains ? "市电主供" : "柴发备供");

    var fuel = clamp(numVal(pts, "fuel_lvl", 0), 0, 100);
    setBarWidth(svg, "ug-fuel-bar", fuel, 100, 206, 0, 0);
    setAttr(svg, "ug-fuel-bar", "fill", fuel < 20 ? "#EF4444" : (fuel < 40 ? "#FBBF24" : "#F59E0B"));
    setText(svg, "ug-fuel-val", fmtVal(pts.fuel_lvl) + "%");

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
