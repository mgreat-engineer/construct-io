import base64
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from core import (NOTE_LIMIT, db, now, new_id, clean, current_member, worker, pro, is_pro, encrypt, put_object, audit,
                  DEMO_EMR_KEY, demo_base, APP_NAME, EMRS)

router = APIRouter(prefix="/api")


class AgencyIn(BaseModel):
    name: str
    program_type: str = "PRP"
    emr_system: str = "nota_demo"
    emr_name: str | None = None
    emr_url: str | None = None


class EmrLoginIn(BaseModel):
    username: str
    password: str


class SignatureIn(BaseModel):
    data_url: str


class PrefsIn(BaseModel):
    theme: str | None = None
    name: str | None = None
    batch_clients: list[str] | None = None


def emr_key_of(a: dict) -> str:
    if a.get("emr_system") == "insync":
        return "insynchcs.com"  # every practice has its own address; one skill serves them all
    return DEMO_EMR_KEY if a.get("emr_system") == "nota_demo" else (urlparse(a.get("emr_url") or "").netloc or "unknown")


def check_emr_url(body: "AgencyIn"):
    if body.emr_system == "nota_demo":
        return
    if body.emr_system in EMRS and EMRS[body.emr_system][1]:
        body.emr_name, body.emr_url = EMRS[body.emr_system]
        return
    if body.emr_system == "insync":
        body.emr_name = "InSync"
        if not (urlparse(body.emr_url or "").hostname or "").endswith(".insynchcs.com"):
            raise HTTPException(422, "Enter your practice's InSync address, like https://yourpractice.insynchcs.com")
    elif body.emr_system != "other":
        raise HTTPException(422, "Choose an EMR from the list")
    import ipaddress
    import socket
    u = urlparse(body.emr_url or "")
    if u.scheme != "https" or not u.hostname:
        raise HTTPException(422, "Enter the EMR login address (https://...)")
    try:
        ips = {i[4][0] for i in socket.getaddrinfo(u.hostname, None)}
    except socket.gaierror:
        raise HTTPException(422, "That EMR address can't be reached")
    if any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise HTTPException(422, "That EMR address isn't allowed")


def public_agency(a: dict) -> dict:
    a = clean(dict(a))
    a.pop("emr_password_enc", None)
    a["emr_key"] = emr_key_of(a)
    a["emr_login_url"] = demo_base() + "/login" if a.get("emr_system") == "nota_demo" else a.get("emr_url")
    return a


async def verified_emr(emr_key: str, user_id: str) -> bool:
    q = {"emr_key": emr_key, "kind": "entry", "$or": [{"owner": "admin", "published_snapshot": {"$ne": None}}, {"owner": user_id, "last_test_passed": True}]}
    return await db.skills.find_one(q) is not None


@router.get("/me")
async def me(m: dict = Depends(current_member)):
    agencies = [public_agency(a) for a in await db.agencies.find({"user_id": m["user_id"]}).to_list(50)]
    for a in agencies:
        a["verified"] = await verified_emr(a["emr_key"], m["user_id"])
    month = now()[:7]
    used = await db.ai_usage.count_documents({"user_id": m["user_id"], "month": month})
    from compliance import get_settings
    return {**{k: v for k, v in m.items() if k not in ("signature_path",)}, "is_pro": is_pro(m),
            "idle_minutes": (await get_settings())["idle_minutes"],
            "has_signature": bool(m.get("signature_path")), "agencies": agencies, "notes_used": used, "note_limit": NOTE_LIMIT}


@router.patch("/me")
async def update_prefs(body: PrefsIn, m: dict = Depends(current_member)):
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    if upd:
        await db.users.update_one({"user_id": m["user_id"]}, {"$set": upd})
    return {"ok": True}


@router.post("/me/onboarded")
async def finish_onboarding(m: dict = Depends(worker)):
    await db.users.update_one({"user_id": m["user_id"]}, {"$set": {"onboarded": True}})
    return {"ok": True}


@router.post("/me/idle-signout")
async def idle_signout(m: dict = Depends(current_member)):
    await audit(m["user_id"], "session.idle_signout")
    return {"ok": True}


@router.get("/emrs")
async def list_emrs():
    return [{"key": k, "name": n, "url": u, "emr_key": "insynchcs.com" if k == "insync" else urlparse(u or "").netloc} for k, (n, u) in EMRS.items()]


@router.get("/agencies")
async def list_agencies(m: dict = Depends(worker)):
    return [public_agency(a) for a in await db.agencies.find({"user_id": m["user_id"]}).to_list(50)]


@router.post("/agencies")
async def create_agency(body: AgencyIn, m: dict = Depends(worker)):
    count = await db.agencies.count_documents({"user_id": m["user_id"]})
    cap = 3 if is_pro(m) else 10
    if count >= cap:
        raise HTTPException(409, f"Up to {cap} agency workspaces on your plan")
    check_emr_url(body)
    a = {"id": new_id(), "user_id": m["user_id"], **body.model_dump(), "emr_connected": False, "created_at": now()}
    if body.emr_system == "nota_demo":
        a["emr_name"] = "notaBH Demo EMR"
    await db.agencies.insert_one(a)
    await audit(m["user_id"], "agency.create", a["id"])
    return public_agency(a)


@router.put("/agencies/{aid}")
async def update_agency(aid: str, body: AgencyIn, m: dict = Depends(worker)):
    check_emr_url(body)
    upd = body.model_dump()
    if body.emr_system == "nota_demo":
        upd.update(emr_name="notaBH Demo EMR", emr_url=None)
    r = await db.agencies.update_one({"id": aid, "user_id": m["user_id"]}, {"$set": upd})
    if not r.matched_count:
        raise HTTPException(404, "Not found")
    return public_agency(await db.agencies.find_one({"id": aid}))


class WritingIn(BaseModel):
    note: str = ""
    summary: str = ""


@router.put("/agencies/{aid}/writing")
async def teach_writing(aid: str, body: WritingIn, m: dict = Depends(worker)):
    """The worker teaches, in plain words, how notes for this agency are written."""
    r = await db.agencies.update_one({"id": aid, "user_id": m["user_id"]},
                                     {"$set": {"writing": {"note": body.note.strip()[:6000], "summary": body.summary.strip()[:6000], "updated_at": now()}}})
    if not r.matched_count:
        raise HTTPException(404, "Not found")
    await audit(m["user_id"], "agency.writing", aid)
    return public_agency(await db.agencies.find_one({"id": aid}))


class TryIn(BaseModel):
    kind: str = "note"
    prompt: str = ""


@router.post("/agencies/{aid}/writing/try")
async def try_writing(aid: str, body: TryIn, m: dict = Depends(worker)):
    """Writes a sample from the prompt, about a made-up client, so the worker can see the result before relying on it."""
    from routes_notes import NOTE_SYS, DEFAULT_NOTE_FMT, DEFAULT_SUMMARY_FMT
    from core import llm_text
    a = await db.agencies.find_one({"id": aid, "user_id": m["user_id"]})
    if not a:
        raise HTTPException(404, "Not found")
    summary = body.kind == "summary"
    fmt = body.prompt.strip()[:6000] or (DEFAULT_SUMMARY_FMT if summary else DEFAULT_NOTE_FMT)
    system = NOTE_SYS.format(program=a.get("program_type") or "PRP", agency=a["name"], doc="monthly summary" if summary else "progress note", fmt=fmt, style="")
    sample = ("CLIENT: Sample Client (adult), made up for this preview.\nGOALS:\n- Manage anxiety with coping skills | objectives: use two grounding techniques weekly\n"
              "- Keep a daily routine | objectives: attend appointments on time\n" +
              ("MONTH: this month. Four sessions were held on coping skills, routines and community outings."
               if summary else "THIS SESSION: today, 10:00–11:00 (60 min), location home.\nWORKER INPUT: activities tapped: coping skills, budgeting; words: went well"))
    try:
        return {"text": await llm_text(system, sample)}
    except Exception:
        raise HTTPException(502, "Couldn't write a sample just now. Try again.")


@router.delete("/agencies/{aid}")
async def delete_agency(aid: str, m: dict = Depends(worker)):
    if await db.clients.count_documents({"agency_id": aid, "user_id": m["user_id"]}):
        raise HTTPException(409, "This agency still has clients. Remove them, or move them to another agency, then delete it.")
    r = await db.agencies.delete_one({"id": aid, "user_id": m["user_id"]})
    if not r.deleted_count:
        raise HTTPException(404, "Not found")
    await audit(m["user_id"], "agency.delete", aid)
    return {"ok": True}


@router.put("/agencies/{aid}/emr-login")
async def save_emr_login(aid: str, body: EmrLoginIn, m: dict = Depends(pro)):
    a = await db.agencies.find_one({"id": aid, "user_id": m["user_id"]})
    if not a:
        raise HTTPException(404, "Not found")
    await db.agencies.update_one({"id": aid}, {"$set": {"emr_username": body.username, "emr_password_enc": encrypt(body.password),
                                                         "emr_connected": True, "emr_saved_at": now()}})
    if a.get("emr_system") == "nota_demo":
        import hashlib
        await db.demo_emr_tenants.update_one(
            {"username": body.username.lower()},
            {"$set": {"username": body.username.lower(), "pw": hashlib.sha256(body.password.encode()).hexdigest(), "user_id": m["user_id"]},
             "$setOnInsert": {"mfa": False}}, upsert=True)
    await audit(m["user_id"], "emr_login.save", aid)
    return {"ok": True}


@router.put("/me/signature")
async def save_signature(body: SignatureIn, m: dict = Depends(worker)):
    if not body.data_url.startswith("data:image/png;base64,"):
        raise HTTPException(422, "Signature must be a PNG image")
    raw = base64.b64decode(body.data_url.split(",", 1)[1])
    if len(raw) > 2_000_000:
        raise HTTPException(413, "Signature image too large")
    res = await run_in_threadpool(put_object, f"{APP_NAME}/signatures/{m['user_id']}/{new_id()}.png", raw, "image/png")
    await db.users.update_one({"user_id": m["user_id"]}, {"$set": {"signature_path": res["path"], "signature_at": now()}})
    await audit(m["user_id"], "signature.save")
    return {"ok": True}


@router.get("/me/signature")
async def get_signature(m: dict = Depends(worker)):
    from core import get_object
    if not m.get("signature_path"):
        raise HTTPException(404, "No signature")
    data, _ = await run_in_threadpool(get_object, m["signature_path"])
    return {"data_url": "data:image/png;base64," + base64.b64encode(data).decode()}
