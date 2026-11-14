"""Iteration 6: EMR catalogue + cloud browser guard + login step regression."""
import time
import pytest
import requests
from conftest import client_for, API


EXPECTED_EMRS = {
    "icanotes_classic": ("ICANotes Classic", "https://ehr.icanotes.com/"),
    "icanotes_plus": ("ICANotes+", "https://app.icanotes.com/landing"),
    "carecloud": ("CareCloud", "https://community.carecloud.com/"),
    "airfistuus": ("Airfistuus", "https://airfistuus.com/login"),
}


# ---------- /api/emrs catalogue ----------
class TestEmrCatalogue:
    def test_list_emrs(self):
        admin = client_for("admin")
        r = admin.get(f"{API}/emrs")
        assert r.status_code == 200
        data = {x["key"]: (x["name"], x["url"]) for x in r.json()}
        for k, v in EXPECTED_EMRS.items():
            assert data.get(k) == v, f"catalogue mismatch for {k}: {data.get(k)}"


# ---------- POST /api/agencies catalogue behavior ----------
class TestAgencyCatalogue:
    @pytest.fixture(autouse=True)
    def _cleanup(self):
        self.created = []
        yield
        pro = client_for("pro")
        for aid in self.created:
            try:
                pro.delete(f"{API}/agencies/{aid}")
            except Exception:
                pass

    def _make_room(self, pro_s):
        # pro cap=3, pro already has "Harbor PRP". Delete any TEST_ agencies from prior runs, keep Harbor
        ags = pro_s.get(f"{API}/agencies").json()
        for a in ags:
            if a.get("name", "").startswith("TEST_"):
                # need clients=0; our tests never add clients
                pro_s.delete(f"{API}/agencies/{a['id']}")

    def test_known_system_overrides_client_url(self):
        pro = client_for("pro")
        self._make_room(pro)
        # send junk url, backend should overwrite from catalogue
        r = pro.post(f"{API}/agencies", json={
            "name": "TEST_ICANotesC", "program_type": "PRP",
            "emr_system": "icanotes_classic",
            "emr_name": "should be overwritten",
            "emr_url": "https://evil.example.com/",
        })
        assert r.status_code == 200, r.text
        a = r.json()
        self.created.append(a["id"])
        assert a["emr_name"] == "ICANotes Classic"
        assert a["emr_url"] == "https://ehr.icanotes.com/"

    def test_unknown_system_422(self):
        pro = client_for("pro")
        self._make_room(pro)
        r = pro.post(f"{API}/agencies", json={
            "name": "TEST_Bogus", "program_type": "PRP",
            "emr_system": "no_such_system",
        })
        assert r.status_code == 422, r.text

    def test_other_https_still_works(self):
        pro = client_for("pro")
        self._make_room(pro)
        r = pro.post(f"{API}/agencies", json={
            "name": "TEST_Other", "program_type": "PRP",
            "emr_system": "other",
            "emr_name": "External",
            "emr_url": "https://www.icanotes.com/",
        })
        assert r.status_code == 200, r.text
        a = r.json()
        self.created.append(a["id"])
        assert a["emr_url"] == "https://www.icanotes.com/"

    def test_nota_demo_still_works(self):
        pro = client_for("pro")
        self._make_room(pro)
        r = pro.post(f"{API}/agencies", json={
            "name": "TEST_Demo2", "program_type": "PRP",
            "emr_system": "nota_demo",
        })
        assert r.status_code == 200, r.text
        a = r.json()
        self.created.append(a["id"])
        assert a["emr_name"] == "notaBH Demo EMR"


# ---------- Guard / browser open ----------
class TestBrowserGuard:
    def test_admin_opens_each_catalogue_emr(self):
        admin = client_for("admin")
        for _, (_, url) in EXPECTED_EMRS.items():
            r = admin.post(f"{API}/browser/open", json={"url": url})
            assert r.status_code == 200, f"{url} -> {r.status_code} {r.text[:200]}"
        # frame returns a reasonably sized JPEG
        fr = admin.get(f"{API}/browser/frame")
        assert fr.status_code == 200
        assert fr.headers.get("content-type", "").startswith("image/jpeg")
        assert len(fr.content) > 10_000, f"frame too small: {len(fr.content)}"
        # status: blocked list empty
        st = admin.get(f"{API}/browser/status").json()
        assert st.get("blocked") == [], f"blocked hosts: {st.get('blocked')}"

    def test_admin_blocks_example_com(self):
        admin = client_for("admin")
        r = admin.post(f"{API}/browser/open", json={"url": "https://example.com/"})
        assert r.status_code == 422, r.text

    def test_pro_blocks_example_com(self):
        pro = client_for("pro")
        r = pro.post(f"{API}/browser/open", json={"url": "https://example.com/"})
        assert r.status_code == 422, r.text

    def test_pro_without_icanotes_agency_cannot_open_it(self):
        pro = client_for("pro")
        # ensure no icanotes agency present
        ags = pro.get(f"{API}/agencies").json()
        for a in ags:
            if a.get("emr_system") in ("icanotes_classic", "icanotes_plus"):
                pro.delete(f"{API}/agencies/{a['id']}")
        r = pro.post(f"{API}/browser/open", json={"url": "https://ehr.icanotes.com/"})
        assert r.status_code == 422, r.text

    def test_pro_with_icanotes_plus_agency_can_open(self):
        pro = client_for("pro")
        # delete TEST_ from prior
        for a in pro.get(f"{API}/agencies").json():
            if a.get("name", "").startswith("TEST_"):
                pro.delete(f"{API}/agencies/{a['id']}")
        created = pro.post(f"{API}/agencies", json={
            "name": "TEST_ICA+", "program_type": "PRP", "emr_system": "icanotes_plus",
        })
        assert created.status_code == 200, created.text
        aid = created.json()["id"]
        try:
            r = pro.post(f"{API}/browser/open", json={"url": "https://app.icanotes.com/landing"})
            assert r.status_code == 200, f"{r.status_code} {r.text[:200]}"
        finally:
            pro.delete(f"{API}/agencies/{aid}")
            # return pro to demo EMR
            pro.post(f"{API}/browser/open", json={"url": "http://localhost:8001/api/demo-emr/login"})

    def test_private_and_internal_blocked(self):
        admin = client_for("admin")
        for bad in [
            "http://localhost:8001/api/",
            "http://localhost:8001/api/me",
            "http://169.254.169.254/",
            "http://127.0.0.1:8001/api/demo-emr/login",
        ]:
            r = admin.post(f"{API}/browser/open", json={"url": bad})
            assert r.status_code == 422, f"{bad} -> {r.status_code} {r.text[:200]}"

    def test_demo_emr_localhost_allowed(self):
        admin = client_for("admin")
        r = admin.post(f"{API}/browser/open", json={"url": "http://localhost:8001/api/demo-emr/login"})
        assert r.status_code == 200, r.text


# ---------- Regression: admin demo skill test still passes ----------
class TestDemoSkillRegression:
    def test_admin_skill_test_passes(self):
        admin = client_for("admin")
        skills = admin.get(f"{API}/skills").json()
        demo = next((s for s in skills if s.get("seed") == "demo-entry"), None)
        assert demo, "demo-entry seed skill missing"
        r = admin.post(f"{API}/skills/{demo['id']}/test", json={"runs": 1})
        assert r.status_code == 200, r.text
        job_ids = r.json().get("job_ids") or []
        assert job_ids
        jid = job_ids[0]
        # poll
        final = None
        for _ in range(120):
            j = admin.get(f"{API}/jobs/{jid}").json()
            if j.get("status") in ("verified", "failed", "needs_attention", "cancelled"):
                final = j.get("status")
                break
            time.sleep(2)
        assert final == "verified", f"job ended {final}: {j.get('error')}"


# ---------- Cleanup: leave pro on demo EMR ----------
def test_zzz_reset_pro_to_demo():
    pro = client_for("pro")
    r = pro.post(f"{API}/browser/open", json={"url": "http://localhost:8001/api/demo-emr/login"})
    assert r.status_code == 200
