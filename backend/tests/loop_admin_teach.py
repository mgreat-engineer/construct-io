"""Repeat admin teach -> test N times to measure pass rate; deletes the draft skills afterwards."""
import sys, time
sys.path.insert(0, "/app/backend/tests")
from conftest import client_for, API

DESC = sys.argv[2] if len(sys.argv) > 2 else ("Log in, find the client by name and date of birth, open their chart, click New note, pick the note type, "
                                               "fill date, start and end time and note text, save, then sign with my signature and confirm it shows Signed.")
a = client_for("admin")
res = []
for i in range(int(sys.argv[1]) if len(sys.argv) > 1 else 3):
    sid = a.post(f"{API}/skills", json={"name": f"TEST_loop_{i}", "kind": "entry"}).json()["id"]
    steps = a.post(f"{API}/skills/{sid}/teach", json={"description": DESC}, timeout=180).json()["steps"]
    a.put(f"{API}/skills/{sid}", json={"name": f"TEST_loop_{i}", "kind": "entry", "steps": steps})
    jid = a.post(f"{API}/skills/{sid}/test", json={"runs": 1}).json()["job_ids"][0]
    for _ in range(60):
        time.sleep(3)
        j = a.get(f"{API}/jobs/{jid}").json()
        if j["status"] not in ("queued", "running", "paused"):
            break
    bad = [s for s in steps if s["action"] in ("click", "wait_text", "fill", "select", "check")]
    print(i, j["status"], j.get("error"), "| labels:", [(s["action"], s.get("target") or s.get("value")) for s in bad])
    res.append(j["status"])
    a.delete(f"{API}/skills/{sid}")
print("RESULT", res)
