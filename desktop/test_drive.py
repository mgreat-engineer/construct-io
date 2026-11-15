import asyncio, sys, time
from urllib.parse import quote
from playwright.async_api import async_playwright
src=open('/app/scripts/e2e_smoke.py').read(); ns={}; exec(src[:src.index('def call')], ns)
U=open('/app/frontend/.env').read().split('REACT_APP_BACKEND_URL=')[1].split()[0]
email=sys.argv[1] if len(sys.argv)>1 else 'pro.worker+clerk_test@example.com'
u=ns['bapi'](f"/users?email_address={quote(email)}", method="GET")
tk=ns['bapi']("/sign_in_tokens", {"user_id":u[0]["id"],"expires_in_seconds":300})["token"]
async def m():
    async with async_playwright() as pw:
        b=await pw.chromium.connect_over_cdp("http://127.0.0.1:9333")
        pages=[p for c in b.contexts for p in c.pages]
        panel=next(p for p in pages if U in p.url); emr=next(p for p in pages if p is not panel and "toolbar" not in p.url)
        if not await panel.evaluate("!!window.notabhDesktop"): print("NO BRIDGE")
        if not await panel.locator('[data-testid="desktop-runner"]').count():
            await panel.goto(f"{U}/sign-in?__clerk_ticket={tk}"); await panel.wait_for_timeout(7000)
            await panel.goto(f"{U}/desktop")
        await panel.wait_for_selector('[data-testid="desktop-runner"]', timeout=20000)
        print("runner panel up; version", await panel.evaluate("window.notabhDesktop.version()"))
        await panel.click('[data-testid="desktop-test-btn"]')
        t=time.time(); shot=False
        while time.time()-t<100:
            await asyncio.sleep(2)
            if not shot and "notes/new" in emr.url:
                await asyncio.sleep(1.2); await emr.screenshot(path="/root/emr_mid.jpg", type="jpeg", quality=50); shot=True
            if await panel.locator('[data-testid="desktop-last-result"]').count(): break
        print("took", round(time.time()-t), "s | result:", await panel.locator('[data-testid="desktop-last-result"]').inner_text() if await panel.locator('[data-testid="desktop-last-result"]').count() else "NONE")
        print("log:", (await panel.locator('[data-testid="desktop-log"]').inner_text()).replace("\n"," | ")[-700:] if await panel.locator('[data-testid="desktop-log"]').count() else "")
        print("emr url", emr.url, "| mid shot", shot)
        await b.close()
asyncio.run(m())
# Dev check on Linux: Xvfb :99 & ; DISPLAY=:99 NOTABH_URL=<preview url> ./node_modules/.bin/electron . --no-sandbox --disable-gpu --remote-debugging-port=9333 & ; python3 test_drive.py
