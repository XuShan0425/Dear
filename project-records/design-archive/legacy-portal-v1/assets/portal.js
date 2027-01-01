/*
 * 文件：docs/assets/portal.js
 * 这个文件实现什么功能：Dear · 小墨 静态官网的唯一前端业务脚本，驱动账户注册 / 登录、会话恢复、
 *   微信绑定状态展示、专属二维码图片获取与倒计时、可见时轮询、解绑、退出与退出全部设备，以及全部失败提示。
 * 它负责什么：
 *   1. 只从 window.DEAR_PORTAL_CONFIG.apiBase（由 docs/config.js 提供）解析后端地址；绝不从 URL 参数、
 *      localStorage 或其他页面输入改写 API 主机。
 *   2. 用 Authorization: Bearer 访问 /api/portal/*；登录 token 只写 sessionStorage，不写 localStorage、URL、日志。
 *   3. 用 DOM API + textContent 渲染所有服务端与用户文本，不拼接 innerHTML，防 XSS。
 *   4. 所有二维码图片都经带 Authorization 的 fetch 取回 Blob，再以 URL.createObjectURL 赋给 img.src；
 *      不把令牌放进图片 URL，不用 canvas 读取图片。更新、过期、解绑、退出时 revoke 旧 object URL。
 * 它不负责什么：
 *   - 不实现后端业务、不做微信扫码或关注、不内嵌聊天、不收集统计、不保存聊天内容、不加载任何第三方资源。
 *   - 不在前端判断密码是否正确、不生成或修改 token、不决定保留期限；这些都由后端负责。
 * 对外暴露什么：无全局函数。脚本加载后自动接管 #account-app 容器；若页面没有该容器（如纯静态隐私页）则立即退出。
 * 依赖哪些关键模块：docs/config.js（必须先加载）、#account-app 容器、浏览器原生 fetch / AbortController /
 *   sessionStorage / URL.createObjectURL / DOM。无第三方库。
 */
(function () {
  'use strict';

  // ---------- 1. 常量与工具 ----------
  var API_PREFIX = '/api/portal';
  var TOKEN_KEY = 'dear.portal.token';
  var POLL_INTERVAL_MS = 4000;       // 仅等待扫码时轮询，约每 4 秒一次
  var REQUEST_TIMEOUT_MS = 15000;
  var IMAGE_TIMEOUT_MS = 20000;
  var USERNAME_RE = /^[A-Za-z0-9_-]{3,32}$/;
  var PASSWORD_MIN = 8;
  var PASSWORD_MAX = 128;
  var BIND_SUCCESS_TEXT = '绑定成功！你的微信已经连接到当前账号。现在可以打开微信公众号会话窗，给小墨发文字。';
  var UNBIND_SUCCESS_TEXT = '已解绑微信。Dear 账号仍保持登录；后端已保存的聊天记录没有被删除。';

  function ApiError(message, extra) {
    var info = extra || {};
    this.name = 'ApiError';
    this.message = message || '操作没有成功，请稍后重试。';
    this.status = typeof info.status === 'number' ? info.status : 0;
    this.code = info.code || '';
    this.network = info.network === true;
    this.serverMessage = info.serverMessage === true;
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  // DOM 构造辅助：所有文本都走 createTextNode / textContent，属性走 setAttribute，绝不使用 innerHTML。
  function el(tag, props) {
    var node = document.createElement(tag);
    if (props) {
      Object.keys(props).forEach(function (key) {
        var val = props[key];
        if (val === null || val === undefined || val === false) return;
        if (key === 'class') { node.className = val; return; }
        if (key === 'value') { node.value = String(val); return; }
        if (key === 'style' && typeof val === 'object') { Object.assign(node.style, val); return; }
        if (key === 'dataset' && typeof val === 'object') { Object.assign(node.dataset, val); return; }
        if (key.indexOf('on') === 0 && typeof val === 'function') { node.addEventListener(key.slice(2).toLowerCase(), val); return; }
        if (val === true) { node.setAttribute(key, ''); return; }
        node.setAttribute(key, String(val));
      });
    }
    var append = function (child) {
      if (child === null || child === undefined || child === false || child === '') return;
      if (Array.isArray(child)) { child.forEach(append); return; }
      if (child instanceof Node) { node.appendChild(child); return; }
      node.appendChild(document.createTextNode(String(child)));
    };
    for (var i = 2; i < arguments.length; i += 1) append(arguments[i]);
    return node;
  }

  function isGithubPagesHost() {
    return /(^|\.)github\.io$/i.test(window.location.hostname || '');
  }

  // 解析公共运行时配置。任何异常配置都只显示说明，不发起请求，也不回退到其他主机。
  function resolveConfig() {
    var cfg = window.DEAR_PORTAL_CONFIG;
    if (cfg !== undefined && cfg !== null && typeof cfg !== 'object') return { mode: 'invalid' };
    if (!cfg || cfg.apiBase === undefined || cfg.apiBase === null) cfg = { apiBase: '' };
    if (typeof cfg.apiBase !== 'string') return { mode: 'invalid' };
    var raw = cfg.apiBase.trim();
    if (!raw) {
      var proto = window.location.protocol;
      var httpish = proto === 'http:' || proto === 'https:';
      // 空 apiBase：只有同源 http(s) 页面才允许使用相对 /api/portal；GitHub Pages 或本地文件绝不拿自己当后端。
      if (httpish && !isGithubPagesHost()) return { mode: 'same-origin', base: '' };
      return { mode: 'pending' };
    }
    if (raw.length > 500) return { mode: 'invalid' };
    var parsed;
    try { parsed = new URL(raw); } catch (e) { return { mode: 'invalid' }; }
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return { mode: 'invalid' };
    if (!parsed.hostname) return { mode: 'invalid' };
    if (parsed.username || parsed.password || parsed.search || parsed.hash) return { mode: 'invalid' };
    return { mode: 'configured', base: raw.replace(/\/+$/, '') };
  }

  function apiDisplayBase() {
    return state.api && state.api.mode === 'configured' ? state.api.base : '同源（本页所在后端）';
  }

  function buildApiUrl(path) {
    return (state.api.base || '') + API_PREFIX + path;
  }

  // ---------- 2. 会话存储：只允许 sessionStorage，异常自动降级为页面内存 ----------
  var storage = {
    read: function () {
      try { return window.sessionStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; }
    },
    write: function (value) {
      try { window.sessionStorage.setItem(TOKEN_KEY, value); return true; } catch (e) { return false; }
    },
    remove: function () {
      try { window.sessionStorage.removeItem(TOKEN_KEY); } catch (e) { /* 存储不可用时仅清理内存状态 */ }
    }
  };

  // ---------- 3. 运行时状态 ----------
  var state = {
    api: { mode: 'pending', base: '' },
    epoch: 0,                    // 每次登录 / 退出 / 失效递增，旧请求回来后据此丢弃结果
    sessionAbort: null,          // 当前登录会话的 AbortController，退出时中止挂起请求
    token: null,
    user: null,
    view: 'restoring',           // restoring | pending | invalid-config | offline | auth | app
    offlineError: null,
    storageWarning: false,
    // 登录 / 注册表单
    authMode: 'login',
    authBusy: false,
    authError: null,
    authNotice: null,
    authForm: { username: '', password: '' },
    pwVisible: false,
    // 仪表盘
    actionBusy: null,            // checking | generating | refreshing | unbinding | loggingout | loggingoutall
    snapshot: null,
    qr: null,
    loadError: null,
    dashError: null,
    dashNotice: null,
    pollWarning: null,
    confirm: null,               // null | 'unbind' | 'logoutall'
    focusAfterRender: null
  };

  var pollTimer = null;
  var pollCtrl = null;
  var pollSeq = 0;
  var tickTimer = null;
  var announcer = null;
  var announceTimer = null;

  function announce(message) {
    if (!announcer) return;
    if (announceTimer) { window.clearTimeout(announceTimer); announceTimer = null; }
    announcer.textContent = '';
    announceTimer = window.setTimeout(function () {
      announcer.textContent = message;
      announceTimer = null;
    }, 30);
  }

  // ---------- 4. 网络层：超时、取消与统一错误 ----------
  function defaultHttpMessage(status) {
    if (status === 400) return '请求内容有误，请检查后重试。';
    if (status === 401) return '需要登录，或登录状态已失效。';
    if (status === 403) return '请求被拒绝（403），当前站点可能不在后端允许的跨域来源列表中，或没有权限执行该操作。';
    if (status === 404) return '服务后端没有找到这个接口（404），请确认后端地址与版本是否正确。';
    if (status === 409) return '当前状态不允许这个操作，请刷新页面状态后重试。';
    if (status === 413) return '请求内容过大。';
    if (status === 429) return '操作太频繁，请稍后再试。';
    if (status === 500) return '服务后端出了点问题（500），请稍后重试。';
    if (status === 502) return '服务后端的上游请求失败（502），请稍后重试。';
    if (status === 503) return '所需服务尚未配置或暂时不可用（503）。';
    if (status === 504) return '服务后端响应超时（504），请稍后重试。';
    return '请求没有成功（' + status + '），请稍后重试。';
  }

  // 用 AbortController 同时处理超时与外部取消；网络错误统一成不泄露内部细节的中文提示。
  async function runWithTimeout(timeoutMs, outerSignal, fn) {
    var ctrl = new AbortController();
    var timedOut = false;
    var timer = window.setTimeout(function () { timedOut = true; ctrl.abort(); }, timeoutMs);
    var forward = function () { ctrl.abort(); };
    if (outerSignal) {
      if (outerSignal.aborted) ctrl.abort();
      else outerSignal.addEventListener('abort', forward, { once: true });
    }
    try {
      return await fn(ctrl.signal);
    } catch (err) {
      if (timedOut) throw new ApiError('请求超时，请稍后重试。', { code: 'timeout', network: true });
      if (ctrl.signal.aborted) throw new ApiError('请求已取消。', { code: 'aborted' });
      if (err instanceof ApiError) throw err;
      throw new ApiError('无法连接到服务后端，请检查网络后重试。', { code: 'network', network: true });
    } finally {
      window.clearTimeout(timer);
      if (outerSignal) outerSignal.removeEventListener('abort', forward);
    }
  }

  /*
   * 门户 API 请求。options:
   *   method, body（对象，序列化为 JSON）, auth（是否按需带 Authorization；默认 true）,
   *   allowAnonymous（仅 /auth/me 使用：没有 token 时不带 Authorization 也不报错）,
   *   signal, timeout。
   * 安全要点：credentials:'omit' 不发送 Cookie；redirect:'error' 防止携令牌的请求被重定向到其他主机；
   *   不打印、不返回 token；错误响应优先展示后端的中文 {error}，但始终通过 textContent 输出。
   */
  async function apiRequest(path, options) {
    var opts = options || {};
    var method = opts.method || 'GET';
    var auth = opts.auth !== false;
    var token = auth && state.token ? state.token : null;
    if (auth && !opts.allowAnonymous && !token) {
      throw new ApiError('登录状态已失效，请重新登录。', { status: 401, code: 'portal_auth_required' });
    }
    var url = buildApiUrl(path);
    return runWithTimeout(opts.timeout || REQUEST_TIMEOUT_MS, opts.signal || null, async function (fetchSignal) {
      var headers = new Headers();
      headers.set('Accept', 'application/json');
      if (token) headers.set('Authorization', 'Bearer ' + token);
      var init = { method: method, headers: headers, credentials: 'omit', cache: 'no-store', redirect: 'error', signal: fetchSignal };
      if (opts.body !== undefined) {
        headers.set('Content-Type', 'application/json');
        init.body = JSON.stringify(opts.body);
      }
      var response;
      try {
        response = await fetch(url, init);
      } catch (e) {
        if (fetchSignal.aborted) throw e;
        throw new ApiError('无法连接到服务后端，请检查网络后重试。', { code: 'network', network: true });
      }
      var status = response.status;
      var contentType = (response.headers.get('content-type') || '').toLowerCase();
      var data = null;
      if (contentType.indexOf('application/json') !== -1) {
        try { data = await response.json(); } catch (e) { data = null; }
      }
      if (!response.ok) {
        var serverMessage = null;
        var code = '';
        if (data && typeof data === 'object') {
          if (typeof data.error === 'string' && data.error.trim()) serverMessage = data.error.trim();
          if (typeof data.code === 'string') code = data.code;
        }
        throw new ApiError(serverMessage || defaultHttpMessage(status), {
          status: status, code: code, serverMessage: serverMessage !== null
        });
      }
      if (contentType.indexOf('application/json') === -1 || !data || typeof data !== 'object' || Array.isArray(data)) {
        throw new ApiError('服务后端返回了无法识别的响应，请稍后重试或联系部署者。', { status: status, code: 'bad_response' });
      }
      return data;
    });
  }

  function classifyError(err) {
    if (!(err instanceof ApiError)) return { kind: 'http', message: '操作没有成功，请稍后重试。' };
    if (err.network || err.code === 'network' || err.code === 'timeout') {
      return { kind: 'network', message: err.message || '无法连接到服务后端，请检查网络后重试。' };
    }
    return { kind: 'http', message: err.message || '服务返回异常，请稍后重试。' };
  }

  // ---------- 5. 数据形状校验（只信任后端字段名，不信任其内容为 HTML） ----------
  function isValidUser(user) {
    return !!(user && typeof user === 'object' &&
      typeof user.username === 'string' && user.username.length > 0 &&
      (typeof user.id === 'number' || typeof user.id === 'string'));
  }

  function normalizeUser(user) {
    return { id: user.id, username: user.username };
  }

  /*
   * 规范化 GET /wechat 与 POST /wechat/qr 的快照。无法识别的关键字段返回 null；
   * qr.status === 'ready' 但 expires_at 不可解析时标记为 invalid，绝不把失效码当有效码展示。
   */
  function normalizeWechatSnapshot(raw) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    if (typeof raw.available !== 'boolean' || typeof raw.bound !== 'boolean') return null;
    var available = raw.available;
    var bound = raw.bound;
    var mode = raw.mode === 'aes' || raw.mode === 'plain' ? raw.mode : null;
    var boundAtMs = null;
    var boundAtRaw = null;
    if (typeof raw.bound_at === 'string' && raw.bound_at.trim()) {
      var parsedBound = Date.parse(raw.bound_at);
      if (Number.isFinite(parsedBound)) { boundAtMs = parsedBound; boundAtRaw = raw.bound_at; }
      else if (bound) boundAtRaw = 'invalid';
    }
    var qr = { status: 'none' };
    if (!bound && raw.qr && typeof raw.qr === 'object' && raw.qr.status === 'ready') {
      if (typeof raw.qr.expires_at === 'string' && raw.qr.expires_at.trim()) {
        var ms = Date.parse(raw.qr.expires_at);
        if (Number.isFinite(ms)) qr = { status: 'ready', expiresAtMs: ms, expiresAtRaw: raw.qr.expires_at };
        else qr = { status: 'invalid' };
      } else {
        qr = { status: 'invalid' };
      }
    }
    return { available: available, bound: bound, mode: mode, boundAtMs: boundAtMs, boundAtRaw: boundAtRaw, qr: qr };
  }

  function snapshotSignature(snap) {
    if (!snap) return '';
    var qr = snap.qr || { status: 'none' };
    return JSON.stringify([
      snap.available === true, snap.bound === true, snap.mode || '', snap.boundAtRaw || '',
      qr.status || '', qr.expiresAtRaw || ''
    ]);
  }

  // ---------- 6. 时间格式 ----------
  function pad2(n) { return String(n).padStart(2, '0'); }

  function formatDateTime(ms) {
    var d = new Date(ms);
    if (!Number.isFinite(ms) || Number.isNaN(d.getTime())) return '';
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' +
      pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
  }

  function formatRemaining(remainingMs) {
    var totalSeconds = Math.max(0, Math.ceil(remainingMs / 1000));
    var minutes = Math.floor(totalSeconds / 60);
    var seconds = totalSeconds % 60;
    return pad2(minutes) + ':' + pad2(seconds);
  }

  // ---------- 7. 二维码 object URL 与计时器生命周期 ----------
  function revokeQrUrl(qr) {
    if (qr && qr.objectUrl) {
      try { URL.revokeObjectURL(qr.objectUrl); } catch (e) { /* 已被浏览器回收时忽略 */ }
      qr.objectUrl = null;
    }
  }

  // 停止轮询（含已排定的定时器和在途请求），并让旧回调因代次不符而失效。
  function stopPolling() {
    pollSeq += 1;
    if (pollTimer) { window.clearTimeout(pollTimer); pollTimer = null; }
    if (pollCtrl) {
      var ctrl = pollCtrl;
      pollCtrl = null;
      try { ctrl.abort(); } catch (e) { /* 已结束时忽略 */ }
    }
  }

  // 清除当前二维码状态：revoke 图片 URL、取消计时器与在途图片请求。
  function clearQr() {
    var qr = state.qr;
    if (!qr) return;
    revokeQrUrl(qr);
    if (tickTimer) { window.clearTimeout(tickTimer); tickTimer = null; }
    if (state.imageCtrl) {
      var ctrl = state.imageCtrl;
      state.imageCtrl = null;
      try { ctrl.abort(); } catch (e) { /* 已结束时忽略 */ }
    }
    state.qr = null;
  }

  // 把当前二维码标为过期且不可再用：禁图、revoke URL、停轮询、取消在途图片请求。返回是否本次发生变化。
  function markQrExpired(qr) {
    if (!qr || qr.status !== 'ready' || qr.expired) return false;
    qr.expired = true;
    qr.imagePending = false;
    qr.imageState = 'expired';
    qr.imageError = null;
    revokeQrUrl(qr);
    if (tickTimer) { window.clearTimeout(tickTimer); tickTimer = null; }
    if (state.imageCtrl) {
      var ctrl = state.imageCtrl;
      state.imageCtrl = null;
      try { ctrl.abort(); } catch (e) { /* 已结束时忽略 */ }
    }
    stopPolling();
    return true;
  }

  function expireQr(qr) {
    if (state.qr !== qr) return;
    if (markQrExpired(qr)) {
      announce('绑定码已过期，请刷新二维码换一张。');
      render();
    }
  }

  function updateQrCountdownDom(qr, remaining) {
    var app = document.getElementById('account-app');
    if (!app || state.qr !== qr) return;
    var countdown = app.querySelector('[data-qr-countdown]');
    if (countdown) countdown.textContent = formatRemaining(remaining);
    var fill = app.querySelector('.qr-meter-fill');
    if (fill) {
      var pct = qr.totalMs > 0 ? Math.max(0, Math.min(100, (remaining / qr.totalMs) * 100)) : 0;
      fill.style.width = pct.toFixed(2) + '%';
    }
  }

  // 每秒对齐更新倒计时；到期即过期，不把 <=0 的码继续当有效码展示。
  function updateQrClock() {
    var qr = state.qr;
    if (!qr || qr.status !== 'ready' || qr.expired) return;
    var remaining = qr.expiresAtMs - Date.now();
    if (remaining <= 0) { expireQr(qr); return; }
    updateQrCountdownDom(qr, remaining);
    if (tickTimer) window.clearTimeout(tickTimer);
    var delay = Math.min(1000, Math.max(120, remaining % 1000 || 1000));
    tickTimer = window.setTimeout(function () {
      tickTimer = null;
      updateQrClock();
    }, delay);
  }

  function startQrTicker() {
    if (tickTimer) { window.clearTimeout(tickTimer); tickTimer = null; }
    updateQrClock();
  }

  /*
   * 带 Bearer 获取二维码图片：response.ok 且 content-type 为 image/* 才读 Blob；
   * 生成 blob: URL 并渲染 img.src。旧图在替换 / 过期 / 解绑 / 退出时 revoke。
   */
  async function loadQrImage(qrRef) {
    if (!qrRef || qrRef.status !== 'ready' || qrRef.expired) return;
    var epoch = state.epoch;
    var token = state.token;
    var ctrl = new AbortController();
    if (state.imageCtrl) { try { state.imageCtrl.abort(); } catch (e) { /* 忽略 */ } }
    state.imageCtrl = ctrl;
    qrRef.imagePending = true;
    qrRef.imageState = 'loading';
    qrRef.imageError = null;
    var url = buildApiUrl('/wechat/qr-image');
    try {
      var blob = await runWithTimeout(IMAGE_TIMEOUT_MS, ctrl.signal, async function (fetchSignal) {
        if (!token) throw new ApiError('登录状态已失效，请重新登录。', { status: 401, code: 'portal_auth_required' });
        var response;
        try {
          response = await fetch(url, {
            method: 'GET',
            headers: { 'Authorization': 'Bearer ' + token },
            credentials: 'omit', cache: 'no-store', redirect: 'error', signal: fetchSignal
          });
        } catch (e) {
          if (fetchSignal.aborted) throw e;
          throw new ApiError('二维码图片加载失败，请检查网络后点“刷新二维码”重试。', { code: 'network', network: true });
        }
        if (!response.ok) {
          if (response.status === 401) throw new ApiError('登录状态已失效，请重新登录。', { status: 401, code: 'portal_auth_required' });
          if (response.status === 404) throw new ApiError('二维码图片不存在或已过期，请刷新二维码重试。', { status: 404, code: 'qr_image' });
          if (response.status === 502) throw new ApiError('二维码图片暂时加载失败（上游服务异常），请稍后刷新重试。', { status: 502, code: 'qr_image' });
          if (response.status === 503) throw new ApiError('微信接入当前不可用，暂时无法加载二维码图片，请稍后刷新重试。', { status: 503, code: 'qr_image' });
          throw new ApiError('二维码图片暂时加载失败（' + response.status + '），请稍后刷新重试。', { status: response.status, code: 'qr_image' });
        }
        var ct = (response.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
        if (ct.indexOf('image/') !== 0) throw new ApiError('后端返回的内容不是二维码图片，请刷新重试。', { status: response.status, code: 'qr_image_type' });
        var b;
        try { b = await response.blob(); } catch (e) {
          if (fetchSignal.aborted) throw e;
          throw new ApiError('二维码图片下载中断，请刷新重试。', { code: 'qr_image_network', network: true });
        }
        if (!b || b.size === 0) throw new ApiError('后端返回了空的二维码图片，请刷新重试。', { status: response.status, code: 'qr_image_empty' });
        return b;
      });
      if (epoch !== state.epoch || state.qr !== qrRef || ctrl.signal.aborted) return;
      qrRef.imagePending = false;
      if (qrRef.expired || Date.now() >= qrRef.expiresAtMs) {
        if (markQrExpired(qrRef)) {
          announce('绑定码已过期，请刷新二维码换一张。');
          if (epoch === state.epoch) render();
        }
        return;
      }
      var objectUrl;
      try { objectUrl = URL.createObjectURL(blob); } catch (e) {
        throw new ApiError('浏览器无法创建二维码图片地址，请刷新重试。', { code: 'qr_image_object_url' });
      }
      if (epoch !== state.epoch || state.qr !== qrRef || ctrl.signal.aborted) {
        try { URL.revokeObjectURL(objectUrl); } catch (e) { /* 忽略 */ }
        return;
      }
      if (qrRef.objectUrl) revokeQrUrl(qrRef);
      qrRef.objectUrl = objectUrl;
      qrRef.imageState = 'ready';
      qrRef.imageError = null;
      if (state.imageCtrl === ctrl) state.imageCtrl = null;
      render();
    } catch (err) {
      if (epoch !== state.epoch || state.qr !== qrRef || ctrl.signal.aborted) return;
      if (err instanceof ApiError && (err.status === 401 || err.code === 'portal_auth_required')) {
        if (state.imageCtrl === ctrl) state.imageCtrl = null;
        handleUnauthorized();
        return;
      }
      qrRef.imagePending = false;
      qrRef.objectUrl = null;
      qrRef.imageError = err instanceof ApiError ? err.message : '二维码图片暂时加载失败，请刷新重试。';
      qrRef.imageState = 'error';
      if (epoch === state.epoch && state.qr === qrRef) render();
    } finally {
      if (state.imageCtrl === ctrl) state.imageCtrl = null;
      // 图片请求结束（成功或失败）后再恢复轮询；但仅在图片仍属于当前码且未过期时。
      if (epoch === state.epoch && state.qr === qrRef && !qrRef.expired) schedulePoll(POLL_INTERVAL_MS);
    }
  }

  // ---------- 8. 轮询（仅在等待扫码、页面可见、无挂起请求时） ----------
  function canPoll() {
    return !!(state.view === 'app' && state.user && state.token && state.qr &&
      state.qr.status === 'ready' && !state.qr.expired && state.qr.expiresAtMs > Date.now() &&
      state.snapshot && state.snapshot.available === true && state.snapshot.bound !== true &&
      !state.actionBusy && !state.qr.imagePending && !pollCtrl &&
      document.visibilityState === 'visible');
  }

  function schedulePoll(delay) {
    if (pollTimer) return;
    if (!canPoll()) return;
    var epoch = state.epoch;
    pollTimer = window.setTimeout(function () {
      pollTimer = null;
      if (epoch === state.epoch && state.view === 'app') void pollNow();
    }, typeof delay === 'number' ? delay : POLL_INTERVAL_MS);
  }

  function formatPollWarning(err) {
    if (err instanceof ApiError && (err.code === 'network' || err.code === 'timeout')) {
      return '暂时没能刷新最新状态：连不上服务后端。页面会在可见时自动重试，也可以点“重试查询”。';
    }
    if (err instanceof ApiError) {
      return '暂时没能刷新最新状态：' + err.message + ' 页面会自动重试，也可以点“重试查询”。';
    }
    return '暂时没能刷新最新状态。页面会自动重试，也可以点“重试查询”。';
  }

  async function pollNow() {
    if (!canPoll() || pollCtrl) return;
    if (pollTimer) { window.clearTimeout(pollTimer); pollTimer = null; }
    var mySeq = pollSeq;
    var epoch = state.epoch;
    var ctrl = new AbortController();
    pollCtrl = ctrl;
    try {
      var raw = await apiRequest('/wechat', { auth: true, signal: ctrl.signal });
      if (epoch !== state.epoch || mySeq !== pollSeq) return;
      var snap = normalizeWechatSnapshot(raw);
      if (!snap) throw new ApiError('服务后端返回的微信状态无法识别，请稍后重试。', { code: 'bad_response' });
      var prev = state.snapshot;
      var prevBound = !!(prev && prev.bound === true);
      var changed = !prev || snapshotSignature(prev) !== snapshotSignature(snap);
      if (snap.bound && !prevBound) {
        // 扫码成功：停止轮询，清除二维码、倒计时与 object URL，切换为已连接。
        applySnapshot(snap, { source: 'poll', prevBound: prevBound, announceBindSuccess: true });
      } else if (changed) {
        state.dashError = null;
        applySnapshot(snap, { source: 'poll', prevBound: prevBound });
      } else {
        var needRender = false;
        if (state.pollWarning) { state.pollWarning = null; needRender = true; }
        if (state.dashError) { state.dashError = null; needRender = true; }
        if (needRender) render();
      }
    } catch (err) {
      if (epoch !== state.epoch || mySeq !== pollSeq) return;
      if (err instanceof ApiError && err.code === 'aborted') return;
      if (err instanceof ApiError && err.status === 401) { handleUnauthorized(); return; }
      var message = formatPollWarning(err);
      if (state.pollWarning !== message) {
        state.pollWarning = message;
        render();
      }
    } finally {
      if (pollCtrl === ctrl) pollCtrl = null;
      if (epoch === state.epoch && mySeq === pollSeq) schedulePoll(POLL_INTERVAL_MS);
    }
  }

  function handleVisibilityChange() {
    if (document.visibilityState === 'hidden') {
      // 页面不可见时停止定时与在途轮询；不销毁二维码，用户回来仍可继续。
      if (state.view === 'app') stopPolling();
      return;
    }
    if (document.visibilityState !== 'visible') return;
    if (state.view !== 'app') return;
    if (state.qr) updateQrClock();
    if (canPoll()) void pollNow();
  }

  // ---------- 9. 快照落地与各业务动作 ----------
  /*
   * 把已规范化的快照应用到状态并渲染。onDone 之后由调用方决定是否再次排程轮询。
   * 绑定成功 / 状态改变时立即清除旧二维码与 URL；解绑或收到 qr:none 时不会自动重新生成码。
   */
  function applySnapshot(snap, options) {
    var opts = options || {};
    var source = opts.source || 'check';
    var notice = opts.notice || null;
    var prevBound = opts.prevBound === true;
    var forceReplaceQr = opts.forceReplaceQr === true;
    var announceBindSuccess = opts.announceBindSuccess === true;
    var focusTitle = opts.focusTitle === true;
    var prevQr = state.qr;
    var desiredFocus = null;

    state.snapshot = snap;
    state.loadError = null;

    if (snap.bound) {
      stopPolling();
      clearQr();
      state.pollWarning = null;
      if (notice) {
        state.dashNotice = notice;
        desiredFocus = 'status-title';
      } else if (announceBindSuccess && !prevBound) {
        state.dashNotice = BIND_SUCCESS_TEXT;
        state.dashError = null;
        desiredFocus = 'status-title';
        announce('绑定成功，微信已连接到当前账号。');
      }
      if (focusTitle || source === 'generate' || source === 'refresh') desiredFocus = 'status-title';
      if (desiredFocus) state.focusAfterRender = desiredFocus;
      render();
      return;
    }

    if (!snap.available) {
      stopPolling();
      clearQr();
      state.pollWarning = null;
      if (notice) { state.dashNotice = notice; desiredFocus = 'status-title'; }
      if (focusTitle) desiredFocus = 'status-title';
      if (desiredFocus) state.focusAfterRender = desiredFocus;
      render();
      return;
    }

    if (snap.qr && snap.qr.status === 'ready') {
      var qrRaw = snap.qr;
      var expiredNow = qrRaw.expiresAtMs <= Date.now();
      var same = !forceReplaceQr && prevQr && prevQr.status === 'ready' && prevQr.expiresAtRaw === qrRaw.expiresAtRaw;
      if (same) {
        state.pollWarning = null;
        if (notice) { state.dashNotice = notice; desiredFocus = 'status-title'; }
        if (focusTitle || source === 'generate' || source === 'refresh') desiredFocus = 'qr-refresh';
        if (desiredFocus) state.focusAfterRender = desiredFocus;
        render();
        return;
      }
      // 新码替换旧码：先停轮询并 revoke 旧图，再进入加载态。
      stopPolling();
      clearQr();
      state.pollWarning = null;
      if (notice) state.dashNotice = notice;
      var qr = {
        status: 'ready',
        expiresAtMs: qrRaw.expiresAtMs,
        expiresAtRaw: qrRaw.expiresAtRaw,
        totalMs: Math.max(1, qrRaw.expiresAtMs - Date.now()),
        expired: expiredNow,
        imagePending: false,
        imageState: expiredNow ? 'expired' : 'loading',
        imageError: null,
        objectUrl: null
      };
      state.qr = qr;
      if (notice || focusTitle || source === 'generate' || source === 'refresh') desiredFocus = 'qr-refresh';
      if (desiredFocus) state.focusAfterRender = desiredFocus;
      render();
      if (expiredNow) {
        announce('这张绑定码已过期，请刷新换一张。');
      } else {
        startQrTicker();
        void loadQrImage(qr);
      }
      return;
    }

    if (snap.qr && snap.qr.status === 'invalid') {
      stopPolling();
      clearQr();
      state.pollWarning = null;
      if (notice) state.dashNotice = notice;
      if (focusTitle || source === 'generate' || source === 'refresh') desiredFocus = 'status-title';
      if (desiredFocus) state.focusAfterRender = desiredFocus;
      render();
      return;
    }

    // 没有待扫二维码（但账号未绑定、微信接入可用）：显示生成按钮，不自动生成。
    stopPolling();
    clearQr();
    state.pollWarning = null;
    if (notice) { state.dashNotice = notice; desiredFocus = 'status-title'; }
    if (focusTitle || source === 'generate' || source === 'refresh') desiredFocus = 'status-title';
    if (desiredFocus) state.focusAfterRender = desiredFocus;
    render();
  }

  // 获取微信快照（初次加载、手动重新检查、失败后重试共用）。
  async function loadWechat(options) {
    var opts = options || {};
    if (state.view !== 'app' || !state.user || state.actionBusy) return;
    var epoch = state.epoch;
    var hadSnapshot = !!state.snapshot;
    var prevBound = !!(state.snapshot && state.snapshot.bound === true);
    stopPolling();
    state.actionBusy = 'checking';
    state.dashError = null;
    state.dashNotice = null;
    state.pollWarning = null;
    if (!state.snapshot) state.loadError = null;
    render();
    try {
      var raw = await apiRequest('/wechat', { auth: true, signal: state.sessionAbort ? state.sessionAbort.signal : null });
      if (epoch !== state.epoch) return;
      var snap = normalizeWechatSnapshot(raw);
      if (!snap) throw new ApiError('服务后端返回的微信状态无法识别，请稍后重试。', { code: 'bad_response' });
      state.actionBusy = null;
      state.loadError = null;
      applySnapshot(snap, {
        source: 'check',
        notice: opts.notice || null,
        prevBound: prevBound,
        focusTitle: opts.focusTitle === true,
        announceBindSuccess: !opts.notice && snap.bound && hadSnapshot && !prevBound
      });
      schedulePoll(POLL_INTERVAL_MS);
    } catch (err) {
      if (epoch !== state.epoch) return;
      if (err instanceof ApiError && err.code === 'aborted') return;
      if (err instanceof ApiError && err.status === 401) { handleUnauthorized(); return; }
      state.actionBusy = null;
      var info = classifyError(err);
      if (!state.snapshot) {
        state.loadError = info;
        state.focusAfterRender = 'status-title';
        render();
      } else {
        state.pollWarning = null;
        state.dashError = info.message;
        state.focusAfterRender = 'dash-alert';
        render();
        schedulePoll(POLL_INTERVAL_MS);
      }
    } finally {
      if (epoch === state.epoch && state.actionBusy === 'checking') state.actionBusy = null;
    }
  }

  // 生成新码（rotate=false，后端可能复用已有有效码）或刷新换一张（rotate=true）。
  async function requestQr(rotate) {
    if (state.view !== 'app' || !state.user || state.actionBusy) return;
    var epoch = state.epoch;
    var prevBound = !!(state.snapshot && state.snapshot.bound === true);
    stopPolling();
    state.actionBusy = rotate ? 'refreshing' : 'generating';
    state.dashError = null;
    state.dashNotice = null;
    state.pollWarning = null;
    state.loadError = null;
    announce(rotate ? '正在刷新二维码，请稍候。' : '正在生成绑定码，请稍候。');
    render();
    try {
      var raw = await apiRequest('/wechat/qr', {
        method: 'POST', body: { rotate: rotate === true }, auth: true,
        signal: state.sessionAbort ? state.sessionAbort.signal : null
      });
      if (epoch !== state.epoch) return;
      var snap = normalizeWechatSnapshot(raw);
      if (!snap) throw new ApiError('服务后端返回的绑定码信息无法识别，请稍后重试。', { code: 'bad_response' });
      state.actionBusy = null;
      applySnapshot(snap, {
        source: rotate ? 'refresh' : 'generate',
        prevBound: prevBound,
        forceReplaceQr: rotate === true,
        announceBindSuccess: false
      });
      if (rotate && snap.available && !snap.bound && state.qr && !state.qr.expired) announce('已更新绑定码，请扫描新的二维码。');
      schedulePoll(POLL_INTERVAL_MS);
    } catch (err) {
      if (epoch !== state.epoch) return;
      if (err instanceof ApiError && err.code === 'aborted') return;
      state.actionBusy = null;
      if (err instanceof ApiError && err.status === 401) { handleUnauthorized(); return; }
      if (err instanceof ApiError && err.status === 409) {
        // 已绑定：不把它当成普通错误，立即重新取快照进入已连接界面。
        await loadWechat({ notice: '这个账号已经绑定微信，已为你更新状态。', focusTitle: true });
        return;
      }
      state.dashError = err instanceof ApiError ? err.message : '操作没有成功，请稍后重试。';
      state.focusAfterRender = 'dash-alert';
      render();
      schedulePoll(POLL_INTERVAL_MS);
    }
  }

  // 解绑：必须由界面上的行内确认触发。POST 成功后立即回未绑定界面，并尽量再 GET /wechat 刷新可用性与模式。
  async function confirmUnbind() {
    if (state.view !== 'app' || !state.user || state.actionBusy) return;
    var epoch = state.epoch;
    stopPolling();
    state.actionBusy = 'unbinding';
    state.dashError = null;
    state.dashNotice = null;
    state.pollWarning = null;
    announce('正在解绑微信，请稍候。');
    render();
    try {
      var data = await apiRequest('/wechat/unbind', {
        method: 'POST', body: {}, auth: true,
        signal: state.sessionAbort ? state.sessionAbort.signal : null
      });
      if (epoch !== state.epoch) return;
      if (!data || data.ok !== true) throw new ApiError('解绑没有成功，请稍后重试。', { code: 'bad_response' });

      // 先按后端确认结果构造本地未绑定快照，再尝试刷新；刷新失败不推翻已确认的解绑。
      var base = state.snapshot || { available: false, mode: null };
      var snapshotAfter = {
        available: base.available === true,
        mode: base.mode === 'aes' || base.mode === 'plain' ? base.mode : null,
        bound: false, boundAtMs: null, boundAtRaw: null, qr: { status: 'none' }
      };
      try {
        var raw = await apiRequest('/wechat', { auth: true, signal: state.sessionAbort ? state.sessionAbort.signal : null });
        if (epoch !== state.epoch) return;
        var fresh = normalizeWechatSnapshot(raw);
        if (fresh && !fresh.bound) {
          snapshotAfter = {
            available: fresh.available, mode: fresh.mode, bound: false,
            boundAtMs: null, boundAtRaw: null, qr: { status: 'none' }
          };
        }
      } catch (refreshErr) {
        if (epoch !== state.epoch) return;
        if (refreshErr instanceof ApiError && refreshErr.status === 401) { handleUnauthorized(); return; }
        // 忽略：解绑 POST 已经成功，保留本地未绑定界面并如实提示已解绑。
      }
      if (epoch !== state.epoch) return;
      state.actionBusy = null;
      state.confirm = null;
      state.dashError = null;
      stopPolling();
      clearQr();
      state.snapshot = snapshotAfter;
      state.pollWarning = null;
      state.dashNotice = UNBIND_SUCCESS_TEXT;
      state.focusAfterRender = 'status-title';
      announce('已解绑微信，账号仍保持登录。');
      render();
      // 不自动重新生成码：只有用户点击“生成我的绑定码”才会请求新码。
    } catch (err) {
      if (epoch !== state.epoch) return;
      if (err instanceof ApiError && err.code === 'aborted') return;
      state.actionBusy = null;
      if (err instanceof ApiError && err.status === 401) { handleUnauthorized(); return; }
      state.dashError = err instanceof ApiError ? err.message : '解绑没有成功，请稍后重试。';
      state.focusAfterRender = 'dash-alert';
      render();
    }
  }

  // 退出登录（single=true）或退出全部设备（single=false）。无论服务端是否确认，都清理本地会话与二维码。
  async function performLogout(single) {
    if (state.view !== 'app' || !state.user || state.actionBusy) return;
    var epoch = state.epoch;
    stopPolling();
    state.actionBusy = single ? 'loggingout' : 'loggingoutall';
    state.dashError = null;
    state.dashNotice = null;
    state.pollWarning = null;
    announce(single ? '正在退出登录，请稍候。' : '正在退出所有设备上的登录，请稍候。');
    render();
    var serverFail = false;
    var notice = '已退出登录。';
    try {
      var data = await apiRequest(single ? '/auth/logout' : '/auth/logout_all', {
        method: 'POST', body: {}, auth: true,
        signal: state.sessionAbort ? state.sessionAbort.signal : null
      });
      if (epoch !== state.epoch) return;
      if (!data || data.ok !== true) serverFail = true;
    } catch (err) {
      if (epoch !== state.epoch) return;
      if (err instanceof ApiError && err.code === 'aborted') return;
      if (err instanceof ApiError && err.status === 401 && single) {
        // 单个会话已经无效，等同于已退出。
      } else {
        serverFail = true;
      }
    }
    if (epoch !== state.epoch) return;
    if (!single) {
      if (serverFail) notice = '已在本地清除登录状态，但未能确认所有设备上的会话都已撤销。请确认后端连接后，重新登录并再次选择“退出全部设备”。';
      else notice = '已退出全部设备。微信绑定关系和后端已保存的聊天记录不会被删除。';
    } else if (serverFail) {
      notice = '已清除本页的登录状态，但未能确认服务端会话已撤销。若你正在公共设备上，请稍后重新登录并再次退出，或等待会话过期。';
    }
    resetSession({ notice: notice });
  }

  function handleUnauthorized() {
    var username = state.user && typeof state.user.username === 'string' ? state.user.username : '';
    resetSession({ notice: '登录状态已失效，请重新登录。', username: username });
  }

  function beginSession(token, user, expiresIn) {
    state.epoch += 1;
    if (state.sessionAbort) { try { state.sessionAbort.abort(); } catch (e) { /* 忽略 */ } }
    state.sessionAbort = new AbortController();
    stopPolling();
    clearQr();
    state.token = token;
    state.user = normalizeUser(user);
    state.storageWarning = !storage.write(token);
    state.view = 'app';
    state.authBusy = false; state.authError = null; state.authNotice = null; state.pwVisible = false;
    state.authForm = { username: '', password: '' };
    state.snapshot = null; state.qr = null; state.loadError = null; state.dashError = null;
    state.dashNotice = null; state.pollWarning = null; state.confirm = null; state.actionBusy = null;
    state.offlineError = null;
    state.focusAfterRender = 'dash-title';
    announce('登录成功，正在加载你的微信绑定状态。');
    render();
    void loadWechat();
  }

  // 清理整个登录会话：停止轮询、revoke 二维码、清 token / 用户状态，回到登录表单。
  function resetSession(options) {
    var opts = options || {};
    state.epoch += 1;
    if (state.sessionAbort) {
      var ctrl = state.sessionAbort;
      state.sessionAbort = null;
      try { ctrl.abort(); } catch (e) { /* 忽略 */ }
    }
    stopPolling();
    clearQr();
    state.token = null;
    state.user = null;
    storage.remove();
    state.snapshot = null; state.loadError = null; state.dashError = null; state.dashNotice = null;
    state.pollWarning = null; state.confirm = null; state.actionBusy = null; state.offlineError = null;
    state.storageWarning = false;
    state.view = 'auth';
    state.authMode = 'login'; state.authBusy = false; state.authError = null;
    state.authNotice = opts.notice || null;
    state.authForm = { username: opts.username || '', password: '' };
    state.pwVisible = false;
    state.focusAfterRender = state.authNotice ? 'auth-notice' : 'auth-username';
    render();
  }

  // 页面加载 / 离线重试时用 sessionStorage 里的 token 恢复会话；无 token 时也探测后端是否可达。
  async function restoreSession() {
    var epoch = state.epoch + 1;
    state.epoch = epoch;
    if (state.sessionAbort) { try { state.sessionAbort.abort(); } catch (e) { /* 忽略 */ } }
    var ctrl = new AbortController();
    state.sessionAbort = ctrl;
    stopPolling();
    clearQr();
    state.view = 'restoring';
    state.offlineError = null;
    state.focusAfterRender = null;
    render();
    try {
      var data = await apiRequest('/auth/me', { auth: true, allowAnonymous: true, signal: ctrl.signal });
      if (epoch !== state.epoch) return;
      if (data && data.authenticated === true) {
        if (!state.token || !isValidUser(data.user)) {
          throw new ApiError('服务后端返回了无法识别的登录状态，请稍后重试。', { code: 'bad_response' });
        }
        state.user = normalizeUser(data.user);
        state.view = 'app';
        state.authBusy = false; state.authError = null; state.authNotice = null; state.pwVisible = false;
        state.snapshot = null; state.loadError = null; state.dashError = null; state.dashNotice = null;
        state.pollWarning = null; state.confirm = null; state.actionBusy = null;
        render();
        void loadWechat();
      } else if (data && data.authenticated === false) {
        var hadToken = !!state.token;
        resetSession({ notice: hadToken ? '上次的登录状态已失效，请重新登录。' : null });
      } else {
        throw new ApiError('服务后端返回了无法识别的响应，请稍后重试或联系部署者。', { code: 'bad_response' });
      }
    } catch (err) {
      if (epoch !== state.epoch) return;
      if (err instanceof ApiError && err.code === 'aborted') return;
      if (err instanceof ApiError && err.status === 401) {
        var hadSavedToken = !!state.token;
        resetSession({ notice: hadSavedToken ? '登录状态已失效，请重新登录。' : null });
        return;
      }
      var info = classifyError(err);
      state.view = 'offline';
      state.offlineError = { kind: info.kind, message: info.message };
      state.focusAfterRender = 'offline-card';
      render();
    }
  }

  // ---------- 10. 登录 / 注册交互 ----------
  function syncAuthFormFromDom() {
    var u = document.getElementById('auth-username');
    var p = document.getElementById('auth-password');
    if (u) state.authForm.username = u.value;
    if (p) state.authForm.password = p.value;
  }

  function validateCredentials(mode, username, password) {
    if (!username) return '请输入用户名。';
    if (!USERNAME_RE.test(username)) return '用户名需为 3–32 位，只能包含英文字母、数字、下划线 _ 和短横线 -。';
    if (!password) return '请输入密码。';
    if (mode === 'register') {
      var len = Array.from(password).length;
      if (len < PASSWORD_MIN) return '密码至少需要 8 位字符。';
      if (len > PASSWORD_MAX) return '密码不能超过 128 位字符。';
    }
    return '';
  }

  function switchAuthMode(mode) {
    if (state.authBusy || (mode !== 'login' && mode !== 'register')) return;
    if (mode === state.authMode) {
      state.focusAfterRender = 'auth-tab-' + mode;
      render();
      return;
    }
    syncAuthFormFromDom();
    state.authMode = mode;
    state.authError = null;
    state.authNotice = null;
    state.authForm.password = '';
    state.pwVisible = false;
    state.focusAfterRender = 'auth-tab-' + mode;
    render();
  }

  async function submitAuth(mode) {
    if (state.authBusy || state.view !== 'auth') return;
    syncAuthFormFromDom();
    var username = state.authForm.username.trim();
    var password = state.authForm.password;
    state.authForm.username = username;
    var problem = validateCredentials(mode, username, password);
    if (problem) {
      state.authError = problem;
      state.authNotice = null;
      state.focusAfterRender = 'auth-alert';
      render();
      return;
    }
    var epoch = state.epoch;
    state.authBusy = true;
    state.authError = null;
    state.authNotice = null;
    announce(mode === 'register' ? '正在注册，请稍候。' : '正在登录，请稍候。');
    render();
    try {
      var data = await apiRequest(mode === 'register' ? '/auth/register' : '/auth/login', {
        method: 'POST', body: { username: username, password: password }, auth: false
      });
      if (epoch !== state.epoch || state.view !== 'auth') return;
      if (mode === 'register') {
        if (!data || data.ok !== true) throw new ApiError('注册没有成功，请稍后重试。', { code: 'bad_response' });
        var serverMessage = data.message && typeof data.message === 'string' && data.message.trim() ? data.message.trim() : '注册成功，请登录。';
        state.authBusy = false;
        state.authMode = 'login';
        state.authError = null;
        state.authNotice = '注册成功，请登录。' === serverMessage ? '注册成功，请登录。请输入刚才注册的用户名和密码。' : serverMessage + ' 请输入刚才注册的用户名和密码登录。';
        state.authForm = { username: username, password: '' };
        state.pwVisible = false;
        state.focusAfterRender = 'auth-username';
        announce('注册成功，请登录。');
        render();
      } else {
        if (!data || data.ok !== true || typeof data.token !== 'string' || !data.token || !isValidUser(data.user)) {
          throw new ApiError('服务后端返回的登录信息不完整，请稍后重试。', { code: 'bad_response' });
        }
        state.authBusy = false;
        beginSession(data.token, data.user, data.expires_in);
      }
    } catch (err) {
      if (epoch !== state.epoch || state.view !== 'auth') return;
      if (err instanceof ApiError && err.code === 'aborted') return;
      state.authBusy = false;
      state.authError = err instanceof ApiError ? err.message : '操作没有成功，请稍后重试。';
      state.authNotice = null;
      state.focusAfterRender = 'auth-alert';
      render();
    }
  }

  // ---------- 11. 视图：认证、仪表盘、离线与未配置 ----------
  function renderAuth() {
    var mode = state.authMode;
    var isRegister = mode === 'register';
    var busy = state.authBusy;
    var error = state.authError;
    var notice = state.authNotice;
    var usernameInvalid = !!(error && error.indexOf('用户名') !== -1 && error.indexOf('密码') === -1);
    var passwordInvalid = !!(error && error.indexOf('密码') !== -1 && error.indexOf('用户名') === -1);

    var makeTab = function (m, label) {
      var selected = mode === m;
      var onKey = function (event) {
        if (event.key === 'ArrowRight' || event.key === 'ArrowLeft' || event.key === 'Home' || event.key === 'End') {
          event.preventDefault();
          var target = m === 'login' ? 'register' : 'login';
          if (event.key === 'Home') target = 'login';
          if (event.key === 'End') target = 'register';
          switchAuthMode(target);
        }
      };
      return el('button', {
        type: 'button', class: 'auth-tab', role: 'tab', id: 'auth-tab-' + m,
        'aria-selected': selected ? 'true' : 'false', 'aria-controls': 'auth-panel',
        tabindex: selected ? '0' : '-1', 'data-focus-key': 'auth-tab-' + m,
        disabled: busy, onclick: function () { switchAuthMode(m); }, onkeydown: onKey
      }, label);
    };
    var tabs = el('div', { class: 'auth-tabs', role: 'tablist', 'aria-label': '登录或注册' },
      makeTab('login', '登录'), makeTab('register', '注册'));

    var usernameInput = el('input', {
      type: 'text', id: 'auth-username', name: 'username', autocomplete: 'username',
      autocapitalize: 'none', autocorrect: 'off', spellcheck: 'false', maxlength: '32',
      placeholder: '例如：xiaomo_friend', required: true, 'data-focus-key': 'auth-username',
      'aria-invalid': usernameInvalid ? 'true' : null, disabled: busy,
      value: state.authForm.username,
      oninput: function (event) { state.authForm.username = event.target.value; }
    });
    var passwordInput = el('input', {
      type: state.pwVisible ? 'text' : 'password', id: 'auth-password', name: 'password',
      autocomplete: isRegister ? 'new-password' : 'current-password',
      maxlength: '128', placeholder: isRegister ? '至少 8 位字符' : '输入你的密码',
      required: true, 'data-focus-key': 'auth-password',
      'aria-invalid': passwordInvalid ? 'true' : null, disabled: busy,
      value: state.authForm.password,
      oninput: function (event) { state.authForm.password = event.target.value; }
    });
    var toggle = el('button', {
      type: 'button', class: 'pw-toggle', 'aria-pressed': state.pwVisible ? 'true' : 'false',
      'aria-label': state.pwVisible ? '隐藏密码' : '显示密码', disabled: busy,
      onclick: function () {
        state.pwVisible = !state.pwVisible;
        passwordInput.type = state.pwVisible ? 'text' : 'password';
        toggle.setAttribute('aria-pressed', state.pwVisible ? 'true' : 'false');
        toggle.setAttribute('aria-label', state.pwVisible ? '隐藏密码' : '显示密码');
        toggle.textContent = state.pwVisible ? '隐藏' : '显示';
      }
    }, state.pwVisible ? '隐藏' : '显示');

    var form = el('form', {
      class: 'auth-form', novalidate: true, 'aria-busy': busy ? 'true' : null,
      onsubmit: function (event) { event.preventDefault(); void submitAuth(mode); }
    },
      el('div', { class: 'field' },
        el('label', { for: 'auth-username' }, '用户名'),
        usernameInput,
        el('p', { class: 'field-hint', id: 'username-hint' }, '3–32 位，仅限英文字母、数字、下划线 _ 和短横线 -。')
      ),
      el('div', { class: 'field' },
        el('label', { for: 'auth-password' }, '密码'),
        el('div', { class: 'input-with-toggle' }, passwordInput, toggle),
        el('p', { class: 'field-hint', id: 'password-hint' }, isRegister
          ? '8–128 位字符。请使用只属于这个站点的密码，不要复用其他账号的密码。'
          : '请输入你为这个站点设置的密码。')
      ),
      el('button', {
        type: 'submit', class: 'btn btn-primary btn-block', 'data-focus-key': 'auth-submit',
        disabled: busy, 'aria-busy': busy ? 'true' : null
      }, busy ? (isRegister ? '正在注册…' : '正在登录…') : (isRegister ? '注册账号' : '登录')),
      el('p', { class: 'form-foot' },
        isRegister ? '已经有账号了？' : '还没有账号？',
        el('button', {
          type: 'button', class: 'link-btn', disabled: busy,
          onclick: function () { switchAuthMode(isRegister ? 'login' : 'register'); }
        }, isRegister ? '直接登录' : '去注册一个')
      ),
      el('p', { class: 'form-foot' }, '登录状态只保存在当前标签页，关闭标签或退出后清除。')
    );

    var panelChildren = [];
    if (error) panelChildren.push(el('p', { class: 'inline-alert', id: 'auth-alert', role: 'alert', tabindex: '-1', 'data-focus-key': 'auth-alert' }, error));
    if (notice) panelChildren.push(el('p', { class: 'inline-notice', id: 'auth-notice', role: 'status', tabindex: '-1', 'data-focus-key': 'auth-notice' }, notice));
    panelChildren.push(form);

    var card = el('div', { class: 'paper-card auth-card' },
      el('div', { class: 'auth-intro' },
        el('p', { class: 'eyebrow' }, isRegister ? '新建账号' : '欢迎回来'),
        el('h3', {}, isRegister ? '先有一个只属于你的账号。' : '门口还亮着灯，慢慢来。'),
        el('p', {}, isRegister
          ? '用户名和密码只用于这张 Dear 官网门户。注册完成后需要再登录一次，才能查看或绑定微信。'
          : '登录后可以查看自己的微信绑定状态、生成专属绑定码或解绑。这里登录的是 Dear 门户，不是微信。')
      ),
      tabs,
      el('div', { class: 'auth-panel', role: 'tabpanel', id: 'auth-panel', 'aria-labelledby': 'auth-tab-' + mode }, panelChildren),
      el('div', { class: 'auth-privacy-link', style: { marginTop: '1rem' } },
        el('a', { class: 'link-arrow', href: './privacy.html' }, '你的数据会去哪里？读隐私说明 →')
      )
    );
    return card;
  }

  function modeDescription(mode, available) {
    if (mode === 'aes') return 'AES 安全模式（推荐；仅指微信到回调链路的加密）';
    if (mode === 'plain') return '明文测试模式（回调未加密，仅供测试）';
    return available ? '服务端未说明' : '微信接入当前未配置（不影响解绑）';
  }

  function makeModeNote(mode, available) {
    if (mode === 'plain') return el('p', { class: 'callout callout--warn' }, '当前是测试用明文模式：微信到 Dear 回调这一段没有加密，请只在部署者明确告知的测试环境使用。');
    if (mode === 'aes') return el('p', { class: 'fine-note' }, '当前为推荐的安全模式（AES）：仅指微信到 Dear 回调这一段的加密，不代表消息对微信平台不可见；对话仍会经过微信平台和部署者配置的模型服务。');
    if (available && mode === null) return el('p', { class: 'fine-note' }, '服务端没有说明微信回调的加密模式，请不要把它当作加密连接。');
    return null;
  }

  function confirmUnbindBox(busy) {
    var isBusy = busy === 'unbinding';
    return el('section', {
      class: 'confirm-box', id: 'unbind-confirm', role: 'group', 'aria-labelledby': 'unbind-confirm-title',
      tabindex: '-1', 'data-focus-key': 'confirm-unbind'
    },
      el('h4', { id: 'unbind-confirm-title' }, '确定要解绑这个微信号吗？'),
      el('p', {}, '解绑会立即撤销当前账号与公众号的绑定关系，并让尚未扫描的绑定码失效。你的 Dear 账号仍保持登录，已保存的聊天记录不会被删除。之后若想再连接，需要重新生成绑定码并再次扫码。'),
      el('div', { class: 'confirm-actions' },
        el('button', {
          type: 'button', class: 'btn btn-quiet', 'data-focus-key': 'confirm-unbind-cancel', disabled: busy || null,
          onclick: function () {
            if (state.actionBusy) return;
            state.confirm = null;
            state.focusAfterRender = 'unbind-trigger';
            render();
          }
        }, '取消，保留绑定'),
        el('button', {
          type: 'button', class: 'btn btn-danger', 'data-focus-key': 'confirm-unbind-yes', disabled: busy || null,
          onclick: function () { void confirmUnbind(); }
        }, isBusy ? '正在解绑…' : '确认解绑微信')
      )
    );
  }

  function confirmLogoutAllBox(busy) {
    var isBusy = busy === 'loggingoutall';
    return el('section', {
      class: 'confirm-box logoutall-confirm', id: 'logoutall-confirm', role: 'group', 'aria-labelledby': 'logoutall-confirm-title',
      tabindex: '-1', 'data-focus-key': 'confirm-logoutall'
    },
      el('h4', { id: 'logoutall-confirm-title' }, '退出所有设备上的 Dear 登录？'),
      el('p', {}, '这会撤销这个账号在所有设备上的登录会话，包括当前这一页。微信绑定关系和后端已保存的聊天记录不会被删除。'),
      el('div', { class: 'confirm-actions' },
        el('button', {
          type: 'button', class: 'btn btn-quiet', 'data-focus-key': 'confirm-logoutall-cancel', disabled: busy || null,
          onclick: function () {
            if (state.actionBusy) return;
            state.confirm = null;
            state.focusAfterRender = 'logoutall-trigger';
            render();
            schedulePoll(POLL_INTERVAL_MS);
          }
        }, '取消'),
        el('button', {
          type: 'button', class: 'btn btn-danger', 'data-focus-key': 'confirm-logoutall-yes', disabled: busy || null,
          onclick: function () { void performLogout(false); }
        }, isBusy ? '正在退出全部设备…' : '确认退出全部设备')
      )
    );
  }

  // 二维码区域：只有真实后端图片且未过期时才渲染 img；过期后不保留图片，只显示占位说明和刷新按钮。
  function renderQrFrame(qr, expired) {
    var frameState;
    if (expired) frameState = 'expired';
    else if (qr.imageState === 'ready' && qr.objectUrl) frameState = 'ready';
    else if (qr.imageState === 'error') frameState = 'error';
    else frameState = 'loading';

    var frame = el('div', {
      class: 'qr-frame', 'data-state': frameState, role: 'group', 'aria-live': frameState === 'ready' ? null : 'polite',
      'aria-label': frameState === 'ready' ? '当前账号的微信绑定二维码' : '二维码区域'
    });
    if (frameState === 'ready') {
      var shownUrl = qr.objectUrl;
      var img = el('img', {
        class: 'qr-image', src: shownUrl, width: '228', height: '228',
        alt: '当前账号的一次性微信绑定二维码，请用微信扫一扫并关注公众号',
        decoding: 'async', draggable: 'false',
        onerror: function () {
          if (state.qr !== qr || qr.objectUrl !== shownUrl) return;
          revokeQrUrl(qr);
          qr.imagePending = false;
          qr.imageState = 'error';
          qr.imageError = '二维码图片无法显示，可能是图片已失效，请刷新二维码重试。';
          if (state.view === 'app') render();
        }
      });
      frame.appendChild(img);
    } else {
      var titleText;
      var bodyText;
      var iconText = '☾';
      if (frameState === 'expired') { iconText = '!'; titleText = '二维码已过期'; bodyText = '图片已停用，请刷新换一张新的。'; }
      else if (frameState === 'error') { iconText = '!'; titleText = '二维码图片加载失败'; bodyText = '请点下方“刷新二维码”重试。'; }
      else { titleText = '正在加载二维码图片…'; bodyText = '正在向后端获取属于这个账号的图片，请稍候。'; }
      var placeholder = el('div', { class: 'qr-placeholder' },
        el('span', { class: 'qr-placeholder-icon', 'aria-hidden': 'true' }, iconText),
        el('span', { class: 'qr-placeholder-spinner spinner', 'aria-hidden': 'true' }),
        el('p', { class: 'qr-placeholder-title' }, titleText),
        el('p', { class: 'qr-placeholder-text' }, bodyText)
      );
      frame.appendChild(placeholder);
    }
    return { frame: frame, state: frameState };
  }

  function buildStatusCard() {
    var snap = state.snapshot;
    var busy = state.actionBusy;
    var loadError = state.loadError;
    var tone = 'idle';
    var kicker = '微信绑定';
    var title = '';
    var contentNodes = [];
    var alerts = [];

    if (!snap && !loadError) {
      title = '正在获取绑定状态…';
      kicker = '微信绑定 · 加载中';
      contentNodes.push(el('div', { class: 'status-loading' }, el('span', { class: 'spinner', 'aria-hidden': 'true' }), '正在向服务后端确认你的微信绑定状态，请稍候。'));
    } else if (!snap && loadError) {
      tone = 'error';
      kicker = '微信绑定 · 连接中断';
      title = loadError.kind === 'network' ? '暂时连不上服务后端' : '暂时取不到微信绑定状态';
      contentNodes.push(
        el('p', { class: 'status-lead' }, loadError.message),
        el('p', { class: 'fine-note' }, '你的登录状态仍保留在本标签页，页面不会自动改用其他地址。确认后端恢复后，点下方按钮重试。'),
        el('div', { class: 'status-actions' },
          el('button', {
            type: 'button', class: 'btn btn-primary', 'data-focus-key': 'retry-load-btn', disabled: busy || null,
            onclick: function () { void loadWechat({ focusTitle: true }); }
          }, busy === 'checking' ? '正在重试…' : '重试连接')
        )
      );
    } else if (snap.bound) {
      tone = 'connected';
      kicker = '微信绑定 · 已连接';
      title = '已连接微信';
      if (!snap.available) {
        contentNodes.push(el('p', { class: 'status-lead' }, '这个账号记录为已绑定状态，仍可在这里解绑。部署者当前没有启用微信接入配置，因此暂时不能生成新的绑定码。'));
        contentNodes.push(el('p', { class: 'callout callout--warn' }, '微信接入当前待配置，但不影响你解绑。'));
      } else {
        contentNodes.push(el('p', { class: 'status-lead' }, '你的微信已经绑定到当前 Dear 账号。现在可以打开微信公众号的会话窗，直接给小墨发文字；聊天不会显示在这张网页上。'));
      }
      var boundTimeText;
      if (snap.boundAtMs !== null) boundTimeText = formatDateTime(snap.boundAtMs) + '（按本机时区显示）';
      else if (snap.boundAtRaw === 'invalid') boundTimeText = '服务端返回的绑定时间格式无法识别';
      else boundTimeText = '服务端未提供绑定时间';
      contentNodes.push(el('dl', { class: 'meta-list' },
        el('div', {}, el('dt', {}, '绑定状态'), el('dd', {}, el('span', { class: 'pill pill-ok' }, '已绑定'))),
        el('div', {}, el('dt', {}, '绑定时间'), el('dd', {}, boundTimeText)),
        el('div', {}, el('dt', {}, '微信模式'), el('dd', {}, modeDescription(snap.mode, snap.available)))
      ));
      var modeNote = makeModeNote(snap.mode, snap.available);
      if (modeNote) contentNodes.push(modeNote);
      contentNodes.push(el('p', { class: 'fine-note' }, '解绑只撤销绑定关系和待扫二维码，不会删除后端已保存的聊天记录；退出登录也不会解绑。'));
      contentNodes.push(el('div', { class: 'status-actions' },
        el('button', {
          type: 'button', class: 'btn btn-outline-danger', 'data-focus-key': 'unbind-trigger',
          'aria-expanded': state.confirm === 'unbind' ? 'true' : 'false',
          'aria-controls': state.confirm === 'unbind' ? 'unbind-confirm' : null,
          disabled: busy || null,
          onclick: function () {
            if (state.actionBusy) return;
            state.confirm = state.confirm === 'unbind' ? null : 'unbind';
            state.focusAfterRender = state.confirm === 'unbind' ? 'confirm-unbind' : 'unbind-trigger';
            render();
          }
        }, busy === 'unbinding' ? '正在解绑…' : '解绑微信')
      ));
      if (state.confirm === 'unbind') contentNodes.push(confirmUnbindBox(busy));
    } else if (!snap.available) {
      tone = 'unavailable';
      kicker = '微信绑定 · 待配置';
      title = '微信接入待配置，当前还不能扫码';
      contentNodes.push(el('p', { class: 'status-lead' }, '你的 Dear 账号仍处于登录状态，只是部署者还没有把微信接入配置好。当前没有可生成的绑定码，页面也不会显示一张假的二维码。'));
      contentNodes.push(el('p', { class: 'fine-note' }, '等部署者在后端完成微信接入配置后，点“重新检查状态”即可获取最新状态。'));
      contentNodes.push(el('div', { class: 'status-actions' },
        el('button', {
          type: 'button', class: 'btn btn-ghost', 'data-focus-key': 'recheck-btn', disabled: busy || null,
          onclick: function () {
            if (state.actionBusy || state.view !== 'app') return;
            void loadWechat({ focusTitle: true });
          }
        }, busy === 'checking' ? '正在检查…' : '重新检查状态')
      ));
    } else if (snap.qr && snap.qr.status === 'invalid') {
      tone = 'error';
      kicker = '微信绑定 · 信息异常';
      title = '绑定码信息暂时无法读取';
      contentNodes.push(el('p', { class: 'status-lead' }, '服务端表示微信接入可用，但返回的二维码到期时间无法识别。为避免展示失效的码，这里没有加载图片。'));
      contentNodes.push(el('div', { class: 'status-actions' },
        el('button', {
          type: 'button', class: 'btn btn-ghost', 'data-focus-key': 'recheck-btn', disabled: busy || null,
          onclick: function () { if (!state.actionBusy) void loadWechat({ focusTitle: true }); }
        }, busy === 'checking' ? '正在检查…' : '重新检查状态')
      ));
    } else if (!state.qr || state.qr.expired) {
      if (state.qr && state.qr.expired) {
        // 正常路径下过期码仍保留 state.qr（仅用于展示过期态），尚未刷新时显示过期说明与刷新按钮。
        var expiredQr = state.qr;
        tone = 'error';
        kicker = '微信绑定 · 已过期';
        title = '这张绑定码已过期';
        var expiredModeNote = makeModeNote(snap.mode, true);
        contentNodes.push(el('p', { class: 'status-lead' }, '这张绑定码已经失效，不能再用于绑定。请刷新换一张新的二维码，再在微信里扫码并关注公众号。'));
        if (expiredModeNote) contentNodes.push(expiredModeNote);
        var expiredFrameInfo = renderQrFrame(expiredQr, true);
        contentNodes.push(el('div', { class: 'qr-layout' },
          el('div', { class: 'qr-panel' }, expiredFrameInfo.frame),
          el('div', { class: 'qr-side' },
            el('p', { class: 'qr-expired-banner', role: 'status' }, '这张二维码已过期，不能再用于绑定。请点“刷新二维码”换一张新的。'),
            el('button', {
              type: 'button', class: 'btn btn-primary btn-wide', 'data-focus-key': 'qr-refresh', disabled: busy || null,
              onclick: function () { if (!state.actionBusy) void requestQr(true); }
            }, busy === 'refreshing' ? '正在刷新…' : '刷新二维码')
          )
        ));
        if (state.pollWarning) {
          contentNodes.push(el('div', { class: 'status-actions' },
            el('button', {
              type: 'button', class: 'btn btn-quiet', disabled: busy || null,
              onclick: function () { if (!state.actionBusy) void loadWechat({ focusTitle: true }); }
            }, '重试查询')
          ));
        }
      } else {
        kicker = '微信绑定 · 尚未生成';
        title = '还没有生成绑定码';
        contentNodes.push(el('p', { class: 'status-lead' }, '你的账号已经登录，但还没有待扫描的专属码。点击下方按钮生成一张一次性二维码，再用微信扫码并关注公众号。'));
        var noneModeNote = makeModeNote(snap.mode, true);
        if (noneModeNote) contentNodes.push(noneModeNote);
        contentNodes.push(el('p', { class: 'fine-note' }, '二维码只属于当前账号，有有效期；过期或看不清时需要手动刷新。扫码动作发生在微信客户端里。'));
        contentNodes.push(el('div', { class: 'status-actions' },
          el('button', {
            type: 'button', class: 'btn btn-primary', 'data-focus-key': 'generate-btn', disabled: busy || null,
            'aria-busy': busy === 'generating' ? 'true' : null,
            onclick: function () { if (!state.actionBusy) void requestQr(false); }
          }, busy === 'generating' ? '正在生成绑定码…' : '生成我的绑定码')
        ));
      }
    } else if (state.qr && state.qr.status === 'ready') {
      // 微信可用、账号未绑定、存在未过期的二维码。
      var qr = state.qr;
      var expired = qr.expired || Date.now() >= qr.expiresAtMs;
      tone = expired ? 'error' : 'waiting';
      kicker = expired ? '微信绑定 · 等待刷新' : '微信绑定 · 等待扫码';
      title = expired ? '这张绑定码已过期' : '用微信扫一扫，绑定小墨';
      contentNodes.push(el('p', { class: 'status-lead' }, expired
        ? '这张绑定码已经失效，不能再用于绑定。请刷新换一张新的二维码，再在微信里扫码并关注公众号。'
        : '打开微信，扫描下面的二维码并关注公众号，完成与当前账号的绑定。这张码一次性、只属于当前账号，过期后需要手动刷新。'));
      var readyModeNote = makeModeNote(snap.mode, true);
      if (readyModeNote) contentNodes.push(readyModeNote);
      if (!expired && qr.imageState === 'error') {
        contentNodes.push(el('p', { class: 'callout callout--warn', role: 'alert' }, qr.imageError || '二维码图片暂时加载失败，请刷新后重试。'));
      }
      var frameInfo = renderQrFrame(qr, expired);
      var sideChildren = [];
      if (expired) {
        sideChildren.push(el('p', { class: 'qr-expired-banner', role: 'status' }, '这张二维码已过期，不能再用于绑定。请点“刷新二维码”换一张新的。'));
      } else {
        var remaining = Math.max(0, qr.expiresAtMs - Date.now());
        var pct = qr.totalMs > 0 ? Math.max(0, Math.min(100, (remaining / qr.totalMs) * 100)) : 0;
        sideChildren.push(el('div', { class: 'qr-timer' },
          el('div', { class: 'qr-timer-top' },
            el('span', { class: 'qr-timer-label' }, '距离过期还有'),
            el('span', { class: 'qr-countdown', 'data-qr-countdown': '', role: 'timer', 'aria-label': '二维码剩余有效时间' }, formatRemaining(remaining))
          ),
          el('div', { class: 'qr-meter', 'aria-hidden': 'true' }, el('span', { class: 'qr-meter-fill', style: { width: pct.toFixed(2) + '%' } })),
          el('p', { class: 'fine-note' }, '有效期至 ' + formatDateTime(qr.expiresAtMs) + '（本机时间）。倒计时按本机时间估算，仅供参考。')
        ));
      }
      sideChildren.push(el('button', {
        type: 'button', class: 'btn btn-primary btn-wide', 'data-focus-key': 'qr-refresh', disabled: busy || null,
        'aria-busy': busy === 'refreshing' ? 'true' : null,
        onclick: function () { if (!state.actionBusy) void requestQr(true); }
      }, busy === 'refreshing' ? '正在刷新…' : '刷新二维码'));
      contentNodes.push(el('div', { class: 'qr-layout' },
        el('div', { class: 'qr-panel' }, frameInfo.frame),
        el('div', { class: 'qr-side' }, sideChildren)
      ));
      contentNodes.push(el('p', { class: 'fine-note' }, '正在等待微信端完成扫码与关注，页面只在你停留于此且标签页可见时查询进度。若二维码看不清，点“刷新二维码”换一张。'));
      if (state.pollWarning) {
        contentNodes.push(el('div', { class: 'status-actions' },
          el('button', {
            type: 'button', class: 'btn btn-quiet', disabled: busy || null,
            onclick: function () { if (!state.actionBusy) void loadWechat({ focusTitle: true }); }
          }, busy === 'checking' ? '正在查询…' : '重试查询')
        ));
      }
    }

    if (snap) {
      if (state.dashNotice) alerts.push(el('p', { class: 'inline-notice', role: 'status' }, state.dashNotice));
      if (state.dashError) alerts.push(el('p', { class: 'inline-alert', id: 'dash-alert', role: 'alert', tabindex: '-1', 'data-focus-key': 'dash-alert' }, state.dashError));
      if (state.pollWarning) alerts.push(el('p', { class: 'callout callout--warn' }, state.pollWarning));
    }

    return el('section', { class: 'status-card', 'data-tone': tone, 'aria-labelledby': 'status-title' },
      el('div', { class: 'status-head' },
        el('span', { class: 'status-orb', 'aria-hidden': 'true' }, el('span', { class: 'orb-core' })),
        el('div', {},
          el('p', { class: 'status-kicker' }, kicker),
          el('h3', { class: 'status-title', id: 'status-title', tabindex: '-1', 'data-focus-key': 'status-title' }, title)
        )
      ),
      el('div', { class: 'status-body' }, alerts, el('div', { class: 'status-content' }, contentNodes))
    );
  }

  function buildAside() {
    return el('aside', { class: 'dash-aside', 'aria-label': '使用提示' },
      el('section', { class: 'aside-card' },
        el('h3', {}, '绑定之后，怎么和小墨说话'),
        el('ol', {},
          el('li', {}, '绑定成功后，打开微信，进入这个公众号的会话窗。'),
          el('li', {}, '直接发文字消息给小墨，不需要回到这张网页。'),
          el('li', {}, '回复会出现在微信里；这张网页只负责绑定，不显示聊天记录。')
        )
      ),
      el('section', { class: 'aside-card' },
        el('h3', {}, '这里只收文字'),
        el('p', {}, '当前只支持文字消息。图片、语音、视频不会被接收、保存或转写，发过去只会收到固定提示。')
      ),
      el('section', { class: 'aside-card aside-card--soft' },
        el('h3', {}, '退出、解绑与删除，不是一回事'),
        el('p', {}, '退出登录只撤销登录会话；解绑只撤销微信绑定与待扫二维码，聊天记录不会消失。目前没有用户自助删除或导出功能，正式聊天保存在部署者后端，需要人工处理。'),
        el('a', { class: 'link-arrow', href: './privacy.html' }, '看清数据怎么被保存 →')
      )
    );
  }

  function renderDashboard() {
    var busy = state.actionBusy;
    var username = state.user ? state.user.username : '';
    var top = el('div', { class: 'dash-top' },
      el('div', { class: 'dash-identity' },
        el('p', { class: 'eyebrow' }, '你的 Dear 门户'),
        el('h3', { class: 'dash-hello', tabindex: '-1', 'data-focus-key': 'dash-title' }, '你好，', el('span', { class: 'js-username' }, username), '。'),
        el('p', { class: 'dash-sub' }, '已登录。下面是这个账号的微信绑定状态。')
      ),
      el('div', { class: 'dash-tools' },
        el('button', {
          type: 'button', class: 'btn btn-quiet', 'data-focus-key': 'logout-btn', disabled: busy || null,
          'aria-busy': busy === 'loggingout' ? 'true' : null,
          onclick: function () { void performLogout(true); }
        }, busy === 'loggingout' ? '正在退出…' : '退出登录'),
        el('button', {
          type: 'button', class: 'btn btn-quiet', 'data-focus-key': 'logoutall-trigger',
          'aria-expanded': state.confirm === 'logoutall' ? 'true' : 'false',
          'aria-controls': state.confirm === 'logoutall' ? 'logoutall-confirm' : null,
          disabled: busy || state.confirm === 'logoutall' || null,
          onclick: function () {
            if (state.actionBusy) return;
            state.confirm = state.confirm === 'logoutall' ? null : 'logoutall';
            state.focusAfterRender = state.confirm === 'logoutall' ? 'confirm-logoutall' : 'logoutall-trigger';
            render();
            if (state.confirm === null) schedulePoll(POLL_INTERVAL_MS);
          }
        }, busy === 'loggingoutall' ? '正在退出全部设备…' : '退出全部设备')
      )
    );

    var children = [top];
    if (state.confirm === 'logoutall') children.push(confirmLogoutAllBox(busy));
    if (state.storageWarning) children.push(el('p', { class: 'callout callout--warn' }, '浏览器禁用了本标签页的会话存储，登录状态只在当前页面内有效，刷新后需要重新登录。'));
    children.push(el('div', { class: 'dash-grid' }, buildStatusCard(), buildAside()));
    return el('div', { class: 'dash' }, children);
  }

  function renderPending() {
    var isPages = isGithubPagesHost();
    var isFile = window.location.protocol === 'file:';
    var lead;
    if (isPages) {
      lead = '这张页面托管在 GitHub Pages 上，只负责把静态 HTML、CSS 和 JavaScript 送到你的浏览器，不会把 GitHub Pages 当成 Dear 后端来请求。部署者还没有在这里配置可用的服务后端，所以注册、登录和微信绑定暂时还不能使用。';
    } else if (isFile) {
      lead = '当前是直接打开的本地文件，没有可以连接的同源后端。请通过 Dear 后端提供的 /site/ 页面，或一个 http(s) 静态服务器打开，并由部署者配置后端地址后，才能注册、登录和绑定微信。';
    } else {
      lead = '当前页面还没有可用的 Dear 服务后端配置，注册、登录和微信绑定暂时还不能使用。';
    }
    return el('section', { class: 'paper-card notice-card', id: 'pending-card', tabindex: '-1', 'data-focus-key': 'pending-card', 'aria-labelledby': 'pending-title' },
      el('div', { class: 'notice-icon', 'aria-hidden': 'true' }, '☾'),
      el('h3', { id: 'pending-title' }, '尚未连接服务后端'),
      el('p', {}, '当前状态：待部署配置。', lead),
      el('p', { class: 'notice-extra' }, '部署者：请在发布前把 docs/config.js 里的 apiBase 填为实际后端地址（HTTPS 页面必须使用 HTTPS 后端；本地联调可使用 http://127.0.0.1:8080）。这个地址只能由部署者在代码中修改，不能由网址参数或浏览器存储改写。填好并重新发布后，注册、登录与绑定即可启用；在此之前这里不会发起任何 API 请求。'),
      el('div', { class: 'notice-actions' },
        el('a', { class: 'btn btn-ghost', href: './privacy.html' }, '先读隐私说明')
      )
    );
  }

  function renderInvalidConfig() {
    return el('section', { class: 'paper-card notice-card', id: 'invalid-config-card', tabindex: '-1', 'data-focus-key': 'invalid-config-card', 'aria-labelledby': 'invalid-config-title' },
      el('div', { class: 'notice-icon', 'aria-hidden': 'true' }, '!'),
      el('h3', { id: 'invalid-config-title' }, '服务后端配置无效'),
      el('p', {}, 'docs/config.js 里的 apiBase 必须是以 http:// 或 https:// 开头的完整地址，且不能包含用户名、密码、查询参数（?）或锚点（#）。当前配置无法使用，所以页面没有发起任何网络请求。'),
      el('p', { class: 'notice-extra' }, '请部署者修正 docs/config.js 并重新发布。为安全起见，后端地址不能通过网址参数、页面上传或浏览器缓存改写；这里也不会自动回退到其他主机。'),
      el('div', { class: 'notice-actions' },
        el('a', { class: 'btn btn-ghost', href: './privacy.html' }, '先读隐私说明')
      )
    );
  }

  function renderRestoring() {
    return el('div', { class: 'paper-card restoring-card', role: 'status' },
      el('p', { class: 'restoring-row' },
        el('span', { class: 'spinner', 'aria-hidden': 'true' }),
        el('span', {}, '正在确认服务连接与登录状态…')
      )
    );
  }

  function renderOffline() {
    var info = state.offlineError || { kind: 'network', message: '无法连接到服务后端，请稍后重试。' };
    var title = info.kind === 'network' ? '暂时连不上服务后端' : '门户服务暂时不可用';
    var extra = '';
    if (/^http:\/\//i.test(state.api.base || '') && window.location.protocol === 'https:') {
      extra += '当前页面是 HTTPS，而配置的 apiBase 是 HTTP，浏览器可能拦截这种混合内容请求。';
    }
    extra += '当前配置的 API 地址：' + apiDisplayBase() + '。页面不会自动改用其他主机。请确认 Dear 后端已启动、地址填写正确，并且当前网页的来源在后端允许的跨域来源列表中，然后再重试。';
    return el('section', { class: 'paper-card notice-card', id: 'offline-card', tabindex: '-1', 'data-focus-key': 'offline-card', 'aria-labelledby': 'offline-title' },
      el('div', { class: 'notice-icon', 'aria-hidden': 'true' }, '!'),
      el('h3', { id: 'offline-title' }, title),
      el('p', {}, info.message || '无法连接到服务后端，请稍后重试。'),
      el('p', { class: 'notice-extra' }, extra),
      el('div', { class: 'notice-actions' },
        el('button', {
          type: 'button', class: 'btn btn-primary', 'data-focus-key': 'offline-retry',
          onclick: function () { if (state.view === 'offline') void restoreSession(); }
        }, '重试连接'),
        el('a', { class: 'btn btn-ghost', href: './privacy.html' }, '阅读隐私说明')
      )
    );
  }

  // ---------- 12. 总渲染：按状态重建卡片，并把焦点还给合适的元素 ----------
  function render() {
    // 任何一次渲染前先校正过期：即使计时器被后台标签页节流，也不会把剩余 <=0 的码当作有效码渲染。
    if (state.qr && state.qr.status === 'ready' && !state.qr.expired && Date.now() >= state.qr.expiresAtMs) {
      if (markQrExpired(state.qr)) announce('绑定码已过期，请刷新二维码换一张。');
    }
    var app = document.getElementById('account-app');
    if (!app) return;
    var active = document.activeElement;
    var prevKey = active && typeof active.getAttribute === 'function' ? active.getAttribute('data-focus-key') : null;
    var root;
    switch (state.view) {
      case 'app': root = renderDashboard(); break;
      case 'auth': root = renderAuth(); break;
      case 'pending': root = renderPending(); break;
      case 'invalid-config': root = renderInvalidConfig(); break;
      case 'offline': root = renderOffline(); break;
      default: root = renderRestoring(); break;
    }
    app.className = 'account-shell' + (state.view === 'app' ? ' is-app' : '');
    app.replaceChildren(root);
    var desiredKey = state.focusAfterRender || prevKey;
    state.focusAfterRender = null;
    if (desiredKey) {
      var target = app.querySelector('[data-focus-key="' + desiredKey + '"]');
      if (target && typeof target.focus === 'function') {
        try { target.focus({ preventScroll: true }); } catch (e) { try { target.focus(); } catch (e2) { /* 忽略 */ } }
      }
    }
  }

  // ---------- 13. 启动 ----------
  function init() {
    var app = document.getElementById('account-app');
    if (!app) return;
    announcer = document.createElement('div');
    announcer.className = 'sr-only';
    announcer.setAttribute('aria-live', 'polite');
    announcer.setAttribute('aria-atomic', 'true');
    document.body.appendChild(announcer);

    state.api = resolveConfig();
    if (state.api.mode === 'pending') {
      state.view = 'pending';
      render();
      return;
    }
    if (state.api.mode === 'invalid') {
      state.view = 'invalid-config';
      render();
      return;
    }
    state.token = storage.read() || null;
    document.addEventListener('visibilitychange', handleVisibilityChange);
    void restoreSession();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
