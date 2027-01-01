"""公网实测：GitHub Pages 静态官网 → 临时 HTTPS 后端 → 真实注册/登录/OpenClaw 只读状态。不保存或打印密码、令牌。"""
from datetime import datetime
from pathlib import Path
import secrets
from playwright.sync_api import sync_playwright
OUT=Path("project-records/deliveries/public-launch")
URL="https://xushan0425.github.io/Dear/"
checks=[]
def ok(name,cond,detail=""):
    assert cond, name+" "+detail
    checks.append(name); print("PASS",len(checks),name,detail)
with sync_playwright() as p:
    b=p.chromium.launch(headless=True)
    ctx=b.new_context(viewport={"width":1366,"height":900})
    pg=ctx.new_page(); errs=[]; failed=[]; api=[]
    pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.on("requestfailed",lambda r:failed.append((r.url,r.failure)))
    pg.on("response",lambda r: api.append((r.request.method,r.status,r.url.split('?')[0])) if "/api/portal/" in r.url else None)
    pg.goto(URL,wait_until="domcontentloaded",timeout=45000)
    pg.wait_for_timeout(3800)
    ok("GitHub Pages 首页标题",pg.title()=="Dear 小墨 · 夜航")
    ok("封面动画结束可见",float(pg.locator(".nc-cover-title span").first.evaluate("e=>getComputedStyle(e).opacity"))>.99)
    pg.screenshot(path=str(OUT/"github-pages-home.png"))
    cfg=pg.evaluate("window.DEAR_PORTAL_CONFIG.apiBase")
    ok("Pages 指向公网 HTTPS API",cfg.startswith("https://") and cfg.endswith(".lhr.life"),cfg)
    pg.goto(URL+"#account",wait_until="domcontentloaded",timeout=30000)
    pg.locator("#auth-form").wait_for(state="visible",timeout=25000)
    ok("Pages 账号面板跨域配置已加载",pg.locator("#account-app .paper-card").count()==1)
    pg.get_by_role("tab",name="注册",exact=True).click()
    user="ghpub_"+datetime.now().strftime("%H%M%S")+secrets.token_hex(3)
    password="Gh!"+secrets.token_urlsafe(18)+"aA1"
    pg.locator("#auth-username").fill(user); pg.locator("#auth-password").fill(password)
    pg.locator("#auth-submit").click()
    pg.locator("#auth-notice").wait_for(state="visible",timeout=30000)
    ok("GitHub Pages 真实跨域注册成功",user in pg.locator("#auth-username").input_value() and "注册成功" in pg.locator("#auth-notice").inner_text())
    pg.locator("#auth-password").fill(password); pg.locator("#auth-submit").click()
    pg.locator(".dash").wait_for(state="visible",timeout=35000)
    ok("GitHub Pages 真实跨域登录成功",user in pg.locator(".dash-hello").inner_text())
    ok("OpenClaw 只读状态渲染为未连接","OpenClaw" in pg.locator(".status-card").inner_text() and "未连接" in pg.locator("#channel-state").inner_text())
    ok("不生成微信二维码",pg.locator("#account-app img").count()==0 and pg.locator("#account-app canvas").count()==0)
    ok("只保留当前标签页令牌",pg.evaluate("sessionStorage.length===1 && Object.keys(sessionStorage)[0]==='dear.portal.token' && localStorage.length===0"))
    ok("无脚本异常或网络失败",not errs and not failed,str(errs)+str(failed))
    print("API_FLOW",[(m,s,u.rsplit("/",1)[-1]) for m,s,u in api])
    ok("实际跨域注册请求200",any(m=="POST" and s==200 and u.endswith("/register") for m,s,u in api))
    ok("实际跨域登录请求200",any(m=="POST" and s==200 and u.endswith("/login") for m,s,u in api))
    ok("实际跨域OpenClaw状态请求200",any(m=="GET" and s==200 and u.endswith("/wechat") for m,s,u in api))
    pg.screenshot(path=str(OUT/"github-pages-dashboard.png"))
    pg.locator("#logout-button").click(); pg.locator("#auth-notice").wait_for(state="visible",timeout=20000)
    ok("退出清理标签页令牌",pg.evaluate("sessionStorage.length===0") and "已退出登录" in pg.locator("#auth-notice").inner_text())
    # 隐私页和返回入口也是 Pages 同源静态内容。
    resp=pg.goto(URL+"privacy.html",wait_until="domcontentloaded",timeout=30000)
    ok("GitHub Pages 隐私页200",resp.status==200 and "隐私与数据说明" in pg.title())
    ok("隐私页说明 OpenClaw 独立通道","OpenClaw" in pg.locator("body").inner_text())
    pg.screenshot(path=str(OUT/"github-pages-privacy.png"))
    b.close()
print("PUBLIC_GITHUB_OK",len(checks),"checks; test account",user)
