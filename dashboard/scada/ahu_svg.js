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
      '<svg class="scada-ahu-svg" viewBox="0 0 1200 568" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="A-AHU-203 洁净空调机组工艺流程图">',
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

      /* 3D Stage Seamless Edge Feathering & Glass HUD Gradients */
      '    <linearGradient id="ahuHudGlass" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#111F38" stop-opacity="0.88"/>',
      '      <stop offset="100%" stop-color="#081020" stop-opacity="0.93"/>',
      '    </linearGradient>',
      '    <radialGradient id="ahuStageVignette" cx="50%" cy="50%" r="54%">',
      '      <stop offset="56%" stop-color="#0B1220" stop-opacity="0"/>',
      '      <stop offset="86%" stop-color="#0B1220" stop-opacity="0.62"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="0.98"/>',
      '    </radialGradient>',
      '    <linearGradient id="ahuFadeL" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="1"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="0"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuFadeR" x1="0" y1="0" x2="1" y2="0">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="0"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="1"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuFadeT" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="1"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="0"/>',
      '    </linearGradient>',
      '    <linearGradient id="ahuFadeB" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#0B1220" stop-opacity="0"/>',
      '      <stop offset="100%" stop-color="#0B1220" stop-opacity="1"/>',
      '    </linearGradient>',
      '    <clipPath id="ahuStageClip">',
      '      <rect x="16" y="64" width="1168" height="368" rx="10"/>',
      '    </clipPath>',

      /* Drop Shadow & HUD Glow Filters */
      '    <filter id="ahuDropShadow" x="-10%" y="-10%" width="125%" height="130%">',
      '      <feDropShadow dx="0" dy="6" stdDeviation="6" flood-color="#020617" flood-opacity="0.45"/>',
      '    </filter>',
      '    <filter id="ahuGlowCyan" x="-40%" y="-40%" width="180%" height="180%">',
      '      <feGaussianBlur stdDeviation="3.2" result="blur"/>',
      '      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>',
      '    </filter>',
      '    <filter id="ahuGlowAmber" x="-40%" y="-40%" width="180%" height="180%">',
      '      <feGaussianBlur stdDeviation="3.2" result="blur"/>',
      '      <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>',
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
      '    <rect x="16" y="12" width="1168" height="48" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <circle data-bind="online-dot" cx="38" cy="36" r="6" fill="var(--sc-green)"/>',
      '    <text data-bind="dev-name" x="54" y="34" fill="var(--sc-text)" font-size="16" font-weight="700">A-AHU-203</text>',
      '    <text data-bind="dev-loc" x="54" y="50" fill="var(--sc-text-sub)" font-size="11.5">A栋 · 2F 洁净空调机组 · 3D 工业数字孪生画面</text>',

      /* Manual Override Banner in Header */
      '    <g data-bind="header-manual-badge" style="display:none">',
      '      <rect x="448" y="21" width="176" height="30" rx="15" fill="var(--sc-amber-soft)" stroke="var(--sc-amber)" stroke-width="1.5"/>',
      '      <text x="536" y="40" text-anchor="middle" fill="var(--sc-amber)" font-size="12" font-weight="700">✋ 手动覆写 · MANUAL</text>',
      '    </g>',

      /* Auto Mode Pill in Header */
      '    <g data-bind="header-auto-badge">',
      '      <rect x="448" y="21" width="176" height="30" rx="15" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '      <text x="536" y="40" text-anchor="middle" fill="var(--sc-cyan)" font-size="12" font-weight="700">● 自动 PID 联控中</text>',
      '    </g>',

      /* Freeze Switch Status Pill */
      '    <g data-bind="freeze-pill">',
      '      <rect data-bind="freeze-bg" x="644" y="22" width="132" height="28" rx="6" fill="var(--sc-panel-2)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '      <circle data-bind="freeze-dot" cx="660" cy="36" r="4.5" fill="var(--sc-green)"/>',
      '      <text data-bind="freeze-text" x="672" y="40" fill="var(--sc-text)" font-size="11.5" font-weight="600">防冻开关: 正常</text>',
      '    </g>',

      '    <text x="1168" y="40" text-anchor="end" fill="var(--sc-text-sub)" font-size="11.5">点击风机 / 变频器 / 水阀 / 设定值打开 L4 控制抽屉</text>',
      '  </g>',

      /* ---- Central 3D Digital Twin Stage (x=16, y=64, w=1168, h=368, seamless #0B1220) ---- */
      '  <g id="ahu-stage-3d">',
      '    <rect x="16" y="64" width="1168" height="368" rx="10" fill="#0B1220" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <g clip-path="url(#ahuStageClip)">',
      /* Subtle Digital Twin Floor Horizon & Tech Grid */
      '      <g stroke="#38BDF8" stroke-opacity="0.06" stroke-width="1">',
      '        <line x1="16" y1="392" x2="1184" y2="392"/><line x1="16" y1="412" x2="1184" y2="412"/>',
      '        <line x1="268" y1="64" x2="268" y2="432"/><line x1="932" y1="64" x2="932" y2="432"/>',
      '      </g>',
      /* Photorealistic 3D Cutaway AHU Render Centered */
      '      <image href="/scada/assets/ahu_3d.jpg" x="210" y="68" width="780" height="356" preserveAspectRatio="xMidYMid meet"/>',
      /* Seamless Soft Edge Feathering Masks (4-edge linear fades + radial vignette) */
      '      <rect x="210" y="64" width="106" height="368" fill="url(#ahuFadeL)"/>',
      '      <rect x="884" y="64" width="106" height="368" fill="url(#ahuFadeR)"/>',
      '      <rect x="210" y="64" width="780" height="44" fill="url(#ahuFadeT)"/>',
      '      <rect x="210" y="384" width="780" height="48" fill="url(#ahuFadeB)"/>',
      '      <rect x="210" y="64" width="780" height="368" fill="url(#ahuStageVignette)"/>',
      '    </g>',

      /* Left Intake & Right Clean Supply Glowing Cyan Airflow Arrows */
      '    <g id="ahu-air-flows" filter="url(#ahuGlowCyan)">',
      '      <line x1="246" y1="224" x2="306" y2="224" stroke="#0284C7" stroke-opacity="0.45" stroke-width="7.5" stroke-linecap="round"/>',
      '      <line data-bind="flow-return-1" class="scada-flow-line" x1="246" y1="224" x2="306" y2="224" stroke="#38BDF8" stroke-width="3" stroke-linecap="round" marker-end="url(#scArrowCyan)"/>',
      '      <line x1="246" y1="252" x2="306" y2="252" stroke="#0284C7" stroke-opacity="0.45" stroke-width="7.5" stroke-linecap="round"/>',
      '      <line data-bind="flow-return-2" class="scada-flow-line" x1="246" y1="252" x2="306" y2="252" stroke="#7DD3FC" stroke-width="2.8" stroke-linecap="round" marker-end="url(#scArrowCyan)"/>',
      '      <line x1="894" y1="224" x2="954" y2="224" stroke="#0284C7" stroke-opacity="0.45" stroke-width="7.5" stroke-linecap="round"/>',
      '      <line data-bind="flow-supply-1" class="scada-flow-line" x1="894" y1="224" x2="954" y2="224" stroke="#38BDF8" stroke-width="3" stroke-linecap="round" marker-end="url(#scArrowCyan)"/>',
      '      <line x1="894" y1="252" x2="954" y2="252" stroke="#0284C7" stroke-opacity="0.45" stroke-width="7.5" stroke-linecap="round"/>',
      '      <line data-bind="flow-supply-2" class="scada-flow-line" x1="894" y1="252" x2="954" y2="252" stroke="#7DD3FC" stroke-width="2.8" stroke-linecap="round" marker-end="url(#scArrowCyan)"/>',
      '    </g>',
      '    <text x="276" y="210" text-anchor="middle" fill="#7DD3FC" font-size="10.5" font-weight="700">回风进风</text>',
      '    <text x="924" y="210" text-anchor="middle" fill="#38BDF8" font-size="10.5" font-weight="700">洁净送风</text>',

      /* Internal Subtle Airflow Streamlines Across 4 Cutaway Stages */
      '    <g id="ahu-internal-flows" opacity="0.62">',
      '      <line data-bind="flow-mid-1" class="scada-flow-line" x1="418" y1="238" x2="492" y2="238" stroke="#38BDF8" stroke-width="2.2" marker-end="url(#scArrowCyan)"/>',
      '      <line data-bind="flow-mid-2" class="scada-flow-line" x1="564" y1="238" x2="638" y2="238" stroke="#38BDF8" stroke-width="2.2" marker-end="url(#scArrowCyan)"/>',
      '      <line data-bind="flow-mid-3" class="scada-flow-line" x1="726" y1="238" x2="796" y2="238" stroke="#38BDF8" stroke-width="2.2" marker-end="url(#scArrowCyan)"/>',
      '    </g>',

      /* ---- Callout Leader Lines & Glowing Anchors (45° clean orthogonal elbows) ---- */
      /* 1. Left Anchor -> Return Fan */
      '    <g id="ahu-callout-rf">',
      '      <polyline points="384,210 326,152 242,152" fill="none" stroke="#38BDF8" stroke-opacity="0.78" stroke-width="1.6" stroke-linejoin="round"/>',
      '      <circle cx="384" cy="210" r="9" fill="#38BDF8" fill-opacity="0.22" filter="url(#ahuGlowCyan)"/>',
      '      <circle cx="384" cy="210" r="4.2" fill="#38BDF8" stroke="#E0F2FE" stroke-width="1.2"/>',
      '    </g>',
      /* 2. Bottom-Left Anchor -> Brass Motorized Chilled Water Valve + PID Control Dashed Line */
      '    <g id="ahu-callout-valve">',
      '      <polyline points="528,336 476,388 252,388" fill="none" stroke="#38BDF8" stroke-opacity="0.80" stroke-width="1.6" stroke-linejoin="round"/>',
      '      <polyline data-bind="flow-cw-supply" class="scada-flow-line" points="528,336 476,388 380,388" fill="none" stroke="#BAE6FD" stroke-width="2.4" stroke-linecap="round"/>',
      '      <path data-bind="pid-loop-line" d="M 528 336 L 476 388 L 252 388" fill="none" stroke="var(--sc-cyan)" stroke-width="1.4" stroke-dasharray="5 4" marker-end="url(#scArrowCyan)"/>',
      '      <circle cx="528" cy="336" r="9" fill="#38BDF8" fill-opacity="0.24" filter="url(#ahuGlowCyan)"/>',
      '      <circle cx="528" cy="336" r="4.2" fill="#38BDF8" stroke="#E0F2FE" stroke-width="1.2"/>',
      '    </g>',
      /* 3. Top-Right Anchor -> Supply Fan */
      '    <g id="ahu-callout-sf">',
      '      <polyline points="688,208 746,150 958,150" fill="none" stroke="#4ADE80" stroke-opacity="0.80" stroke-width="1.6" stroke-linejoin="round"/>',
      '      <circle cx="688" cy="208" r="9" fill="#4ADE80" fill-opacity="0.22" filter="url(#ahuGlowCyan)"/>',
      '      <circle cx="688" cy="208" r="4.2" fill="#4ADE80" stroke="#DCFCE7" stroke-width="1.2"/>',
      '    </g>',
      /* 4. Bottom-Right Anchor -> V-Bank HEPA Filter */
      '    <g id="ahu-callout-hepa">',
      '      <polyline points="820,296 878,354 948,354" fill="none" stroke="#FBBF24" stroke-opacity="0.82" stroke-width="1.6" stroke-linejoin="round"/>',
      '      <circle cx="820" cy="296" r="9" fill="#FBBF24" fill-opacity="0.22" filter="url(#ahuGlowAmber)"/>',
      '      <circle cx="820" cy="296" r="4.2" fill="#FBBF24" stroke="#FEF3C7" stroke-width="1.2"/>',
      '    </g>',

      /* ---- HUD 1 (Top-Left): Return Fan & VFD (Clickable: rf_cmd / rf_freq_sp) ---- */
      '    <g id="sec-return-fan" filter="url(#ahuDropShadow)">',
      '      <rect x="28" y="76" width="214" height="178" rx="9" fill="url(#ahuHudGlass)" stroke="#38BDF8" stroke-opacity="0.55" stroke-width="1.4"/>',
      '      <rect x="28" y="76" width="214" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '      <text x="40" y="94" fill="#BAE6FD" font-size="11.5" font-weight="700">01 · 回风机 RETURN</text>',
      '      <rect data-bind="rf-rem-bg" x="156" y="80" width="78" height="20" rx="10" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.1"/>',
      '      <text data-bind="rf-rem-txt" x="195" y="94" text-anchor="middle" fill="var(--sc-cyan)" font-size="9.5" font-weight="700">远程 REMOTE</text>',
      '      <line x1="38" y1="104" x2="232" y2="104" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      /* Clickable RF Run/Stop Block */
      '      <g class="scada-ctrl-hit" data-role="rf_cmd" role="button" tabindex="0" pointer-events="all">',
      '        <rect class="scada-ctrl-box" data-bind="rf-ring" x="38" y="114" width="194" height="44" rx="7" fill="rgba(15, 23, 42, 0.72)" stroke="var(--sc-green)" stroke-width="1.5"/>',
      '        <text data-bind="rf-status-txt" x="52" y="140" fill="var(--sc-green)" font-size="13.5" font-weight="700">回风机 · 运行</text>',
      '        <text x="222" y="140" text-anchor="end" fill="#38BDF8" font-size="10.5" font-weight="600">⚙ 启停</text>',
      '      </g>',
      /* Clickable RF VFD Block */
      '      <g class="scada-ctrl-hit" data-role="rf_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '        <rect class="scada-ctrl-box" x="38" y="168" width="194" height="74" rx="7" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1.2"/>',
      '        <text x="50" y="190" fill="#94A3B8" font-size="11">VFD 频率反馈</text>',
      '        <text data-bind="rf-freq-fb" class="scada-num" x="222" y="192" text-anchor="end" fill="var(--sc-cyan)" font-size="15" font-weight="700">36.0 Hz</text>',
      '        <line x1="48" y1="204" x2="222" y2="204" stroke="#1E293B" stroke-width="1"/>',
      '        <text x="50" y="226" fill="#94A3B8" font-size="11">频率设定 SP</text>',
      '        <text data-bind="rf-freq-sp" class="scada-num" x="222" y="226" text-anchor="end" fill="#F8FAFC" font-size="13" font-weight="700">36.0 Hz</text>',
      '      </g>',
      '    </g>',

      /* ---- HUD 2 (Bottom-Left): Motorized Chilled Water Valve (Clickable: cw_valve_sp) ---- */
      '    <g id="sec-cooling-coil" filter="url(#ahuDropShadow)">',
      '      <g class="scada-ctrl-hit" data-role="cw_valve_sp" role="button" tabindex="0" pointer-events="all">',
      '        <rect class="scada-ctrl-box" x="28" y="272" width="224" height="148" rx="9" fill="url(#ahuHudGlass)" stroke="#38BDF8" stroke-opacity="0.60" stroke-width="1.4"/>',
      '        <rect x="28" y="272" width="224" height="28" rx="9" fill="rgba(56, 189, 248, 0.10)"/>',
      '        <circle cx="44" cy="286" r="4.5" fill="#38BDF8"/>',
      '        <text x="56" y="290" fill="#BAE6FD" font-size="11.5" font-weight="700">02 · 电动冷水阀</text>',
      '        <text x="242" y="290" text-anchor="end" fill="#38BDF8" font-size="10" font-weight="600">⚙ 调节</text>',
      '        <line x1="38" y1="300" x2="242" y2="300" stroke="#38BDF8" stroke-opacity="0.22" stroke-width="1"/>',
      '        <text x="42" y="328" fill="#94A3B8" font-size="11.5">阀门开度反馈</text>',
      '        <text data-bind="cw-valve-fb" class="scada-num" x="240" y="330" text-anchor="end" fill="var(--sc-cyan)" font-size="20" font-weight="700">46.0%</text>',
      '        <rect x="42" y="342" width="196" height="9" rx="4.5" fill="#1E293B"/>',
      '        <rect data-bind="cw-valve-bar" x="42" y="342" width="90" height="9" rx="4.5" fill="var(--sc-cyan)"/>',
      /* Auto/Manual Status Pill inside Valve HUD */
      '        <rect data-bind="pid-pill-bg" x="42" y="368" width="114" height="26" rx="13" fill="rgba(15, 23, 42, 0.85)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '        <text data-bind="pid-pill-txt" x="99" y="385" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">PID 温控回路</text>',
      '        <g data-bind="valve-manual-badge" style="display:none">',
      '          <rect x="162" y="368" width="78" height="26" rx="13" fill="var(--sc-amber-soft)" stroke="var(--sc-amber)" stroke-width="1.3"/>',
      '          <text x="201" y="385" text-anchor="middle" fill="var(--sc-amber)" font-size="10.5" font-weight="700">✋ 手动</text>',
      '        </g>',
      '      </g>',
      '    </g>',

      /* ---- HUD 3 (Top-Right): Supply Fan & VFD (Clickable: sf_cmd / sf_freq_sp) ---- */
      '    <g id="sec-supply-fan" filter="url(#ahuDropShadow)">',
      '      <rect x="958" y="76" width="214" height="178" rx="9" fill="url(#ahuHudGlass)" stroke="#4ADE80" stroke-opacity="0.55" stroke-width="1.4"/>',
      '      <rect x="958" y="76" width="214" height="28" rx="9" fill="rgba(74, 222, 128, 0.10)"/>',
      '      <text x="970" y="94" fill="#DCFCE7" font-size="11.5" font-weight="700">03 · 送风机 SUPPLY</text>',
      '      <rect data-bind="sf-rem-bg" x="1086" y="80" width="78" height="20" rx="10" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.1"/>',
      '      <text data-bind="sf-rem-txt" x="1125" y="94" text-anchor="middle" fill="var(--sc-cyan)" font-size="9.5" font-weight="700">远程 REMOTE</text>',
      '      <line x1="968" y1="104" x2="1162" y2="104" stroke="#4ADE80" stroke-opacity="0.22" stroke-width="1"/>',
      /* Clickable SF Run/Stop Block */
      '      <g class="scada-ctrl-hit" data-role="sf_cmd" role="button" tabindex="0" pointer-events="all">',
      '        <rect class="scada-ctrl-box" data-bind="sf-ring" x="968" y="114" width="194" height="44" rx="7" fill="rgba(15, 23, 42, 0.72)" stroke="var(--sc-green)" stroke-width="1.5"/>',
      '        <text data-bind="sf-status-txt" x="982" y="140" fill="var(--sc-green)" font-size="13.5" font-weight="700">送风机 · 运行</text>',
      '        <text x="1152" y="140" text-anchor="end" fill="#38BDF8" font-size="10.5" font-weight="600">⚙ 启停</text>',
      '      </g>',
      /* Clickable SF VFD Block */
      '      <g class="scada-ctrl-hit" data-role="sf_freq_sp" role="button" tabindex="0" pointer-events="all">',
      '        <rect class="scada-ctrl-box" x="968" y="168" width="194" height="74" rx="7" fill="rgba(15, 23, 42, 0.72)" stroke="#334155" stroke-width="1.2"/>',
      '        <text x="980" y="190" fill="#94A3B8" font-size="11">VFD 频率反馈</text>',
      '        <text data-bind="sf-freq-fb" class="scada-num" x="1152" y="192" text-anchor="end" fill="var(--sc-green)" font-size="15" font-weight="700">42.0 Hz</text>',
      '        <line x1="978" y1="204" x2="1152" y2="204" stroke="#1E293B" stroke-width="1"/>',
      '        <text x="980" y="226" fill="#94A3B8" font-size="11">频率设定 SP</text>',
      '        <text data-bind="sf-freq-sp" class="scada-num" x="1152" y="226" text-anchor="end" fill="#F8FAFC" font-size="13" font-weight="700">42.0 Hz</text>',
      '      </g>',
      '    </g>',

      /* ---- HUD 4 (Bottom-Right): V-Bank HEPA H13 Filter DP ---- */
      '    <g id="sec-hepa" filter="url(#ahuDropShadow)">',
      '      <rect x="948" y="272" width="224" height="148" rx="9" fill="url(#ahuHudGlass)" stroke="#F59E0B" stroke-opacity="0.58" stroke-width="1.4"/>',
      '      <rect x="948" y="272" width="224" height="28" rx="9" fill="rgba(245, 158, 11, 0.11)"/>',
      '      <circle cx="964" cy="286" r="4.5" fill="#FBBF24"/>',
      '      <text x="976" y="290" fill="#FEF3C7" font-size="11.5" font-weight="700">04 · HEPA H13 滤网</text>',
      '      <line x1="958" y1="300" x2="1162" y2="300" stroke="#F59E0B" stroke-opacity="0.25" stroke-width="1"/>',
      '      <text x="962" y="328" fill="#94A3B8" font-size="11.5">高效滤网压差</text>',
      '      <text data-bind="hepa-dp-val" class="scada-num" x="1160" y="330" text-anchor="end" fill="var(--sc-amber)" font-size="20" font-weight="700">245.0 Pa</text>',
      '      <rect x="962" y="344" width="196" height="9" rx="4.5" fill="#1E293B"/>',
      '      <rect data-bind="hepa-dp-bar" x="962" y="344" width="137" height="9" rx="4.5" fill="var(--sc-amber)"/>',
      '      <text x="962" y="374" fill="#64748B" font-size="10">0 Pa</text>',
      '      <text x="1090" y="374" text-anchor="middle" fill="#F59E0B" font-size="10">240 预警</text>',
      '      <text x="1158" y="374" text-anchor="end" fill="#F87171" font-size="10">350 Pa</text>',
      '      <text x="962" y="400" fill="#94A3B8" font-size="10.5">V型多褶 H13 高效过滤段</text>',
      '    </g>',
      '  </g>',

      /* ---- Bottom Telemetry & Setpoint Cards (Row at y=444..552) ---- */
      '  <g id="ahu-telemetry-strip">',

      /* Card 1: Supply Temp + 1h Sparkline */
      '    <rect x="16" y="444" width="238" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="30" y="466" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">送风温度 SUPPLY TEMP</text>',
      '    <text data-bind="supply-temp" class="scada-num" x="30" y="500" fill="var(--sc-cyan)" font-size="28" font-weight="700">21.8</text>',
      '    <text x="108" y="498" fill="var(--sc-text-sub)" font-size="13.5" font-weight="600">℃</text>',
      '    <text x="240" y="466" text-anchor="end" fill="var(--sc-text-dim)" font-size="10.5">近1h趋势</text>',
      '    <path data-bind="spark-temp-area" d="" fill="url(#scSparkCyan)"/>',
      '    <path data-bind="spark-temp-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="2" stroke-linecap="round"/>',

      /* Card 2: Supply RH + 1h Sparkline */
      '    <rect x="266" y="444" width="238" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="280" y="466" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">送风湿度 SUPPLY RH</text>',
      '    <text data-bind="supply-rh" class="scada-num" x="280" y="500" fill="var(--sc-green)" font-size="28" font-weight="700">48.5</text>',
      '    <text x="358" y="498" fill="var(--sc-text-sub)" font-size="13.5" font-weight="600">%</text>',
      '    <text x="490" y="466" text-anchor="end" fill="var(--sc-text-dim)" font-size="10.5">近1h趋势</text>',
      '    <path data-bind="spark-rh-area" d="" fill="url(#scSparkGreen)"/>',
      '    <path data-bind="spark-rh-line" d="" fill="none" stroke="var(--sc-green)" stroke-width="2" stroke-linecap="round"/>',

      /* Card 3: Room DP + Return Temp/RH */
      '    <rect x="516" y="444" width="250" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="530" y="466" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">洁净区压差 ROOM ΔP</text>',
      '    <text data-bind="room-dp" class="scada-num" x="530" y="496" fill="var(--sc-text)" font-size="24" font-weight="700">18.5</text>',
      '    <text x="592" y="494" fill="var(--sc-text-sub)" font-size="12.5" font-weight="600">Pa</text>',
      '    <path data-bind="spark-dp-line" d="" fill="none" stroke="var(--sc-cyan)" stroke-width="1.8"/>',
      '    <line x1="530" y1="510" x2="752" y2="510" stroke="var(--sc-border)" stroke-width="1.1"/>',
      '    <text x="530" y="530" fill="var(--sc-text-sub)" font-size="11.5">回风温度</text>',
      '    <text data-bind="return-temp" class="scada-num" x="634" y="530" text-anchor="end" fill="var(--sc-text)" font-size="12.5" font-weight="700">25.2 ℃</text>',
      '    <text x="652" y="530" fill="var(--sc-text-sub)" font-size="11.5">回风湿度</text>',
      '    <text data-bind="return-rh" class="scada-num" x="752" y="530" text-anchor="end" fill="var(--sc-text)" font-size="12.5" font-weight="700">53.0 %</text>',

      /* Card 4: Interactive Control Setpoints & Mode */
      '    <g class="scada-ctrl-hit" data-role="temp_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="778" y="444" width="128" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      '      <text x="792" y="466" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">温度设定 SP</text>',
      '      <text data-bind="temp-sp" class="scada-num" x="842" y="502" text-anchor="middle" fill="var(--sc-cyan)" font-size="24" font-weight="700">22.0 ℃</text>',
      '      <rect x="796" y="518" width="92" height="24" rx="12" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '      <text x="842" y="534" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">⚙ 点击设置</text>',
      '    </g>',

      '    <g class="scada-ctrl-hit" data-role="rh_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="916" y="444" width="128" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      '      <text x="930" y="466" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">湿度设定 SP</text>',
      '      <text data-bind="rh-sp" class="scada-num" x="980" y="502" text-anchor="middle" fill="var(--sc-green)" font-size="24" font-weight="700">50.0 %</text>',
      '      <rect x="934" y="518" width="92" height="24" rx="12" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '      <text x="980" y="534" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">⚙ 点击设置</text>',
      '    </g>',

      '    <g class="scada-ctrl-hit" data-role="mode_auto" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" data-bind="mode-card-bg" x="1054" y="444" width="130" height="108" rx="8" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.5"/>',
      '      <text x="1068" y="466" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">控制模式 MODE</text>',
      '      <text data-bind="mode-card-val" x="1119" y="502" text-anchor="middle" fill="var(--sc-cyan)" font-size="18" font-weight="700">自动 PID</text>',
      '      <rect x="1073" y="518" width="92" height="24" rx="12" fill="var(--sc-cyan-soft)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '      <text x="1119" y="534" text-anchor="middle" fill="var(--sc-cyan)" font-size="11" font-weight="700">⚙ 切换模式</text>',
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
    var loc = ((dev.building_name || dev.building_code || "A栋") + " · " + (dev.floor_no || "2F") + " 洁净空调机组 · 3D 工业数字孪生");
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
    setAttr(svg, "cw-valve-bar", "width", ((cwVal / 100) * 196).toFixed(1));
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
    setAttr(svg, "hepa-dp-bar", "width", (hepaRatio * 196).toFixed(1));

    /* Monitoring Readouts & Setpoints */
    setText(svg, "supply-temp", fmtVal(pts.supply_temp, "--"));
    setText(svg, "supply-rh", fmtVal(pts.supply_rh, "--"));
    setText(svg, "room-dp", fmtVal(pts.room_dp, "--"));
    setText(svg, "return-temp", fmtVal(pts.return_temp, "--") + " ℃");
    setText(svg, "return-rh", fmtVal(pts.return_rh, "--") + " %");
    setText(svg, "temp-sp", fmtVal(pts.temp_sp, "--") + " ℃");
    setText(svg, "rh-sp", fmtVal(pts.rh_sp, "--") + " %");

    /* Sparklines (1h mini trends) */
    var spTemp = buildSparklinePath(sparks.supply_temp, 30, 512, 210, 30);
    setAttr(svg, "spark-temp-line", "d", spTemp.line);
    setAttr(svg, "spark-temp-area", "d", spTemp.area);

    var spRh = buildSparklinePath(sparks.supply_rh, 280, 512, 210, 30);
    setAttr(svg, "spark-rh-line", "d", spRh.line);
    setAttr(svg, "spark-rh-area", "d", spRh.area);

    var spDp = buildSparklinePath(sparks.room_dp, 646, 472, 108, 26);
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
