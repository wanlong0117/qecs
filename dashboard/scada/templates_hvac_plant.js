/* QECS HVAC & Chiller Plant SVG Templates (Zero-Build Vanilla JS IIFE)
 * Realistic 2.5D Industrial Digital Twin visual language matching ahu_svg.js (var(--sc-*))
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

  function buildWavePath(x, y, w, amp) {
    var a = amp || 3.5;
    var seg = w / 4;
    var y0 = Number(y);
    return (
      "M " + x.toFixed(1) + " " + y0.toFixed(1) +
      " Q " + (x + seg * 0.5).toFixed(1) + " " + (y0 - a).toFixed(1) + ", " + (x + seg).toFixed(1) + " " + y0.toFixed(1) +
      " T " + (x + seg * 2).toFixed(1) + " " + y0.toFixed(1) +
      " T " + (x + seg * 3).toFixed(1) + " " + y0.toFixed(1) +
      " T " + (x + w).toFixed(1) + " " + y0.toFixed(1)
    );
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

  /* -------------------- Shared 2.5D Industrial Material Library -------------------- */

  function svgDefs() {
    return [
      "  <defs>",
      /* Sparkline Gradients */
      '    <linearGradient id="hpSparkCyan" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.34"/>',
      '      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.0"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpSparkGreen" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#4ADE80" stop-opacity="0.30"/>',
      '      <stop offset="100%" stop-color="#4ADE80" stop-opacity="0.0"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpSparkAmber" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#FBBF24" stop-opacity="0.32"/>',
      '      <stop offset="100%" stop-color="#FBBF24" stop-opacity="0.0"/>',
      "    </linearGradient>",

      /* Cylindrical Metallic Vessel Gradients (Horizontal Cylinders: Top Highlight -> Mid Body -> Deep Shadow) */
      '    <linearGradient id="hpCylBlue" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0C4A6E"/>',
      '      <stop offset="16%" stop-color="#38BDF8"/>',
      '      <stop offset="28%" stop-color="#BAE6FD"/>',
      '      <stop offset="46%" stop-color="#0284C7"/>',
      '      <stop offset="78%" stop-color="#075985"/>',
      '      <stop offset="100%" stop-color="#042338"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpCylAmber" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#78350F"/>',
      '      <stop offset="16%" stop-color="#F59E0B"/>',
      '      <stop offset="28%" stop-color="#FEF3C7"/>',
      '      <stop offset="46%" stop-color="#D97706"/>',
      '      <stop offset="78%" stop-color="#92400E"/>',
      '      <stop offset="100%" stop-color="#451A03"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpCylSteel" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#334155"/>',
      '      <stop offset="18%" stop-color="#94A3B8"/>',
      '      <stop offset="30%" stop-color="#E2E8F0"/>',
      '      <stop offset="52%" stop-color="#64748B"/>',
      '      <stop offset="82%" stop-color="#334155"/>',
      '      <stop offset="100%" stop-color="#0F172A"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpCylSteelV" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#1E293B"/>',
      '      <stop offset="18%" stop-color="#64748B"/>',
      '      <stop offset="32%" stop-color="#CBD5E1"/>',
      '      <stop offset="55%" stop-color="#475569"/>',
      '      <stop offset="84%" stop-color="#1E293B"/>',
      '      <stop offset="100%" stop-color="#090F1C"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpCylFrpV" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#132A38"/>',
      '      <stop offset="20%" stop-color="#2B5B73"/>',
      '      <stop offset="35%" stop-color="#67A4BD"/>',
      '      <stop offset="58%" stop-color="#1E4559"/>',
      '      <stop offset="86%" stop-color="#102836"/>',
      '      <stop offset="100%" stop-color="#08161F"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpCylDark" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#1E293B"/>',
      '      <stop offset="24%" stop-color="#64748B"/>',
      '      <stop offset="52%" stop-color="#334155"/>',
      '      <stop offset="100%" stop-color="#090F1C"/>',
      "    </linearGradient>",

      /* 2.5D Sheet-Metal Casing & Duct Gradients */
      '    <linearGradient id="hpTopFace" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#64748B" stop-opacity="0.72"/>',
      '      <stop offset="50%" stop-color="#475569" stop-opacity="0.80"/>',
      '      <stop offset="100%" stop-color="#334155" stop-opacity="0.92"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpSideFace" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#1E293B" stop-opacity="0.96"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="0.98"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpChamber" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0A1222" stop-opacity="0.97"/>',
      '      <stop offset="22%" stop-color="#132038" stop-opacity="0.93"/>',
      '      <stop offset="82%" stop-color="#0F172A" stop-opacity="0.95"/>',
      '      <stop offset="100%" stop-color="#070C17" stop-opacity="0.98"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpMetalFrame" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#94A3B8"/>',
      '      <stop offset="28%" stop-color="#CBD5E1"/>',
      '      <stop offset="68%" stop-color="#64748B"/>',
      '      <stop offset="100%" stop-color="#334155"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpBaseRail" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#64748B"/>',
      '      <stop offset="45%" stop-color="#334155"/>',
      '      <stop offset="100%" stop-color="#090F1C"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpCopperTube" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#FEF3C7"/>',
      '      <stop offset="35%" stop-color="#F59E0B"/>',
      '      <stop offset="75%" stop-color="#B45309"/>',
      '      <stop offset="100%" stop-color="#451A03"/>',
      "    </linearGradient>",

      /* Water & Liquid Gradients */
      '    <linearGradient id="hpWaterFill" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#7DD3FC" stop-opacity="0.72"/>',
      '      <stop offset="28%" stop-color="#38BDF8" stop-opacity="0.68"/>',
      '      <stop offset="100%" stop-color="#0369A1" stop-opacity="0.88"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpHotWaterFill" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#FDE68A" stop-opacity="0.78"/>',
      '      <stop offset="30%" stop-color="#F59E0B" stop-opacity="0.74"/>',
      '      <stop offset="100%" stop-color="#DC2626" stop-opacity="0.88"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpGlassGlare" x1="0" y1="0" x2="1" y2="1">',
      '      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.24"/>',
      '      <stop offset="42%" stop-color="#FFFFFF" stop-opacity="0.03"/>',
      '      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.08"/>',
      "    </linearGradient>",

      /* Volute & Impeller Gradients */
      '    <radialGradient id="hpVolute" cx="36%" cy="30%" r="68%">',
      '      <stop offset="0%" stop-color="#475569"/>',
      '      <stop offset="56%" stop-color="#1E293B"/>',
      '      <stop offset="100%" stop-color="#090F1C"/>',
      "    </radialGradient>",
      '    <radialGradient id="hpHub" cx="35%" cy="35%" r="65%">',
      '      <stop offset="0%" stop-color="#F1F5F9"/>',
      '      <stop offset="58%" stop-color="#64748B"/>',
      '      <stop offset="100%" stop-color="#1E293B"/>',
      "    </radialGradient>",
      '    <linearGradient id="hpBladeCyan" x1="0" y1="0" x2="1" y2="1">',
      '      <stop offset="0%" stop-color="#BAE6FD"/>',
      '      <stop offset="50%" stop-color="#38BDF8"/>',
      '      <stop offset="100%" stop-color="#0369A1"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpBladeGreen" x1="0" y1="0" x2="1" y2="1">',
      '      <stop offset="0%" stop-color="#BBF7D0"/>',
      '      <stop offset="50%" stop-color="#4ADE80"/>',
      '      <stop offset="100%" stop-color="#15803D"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpBladeAmber" x1="0" y1="0" x2="1" y2="1">',
      '      <stop offset="0%" stop-color="#FEF3C7"/>',
      '      <stop offset="50%" stop-color="#FBBF24"/>',
      '      <stop offset="100%" stop-color="#B45309"/>',
      "    </linearGradient>",

      /* Drop Shadow & HUD Glow Filters */
      '    <filter id="hpShadow" x="-10%" y="-10%" width="125%" height="130%">',
      '      <feDropShadow dx="0" dy="6" stdDeviation="6" flood-color="#020617" flood-opacity="0.46"/>',
      "    </filter>",
      '    <filter id="hpHudGlowCyan" x="-40%" y="-40%" width="180%" height="180%">',
      '      <feGaussianBlur stdDeviation="3.2" result="blur"/>',
      '      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>',
      "    </filter>",
      '    <filter id="hpHudGlowAmber" x="-40%" y="-40%" width="180%" height="180%">',
      '      <feGaussianBlur stdDeviation="3.2" result="blur"/>',
      '      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>',
      "    </filter>",

      /* 3D Stage Seamless Edge Feathering & Glass HUD Gradients */
      '    <linearGradient id="hpHudGlass" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#111F38" stop-opacity="0.88"/>',
      '      <stop offset="100%" stop-color="#081020" stop-opacity="0.93"/>',
      "    </linearGradient>",
      '    <radialGradient id="hpStageVignette" cx="50%" cy="50%" r="54%">',
      '      <stop offset="58%" stop-color="#0B1220" stop-opacity="0"/>',
      '      <stop offset="86%" stop-color="#0B1220" stop-opacity="0.62"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="0.98"/>',
      "    </radialGradient>",
      '    <linearGradient id="hpFadeL" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="1"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="0"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpFadeR" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="0"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="1"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpFadeT" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="1"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="0"/>',
      "    </linearGradient>",
      '    <linearGradient id="hpFadeB" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="0"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="1"/>',
      "    </linearGradient>",
      '    <clipPath id="hpChStageClip">',
      '      <rect x="16" y="64" width="1168" height="364" rx="10"/>',
      "    </clipPath>",

      /* Flow Arrow Markers */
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

  /* 3D Pipe Helper: outer dark wall + metallic body + highlight ridge + animated flow overlay */
  function svgPipe3D(pts, theme, w, flowBind, markerId, activeAttr) {
    var pw = w || 10;
    var palette = {
      cyan: { dark: "#082F49", mid: "#0284C7", hi: "#7DD3FC", flow: "#BAE6FD" },
      amber: { dark: "#451A03", mid: "#D97706", hi: "#FDE68A", flow: "#FEF3C7" },
      green: { dark: "#052E16", mid: "#15803D", hi: "#86EFAC", flow: "#BBF7D0" },
      steel: { dark: "#0F172A", mid: "#475569", hi: "#CBD5E1", flow: "#E2E8F0" },
      hot: { dark: "#450A0A", mid: "#EA580C", hi: "#FED7AA", flow: "#FEF3C7" }
    };
    var p = palette[theme] || palette.cyan;
    var bindAttr = flowBind ? ' data-bind="' + flowBind + '"' : "";
    var actAttr = activeAttr !== undefined ? ' data-active="' + activeAttr + '"' : "";
    var mkAttr = markerId ? ' marker-end="url(#' + markerId + ')"' : "";
    return [
      '    <polyline points="' + pts + '" fill="none" stroke="' + p.dark + '" stroke-width="' + (pw + 3) + '" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <polyline points="' + pts + '" fill="none" stroke="' + p.mid + '" stroke-width="' + pw + '" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <polyline points="' + pts + '" fill="none" stroke="' + p.hi + '" stroke-opacity="0.48" stroke-width="' + Math.max(2, pw * 0.28).toFixed(1) + '" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <polyline' + bindAttr + actAttr + ' class="scada-flow-line" points="' + pts + '" fill="none" stroke="' + p.flow + '" stroke-width="' + Math.max(2.6, pw * 0.34).toFixed(1) + '" stroke-linecap="round" stroke-linejoin="round"' + mkAttr + "/>"
    ].join("\n");
  }

  function svgFlange(x, y, horizontal, len) {
    var l = len || 18;
    if (horizontal) {
      return '    <rect x="' + (x - l / 2).toFixed(1) + '" y="' + (y - 3).toFixed(1) + '" width="' + l + '" height="6" rx="1.5" fill="url(#hpMetalFrame)" stroke="#0F172A" stroke-width="0.9"/>';
    }
    return '    <rect x="' + (x - 3).toFixed(1) + '" y="' + (y - l / 2).toFixed(1) + '" width="6" height="' + l + '" rx="1.5" fill="url(#hpMetalFrame)" stroke="#0F172A" stroke-width="0.9"/>';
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

  /* Realistic 6-blade Metallic Impeller (centered with invisible anchor circle so CSS spin never wobbles) */
  function svgImpeller(cx, cy, r, bindName, bladeColor, running) {
    var gradId = "hpBladeCyan";
    var strokeCol = "#7DD3FC";
    if (bladeColor && bladeColor.indexOf("green") >= 0) {
      gradId = "hpBladeGreen";
      strokeCol = "#86EFAC";
    } else if (bladeColor && bladeColor.indexOf("amber") >= 0) {
      gradId = "hpBladeAmber";
      strokeCol = "#FDE68A";
    }
    var runAttr = running === false ? "0" : "1";
    var b = r * 0.80;
    var s = r * 0.36;
    var blades = [];
    for (var i = 0; i < 6; i++) {
      var deg = i * 60;
      blades.push(
        '        <path d="M' + cx + " " + cy + " C" + (cx - s * 0.32).toFixed(1) + " " + (cy - b * 0.56).toFixed(1) + ", " + (cx + s * 0.88).toFixed(1) + " " + (cy - b).toFixed(1) + ", " + (cx + s * 0.44).toFixed(1) + " " + (cy - s * 0.34).toFixed(1) + ' Z" fill="url(#' + gradId + ')" stroke="' + strokeCol + '" stroke-width="0.6" transform="rotate(' + deg + " " + cx + " " + cy + ')"/>'
      );
    }
    return [
      '      <g class="scada-impeller" data-bind="' + bindName + '" data-running="' + runAttr + '">',
      '        <circle cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="none" stroke="none"/>',
      blades.join("\n"),
      '        <circle cx="' + cx + '" cy="' + cy + '" r="' + Math.max(4, Math.round(r * 0.24)) + '" fill="url(#hpHub)" stroke="' + strokeCol + '" stroke-width="1.4"/>',
      '        <circle cx="' + cx + '" cy="' + cy + '" r="' + Math.max(1.8, (r * 0.08)).toFixed(1) + '" fill="#F8FAFC"/>',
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
      " · 2.5D 工业数字孪生";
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
   * 1. AH (空调箱 / 风柜) — 2.5D 保温钣金箱体 + 折褶滤网 + 铜管翅片盘管 + 3D 水阀 + 蜗壳送风机
   * ====================================================================== */
  function tplAh() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="ah" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="空调箱工艺流程图">',
      svgDefs(),
      svgHeader("A-AH-101", "生产车间空调箱 · 2.5D 工业数字孪生画面"),

      /* 2.5D Double-Wall Insulated Sheet-Metal Casing */
      '  <g id="ah-casing" filter="url(#hpShadow)">',
      /* Steel Base Skid */
      '    <rect x="118" y="352" width="930" height="11" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="1.1"/>',
      '    <rect x="170" y="363" width="24" height="6" rx="1.5" fill="#334155"/>',
      '    <rect x="570" y="363" width="24" height="6" rx="1.5" fill="#334155"/>',
      '    <rect x="970" y="363" width="24" height="6" rx="1.5" fill="#334155"/>',
      /* Roof & Side Depth */
      '    <polygon points="122,126 156,98 1076,98 1044,126" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1.4"/>',
      '    <line x1="158" y1="101" x2="1072" y2="101" stroke="#E2E8F0" stroke-opacity="0.35" stroke-width="1"/>',
      '    <line x1="396" y1="126" x2="430" y2="98" stroke="#94A3B8" stroke-opacity="0.7" stroke-width="1.5"/>',
      '    <line x1="704" y1="126" x2="738" y2="98" stroke="#94A3B8" stroke-opacity="0.7" stroke-width="1.5"/>',
      '    <polygon points="1044,126 1076,98 1076,326 1044,352" fill="url(#hpSideFace)" stroke="#475569" stroke-width="1.4"/>',
      /* Front Chamber + Bolted Flange Dividers */
      '    <rect x="122" y="126" width="922" height="226" rx="3" fill="url(#hpChamber)" stroke="url(#hpMetalFrame)" stroke-width="3.2"/>',
      '    <rect x="392" y="126" width="8" height="226" fill="url(#hpMetalFrame)" stroke="#1E293B" stroke-width="0.9"/>',
      '    <rect x="700" y="126" width="8" height="226" fill="url(#hpMetalFrame)" stroke="#1E293B" stroke-width="0.9"/>',
      /* Inspection Window Glare & Door Handles */
      '    <rect x="132" y="134" width="252" height="210" rx="3" fill="url(#hpGlassGlare)" stroke="#334155" stroke-opacity="0.65" stroke-width="0.9"/>',
      '    <rect x="408" y="134" width="284" height="210" rx="3" fill="url(#hpGlassGlare)" stroke="#334155" stroke-opacity="0.65" stroke-width="0.9"/>',
      '    <rect x="716" y="134" width="318" height="210" rx="3" fill="url(#hpGlassGlare)" stroke="#334155" stroke-opacity="0.65" stroke-width="0.9"/>',
      '    <rect x="376" y="226" width="5" height="22" rx="2" fill="#94A3B8"/>',
      '    <rect x="684" y="226" width="5" height="22" rx="2" fill="#94A3B8"/>',
      '    <rect x="1026" y="226" width="5" height="22" rx="2" fill="#94A3B8"/>',
      /* Roof Labels */
      '    <text x="272" y="116" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">01 · 进风过滤段 FILTER</text>',
      '    <text x="562" y="116" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">02 · 表冷盘管与水阀 COIL</text>',
      '    <text x="886" y="116" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">03 · 变频送风段 SUPPLY FAN</text>',

      /* Left 3D Intake Duct */
      '    <polygon points="20,196 34,186 122,186 122,196" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1"/>',
      '    <rect x="20" y="196" width="102" height="82" rx="2" fill="url(#hpCylDark)" stroke="#64748B" stroke-width="1.5"/>',
      '    <rect x="115" y="190" width="7" height="94" rx="1.5" fill="url(#hpMetalFrame)" stroke="#0F172A" stroke-width="0.9"/>',
      '    <text x="71" y="180" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">回风/进风</text>',
      '    <text data-bind="ah-ret-duct" class="scada-num" x="71" y="298" text-anchor="middle" fill="var(--sc-amber)" font-size="12" font-weight="700">25.4 ℃</text>',
      '    <line data-bind="ah-flow-1" class="scada-flow-line" x1="28" y1="224" x2="110" y2="224" stroke="#38BDF8" stroke-width="2.5" marker-end="url(#hpArrCyan)"/>',
      '    <line data-bind="ah-flow-2" class="scada-flow-line" x1="28" y1="250" x2="110" y2="250" stroke="#38BDF8" stroke-width="2.5" marker-end="url(#hpArrCyan)"/>',

      /* Internal Airflow */
      '    <line data-bind="ah-flow-3" class="scada-flow-line" x1="380" y1="236" x2="462" y2="236" stroke="#38BDF8" stroke-width="2.4" marker-end="url(#hpArrCyan)"/>',
      '    <line data-bind="ah-flow-4" class="scada-flow-line" x1="628" y1="236" x2="796" y2="236" stroke="#38BDF8" stroke-width="2.4" marker-end="url(#hpArrCyan)"/>',

      /* Right 3D Outlet Duct */
      '    <polygon points="1076,196 1090,186 1180,186 1180,196" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1"/>',
      '    <rect x="1076" y="196" width="104" height="82" rx="2" fill="url(#hpCylDark)" stroke="#64748B" stroke-width="1.5"/>',
      '    <rect x="1074" y="190" width="7" height="94" rx="1.5" fill="url(#hpMetalFrame)" stroke="#0F172A" stroke-width="0.9"/>',
      '    <text x="1128" y="180" text-anchor="middle" fill="var(--sc-cyan)" font-size="11.5" font-weight="700">车间送风</text>',
      '    <text data-bind="ah-sup-duct" class="scada-num" x="1128" y="298" text-anchor="middle" fill="var(--sc-cyan)" font-size="12" font-weight="700">22.6 ℃</text>',
      '    <line data-bind="ah-flow-5" class="scada-flow-line" x1="1086" y1="224" x2="1170" y2="224" stroke="#38BDF8" stroke-width="2.5" marker-end="url(#hpArrCyan)"/>',
      '    <line data-bind="ah-flow-6" class="scada-flow-line" x1="1086" y1="250" x2="1170" y2="250" stroke="#38BDF8" stroke-width="2.5" marker-end="url(#hpArrCyan)"/>',
      "  </g>",

      /* Sec 01: 2.5D V-Bank Primary Filter */
      '  <g id="ah-filter">',
      '    <rect x="174" y="148" width="62" height="178" rx="3" fill="#0B1324" stroke="url(#hpMetalFrame)" stroke-width="2.2"/>',
      '    <polygon points="180,156 230,174 180,192" fill="#334155" fill-opacity="0.72"/>',
      '    <polygon points="180,192 230,210 180,228" fill="#334155" fill-opacity="0.72"/>',
      '    <polygon points="180,228 230,246 180,264" fill="#334155" fill-opacity="0.72"/>',
      '    <polygon points="180,264 230,282 180,300" fill="#334155" fill-opacity="0.72"/>',
      '    <path d="M180 156 L230 174 L180 192 L230 210 L180 228 L230 246 L180 264 L230 282 L180 300 L230 318" fill="none" stroke="#7DD3FC" stroke-width="2.1" stroke-linejoin="round"/>',
      '    <rect x="250" y="184" width="128" height="96" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="262" y="205" fill="var(--sc-text-sub)" font-size="11" font-weight="700">初效滤网压差</text>',
      '    <text data-bind="ah-filter-dp" class="scada-num" x="262" y="236" fill="var(--sc-cyan)" font-size="20" font-weight="700">118.0 Pa</text>',
      '    <rect x="262" y="252" width="104" height="8" rx="4" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="ah-filter-bar" x="262" y="252" width="40" height="8" rx="4" fill="var(--sc-cyan)"/>',
      '    <text x="262" y="272" fill="var(--sc-text-dim)" font-size="10">堵塞预警 ≥240 Pa</text>',
      "  </g>",

      /* Sec 02: 2.5D Finned Copper Cooling Coil + 3D Pipe & Valve */
      '  <g id="ah-coil">',
      '    <rect x="466" y="150" width="152" height="156" rx="3" fill="#0B1324" stroke="url(#hpMetalFrame)" stroke-width="2.2"/>',
      /* Vertical Aluminum Fins */
      '    <g stroke="#64748B" stroke-opacity="0.55" stroke-width="1.3">',
      '      <line x1="482" y1="154" x2="482" y2="302"/><line x1="496" y1="154" x2="496" y2="302"/>',
      '      <line x1="510" y1="154" x2="510" y2="302"/><line x1="524" y1="154" x2="524" y2="302"/>',
      '      <line x1="538" y1="154" x2="538" y2="302"/><line x1="552" y1="154" x2="552" y2="302"/>',
      '      <line x1="566" y1="154" x2="566" y2="302"/><line x1="580" y1="154" x2="580" y2="302"/>',
      '      <line x1="594" y1="154" x2="594" y2="302"/><line x1="606" y1="154" x2="606" y2="302"/>',
      "    </g>",
      /* Serpentine 3D Copper Tubes */
      '    <path d="M476 170 H606 C615 170 615 194 606 194 H476 C467 194 467 218 476 218 H606 C615 218 615 242 606 242 H476 C467 242 467 266 476 266 H606 C615 266 615 290 606 290 H476" fill="none" stroke="url(#hpCopperTube)" stroke-width="4.4" stroke-linecap="round"/>',
      /* Drain Pan */
      '    <polygon points="460,306 624,306 616,317 468,317" fill="url(#hpBaseRail)" stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1"/>',
      /* 3D Chilled Water Pipe */
      svgPipe3D("542,316 542,394", "cyan", 9, "ah-water-flow", "hpArrCyan"),
      svgFlange(542, 336, true, 18),
      '    <g class="scada-ctrl-hit" data-role="valve_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="456" y="362" width="172" height="54" rx="7" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      /* 3D Valve Icon inside card */
      '      <rect x="466" y="367" width="18" height="9" rx="2" fill="#0284C7" stroke="#7DD3FC" stroke-width="0.8"/>',
      '      <polygon points="463,379 475,386 463,393" fill="#38BDF8"/><polygon points="487,379 475,386 487,393" fill="#38BDF8"/>',
      '      <text x="494" y="381" fill="var(--sc-text-sub)" font-size="11" font-weight="700">表冷电动水阀</text>',
      '      <text data-bind="ah-valve-fb" class="scada-num" x="616" y="382" text-anchor="end" fill="var(--sc-cyan)" font-size="15" font-weight="700">42.0%</text>',
      '      <rect x="468" y="396" width="148" height="8" rx="4" fill="var(--sc-panel-2)"/>',
      '      <rect data-bind="ah-valve-bar" x="468" y="396" width="62" height="8" rx="4" fill="var(--sc-cyan)"/>',
      "    </g>",
      "  </g>",

      /* Sec 03: 2.5D Volute Supply Fan + Motor + VFD */
      '  <g id="ah-fan">',
      '    <rect data-bind="ah-rem-bg" x="832" y="138" width="88" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="ah-rem-txt" x="876" y="153" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">远程 REMOTE</text>',
      '    <g class="scada-ctrl-hit" data-role="fan_cmd" role="button" tabindex="0" pointer-events="all">',
      /* Pedestal + Side Finned Motor + Volute Discharge */
      '      <rect x="822" y="268" width="108" height="9" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="1"/>',
      '      <rect x="916" y="226" width="32" height="32" rx="4" fill="url(#hpCylSteel)" stroke="#475569" stroke-width="1.1"/>',
      '      <line x1="922" y1="229" x2="922" y2="255" stroke="#1E293B" stroke-width="1.3"/>',
      '      <line x1="928" y1="229" x2="928" y2="255" stroke="#1E293B" stroke-width="1.3"/>',
      '      <line x1="934" y1="229" x2="934" y2="255" stroke="#1E293B" stroke-width="1.3"/>',
      '      <line x1="940" y1="229" x2="940" y2="255" stroke="#1E293B" stroke-width="1.3"/>',
      '      <path d="M876 174 L928 174 L928 202 L906 208 Z" fill="url(#hpCylDark)" stroke="#64748B" stroke-width="1.4"/>',
      '      <circle class="scada-ctrl-box" data-bind="ah-fan-ring" cx="876" cy="224" r="50" fill="url(#hpVolute)" stroke="var(--sc-green)" stroke-width="2.8"/>',
      '      <circle cx="876" cy="224" r="40" fill="#090F1C" stroke="#475569" stroke-width="1.4"/>',
      svgImpeller(876, 224, 36, "ah-fan-impeller", "var(--sc-cyan)"),
      '      <text data-bind="ah-fan-txt" x="876" y="294" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">送风机 · 运行</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" data-role="fan_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="794" y="302" width="164" height="40" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      '      <text x="806" y="318" fill="var(--sc-text-sub)" font-size="10.5" font-weight="600">变频频率 VFD</text>',
      '      <text data-bind="ah-freq-fb" class="scada-num" x="948" y="319" text-anchor="end" fill="var(--sc-cyan)" font-size="14" font-weight="700">38.0 Hz</text>',
      '      <text x="806" y="335" fill="var(--sc-text-dim)" font-size="10">设定 SP</text>',
      '      <text data-bind="ah-freq-sp" class="scada-num" x="948" y="335" text-anchor="end" fill="var(--sc-text-sub)" font-size="11" font-weight="600">38.0 Hz</text>',
      "    </g>",
      "  </g>",

      /* Bottom Row */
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
   * 2. MAU (新风机组) — 2.5D 保温箱体 + 角度联动风阀百叶 + 三级折褶滤网 + 盘管加湿 + 蜗壳风机
   * ====================================================================== */
  function tplMau() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="mau" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="新风机组工艺流程图">',
      svgDefs(),
      svgHeader("A-MAU-201", "洁净新风机组 · 三级过滤与露点温湿度控制"),

      /* 2.5D MAU Casing */
      '  <g id="mau-casing" filter="url(#hpShadow)">',
      '    <rect x="134" y="360" width="926" height="11" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="1"/>',
      '    <polygon points="138,124 170,96 1084,96 1056,124" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1.4"/>',
      '    <line x1="172" y1="99" x2="1080" y2="99" stroke="#E2E8F0" stroke-opacity="0.35" stroke-width="1"/>',
      '    <polygon points="1056,124 1084,96 1084,334 1056,360" fill="url(#hpSideFace)" stroke="#475569" stroke-width="1.4"/>',
      '    <rect x="138" y="124" width="918" height="236" rx="3" fill="url(#hpChamber)" stroke="url(#hpMetalFrame)" stroke-width="3.2"/>',
      /* Section Flange Pillars */
      '    <rect x="276" y="124" width="7" height="236" fill="url(#hpMetalFrame)" stroke="#1E293B" stroke-width="0.8"/>',
      '    <rect x="512" y="124" width="7" height="236" fill="url(#hpMetalFrame)" stroke="#1E293B" stroke-width="0.8"/>',
      '    <rect x="812" y="124" width="7" height="236" fill="url(#hpMetalFrame)" stroke="#1E293B" stroke-width="0.8"/>',
      '    <text x="220" y="114" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">01 · 新风阀 OA</text>',
      '    <text x="410" y="114" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">02 · 三级过滤段 F1/F2/F3</text>',
      '    <text x="678" y="114" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">03 · 预冷 / 再热 / 加湿段</text>',
      '    <text x="948" y="114" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">04 · 变频送风机 FAN</text>',

      /* Outdoor Intake Hood */
      '    <polygon points="16,170 30,158 138,158 138,170" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1"/>',
      '    <rect x="16" y="170" width="122" height="140" rx="4" fill="var(--sc-panel)" stroke="url(#hpMetalFrame)" stroke-width="1.6"/>',
      '    <text x="77" y="192" text-anchor="middle" fill="var(--sc-amber)" font-size="11" font-weight="700">室外新风 OA</text>',
      '    <text data-bind="mau-oa-t" class="scada-num" x="77" y="222" text-anchor="middle" fill="var(--sc-text)" font-size="17" font-weight="700">31.2 ℃</text>',
      '    <text data-bind="mau-oa-rh" class="scada-num" x="77" y="244" text-anchor="middle" fill="var(--sc-cyan)" font-size="14" font-weight="700">68.0 %</text>',
      '    <line data-bind="mau-flow-1" class="scada-flow-line" x1="28" y1="276" x2="132" y2="276" stroke="#FBBF24" stroke-width="2.6" marker-end="url(#hpArrAmber)"/>',

      /* Supply Outlet 3D Duct */
      '    <polygon points="1084,186 1098,176 1184,176 1184,186" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1"/>',
      '    <rect x="1084" y="186" width="100" height="106" rx="2" fill="url(#hpCylDark)" stroke="#64748B" stroke-width="1.5"/>',
      '    <rect x="1082" y="180" width="7" height="118" rx="1.5" fill="url(#hpMetalFrame)" stroke="#0F172A" stroke-width="0.9"/>',
      '    <text x="1134" y="170" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">洁净新风</text>',
      '    <line data-bind="mau-flow-2" class="scada-flow-line" x1="1094" y1="224" x2="1174" y2="224" stroke="#38BDF8" stroke-width="2.5" marker-end="url(#hpArrCyan)"/>',
      '    <line data-bind="mau-flow-3" class="scada-flow-line" x1="1094" y1="256" x2="1174" y2="256" stroke="#38BDF8" stroke-width="2.5" marker-end="url(#hpArrCyan)"/>',
      "  </g>",

      /* Sec 01: 3D Motorized OA Louver Damper (Clickable, Blades Tilt on Open/Close) */
      '  <g class="scada-ctrl-hit" data-role="oa_damper_cmd" role="button" tabindex="0" pointer-events="all">',
      '    <rect class="scada-ctrl-box" x="162" y="158" width="94" height="168" rx="5" fill="#0B1324" stroke="url(#hpMetalFrame)" stroke-width="2"/>',
      '    <rect x="194" y="144" width="30" height="14" rx="3" fill="#0284C7" stroke="#7DD3FC" stroke-width="0.9"/>',
      '    <g data-bind="mau-damper-blades" stroke="var(--sc-green)" stroke-width="4.2" stroke-linecap="round">',
      '      <line data-bind="mau-d-b1" x1="180" y1="186" x2="238" y2="186"/>',
      '      <line data-bind="mau-d-b2" x1="180" y1="214" x2="238" y2="214"/>',
      '      <line data-bind="mau-d-b3" x1="180" y1="242" x2="238" y2="242"/>',
      '      <line data-bind="mau-d-b4" x1="180" y1="270" x2="238" y2="270"/>',
      "    </g>",
      '    <circle cx="209" cy="186" r="2.6" fill="#CBD5E1"/><circle cx="209" cy="214" r="2.6" fill="#CBD5E1"/>',
      '    <circle cx="209" cy="242" r="2.6" fill="#CBD5E1"/><circle cx="209" cy="270" r="2.6" fill="#CBD5E1"/>',
      '    <text data-bind="mau-damper-txt" x="209" y="310" text-anchor="middle" fill="var(--sc-green)" font-size="11.5" font-weight="700">全开 OPEN</text>',
      "  </g>",

      /* Sec 02: 3-Stage 2.5D Pleated Filters */
      '  <g id="mau-filters">',
      '    <rect x="296" y="146" width="62" height="196" rx="4" fill="#0B1324" stroke="url(#hpMetalFrame)" stroke-width="1.8"/>',
      '    <text x="327" y="166" text-anchor="middle" fill="#CBD5E1" font-size="10.5" font-weight="700">F1 初效</text>',
      '    <path d="M308 178 L346 196 L308 214 L346 232 L308 250 L346 266" fill="none" stroke="#38BDF8" stroke-width="2.1" stroke-linejoin="round"/>',
      '    <text data-bind="mau-f1-dp" class="scada-num" x="327" y="298" text-anchor="middle" fill="var(--sc-cyan)" font-size="12.5" font-weight="700">65 Pa</text>',
      '    <rect x="307" y="312" width="40" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-f1-bar" x="307" y="312" width="12" height="6" rx="3" fill="var(--sc-cyan)"/>',

      '    <rect x="368" y="146" width="62" height="196" rx="4" fill="#0B1324" stroke="url(#hpMetalFrame)" stroke-width="1.8"/>',
      '    <text x="399" y="166" text-anchor="middle" fill="#CBD5E1" font-size="10.5" font-weight="700">F2 中效</text>',
      '    <path d="M380 178 L418 190 L380 202 L418 214 L380 226 L418 238 L380 250 L418 262" fill="none" stroke="#4ADE80" stroke-width="2" stroke-linejoin="round"/>',
      '    <text data-bind="mau-f2-dp" class="scada-num" x="399" y="298" text-anchor="middle" fill="var(--sc-green)" font-size="12.5" font-weight="700">132 Pa</text>',
      '    <rect x="379" y="312" width="40" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-f2-bar" x="379" y="312" width="18" height="6" rx="3" fill="var(--sc-green)"/>',

      '    <rect x="440" y="146" width="62" height="196" rx="4" fill="#0B1324" stroke="url(#hpMetalFrame)" stroke-width="1.8"/>',
      '    <text x="471" y="166" text-anchor="middle" fill="#CBD5E1" font-size="10.5" font-weight="700">F3 亚高效</text>',
      '    <path d="M452 178 L490 187 L452 196 L490 205 L452 214 L490 223 L452 232 L490 241 L452 250 L490 259 L452 268" fill="none" stroke="#FBBF24" stroke-width="1.8" stroke-linejoin="round"/>',
      '    <text data-bind="mau-f3-dp" class="scada-num" x="471" y="298" text-anchor="middle" fill="var(--sc-amber)" font-size="12.5" font-weight="700">215 Pa</text>',
      '    <rect x="451" y="312" width="40" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-f3-bar" x="451" y="312" width="24" height="6" rx="3" fill="var(--sc-amber)"/>',
      "  </g>",

      /* Sec 03: 2.5D Precool / Reheat Finned Coils + Steam Humidifier Lance */
      '  <g id="mau-coils">',
      '    <rect x="532" y="146" width="84" height="158" rx="4" fill="#0B1324" stroke="url(#hpMetalFrame)" stroke-width="1.8"/>',
      '    <text x="574" y="166" text-anchor="middle" fill="#38BDF8" font-size="11" font-weight="700">预冷盘管</text>',
      '    <path d="M546 184 H602 C608 184 608 202 602 202 H546 C540 202 540 220 546 220 H602 C608 220 608 238 602 238 H546" fill="none" stroke="url(#hpCylBlue)" stroke-width="4" stroke-linecap="round"/>',
      '    <text data-bind="mau-precool-fb" class="scada-num" x="574" y="276" text-anchor="middle" fill="var(--sc-cyan)" font-size="13.5" font-weight="700">58.0%</text>',
      '    <rect x="544" y="286" width="60" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-precool-bar" x="544" y="286" width="35" height="6" rx="3" fill="var(--sc-cyan)"/>',

      '    <rect x="626" y="146" width="84" height="158" rx="4" fill="#0B1324" stroke="url(#hpMetalFrame)" stroke-width="1.8"/>',
      '    <text x="668" y="166" text-anchor="middle" fill="#FBBF24" font-size="11" font-weight="700">再热盘管</text>',
      '    <path d="M640 184 H696 C702 184 702 202 696 202 H640 C634 202 634 220 640 220 H696 C702 220 702 238 696 238 H640" fill="none" stroke="url(#hpCopperTube)" stroke-width="4" stroke-linecap="round"/>',
      '    <text data-bind="mau-reheat-fb" class="scada-num" x="668" y="276" text-anchor="middle" fill="var(--sc-amber)" font-size="13.5" font-weight="700">22.0%</text>',
      '    <rect x="638" y="286" width="60" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-reheat-bar" x="638" y="286" width="14" height="6" rx="3" fill="var(--sc-amber)"/>',

      '    <rect x="720" y="146" width="82" height="158" rx="4" fill="#0B1324" stroke="url(#hpMetalFrame)" stroke-width="1.8"/>',
      '    <text x="761" y="166" text-anchor="middle" fill="#4ADE80" font-size="11" font-weight="700">蒸汽加湿</text>',
      /* Stainless Steam Dispersion Lance */
      '    <rect x="757" y="178" width="8" height="74" rx="3" fill="url(#hpCylSteelV)" stroke="#475569" stroke-width="0.9"/>',
      '    <line data-bind="mau-hum-spray" class="scada-flow-line" x1="766" y1="186" x2="794" y2="246" stroke="#86EFAC" stroke-width="3.2"/>',
      '    <text data-bind="mau-hum-fb" class="scada-num" x="761" y="276" text-anchor="middle" fill="var(--sc-green)" font-size="13.5" font-weight="700">15.0%</text>',
      '    <rect x="733" y="286" width="56" height="6" rx="3" fill="var(--sc-panel-2)"/>',
      '    <rect data-bind="mau-hum-bar" x="733" y="286" width="10" height="6" rx="3" fill="var(--sc-green)"/>',

      /* Dew Point Pill */
      '    <rect x="556" y="316" width="220" height="32" rx="16" fill="var(--sc-panel-2)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text x="666" y="336" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">表冷露点温度 <tspan data-bind="mau-dew-pill" class="scada-num" fill="var(--sc-cyan)">13.2 ℃</tspan></text>',
      "  </g>",

      /* Sec 04: 2.5D Volute Supply Fan */
      '  <g id="mau-fan">',
      '    <rect data-bind="mau-rem-bg" x="892" y="134" width="88" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="mau-rem-txt" x="936" y="149" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">远程 REMOTE</text>',
      '    <g class="scada-ctrl-hit" data-role="fan_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <rect x="884" y="264" width="104" height="8" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="1"/>',
      '      <rect x="974" y="224" width="30" height="30" rx="4" fill="url(#hpCylSteel)" stroke="#475569" stroke-width="1"/>',
      '      <path d="M936 174 L986 174 L986 200 L964 206 Z" fill="url(#hpCylDark)" stroke="#64748B" stroke-width="1.3"/>',
      '      <circle class="scada-ctrl-box" data-bind="mau-fan-ring" cx="936" cy="222" r="48" fill="url(#hpVolute)" stroke="var(--sc-green)" stroke-width="2.8"/>',
      '      <circle cx="936" cy="222" r="38" fill="#090F1C" stroke="#475569" stroke-width="1.3"/>',
      svgImpeller(936, 222, 34, "mau-fan-impeller", "var(--sc-cyan)"),
      '      <text data-bind="mau-fan-txt" x="936" y="290" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">送风机 · 运行</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" data-role="fan_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="854" y="302" width="164" height="44" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      '      <text x="866" y="319" fill="var(--sc-text-sub)" font-size="10.5" font-weight="600">变频器 VFD</text>',
      '      <text data-bind="mau-freq-fb" class="scada-num" x="1008" y="320" text-anchor="end" fill="var(--sc-cyan)" font-size="14" font-weight="700">44.0 Hz</text>',
      '      <text x="866" y="338" fill="var(--sc-text-dim)" font-size="10">频率设定 SP</text>',
      '      <text data-bind="mau-freq-sp" class="scada-num" x="1008" y="338" text-anchor="end" fill="var(--sc-text-sub)" font-size="11" font-weight="600">44.0 Hz</text>',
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
    var bladeYs = [186, 214, 242, 270];
    var ang = oaOpen ? 0 : 72;
    for (var bi = 0; bi < bladeYs.length; bi++) {
      setAttr(svg, "mau-d-b" + (bi + 1), "transform", "rotate(" + ang + " 209 " + bladeYs[bi] + ")");
    }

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
   * 3. EXHAUST_SCRUBBER (排风机与废气洗涤塔) — 立体玻璃钢立式洗涤塔 + 填料视窗 + 循环泵 + 加药箱 + 蜗壳排风机
   * ====================================================================== */
  function tplExhaustScrubber() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="exhaust_scrubber" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="排风机与废气洗涤塔工艺流程图">',
      svgDefs(),
      svgHeader("A-EXH-01", "工艺排风机与湿式废气洗涤塔 · 负压与喷淋联控"),

      /* Left 3D Exhaust Collector Duct + Static Pressure */
      '  <g id="exh-duct">',
      '    <polygon points="20,218 32,208 274,208 274,218" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1"/>',
      '    <rect x="20" y="218" width="254" height="68" rx="2" fill="url(#hpCylDark)" stroke="#64748B" stroke-width="1.6"/>',
      '    <rect x="266" y="212" width="8" height="80" rx="1.5" fill="url(#hpMetalFrame)" stroke="#0F172A" stroke-width="0.9"/>',
      '    <text x="138" y="200" text-anchor="middle" fill="var(--sc-amber)" font-size="11.5" font-weight="700">工艺废气收集总管 EXHAUST</text>',
      '    <line data-bind="exh-flow-in" class="scada-flow-line" x1="30" y1="252" x2="256" y2="252" stroke="#FBBF24" stroke-width="3" marker-end="url(#hpArrAmber)"/>',
      '    <g class="scada-ctrl-hit" data-role="duct_press_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="40" y="96" width="192" height="82" rx="7" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.4"/>',
      '      <text x="54" y="118" fill="var(--sc-text-sub)" font-size="11" font-weight="700">风管负压 STATIC PRESS</text>',
      '      <text data-bind="exh-duct-p" class="scada-num" x="54" y="148" fill="var(--sc-cyan)" font-size="22" font-weight="700">-185.0 Pa</text>',
      '      <text x="54" y="168" fill="var(--sc-text-dim)" font-size="10.5">设定 SP <tspan data-bind="exh-duct-psp" fill="var(--sc-text-sub)">-180.0 Pa</tspan></text>',
      "    </g>",
      "  </g>",

      /* Center: 2.5D Vertical Cylindrical FRP Wet Scrubber Tower */
      '  <g id="exh-tower" filter="url(#hpShadow)">',
      /* Tower Skirt & Base */
      '    <rect x="268" y="388" width="244" height="12" rx="3" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="1.1"/>',
      /* Cylindrical FRP Shell with Top & Bottom Elliptical Domes */
      '    <ellipse cx="390" cy="382" rx="116" ry="18" fill="#0B1D29" stroke="#38BDF8" stroke-opacity="0.45" stroke-width="1.4"/>',
      '    <rect x="274" y="106" width="232" height="276" fill="url(#hpCylFrpV)" stroke="#64748B" stroke-width="1.8"/>',
      '    <ellipse cx="390" cy="106" rx="116" ry="20" fill="url(#hpCylFrpV)" stroke="#94A3B8" stroke-width="1.6"/>',
      /* Reinforcement Flange Rings */
      '    <rect x="270" y="182" width="240" height="7" rx="2" fill="url(#hpMetalFrame)" stroke="#0F172A" stroke-width="0.9"/>',
      '    <rect x="270" y="280" width="240" height="7" rx="2" fill="url(#hpMetalFrame)" stroke="#0F172A" stroke-width="0.9"/>',
      '    <text x="390" y="100" text-anchor="middle" fill="#E2E8F0" font-size="10.5" font-weight="700">湿式洗涤塔 SCRUBBER</text>',

      /* Upper Spray Header & Animated Spray Curtain */
      '    <rect x="288" y="128" width="204" height="50" rx="5" fill="#081421" stroke="#475569" stroke-width="1.2"/>',
      '    <line x1="298" y1="138" x2="482" y2="138" stroke="#38BDF8" stroke-width="4.2" stroke-linecap="round"/>',
      '    <line data-bind="exh-spray-1" class="scada-flow-line" x1="322" y1="142" x2="322" y2="176" stroke="#7DD3FC" stroke-width="2.6"/>',
      '    <line data-bind="exh-spray-2" class="scada-flow-line" x1="366" y1="142" x2="366" y2="176" stroke="#7DD3FC" stroke-width="2.6"/>',
      '    <line data-bind="exh-spray-3" class="scada-flow-line" x1="412" y1="142" x2="412" y2="176" stroke="#7DD3FC" stroke-width="2.6"/>',
      '    <line data-bind="exh-spray-4" class="scada-flow-line" x1="456" y1="142" x2="456" y2="176" stroke="#7DD3FC" stroke-width="2.6"/>',

      /* Dual-Stage Packing Media Sight Window */
      '    <rect x="288" y="196" width="204" height="76" rx="5" fill="#0A1726" stroke="#64748B" stroke-width="1.4"/>',
      '    <path d="M294 202 L326 266 M322 202 L354 266 M350 202 L382 266 M378 202 L410 266 M406 202 L438 266 M434 202 L466 266 M462 202 L488 254 M326 202 L294 266 M354 202 L322 266 M382 202 L350 266 M410 202 L378 266 M438 202 L406 266 M466 202 L434 266" stroke="#64748B" stroke-width="1.2" opacity="0.65"/>',
      '    <rect x="288" y="196" width="204" height="76" rx="5" fill="url(#hpGlassGlare)"/>',
      '    <rect x="332" y="222" width="116" height="24" rx="12" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.1"/>',
      '    <text x="390" y="238" text-anchor="middle" fill="var(--sc-text)" font-size="11" font-weight="700">塔压差 <tspan data-bind="exh-tower-dp" fill="var(--sc-cyan)">320 Pa</tspan></text>',

      /* Sump Sight Window + Dynamic Liquid Level + Wave + Scale */
      '    <rect x="286" y="294" width="208" height="90" rx="6" fill="#07111E" stroke="#64748B" stroke-width="1.4"/>',
      '    <rect data-bind="exh-sump-rect" x="288" y="320" width="204" height="62" rx="4" fill="url(#hpWaterFill)"/>',
      '    <path data-bind="exh-sump-wave" d="M 288 320 Q 313 316, 339 320 T 390 320 T 441 320 T 492 320" fill="none" stroke="#BAE6FD" stroke-width="2" stroke-opacity="0.85"/>',
      '    <g stroke="#94A3B8" stroke-width="1" opacity="0.75">',
      '      <line x1="292" y1="310" x2="300" y2="310"/><line x1="292" y1="328" x2="302" y2="328"/>',
      '      <line x1="292" y1="346" x2="300" y2="346"/><line x1="292" y1="364" x2="302" y2="364"/>',
      "    </g>",
      '    <rect x="286" y="294" width="208" height="90" rx="6" fill="url(#hpGlassGlare)"/>',
      '    <text x="390" y="346" text-anchor="middle" fill="#FFFFFF" font-size="12" font-weight="700">循环液位 <tspan data-bind="exh-sump-lvl">72.0%</tspan></text>',
      '    <text x="390" y="368" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="600">pH <tspan data-bind="exh-ph-in">7.40</tspan></text>',
      "  </g>",

      /* 3D Circulation Pipe Loop + Volute Pump + Dosing Tank */
      '  <g id="exh-circ-pump">',
      svgPipe3D("506,352 612,352 612,138 506,138", "cyan", 8, "exh-circ-pipe", "hpArrCyan"),
      svgFlange(544, 352, false, 16),
      svgFlange(544, 138, false, 16),
      '    <g class="scada-ctrl-hit" data-role="circ_pump_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <rect x="578" y="302" width="68" height="7" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="0.9"/>',
      '      <circle class="scada-ctrl-box" data-bind="exh-pump-ring" cx="612" cy="272" r="34" fill="url(#hpVolute)" stroke="var(--sc-green)" stroke-width="2.5"/>',
      '      <circle cx="612" cy="272" r="26" fill="#090F1C" stroke="#475569" stroke-width="1.2"/>',
      svgImpeller(612, 272, 23, "exh-pump-impeller", "var(--sc-green)"),
      '      <text data-bind="exh-pump-txt" x="612" y="324" text-anchor="middle" fill="var(--sc-green)" font-size="11.5" font-weight="700">喷淋循环泵 · 运行</text>',
      "    </g>",
      /* Compact Chemical Dosing Tank */
      '    <g class="scada-ctrl-hit" data-role="dosing_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="546" y="366" width="66" height="44" rx="5" fill="url(#hpCylSteel)" stroke="#FBBF24" stroke-width="1.2"/>',
      '      <rect x="552" y="384" width="54" height="20" rx="3" fill="#F59E0B" fill-opacity="0.55"/>',
      '      <text x="579" y="381" text-anchor="middle" fill="#F8FAFC" font-size="9.5" font-weight="700">NaOH加药</text>',
      "    </g>",
      "  </g>",

      /* Top 3D Outlet Pipe + FRP Volute Exhaust Fan + Clean Discharge Stack */
      '  <g id="exh-fan">',
      svgPipe3D("390,86 390,72 824,72 824,184", "green", 9, "exh-flow-out1", "hpArrGreen"),
      '    <rect data-bind="exh-rem-bg" x="780" y="102" width="88" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="exh-rem-txt" x="824" y="117" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">远程 REMOTE</text>',
      '    <g class="scada-ctrl-hit" data-role="fan_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <rect x="772" y="280" width="104" height="9" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="1"/>',
      '      <rect x="862" y="240" width="30" height="30" rx="4" fill="url(#hpCylSteel)" stroke="#475569" stroke-width="1"/>',
      '      <path d="M824 186 L878 186 L878 214 L854 220 Z" fill="url(#hpCylFrpV)" stroke="#64748B" stroke-width="1.4"/>',
      '      <circle class="scada-ctrl-box" data-bind="exh-fan-ring" cx="824" cy="236" r="50" fill="url(#hpVolute)" stroke="var(--sc-green)" stroke-width="2.8"/>',
      '      <circle cx="824" cy="236" r="40" fill="#090F1C" stroke="#475569" stroke-width="1.3"/>',
      svgImpeller(824, 236, 36, "exh-fan-impeller", "var(--sc-cyan)"),
      '      <text data-bind="exh-fan-txt" x="824" y="306" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">变频排风机 · 运行</text>',
      "    </g>",
      '    <g class="scada-ctrl-hit" data-role="fan_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="742" y="316" width="164" height="44" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      '      <text x="754" y="333" fill="var(--sc-text-sub)" font-size="10.5" font-weight="600">排风变频 VFD</text>',
      '      <text data-bind="exh-freq-fb" class="scada-num" x="896" y="334" text-anchor="end" fill="var(--sc-cyan)" font-size="14" font-weight="700">41.0 Hz</text>',
      '      <text x="754" y="352" fill="var(--sc-text-dim)" font-size="10">频率设定 SP</text>',
      '      <text data-bind="exh-freq-sp" class="scada-num" x="896" y="352" text-anchor="end" fill="var(--sc-text-sub)" font-size="11" font-weight="600">41.0 Hz</text>',
      "    </g>",

      /* Clean Discharge Pipe + Stack Monitor */
      svgPipe3D("876,236 972,236", "green", 9, "exh-flow-out2", "hpArrGreen"),
      '    <rect x="976" y="128" width="196" height="230" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.3"/>',
      '    <text x="1074" y="154" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">达标排放监测 STACK</text>',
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
    var lh = (lvl / 100) * 84;
    var ly = 382 - lh;
    setAttr(svg, "exh-sump-rect", "y", ly.toFixed(1));
    setAttr(svg, "exh-sump-rect", "height", lh.toFixed(1));
    setAttr(svg, "exh-sump-wave", "d", buildWavePath(288, ly, 204, 3));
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
   * 4. CHILLER (冰机 / 离心式冷水机组) — 照片级 3D 工业数字孪生 + 发光流光管路 + 玻璃态 HUD 浮标
   * ====================================================================== */
  function tplChiller() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="chiller" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="冷水机组工艺流程图">',
      svgDefs(),
      svgHeader("A-CH-101", "离心式冷水机组 · 3D 工业数字孪生 · 蒸发器 / 压缩机 / 冷凝器联控"),

      /* ---- Central 3D Digital Twin Stage (x=16, y=64, w=1168, h=364, seamless #0B1220) ---- */
      '  <g id="ch-stage-3d">',
      '    <rect x="16" y="64" width="1168" height="364" rx="10" fill="#0B1220" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <g clip-path="url(#hpChStageClip)">',
      /* Subtle Digital Twin Floor Horizon & Tech Grid */
      '      <g stroke="#38BDF8" stroke-opacity="0.06" stroke-width="1">',
      '        <line x1="16" y1="388" x2="1184" y2="388"/><line x1="16" y1="408" x2="1184" y2="408"/>',
      '        <line x1="280" y1="64" x2="280" y2="428"/><line x1="920" y1="64" x2="920" y2="428"/>',
      "      </g>",
      /* Photorealistic 3D Chiller Render Centered */
      '      <image href="/scada/assets/chiller_3d.jpg" x="235" y="64" width="730" height="360" preserveAspectRatio="xMidYMid meet"/>',
      /* Seamless Soft Edge Feathering Masks (4-edge linear fades + radial vignette) */
      '      <rect x="235" y="64" width="96" height="364" fill="url(#hpFadeL)"/>',
      '      <rect x="869" y="64" width="96" height="364" fill="url(#hpFadeR)"/>',
      '      <rect x="235" y="64" width="730" height="44" fill="url(#hpFadeT)"/>',
      '      <rect x="235" y="380" width="730" height="48" fill="url(#hpFadeB)"/>',
      '      <rect x="235" y="64" width="730" height="364" fill="url(#hpStageVignette)"/>',
      "    </g>",

      /* Internal Subtle Refrigerant Flow Streamlines on 3D Render */
      '    <g id="ch-ref-pipes" opacity="0.72">',
      '      <polyline data-bind="ch-ref-1" class="scada-flow-line" points="424,256 424,186 492,186" fill="none" stroke="#38BDF8" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" marker-end="url(#hpArrCyan)"/>',
      '      <polyline data-bind="ch-ref-2" class="scada-flow-line" points="698,186 766,186 766,256" fill="none" stroke="#FBBF24" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" marker-end="url(#hpArrAmber)"/>',
      '      <polyline data-bind="ch-ref-3" class="scada-flow-line" points="724,336 476,336" fill="none" stroke="#7DD3FC" stroke-width="2" stroke-linecap="round" marker-end="url(#hpArrCyan)"/>',
      "    </g>",

      /* Left Flange: Glowing Cyan 3D Animated Chilled Water Flow Arrows (x≈285, y=268 / 318) */
      '    <g id="ch-chw-flows" filter="url(#hpHudGlowCyan)">',
      '      <line x1="322" y1="268" x2="262" y2="268" stroke="#0284C7" stroke-opacity="0.45" stroke-width="8" stroke-linecap="round"/>',
      '      <polyline data-bind="ch-chw-sup-flow" class="scada-flow-line" points="322,268 262,268" fill="none" stroke="#38BDF8" stroke-width="3.2" stroke-linecap="round" marker-end="url(#hpArrCyan)"/>',
      '      <line x1="262" y1="318" x2="322" y2="318" stroke="#0284C7" stroke-opacity="0.45" stroke-width="8" stroke-linecap="round"/>',
      '      <polyline data-bind="ch-chw-ret-flow" class="scada-flow-line" points="262,318 322,318" fill="none" stroke="#7DD3FC" stroke-width="3.0" stroke-linecap="round" marker-end="url(#hpArrCyan)"/>',
      "    </g>",
      '    <text x="292" y="256" text-anchor="middle" fill="#7DD3FC" font-size="10.5" font-weight="700">冷冻出水</text>',
      '    <text x="292" y="338" text-anchor="middle" fill="#94A3B8" font-size="10.5" font-weight="700">冷冻回水</text>',

      /* Right Flange: Glowing Amber 3D Animated Cooling Water Flow Arrows (x≈900, y=268 / 318) */
      '    <g id="ch-cw-flows" filter="url(#hpHudGlowAmber)">',
      '      <line x1="876" y1="268" x2="936" y2="268" stroke="#D97706" stroke-opacity="0.45" stroke-width="8" stroke-linecap="round"/>',
      '      <polyline data-bind="ch-cw-ret-flow" class="scada-flow-line" points="876,268 936,268" fill="none" stroke="#FBBF24" stroke-width="3.2" stroke-linecap="round" marker-end="url(#hpArrAmber)"/>',
      '      <line x1="936" y1="318" x2="876" y2="318" stroke="#B45309" stroke-opacity="0.42" stroke-width="8" stroke-linecap="round"/>',
      '      <polyline data-bind="ch-cw-sup-flow" class="scada-flow-line" points="936,318 876,318" fill="none" stroke="#F59E0B" stroke-width="3.0" stroke-linecap="round" marker-end="url(#hpArrAmber)"/>',
      "    </g>",
      '    <text x="906" y="256" text-anchor="middle" fill="#FDE68A" font-size="10.5" font-weight="700">冷却出水</text>',
      '    <text x="906" y="338" text-anchor="middle" fill="#FDBA74" font-size="10.5" font-weight="700">冷却进水</text>',

      /* ---- Callout Leader Lines & Glowing Anchors (45° clean orthogonal elbows) ---- */
      /* 1. Top-Left Anchor -> Centrifugal Compressor & Motor */
      '    <g id="ch-callout-comp">',
      '      <polyline points="494,154 446,106 252,106" fill="none" stroke="#38BDF8" stroke-opacity="0.78" stroke-width="1.6" stroke-linejoin="round"/>',
      '      <circle cx="494" cy="154" r="9" fill="#38BDF8" fill-opacity="0.22" filter="url(#hpHudGlowCyan)"/>',
      '      <circle cx="494" cy="154" r="4.2" fill="#38BDF8" stroke="#E0F2FE" stroke-width="1.2"/>',
      "    </g>",
      /* 2. Bottom-Left Anchor -> Blue Steel Evaporator */
      '    <g id="ch-callout-evap">',
      '      <polyline points="376,354 328,402 252,402" fill="none" stroke="#38BDF8" stroke-opacity="0.78" stroke-width="1.6" stroke-linejoin="round"/>',
      '      <circle cx="376" cy="354" r="9" fill="#38BDF8" fill-opacity="0.22" filter="url(#hpHudGlowCyan)"/>',
      '      <circle cx="376" cy="354" r="4.2" fill="#38BDF8" stroke="#E0F2FE" stroke-width="1.2"/>',
      "    </g>",
      /* 3. Top-Right Anchor -> VFD & Control Cabinet */
      '    <g id="ch-callout-vfd">',
      '      <polyline points="722,154 770,106 948,106" fill="none" stroke="#38BDF8" stroke-opacity="0.78" stroke-width="1.6" stroke-linejoin="round"/>',
      '      <circle cx="722" cy="154" r="9" fill="#38BDF8" fill-opacity="0.22" filter="url(#hpHudGlowCyan)"/>',
      '      <circle cx="722" cy="154" r="4.2" fill="#38BDF8" stroke="#E0F2FE" stroke-width="1.2"/>',
      "    </g>",
      /* 4. Bottom-Right Anchor -> Silver-Copper Condenser */
      '    <g id="ch-callout-cond">',
      '      <polyline points="824,354 872,402 948,402" fill="none" stroke="#FBBF24" stroke-opacity="0.82" stroke-width="1.6" stroke-linejoin="round"/>',
      '      <circle cx="824" cy="354" r="9" fill="#FBBF24" fill-opacity="0.22" filter="url(#hpHudGlowAmber)"/>',
      '      <circle cx="824" cy="354" r="4.2" fill="#FBBF24" stroke="#FEF3C7" stroke-width="1.2"/>',
      "    </g>",

      /* ---- HUD 1 (Top-Left): Centrifugal Compressor & Motor (Clickable: start_stop_cmd) ---- */
      '    <g id="ch-compressor" class="scada-ctrl-hit" data-role="start_stop_cmd" role="button" tabindex="0" pointer-events="all" filter="url(#hpShadow)">',
      '      <rect class="scada-ctrl-box" data-bind="ch-comp-box" x="28" y="76" width="224" height="134" rx="9" fill="url(#hpHudGlass)" stroke="var(--sc-green)" stroke-width="1.6"/>',
      '      <rect x="28" y="76" width="224" height="28" rx="9" fill="rgba(56, 189, 248, 0.08)"/>',
      '      <circle data-bind="ch-comp-ring" cx="44" cy="90" r="4.8" fill="none" stroke="var(--sc-green)" stroke-width="2.4"/>',
      '      <text x="56" y="94" fill="#E2E8F0" font-size="11.5" font-weight="700">离心压缩机 · 运行态</text>',
      '      <text x="242" y="94" text-anchor="end" fill="#38BDF8" font-size="10" font-weight="600">⚙ 启停</text>',
      '      <line x1="38" y1="104" x2="242" y2="104" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '      <text x="40" y="124" fill="#94A3B8" font-size="11">负载率 LOAD</text>',
      '      <text data-bind="ch-load-pct" class="scada-num" x="240" y="125" text-anchor="end" fill="#38BDF8" font-size="16" font-weight="700">68.0%</text>',
      '      <rect x="40" y="133" width="200" height="7" rx="3.5" fill="#1E293B"/>',
      '      <rect data-bind="ch-load-bar" x="40" y="133" width="136" height="7" rx="3.5" fill="#38BDF8"/>',
      '      <text x="40" y="164" fill="#94A3B8" font-size="11">实时功率</text>',
      '      <text data-bind="ch-pwr-in" class="scada-num" x="240" y="164" text-anchor="end" fill="#F8FAFC" font-size="13.5" font-weight="700">185.0 kW</text>',
      '      <text x="40" y="190" fill="#94A3B8" font-size="11">综合 COP</text>',
      '      <text data-bind="ch-cop-in" class="scada-num" x="240" y="190" text-anchor="end" fill="#4ADE80" font-size="14" font-weight="700">5.40</text>',
      "    </g>",

      /* ---- HUD 2 (Bottom-Left): Evaporator · Chilled Water Side ---- */
      '    <g id="ch-evap" filter="url(#hpShadow)">',
      '      <rect x="28" y="224" width="224" height="192" rx="9" fill="url(#hpHudGlass)" stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1.4"/>',
      '      <rect x="28" y="224" width="224" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '      <circle cx="44" cy="238" r="4.5" fill="#38BDF8"/>',
      '      <text x="56" y="242" fill="#BAE6FD" font-size="11.5" font-weight="700">蒸发器 · 冷冻水侧</text>',
      '      <line x1="38" y1="252" x2="242" y2="252" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '      <text x="40" y="276" fill="#94A3B8" font-size="11">冷冻出水</text>',
      '      <text data-bind="ch-chw-st" class="scada-num" x="240" y="277" text-anchor="end" fill="#38BDF8" font-size="15.5" font-weight="700">7.2 ℃</text>',
      '      <text x="40" y="308" fill="#94A3B8" font-size="11">冷冻回水</text>',
      '      <text data-bind="ch-chw-rt" class="scada-num" x="240" y="309" text-anchor="end" fill="#E2E8F0" font-size="14.5" font-weight="700">12.1 ℃</text>',
      '      <text x="40" y="340" fill="#94A3B8" font-size="11">蒸发压力</text>',
      '      <text data-bind="ch-evap-p" class="scada-num" x="240" y="341" text-anchor="end" fill="#F8FAFC" font-size="14" font-weight="700">0.36 MPa</text>',
      '      <line x1="38" y1="358" x2="242" y2="358" stroke="#334155" stroke-width="1"/>',
      '      <circle data-bind="ch-chw-sw-dot" cx="46" cy="384" r="5" fill="var(--sc-green)"/>',
      '      <text data-bind="ch-chw-sw-txt" x="58" y="388" fill="var(--sc-green)" font-size="11.5" font-weight="700">冷冻水流开关: 正常</text>',
      "    </g>",

      /* ---- HUD 3 (Top-Right): Control Cabinet & VFD (Clickable: group_mode / demand_limit_sp) ---- */
      '    <g id="ch-vfd-hud" filter="url(#hpShadow)">',
      '      <rect x="948" y="76" width="224" height="134" rx="9" fill="url(#hpHudGlass)" stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1.4"/>',
      '      <rect x="948" y="76" width="224" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '      <text x="962" y="94" fill="#E2E8F0" font-size="11.5" font-weight="700">电控与变频 · VFD</text>',
      '      <rect data-bind="ch-rem-bg" x="1084" y="80" width="80" height="20" rx="10" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.1"/>',
      '      <text data-bind="ch-rem-txt" x="1124" y="94" text-anchor="middle" fill="var(--sc-cyan)" font-size="10" font-weight="700">远程 REMOTE</text>',
      '      <line x1="958" y1="104" x2="1162" y2="104" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      /* Clickable Row: Group Mode */
      '      <g class="scada-ctrl-hit" data-role="group_mode" role="button" tabindex="0" pointer-events="all">',
      '        <rect class="scada-ctrl-box" x="958" y="114" width="204" height="38" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1.1"/>',
      '        <text x="968" y="137" fill="#94A3B8" font-size="11">群控模式</text>',
      '        <text data-bind="ch-hud-grp" x="1152" y="137" text-anchor="end" fill="var(--sc-cyan)" font-size="12.5" font-weight="700">群控联锁 ⚙</text>',
      "      </g>",
      /* Clickable Row: Demand Limit SP */
      '      <g class="scada-ctrl-hit" data-role="demand_limit_sp" role="button" tabindex="0" pointer-events="all">',
      '        <rect class="scada-ctrl-box" x="958" y="160" width="204" height="38" rx="6" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1.1"/>',
      '        <text x="968" y="183" fill="#94A3B8" font-size="11">需量限幅</text>',
      '        <text data-bind="ch-hud-dlim" class="scada-num" x="1152" y="183" text-anchor="end" fill="var(--sc-amber)" font-size="13.5" font-weight="700">85.0 %</text>',
      "      </g>",
      "    </g>",

      /* ---- HUD 4 (Bottom-Right): Condenser · Cooling Water Side ---- */
      '    <g id="ch-cond" filter="url(#hpShadow)">',
      '      <rect x="948" y="224" width="224" height="192" rx="9" fill="url(#hpHudGlass)" stroke="#F59E0B" stroke-opacity="0.58" stroke-width="1.4"/>',
      '      <rect x="948" y="224" width="224" height="28" rx="9" fill="rgba(245, 158, 11, 0.11)"/>',
      '      <circle cx="964" cy="238" r="4.5" fill="#FBBF24"/>',
      '      <text x="976" y="242" fill="#FEF3C7" font-size="11.5" font-weight="700">冷凝器 · 冷却水侧</text>',
      '      <line x1="958" y1="252" x2="1162" y2="252" stroke="#F59E0B" stroke-opacity="0.25" stroke-width="1"/>',
      '      <text x="960" y="276" fill="#94A3B8" font-size="11">冷却出水</text>',
      '      <text data-bind="ch-cw-rt" class="scada-num" x="1160" y="277" text-anchor="end" fill="#FBBF24" font-size="15.5" font-weight="700">35.2 ℃</text>',
      '      <text x="960" y="308" fill="#94A3B8" font-size="11">冷却进水</text>',
      '      <text data-bind="ch-cw-st" class="scada-num" x="1160" y="309" text-anchor="end" fill="#E2E8F0" font-size="14.5" font-weight="700">30.5 ℃</text>',
      '      <text x="960" y="340" fill="#94A3B8" font-size="11">冷凝压力</text>',
      '      <text data-bind="ch-cond-p" class="scada-num" x="1160" y="341" text-anchor="end" fill="#F8FAFC" font-size="14" font-weight="700">0.92 MPa</text>',
      '      <line x1="958" y1="358" x2="1162" y2="358" stroke="#334155" stroke-width="1"/>',
      '      <circle data-bind="ch-cw-sw-dot" cx="966" cy="384" r="5" fill="var(--sc-green)"/>',
      '      <text data-bind="ch-cw-sw-txt" x="978" y="388" fill="var(--sc-green)" font-size="11.5" font-weight="700">冷却水流开关: 正常</text>',
      "    </g>",
      "  </g>",

      /* Bottom Row */
      '  <g id="ch-bottom">',
      '    <rect x="16" y="438" width="268" height="110" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="30" y="460" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">主机实时功率 POWER</text>',
      '    <text data-bind="ch-pwr-big" class="scada-num" x="30" y="494" fill="var(--sc-cyan)" font-size="25" font-weight="700">185.0 kW</text>',
      '    <path data-bind="ch-sp-pwr-area" d="" fill="url(#hpSparkCyan)"/>',
      '    <path data-bind="ch-sp-pwr-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="2"/>',

      '    <rect x="296" y="438" width="248" height="110" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="310" y="460" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">综合能效比 COP</text>',
      '    <text data-bind="ch-cop-big" class="scada-num" x="310" y="494" fill="var(--sc-green)" font-size="25" font-weight="700">5.40</text>',
      '    <path data-bind="ch-sp-cop-area" d="" fill="url(#hpSparkGreen)"/>',
      '    <path data-bind="ch-sp-cop-line" d="" fill="none" stroke="var(--sc-green)" stroke-width="2"/>',

      svgCtrlCard({ x: 556, y: 438, w: 148, h: 110, role: "start_stop_cmd", title: "主机启停 CMD", valBind: "ch-card-run", valText: "运行中", valColor: "var(--sc-green)", fontSize: 18, pillText: "⚙ 启停控制" }),
      svgCtrlCard({ x: 716, y: 438, w: 148, h: 110, role: "chw_temp_sp", title: "冷冻出水 SP", valBind: "ch-card-tsp", valText: "7.0 ℃", pillText: "⚙ 设置温度" }),
      svgCtrlCard({ x: 876, y: 438, w: 148, h: 110, role: "demand_limit_sp", title: "需量限载 SP", valBind: "ch-card-dlim", valText: "85.0 %", valColor: "var(--sc-amber)", pillText: "⚙ 设置限载" }),
      svgCtrlCard({ x: 1036, y: 438, w: 148, h: 110, role: "group_mode", title: "群控模式 MODE", valBind: "ch-card-grp", bgBind: "ch-card-grp-bg", valText: "群控联锁", fontSize: 18, pillText: "⚙ 切换模式" }),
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
    setAttr(svg, "ch-load-bar", "width", ((Math.min(load, 100) / 100) * 200).toFixed(1));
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
    setText(svg, "ch-hud-dlim", fmtVal(pts.demand_limit_sp, "--") + " %");
    setText(svg, "ch-card-grp", grp ? "群控联锁" : "单机独立");
    setAttr(svg, "ch-card-grp", "fill", grp ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "ch-card-grp-bg", "stroke", grp ? "var(--sc-cyan)" : "var(--sc-amber)");
    setText(svg, "ch-hud-grp", grp ? "群控联锁 ⚙" : "单机独立 ⚙");
    setAttr(svg, "ch-hud-grp", "fill", grp ? "var(--sc-cyan)" : "var(--sc-amber)");

    setSpark(svg, "ch-sp-pwr", sparks.power_kw, 30, 506, 240, 32);
    setSpark(svg, "ch-sp-cop", sparks.cop, 310, 506, 220, 32);
  }

  /* ========================================================================
   * 5. HEAT_PUMP (空气源热泵机组) — 2.5D 室外风冷翅片主机 + 3D 热水管与循环泵 + 2.5D 立式圆柱不锈钢保温热水箱
   * ====================================================================== */
  function tplHeatPump() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="heat_pump" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="空气源热泵机组工艺流程图">',
      svgDefs(),
      svgHeader("A-HP-01", "空气源热泵热水机组 · 保温水箱与循环泵联控"),

      /* Left: 2.5D Outdoor Air-Source Heat Pump Unit */
      '  <g id="hp-unit" filter="url(#hpShadow)">',
      /* Steel Base Legs */
      '    <rect x="64" y="388" width="24" height="14" rx="2" fill="url(#hpBaseRail)"/>',
      '    <rect x="358" y="388" width="24" height="14" rx="2" fill="url(#hpBaseRail)"/>',
      '    <rect x="44" y="382" width="358" height="10" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="1"/>',
      /* Top Discharge Fan Shroud */
      '    <polygon points="154,96 174,78 308,78 328,96" fill="url(#hpCylDark)" stroke="#64748B" stroke-width="1.3"/>',
      '    <ellipse cx="241" cy="78" rx="67" ry="10" fill="#090F1C" stroke="#94A3B8" stroke-width="1.3"/>',
      /* 2.5D Cabinet Roof / Side / Front */
      '    <polygon points="48,118 82,94 428,94 398,118" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1.4"/>',
      '    <polygon points="398,118 428,94 428,364 398,384" fill="url(#hpSideFace)" stroke="#475569" stroke-width="1.4"/>',
      '    <rect x="48" y="118" width="350" height="266" rx="4" fill="url(#hpChamber)" stroke="url(#hpMetalFrame)" stroke-width="2.8"/>',
      '    <text x="234" y="110" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">空气源热泵主机 HEAT PUMP</text>',

      /* Left Side: Slanted Finned Evaporator Coil Array */
      '    <rect x="64" y="138" width="118" height="174" rx="4" fill="#081220" stroke="url(#hpMetalFrame)" stroke-width="1.8"/>',
      '    <g stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1.4">',
      '      <line x1="72" y1="150" x2="174" y2="142"/><line x1="72" y1="166" x2="174" y2="158"/>',
      '      <line x1="72" y1="182" x2="174" y2="174"/><line x1="72" y1="198" x2="174" y2="190"/>',
      '      <line x1="72" y1="214" x2="174" y2="206"/><line x1="72" y1="230" x2="174" y2="222"/>',
      '      <line x1="72" y1="246" x2="174" y2="238"/><line x1="72" y1="262" x2="174" y2="254"/>',
      '      <line x1="72" y1="278" x2="174" y2="270"/><line x1="72" y1="294" x2="174" y2="286"/>',
      "    </g>",
      '    <rect x="64" y="138" width="118" height="174" rx="4" fill="url(#hpGlassGlare)"/>',
      '    <text x="123" y="336" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11">室外环温</text>',
      '    <text data-bind="hp-amb-t" class="scada-num" x="123" y="362" text-anchor="middle" fill="var(--sc-cyan)" font-size="17" font-weight="700">18.5 ℃</text>',

      /* Right Side: Fan Grille & Compressor Bay (Clickable start_stop_cmd) */
      '    <rect data-bind="hp-defrost-bg" x="218" y="130" width="148" height="24" rx="12" fill="var(--sc-panel-2)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text data-bind="hp-defrost-txt" x="292" y="146" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">除霜状态: 正常</text>',
      '    <g class="scada-ctrl-hit" data-role="start_stop_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="hp-comp-ring" cx="292" cy="228" r="54" fill="url(#hpVolute)" stroke="var(--sc-green)" stroke-width="2.8"/>',
      '      <circle cx="292" cy="228" r="44" fill="#070D19" stroke="#475569" stroke-width="1.4"/>',
      svgImpeller(292, 228, 39, "hp-comp-impeller", "var(--sc-amber)"),
      '      <circle cx="292" cy="228" r="30" fill="none" stroke="#64748B" stroke-opacity="0.35" stroke-width="1"/>',
      '      <circle cx="292" cy="228" r="18" fill="none" stroke="#64748B" stroke-opacity="0.35" stroke-width="1"/>',
      '      <text data-bind="hp-comp-txt" x="292" y="302" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">主机压缩机 · 运行</text>',
      "    </g>",
      /* Compressor Compartment Louver Strip */
      '    <rect x="206" y="316" width="172" height="50" rx="5" fill="#0B1324" stroke="#334155" stroke-width="1.1"/>',
      '    <text x="292" y="346" text-anchor="middle" fill="var(--sc-text-dim)" font-size="11">实时功率 <tspan data-bind="hp-pwr-in" class="scada-num" fill="var(--sc-text)" font-weight="700">34.2 kW</tspan></text>',
      "  </g>",

      /* Center: 3D Hot Water Supply/Return Pipes + Horizontal Circulation Pump */
      '  <g id="hp-pipes">',
      svgPipe3D("428,184 786,184", "hot", 10, "hp-flow-sup", "hpArrAmber"),
      svgFlange(448, 184, false, 18),
      svgFlange(766, 184, false, 18),
      '    <rect x="524" y="138" width="156" height="30" rx="15" fill="var(--sc-panel)" stroke="var(--sc-amber)" stroke-width="1.2"/>',
      '    <text x="602" y="157" text-anchor="middle" fill="var(--sc-amber)" font-size="11.5" font-weight="700">热水供水 <tspan data-bind="hp-hw-sup" class="scada-num">51.8 ℃</tspan></text>',

      svgPipe3D("786,322 430,322", "cyan", 9, "hp-flow-ret", "hpArrCyan"),
      svgFlange(448, 322, false, 18),
      svgFlange(766, 322, false, 18),
      '    <rect x="524" y="338" width="156" height="30" rx="15" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text x="602" y="357" text-anchor="middle" fill="var(--sc-cyan)" font-size="11.5" font-weight="700">热水回水 <tspan data-bind="hp-hw-ret" class="scada-num">46.2 ℃</tspan></text>',

      /* 2.5D Circulation Pump + Motor */
      '    <g class="scada-ctrl-hit" data-role="circ_pump_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <rect x="556" y="284" width="104" height="8" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="0.9"/>',
      '      <rect x="630" y="242" width="32" height="34" rx="4" fill="url(#hpCylSteel)" stroke="#64748B" stroke-width="1"/>',
      '      <line x1="636" y1="245" x2="636" y2="273" stroke="#1E293B" stroke-width="1.2"/>',
      '      <line x1="643" y1="245" x2="643" y2="273" stroke="#1E293B" stroke-width="1.2"/>',
      '      <line x1="650" y1="245" x2="650" y2="273" stroke="#1E293B" stroke-width="1.2"/>',
      '      <circle class="scada-ctrl-box" data-bind="hp-pump-ring" cx="602" cy="252" r="36" fill="url(#hpVolute)" stroke="var(--sc-green)" stroke-width="2.5"/>',
      '      <circle cx="602" cy="252" r="28" fill="#070D19" stroke="#475569" stroke-width="1.2"/>',
      svgImpeller(602, 252, 24, "hp-pump-impeller", "var(--sc-green)"),
      '      <text data-bind="hp-pump-txt" x="602" y="308" text-anchor="middle" fill="var(--sc-green)" font-size="11.5" font-weight="700">循环水泵 · 运行</text>',
      "    </g>",
      "  </g>",

      /* Right: 2.5D Vertical Cylindrical Stainless Insulated Hot Water Tank */
      '  <g id="hp-tank" filter="url(#hpShadow)">',
      /* Tank Support Legs */
      '    <rect x="814" y="384" width="18" height="18" rx="2" fill="url(#hpBaseRail)"/>',
      '    <rect x="974" y="384" width="18" height="18" rx="2" fill="url(#hpBaseRail)"/>',
      /* Cylindrical Stainless Tank Shell + Top/Bottom Elliptical Domes */
      '    <ellipse cx="903" cy="378" rx="115" ry="19" fill="url(#hpCylSteelV)" stroke="#64748B" stroke-width="1.6"/>',
      '    <rect x="788" y="114" width="230" height="264" fill="url(#hpCylSteelV)" stroke="#94A3B8" stroke-width="1.8"/>',
      '    <ellipse cx="903" cy="114" rx="115" ry="20" fill="url(#hpCylSteelV)" stroke="#CBD5E1" stroke-width="1.6"/>',
      /* Stainless Band Hoops */
      '    <rect x="784" y="160" width="238" height="6" rx="2" fill="url(#hpMetalFrame)" stroke="#0F172A" stroke-width="0.8"/>',
      '    <rect x="784" y="328" width="238" height="6" rx="2" fill="url(#hpMetalFrame)" stroke="#0F172A" stroke-width="0.8"/>',
      '    <text x="903" y="118" text-anchor="middle" fill="#0F172A" font-size="10.5" font-weight="700">不锈钢保温热水箱</text>',

      /* Glass Level Sight Window + Dynamic Hot Water + Wave + Scale */
      '    <rect x="812" y="146" width="182" height="224" rx="8" fill="#09111E" stroke="#64748B" stroke-width="1.6"/>',
      '    <rect data-bind="hp-tank-fill" x="814" y="186" width="178" height="182" rx="6" fill="url(#hpHotWaterFill)"/>',
      '    <path data-bind="hp-tank-wave" d="M 814 186 Q 836 182, 858 186 T 903 186 T 948 186 T 992 186" fill="none" stroke="#FEF3C7" stroke-width="2.2" stroke-opacity="0.88"/>',
      /* Level Gauge Ticks */
      '    <g stroke="#CBD5E1" stroke-opacity="0.7" stroke-width="1.1">',
      '      <line x1="818" y1="176" x2="828" y2="176"/><line x1="818" y1="214" x2="826" y2="214"/>',
      '      <line x1="818" y1="252" x2="828" y2="252"/><line x1="818" y1="290" x2="826" y2="290"/>',
      '      <line x1="818" y1="328" x2="828" y2="328"/>',
      "    </g>",
      '    <rect x="812" y="146" width="182" height="224" rx="8" fill="url(#hpGlassGlare)"/>',
      '    <rect x="832" y="226" width="142" height="72" rx="8" fill="rgba(7, 13, 25, 0.72)" stroke="#F59E0B" stroke-opacity="0.5" stroke-width="1"/>',
      '    <text x="903" y="258" text-anchor="middle" fill="#FFFFFF" font-size="24" font-weight="700"><tspan data-bind="hp-tank-t" class="scada-num">52.5</tspan> ℃</text>',
      '    <text x="903" y="284" text-anchor="middle" fill="#FEF3C7" font-size="12.5" font-weight="700">水箱液位 <tspan data-bind="hp-tank-lvl" class="scada-num">82.0%</tspan></text>',

      /* Makeup Pipe + Valve Control on Right */
      svgPipe3D("1056,262 1018,262", "cyan", 8, "hp-makeup-flow"),
      svgFlange(1026, 262, false, 16),
      '    <g class="scada-ctrl-hit" data-role="makeup_valve_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="1056" y="220" width="124" height="86" rx="8" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.4"/>',
      '      <text x="1118" y="244" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">自动补水阀</text>',
      '      <text data-bind="hp-makeup-st" x="1118" y="272" text-anchor="middle" fill="var(--sc-slate)" font-size="16" font-weight="700">关闭</text>',
      '      <text x="1118" y="294" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="600">⚙ 点击控制</text>',
      "    </g>",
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
    var h = (lvl / 100) * 218;
    var ty = 368 - h;
    setAttr(svg, "hp-tank-fill", "y", ty.toFixed(1));
    setAttr(svg, "hp-tank-fill", "height", h.toFixed(1));
    setAttr(svg, "hp-tank-wave", "d", buildWavePath(814, ty, 178, 3.2));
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
   * 6. COOLING_TOWER (冷却塔) — 2.5D 方形玻璃钢冷却塔 + 立体风筒大叶轮 + 斜纹填料 + 喷淋水幕 + 百叶进风 + 波浪集水盘
   * ====================================================================== */
  function tplCoolingTower() {
    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="cooling_tower" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="冷却塔工艺流程图">',
      svgDefs(),
      svgHeader("A-CT-01", "楼顶变频冷却塔 · 喷淋散热与水质排污控制"),

      /* Left: 3D Warm Inlet Pipe + Info Card */
      '  <g id="ct-inlet">',
      svgPipe3D("28,196 356,196", "amber", 11, "ct-flow-in", "hpArrAmber"),
      svgFlange(342, 196, false, 20),
      '    <rect x="34" y="114" width="212" height="58" rx="7" fill="var(--sc-panel)" stroke="var(--sc-amber)" stroke-width="1.4"/>',
      '    <text x="48" y="135" fill="var(--sc-text-sub)" font-size="11" font-weight="700">进塔冷却水温 INLET</text>',
      '    <text data-bind="ct-in-t" class="scada-num" x="48" y="161" fill="var(--sc-amber)" font-size="20" font-weight="700">35.2 ℃</text>',
      '    <text data-bind="ct-in-v" x="234" y="158" text-anchor="end" fill="var(--sc-green)" font-size="11" font-weight="700">进水阀: 开</text>',
      "  </g>",

      /* Center: 2.5D Square FRP Cooling Tower */
      '  <g id="ct-tower" filter="url(#hpShadow)">',
      /* Steel Support Beam under Basin */
      '    <rect x="350" y="392" width="430" height="10" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="1"/>',
      /* 2.5D FRP Tower Shell */
      '    <polygon points="356,144 390,118 806,118 774,144" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1.4"/>',
      '    <polygon points="774,144 806,118 806,368 774,392" fill="url(#hpSideFace)" stroke="#475569" stroke-width="1.4"/>',
      '    <rect x="356" y="144" width="418" height="248" rx="4" fill="url(#hpChamber)" stroke="url(#hpMetalFrame)" stroke-width="3"/>',

      /* Top Axial Fan Shroud Cylinder + Large Rotating Impeller (Clickable fan_cmd) */
      '    <polygon points="480,126 504,76 662,76 686,126" fill="url(#hpCylSteelV)" stroke="#94A3B8" stroke-width="1.6"/>',
      '    <ellipse cx="583" cy="76" rx="79" ry="10" fill="#090F1C" stroke="#CBD5E1" stroke-width="1.4"/>',
      '    <g class="scada-ctrl-hit" data-role="fan_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="ct-fan-ring" cx="583" cy="116" r="38" fill="url(#hpVolute)" stroke="var(--sc-green)" stroke-width="2.6"/>',
      '      <circle cx="583" cy="116" r="30" fill="#070D19" stroke="#475569" stroke-width="1.2"/>',
      svgImpeller(583, 116, 27, "ct-fan-impeller", "var(--sc-cyan)"),
      "    </g>",

      /* Spray Distribution Header + 5 Animated Blue Water Spray Curtains */
      '    <rect x="382" y="182" width="366" height="8" rx="4" fill="url(#hpCylAmber)" stroke="#92400E" stroke-width="0.9"/>',
      '    <line data-bind="ct-spray-1" class="scada-flow-line" x1="416" y1="192" x2="416" y2="294" stroke="#7DD3FC" stroke-width="3.2"/>',
      '    <line data-bind="ct-spray-2" class="scada-flow-line" x1="498" y1="192" x2="498" y2="294" stroke="#7DD3FC" stroke-width="3.2"/>',
      '    <line data-bind="ct-spray-3" class="scada-flow-line" x1="582" y1="192" x2="582" y2="294" stroke="#7DD3FC" stroke-width="3.2"/>',
      '    <line data-bind="ct-spray-4" class="scada-flow-line" x1="664" y1="192" x2="664" y2="294" stroke="#7DD3FC" stroke-width="3.2"/>',
      '    <line data-bind="ct-spray-5" class="scada-flow-line" x1="726" y1="192" x2="726" y2="294" stroke="#7DD3FC" stroke-width="3.2"/>',

      /* Corrugated Diagonal Fill Pack */
      '    <rect x="374" y="216" width="382" height="54" rx="4" fill="#0B1829" stroke="#475569" stroke-width="1.3"/>',
      '    <path d="M382 220 L408 266 M404 220 L430 266 M426 220 L452 266 M448 220 L474 266 M470 220 L496 266 M492 220 L518 266 M514 220 L540 266 M536 220 L562 266 M558 220 L584 266 M580 220 L606 266 M602 220 L628 266 M624 220 L650 266 M646 220 L672 266 M668 220 L694 266 M690 220 L716 266 M712 220 L738 266" stroke="#38BDF8" stroke-opacity="0.32" stroke-width="1.5"/>',
      '    <rect x="438" y="231" width="254" height="24" rx="12" fill="rgba(7, 13, 25, 0.85)" stroke="#38BDF8" stroke-opacity="0.45" stroke-width="1"/>',
      '    <text x="565" y="247" text-anchor="middle" fill="#BAE6FD" font-size="11" font-weight="700">斜波纹高效散热填料 FILL PACK</text>',

      /* Lower Air Intake Louver Slats (Left & Right Flanks) */
      '    <g stroke="#64748B" stroke-width="2" stroke-linecap="round">',
      '      <line x1="360" y1="278" x2="372" y2="286"/><line x1="360" y1="292" x2="372" y2="300"/>',
      '      <line x1="770" y1="278" x2="758" y2="286"/><line x1="770" y1="292" x2="758" y2="300"/>',
      "    </g>",

      /* Collection Basin Dynamic Water Level + Wave + Scale */
      '    <rect x="368" y="294" width="394" height="88" rx="5" fill="#07111E" stroke="#64748B" stroke-width="1.4"/>',
      '    <rect data-bind="ct-basin-fill" x="370" y="314" width="390" height="66" rx="4" fill="url(#hpWaterFill)"/>',
      '    <path data-bind="ct-basin-wave" d="M 370 314 Q 418 310, 467 314 T 565 314 T 662 314 T 760 314" fill="none" stroke="#BAE6FD" stroke-width="2.2" stroke-opacity="0.88"/>',
      '    <g stroke="#CBD5E1" stroke-opacity="0.7" stroke-width="1">',
      '      <line x1="374" y1="310" x2="383" y2="310"/><line x1="374" y1="330" x2="385" y2="330"/>',
      '      <line x1="374" y1="350" x2="383" y2="350"/><line x1="374" y1="370" x2="385" y2="370"/>',
      "    </g>",
      '    <rect x="368" y="294" width="394" height="88" rx="5" fill="url(#hpGlassGlare)"/>',
      '    <text x="565" y="346" text-anchor="middle" fill="#FFFFFF" font-size="13" font-weight="700">集水盘液位 <tspan data-bind="ct-basin-lvl" class="scada-num">78.0%</tspan></text>',
      '    <text data-bind="ct-heater-txt" x="565" y="368" text-anchor="middle" fill="#E2E8F0" font-size="10.5">电伴热防冻: 待机</text>',
      "  </g>",

      /* Right: 3D Cold Outlet Pipe + Conductivity + VFD */
      '  <g id="ct-outlet">',
      svgPipe3D("806,346 1172,346", "cyan", 11, "ct-flow-out", "hpArrCyan"),
      svgFlange(820, 346, false, 20),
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
    var by = 380 - bh;
    setAttr(svg, "ct-basin-fill", "y", by.toFixed(1));
    setAttr(svg, "ct-basin-fill", "height", bh.toFixed(1));
    setAttr(svg, "ct-basin-wave", "d", buildWavePath(370, by, 390, 3.5));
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
   * 7. PUMP_STATION (水泵组与换热站) — 3D 圆柱集分水器 + 3台立体卧式离心水泵 + 蝶阀 + 2.5D 不锈钢板式换热器
   * ====================================================================== */
  function tplPumpStation() {
    var pumps = [
      { idx: 1, y: 148, label: "1# 主泵" },
      { idx: 2, y: 244, label: "2# 主泵" },
      { idx: 3, y: 340, label: "3# 备用泵" }
    ];
    var pumpSvg = [];
    for (var i = 0; i < pumps.length; i++) {
      var p = pumps[i];
      pumpSvg.push(
        svgPipe3D("158," + p.y + " 346," + p.y, "cyan", 8, "ps-branch-l-" + p.idx),
        svgPipe3D("430," + p.y + " 622," + p.y, "cyan", 8, "ps-branch-r-" + p.idx, "hpArrCyan"),
        /* Butterfly Valve on Inlet Branch + Check Valve on Outlet Branch */
        '    <polygon points="218,' + (p.y - 8) + " 232," + p.y + " 218," + (p.y + 8) + '" fill="#0284C7" stroke="#BAE6FD" stroke-width="0.9"/>',
        '    <polygon points="246,' + (p.y - 8) + " 232," + p.y + " 246," + (p.y + 8) + '" fill="#0284C7" stroke="#BAE6FD" stroke-width="0.9"/>',
        '    <line x1="232" y1="' + (p.y - 14) + '" x2="232" y2="' + p.y + '" stroke="#CBD5E1" stroke-width="1.6"/>',
        svgFlange(332, p.y, false, 16),
        svgFlange(442, p.y, false, 16),
        /* 2.5D Horizontal Centrifugal Pump + Finned Motor + Steel Base */
        '    <g class="scada-ctrl-hit" data-role="pump_cmd" role="button" tabindex="0" pointer-events="all">',
        '      <rect x="348" y="' + (p.y + 28) + '" width="102" height="7" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="0.9"/>',
        '      <rect x="412" y="' + (p.y - 18) + '" width="32" height="36" rx="4" fill="url(#hpCylSteel)" stroke="#64748B" stroke-width="1"/>',
        '      <line x1="418" y1="' + (p.y - 15) + '" x2="418" y2="' + (p.y + 15) + '" stroke="#1E293B" stroke-width="1.2"/>',
        '      <line x1="425" y1="' + (p.y - 15) + '" x2="425" y2="' + (p.y + 15) + '" stroke="#1E293B" stroke-width="1.2"/>',
        '      <line x1="432" y1="' + (p.y - 15) + '" x2="432" y2="' + (p.y + 15) + '" stroke="#1E293B" stroke-width="1.2"/>',
        '      <circle class="scada-ctrl-box" data-bind="ps-p' + p.idx + '-ring" cx="384" cy="' + p.y + '" r="33" fill="url(#hpVolute)" stroke="var(--sc-green)" stroke-width="2.6"/>',
        '      <circle cx="384" cy="' + p.y + '" r="25" fill="#070D19" stroke="#475569" stroke-width="1.2"/>',
        svgImpeller(384, p.y, 22, "ps-p" + p.idx + "-imp", "var(--sc-cyan)"),
        '      <rect x="456" y="' + (p.y - 26) + '" width="128" height="32" rx="6" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.1"/>',
        '      <text x="468" y="' + (p.y - 6) + '" fill="var(--sc-text)" font-size="11.5" font-weight="700">' + p.label + "</text>",
        '      <text data-bind="ps-p' + p.idx + '-st" x="574" y="' + (p.y - 6) + '" text-anchor="end" fill="var(--sc-green)" font-size="11" font-weight="700">运行</text>',
        "    </g>"
      );
    }

    return [
      '<svg class="scada-ahu-svg scada-hvac-svg" data-eq-type="pump_station" viewBox="0 0 1200 560" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="水泵组与换热站工艺流程图">',
      svgDefs(),
      svgHeader("A-PUMP-101", "三联变频水泵组与板式换热站 · 恒压差联控"),

      /* Left 3D Cylindrical Collector Header & Right Distributor Header */
      '  <g id="ps-headers" filter="url(#hpShadow)">',
      '    <ellipse cx="136" cy="382" rx="22" ry="8" fill="url(#hpCylSteelV)" stroke="#38BDF8" stroke-width="1.4"/>',
      '    <rect x="114" y="108" width="44" height="274" fill="url(#hpCylSteelV)" stroke="#38BDF8" stroke-width="1.6"/>',
      '    <ellipse cx="136" cy="108" rx="22" ry="8" fill="url(#hpCylSteelV)" stroke="#BAE6FD" stroke-width="1.4"/>',
      '    <text x="136" y="94" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">集水器</text>',
      '    <rect x="16" y="210" width="90" height="64" rx="6" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="61" y="232" text-anchor="middle" fill="var(--sc-text-sub)" font-size="10.5">入口压力</text>',
      '    <text data-bind="ps-in-p" class="scada-num" x="61" y="258" text-anchor="middle" fill="var(--sc-cyan)" font-size="15" font-weight="700">0.22 MPa</text>',

      /* Right 3D Cylindrical Distributor Header */
      '    <ellipse cx="644" cy="382" rx="22" ry="8" fill="url(#hpCylSteelV)" stroke="#38BDF8" stroke-width="1.4"/>',
      '    <rect x="622" y="108" width="44" height="274" fill="url(#hpCylSteelV)" stroke="#38BDF8" stroke-width="1.6"/>',
      '    <ellipse cx="644" cy="108" rx="22" ry="8" fill="url(#hpCylSteelV)" stroke="#BAE6FD" stroke-width="1.4"/>',
      '    <text x="644" y="94" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">分水器</text>',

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

      /* Right: 2.5D Stainless Plate Heat Exchanger (PHE) with Clamping Bolts & Corrugated Plates */
      '  <g id="ps-phe" filter="url(#hpShadow)">',
      svgPipe3D("666,244 894,244", "cyan", 8, "ps-phe-pipe"),
      '    <rect x="892" y="380" width="256" height="10" rx="2" fill="url(#hpBaseRail)" stroke="#475569" stroke-width="1"/>',
      '    <polygon points="896,130 924,106 1172,106 1144,130" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1.4"/>',
      '    <polygon points="1144,130 1172,106 1172,356 1144,380" fill="url(#hpSideFace)" stroke="#475569" stroke-width="1.4"/>',
      '    <rect x="896" y="130" width="248" height="250" rx="4" fill="url(#hpChamber)" stroke="url(#hpMetalFrame)" stroke-width="2.8"/>',
      '    <text x="1032" y="121" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">板式换热器 PHE 二次侧</text>',

      /* PHE Clamping Frame Plates + Guide Bars + Multi-Layer Corrugated Plates */
      '    <rect x="910" y="148" width="12" height="98" rx="2" fill="url(#hpCylBlue)" stroke="#7DD3FC" stroke-width="1"/>',
      '    <rect x="1118" y="148" width="12" height="98" rx="2" fill="url(#hpCylBlue)" stroke="#7DD3FC" stroke-width="1"/>',
      '    <rect x="916" y="152" width="208" height="5" fill="url(#hpMetalFrame)"/>',
      '    <rect x="916" y="236" width="208" height="5" fill="url(#hpMetalFrame)"/>',
      '    <g stroke="url(#hpCylSteelV)" stroke-width="3.6">',
      '      <line x1="932" y1="158" x2="932" y2="235"/><line x1="944" y1="158" x2="944" y2="235"/>',
      '      <line x1="956" y1="158" x2="956" y2="235"/><line x1="968" y1="158" x2="968" y2="235"/>',
      '      <line x1="980" y1="158" x2="980" y2="235"/><line x1="992" y1="158" x2="992" y2="235"/>',
      '      <line x1="1004" y1="158" x2="1004" y2="235"/><line x1="1016" y1="158" x2="1016" y2="235"/>',
      '      <line x1="1028" y1="158" x2="1028" y2="235"/><line x1="1040" y1="158" x2="1040" y2="235"/>',
      '      <line x1="1052" y1="158" x2="1052" y2="235"/><line x1="1064" y1="158" x2="1064" y2="235"/>',
      '      <line x1="1076" y1="158" x2="1076" y2="235"/><line x1="1088" y1="158" x2="1088" y2="235"/>',
      '      <line x1="1100" y1="158" x2="1100" y2="235"/><line x1="1110" y1="158" x2="1110" y2="235"/>',
      "    </g>",
      /* Clamping Tie Bolts */
      '    <line x1="908" y1="172" x2="1132" y2="172" stroke="#CBD5E1" stroke-width="1.6" stroke-dasharray="6 3"/>',
      '    <line x1="908" y1="222" x2="1132" y2="222" stroke="#CBD5E1" stroke-width="1.6" stroke-dasharray="6 3"/>',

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
   * L2 CHILLER PLANT OVERVIEW (冷站群控总图) — 微缩 2.5D 实体设备图标 + 3D 粗水力管网流光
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

    /* Left Column: Cooling Towers (Miniature 2.5D FRP Tower Icons) */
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
          /* Mini 2.5D Cooling Tower Body */
          '      <polygon points="56,' + (cy + 30) + " 66," + (cy + 16) + " 86," + (cy + 16) + " 96," + (cy + 30) + '" fill="url(#hpCylSteelV)" stroke="#94A3B8" stroke-width="1"/>',
          '      <rect x="46" y="' + (cy + 30) + '" width="60" height="68" rx="4" fill="url(#hpChamber)" stroke="url(#hpMetalFrame)" stroke-width="1.6"/>',
          '      <rect x="50" y="' + (cy + 74) + '" width="52" height="20" rx="2" fill="url(#hpWaterFill)"/>',
          '      <circle cx="76" cy="' + (cy + 52) + '" r="20" fill="url(#hpVolute)" stroke="' + ctCol + '" stroke-width="2"/>',
          svgImpeller(76, cy + 52, 15, "pl-ct-imp-" + ct.id, "var(--sc-cyan)", ctRun && !ctFault),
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

    /* Center Column: Chillers (Miniature 2.5D Dual-Drum Centrifugal Chiller Icons) */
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
          '      <polygon points="406,' + y0 + " 428," + (y0 - 14) + " 816," + (y0 - 14) + " 794," + y0 + '" fill="url(#hpTopFace)" stroke="#64748B" stroke-width="1.2"/>',
          '      <rect class="scada-ctrl-box" x="406" y="' + y0 + '" width="388" height="' + chH + '" rx="9" fill="var(--sc-card-svg)" stroke="' + chCol + '" stroke-width="2"/>',
          /* Mini 2.5D Chiller: Top Compressor + Blue Evap Drum + Amber Cond Drum */
          '      <rect x="422" y="' + (y0 + 78) + '" width="44" height="30" rx="8" fill="url(#hpCylBlue)" stroke="#38BDF8" stroke-width="1.2"/>',
          '      <rect x="462" y="' + (y0 + 78) + '" width="44" height="30" rx="8" fill="url(#hpCylAmber)" stroke="#F59E0B" stroke-width="1.2"/>',
          '      <circle cx="464" cy="' + (y0 + 50) + '" r="26" fill="url(#hpVolute)" stroke="' + chCol + '" stroke-width="2.2"/>',
          svgImpeller(464, y0 + 50, 19, "pl-ch-imp-" + ch.id, "var(--sc-cyan)", chRun && !chFault),
          '      <text x="518" y="' + (y0 + 34) + '" fill="var(--sc-text)" font-size="15" font-weight="700">' + escHtml(ch.name) + "</text>",
          '      <text x="778" y="' + (y0 + 34) + '" text-anchor="end" fill="' + chCol + '" font-size="12" font-weight="700">' + (chFault ? "● 故障" : chRun ? "● 运行中" : "● 停机") + "</text>",
          '      <text x="518" y="' + (y0 + 60) + '" fill="var(--sc-text-sub)" font-size="11.5">负载 <tspan class="scada-num" fill="var(--sc-cyan)" font-weight="700">' + fmtVal(chp.load_pct, "--") + '%</tspan> · 功率 <tspan class="scada-num" fill="var(--sc-text)" font-weight="700">' + fmtVal(chp.power_kw, "--") + ' kW</tspan> · COP <tspan class="scada-num" fill="var(--sc-green)" font-weight="700">' + fmtVal(chp.cop, "--") + "</tspan></text>",
          '      <rect x="518" y="' + (y0 + 72) + '" width="260" height="8" rx="4" fill="var(--sc-panel-2)"/>',
          '      <rect x="518" y="' + (y0 + 72) + '" width="' + ((loadPct / 100) * 260).toFixed(1) + '" height="8" rx="4" fill="var(--sc-cyan)"/>',
          '      <text x="518" y="' + (y0 + 102) + '" fill="var(--sc-text-sub)" font-size="11">冷冻供/回 <tspan class="scada-num" fill="var(--sc-cyan)">' + fmtVal(chp.chw_supply_t, "--") + " / " + fmtVal(chp.chw_return_t, "--") + ' ℃</tspan> · 冷却 <tspan class="scada-num" fill="var(--sc-amber)">' + fmtVal(chp.cw_supply_t, "--") + " / " + fmtVal(chp.cw_return_t, "--") + " ℃</tspan></text>",
          '      <rect x="518" y="' + (y0 + chH - 38) + '" width="136" height="24" rx="12" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
          '      <text x="586" y="' + (y0 + chH - 22) + '" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">⚙ 下钻单机工艺 →</text>',
          "    </g>"
        );
      }
    }

    /* Right Column: Pump Stations (Miniature 2.5D Volute Pump + Motor Icons) */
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
          /* Mini 2.5D Pump + Base Skid */
          '      <rect x="904" y="' + (py + 86) + '" width="56" height="6" rx="2" fill="url(#hpBaseRail)"/>',
          '      <circle cx="932" cy="' + (py + 62) + '" r="26" fill="url(#hpVolute)" stroke="' + psCol + '" stroke-width="2.2"/>',
          svgImpeller(932, py + 62, 19, "pl-ps-imp-" + ps.id, "var(--sc-green)", pCnt > 0 && !pFault),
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

      /* Central 3D Hydraulic Loop Frame */
      '  <g id="pl-network">',
      '    <rect x="16" y="146" width="1168" height="400" rx="10" fill="url(#hpChamber)" stroke="var(--sc-border-strong)" stroke-width="1.4"/>',
      '    <text x="172" y="172" text-anchor="middle" fill="var(--sc-amber)" font-size="12" font-weight="700">RF · 冷却塔群 COOLING TOWERS</text>',
      '    <text x="600" y="172" text-anchor="middle" fill="var(--sc-cyan)" font-size="12" font-weight="700">B1 · 冷水机组主体 CHILLERS</text>',
      '    <text x="1028" y="172" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">B1 · 冷冻水泵组与分集水器</text>',

      /* 3D CW Closed Loop Heavy Pipes (Cooling Tower <-> Chiller) */
      svgPipe3D("406,272 356,272 356,232 314,232", "amber", 10, "", "hpArrAmber", cwFlowActive),
      svgPipe3D("310,318 356,318 356,348 402,348", "cyan", 10, "", "hpArrCyan", cwFlowActive),
      '    <text x="356" y="216" text-anchor="middle" fill="var(--sc-amber)" font-size="10.5" font-weight="700">冷却回水</text>',
      '    <text x="356" y="372" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">冷却供水</text>',

      /* 3D CHW Closed Loop Heavy Pipes (Chiller <-> Pump Station) */
      svgPipe3D("794,272 842,272 842,248 886,248", "cyan", 10, "", "hpArrCyan", chwFlowActive),
      svgPipe3D("890,342 842,342 842,356 798,356", "green", 10, "", "hpArrGreen", chwFlowActive),
      '    <text x="842" y="232" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">冷冻供水</text>',
      '    <text x="842" y="378" text-anchor="middle" fill="var(--sc-green)" font-size="10.5" font-weight="700">冷冻回水</text>',

      /* Bottom 3D Cylindrical Stainless Manifold Bar */
      '    <rect x="890" y="424" width="276" height="96" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="1028" y="446" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11" font-weight="700">分 / 集水器母管 MANIFOLD</text>',
      '    <rect x="910" y="458" width="236" height="18" rx="9" fill="url(#hpCylBlue)" stroke="#7DD3FC" stroke-width="1"/>',
      '    <text x="1028" y="471" text-anchor="middle" fill="#FFFFFF" font-size="9.5" font-weight="700">供水母管 → 至各楼层 AHU / MAU / AH 末端</text>',
      '    <rect x="910" y="486" width="236" height="18" rx="9" fill="url(#hpCylSteel)" stroke="#86EFAC" stroke-width="1"/>',
      '    <text x="1028" y="499" text-anchor="middle" fill="#FFFFFF" font-size="9.5" font-weight="700">回水母管 ← 来自各楼层空调末端回水</text>',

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
