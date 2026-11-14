import os
import re
import json
import uuid
import logging
from datetime import datetime, timezone, date
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument
from starlette.concurrency import run_in_threadpool

from clerk_auth import require_user

logger = logging.getLogger("nota")
mongo = AsyncIOMotorClient(os.environ["MONGO_URL"])
db = mongo[os.environ["DB_NAME"]]
fernet = Fernet(os.environ["EMR_ENCRYPTION_KEY"].encode())
LLM_KEY = os.environ.get("EMERGENT_LLM_KEY")
MODEL = ("openai", "gpt-6-luna")
DEMO_EMR_KEY = "nota-demo"
DEMO_EMR_BASE = "http://localhost:8001/api/demo-emr"
NOTE_LIMIT = 500
PLANS = {"starter": {"name": "Starter", "price": 50.98, "lookup": "nota_starter_monthly"},
         "pro": {"name": "Pro", "price": 99.88, "lookup": "nota_pro_monthly"}}


def now():
    return datetime.now(timezone.utc).isoformat()


def new_id():
    return str(uuid.uuid4())


def clean(doc):
    if doc:
        doc.pop("_id", None)
    return doc


def encrypt(s: str) -> str:
    return fernet.encrypt(s.encode()).decode()


def decrypt(s: str) -> str:
    return fernet.decrypt(s.encode()).decode()


def age_on(dob: str, on: str) -> int:
    b, d = date.fromisoformat(dob), date.fromisoformat(on)
    return d.year - b.year - ((d.month, d.day) < (b.month, b.day))


def age_group(dob: str, on: str) -> str:
    return "adult" if age_on(dob, on) >= 18 else "minor"


def slots_for(group: str) -> int:
    return 6 if group == "adult" else 3


async def audit(actor: str, action: str, target: str = "", meta: dict | None = None):
    await db.audit.insert_one({"id": new_id(), "actor": actor, "action": action, "target": target,
                               "meta": meta or {}, "at": now()})


# ---------- roles / members ----------
ROLES = ["admin", "member"]
DEFAULT_ROLE = "member"
RETIRED_ROLES = {}
RANK = {r: len(ROLES) - i for i, r in enumerate(ROLES)}
ENV = "live" if os.environ.get("CLERK_PUBLISHABLE_KEY", "").startswith("pk_live_") else "preview"
IN_ENV = {"env": {"$in": [ENV, None]}}


def effective_role(role) -> str:
    role = RETIRED_ROLES.get(role, role)
    return role if role in ROLES else DEFAULT_ROLE


def _clerk_user(user_id: str) -> dict:
    r = requests.get(f"https://api.clerk.com/v1/users/{user_id}", timeout=10,
                     headers={"Authorization": f"Bearer {os.environ['CLERK_SECRET_KEY']}", "User-Agent": "emergent-app"})
    r.raise_for_status()
    return r.json()


async def current_member(user: dict = Depends(require_user)) -> dict:
    uid = user["user_id"]
    member = await db.users.find_one({"user_id": uid}, {"_id": 0})
    if member is None or not member.get("role"):
        cu = await run_in_threadpool(_clerk_user, uid)
        admins = {e.strip().lower() for e in os.environ.get("ADMIN_EMAIL", "").split(",") if e.strip()}
        emails = cu.get("email_addresses", [])
        is_admin = any(e["email_address"].lower() in admins and (e.get("verification") or {}).get("status") == "verified" for e in emails)
        primary = next((e["email_address"] for e in emails if e["id"] == cu.get("primary_email_address_id")),
                       emails[0]["email_address"] if emails else "")
        role = "admin" if is_admin else DEFAULT_ROLE
        await db.users.update_one({"user_id": uid, "role": {"$in": [None, ""]}}, {"$set": {"role": role}})
        member = await db.users.find_one_and_update(
            {"user_id": uid},
            {"$setOnInsert": {"user_id": uid, "role": role, "email": primary,
                              "name": " ".join(filter(None, [cu.get("first_name"), cu.get("last_name")])),
                              "plan": None, "plan_status": "none", "onboarded": False, "created_at": now()}},
            upsert=True, projection={"_id": 0}, return_document=ReturnDocument.AFTER)
    if member.get("env") != ENV:
        await db.users.update_one({"user_id": uid}, {"$set": {"env": ENV}})
    return {**member, "env": ENV, "role": effective_role(member["role"])}


def require_role(*roles: str):
    async def check(member: dict = Depends(current_member)) -> dict:
        if member["role"] not in roles:
            raise HTTPException(status_code=403, detail="Not allowed")
        return member
    return check


def is_pro(m: dict) -> bool:
    return m["role"] == "admin" or (m.get("plan") == "pro" and m.get("plan_status") == "active")


async def worker(m: dict = Depends(current_member)) -> dict:
    if m["role"] != "admin" and m.get("plan_status") != "active":
        raise HTTPException(status_code=402, detail="Choose a plan to continue")
    return m


async def pro(m: dict = Depends(worker)) -> dict:
    if not is_pro(m):
        raise HTTPException(status_code=403, detail="Available on Pro")
    return m


# ---------- LLM ----------
def _chat(system: str):
    from emergentintegrations.llm.chat import LlmChat
    return LlmChat(api_key=LLM_KEY, session_id=new_id(), system_message=system).with_model(*MODEL)


async def llm_text(system: str, prompt: str) -> str:
    from emergentintegrations.llm.chat import UserMessage
    return (await _chat(system).send_message(UserMessage(text=prompt))).strip()


async def llm_stream(system: str, prompt: str):
    from emergentintegrations.llm.chat import UserMessage, TextDelta, StreamDone
    async for ev in _chat(system).stream_message(UserMessage(text=prompt)):
        if isinstance(ev, TextDelta):
            yield ev.content
        elif isinstance(ev, StreamDone):
            break


async def llm_json(system: str, prompt: str):
    raw = await llm_text(system + "\nRespond with valid JSON only, no prose, no code fences.", prompt)
    m = re.search(r"(\{.*\}|\[.*\])", raw, re.S)
    return json.loads(m.group(1) if m else raw)


# ---------- object storage ----------
STORAGE_BASE = (os.environ.get("INTEGRATION_PROXY_URL") or "").strip() or "https://integrations.emergentagent.com"
STORAGE_URL = STORAGE_BASE.rstrip("/") + "/objstore/api/v1/storage"
APP_NAME = "nota"
_storage_key = None


def init_storage(force: bool = False):
    global _storage_key
    if _storage_key and not force:
        return _storage_key
    r = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": LLM_KEY}, timeout=30)
    r.raise_for_status()
    _storage_key = r.json()["storage_key"]
    return _storage_key


def put_object(path: str, data: bytes, content_type: str) -> dict:
    r = requests.put(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": init_storage(), "Content-Type": content_type},
                     data=data, timeout=120)
    if r.status_code == 404:
        r = requests.put(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": init_storage(True), "Content-Type": content_type},
                         data=data, timeout=120)
    r.raise_for_status()
    return r.json()


def get_object(path: str):
    r = requests.get(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": init_storage()}, timeout=60)
    r.raise_for_status()
    return r.content, r.headers.get("Content-Type", "application/octet-stream")
