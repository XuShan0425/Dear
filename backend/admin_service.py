"""
这个文件实现什么功能：聚合后台管理台需要的运营数据与管理动作。
它负责什么：统计用户与会话概览、输出后台页面所需列表数据、汇总并跟进高风险事件、读取 OpenClaw 微信通道的只读就绪状态、执行按用户下线全部设备。
它不负责什么：不处理后台登录态、不渲染 HTML、不直接调用上游模型接口、不向后台返回完整对话正文。
对外暴露什么：build_admin_dashboard_payload、list_admin_users、list_active_user_sessions、logout_all_sessions_for_user、list_admin_risk_events、acknowledge_admin_risk_event。
依赖哪些关键模块：backend.agent_core、backend.auth、backend.db、backend.conversation_store、backend.constants、os。
"""

import os
from datetime import timedelta

from backend.agent_core import AGENT_CORE_LAYERS, AGENT_CORE_VERSION
from backend.agent.sanitize import clean_text
from backend.auth import remove_all_sessions_by_user
from backend.constants import RISK_EVENTS_DEFAULT_LIMIT
from backend.conversation_store import (
    acknowledge_risk_event,
    list_risk_events,
    summarize_risk_events,
)
from backend.db import DB_CONN, DB_LOCK, cleanup_expired_sessions, isoformat, now_utc
from backend.openclaw_status import inspect_openclaw_runtime


#下面代码实现的功能：查询后台用户总览列表
def _fetch_user_rows():
    current_time = isoformat(now_utc())
    with DB_LOCK:
        rows = DB_CONN.execute(
            """
            SELECT
                users.id,
                users.username,
                users.created_at,
                COUNT(sessions.id) AS active_session_count,
                MAX(sessions.created_at) AS latest_session_created_at,
                MAX(sessions.expires_at) AS latest_session_expires_at
            FROM users
            LEFT JOIN sessions
                ON sessions.user_id = users.id
                AND sessions.expires_at > ?
            GROUP BY users.id
            ORDER BY users.created_at DESC, users.id DESC
            """,
            (current_time,),
        ).fetchall()

    return [
        {
            "id": int(row["id"]),
            "username": row["username"],
            "created_at": row["created_at"],
            "active_session_count": int(row["active_session_count"] or 0),
            "latest_session_created_at": row["latest_session_created_at"],
            "latest_session_expires_at": row["latest_session_expires_at"],
        }
        for row in rows
    ]


#下面代码实现的功能：查询当前活跃会话列表（不返回敏感 token）
def list_active_user_sessions(limit: int = 200):
    cleanup_expired_sessions()
    current_time = isoformat(now_utc())
    with DB_LOCK:
        rows = DB_CONN.execute(
            """
            SELECT
                sessions.id,
                users.id AS user_id,
                users.username,
                sessions.created_at,
                sessions.expires_at
            FROM sessions
            JOIN users ON users.id = sessions.user_id
            WHERE sessions.expires_at > ?
            ORDER BY sessions.expires_at ASC, sessions.created_at DESC
            LIMIT ?
            """,
            (current_time, limit),
        ).fetchall()

    return {
        "sessions": [
            {
                "id": int(row["id"]),
                "user_id": int(row["user_id"]),
                "username": row["username"],
                "created_at": row["created_at"],
                "expires_at": row["expires_at"],
            }
            for row in rows
        ]
    }


#下面代码实现的功能：返回后台用户列表
def list_admin_users():
    cleanup_expired_sessions()
    return {"users": _fetch_user_rows()}


#下面代码实现的功能：汇总后台概览面板所需数据
def build_admin_dashboard_payload():
    cleanup_expired_sessions()
    user_rows = _fetch_user_rows()
    current_dt = now_utc()
    current_iso = isoformat(current_dt)
    next_day_iso = isoformat(current_dt + timedelta(hours=24))
    session_payload = list_active_user_sessions(limit=8)["sessions"]

    with DB_LOCK:
        new_users_7d = int(
            DB_CONN.execute(
                "SELECT COUNT(*) FROM users WHERE created_at >= ?",
                (isoformat(current_dt - timedelta(days=7)),),
            ).fetchone()[0]
        )
        active_session_count = int(
            DB_CONN.execute(
                "SELECT COUNT(*) FROM sessions WHERE expires_at > ?",
                (current_iso,),
            ).fetchone()[0]
        )
        expiring_session_count = int(
            DB_CONN.execute(
                """
                SELECT COUNT(*)
                FROM sessions
                WHERE expires_at > ? AND expires_at <= ?
                """,
                (current_iso, next_day_iso),
            ).fetchone()[0]
        )

    risk_summary = summarize_risk_events()
    recent_risk_events = list_risk_events(limit=5)
    if risk_summary["open_count"] > 0:
        risk_message = "有新的高风险表达等待跟进，请先查看事件摘要并线下确认用户安全；关键词初筛不等同于专业风险评估。"
    else:
        risk_message = "当前没有待跟进的高风险事件；筛查只覆盖明确危险表达，不能替代对用户的关心。"

    return {
        "summary": {
            "total_users": len(user_rows),
            "active_sessions": active_session_count,
            "weekly_new_users": new_users_7d,
            "expiring_sessions_24h": expiring_session_count,
            "users_with_active_sessions": sum(
                1 for row in user_rows if row["active_session_count"] > 0
            ),
        },
        "system": {
            "server_time": current_iso,
            "api_configured": all(
                [
                    os.getenv("API_URL", "").strip(),
                    os.getenv("API_KEY", "").strip(),
                    os.getenv("MODEL_NAME", "").strip(),
                ]
            ),
            "cookie_secure": str(os.getenv("COOKIE_SECURE", "false")).strip().lower() == "true",
            "session_ttl_hours": int(os.getenv("SESSION_TTL_HOURS", "168")),
            "admin_username": os.getenv("ADMIN_USERNAME", "").strip(),
            "admin_session_ttl_hours": int(os.getenv("ADMIN_SESSION_TTL_HOURS", "12")),
        },
        "agent_core": {
            "version": AGENT_CORE_VERSION,
            "layers": AGENT_CORE_LAYERS,
        },
        # 为什么只放只读快照：后台用来判断“是否需要部署者处理 Gateway/插件”，不能把检测到命令谎报为微信在线。
        "openclaw": inspect_openclaw_runtime(),
        "recent_users": user_rows[:5],
        "expiring_sessions": session_payload,
        "risk_monitoring": {
            "status": "active",
            "title": "风险巡检",
            "message": risk_message,
            "open_count": risk_summary["open_count"],
            "acknowledged_count": risk_summary["acknowledged_count"],
            "total_count": risk_summary["total_count"],
            "high_last_7d": risk_summary["high_last_7d"],
            "recent_events": recent_risk_events,
        },
    }


#下面代码实现的功能：后台列出风险事件，附带待跟进/已跟进/近 7 天统计
def list_admin_risk_events(status="", limit=None):
    normalized_status = clean_text(status).lower() if isinstance(status, str) else ""
    if normalized_status not in {"open", "acknowledged"}:
        normalized_status = ""
    try:
        normalized_limit = int(limit) if limit not in (None, "") else RISK_EVENTS_DEFAULT_LIMIT
    except (TypeError, ValueError):
        normalized_limit = RISK_EVENTS_DEFAULT_LIMIT
    return {
        "events": list_risk_events(status=normalized_status or None, limit=normalized_limit),
        "summary": summarize_risk_events(),
        "filter": normalized_status or "all",
    }


#下面代码实现的功能：后台管理员把风险事件标记为已跟进（幂等，不删除原始事件）
def acknowledge_admin_risk_event(event_id, admin):
    try:
        normalized_id = int(event_id)
    except (TypeError, ValueError):
        return None, "event_id 不合法", 400
    if normalized_id <= 0:
        return None, "event_id 不合法", 400
    actor = ""
    if isinstance(admin, dict):
        actor = str(admin.get("username", "")).strip()
    event = acknowledge_risk_event(normalized_id, actor)
    if event is None:
        return None, "风险事件不存在", 404
    return {"event": event, "summary": summarize_risk_events()}, None, 200


#下面代码实现的功能：按用户下线全部设备，供后台危险操作使用
def logout_all_sessions_for_user(user_id: int):
    cleanup_expired_sessions()

    with DB_LOCK:
        user_row = DB_CONN.execute(
            "SELECT id, username FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        active_session_count = int(
            DB_CONN.execute(
                "SELECT COUNT(*) FROM sessions WHERE user_id = ?",
                (user_id,),
            ).fetchone()[0]
        )

    if not user_row:
        return None, "用户不存在", 404

    remove_all_sessions_by_user(int(user_row["id"]))
    return {
        "ok": True,
        "message": f"已下线 {user_row['username']} 的全部设备",
        "user": {
            "id": int(user_row["id"]),
            "username": user_row["username"],
            "cleared_sessions": active_session_count,
        },
    }, None, 200
