import hashlib
import html

from fastapi import APIRouter, Request, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse

from core import db, now, new_id

router = APIRouter(prefix="/api/demo-emr")
COOKIE = "nota_demo_emr"
B = "/api/demo-emr"
E = html.escape
TEST_CLIENTS = [
    {"id": "t-jordan", "first_name": "Jordan", "last_name": "Testcase", "dob": "1990-04-12", "program": "PRP"},
    {"id": "t-riley", "first_name": "Riley", "last_name": "Sample", "dob": "2011-09-30", "program": "PRP"},
]
CSS = """body{margin:0;font:14px Arial,Helvetica,sans-serif;background:#eef1f5;color:#222}header{background:#24466e;color:#fff;padding:10px 18px;display:flex;gap:18px;align-items:center}
header b{font-size:16px}header a{color:#dfe8f5;text-decoration:none}main{max-width:980px;margin:18px auto;background:#fff;border:1px solid #c9d2de;padding:18px 22px}
table{border-collapse:collapse;width:100%}td,th{border:1px solid #d5dbe3;padding:6px 8px;text-align:left}th{background:#f2f5f9}
label{display:block;margin:10px 0 4px;font-weight:bold}input,select,textarea{padding:6px;border:1px solid #9aa7b8;font:inherit}textarea{width:100%;height:220px}
button{background:#24466e;color:#fff;border:0;padding:7px 14px;margin-right:6px;cursor:pointer}.muted{color:#667}.badge{padding:2px 8px;border:1px solid #888;background:#f7f7f7}
.err{color:#b00020}.ok{color:#0a6b2e}.fake{font-size:11px;color:#a33;margin-left:auto}"""


RELABEL = {"New Note": "Add Entry", "Submit": "Finalize", "Sign Note": "Authenticate"}
NOTICE = (f'<div id="announce" style="position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:50;display:flex;align-items:center;justify-content:center">'
          '<div style="background:#fff;padding:22px;max-width:380px;border:1px solid #999"><h3>System notice</h3>'
          '<p>Scheduled maintenance tonight at 11 PM. Save your work before then.</p>'
          f'<button type="button" onclick="fetch(\'{B}/notice-seen\',{{method:\'POST\'}});document.getElementById(\'announce\').remove()">Got it</button></div></div>')


def lab(t: dict, s: str) -> str:
    return RELABEL.get(s, s) if (t.get("chaos") or {}).get("relabel") else s


def page(title: str, body: str, tenant=None) -> HTMLResponse:
    nav = (f'<a href="{B}/home">Home</a><a href="{B}/clients">Clients</a><a href="{B}/settings">Settings</a>'
           f'<a href="{B}/logout">Sign out</a><span>{E(tenant["username"])}</span>') if tenant else ""
    return HTMLResponse(f'<!doctype html><html><head><title>{E(title)} - notaBH Demo EMR</title><style>{CSS}</style></head><body>'
                        f'<header><b>notaBH Demo EMR</b>{nav}<span class="fake">FICTIONAL DEMO SYSTEM</span></header><main>{body}</main></body></html>')


def us(d: str) -> str:
    y, m, dd = d.split("-")
    return f"{m}/{dd}/{y}"


def mrn(cid: str) -> str:
    return "MRN-" + hashlib.md5(cid.encode()).hexdigest()[:6].upper()


async def tenant_of(request: Request):
    tok = request.cookies.get(COOKIE)
    s = tok and await db.demo_emr_sessions.find_one({"token": tok})
    if not s or not s.get("verified"):
        return None
    return await db.demo_emr_tenants.find_one({"username": s["username"]})


async def emr_clients(t: dict) -> list[dict]:
    if t.get("test"):
        base = TEST_CLIENTS
    else:
        ags = [a["id"] for a in await db.agencies.find({"user_id": t.get("user_id"), "emr_system": "nota_demo"}).to_list(10)]
        base = await db.clients.find({"user_id": t.get("user_id"), "agency_id": {"$in": ags}}, {"_id": 0}).to_list(500)
    out = []
    for c in base:
        out.append({"id": c["id"], "first": c["first_name"], "last": c["last_name"], "dob": c["dob"], "program": c.get("program", "PRP"),
                    "mrn": c.get("emr_id") or mrn(c["id"])})
        y, mo, d = c["dob"].split("-")
        out.append({"id": "x" + c["id"], "first": c["first_name"], "last": c["last_name"], "dob": f"{int(y) - 3}-{mo}-{'15' if d != '15' else '16'}",
                    "program": "Outpatient", "mrn": mrn("x" + c["id"])})
    return out


def need_login():
    return RedirectResponse(f"{B}/login", status_code=303)


@router.get("/login")
async def login_page(error: str = ""):
    err = f'<p class="err">{E(error)}</p>' if error else ""
    return page("Sign in", f'<h2>Sign in</h2>{err}<form method="post" action="{B}/login"><label for="u">Username</label><input id="u" name="username" autocomplete="off">'
                           f'<label for="p">Password</label><input id="p" type="password" name="password"><br><br><button type="submit">Sign in</button></form>'
                           '<p class="muted">Demo accounts are created on first sign-in.</p>')


@router.post("/login")
async def login(username: str = Form(...), password: str = Form(...)):
    u = username.strip().lower()
    pw = hashlib.sha256(password.encode()).hexdigest()
    t = await db.demo_emr_tenants.find_one({"username": u})
    if t and t["pw"] != pw:
        return RedirectResponse(f"{B}/login?error=Invalid+username+or+password", status_code=303)
    if not t:
        t = {"username": u, "pw": pw, "mfa": False, "test": u.startswith("skilltest")}
        await db.demo_emr_tenants.insert_one(t)
    tok = new_id()
    await db.demo_emr_sessions.insert_one({"token": tok, "username": u, "verified": not t.get("mfa"), "code": "246810", "at": now()})
    r = RedirectResponse(f"{B}/mfa" if t.get("mfa") else f"{B}/home", status_code=303)
    r.set_cookie(COOKIE, tok, httponly=True, path=B)
    return r


@router.get("/mfa")
async def mfa_page(error: str = ""):
    err = f'<p class="err">{E(error)}</p>' if error else ""
    return page("Verify", f'<h2>Enter verification code</h2>{err}<p class="muted">Demo code: 246810</p><form method="post" action="{B}/mfa">'
                          '<label for="code">Verification code</label><input id="code" name="code"><br><br><button type="submit">Verify</button></form>')


@router.post("/mfa")
async def mfa(request: Request, code: str = Form(...)):
    tok = request.cookies.get(COOKIE)
    s = tok and await db.demo_emr_sessions.find_one({"token": tok})
    if not s or s["code"] != code.strip():
        return RedirectResponse(f"{B}/mfa?error=Incorrect+code", status_code=303)
    await db.demo_emr_sessions.update_one({"token": tok}, {"$set": {"verified": True}})
    return RedirectResponse(f"{B}/home", status_code=303)


@router.get("/logout")
async def logout():
    r = RedirectResponse(f"{B}/login", status_code=303)
    r.delete_cookie(COOKIE, path=B)
    return r


@router.get("/home")
async def home(request: Request):
    t = await tenant_of(request)
    if not t:
        return need_login()
    n = await db.demo_emr_notes.count_documents({"tenant": t["username"]})
    return page("Home", f'<h2>Welcome</h2><p>{n} notes on record.</p><form method="get" action="{B}/clients">'
                        '<label for="q">Search clients</label><input id="q" name="q" placeholder="Last name"> <button type="submit">Search</button></form>', t)


@router.get("/clients")
async def clients(request: Request, q: str = ""):
    t = await tenant_of(request)
    if not t:
        return need_login()
    rows = [c for c in await emr_clients(t) if q.lower() in f"{c['first']} {c['last']}".lower()]
    trs = "".join(f'<tr><td>{E(c["last"])}, {E(c["first"])}</td><td>{us(c["dob"])}</td><td>{E(c["mrn"])}</td><td>{E(c["program"])}</td>'
                  f'<td><a href="{B}/clients/{c["id"]}">Open</a></td></tr>' for c in rows)
    return page("Clients", f'<h2>Clients</h2><form method="get" action="{B}/clients"><label for="q">Search clients</label>'
                           f'<input id="q" name="q" value="{E(q)}" placeholder="Last name"> <button type="submit">Search</button></form><br>'
                           f'<table><tr><th>Name</th><th>DOB</th><th>MRN</th><th>Program</th><th></th></tr>{trs or "<tr><td colspan=5>No clients found</td></tr>"}</table>', t)


async def find_c(t, cid):
    return next((c for c in await emr_clients(t) if c["id"] == cid), None)


@router.get("/clients/{cid}")
async def chart(request: Request, cid: str):
    t = await tenant_of(request)
    c = t and await find_c(t, cid)
    if not c:
        return need_login() if not t else page("Not found", "<p>Client not found</p>", t)
    notes = await db.demo_emr_notes.find({"tenant": t["username"], "client_id": cid}).sort("service_date", -1).to_list(200)
    trs = "".join(f'<tr><td>{us(n["service_date"])}</td><td>{E(n.get("start", ""))}</td><td>{E(n["type"])}</td><td>{E(n["status"])}</td><td><a href="{B}/notes/{n["id"]}">View</a></td></tr>' for n in notes)
    return page("Chart", f'<h2>{E(c["first"])} {E(c["last"])}</h2><p>DOB {us(c["dob"])} &middot; {E(c["mrn"])} &middot; {E(c["program"])}</p>'
                         f'<h3>Progress Notes</h3><p><a href="{B}/clients/{cid}/notes/new"><button type="button">{lab(t, "New Note")}</button></a></p>'
                         f'<table><tr><th>Service Date</th><th>Start</th><th>Type</th><th>Status</th><th></th></tr>{trs or "<tr><td colspan=5>No notes yet</td></tr>"}</table>', t)


@router.get("/clients/{cid}/notes/new")
async def new_note(request: Request, cid: str):
    t = await tenant_of(request)
    c = t and await find_c(t, cid)
    if not c:
        return need_login()
    notice = NOTICE if (t.get("chaos") or {}).get("popup") else ""
    return page("New note", f'{notice}<h2>New Note &mdash; {E(c["first"])} {E(c["last"])}</h2><form method="post" action="{B}/clients/{cid}/notes">'
                            '<label for="sd">Service Date</label><input id="sd" type="date" name="service_date" required>'
                            '<label for="st">Start Time</label><input id="st" type="time" name="start_time">'
                            '<label for="et">End Time</label><input id="et" type="time" name="end_time">'
                            '<label for="nt">Note Type</label><select id="nt" name="type"><option>PRP Progress Note</option><option>Monthly Summary</option></select>'
                            '<label for="body">Note</label><textarea id="body" name="text" required></textarea><br><br>'
                            f'<button type="submit" name="action" value="draft">Save Draft</button><button type="submit" name="action" value="submit">{lab(t, "Submit")}</button></form>', t)


@router.post("/notice-seen")
async def notice_seen(request: Request):
    t = await tenant_of(request)
    if t:
        await db.demo_emr_tenants.update_one({"username": t["username"]}, {"$set": {"chaos.popup": False}})
    return {"ok": True}


@router.post("/clients/{cid}/notes")
async def create_note(request: Request, cid: str, service_date: str = Form(...), start_time: str = Form(""), end_time: str = Form(""),
                      type: str = Form(...), text: str = Form(...), action: str = Form("draft")):
    t = await tenant_of(request)
    if not t or not await find_c(t, cid):
        return need_login()
    status = "Submitted" if action == "submit" else "Draft"
    nid = new_id()
    await db.demo_emr_notes.insert_one({"id": nid, "tenant": t["username"], "client_id": cid, "service_date": service_date, "start": start_time,
                                        "end": end_time, "type": type, "text": text, "status": status,
                                        "history": [{"at": now(), "event": f"Created ({status})"}]})
    return RedirectResponse(f"{B}/notes/{nid}", status_code=303)


@router.get("/notes/{nid}")
async def view_note(request: Request, nid: str):
    t = await tenant_of(request)
    n = t and await db.demo_emr_notes.find_one({"id": nid, "tenant": t["username"]})
    if not n:
        return need_login() if not t else page("Not found", "<p>Note not found</p>", t)
    hist = "".join(f"<li>{E(h['at'][:19].replace('T', ' '))} UTC &mdash; {E(h['event'])}</li>" for h in n["history"])
    sign = (f'<a href="{B}/notes/{nid}/sign"><button type="button">{lab(t, "Sign Note")}</button></a>' if n["status"] == "Submitted" else "")
    sub = (f'<form method="post" action="{B}/notes/{nid}/submit"><button type="submit">Submit</button></form>' if n["status"] == "Draft" else "")
    signed = f'<p class="ok">Signature on file &middot; signed {E(n.get("signed_at", "")[:16].replace("T", " "))} UTC</p>' if n["status"] == "Signed" else ""
    return page("Note", f'<p><a href="{B}/clients/{n["client_id"]}">&larr; Back to chart</a></p><h2>{E(n["type"])}</h2>'
                        f'<p>Service Date {us(n["service_date"])} &middot; {E(n["start"])}&ndash;{E(n["end"])} &middot; Status: <span id="note-status" class="badge">{E(n["status"])}</span></p>'
                        f'<pre id="note-body" style="white-space:pre-wrap;font:inherit;border:1px solid #ddd;padding:10px">{E(n["text"])}</pre>{signed}{sign}{sub}'
                        f'<h3>Record History</h3><ul>{hist}</ul>', t)


@router.post("/notes/{nid}/submit")
async def submit_note(request: Request, nid: str):
    t = await tenant_of(request)
    if not t:
        return need_login()
    await db.demo_emr_notes.update_one({"id": nid, "tenant": t["username"], "status": "Draft"},
                                       {"$set": {"status": "Submitted"}, "$push": {"history": {"at": now(), "event": "Submitted"}}})
    return RedirectResponse(f"{B}/notes/{nid}", status_code=303)


@router.get("/notes/{nid}/sign")
async def sign_page(request: Request, nid: str, error: str = ""):
    t = await tenant_of(request)
    if not t:
        return need_login()
    err = f'<p class="err">{E(error)}</p>' if error else ""
    return page("Sign", f'<h2>Sign Note</h2>{err}<form method="post" enctype="multipart/form-data" action="{B}/notes/{nid}/sign">'
                        '<label for="sig">Signature Image</label><input id="sig" type="file" name="signature" accept="image/png">'
                        '<p><input id="attest" type="checkbox" name="attest" value="yes"> <label for="attest" style="display:inline">I attest this note is accurate</label></p>'
                        '<button type="submit">Apply Signature</button></form>', t)


@router.post("/notes/{nid}/sign")
async def sign(request: Request, nid: str, signature: UploadFile = File(None), attest: str = Form("")):
    t = await tenant_of(request)
    if not t:
        return need_login()
    data = await signature.read() if signature else b""
    if not data or attest != "yes":
        return RedirectResponse(f"{B}/notes/{nid}/sign?error=Signature+image+and+attestation+required", status_code=303)
    await db.demo_emr_notes.update_one({"id": nid, "tenant": t["username"], "status": "Submitted"},
                                       {"$set": {"status": "Signed", "signed_at": now(), "sig_sha": hashlib.sha256(data).hexdigest()},
                                        "$push": {"history": {"at": now(), "event": f"Signed by {t['username']}"}}})
    return RedirectResponse(f"{B}/notes/{nid}", status_code=303)


@router.get("/settings")
async def settings(request: Request):
    t = await tenant_of(request)
    if not t:
        return need_login()
    return page("Settings", f'<h2>Settings</h2><form method="post" action="{B}/settings"><p><input id="mfa" type="checkbox" name="mfa" value="yes" {"checked" if t.get("mfa") else ""}>'
                            ' <label for="mfa" style="display:inline">Require verification code at sign-in</label></p><button type="submit">Save</button></form>', t)


@router.post("/settings")
async def save_settings(request: Request, mfa: str = Form("")):
    t = await tenant_of(request)
    if not t:
        return need_login()
    await db.demo_emr_tenants.update_one({"username": t["username"]}, {"$set": {"mfa": mfa == "yes"}})
    return RedirectResponse(f"{B}/settings", status_code=303)
