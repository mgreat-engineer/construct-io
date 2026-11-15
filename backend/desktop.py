import base64
import hashlib

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import automation as A
from core import db, now, new_id, pro, require_role, get_object, audit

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
    for j in await db.jobs.find({"user_id": uid, "status": "queued"}).sort("created_at", 1).to_list(50):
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
        return {"job": {"id": job["id"], "steps": steps, "emr": ctx["emr"], "client": ctx["client"], "note": ctx["note"],
                        "signature": base64.b64encode(sig).decode()}}
    return {"job": None}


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
        upd["result"] = body.mark
        await A.set_note_entry(job.get("note_id"), body.mark)
        if body.mark == "signed" and job.get("note_id"):
            await db.signing_log.insert_one({"id": new_id(), "user_id": job["user_id"], "note_id": job["note_id"], "version": job.get("note_version"),
                                             "event": "signed_in_emr", "job_id": jid, "detail": "Signed in EMR with saved signature", "at": now()})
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
