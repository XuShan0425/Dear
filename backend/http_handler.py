"""
这个文件实现什么功能：承载 Dear 的 HTTP 路由分发与响应输出。
它负责什么：分发既有用户/后台/聊天 API，以及官网 Bearer 会话、只读的 OpenClaw 微信通道状态和静态官网；对 JSON 请求体做限额，实施精确 Origin CORS 与响应安全头。
它不负责什么：不定义主 agent 人格、不处理模型调用、不运行公众号 XML 回调或客服消息队列、不安装或代替 OpenClaw 登录。
对外暴露什么：XiaoMoHandler、parse_json_body。
依赖哪些关键模块：backend.auth、backend.admin_auth、backend.admin_service、backend.chat、backend.constants、backend.openclaw_status。
"""

import json
import os
import re
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from backend.admin_auth import (
    admin_auth_configured,
    build_admin_session_cookie,
    cleanup_expired_admin_sessions,
    get_admin_by_token,
    login_admin,
    read_admin_session_token_from_headers,
    remove_admin_session,
)
from backend.admin_service import (
    acknowledge_admin_risk_event,
    build_admin_dashboard_payload,
    list_active_user_sessions,
    list_admin_risk_events,
    list_admin_users,
    logout_all_sessions_for_user,
)
from backend.agent.sanitize import clean_user_message
from backend.auth import (
    build_session_cookie,
    get_user_by_token,
    login_portal_user,
    login_user,
    read_session_token_from_headers,
    register_user,
    remove_all_sessions_by_user,
    remove_session,
)
from backend.chat import fetch_chat_reply, sanitize_history
from backend.constants import ADMIN_INDEX_FILE, INDEX_FILE, MAX_MESSAGE_CHARS, MAX_REQUEST_BODY_BYTES, ROOT_DIR
from backend.db import cleanup_expired_sessions
from backend.openclaw_status import build_portal_channel_status

DOCS_DIR = (Path(ROOT_DIR) / "docs").resolve()
DEFAULT_PORTAL_ORIGINS = ("https://xushan0425.github.io", "http://127.0.0.1:8000", "http://localhost:8000")
STATIC_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
    ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}
HTML_CSP = "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; font-src 'self' data:; connect-src 'self' https: http://127.0.0.1:* http://localhost:*; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"


#下面代码实现的功能：解析 JSON 请求体（带长度上限与对象类型校验）
def parse_json_body(handler: BaseHTTPRequestHandler):
    # 为什么限制请求体：单条消息与服务端历史都有限额，若仍允许任意大的 Content-Length 读入内存，会被用来耗尽内存；先校验长度再读取。
    raw_content_length = handler.headers.get("Content-Length", "0")
    try:
        content_length = int(raw_content_length)
    except (TypeError, ValueError):
        return None, "请求体长度不合法"
    if content_length < 0:
        return None, "请求体长度不合法"
    if content_length > MAX_REQUEST_BODY_BYTES:
        return None, "请求体过大"
    raw_body = handler.rfile.read(content_length) if content_length else b""
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, "请求格式错误"
    if not isinstance(payload, dict):
        return None, "请求格式错误"
    return payload, None


#下面代码实现的功能：定义 HTTP 路由处理器
class XiaoMoHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed_url = urlsplit(self.path)
        route_path = parsed_url.path
        query = parse_qs(parsed_url.query)
        if route_path in {"/", "/index.html"}:
            self._send_html(INDEX_FILE.read_text(encoding="utf-8"))
            return

        if route_path in {"/admin", "/admin/", "/admin.html"}:
            self._send_html(ADMIN_INDEX_FILE.read_text(encoding="utf-8"))
            return

        # 正式官网与运营台拆分在 docs/ 和根入口：直接访问 Python 后端时也要能取到同源样式与脚本，
        # 复用 _send_site_file 的白名单扩展名、普通文件与目录逃逸校验，不新开任意磁盘读取面。
        if route_path in {"/privacy.html", "/config.js"} or route_path.startswith("/assets/"):
            self._send_site_file(route_path.lstrip("/"))
            return

        if route_path == "/healthz":
            self._send_json({"ok": True})
            return

        if route_path == "/site":
            self._send_bytes(b"", "text/plain; charset=utf-8", status=302, headers={"Location": "/site/"})
            return

        if route_path.startswith("/site/"):
            self._send_site_file(route_path[len("/site/"):])
            return

        if route_path == "/api/wechat/callback":
            self._retired_wechat_callback()
            return

        if route_path == "/api/portal/auth/me":
            self._handle_portal_me()
            return

        if route_path == "/api/portal/wechat":
            self._handle_portal_wechat_status()
            return

        if route_path in {"/api/portal/wechat/qr-image", "/api/portal/wechat/qr"}:
            self._openclaw_browser_qr_retired()
            return

        if route_path == "/api/auth/me":
            cleanup_expired_sessions()
            user = self._require_auth(optional=True)
            if not user:
                self._send_json({"authenticated": False})
                return
            self._send_json({"authenticated": True, "user": user})
            return

        if route_path == "/api/admin/me":
            self._handle_admin_me()
            return

        if route_path == "/api/admin/dashboard":
            self._handle_admin_dashboard()
            return

        if route_path == "/api/admin/users":
            self._handle_admin_users()
            return

        if route_path == "/api/admin/sessions":
            self._handle_admin_sessions()
            return

        if route_path == "/api/admin/risk-events":
            self._handle_admin_risk_events(query)
            return

        self._send_json({"error": "Not Found"}, status=404)

    def do_POST(self):
        parsed_url = urlsplit(self.path)
        route_path = parsed_url.path
        if route_path == "/api/wechat/callback":
            self._retired_wechat_callback()
            return

        if route_path == "/api/portal/auth/register":
            self._handle_portal_register()
            return

        if route_path == "/api/portal/auth/login":
            self._handle_portal_login()
            return

        if route_path == "/api/portal/auth/logout":
            self._handle_portal_logout(all_devices=False)
            return

        if route_path == "/api/portal/auth/logout_all":
            self._handle_portal_logout(all_devices=True)
            return

        if route_path == "/api/portal/wechat/qr":
            self._openclaw_browser_qr_retired()
            return

        if route_path == "/api/portal/wechat/unbind":
            self._openclaw_browser_qr_retired()
            return

        if route_path == "/api/auth/register":
            self._handle_register()
            return

        if route_path == "/api/auth/login":
            self._handle_login()
            return

        if route_path == "/api/auth/logout":
            self._handle_logout()
            return

        if route_path == "/api/auth/logout_all":
            self._handle_logout_all()
            return

        if route_path == "/api/chat":
            self._handle_chat()
            return

        if route_path == "/api/admin/login":
            self._handle_admin_login()
            return

        if route_path == "/api/admin/logout":
            self._handle_admin_logout()
            return

        if route_path == "/api/admin/users/logout_all":
            self._handle_admin_user_logout_all()
            return

        if route_path == "/api/admin/risk-events/acknowledge":
            self._handle_admin_risk_event_acknowledge()
            return

        self._send_json({"error": "Not Found"}, status=404)

    def do_OPTIONS(self):
        route_path = urlsplit(self.path).path
        if not route_path.startswith("/api/portal/"):
            self._send_json({"error": "Not Found"}, status=404)
            return
        if not self._cors_origin():
            self._send_bytes(b"", "text/plain; charset=utf-8", status=403)
            return
        self._send_bytes(b"", "text/plain; charset=utf-8", status=204, headers={
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type, X-Request-ID",
            "Access-Control-Max-Age": "600",
        })

    #下面代码实现的功能：处理用户注册
    def _handle_register(self):
        payload, err = parse_json_body(self)
        if err:
            self._send_json({"error": err}, status=400)
            return

        data, error_msg, status = register_user(
            str(payload.get("username", "")), str(payload.get("password", ""))
        )
        if error_msg:
            self._send_json({"error": error_msg}, status=status)
            return
        self._send_json(data, status=status)

    #下面代码实现的功能：处理用户登录
    def _handle_login(self):
        payload, err = parse_json_body(self)
        if err:
            self._send_json({"error": err}, status=400)
            return

        data, error_msg, status, cookie = login_user(
            str(payload.get("username", "")), str(payload.get("password", ""))
        )
        if error_msg:
            self._send_json({"error": error_msg}, status=status)
            return
        self._send_json(data, status=status, cookies=[cookie])

    #下面代码实现的功能：处理当前会话登出
    def _handle_logout(self):
        token = read_session_token_from_headers(self.headers)
        if token:
            remove_session(token)
        self._send_json({"ok": True}, cookies=[build_session_cookie("", max_age=0)])

    #下面代码实现的功能：处理账号全部会话登出
    def _handle_logout_all(self):
        user = self._require_auth()
        if not user:
            return
        remove_all_sessions_by_user(user["id"])
        self._send_json({"ok": True}, cookies=[build_session_cookie("", max_age=0)])

    #下面代码实现的功能：处理聊天请求
    def _handle_chat(self):
        user = self._require_auth()
        if not user:
            return

        chat_api_base_url = os.getenv("CHAT_API_BASE_URL", "").strip()
        chat_api_role = os.getenv("CHAT_API_ROLE", "").strip()
        api_url = os.getenv("API_URL", "").strip()
        api_key = os.getenv("API_KEY", "").strip()
        model_name = os.getenv("MODEL_NAME", "").strip()

        #下面代码实现的功能：优先允许 Dear 走独立 Web API；只有未配置该入口时才要求旧的直连模型配置完整
        if not chat_api_base_url and (not api_url or not api_key or not model_name):
            self._send_json(
                {
                    "error": (
                        "服务器未配置完成，请检查 .env 中的 CHAT_API_BASE_URL，"
                        "或补齐 API_URL、API_KEY、MODEL_NAME"
                    )
                },
                status=500,
            )
            return

        payload, err = parse_json_body(self)
        if err:
            self._send_json({"error": err}, status=400)
            return

        user_message = clean_user_message(payload.get("message", ""))
        if not user_message:
            self._send_json({"error": "消息不能为空"}, status=400)
            return
        # 为什么在路由层拦截超长消息：尽早返回温和提示，避免把超长文本送进上游消耗额度或撑大服务端记忆；长度按清洗后的字符数计算。
        if len(user_message) > MAX_MESSAGE_CHARS:
            self._send_json({"error": f"这段话有点长，试着缩短到 {MAX_MESSAGE_CHARS} 字以内再发给我吧。"}, status=400)
            return

        raw_conversation_id = payload.get("conversation_id", "")
        conversation_id = raw_conversation_id.strip() if isinstance(raw_conversation_id, str) else ""
        history = sanitize_history(payload.get("history", []))
        data, error_payload, status = fetch_chat_reply(
            api_url=api_url,
            api_key=api_key,
            model_name=model_name,
            user_message=user_message,
            history=history,
            user_id=str(user["id"]),
            username=str(user["username"]),
            conversation_id=conversation_id,
            web_api_base_url=chat_api_base_url,
            web_api_role=chat_api_role,
            request_id=str(self.headers.get("X-Request-ID", "")).strip(),
        )
        if error_payload:
            self._send_json(error_payload, status=status)
            return
        self._send_json(data, status=status)

    # ---------- 官网静态资源与跨站 Bearer 会话 ----------
    def _cors_origin(self):
        origin = str(self.headers.get("Origin", "")).strip()
        if not origin:
            return ""
        allowed = {item.strip().rstrip("/") for item in DEFAULT_PORTAL_ORIGINS}
        allowed.update(item.strip().rstrip("/") for item in os.getenv("PORTAL_ALLOWED_ORIGINS", "").split(",") if item.strip())
        return origin if origin in allowed else ""

    def _portal_token(self) -> str:
        authorization = str(self.headers.get("Authorization", "")).strip()
        if authorization:
            parts = authorization.split()
            if len(parts) == 2 and parts[0].lower() == "bearer" and len(parts[1]) <= 256:
                return parts[1]
            return ""
        return read_session_token_from_headers(self.headers)

    def _require_portal_auth(self, optional=False):
        cleanup_expired_sessions()
        token = self._portal_token()
        user = get_user_by_token(token) if token else None
        if user:
            return user
        if optional:
            return None
        self._send_json({"error": "请先登录官网账号", "code": "portal_auth_required"}, status=401)
        return None

    def _handle_portal_me(self):
        user = self._require_portal_auth(optional=True)
        if not user:
            self._send_json({"authenticated": False})
            return
        self._send_json({"authenticated": True, "user": user})

    def _handle_portal_register(self):
        payload, err = parse_json_body(self)
        if err:
            self._send_json({"error": err}, status=400)
            return
        username = payload.get("username", "")
        password = payload.get("password", "")
        if not isinstance(username, str) or not isinstance(password, str):
            self._send_json({"error": "用户名或密码格式不合法"}, status=400)
            return
        data, error_msg, status = register_user(username, password)
        if error_msg:
            self._send_json({"error": error_msg}, status=status)
            return
        self._send_json(data, status=status)

    def _handle_portal_login(self):
        payload, err = parse_json_body(self)
        if err:
            self._send_json({"error": err}, status=400)
            return
        username = payload.get("username", "")
        password = payload.get("password", "")
        if not isinstance(username, str) or not isinstance(password, str):
            self._send_json({"error": "用户名或密码格式不合法"}, status=400)
            return
        data, error_msg, status = login_portal_user(username, password)
        if error_msg:
            self._send_json({"error": error_msg}, status=status)
            return
        # 仅官网登录响应返回原始会话令牌；它等同于登录凭据，页面只放 sessionStorage，不写 URL/日志/静态仓库。
        self._send_json(data, status=status)

    def _handle_portal_logout(self, all_devices=False):
        user = self._require_portal_auth()
        if not user:
            return
        token = self._portal_token()
        if all_devices:
            remove_all_sessions_by_user(user["id"])
        elif token:
            remove_session(token)
        self._send_json({"ok": True}, cookies=[build_session_cookie("", max_age=0)])

    def _send_site_file(self, relative):
        decoded = unquote(relative)
        if decoded in {"", "/"}:
            decoded = "index.html"
        elif decoded.endswith("/"):
            decoded += "index.html"
        # 静态站只发布 docs 下白名单扩展名的普通文件，不暴露项目记录、源码、环境变量或路径穿越目标。
        if "\\" in decoded or not re.fullmatch(r"[A-Za-z0-9._/-]+", decoded):
            self._send_json({"error": "Not Found"}, status=404)
            return
        parts = decoded.split("/")
        if any(not part or part in {".", ".."} or part.startswith(".") for part in parts):
            self._send_json({"error": "Not Found"}, status=404)
            return
        target = (DOCS_DIR / Path(*parts)).resolve()
        try:
            target.relative_to(DOCS_DIR)
        except ValueError:
            self._send_json({"error": "Not Found"}, status=404)
            return
        content_type = STATIC_CONTENT_TYPES.get(target.suffix.lower())
        if not content_type or not target.is_file():
            self._send_json({"error": "Not Found"}, status=404)
            return
        body = target.read_bytes()
        self._send_bytes(body, content_type, cache_control="no-cache", is_html=content_type.startswith("text/html"))

    # ---------- OpenClaw 微信通道：只读状态与旧链路退役 ----------
    def _retired_wechat_callback(self):
        # 为什么显式返回 410：旧公众号 XML 回调已移除，不能让部署者误以为配置 WECHAT_* 后仍在提供自动回复，也不能把它当作 OpenClaw 回调。
        self._send_json({
            "error": "Dear 已停用微信公众号回调。微信接入改为由 OpenClaw Gateway 侧的腾讯插件处理，Dear 不提供自动回复回调。",
            "code": "legacy_wechat_callback_retired",
        }, status=410)

    def _openclaw_browser_qr_retired(self):
        # 为什么不在网页生成二维码：OpenClaw 官方 QR 登录由部署者在 Gateway 同一台机器运行 CLI 发起，不是 Dear 用户级绑定；没有真实提供者时不画假码。
        self._send_json({
            "error": "网页不生成微信登录二维码。请由部署者在 OpenClaw Gateway 所在机器使用官方命令发起扫码。",
            "code": "openclaw_qr_not_hosted_here",
            "docs_url": "https://docs.openclaw.ai/channels/wechat",
        }, status=410)

    def _handle_portal_wechat_status(self):
        user = self._require_portal_auth()
        if not user:
            return
        self._send_json(build_portal_channel_status())

    #下面代码实现的功能：返回后台登录态，用于页面初始化
    def _handle_admin_me(self):
        cleanup_expired_admin_sessions()
        admin = self._require_admin(optional=True)
        payload = {
            "configured": admin_auth_configured(),
            "authenticated": bool(admin),
        }
        if admin:
            payload["admin"] = admin
        self._send_json(payload)

    #下面代码实现的功能：处理后台管理员登录
    def _handle_admin_login(self):
        payload, err = parse_json_body(self)
        if err:
            self._send_json({"error": err}, status=400)
            return

        data, error_msg, status, cookie = login_admin(
            str(payload.get("username", "")), str(payload.get("password", ""))
        )
        if error_msg:
            self._send_json({"error": error_msg}, status=status)
            return
        self._send_json(data, status=status, cookies=[cookie])

    #下面代码实现的功能：处理后台管理员登出
    def _handle_admin_logout(self):
        token = read_admin_session_token_from_headers(self.headers)
        if token:
            remove_admin_session(token)
        self._send_json({"ok": True}, cookies=[build_admin_session_cookie("", max_age=0)])

    #下面代码实现的功能：返回后台总览数据
    def _handle_admin_dashboard(self):
        admin = self._require_admin()
        if not admin:
            return
        self._send_json(build_admin_dashboard_payload())

    #下面代码实现的功能：返回后台用户列表
    def _handle_admin_users(self):
        admin = self._require_admin()
        if not admin:
            return
        self._send_json(list_admin_users())

    #下面代码实现的功能：返回后台会话列表
    def _handle_admin_sessions(self):
        admin = self._require_admin()
        if not admin:
            return
        self._send_json(list_active_user_sessions())

    #下面代码实现的功能：返回后台风险事件列表（可按 open/acknowledged 过滤）
    def _handle_admin_risk_events(self, query):
        admin = self._require_admin()
        if not admin:
            return
        status = query.get("status", [""])[0]
        limit = query.get("limit", [""])[0]
        self._send_json(list_admin_risk_events(status=status, limit=limit or None))

    #下面代码实现的功能：把一条风险事件标记为已跟进
    def _handle_admin_risk_event_acknowledge(self):
        admin = self._require_admin()
        if not admin:
            return
        payload, err = parse_json_body(self)
        if err:
            self._send_json({"error": err}, status=400)
            return
        data, error_msg, status = acknowledge_admin_risk_event(payload.get("event_id"), admin)
        if error_msg:
            self._send_json({"error": error_msg}, status=status)
            return
        self._send_json(data, status=status)

    #下面代码实现的功能：执行后台用户全部设备下线
    def _handle_admin_user_logout_all(self):
        admin = self._require_admin()
        if not admin:
            return

        payload, err = parse_json_body(self)
        if err:
            self._send_json({"error": err}, status=400)
            return

        user_id_raw = payload.get("user_id")
        try:
            user_id = int(user_id_raw)
        except (TypeError, ValueError):
            self._send_json({"error": "user_id 不合法"}, status=400)
            return

        data, error_msg, status = logout_all_sessions_for_user(user_id)
        if error_msg:
            self._send_json({"error": error_msg}, status=status)
            return
        self._send_json(data, status=status)

    #下面代码实现的功能：校验普通用户登录状态
    def _require_auth(self, optional=False):
        cleanup_expired_sessions()
        token = read_session_token_from_headers(self.headers)
        if not token:
            if optional:
                return None
            self._send_json({"error": "请先登录"}, status=401)
            return None

        user = get_user_by_token(token)
        if not user:
            if optional:
                return None
            self._send_json(
                {"error": "登录已失效，请重新登录"},
                status=401,
                cookies=[build_session_cookie("", max_age=0)],
            )
            return None
        return user

    #下面代码实现的功能：校验后台管理员登录状态
    def _require_admin(self, optional=False):
        if not admin_auth_configured():
            if optional:
                return None
            self._send_json(
                {"error": "后台未配置管理员账号，请先在 .env 中设置 ADMIN_USERNAME 和 ADMIN_PASSWORD"},
                status=503,
            )
            return None

        cleanup_expired_admin_sessions()
        token = read_admin_session_token_from_headers(self.headers)
        if not token:
            if optional:
                return None
            self._send_json({"error": "请先登录后台"}, status=401)
            return None

        admin = get_admin_by_token(token)
        if not admin:
            if optional:
                return None
            self._send_json(
                {"error": "后台登录已失效，请重新登录"},
                status=401,
                cookies=[build_admin_session_cookie("", max_age=0)],
            )
            return None
        return admin

    #下面代码实现的功能：关闭默认日志输出
    def log_message(self, fmt, *args):
        return

    #下面代码实现的功能：统一输出响应与安全头
    def _send_bytes(self, body: bytes, content_type: str, status: int = 200, *, cookies=None, headers=None, cache_control=None, is_html=False):
        self.send_response(status)
        if cookies:
            for cookie in cookies:
                self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if is_html:
            self.send_header("Content-Security-Policy", HTML_CSP)
        if cache_control:
            self.send_header("Cache-Control", cache_control)
        if headers:
            for key, value in headers.items():
                self.send_header(key, value)
        if urlsplit(self.path).path.startswith("/api/portal/"):
            origin = self._cors_origin()
            if origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Credentials", "true")
                self.send_header("Vary", "Origin")
        self.end_headers()
        if body:
            self.wfile.write(body)

    #下面代码实现的功能：返回 HTML 内容
    def _send_html(self, html: str, status: int = 200):
        self._send_bytes(html.encode("utf-8"), "text/html; charset=utf-8", status, is_html=True, cache_control="no-cache")

    #下面代码实现的功能：返回 JSON 内容（含 API 不缓存头）
    def _send_json(self, data, status: int = 200, cookies=None):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status, cookies=cookies, cache_control="no-store")
