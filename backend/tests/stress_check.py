"""Admin: run the four stress tests on a copy of the demo skill, then the no-skill AI agent. Usage: stress_check.py [stress|agent|both]"""
import sys, time
sys.path.insert(0, "/app/backend/tests")
sys.path.insert(0, "/app/backend")
from conftest import client_for, API
from automation import DEMO_ENTRY_STEPS

what = sys.argv[1] if len(sys.argv) > 1 else "both"
a = client_for("admin")
if what in ("stress", "both"):
    sid = a.post(f"{API}/skills", json={"name": "TEST_stress", "kind": "entry", "steps": DEMO_ENTRY_STEPS}).json()["id"]
    print("start", a.post(f"{API}/skills/{sid}/stress").status_code, flush=True)
    for _ in range(150):
        time.sleep(4)
        rows = a.get(f"{API}/skills/{sid}/stress").json()
        if all(r["status"] in ("passed", "failed") for r in rows):
            break
    for r in rows:
        print(r["scenario"], r["status"], r["detail"], flush=True)
        if r["status"] != "passed" or r["scenario"] != "wrong_client":
            j = a.get(f"{API}/jobs/{r['job_id']}").json()
            print("   ", [l["msg"] for l in j["steps_log"] if l["level"] in ("heal", "error")])
    print("publish without plain test:", a.post(f"{API}/skills/{sid}/publish").status_code)
    print("SID", sid)
if what in ("agent", "both"):
    jid = a.post(f"{API}/skills/agent-test").json()["job_id"]
    for _ in range(150):
        time.sleep(4)
        j = a.get(f"{API}/jobs/{jid}").json()
        if j["status"] not in ("queued", "running", "paused"):
            break
    print("AGENT", j["status"], j.get("error"))
    for l in j["steps_log"]:
        print("   ", l["level"], l["msg"])
