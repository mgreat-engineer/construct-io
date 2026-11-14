import asyncio
import base64
import glob
import json
import ipaddress
import os
import sys
import time
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from core import db, now, new_id, pro, is_pro, decrypt, llm_json, DEMO_EMR_BASE, EMRS, logger
import pods

router = APIRouter(prefix="/api/browser")
VIEW = {"width": 1280, "height": 800}
MAX_SESSIONS = 6
FRAME_GAP = 0.1
IDLE_CLOSE_SECS = 20 * 60


HOSTS: dict[str, bool] = {}


def site_of(host: str) -> str:
    parts = host.lower().split(".")
    if len(parts) < 2:
        return ""
    n = 3 if len(parts) > 2 and len(parts[-1]) == 2 and len(parts[-2]) <= 3 else 2
    return ".".join(parts[-n:])


async def public_host(host: str) -> bool:
    if host not in HOSTS:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, None)
            HOSTS[host] = bool(infos) and all(ipaddress.ip_address(i[4][0]).is_global for i in infos)
        except Exception:
            return False
    return HOSTS[host]


class BrowserManager:
    def __init__(self):
        self.pw = None
        self.browser = None
        self.sessions: dict[str, dict] = {}
        self.lock = asyncio.Lock()
        self.installing = None
        self.install_error = None

    def find_exe(self):
        exe = os.environ.get("PLAYWRIGHT_CHROME_EXECUTABLE_PATH")
        if exe and os.path.exists(exe):
            return exe
        roots = [os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or "", "/pw-browsers", os.path.expanduser("~/.cache/ms-playwright")]
        found = sorted((x for r in roots if r for x in glob.glob(f"{r}/chromium_headless_shell-*/*/chrome-headless-shell")), reverse=True)
        return found[0] if found else None

    async def install(self):
        try:
            proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "playwright", "install", "--with-deps", "chromium-headless-shell",
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=900)
            self.install_error = None if proc.returncode == 0 else out.decode(errors="ignore")[-400:]
            logger.info("Chromium install finished with code %s: %s", proc.returncode, out.decode(errors="ignore")[-400:])
        except Exception as e:
            self.install_error = str(e)[:400]
            logger.error("Chromium install failed: %s", self.install_error)

    async def start(self):
        async with self.lock:
            if self.browser and self.browser.is_connected():
                return
            self.sessions.clear()
            if self.installing and not self.installing.done():
                raise HTTPException(503, "The cloud browser is being set up on the server. Try again in a few minutes.")
            exe = self.find_exe()
            if not exe:
                if self.install_error:
                    logger.error("Retrying Chromium install after: %s", self.install_error)
                self.installing = asyncio.create_task(self.install())
                raise HTTPException(503, "The cloud browser is being set up on the server. Try again in a few minutes.")
            from playwright.async_api import async_playwright
            self.pw = self.pw or await async_playwright().start()
            try:
                self.browser = await self.pw.chromium.launch(headless=True, executable_path=exe,
                                                             args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--disable-extensions",
                                                                   "--renderer-process-limit=3", "--js-flags=--max-old-space-size=256"])
            except Exception as e:
                logger.error("Cloud browser failed to start: %s", str(e)[:600])
                raise HTTPException(503, "The cloud browser could not start on the server. Please try again in a minute.")

    async def allowed_for(self, user_id: str, role: str) -> dict:
        demo, sites = role == "admin", set()
        urls = [u for _, u in EMRS.values()] if role == "admin" else []
        for a in await db.agencies.find({"user_id": user_id}).to_list(20):
            if a.get("emr_system") == "nota_demo":
                demo = True
            elif a.get("emr_url"):
                urls.append(a["emr_url"])
        for u in urls:
            sites.add(site_of(urlparse(u).hostname or ""))
        return {"demo": demo, "sites": sites - {""}}

    async def get(self, user_id: str, role: str = "member") -> dict:
        await self.start()
        s = self.sessions.get(user_id)
        if s and not s["page"].is_closed():
            s["allowed"] = await self.allowed_for(user_id, role)
            return s
        if len(self.sessions) >= MAX_SESSIONS:
            oldest = min(self.sessions.items(), key=lambda kv: kv[1]["last"])
            if oldest[1].get("busy"):
                raise HTTPException(503, "Cloud browsers are busy. Try again shortly.")
            await self.close(oldest[0])
        ctx = await self.browser.new_context(viewport=VIEW, accept_downloads=False)
        s = {"ctx": ctx, "allowed": await self.allowed_for(user_id, role), "recording": None, "last": now(), "busy": False,
             "blocked": [], "viewers": set(), "seen": time.monotonic(), "cdp": None, "casting": False, "frame": None}

        async def guard(route):
            req = route.request
            u = urlparse(req.url)
            al = s["allowed"]
            if u.scheme in ("data", "blob", "about"):
                return await route.continue_()
            if u.netloc == "localhost:8001":
                ok = al["demo"] and u.path.startswith("/api/demo-emr")
            elif u.scheme != "https" or not await public_host(u.hostname or ""):
                ok = False
            elif req.is_navigation_request() and req.frame.parent_frame is None:
                ok = site_of(u.hostname) in al["sites"]
            else:
                top = urlparse(s["page"].url).hostname or "" if s.get("page") else ""
                ok = site_of(top) in al["sites"]
            if ok:
                await route.continue_()
            else:
                if req.is_navigation_request():
                    s["blocked"] = (s["blocked"] + [u.netloc])[-5:]
                await route.abort()

        await ctx.route("**/*", guard)
        page = await ctx.new_page()
        ctx.on("page", lambda p: asyncio.create_task(p.close()) if p != page else None)
        s["page"] = page
        self.sessions[user_id] = s
        return s

    async def close(self, user_id: str):
        s = self.sessions.pop(user_id, None)
        if s:
            try:
                await s["ctx"].close()
            except Exception:
                pass

    def notify(self, user_id: str, msg: dict):
        s = self.sessions.get(user_id)
        for v in (s or {}).get("viewers", ()):
            v.push(msg)

    async def warm(self):
        try:
            if self.installing:
                await self.installing
            await self.start()
            logger.info("Cloud browser is warm")
        except Exception as e:
            logger.info("Cloud browser not warm yet: %s", getattr(e, "detail", e))

    async def reap_loop(self):
        while True:
            await asyncio.sleep(60)
            for uid, s in list(self.sessions.items()):
                if not s["viewers"] and not s.get("busy") and time.monotonic() - s["seen"] > IDLE_CLOSE_SECS:
                    logger.info("Closing idle cloud browser")
                    await self.close(uid)


manager = BrowserManager()


DESCRIBE_JS = """([x, y]) => {
  const el = document.elementFromPoint(x, y); if (!el) return null;
  const t = el.closest('button,a,input,select,textarea,label') || el;
  let label = '';
  if (t.id) { const l = document.querySelector(`label[for="${t.id}"]`); if (l) label = l.innerText.trim(); }
  if (t.tagName === 'LABEL') { label = t.innerText.trim(); }
  return {tag: t.tagName.toLowerCase(), type: t.type || '', id: t.id || '', label,
          text: (t.innerText || t.value || '').trim().slice(0, 60), placeholder: t.placeholder || ''};
}"""


def target_of(d: dict) -> str:
    if not d:
        return ""
    return d.get("label") or (d["text"] if d["tag"] in ("button", "a") and d["text"] else "") or (f"#{d['id']}" if d.get("id") else d.get("text", ""))


class Point(BaseModel):
    x: float
    y: float


class TypeIn(BaseModel):
    text: str


class KeyIn(BaseModel):
    key: str


class ScrollIn(BaseModel):
    dy: float


class GotoIn(BaseModel):
    url: str


async def sess(m: dict):
    s = await manager.get(m["user_id"], m["role"])
    s["last"], s["seen"] = now(), time.monotonic()
    return s


def shown_url(s: dict) -> str:
    return s["page"].url.replace("http://localhost:8001/api/demo-emr", "demo-emr.nota")


class Viewer:
    def __init__(self, ws: WebSocket):
        self.ws, self.frame, self.texts, self.event = ws, None, [], asyncio.Event()

    def push(self, msg: dict):
        self.texts.append(json.dumps(msg))
        self.event.set()


async def cast(s: dict, w: int | None = None, h: int | None = None):
    """Live picture of the page: Chromium pushes a JPEG whenever the page changes."""
    size = (w, h) if w else s.get("cast_size") or (VIEW["width"], VIEW["height"])
    if s["casting"] and size == s.get("cast_size"):
        return
    cdp = s["cdp"]
    if cdp is None:
        cdp = s["cdp"] = await s["ctx"].new_cdp_session(s["page"])

        def on_frame(e):
            s["frame"] = base64.b64decode(e["data"])
            for v in s["viewers"]:
                v.frame = s["frame"]
                v.event.set()

            async def ack():
                await asyncio.sleep(FRAME_GAP)
                try:
                    await cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
                except Exception:
                    pass
            asyncio.create_task(ack())
        cdp.on("Page.screencastFrame", on_frame)
    elif s["casting"]:
        await cdp.send("Page.stopScreencast")
    s["cast_size"], s["casting"] = size, True
    await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 60, "maxWidth": size[0], "maxHeight": size[1], "everyNthFrame": 1})


async def cast_stop(s: dict):
    if s["casting"] and not s["viewers"]:
        s["casting"] = False
        try:
            await s["cdp"].send("Page.stopScreencast")
        except Exception:
            pass


async def do_click(s: dict, x: float, y: float):
    if s["recording"] is not None:
        d = await s["page"].evaluate(DESCRIBE_JS, [x, y])
        if d and d["tag"] not in ("input", "textarea") or (d and d.get("type") in ("checkbox", "submit", "button")):
            act = "check" if d.get("type") == "checkbox" else ("click" if d["tag"] != "select" else "select")
            s["recording"].append({"action": act, "target": target_of(d), "note": f"Click {target_of(d)}"})
        s["focus"] = d
    await s["page"].mouse.click(x, y)


async def do_type(s: dict, text: str):
    await s["page"].keyboard.type(text[:5000], delay=0 if len(text) > 20 else 5)
    if s["recording"] is not None and s.get("focus"):
        tgt = target_of(s["focus"])
        last = s["recording"][-1] if s["recording"] else None
        if last and last["action"] == "fill" and last["target"] == tgt:
            last["value"] += text
        elif s["focus"].get("type") == "password":
            if not (last and last["action"] == "login"):
                s["recording"].append({"action": "login", "note": "Log in with the saved EMR login"})
        else:
            s["recording"].append({"action": "fill", "target": tgt, "value": text, "note": f"Type into {tgt}"})


KEYS = ("Enter", "Tab", "Backspace", "Escape", "ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight")


async def do_key(s: dict, key: str):
    if key not in KEYS:
        raise HTTPException(422, "Key not allowed")
    await s["page"].keyboard.press(key)


def do_nav(s: dict, what: str):
    async def run():
        try:
            await (s["page"].go_back(wait_until="commit") if what == "back" else s["page"].reload(wait_until="commit"))
        except Exception as e:
            logger.info("browser %s failed: %s", what, str(e)[:120])
    asyncio.create_task(run())


class OpenIn(BaseModel):
    url: str | None = None
    agency_id: str | None = None


def login_url_of(a: dict) -> str:
    return DEMO_EMR_BASE + "/login" if a.get("emr_system") == "nota_demo" else a["emr_url"]


async def active_agency(m: dict) -> dict | None:
    ags = await db.agencies.find({"user_id": m["user_id"]}).sort("created_at", 1).to_list(20)
    u = await db.users.find_one({"user_id": m["user_id"]}, {"browser_agency_id": 1}) or {}
    return next((a for a in ags if a["id"] == u.get("browser_agency_id")), ags[-1] if ags else None)


async def go(s: dict, url: str, wait: str = "commit"):
    try:
        await s["page"].goto(url, wait_until=wait, timeout=25000)
    except Exception as e:
        raise HTTPException(422, "That address isn't one of your EMR addresses" if "ERR_FAILED" in str(e) or "aborted" in str(e).lower() else "Couldn't open the page")


@router.post("/open")
async def open_browser(body: OpenIn | None = None, m: dict = Depends(pro)):
    s = await sess(m)
    if s.get("busy"):
        if body and (body.agency_id or body.url):
            raise HTTPException(409, "The agent is using the browser right now. Switch when it finishes.")
        return {"url": s["page"].url, "agency_id": s.get("agency_id")}
    if body and body.agency_id:
        a = await db.agencies.find_one({"id": body.agency_id, "user_id": m["user_id"]})
        if not a:
            raise HTTPException(404, "Agency not found")
        await db.users.update_one({"user_id": m["user_id"]}, {"$set": {"browser_agency_id": a["id"]}})
        s["agency_id"] = a["id"]
        await go(s, login_url_of(a))
    elif body and body.url:
        s["agency_id"] = None
        await go(s, body.url)
    elif s["page"].url in ("about:blank", ""):
        await open_default(s, m)
    return {"url": s["page"].url, "agency_id": s.get("agency_id")}


async def open_default(s: dict, m: dict):
    a = await active_agency(m)
    s["agency_id"] = a and a["id"]
    try:
        await go(s, login_url_of(a) if a else DEMO_EMR_BASE + "/login")
    except HTTPException as e:
        logger.info("default EMR did not open: %s", e.detail)


@router.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    try:
        from clerk_auth import verify_session_token
        first = await asyncio.wait_for(sock.receive_json(), 10)
        uid = verify_session_token(str(first.get("token") or ""))["sub"]
        m = await db.users.find_one({"user_id": uid}, {"_id": 0})
        if not m or not m.get("role") or not is_pro(m):
            return await sock.close(4403)
    except Exception:
        return await sock.close(4401)
    if (await pods.owner(uid))["pod_id"] != pods.POD_ID:
        return await sock.close(4421)
    v, st = Viewer(sock), {"s": None}

    async def attach():
        t0 = time.monotonic()
        s = await manager.get(uid, m["role"])
        if st["s"] is not s:
            if st["s"]:
                st["s"]["viewers"].discard(v)
            s["viewers"].add(v)
            st["s"] = s
            await cast(s)
            if s["frame"]:
                v.frame = s["frame"]
                v.event.set()
            if s["page"].url in ("about:blank", ""):
                asyncio.create_task(open_default(s, m))
            logger.info("browser ws attach %dms", (time.monotonic() - t0) * 1000)
        return s

    async def sender():
        while True:
            await v.event.wait()
            v.event.clear()
            texts, v.texts = v.texts, []
            for t in texts:
                await sock.send_text(t)
            f, v.frame = v.frame, None
            if f:
                await sock.send_bytes(f)

    async def ticker():
        last, n = None, 0
        while True:
            s = st["s"]
            if s is None or manager.sessions.get(uid) is not s or s["page"].is_closed():
                s = await attach()
            s["seen"] = time.monotonic()
            meta = {"t": "meta", "url": shown_url(s), "busy": bool(s.get("busy")), "agency": s.get("agency_id") or ""}
            if meta != last:
                last = meta
                v.push(meta)
            n += 1
            if n % 50 == 0:
                v.push({"t": "ping"})
            await asyncio.sleep(0.5)

    tasks = []
    try:
        try:
            await attach()
        except HTTPException as e:
            await sock.send_text(json.dumps({"t": "error", "msg": e.detail}))
            return await sock.close(4503)
        tasks = [asyncio.create_task(sender()), asyncio.create_task(ticker())]
        while True:
            msg = await sock.receive_json()
            s, t0, kind = st["s"], time.monotonic(), msg.get("t")
            try:
                if kind == "resize":
                    w = max(320, min(VIEW["width"], int(msg["w"])))
                    await cast(s, w, round(w * VIEW["height"] / VIEW["width"]))
                elif kind == "click":
                    await do_click(s, float(msg["x"]), float(msg["y"]))
                elif kind == "type":
                    await do_type(s, str(msg["text"]))
                elif kind == "key":
                    await do_key(s, str(msg["key"]))
                elif kind == "scroll":
                    await s["page"].mouse.wheel(0, float(msg["dy"]))
                elif kind in ("back", "reload"):
                    do_nav(s, kind)
            except Exception as e:
                logger.info("browser ws %s failed: %s", kind, str(e)[:160])
            dt = (time.monotonic() - t0) * 1000
            if dt > 250:
                logger.info("browser ws %s took %dms", kind, dt)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        for t in tasks:
            t.cancel()
        if st["s"]:
            st["s"]["viewers"].discard(v)
            await cast_stop(st["s"])


@router.post("/login")
async def login(m: dict = Depends(pro)):
    from automation import Runner, StepError
    s = await sess(m)
    if s.get("busy"):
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
    s["busy"] = True
    try:
        await r.do({"action": "login"})
    except StepError as e:
        raise HTTPException(422, e.msg)
    except Exception as e:
        logger.info("browser login failed: %s", str(e)[:200])
        raise HTTPException(422, "Couldn't finish signing in on this page. You can sign in by hand in the browser.")
    finally:
        s["busy"] = False
    s["agency_id"] = a["id"]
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
    if not u or not u.hostname or u.netloc == "localhost:8001":
        return "nota-demo"
    return site_of(u.hostname)


@router.post("/ask")
async def ask(body: AskIn, m: dict = Depends(pro)):
    from automation import ELEMS_JS
    q = body.question.strip()[:2000]
    if not q:
        raise HTTPException(422, "Type a question")
    s = manager.sessions.get(m["user_id"])
    screen = "The cloud browser is not open."
    if s and not s["page"].is_closed():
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


@router.get("/frame")
async def frame(m: dict = Depends(pro)):
    s = await sess(m)
    img = s["frame"] if s["casting"] and s["frame"] else None
    if img is None:
        try:
            img = await asyncio.wait_for(s["page"].screenshot(type="jpeg", quality=60, animations="disabled", caret="initial"), 3)
        except Exception:
            img = s["frame"]
        if img is None:
            raise HTTPException(503, "The page is still loading")
    return Response(content=img, media_type="image/jpeg",
                    headers={"X-Page-Url": shown_url(s), "X-Busy": "1" if s.get("busy") else "0", "X-Agency": s.get("agency_id") or "", "Cache-Control": "no-store",
                             "Access-Control-Expose-Headers": "X-Page-Url, X-Busy, X-Agency"})


@router.post("/click")
async def click(p: Point, m: dict = Depends(pro)):
    await do_click(await sess(m), p.x, p.y)
    return {"ok": True}


@router.post("/type")
async def type_text(t: TypeIn, m: dict = Depends(pro)):
    await do_type(await sess(m), t.text)
    return {"ok": True}


@router.post("/key")
async def key(k: KeyIn, m: dict = Depends(pro)):
    await do_key(await sess(m), k.key)
    return {"ok": True}


@router.post("/scroll")
async def scroll(sc: ScrollIn, m: dict = Depends(pro)):
    s = await sess(m)
    await s["page"].mouse.wheel(0, sc.dy)
    return {"ok": True}


@router.post("/nav/{what}")
async def nav(what: str, m: dict = Depends(pro)):
    s = await sess(m)
    do_nav(s, "back" if what == "back" else "reload")
    return {"url": s["page"].url}


@router.get("/status")
async def status(m: dict = Depends(pro)):
    s = manager.sessions.get(m["user_id"])
    return {"open": bool(s), "recording": bool(s and s["recording"] is not None), "recorded": (s or {}).get("recording") or [],
            "blocked": (s or {}).get("blocked", []), "busy": bool(s and s.get("busy"))}


@router.post("/record/{what}")
async def record(what: str, m: dict = Depends(pro)):
    s = await sess(m)
    if what == "start":
        s["recording"] = [{"action": "goto", "value": "{{emr.login_url}}", "note": "Open the EMR"}]
        return {"recording": True}
    steps, s["recording"] = s["recording"] or [], None
    return {"steps": steps}
