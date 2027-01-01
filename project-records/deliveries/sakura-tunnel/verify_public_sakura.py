"""SakuraFrp 公网验收：GitHub Pages 静态官网 → 樱花 HTTPS 端点 → 部署主机 Dear 后端/后台。
只使用随机公网测试账号；管理员口令仅从部署主机 EnvironmentFile 读入内存，不写入脚本、日志或截图。
"""
from datetime import datetime
from pathlib import Path
import secrets
import subprocess
from playwright.sync_api import sync_playwright

OUT = Path("project-records/deliveries/sakura-tunnel")
URL = "https://xushan0425.github.io/Dear/"
API = "https://api.u143125.nyat.app:33760"
checks = []

def ok(name, cond, detail=""):
    assert cond, name + " " + detail
    checks.append(name)
    print("PASS", len(checks), name, detail)

def read_admin_creds():
    raw = subprocess.check_output(["ssh", "-o", "BatchMode=yes", "t", "cat /home/tong/dear/config/dear.env"], text=True)
    values = {}
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        values[k.strip()] = v
    return values.get("ADMIN_USERNAME", ""), values.get("ADMIN_PASSWORD", "")

def rgb_triplet(text):
    import re
    return [int(x) for x in re.findall(r"\d+", text)[:3]]

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    # 不设置 ignore_https_errors：Pages 与樱花端点都必须用系统信任的证书完成校验。
    ctx = browser.new_context(viewport={"width":1366,"height":900})
    pg = ctx.new_page()
    errs, failed, api = [], [], []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("requestfailed", lambda r: failed.append((r.url, r.failure)))
    pg.on("response", lambda r: api.append((r.request.method, r.status, r.url.split("?")[0])) if "/api/portal/" in r.url else None)

    pg.goto(URL, wait_until="domcontentloaded", timeout=45000)
    pg.wait_for_timeout(3800)
    ok("GitHub Pages 首页标题", pg.title() == "Dear 小墨 · 夜航")
    ok("公开站封面动效到达终态", float(pg.locator(".nc-cover-title span").first.evaluate("e=>getComputedStyle(e).opacity")) > .99)
    pg.screenshot(path=str(OUT / "public-github-home.png"))
    cfg = pg.evaluate("window.DEAR_PORTAL_CONFIG.apiBase")
    ok("Pages 指向 SakuraFrp HTTPS 端点", cfg == API, cfg)

    pg.goto(URL + "#account", wait_until="domcontentloaded", timeout=30000)
    pg.locator("#auth-form").wait_for(state="visible", timeout=25000)
    ok("跨域门户加载且只渲染一张登录卡", pg.locator("#account-app .paper-card").count() == 1)
    pg.get_by_role("tab", name="注册", exact=True).click()
    user = "sakurapub_" + datetime.now().strftime("%H%M%S") + secrets.token_hex(3)
    password = "Sk!" + secrets.token_urlsafe(18) + "aA1"
    pg.locator("#auth-username").fill(user)
    pg.locator("#auth-password").fill(password)
    pg.locator("#auth-submit").click()
    pg.locator("#auth-notice").wait_for(state="visible", timeout=30000)
    ok("GitHub Pages 到樱花后端真实跨域注册成功", user in pg.locator("#auth-username").input_value() and "注册成功" in pg.locator("#auth-notice").inner_text())
    pg.locator("#auth-password").fill(password)
    pg.locator("#auth-submit").click()
    pg.locator(".dash").wait_for(state="visible", timeout=35000)
    ok("GitHub Pages 到樱花后端真实跨域登录成功", user in pg.locator(".dash-hello").inner_text())
    ok("真实只读状态显示 OpenClaw 尚未接入/未连接", "OpenClaw" in pg.locator(".status-card").inner_text() and "未连接" in pg.locator("#channel-state").inner_text())
    ok("不渲染假二维码或生成码按钮", pg.locator("#account-app img").count() == 0 and pg.locator("#account-app canvas").count() == 0 and pg.locator("#account-app button", has_text="生成").count() == 0)
    ok("门户只在当前标签页保留会话令牌", pg.evaluate("sessionStorage.length===1 && Object.keys(sessionStorage)[0]==='dear.portal.token' && localStorage.length===0"))
    ok("密码不出现在页面文本或浏览器存储", not pg.evaluate("pw => document.body.innerText.includes(pw) || JSON.stringify(localStorage).includes(pw) || JSON.stringify(sessionStorage).includes(pw)", password))
    ok("无脚本异常或网络失败", not errs and not failed, str(errs) + str(failed))
    print("API_FLOW", [(m, s, u.rsplit("/", 1)[-1]) for m, s, u in api])
    ok("真实跨域注册请求200", any(m == "POST" and s == 200 and u.endswith("/register") for m, s, u in api))
    ok("真实跨域登录请求200", any(m == "POST" and s == 200 and u.endswith("/login") for m, s, u in api))
    ok("真实跨域 OpenClaw 只读状态请求200", any(m == "GET" and s == 200 and u.endswith("/wechat") for m, s, u in api))
    pg.screenshot(path=str(OUT / "public-github-dashboard.png"))
    pg.locator("#logout-button").click()
    pg.locator("#auth-notice").wait_for(state="visible", timeout=20000)
    ok("退出清理标签页令牌且回到登录态", pg.evaluate("sessionStorage.length===0") and "已退出登录" in pg.locator("#auth-notice").inner_text())

    resp = pg.goto(URL + "privacy.html", wait_until="domcontentloaded", timeout=30000)
    privacy_text = pg.locator("body").inner_text()
    ok("公开隐私页为 v1.2 并披露 SakuraFrp", resp.status == 200 and "1.2" in privacy_text and "SakuraFrp" in privacy_text and "localhost.run" not in privacy_text)
    pg.screenshot(path=str(OUT / "public-github-privacy.png"))
    ctx.close()

    # 管理员网页也经同一樱花地址直接访问；确认真实登录、只读总览、脚本不保存密码，随后退出。
    admin_user, admin_pw = read_admin_creds()
    ok("仅内存取得部署主机管理员配置", bool(admin_user and admin_pw))
    actx = browser.new_context(viewport={"width":1366,"height":900})
    ap = actx.new_page()
    aerrs, afailed = [], []
    ap.on("pageerror", lambda e: aerrs.append(str(e)))
    ap.on("requestfailed", lambda r: afailed.append((r.url, r.failure)))
    ap.goto(API + "/admin.html", wait_until="domcontentloaded", timeout=30000)
    ap.locator("#adm-login").wait_for(state="visible", timeout=15000)
    ok("公网后台登录页经有效 HTTPS 证书加载", ap.title() == "Dear 运营台")
    ap.locator("#adm-username").fill(admin_user)
    ap.locator("#adm-password").fill(admin_pw)
    ap.locator("#adm-login-submit").click()
    ap.locator("#adm-app").wait_for(state="visible", timeout=15000)
    ap.locator("#adm-main .adm-page-title").wait_for(state="visible", timeout=15000)
    ok("公网后台真实登录成功并显示总览", ap.locator("#adm-main .adm-page-title").inner_text() == "总览" and ap.locator(".adm-stat").count() == 4)
    ok("后台口令不进入页面文本或脚本存储", not ap.evaluate("pw => document.body.innerText.includes(pw) || JSON.stringify(localStorage).includes(pw) || JSON.stringify(sessionStorage).includes(pw)", admin_pw) and ap.evaluate("localStorage.length===0 && sessionStorage.length===0"))
    ok("公网后台全程无脚本异常或网络失败", not aerrs and not afailed, str(aerrs) + str(afailed))
    ap.screenshot(path=str(OUT / "public-sakura-admin.png"))
    ap.locator("#adm-logout").click()
    ap.locator("#adm-login").wait_for(state="visible", timeout=15000)
    ok("公网后台退出回到登录页", ap.locator("#adm-app").is_hidden())
    actx.close()
    browser.close()
print("SAKURA_PUBLIC_OK", len(checks), "checks; test account", user, "logged_out")
