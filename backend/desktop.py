import asyncio
import base64
import os
import hashlib
import json
import re
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import automation as A
from core import APP_NAME, DEMO_EMR_KEY, put_object, db, now, new_id, pro, require_role, get_object, audit, llm_json, llm_retry, emr_tips, logger, is_demo, decrypt
from browser import site_of, login_url_of, target_of

router = APIRouter(prefix="/api/desktop")
OPEN = ["queued", "running", "needs_input", "paused"]


class Downloads(BaseModel):
    win: str = ""
    mac: str = ""


@router.get("/downloads")
async def downloads():
    s = await db.settings.find_one({"key": "desktop_downloads"}, {"_id": 0}) or {}
    return {"win": s.get("win", ""), "mac": s.get("mac", "")}


@router.put("/downloads")
async def set_downloads(body: Downloads, m: dict = Depends(require_role("admin"))):
    for u in (body.win, body.mac):
        if u and not u.startswith("https://"):
            raise HTTPException(422, "Use an https address")
    await db.settings.update_one({"key": "desktop_downloads"}, {"$set": body.model_dump()}, upsert=True)
    await audit(m["user_id"], "desktop.downloads", "")
    return body


@router.post("/test")
async def test_job(m: dict = Depends(pro)):
    if await db.jobs.find_one({"user_id": m["user_id"], "desktop_only": True, "status": {"$in": OPEN}}):
        raise HTTPException(409, "A test note is already waiting")
    jid = new_id()
    await db.jobs.insert_one({"id": jid, "user_id": m["user_id"], "agency_id": None, "note_id": None, "client_id": None, "kind": "test", "test": True,
                              "desktop_only": True, "mode": "skill", "skill_id": None, "steps": A.DEMO_ENTRY_STEPS, "status": "queued", "steps_log": [],
                              "created_at": now()})
    return {"job_id": jid}


@router.post("/claim")
async def claim(m: dict = Depends(pro)):
    """notaBH Desktop asks for the next note to enter. The work then happens in the browser on the worker's own computer."""
    uid = m["user_id"]
    await db.users.update_one({"user_id": uid}, {"$set": {"desktop_seen": now()}})
    if m.get("queue_paused") or await db.jobs.find_one({"user_id": uid, "status": {"$in": A.LIVE}}):
        return {"job": None}
    u = {"desktop_seen": True}
    for j in await db.jobs.find({"user_id": uid, "status": "queued"}).sort([("first", -1), ("created_at", 1)]).to_list(50):
        if not A.for_desktop(j, u):
            continue
        job = await db.jobs.find_one_and_update({"id": j["id"], "status": "queued"},
                                                {"$set": {"status": "running", "runner": "desktop", "started_at": now(), "desktop_beat": now()}})
        if not job:
            continue
        await A.set_note_entry(job.get("note_id"), "running")
        if job.get("test"):
            await db.demo_emr_tenants.update_one({"username": f"skilltest-{uid[-8:].lower()}"},
                                                 {"$set": {"pw": hashlib.sha256(b"Skilltest#1").hexdigest(), "test": True, "chaos": {}},
                                                  "$setOnInsert": {"mfa": False}}, upsert=True)
        try:
            ctx, owner = await A.build_ctx(job)
            sig = A.BLANK_PNG
            if owner and owner.get("signature_path"):
                sig, _ = await run_in_threadpool(get_object, owner["signature_path"])
            elif not job.get("test"):
                raise A.StepError("needs_attention", "Save your signature first")
        except A.StepError as e:
            await A.job_log(job["id"], "error", e.msg)
            await db.jobs.update_one({"id": job["id"]}, {"$set": {"error": e.msg}})
            await A.finish_job(job, e.kind)
            continue
        steps = [{**st, "target": A.render(st.get("target", ""), ctx), "value": A.render(st.get("value", ""), ctx)} for st in job["steps"]]
        await audit(uid, "desktop.claim", job["id"])
        return {"job": {"id": job["id"], "mode": job.get("mode", "skill"), "steps": steps, "emr": ctx["emr"], "client": ctx["client"], "note": ctx["note"],
                        "supervised": bool(job.get("supervised")), "guided": bool(job.get("guide")), "signature": base64.b64encode(sig).decode()}}
    return {"job": None}


async def mark(job: dict, mk: str):
    await db.jobs.update_one({"id": job["id"]}, {"$set": {"result": mk}})
    await A.set_note_entry(job.get("note_id"), mk)
    if mk == "signed" and job.get("note_id"):
        await db.signing_log.insert_one({"id": new_id(), "user_id": job["user_id"], "note_id": job["note_id"], "version": job.get("note_version"),
                                         "event": "signed_in_emr", "job_id": job["id"], "detail": "Signed in EMR with saved signature", "at": now()})


class EventIn(BaseModel):
    level: str = "step"
    msg: str = ""
    step: int | None = None
    mark: str | None = None


async def mine(jid: str, m: dict) -> dict:
    job = await db.jobs.find_one({"id": jid, "user_id": m["user_id"], "runner": "desktop"})
    if not job:
        raise HTTPException(404, "Job not found")
    return job


@router.post("/jobs/{jid}/event")
async def event(jid: str, body: EventIn, m: dict = Depends(pro)):
    job = await mine(jid, m)
    if job["status"] not in A.LIVE:
        return {"cancel": True}
    upd = {"desktop_beat": now()}
    if body.step is not None:
        upd["current_step"] = body.step
    if body.mark in ("entered", "signed"):
        await mark(job, body.mark)
    await db.jobs.update_one({"id": jid}, {"$set": upd})
    if body.msg and body.level in ("step", "info", "ok", "heal", "wait", "error"):
        await A.job_log(jid, body.level, body.msg[:300], body.step)
    return {"cancel": bool(job.get("cancel"))}


class FinishIn(BaseModel):
    status: str
    error: str = ""


@router.post("/jobs/{jid}/finish")
async def finish(jid: str, body: FinishIn, m: dict = Depends(pro)):
    job = await mine(jid, m)
    if body.status not in ("verified", "needs_attention", "failed", "cancelled"):
        raise HTTPException(422, "Unknown result")
    if job["status"] not in A.LIVE:
        return {"status": job["status"]}
    if body.error:
        await db.jobs.update_one({"id": jid}, {"$set": {"error": body.error[:300]}})
    return {"status": await A.finish_job(job, body.status)}


@router.post("/jobs/{jid}/heal")
async def heal(jid: str, m: dict = Depends(pro)):
    """A taught step no longer matches the EMR screen: carry on by sight, following the same administrator skill, as long as no note text was typed yet."""
    job = await mine(jid, m)
    if job["status"] not in A.LIVE or job.get("healed") or job.get("mode") == "agent" or job.get("test") or not job.get("steps") or A.typed(job):
        return {"ok": False}
    guide = [{"action": s.get("action"), "target": s.get("target"), "value": s.get("value"), "why": s.get("note"), "mark": s.get("mark")} for s in job["steps"]]
    await db.jobs.update_one({"id": jid}, {"$set": {"mode": "agent", "guide": guide, "healed": True, "desktop_beat": now()}})
    await A.job_log(jid, "heal", "A taught step didn't match the EMR screen. Continuing by sight, following the same skill.")
    await db.skills.update_one({"id": job.get("skill_id")}, {"$inc": {"healed_runs": 1}, "$set": {"last_healed_at": now()}})
    return {"ok": True}


# ---------------- chat agent: the worker types a command, the agent works the EMR page in notaBH Desktop ----------------
DANGER = re.compile(r"delete|remove|discard|void|archive", re.I)
SIGNED = re.compile(r"(?<!not )(?<!be )(?<!un)\bsigned\b(?! (in|on|out|up)\b)", re.I)
WAITING = [None, "ready", "queued", "no_skill", "not_connected", "failed", "needs_attention"]
POPUPS = (
    "Popups, calendars and files:\n"
    "- Elements marked popup:true belong to a dialog, calendar, time picker, drop-down list or menu that is open on top of the page; deal with it first. "
    "Close a popup that is not needed with its close/OK/cancel control or the Escape key; never ignore it.\n"
    "- Dates and times: fill the field with the value; the result tells you what the field shows afterwards. A field with 'format' needs that format (the system converts for you). "
    "If the field did not take the value, click the field and pick from its calendar or time list: use the calendar's month/year controls, then click the day; choose hour, minute and AM/PM the same way. "
    "Always check the field's 'value' afterwards against the service date and times.\n"
    "- key: press one key (value: Enter, Tab, Escape, Backspace, Delete, Up, Down, Left, Right, PageUp, PageDown). wait: the page is still loading. scroll: value 400 down or -400 up.\n"
    "- switch_tab / close_tab: the EMR opened another window as a tab. 'index' is the tab number from 'Open tabs' for switch_tab; close_tab closes the tab you are on.\n"
    "- 'EMR messages' lists message boxes the EMR showed and how they were answered; take them into account (a validation message means a field must be corrected).\n"
    "- A 'choose a file' window is handled with upload_signature only (the saved signature). Downloads are saved to the Downloads folder by themselves; never wait for a save window.\n"
)
CHAT_SYS = (
    "You are the notaBH agent. You sit beside a browser on a behavioral health worker's own computer that shows their EMR website. "
    "The worker types a request. Each turn you see the current screen and choose exactly ONE next action.\n"
    "Actions:\n"
    "- answer: the worker asked a question or nothing needs doing. Put the reply in 'say'. Say where things are by their visible labels; never invent what is on screen. "
    "What is typed or chosen in a field is in that element's 'value', not in the screen text; read it from there.\n"
    "- click / fill / select / check: act on one element by its index.\n"
    "- goto: open an https address (value).\n"
    "- login: a sign-in form is showing, or the worker asks you to sign in. The system types the saved EMR login itself; never fill a password. "
    "Set 'agency' to the number of the agency whose saved login to use, from 'Worker's agencies'. If the worker named an agency use that one; "
    "otherwise the one whose EMR matches this page.\n"
    "- send_note: the worker wants an approved note entered/submitted in the EMR. Set 'note' to its number from 'Approved notes waiting'. "
    "The system then enters and signs that note itself. If the worker says all or next, choose the first.\n"
    "- done: the request is finished. Say briefly what was done.\n"
    "- stuck: you cannot continue safely (say why).\n"
    "Every click is checked: its result says whether the intended control was confirmed and whether the screen changed. If a result says FAILED, landed on something else, or that nothing changed, do not carry on as if it worked: look at the current screen, undo a wrong turn if needed, and reach the control another way. "
    "Rules: fill only short values the worker gave you (a name, a date, a search word). Never write note text yourself. "
    "Never delete, discard, void or edit records. Do not repeat an action that already succeeded. One action per turn. "
    + POPUPS +
    "Each waiting note already carries the client's date of birth and EMR/Chart ID from the worker's notaBH record. Never ask the worker for them and never refuse for lack of them: "
    "when asked to enter or submit a note, use send_note at once; the system itself compares the chart with the record before anything is typed.\n"
)
JOB_SYS = (
    "You are the notaBH agent. You enter ONE approved behavioral health note into the EMR website on the worker's own computer and sign it. "
    "Each turn you see the current screen and choose exactly ONE next action.\n"
    "Actions:\n"
    "- goto: open an https address (value).\n"
    "- login: a sign-in form is showing (the system types the saved login itself).\n"
    "- find_client: you are signed in and the client's chart is not open yet. The system searches and matches name, date of birth and "
    "EMR ID number itself. Use this first.\n"
    "- chart_open: the client's chart is already open on screen, or you opened it yourself after find_client failed. The system then compares the name, date of birth "
    "and EMR/Chart ID on screen with the client's record itself. If find_client fails, search with the EMR's own search (fill the last name), open the matching row, then use chart_open.\n"
    "- click / fill / select / check / upload_signature: act on one element by its index.\n"
    "- done: the screen shows this note saved AND signed.\n"
    "- stuck: you cannot continue safely (say why).\n"
    "Every click is checked: its result says whether the intended control was confirmed and whether the screen changed. If a result says FAILED, landed on something else, or that nothing changed, do not carry on as if it worked: look at the current screen, undo a wrong turn if needed, and reach the control another way. "
    "Rules: fill values only with these templates: {{note.service_date}} (YYYY-MM-DD), {{note.service_date_us}} (MM/DD/YYYY), "
    "{{note.start_time}}, {{note.end_time}} (HH:MM, 24h), {{note.start_time_12}}, {{note.end_time_12}} (like 2:30 PM), {{note.type_label}}, {{note.text}}. Never write note text yourself. "
    "Fill every required field before saving. Prefer submit/finalize over saving a draft. Close popups with their close button. "
    "To sign: open signing, upload_signature into the signature file field, check the attestation box, then apply the signature. "
    "Never delete, discard or edit other records. Do not repeat an action that already succeeded. "
    + POPUPS +
    "You have everything you need: the client's identifiers, the service date and times and the approved note. Never ask the worker for information and never stop for lack of it. "
    "Before creating a new note, look at the chart's list of notes: if a note for this service date and time is already there, do not enter it again. "
    "When something goes wrong (popup, wrong screen, wrong note type, timeout), correct it yourself and carry on within these rules.\n"
)
OUT = ('Return {"action": "...", "index": number or null, "value": "text or null", "note": number or null, "agency": number or null, '
       '"say": "short plain description of this step, or your reply", "learn": "one short sentence or null"}. '
       "Use 'learn' only when the worker teaches you how this EMR or their agency works; no client names or details in it.")


VISION_MODEL = ("openai", "gpt-5.6-terra")
VISION_SYS = (
    "{who} The EMR screen is a PICTURE (a remote desktop stream), so you work from the attached screenshot, which is {w}x{h} pixels. "
    "Each turn choose exactly ONE next action.\n"
    "Actions:\n"
    "- click_at: click one point. Give x and y as pixel coordinates in the screenshot (centre of the control), 'label' = the exact visible text of the control, "
    "'double': true for a double-click, and 'commits': true if the click saves, submits, signs, sends, finalizes or approves anything.\n"
    "- type: type 'value' with the keyboard into the field that has focus (click the field first, in an earlier turn).\n"
    "- type_username / type_password: type the saved EMR username or password into the field that has focus. Click the field first, in an earlier turn. "
    "The system types it; you never see it. {login}\n"
    "- key: press one key (value: Enter, Tab, Escape, Backspace, Delete, Up, Down, Left, Right, PageUp, PageDown, SelectAll).\n"
    "- switch_tab / close_tab: the EMR opened another window as a tab ('value' = tab number from 'Open tabs' for switch_tab).\n"
    "- scroll: scroll at x,y (value: 400 down, -400 up).\n"
    "- wait: the screen is still loading.\n"
    "- goto: open an https address (value).\n"
    "{extra}"
    "- stuck: you cannot continue safely (say why).\n"
    "Every click is checked: its result says whether the intended control was confirmed and whether the screen changed. If a result says FAILED, landed on something else, or that nothing changed, do not carry on as if it worked: look at the current screen, undo a wrong turn if needed, and reach the control another way. "
    "Rules: read the screenshot carefully and only click controls you can actually see. Never type a password yourself; use type_password. Never click anything that deletes, removes, "
    "discards, voids or archives. If the last click had no visible effect, do not repeat the same point; look again and adjust. "
    "Popups: when a message, dialog, calendar, time picker or list is open on top of the screen, deal with it first (answer it, pick from it, or close it with its button or Escape). "
    "Dates and times: click the field, press SelectAll, type the value in the format the field shows, press Tab, then read the field back in the next screenshot; "
    "if it did not take, open its calendar or list and click the month, day, hour, minute and AM/PM. Never leave a date or time unchecked. {rules}\n"
    'Return {{"action": "...", "x": number or null, "y": number or null, "label": "visible text or null", "double": false, "commits": false, '
    '"value": "text or null", "note": number or null, "agency": number or null, "say": "short plain description of this step, or your reply"}}.'
)
VISION_CHAT = ("- answer: the worker asked a question or nothing needs doing. Put the reply in 'say'.\n"
               "- send_note: the worker wants an approved note entered in the EMR. Set 'note' to its number from 'Approved notes waiting'.\n"
               "- done: the request is finished. Say briefly what was done.\n")
VISION_JOB = "- done: the screen shows this note saved AND signed.\n"
VISION_JOB_RULES = ("Open the chart of exactly this client; the identifiers to compare with are in the goal, and the system checks them again itself before the note is typed. "
                    "You have everything you need; never ask the worker for information. If a note for this service date and time is already in the chart, do not enter it again. "
                    "When something goes wrong, correct it yourself and carry on. "
                    "Type values only with these templates: {{note.service_date}}, {{note.service_date_us}}, {{note.start_time}}, {{note.end_time}} (24h), {{note.start_time_12}}, {{note.end_time_12}} (like 2:30 PM), {{note.type_label}}, "
                    "{{note.text}}. Never write note text yourself.")


async def vision_json(system: str, prompt: str, shot: str) -> dict:
    from emergentintegrations.llm.chat import LlmChat, UserMessage, ImageContent
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise HTTPException(503, "This EMR screen is a picture and needs the vision agent. The OpenAI key isn't set up yet.")
    def ask():
        chat = LlmChat(api_key=key, session_id=new_id(), system_message=system + "\nRespond with valid JSON only, no prose, no code fences.").with_model(*VISION_MODEL)
        return chat.send_message(UserMessage(text=prompt, file_contents=[ImageContent(image_base64=shot)]))
    for attempt in (1, 2, 3):
        raw = await llm_retry(ask, 2)
        mt = re.search(r"\{.*\}", raw, re.S)
        try:
            out = json.loads(mt.group(0) if mt else raw)
            if isinstance(out, dict):
                return out
        except ValueError:
            pass
        logger.warning("vision returned no usable JSON, try %s", attempt)
    raise ValueError("vision returned no usable JSON")


def zoom(shot: str, size: list[int], x: float, y: float, w: int, h: int, k: int, box=None):
    """Cut the part of the screenshot around a point and enlarge it. Returns (jpeg base64, left, top) in screen pixels."""
    import io
    from PIL import Image, ImageDraw
    img = Image.open(io.BytesIO(base64.b64decode(shot))).convert("RGB")
    sx, sy = img.width / size[0], img.height / size[1]
    w, h = min(w, size[0]), min(h, size[1])
    left, top = max(0, min(size[0] - w, x - w / 2)), max(0, min(size[1] - h, y - h / 2))
    part = img.crop((round(left * sx), round(top * sy), round((left + w) * sx), round((top + h) * sy))).resize((w * k, h * k), Image.LANCZOS)
    if box:
        d = ImageDraw.Draw(part)
        d.rectangle([(box[0] - left) * k - 4, (box[1] - top) * k - 4, (box[2] - left) * k + 4, (box[3] - top) * k + 4], outline=(255, 0, 0), width=3)
    out = io.BytesIO()
    part.save(out, "JPEG", quality=92)
    return base64.b64encode(out.getvalue()).decode(), left, top


def shot_size(shot: str):
    import io
    from PIL import Image
    return Image.open(io.BytesIO(base64.b64decode(shot))).size


def same_label(want: str, got: str) -> bool:
    from difflib import SequenceMatcher
    a, b = re.sub(r"[^a-z0-9]+", " ", want.lower()).strip(), re.sub(r"[^a-z0-9]+", " ", got.lower()).strip()
    if len(a) < 3 or not b:
        return True  # an icon or unlabelled control: nothing to compare
    return a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.75


async def aim(shot: str, size: list[int], x: float, y: float, label: str, purpose: str) -> dict:
    """Two close looks before a click on a picture screen: find the control in a zoomed view, then read back what is at the final point."""
    W, H, K = 560, 400, 2
    try:
        pic, left, top = await run_in_threadpool(zoom, shot, size, x, y, W, H, K)
        w, h = min(W, size[0]) * K, min(H, size[1]) * K
        found = await vision_json(
            "You locate one control in an enlarged part of an EMR screen. Be exact: neighbouring rows and buttons often look alike.",
            f"This picture is {w}x{h} pixels. Find this control: \"{label}\"" + (f" (wanted for: {purpose[:160]})" if purpose else "") + ". "
            'Return {"found": true or false, "text": "the exact visible text of that control", "box": [left, top, right, bottom], '
            '"others": ["visible text of up to 12 other controls in the picture"]}. The box is in pixels of this picture and tightly surrounds the control. '
            "found is true only if that exact control is visible here. Never return a neighbouring control with different text.", pic)
        others = ", ".join(str(o)[:40] for o in (found.get("others") or [])[:12]) or "none readable"
        box = found.get("box") or []
        if not found.get("found") or len(box) != 4 or not all(isinstance(v, (int, float)) for v in box) or not (0 <= box[0] < box[2] <= w and 0 <= box[1] < box[3] <= h):
            return {"ok": False, "why": f"\"{label}\" is not at {round(x)},{round(y)}. Controls near that point: {others}. Look at the screenshot again and give the right point"}
        real = [left + box[0] / K, top + box[1] / K, left + box[2] / K, top + box[3] / K]
        cx, cy = (real[0] + real[2]) / 2, (real[1] + real[3]) / 2
        # Read back what the click will land on, from a tighter view with the target outlined.
        pic2, _, _ = await run_in_threadpool(zoom, shot, size, cx, cy, 300, 200, 3, real)
        seen = await vision_json("You read controls on an enlarged part of an EMR screen.",
                                 'One control is outlined with a red rectangle. Return {"text": "the exact visible text inside the red rectangle, or a short description if it has no text"}.', pic2)
        text = str(seen.get("text") or "").strip()
        if not same_label(label, text):
            return {"ok": False, "why": f"that point is on \"{text[:50]}\", not \"{label}\". Controls near it: {others}. Look again and give the right point"}
        return {"ok": True, "x": round(cx), "y": round(cy), "text": text or str(found.get("text") or "")}
    except HTTPException:
        raise
    except Exception:
        logger.exception("aim failed")
        return {"ok": False, "why": "could not confirm what is at that point; look at the screenshot again"}


def dob_forms(dob: str) -> list[str]:
    from datetime import date
    d = date.fromisoformat(dob)
    mon = d.strftime("%B").lower()
    return [dob, f"{d.month:02d}/{d.day:02d}/{d.year}", f"{d.month}/{d.day}/{d.year}", f"{d.month:02d}-{d.day:02d}-{d.year}", f"{d.month:02d}/{d.day:02d}/{d.year % 100:02d}",
            f"{mon} {d.day}, {d.year}", f"{mon[:3]} {d.day}, {d.year}", f"{mon} {d.day:02d}, {d.year}", f"{mon[:3]} {d.day:02d}, {d.year}"]


def identity(text: str, c: dict) -> list[str]:
    """Which of the client's identifiers (from the notaBH record) are NOT on the screen. Empty list = name, date of birth and EMR ID all match."""
    t = " ".join(str(text or "").lower().split())
    missing = []
    if not all(str(c.get(k) or "").lower() in t for k in ("first_name", "last_name")):
        missing.append("name")
    try:
        if not any(f in t for f in dob_forms(c["dob"])):
            missing.append(f"date of birth {A.us(c['dob'])}")
    except Exception:
        missing.append("date of birth")
    eid = str(c.get("emr_id") or "").strip().lower()
    if not eid or not any(tok.lstrip("0") == eid.lstrip("0") for tok in re.findall(r"[\w-]+", t)):
        missing.append(f"EMR/Chart ID {eid or '(not saved in notaBH)'}")
    return missing


def who_is(c: dict) -> str:
    return (f"Client identifiers from the worker's notaBH record (complete; never ask the worker for them): name {c['first_name']} {c['last_name']}, "
            f"date of birth {A.us(c['dob'])} ({c['dob']}), EMR/Chart ID {c.get('emr_id') or 'not saved'}.\n")


class Screen(BaseModel):
    title: str = ""
    url: str = ""
    text: str = ""
    els: list[dict] = []
    shot: str = ""
    size: list[int] = []
    popup: str = ""
    dialogs: list[str] = []
    tabs: list[dict] = []
    chooser: bool = False
    downloads: list[str] = []


class AgentIn(BaseModel):
    session_id: str
    message: str = ""
    job_id: str | None = None
    screen: Screen
    history: list[str] = []
    flags: dict = {}


def site(url: str) -> str:
    return "nota-demo" if is_demo(url) else site_of(urlparse(url).hostname or "")


def saved_login(a: dict) -> dict:
    return {"username": a.get("emr_username", ""), "password": decrypt(a["emr_password_enc"]) if a.get("emr_password_enc") else ""}


def pick_agency(ags: list[dict], n, here: str):
    """Which agency's saved EMR login to use: the one the worker named, else the one for this page, else the only one saved."""
    have = [a for a in ags if a.get("emr_password_enc") and a.get("emr_username")]
    ag = None
    if isinstance(n, int) and 1 <= n <= len(ags):
        ag = ags[n - 1]
        if ag not in have:
            return None, f"There is no saved EMR login for {ag.get('name')}. Save it under Settings, Agencies, then ask me again."
    ag = ag or next((a for a in have if here and site(login_url_of(a)) == here), None) or (have[0] if len(have) == 1 else None)
    if not ag:
        return None, ("Which agency's login should I use? Tell me the agency name." if have
                      else "No EMR login is saved yet. Save it under Settings, Agencies, then ask me again.")
    return ag, ""


async def waiting_notes(uid: str) -> list[dict]:
    notes = await db.notes.find({"user_id": uid, "status": "approved", "entry_status": {"$in": WAITING}}).sort("approved_at", -1).to_list(15)
    out = []
    for n in notes:
        c = await db.clients.find_one({"id": n["client_id"]}) or {}
        out.append({"id": n["id"], "who": f"{c.get('first_name', '')} {c.get('last_name', '')}".strip(), "date": n.get("service_date"), "start": n.get("start"),
                    "kind": "monthly summary" if n.get("kind") == "summary" else "progress note", "status": n.get("entry_status") or "ready",
                    "dob": c.get("dob") or "", "emr_id": c.get("emr_id") or ""})
    return out


@router.post("/agent")
async def agent_turn(body: AgentIn, m: dict = Depends(pro)):
    uid, sc = m["user_id"], body.screen
    q = body.message.strip()[:2000]
    job = ctx = None
    if body.job_id:
        job = await mine(body.job_id, m)
        if job["status"] not in A.LIVE or job.get("cancel"):
            return {"done": True, "status": "cancelled", "say": "Stopped."}
        ctx, _ = await A.build_ctx(job)
        await db.jobs.update_one({"id": job["id"]}, {"$set": {"desktop_beat": now()}})

    async def save(role, text):
        await db.assistant_msgs.insert_one({"id": new_id(), "user_id": uid, "session_id": body.session_id, "role": role, "text": text, "at": now()})

    hist = await db.assistant_msgs.find({"user_id": uid, "session_id": body.session_id}, {"_id": 0}).sort("at", 1).to_list(200)
    if q:
        await save("worker", q)
    text, flags, signed, notes = A.norm(sc.text), body.flags, False, []
    here = site(sc.url) if sc.url.startswith("http") else ""
    tips = "What the administrator has taught you about this EMR:\n" + ("\n".join(f"- {t}" for t in await emr_tips(here)) or "nothing yet") + "\n"
    acts = "Your actions so far for this request:\n" + ("\n".join(body.history[-10:]) or "none") + "\n"
    if job:
        c, n = ctx["client"], ctx["note"]
        note = A.norm(n["text"])
        text = text.replace(note, "[approved note text]")
        if flags.get("filled") and note[:120] in A.norm(sc.text):
            if job.get("result") not in ("entered", "signed"):
                await mark(job, "entered")
            if SIGNED.search(text):
                signed = True
                if job.get("result") != "signed":
                    await mark(job, "signed")
        saved = job.get("result") in ("entered", "signed") or signed
        prompt = (f"Goal: enter the approved {n['type_label']} for client {c['first_name']} {c['last_name']}, service date {n['service_date']} "
                  f"{n.get('start_time', '')}-{n.get('end_time', '')}, save it, sign it with the saved signature, and finish when it shows as signed.\n"
                  f"{who_is(c)}The EMR sign-in address is {ctx['emr']['login_url']}\n{tips}"
                  + (("Taught steps for this EMR. Follow them in order; each says what to click, where it is on screen and why:\n"
                      + "\n".join(guide_line(i, g) for i, g in enumerate(job["guide"], 1)) + "\n") if job.get("guide") else "") +
                  f"Progress: chart_open={bool(flags.get('client_ok'))}, note_text_entered={bool(flags.get('filled'))}, saved={saved}, signed={signed}\n{acts}")
        system = JOB_SYS
    else:
        notes = await waiting_notes(uid)
        talk = "\n".join(f"{h['role']}: {h['text'][:600]}" for h in hist[-8:]) or "none"
        waiting = "\n".join(f"{i + 1}. {x['who']}, {x['kind']}, {x['date']} {x['start'] or ''}, client DOB {x['dob']}, chart ID {x['emr_id'] or 'not saved'} ({x['status']})" for i, x in enumerate(notes)) or "none"
        ags = await db.agencies.find({"user_id": uid}).to_list(20)
        emrs = "\n".join(f"{i + 1}. {a.get('name')} ({a.get('emr_name') or 'EMR'}): {login_url_of(a) or 'no address'}, saved login: {'yes' if a.get('emr_password_enc') else 'no'}"
                         for i, a in enumerate(ags)) or "none"
        prompt = (f"{tips}Worker's agencies:\n{emrs}\nApproved notes waiting to be entered in the EMR:\n{waiting}\n"
                  f"Conversation so far:\n{talk}\n" + (f"Worker's request: {q}\n" if q else "Continue the worker's last request.\n") + acts)
        system = CHAT_SYS
    extra = ""
    if len(sc.tabs) > 1:
        extra += "Open tabs: " + "; ".join(f"{i + 1}. {str(t.get('title'))[:50]}{' (you are here)' if t.get('active') else ''}" for i, t in enumerate(sc.tabs[:5])) + "\n"
    if sc.dialogs:
        extra += "EMR messages since your last action: " + " ; ".join(d[:300] for d in sc.dialogs[:6]) + "\n"
    if sc.popup:
        extra += f"A popup is open on top of the page. It says: {sc.popup[:700]}\n"
    if sc.chooser:
        extra += "A 'choose a file' window is waiting: use upload_signature (index null) to attach the saved signature.\n"
    if sc.downloads:
        extra += "Downloads: " + "; ".join(d[:120] for d in sc.downloads[:5]) + "\n"
    prompt += extra
    prompt += (f"Screen title: {sc.title[:120]}\nScreen address: {sc.url[:120] or 'no page open'}\nScreen text: {text[:12000]}\n"
               f"Elements: {json.dumps(sc.els[:160])[:16000]}")
    vision = bool(sc.shot) and len(sc.size) == 2
    try:
        if vision:
            if len(sc.shot) > 4_000_000:
                raise HTTPException(413, "The screen picture is too large")
            who = (system.split(". Each turn")[0] + ".")
            iw, ih = await run_in_threadpool(shot_size, sc.shot)
            vsys = VISION_SYS.format(who=who, w=iw, h=ih, extra=VISION_JOB if job else VISION_CHAT,
                                     login="" if job else "Set 'agency' to the number of the agency whose saved login to use, from 'Worker's agencies'.",
                                     rules=VISION_JOB_RULES if job else "Type only short values the worker gave you; never write note text yourself.")
            out = await vision_json(vsys, prompt.split("Screen title:")[0] + f"Screen address: {sc.url[:120]}\nThe screenshot is attached.", sc.shot)
        else:
            out = await llm_json(system + OUT, prompt)
        a, idx, raw, say = out.get("action"), out.get("index"), str(out.get("value") or ""), str(out.get("say") or "").strip()[:600]
    except HTTPException:
        raise
    except Exception:
        logger.exception("desktop agent failed")
        raise HTTPException(502, "The agent couldn't read the screen just now. Try again.")
    learned = None
    if not job and m["role"] == "admin" and isinstance(out.get("learn"), str) and out["learn"].strip() and here:
        learned = {"id": new_id(), "user_id": uid, "site": here, "text": out["learn"].strip()[:300], "at": now()}
        await db.emr_knowledge.insert_one(dict(learned))
        learned = learned["text"]

    def no(why):
        return {"feedback": f"{a} {idx if idx is not None else ''} -> refused: {why}", "learned": learned}

    async def end(reply, status):
        await save("assistant", reply)
        return {"done": True, "say": reply, "status": status, "learned": learned}

    def go(act):
        return {"action": act, "say": say or act["action"], "learned": learned}

    if a in ("answer", "done", "stuck"):
        if not job:
            return await end(say or "Done.", "done")
        if a == "done" and vision:
            return go({"action": "confirm_done", "ask": "Does your EMR show this note saved and signed?"})
        if a == "done":
            return await end(say or "Entered and signed in the EMR.", "verified") if signed else no("the screen does not show the note as signed yet")
        if a == "stuck" and sum(1 for h in body.history if "you reported being stuck" in h) < 2:
            # Do not give up at the first obstacle: look again and get back on track.
            return {"feedback": f"RECOVER: you reported being stuck ({say[:160]}). Do not stop yet. Close any popup or message, wait if the page is loading, scroll to look for "
                                "the control, go back one screen, or open the EMR sign-in address again and continue from there. Never enter the note text a second time "
                                "if it is already in the form. Report stuck again only if none of that works.", "learned": learned}
        return await end(say or "I couldn't continue safely. Check the EMR before trying again.", "needs_attention")
    if a == "send_note":
        try:
            n = notes[int(out.get("note")) - 1]
        except Exception:
            return no("choose a number from 'Approved notes waiting'")
        if not await db.jobs.find_one({"note_id": n["id"], "status": {"$in": OPEN}}):
            full = await db.notes.find_one({"id": n["id"]})
            st = await A.enqueue_note(full, await db.agencies.find_one({"id": full["agency_id"]}), m)
            await A.set_note_entry(n["id"], st)
            if st != "queued":
                return await end(f"{n['who']}'s note is waiting: " + ("submission for this EMR is not set up yet. Your administrator has been told." if st == "no_skill"
                                 else "that agency's EMR login isn't saved yet. Add it under Settings, Agencies."), "done")
        await db.jobs.update_one({"note_id": n["id"], "status": "queued"}, {"$set": {"first": True}})
        return {**await end(say or f"Starting {n['who']}'s note now.", "done"), "start": True}
    if a == "goto":
        return go({"action": "goto", "value": raw}) if raw.startswith("https://") else no("only https addresses")
    if a == "switch_tab":
        try:
            t = int(idx if idx is not None else raw)
        except (TypeError, ValueError):
            return no("give the tab number in 'index'")
        return go({"action": "switch_tab", "index": t - 1}) if 1 <= t <= len(sc.tabs) else no("there is no tab with that number")
    if a == "close_tab":
        return go({"action": "close_tab"}) if len(sc.tabs) > 1 else no("this is the only tab")
    if vision:
        label = str(out.get("label") or "")[:60]
        if a == "click_at":
            try:
                x, y = float(out.get("x")), float(out.get("y"))
            except (TypeError, ValueError):
                return no("give x and y")
            if not (0 <= x <= iw and 0 <= y <= ih):
                return no("coordinates are outside the screenshot")
            x, y = x * sc.size[0] / iw, y * sc.size[1] / ih  # picture pixels -> page coordinates
            if DANGER.search(label):
                return no("that control could remove or discard a record")
            # Look closely before clicking: zoom in on the chosen spot, find the control there, then read back what the click will land on.
            hit = await aim(sc.shot, sc.size, x, y, label, say)
            if not hit["ok"]:
                return no(hit["why"])
            if DANGER.search(hit["text"]):
                return no("that control could remove or discard a record")
            return go({"action": "click_at", "x": hit["x"], "y": hit["y"], "name": (hit["text"] or label)[:60], "double": bool(out.get("double")),
                       "commits": bool(out.get("commits"))})
        if a == "type":
            if "{{" in raw and not job:
                return no("no note is being entered; use send_note")
            if "{{" not in raw and len(raw) > 60:
                return no("never write note text yourself")
            act = {"action": "type", "value": A.render(raw, ctx) if job else raw, "raw": raw, "exact": "note.text" in raw}
            if act["exact"]:
                c = ctx["client"]
                # The system reads the open chart's header itself and compares it with the client's record before the note is typed.
                try:
                    seen = await vision_json("You read the patient header of the chart that is open on an EMR screen. Report only what is visibly printed.",
                                             'Return {"name": "patient name or null", "dob": "date of birth exactly as shown or null", "ids": ["every chart / client / patient ID number shown for this patient"]}.', sc.shot)
                    missing = identity(f"{seen.get('name') or ''} | {seen.get('dob') or ''} | {' '.join(str(i) for i in seen.get('ids') or [])}", c)
                except HTTPException:
                    raise
                except Exception:
                    logger.exception("chart header read failed")
                    missing = ["a readable chart header"]
                if missing:
                    return no("the chart on screen does not show this client's " + ", ".join(missing) + ". Nothing was typed. Open the right client's chart (search by last name) and try again")
                await db.jobs.update_one({"id": job["id"]}, {"$set": {"typed": True}})
                if job.get("supervised"):
                    act["ask"] = (f"The chart matches {c['first_name']} {c['last_name']}, date of birth {A.us(c['dob'])}, ID {c.get('emr_id')}. Type the approved note into it?")
            return go(act)
        if a in ("type_username", "type_password"):
            if job:
                emr, name = (ctx["emr"] if site(ctx["emr"]["login_url"]) == here else {}), "this agency"
            else:
                ag, why = pick_agency(ags, out.get("agency"), here)
                if not ag:
                    return await end(why, "done")
                emr, name = saved_login(ag), ag.get("name")
                await audit(uid, "emr_login.use", ag["id"])
            val = emr.get("username" if a == "type_username" else "password")
            if not val:
                return await end("There is no saved EMR login for this page. Sign in yourself, or save the login under Settings, Agencies.", "done" if not job else "needs_attention")
            act = {"action": "type", "kind": a, "value": val, "secret": True, "name": "saved username" if a == "type_username" else "saved password"}
            if a == "type_password" and not job and site(login_url_of(ag)) != here:
                act["ask"] = f"Type your saved {name} password into this page ({urlparse(sc.url).hostname or 'this page'})? It is not the address saved for that agency."
            return go(act)
        if a in ("key", "scroll", "wait"):
            px, py = out.get("x"), out.get("y")
            ok = isinstance(px, (int, float)) and isinstance(py, (int, float))
            return go({"action": a, "value": raw, "x": px * sc.size[0] / iw if ok else None, "y": py * sc.size[1] / ih if ok else None})
        return no("on a picture screen use click_at, type, key, scroll, wait, goto, switch_tab or close_tab")
    if a in ("key", "wait", "scroll"):
        return go({"action": a, "value": raw})
    if a == "upload_signature" and sc.chooser and job:
        owner = await db.users.find_one({"user_id": uid}) or {}
        sig = A.BLANK_PNG
        if owner.get("signature_path"):
            sig, _ = await run_in_threadpool(get_object, owner["signature_path"])
        return go({"action": "upload_signature", "name": "signature file", "signature": base64.b64encode(sig).decode()})
    if a == "login":
        if job:
            return go({"action": "login", "emr": ctx["emr"] if site(ctx["emr"]["login_url"]) == here else {}})
        ag, why = pick_agency(ags, out.get("agency"), here)
        if not ag:
            return await end(why, "done")
        act = {"action": "login", "emr": saved_login(ag)}
        if site(login_url_of(ag)) != here:
            act["ask"] = f"Type your saved {ag.get('name')} login into this page ({urlparse(sc.url).hostname or 'this page'})? It is not the address saved for that agency."
        await audit(uid, "emr_login.use", ag["id"])
        return go(act)
    if a == "chart_open":
        if not job:
            return no("only while a note is being entered; use send_note")
        missing = identity(sc.text, ctx["client"])
        if missing:
            return no("the screen does not show this client's " + ", ".join(missing) + ". Open the right chart first (find_client, or search by last name and open the matching row)")
        return {"feedback": "chart_open -> identity confirmed: name, date of birth and EMR/Chart ID on screen match the client's record. Continue with the note.",
                "flags": ["client_ok"], "learned": learned}
    if a == "find_client":
        return go({"action": "find_client", "client": ctx["client"], "note": ctx["note"]}) if job else no("only while a note is being entered; use send_note")
    if a not in ("click", "fill", "select", "check", "upload_signature") or not isinstance(idx, int) or not 0 <= idx < min(len(sc.els), 160):
        return no("unknown action or index")
    e = sc.els[idx]
    name = str(e.get("label") or e.get("text") or e.get("placeholder") or e.get("name") or "")[:60]
    act = {"action": a, "index": idx, "name": name}
    if job and not flags.get("client_ok"):
        if a != "click" and not (a == "fill" and "{{" not in raw and len(raw) <= 60 and e.get("type") != "password"):
            return no("the client's chart is not confirmed yet: use find_client, or search by last name, open the matching row and use chart_open")
        if a == "click" and re.search(r"save|finali[sz]e|approve|\bsign\b(?! ?(in|on|out|up))", name, re.I):
            return no("nothing may be saved or signed before the client's chart is confirmed with find_client or chart_open")
    if a == "click" and DANGER.search(name):
        return no("that control could remove or discard a record")
    if a in ("fill", "select"):
        if e.get("type") == "password":
            return no("use login; the system types the password itself")
        if "{{" in raw and not job:
            return no("no note is being entered; use send_note")
        if "{{" not in raw and len(raw) > 60:
            return no("never write note text yourself")
        act["value"] = A.render(raw, ctx) if job else raw
        act["raw"] = raw
        act["exact"] = "note.text" in raw
        if job and act["exact"]:
            await db.jobs.update_one({"id": job["id"]}, {"$set": {"typed": True}})
    if a == "upload_signature":
        if not job:
            return no("only while a note is being entered")
        owner = await db.users.find_one({"user_id": uid}) or {}
        sig = A.BLANK_PNG
        if owner.get("signature_path"):
            sig, _ = await run_in_threadpool(get_object, owner["signature_path"])
        act["signature"] = base64.b64encode(sig).decode()
    return go(act)


# ---------------- teaching: "Watch me" recordings and successful chat runs become draft skills ----------------
def guide_line(i: int, g: dict) -> str:
    w = g.get("where") or {}
    place = f" ({w.get('at', '')}{', page ' + w['page'][:40] if w.get('page') else ''})" if w else ""
    return (f"{i}. {g.get('action')} {g.get('target') or ''}{place}" + (f" value {g['value']}" if g.get("value") else "")
            + (f" because {g['why']}" if g.get("why") else "") + (f" [{g['mark']}]" if g.get("mark") else ""))


def spot(e: dict) -> dict:
    px, py = e.get("px"), e.get("py")
    if not isinstance(px, (int, float)) or not isinstance(py, (int, float)):
        return {"page": str(e.get("page") or "")[:80]}
    at = f"{'top' if py < 33 else 'middle' if py < 67 else 'bottom'} {'left' if px < 33 else 'centre' if px < 67 else 'right'}"
    return {"page": str(e.get("page") or "")[:80], "x": round(px), "y": round(py), "at": at}


def pic(e: dict) -> dict:
    return {k: e.get(k) for k in ("shot", "cx", "cy", "cw", "ch")} if isinstance(e.get("shot"), str) and len(e["shot"]) < 400_000 else {}


def steps_of(events: list[dict]) -> list[dict]:
    steps = [{"action": "goto", "value": "{{emr.login_url}}", "note": "Open the EMR"}]
    for e in events[:200]:
        d, last, k = e.get("d") or {}, steps[-1], e.get("k")
        tgt = target_of(d) if d.get("tag") else ""
        base = {"where": spot(e), "t": e.get("t")}
        if k == "see":
            steps.append({"action": "see_click", "target": "", **pic(e), **base})
        elif k in ("type", "key"):
            steps.append({"action": f"see_{k}", "value": str(e.get("v") or "")[:3000], "t": e.get("t")})
        elif k == "click":
            if d.get("tag") == "select" or (d.get("tag") in ("input", "textarea") and d.get("type") not in ("checkbox", "submit", "button")):
                continue
            if last["action"] == "login" and d.get("type") in ("submit", "button") or not tgt:
                continue
            act = "check" if d.get("type") == "checkbox" else "click"
            steps.append({"action": act, "target": tgt, **pic(e), **base})
        elif k == "input":
            if d.get("type") == "password":
                if last["action"] == "fill":
                    steps.pop()
                if steps[-1]["action"] != "login":
                    steps.append({"action": "login", "note": "Log in with the saved EMR login", "t": e.get("t")})
            elif d.get("type") == "file":
                steps.append({"action": "upload_signature", "target": tgt, **base})
            elif d.get("type") in ("checkbox", "radio") or not tgt:
                continue
            elif d.get("tag") == "select":
                steps.append({"action": "select", "target": tgt, "value": e.get("v", ""), **base})
            elif last["action"] == "fill" and last.get("target") == tgt:
                last["value"] = e.get("v", "")
            else:
                steps.append({"action": "fill", "target": tgt, "value": e.get("v", ""), **base})
    return steps


def steps_of_run(trail: list[dict]) -> list[dict]:
    steps = []
    for a in trail[:120]:
        act, say = a.get("action"), str(a.get("say") or "")[:140]
        size = a.get("size") or [0, 0]
        e = {"page": a.get("page"), "px": 100 * a["x"] / size[0], "py": 100 * a["y"] / size[1]} if a.get("x") is not None and size[0] and size[1] else {"page": a.get("page")}
        base = {"note": say, "why": say, "where": spot(e)}
        if act == "goto" and (not steps or str(a.get("value") or "").startswith("https://")):
            steps.append({"action": "goto", "value": "{{emr.login_url}}" if not steps else str(a.get("value") or ""), "note": say or "Open the EMR"})
        elif act == "login":
            if not steps or steps[-1]["action"] != "login":
                steps.append({"action": "login", "note": "Log in with the saved EMR login"})
        elif act == "find_client":
            steps += [{"action": "find_client", "note": "Match name, date of birth and EMR ID number"}, {"action": "check_duplicate", "note": "Make sure this note isn't already there"}]
        elif act in ("click", "fill", "select", "check", "upload_signature"):
            steps.append({"action": act, "target": str(a.get("name") or "")[:60], "value": str(a.get("raw") or a.get("value") or "")[:3000], **base})
        elif act == "click_at":
            steps.append({"action": "see_click", "target": str(a.get("name") or "")[:60], **base})
        elif act in ("type", "key"):
            steps.append({"action": f"see_{act}", "value": str(a.get("raw") or a.get("value") or "")[:3000], **base})
    if steps and steps[0]["action"] != "goto":
        steps.insert(0, {"action": "goto", "value": "{{emr.login_url}}", "note": "Open the EMR"})
    return steps


TEACH_SYS = (
    "You turn a recording of a behavioral health worker entering a note in their EMR into a reusable skill. You get the recorded steps in order "
    "(what was clicked or entered, on which page and where on screen) mixed with things the worker said to explain what they were doing.\n"
    "For every step return:\n"
    "- note: a short plain description of the step (max 8 words).\n"
    "- why: one short sentence on why this step is needed. Use the worker's own explanation when they gave one; otherwise work it out.\n"
    "- value: the worker typed EXAMPLE values. Replace them with the template that stands for the same thing so the real note's values are used later: "
    "{{client.first_name}}, {{client.last_name}}, {{note.service_date}} (YYYY-MM-DD), {{note.service_date_us}} (MM/DD/YYYY), {{note.start_time}}, "
    "{{note.end_time}} (HH:MM), {{note.type_label}}, {{note.text}} (the note narrative). The kind of note chosen from a list (progress note, monthly summary) is {{note.type_label}}. "
    "Keep a value that is already a template. Keep other short fixed choices (a location code, a program). If a value looks like a password or a sign-in code, return an empty string.\n"
    "- role: \"open_client\" for the one step that picks a specific client from a list or search result, otherwise null.\n"
    "- mark: \"entered\" for the one step that saves or submits the note, \"signed\" for the one step that applies the signature, otherwise null.\n"
    "- drop: true for an accidental or repeated step that should be left out.\n"
    "Never put a client's name or other client details in note, why or name.\n"
    'Return {"name": "short skill name with the EMR name", "steps": [{"i": number, "note": "...", "why": "...", "value": "...", "role": null, "mark": null, "drop": false}]}.'
)


class BuildIn(BaseModel):
    source: str = "watch"
    events: list[dict] = []
    steps: list[dict] = []
    explain: list[dict] = []
    url: str = ""


async def emr_key_for(m: dict, url: str) -> str:
    from routes_account import emr_key_of
    if is_demo(url):
        return DEMO_EMR_KEY
    here = site(url) if url.startswith("http") else ""
    ag = next((a for a in await db.agencies.find({"user_id": m["user_id"]}).to_list(20) if here and a.get("emr_url") and site(a["emr_url"]) == here), None)
    if ag:
        return emr_key_of(ag)
    if m["role"] != "admin":
        raise HTTPException(422, "Open your agency's EMR in the workspace first. Skills can only be taught for your own EMR.")
    return urlparse(url).netloc or "unknown"


async def name_click(st: dict):
    if not st.get("shot"):
        st["target"] = f"control at the {st['where'].get('at', 'screen')}"
        return
    try:
        out = await vision_json("You name controls in pictures of an EMR screen.",
                                f"The worker clicked at pixel ({st.get('cx')}, {st.get('cy')}) of this picture. "
                                'Return {"label": "the visible text of the control they clicked, or a 3 to 5 word description if it has no text"}.', st["shot"])
        st["target"] = str(out.get("label") or "")[:60] or f"control at the {st['where'].get('at', 'screen')}"
    except HTTPException:
        raise
    except Exception:
        logger.exception("naming a click failed")
        st["target"] = f"control at the {st['where'].get('at', 'screen')}"


HEAVY = asyncio.Semaphore(4)  # picture naming and uploads run a few at a time so the server keeps answering other requests


async def gently(coro):
    async with HEAVY:
        return await coro


def save_shot(path: str, b64: str):
    put_object(path, base64.b64decode(b64), "image/jpeg")


@router.post("/skills/build")
async def build_skill(request: Request, bg: bool = False, m: dict = Depends(A.ADMIN)):
    """A Watch me recording or a successful chat run becomes a draft skill: what was clicked, where it is and why."""
    raw = await request.body()
    try:
        body = BuildIn(**await run_in_threadpool(json.loads, raw))
    except Exception:
        raise HTTPException(422, "That recording couldn't be read.")
    key = await emr_key_for(m, body.url)
    steps = await run_in_threadpool(lambda: steps_of(body.events) if body.source == "watch" else steps_of_run(body.steps))
    if len(steps) < 2:
        raise HTTPException(422, "Nothing was recorded. Click through the task in your EMR while Watch me is on.")
    if not bg:
        return await make_skill(body, m, key, steps)
    bid = new_id()
    await db.skill_builds.insert_one({"id": bid, "user_id": m["user_id"], "status": "working", "at": now()})

    async def work():
        try:
            upd = {"status": "done", "result": await make_skill(body, m, key, steps)}
        except HTTPException as e:
            upd = {"status": "failed", "error": str(e.detail)}
        except Exception:
            logger.exception("skill build failed")
            upd = {"status": "failed", "error": "Couldn't turn that into a skill just now. Try again."}
        await db.skill_builds.update_one({"id": bid}, {"$set": upd})

    task = asyncio.create_task(work())
    BUILDS.add(task)
    task.add_done_callback(BUILDS.discard)
    return {"build_id": bid}


BUILDS: set = set()


@router.get("/skills/build/{bid}")
async def build_status(bid: str, m: dict = Depends(A.ADMIN)):
    b = await db.skill_builds.find_one({"id": bid, "user_id": m["user_id"]}, {"_id": 0})
    if not b:
        raise HTTPException(404, "Not found")
    return {"status": b["status"], "result": b.get("result"), "error": b.get("error")}


async def make_skill(body: BuildIn, m: dict, key: str, steps: list[dict]) -> dict:
    await asyncio.gather(*[gently(name_click(s)) for s in steps if s["action"] == "see_click" and not s.get("target")])
    line = [(s.get("t") or 0, {"i": i, "action": s["action"], "target": s.get("target", ""), "value": s.get("value", ""),
                               "page": (s.get("where") or {}).get("page", ""), "at": (s.get("where") or {}).get("at", "")}) for i, s in enumerate(steps)]
    line += [(float(x.get("t") or 0), {"worker_said": str(x.get("text") or "")[:400]}) for x in body.explain[:40]]
    if body.source == "watch":
        line.sort(key=lambda x: x[0])
    try:
        out = await llm_json(TEACH_SYS, json.dumps([x[1] for x in line]))
        tips = {int(x["i"]): x for x in out.get("steps", []) if isinstance(x, dict) and str(x.get("i", "")).lstrip("-").isdigit()}
    except Exception:
        logger.exception("teach pass failed")
        raise HTTPException(502, "Couldn't turn that into a skill just now. Try again.")
    final, sid, saves = [], new_id(), []
    for i, s in enumerate(steps):
        t = tips.get(i, {})
        if t.get("drop"):
            continue
        st = {k: v for k, v in s.items() if k in ("action", "target", "value", "note", "why", "where")}
        st["note"] = str(t.get("note") or st.get("note") or f"{st['action']} {st.get('target', '')}").strip()[:120]
        if t.get("why"):
            st["why"] = str(t["why"])[:240]
        if st["action"] in ("fill", "select", "see_type"):
            v = str(t.get("value") if t.get("value") is not None else st.get("value") or "")
            st["value"] = v if "{{" in v or len(v) <= 60 else ""
        if t.get("mark") in ("entered", "signed"):
            st["mark"] = t["mark"]
        if s.get("shot") and s.get("cw") and s.get("ch") and t.get("role") != "open_client":
            # A small picture of what was clicked, kept in file storage and shown only to the skill's owner or an admin.
            try:
                path = f"{APP_NAME}/skills/{sid}/{i}.jpg"
                saves.append(gently(run_in_threadpool(save_shot, path, s["shot"])))
                st["shot"] = {"n": i, "x": round(100 * s["cx"] / s["cw"]), "y": round(100 * s["cy"] / s["ch"])}
            except Exception:
                pass
        if t.get("role") == "open_client" and st["action"] == "click":
            final += [{"action": "find_client", "note": "Match name, date of birth and EMR ID number", "why": st.get("why", "")},
                      {"action": "check_duplicate", "note": "Make sure this note isn't already there"}]
            continue
        final.append(st)
    done = await asyncio.gather(*saves, return_exceptions=True)
    lost = {x["shot"]["n"] for x, r in zip([x for x in final if x.get("shot")], done) if isinstance(r, Exception)}
    for x in final:
        if x.get("shot") and x["shot"]["n"] in lost:
            x.pop("shot")
    sk = {"id": sid, "owner": "admin" if m["role"] == "admin" else m["user_id"], "name": str(out.get("name") or "Taught skill")[:80], "kind": "entry",
          "emr_key": key, "description": "Taught with Watch me" if body.source == "watch" else "Saved from a chat run", "steps": final, "instructions": "",
          "program": None, "version": 1, "status": "draft", "last_test_passed": False, "test_runs": [], "versions": [], "published_snapshot": None, "created_at": now()}
    await db.skills.insert_one(dict(sk))
    await audit(m["user_id"], "skill.teach", sk["id"], {"source": body.source, "steps": len(final)})
    return {"id": sk["id"], "name": sk["name"], "steps": final}


@router.get("/skills/{sid}/shots/{n}")
async def step_shot(sid: str, n: int, m: dict = Depends(A.ADMIN)):
    sk = await A.own_skill(sid, m)
    if not any((st.get("shot") or {}).get("n") == n for st in sk.get("steps") or []):
        raise HTTPException(404, "Not found")
    data, _ = await run_in_threadpool(get_object, f"{APP_NAME}/skills/{sid}/{n}.jpg")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


async def wipe_shots(sk: dict):
    for st in sk.get("steps") or []:
        if (st.get("shot") or {}).get("n") is not None:
            try:
                await run_in_threadpool(put_object, f"{APP_NAME}/skills/{sk['id']}/{st['shot']['n']}.jpg", b"deleted", "text/plain")
            except Exception:
                logger.exception("could not wipe a step picture")
