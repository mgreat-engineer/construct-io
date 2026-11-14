"""Keeps each worker's cloud browser on one server when several copies of the backend run."""
import asyncio
import os
import re
import socket
import time

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response
from pymongo.errors import DuplicateKeyError

from core import db, new_id, logger

POD_ID = new_id()
ROUTED = re.compile(r"^/api/(browser/|skills/[^/]+/teach$)")
HOP = "x-notabh-hop"
ALIVE_SECS = 30
PORT = os.environ.get("NOTABH_PORT", "8001")
client = httpx.AsyncClient(timeout=httpx.Timeout(90, connect=3))


def my_addr() -> str:
    ip = os.environ.get("POD_IP")
    if not ip:
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except OSError:
            ip = "127.0.0.1"
    return f"http://{ip}:{PORT}"


ADDR = my_addr()


async def beat():
    await db.pods.update_one({"pod_id": POD_ID}, {"$set": {"pod_id": POD_ID, "addr": ADDR, "beat": time.time()}}, upsert=True)


async def beat_loop():
    while True:
        try:
            await beat()
            await db.pods.delete_many({"beat": {"$lt": time.time() - 600}})
        except Exception:
            logger.exception("pod heartbeat")
        await asyncio.sleep(8)


async def alive_ids() -> set[str]:
    return {p["pod_id"] async for p in db.pods.find({"beat": {"$gt": time.time() - ALIVE_SECS}}, {"pod_id": 1})} | {POD_ID}


async def owner(user_id: str) -> dict:
    mine = {"user_id": user_id, "pod_id": POD_ID, "addr": ADDR}
    for _ in range(3):
        doc = await db.browser_owners.find_one({"user_id": user_id}, {"_id": 0})
        if doc is None:
            try:
                await db.browser_owners.insert_one(dict(mine))
                return mine
            except DuplicateKeyError:
                continue
        if doc["pod_id"] in await alive_ids():
            return doc
        if await db.browser_owners.find_one_and_update({"user_id": user_id, "pod_id": doc["pod_id"]}, {"$set": mine}):
            return mine
    return await db.browser_owners.find_one({"user_id": user_id}, {"_id": 0}) or mine


async def release_all():
    await db.browser_owners.delete_many({"pod_id": POD_ID})
    await db.pods.delete_one({"pod_id": POD_ID})


async def route(request: Request, call_next):
    if not ROUTED.match(request.url.path) or request.method == "OPTIONS" or request.headers.get(HOP):
        return await call_next(request)
    from clerk_auth import verify_session_token
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else request.cookies.get("__session", "")
    try:
        uid = verify_session_token(token)["sub"]
        o = await owner(uid)
    except Exception:
        return await call_next(request)
    if o["pod_id"] == POD_ID:
        return await call_next(request)
    headers = {k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")}
    headers[HOP] = "1"
    try:
        r = await client.request(request.method, o["addr"] + request.url.path, params=request.query_params, headers=headers, content=await request.body())
    except httpx.HTTPError as e:
        logger.warning("could not reach the browser's server %s: %s", o["addr"], type(e).__name__)
        return JSONResponse({"detail": "Reconnecting to your cloud browser. Try again."}, status_code=421)
    keep = {k: v for k, v in r.headers.items() if k.lower() in ("content-type", "cache-control", "access-control-expose-headers") or k.lower().startswith("x-")}
    return Response(content=r.content, status_code=r.status_code, headers=keep)
