"""Iteration 4 regression: notaBH encryption wrapper, idle sign-out, client export/purge, admin Compliance tab, access trail, retention, cron."""
import io
import os
import random
import time
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

from conftest import API

RUN = f"{random.randint(1000, 9999)}"
ENV = dotenv_values("/app/backend/.env")
_mc = MongoClient(ENV["MONGO_URL"])
raw = _mc[ENV["DB_NAME"]]


# ---------- helpers ----------
def _make_throwaway_client(pro):
    ag = next(a for a in pro.get(f"{API}/agencies").json() if a.get("emr_system") == "nota_demo")
    c = pro.post(f"{API}/clients", json={
        "first_name": f"TEST_Enc{RUN}", "last_name": f"Throwaway{RUN}",
        "dob": "1990-02-02", "agency_id": ag["id"], "address": "123 TEST St",
        "emr_id": f"TEST-MRN-{RUN}",
    })
    assert c.status_code == 200, c.text
    return c.json()


# =============== Encryption at rest ===============
class TestEncryptionAtRest:
    """Raw Mongo: every non-empty value in listed fields is 'enc:' prefixed string."""

    FIELDS = {
        "clients": ["first_name", "last_name", "dob", "address", "emr_id", "memory", "goals"],
        "notes": ["text", "input_text", "address"],
        "documents": ["text", "filename"],
        "sessions": ["address"],
    }

    @pytest.mark.parametrize("coll", list(FIELDS.keys()))
    def test_all_records_encrypted(self, coll):
        bad = []
        for d in raw[coll].find({}):
            for f in self.FIELDS[coll]:
                v = d.get(f)
                if v in (None, "", [], {}):
                    continue
                if not (isinstance(v, str) and v.startswith("enc:")):
                    bad.append((d.get("id"), f, type(v).__name__, str(v)[:60]))
                    break
        assert not bad, f"{coll} has plaintext fields: {bad[:5]}"

    def test_note_versions_text_encrypted(self):
        bad = []
        for d in raw.notes.find({"versions": {"$exists": True, "$ne": []}}):
            for v in d.get("versions") or []:
                t = v.get("text") if isinstance(v, dict) else None
                if t and not (isinstance(t, str) and t.startswith("enc:")):
                    bad.append((d.get("id"), str(t)[:60]))
                    break
        assert not bad, f"versions[].text has plaintext: {bad[:5]}"

    def test_newly_created_client_is_encrypted(self, pro):
        c = _make_throwaway_client(pro)
        try:
            raw_doc = raw.clients.find_one({"id": c["id"]})
            for f in ["first_name", "last_name", "dob", "address", "emr_id"]:
                v = raw_doc.get(f)
                if v:
                    assert isinstance(v, str) and v.startswith("enc:"), f"{f} not encrypted: {v!r}"
            # API returns plaintext
            got = pro.get(f"{API}/clients/{c['id']}").json()
            assert got["first_name"] == f"TEST_Enc{RUN}"
            assert got["emr_id"] == f"TEST-MRN-{RUN}"
        finally:
            pro.delete(f"{API}/clients/{c['id']}/purge")


# =============== Clients regression through encryption wrapper ===============
class TestClientsRegression:
    """Round-trip clients list (sorted), create, edit, memory, goals."""

    def test_list_sorted_by_last_name(self, pro):
        rows = pro.get(f"{API}/clients").json()
        assert isinstance(rows, list)
        names = [r["last_name"].lower() for r in rows if r.get("last_name")]
        assert names == sorted(names), "clients list not sorted by last_name"

    def test_edit_memory_and_goals(self, pro):
        c = _make_throwaway_client(pro)
        cid = c["id"]
        try:
            # Update basic profile via PUT
            upd = pro.put(f"{API}/clients/{cid}", json={
                "first_name": f"TEST_EncEdit{RUN}", "last_name": f"Throwaway{RUN}",
                "dob": "1990-02-02", "agency_id": c["agency_id"], "address": "456 Updated Ave",
                "emr_id": f"TEST-MRN2-{RUN}",
            })
            assert upd.status_code == 200
            assert upd.json()["first_name"] == f"TEST_EncEdit{RUN}"
            assert upd.json()["address"] == "456 Updated Ave"
            assert upd.json()["emr_id"] == f"TEST-MRN2-{RUN}"
            # Memory
            r = pro.put(f"{API}/clients/{cid}/memory", json={
                "summary": "Likes gardening", "items": [{"text": "Daughter Emma", "category": "history"}]})
            assert r.status_code == 200
            mem = pro.get(f"{API}/clients/{cid}").json()["memory"]
            assert mem["summary"] == "Likes gardening"
            assert mem["items"][0]["text"] == "Daughter Emma"
            # Goals
            r = pro.put(f"{API}/clients/{cid}/goals", json={"goals": [
                {"text": "Stable housing", "objectives": ["Pay rent on time"], "interventions": ["Budgeting"]}]})
            assert r.status_code == 200
            got = pro.get(f"{API}/clients/{cid}").json()
            assert got["goals"][0]["text"] == "Stable housing"
            # Raw check memory/goals still encrypted
            doc = raw.clients.find_one({"id": cid})
            assert isinstance(doc["memory"], str) and doc["memory"].startswith("enc:")
            assert isinstance(doc["goals"], str) and doc["goals"].startswith("enc:")
        finally:
            pro.delete(f"{API}/clients/{cid}/purge")

    def test_document_upload_download_roundtrip(self, pro):
        c = _make_throwaway_client(pro)
        cid = c["id"]
        try:
            content = b"TEST_DOC: Client made progress toward goal.\nBudgeting discussion."
            up = pro.post(f"{API}/clients/{cid}/documents",
                          files={"file": (f"TEST_doc_{RUN}.txt", io.BytesIO(content), "text/plain")})
            assert up.status_code == 200
            did = up.json()["id"]
            # list shows filename (decrypted)
            lst = pro.get(f"{API}/clients/{cid}/documents").json()
            assert any(d["filename"] == f"TEST_doc_{RUN}.txt" for d in lst)
            # download returns original
            dl = pro.get(f"{API}/documents/{did}/download")
            assert dl.status_code == 200 and dl.content == content
            # raw filename and text are encrypted
            rd = raw.documents.find_one({"id": did})
            assert rd["filename"].startswith("enc:")
            if rd.get("text"):
                assert rd["text"].startswith("enc:")
        finally:
            pro.delete(f"{API}/clients/{cid}/purge")


# =============== /api/me idle_minutes ===============
class TestMeIdleMinutes:
    def test_me_returns_idle_minutes(self, pro):
        r = pro.get(f"{API}/me").json()
        assert isinstance(r.get("idle_minutes"), int) and 5 <= r["idle_minutes"] <= 60


# =============== Client export + purge (worker) ===============
class TestClientExportPurge:
    def test_export_contains_client_notes_sessions_documents(self, pro):
        c = _make_throwaway_client(pro)
        cid = c["id"]
        try:
            # add a document and a session
            pro.post(f"{API}/clients/{cid}/documents",
                     files={"file": (f"TEST_exp_{RUN}.txt", io.BytesIO(b"hello"), "text/plain")})
            pro.post(f"{API}/sessions", json={"client_id": cid, "date": "2027-03-03", "start": "10:00", "duration": 30})
            exp = pro.get(f"{API}/clients/{cid}/export")
            assert exp.status_code == 200
            d = exp.json()
            assert d["client"]["id"] == cid
            assert d["client"]["first_name"] == f"TEST_Enc{RUN}"  # decrypted
            assert isinstance(d["notes"], list)
            assert isinstance(d["sessions"], list) and len(d["sessions"]) >= 1
            assert isinstance(d["documents"], list) and len(d["documents"]) >= 1
        finally:
            pro.delete(f"{API}/clients/{cid}/purge")

    def test_purge_removes_all_related(self, pro):
        c = _make_throwaway_client(pro)
        cid = c["id"]
        pro.post(f"{API}/clients/{cid}/documents",
                 files={"file": (f"TEST_purge_{RUN}.txt", io.BytesIO(b"bye"), "text/plain")})
        sess = pro.post(f"{API}/sessions", json={"client_id": cid, "date": "2027-04-04", "start": "11:00", "duration": 30}).json()
        n = pro.post(f"{API}/notes/open", json={"session_id": sess["id"]}).json()
        nid = n["id"]
        r = pro.delete(f"{API}/clients/{cid}/purge")
        assert r.status_code == 200
        assert pro.get(f"{API}/clients/{cid}").status_code == 404
        assert pro.get(f"{API}/notes/{nid}").status_code == 404
        # raw mongo check
        assert raw.clients.find_one({"id": cid}) is None
        assert raw.notes.count_documents({"client_id": cid}) == 0
        assert raw.sessions.count_documents({"client_id": cid}) == 0
        assert raw.documents.count_documents({"client_id": cid}) == 0


# =============== Admin Compliance endpoints ===============
class TestCompliance:
    def test_worker_forbidden(self, pro):
        for p in [
            "/admin/compliance", "/admin/compliance/access-log",
            "/admin/compliance/export/evidence", "/admin/compliance/export/access", "/admin/compliance/export/audit",
        ]:
            assert pro.get(API + p).status_code == 403, p
        assert pro.put(f"{API}/admin/compliance/settings", json={
            "idle_minutes": 15, "archived_client_days": 0, "access_log_days": 2190}).status_code == 403
        assert pro.post(f"{API}/admin/compliance/retention/run").status_code == 403

    def test_overview_safeguards_all_ok(self, admin):
        r = admin.get(f"{API}/admin/compliance")
        assert r.status_code == 200
        d = r.json()
        keys = {s["key"]: s for s in d["safeguards"]}
        for k in ("encryption", "emr_login", "access_log", "audit", "idle", "roles", "browser", "retention"):
            assert k in keys, f"missing safeguard {k}"
            assert keys[k]["ok"] is True, f"safeguard {k} not ok: {keys[k]}"
        assert "idle_minutes" in d["settings"]
        assert len(d["checklist"]) >= 10

    def test_settings_validation(self, admin):
        # Too low
        r = admin.put(f"{API}/admin/compliance/settings", json={
            "idle_minutes": 1, "archived_client_days": 0, "access_log_days": 2190})
        assert r.status_code == 422
        # Too high
        r = admin.put(f"{API}/admin/compliance/settings", json={
            "idle_minutes": 120, "archived_client_days": 0, "access_log_days": 2190})
        assert r.status_code == 422
        # access_log_days < 2190
        r = admin.put(f"{API}/admin/compliance/settings", json={
            "idle_minutes": 15, "archived_client_days": 0, "access_log_days": 100})
        assert r.status_code == 422
        # Valid
        r = admin.put(f"{API}/admin/compliance/settings", json={
            "idle_minutes": 15, "archived_client_days": 0, "access_log_days": 2190})
        assert r.status_code == 200

    def test_checklist_persists(self, admin):
        key = "mfa"
        r = admin.put(f"{API}/admin/compliance/checklist/{key}", json={"done": True, "note": f"TEST_{RUN}"})
        assert r.status_code == 200
        d = admin.get(f"{API}/admin/compliance").json()
        row = next(c for c in d["checklist"] if c["key"] == key)
        assert row["done"] is True and row["note"] == f"TEST_{RUN}"
        # Revert
        admin.put(f"{API}/admin/compliance/checklist/{key}", json={"done": False, "note": ""})

    def test_retention_run_endpoint(self, admin):
        r = admin.post(f"{API}/admin/compliance/retention/run")
        assert r.status_code == 200
        d = r.json()
        assert "clients_purged" in d and "access_logs_removed" in d and "at" in d

    def test_export_endpoints(self, admin):
        r = admin.get(f"{API}/admin/compliance/export/evidence")
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
        d = r.json()
        assert d["app"] == "notaBH"
        assert "safeguards" in d and "settings" in d
        for what in ("access", "audit"):
            r = admin.get(f"{API}/admin/compliance/export/{what}")
            assert r.status_code == 200, what
            assert "text/csv" in r.headers["content-type"], what
            assert r.text.count("\n") >= 1
        assert admin.get(f"{API}/admin/compliance/export/bogus").status_code == 404


# =============== Access trail ===============
class TestAccessLog:
    def test_access_log_captures_actions(self, pro, admin):
        c = _make_throwaway_client(pro)
        cid = c["id"]
        try:
            # Perform a GET and a failed GET
            pro.get(f"{API}/clients/{cid}")
            pro.get(f"{API}/clients/does-not-exist-xyz")
            time.sleep(0.5)
            rows = admin.get(f"{API}/admin/compliance/access-log", params={"client_id": cid}).json()
            assert isinstance(rows, list) and len(rows) >= 1
            r = rows[0]
            # Correct user, action, resource; no plaintext client data
            assert r["email"] == "pro.worker+clerk_test@example.com"
            assert r["resource"] == "clients" and r["resource_id"] == cid
            assert r["action"] in ("view", "create", "change", "delete")
            text = str(rows)
            assert f"TEST_Enc{RUN}" not in text  # no client name leaked
            # Status captured (incl. 404 somewhere)
            all_rows = admin.get(f"{API}/admin/compliance/access-log").json()
            assert any(x.get("status") == 404 for x in all_rows)
        finally:
            pro.delete(f"{API}/clients/{cid}/purge")


# =============== Retention of archived clients ===============
class TestRetention:
    def test_archived_client_purged_by_retention(self, pro, admin):
        c = _make_throwaway_client(pro)
        cid = c["id"]
        # Save original settings
        before = admin.get(f"{API}/admin/compliance").json()["settings"]
        try:
            # Archive via DELETE
            assert pro.delete(f"{API}/clients/{cid}").status_code == 200
            # Set archived_at to 3 days ago in raw mongo
            three_days_ago = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
            raw.clients.update_one({"id": cid}, {"$set": {"archived_at": three_days_ago}})
            # Set archived_client_days = 1
            r = admin.put(f"{API}/admin/compliance/settings", json={
                "idle_minutes": before["idle_minutes"], "archived_client_days": 1,
                "access_log_days": before["access_log_days"]})
            assert r.status_code == 200
            # Run retention
            run = admin.post(f"{API}/admin/compliance/retention/run").json()
            assert run["clients_purged"] >= 1
            # Client gone
            assert raw.clients.find_one({"id": cid}) is None
        finally:
            # Restore settings
            admin.put(f"{API}/admin/compliance/settings", json=before)
            # Best effort cleanup
            raw.clients.delete_one({"id": cid})

    def test_cron_retention_auth(self):
        base = API.rstrip("/api") if API.endswith("/api") else API.rsplit("/api", 1)[0]
        url = f"{base}/api/cron/retention"
        r = requests.post(url)
        assert r.status_code == 401
        r = requests.post(url, headers={"Authorization": "Bearer wrong"})
        assert r.status_code == 401
        secret = ENV["WEBHOOK_CRON_SECRET"]
        r = requests.post(url, headers={"Authorization": f"Bearer {secret}"})
        assert r.status_code == 200
        assert r.json().get("ok") is True
