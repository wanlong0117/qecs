/* ==========================================================================
   QECS ISA-101 High-Performance HMI — Light 2.5D AHU SVG Renderer (A-AHU-203)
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

  function svgTemplate() {
    return [
      '<svg class="scada-ahu-svg" viewBox="0 0 1180 570" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="A-AHU-203 洁净空调机组工艺流程图">',
      '  <defs>',
      '    <linearGradient id="scSparkCyan" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.32"/>',
      '      <stop offset="100%" stop-color="#38BDF8" stop-opacity="0.0"/>',
      '    </linearGradient>',
      '    <linearGradient id="scSparkGreen" x1="0" y1="0" x2="0" y2="1">',
      '      <stop offset="0%" stop-color="#22C55E" stop-opacity="0.28"/>',
      '      <stop offset="100%" stop-color="#22C55E" stop-opacity="0.0"/>',
      '    </linearGradient>',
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
      '    <text data-bind="dev-loc" x="54" y="50" fill="var(--sc-text-sub)" font-size="11.5">A栋 · 2F 洁净空调机组 · ISA-101 轻2.5D工艺画面</text>',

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

      /* Header hint */
      '    <text x="1148" y="40" text-anchor="end" fill="var(--sc-text-sub)" font-size="11.5">点击风机 / 变频器 / 水阀 / 设定值打开 L4 控制抽屉</text>',
      '  </g>',

      /* ---- 2.5D Air Duct Casing ---- */
      '  <g id="ahu-duct-25d">',
      /* Top axonometric bevel */
      '    <polygon points="108,118 140,94 1068,94 1036,118" fill="var(--sc-duct-top)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      /* Right side axonometric bevel */
      '    <polygon points="1036,118 1068,94 1068,308 1036,332" fill="var(--sc-duct-side)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      /* Front main chamber */
      '    <rect x="108" y="118" width="928" height="214" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.8"/>',

      /* Section dividers */
      '    <line x1="340" y1="118" x2="340" y2="332" stroke="var(--sc-border-strong)" stroke-width="1.2" stroke-dasharray="4 4"/>',
      '    <line x1="575" y1="118" x2="575" y2="332" stroke="var(--sc-border-strong)" stroke-width="1.2" stroke-dasharray="4 4"/>',
      '    <line x1="825" y1="118" x2="825" y2="332" stroke="var(--sc-border-strong)" stroke-width="1.2" stroke-dasharray="4 4"/>',

      /* Section Top Labels */
      '    <text x="224" y="110" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">01 · 回风段 RETURN</text>',
      '    <text x="458" y="110" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">02 · 表冷段 COOLING COIL</text>',
      '    <text x="700" y="110" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">03 · 送风段 SUPPLY FAN</text>',
      '    <text x="932" y="110" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">04 · 高效过滤段 HEPA</text>',

      /* Intake Duct (Left) */
      '    <rect x="20" y="182" width="88" height="72" rx="4" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <text x="64" y="172" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">回风进风</text>',
      '    <line data-bind="flow-return-1" class="scada-flow-line" x1="28" y1="205" x2="98" y2="205" stroke="var(--sc-cyan)" stroke-width="2.4" marker-end="url(#scArrowCyan)"/>',
      '    <line data-bind="flow-return-2" class="scada-flow-line" x1="28" y1="230" x2="98" y2="230" stroke="var(--sc-cyan)" stroke-width="2.4" marker-end="url(#scArrowCyan)"/>',

      /* Internal Airflow Lines */
      '    <line data-bind="flow-mid-1" class="scada-flow-line" x1="286" y1="218" x2="395" y2="218" stroke="var(--sc-cyan)" stroke-width="2.2" marker-end="url(#scArrowCyan)"/>',
      '    <line data-bind="flow-mid-2" class="scada-flow-line" x1="518" y1="218" x2="622" y2="218" stroke="var(--sc-cyan)" stroke-width="2.2" marker-end="url(#scArrowCyan)"/>',
      '    <line data-bind="flow-mid-3" class="scada-flow-line" x1="762" y1="218" x2="875" y2="218" stroke="var(--sc-cyan)" stroke-width="2.2" marker-end="url(#scArrowCyan)"/>',

      /* Supply Outlet Duct (Right) */
      '    <rect x="1068" y="176" width="94" height="76" rx="4" fill="var(--sc-duct-front)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <text x="1115" y="166" text-anchor="middle" fill="var(--sc-cyan)" font-size="11.5" font-weight="700">洁净送风</text>',
      '    <line data-bind="flow-supply-1" class="scada-flow-line" x1="1076" y1="200" x2="1152" y2="200" stroke="var(--sc-cyan)" stroke-width="2.5" marker-end="url(#scArrowCyan)"/>',
      '    <line data-bind="flow-supply-2" class="scada-flow-line" x1="1076" y1="226" x2="1152" y2="226" stroke="var(--sc-cyan)" stroke-width="2.5" marker-end="url(#scArrowCyan)"/>',
      '  </g>',

      /* ---- Section 1: Return Fan + Local/Remote + VFD Card ---- */
      '  <g id="sec-return-fan">',
      '    <g class="scada-ctrl-hit" data-role="rf_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="rf-ring" cx="222" cy="212" r="46" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.6"/>',
      '      <circle cx="222" cy="212" r="36" fill="none" stroke="var(--sc-border-strong)" stroke-width="1.1" stroke-dasharray="3 3"/>',
      '      <g class="scada-impeller" data-bind="rf-impeller" data-running="1">',
      '        <path d="M222 212 C222 184, 240 184, 232 204 Z" fill="var(--sc-cyan)"/>',
      '        <path d="M222 212 C250 212, 250 230, 230 222 Z" fill="var(--sc-cyan)"/>',
      '        <path d="M222 212 C222 240, 204 240, 212 220 Z" fill="var(--sc-cyan)"/>',
      '        <path d="M222 212 C194 212, 194 194, 214 202 Z" fill="var(--sc-cyan)"/>',
      '        <circle cx="222" cy="212" r="7" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="2"/>',
      '      </g>',
      '      <text data-bind="rf-status-txt" x="222" y="274" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">回风机 · 运行</text>',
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

      /* ---- Section 2: Cooling Coil + Chilled Water + Modulating Valve + PID Loop ---- */
      '  <g id="sec-cooling-coil">',
      /* Cooling Coil Frame & Fins */
      '    <rect x="414" y="146" width="88" height="148" rx="4" fill="var(--sc-card-svg)" stroke="var(--sc-cyan)" stroke-width="1.6"/>',
      '    <g stroke="var(--sc-cyan)" stroke-opacity="0.55" stroke-width="1.4">',
      '      <line x1="426" y1="154" x2="426" y2="286"/><line x1="438" y1="154" x2="438" y2="286"/>',
      '      <line x1="450" y1="154" x2="450" y2="286"/><line x1="462" y1="154" x2="462" y2="286"/>',
      '      <line x1="474" y1="154" x2="474" y2="286"/><line x1="486" y1="154" x2="486" y2="286"/>',
      '    </g>',
      '    <path d="M418 168 L498 168 L498 192 L418 192 L418 216 L498 216 L498 240 L418 240 L418 264 L498 264" fill="none" stroke="var(--sc-cyan)" stroke-width="2.4" stroke-opacity="0.95"/>',
      '    <text x="458" y="138" text-anchor="middle" fill="var(--sc-cyan)" font-size="11.5" font-weight="700">表冷盘管</text>',

      /* Chilled Water Pipes (Supply & Return below coil) */
      '    <path d="M438 294 L438 386 L496 386" fill="none" stroke="#0284C7" stroke-width="6" stroke-linecap="round"/>',
      '    <path data-bind="flow-cw-supply" class="scada-flow-line" d="M438 294 L438 386 L496 386" fill="none" stroke="#7DD3FC" stroke-width="2.6" stroke-linecap="round"/>',
      '    <path d="M478 294 L478 354 L548 354" fill="none" stroke="#2563EB" stroke-width="5" stroke-linecap="round"/>',
      '    <text x="424" y="374" text-anchor="end" fill="var(--sc-text-sub)" font-size="11" font-weight="600">冷冻供水</text>',
      '    <text x="554" y="358" fill="var(--sc-text-sub)" font-size="11" font-weight="600">冷冻回水</text>',

      /* Motorized Modulating Water Valve (Clickable) */
      '    <g class="scada-ctrl-hit" data-role="cw_valve_sp" role="button" tabindex="0" pointer-events="all">',
      '      <rect class="scada-ctrl-box" x="488" y="362" width="136" height="58" rx="7" fill="var(--sc-panel)" stroke="var(--sc-duct-stroke)" stroke-width="1.4"/>',
      /* Bowtie Valve Icon */
      '      <polygon points="500,380 518,390 500,400" fill="var(--sc-cyan)" fill-opacity="0.92"/>',
      '      <polygon points="536,380 518,390 536,400" fill="var(--sc-cyan)" fill-opacity="0.92"/>',
      '      <line x1="518" y1="390" x2="518" y2="372" stroke="var(--sc-text)" stroke-width="1.8"/>',
      '      <rect x="509" y="366" width="18" height="8" rx="2" fill="var(--sc-cyan)"/>',
      '      <text x="545" y="379" fill="var(--sc-text-sub)" font-size="10.5" font-weight="600">电动冷水阀</text>',
      '      <text data-bind="cw-valve-fb" class="scada-num" x="616" y="396" text-anchor="end" fill="var(--sc-cyan)" font-size="14.5" font-weight="700">46.0%</text>',
      /* Valve Progress Bar */
      '      <rect x="498" y="405" width="116" height="7" rx="3.5" fill="var(--sc-bg)"/>',
      '      <rect data-bind="cw-valve-bar" x="498" y="405" width="53" height="7" rx="3.5" fill="var(--sc-cyan)"/>',
      '    </g>',

      /* Valve Manual Override Badge */
      '    <g data-bind="valve-manual-badge" style="display:none">',
      '      <rect x="632" y="376" width="96" height="26" rx="13" fill="var(--sc-amber-soft)" stroke="var(--sc-amber)" stroke-width="1.4"/>',
      '      <text x="680" y="393" text-anchor="middle" fill="var(--sc-amber)" font-size="11.5" font-weight="700">✋ 手动覆写</text>',
      '    </g>',

      /* PID Control Dashed Loop: Supply Temp / Temp SP -> Chilled Water Valve */
      '    <path data-bind="pid-loop-line" d="M 946 446 L 946 426 L 556 426 L 556 420" fill="none" stroke="var(--sc-cyan)" stroke-width="1.8" stroke-dasharray="6 4" marker-end="url(#scArrowCyan)"/>',
      '    <rect data-bind="pid-pill-bg" x="740" y="414" width="106" height="22" rx="11" fill="var(--sc-panel)" stroke="var(--sc-cyan)" stroke-width="1.2"/>',
      '    <text data-bind="pid-pill-txt" x="793" y="429" text-anchor="middle" fill="var(--sc-cyan)" font-size="10.5" font-weight="700">PID 温控回路</text>',
      '  </g>',

      /* ---- Section 3: Supply Fan + Local/Remote + VFD Card ---- */
      '  <g id="sec-supply-fan">',
      '    <g class="scada-ctrl-hit" data-role="sf_cmd" role="button" tabindex="0" pointer-events="all">',
      '      <circle class="scada-ctrl-box" data-bind="sf-ring" cx="698" cy="212" r="46" fill="var(--sc-card-svg)" stroke="var(--sc-green)" stroke-width="2.6"/>',
      '      <circle cx="698" cy="212" r="36" fill="none" stroke="var(--sc-border-strong)" stroke-width="1.1" stroke-dasharray="3 3"/>',
      '      <g class="scada-impeller" data-bind="sf-impeller" data-running="1">',
      '        <path d="M698 212 C698 184, 716 184, 708 204 Z" fill="var(--sc-green)"/>',
      '        <path d="M698 212 C726 212, 726 230, 706 222 Z" fill="var(--sc-green)"/>',
      '        <path d="M698 212 C698 240, 680 240, 688 220 Z" fill="var(--sc-green)"/>',
      '        <path d="M698 212 C670 212, 670 194, 690 202 Z" fill="var(--sc-green)"/>',
      '        <circle cx="698" cy="212" r="7" fill="var(--sc-panel)" stroke="var(--sc-green)" stroke-width="2"/>',
      '      </g>',
      '      <text data-bind="sf-status-txt" x="698" y="274" text-anchor="middle" fill="var(--sc-green)" font-size="12" font-weight="700">送风机 · 运行</text>',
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

      /* ---- Section 4: HEPA Filter + Differential Pressure Bar ---- */
      '  <g id="sec-hepa">',
      '    <rect x="896" y="144" width="66" height="148" rx="4" fill="var(--sc-card-svg)" stroke="var(--sc-duct-stroke)" stroke-width="1.5"/>',
      '    <path d="M904 152 L954 166 L904 180 L954 194 L904 208 L954 222 L904 236 L954 250 L904 264 L954 278" fill="none" stroke="var(--sc-text-sub)" stroke-width="2.2"/>',
      '    <text x="929" y="138" text-anchor="middle" fill="var(--sc-text-sub)" font-size="11.5" font-weight="700">HEPA H13</text>',

      /* HEPA DP Bar & Value */
      '    <rect x="854" y="298" width="150" height="26" rx="5" fill="var(--sc-card-svg)" stroke="var(--sc-border-strong)" stroke-width="1.2"/>',
      '    <text x="862" y="310" fill="var(--sc-text-sub)" font-size="10" font-weight="600">高效压差</text>',
      '    <text data-bind="hepa-dp-val" class="scada-num" x="996" y="311" text-anchor="end" fill="var(--sc-amber)" font-size="12" font-weight="700">245.0 Pa</text>',
      '    <rect x="862" y="315" width="134" height="5" rx="2.5" fill="var(--sc-bg)"/>',
      '    <rect data-bind="hepa-dp-bar" x="862" y="315" width="94" height="5" rx="2.5" fill="var(--sc-amber)"/>',
      '  </g>',

      /* ---- Bottom Telemetry & Setpoint Cards (Row at y=444..554) ---- */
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

      /* Card 4: Interactive Control Setpoints & Mode (3 clickable blocks) */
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
    var loc = ((dev.building_name || dev.building_code || "A栋") + " · " + (dev.floor_no || "2F") + " 洁净空调机组 · ISA-101 高性能组态");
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
