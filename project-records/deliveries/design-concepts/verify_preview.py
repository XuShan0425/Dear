"""验收三套设计方案的同源真实门户：注册、错误、登录、刷新恢复、退出。

这是设计验收脚本，不是常驻业务代码；只在既有的内网试用服务上创建一个随机 QA 账号。
密码仅在进程内生成，不写入脚本、日志或仓库。证书仅在本机浏览器上下文中忽略校验，
因为当前试用 HTTPS 使用 Caddy 内部 CA（其公开根证书在 remote-trial 交付中）。
"""
from datetime import datetime
from pathlib import Path
import json
import os
import secrets
import sys

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

BASE = "https://192.168.0.115:8443/concepts/"
OUT = Path(__file__).resolve().parent
USERNAME = "designqa_" + datetime.now().strftime("%H%M%S")
PASSWORD = "Aa1!" + secrets.token_hex(10)
# 仅用于紧接着的移动端验收；由调用者把凭据写入仓库外的系统临时文件。
CREDS_FILE = os.environ.get("DEAR_PREVIEW_CREDS", "")
if CREDS_FILE:
    Path(CREDS_FILE).write_text(json.dumps({"username": USERNAME, "password": PASSWORD}), encoding="utf-8")
checks = []

def ok(label, condition, detail=""):
    if not condition:
        raise AssertionError(label + (" :: " + str(detail) if detail else ""))
    checks.append(label)
    print("PASS", label)

def app_text(page):
    return page.locator("#account-app").inner_text()

def wait_auth(page):
    page.wait_for_selector("#account-app .auth-form", timeout=10000)

def fill_credentials(page, username, password):
    page.locator("#auth-username").fill(username)
    page.locator("#auth-password").fill(password)

def submit(page):
    page.locator("#account-app .auth-form button[type=submit]").click()

def login_with_error_check(page, theme):
    wait_auth(page)
    page.locator("#auth-tab-login").click()
    fill_credentials(page, USERNAME, "Wrong-password-2026!")
    submit(page)
    page.wait_for_selector("#auth-alert", timeout=10000)
    error_text = page.locator("#auth-alert").inner_text()
    ok(theme + ": wrong password shows a visible inline error", len(error_text.strip()) > 0, error_text)
    print("  error_text:", error_text)
    page.screenshot(path=str(OUT / ("remote-" + theme + "-auth-error.png")))
    page.locator("#auth-password").fill(PASSWORD)
    submit(page)
    page.wait_for_selector("#account-app .dash", timeout=10000)
    page.wait_for_timeout(1600)
    text = app_text(page)
    ok(theme + ": real login reaches account dashboard", USERNAME in text and "退出登录" in text)
    ok(theme + ": password is absent from visible dashboard", PASSWORD not in text and "Wrong-password" not in text)
    ok(theme + ": only sessionStorage has the session key", len(page.evaluate("Object.keys(sessionStorage)")) >= 1 and len(page.evaluate("Object.keys(localStorage)")) == 0, (page.evaluate("Object.keys(sessionStorage)"), page.evaluate("Object.keys(localStorage)")))
    token = page.evaluate("Object.values(sessionStorage)[0]")
    ok(theme + ": bearer token is not reflected in URL or visible text", token not in page.url and token not in text)
    print("  dashboard_text:", text.replace("\n", " / ")[:1600])
    geom = page.locator("#account").evaluate("e=>({top:e.scrollTop,height:e.scrollHeight,client:e.clientHeight,width:e.scrollWidth,inner:e.clientWidth})")
    print("  geometry:", json.dumps(geom))
    page.screenshot(path=str(OUT / ("remote-" + theme + "-dashboard.png")))
    # 滚动账户页本身（不是整窗），检查较长说明卡也能完整到达且未被底部导航永久遮挡。
    page.locator("#account").evaluate("e=>{e.scrollTop=e.scrollHeight;}")
    page.wait_for_timeout(350)
    page.screenshot(path=str(OUT / ("remote-" + theme + "-dashboard-bottom.png")))
    bottom = page.locator("#account").evaluate("e=>({top:e.scrollTop,max:e.scrollHeight-e.clientHeight})")
    ok(theme + ": long real dashboard can scroll to its end", bottom["max"] > 0 and abs(bottom["top"] - bottom["max"]) <= 1, bottom)
    page.locator("#account").evaluate("e=>{e.scrollTop=0;}")
    page.wait_for_timeout(150)
    return text

def test_logout_and_reload(page, theme):
    page.get_by_role("button", name="退出登录", exact=True).click()
    # resetSession() 回到认证视图，把退出结果渲染为 #auth-notice（不是独立 notice-card）。
    page.wait_for_selector("#auth-notice", timeout=10000)
    page.wait_for_timeout(500)
    text = app_text(page)
    ok(theme + ": logout reaches explicit signed-out notice", "已退出登录" in text, text[:300])
    ok(theme + ": logout removes stored session", len(page.evaluate("Object.keys(sessionStorage)")) == 0, page.evaluate("Object.keys(sessionStorage)"))
    page.reload(wait_until="domcontentloaded")
    wait_auth(page)
    ok(theme + ": reload after logout returns to login form", page.locator("#auth-tab-login").get_attribute("aria-selected") == "true")

def open_account(browser, theme):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900}, ignore_https_errors=True)
    page = ctx.new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto(BASE + theme + "/#account", wait_until="domcontentloaded")
    page.wait_for_timeout(1800)
    return ctx, page, errs

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    print("QA_ACCOUNT", USERNAME)
    ctx, page, errs = open_account(browser, "paper")
    wait_auth(page)
    preview = app_text(page)
    ok("paper: reachable portal replaces local-only placeholder", "欢迎回来" in preview and "404" not in preview)
    ok("paper: real privacy links exist", page.locator("a[href*=privacy]").count() >= 2)
    page.locator("#auth-tab-register").click()
    fill_credentials(page, USERNAME, PASSWORD)
    submit(page)
    page.wait_for_selector("#auth-notice", timeout=10000)
    notice = page.locator("#auth-notice").inner_text()
    ok("paper: real registration through UI succeeds", "注册成功" in notice and page.locator("#auth-tab-login").get_attribute("aria-selected") == "true", notice)
    ok("paper: registration clears password before login", page.locator("#auth-password").input_value() == "")
    print("  registration_notice:", notice)
    login_with_error_check(page, "paper")
    page.reload(wait_until="domcontentloaded")
    page.wait_for_selector("#account-app .dash", timeout=10000)
    page.wait_for_timeout(1400)
    ok("paper: refresh restores the real session from tab storage", USERNAME in app_text(page))
    test_logout_and_reload(page, "paper")
    ok("paper: no uncaught browser exceptions", not errs, errs)
    ctx.close()

    for theme in ("qinglv", "nocturne"):
        ctx, page, errs = open_account(browser, theme)
        text = login_with_error_check(page, theme)
        ok(theme + ": same account works across independently designed pages", USERNAME in text)
        page.screenshot(path=str(OUT / ("remote-" + theme + "-dashboard.png")))
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#account-app .dash", timeout=10000)
        page.wait_for_timeout(1300)
        ok(theme + ": authenticated refresh keeps dashboard", USERNAME in app_text(page))
        test_logout_and_reload(page, theme)
        ok(theme + ": no uncaught browser exceptions", not errs, errs)
        ctx.close()

    # 真实点击门户生成的隐私链接；元页面把原型目录转到既有完整隐私说明。
    ctx, page, errs = open_account(browser, "paper")
    wait_auth(page)
    link = page.locator("#account-app a[href*=privacy]").first
    href = link.get_attribute("href")
    print("PORTAL_PRIVACY_HREF", href)
    link.click()
    page.wait_for_url("**/privacy.html", timeout=10000)
    page.wait_for_timeout(1200)
    ok("portal privacy link reaches existing full policy", "隐私" in page.locator("body").inner_text())
    print("PRIVACY_FINAL_URL", page.url)
    ctx.close()
    browser.close()
    print("PREVIEW_QA_OK", len(checks), "checks")
