"""Iteration 7 — Multi-backend (pods) stability + agency/login/assistant tests.
Prereqs: a second backend copy must be running on localhost:8002.
Primary backend on localhost:8001 (supervisor).
We hit localhost directly to force the request to a specific pod (bypass ingress load-balancer).
"""
import os
import sys
import time
import pytest
import requests

sys.path.insert(0, os.path.dirname(__file__))
from conftest import client_for  # noqa

# Always use localhost for pod-targeted calls (so we control which pod handles)
P1 = "http://localhost:8001"
P2 = "http://localhost:8002"


def _auth(c):
    return {"Authorization": c.headers["Authorization"]}


# --- Mongo helpers (inspect pods / owners / jobs) ---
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
    """The reported production bug: with 2 backends, frames alternate between sites."""

    def test_both_pods_alive_and_registered(self, mdb):
        # Wait for the second pod to heartbeat
        deadline = time.time() + 15
        while time.time() < deadline:
            alive = list(mdb.pods.find({"beat": {"$gt": time.time() - 30}}))
            if len(alive) >= 2:
                break
            time.sleep(1)
        alive = list(mdb.pods.find({"beat": {"$gt": time.time() - 30}}))
        print("alive pods:", [{"pod": p["pod_id"][:8], "addr": p["addr"]} for p in alive])
        assert len(alive) >= 2, f"Expected >=2 alive pods, got {len(alive)}"

    def test_open_then_alternate_frame_between_pods(self, pro, mdb):
        # Open fresh session via pod1
        r = requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={})
        assert r.status_code == 200, r.text
        base_url = r.json()["url"]
        print("opened at:", base_url)

        urls_seen = []
        for i in range(20):
            port = P1 if i % 2 == 0 else P2
            fr = requests.get(port + "/api/browser/frame", headers=_auth(pro), timeout=20)
            assert fr.status_code == 200, f"frame via {port} iteration {i} -> {fr.status_code}: {fr.text[:200]}"
            page_url = fr.headers.get("X-Page-Url", "")
            urls_seen.append((port[-4:], page_url))
            assert len(fr.content) > 5000, f"frame too small on {port}"

        unique = set(u for _, u in urls_seen)
        print("unique X-Page-Url values seen:", unique)
        assert len(unique) == 1, f"Pages alternated between pods: {urls_seen}"

        # exactly one owner row
        owners = list(mdb.browser_owners.find({"user_id": pro.uid}))
        assert len(owners) == 1, f"expected 1 owner row, got {len(owners)}: {owners}"

    def test_click_via_pod2_affects_pod1_view(self, pro):
        # Reset to known page: demo EMR login via pod1
        from conftest import client_for as _cf
        p = _cf("pro")
        r = requests.post(P1 + "/api/browser/open",
                          headers=_auth(p),
                          json={"url": "http://localhost:8001/api/demo-emr/login"})
        assert r.status_code == 200, r.text
        time.sleep(0.5)

        # Click via pod2 at an area that shouldn't navigate - just verify routing works consistently
        rc = requests.post(P2 + "/api/browser/click", headers=_auth(p), json={"x": 10, "y": 10})
        assert rc.status_code == 200, rc.text

        # Type via pod2 (no-op on empty focus, but should succeed via owner proxy)
        rt = requests.post(P2 + "/api/browser/type", headers=_auth(p), json={"text": ""})
        assert rt.status_code == 200, rt.text

        # Frame via pod1 should still show the demo EMR login URL
        fr = requests.get(P1 + "/api/browser/frame", headers=_auth(p))
        assert fr.status_code == 200
        assert "demo-emr" in fr.headers.get("X-Page-Url", ""), fr.headers.get("X-Page-Url")

    def test_open_agency_via_pod2_reflects_on_pod1(self, pro, mdb):
        # Find pro's demo agency id
        ag = mdb.agencies.find_one({"user_id": pro.uid, "emr_system": "nota_demo"})
        assert ag, "pro must have a demo agency"

        r = requests.post(P2 + "/api/browser/open",
                          headers=_auth(pro),
                          json={"agency_id": ag["id"]})
        assert r.status_code == 200, r.text
        time.sleep(0.5)
        fr = requests.get(P1 + "/api/browser/frame", headers=_auth(pro))
        assert fr.status_code == 200
        assert fr.headers.get("X-Agency") == ag["id"], (fr.headers.get("X-Agency"), ag["id"])


class TestOwnerFailover:
    def test_421_when_owner_unreachable_then_recovers(self, pro, mdb):
        # Make sure session exists first
        requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={})

        # Inject fake pod & owner
        fake = {"pod_id": "fake-pod", "addr": "http://10.255.255.1:8001", "beat": time.time()}
        mdb.pods.update_one({"pod_id": "fake-pod"}, {"$set": fake}, upsert=True)
        old_owner = mdb.browser_owners.find_one({"user_id": pro.uid})
        mdb.browser_owners.update_one({"user_id": pro.uid},
                                      {"$set": {"pod_id": "fake-pod", "addr": fake["addr"]}})

        try:
            fr = requests.get(P1 + "/api/browser/frame", headers=_auth(pro), timeout=15)
            assert fr.status_code == 421, f"Expected 421, got {fr.status_code}: {fr.text[:200]}"
            detail = fr.json().get("detail", "")
            assert "reconnect" in detail.lower() or "try again" in detail.lower(), detail

            # Remove the fake pods row -> next req should take over to live pod and return 200
            mdb.pods.delete_one({"pod_id": "fake-pod"})
            time.sleep(0.2)
            fr2 = requests.get(P1 + "/api/browser/frame", headers=_auth(pro), timeout=20)
            assert fr2.status_code == 200, f"Recovery failed: {fr2.status_code}: {fr2.text[:200]}"
            owner = mdb.browser_owners.find_one({"user_id": pro.uid})
            assert owner["pod_id"] != "fake-pod"
        finally:
            mdb.pods.delete_one({"pod_id": "fake-pod"})
            if old_owner and old_owner["pod_id"] != "fake-pod":
                mdb.browser_owners.update_one({"user_id": pro.uid},
                                              {"$set": {"pod_id": old_owner["pod_id"], "addr": old_owner["addr"]}})


class TestAgencyAndLogin:
    def test_open_no_body_uses_last_or_newest(self, pro, mdb):
        # Clear session owner to force a fresh open via pod1
        requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={})
        r = requests.post(P1 + "/api/browser/open", headers=_auth(pro))
        assert r.status_code == 200
        # should have an agency_id
        assert r.json().get("agency_id"), r.json()

    def test_unknown_agency_404(self, pro):
        r = requests.post(P1 + "/api/browser/open",
                          headers=_auth(pro),
                          json={"agency_id": "no-such-agency"})
        assert r.status_code == 404, r.text

    def test_frame_has_x_agency_header(self, pro, mdb):
        fr = requests.get(P1 + "/api/browser/frame", headers=_auth(pro))
        assert fr.status_code == 200
        assert "X-Agency" in fr.headers

    def test_login_422_when_no_saved_login(self, pro, mdb):
        # Create a TEST_ agency with no saved EMR login
        r = requests.post(P1 + "/api/agencies", headers=_auth(pro),
                          json={"name": "TEST_NoLogin", "emr_system": "icanotes_classic"})
        assert r.status_code == 200, r.text
        new_ag = r.json()
        aid = new_ag["id"]
        try:
            # switch to it
            op = requests.post(P1 + "/api/browser/open", headers=_auth(pro),
                               json={"agency_id": aid})
            assert op.status_code in (200, 422), op.text  # may 422 if guard navigates fine or similar
            lr = requests.post(P1 + "/api/browser/login", headers=_auth(pro), timeout=30)
            assert lr.status_code == 422, lr.text
            assert "login" in lr.json().get("detail", "").lower() or "workspace" in lr.json().get("detail", "").lower()
        finally:
            # switch back to demo first, then delete TEST agency
            demo = mdb.agencies.find_one({"user_id": pro.uid, "emr_system": "nota_demo"})
            if demo:
                requests.post(P1 + "/api/browser/open", headers=_auth(pro),
                              json={"agency_id": demo["id"]})
            requests.delete(P1 + f"/api/agencies/{aid}", headers=_auth(pro))

    def test_login_signs_into_demo_emr(self, pro, mdb):
        # Ensure on demo agency
        ag = mdb.agencies.find_one({"user_id": pro.uid, "emr_system": "nota_demo"})
        requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={"agency_id": ag["id"]})
        time.sleep(0.5)
        r = requests.post(P1 + "/api/browser/login", headers=_auth(pro), timeout=60)
        assert r.status_code == 200, r.text
        assert "demo-emr" in r.json().get("url", "") or r.json().get("ok")


class TestAssistant:
    def test_empty_question_422(self, pro):
        r = requests.post(P1 + "/api/browser/ask", headers=_auth(pro),
                          json={"question": "   ", "session_id": "TEST_sess_empty"})
        assert r.status_code == 422

    def test_starter_forbidden(self):
        starter = client_for("starter")
        r = requests.post(P1 + "/api/browser/ask", headers=_auth(starter),
                          json={"question": "What is on this page?", "session_id": "TEST_sess_starter"})
        assert r.status_code == 403

    def test_ask_answers_about_page(self, pro):
        sid = f"TEST_sess_{int(time.time())}"
        r = requests.post(P1 + "/api/browser/ask", headers=_auth(pro),
                          json={"question": "What is on this page?", "session_id": sid}, timeout=60)
        assert r.status_code == 200, r.text
        ans = r.json()["answer"]
        assert len(ans) > 5
        print("assistant answer:", ans[:200])

        # chat history returns in order
        h = requests.get(P1 + f"/api/browser/chat?session_id={sid}", headers=_auth(pro))
        assert h.status_code == 200
        hist = h.json()
        assert len(hist) >= 2 and hist[0]["role"] == "worker"
        assert hist[1]["role"] == "assistant"

        # different session empty
        h2 = requests.get(P1 + "/api/browser/chat?session_id=TEST_other_empty",
                         headers=_auth(pro))
        assert h2.status_code == 200 and h2.json() == []

    def test_teaching_and_knowledge(self, pro, mdb):
        sid = f"TEST_teach_{int(time.time())}"
        r = requests.post(P1 + "/api/browser/ask", headers=_auth(pro),
                          json={"question": "Remember that at my agency notes must be submitted the same day.",
                                "session_id": sid}, timeout=60)
        assert r.status_code == 200, r.text
        learned = r.json().get("learned")
        print("learned:", learned)

        # GET knowledge
        k = requests.get(P1 + "/api/browser/knowledge", headers=_auth(pro))
        assert k.status_code == 200
        items = k.json()
        kid = None
        if learned:
            kid = learned.get("id")
            assert any(f["id"] == kid for f in items), items
        # cleanup any tip we created
        if kid:
            d = requests.delete(P1 + f"/api/browser/knowledge/{kid}", headers=_auth(pro))
            assert d.status_code == 200

    def test_assistant_msgs_encrypted_in_mongo(self, pro, mdb):
        sid = f"TEST_enc_{int(time.time())}"
        r = requests.post(P1 + "/api/browser/ask", headers=_auth(pro),
                          json={"question": "Give me a one word answer: hello.", "session_id": sid}, timeout=60)
        assert r.status_code == 200
        # Raw mongo doc text should start with 'enc:'
        docs = list(mdb.assistant_msgs.find({"user_id": pro.uid, "session_id": sid}))
        assert docs, "no msgs persisted"
        for d in docs:
            assert d["text"].startswith("enc:"), f"not encrypted at rest: {d['text'][:40]}"


@pytest.fixture(scope="session", autouse=True)
def _cleanup_knowledge_at_end():
    yield
    # Cleanup TEST_ assistant sessions created
    try:
        from dotenv import dotenv_values
        from pymongo import MongoClient
        env = dotenv_values("/app/backend/.env")
        m = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
        m.assistant_msgs.delete_many({"session_id": {"$regex": "^TEST_"}})
    except Exception as e:
        print("cleanup failed:", e)
