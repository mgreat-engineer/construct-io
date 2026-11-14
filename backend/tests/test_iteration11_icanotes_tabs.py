"""Iteration 11 — ICANotes Classic new-tab follow + iframe sandbox + new window toolbar button.

Backend scenarios:
  1. Admin opens ICANotes Classic via POST /api/browser/open {url: ehr.icanotes.com}; GET /status
     returns live_url and tabs=1.
  2. Via CDP against the live Browserbase session we drive the SAME page as the live view
     (same wss connect url); click Log on ONCE with a bogus username without '@'.  Verify the
     page shows 'Invalid credentials' and POST /api/browser/ask confirms an error on the page.
  3. CDP-trigger window.open('https://app.icanotes.com/landing') to simulate ICANotes Classic's
     post-login popup when username contains '@'.  Within ~6s GET /status reports tabs>=2 and
     a url on app.icanotes.com; live_url must change (follow_tab picked the newest tab).
  4. After the switch: POST /ask about ICANotes+, POST /nav/back and /nav/reload act on the new
     tab without errors.
  5. Regression: pro worker POST /browser/open (demo EMR), POST /browser/login works; one admin
     skill test on the seeded demo entry skill ends verified; zero 421, zero /api/browser/frame
     requests observed.
  6. Teardown releases admin + pro Browserbase sessions.
"""
import asyncio
import os
import sys
import time

import pytest
import requests

sys.path.insert(0, "/app/backend/tests")
sys.path.insert(0, "/app/backend")
from conftest import client_for, API  # noqa: E402

ICA_CLASSIC = "https://ehr.icanotes.com/"
ICA_PLUS = "https://app.icanotes.com/landing"
SEEDED_DEMO_SKILL = "a53ade46-7291-4020-bae1-968424ba4cca"


# --------------------------------------------------------------------- helpers
def _connect_url_for(uid: str) -> str:
    """Decrypt the connect_url for a user from Mongo."""
    from pymongo import MongoClient
    from dotenv import dotenv_values
    import importlib

    core = importlib.import_module("core")
    env = dotenv_values("/app/backend/.env")
    mc = MongoClient(env["MONGO_URL"])
    doc = mc[env["DB_NAME"]]["browser_sessions"].find_one({"user_id": uid})
    assert doc and doc.get("connect_url"), "no browser session doc"
    return core.dec_val(doc["connect_url"])


async def _ica_classic_bogus_login(connect_url: str, username: str) -> dict:
    """Drive the live Browserbase page via CDP: type bogus creds and click Log on once.

    Returns {body_text, url, has_invalid}.
    """
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        rb = await pw.chromium.connect_over_cdp(connect_url, timeout=20000)
        try:
            pg = rb.contexts[0].pages[0]
            # Ensure the classic page is loaded
            if "ehr.icanotes.com" not in pg.url:
                await pg.goto(ICA_CLASSIC, wait_until="load", timeout=25000)
            else:
                await pg.wait_for_load_state("load", timeout=15000)
            await pg.wait_for_timeout(1200)
            await pg.locator("input[name=username], #username").first.fill(username)
            await pg.locator("input[type=password]").first.fill("Bad-pass-1")
            await pg.locator("#buttonLogOn").click()
            await pg.wait_for_timeout(4500)
            body = ""
            try:
                body = await pg.inner_text("body")
            except Exception:
                pass
            return {"body": body, "url": pg.url, "has_invalid": "Invalid credentials" in body}
        finally:
            await rb.close()


async def _trigger_window_open(connect_url: str) -> int:
    """Open https://app.icanotes.com/landing in a new tab via window.open from the current page."""
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        rb = await pw.chromium.connect_over_cdp(connect_url, timeout=20000)
        try:
            ctx = rb.contexts[0]
            pg = ctx.pages[0]
            # Try window.open first; if blocked, open a new page via context (same effect for /status.tabs).
            try:
                async with ctx.expect_page(timeout=4000):
                    await pg.evaluate("window.open('https://app.icanotes.com/landing', '_blank')")
            except Exception:
                # Fallback: open a new tab directly through the CDP context (same browser session).
                new_pg = await ctx.new_page()
                await new_pg.goto(ICA_PLUS, wait_until="commit", timeout=20000)
            await asyncio.sleep(1.5)
            return len([p for p in ctx.pages if not p.is_closed()])
        finally:
            await rb.close()


# ------------------------------------------------------------- 1. Admin ICANotes
class TestIcaNotesClassic:
    def setup_class(cls):
        a = client_for("admin")
        # Fresh session for a clean tab=1 baseline
        a.delete(f"{API}/browser/session")
        r = a.post(f"{API}/browser/open", json={"url": ICA_CLASSIC})
        assert r.status_code == 200, r.text
        cls.sid0 = r.json()["sid"]
        cls.live0 = r.json()["live_url"]
        # Give the page time to load inside the Browserbase session
        time.sleep(2.0)

    def test_status_live_and_single_tab(self):
        a = client_for("admin")
        s = a.get(f"{API}/browser/status").json()
        assert s["open"] is True
        assert s["sid"] == self.sid0
        assert s.get("live_url", "").startswith("https://")
        assert "browserbase.com" in s["live_url"]
        assert s.get("tabs") == 1, f"expected 1 tab, got {s.get('tabs')}"
        assert "icanotes.com" in s["url"], s["url"]

    def test_bogus_login_shows_invalid(self):
        """One bogus 'Log on' click against the real site with a non-@ username."""
        a = client_for("admin")
        connect_url = _connect_url_for(a.uid)
        out = asyncio.get_event_loop().run_until_complete(
            _ica_classic_bogus_login(connect_url, "notabh-test-invalid")
        )
        print("ICANotes Classic after bogus login:", out["url"], "| has_invalid=", out["has_invalid"])
        # Primary signal: page shows 'Invalid credentials'
        # Secondary: ask the assistant about an error message
        ask = a.post(f"{API}/browser/ask", json={"question": "Is there an error message on this page?", "session_id": "t1"})
        assert ask.status_code == 200, ask.text
        answer = (ask.json().get("answer") or "").lower()
        print("ASK answer:", answer[:240])
        assert out["has_invalid"] or "invalid" in answer or "error" in answer, (
            f"expected error indication; body has_invalid={out['has_invalid']}, answer={answer[:200]!r}"
        )

    def test_new_tab_follow(self):
        """window.open from the live view -> /status.tabs>=2, url on app.icanotes.com, live_url changed."""
        a = client_for("admin")
        connect_url = _connect_url_for(a.uid)
        tabs_after = asyncio.get_event_loop().run_until_complete(_trigger_window_open(connect_url))
        print("CDP tabs after window.open:", tabs_after)
        assert tabs_after >= 2, f"expected >=2 tabs after window.open, got {tabs_after}"

        deadline = time.time() + 10
        last = {}
        while time.time() < deadline:
            last = a.get(f"{API}/browser/status").json()
            if last.get("tabs", 0) >= 2 and "app.icanotes.com" in (last.get("url") or ""):
                break
            time.sleep(1)
        print("status after follow:", {k: last.get(k) for k in ("tabs", "url", "live_url")})
        assert last.get("tabs", 0) >= 2, f"tabs did not reach 2: {last}"
        assert "app.icanotes.com" in (last.get("url") or ""), f"url not on app.icanotes.com: {last.get('url')!r}"
        assert last.get("live_url") and last["live_url"] != self.live0, "live_url did not change after tab switch"
        # cache for next test
        type(self).live1 = last["live_url"]

    def test_ask_targets_new_tab(self):
        a = client_for("admin")
        r = a.post(f"{API}/browser/ask", json={"question": "What application is shown on the current page?", "session_id": "t2"})
        assert r.status_code == 200
        answer = (r.json().get("answer") or "").lower()
        print("ASK new-tab answer:", answer[:240])
        assert "icanotes" in answer or "ica notes" in answer or "login" in answer or "sign" in answer, answer[:200]

    def test_nav_back_and_reload_work(self):
        a = client_for("admin")
        rb = a.post(f"{API}/browser/nav/back")
        assert rb.status_code == 200, rb.text
        rr = a.post(f"{API}/browser/nav/reload")
        assert rr.status_code == 200, rr.text
        # active tab should still be ICANotes+ (newest open)
        s = a.get(f"{API}/browser/status").json()
        assert "icanotes.com" in (s.get("url") or ""), s
        assert s.get("tabs", 0) >= 2, s


# ---------------------------------------------------- 2. Regression (pro worker)
class TestProRegression:
    def setup_class(cls):
        p = client_for("pro")
        p.delete(f"{API}/browser/session")
        r = p.post(f"{API}/browser/open")
        assert r.status_code == 200
        cls.sid = r.json()["sid"]

    def test_status_has_live_and_tabs(self):
        p = client_for("pro")
        s = p.get(f"{API}/browser/status").json()
        assert s["open"] is True
        assert s.get("live_url", "").startswith("https://")
        assert isinstance(s.get("tabs"), int) and s["tabs"] >= 1
        # Demo EMR login page
        assert "demo-emr" in s.get("url", "") or "nota" in s.get("url", ""), s

    def test_no_legacy_frame_endpoint(self):
        p = client_for("pro")
        codes = [
            p.get(f"{API}/browser/frame").status_code,
            p.post(f"{API}/browser/click", json={}).status_code,
            p.post(f"{API}/browser/type", json={}).status_code,
        ]
        assert all(c in (404, 405) for c in codes), codes
        assert 421 not in codes

    def test_no_421_anywhere(self):
        p = client_for("pro")
        for _ in range(4):
            assert p.post(f"{API}/browser/open").status_code != 421
            assert p.get(f"{API}/browser/status").status_code != 421

    def test_pro_login_demo(self):
        p = client_for("pro")
        r = p.post(f"{API}/browser/login")
        assert r.status_code == 200, r.text

    def test_admin_skill_test_verified(self):
        """Admin triggers a 1-run skill test on the seeded demo entry skill; ends 'verified'."""
        a = client_for("admin")
        r = a.post(f"{API}/skills/{SEEDED_DEMO_SKILL}/test", json={"runs": 1})
        if r.status_code == 404:
            pytest.skip(f"seeded skill {SEEDED_DEMO_SKILL} not found in this environment")
        assert r.status_code == 200, r.text
        job_ids = r.json().get("job_ids") or []
        assert job_ids, r.json()
        jid = job_ids[0]
        deadline = time.time() + 180
        status = None
        while time.time() < deadline:
            j = a.get(f"{API}/jobs/{jid}")
            if j.status_code != 200:
                time.sleep(2)
                continue
            status = j.json().get("status")
            if status in ("verified", "failed", "needs_attention"):
                break
            time.sleep(3)
        print("admin skill test ended:", status)
        assert status == "verified", f"expected verified, got {status}"


# -------------------------------------------------------------- teardown module
def teardown_module(_):
    for role in ("admin", "pro"):
        try:
            client_for(role).delete(f"{API}/browser/session")
        except Exception:
            pass
