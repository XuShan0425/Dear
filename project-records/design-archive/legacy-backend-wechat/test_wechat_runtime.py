"""微信绑定/收发队列与网页二维码服务测试（使用临时 SQLite 和模拟微信）。

覆盖什么：一次性挑战、账号一对一约束、重放/过期/冲突、AES/明文回调、未绑定与媒体提示、聊天复用、风险兜底、重试/分段/清理、worker 生命周期，以及解绑/重绑时入站与出站任务的归属隔离。
不负责什么：不访问真实腾讯接口，不验证公众号权限；浏览器交互和官网文件由 HTTP 集成与前端检查验证。
"""
from datetime import datetime, timedelta, timezone
import threading
import time
import unittest
from unittest.mock import patch
import uuid

from backend.db import DB_CONN, DB_LOCK, init_db
from backend.wechat.client import WeChatAPIError
from backend.wechat.config import WeChatConfig
from backend.wechat.crypto import compute_signature
from backend.wechat import runtime, store
from backend.wechat.runtime import (
    ALREADY_BOUND, BIND_SUCCESS, EMPTY_TEXT, INVALID_QR, MODEL_FAILURE, OPENID_BOUND_OTHER, OVERFLOW_NOTE,
    RETURN_BOUND, TOO_LONG, UNBOUND, UNSUPPORTED, USER_BOUND_OTHER,
    MAX_OUTBOX_ATTEMPTS, PortalError, WeChatRuntime, WeChatService, WeChatSignatureError, split_outbound_text,
)


TABLES = ("wechat_outbox", "wechat_inbound", "wechat_qr_challenges", "wechat_links")


class FakeClock:
    def __init__(self):
        self.now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    def __call__(self):
        return self.now
    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


class FakeClient:
    def __init__(self):
        self.scenes, self.sent, self.errors = [], [], []
        self.images = []
    def create_bind_qr(self, scene, ttl):
        self.scenes.append((scene, ttl))
        return {"ticket": f"ticket-{len(self.scenes)}+/=", "expire_seconds": ttl, "url": "https://example.invalid/qr"}
    def fetch_qr_image(self, ticket):
        if self.errors and isinstance(self.errors[0], Exception) and self.errors[0].code == "qr_image":
            self.errors.pop(0)
            raise WeChatAPIError("network", retryable=True)
        self.images.append(ticket)
        return b"fake-qr-image", "image/png"
    def send_text(self, openid, content):
        if self.errors:
            error = self.errors.pop(0)
            if isinstance(error, Exception):
                raise error
        self.sent.append((openid, content))


def config(mode="plain"):
    return WeChatConfig(app_id="wx1234567890", app_secret="unit-secret", token="unit-token",
                        aes_key=("A" * 43 if mode == "aes" else ""), mode=mode, original_id="gh_test",
                        api_base_url="https://wechat.invalid", qr_ttl_seconds=900)


def create_user(label):
    with DB_LOCK:
        cur = DB_CONN.execute("INSERT INTO users(username,password_hash,created_at) VALUES (?,?,?)",
                              (label + "_" + uuid.uuid4().hex[:12], "unused-test-hash", "2026-12-29T00:00:00+00:00"))
        DB_CONN.commit()
    return int(cur.lastrowid)


def text_xml(openid, content, msg_id):
    return (f"<xml><ToUserName><![CDATA[gh_test]]></ToUserName><FromUserName><![CDATA[{openid}]]></FromUserName>"
            f"<CreateTime>1798538400</CreateTime><MsgType><![CDATA[text]]></MsgType>"
            f"<Content><![CDATA[{content}]]></Content><MsgId>{msg_id}</MsgId></xml>")


def event_xml(openid, event, key, create_time=1798538400):
    return (f"<xml><ToUserName><![CDATA[gh_test]]></ToUserName><FromUserName><![CDATA[{openid}]]></FromUserName>"
            f"<CreateTime>{create_time}</CreateTime><MsgType><![CDATA[event]]></MsgType>"
            f"<Event><![CDATA[{event}]]></Event><EventKey><![CDATA[{key}]]></EventKey></xml>")


def plain_params(raw, ts="1714112445", nonce="415670741"):
    return {"signature": compute_signature("unit-token", ts, nonce), "timestamp": ts, "nonce": nonce}, raw.encode("utf-8")


class WeChatTestBase(unittest.TestCase):
    def setUp(self):
        init_db()
        with DB_LOCK:
            for table in TABLES:
                DB_CONN.execute(f"DELETE FROM {table}")
            DB_CONN.commit()
        self.clock = FakeClock()
        self.client = FakeClient()
        self.chat_calls = []
        self.chat_result = ({"reply": "我在，慢慢说。"}, None, 200)
        self.config = config()
        self.service = WeChatService(self.config, client=self.client, chat_fn=self._chat, now_fn=self.clock)
        self.msg_counter = 1000

    def _chat(self, **kwargs):
        self.chat_calls.append(kwargs)
        if isinstance(self.chat_result, Exception):
            raise self.chat_result
        return self.chat_result

    def bind(self, user_id, openid):
        self.service.issue_qr(user_id)
        scene = self.client.scenes[-1][0]
        params, raw = plain_params(event_xml(openid, "subscribe", "qrscene_" + scene))
        self.assertEqual(self.service.handle_callback(params, raw), (200, ""))
        link = store.link_for_user(user_id)
        self.assertIsNotNone(link)
        self.assertEqual(link["openid"], openid)
        return link, scene

    def send_text(self, openid, content):
        self.msg_counter += 1
        params, raw = plain_params(text_xml(openid, content, self.msg_counter))
        self.assertEqual(self.service.handle_callback(params, raw), (200, ""))
        return self.msg_counter


class WeChatBindingTests(WeChatTestBase):
    def test_qr_is_hashed_reused_rotated_and_image_requires_live_challenge(self):
        user = create_user("qr")
        snap = self.service.issue_qr(user)
        self.assertTrue(snap["available"])
        self.assertEqual(snap["qr"]["status"], "ready")
        self.assertNotIn("ticket", str(snap))
        scene, ttl = self.client.scenes[0]
        self.assertTrue(scene.startswith("d1_"))
        self.assertLessEqual(len(scene), 64)
        self.assertEqual(ttl, 900)
        with DB_LOCK:
            row = DB_CONN.execute("SELECT * FROM wechat_qr_challenges WHERE user_id=?", (user,)).fetchone()
            raw = " ".join(str(value) for value in tuple(row))
        self.assertNotIn(scene, raw)
        self.assertEqual(row["scene_hash"], store.hash_scene(scene))
        self.assertEqual(self.service.issue_qr(user)["qr"]["status"], "ready")
        self.assertEqual(len(self.client.scenes), 1)
        self.assertEqual(self.service.portal_qr_image(user), (b"fake-qr-image", "image/png"))
        self.service.issue_qr(user, rotate=True)
        self.assertEqual(len(self.client.scenes), 2)
        self.client.errors.append(WeChatAPIError("qr_image", retryable=True))
        with self.assertRaises(PortalError) as ctx:
            self.service.portal_qr_image(user)
        self.assertEqual(ctx.exception.status, 502)
        self.assertNotIn("ticket", ctx.exception.message)
        # 旧码已被轮换撤销，新码仍可绑定。
        params, body = plain_params(event_xml("oScan", "SCAN", scene))
        self.service.handle_callback(params, body)
        self.assertIsNone(store.link_for_user(user))
        self.service.drain()
        self.assertIn(("oScan", INVALID_QR), self.client.sent)
        self.clock.advance(seconds=901)
        self.assertEqual(self.service.portal_snapshot(user)["qr"], {"status": "none"})
        with self.assertRaises(PortalError) as ctx:
            self.service.portal_qr_image(user)
        self.assertEqual(ctx.exception.status, 404)

    def test_bind_once_and_duplicate_retry_does_not_duplicate_notice_or_link(self):
        user = create_user("once")
        link, scene = self.bind(user, "oUser_A")
        self.assertTrue(link["conversation_key"].startswith("dear-wechat-"))
        self.assertTrue(self.service.portal_snapshot(user)["bound"])
        self.service.drain()
        before_outbox = len(self.client.sent)
        raw_event = event_xml("oUser_A", "subscribe", "qrscene_" + scene)
        for _ in range(2):
            params, body = plain_params(raw_event)
            self.assertEqual(self.service.handle_callback(params, body), (200, ""))
        self.service.drain()
        self.assertEqual([item for item in self.client.sent[before_outbox:] if item[1] == BIND_SUCCESS], [])
        self.assertEqual(sum(1 for item in self.client.sent if item[1] == BIND_SUCCESS), 1)
        self.assertEqual(store.link_for_user(user)["conversation_key"], link["conversation_key"])
        with self.assertRaises(PortalError) as ctx:
            self.service.issue_qr(user)
        self.assertEqual(ctx.exception.status, 409)

    def test_one_wechat_one_account_conflicts_keep_rights_and_unbind_revokes(self):
        user_a, user_b = create_user("a"), create_user("b")
        first_link, first_scene = self.bind(user_a, "oShared")
        self.service.issue_qr(user_b)
        scene_b = self.client.scenes[-1][0]
        params, body = plain_params(event_xml("oShared", "SCAN", scene_b))
        self.service.handle_callback(params, body)
        self.assertIsNone(store.link_for_user(user_b))
        # 已绑定的微信扫了别人的码，不应连带作废对方原本有效的二维码。
        self.assertIsNotNone(store.challenge_for_user(user_b, self.clock()))
        self.service.drain()
        self.assertIn(("oShared", OPENID_BOUND_OTHER), self.client.sent)
        # 同一个账号只允许一个活跃挑战：直接写入另一哈希模拟陈旧挑战时，已绑定用户也不会被换绑。
        store.save_challenge(user_a, store.hash_scene("d1_stale"), "stale", self.clock.now + timedelta(minutes=5), self.clock.now)
        result = store.bind_from_event("evt:stale-test", "oThird", "d1_stale", self.clock.now)
        self.assertEqual(result["result"], "user_bound_other")
        self.assertEqual(store.link_for_user(user_a)["openid"], "oShared")
        self.assertIsNone(store.challenge_for_user(user_a, self.clock()))
        self.assertTrue(store.unbind_user(user_a))
        self.assertFalse(self.service.unbind(user_a)["bound"])
        self.assertIsNone(store.link_for_user(user_a))
        self.assertFalse(self.service.portal_snapshot(user_a)["bound"])
        # 解绑撤销的是自己的旧码，不撤销另一个账号的待用码；旧码不能换绑，同一微信可重新绑定回原账号。
        self.assertIsNotNone(store.challenge_for_user(user_b, self.clock()))
        params, body = plain_params(event_xml("oThird", "SCAN", first_scene, create_time=1798538999))
        self.service.handle_callback(params, body)
        self.assertIsNone(store.link_for_user(user_a))
        new_link, _ = self.bind(user_a, "oShared")
        self.assertNotEqual(new_link["conversation_key"], first_link["conversation_key"])

    def test_plain_subscribe_respects_existing_binding_and_aes_roundtrip(self):
        user = create_user("aes")
        aes_config = config("aes")
        service = WeChatService(aes_config, client=self.client, chat_fn=self._chat, now_fn=self.clock)
        self.service = service
        service.issue_qr(user)
        scene = self.client.scenes[-1][0]
        store.bind_from_event("evt:aes-initial", "oAesUser", scene, self.clock())
        link = store.link_for_user(user)
        self.assertIsNotNone(link)
        # 已是关注用户扫带参码时官方发 SCAN（不带 qrscene_ 前缀）。
        self.service.unbind(user)
        self.service.issue_qr(user)
        fresh_scene = self.client.scenes[-1][0]
        inner = event_xml("oAesUser", "SCAN", fresh_scene).encode("utf-8")
        cipher = service.crypto.encrypt(inner.decode("utf-8"), random_prefix=b"0123456789abcdef")
        envelope = f"<xml><ToUserName><![CDATA[gh_test]]></ToUserName><Encrypt><![CDATA[{cipher}]]></Encrypt></xml>".encode("utf-8")
        ts, nonce = "1714112445", "415670741"
        params = {"timestamp": ts, "nonce": nonce, "msg_signature": compute_signature("unit-token", ts, nonce, cipher)}
        self.assertEqual(service.handle_callback(params, envelope), (200, ""))
        rebound = store.link_for_user(user)
        self.assertEqual(rebound["openid"], "oAesUser")
        self.assertNotEqual(rebound["conversation_key"], link["conversation_key"])
        # 明文签名不能代替安全模式的四段 msg_signature；篡改密文不会入库。
        bad = dict(params, msg_signature=compute_signature("unit-token", ts, nonce))
        with self.assertRaises(WeChatSignatureError):
            service.handle_callback(bad, envelope)
        with self.assertRaises(WeChatSignatureError):
            service.handle_callback(params, envelope.replace(cipher[10:12].encode(), (b"AA" if cipher[10:12] != "AA" else b"BB")))
        # 普通重新关注不解除绑定，发固定回访招呼；无自定义场景值不会误绑。
        raw = event_xml("oAesUser", "subscribe", "", create_time=1798539999)
        params, envelope = self._aes_callback(service, raw)
        self.assertEqual(service.handle_callback(params, envelope), (200, ""))
        service.drain()
        self.assertIn(("oAesUser", RETURN_BOUND), self.client.sent)

    @staticmethod
    def _aes_callback(service, xml):
        ts, nonce = "1714112445", "415670741"
        cipher = service.crypto.encrypt(xml, random_prefix=b"fedcba9876543210")
        envelope = f"<xml><Encrypt><![CDATA[{cipher}]]></Encrypt></xml>".encode("utf-8")
        return {"timestamp": ts, "nonce": nonce, "msg_signature": compute_signature("unit-token", ts, nonce, cipher)}, envelope


class WeChatOwnershipTests(WeChatTestBase):
    """回归：微信 OpenID 可被另一账号重新绑定，但旧账号的在途任务不能随之换主人。"""

    def test_pending_private_text_and_notice_are_revoked_before_rebind(self):
        user_a, user_b = create_user("ownerA"), create_user("ownerB")
        openid = "oSharedPending"
        link_a, _scene = self.bind(user_a, openid)
        self.send_text(openid, "A_PRIVATE_PENDING_TEXT")
        with DB_LOCK:
            pending = DB_CONN.execute(
                "SELECT id, status, target_user_id, binding_token, content FROM wechat_inbound WHERE kind='text'"
            ).fetchone()
            notice = DB_CONN.execute("SELECT status, target_user_id, binding_token, content FROM wechat_outbox").fetchall()
        self.assertEqual((pending["status"], pending["target_user_id"], pending["binding_token"]), ("pending", user_a, link_a["conversation_key"]))
        self.assertTrue(pending["content"])
        self.assertEqual([(row["status"], row["target_user_id"], row["binding_token"]) for row in notice], [("pending", user_a, link_a["conversation_key"])])
        self.assertTrue(notice[0]["content"])

        self.service.unbind(user_a)
        with DB_LOCK:
            revoked_in = DB_CONN.execute("SELECT status, error_code, content FROM wechat_inbound WHERE id=?", (pending["id"],)).fetchone()
            revoked_out = DB_CONN.execute("SELECT status, last_error, content FROM wechat_outbox").fetchall()
        self.assertEqual((revoked_in["status"], revoked_in["error_code"], revoked_in["content"]), ("failed", "unbound", None))
        self.assertEqual([(row["status"], row["last_error"], row["content"]) for row in revoked_out], [("failed", "unbound", None)])

        link_b, _scene = self.bind(user_b, openid)
        self.assertEqual(link_b["user_id"], user_b)
        self.assertNotEqual(link_b["conversation_key"], link_a["conversation_key"])
        # 旧入站已被解绑终止，只剩新账号自己的一条欢迎提示。
        self.assertEqual(self.service.drain(), 1)
        self.assertEqual(self.chat_calls, [])
        # 只有新账号的绑定成功提示；旧账号的欢迎和尚未处理的私有文字都不能发出去。
        self.assertEqual(self.client.sent, [(openid, BIND_SUCCESS)])
        with DB_LOCK:
            old_row = DB_CONN.execute("SELECT status, error_code, content FROM wechat_inbound WHERE id=?", (pending["id"],)).fetchone()
            outbox = DB_CONN.execute("SELECT status, target_user_id, binding_token, content FROM wechat_outbox ORDER BY id").fetchall()
            b_conversations = DB_CONN.execute("SELECT COUNT(*) AS n FROM conversations WHERE user_id=?", (user_b,)).fetchone()["n"]
            b_risks = DB_CONN.execute("SELECT COUNT(*) AS n FROM risk_events WHERE user_id=?", (user_b,)).fetchone()["n"]
        self.assertEqual((old_row["status"], old_row["error_code"], old_row["content"]), ("failed", "unbound", None))
        self.assertEqual([(row["status"], row["target_user_id"], row["binding_token"], row["content"]) for row in outbox], [
            ("failed", user_a, link_a["conversation_key"], None),
            ("sent", user_b, link_b["conversation_key"], None),
        ])
        self.assertEqual((b_conversations, b_risks), (0, 0))

    def _answer_and_takeover(self, user_a, user_b, openid, *, fail):
        self.bind(user_a, openid)
        def chat_fn(**kwargs):
            self.chat_calls.append(kwargs)
            # 最危险的窗口：A 的正文已经在模型侧；此时 A 解绑，同一微信改绑 B，请求才返回或失败。
            self.service.unbind(user_a)
            self.bind(user_b, openid)
            if fail:
                raise RuntimeError("A_PRIVATE_MODEL_FAILURE")
            return {"reply": "A_PRIVATE_LATE_REPLY"}, None, 200

        self.service.chat_fn = chat_fn
        link_a = store.link_for_user(user_a)
        self.send_text(openid, "A_PRIVATE_IN_MODEL_TEXT")
        # 一步结束旧入站（不产生回复），一步发出新账号的欢迎提示。
        self.assertEqual(self.service.drain(), 2)
        self.assertEqual(len(self.chat_calls), 1)
        self.assertEqual((self.chat_calls[0]["user_id"], self.chat_calls[0]["conversation_key"], self.chat_calls[0]["message"]), (user_a, link_a["conversation_key"], "A_PRIVATE_IN_MODEL_TEXT"))
        # 没有原绑定的回复/兜底进入新发件箱，只有 B 自己的绑定成功提示。
        self.assertEqual(self.client.sent, [(openid, BIND_SUCCESS)])
        self.assertTrue(all("A_PRIVATE" not in text for _to, text in self.client.sent))
        with DB_LOCK:
            old = DB_CONN.execute("SELECT status, error_code, content FROM wechat_inbound WHERE kind='text'").fetchone()
            replies = DB_CONN.execute("SELECT COUNT(*) AS n FROM wechat_outbox WHERE dedupe_key LIKE 'reply:%'").fetchone()["n"]
            b_chats = DB_CONN.execute("SELECT COUNT(*) AS n FROM conversations WHERE user_id=?", (user_b,)).fetchone()["n"]
            b_messages = DB_CONN.execute("SELECT COUNT(*) AS n FROM messages WHERE conversation_id IN (SELECT id FROM conversations WHERE user_id=?)", (user_b,)).fetchone()["n"]
            b_risks = DB_CONN.execute("SELECT COUNT(*) AS n FROM risk_events WHERE user_id=?", (user_b,)).fetchone()["n"]
            owners = DB_CONN.execute("SELECT user_id, conversation_key FROM wechat_links WHERE openid=?", (openid,)).fetchall()
        self.assertEqual((old["status"], old["error_code"], old["content"]), ("failed", "unbound", None))
        self.assertEqual((replies, b_chats, b_messages, b_risks), (0, 0, 0, 0))
        self.assertEqual([(row["user_id"], row["conversation_key"]) for row in owners], [(user_b, store.link_for_user(user_b)["conversation_key"])])

    def test_late_model_reply_is_not_delivered_after_takeover(self):
        self._answer_and_takeover(create_user("lateOkA"), create_user("lateOkB"), "oSharedLateOk", fail=False)

    def test_late_model_failure_is_not_delivered_after_takeover(self):
        self._answer_and_takeover(create_user("lateFailA"), create_user("lateFailB"), "oSharedLateFail", fail=True)

    def test_outbox_rechecks_fixed_owner_after_claim_and_unbind(self):
        user_a, user_b = create_user("claimA"), create_user("claimB")
        openid = "oSharedClaim"
        self.bind(user_a, openid)
        self.service.drain()
        self.client.sent.clear()
        store.enqueue_outbox_current([{"dedupe_key": "claim:A_REPLY", "openid": openid, "content": "A_PRIVATE_CLAIMED_REPLY"}], self.clock())
        real_claim = store.claim_outbox

        def claim_then_takeover(now):
            job = real_claim(now)
            self.assertIsNotNone(job)
            self.assertEqual(job["target_user_id"], user_a)
            self.service.unbind(user_a)
            self.bind(user_b, openid)
            return job

        with patch.object(store, "claim_outbox", side_effect=claim_then_takeover):
            self.assertTrue(self.service.process_next_outbox())
        self.assertEqual(self.client.sent, [])
        with DB_LOCK:
            row = DB_CONN.execute("SELECT status, last_error, content FROM wechat_outbox WHERE dedupe_key='claim:A_REPLY'").fetchone()
        self.assertEqual((row["status"], row["last_error"], row["content"]), ("failed", "unbound", None))
        self.service.drain()
        self.assertEqual(self.client.sent, [(openid, BIND_SUCCESS)])

    def test_legacy_schema_queue_is_quarantined_before_worker_or_unbind(self):
        """旧库没有归属列：升级必须终止旧待办并清正文，不能把 NULL/NULL 当成新未绑定任务。"""
        user = create_user("legacyQueue")
        openid = "oLegacyPrivate"
        stamp = self.clock().isoformat()
        # 按升级前结构临时重建队列表，并移除迁移标记以模拟真正尚未升级的数据库。
        with DB_LOCK:
            DB_CONN.execute("DELETE FROM schema_migrations WHERE name='wechat_queue_ownership_v1'")
            DB_CONN.execute("DROP TABLE wechat_outbox")
            DB_CONN.execute("DROP TABLE wechat_inbound")
            DB_CONN.execute(
                "CREATE TABLE wechat_inbound (id INTEGER PRIMARY KEY AUTOINCREMENT, dedupe_key TEXT NOT NULL UNIQUE, "
                "kind TEXT NOT NULL CHECK(kind IN ('text', 'event', 'unsupported')), openid TEXT NOT NULL, content TEXT, "
                "status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'processing', 'done', 'failed', 'ignored')), "
                "error_code TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, processed_at TEXT)"
            )
            DB_CONN.execute(
                "CREATE TABLE wechat_outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, dedupe_key TEXT NOT NULL UNIQUE, "
                "openid TEXT NOT NULL, content TEXT, status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'sending', 'sent', 'failed')), "
                "attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at TEXT NOT NULL, last_error TEXT NOT NULL DEFAULT '', "
                "created_at TEXT NOT NULL, sent_at TEXT)"
            )
            DB_CONN.execute(
                "INSERT INTO wechat_links(user_id, openid, conversation_key, bound_at) VALUES (?, ?, ?, ?)",
                (user, openid, "dear-wechat-legacy-binding", stamp),
            )
            for key, kind, status, content, processed_at in (
                ("legacy_in_pending", "text", "pending", "LEGACY_PENDING_INBOUND", None),
                ("legacy_in_processing", "text", "processing", "LEGACY_PROCESSING_INBOUND", None),
                ("legacy_in_done", "event", "done", None, stamp),
            ):
                DB_CONN.execute(
                    "INSERT INTO wechat_inbound(dedupe_key, kind, openid, content, status, created_at, processed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (key, kind, openid, content, status, stamp, processed_at),
                )
            for key, status, content, sent_at in (
                ("legacy_out_pending", "pending", "LEGACY_PENDING_OUTBOX", None),
                ("legacy_out_sending", "sending", "LEGACY_SENDING_OUTBOX", None),
                ("legacy_out_sent", "sent", None, stamp),
            ):
                DB_CONN.execute(
                    "INSERT INTO wechat_outbox(dedupe_key, openid, content, status, next_attempt_at, created_at, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (key, openid, content, status, stamp, stamp, sent_at),
                )
            DB_CONN.commit()

        # 升级前 worker 不能在迁移提交前领取旧行；init_db 完成隔离后才允许服务继续处理。
        init_db()
        with DB_LOCK:
            columns_in = {row["name"] for row in DB_CONN.execute("PRAGMA table_info(wechat_inbound)")}
            columns_out = {row["name"] for row in DB_CONN.execute("PRAGMA table_info(wechat_outbox)")}
            inbound_rows = DB_CONN.execute(
                "SELECT dedupe_key, status, error_code, content, processed_at FROM wechat_inbound ORDER BY id"
            ).fetchall()
            outbox_rows = DB_CONN.execute(
                "SELECT dedupe_key, status, last_error, content FROM wechat_outbox ORDER BY id"
            ).fetchall()
        self.assertTrue({"target_user_id", "binding_token"}.issubset(columns_in))
        self.assertTrue({"target_user_id", "binding_token"}.issubset(columns_out))
        self.assertEqual([(row["dedupe_key"], row["status"], row["error_code"], row["content"]) for row in inbound_rows], [
            ("legacy_in_pending", "failed", "legacy_unowned", None),
            ("legacy_in_processing", "failed", "legacy_unowned", None),
            ("legacy_in_done", "done", "", None),
        ])
        self.assertTrue(all(row["processed_at"] for row in inbound_rows if row["status"] == "failed"))
        self.assertEqual([(row["dedupe_key"], row["status"], row["last_error"], row["content"]) for row in outbox_rows], [
            ("legacy_out_pending", "failed", "legacy_unowned", None),
            ("legacy_out_sending", "failed", "legacy_unowned", None),
            ("legacy_out_sent", "sent", "", None),
        ])
        self.assertIsNone(store.claim_inbound())
        self.assertIsNone(store.claim_outbox(self.clock()))
        with DB_LOCK:
            applied = DB_CONN.execute("SELECT applied_at FROM schema_migrations WHERE name='wechat_queue_ownership_v1'").fetchone()
        self.assertIsNotNone(applied)
        self.assertEqual(applied["applied_at"], inbound_rows[0]["processed_at"])

        # 复现复验场景：旧库里有原绑定待发正文，升级后解绑；任何 worker 路径都不能发送旧正文。
        self.assertTrue(self.service.unbind(user))
        self.assertFalse(self.service.process_next_inbound())
        self.assertFalse(self.service.process_next_outbox())
        self.assertEqual(self.service.drain(), 0)
        self.assertEqual(self.chat_calls, [])
        self.assertEqual(self.client.sent, [])

        # 再次初始化不能误伤新版本真正“未绑定”的任务；固定提示仍应只发一次。
        self.send_text(openid, "NEW_UNBOUND_AFTER_MIGRATION")
        with DB_LOCK:
            fresh = DB_CONN.execute("SELECT status, target_user_id, binding_token FROM wechat_inbound WHERE dedupe_key LIKE 'msg:%' ORDER BY id DESC").fetchone()
        self.assertEqual((fresh["status"], fresh["target_user_id"], fresh["binding_token"]), ("pending", None, None))
        init_db()
        with DB_LOCK:
            still_pending = DB_CONN.execute("SELECT status, content FROM wechat_inbound WHERE dedupe_key LIKE 'msg:%' ORDER BY id DESC").fetchone()
        self.assertEqual((still_pending["status"], still_pending["content"]), ("pending", "NEW_UNBOUND_AFTER_MIGRATION"))
        # drain 计的是处理步数：一条入站生成固定提示，再把该出站消息发出，共两步。
        self.assertEqual(self.service.drain(), 2)
        self.assertEqual(self.chat_calls, [])
        self.assertEqual(self.client.sent, [(openid, UNBOUND)])
        self.assertTrue(all("LEGACY_" not in text for _to, text in self.client.sent))


    def test_intermediate_owner_columns_without_marker_are_still_quarantined(self):
        """只补列、未隔离、未记版本的旧构建升级时，遗留 NULL/NULL 活动任务仍必须清正文。"""
        user = create_user("halfMigrated")
        openid = "oHalfMigrated"
        stamp = self.clock().isoformat()
        with DB_LOCK:
            DB_CONN.execute("DELETE FROM schema_migrations WHERE name='wechat_queue_ownership_v1'")
            DB_CONN.execute("DROP TABLE wechat_outbox")
            DB_CONN.execute("DROP TABLE wechat_inbound")
            DB_CONN.execute(
                "CREATE TABLE wechat_inbound (id INTEGER PRIMARY KEY AUTOINCREMENT, dedupe_key TEXT NOT NULL UNIQUE, "
                "kind TEXT NOT NULL CHECK(kind IN ('text', 'event', 'unsupported')), openid TEXT NOT NULL, "
                "target_user_id INTEGER, binding_token TEXT, content TEXT, "
                "status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'processing', 'done', 'failed', 'ignored')), "
                "error_code TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, processed_at TEXT)"
            )
            DB_CONN.execute(
                "CREATE TABLE wechat_outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, dedupe_key TEXT NOT NULL UNIQUE, "
                "openid TEXT NOT NULL, target_user_id INTEGER, binding_token TEXT, content TEXT, "
                "status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'sending', 'sent', 'failed')), "
                "attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at TEXT NOT NULL, last_error TEXT NOT NULL DEFAULT '', "
                "created_at TEXT NOT NULL, sent_at TEXT)"
            )
            DB_CONN.execute(
                "INSERT INTO wechat_links(user_id, openid, conversation_key, bound_at) VALUES (?, ?, ?, ?)",
                (user, openid, "dear-wechat-half-migrated", stamp),
            )
            DB_CONN.execute(
                "INSERT INTO wechat_inbound(dedupe_key, kind, openid, content, status, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                ("legacy:no-marker:in", "text", openid, "LEGACY_HALF_MIGRATED_INBOUND", "processing", stamp),
            )
            DB_CONN.execute(
                "INSERT INTO wechat_outbox(dedupe_key, openid, content, status, next_attempt_at, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                ("legacy:no-marker:out", openid, "LEGACY_HALF_MIGRATED_OUTBOX", "pending", stamp, stamp),
            )
            DB_CONN.execute(
                "INSERT INTO wechat_outbox(dedupe_key, openid, content, status, next_attempt_at, created_at, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("legacy:no-marker:sent", openid, None, "sent", stamp, stamp, stamp),
            )
            DB_CONN.commit()
            marker_before = DB_CONN.execute("SELECT 1 FROM schema_migrations WHERE name='wechat_queue_ownership_v1'").fetchone()

        self.assertIsNone(marker_before)
        init_db()
        with DB_LOCK:
            marker = DB_CONN.execute("SELECT applied_at FROM schema_migrations WHERE name='wechat_queue_ownership_v1'").fetchone()
            inbound = DB_CONN.execute("SELECT status, error_code, content, processed_at FROM wechat_inbound WHERE dedupe_key='legacy:no-marker:in'").fetchone()
            outbox = DB_CONN.execute("SELECT status, last_error, content FROM wechat_outbox WHERE dedupe_key='legacy:no-marker:out'").fetchone()
            terminal = DB_CONN.execute("SELECT status, content FROM wechat_outbox WHERE dedupe_key='legacy:no-marker:sent'").fetchone()
        self.assertIsNotNone(marker)
        self.assertEqual((inbound["status"], inbound["error_code"], inbound["content"]), ("failed", "legacy_unowned", None))
        self.assertEqual(inbound["processed_at"], marker["applied_at"])
        self.assertEqual((outbox["status"], outbox["last_error"], outbox["content"]), ("failed", "legacy_unowned", None))
        self.assertEqual((terminal["status"], terminal["content"]), ("sent", None))
        self.assertIsNone(store.claim_inbound())
        self.assertIsNone(store.claim_outbox(self.clock()))
        self.assertEqual(self.service.drain(), 0)
        self.assertEqual(self.chat_calls, [])
        self.assertEqual(self.client.sent, [])

        # 迁移标记已写入后，新版产生的真实未绑定提示不会被下一次启动清理。
        self.assertTrue(self.service.unbind(user))
        self.send_text(openid, "NEW_UNBOUND_AFTER_HALF_MIGRATION")
        with DB_LOCK:
            fresh = DB_CONN.execute("SELECT status, target_user_id, binding_token FROM wechat_inbound WHERE dedupe_key LIKE 'msg:%' ORDER BY id DESC").fetchone()
        self.assertEqual((fresh["status"], fresh["target_user_id"], fresh["binding_token"]), ("pending", None, None))
        init_db()
        with DB_LOCK:
            still_pending = DB_CONN.execute("SELECT status, content FROM wechat_inbound WHERE dedupe_key LIKE 'msg:%' ORDER BY id DESC").fetchone()
            marker_count = DB_CONN.execute("SELECT COUNT(*) AS n FROM schema_migrations WHERE name='wechat_queue_ownership_v1'").fetchone()["n"]
        self.assertEqual((still_pending["status"], still_pending["content"]), ("pending", "NEW_UNBOUND_AFTER_HALF_MIGRATION"))
        self.assertEqual(marker_count, 1)
        self.assertEqual(self.service.drain(), 2)
        self.assertEqual(self.chat_calls, [])
        self.assertEqual(self.client.sent, [(openid, UNBOUND)])
        self.assertTrue(all("LEGACY_" not in text for _to, text in self.client.sent))


class WeChatMessagingTests(WeChatTestBase):
    def test_unbound_text_never_calls_model_and_high_risk_keeps_resources(self):
        self.send_text("oStranger", "我有点想伤害自己")
        self.send_text("oStranger", "你好")
        steps = self.service.drain()
        self.assertEqual(steps, 4)
        self.assertEqual(self.chat_calls, [])
        combined = "\n".join(text for _, text in self.client.sent)
        self.assertIn(UNBOUND, combined)
        self.assertIn("12356", combined)
        self.assertNotIn("我有点想伤害自己", combined)
        with DB_LOCK:
            rows = DB_CONN.execute("SELECT status, content, error_code FROM wechat_inbound ORDER BY id").fetchall()
            outbox = DB_CONN.execute("SELECT status, content FROM wechat_outbox").fetchall()
        self.assertEqual([row["status"] for row in rows], ["done", "done"])
        self.assertTrue(all(row["content"] is None for row in rows))
        self.assertTrue(all(row["status"] == "sent" and row["content"] is None for row in outbox))

    def test_media_is_not_downloaded_stored_or_sent_to_model(self):
        media_xml = ("<xml><ToUserName>gh_test</ToUserName><FromUserName>oMedia</FromUserName><CreateTime>1798538400</CreateTime>"
                     "<MsgType>image</MsgType><MsgId>555</MsgId><MediaId>SECRET_MEDIA_ID</MediaId></xml>")
        params, body = plain_params(media_xml)
        self.assertEqual(self.service.handle_callback(params, body), (200, ""))
        self.assertEqual(self.service.handle_callback(params, body), (200, ""))
        self.assertEqual(self.chat_calls, [])
        self.assertEqual(self.client.images, [])
        with DB_LOCK:
            raw_rows = str([tuple(row) for row in DB_CONN.execute("SELECT * FROM wechat_inbound").fetchall()])
        self.assertNotIn("SECRET_MEDIA_ID", raw_rows)
        self.assertEqual(self.service.drain(), 1)
        self.assertEqual(self.client.sent, [("oMedia", UNSUPPORTED)])

    def test_bound_text_uses_server_memory_identity_and_guard(self):
        user = create_user("chat")
        link, _ = self.bind(user, "oBound")
        self.assertEqual(self.service.drain(), 1)
        self.client.sent.clear()
        self.chat_result = ({"reply": "我在，先把这一刻过完。"}, None, 200)
        self.send_text("oBound", "  今天有点焦虑。  ")
        self.assertEqual(self.service.drain(), 2)
        call = self.chat_calls[-1]
        self.assertEqual(call["user_id"], user)
        self.assertEqual(call["conversation_key"], link["conversation_key"])
        self.assertEqual(call["message"], "今天有点焦虑。")
        self.assertTrue(call["request_id"].startswith("wechat-"))
        self.assertEqual(self.client.sent, [("oBound", "我在，先把这一刻过完。")])
        self.chat_result = ({"reply": "我在这。"}, None, 200)
        self.send_text("oBound", "我有点想伤害自己")
        self.service.drain()
        guarded = self.client.sent[-1][1]
        self.assertIn("12356", guarded)
        self.assertIn("我在这。", guarded)
        # 普通低风险情绪不触发高危资源，原回复不被改写为建议清单。
        self.chat_result = ({"reply": "听起来今天真的不好过。"}, None, 200)
        self.send_text("oBound", "今天真的好累，有点难过")
        self.service.drain()
        self.assertEqual(self.client.sent[-1][1], "听起来今天真的不好过。")

    def test_model_failure_and_empty_or_long_messages_are_handled(self):
        user = create_user("failure")
        self.bind(user, "oFailure")
        self.service.drain()
        self.client.sent.clear()
        self.chat_result = ({"reply": ""}, None, 200)
        self.send_text("oFailure", "你在吗")
        self.service.drain()
        self.assertEqual(self.client.sent[-1], ("oFailure", MODEL_FAILURE))
        with DB_LOCK:
            row = DB_CONN.execute("SELECT status, error_code FROM wechat_inbound ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual((row["status"], row["error_code"]), ("failed", "model_failed"))
        self.client.sent.clear()
        self.chat_result = RuntimeError("secret upstream detail")
        self.send_text("oFailure", "我有点想伤害自己")
        self.service.drain()
        self.assertIn(MODEL_FAILURE, self.client.sent[-1][1])
        self.assertIn("12356", self.client.sent[-1][1])
        self.assertNotIn("secret upstream detail", self.client.sent[-1][1])
        self.client.sent.clear()
        calls = len(self.chat_calls)
        store.accept_text("manual:empty", "oFailure", " \t\n ", self.clock())
        self.clock.advance(seconds=1)
        self.service.drain()
        self.assertEqual(self.client.sent, [("oFailure", EMPTY_TEXT)])
        self.client.sent.clear()
        store.accept_text("manual:long", "oFailure", "长" * 4001, self.clock())
        self.clock.advance(seconds=1)
        self.service.drain()
        self.assertEqual(self.client.sent, [("oFailure", TOO_LONG)])
        self.assertEqual(len(self.chat_calls), calls)

    def test_outbox_retries_with_backoff_then_succeeds_or_stays_bounded(self):
        openid, now = "oRetry", self.clock()
        for key in ("retry:0", "retry:1", "retry:2"):
            store.enqueue_outbox_many([{"dedupe_key": key, "openid": openid, "content": "文字"}], now)
        self.client.errors = [WeChatAPIError("40003", False), WeChatAPIError("40003", False)]
        self.assertTrue(self.service.process_next_outbox())
        self.assertTrue(self.service.process_next_outbox())
        # 每次只领取一条；明确的非重试错误立即失败并清除正文，未知/可重试错误才等待。
        with DB_LOCK:
            rows = DB_CONN.execute("SELECT status, attempts, content FROM wechat_outbox ORDER BY id").fetchall()
        self.assertEqual([row["status"] for row in rows], ["failed", "failed", "pending"])
        self.assertIsNone(rows[0]["content"])
        # 第三项只发送一次即成功。
        self.clock.advance(seconds=1)
        self.service.process_next_outbox()
        self.assertEqual(len(self.client.sent), 1)
        store.enqueue_outbox_many([{"dedupe_key": "retry:backoff", "openid": openid, "content": "再试"}], self.clock())
        self.client.errors = [WeChatAPIError("network", True), WeChatAPIError("network", True)]
        self.assertTrue(self.service.process_next_outbox())
        with DB_LOCK:
            row = DB_CONN.execute("SELECT status, attempts, next_attempt_at, content FROM wechat_outbox WHERE dedupe_key=?", ("retry:backoff",)).fetchone()
        self.assertEqual((row["status"], row["attempts"]), ("pending", 1))
        self.assertIsNotNone(row["content"])
        self.assertEqual(row["next_attempt_at"], "2026-12-29T10:00:03+00:00")
        self.assertFalse(self.service.process_next_outbox())
        self.clock.advance(seconds=2)
        self.assertTrue(self.service.process_next_outbox())
        self.clock.advance(seconds=3)
        self.assertFalse(self.service.process_next_outbox())
        self.clock.advance(seconds=1)
        self.assertTrue(self.service.process_next_outbox())
        self.assertEqual(self.client.sent[-1], (openid, "再试"))
        with DB_LOCK:
            row = DB_CONN.execute("SELECT status, attempts, content, sent_at FROM wechat_outbox WHERE dedupe_key=?", ("retry:backoff",)).fetchone()
        self.assertEqual((row["status"], row["attempts"], row["content"]), ("sent", MAX_OUTBOX_ATTEMPTS, None))
        self.assertTrue(row["sent_at"])

    def test_split_by_utf8_and_keep_closing_safety_resources(self):
        self.assertEqual(split_outbound_text(""), [])
        self.assertEqual(split_outbound_text("你" * 100, max_bytes=180), ["你" * 60, "你" * 40])
        long_text = "开头" + "很大的正文" * 100 + "结尾，12356"
        parts = split_outbound_text(long_text, max_bytes=160, max_parts=5)
        self.assertEqual(len(parts), 5)
        self.assertEqual(parts[3], OVERFLOW_NOTE)
        self.assertTrue(parts[-1].endswith("12356"))
        for part in parts:
            self.assertLessEqual(len(part.encode("utf-8")), 1800)
            self.assertTrue(part)
        with self.assertRaises(ValueError):
            split_outbound_text("abc", max_bytes=20)

    def test_prune_clears_only_transport_payloads_and_expired_metadata(self):
        old = self.clock.now - timedelta(days=8)
        user = create_user("prune")
        # 真实正式消息表不归微信清理。
        from backend.conversation_store import append_exchange, get_or_create_conversation
        conversation = get_or_create_conversation(user, "keep-conversation")
        append_exchange(conversation["id"], "保留的问题", "保留的回复")
        store.accept_text("old:terminal", "oPrune", "终态正文早已清除占位", old)
        with DB_LOCK:
            DB_CONN.execute("UPDATE wechat_inbound SET status='done', content=NULL, processed_at=? WHERE dedupe_key='old:terminal'", (old.isoformat(),))
            DB_CONN.commit()
        store.accept_text("old:pending", "oPrune", "STALE_PENDING_SHOULD_CLEAR", old)
        store.enqueue_outbox_many([{"dedupe_key": "old:sent", "openid": "oPrune", "content": "SENT_CLEAR"}], old)
        with DB_LOCK:
            DB_CONN.execute("UPDATE wechat_outbox SET status='sent', content=NULL, sent_at=? WHERE dedupe_key='old:sent'", (old.isoformat(),))
            DB_CONN.commit()
        store.enqueue_outbox_many([{"dedupe_key": "old:failed", "openid": "oPrune", "content": "FAILED_CLEAR"}], old)
        with DB_LOCK:
            DB_CONN.execute("UPDATE wechat_outbox SET status='failed', content=NULL WHERE dedupe_key='old:failed'", ())
            DB_CONN.commit()
        store.enqueue_outbox_many([{"dedupe_key": "old:pending-out", "openid": "oPrune", "content": "STALE_OUTBOX_SHOULD_CLEAR"}], old)
        store.save_challenge(user, store.hash_scene("expired"), "expired-ticket", self.clock.now - timedelta(seconds=1), old)
        counts = self.service.prune()
        self.assertEqual(counts["inbound_expired"], 1)
        self.assertEqual(counts["outbox_expired"], 1)
        self.assertEqual(counts["inbound_deleted"], 1)
        self.assertEqual(counts["outbox_deleted"], 3)
        self.assertEqual(counts["challenges_deleted"], 1)
        with DB_LOCK:
            inbound = DB_CONN.execute("SELECT dedupe_key,status,content,error_code FROM wechat_inbound ORDER BY id").fetchall()
            outbox = DB_CONN.execute("SELECT dedupe_key,status,content,last_error FROM wechat_outbox ORDER BY id").fetchall()
            messages_count = DB_CONN.execute("SELECT COUNT(*) n FROM messages WHERE conversation_id=?", (conversation["id"],)).fetchone()["n"]
        self.assertEqual([(r["dedupe_key"], r["status"], r["content"], r["error_code"]) for r in inbound], [("old:pending", "failed", None, "expired")])
        # 出站过期后也在同一轮按创建时间清掉：超48小时的未发正文绝不会继续留在发件箱。
        self.assertEqual(outbox, [])
        self.assertEqual(messages_count, 2)

    def test_worker_processes_in_memory_fake_backend_and_stops_cleanly(self):
        user = create_user("worker")
        self.bind(user, "oWorker")
        self.service.drain()
        self.client.sent.clear()
        processed = threading.Event()
        original_chat = self._chat
        def chat_and_signal(**kwargs):
            result = original_chat(**kwargs)
            processed.set()
            return result
        self.service.chat_fn = chat_and_signal
        self.send_text("oWorker", "晚上好")
        worker = WeChatRuntime(self.service, poll_interval=0.02, prune_interval_seconds=60)
        worker.start()
        try:
            self.assertTrue(processed.wait(2), "worker 未处理入站文本")
            deadline = time.monotonic() + 2
            while len(self.client.sent) < 1 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(self.client.sent, [("oWorker", "我在，慢慢说。")])
        finally:
            worker.stop(timeout=2)
        self.assertIsNone(worker._thread)
        self.assertEqual(self.chat_calls[-1]["user_id"], user)


if __name__ == "__main__":
    unittest.main()
