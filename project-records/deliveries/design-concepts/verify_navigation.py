"""真实浏览器检查：《素笺》《青绿》《夜航》的演示导航（非视觉像素断言）。
用法：PYTHONUTF8=1 python -u project-records/deliveries/design-concepts/verify_navigation.py
依赖：Windows 已安装的 Playwright + Chromium；只访问现有局域网试用站点，不注册/登录/写库。
覆盖：按钮、键盘、圆点、hashchange、输入焦点保护、滚轮、手机点按、reduced-motion。
不覆盖：真实触摸手势、Safari/Firefox、屏幕阅读器播报质量；这些是已声明边界。
"""
from playwright.sync_api import sync_playwright
BASE = "https://192.168.0.115:8443/concepts/"
THEMES = ("paper", "qinglv", "nocturne")
SLIDES = ["cover", "meet", "talk", "listen", "start", "privacy", "account"]
passed = 0

def ok(cond, label):
    global passed
    if not cond:
        raise AssertionError(label)
    passed += 1
    print("PASS", label)

def active(page):
    return page.locator(".slide.is-active").get_attribute("id")

def deck_index(page):
    return page.locator("[data-deck]").get_attribute("data-index")

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for theme in THEMES:
        errors = []
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, ignore_https_errors=True)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE + theme + "/", wait_until="domcontentloaded")
        page.wait_for_selector("[data-deck][data-index='0']")
        page.wait_for_timeout(260)
        ok(active(page) == "cover" and page.url.endswith("#cover"), theme + " opens on cover")
        ok(page.locator(".deck-dot").count() == 7, theme + " renders seven chapter dots")
        ok(page.locator(".slide[aria-hidden='false']").count() == 1, theme + " has one visible slide")
        ok(page.locator(".slide[inert]").count() == 6, theme + " removes six hidden slides from focus/AT order")
        ok(page.locator("[data-total]").first.inner_text() == "07", theme + " declares seven total pages")
        ok(page.locator("[data-deck-prev]").is_disabled(), theme + " disables previous on first page")
        page.locator("[data-deck-next]").click()
        page.wait_for_timeout(180)
        ok(active(page) == "meet" and deck_index(page) == "1", theme + " next button advances to meet")
        ok(page.locator("[data-current]").first.inner_text() == "02", theme + " updates chapter counter")
        ok(page.locator("[data-deck-live]").inner_text().startswith("第 2 页，共 7 页"), theme + " announces new chapter via live region")
        # 点按后焦点留在控制按钮上；键盘快捷键有意不劫持按钮/表单，先移开焦点模拟回到正文。
        page.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(180)
        ok(active(page) == "talk", theme + " ArrowRight advances to talk")
        page.keyboard.press("ArrowLeft")
        page.wait_for_timeout(180)
        ok(active(page) == "meet", theme + " ArrowLeft returns to meet")
        page.locator(".deck-dot").nth(3).click()
        page.wait_for_timeout(180)
        ok(active(page) == "listen" and page.url.endswith("#listen"), theme + " fourth dot jumps to listen")
        page.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
        page.keyboard.press("End")
        page.wait_for_timeout(200)
        ok(active(page) == "account" and page.locator("[data-deck-next]").is_disabled(), theme + " End reaches account and disables next")
        field = page.locator("#account-app input").first
        field.wait_for(state="visible", timeout=7000)
        field.focus()
        page.keyboard.press("ArrowLeft")
        page.keyboard.press("Home")
        page.wait_for_timeout(140)
        ok(active(page) == "account", theme + " navigation keys do not hijack focused account input")
        page.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
        page.evaluate("location.hash='#privacy'")
        page.wait_for_timeout(240)
        ok(active(page) == "privacy", theme + " hashchange opens privacy")
        page.keyboard.press("Home")
        page.wait_for_timeout(180)
        ok(active(page) == "cover", theme + " Home returns to cover")
        # 滚轮只对当前封面测一次，等待防惯性锁释放。
        page.wait_for_timeout(780)
        page.mouse.move(620, 420)
        page.mouse.wheel(0, 120)
        page.wait_for_timeout(260)
        ok(active(page) == "meet", theme + " desktop wheel advances one non-overflowing chapter")
        ok(not errors, theme + " desktop interactions raised no page exceptions")
        ctx.close()

        # 手机只验证真实点按和逻辑宽度；触摸滑动/真机另列边界。
        m = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, ignore_https_errors=True)
        mp = m.new_page()
        merrors = []
        mp.on("pageerror", lambda e: merrors.append(str(e)))
        mp.goto(BASE + theme + "/", wait_until="domcontentloaded")
        mp.wait_for_selector("[data-deck][data-index='0']")
        mp.wait_for_timeout(240)
        mp.locator("[data-deck-next]").click()
        mp.wait_for_timeout(220)
        ok(active(mp) == "meet", theme + " phone tap advances to meet")
        mp.locator("[data-deck-prev]").click()
        mp.wait_for_timeout(220)
        ok(active(mp) == "cover", theme + " phone tap returns to cover")
        ok(mp.evaluate("document.documentElement.scrollWidth===390"), theme + " phone page has no document-level horizontal overflow")
        ok(not merrors, theme + " phone navigation raised no page exceptions")
        m.close()

    # 降低动效偏好：仍能正常换页且当前页实际可见。
    rm = browser.new_context(viewport={"width": 1366, "height": 900}, reduced_motion="reduce", ignore_https_errors=True)
    rp = rm.new_page()
    rp.goto(BASE + "nocturne/", wait_until="domcontentloaded")
    rp.wait_for_selector("[data-deck][data-index='0']")
    rp.locator("[data-deck-next]").click()
    rp.wait_for_timeout(160)
    opacity = rp.locator("#meet").evaluate("e=>getComputedStyle(e).opacity")
    ok(active(rp) == "meet" and opacity == "1", "reduced-motion preference keeps navigation functional and content visible")
    rm.close()
    browser.close()

print(f"NAVIGATION_QA_OK {passed} checks")
