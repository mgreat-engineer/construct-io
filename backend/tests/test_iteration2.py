"""Iteration 2 regression: admin skill teach->test->publish, skill delete, duplicate check w/ start time,
archived exclusion, EMR URL SSRF validation, job collapse, 12h conflict msg, misc 422/404."""
import random
import time

import pytest

from conftest import API

RUN = f"{random.randint(1000, 9999)}"
_M, _D = random.randint(1, 12), random.randint(1, 27)
DAY = f"2028-{_M:02d}-{_D:02d}"
STATE = {}


def wait_job(s, job_id, timeout=180):
    j = None
    for _ in range(timeout // 3):
        time.sleep(3)
        j = s.get(f"{API}/jobs/{job_id}").json()
        if j["status"] not in ("queued", "running", "paused"):
            return j
    return j


def wait_note_job(s, note_id, timeout=180):
    j = None
    for _ in range(timeout // 3):
        time.sleep(3)
        j = next((x for x in s.get(f"{API}/jobs").json()["jobs"] if x.get("note_id") == note_id), None)
        if j and j["status"] not in ("queued", "running", "paused"):
            return j
    return j


def demo_agency(pro):
    return next(a for a in pro.get(f"{API}/agencies").json() if a["emr_system"] == "nota_demo" and a["emr_connected"])


# ---------- admin skill studio: teach -> test -> publish; delete ----------
class TestAdminSkill:
    def test_teach_test_publish(self, admin):
        name = f"TEST_admin_entry_it2_{RUN}"
        r = admin.post(f"{API}/skills", json={"name": name, "kind": "entry"})
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        STATE["admin_sid"] = sid
        assert r.json()["emr_key"] == "nota-demo" and r.json()["status"] == "draft"
        assert admin.post(f"{API}/skills/{sid}/publish").status_code == 409
        t = admin.post(f"{API}/skills/{sid}/teach", json={"description": "Sign in, search for the client by last name and match date of birth, open the chart, click New note, choose the note type, enter date, start time, end time and the note text, save it, then sign with my saved signature and make sure it says Signed."}, timeout=180)
        assert t.status_code == 200, t.text
        steps = t.json()["steps"]
        STATE["steps"] = steps
        print("STEPS", steps)
        assert len(steps) >= 5
        assert steps[0]["action"] == "goto" and steps[0].get("value")
        assert admin.put(f"{API}/skills/{sid}", json={"name": name, "kind": "entry", "steps": steps}).status_code == 200
        tj = admin.post(f"{API}/skills/{sid}/test", json={"runs": 1})
        assert tj.status_code == 200, tj.text
        j = wait_job(admin, tj.json()["job_ids"][0])
        STATE["job"] = j
        assert j["status"] == "verified", (j.get("error"), [l["msg"] for l in j["steps_log"][-6:]])
        assert admin.get(f"{API}/skills/{sid}").json()["last_test_passed"] is True
        p = admin.post(f"{API}/skills/{sid}/publish")
        assert p.status_code == 200, p.text
        sk = admin.get(f"{API}/skills/{sid}").json()
        assert sk["status"] == "published" and sk["published_snapshot"]["steps"] == steps

    def test_published_delete_409(self, admin):
        sid = STATE.get("admin_sid")
        if not sid:
            pytest.skip("no skill")
        assert admin.delete(f"{API}/skills/{sid}").status_code == 409
        seed = next(s for s in admin.get(f"{API}/skills").json() if s["name"] == "notaBH Demo EMR · Note entry")
        assert admin.delete(f"{API}/skills/{seed['id']}").status_code == 409

    def test_delete_draft(self, admin, pro):
        r = admin.post(f"{API}/skills", json={"name": f"TEST_admin_del_{RUN}", "kind": "format"})
        sid = r.json()["id"]
        assert admin.delete(f"{API}/skills/{sid}").status_code == 200
        assert admin.get(f"{API}/skills/{sid}").status_code == 404
        w = pro.post(f"{API}/skills", json={"name": f"TEST_w_del_{RUN}", "kind": "format", "emr_key": "nota-demo"}).json()
        assert admin.delete(f"{API}/skills/{w['id']}").status_code == 404  # admin cannot delete worker private skill
        assert pro.delete(f"{API}/skills/{w['id']}").status_code == 200
        assert pro.get(f"{API}/skills/{w['id']}").status_code == 404
        assert pro.delete(f"{API}/skills/nonexistent").status_code == 404


# ---------- duplicate check includes start time; jobs collapse; 12h conflict ----------
class TestDuplicateAndJobs:
    def test_same_day_two_sessions_verified(self, pro):
        ag = demo_agency(pro)
        c = pro.post(f"{API}/clients", json={"first_name": "TEST_Dup", "last_name": f"Two{RUN}", "dob": "1981-02-03", "agency_id": ag["id"]}).json()
        STATE["dup_client"] = c["id"]
        nids = []
        for start in ("09:00", "14:00"):
            s = pro.post(f"{API}/sessions", json={"client_id": c["id"], "date": DAY, "start": start, "duration": 60})
            assert s.status_code == 200, s.text
            n = pro.post(f"{API}/notes/open", json={"session_id": s.json()["id"]}).json()
            pro.patch(f"{API}/notes/{n['id']}", json={"text": f"TEST_ Writer met with client at {start}; practiced coping skills; client engaged."})
            ap = pro.post(f"{API}/notes/{n['id']}/approve").json()
            assert ap["entry_status"] == "queued", ap
            nids.append(n["id"])
        for nid in nids:
            j = wait_note_job(pro, nid)
            assert j and j["status"] == "verified", (nid, j)

    def test_conflict_12h(self, pro):
        cid = STATE["dup_client"]
        r = pro.post(f"{API}/sessions", json={"client_id": cid, "date": DAY, "start": "14:30", "duration": 30})
        assert r.status_code == 409
        assert "2:00 PM" in r.text and "3:00 PM" in r.text, r.text

    def test_jobs_one_per_note(self, pro):
        jobs = pro.get(f"{API}/jobs").json()["jobs"]
        nids = [j["note_id"] for j in jobs if j.get("note_id")]
        assert len(nids) == len(set(nids))


# ---------- archived clients excluded ----------
class TestArchived:
    def test_archived_excluded(self, pro):
        ag = demo_agency(pro)
        c = pro.post(f"{API}/clients", json={"first_name": "TEST_Arch", "last_name": f"Ive{RUN}", "dob": "1970-01-01", "agency_id": ag["id"]}).json()
        s = pro.post(f"{API}/sessions", json={"client_id": c["id"], "date": DAY, "start": "18:00", "duration": 30}).json()
        n = pro.post(f"{API}/notes/open", json={"session_id": s["id"]}).json()
        h1 = pro.get(f"{API}/home").json()
        assert any(x["id"] == n["id"] for x in pro.get(f"{API}/notes").json())
        assert pro.delete(f"{API}/clients/{c['id']}").status_code == 200
        h2 = pro.get(f"{API}/home").json()
        print("HOME", h1, h2)
        assert h2["clients"] == h1["clients"] - 1
        assert not any(x["id"] == n["id"] for x in pro.get(f"{API}/notes").json())
        ss = pro.get(f"{API}/sessions", params={"start": DAY, "end": DAY}).json()
        assert not any(x["id"] == s["id"] for x in ss)


# ---------- agency EMR URL validation ----------
class TestEmrUrl:
    @pytest.mark.parametrize("url", ["http://emr.example.com/login", "https://localhost/login", "https://127.0.0.1/", "https://169.254.169.254/latest", "https://10.0.0.1/", "https://[::1]/"])
    def test_bad_urls(self, pro, url):
        r = pro.post(f"{API}/agencies", json={"name": f"TEST_url_{RUN}", "emr_system": "other", "emr_url": url})
        assert r.status_code == 422, (url, r.status_code, r.text)

    def test_good_url_and_update(self, pro):
        ags = pro.get(f"{API}/agencies").json()
        if len(ags) >= 3:
            pytest.skip("agency cap reached")
        r = pro.post(f"{API}/agencies", json={"name": f"TEST_url_ok_{RUN}", "emr_system": "other", "emr_url": "https://example.com"})
        assert r.status_code == 200, r.text
        aid = r.json()["id"]
        try:
            u = pro.put(f"{API}/agencies/{aid}", json={"name": f"TEST_url_ok_{RUN}", "emr_system": "other", "emr_url": "https://127.0.0.1"})
            assert u.status_code == 422, u.text
        finally:
            assert pro.delete(f"{API}/agencies/{aid}").status_code == 200


# ---------- misc ----------
class TestMisc:
    def test_summary_bad_month(self, pro):
        cid = pro.get(f"{API}/clients").json()[0]["id"]
        for mth in ["2026-13", "abc", "2026-1"]:
            assert pro.post(f"{API}/notes/open", json={"kind": "summary", "client_id": cid, "month": mth}).status_code == 422

    def test_delete_bad_document(self, pro):
        assert pro.delete(f"{API}/documents/does-not-exist").status_code == 404
