import re
import os
import json
import asyncio

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from starlette.concurrency import run_in_threadpool
from core import (db, now, new_id, clean, worker, is_pro, llm_stream, llm_json, llm_text, age_group, audit, logger, LLM_KEY,
                  NOTE_LIMIT)

router = APIRouter(prefix="/api")


class NoteOpenIn(BaseModel):
    session_id: str | None = None
    client_id: str | None = None
    month: str | None = None
    kind: str = "note"


class NoteSaveIn(BaseModel):
    chips: list[str] | None = None
    input_text: str | None = None
    address: str | None = None
    text: str | None = None


NOTE_SYS = """You are notaBH, writing behavioral health documentation for a {program} worker at {agency}.
Write a complete, natural, professional {doc} in the worker's voice (third person about the client, e.g. "Writer met with ...").
Rules:
- Never write "not stated", "not provided", "N/A", "unknown", brackets, placeholders or notes to the reader.
- When details are missing, fill them with the most reasonable best-case content consistent with the client's history, goals, memory and earlier notes.
- Tie the work to the client's goals and objectives. Describe intervention, client response, progress and plan.
- Keep it realistic, specific to this client, and not repetitive with earlier notes.
- Output only the final document text in plain text (no markdown symbols).
Format to follow:
{fmt}
{style}"""

DEFAULT_NOTE_FMT = "Paragraphs: Service provided / Intervention, Client response, Progress toward goal, Plan for next session. 170-260 words."
DEFAULT_SUMMARY_FMT = ("Monthly summary sections: Overview of services this month, Progress toward each goal, Barriers, Strengths, "
                       "Recommendations and plan for next month. 250-400 words.")


async def format_for(agency: dict, kind: str, user_id: str) -> str:
    """How this worker taught notaBH to write for this agency; a standard layout until they have."""
    w = agency.get("writing") or {}
    return (w.get("summary" if kind == "summary" else "note") or "").strip() or (DEFAULT_SUMMARY_FMT if kind == "summary" else DEFAULT_NOTE_FMT)


# ---------------- no two notes alike ----------------
SIM_WORDS, SIM_OPENINGS, MAX_REWRITES = 0.22, 0.5, 3


def _words(t: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", t.lower())


def _body(text: str, taught: str) -> list[str]:
    """Sentences of a note without headings or phrases the worker's writing skill requires."""
    fixed = " ".join(_words(taught))
    out = []
    for line in re.split(r"[\n\r]+", text):
        line = line.strip()
        if not line or (len(line.split()) <= 6 and (line.endswith(":") or line.isupper() or not line.endswith("."))):
            continue
        line = re.sub(r"^[A-Za-z /&-]{2,40}:\s*", "", line)
        for sent in re.split(r"(?<=[.!?])\s+", line):
            w = " ".join(_words(sent))
            if len(w.split()) >= 4 and w not in fixed:
                out.append(w)
    return out


def _grams(sents: list[str], fixed: set) -> set:
    g = set()
    for s in sents:
        w = s.split()
        g.update(x for x in (" ".join(w[i:i + 4]) for i in range(len(w) - 3)) if x not in fixed)
    return g


def similarity(text: str, earlier: list[str], taught: str) -> dict:
    """How close a note is to the closest earlier note: shared wording (4-word runs) and shared sentence openings."""
    tw = _words(taught)
    fixed = {" ".join(tw[i:i + 4]) for i in range(len(tw) - 3)}
    mine = _body(text, taught)
    g = _grams(mine, fixed)
    opens = [" ".join(s.split()[:4]) for s in mine]
    best = {"words": 0.0, "openings": 0.0, "phrases": []}
    if not g or not opens:
        return {**best, "close": False}
    for old in earlier:
        theirs = _body(old, taught)
        og = _grams(theirs, fixed)
        oo = {" ".join(s.split()[:4]) for s in theirs}
        shared = g & og
        w, o = len(shared) / len(g), sum(1 for x in opens if x in oo) / len(opens)
        if max(w / SIM_WORDS, o / SIM_OPENINGS) > max(best["words"] / SIM_WORDS, best["openings"] / SIM_OPENINGS):
            best = {"words": round(w, 3), "openings": round(o, 3), "phrases": sorted(shared)[:25] + [x for x in opens if x in oo][:10]}
    return {**best, "close": best["words"] >= SIM_WORDS or best["openings"] >= SIM_OPENINGS}


async def earlier_texts(n: dict) -> list[str]:
    kinds = "summary" if n["kind"] == "summary" else "note"
    docs = await db.notes.find({"user_id": n["user_id"], "kind": kinds, "id": {"$ne": n["id"]}, "text": {"$ne": ""}}, {"text": 1}).sort("updated_at", -1).to_list(3000)
    return [d["text"] for d in docs if d.get("text")]


async def make_unique(text: str, n: dict, taught: str, system: str, prompt: str):
    """Rewrites a note that is too close to an earlier one, up to three times. Returns (text, rewrites, still_close)."""
    earlier = await earlier_texts(n)
    sim = await run_in_threadpool(similarity, text, earlier, taught)
    best, rewrites = (text, sim), 0
    while sim["close"] and rewrites < MAX_REWRITES:
        rewrites += 1
        text = (await llm_text(system, prompt + "\n\nYOUR DRAFT:\n" + text + "\n\nThis draft reads too much like one of the worker's earlier notes. "
                               "Rewrite it completely: same facts, same required sections and format, but different sentence structure, different sentence openings "
                               "and different wording throughout. Do not reuse these phrases or openings: " + "; ".join(sim["phrases"][:30]) +
                               ". Output only the final document text.")).strip()
        sim = await run_in_threadpool(similarity, text, earlier, taught)
        if max(sim["words"] / SIM_WORDS, sim["openings"] / SIM_OPENINGS) < max(best[1]["words"] / SIM_WORDS, best[1]["openings"] / SIM_OPENINGS):
            best = (text, sim)
    return best[0], rewrites, best[1]["close"]


def note_public(n: dict) -> dict:
    return clean(n)


async def own_note(nid: str, m: dict) -> dict:
    n = await db.notes.find_one({"id": nid, "user_id": m["user_id"]}, {"_id": 0})
    if not n:
        raise HTTPException(404, "Note not found")
    return n


@router.post("/notes/open")
async def open_note(body: NoteOpenIn, m: dict = Depends(worker)):
    if body.kind == "note":
        s = await db.sessions.find_one({"id": body.session_id, "user_id": m["user_id"]})
        if not s:
            raise HTTPException(404, "Session not found")
        if s.get("note_id"):
            return await own_note(s["note_id"], m)
        n = {"id": new_id(), "user_id": m["user_id"], "client_id": s["client_id"], "agency_id": s["agency_id"], "session_id": s["id"],
             "kind": "note", "service_date": s["date"], "start": s["start"], "end": s["end"], "duration": s["duration"],
             "month": s["month"], "address": s.get("address", ""), "chips": [], "input_text": "", "text": "", "versions": [],
             "status": "draft", "entry_status": None, "created_at": now(), "updated_at": now()}
        await db.notes.insert_one(n)
        await db.sessions.update_one({"id": s["id"]}, {"$set": {"note_id": n["id"]}})
        return clean(n)
    c = await db.clients.find_one({"id": body.client_id, "user_id": m["user_id"]})
    if not c:
        raise HTTPException(404, "Client not found")
    import re as _re
    if not _re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", body.month or ""):
        raise HTTPException(422, "Month must be YYYY-MM")
    ex = await db.notes.find_one({"client_id": c["id"], "kind": "summary", "month": body.month}, {"_id": 0})
    if ex:
        return ex
    import calendar
    y, mo = map(int, body.month.split("-"))
    last = f"{body.month}-{calendar.monthrange(y, mo)[1]:02d}"
    prep = await db.sessions.find_one({"client_id": c["id"], "month": body.month, "kind": "summary_prep"})
    n = {"id": new_id(), "user_id": m["user_id"], "client_id": c["id"], "agency_id": c["agency_id"], "session_id": prep and prep["id"],
         "kind": "summary", "service_date": prep["date"] if prep else last, "start": prep["start"] if prep else "09:00",
         "end": prep["end"] if prep else "09:30", "duration": 30, "month": body.month, "address": c.get("address", ""),
         "chips": [], "input_text": "", "text": "", "versions": [], "status": "draft", "entry_status": None,
         "created_at": now(), "updated_at": now()}
    await db.notes.insert_one(n)
    return clean(n)


async def archived_ids(user_id: str) -> list[str]:
    return [c["id"] for c in await db.clients.find({"user_id": user_id, "archived": True}, {"id": 1}).to_list(5000)]


@router.get("/notes")
async def list_notes(status: str | None = None, client_id: str | None = None, m: dict = Depends(worker)):
    q = {"user_id": m["user_id"], "client_id": {"$nin": await archived_ids(m["user_id"])}}
    if client_id:
        q["client_id"] = client_id
    if status == "draft":
        q["status"] = "draft"
    elif status == "approved":
        q.update({"status": "approved", "entry_status": {"$in": [None, "ready", "queued", "no_skill", "not_connected"]}})
    elif status == "entered":
        q["entry_status"] = {"$in": ["entered", "signed", "verified"]}
    elif status == "attention":
        q["entry_status"] = {"$in": ["failed", "needs_attention"]}
    notes = await db.notes.find(q, {"_id": 0, "versions": 0}).sort("service_date", -1).to_list(500)
    ids = list({n["client_id"] for n in notes})
    cmap = {c["id"]: c for c in await db.clients.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1}).to_list(1000)}
    for n in notes:
        n["client"] = cmap.get(n["client_id"])
    return notes


@router.get("/home")
async def home(m: dict = Depends(worker)):
    u = {"user_id": m["user_id"], "client_id": {"$nin": await archived_ids(m["user_id"])}}
    today = now()[:10]
    return {
        "drafts": await db.notes.count_documents({**u, "status": "draft", "text": {"$ne": ""}}),
        "approved": await db.notes.count_documents({**u, "status": "approved", "entry_status": {"$in": [None, "ready", "queued", "no_skill", "not_connected"]}}),
        "entered": await db.notes.count_documents({**u, "entry_status": {"$in": ["entered", "signed", "verified"]}}),
        "attention": await db.notes.count_documents({**u, "entry_status": {"$in": ["failed", "needs_attention"]}}),
        "clients": await db.clients.count_documents({**u, "archived": {"$ne": True}}),
        "today": await db.sessions.count_documents({**u, "date": today}),
    }


@router.get("/notes/{nid}")
async def get_note(nid: str, m: dict = Depends(worker)):
    n = await own_note(nid, m)
    c = await db.clients.find_one({"id": n["client_id"]}, {"_id": 0, "memory": 0})
    from routes_clients import chips_for
    c["chips"] = chips_for(c)
    n["client"] = c
    sib = await db.sessions.find({"user_id": m["user_id"], "client_id": n["client_id"], "month": n["month"], "kind": "session"},
                                 {"_id": 0, "id": 1, "date": 1, "start": 1}).sort([("date", 1), ("start", 1)]).to_list(100)
    n["siblings"] = sib
    n["job"] = clean(await db.jobs.find_one({"note_id": nid}, {"steps_log": 0, "steps": 0, "guide": 0}, sort=[("created_at", -1)]))
    a = await db.agencies.find_one({"id": n["agency_id"]}) or {}
    n["agency_name"] = a.get("name")
    n["writing_taught"] = bool((a.get("writing") or {}).get("summary" if n["kind"] == "summary" else "note"))
    return n


@router.patch("/notes/{nid}")
async def save_note(nid: str, body: NoteSaveIn, m: dict = Depends(worker)):
    n = await own_note(nid, m)
    if n["status"] == "approved":
        raise HTTPException(409, "Approved notes are locked. Reopen to edit.")
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    upd["updated_at"] = now()
    push = {}
    if body.text is not None and body.text != n.get("text") and body.text.strip():
        last = n["versions"][-1] if n["versions"] else None
        if last and last["source"] == "worker":
            await db.notes.update_one({"id": nid}, {"$set": {f"versions.{len(n['versions']) - 1}.text": body.text,
                                                              f"versions.{len(n['versions']) - 1}.at": now()}})
        else:
            push = {"$push": {"versions": {"v": len(n["versions"]) + 1, "text": body.text, "source": "worker", "at": now()}}}
    await db.notes.update_one({"id": nid}, {"$set": upd, **push})
    return {"ok": True, "saved_at": upd["updated_at"]}


async def build_prompt(n: dict, m: dict):
    c = await db.clients.find_one({"id": n["client_id"]})
    a = await db.agencies.find_one({"id": n["agency_id"]})
    fmt = await format_for(a, n["kind"], m["user_id"])
    style = "\n".join(f"- {s}" for s in (a.get("style_notes") or {}).get(n["kind"], []))
    style = f"Worker/agency preferences learned from past edits:\n{style}" if style else ""
    prev = await db.notes.find({"client_id": c["id"], "status": "approved", "kind": "note", "id": {"$ne": n["id"]}},
                               {"text": 1, "service_date": 1}).sort("service_date", -1).to_list(3)
    mem = c.get("memory") or {}
    goals = "\n".join(f"- {g['text']} | objectives: {'; '.join(g.get('objectives', []))} | interventions: {', '.join(g.get('interventions', []))}"
                      for g in c.get("goals", []))
    ctx = (f"CLIENT: {c['first_name']} {c['last_name']} ({age_group(c['dob'], n['service_date'])}), program {c['program']}.\n"
           f"MEMORY SUMMARY: {mem.get('summary', '')}\nMEMORY ITEMS:\n" + "\n".join(f"- [{i.get('category')}] {i['text']}" for i in mem.get("items", [])) +
           f"\nGOALS:\n{goals}\n")
    if n["kind"] == "note":
        ctx += "\nEARLIER APPROVED NOTES (most recent first):\n" + "\n---\n".join(f"{p['service_date']}: {p['text'][:1200]}" for p in prev)
        ctx += (f"\n\nTHIS SESSION: date {n['service_date']}, {n['start']}–{n['end']} ({n['duration']} min), location {n.get('address') or 'community'}.\n"
                f"WORKER INPUT (may be very short): activities tapped: {', '.join(n.get('chips', [])) or 'none'}; words: {n.get('input_text') or 'none'}")
        doc = "progress note"
    else:
        month_notes = await db.notes.find({"client_id": c["id"], "kind": "note", "month": n["month"], "text": {"$ne": ""}},
                                          {"text": 1, "service_date": 1, "status": 1}).sort("service_date", 1).to_list(40)
        ctx += f"\nMONTH: {n['month']}. SESSION NOTES THIS MONTH:\n" + "\n---\n".join(f"{x['service_date']}: {x['text'][:1500]}" for x in month_notes)
        ctx += f"\nWORKER INPUT: {', '.join(n.get('chips', []))} {n.get('input_text') or ''}"
        doc = "monthly summary"
    system = NOTE_SYS.format(program=c["program"], agency=a["name"], doc=doc, fmt=fmt, style=style)
    return system, ctx, fmt, bool((a.get("writing") or {}).get("summary" if n["kind"] == "summary" else "note"))


@router.post("/notes/{nid}/generate")
async def generate(nid: str, m: dict = Depends(worker)):
    n = await own_note(nid, m)
    if n["status"] == "approved":
        raise HTTPException(409, "Approved notes are locked")
    month = now()[:7]
    if await db.ai_usage.count_documents({"user_id": m["user_id"], "month": month}) >= NOTE_LIMIT:
        raise HTTPException(429, f"Monthly limit of {NOTE_LIMIT} AI notes reached")
    system, prompt, taught, _ = await build_prompt(n, m)
    use_id = new_id()
    await db.ai_usage.insert_one({"id": use_id, "user_id": m["user_id"], "month": month, "note_id": nid, "at": now()})

    async def gen():
        full, rewrites, close = "", 0, False
        try:
            try:
                it = llm_stream(system, prompt).__aiter__()
                while True:
                    try:
                        tok = await asyncio.wait_for(it.__anext__(), 60)
                    except StopAsyncIteration:
                        break
                    full += tok
                    yield f"data: {json.dumps({'t': tok})}\n\n"
            except Exception:
                logger.exception("note stream broke; writing it again")
                full = ""
            if len(full.strip()) < 40:
                # The stream broke or came back empty: write the note again in one piece instead of failing.
                yield f"data: {json.dumps({'retrying': True})}\n\n"
                full = await llm_text(system, prompt)
                yield f"data: {json.dumps({'replace': full})}\n\n"
            full = full.strip()
            yield f"data: {json.dumps({'checking': True})}\n\n"
            try:
                full, rewrites, close = await make_unique(full, n, taught, system, prompt)
            except Exception:
                logger.exception("similarity check failed")
            if rewrites:
                yield f"data: {json.dumps({'replace': full})}\n\n"
            await db.notes.update_one({"id": nid}, {"$set": {"text": full, "updated_at": now(), "unique": {"rewrites": rewrites, "close": close}},
                                                    "$push": {"versions": {"v": len(n["versions"]) + 1, "text": full, "source": "ai", "at": now()}}})
            yield f"data: {json.dumps({'done': True})}\n\n"
        except (Exception, asyncio.CancelledError, GeneratorExit) as e:
            # A note that was not written does not count against the monthly limit.
            await db.ai_usage.delete_one({"id": use_id})
            if not isinstance(e, Exception):
                raise
            logger.exception("generate failed")
            yield f"data: {json.dumps({'error': 'Writing did not finish after several tries. Your earlier text is kept. Try again in a minute.'})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


async def learn_from(n: dict, user_id: str):
    try:
        c = await db.clients.find_one({"id": n["client_id"]})
        mem = c.get("memory") or {"summary": "", "items": []}
        out = await llm_json("You maintain a concise memory of a behavioral health client for future note writing.",
                             f"Current memory: {json.dumps({'summary': mem.get('summary'), 'items': [{'text': i['text'], 'category': i.get('category')} for i in mem.get('items', [])]})}\n"
                             f"Newly approved {n['kind']} ({n['service_date']}):\n{n['text']}\n\n"
                             'Return updated {"summary": "...", "items": [{"text": "...", "category": "progress|pattern|intervention|response|strength|need|preference|history|risk"}]}. '
                             "Keep worker-entered facts, merge duplicates, add progress, patterns, typical interventions and responses. Max 18 items.")
        items = [{"id": new_id(), "text": i["text"], "category": i.get("category", "general"), "source": "learned"} for i in out.get("items", []) if i.get("text")]
        await db.clients.update_one({"id": c["id"]}, {"$set": {"memory": {"summary": out.get("summary", ""), "items": items, "updated_at": now()}}})
        ai_v = next((v for v in reversed(n.get("versions", [])) if v["source"] == "ai"), None)
        if ai_v and ai_v["text"].strip() != n["text"].strip():
            a = await db.agencies.find_one({"id": n["agency_id"]})
            cur = (a.get("style_notes") or {}).get(n["kind"], [])
            res = await llm_json("You learn documentation style preferences from a worker's edits.",
                                 f"Existing preferences: {json.dumps(cur)}\nAI draft:\n{ai_v['text'][:2500]}\n\nWorker's final:\n{n['text'][:2500]}\n\n"
                                 'Return {"preferences": ["short imperative rule about format/wording/structure"]} merging existing ones, max 8, no client details.')
            await db.agencies.update_one({"id": a["id"]}, {"$set": {f"style_notes.{n['kind']}": res.get("preferences", [])[:8]}})
    except Exception:
        logger.exception("learning failed")


@router.post("/notes/{nid}/approve")
async def approve(nid: str, m: dict = Depends(worker)):
    n = await own_note(nid, m)
    if not n.get("text", "").strip():
        raise HTTPException(422, "Write the note first")
    if n["status"] == "approved":
        return n
    a = await db.agencies.find_one({"id": n["agency_id"]})
    version = len(n["versions"]) or 1
    if not n["versions"]:
        await db.notes.update_one({"id": nid}, {"$push": {"versions": {"v": 1, "text": n["text"], "source": "worker", "at": now()}}})
    entry = "ready"
    if is_pro(m):
        from automation import enqueue_note
        entry = await enqueue_note({**n, "approved_version": version}, a, m)
    await db.notes.update_one({"id": nid}, {"$set": {"status": "approved", "approved_at": now(), "approved_version": version, "entry_status": entry}})
    await db.signing_log.insert_one({"id": new_id(), "user_id": m["user_id"], "note_id": nid, "version": version, "event": "authorized",
                                     "detail": "Worker approved; signing authorized", "at": now()})
    await audit(m["user_id"], "note.approve", nid, {"version": version})
    asyncio.create_task(learn_from({**n, "versions": n["versions"]}, m["user_id"]))
    return await own_note(nid, m)


@router.post("/notes/{nid}/reopen")
async def reopen(nid: str, m: dict = Depends(worker)):
    n = await own_note(nid, m)
    if n.get("entry_status") in ("running", "entered", "signed", "verified"):
        raise HTTPException(409, "This note is being entered or is already in the EMR")
    await db.jobs.update_many({"note_id": nid, "status": "queued"}, {"$set": {"status": "cancelled", "finished_at": now(), "error": "Note reopened by the worker"}})
    if await db.jobs.find_one({"note_id": nid, "status": {"$in": ["running", "needs_input", "paused"]}}):
        raise HTTPException(409, "This note is being entered right now")
    await db.notes.update_one({"id": nid}, {"$set": {"status": "draft", "entry_status": None, "entry_message": None}})
    await audit(m["user_id"], "note.reopen", nid)
    return {"ok": True}


@router.get("/notes/{nid}/signing-log")
async def signing_log(nid: str, m: dict = Depends(worker)):
    await own_note(nid, m)
    return await db.signing_log.find({"note_id": nid}, {"_id": 0}).sort("at", 1).to_list(100)


@router.post("/ai/transcribe")
async def transcribe(file: UploadFile = File(...), m: dict = Depends(worker)):
    from emergentintegrations.llm.openai import OpenAISpeechToText
    data = await file.read()
    if len(data) > 24_000_000:
        raise HTTPException(413, "Recording too long")
    import io
    buf = io.BytesIO(data)
    buf.name = file.filename or "audio.webm"
    try:
        r = await OpenAISpeechToText(api_key=os.environ.get("OPENAI_API_KEY") or LLM_KEY).transcribe(file=buf, model="whisper-1", response_format="json", language="en")
    except Exception:
        logger.exception("transcribe failed")
        raise HTTPException(502, "Couldn't hear that. Try again.")
    return {"text": r.text}
