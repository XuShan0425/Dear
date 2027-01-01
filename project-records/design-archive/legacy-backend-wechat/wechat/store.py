"""
这个文件实现什么功能：微信绑定、一次性二维码挑战、入站排重与出站任务的 SQLite 存储层。
它负责什么：用同一把数据库锁和短事务原子绑定、去重、入队；入站/出站固定受理时账号与绑定代次，解绑撤销未完成任务，场景只保存哈希，终态清除消息正文，按期限清理临时记录。
它不负责什么：不访问微信网络、不生成文案、不调用模型、不管理账号会话，也不执行用户对话的删除或导出。
对外暴露什么：hash_scene、链接/挑战/绑定函数、accept_text、accept_automatic_reply、按绑定作用域的入队/校验、队列领取/完成、prune_wechat_runtime。
依赖哪些关键模块：hashlib、uuid、backend.db；所有 时间为 UTC datetime。
"""
from datetime import datetime, timedelta
import hashlib
import uuid

from backend.db import DB_CONN, DB_LOCK, now_utc, isoformat, parse_iso

INBOUND_RETENTION_DAYS = 7
PENDING_MAX_HOURS = 48
OUTBOX_RETENTION_HOURS = 24


def hash_scene(scene: str) -> str:
    return hashlib.sha256(scene.encode("utf-8")).hexdigest()


def link_for_user(user_id: int):
    with DB_LOCK:
        row = DB_CONN.execute(
            "SELECT l.user_id, l.openid, l.conversation_key, l.bound_at, u.username "
            "FROM wechat_links l JOIN users u ON u.id = l.user_id WHERE l.user_id = ?", (user_id,)
        ).fetchone()
    return dict(row) if row else None


def link_for_openid(openid: str):
    with DB_LOCK:
        row = DB_CONN.execute(
            "SELECT l.user_id, l.openid, l.conversation_key, l.bound_at, u.username "
            "FROM wechat_links l JOIN users u ON u.id = l.user_id WHERE l.openid = ?", (openid,)
        ).fetchone()
    return dict(row) if row else None


def _current_owner_in_transaction(openid: str):
    """必须在 DB_LOCK 内调用：conversation_key 每次绑定重新生成，充当代次，不能仅凭 openid 认人。"""
    row = DB_CONN.execute("SELECT user_id, conversation_key FROM wechat_links WHERE openid = ?", (openid,)).fetchone()
    return (row["user_id"], row["conversation_key"]) if row else (None, None)


def _owner_matches_in_transaction(openid: str, target_user_id, binding_token) -> bool:
    """未绑定任务只允许发给仍未绑定的会话；已绑定任务只允许发给同账号同代次，绝不复用新绑定。"""
    current = _current_owner_in_transaction(openid)
    if target_user_id is None or binding_token is None:
        return target_user_id is None and binding_token is None and current == (None, None)
    return current == (target_user_id, binding_token)


def outbound_owner_matches(openid: str, target_user_id, binding_token) -> bool:
    """发送前即时校验目标；返回 False 的旧任务只能取消并清正文，不能重试或改投当前绑定。"""
    with DB_LOCK:
        return _owner_matches_in_transaction(openid, target_user_id, binding_token)


def challenge_for_user(user_id: int, now: datetime):
    """读取未过期挑战；顺手删除该用户已过期的一行，不把过期 ticket 交给前端或微信。"""
    with DB_LOCK:
        row = DB_CONN.execute(
            "SELECT user_id, scene_hash, ticket, expires_at, created_at FROM wechat_qr_challenges WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row and parse_iso(row["expires_at"]) <= now:
            DB_CONN.execute("DELETE FROM wechat_qr_challenges WHERE id = (SELECT id FROM wechat_qr_challenges WHERE user_id = ?)", (user_id,))
            DB_CONN.commit()
            return None
    return dict(row) if row else None


def save_challenge(user_id: int, scene_hash: str, ticket: str, expires_at: datetime, now: datetime) -> None:
    with DB_LOCK:
        try:
            DB_CONN.execute("DELETE FROM wechat_qr_challenges WHERE user_id = ?", (user_id,))
            DB_CONN.execute(
                "INSERT INTO wechat_qr_challenges(user_id, scene_hash, ticket, expires_at, created_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, scene_hash, ticket, isoformat(expires_at), isoformat(now)),
            )
            DB_CONN.commit()
        except Exception:
            DB_CONN.rollback()
            raise


def delete_challenges_for_user(user_id: int) -> None:
    with DB_LOCK:
        DB_CONN.execute("DELETE FROM wechat_qr_challenges WHERE user_id = ?", (user_id,))
        DB_CONN.commit()


def unbind_user(user_id: int, *, now: datetime = None) -> bool:
    """解绑同时撤销二维码，并让本代已领取/待处理任务失效、清正文；在途网络请求无法撤回，期间新绑定也不会接收旧结果。"""
    with DB_LOCK:
        try:
            link = DB_CONN.execute("SELECT conversation_key FROM wechat_links WHERE user_id = ?", (user_id,)).fetchone()
            cursor = DB_CONN.execute("DELETE FROM wechat_links WHERE user_id = ?", (user_id,))
            DB_CONN.execute("DELETE FROM wechat_qr_challenges WHERE user_id = ?", (user_id,))
            if link is not None:
                stamp = isoformat(now or now_utc())
                token = link["conversation_key"]
                # 包括已被 worker 领取的 processing/sending；之后 worker 的终态更新都限定旧状态，不能覆盖这里的取消结果。
                DB_CONN.execute(
                    "UPDATE wechat_inbound SET status = 'failed', error_code = 'unbound', content = NULL, processed_at = ? "
                    "WHERE target_user_id = ? AND binding_token = ? AND status IN ('pending', 'processing')",
                    (stamp, user_id, token),
                )
                DB_CONN.execute(
                    "UPDATE wechat_outbox SET status = 'failed', last_error = 'unbound', content = NULL "
                    "WHERE target_user_id = ? AND binding_token = ? AND status IN ('pending', 'sending')",
                    (user_id, token),
                )
            DB_CONN.commit()
            return cursor.rowcount > 0
        except Exception:
            DB_CONN.rollback()
            raise


def _finish_inbound_in_transaction(inbound_id: int, status: str, error_code: str, now: datetime, *, require_processing: bool = False) -> None:
    guard = " AND status = 'processing'" if require_processing else ""
    DB_CONN.execute(
        "UPDATE wechat_inbound SET status = ?, error_code = ?, content = NULL, processed_at = ? WHERE id = ?" + guard,
        (status, error_code[:80], isoformat(now), inbound_id),
    )


def _insert_outbox_in_transaction(dedupe_key: str, openid: str, content: str, now: datetime, next_attempt_at: datetime,
                                 target_user_id=None, binding_token=None) -> bool:
    cursor = DB_CONN.execute(
        "INSERT OR IGNORE INTO wechat_outbox(dedupe_key, openid, target_user_id, binding_token, content, next_attempt_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (dedupe_key, openid, target_user_id, binding_token, content, isoformat(next_attempt_at), isoformat(now)),
    )
    return cursor.rowcount > 0


def bind_from_event(dedupe_key: str, openid: str, scene: str, now: datetime):
    """扫码与去重同事务。返回 result、inbound_id（重复时为 None）、绑定账号信息；事务内不访问网络。"""
    with DB_LOCK:
        try:
            cursor = DB_CONN.execute(
                "INSERT OR IGNORE INTO wechat_inbound(dedupe_key, kind, openid, status, created_at) VALUES (?, 'event', ?, 'processing', ?)",
                (dedupe_key, openid, isoformat(now)),
            )
            if cursor.rowcount == 0:
                DB_CONN.commit()
                return {"result": "duplicate", "inbound_id": None}
            inbound_id = cursor.lastrowid
            challenge = DB_CONN.execute(
                "SELECT id, user_id, expires_at FROM wechat_qr_challenges WHERE scene_hash = ?", (hash_scene(scene),)
            ).fetchone()
            if challenge is None:
                _finish_inbound_in_transaction(inbound_id, "ignored", "invalid_qr", now)
                DB_CONN.commit()
                return {"result": "invalid_qr", "inbound_id": inbound_id}
            target_user_id = challenge["user_id"]
            if parse_iso(challenge["expires_at"]) <= now:
                DB_CONN.execute("DELETE FROM wechat_qr_challenges WHERE id = ?", (challenge["id"],))
                _finish_inbound_in_transaction(inbound_id, "ignored", "qr_expired", now)
                DB_CONN.commit()
                return {"result": "invalid_qr", "inbound_id": inbound_id}
            existing_openid = DB_CONN.execute(
                "SELECT user_id, conversation_key FROM wechat_links WHERE openid = ?", (openid,)
            ).fetchone()
            existing_user = DB_CONN.execute(
                "SELECT openid FROM wechat_links WHERE user_id = ?", (target_user_id,)
            ).fetchone()
            if existing_openid is not None:
                if existing_openid["user_id"] == target_user_id:
                    DB_CONN.execute("DELETE FROM wechat_qr_challenges WHERE user_id = ?", (target_user_id,))
                    _finish_inbound_in_transaction(inbound_id, "done", "already_bound", now)
                    result = "already_bound"
                else:
                    # 不消费挑战：这个微信属于别的账号，不应让拿着有效二维码的账号主人失去绑定机会。
                    _finish_inbound_in_transaction(inbound_id, "ignored", "openid_bound_other", now)
                    result = "openid_bound_other"
                DB_CONN.commit()
                return {"result": result, "inbound_id": inbound_id, "user_id": existing_openid["user_id"],
                        "conversation_key": existing_openid["conversation_key"]}
            if existing_user is not None:
                DB_CONN.execute("DELETE FROM wechat_qr_challenges WHERE user_id = ?", (target_user_id,))
                _finish_inbound_in_transaction(inbound_id, "ignored", "user_bound_other", now)
                DB_CONN.commit()
                return {"result": "user_bound_other", "inbound_id": inbound_id}
            user = DB_CONN.execute("SELECT username FROM users WHERE id = ?", (target_user_id,)).fetchone()
            if user is None:
                DB_CONN.execute("DELETE FROM wechat_qr_challenges WHERE id = ?", (challenge["id"],))
                _finish_inbound_in_transaction(inbound_id, "ignored", "user_missing", now)
                DB_CONN.commit()
                return {"result": "invalid_qr", "inbound_id": inbound_id}
            conversation_key = "dear-wechat-" + str(uuid.uuid4())
            DB_CONN.execute(
                "INSERT INTO wechat_links(user_id, openid, conversation_key, bound_at) VALUES (?, ?, ?, ?)",
                (target_user_id, openid, conversation_key, isoformat(now)),
            )
            DB_CONN.execute("DELETE FROM wechat_qr_challenges WHERE user_id = ?", (target_user_id,))
            _finish_inbound_in_transaction(inbound_id, "done", "", now)
            DB_CONN.commit()
            return {
                "result": "bound", "inbound_id": inbound_id, "user_id": target_user_id,
                "username": user["username"], "openid": openid, "conversation_key": conversation_key,
            }
        except Exception:
            DB_CONN.rollback()
            raise


def accept_text(dedupe_key: str, openid: str, content: str, now: datetime) -> bool:
    """受理即固定归属：之后解绑、改绑或换账号，都不改变这条文字只属于当时绑定的账号（未绑定则不属于任何账号）。"""
    with DB_LOCK:
        target_user_id, binding_token = _current_owner_in_transaction(openid)
        cursor = DB_CONN.execute(
            "INSERT OR IGNORE INTO wechat_inbound(dedupe_key, kind, openid, target_user_id, binding_token, content, status, created_at) VALUES (?, 'text', ?, ?, ?, ?, 'pending', ?)",
            (dedupe_key, openid, target_user_id, binding_token, content, isoformat(now)),
        )
        DB_CONN.commit()
        return cursor.rowcount > 0


def accept_automatic_reply(dedupe_key: str, kind: str, openid: str, messages: list, now: datetime, error_code: str) -> bool:
    """对无需模型的事件/不支持类型，原子登记并排入固定提示。重复回调不产生第二条提示。"""
    if kind not in {"event", "unsupported"}:
        raise ValueError("kind 只允许 event 或 unsupported")
    if not isinstance(messages, (list, tuple)) or not messages:
        raise ValueError("至少需要一条提示")
    with DB_LOCK:
        try:
            cursor = DB_CONN.execute(
                "INSERT OR IGNORE INTO wechat_inbound(dedupe_key, kind, openid, status, error_code, created_at, processed_at) VALUES (?, ?, ?, 'ignored', ?, ?, ?)",
                (dedupe_key, kind, openid, error_code[:80], isoformat(now), isoformat(now)),
            )
            if cursor.rowcount == 0:
                DB_CONN.commit()
                return False
            inbound_id = cursor.lastrowid
            target_user_id, binding_token = _current_owner_in_transaction(openid)
            for index, text in enumerate(messages):
                _insert_outbox_in_transaction(f"auto:{inbound_id}:{index}", openid, text, now, now,
                                              target_user_id=target_user_id, binding_token=binding_token)
            DB_CONN.commit()
            return True
        except Exception:
            DB_CONN.rollback()
            raise


def record_ignored_event(dedupe_key: str, openid: str, error_code: str, now: datetime) -> bool:
    with DB_LOCK:
        cursor = DB_CONN.execute(
            "INSERT OR IGNORE INTO wechat_inbound(dedupe_key, kind, openid, status, error_code, created_at, processed_at) VALUES (?, 'event', ?, 'ignored', ?, ?, ?)",
            (dedupe_key, openid, error_code[:80], isoformat(now), isoformat(now)),
        )
        DB_CONN.commit()
        return cursor.rowcount > 0


def claim_inbound():
    with DB_LOCK:
        row = DB_CONN.execute(
            "SELECT id, openid, target_user_id, binding_token, content FROM wechat_inbound WHERE status = 'pending' AND kind = 'text' ORDER BY id LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        cursor = DB_CONN.execute("UPDATE wechat_inbound SET status = 'processing' WHERE id = ? AND status = 'pending'", (row["id"],))
        DB_CONN.commit()
        if cursor.rowcount != 1:
            return None
        return dict(row)


def finish_inbound(inbound_id: int, status: str, error_code: str, now: datetime) -> None:
    if status not in {"done", "failed"}:
        raise ValueError("非法入站终态")
    with DB_LOCK:
        _finish_inbound_in_transaction(inbound_id, status, error_code, now, require_processing=True)
        DB_CONN.commit()


def enqueue_outbox_many(items: list, now: datetime, next_attempt_at: datetime = None) -> int:
    if not isinstance(items, list):
        raise ValueError("items 必须是列表")
    next_at = next_attempt_at or now
    inserted = 0
    with DB_LOCK:
        try:
            for item in items:
                inserted += int(_insert_outbox_in_transaction(item["dedupe_key"], item["openid"], item["content"], now, next_at))
            DB_CONN.commit()
            return inserted
        except Exception:
            DB_CONN.rollback()
            raise


def enqueue_outbox_current(items: list, now: datetime, next_attempt_at: datetime = None) -> int:
    """事务性通知按排入当时的绑定定目标（用于扫码提示/订阅回访）；不能用它转发已经拿到模型结果的上一条入站回复。"""
    if not isinstance(items, list):
        raise ValueError("items 必须是列表")
    next_at = next_attempt_at or now
    inserted = 0
    with DB_LOCK:
        try:
            for item in items:
                target_user_id, binding_token = _current_owner_in_transaction(item["openid"])
                inserted += int(_insert_outbox_in_transaction(
                    item["dedupe_key"], item["openid"], item["content"], now, next_at,
                    target_user_id=target_user_id, binding_token=binding_token,
                ))
            DB_CONN.commit()
            return inserted
        except Exception:
            DB_CONN.rollback()
            raise


def enqueue_outbox_for_owner(items: list, now: datetime, *, owner_user_id, binding_token, next_attempt_at: datetime = None):
    """仅当 openid 当前绑定仍等于受理时的账号和代次才入队；不匹配返回 None，绝不把旧回复改投新账号。"""
    if not isinstance(items, list):
        raise ValueError("items 必须是列表")
    next_at = next_attempt_at or now
    with DB_LOCK:
        try:
            if not all(_owner_matches_in_transaction(item["openid"], owner_user_id, binding_token) for item in items):
                return None
            inserted = 0
            for item in items:
                inserted += int(_insert_outbox_in_transaction(
                    item["dedupe_key"], item["openid"], item["content"], now, next_at,
                    target_user_id=owner_user_id, binding_token=binding_token,
                ))
            DB_CONN.commit()
            return inserted
        except Exception:
            DB_CONN.rollback()
            raise


def claim_outbox(now: datetime):
    with DB_LOCK:
        row = DB_CONN.execute(
            "SELECT id, openid, target_user_id, binding_token, content, attempts FROM wechat_outbox WHERE status = 'pending' AND next_attempt_at <= ? ORDER BY id LIMIT 1",
            (isoformat(now),),
        ).fetchone()
        if row is None:
            return None
        cursor = DB_CONN.execute(
            "UPDATE wechat_outbox SET status = 'sending', attempts = attempts + 1 WHERE id = ? AND status = 'pending'",
            (row["id"],),
        )
        DB_CONN.commit()
        if cursor.rowcount != 1:
            return None
        result = dict(row)
        result["attempts"] += 1
        return result


def finish_outbox(outbox_id: int, status: str, error_code: str, now: datetime, next_attempt_at: datetime = None) -> None:
    if status not in {"sent", "failed", "pending"}:
        raise ValueError("非法出站状态")
    with DB_LOCK:
        if status == "sent":
            DB_CONN.execute(
                "UPDATE wechat_outbox SET status = 'sent', content = NULL, last_error = '', sent_at = ? WHERE id = ? AND status = 'sending'",
                (isoformat(now), outbox_id),
            )
        elif status == "failed":
            DB_CONN.execute(
                "UPDATE wechat_outbox SET status = 'failed', content = NULL, last_error = ? WHERE id = ? AND status = 'sending'",
                (error_code[:80], outbox_id),
            )
        else:
            if next_attempt_at is None:
                raise ValueError("重试必须提供 next_attempt_at")
            DB_CONN.execute(
                "UPDATE wechat_outbox SET status = 'pending', last_error = ?, next_attempt_at = ? WHERE id = ? AND status = 'sending'",
                (error_code[:80], isoformat(next_attempt_at), outbox_id),
            )
        DB_CONN.commit()


def prune_wechat_runtime(now: datetime) -> dict:
    """清理的是微信临时队列，不是用户聊天历史；保留天数只控制传输重试和排重所需的最短期。"""
    pending_cutoff = isoformat(now - timedelta(hours=PENDING_MAX_HOURS))
    inbound_cutoff = isoformat(now - timedelta(days=INBOUND_RETENTION_DAYS))
    outbox_cutoff = isoformat(now - timedelta(hours=OUTBOX_RETENTION_HOURS))
    current = isoformat(now)
    counts = {"inbound_expired": 0, "inbound_deleted": 0, "outbox_expired": 0, "outbox_deleted": 0, "challenges_deleted": 0}
    with DB_LOCK:
        try:
            cursor = DB_CONN.execute(
                "UPDATE wechat_inbound SET content = NULL, status = 'failed', error_code = 'expired', processed_at = ? "
                "WHERE status IN ('pending', 'processing') AND created_at <= ?", (current, pending_cutoff),
            )
            counts["inbound_expired"] = cursor.rowcount
            cursor = DB_CONN.execute(
                "UPDATE wechat_outbox SET content = NULL, status = 'failed', last_error = 'expired' "
                "WHERE status IN ('pending', 'sending') AND created_at <= ?", (pending_cutoff,),
            )
            counts["outbox_expired"] = cursor.rowcount
            cursor = DB_CONN.execute(
                "DELETE FROM wechat_inbound WHERE status IN ('done', 'failed', 'ignored') AND processed_at IS NOT NULL AND processed_at <= ?",
                (inbound_cutoff,),
            )
            counts["inbound_deleted"] = cursor.rowcount
            cursor = DB_CONN.execute(
                "DELETE FROM wechat_outbox WHERE (status = 'sent' AND sent_at <= ?) OR (status = 'failed' AND created_at <= ?)",
                (outbox_cutoff, outbox_cutoff),
            )
            counts["outbox_deleted"] = cursor.rowcount
            cursor = DB_CONN.execute("DELETE FROM wechat_qr_challenges WHERE expires_at <= ?", (current,))
            counts["challenges_deleted"] = cursor.rowcount
            DB_CONN.commit()
            return counts
        except Exception:
            DB_CONN.rollback()
            raise
