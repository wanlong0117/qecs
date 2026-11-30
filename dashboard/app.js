"use strict";
/* ===== 主题：首帧前定下来（FOUC 防护） =====
   本文件由 `dashboard/index.html` 末尾的 `<script src="app.js"></script>` 加载。
   外部脚本默认就是**同步阻塞**的（没有 defer/async），解析到该标签即执行，
   时序与原先的内联脚本完全一致，所以 FOUC 防护照样成立。
   这段必须留在文件最前：`data-theme` 要在任何渲染逻辑之前确定。
   `tests/js/dashboard_units.cjs` 与 `tests/jssource.py` 会跟随 `<script src>`
   读取本文件全文当被测代码——**不要再拆成多个 script 标签**，否则行为用例会漏掉主体。 */
(function () {
  try {
    var saved = localStorage.getItem("qecs-theme");
    if (saved === "light" || saved === "dark") {
      document.documentElement.setAttribute("data-theme", saved);
    }
    /* 大屏模式也要在首帧前定：轮询定时器在标题上翻页时整屏重排会闪，
       挂电视上尤其明显。 */
    if (localStorage.getItem("qecs-board") === "1") {
      document.documentElement.setAttribute("data-board", "1");
    }
  } catch (err) { /* 隐私模式下 localStorage 会抛，跟随系统即可 */ }
})();
/* ===== i18n：右上角 CN/EN 覆盖全部文案 ===== */
const I18N = {
  zh: {
    app_title: "QECS · 质量与能源管控系统", logout_btn: "退出登录", tab_login: "登录", tab_dashboard: "看板",
    tab_config: "配置", tab_report: "报表", tab_manual: "手动录入", tab_events: "事件日志",
    tab_workbench: "控制工作台", tab_scada: "工艺组态",
    login_title: "登录", password: "密码", login_btn: "登录", login_fail: "登录失败",
    dash_overview: "实时概览", refresh: "刷新", node_filter: "节点", purpose_filter: "用途",
    kpi_points: "最新点位", kpi_energy: "今日电量(kWh)", kpi_cost: "今日电费(元)", kpi_update: "最新时间",
    trend_hour: "小时电量趋势", trend_purpose: "按用途日汇总", latest_table: "最新读数",
    rep_period: "期间", rep_meter: "计量表", rep_purpose_col: "用途", rep_node: "节点",
    rep_energy: "电量(kWh)", rep_cost: "电费(元)", rep_final: "已结算",
    yes: "是", no: "否",
    config_title: "配置管理", resource: "资源", save: "保存", reset: "重置", edit: "编辑", delete: "删除",
    trial_title: "点位试读", trial_read: "试读", point: "点位", mode_switch: "数据模式切换", switch: "切换",
    restart_hint: "切换后需重启服务生效：simulate 使用内置模拟器，live 由 Modbus 采集器接管，二者互斥。",
    report_title: "能耗报表", kind: "类型", kind_daily: "日", kind_weekly: "周", kind_monthly: "月",
    from: "起", to: "止", preview: "预览", export_xlsx: "导出 Excel", export_pdf: "导出 PDF",
    manual_title: "手动录入", ts: "时间", value: "数值", operator: "录入人", remark: "备注",
    submit: "提交", recent: "最近录入", events_title: "事件日志", level: "级别", source: "来源",
    limit: "条数", no_data: "暂无数据 / No data", saved: "保存成功", failed: "操作失败",
    confirm_delete: "确认删除该记录？", overwritten: "已覆盖同时间点原记录", trial_fail: "试读失败",
    need_login: "请先登录", session_expired: "登录已过期，请重新登录", welcome: "当前数据模式",
    select_point: "请先选择点位", value_required: "请填写数值",
    accumulating: "数据积累中，至少需要 3 个小时点",
    unit_kwh_only: "仅 kWh",
    unit_only_kwh_empty: "含多种计量单位，且今日没有 kWh 数据，图表留空",
    unit_unknown: "未知单位",
    updated_prefix: "最后更新 ", fresh_seconds: " 秒前", fresh_minutes: " 分钟前",
    update_failed: "更新失败", auto_stopped: "自动刷新已停止",
    pw_change_title: "修改密码", pw_old: "原密码", pw_new: "新密码", pw_confirm: "确认新密码",
    pw_submit: "设置新密码", pw_rule: "默认密码仅用于首次登录，请设置至少 8 位新密码。",
    pw_mismatch: "两次输入的新密码不一致", pw_changed: "密码已修改，请重新登录",
    link_title: "设备链路", link_online: "在线", link_offline: "断线", link_never: "从未连通",
    link_disabled: "已停用", link_manual: "人工录入", link_demo: "演示数据", link_empty: "暂无设备",
    link_all_ok: "全部在线", link_offline_n: "断线", link_never_n: "未连通",
    link_hint: "断线按缺数据计，不算停机豁免：该时段会拖住日结定稿，而不是被当成停产放行。",
    q_ok: "正常", q_timeout: "超时", q_bad: "异常", q_manual: "人工",
    rep_covered: "覆盖小时", rep_shutdown: "停机小时",
    rep_coverage_hint: "覆盖小时=当日有数据的小时数（满值 24）；停机小时=功率低于停机阈值的时段，不计入完整度分母。周/月汇总没有小时概念，导出 Excel 可看每日明细。",
    alert_title: "告警规则", alert_test_btn: "测试发送", alert_save: "保存规则", alert_new: "新建规则",
    alert_channel_ok: "告警通道：已配置", alert_channel_missing: "告警通道：未配置（规则照常评估，但不会推送）",
    alert_heartbeat_ok: "告警引擎：最近评估 ", alert_heartbeat_never: "告警引擎：尚未评估过",
    alert_heartbeat_stale: "告警引擎：已停更 ", alert_heartbeat_stale_hint: "（停更且无评估失败 = 可能卡死；持续有评估失败 = 在跑但每轮都失败）",
    alert_test_sending: "正在发送测试消息…", alert_test_ok: "测试消息已送达", alert_test_fail: "测试发送失败",
    alert_no_rules: "还没有告警规则", alert_enabled: "启用", alert_disabled: "停用",
    alert_rule_type: "规则类型", alert_rule_name: "名称", alert_severity: "级别",
    alert_target: "目标（留空=全局）", alert_suppress: "抑制窗口(秒)", alert_recovery: "恢复时通知",
    alert_col_rule: "规则", alert_col_target: "目标", alert_col_state: "状态", alert_col_since: "起始",
    alert_state_firing: "告警中", alert_state_resolved: "已恢复",
    alert_delete_hint: "删除规则会一并清掉它的告警状态",
    rt_device_offline: "设备断线", rt_power_anomaly: "功率异常", rt_settle_missing: "日结缺失", rt_collect_fail: "采集失败",
    sev_info: "提示", sev_warn: "警告", sev_error: "严重",
    alert_no_rules_hint: "在上方选择规则类型（最常用的是「设备断线」）并保存，引擎就会按周期自动评估。",
    empty_ctrl_title: "还没有控制记录",
    empty_ctrl_hint: "在上方填写设备 ID、点位 ID 和目标值并下发指令后，每次操作的回读值与时间都会记录在这里。",
    empty_batch_title: "还没有生产批次",
    empty_batch_hint: "在上方填写批次号和产品编码并开启新批次后，系统会自动关联对应产线的电表和工艺参数。",
    empty_alert_state_title: "当前无活跃告警",
    empty_alert_state_hint: "所有已启用规则均未触发；如需新增监控项，可前往「配置」页的告警规则区创建。",
    empty_latest_title: "还没有最新读数",
    empty_latest_hint: "在「配置」页新增设备与点位，或切换到「手动录入」提交首条数值后，读数就会出现在这里。",
    empty_cfg_title: "当前资源还没有记录",
    empty_cfg_hint: "在下方表单填写字段后点击「保存」，即可新增第一条配置记录。",
    empty_report_title: "该时间范围内没有汇总数据",
    empty_report_hint: "调整上方起止日期或统计类型后点击「预览」；如刚接入设备，请待采集或手动录入后再查看。",
    empty_manual_title: "还没有手动录入记录",
    empty_manual_hint: "在上方选择点位、时间和数值并点击「提交」，补录或人工抄表记录就会显示在这里。",
    empty_events_title: "没有符合条件的事件日志",
    empty_events_hint: "系统运行、采集异常与配置变更会自动写入这里；可放宽上方「级别」或「来源」筛选条件重试。",
    ai_btn: "AI 只读助手",
    ai_title: "QECS 离线助手",
    ai_detecting: "检测中",
    ai_clear: "清空",
    ai_unload: "休眠",
    ai_with_ctx: "附带厂区实时数据",
    ai_readonly_badge: "只读模式",
    ai_empty_title: "本地离线 AI 助手已就绪（仅限只读分析）",
    ai_empty_desc: "回答仅依据当前系统实时数据快照，严禁下发控制指令。首次提问需加载模型到内存，约需数秒。",
    ai_preset_alerts: "总结今日高频告警",
    ai_preset_energy: "对比今昨能耗变化",
    ai_preset_batches: "分析批次单品能耗",
    ai_preset_devices: "排查异常设备链路",
    ai_preset_alerts_prompt: "请根据当前实时数据，总结全厂告警的高频原因与人工排查建议。",
    ai_preset_energy_prompt: "请对比今天与昨日的全厂能耗及分项用电变化，指出主要差异。",
    ai_preset_batches_prompt: "请分析近期生产批次的合格率与单品能耗表现。",
    ai_preset_devices_prompt: "请梳理当前离线或从未连通的设备链路情况，给出排查优先级。",
    ai_input_label: "输入排查问题",
    ai_input_ph: "输入能耗、告警、设备或批次问题（Shift+Enter 换行，Enter 发送）",
    ai_stop: "停止生成",
    ai_send: "发送",
    ai_thinking: "正在本地推理...",
    ai_think_label: "思考过程",
    ai_empty_reply: "（未返回有效内容）",
    ai_stopped: "已手动停止",
    ai_unloaded: "已释放本地模型内存",
    ai_req_fail: "请求失败"
  },
  en: {
    app_title: "QECS · Quality & Energy Control System", logout_btn: "Logout", tab_login: "Login", tab_dashboard: "Dashboard",
    tab_config: "Config", tab_report: "Reports", tab_manual: "Manual Entry", tab_events: "Event Log",
    tab_workbench: "Control Workbench", tab_scada: "Process SCADA",
    login_title: "Login", password: "Password", login_btn: "Sign in", login_fail: "Login failed",
    dash_overview: "Live Overview", refresh: "Refresh", node_filter: "Node", purpose_filter: "Purpose",
    kpi_points: "Latest Points", kpi_energy: "Energy Today (kWh)", kpi_cost: "Cost Today (CNY)", kpi_update: "Last Update",
    trend_hour: "Hourly Energy Trend", trend_purpose: "Daily Energy by Purpose", latest_table: "Latest Readings",
    rep_period: "Period", rep_meter: "Meter", rep_purpose_col: "Purpose", rep_node: "Node",
    rep_energy: "Energy (kWh)", rep_cost: "Cost (CNY)", rep_final: "Settled",
    yes: "Yes", no: "No",
    config_title: "Configuration", resource: "Resource", save: "Save", reset: "Reset", edit: "Edit", delete: "Delete",
    trial_title: "Point Probe", trial_read: "Probe", point: "Point", mode_switch: "Data Mode Switch", switch: "Switch",
    restart_hint: "Restart is required: simulate uses the built-in simulator, live uses Modbus collectors (mutually exclusive).",
    report_title: "Energy Reports", kind: "Kind", kind_daily: "Daily", kind_weekly: "Weekly", kind_monthly: "Monthly",
    from: "From", to: "To", preview: "Preview", export_xlsx: "Export Excel", export_pdf: "Export PDF",
    manual_title: "Manual Entry", ts: "Timestamp", value: "Value", operator: "Operator", remark: "Remark",
    submit: "Submit", recent: "Recent Entries", events_title: "Event Log", level: "Level", source: "Source",
    limit: "Limit", no_data: "No data", saved: "Saved", failed: "Operation failed",
    confirm_delete: "Delete this record?", overwritten: "Existing record at same timestamp was overwritten",
    trial_fail: "Probe failed", need_login: "Please sign in first",
    select_point: "Select a point first", value_required: "value is required",
    session_expired: "Session expired. Please sign in again.", welcome: "Current data mode",
    accumulating: "Accumulating — at least 3 hourly points needed",
    unit_kwh_only: "kWh only",
    unit_only_kwh_empty: "Mixed units and no kWh data today — charts left empty",
    unit_unknown: "Unknown unit",
    updated_prefix: "Updated ", fresh_seconds: "s ago", fresh_minutes: "m ago",
    update_failed: "Update failed", auto_stopped: "Auto-refresh stopped",
    pw_change_title: "Change Password", pw_old: "Current password", pw_new: "New password",
    pw_confirm: "Confirm new password", pw_submit: "Set new password",
    pw_rule: "The default password is for first sign-in only. Use at least 8 characters.",
    pw_mismatch: "The two new passwords do not match", pw_changed: "Password changed. Please sign in again.",
    link_title: "Device Links", link_online: "Online", link_offline: "Offline", link_never: "Never connected",
    link_disabled: "Disabled", link_manual: "Manual entry", link_demo: "Demo data", link_empty: "No devices",
    link_all_ok: "All online", link_offline_n: "Offline", link_never_n: "Never connected",
    link_hint: "Offline hours count as missing data, not as shutdown: they hold the daily settlement back instead of being exempted.",
    q_ok: "OK", q_timeout: "Timeout", q_bad: "Invalid", q_manual: "Manual",
    rep_covered: "Covered hrs", rep_shutdown: "Shutdown hrs",
    rep_coverage_hint: "Covered hrs = hours with data that day (max 24). Shutdown hrs = periods below the shutdown threshold, excluded from the completeness denominator. Weekly/monthly buckets have no hourly notion — export Excel for per-day detail.",
    alert_title: "Alert Rules", alert_test_btn: "Send Test", alert_save: "Save Rule", alert_new: "New Rule",
    alert_channel_ok: "Alert channel: configured", alert_channel_missing: "Alert channel: not configured (rules still evaluate, nothing is pushed)",
    alert_heartbeat_ok: "Alert engine: last evaluated ", alert_heartbeat_never: "Alert engine: never evaluated",
    alert_heartbeat_stale: "Alert engine: no update for ", alert_heartbeat_stale_hint: " (stale + no eval failures = likely stuck; repeated eval failures = running but failing every round)",
    alert_test_sending: "Sending test message…", alert_test_ok: "Test message delivered", alert_test_fail: "Test send failed",
    alert_no_rules: "No alert rules yet", alert_enabled: "Enabled", alert_disabled: "Disabled",
    alert_rule_type: "Rule type", alert_rule_name: "Name", alert_severity: "Severity",
    alert_target: "Target (blank = global)", alert_suppress: "Suppress window (s)", alert_recovery: "Notify on recovery",
    alert_col_rule: "Rule", alert_col_target: "Target", alert_col_state: "State", alert_col_since: "Since",
    alert_state_firing: "Firing", alert_state_resolved: "Resolved",
    alert_delete_hint: "Deleting a rule also clears its alert state",
    rt_device_offline: "Device offline", rt_power_anomaly: "Power anomaly", rt_settle_missing: "Missing settlement", rt_collect_fail: "Collect failure",
    sev_info: "Info", sev_warn: "Warning", sev_error: "Critical",
    alert_no_rules_hint: "Choose a rule type above (e.g. Device offline) and save; the alert engine will evaluate it automatically.",
    empty_ctrl_title: "No control records yet",
    empty_ctrl_hint: "Fill in Device ID, Point ID, and target value above to send a command; each readback and timestamp will appear here.",
    empty_batch_title: "No production batches yet",
    empty_batch_hint: "Enter a batch number and product code above to start a batch; it will automatically link the line's meter and process data.",
    empty_alert_state_title: "No active alerts",
    empty_alert_state_hint: "No enabled rules are firing. To add monitoring rules, open the Alert Rules section in the Config tab.",
    empty_latest_title: "No readings yet",
    empty_latest_hint: "Add devices and points in Config, or submit a value in Manual Entry, and readings will appear here.",
    empty_cfg_title: "No records for this resource yet",
    empty_cfg_hint: "Fill in the form below and click Save to create the first record.",
    empty_report_title: "No summary data in this range",
    empty_report_hint: "Adjust the date range or report kind above and click Preview, or check back after data is collected or entered.",
    empty_manual_title: "No manual entries yet",
    empty_manual_hint: "Select a point, timestamp, and value above and click Submit to record your first manual reading.",
    empty_events_title: "No matching events",
    empty_events_hint: "System activity, collection errors, and config changes appear here; widen the Level or Source filter to see more.",
    ai_btn: "AI Read-Only",
    ai_title: "QECS Offline Assistant",
    ai_detecting: "Detecting",
    ai_clear: "Clear",
    ai_unload: "Sleep",
    ai_with_ctx: "Attach live plant snapshot",
    ai_readonly_badge: "Read-only",
    ai_empty_title: "Offline AI assistant ready (read-only analysis)",
    ai_empty_desc: "Answers rely strictly on live plant snapshots and never send control commands. First prompt loads the model into memory.",
    ai_preset_alerts: "Top alerts today",
    ai_preset_energy: "Today vs yesterday energy",
    ai_preset_batches: "Batch unit energy & yield",
    ai_preset_devices: "Offline device triage",
    ai_preset_alerts_prompt: "Summarize the most frequent plant alerts from the live snapshot and suggest manual inspection steps.",
    ai_preset_energy_prompt: "Compare today and yesterday energy consumption by purpose and highlight major changes.",
    ai_preset_batches_prompt: "Analyze recent production batches for yield rate and unit energy consumption.",
    ai_preset_devices_prompt: "List offline or never-connected devices from the live snapshot and prioritize troubleshooting.",
    ai_input_label: "Ask a diagnostic question",
    ai_input_ph: "Ask about energy, alerts, devices, or batches (Shift+Enter newline, Enter send)",
    ai_stop: "Stop",
    ai_send: "Send",
    ai_thinking: "Running local inference...",
    ai_think_label: "Reasoning",
    ai_empty_reply: "(No response content returned)",
    ai_stopped: "Stopped by user",
    ai_unloaded: "Local model unloaded from memory",
    ai_req_fail: "Request failed"
  }
};
const state = { lang: "zh", authed: false, mode: "simulate", mustChangePassword: false,
                editing: {}, latest: [], daily: [], hourly: [], todayStart: 0,
                dayBoundaryUtcHour: 0,
                // ---- 自动刷新状态（批次 4-2）----
                // activeTab 是「自动刷新只服务看板」的唯一依据：切走的瞬间就要停，
                // 否则看板接口会在用户正在编辑别的页签时继续跑（还会把输入框刷掉）。
                activeTab: "login",
                refreshTimer: 0,       // 递归 setTimeout 的句柄
                ageTimer: 0,           // 「N 秒前」这个纯本地重算的句柄
                refreshing: false,     // 单飞锁：进行中不重入
                lastLoadedAt: 0,       // 看板数据最后一次成功拉取的时刻（ms）
                failStreak: 0,         // 连续失败轮数：满 3 才提示
                autoStopped: false,    // 连续失败到上限后停表（用户切页签回来可恢复）
                // ---- 告警配置区状态（批次 4-4）----
                alertEditing: null,    // 正在编辑的规则 id；null = 新建
                alertHeartTimer: 0,    // 心跳「N 秒前」的独立重算句柄（与数据刷新分开）
                alertLastEval: 0 };    // 引擎最近一次评估的时间戳（秒），0 = 尚未评估
/* 自动刷新间隔。30 秒对「分钟级」的能耗看板足够，也不会让工控机扛不住；
   改这里只影响轮询频率，不影响「最后更新」的显示（那是本地算的）。 */
const REFRESH_SEC = 30;
/* 「N 秒前」的本地重算间隔：**不打接口**，纯算差值。这是让人感知「数据是活的」
   成本最低的办法，也是唯一能让人发现「刷新停了」的办法——数字不变但时间在走是
   正常的，时间也不走了就是出事了。 */
const REFRESH_TICK_MS = 5000;
/* 连续失败几轮停表。3 轮 ≈ 90 秒：一次弱网抖动不该让看板停更，
   而连续 90 秒拉不到数据就值得让人看见一次——但只看见一次，不要每轮弹。 */
const MAX_AUTO_FAILURES = 3;
const $ = (id) => document.getElementById(id);
const t = (key) => (I18N[state.lang] && I18N[state.lang][key]) || key;
const ALL = "\u5168\u90e8 / ALL";

/* 车间大屏模式开关。只切属性 + 记偏好：
   布局由 `html[data-board="1"]` 那组规则接管，JS 不逐条改样式——
   逐条改的话退出时要精确还原每个元素，漏一个就留下残影。 */
function setBoardMode(on) {
  const root = document.documentElement;
  if (on) root.setAttribute("data-board", "1");
  else root.removeAttribute("data-board");
  try { localStorage.setItem("qecs-board", on ? "1" : "0"); } catch (err) { /* 隐私模式忽略 */ }
  /* 进大屏后强制回看板：大屏是给数据展示用的，停在配置表单上没意义，
     而且侧栏被隐藏后没有别的入口可以切回来。 */
  if (on && state.authed) switchTab("dashboard");
}

function toast(message, isError) {
  const box = $("toast");
  box.textContent = String(message);
  box.className = "toast" + (isError ? " error" : "");
  box.style.display = "block";
  window.setTimeout(() => { box.style.display = "none"; }, 3200);
}

/* ===== 对话框驱动（原生 <dialog>）=====
   统一返回 Promise，调用点 await 即可，读起来和 confirm() 一样顺序化。
   每次 showModal 前清掉上一次的监听：`{ once: true }` 只解绑触发的那一个，
   用户按 Esc 走的是 dialog 自己的 `cancel` 事件，不经过按钮——
   不给 `cancel` 兜底的话 Promise 永远不 settle，调用点的 await 就挂死了。 */
function dlgCanShow(dialog) {
  return dialog && typeof dialog.showModal === "function";
}

function askConfirm(opts) {
  const options = opts || {};
  const dialog = $("dlgConfirm");
  /* 降级：极老内核没有 showModal。宁可退回原生 confirm（观感差但仍是一次确认），
     也不能静默放行——这些确认全在高危动作前面。 */
  if (!dlgCanShow(dialog)) {
    return Promise.resolve(window.confirm((options.title || "") + "\n" + (options.body || "")));
  }
  $("dlgConfirmTitle").textContent = options.title || "确认";
  $("dlgConfirmBody").textContent = options.body || "";
  const ok = $("dlgConfirmOk");
  ok.textContent = options.okText || "确定";
  ok.className = "dlg-btn " + (options.danger ? "danger" : "primary");
  return new Promise((resolve) => {
    const done = (result) => { cleanup(); if (dialog.open) dialog.close(); resolve(result); };
    const onOk = () => done(true);
    const onCancel = () => done(false);
    const cleanup = () => {
      ok.removeEventListener("click", onOk);
      $("dlgConfirmCancel").removeEventListener("click", onCancel);
      dialog.removeEventListener("cancel", onCancel);
    };
    ok.addEventListener("click", onOk);
    $("dlgConfirmCancel").addEventListener("click", onCancel);
    dialog.addEventListener("cancel", onCancel);
    dialog.showModal();
  });
}

/* 一次收多个字段，替掉"连弹两次 prompt"。返回 null 表示取消。 */
function askInputs(opts) {
  const options = opts || {};
  const fields = options.fields || [];
  const dialog = $("dlgInputs");
  if (!dlgCanShow(dialog)) {
    const out = {};
    for (const field of fields) {
      const raw = window.prompt(field.label, String(field.value == null ? "" : field.value));
      if (raw === null) return Promise.resolve(null);
      out[field.id] = raw;
    }
    return Promise.resolve(out);
  }
  $("dlgInputsTitle").textContent = options.title || "请输入";
  const form = $("dlgInputsForm");
  form.innerHTML = fields.map((field) =>
    '<div><label for="dlg-f-' + field.id + '">' + esc(field.label) + "</label>" +
    '<input class="dlg-inp" id="dlg-f-' + field.id + '" type="' + (field.type || "text") + '"' +
    (field.min == null ? "" : ' min="' + field.min + '"') +
    ' value="' + esc(field.value == null ? "" : field.value) + '"></div>'
  ).join("");
  const ok = $("dlgInputsOk");
  ok.textContent = options.okText || "确定";
  ok.className = "dlg-btn primary";
  const first = document.getElementById("dlg-f-" + (fields[0] && fields[0].id));
  return new Promise((resolve) => {
    const collect = () => {
      const out = {};
      for (const field of fields) {
        out[field.id] = document.getElementById("dlg-f-" + field.id).value.trim();
      }
      return out;
    };
    const done = (result) => { cleanup(); if (dialog.open) dialog.close(); resolve(result); };
    const onOk = () => done(collect());
    const onCancel = () => done(null);
    const cleanup = () => {
      ok.removeEventListener("click", onOk);
      $("dlgInputsCancel").removeEventListener("click", onCancel);
      dialog.removeEventListener("cancel", onCancel);
    };
    ok.addEventListener("click", onOk);
    $("dlgInputsCancel").addEventListener("click", onCancel);
    dialog.addEventListener("cancel", onCancel);
    dialog.showModal();
    if (first) { first.focus(); first.select(); }
  });
}

/* 删除被引用时的结构化清单。
   后端 `{data:{code:"FK_CONFLICT", blockers:[{hint,table,count,names,action}]}}`；
   这里逐条列出，不再把 blockers 糊成一句 error 文本——那正是当初 P0 死锁
   "现场不知道被哪张表挡住"的根源。 */
function showBlockers(err) {
  const data = (err && err.data) || {};
  const blockers = Array.isArray(data.blockers) ? data.blockers : [];
  const dialog = $("dlgBlocked");
  $("dlgBlockedBody").textContent = (err && err.message) || "该记录仍被引用。";
  const box = $("cfgBlockers");
  if (!blockers.length) {
    box.innerHTML = "";
  } else {
    box.innerHTML = blockers.map((item) => {
      const names = Array.isArray(item.names) ? item.names : [];
      const listed = names.length
        ? "「" + names.map((name) => esc(name)).join("」「") + "」"
        : "";
      const more = (item.count || 0) > names.length && listed
        ? " 等 " + item.count + " 条"
        : "";
      return '<div class="blk"><div class="blk-hint">' + esc(item.hint || item.table || "引用") +
        ' <span class="blk-count">' + (item.count || 0) + " 条</span></div>" +
        (listed ? '<div class="blk-names">' + listed + more + "</div>" : "") +
        (item.action ? '<div class="blk-action">' + esc(item.action) + "</div>" : "") +
        "</div>";
    }).join("");
  }
  if (!dlgCanShow(dialog)) {
    const lines = blockers.map((item) => (item.hint || "") + "：" + (item.count || 0) + " 条");
    window.alert(((err && err.message) || "该记录仍被引用") + "\n\n" + lines.join("\n"));
    return;
  }
  const ok = $("dlgBlockedOk");
  const close = () => { ok.removeEventListener("click", close); if (dialog.open) dialog.close(); };
  ok.addEventListener("click", close);
  if (!dialog.open) dialog.showModal();
}
async function api(path, options) {
  const init = Object.assign({ credentials: "same-origin" }, options || {});
  if (init.body && typeof init.body !== "string") {
    init.headers = Object.assign({ "Content-Type": "application/json" }, init.headers || {});
    init.body = JSON.stringify(init.body);
  }
  const response = await fetch(path, init);
  let payload = {};
  try { payload = await response.json(); } catch (e) { payload = { ok: false, error: response.statusText }; }
  if (!response.ok || !payload.ok) {
    const error = new Error(payload.error || ("HTTP " + response.status));
    error.status = response.status;
    /* 把结构化失败细节挂在 error 上，别只留 message。
       删除被引用时后端给的是 `{code:"FK_CONFLICT", blockers:[{hint,count,names,action}]}`，
       光有 message 就只能弹一串长文本，界面上无法逐条列出"哪张表、多少条、叫什么"。
       挂在 error 而不是返回值上：调用点全是 try/catch，改成返回值形状会漏改。 */
    error.data = payload.data;
    if (response.status === 401 && state.authed) {
      // 会话过期：统一回到登录页，不再只是弹个提示让人继续点
      state.authed = false;
      state.mustChangePassword = false;
      $("logoutBtn").style.display = "none";
      $("loginCard").hidden = false;
      $("pwChangeCard").hidden = true;
      resetAiDrawer();
      switchTab("login");
      toast(t("session_expired"), true);
    }
    throw error;
  }
  return payload.data;
}
function pad2(value) { return String(value).padStart(2, "0"); }
function fmtHourLabel(ts) {
  // 用本地字段，不要 toISOString()（那是 UTC）
  const moment = new Date(Number(ts) * 1000);
  return pad2(moment.getMonth() + 1) + "-" + pad2(moment.getDate()) + " " +
    pad2(moment.getHours()) + ":00";
}
function dayStart(dateText) {
  // 日切点可配（EMS_DAY_START_HOUR / EMS_TZ_OFFSET_HOURS → 后端 day_boundary_utc_hour）。
  // 公式必须与后端 `settings.day_floor` **同构**：((ts - b) // 86400) * 86400 + b。
  // 只加偏移（ts + b）拿到的是「随便某个时刻」，不是「落在 b 点上的日界」：
  // 取 b=22h、dateText=11-27，旧写法给 11-27 22:00Z，后端给 11-26 22:00Z，**正好差 86400 秒**。
  // b=0 时两者都退化到 UTC 午夜，所以这个错只在改过日切点的现场才暴露——而那时
  // 报表筛选窗会整体偏一天，导出的数看着正常、日期全错。
  if (!dateText) return "";
  const boundary = Number(state.dayBoundaryUtcHour) || 0;
  const utcMidnight = Math.floor(Date.parse(dateText + "T00:00:00Z") / 1000);
  const offset = boundary * 3600;
  return String(Math.floor((utcMidnight - offset) / 86400) * 86400 + offset);
}
function fmtTime(ts) {
  if (!ts) return "-";
  return new Date(Number(ts) * 1000).toLocaleString();
}
function fmtValue(value) {
  if (value === null || value === undefined || value === "") return "";
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return num.toLocaleString("en-US", { maximumFractionDigits: 2 });
}
/* 后端电量存毫度、电费存分；看板统一显示 kWh 与 元，避免现场自己除一百万 */
function fmtKwh(energyMilli) {
  const value = (Number(energyMilli) || 0) / 1000000;
  return value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
function fmtYuan(costCent) {
  const value = (Number(costCent) || 0) / 100;
  return value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
/* ===== 单位：取值口径的唯一入口 =====
   批次 3 那个缺陷（报表给 `—`、屏幕给漂亮总数，两边单测都绿）不是公式写错，而是
   同一条规则在这个文件里被写了三遍：判定「是否多单位」、分组小计、图表取数各一份。
   改一处漏两处，而每一处单看都是对的。所以**只有 `unitsOf()` 能回答「有哪些单位」**。
   口径必须与后端 `reports.ReportService._units()` 逐字一致：
     · 空串算一个独立的「未知单位」——**不丢弃**（丢弃会让「一条脏 category_id 的表 +
       一台真电表」被当成单单位，把量纲未知的量并进 kWh 求和，屏幕给出假总数）；
     · **不替换成占位符**（曾经的 `row.unit || "?"` 会让跨层守卫与后端集合对不上，
       还会把脏行渲染成 `? 12.30 ?`——在数据层做展示层兜底，下游判定跟着一起变）。
   前提：`schemas.py` 目前只放行 `unit="kWh"`，所以多单位只可能来自脏数据或直改库。
   0.2.2 放开该约束时（水/气），必须回来补规范化（kwh/KWh/度 归一）——**且只在比较处
   归一，分组仍按原始值**，否则 `kWh` 与 `KWh` 会被并成一组、显示名取第一个碰到的。 */
function unitsOf(rows) {
  return Array.from(new Set((rows || []).map((row) => row.unit || "")));
}
/* 显示名映射只出现在渲染那一行：分组键（数据）保留原始空串，展示层才翻成「未知单位」。
   兜底值只能出现在渲染那一行，不能出现在判定那一行。 */
function unitLabel(unit) {
  return unit === "" ? t("unit_unknown") : String(unit);
}
function emptyRow(colspan, titleKey, hintKey) {
  return '<tr><td colspan="' + colspan + '" class="empty-cell">' +
    '<div class="empty-state">' +
      '<div class="empty-title">' + esc(t(titleKey)) + "</div>" +
      (hintKey ? '<div class="empty-hint">' + esc(t(hintKey)) + "</div>" : "") +
    "</div></td></tr>";
}
function htmlTable(target, rows, columns, emptyTitleKey, emptyHintKey) {
  const head = "<table><thead><tr>" + columns.map((col) => "<th>" + esc(col) + "</th>").join("") + "</tr></thead><tbody>";
  const body = rows.length
    ? rows.map((row) => "<tr>" + columns.map((col) => "<td>" + esc(row[col]) + "</td>").join("") + "</tr>").join("")
    : emptyRow(columns.length, emptyTitleKey || "empty_report_title", emptyHintKey || "empty_report_hint");
  target.innerHTML = head + body + "</tbody></table>";
}
function esc(value) {
  return String(value == null ? "" : value).replace(/[&<>"']/g, (c) => (
    {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]
  ));
}

/* ===== i18n 应用与页签切换 ===== */
function applyI18n() {
  document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
  document.title = t("app_title");
  document.querySelectorAll("[data-i18n]").forEach((node) => { node.textContent = t(node.dataset.i18n); });
  document.querySelectorAll("[data-i18n-ph]").forEach((node) => { node.placeholder = t(node.dataset.i18nPh); });
  $("langBtn").textContent = state.lang === "zh" ? "EN" : "CN";
  renderModeBadge();
}
function renderModeBadge() {
  const badge = $("modeBadge");
  badge.textContent = state.mode;
  badge.className = "badge" + (state.mode === "live" ? " live" : "");
  $("loginModeHint").textContent = t("welcome") + ": " + state.mode;
}
/* ===== Hash 路由 =====
   为什么要它：现场报障时"我在配置页第三个表"这种描述没法复现，运维想直接发一条地址
   让人打开对应页；大屏机重启后也应该回到看板而不是停在登录页。
   地址形如 `#config`、`#workbench/qms`（子页签用第二段）。

   用 replaceState 而**不是** pushState：页签切换是同一页面内的视图变化，
   不是导航。堆进历史会让后退键要按十几次才退出系统；更麻烦的是配置页有未保存表单，
   后退回到它可能让人以为改动还在。hashchange 仍然监听——用户手改地址、
   点书签、或从外部链接进来都要生效。 */
const ROUTE_TABS = ["dashboard", "config", "report", "manual", "events", "workbench", "scada"];
const ROUTE_SUBS = ["control", "qms", "alert"];

function parseRoute() {
  const raw = String((window.location && window.location.hash) || "").replace(/^#\/?/, "");
  /* 这里刻意不写 `.filter(Boolean)`：`test_no_filter_boolean_on_units` 全文件禁它
     （本意是禁单位集合丢空串，但断言是全局的）。语义等价，换成显式判空。 */
  const parts = raw.split("/").filter((part) => part.length > 0);
  const tab = ROUTE_TABS.indexOf(parts[0]) >= 0 ? parts[0] : "";
  const sub = ROUTE_SUBS.indexOf(parts[1]) >= 0 ? parts[1] : "";
  return { tab: tab, sub: sub };
}

function writeRoute(tab, sub) {
  if (!window.history || !window.history.replaceState) return;
  /* login 不写进地址：登录前后的地址栏应该长得一样，
     否则退出登录会留下一个 `#login`，下次打开又直接落在登录页。 */
  const next = tab && tab !== "login"
    ? "#" + tab + (sub ? "/" + sub : "")
    : "#";
  if (window.location.hash === next) return;
  try { window.history.replaceState(null, "", next); } catch (e) { /* file:// 下会抛，忽略 */ }
}

/* 从地址还原视图。登录态由 loadSession 先确定，未登录一律落回登录页——
   否则 `#config` 这种直链会让人看到空表格，还以为是数据丢了。 */
function applyRoute() {
  const route = parseRoute();
  if (!state.authed) { switchTab("login"); return; }
  if (!route.tab) return;                       // 地址里没页签：保持 loadSession 的决定
  switchTab(route.tab, { fromRoute: true });
  if (route.tab === "workbench") wbTab(route.sub || wbCurrent, { fromRoute: true });
}

function switchTab(name, opts) {
  const options = opts || {};
  document.querySelectorAll(".tab").forEach((node) => node.classList.remove("active"));
  document.querySelectorAll("nav button").forEach((node) => node.classList.toggle("active", node.dataset.tab === name));
  const activeButton = document.querySelector("nav button.active");
  const activeKey = activeButton && activeButton.querySelector("[data-i18n]");
  if (activeKey && $("pageTitle")) $("pageTitle").textContent = t(activeKey.dataset.i18n);
  else if (name === "workbench" && $("pageTitle")) $("pageTitle").textContent = t("tab_workbench");
  const section = $("tab-" + name);
  if (section) section.classList.add("active");
  state.activeTab = name;
  if (!options.fromRoute) writeRoute(name, name === "workbench" ? wbCurrent : "");
  /* 自动刷新只服务看板页签。三层结构（详见 loadDashboard 上方注释）：
       · dashRefresh()     —— 手动入口，UI 挂它
       · autoRefreshTick() —— 自动入口，定时器调它
     切到别的页签立刻停表（不在看板外打接口）。**告警配置页签永不自动刷新**：
     那里有用户正在填、还没保存的表单，刷新会把输入冲掉——这是"刷新覆盖用户输入"的
     唯一防线，也是这一批最容易犯的错。 */
  if (name === "dashboard") { dashRefresh(); startAutoRefresh(); }
  else { stopAutoRefresh(); }
  /* 告警心跳只在配置页签走，离开就停：那是个纯本地的相对量重算，
     留在后台跑等于养一个没人看的 interval。三个离开路径都走 else 分支
     （切别的页签 / switchTab("login") / logout 后的回登录页），所以一处就够。 */
  if (name === "config") { startAlertHeart(); loadConfig(); loadAlertConfig(); }
  else { stopAlertHeart(); }
  if (name === "report") loadReport();
  if (name === "manual") loadManualPage();
  if (name === "events") loadEvents();
  /* 工作台：每次切进来都重拉当前子页签。控制记录与告警状态会被别处改动，
     留缓存会让人照着过期的审计记录判断现场状态。 */
  if (name === "workbench") wbEnter();
  if (name === "scada") {
    if (window.QecsScada && window.QecsScada.mount) {
      window.QecsScada.mount($("scada-root"), { lang: state.lang });
    }
  } else if (window.QecsScada && window.QecsScada.unmount) {
    window.QecsScada.unmount();
  }
}

/* ===== 控制工作台（原 dashboard/qecs.html 并入）=====
   为什么复用主看板的 `api()` / `esc()` / `$()` 而不搬 qecs.html 那套：
     · 主看板的 api() 自带 401 会话过期统一回登录页，qecs.html 的简化版没有——
       工作台全是**写操作**（下发 PLC 指令、结单），会话过期后静默失败比看板更危险；
     · 两者返回值形状一致（都返回 payload.data），调用点不用改；
     · esc() 实现逐字相同，重复定义只会在日后分叉。
   子页签容器是 `div.wb-nav` 而非 `<nav>`：一级页签的绑定走
   `document.querySelectorAll("nav button")`，挂进 <nav> 会被当成一级页签重复绑定。
   `??` 全文件一次都没用过，所以这里跟随文件约定写 `== null ?`。 */
let wbCurrent = "control";

function wbTab(name, opts) {
  const options = opts || {};
  wbCurrent = name;
  document.querySelectorAll("#tab-workbench .wb-panel").forEach((node) => {
    node.classList.toggle("active", node.id === "wb-" + name);
  });
  document.querySelectorAll("#tab-workbench .wb-btn").forEach((node) => {
    node.classList.toggle("active", node.dataset.wb === name);
  });
  /* 子页签也进地址（`#workbench/qms`），这样"批次页出问题了"可以直接发链接。
     仅当工作台是当前一级页签时才写，否则在别的页签里切子页签会把地址改掉。 */
  if (!options.fromRoute && state.activeTab === "workbench") writeRoute("workbench", name);
  if (name === "control") wbLoadLogs();
  if (name === "qms") wbLoadBatches();
  if (name === "alert") wbLoadAlerts();
}

/* 每次从侧栏切进工作台，重新拉当前子页签的数据：
   控制记录和告警状态都是会被人从别处改动的，留着上次的缓存会误导操作。 */
function wbEnter() { wbTab(wbCurrent); }

function wbTime(ts) { return ts ? new Date(ts * 1000).toLocaleString() : "-"; }

async function wbLoadLogs() {
  try {
    const rows = await api("/api/control/logs?limit=50");
    $("c-body").innerHTML = (rows || []).map((r) => {
      const cls = r.status === "SUCCESS" ? "ok" : (r.status === "PENDING" ? "warn" : "err");
      const readback = r.readback_value == null ? "-" : r.readback_value;
      return "<tr><td>" + wbTime(r.issued_at) + "</td><td>" + esc(r.operator) +
        "</td><td>#" + r.device_id + "/#" + r.point_id + "</td><td>" + esc(r.target_addr) +
        "</td><td>" + r.write_value + "</td><td>" + readback +
        '</td><td><span class="badge ' + cls + '">' + esc(r.status) + "</span></td><td>" +
        esc(r.error_msg || "OK") + "</td></tr>";
    }).join("") ||
      emptyRow(8, "empty_ctrl_title", "empty_ctrl_hint");
  } catch (e) { $("c-msg").textContent = "加载失败：" + e.message; }
}

async function wbWrite() {
  const deviceId = Number($("c-dev").value);
  const pointId = Number($("c-pt").value);
  const value = Number($("c-val").value);
  const operator = $("c-op").value.trim() || "admin";
  const msg = $("c-msg");
  if (!deviceId || !pointId || Number.isNaN(value)) {
    msg.textContent = "请完整填写设备 ID、点位 ID 与目标值";
    return;
  }
  /* 二次确认改用 <dialog>：文案能排版（设备/点位/目标值分行），
     红色确认键把"这是写 PLC"和普通保存区分开。
     ⚠️ 与 `confirm()` 的语义差异，写清楚免得以后有人以为是等价替换：
       · `confirm()` 同步阻塞主线程，模态期间连定时器都不跑；
       · `showModal()` + `await` 是异步的，模态期间别的 JS 仍能执行。
     对"用户确认后下发一条指令"这个场景两者等价——`await` 之后的代码只在
     resolve（点了确认）后才执行，取消走 `cancel` 事件同样 resolve(false)。
     真正的并发写风险（自动刷新、另一个页签同时下发）不归确认框管，
     那是后端幂等与互斥的事，别指望前端弹窗解决。 */
  const confirmed = await askConfirm({
    title: "高危操作二次确认",
    body: "确定向设备 #" + deviceId + " 的点位 #" + pointId + " 写入 " + value + " 吗？",
    okText: "确认下发", danger: true,
  });
  if (!confirmed) return;
  msg.textContent = "正在写入并等待 PLC 回读确认…";
  try {
    const data = await api("/api/control/write", { method: "POST",
      body: JSON.stringify({ device_id: deviceId, point_id: pointId, value: value, operator }) });
    msg.textContent = "执行成功：" + data.target_addr + " 回读值 = " + data.readback_value;
    wbLoadLogs();
  } catch (e) {
    msg.textContent = "控制失败：" + e.message;
    wbLoadLogs();
  }
}

async function wbLoadBatches() {
  try {
    const rows = await api("/api/qms/batches?limit=50");
    $("q-body").innerHTML = (rows || []).map((b) => {
      const cls = b.status === "COMPLETED" ? "ok" : (b.status === "RUNNING" ? "warn" : "err");
      const act = b.status === "RUNNING"
        ? '<button class="btn" type="button" data-finish="' + b.id + '">结单</button> '
        : "";
      const yieldPct = b.yield_rate_pct == null ? "-" : b.yield_rate_pct + "%";
      const kwh = b.energy_kwh == null ? "-" : b.energy_kwh;
      const unit = b.unit_energy_kwh == null ? "-" : b.unit_energy_kwh;
      return "<tr><td>" + esc(b.batch_no) + "</td><td>" + esc(b.product_code) +
        '</td><td><span class="badge ' + cls + '">' + esc(b.status) + "</span></td><td>" +
        b.actual_qty + "/" + b.defect_qty + "</td><td>" + yieldPct + "</td><td>" + kwh +
        "</td><td>" + unit + "</td><td>" + act +
        '<button class="btn ghost" type="button" data-curve="' + b.id + '">查看曲线</button></td></tr>';
    }).join("") ||
      emptyRow(8, "empty_batch_title", "empty_batch_hint");
    /* 行内按钮用 data-* + 事件委托，不写 onclick="wbFinishBatch(1)"：
       批次号来自接口，拼进 HTML 字符串再当代码执行等于把接口数据当代码跑。
       委托一次挂住，重渲染后仍然有效。 */
    $("q-body").querySelectorAll("[data-finish]").forEach((btn) => {
      btn.onclick = () => wbFinishBatch(Number(btn.dataset.finish));
    });
    $("q-body").querySelectorAll("[data-curve]").forEach((btn) => {
      btn.onclick = () => wbCurve(Number(btn.dataset.curve));
    });
  } catch (e) { $("q-msg").textContent = "加载失败：" + e.message; }
}

async function wbCreateBatch() {
  const msg = $("q-msg");
  const meterRaw = $("q-meter").value.trim();
  const payload = {
    batch_no: $("q-no").value.trim(),
    product_code: $("q-prod").value.trim(),
    node_id: Number($("q-node").value),
    meter_id: meterRaw ? Number(meterRaw) : null,
    plan_qty: Number($("q-plan").value || 0),
  };
  if (!payload.batch_no || !payload.product_code) {
    msg.textContent = "批次号与产品编码不能为空";
    return;
  }
  try {
    await api("/api/qms/batches", { method: "POST", body: JSON.stringify(payload) });
    msg.textContent = "批次 " + payload.batch_no + " 已开启";
    wbLoadBatches();
  } catch (e) { msg.textContent = "开启失败：" + e.message; }
}

async function wbFinishBatch(id) {
  /* 两个字段一次收齐，替掉原来连弹两次 prompt：
     原实现第一问取消就直接 return，第二问取消也 return，用户点错一次全白填。 */
  const values = await askInputs({
    title: "批次结单",
    fields: [
      { id: "actual", label: "实际总产量", value: "500", type: "number", min: 0 },
      { id: "defect", label: "不良品数量", value: "0", type: "number", min: 0 },
    ],
    okText: "确认结单",
  });
  if (!values) return;
  const actualQty = Number(values.actual);
  const defectQty = Number(values.defect);
  if (Number.isNaN(actualQty) || actualQty < 0 || Number.isNaN(defectQty) || defectQty < 0) {
    toast("产量与不良数必须是非负数字", true);
    return;
  }
  if (defectQty > actualQty) {
    /* 不良数大于总产量是录错，不是业务状态。拦在这里比让后端算出负良率好。 */
    toast("不良品数量不能大于实际总产量", true);
    return;
  }
  try {
    await api("/api/qms/batches/" + id + "/finish", { method: "POST",
      body: JSON.stringify({ actual_qty: actualQty, defect_qty: defectQty, status: "COMPLETED" }) });
    wbLoadBatches();
  } catch (e) { toast("结单失败：" + e.message, true); }
}

async function wbCurve(id) {
  const meta = $("q-cmeta"), box = $("q-cbox");
  meta.textContent = "正在加载工艺曲线…";
  try {
    const data = await api("/api/qms/batches/" + id + "/curve");
    const series = (data.series || []).filter((s) => s.samples && s.samples.length > 0)[0];
    if (!series) {
      meta.textContent = "批次 " + data.batch.batch_no + " 区间内暂无工艺采样点";
      box.innerHTML = "";
      return;
    }
    meta.textContent = "批次 " + data.batch.batch_no + " · " + series.name +
      " (" + (series.unit || "") + ")，共 " + series.samples.length + " 点";
    const vals = series.samples.map((p) => p.value);
    const minV = Math.min.apply(null, vals), maxV = Math.max.apply(null, vals);
    const span = (maxV - minV) || 1;
    const w = 600, h = 200, pad = 20;
    const pts = series.samples.map((p, i) =>
      (pad + (i / Math.max(1, series.samples.length - 1)) * (w - pad * 2)).toFixed(1) + "," +
      (h - pad - ((p.value - minV) / span) * (h - pad * 2)).toFixed(1)).join(" ");
    box.innerHTML = '<svg viewBox="0 0 ' + w + " " + h + '" width="100%" height="100%">' +
      '<polyline fill="none" stroke="var(--brand)" stroke-width="2" points="' + pts + '"/>' +
      '<text x="8" y="16" font-size="11" fill="var(--muted)">Max: ' + maxV.toFixed(2) + "</text>" +
      '<text x="8" y="' + (h - 4) + '" font-size="11" fill="var(--muted)">Min: ' +
      minV.toFixed(2) + "</text></svg>";
  } catch (e) { meta.textContent = "加载曲线失败：" + e.message; }
}

async function wbLoadAlerts() {
  try {
    const data = await api("/api/alert/state");
    const items = data.items || [];
    $("a-body").innerHTML = items.map((r) => {
      const cls = r.state === "firing" ? "err" : (r.state === "resolved" ? "warn" : "ok");
      const lastVal = r.last_value == null ? "-" : r.last_value;
      return "<tr><td>" + esc(r.rule_name || r.rule_id) + "</td><td>" + esc(r.target_key) +
        '</td><td><span class="badge ' + cls + '">' + esc(r.state) + "</span></td><td>" +
        esc(lastVal) + "</td><td>" + r.fire_count + " / " + r.suppressed_count + "</td><td>" +
        wbTime(r.updated_at) + "</td></tr>";
    }).join("") ||
      emptyRow(6, "empty_alert_state_title", "empty_alert_state_hint");
  } catch (e) { $("a-msg").textContent = "加载失败：" + e.message; }
}

/* ===== SVG 自绘图表 ===== */
function svgLine(target, points, label) {
  const width = 620, height = 260, pad = 42;
  if (points.length < 3) {
    target.innerHTML = '<text x="310" y="122" text-anchor="middle" fill="var(--muted)" font-size="12">' +
      esc(t("accumulating")) + "</text>" +
      '<text x="310" y="146" text-anchor="middle" fill="var(--muted)" font-size="10">' +
      esc(points.length ? points.length + " / 3" : "0 / 3") + "</text>";
    return;
  }
  const values = points.map((p) => Number(p.value) || 0);
  const max = Math.max.apply(null, values), min = Math.min.apply(null, values);
  const span = max - min || 1;
  const stepX = (width - 2 * pad) / Math.max(1, values.length - 1);
  const coords = values.map((v, i) => [pad + i * stepX, height - pad - ((v - min) / span) * (height - 2 * pad)]);
  let svg = '<rect width="100%" height="100%" fill="var(--surface)"/>';
  for (let grid = 1; grid <= 3; grid += 1) {
    const gridY = height - pad - ((height - 2 * pad) * grid) / 4;
    svg += '<line x1="' + pad + '" y1="' + gridY.toFixed(1) + '" x2="' + (width - pad) + '" y2="' + gridY.toFixed(1) +
           '" stroke="var(--line)" stroke-dasharray="3 5"/>';
  }
  svg += '<line x1="' + pad + '" y1="' + (height - pad) + '" x2="' + (width - pad) + '" y2="' + (height - pad) + '" stroke="var(--line-strong)"/>';
  svg += '<text x="6" y="20" fill="var(--muted)" font-size="11">' + esc(max.toFixed(0)) + "</text>";
  svg += '<text x="6" y="' + (height - pad) + '" fill="var(--muted)" font-size="11">' + esc(min.toFixed(0)) + "</text>";
  const linePoints = coords.map((c) => c[0].toFixed(1) + "," + c[1].toFixed(1)).join(" ");
  svg += '<defs><linearGradient id="areaFill" x1="0" y1="0" x2="0" y2="1">' +
         '<stop offset="0" stop-color="var(--brand)" stop-opacity="0.20"/>' +
         '<stop offset="1" stop-color="var(--brand)" stop-opacity="0"/></linearGradient></defs>';
  svg += '<polygon fill="url(#areaFill)" points="' + linePoints + " " +
         coords[coords.length - 1][0].toFixed(1) + "," + (height - pad) + " " +
         coords[0][0].toFixed(1) + "," + (height - pad) + '"/>';
  svg += '<polyline fill="none" stroke="var(--brand)" stroke-width="2" stroke-linejoin="round" points="' + linePoints + '"/>';
  coords.forEach((c, i) => {
    svg += '<circle cx="' + c[0].toFixed(1) + '" cy="' + c[1].toFixed(1) + '" r="2.5" fill="var(--brand)"><title>' + esc(points[i].label) + ": " + esc(points[i].value) + "</title></circle>";
    if (i === 0 || i === coords.length - 1 || i % Math.ceil(coords.length / 5) === 0) {
      svg += '<text x="' + c[0].toFixed(1) + '" y="' + (height - pad + 16) + '" text-anchor="middle" fill="var(--muted)" font-size="10">' + esc(points[i].label) + "</text>";
    }
  });
  svg += '<text x="' + (width - pad) + '" y="20" text-anchor="end" fill="var(--muted)" font-size="11">' + esc(label) + "</text>";
  target.innerHTML = svg;
}
function svgBars(target, items, label) {
  const width = 620, height = 260, pad = 42;
  if (!items.length) { target.innerHTML = '<text x="310" y="130" text-anchor="middle" fill="var(--muted)">' + esc(t("no_data")) + "</text>"; return; }
  const max = Math.max.apply(null, items.map((item) => item.value)) || 1;
  const slot = (width - 2 * pad) / items.length;
  let svg = '<rect width="100%" height="100%" fill="var(--surface)"/>';
  svg += '<line x1="' + pad + '" y1="' + (height - pad) + '" x2="' + (width - pad) + '" y2="' + (height - pad) + '" stroke="var(--line)"/>';
  items.forEach((item, i) => {
    const barHeight = (item.value / max) * (height - 2 * pad);
    const x = pad + i * slot + slot * 0.2;
    svg += '<rect x="' + x.toFixed(1) + '" y="' + (height - pad - barHeight).toFixed(1) + '" width="' + (slot * 0.6).toFixed(1) + '" height="' + barHeight.toFixed(1) + '" rx="4" fill="var(--brand)"><title>' + esc(item.label) + ": " + esc(item.value) + "</title></rect>";
    if (item.value > 0) {
      svg += '<text x="' + (x + slot * 0.3).toFixed(1) + '" y="' + (height - pad - barHeight - 7).toFixed(1) +
             '" text-anchor="middle" fill="var(--ink-2)" font-size="10">' + esc(item.value.toFixed(1)) + "</text>";
    }
    svg += '<text x="' + (x + slot * 0.3).toFixed(1) + '" y="' + (height - pad + 16) + '" text-anchor="middle" fill="var(--muted)" font-size="10">' + esc(item.label) + "</text>";
  });
  // 可选标注（多单位时写「仅 kWh 表」）：不传就一个字节都不多画，单单位图表输出不变
  if (label) {
    svg += '<text x="' + (width - pad) + '" y="20" text-anchor="end" fill="var(--muted)" font-size="11">' + esc(label) + "</text>";
  }
  target.innerHTML = svg;
}
/* 多单位时的卡片内小计：只在有内容时显示，单单位走同一个函数传空串（= 隐藏且清空），
   这样单单位布局与改造前完全一致，不会因为多了一个空 div 多出 7px 间距。 */
function showKpiSub(target, text) {
  target.textContent = text || "";
  target.classList.toggle("show", Boolean(text));
}
/* 图表留白的文字说明：用于「多单位且没有 kWh 行」——此时画空轴会让人以为没数据，
   实际是「这个轴上不该画 m³」。 */
function chartNotice(target, text) {
  target.innerHTML = '<rect width="100%" height="100%" fill="var(--surface)"/>' +
    '<text x="310" y="130" text-anchor="middle" fill="var(--muted)" font-size="12">' +
    esc(text) + "</text>";
}
function svgTable(target, rows, columns) {
  const width = 900, rowH = 26, colW = width / columns.length;
  const height = 34 + (rows.length + 1) * rowH;
  target.setAttribute("viewBox", "0 0 " + width + " " + Math.max(120, height));
  let svg = '<rect width="100%" height="100%" fill="var(--surface)"/>';
  columns.forEach((col, i) => {
    svg += '<rect x="' + (i * colW) + '" y="4" width="' + colW + '" height="' + rowH + '" fill="var(--brand)"/>';
    svg += '<text x="' + (i * colW + 8) + '" y="21" fill="var(--surface)" font-size="11">' + esc(col) + "</text>";
  });
  if (!rows.length) {
    svg += '<text x="450" y="90" text-anchor="middle" fill="var(--muted)">' + esc(t("no_data")) + "</text>";
  } else {
    rows.forEach((row, r) => {
      const y = 4 + (r + 1) * rowH;
      if (r % 2) svg += '<rect x="0" y="' + y + '" width="' + width + '" height="' + rowH + '" fill="var(--surface-2)"/>';
      columns.forEach((col, c) => {
        svg += '<text x="' + (c * colW + 8) + '" y="' + (y + 17) + '" fill="var(--ink)" font-size="11">' + esc(row[col]) + "</text>";
      });
    });
  }
  target.innerHTML = svg;
}

/* ===== 通用下拉框 ===== */
async function fillSelect(select, loader, includeAll, valueKey, textKey) {
  const items = await loader();
  select.innerHTML = "";
  if (includeAll) {
    const option = document.createElement("option");
    option.value = ""; option.textContent = ALL;
    select.appendChild(option);
  }
  items.forEach((item) => {
    const option = document.createElement("option");
    option.value = String(item[valueKey]); option.textContent = String(item[textKey]);
    select.appendChild(option);
  });
}
const nodesLoader = async () => (await api("/api/config/node")) || [];
const PURPOSE_LABEL_MAP = {
  production: "生产用电",
  process: "制程用电",
  hvac: "空调用电",
  lighting: "照明用电",
  total: "总表计量",
  other: "其他公用",
};
const purposesLoader = async () => [
  "production", "process", "hvac", "lighting", "total", "other",
].map((p) => ({ id: p, name: PURPOSE_LABEL_MAP[p] || p }));

/* ===== 登录 / 看板 ===== */
async function loadSession() {
  try {
    const session = await api("/api/session");
    state.authed = !!session.authenticated;
    state.mustChangePassword = !!session.must_change_password;
  } catch (e) { state.authed = false; }
  try {
    const mode = await api("/api/mode");
    state.mode = mode.data_mode || "simulate";
    // 日切点由后端给（默认本地 08:00 且可配），前端不要自己按 00:00 算
    state.todayStart = Number(mode.today_start) || 0;
    state.dayBoundaryUtcHour = Number(mode.day_boundary_utc_hour) || 0;
    $("modeSelect").value = state.mode;
  } catch (e) { state.mode = "simulate"; state.todayStart = 0; }
  renderModeBadge();
  $("logoutBtn").style.display = state.authed ? "" : "none";
  if (state.authed && state.mustChangePassword) {
    resetAiDrawer();
    switchTab("login");
    showPasswordChange();
    return;
  }
  $("loginCard").hidden = false;
  $("pwChangeCard").hidden = true;
  /* 已登录时由地址决定落在哪个页签（`#config` 直链要生效）；
     地址里没有页签才退回看板。未登录一律登录页，见 applyRoute。 */
  if (state.authed) {
    const route = parseRoute();
    switchTab(route.tab || "dashboard", { fromRoute: true });
    if (route.tab === "workbench") wbTab(route.sub || wbCurrent, { fromRoute: true });
    refreshAiStatus();
  } else {
    resetAiDrawer();
    switchTab("login");
  }
}
async function loadFilters() {
  await fillSelect($("dashNode"), nodesLoader, true, "id", "name");
  await fillSelect($("repNode"), nodesLoader, true, "id", "name");
  await fillSelect($("dashPurpose"), purposesLoader, true, "id", "name");
  await fillSelect($("repPurpose"), purposesLoader, true, "id", "name");
}
function showPasswordChange() {
  $("loginCard").hidden = true;
  $("pwChangeCard").hidden = false;
  ["pwOld", "pwNew", "pwConfirm"].forEach((id) => { $(id).value = ""; });
  $("pwOld").focus();
}
async function submitPasswordChange() {
  if ($("pwNew").value !== $("pwConfirm").value) { toast(t("pw_mismatch"), true); return; }
  try {
    await api("/api/password", { method: "POST", body: {
      old_password: $("pwOld").value, new_password: $("pwNew").value,
    }});
    state.authed = false; state.mustChangePassword = false;
    $("loginCard").hidden = false; $("pwChangeCard").hidden = true;
    toast(t("pw_changed"));
    switchTab("login");
  } catch (e) { toast(e.message, true); }
}
async function submitConfigPassword() {
  if ($("cpNew").value !== $("cpConfirm").value) { toast(t("pw_mismatch"), true); return; }
  try {
    await api("/api/password", { method: "POST", body: {
      old_password: $("cpOld").value, new_password: $("cpNew").value,
    }});
    state.authed = false; state.mustChangePassword = false;
    ["cpOld", "cpNew", "cpConfirm"].forEach((id) => { $(id).value = ""; });
    $("loginCard").hidden = false; $("pwChangeCard").hidden = true;
    toast(t("pw_changed"));
    switchTab("login");
  } catch (e) { toast(e.message, true); }
}
async function doLogin() {
  try {
    await api("/api/login", { method: "POST", body: { password: $("password").value } });
    // 顺序不能反：默认密码状态下后端对 /api/config/* 一律 403，
    // 先 loadFilters() 会让整段抛错、loadSession() 永不执行，用户被卡在登录页
    // 只能看到「登录失败: 请先修改默认密码」，必须手动刷新才看得到改密卡片。
    await loadSession();
    if (state.authed && !state.mustChangePassword) {
      await loadFilters();
      toast(t("welcome") + ": " + state.mode);
    }
  } catch (e) { toast(t("login_fail") + ": " + e.message, true); }
}
/* ===== 自动刷新（批次 4-2）：三层结构，缺一层就退回"靠每个调用点把参数写对" =====
     · loadDashboard(opts)  —— 内部实现，`silent` / `isAuto` **只在这里读**，一律 `=== true`
     · dashRefresh()        —— 手动入口，UI 只许挂它（`onclick` 上出现 loadDashboard 就是违规）
     · autoRefreshTick()    —— 自动入口，定时器只调它
   为什么非要分成三个函数：只靠参数区分时，「手动刷新被静默」这件事的防线就是"每一处调用
   都记得传 silent:false"，漏一处就中；分成两个命名入口之后，这种错在结构上不可能发生。
   布尔参数一律 `=== true`：`opts` 收到 MouseEvent 时 `opts.silent` 是 undefined，
   `=== true` 让它落回非静默；若写成真值判断 `if (!opts.silent)`，一次裸引用就变成
   「点刷新没反应」——不报错、不抛异常，最难查的那一类。两层防线都留着：命名入口防结构，
   `=== true` 防实参。 */
async function loadDashboard(opts = {}) {
  const silent = opts.silent === true;
  const isAuto = opts.isAuto === true;
  // 单飞锁：已有请求在飞就跳过本轮。跳过的是**这一轮**，不是"这一轮该做的事"——
  // 定时器在 finally 里无条件排下一轮（见 autoRefreshTick），所以被跳过的轮次
  // 下一轮就会补上，不需要额外的"补一次"标记。
  if (state.refreshing) return;
  if (!state.authed) { switchTab("login"); return; }
  state.refreshing = true;
  try {
    const node = $("dashNode").value, purpose = $("dashPurpose").value;
    const now = Math.floor(Date.now() / 1000);
    // 「今日」按后端日切点算；趋势看最近 48 小时。前端显式传时间窗，
    // 否则接口会退回自己的默认窗（3/90 天），KPI 就变成"全部历史求和"。
    const today = state.todayStart || (now - 86400);
    const query = (base, from, to) => base + "?from=" + from + "&to=" + to +
      (node ? "&node_id=" + node : "") + (purpose ? "&purpose=" + purpose : "");
    const [latest, hourly, daily] = await Promise.all([
      api("/api/latest"),
      api(query("/api/hourly", today - 86400, now)),
      api(query("/api/daily", today, now)),
    ]);
    state.latest = latest || []; state.hourly = hourly || []; state.daily = daily || [];
    const fmt = (value) => Number(value || 0).toLocaleString("en-US");
    // ---- 单位解耦（批次 3）----
    // daily 每行现在带 unit（来自 energy_category）。把 kWh 与 m³ 直接求和得到的是
    // 一个没有物理意义的数，而卡上那个数字看起来和正常值一模一样——比空着危险得多。
    // 单位集合只走 unitsOf()（口径与后端 _units() 一致），不要在这里再写一遍 map/filter：
    // 上一次就是三份实现里的一份用了 `.filter(Boolean)`，空串被丢掉，判定退化成单单位。
    const dailyUnits = unitsOf(state.daily);
    const mixedUnits = dailyUnits.length > 1;
    $("kpiPoints").textContent = fmt(state.latest.length);
    if (!mixedUnits) {
      // 单单位（含无数据）：表达式与改造前**逐字节相同**，这是这一批的硬指标
      $("kpiEnergy").textContent = fmtKwh(state.daily.reduce((sum, row) => sum + (Number(row.energy_wh) || 0), 0));
      $("kpiCost").textContent = fmtYuan(state.daily.reduce((sum, row) => sum + (Number(row.cost_cent) || 0), 0));
      showKpiSub($("kpiEnergySub"), "");
      showKpiSub($("kpiCostSub"), "");
    } else {
      // 多单位：主数字拒绝给一个会撒谎的合计，卡内按单位分开列。
      // 分组键用**原始 unit**（空串就是空串），显示名在这一层才翻译 —— 见 unitLabel()。
      $("kpiEnergy").textContent = "—";
      $("kpiCost").textContent = "—";
      const byUnit = {};
      state.daily.forEach((row) => {
        const key = row.unit || "";
        const entry = byUnit[key] || (byUnit[key] = { name: row.category_name || "", energy: 0, cost: 0 });
        entry.energy += Number(row.energy_wh) || 0;
        entry.cost += Number(row.cost_cent) || 0;
      });
      const unitKeys = Object.keys(byUnit);
      // 名字缺（分类被删的脏行）时用「未知单位」占名字位，单位位就不再写一遍，
      // 否则渲染成 `? 12.30 ?`——脏数据在屏幕上必须说得清。
      const cardLabel = (key) => byUnit[key].name || unitLabel(key);
      const unitSuffix = (key) => (byUnit[key].name ? " " + unitLabel(key) : "");
      showKpiSub($("kpiEnergySub"), unitKeys.map((key) =>
        cardLabel(key) + " " + fmtKwh(byUnit[key].energy) + unitSuffix(key)).join(" · "));
      showKpiSub($("kpiCostSub"), unitKeys.map((key) =>
        cardLabel(key) + " " + fmtYuan(byUnit[key].cost) + " 元").join(" · "));
    }
    $("kpiUpdate").textContent = fmtTime(state.latest.length ? state.latest[0].ts : 0);
    // 趋势与用途图只画一种量纲：多单位时只取 kWh 行并在图上标注「仅 kWh」，
    // 一行 kWh 都没有就清空图表并给文字说明（不要在一条 kWh 轴上混画 m³）。
    // 这里用字面量 "kWh" 比较是安全的：schemas 只放行 unit="kWh"，不存在 kwh/KWh/度。
    // 0.2.2 放开水/气约束时，这两处比较必须改走 normUnit()——只在比较处归一。
    const energyRows = mixedUnits
      ? state.daily.filter((row) => row.unit === "kWh")
      : state.daily;
    /* 折线图取 **hourly**、KPI 与用途图取 daily。两张表不是同一批行
       （hourly 近 48 小时、daily 只有今天），所以「要不要过滤」必须各自判。
       拿 daily 的 `mixedUnits` 去过滤 hourly 会出现这样一种**日常**情形：
       daily 全是 kWh、hourly 窗口里有一行 m³ → mixedUnits=false → hourly 不过滤 →
       m³ 的 energy_wh 被加进 hourlyMap 再 /1000000 画到写着「kWh」的纵轴上。
       屏幕上是一个看起来很正常的数字，但它是错的——比空图危险得多。
       判据写成「整列都是 kWh 才整列画」，而不是「混了才过滤」：纵轴写死是 kWh，
       所以**一行非 kWh 都不许画**，哪怕 hourly 只有那一种单位。
       `every` 对空数组返回 true → 空 hourly 走整列（仍是空），与改造前一致。 */
    const hourlyOnlyKwh = unitsOf(state.hourly).every((unit) => unit === "kWh");
    const hourlyRows = hourlyOnlyKwh
      ? state.hourly
      : state.hourly.filter((row) => row.unit === "kWh");
    if (!hourlyOnlyKwh && !hourlyRows.length) {
      chartNotice($("lineChart"), t("unit_only_kwh_empty"));
    }
    if (mixedUnits && !energyRows.length) {
      chartNotice($("barChart"), t("unit_only_kwh_empty"));
    }
    const hourlyMap = new Map();
    hourlyRows.forEach((row) => {
      const key = Number(row.hour_start);
      hourlyMap.set(key, (hourlyMap.get(key) || 0) + (Number(row.energy_wh) || 0));
    });
    const series = Array.from(hourlyMap.entries()).sort((a, b) => a[0] - b[0]).map(([ts, wh]) => ({
      // 必须用本地字段格式化：toISOString() 输出的是 UTC，UTC+8 现场会整体早 8 小时，
      // 和同一行的 fmtTime()/日报日期对不上，看着像「数据串到昨天去了」。
      label: fmtHourLabel(ts),
      value: wh / 1000000,
    }));
    if (hourlyOnlyKwh || hourlyRows.length) {
      svgLine($("lineChart"), series, hourlyOnlyKwh ? "kWh" : "kWh · " + t("unit_kwh_only"));
    }
    const byPurpose = {};
    energyRows.forEach((row) => {
      byPurpose[row.purpose || "other"] = (byPurpose[row.purpose || "other"] || 0) + (Number(row.energy_wh) || 0) / 1000000;
    });
    if (!(mixedUnits && !energyRows.length)) {
      svgBars($("barChart"), Object.keys(byPurpose).map((key) => ({ label: key, value: byPurpose[key] })),
        mixedUnits ? t("unit_kwh_only") : "");
    }
    const table = $("latestTable");
    table.innerHTML = "<thead><tr><th>ID</th><th>Name</th><th>Value</th><th>Unit</th><th>Quality</th><th>TS</th></tr></thead><tbody>" +
      (state.latest.length ? state.latest.slice(0, 100).map((row) =>
        "<tr><td>" + esc(row.point_id) + "</td><td>" + esc(row.name) + "</td><td>" + esc(fmtValue(row.value)) +
        "</td><td>" + esc(row.unit || "") + "</td><td>" + qualityTag(row.quality) + "</td><td>" + esc(fmtTime(row.ts)) + "</td></tr>"
      ).join("") : emptyRow(6, "empty_latest_title", "empty_latest_hint")) + "</tbody>";
    await loadDeviceLink();
    state.lastLoadedAt = Date.now();
    state.failStreak = 0;
    /* 停表之后又成功了：必须把表重新上起来，**不能只清标记**。
       只清 `autoStopped` 不上表的后果是「角标消失、『N 秒前』还在走、数据再也不更新」——
       正是这一批要消灭的静默死亡形态，只是换了个触发点（用户点一次刷新把它"治好了"）。
       自动成功时这里通常不进（`autoStopped` 已为假），所以不会重复排定时器。 */
    if (state.autoStopped) {
      state.autoStopped = false;
      if (state.activeTab === "dashboard" && state.authed) startAutoRefresh();
    }
    setFreshFailure(false);
    renderFreshness();
  } catch (e) {
    if (!silent) { toast(e.message, true); return; }
    // 自动刷新失败**静默**：弱网抖一下弹个红条，用户会去关机重启。
    // 只累加计数，连续满 MAX_AUTO_FAILURES 才停表并亮一个不刺眼的角标——一次。
    // `isAuto` 与 `silent` 是两个轴，不合并：将来若多一条「静默但非自动」的入口
    // （后台预热之类），它不该把自动刷新的失败计数推上去、把表停掉。
    if (isAuto) {
      state.failStreak += 1;
      if (state.failStreak >= MAX_AUTO_FAILURES) {
        state.autoStopped = true;
        stopAutoRefresh();
      }
    }
    setFreshFailure(true);
  } finally {
    state.refreshing = false;
  }
}

/* ---- 手动入口：UI 只挂这个 ---- */
function dashRefresh() {
  return loadDashboard({ silent: false, isAuto: false });
}

/* ---- 自动入口：定时器只调这个 ---- */
async function autoRefreshTick() {
  state.refreshTimer = 0;
  try {
    // 切走了 / 未登录 / 强制改密 / 已停表 → 本轮不刷。这些判断放在这里而不是只放在
    // switchTab 里，是因为定时器可能已经排上、在切走之后才醒过来。
    if (state.activeTab !== "dashboard" || !state.authed) return;
    if (state.mustChangePassword || state.autoStopped) return;
    if (document.visibilityState === "hidden") {
      // 不可见 → 跳过本轮，但**仍排下一轮**（见 finally）。停表就再也醒不过来。
      // 判据写 `=== "hidden"`（等价于 `!== "hidden"` 才继续），**绝不要写成
      // `=== "visible"`**：测试桩里没有 visibilityState 这个属性，取值是 undefined，
      // 按 `=== "visible"` 判会永远为假 → 自动刷新在测试里一次都不跑，
      // 而**这个 bug 在真浏览器里永远不出现**（那里永远是 "visible"/"hidden"）。
      // 这种"只在测试环境发作"的形态，下一个人看到只会以为测试写错了。
      // 不必在这里记「回来要补一次」：跳过的是这一轮，finally 里仍排下一轮，
      // 而 `visibilitychange` 回到可见时本来就是立刻重排一次（见监听处）。
      return;
    }
    await loadDashboard({ silent: true, isAuto: true });
  } finally {
    // 递归 setTimeout 而不是 setInterval：间隔从**上一次请求结束**开始算，
    // 弱网下不会同时挂 5 个请求、也不会乱序覆盖 state.daily。
    if (state.activeTab === "dashboard" && !state.autoStopped) scheduleNextRefresh();
  }
}

function scheduleNextRefresh() {
  if (state.refreshTimer) window.clearTimeout(state.refreshTimer);
  state.refreshTimer = window.setTimeout(autoRefreshTick, REFRESH_SEC * 1000);
}

function startAutoRefresh() {
  if (state.ageTimer) return;  // 已在跑：重复调用不叠加定时器、不叠加 ageTimer
  state.ageTimer = window.setInterval(renderFreshness, REFRESH_TICK_MS);
  scheduleNextRefresh();
}

function stopAutoRefresh() {
  if (state.refreshTimer) { window.clearTimeout(state.refreshTimer); state.refreshTimer = 0; }
  if (state.ageTimer) { window.clearInterval(state.ageTimer); state.ageTimer = 0; }
}

/* 「最后更新 N 秒前」纯本地重算，**不打接口**。
   它跟请求解耦：失败时也要继续走，否则"3 秒前"会冻在那儿——而时间冻住正是
   "刷新已经死了"的唯一可见信号，冻住等于把信号也弄没了。 */
function renderFreshness() {
  const target = $("dashFresh");
  if (!target || !state.lastLoadedAt) return;
  const seconds = Math.max(0, Math.round((Date.now() - state.lastLoadedAt) / 1000));
  target.textContent = seconds < 60
    ? t("updated_prefix") + seconds + t("fresh_seconds")
    : t("updated_prefix") + Math.round(seconds / 60) + t("fresh_minutes");
}

/* 「更新失败 / 自动刷新已停止」角标：不刺眼、不弹窗，但必须看得见。
   用 `style.display` 而不是 `hidden` 属性——`hidden` 靠 UA 的 `[hidden]{display:none}`，
   任何一条给 .chip 加 display 的规则都会让它失效，而那种失效表现为"角标一直在屏幕上"。 */
function setFreshFailure(failed) {
  const badge = $("dashFreshFail");
  if (!badge) return;
  badge.textContent = state.autoStopped ? t("auto_stopped") : t("update_failed");
  badge.style.display = failed ? "" : "none";
}
/* 质量码翻译成人话：0 正常 / 1 超时 / 2 越界（含负功率）/ 3 人工录入。
   直接显示数字时，现场看到的是一列 0/1/2，没人会把它和「这块表数据可信吗」联系起来。 */
function qualityTag(code) {
  const value = Number(code);
  if (value === 1) return '<span class="qtag warn">' + esc(t("q_timeout")) + "</span>";
  if (value === 2) return '<span class="qtag bad">' + esc(t("q_bad")) + "</span>";
  if (value === 3) return '<span class="qtag manual">' + esc(t("q_manual")) + "</span>";
  return '<span class="qtag">' + esc(t("q_ok")) + "</span>";
}
/* 设备链路：断电的设备在这里变成「断线」，而不是让看板停在几小时前的读数上装没事。 */
/* 一个设备状态的显示名 —— **唯一入口**，汇总行与圆点都只能走这里。
 *
 * 为什么必须是唯一入口：原先这两条渲染路径各写一遍，圆点有兜底
 * （判 `translated === labelKey`），汇总行是裸 `t("link_manual")`。于是删掉一个
 * `link_*` 键时，**同一屏上**汇总显示 `link_manual`、圆点显示 `人工录入`——
 * 同一份数据两条路径，改一处漏另一处。这就是批次 3 单位口径（`unitsOf()` 之前
 * 三份实现）那个病的原样复刻，方子也一样：只留一个入口，不要再补第二处兜底。
 *
 * 两个坑，都踩过：
 *  1. `t()` 未命中时返回**键名本身**（真值），所以 `t(...) || backendLabel` 是死代码。
 *     兜底只能判「是否未命中」（`translated !== key`），不能判真假。
 *  2. 汇总行的用词比圆点短一档：`link_never_n`「未连通」vs `link_never`「从未连通」。
 *     所以汇总先试 `_n`、再试原键，而不是硬编码"哪些 state 有 _n 变体"——
 *     那种清单每加一个 state 就要改一次，改漏就静默失效（本文件另一处
 *     `all_ok` 判据的注释里写过同一件事）。
 *
 * ⚠️ 验证 i18n 是否真的生效，**只能用 en**：`I18N.zh.link_manual` 与后端
 * `link.py LABELS["manual"]` 的值完全相同（都是「人工录入」），所以在中文界面下
 * "i18n 命中"和"回退到后端 label"长得一模一样。**用默认语言验，验的是巧合。**
 * 反过来，验证"兜底可达"要在 zh 下把键删掉——那时两者才会分开。
 */
function stateLabel(stateName, backendLabel, short) {
  const keys = short
    ? ["link_" + stateName + "_n", "link_" + stateName]
    : ["link_" + stateName];
  for (const key of keys) {
    const translated = t(key);
    if (translated !== key) return translated;
  }
  // 两套键都没命中 → 退回后端权威值（`link.py` 的 LABELS，随 API 下发），
  // 再不行才显示状态名本身（至少不是 `link_degraded` 这种键名）。
  return backendLabel || stateName;
}
async function loadDeviceLink() {
  const list = $("linkList");
  if (!state.authed || !list) return;
  try {
    const devices = await api("/api/devices/link") || [];
    const count = (stateName) => devices.filter((item) => item.state === stateName).length;
    if (!devices.length) {
      list.innerHTML = '<span class="muted">' + esc(t("link_empty")) + "</span>";
      $("linkSummary").textContent = "0";
      $("linkHint").hidden = true;
      return;
    }
    const offline = count("offline");
    const never = count("never");
    const demo = count("demo");
    const disabled = count("disabled");
    const manual = count("manual");
    /* 汇总行只需要一个 state 的名字，手上却只有计数、没有"某一台设备"。
       后端 label 是随每台设备下发的（同一 state 的 label 相同），取第一台当代表即可；
       一台都没有就给空串，`stateLabel()` 会退回 i18n 命中值或状态名。 */
    const backendLabel = (stateName) => {
      const sample = devices.find((item) => item.state === stateName);
      return sample && sample.label ? sample.label : "";
    };
    // 汇总必须把**每一个** state 都数进来。漏掉 disabled/manual 的后果不是「显示不清」，
    // 是统计口径丢了：50 台 protocol='manual' + 1 台在线会显示「全部在线」，
    // 而下面圆点里躺着 50 个灰点——两种信息互相打脸，用户只会认为汇总坏了。
    // 显示名一律走 `stateLabel()`：汇总行与圆点**只许有这一个入口**（见函数注释）。
    // 第三参 `true` = 汇总措辞（offline/never 在汇总里用短一档的词）。
    const parts = [stateLabel("online", backendLabel("online"), true) + " " + count("online")];
    if (offline) parts.push(stateLabel("offline", backendLabel("offline"), true) + " " + offline);
    if (never) parts.push(stateLabel("never", backendLabel("never"), true) + " " + never);
    if (disabled) parts.push(stateLabel("disabled", backendLabel("disabled"), true) + " " + disabled);
    if (manual) parts.push(stateLabel("manual", backendLabel("manual"), true) + " " + manual);
    if (demo) parts.push(stateLabel("demo", backendLabel("demo"), true) + " " + demo);
    // 「全部在线」的判据是 devices.length，不是「上面几个计数都为 0」——
    // 后者每加一个 state 就会悄悄失效一次，这次漏 disabled/manual 就是这么发生的。
    $("linkSummary").textContent = count("online") === devices.length
      ? t("link_all_ok") : parts.join(" · ");
    // 只有真的在采集的设备才谈「多久没数据」：演示/人工/停用的设备显示 stale 是噪音
    const timed = new Set(["online", "offline"]);
    list.innerHTML = devices.map((item) => {
      // 圆点与汇总行**同一个入口**——两处各写一遍就是批次 3 单位口径那个病的复刻。
      const label = stateLabel(item.state, item.label);
      const stale = timed.has(item.state) && item.stale_sec !== null && item.stale_sec !== undefined
        ? " · " + Math.round(item.stale_sec / 60) + "m" : "";
      const title = item.last_error ? esc(item.last_error) : esc(label);
      return '<span class="link-item ' + esc(item.state) + '" title="' + title + '">' +
        '<span class="link-dot"></span>' +
        '<span class="link-name">' + esc(item.name || ("#" + item.device_id)) + "</span>" +
        '<span class="link-state">' + esc(label) + esc(stale) + "</span></span>";
    }).join("");
    $("linkHint").hidden = !(offline || never);
    $("linkHint").textContent = offline || never ? t("link_hint") : "";
  } catch (e) { /* 链路状态查不到不该把整个看板打红 */ }
}

/* ===== 配置 ===== */
const RESOURCES = ["node", "device", "point", "energy_category", "meter", "meter_point", "tariff"];
const FIELDS = {
  node: ["name", "parent_id", "kind", "sort_order", "is_active", "remark"],
  device: ["name", "node_id", "protocol", "host", "port", "parity", "timeout_ms", "retry", "poll_interval", "is_enabled", "remark"],
  point: ["name", "device_id", "slave_id", "func_code", "reg_offset", "reg_count", "data_type", "byte_order", "scale", "offset_const", "min_val", "max_val", "unit", "is_enabled", "remark"],
  energy_category: ["name", "unit"],
  meter: ["name", "node_id", "category_id", "purpose", "is_counted", "is_enabled", "shutdown_power_w", "max_reading_kwh", "remark"],
  meter_point: ["meter_id", "point_id", "role"],
  tariff: ["name", "price_cent", "start_hour", "end_hour", "is_default"]
};
const INT_FIELDS = new Set(["parent_id", "node_id", "category_id", "meter_id", "point_id", "port", "timeout_ms", "retry", "poll_interval", "slave_id", "func_code", "reg_offset", "reg_count", "sort_order", "is_active", "is_enabled", "is_counted", "price_cent", "start_hour", "end_hour", "is_default"]);
const FLOAT_FIELDS = new Set(["scale", "offset_const", "min_val", "max_val", "shutdown_power_w", "max_reading_kwh"]);
function selectOptions(field) {
  const map = {
    protocol: ["modbus_tcp", "modbus_rtu_tcp", "modbus_rtu_serial", "manual"],
    kind: ["area", "line", "room", "device_area"],
    data_type: ["u16", "s16", "u32", "s32", "f32", "u64"],
    byte_order: ["ABCD", "CDAB", "BADC", "DCBA"],
    purpose: ["total", "production", "hvac", "lighting", "other"],
    role: ["reading", "power"]
  };
  return map[field] || null;
}
function buildForm(resource, record) {
  const form = $("cfgForm");
  form.innerHTML = "";
  (FIELDS[resource] || []).forEach((field) => {
    const label = document.createElement("label");
    label.textContent = field;
    let input;
    const options = selectOptions(field);
    if (options) {
      input = document.createElement("select");
      options.forEach((option) => {
        const item = document.createElement("option");
        item.value = option; item.textContent = option;
        input.appendChild(item);
      });
    } else {
      input = document.createElement("input");
      input.type = (field === "remark") ? "text" : "text";
    }
    input.dataset.field = field;
    const value = record && record[field] !== undefined && record[field] !== null ? record[field] : "";
    input.value = String(value);
    label.appendChild(input);
    form.appendChild(label);
  });
}
function readForm(resource) {
  const body = {};
  $("cfgForm").querySelectorAll("[data-field]").forEach((input) => {
    const field = input.dataset.field, raw = input.value.trim();
    if (INT_FIELDS.has(field)) body[field] = raw === "" ? null : Number.parseInt(raw, 10);
    else if (FLOAT_FIELDS.has(field)) body[field] = raw === "" ? null : Number.parseFloat(raw);
    else body[field] = raw === "" ? null : raw;
  });
  return body;
}
async function loadConfig() {
  if (!state.authed) { switchTab("login"); return; }
  const select = $("cfgResource");
  if (!select.options.length) {
    RESOURCES.forEach((name) => {
      const option = document.createElement("option");
      option.value = name; option.textContent = name;
      select.appendChild(option);
    });
  }
  const resource = select.value || RESOURCES[0];
  select.value = resource;
  try {
    const rows = await api("/api/config/" + resource);
    const table = $("cfgTable");
    const columns = FIELDS[resource] || [];
    table.innerHTML = "<thead><tr><th>id</th>" + columns.map((c) => "<th>" + esc(c) + "</th>").join("") + "<th>op</th></tr></thead><tbody>" +
      (rows.length ? rows.map((row) => "<tr><td>" + esc(row.id) + "</td>" +
        columns.map((c) => "<td>" + esc(row[c]) + "</td>").join("") +
        '<td><button class="ghost small" data-edit="' + esc(row.id) + '">' + esc(t("edit")) + '</button> ' +
        '<button class="ghost small danger" data-del="' + esc(row.id) + '">' + esc(t("delete")) + "</button></td></tr>").join("")
        : emptyRow(columns.length + 2, "empty_cfg_title", "empty_cfg_hint")) + "</tbody>";
    table.querySelectorAll("[data-edit]").forEach((button) => button.onclick = () => {
      const record = rows.find((row) => String(row.id) === button.dataset.edit);
      state.editing[resource] = record.id;
      buildForm(resource, record);
    });
    table.querySelectorAll("[data-del]").forEach((button) => button.onclick = async () => {
      /* 删除走 <dialog> 而不是 confirm()：被引用时后端返回结构化 blockers，
         要逐条列出来（showBlockers），confirm 装不下这个信息。 */
      const confirmed = await askConfirm({
        title: t("confirm_delete"), body: "", okText: t("delete") || "删除", danger: true,
      });
      if (!confirmed) return;
      try { await api("/api/config/" + resource + "/" + button.dataset.del, { method: "DELETE" });
            state.editing[resource] = null; buildForm(resource, null); await loadConfig(); toast(t("saved")); }
      catch (e) {
        if (e.data && e.data.code === "FK_CONFLICT") showBlockers(e);
        else toast(e.message, true);
      }
    });
    if (!state.editing[resource]) buildForm(resource, null);
    await fillSelect($("trialPoint"), async () => await api("/api/config/point"), false, "id", "name");
  } catch (e) { toast(e.message, true); }
}
async function saveConfig() {
  const resource = $("cfgResource").value || RESOURCES[0];
  const body = readForm(resource);
  const id = state.editing[resource];
  try {
    if (id) await api("/api/config/" + resource + "/" + id, { method: "PUT", body: body });
    else await api("/api/config/" + resource, { method: "POST", body: body });
    state.editing[resource] = null;
    buildForm(resource, null);
    await loadConfig();
    toast(t("saved"));
  } catch (e) { toast(e.message, true); }
}

/* ===== 告警配置区（批次 4-4）=====

   三组容易混的判读，写在这里免得下一个人重新踩：

   · 通道「未配置」≠ 通道「坏了」。前者是 EMS_ALERT_WEBHOOK 没设（规则照常评估、
     只是没有出口），后者是配了但发不出去。两者的处置完全不同。
   · 引擎「停更」≠ 引擎「卡死」。停更且 event_log 无 ALERT_EVAL_FAIL 才是卡死；
     停更但持续有 ALERT_EVAL_FAIL 是「在跑、每轮都失败」。只按前者提示会把后者误报成
     卡死，现场照着「重启服务」折腾半天。
   · 心跳必须显示成相对量（「12 秒前」），不能显示裸时间戳：1767229215 要人自己减一次
     才知道是刚才还是十分钟前，而现场不会算——**而那正好是「看起来一切正常」的那段区间**。

   本区**永不自动刷新**（自动刷新只挂在看板页签上）：这里有用户填了一半、还没保存的
   表单，刷新会把输入冲掉。心跳的相对量由独立 timer 重算，不依赖数据请求——
   数据拉失败时它也要继续走，否则「3 秒前」会冻在那儿，而冻住的时间正是最像正常的一种坏。 */

/* 心跳「停更」的显示阈值（秒）。**这是显示阈值，不是判据**：
   判据是「停更 + event_log 有没有 ALERT_EVAL_FAIL」，前端看不到 event_log，
   所以这里只负责「看起来不太对」，把判断留给运维。
   取 180 是因为 ALERT_TICK_SEC 默认 30，三分钟已是它的 6 倍，足够排除一次抖动。 */
const ALERT_STALE_SEC = 180;

const ALERT_RULE_TYPES = ["device_offline", "power_anomaly", "settle_missing", "collect_fail"];
const ALERT_SEVERITIES = ["info", "warn", "error"];
/* 这三个是「至多填一列」的目标维度；留空 = 全局规则（settle_missing 只能全局）。 */
const ALERT_INT_FIELDS = new Set(["device_id", "meter_id", "point_id", "suppress_sec", "notify_recovery"]);

function buildAlertForm(rule) {
  const form = $("alertForm");
  if (!form) return;
  const cur = rule || {};
  const rows = [
    ["rule_type", t("alert_rule_type"),
      '<select data-af="rule_type">' +
      ALERT_RULE_TYPES.map((value) => '<option value="' + value + '"' +
        ((cur.rule_type || "device_offline") === value ? " selected" : "") + ">" +
        esc(t("rt_" + value)) + "</option>").join("") + "</select>"],
    ["name", t("alert_rule_name"),
      '<input data-af="name" type="text" value="' + esc(cur.name || "") + '">'],
    ["severity", t("alert_severity"),
      '<select data-af="severity">' +
      ALERT_SEVERITIES.map((value) => '<option value="' + value + '"' +
        ((cur.severity || "warn") === value ? " selected" : "") + ">" +
        esc(t("sev_" + value)) + "</option>").join("") + "</select>"],
    ["target", t("alert_target"),
      '<div class="row" style="margin:0;gap:6px">' +
      ["device_id", "meter_id", "point_id"].map((field) =>
        '<input data-af="' + field + '" type="number" min="1" style="width:88px" placeholder="' +
        field.replace("_id", "") + '" value="' + (cur[field] === null || cur[field] === undefined ? "" : esc(cur[field])) + '">'
      ).join("") + "</div>"],
    ["suppress_sec", t("alert_suppress"),
      '<input data-af="suppress_sec" type="number" min="0" value="' +
      (cur.suppress_sec === null || cur.suppress_sec === undefined ? "1800" : esc(cur.suppress_sec)) + '">'],
    ["notify_recovery", t("alert_recovery"),
      '<select data-af="notify_recovery">' +
      '<option value="1"' + (Number(cur.notify_recovery === undefined ? 1 : cur.notify_recovery) ? " selected" : "") + ">" + esc(t("yes")) + "</option>" +
      '<option value="0"' + (Number(cur.notify_recovery === undefined ? 1 : cur.notify_recovery) ? "" : " selected") + ">" + esc(t("no")) + "</option></select>"],
    ["is_enabled", t("alert_enabled"),
      '<select data-af="is_enabled">' +
      '<option value="1"' + (Number(cur.is_enabled === undefined ? 1 : cur.is_enabled) ? " selected" : "") + ">" + esc(t("alert_enabled")) + "</option>" +
      '<option value="0"' + (Number(cur.is_enabled === undefined ? 1 : cur.is_enabled) ? "" : " selected") + ">" + esc(t("alert_disabled")) + "</option></select>"]
  ];
  form.innerHTML = rows.map(([field, label, control]) =>
    '<label data-afl="' + field + '"><span>' + esc(label) + "</span>" + control + "</label>").join("");
}

function readAlertForm() {
  const body = {};
  $("alertForm").querySelectorAll("[data-af]").forEach((input) => {
    const field = input.dataset.af;
    const raw = String(input.value).trim();
    if (ALERT_INT_FIELDS.has(field)) body[field] = raw === "" ? null : Number.parseInt(raw, 10);
    else body[field] = raw === "" ? null : raw;
  });
  return body;
}

/* 心跳的相对量重算。**只读 state.alertLastEval，不打接口**——
   跟数据请求解耦，请求失败时它仍然要走。 */
function renderAlertHeartbeat() {
  const node = $("alertHeartbeat");
  if (!node) return;
  const ts = Number(state.alertLastEval) || 0;
  if (!ts) { node.textContent = t("alert_heartbeat_never"); return; }
  const age = Math.max(0, Math.floor(Date.now() / 1000) - ts);
  const ageText = age < 60
    ? age + t("fresh_seconds")
    : Math.floor(age / 60) + t("fresh_minutes");
  if (age >= ALERT_STALE_SEC) {
    node.textContent = t("alert_heartbeat_stale") + ageText + t("alert_heartbeat_stale_hint");
  } else {
    node.textContent = t("alert_heartbeat_ok") + ageText;
  }
}

function startAlertHeart() {
  if (state.alertHeartTimer) return;
  renderAlertHeartbeat();
  state.alertHeartTimer = window.setInterval(renderAlertHeartbeat, REFRESH_TICK_MS);
}

function stopAlertHeart() {
  if (state.alertHeartTimer) {
    window.clearInterval(state.alertHeartTimer);
    state.alertHeartTimer = 0;
  }
}

async function loadAlertConfig() {
  if (!state.authed) return;
  try {
    /* 两个接口一起打：规则列表带主数据，state 带「有几条在响 + 通道 + 引擎心跳」。
       渠道状态只能从 state 拿到（rules 里没有），所以不能只打一个。 */
    const [rulesData, stateData] = await Promise.all([
      api("/api/alert/rules"),
      api("/api/alert/state")
    ]);
    const rules = (rulesData && rulesData.items) || [];
    const warnings = (rulesData && rulesData.warnings) || [];
    const live = stateData || {};

    /* 顶层提示。**判据只有一套**：只看 warnings.length——后端保证无提示时是 `[]`
       而不是省略键。曾经两套判据（length 与 key in data）并存，结果是某类提示
       永远不显示，且只在特定数据组合下复现。 */
    const banner = $("alertBanner");
    if (banner) {
      if (warnings.length) { banner.hidden = false; banner.textContent = warnings.join("；"); }
      else { banner.hidden = true; banner.textContent = ""; }
    }

    /* 通道：显示「已配置 / 未配置」，**绝不显示地址**——那个地址带 key=，
       截图发群里就等于把机器人凭据发出去。 */
    const channel = live.channel || {};
    const channelNode = $("alertChannel");
    if (channelNode) {
      const firing = Number(live.firing) || 0;
      const channelText = channel.configured ? t("alert_channel_ok") : t("alert_channel_missing");
      channelNode.textContent = channelText + (firing ? "　·　" + t("alert_state_firing") + " " + firing : "");
    }

    /* 心跳的**数值**存进 state，渲染交给 renderAlertHeartbeat()。
       不在这里拼字符串：这个函数只在拉到数据时跑一次，而相对量要每秒自己走。 */
    state.alertLastEval = Number((live.engine || {}).last_evaluated_at) || 0;
    renderAlertHeartbeat();

    await renderAlertRuleTable(rules);
  } catch (e) { toast(e.message, true); }
}

async function renderAlertRuleTable(rules) {
  const table = $("alertRuleTable");
  if (!table) return;
  const head = "<thead><tr><th>id</th><th>" + esc(t("alert_col_rule")) + "</th><th>" +
    esc(t("alert_severity")) + "</th><th>" + esc(t("alert_col_target")) + "</th><th>" +
    esc(t("alert_col_state")) + "</th><th>op</th></tr></thead>";
  if (!rules.length) {
    table.innerHTML = head + "<tbody>" + emptyRow(6, "alert_no_rules", "alert_no_rules_hint") + "</tbody>";
    return;
  }
  const targetOf = (row) => {
    if (row.device_id) return "device " + row.device_id;
    if (row.meter_id) return "meter " + row.meter_id;
    if (row.point_id) return "point " + row.point_id;
    return "global";
  };
  table.innerHTML = head + "<tbody>" + rules.map((row) => {
    const enabled = Number(row.is_enabled) === 1;
    return "<tr><td>" + esc(row.id) + "</td>" +
      "<td>" + esc(t("rt_" + row.rule_type)) + " · " + esc(row.name) + "</td>" +
      "<td>" + esc(t("sev_" + row.severity)) + "</td>" +
      "<td>" + esc(targetOf(row)) + "</td>" +
      "<td>" + esc(enabled ? t("alert_enabled") : t("alert_disabled")) + "</td>" +
      '<td><button class="ghost small" data-aedit="' + esc(row.id) + '">' + esc(t("edit")) + "</button> " +
      '<button class="ghost small" data-atoggle="' + esc(row.id) + '" data-on="' + (enabled ? "0" : "1") + '">' +
      esc(enabled ? t("alert_disabled") : t("alert_enabled")) + "</button> " +
      '<button class="ghost small danger" data-adel="' + esc(row.id) + '">' + esc(t("delete")) + "</button></td></tr>";
  }).join("") + "</tbody>";

  table.querySelectorAll("[data-aedit]").forEach((button) => button.onclick = () => {
    const row = rules.find((item) => String(item.id) === button.dataset.aedit);
    if (!row) return;
    state.alertEditing = row.id;
    buildAlertForm(row);
  });
  table.querySelectorAll("[data-atoggle]").forEach((button) => button.onclick = async () => {
    const row = rules.find((item) => String(item.id) === button.dataset.atoggle);
    if (!row) return;
    try {
      /* PUT 走「合并后整体校验」，但 `rule_type` 与 `name` 在请求模型里没有默认值，
         所以必须连它们一起带上——只发 `{is_enabled}` 会被 422 挡回来。 */
      await api("/api/alert/rules/" + button.dataset.atoggle, {
        method: "PUT",
        body: { rule_type: row.rule_type, name: row.name, is_enabled: Number(button.dataset.on) }
      });
      await loadAlertConfig();
      toast(t("saved"));
    } catch (e) { toast(e.message, true); }
  });
  table.querySelectorAll("[data-adel]").forEach((button) => button.onclick = async () => {
    const confirmed = await askConfirm({
      title: t("confirm_delete"), body: "", okText: t("delete") || "删除", danger: true,
    });
    if (!confirmed) return;
    try {
      await api("/api/alert/rules/" + button.dataset.adel, { method: "DELETE" });
      state.alertEditing = null;
      buildAlertForm(null);
      await loadAlertConfig();
      toast(t("saved"));
    } catch (e) {
      if (e.data && e.data.code === "FK_CONFLICT") showBlockers(e);
      else toast(e.message, true);
    }
  });
}

async function saveAlertRule() {
  const body = readAlertForm();
  const id = state.alertEditing;
  try {
    if (id) await api("/api/alert/rules/" + id, { method: "PUT", body: body });
    else await api("/api/alert/rules", { method: "POST", body: body });
    state.alertEditing = null;
    buildAlertForm(null);
    await loadAlertConfig();
    toast(t("saved"));
  } catch (e) { toast(e.message, true); }
}

async function testAlert() {
  const node = $("alertTestResult");
  if (node) { node.hidden = false; node.textContent = t("alert_test_sending"); }
  try {
    /* 三个坑（架构文档 §2.5）：
       ① 字段在 data 里，外面有统一信封——写成 resp.delivered 拿到的是 undefined；
       ② **发送失败也是 HTTP 200**，只能看 data.delivered，不能看状态码；
       ③ /test 不动 notify_fail_count，所以能放心多点几次，不污染看板统计。 */
    const data = await api("/api/alert/test", { method: "POST" });
    const delivered = !!(data && data.delivered);
    const elapsed = data && data.elapsed_ms !== undefined ? "（" + data.elapsed_ms + "ms）" : "";
    const text = (delivered ? t("alert_test_ok") : t("alert_test_fail")) + elapsed +
      (data && data.error ? "：" + data.error : "");
    if (node) node.textContent = text;
    toast(text, !delivered);
  } catch (e) {
    /* 未配置通道时后端回 400 + 明确文案（不是 500）：那是现场最常见的问题，
       直接展示后端那句话，不要另写一句。 */
    if (node) node.textContent = t("alert_test_fail") + "：" + e.message;
    toast(e.message, true);
  }
}
async function trialRead() {
  const id = $("trialPoint").value;
  if (!id) { toast(t("select_point"), true); return; }
  try {
    const result = await api("/api/point/" + id + "/read", { method: "POST" });
    $("trialResult").textContent = JSON.stringify(result, null, 2);
  } catch (e) { $("trialResult").textContent = t("trial_fail") + ": " + e.message; toast(e.message, true); }
}
async function doSwitchMode() {
  try {
    const result = await api("/api/mode/switch", { method: "POST", body: { data_mode: $("modeSelect").value } });
    state.mode = result.data_mode;
    renderModeBadge();
    toast(t("restart_hint"));
  } catch (e) { toast(e.message, true); }
}

/* ===== 报表 ===== */
function reportQuery() {
  const params = [];
  const node = $("repNode").value, purpose = $("repPurpose").value;
  if ($("repFrom").value) params.push("from=" + dayStart($("repFrom").value));
  if ($("repTo").value) params.push("to=" + dayStart($("repTo").value));
  if (node) params.push("node_id=" + node);
  if (purpose) params.push("purpose=" + encodeURIComponent(purpose));
  return params.join("&");
}
async function loadReport() {
  if (!state.authed) { switchTab("login"); return; }
  const kind = $("repKind").value;
  const query = reportQuery();
  if (window.QecsReportTree && typeof window.QecsReportTree.render === "function") {
    try {
      const hierarchy = await api(
        "/api/report/hierarchy?kind=" + encodeURIComponent(kind) + (query ? "&" + query : "")
      );
      window.QecsReportTree.render($("repPreview"), hierarchy, { kind });
      $("repHint").textContent = t("rep_coverage_hint");
      return;
    } catch (e) {
      // 层级接口异常时优雅回退至原平铺报表渲染
    }
  }
  try {
    const rows = await api("/api/" + kind + (query ? "?" + query : ""));
    // 覆盖小时 / 停机小时：日汇总才有这两个字段（周/月是从 daily 二次聚合的，
    // 没有「小时」概念，导出报表里也是留空而不是补 24——否则看起来像数据齐全）。
    // 这两列的意义是解释「这天只有 3 小时数据，为什么已经定稿了」。
    const isDaily = kind === "daily";
    const columns = [t("rep_period"), t("rep_meter"), t("rep_purpose_col"), t("rep_node"),
                     t("rep_energy"), t("rep_cost"), t("rep_covered"), t("rep_shutdown"),
                     t("rep_final")];
    const cell = (row, key) => (
      isDaily && row[key] !== null && row[key] !== undefined ? String(row[key]) : "—"
    );
    const display = rows.map((row) => {
      const item = {};
      item[columns[0]] = fmtTime(row.period_start || row.day_start).slice(0, 16);
      item[columns[1]] = row.meter_name || "";
      item[columns[2]] = PURPOSE_LABEL_MAP[row.purpose] || row.purpose || "";
      item[columns[3]] = row.node_name || "";
      item[columns[4]] = fmtKwh(row.energy_wh);
      item[columns[5]] = fmtYuan(row.cost_cent);
      item[columns[6]] = cell(row, "covered_hours");
      item[columns[7]] = cell(row, "shutdown_hours");
      item[columns[8]] = Number(row.is_final) === 1 ? t("yes") : t("no");
      return item;
    });
    htmlTable($("repPreview"), display, columns);
    $("repHint").textContent = t("rep_coverage_hint");
  } catch (e) { toast(e.message, true); }
}
async function exportReport(fmt) {
  const kind = $("repKind").value;
  const query = reportQuery();
  const params = ["kind=" + kind, "fmt=" + fmt];
  if (query) params.push(query);
  try {
    const response = await fetch("/api/report/export?" + params.join("&"), { credentials: "same-origin" });
    if (!response.ok) {
      let body = {}; try { body = await response.json(); } catch (e) {}
      throw new Error(body.error || ("HTTP " + response.status));
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "energy-" + kind + "." + fmt;
    document.body.appendChild(anchor); anchor.click(); document.body.removeChild(anchor);
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (e) { toast(e.message, true); }
}

/* ===== 手动录入 ===== */
async function loadManualPage() {
  if (!state.authed) { switchTab("login"); return; }
  try {
    const points = await api("/api/config/point");
    const select = $("manPoint");
    select.innerHTML = "";
    points.forEach((point) => {
      const option = document.createElement("option");
      option.value = String(point.id); option.textContent = String(point.name);
      select.appendChild(option);
    });
    const preferred = points.find((point) => String(point.name).indexOf("机械排水") >= 0);
    if (preferred) select.value = String(preferred.id);
    if (!$("manTs").value) {
      const now = new Date(Date.now() - new Date().getTimezoneOffset() * 60000);
      $("manTs").value = now.toISOString().slice(0, 16);
    }
    await loadManualList();
  } catch (e) { toast(e.message, true); }
}
async function loadManualList() {
  try {
    const rows = await api("/api/manual?limit=100");
    const table = $("manTable");
    table.innerHTML = "<thead><tr><th>id</th><th>point</th><th>ts</th><th>value</th><th>operator</th><th>remark</th></tr></thead><tbody>" +
      (rows.length ? rows.map((row) => "<tr><td>" + esc(row.id) + "</td><td>" + esc(row.point_name || row.point_id) +
        "</td><td>" + esc(fmtTime(row.ts)) + "</td><td>" + esc(row.value) + "</td><td>" + esc(row.operator) +
        "</td><td>" + esc(row.remark || "") + "</td></tr>").join("")
        : emptyRow(6, "empty_manual_title", "empty_manual_hint")) + "</tbody>";
  } catch (e) { toast(e.message, true); }
}
async function submitManual() {
  const rawValue = $("manValue").value.trim();
  const body = {
    point_id: Number($("manPoint").value),
    ts: Math.floor(Date.parse($("manTs").value) / 1000),
    // Number("") === 0：空着提交会把 0 当成实测值写进库，覆盖真实读数也看不出来
    value: rawValue === "" ? NaN : Number(rawValue),
    operator: $("manOperator").value.trim(),
    remark: $("manRemark").value.trim()
  };
  if (!body.point_id || !body.ts || !body.operator || !Number.isFinite(body.value)) {
    toast(t("failed") + (rawValue === "" ? "：" + t("value_required") : ""), true);
    return;
  }
  try {
    const result = await api("/api/manual", { method: "POST", body: body });
    toast(t("saved") + (result.overwritten ? " / " + t("overwritten") : ""));
    await loadManualList();
  } catch (e) { toast(e.message, true); }
}

/* ===== 事件日志 ===== */
async function loadEvents() {
  if (!state.authed) { switchTab("login"); return; }
  const params = [];
  if ($("evLevel").value) params.push("level=" + $("evLevel").value);
  if ($("evSource").value) params.push("source=" + $("evSource").value);
  params.push("limit=" + ($("evLimit").value || 100));
  try {
    const rows = await api("/api/events?" + params.join("&"));
    const table = $("evTable");
    table.innerHTML = "<thead><tr><th>id</th><th>ts</th><th>level</th><th>source</th><th>code</th><th>message</th></tr></thead><tbody>" +
      (rows.length ? rows.map((row) => "<tr><td>" + esc(row.id) + "</td><td>" + esc(fmtTime(row.ts)) +
        "</td><td>" + esc(row.level) + "</td><td>" + esc(row.source) + "</td><td>" + esc(row.code || "") +
        "</td><td>" + esc(row.message) + "</td></tr>").join("")
        : emptyRow(6, "empty_events_title", "empty_events_hint")) + "</tbody>";
  } catch (e) { toast(e.message, true); }
}

/* ===== 事件绑定与启动 ===== */
/* 事件绑定一律写成 `() => fn()`，**不要**写成 `element.onclick = fn`。
   直接赋引用时浏览器会调用 `fn(mouseEvent)`，把 MouseEvent 当第一个实参传进去：
   只要将来给 `fn` 加了参数（哪怕带默认值），那参数就会收到一个真值 Event。
   最阴的形态是 `function loadDashboard(silent = false)` —— 手动点「刷新」直接走静默分支，
   **不报错、不抛异常，表现只是"点刷新没反应"**，而大家的默认判断是"刷新这块刚改过"。
   这类回归**只有测试真的派发事件时才抓得住**。`tests/js/dashboard_units.cjs` 里
   `__mkEl().click()` 已按浏览器语义把 `{type:"click",target:el}` 交给 `onclick`，
   所以「模拟点击」这条路是通的；**只断言 `el.onclick === fn` 抓不住**——那只证明赋值了，
   不证明调用时参数对。在把桩子改忠实之前，本文这一整类 bug 在测试层是构造性不可见的，
   当时唯一的防线确实只有写法本身。
   对应守卫：`tests/test_v020_dashboard_b4.py::test_no_bare_event_handler_references`。 */
/* ===== 可选外置 AI 只读助手抽屉 =====
   使用原生非模态 <dialog>（show()/close()）保持背后看板可操作；
   未登录、强制改密、未探测到 ai_runtime 或处于车间大屏模式时自动隐藏。 */
const aiState = { installed: false, running: false, abortCtrl: null, history: [], bound: false };

function _aiOpenDrawer() {
  const drawer = $("ai-drawer");
  const fab = $("ai-fab");
  if (!drawer || !fab) return;
  if (typeof drawer.show === "function") {
    if (!drawer.open) drawer.show();
  } else {
    drawer.setAttribute("open", "");
  }
  fab.hidden = true;
  const input = $("ai-input");
  if (input && typeof input.focus === "function") input.focus();
  refreshAiStatus();
}

function _aiCloseDrawer(returnFocus) {
  const drawer = $("ai-drawer");
  const fab = $("ai-fab");
  if (drawer) {
    if (typeof drawer.close === "function" && drawer.open) drawer.close();
    else drawer.removeAttribute("open");
  }
  if (fab && aiState.installed && state.authed && !state.mustChangePassword) {
    fab.hidden = false;
    if (returnFocus && typeof fab.focus === "function") fab.focus();
  }
}

function _aiSetStatusVisual(running, busy) {
  const dots = [$("ai-status-dot"), $("ai-fab-dot")];
  dots.forEach((dot) => {
    if (!dot || !dot.classList) return;
    dot.classList.toggle("is-busy", Boolean(busy));
    dot.classList.toggle("is-ready", Boolean(running) && !busy);
  });
  const unloadBtn = $("ai-unload-btn");
  if (unloadBtn) unloadBtn.hidden = !running || Boolean(busy);
}

function resetAiDrawer() {
  if (aiState.abortCtrl) {
    try { aiState.abortCtrl.abort(); } catch (e) {}
    aiState.abortCtrl = null;
  }
  aiState.installed = false;
  aiState.running = false;
  aiState.history = [];
  const messagesEl = $("ai-messages");
  const emptyEl = $("ai-empty");
  if (messagesEl && messagesEl.children) {
    Array.from(messagesEl.children).forEach((child) => {
      if (child !== emptyEl) messagesEl.removeChild(child);
    });
  }
  if (emptyEl) emptyEl.hidden = false;
  const drawer = $("ai-drawer");
  if (drawer) {
    if (typeof drawer.close === "function" && drawer.open) drawer.close();
    else drawer.removeAttribute("open");
  }
  const fab = $("ai-fab");
  if (fab) fab.hidden = true;
  _aiSetStatusVisual(false, false);
}

async function refreshAiStatus() {
  const fab = $("ai-fab");
  const drawer = $("ai-drawer");
  const modelTag = $("ai-model-tag");
  if (!fab || !drawer) return;
  if (!state.authed || state.mustChangePassword) {
    resetAiDrawer();
    return;
  }
  try {
    const res = await fetch("/api/ai/status", { credentials: "same-origin" });
    if (!res.ok) {
      fab.hidden = true;
      return;
    }
    const envelope = await res.json();
    const data = envelope && envelope.ok ? envelope.data : null;
    if (!data || !data.installed) {
      aiState.installed = false;
      aiState.running = false;
      fab.hidden = true;
      if (typeof drawer.close === "function" && drawer.open) drawer.close();
      return;
    }
    aiState.installed = true;
    aiState.running = Boolean(data.running);
    if (!drawer.open) fab.hidden = false;
    if (modelTag) modelTag.textContent = data.model || "local-gguf";
    _aiSetStatusVisual(aiState.running, Boolean(data.busy) || Boolean(aiState.abortCtrl));
  } catch (e) {
    aiState.installed = false;
    fab.hidden = true;
  }
}

function _aiClearMessages() {
  if (aiState.abortCtrl) return;
  aiState.history = [];
  const messagesEl = $("ai-messages");
  const emptyEl = $("ai-empty");
  if (!messagesEl) return;
  Array.from(messagesEl.children).forEach((child) => {
    if (child !== emptyEl) messagesEl.removeChild(child);
  });
  if (emptyEl) emptyEl.hidden = false;
}

function _aiAppendMessage(role, text) {
  const messagesEl = $("ai-messages");
  const emptyEl = $("ai-empty");
  if (!messagesEl) return null;
  if (emptyEl) emptyEl.hidden = true;
  const div = document.createElement("div");
  div.className = role === "user" ? "ai-msg ai-msg-user" : "ai-msg ai-msg-bot";
  div.textContent = text;
  messagesEl.appendChild(div);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  return div;
}

function _aiSplitThink(raw) {
  const start = raw.indexOf("<think>");
  if (start === -1) return { think: "", answer: raw };
  const end = raw.indexOf("</think>", start + 7);
  if (end === -1) {
    return {
      think: raw.slice(start + 7).trim(),
      answer: raw.slice(0, start).trim(),
    };
  }
  const think = raw.slice(start + 7, end).trim();
  const answer = (raw.slice(0, start) + raw.slice(end + 8)).trim();
  return { think, answer };
}

function _aiRenderBotText(botEl, rawText) {
  if (!botEl) return;
  const parts = _aiSplitThink(rawText);
  if (!parts.think) {
    botEl.textContent = parts.answer;
    return;
  }
  botEl.textContent = "";
  const details = document.createElement("details");
  details.className = "ai-think";
  const summary = document.createElement("summary");
  summary.className = "ai-think-summary";
  summary.textContent = t("ai_think_label");
  const thinkBody = document.createElement("div");
  thinkBody.className = "ai-think-body";
  thinkBody.textContent = parts.think;
  details.appendChild(summary);
  details.appendChild(thinkBody);
  botEl.appendChild(details);
  if (parts.answer) {
    const ans = document.createElement("div");
    ans.className = "ai-answer-body";
    ans.textContent = parts.answer;
    botEl.appendChild(ans);
  }
}

function _aiSetBusy(busy) {
  const sendBtn = $("ai-send-btn");
  const input = $("ai-input");
  const stopBtn = $("ai-stop-btn");
  const clearBtn = $("ai-clear-btn");
  if (sendBtn) sendBtn.disabled = busy;
  if (input) input.disabled = busy;
  if (stopBtn) stopBtn.hidden = !busy;
  if (clearBtn) clearBtn.disabled = busy;
  _aiSetStatusVisual(aiState.running, busy);
}

async function _aiSendPrompt(promptText, scope) {
  const text = String(promptText || "").trim();
  if (!text || aiState.abortCtrl) return;

  const messagesEl = $("ai-messages");
  const ctxCheck = $("ai-ctx-check");
  const includeCtx = ctxCheck ? Boolean(ctxCheck.checked) : true;
  const historyPayload = aiState.history.slice(-6);

  _aiAppendMessage("user", text);
  const botEl = _aiAppendMessage("bot", t("ai_thinking"));
  let rawReply = "";
  let firstToken = true;
  let hadError = false;

  aiState.abortCtrl = typeof AbortController === "function" ? new AbortController() : null;
  _aiSetBusy(true);

  try {
    const res = await fetch("/api/ai/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      signal: aiState.abortCtrl ? aiState.abortCtrl.signal : undefined,
      body: JSON.stringify({
        prompt: text,
        history: historyPayload,
        include_context: includeCtx,
        context_scope: includeCtx ? (scope || "auto") : "none",
        max_tokens: 512,
      }),
    });

    if (res.status === 401 && state.authed) {
      resetAiDrawer();
      state.authed = false;
      state.mustChangePassword = false;
      $("logoutBtn").style.display = "none";
      $("loginCard").hidden = false;
      $("pwChangeCard").hidden = true;
      switchTab("login");
      toast(t("session_expired"), true);
      return;
    }

    if (!res.ok || !res.body) {
      hadError = true;
      let errMsg = res.statusText || "";
      try {
        const errJson = await res.json();
        errMsg = (errJson && (errJson.error || errJson.detail)) || errMsg;
      } catch (e) {
        try { errMsg = await res.text(); } catch (e2) {}
      }
      if (botEl) {
        botEl.classList.add("ai-msg-err");
        botEl.textContent = `${t("ai_req_fail")} (${res.status}): ${errMsg}`;
      }
      return;
    }

    aiState.running = true;
    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed.startsWith("data:")) continue;
        const payload = trimmed.slice(5).trim();
        if (!payload || payload === "[DONE]") continue;
        try {
          const parsed = JSON.parse(payload);
          if (parsed && parsed.error) {
            hadError = true;
            if (botEl) {
              botEl.classList.add("ai-msg-err");
              botEl.textContent = `${t("ai_req_fail")}: ${parsed.error}`;
            }
            continue;
          }
          const delta = parsed && parsed.choices && parsed.choices[0] && parsed.choices[0].delta
            ? (parsed.choices[0].delta.content || "")
            : "";
          if (delta) {
            firstToken = false;
            rawReply += delta;
            _aiRenderBotText(botEl, rawReply);
            if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
          }
        } catch (e) {
          /* 忽略不完整分片 */
        }
      }
    }

    if (firstToken && !hadError && botEl) {
      botEl.textContent = t("ai_empty_reply");
    } else if (!hadError && rawReply) {
      const cleanAnswer = _aiSplitThink(rawReply).answer || rawReply;
      aiState.history.push({ role: "user", content: text.slice(0, 2000) });
      aiState.history.push({ role: "assistant", content: cleanAnswer.slice(0, 2000) });
      if (aiState.history.length > 6) aiState.history = aiState.history.slice(-6);
    }
  } catch (err) {
    hadError = true;
    if (botEl) {
      if (err && err.name === "AbortError") {
        botEl.textContent = (rawReply ? _aiSplitThink(rawReply).answer + "\n" : "") + `[${t("ai_stopped")}]`;
      } else {
        botEl.classList.add("ai-msg-err");
        botEl.textContent = `${t("ai_req_fail")}: ${err && err.message ? err.message : String(err)}`;
      }
    }
  } finally {
    aiState.abortCtrl = null;
    _aiSetBusy(false);
    const drawer = $("ai-drawer");
    const input = $("ai-input");
    if (drawer && drawer.open && input && typeof input.focus === "function") input.focus();
  }
}

function initAiDrawer() {
  if (aiState.bound) return;
  const fab = $("ai-fab");
  const drawer = $("ai-drawer");
  const closeBtn = $("ai-close-btn");
  const clearBtn = $("ai-clear-btn");
  const unloadBtn = $("ai-unload-btn");
  const form = $("ai-form");
  const input = $("ai-input");
  const stopBtn = $("ai-stop-btn");
  if (!fab || !drawer || !fab.addEventListener) return;
  aiState.bound = true;

  fab.addEventListener("click", () => _aiOpenDrawer());
  if (closeBtn && closeBtn.addEventListener) {
    closeBtn.addEventListener("click", () => _aiCloseDrawer(true));
  }
  if (clearBtn && clearBtn.addEventListener) {
    clearBtn.addEventListener("click", () => _aiClearMessages());
  }
  if (unloadBtn && unloadBtn.addEventListener) {
    unloadBtn.addEventListener("click", async () => {
      if (aiState.abortCtrl) return;
      try {
        await api("/api/ai/stop", { method: "POST" });
        aiState.running = false;
        _aiSetStatusVisual(false, false);
        toast(t("ai_unloaded"));
      } catch (e) {
        toast(e.message || t("failed"), true);
      }
    });
  }
  if (stopBtn && stopBtn.addEventListener) {
    stopBtn.addEventListener("click", () => {
      if (aiState.abortCtrl) aiState.abortCtrl.abort();
    });
  }
  if (form && form.addEventListener) {
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      if (!input) return;
      const val = input.value;
      input.value = "";
      _aiSendPrompt(val, "auto");
    });
  }
  if (input && input.addEventListener) {
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        if (form && typeof form.requestSubmit === "function") form.requestSubmit();
        else {
          const val = input.value;
          input.value = "";
          _aiSendPrompt(val, "auto");
        }
      }
    });
  }
  if (drawer.addEventListener) {
    drawer.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        _aiCloseDrawer(true);
      }
    });
  }
  if (drawer.querySelectorAll) {
    drawer.querySelectorAll(".ai-preset-btn").forEach((btn) => {
      if (!btn.addEventListener) return;
      btn.addEventListener("click", () => {
        const scope = (btn.dataset && btn.dataset.scope) || "auto";
        const keyMap = {
          alerts: "ai_preset_alerts_prompt",
          energy: "ai_preset_energy_prompt",
          batches: "ai_preset_batches_prompt",
          devices: "ai_preset_devices_prompt",
        };
        const promptKey = keyMap[scope] || "ai_preset_alerts_prompt";
        _aiSendPrompt(t(promptKey), scope);
      });
    });
  }
}

function bind() {
  /* 当前生效的主题：显式属性优先，否则问系统。
     不读 CSS 变量——那是"结果"，会把自己写过的值读回来，切换就永远停在原地。 */
  $("themeBtn").onclick = () => {
    const root = document.documentElement;
    const explicit = root.getAttribute("data-theme");
    const systemDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const next = (explicit || (systemDark ? "dark" : "light")) === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("qecs-theme", next); } catch (err) { /* 隐私模式忽略 */ }
  };
  /* 大屏模式：进/出两个按钮都调同一个设置函数。
     为什么两个按钮而不是一个切换键：大屏模式下其它按钮全被隐藏，
     唯一留下的必须是"退出"，否则挂上电视后现场没人知道怎么退出来。 */
  $("boardEnterBtn").onclick = () => setBoardMode(true);
  $("boardBtn").onclick = () => setBoardMode(false);
  $("langBtn").onclick = () => {
    state.lang = state.lang === "zh" ? "en" : "zh";
    applyI18n();
    const active = document.querySelector("nav button.active");
    if (active) switchTab(active.dataset.tab);
  };
  document.querySelectorAll("nav button").forEach((button) => {
    button.onclick = () => {
      if (button.dataset.tab !== "login" && !state.authed) { toast(t("need_login"), true); switchTab("login"); return; }
      switchTab(button.dataset.tab);
    };
  });
  $("loginBtn").onclick = () => doLogin();
  $("password").onkeydown = (event) => { if (event.key === "Enter") doLogin(); };
  $("logoutBtn").onclick = async () => {
    try { await api("/api/logout", { method: "POST" }); } catch (e) {}
    // 会话过期那条路径（api() 里）会自己隐藏按钮，主动登出不补这一句就
    // 会在登录页顶部留一个「退出登录」，看着像没退干净
    state.authed = false; state.mustChangePassword = false;
    stopAutoRefresh();  // 退出登录必须停表：否则看板接口会带着已失效的会话继续打
    resetAiDrawer();
    $("logoutBtn").style.display = "none";
    switchTab("login");
  };
  $("dashRefresh").onclick = () => dashRefresh();
  $("cfgRefresh").onclick = () => loadConfig();
  $("cfgResource").onchange = () => { state.editing = {}; loadConfig(); };
  $("cfgSave").onclick = () => saveConfig();
  // 「重置」= 放弃当前编辑态转新增。必须同时清掉 editing，否则随后保存会走
  // PUT /api/config/{res}/{旧ID}，把刚才点开的那条记录静默覆盖掉。
  $("cfgNew").onclick = () => {
    const res = $("cfgResource").value || RESOURCES[0];
    state.editing[res] = null;
    buildForm(res, null);
  };
  $("trialBtn").onclick = () => trialRead();
  /* 告警区四个入口。绑定和上面同一段，避免「加了个按钮但没接线」——
     那种错在页面上表现为点了没反应，而控制台不报任何错。 */
  $("alertRefresh").onclick = () => { loadAlertConfig(); };
  $("alertTest").onclick = () => testAlert();
  $("alertSave").onclick = () => saveAlertRule();
  $("alertNew").onclick = () => { state.alertEditing = null; buildAlertForm(null); };
  $("modeSwitchBtn").onclick = () => doSwitchMode();
  $("repLoad").onclick = () => loadReport();
  $("repXlsx").onclick = () => exportReport("xlsx");
  $("repPdf").onclick = () => exportReport("pdf");
  $("pwSubmit").onclick = () => submitPasswordChange();
  $("cpSubmit").onclick = () => submitConfigPassword();
  $("manSubmit").onclick = () => submitManual();
  $("evRefresh").onclick = () => loadEvents();
  /* ---- 控制工作台（原 qecs.html）----
     子页签用 `.wb-btn` 而不是 `.nav-btn`：后者是 qecs.html 的类名，本页没有，
     且改叫 `.wb-btn` 能让两个作用域一眼分开。
     这里全部包成箭头函数——`_BARE_HANDLER` 守卫禁 `.onclick = 裸函数名;`，
     因为浏览器会把 MouseEvent 当第一个实参传给处理器。 */
  document.querySelectorAll("#tab-workbench .wb-btn").forEach((btn) => {
    btn.onclick = () => wbTab(btn.dataset.wb);
  });
  $("wbLogsRefresh").onclick = () => wbLoadLogs();
  $("wbBatchesRefresh").onclick = () => wbLoadBatches();
  $("wbAlertsRefresh").onclick = () => wbLoadAlerts();
  $("wbWrite").onclick = () => wbWrite();
  $("wbCreateBatch").onclick = () => wbCreateBatch();
  initAiDrawer();
  /* 切回前台立刻补拉一次（不等下一个 30 秒）。
     不补的话用户切回来看到的是最多 30 秒前的数据却以为是最新的——"最后更新 N 秒前"
     那行小字是唯一提示，而没人会去读它。 */
  if (document.addEventListener) {
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") return;
      if (state.activeTab !== "dashboard" || !state.authed) return;
      autoRefreshTick();
    });
  }
  /* 关页面/刷新前清表：`beforeunload` 之后页面可能进 bfcache，定时器留着就会在后台
     继续打接口——工控机上这种"看不见的轮询"极难查（日志里只有一串 GET）。 */
  if (window.addEventListener) window.addEventListener("beforeunload", () => stopAutoRefresh());
  /* 地址变化跟着切视图：手改地址、点书签、外部链接都走这里。
     replaceState 不触发 hashchange，所以本监听不会和自己写的地址打架。 */
  if (window.addEventListener) window.addEventListener("hashchange", () => applyRoute());
}
async function init() {
  // 侧栏版本号取自后端 /healthz，避免每次发版都改前端静态文案（改漏就是文档漂移）
  try {
    const response = await fetch("/healthz");
    const info = await response.json().catch(() => null);
    if (info && info.version) $("appVer").textContent = "v" + info.version + " · Apache-2.0";
  } catch (e) { /* 探活失败不阻断页面 */ }
  try {
    await loadFilters();
  } catch (e) { /* 未登录时静默，登录后再加载 */ }
  applyI18n();
  bind();
  await loadSession();
}
init();
