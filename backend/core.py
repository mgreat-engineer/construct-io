import os
import re
import asyncio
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
fernet = Fernet(os.environ["EMR_ENCRYPTION_KEY"].encode())
ENC = "enc:"
ENC_FIELDS = {"clients": (["first_name", "last_name", "dob", "address", "emr_id", "gender", "memory", "goals"], None),
              "notes": (["text", "input_text", "address"], ("versions", "text")),
              "documents": (["text", "filename"], None),
              "sessions": (["address"], None),
              "assistant_msgs": (["text"], None)}


def enc_val(v):
    return v if v is None or v == "" else ENC + fernet.encrypt(json.dumps(v).encode()).decode()


def dec_val(v):
    if isinstance(v, str) and v.startswith(ENC):
        try:
            return json.loads(fernet.decrypt(v[len(ENC):].encode()))
        except Exception:
            return v
    return v


class EncCursor:
    def __init__(self, cur, coll):
        self.cur, self.coll, self.pysort = cur, coll, None

    def sort(self, key, direction=None):
        if isinstance(key, str) and key in self.coll.fields:
            self.pysort = (key, direction or 1)
        else:
            self.cur = self.cur.sort(key) if direction is None else self.cur.sort(key, direction)
        return self

    def limit(self, n):
        self.cur = self.cur.limit(n)
        return self

    async def to_list(self, n=None):
        if not self.pysort:
            return [self.coll.dec(d) for d in await self.cur.to_list(n)]
        rows = [self.coll.dec(d) for d in await self.cur.to_list(None)]
        rows.sort(key=lambda d: str(d.get(self.pysort[0]) or "").lower(), reverse=self.pysort[1] == -1)
        return rows[:n] if n else rows

    async def __aiter__(self):
        async for d in self.cur:
            yield self.coll.dec(d)


class EncCollection:
    """Encrypts the listed fields on write and decrypts them on read."""

    def __init__(self, raw, fields, nested):
        self.raw, self.fields, self.nested = raw, set(fields), nested

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def _items(self, items, fn):
        sub = self.nested[1]
        return [{**x, sub: fn(x.get(sub))} if isinstance(x, dict) else x for x in items]

    def enc(self, d):
        out = dict(d)
        for k in self.fields & out.keys():
            out[k] = enc_val(out[k])
        if self.nested and isinstance(out.get(self.nested[0]), list):
            out[self.nested[0]] = self._items(out[self.nested[0]], enc_val)
        return out

    def dec(self, d):
        if not d:
            return d
        for k in self.fields & d.keys():
            d[k] = dec_val(d[k])
        if self.nested and isinstance(d.get(self.nested[0]), list):
            d[self.nested[0]] = self._items(d[self.nested[0]], dec_val)
        return d

    def enc_update(self, upd):
        out = {}
        for op, body in upd.items():
            if op in ("$set", "$push", "$setOnInsert"):
                nb = {}
                for k, v in body.items():
                    if k in self.fields:
                        v = enc_val(v)
                    elif self.nested and k == self.nested[0]:
                        v = self._items(v, enc_val) if isinstance(v, list) else self._items([v], enc_val)[0]
                    elif self.nested and re.fullmatch(rf"{self.nested[0]}\.\d+\.{self.nested[1]}", k):
                        v = enc_val(v)
                    nb[k] = v
                body = nb
            out[op] = body
        return out

    async def find_one(self, *a, **k):
        return self.dec(await self.raw.find_one(*a, **k))

    def find(self, *a, **k):
        return EncCursor(self.raw.find(*a, **k), self)

    async def insert_one(self, doc):
        e = self.enc(doc)
        r = await self.raw.insert_one(e)
        doc["_id"] = e["_id"]
        return r

    async def update_one(self, q, upd, **k):
        return await self.raw.update_one(q, self.enc_update(upd), **k)

    async def update_many(self, q, upd, **k):
        return await self.raw.update_many(q, self.enc_update(upd), **k)


class DB:
    def __init__(self, raw):
        self.raw = raw
        self.enc = {n: EncCollection(raw[n], f, nested) for n, (f, nested) in ENC_FIELDS.items()}

    def __getattr__(self, name):
        return self.enc.get(name) or getattr(self.raw, name)


db = DB(mongo[os.environ["DB_NAME"]])


async def encrypt_existing() -> int:
    done = 0
    plain = lambda v: v not in (None, "") and not (isinstance(v, str) and v.startswith(ENC))  # noqa: E731
    for name, (fields, nested) in ENC_FIELDS.items():
        col = db.raw[name]
        async for d in col.find({}):
            upd = {k: enc_val(d[k]) for k in fields if plain(d.get(k))}
            if nested and any(isinstance(x, dict) and plain(x.get(nested[1])) for x in d.get(nested[0]) or []):
                upd[nested[0]] = [{**x, nested[1]: enc_val(x.get(nested[1])) if plain(x.get(nested[1])) else x.get(nested[1])} for x in d[nested[0]]]
            if upd:
                await col.update_one({"_id": d["_id"]}, {"$set": upd})
                done += 1
    return done


LLM_KEY = os.environ.get("EMERGENT_LLM_KEY")
MODEL = ("openai", "gpt-6-luna")
DEMO_EMR_KEY = "nota-demo"
PUBLIC = {"base": ""}


def demo_base() -> str:
    return PUBLIC["base"] + "/api/demo-emr"


def is_demo(url: str) -> bool:
    return bool(PUBLIC["base"]) and url.startswith(demo_base())
EMRS = {
    "icanotes_classic": ("ICANotes Classic", "https://ehr.icanotes.com/"),
    "icanotes_plus": ("ICANotes+", "https://app.icanotes.com/landing"),
    "carecloud": ("CareCloud", "https://community.carecloud.com/"),
    "airfistuus": ("Airfistuus", "https://airfistuus.com/login"),
    "crediblebh": ("Credible BH", "https://login.crediblebh.com/"),
    "insync": ("InSync", None),  # every practice has its own address, e.g. https://yourpractice.insynchcs.com
}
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
    # Client details go to OpenAI under the owner's own key (covered by their BAA) whenever that key is set.
    return LlmChat(api_key=os.environ.get("OPENAI_API_KEY") or LLM_KEY, session_id=new_id(), system_message=system).with_model(*MODEL)


async def llm_retry(ask, tries: int = 3) -> str:
    """The model now and then times out, is briefly overloaded or returns nothing; ask again before giving up."""
    err = None
    for i in range(tries):
        try:
            out = await asyncio.wait_for(ask(), timeout=150)
            if out and out.strip():
                return out.strip()
            err = ValueError("The model returned nothing")
        except HTTPException:
            raise
        except Exception as e:
            err = e
        logger.warning("LLM call failed (%s), try %s of %s", str(err)[:160], i + 1, tries)
        if i < tries - 1:
            await asyncio.sleep(2 * (i + 1))
    raise err


async def llm_text(system: str, prompt: str, tries: int = 3) -> str:
    from emergentintegrations.llm.chat import UserMessage
    return await llm_retry(lambda: _chat(system).send_message(UserMessage(text=prompt)), tries)


async def emr_tips(site: str) -> list[str]:
    """What the administrator taught about an EMR. Workers' own remarks are never used to work the EMR."""
    if not site:
        return []
    ids = [u["user_id"] async for u in db.users.find({"role": "admin"}, {"user_id": 1})]
    return [f["text"] for f in await db.emr_knowledge.find({"user_id": {"$in": ids}, "site": site}).sort("at", 1).to_list(40)]


async def llm_stream(system: str, prompt: str):
    from emergentintegrations.llm.chat import UserMessage, TextDelta, StreamDone
    async for ev in _chat(system).stream_message(UserMessage(text=prompt)):
        if isinstance(ev, TextDelta):
            yield ev.content
        elif isinstance(ev, StreamDone):
            break


async def llm_json(system: str, prompt: str):
    # The model now and then returns nothing or broken JSON; ask once more before giving up.
    for attempt in (1, 2, 3):
        raw = await llm_text(system + "\nRespond with valid JSON only, no prose, no code fences.", prompt, 2)
        m = re.search(r"(\{.*\}|\[.*\])", raw, re.S)
        try:
            return json.loads(m.group(1) if m else raw)
        except ValueError:
            if attempt == 3:
                raise
            logger.warning("LLM returned no usable JSON, retrying")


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
