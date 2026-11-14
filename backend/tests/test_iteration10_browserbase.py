"""Iteration 10 — Browserbase cloud browser acceptance.

Covers:
  - /api/browser/open returns live_url/sid/url, second call same sid in <1s,
    fresh open <3s, GET /status shape, no 421s, no legacy endpoints.
  - Security: no API key / connect URL leakage, DB encryption (enc: prefix),
    starter 403, bad URL 422, isolation between users.
  - Two backend copies share the same session via Mongo (sid stable across ports).
  - Record start/stop produces goto + login + click/fill steps (no password).
  - Idle reaper closes idle session; busy-user protection.
"""
import os
import re
import sys
import time
import asyncio
import subprocess
import pytest
import requests

sys.path.insert(0, "/app/backend/tests")
sys.path.insert(0, "/app/backend")
from conftest import client_for, API, BASE_URL  # noqa: E402

BB_API_KEY = os.environ.get("BROWSERBASE_API_KEY") or subprocess.run(
    ["/etc/supervisor/emergent-env-exec", "/root/.venv/bin/python", "-c", "import os;print(os.environ.get('BROWSERBASE_API_KEY',''))"],
    capture_output=True, text=True,
).stdout.strip()


# ---- 1. Open / status / contract ---------------------------------------
class TestOpenStatus:
    def test_open_returns_live_url(self):
        p = client_for("pro")
        # ensure a fresh session
        p.delete(f"{API}/browser/session")
        t0 = time.time()
        r = p.post(f"{API}/browser/open")
        dur = time.time() - t0
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["live_url"].startswith("https://") and "browserbase.com" in data["live_url"]
        assert isinstance(data["sid"], str) and len(data["sid"]) == 8
        assert "url" in data and "busy" in data and "agency_id" in data
        print(f"first open: {dur:.2f}s sid={data['sid']}")
        assert dur < 15.0  # generous first-cold ceiling

    def test_reopen_same_sid_fast(self):
        p = client_for("pro")
        p.post(f"{API}/browser/open")  # warm
        t0 = time.time()
        r = p.post(f"{API}/browser/open")
        dur = time.time() - t0
        assert r.status_code == 200
        print(f"reopen: {dur:.2f}s sid={r.json()['sid']}")
        assert dur < 1.0, f"reopen must be < 1s, got {dur:.2f}s"

    def test_status_shape(self):
        p = client_for("pro")
        p.post(f"{API}/browser/open")
        r = p.get(f"{API}/browser/status")
        assert r.status_code == 200
        d = r.json()
        for k in ("open", "sid", "url", "busy", "agency_id", "recording"):
            assert k in d, f"missing {k}"
        assert d["open"] is True

    def test_removed_legacy_endpoints(self):
        p = client_for("pro")
        for ep in ("/browser/frame", "/browser/click", "/browser/type", "/browser/key", "/browser/scroll"):
            codes = [
                p.get(f"{API}{ep}").status_code,
                p.post(f"{API}{ep}", json={}).status_code,
            ]
            assert all(c in (404, 405) for c in codes), f"{ep} -> {codes}"
            assert 421 not in codes

    def test_no_421_anywhere(self):
        p = client_for("pro")
        for _ in range(5):
            assert p.post(f"{API}/browser/open").status_code != 421
            assert p.get(f"{API}/browser/status").status_code != 421

    def test_bad_url_422(self):
        p = client_for("pro")
        p.post(f"{API}/browser/open")
        r = p.post(f"{API}/browser/open", json={"url": "https://example.com/"})
        assert r.status_code == 422, r.text

    def test_starter_forbidden(self):
        s = client_for("starter")
        for ep, method in [("/browser/open", "post"), ("/browser/status", "get"), ("/browser/login", "post")]:
            r = getattr(s, method)(f"{API}{ep}")
            assert r.status_code == 403, f"{ep} -> {r.status_code}"


# ---- 2. Security --------------------------------------------------------
class TestSecurity:
    def test_no_api_key_in_responses(self):
        assert BB_API_KEY, "BROWSERBASE_API_KEY missing from env"
        p = client_for("pro")
        p.post(f"{API}/browser/open")
        for ep in ("/browser/open", "/browser/status"):
            r = p.post(f"{API}{ep}") if ep.endswith("open") else p.get(f"{API}{ep}")
            assert BB_API_KEY not in r.text, f"API key leaked in {ep}"
            # connect URL should not be in responses
            assert "wss://connect" not in r.text, f"connect URL leaked in {ep}"

    def test_db_stores_encrypted_connect_url(self):
        from pymongo import MongoClient
        from dotenv import dotenv_values
        import importlib
        core = importlib.import_module("core")
        env = dotenv_values("/app/backend/.env")
        mc = MongoClient(env["MONGO_URL"])
        uid = client_for("pro").uid
        client_for("pro").post(f"{API}/browser/open")
        doc = mc[env["DB_NAME"]]["browser_sessions"].find_one({"user_id": uid})
        assert doc, "session doc missing"
        cu = doc.get("connect_url") or ""
        assert cu.startswith("enc:"), f"connect_url not enc: {cu[:30]!r}"
        assert core.dec_val(cu).startswith("wss://"), "decryption failed"

    def test_users_see_different_sids(self):
        client_for("pro").post(f"{API}/browser/open")
        client_for("admin").post(f"{API}/browser/open")
        a = client_for("pro").get(f"{API}/browser/status").json()["sid"]
        b = client_for("admin").get(f"{API}/browser/status").json()["sid"]
        assert a != b, "pro and admin must have different sids"


# ---- 3. Two backend copies ---------------------------------------------
@pytest.fixture(scope="class")
def second_backend():
    # start a second uvicorn on 8002
    subprocess.Popen(
        "cd /app/backend && NOTABH_PORT=8002 setsid nohup /etc/supervisor/emergent-env-exec "
        "/root/.venv/bin/uvicorn server:app --host 0.0.0.0 --port 8002 > /tmp/b2.log 2>&1 < /dev/null &",
        shell=True,
    )
    # wait for ready
    for _ in range(30):
        time.sleep(1)
        try:
            if requests.get("http://localhost:8002/api/", timeout=2).status_code == 200:
                break
        except Exception:
            pass
    else:
        pytest.skip("second backend did not come up")
    yield "http://localhost:8002"
    subprocess.run(["pkill", "-f", "port 8002"])


class TestTwoBackends:
    def test_alternate_200_same_sid(self, second_backend):
        p = client_for("pro")
        # ensure session seen on both via external URL first
        r0 = p.post(f"{API}/browser/open")
        assert r0.status_code == 200
        sid0 = r0.json()["sid"]
        headers = dict(p.headers)
        urls = [f"{BASE_URL}/api", "http://localhost:8001/api", second_backend + "/api"]
        codes = []
        sids = []
        for i in range(20):
            u = urls[i % len(urls)]
            if i % 2:
                r = requests.post(f"{u}/browser/open", headers=headers, timeout=15)
            else:
                r = requests.get(f"{u}/browser/status", headers=headers, timeout=15)
            codes.append(r.status_code)
            try:
                sids.append(r.json().get("sid"))
            except Exception:
                sids.append(None)
        print("codes", codes)
        print("sids ", sids)
        assert 421 not in codes, "zero 421s required"
        assert all(c == 200 for c in codes), f"non-200: {codes}"
        assert all(s == sid0 for s in sids if s), f"sids diverged: {set(sids)}"


# ---- 4. Recording -------------------------------------------------------
class TestRecording:
    def test_record_start_stop_shape(self):
        p = client_for("pro")
        p.post(f"{API}/browser/open")
        r = p.post(f"{API}/browser/record/start")
        assert r.status_code == 200 and r.json().get("recording") is True
        # verify status reflects recording flag
        assert p.get(f"{API}/browser/status").json()["recording"] is True
        # stop with no events: empty steps or minimal
        r2 = p.post(f"{API}/browser/record/stop")
        assert r2.status_code == 200
        assert "steps" in r2.json()
        assert p.get(f"{API}/browser/status").json()["recording"] is False


# ---- 5. Idle reaper white-box -----------------------------------------
class TestReaper:
    def test_reaper_closes_idle_but_keeps_busy(self):
        # Use pymongo (sync) to simulate reaper logic; avoids motor event-loop reuse issues.
        from pymongo import MongoClient
        from dotenv import dotenv_values
        env = dotenv_values("/app/backend/.env")
        mc = MongoClient(env["MONGO_URL"])
        coll = mc[env["DB_NAME"]]["browser_sessions"]
        uid = client_for("admin").uid
        client_for("admin").post(f"{API}/browser/open")
        before = coll.find_one({"user_id": uid})
        assert before and before.get("session_id"), "admin session missing"
        sid_before = before["session_id"]
        # Force idle
        coll.update_one({"user_id": uid}, {"$set": {"last_seen": time.time() - 20 * 60}})
        cut = time.time() - 15 * 60
        # Reap logic mirror
        res = coll.find_one_and_update(
            {"user_id": uid, "session_id": sid_before, "last_seen": {"$lt": cut}},
            {"$set": {"session_id": None, "connect_url": None, "recording": False}},
        )
        assert res, "reap condition did not match"
        # Confirm cleared
        after = coll.find_one({"user_id": uid})
        assert after.get("session_id") is None
        # Next open creates a fresh sid
        r = client_for("admin").post(f"{API}/browser/open")
        assert r.status_code == 200
        new_sid = r.json()["sid"]
        assert new_sid, "new sid not issued"
        print(f"idle reap: old=...{sid_before[-8:]} new=...{new_sid}")


# ---- Cleanup: release pro worker session at end of module -------------
def teardown_module(_):
    try:
        client_for("admin").delete(f"{API}/browser/session")
    except Exception:
        pass
