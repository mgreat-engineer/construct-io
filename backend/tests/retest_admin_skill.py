"""Re-run admin skill test after moving goto target->value (to see if remaining LLM steps work)."""
import sys, time, json
sys.path.insert(0, "/app/backend/tests")
from conftest import client_for, API

a = client_for("admin")
sk = next(s for s in a.get(f"{API}/skills").json() if s["name"].startswith("TEST_admin_entry"))
steps = sk["steps"]
for st in steps:
    if st["action"] == "goto" and not st.get("value"):
        st["value"] = st.get("target")
print(json.dumps(steps)[:3000])
a.put(f"{API}/skills/{sk['id']}", json={"name": sk["name"], "kind": "entry", "steps": steps})
jid = a.post(f"{API}/skills/{sk['id']}/test", json={"runs": 1}).json()["job_ids"][0]
for _ in range(60):
    time.sleep(3)
    j = a.get(f"{API}/jobs/{jid}").json()
    if j["status"] not in ("queued", "running", "paused"):
        break
print(j["status"], j.get("error"))
for l in j["steps_log"][-8:]:
    print(l.get("level"), l.get("msg"))
