import sys
import asyncio
import logging
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from core import db, init_storage, logger, RETIRED_ROLES, encrypt_existing, now, PUBLIC
from clerk_auth import clerk_router
import routes_account, routes_clients, routes_schedule, routes_notes, billing, demo_emr, browser, automation, routes_admin, compliance, pods, desktop

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
app = FastAPI(title="notaBH")

for r in (routes_account.router, routes_clients.router, routes_schedule.router, routes_notes.router, billing.router,
          demo_emr.router, browser.router, automation.router, routes_admin.router, compliance.router, desktop.router, clerk_router):
    app.include_router(r)


@app.get("/api/")
async def root():
    return {"app": "nota", "ok": True}


app.add_middleware(compliance.AccessLog)


@app.middleware("http")
async def learn_public_base(request, call_next):
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    if "." in host and ":" not in host and not host[0].isdigit() and request.url.path.startswith("/api/") and "https://" + host != PUBLIC["base"] \
            and request.headers.get("authorization"):
        PUBLIC["base"] = "https://" + host
        await db.settings.update_one({"key": "public_base"}, {"$set": {"value": PUBLIC["base"]}}, upsert=True)
    return await call_next(request)
app.add_middleware(CORSMiddleware, allow_credentials=True, allow_origin_regex=".*", allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["X-Page-Url", "X-Busy"])


@app.on_event("startup")
async def startup():
    for old, new in RETIRED_ROLES.items():
        await db.users.update_many({"role": old}, {"$set": {"role": new}})
    await db.clients.create_index("user_id")
    await db.notes.create_index([("user_id", 1), ("client_id", 1)])
    await db.sessions.create_index([("user_id", 1), ("date", 1)])
    await db.jobs.create_index([("status", 1), ("user_id", 1)])
    await db.access_log.create_index([("at", -1)])
    await db.access_log.create_index([("resource_id", 1), ("at", -1)])
    await db.clients.update_many({"archived": True, "archived_at": None}, {"$set": {"archived_at": now()}})
    n = await encrypt_existing()
    if n:
        logger.info(f"Encrypted {n} existing records")
    await automation.seed_skills()
    try:
        await run_in_threadpool(init_storage)
    except Exception as e:
        logger.error(f"Storage init failed: {e}")

    async def stripe_setup():
        try:
            await billing.ensure_portal()
        except Exception as e:
            logger.error(f"Stripe setup failed: {e}")
    asyncio.create_task(stripe_setup())
    await db.browser_owners.create_index("user_id", unique=True)
    await db.browser_sessions.create_index("user_id", unique=True)
    PUBLIC["base"] = (await db.settings.find_one({"key": "public_base"}) or {}).get("value", "")
    await pods.beat()
    app.state.beat = asyncio.create_task(pods.beat_loop())
    app.state.queue = asyncio.create_task(automation.queue_loop())
    app.state.reap = asyncio.create_task(browser.manager.reap_loop())


@app.on_event("shutdown")
async def shutdown():
    await browser.manager.close_all()
    await pods.release_all()
