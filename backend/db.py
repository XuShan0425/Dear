"""
这个文件实现什么功能：管理 Dear 的 SQLite 连接、基础时间工具与表结构初始化。
它负责什么：创建数据库连接、初始化用户/会话/管理员/对话记忆/风险事件相关表、提供统一的 UTC 时间辅助函数。
它不负责什么：不处理 HTTP 路由、不做鉴权决策、不拼装后台页面数据，也不实现具体的对话存取逻辑（见 conversation_store.py）。
对外暴露什么：DB_CONN、DB_LOCK、init_db、cleanup_expired_sessions、now_utc、isoformat、parse_iso。
依赖哪些关键模块：sqlite3、threading、backend.constants。
"""

import sqlite3
import threading
from datetime import datetime, timezone

from backend.constants import DB_FILE

#下面代码实现的功能：初始化数据库连接与线程锁
DB_LOCK = threading.Lock()
DB_CONN = sqlite3.connect(DB_FILE, check_same_thread=False)
DB_CONN.row_factory = sqlite3.Row


#下面代码实现的功能：获取 UTC 当前时间
def now_utc() -> datetime:
    return datetime.now(timezone.utc)


#下面代码实现的功能：格式化时间为 ISO 文本
def isoformat(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


#下面代码实现的功能：解析 ISO 时间文本
def parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


#下面代码实现的功能：创建用户、会话、管理员、对话记忆与风险事件表结构
def init_db() -> None:
    with DB_LOCK:
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_hash TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
            """
        )
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS admin_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS admin_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                token_hash TEXT NOT NULL UNIQUE,
                admin_user_id INTEGER NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(admin_user_id) REFERENCES admin_users(id)
            )
            """
        )
        # 为什么新增 conversation_key：同一个用户可在不同设备/浏览器持有不同的客户端会话 ID，用 (user_id, conversation_key) 唯一约束把服务端记忆锚定到具体会话，不信任客户端传来的历史作为长期记忆。
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                conversation_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(user_id, conversation_key),
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
            """
        )
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(conversation_id) REFERENCES conversations(id)
            )
            """
        )
        # 为什么风险事件单独落表且只存摘要：后台需要知道“谁在什么时候需要跟进”，但不能因此把完整隐私对话暴露给后台列表；categories 用 JSON 数组文本保存，便于展示与后续统计。
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS risk_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                conversation_id INTEGER,
                message_id INTEGER,
                level TEXT NOT NULL DEFAULT 'high',
                categories TEXT NOT NULL,
                excerpt TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open', 'acknowledged')),
                created_at TEXT NOT NULL,
                acknowledged_at TEXT,
                acknowledged_by TEXT,
                FOREIGN KEY(user_id) REFERENCES users(id),
                FOREIGN KEY(conversation_id) REFERENCES conversations(id),
                FOREIGN KEY(message_id) REFERENCES messages(id)
            )
            """
        )
        DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at)")
        DB_CONN.execute(
            "CREATE INDEX IF NOT EXISTS idx_admin_sessions_expires_at ON admin_sessions(expires_at)"
        )
        DB_CONN.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversations_user_updated ON conversations(user_id, updated_at)"
        )
        DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_messages_conversation_id ON messages(conversation_id, id)")
        DB_CONN.execute(
            "CREATE INDEX IF NOT EXISTS idx_risk_events_status_created ON risk_events(status, created_at)"
        )
        DB_CONN.execute(
            "CREATE INDEX IF NOT EXISTS idx_risk_events_user_created ON risk_events(user_id, created_at)"
        )
        # 为什么微信表单独设计：绑定是账号与 OpenID 的稳定关系，二维码挑战是一次性短期能力，入站/出站队列负责限时临时处理；它们都不应混进聊天正文或后台用户表。
        # 一用户一活跃绑定由 user_id 主键保证，一 OpenID 只能对应一个账号由 UNIQUE(openid) 保证；解绑后客服历史不会自动消失，详见隐私策略。
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS wechat_links (
                user_id INTEGER PRIMARY KEY,
                openid TEXT NOT NULL UNIQUE,
                conversation_key TEXT NOT NULL UNIQUE,
                bound_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
            """
        )
        # 只存场景值 SHA-256 与 ticket：扫码场景值相当于一次性绑定凭证，不能把原始值留在库里。ticket 用来向微信换取官方二维码图片。
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS wechat_qr_challenges (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL UNIQUE,
                scene_hash TEXT NOT NULL UNIQUE,
                ticket TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
            """
        )
        # 入站去重记录保留短期路由元数据；正文只在待处理/处理中短暂存在，进入终态立即清空，防止队列变成第二份无限期聊天备份。
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS wechat_inbound (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dedupe_key TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL CHECK(kind IN ('text', 'event', 'unsupported')),
                openid TEXT NOT NULL,
                -- 持久化受理时的账号和绑定代次；解绑/重绑后旧任务不能把上一个账号的正文交给新账号。NULL/NULL 仅表示受理时未绑定。
                target_user_id INTEGER,
                binding_token TEXT,
                content TEXT,
                status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'processing', 'done', 'failed', 'ignored')),
                error_code TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                processed_at TEXT
            )
            """
        )
        # 出站回复同样按限时任务处理：幂等键避免同一条微信重试生成重复回复，终态清空正文；attempts 由领取任务时递增，网络失败才允许指数退避重试。
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS wechat_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dedupe_key TEXT NOT NULL UNIQUE,
                openid TEXT NOT NULL,
                -- 出站同样固定目标账号与当次绑定（links.conversation_key 每次绑定唯一）；发送前必须仍匹配。
                target_user_id INTEGER,
                binding_token TEXT,
                content TEXT,
                status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'sending', 'sent', 'failed')),
                attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt_at TEXT NOT NULL,
                last_error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                sent_at TEXT
            )
            """
        )
        DB_CONN.execute("CREATE INDEX IF NOT EXISTS idx_wechat_qr_expires_at ON wechat_qr_challenges(expires_at)")
        DB_CONN.execute(
            "CREATE INDEX IF NOT EXISTS idx_wechat_inbound_status_created ON wechat_inbound(status, created_at)"
        )
        DB_CONN.execute(
            "CREATE INDEX IF NOT EXISTS idx_wechat_outbox_status_next ON wechat_outbox(status, next_attempt_at)"
        )
        # 为什么用独立版本标记而不是“两列是否存在”判断升级：开发中的旧构建可能只补过列、没清扫遗留任务。
        # 首次运行包含归属隔离的版本时，无论列是否已在，都必须先隔离当时归属不明的活动行；标记与清扫同一事务提交。
        # 后续启动只凭标记跳过，新版本真正的未绑定任务（NULL/NULL）才不会被误伤。
        DB_CONN.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                name TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        DB_CONN.commit()
        migration_stamp = isoformat(now_utc())
        ownership_migration = 'wechat_queue_ownership_v1'
        try:
            # 显式事务也覆盖 ALTER TABLE：补列、隔离、写标记要么全部生效，要么全部回滚。
            DB_CONN.execute('BEGIN IMMEDIATE')
            for table in ('wechat_inbound', 'wechat_outbox'):
                columns = {row['name'] for row in DB_CONN.execute(f'PRAGMA table_info({table})')}
                if 'target_user_id' not in columns:
                    DB_CONN.execute(f'ALTER TABLE {table} ADD COLUMN target_user_id INTEGER')
                if 'binding_token' not in columns:
                    DB_CONN.execute(f'ALTER TABLE {table} ADD COLUMN binding_token TEXT')
            applied = DB_CONN.execute(
                'SELECT 1 FROM schema_migrations WHERE name = ?', (ownership_migration,)
            ).fetchone()
            if applied is None:
                # 旧版本只按 OpenID 排队，没有账号/绑定代次快照，无法安全判断旧待办该发给谁。
                # fail-closed：终止当时所有归属不明的活动任务并清空正文，记 legacy_unowned。
                DB_CONN.execute(
                    "UPDATE wechat_inbound SET status = 'failed', error_code = 'legacy_unowned', content = NULL, processed_at = ? "
                    "WHERE target_user_id IS NULL AND binding_token IS NULL AND status IN ('pending', 'processing')",
                    (migration_stamp,),
                )
                DB_CONN.execute(
                    "UPDATE wechat_outbox SET status = 'failed', last_error = 'legacy_unowned', content = NULL "
                    "WHERE target_user_id IS NULL AND binding_token IS NULL AND status IN ('pending', 'sending')"
                )
                DB_CONN.execute(
                    'INSERT INTO schema_migrations(name, applied_at) VALUES (?, ?)',
                    (ownership_migration, migration_stamp),
                )
            DB_CONN.commit()
        except Exception:
            DB_CONN.rollback()
            raise


#下面代码实现的功能：清理过期会话
def cleanup_expired_sessions() -> None:
    with DB_LOCK:
        DB_CONN.execute("DELETE FROM sessions WHERE expires_at <= ?", (isoformat(now_utc()),))
        DB_CONN.commit()
