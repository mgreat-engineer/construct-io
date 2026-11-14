from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core import db, require_role, effective_role, ROLES, RANK, IN_ENV, PLANS

router = APIRouter(prefix="/api/admin")
admin = require_role("admin")


@router.get("/overview")
async def overview(m: dict = Depends(admin)):
    users = await db.users.find({**IN_ENV, "role": {"$ne": "admin"}}, {"_id": 0, "plan": 1, "plan_status": 1, "cancel_at_period_end": 1}).to_list(10000)
    active = [u for u in users if u.get("plan_status") == "active"]
    mix = {p: sum(1 for u in active if u.get("plan") == p) for p in PLANS}
    mrr = round(sum(PLANS[u["plan"]]["price"] for u in active if u.get("plan") in PLANS), 2)
    return {"workers": len(users), "paying": len(active), "plan_mix": mix, "mrr": mrr,
            "canceling": sum(1 for u in active if u.get("cancel_at_period_end"))}


@router.get("/automation")
async def automation(m: dict = Depends(admin)):
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    jobs = await db.jobs.find({"created_at": {"$gte": since}}, {"_id": 0, "status": 1, "error": 1, "test": 1, "started_at": 1, "finished_at": 1}).to_list(20000)
    by = {}
    for j in jobs:
        by[j["status"]] = by.get(j["status"], 0) + 1
    durs = [(datetime.fromisoformat(j["finished_at"]) - datetime.fromisoformat(j["started_at"])).total_seconds()
            for j in jobs if j.get("finished_at") and j.get("started_at")]
    reasons = {}
    for j in jobs:
        if j.get("error"):
            reasons[j["error"]] = reasons.get(j["error"], 0) + 1
    done = by.get("verified", 0) + by.get("failed", 0) + by.get("needs_attention", 0)
    return {"total": len(jobs), "by_status": by, "avg_seconds": round(sum(durs) / len(durs), 1) if durs else None,
            "success_rate": round(100 * by.get("verified", 0) / done, 1) if done else None,
            "top_issues": sorted([{"reason": k, "count": v} for k, v in reasons.items()], key=lambda x: -x["count"])[:6]}


@router.get("/audit")
async def audit_log(m: dict = Depends(admin)):
    rows = await db.audit.find({}, {"_id": 0}).sort("at", -1).to_list(200)
    emails = {u["user_id"]: u.get("email") for u in await db.users.find({}, {"user_id": 1, "email": 1}).to_list(10000)}
    for r in rows:
        r["actor_email"] = emails.get(r["actor"], r["actor"])
    return rows


@router.get("/users")
async def list_users(m: dict = Depends(admin)):
    people = await db.users.find(IN_ENV, {"_id": 0, "user_id": 1, "email": 1, "role": 1, "plan": 1, "plan_status": 1, "created_at": 1}).to_list(1000)
    return {"roles": [r for r in ROLES if RANK[r] <= RANK[m["role"]]],
            "users": [{**p, "role": effective_role(p.get("role"))} for p in people]}


class RoleIn(BaseModel):
    role: str


@router.patch("/users/{user_id}/role")
async def set_role(user_id: str, body: RoleIn, m: dict = Depends(admin)):
    if body.role not in ROLES or RANK[body.role] > RANK[m["role"]]:
        raise HTTPException(403, "Not allowed")
    target = await db.users.find_one({"user_id": user_id, **IN_ENV}, {"_id": 0})
    if target is None:
        raise HTTPException(404, "Not found")
    if (effective_role(target.get("role")) == "admin" and body.role != "admin"
            and await db.users.count_documents({"role": "admin", **IN_ENV}) <= 1):
        raise HTTPException(409, "Keep at least one admin")
    await db.users.update_one({"user_id": user_id}, {"$set": {"role": body.role}})
    return {"user_id": user_id, "role": body.role}
