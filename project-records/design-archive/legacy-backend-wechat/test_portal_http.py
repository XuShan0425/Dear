"""官网门户与微信接入的真实本机 HTTP 集成测试。

这个文件实现什么功能：启动真实 XiaoMoHandler 与模拟模型/微信上游，以门户 Bearer 会话走通注册登录、CORS、二维码、回调、绑定、异步文字回复和隐私保留。
它负责什么：验证 HTTP 鉴权、状态码、响应头、真实官方格式客户端与 worker 的配合、持久化及解绑后的数据保留。
它不负责什么：不访问公网、不执行真实扫码或真实模型推理；上线权限与公网 HTTPS 由部署清单另行验证。
依赖哪些关键模块：tests/__init__.py（临时 SQLite）、backend.http_handler、backend.wechat（真实客户端/服务/后台线程）、backend.db。
"""
import base64
import hashlib
import json
import os
import threading
import time
import unittest
import uuid
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, build_opener
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookiejar import CookieJar
from urllib.request import HTTPCookieProcessor

from backend.db import DB_CONN, DB_LOCK, init_db
from backend.http_handler import XiaoMoHandler
from backend.wechat import WeChatRuntime, WeChatService, load_wechat_config
from backend.wechat import store as wechat_store
from backend.wechat.crypto import WeChatCrypto, compute_signature
from backend.wechat.runtime import BIND_SUCCESS, OPENID_BOUND_OTHER, TOO_LONG, UNBOUND

PASSWORD = "DearTest123!"
WECHAT_TOKEN = "portal-test-token"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
UNSET = object()


class FakeState:
    def __init__(self):
        self.lock = threading.RLock()
        self.reset()
    def reset(self):
        with self.lock:
            self.token_calls = 0
            self.qr_creates = []
            self.image_requests = []
            self.sent = []
            self.chats = []
            self.chat_reply = "我在这儿，慢慢说。"
            self.chat_status = 200
    def sent_to(self, openid):
        with self.lock:
            return [item["text"]["content"] for item in self.sent if item["touser"] == openid]
    def chats_list(self):
        with self.lock:
            return list(self.chats)
    def creates_list(self):
        with self.lock:
            return list(self.qr_creates)
    def images_list(self):
        with self.lock:
            return list(self.image_requests)


STATE = FakeState()


class FakeUpstream(BaseHTTPRequestHandler):
    def _json(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        if parsed.path == "/cgi-bin/token":
            with STATE.lock:
                STATE.token_calls += 1
            self._json(200, {"access_token": "mock-access-token", "expires_in": 7200})
            return
        if parsed.path == "/cgi-bin/showqrcode":
            with STATE.lock:
                STATE.image_requests.append({"ticket": query.get("ticket", [""])[0]})
            if query.get("ticket", [""])[0] == "":
                self._json(400, {"errcode": 40007})
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(PNG)))
            self.end_headers()
            self.wfile.write(PNG)
            return
        self._json(404, {"error": "not found"})
    def do_POST(self):
        parsed = urlsplit(self.path)
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        if parsed.path == "/cgi-bin/qrcode/create":
            scene = body["action_info"]["scene"]["scene_str"]
            with STATE.lock:
                STATE.qr_creates.append({"scene": scene, "ttl": body["expire_seconds"], "action": body["action_name"]})
                ticket = f"mock-ticket-{len(STATE.qr_creates)}"
            self._json(200, {"ticket": ticket, "expire_seconds": body["expire_seconds"], "url": "https://mock.invalid/q/" + ticket})
            return
        if parsed.path == "/cgi-bin/message/custom/send":
            with STATE.lock:
                STATE.sent.append(body)
            self._json(200, {"errcode": 0, "errmsg": "ok"})
            return
        if parsed.path == "/v1/chat/completions":
            with STATE.lock:
                STATE.chats.append(body)
                status, reply = STATE.chat_status, STATE.chat_reply
            if status != 200:
                self._json(status, {"error": "mock upstream failure"})
                return
            self._json(200, {"choices": [{"message": {"role": "assistant", "content": reply}}]})
            return
        self._json(404, {"error": "not found"})
    def log_message(self, fmt, *args):
        return


def text_event(openid, event, key, create_time):
    return (f"<xml><ToUserName><![CDATA[gh_portal_test]]></ToUserName><FromUserName><![CDATA[{openid}]]></FromUserName>"
            f"<CreateTime>{create_time}</CreateTime><MsgType><![CDATA[event]]></MsgType>"
            f"<Event><![CDATA[{event}]]></Event><EventKey><![CDATA[{key}]]></EventKey></xml>").encode("utf-8")


def text_message(openid, content, msg_id):
    return (f"<xml><ToUserName><![CDATA[gh_portal_test]]></ToUserName><FromUserName><![CDATA[{openid}]]></FromUserName>"
            f"<CreateTime>1798538400</CreateTime><MsgType><![CDATA[text]]></MsgType>"
            f"<Content><![CDATA[{content}]]></Content><MsgId>{msg_id}</MsgId></xml>").encode("utf-8")


class PortalHttpIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstream)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), XiaoMoHandler)
        for server in (cls.upstream, cls.server):
            server.daemon_threads = True
        upstream_url = f"http://127.0.0.1:{cls.upstream.server_address[1]}"
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.env = patch.dict(os.environ, {
            "API_URL": upstream_url + "/v1", "API_KEY": "test-key", "MODEL_NAME": "mock-model",
            "CHAT_API_BASE_URL": "", "CHAT_API_ROLE": "", "DEAR_AGENT_CORE_VERSION": "v1.1",
            "WECHAT_APP_ID": "wx1234567890", "WECHAT_APP_SECRET": "mock-secret-not-real",
            "WECHAT_TOKEN": WECHAT_TOKEN, "WECHAT_ENCODING_AES_KEY": "", "WECHAT_ENCRYPT_MODE": "plain",
            "WECHAT_ORIGINAL_ID": "gh_portal_test", "WECHAT_API_BASE_URL": upstream_url,
            "WECHAT_QR_TTL_SECONDS": "900", "PORTAL_ALLOWED_ORIGINS": "https://preview.example.test",
        }, clear=False)
        cls.env.start()
        config = load_wechat_config()
        assert config.ready, config.errors
        cls.worker = WeChatRuntime(WeChatService(config), poll_interval=0.02, prune_interval_seconds=60)
        cls.worker.start()
        cls.upstream_thread = threading.Thread(target=cls.upstream.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        cls.upstream_thread.start()
        cls.server_thread.start()
        cls.event_time = 1798538400
        cls.msg_id = 700000

    @classmethod
    def tearDownClass(cls):
        try:
            cls.worker.stop(timeout=3)
        finally:
            for server in (cls.server, cls.upstream):
                server.shutdown()
                server.server_close()
            for thread in (cls.server_thread, cls.upstream_thread):
                thread.join(timeout=2)
            cls.env.stop()

    def setUp(self):
        STATE.reset()
        with DB_LOCK:
            for table in ("wechat_outbox", "wechat_inbound", "wechat_qr_challenges", "wechat_links"):
                DB_CONN.execute(f"DELETE FROM {table}")
            DB_CONN.commit()
        self.tag = uuid.uuid4().hex[:10]

    def _request(self, method, path, *, payload=UNSET, raw_body=None, token=None, headers=None, opener=None):
        data = raw_body
        request_headers = {}
        if payload is not UNSET:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if data is not None:
            request_headers["Content-Type"] = "application/json; charset=utf-8"
        if token is not None:
            request_headers["Authorization"] = "Bearer " + token
        if headers:
            request_headers.update(headers)
        req = Request(self.base_url + path, data=data, headers=request_headers, method=method)
        client = opener or build_opener()
        try:
            with client.open(req, timeout=10) as response:
                status = response.status
                response_headers = {key.lower(): value for key, value in response.headers.items()}
                raw = response.read()
        except HTTPError as exc:
            status = exc.code
            response_headers = {key.lower(): value for key, value in exc.headers.items()}
            try:
                raw = exc.read()
            finally:
                exc.close()
        text = raw.decode("utf-8", errors="replace")
        try:
            body = json.loads(text) if text else None
        except json.JSONDecodeError:
            body = None
        return status, response_headers, raw, body

    def _account(self, prefix="p"):
        username = prefix + self.tag
        status, _headers, _raw, body = self._request("POST", "/api/portal/auth/register", payload={"username": username, "password": PASSWORD})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["ok"])
        status, headers, _raw, body = self._request("POST", "/api/portal/auth/login", payload={"username": username, "password": PASSWORD})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["token"])
        self.assertGreater(body["expires_in"], 0)
        self.assertNotIn("set-cookie", headers)
        return username, body["token"], body["user"]

    def _wait_for(self, predicate, timeout=6):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(0.02)
        self.fail("等待后台处理或模拟上游超时")

    def _callback(self, xml, *, signature=None):
        ts, nonce = "1798538400", "portalnonce1"
        sig = signature if signature is not None else compute_signature(WECHAT_TOKEN, ts, nonce)
        return self._request("POST", f"/api/wechat/callback?signature={sig}&timestamp={ts}&nonce={nonce}", raw_body=xml, headers={"Content-Type": "application/xml"})

    def _qr(self, token):
        status, _headers, _raw, body = self._request("POST", "/api/portal/wechat/qr", token=token, payload={})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["qr"]["status"], "ready")
        return body

    def test_bearer_auth_logout_all_cors_static_and_traversal(self):
        username, token, user = self._account()
        self.assertEqual(user["username"], username)
        status, headers, _raw, body = self._request("GET", "/api/portal/auth/me", token=token)
        self.assertEqual(status, 200)
        self.assertTrue(body["authenticated"])
        self.assertNotIn("token", body)
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(self._request("GET", "/api/portal/auth/me", token="invalid")[3], {"authenticated": False})
        status, _headers, _raw, body = self._request("GET", "/api/portal/wechat")
        self.assertEqual((status, body["code"]), (401, "portal_auth_required"))
        self.assertEqual(self._request("GET", "/api/portal/wechat", token="bad")[0], 401)
        self.assertEqual(self._request("POST", "/api/portal/auth/login", payload={"username": username, "password": "wrong-password"})[0], 401)
        # 旧同源 Cookie 入口仍可使用；显式携带错误 Bearer 时不能回退到 Cookie。
        cookie_opener = build_opener(HTTPCookieProcessor(CookieJar()))
        status, _headers, _raw, body = self._request("POST", "/api/auth/login", payload={"username": username, "password": PASSWORD}, opener=cookie_opener)
        self.assertEqual(status, 200, body)
        self.assertTrue(self._request("GET", "/api/portal/auth/me", opener=cookie_opener)[3]["authenticated"])
        self.assertFalse(self._request("GET", "/api/portal/auth/me", opener=cookie_opener, token="bad")[3]["authenticated"])
        # 精确来源才获得 CORS 响应头；预检不向任意站点开放。
        good = {"Origin": "https://xushan0425.github.io"}
        status, headers, _raw, body = self._request("POST", "/api/portal/auth/login", payload={"username": username, "password": PASSWORD}, headers=good)
        self.assertEqual(status, 200, body)
        self.assertEqual(headers.get("access-control-allow-origin"), good["Origin"])
        self.assertEqual(headers.get("vary"), "Origin")
        status, headers, _raw, _body = self._request("POST", "/api/portal/auth/login", payload={"username": username, "password": PASSWORD}, headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 200)
        self.assertNotIn("access-control-allow-origin", headers)
        status, headers, _raw, _body = self._request("OPTIONS", "/api/portal/auth/login", headers={"Origin": "https://preview.example.test"})
        self.assertEqual(status, 204)
        self.assertEqual(headers.get("access-control-allow-origin"), "https://preview.example.test")
        self.assertIn("Authorization", headers.get("access-control-allow-headers", ""))
        self.assertEqual(self._request("OPTIONS", "/api/portal/auth/login", headers={"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self._request("OPTIONS", "/api/admin/dashboard", headers=good)[0], 404)
        # 静态站只从 docs 提供公开网页；编码路径穿越、隐藏文件与非白名单扩展名都不暴露。
        status, headers, raw, _body = self._request("GET", "/site/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        self.assertIn("default-src", headers.get("content-security-policy", ""))
        self.assertIn("frame-ancestors", headers.get("content-security-policy", ""))
        self.assertIn("Dear".encode("utf-8"), raw)
        for blocked in ("/site/%2e%2e/backend/db.py", "/site/%2e%2e/.env", "/site/.env", "/site/backend/db.py", "/site/assets/not-there.js"):
            self.assertEqual(self._request("GET", blocked)[0], 404, blocked)
        # 退出只撤销本设备会话；注销全部设备会连带撤销第二个登录令牌。
        status, _headers, _raw, second_login = self._request("POST", "/api/portal/auth/login", payload={"username": username, "password": PASSWORD})
        self.assertEqual(status, 200)
        second = second_login["token"]
        self.assertEqual(self._request("POST", "/api/portal/auth/logout", token=token, payload={})[3], {"ok": True})
        self.assertFalse(self._request("GET", "/api/portal/auth/me", token=token)[3]["authenticated"])
        self.assertTrue(self._request("GET", "/api/portal/auth/me", token=second)[3]["authenticated"])
        self.assertEqual(self._request("POST", "/api/portal/auth/logout_all", token=second, payload={})[3], {"ok": True})
        self.assertFalse(self._request("GET", "/api/portal/auth/me", token=second)[3]["authenticated"])
        self.assertEqual(self._request("POST", "/api/portal/auth/logout_all", payload={})[0], 401)

    def test_unconfigured_wechat_is_honest_and_legacy_chat_still_runs(self):
        _username, token, _user = self._account("u")
        blank = {key: "" for key in ("WECHAT_APP_ID", "WECHAT_APP_SECRET", "WECHAT_TOKEN", "WECHAT_ENCODING_AES_KEY", "WECHAT_ORIGINAL_ID")}
        with patch.dict(os.environ, blank, clear=False):
            status, _headers, _raw, body = self._request("GET", "/api/portal/wechat", token=token)
            self.assertEqual(status, 200)
            self.assertEqual((body["available"], body["bound"], body["qr"]), (False, False, {"status": "none"}))
            self.assertEqual(self._request("POST", "/api/portal/wechat/qr", token=token, payload={})[0], 503)
            status, _headers, _raw, body = self._request("GET", "/api/portal/wechat/qr-image", token=token)
            self.assertEqual((status, body["code"]), (503, "wechat_not_configured"))
            self.assertEqual(self._request("GET", "/api/wechat/callback?signature=x&timestamp=1&nonce=x&echostr=e")[0], 503)
            opener = build_opener(HTTPCookieProcessor(CookieJar()))
            self.assertEqual(self._request("POST", "/api/auth/login", payload={"username": _username, "password": PASSWORD}, opener=opener)[0], 200)
            status, _headers, _raw, body = self._request("POST", "/api/chat", payload={"message": "还可以像以前一样聊天吗？"}, opener=opener)
            self.assertEqual(status, 200, body)
            self.assertEqual(body["reply"], "我在这儿，慢慢说。")
            self.assertEqual(body["agentCoreVersion"], "v1.1")
        self.assertEqual(STATE.creates_list(), [])

    def test_qr_callback_binding_chat_memory_and_unbind_retains_history(self):
        username_a, token_a, user_a = self._account("a")
        _username_b, token_b, user_b = self._account("b")
        status, _headers, _raw, body = self._request("GET", "/api/portal/wechat", token=token_a)
        self.assertEqual((status, body["available"], body["mode"], body["bound"], body["qr"]), (200, True, "plain", False, {"status": "none"}))
        first = self._qr(token_a)
        self.assertNotIn("ticket", json.dumps(first))
        creates = STATE.creates_list()
        self.assertEqual(len(creates), 1)
        scene_a = creates[0]["scene"]
        self.assertTrue(scene_a.startswith("d1_"))
        self.assertEqual((creates[0]["ttl"], creates[0]["action"]), (900, "QR_STR_SCENE"))
        same = self._qr(token_a)
        self.assertEqual(same["qr"], first["qr"])
        self.assertEqual(len(STATE.creates_list()), 1)
        status, headers, raw, _body = self._request("GET", "/api/portal/wechat/qr-image", token=token_a)
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "image/png")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(raw, PNG)
        self.assertEqual(STATE.images_list()[-1]["ticket"], "mock-ticket-1")
        self.assertEqual(self._request("GET", "/api/portal/wechat/qr-image")[0], 401)
        images_before = len(STATE.images_list())
        self.assertEqual(self._request("GET", "/api/portal/wechat/qr-image", token=token_b)[0], 404)
        self.assertEqual(len(STATE.images_list()), images_before)
        self.assertEqual(self._request("POST", "/api/portal/wechat/qr", token=token_a, payload={"rotate": "yes"})[0], 400)
        self.assertEqual(self._request("POST", "/api/portal/wechat/register", token=token_a, payload={})[0], 404)
        # 用户 B 生成自己的码；A 的微信不能拿它冒绑 B。
        second = self._qr(token_b)
        scene_b = STATE.creates_list()[-1]["scene"]
        self.assertNotEqual(scene_a, scene_b)
        self.assertNotEqual(first["qr"]["expires_at"], second["qr"]["expires_at"])
        openid_a, openid_b = "oA_" + self.tag, "oB_" + self.tag
        self.event_time += 1
        status, headers, raw, _body = self._callback(text_event(openid_b, "SCAN", scene_b, self.event_time), signature="bad")
        self.assertEqual(status, 403)
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertFalse(self._request("GET", "/api/portal/wechat", token=token_b)[3]["bound"])
        # A 正确扫自己的码后，回调解密/验签成功即快速空应答，worker 完成绑定和欢迎。
        self.event_time += 1
        xml = text_event(openid_a, "subscribe", "qrscene_" + scene_a, self.event_time)
        status, headers, raw, _body = self._callback(xml)
        self.assertEqual((status, raw), (200, b""))
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertTrue(self._wait_for(lambda: self._request("GET", "/api/portal/wechat", token=token_a)[3]["bound"]))
        self._wait_for(lambda: BIND_SUCCESS in STATE.sent_to(openid_a))
        self.assertEqual(self._request("GET", "/api/portal/wechat/qr-image", token=token_a)[0], 404)
        status, _headers, _raw, body = self._request("POST", "/api/portal/wechat/qr", token=token_a, payload={})
        self.assertEqual((status, body["code"]), (409, "wechat_portal_error"))
        self.assertEqual(self._callback(xml)[0], 200)
        time.sleep(0.08)
        self.assertEqual(STATE.sent_to(openid_a).count(BIND_SUCCESS), 1)
        # A 已绑定另一个账号的微信扫 B 的码，得到冲突提示；B 的挑战不作废。
        self.event_time += 1
        self.assertEqual(self._callback(text_event(openid_a, "SCAN", scene_b, self.event_time))[0], 200)
        self._wait_for(lambda: OPENID_BOUND_OTHER in STATE.sent_to(openid_a))
        self.assertFalse(self._request("GET", "/api/portal/wechat", token=token_b)[3]["bound"])
        self.assertEqual(self._request("GET", "/api/portal/wechat", token=token_b)[3]["qr"]["status"], "ready")
        self.event_time += 1
        self.assertEqual(self._callback(text_event(openid_b, "subscribe", "qrscene_" + scene_b, self.event_time))[0], 200)
        self.assertTrue(self._wait_for(lambda: self._request("GET", "/api/portal/wechat", token=token_b)[3]["bound"]))
        self._wait_for(lambda: BIND_SUCCESS in STATE.sent_to(openid_b))
        self.assertEqual(STATE.sent_to(openid_b).count(BIND_SUCCESS), 1)
        # 文字通过 worker 进入原 Dear 模型管线，并复用同一微信会话的上一轮上下文。
        first_text = "今天有点焦虑，想找人说说话。"
        self.msg_id += 1
        before_a = len(STATE.sent_to(openid_a))
        self.assertEqual(self._callback(text_message(openid_a, first_text, self.msg_id))[0], 200)
        self._wait_for(lambda: len(STATE.chats_list()) == 1 and len(STATE.sent_to(openid_a)) > before_a)
        self.assertEqual(STATE.sent_to(openid_a)[-1], "我在这儿，慢慢说。")
        first_chat = STATE.chats_list()[0]["messages"]
        self.assertEqual(first_chat[-1], {"role": "user", "content": first_text})
        self.assertIn("此刻的场景提示", first_chat[0]["content"])
        second_text = "你还记得我刚刚说了什么吗？"
        self.msg_id += 1
        before_a = len(STATE.sent_to(openid_a))
        self.assertEqual(self._callback(text_message(openid_a, second_text, self.msg_id))[0], 200)
        self._wait_for(lambda: len(STATE.chats_list()) == 2 and len(STATE.sent_to(openid_a)) > before_a)
        self.assertEqual(STATE.sent_to(openid_a)[-1], "我在这儿，慢慢说。")
        second_chat = STATE.chats_list()[1]["messages"]
        self.assertEqual([item["content"] for item in second_chat if item["role"] == "user"], [first_text, second_text])
        self.assertTrue(any(item["role"] == "assistant" and item["content"] == "我在这儿，慢慢说。" for item in second_chat))
        # 高风险表达即使模型原回复没有资源，也在发送前加上求助信息，且不重复追加。
        risk_text = "我有点想伤害自己"
        self.msg_id += 1
        before_a = len(STATE.sent_to(openid_a))
        self.assertEqual(self._callback(text_message(openid_a, risk_text, self.msg_id))[0], 200)
        self._wait_for(lambda: len(STATE.chats_list()) == 3 and len(STATE.sent_to(openid_a)) > before_a)
        guarded = STATE.sent_to(openid_a)[-1]
        self.assertIn("我在这儿，慢慢说。", guarded)
        self.assertEqual(guarded.count("12356"), 1)
        self.assertIn("12355", guarded)
        self.assertEqual(STATE.chats_list()[-1]["messages"][-1]["content"], risk_text)
        with DB_LOCK:
            link = DB_CONN.execute("SELECT * FROM wechat_links WHERE user_id=?", (user_a["id"],)).fetchone()
            messages_before = DB_CONN.execute("SELECT id, role, content FROM messages WHERE conversation_id=(SELECT id FROM conversations WHERE user_id=? AND conversation_key=?) ORDER BY id", (user_a["id"], link["conversation_key"])).fetchall()
            events_before = DB_CONN.execute("SELECT id, categories, excerpt FROM risk_events WHERE user_id=?", (user_a["id"],)).fetchall()
        self.assertEqual(link["openid"], openid_a)
        self.assertTrue(link["conversation_key"].startswith("dear-wechat-"))
        self.assertEqual([row["role"] for row in messages_before], ["user", "assistant"] * 3)
        self.assertEqual([row["content"] for row in messages_before if row["role"] == "user"], [first_text, second_text, risk_text])
        self.assertTrue(any("self_harm" in row["categories"] and risk_text in row["excerpt"] for row in events_before))
        # 解绑是撤销当前绑定，不删除服务器对话或风险记录；解绑后原微信再发消息只收到绑定引导。
        status, _headers, _raw, body = self._request("POST", "/api/portal/wechat/unbind", token=token_a, payload={})
        self.assertEqual((status, body), (200, {"ok": True, "bound": False}))
        self.assertFalse(self._request("GET", "/api/portal/wechat", token=token_a)[3]["bound"])
        self.assertTrue(self._request("GET", "/api/portal/wechat", token=token_b)[3]["bound"])
        chats_before = len(STATE.chats_list())
        before_a = len(STATE.sent_to(openid_a))
        self.msg_id += 1
        self.assertEqual(self._callback(text_message(openid_a, "解绑以后还能找到你吗？", self.msg_id))[0], 200)
        self._wait_for(lambda: len(STATE.sent_to(openid_a)) > before_a)
        self.assertIn(UNBOUND, STATE.sent_to(openid_a)[-1])
        time.sleep(0.08)
        self.assertEqual(len(STATE.chats_list()), chats_before)
        self._qr(token_a)
        with DB_LOCK:
            messages_after = DB_CONN.execute("SELECT id FROM messages WHERE conversation_id=(SELECT id FROM conversations WHERE user_id=? AND conversation_key=?)", (user_a["id"], link["conversation_key"])).fetchall()
            events_after = DB_CONN.execute("SELECT id FROM risk_events WHERE user_id=?", (user_a["id"],)).fetchall()
        self.assertEqual([row["id"] for row in messages_after], [row["id"] for row in messages_before])
        self.assertEqual([row["id"] for row in events_after], [row["id"] for row in events_before])
        self.assertEqual(self._request("POST", "/api/portal/auth/logout", token=token_a, payload={})[0], 200)
        with DB_LOCK:
            messages_after_logout = DB_CONN.execute("SELECT id FROM messages WHERE conversation_id=(SELECT id FROM conversations WHERE user_id=? AND conversation_key=?)", (user_a["id"], link["conversation_key"])).fetchall()
        self.assertEqual([row["id"] for row in messages_after_logout], [row["id"] for row in messages_before])


    def test_signed_plain_4001_char_emoji_message_is_acknowledged_then_gently_limited(self):
        openid = "oLongPlain_" + self.tag
        content = "长" * 4000 + "😊"
        self.msg_id += 1
        status, _headers, raw, _body = self._callback(text_message(openid, content, self.msg_id))
        self.assertEqual((status, raw), (200, b""))
        self._wait_for(lambda: TOO_LONG in STATE.sent_to(openid))
        self.assertEqual(STATE.sent_to(openid).count(TOO_LONG), 1)
        self.assertEqual(STATE.chats_list(), [])
        with DB_LOCK:
            row = DB_CONN.execute("SELECT status, error_code, content FROM wechat_inbound WHERE dedupe_key=?", (f"msg:{openid}:{self.msg_id}",)).fetchone()
        self.assertEqual((row["status"], row["error_code"], row["content"]), ("done", "too_long", None))

    def test_signed_safe_mode_4001_char_message_is_acknowledged_then_gently_limited(self):
        openid = "oLongSafe_" + self.tag
        content = "长" * 4000 + "😊"
        aes_key = base64.b64encode(bytes(range(32))).decode("ascii").rstrip("=")
        self.assertEqual(len(aes_key), 43)
        crypto = WeChatCrypto(WECHAT_TOKEN, aes_key, "wx1234567890")
        self.msg_id += 1
        plaintext = text_message(openid, content, self.msg_id).decode("utf-8")
        encrypted = crypto.encrypt(plaintext, random_prefix=bytes(range(15, -1, -1)))
        envelope = (
            "<xml><ToUserName><![CDATA[gh_portal_test]]></ToUserName><Encrypt><![CDATA[" + encrypted + "]]></Encrypt></xml>"
        ).encode("utf-8")
        ts, nonce = "1798538401", "safelongnonce"
        sig = crypto.signature(ts, nonce, encrypted)
        with patch.dict(os.environ, {"WECHAT_ENCRYPT_MODE": "aes", "WECHAT_ENCODING_AES_KEY": aes_key}, clear=False):
            status, _headers, raw, _body = self._request(
                "POST", f"/api/wechat/callback?msg_signature={sig}&timestamp={ts}&nonce={nonce}",
                raw_body=envelope, headers={"Content-Type": "application/xml"},
            )
        self.assertEqual((status, raw), (200, b""))
        self._wait_for(lambda: TOO_LONG in STATE.sent_to(openid))
        self.assertEqual(STATE.sent_to(openid).count(TOO_LONG), 1)
        self.assertEqual(STATE.chats_list(), [])
        with DB_LOCK:
            row = DB_CONN.execute("SELECT status, error_code, content FROM wechat_inbound WHERE dedupe_key=?", (f"msg:{openid}:{self.msg_id}",)).fetchone()
        self.assertEqual((row["status"], row["error_code"], row["content"]), ("done", "too_long", None))


if __name__ == "__main__":
    unittest.main()
