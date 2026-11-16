import asyncio, sys, time
from urllib.parse import quote
from playwright.async_api import async_playwright
src=open('/app/scripts/e2e_smoke.py').read(); ns={}; exec(src[:src.index('def call')], ns)
U=open('/app/frontend/.env').read().split('REACT_APP_BACKEND_URL=')[1].split()[0]
email=sys.argv[1]; mode=sys.argv[2]; text=sys.argv[3] if len(sys.argv)>3 else ''
u=ns['bapi'](f"/users?email_address={quote(email)}", method="GET")
tk=ns['bapi']("/sign_in_tokens", {"user_id":u[0]["id"],"expires_in_seconds":300})["token"]
async def m():
    async with async_playwright() as pw:
        b=await pw.chromium.connect_over_cdp("http://127.0.0.1:9333")
        pages=[p for c in b.contexts for p in c.pages]
        panel=next(p for p in pages if U in p.url and "demo-emr" not in p.url); emr=next(p for p in pages if p is not panel and "toolbar" not in p.url)
        await panel.evaluate("sessionStorage.removeItem(\"notabh_assistant_session\")")
        if mode=="signin":
            await panel.evaluate("window.Clerk && window.Clerk.signOut()"); await panel.wait_for_timeout(2500)
            await panel.goto(f"{U}/sign-in?__clerk_ticket={tk}"); await panel.wait_for_timeout(8000)
            print("after sign-in url:", panel.url)
            await panel.wait_for_selector('[data-testid="desktop-runner"]', timeout=20000); print("chat up"); return
        if mode=="say":
            await panel.fill('[data-testid="chat-input"]', text); await panel.click('[data-testid="chat-send-btn"]')
        if mode=="test":
            await panel.evaluate(f"""async()=>{{const t=await window.Clerk.session.getToken(); const r=await fetch('{U}/api/skills/agent-test',{{method:'POST',headers:{{Authorization:'Bearer '+t}}}}); return r.status}}""")
        t=time.time(); await asyncio.sleep(6)
        while time.time()-t<240:
            await asyncio.sleep(2)
            if await panel.locator('[data-testid="chat-ask-yes"]').count():
                print("ASK:", await panel.locator('[data-testid="chat-ask"]').inner_text()); await panel.click('[data-testid="chat-ask-yes"]'); continue
            if not await panel.locator('[data-testid="chat-stop-btn"]').count(): break
        print("took", round(time.time()-t), "s")
        print((await panel.locator('[data-testid="chat-thread"]').inner_text())[-1800:])
        print("emr url", emr.url)
        await panel.screenshot(path="/root/panel.jpg", type="jpeg", quality=50)
        await b.close()
asyncio.run(m())
