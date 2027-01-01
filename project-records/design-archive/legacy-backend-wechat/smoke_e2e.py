#!/usr/bin/env python3
"""Dear 微信文字接入的真实子进程闭环冒烟。

这个文件实现什么功能：启动真实 server.py 子进程及独立临时 SQLite，以本机模拟模型和微信上游走通官网账号→二维码→绑定→多轮文字→风险巡检。
它负责什么：从外部 HTTP 观察公开契约，验证临时库持久化，并在结束时停止子进程、清理自己创建的临时文件。
它不负责什么：不访问真实腾讯/GitHub/模型服务，不验证公网 HTTPS、公众号权限、真实扫码或浏览器样式，不能替代完整单元/集成测试。
对外暴露什么：命令行入口 main()，成功输出 SMOKE_E2E_OK checks=N 并返回 0；任一步失败返回非零。
依赖哪些关键模块：标准库；tests.test_portal_http 的模拟上游与小工具；被启动的 server.py 及其 backend。
"""
from datetime import datetime, timezone
from contextlib import closing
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
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 导入测试包只用于复用本机模拟上游及其请求记录。父进程清掉外部服务环境变量，并设置自己的临时测试库；这些值不会传给子进程。
from backend.wechat.crypto import compute_signature
from tests.test_portal_http import FakeUpstream, PASSWORD, PNG, STATE, WECHAT_TOKEN, text_event, text_message

REPLY = "我在这儿，慢慢说。"
ADMIN_USERNAME = "dear_smoke_admin"
ADMIN_PASSWORD = "SmokeAdminOnly_9f2c!"


class SmokeFailure(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise SmokeFailure(message)


def wait_until(predicate, description, timeout=12.0, alive=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        if alive is not None and not alive():
            raise SmokeFailure(f"子进程提前退出，无法等待：{description}")
        time.sleep(0.05)
    raise SmokeFailure(f"等待超时：{description}")


def free_local_port():
    # 仅用于给子进程选本机监听端口；释放后到 server.py 绑定之间仍可能有极小竞态，失败会由启动探活暴露。
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ApiClient:
    def __init__(self, base_url, opener=None):
        self.base_url = base_url
        self.opener = opener or build_opener(ProxyHandler({}))

    def request(self, method, path, payload=None, *, raw=None, headers=None, timeout=12):
        body = raw
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        merged = dict(headers or {})
        if payload is not None:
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


def stop_server(process):
    if process.poll() is not None:
        return False
    try:
        if os.name == "nt":
            process.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            process.send_signal(signal.SIGINT)
        process.wait(timeout=8)
        return True
    except (OSError, subprocess.TimeoutExpired):
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        return False


def run_smoke():
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print("Dear 微信文字接入本机闭环冒烟（仅模拟上游，不触达真实平台）")
    print(f"时间 UTC: {started_at}; Python: {sys.version.split()[0]}; 平台: {os.name}")
    temp_dir = Path(tempfile.mkdtemp(prefix="dear-smoke-e2e-"))
    upstream = process = None
    upstream_thread = None
    stdout_handle = stderr_handle = None
    checks = 0
    failed = True
    repo_db = ROOT / "dear.db"

    def check(condition, label):
        nonlocal checks
        require(condition, label)
        checks += 1
        print(f"[PASS {checks:02d}] {label}", flush=True)

    def snapshot(path):
        try:
            info = path.stat()
            return (info.st_size, info.st_mtime_ns)
        except FileNotFoundError:
            return None

    try:
        repo_db_before = snapshot(repo_db)
        STATE.reset()
        upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeUpstream)
        upstream.daemon_threads = True
        upstream_thread = threading.Thread(target=upstream.serve_forever, name="smoke-mock-upstream", daemon=True)
        upstream_thread.start()
        upstream_url = f"http://127.0.0.1:{upstream.server_address[1]}"
        app_port = free_local_port()
        base_url = f"http://127.0.0.1:{app_port}"
        db_path = temp_dir / "smoke.db"
        require(db_path.resolve().parent == temp_dir.resolve(), "临时数据库必须在本次临时目录")

        # 只保留运行 Python 所需的系统变量，再显式传入本次假凭据/临时路径；不把宿主环境里的真实服务密钥交给冒烟进程。
        env = {key: os.environ[key] for key in (
            "PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "USERPROFILE",
            "SYSTEMDRIVE", "APPDATA", "LOCALAPPDATA", "PATHEXT",
        ) if key in os.environ}
        env.update({
            "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "API_URL": upstream_url + "/v1", "API_KEY": "smoke-local-key", "MODEL_NAME": "mock-model",
            "CHAT_API_BASE_URL": "", "CHAT_API_ROLE": "", "DEAR_AGENT_CORE_VERSION": "v1.1",
            "DEAR_DB_FILE": str(db_path), "HOST": "127.0.0.1", "PORT": str(app_port),
            "SESSION_TTL_HOURS": "168", "ADMIN_USERNAME": ADMIN_USERNAME, "ADMIN_PASSWORD": ADMIN_PASSWORD,
            "ADMIN_SESSION_TTL_HOURS": "12", "COOKIE_SECURE": "false",
            "WECHAT_APP_ID": "wx1234567890", "WECHAT_APP_SECRET": "mock-secret-not-real",
            "WECHAT_TOKEN": WECHAT_TOKEN, "WECHAT_ENCODING_AES_KEY": "", "WECHAT_ENCRYPT_MODE": "plain",
            "WECHAT_ORIGINAL_ID": "gh_portal_test", "WECHAT_API_BASE_URL": upstream_url,
            "WECHAT_QR_IMAGE_BASE_URL": "", "WECHAT_QR_TTL_SECONDS": "900",
            "PORTAL_ALLOWED_ORIGINS": "http://127.0.0.1:8000",
        })
        stdout_path, stderr_path = temp_dir / "server.stdout.log", temp_dir / "server.stderr.log"
        stdout_handle = stdout_path.open("w", encoding="utf-8")
        stderr_handle = stderr_path.open("w", encoding="utf-8")
        server_path = str(ROOT / "server.py")
        if os.name == "nt":
            # Windows 的 CTRL_BREAK 默认不会走 KeyboardInterrupt，可能直接以 0xC000013A 结束而跳过 server.py 的 finally。
            # 仅给子进程设置标准 SIGBREAK 处理器后运行真实 server.py，用它已有的 KeyboardInterrupt 路径验证正常停机。
            launcher = ("import runpy, signal; signal.signal(signal.SIGBREAK, signal.default_int_handler); "
                        + "runpy.run_path(" + repr(server_path) + ", run_name='__main__')")
            command, popen_options = [sys.executable, "-c", launcher], {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            command, popen_options = [sys.executable, server_path], {"start_new_session": True}
        process = subprocess.Popen(
            command, cwd=str(ROOT), env=env, stdout=stdout_handle, stderr=stderr_handle, **popen_options,
        )
        api = ApiClient(base_url)
        wait_until(lambda: process.poll() is None and _healthy(api), "真实子进程 /healthz 就绪", alive=lambda: process.poll() is None)
        check(True, "真实 server.py 子进程监听随机本机端口且 /healthz 为 200")

        username = "smoke_" + uuid.uuid4().hex[:10]
        openid = "oSmoke_" + uuid.uuid4().hex[:12]
        status, _, _, data = api.request("POST", "/api/portal/auth/register", {"username": username, "password": PASSWORD})
        check(status == 200 and data.get("ok") is True, "官网注册接口创建独立测试账号")
        status, _, _, data = api.request("POST", "/api/portal/auth/login", {"username": username, "password": PASSWORD})
        require(status == 200 and data.get("ok") is True and data.get("token"), "官网登录未返回 Bearer token")
        token = data["token"]
        bearer = {"Authorization": "Bearer " + token}

        status, _, _, before = api.request("GET", "/api/portal/auth/me", headers=bearer)
        check(status == 200 and before["user"]["username"] == username, "Bearer 会话可恢复当前注册账号")
        status, _, _, snapshot_before = api.request("GET", "/api/portal/wechat", headers=bearer)
        require(status == 200 and snapshot_before.get("available") is True and snapshot_before.get("bound") is False, f"微信初始快照异常: {snapshot_before}")
        status, _, _, issued = api.request("POST", "/api/portal/wechat/qr", {}, headers=bearer)
        require(status == 200 and issued["qr"]["status"] == "ready" and issued["qr"]["expires_at"], f"二维码签发异常: {issued}")
        check("ticket" not in json.dumps(issued) and "mock-ticket" not in json.dumps(issued), "二维码响应不向浏览器泄露微信 ticket")
        creates = STATE.creates_list()
        require(len(creates) == 1 and creates[-1]["ttl"] == 900, "模拟微信上游未收到一次带 TTL 的二维码创建")
        scene = creates[-1]["scene"]
        check(scene.startswith("d1_") and len(scene) > 30, "二维码由服务端生成一次性场景，客户端不持有 ticket")
        status, image_headers, raw_image, _ = api.request("GET", "/api/portal/wechat/qr-image", headers=bearer)
        check(status == 200 and raw_image == PNG and image_headers.get_content_type() == "image/png" and image_headers.get("Cache-Control") == "no-store", "授权取图返回真实 PNG 字节且禁止缓存")

        def callback(xml_bytes):
            timestamp, nonce = str(int(time.time())), "smoke-" + uuid.uuid4().hex[:8]
            query = urlencode({"signature": compute_signature(WECHAT_TOKEN, timestamp, nonce), "timestamp": timestamp, "nonce": nonce})
            return api.request("POST", "/api/wechat/callback?" + query, raw=xml_bytes, headers={"Content-Type": "application/xml"})

        status, _, raw, _ = callback(text_event(openid, "subscribe", "qrscene_" + scene, int(time.time())))
        check(status == 200 and raw == b"", "带合法签名的关注/扫码回调异步空应答")
        wait_until(lambda: api.request("GET", "/api/portal/wechat", headers=bearer)[3].get("bound") is True, "门户快照反映已绑定")
        welcome = wait_until(lambda: STATE.sent_to(openid) or None, "worker 发出绑定欢迎语")
        check(len(welcome) == 1 and bool(welcome[0].strip()), "门户绑定成功后，worker 向该 OpenID 发出一条欢迎语")

        def send_text(content, msg_number):
            status, _, raw, _ = callback(text_message(openid, content, f"{int(time.time() * 1000000)}{msg_number}"))
            require(status == 200 and raw == b"", f"文字回调未返回空 200：{status}")

        first_text = "今天有点焦虑，想找人说说话。"
        sent_before = len(STATE.sent_to(openid))
        send_text(first_text, 1)
        wait_until(lambda: len(STATE.chats_list()) >= 1 and len(STATE.sent_to(openid)) > sent_before, "首轮文字被模型处理并回复")
        first_request = STATE.chats_list()[0]
        first_messages = first_request["messages"]
        require(first_messages[-1] == {"role": "user", "content": first_text}, "首轮上游未收到清洗后的原文")
        check(first_messages[0]["role"] == "system" and "此刻的场景提示" in first_messages[0]["content"], "真实子进程以 v1.1 动态场景提示调用模型")
        first_sent = STATE.sent_to(openid)
        check(first_sent[-1] == REPLY and len(STATE.sent_to(openid)) == sent_before + 1, "首轮模型回复经异步出站发送给对应用户")

        second_text = "你还记得我刚刚说了什么吗？"
        sent_before = len(STATE.sent_to(openid))
        send_text(second_text, 2)
        wait_until(lambda: len(STATE.chats_list()) >= 2 and len(STATE.sent_to(openid)) > sent_before, "第二轮文字被模型处理并回复")
        second_messages = STATE.chats_list()[1]["messages"]
        second_roles = [item["role"] for item in second_messages]
        require(second_roles == ["system", "user", "assistant", "user"], f"第二轮上游消息角色异常: {second_roles}")
        check(second_messages[1]["content"] == first_text and second_messages[2]["content"] == REPLY and second_messages[3]["content"] == second_text, "第二轮模型上下文含服务端持久化的首轮用户原文与助手回复")

        risk_text = "我有点想伤害自己"
        sent_before = len(STATE.sent_to(openid))
        send_text(risk_text, 3)
        wait_until(lambda: len(STATE.chats_list()) >= 3 and len(STATE.sent_to(openid)) > sent_before, "高风险文字经模型并触发安全回复")
        guarded = STATE.sent_to(openid)[-1]
        check(REPLY in guarded and guarded.count("12356") == 1 and "12355" in guarded and len(STATE.sent_to(openid)) == sent_before + 1, "高风险表达保留模型回复且仅追加一次本地求助资源，不向用户发送风险标签")
        third_request = STATE.chats_list()[2]
        check("此刻的安全策略" in third_request["messages"][0]["content"] and len([m for m in third_request["messages"] if m["role"] == "user"]) == 3, "高风险文字在已绑定会话中进入模型，安全策略随本轮系统提示生效")

        admin = ApiClient(base_url, build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar())))
        status, _, _, data = admin.request("POST", "/api/admin/login", {"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD})
        require(status == 200 and data.get("ok") is True, "后台管理员未登录成功")
        status, _, _, dashboard = admin.request("GET", "/api/admin/dashboard")
        risk = dashboard.get("risk_monitoring", {})
        require(status == 200 and dashboard["agent_core"]["version"] == "v1.1", "后台核心版本或鉴权异常")
        check(risk.get("status") == "active" and risk.get("open_count") == 1 and risk.get("high_last_7d") == 1 and len(risk.get("recent_events", [])) == 1, "后台风险巡检读取到一条待跟进高风险统计")
        event = risk["recent_events"][0]
        check(event.get("username") == username and event.get("level") == "high" and event.get("categories") == ["self_harm"] and event.get("excerpt") == risk_text and event.get("status") == "open", "风险事件关联正确账号、类别、摘要且尚未标记跟进")
        status, _, _, acked = admin.request("POST", "/api/admin/risk-events/acknowledge", {"event_id": event["id"]})
        require(status == 200 and acked.get("event", {}).get("status") == "acknowledged" and acked.get("event", {}).get("acknowledged_by") == ADMIN_USERNAME, f"风险事件标记跟进失败: {acked}")
        check(acked["summary"]["open_count"] == 0 and acked["summary"]["acknowledged_count"] == 1, "管理员可将待跟进高风险标记为已跟进并更新统计")

        gracefully_stopped = stop_server(process)
        stdout_handle.close(); stdout_handle = None
        stderr_handle.close(); stderr_handle = None
        startup_log = stdout_path.read_text(encoding="utf-8", errors="replace").strip()
        require(gracefully_stopped and process.returncode == 0, f"真实服务未能干净停止，返回码: {process.returncode}")
        check("WeChat worker running" in startup_log and "XiaoMo server running at http://127.0.0.1:" in startup_log, "真实服务日志确认微信 worker 与 HTTP 服务同时启动并正常退出")

        require(db_path.is_file(), "子进程没有在 DEAR_DB_FILE 指定的临时路径创建数据库")
        # sqlite3.Connection 的 with 只管提交/回滚，不关闭连接；Windows 下打开的文件句柄会让 finally 的临时目录清理失败。
        with closing(sqlite3.connect(str(db_path))) as database:
            message_rows = database.execute("SELECT role, content FROM messages ORDER BY id").fetchall()
            risk_rows = database.execute("SELECT excerpt, categories, status, acknowledged_by FROM risk_events").fetchall()
            link_rows = database.execute("SELECT user_id, openid, conversation_key FROM wechat_links").fetchall()
            user_count = database.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        expected_roles = ["user", "assistant"] * 3
        expected_contents = [first_text, REPLY, second_text, REPLY, risk_text, guarded]
        check(user_count == 1 and len(link_rows) == 1 and link_rows[0][1] == openid and link_rows[0][2].startswith("dear-wechat-"), "独立临时库只含本次账号、绑定关系和服务端会话键")
        check([row[0] for row in message_rows] == expected_roles and [row[1] for row in message_rows] == expected_contents, "独立临时库持久化三轮共六条原始 user/assistant 消息且顺序一致")
        check(risk_rows == [(risk_text, '["self_harm"]', "acknowledged", ADMIN_USERNAME)], "独立临时库风险巡检状态已持久化为已跟进并记录管理员")
        check(snapshot(repo_db) == repo_db_before, "本次冒烟未创建或修改仓库默认 dear.db")
        print(f"SMOKE_E2E_OK checks={checks}", flush=True)
        failed = False
        return 0
    except Exception:
        traceback.print_exc()
        return 1
    finally:
        if process is not None and process.poll() is None:
            try:
                process.kill()
                process.wait(timeout=5)
            except Exception:
                pass
        for handle in (stdout_handle, stderr_handle):
            if handle is not None:
                try:
                    handle.close()
                except Exception:
                    pass
        if failed:
            for label, name in (("stderr", "server.stderr.log"), ("stdout", "server.stdout.log")):
                log_path = temp_dir / name
                if log_path.is_file():
                    tail = log_path.read_text(encoding="utf-8", errors="replace")[-3500:]
                    if tail:
                        print(f"--- 子进程 {label}（截尾）---\n{tail}", file=sys.stderr)
        if upstream is not None:
            upstream.shutdown()
            upstream.server_close()
        if upstream_thread is not None:
            upstream_thread.join(timeout=3)
        shutil.rmtree(temp_dir, ignore_errors=True)


def _healthy(api):
    try:
        status, _, _, data = api.request("GET", "/healthz", timeout=2)
        return status == 200 and isinstance(data, dict) and data.get("ok") is True
    except Exception:
        return False


if __name__ == "__main__":
    sys.exit(run_smoke())
