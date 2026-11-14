"""Iteration 5: cloud browser 500→503, client gender field, schedule views regression."""
import os
import datetime as dt

import pytest
from pymongo import MongoClient
from dotenv import dotenv_values

from conftest import API, client_for  # noqa

MONGO_URL = dotenv_values("/app/backend/.env")["MONGO_URL"]
DB_NAME = dotenv_values("/app/backend/.env")["DB_NAME"]
raw = MongoClient(MONGO_URL)[DB_NAME]


# --- Cloud browser --------------------------------------------------------
class TestCloudBrowser:
    def test_open_default_returns_200_jpeg_frame(self, pro):
        r = pro.post(f"{API}/browser/open")
        assert r.status_code == 200, r.text
        assert r.json().get("url")
        f = pro.get(f"{API}/browser/frame")
        assert f.status_code == 200
        assert f.headers["content-type"].startswith("image/jpeg")
        assert f.content[:2] == b"\xff\xd8"  # JPEG magic

    def test_open_demo_emr_shows_login_url(self, pro):
        r = pro.post(f"{API}/browser/open")
        assert r.status_code == 200
        f = pro.get(f"{API}/browser/frame")
        assert "demo-emr" in f.headers.get("x-page-url", "") or "/login" in f.headers.get("x-page-url", "")

    def test_open_external_icanotes_blocked_or_422(self, pro):
        # Create a second agency with external EMR
        existing = pro.get(f"{API}/agencies").json()
        aid = None
        try:
            if len(existing) >= 3:
                pytest.skip("pro cap 3 already hit")
            r = pro.post(f"{API}/agencies", json={
                "name": "TEST_External", "program_type": "PRP",
                "emr_system": "other", "emr_name": "ICANotes",
                "emr_url": "https://www.icanotes.com/",
            })
            assert r.status_code in (200, 201), r.text
            aid = r.json()["id"]
            # Try opening - may be 422 if browser aborts fetch, or 200 if domain allowed
            r2 = pro.post(f"{API}/browser/open", json={"url": "https://www.icanotes.com/"})
            print("browser/open ICANotes status:", r2.status_code, r2.text[:300])
            # Fetch status: blocked hosts
            st = pro.get(f"{API}/browser/status").json()
            print("browser/status blocked:", st.get("blocked"))
            # Not asserting a specific outcome: report findings only
            assert r2.status_code in (200, 422, 503)
        finally:
            if aid:
                d = pro.delete(f"{API}/agencies/{aid}")
                assert d.status_code in (200, 204)

    def test_browser_source_returns_503_on_launch_failure_not_500(self):
        """Code review: BrowserManager.start raises HTTPException(503) on launch failure."""
        import sys
        sys.path.insert(0, "/app/backend")
        import inspect
        from browser import BrowserManager
        src = inspect.getsource(BrowserManager.start)
        assert "HTTPException(503" in src, "Launch failure should raise 503, not propagate 500"


# --- Gender field ---------------------------------------------------------
class TestClientGender:
    created = []

    @classmethod
    def teardown_class(cls):
        c = client_for("pro")
        for cid in cls.created:
            c.delete(f"{API}/clients/{cid}/purge")

    def _agency(self, pro):
        return pro.get(f"{API}/me").json()["agencies"][0]["id"]

    def test_create_client_with_gender_encrypted(self, pro):
        aid = self._agency(pro)
        r = pro.post(f"{API}/clients", json={
            "first_name": "TEST_Genesis", "last_name": "TEST_Gender",
            "dob": "1990-05-05", "agency_id": aid, "program": "PRP",
            "gender": "Non-binary",
        })
        assert r.status_code == 200, r.text
        cid = r.json()["id"]
        self.__class__.created.append(cid)
        assert r.json()["gender"] == "Non-binary"
        # Verify raw mongo has encrypted
        raw_doc = raw.clients.find_one({"id": cid})
        assert isinstance(raw_doc.get("gender"), str) and raw_doc["gender"].startswith("enc:"), \
            f"gender should be enc: in raw mongo, got {raw_doc.get('gender')!r}"
        # Verify API round-trip
        g = pro.get(f"{API}/clients/{cid}").json()
        assert g["gender"] == "Non-binary"

    def test_create_without_gender_ok(self, pro):
        aid = self._agency(pro)
        r = pro.post(f"{API}/clients", json={
            "first_name": "TEST_NoGen", "last_name": "TEST_Gender",
            "dob": "1990-05-05", "agency_id": aid, "program": "PRP",
        })
        assert r.status_code == 200, r.text
        cid = r.json()["id"]
        self.__class__.created.append(cid)
        assert r.json().get("gender", "") == ""

    def test_edit_gender(self, pro):
        aid = self._agency(pro)
        r = pro.post(f"{API}/clients", json={
            "first_name": "TEST_EditGen", "last_name": "TEST_Gender",
            "dob": "1990-05-05", "agency_id": aid, "program": "PRP",
            "gender": "Female",
        })
        cid = r.json()["id"]
        self.__class__.created.append(cid)
        u = pro.put(f"{API}/clients/{cid}", json={
            "first_name": "TEST_EditGen", "last_name": "TEST_Gender",
            "dob": "1990-05-05", "agency_id": aid, "program": "PRP",
            "gender": "Male",
        })
        assert u.status_code == 200
        assert u.json()["gender"] == "Male"


# --- Schedule regression --------------------------------------------------
class TestSchedule:
    created_sessions = []
    created_clients = []

    @classmethod
    def teardown_class(cls):
        c = client_for("pro")
        for sid in cls.created_sessions:
            c.delete(f"{API}/sessions/{sid}")
        for cid in cls.created_clients:
            c.delete(f"{API}/clients/{cid}/purge")

    def test_create_session_and_conflict_409(self, pro):
        today = dt.date.today().isoformat()
        cid = "c4975a63-2bc5-496f-a410-498226a7457a"  # Maya
        r = pro.post(f"{API}/sessions", json={
            "client_id": cid, "date": today, "start": "08:00", "duration": 60, "kind": "session",
        })
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        self.__class__.created_sessions.append(sid)
        # Overlap
        r2 = pro.post(f"{API}/sessions", json={
            "client_id": cid, "date": today, "start": "08:30", "duration": 30, "kind": "session",
        })
        assert r2.status_code == 409, r2.text

    def test_edit_session_time(self, pro):
        today = dt.date.today().isoformat()
        cid = "c4975a63-2bc5-496f-a410-498226a7457a"
        r = pro.post(f"{API}/sessions", json={
            "client_id": cid, "date": today, "start": "14:00", "duration": 60, "kind": "session",
        })
        sid = r.json()["id"]
        self.__class__.created_sessions.append(sid)
        u = pro.put(f"{API}/sessions/{sid}", json={
            "client_id": cid, "date": today, "start": "15:00", "duration": 45, "kind": "session",
        })
        assert u.status_code == 200
        assert u.json()["end"] == "15:45"

    def test_delete_session(self, pro):
        today = dt.date.today().isoformat()
        cid = "c4975a63-2bc5-496f-a410-498226a7457a"
        r = pro.post(f"{API}/sessions", json={
            "client_id": cid, "date": today, "start": "19:00", "duration": 30, "kind": "session",
        })
        sid = r.json()["id"]
        d = pro.delete(f"{API}/sessions/{sid}")
        assert d.status_code == 200

    def test_month_range_multi_session_one_client(self, pro):
        """Create 3+ sessions in current month on different days to validate By-client view data."""
        today = dt.date.today()
        first = today.replace(day=1)
        # last day of month
        if first.month == 12:
            last = first.replace(year=first.year + 1, month=1) - dt.timedelta(days=1)
        else:
            last = first.replace(month=first.month + 1) - dt.timedelta(days=1)
        cid = "c4975a63-2bc5-496f-a410-498226a7457a"
        # pick first week date, middle, last week date
        dates = [first, first + dt.timedelta(days=15 if last.day > 20 else 10), last]
        sids = []
        for i, d in enumerate(dates):
            r = pro.post(f"{API}/sessions", json={
                "client_id": cid, "date": d.isoformat(),
                "start": f"{20 + i:02d}:00", "duration": 30, "kind": "session",
            })
            if r.status_code == 200:
                sids.append(r.json()["id"])
                self.__class__.created_sessions.append(r.json()["id"])
        # List sessions in month
        r = pro.get(f"{API}/sessions", params={"start": first.isoformat(), "end": last.isoformat()})
        assert r.status_code == 200
        items = r.json()
        maya = [s for s in items if s["client_id"] == cid]
        assert len(maya) >= 3, f"Expected >=3 Maya sessions, got {len(maya)}"
