"""Nota Pro backend regression tests (auth, agencies, signature, clients, sessions, notes, queue, browser, skills, admin)."""
import io
import json
import random
import time

import pytest
import requests

from conftest import API

RUN = f"{random.randint(1000, 9999)}"
_M, _D = random.randint(1, 12), random.randint(1, 27)
DAY = f"2027-{_M:02d}-{_D:02d}"
DAY2 = f"2027-{_M:02d}-{_D + 1:02d}"  # demo EMR duplicate check is per client+date
STATE = {}
PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


def wait_job(s, note_id=None, job_id=None, timeout=150):
    for _ in range(timeout // 3):
        time.sleep(3)
        jobs = s.get(f"{API}/jobs").json()["jobs"]
        j = next((x for x in jobs if (job_id and x["id"] == job_id) or (note_id and x.get("note_id") == note_id)), None)
        if j and j["status"] not in ("queued", "running", "paused"):
            return j
    return j


# ---------- auth / plan gating ----------
class TestAuth:
    def test_no_token_401(self):
        for p in ["/me", "/clients", "/jobs", "/admin/overview"]:
            assert requests.get(API + p).status_code == 401, p

    def test_me(self, pro):
        r = pro.get(f"{API}/me")
        assert r.status_code == 200
        d = r.json()
        assert d["email"] == "pro.worker+clerk_test@example.com" and d["is_pro"] is True
        assert all("emr_password_enc" not in a for a in d["agencies"])

    def test_new_worker_402(self, neww):
        assert neww.get(f"{API}/me").status_code == 200
        assert neww.get(f"{API}/clients").status_code == 402

    def test_starter_pro_routes_403(self, starter):
        assert starter.get(f"{API}/jobs").status_code == 403
        assert starter.get(f"{API}/skills").status_code == 403
        assert starter.post(f"{API}/browser/open").status_code == 403
        assert starter.get(f"{API}/clients").status_code == 200

    def test_admin_routes_403_for_worker(self, pro, admin):
        for p in ["/admin/overview", "/admin/automation", "/admin/audit", "/admin/users"]:
            assert pro.get(API + p).status_code == 403, p
            r = admin.get(API + p)
            assert r.status_code == 200, p
        assert "users" in admin.get(f"{API}/admin/users").json()


# ---------- agencies / signature ----------
class TestAgencies:
    def test_create_validation_and_cap(self, pro):
        r = pro.post(f"{API}/agencies", json={"name": f"TEST_bad_{RUN}", "emr_system": "other", "emr_url": "notaurl"})
        assert r.status_code == 422
        existing = pro.get(f"{API}/agencies").json()
        created = []
        for i in range(3 - len(existing)):
            r = pro.post(f"{API}/agencies", json={"name": f"TEST_ag{i}_{RUN}", "emr_system": "other", "emr_url": "https://emr.example.org/login"})
            assert r.status_code == 200, r.text
            assert r.json()["emr_key"] == "emr.example.org"
            created.append(r.json()["id"])
        r = pro.post(f"{API}/agencies", json={"name": f"TEST_over_{RUN}", "emr_system": "nota_demo"})
        assert r.status_code == 409
        # EMR login on a TEST agency never echoes password
        if created:
            r = pro.put(f"{API}/agencies/{created[0]}/emr-login", json={"username": f"test_{RUN}", "password": "Secret#1"})
            assert r.status_code == 200
            ag = next(a for a in pro.get(f"{API}/agencies").json() if a["id"] == created[0])
            assert ag["emr_connected"] is True and "emr_password_enc" not in ag and "Secret#1" not in json.dumps(ag)
        for aid in created:
            assert pro.delete(f"{API}/agencies/{aid}").status_code == 200

    def test_signature(self, starter):
        assert starter.put(f"{API}/me/signature", json={"data_url": "data:image/jpeg;base64,xx"}).status_code == 422
        assert starter.put(f"{API}/me/signature", json={"data_url": PNG}).status_code == 200
        r = starter.get(f"{API}/me/signature")
        assert r.status_code == 200 and r.json()["data_url"].startswith("data:image/png;base64,")


# ---------- clients / intake / documents / sessions / starter approve ----------
class TestClientsStarter:
    def test_client_crud_intake_docs(self, starter, pro):
        ags = starter.get(f"{API}/agencies").json()
        ag = next((a for a in ags if a["name"].startswith("TEST_starter")), None)
        if not ag:
            ag = starter.post(f"{API}/agencies", json={"name": f"TEST_starter_{RUN}", "emr_system": "nota_demo"}).json()
        STATE["s_ag"] = ag["id"]
        c = starter.post(f"{API}/clients", json={"first_name": "TEST_Ann", "last_name": f"Lee{RUN}", "dob": "1980-01-02", "agency_id": ag["id"]})
        assert c.status_code == 200
        cid = c.json()["id"]
        STATE["s_client"] = cid
        g = starter.get(f"{API}/clients/{cid}")
        assert g.status_code == 200 and g.json()["slots"] == 6 and g.json()["age_group"] == "adult"
        # isolation
        assert pro.get(f"{API}/clients/{cid}").status_code == 404
        # document upload/download
        up = starter.post(f"{API}/clients/{cid}/documents", files={"file": ("intake.txt", io.BytesIO(b"Ann likes cooking; goal: find a job."), "text/plain")})
        assert up.status_code == 200, up.text
        did = up.json()["id"]
        assert starter.post(f"{API}/clients/{cid}/documents", files={"file": ("x.exe", io.BytesIO(b"MZ"), "application/octet-stream")}).status_code == 422
        dl = starter.get(f"{API}/documents/{did}/download")
        assert dl.status_code == 200 and b"cooking" in dl.content
        assert pro.get(f"{API}/documents/{did}/download").status_code == 404
        # intake via AI
        r = starter.post(f"{API}/clients/{cid}/intake", json={"text": "Ann has depression, lives with sister, wants a part-time job and to manage money.", "document_ids": [did]}, timeout=120)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["summary"] and len(d["items"]) >= 1 and len(d["goals"]) >= 1
        assert starter.put(f"{API}/clients/{cid}/memory", json={"summary": d["summary"], "items": d["items"]}).status_code == 200
        assert starter.put(f"{API}/clients/{cid}/goals", json={"goals": d["goals"]}).status_code == 200
        g = starter.get(f"{API}/clients/{cid}").json()
        assert len(g["goals"]) == len([x for x in d["goals"] if x.get("text")]) and g["memory"]["summary"] == d["summary"]

    def test_sessions_conflict_and_month(self, starter):
        cid = STATE["s_client"]
        minor = starter.post(f"{API}/clients", json={"first_name": "TEST_Kid", "last_name": f"Lee{RUN}", "dob": "2016-05-05", "agency_id": STATE["s_ag"]}).json()
        s = starter.post(f"{API}/sessions", json={"client_id": cid, "date": DAY, "start": "09:15", "duration": 50})
        assert s.status_code == 200, s.text
        assert s.json()["end"] == "10:05"
        STATE["s_sess"] = s.json()["id"]
        c = starter.post(f"{API}/sessions", json={"client_id": minor["id"], "date": DAY, "start": "10:00", "duration": 30})
        assert c.status_code == 409
        ok = starter.post(f"{API}/sessions", json={"client_id": minor["id"], "date": DAY, "start": "10:05", "duration": 30})
        assert ok.status_code == 200
        prep = starter.post(f"{API}/sessions", json={"client_id": cid, "date": DAY, "start": "13:00", "kind": "summary_prep"})
        assert prep.status_code == 200 and prep.json()["duration"] == 30 and prep.json()["end"] == "13:30"
        assert starter.get(f"{API}/clients/{cid}/month", params={"month": DAY[:7]}).json()["slots"] == 6
        mm = starter.get(f"{API}/clients/{minor['id']}/month", params={"month": DAY[:7]}).json()
        assert mm["slots"] == 3 and mm["age_group"] == "minor"

    def test_note_open_patch_approve_starter(self, starter):
        n1 = starter.post(f"{API}/notes/open", json={"session_id": STATE["s_sess"]}).json()
        n2 = starter.post(f"{API}/notes/open", json={"session_id": STATE["s_sess"]}).json()
        assert n1["id"] == n2["id"]
        nid = n1["id"]
        assert starter.post(f"{API}/notes/{nid}/approve").status_code == 422
        assert starter.patch(f"{API}/notes/{nid}", json={"chips": ["Budgeting"], "input_text": "bills", "text": "TEST_ writer met with client."}).status_code == 200
        ap = starter.post(f"{API}/notes/{nid}/approve")
        assert ap.status_code == 200
        assert ap.json()["status"] == "approved" and ap.json()["entry_status"] == "ready"
        assert starter.patch(f"{API}/notes/{nid}", json={"text": "edit"}).status_code == 409
        log = starter.get(f"{API}/notes/{nid}/signing-log").json()
        assert any(x["event"] == "authorized" for x in log)
        assert starter.post(f"{API}/notes/{nid}/reopen").status_code == 200
        assert starter.get(f"{API}/notes/{nid}").json()["status"] == "draft"


# ---------- pro: generate, approve -> queue -> verified, queue controls, summary ----------
class TestProFlow:
    def test_generate_and_auto_entry(self, pro):
        ag = next(a for a in pro.get(f"{API}/agencies").json() if a["emr_system"] == "nota_demo" and a["emr_connected"])
        c = pro.post(f"{API}/clients", json={"first_name": "TEST_Pat", "last_name": f"Gray{RUN}", "dob": "1975-07-07", "agency_id": ag["id"]}).json()
        STATE["p_client"] = c["id"]
        s = pro.post(f"{API}/sessions", json={"client_id": c["id"], "date": DAY, "start": "15:00", "duration": 60}).json()
        n = pro.post(f"{API}/notes/open", json={"session_id": s["id"]}).json()
        STATE["p_note"] = n["id"]
        pro.patch(f"{API}/notes/{n['id']}", json={"chips": ["Coping skills"], "input_text": "grounding"})
        r = pro.post(f"{API}/notes/{n['id']}/generate", stream=True, timeout=180)
        assert r.status_code == 200 and "text/event-stream" in r.headers["content-type"]
        toks, done = 0, False
        for line in r.iter_lines():
            if line.startswith(b"data: "):
                ev = json.loads(line[6:])
                assert "error" not in ev, ev
                toks += "t" in ev
                done = done or ev.get("done")
        assert done and toks > 3
        note = pro.get(f"{API}/notes/{n['id']}").json()
        low = note["text"].lower()
        assert note["text"] and "not stated" not in low and "not provided" not in low
        assert note["versions"][-1]["source"] == "ai"
        ap = pro.post(f"{API}/notes/{n['id']}/approve").json()
        assert ap["entry_status"] == "queued", ap.get("entry_status")
        assert pro.post(f"{API}/notes/{n['id']}/reopen").status_code == 409
        j = wait_job(pro, note_id=n["id"])
        assert j and j["status"] == "verified", j
        assert pro.get(f"{API}/notes/{n['id']}").json()["entry_status"] == "verified"
        assert pro.post(f"{API}/notes/{n['id']}/reopen").status_code == 409

    def test_queue_pause_cancel_retry(self, pro):
        cid = STATE["p_client"]
        s = pro.post(f"{API}/sessions", json={"client_id": cid, "date": DAY2, "start": "17:00", "duration": 30}).json()
        n = pro.post(f"{API}/notes/open", json={"session_id": s["id"]}).json()
        pro.patch(f"{API}/notes/{n['id']}", json={"text": "TEST_ Writer met with client and practiced coping skills; client engaged well."})
        try:
            assert pro.post(f"{API}/queue/pause").json()["paused"] is True
            assert pro.post(f"{API}/notes/{n['id']}/approve").json()["entry_status"] == "queued"
            time.sleep(6)
            jobs = pro.get(f"{API}/jobs").json()
            assert jobs["paused"] is True
            j = next(x for x in jobs["jobs"] if x.get("note_id") == n["id"])
            assert j["status"] == "queued"
            assert pro.post(f"{API}/jobs/{j['id']}/cancel").status_code == 200
            assert pro.get(f"{API}/jobs/{j['id']}").json()["status"] == "cancelled"
            assert pro.get(f"{API}/notes/{n['id']}").json()["entry_status"] == "ready"
            r = pro.post(f"{API}/jobs/{j['id']}/retry")
            assert r.status_code == 200 and r.json()["entry_status"] == "queued"
        finally:
            pro.post(f"{API}/queue/resume")
        j2 = wait_job(pro, note_id=n["id"])
        assert j2["status"] == "verified", j2

    def test_monthly_summary(self, pro):
        cid = STATE["p_client"]
        a = pro.post(f"{API}/notes/open", json={"kind": "summary", "client_id": cid, "month": DAY[:7]}).json()
        b = pro.post(f"{API}/notes/open", json={"kind": "summary", "client_id": cid, "month": DAY[:7]}).json()
        assert a["id"] == b["id"] and a["kind"] == "summary"
        r = pro.post(f"{API}/notes/{a['id']}/generate", stream=True, timeout=180)
        body = b"".join(r.iter_content(None))
        assert b'"done": true' in body
        assert len(pro.get(f"{API}/notes/{a['id']}").json()["text"]) > 200


# ---------- cloud browser ----------
class TestBrowser:
    def test_open_frame_block(self, pro):
        r = pro.post(f"{API}/browser/open", timeout=60)
        assert r.status_code == 200 and "demo-emr" in r.json()["url"]
        f = pro.get(f"{API}/browser/frame", timeout=60)
        assert f.status_code == 200 and f.headers["content-type"] == "image/jpeg" and f.content[:2] == b"\xff\xd8"
        assert "demo-emr.nota" in f.headers.get("x-page-url", "")
        b = pro.post(f"{API}/browser/open", json={"url": "https://example.com"}, timeout=60)
        assert b.status_code == 422, b.text


# ---------- skills ----------
class TestSkills:
    def test_worker_skills(self, pro):
        sk = pro.get(f"{API}/skills").json()
        assert any(s["name"] == "notaBH Demo EMR · Note entry" and s.get("readonly") for s in sk)
        assert pro.post(f"{API}/skills", json={"name": f"TEST_x_{RUN}", "emr_key": "someone-else.com"}).status_code == 403
        r = pro.post(f"{API}/skills", json={"name": f"TEST_mine_{RUN}", "kind": "format", "emr_key": "nota-demo"})
        assert r.status_code == 200 and r.json()["owner"] == pro.uid
        assert pro.post(f"{API}/skills/{r.json()['id']}/publish").status_code == 403

    def test_admin_teach_test_publish(self, admin):
        r = admin.post(f"{API}/skills", json={"name": f"TEST_admin_entry_{RUN}", "kind": "entry"})
        assert r.status_code == 200
        sid = r.json()["id"]
        assert admin.post(f"{API}/skills/{sid}/publish").status_code == 409
        t = admin.post(f"{API}/skills/{sid}/teach", json={"description": "Log in, find the client by name and date of birth, open their chart, click New note, pick the note type, fill date, start and end time and note text, save, then sign with my signature and confirm it shows Signed."}, timeout=180)
        assert t.status_code == 200, t.text
        steps = t.json()["steps"]
        assert len(steps) >= 5
        assert admin.put(f"{API}/skills/{sid}", json={"name": f"TEST_admin_entry_{RUN}", "kind": "entry", "steps": steps}).status_code == 200
        tj = admin.post(f"{API}/skills/{sid}/test", json={"runs": 1}).json()
        j = wait_job(admin, job_id=tj["job_ids"][0], timeout=180)
        STATE["admin_test_job"] = j
        assert j["status"] == "verified", j
        assert admin.get(f"{API}/skills/{sid}").json()["last_test_passed"] is True
        # NOTE: publish success not executed to avoid replacing the live published entry skill.
