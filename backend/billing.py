import os
from datetime import datetime, timezone

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from core import db, now, current_member, audit, logger, PLANS

stripe.api_key = os.environ.get("STRIPE_SECRET_KEY") or "sk_test_emergent"
WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
TAX_MODE = "full"
router = APIRouter(prefix="/api")
LOOKUP_TO_PLAN = {v["lookup"]: k for k, v in PLANS.items()}

CATALOG = [
    {"id": "nota_starter", "name": "notaBH Starter", "lookup": "nota_starter_monthly", "amount": 5098},
    {"id": "nota_pro", "name": "notaBH Pro", "lookup": "nota_pro_monthly", "amount": 9988},
]


def setup_catalog() -> dict:
    prods = {p.to_dict().get("metadata", {}).get("emergent_product_id"): p for p in stripe.Product.list(active=True, limit=100).auto_paging_iter()}
    pairs = []
    for e in CATALOG:
        prod = prods.get(e["id"]) or stripe.Product.create(name=e["name"], tax_code="txcd_10103001",
                                                            metadata={"managed_by": "emergent", "emergent_product_id": e["id"]})
        ex = stripe.Price.list(lookup_keys=[e["lookup"]], active=True, limit=1).data
        if ex and ex[0].unit_amount != e["amount"]:
            stripe.Price.modify(ex[0].id, active=False)
            ex = []
        price = ex[0] if ex else stripe.Price.create(product=prod.id, unit_amount=e["amount"], currency="usd", lookup_key=e["lookup"],
                                                      transfer_lookup_key=True, recurring={"interval": "month"})
        pairs.append({"product": prod.id, "prices": [price.id]})
    return {"pairs": pairs}


async def ensure_portal():
    s = await db.settings.find_one({"key": "stripe_portal"})
    if s:
        return s["config_id"]
    cat = await run_in_threadpool(setup_catalog)
    cfg = await run_in_threadpool(lambda: stripe.billing_portal.Configuration.create(
        business_profile={"headline": "Manage your notaBH plan"},
        features={"subscription_update": {"enabled": True, "default_allowed_updates": ["price"], "proration_behavior": "create_prorations",
                                          "products": cat["pairs"]},
                  "subscription_cancel": {"enabled": True, "mode": "at_period_end"},
                  "payment_method_update": {"enabled": True}, "invoice_history": {"enabled": True}}))
    await db.settings.insert_one({"key": "stripe_portal", "config_id": cfg.id, "at": now()})
    return cfg.id


def _sub_state(customer_id: str):
    subs = stripe.Subscription.list(customer=customer_id, status="all", limit=10).data
    live = [s for s in subs if s.status in ("active", "trialing", "past_due")]
    if not live:
        return None
    s = live[0]
    item = s["items"]["data"][0]
    lk = item["price"].get("lookup_key")
    return {"plan": LOOKUP_TO_PLAN.get(lk, "starter"), "plan_status": "active", "stripe_subscription_id": s.id,
            "cancel_at_period_end": bool(s.get("cancel_at_period_end")),
            "period_end": datetime.fromtimestamp(item.get("current_period_end") or s.get("current_period_end") or 0, timezone.utc).isoformat()}


async def sync_user(user_id: str):
    u = await db.users.find_one({"user_id": user_id})
    if not u or not u.get("stripe_customer_id"):
        return u
    st = await run_in_threadpool(_sub_state, u["stripe_customer_id"])
    upd = st or {"plan_status": "inactive"}
    if st is None and u.get("plan_status") != "active":
        upd = {}
    if upd:
        await db.users.update_one({"user_id": user_id}, {"$set": upd})
    return await db.users.find_one({"user_id": user_id}, {"_id": 0})


class CheckoutIn(BaseModel):
    plan: str
    origin_url: str


@router.post("/billing/checkout")
async def checkout(body: CheckoutIn, m: dict = Depends(current_member)):
    if body.plan not in PLANS:
        raise HTTPException(422, "Pro+ is coming soon")
    if m.get("plan_status") == "active":
        raise HTTPException(409, "You already have a plan. Change it from Billing.")
    await ensure_portal()
    cid = m.get("stripe_customer_id")
    if not cid:
        cust = await run_in_threadpool(lambda: stripe.Customer.create(email=m.get("email") or None, metadata={"user_id": m["user_id"]}))
        cid = cust.id
        await db.users.update_one({"user_id": m["user_id"]}, {"$set": {"stripe_customer_id": cid}})
    price = (await run_in_threadpool(lambda: stripe.Price.list(lookup_keys=[PLANS[body.plan]["lookup"]], active=True, limit=1))).data[0]
    kw = dict(line_items=[{"price": price.id, "quantity": 1}], mode="subscription", customer=cid,
              success_url=f"{body.origin_url}/payment/success?session_id={{CHECKOUT_SESSION_ID}}",
              cancel_url=f"{body.origin_url}/payment/cancel", metadata={"user_id": m["user_id"], "plan": body.plan},
              subscription_data={"metadata": {"user_id": m["user_id"]}})

    def create():
        try:
            return stripe.checkout.Session.create(**kw, managed_payments={"enabled": True})
        except stripe.error.InvalidRequestError as e:
            logger.info(f"managed payments unavailable: {e.user_message}")
        try:
            return stripe.checkout.Session.create(**kw, automatic_tax={"enabled": True}, billing_address_collection="required",
                                                  customer_update={"address": "auto", "name": "auto"})
        except stripe.error.InvalidRequestError:
            return stripe.checkout.Session.create(**kw)

    session = await run_in_threadpool(create)
    await db.payment_transactions.insert_one({"session_id": session.id, "user_id": m["user_id"], "plan": body.plan,
                                              "amount": PLANS[body.plan]["price"], "currency": "usd", "status": "initiated",
                                              "payment_status": "pending", "created_at": now(), "updated_at": now()})
    return {"checkout_url": session.url, "session_id": session.id}


async def _mark_paid(session_id: str, sub_id=None):
    r = await db.payment_transactions.find_one_and_update({"session_id": session_id, "payment_status": {"$ne": "paid"}},
                                                         {"$set": {"status": "completed", "payment_status": "paid",
                                                                   "stripe_subscription_id": sub_id, "updated_at": now()}})
    rec = await db.payment_transactions.find_one({"session_id": session_id})
    if rec:
        await sync_user(rec["user_id"])
        if r:
            await audit(rec["user_id"], "billing.subscribed", rec.get("plan"))


@router.get("/payments/status/{session_id}")
async def payment_status(session_id: str):
    rec = await db.payment_transactions.find_one({"session_id": session_id})
    if not rec:
        raise HTTPException(404, "Transaction not found")
    if rec.get("payment_status") != "paid":
        try:
            s = await run_in_threadpool(stripe.checkout.Session.retrieve, session_id)
            if s.payment_status == "paid" or s.status == "complete":
                await _mark_paid(session_id, s.subscription)
                rec = await db.payment_transactions.find_one({"session_id": session_id})
        except stripe.error.StripeError:
            pass
    return {"session_id": rec["session_id"], "status": rec["status"], "payment_status": rec["payment_status"]}


@router.post("/billing/portal")
async def portal(body: dict, m: dict = Depends(current_member)):
    if not m.get("stripe_customer_id"):
        raise HTTPException(404, "No billing account yet")
    cfg = await ensure_portal()
    s = await run_in_threadpool(lambda: stripe.billing_portal.Session.create(customer=m["stripe_customer_id"], configuration=cfg,
                                                                             return_url=f"{body.get('origin_url', '')}/settings?tab=billing&sync=1"))
    return {"url": s.url}


@router.get("/billing/invoices")
async def invoices(m: dict = Depends(current_member)):
    if not m.get("stripe_customer_id"):
        return []
    try:
        data = (await run_in_threadpool(lambda: stripe.Invoice.list(customer=m["stripe_customer_id"], limit=24))).data
    except Exception:
        logger.exception("invoice list failed")
        raise HTTPException(502, "Couldn't load invoices just now. Try again.")
    return [{"id": i.id, "number": i.get("number") or "", "date": datetime.fromtimestamp(i["created"], timezone.utc).isoformat(), "status": i.get("status") or "",
             "amount": (i.get("amount_paid") if i.get("status") == "paid" else i.get("amount_due") or 0) / 100, "currency": (i.get("currency") or "usd").upper(),
             "pdf": i.get("invoice_pdf") or "", "url": i.get("hosted_invoice_url") or ""}
            for i in data if i.get("status") in ("paid", "open", "uncollectible", "void")]


@router.post("/billing/sync")
async def billing_sync(m: dict = Depends(current_member)):
    u = await sync_user(m["user_id"]) or m
    return {k: u.get(k) for k in ("plan", "plan_status", "cancel_at_period_end", "period_end")}


@router.post("/stripe/webhook")
async def stripe_webhook(request: Request):
    payload = await request.body()
    try:
        event = stripe.Webhook.construct_event(payload, request.headers.get("stripe-signature", ""), WEBHOOK_SECRET)
    except (stripe.error.SignatureVerificationError, ValueError):
        raise HTTPException(400, "Invalid signature")
    obj, t = event["data"]["object"], event["type"]
    if t == "checkout.session.completed":
        await _mark_paid(obj["id"], obj.get("subscription"))
    elif t == "checkout.session.expired":
        await db.payment_transactions.update_one({"session_id": obj["id"]}, {"$set": {"status": "expired", "payment_status": "expired"}})
    elif t.startswith("customer.subscription."):
        u = await db.users.find_one({"stripe_customer_id": obj.get("customer")})
        if u:
            await sync_user(u["user_id"])
    return {"status": "ok"}
