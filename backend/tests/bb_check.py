"""Manual check of the Browserbase-backed cloud browser. Usage: python bb_check.py"""
import sys, time
sys.path.insert(0, "/app/backend/tests")
from conftest import client_for, API

p = client_for("pro")
t = time.time(); r = p.post(f"{API}/browser/open"); print("open", r.status_code, round(time.time() - t, 2), {k: (v[:60] if isinstance(v, str) else v) for k, v in r.json().items()})
t = time.time(); r = p.post(f"{API}/browser/open"); print("open again", r.status_code, round(time.time() - t, 2), r.json().get("sid"))
t = time.time(); r = p.get(f"{API}/browser/status"); print("status", r.status_code, round(time.time() - t, 2), r.json())
t = time.time(); r = p.post(f"{API}/browser/login"); print("login", r.status_code, round(time.time() - t, 2), r.text[:120])
print("status", p.get(f"{API}/browser/status").json())
r = p.post(f"{API}/browser/ask", json={"question": "What is on this page?", "session_id": "bb1"}); print("ask", r.status_code, r.text[:200])
print("bad url", p.post(f"{API}/browser/open", json={"url": "https://example.com/"}).status_code)
