/* ==========================================================================
   QECS SCADA Spatial Maps Module (L0 Site Overview + L1 Floor Plan Maps)
   Zero-build Vanilla JS IIFE | Dual-Theme (--sc-* CSS Variables)
   Exports: window.QecsScadaMaps = { renderSiteOverview, renderFloorMap }
   ========================================================================== */
(function (global) {
  'use strict';

  var STYLE_ID = 'qecs-scada-maps-style';
  var SVG_NS = 'http://www.w3.org/2000/svg';

  /* ---------- Utilities ---------- */

  function escapeHtml(val) {
    if (val === null || val === undefined) return '';
    return String(val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function sanitizeUrl(url) {
    if (!url || typeof url !== 'string') return '';
    var trimmed = url.trim();
    if (!trimmed) return '';
    if (
      trimmed.indexOf('/') === 0 ||
      trimmed.indexOf('./') === 0 ||
      trimmed.indexOf('../') === 0 ||
      /^https?:\/\//i.test(trimmed) ||
      /^data:image\/(png|jpeg|jpg|webp|svg\+xml|gif);/i.test(trimmed)
    ) {
      return trimmed;
    }
    return '';
  }

  function clampPct(val, fallback) {
    var num = Number(val);
    if (!isFinite(num)) {
      num = isFinite(Number(fallback)) ? Number(fallback) : 50;
    }
    if (num < 6) return 6;
    if (num > 94) return 94;
    return Math.round(num * 10) / 10;
  }

  function formatPower(kw) {
    var num = Number(kw);
    if (!isFinite(num)) return '--';
    if (Math.abs(num) >= 1000) return num.toFixed(0);
    if (Math.abs(num) >= 100) return num.toFixed(1);
    return num.toFixed(1);
  }

  function getEquipmentBadge(eqType) {
    var key = String(eqType || '').toLowerCase().trim();
    var map = {
      ahu: { label: 'AHU', tone: 'cyan' },
      mau: { label: 'MAU', tone: 'cyan' },
      ah: { label: 'AH', tone: 'cyan' },
      air_handling: { label: 'AH', tone: 'cyan' },
      chiller: { label: '冰机', tone: 'blue' },
      cooling_tower: { label: '冷却塔', tone: 'cyan' },
      heat_pump: { label: '热泵', tone: 'amber' },
      ashp: { label: '热泵', tone: 'amber' },
      pump_station: { label: '水泵', tone: 'blue' },
      pump: { label: '水泵', tone: 'blue' },
      chw_pump: { label: '冷冻泵', tone: 'blue' },
      cw_pump: { label: '冷却泵', tone: 'blue' },
      exhaust: { label: '排风', tone: 'slate' },
      exhaust_fan: { label: '排风', tone: 'slate' },
      eaf: { label: '排风', tone: 'slate' },
      scrubber: { label: '洗涤塔', tone: 'amber' },
      compressor: { label: '空压', tone: 'amber' },
      air_compressor: { label: '空压', tone: 'amber' },
      nitrogen: { label: '制氮', tone: 'cyan' },
      n2_generator: { label: '制氮', tone: 'cyan' },
      gas_station: { label: '制氮', tone: 'cyan' },
      ro_edi: { label: '纯水', tone: 'blue' },
      pure_water: { label: '纯水', tone: 'blue' },
      wwt: { label: '污水', tone: 'slate' },
      wastewater: { label: '污水', tone: 'slate' },
      vacuum: { label: '真空', tone: 'slate' },
      vacuum_pump: { label: '真空', tone: 'slate' },
      safety_monitor: { label: '安防', tone: 'amber' },
      power_dist: { label: '配电', tone: 'amber' },
      ups_generator: { label: 'UPS', tone: 'amber' },
      ups: { label: 'UPS', tone: 'amber' },
      transformer: { label: '配电', tone: 'amber' },
      power: { label: '配电', tone: 'amber' },
      generator: { label: '柴发', tone: 'amber' }
    };
    if (map[key]) return map[key];
    if (key.indexOf('chiller') !== -1) return { label: '冰机', tone: 'blue' };
    if (key.indexOf('tower') !== -1) return { label: '冷却塔', tone: 'cyan' };
    if (key.indexOf('pump') !== -1) return { label: '水泵', tone: 'blue' };
    if (key.indexOf('heat') !== -1) return { label: '热泵', tone: 'amber' };
    if (key.indexOf('ahu') !== -1) return { label: 'AHU', tone: 'cyan' };
    if (key.indexOf('mau') !== -1) return { label: 'MAU', tone: 'cyan' };
    if (key.indexOf('exhaust') !== -1 || key.indexOf('fan') !== -1) return { label: '排风', tone: 'slate' };
    return { label: key ? key.slice(0, 6).toUpperCase() : '设备', tone: 'slate' };
  }

  function extractSummaryMetrics(metrics) {
    var out = [];
    if (!metrics) return out;
    if (Array.isArray(metrics)) {
      for (var i = 0; i < metrics.length && out.length < 2; i++) {
        var item = metrics[i];
        if (item === null || item === undefined) continue;
        if (typeof item === 'string' || typeof item === 'number') {
          var s = String(item).trim();
          if (s) out.push({ label: '', value: s });
        } else if (typeof item === 'object') {
          var lbl = item.label || item.name || item.key || '';
          var val = item.value !== undefined && item.value !== null ? String(item.value) : '';
          var unit = item.unit ? String(item.unit) : '';
          var combined = (val + (unit ? ' ' + unit : '')).trim();
          if (lbl || combined) {
            out.push({ label: String(lbl), value: combined || '--' });
          }
        }
      }
      return out;
    }
    if (typeof metrics === 'object') {
      var keys = Object.keys(metrics);
      for (var k = 0; k < keys.length && out.length < 2; k++) {
        var mk = keys[k];
        var mv = metrics[mk];
        if (mv === null || mv === undefined || mv === '') continue;
        out.push({ label: mk, value: String(mv) });
      }
      return out;
    }
    if (typeof metrics === 'string') {
      var parts = metrics.split(/[|/,;·]/);
      for (var p = 0; p < parts.length && out.length < 2; p++) {
        var seg = parts[p].trim();
        if (seg) out.push({ label: '', value: seg });
      }
    }
    return out;
  }

  /* ---------- Scoped Styles Injection ---------- */

  function ensureStyles() {
    if (typeof document === 'undefined') return;
    if (document.getElementById(STYLE_ID)) return;

    var css = [
      '.scada-map-stage {',
      '  position: relative;',
      '  width: 100%;',
      '  height: 100%;',
      '  min-height: 420px;',
      '  overflow: hidden;',
      '  background: var(--sc-bg, #0B1220);',
      '  color: var(--sc-text, #F8FAFC);',
      '  user-select: none;',
      '  -webkit-user-select: none;',
      '}',
      '.scada-map-bg-layer {',
      '  position: absolute;',
      '  inset: 0;',
      '  width: 100%;',
      '  height: 100%;',
      '  display: flex;',
      '  align-items: center;',
      '  justify-content: center;',
      '  pointer-events: none;',
      '}',
      '.scada-map-img {',
      '  width: 100%;',
      '  height: 100%;',
      '  object-fit: contain;',
      '  pointer-events: none;',
      '  display: block;',
      '}',
      '.scada-map-svg {',
      '  width: 100%;',
      '  height: 100%;',
      '  display: block;',
      '  pointer-events: none;',
      '}',
      '.scada-map-pins-layer {',
      '  position: absolute;',
      '  inset: 0;',
      '  width: 100%;',
      '  height: 100%;',
      '  z-index: 2;',
      '}',
      /* SVG Theme Tokens */
      '.scada-map-svg .map-grid-line { stroke: var(--sc-border, #334155); stroke-opacity: 0.22; stroke-width: 1; }',
      '.scada-map-svg .map-fence { fill: var(--sc-panel, #162235); fill-opacity: 0.25; stroke: var(--sc-border-strong, #475569); stroke-width: 2; }',
      '.scada-map-svg .map-road { fill: var(--sc-panel-2, #1E293B); stroke: var(--sc-border, #334155); stroke-width: 1.5; }',
      '.scada-map-svg .map-road-dash { fill: none; stroke: var(--sc-text-dim, #94A3B8); stroke-width: 1.5; stroke-dasharray: 10 8; stroke-opacity: 0.55; }',
      '.scada-map-svg .map-green { fill: var(--sc-green, #4ADE80); fill-opacity: 0.11; stroke: var(--sc-green, #4ADE80); stroke-opacity: 0.32; stroke-width: 1; }',
      '.scada-map-svg .map-water { fill: var(--sc-cyan, #38BDF8); fill-opacity: 0.12; stroke: var(--sc-cyan, #38BDF8); stroke-opacity: 0.38; stroke-width: 1.2; }',
      '.scada-map-svg .map-corridor-chw { fill: none; stroke: var(--sc-cyan, #38BDF8); stroke-width: 2.2; stroke-dasharray: 8 5; stroke-opacity: 0.72; }',
      '.scada-map-svg .map-corridor-pwr { fill: none; stroke: var(--sc-amber, #FBBF24); stroke-width: 1.8; stroke-dasharray: 5 5; stroke-opacity: 0.65; }',
      '.scada-map-svg .map-bldg-shadow { fill: #020617; fill-opacity: 0.35; }',
      '.scada-shell[data-scada-theme="light"] .scada-map-svg .map-bldg-shadow { fill: #0F172A; fill-opacity: 0.12; }',
      '.scada-map-svg .map-bldg-body { fill: var(--sc-panel, #162235); stroke: var(--sc-border-strong, #475569); stroke-width: 1.8; }',
      '.scada-map-svg .map-bldg-roof { fill: var(--sc-panel-2, #1E293B); stroke: var(--sc-border, #334155); stroke-width: 1; }',
      '.scada-map-svg .map-bldg-skylight { fill: var(--sc-cyan, #38BDF8); fill-opacity: 0.12; stroke: var(--sc-cyan, #38BDF8); stroke-opacity: 0.25; stroke-width: 0.8; }',
      '.scada-map-svg .map-bldg-watermark { fill: var(--sc-text-dim, #94A3B8); fill-opacity: 0.42; font-size: 13px; font-weight: 700; letter-spacing: 0.6px; }',
      '.scada-map-svg .map-label { fill: var(--sc-text-sub, #CBD5E1); font-size: 11px; font-weight: 600; }',
      '.scada-map-svg .map-label-dim { fill: var(--sc-text-dim, #94A3B8); font-size: 10px; font-weight: 500; }',
      '.scada-map-svg .map-title { fill: var(--sc-text, #F8FAFC); font-size: 14px; font-weight: 700; }',
      /* Floor Plan Specific SVG Tokens */
      '.scada-map-svg .fp-shell { fill: var(--sc-panel, #162235); stroke: var(--sc-border-strong, #475569); stroke-width: 3; }',
      '.scada-map-svg .fp-zone { fill: var(--sc-panel-2, #1E293B); stroke: var(--sc-border-strong, #475569); stroke-width: 1.4; }',
      '.scada-map-svg .fp-zone-cyan { fill: var(--sc-cyan-soft, rgba(56,189,248,0.18)); stroke: var(--sc-cyan, #38BDF8); stroke-opacity: 0.55; stroke-width: 1.4; }',
      '.scada-map-svg .fp-zone-green { fill: var(--sc-green-soft, rgba(74,222,128,0.18)); stroke: var(--sc-green, #4ADE80); stroke-opacity: 0.5; stroke-width: 1.4; }',
      '.scada-map-svg .fp-zone-amber { fill: var(--sc-amber-soft, rgba(251,191,36,0.20)); stroke: var(--sc-amber, #FBBF24); stroke-opacity: 0.5; stroke-width: 1.4; }',
      '.scada-map-svg .fp-zone-corridor { fill: var(--sc-bg, #0B1220); fill-opacity: 0.55; stroke: var(--sc-border, #334155); stroke-width: 1.2; stroke-dasharray: 6 4; }',
      '.scada-map-svg .fp-zone-core { fill: var(--sc-panel, #162235); stroke: var(--sc-border-strong, #475569); stroke-width: 1.6; }',
      '.scada-map-svg .fp-zone-title { fill: var(--sc-text, #F8FAFC); font-size: 13px; font-weight: 700; }',
      '.scada-map-svg .fp-zone-sub { fill: var(--sc-text-dim, #94A3B8); font-size: 10px; font-weight: 500; }',
      '.scada-map-svg .fp-axis-line { stroke: var(--sc-border, #334155); stroke-opacity: 0.35; stroke-width: 1; stroke-dasharray: 4 6; }',
      '.scada-map-svg .fp-axis-circle { fill: var(--sc-panel, #162235); stroke: var(--sc-border-strong, #475569); stroke-width: 1; }',
      '.scada-map-svg .fp-axis-text { fill: var(--sc-text-dim, #94A3B8); font-size: 10px; font-weight: 700; }',
      /* Overlay Controls */
      '.scada-map-hud-tl {',
      '  position: absolute;',
      '  top: 12px;',
      '  left: 12px;',
      '  z-index: 5;',
      '  display: flex;',
      '  align-items: center;',
      '  gap: 8px;',
      '  pointer-events: none;',
      '}',
      '.scada-map-badge-pill {',
      '  display: inline-flex;',
      '  align-items: center;',
      '  gap: 6px;',
      '  padding: 5px 10px;',
      '  border-radius: 6px;',
      '  background: var(--sc-panel, #162235);',
      '  border: 1px solid var(--sc-border-strong, #475569);',
      '  color: var(--sc-text, #F8FAFC);',
      '  font-size: 12px;',
      '  font-weight: 600;',
      '  box-shadow: var(--sc-shadow, 0 8px 20px rgba(2,6,23,0.45));',
      '}',
      '.scada-map-edit-pill {',
      '  background: var(--sc-amber-soft, rgba(251,191,36,0.20));',
      '  border: 1px dashed var(--sc-amber, #FBBF24);',
      '  color: var(--sc-amber, #FBBF24);',
      '}',
      '.scada-map-hud-tr {',
      '  position: absolute;',
      '  top: 12px;',
      '  right: 12px;',
      '  z-index: 6;',
      '  display: flex;',
      '  align-items: center;',
      '  gap: 8px;',
      '}',
      '.scada-map-chiller-btn {',
      '  display: inline-flex;',
      '  align-items: center;',
      '  gap: 7px;',
      '  padding: 7px 14px;',
      '  border-radius: 7px;',
      '  border: 1px solid var(--sc-cyan, #38BDF8);',
      '  background: var(--sc-panel, #162235);',
      '  color: var(--sc-cyan, #38BDF8);',
      '  font-size: 12px;',
      '  font-weight: 700;',
      '  cursor: pointer;',
      '  box-shadow: var(--sc-shadow, 0 8px 20px rgba(2,6,23,0.45));',
      '  transition: background 0.15s ease, transform 0.15s ease, box-shadow 0.15s ease;',
      '}',
      '.scada-map-chiller-btn:hover {',
      '  background: var(--sc-cyan-soft, rgba(56,189,248,0.18));',
      '  transform: translateY(-1px);',
      '}',
      '.scada-map-chiller-btn:active { transform: translateY(0); }',
      /* Building Pin Card (L0) */
      '.scada-map-bldg-pin {',
      '  position: absolute;',
      '  transform: translate(-50%, -50%);',
      '  min-width: 154px;',
      '  max-width: 210px;',
      '  padding: 9px 11px;',
      '  border-radius: 9px;',
      '  background: var(--sc-panel, #162235);',
      '  border: 1.5px solid var(--sc-border-strong, #475569);',
      '  color: var(--sc-text, #F8FAFC);',
      '  box-shadow: var(--sc-shadow, 0 10px 26px rgba(2,6,23,0.55));',
      '  cursor: pointer;',
      '  transition: border-color 0.15s ease, box-shadow 0.15s ease, background 0.15s ease;',
      '  touch-action: none;',
      '}',
      '.scada-map-bldg-pin:hover {',
      '  border-color: var(--sc-cyan, #38BDF8);',
      '  background: var(--sc-panel-hover, #26354C);',
      '  z-index: 4;',
      '}',
      '.scada-map-bldg-pin.has-alarm {',
      '  border-color: var(--sc-red, #F87171);',
      '}',
      '.scada-map-bldg-pin.is-edit-mode,',
      '.scada-map-dev-pin.is-edit-mode {',
      '  border-style: dashed;',
      '  border-width: 1.5px;',
      '  border-color: var(--sc-amber, #FBBF24);',
      '  cursor: move;',
      '}',
      '.scada-map-bldg-pin.is-dragging,',
      '.scada-map-dev-pin.is-dragging {',
      '  z-index: 20;',
      '  opacity: 0.94;',
      '  box-shadow: 0 14px 34px rgba(2, 6, 23, 0.72);',
      '  border-color: var(--sc-cyan, #38BDF8);',
      '}',
      '.scada-map-pin-head {',
      '  display: flex;',
      '  align-items: center;',
      '  justify-content: space-between;',
      '  gap: 6px;',
      '  margin-bottom: 6px;',
      '}',
      '.scada-map-pin-title-wrap {',
      '  display: flex;',
      '  align-items: center;',
      '  gap: 6px;',
      '  min-width: 0;',
      '}',
      '.scada-map-pin-title {',
      '  font-size: 13px;',
      '  font-weight: 700;',
      '  color: var(--sc-text, #F8FAFC);',
      '  white-space: nowrap;',
      '  overflow: hidden;',
      '  text-overflow: ellipsis;',
      '}',
      '.scada-map-dot {',
      '  width: 9px;',
      '  height: 9px;',
      '  border-radius: 50%;',
      '  flex-shrink: 0;',
      '  background: var(--sc-slate, #94A3B8);',
      '}',
      '.scada-map-dot.is-run {',
      '  background: var(--sc-green, #4ADE80);',
      '  box-shadow: 0 0 0 3px var(--sc-green-soft, rgba(74,222,128,0.18));',
      '}',
      '.scada-map-dot.is-alarm {',
      '  background: var(--sc-red-solid, #EF4444);',
      '  box-shadow: 0 0 0 3px var(--sc-red-soft, rgba(239,68,68,0.20));',
      '  animation: scadaMapPulseRed 1.35s infinite;',
      '}',
      '@keyframes scadaMapPulseRed {',
      '  0%, 100% { box-shadow: 0 0 0 2px rgba(239, 68, 68, 0.35); }',
      '  50% { box-shadow: 0 0 0 6px rgba(239, 68, 68, 0.08); }',
      '}',
      '.scada-map-bldg-stats {',
      '  display: grid;',
      '  grid-template-columns: 1fr 1fr;',
      '  gap: 6px;',
      '  padding-top: 5px;',
      '  border-top: 1px solid var(--sc-border, #334155);',
      '}',
      '.scada-map-stat-cell {',
      '  display: flex;',
      '  flex-direction: column;',
      '  gap: 1px;',
      '}',
      '.scada-map-stat-lbl {',
      '  font-size: 10px;',
      '  color: var(--sc-text-dim, #94A3B8);',
      '}',
      '.scada-map-stat-val {',
      '  font-size: 12px;',
      '  font-weight: 700;',
      '  color: var(--sc-text, #F8FAFC);',
      '  font-variant-numeric: tabular-nums;',
      '}',
      '.scada-map-stat-val.is-power { color: var(--sc-cyan, #38BDF8); }',
      '.scada-map-alarm-badge {',
      '  position: absolute;',
      '  top: -8px;',
      '  right: -8px;',
      '  min-width: 20px;',
      '  height: 20px;',
      '  padding: 0 5px;',
      '  border-radius: 999px;',
      '  background: var(--sc-red-solid, #EF4444);',
      '  color: #FFFFFF;',
      '  font-size: 11px;',
      '  font-weight: 800;',
      '  display: inline-flex;',
      '  align-items: center;',
      '  justify-content: center;',
      '  border: 2px solid var(--sc-bg, #0B1220);',
      '  box-shadow: 0 2px 8px rgba(239, 68, 68, 0.45);',
      '  font-variant-numeric: tabular-nums;',
      '}',
      '.scada-map-coord-tag {',
      '  position: absolute;',
      '  bottom: -18px;',
      '  left: 50%;',
      '  transform: translateX(-50%);',
      '  padding: 1px 5px;',
      '  border-radius: 4px;',
      '  background: var(--sc-panel-2, #1E293B);',
      '  border: 1px solid var(--sc-amber, #FBBF24);',
      '  color: var(--sc-amber, #FBBF24);',
      '  font-size: 10px;',
      '  font-weight: 700;',
      '  white-space: nowrap;',
      '  font-variant-numeric: tabular-nums;',
      '  pointer-events: none;',
      '}',
      /* Device Pin Card (L1) */
      '.scada-map-dev-pin {',
      '  position: absolute;',
      '  transform: translate(-50%, -50%);',
      '  min-width: 138px;',
      '  max-width: 196px;',
      '  padding: 7px 9px;',
      '  border-radius: 8px;',
      '  background: var(--sc-panel, #162235);',
      '  border: 1.5px solid var(--sc-border-strong, #475569);',
      '  color: var(--sc-text, #F8FAFC);',
      '  box-shadow: var(--sc-shadow, 0 8px 20px rgba(2,6,23,0.5));',
      '  cursor: pointer;',
      '  transition: border-color 0.15s ease, background 0.15s ease;',
      '  touch-action: none;',
      '}',
      '.scada-map-dev-pin:hover {',
      '  border-color: var(--sc-cyan, #38BDF8);',
      '  background: var(--sc-panel-hover, #26354C);',
      '  z-index: 5;',
      '}',
      '.scada-map-dev-pin.has-fault {',
      '  border-color: var(--sc-red, #F87171);',
      '}',
      '.scada-map-dev-top {',
      '  display: flex;',
      '  align-items: center;',
      '  gap: 5px;',
      '  margin-bottom: 4px;',
      '}',
      '.scada-map-type-tag {',
      '  padding: 1px 5px;',
      '  border-radius: 4px;',
      '  font-size: 10px;',
      '  font-weight: 700;',
      '  line-height: 1.35;',
      '  flex-shrink: 0;',
      '  background: var(--sc-cyan-soft, rgba(56,189,248,0.18));',
      '  color: var(--sc-cyan, #38BDF8);',
      '}',
      '.scada-map-type-tag.tone-amber {',
      '  background: var(--sc-amber-soft, rgba(251,191,36,0.20));',
      '  color: var(--sc-amber, #FBBF24);',
      '}',
      '.scada-map-type-tag.tone-slate {',
      '  background: var(--sc-panel-2, #1E293B);',
      '  color: var(--sc-text-sub, #CBD5E1);',
      '  border: 1px solid var(--sc-border, #334155);',
      '}',
      '.scada-map-dev-name {',
      '  font-size: 12px;',
      '  font-weight: 700;',
      '  color: var(--sc-text, #F8FAFC);',
      '  white-space: nowrap;',
      '  overflow: hidden;',
      '  text-overflow: ellipsis;',
      '  flex: 1;',
      '}',
      '.scada-map-dev-metrics {',
      '  display: flex;',
      '  flex-direction: column;',
      '  gap: 2px;',
      '  padding-top: 4px;',
      '  border-top: 1px solid var(--sc-border, #334155);',
      '}',
      '.scada-map-metric-row {',
      '  display: flex;',
      '  align-items: center;',
      '  justify-content: space-between;',
      '  gap: 6px;',
      '  font-size: 11px;',
      '  line-height: 1.25;',
      '}',
      '.scada-map-metric-k {',
      '  color: var(--sc-text-dim, #94A3B8);',
      '  white-space: nowrap;',
      '  overflow: hidden;',
      '  text-overflow: ellipsis;',
      '}',
      '.scada-map-metric-v {',
      '  color: var(--sc-text-sub, #CBD5E1);',
      '  font-weight: 600;',
      '  font-variant-numeric: tabular-nums;',
      '  white-space: nowrap;',
      '}'
    ].join('\n');

    var styleEl = document.createElement('style');
    styleEl.id = STYLE_ID;
    styleEl.textContent = css;
    document.head.appendChild(styleEl);
  }

  /* ---------- Pointer Events Drag Helper ---------- */

  function bindPinInteraction(pinEl, stageEl, config) {
    var editMode = !!config.editMode;
    var onClick = config.onClick;
    var onDrag = config.onDrag;

    if (!editMode) {
      pinEl.addEventListener('click', function (ev) {
        ev.stopPropagation();
        if (typeof onClick === 'function') onClick();
      });
      return;
    }

    pinEl.classList.add('is-edit-mode');
    var coordEl = document.createElement('div');
    coordEl.className = 'scada-map-coord-tag';
    coordEl.textContent =
      clampPct(config.initialX, 50).toFixed(1) + '%, ' + clampPct(config.initialY, 50).toFixed(1) + '%';
    pinEl.appendChild(coordEl);

    var dragging = false;
    var activePointerId = null;
    var lastX = clampPct(config.initialX, 50);
    var lastY = clampPct(config.initialY, 50);

    function computePct(clientX, clientY) {
      var rect = stageEl.getBoundingClientRect();
      if (!rect.width || !rect.height) return { x: lastX, y: lastY };
      var xPct = clampPct(((clientX - rect.left) / rect.width) * 100, lastX);
      var yPct = clampPct(((clientY - rect.top) / rect.height) * 100, lastY);
      return { x: xPct, y: yPct };
    }

    pinEl.addEventListener('pointerdown', function (ev) {
      if (ev.button !== 0 && ev.pointerType === 'mouse') return;
      ev.preventDefault();
      ev.stopPropagation();
      dragging = true;
      activePointerId = ev.pointerId;
      pinEl.classList.add('is-dragging');
      if (typeof pinEl.setPointerCapture === 'function') {
        try {
          pinEl.setPointerCapture(ev.pointerId);
        } catch (e) {
          /* ignore */
        }
      }
    });

    pinEl.addEventListener('pointermove', function (ev) {
      if (!dragging || ev.pointerId !== activePointerId) return;
      ev.preventDefault();
      var pos = computePct(ev.clientX, ev.clientY);
      lastX = pos.x;
      lastY = pos.y;
      pinEl.style.left = lastX + '%';
      pinEl.style.top = lastY + '%';
      coordEl.textContent = lastX.toFixed(1) + '%, ' + lastY.toFixed(1) + '%';
    });

    function finishDrag(ev) {
      if (!dragging || ev.pointerId !== activePointerId) return;
      dragging = false;
      pinEl.classList.remove('is-dragging');
      if (typeof pinEl.releasePointerCapture === 'function') {
        try {
          pinEl.releasePointerCapture(ev.pointerId);
        } catch (e) {
          /* ignore */
        }
      }
      activePointerId = null;
      var pos = computePct(ev.clientX, ev.clientY);
      lastX = pos.x;
      lastY = pos.y;
      pinEl.style.left = lastX + '%';
      pinEl.style.top = lastY + '%';
      coordEl.textContent = lastX.toFixed(1) + '%, ' + lastY.toFixed(1) + '%';
      if (typeof onDrag === 'function') {
        onDrag(lastX, lastY);
      }
    }

    pinEl.addEventListener('pointerup', finishDrag);
    pinEl.addEventListener('pointercancel', finishDrag);
  }

  /* ---------- Common SVG Sub-elements ---------- */

  function buildGridLinesSvg(step) {
    var parts = [];
    for (var x = step; x < 1200; x += step) {
      parts.push('<line class="map-grid-line" x1="' + x + '" y1="0" x2="' + x + '" y2="620" />');
    }
    for (var y = step; y < 620; y += step) {
      parts.push('<line class="map-grid-line" x1="0" y1="' + y + '" x2="1200" y2="' + y + '" />');
    }
    return parts.join('');
  }

  function buildCompassSvg(cx, cy) {
    return (
      '<g transform="translate(' + cx + ',' + cy + ')">' +
        '<circle cx="0" cy="0" r="24" fill="var(--sc-panel, #162235)" stroke="var(--sc-border-strong, #475569)" stroke-width="1.4" />' +
        '<circle cx="0" cy="0" r="19" fill="none" stroke="var(--sc-border, #334155)" stroke-width="0.8" stroke-dasharray="2 3" />' +
        '<polygon points="0,-16 5,2 0,-2 -5,2" fill="var(--sc-cyan, #38BDF8)" />' +
        '<polygon points="0,16 5,2 0,6 -5,2" fill="var(--sc-text-dim, #94A3B8)" opacity="0.55" />' +
        '<text x="0" y="-28" text-anchor="middle" class="map-label" style="font-weight:800;fill:var(--sc-cyan,#38BDF8);">N</text>' +
      '</g>'
    );
  }

  /* ---------- L0 Virtual Industrial Park SVG ---------- */

  function buildSiteParkSvg() {
    var grid = buildGridLinesSvg(60);
    var buildings = [
      { x: 120, y: 92, w: 235, h: 145, label: 'A栋 · 主生产厂房', sub: 'B1-RF · 洁净制造' },
      { x: 435, y: 92, w: 245, h: 145, label: 'B栋 · 精密装配厂房', sub: 'B1-RF · 装配测试' },
      { x: 765, y: 92, w: 255, h: 145, label: 'C栋 · 研发综合楼', sub: '1F-RF · 研发/办公' },
      { x: 145, y: 342, w: 265, h: 148, label: 'D栋 · 动力能源中心', sub: '冷站/变配电/空压' },
      { x: 515, y: 342, w: 280, h: 148, label: 'F栋 · 智能仓储物流', sub: '恒温恒湿高架库' }
    ];

    var bldgSvg = buildings.map(function (b) {
      var roofX = b.x + 12;
      var roofY = b.y + 12;
      var roofW = b.w - 24;
      var roofH = b.h - 24;
      return (
        '<g>' +
          '<rect class="map-bldg-shadow" x="' + (b.x + 10) + '" y="' + (b.y + 10) + '" width="' + b.w + '" height="' + b.h + '" rx="8" />' +
          '<rect class="map-bldg-body" x="' + b.x + '" y="' + b.y + '" width="' + b.w + '" height="' + b.h + '" rx="8" />' +
          '<rect class="map-bldg-roof" x="' + roofX + '" y="' + roofY + '" width="' + roofW + '" height="' + roofH + '" rx="5" />' +
          '<rect class="map-bldg-skylight" x="' + (roofX + 14) + '" y="' + (roofY + 14) + '" width="' + (roofW - 28) + '" height="16" rx="3" />' +
          '<rect class="map-bldg-skylight" x="' + (roofX + 14) + '" y="' + (roofY + roofH - 30) + '" width="' + (roofW - 28) + '" height="16" rx="3" />' +
          '<text class="map-bldg-watermark" x="' + (b.x + b.w / 2) + '" y="' + (b.y + b.h / 2 - 2) + '" text-anchor="middle">' + escapeHtml(b.label) + '</text>' +
          '<text class="map-label-dim" x="' + (b.x + b.w / 2) + '" y="' + (b.y + b.h / 2 + 16) + '" text-anchor="middle">' + escapeHtml(b.sub) + '</text>' +
        '</g>'
      );
    }).join('');

    return (
      '<svg class="scada-map-svg" xmlns="' + SVG_NS + '" viewBox="0 0 1200 620" preserveAspectRatio="xMidYMid meet">' +
        grid +
        /* Outer Park Perimeter Fence */
        '<rect class="map-fence" x="34" y="28" width="1132" height="564" rx="14" />' +
        '<rect fill="none" stroke="var(--sc-border, #334155)" stroke-width="1" stroke-dasharray="6 4" x="42" y="36" width="1116" height="548" rx="10" />' +

        /* Landscaping & Green Belts */
        '<rect class="map-green" x="56" y="48" width="1088" height="24" rx="6" />' +
        '<rect class="map-green" x="56" y="546" width="440" height="26" rx="6" />' +
        '<rect class="map-green" x="700" y="546" width="444" height="26" rx="6" />' +
        '<rect class="map-green" x="858" y="344" width="174" height="144" rx="12" />' +
        /* Ecological Detention Pond */
        '<ellipse class="map-water" cx="945" cy="416" rx="58" ry="34" />' +
        '<text class="map-label-dim" x="945" y="420" text-anchor="middle">生态雨水调蓄池</text>' +

        /* Main Park Road Network */
        '<path class="map-road" d="M 64 268 L 1136 268 L 1136 312 L 64 312 Z" />' +
        '<path class="map-road" d="M 378 76 L 414 76 L 414 542 L 378 542 Z" />' +
        '<path class="map-road" d="M 702 76 L 738 76 L 738 312 L 702 312 Z" />' +
        '<path class="map-road" d="M 550 510 L 650 510 L 650 594 L 550 594 Z" />' +
        /* Road Center Dashed Lines */
        '<line class="map-road-dash" x1="80" y1="290" x2="1120" y2="290" />' +
        '<line class="map-road-dash" x1="396" y1="88" x2="396" y2="530" />' +
        '<line class="map-road-dash" x1="720" y1="88" x2="720" y2="290" />' +
        '<line class="map-road-dash" x1="600" y1="518" x2="600" y2="588" />' +
        '<text class="map-label-dim" x="1028" y="286" text-anchor="middle">园区东西主干道</text>' +
        '<text class="map-label" x="600" y="576" text-anchor="middle">园区南主入口 · 门岗</text>' +

        /* Underground Utility Tunnel (Chilled Water & Power) */
        '<path class="map-corridor-chw" d="M 278 342 L 278 278 L 238 278 L 238 237 M 278 278 L 558 278 L 558 237 M 558 278 L 890 278 L 890 237 M 278 342 L 456 342 L 456 416 L 515 416" />' +
        '<path class="map-corridor-pwr" d="M 310 342 L 310 302 L 905 302 L 905 237 M 310 302 L 210 302 L 210 237 M 410 434 L 515 434" />' +

        /* 5 Modern Factory Buildings */
        bldgSvg +

        /* Compass */
        buildCompassSvg(1106, 102) +

        /* Legend Box (Bottom Left) */
        '<g transform="translate(58, 502)">' +
          '<rect x="0" y="0" width="308" height="34" rx="6" fill="var(--sc-panel, #162235)" stroke="var(--sc-border, #334155)" stroke-width="1" />' +
          '<line class="map-corridor-chw" x1="12" y1="17" x2="42" y2="17" />' +
          '<text class="map-label-dim" x="48" y="21">地下冷冻水/工艺管廊</text>' +
          '<line class="map-corridor-pwr" x1="168" y1="17" x2="198" y2="17" />' +
          '<text class="map-label-dim" x="204" y="21">高压供电缆沟</text>' +
        '</g>' +

        /* Scale Bar (Bottom Right) */
        '<g transform="translate(1010, 514)">' +
          '<line x1="0" y1="10" x2="110" y2="10" stroke="var(--sc-text-dim, #94A3B8)" stroke-width="2" />' +
          '<line x1="0" y1="4" x2="0" y2="14" stroke="var(--sc-text-dim, #94A3B8)" stroke-width="2" />' +
          '<line x1="55" y1="6" x2="55" y2="14" stroke="var(--sc-text-dim, #94A3B8)" stroke-width="1.5" />' +
          '<line x1="110" y1="4" x2="110" y2="14" stroke="var(--sc-text-dim, #94A3B8)" stroke-width="2" />' +
          '<text class="map-label-dim" x="0" y="0">0</text>' +
          '<text class="map-label-dim" x="55" y="0" text-anchor="middle">50m</text>' +
          '<text class="map-label-dim" x="110" y="0" text-anchor="end">100m</text>' +
        '</g>' +
      '</svg>'
    );
  }

  /* ---------- L1 Architectural Floor Plan SVGs (B1 / 1F / 2F / 3F / RF) ---------- */

  function buildAxisGridSvg() {
    var xAxes = [
      { x: 110, lbl: 'A' }, { x: 270, lbl: 'B' }, { x: 430, lbl: 'C' },
      { x: 590, lbl: 'D' }, { x: 750, lbl: 'E' }, { x: 910, lbl: 'F' }, { x: 1070, lbl: 'G' }
    ];
    var yAxes = [
      { y: 100, lbl: '1' }, { y: 245, lbl: '2' }, { y: 390, lbl: '3' }, { y: 530, lbl: '4' }
    ];
    var out = [];
    for (var i = 0; i < xAxes.length; i++) {
      var xa = xAxes[i];
      out.push('<line class="fp-axis-line" x1="' + xa.x + '" y1="68" x2="' + xa.x + '" y2="572" />');
      out.push('<circle class="fp-axis-circle" cx="' + xa.x + '" cy="48" r="10" />');
      out.push('<text class="fp-axis-text" x="' + xa.x + '" y="52" text-anchor="middle">' + xa.lbl + '</text>');
    }
    for (var j = 0; j < yAxes.length; j++) {
      var ya = yAxes[j];
      out.push('<line class="fp-axis-line" x1="72" y1="' + ya.y + '" x2="1128" y2="' + ya.y + '" />');
      out.push('<circle class="fp-axis-circle" cx="46" cy="' + ya.y + '" r="10" />');
      out.push('<text class="fp-axis-text" x="46" y="' + (ya.y + 4) + '" text-anchor="middle">' + ya.lbl + '</text>');
    }
    return out.join('');
  }

  function renderZonesSvg(zones) {
    return zones.map(function (z) {
      var cls = z.cls || 'fp-zone';
      var cx = z.x + z.w / 2;
      var cy = z.y + z.h / 2;
      var subHtml = z.sub
        ? '<text class="fp-zone-sub" x="' + cx + '" y="' + (cy + 14) + '" text-anchor="middle">' + escapeHtml(z.sub) + '</text>'
        : '';
      var titleY = z.sub ? cy - 4 : cy + 4;
      return (
        '<g>' +
          '<rect class="' + cls + '" x="' + z.x + '" y="' + z.y + '" width="' + z.w + '" height="' + z.h + '" rx="6" />' +
          '<text class="fp-zone-title" x="' + cx + '" y="' + titleY + '" text-anchor="middle">' + escapeHtml(z.title) + '</text>' +
          subHtml +
        '</g>'
      );
    }).join('');
  }

  function getFloorZonesSpec(floorNo) {
    var key = String(floorNo || '').toUpperCase().trim();
    if (key === 'B1') {
      return {
        subtitle: 'B1 地下动力与水处理层 · Utility & Chiller Plant Basement',
        zones: [
          { x: 96, y: 88, w: 368, h: 196, cls: 'fp-zone-cyan', title: '冷冻机房', sub: 'CHILLER PLANT · 离心/螺杆主机' },
          { x: 478, y: 88, w: 264, h: 196, cls: 'fp-zone-cyan', title: '水泵换热站', sub: 'PUMP & HEAT EXCHANGER' },
          { x: 756, y: 88, w: 348, h: 196, cls: 'fp-zone-green', title: '纯水站 (RO/EDI)', sub: 'PURE WATER SYSTEM' },
          { x: 96, y: 296, w: 1008, h: 52, cls: 'fp-zone-corridor', title: 'B1 设备吊装与检修主通道', sub: '' },
          { x: 96, y: 360, w: 340, h: 190, cls: 'fp-zone-amber', title: '污水处理站 (WWT)', sub: 'WASTEWATER TREATMENT' },
          { x: 450, y: 360, w: 292, h: 190, cls: 'fp-zone', title: '真空泵房', sub: 'VACUUM PUMP ROOM' },
          { x: 756, y: 360, w: 348, h: 190, cls: 'fp-zone-cyan', title: '消防水池间', sub: 'FIRE WATER TANK & PUMPS' }
        ]
      };
    }
    if (key === '1F') {
      return {
        subtitle: '1F 动力配电与装配生产层 · Power & Assembly Floor',
        zones: [
          { x: 96, y: 88, w: 248, h: 204, cls: 'fp-zone-amber', title: '变配电室', sub: '10kV/0.4kV SUBSTATION' },
          { x: 358, y: 88, w: 236, h: 204, cls: 'fp-zone-amber', title: 'UPS / 柴发机房', sub: 'UPS & DIESEL GENSET' },
          { x: 608, y: 88, w: 242, h: 204, cls: 'fp-zone-cyan', title: '空压机站', sub: 'CDA COMPRESSOR STATION' },
          { x: 864, y: 88, w: 240, h: 204, cls: 'fp-zone-cyan', title: '制氮气体站', sub: 'N2 GAS GENERATION' },
          { x: 96, y: 306, w: 500, h: 244, cls: 'fp-zone-green', title: '1F 装配车间', sub: 'ASSEMBLY WORKSHOP' },
          { x: 610, y: 306, w: 254, h: 244, cls: 'fp-zone-cyan', title: '1F 空调机房', sub: '1F AHU / MAU ROOM' },
          { x: 878, y: 306, w: 226, h: 244, cls: 'fp-zone-core', title: '大堂', sub: 'MAIN LOBBY & RECEPTION' }
        ]
      };
    }
    if (key === '2F') {
      return {
        subtitle: '2F 洁净制造生产层 · Cleanroom Production Floor',
        zones: [
          { x: 96, y: 88, w: 416, h: 254, cls: 'fp-zone-cyan', title: '2F 洁净生产车间 A 区', sub: 'ISO CLASS 7 CLEANROOM A' },
          { x: 526, y: 88, w: 352, h: 254, cls: 'fp-zone-cyan', title: '2F 洁净生产车间 B 区', sub: 'ISO CLASS 7 CLEANROOM B' },
          { x: 892, y: 88, w: 212, h: 254, cls: 'fp-zone-green', title: '2F 空调机房', sub: '2F AHU / MAU ROOM' },
          { x: 96, y: 356, w: 1008, h: 58, cls: 'fp-zone-corridor', title: '洁净走廊', sub: 'CLEAN CORRIDOR & AIR SHOWER' },
          { x: 96, y: 428, w: 1008, h: 122, cls: 'fp-zone-amber', title: '工艺夹层', sub: 'SUB-FAB / PROCESS UTILITY INTERSTITIAL' }
        ]
      };
    }
    if (key === '3F') {
      return {
        subtitle: '3F 精密制造与研发办公层 · Precision Mfg & R&D Floor',
        zones: [
          { x: 96, y: 88, w: 468, h: 286, cls: 'fp-zone-cyan', title: '3F 精密制造车间', sub: 'PRECISION MANUFACTURING' },
          { x: 578, y: 88, w: 312, h: 286, cls: 'fp-zone-green', title: '研发实验室', sub: 'R&D TESTING LAB' },
          { x: 904, y: 88, w: 200, h: 286, cls: 'fp-zone-amber', title: '3F 空调机房', sub: '3F AHU ROOM' },
          { x: 96, y: 388, w: 694, h: 162, cls: 'fp-zone', title: '办公区', sub: 'ENGINEERING & ADMIN OFFICE' },
          { x: 804, y: 388, w: 300, h: 162, cls: 'fp-zone-core', title: '核心筒', sub: 'ELEVATOR / STAIR / RISER CORE' }
        ]
      };
    }
    if (key === 'RF') {
      return {
        subtitle: 'RF 屋面冷源与环保排风层 · Roof Mechanical Platform',
        zones: [
          { x: 96, y: 88, w: 486, h: 206, cls: 'fp-zone-cyan', title: '冷却塔平台', sub: 'COOLING TOWER DECK' },
          { x: 596, y: 88, w: 508, h: 206, cls: 'fp-zone-amber', title: '热泵与保温水箱区', sub: 'HEAT PUMP & INSULATED WATER TANK' },
          { x: 96, y: 306, w: 1008, h: 48, cls: 'fp-zone-corridor', title: '设备检修通道', sub: 'ROOF MAINTENANCE WALKWAY' },
          { x: 96, y: 366, w: 486, h: 184, cls: 'fp-zone-green', title: '屋面新风区', sub: 'ROOFTOP MAU / FRESH AIR INTAKE' },
          { x: 596, y: 366, w: 508, h: 184, cls: 'fp-zone-amber', title: '废气洗涤塔与排风区', sub: 'EXHAUST SCRUBBER & EAF PLATFORM' }
        ]
      };
    }
    return {
      subtitle: (key || '标准层') + ' 建筑平面分区图 · Standard Floor Plan',
      zones: [
        { x: 96, y: 88, w: 480, h: 210, cls: 'fp-zone-cyan', title: '主工艺区 A', sub: 'PROCESS AREA A' },
        { x: 592, y: 88, w: 512, h: 210, cls: 'fp-zone-green', title: '主工艺区 B', sub: 'PROCESS AREA B' },
        { x: 96, y: 312, w: 1008, h: 46, cls: 'fp-zone-corridor', title: '主走廊', sub: '' },
        { x: 96, y: 372, w: 680, h: 178, cls: 'fp-zone', title: '辅助与办公区', sub: 'SUPPORT AREA' },
        { x: 792, y: 372, w: 312, h: 178, cls: 'fp-zone-core', title: '空调机房与核心筒', sub: 'AHU & CORE' }
      ]
    };
  }

  function buildFloorPlanSvg(floorData) {
    var floorNo = floorData && floorData.floor_no ? String(floorData.floor_no).toUpperCase() : '';
    var spec = getFloorZonesSpec(floorNo);
    var bldgTitle = (floorData && (floorData.building_name || floorData.building_code)) || '';
    var floorTitle = (floorData && (floorData.floor_name || floorData.floor_no)) || '';
    var headerText = [bldgTitle, floorTitle].filter(Boolean).join(' · ') || spec.subtitle;

    return (
      '<svg class="scada-map-svg" xmlns="' + SVG_NS + '" viewBox="0 0 1200 620" preserveAspectRatio="xMidYMid meet">' +
        buildGridLinesSvg(50) +
        buildAxisGridSvg() +
        /* Main Architectural Floor Slab */
        '<rect class="fp-shell" x="80" y="72" width="1040" height="494" rx="10" />' +
        renderZonesSvg(spec.zones) +
        /* Footer Title Block */
        '<g transform="translate(80, 578)">' +
          '<text class="map-label" x="0" y="14">' + escapeHtml(headerText) + ' — ' + escapeHtml(spec.subtitle) + '</text>' +
        '</g>' +
        buildCompassSvg(1154, 540) +
      '</svg>'
    );
  }

  /* ---------- Public API 1: renderSiteOverview ---------- */

  function renderSiteOverview(container, overviewData, opts) {
    if (!container) return;
    ensureStyles();

    var data = overviewData || {};
    var options = opts || {};
    var buildings = Array.isArray(data.buildings) ? data.buildings : [];
    var editMode = !!options.editMode;
    var mapUrl = sanitizeUrl(data.site_map_url);

    container.innerHTML = '';

    var stage = document.createElement('div');
    stage.className = 'scada-map-stage';

    /* Bottom Layer: Custom Image or Virtual Park SVG */
    var bgLayer = document.createElement('div');
    bgLayer.className = 'scada-map-bg-layer';
    if (mapUrl) {
      var img = document.createElement('img');
      img.className = 'scada-map-img';
      img.src = mapUrl;
      img.alt = '园区总览底图';
      bgLayer.appendChild(img);
    } else {
      bgLayer.innerHTML = buildSiteParkSvg();
    }
    stage.appendChild(bgLayer);

    /* Top-left HUD */
    var hudTl = document.createElement('div');
    hudTl.className = 'scada-map-hud-tl';
    var titlePill = document.createElement('div');
    titlePill.className = 'scada-map-badge-pill';
    titlePill.textContent = 'L0 园区总览 · ' + buildings.length + ' 栋建筑';
    hudTl.appendChild(titlePill);
    if (editMode) {
      var editPill = document.createElement('div');
      editPill.className = 'scada-map-badge-pill scada-map-edit-pill';
      editPill.textContent = '点位编辑模式 · 拖拽建筑卡片调整坐标';
      hudTl.appendChild(editPill);
    }
    stage.appendChild(hudTl);

    /* Top Layer: Interactive Building Pins */
    var pinsLayer = document.createElement('div');
    pinsLayer.className = 'scada-map-pins-layer';

    var defaultCoords = [
      { x: 20, y: 27 },
      { x: 46, y: 27 },
      { x: 74, y: 27 },
      { x: 23, y: 67 },
      { x: 55, y: 67 }
    ];

    for (var i = 0; i < buildings.length; i++) {
      (function (b, idx) {
        var def = defaultCoords[idx % defaultCoords.length];
        var xPct = clampPct(b.pos_x, def.x);
        var yPct = clampPct(b.pos_y, def.y);
        var alarmCount = Number(b.alarm_count) || 0;
        var runCount = Number(b.running_count) || 0;
        var devCount = Number(b.device_count) || 0;
        var hasAlarm = alarmCount > 0;
        var isRunning = runCount > 0;

        var pin = document.createElement('div');
        pin.className = 'scada-map-bldg-pin' + (hasAlarm ? ' has-alarm' : '');
        pin.style.left = xPct + '%';
        pin.style.top = yPct + '%';
        pin.setAttribute('data-building-code', b.code || '');

        var dotClass = hasAlarm ? 'is-alarm' : (isRunning ? 'is-run' : '');
        var displayName = b.name || b.code || ('建筑 ' + (idx + 1));

        pin.innerHTML =
          '<div class="scada-map-pin-head">' +
            '<div class="scada-map-pin-title-wrap">' +
              '<span class="scada-map-dot ' + dotClass + '"></span>' +
              '<span class="scada-map-pin-title">' + escapeHtml(displayName) + '</span>' +
            '</div>' +
          '</div>' +
          '<div class="scada-map-bldg-stats">' +
            '<div class="scada-map-stat-cell">' +
              '<span class="scada-map-stat-lbl">运行 / 总数</span>' +
              '<span class="scada-map-stat-val scada-num">' + escapeHtml(runCount) + ' / ' + escapeHtml(devCount) + '</span>' +
            '</div>' +
            '<div class="scada-map-stat-cell">' +
              '<span class="scada-map-stat-lbl">估算功率</span>' +
              '<span class="scada-map-stat-val scada-num is-power">' + escapeHtml(formatPower(b.power_kw)) + ' kW</span>' +
            '</div>' +
          '</div>' +
          (hasAlarm ? '<span class="scada-map-alarm-badge" title="未确认告警">' + escapeHtml(alarmCount) + '</span>' : '');

        bindPinInteraction(pin, stage, {
          editMode: editMode,
          initialX: xPct,
          initialY: yPct,
          onClick: function () {
            if (typeof options.onSelectBuilding === 'function') {
              options.onSelectBuilding(b.code);
            }
          },
          onDrag: function (nx, ny) {
            if (typeof options.onDragBuilding === 'function') {
              options.onDragBuilding(b.code, nx, ny);
            }
          }
        });

        pinsLayer.appendChild(pin);
      })(buildings[i], i);
    }

    stage.appendChild(pinsLayer);
    container.appendChild(stage);
  }

  /* ---------- Public API 2: renderFloorMap ---------- */

  function shouldShowChillerPlantBtn(floorData) {
    if (!floorData) return false;
    var fn = String(floorData.floor_no || '').toUpperCase().trim();
    if (fn === 'B1' || fn === 'RF') return true;
    var devices = Array.isArray(floorData.devices) ? floorData.devices : [];
    for (var i = 0; i < devices.length; i++) {
      var eq = String((devices[i] && devices[i].equipment_type) || '').toLowerCase().trim();
      if (eq === 'chiller' || eq === 'pump_station' || eq === 'cooling_tower') {
        return true;
      }
    }
    return false;
  }

  function shouldShowAirStationBtn(floorData) {
    if (!floorData) return false;
    var fn = String(floorData.floor_no || '').toUpperCase().trim();
    if (fn === '1F') return true;
    var devices = Array.isArray(floorData.devices) ? floorData.devices : [];
    for (var i = 0; i < devices.length; i++) {
      var eq = String((devices[i] && devices[i].equipment_type) || '').toLowerCase().trim();
      if (eq === 'air_compressor' || eq === 'gas_station') {
        return true;
      }
    }
    return false;
  }

  function renderFloorMap(container, floorData, opts) {
    if (!container) return;
    ensureStyles();

    var data = floorData || {};
    var options = opts || {};
    var devices = Array.isArray(data.devices) ? data.devices : [];
    var editMode = !!options.editMode;
    var mapUrl = sanitizeUrl(data.map_url);

    container.innerHTML = '';

    var stage = document.createElement('div');
    stage.className = 'scada-map-stage';

    /* Bottom Layer: Custom Floor Image or Architectural Floor Plan SVG */
    var bgLayer = document.createElement('div');
    bgLayer.className = 'scada-map-bg-layer';
    if (mapUrl) {
      var img = document.createElement('img');
      img.className = 'scada-map-img';
      img.src = mapUrl;
      img.alt = '楼层平面底图';
      bgLayer.appendChild(img);
    } else {
      bgLayer.innerHTML = buildFloorPlanSvg(data);
    }
    stage.appendChild(bgLayer);

    /* Top-left HUD */
    var hudTl = document.createElement('div');
    hudTl.className = 'scada-map-hud-tl';
    var titleText = [
      data.building_name || data.building_code || '',
      data.floor_name || data.floor_no || ''
    ].filter(Boolean).join(' · ');
    var floorPill = document.createElement('div');
    floorPill.className = 'scada-map-badge-pill';
    floorPill.textContent = (titleText || 'L1 楼层平面') + ' · ' + devices.length + ' 台设备';
    hudTl.appendChild(floorPill);

    if (editMode) {
      var editPill = document.createElement('div');
      editPill.className = 'scada-map-badge-pill scada-map-edit-pill';
      editPill.textContent = '点位编辑模式 · 拖拽设备调整位置';
      hudTl.appendChild(editPill);
    }
    stage.appendChild(hudTl);

    /* Top-right Action Buttons: Open Chiller Plant L2 / Air Station L2 */
    var showChillerBtn = shouldShowChillerPlantBtn(data);
    var showAirBtn = shouldShowAirStationBtn(data);
    if (showChillerBtn || showAirBtn) {
      var hudTr = document.createElement('div');
      hudTr.className = 'scada-map-hud-tr';
      if (showChillerBtn) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'scada-map-chiller-btn';
        btn.textContent = '查看冷站群控总图 (L2)';
        btn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          if (typeof options.onOpenChillerPlant === 'function') {
            options.onOpenChillerPlant(data.building_code);
          }
        });
        hudTr.appendChild(btn);
      }
      if (showAirBtn) {
        var airBtn = document.createElement('button');
        airBtn.type = 'button';
        airBtn.className = 'scada-map-chiller-btn';
        airBtn.textContent = '空压与气体站总图 (L2)';
        airBtn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          if (typeof options.onOpenAirStation === 'function') {
            options.onOpenAirStation(data.building_code);
          }
        });
        hudTr.appendChild(airBtn);
      }
      stage.appendChild(hudTr);
    }

    /* Top Layer: Interactive Device Pins */
    var pinsLayer = document.createElement('div');
    pinsLayer.className = 'scada-map-pins-layer';

    for (var i = 0; i < devices.length; i++) {
      (function (dev, idx) {
        var col = idx % 4;
        var row = Math.floor(idx / 4);
        var fallbackX = 20 + col * 20;
        var fallbackY = 26 + (row % 3) * 24;
        var xPct = clampPct(dev.pos_x, fallbackX);
        var yPct = clampPct(dev.pos_y, fallbackY);

        var alarmCount = Number(dev.alarm_count) || 0;
        var hasFault = !!dev.has_fault;
        var isRunning = !!dev.is_running;
        var badge = getEquipmentBadge(dev.equipment_type);
        var metrics = extractSummaryMetrics(dev.summary_metrics);

        var pin = document.createElement('div');
        pin.className = 'scada-map-dev-pin' + (hasFault ? ' has-fault' : '');
        pin.style.left = xPct + '%';
        pin.style.top = yPct + '%';
        pin.setAttribute('data-device-id', dev.id !== undefined && dev.id !== null ? String(dev.id) : '');

        var dotClass = hasFault ? 'is-alarm' : (isRunning ? 'is-run' : '');
        var toneClass = badge.tone === 'amber' ? ' tone-amber' : (badge.tone === 'slate' ? ' tone-slate' : '');

        var metricsHtml = '';
        if (metrics.length > 0) {
          metricsHtml = '<div class="scada-map-dev-metrics">' +
            metrics.map(function (m) {
              return (
                '<div class="scada-map-metric-row">' +
                  (m.label ? '<span class="scada-map-metric-k">' + escapeHtml(m.label) + '</span>' : '') +
                  '<span class="scada-map-metric-v scada-num">' + escapeHtml(m.value) + '</span>' +
                '</div>'
              );
            }).join('') +
          '</div>';
        }

        pin.innerHTML =
          '<div class="scada-map-dev-top">' +
            '<span class="scada-map-dot ' + dotClass + '"></span>' +
            '<span class="scada-map-type-tag' + toneClass + '">' + escapeHtml(badge.label) + '</span>' +
            '<span class="scada-map-dev-name" title="' + escapeHtml(dev.name || '') + '">' + escapeHtml(dev.name || ('设备 #' + (idx + 1))) + '</span>' +
          '</div>' +
          metricsHtml +
          (alarmCount > 0 ? '<span class="scada-map-alarm-badge" title="未确认告警">' + escapeHtml(alarmCount) + '</span>' : '');

        bindPinInteraction(pin, stage, {
          editMode: editMode,
          initialX: xPct,
          initialY: yPct,
          onClick: function () {
            if (typeof options.onSelectDevice === 'function') {
              options.onSelectDevice(dev.id);
            }
          },
          onDrag: function (nx, ny) {
            if (typeof options.onDragDevice === 'function') {
              options.onDragDevice(dev.id, nx, ny);
            }
          }
        });

        pinsLayer.appendChild(pin);
      })(devices[i], i);
    }

    stage.appendChild(pinsLayer);
    container.appendChild(stage);
  }

  /* ---------- Export ---------- */

  global.QecsScadaMaps = {
    renderSiteOverview: renderSiteOverview,
    renderFloorMap: renderFloorMap
  };
})(typeof window !== 'undefined' ? window : this);
