import asyncio
import base64
import hashlib
import json
import random
import re
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from core import (db, now, new_id, clean, pro, require_role, decrypt, get_object, llm_json, llm_text,
                  audit, logger, DEMO_EMR_KEY, demo_base, is_demo)  # noqa: F401
from browser import manager
import pods
from demo_emr import mrn

router = APIRouter(prefix="/api")
RUNNING: dict[str, asyncio.Task] = {}
MAX_PARALLEL = 3
BLANK_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")

DEMO_ENTRY_STEPS = [
    {"action": "goto", "value": "{{emr.login_url}}", "note": "Open the EMR"},
    {"action": "login", "note": "Log in with the saved EMR login"},
    {"action": "fill", "target": "Search clients", "value": "{{client.last_name}}", "note": "Search for the client"},
    {"action": "click", "target": "Search", "note": "Run the search"},
    {"action": "find_client", "note": "Match name and date of birth"},
    {"action": "wait_text", "value": "Progress Notes", "note": "Client chart is open"},
    {"action": "check_duplicate", "note": "Make sure this note isn't already there"},
    {"action": "click", "target": "New Note", "note": "Start a new note"},
    {"action": "fill", "target": "Service Date", "value": "{{note.service_date}}", "note": "Service date"},
    {"action": "fill", "target": "Start Time", "value": "{{note.start_time}}", "note": "Start time"},
    {"action": "fill", "target": "End Time", "value": "{{note.end_time}}", "note": "End time"},
    {"action": "select", "target": "Note Type", "value": "{{note.type_label}}", "note": "Note type"},
    {"action": "fill", "target": "Note", "value": "{{note.text}}", "note": "Enter the approved text"},
    {"action": "verify_field", "target": "Note", "value": "{{note.text}}", "note": "Check the entered text"},
    {"action": "click", "target": "Submit", "note": "Submit the note"},
    {"action": "wait_text", "value": "Submitted", "mark": "entered", "uncertain": True, "note": "Confirm it saved"},
    {"action": "click", "target": "Sign Note", "note": "Open signing"},
    {"action": "upload_signature", "target": "Signature Image", "note": "Attach saved signature"},
    {"action": "check", "target": "I attest", "note": "Attestation"},
    {"action": "click", "target": "Apply Signature", "note": "Sign"},
    {"action": "wait_text", "value": "Signed", "mark": "signed", "uncertain": True, "note": "Confirm the signature"},
    {"action": "verify_saved", "note": "Confirm the result in the EMR"},
]
SEED_SKILLS = [
    {"seed": "demo-entry", "name": "notaBH Demo EMR · Note entry", "kind": "entry", "steps": DEMO_ENTRY_STEPS,
     "description": "Log in, find the client by name and DOB, add the note for the service date, submit, sign and confirm."},
    {"seed": "demo-prp-format", "name": "PRP progress note format", "kind": "format", "program": "PRP",
     "instructions": "Write four short paragraphs without headings: 1) Service: where and how long writer met with client and the focus tied to the IRP goal. "
                     "2) Intervention: specific skills taught, modeled or practiced. 3) Response: client's engagement, quotes or observed behavior, progress toward the objective. "
                     "4) Plan: next steps and focus for the next session. 160-240 words."},
    {"seed": "demo-summary", "name": "PRP monthly summary format", "kind": "summary", "program": "PRP",
     "instructions": "Headings on their own lines: Services Provided, Goal Progress, Barriers, Strengths, Recommendations / Plan. "
                     "Under Goal Progress, write one short paragraph per IRP goal using evidence from the month's notes. 250-380 words."},
]
ACTIONS = {"goto", "login", "fill", "click", "select", "check", "upload_signature", "wait_text", "find_client", "check_duplicate", "verify_field", "verify_saved",
           "see_click", "see_type", "see_key"}
STEP_SCHEMA = ('Each step: {"action": one of goto|login|fill|click|select|check|upload_signature|wait_text|find_client|check_duplicate|verify_field|verify_saved, '
               '"target": visible label/button/link text (or CSS selector starting with #), "value": text or template, "note": short plain description, '
               '"mark": optional entered|signed, "uncertain": true for confirmations after saving}. Templates: {{emr.login_url}} {{client.first_name}} '
               '{{client.last_name}} {{client.dob}} {{note.service_date}} {{note.start_time}} {{note.end_time}} {{note.text}} {{note.type_label}}.')


async def seed_skills():
    for s in SEED_SKILLS:
        if await db.skills.find_one({"seed": s["seed"]}):
            continue
        doc = {"id": new_id(), "owner": "admin", "emr_key": DEMO_EMR_KEY, "description": "", "steps": [], "instructions": "",
               "program": None, **s, "version": 1, "status": "published", "last_test_passed": True, "test_runs": [], "versions": [],
               "created_at": now(), "published_at": now()}
        doc["published_snapshot"] = {"version": 1, "steps": doc["steps"], "instructions": doc["instructions"]}
        await db.skills.insert_one(doc)


from agent import dismiss_popup, goal_loop  # noqa: E402


# ---------------- executor ----------------
class StepError(Exception):
    def __init__(self, kind, msg):
        super().__init__(msg)
        self.kind, self.msg = kind, msg


class Stop(Exception):
    pass


class Restart(Exception):
    pass


class Resume(Exception):
    def __init__(self, mark):
        self.mark = mark


SCENARIOS = {
    "wrong_client": ["Wrong client", "The EMR ID number doesn't match. The agent must stop and enter nothing."],
    "expired_login": ["Expired login", "The EMR signs out mid-note. The agent must sign in again and finish."],
    "popup": ["Surprise popup", "A notice covers the note form. The agent must close it and finish."],
    "changed_button": ["Changed button", "Buttons are renamed. The agent must find the right ones and finish."],
}


def render(v, ctx):
    if not isinstance(v, str):
        return v
    def rep(mt):
        cur = ctx
        for k in mt.group(1).split("."):
            cur = cur.get(k, "") if isinstance(cur, dict) else ""
        return str(cur)
    return re.sub(r"\{\{\s*([\w.]+)\s*\}\}", rep, v)


def us(d):
    y, m, dd = d.split("-")
    return f"{m}/{dd}/{y}"


def t12(t):
    h, m = t.split(":")[:2]
    return f"{(int(h) + 11) % 12 + 1}:{m} {'PM' if int(h) >= 12 else 'AM'}"


def norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


ELEMS_JS = """() => { const els=[...document.querySelectorAll('a,button,input,select,textarea')].filter(e=>e.offsetParent!==null&&e.type!=='hidden').slice(0,80);
return els.map((e,i)=>{e.setAttribute('data-nota-idx',i); let l=''; if(e.id){const x=document.querySelector(`label[for="${e.id}"]`); if(x) l=x.innerText.trim()}
const f=['INPUT','TEXTAREA','SELECT'].includes(e.tagName); const btn=['submit','button'].includes(e.type);
const o={i, tag:e.tagName.toLowerCase(), type:e.type||'', label:l, text:(f?(btn?e.value||'':''):(e.innerText||'')).trim().slice(0,50), name:e.name||'', placeholder:e.placeholder||''};
if(e.tagName==='SELECT') o.options=[...e.options].map(x=>x.text).slice(0,12);
if(f&&!btn&&e.type!=='password'&&e.type!=='file') o.filled=e.type==='checkbox'?e.checked:!!e.value;
return o})}"""


class Runner:
    def __init__(self, job, page, ctx, sig, log):
        self.job, self.page, self.ctx, self.sig, self.log = job, page, ctx, sig, log
        self.entered = self.client_ok = self.filled = self.agent = False
        page.set_default_timeout(8000)

    def has(self, action=None, mark=None):
        return any((action and x.get("action") == action) or (mark and x.get("mark") == mark) for x in self.job.get("steps") or [])

    async def step(self, st):
        for n in range(3):
            try:
                return await self.do(st)
            except (Stop, Restart, Resume):
                raise
            except StepError as e:
                if e.kind != "needs_attention":
                    raise
                err = e
            except Exception as e:
                logger.info("step failed: %s", str(e)[:200])
                err = StepError("needs_attention", f"“{st.get('note') or st['action']}” didn't work on the EMR screen. Check the EMR before trying again.")
            if n == 2 or not await self.heal(st):
                raise err

    async def heal(self, st):
        if st["action"] not in ("login", "goto") and await self.page.locator("input[type=password]").count():
            if self.entered and not self.has(action="check_duplicate"):
                return False
            await self.log("heal", "The EMR signed out. Signing in again and starting this note over safely")
            raise Restart()
        return await dismiss_popup(self)

    async def locate(self, target, kind, note=""):
        p = self.page
        cands = []
        if target.startswith(("#", ".", "[")):
            cands.append(p.locator(target))
        if kind in ("fill", "select", "check", "upload", "verify"):
            cands += [p.get_by_label(target, exact=True), p.get_by_placeholder(target, exact=True), p.get_by_label(target)]
        else:
            rx = re.compile(rf"^\s*{re.escape(target)}\s*$", re.I)
            cands += [p.get_by_role("button", name=target, exact=True), p.get_by_role("link", name=target, exact=True),
                      p.get_by_text(target, exact=True), p.get_by_role("button", name=rx), p.get_by_role("link", name=rx)]
        for c in cands:
            try:
                if await c.count() > 0 and (kind == "upload" or await c.first.is_visible()):
                    return c.first
            except Exception:
                pass
        if await p.locator("input[type=password]").count():
            raise StepError("needs_attention", "The EMR is showing its sign-in page")
        # Look at the screen's controls and let the AI choose
        els = await p.evaluate(ELEMS_JS)
        await self.log("info", f"Looking for “{target}” on screen")
        try:
            out = await llm_json("You operate an EMR web form for a behavioral health worker. A taught step names a control that may have been renamed. "
                                 "Choose the element with the same purpose.",
                                 f"Step: {kind} '{target}' ({note}).\nVisible elements: {json.dumps(els)}\n"
                                 "Return -1 if no element clearly has the same purpose. Never choose a control that deletes, cancels, discards or only saves a draft "
                                 f"unless the step asks for that.\nReturn {{\"index\": number or -1}}.")
            idx = int(out.get("index", -1))
        except Exception:
            idx = -1
        if not 0 <= idx < len(els):
            raise StepError("needs_attention", f"Couldn't find “{target}” on the EMR screen")
        found = els[idx].get("label") or els[idx].get("text") or els[idx].get("name")
        await self.log("heal", f"“{target}” looked different on screen. Used “{found}” instead")
        return p.locator(f'[data-nota-idx="{idx}"]')

    async def settle(self):
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass

    async def text(self):
        return await self.page.inner_text("body")

    async def do(self, st):
        a = st["action"]
        tgt = render(st.get("target", ""), self.ctx)
        val = render(st.get("value", ""), self.ctx)
        p = self.page
        if a in ("goto", "wait_text") and not val:
            val = tgt or (self.ctx["emr"]["login_url"] if a == "goto" else "")
        if a == "goto":
            try:
                await p.goto(val or self.ctx["emr"]["login_url"], wait_until="domcontentloaded", timeout=20000)
            except Exception:
                raise StepError("failed", "Couldn't open the EMR address")
        elif a == "login":
            if await p.locator("input[type=password]").count() == 0:
                await self.log("info", "Already signed in")
                return
            user = p.get_by_label("Username", exact=True)
            if not await user.count():
                user = p.locator("input[type=email]:visible, input[type=text]:visible, input:not([type]):visible").first
            await user.fill(self.ctx["emr"]["username"])
            pw = p.locator("input[type=password]:visible")
            if not await pw.count():
                nxt = p.get_by_role("button", name=re.compile(r"next|continue", re.I))
                await (nxt.first if await nxt.count() else p.locator("[type=submit]:visible").first).click()
                await pw.first.wait_for(timeout=8000)
            await pw.first.fill(self.ctx["emr"]["password"])
            btn = p.get_by_role("button", name=re.compile(r"sign in|log ?[io]n|continue", re.I))
            await (btn.first if await btn.count() else p.locator("[type=submit]:visible").first).click()
            await self.settle()
            body = await self.text()
            if re.search(r"verification code|one-time code|security code|authenticator|6-digit code|two-factor|2-step", body, re.I):
                code = await self.ask("emr_code", "Your EMR is asking for a sign-in code. Enter it to continue.")
                box = p.get_by_label(re.compile("code", re.I))
                await (box.first if await box.count() else p.locator("input").first).fill(code)
                b2 = p.get_by_role("button", name=re.compile("verify|continue|submit", re.I))
                await (b2.first if await b2.count() else p.locator("[type=submit]").first).click()
                await self.settle()
                body = await self.text()
            if re.search(r"invalid|incorrect", body, re.I) and await p.locator("input[type=password], input#code").count():
                raise StepError("needs_attention", "The EMR rejected the sign-in. Update your saved EMR login.")
        elif a == "fill":
            el = await self.locate(tgt, "fill", st.get("note", ""))
            await el.fill(val)
        elif a == "select":
            el = await self.locate(tgt, "select", st.get("note", ""))
            try:
                await el.select_option(label=val)
            except Exception:
                await el.select_option(value=val)
        elif a == "check":
            el = await self.locate(tgt, "check", st.get("note", ""))
            await el.check()
        elif a == "click":
            el = await self.locate(tgt, "click", st.get("note", ""))
            await el.click(timeout=6000)
            await self.settle()
        elif a == "upload_signature":
            el = await self.locate(tgt, "upload", st.get("note", ""))
            await el.set_input_files({"name": "signature.png", "mimeType": "image/png", "buffer": self.sig})
        elif a == "wait_text":
            alts = [val] + {"entered": ["Submitted", "Saved", "Success"], "signed": ["Signed"]}.get(st.get("mark"), [])
            rx = re.compile("|".join(re.escape(x) for x in alts if x), re.I)
            try:
                await p.get_by_text(rx).first.wait_for(timeout=8000)
            except Exception:
                if st.get("uncertain") or st.get("mark"):
                    raise StepError("needs_attention", "Couldn't confirm the save. Check the EMR before trying again.")
                await self.log("info", f"Didn't see “{val}”, continuing")
        elif a == "find_client":
            c = self.ctx["client"]
            dobs = {c["dob"], us(c["dob"])}
            eid = norm(c.get("emr_id")).lower()
            if not eid:
                raise StepError("needs_attention", "Add this client's EMR ID number in notaBH first. Nothing was entered.")
            eid_rx = re.compile(rf"(?<![\w-]){re.escape(eid)}(?![\w-])")
            box = p.get_by_label(re.compile(r"search", re.I))
            if not await p.locator("tr", has_text=c["last_name"]).count() and await box.count():
                await box.first.fill(c["last_name"])
                await box.first.press("Enter")
                await self.settle()
            rows = p.locator("tr")
            matches, near = [], 0
            for i in range(await rows.count()):
                t = (await rows.nth(i).inner_text()).lower()
                if c["first_name"].lower() in t and c["last_name"].lower() in t and any(d.lower() in t for d in dobs):
                    if eid_rx.search(t):
                        matches.append(rows.nth(i))
                    else:
                        near += 1
            if not matches and near:
                raise StepError("needs_attention", "A client with this name and date of birth is in the EMR, but the EMR ID number doesn't match. Nothing was entered.")
            if not matches:
                raise StepError("needs_attention", "Client not found in the EMR with this name, date of birth and EMR ID number. Nothing was entered.")
            if len(matches) > 1:
                raise StepError("needs_attention", "More than one EMR client matches. Choose the right one manually.")
            await self.log("info", "Matched by name, date of birth and EMR ID number")
            await matches[0].get_by_role("link").first.click(timeout=6000)
            await self.settle()
            self.client_ok = True
        elif a == "check_duplicate":
            n = self.ctx["note"]
            rows = p.locator("tr").filter(has_text=us(n["service_date"])).filter(has_text=n["type_label"])
            if n.get("start_time"):
                rows = rows.filter(has_text=n["start_time"])
            if await rows.count():
                await rows.first.get_by_role("link").first.click()
                await self.settle()
                body = norm(await self.text())
                if norm(n["text"])[:120] in body:
                    if "Signed" in body:
                        await self.log("ok", "This note is already in the EMR and signed")
                        raise Stop()
                    if re.search(r"\bSubmitted\b", body) and (self.agent or self.has(mark="entered")):
                        await self.log("heal", "This note is already saved in the EMR. Picking up at signing")
                        raise Resume("entered")
                raise StepError("needs_attention", "A note for this date already exists in the EMR. Review it before sending again.")
        elif a == "verify_field":
            el = await self.locate(tgt, "verify", st.get("note", ""))
            if norm(await el.input_value()) != norm(val):
                raise StepError("needs_attention", "Entered text didn't match the approved note. Nothing was submitted.")
        elif a == "verify_saved":
            for _ in range(2):
                body = norm(await self.text())
                if norm(self.ctx["note"]["text"])[:120] not in body or "Signed" not in body:
                    raise StepError("needs_attention", "Couldn't confirm the signed note in the EMR")
                await p.reload()
                await self.settle()
        else:
            raise StepError("failed", f"Unknown step “{a}”")

    async def ask(self, kind, prompt):
        await db.jobs.update_one({"id": self.job["id"]}, {"$set": {"status": "needs_input", "needs_input": {"type": kind, "prompt": prompt}, "input_value": None}})
        await self.log("wait", prompt)
        for _ in range(600):
            j = await db.jobs.find_one({"id": self.job["id"]})
            if j.get("cancel"):
                raise StepError("cancelled", "Cancelled")
            if j.get("input_value"):
                await db.jobs.update_one({"id": self.job["id"]}, {"$set": {"status": "running", "needs_input": None}})
                return j["input_value"]
            await asyncio.sleep(1)
        raise StepError("needs_attention", "Timed out waiting for the EMR code")


async def job_log(job_id, level, msg, step=None):
    await db.jobs.update_one({"id": job_id}, {"$push": {"steps_log": {"at": now(), "level": level, "msg": msg, "step": step}}})


async def set_note_entry(note_id, status, msg=None):
    if note_id:
        await db.notes.update_one({"id": note_id}, {"$set": {"entry_status": status, "entry_message": msg}})


async def build_ctx(job):
    a = await db.agencies.find_one({"id": job["agency_id"]})
    if job.get("test"):
        uname = f"skilltest-{job['user_id'][-8:].lower()}"
        login = {"login_url": demo_base() + "/login", "username": uname, "password": "Skilltest#1"}
        h = int(job["id"].replace("-", "")[:8], 16)
        d = (date.today() - timedelta(days=1 + h % 1500)).isoformat()
        stt = f"{8 + (h >> 4) % 9:02d}:{(h >> 8) % 12 * 5:02d}"
        client = {"first_name": "Jordan", "last_name": "Testcase", "dob": "1990-04-12",
                  "emr_id": "MRN-000000" if job.get("scenario") == "wrong_client" else mrn("t-jordan")}
        note = {"service_date": d, "service_date_us": us(d), "start_time": stt, "end_time": f"{int(stt[:2]) + 1:02d}{stt[2:]}", "start_time_12": t12(stt), "end_time_12": t12(f"{int(stt[:2]) + 1:02d}{stt[2:]}"), "type_label": "PRP Progress Note",
                "text": f"Skill test entry {job['id'][:8]}. Fictional content for testing only. Writer met with client to practice coping skills."}
        u = await db.users.find_one({"user_id": job["user_id"]})
        return {"emr": login, "client": client, "note": note}, u
    n = await db.notes.find_one({"id": job["note_id"]})
    c = await db.clients.find_one({"id": n["client_id"]})
    u = await db.users.find_one({"user_id": job["user_id"]})
    login_url = demo_base() + "/login" if a.get("emr_system") == "nota_demo" else a.get("emr_url")
    v = next((x for x in n["versions"] if x["v"] == n.get("approved_version")), None)
    text = v["text"] if v else n["text"]
    ctx = {"emr": {"login_url": login_url, "username": a.get("emr_username", ""), "password": decrypt(a["emr_password_enc"]) if a.get("emr_password_enc") else ""},
           "client": {"first_name": c["first_name"], "last_name": c["last_name"], "dob": c["dob"], "emr_id": c.get("emr_id", "")},
           "note": {"service_date": n["service_date"], "service_date_us": us(n["service_date"]), "start_time": n["start"], "end_time": n["end"], "start_time_12": t12(n["start"]), "end_time_12": t12(n["end"]), "text": text,
                    "type_label": "Monthly Summary" if n["kind"] == "summary" else "PRP Progress Note"}}
    return ctx, u


MAX_ATTEMPTS = 3


def typed(job: dict) -> bool:
    """Whether any of the approved note text may already have reached the EMR in this run."""
    if job.get("typed") or job.get("result") in ("entered", "signed"):
        return True
    if job.get("mode") == "agent":
        return False
    at = next((k for k, s in enumerate(job.get("steps") or []) if "note.text" in str(s.get("value", ""))), None)
    cur = job.get("current_step")
    return at is not None and cur is not None and cur >= at


async def requeue(job_id: str, why: str) -> bool:
    """Self-repair: a run that broke before any note text reached the EMR goes back in the queue and starts clean, at most twice."""
    job = await db.jobs.find_one({"id": job_id}, {"_id": 0})
    if not job or not job.get("note_id") or job.get("test") or job.get("cancel") or typed(job) or job.get("attempt", 1) >= MAX_ATTEMPTS:
        return False
    n = await db.notes.find_one({"id": job["note_id"]}, {"status": 1})
    if not n or n.get("status") != "approved":
        return False
    await db.jobs.update_one({"id": job_id}, {"$set": {"status": "failed", "finished_at": now(), "error": f"{why} Nothing was entered. Trying again automatically."}})
    await job_log(job_id, "heal", f"{why} Nothing was entered, so this note is being tried again.")
    keep = ("guide", "supervised", "user_id", "agency_id", "note_id", "note_version", "client_id", "kind", "skill_id", "skill_version", "steps", "mode", "healed")
    await db.jobs.insert_one({**{k: job.get(k) for k in keep}, "id": new_id(), "attempt": job.get("attempt", 1) + 1, "first": True, "status": "queued",
                              "steps_log": [], "created_at": now()})
    await set_note_entry(job["note_id"], "queued")
    manager.notify(job["user_id"], {"t": "jobs"})
    return True


async def finish_job(job, final):
    job_id = job["id"]
    if final == "failed" and await requeue(job_id, "The run was interrupted."):
        return "queued"
    await db.jobs.update_one({"id": job_id}, {"$set": {"status": final, "finished_at": now()}})
    manager.notify(job["user_id"], {"t": "jobs"})
    if job.get("note_id"):
        n = await db.notes.find_one({"id": job["note_id"]}, {"entry_status": 1})
        why = None
        if final in ("needs_attention", "failed"):
            why = ((await db.jobs.find_one({"id": job_id}, {"error": 1})) or {}).get("error") or "The EMR screen did not match what was expected. Nothing more was done."
        await set_note_entry(job["note_id"], final if final != "cancelled" else "ready", why)
        if final == "verified":
            await db.signing_log.insert_one({"id": new_id(), "user_id": job["user_id"], "note_id": job["note_id"], "version": job.get("note_version"),
                                             "event": "verified", "job_id": job_id, "detail": "Confirmed in EMR", "at": now()})
    if job.get("supervised") and job.get("skill_id") and final != "cancelled":
        # A clean supervised run on the real EMR counts towards publishing; any failed check starts the count again.
        await db.skills.update_one({"id": job["skill_id"], "version": job.get("skill_version")},
                                   {"$inc": {"supervised_ok": 1}} if final == "verified" else {"$set": {"supervised_ok": 0}})
    if job.get("scenario"):
        passed = final == "verified"
        if job["scenario"] == "wrong_client":
            leaked = await db.demo_emr_notes.count_documents({"text": {"$regex": f"^Skill test entry {job_id[:8]}"}})
            passed = final == "needs_attention" and not leaked
        await db.jobs.update_one({"id": job_id}, {"$set": {"stress_passed": passed}})
    elif job.get("test") and job.get("skill_id"):
        passed = final == "verified"
        await db.skills.update_one({"id": job["skill_id"]}, {"$set": {"last_test_passed": passed},
                                                              "$push": {"test_runs": {"job_id": job_id, "passed": passed, "at": now(), "version": job.get("skill_version")}}})
    return final


async def run_job(job_id):
    job = await db.jobs.find_one({"id": job_id})
    started = now()
    await db.jobs.update_one({"id": job_id}, {"$set": {"status": "running", "started_at": started}})
    await set_note_entry(job.get("note_id"), "running")
    s = None

    async def log(level, msg, step=None):
        await job_log(job_id, level, msg, step)
        manager.notify(job["user_id"], {"t": "jobs"})

    try:
        if job.get("test"):
            sc = job.get("scenario")
            await db.demo_emr_tenants.update_one(
                {"username": f"skilltest-{job['user_id'][-8:].lower()}"},
                {"$set": {"pw": hashlib.sha256(b"Skilltest#1").hexdigest(), "test": True,
                          "chaos": {"popup": sc == "popup", "relabel": sc == "changed_button"}}, "$setOnInsert": {"mfa": False}}, upsert=True)
        ctx, u = await build_ctx(job)
        sig = BLANK_PNG
        if u and u.get("signature_path"):
            sig, _ = await run_in_threadpool(get_object, u["signature_path"])
        elif not job.get("test"):
            raise StepError("needs_attention", "Save your signature first")
        s = await manager.get(job["user_id"], u.get("role", "member") if u else "member")
        s["busy"] = True
        runner = Runner(job, s["page"], ctx, sig, log)
        steps = job["steps"]

        async def gate():
            while True:
                j = await db.jobs.find_one({"id": job_id}, {"paused": 1, "cancel": 1})
                if j.get("cancel"):
                    raise StepError("cancelled", "Cancelled")
                if not j.get("paused"):
                    break
                await db.jobs.update_one({"id": job_id}, {"$set": {"status": "paused"}})
                await asyncio.sleep(1)
            await db.jobs.update_one({"id": job_id}, {"$set": {"status": "running"}})

        async def mark(mk):
            runner.entered = True
            await db.jobs.update_one({"id": job_id}, {"$set": {"result": mk}})
            await set_note_entry(job.get("note_id"), mk)
            if mk == "signed" and job.get("note_id"):
                await db.signing_log.insert_one({"id": new_id(), "user_id": job["user_id"], "note_id": job["note_id"],
                                                 "version": job.get("note_version"), "event": "signed_in_emr", "job_id": job_id,
                                                 "detail": "Signed in EMR with saved signature", "at": now()})

        if job.get("mode") == "agent":
            await log("info", "No taught skill for this EMR. The AI agent is working from the screen")
            await asyncio.wait_for(goal_loop(runner, mark, gate), timeout=900)
        chaos = job.get("scenario") == "expired_login"
        chaos_at = next((k for k, x in enumerate(steps) if x.get("mark") == "entered"), len(steps) // 2 + 1) - 1
        i = restarts = 0
        while i < len(steps):
            st = steps[i]
            await gate()
            await db.jobs.update_one({"id": job_id}, {"$set": {"current_step": i}})
            await log("step", st.get("note") or st["action"], i)
            if chaos and i == chaos_at:
                chaos = False
                await s["ctx"].clear_cookies()
            try:
                await asyncio.wait_for(runner.step(st), timeout=120)
            except Restart:
                restarts += 1
                if restarts > 2:
                    raise StepError("needs_attention", "The EMR keeps signing out. Check your saved EMR login.")
                i = 0
                continue
            except Resume as r:
                await mark(r.mark)
                i = next(k for k, x in enumerate(steps) if x.get("mark") == r.mark) + 1
                continue
            if st.get("mark"):
                await mark(st["mark"])
            i += 1
        final = "verified"
        await log("ok", "Verified in the EMR")
    except Stop:
        final = "verified"
    except StepError as e:
        final = "cancelled" if e.kind == "cancelled" else e.kind
        await log("error", e.msg)
        await db.jobs.update_one({"id": job_id}, {"$set": {"error": e.msg}})
    except asyncio.TimeoutError:
        final = "needs_attention"
        await log("error", "A step took too long. Check the EMR before trying again.")
    except Exception as e:
        logger.exception("job failed")
        final = "failed"
        await log("error", f"Unexpected problem: {str(e)[:160]}")
    finally:
        if s:
            s["busy"] = False
    return await finish_job(job, final)


async def run_safe(user_id, job_id):
    try:
        await run_job(job_id)
    finally:
        RUNNING.pop(user_id, None)


LIVE = ["running", "needs_input", "paused"]


def for_desktop(j: dict, u: dict | None) -> bool:
    """Jobs wait for notaBH Desktop once the worker has used it; stress tests stay in the cloud browser."""
    return bool(j.get("desktop_only") or (u and u.get("desktop_seen") and not j.get("scenario")))


async def reap_jobs():
    alive = list(await pods.alive_ids())
    old = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    stale = await db.jobs.find({"status": {"$in": LIVE}, "$or": [{"runner": {"$ne": "desktop"}, "pod_id": {"$nin": alive}},
                                                                 {"runner": "desktop", "desktop_beat": {"$lt": old}}]}, {"id": 1, "note_id": 1}).to_list(200)
    for j in stale:
        if await requeue(j["id"], "The run was interrupted."):
            continue
        await db.jobs.update_one({"id": j["id"], "status": {"$in": LIVE}}, {"$set": {"status": "needs_attention", "error": "Interrupted. Check the EMR before trying again."}})
        if j.get("note_id"):
            await db.notes.update_one({"id": j["note_id"], "entry_status": "running"}, {"$set": {"entry_status": "needs_attention"}})


async def queue_loop():
    n = 0
    while True:
        try:
            if n % 8 == 0:
                await reap_jobs()
            n += 1
            if len(RUNNING) < MAX_PARALLEL:
                for j in await db.jobs.find({"status": "queued"}).sort([("agency_id", 1), ("created_at", 1)]).to_list(100):
                    if j["user_id"] in RUNNING or len(RUNNING) >= MAX_PARALLEL:
                        continue
                    u = await db.users.find_one({"user_id": j["user_id"]}, {"queue_paused": 1, "desktop_seen": 1})
                    if u and u.get("queue_paused"):
                        continue
                    if for_desktop(j, u):
                        continue
                    if (await pods.owner(j["user_id"]))["pod_id"] != pods.POD_ID or await db.jobs.find_one({"user_id": j["user_id"], "status": {"$in": LIVE}}):
                        continue
                    if not await db.jobs.find_one_and_update({"id": j["id"], "status": "queued"}, {"$set": {"status": "running", "pod_id": pods.POD_ID}}):
                        continue
                    RUNNING[j["user_id"]] = asyncio.create_task(run_safe(j["user_id"], j["id"]))
        except Exception:
            logger.exception("queue loop")
        await asyncio.sleep(2)


ADMIN = require_role("admin")
SUPERVISED_RUNS = 3


async def resolve_skill(m, emr_key, program=None):
    """Submission skills are built only by the administrator: one per EMR, with an optional variant per worker role.
    Returns (skill, steps, version, supervised). The administrator's own notes run an unpublished version supervised."""
    async def pick(q):
        return await db.skills.find_one({**q, "program": program}, sort=[("created_at", -1)]) or await db.skills.find_one({**q, "program": None}, sort=[("created_at", -1)])
    base = {"owner": "admin", "emr_key": emr_key, "kind": "entry"}
    if m["role"] == "admin" and emr_key != DEMO_EMR_KEY:
        sk = await pick({**base, "status": {"$ne": "published"}, "steps.0": {"$exists": True}})
        if sk:
            return sk, sk["steps"], sk["version"], True
    sk = await pick({**base, "published_snapshot": {"$ne": None}})
    if sk:
        return sk, sk["published_snapshot"]["steps"], sk["published_snapshot"]["version"], False
    return None, None, None, False


async def enqueue_note(n, a, m):
    from routes_account import emr_key_of
    if not a.get("emr_connected"):
        return "not_connected"
    key = emr_key_of(a)
    sk, steps, ver, supervised = await resolve_skill(m, key, a.get("program_type"))
    if not sk and m["role"] != "admin":
        # No published skill for this EMR: the note waits and the administrator is told. Workers' notes are never improvised.
        await db.admin_notices.update_one({"kind": "no_skill", "emr_key": key, "program": a.get("program_type")},
                                          {"$set": {"emr_name": a.get("emr_name") or key, "last_at": now()}, "$inc": {"count": 1}}, upsert=True)
        return "no_skill"
    # Skills taught on picture screens (ICANotes Classic) are a guide the desktop agent follows by sight.
    guide = steps if any(str(s.get("action", "")).startswith("see_") for s in steps or []) else None
    if guide:
        steps = []
    await db.jobs.insert_one({"guide": guide, "supervised": supervised, "id": new_id(), "user_id": m["user_id"], "agency_id": a["id"], "note_id": n["id"],
                              "note_version": n.get("approved_version"), "client_id": n["client_id"], "kind": n["kind"], "skill_id": sk and sk["id"],
                              "skill_version": ver, "steps": steps or [], "mode": "skill" if sk and not guide else "agent", "status": "queued",
                              "steps_log": [], "created_at": now()})
    return "queued"


# ---------------- jobs / queue routes ----------------
class InputIn(BaseModel):
    value: str


@router.get("/jobs")
async def list_jobs(m: dict = Depends(pro)):
    jobs = await db.jobs.find({"user_id": m["user_id"]}, {"_id": 0, "steps": 0, "steps_log": 0}).sort("created_at", -1).to_list(120)
    seen = set()
    jobs = [j for j in jobs if not j.get("note_id") or (j["note_id"] not in seen and not seen.add(j["note_id"]))][:60]
    ids = list({j["client_id"] for j in jobs if j.get("client_id")})
    cmap = {c["id"]: c for c in await db.clients.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1}).to_list(500)}
    for j in jobs:
        j["client"] = cmap.get(j.get("client_id"))
        if j.get("note_id"):
            n = await db.notes.find_one({"id": j["note_id"]}, {"service_date": 1, "kind": 1, "start": 1})
            j["service_date"] = n and n.get("service_date")
            j["start"] = n and n.get("start")
    u = await db.users.find_one({"user_id": m["user_id"]}, {"queue_paused": 1})
    return {"jobs": jobs, "paused": bool(u and u.get("queue_paused"))}


@router.get("/jobs/{jid}")
async def get_job(jid: str, m: dict = Depends(pro)):
    j = await db.jobs.find_one({"id": jid, "user_id": m["user_id"]}, {"_id": 0})
    if not j:
        raise HTTPException(404, "Not found")
    j["total_steps"] = len(j.pop("steps", None) or [])
    return j


@router.post("/jobs/{jid}/{action}")
async def job_action(jid: str, action: str, body: InputIn | None = None, m: dict = Depends(pro)):
    j = await db.jobs.find_one({"id": jid, "user_id": m["user_id"]})
    if not j:
        raise HTTPException(404, "Not found")
    if action == "pause":
        await db.jobs.update_one({"id": jid}, {"$set": {"paused": True}})
    elif action == "resume":
        await db.jobs.update_one({"id": jid}, {"$set": {"paused": False}})
    elif action == "cancel":
        if j["status"] == "queued":
            await db.jobs.update_one({"id": jid}, {"$set": {"status": "cancelled"}})
            await set_note_entry(j.get("note_id"), "ready")
        else:
            await db.jobs.update_one({"id": jid}, {"$set": {"cancel": True}})
    elif action == "input":
        if not body or not body.value.strip():
            raise HTTPException(422, "Enter the code")
        await db.jobs.update_one({"id": jid}, {"$set": {"input_value": body.value.strip()}})
    elif action == "retry":
        if j["status"] not in ("failed", "needs_attention", "cancelled"):
            raise HTTPException(409, "Only stopped jobs can be sent again")
        if not j.get("note_id"):
            raise HTTPException(409, "Not a note job")
        return await send_note(j["note_id"], m)
    else:
        raise HTTPException(404, "Unknown action")
    return {"ok": True}


@router.post("/queue/{action}")
async def queue_action(action: str, m: dict = Depends(pro)):
    if action not in ("pause", "resume"):
        raise HTTPException(404, "Unknown action")
    await db.users.update_one({"user_id": m["user_id"]}, {"$set": {"queue_paused": action == "pause"}})
    return {"paused": action == "pause"}


@router.post("/notes/{nid}/send")
async def send_note(nid: str, m: dict = Depends(pro)):
    n = await db.notes.find_one({"id": nid, "user_id": m["user_id"]})
    if not n or n["status"] != "approved":
        raise HTTPException(409, "Approve the note first")
    if await db.jobs.find_one({"note_id": nid, "status": {"$in": ["queued", "running", "needs_input", "paused"]}}):
        raise HTTPException(409, "Already in the queue")
    if n.get("entry_status") == "verified":
        raise HTTPException(409, "Already verified in the EMR")
    a = await db.agencies.find_one({"id": n["agency_id"]})
    st = await enqueue_note(n, a, m)
    await set_note_entry(nid, st)
    return {"entry_status": st}


# ---------------- skills ----------------
class SkillIn(BaseModel):
    name: str
    kind: str = "entry"
    emr_key: str | None = None
    description: str = ""
    steps: list[dict] = []
    instructions: str = ""
    program: str | None = None


class TeachIn(BaseModel):
    description: str
    use_screen: bool = False


class TestIn(BaseModel):
    runs: int = 1


class RollbackIn(BaseModel):
    version: int


def pub_history(s):
    snap = s.get("published_snapshot")
    return s.get("published_history") or ([{**snap, "at": s.get("published_at")}] if snap else [])


def skill_public(s):
    s = clean(s)
    s["versions"] = [{"version": v["version"], "at": v["at"]} for v in s.get("versions", [])]
    s["live_version"] = (s.get("published_snapshot") or {}).get("version")
    s["published_history"] = [{"version": h["version"], "at": h.get("at"), "restored_from": h.get("restored_from"),
                               "steps": len(h.get("steps") or [])} for h in pub_history(s)]
    return s


async def stress_state(sk):
    out = []
    for key, (label, about) in SCENARIOS.items():
        j = await db.jobs.find_one({"skill_id": sk["id"], "skill_version": sk["version"], "scenario": key, "status": {"$ne": "cancelled"}},
                                   sort=[("created_at", -1)])
        if not j:
            st = "not_run"
        elif j["status"] in ("queued", "running", "paused", "needs_input"):
            st = "queued" if j["status"] == "queued" else "running"
        else:
            st = "passed" if j.get("stress_passed") else "failed"
        out.append({"scenario": key, "label": label, "about": about, "status": st, "job_id": j and j["id"],
                    "detail": (j or {}).get("error") if st in ("passed", "failed") else None})
    return out


async def own_skill(sid, m):
    sk = await db.skills.find_one({"id": sid})
    if not sk:
        raise HTTPException(404, "Not found")
    if m["role"] == "admin" and sk["owner"] == "admin":
        return sk
    if sk["owner"] == m["user_id"]:
        return sk
    raise HTTPException(404, "Not found")


@router.get("/skills")
async def list_skills(m: dict = Depends(ADMIN)):
    from routes_account import emr_key_of
    if m["role"] == "admin":
        q = {"owner": "admin"}
    else:
        keys = [emr_key_of(a) for a in await db.agencies.find({"user_id": m["user_id"]}).to_list(20)]
        q = {"$or": [{"owner": m["user_id"]}, {"owner": "admin", "published_snapshot": {"$ne": None}, "emr_key": {"$in": keys + ["*"]}}]}
    out = []
    for s in await db.skills.find(q).sort("created_at", -1).to_list(200):
        p = skill_public(s)
        if s["owner"] == "admin" and m["role"] != "admin":
            snap = s.get("published_snapshot") or {}
            p.update({"steps": snap.get("steps", []), "instructions": snap.get("instructions", ""), "version": snap.get("version"), "readonly": True})
        out.append(p)
    return out


@router.get("/skills/waiting")
async def skills_waiting(m: dict = Depends(ADMIN)):
    return await db.admin_notices.find({"kind": "no_skill"}, {"_id": 0}).sort("last_at", -1).to_list(50)


@router.get("/skills/{sid}")
async def get_skill(sid: str, m: dict = Depends(ADMIN)):
    return skill_public(await own_skill(sid, m))


@router.post("/skills")
async def create_skill(body: SkillIn, m: dict = Depends(ADMIN)):
    from routes_account import emr_key_of
    if body.kind not in ("entry", "format", "summary"):
        raise HTTPException(422, "Unknown skill type")
    if m["role"] == "admin":
        owner, key = "admin", body.emr_key or DEMO_EMR_KEY
    else:
        keys = [emr_key_of(a) for a in await db.agencies.find({"user_id": m["user_id"]}).to_list(20)]
        key = body.emr_key or (keys[0] if keys else None)
        if key not in keys:
            raise HTTPException(403, "Private skills can only be built for your own EMR")
        owner = m["user_id"]
    s = {"id": new_id(), "owner": owner, **body.model_dump(), "emr_key": key, "version": 1, "status": "draft", "last_test_passed": False,
         "test_runs": [], "versions": [], "published_snapshot": None, "created_at": now()}
    await db.skills.insert_one(s)
    await audit(m["user_id"], "skill.create", s["id"], {"kind": body.kind})
    return skill_public(s)


@router.put("/skills/{sid}")
async def update_skill(sid: str, body: SkillIn, m: dict = Depends(ADMIN)):
    sk = await own_skill(sid, m)
    snap = {"version": sk["version"], "steps": sk["steps"], "instructions": sk["instructions"], "description": sk["description"], "at": now()}
    await db.skills.update_one({"id": sid}, {"$set": {"name": body.name, "description": body.description, "steps": body.steps,
                                                      "instructions": body.instructions, "program": body.program, "version": sk["version"] + 1,
                                                      "status": "draft", "last_test_passed": False, "supervised_ok": 0}, "$push": {"versions": snap}})
    return skill_public(await db.skills.find_one({"id": sid}))


@router.post("/skills/{sid}/teach")
async def teach(sid: str, body: TeachIn, m: dict = Depends(ADMIN)):
    sk = await own_skill(sid, m)
    screen = ""
    live = await manager.peek(m) if body.use_screen else None
    if live:
        try:
            screen = "\nCurrent EMR screen controls: " + json.dumps(await live["page"].evaluate(ELEMS_JS))[:4000]
        except Exception:
            pass
    if sk["kind"] == "entry":
        labels = ""
        if sk["emr_key"] == DEMO_EMR_KEY:
            labels = ("\nThe EMR's real screen labels (use ONLY these exact labels as targets/values): login page: Username, Password, button 'Sign in'; "
                      "client list: field 'Search clients', button 'Search'; chart page heading text 'Progress Notes', button 'New Note'; "
                      "note form: fields 'Service Date', 'Start Time', 'End Time', select 'Note Type', textarea 'Note', buttons 'Save Draft' and 'Submit'; "
                      "after submit the page shows 'Submitted' and a button 'Sign Note'; sign page: file field 'Signature Image', checkbox 'I attest', "
                      "button 'Apply Signature'; afterwards the page shows 'Signed'. find_client opens the chart by itself (no click after it).")
        out = await llm_json("You turn plain-language EMR instructions into precise automation steps for entering behavioral health notes.",
                             f"{STEP_SCHEMA}\nAlways start with goto {{{{emr.login_url}}}} then login. Always include find_client before opening a chart, "
                             f"check_duplicate before creating a note, verify_field after entering text, a wait_text with mark entered after saving, "
                             f"a wait_text with mark signed after signing, and verify_saved last. Use only labels you were told or can see.{labels}\n"
                             f"Example of a complete skill:\n{json.dumps(DEMO_ENTRY_STEPS)}\nInstructions:\n{body.description}{screen}\n"
                             'Return {"steps": [...]}.')
        steps = []
        for st in out.get("steps", []):
            if not isinstance(st, dict) or st.get("action") not in ACTIONS:
                continue
            if st["action"] in ("goto", "wait_text", "verify_field") and not st.get("value"):
                st["value"] = st.get("target") or ("{{emr.login_url}}" if st["action"] == "goto" else "")
            if st["action"] == "click" and steps and steps[-1]["action"] == "find_client" and "new" not in (st.get("target") or "").lower():
                continue
            steps.append({k: v for k, v in st.items() if k in ("action", "target", "value", "note", "mark", "uncertain")})
        if not any(s.get("mark") for s in steps):
            for i, s in enumerate(steps[1:], 1):
                prev = steps[i - 1]
                if s["action"] == "wait_text" and prev["action"] == "click":
                    t = (prev.get("target") or "").lower()
                    if "sign" in t:
                        s.update(mark="signed", uncertain=True)
                    elif "submit" in t or "save" in t:
                        s.update(mark="entered", uncertain=True)
        return {"steps": steps}
    out = await llm_text("You write concise formatting instructions for an AI that drafts behavioral health documentation.",
                         f"Turn this description of an agency's {'monthly summary' if sk['kind'] == 'summary' else 'progress note'} format into clear instructions "
                         f"(sections, order, length, tone). Output only the instructions.\n\n{body.description}")
    return {"instructions": out}


@router.post("/skills/{sid}/test")
async def test_skill(sid: str, body: TestIn, m: dict = Depends(ADMIN)):
    sk = await own_skill(sid, m)
    if sk["kind"] != "entry":
        kind = "monthly summary" if sk["kind"] == "summary" else "progress note"
        out = await llm_text(f"You write behavioral health {kind}s. Never use placeholders. Follow this format:\n{sk['instructions']}",
                             "Fictional client Jordan Testcase, 35, PRP, goals: manage anxiety with coping skills; build a weekly budget. "
                             f"Write a sample {kind} for a session where writer and client practiced grounding and reviewed bills.")
        await db.skills.update_one({"id": sid}, {"$set": {"last_test_passed": True, "status": "tested" if sk["owner"] != "admin" else sk["status"]},
                                                 "$push": {"test_runs": {"passed": True, "at": now(), "version": sk["version"], "sample": out[:3000]}}})
        return {"sample": out}
    if sk["emr_key"] != DEMO_EMR_KEY:
        raise HTTPException(422, "Tests run against the notaBH Demo EMR. For your own EMR, activate the skill after checking it in the cloud browser.")
    if not sk["steps"]:
        raise HTTPException(422, "Teach the steps first")
    ids = []
    for _ in range(max(1, min(body.runs, 5))):
        jid = new_id()
        await db.jobs.insert_one({"id": jid, "user_id": m["user_id"], "agency_id": None, "note_id": None, "client_id": None, "kind": "test",
                                  "test": True, "skill_id": sid, "skill_version": sk["version"], "steps": sk["steps"], "status": "queued",
                                  "steps_log": [], "created_at": now()})
        ids.append(jid)
    await audit(m["user_id"], "skill.test", sid, {"runs": len(ids)})
    return {"job_ids": ids}


@router.get("/skills/{sid}/stress")
async def get_stress(sid: str, m: dict = Depends(ADMIN)):
    return await stress_state(await own_skill(sid, m))


@router.post("/skills/{sid}/stress")
async def run_stress(sid: str, m: dict = Depends(ADMIN)):
    sk = await own_skill(sid, m)
    if sk["kind"] != "entry" or sk["emr_key"] != DEMO_EMR_KEY:
        raise HTTPException(422, "Stress tests run against the notaBH Demo EMR for note entry skills")
    if not sk["steps"]:
        raise HTTPException(422, "Teach the steps first")
    if await db.jobs.find_one({"skill_id": sid, "scenario": {"$ne": None}, "status": {"$in": ["queued", "running", "paused", "needs_input"]}}):
        raise HTTPException(409, "Stress tests are already running")
    for key in SCENARIOS:
        await db.jobs.insert_one({"id": new_id(), "user_id": m["user_id"], "agency_id": None, "note_id": None, "client_id": None, "kind": "test",
                                  "test": True, "scenario": key, "skill_id": sid, "skill_version": sk["version"], "steps": sk["steps"],
                                  "status": "queued", "steps_log": [], "created_at": now()})
    await audit(m["user_id"], "skill.stress", sid, {"version": sk["version"]})
    return await stress_state(sk)


@router.post("/skills/agent-test")
async def agent_test(m: dict = Depends(require_role("admin"))):
    jid = new_id()
    await db.jobs.insert_one({"id": jid, "user_id": m["user_id"], "agency_id": None, "note_id": None, "client_id": None, "kind": "test",
                              "test": True, "mode": "agent", "skill_id": None, "steps": [], "status": "queued", "steps_log": [], "created_at": now()})
    await audit(m["user_id"], "agent.test", jid)
    return {"job_id": jid}


@router.post("/skills/{sid}/rollback")
async def rollback_skill(sid: str, body: RollbackIn, m: dict = Depends(require_role("admin"))):
    sk = await own_skill(sid, m)
    hist = pub_history(sk)
    old = next((h for h in hist if h["version"] == body.version), None)
    if not old:
        raise HTTPException(404, "That version was never published")
    if body.version == sk["published_snapshot"]["version"]:
        raise HTTPException(409, "That version is already live")
    v = sk["version"] + 1
    snap = {"version": v, "steps": old["steps"], "instructions": old["instructions"], "restored_from": old.get("restored_from") or old["version"], "at": now()}
    draft = {"version": sk["version"], "steps": sk["steps"], "instructions": sk["instructions"], "description": sk["description"], "at": now()}
    await db.skills.update_one({"id": sid}, {"$set": {"steps": old["steps"], "instructions": old["instructions"], "version": v, "status": "published",
                                                      "last_test_passed": True, "published_snapshot": snap, "published_at": now(),
                                                      "published_history": (hist + [snap])[-30:]}, "$push": {"versions": draft}})
    await audit(m["user_id"], "skill.rollback", sid, {"to": body.version, "new_version": v})
    return skill_public(await db.skills.find_one({"id": sid}))


@router.post("/skills/{sid}/activate")
async def activate_skill(sid: str, m: dict = Depends(ADMIN)):
    sk = await own_skill(sid, m)
    if sk["owner"] == "admin":
        raise HTTPException(409, "Admin skills are published, not activated")
    if sk["emr_key"] == DEMO_EMR_KEY and not sk.get("last_test_passed"):
        raise HTTPException(409, "Pass a test first")
    await db.skills.update_one({"id": sid}, {"$set": {"status": "tested" if sk.get("last_test_passed") else "active"}})
    return {"ok": True}


@router.delete("/skills/{sid}")
async def delete_skill(sid: str, m: dict = Depends(ADMIN)):
    sk = await own_skill(sid, m)
    if sk.get("published_snapshot") or sk.get("seed"):
        raise HTTPException(409, "Published skills can't be deleted")
    await db.skills.delete_one({"id": sid})
    from desktop import wipe_shots
    await wipe_shots(sk)
    await audit(m["user_id"], "skill.delete", sid)
    return {"ok": True}


@router.post("/skills/{sid}/publish")
async def publish_skill(sid: str, m: dict = Depends(require_role("admin"))):
    sk = await own_skill(sid, m)
    runs = sk.get("test_runs") or []
    real = sk["kind"] == "entry" and sk.get("emr_key") != DEMO_EMR_KEY
    if real and (sk.get("supervised_ok") or 0) < SUPERVISED_RUNS:
        raise HTTPException(409, f"This version needs {SUPERVISED_RUNS} clean supervised runs on the real EMR before publishing "
                                 f"({sk.get('supervised_ok') or 0} of {SUPERVISED_RUNS} done). Approve one of your own notes for this EMR to run it.")
    if not real and (not sk.get("last_test_passed") or not runs or not runs[-1].get("passed") or runs[-1].get("version") != sk["version"]):
        raise HTTPException(409, "Pass a test of this version before publishing")
    if sk["kind"] == "entry" and not real and any(x["status"] != "passed" for x in await stress_state(sk)):
        raise HTTPException(409, "Pass all four stress tests on this version before publishing")
    snap = {"version": sk["version"], "steps": sk["steps"], "instructions": sk["instructions"], "at": now()}
    hist = [h for h in pub_history(sk) if h["version"] != snap["version"]] + [snap]
    await db.skills.update_one({"id": sid}, {"$set": {"status": "published", "published_snapshot": snap, "published_at": now(),
                                                      "published_history": hist[-30:]}})
    await audit(m["user_id"], "skill.publish", sid, {"version": sk["version"]})
    return {"ok": True}
