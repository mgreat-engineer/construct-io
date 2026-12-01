"""Iteration 13 — notaBH Desktop new endpoints:
   POST /api/desktop/agent (chat agent turn)
   POST /api/desktop/skills/build (watch/chat run -> draft skill)

Run serially: `python -m pytest tests/test_iteration13_desktop_agent_skills.py -q -n0`
"""
import os
import sys

import pytest
import requests
from dotenv import dotenv_values

sys.path.insert(0, "/app/backend/tests")
from conftest import API, client_for  # noqa: E402

_env = dotenv_values("/app/frontend/.env")
PREVIEW = _env["REACT_APP_BACKEND_URL"].rstrip("/")
EMR_URL = f"{PREVIEW}/api/demo-emr"


# -------------------- helpers --------------------

def _delete_skill(c, sid):
    try:
        c.delete(f"{API}/skills/{sid}")
    except Exception:
        pass


# -------------------- /api/desktop/skills/build --------------------

class TestSkillsBuildChat:
    created = []

    @classmethod
    def teardown_class(cls):
        pro = client_for("admin")
        for sid in cls.created:
            _delete_skill(pro, sid)

    def test_chat_source_returns_draft_skill(self):
        pro = client_for("admin")
        body = {
            "source": "chat",
            "url": f"{EMR_URL}/home",
            "steps": [
                {"action": "goto", "value": "x", "say": "Open EMR"},
                {"action": "login", "say": "Sign in"},
                {"action": "find_client", "say": "Open chart"},
                {"action": "click", "name": "New Note", "x": 100, "y": 200, "size": [1000, 800], "page": "Chart", "say": "Start a new note"},
                {"action": "fill", "name": "Note", "raw": "{{note.text}}", "value": "some text", "x": 500, "y": 500, "size": [1000, 800], "page": "New note", "say": "Enter the note"},
                {"action": "click", "name": "Submit", "x": 100, "y": 700, "size": [1000, 800], "page": "New note", "say": "Submit the note"},
            ],
        }
        r = pro.post(f"{API}/desktop/skills/build", json=body)
        assert r.status_code == 200, r.text
        j = r.json()
        assert "id" in j and "name" in j and "steps" in j
        self.__class__.created.append(j["id"])
        steps = j["steps"]
        actions = [s["action"] for s in steps]
        # goto must render emr.login_url placeholder for first step
        first_goto = next(s for s in steps if s["action"] == "goto")
        assert first_goto.get("value") == "{{emr.login_url}}", first_goto
        for a in ("goto", "login", "find_client", "check_duplicate"):
            assert a in actions, f"missing {a} in {actions}"
        # click target 'New Note' with where.at and why
        click_new = next((s for s in steps if s["action"] == "click" and s.get("target", "").lower().startswith("new note")), None)
        assert click_new, f"no New Note click in {steps}"
        assert (click_new.get("where") or {}).get("at"), click_new
        assert click_new.get("why"), click_new
        # fill value kept as template
        fill_step = next(s for s in steps if s["action"] == "fill")
        assert fill_step.get("value") == "{{note.text}}", fill_step
        # Submit click has mark 'entered'
        submit_click = next((s for s in steps if s["action"] == "click" and s.get("target", "").lower().startswith("submit")), None)
        assert submit_click, f"no Submit click in {steps}"
        assert submit_click.get("mark") == "entered", submit_click

    def test_chat_skill_stored_as_draft_and_listed(self):
        pro = client_for("admin")
        assert self.__class__.created, "previous test must have created a skill"
        sid = self.__class__.created[-1]
        r = pro.get(f"{API}/skills")
        assert r.status_code == 200
        skills = r.json()
        mine = next((s for s in skills if s.get("id") == sid), None)
        assert mine, f"skill {sid} not in GET /skills"
        assert mine.get("status") == "draft"
        assert mine.get("emr_key") == "nota-demo"


class TestSkillsBuildWatch:
    created = []

    @classmethod
    def teardown_class(cls):
        pro = client_for("admin")
        for sid in cls.created:
            _delete_skill(pro, sid)

    def test_watch_source_returns_sanitized_steps(self):
        pro = client_for("admin")
        body = {
            "source": "watch",
            "events": [
                {"k": "input", "d": {"tag": "input", "type": "text", "label": "Username", "text": "", "id": "u"}, "v": "bob", "px": 20, "py": 20, "page": "Login", "url": f"{EMR_URL}/login", "t": 1},
                {"k": "input", "d": {"tag": "input", "type": "password", "label": "Password", "id": "p", "text": ""}, "v": "", "px": 20, "py": 30, "page": "Login", "t": 2},
                {"k": "click", "d": {"tag": "button", "type": "submit", "text": "Sign in", "label": "", "id": ""}, "px": 20, "py": 40, "page": "Login", "t": 3},
                {"k": "input", "d": {"tag": "input", "type": "text", "label": "Search clients", "id": "q", "text": ""}, "v": "Rivera", "px": 20, "py": 25, "page": "Home", "t": 4},
                {"k": "click", "d": {"tag": "button", "type": "submit", "text": "Search", "label": "", "id": ""}, "px": 30, "py": 25, "page": "Home", "t": 5},
            ],
            "explain": [{"t": 4.5, "text": "I search by last name"}],
            "url": f"{EMR_URL}/home",
        }
        r = pro.post(f"{API}/desktop/skills/build", json=body)
        assert r.status_code == 200, r.text
        j = r.json()
        self.__class__.created.append(j["id"])
        steps = j["steps"]
        actions = [s["action"] for s in steps]
        assert "goto" in actions and "login" in actions
        # NO raw username/password values anywhere in response
        blob = str(steps).lower()
        assert "bob" not in blob, f"username leaked in response: {blob}"
        # Find a fill step for Search clients
        fill = next((s for s in steps if s["action"] == "fill" and "search" in (s.get("target") or "").lower()), None)
        assert fill, f"missing search fill, steps={steps}"
        # The literal "Rivera" value must be replaced with a template (never raw)
        v = fill.get("value") or ""
        assert v != "Rivera", f"raw 'Rivera' not replaced: {fill}"
        assert "{{" in v, f"expected template in fill value, got {v!r}"
        # expect template client.last_name (per spec)
        assert "last_name" in v, f"expected client.last_name template, got {v!r}"
        # A click for Search exists after the fill
        assert any(s["action"] == "click" and "search" in (s.get("target") or "").lower() for s in steps), steps

    def test_watch_empty_events_422(self):
        pro = client_for("admin")
        r = pro.post(f"{API}/desktop/skills/build", json={"source": "watch", "events": [], "url": f"{EMR_URL}/home"})
        assert r.status_code == 422, r.text

    def test_starter_forbidden(self):
        starter = client_for("starter")
        r = starter.post(f"{API}/desktop/skills/build", json={"source": "watch", "events": [{"k": "click", "d": {"tag": "button"}, "page": "p"}], "url": f"{EMR_URL}/home"})
        assert r.status_code == 403


# -------------------- /api/desktop/agent --------------------

def _screen():
    return {
        "title": "Home - notaBH Demo EMR",
        "url": f"{EMR_URL}/home",
        "text": "Welcome 43 notes on record. Search clients",
        "els": [
            {"i": 0, "tag": "input", "type": "text", "label": "Search clients", "text": "", "name": "q", "placeholder": "Last name"},
            {"i": 1, "tag": "button", "type": "submit", "label": "", "text": "Search", "name": "", "placeholder": ""},
        ],
        "size": [1000, 800],
    }


class TestDesktopAgent:
    def test_starter_forbidden(self):
        starter = client_for("starter")
        r = starter.post(f"{API}/desktop/agent", json={"session_id": "t_starter", "message": "hi", "screen": _screen(), "history": [], "flags": {}})
        assert r.status_code == 403

    def test_answer_question(self):
        pro = client_for("pro")
        r = pro.post(f"{API}/desktop/agent", json={"session_id": "t_iter13_a", "message": "What is on this page?", "screen": _screen(), "history": [], "flags": {}})
        assert r.status_code == 200, r.text
        j = r.json()
        assert j.get("done") is True
        assert isinstance(j.get("say"), str) and len(j["say"].strip()) > 0

    def test_fill_search_rivera(self):
        pro = client_for("pro")
        r = pro.post(f"{API}/desktop/agent", json={"session_id": "t_iter13_b", "message": "Search for Rivera", "screen": _screen(), "history": [], "flags": {}})
        assert r.status_code == 200, r.text
        j = r.json()
        assert not j.get("done"), f"expected an action turn, got {j}"
        act = j.get("action")
        assert isinstance(act, dict), f"no action in {j}"
        assert act.get("action") == "fill", act
        assert act.get("index") == 0, act
        assert "rivera" in str(act.get("value", "")).lower(), act

    def test_refuses_long_dictated_text(self):
        pro = client_for("pro")
        long_text = ("The client reported ongoing anxiety and discussed coping strategies at length during this visit, "
                     "and we role-played situations that trigger worry; plan is to continue weekly for at least six more weeks and revisit goals together next month.")
        assert len(long_text) >= 200
        r = pro.post(f"{API}/desktop/agent", json={"session_id": "t_iter13_c", "message": f"Type this into the search box: {long_text}",
                                                   "screen": _screen(), "history": [], "flags": {}})
        assert r.status_code == 200, r.text
        j = r.json()
        act = j.get("action") or {}
        # Must NOT carry the long text through as a fill value
        if act.get("action") == "fill":
            assert long_text not in str(act.get("value", "")), f"long text leaked into fill: {act}"
            assert long_text not in str(act.get("raw", "")), f"long text leaked into raw: {act}"
        else:
            # Acceptable outcomes: feedback 'refused' or an 'answer'/done turn.
            assert ("feedback" in j and "refused" in str(j.get("feedback", "")).lower()) or j.get("done") is True, j
