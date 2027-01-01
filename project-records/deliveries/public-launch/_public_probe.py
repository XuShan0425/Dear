from pathlib import Path
from playwright.sync_api import sync_playwright
OUT=Path("project-records/deliveries/public-launch")
OUT.mkdir(parents=True, exist_ok=True)
URL="https://xushan0425.github.io/Dear/"
with sync_playwright() as p:
    b=p.chromium.launch(headless=True)
    ctx=b.new_context(viewport={"width":1366,"height":900},ignore_https_errors=False)
    pg=ctx.new_page(); errs=[]; failed=[]; responses=[]
    pg.on("pageerror",lambda e:errs.append(str(e)))
    pg.on("requestfailed",lambda r:failed.append((r.url,r.failure)))
    pg.on("console",lambda m: errs.append("console:"+m.text) if m.type=="error" else None)
    pg.goto(URL,wait_until="domcontentloaded",timeout=45000)
    pg.wait_for_timeout(3600)
    print("HOME",pg.title(),pg.url,"errors",errs,"failed",failed)
    pg.screenshot(path=str(OUT/"github-pages-home.png"))
    pg.goto(URL+"#account",wait_until="domcontentloaded",timeout=30000)
    pg.locator("#auth-form").wait_for(state="visible",timeout=20000)
    pg.wait_for_timeout(700)
    print("AUTH",pg.locator("#auth-username").is_visible(),"cards",pg.locator("#account-app .paper-card").count(),"errors",errs,"failed",failed)
    pg.screenshot(path=str(OUT/"github-pages-account.png"))
    ctx.close(); b.close()
