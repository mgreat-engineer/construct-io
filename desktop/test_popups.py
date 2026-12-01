import asyncio, json, os, glob
from playwright.async_api import async_playwright
U=open('/app/frontend/.env').read().split('REACT_APP_BACKEND_URL=')[1].split()[0]
async def m():
    async with async_playwright() as pw:
        b=await pw.chromium.connect_over_cdp("http://127.0.0.1:9333")
        pages=lambda: [p for c in b.contexts for p in c.pages]
        panel=next(p for p in pages() if p.url.startswith(U))
        emr=next(p for p in pages() if p.url=="about:blank" or "8765" in p.url or "example.com" in p.url)
        await panel.evaluate("window.notabhDesktop.workspace(true)"); await asyncio.sleep(1); await emr.goto("http://127.0.0.1:8765/index.html")
        obs=lambda: panel.evaluate("window.notabhDesktop.observe()")
        act=lambda a: panel.evaluate("(a)=>window.notabhDesktop.act(a)", a)
        out=lambda: emr.evaluate("document.getElementById('out').textContent")
        s=await obs()
        idx=lambda s,**k: next(e['i'] for e in s['els'] if all(e.get(a)==v for a,v in k.items()))
        def by(s,txt): return next(e['i'] for e in s['els'] if txt in (e.get('text') or '') or txt==(e.get('label') or ''))
        print("els", len(s['els']), "tabs", s.get('tabs'))
        # dates / times
        r=await act({"action":"fill","index":by(s,"Native date"),"value":"12/01/2026","name":"Native date"}); print("1 native date:", r['ok'], r['msg'])
        r=await act({"action":"fill","index":by(s,"Native time"),"value":"2:30 PM","name":"Native time"}); print("2 native time:", r['ok'], r['msg'])
        r=await act({"action":"fill","index":by(s,"Masked date"),"value":"12/01/2026","name":"Masked date"}); print("3 masked date:", r['ok'], r['msg'])
        r=await act({"action":"click","index":by(s,"Picker date"),"name":"Picker date"}); print("4a open picker:", r['ok'], r['msg'][:80])
        s=await obs(); print("4b popup:", repr(s['popup']), [ (e['i'],e['text']) for e in s['els'] if e.get('popup')])
        r=await act({"action":"click","index":next(e['i'] for e in s['els'] if e.get('popup') and e['text']=='2'),"name":"2"}); 
        print("4c pick day:", r['ok'], "| value:", await emr.evaluate("document.getElementById('p1').value"))
        s=await obs()
        r=await act({"action":"fill","index":idx(s,type='editor'),"value":"Rich text typed here","name":"Rich note"}); print("5 rich editor:", r['ok'], r['msg'])
        # dialogs
        for label,want in (("Show alert","alert done"),("Ask confirm","confirmed"),("Ask danger","kept"),("Print page","print done")):
            s=await obs()
            r=await asyncio.wait_for(act({"action":"click","index":by(s,label),"name":label,"confirmed":True}), 25)
            got=await out(); s=await obs()
            print(f"6 {label}: out={got!r} {'OK' if got==want else 'WRONG'} | dialogs={s['dialogs']}")
        # modal
        s=await obs(); await act({"action":"click","index":by(s,"Open modal"),"name":"Open modal"}); s=await obs()
        print("7 modal:", repr(s['popup']), "first el:", s['els'][0]['text'], s['els'][0].get('popup'))
        await act({"action":"click","index":0,"name":"Acknowledge"}); print("7b", await out())
        # file chooser
        s=await obs(); r=await asyncio.wait_for(act({"action":"click","index":by(s,"Attach signature"),"name":"Attach signature","confirmed":True}),25); print("8a", r['msg'][-110:])
        s=await obs(); print("8b chooser flag:", s['chooser'])
        png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
        r=await act({"action":"upload_signature","name":"signature file","signature":png}); print("8c", r['ok'], r['msg'], "|", await out())
        # download
        for f in glob.glob(os.path.expanduser("~/Downloads/report*.csv")): os.remove(f)
        s=await obs(); r=await asyncio.wait_for(act({"action":"click","index":by(s,"Download report"),"name":"Download report"}),25); await asyncio.sleep(2)
        s=await obs(); print("9 download:", s['downloads'], glob.glob(os.path.expanduser("~/Downloads/report*.csv")))
        # new window -> tab, switch, close
        r=await act({"action":"click","index":by(s,"Open window"),"name":"Open window"}); print("10a", r['msg'][-90:])
        s=await obs(); print("10b tabs:", s['tabs'], "title:", s['title'])
        r=await act({"action":"switch_tab","index":0}); print("10c", r['msg']); s=await obs(); print("    on:", s['title'])
        r=await act({"action":"switch_tab","index":1}); r=await act({"action":"close_tab"}); print("10d", r['msg']); s=await obs(); print("    tabs:", len(s['tabs']), s['title'])
        # leave-page question
        await emr.evaluate("location.hash='#dirty'"); await emr.mouse.click(5,5)
        r=await asyncio.wait_for(act({"action":"goto","value":"https://example.com/"}),40); s=await obs(); print("11 leave page:", r['msg'], s['url'])
        await b.close()
asyncio.run(m())
