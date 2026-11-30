/* ==========================================================================
   QECS Modern ISA-101 High-Performance HMI / SCADA Controller
   Exports: window.QecsScada = { mount(rootEl, ctx), unmount() }
   ========================================================================== */
(function () {
  "use strict";

  var DISCIPLINE_META = [
    { key: "hvac", label: "暖通空调 HVAC" },
    { key: "chiller_plant", label: "制冷机房 Chiller" },
    { key: "power_gas", label: "动力气源 CDA/Gas" },
    { key: "water", label: "纯水废水 UPW/WWT" },
    { key: "electrical", label: "变配电 Power" }
  ];

  var FLOOR_LABELS = {
    B1: "B1 地下室",
    "1F": "1F",
    "2F": "2F",
    "3F": "3F",
    RF: "RF 楼顶"
  };

  var LEVEL_NAMES = {
    0: "L0 大屏只读",
    1: "L1 值班巡检",
    2: "L2 中控操作员",
    3: "L3 工艺工程师",
    4: "L4 系统管理员"
  };

  var SERIES_COLORS = ["#38BDF8", "#22C55E", "#F59E0B", "#A78BFA", "#F472B6", "#FB7185"];

  var S = {
    mounted: false,
    rootEl: null,
    theme: "dark",
    fullscreen: false,
    sidebarCollapsed: false,
    treeMode: "space",
    viewMode: "site",
    user: { username: "admin", level: 4 },
    tree: null,
    defaultDeviceId: null,
    activeBuildingCode: "A",
    activeFloorNo: "2F",
    activeFloorNodeId: null,
    activeDeviceId: null,
    lastDeviceId: null,
    deviceData: null,
    overviewData: null,
    floorData: null,
    chillerPlantData: null,
    airStationData: null,
    editMode: false,
    pendingNodeCoords: {},
    pendingDeviceCoords: {},
    alarms: [],
    unackCount: 0,
    drawerPoint: null,
    drawerBusy: false,
    ws: null,
    wsState: "down",
    wsReconnectTimer: null,
    wsRetryDelay: 3000,
    wsEverOpened: false,
    sse: null,
    sseReconnectTimer: null,
    sseRetryDelay: 3000,
    transportMode: "none",
    pollTimer: null,
    viewRefreshTimer: null,
    clockTimer: null,
    toastTimer: null,
    onEscKey: null,
    modalKind: null
  };

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function pad2(n) {
    return n < 10 ? "0" + n : String(n);
  }

  function fmtTs(ts) {
    if (!ts) return "--";
    var d = new Date(Number(ts) * 1000);
    if (isNaN(d.getTime())) return "--";
    return pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) + " " +
      pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
  }

  function fmtNow() {
    var d = new Date();
    return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) + " " +
      pad2(d.getHours()) + ":" + pad2(d.getMinutes()) + ":" + pad2(d.getSeconds());
  }

  function fmtBytes(bytes) {
    var b = Number(bytes || 0);
    if (b >= 1048576) return (b / 1048576).toFixed(2) + " MB";
    if (b >= 1024) return (b / 1024).toFixed(1) + " KB";
    return b + " B";
  }

  async function req(url, opts) {
    var options = opts || {};
    var headers = { Accept: "application/json" };
    var init = {
      method: options.method || "GET",
      credentials: "same-origin",
      headers: headers
    };
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    var resp = await fetch(url, init);
    var payload = null;
    try {
      payload = await resp.json();
    } catch (e) {
      payload = null;
    }
    if (!resp.ok || (payload && payload.ok === false)) {
      var msg = (payload && (payload.error || payload.detail)) || ("HTTP " + resp.status);
      var err = new Error(msg);
      err.status = resp.status;
      err.data = payload && payload.data !== undefined ? payload.data : null;
      throw err;
    }
    return payload && payload.data !== undefined ? payload.data : payload;
  }

  function showToast(msg, isErr) {
    if (!S.rootEl) return;
    var el = S.rootEl.querySelector("#sc-toast");
    if (!el) return;
    el.textContent = msg;
    el.className = "scada-toast" + (isErr ? " err" : "");
    el.hidden = false;
    if (S.toastTimer) clearTimeout(S.toastTimer);
    S.toastTimer = setTimeout(function () {
      if (el) el.hidden = true;
    }, 3200);
  }

  function shellHtml() {
    return [
      '<div class="scada-shell" id="sc-shell" data-scada-theme="' + esc(S.theme) + '">',
      '  <div class="scada-toast" id="sc-toast" hidden></div>',
      '  <header class="scada-topbar">',
      '    <div class="scada-nav-groups">',
      '      <div class="scada-seg" role="tablist" aria-label="园区总览">',
      '        <button type="button" class="scada-seg-btn active" id="sc-site-tab">园区总览</button>',
      '      </div>',
      '      <div class="scada-seg" id="sc-building-tabs" role="tablist" aria-label="栋别切换"></div>',
      '      <div class="scada-seg" id="sc-floor-tabs" role="tablist" aria-label="楼层切换"></div>',
      '    </div>',
      '    <div class="scada-topbar-right">',
      '      <button type="button" class="scada-tool-btn" id="sc-import-btn">点表导入</button>',
      '      <button type="button" class="scada-tool-btn" id="sc-sched-btn">错峰排程</button>',
      '      <button type="button" class="scada-tool-btn" id="sc-theme-btn">深空石板</button>',
      '      <button type="button" class="scada-tool-btn" id="sc-fs-btn">全屏中控</button>',
      '      <span class="scada-ws-pill down" id="sc-ws-pill"><span class="scada-ws-dot"></span><span id="sc-ws-txt">连接中</span></span>',
      '      <span class="scada-clock scada-num" id="sc-clock">' + fmtNow() + '</span>',
      '    </div>',
      '  </header>',
      '  <div class="scada-body">',
      '    <aside class="scada-sidebar" id="sc-sidebar">',
      '      <div class="scada-sidebar-hd">',
      '        <div class="scada-tree-tabs">',
      '          <button type="button" class="scada-tree-tab active" data-tree="space">按空间</button>',
      '          <button type="button" class="scada-tree-tab" data-tree="discipline">按专业</button>',
      '        </div>',
      '        <button type="button" class="scada-collapse-btn" id="sc-collapse-btn" title="折叠导航树">◀</button>',
      '      </div>',
      '      <div class="scada-tree-list" id="sc-tree-list"></div>',
      '    </aside>',
      '    <section class="scada-stage">',
      '      <div class="scada-view-bar" id="sc-view-bar">',
      '        <nav class="scada-breadcrumb" id="sc-breadcrumb" aria-label="工艺层级导航"></nav>',
      '        <div class="scada-view-actions" id="sc-view-actions"></div>',
      '        <input type="file" id="sc-map-file-input" accept=".svg,.png,.jpg,.jpeg,.webp" hidden>',
      '      </div>',
      '      <div class="scada-stage-scroll" id="sc-stage-scroll">',
      '        <div class="scada-svg-host" id="sc-canvas-host"></div>',
      '      </div>',
      '      <div class="scada-quick-bar" id="sc-quick-bar" aria-label="设备快捷控制与温湿度设定栏" hidden></div>',
      '      <aside class="scada-drawer" id="sc-drawer" aria-label="L4 点位控制抽屉"></aside>',
      '    </section>',
      '  </div>',
      '  <footer class="scada-statusbar">',
      '    <div class="scada-alarm-ticker">',
      '      <table class="scada-alarm-table">',
      '        <colgroup><col style="width:115px"><col style="width:75px"><col style="width:95px"><col style="width:30%"><col style="width:24%"><col style="width:70px"><col style="width:56px"></colgroup>',
      '        <thead><tr><th>时间</th><th>位置</th><th>设备</th><th>告警说明</th><th>值</th><th>状态</th><th>操作</th></tr></thead>',
      '        <tbody id="sc-alarm-tbody"><tr><td colspan="7" style="text-align:center;color:var(--sc-text-dim)">加载告警流...</td></tr></tbody>',
      '      </table>',
      '    </div>',
      '    <div class="scada-status-tools">',
      '      <div class="scada-tool-grid">',
      '        <button type="button" class="scada-tool-btn" data-sc-tool="active-alarms">即时警报</button>',
      '        <button type="button" class="scada-tool-btn" data-sc-tool="ack-all" id="sc-ack-all-btn">报警确认</button>',
      '        <button type="button" class="scada-tool-btn" data-sc-tool="psychro">焓湿图</button>',
      '        <button type="button" class="scada-tool-btn" data-sc-tool="control-audit">指令审计</button>',
      '        <button type="button" class="scada-tool-btn" data-sc-tool="history-alarms">历史警报</button>',
      '        <button type="button" class="scada-tool-btn" data-sc-tool="history-trend">历史曲线</button>',
      '        <button type="button" class="scada-tool-btn" data-sc-tool="architecture">系统架构</button>',
      '        <button type="button" class="scada-tool-btn" data-sc-tool="qms-batch">批次质量</button>',
      '      </div>',
      '      <button type="button" class="scada-user-badge" id="sc-user-badge" title="点击快速切换演示账号">',
      '        <span id="sc-user-name">admin</span>',
      '        <span class="scada-level-chip" id="sc-user-level">Level 4</span>',
      '      </button>',
      '    </div>',
      '  </footer>',
      '  <div class="scada-modal-backdrop" id="sc-modal-wrap" hidden></div>',
      '</div>'
    ].join("\n");
  }

  function updateThemeUi() {
    if (!S.rootEl) return;
    var shell = S.rootEl.querySelector("#sc-shell");
    var btn = S.rootEl.querySelector("#sc-theme-btn");
    if (shell) shell.setAttribute("data-scada-theme", S.theme);
    if (btn) btn.textContent = S.theme === "dark" ? "主题: 深空石板" : "主题: 柔和工业灰";
  }

  function updateWsBadge(status, label) {
    S.wsState = status;
    if (!S.rootEl) return;
    var pill = S.rootEl.querySelector("#sc-ws-pill");
    var txt = S.rootEl.querySelector("#sc-ws-txt");
    if (!pill || !txt) return;
    pill.className = "scada-ws-pill " + status;
    if (label) txt.textContent = label;
    else if (status === "live") txt.textContent = "实时推送";
    else if (status === "poll") txt.textContent = "轮询降级";
    else txt.textContent = "连接中";
  }

  function updateUserBadge() {
    if (!S.rootEl) return;
    var nameEl = S.rootEl.querySelector("#sc-user-name");
    var lvlEl = S.rootEl.querySelector("#sc-user-level");
    var ackAllBtn = S.rootEl.querySelector("#sc-ack-all-btn");
    if (nameEl) nameEl.textContent = S.user.username || "viewer";
    if (lvlEl) lvlEl.textContent = "Level " + S.user.level;
    if (ackAllBtn) {
      ackAllBtn.disabled = Number(S.user.level) < 1;
      ackAllBtn.title = Number(S.user.level) < 1 ? "L0 只读权限无法确认告警" : "一键确认全部未确认告警";
    }
    renderViewBar();
  }

  function findBuilding(code) {
    if (!S.tree || !S.tree.buildings) return null;
    for (var i = 0; i < S.tree.buildings.length; i++) {
      if (S.tree.buildings[i].code === code) return S.tree.buildings[i];
    }
    return S.tree.buildings[0] || null;
  }

  function findFloor(building, floorNo) {
    if (!building || !building.floors) return null;
    for (var i = 0; i < building.floors.length; i++) {
      if (building.floors[i].floor_no === floorNo) return building.floors[i];
    }
    return building.floors[0] || null;
  }

  function renderTopTabs() {
    if (!S.rootEl || !S.tree) return;
    var siteBtn = S.rootEl.querySelector("#sc-site-tab");
    var bHost = S.rootEl.querySelector("#sc-building-tabs");
    var fHost = S.rootEl.querySelector("#sc-floor-tabs");
    if (!bHost || !fHost) return;

    if (siteBtn) {
      siteBtn.classList.toggle("active", S.viewMode === "site");
    }

    var bHtml = [];
    var buildings = S.tree.buildings || [];
    for (var i = 0; i < buildings.length; i++) {
      var b = buildings[i];
      var active = (S.viewMode !== "site" && b.code === S.activeBuildingCode) ? " active" : "";
      var badge = b.alarm_count > 0 ? '<span class="scada-badge-cnt">' + b.alarm_count + "</span>" : "";
      bHtml.push(
        '<button type="button" class="scada-seg-btn' + active + '" data-bcode="' + esc(b.code) + '">' +
        esc(b.name) + badge + "</button>"
      );
    }
    bHost.innerHTML = bHtml.join("");

    var curB = findBuilding(S.activeBuildingCode);
    var floors = (curB && curB.floors) || [];
    var fHtml = [];
    for (var j = 0; j < floors.length; j++) {
      var fl = floors[j];
      var fActive = ((S.viewMode === "floor" || S.viewMode === "device") && fl.floor_no === S.activeFloorNo) ? " active" : "";
      var fBadge = fl.alarm_count > 0 ? '<span class="scada-badge-cnt">' + fl.alarm_count + "</span>" : "";
      var label = FLOOR_LABELS[fl.floor_no] || fl.name || fl.floor_no;
      fHtml.push(
        '<button type="button" class="scada-seg-btn' + fActive + '" data-fno="' + esc(fl.floor_no) + '">' +
        esc(label) + fBadge + "</button>"
      );
    }
    fHost.innerHTML = fHtml.join("");
  }

  function renderTree() {
    if (!S.rootEl || !S.tree) return;
    var host = S.rootEl.querySelector("#sc-tree-list");
    if (!host) return;
    var html = [];

    if (S.treeMode === "space") {
      var buildings = S.tree.buildings || [];
      for (var i = 0; i < buildings.length; i++) {
        var b = buildings[i];
        html.push('<div class="scada-tree-group">');
        html.push(
          '<div class="scada-tree-group-title" data-tree-b-head="' + esc(b.code) + '" title="点击查看 ' + esc(b.name) + ' 楼层平面图"><span>' + esc(b.name) +
          '</span><span class="scada-num">' + b.online_count + "/" + b.device_count + "</span></div>"
        );
        var floors = b.floors || [];
        for (var j = 0; j < floors.length; j++) {
          var fl = floors[j];
          var isCurFloor = ((S.viewMode === "floor" || S.viewMode === "device") && b.code === S.activeBuildingCode && fl.floor_no === S.activeFloorNo);
          html.push(
            '<div class="scada-tree-floor-label' + (isCurFloor ? " active" : "") +
            '" data-tree-b="' + esc(b.code) + '" data-tree-f="' + esc(fl.floor_no) + '">' +
            "<span>" + esc(FLOOR_LABELS[fl.floor_no] || fl.floor_no) + "</span>" +
            '<span class="scada-num">' + fl.devices.length + "</span></div>"
          );
          for (var k = 0; k < fl.devices.length; k++) {
            var d = fl.devices[k];
            var devActive = (S.viewMode === "device" && d.id === S.activeDeviceId) ? " active" : "";
            var dotCls = d.alarm_count > 0 ? "alarm" : (d.online ? "online" : "");
            var alBadge = d.alarm_count > 0 ? '<span class="scada-badge-cnt">' + d.alarm_count + "</span>" : "";
            html.push(
              '<button type="button" class="scada-tree-dev' + devActive + '" data-dev-id="' + d.id + '">' +
              '<span style="display:inline-flex;align-items:center;gap:6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' +
              '<span class="scada-dev-dot ' + dotCls + '"></span>' + esc(d.name) + "</span>" + alBadge + "</button>"
            );
          }
        }
        html.push("</div>");
      }
    } else {
      var discs = S.tree.disciplines || {};
      for (var m = 0; m < DISCIPLINE_META.length; m++) {
        var meta = DISCIPLINE_META[m];
        var list = discs[meta.key] || [];
        html.push('<div class="scada-tree-group">');
        html.push(
          '<div class="scada-tree-group-title"><span>' + esc(meta.label) +
          '</span><span class="scada-num">' + list.length + "</span></div>"
        );
        if (!list.length) {
          html.push('<div style="padding:3px 12px;font-size:11px;color:var(--sc-text-dim)">暂无接入设备</div>');
        }
        for (var n = 0; n < list.length; n++) {
          var dev = list[n];
          var dActive = (S.viewMode === "device" && dev.id === S.activeDeviceId) ? " active" : "";
          var dDot = dev.alarm_count > 0 ? "alarm" : (dev.online ? "online" : "");
          var dBadge = dev.alarm_count > 0 ? '<span class="scada-badge-cnt">' + dev.alarm_count + "</span>" : "";
          html.push(
            '<button type="button" class="scada-tree-dev' + dActive + '" data-dev-id="' + dev.id + '">' +
            '<span style="display:inline-flex;align-items:center;gap:6px"><span class="scada-dev-dot ' + dDot + '"></span>' +
            esc(dev.name) + "</span>" + dBadge + "</button>"
          );
        }
        html.push("</div>");
      }
    }

    host.innerHTML = html.join("");
  }

  function renderEmptyFloor(buildingName, floorLabel) {
    if (!S.rootEl) return;
    var qbar = S.rootEl.querySelector("#sc-quick-bar");
    if (qbar) {
      qbar.hidden = true;
      qbar.innerHTML = "";
    }
    var host = S.rootEl.querySelector("#sc-canvas-host");
    if (!host) return;
    host.innerHTML = [
      '<div class="scada-empty-floor">',
      '  <svg width="72" height="72" viewBox="0 0 72 72" fill="none" stroke="var(--sc-cyan)" stroke-width="1.6" style="margin-bottom:10px;opacity:0.85">',
      '    <polygon points="10,24 36,10 62,24 36,38" fill="var(--sc-cyan-soft)"/>',
      '    <polyline points="10,36 36,50 62,36"/>',
      '    <polyline points="10,48 36,62 62,48"/>',
      '  </svg>',
      '  <h3>' + esc(buildingName) + " · " + esc(floorLabel) + " 工艺平面（待接入设备）</h3>",
      '  <p>该楼层尚未绑定现场 PLC / 空调 / 动环设备。您可在「配置」页签新增设备，或一键返回 A-AHU-203 标杆洁净空调机组体验完整组态与联动控制。</p>',
      '  <button type="button" class="scada-tool-btn primary" id="sc-jump-ahu-btn">跳转至 A-AHU-203 标杆设备</button>',
      '</div>'
    ].join("");
    var btn = host.querySelector("#sc-jump-ahu-btn");
    if (btn) {
      btn.addEventListener("click", function () {
        if (S.defaultDeviceId) selectDevice(S.defaultDeviceId);
      });
    }
  }

  function renderGenericDevice(data) {
    if (!S.rootEl) return;
    var host = S.rootEl.querySelector("#sc-canvas-host");
    if (!host) return;
    var dev = data.device || {};
    var pts = data.points || {};
    var keys = Object.keys(pts);
    var cards = [];
    for (var i = 0; i < keys.length; i++) {
      var k = keys[i];
      var pt = pts[k];
      var v = pt.value != null ? Number(pt.value).toFixed(pt.display_decimals != null ? pt.display_decimals : 1) : "--";
      var wr = pt.is_writable ? " writable" : "";
      var tag = pt.is_writable ? '<span class="scada-level-chip">可控 L' + pt.min_write_level + "</span>" : "";
      cards.push(
        '<div class="scada-pt-card' + wr + '" data-pt-key="' + esc(k) + '">' +
        '  <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">' +
        '    <span style="font-size:12px;color:var(--sc-text-dim)">' + esc(pt.name) + "</span>" + tag +
        "  </div>" +
        '  <div class="scada-num" style="font-size:22px;font-weight:700;color:var(--sc-cyan)">' + esc(v) +
        ' <span style="font-size:12px;color:var(--sc-text-dim)">' + esc(pt.unit) + "</span></div>" +
        "</div>"
      );
    }
    host.innerHTML = [
      '<div class="scada-generic-wrap">',
      '  <div class="scada-generic-hd">',
      '    <div><strong style="font-size:16px">' + esc(dev.name) + '</strong> <span style="color:var(--sc-text-dim);margin-left:8px">' +
      esc((dev.building_name || "") + " " + (dev.floor_no || "") + " · " + (dev.protocol || "")) + "</span></div>",
      '    <button type="button" class="scada-tool-btn" id="sc-back-ahu">返回 A-AHU-203</button>',
      '  </div>',
      '  <div class="scada-generic-grid">' + cards.join("") + "</div>",
      '</div>'
    ].join("");

    var backBtn = host.querySelector("#sc-back-ahu");
    if (backBtn) {
      backBtn.addEventListener("click", function () {
        if (S.defaultDeviceId) selectDevice(S.defaultDeviceId);
      });
    }
    var wrCards = host.querySelectorAll(".scada-pt-card.writable");
    for (var j = 0; j < wrCards.length; j++) {
      (function (card) {
        card.addEventListener("click", function () {
          var key = card.getAttribute("data-pt-key");
          if (S.deviceData && S.deviceData.points && S.deviceData.points[key]) {
            openDrawer(S.deviceData.points[key]);
          }
        });
      })(wrCards[j]);
    }
  }

  function resolvePointByRole(points, role) {
    if (!points || !role) return null;
    if (points[role]) return points[role];
    var keys = Object.keys(points);
    for (var i = 0; i < keys.length; i++) {
      var candidate = points[keys[i]];
      if (candidate && candidate.semantic_role === role) return candidate;
    }
    return null;
  }

  function fmtPointVal(pt, fallback) {
    if (!pt || pt.value === null || pt.value === undefined) return fallback || "--";
    var dec = pt.display_decimals != null ? Number(pt.display_decimals) : 1;
    var num = Number(pt.value);
    if (Number.isNaN(num)) return fallback || "--";
    return num.toFixed(dec);
  }

  function renderQuickBar(data) {
    if (!S.rootEl) return;
    var bar = S.rootEl.querySelector("#sc-quick-bar");
    if (!bar) return;
    var pts = data && data.points;
    if (!pts || S.viewMode !== "device") {
      bar.hidden = true;
      bar.innerHTML = "";
      return;
    }

    var dev = (data && data.device) || {};
    var eqType = String(dev.equipment_type || "").toLowerCase();
    if (dev.is_controllable === 0 || dev.is_controllable === false || eqType === "safety_monitor") {
      bar.innerHTML =
        '<div class="scada-qb-readonly" role="status">' +
        '  <span class="scada-qb-readonly-badge">🔒 安全锁定</span>' +
        '  <span class="scada-qb-readonly-text">只监不控 · 安全硬件锁定（仅支持实时监视与报警确认）</span>' +
        "</div>";
      bar.hidden = false;
      return;
    }

    var items = [];
    var usedIds = {};

    function markUsed(pt) {
      if (pt && pt.id != null) usedIds[String(pt.id)] = true;
    }

    function addAnalogItem(role, label, unitFallback, highlight, btnText) {
      var pt = resolvePointByRole(pts, role);
      if (!pt) return;
      markUsed(pt);
      var unit = pt.unit || unitFallback || "";
      items.push(
        '<div class="scada-qb-item' + (highlight ? " highlight" : "") + '">' +
        '  <span class="scada-qb-label">' + esc(label) + "</span>" +
        '  <span class="scada-qb-val scada-num">' + esc(fmtPointVal(pt, "--")) + (unit ? " " + esc(unit) : "") + "</span>" +
        '  <button type="button" class="scada-qb-btn' + (highlight ? " primary" : "") + '" data-qb-role="' + esc(role) + '">' + esc(btnText || "设置") + "</button>" +
        "</div>"
      );
    }

    function addBoolItem(role, label, onTxt, offTxt, btnText, warnOff) {
      var pt = resolvePointByRole(pts, role);
      if (!pt) return;
      markUsed(pt);
      var isOn = Number(pt.value != null ? pt.value : 0) >= 0.5;
      var cls = isOn ? "ok" : (warnOff ? "warn" : "muted");
      items.push(
        '<div class="scada-qb-item">' +
        '  <span class="scada-qb-label">' + esc(label) + "</span>" +
        '  <span class="scada-qb-val ' + cls + '">' + esc(isOn ? onTxt : offTxt) + "</span>" +
        '  <button type="button" class="scada-qb-btn subtle" data-qb-role="' + esc(role) + '">' + esc(btnText || "切换") + "</button>" +
        "</div>"
      );
    }

    function addMotorItem(label, cmdRole, freqSpRole, freqFbRole, runRole, faultRole) {
      var cmdPt = resolvePointByRole(pts, cmdRole);
      var freqSpPt = freqSpRole ? resolvePointByRole(pts, freqSpRole) : null;
      if (!cmdPt && !freqSpPt) return;
      markUsed(cmdPt);
      markUsed(freqSpPt);
      var freqFbPt = freqFbRole ? resolvePointByRole(pts, freqFbRole) : null;
      var runPt = runRole ? resolvePointByRole(pts, runRole) : null;
      var faultPt = faultRole ? resolvePointByRole(pts, faultRole) : null;
      var isFault = faultPt && Number(faultPt.value || 0) >= 0.5;
      var isRun = runPt ? Number(runPt.value || 0) >= 0.5 : (cmdPt && Number(cmdPt.value || 0) >= 0.5);
      var cls = isFault ? "err" : (isRun ? "ok" : "muted");
      var st = isFault ? "故障" : (isRun ? "运行" : "停机");
      var hzPart = (freqFbPt || freqSpPt) ? (" " + esc(fmtPointVal(freqFbPt || freqSpPt, "--")) + " Hz") : "";
      items.push(
        '<div class="scada-qb-item">' +
        '  <span class="scada-qb-label">' + esc(label) + "</span>" +
        '  <span class="scada-qb-val ' + cls + ' scada-num">' + st + hzPart + "</span>" +
        (cmdPt ? '  <button type="button" class="scada-qb-btn subtle" data-qb-role="' + esc(cmdRole) + '">启停</button>' : "") +
        (freqSpPt ? '  <button type="button" class="scada-qb-btn" data-qb-role="' + esc(freqSpRole) + '">调频</button>' : "") +
        "</div>"
      );
    }

    if (eqType === "ahu" || resolvePointByRole(pts, "sf_cmd") || resolvePointByRole(pts, "rf_cmd")) {
      addAnalogItem("temp_sp", "温度设定", "℃", true, "⚙ 设置");
      addAnalogItem("rh_sp", "湿度设定", "%", true, "⚙ 设置");
      addMotorItem("送风机", "sf_cmd", "sf_freq_sp", "sf_freq_fb", "sf_run", "sf_fault");
      addMotorItem("回风机", "rf_cmd", "rf_freq_sp", "rf_freq_fb", "rf_run", "rf_fault");
      var cwSp = resolvePointByRole(pts, "cw_valve_sp");
      var cwFb = resolvePointByRole(pts, "cw_valve_fb");
      if (cwSp) {
        markUsed(cwSp);
        items.push(
          '<div class="scada-qb-item">' +
          '  <span class="scada-qb-label">冷水阀</span>' +
          '  <span class="scada-qb-val scada-num">' + esc(fmtPointVal(cwFb || cwSp, "--")) + " %</span>" +
          '  <button type="button" class="scada-qb-btn" data-qb-role="cw_valve_sp">设置</button>' +
          "</div>"
        );
      }
      addBoolItem("mode_auto", "控制模式", "自动 PID", "手动覆写", "切换", true);
    } else if (eqType === "ah") {
      addAnalogItem("temp_sp", "送风温度设定", "℃", true, "⚙ 设置");
      addMotorItem("风柜风机", "fan_cmd", "fan_freq_sp", "fan_freq_fb", "fan_run", "fan_fault");
      addAnalogItem("valve_cmd", "盘管水阀", "%", false, "设置");
      addBoolItem("mode_auto", "控制模式", "自动 PID", "手动覆写", "切换", true);
    } else if (eqType === "mau") {
      addAnalogItem("supply_temp_sp", "送风温度设定", "℃", true, "⚙ 设置");
      addAnalogItem("dew_temp_sp", "露点温度设定", "℃", true, "⚙ 设置");
      addMotorItem("新风机", "fan_cmd", "fan_freq_sp", "fan_freq_fb", "fan_run", "fan_fault");
      addAnalogItem("oa_damper_cmd", "新风阀开度", "%", false, "设置");
      addBoolItem("mode_auto", "控制模式", "自动 PID", "手动覆写", "切换", true);
    } else if (eqType === "exhaust_scrubber") {
      addAnalogItem("duct_press_sp", "风管静压设定", "Pa", true, "⚙ 设置");
      addMotorItem("排风机", "fan_cmd", "fan_freq_sp", "fan_freq_fb", "fan_run", "fan_fault");
      addBoolItem("circ_pump_cmd", "循环喷淋泵", "运行", "停机", "启停", false);
      addBoolItem("dosing_cmd", "酸碱加药泵", "投运", "停机", "启停", false);
      addBoolItem("mode_auto", "控制模式", "自动 PID", "手动覆写", "切换", true);
    } else if (eqType === "chiller") {
      addAnalogItem("chw_temp_sp", "冷冻出水设定", "℃", true, "⚙ 设置");
      addAnalogItem("demand_limit_sp", "需量上限", "%", false, "设置");
      addMotorItem("冷水主机", "start_stop_cmd", null, null, "run_status", "fault_status");
      addBoolItem("group_mode", "群控模式", "联控自动", "单机本地", "切换", true);
    } else if (eqType === "heat_pump") {
      addAnalogItem("tank_temp_sp", "水箱温度设定", "℃", true, "⚙ 设置");
      addMotorItem("热泵主机", "start_stop_cmd", null, null, "run_status", "fault_status");
      addBoolItem("work_mode", "工作模式", "制热优先", "制冷/经济", "切换", false);
      addBoolItem("pump_cmd", "循环水泵", "运行", "停机", "启停", false);
    } else if (eqType === "cooling_tower") {
      addAnalogItem("outlet_temp_sp", "出水温度设定", "℃", true, "⚙ 设置");
      addMotorItem("冷塔风机", "fan_cmd", "fan_freq_sp", "fan_freq_fb", "fan_run", "fan_fault");
      addBoolItem("makeup_valve_cmd", "补水电磁阀", "开启", "关闭", "切换", false);
      addBoolItem("blowdown_valve_cmd", "排污电磁阀", "开启", "关闭", "切换", false);
    } else if (eqType === "pump_station") {
      addAnalogItem("press_sp", "管网压差设定", "kPa", true, "⚙ 设置");
      addMotorItem("变频水泵", "pump_cmd", "freq_sp", "freq_fb", "pump_run", "pump_fault");
      addBoolItem("lead_lag_mode", "主备联锁", "一用一备", "单泵独立", "切换", false);
      addBoolItem("auto_rotate", "自动轮换", "已启用", "已关闭", "切换", false);
    } else if (eqType === "air_compressor") {
      addAnalogItem("load_press_sp", "加载压力", "MPa", true, "⚙ 设置");
      addAnalogItem("unload_press_sp", "卸载压力", "MPa", true, "⚙ 设置");
      addMotorItem("空压主机", "start_stop_cmd", null, null, "run", "fault");
      addBoolItem("load_unload_cmd", "加卸载", "加载", "卸载", "切换", false);
      addBoolItem("lead_lag_mode", "主备联控", "自动轮换", "单机独立", "切换", false);
    } else if (eqType === "vacuum_pump") {
      addAnalogItem("vac_start_sp", "启泵真空", "kPa", true, "⚙ 设置");
      addAnalogItem("vac_stop_sp", "停泵真空", "kPa", true, "⚙ 设置");
      addMotorItem("真空泵组", "start_stop_cmd", null, null, "run", "fault");
      addBoolItem("inlet_valve_cmd", "进气阀", "开启", "关闭", "切换", false);
      addBoolItem("auto_rotate", "自动轮换", "已启用", "手动固定", "切换", false);
    } else if (eqType === "gas_station") {
      addAnalogItem("purity_low_sp", "纯度下限", "%", true, "⚙ 设置");
      addAnalogItem("press_sp", "供气压力", "MPa", true, "⚙ 设置");
      addMotorItem("制氮机组", "start_stop_cmd", null, null, "run", "fault");
      addBoolItem("vent_valve_cmd", "不合格排空阀", "排空开启", "正常关闭", "切换", false);
    } else if (eqType === "pure_water") {
      var pwModePt = resolvePointByRole(pts, "sys_mode");
      if (pwModePt) {
        markUsed(pwModePt);
        var pwModeNum = Math.round(Number(pwModePt.value != null ? pwModePt.value : 1));
        var pwModeTxt = pwModeNum === 0 ? "停机" : (pwModeNum === 2 ? "冲洗" : "制水");
        var pwModeCls = pwModeNum === 1 ? "ok" : (pwModeNum === 2 ? "warn" : "muted");
        items.push(
          '<div class="scada-qb-item highlight">' +
          '  <span class="scada-qb-label">运行模式</span>' +
          '  <span class="scada-qb-val ' + pwModeCls + '">' + esc(pwModeTxt) + "</span>" +
          '  <button type="button" class="scada-qb-btn primary" data-qb-role="sys_mode">制水/冲洗切换</button>' +
          "</div>"
        );
      }
      addMotorItem("原水泵", "raw_pump_cmd", null, null, "raw_pump_run", "fault");
      addMotorItem("高压泵", "hp_pump_cmd", null, null, "hp_pump_run", "fault");
      addMotorItem("供水泵", "supply_pump_cmd", null, null, "supply_pump_run", "fault");
      addBoolItem("flush_valve_cmd", "冲洗阀", "开启", "关闭", "切换", false);
      addAnalogItem("cond_alarm_sp", "电导上限", "μS/cm", false, "设置");
    } else if (eqType === "wastewater") {
      addAnalogItem("dosing_freq_sp", "加药频率", "Hz", true, "⚙ 设置");
      addAnalogItem("ph_low_sp", "pH下限", "pH", false, "设置");
      addAnalogItem("ph_high_sp", "pH上限", "pH", false, "设置");
      addMotorItem("提升泵", "lift_pump_cmd", null, null, "lift_pump_run", "fault");
      addMotorItem("曝气风机", "blower_cmd", null, null, "blower_run", "fault");
      addMotorItem("搅拌机", "mixer_cmd", null, null, "mixer_run", "fault");
      addBoolItem("discharge_valve_cmd", "排放阀", "开启", "关闭", "切换", false);
    } else if (eqType === "power_dist") {
      addMotorItem("变压器风机", "tx_fan_cmd", null, null, "tx_fan_run", "trip_fault");
    } else if (eqType === "ups_generator") {
      addBoolItem("gen_test_cmd", "柴发空载试机 (L3)", "试机中", "待机就绪", "试机切换", false);
    }

    var keys = Object.keys(pts);
    for (var i = 0; i < keys.length; i++) {
      var k = keys[i];
      var pt = pts[k];
      if (!pt || !pt.is_writable) continue;
      if (pt.id != null && usedIds[String(pt.id)]) continue;
      var valStr = pt.data_type === "bool"
        ? (Number(pt.value || 0) >= 0.5 ? "开 (1)" : "关 (0)")
        : (fmtPointVal(pt, "--") + (pt.unit ? " " + pt.unit : ""));
      items.push(
        '<div class="scada-qb-item">' +
        '  <span class="scada-qb-label">' + esc(pt.name || k) + "</span>" +
        '  <span class="scada-qb-val scada-num">' + esc(valStr) + "</span>" +
        '  <button type="button" class="scada-qb-btn" data-qb-key="' + esc(k) + '">' + (pt.data_type === "bool" ? "切换" : "设置") + "</button>" +
        "</div>"
      );
    }

    if (items.length === 0) {
      bar.hidden = true;
      bar.innerHTML = "";
      return;
    }
    bar.innerHTML = items.join("");
    bar.hidden = false;
  }

  function renderDeviceCanvas(data, incremental) {
    if (!S.rootEl || !data) return;
    var host = S.rootEl.querySelector("#sc-canvas-host");
    if (!host) return;
    var dev = data.device || {};
    var eqType = String(dev.equipment_type || "").toLowerCase();
    var isAhu = dev.template_id === "ahu_v1" || eqType === "ahu";
    if (isAhu && window.QecsAhuSvg) {
      if (incremental && host.querySelector(".scada-ahu-svg")) {
        window.QecsAhuSvg.update(host, data);
      } else {
        window.QecsAhuSvg.render(host, data, openDrawer);
      }
    } else if (window.QecsHvacTemplates && window.QecsHvacTemplates.supports(eqType)) {
      if (incremental && host.querySelector('.scada-hvac-svg[data-eq-type="' + eqType + '"]')) {
        window.QecsHvacTemplates.update(host, data);
      } else {
        window.QecsHvacTemplates.render(host, data, openDrawer);
      }
    } else if (window.QecsPowerWaterTemplates && window.QecsPowerWaterTemplates.supports(eqType)) {
      if (incremental && host.querySelector('.scada-pw-svg[data-eq-type="' + eqType + '"]')) {
        window.QecsPowerWaterTemplates.update(host, data);
      } else {
        window.QecsPowerWaterTemplates.render(host, data, openDrawer);
      }
    } else {
      renderGenericDevice(data);
    }
    renderQuickBar(data);
  }

  function checkLocalInterlock(pt) {
    if (!pt || !pt.mode_point_id || !S.deviceData || !S.deviceData.points) {
      return { locked: false, modePointName: "" };
    }
    var pts = S.deviceData.points;
    var keys = Object.keys(pts);
    for (var i = 0; i < keys.length; i++) {
      var candidate = pts[keys[i]];
      if (Number(candidate.id) === Number(pt.mode_point_id)) {
        var val = candidate.value != null ? Number(candidate.value) : 1;
        return { locked: val < 0.5, modePointName: candidate.name };
      }
    }
    return { locked: false, modePointName: "" };
  }

  function closeDrawer() {
    S.drawerPoint = null;
    if (!S.rootEl) return;
    var drawer = S.rootEl.querySelector("#sc-drawer");
    if (drawer) drawer.classList.remove("open");
  }

  function openDrawer(pt) {
    if (!pt || !S.rootEl) return;
    S.drawerPoint = pt;
    var drawer = S.rootEl.querySelector("#sc-drawer");
    if (!drawer) return;

    var curVal = pt.value != null ? Number(pt.value) : 0;
    var dec = pt.display_decimals != null ? Number(pt.display_decimals) : 1;
    var isBool = pt.data_type === "bool" || (pt.write_min_val === 0 && pt.write_max_val === 1);
    var minV = pt.write_min_val != null ? Number(pt.write_min_val) : 0;
    var maxV = pt.write_max_val != null ? Number(pt.write_max_val) : 100;
    var reqLvl = pt.min_write_level != null ? Number(pt.min_write_level) : 2;
    var curLvl = Number(S.user.level || 0);
    var permDenied = curLvl < reqLvl;
    var interlock = checkLocalInterlock(pt);
    var isCritical = Number(pt.is_critical_control || 0) === 1;
    var disabled = permDenied || interlock.locked;

    var boolOnLabel = pt.semantic_role === "mode_auto" ? "自动 PID (1)" : "启动 / 开启 (1)";
    var boolOffLabel = pt.semantic_role === "mode_auto" ? "手动覆写 (0)" : "停止 / 关闭 (0)";
    var curValText = isBool
      ? (curVal >= 0.5 ? boolOnLabel : boolOffLabel)
      : (curVal.toFixed(dec) + (pt.unit ? " " + pt.unit : ""));

    var alertBlocks = [];
    if (permDenied) {
      alertBlocks.push(
        '<div class="scada-fp-alert danger">权限不足：该点位要求 <strong>Level ' + reqLvl +
        '</strong> 及以上，当前账号 <strong>' + esc(S.user.username) + " (Level " + curLvl + ")</strong> 仅允许查看。请点击右下角切换高权限账号。</div>"
      );
    }
    if (interlock.locked) {
      alertBlocks.push(
        '<div class="scada-fp-alert danger">硬件本地闭锁：关联状态点 <strong>' + esc(interlock.modePointName) +
        '</strong> 当前处于「本地 LOCAL」模式，禁止中控远程下发。</div>'
      );
    }
    if (isCritical && !disabled) {
      alertBlocks.push(
        '<div class="scada-fp-alert warn">高危控制点（Critical Control）：写入将直接改变核心工艺状态，请勾选二次确认后执行。</div>'
      );
    }

    var inputHtml = "";
    if (isBool) {
      var targetBool = curVal >= 0.5 ? 0 : 1;
      inputHtml = [
        '<div>',
        '  <div style="font-size:12px;color:var(--sc-text-dim);margin-bottom:6px">选择目标指令</div>',
        '  <div class="scada-fp-bool-group">',
        '    <button type="button" class="scada-fp-bool-btn' + (targetBool === 1 ? " selected" : "") + '" data-bool-val="1">' + esc(boolOnLabel) + '</button>',
        '    <button type="button" class="scada-fp-bool-btn' + (targetBool === 0 ? " selected" : "") + '" data-bool-val="0">' + esc(boolOffLabel) + '</button>',
        '  </div>',
        '  <input type="hidden" id="sc-fp-val-input" value="' + targetBool + '">',
        '</div>'
      ].join("");
    } else {
      var step = dec === 0 ? "1" : "0.5";
      inputHtml = [
        '<div>',
        '  <div style="display:flex;justify-content:space-between;font-size:12px;color:var(--sc-text-dim);margin-bottom:6px">',
        '    <span>目标设定值</span><span class="scada-num">安全范围 [' + minV + " ~ " + maxV + " " + esc(pt.unit) + ']</span>',
        '  </div>',
        '  <input type="range" class="scada-fp-range" id="sc-fp-range" min="' + minV + '" max="' + maxV + '" step="' + step + '" value="' + curVal.toFixed(dec) + '"' + (disabled ? " disabled" : "") + '>',
        '  <div style="display:flex;align-items:center;gap:8px;margin-top:8px">',
        '    <input type="number" class="scada-fp-input" id="sc-fp-val-input" min="' + minV + '" max="' + maxV + '" step="' + step + '" value="' + curVal.toFixed(dec) + '"' + (disabled ? " disabled" : "") + '>',
        '    <span style="color:var(--sc-text-dim);font-weight:600">' + esc(pt.unit) + '</span>',
        '  </div>',
        '</div>'
      ].join("");
    }

    var criticalHtml = "";
    if (isCritical) {
      criticalHtml = [
        '<label class="scada-fp-confirm">',
        '  <input type="checkbox" class="scada-fp-chk" id="sc-fp-crit-chk"' + (disabled ? " disabled" : "") + '>',
        '  <span>我已确认现场工艺安全，执行此高危控制操作</span>',
        '</label>',
        '<div>',
        '  <div style="font-size:11.5px;color:var(--sc-text-dim);margin-bottom:4px">操作备注（选填）</div>',
        '  <input type="text" class="scada-fp-input" id="sc-fp-remark" placeholder="例如：洁净室工艺降温调试"' + (disabled ? " disabled" : "") + '>',
        '</div>'
      ].join("");
    }

    drawer.innerHTML = [
      '<div class="scada-drawer-hd">',
      '  <div>',
      '    <h3 class="scada-drawer-title">' + esc(pt.name) + '</h3>',
      '    <div class="scada-drawer-sub">key: ' + esc(pt.semantic_role || ("point_" + pt.id)) + ' · id=' + pt.id + '</div>',
      '  </div>',
      '  <button type="button" class="scada-collapse-btn" id="sc-fp-close" aria-label="关闭控制抽屉">✕</button>',
      '</div>',
      '<div class="scada-drawer-body">',
      '  <div class="scada-fp-metric">',
      '    <span style="font-size:12px;color:var(--sc-text-dim)">当前实测 / 状态</span>',
      '    <span class="scada-fp-val">' + esc(curValText) + '</span>',
      '  </div>',
      '  <div class="scada-fp-meta">',
      '    <div class="scada-fp-kv"><div class="k">所需权限 / 当前权限</div><div class="v" style="color:' + (permDenied ? "var(--sc-red)" : "var(--sc-green)") + '">L' + reqLvl + ' / L' + curLvl + '</div></div>',
      '    <div class="scada-fp-kv"><div class="k">远控硬件闭锁</div><div class="v" style="color:' + (interlock.locked ? "var(--sc-red)" : "var(--sc-cyan)") + '">' + (interlock.locked ? "本地闭锁" : "远程允许") + '</div></div>',
      '  </div>',
      alertBlocks.join(""),
      inputHtml,
      criticalHtml,
      '  <div id="sc-fp-feedback"></div>',
      '</div>',
      '<div class="scada-drawer-ft">',
      '  <button type="button" class="scada-tool-btn" id="sc-fp-cancel">取消</button>',
      '  <button type="button" class="scada-tool-btn primary" id="sc-fp-submit"' + (disabled ? " disabled" : "") + '>下发执行</button>',
      '</div>'
    ].join("\n");

    drawer.classList.add("open");

    drawer.querySelector("#sc-fp-close").addEventListener("click", closeDrawer);
    drawer.querySelector("#sc-fp-cancel").addEventListener("click", closeDrawer);

    if (isBool) {
      var boolBtns = drawer.querySelectorAll(".scada-fp-bool-btn");
      var hiddenInp = drawer.querySelector("#sc-fp-val-input");
      for (var bIdx = 0; bIdx < boolBtns.length; bIdx++) {
        (function (btn) {
          btn.addEventListener("click", function () {
            if (disabled) return;
            for (var k = 0; k < boolBtns.length; k++) boolBtns[k].classList.remove("selected");
            btn.classList.add("selected");
            hiddenInp.value = btn.getAttribute("data-bool-val");
          });
        })(boolBtns[bIdx]);
      }
    } else {
      var rangeEl = drawer.querySelector("#sc-fp-range");
      var numEl = drawer.querySelector("#sc-fp-val-input");
      if (rangeEl && numEl) {
        rangeEl.addEventListener("input", function () { numEl.value = rangeEl.value; });
        numEl.addEventListener("input", function () { rangeEl.value = numEl.value; });
      }
    }

    var submitBtn = drawer.querySelector("#sc-fp-submit");
    submitBtn.addEventListener("click", async function () {
      if (disabled || S.drawerBusy) return;
      var fb = drawer.querySelector("#sc-fp-feedback");
      if (isCritical) {
        var chk = drawer.querySelector("#sc-fp-crit-chk");
        if (!chk || !chk.checked) {
          fb.innerHTML = '<div class="scada-fp-alert warn">请先勾选高危操作二次确认框后再下发。</div>';
          return;
        }
      }
      var rawVal = Number(drawer.querySelector("#sc-fp-val-input").value);
      if (!isFinite(rawVal)) {
        fb.innerHTML = '<div class="scada-fp-alert danger">请输入有效数值。</div>';
        return;
      }
      if (!isBool && (rawVal < minV || rawVal > maxV)) {
        fb.innerHTML = '<div class="scada-fp-alert danger">目标值超出安全写入范围 [' + minV + ', ' + maxV + ']。</div>';
        return;
      }

      S.drawerBusy = true;
      submitBtn.disabled = true;
      submitBtn.textContent = "执行中...";
      fb.innerHTML = '<div class="scada-fp-alert warn">正在下发指令并等待 PLC / 仿真回读确认...</div>';
      try {
        var res = await req("/api/control/write", {
          method: "POST",
          body: {
            device_id: S.activeDeviceId,
            point_id: pt.id,
            value: rawVal
          }
        });
        var rbNum = res && res.readback_value != null ? Number(res.readback_value) : rawVal;
        var rb = rbNum.toFixed(dec);
        var rbText = isBool ? (rbNum >= 0.5 ? boolOnLabel : boolOffLabel) : (rb + (pt.unit ? " " + pt.unit : ""));
        var valEl = drawer.querySelector(".scada-fp-val");
        if (valEl) valEl.textContent = rbText;
        fb.innerHTML = '<div class="scada-fp-alert ok">下发成功 · 回读确认值: <strong>' + esc(rbText) + "</strong></div>";
        showToast("已下发 " + pt.name + " -> " + rbText, false);
        await loadDeviceDetail(S.activeDeviceId, true);
        if (S.deviceData && S.deviceData.points && S.deviceData.points[pt.semantic_role]) {
          S.drawerPoint = S.deviceData.points[pt.semantic_role];
        }
      } catch (err) {
        fb.innerHTML = '<div class="scada-fp-alert danger">下发失败：' + esc(err.message) + "</div>";
        showToast("控制失败：" + err.message, true);
      } finally {
        S.drawerBusy = false;
        submitBtn.disabled = disabled;
        submitBtn.textContent = "下发执行";
      }
    });
  }

  function renderAlarmTicker() {
    if (!S.rootEl) return;
    var tbody = S.rootEl.querySelector("#sc-alarm-tbody");
    if (!tbody) return;
    if (!S.alarms || !S.alarms.length) {
      tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;color:var(--sc-text-dim)">当前无活动或历史告警</td></tr>';
      return;
    }
    var canAck = Number(S.user.level || 0) >= 1;
    var rows = [];
    var cap = Math.min(S.alarms.length, 15);
    for (var i = 0; i < cap; i++) {
      var a = S.alarms[i];
      var isUnack = a.ack_status !== "ACK";
      var pill = isUnack
        ? '<span class="scada-ack-pill unack">UNACK</span>'
        : '<span class="scada-ack-pill ack">ACK</span>';
      var loc = (a.building_code ? a.building_code + "栋" : "") + (a.floor_no ? "/" + a.floor_no : "");
      var actBtn = isUnack
        ? '<button type="button" class="scada-ack-mini" data-ack-id="' + a.state_id + '"' + (canAck ? "" : " disabled") + ">确认</button>"
        : '<span style="color:var(--sc-text-dim);font-size:10.5px">' + esc(a.ack_by || "已确认") + "</span>";
      var ruleText = String(a.rule_name || a.message || "--");
      var rawValText = String(a.value != null && a.value !== "" ? a.value : "--");
      var shortValText = rawValText.length > 22 ? rawValText.slice(0, 21) + "…" : rawValText;
      rows.push(
        '<tr data-alarm-dev="' + (a.device_id || "") + '" title="双击定位到设备">' +
        '  <td class="scada-num" title="' + esc(fmtTs(a.fired_at)) + '">' + esc(fmtTs(a.fired_at)) + "</td>" +
        '  <td title="' + esc(loc || "--") + '">' + esc(loc || "--") + "</td>" +
        '  <td style="font-weight:600;color:var(--sc-cyan)" title="' + esc(a.device_name || "--") + '">' + esc(a.device_name || "--") + "</td>" +
        '  <td title="' + esc(ruleText) + '">' + esc(ruleText) + "</td>" +
        '  <td class="scada-num" title="' + esc(rawValText) + '">' + esc(shortValText) + "</td>" +
        "  <td>" + pill + "</td>" +
        "  <td>" + actBtn + "</td>" +
        "</tr>"
      );
    }
    tbody.innerHTML = rows.join("");
  }

  async function ackSingleAlarm(stateId) {
    if (Number(S.user.level || 0) < 1) {
      showToast("当前账号为 L0 只读权限，无法确认告警", true);
      return;
    }
    try {
      await req("/api/alert/ack", { method: "POST", body: { state_id: Number(stateId) } });
      showToast("已确认告警 #" + stateId, false);
      await Promise.all([loadAlarms(), loadTree()]);
      if (S.modalKind === "active-alarms") openAlarmsModal(true);
      else if (S.modalKind === "history-alarms") openAlarmsModal(false);
    } catch (err) {
      showToast("确认失败：" + err.message, true);
    }
  }

  async function ackAllAlarms() {
    if (Number(S.user.level || 0) < 1) {
      showToast("当前账号为 L0 只读权限，无法批量确认告警", true);
      return;
    }
    try {
      var res = await req("/api/alert/ack-all", { method: "POST", body: { ack_note: "SCADA 底部栏一键确认" } });
      showToast("已一键确认 " + (res && res.acked != null ? res.acked : 0) + " 条告警", false);
      await Promise.all([loadAlarms(), loadTree()]);
    } catch (err) {
      showToast("一键确认失败：" + err.message, true);
    }
  }

  /* ---------------- Modal Helpers & 6 High-Frequency Tools ---------------- */
  function closeModal() {
    S.modalKind = null;
    if (!S.rootEl) return;
    var wrap = S.rootEl.querySelector("#sc-modal-wrap");
    if (wrap) {
      wrap.hidden = true;
      wrap.innerHTML = "";
    }
  }

  function showModal(title, bodyHtml, size) {
    if (!S.rootEl) return null;
    var wrap = S.rootEl.querySelector("#sc-modal-wrap");
    if (!wrap) return null;
    var sizeCls = "";
    if (size === true || size === "compact") sizeCls = " compact";
    else if (size === "wide") sizeCls = " wide";
    wrap.innerHTML = [
      '<div class="scada-modal' + sizeCls + '" role="dialog" aria-modal="true">',
      '  <div class="scada-modal-hd">',
      '    <h3>' + esc(title) + '</h3>',
      '    <button type="button" class="scada-collapse-btn" id="sc-modal-close" aria-label="关闭弹窗">✕</button>',
      '  </div>',
      '  <div class="scada-modal-body">' + bodyHtml + '</div>',
      '</div>'
    ].join("");
    wrap.hidden = false;
    wrap.querySelector("#sc-modal-close").addEventListener("click", closeModal);
    return wrap.querySelector(".scada-modal");
  }

  function openAlarmsModal(onlyFiring) {
    S.modalKind = onlyFiring ? "active-alarms" : "history-alarms";
    var list = (S.alarms || []).filter(function (a) { return onlyFiring ? a.status === "firing" : true; });
    var canAck = Number(S.user.level || 0) >= 1;
    var rows = list.map(function (a) {
      var isUnack = a.ack_status !== "ACK";
      var pill = isUnack ? '<span class="scada-ack-pill unack">UNACK</span>' : '<span class="scada-ack-pill ack">ACK</span>';
      var extra = onlyFiring
        ? (isUnack ? '<button type="button" class="scada-ack-mini" data-m-ack="' + a.state_id + '"' + (canAck ? "" : " disabled") + ">确认</button>" : "已确认")
        : esc((a.ack_by || "--") + (a.ack_at ? " · " + a.ack_at.slice(5, 19).replace("T", " ") : ""));
      return (
        "<tr>" +
        '<td class="scada-num">' + esc(fmtTs(a.fired_at)) + "</td>" +
        "<td>" + esc((a.building_code ? a.building_code + "栋/" : "") + (a.floor_no || "")) + "</td>" +
        "<td>" + esc(a.device_name || "--") + "</td>" +
        "<td>" + esc(a.rule_name || a.message) + "</td>" +
        '<td class="scada-num">' + esc(a.value || "--") + "</td>" +
        "<td>" + pill + "</td>" +
        "<td>" + extra + "</td>" +
        "</tr>"
      );
    }).join("");

    var html = [
      '<table class="scada-alarm-table">',
      '  <thead><tr><th>时间</th><th>位置</th><th>设备</th><th>告警说明</th><th>值</th><th>状态</th><th>' + (onlyFiring ? "操作" : "确认人 / 时间") + '</th></tr></thead>',
      '  <tbody>' + (rows || '<tr><td colspan="7" style="text-align:center;color:var(--sc-text-dim)">暂无记录</td></tr>') + '</tbody>',
      '</table>'
    ].join("");

    var modal = showModal(onlyFiring ? "即时警报（进行中）" : "历史警报记录", html, false);
    if (modal && onlyFiring) {
      var btns = modal.querySelectorAll("[data-m-ack]");
      for (var i = 0; i < btns.length; i++) {
        (function (b) {
          b.addEventListener("click", function () { ackSingleAlarm(b.getAttribute("data-m-ack")); });
        })(btns[i]);
      }
    }
  }

  /* Psychrometric Calculations (101.325 kPa standard atmosphere) */
  function satVaporPressureKpa(tC) {
    return 0.61078 * Math.exp((17.27 * tC) / (tC + 237.3));
  }

  function humidityRatioGkg(tC, rhPct) {
    var pv = (Math.max(0, Math.min(100, rhPct)) / 100) * satVaporPressureKpa(tC);
    var denom = Math.max(0.5, 101.325 - pv);
    return 621.98 * (pv / denom);
  }

  function enthalpyKjKg(tC, wGkg) {
    var w = wGkg / 1000;
    return 1.006 * tC + w * (2501 + 1.86 * tC);
  }

  async function openPsychrometricModal() {
    S.modalKind = "psychro";
    var srcData = S.deviceData;
    var fallbackDevId = S.activeDeviceId || S.lastDeviceId || S.defaultDeviceId;
    if ((!srcData || !srcData.points) && fallbackDevId) {
      try {
        srcData = await req("/api/scada/device/" + fallbackDevId);
      } catch (e) {
        srcData = null;
      }
    }
    var pts = (srcData && srcData.points) || {};
    var tRet = pts.return_temp && pts.return_temp.value != null ? Number(pts.return_temp.value) : 25.2;
    var rhRet = pts.return_rh && pts.return_rh.value != null ? Number(pts.return_rh.value) : 53.0;
    var tSup = pts.supply_temp && pts.supply_temp.value != null ? Number(pts.supply_temp.value) : 21.8;
    var rhSup = pts.supply_rh && pts.supply_rh.value != null ? Number(pts.supply_rh.value) : 48.5;
    var tSp = pts.temp_sp && pts.temp_sp.value != null ? Number(pts.temp_sp.value) : 22.0;
    var rhSp = pts.rh_sp && pts.rh_sp.value != null ? Number(pts.rh_sp.value) : 50.0;

    var W = 680, H = 360, padL = 54, padR = 24, padT = 20, padB = 42;
    var tMin = 10, tMax = 38, wMin = 0, wMax = 24;
    function xOf(t) { return padL + ((t - tMin) / (tMax - tMin)) * (W - padL - padR); }
    function yOf(w) { return H - padB - ((w - wMin) / (wMax - wMin)) * (H - padT - padB); }

    var rhLevels = [20, 40, 50, 60, 80, 100];
    var curves = [];
    for (var r = 0; r < rhLevels.length; r++) {
      var rh = rhLevels[r];
      var segs = [];
      for (var tc = tMin; tc <= tMax; tc += 1) {
        var wg = humidityRatioGkg(tc, rh);
        if (wg <= wMax) {
          segs.push(xOf(tc).toFixed(1) + "," + yOf(wg).toFixed(1));
        }
      }
      if (segs.length >= 2) {
        var isSat = rh === 100;
        curves.push(
          '<polyline fill="none" stroke="' + (isSat ? "var(--sc-cyan)" : "var(--sc-border-strong)") +
          '" stroke-width="' + (isSat ? "2" : "1") + '" stroke-dasharray="' + (isSat ? "" : "3 3") +
          '" points="' + segs.join(" ") + '"/>'
        );
        var lastPt = segs[segs.length - 1].split(",");
        curves.push('<text x="' + (Number(lastPt[0]) - 26) + '" y="' + (Number(lastPt[1]) - 4) + '" fill="var(--sc-text-dim)" font-size="9.5">' + rh + "%</text>");
      }
    }

    /* Cleanroom target zone: T 20..24℃, RH 40..60% */
    var zPts = [
      xOf(20).toFixed(1) + "," + yOf(humidityRatioGkg(20, 40)).toFixed(1),
      xOf(24).toFixed(1) + "," + yOf(humidityRatioGkg(24, 40)).toFixed(1),
      xOf(24).toFixed(1) + "," + yOf(humidityRatioGkg(24, 60)).toFixed(1),
      xOf(20).toFixed(1) + "," + yOf(humidityRatioGkg(20, 60)).toFixed(1)
    ];

    var wRet = humidityRatioGkg(tRet, rhRet), hRet = enthalpyKjKg(tRet, wRet);
    var wSup = humidityRatioGkg(tSup, rhSup), hSup = enthalpyKjKg(tSup, wSup);
    var wSp = humidityRatioGkg(tSp, rhSp), hSp = enthalpyKjKg(tSp, wSp);

    var grid = [];
    for (var tx = 10; tx <= 38; tx += 4) {
      var gx = xOf(tx).toFixed(1);
      grid.push('<line x1="' + gx + '" y1="' + padT + '" x2="' + gx + '" y2="' + (H - padB) + '" stroke="var(--sc-border)" stroke-opacity="0.4"/>');
      grid.push('<text x="' + gx + '" y="' + (H - padB + 16) + '" text-anchor="middle" fill="var(--sc-text-dim)" font-size="10" class="scada-num">' + tx + "℃</text>");
    }
    for (var wy = 0; wy <= 24; wy += 4) {
      var gy = yOf(wy).toFixed(1);
      grid.push('<line x1="' + padL + '" y1="' + gy + '" x2="' + (W - padR) + '" y2="' + gy + '" stroke="var(--sc-border)" stroke-opacity="0.4"/>');
      grid.push('<text x="' + (padL - 8) + '" y="' + (Number(gy) + 3) + '" text-anchor="end" fill="var(--sc-text-dim)" font-size="10" class="scada-num">' + wy + "</text>");
    }

    var svg = [
      '<svg viewBox="0 0 ' + W + " " + H + '" style="width:100%;height:auto;background:var(--sc-bg);border:1px solid var(--sc-border);border-radius:8px">',
      grid.join(""),
      curves.join(""),
      '  <polygon points="' + zPts.join(" ") + '" fill="var(--sc-green-soft)" stroke="var(--sc-green)" stroke-width="1.3"/>',
      '  <text x="' + xOf(22).toFixed(1) + '" y="' + (yOf(humidityRatioGkg(22, 60)) - 6).toFixed(1) + '" text-anchor="middle" fill="var(--sc-green)" font-size="10" font-weight="700">洁净目标区 (20~24℃, 40~60%)</text>',
      '  <line x1="' + xOf(tRet).toFixed(1) + '" y1="' + yOf(wRet).toFixed(1) + '" x2="' + xOf(tSup).toFixed(1) + '" y2="' + yOf(wSup).toFixed(1) + '" stroke="var(--sc-cyan)" stroke-width="2" stroke-dasharray="5 3"/>',
      '  <circle cx="' + xOf(tRet).toFixed(1) + '" cy="' + yOf(wRet).toFixed(1) + '" r="6" fill="var(--sc-amber)" stroke="#0F172A" stroke-width="1.5"/>',
      '  <text x="' + (xOf(tRet) + 9).toFixed(1) + '" y="' + (yOf(wRet) + 4).toFixed(1) + '" fill="var(--sc-amber)" font-size="11" font-weight="700">回风</text>',
      '  <circle cx="' + xOf(tSup).toFixed(1) + '" cy="' + yOf(wSup).toFixed(1) + '" r="6.5" fill="var(--sc-cyan)" stroke="#0F172A" stroke-width="1.5"/>',
      '  <text x="' + (xOf(tSup) + 9).toFixed(1) + '" y="' + (yOf(wSup) + 4).toFixed(1) + '" fill="var(--sc-cyan)" font-size="11" font-weight="700">送风</text>',
      '  <rect x="' + (xOf(tSp) - 5).toFixed(1) + '" y="' + (yOf(wSp) - 5).toFixed(1) + '" width="10" height="10" fill="none" stroke="var(--sc-green)" stroke-width="2"/>',
      '  <text x="' + (xOf(tSp) + 9).toFixed(1) + '" y="' + (yOf(wSp) - 7).toFixed(1) + '" fill="var(--sc-green)" font-size="10.5" font-weight="700">目标SP</text>',
      '  <text x="' + (W / 2) + '" y="' + (H - 8) + '" text-anchor="middle" fill="var(--sc-text-dim)" font-size="11">干球温度 Dry-Bulb Temp (℃)</text>',
      '  <text x="14" y="' + (H / 2) + '" text-anchor="middle" fill="var(--sc-text-dim)" font-size="11" transform="rotate(-90 14 ' + (H / 2) + ')">含湿量 d (g/kg)</text>',
      '</svg>',
      '<div class="scada-arch-grid" style="margin-top:12px;margin-bottom:0">',
      '  <div class="scada-arch-card"><div class="k">回风状态（橙点）</div><div class="v" style="color:var(--sc-amber);font-size:14px">' + tRet.toFixed(1) + "℃ / " + rhRet.toFixed(1) + "% · " + hRet.toFixed(1) + " kJ/kg</div></div>",
      '  <div class="scada-arch-card"><div class="k">送风状态（青点）</div><div class="v" style="color:var(--sc-cyan);font-size:14px">' + tSup.toFixed(1) + "℃ / " + rhSup.toFixed(1) + "% · " + hSup.toFixed(1) + " kJ/kg</div></div>",
      '  <div class="scada-arch-card"><div class="k">设定目标（绿框）</div><div class="v" style="color:var(--sc-green);font-size:14px">' + tSp.toFixed(1) + "℃ / " + rhSp.toFixed(1) + "% · " + hSp.toFixed(1) + " kJ/kg</div></div>",
      '</div>'
    ].join("");

    showModal("空气焓湿图 · Psychrometric Chart (" + ((srcData && srcData.device && srcData.device.name) || "A-AHU-203") + ")", svg, false);
  }

  async function openHistoryTrendModal(minutes) {
    S.modalKind = "history-trend";
    var mins = minutes || 60;
    var devId = S.activeDeviceId || S.lastDeviceId || S.defaultDeviceId;
    if (!devId) {
      showToast("当前无可用设备", true);
      return;
    }
    var modal = showModal("多点位历史曲线", '<div style="padding:24px;text-align:center;color:var(--sc-text-dim)">正在加载近 ' + mins + ' 分钟历史数据...</div>', false);
    if (!modal) return;
    try {
      var pts = (S.deviceData && S.deviceData.device && Number(S.deviceData.device.id) === Number(devId) && S.deviceData.points) || {};
      var preferRoles = ["supply_temp", "supply_rh", "cw_valve_fb", "sf_freq_fb", "hepa_dp"];
      var ids = [];
      for (var i = 0; i < preferRoles.length; i++) {
        if (pts[preferRoles[i]]) ids.push(pts[preferRoles[i]].id);
      }
      var qs = "?minutes=" + mins + (ids.length ? "&point_ids=" + ids.join(",") : "");
      var data = await req("/api/scada/device/" + devId + "/history" + qs);
      var series = (data && data.series) || [];
      var W = 700, H = 300, padL = 48, padR = 20, padT = 18, padB = 34;

      var tMin = Infinity, tMax = -Infinity;
      for (var s = 0; s < series.length; s++) {
        var arr = series[s].points || [];
        for (var p = 0; p < arr.length; p++) {
          if (arr[p].ts < tMin) tMin = arr[p].ts;
          if (arr[p].ts > tMax) tMax = arr[p].ts;
        }
      }
      if (!isFinite(tMin) || tMax <= tMin) {
        tMin = Math.floor(Date.now() / 1000) - mins * 60;
        tMax = Math.floor(Date.now() / 1000);
      }

      var lines = [];
      var legend = [];
      for (var k = 0; k < series.length; k++) {
        var ser = series[k];
        var col = SERIES_COLORS[k % SERIES_COLORS.length];
        var sp = ser.points || [];
        var vMin = Infinity, vMax = -Infinity;
        for (var q = 0; q < sp.length; q++) {
          if (sp[q].value < vMin) vMin = sp[q].value;
          if (sp[q].value > vMax) vMax = sp[q].value;
        }
        if (!isFinite(vMin)) { vMin = 0; vMax = 100; }
        if (vMax - vMin < 0.2) { vMax += 1; vMin -= 1; }
        var coords = [];
        for (var r = 0; r < sp.length; r++) {
          var px = padL + ((sp[r].ts - tMin) / (tMax - tMin)) * (W - padL - padR);
          var py = H - padB - ((sp[r].value - vMin) / (vMax - vMin)) * (H - padT - padB);
          coords.push(px.toFixed(1) + "," + py.toFixed(1));
        }
        if (coords.length >= 2) {
          lines.push('<polyline fill="none" stroke="' + col + '" stroke-width="2" points="' + coords.join(" ") + '"/>');
        }
        var lastV = sp.length ? sp[sp.length - 1].value.toFixed(1) : "--";
        legend.push(
          '<div style="display:inline-flex;align-items:center;gap:6px;padding:4px 8px;border-radius:6px;background:var(--sc-panel-2);border:1px solid var(--sc-border);font-size:11.5px">' +
          '<span style="width:10px;height:3px;background:' + col + ';display:inline-block"></span>' +
          '<span>' + esc(ser.name) + '</span>' +
          '<strong class="scada-num" style="color:' + col + '">' + esc(lastV) + " " + esc(ser.unit) + "</strong></div>"
        );
      }

      var body = modal.querySelector(".scada-modal-body");
      body.innerHTML = [
        '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;gap:8px;flex-wrap:wrap">',
        '  <div style="font-size:12px;color:var(--sc-text-dim)">设备：<strong>' + esc(data.device_name || "") + "</strong>（各曲线按自身量程归一化叠绘，便于观测因果联动）</div>",
        '  <div class="scada-seg">',
        '    <button type="button" class="scada-seg-btn' + (mins === 30 ? " active" : "") + '" data-hmin="30">30m</button>',
        '    <button type="button" class="scada-seg-btn' + (mins === 60 ? " active" : "") + '" data-hmin="60">1h</button>',
        '    <button type="button" class="scada-seg-btn' + (mins === 360 ? " active" : "") + '" data-hmin="360">6h</button>',
        '  </div>',
        '</div>',
        '<svg viewBox="0 0 ' + W + " " + H + '" style="width:100%;height:auto;background:var(--sc-bg);border:1px solid var(--sc-border);border-radius:8px">',
        '  <line x1="' + padL + '" y1="' + padT + '" x2="' + padL + '" y2="' + (H - padB) + '" stroke="var(--sc-border-strong)"/>',
        '  <line x1="' + padL + '" y1="' + (H - padB) + '" x2="' + (W - padR) + '" y2="' + (H - padB) + '" stroke="var(--sc-border-strong)"/>',
        '  <line x1="' + padL + '" y1="' + ((padT + H - padB) / 2).toFixed(1) + '" x2="' + (W - padR) + '" y2="' + ((padT + H - padB) / 2).toFixed(1) + '" stroke="var(--sc-border)" stroke-dasharray="4 4"/>',
        lines.join(""),
        '  <text x="' + padL + '" y="' + (H - 10) + '" fill="var(--sc-text-dim)" font-size="10" class="scada-num">' + esc(fmtTs(tMin)) + '</text>',
        '  <text x="' + (W - padR) + '" y="' + (H - 10) + '" text-anchor="end" fill="var(--sc-text-dim)" font-size="10" class="scada-num">' + esc(fmtTs(tMax)) + '</text>',
        '</svg>',
        '<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:10px">' + legend.join("") + '</div>'
      ].join("");

      var minBtns = body.querySelectorAll("[data-hmin]");
      for (var m = 0; m < minBtns.length; m++) {
        (function (btn) {
          btn.addEventListener("click", function () {
            openHistoryTrendModal(Number(btn.getAttribute("data-hmin")));
          });
        })(minBtns[m]);
      }
    } catch (err) {
      var bEl = modal.querySelector(".scada-modal-body");
      if (bEl) bEl.innerHTML = '<div class="scada-fp-alert danger">加载历史曲线失败：' + esc(err.message) + "</div>";
    }
  }

  async function openArchitectureModal() {
    S.modalKind = "architecture";
    var modal = showModal("系统通信架构与采集链路", '<div style="padding:24px;text-align:center;color:var(--sc-text-dim)">正在查询采集链路状态...</div>', false);
    if (!modal) return;
    modal.classList.add("wide");
    try {
      var arch = await req("/api/scada/architecture");
      var protos = (arch && arch.protocols) || [];
      var protoRows = protos.map(function (p) {
        return (
          "<tr>" +
          '<td style="font-weight:700;color:var(--sc-cyan)">' + esc(p.protocol) + "</td>" +
          '<td class="scada-num">' + p.total + "</td>" +
          '<td class="scada-num" style="color:var(--sc-green)">' + p.online + "</td>" +
          '<td class="scada-num" style="color:' + (p.offline > 0 ? "var(--sc-red)" : "var(--sc-text-dim)") + '">' + p.offline + "</td>" +
          "</tr>"
        );
      }).join("");
      var svgHtml = (window.QecsPowerWaterTemplates && typeof window.QecsPowerWaterTemplates.renderArchitectureSvg === "function")
        ? '<div class="scada-arch-svg-wrap">' + window.QecsPowerWaterTemplates.renderArchitectureSvg(arch) + "</div>"
        : "";
      var body = modal.querySelector(".scada-modal-body");
      body.innerHTML = [
        svgHtml,
        '<div class="scada-arch-grid">',
        '  <div class="scada-arch-card"><div class="k">运行模式</div><div class="v" style="color:var(--sc-cyan)">' + esc(arch.data_mode) + '</div></div>',
        '  <div class="scada-arch-card"><div class="k">在线 / 总设备</div><div class="v" style="color:var(--sc-green)">' + arch.online_devices + " / " + arch.total_devices + '</div></div>',
        '  <div class="scada-arch-card"><div class="k">启用点位总数</div><div class="v">' + arch.total_points + '</div></div>',
        '  <div class="scada-arch-card"><div class="k">数据库体积</div><div class="v">' + esc(fmtBytes(arch.db_size_bytes)) + '</div></div>',
        '  <div class="scada-arch-card"><div class="k">最近采集时间</div><div class="v" style="font-size:13px">' + esc(fmtTs(arch.last_reading_ts)) + '</div></div>',
        '  <div class="scada-arch-card"><div class="k">活动告警数</div><div class="v" style="color:' + (arch.active_alarms > 0 ? "var(--sc-red)" : "var(--sc-green)") + '">' + arch.active_alarms + '</div></div>',
        '</div>',
        '<table class="scada-alarm-table">',
        '  <thead><tr><th>采集协议链路</th><th>设备总数</th><th>在线</th><th>离线</th></tr></thead>',
        '  <tbody>' + (protoRows || '<tr><td colspan="4" style="text-align:center;color:var(--sc-text-dim)">暂无协议链路</td></tr>') + '</tbody>',
        '</table>'
      ].join("");
    } catch (err) {
      var bEl = modal.querySelector(".scada-modal-body");
      if (bEl) bEl.innerHTML = '<div class="scada-fp-alert danger">查询失败：' + esc(err.message) + "</div>";
    }
  }

  async function openControlAuditModal() {
    S.modalKind = "control-audit";
    var modal = showModal("远程控制指令审计记录", '<div style="text-align:center;padding:24px;color:var(--sc-text-dim)">加载指令审计日志...</div>', false);
    if (!modal) return;
    try {
      var rows = await req("/api/control/logs?limit=50");
      var list = Array.isArray(rows) ? rows : [];
      var trs = list.map(function (r) {
        var st = String(r.status || "");
        var cls = st === "SUCCESS" ? "var(--sc-green)" : (st === "PENDING" ? "var(--sc-amber)" : "var(--sc-red)");
        var rb = r.readback_value == null ? "-" : String(r.readback_value);
        return (
          "<tr>" +
          '<td class="scada-num">' + esc(fmtTs(r.issued_at)) + "</td>" +
          "<td>" + esc(r.operator || "-") + "</td>" +
          '<td class="scada-num">#' + esc(r.device_id) + "/#" + esc(r.point_id) + "</td>" +
          '<td class="scada-num">' + esc(r.target_addr || "-") + "</td>" +
          '<td class="scada-num">' + esc(r.write_value) + "</td>" +
          '<td class="scada-num">' + esc(rb) + "</td>" +
          '<td style="color:' + cls + ';font-weight:700">' + esc(st) + "</td>" +
          "<td>" + esc(r.error_msg || "OK") + "</td>" +
          "</tr>"
        );
      }).join("");
      var bodyEl = modal.querySelector(".scada-modal-body");
      if (bodyEl) {
        bodyEl.innerHTML = [
          '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">',
          '  <span style="font-size:12px;color:var(--sc-text-dim)">最近 50 条 PLC / SCADA 远程写入与回读闭环记录</span>',
          '  <button type="button" class="scada-tool-btn" id="sc-audit-refresh">刷新记录</button>',
          "</div>",
          '<div style="overflow:auto;max-height:420px;border:1px solid var(--sc-border);border-radius:6px">',
          '  <table class="scada-alarm-table">',
          '    <thead><tr><th>时间</th><th>操作员</th><th>设备/点位</th><th>目标地址</th><th>写入值</th><th>回读值</th><th>状态</th><th>结果说明</th></tr></thead>',
          "    <tbody>" + (trs || '<tr><td colspan="8" style="text-align:center;color:var(--sc-text-dim);padding:18px">暂无远程控制审计记录</td></tr>') + "</tbody>",
          "  </table>",
          "</div>"
        ].join("");
        var refBtn = bodyEl.querySelector("#sc-audit-refresh");
        if (refBtn) refBtn.addEventListener("click", function () { openControlAuditModal(); });
      }
    } catch (err) {
      var bEl = modal.querySelector(".scada-modal-body");
      if (bEl) bEl.innerHTML = '<div class="scada-fp-alert danger">加载指令审计失败：' + esc(err.message) + "</div>";
    }
  }

  function openQmsBatchView() {
    if (S.fullscreen) {
      S.fullscreen = false;
      var shell = S.rootEl && S.rootEl.querySelector("#sc-shell");
      if (shell) shell.classList.remove("scada-fullscreen");
    }
    window.location.hash = "#workbench/qms";
  }

  function openUserSwitchModal() {
    S.modalKind = "user-switch";
    var demos = [
      { u: "viewer", p: "qecs1234", label: "viewer · L0 只读" },
      { u: "inspector", p: "qecs1234", label: "inspector · L1 巡检" },
      { u: "operator", p: "qecs1234", label: "operator · L2 操作员" },
      { u: "engineer", p: "qecs1234", label: "engineer · L3 工程师" },
      { u: "admin", p: "", label: "admin · L4 管理员" }
    ];
    var demoBtns = demos.map(function (d) {
      return '<button type="button" class="scada-tool-btn" data-fill-u="' + esc(d.u) + '" data-fill-p="' + esc(d.p) + '">' + esc(d.label) + "</button>";
    }).join("");

    var html = [
      '<div style="font-size:12px;color:var(--sc-text-dim);margin-bottom:8px">当前账号：<strong>' +
      esc(S.user.username) + "</strong> (" + esc(LEVEL_NAMES[S.user.level] || ("Level " + S.user.level)) + ")</div>",
      '<div style="font-size:11.5px;color:var(--sc-text-dim);margin-bottom:6px">一键填入演示账号（L0~L3 演示口令 qecs1234）：</div>',
      '<div class="scada-demo-grid">' + demoBtns + '</div>',
      '<div style="display:flex;flex-direction:column;gap:8px">',
      '  <input type="text" class="scada-fp-input" id="sc-sw-user" placeholder="账号（如 operator / admin）" value="' + esc(S.user.username) + '">',
      '  <input type="password" class="scada-fp-input" id="sc-sw-pass" placeholder="密码">',
      '  <div id="sc-sw-msg"></div>',
      '  <button type="button" class="scada-tool-btn primary" id="sc-sw-submit" style="justify-content:center;padding:8px">登录并切换权限</button>',
      '</div>'
    ].join("");

    var modal = showModal("账号与五级权限快速切换", html, true);
    if (!modal) return;
    var uInp = modal.querySelector("#sc-sw-user");
    var pInp = modal.querySelector("#sc-sw-pass");
    var msgEl = modal.querySelector("#sc-sw-msg");
    var fillBtns = modal.querySelectorAll("[data-fill-u]");
    for (var i = 0; i < fillBtns.length; i++) {
      (function (b) {
        b.addEventListener("click", function () {
          uInp.value = b.getAttribute("data-fill-u");
          pInp.value = b.getAttribute("data-fill-p");
          if (!pInp.value) pInp.focus();
        });
      })(fillBtns[i]);
    }
    modal.querySelector("#sc-sw-submit").addEventListener("click", async function () {
      msgEl.innerHTML = "";
      try {
        await req("/api/login", {
          method: "POST",
          body: { username: uInp.value.trim(), password: pInp.value }
        });
        await loadSessionInfo();
        closeModal();
        showToast("已切换账号：" + S.user.username + " (Level " + S.user.level + ")", false);
        renderAlarmTicker();
        if (S.drawerPoint) openDrawer(S.drawerPoint);
        connectWs();
      } catch (err) {
        msgEl.innerHTML = '<div class="scada-fp-alert danger">切换失败：' + esc(err.message) + "</div>";
      }
    });
  }

  function triggerDownload(url) {
    var a = document.createElement("a");
    a.href = url;
    a.setAttribute("download", "");
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  function openPointsImportModal() {
    S.modalKind = "points-import";
    var curLvl = Number(S.user.level || 0);
    var canImport = curLvl >= 3;
    var disAttr = canImport ? "" : " disabled";
    var tipHtml = canImport
      ? ""
      : '<div class="scada-fp-alert warn" style="margin-bottom:10px">批量导入需要 Level 3（工艺工程师）及以上权限，当前账号为 Level ' +
        esc(curLvl) + "，仅可下载模板或导出当前点表。</div>";

    var html = [
      '<div class="scada-p4-section">',
      '  <div class="scada-p4-toolbar">',
      '    <div class="scada-p4-toolbar-group">',
      '      <button type="button" class="scada-tool-btn" id="sc-imp-tpl-btn">下载 CSV 模板</button>',
      '      <button type="button" class="scada-tool-btn" id="sc-imp-exp-btn">导出当前点表</button>',
      '      <button type="button" class="scada-tool-btn" id="sc-imp-pick-btn">选择本地 CSV</button>',
      '      <button type="button" class="scada-tool-btn" id="sc-imp-clear-btn">清空</button>',
      '      <input type="file" id="sc-imp-file" accept=".csv,text/csv" hidden>',
      '    </div>',
      '    <span class="scada-p4-hint" id="sc-imp-filename">支持直接粘贴 CSV 文本或读取本地 .csv 文件</span>',
      '  </div>',
      tipHtml,
      '  <textarea class="scada-p4-textarea" id="sc-imp-csv" rows="9" placeholder="粘贴或导入点表 CSV（必填列：building_code, floor_no, device_name, equipment_type, protocol, host, port, point_name, semantic_role, data_type, reg_addr...）"></textarea>',
      '  <div class="scada-p4-actions">',
      '    <span class="scada-p4-hint">建议先执行预演校验（Dry Run）确认无逐行错误后再正式写入数据库。</span>',
      '    <div class="scada-p4-toolbar-group">',
      '      <button type="button" class="scada-tool-btn" id="sc-imp-dryrun"' + disAttr + '>预演校验 (Dry Run)</button>',
      '      <button type="button" class="scada-tool-btn primary" id="sc-imp-commit"' + disAttr + '>确认正式导入</button>',
      '    </div>',
      '  </div>',
      '  <div id="sc-imp-result" class="scada-p4-result" hidden></div>',
      '</div>'
    ].join("\n");

    var modal = showModal("批量点表 CSV 导入导出", html, "wide");
    if (!modal) return;

    var csvEl = modal.querySelector("#sc-imp-csv");
    var fileEl = modal.querySelector("#sc-imp-file");
    var fnameEl = modal.querySelector("#sc-imp-filename");
    var dryBtn = modal.querySelector("#sc-imp-dryrun");
    var commitBtn = modal.querySelector("#sc-imp-commit");
    var resEl = modal.querySelector("#sc-imp-result");

    modal.querySelector("#sc-imp-tpl-btn").addEventListener("click", function () {
      triggerDownload("/api/scada/points/template");
    });

    modal.querySelector("#sc-imp-exp-btn").addEventListener("click", function () {
      triggerDownload("/api/scada/points/export");
    });

    modal.querySelector("#sc-imp-pick-btn").addEventListener("click", function () {
      if (fileEl) fileEl.click();
    });

    modal.querySelector("#sc-imp-clear-btn").addEventListener("click", function () {
      if (csvEl) csvEl.value = "";
      if (fnameEl) fnameEl.textContent = "已清空文本";
      if (resEl) {
        resEl.hidden = true;
        resEl.innerHTML = "";
      }
    });

    if (fileEl) {
      fileEl.addEventListener("change", function () {
        var f = fileEl.files && fileEl.files[0];
        fileEl.value = "";
        if (!f) return;
        var reader = new FileReader();
        reader.onload = function () {
          if (csvEl) csvEl.value = String(reader.result || "");
          if (fnameEl) fnameEl.textContent = "已加载文件：" + f.name + " (" + fmtBytes(f.size) + ")";
        };
        reader.onerror = function () {
          showToast("读取本地 CSV 文件失败", true);
        };
        reader.readAsText(f, "utf-8");
      });
    }

    function renderImportResult(data, isDryRun, errMsg) {
      if (!resEl) return;
      resEl.hidden = false;
      if (!data) {
        resEl.innerHTML = '<div class="scada-fp-alert danger">' + esc(errMsg || "导入请求失败") + "</div>";
        return;
      }
      var errs = Array.isArray(data.errors) ? data.errors : [];
      var errCount = data.error_count != null ? Number(data.error_count) : errs.length;
      var bannerCls = errCount > 0 || errMsg ? "danger" : "ok";
      var bannerTxt = errMsg
        ? errMsg
        : (isDryRun
            ? (errCount > 0
                ? "预演校验未通过：发现 " + errCount + " 处错误，请修正后重试。"
                : "预演校验通过：共 " + esc(data.valid_rows || 0) + " 行有效数据，0 处错误，可执行正式导入。")
            : "正式导入成功：新增设备 " + esc(data.devices_created || 0) + " 台、更新设备 " + esc(data.devices_updated || 0) +
              " 台；新增点位 " + esc(data.points_created || 0) + " 个、更新点位 " + esc(data.points_updated || 0) + " 个。左侧空间树已自动刷新。");

      var cardsHtml = [
        '<div class="scada-p4-summary-grid">',
        '  <div class="scada-arch-card"><div class="k">有效 / 总行数</div><div class="v scada-num">' + esc(data.valid_rows || 0) + ' / ' + esc(data.total_rows || 0) + '</div></div>',
        '  <div class="scada-arch-card"><div class="k">校验错误数</div><div class="v scada-num" style="color:' + (errCount > 0 ? "var(--sc-red)" : "var(--sc-green)") + '">' + esc(errCount) + '</div></div>',
        '  <div class="scada-arch-card"><div class="k">新增设备数</div><div class="v scada-num" style="color:var(--sc-cyan)">' + esc(data.devices_created || 0) + '</div></div>',
        '  <div class="scada-arch-card"><div class="k">更新设备数</div><div class="v scada-num">' + esc(data.devices_updated || 0) + '</div></div>',
        '  <div class="scada-arch-card"><div class="k">新增点位数</div><div class="v scada-num" style="color:var(--sc-green)">' + esc(data.points_created || 0) + '</div></div>',
        '  <div class="scada-arch-card"><div class="k">更新点位数</div><div class="v scada-num">' + esc(data.points_updated || 0) + '</div></div>',
        '</div>'
      ].join("");

      var errTableHtml = "";
      if (errs.length > 0) {
        var rowsHtml = errs.map(function (e) {
          return (
            "<tr>" +
            '<td class="scada-num">第 ' + esc(e.row) + " 行</td>" +
            '<td><code class="scada-p4-code">' + esc(e.field || "-") + "</code></td>" +
            '<td style="color:var(--sc-red)">' + esc(e.message || "-") + "</td>" +
            "</tr>"
          );
        }).join("");
        errTableHtml = [
          '<div class="scada-p4-subhd">逐行校验错误列表（共 ' + esc(errs.length) + ' 项）</div>',
          '<div class="scada-p4-table-wrap" style="max-height:220px">',
          '  <table class="scada-alarm-table scada-p4-table">',
          '    <thead><tr><th style="width:90px">行号</th><th style="width:160px">字段</th><th>错误说明</th></tr></thead>',
          '    <tbody>' + rowsHtml + '</tbody>',
          '  </table>',
          '</div>'
        ].join("");
      }

      resEl.innerHTML =
        '<div class="scada-fp-alert ' + bannerCls + '" style="margin-bottom:10px">' + esc(bannerTxt) + "</div>" +
        cardsHtml +
        errTableHtml;
    }

    async function runImport(dryRun) {
      if (!canImport) {
        showToast("批量导入需要 Level 3 及以上权限", true);
        return;
      }
      var text = csvEl ? csvEl.value : "";
      if (!text.trim()) {
        renderImportResult(null, dryRun, "请先粘贴 CSV 内容或选择本地 .csv 文件");
        return;
      }
      if (dryBtn) dryBtn.disabled = true;
      if (commitBtn) commitBtn.disabled = true;
      try {
        var data = await req("/api/scada/points/import", {
          method: "POST",
          body: { csv_text: text, dry_run: !!dryRun }
        });
        renderImportResult(data, dryRun, null);
        if (!dryRun) {
          showToast("点表导入成功，正在刷新空间树...", false);
          await loadTree();
        } else if (data && Number(data.error_count || 0) === 0) {
          showToast("预演校验通过", false);
        } else {
          showToast("预演校验发现错误，请查看逐行提示", true);
        }
      } catch (err) {
        renderImportResult(err.data || null, dryRun, err.message);
        showToast("点表导入失败：" + err.message, true);
      } finally {
        if (dryBtn) dryBtn.disabled = !canImport;
        if (commitBtn) commitBtn.disabled = !canImport;
      }
    }

    if (dryBtn) dryBtn.addEventListener("click", function () { runImport(true); });
    if (commitBtn) commitBtn.addEventListener("click", function () { runImport(false); });
  }

  function openSchedulesModal() {
    S.modalKind = "schedules";
    var curLvl = Number(S.user.level || 0);
    var canEdit = curLvl >= 2;
    var disAttr = canEdit ? "" : " disabled";
    var permWarnHtml = canEdit
      ? ""
      : '<div class="scada-fp-alert warn" style="margin-bottom:10px">新建、启停、试跑或删除排程需要 Level 2（操作员）及以上权限，当前账号为 Level ' +
        esc(curLvl) + "（仅可查看）。</div>";

    var html = [
      '<div class="scada-p4-section">',
      '  <div class="scada-p4-toolbar">',
      '    <span class="scada-p4-subhd" style="margin:0">现有错峰定时排程</span>',
      '    <button type="button" class="scada-tool-btn" id="sc-sched-refresh">刷新列表</button>',
      '  </div>',
      '  <div class="scada-p4-table-wrap" style="max-height:240px">',
      '    <table class="scada-alarm-table scada-p4-table">',
      '      <thead>',
      '        <tr>',
      '          <th>名称</th>',
      '          <th>目标（栋 / 层 / 设备类型）</th>',
      '          <th style="width:68px">动作</th>',
      '          <th style="width:118px">时间与星期</th>',
      '          <th style="width:72px">错峰间隔</th>',
      '          <th style="width:66px">状态</th>',
      '          <th>最近执行结果</th>',
      '          <th style="width:186px">操作</th>',
      '        </tr>',
      '      </thead>',
      '      <tbody id="sc-sched-tbody"><tr><td colspan="8" style="text-align:center;color:var(--sc-text-dim);padding:18px">加载错峰排程中...</td></tr></tbody>',
      '    </table>',
      '  </div>',
      '  <div id="sc-sched-run-result" class="scada-p4-run-box" hidden></div>',
      '  <div class="scada-p4-form-card">',
      '    <div class="scada-p4-subhd" style="margin-top:0">新建按栋 / 按楼层错峰排程</div>',
      permWarnHtml,
      '    <div class="scada-p4-form-grid">',
      '      <label class="scada-p4-field"><span>排程名称</span><input type="text" class="scada-p4-input" id="sc-sf-name" placeholder="如：A栋1F工作日早班启机"' + disAttr + '></label>',
      '      <label class="scada-p4-field"><span>栋别</span><select class="scada-p4-select" id="sc-sf-bldg"' + disAttr + '><option value="A">A 栋</option><option value="B">B 栋</option><option value="C">C 栋</option><option value="D">D 栋</option><option value="F">F 栋</option></select></label>',
      '      <label class="scada-p4-field"><span>楼层</span><select class="scada-p4-select" id="sc-sf-floor"' + disAttr + '><option value="">全部（整栋）</option><option value="B1">B1</option><option value="1F">1F</option><option value="2F">2F</option><option value="3F">3F</option><option value="RF">RF</option></select></label>',
      '      <label class="scada-p4-field"><span>设备类型（逗号分隔）</span><input type="text" class="scada-p4-input" id="sc-sf-types" value="ah,ahu,mau"' + disAttr + '></label>',
      '      <label class="scada-p4-field"><span>动作</span><select class="scada-p4-select" id="sc-sf-action"' + disAttr + '><option value="start">启动 (start)</option><option value="stop">停止 (stop)</option></select></label>',
      '      <label class="scada-p4-field"><span>执行时间 (HH:MM)</span><input type="text" class="scada-p4-input scada-num" id="sc-sf-time" value="08:00" placeholder="08:00"' + disAttr + '></label>',
      '      <label class="scada-p4-field"><span>错峰间隔 (秒)</span><input type="number" class="scada-p4-input scada-num" id="sc-sf-stagger" min="0" max="300" value="8"' + disAttr + '></label>',
      '      <label class="scada-p4-field"><span>星期（1=周一…7=周日）</span><input type="text" class="scada-p4-input scada-num" id="sc-sf-weekdays" value="1,2,3,4,5" placeholder="1,2,3,4,5"' + disAttr + '></label>',
      '    </div>',
      '    <div class="scada-p4-actions" style="margin-top:10px">',
      '      <div id="sc-sf-msg" class="scada-p4-hint"></div>',
      '      <button type="button" class="scada-tool-btn primary" id="sc-sf-submit"' + disAttr + '>创建错峰排程</button>',
      '    </div>',
      '  </div>',
      '</div>'
    ].join("\n");

    var modal = showModal("按栋 / 按楼层错峰定时排程", html, "wide");
    if (!modal) return;

    var tbody = modal.querySelector("#sc-sched-tbody");
    var runBox = modal.querySelector("#sc-sched-run-result");
    var msgEl = modal.querySelector("#sc-sf-msg");
    var submitBtn = modal.querySelector("#sc-sf-submit");
    var itemsMap = {};

    function renderRunResult(res) {
      if (!runBox || !res) return;
      runBox.hidden = false;
      var details = Array.isArray(res.details) ? res.details : [];
      var failed = Number(res.failed || 0);
      var alertCls = failed > 0 ? "warn" : "ok";
      var rowsHtml = details.map(function (d) {
        var st = String(d.status || "FAILED");
        var stColor = st === "SUCCESS" ? "var(--sc-green)" : "var(--sc-red)";
        return (
          "<tr>" +
          "<td>" + esc(d.device_name || ("#" + d.device_id)) + "</td>" +
          '<td><code class="scada-p4-code">' + esc(d.semantic_role || "-") + "</code></td>" +
          '<td style="color:' + stColor + ';font-weight:700">' + esc(st) + "</td>" +
          '<td class="scada-num">' + esc(d.cmd_uuid || "-") + "</td>" +
          "<td>" + esc(d.error || "回读确认正常") + "</td>" +
          "</tr>"
        );
      }).join("");

      runBox.innerHTML = [
        '<div class="scada-fp-alert ' + alertCls + '" style="margin-bottom:8px">',
        '  <strong>试跑回读：' + esc(res.name || "") + '</strong> · ' + esc(res.summary || "") +
        '（执行时间 ' + esc(res.run_at || "-") + '，成功 ' + esc(res.succeeded || 0) + ' / ' + esc(res.total || 0) + ' 台）',
        '</div>',
        details.length > 0
          ? '<div class="scada-p4-table-wrap" style="max-height:170px"><table class="scada-alarm-table scada-p4-table">' +
            '<thead><tr><th>设备名称</th><th>控制角色</th><th style="width:86px">状态</th><th style="width:150px">指令 UUID</th><th>回读说明</th></tr></thead>' +
            '<tbody>' + rowsHtml + '</tbody></table></div>'
          : '<div class="scada-p4-hint">本次排程未匹配到可控设备，无下发记录。</div>'
      ].join("");
    }

    async function loadSchedules() {
      if (!tbody) return;
      tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--sc-text-dim);padding:16px">加载错峰排程中...</td></tr>';
      try {
        var data = await req("/api/scada/schedules");
        var list = (data && Array.isArray(data.items)) ? data.items : [];
        itemsMap = {};
        if (!list.length) {
          tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--sc-text-dim);padding:18px">暂无错峰排程，请在下方表单新建。</td></tr>';
          return;
        }
        tbody.innerHTML = list.map(function (it) {
          itemsMap[String(it.id)] = it;
          var enabled = Number(it.is_enabled) === 1;
          var isStart = String(it.action || "start").toLowerCase() === "start";
          var targetTxt = esc(it.building_code) + "栋 / " + esc(it.floor_no || "整栋") + " · " + esc(it.equipment_types || "-");
          var actionBadge = isStart
            ? '<span class="scada-p4-badge ok">启动</span>'
            : '<span class="scada-p4-badge warn">停止</span>';
          var statusBadge = enabled
            ? '<span class="scada-p4-badge ok">启用</span>'
            : '<span class="scada-p4-badge dim">停用</span>';
          var lastTxt = it.last_result
            ? '<div style="font-size:11.5px">' + esc(it.last_result) + '</div><div class="scada-num" style="font-size:10.5px;color:var(--sc-text-dim)">' + esc(it.last_run_at || "") + "</div>"
            : '<span style="color:var(--sc-text-dim)">尚未执行</span>';
          var opTitle = canEdit ? "" : ' title="需要 Level 2 及以上权限"';
          return (
            "<tr>" +
            "<td><strong>" + esc(it.name) + "</strong></td>" +
            "<td>" + targetTxt + "</td>" +
            "<td>" + actionBadge + "</td>" +
            '<td class="scada-num">' + esc(it.time_hhmm) + '<div style="font-size:10.5px;color:var(--sc-text-dim)">周 ' + esc(it.weekdays) + "</div></td>" +
            '<td class="scada-num">' + esc(it.stagger_sec) + " 秒</td>" +
            "<td>" + statusBadge + "</td>" +
            "<td>" + lastTxt + "</td>" +
            '<td><div class="scada-p4-op-row">' +
            '  <button type="button" class="scada-tool-btn scada-p4-btn-xs" data-sched-run="' + esc(it.id) + '"' + disAttr + opTitle + ">立即试跑</button>" +
            '  <button type="button" class="scada-tool-btn scada-p4-btn-xs" data-sched-toggle="' + esc(it.id) + '"' + disAttr + opTitle + ">" + (enabled ? "停用" : "启用") + "</button>" +
            '  <button type="button" class="scada-tool-btn danger scada-p4-btn-xs" data-sched-del="' + esc(it.id) + '"' + disAttr + opTitle + ">删除</button>" +
            "</div></td>" +
            "</tr>"
          );
        }).join("");
      } catch (err) {
        tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--sc-red);padding:16px">加载失败：' + esc(err.message) + "</td></tr>";
      }
    }

    modal.querySelector("#sc-sched-refresh").addEventListener("click", loadSchedules);

    if (tbody) {
      tbody.addEventListener("click", async function (ev) {
        var runBtn = ev.target.closest("[data-sched-run]");
        if (runBtn) {
          if (!canEdit) return;
          var rid = runBtn.getAttribute("data-sched-run");
          runBtn.disabled = true;
          runBtn.textContent = "试跑中...";
          try {
            var res = await req("/api/scada/schedules/" + encodeURIComponent(rid) + "/run-now", {
              method: "POST",
              body: {}
            });
            renderRunResult(res);
            showToast("排程试跑完成：" + (res && res.summary ? res.summary : "OK"), false);
            await loadSchedules();
          } catch (err) {
            showToast("排程试跑失败：" + err.message, true);
            runBtn.disabled = false;
            runBtn.textContent = "立即试跑";
          }
          return;
        }

        var toggleBtn = ev.target.closest("[data-sched-toggle]");
        if (toggleBtn) {
          if (!canEdit) return;
          var tid = toggleBtn.getAttribute("data-sched-toggle");
          var item = itemsMap[tid];
          if (!item) return;
          toggleBtn.disabled = true;
          try {
            var nextEn = Number(item.is_enabled) === 1 ? 0 : 1;
            await req("/api/scada/schedules/" + encodeURIComponent(tid), {
              method: "PUT",
              body: { is_enabled: nextEn }
            });
            showToast("排程已" + (nextEn ? "启用" : "停用"), false);
            await loadSchedules();
          } catch (err) {
            showToast("更新排程状态失败：" + err.message, true);
            toggleBtn.disabled = false;
          }
          return;
        }

        var delBtn = ev.target.closest("[data-sched-del]");
        if (delBtn) {
          if (!canEdit) return;
          var did = delBtn.getAttribute("data-sched-del");
          delBtn.disabled = true;
          try {
            await req("/api/scada/schedules/" + encodeURIComponent(did), { method: "DELETE" });
            showToast("排程已删除", false);
            await loadSchedules();
          } catch (err) {
            showToast("删除排程失败：" + err.message, true);
            delBtn.disabled = false;
          }
        }
      });
    }

    if (submitBtn) {
      submitBtn.addEventListener("click", async function () {
        if (!canEdit) return;
        if (msgEl) {
          msgEl.textContent = "";
          msgEl.style.color = "";
        }
        var nameVal = modal.querySelector("#sc-sf-name").value.trim();
        var bldgVal = modal.querySelector("#sc-sf-bldg").value;
        var floorVal = modal.querySelector("#sc-sf-floor").value;
        var typesVal = modal.querySelector("#sc-sf-types").value.trim();
        var actionVal = modal.querySelector("#sc-sf-action").value;
        var timeVal = modal.querySelector("#sc-sf-time").value.trim();
        var staggerVal = parseInt(modal.querySelector("#sc-sf-stagger").value, 10);
        var weekdaysVal = modal.querySelector("#sc-sf-weekdays").value.trim();

        if (!nameVal) {
          if (msgEl) {
            msgEl.textContent = "请输入排程名称";
            msgEl.style.color = "var(--sc-red)";
          }
          return;
        }
        submitBtn.disabled = true;
        try {
          await req("/api/scada/schedules", {
            method: "POST",
            body: {
              name: nameVal,
              building_code: bldgVal,
              floor_no: floorVal,
              equipment_types: typesVal || "ah,ahu,mau",
              action: actionVal,
              time_hhmm: timeVal || "08:00",
              weekdays: weekdaysVal || "1,2,3,4,5",
              stagger_sec: isNaN(staggerVal) ? 8 : staggerVal,
              is_enabled: 1
            }
          });
          modal.querySelector("#sc-sf-name").value = "";
          showToast("错峰排程创建成功：" + nameVal, false);
          await loadSchedules();
        } catch (err) {
          if (msgEl) {
            msgEl.textContent = "创建失败：" + err.message;
            msgEl.style.color = "var(--sc-red)";
          }
          showToast("创建排程失败：" + err.message, true);
        } finally {
          submitBtn.disabled = !canEdit;
        }
      });
    }

    loadSchedules();
  }

  /* ---------------- Data Loaders & Real-time WebSocket / Polling ---------------- */
  async function loadSessionInfo() {
    try {
      var data = await req("/api/session");
      S.user = {
        username: (data && data.username) || "admin",
        level: data && data.level != null ? Number(data.level) : 0
      };
      updateUserBadge();
    } catch (e) {
      /* ignore */
    }
  }

  async function loadTree() {
    try {
      var data = await req("/api/scada/tree");
      S.tree = data;
      S.defaultDeviceId = data && data.default_device_id ? Number(data.default_device_id) : null;
      renderTopTabs();
      renderTree();
    } catch (e) {
      showToast("加载空间树失败：" + e.message, true);
    }
  }

  async function loadAlarms() {
    try {
      var data = await req("/api/scada/alarms?limit=80");
      S.alarms = (data && data.items) || [];
      S.unackCount = (data && data.unack_count) || 0;
      renderAlarmTicker();
    } catch (e) {
      /* ignore */
    }
  }

  /* ---------------- 4-Level View Engine (L0 Site / L1 Floor / L2 Plant / L3 Device) ---------------- */
  function hideQuickBar() {
    if (!S.rootEl) return;
    var qbar = S.rootEl.querySelector("#sc-quick-bar");
    if (qbar) {
      qbar.hidden = true;
      qbar.innerHTML = "";
    }
  }

  function appendMapCacheBust(url) {
    if (!url) return "";
    var sep = url.indexOf("?") >= 0 ? "&" : "?";
    return url + sep + "v=" + Date.now();
  }

  function isChillerPlantEligibleFloor(floorData) {
    if (!floorData) return false;
    var fn = String(floorData.floor_no || "").toUpperCase().trim();
    if (fn === "B1" || fn === "RF") return true;
    var devs = Array.isArray(floorData.devices) ? floorData.devices : [];
    for (var i = 0; i < devs.length; i++) {
      var eq = String((devs[i] && devs[i].equipment_type) || "").toLowerCase();
      if (eq === "chiller" || eq === "pump_station" || eq === "cooling_tower") return true;
    }
    return false;
  }

  function isChillerPlantDevice(dev) {
    if (!dev) return false;
    var eq = String(dev.equipment_type || "").toLowerCase();
    return eq === "chiller" || eq === "pump_station" || eq === "cooling_tower";
  }

  function isAirStationEligibleFloor(floorData) {
    if (!floorData) return false;
    var fn = String(floorData.floor_no || "").toUpperCase().trim();
    if (fn === "1F") return true;
    var devs = Array.isArray(floorData.devices) ? floorData.devices : [];
    for (var i = 0; i < devs.length; i++) {
      var eq = String((devs[i] && devs[i].equipment_type) || "").toLowerCase();
      if (eq === "air_compressor" || eq === "gas_station") return true;
    }
    return false;
  }

  function isAirStationDevice(dev) {
    if (!dev) return false;
    var eq = String(dev.equipment_type || "").toLowerCase();
    return eq === "air_compressor" || eq === "gas_station";
  }

  function getDefaultFloorForBuilding(code) {
    var b = findBuilding(code);
    if (b && b.floors && b.floors.length) {
      var withDev = b.floors.find(function (f) { return f.devices && f.devices.length > 0; });
      return withDev ? withDev.floor_no : b.floors[0].floor_no;
    }
    return "1F";
  }

  function renderViewBar() {
    if (!S.rootEl) return;
    var crumbEl = S.rootEl.querySelector("#sc-breadcrumb");
    var actEl = S.rootEl.querySelector("#sc-view-actions");
    if (!crumbEl || !actEl) return;

    var curB = findBuilding(S.activeBuildingCode);
    var bName = (curB && curB.name) || (S.activeBuildingCode ? (S.activeBuildingCode + "栋") : "A栋");
    var fLabel = FLOOR_LABELS[S.activeFloorNo] || S.activeFloorNo || "1F";
    var crumbs = [];

    if (S.viewMode === "site") {
      crumbs.push('<span class="scada-crumb-cur">园区总览</span>');
    } else if (S.viewMode === "floor") {
      crumbs.push('<button type="button" class="scada-crumb-btn" data-crumb="site">园区总览</button>');
      crumbs.push('<span class="scada-crumb-sep">&gt;</span>');
      crumbs.push('<button type="button" class="scada-crumb-btn" data-crumb="building">' + esc(bName) + "</button>");
      crumbs.push('<span class="scada-crumb-sep">&gt;</span>');
      crumbs.push('<span class="scada-crumb-cur">' + esc(fLabel) + "</span>");
    } else if (S.viewMode === "chiller_plant") {
      crumbs.push('<button type="button" class="scada-crumb-btn" data-crumb="site">园区总览</button>');
      crumbs.push('<span class="scada-crumb-sep">&gt;</span>');
      crumbs.push('<button type="button" class="scada-crumb-btn" data-crumb="building">' + esc(bName) + "</button>");
      crumbs.push('<span class="scada-crumb-sep">&gt;</span>');
      crumbs.push('<span class="scada-crumb-cur">冷站群控总图 (L2)</span>');
    } else if (S.viewMode === "air_station") {
      crumbs.push('<button type="button" class="scada-crumb-btn" data-crumb="site">园区总览</button>');
      crumbs.push('<span class="scada-crumb-sep">&gt;</span>');
      crumbs.push('<button type="button" class="scada-crumb-btn" data-crumb="building">' + esc(bName) + "</button>");
      crumbs.push('<span class="scada-crumb-sep">&gt;</span>');
      crumbs.push('<span class="scada-crumb-cur">空压与气体站总图 (L2)</span>');
    } else {
      var devName = (S.deviceData && S.deviceData.device && S.deviceData.device.name) || ("设备 #" + (S.activeDeviceId || ""));
      crumbs.push('<button type="button" class="scada-crumb-btn" data-crumb="site">园区总览</button>');
      crumbs.push('<span class="scada-crumb-sep">&gt;</span>');
      crumbs.push('<button type="button" class="scada-crumb-btn" data-crumb="building">' + esc(bName) + "</button>");
      crumbs.push('<span class="scada-crumb-sep">&gt;</span>');
      crumbs.push('<button type="button" class="scada-crumb-btn" data-crumb="floor">' + esc(fLabel) + "</button>");
      crumbs.push('<span class="scada-crumb-sep">&gt;</span>');
      crumbs.push('<span class="scada-crumb-cur">' + esc(devName) + "</span>");
    }
    crumbEl.innerHTML = crumbs.join("");

    var canEdit = Number(S.user.level) >= 3;
    var disabledAttr = canEdit ? "" : ' disabled title="需 L3 工艺工程师及以上权限"';
    var acts = [];

    if (S.viewMode === "site" || S.viewMode === "floor") {
      var hasCustomMap = S.viewMode === "site"
        ? Boolean(S.overviewData && S.overviewData.site_map_url)
        : Boolean(S.floorData && S.floorData.map_url);

      if (S.editMode) {
        acts.push('<button type="button" class="scada-action-btn primary" data-va="save-layout">保存布局</button>');
        acts.push('<button type="button" class="scada-action-btn" data-va="cancel-edit">取消</button>');
      } else {
        acts.push('<button type="button" class="scada-action-btn" data-va="upload-map"' + disabledAttr + ">替换底图</button>");
        if (hasCustomMap) {
          acts.push('<button type="button" class="scada-action-btn danger" data-va="reset-map"' + disabledAttr + ">恢复默认底图</button>");
        }
        acts.push('<button type="button" class="scada-action-btn" data-va="enter-edit"' + disabledAttr + ">编辑布局</button>");
      }

      if (S.viewMode === "floor" && isChillerPlantEligibleFloor(S.floorData)) {
        acts.push('<button type="button" class="scada-action-btn accent" data-va="open-chiller-plant">冷站群控总图 (L2)</button>');
      }
      if (S.viewMode === "floor" && isAirStationEligibleFloor(S.floorData)) {
        acts.push('<button type="button" class="scada-action-btn accent" data-va="open-air-station">空压与气体站总图 (L2)</button>');
      }
    } else if (S.viewMode === "device") {
      if (S.deviceData && isChillerPlantDevice(S.deviceData.device)) {
        acts.push('<button type="button" class="scada-action-btn accent" data-va="open-chiller-plant">冷站群控总图 (L2)</button>');
      }
      if (S.deviceData && isAirStationDevice(S.deviceData.device)) {
        acts.push('<button type="button" class="scada-action-btn accent" data-va="open-air-station">空压与气体站总图 (L2)</button>');
      }
    } else if (S.viewMode === "chiller_plant" || S.viewMode === "air_station") {
      acts.push('<button type="button" class="scada-action-btn" data-va="back-floor">返回楼层平面图 (L1)</button>');
    }

    actEl.innerHTML = acts.join("");
  }

  function renderCurrentMapCanvas() {
    if (!S.rootEl) return;
    var host = S.rootEl.querySelector("#sc-canvas-host");
    if (!host || !window.QecsScadaMaps) return;

    if (S.viewMode === "site" && S.overviewData) {
      window.QecsScadaMaps.renderSiteOverview(host, S.overviewData, {
        editMode: S.editMode,
        onSelectBuilding: function (code) {
          if (!code) return;
          openFloorView(code, getDefaultFloorForBuilding(code), false);
        },
        onDragBuilding: function (code, nx, ny) {
          if (!code) return;
          S.pendingNodeCoords[code] = { pos_x: nx, pos_y: ny };
          var bList = (S.overviewData && S.overviewData.buildings) || [];
          for (var i = 0; i < bList.length; i++) {
            if (bList[i].code === code) {
              bList[i].pos_x = nx;
              bList[i].pos_y = ny;
              break;
            }
          }
        }
      });
    } else if (S.viewMode === "floor" && S.floorData) {
      window.QecsScadaMaps.renderFloorMap(host, S.floorData, {
        editMode: S.editMode,
        onSelectDevice: function (devId) {
          if (devId) selectDevice(devId);
        },
        onDragDevice: function (devId, nx, ny) {
          if (devId == null) return;
          S.pendingDeviceCoords[String(devId)] = { pos_x: nx, pos_y: ny };
          var dList = (S.floorData && S.floorData.devices) || [];
          for (var i = 0; i < dList.length; i++) {
            if (Number(dList[i].id) === Number(devId)) {
              dList[i].pos_x = nx;
              dList[i].pos_y = ny;
              break;
            }
          }
        },
        onOpenChillerPlant: function (bCode) {
          openChillerPlantView(bCode || S.activeBuildingCode, false);
        },
        onOpenAirStation: function (bCode) {
          openAirStationView(bCode || S.activeBuildingCode, false);
        }
      });
    }
  }

  async function openSiteOverview(silent, cacheBustMap) {
    if (!S.mounted) return;
    if (silent && S.editMode) return;
    if (!silent) {
      closeDrawer();
      S.editMode = false;
      S.pendingNodeCoords = {};
      S.pendingDeviceCoords = {};
      S.viewMode = "site";
      hideQuickBar();
    }
    try {
      var data = await req("/api/scada/overview");
      if (!S.mounted || S.viewMode !== "site") return;
      if (silent && S.editMode) return;
      if (cacheBustMap && data && data.site_map_url) {
        data.site_map_url = appendMapCacheBust(data.site_map_url);
      }
      S.overviewData = data;
      renderTopTabs();
      renderTree();
      renderViewBar();
      renderCurrentMapCanvas();
    } catch (e) {
      if (!silent) showToast("加载园区总览失败：" + e.message, true);
    }
  }

  async function openFloorView(buildingCode, floorNo, silent, cacheBustMap) {
    if (!S.mounted) return;
    if (silent && S.editMode) return;
    var b = findBuilding(buildingCode || S.activeBuildingCode);
    var fl = findFloor(b, floorNo || S.activeFloorNo);
    if (!b || !fl) {
      if (!silent) {
        S.viewMode = "floor";
        S.activeBuildingCode = buildingCode || S.activeBuildingCode;
        S.activeFloorNo = floorNo || S.activeFloorNo;
        renderTopTabs();
        renderTree();
        renderViewBar();
        renderEmptyFloor((b && b.name) || ((buildingCode || "A") + "栋"), FLOOR_LABELS[floorNo] || floorNo || "");
      }
      return;
    }

    if (!silent) {
      closeDrawer();
      S.editMode = false;
      S.pendingNodeCoords = {};
      S.pendingDeviceCoords = {};
      S.viewMode = "floor";
      hideQuickBar();
    }
    S.activeBuildingCode = b.code;
    S.activeFloorNo = fl.floor_no;
    S.activeFloorNodeId = fl.id;

    try {
      var data = await req("/api/scada/floor/" + fl.id);
      if (!S.mounted || S.viewMode !== "floor" || Number(S.activeFloorNodeId) !== Number(fl.id)) return;
      if (silent && S.editMode) return;
      if (cacheBustMap && data && data.map_url) {
        data.map_url = appendMapCacheBust(data.map_url);
      }
      S.floorData = data;
      renderTopTabs();
      renderTree();
      renderViewBar();
      renderCurrentMapCanvas();
    } catch (e) {
      if (!silent) showToast("加载楼层平面图失败：" + e.message, true);
    }
  }

  async function openChillerPlantView(buildingCode, silent) {
    if (!S.mounted) return;
    var bCode = String(buildingCode || S.activeBuildingCode || "A").toUpperCase();
    if (!silent) {
      closeDrawer();
      S.editMode = false;
      S.pendingNodeCoords = {};
      S.pendingDeviceCoords = {};
      S.viewMode = "chiller_plant";
      S.activeBuildingCode = bCode;
      hideQuickBar();
    }
    try {
      var data = await req("/api/scada/system/chiller-plant?building_code=" + encodeURIComponent(bCode));
      if (!S.mounted || S.viewMode !== "chiller_plant") return;
      S.chillerPlantData = data;
      renderTopTabs();
      renderTree();
      renderViewBar();
      var host = S.rootEl && S.rootEl.querySelector("#sc-canvas-host");
      if (host && window.QecsHvacTemplates) {
        if (silent && host._qecsHvacMode === "chiller_plant") {
          window.QecsHvacTemplates.updateChillerPlant(host, data);
        } else {
          window.QecsHvacTemplates.renderChillerPlant(host, data, {
            onSelectDevice: function (devId) {
              if (devId) selectDevice(devId);
            }
          });
        }
      }
    } catch (e) {
      if (!silent) showToast("加载冷站群控总图失败：" + e.message, true);
    }
  }

  async function openAirStationView(buildingCode, silent) {
    if (!S.mounted) return;
    var bCode = String(buildingCode || S.activeBuildingCode || "A").toUpperCase();
    if (!silent) {
      closeDrawer();
      S.editMode = false;
      S.pendingNodeCoords = {};
      S.pendingDeviceCoords = {};
      S.viewMode = "air_station";
      S.activeBuildingCode = bCode;
      hideQuickBar();
    }
    try {
      var data = await req("/api/scada/system/air-station?building_code=" + encodeURIComponent(bCode));
      if (!S.mounted || S.viewMode !== "air_station") return;
      S.airStationData = data;
      renderTopTabs();
      renderTree();
      renderViewBar();
      var host = S.rootEl && S.rootEl.querySelector("#sc-canvas-host");
      if (host && window.QecsPowerWaterTemplates) {
        if (silent && host._qecsPwMode === "air_station") {
          window.QecsPowerWaterTemplates.updateAirStation(host, data);
        } else {
          window.QecsPowerWaterTemplates.renderAirStation(host, data, {
            onSelectDevice: function (devId) {
              if (devId) selectDevice(devId);
            }
          });
        }
      }
    } catch (e) {
      if (!silent) showToast("加载空压与气体站总图失败：" + e.message, true);
    }
  }

  function currentMapNodeId() {
    if (S.viewMode === "site") {
      return S.overviewData && S.overviewData.site_node_id ? Number(S.overviewData.site_node_id) : null;
    }
    if (S.viewMode === "floor") {
      return (S.floorData && S.floorData.floor_node_id)
        ? Number(S.floorData.floor_node_id)
        : (S.activeFloorNodeId ? Number(S.activeFloorNodeId) : null);
    }
    return null;
  }

  async function handleMapFileSelected(file) {
    if (!file) return;
    if (Number(S.user.level) < 3) {
      showToast("需 L3 工艺工程师及以上权限方可替换底图", true);
      return;
    }
    var nodeId = currentMapNodeId();
    if (!nodeId) {
      showToast("未找到当前地图对应的节点 ID", true);
      return;
    }
    var reader = new FileReader();
    reader.onload = async function () {
      try {
        var res = String(reader.result || "");
        var commaIdx = res.indexOf(",");
        var b64 = commaIdx >= 0 ? res.slice(commaIdx + 1) : res;
        await req("/api/scada/maps/" + nodeId, {
          method: "POST",
          body: { filename: file.name, content_base64: b64 }
        });
        showToast("底图已热替换成功");
        if (S.viewMode === "site") {
          await openSiteOverview(false, true);
        } else if (S.viewMode === "floor") {
          await openFloorView(S.activeBuildingCode, S.activeFloorNo, false, true);
        }
      } catch (e) {
        showToast("上传底图失败：" + e.message, true);
      }
    };
    reader.onerror = function () {
      showToast("读取本地图片文件失败", true);
    };
    reader.readAsDataURL(file);
  }

  async function handleResetMap() {
    if (Number(S.user.level) < 3) {
      showToast("需 L3 工艺工程师及以上权限方可恢复底图", true);
      return;
    }
    var nodeId = currentMapNodeId();
    if (!nodeId) return;
    try {
      await req("/api/scada/maps/" + nodeId, { method: "DELETE" });
      showToast("已恢复默认内置矢量底图");
      if (S.viewMode === "site") {
        await openSiteOverview(false, false);
      } else if (S.viewMode === "floor") {
        await openFloorView(S.activeBuildingCode, S.activeFloorNo, false, false);
      }
    } catch (e) {
      showToast("恢复默认底图失败：" + e.message, true);
    }
  }

  async function handleSaveLayout() {
    if (Number(S.user.level) < 3) {
      showToast("需 L3 工艺工程师及以上权限方可保存布局", true);
      return;
    }
    try {
      if (S.viewMode === "site") {
        var codes = Object.keys(S.pendingNodeCoords);
        if (codes.length > 0) {
          var nodeItems = codes.map(function (c) {
            return {
              code: c,
              pos_x: S.pendingNodeCoords[c].pos_x,
              pos_y: S.pendingNodeCoords[c].pos_y
            };
          });
          await req("/api/scada/layout/nodes", {
            method: "PUT",
            body: { items: nodeItems }
          });
          showToast("园区建筑布局已保存");
        } else {
          showToast("未检测到位置变更，已退出编辑");
        }
        S.editMode = false;
        S.pendingNodeCoords = {};
        await openSiteOverview(false, false);
      } else if (S.viewMode === "floor") {
        var devIds = Object.keys(S.pendingDeviceCoords);
        if (devIds.length > 0) {
          var devItems = devIds.map(function (idStr) {
            return {
              device_id: Number(idStr),
              pos_x: S.pendingDeviceCoords[idStr].pos_x,
              pos_y: S.pendingDeviceCoords[idStr].pos_y
            };
          });
          await req("/api/scada/layout/devices", {
            method: "PUT",
            body: { items: devItems }
          });
          showToast("楼层设备布局已保存");
        } else {
          showToast("未检测到位置变更，已退出编辑");
        }
        S.editMode = false;
        S.pendingDeviceCoords = {};
        await openFloorView(S.activeBuildingCode, S.activeFloorNo, false, false);
      }
    } catch (e) {
      showToast("保存布局失败：" + e.message, true);
    }
  }

  function handleCancelEdit() {
    S.editMode = false;
    S.pendingNodeCoords = {};
    S.pendingDeviceCoords = {};
    if (S.viewMode === "site") {
      openSiteOverview(false, false);
    } else if (S.viewMode === "floor") {
      openFloorView(S.activeBuildingCode, S.activeFloorNo, false, false);
    }
  }

  function stopViewRefreshTimer() {
    if (S.viewRefreshTimer) {
      clearInterval(S.viewRefreshTimer);
      S.viewRefreshTimer = null;
    }
  }

  function startViewRefreshTimer() {
    stopViewRefreshTimer();
    S.viewRefreshTimer = setInterval(function () {
      if (!S.mounted || S.editMode || S.modalKind) return;
      if (S.viewMode === "site") {
        openSiteOverview(true, false);
      } else if (S.viewMode === "floor") {
        openFloorView(S.activeBuildingCode, S.activeFloorNo, true, false);
      } else if (S.viewMode === "chiller_plant") {
        openChillerPlantView(S.activeBuildingCode, true);
      } else if (S.viewMode === "air_station") {
        openAirStationView(S.activeBuildingCode, true);
      }
    }, 4000);
  }

  async function loadDeviceDetail(deviceId, incremental) {
    if (!deviceId) return;
    try {
      var data = await req("/api/scada/device/" + deviceId);
      if (!S.mounted || S.viewMode !== "device") return;
      S.deviceData = data;
      S.activeDeviceId = Number(deviceId);
      S.lastDeviceId = Number(deviceId);
      if (data && data.device) {
        if (data.device.building_code) S.activeBuildingCode = data.device.building_code;
        if (data.device.floor_no) S.activeFloorNo = data.device.floor_no;
        if (data.device.floor_node_id) S.activeFloorNodeId = Number(data.device.floor_node_id);
      }
      renderTopTabs();
      renderTree();
      renderViewBar();
      renderDeviceCanvas(data, incremental);
    } catch (e) {
      showToast("加载设备数据失败：" + e.message, true);
    }
  }

  function selectDevice(deviceId) {
    if (!deviceId) return;
    closeDrawer();
    S.editMode = false;
    S.pendingNodeCoords = {};
    S.pendingDeviceCoords = {};
    S.viewMode = "device";
    S.activeDeviceId = Number(deviceId);
    S.lastDeviceId = Number(deviceId);
    loadDeviceDetail(S.activeDeviceId, false);
    if (S.ws && S.ws.readyState === 1) {
      try {
        S.ws.send(JSON.stringify({ device_id: S.activeDeviceId }));
      } catch (e) {
        /* ignore */
      }
    } else if (S.transportMode === "sse" && S.mounted) {
      connectSse();
    }
  }

  function selectFloor(buildingCode, floorNo) {
    openFloorView(buildingCode, floorNo, false, false);
  }

  function stopPolling() {
    if (S.pollTimer) {
      clearInterval(S.pollTimer);
      S.pollTimer = null;
    }
  }

  function startPollingFallback() {
    if (S.pollTimer || !S.mounted) return;
    updateWsBadge("poll");
    S.pollTimer = setInterval(function () {
      if (!S.mounted) return;
      if (S.viewMode === "device" && S.activeDeviceId) loadDeviceDetail(S.activeDeviceId, true);
      loadAlarms();
    }, 3000);
  }

  function handleTelemetryFrame(frame) {
    if (!S.mounted || !frame || frame.type !== "telemetry") return;
    if (frame.alarms) {
      S.alarms = frame.alarms;
      S.unackCount = frame.unack_count || 0;
      renderAlarmTicker();
    }
    if (S.viewMode === "device" && S.activeDeviceId && Number(frame.device_id) === Number(S.activeDeviceId) && S.deviceData) {
      S.deviceData.points = frame.points || S.deviceData.points;
      renderDeviceCanvas(S.deviceData, true);
    }
  }

  function closeWsOnly() {
    if (S.wsReconnectTimer) {
      clearTimeout(S.wsReconnectTimer);
      S.wsReconnectTimer = null;
    }
    if (S.ws) {
      try {
        S.ws.onopen = null;
        S.ws.onmessage = null;
        S.ws.onerror = null;
        S.ws.onclose = null;
        S.ws.close();
      } catch (e) {
        /* ignore */
      }
      S.ws = null;
    }
  }

  function closeSseOnly() {
    if (S.sseReconnectTimer) {
      clearTimeout(S.sseReconnectTimer);
      S.sseReconnectTimer = null;
    }
    if (S.sse) {
      try {
        S.sse.onopen = null;
        S.sse.onmessage = null;
        S.sse.onerror = null;
        S.sse.close();
      } catch (e) {
        /* ignore */
      }
      S.sse = null;
    }
  }

  function connectSse() {
    closeWsOnly();
    closeSseOnly();
    if (!S.mounted) return;
    if (typeof EventSource === "undefined") {
      S.transportMode = "poll";
      startPollingFallback();
      return;
    }
    S.transportMode = "sse";
    var qs = S.activeDeviceId ? "?device_id=" + encodeURIComponent(S.activeDeviceId) : "";
    var url = "/api/scada/stream" + qs;
    try {
      var es = new EventSource(url);
      S.sse = es;
      es.onopen = function () {
        if (!S.mounted || S.sse !== es) return;
        S.sseRetryDelay = 3000;
        stopPolling();
        updateWsBadge("live", "实时推送");
      };
      es.onmessage = function (ev) {
        if (!S.mounted || S.sse !== es) return;
        stopPolling();
        if (S.wsState !== "live") updateWsBadge("live", "实时推送");
        try {
          handleTelemetryFrame(JSON.parse(ev.data));
        } catch (e) {
          /* ignore */
        }
      };
      es.onerror = function () {
        if (!S.mounted || S.sse !== es) return;
        closeSseOnly();
        S.transportMode = "poll";
        startPollingFallback();
        S.sseReconnectTimer = setTimeout(function () {
          S.sseRetryDelay = Math.min(12000, S.sseRetryDelay + 2000);
          connectSse();
        }, S.sseRetryDelay);
      };
    } catch (e) {
      S.transportMode = "poll";
      startPollingFallback();
    }
  }

  function connectWs() {
    closeWsOnly();
    closeSseOnly();
    if (!S.mounted) return;
    if (typeof WebSocket === "undefined") {
      connectSse();
      return;
    }
    S.transportMode = "ws";
    S.wsEverOpened = false;
    var proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    var qs = S.activeDeviceId ? "?device_id=" + encodeURIComponent(S.activeDeviceId) : "";
    var url = proto + "//" + window.location.host + "/api/ws/telemetry" + qs;
    try {
      var ws = new WebSocket(url);
      S.ws = ws;
      ws.onopen = function () {
        if (!S.mounted || S.ws !== ws) return;
        S.wsEverOpened = true;
        S.wsRetryDelay = 3000;
        stopPolling();
        updateWsBadge("live", "实时推送");
        if (S.activeDeviceId) {
          try { ws.send(JSON.stringify({ device_id: S.activeDeviceId })); } catch (e) { /* ignore */ }
        }
      };
      ws.onmessage = function (ev) {
        if (!S.mounted || S.ws !== ws) return;
        try {
          handleTelemetryFrame(JSON.parse(ev.data));
        } catch (e) {
          /* ignore */
        }
      };
      ws.onerror = function () {
        /* handled in onclose */
      };
      ws.onclose = function () {
        if (!S.mounted || S.ws !== ws) return;
        if (!S.wsEverOpened) {
          /* WS 建连被拒（例如未安装 websockets 库），无缝切到 SSE 实时流 */
          connectSse();
          return;
        }
        S.transportMode = "poll";
        startPollingFallback();
        S.wsReconnectTimer = setTimeout(function () {
          S.wsRetryDelay = Math.min(10000, S.wsRetryDelay + 2000);
          connectWs();
        }, S.wsRetryDelay);
      };
    } catch (e) {
      connectSse();
    }
  }

  function bindEvents() {
    var root = S.rootEl;
    if (!root) return;

    var siteTabBtn = root.querySelector("#sc-site-tab");
    if (siteTabBtn) {
      siteTabBtn.addEventListener("click", function () {
        openSiteOverview(false, false);
      });
    }

    root.querySelector("#sc-building-tabs").addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-bcode]");
      if (!btn) return;
      var code = btn.getAttribute("data-bcode");
      selectFloor(code, getDefaultFloorForBuilding(code));
    });

    root.querySelector("#sc-floor-tabs").addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-fno]");
      if (!btn) return;
      selectFloor(S.activeBuildingCode, btn.getAttribute("data-fno"));
    });

    root.querySelector("#sc-breadcrumb").addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-crumb]");
      if (!btn) return;
      var crumb = btn.getAttribute("data-crumb");
      if (crumb === "site") {
        openSiteOverview(false, false);
      } else if (crumb === "building") {
        openFloorView(S.activeBuildingCode, getDefaultFloorForBuilding(S.activeBuildingCode), false, false);
      } else if (crumb === "floor") {
        openFloorView(S.activeBuildingCode, S.activeFloorNo, false, false);
      }
    });

    root.querySelector("#sc-view-actions").addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-va]");
      if (!btn || btn.disabled) return;
      var act = btn.getAttribute("data-va");
      if (act === "upload-map") {
        if (Number(S.user.level) < 3) {
          showToast("需 L3 工艺工程师及以上权限方可替换底图", true);
          return;
        }
        var fileInput = root.querySelector("#sc-map-file-input");
        if (fileInput) {
          fileInput.value = "";
          fileInput.click();
        }
      } else if (act === "reset-map") {
        handleResetMap();
      } else if (act === "enter-edit") {
        if (Number(S.user.level) < 3) {
          showToast("需 L3 工艺工程师及以上权限方可编辑布局", true);
          return;
        }
        S.editMode = true;
        S.pendingNodeCoords = {};
        S.pendingDeviceCoords = {};
        renderViewBar();
        renderCurrentMapCanvas();
      } else if (act === "save-layout") {
        handleSaveLayout();
      } else if (act === "cancel-edit") {
        handleCancelEdit();
      } else if (act === "open-chiller-plant") {
        openChillerPlantView(S.activeBuildingCode, false);
      } else if (act === "open-air-station") {
        openAirStationView(S.activeBuildingCode, false);
      } else if (act === "back-floor") {
        openFloorView(S.activeBuildingCode, S.activeFloorNo || getDefaultFloorForBuilding(S.activeBuildingCode), false, false);
      }
    });

    var mapFileInput = root.querySelector("#sc-map-file-input");
    if (mapFileInput) {
      mapFileInput.addEventListener("change", function () {
        var file = mapFileInput.files && mapFileInput.files[0];
        mapFileInput.value = "";
        if (file) handleMapFileSelected(file);
      });
    }

    root.querySelector("#sc-import-btn").addEventListener("click", openPointsImportModal);
    root.querySelector("#sc-sched-btn").addEventListener("click", openSchedulesModal);

    root.querySelector("#sc-theme-btn").addEventListener("click", function () {
      S.theme = S.theme === "dark" ? "light" : "dark";
      try { window.localStorage.setItem("qecs_scada_theme", S.theme); } catch (e) { /* ignore */ }
      updateThemeUi();
    });

    root.querySelector("#sc-fs-btn").addEventListener("click", function () {
      S.fullscreen = !S.fullscreen;
      var shell = root.querySelector("#sc-shell");
      var btn = root.querySelector("#sc-fs-btn");
      if (shell) shell.classList.toggle("scada-fullscreen", S.fullscreen);
      if (btn) btn.textContent = S.fullscreen ? "退出全屏" : "全屏中控";
    });

    root.querySelector("#sc-collapse-btn").addEventListener("click", function () {
      S.sidebarCollapsed = !S.sidebarCollapsed;
      var sb = root.querySelector("#sc-sidebar");
      var btn = root.querySelector("#sc-collapse-btn");
      if (sb) sb.classList.toggle("collapsed", S.sidebarCollapsed);
      if (btn) btn.textContent = S.sidebarCollapsed ? "▶" : "◀";
    });

    var treeTabs = root.querySelectorAll(".scada-tree-tab");
    for (var i = 0; i < treeTabs.length; i++) {
      (function (tab) {
        tab.addEventListener("click", function () {
          S.treeMode = tab.getAttribute("data-tree");
          for (var j = 0; j < treeTabs.length; j++) {
            treeTabs[j].classList.toggle("active", treeTabs[j] === tab);
          }
          renderTree();
        });
      })(treeTabs[i]);
    }

    root.querySelector("#sc-tree-list").addEventListener("click", function (ev) {
      var devBtn = ev.target.closest("[data-dev-id]");
      if (devBtn) {
        selectDevice(Number(devBtn.getAttribute("data-dev-id")));
        return;
      }
      var flEl = ev.target.closest("[data-tree-f]");
      if (flEl) {
        selectFloor(flEl.getAttribute("data-tree-b"), flEl.getAttribute("data-tree-f"));
        return;
      }
      var bHead = ev.target.closest("[data-tree-b-head]");
      if (bHead) {
        var bCode = bHead.getAttribute("data-tree-b-head");
        selectFloor(bCode, getDefaultFloorForBuilding(bCode));
      }
    });

    root.querySelector("#sc-alarm-tbody").addEventListener("click", function (ev) {
      var ackBtn = ev.target.closest("[data-ack-id]");
      if (ackBtn) {
        ev.stopPropagation();
        ackSingleAlarm(ackBtn.getAttribute("data-ack-id"));
      }
    });

    root.querySelector("#sc-alarm-tbody").addEventListener("dblclick", function (ev) {
      var tr = ev.target.closest("tr[data-alarm-dev]");
      if (!tr) return;
      var devId = Number(tr.getAttribute("data-alarm-dev"));
      if (devId) selectDevice(devId);
    });

    root.querySelector("#sc-quick-bar").addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-qb-role], [data-qb-key]");
      if (!btn || !S.deviceData || !S.deviceData.points) return;
      var role = btn.getAttribute("data-qb-role");
      var key = btn.getAttribute("data-qb-key");
      var pt = role ? resolvePointByRole(S.deviceData.points, role) : S.deviceData.points[key];
      if (pt) openDrawer(pt);
    });

    var toolBtns = root.querySelectorAll("[data-sc-tool]");
    for (var t = 0; t < toolBtns.length; t++) {
      (function (btn) {
        btn.addEventListener("click", function () {
          var tool = btn.getAttribute("data-sc-tool");
          if (tool === "active-alarms") openAlarmsModal(true);
          else if (tool === "ack-all") ackAllAlarms();
          else if (tool === "psychro") openPsychrometricModal();
          else if (tool === "control-audit") openControlAuditModal();
          else if (tool === "history-alarms") openAlarmsModal(false);
          else if (tool === "history-trend") openHistoryTrendModal(60);
          else if (tool === "architecture") openArchitectureModal();
          else if (tool === "qms-batch") openQmsBatchView();
        });
      })(toolBtns[t]);
    }

    root.querySelector("#sc-user-badge").addEventListener("click", openUserSwitchModal);

    root.querySelector("#sc-modal-wrap").addEventListener("click", function (ev) {
      if (ev.target && ev.target.id === "sc-modal-wrap") closeModal();
    });

    S.onEscKey = function (ev) {
      if (ev.key === "Escape") {
        if (S.modalKind) closeModal();
        else if (S.drawerPoint) closeDrawer();
      }
    };
    window.addEventListener("keydown", S.onEscKey);
  }

  async function mount(rootEl) {
    if (!rootEl) return;
    if (S.mounted && S.rootEl === rootEl) {
      await loadSessionInfo();
      if (S.viewMode === "device" && S.activeDeviceId) {
        loadDeviceDetail(S.activeDeviceId, true);
      } else if (S.viewMode === "site") {
        openSiteOverview(true, false);
      } else if (S.viewMode === "floor") {
        openFloorView(S.activeBuildingCode, S.activeFloorNo, true, false);
      } else if (S.viewMode === "chiller_plant") {
        openChillerPlantView(S.activeBuildingCode, true);
      } else if (S.viewMode === "air_station") {
        openAirStationView(S.activeBuildingCode, true);
      }
      var wsOpen = S.ws && S.ws.readyState <= 1;
      var sseOpen = S.sse && S.sse.readyState <= 1;
      if (!wsOpen && !sseOpen) connectWs();
      if (!S.viewRefreshTimer) startViewRefreshTimer();
      return;
    }
    unmount();
    S.mounted = true;
    S.rootEl = rootEl;
    S.viewMode = "site";
    S.editMode = false;
    S.pendingNodeCoords = {};
    S.pendingDeviceCoords = {};
    try {
      var saved = window.localStorage.getItem("qecs_scada_theme");
      if (saved === "light" || saved === "dark") S.theme = saved;
    } catch (e) {
      /* ignore */
    }

    rootEl.innerHTML = shellHtml();
    updateThemeUi();
    bindEvents();

    S.clockTimer = setInterval(function () {
      var el = S.rootEl && S.rootEl.querySelector("#sc-clock");
      if (el) el.textContent = fmtNow();
    }, 1000);

    await Promise.all([loadSessionInfo(), loadTree(), loadAlarms()]);
    if (!S.mounted) return;
    await openSiteOverview(false, false);
    startViewRefreshTimer();
    connectWs();
  }

  function unmount() {
    S.mounted = false;
    S.fullscreen = false;
    S.editMode = false;
    S.transportMode = "none";
    closeWsOnly();
    closeSseOnly();
    stopPolling();
    stopViewRefreshTimer();
    if (S.onEscKey) {
      window.removeEventListener("keydown", S.onEscKey);
      S.onEscKey = null;
    }
    if (S.clockTimer) {
      clearInterval(S.clockTimer);
      S.clockTimer = null;
    }
    if (S.toastTimer) {
      clearTimeout(S.toastTimer);
      S.toastTimer = null;
    }
  }

  window.QecsScada = {
    mount: mount,
    unmount: unmount
  };
})();
