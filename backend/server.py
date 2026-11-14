import sys
import asyncio
import logging
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from core import db, init_storage, logger, RETIRED_ROLES, encrypt_existing, now
from clerk_auth import clerk_router
import routes_account, routes_clients, routes_schedule, routes_notes, billing, demo_emr, browser, automation, routes_admin, compliance, pods

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
app = FastAPI(title="notaBH")

for r in (routes_account.router, routes_clients.router, routes_schedule.router, routes_notes.router, billing.router,
          demo_emr.router, browser.router, automation.router, routes_admin.router, compliance.router, clerk_router):
    app.include_router(r)


@app.get("/api/")
async def root():
    return {"app": "nota", "ok": True}


app.add_middleware(compliance.AccessLog)
app.middleware("http")(pods.route)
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
    if not browser.manager.find_exe():
        browser.manager.installing = asyncio.create_task(browser.manager.install())
    await pods.beat()
    app.state.beat = asyncio.create_task(pods.beat_loop())
    app.state.queue = asyncio.create_task(automation.queue_loop())
    app.state.warm = asyncio.create_task(browser.manager.warm())
    app.state.reap = asyncio.create_task(browser.manager.reap_loop())


@app.on_event("shutdown")
async def shutdown():
    for uid in list(browser.manager.sessions):
        await browser.manager.close(uid)
    await pods.release_all()
