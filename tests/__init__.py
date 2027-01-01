"""
Dear 测试包的启动入口。

这个文件实现什么功能：在导入任何 backend 模块之前，把测试进程指向独立的临时 SQLite 文件并隔离外部配置。
它负责什么：设置 DEAR_DB_FILE、清理可能干扰默认行为的模型/后台/外部 API 环境变量、在进程退出时关闭测试连接并删除临时目录。
它不负责什么：不启动正式服务、不读取仓库 .env、不执行任何真实模型或外部 API 调用，也不修改仓库里的 dear.db。
对外暴露什么：无（仅利用包初始化时机完成隔离）。
依赖哪些关键模块：atexit、os、shutil、tempfile；退出清理时延迟导入 backend.db。
"""

import atexit
import os
import shutil
import tempfile

# 为什么必须在导入 backend 之前设置：backend.constants 会立即读取 DEAR_DB_FILE，backend.db 会立即打开数据库连接，之后改环境变量已经来不及。
_TEST_TMP_DIR = tempfile.mkdtemp(prefix="dear-tests-")
os.environ["DEAR_DB_FILE"] = os.path.join(_TEST_TMP_DIR, "dear-test.db")
for _isolated_key in (
    "DEAR_AGENT_CORE_VERSION",
    "CHAT_API_BASE_URL",
    "CHAT_API_ROLE",
    "API_URL",
    "API_KEY",
    "MODEL_NAME",
    "ADMIN_USERNAME",
    "ADMIN_PASSWORD",
    "COOKIE_SECURE",
    "WECHAT_APP_ID",
    "WECHAT_APP_SECRET",
    "WECHAT_TOKEN",
    "WECHAT_ENCODING_AES_KEY",
    "WECHAT_ENCRYPT_MODE",
    "WECHAT_ORIGINAL_ID",
    "WECHAT_API_BASE_URL",
    "WECHAT_QR_IMAGE_BASE_URL",
    "WECHAT_QR_TTL_SECONDS",
    "PORTAL_ALLOWED_ORIGINS",
    "DEAR_ENV",
    "DEAR_HTTP_MAX_WORKERS",
    "DEAR_SHUTDOWN_GRACE_SECONDS",
):
    os.environ.pop(_isolated_key, None)


def _cleanup_test_database():
    try:
        from backend.db import DB_CONN

        DB_CONN.close()
    except Exception:
        pass
    # Windows 下只有连接关闭后才能删除 SQLite 文件，因此清理放在 atexit，且仅在确认是本次测试创建的临时目录内删除。
    shutil.rmtree(_TEST_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup_test_database)
