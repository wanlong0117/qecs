/* 能耗报表四级可折叠菜单视图（栋别 -> 楼层 -> 用电类型 -> 计量表）
 * 导出 window.QecsReportTree = { render(container, hierarchyData, opts) }
 */
(function () {
  "use strict";

  const PURPOSE_META = {
    production: { label: "生产用电", color: "#0f766e" },
    process:    { label: "制程用电", color: "#2563eb" },
    hvac:       { label: "空调用电", color: "#d97706" },
    lighting:   { label: "照明用电", color: "#7c3aed" },
    total:      { label: "总表计量", color: "#475569" },
    other:      { label: "其他公用", color: "#64748b" },
  };
  const PURPOSE_ORDER = ["production", "process", "hvac", "lighting", "total", "other"];

  function purposeLabel(code, fallback) {
    if (fallback) return String(fallback);
    return (PURPOSE_META[code] && PURPOSE_META[code].label) || "其他公用";
  }

  function purposeColor(code) {
    return (PURPOSE_META[code] && PURPOSE_META[code].color) || "#64748b";
  }

  function fmtNum(val, digits) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "0.00";
    return n.toLocaleString("zh-CN", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    });
  }

  function escHtml(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function ensureStyles() {
    if (document.getElementById("qecs-report-tree-style")) return;
    const style = document.createElement("style");
    style.id = "qecs-report-tree-style";
    style.textContent = [
      ".qrt-root{display:flex;flex-direction:column;gap:12px;margin-top:12px;color:var(--ink);font-family:var(--font);}",
      ".qrt-toolbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;padding:8px 10px;background:var(--surface-2);border:1px solid var(--line);border-radius:var(--radius);}",
      ".qrt-tb-group{display:flex;align-items:center;gap:6px;flex-wrap:wrap;}",
      ".qrt-tb-btn{padding:5px 10px;font-size:12px;line-height:1.3;border:1px solid var(--line-strong);border-radius:var(--radius);background:var(--surface);color:var(--ink-2);cursor:pointer;transition:background .12s,border-color .12s,color .12s;}",
      ".qrt-tb-btn:hover{background:var(--surface-3);color:var(--ink);}",
      ".qrt-tb-btn.active{background:var(--brand);border-color:var(--brand);color:var(--on-brand);font-weight:600;}",
      ".qrt-tb-note{font-size:12px;color:var(--muted);}",
      ".qrt-layout{display:grid;grid-template-columns:300px minmax(0,1fr);gap:14px;align-items:start;}",
      ".qrt-layout.qrt-flat-mode{grid-template-columns:minmax(0,1fr);}",
      ".qrt-tree-pane{background:var(--surface-2);border:1px solid var(--line);border-radius:var(--radius);max-height:680px;overflow:auto;padding:6px;}",
      ".qrt-layout.qrt-flat-mode .qrt-tree-pane{display:none;}",
      ".qrt-node-row{display:flex;align-items:center;gap:6px;padding:6px 8px;border-radius:var(--radius);cursor:pointer;font-size:12.5px;line-height:1.35;color:var(--ink);user-select:none;transition:background .1s;}",
      ".qrt-node-row:hover{background:var(--surface-3);}",
      ".qrt-node-row.selected{background:var(--brand-soft);color:var(--brand-ink);font-weight:600;}",
      ".qrt-node-lv0{padding-left:8px;font-weight:600;border-bottom:1px solid var(--line);margin-bottom:4px;padding-bottom:8px;}",
      ".qrt-node-lv1{padding-left:10px;font-weight:600;}",
      ".qrt-node-lv2{padding-left:24px;}",
      ".qrt-node-lv3{padding-left:38px;}",
      ".qrt-node-lv4{padding-left:52px;font-size:12px;color:var(--ink-2);}",
      ".qrt-node-lv4.selected{color:var(--brand-ink);}",
      ".qrt-caret{width:16px;height:16px;flex:0 0 16px;display:inline-flex;align-items:center;justify-content:center;font-size:10px;color:var(--muted);border-radius:3px;}",
      ".qrt-caret:hover{background:var(--line);color:var(--ink);}",
      ".qrt-caret-empty{width:16px;flex:0 0 16px;}",
      ".qrt-dot{width:8px;height:8px;border-radius:50%;flex:0 0 8px;}",
      ".qrt-label{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}",
      ".qrt-val{flex:0 0 auto;font-size:11.5px;color:var(--muted);font-variant-numeric:tabular-nums;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;}",
      ".qrt-node-row.selected .qrt-val{color:var(--brand-ink);}",
      ".qrt-detail-pane{display:flex;flex-direction:column;gap:12px;min-width:0;}",
      ".qrt-breadcrumb{display:flex;flex-wrap:wrap;align-items:center;gap:6px;font-size:12.5px;color:var(--muted);padding:2px 0;}",
      ".qrt-crumb{background:none;border:0;padding:2px 4px;border-radius:3px;color:var(--ink-2);cursor:pointer;font:inherit;}",
      ".qrt-crumb:hover{background:var(--surface-3);color:var(--ink);}",
      ".qrt-crumb-cur{color:var(--ink);font-weight:600;padding:2px 4px;}",
      ".qrt-crumb-sep{color:var(--muted);opacity:.65;}",
      ".qrt-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;}",
      ".qrt-kpi{background:var(--surface-2);border:1px solid var(--line);border-radius:var(--radius);padding:10px 12px;}",
      ".qrt-kpi-title{font-size:11.5px;color:var(--muted);margin-bottom:4px;}",
      ".qrt-kpi-num{font-size:18px;font-weight:700;color:var(--ink);font-variant-numeric:tabular-nums;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;}",
      ".qrt-kpi-unit{font-size:11.5px;font-weight:400;color:var(--muted);margin-left:3px;}",
      ".qrt-bars-card{background:var(--surface-2);border:1px solid var(--line);border-radius:var(--radius);padding:10px 12px;}",
      ".qrt-bars-title{font-size:12px;font-weight:600;color:var(--ink-2);margin-bottom:8px;display:flex;justify-content:space-between;align-items:center;}",
      ".qrt-bar-list{display:flex;flex-direction:column;gap:7px;}",
      ".qrt-bar-item{display:grid;grid-template-columns:92px minmax(0,1fr) 128px;gap:10px;align-items:center;font-size:12px;}",
      ".qrt-bar-name{display:flex;align-items:center;gap:6px;color:var(--ink);white-space:nowrap;}",
      ".qrt-bar-track{height:8px;background:var(--surface-3);border-radius:99px;overflow:hidden;}",
      ".qrt-bar-fill{height:100%;border-radius:99px;min-width:2px;transition:width .2s ease;}",
      ".qrt-bar-stat{text-align:right;color:var(--ink-2);font-variant-numeric:tabular-nums;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;white-space:nowrap;}",
      ".qrt-table-wrap{border:1px solid var(--line);border-radius:var(--radius);overflow-x:auto;background:var(--surface);}",
      ".qrt-table{width:100%;border-collapse:collapse;font-size:12.5px;}",
      ".qrt-table th{position:sticky;top:0;background:var(--surface-2);color:var(--ink-2);font-weight:600;text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);white-space:nowrap;}",
      ".qrt-table td{padding:7px 10px;border-bottom:1px solid var(--line);color:var(--ink);vertical-align:middle;}",
      ".qrt-table tbody tr:last-child td{border-bottom:0;}",
      ".qrt-table tbody tr:hover{background:var(--surface-2);}",
      ".qrt-table th.qrt-num,.qrt-table td.qrt-num{text-align:right;font-variant-numeric:tabular-nums;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;white-space:nowrap;}",
      ".qrt-tag{display:inline-flex;align-items:center;gap:5px;padding:2px 7px;border-radius:99px;font-size:11.5px;background:var(--surface-3);color:var(--ink);white-space:nowrap;}",
      ".qrt-empty{padding:28px 16px;text-align:center;color:var(--muted);font-size:13px;background:var(--surface-2);border:1px dashed var(--line-strong);border-radius:var(--radius);}",
      "@media (max-width: 960px){.qrt-layout{grid-template-columns:minmax(0,1fr);}.qrt-tree-pane{max-height:320px;}.qrt-kpis{grid-template-columns:repeat(2,minmax(0,1fr));}}",
      "@media (max-width: 560px){.qrt-kpis{grid-template-columns:minmax(0,1fr);}.qrt-bar-item{grid-template-columns:80px minmax(0,1fr) 104px;}}",
    ].join("\n");
    document.head.appendChild(style);
  }

  function collectMetersFromBuilding(b) {
    const out = [];
    (b.floors || []).forEach((f) => {
      (f.categories || []).forEach((c) => {
        (c.meters || []).forEach((m) => out.push(m));
      });
    });
    return out;
  }

  function collectMetersFromFloor(f) {
    const out = [];
    (f.categories || []).forEach((c) => {
      (c.meters || []).forEach((m) => out.push(m));
    });
    return out;
  }

  function collectAllMeters(data) {
    const out = [];
    (data.buildings || []).forEach((b) => {
      collectMetersFromBuilding(b).forEach((m) => out.push(m));
    });
    return out;
  }

  function summarizeMeters(meters, plantTotalKwh) {
    const byPurposeMap = {};
    let hasSub = false;
    let hasTot = false;
    meters.forEach((m) => {
      const p = m.purpose || "other";
      if (p === "total") hasTot = true;
      else hasSub = true;
      if (!byPurposeMap[p]) {
        byPurposeMap[p] = {
          purpose: p,
          label: purposeLabel(p, m.purpose_label),
          kwh: 0,
          cost: 0,
        };
      }
      byPurposeMap[p].kwh += Number(m.kwh) || 0;
      byPurposeMap[p].cost += Number(m.cost) || 0;
    });

    const excludesTotal = hasSub && hasTot;
    let kwh = 0;
    let cost = 0;
    Object.keys(byPurposeMap).forEach((p) => {
      if (excludesTotal && p === "total") return;
      kwh += byPurposeMap[p].kwh;
      cost += byPurposeMap[p].cost;
    });

    const byPurpose = PURPOSE_ORDER
      .filter((p) => byPurposeMap[p])
      .map((p) => {
        const item = byPurposeMap[p];
        const pct = kwh > 0 ? Math.round((item.kwh / kwh) * 1000) / 10 : 0;
        return {
          purpose: p,
          label: item.label,
          kwh: Math.round(item.kwh * 100) / 100,
          cost: Math.round(item.cost * 100) / 100,
          pct: pct,
        };
      });

    const sharePct = plantTotalKwh > 0
      ? Math.round((kwh / plantTotalKwh) * 1000) / 10
      : 0;

    return {
      kwh: Math.round(kwh * 100) / 100,
      cost: Math.round(cost * 100) / 100,
      meterCount: meters.length,
      sharePct: Math.min(100, sharePct),
      excludesTotal: excludesTotal,
      byPurpose: byPurpose,
    };
  }

  function flattenMeterRows(meters) {
    const rows = [];
    meters.forEach((m) => {
      const mRows = Array.isArray(m.rows) && m.rows.length ? m.rows : [
        { period: "—", kwh: m.kwh, cost: m.cost, coverage_hours: m.coverage_hours },
      ];
      mRows.forEach((r) => {
        rows.push({
          building_name: m.building_name || "其他",
          floor_name: m.floor_name || "公共层",
          purpose: m.purpose || "other",
          purpose_label: purposeLabel(m.purpose, m.purpose_label),
          meter_name: m.meter_name || "",
          period: r.period || "—",
          kwh: Number(r.kwh) || 0,
          cost: Number(r.cost) || 0,
          coverage_hours: r.coverage_hours,
        });
      });
    });
    return rows;
  }

  function render(container, hierarchyData, opts) {
    if (!container) return;
    ensureStyles();
    const data = hierarchyData || { kind: "daily", summary: {}, buildings: [] };
    const summary = data.summary || {};
    const buildings = Array.isArray(data.buildings) ? data.buildings : [];
    const options = opts || {};

    if (!buildings.length) {
      container.innerHTML =
        '<div class="qrt-empty">当前筛选条件下暂无能耗报表数据，请调整日期区间、节点或用电类型后重试。</div>';
      return;
    }

    const plantTotalKwh = Number(summary.total_kwh) || 0;
    const expanded = new Set();
    // 默认展开第一栋及其首层，方便立即可见四级结构又不杂乱
    if (buildings[0]) {
      const b0Key = "b:" + buildings[0].code;
      expanded.add(b0Key);
      if (buildings[0].floors && buildings[0].floors[0]) {
        const f0Key = b0Key + "|f:" + buildings[0].floors[0].floor_no;
        expanded.add(f0Key);
      }
    }

    const uiState = {
      selected: { level: 0 },
      viewMode: options.viewMode === "flat" ? "flat" : "tree",
    };

    function expandAll() {
      buildings.forEach((b) => {
        const bk = "b:" + b.code;
        expanded.add(bk);
        (b.floors || []).forEach((f) => {
          const fk = bk + "|f:" + f.floor_no;
          expanded.add(fk);
          (f.categories || []).forEach((c) => {
            expanded.add(fk + "|c:" + c.purpose);
          });
        });
      });
    }

    function collapseAll() {
      expanded.clear();
    }

    function resolveSelection() {
      const sel = uiState.selected;
      const crumbs = [{ label: "全厂汇总", sel: { level: 0 } }];
      if (uiState.viewMode === "flat" || sel.level === 0) {
        const meters = collectAllMeters(data);
        const stats = {
          kwh: Number(summary.total_kwh) || 0,
          cost: Number(summary.total_cost) || 0,
          meterCount: Number(summary.meter_count) || meters.length,
          sharePct: plantTotalKwh > 0 ? 100.0 : 0.0,
          excludesTotal: Boolean(summary.excludes_total_meters),
          byPurpose: Array.isArray(summary.by_purpose) ? summary.by_purpose : [],
        };
        return { crumbs, stats, meters };
      }

      const b = buildings.find((x) => x.code === sel.bCode);
      if (!b) {
        uiState.selected = { level: 0 };
        return resolveSelection();
      }
      crumbs.push({ label: b.name, sel: { level: 1, bCode: b.code } });
      if (sel.level === 1) {
        const meters = collectMetersFromBuilding(b);
        return { crumbs, stats: summarizeMeters(meters, plantTotalKwh), meters };
      }

      const f = (b.floors || []).find((x) => x.floor_no === sel.fNo);
      if (!f) {
        const meters = collectMetersFromBuilding(b);
        return { crumbs, stats: summarizeMeters(meters, plantTotalKwh), meters };
      }
      crumbs.push({ label: f.name, sel: { level: 2, bCode: b.code, fNo: f.floor_no } });
      if (sel.level === 2) {
        const meters = collectMetersFromFloor(f);
        return { crumbs, stats: summarizeMeters(meters, plantTotalKwh), meters };
      }

      const c = (f.categories || []).find((x) => x.purpose === sel.purpose);
      if (!c) {
        const meters = collectMetersFromFloor(f);
        return { crumbs, stats: summarizeMeters(meters, plantTotalKwh), meters };
      }
      crumbs.push({
        label: purposeLabel(c.purpose, c.label),
        sel: { level: 3, bCode: b.code, fNo: f.floor_no, purpose: c.purpose },
      });
      if (sel.level === 3) {
        const meters = c.meters || [];
        return { crumbs, stats: summarizeMeters(meters, plantTotalKwh), meters };
      }

      const m = (c.meters || []).find((x) => Number(x.meter_id) === Number(sel.meterId));
      if (!m) {
        const meters = c.meters || [];
        return { crumbs, stats: summarizeMeters(meters, plantTotalKwh), meters };
      }
      crumbs.push({
        label: m.meter_name,
        sel: { level: 4, bCode: b.code, fNo: f.floor_no, purpose: c.purpose, meterId: m.meter_id },
      });
      return { crumbs, stats: summarizeMeters([m], plantTotalKwh), meters: [m] };
    }

    function isSelected(level, bCode, fNo, purpose, meterId) {
      const s = uiState.selected;
      if (s.level !== level) return false;
      if (level >= 1 && s.bCode !== bCode) return false;
      if (level >= 2 && s.fNo !== fNo) return false;
      if (level >= 3 && s.purpose !== purpose) return false;
      if (level >= 4 && Number(s.meterId) !== Number(meterId)) return false;
      return true;
    }

    function paint() {
      const ctx = resolveSelection();
      const flatRows = flattenMeterRows(ctx.meters);

      const root = document.createElement("div");
      root.className = "qrt-root";

      // 顶部操作栏
      const toolbar = document.createElement("div");
      toolbar.className = "qrt-toolbar";

      const leftGroup = document.createElement("div");
      leftGroup.className = "qrt-tb-group";

      const btnExpand = document.createElement("button");
      btnExpand.type = "button";
      btnExpand.className = "qrt-tb-btn";
      btnExpand.textContent = "展开全部";
      btnExpand.onclick = () => { expandAll(); paint(); };

      const btnCollapse = document.createElement("button");
      btnCollapse.type = "button";
      btnCollapse.className = "qrt-tb-btn";
      btnCollapse.textContent = "折叠全部";
      btnCollapse.onclick = () => { collapseAll(); paint(); };

      const btnTree = document.createElement("button");
      btnTree.type = "button";
      btnTree.className = "qrt-tb-btn" + (uiState.viewMode === "tree" ? " active" : "");
      btnTree.textContent = "层级菜单";
      btnTree.onclick = () => { uiState.viewMode = "tree"; paint(); };

      const btnFlat = document.createElement("button");
      btnFlat.type = "button";
      btnFlat.className = "qrt-tb-btn" + (uiState.viewMode === "flat" ? " active" : "");
      btnFlat.textContent = "平铺明细";
      btnFlat.onclick = () => { uiState.viewMode = "flat"; paint(); };

      leftGroup.appendChild(btnExpand);
      leftGroup.appendChild(btnCollapse);
      leftGroup.appendChild(btnTree);
      leftGroup.appendChild(btnFlat);

      const rightNote = document.createElement("span");
      rightNote.className = "qrt-tb-note";
      rightNote.textContent = ctx.stats.excludesTotal
        ? "共 " + buildings.length + " 栋 · " + (summary.meter_count || 0) + " 块表（总表计量不与分项重复叠加）"
        : "共 " + buildings.length + " 栋 · " + (summary.meter_count || 0) + " 块计量表";

      toolbar.appendChild(leftGroup);
      toolbar.appendChild(rightNote);
      root.appendChild(toolbar);

      // 主体左右两栏
      const layout = document.createElement("div");
      layout.className = "qrt-layout" + (uiState.viewMode === "flat" ? " qrt-flat-mode" : "");

      // 左侧四级手风琴树
      const treePane = document.createElement("div");
      treePane.className = "qrt-tree-pane";

      // 根节点：全厂汇总
      const rootRow = document.createElement("div");
      rootRow.className = "qrt-node-row qrt-node-lv0" + (isSelected(0) ? " selected" : "");
      rootRow.innerHTML =
        '<span class="qrt-caret-empty"></span>' +
        '<span class="qrt-label">全厂汇总</span>' +
        '<span class="qrt-val">' + escHtml(fmtNum(plantTotalKwh, 2)) + " kWh</span>";
      rootRow.onclick = () => { uiState.selected = { level: 0 }; paint(); };
      treePane.appendChild(rootRow);

      buildings.forEach((b) => {
        const bk = "b:" + b.code;
        const bOpen = expanded.has(bk);
        const bRow = document.createElement("div");
        bRow.className = "qrt-node-row qrt-node-lv1" + (isSelected(1, b.code) ? " selected" : "");

        const bCaret = document.createElement("span");
        bCaret.className = "qrt-caret";
        bCaret.textContent = bOpen ? "▾" : "▸";
        bCaret.onclick = (ev) => {
          ev.stopPropagation();
          if (expanded.has(bk)) expanded.delete(bk); else expanded.add(bk);
          paint();
        };
        const bLabel = document.createElement("span");
        bLabel.className = "qrt-label";
        bLabel.textContent = b.name;
        const bVal = document.createElement("span");
        bVal.className = "qrt-val";
        bVal.textContent = fmtNum(b.kwh, 2) + " kWh";
        bRow.appendChild(bCaret);
        bRow.appendChild(bLabel);
        bRow.appendChild(bVal);
        bRow.onclick = () => {
          expanded.add(bk);
          uiState.selected = { level: 1, bCode: b.code };
          paint();
        };
        treePane.appendChild(bRow);

        if (!bOpen) return;
        (b.floors || []).forEach((f) => {
          const fk = bk + "|f:" + f.floor_no;
          const fOpen = expanded.has(fk);
          const fRow = document.createElement("div");
          fRow.className = "qrt-node-row qrt-node-lv2" + (isSelected(2, b.code, f.floor_no) ? " selected" : "");

          const fCaret = document.createElement("span");
          fCaret.className = "qrt-caret";
          fCaret.textContent = fOpen ? "▾" : "▸";
          fCaret.onclick = (ev) => {
            ev.stopPropagation();
            if (expanded.has(fk)) expanded.delete(fk); else expanded.add(fk);
            paint();
          };
          const fLabel = document.createElement("span");
          fLabel.className = "qrt-label";
          fLabel.textContent = f.name;
          const fVal = document.createElement("span");
          fVal.className = "qrt-val";
          fVal.textContent = fmtNum(f.kwh, 2) + " kWh";
          fRow.appendChild(fCaret);
          fRow.appendChild(fLabel);
          fRow.appendChild(fVal);
          fRow.onclick = () => {
            expanded.add(fk);
            uiState.selected = { level: 2, bCode: b.code, fNo: f.floor_no };
            paint();
          };
          treePane.appendChild(fRow);

          if (!fOpen) return;
          (f.categories || []).forEach((c) => {
            const ck = fk + "|c:" + c.purpose;
            const cOpen = expanded.has(ck);
            const cRow = document.createElement("div");
            cRow.className = "qrt-node-row qrt-node-lv3" +
              (isSelected(3, b.code, f.floor_no, c.purpose) ? " selected" : "");

            const cCaret = document.createElement("span");
            cCaret.className = "qrt-caret";
            cCaret.textContent = cOpen ? "▾" : "▸";
            cCaret.onclick = (ev) => {
              ev.stopPropagation();
              if (expanded.has(ck)) expanded.delete(ck); else expanded.add(ck);
              paint();
            };
            const cDot = document.createElement("span");
            cDot.className = "qrt-dot";
            cDot.style.background = purposeColor(c.purpose);
            const cLabel = document.createElement("span");
            cLabel.className = "qrt-label";
            cLabel.textContent = purposeLabel(c.purpose, c.label);
            const cVal = document.createElement("span");
            cVal.className = "qrt-val";
            cVal.textContent = fmtNum(c.kwh, 2) + " kWh";
            cRow.appendChild(cCaret);
            cRow.appendChild(cDot);
            cRow.appendChild(cLabel);
            cRow.appendChild(cVal);
            cRow.onclick = () => {
              expanded.add(ck);
              uiState.selected = { level: 3, bCode: b.code, fNo: f.floor_no, purpose: c.purpose };
              paint();
            };
            treePane.appendChild(cRow);

            if (!cOpen) return;
            (c.meters || []).forEach((m) => {
              const mRow = document.createElement("div");
              mRow.className = "qrt-node-row qrt-node-lv4" +
                (isSelected(4, b.code, f.floor_no, c.purpose, m.meter_id) ? " selected" : "");
              const mSpacer = document.createElement("span");
              mSpacer.className = "qrt-caret-empty";
              const mLabel = document.createElement("span");
              mLabel.className = "qrt-label";
              mLabel.title = m.meter_name;
              mLabel.textContent = m.meter_name;
              const mVal = document.createElement("span");
              mVal.className = "qrt-val";
              mVal.textContent = fmtNum(m.kwh, 2) + " kWh";
              mRow.appendChild(mSpacer);
              mRow.appendChild(mLabel);
              mRow.appendChild(mVal);
              mRow.onclick = () => {
                uiState.selected = {
                  level: 4, bCode: b.code, fNo: f.floor_no, purpose: c.purpose, meterId: m.meter_id,
                };
                paint();
              };
              treePane.appendChild(mRow);
            });
          });
        });
      });

      // 右侧上下文面板
      const detailPane = document.createElement("div");
      detailPane.className = "qrt-detail-pane";

      // 面包屑
      const crumbBar = document.createElement("div");
      crumbBar.className = "qrt-breadcrumb";
      ctx.crumbs.forEach((cr, idx) => {
        if (idx > 0) {
          const sep = document.createElement("span");
          sep.className = "qrt-crumb-sep";
          sep.textContent = ">";
          crumbBar.appendChild(sep);
        }
        if (idx === ctx.crumbs.length - 1) {
          const cur = document.createElement("span");
          cur.className = "qrt-crumb-cur";
          cur.textContent = cr.label;
          crumbBar.appendChild(cur);
        } else {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "qrt-crumb";
          btn.textContent = cr.label;
          btn.onclick = () => { uiState.selected = cr.sel; paint(); };
          crumbBar.appendChild(btn);
        }
      });
      detailPane.appendChild(crumbBar);

      // 4 张汇总指标卡
      const kpis = document.createElement("div");
      kpis.className = "qrt-kpis";
      const kpiItems = [
        { title: "当前总电量", num: fmtNum(ctx.stats.kwh, 2), unit: "kWh" },
        { title: "总电费", num: fmtNum(ctx.stats.cost, 2), unit: "元" },
        { title: "计量表数", num: String(ctx.stats.meterCount), unit: "块" },
        { title: "占全厂比例", num: fmtNum(ctx.stats.sharePct, 1), unit: "%" },
      ];
      kpiItems.forEach((k) => {
        const card = document.createElement("div");
        card.className = "qrt-kpi";
        card.innerHTML =
          '<div class="qrt-kpi-title">' + escHtml(k.title) + "</div>" +
          '<div class="qrt-kpi-num">' + escHtml(k.num) +
          '<span class="qrt-kpi-unit">' + escHtml(k.unit) + "</span></div>";
        kpis.appendChild(card);
      });
      detailPane.appendChild(kpis);

      // 用电分类占比横向进度条图
      if (ctx.stats.byPurpose && ctx.stats.byPurpose.length) {
        const barsCard = document.createElement("div");
        barsCard.className = "qrt-bars-card";
        const barsTitle = document.createElement("div");
        barsTitle.className = "qrt-bars-title";
        barsTitle.innerHTML = "<span>用电类型占比</span><span class=\"qrt-tb-note\">按电量 (kWh) 统计</span>";
        barsCard.appendChild(barsTitle);

        const barList = document.createElement("div");
        barList.className = "qrt-bar-list";
        ctx.stats.byPurpose.forEach((bp) => {
          const widthPct = Math.max(0, Math.min(100, Number(bp.pct) || 0));
          const row = document.createElement("div");
          row.className = "qrt-bar-item";
          row.innerHTML =
            '<span class="qrt-bar-name">' +
              '<span class="qrt-dot" style="background:' + escHtml(purposeColor(bp.purpose)) + '"></span>' +
              escHtml(purposeLabel(bp.purpose, bp.label)) +
            "</span>" +
            '<div class="qrt-bar-track"><div class="qrt-bar-fill" style="width:' +
              widthPct + "%;background:" + escHtml(purposeColor(bp.purpose)) + '"></div></div>' +
            '<span class="qrt-bar-stat">' + escHtml(fmtNum(bp.kwh, 2)) + " kWh (" +
              escHtml(fmtNum(bp.pct, 1)) + "%)</span>";
          barList.appendChild(row);
        });
        barsCard.appendChild(barList);
        detailPane.appendChild(barsCard);
      }

      // 明细表
      const tableWrap = document.createElement("div");
      tableWrap.className = "qrt-table-wrap";
      const table = document.createElement("table");
      table.className = "qrt-table";
      table.innerHTML =
        "<thead><tr>" +
          "<th>栋别</th><th>楼层</th><th>用电类型</th><th>计量表</th><th>期间</th>" +
          '<th class="qrt-num">电量 (kWh)</th><th class="qrt-num">电费 (元)</th><th class="qrt-num">覆盖小时</th>' +
        "</tr></thead>";
      const tbody = document.createElement("tbody");
      flatRows.forEach((r) => {
        const tr = document.createElement("tr");
        const covText = r.coverage_hours !== null && r.coverage_hours !== undefined
          ? String(r.coverage_hours)
          : "—";
        tr.innerHTML =
          "<td>" + escHtml(r.building_name) + "</td>" +
          "<td>" + escHtml(r.floor_name) + "</td>" +
          '<td><span class="qrt-tag"><span class="qrt-dot" style="background:' +
            escHtml(purposeColor(r.purpose)) + '"></span>' + escHtml(r.purpose_label) + "</span></td>" +
          "<td>" + escHtml(r.meter_name) + "</td>" +
          "<td>" + escHtml(r.period) + "</td>" +
          '<td class="qrt-num">' + escHtml(fmtNum(r.kwh, 2)) + "</td>" +
          '<td class="qrt-num">' + escHtml(fmtNum(r.cost, 2)) + "</td>" +
          '<td class="qrt-num">' + escHtml(covText) + "</td>";
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      tableWrap.appendChild(table);
      detailPane.appendChild(tableWrap);

      layout.appendChild(treePane);
      layout.appendChild(detailPane);
      root.appendChild(layout);

      container.innerHTML = "";
      container.appendChild(root);
    }

    paint();
  }

  window.QecsReportTree = { render: render };
})();
