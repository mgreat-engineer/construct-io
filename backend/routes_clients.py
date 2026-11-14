import io

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Response
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from core import (db, now, new_id, clean, worker, put_object, get_object, llm_json, age_group, slots_for, audit, APP_NAME)

router = APIRouter(prefix="/api")

DEFAULT_CHIPS = {
    "PRP": ["Coping skills", "Wellness self-management", "Budgeting", "Medication routine", "Community integration",
            "Social skills", "Housing search", "Employment readiness"],
    "Case Management": ["Benefits paperwork", "Appointment linkage", "Housing referral", "Transportation", "Crisis plan review"],
    "Therapy": ["CBT thought record", "Mindfulness", "Safety plan review", "Psychoeducation", "Family communication"],
}


class ClientIn(BaseModel):
    first_name: str
    last_name: str
    dob: str
    agency_id: str
    program: str = "PRP"
    address: str = ""
    emr_id: str = ""
    gender: str = ""


class MemoryIn(BaseModel):
    summary: str = ""
    items: list[dict] = []


class GoalsIn(BaseModel):
    goals: list[dict]


class IntakeIn(BaseModel):
    text: str = ""
    document_ids: list[str] = []


def extract_text(data: bytes, filename: str) -> str:
    ext = filename.lower().rsplit(".", 1)[-1]
    try:
        if ext == "pdf":
            from pypdf import PdfReader
            return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)[:20000]
        if ext == "docx":
            import docx
            return "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)[:20000]
        return data.decode("utf-8", "ignore")[:20000]
    except Exception:
        return ""


async def own_client(cid: str, m: dict) -> dict:
    c = await db.clients.find_one({"id": cid, "user_id": m["user_id"]}, {"_id": 0})
    if not c:
        raise HTTPException(404, "Client not found")
    return c


def chips_for(c: dict) -> list[str]:
    from_goals = [i for g in c.get("goals", []) for i in g.get("interventions", [])]
    base = DEFAULT_CHIPS.get(c.get("program"), DEFAULT_CHIPS["PRP"])
    seen, out = set(), []
    for x in from_goals + base:
        if x and x.lower() not in seen:
            seen.add(x.lower())
            out.append(x)
    return out[:14]


@router.get("/clients")
async def list_clients(m: dict = Depends(worker)):
    month = now()[:7]
    clients = await db.clients.find({"user_id": m["user_id"], "archived": {"$ne": True}}, {"_id": 0, "memory": 0}).sort("last_name", 1).to_list(1000)
    for c in clients:
        c["age_group"] = age_group(c["dob"], now()[:10])
        c["slots"] = slots_for(c["age_group"])
        c["notes_done"] = await db.notes.count_documents({"client_id": c["id"], "kind": "note", "month": month, "status": "approved"})
        s = await db.notes.find_one({"client_id": c["id"], "kind": "summary", "month": month}, {"status": 1, "text": 1})
        c["summary_status"] = s["status"] if s and (s.get("text") or s["status"] == "approved") else "not_started"
    return clients


@router.post("/clients")
async def create_client(body: ClientIn, m: dict = Depends(worker)):
    if not await db.agencies.find_one({"id": body.agency_id, "user_id": m["user_id"]}):
        raise HTTPException(422, "Choose one of your agencies")
    c = {"id": new_id(), "user_id": m["user_id"], **body.model_dump(), "memory": {"summary": "", "items": []},
         "goals": [], "created_at": now()}
    await db.clients.insert_one(c)
    await audit(m["user_id"], "client.create", c["id"])
    return clean(c)


@router.get("/clients/{cid}")
async def get_client(cid: str, m: dict = Depends(worker)):
    c = await own_client(cid, m)
    c["age_group"] = age_group(c["dob"], now()[:10])
    c["slots"] = slots_for(c["age_group"])
    c["chips"] = chips_for(c)
    c["agency"] = clean(await db.agencies.find_one({"id": c["agency_id"]}, {"emr_password_enc": 0}))
    return c


@router.put("/clients/{cid}")
async def update_client(cid: str, body: ClientIn, m: dict = Depends(worker)):
    await own_client(cid, m)
    await db.clients.update_one({"id": cid}, {"$set": body.model_dump()})
    return await get_client(cid, m)


@router.delete("/clients/{cid}")
async def archive_client(cid: str, m: dict = Depends(worker)):
    await own_client(cid, m)
    await db.clients.update_one({"id": cid}, {"$set": {"archived": True, "archived_at": now()}})
    return {"ok": True}


@router.get("/clients/{cid}/export")
async def export_client(cid: str, m: dict = Depends(worker)):
    c = await own_client(cid, m)
    await audit(m["user_id"], "client.export", cid)
    return {"exported_at": now(), "client": c,
            "notes": await db.notes.find({"client_id": cid}, {"_id": 0}).sort("service_date", 1).to_list(5000),
            "sessions": await db.sessions.find({"client_id": cid}, {"_id": 0}).sort("date", 1).to_list(5000),
            "documents": await db.documents.find({"client_id": cid, "is_deleted": False}, {"_id": 0, "text": 0, "storage_path": 0}).to_list(500)}


@router.delete("/clients/{cid}/purge")
async def purge(cid: str, m: dict = Depends(worker)):
    from compliance import purge_client
    await own_client(cid, m)
    if await db.jobs.find_one({"client_id": cid, "status": {"$in": ["queued", "running", "paused", "needs_input"]}}):
        raise HTTPException(409, "A note for this client is being entered in the EMR. Try again when it finishes.")
    removed = await purge_client(cid)
    await audit(m["user_id"], "client.purge", cid, {"reason": "worker", **removed})
    return {"ok": True, "removed": removed}


@router.put("/clients/{cid}/memory")
async def set_memory(cid: str, body: MemoryIn, m: dict = Depends(worker)):
    await own_client(cid, m)
    items = [{"id": i.get("id") or new_id(), "text": i["text"], "category": i.get("category", "general"),
              "source": i.get("source", "worker")} for i in body.items if i.get("text")]
    await db.clients.update_one({"id": cid}, {"$set": {"memory": {"summary": body.summary, "items": items, "updated_at": now()}}})
    return {"ok": True}


@router.put("/clients/{cid}/goals")
async def set_goals(cid: str, body: GoalsIn, m: dict = Depends(worker)):
    await own_client(cid, m)
    goals = [{"id": g.get("id") or new_id(), "text": g["text"], "objectives": g.get("objectives", []),
              "interventions": g.get("interventions", [])} for g in body.goals if g.get("text")]
    await db.clients.update_one({"id": cid}, {"$set": {"goals": goals}})
    return {"ok": True}


@router.post("/clients/{cid}/documents")
async def upload_document(cid: str, file: UploadFile = File(...), m: dict = Depends(worker)):
    await own_client(cid, m)
    data = await file.read()
    if len(data) > 15_000_000:
        raise HTTPException(413, "File too large (15 MB max)")
    ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else "bin"
    if ext not in ("pdf", "docx", "txt", "md"):
        raise HTTPException(422, "Upload a PDF, DOCX or TXT file")
    res = await run_in_threadpool(put_object, f"{APP_NAME}/docs/{m['user_id']}/{new_id()}.{ext}", data,
                                  file.content_type or "application/octet-stream")
    d = {"id": new_id(), "user_id": m["user_id"], "client_id": cid, "storage_path": res["path"], "filename": file.filename,
         "content_type": file.content_type, "size": len(data), "text": extract_text(data, file.filename),
         "is_deleted": False, "created_at": now()}
    await db.documents.insert_one(d)
    d.pop("_id", None)
    d.pop("text")
    return d


@router.get("/clients/{cid}/documents")
async def list_documents(cid: str, m: dict = Depends(worker)):
    return await db.documents.find({"client_id": cid, "user_id": m["user_id"], "is_deleted": False}, {"_id": 0, "text": 0}).to_list(200)


@router.get("/documents/{did}/download")
async def download_document(did: str, m: dict = Depends(worker)):
    d = await db.documents.find_one({"id": did, "user_id": m["user_id"], "is_deleted": False})
    if not d:
        raise HTTPException(404, "Not found")
    data, ct = await run_in_threadpool(get_object, d["storage_path"])
    return Response(content=data, media_type=d.get("content_type") or ct,
                    headers={"Content-Disposition": f'attachment; filename="{d["filename"]}"'})


@router.delete("/documents/{did}")
async def delete_document(did: str, m: dict = Depends(worker)):
    r = await db.documents.update_one({"id": did, "user_id": m["user_id"], "is_deleted": False}, {"$set": {"is_deleted": True}})
    if not r.matched_count:
        raise HTTPException(404, "Not found")
    return {"ok": True}


INTAKE_SYS = ("You read behavioral health intake material (assessments, IRPs, prior notes, worker descriptions) and extract what a "
              "rehabilitation worker needs to write individualized notes. Be concise and factual.")


@router.post("/clients/{cid}/intake")
async def intake(cid: str, body: IntakeIn, m: dict = Depends(worker)):
    c = await own_client(cid, m)
    docs = await db.documents.find({"id": {"$in": body.document_ids}, "user_id": m["user_id"]}, {"text": 1, "filename": 1}).to_list(20)
    material = "\n\n".join(f"[{d['filename']}]\n{d.get('text', '')[:8000]}" for d in docs)
    if not (body.text.strip() or material.strip()):
        raise HTTPException(422, "Type a few lines or upload a document")
    prompt = (f"Client: {c['first_name']} {c['last_name']}, program {c['program']}, DOB {c['dob']}.\n"
              f"Worker description:\n{body.text}\n\nDocuments:\n{material}\n\n"
              'Return {"summary": "2-3 sentence overview", "items": [{"text": "...", "category": "strength|need|preference|pattern|history|risk"}], '
              '"goals": [{"text": "goal in client-centered words", "objectives": ["measurable objective"], "interventions": ["short 2-4 word activity label"]}]}. '
              "Give 4-10 items and 1-4 goals; each goal 2-4 interventions.")
    try:
        out = await llm_json(INTAKE_SYS, prompt)
    except Exception:
        raise HTTPException(502, "Couldn't read that right now. Try again.")
    return {"summary": out.get("summary", ""), "items": out.get("items", []), "goals": out.get("goals", [])}
