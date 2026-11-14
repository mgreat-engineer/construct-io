import os, json, time, base64, urllib.request
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from pymongo import MongoClient
SK = os.environ["CLERK_SECRET_KEY"]
API = "http://localhost:8001/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def bapi(path, body=None, method="POST"):
    req = urllib.request.Request("https://api.clerk.com/v1" + path, data=json.dumps(body).encode() if body else None, method=method,
                                 headers={"Authorization": "Bearer " + SK, "Content-Type": "application/json", "User-Agent": "emergent-test"})
    return json.load(urllib.request.urlopen(req))


def token_for(email):
    from urllib.parse import quote
    users = bapi(f"/users?email_address={quote(email)}", method="GET")
    user = users[0] if users else bapi("/users", {"email_address": [email], "password": "Test-pass-12345!", "skip_password_checks": True})
    s = bapi("/sessions", {"user_id": user["id"]})
    return user["id"], bapi(f"/sessions/{s['id']}/tokens", {"expires_in_seconds": 3600})["jwt"]


def call(tok, method, path, body=None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
    try:
        r = urllib.request.urlopen(req, timeout=180)
        raw = r.read().decode()
        return r.status, (json.loads(raw) if raw.startswith(("{", "[")) else raw)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


if __name__ == "__main__":
    uid, tok = token_for("pro.worker+clerk_test@example.com")
    print("me", call(tok, "GET", "/me")[0])
    db.users.update_one({"user_id": uid}, {"$set": {"plan": "pro", "plan_status": "active", "env": "preview"}})
    st, ag = call(tok, "POST", "/agencies", {"name": "Harbor PRP", "program_type": "PRP", "emr_system": "nota_demo"})
    if st != 200:
        ag = call(tok, "GET", "/agencies")[1][0]
    print("agency", st)
    print("emr", call(tok, "PUT", f"/agencies/{ag['id']}/emr-login", {"username": "harbor.worker", "password": "Demo#2026"}))
    png = "data:image/png;base64," + base64.b64encode(open("/app/scripts/sig.png", "rb").read()).decode() if os.path.exists("/app/scripts/sig.png") else \
        "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    print("sig", call(tok, "PUT", "/me/signature", {"data_url": png}))
    st, c = call(tok, "POST", "/clients", {"first_name": "Maya", "last_name": "Rivera", "dob": "1988-03-14", "agency_id": ag["id"], "program": "PRP", "address": "12 Elm St, Albany NY"})
    print("client", st)
    st, it = call(tok, "POST", f"/clients/{c['id']}/intake", {"text": "Maya has anxiety, lives alone, wants to keep her apartment and manage money. Likes walking."})
    print("intake", st, str(it)[:200])
    if st == 200:
        call(tok, "PUT", f"/clients/{c['id']}/memory", {"summary": it["summary"], "items": it["items"]})
        call(tok, "PUT", f"/clients/{c['id']}/goals", {"goals": it["goals"]})
    st, s = call(tok, "POST", "/sessions", {"client_id": c["id"], "date": time.strftime("%Y-%m-%d"), "start": "10:00", "duration": 60})
    print("session", st, s.get("end") if isinstance(s, dict) else s)
    print("conflict", call(tok, "POST", "/sessions", {"client_id": c["id"], "date": time.strftime("%Y-%m-%d"), "start": "10:30", "duration": 60})[0])
    st, n = call(tok, "POST", "/notes/open", {"session_id": s["id"]})
    call(tok, "PATCH", f"/notes/{n['id']}", {"chips": ["Budgeting"], "input_text": "bills"})
    st, gen = call(tok, "POST", f"/notes/{n['id']}/generate")
    print("generate", st, str(gen)[-200:])
    st, ap = call(tok, "POST", f"/notes/{n['id']}/approve")
    print("approve", st, ap.get("entry_status") if isinstance(ap, dict) else ap)
    for _ in range(60):
        time.sleep(3)
        j = db.jobs.find_one({"note_id": n["id"]}, sort=[("created_at", -1)])
        if j and j["status"] not in ("queued", "running"):
            break
    print("job", j["status"], j.get("error"), [l["msg"] for l in j["steps_log"]][-6:])
