"""
这个文件实现什么功能：微信官方 API 的纯标准库客户端（access_token、临时带参二维码、二维码图片、客服文本消息）。
它负责什么：安全拼接固定官方路径、校验响应、缓存 token、对过期 token 刷新一次、区分可重试与不可重试错误。
它不负责什么：不保存 AppSecret 到数据库、不构造对外 URL、不执行绑定业务。客户端本层不重试客服发送；上层 outbox 对响应不明/5xx 等模糊故障会有限重试，因此可能重复送达。
对外暴露什么：WeChatAPIError、WeChatAPIClient。
依赖哪些关键模块：base64、hashlib、json、threading、time、urllib、wechat.config、wechat.protocol。
"""
import base64
import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import WeChatConfig
from .protocol import _OPENID_RE

MAX_JSON_BYTES = 64 * 1024
MAX_IMAGE_BYTES = 1024 * 1024
_TOKEN_LOCK = threading.Lock()
_TOKEN_CACHE = {}
_INVALID_TOKEN_CODES = {"40001", "40014", "42001"}


class WeChatAPIError(Exception):
    def __init__(self, code, retryable: bool = False, http_status: int = None):
        self.code = str(code)
        self.retryable = bool(retryable)
        self.http_status = http_status
        super().__init__(f"WeChat API error: {self.code}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # 为什么禁用跳转：token 在查询串里，跟随第三方重定向可能把凭据送到非微信主机。
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


class WeChatAPIClient:
    def __init__(self, config: WeChatConfig, *, clock=None, opener=None, timeout: float = 10):
        if not config.ready:
            raise ValueError("微信配置不完整，不能创建 API 客户端")
        self.config = config
        self._clock = clock or time.monotonic
        self._opener = opener or _OPENER
        self._timeout = timeout

    def _url(self, path: str, *, base_url: str = None) -> str:
        # 所有 path 都由本类常量或以 urlencode 生成的查询串组成；不接受请求参数直接拼主机。
        if not path.startswith("/"):
            raise ValueError("API path 必须以 / 开头")
        return (base_url or self.config.api_base_url).rstrip("/") + path

    def _read_limited(self, response, limit: int) -> bytes:
        data = response.read(limit + 1)
        if len(data) > limit:
            raise WeChatAPIError("response_too_large")
        return data

    def _request_raw(self, method: str, path: str, *, payload=None, timeout=None, base_url: str = None) -> tuple:
        body = None
        headers = {"Accept": "application/json, image/*", "User-Agent": "Dear-WeChat/1.0"}
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(self._url(path, base_url=base_url), data=body, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=timeout or self._timeout) as response:
                status = getattr(response, "status", 200)
                if status != 200:
                    raise WeChatAPIError(f"http_{status}", retryable=status >= 500 or status == 429, http_status=status)
                limit = MAX_IMAGE_BYTES if "showqrcode" in path else MAX_JSON_BYTES
                data = self._read_limited(response, limit)
                content_type = str(response.headers.get("Content-Type", "")).split(";", 1)[0].strip().lower()
                return data, content_type
        except WeChatAPIError:
            raise
        except urllib.error.HTTPError as exc:
            status = exc.code
            try:
                exc.close()
            finally:
                raise WeChatAPIError(f"http_{status}", retryable=status >= 500 or status == 429, http_status=status) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            # 绝不把含 access_token 的 URL 拼入异常；上层只需要知道这是可重试的网络失败。
            raise WeChatAPIError("network", retryable=True) from None
        except ValueError:
            raise WeChatAPIError("invalid_response") from None

    def _request_json(self, method: str, path: str, *, payload=None, timeout=None) -> dict:
        data, _content_type = self._request_raw(method, path, payload=payload, timeout=timeout)
        try:
            decoded = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise WeChatAPIError("invalid_response") from None
        if not isinstance(decoded, dict):
            raise WeChatAPIError("invalid_response")
        errcode = decoded.get("errcode", 0)
        if errcode not in (0, "0", None):
            try:
                numeric = int(errcode)
            except (TypeError, ValueError):
                raise WeChatAPIError("invalid_response") from None
            raise WeChatAPIError(numeric, retryable=numeric == -1)
        return decoded

    def _token_cache_key(self):
        secret_hash = hashlib.sha256(self.config.app_secret.encode("utf-8")).hexdigest()
        return (self.config.api_base_url, self.config.app_id, secret_hash)

    def invalidate_access_token(self) -> None:
        with _TOKEN_LOCK:
            _TOKEN_CACHE.pop(self._token_cache_key(), None)

    def get_access_token(self, *, force_refresh: bool = False) -> str:
        key = self._token_cache_key()
        with _TOKEN_LOCK:
            cached = _TOKEN_CACHE.get(key)
            if not force_refresh and cached and cached[1] > self._clock():
                return cached[0]
            query = urllib.parse.urlencode({
                "grant_type": "client_credential",
                "appid": self.config.app_id,
                "secret": self.config.app_secret,
            })
            data = self._request_json("GET", "/cgi-bin/token?" + query)
            token = data.get("access_token")
            expires_in = data.get("expires_in")
            if not isinstance(token, str) or not (1 <= len(token) <= 2048) or any(ord(ch) <= 32 for ch in token):
                raise WeChatAPIError("invalid_token_response")
            if isinstance(expires_in, bool) or not isinstance(expires_in, int) or expires_in <= 0:
                raise WeChatAPIError("invalid_token_response")
            lifetime = max(1, min(expires_in, 7200) - 300)
            _TOKEN_CACHE[key] = (token, self._clock() + lifetime)
            return token

    def _with_access_token(self, operation):
        for attempt in range(2):
            token = self.get_access_token(force_refresh=attempt > 0)
            try:
                return operation(token)
            except WeChatAPIError as exc:
                # 官方过期/无效 token 可在本层安全刷新后重试一次；网络超时/5xx 留给上层 outbox 判断，本层不直接重发。
                if attempt == 0 and exc.code in _INVALID_TOKEN_CODES:
                    self.invalidate_access_token()
                    continue
                raise
        raise WeChatAPIError("invalid_token_response")

    def create_bind_qr(self, scene: str, ttl_seconds: int) -> dict:
        if not isinstance(scene, str) or not (1 <= len(scene) <= 64) or any(ord(ch) <= 32 for ch in scene):
            raise ValueError("scene 格式不合法")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not (1 <= ttl_seconds <= 2592000):
            raise ValueError("ttl_seconds 格式不合法")
        payload = {
            "expire_seconds": ttl_seconds,
            "action_name": "QR_STR_SCENE",
            "action_info": {"scene": {"scene_str": scene}},
        }

        def operation(token):
            query = urllib.parse.urlencode({"access_token": token})
            return self._request_json("POST", "/cgi-bin/qrcode/create?" + query, payload=payload)

        data = self._with_access_token(operation)
        ticket = data.get("ticket")
        if not isinstance(ticket, str) or not (1 <= len(ticket) <= 2048) or any(ord(ch) <= 32 or ord(ch) == 127 for ch in ticket):
            raise WeChatAPIError("invalid_qrcode_response")
        expire_seconds = data.get("expire_seconds", ttl_seconds)
        if isinstance(expire_seconds, bool) or not isinstance(expire_seconds, int) or expire_seconds <= 0:
            expire_seconds = ttl_seconds
        qr_url = data.get("url", "")
        if not isinstance(qr_url, str) or len(qr_url) > 2048:
            raise WeChatAPIError("invalid_qrcode_response")
        return {"ticket": ticket, "expire_seconds": min(expire_seconds, ttl_seconds), "url": qr_url}

    def fetch_qr_image(self, ticket: str) -> tuple:
        if not isinstance(ticket, str) or not (1 <= len(ticket) <= 2048) or any(ord(ch) <= 32 for ch in ticket):
            raise ValueError("ticket 格式不合法")
        query = urllib.parse.urlencode({"ticket": ticket})
        # ticket 的换图端点在 mp.weixin.qq.com；token 与消息 API 才在 api.weixin.qq.com。
        data, content_type = self._request_raw("GET", "/cgi-bin/showqrcode?" + query,
                                               base_url=self.config.resolved_qr_image_base())
        if content_type == "image/jpg":
            content_type = "image/jpeg"
        if content_type not in {"image/jpeg", "image/png"} or not data:
            raise WeChatAPIError("invalid_qrcode_image")
        return data, content_type

    def send_text(self, openid: str, content: str) -> None:
        if not isinstance(openid, str) or not _OPENID_RE.fullmatch(openid):
            raise ValueError("openid 格式不合法")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("客服文本不能为空")
        payload = {"touser": openid, "msgtype": "text", "text": {"content": content}}

        def operation(token):
            query = urllib.parse.urlencode({"access_token": token})
            return self._request_json("POST", "/cgi-bin/message/custom/send?" + query, payload=payload)

        self._with_access_token(operation)
