/*
 * 这个文件实现什么功能：夜航官网页脚的 Dear 账号门户，只做注册、登录、会话恢复、退出和读取 OpenClaw 微信通道的只读状态。
 * 它负责什么：用同源 Bearer 请求访问 /api/portal，令牌仅存当前标签页的 sessionStorage；以 DOM 文本节点展示服务端内容，并在登录后显示官方 Gateway 的接入就绪说明。
 * 它不负责什么：不生成、加载或轮询任何微信二维码，不处理公众号回调，不保存微信密码、OpenClaw 凭据或聊天正文，也不把网页账号说成微信授权。
 * 对外暴露什么：无全局对象；自动挂载到页面中的 #account-app，供夜航固定入口使用。
 * 依赖哪些关键模块：docs/config.js 的可选 apiBase、后端 /api/portal/auth/* 与 /api/portal/wechat；不依赖第三方库。
 */
(function () {
  'use strict';

  var API_PREFIX = '/api/portal';
  var TOKEN_KEY = 'dear.portal.token';
  var USERNAME_RE = /^[A-Za-z0-9_-]{3,32}$/;
  var PASSWORD_MIN = 8;
  var PASSWORD_MAX = 128;

  function el(tag, attrs) {
    var node = document.createElement(tag);
    var props = attrs || {};
    Object.keys(props).forEach(function (key) {
      var value = props[key];
      if (value === null || value === undefined || value === false) return;
      if (key === 'className') node.className = value;
      else if (key === 'text') node.textContent = String(value);
      else if (key === 'disabled' || key === 'hidden') node[key] = Boolean(value);
      else if (key.slice(0, 2) === 'on' && typeof value === 'function') node.addEventListener(key.slice(2).toLowerCase(), value);
      else if (key in node && key !== 'style' && key !== 'role') node[key] = value;
      else node.setAttribute(key, value === true ? '' : String(value));
    });
    for (var i = 2; i < arguments.length; i += 1) {
      var child = arguments[i];
      if (child === null || child === undefined || child === false) continue;
      if (Array.isArray(child)) child.forEach(function (part) { if (part !== null && part !== undefined) node.append(part instanceof Node ? part : document.createTextNode(String(part))); });
      else node.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return node;
  }

  function ApiError(message, code, status) {
    this.name = 'ApiError';
    this.message = message;
    this.code = code || 'request_failed';
    this.status = status || 0;
  }
  ApiError.prototype = Object.create(Error.prototype);

  function resolveConfig() {
    var cfg = window.DEAR_PORTAL_CONFIG || {};
    var raw = typeof cfg.apiBase === 'string' ? cfg.apiBase.trim() : '';
    if (!raw) {
      var local = location.protocol === 'https:' || location.protocol === 'http:';
      if (local && !/\.github\.io$/i.test(location.hostname)) return { ok: true, base: location.origin, label: '当前站点' };
      return { ok: false, label: '尚未设置', reason: '这是静态展示页，还没有填写 Dear 后端地址。静态托管本身不能接收账号或聊天数据。' };
    }
    try {
      var parsed = new URL(raw);
      if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') throw new Error('scheme');
      return { ok: true, base: parsed.href.replace(/\/+$/, ''), label: parsed.origin };
    } catch (error) {
      return { ok: false, label: '地址格式有误', reason: '后台接口地址需要是完整的 http(s) 地址；页面不会把登录信息发送到未配置的位置。' };
    }
  }

  function readToken() { try { return sessionStorage.getItem(TOKEN_KEY) || ''; } catch (error) { return ''; } }
  function writeToken(value) { try { sessionStorage.setItem(TOKEN_KEY, value); return true; } catch (error) { return false; } }
  function clearToken() { try { sessionStorage.removeItem(TOKEN_KEY); } catch (error) { /* 隐私模式可能禁用存储；内存里的令牌仍会清空。 */ } }

  function normalizeUser(value) {
    if (!value || typeof value !== 'object') return null;
    var id = Number(value.id);
    var username = typeof value.username === 'string' ? value.username : '';
    if (!Number.isInteger(id) || id <= 0 || !USERNAME_RE.test(username)) return null;
    return { id: id, username: username };
  }

  function buildUrl(path) { return state.config.base + API_PREFIX + path; }

  async function apiRequest(path, options) {
    var opts = options || {};
    var controller = new AbortController();
    var timer = setTimeout(function () { controller.abort(); }, 15000);
    var headers = { 'Accept': 'application/json' };
    var init = { method: opts.method || 'GET', headers: headers, credentials: 'omit', cache: 'no-store', redirect: 'error', signal: controller.signal };
    if (opts.token) headers.Authorization = 'Bearer ' + opts.token;
    if (opts.body !== undefined) { headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.body); }
    var response;
    try { response = await fetch(buildUrl(path), init); }
    catch (error) {
      clearTimeout(timer);
      if (error && error.name === 'AbortError') throw new ApiError('门户响应有点慢，请检查网络后再试。', 'timeout');
      throw new ApiError('连不上 Dear 门户。请确认后端已启动、地址正确，再试一次。', 'network');
    }
    clearTimeout(timer);
    var text = await response.text();
    var data;
    try { data = JSON.parse(text); } catch (error) { throw new ApiError('门户返回了暂时无法识别的内容。', 'bad_response', response.status); }
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new ApiError('门户返回了暂时无法识别的内容。', 'bad_response', response.status);
    if (!response.ok) {
      var message = typeof data.error === 'string' && data.error ? data.error : '请求没有成功，请稍后再试。';
      throw new ApiError(message, typeof data.code === 'string' ? data.code : 'request_failed', response.status);
    }
    return data;
  }

  var state = {
    config: resolveConfig(),
    token: '',
    user: null,
    view: 'restoring',
    mode: 'login',
    username: '',
    password: '',
    pwVisible: false,
    busy: null,
    error: '',
    notice: '',
    unavailableReason: '',
    channel: null,
    statusError: '',
    confirmAll: false,
    storageWarning: false,
    epoch: 0
  };
  var root = null;

  function setBusy(value) { state.busy = value; }

  function render() {
    if (!root) return;
    if (state.view === 'restoring') renderRestoring();
    else if (state.view === 'auth') renderAuth();
    else if (state.view === 'dash') renderDash();
    else renderUnavailable();
  }

  function renderRestoring() {
    root.className = 'account-shell';
    root.replaceChildren(el('div', { className: 'paper-card restoring-card' },
      el('div', { className: 'restoring-row', role: 'status' }, el('span', { className: 'spinner', 'aria-hidden': 'true' }), el('span', { text: '正在看看门口的灯…' }))
    ));
  }

  function renderUnavailable() {
    root.className = 'account-shell';
    var title = state.config.ok ? '门户暂时连不上' : '这个页面还没接通 Dear';
    var detail = state.unavailableReason || state.config.reason || '请稍后再试。';
    var retry = el('button', { className: 'btn btn-primary', type: 'button', disabled: Boolean(state.busy), text: state.busy ? '正在重试…' : '重试连接', onClick: function () { if (!state.busy) initialize(true); } });
    var privacy = el('a', { className: 'btn btn-ghost', href: './privacy.html', text: '阅读隐私说明' });
    root.replaceChildren(el('div', { className: 'paper-card notice-card' },
      el('div', { className: 'notice-icon', 'aria-hidden': 'true', text: '!' }),
      el('h3', { text: title }),
      el('p', { role: 'alert', text: detail }),
      el('p', { className: 'notice-extra', text: '页面不会改用其他网站作为后台，也不会在没有连接时假装注册、登录成功。' }),
      el('div', { className: 'notice-actions' }, retry, privacy)
    ));
  }

  function renderAuth() {
    root.className = 'account-shell';
    var isRegister = state.mode === 'register';
    var busy = Boolean(state.busy);
    var card = el('div', { className: 'paper-card auth-card' });
    card.append(el('div', { className: 'auth-intro' },
      el('p', { className: 'eyebrow', text: 'Dear · 门户' }),
      el('h3', { text: isRegister ? '先留一个名字。' : '门口还亮着灯，慢慢来。' }),
      el('p', { text: isRegister ? '真名、手机号都不必填。这里注册的是 Dear 官网账号，不是微信授权。' : '登录后查看 Dear 账号，以及 OpenClaw 微信技术服务当前是否就绪。这里不显示聊天记录。' })
    ));
    var tabs = el('div', { className: 'auth-tabs', role: 'tablist', 'aria-label': '门户账号入口' });
    [['login', '登录'], ['register', '注册']].forEach(function (pair) {
      tabs.append(el('button', { className: 'auth-tab', type: 'button', role: 'tab', id: 'auth-tab-' + pair[0], 'aria-controls': 'auth-panel', 'aria-selected': state.mode === pair[0] ? 'true' : 'false', disabled: busy, text: pair[1], onClick: function () { switchMode(pair[0]); } }));
    });
    card.append(tabs);
    var panel = el('div', { className: 'auth-panel', id: 'auth-panel', role: 'tabpanel', 'aria-labelledby': 'auth-tab-' + state.mode });
    if (state.notice) panel.append(el('div', { className: 'inline-notice', id: 'auth-notice', role: 'status', text: state.notice }));
    if (state.error) panel.append(el('div', { className: 'inline-alert', id: 'auth-alert', role: 'alert', text: state.error }));
    var form = el('form', { className: 'auth-form', id: 'auth-form', noValidate: true });
    var userInput = el('input', { id: 'auth-username', name: 'username', type: 'text', value: state.username, placeholder: '例如：xiaomo_friend', autocomplete: 'username', spellcheck: 'false', autocapitalize: 'none', maxLength: 32, disabled: busy, 'aria-describedby': 'auth-username-hint', 'aria-invalid': state.error ? 'true' : 'false' });
    userInput.addEventListener('input', function () { state.username = userInput.value; });
    var pwdInput = el('input', { id: 'auth-password', name: 'password', type: state.pwVisible ? 'text' : 'password', value: state.password, placeholder: isRegister ? '为自己设一个密码' : '输入你的密码', autocomplete: isRegister ? 'new-password' : 'current-password', maxLength: PASSWORD_MAX, disabled: busy, 'aria-describedby': 'auth-password-hint', 'aria-invalid': state.error ? 'true' : 'false' });
    pwdInput.addEventListener('input', function () { state.password = pwdInput.value; });
    var toggle = el('button', { className: 'pw-toggle', type: 'button', disabled: busy, 'aria-label': state.pwVisible ? '隐藏密码' : '显示密码', 'aria-pressed': state.pwVisible ? 'true' : 'false', text: state.pwVisible ? '隐藏' : '显示', onClick: function () { state.pwVisible = !state.pwVisible; render(); var next = document.getElementById('auth-password'); if (next) { next.focus(); try { next.setSelectionRange(next.value.length, next.value.length); } catch (error) { /* 某些输入法不支持设置光标。 */ } } } });
    form.append(el('div', { className: 'field' }, el('label', { htmlFor: 'auth-username', text: '用户名' }), userInput, el('p', { className: 'field-hint', id: 'auth-username-hint', text: '3–32 位，仅限英文字母、数字、下划线 _ 和短横线 -。' })));
    form.append(el('div', { className: 'field' }, el('label', { htmlFor: 'auth-password', text: '密码' }), el('div', { className: 'input-with-toggle' }, pwdInput, toggle), el('p', { className: 'field-hint', id: 'auth-password-hint', text: isRegister ? '8–128 位。密码只发给 Dear 后端校验，不写入浏览器存储。' : '请输入你为这个站点设置的密码，不是微信或 OpenClaw 的密码。' })));
    form.append(el('button', { className: 'btn btn-primary btn-block', id: 'auth-submit', type: 'submit', disabled: busy, text: busy ? (isRegister ? '正在注册…' : '正在登录…') : (isRegister ? '注册 Dear 账号' : '登录') }));
    form.addEventListener('submit', function (event) { event.preventDefault(); if (!state.busy) submitAuth(); });
    panel.append(form);
    var alternate = el('button', { className: 'link-btn', type: 'button', disabled: busy, text: isRegister ? '去登录' : '去注册一个', onClick: function () { switchMode(isRegister ? 'login' : 'register'); } });
    panel.append(el('p', { className: 'form-foot' }, isRegister ? '已经有账号？ ' : '还没有账号？ ', alternate));
    panel.append(el('p', { className: 'form-foot', text: '登录状态只保存在当前标签页，关闭标签或退出后清除。' }));
    if (!isRegister) panel.append(el('div', { className: 'auth-privacy-link' }, el('a', { className: 'link-arrow', href: './privacy.html', text: '你的数据会去哪里？读隐私说明 →' })));
    card.append(panel);
    // 每次重绘替换而非追加；状态切换（恢复→登录、注册与登录切换、退出）只保留一张卡片。
    root.replaceChildren(card);
  }

  function switchMode(mode) {
    if (state.busy || mode === state.mode) return;
    state.mode = mode === 'register' ? 'register' : 'login';
    state.error = ''; state.notice = ''; state.password = ''; state.pwVisible = false;
    render();
    var input = document.getElementById('auth-username');
    if (input) input.focus();
  }

  async function submitAuth() {
    var username = state.username.trim();
    var password = state.password;
    var isRegister = state.mode === 'register';
    state.error = ''; state.notice = '';
    if (!USERNAME_RE.test(username)) { state.error = '用户名需为 3–32 位英文字母、数字、下划线或短横线。'; renderAuth(); document.getElementById('auth-username').focus(); return; }
    if (isRegister && (password.length < PASSWORD_MIN || password.length > PASSWORD_MAX)) { state.error = '密码需为 8–128 位，请换一个更合适的长度。'; renderAuth(); document.getElementById('auth-password').focus(); return; }
    if (!password) { state.error = '请先输入密码。'; renderAuth(); document.getElementById('auth-password').focus(); return; }
    var epoch = state.epoch;
    setBusy(isRegister ? 'register' : 'login'); renderAuth();
    try {
      if (isRegister) {
        var registered = await apiRequest('/auth/register', { method: 'POST', body: { username: username, password: password } });
        if (epoch !== state.epoch) return;
        if (!registered || registered.ok !== true) throw new ApiError('注册没有成功，请稍后再试。', 'bad_response');
        state.username = username; state.password = ''; state.pwVisible = false; state.mode = 'login'; state.notice = '注册成功，请使用刚才的账号登录。'; setBusy(null); render();
        var nextUser = document.getElementById('auth-username'); if (nextUser) nextUser.focus();
      } else {
        var logged = await apiRequest('/auth/login', { method: 'POST', body: { username: username, password: password } });
        if (epoch !== state.epoch) return;
        var user = normalizeUser(logged && logged.user);
        if (!logged || logged.ok !== true || typeof logged.token !== 'string' || !logged.token || !user) throw new ApiError('登录响应不完整，请稍后再试。', 'bad_response');
        state.token = logged.token; state.storageWarning = !writeToken(logged.token); state.user = user; state.username = username; state.password = ''; state.pwVisible = false; state.error = ''; state.notice = ''; state.channel = null; state.statusError = ''; state.confirmAll = false; setBusy(null); state.epoch += 1; state.view = 'dash'; renderDash(); loadChannel(state.epoch);
      }
    } catch (error) {
      if (epoch !== state.epoch) return;
      setBusy(null); state.error = error instanceof ApiError ? error.message : '刚才没有成功，请稍后重试。'; renderAuth();
      var focusId = isRegister ? 'auth-password' : 'auth-password'; var target = document.getElementById(focusId); if (target) target.focus();
    }
  }

  async function loadChannel(epoch) {
    state.statusError = ''; renderDash();
    try {
      var channel = await apiRequest('/wechat', { token: state.token });
      if (epoch !== state.epoch || state.view !== 'dash') return;
      if (!channel || channel.provider !== 'openclaw') throw new ApiError('通道状态暂不可识别，请稍后重新检查。', 'bad_response');
      state.channel = channel; renderDash();
    } catch (error) {
      if (epoch !== state.epoch || state.view !== 'dash') return;
      if (error instanceof ApiError && error.status === 401) { resetSession('登录状态已失效，请重新登录。', state.username); return; }
      state.statusError = error instanceof ApiError ? error.message : '暂时无法读取通道状态，请稍后重新检查。'; renderDash();
    }
  }

  function resetSession(notice, username) {
    state.epoch += 1; clearToken(); state.token = ''; state.user = null; state.channel = null; state.statusError = ''; state.confirmAll = false; state.busy = null; state.password = ''; state.pwVisible = false; state.mode = 'login'; state.error = ''; state.notice = notice || ''; state.username = username || ''; state.view = 'auth'; render();
  }

  async function logout(allDevices) {
    if (state.busy) return;
    var epoch = state.epoch; setBusy(allDevices ? 'logout-all' : 'logout'); state.statusError = ''; renderDash();
    var notice = allDevices ? '已退出全部设备。聊天记录与 OpenClaw 的微信授权不会被这次退出删除。' : '已退出登录。';
    try {
      var data = await apiRequest(allDevices ? '/auth/logout_all' : '/auth/logout', { method: 'POST', token: state.token, body: {} });
      if (epoch !== state.epoch) return;
      if (!data || data.ok !== true) throw new ApiError('logout failed', 'bad_response');
    } catch (error) {
      if (epoch !== state.epoch) return;
      notice = allDevices ? '已在当前浏览器清除登录状态；未能确认所有服务端会话都已撤销，请稍后重新登录并再次退出全部设备。' : '已在当前标签页清除登录状态；未能确认服务端会话已撤销，请稍后重新登录并再次退出。';
    }
    resetSession(notice, state.user ? state.user.username : '');
  }

  function channelTone(channel) {
    if (!channel) return 'waiting';
    if (channel.connected === true) return 'connected';
    return 'waiting';
  }

  function displayCheckedAt(value) {
    if (typeof value !== 'string' || !value) return '刚刚检查';
    var date = new Date(value);
    if (Number.isNaN(date.getTime())) return '刚刚检查';
    try { return new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }).format(date); } catch (error) { return date.toISOString(); }
  }

  function renderDash() {
    if (!root) return;
    root.className = 'account-shell is-app';
    var busy = Boolean(state.busy);
    var wrap = el('div', { className: 'dash' });
    var identity = el('div', { className: 'dash-identity' },
      el('p', { className: 'eyebrow', text: '你的 Dear 门户' }),
      el('h3', { className: 'dash-hello' }, '你好，', el('span', { className: 'js-username', text: state.user.username }), '。'),
      el('p', { className: 'dash-sub', text: '已登录。下面只显示部署主机报告的 OpenClaw 微信技术服务就绪状态。' })
    );
    var tools = el('div', { className: 'dash-tools' },
      el('button', { className: 'btn btn-quiet', type: 'button', id: 'logout-button', disabled: busy, text: busy === 'logout' ? '正在退出…' : '退出登录', onClick: function () { logout(false); } }),
      el('button', { className: 'btn btn-quiet', type: 'button', id: 'logout-all-button', disabled: busy, text: busy === 'logout-all' ? '正在退出…' : '退出全部设备', onClick: function () { if (busy) return; state.confirmAll = true; renderDash(); } })
    );
    wrap.append(el('div', { className: 'dash-top' }, identity, tools));
    if (state.storageWarning) wrap.append(el('p', { className: 'inline-alert', role: 'alert', text: '当前浏览器不能保存本页登录状态；刷新或关闭页面后需要重新登录。' }));
    if (state.confirmAll) {
      wrap.append(el('div', { className: 'confirm-box logoutall-confirm', id: 'logout-all-confirm', role: 'alertdialog', tabindex: '-1' },
        el('h4', { text: '要退出这台账号在所有设备上的登录吗？' }),
        el('p', { text: '这会撤销 Dear 官网的登录会话，不会删除聊天记录，也不会更改 OpenClaw Gateway 里的微信授权。' }),
        el('div', { className: 'confirm-actions' },
          el('button', { className: 'btn btn-danger', type: 'button', id: 'confirm-logout-all', disabled: busy, text: busy === 'logout-all' ? '正在退出…' : '确认退出全部设备', onClick: function () { logout(true); } }),
          el('button', { className: 'btn btn-ghost', type: 'button', id: 'cancel-logout-all', disabled: busy, text: '先不退', onClick: function () { if (busy) return; state.confirmAll = false; renderDash(); var again = document.getElementById('logout-all-button'); if (again) again.focus(); } })
        )
      ));
    }
    var channel = state.channel;
    var tone = channelTone(channel);
    var statusCard = el('section', { className: 'status-card', 'data-tone': tone, 'aria-label': 'OpenClaw 微信技术服务状态', 'aria-busy': channel ? 'false' : 'true' });
    var title = channel && typeof channel.title === 'string' ? channel.title : (state.statusError ? '这次没有读到通道状态' : '正在读取 OpenClaw 通道状态…');
    var content = el('div', { className: 'status-content' },
      el('div', { className: 'status-head' },
        el('div', { className: 'status-orb', 'aria-hidden': 'true' }, el('i', { className: 'orb-core' })),
        el('div', { className: 'status-content' }, el('p', { className: 'status-kicker', text: 'OPENCLAW · 微信技术服务流' }), el('h3', { className: 'status-title', tabindex: '-1', text: title }))
      )
    );
    if (!channel && !state.statusError) {
      content.append(el('p', { className: 'status-loading', role: 'status' }, el('span', { className: 'spinner', 'aria-hidden': 'true' }), el('span', { text: '只读检查中，不会启动扫码或发送消息。' })));
    } else if (state.statusError) {
      content.append(el('p', { className: 'inline-alert', id: 'channel-alert', role: 'alert', text: state.statusError }));
    } else {
      content.append(el('p', { className: 'status-lead', text: channel.summary || '当前状态尚不明确。' }));
      var stateText = (channel.state_label || '状态未知') + (channel.connected === true ? ' · 已连接' : ' · 未连接');
      content.append(el('dl', { className: 'meta-list' },
        el('div', null, el('dt', { text: '技术通道' }), el('dd', { text: 'OpenClaw Gateway · 腾讯维护的微信插件' })),
        el('div', null, el('dt', { text: '通道标识' }), el('dd', { text: channel.channel_id || 'openclaw-weixin' })),
        el('div', null, el('dt', { text: '当前状态' }), el('dd', { id: 'channel-state' }, el('span', { className: 'pill' + (channel.connected === true ? ' pill-ok' : ''), text: stateText }))),
        el('div', null, el('dt', { text: '最近检查' }), el('dd', { text: displayCheckedAt(channel.checked_at) }))
      ));
      content.append(el('div', { className: 'callout callout--warn', id: 'channel-boundary', text: channel.detail || '尚不能确认微信通道在线。' }));
      content.append(el('p', { className: 'fine-note', text: '这里只报告就绪状态，不是微信登录页，也不会生成二维码。官方扫码登录由部署者在 OpenClaw Gateway 所在机器另行发起；是否真正可收发消息仍以该 Gateway 的检查为准。' }));
      content.append(el('div', { className: 'status-actions' },
        el('button', { className: 'btn btn-ghost', type: 'button', id: 'refresh-channel-button', disabled: busy, text: busy === 'refresh' ? '正在检查…' : '重新检查状态', onClick: async function () { if (state.busy) return; var epoch = state.epoch; setBusy('refresh'); renderDash(); try { var fresh = await apiRequest('/wechat', { token: state.token }); if (epoch !== state.epoch || state.view !== 'dash') return; if (!fresh || fresh.provider !== 'openclaw') throw new ApiError('通道状态暂不可识别，请稍后重新检查。', 'bad_response'); state.channel = fresh; state.statusError = ''; } catch (error) { if (epoch !== state.epoch || state.view !== 'dash') return; if (error instanceof ApiError && error.status === 401) { resetSession('登录状态已失效，请重新登录。', state.username); return; } state.statusError = error instanceof ApiError ? error.message : '暂时无法读取通道状态，请稍后重新检查。'; } setBusy(null); renderDash(); } })
      ));
    }
    statusCard.append(content);
    var aside = el('aside', { className: 'dash-aside' });
    aside.append(el('section', { className: 'aside-card' },
      el('h3', { text: '微信那一步，发生在 OpenClaw Gateway' }),
      el('ol', null,
        el('li', { text: '部署者在运行 Gateway 的机器安装并启用腾讯维护的 OpenClaw 微信插件。' }),
        el('li', { text: '部署者在同一台机器发起官方扫码登录，由本人用手机微信确认。' }),
        el('li', { text: '接入后由 OpenClaw 管理通道；Dear 官网不生成二维码，也不接收微信登录凭据。' })
      ),
      el('p', { className: 'fine-note' }, '官方说明：', el('a', { className: 'link-arrow', href: 'https://docs.openclaw.ai/channels/wechat', target: '_blank', rel: 'noopener noreferrer', text: 'OpenClaw · 微信通道文档 ↗' }))
    ));
    aside.append(el('section', { className: 'aside-card' },
      el('h3', { text: '这里只管理 Dear 官网账号' }),
      el('p', { text: '注册、登录和会话恢复都在 Dear 完成。请不要把微信密码或 OpenClaw 的状态目录交给这个网页；它不是微信授权页。' }),
      el('p', { className: 'fine-note', text: '登录不会自动开启微信通道；退出也不会替你在 Gateway 侧解绑。' })
    ));
    aside.append(el('section', { className: 'aside-card aside-card--soft' },
      el('h3', { text: '退出、解绑与删除，不是一回事' }),
      el('p', { text: '退出只结束 Dear 门户会话。微信授权由 OpenClaw 的运行环境管理；聊天记录不会随退出删除，目前也没有用户自助删除或导出入口。部署者仍需按隐私说明人工处理删除请求。' }),
      el('a', { className: 'link-arrow', href: './privacy.html', text: '看清数据怎么被保存 →' })
    ));
    wrap.append(el('div', { className: 'dash-grid' }, statusCard, aside));
    root.replaceChildren(wrap);
    if (state.confirmAll) { var confirm = document.getElementById('logout-all-confirm'); if (confirm) confirm.focus(); }
  }

  async function initialize(force) {
    state.config = resolveConfig();
    if (!state.config.ok) { state.view = 'unavailable'; state.unavailableReason = state.config.reason; render(); return; }
    if (!force) state.token = readToken();
    if (!state.token) { state.view = 'auth'; render(); return; }
    var epoch = ++state.epoch; state.view = 'restoring'; state.unavailableReason = ''; render();
    try {
      var data = await apiRequest('/auth/me', { token: state.token });
      if (epoch !== state.epoch) return;
      var user = data && data.authenticated === true ? normalizeUser(data.user) : null;
      if (!user) { resetSession('登录状态已失效，请重新登录。', ''); return; }
      state.user = user; state.username = user.username; state.view = 'dash'; state.channel = null; state.statusError = ''; renderDash(); loadChannel(epoch);
    } catch (error) {
      if (epoch !== state.epoch) return;
      if (error instanceof ApiError && error.status === 401) { resetSession('登录状态已失效，请重新登录。', ''); return; }
      state.view = 'unavailable'; state.unavailableReason = error instanceof ApiError ? error.message : '暂时无法确认登录状态，请稍后再试。'; render();
    }
  }

  function boot() {
    root = document.getElementById('account-app');
    if (!root) return;
    // 演示翻页需要知道何时真正进入了仪表盘；只观察挂载点，不读取令牌或业务数据。
    var showingDashboard = false;
    if (typeof MutationObserver === 'function') {
      root.__dearPortalObserver = new MutationObserver(function () {
        var now = Boolean(root.querySelector('.dash'));
        if (now && !showingDashboard) { var slide = root.closest('.slide'); if (slide) slide.scrollTop = 0; }
        showingDashboard = now;
      });
    }
    renderRestoring();
    initialize(false);
    if (root.__dearPortalObserver) root.__dearPortalObserver.observe(root, { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot, { once: true });
  else boot();
})();
