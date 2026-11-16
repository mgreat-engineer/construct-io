# Dev helper for the Linux check: python3 dev.py <cmd> ...   (Electron must run with --remote-debugging-port=9333)
import asyncio, sys, json
from urllib.parse import quote
from playwright.async_api import async_playwright
U=open('/app/frontend/.env').read().split('REACT_APP_BACKEND_URL=')[1].split()[0]
def which(pages, name):
    if name=="bar": return next(p for p in pages if "toolbar.html" in p.url)
    if name=="grip": return next(p for p in pages if "grip.html" in p.url)
    if name=="emr": return [p for p in pages if not p.url.startswith(U) or "demo-emr" in p.url][-1] if False else [p for p in pages if ("demo-emr" in p.url or not p.url.startswith(U)) and "toolbar" not in p.url and "grip" not in p.url][-1]
    return None
async def roles(pages):
    out={}
    for p in pages:
        if p.url.startswith(U) and "demo-emr" not in p.url:
            try: out[await p.evaluate("window.notabhDesktop && window.notabhDesktop.role")]=p
            except Exception: pass
    return out
async def m():
    cmd=sys.argv[1]
    async with async_playwright() as pw:
        b=await pw.chromium.connect_over_cdp("http://127.0.0.1:9333")
        pages=[p for c in b.contexts for p in c.pages]
        r=await roles(pages)
        get=lambda n: r.get(n) or which(pages,n)
        if cmd=="pages": print([ (p.url[:80]) for p in pages], list(r))
        elif cmd=="signin":
            src=open('/app/scripts/e2e_smoke.py').read(); ns={}; exec(src[:src.index('def call')], ns)
            u=ns['bapi'](f"/users?email_address={quote(sys.argv[2])}", method="GET")
            tk=ns['bapi']("/sign_in_tokens", {"user_id":u[0]["id"],"expires_in_seconds":300})["token"]
            a=r["app"]; await a.evaluate("window.Clerk && window.Clerk.signOut()"); await a.wait_for_timeout(2500)
            await a.goto(f"{U}/sign-in?__clerk_ticket={tk}"); await a.wait_for_timeout(9000)
            print("app:", a.url, "| panel:", r["panel"].url)
        elif cmd=="eval": print(await get(sys.argv[2]).evaluate(sys.argv[3]))
        elif cmd=="click": await get(sys.argv[2]).click(sys.argv[3]); await asyncio.sleep(1)
        elif cmd=="fill": await get(sys.argv[2]).fill(sys.argv[3], sys.argv[4])
        elif cmd=="goto": await get(sys.argv[2]).goto(sys.argv[3])
        elif cmd=="drag":
            g=get("grip"); await g.mouse.move(3,300); await g.mouse.down(); await g.mouse.move(int(sys.argv[2]),300, steps=4); await g.mouse.up()
        await b.close()
asyncio.run(m())
