"""Iteration 8 — Multi-backend (pods) new contract.
Old: non-owning backend proxied /api/browser/* to the owner.
New: non-owning backend returns 421 IMMEDIATELY (no proxy); frontend/LB retries.

Prereqs: a second backend copy must be running on localhost:8002.
"""
import os
import random
import statistics
import sys
import time
import pytest
import requests

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, "/app/backend")
from conftest import client_for  # noqa

P1 = "http://localhost:8001"
P2 = "http://localhost:8002"

BROWSER_ROUTES_GET = ["/api/browser/frame", "/api/browser/status",
                     "/api/browser/knowledge", "/api/browser/chat?session_id=TEST_x"]
BROWSER_ROUTES_POST = [
    ("/api/browser/open", {}),
    ("/api/browser/click", {"x": 10, "y": 10}),
    ("/api/browser/type", {"text": ""}),
    ("/api/browser/ask", {"question": "hi", "session_id": "TEST_x"}),
    ("/api/browser/login", None),
]


def _auth(c):
    return {"Authorization": c.headers["Authorization"]}


@pytest.fixture(scope="module")
def mdb():
    from dotenv import dotenv_values
    from pymongo import MongoClient
    env = dotenv_values("/app/backend/.env")
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


@pytest.fixture(scope="module")
def pro():
    return client_for("pro")


class TestBothPodsHeartbeat:
    def test_both_pods_alive(self, mdb):
        deadline = time.time() + 15
        while time.time() < deadline:
            alive = list(mdb.pods.find({"beat": {"$gt": time.time() - 30}}))
            if len(alive) >= 2:
                break
            time.sleep(1)
        alive = list(mdb.pods.find({"beat": {"$gt": time.time() - 30}}))
        assert len(alive) >= 2, f"Expected >=2 alive pods, got {len(alive)}"


class TestOwnershipAnd421:
    def test_open_on_p1_makes_p1_owner(self, pro, mdb):
        r = requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={}, timeout=30)
        assert r.status_code == 200, r.text
        owners = list(mdb.browser_owners.find({"user_id": pro.uid}))
        assert len(owners) == 1
        pods_rows = list(mdb.pods.find({"pod_id": owners[0]["pod_id"], "beat": {"$gt": time.time() - 30}}))
        assert pods_rows, "owner pod not alive"
        # Store owner addr for later assertion (should match 8001)
        assert ":8001" in owners[0]["addr"], owners[0]["addr"]

    @pytest.mark.parametrize("path", BROWSER_ROUTES_GET)
    def test_get_on_non_owner_returns_421_fast(self, pro, path):
        t0 = time.time()
        r = requests.get(P2 + path, headers=_auth(pro), timeout=5)
        elapsed_ms = (time.time() - t0) * 1000
        assert r.status_code == 421, f"{path} -> {r.status_code}: {r.text[:200]}"
        detail = r.json().get("detail", "")
        assert "reconnect" in detail.lower() or "try again" in detail.lower(), detail
        assert elapsed_ms < 500, f"{path} took {elapsed_ms:.0f}ms (expected <300, allowing <500)"

    @pytest.mark.parametrize("path,body", BROWSER_ROUTES_POST)
    def test_post_on_non_owner_returns_421_fast(self, pro, path, body):
        t0 = time.time()
        if body is None:
            r = requests.post(P2 + path, headers=_auth(pro), timeout=5)
        else:
            r = requests.post(P2 + path, headers=_auth(pro), json=body, timeout=5)
        elapsed_ms = (time.time() - t0) * 1000
        assert r.status_code == 421, f"{path} -> {r.status_code}: {r.text[:200]}"
        assert elapsed_ms < 500, f"{path} took {elapsed_ms:.0f}ms"

    def test_non_owner_does_not_create_session(self, pro):
        # Hit several routes on p2; p2 must not have a session for pro user
        for p, b in BROWSER_ROUTES_POST[:3]:
            if b is None:
                requests.post(P2 + p, headers=_auth(pro), timeout=5)
            else:
                requests.post(P2 + p, headers=_auth(pro), json=b, timeout=5)
        # /api/browser/status on p2 is also 421 (routed), so we can't query sessions over API.
        # Verify indirectly: frame on p1 still has X-Page-Url (owner kept)
        fr = requests.get(P1 + "/api/browser/frame", headers=_auth(pro), timeout=20)
        assert fr.status_code == 200
        assert fr.headers.get("X-Page-Url"), fr.headers

    def test_owner_still_200_on_p1(self, pro):
        fr = requests.get(P1 + "/api/browser/frame", headers=_auth(pro), timeout=20)
        assert fr.status_code == 200

    def test_non_browser_routes_work_on_both(self, pro):
        for base in (P1, P2):
            me = requests.get(base + "/api/me", headers=_auth(pro), timeout=10)
            assert me.status_code == 200, f"{base}/api/me -> {me.status_code}"
            cl = requests.get(base + "/api/clients", headers=_auth(pro), timeout=10)
            assert cl.status_code == 200, f"{base}/api/clients -> {cl.status_code}"


class TestLoadBalancerSimulation:
    """Simulate the ingress LB: random pod per attempt, retry on 421 up to 14x at 60ms."""

    def _call(self, method, path, auth, body=None, max_retries=14, delay=0.06):
        retries = 0
        t0 = time.time()
        last = None
        for i in range(max_retries + 1):
            base = random.choice([P1, P2])
            if method == "GET":
                r = requests.get(base + path, headers=auth, timeout=10)
            else:
                r = requests.post(base + path, headers=auth, json=body or {}, timeout=15)
            last = r
            if r.status_code != 421:
                return r, retries, (time.time() - t0) * 1000
            retries += 1
            time.sleep(delay)
        return last, retries, (time.time() - t0) * 1000

    def test_200_frames_and_20_actions(self, pro):
        # Ensure session is open first
        requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={}, timeout=30)
        auth = _auth(pro)

        times = []
        retries_seen = []
        urls = set()
        failures = 0
        for _ in range(200):
            r, n, ms = self._call("GET", "/api/browser/frame", auth)
            if r.status_code != 200:
                failures += 1
                continue
            times.append(ms)
            retries_seen.append(n)
            urls.add(r.headers.get("X-Page-Url", ""))
        print(f"frames: 200 - failures={failures}, median={statistics.median(times):.0f}ms, "
              f"max_retries={max(retries_seen)}, p95={sorted(times)[int(len(times)*0.95)-1]:.0f}ms")
        assert failures == 0, f"{failures} frame fetches failed"
        assert len(urls) == 1, f"X-Page-Url varied across frames: {urls}"
        assert statistics.median(times) < 400, f"median {statistics.median(times):.0f}ms > 400ms"

        action_failures = 0
        for i in range(20):
            method, path, body = (("POST", "/api/browser/click", {"x": 10, "y": 10}) if i % 2 == 0
                                  else ("POST", "/api/browser/type", {"text": ""}))
            r, _, _ = self._call(method, path, auth, body)
            if r.status_code != 200:
                action_failures += 1
                print("action fail:", path, r.status_code, r.text[:200])
        assert action_failures == 0, f"{action_failures}/20 actions failed"


class TestFailover:
    def test_owner_dies_then_next_request_takes_over(self, pro, mdb):
        # Ensure open session (owner is 8001)
        requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={}, timeout=30)
        old_owner = mdb.browser_owners.find_one({"user_id": pro.uid})
        assert old_owner, "must have owner"

        # Point owner at a fake pod_id with NO alive pods row
        mdb.browser_owners.update_one({"user_id": pro.uid},
                                      {"$set": {"pod_id": "fake-dead", "addr": "http://10.255.255.1:8001"}})
        try:
            # A live backend (either one; use p1) should take over -> 200
            r = requests.get(P1 + "/api/browser/frame", headers=_auth(pro), timeout=20)
            assert r.status_code == 200, f"Expected 200 after takeover, got {r.status_code}: {r.text[:200]}"
            new_owner = mdb.browser_owners.find_one({"user_id": pro.uid})
            assert new_owner["pod_id"] != "fake-dead"
        finally:
            # Leave a clean state: test above already seized ownership; nothing more to restore.
            pass


class TestInstallRace:
    """browser.py BrowserManager.start() must refuse to launch while install task is running."""

    def test_start_raises_503_while_installing(self):
        import asyncio
        from browser import BrowserManager
        from fastapi import HTTPException

        async def run():
            m = BrowserManager()
            # Simulate in-progress install
            m.installing = asyncio.create_task(asyncio.sleep(5))
            try:
                await m.start()
                return False, "did not raise"
            except HTTPException as e:
                return e.status_code == 503, f"status={e.status_code} detail={e.detail}"
            finally:
                m.installing.cancel()
                try:
                    await m.installing
                except (Exception, asyncio.CancelledError):
                    pass

        ok, msg = asyncio.run(run())
        assert ok, msg

    def test_start_raises_503_while_installing_even_if_exe_exists(self, monkeypatch):
        import asyncio
        from browser import BrowserManager
        from fastapi import HTTPException

        async def run():
            m = BrowserManager()
            m.installing = asyncio.create_task(asyncio.sleep(5))
            # Force find_exe to return a path
            m.find_exe = lambda: "/tmp/fake-chrome"
            try:
                await m.start()
                return False, "did not raise"
            except HTTPException as e:
                return e.status_code == 503, f"status={e.status_code} detail={e.detail}"
            finally:
                m.installing.cancel()
                try:
                    await m.installing
                except (Exception, asyncio.CancelledError):
                    pass

        ok, msg = asyncio.run(run())
        assert ok, msg
