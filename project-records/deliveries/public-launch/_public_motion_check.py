from playwright.sync_api import sync_playwright
URL="https://xushan0425.github.io/Dear/"
with sync_playwright() as p:
    b=p.chromium.launch(headless=True)
    pg=b.new_page(viewport={"width":1366,"height":900})
    pg.goto(URL,wait_until="domcontentloaded")
    for ms in (100,800,2000):
        pg.wait_for_timeout(ms)
        info=pg.evaluate("""()=>({vp:document.visibilityState,focus:document.hasFocus(),titleOpacity:getComputedStyle(document.querySelector('.nc-cover-title span')).opacity,sun:getComputedStyle(document.querySelector('.nc-sun')).opacity,art:getComputedStyle(document.querySelector('.nc-cover-art')).opacity,anim:document.getAnimations().map(a=>({state:a.playState,t:Math.round(a.currentTime||0),name:a.animationName})).slice(0,14)})""")
        print("AFTER",ms,info)
    pg.screenshot(path="project-records/deliveries/public-launch/github-pages-home.png")
    b.close()
