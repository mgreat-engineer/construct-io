import asyncio
import csv
import hmac
import io
import json
import os
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from core import db, now, new_id, require_role, audit, put_object, logger, IN_ENV, ENC

router = APIRouter(prefix="/api")
admin = require_role("admin")
LOGGED = re.compile(r"^/api/(clients|notes|documents|sessions)(?:/([^/]+))?(?:/([^/]+))?")
VERB = {"GET": "view", "POST": "create", "PUT": "change", "PATCH": "change", "DELETE": "delete"}
DEFAULTS = {"idle_minutes": 15, "archived_client_days": 0, "access_log_days": 2190}
CHECKLIST = {
    "baa_hosting": "Signed BAA with the hosting and database provider",
    "baa_ai": "Signed BAA with the AI provider (client memory and note text are sent to it to write notes)",
    "baa_auth": "Signed BAA with the sign-in provider",
    "baa_browser": "Signed BAA with Browserbase (the cloud browser shows EMR client records on their servers)",
    "baa_storage": "Signed BAA for file storage (uploaded documents and signatures)",
    "mfa": "Multi-factor sign-in required for every user (set in the sign-in provider)",
    "keys": "Encryption key kept in a managed key service with rotation",
    "backups": "Encrypted backups with a tested restore",
    "risk": "Written HIPAA security risk assessment",
    "policies": "Written security and privacy policies, incident and breach response plan",
    "training": "Workforce HIPAA training records",
    "soc2": "SOC 2 audit by an independent auditor",
}


class AccessLog:
    """Records who viewed or changed client data. Paths hold ids only, never client details."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        m = scope["type"] == "http" and scope["method"] != "OPTIONS" and LOGGED.match(scope["path"])
        if not m:
            return await self.app(scope, receive, send)
        scope.setdefault("state", {})
        seen = {}

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                seen["status"] = msg["status"]
            await send(msg)

        try:
            await self.app(scope, receive, wrapped)
        finally:
            try:
                h = {k.decode(): v.decode() for k, v in scope["headers"] if k in (b"x-forwarded-for", b"user-agent")}
                res, rid, sub = m.groups()
                await db.access_log.insert_one({
                    "id": new_id(), "at": now(), "user_id": scope["state"].get("user_id"), "action": VERB.get(scope["method"], scope["method"]),
                    "method": scope["method"], "resource": res, "resource_id": rid, "sub": sub, "path": scope["path"],
                    "status": seen.get("status"), "ip": h.get("x-forwarded-for", "").split(",")[0].strip(), "agent": h.get("user-agent", "")[:120]})
            except Exception:
                logger.exception("access log failed")


async def get_settings() -> dict:
    s = await db.settings.find_one({"key": "compliance"}, {"_id": 0}) or {}
    return {**DEFAULTS, **{k: s[k] for k in DEFAULTS if k in s}, "checklist": s.get("checklist", {})}


async def purge_client(cid: str) -> dict:
    docs = await db.documents.find({"client_id": cid}).to_list(2000)
    for d in docs:
        try:
            await run_in_threadpool(put_object, d["storage_path"], b"deleted", "text/plain")
        except Exception:
            logger.warning("could not overwrite stored file %s", d["id"])
    note_ids = [n["id"] async for n in db.notes.find({"client_id": cid}, {"id": 1})]
    out = {"documents": (await db.documents.delete_many({"client_id": cid})).deleted_count,
           "notes": (await db.notes.delete_many({"client_id": cid})).deleted_count,
           "sessions": (await db.sessions.delete_many({"client_id": cid})).deleted_count,
           "jobs": (await db.jobs.delete_many({"$or": [{"client_id": cid}, {"note_id": {"$in": note_ids}}]})).deleted_count}
    await db.clients.delete_one({"id": cid})
    return out


async def run_retention(trigger: str, actor: str = "system") -> dict:
    s = await get_settings()
    t = datetime.now(timezone.utc)
    purged = 0
    if s["archived_client_days"] > 0:
        cut = (t - timedelta(days=s["archived_client_days"])).isoformat()
        for c in await db.clients.find({"archived": True, "archived_at": {"$lte": cut}}, {"id": 1}).to_list(5000):
            await purge_client(c["id"])
            await audit(actor, "client.purge", c["id"], {"reason": "retention"})
            purged += 1
    logs = (await db.access_log.delete_many({"at": {"$lt": (t - timedelta(days=s["access_log_days"])).isoformat()}})).deleted_count
    run = {"id": new_id(), "at": now(), "trigger": trigger, "clients_purged": purged, "access_logs_removed": logs}
    await db.retention_runs.insert_one(dict(run))
    return run


@router.post("/cron/retention")
async def cron_retention(request: Request):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    secret = os.environ["WEBHOOK_CRON_SECRET"]
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer ") or not hmac.compare_digest(auth[7:], secret):
        raise HTTPException(401, "Not allowed")
    run_id = request.headers.get("x-webhook-id") or new_id()
    if await db.cron_runs.find_one({"run_id": run_id}):
        return {"ok": True, "duplicate": True}
    await db.cron_runs.insert_one({"run_id": run_id, "at": now()})
    asyncio.create_task(run_retention("schedule"))
    return {"ok": True}


class SettingsIn(BaseModel):
    idle_minutes: int
    archived_client_days: int
    access_log_days: int


class CheckIn(BaseModel):
    done: bool
    note: str = ""


async def safeguards(s: dict) -> list[dict]:
    plain = 0
    for name, field in (("clients", "first_name"), ("notes", "text"), ("documents", "filename")):
        plain += await db.raw[name].count_documents({field: {"$type": "string", "$nin": [""], "$not": {"$regex": f"^{ENC}"}}})
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    last = await db.retention_runs.find_one({}, {"_id": 0}, sort=[("at", -1)])
    keep = f"{s['archived_client_days']} days after archiving" if s["archived_client_days"] else "kept until a worker deletes them"
    return [
        {"key": "encryption", "label": "Client data encrypted in the database", "ok": plain == 0,
         "detail": "Names, date of birth, address, EMR ID, memory, goals, note text, document text" if plain == 0 else f"{plain} records still in plain text"},
        {"key": "emr_login", "label": "EMR passwords encrypted", "ok": True, "detail": "Never sent to the AI or the browser"},
        {"key": "access_log", "label": "Access trail for client data", "ok": True,
         "detail": f"{await db.access_log.count_documents({'at': {'$gte': since}})} views and changes recorded in 30 days, kept {s['access_log_days']} days"},
        {"key": "audit", "label": "Audit log of account and admin actions", "ok": True, "detail": f"{await db.audit.count_documents({})} entries"},
        {"key": "idle", "label": "Automatic sign-out when idle", "ok": True, "detail": f"After {s['idle_minutes']} minutes"},
        {"key": "roles", "label": "Role-based access", "ok": True,
         "detail": f"{await db.users.count_documents({'role': 'admin', **IN_ENV})} administrators; workers only reach their own clients"},
        {"key": "browser", "label": "Cloud browser can only open each worker's EMR site", "ok": True,
         "detail": "Runs on Browserbase; page navigation is limited to the worker's EMR domains. The provider key never reaches the browser"},
        {"key": "retention", "label": "Retention and deletion", "ok": True,
         "detail": f"Archived clients {keep}. Last run: {last['at'][:16].replace('T', ' ') + ' UTC' if last else 'not yet'}"},
    ]


@router.get("/admin/compliance")
async def overview(m: dict = Depends(admin)):
    s = await get_settings()
    return {"safeguards": await safeguards(s), "settings": {k: s[k] for k in DEFAULTS},
            "checklist": [{"key": k, "label": v, **{"done": False, "note": "", **s["checklist"].get(k, {})}} for k, v in CHECKLIST.items()],
            "retention_runs": await db.retention_runs.find({}, {"_id": 0}).sort("at", -1).to_list(5)}


@router.put("/admin/compliance/settings")
async def save_settings(body: SettingsIn, m: dict = Depends(admin)):
    if not 5 <= body.idle_minutes <= 60:
        raise HTTPException(422, "Idle sign-out must be between 5 and 60 minutes")
    if body.archived_client_days < 0:
        raise HTTPException(422, "Days can't be negative")
    if body.access_log_days < 2190:
        raise HTTPException(422, "Keep the access trail at least 2190 days (6 years)")
    await db.settings.update_one({"key": "compliance"}, {"$set": body.model_dump()}, upsert=True)
    await audit(m["user_id"], "compliance.settings", "", body.model_dump())
    return {"ok": True}


@router.put("/admin/compliance/checklist/{key}")
async def save_check(key: str, body: CheckIn, m: dict = Depends(admin)):
    if key not in CHECKLIST:
        raise HTTPException(404, "Not found")
    await db.settings.update_one({"key": "compliance"}, {"$set": {f"checklist.{key}": {"done": body.done, "note": body.note[:300], "at": now(), "by": m["email"]}}}, upsert=True)
    await audit(m["user_id"], "compliance.checklist", key, {"done": body.done})
    return {"ok": True}


@router.post("/admin/compliance/retention/run")
async def retention_now(m: dict = Depends(admin)):
    run = await run_retention("admin", m["user_id"])
    await audit(m["user_id"], "retention.run", run["id"])
    return run


async def access_rows(limit: int, client_id: str = "", user_id: str = "") -> list[dict]:
    q = {}
    if client_id:
        q.update({"resource": "clients", "resource_id": client_id})
    if user_id:
        q["user_id"] = user_id
    rows = await db.access_log.find(q, {"_id": 0}).sort("at", -1).to_list(limit)
    emails = {u["user_id"]: u.get("email") for u in await db.users.find({}, {"user_id": 1, "email": 1}).to_list(10000)}
    for r in rows:
        r["email"] = emails.get(r["user_id"], r["user_id"] or "not signed in")
    return rows


@router.get("/admin/compliance/access-log")
async def access_log(client_id: str = "", user_id: str = "", m: dict = Depends(admin)):
    return await access_rows(200, client_id, user_id)


def to_csv(rows: list[dict], cols: list[str]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow([json.dumps(r[c]) if isinstance(r.get(c), (dict, list)) else r.get(c, "") for c in cols])
    return Response(buf.getvalue(), media_type="text/csv")


@router.get("/admin/compliance/export/{what}")
async def export(what: str, m: dict = Depends(admin)):
    await audit(m["user_id"], "compliance.export", what)
    if what == "access":
        return to_csv(await access_rows(50000), ["at", "email", "user_id", "action", "method", "resource", "resource_id", "sub", "status", "ip", "path"])
    emails = {u["user_id"]: u.get("email") for u in await db.users.find({}, {"user_id": 1, "email": 1}).to_list(10000)}
    rows = await db.audit.find({}, {"_id": 0}).sort("at", -1).to_list(50000)
    for r in rows:
        r["email"] = emails.get(r["actor"], r["actor"])
    if what == "audit":
        return to_csv(rows, ["at", "email", "actor", "action", "target", "meta"])
    if what != "evidence":
        raise HTTPException(404, "Not found")
    s = await get_settings()
    skills = await db.skills.find({"owner": "admin", "published_snapshot": {"$ne": None}}, {"_id": 0, "name": 1, "published_at": 1, "version": 1}).to_list(200)
    return {"generated_at": now(), "generated_by": m["email"], "app": "notaBH",
            "note": "Technical safeguards in the app. This is evidence for an assessment, not a HIPAA or SOC 2 certification.",
            "safeguards": await safeguards(s), "settings": {k: s[k] for k in DEFAULTS},
            "outside_the_app": [{"item": v, **{"done": False, "note": "", **s["checklist"].get(k, {})}} for k, v in CHECKLIST.items()],
            "administrators": [u["email"] for u in await db.users.find({"role": "admin", **IN_ENV}, {"email": 1}).to_list(100)],
            "retention_runs": await db.retention_runs.find({}, {"_id": 0}).sort("at", -1).to_list(50),
            "published_skills": skills, "recent_admin_actions": rows[:200]}
