from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db, now, new_id, worker, age_group, slots_for

router = APIRouter(prefix="/api")


class SessionIn(BaseModel):
    client_id: str
    date: str
    start: str
    duration: int = Field(60, ge=5, le=600)
    kind: str = "session"
    address: str | None = None


def end_of(start: str, duration: int) -> str:
    return (datetime.strptime(start, "%H:%M") + timedelta(minutes=duration)).strftime("%H:%M")


def mins(t: str) -> int:
    h, mm = t.split(":")
    return int(h) * 60 + int(mm)


async def check_conflict(user_id: str, date: str, start: str, end: str, exclude: str | None = None):
    for s in await db.sessions.find({"user_id": user_id, "date": date, "id": {"$ne": exclude}}).to_list(200):
        if mins(start) < mins(s["end"]) and mins(s["start"]) < mins(end):
            c = await db.clients.find_one({"id": s["client_id"]}, {"first_name": 1, "last_name": 1})
            who = f"{c['first_name']} {c['last_name']}" if c else "another client"
            def t12(t):
                h, mm = map(int, t.split(":"))
                return f"{(h + 11) % 12 + 1}:{mm:02d} {'PM' if h >= 12 else 'AM'}"
            raise HTTPException(409, f"Overlaps with {who} ({t12(s['start'])}–{t12(s['end'])})")


@router.get("/sessions")
async def list_sessions(start: str, end: str, m: dict = Depends(worker)):
    sessions = await db.sessions.find({"user_id": m["user_id"], "date": {"$gte": start, "$lte": end}}, {"_id": 0}).sort([("date", 1), ("start", 1)]).to_list(1000)
    arch = {c["id"] for c in await db.clients.find({"user_id": m["user_id"], "archived": True}, {"id": 1}).to_list(5000)}
    sessions = [s for s in sessions if s["client_id"] not in arch]
    ids = list({s["client_id"] for s in sessions})
    cmap = {c["id"]: c for c in await db.clients.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "agency_id": 1}).to_list(1000)}
    for s in sessions:
        s["client"] = cmap.get(s["client_id"])
        if s.get("note_id"):
            n = await db.notes.find_one({"id": s["note_id"]}, {"status": 1, "entry_status": 1})
            s["note_status"] = n and n.get("status")
            s["entry_status"] = n and n.get("entry_status")
    return sessions


@router.post("/sessions")
async def create_session(body: SessionIn, m: dict = Depends(worker)):
    c = await db.clients.find_one({"id": body.client_id, "user_id": m["user_id"]})
    if not c:
        raise HTTPException(404, "Client not found")
    if body.kind == "summary_prep" and body.duration == 60:
        body.duration = 30
    end = end_of(body.start, body.duration)
    if mins(end) <= mins(body.start):
        raise HTTPException(422, "Session must end on the same day")
    await check_conflict(m["user_id"], body.date, body.start, end)
    s = {"id": new_id(), "user_id": m["user_id"], "agency_id": c["agency_id"], **body.model_dump(), "end": end,
         "month": body.date[:7], "address": body.address or c.get("address", ""), "note_id": None, "created_at": now()}
    await db.sessions.insert_one(s)
    s.pop("_id", None)
    return s


@router.put("/sessions/{sid}")
async def update_session(sid: str, body: SessionIn, m: dict = Depends(worker)):
    s = await db.sessions.find_one({"id": sid, "user_id": m["user_id"]})
    if not s:
        raise HTTPException(404, "Not found")
    end = end_of(body.start, body.duration)
    await check_conflict(m["user_id"], body.date, body.start, end, exclude=sid)
    await db.sessions.update_one({"id": sid}, {"$set": {"date": body.date, "start": body.start, "duration": body.duration,
                                                        "end": end, "month": body.date[:7], "address": body.address or s.get("address")}})
    if s.get("note_id"):
        await db.notes.update_one({"id": s["note_id"]}, {"$set": {"service_date": body.date, "start": body.start, "end": end, "month": body.date[:7]}})
    return {"ok": True, "end": end}


@router.delete("/sessions/{sid}")
async def delete_session(sid: str, m: dict = Depends(worker)):
    s = await db.sessions.find_one({"id": sid, "user_id": m["user_id"]})
    if not s:
        raise HTTPException(404, "Not found")
    if s.get("note_id") and await db.notes.find_one({"id": s["note_id"], "status": "approved"}):
        raise HTTPException(409, "This session has an approved note")
    await db.sessions.delete_one({"id": sid})
    return {"ok": True}


@router.get("/clients/{cid}/month")
async def month_plan(cid: str, month: str, m: dict = Depends(worker)):
    c = await db.clients.find_one({"id": cid, "user_id": m["user_id"]}, {"_id": 0, "memory": 0})
    if not c:
        raise HTTPException(404, "Client not found")
    sessions = await db.sessions.find({"client_id": cid, "month": month, "kind": "session"}, {"_id": 0}).sort([("date", 1), ("start", 1)]).to_list(100)
    for s in sessions:
        n = s.get("note_id") and await db.notes.find_one({"id": s["note_id"]}, {"_id": 0, "status": 1, "entry_status": 1, "text": 1})
        s["note_status"] = n.get("status") if n else None
        s["entry_status"] = n.get("entry_status") if n else None
        s["has_text"] = bool(n and n.get("text"))
        s["age_group"] = age_group(c["dob"], s["date"])
    group = age_group(c["dob"], f"{month}-01")
    summary = await db.notes.find_one({"client_id": cid, "kind": "summary", "month": month, "$or": [{"text": {"$ne": ""}}, {"status": "approved"}]},
                                      {"_id": 0, "id": 1, "status": 1, "entry_status": 1})
    prep = await db.sessions.find_one({"client_id": cid, "month": month, "kind": "summary_prep"}, {"_id": 0})
    return {"client": c, "age_group": group, "slots": slots_for(group), "sessions": sessions, "summary": summary, "prep": prep}
