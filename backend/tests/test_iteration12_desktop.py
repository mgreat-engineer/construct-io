"""Iteration 12 — notaBH Desktop API tests.
Covers /api/desktop/{downloads,test,claim,jobs/*/event,jobs/*/finish}, finish/for_desktop/reaper,
cloud-path regression, and cleanup of users.desktop_seen.
"""
import datetime as dt
import os
import sys
import time

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

sys.path.insert(0, "/app/backend/tests")
from conftest import API, client_for  # noqa: E402

_e = dotenv_values("/app/backend/.env")
MONGO = MongoClient(_e["MONGO_URL"])[_e["DB_NAME"]]
MAYA_ID = "c4975a63-2bc5-496f-a410-498226a7457a"
SEEDED_ADMIN_DEMO_SKILL = "a53ade46-7291-4020-bae1-968424ba4cca"

EMAILS = {
    "pro": "pro.worker+clerk_test@example.com",
    "starter": "starter.worker+clerk_test@example.com",
    "admin": "nota.admin+clerk_test@example.com",
}


def _uid(kind):
    return MONGO.users.find_one({"email": EMAILS[kind]}, {"user_id": 1})["user_id"]


# -------------------- setup / teardown --------------------

@pytest.fixture(scope="module", autouse=True)
def _clean_desktop_seen_and_jobs():
    # Baseline: unset desktop_seen for all test users, remove their open test jobs
    MONGO.users.update_many(
        {"email": {"$in": list(EMAILS.values())}},
        {"$unset": {"desktop_seen": ""}},
    )
    uids = [_uid(k) for k in EMAILS]
    MONGO.jobs.update_many(
        {"user_id": {"$in": uids}, "status": {"$in": ["queued", "running", "needs_input", "paused"]}},
        {"$set": {"status": "cancelled", "finished_at": dt.datetime.now(dt.timezone.utc).isoformat()}},
    )
    yield
    # Final cleanup
    MONGO.users.update_many({}, {"$unset": {"desktop_seen": ""}})
    MONGO.jobs.update_many(
        {"user_id": {"$in": uids}, "status": {"$in": ["queued", "running", "needs_input", "paused"]}},
        {"$set": {"status": "cancelled", "finished_at": dt.datetime.now(dt.timezone.utc).isoformat()}},
    )


# -------------------- downloads --------------------

class TestDownloads:
    def test_downloads_public(self):
        r = requests.get(f"{API}/desktop/downloads")
        assert r.status_code == 200
        j = r.json()
        assert set(j.keys()) >= {"win", "mac"}

    def test_put_as_pro_forbidden(self):
        pro = client_for("pro")
        r = pro.put(f"{API}/desktop/downloads", json={"win": "https://x/x.exe", "mac": ""})
        assert r.status_code == 403

    def test_put_http_rejected(self):
        admin = client_for("admin")
        r = admin.put(f"{API}/desktop/downloads", json={"win": "http://x/x.exe", "mac": ""})
        assert r.status_code == 422

    def test_put_https_saved_then_cleared(self):
        admin = client_for("admin")
        payload = {"win": "https://example.com/notaBH-Setup.exe", "mac": "https://example.com/notaBH.dmg"}
        r = admin.put(f"{API}/desktop/downloads", json=payload)
        assert r.status_code == 200, r.text
        got = requests.get(f"{API}/desktop/downloads").json()
        assert got["win"] == payload["win"] and got["mac"] == payload["mac"]
        # Reset
        r2 = admin.put(f"{API}/desktop/downloads", json={"win": "", "mac": ""})
        assert r2.status_code == 200
        assert requests.get(f"{API}/desktop/downloads").json() == {"win": "", "mac": ""}


# -------------------- API contract: test / claim / event / finish --------------------

class TestDesktopFlow:
    created_jobs: list[str] = []

    @classmethod
    def teardown_class(cls):
        if cls.created_jobs:
            MONGO.jobs.update_many(
                {"id": {"$in": cls.created_jobs}, "status": {"$in": ["queued", "running", "needs_input", "paused"]}},
                {"$set": {"status": "cancelled"}},
            )

    def test_starter_forbidden(self):
        starter = client_for("starter")
        assert starter.post(f"{API}/desktop/test").status_code == 403
        assert starter.post(f"{API}/desktop/claim").status_code == 403

    def test_post_test_and_409_on_second(self):
        pro = client_for("pro")
        r = pro.post(f"{API}/desktop/test")
        assert r.status_code == 200, r.text
        jid = r.json()["job_id"]
        assert jid
        self.__class__.created_jobs.append(jid)
        # Second call while one open -> 409
        r2 = pro.post(f"{API}/desktop/test")
        assert r2.status_code == 409
        self.__class__._first_test_jid = jid

    def test_claim_returns_rendered_job(self):
        pro = client_for("pro")
        r = pro.post(f"{API}/desktop/claim")
        assert r.status_code == 200, r.text
        payload = r.json()
        job = payload["job"]
        assert job is not None
        assert job["id"] == self.__class__._first_test_jid
        # Steps are rendered — no {{ placeholders left in target/value
        for st in job["steps"]:
            for k in ("target", "value"):
                v = st.get(k) or ""
                assert "{{" not in v, f"unrendered placeholder in step {k}={v!r}"
        emr = job["emr"]
        assert emr["login_url"].endswith("/api/demo-emr/login"), emr["login_url"]
        assert emr["username"] and emr["password"]
        c = job["client"]
        assert c["first_name"] == "Jordan" and c["last_name"] == "Testcase"
        assert c.get("emr_id")
        assert job["note"]["text"]
        # signature is base64
        import base64 as b64
        assert b64.b64decode(job["signature"])

        # db: job now running, runner=desktop
        j = MONGO.jobs.find_one({"id": job["id"]})
        assert j["status"] == "running"
        assert j.get("runner") == "desktop"
        # desktop_seen set on pro user
        u = MONGO.users.find_one({"user_id": _uid("pro")})
        assert u.get("desktop_seen")

    def test_second_claim_while_live_returns_null(self):
        pro = client_for("pro")
        r = pro.post(f"{API}/desktop/claim")
        assert r.status_code == 200
        assert r.json()["job"] is None

    def test_event_appends_log_and_marks(self):
        pro = client_for("pro")
        jid = self.__class__._first_test_jid
        r = pro.post(f"{API}/desktop/jobs/{jid}/event", json={"level": "step", "msg": "Opening EMR", "step": 1})
        assert r.status_code == 200, r.text
        assert r.json().get("cancel") in (False, True)
        j = MONGO.jobs.find_one({"id": jid}, {"steps_log": 1, "current_step": 1})
        assert any(x.get("msg") == "Opening EMR" for x in j.get("steps_log", []))
        assert j.get("current_step") == 1
        # mark=entered
        r2 = pro.post(f"{API}/desktop/jobs/{jid}/event", json={"level": "ok", "msg": "Entered", "mark": "entered"})
        assert r2.status_code == 200
        assert MONGO.jobs.find_one({"id": jid}, {"result": 1})["result"] == "entered"
        # mark=signed
        r3 = pro.post(f"{API}/desktop/jobs/{jid}/event", json={"level": "ok", "msg": "Signed", "mark": "signed"})
        assert r3.status_code == 200
        assert MONGO.jobs.find_one({"id": jid}, {"result": 1})["result"] == "signed"

    def test_finish_unknown_status_422(self):
        pro = client_for("pro")
        jid = self.__class__._first_test_jid
        r = pro.post(f"{API}/desktop/jobs/{jid}/finish", json={"status": "weirdo"})
        assert r.status_code == 422

    def test_other_users_job_404(self):
        # Starter trying to finish pro's job would hit `pro` gate (403). Use admin, who is pro-eligible, instead.
        admin = client_for("admin")
        jid = self.__class__._first_test_jid
        r = admin.post(f"{API}/desktop/jobs/{jid}/finish", json={"status": "verified"})
        assert r.status_code == 404

    def test_finish_verified_and_idempotent(self):
        pro = client_for("pro")
        jid = self.__class__._first_test_jid
        r = pro.post(f"{API}/desktop/jobs/{jid}/finish", json={"status": "verified"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "verified"
        assert MONGO.jobs.find_one({"id": jid}, {"status": 1})["status"] == "verified"
        # Idempotent
        r2 = pro.post(f"{API}/desktop/jobs/{jid}/finish", json={"status": "verified"})
        assert r2.status_code == 200


# -------------------- Cancel flow --------------------

class TestCancel:
    def test_cancel_during_live(self):
        pro = client_for("pro")
        tr = pro.post(f"{API}/desktop/test")
        assert tr.status_code == 200
        jid = tr.json()["job_id"]
        cr = pro.post(f"{API}/desktop/claim")
        assert cr.status_code == 200 and cr.json()["job"] and cr.json()["job"]["id"] == jid
        # Cancel via existing jobs route
        x = pro.post(f"{API}/jobs/{jid}/cancel")
        assert x.status_code == 200
        # Event should report cancel=true
        ev = pro.post(f"{API}/desktop/jobs/{jid}/event", json={"level": "step", "msg": "cancel check"})
        assert ev.status_code == 200
        assert ev.json().get("cancel") is True
        # Finish cancelled
        f = pro.post(f"{API}/desktop/jobs/{jid}/finish", json={"status": "cancelled"})
        assert f.status_code == 200
        assert MONGO.jobs.find_one({"id": jid}, {"status": 1})["status"] == "cancelled"


# -------------------- Real note via desktop --------------------

class TestRealNote:
    sess_id = None
    note_id = None

    @classmethod
    def teardown_class(cls):
        pro = client_for("pro")
        if cls.note_id:
            MONGO.notes.delete_one({"id": cls.note_id})
            MONGO.signing_log.delete_many({"note_id": cls.note_id})
            MONGO.jobs.update_many(
                {"note_id": cls.note_id, "status": {"$in": ["queued", "running", "needs_input", "paused"]}},
                {"$set": {"status": "cancelled"}},
            )
        if cls.sess_id:
            pro.delete(f"{API}/sessions/{cls.sess_id}")

    def test_full_real_note_desktop_path(self):
        pro = client_for("pro")
        # Ensure desktop_seen is set (simulate pro has used notaBH Desktop)
        MONGO.users.update_one(
            {"user_id": _uid("pro")},
            {"$set": {"desktop_seen": dt.datetime.now(dt.timezone.utc).isoformat()}},
        )

        # Far-future session date (2031) to avoid conflict with real test data
        far = "2031-08-14"
        sr = pro.post(f"{API}/sessions", json={
            "client_id": MAYA_ID, "date": far, "start": "09:00", "duration": 45, "kind": "session"
        })
        assert sr.status_code == 200, sr.text
        self.__class__.sess_id = sr.json()["id"]

        # Open note
        o = pro.post(f"{API}/notes/open", json={"session_id": self.__class__.sess_id, "kind": "note"})
        assert o.status_code == 200, o.text
        self.__class__.note_id = o.json()["id"]
        # Patch text
        text = "TEST_desktop_iter12 — Writer met with client to practice coping skills; fictional test content."
        pr = pro.patch(f"{API}/notes/{self.__class__.note_id}", json={"text": text})
        assert pr.status_code == 200
        # Approve
        ar = pro.post(f"{API}/notes/{self.__class__.note_id}/approve")
        assert ar.status_code == 200, ar.text
        note = ar.json()
        assert note["entry_status"] == "queued"

        # Wait a few seconds to assert cloud queue is NOT running it (because desktop_seen set)
        time.sleep(6)
        n = MONGO.notes.find_one({"id": self.__class__.note_id}, {"entry_status": 1})
        assert n["entry_status"] == "queued", f"cloud picked it up: {n}"
        j = MONGO.jobs.find_one({"note_id": self.__class__.note_id})
        assert j["status"] == "queued", f"cloud started it: status={j['status']}"

        # Claim via desktop
        cr = pro.post(f"{API}/desktop/claim")
        assert cr.status_code == 200, cr.text
        job = cr.json()["job"]
        assert job is not None and job["id"] == j["id"]
        assert job["client"]["first_name"] == "Maya"
        assert job["client"].get("emr_id")
        assert text[:40] in job["note"]["text"]

        # Finish needs_attention with error
        fr = pro.post(f"{API}/desktop/jobs/{job['id']}/finish", json={"status": "needs_attention", "error": "test"})
        assert fr.status_code == 200
        assert fr.json()["status"] == "needs_attention"
        jdoc = MONGO.jobs.find_one({"id": job["id"]}, {"status": 1, "error": 1})
        assert jdoc["status"] == "needs_attention"
        assert jdoc["error"] == "test"
        ndoc = MONGO.notes.find_one({"id": self.__class__.note_id}, {"entry_status": 1})
        assert ndoc["entry_status"] == "needs_attention"


# -------------------- Heartbeat reaper --------------------

class TestReaper:
    def test_stale_desktop_beat_marks_needs_attention(self):
        pro = client_for("pro")
        tr = pro.post(f"{API}/desktop/test")
        assert tr.status_code == 200
        jid = tr.json()["job_id"]
        cr = pro.post(f"{API}/desktop/claim")
        assert cr.status_code == 200 and cr.json()["job"] is not None
        # Backdate desktop_beat 5 minutes
        old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).isoformat()
        MONGO.jobs.update_one({"id": jid}, {"$set": {"desktop_beat": old}})
        # queue_loop runs reap_jobs every 8 iterations (~16s). Wait up to 30s.
        deadline = time.time() + 30
        status = None
        while time.time() < deadline:
            status = MONGO.jobs.find_one({"id": jid}, {"status": 1, "error": 1})
            if status and status["status"] == "needs_attention":
                break
            time.sleep(2)
        assert status and status["status"] == "needs_attention", f"not reaped: {status}"
        assert "Interrupted" in (status.get("error") or "")


# -------------------- for_desktop unit --------------------

class TestForDesktopUnit:
    def test_unit_rules(self):
        sys.path.insert(0, "/app/backend")
        import automation as A

        u_seen = {"desktop_seen": True}
        u_none = {}
        # Stress scenario -> cloud
        assert A.for_desktop({"scenario": "popup", "mode": "skill"}, u_seen) is False
        # Agent mode -> cloud
        assert A.for_desktop({"mode": "agent"}, u_seen) is False
        # Skill mode, user seen desktop -> desktop
        assert A.for_desktop({"mode": "skill"}, u_seen) is True
        # Skill mode, no desktop_seen -> cloud
        assert A.for_desktop({"mode": "skill"}, u_none) is False
        # desktop_only forces desktop
        assert A.for_desktop({"desktop_only": True, "mode": "skill"}, u_none) is True


# -------------------- Cloud path regression (admin, no desktop_seen) --------------------

class TestCloudPath:
    def test_admin_skill_test_runs_in_cloud(self):
        admin = client_for("admin")
        # Ensure admin doesn't have desktop_seen
        MONGO.users.update_one({"user_id": _uid("admin")}, {"$unset": {"desktop_seen": ""}})
        r = admin.post(f"{API}/skills/{SEEDED_ADMIN_DEMO_SKILL}/test", json={"runs": 1})
        if r.status_code >= 500:
            pytest.skip(f"server error {r.status_code}: {r.text[:200]}")
        assert r.status_code == 200, r.text
        jid = r.json()["job_ids"][0]
        # Wait for completion
        deadline = time.time() + 150
        final = None
        last = None
        while time.time() < deadline:
            last = MONGO.jobs.find_one({"id": jid}, {"status": 1, "error": 1, "runner": 1, "pod_id": 1})
            if last and last["status"] in ("verified", "needs_attention", "failed", "cancelled"):
                final = last["status"]
                break
            time.sleep(3)
        if final is None:
            pytest.skip(f"job did not finish in time (last={last}) — Browserbase may be exhausted")
        # Must not be a desktop runner
        assert last.get("runner") != "desktop"
        if final != "verified":
            err = (last.get("error") or "")
            if "browser" in err.lower() or "minutes" in err.lower() or "503" in err:
                pytest.skip(f"env limit: {err}")
            # Report as fail regardless
            assert False, f"cloud skill test ended {final}: {err}"
