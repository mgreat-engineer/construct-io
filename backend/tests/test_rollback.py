"""Iteration 3: rollback flow, stress requirement for publish, 403 for pro, client emr_id, pro worker emr_id regression."""
import sys
import time
import pytest

sys.path.insert(0, "/app/backend/tests")
sys.path.insert(0, "/app/backend")
from conftest import client_for, API  # noqa: E402
from automation import DEMO_ENTRY_STEPS  # noqa: E402


def poll_job(sess, jid, timeout=180):
    for _ in range(timeout // 2):
        time.sleep(2)
        j = sess.get(f"{API}/jobs/{jid}").json()
        if j["status"] not in ("queued", "running", "paused", "needs_input"):
            return j
    return j


def run_plain_test(sess, sid):
    r = sess.post(f"{API}/skills/{sid}/test", json={"runs": 1})
    assert r.status_code == 200, r.text
    jid = r.json()["job_ids"][0] if "job_ids" in r.json() else r.json().get("job_id")
    # try both schemas
    if not jid:
        jid = r.json().get("jobs", [{}])[0].get("id")
    assert jid
    j = poll_job(sess, jid)
    return j


def run_stress_and_wait(sess, sid, timeout=600):
    r = sess.post(f"{API}/skills/{sid}/stress")
    assert r.status_code == 200, r.text
    for _ in range(timeout // 3):
        time.sleep(3)
        rows = sess.get(f"{API}/skills/{sid}/stress").json()
        if all(x["status"] in ("passed", "failed") for x in rows):
            return rows
    return rows


# ---------- rollback flow ----------
class TestRollbackFlow:
    sid = None
    admin = None

    @classmethod
    def setup_class(cls):
        cls.admin = client_for("admin")
        r = cls.admin.post(f"{API}/skills", json={
            "name": "TEST_rollback", "kind": "entry", "steps": DEMO_ENTRY_STEPS,
        })
        assert r.status_code == 200, r.text
        cls.sid = r.json()["id"]

    def test_01_plain_test_verified(self):
        j = run_plain_test(self.admin, self.sid)
        assert j["status"] == "verified", f"plain test {j['status']} {j.get('error')}"

    def test_02_publish_blocked_without_stress(self):
        r = self.admin.post(f"{API}/skills/{self.sid}/publish")
        assert r.status_code == 409
        assert "stress" in r.text.lower() or "four" in r.text.lower()

    def test_03_stress_all_passed(self):
        rows = run_stress_and_wait(self.admin, self.sid)
        for row in rows:
            assert row["status"] == "passed", f"{row['scenario']} {row['status']} {row.get('detail')}"
        # wrong_client detail must mention EMR ID mismatch
        wc = next(r for r in rows if r["scenario"] == "wrong_client")
        detail = (wc.get("detail") or "").lower()
        assert "emr" in detail or "id" in detail, f"wrong_client detail: {wc.get('detail')}"
        # heal log entries for the other three scenarios
        for scen in ("expired_login", "popup", "changed_button"):
            row = next(r for r in rows if r["scenario"] == scen)
            j = self.admin.get(f"{API}/jobs/{row['job_id']}").json()
            levels = [l["level"] for l in j.get("steps_log", [])]
            assert "heal" in levels, f"{scen} missing heal log entries: {levels}"

    def test_04_publish_v1(self):
        r = self.admin.post(f"{API}/skills/{self.sid}/publish")
        assert r.status_code == 200, r.text
        sk = self.admin.get(f"{API}/skills/{self.sid}").json()
        assert sk["live_version"] == 1

    def test_05_edit_bumps_to_v2(self):
        sk = self.admin.get(f"{API}/skills/{self.sid}").json()
        steps = [dict(s) for s in sk["steps"]]
        steps[0]["note"] = "touched v2"
        r = self.admin.put(f"{API}/skills/{self.sid}", json={
            "name": sk["name"], "kind": sk["kind"], "steps": steps,
            "instructions": sk.get("instructions", ""), "description": sk.get("description", ""),
            "program": sk.get("program", ""),
        })
        assert r.status_code == 200, r.text
        assert r.json()["version"] == 2

    def test_06_publish_blocks_until_v2_tests_pass(self):
        r = self.admin.post(f"{API}/skills/{self.sid}/publish")
        assert r.status_code == 409
        # run plain test + stress on v2
        j = run_plain_test(self.admin, self.sid)
        assert j["status"] == "verified"
        # stress once more
        r = self.admin.post(f"{API}/skills/{self.sid}/publish")
        assert r.status_code == 409, "publish should still be blocked before stress on v2"
        rows = run_stress_and_wait(self.admin, self.sid)
        for row in rows:
            assert row["status"] == "passed", f"v2 {row['scenario']} {row['status']}"
        r = self.admin.post(f"{API}/skills/{self.sid}/publish")
        assert r.status_code == 200, r.text

    def test_07_history_has_v1_and_v2(self):
        sk = self.admin.get(f"{API}/skills/{self.sid}").json()
        assert sk["live_version"] == 2
        versions = [h["version"] for h in sk["published_history"]]
        assert 1 in versions and 2 in versions, versions

    def test_08_rollback_to_v1(self):
        r = self.admin.post(f"{API}/skills/{self.sid}/rollback", json={"version": 1})
        assert r.status_code == 200, r.text
        sk = r.json()
        assert sk["version"] == 3
        assert sk["live_version"] == 3
        assert sk["status"] == "published"
        # fetch full snap via raw db-ish read is not available, but verify via GET
        full = self.admin.get(f"{API}/skills/{self.sid}").json()
        assert full["live_version"] == 3
        # compare steps against v1 history steps count
        v1 = next(h for h in full["published_history"] if h["version"] == 1)
        v3 = next(h for h in full["published_history"] if h["version"] == 3)
        assert v3.get("restored_from") == 1
        assert v3["steps"] == v1["steps"]  # step count matches

    def test_09_rollback_to_live_409(self):
        r = self.admin.post(f"{API}/skills/{self.sid}/rollback", json={"version": 3})
        assert r.status_code == 409

    def test_10_rollback_unknown_404(self):
        r = self.admin.post(f"{API}/skills/{self.sid}/rollback", json={"version": 999})
        assert r.status_code == 404

    def test_11_pro_forbidden(self):
        pro = client_for("pro")
        r = pro.post(f"{API}/skills/{self.sid}/rollback", json={"version": 1})
        assert r.status_code in (403, 404)  # pro doesn't own admin skill; rollback requires admin role
        r = pro.post(f"{API}/skills/agent-test")
        assert r.status_code == 403


# ---------- clients emr_id ----------
class TestClientEmrId:
    cid = None

    @classmethod
    def setup_class(cls):
        cls.pro = client_for("pro")
        agencies = cls.pro.get(f"{API}/agencies").json()
        cls.aid = agencies[0]["id"]

    def test_01_create_with_emr_id(self):
        r = self.pro.post(f"{API}/clients", json={
            "first_name": "TEST_Emr", "last_name": "Patient", "dob": "1990-05-05",
            "agency_id": self.aid, "emr_id": "MRN-TEST-001",
        })
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["emr_id"] == "MRN-TEST-001"
        TestClientEmrId.cid = data["id"]

    def test_02_get_returns_emr_id(self):
        r = self.pro.get(f"{API}/clients/{self.cid}")
        assert r.status_code == 200
        assert r.json()["emr_id"] == "MRN-TEST-001"

    def test_03_put_updates_emr_id(self):
        c = self.pro.get(f"{API}/clients/{self.cid}").json()
        payload = {k: c[k] for k in ("first_name", "last_name", "dob", "agency_id", "program", "address") if k in c}
        payload["emr_id"] = "MRN-TEST-002"
        r = self.pro.put(f"{API}/clients/{self.cid}", json=payload)
        assert r.status_code == 200, r.text
        assert r.json()["emr_id"] == "MRN-TEST-002"
        # GET to verify persistence
        assert self.pro.get(f"{API}/clients/{self.cid}").json()["emr_id"] == "MRN-TEST-002"

    @classmethod
    def teardown_class(cls):
        if cls.cid:
            cls.pro.delete(f"{API}/clients/{cls.cid}")


# ---------- pro worker: emr_id required for Maya Rivera note send ----------
class TestMayaEmrIdGating:
    @classmethod
    def setup_class(cls):
        cls.pro = client_for("pro")
        clients = cls.pro.get(f"{API}/clients").json()
        cls.maya = next((c for c in clients if c["first_name"] == "Maya" and c["last_name"] == "Rivera"), None)
        assert cls.maya, "Maya Rivera not found"
        cls.original_emr = cls.maya.get("emr_id", "")
        assert cls.original_emr, f"Maya emr_id must be backfilled, got {cls.original_emr!r}"

    def _put_emr(self, value):
        c = self.pro.get(f"{API}/clients/{self.maya['id']}").json()
        payload = {k: c[k] for k in ("first_name", "last_name", "dob", "agency_id", "program", "address") if k in c}
        payload["emr_id"] = value
        r = self.pro.put(f"{API}/clients/{self.maya['id']}", json=payload)
        assert r.status_code == 200, r.text

    def test_01_emr_id_backfilled(self):
        assert self.original_emr

    def _find_latest_maya_job(self, since_ts):
        jobs = self.pro.get(f"{API}/jobs").json()["jobs"]
        for j in jobs:
            if j.get("client_id") == self.maya["id"] and j.get("created_at", "") > since_ts:
                return j["id"]
        return None

    def _new_session_note(self):
        # Create a fresh session for Maya today+random slot
        import datetime as _dt
        import random as _r
        d = (_dt.date.today() + _dt.timedelta(days=_r.randint(60, 300))).isoformat()
        hh = _r.randint(13, 16)
        r = self.pro.post(f"{API}/sessions", json={
            "client_id": self.maya["id"], "agency_id": self.maya["agency_id"],
            "date": d, "start": f"{hh:02d}:00", "end": f"{hh:02d}:30",
            "kind": "session",
        })
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        r = self.pro.post(f"{API}/notes/open", json={"kind": "note", "session_id": sid})
        assert r.status_code == 200, r.text
        n = r.json()
        # fill text
        r = self.pro.patch(f"{API}/notes/{n['id']}", json={"text": "TEST_emr worked with client on coping skills today.", "input_text": "coping"})
        assert r.status_code == 200, r.text
        return n["id"]

    def test_02_blank_emr_blocks_send(self):
        self._put_emr("")
        try:
            import time as _t
            since = "2020-01-01"
            nid = self._new_session_note()
            r = self.pro.post(f"{API}/notes/{nid}/approve")
            assert r.status_code == 200, r.text
            _t.sleep(2)
            jid = self._find_latest_maya_job(since)
            assert jid, "No job enqueued after approve"
            j = poll_job(self.pro, jid, timeout=180)
            assert j["status"] == "needs_attention", f"expected needs_attention, got {j['status']} err={j.get('error')}"
            msg = (j.get("error") or "") + " ".join(l.get("msg", "") for l in j.get("steps_log", []))
            assert "emr" in msg.lower() or "id" in msg.lower(), f"message should mention EMR ID: {msg[:400]}"
        finally:
            self._put_emr(self.original_emr)

    def test_03_restore(self):
        c = self.pro.get(f"{API}/clients/{self.maya['id']}").json()
        assert c["emr_id"] == self.original_emr
