/*
 * 文件：docs/assets/admin.js · Dear 运营台控制器
 * 实现什么：把瑞士风格静态壳接到 Dear 已有后台 API：管理员登录/退出、总览、风险巡检、用户、会话、OpenClaw 只读状态。
 * 负责什么：同源 Cookie 请求、内存状态、严格 textContent DOM 渲染、风险跟进、按用户下线全部设备的二次确认、忙碌/错误/过期反馈。
 * 不负责什么：不保存管理员密码或令牌到脚本/存储；不读取完整聊天；不生成微信二维码、不启动 OpenClaw 登录、不解除其授权、不删除数据。
 * 对外暴露什么：无全局 API；绑定 admin.html 内的固定 ID 并以 #adm-main 为视图挂载点。
 * 依赖哪些关键模块：/api/admin/* 响应契约、assets/admin.css 的 adm- 类、浏览器同源 HttpOnly Cookie。
 */
(function () {
  'use strict';

  var API_ROOT = '/api/admin';
  var NAV = {
    overview: { no: '00', title: '总览', micro: 'OVERVIEW / 今日运营', top: 'OVERVIEW / 总览' },
    risk: { no: '01', title: '风险巡检', micro: 'RISK CARE / 风险巡检', top: 'RISK / 风险巡检' },
    users: { no: '02', title: '用户', micro: 'USERS / 注册账号', top: 'USERS / 用户' },
    sessions: { no: '03', title: '会话', micro: 'SESSIONS / 活跃登录', top: 'SESSIONS / 会话' },
    openclaw: { no: '04', title: 'OpenClaw', micro: 'OPENCLAW / 微信技术服务流', top: 'OPENCLAW / 只读状态' }
  };
  var CATEGORY_LABELS = { self_harm: '自伤风险', harm_to_others: '伤害他人风险' };
  var MAX_RISK_ROWS = 200;
  var state = {
    phase: 'boot', admin: null, section: 'overview', dashboard: null,
    users: [], sessions: [], riskEvents: [], riskSummary: null, riskFilter: 'all', userQuery: '',
    refreshedAt: null, loadingAll: false, actionBusy: null, confirmUser: null,
    offlineMessage: '', toastTimer: null
  };
  var dom = {};

  function byId(id) { return document.getElementById(id); }
  function isObject(value) { return value !== null && typeof value === 'object' && !Array.isArray(value); }
  function asArray(value) { return Array.isArray(value) ? value : []; }
  function count(value) {
    var n = Number(value || 0);
    return Number.isFinite(n) ? Math.max(0, Math.trunc(n)) : 0;
  }
  function boundedText(value, fallback, max) {
    var text = value === null || value === undefined ? '' : String(value);
    if (!text && fallback !== undefined) { return fallback; }
    return typeof max === 'number' ? text.slice(0, max) : text;
  }

  /*
   * 只创建节点与文本，不拼接 HTML。用户名、风险摘要、错误等均视作不可信文本；
   * 这避免管理员后台成为存储型 XSS 的执行面。
   */
  function el(tag, attrs) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var value = attrs[key];
        if (value === null || value === undefined || value === false) { return; }
        if (key === 'className') { node.className = value; return; }
        if (key === 'text') { node.textContent = String(value); return; }
        if (key === 'dataset') {
          Object.keys(value).forEach(function (dataKey) { if (value[dataKey] !== null && value[dataKey] !== undefined) { node.dataset[dataKey] = String(value[dataKey]); } });
          return;
        }
        if (key === 'onClick' && typeof value === 'function') { node.addEventListener('click', value); return; }
        if (value === true) { node.setAttribute(key, ''); return; }
        node.setAttribute(key, String(value));
      });
    }
    for (var i = 2; i < arguments.length; i += 1) {
      appendChild(node, arguments[i]);
    }
    return node;
  }
  function appendChild(parent, child) {
    if (child === null || child === undefined || child === false) { return; }
    if (Array.isArray(child)) { child.forEach(function (item) { appendChild(parent, item); }); return; }
    if (child instanceof Node) { parent.appendChild(child); return; }
    parent.appendChild(document.createTextNode(String(child)));
  }
  function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }

  function ApiError(message, status) {
    this.name = 'ApiError'; this.message = message; this.status = status || 0;
    if (Error.captureStackTrace) { Error.captureStackTrace(this, ApiError); }
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  async function apiRequest(path, options) {
    var opts = options || {};
    var headers = { 'Accept': 'application/json' };
    var init = { method: opts.method || 'GET', credentials: 'same-origin', cache: 'no-store', redirect: 'error', headers: headers };
    if (Object.prototype.hasOwnProperty.call(opts, 'body')) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    var response;
    try { response = await fetch(API_ROOT + path, init); }
    catch (ignored) { throw new ApiError('连不上 Dear 后台服务，请确认服务已启动；当前网络可能暂时不可用。', 0); }
    var raw = '';
    try { raw = await response.text(); } catch (ignoredText) { raw = ''; }
    var data = null;
    if (raw) { try { data = JSON.parse(raw); } catch (ignoredJson) { data = null; } }
    if (!response.ok) {
      var message = isObject(data) && typeof data.error === 'string' && data.error.trim() ? data.error.trim() : '后台请求没有成功（HTTP ' + response.status + '）。';
      throw new ApiError(message, response.status);
    }
    if (!isObject(data)) { throw new ApiError('后台返回了无法识别的数据，请刷新页面或确认前后端版本一致。', response.status); }
    return data;
  }

  function pad2(n) { return String(n).padStart(2, '0'); }
  function formatTime(value, withSeconds, compact) {
    if (!value) { return '—'; }
    var d = value instanceof Date ? value : new Date(value);
    if (Number.isNaN(d.getTime())) { return String(value); }
    var date = pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
    if (!compact) { date = d.getFullYear() + '-' + date; }
    var time = pad2(d.getHours()) + ':' + pad2(d.getMinutes());
    if (withSeconds) { time += ':' + pad2(d.getSeconds()); }
    return date + ' ' + time;
  }
  function safeDocsUrl(value) {
    var fallback = 'https://docs.openclaw.ai/channels/wechat';
    try {
      var parsed = new URL(String(value || ''), fallback);
      return (parsed.protocol === 'https:' && parsed.hostname === 'docs.openclaw.ai') ? parsed.href : fallback;
    } catch (ignored) { return fallback; }
  }

  function showView(which) {
    dom.boot.hidden = which !== 'boot';
    dom.login.hidden = which !== 'login';
    dom.app.hidden = which !== 'app';
    state.phase = which;
  }
  function setLoginAlert(message) {
    dom.loginAlert.textContent = message || '';
    dom.loginAlert.hidden = !message;
  }
  function setLoginBusy(busy) {
    dom.loginSubmit.disabled = busy;
    dom.loginSubmit.firstElementChild.textContent = busy ? '正在核对…' : '进入运营台';
    dom.loginForm.setAttribute('aria-busy', busy ? 'true' : 'false');
  }
  function setRefreshBusy(busy) {
    dom.refresh.disabled = busy;
    dom.refresh.classList.toggle('is-busy', busy);
    dom.refresh.querySelector('span:last-child').textContent = busy ? '正在刷新…' : '刷新数据';
  }
  function setOffline(message) {
    state.offlineMessage = message || '';
    dom.offline.hidden = !state.offlineMessage;
    dom.offlineText.textContent = state.offlineMessage;
  }
  function showToast(message, kind) {
    if (state.toastTimer) { window.clearTimeout(state.toastTimer); state.toastTimer = null; }
    dom.toast.hidden = false;
    dom.toast.classList.toggle('is-error', kind === 'error');
    dom.toast.querySelector('.adm-toast-mark').textContent = kind === 'error' ? '!' : '✓';
    dom.toastText.textContent = message;
    state.toastTimer = window.setTimeout(hideToast, kind === 'error' ? 8000 : 5400);
  }
  function hideToast() {
    if (state.toastTimer) { window.clearTimeout(state.toastTimer); state.toastTimer = null; }
    dom.toast.hidden = true;
  }

  function resetToLogin(message) {
    state.admin = null; state.dashboard = null; state.users = []; state.sessions = []; state.riskEvents = [];
    state.riskSummary = null; state.riskFilter = 'all'; state.userQuery = ''; state.refreshedAt = null;
    state.loadingAll = false; state.actionBusy = null; state.confirmUser = null; state.offlineMessage = '';
    if (dom.confirm.open) { dom.confirm.close(); }
    dom.main.replaceChildren(); dom.username.value = ''; dom.password.value = ''; dom.password.type = 'password';
    dom.pwToggle.setAttribute('aria-pressed', 'false'); dom.pwToggle.textContent = '显示密码';
    setLoginAlert(message || ''); setLoginBusy(false); setOffline(''); hideToast();
    showView('login'); dom.loginForm.setAttribute('aria-busy', 'false');
    window.requestAnimationFrame(function () { dom.username.focus(); });
  }

  function updateChrome() {
    if (!state.admin) { return; }
    var meta = NAV[state.section] || NAV.overview;
    var rm = state.dashboard && isObject(state.dashboard.risk_monitoring) ? state.dashboard.risk_monitoring : null;
    var open = rm ? count(rm.open_count) : 0;
    dom.adminName.textContent = boundedText(state.admin.username, 'admin', 64);
    dom.topContext.textContent = meta.top;
    dom.refreshed.textContent = state.refreshedAt ? '最近刷新 ' + formatTime(state.refreshedAt, true) + '（本机时间）' : '尚未刷新';
    Array.prototype.forEach.call(dom.nav.querySelectorAll('button[data-section]'), function (button) {
      var active = button.dataset.section === state.section;
      button.classList.toggle('is-active', active);
      if (active) { button.setAttribute('aria-current', 'page'); } else { button.removeAttribute('aria-current'); }
    });
    dom.navRiskCount.hidden = open <= 0;
    dom.navRiskCount.textContent = open > 99 ? '99+' : String(open);
    dom.navRiskCount.setAttribute('aria-label', open + ' 条待跟进风险事件');
    document.title = state.section === 'overview' ? 'Dear 运营台' : meta.title + ' · Dear 运营台';
  }

  function selectSection(name, focusMain) {
    if (!Object.prototype.hasOwnProperty.call(NAV, name) || !state.dashboard) { return; }
    state.section = name;
    render(); updateChrome();
    window.scrollTo(0, 0);
    if (focusMain) { dom.main.focus({ preventScroll: true }); }
  }

  /* 读取四份只读快照。401 单独处理：清到登录界面；其他错误保留上次数据并亮出可重试横幅。 */
  async function loadAll(options) {
    if (state.loadingAll || !state.admin) { return; }
    state.loadingAll = true; setRefreshBusy(true);
    if (!options || options.announce !== false) { setOffline(''); }
    if (!state.dashboard) { renderLoading(); }
    try {
      var results = await Promise.all([
        apiRequest('/dashboard'),
        apiRequest('/users'),
        apiRequest('/sessions'),
        apiRequest('/risk-events?limit=' + MAX_RISK_ROWS)
      ]);
      var dashboard = results[0], usersPayload = results[1], sessionsPayload = results[2], riskPayload = results[3];
      if (!isObject(dashboard) || !isObject(dashboard.summary) || !isObject(dashboard.risk_monitoring) || !isObject(dashboard.openclaw)
          || !Array.isArray(usersPayload.users) || !Array.isArray(sessionsPayload.sessions)
          || !Array.isArray(riskPayload.events) || !isObject(riskPayload.summary)) {
        throw new ApiError('后台数据格式与当前页面不一致，请确认前后端版本。', 0);
      }
      state.dashboard = dashboard;
      state.users = usersPayload.users;
      state.sessions = sessionsPayload.sessions;
      state.riskEvents = riskPayload.events;
      state.riskSummary = riskPayload.summary;
      state.refreshedAt = new Date();
      setOffline(''); state.loadingAll = false; setRefreshBusy(false); updateChrome(); render();
      if (options && options.toast) { showToast('数据已刷新。'); }
    } catch (error) {
      state.loadingAll = false; setRefreshBusy(false);
      if (error instanceof ApiError && error.status === 401) { resetToLogin('后台登录已失效，请重新登录。'); return; }
      var reason = error instanceof Error ? error.message : '未知错误';
      setOffline((state.dashboard ? '这次刷新没有成功，下面仍是上次成功获取的内容。' : '后台数据还没有取到。') + ' ' + reason);
      if (!state.dashboard) { renderFailed(); }
    }
  }

  function renderLoading() {
    clear(dom.main);
    dom.main.appendChild(el('div', { className: 'adm-loading-page', role: 'status' }, el('span', { className: 'adm-loading-bar', 'aria-hidden': 'true' }), el('span', { text: '正在读取用户、会话、风险与 OpenClaw 状态…' })));
  }
  function renderFailed() {
    clear(dom.main);
    dom.main.appendChild(el('header', { className: 'adm-page-head' }, el('div', { className: 'adm-page-heading' }, el('span', { className: 'adm-page-no', text: '00' }), el('div', {}, el('p', { className: 'adm-micro', text: 'CONNECTION / 暂时没取到' }), el('h1', { className: 'adm-page-title', text: '数据未到。' })))));
    dom.main.appendChild(el('div', { className: 'adm-panel' }, el('div', { className: 'adm-panel-body' }, el('div', { className: 'adm-empty' }, el('b', { text: '先不猜数字，也不假装一切正常。' }), el('p', { text: '后台还没返回有效快照。请检查顶部横幅里的错误、确认服务器仍在运行，再点“重试”。' })), el('button', { className: 'adm-btn adm-btn-dark', type: 'button', dataset: { action: 'retry-load' }, text: '重新读取 ↻' }))));
  }

  function pageHead(meta, desc, tools) {
    var intro = el('div', { className: 'adm-page-heading' }, el('span', { className: 'adm-page-no', text: meta.no }), el('div', {}, el('p', { className: 'adm-micro', text: meta.micro }), el('h1', { className: 'adm-page-title', text: meta.title })));
    var right = el('div', {}, el('p', { className: 'adm-page-desc', text: desc }));
    if (tools && tools.length) { right.appendChild(el('div', { className: 'adm-page-tools' }, tools)); }
    return el('header', { className: 'adm-page-head' }, intro, right);
  }
  function panel(micro, title, bodyNode, action) {
    var head = el('div', { className: 'adm-panel-head' }, el('div', {}, el('p', { className: 'adm-micro', text: micro }), el('h2', { className: 'adm-panel-title', text: title })));
    if (action) { head.appendChild(action); }
    return el('section', { className: 'adm-panel' }, head, el('div', { className: 'adm-panel-body' }, bodyNode));
  }
  function textButton(label, action, extraClass) {
    return el('button', { className: 'adm-btn ' + (extraClass || 'adm-btn-outline'), type: 'button', dataset: { action: action } }, label);
  }

  function render() {
    if (!state.dashboard) { return; }
    var builders = { overview: renderOverview, risk: renderRisk, users: renderUsers, sessions: renderSessions, openclaw: renderOpenClaw };
    clear(dom.main);
    dom.main.appendChild(builders[state.section]());
    dom.main.setAttribute('aria-busy', 'false');
  }

  function renderOverview() {
    var d = state.dashboard, s = d.summary, rm = d.risk_monitoring, oc = d.openclaw;
    var frag = document.createDocumentFragment();
    frag.appendChild(pageHead(NAV.overview, '先看全貌。数字只说明系统里发生了什么；橙色提示，是优先要处理的事。'));

    function stat(label, value, note, primary) {
      return el('div', { className: 'adm-stat' + (primary ? ' adm-stat-primary' : '') }, el('div', { className: 'adm-stat-label', text: label }), el('div', { className: 'adm-stat-value', text: String(count(value)) }), el('p', { className: 'adm-stat-note', text: note }));
    }
    frag.appendChild(el('section', { className: 'adm-stats', 'aria-label': '运营数字概览' },
      stat('注册用户', s.total_users, count(s.users_with_active_sessions) + ' 位当前有活跃会话', true),
      stat('活跃会话', s.active_sessions, '尚未过期，也未退出'),
      stat('近 7 天新增', s.weekly_new_users, '按账号注册时间统计'),
      stat('24 小时内到期', s.expiring_sessions_24h, '可能需要重新登录')
    ));

    var openCount = count(rm.open_count);
    var riskNumber = el('div', { className: 'adm-risk-number' + (openCount === 0 ? ' is-clear' : ''), text: openCount > 999 ? '999+' : String(openCount) });
    var riskCopy = el('div', { className: 'adm-risk-copy' }, el('h3', { text: openCount > 0 ? '有高风险表达，等待人工跟进' : '当前没有待跟进的高风险事件' }), el('p', { text: boundedText(rm.message, '风险巡检暂时没有补充说明。', 320) }));
    var riskBody = el('div', {}, el('div', { className: 'adm-risk-callout' }, riskNumber, riskCopy),
      el('div', { className: 'adm-risk-counts' }, el('span', {}, '待跟进 ', el('b', { text: String(openCount) })), el('span', {}, '已跟进 ', el('b', { text: String(count(rm.acknowledged_count)) })), el('span', {}, '全部 ', el('b', { text: String(count(rm.total_count)) })), el('span', {}, '近 7 天 ', el('b', { text: String(count(rm.high_last_7d)) }))));
    var riskPanel = panel('PRIORITY / 风险巡检', '需要先看的事', riskBody, el('button', { type: 'button', className: 'adm-panel-action', dataset: { goto: 'risk' }, text: '查看全部事件 →' }));
    if (openCount > 0) { riskPanel.classList.add('adm-panel-risk'); }

    var recentRisk = el('div', { className: 'adm-panel-body' });
    var riskMini = asArray(rm.recent_events).slice(0, 3);
    if (!riskMini.length) { recentRisk.appendChild(el('div', { className: 'adm-empty' }, el('b', { text: '还没有风险事件。' }), el('p', { text: '这只表示当前没有命中规则的高风险表达，不代表用户一定安全。' }))); }
    else {
      riskMini.forEach(function (event) {
        var isOpen = event.status === 'open';
        var categoryText = asArray(event.categories).map(function (c) { return CATEGORY_LABELS[c] || boundedText(c, '其他', 30); }).join(' / ') || '未分类';
        recentRisk.appendChild(el('div', { className: 'adm-mini-event' + (isOpen ? ' is-open' : '') }, el('span', { className: 'adm-mini-event-mark', 'aria-hidden': 'true' }), el('div', { className: 'adm-mini-event-body' }, el('div', { className: 'adm-mini-event-top' }, el('span', { className: 'adm-mini-event-user', text: '@' + boundedText(event.username, '用户 #' + event.user_id, 48) }), el('span', { className: 'adm-mini-event-time', text: formatTime(event.created_at, false, true) + ' · ' + categoryText + ' · ' + (isOpen ? '待跟进' : '已跟进') })), el('p', { className: 'adm-mini-event-text', text: boundedText(event.excerpt, '（无摘要）', 160) }))));
      });
    }
    var miniFoot = el('div', { className: 'adm-panel-head', style: 'border-bottom:0;border-top:1px solid var(--adm-black);padding-top:14px;padding-bottom:14px' }, el('p', { className: 'adm-micro', style: 'margin:0', text: 'RECENT / 最近动态 · ' + asArray(rm.recent_events).length + ' 条' }));
    riskPanel.appendChild(miniFoot); riskPanel.appendChild(recentRisk);

    var usersTableBody = el('tbody');
    asArray(d.recent_users).slice(0, 5).forEach(function (user) {
      usersTableBody.appendChild(el('tr', {},
        el('td', {}, el('span', { className: 'adm-cell-username', text: '@' + boundedText(user.username, '—', 64) })),
        el('td', { className: 'adm-cell-time', text: formatTime(user.created_at, false) }),
        el('td', { className: 'adm-cell-num', text: String(count(user.active_session_count)) })));
    });
    var recentUsersBody = asArray(d.recent_users).length
      ? el('div', { className: 'adm-table-wrap', style: 'border:0' }, el('table', { className: 'adm-table adm-table-compact' }, el('thead', {}, el('tr', {}, el('th', { text: '最近加入' }), el('th', { text: '注册时间' }), el('th', { text: '活跃会话' }))), usersTableBody))
      : el('div', { className: 'adm-empty' }, el('b', { text: '还没有注册用户。' }), el('p', { text: '官网完成注册后会出现在这里。' }));
    var recentUsersPanel = panel('USERS / RECENT', '最近加入的人', recentUsersBody, el('button', { type: 'button', className: 'adm-panel-action', dataset: { goto: 'users' }, text: '全部用户 →' }));

    var ocSignal = oc.state === 'unverified' ? '?' : '!';
    var ocStrip = el('div', { className: 'adm-oc-strip' }, el('div', { className: 'adm-oc-signal', 'aria-hidden': 'true', text: ocSignal }), el('div', {}, el('h3', { className: 'adm-oc-strip-title', text: boundedText(oc.title, 'OpenClaw 状态不可用', 120) }), el('p', { className: 'adm-oc-strip-text', text: boundedText(oc.state_label, '未知', 24) + ' · ' + boundedText(oc.summary, '没有可展示的检查结果。', 260) })));
    var ocPanel = panel('OPENCLAW / 只读状态', '微信技术服务流', ocStrip, el('button', { type: 'button', className: 'adm-panel-action', dataset: { goto: 'openclaw' }, text: '查看状态与边界 →' }));

    var sysRows = [
      ['Agent Core', boundedText(d.agent_core && d.agent_core.version, '未知', 32)],
      ['模型 API 配置', d.system.api_configured ? '已配置' : '未配置', d.system.api_configured ? 'ok' : 'warn'],
      ['安全 Cookie', d.system.cookie_secure ? '已开启 Secure' : '未开启 Secure', d.system.cookie_secure ? 'ok' : 'warn'],
      ['普通会话有效期', count(d.system.session_ttl_hours) + ' 小时'],
      ['管理员会话有效期', count(d.system.admin_session_ttl_hours) + ' 小时'],
      ['服务器时间', formatTime(d.system.server_time, true)]
    ];
    var dl = el('dl', { className: 'adm-system-list' });
    sysRows.forEach(function (row) {
      var dd = el('dd', {});
      if (row[2] === 'ok') { dd.className = 'adm-inline-ok'; }
      if (row[2] === 'warn') { dd.className = 'adm-inline-warn'; }
      dd.textContent = row[1]; dl.appendChild(el('div', {}, el('dt', { text: row[0] }), dd));
    });
    var systemPanel = panel('SYSTEM / CONFIG', '运行配置', dl);

    var left = el('div', { className: 'adm-stack' }, riskPanel, recentUsersPanel);
    var right = el('div', { className: 'adm-stack' }, ocPanel, systemPanel);
    frag.appendChild(el('div', { className: 'adm-overview-grid' }, left, right));
    return frag;
  }

  function renderRisk() {
    var rm = state.dashboard.risk_monitoring;
    var summary = state.riskSummary || { total_count: rm.total_count, open_count: rm.open_count, acknowledged_count: rm.acknowledged_count, high_last_7d: rm.high_last_7d };
    var frag = document.createDocumentFragment();
    frag.appendChild(pageHead(NAV.risk, '只展示高风险短摘要，不展示完整对话。先确认现实安全，再决定怎样关心；标签不是诊断。'));

    var filters = el('div', { className: 'adm-filters', role: 'group', 'aria-label': '按状态筛选风险事件' });
    [['all', '全部', summary.total_count], ['open', '待跟进', summary.open_count], ['acknowledged', '已跟进', summary.acknowledged_count]].forEach(function (item) {
      var active = state.riskFilter === item[0];
      filters.appendChild(el('button', { type: 'button', className: 'adm-filter' + (active ? ' is-active' : ''), dataset: { riskFilter: item[0] }, 'aria-pressed': active ? 'true' : 'false' }, item[1], el('small', { text: String(count(item[2])) })));
    });
    var summaryBar = el('div', { className: 'adm-risk-summary', 'aria-label': '风险统计' }, el('span', { className: 'adm-risk-open-inline' }, '待跟进 ', el('b', { text: String(count(summary.open_count)) })), el('span', {}, '已跟进 ', el('b', { text: String(count(summary.acknowledged_count)) })), el('span', {}, '全部 ', el('b', { text: String(count(summary.total_count)) })), el('span', {}, '近 7 天高风险 ', el('b', { text: String(count(summary.high_last_7d)) })));
    frag.appendChild(el('div', { className: 'adm-toolbar' }, filters, summaryBar));

    var events = state.riskEvents.filter(function (event) { return state.riskFilter === 'all' || event.status === state.riskFilter; });
    var list = el('section', { className: 'adm-risk-list', 'aria-label': '风险事件列表' });
    if (!events.length) {
      var emptyTitle = state.riskFilter === 'open' ? '目前没有待跟进事件。' : state.riskFilter === 'acknowledged' ? '还没有标记为已跟进的事件。' : '还没有风险事件。';
      list.appendChild(el('div', { className: 'adm-empty' }, el('b', { text: emptyTitle }), el('p', { text: '空列表不等于所有人都安全：初筛只覆盖明确危险表达，仍会漏报。' })));
    } else {
      events.forEach(function (event) { list.appendChild(renderRiskEvent(event)); });
    }
    frag.appendChild(list);
    if (state.riskEvents.length >= MAX_RISK_ROWS) {
      frag.appendChild(el('p', { className: 'adm-risk-footnote', text: '当前只列出最新 ' + MAX_RISK_ROWS + ' 条事件；顶部总数来自数据库汇总，可能大于列表。' }));
    }
    frag.appendChild(el('div', { className: 'adm-risk-footnote', role: 'note' }, '核心提醒：', el('span', {}, '关键词筛查会漏报，也会误报；标记已跟进只记录一次人工查看，不删除事件，不代表危险已解除。若怀疑有即时危险，请立即联系现实中的可信任之人、当地紧急援助或 110 / 120。')));
    return frag;
  }

  function renderRiskEvent(event) {
    var isOpen = event.status === 'open';
    var cats = asArray(event.categories);
    var catNodes = cats.map(function (category) { return el('span', { className: 'adm-event-cat' + (category === 'harm_to_others' ? ' adm-event-cat--harm' : ''), text: CATEGORY_LABELS[category] || boundedText(category, '其他风险', 30) }); });
    if (!catNodes.length) { catNodes.push(el('span', { className: 'adm-event-cat', text: '未分类' })); }
    var top = el('div', { className: 'adm-event-top' }, el('span', { className: 'adm-event-user', text: '@' + boundedText(event.username, '用户 #' + event.user_id, 64) }), catNodes, el('span', { className: 'adm-event-time', text: formatTime(event.created_at, true) }));
    var main = el('div', { className: 'adm-event-main' }, top, el('blockquote', { className: 'adm-event-quote', text: boundedText(event.excerpt, '（没有留下摘要）', 160) }));
    var meta = el('div', { className: 'adm-event-meta' }, el('span', { text: '事件 #' + count(event.id) }), el('span', { text: '用户 #' + count(event.user_id) }), el('span', { text: '会话 #' + (event.conversation_id === null || event.conversation_id === undefined ? '—' : count(event.conversation_id)) }), el('span', { text: '消息 #' + (event.message_id === null || event.message_id === undefined ? '—' : count(event.message_id)) }), el('span', { text: '级别 ' + boundedText(event.level, 'high', 12) }));
    main.appendChild(meta);
    if (!isOpen) {
      var ack = el('p', { className: 'adm-event-ack' }, '已由 ', el('b', { text: boundedText(event.acknowledged_by, '管理员', 64) }), ' 标记跟进');
      if (event.acknowledged_at) { appendChild(ack, ' · ' + formatTime(event.acknowledged_at, true)); }
      main.appendChild(ack);
    }
    var action = el('div', { className: 'adm-event-action' });
    if (isOpen) {
      var busy = state.actionBusy === 'ack:' + event.id;
      action.appendChild(el('button', { type: 'button', className: 'adm-btn adm-btn-dark adm-btn-sm', dataset: { ackEvent: count(event.id) }, disabled: state.actionBusy !== null, 'aria-label': '把事件 ' + count(event.id) + ' 标记为已跟进' }, busy ? '正在记录…' : '标记为已跟进 →'));
    }
    return el('article', { className: 'adm-event ' + (isOpen ? 'is-open' : 'is-ack'), dataset: { eventId: count(event.id) } }, el('div', { className: 'adm-event-side' }, el('span', { className: 'adm-event-no', text: '#' + String(count(event.id)).padStart(3, '0') }), el('span', { className: 'adm-status ' + (isOpen ? 'adm-status-open' : 'adm-status-ack'), text: isOpen ? '待跟进' : '已跟进' })), main, action);
  }

  async function acknowledgeEvent(eventId) {
    if (state.actionBusy) { return; }
    state.actionBusy = 'ack:' + eventId; render();
    try {
      await apiRequest('/risk-events/acknowledge', { method: 'POST', body: { event_id: eventId } });
      state.actionBusy = null;
      await loadAll({ announce: false });
      showToast('事件 #' + eventId + ' 已记录为跟进。请继续在现实中确认安全；事件不会被删除。');
    } catch (error) {
      state.actionBusy = null; render();
      if (error instanceof ApiError && error.status === 401) { resetToLogin('后台登录已失效，请重新登录。'); return; }
      showToast('没有标记成功：' + (error instanceof Error ? error.message : '未知错误'), 'error');
    }
  }

  function renderUsers() {
    var frag = document.createDocumentFragment();
    frag.appendChild(pageHead(NAV.users, '官网注册账号。这里只有身份、注册时间与会话数量，不展示密码、邮箱或聊天正文。'));
    var activeUsers = state.users.filter(function (user) { return count(user.active_session_count) > 0; }).length;
    var search = el('input', { id: 'adm-user-search', type: 'search', value: state.userQuery, placeholder: '搜索用户名…', autocomplete: 'off', spellcheck: 'false', 'aria-label': '搜索用户名' });
    var lead = el('div', { className: 'adm-section-lead' }, el('p', {}, '共 ', el('span', { className: 'adm-count-strong', id: 'adm-users-visible-count', text: '0' }), ' 位显示中 · 数据库共 ' + state.users.length + ' 位，' + activeUsers + ' 位有活跃会话'), el('div', { className: 'adm-search' }, el('label', { for: 'adm-user-search', text: 'FIND / 找人' }), search));
    frag.appendChild(lead);
    var slot = el('div', { id: 'adm-users-slot' });
    frag.appendChild(slot);
    frag.appendChild(el('p', { className: 'adm-risk-footnote', text: '「全部下线」会让该用户在全部设备上的 Dear 官网会话失效；不删除账号、对话或风险事件，也不会解除 OpenClaw 微信授权。用户可重新登录。' }));
    window.requestAnimationFrame(function () { updateUsersTable(); });
    return frag;
  }

  function updateUsersTable() {
    var slot = byId('adm-users-slot'); if (!slot) { return; }
    var q = state.userQuery.trim().toLowerCase();
    var rows = state.users.filter(function (user) { return !q || String(user.username || '').toLowerCase().indexOf(q) !== -1; });
    var countNode = byId('adm-users-visible-count'); if (countNode) { countNode.textContent = String(rows.length); }
    clear(slot);
    if (!state.users.length) { slot.appendChild(el('div', { className: 'adm-empty' }, el('b', { text: '还没有注册用户。' }), el('p', { text: '官网完成注册后会出现在这里。' }))); return; }
    if (!rows.length) { slot.appendChild(el('div', { className: 'adm-empty' }, el('b', { text: '没有匹配的用户名。' }), el('p', { text: '换一个关键词，或清空搜索框查看全部用户。' }))); return; }
    var tbody = el('tbody');
    rows.forEach(function (user) {
      var id = count(user.id), active = count(user.active_session_count);
      var button = el('button', { type: 'button', className: 'adm-btn adm-btn-outline adm-btn-sm', dataset: { userLogout: id }, disabled: active <= 0 || state.actionBusy !== null, 'aria-label': '让 ' + boundedText(user.username, '用户', 64) + ' 的全部设备下线' }, active > 0 ? '全部下线 →' : '无活跃会话');
      tbody.appendChild(el('tr', {},
        el('td', {}, el('span', { className: 'adm-cell-username', text: '@' + boundedText(user.username, '—', 64) })),
        el('td', { className: 'adm-cell-num', text: '#' + id }),
        el('td', { className: 'adm-cell-time', text: formatTime(user.created_at, true) }),
        el('td', { className: 'adm-cell-num' + (active > 0 ? '' : ' adm-cell-muted'), text: String(active) }),
        el('td', { className: 'adm-cell-time', text: user.latest_session_created_at ? formatTime(user.latest_session_created_at, false) : '—' }),
        el('td', { className: 'adm-cell-actions' }, button)));
    });
    slot.appendChild(el('div', { className: 'adm-table-wrap' }, el('table', { className: 'adm-table' }, el('thead', {}, el('tr', {}, el('th', { text: '用户名' }), el('th', { text: 'ID' }), el('th', { text: '注册时间' }), el('th', { text: '活跃会话' }), el('th', { text: '最近登录' }), el('th', { text: '操作' }))), tbody)));
  }

  function renderSessions() {
    var frag = document.createDocumentFragment();
    frag.appendChild(pageHead(NAV.sessions, '当前尚未过期的 Dear 官网登录会话，按到期时间由近到远排列；已退出或已过期的不列出。'));
    var uniqueUsers = new Set(state.sessions.map(function (session) { return session.user_id; })).size;
    frag.appendChild(el('div', { className: 'adm-section-lead' }, el('p', {}, '当前列出 ', el('span', { className: 'adm-count-strong', text: String(state.sessions.length) }), ' 个活跃会话，涉及 ' + uniqueUsers + ' 位用户。接口最多返回最近 200 个会话。')));
    if (!state.sessions.length) {
      frag.appendChild(el('div', { className: 'adm-empty' }, el('b', { text: '现在没有活跃的官网会话。' }), el('p', { text: '用户登录后会出现在这里；退出登录、全部下线或到期清理都会使会话消失。' })));
    } else {
      var now = Date.now();
      var tbody = el('tbody');
      state.sessions.forEach(function (session) {
        var remaining = Math.max(0, new Date(session.expires_at).getTime() - now);
        var hours = Math.ceil(remaining / 3600000);
        var remainText = !Number.isFinite(hours) ? '—' : hours >= 24 ? Math.floor(hours / 24) + ' 天 ' + (hours % 24) + ' 小时' : hours + ' 小时';
        tbody.appendChild(el('tr', {},
          el('td', { className: 'adm-cell-num', text: '#' + count(session.id) }),
          el('td', {}, el('span', { className: 'adm-cell-username', text: '@' + boundedText(session.username, '—', 64) }), el('span', { className: 'adm-cell-muted', text: '  · 用户 #' + count(session.user_id) })),
          el('td', { className: 'adm-cell-time', text: formatTime(session.created_at, true) }),
          el('td', { className: 'adm-cell-time', text: formatTime(session.expires_at, true) }),
          el('td', { className: 'adm-cell-num adm-cell-nowrap', text: remainText })));
      });
      frag.appendChild(el('div', { className: 'adm-table-wrap' }, el('table', { className: 'adm-table' }, el('thead', {}, el('tr', {}, el('th', { text: '会话 ID' }), el('th', { text: '用户' }), el('th', { text: '登录创建' }), el('th', { text: '到期时间' }), el('th', { text: '剩余' }))), tbody)));
    }
    frag.appendChild(el('p', { className: 'adm-risk-footnote', text: '时间以当前浏览器本地时区显示。需要立即撤销某位用户的全部登录？到「用户」里选择“全部下线”。' }));
    return frag;
  }

  function renderOpenClaw() {
    var oc = state.dashboard.openclaw;
    var frag = document.createDocumentFragment();
    var refreshButton = el('button', { type: 'button', className: 'adm-btn adm-btn-outline adm-btn-sm', dataset: { action: 'refresh-all' }, disabled: state.loadingAll, text: '重新读取状态 ↻' });
    frag.appendChild(pageHead(NAV.openclaw, '官网只读取部署主机的就绪信号：不启动扫码、不发送消息，也不读取任何 OpenClaw 凭据。', [refreshButton]));

    var stateLabel = boundedText(oc.state_label, oc.state, 24);
    var titleText = boundedText(oc.title, 'OpenClaw 状态不可用', 180);
    var titleNode = el('h2', { className: 'adm-oc-hero-title' });
    // 在完整短语前换行，避免大字号自动换行把「微信」拆开。文案本身仍全部来自后端只读状态。
    if (titleText.length > 4 && titleText.slice(-4) === '尚未接入') {
      titleNode.appendChild(document.createTextNode(titleText.slice(0, -4).trim()));
      titleNode.appendChild(el('br'));
      titleNode.appendChild(document.createTextNode('尚未接入'));
    } else { titleNode.textContent = titleText; }
    var hero = el('section', { className: 'adm-oc-hero', 'aria-label': 'OpenClaw 只读状态' },
      el('div', { className: 'adm-oc-hero-main' }, el('p', { className: 'adm-micro', text: 'EXTERNAL CHANNEL / 独立运行于 GATEWAY' }), titleNode, el('p', { className: 'adm-oc-hero-lead', text: boundedText(oc.summary, '没有可展示的检查结果。', 400) })),
      el('div', { className: 'adm-oc-hero-side' }, el('p', { className: 'adm-micro', text: 'READ-ONLY / 只读检查' }), el('div', { className: 'adm-oc-bigstate', text: stateLabel }), el('div', { className: 'adm-oc-state-label', text: oc.connected ? '已连接' : '未连接' }), el('span', { className: 'adm-oc-flag', text: oc.state === 'unverified' ? 'CLI FOUND / 不等于在线' : 'CLI NOT FOUND / 尚未接入' })));

    var kv = el('dl', { className: 'adm-kv' });
    function pair(term, detail, code) {
      var dd = el('dd', {}); if (code) { dd.appendChild(el('code', { text: detail })); } else { dd.textContent = detail; }
      kv.appendChild(el('dt', { text: term })); kv.appendChild(dd);
    }
    pair('提供方', boundedText(oc.provider, 'openclaw', 30));
    pair('通道标识', boundedText(oc.channel_id, 'openclaw-weixin', 60), true);
    pair('微信插件', boundedText(oc.plugin, '@tencent-weixin/openclaw-weixin', 80), true);
    pair('openclaw 命令', oc.cli_detected ? '检测到命令（不等于服务在线）' : '未检测到');
    pair('OpenClaw 状态目录', oc.state_directory_detected ? '检测到目录（未读取其中内容）' : '未检测到');
    pair('官网可用状态', oc.available ? '报告为可用' : '未可用');
    pair('官网连接状态', oc.connected ? '报告为已连接' : '未连接');
    pair('网页生成二维码', oc.qr_supported_on_site ? '支持' : '不支持，也不会生成');
    pair('最近检查', formatTime(oc.checked_at, true) + '（浏览器本地时间）');
    var leftBody = el('div', {}, kv, el('div', { className: 'adm-oc-foot', role: 'note' }, el('b', { text: '检查说明：' }), boundedText(oc.detail, '没有更多说明。', 400)), el('div', { className: 'adm-oc-boundary' }, el('b', { text: 'BOUNDARY / 这不是公众号' }), boundedText(oc.boundary, 'Dear 不提供公众号自动回复或网页二维码。', 400)));
    var leftPanel = panel('SIGNAL / 检查到了什么', '只读证据', leftBody);

    var stepsBody = el('div', {});
    var steps = asArray(oc.official_steps);
    if (steps.length) { var ol = el('ol', { className: 'adm-steps' }); steps.forEach(function (step) { ol.appendChild(el('li', {}, el('div', { text: boundedText(step, '—', 400) }))); }); stepsBody.appendChild(ol); }
    else { stepsBody.appendChild(el('p', { text: '暂时没有从后端收到官方步骤。请查看 OpenClaw 官方文档。' })); }
    var docs = el('a', { className: 'adm-oc-docs', href: safeDocsUrl(oc.docs_url), target: '_blank', rel: 'noopener noreferrer' }, 'OpenClaw 官方微信通道文档 ', el('span', { 'aria-hidden': 'true', text: '↗' }));
    stepsBody.appendChild(docs);
    var rightPanel = panel('GATEWAY / 部署者操作', '微信那一步，不在这里发生', stepsBody);
    frag.appendChild(hero);
    frag.appendChild(el('div', { className: 'adm-oc-grid' }, leftPanel, rightPanel));
    frag.appendChild(el('div', { className: 'adm-risk-footnote', role: 'note' }, el('span', {}, '请把边界说清楚：这是 OpenClaw Gateway 侧的微信通道授权，不是关注公众号、公众号自动回复或 Dear 用户专属绑定码。Dear 官网只报告就绪信号；微信真正是否在线、谁能发消息、消息交给哪个模型或工具，都由部署者的 OpenClaw 配置决定。本页不会替你启动登录或解除授权。')));
    return frag;
  }

  function openUserConfirm(userId) {
    var user = state.users.find(function (item) { return count(item.id) === userId; });
    if (!user || count(user.active_session_count) <= 0 || state.actionBusy) { return; }
    state.confirmUser = user;
    dom.confirmTitle.textContent = '让 @' + boundedText(user.username, '用户 #' + userId, 64) + ' 全部下线？';
    dom.confirmText.textContent = '用户 #' + userId + ' 当前有 ' + count(user.active_session_count) + ' 个活跃 Dear 官网会话。确认后，这些设备需要重新输入密码登录。';
    dom.confirmOk.disabled = false; dom.confirmOk.textContent = '确认全部下线';
    if (!dom.confirm.open) { dom.confirm.showModal(); }
    dom.confirmCancel.focus();
  }
  async function confirmUserLogout() {
    var user = state.confirmUser;
    if (!user || state.actionBusy) { return; }
    var userId = count(user.id);
    state.actionBusy = 'user:' + userId;
    dom.confirmOk.disabled = true; dom.confirmOk.textContent = '正在下线…';
    dom.confirmCancel.disabled = true;
    try {
      var data = await apiRequest('/users/logout_all', { method: 'POST', body: { user_id: userId } });
      state.actionBusy = null; state.confirmUser = null;
      if (dom.confirm.open) { dom.confirm.close(); }
      dom.confirmCancel.disabled = false; dom.confirmOk.disabled = false; dom.confirmOk.textContent = '确认全部下线';
      showToast(boundedText(data.message, '已下线该用户的全部设备。', 120));
      await loadAll({ announce: false });
    } catch (error) {
      state.actionBusy = null;
      dom.confirmCancel.disabled = false; dom.confirmOk.disabled = false; dom.confirmOk.textContent = '确认全部下线';
      if (error instanceof ApiError && error.status === 401) { resetToLogin('后台登录已失效，请重新登录。'); return; }
      showToast('没有下线成功：' + (error instanceof Error ? error.message : '未知错误'), 'error');
    }
  }

  async function adminLogout() {
    if (state.loadingAll) { setRefreshBusy(false); state.loadingAll = false; }
    try { await apiRequest('/logout', { method: 'POST', body: {} }); resetToLogin('已退出后台。'); }
    catch (error) { resetToLogin('已清除本页的后台状态，但未能确认服务器会话已撤销。若这是公共设备，请关闭浏览器或稍后重试。'); }
  }

  async function handleLogin(event) {
    event.preventDefault();
    if (dom.loginSubmit.disabled) { return; }
    var username = dom.username.value.trim(), password = dom.password.value;
    setLoginAlert('');
    if (!username) { setLoginAlert('请输入管理员账号。'); dom.username.focus(); return; }
    if (!password) { setLoginAlert('请输入管理员密码。'); dom.password.focus(); return; }
    setLoginBusy(true);
    try {
      var data = await apiRequest('/login', { method: 'POST', body: { username: username, password: password } });
      if (data.ok !== true || !isObject(data.admin)) { throw new ApiError('后台登录响应不完整，请确认前后端版本。', 0); }
      state.admin = { id: count(data.admin.id), username: boundedText(data.admin.username, username, 64) };
      dom.password.value = ''; dom.password.type = 'password'; dom.pwToggle.setAttribute('aria-pressed', 'false'); dom.pwToggle.textContent = '显示密码';
      showView('app'); state.section = 'overview'; state.refreshedAt = null; setLoginAlert('');
      dom.main.replaceChildren(); updateChrome();
      await loadAll();
      if (state.phase === 'app') { dom.main.focus({ preventScroll: true }); }
    } catch (error) {
      setLoginAlert(error instanceof Error ? error.message : '登录没有成功，请稍后再试。');
      if (error instanceof ApiError && error.status === 401) { dom.password.select(); }
    } finally { setLoginBusy(false); }
  }

  function bindEvents() {
    dom.loginForm.addEventListener('submit', handleLogin);
    dom.pwToggle.addEventListener('click', function () {
      var shown = dom.password.type === 'text';
      dom.password.type = shown ? 'password' : 'text';
      dom.pwToggle.setAttribute('aria-pressed', shown ? 'false' : 'true');
      dom.pwToggle.textContent = shown ? '显示密码' : '隐藏密码';
    });
    dom.refresh.addEventListener('click', function () { loadAll({ toast: true }); });
    dom.retry.addEventListener('click', function () { loadAll(); });
    dom.logout.addEventListener('click', adminLogout);
    dom.toastClose.addEventListener('click', hideToast);
    dom.nav.addEventListener('click', function (event) {
      var button = event.target.closest('button[data-section]'); if (!button) { return; }
      selectSection(button.dataset.section, false);
    });
    dom.main.addEventListener('click', function (event) {
      var button = event.target.closest('button'); if (!button || button.disabled || !dom.main.contains(button)) { return; }
      if (button.dataset.goto) { selectSection(button.dataset.goto, true); return; }
      if (button.dataset.riskFilter) { state.riskFilter = button.dataset.riskFilter; render(); return; }
      if (button.dataset.ackEvent) { acknowledgeEvent(count(button.dataset.ackEvent)); return; }
      if (button.dataset.userLogout) { openUserConfirm(count(button.dataset.userLogout)); return; }
      if (button.dataset.action === 'retry-load' || button.dataset.action === 'refresh-all' || button.dataset.action === 'refresh-openclaw') { loadAll({ toast: true }); }
    });
    dom.main.addEventListener('input', function (event) {
      if (event.target && event.target.id === 'adm-user-search') { state.userQuery = event.target.value; updateUsersTable(); }
    });
    dom.confirmCancel.addEventListener('click', function () { if (!state.actionBusy) { dom.confirm.close(); } });
    dom.confirmOk.addEventListener('click', confirmUserLogout);
    dom.confirm.addEventListener('cancel', function () { if (state.actionBusy) { event.preventDefault(); } });
    dom.confirm.addEventListener('close', function () { if (!state.actionBusy) { state.confirmUser = null; } });
    dom.confirm.addEventListener('click', function (event) { if (event.target === dom.confirm && !state.actionBusy) { dom.confirm.close(); } });
  }

  function boot() {
    dom = {
      boot: byId('adm-boot'), login: byId('adm-login'), app: byId('adm-app'), main: byId('adm-main'), nav: byId('adm-nav'),
      loginForm: byId('adm-login-form'), loginAlert: byId('adm-login-alert'), username: byId('adm-username'), password: byId('adm-password'),
      pwToggle: byId('adm-pw-toggle'), loginSubmit: byId('adm-login-submit'), refresh: byId('adm-refresh'), logout: byId('adm-logout'),
      retry: byId('adm-retry'), offline: byId('adm-offline'), offlineText: byId('adm-offline-text'), adminName: byId('adm-admin-name'),
      topContext: byId('adm-topbar-context'), refreshed: byId('adm-refreshed'), navRiskCount: byId('adm-nav-risk-count'),
      confirm: byId('adm-confirm'), confirmTitle: byId('adm-confirm-title'), confirmText: byId('adm-confirm-text'),
      confirmCancel: byId('adm-confirm-cancel'), confirmOk: byId('adm-confirm-ok'),
      toast: byId('adm-toast'), toastText: byId('adm-toast-text'), toastClose: byId('adm-toast-close')
    };
    bindEvents();
    showView('boot');
    apiRequest('/me').then(function (data) {
      if (data.authenticated === true && isObject(data.admin)) {
        state.admin = { id: count(data.admin.id), username: boundedText(data.admin.username, 'admin', 64) };
        state.section = 'overview'; showView('app'); updateChrome(); dom.main.replaceChildren(); loadAll();
      } else {
        resetToLogin('');
      }
    }).catch(function (error) {
      resetToLogin('暂时没连上后台：' + (error instanceof Error ? error.message : '未知错误'));
    });
  }

  if (document.readyState === 'loading') { document.addEventListener('DOMContentLoaded', boot); } else { boot(); }
})();
