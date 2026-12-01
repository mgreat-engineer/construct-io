"""Iteration 15: writing-skill, hand-off statuses, admin-only skills, EMR list."""
import os
import sys
import time
import pytest

sys.path.insert(0, "/app/scripts")
from e2e_smoke import token_for, call  # noqa: E402
from pymongo import MongoClient  # noqa: E402

_sync_db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

BASE = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].splitlines()[0].strip()

PRO = "pro.worker+clerk_test@example.com"
ADMIN = "nota.admin+clerk_test@example.com"


@pytest.fixture(scope="module")
def pro_tok():
    uid, tok = token_for(PRO)
    return uid, tok


@pytest.fixture(scope="module")
def admin_tok():
    uid, tok = token_for(ADMIN)
    return uid, tok


# ---------- EMR list / Demo EMR removed from picker ----------
class TestEmrList:
    def test_emr_list_has_expected(self, pro_tok):
        st, data = call(pro_tok[1], "GET", "/emrs")
        assert st == 200
        keys = {e["key"] for e in data}
        for k in ("icanotes_classic", "icanotes_plus", "carecloud", "airfistuus", "crediblebh", "insync"):
            assert k in keys, f"missing {k}"
        # nota_demo should not be offered for new agencies (still may exist for legacy); confirm EMRS mapping
        # The test for picker (frontend) is separate. API-wise, demo is a backend-only legacy value.

    def test_insync_requires_valid_address(self, pro_tok):
        st, _ = call(pro_tok[1], "POST", "/agencies",
                     {"name": "TEST_insync_bad", "program_type": "PRP", "emr_system": "insync", "emr_url": "https://evil.example.com"})
        assert st == 422

    def test_insync_accepts_valid_address(self, pro_tok):
        st, ag = call(pro_tok[1], "POST", "/agencies",
                      {"name": "TEST_insync_good", "program_type": "PRP", "emr_system": "insync",
                       "emr_url": "https://oasisbehavioral.insynchcs.com"})
        assert st == 200, ag
        # cleanup
        call(pro_tok[1], "DELETE", f"/agencies/{ag['id']}")


# ---------- Skills access control ----------
class TestSkillsAccess:
    def test_worker_cannot_list_skills(self, pro_tok):
        st, _ = call(pro_tok[1], "GET", "/skills")
        assert st == 403

    def test_worker_cannot_create_skill(self, pro_tok):
        st, _ = call(pro_tok[1], "POST", "/skills", {"name": "x", "kind": "entry"})
        assert st == 403

    def test_worker_cannot_build_desktop_skill(self, pro_tok):
        st, _ = call(pro_tok[1], "POST", "/desktop/skills/build", {"name": "x", "steps": []})
        assert st == 403

    def test_admin_can_list_skills(self, admin_tok):
        st, _ = call(admin_tok[1], "GET", "/skills")
        assert st == 200

    def test_admin_create_entry_skill_requires_supervised_runs_to_publish(self, admin_tok):
        st, sk = call(admin_tok[1], "POST", "/skills",
                      {"name": "TEST_it15_classic", "kind": "entry", "emr_key": "ehr.icanotes.com"})
        assert st == 200, sk
        sid = sk["id"]
        try:
            # supervised_ok should be 0; publish should return 409 mentioning supervised runs
            st2, body = call(admin_tok[1], "POST", f"/skills/{sid}/publish")
            assert st2 == 409
            assert "supervised" in str(body).lower(), body
        finally:
            call(admin_tok[1], "DELETE", f"/skills/{sid}")


# ---------- Writing skill ----------
class TestWritingSkill:
    def test_teach_writing_persists(self, pro_tok):
        uid, tok = pro_tok
        agencies = call(tok, "GET", "/agencies")[1]
        harbor = next((a for a in agencies if a["name"] == "Harbor PRP"), None)
        if not harbor:
            pytest.skip("Harbor PRP not provisioned")
        aid = harbor["id"]
        prompt = "Use the headings FOCUS, INTERVENTION, RESPONSE, NEXT STEPS. About 140 words. Call me Staff."
        st, _ = call(tok, "PUT", f"/agencies/{aid}/writing", {"note": prompt, "summary": ""})
        assert st == 200
        # reload
        me = call(tok, "GET", "/me")[1]
        ag = next(a for a in me["agencies"] if a["id"] == aid)
        assert ag.get("writing", {}).get("note") == prompt

    def test_try_writing_returns_text(self, pro_tok):
        tok = pro_tok[1]
        agencies = call(tok, "GET", "/agencies")[1]
        harbor = next((a for a in agencies if a["name"] == "Harbor PRP"), None)
        if not harbor:
            pytest.skip("Harbor PRP not provisioned")
        st, out = call(tok, "POST", f"/agencies/{harbor['id']}/writing/try",
                       {"kind": "note", "prompt": "Use the headings FOCUS, INTERVENTION, RESPONSE, NEXT STEPS. About 140 words."})
        assert st == 200, out
        text = out.get("text", "")
        assert len(text) > 100
        # At least two of the taught headings should show up
        hits = sum(1 for h in ("FOCUS", "INTERVENTION", "RESPONSE", "NEXT STEPS") if h in text.upper())
        assert hits >= 2, f"headings missing in sample: {text[:400]}"

    def teardown_class(cls):
        # Reset Harbor writing prompt
        try:
            uid, tok = token_for(PRO)
            agencies = call(tok, "GET", "/agencies")[1]
            harbor = next((a for a in agencies if a["name"] == "Harbor PRP"), None)
            if harbor:
                call(tok, "PUT", f"/agencies/{harbor['id']}/writing", {"note": "", "summary": ""})
        except Exception:
            pass


# ---------- Notes: unique + reopen ----------
class TestNoteHandoff:
    created_sessions = []
    created_notes = []

    def test_generate_and_get_has_unique_and_writing_taught(self, pro_tok):
        uid, tok = pro_tok
        # Teach writing so writing_taught=True
        agencies = call(tok, "GET", "/agencies")[1]
        harbor = next((a for a in agencies if a["name"] == "Harbor PRP"), None)
        if not harbor:
            pytest.skip("Harbor PRP not provisioned")
        call(tok, "PUT", f"/agencies/{harbor['id']}/writing",
             {"note": "Use the headings FOCUS, INTERVENTION, RESPONSE, NEXT STEPS. About 140 words.", "summary": ""})

        clients = call(tok, "GET", "/clients")[1]
        if not clients:
            pytest.skip("no client")
        cid = clients[0]["id"]
        d = time.strftime("%Y-%m-%d")
        # unique time to avoid collision
        for h in range(6, 22):
            st, s = call(tok, "POST", "/sessions",
                         {"client_id": cid, "date": d, "start": f"{h:02d}:17", "duration": 60})
            if st == 200:
                break
        assert st == 200, s
        self.__class__.created_sessions.append(s["id"])

        st, n = call(tok, "POST", "/notes/open", {"session_id": s["id"]})
        assert st == 200
        nid = n["id"]
        self.__class__.created_notes.append(nid)
        call(tok, "PATCH", f"/notes/{nid}", {"chips": ["Budgeting"], "input_text": "worked on bills"})
        # generate is streaming; consume via urllib (call() won't stream, returns full body)
        st, _ = call(tok, "POST", f"/notes/{nid}/generate")
        # Even if we didn't fully stream, allow the server task to finish persisting
        for _ in range(30):
            time.sleep(2)
            n2 = call(tok, "GET", f"/notes/{nid}")[1]
            if n2.get("text"):
                break
        assert n2.get("text"), "note text not persisted after generate"
        assert "unique" in n2 and isinstance(n2["unique"], dict)
        assert "rewrites" in n2["unique"] and "close" in n2["unique"]
        assert n2.get("writing_taught") is True

    def test_reopen_409_on_running(self, pro_tok):
        tok = pro_tok[1]
        if not self.created_notes:
            pytest.skip("no note")
        nid = self.created_notes[0]
        _sync_db.notes.update_one({"id": nid}, {"$set": {"entry_status": "running", "status": "approved"}})
        st, body = call(tok, "POST", f"/notes/{nid}/reopen")
        assert st == 409, body
        _sync_db.notes.update_one({"id": nid}, {"$set": {"entry_status": None, "status": "draft"}})

    def teardown_class(cls):
        try:
            uid, tok = token_for(PRO)
            for nid in cls.created_notes:
                call(tok, "POST", f"/notes/{nid}/reopen")
                # Notes: delete via sessions cascade not available; leave draft orphans
            for sid in cls.created_sessions:
                call(tok, "DELETE", f"/sessions/{sid}")
            # Reset writing prompt to empty
            agencies = call(tok, "GET", "/agencies")[1]
            harbor = next((a for a in agencies if a["name"] == "Harbor PRP"), None)
            if harbor:
                call(tok, "PUT", f"/agencies/{harbor['id']}/writing", {"note": "", "summary": ""})
        except Exception:
            pass


# ---------- no_skill entry status ----------
class TestNoSkillStatus:
    def test_enqueue_note_no_skill_for_worker(self, pro_tok, admin_tok):
        """For an agency on an EMR with no published admin skill, approving sets entry_status 'no_skill'."""
        uid, tok = pro_tok
        # Create TEST_cc agency on carecloud
        st, ag = call(tok, "POST", "/agencies",
                      {"name": "TEST_cc_it15", "program_type": "PRP", "emr_system": "carecloud"})
        assert st == 200, ag
        aid = ag["id"]
        try:
            st2, _ = call(tok, "PUT", f"/agencies/{aid}/emr-login", {"username": "u", "password": "p"})
            assert st2 == 200
            # Unit-style async call: fresh loop + fresh motor client
            import asyncio
            from motor.motor_asyncio import AsyncIOMotorClient
            loop = asyncio.new_event_loop()
            try:
                asyncio.set_event_loop(loop)
                async def _run():
                    mc = AsyncIOMotorClient(os.environ["MONGO_URL"])
                    mdb = mc[os.environ["DB_NAME"]]
                    a_doc = await mdb.agencies.find_one({"id": aid})
                    from automation import enqueue_note
                    fake_note = {"id": "test-nid-it15", "user_id": uid, "client_id": "c",
                                 "agency_id": aid, "kind": "note", "approved_version": 1}
                    m = {"user_id": uid, "role": "member"}
                    result = await enqueue_note(fake_note, a_doc, m)
                    job = await mdb.jobs.find_one({"note_id": "test-nid-it15"})
                    mc.close()
                    return result, job
                result, job = loop.run_until_complete(_run())
            finally:
                loop.close()
                asyncio.set_event_loop(None)
            assert result == "no_skill", result
            assert job is None
            # Admin waiting list has this EMR
            st3, waiting = call(admin_tok[1], "GET", "/skills/waiting")
            assert st3 == 200
            emr_keys = {w["emr_key"] for w in waiting}
            assert "community.carecloud.com" in emr_keys, f"carecloud missing: {emr_keys}"
        finally:
            call(tok, "DELETE", f"/agencies/{aid}")
            _sync_db.admin_notices.delete_many({"emr_key": "community.carecloud.com"})


# ---------- Landing / sign-in have no fictional wording ----------
class TestLandingWording:
    def test_root_html_has_no_fictional(self):
        import requests
        r = requests.get(BASE, timeout=20)
        assert r.status_code == 200
        html = r.text.lower()
        assert "fictional" not in html
        assert "not yet hipaa" not in html

    def test_signin_has_no_fictional(self):
        import requests
        r = requests.get(BASE + "/sign-in", timeout=20)
        assert r.status_code == 200
        html = r.text.lower()
        assert "fictional data only" not in html
        assert "fictional" not in html
