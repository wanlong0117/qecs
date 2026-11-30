/* ==========================================================================
   QECS ISA-101 High-Performance HMI — Realistic 2.5D Industrial Digital Twin AHU SVG Renderer
   Exports: window.QecsAhuSvg = { render(container, deviceData, onSelectControl), update(container, deviceData) }
   ========================================================================== */
(function () {
  "use strict";

  function fmtVal(pt, fallback) {
    if (!pt || pt.value == null || !isFinite(pt.value)) return fallback != null ? fallback : "--";
    var dec = pt.display_decimals != null ? Number(pt.display_decimals) : 1;
    return Number(pt.value).toFixed(dec);
  }

  function numVal(points, role, fallback) {
    var pt = points && points[role];
    if (!pt || pt.value == null || !isFinite(pt.value)) return fallback;
    return Number(pt.value);
  }

  function buildSparklinePath(samples, x, y, w, h) {
    if (!samples || samples.length < 2) {
      var midY = (y + h / 2).toFixed(1);
      return { line: "M " + x + " " + midY + " L " + (x + w) + " " + midY, area: "" };
    }
    var minV = Infinity;
    var maxV = -Infinity;
    var i;
    for (i = 0; i < samples.length; i++) {
      var v = Number(samples[i].value);
      if (v < minV) minV = v;
      if (v > maxV) maxV = v;
    }
    if (maxV - minV < 0.05) {
      maxV += 0.5;
      minV -= 0.5;
    }
    var pts = [];
    for (i = 0; i < samples.length; i++) {
      var px = x + (i / (samples.length - 1)) * w;
      var ratio = (Number(samples[i].value) - minV) / (maxV - minV);
      var py = y + h - ratio * h;
      pts.push(px.toFixed(1) + "," + py.toFixed(1));
    }
    var line = "M " + pts.join(" L ");
    var area = line + " L " + (x + w).toFixed(1) + "," + (y + h).toFixed(1) + " L " + x.toFixed(1) + "," + (y + h).toFixed(1) + " Z";
    return { line: line, area: area };
  }

  function buildFanImpeller(cx, cy, r, bindName, gradId, accentColor) {
    var b = r * 0.78;
    var s = r * 0.36;
    var blades = [];
    for (var a = 0; a < 6; a++) {
      var deg = a * 60;
      blades.push(
        '        <path d="M' + cx + " " + cy + " C" + (cx - s * 0.35) + " " + (cy - b * 0.55) + ", " + (cx + s * 0.85) + " " + (cy - b) + ", " + (cx + s * 0.45) + " " + (cy - s * 0.35) + ' Z" fill="url(#' + gradId + ')" stroke="' + accentColor + '" stroke-width="0.6" transform="rotate(' + deg + " " + cx + " " + cy + ')"/>'
      );
    }
    return [
      '      <g class="scada-impeller" data-bind="' + bindName + '" data-running="1">',
      '        <circle cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="none" stroke="none"/>',
      blades.join("\n"),
      '        <circle cx="' + cx + '" cy="' + cy + '" r="' + Math.round(r * 0.24) + '" fill="url(#ahuSteelHub)" stroke="' + accentColor + '" stroke-width="1.6"/>',
      '        <circle cx="' + cx + '" cy="' + cy + '" r="2.8" fill="#E2E8F0"/>',
      '      </g>'
    ].join("\n");
  }

  function svgTemplate() {
    return [
      '<svg class="scada-ahu-svg" viewBox="0 0 1180 570" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="A-AHU-203 洁净空调机组工艺流程图">',
      '  <defs>',
      /* Sparkline Gradients */
      '    <linearGradient id="scSparkCyan" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.34"/>',
      '      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.0"/>',
      '    </linearGradient>',
      '    <linearGradient id="scSparkGreen" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#22C55E" stop-opacity="0.30"/>',
      '      <stop offset="100%" stop-color="#22C55E" stop-opacity="0.0"/>',
      '    </linearGradient>',

      /* 2.5D Sheet-Metal Casing Gradients */
      '    <linearGradient id="ahuTopFace" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#64748B" stop-opacity="0.65"/>',
      '      <stop offset="45%" stop-color="#475569" stop-opacity="0.72"/>',
      '      <stop offset="100%" stop-color="#334155" stop-opacity="0.88"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuSideFace" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#1E293B" stop-opacity="0.95"/>',
      '      <stop offset="100%" stop-color="#0F172A" stop-opacity="0.98"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuChamberBg" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0B1324" stop-opacity="0.96"/>',
      '      <stop offset="18%" stop-color="#111D33" stop-opacity="0.92"/>',
      '      <stop offset="85%" stop-color="#0F172A" stop-opacity="0.95"/>',
      '      <stop offset="100%" stop-color="#070D19" stop-opacity="0.98"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuMetalFrame" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#94A3B8"/>',
      '      <stop offset="28%" stop-color="#CBD5E1"/>',
      '      <stop offset="65%" stop-color="#64748B"/>',
      '      <stop offset="100%" stop-color="#334155"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuBaseRail" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#64748B"/>',
      '      <stop offset="45%" stop-color="#334155"/>',
      '      <stop offset="100%" stop-color="#0F172A"/>',
      '    </linearGradient>',

      /* Duct & Pipe 3D Cylindrical Gradients */
      '    <linearGradient id="ahuDuctMetal" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#475569" stop-opacity="0.92"/>',
      '      <stop offset="22%" stop-color="#64748B" stop-opacity="0.85"/>',
      '      <stop offset="78%" stop-color="#1E293B" stop-opacity="0.95"/>',
      '      <stop offset="100%" stop-color="#0F172A" stop-opacity="0.98"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuPipeChwV" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#0C4A6E"/>',
      '      <stop offset="32%" stop-color="#38BDF8"/>',
      '      <stop offset="62%" stop-color="#0284C7"/>',
      '      <stop offset="100%" stop-color="#082F49"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuPipeChwH" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0C4A6E"/>',
      '      <stop offset="30%" stop-color="#7DD3FC"/>',
      '      <stop offset="65%" stop-color="#0284C7"/>',
      '      <stop offset="100%" stop-color="#082F49"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuPipeRetH" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#1E3A8A"/>',
      '      <stop offset="30%" stop-color="#60A5FA"/>',
      '      <stop offset="68%" stop-color="#2563EB"/>',
      '      <stop offset="100%" stop-color="#172554"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuCopperCoil" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#FDE68A"/>',
      '      <stop offset="35%" stop-color="#D97706"/>',
      '      <stop offset="75%" stop-color="#92400E"/>',
      '      <stop offset="100%" stop-color="#451A03"/>',
      '    </linearGradient>',

      /* Fan Volute, Motor & Impeller Gradients */
      '    <radialGradient id="ahuVoluteGrad" cx="38%" cy="32%" r="68%">',
      '      <stop offset="0%" stop-color="#475569"/>',
      '      <stop offset="55%" stop-color="#1E293B"/>',
      '      <stop offset="100%" stop-color="#090F1C"/>',
      '    </radialGradient>',
      '    <linearGradient id="ahuMotorCyl" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#334155"/>',
      '      <stop offset="25%" stop-color="#94A3B8"/>',
      '      <stop offset="55%" stop-color="#475569"/>',
      '      <stop offset="100%" stop-color="#0F172A"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuBladeCyan" x1="0" y1="0" x2="1" y2="1">',
      '      <stop offset="0%" stop-color="#BAE6FD"/>',
      '      <stop offset="50%" stop-color="#38BDF8"/>',
      '      <stop offset="100%" stop-color="#0369A1"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuBladeGreen" x1="0" y1="0" x2="1" y2="1">',
      '      <stop offset="0%" stop-color="#BBF7D0"/>',
      '      <stop offset="50%" stop-color="#4ADE80"/>',
      '      <stop offset="100%" stop-color="#15803D"/>',
      '    </linearGradient>',
      '    <radialGradient id="ahuSteelHub" cx="35%" cy="35%" r="65%">',
      '      <stop offset="0%" stop-color="#E2E8F0"/>',
      '      <stop offset="60%" stop-color="#64748B"/>',
      '      <stop offset="100%" stop-color="#1E293B"/>',
      '    </radialGradient>',
      '    <linearGradient id="ahuGlassGlare" x1="0" y1="0" x2="1" y2="1">',
      '      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.22"/>',
      '      <stop offset="45%" stop-color="#FFFFFF" stop-opacity="0.03"/>',
      '      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.06"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuActuator" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#38BDF8"/>',
      '      <stop offset="45%" stop-color="#0284C7"/>',
      '      <stop offset="100%" stop-color="#0C4A6E"/>',
      '    </linearGradient>',

      /* Drop Shadow Filter */
      '    <filter id="ahuDropShadow" x="-10%" y="-10%" width="125%" height="130%">',
      '      <feDropShadow dx="0" dy="6" stdDeviation="6" flood-color="#020617" flood-opacity="0.45"/>',
      '    </filter>',

      /* Flow Markers */
      '    <marker id="scArrowCyan" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 1 1 L 9 5 L 1 9 z" fill="#38BDF8"/>',
      '    </marker>',
      '    <marker id="scArrowAmber" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="6" markerHeight="6" orient="auto">',
      '      <path d="M 1 1 L 9 5 L 1 9 z" fill="#F59E0B"/>',
      '    </marker>',
      '  </defs>',

      /* ---- Header Bar inside SVG ---- */
      '  <g id="ahu-header">',
      '    <rect x="16" y="12" width="1148" height="48" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <circle data-bind="online-dot" cx="38" cy="36" r="6" fill="var(--sc-green)"/>',
      '    <text data-bind="dev-name" x="54" y="34" fill="var(--sc-text)" font-size="16" font-weight="700">A-AHU-203</text>',
      '    <text data-bind="dev-loc" x="54" y="50" fill="var(--sc-text-sub)" font-size="11.5">A栋 · 2F 洁净空调机组 · 2.5D 工业数字孪生画面</text>',

      /* Manual Override Banner in Header */
      '    <g data-bind="header-manual-badge" style="display:none">',
      '      <rect x="440" y="21" width="176" height="30" rx="15" fill="var(--sc-amber-soft)" stroke="var(--sc-amber)" stroke-width="1.5"/>',
      '      <text x="528" y="40" text-anchor="middle" fill="var(--sc-amber)" font-size="12" font-weight="700">✋ 手动覆写 · MANUAL</text>',
      '    </g>',

      /* Auto Mode Pill in Header */
      '    <g data-bind="header-auto-badge">',
      '      <rect x="440" y="21" width="176" height="30" rx="15" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '      <text x="528" y="40" text-anchor="middle" fill="var(--sc-cyan)" font-size="12" font-weight="700">● 自动 PID 联控中</text>',
      '    </g>',

      /* Freeze Switch Status Pill */
      '    <g data-bind="freeze-pill">',
      '      <rect data-bind="freeze-bg" x="636" y="22" width="132" height="28" rx="6" fill="var(--sc-panel-2)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '      <circle data-bind="freeze-dot" cx="652" cy="36" r="4.5" fill="var(--sc-green)"/>',
      '      <text data-bind="freeze-text" x="664" y="40" fill="var(--sc-text)" font-size="11.5" font-weight="600">防冻开关: 正常</text>',
      '    </g>',

      '    <text x="1148" y="40" text-anchor="end" fill="var(--sc-text-sub)" font-size="11.5">点击风机 / 变频器 / 水阀 / 设定值打开 L4 控制抽屉</text>',
      '  </g>',

      /* ---- 2.5D Double-Wall Insulated Sheet-Metal AHU Casing ---- */
      '  <g id="ahu-duct-25d" filter="url(#ahuDropShadow)">',
      /* Steel Base Skid & Vibration Isolators */
      '    <rect x="104" y="332" width="936" height="12" rx="2" fill="url(#ahuBaseRail)" stroke="#475569" stroke-width="1.2"/>',
      '    <polygon points="1040,332 1070,308 1070,320 1040,344" fill="#0F172A" stroke="#334155" stroke-width="1"/>',
      '    <rect x="148" y="344" width="22" height="7" rx="1.5" fill="#334155"/><rect x="380" y="344" width="22" height="7" rx="1.5" fill="#334155"/>',
      '    <rect x="640" y="344" width="22" height="7" rx="1.5" fill="#334155"/><rect x="974" y="344" width="22" height="7" rx="1.5" fill="#334155"/>',

      /* Top Axonometric Insulated Roof */
      '    <polygon points="108,118 142,92 1068,92 1036,118" fill="url(#ahuTopFace)" stroke="#64748B" stroke-width="1.4"/>',
      /* Roof Flange Seams */
      '    <line x1="340" y1="118" x2="374" y2="92" stroke="#94A3B8" stroke-width="1.6" stroke-opacity="0.7"/>',
      '    <line x1="575" y1="118" x2="609" y2="92" stroke="#94A3B8" stroke-width="1.6" stroke-opacity="0.7"/>',
      '    <line x1="825" y1="118" x2="859" y2="92" stroke="#94A3B8" stroke-width="1.6" stroke-opacity="0.7"/>',
      /* Top Roof Highlight Strip */
      '    <line x1="144" y1="95" x2="1062" y2="95" stroke="#E2E8F0" stroke-width="1.1" stroke-opacity="0.35"/>',

      /* Right Side Depth Panel */
      '    <polygon points="1036,118 1068,92 1068,308 1036,332" fill="url(#ahuSideFace)" stroke="#475569" stroke-width="1.4"/>',

      /* Front Double-Wall Insulated Casing Outer Frame */
      '    <rect x="108" y="118" width="928" height="214" rx="3" fill="url(#ahuChamberBg)" stroke="url(#ahuMetalFrame)" stroke-width="3.2"/>',
      /* Inner Bevel Trim */
      '    <rect x="113" y="123" width="918" height="204" rx="2" fill="none" stroke="#334155" stroke-width="1"/>',

      /* Modular Section Bolted Flange Pillars */
      '    <rect x="336" y="118" width="8" height="214" fill="url(#ahuMetalFrame)" stroke="#1E293B" stroke-width="0.9"/>',
      '    <rect x="571" y="118" width="8" height="214" fill="url(#ahuMetalFrame)" stroke="#1E293B" stroke-width="0.9"/>',
      '    <rect x="821" y="118" width="8" height="214" fill="url(#ahuMetalFrame)" stroke="#1E293B" stroke-width="0.9"/>',
      /* Inspection Door Glare & Handles on Each Section */
      '    <rect x="120" y="126" width="210" height="198" rx="3" fill="url(#ahuGlassGlare)" stroke="#334155" stroke-width="0.9" stroke-opacity="0.7"/>',
      '    <rect x="350" y="126" width="215" height="198" rx="3" fill="url(#ahuGlassGlare)" stroke="#334155" stroke-width="0.9" stroke-opacity="0.7"/>',
      '    <rect x="585" y="126" width="230" height="198" rx="3" fill="url(#ahuGlassGlare)" stroke="#334155" stroke-width="0.9" stroke-opacity="0.7"/>',
      '    <rect x="835" y="126" width="192" height="198" rx="3" fill="url(#ahuGlassGlare)" stroke="#334155" stroke-width="0.9" stroke-opacity="0.7"/>',
      /* Door Latches */
      '    <rect x="322" y="212" width="5" height="20" rx="2" fill="#94A3B8"/><rect x="556" y="212" width="5" height="20" rx="2" fill="#94A3B8"/>',
      '    <rect x="806" y="212" width="5" height="20" rx="2" fill="#94A3B8"/><rect x="1018" y="212" width="5" height="20" rx="2" fill="#94A3B8"/>',

      /* Section Top Labels on Roof */
      '    <text x="234" y="109" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">01 · 回风段 RETURN</text>',
      '    <text x="468" y="109" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">02 · 表冷段 COOLING COIL</text>',
      '    <text x="710" y="109" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">03 · 送风段 SUPPLY FAN</text>',
      '    <text x="942" y="109" text-anchor="middle" fill="#E2E8F0" font-size="11" font-weight="700">04 · 高效过滤段 HEPA</text>',

      /* Left 3D Intake Air Duct + Flange */
      '    <polygon points="20,182 34,172 108,172 108,182" fill="url(#ahuTopFace)" stroke="#64748B" stroke-width="1"/>',
      '    <rect x="20" y="182" width="88" height="72" rx="2" fill="url(#ahuDuctMetal)" stroke="#64748B" stroke-width="1.5"/>',
      '    <rect x="101" y="176" width="7" height="84" rx="1.5" fill="url(#ahuMetalFrame)" stroke="#1E293B" stroke-width="1"/>',
      '    <text x="62" y="166" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">回风进风</text>',
      '    <line data-bind="flow-return-1" class="scada-flow-line" x1="28" y1="205" x2="96" y2="205" stroke="#38BDF8" stroke-width="2.6" marker-end="url(#scArrowCyan)"/>',
      '    <line data-bind="flow-return-2" class="scada-flow-line" x1="28" y1="230" x2="96" y2="230" stroke="#38BDF8" stroke-width="2.6" marker-end="url(#scArrowCyan)"/>',

      /* Internal Airflow Streamlines */
      '    <line data-bind="flow-mid-1" class="scada-flow-line" x1="292" y1="216" x2="404" y2="216" stroke="#38BDF8" stroke-width="2.4" marker-end="url(#scArrowCyan)"/>',
      '    <line data-bind="flow-mid-2" class="scada-flow-line" x1="518" y1="216" x2="626" y2="216" stroke="#38BDF8" stroke-width="2.4" marker-end="url(#scArrowCyan)"/>',
      '    <line data-bind="flow-mid-3" class="scada-flow-line" x1="764" y1="216" x2="880" y2="216" stroke="#38BDF8" stroke-width="2.4" marker-end="url(#scArrowCyan)"/>',

      /* Right 3D Supply Outlet Duct + Flange */
      '    <polygon points="1068,176 1082,166 1162,166 1162,176" fill="url(#ahuTopFace)" stroke="#64748B" stroke-width="1"/>',
      '    <rect x="1068" y="176" width="94" height="76" rx="2" fill="url(#ahuDuctMetal)" stroke="#64748B" stroke-width="1.5"/>',
      '    <rect x="1066" y="170" width="7" height="88" rx="1.5" fill="url(#ahuMetalFrame)" stroke="#1E293B" stroke-width="1"/>',
      '    <text x="1116" y="160" text-anchor="middle" fill="var(--sc-cyan)" font-size="11.5" font-weight="700">洁净送风</text>',
      '    <line data-bind="flow-supply-1" class="scada-flow-line" x1="1078" y1="200" x2="1152" y2="200" stroke="#38BDF8" stroke-width="2.6" marker-end="url(#scArrowCyan)"/>',
      '    <line data-bind="flow-supply-2" class="scada-flow-line" x1="1078" y1="226" x2="1152" y2="226" stroke="#38BDF8" stroke-width="2.6" marker-end="url(#scArrowCyan)"/>',
      '  </g>',

      /* ---- Section 1: 2.5D Volute Return Fan + Motor + VFD ---- */
      '  <g id="sec-return-fan">',
      '    <g class="scada-ctrl-hit" data-role="rf_cmd" role="button" tabindex="0" pointer-events="all">',
      /* Fan Base Pedestal & Side Motor */
      '      <rect x="174" y="252" width="96" height="8" rx="2" fill="url(#ahuBaseRail)" stroke="#475569" stroke-width="1"/>',
      '      <rect x="256" y="218" width="28" height="28" rx="4" fill="url(#ahuMotorCyl)" stroke="#475569" stroke-width="1.1"/>',
      '      <line x1="262" y1="220" x2="262" y2="244" stroke="#1E293B" stroke-width="1.2"/>',
      '      <line x1="268" y1="220" x2="268" y2="244" stroke="#1E293B" stroke-width="1.2"/>',
      '      <line x1="274" y1="220" x2="274" y2="244" stroke="#1E293B" stroke-width="1.2"/>',
      /* Volute Discharge Neck */
      '      <path d="M222 166 L268 166 L268 192 L248 198 Z" fill="url(#ahuMotorCyl)" stroke="#64748B" stroke-width="1.3"/>',
      /* Volute Housing Ring */
      '      <circle class="scada-ctrl-box" data-bind="rf-ring" cx="222" cy="212" r="46" fill="url(#ahuVoluteGrad)" stroke="var(--sc-green)" stroke-width="2.8"/>',
      '      <circle cx="222" cy="212" r="37" fill="#090F1C" stroke="#475569" stroke-width="1.4"/>',
      buildFanImpeller(222, 212, 33, "rf-impeller", "ahuBladeCyan", "#7DD3FC"),
      '      <text data-bind="rf-status-txt" x="222" y="275" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">回风机 · 运行</text>',
      '    </g>',

      /* RF Local/Remote Capsule */
      '    <rect data-bind="rf-rem-bg" x="182" y="132" width="80" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="rf-rem-txt" x="222" y="147" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">远程 REMOTE</text>',

      /* RF VFD Clickable Card */
      '    <g class="scada-ctrl-hit" data-role="rf_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="150" y="286" width="144" height="38" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.3"/>',
      '      <text x="160" y="301" fill="var(--sc-text-sub)" font-size="10.5" font-weight="600">回风变频 VFD</text>',
      '      <text data-bind="rf-freq-fb" class="scada-num" x="284" y="303" text-anchor="end" fill="var(--sc-cyan)" font-size="13.5" font-weight="700">36.0 Hz</text>',
      '      <text x="160" y="317" fill="var(--sc-text-dim)" font-size="10">频率设定 SP</text>',
      '      <text data-bind="rf-freq-sp" class="scada-num" x="284" y="317" text-anchor="end" fill="var(--sc-text)" font-size="11.5" font-weight="700">36.0 Hz</text>',
      '    </g>',
      '  </g>',

      /* ---- Section 2: 2.5D Finned Copper Cooling Coil + 3D Chilled Water Pipes + Motorized Valve ---- */
      '  <g id="sec-cooling-coil">',
      /* 3D Coil Casing Frame & Condensate Drain Pan */
      '    <polygon points="410,146 422,138 512,138 502,146" fill="url(#ahuTopFace)" stroke="#64748B" stroke-width="1"/>',
      '    <rect x="410" y="146" width="92" height="148" rx="3" fill="#0B1324" stroke="url(#ahuMetalFrame)" stroke-width="2.2"/>',
      /* Dense Aluminum Cooling Fins */
      '    <g stroke="#64748B" stroke-opacity="0.65" stroke-width="1.3">',
      '      <line x1="420" y1="150" x2="420" y2="290"/><line x1="428" y1="150" x2="428" y2="290"/>',
      '      <line x1="436" y1="150" x2="436" y2="290"/><line x1="444" y1="150" x2="444" y2="290"/>',
      '      <line x1="452" y1="150" x2="452" y2="290"/><line x1="460" y1="150" x2="460" y2="290"/>',
      '      <line x1="468" y1="150" x2="468" y2="290"/><line x1="476" y1="150" x2="476" y2="290"/>',
      '      <line x1="484" y1="150" x2="484" y2="290"/><line x1="492" y1="150" x2="492" y2="290"/>',
      '    </g>',
      /* 3D Serpentine Copper Tubes with U-Bends */
      '    <g fill="none" stroke="url(#ahuCopperCoil)" stroke-width="4.2" stroke-linecap="round" stroke-linejoin="round">',
      '      <path d="M416 164 H496 C504 164 504 184 496 184 H416 C408 184 408 204 416 204 H496 C504 204 504 224 496 224 H416 C408 224 408 244 416 244 H496 C504 244 504 264 496 264 H416 C408 264 408 282 416 282 H496"/>',
      '    </g>',
      '    <g fill="none" stroke="#FEF3C7" stroke-opacity="0.45" stroke-width="1.2">',
      '      <path d="M418 162.5 H494 M418 182.5 H494 M418 202.5 H494 M418 222.5 H494 M418 242.5 H494 M418 262.5 H494 M418 280.5 H494"/>',
      '    </g>',
      /* Condensate Pan under Coil */
      '    <polygon points="404,294 508,294 500,305 412,305" fill="url(#ahuBaseRail)" stroke="#38BDF8" stroke-opacity="0.6" stroke-width="1"/>',
      '    <text x="456" y="134" text-anchor="middle" fill="#38BDF8" font-size="11" font-weight="700">铜管翅片表冷盘管</text>',

      /* 3D Chilled Water Supply & Return Heavy Pipes + Flanges */
      '    <path d="M438 304 L438 390 L492 390" fill="none" stroke="#082F49" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <path d="M438 304 L438 390 L492 390" fill="none" stroke="url(#ahuPipeChwH)" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <path data-bind="flow-cw-supply" class="scada-flow-line" d="M438 304 L438 390 L492 390" fill="none" stroke="#BAE6FD" stroke-width="2.8" stroke-linecap="round"/>',
      /* Pipe Flanges */
      '    <rect x="430" y="330" width="16" height="5" rx="1.5" fill="url(#ahuMetalFrame)" stroke="#0F172A" stroke-width="0.8"/>',
      '    <rect x="470" y="328" width="16" height="5" rx="1.5" fill="url(#ahuMetalFrame)" stroke="#0F172A" stroke-width="0.8"/>',

      '    <path d="M478 304 L478 354 L554 354" fill="none" stroke="#172554" stroke-width="9.5" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <path d="M478 304 L478 354 L554 354" fill="none" stroke="url(#ahuPipeRetH)" stroke-width="6.8" stroke-linecap="round" stroke-linejoin="round"/>',
      '    <text x="424" y="378" text-anchor="end" fill="var(--sc-text-sub)" font-size="11" font-weight="600">冷冻供水</text>',
      '    <text x="560" y="358" fill="var(--sc-text-sub)" font-size="11" font-weight="600">冷冻回水</text>',

      /* 3D Motorized Modulating Water Valve (Clickable) */
      '    <g class="scada-ctrl-hit" data-role="cw_valve_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="488" y="362" width="136" height="58" rx="7" fill="var(--sc-panel)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      /* 3D Valve Body + Actuator Head */
      '      <rect x="506" y="366" width="24" height="12" rx="3" fill="url(#ahuActuator)" stroke="#7DD3FC" stroke-width="0.9"/>',
      '      <rect x="515.5" y="378" width="5" height="10" fill="url(#ahuMetalFrame)"/>',
      '      <polygon points="498,382 518,392 498,402" fill="url(#ahuPipeChwH)" stroke="#7DD3FC" stroke-width="0.9"/>',
      '      <polygon points="538,382 518,392 538,402" fill="url(#ahuPipeChwH)" stroke="#7DD3FC" stroke-width="0.9"/>',
      '      <circle cx="518" cy="392" r="4.5" fill="url(#ahuSteelHub)" stroke="#38BDF8" stroke-width="1"/>',
      '      <text x="546" y="379" fill="var(--sc-text-sub)" font-size="10.5" font-weight="600">电动冷水阀</text>',
      '      <text data-bind="cw-valve-fb" class="scada-num" x="616" y="396" text-anchor="end" fill="var(--sc-cyan)" font-size="14.5" font-weight="700">46.0%</text>',
      /* Valve Progress Bar */
      '      <rect x="498" y="406" width="116" height="7" rx="3.5" fill="var(--sc-bg)"/>',
      '      <rect data-bind="cw-valve-bar" x="498" y="406" width="53" height="7" rx="3.5" fill="var(--sc-cyan)"/>',
      '    </g>',

      /* Valve Manual Override Badge */
      '    <g data-bind="valve-manual-badge" style="display:none">',
      '      <rect x="632" y="376" width="96" height="26" rx="13" fill="var(--sc-amber-soft)" stroke="var(--sc-amber)" stroke-width="1.4"/>',
      '      <text x="680" y="393" text-anchor="middle" fill="var(--sc-amber)" font-size="11.5" font-weight="700">✋ 手动覆写</text>',
      '    </g>',

      /* PID Control Dashed Loop */
      '    <path data-bind="pid-loop-line" d="M 946 446 L 946 426 L 556 426 L 556 420" fill="none" stroke="var(--sc-cyan)" stroke-width="1.8" stroke-dasharray="6 4" marker-end="url(#scArrowCyan)"/>',
      '    <rect data-bind="pid-pill-bg" x="740" y="414" width="106" height="22" rx="11" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="pid-pill-txt" x="793" y="429" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">PID 温控回路</text>',
      '  </g>',

      /* ---- Section 3: 2.5D Volute Supply Fan + Motor + VFD ---- */
      '  <g id="sec-supply-fan">',
      '    <g class="scada-ctrl-hit" data-role="sf_cmd" role="button" tabindex="0" pointer-events="all">',
      /* Fan Base Pedestal & Side Motor */
      '      <rect x="650" y="252" width="96" height="8" rx="2" fill="url(#ahuBaseRail)" stroke="#475569" stroke-width="1"/>',
      '      <rect x="732" y="218" width="28" height="28" rx="4" fill="url(#ahuMotorCyl)" stroke="#475569" stroke-width="1.1"/>',
      '      <line x1="738" y1="220" x2="738" y2="244" stroke="#1E293B" stroke-width="1.2"/>',
      '      <line x1="744" y1="220" x2="744" y2="244" stroke="#1E293B" stroke-width="1.2"/>',
      '      <line x1="750" y1="220" x2="750" y2="244" stroke="#1E293B" stroke-width="1.2"/>',
      /* Volute Discharge Neck */
      '      <path d="M698 166 L744 166 L744 192 L724 198 Z" fill="url(#ahuMotorCyl)" stroke="#64748B" stroke-width="1.3"/>',
      /* Volute Housing Ring */
      '      <circle class="scada-ctrl-box" data-bind="sf-ring" cx="698" cy="212" r="46" fill="url(#ahuVoluteGrad)" stroke="var(--sc-green)" stroke-width="2.8"/>',
      '      <circle cx="698" cy="212" r="37" fill="#090F1C" stroke="#475569" stroke-width="1.4"/>',
      buildFanImpeller(698, 212, 33, "sf-impeller", "ahuBladeGreen", "#86EFAC"),
      '      <text data-bind="sf-status-txt" x="698" y="275" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">送风机 · 运行</text>',
      '    </g>',

      /* SF Local/Remote Capsule */
      '    <rect data-bind="sf-rem-bg" x="658" y="132" width="80" height="22" rx="11" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="sf-rem-txt" x="698" y="147" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">远程 REMOTE</text>',

      /* SF VFD Clickable Card */
      '    <g class="scada-ctrl-hit" data-role="sf_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="626" y="286" width="144" height="38" rx="6" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.3"/>',
      '      <text x="636" y="301" fill="var(--sc-text-sub)" font-size="10.5" font-weight="600">送风变频 VFD</text>',
      '      <text data-bind="sf-freq-fb" class="scada-num" x="760" y="303" text-anchor="end" fill="var(--sc-green)" font-size="13.5" font-weight="700">42.0 Hz</text>',
      '      <text x="636" y="317" fill="var(--sc-text-dim)" font-size="10">频率设定 SP</text>',
      '      <text data-bind="sf-freq-sp" class="scada-num" x="760" y="317" text-anchor="end" fill="var(--sc-text)" font-size="11.5" font-weight="700">42.0 Hz</text>',
      '    </g>',
      '  </g>',

      /* ---- Section 4: 2.5D V-Bank Pleated HEPA Filter + Differential Pressure ---- */
      '  <g id="sec-hepa">',
      '    <polygon points="894,144 904,137 972,137 962,144" fill="url(#ahuTopFace)" stroke="#64748B" stroke-width="1"/>',
      '    <rect x="894" y="144" width="68" height="148" rx="3" fill="#0B1324" stroke="url(#ahuMetalFrame)" stroke-width="2.2"/>',
      /* 3D V-Bank Shaded Pleats */
      '    <polygon points="900,150 956,166 900,182" fill="#334155" fill-opacity="0.72"/>',
      '    <polygon points="900,182 956,198 900,214" fill="#334155" fill-opacity="0.72"/>',
      '    <polygon points="900,214 956,230 900,246" fill="#334155" fill-opacity="0.72"/>',
      '    <polygon points="900,246 956,262 900,278" fill="#334155" fill-opacity="0.72"/>',
      '    <path d="M900 150 L956 166 L900 182 L956 198 L900 214 L956 230 L900 246 L956 262 L900 278" fill="none" stroke="#CBD5E1" stroke-width="2.2" stroke-linejoin="round"/>',
      '    <path d="M904 156 L950 166 L904 176 M904 188 L950 198 L904 208 M904 220 L950 230 L904 240 M904 252 L950 262 L904 272" fill="none" stroke="#38BDF8" stroke-opacity="0.45" stroke-width="1"/>',
      '    <text x="928" y="134" text-anchor="middle" fill="#CBD5E1" font-size="11" font-weight="700">HEPA H13 高效滤网</text>',

      /* HEPA DP Bar & Value */
      '    <rect x="854" y="298" width="150" height="26" rx="5" fill="var(--sc-card-svg)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="862" y="310" fill="var(--sc-text-sub)" font-size="10" font-weight="600">高效压差</text>',
      '    <text data-bind="hepa-dp-val" class="scada-num" x="996" y="311" text-anchor="end" fill="var(--sc-amber)" font-size="12" font-weight="700">245.0 Pa</text>',
      '    <rect x="862" y="315" width="134" height="5" rx="2.5" fill="var(--sc-bg)"/>',
      '    <rect data-bind="hepa-dp-bar" x="862" y="315" width="94" height="5" rx="2.5" fill="var(--sc-amber)"/>',
      '  </g>',

      /* ---- Bottom Telemetry & Setpoint Cards (Row at y=446..554) ---- */
      '  <g id="ahu-telemetry-strip">',

      /* Card 1: Supply Temp + 1h Sparkline */
      '    <rect x="16" y="446" width="234" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="30" y="468" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">送风温度 SUPPLY TEMP</text>',
      '    <text data-bind="supply-temp" class="scada-num" x="30" y="502" fill="var(--sc-cyan)" font-size="28" font-weight="700">21.8</text>',
      '    <text x="108" y="500" fill="var(--sc-text-sub)" font-size="13.5" font-weight="600">℃</text>',
      '    <text x="236" y="468" text-anchor="end" fill="var(--sc-text-dim)" font-size="10.5">近1h趋势</text>',
      '    <path data-bind="spark-temp-area" d="" fill="url(#scSparkCyan)"/>',
      '    <path data-bind="spark-temp-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="2" stroke-linecap="round"/>',

      /* Card 2: Supply RH + 1h Sparkline */
      '    <rect x="262" y="446" width="234" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="276" y="468" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">送风湿度 SUPPLY RH</text>',
      '    <text data-bind="supply-rh" class="scada-num" x="276" y="502" fill="var(--sc-green)" font-size="28" font-weight="700">48.5</text>',
      '    <text x="354" y="500" fill="var(--sc-text-sub)" font-size="13.5" font-weight="600">%</text>',
      '    <text x="482" y="468" text-anchor="end" fill="var(--sc-text-dim)" font-size="10.5">近1h趋势</text>',
      '    <path data-bind="spark-rh-area" d="" fill="url(#scSparkGreen)"/>',
      '    <path data-bind="spark-rh-line" d="" fill="none" stroke="var(--sc-green)" stroke-width="2" stroke-linecap="round"/>',

      /* Card 3: Room DP + Return Temp/RH */
      '    <rect x="508" y="446" width="246" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="522" y="468" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">洁净区压差 ROOM ΔP</text>',
      '    <text data-bind="room-dp" class="scada-num" x="522" y="498" fill="var(--sc-text)" font-size="24" font-weight="700">18.5</text>',
      '    <text x="584" y="496" fill="var(--sc-text-sub)" font-size="12.5" font-weight="600">Pa</text>',
      '    <path data-bind="spark-dp-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="1.8"/>',
      '    <line x1="522" y1="512" x2="740" y2="512" stroke="var(--sc-border)" stroke-width="1.1"/>',
      '    <text x="522" y="532" fill="var(--sc-text-sub)" font-size="11.5">回风温度</text>',
      '    <text data-bind="return-temp" class="scada-num" x="626" y="532" text-anchor="end" fill="var(--sc-text)" font-size="12.5" font-weight="700">25.2 ℃</text>',
      '    <text x="644" y="532" fill="var(--sc-text-sub)" font-size="11.5">回风湿度</text>',
      '    <text data-bind="return-rh" class="scada-num" x="740" y="532" text-anchor="end" fill="var(--sc-text)" font-size="12.5" font-weight="700">53.0 %</text>',

      /* Card 4: Interactive Control Setpoints & Mode */
      '    <g class="scada-ctrl-hit" data-role="temp_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="766" y="446" width="128" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      '      <text x="780" y="468" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">温度设定 SP</text>',
      '      <text data-bind="temp-sp" class="scada-num" x="830" y="504" text-anchor="middle" fill="var(--sc-cyan)" font-size="24" font-weight="700">22.0 ℃</text>',
      '      <rect x="784" y="520" width="92" height="24" rx="12" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '      <text x="830" y="536" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">⚙ 点击设置</text>',
      '    </g>',

      '    <g class="scada-ctrl-hit" data-role="rh_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="904" y="446" width="124" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      '      <text x="918" y="468" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">湿度设定 SP</text>',
      '      <text data-bind="rh-sp" class="scada-num" x="966" y="504" text-anchor="middle" fill="var(--sc-green)" font-size="24" font-weight="700">50.0 %</text>',
      '      <rect x="920" y="520" width="92" height="24" rx="12" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '      <text x="966" y="536" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">⚙ 点击设置</text>',
      '    </g>',

      '    <g class="scada-ctrl-hit" data-role="mode_auto" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" data-bind="mode-card-bg" x="1038" y="446" width="126" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      '      <text x="1052" y="468" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">控制模式 MODE</text>',
      '      <text data-bind="mode-card-val" x="1101" y="504" text-anchor="middle" fill="var(--sc-cyan)" font-size="18" font-weight="700">自动 PID</text>',
      '      <rect x="1055" y="520" width="92" height="24" rx="12" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '      <text x="1101" y="536" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">⚙ 切换模式</text>',
      '    </g>',

      '  </g>',
      '</svg>'
    ].join("\n");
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

  function update(container, deviceData) {
    if (!container || !deviceData) return;
    var svg = container.querySelector(".scada-ahu-svg");
    if (!svg) return;

    var dev = deviceData.device || {};
    var pts = deviceData.points || {};
    var sparks = deviceData.sparklines || {};

    setText(svg, "dev-name", dev.name || "A-AHU-203");
    var loc = ((dev.building_name || dev.building_code || "A栋") + " · " + (dev.floor_no || "2F") + " 洁净空调机组 · 2.5D 工业数字孪生");
    setText(svg, "dev-loc", loc);
    setAttr(svg, "online-dot", "fill", dev.online === false ? "var(--sc-red)" : "var(--sc-green)");

    /* Return Fan */
    var rfRun = numVal(pts, "rf_run", 0) >= 0.5;
    var rfFault = numVal(pts, "rf_fault", 0) >= 0.5;
    var rfRemote = numVal(pts, "rf_remote", 1) >= 0.5;
    var rfColor = rfFault ? "var(--sc-red)" : (rfRun ? "var(--sc-green)" : "var(--sc-slate)");
    setAttr(svg, "rf-ring", "stroke", rfColor);
    setAttr(svg, "rf-impeller", "data-running", (rfRun && !rfFault) ? "1" : "0");
    setText(svg, "rf-status-txt", rfFault ? "回风机 · 故障" : (rfRun ? "回风机 · 运行" : "回风机 · 停机"));
    setAttr(svg, "rf-status-txt", "fill", rfColor);
    setText(svg, "rf-rem-txt", rfRemote ? "远程 REMOTE" : "本地 LOCAL");
    setAttr(svg, "rf-rem-txt", "fill", rfRemote ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "rf-rem-bg", "fill", rfRemote ? "var(--sc-cyan-soft)" : "var(--sc-amber-soft)");
    setAttr(svg, "rf-rem-bg", "stroke", rfRemote ? "var(--sc-cyan)" : "var(--sc-amber)");
    setText(svg, "rf-freq-fb", fmtVal(pts.rf_freq_fb, "--") + " Hz");
    setText(svg, "rf-freq-sp", fmtVal(pts.rf_freq_sp, "--") + " Hz");

    /* Supply Fan */
    var sfRun = numVal(pts, "sf_run", 0) >= 0.5;
    var sfFault = numVal(pts, "sf_fault", 0) >= 0.5;
    var sfRemote = numVal(pts, "sf_remote", 1) >= 0.5;
    var sfColor = sfFault ? "var(--sc-red)" : (sfRun ? "var(--sc-green)" : "var(--sc-slate)");
    setAttr(svg, "sf-ring", "stroke", sfColor);
    setAttr(svg, "sf-impeller", "data-running", (sfRun && !sfFault) ? "1" : "0");
    setText(svg, "sf-status-txt", sfFault ? "送风机 · 故障" : (sfRun ? "送风机 · 运行" : "送风机 · 停机"));
    setAttr(svg, "sf-status-txt", "fill", sfColor);
    setText(svg, "sf-rem-txt", sfRemote ? "远程 REMOTE" : "本地 LOCAL");
    setAttr(svg, "sf-rem-txt", "fill", sfRemote ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "sf-rem-bg", "fill", sfRemote ? "var(--sc-cyan-soft)" : "var(--sc-amber-soft)");
    setAttr(svg, "sf-rem-bg", "stroke", sfRemote ? "var(--sc-cyan)" : "var(--sc-amber)");
    setText(svg, "sf-freq-fb", fmtVal(pts.sf_freq_fb, "--") + " Hz");
    setText(svg, "sf-freq-sp", fmtVal(pts.sf_freq_sp, "--") + " Hz");

    /* Airflow Animations */
    setAttr(svg, "flow-return-1", "data-active", rfRun ? "1" : "0");
    setAttr(svg, "flow-return-2", "data-active", rfRun ? "1" : "0");
    setAttr(svg, "flow-mid-1", "data-active", (rfRun || sfRun) ? "1" : "0");
    setAttr(svg, "flow-mid-2", "data-active", sfRun ? "1" : "0");
    setAttr(svg, "flow-mid-3", "data-active", sfRun ? "1" : "0");
    setAttr(svg, "flow-supply-1", "data-active", sfRun ? "1" : "0");
    setAttr(svg, "flow-supply-2", "data-active", sfRun ? "1" : "0");

    /* Chilled Water Valve */
    var cwVal = Math.max(0, Math.min(100, numVal(pts, "cw_valve_fb", 0)));
    setText(svg, "cw-valve-fb", fmtVal(pts.cw_valve_fb, "--") + "%");
    setAttr(svg, "cw-valve-bar", "width", ((cwVal / 100) * 116).toFixed(1));
    setAttr(svg, "flow-cw-supply", "data-active", cwVal > 1.0 ? "1" : "0");

    /* Auto / Manual Mode Override */
    var isAuto = numVal(pts, "mode_auto", 1) >= 0.5;
    setStyle(svg, "header-manual-badge", "display", isAuto ? "none" : "inline");
    setStyle(svg, "header-auto-badge", "display", isAuto ? "inline" : "none");
    setStyle(svg, "valve-manual-badge", "display", isAuto ? "none" : "inline");
    setAttr(svg, "pid-loop-line", "stroke", isAuto ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "pid-loop-line", "marker-end", isAuto ? "url(#scArrowCyan)" : "url(#scArrowAmber)");
    setAttr(svg, "pid-pill-bg", "stroke", isAuto ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "pid-pill-txt", "fill", isAuto ? "var(--sc-cyan)" : "var(--sc-amber)");
    setText(svg, "pid-pill-txt", isAuto ? "PID 温控回路" : "PID 旁路 · 手动");
    setText(svg, "mode-card-val", isAuto ? "自动 PID" : "✋ 手动覆写");
    setAttr(svg, "mode-card-val", "fill", isAuto ? "var(--sc-cyan)" : "var(--sc-amber)");
    setAttr(svg, "mode-card-bg", "stroke", isAuto ? "var(--sc-cyan)" : "var(--sc-amber)");

    /* Freeze Protection */
    var freezeOn = numVal(pts, "freeze_alarm", 0) >= 0.5;
    setAttr(svg, "freeze-dot", "fill", freezeOn ? "var(--sc-red)" : "var(--sc-green)");
    setAttr(svg, "freeze-bg", "stroke", freezeOn ? "var(--sc-red)" : "var(--sc-border-strong)");
    setAttr(svg, "freeze-text", "fill", freezeOn ? "var(--sc-red)" : "var(--sc-text)");
    setText(svg, "freeze-text", freezeOn ? "防冻报警: 触发!" : "防冻开关: 正常");

    /* HEPA Filter DP */
    var hepaDp = numVal(pts, "hepa_dp", 0);
    var hepaColor = hepaDp >= 300 ? "var(--sc-red)" : (hepaDp >= 240 ? "var(--sc-amber)" : "var(--sc-cyan)");
    var hepaRatio = Math.max(0, Math.min(1, hepaDp / 350));
    setText(svg, "hepa-dp-val", fmtVal(pts.hepa_dp, "--") + " Pa");
    setAttr(svg, "hepa-dp-val", "fill", hepaColor);
    setAttr(svg, "hepa-dp-bar", "fill", hepaColor);
    setAttr(svg, "hepa-dp-bar", "width", (hepaRatio * 134).toFixed(1));

    /* Monitoring Readouts & Setpoints */
    setText(svg, "supply-temp", fmtVal(pts.supply_temp, "--"));
    setText(svg, "supply-rh", fmtVal(pts.supply_rh, "--"));
    setText(svg, "room-dp", fmtVal(pts.room_dp, "--"));
    setText(svg, "return-temp", fmtVal(pts.return_temp, "--") + " ℃");
    setText(svg, "return-rh", fmtVal(pts.return_rh, "--") + " %");
    setText(svg, "temp-sp", fmtVal(pts.temp_sp, "--") + " ℃");
    setText(svg, "rh-sp", fmtVal(pts.rh_sp, "--") + " %");

    /* Sparklines (1h mini trends) */
    var spTemp = buildSparklinePath(sparks.supply_temp, 30, 514, 206, 30);
    setAttr(svg, "spark-temp-line", "d", spTemp.line);
    setAttr(svg, "spark-temp-area", "d", spTemp.area);

    var spRh = buildSparklinePath(sparks.supply_rh, 276, 514, 206, 30);
    setAttr(svg, "spark-rh-line", "d", spRh.line);
    setAttr(svg, "spark-rh-area", "d", spRh.area);

    var spDp = buildSparklinePath(sparks.room_dp, 636, 474, 104, 26);
    setAttr(svg, "spark-dp-line", "d", spDp.line);

    /* Store latest points reference for click handler */
    container._qecsLatestData = deviceData;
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

  function findCtrlHit(target, stopAt) {
    var cur = target;
    while (cur && cur !== stopAt) {
      if (cur.getAttribute && cur.getAttribute("data-role") && cur.classList && cur.classList.contains("scada-ctrl-hit")) {
        return cur;
      }
      cur = cur.parentNode;
    }
    return null;
  }

  function render(container, deviceData, onSelectControl) {
    if (!container) return;
    container.innerHTML = svgTemplate();
    container._qecsLatestData = deviceData;
    container._qecsOnSelectControl = onSelectControl;

    if (!container._qecsDelegatedBound) {
      container._qecsDelegatedBound = true;
      var activate = function (ev) {
        var hit = findCtrlHit(ev.target, container);
        if (!hit) return;
        var role = hit.getAttribute("data-role");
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
          var hit = findCtrlHit(ev.target, container);
          if (hit) {
            ev.preventDefault();
            activate(ev);
          }
        }
      });
    }

    update(container, deviceData);
  }

  window.QecsAhuSvg = {
    render: render,
    update: update
  };
})();
