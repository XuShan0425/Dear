"""
这个文件实现什么功能：Dear 对话记忆与高风险事件的数据访问层（SQLite）。
它负责什么：校验/生成会话 key，按用户和会话读取最近消息，成对写入一问一答，记录并汇总高风险事件，支持后台列出与标记跟进。
它不负责什么：不判断风险等级、不调用模型、不实现鉴权与 HTTP 路由，也不向后台返回完整对话正文。
对外暴露什么：resolve_conversation_key、normalize_conversation_key、generate_conversation_key、get_or_create_conversation、load_recent_messages、append_exchange、record_risk_event、list_risk_events、acknowledge_risk_event、summarize_risk_events、count_risk_events。
依赖哪些关键模块：json、re、uuid、datetime、backend.constants、backend.db、backend.agent.sanitize。
"""

import json
import re
import uuid
from datetime import timedelta

from backend.agent.sanitize import clean_text
from backend.constants import (
    MAX_CONVERSATION_KEY_CHARS,
    MAX_HISTORY_ITEMS,
    MAX_HISTORY_ITEM_CHARS,
    RISK_EVENT_DEDUPE_MINUTES,
    RISK_EVENTS_DEFAULT_LIMIT,
    RISK_EVENTS_MAX_LIMIT,
    RISK_EXCERPT_MAX_CHARS,
)
from backend.db import DB_CONN, DB_LOCK, isoformat, now_utc

_CONVERSATION_KEY_RE = re.compile("^[A-Za-z0-9_-]{1," + str(MAX_CONVERSATION_KEY_CHARS) + "}$")
_RISK_STATUSES = ("open", "acknowledged")


#下面代码实现的功能：生成服务端会话 key，供客户端未提供合法 key 时使用
def generate_conversation_key():
    return "dear-web-" + str(uuid.uuid4())


#下面代码实现的功能：把客户端传入的会话 key 归一化为合法字符集；非法返回 None
def normalize_conversation_key(raw_key):
    # 为什么只允许字母数字下划线和连字符：key 会进入数据库与接口响应，限制字符集和长度可以避免把任意用户输入当标识符保存或回显。
    text = clean_text(raw_key)
    if not text:
        return None
    if not _CONVERSATION_KEY_RE.fullmatch(text):
        return None
    return text


#下面代码实现的功能：解析会话 key；合法则沿用，否则由服务端生成新的 key
def resolve_conversation_key(raw_key):
    return normalize_conversation_key(raw_key) or generate_conversation_key()


#下面代码实现的功能：读取或创建属于某个用户的会话记录
def get_or_create_conversation(user_id, conversation_key):
    normalized_user_id = int(user_id)
    key = resolve_conversation_key(conversation_key)
    now = isoformat(now_utc())
    with DB_LOCK:
        try:
            DB_CONN.execute(
                "INSERT OR IGNORE INTO conversations (user_id, conversation_key, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (normalized_user_id, key, now, now),
            )
            row = DB_CONN.execute(
                "SELECT id, user_id, conversation_key, created_at, updated_at FROM conversations WHERE user_id = ? AND conversation_key = ?",
                (normalized_user_id, key),
            ).fetchone()
            DB_CONN.commit()
        except Exception:
            DB_CONN.rollback()
            raise
    return dict(row)


#下面代码实现的功能：按时间顺序读取某个会话最近的若干条消息（从旧到新）
def load_recent_messages(conversation_id, limit=MAX_HISTORY_ITEMS):
    try:
        normalized_limit = max(1, min(int(limit), MAX_HISTORY_ITEMS))
    except (TypeError, ValueError):
        normalized_limit = MAX_HISTORY_ITEMS
    with DB_LOCK:
        rows = DB_CONN.execute(
            "SELECT id, role, content, created_at FROM (SELECT id, role, content, created_at FROM messages WHERE conversation_id = ? ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
            (int(conversation_id), normalized_limit),
        ).fetchall()
    return [dict(row) for row in rows]


#下面代码实现的功能：在同一事务中写入一轮 user/assistant 对话并更新会话活跃时间
def append_exchange(conversation_id, user_message, assistant_message):
    user_text = clean_text(user_message, MAX_HISTORY_ITEM_CHARS)
    assistant_text = clean_text(assistant_message, MAX_HISTORY_ITEM_CHARS)
    if not user_text or not assistant_text:
        return None
    now = isoformat(now_utc())
    with DB_LOCK:
        try:
            user_cursor = DB_CONN.execute(
                "INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (int(conversation_id), "user", user_text, now),
            )
            assistant_cursor = DB_CONN.execute(
                "INSERT INTO messages (conversation_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (int(conversation_id), "assistant", assistant_text, now),
            )
            DB_CONN.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, int(conversation_id)))
            DB_CONN.commit()
        except Exception:
            DB_CONN.rollback()
            raise
    return {
        "user_message_id": user_cursor.lastrowid,
        "assistant_message_id": assistant_cursor.lastrowid,
        "created_at": now,
    }


#下面代码实现的功能：把风险消息压缩成最小必要的后台摘要
def _format_excerpt(text):
    collapsed = " ".join(clean_text(text).split())
    if len(collapsed) <= RISK_EXCERPT_MAX_CHARS:
        return collapsed
    return collapsed[:RISK_EXCERPT_MAX_CHARS - 1].rstrip() + "…"


#下面代码实现的功能：安全解析数据库中保存的 categories JSON 文本
def _parse_categories(raw):
    try:
        value = json.loads(raw)
        if isinstance(value, list):
            return [str(item) for item in value]
    except (TypeError, ValueError):
        pass
    return [str(raw)] if raw else []


#下面代码实现的功能：规范化风险事件行，供后台接口直接使用
def _row_to_event(row):
    event = dict(row)
    event["categories"] = _parse_categories(event.get("categories"))
    return event


#下面代码实现的功能：记录高风险事件；同一用户、同一会话、同一类别在短时间窗口内只留一条
def record_risk_event(user_id, conversation_id, categories, excerpt, message_id=None, level="high"):
    category_list = [str(item) for item in categories] if categories else []
    categories_json = json.dumps(category_list, ensure_ascii=False)
    current = now_utc()
    now = isoformat(current)
    # 为什么去重：用户可能在几分钟内连续表达同类危险信号，每句都建一条告警会淹没后台；窗口外的再次表达仍会重新生成事件，不会被永久吞掉。
    # 为什么只对 status='open' 去重：管理员标记已跟进后，用户在窗口内再次表达同类危险信号必须重新生成待跟进事件，不能被旧事件的去重窗口静默吞掉。
    cutoff = isoformat(current - timedelta(minutes=RISK_EVENT_DEDUPE_MINUTES))
    with DB_LOCK:
        try:
            existing = DB_CONN.execute(
                "SELECT id FROM risk_events WHERE user_id = ? AND conversation_id IS ? AND categories = ? AND level = ? AND status = 'open' AND created_at >= ? ORDER BY id DESC LIMIT 1",
                (int(user_id), int(conversation_id) if conversation_id is not None else None, categories_json, level, cutoff),
            ).fetchone()
            if existing is not None:
                DB_CONN.commit()
                return {"id": existing["id"], "deduplicated": True}
            cursor = DB_CONN.execute(
                "INSERT INTO risk_events (user_id, conversation_id, message_id, level, categories, excerpt, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    int(user_id),
                    int(conversation_id) if conversation_id is not None else None,
                    int(message_id) if message_id is not None else None,
                    level,
                    categories_json,
                    _format_excerpt(excerpt),
                    "open",
                    now,
                ),
            )
            DB_CONN.commit()
        except Exception:
            DB_CONN.rollback()
            raise
    return {"id": cursor.lastrowid, "deduplicated": False}


_EVENT_SELECT = "SELECT r.id, r.user_id, u.username AS username, r.conversation_id, r.message_id, r.level, r.categories, r.excerpt, r.status, r.created_at, r.acknowledged_at, r.acknowledged_by FROM risk_events r LEFT JOIN users u ON u.id = r.user_id"


#下面代码实现的功能：后台按状态和数量列出风险事件（最新在前，仅含摘要）
def list_risk_events(status=None, limit=RISK_EVENTS_DEFAULT_LIMIT):
    try:
        normalized_limit = max(1, min(int(limit), RISK_EVENTS_MAX_LIMIT))
    except (TypeError, ValueError):
        normalized_limit = RISK_EVENTS_DEFAULT_LIMIT
    normalized_status = clean_text(status).lower() if isinstance(status, str) else ""
    sql = _EVENT_SELECT
    params = []
    if normalized_status in _RISK_STATUSES:
        sql += " WHERE r.status = ?"
        params.append(normalized_status)
    sql += " ORDER BY r.created_at DESC, r.id DESC LIMIT ?"
    params.append(normalized_limit)
    with DB_LOCK:
        rows = DB_CONN.execute(sql, tuple(params)).fetchall()
    return [_row_to_event(row) for row in rows]


#下面代码实现的功能：统计风险事件总数、待跟进数、近 7 天数量
def summarize_risk_events():
    cutoff = isoformat(now_utc() - timedelta(days=7))
    with DB_LOCK:
        row = DB_CONN.execute(
            "SELECT COUNT(*) AS total_count, COALESCE(SUM(CASE WHEN status = 'open' THEN 1 ELSE 0 END), 0) AS open_count, COALESCE(SUM(CASE WHEN status = 'acknowledged' THEN 1 ELSE 0 END), 0) AS acknowledged_count, COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END), 0) AS high_last_7d FROM risk_events",
            (cutoff,),
        ).fetchone()
    return {
        "total_count": int(row["total_count"] or 0),
        "open_count": int(row["open_count"] or 0),
        "acknowledged_count": int(row["acknowledged_count"] or 0),
        "high_last_7d": int(row["high_last_7d"] or 0),
    }


#下面代码实现的功能：统计指定状态的风险事件数量（空或 all 表示全部）
def count_risk_events(status=None):
    normalized_status = clean_text(status).lower() if isinstance(status, str) else ""
    with DB_LOCK:
        if normalized_status in _RISK_STATUSES:
            row = DB_CONN.execute("SELECT COUNT(*) AS count FROM risk_events WHERE status = ?", (normalized_status,)).fetchone()
        else:
            row = DB_CONN.execute("SELECT COUNT(*) AS count FROM risk_events").fetchone()
    return int(row["count"] or 0)


#下面代码实现的功能：把风险事件标记为已跟进；重复标记保持幂等
def acknowledge_risk_event(event_id, acknowledged_by):
    try:
        normalized_id = int(event_id)
    except (TypeError, ValueError):
        return None
    actor = clean_text(acknowledged_by) or "admin"
    now = isoformat(now_utc())
    with DB_LOCK:
        try:
            DB_CONN.execute(
                "UPDATE risk_events SET status = 'acknowledged', acknowledged_at = ?, acknowledged_by = ? WHERE id = ? AND status = 'open'",
                (now, actor, normalized_id),
            )
            row = DB_CONN.execute(_EVENT_SELECT + " WHERE r.id = ?", (normalized_id,)).fetchone()
            DB_CONN.commit()
        except Exception:
            DB_CONN.rollback()
            raise
    return _row_to_event(row) if row is not None else None
