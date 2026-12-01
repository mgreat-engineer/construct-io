import asyncio
import json
import os
import time
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from core import db, now, new_id, pro, decrypt, llm_json, enc_val, dec_val, demo_base, is_demo, PUBLIC, EMRS, logger

router = APIRouter(prefix="/api/browser")
BB = "https://api.browserbase.com/v1"
VIEW = {"width": 1280, "height": 800}
IDLE_SECS = 15 * 60
MAX_SECS = 3 * 3600
LIVE_JOBS = ["running", "needs_input", "paused"]
http = httpx.AsyncClient(timeout=25)
PAUSE = {"until": 0.0, "msg": ""}
LIMIT_MSG = {"402": "The cloud browser plan has run out of browser minutes. Ask your notaBH administrator to upgrade the Browserbase plan.",
             "429": "The cloud browser is busy right now (too many browsers open or starting). Try again in a minute."}


def site_of(host: str) -> str:
    parts = host.lower().split(".")
    if len(parts) < 2:
        return ""
    n = 3 if len(parts) > 2 and len(parts[-1]) == 2 and len(parts[-2]) <= 3 else 2
    return ".".join(parts[-n:])


async def bb(method: str, path: str, quiet: bool = False, **kw) -> dict:
    """Browserbase API. The key stays on the server."""
    t0 = time.monotonic()
    try:
        r = await http.request(method, BB + path, headers={"X-BB-API-Key": os.environ["BROWSERBASE_API_KEY"]}, **kw)
    except httpx.HTTPError as e:
        logger.warning("browserbase %s %s failed: %s", method, path, type(e).__name__)
        raise HTTPException(502, "The cloud browser provider did not respond. Try again.")
    logger.info("browserbase %s %s -> %s in %dms", method, path, r.status_code, (time.monotonic() - t0) * 1000)
    if r.is_error:
        if not quiet:
            logger.warning("browserbase error body: %s", r.text[:300])
        raise HTTPException(502, "The cloud browser provider refused the request. Try again.", headers={"X-BB-Status": str(r.status_code)})
    return r.json() if r.content else {}


async def release(sid: str):
    try:
        await bb("POST", f"/sessions/{sid}", json={"projectId": os.environ["BROWSERBASE_PROJECT_ID"], "status": "REQUEST_RELEASE"})
    except HTTPException:
        pass


async def domains_for(user_id: str, role: str) -> list[str]:
    urls = [u for _, u in EMRS.values() if u] if role == "admin" else []
    urls += [a["emr_url"] for a in await db.agencies.find({"user_id": user_id}).to_list(20) if a.get("emr_url")]
    urls.append(PUBLIC["base"])
    return sorted({site_of(urlparse(u).hostname or "") for u in urls} - {""})


async def busy(user_id: str) -> bool:
    return bool(await db.jobs.find_one({"user_id": user_id, "status": {"$in": LIVE_JOBS}}, {"_id": 1}))


async def ensure(user_id: str, role: str) -> dict:
    """One Browserbase session per worker, recorded in the database so any server copy can use it."""
    want = await domains_for(user_id, role)
    for _ in range(25):
        doc = await db.browser_sessions.find_one({"user_id": user_id}) or {}
        sid = doc.get("session_id")
        if sid and doc.get("domains") == want:
            if doc.get("checked", 0) > time.time() - 20:
                return doc
            try:
                if (await bb("GET", f"/sessions/{sid}"))["status"] == "RUNNING":
                    await db.browser_sessions.update_one({"user_id": user_id}, {"$set": {"checked": time.time()}})
                    return doc
            except HTTPException:
                pass
        if PAUSE["until"] > time.time():
            raise HTTPException(503, PAUSE["msg"])
        try:
            got = await db.browser_sessions.find_one_and_update(
                {"user_id": user_id, "session_id": sid, "$or": [{"lease": {"$lt": time.time()}}, {"lease": None}]},
                {"$set": {"lease": time.time() + 40}}, upsert=True, return_document=ReturnDocument.AFTER)
        except DuplicateKeyError:
            got = None
        if not got:
            await asyncio.sleep(0.8)
            continue
        try:
            if sid:
                await release(sid)
            body = {"projectId": os.environ["BROWSERBASE_PROJECT_ID"], "keepAlive": True, "timeout": MAX_SECS,
                    "browserSettings": {"viewport": VIEW, "allowedDomains": want, "blockAds": True, "recordSession": False, "logSession": False}, "userMetadata": {"app": "notabh"}}
            try:
                s = await bb("POST", "/sessions", json=body)
                keep = True
            except HTTPException as e:
                code = (e.headers or {}).get("X-BB-Status")
                if code in LIMIT_MSG:
                    PAUSE.update(until=time.time() + (300 if code == "402" else 45), msg=LIMIT_MSG[code])
                    raise HTTPException(503, LIMIT_MSG[code])
                if code not in ("400", "403"):
                    raise
                s = await bb("POST", "/sessions", json={**body, "keepAlive": False})
                keep = False
                logger.warning("Browserbase plan does not allow keepAlive; sessions end when the server disconnects")
            new = {"session_id": s["id"], "connect_url": enc_val(s["connectUrl"]), "domains": want, "keep_alive": keep, "checked": time.time(),
                   "last_seen": time.time(), "created_at": now(), "lease": None, "recording": False, "rec_events": []}
            await db.browser_sessions.update_one({"user_id": user_id}, {"$set": new})
            return {**doc, **new, "user_id": user_id}
        except Exception:
            await db.browser_sessions.update_one({"user_id": user_id}, {"$set": {"lease": None, "session_id": None}})
            raise
    raise HTTPException(503, "The cloud browser is starting. Try again in a moment.")


REC_JS = """(() => {
  if (window.__notabhRecOn) return; window.__notabhRecOn = true;
  const desc = (el) => { const t = el.closest('button,a,input,select,textarea,label') || el; let label = '';
    if (t.id) { const l = document.querySelector(`label[for="${t.id}"]`); if (l) label = l.innerText.trim(); }
    if (t.tagName === 'LABEL') label = t.innerText.trim();
    return {tag: t.tagName.toLowerCase(), type: t.type || '', id: t.id || '', label, text: (t.innerText || (t.type === 'password' ? '' : t.value) || '').trim().slice(0, 60), placeholder: t.placeholder || ''}; };
  const send = (o) => { try { window.__notabhRec && window.__notabhRec(JSON.stringify(o)); } catch (e) {} };
  document.addEventListener('click', (e) => send({k: 'click', d: desc(e.target)}), true);
  document.addEventListener('change', (e) => { const t = e.target; if (!t || !t.tagName) return; const d = desc(t);
    const v = t.type === 'password' ? '' : t.tagName === 'SELECT' ? (t.selectedOptions[0] || {}).text || '' : (t.value || '');
    send({k: 'input', d, v: v.slice(0, 2000)}); }, true);
})()"""


def follow_tab(c: dict) -> bool:
    """EMRs such as ICANotes Classic open the chart in a new tab; work in the newest open tab."""
    pages = [p for p in c["ctx"].pages if not p.is_closed()]
    if not pages:
        return False
    if c["page"] is not pages[-1]:
        c["page"], c["live"] = pages[-1], None
        c["page"].set_default_timeout(8000)
    return True


class BrowserManager:
    """Short-lived Playwright connections to the worker's Browserbase session. Nothing here needs to survive a restart."""

    def __init__(self):
        self.pw = None
        self.conns: dict[str, dict] = {}
        self.locks: dict[str, asyncio.Lock] = {}

    @property
    def sessions(self):
        return self.conns

    def notify(self, *_):
        return None

    async def drop(self, user_id: str):
        c = self.conns.pop(user_id, None)
        if c:
            try:
                await c["browser"].close()
            except Exception:
                pass

    async def get(self, user_id: str, role: str = "member") -> dict:
        async with self.locks.setdefault(user_id, asyncio.Lock()):
            for attempt in (0, 1):
                doc = await ensure(user_id, role)
                c = self.conns.get(user_id)
                if c and c["sid"] == doc["session_id"] and c["browser"].is_connected() and follow_tab(c):
                    break
                await self.drop(user_id)
                try:
                    t0 = time.monotonic()
                    if self.pw is None:
                        from playwright.async_api import async_playwright
                        self.pw = await async_playwright().start()
                    browser = await self.pw.chromium.connect_over_cdp(dec_val(doc["connect_url"]), timeout=20000)
                    ctx = browser.contexts[0]
                    page = ctx.pages[0] if ctx.pages else await ctx.new_page()
                    page.set_default_timeout(8000)
                    c = self.conns[user_id] = {"sid": doc["session_id"], "browser": browser, "ctx": ctx, "page": page, "user_id": user_id, "rec": False, "live": None}
                    follow_tab(c)
                    logger.info("browser connect %dms", (time.monotonic() - t0) * 1000)
                    break
                except Exception as e:
                    logger.warning("browser connect failed: %s", str(e)[:160])
                    await db.browser_sessions.update_one({"user_id": user_id}, {"$set": {"checked": 0, **({"session_id": None} if attempt else {})}})
                    if attempt:
                        raise HTTPException(503, "Couldn't reach the cloud browser. Try again.")
            c["agency_id"] = doc.get("agency_id")
            if time.time() - doc.get("last_seen", 0) > 30:
                await db.browser_sessions.update_one({"user_id": user_id}, {"$set": {"last_seen": time.time()}})
            return c

    async def peek(self, m: dict) -> dict | None:
        doc = await db.browser_sessions.find_one({"user_id": m["user_id"]}, {"session_id": 1})
        if not doc or not doc.get("session_id"):
            return None
        try:
            return await self.get(m["user_id"], m["role"])
        except HTTPException:
            return None

    async def reap_loop(self):
        while True:
            await asyncio.sleep(60)
            try:
                cut = time.time() - IDLE_SECS
                async for d in db.browser_sessions.find({"session_id": {"$ne": None}, "last_seen": {"$lt": cut}}):
                    if await busy(d["user_id"]):
                        continue
                    if await db.browser_sessions.find_one_and_update({"user_id": d["user_id"], "session_id": d["session_id"], "last_seen": {"$lt": cut}},
                                                                     {"$set": {"session_id": None, "connect_url": None, "recording": False}}):
                        logger.info("Closing idle cloud browser")
                        await release(d["session_id"])
                live = {d["user_id"]: d.get("session_id") async for d in db.browser_sessions.find({"user_id": {"$in": list(self.conns)}}, {"user_id": 1, "session_id": 1})}
                for uid, c in list(self.conns.items()):
                    if live.get(uid) != c["sid"]:
                        await self.drop(uid)
            except Exception:
                logger.exception("browser reap")

    async def close_all(self):
        for uid in list(self.conns):
            await self.drop(uid)


manager = BrowserManager()


def target_of(d: dict) -> str:
    if not d:
        return ""
    return d.get("label") or (d["text"] if d["tag"] in ("button", "a") and d["text"] else "") or (f"#{d['id']}" if d.get("id") else d.get("text", ""))



async def sess(m: dict) -> dict:
    return await manager.get(m["user_id"], m["role"])


def shown_url(s: dict) -> str:
    u = s["page"].url
    return "demo-emr.nota" + u.split("/api/demo-emr", 1)[1] if is_demo(u) else u


async def set_agency(s: dict, aid: str | None):
    s["agency_id"] = aid
    await db.browser_sessions.update_one({"user_id": s["user_id"]}, {"$set": {"agency_id": aid}})


class OpenIn(BaseModel):
    url: str | None = None
    agency_id: str | None = None


def login_url_of(a: dict) -> str:
    return demo_base() + "/login" if a.get("emr_system") == "nota_demo" else a["emr_url"]


async def active_agency(m: dict) -> dict | None:
    ags = await db.agencies.find({"user_id": m["user_id"]}).sort("created_at", 1).to_list(20)
    u = await db.users.find_one({"user_id": m["user_id"]}, {"browser_agency_id": 1}) or {}
    return next((a for a in ags if a["id"] == u.get("browser_agency_id")), ags[-1] if ags else None)


async def go(s: dict, url: str, wait: str = "commit"):
    host = urlparse(url).hostname or ""
    doc = await db.browser_sessions.find_one({"user_id": s["user_id"]}, {"domains": 1}) or {}
    if urlparse(url).scheme != "https" or site_of(host) not in (doc.get("domains") or []):
        raise HTTPException(422, "That address isn't one of your EMR addresses")
    try:
        await s["page"].goto(url, wait_until=wait, timeout=25000)
    except Exception as e:
        logger.info("browser goto failed: %s", str(e)[:160])
        raise HTTPException(422, "Couldn't open the page")


async def live_url(s: dict) -> str:
    key = (len(s["ctx"].pages), s["page"].url)
    if not s["live"] or s["live"][0][0] != key[0]:
        d = await bb("GET", f"/sessions/{s['sid']}/debug")
        tabs = d.get("pages") or []
        tab = next((t for t in reversed(tabs) if t.get("url") == s["page"].url), tabs[-1] if len(tabs) > 1 else None)
        s["live"] = (key, (tab or d)["debuggerFullscreenUrl"])
    return s["live"][1]


@router.post("/open")
async def open_browser(body: OpenIn | None = None, m: dict = Depends(pro)):
    t0 = time.monotonic()
    s = await sess(m)
    working = await busy(m["user_id"])
    if working and body and (body.agency_id or body.url):
        raise HTTPException(409, "The agent is using the browser right now. Switch when it finishes.")
    if working:
        pass
    elif body and body.agency_id:
        a = await db.agencies.find_one({"id": body.agency_id, "user_id": m["user_id"]})
        if not a:
            raise HTTPException(404, "Agency not found")
        await db.users.update_one({"user_id": m["user_id"]}, {"$set": {"browser_agency_id": a["id"]}})
        await set_agency(s, a["id"])
        await go(s, login_url_of(a))
    elif body and body.url:
        await set_agency(s, None)
        await go(s, body.url)
    elif s["page"].url in ("about:blank", "", "chrome://newtab/") or s["page"].url.startswith("chrome"):
        a = await active_agency(m)
        await set_agency(s, a and a["id"])
        try:
            await go(s, login_url_of(a) if a else demo_base() + "/login")
        except HTTPException as e:
            logger.info("default EMR did not open: %s", e.detail)
    out = {"live_url": await live_url(s), "sid": s["sid"][-8:], "url": shown_url(s), "agency_id": s.get("agency_id"), "busy": working}
    logger.info("browser open %dms", (time.monotonic() - t0) * 1000)
    return out


@router.get("/status")
async def status(m: dict = Depends(pro)):
    s = await manager.peek(m)
    if not s:
        return {"open": False}
    doc = await db.browser_sessions.find_one({"user_id": m["user_id"]}, {"recording": 1}) or {}
    await db.browser_sessions.update_one({"user_id": m["user_id"]}, {"$set": {"last_seen": time.time()}})
    try:
        live = await live_url(s)
    except HTTPException:
        live = None
    return {"open": True, "sid": s["sid"][-8:], "live_url": live, "tabs": len(s["ctx"].pages), "url": shown_url(s), "agency_id": s.get("agency_id"), "busy": await busy(m["user_id"]),
            "recording": bool(doc.get("recording"))}


@router.post("/nav/{what}")
async def nav(what: str, m: dict = Depends(pro)):
    s = await sess(m)
    try:
        await (s["page"].go_back(wait_until="commit") if what == "back" else s["page"].reload(wait_until="commit"))
    except Exception as e:
        logger.info("browser %s failed: %s", what, str(e)[:120])
    return {"url": shown_url(s)}


@router.delete("/session")
async def end_session(m: dict = Depends(pro)):
    if await busy(m["user_id"]):
        raise HTTPException(409, "The agent is using the browser right now")
    d = await db.browser_sessions.find_one_and_update({"user_id": m["user_id"]}, {"$set": {"session_id": None, "connect_url": None, "recording": False}})
    if d and d.get("session_id"):
        await release(d["session_id"])
    await manager.drop(m["user_id"])
    return {"ok": True}


def steps_from(events: list[dict]) -> list[dict]:
    steps = [{"action": "goto", "value": "{{emr.login_url}}", "note": "Open the EMR"}]
    for e in events:
        d, last = e.get("d") or {}, steps[-1]
        tgt = target_of(d)
        if e["k"] == "click":
            if d.get("tag") == "select" or (d.get("tag") in ("input", "textarea") and d.get("type") not in ("checkbox", "submit", "button")):
                continue
            if last["action"] == "login" and d.get("type") in ("submit", "button") or not tgt:
                continue
            act = "check" if d.get("type") == "checkbox" else "click"
            steps.append({"action": act, "target": tgt, "note": f"{'Tick' if act == 'check' else 'Click'} {tgt}"})
        elif d.get("type") == "password":
            if last["action"] == "fill":
                steps.pop()
            if steps[-1]["action"] != "login":
                steps.append({"action": "login", "note": "Log in with the saved EMR login"})
        elif d.get("type") in ("checkbox", "radio", "file") or not tgt:
            continue
        elif d.get("tag") == "select":
            steps.append({"action": "select", "target": tgt, "value": e.get("v", ""), "note": f"Choose in {tgt}"})
        elif last["action"] == "fill" and last["target"] == tgt:
            last["value"] = e.get("v", "")
        else:
            steps.append({"action": "fill", "target": tgt, "value": e.get("v", ""), "note": f"Type into {tgt}"})
    return steps


@router.post("/record/{what}")
async def record(what: str, m: dict = Depends(pro)):
    uid = m["user_id"]
    if what == "start":
        s = await sess(m)
        if not s["rec"]:
            async def on_event(_source, raw: str):
                await db.browser_sessions.update_one({"user_id": uid, "recording": True}, {"$push": {"rec_events": enc_val(json.loads(raw))}})
            await s["ctx"].expose_binding("__notabhRec", on_event)
            await s["ctx"].add_init_script(REC_JS)
            s["rec"] = True
        await db.browser_sessions.update_one({"user_id": uid}, {"$set": {"recording": True, "rec_events": []}})
        try:
            await s["page"].evaluate(REC_JS)
        except Exception:
            pass
        return {"recording": True}
    await asyncio.sleep(0.4)
    d = await db.browser_sessions.find_one_and_update({"user_id": uid}, {"$set": {"recording": False, "rec_events": []}}) or {}
    return {"steps": steps_from([dec_val(e) for e in d.get("rec_events") or []]) if d.get("recording") else []}


@router.post("/login")
async def login(m: dict = Depends(pro)):
    from automation import Runner, StepError
    s = await sess(m)
    if await busy(m["user_id"]):
        raise HTTPException(409, "The agent is using the browser right now")
    a = await db.agencies.find_one({"id": s.get("agency_id"), "user_id": m["user_id"]}) or await active_agency(m)
    if not a:
        raise HTTPException(422, "Add an agency first")
    if not a.get("emr_password_enc"):
        raise HTTPException(422, f"Save your {a.get('emr_name') or 'EMR'} login for {a['name']} in Workspace first")
    url = login_url_of(a)
    if site_of(urlparse(s["page"].url).hostname or "") != site_of(urlparse(url).hostname or "") or not await s["page"].locator("input[type=password]").count():
        await go(s, url, "domcontentloaded")

    async def quiet(*_):
        return None

    async def no_code(*_):
        raise StepError("needs_attention", "Your EMR is asking for a sign-in code. Type it into the browser.")

    r = Runner({"id": None, "steps": []}, s["page"], {"emr": {"login_url": url, "username": a.get("emr_username", ""), "password": decrypt(a["emr_password_enc"])}}, None, quiet)
    r.ask = no_code
    try:
        await r.do({"action": "login"})
    except StepError as e:
        raise HTTPException(422, e.msg)
    except Exception as e:
        logger.info("browser login failed: %s", str(e)[:200])
        raise HTTPException(422, "Couldn't finish signing in on this page. You can sign in by hand in the browser.")
    await set_agency(s, a["id"])
    return {"ok": True, "url": s["page"].url}


ASSIST_SYS = (
    "You are the notaBH assistant, sitting beside a cloud browser that shows a behavioral health worker's EMR. "
    "Answer questions about what is on the current page and about the worker's documentation work, in short plain language. "
    "Say where things are on the page by their visible labels. If the page does not show what is asked, say so; never invent what is on screen. "
    "You cannot click or type; the worker or the entry agent does that. Do not give clinical or legal advice beyond documentation practice. "
    "When the worker teaches you how this EMR or their agency works (a rule, where something is, a required step), put that in 'learn' as one short "
    "sentence with no client names or client details; otherwise learn is null. "
    'Return {"answer": "...", "learn": "..." or null}.'
)


class AskIn(BaseModel):
    question: str
    session_id: str


def site_key(s: dict | None) -> str:
    u = urlparse(s["page"].url) if s else None
    if not u or not u.hostname or is_demo(s["page"].url):
        return "nota-demo"
    return site_of(u.hostname)


@router.post("/ask")
async def ask(body: AskIn, m: dict = Depends(pro)):
    from automation import ELEMS_JS
    q = body.question.strip()[:2000]
    if not q:
        raise HTTPException(422, "Type a question")
    s = await manager.peek(m)
    screen = "The cloud browser is not open."
    if s:
        try:
            p = s["page"]
            screen = (f"Page title: {await p.title()}\nAddress: {p.url.split('?')[0][:120]}\nPage text: {(await p.inner_text('body'))[:3500]}\n"
                      f"Controls: {json.dumps(await p.evaluate(ELEMS_JS))[:3000]}")
        except Exception:
            screen = "The page could not be read right now."
    site = site_key(s)
    facts = await db.emr_knowledge.find({"user_id": m["user_id"], "site": site}, {"_id": 0}).sort("at", 1).to_list(40)
    hist = await db.assistant_msgs.find({"user_id": m["user_id"], "session_id": body.session_id}, {"_id": 0}).sort("at", 1).to_list(200)
    talk = "\n".join(f"{h['role']}: {h['text'][:600]}" for h in hist[-8:]) or "none"
    try:
        out = await llm_json(ASSIST_SYS, "What the worker has taught you about this EMR:\n" + ("\n".join(f"- {f['text']}" for f in facts) or "nothing yet")
                             + f"\n\nConversation so far:\n{talk}\n\nCurrent screen:\n{screen}\n\nWorker: {q}")
        answer, learn = str(out.get("answer") or "").strip(), out.get("learn")
    except Exception:
        logger.exception("assistant failed")
        raise HTTPException(502, "The assistant couldn't answer just now. Try again.")
    if not answer:
        raise HTTPException(502, "The assistant couldn't answer just now. Try again.")
    for role, text in (("worker", q), ("assistant", answer)):
        await db.assistant_msgs.insert_one({"id": new_id(), "user_id": m["user_id"], "session_id": body.session_id, "role": role, "text": text, "at": now()})
    learned = None
    if isinstance(learn, str) and learn.strip():
        learned = {"id": new_id(), "user_id": m["user_id"], "site": site, "text": learn.strip()[:300], "at": now()}
        await db.emr_knowledge.insert_one(dict(learned))
    return {"answer": answer, "learned": learned}


@router.get("/chat")
async def chat(session_id: str, m: dict = Depends(pro)):
    return await db.assistant_msgs.find({"user_id": m["user_id"], "session_id": session_id}, {"_id": 0, "user_id": 0}).sort("at", 1).to_list(200)


@router.get("/knowledge")
async def knowledge(m: dict = Depends(pro)):
    return await db.emr_knowledge.find({"user_id": m["user_id"]}, {"_id": 0, "user_id": 0}).sort("at", -1).to_list(200)


@router.delete("/knowledge/{kid}")
async def forget(kid: str, m: dict = Depends(pro)):
    await db.emr_knowledge.delete_one({"id": kid, "user_id": m["user_id"]})
    return {"ok": True}
