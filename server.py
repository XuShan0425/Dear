#!/usr/bin/env python3
"""
这个文件实现什么功能：启动 Dear 的可部署服务器后端入口。
它负责什么：先从项目根目录的 .env 注入环境变量，校验监听/生产安全配置，再初始化数据库、管理员账号与过期会话清理；以有界工作线程启动 HTTP，并在 SIGTERM/SIGINT 下先停收新请求、等待在途处理收尾。
它不负责什么：不定义业务路由、不直接处理聊天或后台查询逻辑、不终止 TLS、不启动微信公众号回调或 OpenClaw 扫码进程；微信通道由独立的 OpenClaw Gateway 负责。
对外暴露什么：可直接执行的服务入口 main()；HOST/PORT、DEAR_ENV、DEAR_HTTP_MAX_WORKERS、DEAR_SHUTDOWN_GRACE_SECONDS 等配置由环境变量决定。
依赖哪些关键模块：backend.env_utils、backend.server_config、backend.http_runtime、backend.admin_auth、backend.db、backend.http_handler。
"""
import sys
from pathlib import Path

from backend.env_utils import load_env

# 为什么在这里单独计算路径：backend.constants 在导入时就会读取 DEAR_DB_FILE / DEAR_AGENT_CORE_VERSION，若先导入它再 load_env，.env 中的这些新变量会来不及生效。
ENV_FILE = Path(__file__).resolve().parent / ".env"


#下面代码实现的功能：启动 VPS 版服务端程序

def main():
    # 为什么在函数内延迟导入业务模块：确保 .env 在 backend.constants 等模块首次导入前已经写入 os.environ；直接运行与 import server 后调用 main() 都遵循同一顺序。
    load_env(ENV_FILE)
    from backend.server_config import ServerConfigError, load_server_settings

    try:
        settings = load_server_settings()
    except ServerConfigError as exc:
        # 为什么直接退出而不是带危险默认值继续：生产配置错误可能导致示例管理员密码或 Secure Cookie 缺失直接暴露在公网。
        print("Dear 拒绝启动：", file=sys.stderr)
        for message in exc.errors:
            print("- " + message, file=sys.stderr)
        raise SystemExit(2)
    for message in settings.warnings:
        print("Dear warning: " + message)

    # 为什么在配置校验之后才导入运行时/数据层：backend.db 在导入时会打开 SQLite 文件；被拒绝的配置不应在磁盘留下数据库，也不应开始业务初始化。
    from backend.http_runtime import DearHTTPServer, install_shutdown_handlers, restore_shutdown_handlers
    from backend.admin_auth import ensure_admin_user_from_env
    from backend.db import cleanup_expired_sessions, init_db
    from backend.http_handler import XiaoMoHandler

    init_db()
    ensure_admin_user_from_env()
    cleanup_expired_sessions()

    server = None
    previous_handlers = {}
    try:
        server = DearHTTPServer((settings.host, settings.port), XiaoMoHandler, max_workers=settings.http_max_workers)
        previous_handlers = install_shutdown_handlers(server)
        print(f"XiaoMo server running at http://{settings.host}:{settings.port}")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if server is not None:
                # 先停收新连接、再等已进入线程池的请求写完响应；OpenClaw Gateway 独立运行，不随 Dear 的进程启停。
                server.server_close()
        finally:
            # 即使收尾抛出异常也恢复进程原信号处理器，避免嵌入其他入口时遗留全局状态。
            restore_shutdown_handlers(previous_handlers)


#下面代码实现的功能：脚本入口
if __name__ == "__main__":
    main()
