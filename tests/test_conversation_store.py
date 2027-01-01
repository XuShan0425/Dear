"""
Dear 对话记忆与风险事件数据层单元测试。

这个文件实现什么功能：直接验证 conversation_store 的会话 key 校验、消息读写顺序、风险事件去重/重新告警、后台列出与跟进统计。
它负责什么：使用 tests/__init__.py 指定的独立临时 SQLite 文件构造用户与会话，逐项断言数据层行为与失败边界。
它不负责什么：不启动 HTTP 服务、不登录账号、不调用模型；接口级验证在 test_http_integration.py。
对外暴露什么：无（unittest 用例类）。
依赖哪些关键模块：unittest、uuid、datetime、backend.db、backend.conversation_store、backend.constants。
"""

import unittest
import uuid
from datetime import timedelta

from backend.constants import (
    MAX_CONVERSATION_KEY_CHARS,
    RISK_EVENT_DEDUPE_MINUTES,
    RISK_EVENTS_DEFAULT_LIMIT,
    RISK_EXCERPT_MAX_CHARS,
)
from backend.conversation_store import (
    acknowledge_risk_event,
    append_exchange,
    count_risk_events,
    generate_conversation_key,
    get_or_create_conversation,
    list_risk_events,
    load_recent_messages,
    normalize_conversation_key,
    record_risk_event,
    resolve_conversation_key,
    summarize_risk_events,
)
from backend.db import DB_CONN, DB_LOCK, init_db, isoformat, now_utc, parse_iso


def setUpModule():
    init_db()


def _create_user(label="user"):
    username = f"store_{label}_{uuid.uuid4().hex[:10]}"
    now = isoformat(now_utc())
    with DB_LOCK:
        cursor = DB_CONN.execute(
            "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
            (username, "not-used-in-store-tests", now),
        )
        DB_CONN.commit()
    return int(cursor.lastrowid), username


def _new_conversation(user_id):
    return get_or_create_conversation(user_id, "conv-" + uuid.uuid4().hex)


def _summary_delta(before, after):
    return {key: after[key] - before[key] for key in before}


def _find_event(status, event_id):
    return next((event for event in list_risk_events(status=status, limit=200) if event["id"] == event_id), None)


class ConversationKeyTests(unittest.TestCase):
    def test_valid_keys_are_kept_after_trimming(self):
        self.assertEqual(normalize_conversation_key("abc-DEF_123"), "abc-DEF_123")
        self.assertEqual(normalize_conversation_key("  abc-DEF_123  "), "abc-DEF_123")
        self.assertEqual(normalize_conversation_key("a" * MAX_CONVERSATION_KEY_CHARS), "a" * MAX_CONVERSATION_KEY_CHARS)
        self.assertEqual(normalize_conversation_key("dear-web-123e4567-e89b-12d3-a456-426614174000"), "dear-web-123e4567-e89b-12d3-a456-426614174000")
    def test_invalid_keys_return_none(self):
        for raw_key in ("", "   ", None, 123, ["a"], "bad key", "a/b", "../etc", "有汉字", "a.b", "a" * (MAX_CONVERSATION_KEY_CHARS + 1)):
            with self.subTest(raw_key=raw_key):
                self.assertIsNone(normalize_conversation_key(raw_key))

    def test_resolve_keeps_valid_and_generates_safe_key_otherwise(self):
        self.assertEqual(resolve_conversation_key("my-conv_01"), "my-conv_01")
        for raw_key in ("", None, "bad key", "../../etc/passwd"):
            generated = resolve_conversation_key(raw_key)
            self.assertTrue(generated.startswith("dear-web-"))
            self.assertEqual(normalize_conversation_key(generated), generated)
        first = generate_conversation_key()
        second = generate_conversation_key()
        self.assertNotEqual(first, second)
        self.assertEqual(normalize_conversation_key(first), first)


class ConversationPersistenceTests(unittest.TestCase):
    def test_get_or_create_is_unique_per_user_and_key(self):
        user_a, _ = _create_user("a")
        user_b, _ = _create_user("b")
        key = "shared-key-" + uuid.uuid4().hex[:8]
        first = get_or_create_conversation(user_a, key)
        again = get_or_create_conversation(user_a, key)
        other_user = get_or_create_conversation(user_b, key)
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(first["conversation_key"], key)
        self.assertEqual(first["user_id"], user_a)
        self.assertEqual(first["created_at"], again["created_at"])
        self.assertNotEqual(first["id"], other_user["id"])
        self.assertEqual(other_user["user_id"], user_b)
        self.assertEqual(other_user["conversation_key"], key)
        # 非法 key 不会被原样保存；服务端生成新 key 后，再拿响应里的 key 才能回到同一会话。
        generated = get_or_create_conversation(user_a, "bad key with spaces")
        self.assertTrue(generated["conversation_key"].startswith("dear-web-"))
        self.assertEqual(normalize_conversation_key(generated["conversation_key"]), generated["conversation_key"])
        self.assertEqual(get_or_create_conversation(user_a, generated["conversation_key"])["id"], generated["id"])
        another_invalid = get_or_create_conversation(user_a, "bad key with spaces")
        self.assertNotEqual(generated["id"], another_invalid["id"])

    def test_append_exchange_and_load_recent_messages_order(self):
        user_id, _ = _create_user("messages")
        conversation = _new_conversation(user_id)
        self.assertEqual(load_recent_messages(conversation["id"]), [])
        exchange = append_exchange(conversation["id"], " 你好\x00 ", " 我在，慢慢说。 ")
        self.assertIsInstance(exchange["user_message_id"], int)
        self.assertIsInstance(exchange["assistant_message_id"], int)
        self.assertLess(exchange["user_message_id"], exchange["assistant_message_id"])
        self.assertTrue(parse_iso(exchange["created_at"]))
        loaded = load_recent_messages(conversation["id"])
        self.assertEqual([item["role"] for item in loaded], ["user", "assistant"])
        self.assertEqual([item["content"] for item in loaded], ["你好", "我在，慢慢说。"])
        self.assertEqual(loaded[0]["id"], exchange["user_message_id"])
        self.assertEqual(loaded[1]["id"], exchange["assistant_message_id"])
        self.assertEqual(set(loaded[0].keys()), {"id", "role", "content", "created_at"})

    def test_append_exchange_rejects_empty_and_truncates_oversized_content(self):
        user_id, _ = _create_user("bounds")
        conversation = _new_conversation(user_id)
        self.assertIsNone(append_exchange(conversation["id"], "有内容", "   "))
        self.assertIsNone(append_exchange(conversation["id"], "", "有回复"))
        self.assertIsNone(append_exchange(conversation["id"], None, "有回复"))
        self.assertEqual(load_recent_messages(conversation["id"]), [])
        self.assertIsNotNone(append_exchange(conversation["id"], "问" * 5000, "答" * 5000))
        loaded = load_recent_messages(conversation["id"])
        self.assertEqual(len(loaded), 2)
        self.assertEqual(len(loaded[0]["content"]), 4000)
        self.assertEqual(len(loaded[1]["content"]), 4000)

    def test_load_recent_messages_returns_latest_twenty_in_chronological_order(self):
        user_id, _ = _create_user("window")
        conversation = _new_conversation(user_id)
        append_exchange(conversation["id"], "最初的问题", "最初的回答")
        for index in range(12):
            self.assertIsNotNone(append_exchange(conversation["id"], f"问题{index}", f"回答{index}"))
        loaded = load_recent_messages(conversation["id"])
        self.assertEqual(len(loaded), 20)
        self.assertEqual(loaded[0]["content"], "问题2")
        self.assertEqual(loaded[0]["role"], "user")
        self.assertEqual(loaded[-1]["content"], "回答11")
        self.assertEqual(loaded[-1]["role"], "assistant")
        ids = [item["id"] for item in loaded]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual([item["role"] for item in loaded[:2]], ["user", "assistant"])
        self.assertEqual([item["role"] for item in loaded[-2:]], ["user", "assistant"])
        self.assertEqual([item["content"] for item in loaded[-4:]], ["问题10", "回答10", "问题11", "回答11"])
        self.assertEqual([item["content"] for item in load_recent_messages(conversation["id"], limit=3)], ["回答10", "问题11", "回答11"])
        self.assertEqual(len(load_recent_messages(conversation["id"], limit=999)), 20)
        self.assertEqual(len(load_recent_messages(conversation["id"], limit="not-a-number")), 20)
        self.assertEqual(len(load_recent_messages(conversation["id"], limit=None)), 20)
        self.assertEqual([item["content"] for item in load_recent_messages(conversation["id"], limit=0)], ["回答11"])
        self.assertEqual([item["content"] for item in load_recent_messages(conversation["id"], limit=-5)], ["回答11"])


class RiskEventStoreTests(unittest.TestCase):
    def test_record_risk_event_stores_minimal_fields_and_dedupes_open_window(self):
        user_id, username = _create_user("risk")
        conversation = _new_conversation(user_id)
        exchange = append_exchange(conversation["id"], "我有点想伤害自己", "我在，先别一个人待着。")
        before = summarize_risk_events()
        first = record_risk_event(
            user_id, conversation["id"], ("self_harm",), "我有点想伤害自己\x00\n 真的",
            message_id=exchange["user_message_id"],
        )
        self.assertFalse(first["deduplicated"])
        self.assertIsInstance(first["id"], int)
        after = summarize_risk_events()
        self.assertEqual(
            _summary_delta(before, after),
            {"total_count": 1, "open_count": 1, "acknowledged_count": 0, "high_last_7d": 1},
        )
        duplicate = record_risk_event(
            user_id, conversation["id"], ("self_harm",), "我有点想伤害自己",
            message_id=exchange["assistant_message_id"],
        )
        self.assertTrue(duplicate["deduplicated"])
        self.assertEqual(duplicate["id"], first["id"])
        self.assertEqual(summarize_risk_events(), after)
        events = [event for event in list_risk_events(status="open", limit=200) if event["id"] == first["id"]]
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["user_id"], user_id)
        self.assertEqual(event["username"], username)
        self.assertEqual(event["conversation_id"], conversation["id"])
        self.assertEqual(event["message_id"], exchange["user_message_id"])
        self.assertEqual(event["level"], "high")
        self.assertEqual(event["categories"], ["self_harm"])
        self.assertEqual(event["excerpt"], "我有点想伤害自己 真的")
        self.assertEqual(event["status"], "open")
        self.assertIsNone(event["acknowledged_at"])
        self.assertIsNone(event["acknowledged_by"])
        self.assertTrue(parse_iso(event["created_at"]))
        self.assertNotIn("先别一个人待着", event["excerpt"])

        different_category = record_risk_event(user_id, conversation["id"], ["harm_to_others"], "我想让他去死")
        self.assertFalse(different_category["deduplicated"])
        self.assertNotEqual(different_category["id"], first["id"])
        same_different_category = record_risk_event(user_id, conversation["id"], ("harm_to_others",), "又说了一遍")
        self.assertTrue(same_different_category["deduplicated"])
        self.assertEqual(same_different_category["id"], different_category["id"])
        other_conversation = _new_conversation(user_id)
        different_conversation = record_risk_event(user_id, other_conversation["id"], ("self_harm",), "另一个会话里的信号")
        self.assertFalse(different_conversation["deduplicated"])
        self.assertNotIn(different_conversation["id"], {first["id"], different_category["id"]})
        other_user, _ = _create_user("risk2")
        other_user_conversation = _new_conversation(other_user)
        different_user = record_risk_event(other_user, other_user_conversation["id"], ("self_harm",), "另一个用户的信号")
        self.assertFalse(different_user["deduplicated"])
        self.assertNotIn(different_user["id"], {first["id"], different_conversation["id"]})
        delta = _summary_delta(after, summarize_risk_events())
        self.assertEqual(delta["total_count"], 3)
        self.assertEqual(delta["open_count"], 3)

    def test_excerpt_is_whitespace_collapsed_and_truncated_to_limit(self):
        user_id, _ = _create_user("excerpt")
        conversation = _new_conversation(user_id)
        raw_text = "我" * 100 + "\n\t后面还有很多很多话"
        result = record_risk_event(user_id, conversation["id"], ("self_harm",), raw_text)
        event = _find_event("open", result["id"])
        self.assertIsNotNone(event)
        self.assertEqual(len(event["excerpt"]), RISK_EXCERPT_MAX_CHARS)
        self.assertTrue(event["excerpt"].endswith("…"))
        self.assertNotIn("\n", event["excerpt"])
        self.assertNotIn("\t", event["excerpt"])
        self.assertIsNone(event["message_id"])

    def test_old_event_outside_window_does_not_dedupe_new_signal(self):
        user_id, _ = _create_user("window")
        conversation = _new_conversation(user_id)
        before = summarize_risk_events()
        first = record_risk_event(user_id, conversation["id"], ("self_harm",), "第一次表达")
        self.assertFalse(first["deduplicated"])
        # 放到 8 天前：既超过 10 分钟去重窗口，也不计入 high_last_7d。
        expired_at = isoformat(now_utc() - timedelta(days=8))
        with DB_LOCK:
            DB_CONN.execute("UPDATE risk_events SET created_at = ? WHERE id = ?", (expired_at, first["id"]))
            DB_CONN.commit()
        second = record_risk_event(user_id, conversation["id"], ("self_harm",), "超过窗口后再次表达")
        self.assertFalse(second["deduplicated"])
        self.assertNotEqual(second["id"], first["id"])
        delta = _summary_delta(before, summarize_risk_events())
        self.assertEqual(delta["total_count"], 2)
        self.assertEqual(delta["open_count"], 2)
        self.assertEqual(delta["high_last_7d"], 1)
        old_event = _find_event("open", first["id"])
        self.assertEqual(old_event["created_at"], expired_at)

    def test_acknowledged_event_does_not_swallow_new_signal_within_window(self):
        user_id, _ = _create_user("reopen")
        conversation = _new_conversation(user_id)
        before = summarize_risk_events()
        first = record_risk_event(user_id, conversation["id"], ("self_harm",), "第一次求助")
        acknowledged = acknowledge_risk_event(first["id"], "reviewer")
        after_ack = summarize_risk_events()
        self.assertEqual(
            _summary_delta(before, after_ack),
            {"total_count": 1, "open_count": 0, "acknowledged_count": 1, "high_last_7d": 1},
        )
        self.assertEqual(acknowledged["status"], "acknowledged")
        second = record_risk_event(user_id, conversation["id"], ("self_harm",), "跟进之后又出现新的危险表达")
        self.assertFalse(second["deduplicated"])
        self.assertNotEqual(second["id"], first["id"])
        self.assertEqual(
            _summary_delta(after_ack, summarize_risk_events()),
            {"total_count": 1, "open_count": 1, "acknowledged_count": 0, "high_last_7d": 1},
        )
        self.assertIsNotNone(_find_event("open", second["id"]))
        self.assertIsNotNone(_find_event("acknowledged", first["id"]))
        self.assertIsNone(_find_event("open", first["id"]))
        # 新事件仍然属于待跟进；旧事件保留原始跟进记录，不被覆盖。
        still_acknowledged = _find_event("acknowledged", first["id"])
        self.assertEqual(still_acknowledged["acknowledged_by"], "reviewer")

    def test_acknowledge_is_idempotent_and_validates_event_id(self):
        user_id, _ = _create_user("ack")
        conversation = _new_conversation(user_id)
        recorded = record_risk_event(user_id, conversation["id"], ("harm_to_others",), "我想让他去死")
        acknowledged = acknowledge_risk_event(recorded["id"], " 管理员 ")
        self.assertEqual(acknowledged["id"], recorded["id"])
        self.assertEqual(acknowledged["status"], "acknowledged")
        self.assertEqual(acknowledged["acknowledged_by"], "管理员")
        self.assertEqual(acknowledged["categories"], ["harm_to_others"])
        self.assertTrue(parse_iso(acknowledged["acknowledged_at"]))
        again = acknowledge_risk_event(recorded["id"], "another-admin")
        self.assertEqual(again["status"], "acknowledged")
        self.assertEqual(again["acknowledged_by"], "管理员")
        self.assertEqual(again["acknowledged_at"], acknowledged["acknowledged_at"])
        for invalid_id in (None, "", "abc", [], {}, -1, 0):
            with self.subTest(event_id=invalid_id):
                self.assertIsNone(acknowledge_risk_event(invalid_id, "管理员"))
        self.assertIsNone(acknowledge_risk_event(999999999, "管理员"))
        self.assertEqual(_find_event("acknowledged", recorded["id"])["acknowledged_by"], "管理员")
        default_actor = record_risk_event(user_id, conversation["id"], ["harm_to_others"], "我要打死你")
        self.assertTrue(acknowledge_risk_event(default_actor["id"], "   ")["acknowledged_by"] == "admin")

    def test_list_filters_status_orders_newest_first_and_honors_limit(self):
        user_id, _ = _create_user("listing")
        recorded_ids = []
        for index, category in enumerate(("self_harm", "harm_to_others", "self_harm")):
            conversation = _new_conversation(user_id)
            result = record_risk_event(user_id, conversation["id"], (category,), f"列表测试 {index}")
            recorded_ids.append(result["id"])
        open_events = list_risk_events(status="open", limit=200)
        positions = [next(index for index, event in enumerate(open_events) if event["id"] == event_id) for event_id in recorded_ids]
        # list_risk_events 按最新在前返回，因此较早记录的位置数字更大。
        self.assertEqual(positions, sorted(positions, reverse=True))
        self.assertGreater(positions[0], positions[1])
        self.assertGreater(positions[1], positions[2])
        by_id = {event["id"]: event for event in open_events}
        self.assertEqual(by_id[recorded_ids[0]]["excerpt"], "列表测试 0")
        self.assertEqual(by_id[recorded_ids[1]]["categories"], ["harm_to_others"])
        acknowledged = acknowledge_risk_event(recorded_ids[1], "reviewer")
        self.assertEqual(acknowledged["status"], "acknowledged")
        self.assertNotIn(recorded_ids[1], [event["id"] for event in list_risk_events(status="open", limit=200)])
        self.assertIn(recorded_ids[1], [event["id"] for event in list_risk_events(status="acknowledged", limit=200)])
        all_ids = [event["id"] for event in list_risk_events(status="all", limit=200)]
        for event_id in recorded_ids:
            self.assertIn(event_id, all_ids)
        self.assertEqual(len(list_risk_events(limit=2)), 2)
        self.assertEqual(len(list_risk_events(limit=0)), 1)
        self.assertEqual(len(list_risk_events(limit=-10)), 1)
        self.assertEqual(
            len(list_risk_events(limit="bad")),
            min(RISK_EVENTS_DEFAULT_LIMIT, summarize_risk_events()["total_count"]),
        )
        self.assertEqual(len(list_risk_events(limit=99999)), min(200, summarize_risk_events()["total_count"]))
        self.assertEqual(list_risk_events(status="unknown", limit=1)[0]["id"], max(by_id.keys() | {event["id"] for event in list_risk_events(limit=200)}))

    def test_summary_and_counts_are_consistent(self):
        summary = summarize_risk_events()
        self.assertEqual(set(summary.keys()), {"total_count", "open_count", "acknowledged_count", "high_last_7d"})
        for value in summary.values():
            self.assertIsInstance(value, int)
            self.assertGreaterEqual(value, 0)
        self.assertEqual(summary["total_count"], summary["open_count"] + summary["acknowledged_count"])
        self.assertLessEqual(summary["high_last_7d"], summary["total_count"])
        self.assertEqual(count_risk_events(), summary["total_count"])
        self.assertEqual(count_risk_events("open"), summary["open_count"])
        self.assertEqual(count_risk_events("acknowledged"), summary["acknowledged_count"])
        self.assertEqual(count_risk_events("unknown-status"), summary["total_count"])
        self.assertEqual(count_risk_events(" OPEN "), summary["open_count"])


if __name__ == "__main__":
    unittest.main()
