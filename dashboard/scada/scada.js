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
    user: { username: "admin", level: 4 },
    tree: null,
    defaultDeviceId: null,
    activeBuildingCode: "A",
    activeFloorNo: "2F",
    activeDeviceId: null,
    deviceData: null,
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
      '      <div class="scada-seg" id="sc-building-tabs" role="tablist" aria-label="栋别切换"></div>',
      '      <div class="scada-seg" id="sc-floor-tabs" role="tablist" aria-label="楼层切换"></div>',
      '    </div>',
      '    <div class="scada-topbar-right">',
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
    var bHost = S.rootEl.querySelector("#sc-building-tabs");
    var fHost = S.rootEl.querySelector("#sc-floor-tabs");
    if (!bHost || !fHost) return;

    var bHtml = [];
    var buildings = S.tree.buildings || [];
    for (var i = 0; i < buildings.length; i++) {
      var b = buildings[i];
      var active = b.code === S.activeBuildingCode ? " active" : "";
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
      var fActive = fl.floor_no === S.activeFloorNo ? " active" : "";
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
          '<div class="scada-tree-group-title"><span>' + esc(b.name) +
          '</span><span class="scada-num">' + b.online_count + "/" + b.device_count + "</span></div>"
        );
        var floors = b.floors || [];
        for (var j = 0; j < floors.length; j++) {
          var fl = floors[j];
          var isCurFloor = (b.code === S.activeBuildingCode && fl.floor_no === S.activeFloorNo);
          html.push(
            '<div class="scada-tree-floor-label' + (isCurFloor ? " active" : "") +
            '" data-tree-b="' + esc(b.code) + '" data-tree-f="' + esc(fl.floor_no) + '">' +
            "<span>" + esc(FLOOR_LABELS[fl.floor_no] || fl.floor_no) + "</span>" +
            '<span class="scada-num">' + fl.devices.length + "</span></div>"
          );
          for (var k = 0; k < fl.devices.length; k++) {
            var d = fl.devices[k];
            var devActive = d.id === S.activeDeviceId ? " active" : "";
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
          var dActive = dev.id === S.activeDeviceId ? " active" : "";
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
    if (!pts) {
      bar.hidden = true;
      bar.innerHTML = "";
      return;
    }

    var tempSp = resolvePointByRole(pts, "temp_sp");
    var rhSp = resolvePointByRole(pts, "rh_sp");
    var sfCmd = resolvePointByRole(pts, "sf_cmd");
    var sfFreqSp = resolvePointByRole(pts, "sf_freq_sp");
    var sfFreqFb = resolvePointByRole(pts, "sf_freq_fb");
    var sfRunPt = resolvePointByRole(pts, "sf_run");
    var sfFaultPt = resolvePointByRole(pts, "sf_fault");
    var rfCmd = resolvePointByRole(pts, "rf_cmd");
    var rfFreqSp = resolvePointByRole(pts, "rf_freq_sp");
    var rfFreqFb = resolvePointByRole(pts, "rf_freq_fb");
    var rfRunPt = resolvePointByRole(pts, "rf_run");
    var rfFaultPt = resolvePointByRole(pts, "rf_fault");
    var cwSp = resolvePointByRole(pts, "cw_valve_sp");
    var cwFb = resolvePointByRole(pts, "cw_valve_fb");
    var modeAuto = resolvePointByRole(pts, "mode_auto");

    var items = [];
    if (tempSp || rhSp || sfCmd || sfFreqSp || rfCmd || rfFreqSp || cwSp || modeAuto) {
      if (tempSp) {
        items.push(
          '<div class="scada-qb-item highlight">' +
          '  <span class="scada-qb-label">温度设定</span>' +
          '  <span class="scada-qb-val scada-num">' + esc(fmtPointVal(tempSp, "--")) + " " + esc(tempSp.unit || "℃") + "</span>" +
          '  <button type="button" class="scada-qb-btn primary" data-qb-role="temp_sp">⚙ 设置</button>' +
          "</div>"
        );
      }
      if (rhSp) {
        items.push(
          '<div class="scada-qb-item highlight">' +
          '  <span class="scada-qb-label">湿度设定</span>' +
          '  <span class="scada-qb-val ok scada-num">' + esc(fmtPointVal(rhSp, "--")) + " " + esc(rhSp.unit || "%") + "</span>" +
          '  <button type="button" class="scada-qb-btn primary" data-qb-role="rh_sp">⚙ 设置</button>' +
          "</div>"
        );
      }
      if (sfCmd || sfFreqSp) {
        var sfFault = sfFaultPt && Number(sfFaultPt.value || 0) >= 0.5;
        var sfRun = sfRunPt && Number(sfRunPt.value || 0) >= 0.5;
        var sfCls = sfFault ? "err" : (sfRun ? "ok" : "muted");
        var sfSt = sfFault ? "故障" : (sfRun ? "运行" : "停机");
        var sfHz = fmtPointVal(sfFreqFb || sfFreqSp, "--");
        items.push(
          '<div class="scada-qb-item">' +
          '  <span class="scada-qb-label">送风机</span>' +
          '  <span class="scada-qb-val ' + sfCls + ' scada-num">' + sfSt + " " + esc(sfHz) + " Hz</span>" +
          (sfCmd ? '  <button type="button" class="scada-qb-btn subtle" data-qb-role="sf_cmd">启停</button>' : "") +
          (sfFreqSp ? '  <button type="button" class="scada-qb-btn" data-qb-role="sf_freq_sp">调频</button>' : "") +
          "</div>"
        );
      }
      if (rfCmd || rfFreqSp) {
        var rfFault = rfFaultPt && Number(rfFaultPt.value || 0) >= 0.5;
        var rfRun = rfRunPt && Number(rfRunPt.value || 0) >= 0.5;
        var rfCls = rfFault ? "err" : (rfRun ? "ok" : "muted");
        var rfSt = rfFault ? "故障" : (rfRun ? "运行" : "停机");
        var rfHz = fmtPointVal(rfFreqFb || rfFreqSp, "--");
        items.push(
          '<div class="scada-qb-item">' +
          '  <span class="scada-qb-label">回风机</span>' +
          '  <span class="scada-qb-val ' + rfCls + ' scada-num">' + rfSt + " " + esc(rfHz) + " Hz</span>" +
          (rfCmd ? '  <button type="button" class="scada-qb-btn subtle" data-qb-role="rf_cmd">启停</button>' : "") +
          (rfFreqSp ? '  <button type="button" class="scada-qb-btn" data-qb-role="rf_freq_sp">调频</button>' : "") +
          "</div>"
        );
      }
      if (cwSp) {
        var cwValTxt = fmtPointVal(cwFb || cwSp, "--");
        items.push(
          '<div class="scada-qb-item">' +
          '  <span class="scada-qb-label">冷水阀</span>' +
          '  <span class="scada-qb-val scada-num">' + esc(cwValTxt) + " %</span>" +
          '  <button type="button" class="scada-qb-btn" data-qb-role="cw_valve_sp">设置</button>' +
          "</div>"
        );
      }
      if (modeAuto) {
        var isAuto = Number(modeAuto.value != null ? modeAuto.value : 1) >= 0.5;
        items.push(
          '<div class="scada-qb-item">' +
          '  <span class="scada-qb-label">控制模式</span>' +
          '  <span class="scada-qb-val ' + (isAuto ? "" : "warn") + '">' + (isAuto ? "自动 PID" : "手动覆写") + "</span>" +
          '  <button type="button" class="scada-qb-btn" data-qb-role="mode_auto">切换</button>' +
          "</div>"
        );
      }
    } else {
      var keys = Object.keys(pts);
      for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        var pt = pts[k];
        if (!pt || !pt.is_writable) continue;
        var valStr = pt.data_type === "bool"
          ? (Number(pt.value || 0) >= 0.5 ? "开 (1)" : "关 (0)")
          : (fmtPointVal(pt, "--") + (pt.unit ? " " + pt.unit : ""));
        items.push(
          '<div class="scada-qb-item">' +
          '  <span class="scada-qb-label">' + esc(pt.name || k) + "</span>" +
          '  <span class="scada-qb-val scada-num">' + esc(valStr) + "</span>" +
          '  <button type="button" class="scada-qb-btn" data-qb-key="' + esc(k) + '">设置</button>' +
          "</div>"
        );
      }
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
    var isAhu = dev.template_id === "ahu_v1" || dev.equipment_type === "ahu";
    if (isAhu && window.QecsAhuSvg) {
      if (incremental && host.querySelector(".scada-ahu-svg")) {
        window.QecsAhuSvg.update(host, data);
      } else {
        window.QecsAhuSvg.render(host, data, openDrawer);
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

  function showModal(title, bodyHtml, compact) {
    if (!S.rootEl) return null;
    var wrap = S.rootEl.querySelector("#sc-modal-wrap");
    if (!wrap) return null;
    wrap.innerHTML = [
      '<div class="scada-modal' + (compact ? " compact" : "") + '" role="dialog" aria-modal="true">',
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

  function openPsychrometricModal() {
    S.modalKind = "psychro";
    var pts = (S.deviceData && S.deviceData.points) || {};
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

    showModal("空气焓湿图 · Psychrometric Chart (" + ((S.deviceData && S.deviceData.device && S.deviceData.device.name) || "A-AHU-203") + ")", svg, false);
  }

  async function openHistoryTrendModal(minutes) {
    S.modalKind = "history-trend";
    var mins = minutes || 60;
    var devId = S.activeDeviceId || S.defaultDeviceId;
    if (!devId) {
      showToast("当前无选中设备", true);
      return;
    }
    var modal = showModal("多点位历史曲线", '<div style="padding:24px;text-align:center;color:var(--sc-text-dim)">正在加载近 ' + mins + ' 分钟历史数据...</div>', false);
    if (!modal) return;
    try {
      var pts = (S.deviceData && S.deviceData.points) || {};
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
      var body = modal.querySelector(".scada-modal-body");
      body.innerHTML = [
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

  async function loadDeviceDetail(deviceId, incremental) {
    if (!deviceId) return;
    try {
      var data = await req("/api/scada/device/" + deviceId);
      S.deviceData = data;
      S.activeDeviceId = Number(deviceId);
      if (data && data.device) {
        if (data.device.building_code) S.activeBuildingCode = data.device.building_code;
        if (data.device.floor_no) S.activeFloorNo = data.device.floor_no;
      }
      renderTopTabs();
      renderTree();
      renderDeviceCanvas(data, incremental);
    } catch (e) {
      showToast("加载设备数据失败：" + e.message, true);
    }
  }

  function selectDevice(deviceId) {
    if (!deviceId) return;
    closeDrawer();
    S.activeDeviceId = Number(deviceId);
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
    closeDrawer();
    S.activeBuildingCode = buildingCode;
    S.activeFloorNo = floorNo;
    var b = findBuilding(buildingCode);
    var fl = findFloor(b, floorNo);
    renderTopTabs();
    renderTree();
    if (fl && fl.devices && fl.devices.length > 0) {
      selectDevice(fl.devices[0].id);
    } else {
      S.activeDeviceId = null;
      S.deviceData = null;
      renderEmptyFloor((b && b.name) || (buildingCode + "栋"), FLOOR_LABELS[floorNo] || floorNo);
    }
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
      if (S.activeDeviceId) loadDeviceDetail(S.activeDeviceId, true);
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
    if (S.activeDeviceId && Number(frame.device_id) === Number(S.activeDeviceId) && S.deviceData) {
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

    root.querySelector("#sc-building-tabs").addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-bcode]");
      if (!btn) return;
      var code = btn.getAttribute("data-bcode");
      var b = findBuilding(code);
      var targetFloor = "2F";
      if (b && b.floors) {
        var withDev = b.floors.find(function (f) { return f.devices && f.devices.length > 0; });
        targetFloor = withDev ? withDev.floor_no : (b.floors[0] ? b.floors[0].floor_no : "1F");
      }
      selectFloor(code, targetFloor);
    });

    root.querySelector("#sc-floor-tabs").addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-fno]");
      if (!btn) return;
      selectFloor(S.activeBuildingCode, btn.getAttribute("data-fno"));
    });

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
      if (S.activeDeviceId) loadDeviceDetail(S.activeDeviceId, true);
      var wsOpen = S.ws && S.ws.readyState <= 1;
      var sseOpen = S.sse && S.sse.readyState <= 1;
      if (!wsOpen && !sseOpen) connectWs();
      return;
    }
    unmount();
    S.mounted = true;
    S.rootEl = rootEl;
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
    if (S.defaultDeviceId) {
      await loadDeviceDetail(S.defaultDeviceId, false);
    } else {
      selectFloor(S.activeBuildingCode, S.activeFloorNo);
    }
    connectWs();
  }

  function unmount() {
    S.mounted = false;
    S.fullscreen = false;
    S.transportMode = "none";
    closeWsOnly();
    closeSseOnly();
    stopPolling();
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
