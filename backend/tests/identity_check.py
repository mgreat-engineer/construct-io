import asyncio, sys
sys.path.insert(0,'.')
import desktop as D, automation as A
from core import db, new_id, now
async def main():
    w = await db.users.find_one({"email": "pro.worker+clerk_test@example.com"}); uid = w["user_id"]; m = {**w, "role": "member"}
    c = await db.clients.find_one({"user_id": uid, "archived": {"$ne": True}, "emr_id": {"$nin": [None, ""]}})
    nid, jid = new_id(), new_id()
    await db.notes.insert_one({"id": nid, "user_id": uid, "client_id": c["id"], "agency_id": c["agency_id"], "kind": "note", "service_date": "2026-12-01", "start": "10:00", "end": "11:00",
        "month": "2026-12", "text": "Approved text here.", "versions": [], "status": "approved", "entry_status": "running", "created_at": now(), "updated_at": now()})
    await db.jobs.insert_one({"id": jid, "user_id": uid, "agency_id": c["agency_id"], "note_id": nid, "client_id": c["id"], "kind": "note", "steps": [], "mode": "agent",
        "status": "running", "runner": "desktop", "steps_log": [], "created_at": now()})
    seen = {}
    async def fj(system, prompt): seen["p"] = prompt; return {"action": "chart_open", "say": "chart is open"}
    D.llm_json = fj
    good = f"{c['first_name']} {c['last_name']} DOB: {A.us(c['dob'])} Chart ID: {c['emr_id']}"
    for text, want in ((good, True), (f"{c['first_name']} {c['last_name']} DOB: 01/01/1950 Chart ID: {c['emr_id']}", False)):
        out = await D.agent_turn(D.AgentIn(session_id="id-test", job_id=jid, screen=D.Screen(title="EMR", url="https://ehr.example.com/c", text=text)), m)
        assert ("client_ok" in (out.get("flags") or [])) is want, out
        print("ok" if want else "refused:", out["feedback"][:110])
    assert A.us(c["dob"]) in seen["p"] and str(c["emr_id"]) in seen["p"] and "2026-12-01" in seen["p"]; print("ok: job prompt carries DOB, chart ID, service date/time")
    async def fc(system, prompt): seen["c"] = prompt; return {"action": "answer", "say": "x"}
    D.llm_json = fc
    await db.notes.update_one({"id": nid}, {"$set": {"entry_status": "ready", "approved_at": now()}}); await db.jobs.delete_one({"id": jid})
    await D.agent_turn(D.AgentIn(session_id="id-test", message="what is waiting", screen=D.Screen()), m)
    assert f"client DOB {c['dob']}, chart ID {c['emr_id']}" in seen["c"]; print("ok: chat sees DOB and chart ID for waiting notes")
    await db.notes.delete_one({"id": nid}); await db.assistant_msgs.delete_many({"session_id": "id-test"})
asyncio.run(main())
