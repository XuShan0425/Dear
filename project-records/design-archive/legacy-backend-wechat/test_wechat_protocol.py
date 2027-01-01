"""微信接入的基础协议、加解密配置与官方 API 客户端单元测试。

覆盖什么：配置校验及秘密不回显、官方安全模式样本/篡改、XML 安全边界、token 缓存刷新、二维码/客服请求格式与网络失败处理。
不负责什么：不连接真实微信，不验证运营主体权限；HTTP 回调和持久化在其余测试文件验证。
"""
import base64
import hashlib
import io
import json
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone

from backend.wechat import config as wechat_config
from backend.wechat import client as wechat_client
from backend.wechat.config import WeChatConfig, load_wechat_config
from backend.wechat.crypto import WeChatCrypto, WeChatCryptoError, compute_signature, parse_aes_key, verify_signature
from backend.wechat.protocol import MAX_TEXT_CHARS, WeChatProtocolError, parse_envelope, parse_inbound_message


AES_KEY = "A" * 43


def sample_config(mode="plain"):
    return WeChatConfig(app_id="wx1234567890", app_secret="unit-secret-not-real", token="unit-token",
                        aes_key=AES_KEY if mode == "aes" else "", mode=mode, api_base_url="https://wechat.invalid")


class WeChatConfigTests(unittest.TestCase):
    def test_empty_is_unavailable_but_old_deployment_can_continue(self):
        cfg = load_wechat_config({})
        self.assertFalse(cfg.ready)
        self.assertEqual(cfg.errors, ("未配置微信接入",))

    def test_valid_safe_mode_and_redacted_repr(self):
        env = {"WECHAT_APP_ID": "wx1234567890", "WECHAT_APP_SECRET": "SENSITIVE-secret", "WECHAT_TOKEN": "SENSITIVE-token",
               "WECHAT_ENCODING_AES_KEY": AES_KEY, "WECHAT_ORIGINAL_ID": "gh_1234567890",
               "WECHAT_API_BASE_URL": "https://wechat.invalid/", "WECHAT_QR_TTL_SECONDS": "900"}
        cfg = load_wechat_config(env)
        self.assertTrue(cfg.ready, cfg.errors)
        self.assertEqual(cfg.mode, "aes")
        self.assertEqual(cfg.qr_ttl_seconds, 900)
        for secret in ("SENSITIVE-secret", "SENSITIVE-token", AES_KEY):
            self.assertNotIn(secret, repr(cfg))
        self.assertNotIn("unit-secret-not-real", repr(client_config := sample_config()))
        self.assertEqual(client_config.mode, "plain")

    def test_official_api_uses_separate_image_host_and_gateway_can_override(self):
        env = {"WECHAT_APP_ID": "wx1234567890", "WECHAT_APP_SECRET": "unit-secret-not-real",
               "WECHAT_TOKEN": "unit-token", "WECHAT_ENCRYPT_MODE": "plain"}
        official = load_wechat_config(env)
        self.assertEqual(official.api_base_url, "https://api.weixin.qq.com")
        self.assertEqual(official.resolved_qr_image_base(), "https://mp.weixin.qq.com")
        gateway = load_wechat_config({**env, "WECHAT_API_BASE_URL": "http://127.0.0.1:9000/"})
        self.assertEqual(gateway.resolved_qr_image_base(), "http://127.0.0.1:9000")
        separate = load_wechat_config({**env, "WECHAT_QR_IMAGE_BASE_URL": "https://images.wechat.invalid/"})
        self.assertEqual(separate.resolved_qr_image_base(), "https://images.wechat.invalid")
        self.assertEqual(separate.api_base_url, "https://api.weixin.qq.com")

    def test_invalid_fields_are_rejected_and_plain_does_not_require_aes_key(self):
        plain = load_wechat_config({"WECHAT_APP_ID": "wx1234567890", "WECHAT_APP_SECRET": "s", "WECHAT_TOKEN": "a-safe-token", "WECHAT_ENCRYPT_MODE": "plain"})
        self.assertTrue(plain.ready, plain.errors)
        for field_name, bad in (("WECHAT_APP_ID", "x"), ("WECHAT_APP_SECRET", "spaces bad"), ("WECHAT_TOKEN", "ab"), ("WECHAT_ENCODING_AES_KEY", "A" * 42), ("WECHAT_QR_TTL_SECONDS", "299"), ("WECHAT_ENCRYPT_MODE", "insecure"), ("WECHAT_API_BASE_URL", "https://u:p@wechat.invalid/?q=1"), ("WECHAT_ORIGINAL_ID", "../bad")):
            env = {"WECHAT_APP_ID": "wx1234567890", "WECHAT_APP_SECRET": "s", "WECHAT_TOKEN": "a-safe-token", "WECHAT_ENCODING_AES_KEY": AES_KEY}
            env[field_name] = bad
            with self.subTest(field=field_name):
                cfg = load_wechat_config(env)
                self.assertFalse(cfg.ready)
                self.assertTrue(cfg.errors)

    def test_invalid_image_base_is_rejected(self):
        cfg = load_wechat_config({"WECHAT_APP_ID": "wx1234567890", "WECHAT_APP_SECRET": "s",
                                  "WECHAT_TOKEN": "a-safe-token", "WECHAT_ENCRYPT_MODE": "plain",
                                  "WECHAT_QR_IMAGE_BASE_URL": "https://u:p@images.wechat.invalid/?q=1"})
        self.assertFalse(cfg.ready)
        self.assertIn("WECHAT_QR_IMAGE_BASE_URL 格式不合法", cfg.errors)


class WeChatCryptoTests(unittest.TestCase):
    def test_signature_order_tamper_and_sha1(self):
        token, ts, nonce = "unit-token", "1714112445", "415670741"
        expected = hashlib.sha1(("1714112445" + "415670741" + "unit-token").encode("utf-8")).hexdigest()
        self.assertEqual(compute_signature(token, ts, nonce), expected)
        sig = compute_signature(token, ts, nonce, "EncryptPart")
        self.assertTrue(verify_signature(token, ts, nonce, sig, "EncryptPart"))
        self.assertFalse(verify_signature(token, ts, nonce, sig, "changed"))
        self.assertFalse(verify_signature(token, ts, nonce, "", "EncryptPart"))
        self.assertFalse(verify_signature(token, ts, nonce, "nothex", "EncryptPart"))

    def test_official_encrypted_vector_and_roundtrip(self):
        crypto = WeChatCrypto("AAAAA", AES_KEY, "wxba5fad812f8e6fb9")
        encrypted = "+qdx1OKCy+5JPCBFWw70tm0fJGb2Jmeia4FCB7kao+/Q5c/ohsOzQHi8khUOb05JCpj0JB4RvQMkUyus8TPxLKJGQqcvZqzDpVzazhZv6JsXUnnR8XGT740XgXZUXQ7vJVnAG+tE8NUd4yFyjPy7GgiaviNrlCTj+l5kdfMuFUPpRSrfMZuMcp3Fn2Pede2IuQrKEYwKSqFIZoNqJ4M8EajAsjLY2km32IIjdf8YL/P50F7mStwntrA2cPDrM1kb6mOcfBgRtWygb3VIYnSeOBrebufAlr7F9mFUPAJGj04="
        expected = {"ToUserName": "gh_97417a04a28d", "FromUserName": "o9AgO5Kd5ggOC-bXrbNODIiE3bGY", "CreateTime": 1714112445, "MsgType": "event", "Event": "debug_demo", "debug_str": "hello world"}
        self.assertEqual(json.loads(crypto.decrypt(encrypted)), expected)
        self.assertEqual(crypto.signature("1714112445", "415670741", encrypted), compute_signature("AAAAA", "1714112445", "415670741", encrypted))
        for text in ("你好 Dear，今天有点累。", "a", "x" * 95, "emoji 🌙 and spaces"):
            with self.subTest(size=len(text)):
                cipher = crypto.encrypt(text, random_prefix=bytes(range(16)))
                self.assertEqual(crypto.decrypt(cipher), text)

    def test_wrong_appid_tamper_and_bad_key_are_rejected(self):
        first = WeChatCrypto("AAAAA", AES_KEY, "wxba5fad812f8e6fb9")
        second = WeChatCrypto("AAAAA", AES_KEY, "wx_other_app")
        with self.assertRaises(WeChatCryptoError):
            first.decrypt(second.encrypt("private"))
        raw = bytearray(base64.b64decode(first.encrypt("private")))
        raw[-1] ^= 1
        with self.assertRaises(WeChatCryptoError):
            first.decrypt(base64.b64encode(bytes(raw)).decode("ascii"))
        for bad in ("A" * 42, "!" * 43, "", None):
            with self.assertRaises(WeChatCryptoError):
                parse_aes_key(bad)
        self.assertEqual(len(parse_aes_key(AES_KEY)), 32)


class WeChatProtocolTests(unittest.TestCase):
    @staticmethod
    def text_xml(content="你好", msg_type="text", extra="<MsgId>1234567890123456789</MsgId>"):
        return f"<xml><ToUserName><![CDATA[gh_123]]></ToUserName><FromUserName>oUser_1</FromUserName><CreateTime>1714112445</CreateTime><MsgType>{msg_type}</MsgType>{extra}<Content><![CDATA[{content}]]></Content></xml>"

    def test_text_parse_and_optional_account_check(self):
        msg = parse_inbound_message(self.text_xml("  慢慢说  "), "gh_123")
        self.assertEqual((msg.kind, msg.msg_type, msg.openid, msg.msg_id, msg.content), ("text", "text", "oUser_1", "1234567890123456789", "  慢慢说  "))
        self.assertEqual(msg.create_time, 1714112445)
        with self.assertRaises(WeChatProtocolError):
            parse_inbound_message(self.text_xml(), "gh_other")

    def test_rejects_xxe_nested_duplicate_and_invalid_fields(self):
        payloads = [self.text_xml().replace("<xml>", "<xml><!DOCTYPE x [<!ENTITY e SYSTEM 'file:///etc/passwd'>]>" ),
                    self.text_xml().replace("<xml>", "<xml><!ENTITY e 'boom'>"),
                    "<root></root>", self.text_xml() + "<xml/>", self.text_xml().replace("<MsgType>text</MsgType>", "<MsgType>text</MsgType><MsgType>text</MsgType>"),
                    self.text_xml(extra="<MsgId><x>1</x></MsgId>"), self.text_xml().replace("oUser_1", "../bad"),
                    self.text_xml().replace("1714112445", "not-time"), self.text_xml().replace("<MsgType>text</MsgType>", "<MsgType>TEXT</MsgType>"),
                    self.text_xml("x" * (MAX_TEXT_CHARS + 1))]
        for raw in payloads:
            with self.subTest(prefix=raw[:40]):
                with self.assertRaises(WeChatProtocolError):
                    parse_inbound_message(raw)
        for raw in ("", "x", b"<xml>" + b" " * (64 * 1024 + 1)):
            with self.assertRaises(WeChatProtocolError):
                parse_envelope(raw if isinstance(raw, bytes) else raw.encode())

    def test_media_is_classified_without_retaining_media_id(self):
        msg = parse_inbound_message(self.text_xml("", msg_type="image", extra="<MsgId>42</MsgId><MediaId>SENSITIVE_MEDIA</MediaId><PicUrl>https://example/x.jpg</PicUrl>"))
        self.assertEqual(msg.kind, "unsupported")
        self.assertNotIn("SENSITIVE_MEDIA", repr(msg))
        self.assertEqual(msg.content, "")
        self.assertEqual(parse_envelope(b"<xml><Encrypt>abc==</Encrypt><Other>x</Other></xml>")["Encrypt"], "abc==")
        with self.assertRaises(WeChatProtocolError):
            parse_envelope(b"<xml><Other>x</Other></xml>")
        with self.assertRaises(WeChatProtocolError):
            parse_envelope("<xml><Encrypt>abc==</Encrypt></xml>")


class _Response:
    def __init__(self, body, content_type="application/json", status=200):
        self.body, self.headers, self.status = body, {"Content-Type": content_type}, status
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, limit=-1):
        return self.body[:limit]


class _FakeOpener:
    def __init__(self, responses):
        self.responses, self.requests = list(responses), []
    def open(self, request, timeout=None):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class WeChatAPIClientTests(unittest.TestCase):
    def setUp(self):
        with wechat_client._TOKEN_LOCK:
            wechat_client._TOKEN_CACHE.clear()
        self.api_url = "https://wechat.invalid/cgi-bin/token?"

    @staticmethod
    def _json(payload):
        return _Response(json.dumps(payload).encode("utf-8"))

    def test_token_cached_qr_payload_and_image_mime(self):
        now = [100.0]
        opener = _FakeOpener([self._json({"access_token": "tok-1", "expires_in": 7200}), self._json({"ticket": "T+/1=", "expire_seconds": 600, "url": "http://weixin.qq.com/q/x"}), _Response(b"fake-jpg", "image/jpg")])
        api = wechat_client.WeChatAPIClient(sample_config(), opener=opener, clock=lambda: now[0])
        self.assertEqual(api.get_access_token(), "tok-1")
        self.assertEqual(api.get_access_token(), "tok-1")
        self.assertEqual(len(opener.requests), 1)
        self.assertIn("secret=unit-secret-not-real", opener.requests[0].full_url)
        result = api.create_bind_qr("d1_scene_01", 900)
        self.assertEqual(result, {"ticket": "T+/1=", "expire_seconds": 600, "url": "http://weixin.qq.com/q/x"})
        self.assertEqual(len(opener.requests), 2)
        posted = opener.requests[1]
        self.assertTrue(posted.full_url.endswith("/cgi-bin/qrcode/create?access_token=tok-1"))
        self.assertEqual(json.loads(posted.data), {"expire_seconds": 900, "action_name": "QR_STR_SCENE", "action_info": {"scene": {"scene_str": "d1_scene_01"}}})
        self.assertEqual(api.fetch_qr_image("T+/1="), (b"fake-jpg", "image/jpeg"))
        self.assertIn("ticket=T%2B%2F1%3D", opener.requests[2].full_url)
        with self.assertRaises(ValueError):
            api.send_text("../bad", "text")
        with self.assertRaises(ValueError):
            api.send_text("oUser_1", "   ")

    def test_official_qr_image_request_goes_to_mp_host_not_api_host(self):
        cfg = WeChatConfig(app_id="wx1234567890", app_secret="unit-secret-not-real",
                           token="unit-token", mode="plain")
        opener = _FakeOpener([_Response(b"fake-png", "image/png")])
        api = wechat_client.WeChatAPIClient(cfg, opener=opener)
        self.assertEqual(api.fetch_qr_image("T+/1="), (b"fake-png", "image/png"))
        self.assertEqual(opener.requests[0].full_url,
                         "https://mp.weixin.qq.com/cgi-bin/showqrcode?ticket=T%2B%2F1%3D")

    def test_expired_token_is_refreshed_once_and_network_send_not_retried(self):
        opener = _FakeOpener([self._json({"access_token": "old", "expires_in": 7200}), self._json({"errcode": 40001, "errmsg": "invalid credential"}), self._json({"access_token": "new", "expires_in": 7200}), self._json({"errcode": 0}), self._json({"errcode": -1, "errmsg": "busy"})])
        api = wechat_client.WeChatAPIClient(sample_config(), opener=opener)
        self.assertIsNone(api.send_text("oUser_1", "慢慢说，我在。"))
        body = json.loads(opener.requests[3].data)
        self.assertEqual(body, {"touser": "oUser_1", "msgtype": "text", "text": {"content": "慢慢说，我在。"}})
        self.assertIn("access_token=new", opener.requests[3].full_url)
        self.assertEqual(api.get_access_token(), "new")
        with self.assertRaises(wechat_client.WeChatAPIError) as ctx:
            api.send_text("oUser_1", "again")
        self.assertEqual(ctx.exception.code, "-1")
        self.assertTrue(ctx.exception.retryable)
        self.assertNotIn("unit-secret", str(ctx.exception))
        self.assertEqual(len(opener.requests), 5)

    def test_network_error_does_not_retry_or_leak_token(self):
        opener = _FakeOpener([self._json({"access_token": "sensitive-access-token", "expires_in": 7200}), urllib.error.URLError("connection reset")])
        api = wechat_client.WeChatAPIClient(sample_config(), opener=opener)
        with self.assertRaises(wechat_client.WeChatAPIError) as ctx:
            api.send_text("oUser_1", "hello")
        self.assertEqual(ctx.exception.code, "network")
        self.assertTrue(ctx.exception.retryable)
        self.assertEqual(len(opener.requests), 2)
        self.assertNotIn("sensitive-access-token", str(ctx.exception))
        bad_image = _FakeOpener([_Response(b"<html>oops</html>", "text/html")])
        with self.assertRaises(wechat_client.WeChatAPIError):
            wechat_client.WeChatAPIClient(sample_config(), opener=bad_image).fetch_qr_image("ticket")


if __name__ == "__main__":
    unittest.main()
