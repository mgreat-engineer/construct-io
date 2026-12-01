"""Iteration 14 — billing invoices, agency delete flow, desktop skills build bg mode,
and desktop agent login (saved login vs ask).

Run: python -m pytest tests/test_iteration14_billing_agency_bg.py -q -n0
"""
import sys
import time

import pytest
from dotenv import dotenv_values

sys.path.insert(0, "/app/backend/tests")
from conftest import API, client_for  # noqa: E402

_env = dotenv_values("/app/frontend/.env")
PREVIEW = _env["REACT_APP_BACKEND_URL"].rstrip("/")
EMR_LOGIN_URL = f"{PREVIEW}/api/demo-emr/login"


# ---------------- Billing: /api/billing/invoices ----------------

class TestBillingInvoices:
    def test_pro_invoices_200_list(self):
        r = client_for("pro").get(f"{API}/billing/invoices")
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)

    def test_starter_invoices_200_list(self):
        r = client_for("starter").get(f"{API}/billing/invoices")
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)

    def test_admin_invoices_200_list(self):
        r = client_for("admin").get(f"{API}/billing/invoices")
        assert r.status_code == 200, r.text
        assert isinstance(r.json(), list)

    def test_me_exposes_notes_used_and_note_limit(self):
        r = client_for("pro").get(f"{API}/me")
        assert r.status_code == 200
        j = r.json()
        assert "notes_used" in j and "note_limit" in j
        assert isinstance(j["notes_used"], int)
        assert j["note_limit"] == 500


# ---------------- Agencies: create + delete flow ----------------

class TestAgencyDelete:
    created_ids = []

    @classmethod
    def teardown_class(cls):
        pro = client_for("pro")
        for aid in cls.created_ids:
            try:
                pro.delete(f"{API}/agencies/{aid}")
            except Exception:
                pass

    def test_create_and_delete_agency(self):
        pro = client_for("pro")
        r = pro.post(f"{API}/agencies", json={"name": "TEST_Delete Me", "program_type": "PRP", "emr_system": "nota_demo"})
        assert r.status_code == 200, r.text
        aid = r.json()["id"]
        self.__class__.created_ids.append(aid)

        # Appears in list
        lst = pro.get(f"{API}/agencies").json()
        assert any(a["id"] == aid for a in lst)

        # Delete succeeds
        d = pro.delete(f"{API}/agencies/{aid}")
        assert d.status_code == 200, d.text
        self.__class__.created_ids.remove(aid)

        # Gone from list
        lst2 = pro.get(f"{API}/agencies").json()
        assert not any(a["id"] == aid for a in lst2)

    def test_delete_agency_with_clients_409(self):
        pro = client_for("pro")
        ags = pro.get(f"{API}/agencies").json()
        harbor = next((a for a in ags if a.get("name") == "Harbor PRP"), None)
        assert harbor, "Harbor PRP missing in seed data"
        r = pro.delete(f"{API}/agencies/{harbor['id']}")
        assert r.status_code == 409, r.text
        assert "still has clients" in r.text.lower()
        # Row still present
        ags2 = pro.get(f"{API}/agencies").json()
        assert any(a["id"] == harbor["id"] for a in ags2)

    def test_delete_unknown_agency_404(self):
        pro = client_for("pro")
        r = pro.delete(f"{API}/agencies/does-not-exist-xyz")
        assert r.status_code == 404


# ---------------- Desktop Skills Build bg mode ----------------

def _valid_chat_build_body():
    return {
        "source": "chat",
        "url": f"{PREVIEW}/api/demo-emr/home",
        "steps": [
            {"action": "goto", "value": "x", "say": "Open EMR"},
            {"action": "login", "say": "Sign in"},
            {"action": "find_client", "say": "Open chart"},
            {"action": "click", "name": "New Note", "x": 100, "y": 200, "size": [1000, 800], "page": "Chart", "say": "Start a new note"},
            {"action": "fill", "name": "Note", "raw": "{{note.text}}", "value": "some text", "x": 500, "y": 500, "size": [1000, 800], "page": "New note", "say": "Enter the note"},
            {"action": "click", "name": "Submit", "x": 100, "y": 700, "size": [1000, 800], "page": "New note", "say": "Submit the note"},
        ],
    }


class TestSkillsBuildBg:
    created_skill_ids = []

    @classmethod
    def teardown_class(cls):
        pro = client_for("pro")
        for sid in cls.created_skill_ids:
            try:
                pro.delete(f"{API}/skills/{sid}")
            except Exception:
                pass

    def test_bg_build_and_poll(self):
        pro = client_for("pro")
        r = pro.post(f"{API}/desktop/skills/build?bg=true", json=_valid_chat_build_body())
        assert r.status_code == 200, r.text
        j = r.json()
        assert "build_id" in j and j["build_id"], j
        bid = j["build_id"]

        deadline = time.time() + 90
        status = None
        last = None
        while time.time() < deadline:
            s = pro.get(f"{API}/desktop/skills/build/{bid}")
            assert s.status_code == 200, s.text
            last = s.json()
            status = last.get("status")
            if status in ("done", "failed"):
                break
            time.sleep(2)
        assert status == "done", f"build did not reach 'done' in 90s: {last}"
        result = last.get("result") or {}
        assert result.get("id") and result.get("name") and isinstance(result.get("steps"), list), result
        self.__class__.created_skill_ids.append(result["id"])

        # Another user (admin — also passes `pro` gate) can't see this build
        admin = client_for("admin")
        s2 = admin.get(f"{API}/desktop/skills/build/{bid}")
        assert s2.status_code == 404, s2.text

    def test_non_bg_returns_skill_directly(self):
        pro = client_for("pro")
        r = pro.post(f"{API}/desktop/skills/build", json=_valid_chat_build_body())
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("id") and j.get("name") and isinstance(j.get("steps"), list), j
        self.__class__.created_skill_ids.append(j["id"])


# ---------------- Desktop Agent: login with saved login ----------------

def _login_screen(url: str):
    return {
        "title": "Sign in",
        "url": url,
        "text": "Username Password Sign in",
        "els": [
            {"i": 0, "tag": "input", "type": "text", "label": "Username", "text": "", "name": "username", "placeholder": ""},
            {"i": 1, "tag": "input", "type": "password", "label": "Password", "text": "", "name": "password", "placeholder": ""},
            {"i": 2, "tag": "button", "type": "submit", "label": "", "text": "Sign in", "name": "", "placeholder": ""},
        ],
        "size": [1000, 800],
    }


class TestDesktopAgentLogin:
    def test_login_on_matching_saved_agency_url(self):
        pro = client_for("pro")
        screen = _login_screen(EMR_LOGIN_URL)
        r = pro.post(f"{API}/desktop/agent", json={
            "session_id": "t_iter14_loginA",
            "message": "Log in with the Harbor PRP login",
            "screen": screen,
            "history": [],
            "flags": {},
        })
        assert r.status_code == 200, r.text
        j = r.json()
        act = j.get("action") or {}
        assert act.get("action") == "login", f"expected login action, got {j}"
        emr = act.get("emr") or {}
        assert isinstance(emr.get("username"), str) and emr["username"].strip(), f"empty emr.username in {act}"
        assert not act.get("ask"), f"should not ask when URL matches saved agency, got ask={act.get('ask')!r}"
        # Never surface password even as length — key must not exist in action
        assert "password" not in act or not act["password"], f"password leaked in action: keys={list(act.keys())}"

    def test_login_asks_when_url_mismatches(self):
        pro = client_for("pro")
        screen = _login_screen("https://portal.other-emr.example/login")
        r = pro.post(f"{API}/desktop/agent", json={
            "session_id": "t_iter14_loginB",
            "message": "Log in with the Harbor PRP login",
            "screen": screen,
            "history": [],
            "flags": {},
        })
        assert r.status_code == 200, r.text
        j = r.json()
        act = j.get("action") or {}
        assert act.get("action") == "login", f"expected login action, got {j}"
        ask = act.get("ask")
        assert isinstance(ask, str) and ask.strip(), f"expected non-empty ask when URL mismatches, got {act}"
