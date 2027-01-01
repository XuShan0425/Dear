"""复验已发布的三套官网主题：桌面真实登录态、滚动遮罩与手机真实登录态。

从环境变量 DEAR_PREVIEW_CREDS 指向的仓库外临时文件读取上一轮验收创建的随机账号。
不记录凭据或会话令牌，只留存不含个人真实信息的 QA 页面截图与几何数据。
"""
from pathlib import Path
import json
import os

from playwright.sync_api import sync_playwright

BASE = "https://192.168.0.115:8443/concepts/"
OUT = Path(__file__).resolve().parent
creds = json.loads(Path(os.environ["DEAR_PREVIEW_CREDS"]).read_text(encoding="utf-8"))
checks = []

def ok(label, condition, detail=""):
    if not condition:
        raise AssertionError(label + (" :: " + str(detail) if detail else ""))
    checks.append(label)
    print("PASS", label)

def login(page, theme):
    page.wait_for_selector("#account-app .auth-form", timeout=10000)
    page.locator("#auth-username").fill(creds["username"])
    page.locator("#auth-password").fill(creds["password"])
    button = page.locator("#account-app .auth-form button[type=submit]")
    # 手机表单高于首屏：像用户一样把提交按钮滚到中部、确认不被固定页脚挡住再真实点击。
    button.evaluate("b=>b.scrollIntoView({block:'center', inline:'nearest'})")
    page.wait_for_timeout(220)
    button.click(timeout=8000)
    page.wait_for_selector("#account-app .dash", timeout=10000)
    page.wait_for_timeout(1500)
    text = page.locator("#account-app").inner_text()
    ok(theme + ": authenticated dashboard with real portal.js", creds["username"] in text and "微信绑定" in text)
    return text

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for theme in ("paper", "qinglv", "nocturne"):
        # 桌面真实登录态复拍（含滚动后底部）。
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, ignore_https_errors=True)
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.goto(BASE + theme + "/#account", wait_until="domcontentloaded")
        login(page, theme + " desktop")
        page.screenshot(path=str(OUT / ("remote-" + theme + "-dashboard.png")))
        geo = page.locator("#account").evaluate("e=>{e.scrollTop=e.scrollHeight;return {top:e.scrollTop,max:e.scrollHeight-e.clientHeight,scrollWidth:e.scrollWidth,clientWidth:e.clientWidth,overflowX:getComputedStyle(e).overflowX}}")
        page.wait_for_timeout(350)
        ok(theme + " desktop: scroll to bottom reaches end inside slide", geo["top"] == geo["max"] and geo["max"] > 0, geo)
        ok(theme + " desktop: no visible horizontal scrolling", geo["overflowX"] == "hidden", geo)
        page.screenshot(path=str(OUT / ("remote-" + theme + "-dashboard-bottom.png")))
        ok(theme + " desktop: no page exceptions", not errs, errs)
        ctx.close()

        # 手机真实表单、登录、仪表盘、滚动到底部。
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, is_mobile=True, has_touch=True, ignore_https_errors=True)
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.goto(BASE + theme + "/#account", wait_until="domcontentloaded")
        page.wait_for_timeout(1700)
        page.wait_for_selector("#account-app .auth-form", timeout=10000)
        page.screenshot(path=str(OUT / ("remote-" + theme + "-mobile-auth.png")))
        form = page.locator("#account-app .auth-form")
        fb = form.bounding_box()
        ok(theme + " mobile: real login form fits phone width", fb["x"] >= 0 and fb["x"] + fb["width"] <= 390, fb)
        login(page, theme + " mobile")
        page.screenshot(path=str(OUT / ("remote-" + theme + "-mobile-dashboard.png")))
        geo = page.locator("#account").evaluate("e=>({top:e.scrollTop,max:e.scrollHeight-e.clientHeight,height:e.scrollHeight,client:e.clientHeight,overflowX:getComputedStyle(e).overflowX,windowScroll:window.scrollX,docWidth:document.documentElement.scrollWidth})")
        print("  mobile geometry:", theme, json.dumps(geo))
        ok(theme + " mobile: no page-level horizontal scroll", geo["windowScroll"] == 0 and geo["docWidth"] <= 390, geo)
        ok(theme + " mobile: dashboard scrolls in its own stage", geo["max"] > 0 and geo["overflowX"] == "hidden", geo)
        page.locator("#account").evaluate("e=>{e.scrollTop=e.scrollHeight;}")
        page.wait_for_timeout(400)
        bottom = page.locator("#account").evaluate("e=>({top:e.scrollTop,max:e.scrollHeight-e.clientHeight})")
        ok(theme + " mobile: final account explanation reachable", bottom["top"] == bottom["max"], bottom)
        page.screenshot(path=str(OUT / ("remote-" + theme + "-mobile-dashboard-bottom.png")))
        ok(theme + " mobile: no page exceptions", not errs, errs)
        ctx.close()
    browser.close()
    print("RESPONSIVE_PREVIEW_OK", len(checks), "checks")
