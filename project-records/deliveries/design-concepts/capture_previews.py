"""从真实试用站截取三版桌面前台封面；仅生成选择入口缩略图与交付截图，不改站点业务。"""
from io import BytesIO
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright

OUT = Path("project-records/deliveries/design-concepts")
WEB = Path("docs/concepts/assets")
WEB.mkdir(parents=True, exist_ok=True)
BASE = "https://192.168.0.115:8443/concepts/"
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for name, title in (("paper", "素笺"), ("qinglv", "青绿"), ("nocturne", "夜航")):
        ctx = browser.new_context(viewport={"width":1366,"height":900}, device_scale_factor=1, ignore_https_errors=True)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE + name + "/", wait_until="domcontentloaded")
        page.wait_for_selector("[data-deck][data-index='0']")
        page.wait_for_timeout(2600)
        raw = page.screenshot(path=str(OUT / f"final-{name}-cover.png"))
        image = Image.open(BytesIO(raw)).convert("RGB")
        # 展示图只去掉截图空白，不重绘、不叠加任何文案；原页面才是可交互原件。
        image.save(WEB / f"{name}.jpg", quality=88, optimize=True, progressive=True)
        print("CAPTURE", name, title, image.size, "errors", errors)
        ctx.close()
    browser.close()
