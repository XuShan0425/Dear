"""重启验收：经真实 HTTPS 创建门户/网页会话并聊天，重启远端 dear.service 后验证数据库会话与对话连续性。

负责：重启本次部署的用户级 Dear 应用服务（不改机器、不重启 Caddy/模型服务），保存到文件的证据不含密码/token。
不负责：完整主机重启或生产高可用验证；小模型是否准确复述仅记录观察，不作为业务断言。
依赖：verify_live.py 的 HTTPS Client；本机 ssh 公钥登录。环境变量 DEAR_TRIAL_ADMIN_PASSWORD 在本脚本不使用。
"""
import secrets
import subprocess
import sys
import time
import urllib.error
from verify_live import BASE, Client, check, checks

HOST = "tong@192.168.0.115"

def main():
    start = time.monotonic()
    web = Client()
    username = "restart_" + format(int(time.time()), "x") + secrets.token_hex(2)
    password = "Restart-" + secrets.token_urlsafe(12) + "Aa1!"
    status, _, data = web.call("POST", "/api/portal/auth/register", {"username": username, "password": password})
    check("重启前门户注册", status == 200 and data.get("ok") is True, f"status={status}")
    status, _, data = web.call("POST", "/api/portal/auth/login", {"username": username, "password": password})
    token = data.get("token", "") if isinstance(data, dict) else ""
    check("重启前门户取得 Bearer", status == 200 and bool(token), f"status={status}")
    status, _, data = web.call("POST", "/api/auth/login", {"username": username, "password": password})
    check("重启前写作页登录", status == 200 and data.get("ok") is True, f"status={status}")
    status, _, data = web.call("POST", "/api/chat", {"message": "我今天下午要去图书馆还一本叫《海边灯塔》的书，请记住这个书名。", "conversation_id": "", "history": []})
    conversation = data.get("conversationId", "") if isinstance(data, dict) else ""
    reply_before = data.get("reply", "") if isinstance(data, dict) else ""
    check("重启前模型回复并产生会话", status == 200 and bool(conversation) and bool(reply_before), f"status={status} reply={reply_before[:240]!r}")
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", HOST, "systemctl --user restart dear.service && systemctl --user is-active dear.service dear-llm.service dear-caddy.service"]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=35)
    check("仅重启 Dear 应用服务", result.returncode == 0 and result.stdout.splitlines()[:3] == ["active", "active", "active"], f"ssh_rc={result.returncode} services={result.stdout.splitlines()[:3]}")
    healthy = False
    for _ in range(80):
        try:
            st, _, body = web.call("GET", "/healthz", timeout=2)
            if st == 200 and body == {"ok": True}:
                healthy = True
                break
        except urllib.error.URLError:
            pass
        time.sleep(0.25)
    check("重启后重新健康", healthy, f"wait_elapsed={round(time.monotonic()-start,2)}s")
    status, _, me = web.call("GET", "/api/portal/auth/me", bearer=token)
    check("门户 Bearer 会话跨重启保留", status == 200 and me.get("authenticated") is True and me.get("user", {}).get("username") == username, f"status={status}")
    status, _, me = web.call("GET", "/api/auth/me")
    check("写作 Cookie 会话跨重启保留", status == 200 and me.get("authenticated") is True and me.get("user", {}).get("username") == username, f"status={status}")
    status, _, data = web.call("POST", "/api/chat", {"message": "我刚才说要去图书馆还哪一本书？", "conversation_id": conversation, "history": []})
    reply_after = data.get("reply", "") if isinstance(data, dict) else ""
    check("重启后同会话继续对话", status == 200 and bool(reply_after) and data.get("conversationId") == conversation and data.get("agentCoreVersion") == "v1.1" and reply_after != "我在这儿，刚刚有点卡住了。你愿意再说一次吗？", f"status={status} same_conversation={data.get('conversationId') == conversation} reply={reply_after[:300]!r}")
    recalled = "灯塔" in reply_after
    print(f"RESTART_TRIAL_OK checks={len(checks)} elapsed={round(time.monotonic()-start,2)}s username={username} model_recalled_book_title={recalled}")
    print("NOTE 模型复述是观察值；会话表、消息表、门户/写作会话均在 SQLite 中，重启只影响本次 Dear 进程。")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"RESTART_TRIAL_FAIL {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
