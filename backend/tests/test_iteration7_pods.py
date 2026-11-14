"""Iteration 7 (updated to new 421 contract).
Prereqs: a second backend copy must be running on localhost:8002.
Primary backend on localhost:8001 (supervisor).
Non-owner backend now returns 421 (no proxy); LB/frontend retries.
"""
import os
import sys
import time
import pytest
import requests

sys.path.insert(0, os.path.dirname(__file__))
from conftest import client_for  # noqa

P1 = "http://localhost:8001"
P2 = "http://localhost:8002"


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


class TestMultiPodStability:
    def test_both_pods_alive_and_registered(self, mdb):
        deadline = time.time() + 15
        while time.time() < deadline:
            alive = list(mdb.pods.find({"beat": {"$gt": time.time() - 30}}))
            if len(alive) >= 2:
                break
            time.sleep(1)
        alive = list(mdb.pods.find({"beat": {"$gt": time.time() - 30}}))
        assert len(alive) >= 2, f"Expected >=2 alive pods, got {len(alive)}"

    def test_open_on_p1_makes_p1_owner_and_p2_returns_421(self, pro, mdb):
        r = requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={}, timeout=30)
        assert r.status_code == 200, r.text
        # Frame via p2 must now 421 (not proxied)
        for _ in range(10):
            t0 = time.time()
            fr = requests.get(P2 + "/api/browser/frame", headers=_auth(pro), timeout=5)
            elapsed = (time.time() - t0) * 1000
            assert fr.status_code == 421, f"frame via P2 -> {fr.status_code}"
            assert elapsed < 500, f"non-owner took {elapsed:.0f}ms"
        # Frame via p1 returns 200 consistently
        urls = set()
        for _ in range(10):
            fr = requests.get(P1 + "/api/browser/frame", headers=_auth(pro), timeout=20)
            assert fr.status_code == 200
            urls.add(fr.headers.get("X-Page-Url", ""))
        assert len(urls) == 1, urls
        owners = list(mdb.browser_owners.find({"user_id": pro.uid}))
        assert len(owners) == 1

    def test_click_and_type_421_on_non_owner(self, pro):
        rc = requests.post(P2 + "/api/browser/click", headers=_auth(pro), json={"x": 10, "y": 10}, timeout=5)
        assert rc.status_code == 421, rc.text
        rt = requests.post(P2 + "/api/browser/type", headers=_auth(pro), json={"text": ""}, timeout=5)
        assert rt.status_code == 421, rt.text
        # Owner still works
        rc2 = requests.post(P1 + "/api/browser/click", headers=_auth(pro), json={"x": 10, "y": 10}, timeout=10)
        assert rc2.status_code == 200

    def test_open_agency_via_p2_returns_421_does_not_switch(self, pro, mdb):
        ag = mdb.agencies.find_one({"user_id": pro.uid, "emr_system": "nota_demo"})
        assert ag, "pro must have a demo agency"
        r = requests.post(P2 + "/api/browser/open", headers=_auth(pro), json={"agency_id": ag["id"]}, timeout=5)
        assert r.status_code == 421
        # Verify still owned on p1 and on demo agency after p1 call
        r2 = requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={"agency_id": ag["id"]}, timeout=30)
        assert r2.status_code == 200
        fr = requests.get(P1 + "/api/browser/frame", headers=_auth(pro), timeout=20)
        assert fr.headers.get("X-Agency") == ag["id"]


class TestOwnerFailover:
    def test_421_when_owner_unreachable_then_recovers(self, pro, mdb):
        requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={}, timeout=30)
        # Point owner at a fake pod with alive beat -> p1 is NOT owner -> p1 returns 421 immediately
        fake = {"pod_id": "fake-pod", "addr": "http://10.255.255.1:8001", "beat": time.time()}
        mdb.pods.update_one({"pod_id": "fake-pod"}, {"$set": fake}, upsert=True)
        old_owner = mdb.browser_owners.find_one({"user_id": pro.uid})
        mdb.browser_owners.update_one({"user_id": pro.uid}, {"$set": {"pod_id": "fake-pod", "addr": fake["addr"]}})
        try:
            t0 = time.time()
            fr = requests.get(P1 + "/api/browser/frame", headers=_auth(pro), timeout=5)
            elapsed = (time.time() - t0) * 1000
            assert fr.status_code == 421
            assert elapsed < 500, f"took {elapsed:.0f}ms"
            # Kill fake pod liveness -> next request takes over
            mdb.pods.delete_one({"pod_id": "fake-pod"})
            time.sleep(0.2)
            fr2 = requests.get(P1 + "/api/browser/frame", headers=_auth(pro), timeout=20)
            assert fr2.status_code == 200
            owner = mdb.browser_owners.find_one({"user_id": pro.uid})
            assert owner["pod_id"] != "fake-pod"
        finally:
            mdb.pods.delete_one({"pod_id": "fake-pod"})
            if old_owner and old_owner["pod_id"] != "fake-pod":
                mdb.browser_owners.update_one({"user_id": pro.uid},
                                              {"$set": {"pod_id": old_owner["pod_id"], "addr": old_owner["addr"]}})


class TestAgencyAndLogin:
    def test_open_no_body_uses_last_or_newest(self, pro):
        requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={}, timeout=30)
        r = requests.post(P1 + "/api/browser/open", headers=_auth(pro), timeout=30)
        assert r.status_code == 200
        assert r.json().get("agency_id"), r.json()

    def test_unknown_agency_404(self, pro):
        r = requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={"agency_id": "no-such-agency"}, timeout=10)
        assert r.status_code == 404

    def test_frame_has_x_agency_header(self, pro):
        fr = requests.get(P1 + "/api/browser/frame", headers=_auth(pro), timeout=20)
        assert fr.status_code == 200
        assert "X-Agency" in fr.headers
