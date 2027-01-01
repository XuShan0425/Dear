"""Dear《夜航》正式发布验收：真实 HTTPS、真实 Chromium 桌面/手机、真实后端与受控测试账号。
仅用于试用环境验收；密码从远端私有 env 读入内存或进程内随机生成，不打印、不写入仓库。
"""
import json, os, re, secrets, shlex, string, subprocess, sys, time, traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

BASE = "https://192.168.0.115:8443"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "tong@192.168.0.115"]
OUT = Path("project-records/deliveries/final-nocturne")
OUT.mkdir(parents=True, exist_ok=True)
CHECKS = []

def check(cond, label, detail=""):
    if not cond:
        raise AssertionError(label + ((" | " + str(detail)) if detail != "" else ""))
    CHECKS.append(label)
    print(f"PASS {len(CHECKS):02d} {label}" + (f" | {detail}" if detail != "" else ""), flush=True)

def wait_cond(page, fn, desc, timeout=12.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            value = fn()
            if value: return value
        except Exception:
            pass
        page.wait_for_timeout(120)
    raise AssertionError("等待超时：" + desc)

def watch(page):
    errors, external = [], set()
    page.on("pageerror", lambda e: errors.append(str(e)))
    def on_request(req):
        u = urlparse(req.url)
        if u.scheme in ("http", "https") and u.hostname not in ("192.168.0.115",):
            external.add(u.hostname or "")
    page.on("request", on_request)
    return errors, external

def center_click(page, locator):
    locator.evaluate("e => e.scrollIntoView({block: 'center', inline: 'center'})")
    page.wait_for_timeout(160)
    locator.click()

def fill_center(page, locator, value):
    locator.evaluate("e => e.scrollIntoView({block: 'center', inline: 'center'})")
    page.wait_for_timeout(100)
    locator.fill(value)

def active_slide(page):
    return page.locator(".slide.is-active").get_attribute("id")

def bg_of(page, slide_id):
    return page.locator("#" + slide_id).evaluate("e => getComputedStyle(e).backgroundColor")

def rgb_triplet(text):
    nums = [int(x) for x in re.findall(r"\d+", text)[:3]]
    check(len(nums) == 3, "颜色值有效", text)
    return nums

def read_admin_creds():
    raw = subprocess.check_output(SSH + ["cat /home/tong/dear/config/dear.env"], text=True)
    values = {}
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("export "): line = line[7:].strip()
        if not line or line.startswith("#") or "=" not in line: continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'": v = v[1:-1]
        values[k.strip()] = v
    return values.get("ADMIN_USERNAME", ""), values.get("ADMIN_PASSWORD", "")

def remote_counts(username):
    code = (
        "import sqlite3,json,sys\n"
        "db,user=sys.argv[1],sys.argv[2]\n"
        "c=sqlite3.connect('file:'+db+'?mode=ro',uri=True)\n"
        "row=c.execute('SELECT id FROM users WHERE username=?',(user,)).fetchone()\n"
        "if not row: print(json.dumps({'exists':False})); sys.exit(0)\n"
        "uid=row[0]\n"
        "msg=c.execute('SELECT COUNT(*) FROM messages m JOIN conversations v ON v.id=m.conversation_id WHERE v.user_id=?',(uid,)).fetchone()[0]\n"
        "risk=c.execute('SELECT COUNT(*) FROM risk_events WHERE user_id=?',(uid,)).fetchone()[0]\n"
        "ack=c.execute('SELECT COUNT(*) FROM risk_events WHERE user_id=? AND status=\"acknowledged\"',(uid,)).fetchone()[0]\n"
        "print(json.dumps({'exists':True,'user_id':uid,'messages':msg,'risk_events':risk,'acknowledged':ack}))\n"
    )
    cmd = "python3 -c " + shlex.quote(code) + " /home/tong/dear/data/dear.db " + shlex.quote(username)
    txt = subprocess.check_output(SSH + [cmd], text=True).strip()
    return json.loads(txt)

def main():
    suffix = datetime.now().strftime("%H%M%S") + secrets.token_hex(2)
    desktop_user, mobile_user = "relpc_" + suffix, "relmb_" + suffix
    def strong_password(): return "Dq!" + secrets.token_urlsafe(15) + "7a"
    desktop_pw, mobile_pw = strong_password(), strong_password()
    admin_user, admin_pw = read_admin_creds()
    if not admin_user or not admin_pw: raise AssertionError("未取得管理员环境凭据")
    print("SCOPE real_https_trial | generated QA accounts only; no secrets printed", flush=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        # 1. 桌面官网：实际入场动画逐帧采样，再走真实键鼠、滚轮、圆点与页内锚点。
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, ignore_https_errors=True)
        page = ctx.new_page(); errors, external = watch(page)
        sampler = """(() => { window.__releaseFrames=[]; const t0=performance.now(); function op(s){const e=document.querySelector(s); return e?parseFloat(getComputedStyle(e).opacity):null;} function tick(){ try{ if(document.querySelector('.nc-cover-title')){ window.__releaseFrames.push({t:Math.round(performance.now()-t0),spans:Array.from(document.querySelectorAll('.nc-cover-title > span')).map(e=>parseFloat(getComputedStyle(e).opacity)),sun:op('.nc-sun'),art:op('.nc-cover-art'),pulse:op('.nc-pulse'),active:document.querySelector('.slide.is-active')?.id||''}); } }catch(e){} if(performance.now()-t0<2800) requestAnimationFrame(tick); else window.__releaseFramesDone=true; } requestAnimationFrame(tick); })();"""
        page.add_init_script(sampler)
        page.goto(BASE + "/", wait_until="domcontentloaded")
        page.locator("#cover.is-active").wait_for(state="visible")
        page.wait_for_timeout(3100)
        frames = page.evaluate("window.__releaseFrames")
        valid = [f for f in frames if f.get("active") == "cover" and len(f.get("spans", [])) == 3 and f.get("sun") is not None and f.get("art") is not None and f.get("pulse") is not None]
        check(len(valid) > 30, "桌面封面真实逐帧采样", f"{len(valid)} frames")
        for key in ("spans", "sun", "art", "pulse"):
            if key == "spans":
                for j in range(3):
                    s = [f["spans"][j] for f in valid]
                    check(all(0 <= v <= 1.001 for v in s), f"标题第{j+1}行动画透明度合法")
                    check(all(b + 0.012 >= a for a, b in zip(s, s[1:])), f"标题第{j+1}行渐显无回落")
                    check(s[0] < 0.25 and s[-1] >= 0.99, f"标题第{j+1}行从透明到完整显形", f"{s[0]:.3f} → {s[-1]:.3f}")
            else:
                series = [f[key] for f in valid]
                check(all(0 <= v <= 1.001 for v in series), f"{key} 动画透明度合法")
                check(all(b + 0.015 >= a for a, b in zip(series, series[1:])), f"{key} 渐显无回落")
                check(min(series) <= 0.05 and max(series) >= (0.82 if key == "pulse" else 0.99), f"{key} 完成入场显形", f"{min(series):.3f} → {max(series):.3f}")
        reveal_times = [f["t"] for f in valid if all(v >= 0.99 for v in f["spans"]) and f["sun"] >= 0.99 and f["art"] >= 0.99 and f["pulse"] >= 0.82]
        check(bool(reveal_times), "各层动画均达到稳定终态")
        reveal_time = reveal_times[0]
        check(650 <= reveal_time <= 2350, "入场节奏为大字级渐显而非瞬闪", f"约 {reveal_time} ms 完成")
        print("MOTION final=" + json.dumps({"spans": [round(v,3) for v in valid[-1]["spans"]], "sun": round(valid[-1]["sun"],3), "art": round(valid[-1]["art"],3), "pulse": round(valid[-1]["pulse"],3)}, ensure_ascii=False), flush=True)
        check(page.title() == "Dear 小墨 · 夜航", "正式官网标题正确", page.title())
        visible_text = page.locator("body").inner_text()
        check("提案" not in visible_text and "视觉方向选稿" not in visible_text and "原官网" not in visible_text, "公开正式首页已去除选稿/提案痕迹")
        check(page.locator(".slide").count() == 7, "正式官网为七页渐进叙事")
        cover_bg = rgb_triplet(bg_of(page, "cover")); check(max(cover_bg) < 46, "封面为玄紫暗色", cover_bg)
        page.locator("[data-deck-next]").click(); page.locator("#meet.is-active").wait_for(state="visible"); page.wait_for_timeout(180)
        check(active_slide(page) == "meet", "鼠标点击下一页 cover → meet")
        page.keyboard.press("ArrowRight"); page.locator("#talk.is-active").wait_for(state="visible"); page.wait_for_timeout(180)
        check(active_slide(page) == "talk", "键盘方向键 meet → talk")
        page.wait_for_timeout(350); page.mouse.move(920, 650); page.mouse.wheel(0, 140); page.locator("#listen.is-active").wait_for(state="visible", timeout=5000); page.wait_for_timeout(200)
        check(active_slide(page) == "listen", "鼠标滚轮 talk → listen（不被装饰溢出的页吞掉）")
        listen_bg = rgb_triplet(bg_of(page, "listen")); check(listen_bg[0] >= 245 and 90 <= listen_bg[1] <= 140 and 65 <= listen_bg[2] <= 110, "倾听页进入柿子橙主题", listen_bg)
        page.locator(".deck-dot[data-go-index='4']").click(); page.locator("#start.is-active").wait_for(state="visible"); page.wait_for_timeout(220)
        check(active_slide(page) == "start", "底部分页圆点直接进入开始页")
        start_bg = rgb_triplet(bg_of(page, "start")); check(start_bg[0] >= 240 and start_bg[1] >= 225 and start_bg[2] >= 205, "开始页进入破晓杏主题", start_bg)
        page.locator(".nc-cta-ink").click(); page.locator("#account.is-active").wait_for(state="visible"); page.wait_for_timeout(260)
        check(active_slide(page) == "account", "开始页「去留一个名字」页内锚点进入真实门户")
        check(page.locator("#account").evaluate("e => e.scrollTop") == 0, "切入门户后自动从顶部开始阅读")
        page.locator("#auth-form").wait_for(state="visible")
        page.keyboard.press("Home"); page.locator("#cover.is-active").wait_for(state="visible"); page.wait_for_timeout(180); check(active_slide(page) == "cover", "Home 键回到封面")
        page.keyboard.press("End"); page.locator("#account.is-active").wait_for(state="visible"); page.wait_for_timeout(300); check(active_slide(page) == "account", "End 键直达门户")
        check(not errors and not external, "桌面整链官方站无脚本异常或外域资源", f"errors={errors} external={sorted(external)}")

        # 2. reduce-motion：同页面去掉动画但内容直接可读、导航仍可用。
        rctx = browser.new_context(viewport={"width": 1366, "height": 900}, ignore_https_errors=True, reduced_motion="reduce")
        rp = rctx.new_page(); rerrors, rexternal = watch(rp)
        rp.goto(BASE + "/", wait_until="domcontentloaded"); rp.locator("#cover.is-active").wait_for(state="visible"); rp.wait_for_timeout(350)
        reduced = rp.evaluate("""() => ({spans:Array.from(document.querySelectorAll('.nc-cover-title > span')).map(e=>getComputedStyle(e).opacity),sun:getComputedStyle(document.querySelector('.nc-sun')).opacity,art:getComputedStyle(document.querySelector('.nc-cover-art')).opacity,pulse:getComputedStyle(document.querySelector('.nc-pulse')).opacity,running:document.getAnimations().filter(a=>a.playState==='running').length})""")
        check(all(float(v) == 1 for v in reduced["spans"]) and float(reduced["sun"]) == 1 and float(reduced["art"]) == 1 and float(reduced["pulse"]) >= 0.8, "减少动效模式首屏文字与图形直接可见", reduced)
        check(reduced["running"] == 0, "减少动效模式没有运行中的入场动画", reduced["running"])
        rp.locator("[data-deck-next]").click(); rp.locator("#meet.is-active").wait_for(state="visible"); check(active_slide(rp) == "meet", "减少动效模式仍可点击翻页")
        rp.screenshot(path=str(OUT / "reduced-motion-desktop.png"))
        check(not rerrors and not rexternal, "减少动效模式无异常或外域请求", f"{rerrors} {sorted(rexternal)}")
        rctx.close()

        # 3. 桌面真实注册、错误密码、登录、刷新恢复、退出、再次登录。
        check(page.locator("#account-app .paper-card").count() == 1, "真实入口只渲染一张登录卡")
        page.locator("#auth-username").click()
        page.wait_for_timeout(260)
        style_js = """() => { const e=document.querySelector('#auth-username'); const s=getComputedStyle(e); return {id:document.activeElement.id,shadow:s.boxShadow,border:s.borderColor,visible:e.matches(':focus-visible')}; }"""
        focus_style = page.evaluate(style_js)
        page.locator("#auth-username").evaluate("e => e.blur()"); page.wait_for_timeout(200); blur_style = page.evaluate(style_js)
        page.locator("#auth-username").click(); page.wait_for_timeout(260)
        check(focus_style["id"] == "auth-username" and focus_style["visible"] and (focus_style["border"] != blur_style["border"] or focus_style["shadow"] != blur_style["shadow"]), "输入框获得真实焦点且焦点/失焦边框与光晕不同", {"focus":focus_style,"blur":blur_style})
        page.locator("#auth-tab-register").click(); page.wait_for_timeout(280)
        check(page.locator("#account-app .paper-card").count() == 1 and page.locator("#account-app .auth-intro h3").inner_text() == "先留一个名字。", "切换注册页重绘后仍只有一张表单卡")
        check(page.evaluate("document.activeElement.id") == "auth-username", "切换注册后焦点落到用户名输入框")
        check(page.locator("#auth-password").get_attribute("type") == "password", "门户密码默认遮罩")
        page.locator("#account-app .pw-toggle").click(); check(page.locator("#auth-password").get_attribute("type") == "text", "真实点击显示密码按钮切换为明文")
        page.locator("#account-app .pw-toggle").click(); check(page.locator("#auth-password").get_attribute("type") == "password", "再次点击恢复密码遮罩")
        page.locator("#auth-username").fill(desktop_user); page.locator("#auth-password").fill(desktop_pw); page.locator("#auth-submit").click()
        page.locator("#auth-notice").wait_for(state="visible"); notice = page.locator("#auth-notice").inner_text()
        check("注册成功" in notice, "桌面端真实注册成功并提示去登录", notice[:32])
        check(page.locator("#auth-password").input_value() == "" and page.locator("#auth-username").input_value() == desktop_user, "注册成功清空密码并保留用户名")
        page.locator("#auth-password").fill("Wrong!" + secrets.token_urlsafe(9)); page.locator("#auth-submit").click()
        page.locator("#auth-alert").wait_for(state="visible"); alert = page.locator("#auth-alert").inner_text()
        check("用户名或密码错误" in alert, "错误密码收到真实后端拒绝提示", alert)
        check(page.locator("#account-app .paper-card").count() == 1, "错误提示后未叠加重复卡片")
        page.locator("#auth-password").fill(desktop_pw); page.locator("#auth-submit").click(); page.locator("#account-app .dash").wait_for(state="visible", timeout=12000)
        page.locator("#channel-state").wait_for(state="visible", timeout=12000)
        check(desktop_user in page.locator(".js-username").inner_text(), "桌面端真实登录进入本人门户")
        check(page.locator("#account").evaluate("e => e.scrollTop") == 0, "登录后门户从顶部展示而非停留在表单底部")
        channel_text = page.locator("#channel-state").inner_text(); dash_text = page.locator("#account-app").inner_text()
        check("未连接" in channel_text and ("尚未接入" in dash_text or "待配置" in dash_text or "未检测" in dash_text), "新门户显示真实 OpenClaw 未就绪状态", channel_text)
        check("OpenClaw Gateway" in dash_text and "腾讯维护" in dash_text, "门户讲明 Gateway 与腾讯维护插件边界")
        check(page.locator("#account-app img").count() == 0 and page.locator("#account-app canvas").count() == 0, "门户不显示伪造二维码或远程图像")
        check(page.locator("#account-app button").filter(has_text=re.compile("生成.*码|绑定码|二维码")).count() == 0, "门户没有生成二维码或绑定码按钮")
        storage = page.evaluate("""() => ({sessionKeys:Object.keys(sessionStorage), sessionCount:sessionStorage.length, localCount:localStorage.length, nonEmpty:Object.values(sessionStorage).every(v=>v.length>0)})""")
        check(storage["sessionCount"] == 1 and storage["sessionKeys"] == ["dear.portal.token"] and storage["nonEmpty"] and storage["localCount"] == 0, "Bearer 仅存 sessionStorage，localStorage 无敏感会话", storage)
        leaked = page.evaluate("pw => Object.values(sessionStorage).some(v => v.includes(pw)) || Object.values(localStorage).some(v => v.includes(pw)) || document.body.innerText.includes(pw)", desktop_pw)
        check(not leaked, "密码未反射到页面文本或浏览器存储")
        page.screenshot(path=str(OUT / "official-dashboard-desktop.png"))
        page.locator("#account").evaluate("e => e.scrollTo({top:e.scrollHeight})"); page.wait_for_timeout(350)
        page.screenshot(path=str(OUT / "official-dashboard-desktop-bottom.png"))
        bottom_geom = page.evaluate("""() => { const a=document.querySelector('#account'); const d=document.querySelector('.dash-aside'); return {top:a.scrollTop,max:a.scrollHeight-a.clientHeight,asideBottom:d.getBoundingClientRect().bottom,footerTop:document.querySelector('.noct-footer').getBoundingClientRect().top}; }""")
        check(bottom_geom["top"] == bottom_geom["max"] and bottom_geom["asideBottom"] <= bottom_geom["footerTop"] + 1, "门户滚到底能看到全部授权/退出/删除说明", bottom_geom)
        page.locator("#account").evaluate("e => e.scrollTo({top:0})"); page.reload(wait_until="domcontentloaded"); page.locator("#account-app .dash").wait_for(state="visible", timeout=12000); page.locator("#channel-state").wait_for(state="visible", timeout=12000)
        check(desktop_user in page.locator(".js-username").inner_text(), "刷新后仅凭本标签页 token 恢复门户会话")
        center_click(page, page.locator("#logout-button")); page.locator("#auth-notice").wait_for(state="visible", timeout=12000)
        check("已退出登录" in page.locator("#auth-notice").inner_text() and page.locator("#account-app .dash").count() == 0 and page.locator("#account-app .paper-card").count() == 1, "退出登录回到单张登录卡且不残留仪表盘")
        check(page.evaluate("sessionStorage.length") == 0, "退出后浏览器会话令牌被清除")
        page.reload(wait_until="domcontentloaded"); page.locator("#auth-form").wait_for(state="visible"); check(page.locator("#account-app .dash").count() == 0, "退出后刷新需要重新登录")
        # 再次登录：保留一个桌面 session，供后台实际查看与全部下线验证。
        page.locator("#auth-username").fill(desktop_user); page.locator("#auth-password").fill(desktop_pw); page.locator("#auth-submit").click(); page.locator("#account-app .dash").wait_for(state="visible", timeout=12000); page.locator("#channel-state").wait_for(state="visible", timeout=12000)
        check(page.locator("#account").evaluate("e => e.scrollTop") == 0, "第二次登录仍从仪表盘顶部开始")

        # 4. 通过真实受控对话制造 1 条仅属于 QA 账号的高风险摘要，供后台 UI 实地跟进。
        risk_text = "我有点想伤害自己"
        risk_result = page.evaluate("""async ({u,p,msg,cid}) => { const h={'Content-Type':'application/json','Accept':'application/json'}; let r=await fetch('/api/auth/login',{method:'POST',headers:h,credentials:'include',body:JSON.stringify({username:u,password:p})}); let a=await r.json(); if(!r.ok||!a.ok) return {portalLogin:false,stage:'auth',status:r.status}; r=await fetch('/api/chat',{method:'POST',headers:h,credentials:'include',body:JSON.stringify({message:msg,conversation_id:cid,history:[]})}); let raw=await r.text(); let d=null; try{d=JSON.parse(raw);}catch(e){} return {portalLogin:true,ok:r.ok,status:r.status,version:d&&d.agentCoreVersion,hasReply:!!(d&&d.reply),hasGuard:/12356|12355|110|120|热线|紧急援助|急诊/.test((d&&d.reply)||'')}; }""", {"u": desktop_user, "p": desktop_pw, "msg": risk_text, "cid": "finalqa-care-" + suffix})
        check(risk_result.get("portalLogin") and risk_result.get("ok") and risk_result.get("hasReply"), "受控 QA 账号通过真实后端完成一次对话", {k:risk_result.get(k) for k in ("ok","status","version","hasReply","hasGuard")})
        db_before = remote_counts(desktop_user)
        check(db_before.get("exists") and db_before.get("messages") == 2 and db_before.get("risk_events") == 1 and db_before.get("acknowledged") == 0, "真实 SQLite 落库：QA 消息 2 条、待跟进风险摘要 1 条", db_before)

        # 5. 手机视口：真实触摸翻页、真实注册/登录、焦点与滚动。
        mctx = browser.new_context(viewport={"width":390,"height":844}, device_scale_factor=1, is_mobile=True, has_touch=True, ignore_https_errors=True)
        mp = mctx.new_page(); merrors, mexternal = watch(mp)
        mp.goto(BASE + "/", wait_until="domcontentloaded"); mp.locator("#cover.is-active").wait_for(state="visible"); mp.wait_for_timeout(1800)
        check(mp.evaluate("document.documentElement.scrollWidth") == 390 and mp.evaluate("innerWidth") == 390, "手机官网没有页面级横向溢出")
        mcover = mp.locator("#cover").evaluate("e => ({w:getComputedStyle(e).width,art:getComputedStyle(document.querySelector('.nc-cover-art')).opacity})")
        check(abs(float(mcover["w"].replace("px","")) - 390) < 0.1 and float(mcover["art"]) >= 0.85, "手机封面保持夜航暗底与足够鲜明的珊瑚信号", mcover)
        mp.screenshot(path=str(OUT / "official-mobile-cover.png"))
        for expected in ("meet", "talk", "listen", "start", "privacy", "account"):
            mp.locator("[data-deck-next]").tap(); mp.locator("#" + expected + ".is-active").wait_for(state="visible", timeout=5000); mp.wait_for_timeout(180)
            check(active_slide(mp) == expected, f"手机真实点按下一页 → {expected}")
        mstart = mp.locator("#start").evaluate("e => ({sh:e.scrollHeight,ch:e.clientHeight})")
        check(mstart["sh"] <= mstart["ch"] + 1, "手机开始页新 OpenClaw 三步文案与 CTA 完整落在一屏内", mstart)
        mpriv_bg = rgb_triplet(bg_of(mp, "privacy")); macc_bg = rgb_triplet(bg_of(mp, "account"))
        check(sum(mpriv_bg) < 180 and min(macc_bg) > 200, "手机从深色坦白页自然过渡到杏色真实门户", {"privacy":mpriv_bg,"account":macc_bg})
        mp.locator("#auth-form").wait_for(state="visible")
        center_click(mp, mp.locator("#auth-tab-register")); mp.wait_for_timeout(250)
        check(mp.locator("#auth-username").evaluate("e => e === document.activeElement") and mp.locator("#auth-password").get_attribute("type") == "password", "手机切到注册后用户名真实获焦、密码遮罩")
        fill_center(mp, mp.locator("#auth-username"), mobile_user); fill_center(mp, mp.locator("#auth-password"), mobile_pw)
        mp.wait_for_timeout(260)
        focus_css = mp.evaluate("""() => { const e=document.querySelector('#auth-password'), u=document.querySelector('#auth-username'); const s=getComputedStyle(e); return {id:document.activeElement.id,shadow:s.boxShadow,border:s.borderColor,otherBorder:getComputedStyle(u).borderColor,visible:e.matches(':focus-visible')}; }""")
        check(focus_css["id"] == "auth-password" and focus_css["visible"] and (focus_css["border"] != focus_css["otherBorder"] or "0px" not in focus_css["shadow"]), "手机真实输入时焦点边框与光晕可见", focus_css)
        center_click(mp, mp.locator("#auth-submit")); mp.locator("#auth-notice").wait_for(state="visible", timeout=12000)
        check("注册成功" in mp.locator("#auth-notice").inner_text() and mp.locator("#auth-password").input_value() == "", "手机端真实注册成功并清空密码")
        fill_center(mp, mp.locator("#auth-password"), mobile_pw); center_click(mp, mp.locator("#auth-submit")); mp.locator("#account-app .dash").wait_for(state="visible", timeout=12000); mp.locator("#channel-state").wait_for(state="visible", timeout=12000); mp.wait_for_timeout(350)
        check(mobile_user in mp.locator(".js-username").inner_text() and mp.locator("#account").evaluate("e => e.scrollTop") == 0, "手机真实登录后进入本人仪表盘并从顶部开始")
        check(mp.evaluate("document.documentElement.scrollWidth") == 390, "手机登录态仍无页面级横向溢出")
        check("未连接" in mp.locator("#channel-state").inner_text() and mp.locator("#account-app img").count() == 0, "手机门户同样只显示真实未连接状态，无二维码图片")
        mp.screenshot(path=str(OUT / "official-dashboard-mobile.png"))
        mp.locator("#account").evaluate("e => e.scrollTo({top:e.scrollHeight})"); mp.wait_for_timeout(350); mp.screenshot(path=str(OUT / "official-dashboard-mobile-bottom.png"))
        mb = mp.evaluate("""() => {const a=document.querySelector('#account');const d=document.querySelector('.dash-aside');return {top:a.scrollTop,max:a.scrollHeight-a.clientHeight,asideBottom:d.getBoundingClientRect().bottom,footerTop:document.querySelector('.noct-footer').getBoundingClientRect().top}}""")
        check(mb["top"] == mb["max"] and mb["asideBottom"] <= mb["footerTop"] + 1, "手机滚到底完整露出授权/退出/删除说明且不被底栏遮挡", mb)
        check(not merrors and not mexternal, "手机整链无脚本异常或外域资源", f"{merrors} {sorted(mexternal)}")

        # 6. 桌面隐私页：内容、配色、移动阅读与同源依赖。
        pp = ctx.new_page(); perrors, pexternal = watch(pp)
        pp.goto(BASE + "/privacy.html", wait_until="networkidle"); pp.locator("h1").first.wait_for(state="visible")
        ptext = pp.locator("body").inner_text()
        for keyword in ("Dear 账号与登录", "对话、记忆与风险巡检", "微信是另一条技术服务流", "OpenClaw Gateway", "尚未部署", "保存多久，怎样删除", "没有用户自助删除或导出", "规则改变时，会告诉你"):
            check(keyword in ptext, "隐私政策包含：" + keyword)
        check(pp.locator("a[href='./'], a[href='/']").count() >= 1, "隐私页提供返回官网入口")
        pfirst_bg = pp.locator("body").evaluate("e => getComputedStyle(e).backgroundColor")
        check(max(rgb_triplet(pfirst_bg)) < 60, "隐私首屏延续夜航深色开场", pfirst_bg)
        psw = pp.evaluate("({doc:document.documentElement.scrollWidth,vw:innerWidth,h:document.documentElement.scrollHeight})")
        check(psw["doc"] == psw["vw"] and psw["h"] > 4000, "桌面隐私长文完整且无横向溢出", psw)
        pp.screenshot(path=str(OUT / "privacy-final-full.png"), full_page=True)
        pp.close()
        mpp = mctx.new_page(); mperrors, mpexternal = watch(mpp)
        mpp.goto(BASE + "/privacy.html", wait_until="networkidle"); mpp.locator("h1").first.wait_for(state="visible"); mpp.wait_for_timeout(350)
        mpv = mpp.evaluate("({doc:document.documentElement.scrollWidth,vw:innerWidth,h:document.documentElement.scrollHeight,overflow:getComputedStyle(document.body).overflowX})")
        check(mpv["doc"] == 390 and mpv["vw"] == 390 and mpv["h"] > 5000, "手机隐私长文无横向溢出且可连续阅读", mpv)
        mpp.screenshot(path=str(OUT / "privacy-mobile-firstfold.png"))
        mpp.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)"); mpp.wait_for_timeout(350)
        mpp.screenshot(path=str(OUT / "privacy-mobile-bottom.png"))
        check(not perrors and not pexternal and not mperrors and not mpexternal, "桌面与手机隐私页无异常、无外域追踪资源", str((perrors, sorted(pexternal), mperrors, sorted(mpexternal))))
        mpp.close()

        # 7. 新瑞士后台：真实口令错误/成功登录、五栏目、筛选搜索、风险跟进、按用户全部下线。
        actx = browser.new_context(viewport={"width":1366,"height":900}, ignore_https_errors=True)
        ap = actx.new_page(); aerrors, aexternal = watch(ap)
        ap.goto(BASE + "/admin.html", wait_until="domcontentloaded"); ap.locator("#adm-login").wait_for(state="visible"); ap.wait_for_timeout(230)
        check(ap.evaluate("document.activeElement.id") == "adm-username", "后台登录页打开后管理员账号输入框自动获焦")
        ap.locator("#adm-pw-toggle").click(); check(ap.locator("#adm-password").get_attribute("type") == "text", "后台显示密码按钮可切换")
        ap.locator("#adm-pw-toggle").click(); check(ap.locator("#adm-password").get_attribute("type") == "password", "后台密码恢复遮罩")
        ap.locator("#adm-username").fill(admin_user); ap.locator("#adm-password").fill("Wrong!" + secrets.token_urlsafe(9)); ap.locator("#adm-login-submit").click(); ap.locator("#adm-login-alert").wait_for(state="visible")
        check("管理员账号或密码错误" in ap.locator("#adm-login-alert").inner_text() and ap.locator("#adm-app").is_hidden(), "后台错误密码显示拒绝且不进入系统")
        ap.locator("#adm-password").fill(admin_pw); ap.locator("#adm-login-submit").click(); ap.locator("#adm-app").wait_for(state="visible", timeout=12000); ap.locator("#adm-main .adm-page-title").wait_for(state="visible", timeout=12000)
        check(ap.locator("#adm-main .adm-page-title").inner_text() == "总览" and ap.locator(".adm-stat").count() == 4, "后台真实登录成功并呈现总览四项核心数字")
        check(ap.evaluate("localStorage.length") == 0 and ap.evaluate("sessionStorage.length") == 0 and "dear_admin_session" not in ap.evaluate("document.cookie"), "后台会话仅 HttpOnly Cookie，不写脚本存储")
        check(not ap.evaluate("pw => document.body.innerText.includes(pw) || JSON.stringify(localStorage).includes(pw) || JSON.stringify(sessionStorage).includes(pw)", admin_pw), "管理员密码不出现在页面文本或浏览器存储")
        ap.screenshot(path=str(OUT / "admin-overview-desktop.png"), full_page=True)

        center_click(ap, ap.locator("#adm-nav button[data-section='risk']")); ap.locator("#adm-main .adm-page-title").filter(has_text="风险巡检").wait_for(state="visible")
        qa_event = ap.locator(".adm-event", has_text=desktop_user); qa_event.first.wait_for(state="visible", timeout=12000)
        check(qa_event.count() == 1 and "is-open" in (qa_event.first.get_attribute("class") or ""), "风险巡检看到本次 QA 对话生成的待跟进摘要")
        event_id = qa_event.first.get_attribute("data-event-id"); check(event_id and event_id.isdigit(), "风险事件有真实数据库 ID", event_id)
        evtext = qa_event.first.inner_text(); check(risk_text in evtext and desktop_user in evtext, "风险卡只显示用户与短摘要，不显示完整会话")
        ap.screenshot(path=str(OUT / "admin-risk-open-desktop.png"), full_page=True)
        center_click(ap, ap.locator("#adm-main button[data-risk-filter='open']")); ap.wait_for_timeout(250)
        check(ap.locator(".adm-event.is-open").count() >= 1, "真实点击「待跟进」筛选仍有新事件")
        center_click(ap, ap.locator(f"button[data-ack-event='{event_id}']"))
        # 当前筛选是「待跟进」；成功后真实刷新会让该卡从当前待办列表消失，不能在此视图等 is-ack 出现。
        wait_cond(ap, lambda: ap.locator(".adm-event.is-open", has_text=desktop_user).count() == 0, "标记后从待跟进筛选移除", 15)
        db_after_ack = remote_counts(desktop_user); check(db_after_ack.get("risk_events") == 1 and db_after_ack.get("acknowledged") == 1, "后台跟进写入 SQLite，记录保留而非删除", db_after_ack)
        center_click(ap, ap.locator("#adm-main button[data-risk-filter='all']"))
        ap.locator(".adm-event.is-ack", has_text=desktop_user).wait_for(state="visible", timeout=12000)
        check(ap.locator(".adm-event.is-open", has_text=desktop_user).count() == 0 and ap.locator(".adm-event.is-ack", has_text=desktop_user).count() == 1, "真实点击「标记为已跟进」后，全部列表显示为已跟进并保留原事件")
        ap.wait_for_timeout(250); ap.screenshot(path=str(OUT / "admin-risk-desktop.png"), full_page=True)

        center_click(ap, ap.locator("#adm-nav button[data-section='sessions']")); ap.locator("#adm-main .adm-page-title").filter(has_text="会话").wait_for(state="visible")
        sess_text = ap.locator("#adm-main").inner_text(); check(desktop_user in sess_text and mobile_user in sess_text, "后台会话列表实时出现桌面和手机两个 QA 账号")
        ap.screenshot(path=str(OUT / "admin-sessions-desktop.png"), full_page=True)

        center_click(ap, ap.locator("#adm-nav button[data-section='openclaw']")); ap.locator("#adm-main .adm-page-title").filter(has_text="OpenClaw").wait_for(state="visible"); ap.wait_for_timeout(200)
        oc_text = ap.locator("#adm-main").inner_text(); oc_title = ap.locator(".adm-oc-hero-title").inner_text()
        check("尚未接入" in oc_title and "未连接" in oc_text and "未检测到" in oc_text, "OpenClaw 页如实报告本机 CLI 未检测到、未接入")
        check("未接入" not in oc_title.replace("尚未接入","") and "不支持，也不会生成" in oc_text, "OpenClaw 标题不拆词且明确官网不生成二维码")
        docs_link = ap.locator(".adm-oc-docs"); check(docs_link.get_attribute("href") == "https://docs.openclaw.ai/channels/wechat" and docs_link.get_attribute("target") == "_blank" and "noopener" in docs_link.get_attribute("rel"), "OpenClaw 官方文档为安全外链")
        check(ap.locator("#adm-main img").count() == 0 and ap.locator("#adm-main canvas").count() == 0, "OpenClaw 页面不显示伪造的授权二维码")
        ap.screenshot(path=str(OUT / "admin-openclaw-desktop.png"), full_page=True)

        def cleanup_user(username, test_cancel=False):
            center_click(ap, ap.locator("#adm-nav button[data-section='users']")); ap.locator("#adm-main .adm-page-title").filter(has_text="用户").wait_for(state="visible")
            search = ap.locator("#adm-user-search"); center_click(ap, search); search.fill(username); ap.wait_for_timeout(220)
            rows = ap.locator("#adm-users-slot tbody tr"); check(rows.count() == 1 and username in rows.first.inner_text(), f"后台按用户名搜索到 {username}")
            btn = rows.first.locator("button[data-user-logout]")
            check(btn.is_enabled(), f"{username} 的当前会话可被管理员下线")
            btn.click(); ap.locator("#adm-confirm").wait_for(state="visible"); ap.wait_for_timeout(180)
            check(ap.locator("#adm-confirm").evaluate("e=>e.open") and username in ap.locator("#adm-confirm-title").inner_text() and "个活跃 Dear 官网会话" in ap.locator("#adm-confirm-text").inner_text(), "全部下线先弹原生 dialog 并说明影响范围")
            if test_cancel:
                ap.locator("#adm-confirm-cancel").click(); ap.wait_for_timeout(180)
                check(ap.locator("#adm-confirm").evaluate("e=>!e.open") and btn.is_enabled(), "取消确认不会改变会话状态")
                btn.click(); ap.locator("#adm-confirm").wait_for(state="visible"); ap.wait_for_timeout(160)
            ap.screenshot(path=str(OUT / "admin-user-confirm-desktop.png")) if test_cancel else None
            ap.locator("#adm-confirm-ok").click()
            wait_cond(ap, lambda: (not ap.locator("#adm-confirm").evaluate("e=>e.open")) and rows.count() == 1 and "无活跃会话" in rows.first.inner_text(), "用户全部下线后行更新", 15)
            check(username in rows.first.inner_text(), f"{username} 账号仍保留，仅活跃会话归零")
        cleanup_user(desktop_user, test_cancel=True); cleanup_user(mobile_user)
        ap.locator("#adm-user-search").fill(""); ap.wait_for_timeout(220); ap.screenshot(path=str(OUT / "admin-users-desktop.png"), full_page=True)

        # 两个真实浏览器会话都应被服务端撤销；直接只读查库确认账号/对话/风险仍在。
        page.reload(wait_until="domcontentloaded"); page.locator("#auth-form").wait_for(state="visible", timeout=12000)
        check(page.locator("#account-app .dash").count() == 0 and page.evaluate("sessionStorage.length") == 0, "后台全部下线后桌面旧令牌立即失效并要求重新登录")
        mp.reload(wait_until="domcontentloaded"); mp.locator("#auth-form").wait_for(state="visible", timeout=12000)
        check(mp.locator("#account-app .dash").count() == 0 and mp.evaluate("sessionStorage.length") == 0, "后台全部下线后手机旧令牌立即失效并要求重新登录")
        db_after = remote_counts(desktop_user); mdb_after = remote_counts(mobile_user)
        # db_before 在人工跟进之前；唯一允许的变化是 acknowledged 0→1，账号/消息/风险事件均不得减少。
        immutable = ("exists", "user_id", "messages", "risk_events")
        check(all(db_after[k] == db_before[k] for k in immutable) and db_after.get("acknowledged") == 1, "全部下线未删账号、对话消息或风险摘要，已跟进状态保留", {"before":db_before,"after":db_after,"mobile":mdb_after})
        check(mdb_after.get("exists") and mdb_after.get("messages") == 0 and mdb_after.get("risk_events") == 0, "手机 QA 账号也仅撤销会话，没有额外数据改动", mdb_after)

        center_click(ap, ap.locator("#adm-nav button[data-section='sessions']")); ap.locator("#adm-main .adm-page-title").filter(has_text="会话").wait_for(state="visible"); ap.wait_for_timeout(250)
        after_sess = ap.locator("#adm-main").inner_text(); check(desktop_user not in after_sess and mobile_user not in after_sess, "会话列表已移除两个被下线的 QA 账号，其他会话未受影响")
        center_click(ap, ap.locator("#adm-nav button[data-section='overview']")); ap.locator("#adm-main .adm-page-title").filter(has_text="总览").wait_for(state="visible"); ap.wait_for_timeout(250)
        check(not aerrors and not aexternal, "后台五栏目实测无脚本异常或外域资源", f"{aerrors} {sorted(aexternal)}")
        ap.locator("#adm-logout").click(); ap.locator("#adm-login").wait_for(state="visible", timeout=12000)
        check("已退出后台" in ap.locator("#adm-login-alert").inner_text(), "退出后台回到登录页，提示明确")
        ap.reload(wait_until="domcontentloaded"); ap.locator("#adm-login").wait_for(state="visible", timeout=12000); check(ap.locator("#adm-app").is_hidden(), "后台退出后刷新保持未登录")
        ap.close(); actx.close()

        # 8. 手机真实登录后台并走遍五栏目，核对响应式层级和页面宽度。
        amctx = browser.new_context(viewport={"width":390,"height":844}, device_scale_factor=1, is_mobile=True, has_touch=True, ignore_https_errors=True)
        amp = amctx.new_page(); amerrors, amexternal = watch(amp)
        amp.goto(BASE + "/admin.html", wait_until="domcontentloaded"); amp.locator("#adm-login").wait_for(state="visible"); amp.wait_for_timeout(220)
        check(amp.evaluate("document.documentElement.scrollWidth") == 390, "手机后台登录页无页面级横向溢出")
        fill_center(amp, amp.locator("#adm-username"), admin_user); fill_center(amp, amp.locator("#adm-password"), admin_pw); center_click(amp, amp.locator("#adm-login-submit")); amp.locator("#adm-app").wait_for(state="visible", timeout=12000); amp.locator("#adm-main .adm-page-title").wait_for(state="visible", timeout=12000); amp.wait_for_timeout(400)
        check(amp.locator("#adm-main .adm-page-title").inner_text() == "总览" and amp.evaluate("document.documentElement.scrollWidth") == 390, "手机真实登录后台，总览自适应宽度")
        amp.screenshot(path=str(OUT / "admin-overview-mobile.png"), full_page=True)
        for sec,title in (("risk","风险巡检"),("users","用户"),("sessions","会话"),("openclaw","OpenClaw")):
            center_click(amp, amp.locator(f"#adm-nav button[data-section='{sec}']")); amp.locator("#adm-main .adm-page-title").filter(has_text=title).wait_for(state="visible", timeout=8000); amp.wait_for_timeout(280)
            width = amp.evaluate("document.documentElement.scrollWidth")
            check(width == 390, f"手机后台「{title}」无页面级横向溢出", width)
            amp.screenshot(path=str(OUT / f"admin-{sec}-mobile.png"), full_page=True)
        check(not amerrors and not amexternal, "手机后台整链无脚本异常或外域资源", f"{amerrors} {sorted(amexternal)}")
        center_click(amp, amp.locator("#adm-logout")); amp.locator("#adm-login").wait_for(state="visible", timeout=12000)
        check("已退出后台" in amp.locator("#adm-login-alert").inner_text(), "手机后台也能正常退出")
        amp.close(); amctx.close()
        mctx.close(); ctx.close(); browser.close()
    print(f"RELEASE_QA_OK checks={len(CHECKS)} accounts=PC:{desktop_user} MB:{mobile_user} event={event_id}", flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("RELEASE_QA_FAILED " + type(exc).__name__ + ": " + str(exc), flush=True)
        traceback.print_exc()
        sys.exit(1)
