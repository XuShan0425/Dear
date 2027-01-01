"""
这个文件实现什么功能：定义 Dear 服务端的全局常量、关键文件路径与默认配置。
它负责什么：集中维护前端静态文件路径、数据库路径、Cookie 名称、会话时长、输入边界等共享常量。
它不负责什么：不处理环境变量加载流程、不执行数据库读写、不处理业务逻辑。
对外暴露什么：ROOT_DIR、INDEX_FILE、ADMIN_INDEX_FILE、ENV_FILE、DB_FILE、输入长度上限、风险事件窗口等常量。
依赖哪些关键模块：os、pathlib。
"""

import os
from pathlib import Path

#下面代码实现的功能：定义服务端全局常量配置
ROOT_DIR = Path(__file__).resolve().parent.parent
# 正式官网已整合《夜航》，统一从 docs 发布；根目录旧 index.html 仅作历史快照保留，不再作为入口。
INDEX_FILE = ROOT_DIR / "docs" / "index.html"
ADMIN_INDEX_FILE = ROOT_DIR / "admin.html"
ENV_FILE = ROOT_DIR / ".env"
# 为什么允许用环境变量覆盖数据库路径：线上可以把数据库放到独立数据盘，自动化测试可以指向临时文件，避免污染真实 dear.db。
_DB_FILE_OVERRIDE = os.getenv("DEAR_DB_FILE", "").strip()
DB_FILE = Path(_DB_FILE_OVERRIDE) if _DB_FILE_OVERRIDE else ROOT_DIR / "dear.db"
MAX_HISTORY_ITEMS = 20
MAX_MESSAGE_CHARS = 4000
MAX_HISTORY_ITEM_CHARS = MAX_MESSAGE_CHARS
# 为什么限制请求体：聊天历史与消息都来自客户端，不设上限会让单次请求占用过多内存与上游 token。
# 为什么不是 64 KiB：首轮可能迁移 20 条、每条 4000 字符的旧缓存，多字节字符与 JSON 转义会放大体积；
# 上限必须能容纳所有按字段规则本应合法的请求，512 KiB 才能避免把正常迁移误判为超大请求。
MAX_REQUEST_BODY_BYTES = 512 * 1024
MAX_CONVERSATION_KEY_CHARS = 128
RISK_EVENT_DEDUPE_MINUTES = 10
RISK_EXCERPT_MAX_CHARS = 80
RISK_EVENTS_DEFAULT_LIMIT = 50
RISK_EVENTS_MAX_LIMIT = 200
SESSION_COOKIE_NAME = "xiaomo_session"
ADMIN_SESSION_COOKIE_NAME = "dear_admin_session"
SESSION_TTL_HOURS = 24 * 7
ADMIN_SESSION_TTL_HOURS = 12
PBKDF2_ITERATIONS = 200_000
