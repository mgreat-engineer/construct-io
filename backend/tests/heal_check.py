import asyncio, json, sys
sys.path.insert(0, '/app/backend'); sys.path.insert(0, '/app/scripts')
import core, routes_notes as RN, automation as A, desktop as D
from core import db, new_id, now

async def main():
    # 1. llm_retry: two failures then success; empty output retried
    calls = {"n": 0}
    async def flaky():
        calls["n"] += 1
        if calls["n"] == 1: raise RuntimeError("overloaded")
        if calls["n"] == 2: return "  "
        return "hello"
    real_sleep = asyncio.sleep
    core.asyncio.sleep = lambda s: real_sleep(0)
    assert await core.llm_retry(flaky) == "hello" and calls["n"] == 3
    print("1 ok: llm_retry recovers after an error and an empty reply")

    # 2. generate: stream breaks mid-way -> written again in one piece, usage kept; all fail -> error + usage refunded, text kept
    w = await db.users.find_one({"email": "pro.worker+clerk_test@example.com"})
    uid = w["user_id"]; m = {**w, "role": "member"}
    c = await db.clients.find_one({"user_id": uid, "archived": {"$ne": True}})
    nid = new_id()
    await db.notes.insert_one({"id": nid, "user_id": uid, "client_id": c["id"], "agency_id": c["agency_id"], "session_id": None, "kind": "note",
        "service_date": "2026-12-01", "start": "10:00", "end": "11:00", "duration": 60, "month": "2026-12", "address": "", "chips": ["Coping skills"],
        "input_text": "", "text": "EARLIER TEXT", "versions": [], "status": "draft", "entry_status": None, "created_at": now(), "updated_at": now()})
    async def broken(system, prompt):
        yield "Writer met "
        raise RuntimeError("stream dropped")
    good = ("Writer met with the client at home and practiced paced breathing for coping. " * 6).strip()
    async def text_ok(system, prompt, tries=3): return good
    async def uniq(text, n, taught, system, prompt): return text, 0, False
    RN.llm_stream, RN.llm_text, RN.make_unique = broken, text_ok, uniq
    before = await db.ai_usage.count_documents({"user_id": uid})
    r = await RN.generate(nid, m)
    ev = [json.loads(x[6:]) async for x in r.body_iterator]
    kinds = [list(e)[0] for e in ev]
    assert "retrying" in kinds and kinds[-1] == "done", kinds
    n = await db.notes.find_one({"id": nid})
    assert n["text"] == good and await db.ai_usage.count_documents({"user_id": uid}) == before + 1
    print("2a ok: broken stream ->", kinds)
    async def text_bad(system, prompt, tries=3): raise RuntimeError("down")
    RN.llm_text = text_bad
    r = await RN.generate(nid, m)
    ev = [json.loads(x[6:]) async for x in r.body_iterator]
    n = await db.notes.find_one({"id": nid})
    assert "error" in ev[-1] and n["text"] == good and await db.ai_usage.count_documents({"user_id": uid}) == before + 1
    print("2b ok: total outage -> error shown, earlier text kept, not counted")

    # 3. requeue rules
    await db.notes.update_one({"id": nid}, {"$set": {"status": "approved", "entry_status": "running"}})
    def job(**k):
        return {"id": new_id(), "user_id": uid, "agency_id": c["agency_id"], "note_id": nid, "client_id": c["id"], "kind": "note", "skill_id": "x", "skill_version": 1,
                "steps": [{"action": "goto"}, {"action": "click", "target": "New note"}, {"action": "fill", "target": "Note", "value": "{{note.text}}"}],
                "mode": "skill", "status": "running", "runner": "desktop", "steps_log": [], "created_at": now(), **k}
    j1 = job(current_step=1); await db.jobs.insert_one(dict(j1))
    assert await A.finish_job(j1, "failed") == "queued"
    nj = await db.jobs.find_one({"note_id": nid, "status": "queued"})
    assert nj["attempt"] == 2 and (await db.notes.find_one({"id": nid}))["entry_status"] == "queued"
    print("3a ok: broke before typing -> back in the queue, attempt 2")
    await db.jobs.update_one({"id": nj["id"]}, {"$set": {"status": "running", "current_step": 2}})
    assert await A.finish_job({**nj, "status": "running"}, "failed") == "failed"
    assert not await db.jobs.find_one({"note_id": nid, "status": "queued"})
    assert (await db.notes.find_one({"id": nid}))["entry_status"] == "failed"
    print("3b ok: note text already typed -> NOT retried (no duplicate entry)")
    j3 = job(attempt=3, current_step=0); await db.jobs.insert_one(dict(j3))
    assert await A.finish_job(j3, "failed") == "failed"
    print("3c ok: third attempt -> stops and asks for attention")
    j4 = job(current_step=0); await db.jobs.insert_one(dict(j4))
    assert await A.finish_job(j4, "needs_attention") == "needs_attention"
    print("3d ok: a deliberate safety stop is never retried")

    # 4. heal: only before typing, only once
    j5 = job(current_step=1); await db.jobs.insert_one(dict(j5))
    assert (await D.heal(j5["id"], m))["ok"] is True
    h = await db.jobs.find_one({"id": j5["id"]})
    assert h["mode"] == "agent" and len(h["guide"]) == 3 and h["healed"]
    assert (await D.heal(j5["id"], m))["ok"] is False
    j6 = job(current_step=2); await db.jobs.insert_one(dict(j6))
    assert (await D.heal(j6["id"], m))["ok"] is False
    print("4 ok: heal switches to by-sight with the same skill; refused once text was typed")

    # 5. stuck -> recover twice, then stop
    async def fake_json(system, prompt): return {"action": "stuck", "say": "a popup is in the way"}
    D.llm_json = fake_json
    body = D.AgentIn(session_id="heal-test", job_id=j5["id"], screen=D.Screen(title="EMR", url="https://ehr.example.com/x", text="hello"), history=[])
    out = await D.agent_turn(body, m)
    assert "feedback" in out and "Do not stop yet" in out["feedback"]
    body.history = ["1. " + out["feedback"], "2. " + out["feedback"]]
    out = await D.agent_turn(body, m)
    assert out.get("done") and out["status"] == "needs_attention"
    print("5 ok: 'stuck' is answered with recovery twice before the run stops")

    # 6. worker cannot teach the agent
    async def learn_json(system, prompt): return {"action": "answer", "say": "ok", "learn": "Always press Skip on the popup"}
    D.llm_json = learn_json
    k0 = await db.emr_knowledge.count_documents({})
    body = D.AgentIn(session_id="heal-test", message="remember: press skip", screen=D.Screen(title="EMR", url="https://ehr.example.com/x", text="hello"))
    out = await D.agent_turn(body, m)
    assert out["learned"] is None and await db.emr_knowledge.count_documents({}) == k0
    print("6 ok: a worker's chat remark is not saved as EMR know-how")

    await db.jobs.delete_many({"note_id": nid}); await db.notes.delete_one({"id": nid})
    await db.assistant_msgs.delete_many({"session_id": "heal-test"}); await db.ai_usage.delete_many({"note_id": nid})
asyncio.run(main())
