#!/usr/bin/env python3
"""
这个文件实现什么功能：以 production 配置启动真实 server.py 子进程，在本机模拟模型上验证生产启动、登录、两轮对话、后台巡检、在线备份和优雅停机。
它负责什么：用最小隔离环境与临时 SQLite 从外部 HTTP 和数据库文件验证运行时行为，确认错误 production 配置被拒绝且不创建数据库，并在结束后清理进程与临时文件。
它不负责什么：不连接真实模型、腾讯或 VPS，不验证 systemd/Caddy/TLS/防火墙/POSIX 权限，也不替代单元与 HTTP 集成测试。
对外暴露什么：命令行入口 main()；成功输出 PRODUCTION_SMOKE_OK checks=N 并退出 0，失败输出诊断并退出非零。
依赖哪些关键模块：标准库；tests.test_portal_http 的本机模拟模型；被启动的 server.py、deploy/database_backup.py 及其后端模块。
"""
from contextlib import closing
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 只为复用本机模拟模型。导入测试包会在父进程启用独立的临时数据库，子进程则显式使用本脚本自己的临时路径。
from tests.test_portal_http import FakeUpstream, PASSWORD, STATE

ADMIN_USERNAME = "dear_prod_admin"
ADMIN_PASSWORD = "ProdAdminOnly_9f2c!Smoke"
MODEL_NAME = "mock-production-model"
API_KEY = "local-production-smoke-key-not-real"
REPLY = "我在这儿，慢慢说。"


class SmokeFailure(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise SmokeFailure(message)


def free_local_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ApiClient:
    def __init__(self, base_url):
        self.base_url = base_url
        # 只访问本次冒烟明确写入的本机地址，不经过宿主代理环境。
        self.opener = build_opener(ProxyHandler({}))

    def request(self, method, path, payload=None, *, headers=None, timeout=12):
        merged = dict(headers or {})
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            merged["Content-Type"] = "application/json; charset=utf-8"
        request = Request(self.base_url + path, data=body, headers=merged, method=method)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                status, response_headers, content = response.status, response.headers, response.read()
        except HTTPError as error:
            try:
                status, response_headers, content = error.code, error.headers, error.read()
            finally:
                error.close()
        parsed = None
        if content:
            try:
                parsed = json.loads(content.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
        return status, response_headers, content, parsed


def wait_until(predicate, description, process, timeout=12.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        if process.poll() is not None:
            raise SmokeFailure(f"子进程提前退出（{process.returncode}），无法等待：{description}")
        time.sleep(0.05)
    raise SmokeFailure(f"等待超时：{description}")


def cookie_from(response_headers, name):
    values = response_headers.get_all("Set-Cookie") or []
    for raw in values:
        jar = SimpleCookie()
        jar.load(raw)
        if name in jar:
            return raw, jar[name].value
    raise SmokeFailure(f"响应缺少预期的 {name} Cookie")


def child_environment(db_path, port, upstream_url):
    # 不把宿主环境中的真实密钥传给子进程；同时显式写空可选能力变量，避免项目本地 .env 改变 production 冒烟范围。
    env = {key: os.environ[key] for key in (
        "PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "USERPROFILE",
        "SYSTEMDRIVE", "APPDATA", "LOCALAPPDATA", "PATHEXT",
    ) if key in os.environ}
    env.update({
        "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "DEAR_ENV": "production", "HOST": "127.0.0.1", "PORT": str(port), "COOKIE_SECURE": "true",
        "DEAR_DB_FILE": str(db_path), "DEAR_HTTP_MAX_WORKERS": "4", "DEAR_SHUTDOWN_GRACE_SECONDS": "3",
        "ADMIN_USERNAME": ADMIN_USERNAME, "ADMIN_PASSWORD": ADMIN_PASSWORD,
        "ADMIN_SESSION_TTL_HOURS": "12", "SESSION_TTL_HOURS": "168", "DEAR_AGENT_CORE_VERSION": "v1.1",
        "API_URL": upstream_url + "/v1", "API_KEY": API_KEY, "MODEL_NAME": MODEL_NAME,
        "CHAT_API_BASE_URL": "", "CHAT_API_ROLE": "", "PORTAL_ALLOWED_ORIGINS": "https://preview.example.test",
        # 旧公众号配置已停用；production 对任一 WECHAT_* 都会拒绝启动，冒烟不再注入。
        "OPENCLAW_STATE_DIR": str(Path(tempfile.gettempdir()) / "dear-production-smoke-no-openclaw"),
    })
    return env


def stop_process(process):
    if process.poll() is not None:
        return False
    try:
        if os.name == "nt":
            # server.py 已安装 SIGBREAK 优雅停机处理器；创建独立进程组以免信号扩散给当前终端。
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            process.send_signal(signal.SIGTERM)
        process.wait(timeout=12)
        return True
    except (OSError, subprocess.TimeoutExpired):
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        return False


def run_cli(*arguments):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    return subprocess.run(
        [sys.executable, str(ROOT / "deploy" / "database_backup.py"), *map(str, arguments)],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )


def read_counts(path):
    with closing(sqlite3.connect(str(path))) as database:
        users = database.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        messages = database.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        incidents = database.execute("SELECT COUNT(*) FROM risk_events").fetchone()[0]
        texts = database.execute("SELECT role, content FROM messages ORDER BY id").fetchall()
    return users, messages, incidents, texts


def run_smoke():
    print("Dear 生产后端本机冒烟（真实 server.py 子进程；仅模拟回环模型，不触达真实外部平台）")
    print(f"时间 UTC: {datetime.now(timezone.utc).isoformat(timespec='seconds')}; Python: {sys.version.split()[0]}; 平台: {os.name}")
    temp_dir = Path(tempfile.mkdtemp(prefix="dear-production-smoke-"))
    upstream = process = upstream_thread = None
    stdout_handle = stderr_handle = None
    checks = 0
    repo_db = ROOT / "dear.db"

    def snapshot(path):
        try:
            info = path.stat()
            return (info.st_size, info.st_mtime_ns)
        except FileNotFoundError:
            return None

    def check(condition, label):
        nonlocal checks
        require(condition, label)
        checks += 1
        print(f"[PASS {checks:02d}] {label}", flush=True)

    try:
        repo_before = snapshot(repo_db)
        db_path = temp_dir / "var-data" / "dear.db"
        db_path.parent.mkdir(mode=0o700)
        backup_dir = temp_dir / "backups"
        app_port = free_local_port()
        base_url = f"http://127.0.0.1:{app_port}"
        STATE.reset()
        upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstream)
        upstream.daemon_threads = True
        upstream_thread = threading.Thread(target=upstream.serve_forever, name="production-smoke-model", daemon=True)
        upstream_thread.start()
        upstream_url = f"http://127.0.0.1:{upstream.server_address[1]}"
        env = child_environment(db_path, app_port, upstream_url)
        server_path = str(ROOT / "server.py")

        # 使用模板里的示例值启动；真实入口应在初始化数据库/绑定端口之前拒绝，而不是带弱凭据继续运行。
        bad_env = dict(env, ADMIN_PASSWORD="change_me_now", API_KEY="sk-xxxxxxxxxxxxxxxxxxxxxxxx", MODEL_NAME="REPLACE_WITH_YOUR_MODEL_NAME")
        refused = subprocess.run([sys.executable, server_path], cwd=str(ROOT), env=bad_env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
        check(refused.returncode == 2 and "Dear 拒绝启动" in refused.stderr and all(key in refused.stderr for key in ("ADMIN_PASSWORD", "API_KEY", "MODEL_NAME")), "错误 production 配置返回退出码 2，并逐项指出弱管理员、占位密钥和占位模型")
        check("XiaoMo server running" not in refused.stdout and not db_path.exists(), "配置拒绝发生在开始服务与创建数据库之前")

        stdout_path, stderr_path = temp_dir / "server.stdout.log", temp_dir / "server.stderr.log"
        stdout_handle = stdout_path.open("w", encoding="utf-8")
        stderr_handle = stderr_path.open("w", encoding="utf-8")
        popen_options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        process = subprocess.Popen([sys.executable, server_path], cwd=str(ROOT), env=env, stdout=stdout_handle, stderr=stderr_handle, **popen_options)
        api = ApiClient(base_url)

        def healthy():
            try:
                return api.request("GET", "/healthz", timeout=1)
            except OSError:
                return None

        health = wait_until(lambda: (lambda result: result if result and result[0] == 200 and result[3] == {"ok": True} else None)(healthy()), "production /healthz", process)
        check(health[1].get("Cache-Control") == "no-store" and health[1].get("X-Content-Type-Options") == "nosniff", "真实 production 子进程就绪，健康检查带禁止缓存与 nosniff 响应头")

        username = "prod_" + uuid.uuid4().hex[:12]
        status, _, _, data = api.request("POST", "/api/portal/auth/register", {"username": username, "password": PASSWORD})
        check(status == 200 and data.get("ok") is True, "在 production 进程中通过官网注册接口创建账号")
        status, headers, _, data = api.request("POST", "/api/portal/auth/login", {"username": username, "password": PASSWORD})
        require(status == 200 and data.get("ok") is True and data.get("token"), "production 门户登录失败")
        portal_token = data["token"]
        check(headers.get_all("Set-Cookie") in (None, []) and len(portal_token) >= 32, "门户登录只返回 Bearer 令牌，不下发可跨站自动携带的 Cookie")
        portal_origin = "https://preview.example.test"
        status, headers, _, data = api.request("GET", "/api/portal/auth/me", headers={"Authorization": "Bearer " + portal_token, "Origin": portal_origin})
        check(status == 200 and data.get("authenticated") is True and data["user"]["username"] == username, "门户会话通过 Authorization Bearer 恢复")
        check(headers.get("Access-Control-Allow-Origin") == portal_origin and headers.get("Access-Control-Allow-Credentials") == "true" and headers.get("Vary") == "Origin", "production 精确回显已配置的官网 Origin 并声明 Vary")
        status, _, _, data = api.request("GET", "/api/portal/wechat", headers={"Authorization": "Bearer " + portal_token})
        check(status == 200 and data.get("available") is False and data.get("bound") is False, "未配置可选微信凭据时 production 仍提供核心服务，并如实报告微信未启用")

        status, headers, _, data = api.request("POST", "/api/auth/login", {"username": username, "password": PASSWORD})
        require(status == 200 and data.get("ok") is True, "旧聊天页登录失败")
        normal_raw, normal_token = cookie_from(headers, "xiaomo_session")
        normal_attrs = {part.strip().lower() for part in normal_raw.split(";")}
        check(normal_token and {"secure", "httponly", "samesite=lax"}.issubset(normal_attrs), "旧页面会话在 production 使用 Secure + HttpOnly + SameSite=Lax Cookie")
        cookie_header = {"Cookie": "xiaomo_session=" + normal_token}
        status, _, _, data = api.request("GET", "/api/auth/me", headers=cookie_header)
        check(status == 200 and data.get("authenticated") is True and data["user"]["username"] == username, "手工回传 Secure Cookie 可在本机明文冒烟中验证旧页面鉴权")

        first_text = "今天有点焦虑，想找人说说话。"
        status, headers, _, first = api.request("POST", "/api/chat", {"message": first_text}, headers=cookie_header)
        require(status == 200 and isinstance(first, dict), f"首轮聊天失败: {status} {first}")
        conversation_id = first.get("conversationId", "")
        check(first.get("reply") == REPLY and first.get("agentCoreVersion") == "v1.1" and conversation_id.startswith("dear-web-"), "真实 production 聊天返回服务端对话 ID、v1.1 回复和固定人格输出")
        check(headers.get("Cache-Control") == "no-store" and headers.get("X-Content-Type-Options") == "nosniff" and headers.get("Referrer-Policy") == "no-referrer", "聊天响应不缓存并带基本安全头")
        chats = STATE.chats_list()
        require(len(chats) == 1, f"首轮上游调用次数异常: {len(chats)}")
        first_messages = chats[0]["messages"]
        check([item["role"] for item in first_messages] == ["system", "user"] and first_messages[1]["content"] == first_text and "此刻的场景提示" in first_messages[0]["content"], "首轮仅向回环模拟模型发送系统提示与实际用户消息，动态场景层在工作")

        second_text = "你还记得我刚刚说了什么吗？"
        payload = {"message": second_text, "conversation_id": conversation_id, "history": [{"role": "user", "content": "伪造的旧历史"}]}
        status, _, _, second = api.request("POST", "/api/chat", payload, headers=cookie_header)
        require(status == 200 and isinstance(second, dict), f"第二轮聊天失败: {status} {second}")
        chats = STATE.chats_list()
        require(len(chats) == 2, f"第二轮上游调用次数异常: {len(chats)}")
        second_messages = chats[1]["messages"]
        check(second.get("conversationId") == conversation_id and second.get("reply") == REPLY and second.get("agentCoreVersion") == "v1.1", "第二轮沿用同一服务端会话 ID 并返回正常回复")
        check([item["role"] for item in second_messages] == ["system", "user", "assistant", "user"] and [item["content"] for item in second_messages[1:]] == [first_text, REPLY, second_text], "第二轮上下文来自服务端持久化记忆，忽略客户端伪造的旧历史")

        status, _, _, anonymous = api.request("GET", "/api/admin/dashboard")
        check(status == 401 and isinstance(anonymous, dict) and "error" in anonymous, "未登录访问后台总览返回 401")
        status, headers, _, data = api.request("POST", "/api/admin/login", {"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD})
        require(status == 200 and data.get("ok") is True, "production 管理员登录失败")
        admin_raw, admin_token = cookie_from(headers, "dear_admin_session")
        admin_attrs = {part.strip().lower() for part in admin_raw.split(";")}
        check(admin_token and {"secure", "httponly", "samesite=strict"}.issubset(admin_attrs), "后台会话 Cookie 使用 Secure + HttpOnly + SameSite=Strict")
        status, _, _, dashboard = api.request("GET", "/api/admin/dashboard", headers={"Cookie": "dear_admin_session=" + admin_token})
        risk = dashboard.get("risk_monitoring", {}) if isinstance(dashboard, dict) else {}
        check(status == 200 and dashboard.get("agent_core", {}).get("version") == "v1.1" and risk.get("status") == "active" and risk.get("title") == "风险巡检", "production 后台可读取真实聚合数据及 v1.1 风险巡检状态")
        check(risk.get("open_count") == 0 and risk.get("total_count") == 0 and risk.get("recent_events") == [], "两轮普通焦虑/回忆对话未产生高风险事件或风险标签")
        status, headers, content, _ = api.request("GET", "/", headers={"Accept-Encoding": "identity"})
        check(status == 200 and b"Dear" in content and "default-src" in headers.get("Content-Security-Policy", ""), "旧聊天首页由真实 production 进程提供并带 CSP")

        backup_run = run_cli("backup", "--db", db_path, "--out", backup_dir, "--keep", "2")
        backups = sorted(backup_dir.glob("dear-*.db")) if backup_dir.is_dir() else []
        require(backup_run.returncode == 0 and backup_run.stdout.startswith("BACKUP_OK ") and len(backups) == 1, f"在线备份失败: {backup_run.stdout} {backup_run.stderr}")
        check(backups[0].name.startswith("dear-") and backups[0].name.endswith(".db") and not list(backup_dir.glob("*.tmp")), "服务运行中生成一份校验通过的独立 SQLite 备份，无临时文件残留")
        verified = run_cli("verify", backups[0])
        check(verified.returncode == 0 and verified.stdout.startswith("VERIFY_OK ") and "integrity=ok" in verified.stdout, "备份可独立通过完整性及 Dear 核心表校验")
        check(healthy() is not None and healthy()[0] == 200, "在线备份后原服务继续健康响应")

        gracefully_stopped = stop_process(process)
        stdout_handle.close(); stdout_handle = None
        stderr_handle.close(); stderr_handle = None
        stdout_text = stdout_path.read_text(encoding="utf-8", errors="replace").strip()
        stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace").strip()
        check(gracefully_stopped and process.returncode == 0, f"优雅停机后进程以 0 退出，实际返回码 {process.returncode}")
        check("XiaoMo server running at http://127.0.0.1:" in stdout_text and "WeChat worker not started" in stdout_text and "Traceback" not in stderr_text, "日志确认 production HTTP 启动、可选微信未启用、停止过程无未处理异常")

        require(db_path.is_file(), "数据库未出现在 DEAR_DB_FILE 指定位置")
        users, message_count, incident_count, texts = read_counts(db_path)
        check(users == 1 and message_count == 4 and incident_count == 0 and [row[0] for row in texts] == ["user", "assistant", "user", "assistant"] and [row[1] for row in texts] == [first_text, REPLY, second_text, REPLY], "临时 SQLite 持久化两轮共四条原文/回复，未写入仓库默认数据库")

        restarted_dir = temp_dir / "restored"
        restarted_dir.mkdir(mode=0o700)
        restored_path = restarted_dir / "dear.db"
        restored = run_cli("restore", "--backup", backups[0], "--target", restored_path)
        check(restored.returncode == 0 and restored.stdout.startswith("RESTORE_OK "), f"在服务停止后从独立备份恢复出新库: {restored.stdout} {restored.stderr}")
        restored_counts = read_counts(restored_path)
        check(restored_counts[:3] == (1, 4, 0) and [(row[0], row[1]) for row in restored_counts[3]] == [(row[0], row[1]) for row in texts] and backups[0].is_file(), "恢复出的新库保留账号和四条对话，原备份未被移动或修改")
        check(snapshot(repo_db) == repo_before, "整个 production 冒烟未创建或修改仓库默认 dear.db")
        print(f"PRODUCTION_SMOKE_OK checks={checks}", flush=True)
        return 0
    except Exception:
        traceback.print_exc()
        if process is not None and process.poll() is None:
            stop_process(process)
        for path in (temp_dir / "server.stdout.log", temp_dir / "server.stderr.log"):
            if path.is_file():
                tail = path.read_text(encoding="utf-8", errors="replace")[-3500:]
                if tail:
                    print(f"--- {path.name} 截尾 ---\n{tail}", file=sys.stderr)
        return 1
    finally:
        if stdout_handle is not None:
            stdout_handle.close()
        if stderr_handle is not None:
            stderr_handle.close()
        if process is not None and process.poll() is None:
            stop_process(process)
        if upstream is not None:
            upstream.shutdown()
            upstream.server_close()
        if upstream_thread is not None:
            upstream_thread.join(timeout=3)
        shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    return run_smoke()


if __name__ == "__main__":
    sys.exit(main())
