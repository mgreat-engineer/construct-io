import os
import sys
import pytest
import requests
from dotenv import dotenv_values

sys.path.insert(0, "/app/scripts")
from e2e_smoke import token_for  # noqa: E402

BASE_URL = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
API = BASE_URL + "/api"

EMAILS = {
    "pro": "pro.worker+clerk_test@example.com",
    "starter": "starter.worker+clerk_test@example.com",
    "new": "new.worker+clerk_test@example.com",
    "admin": "nota.admin+clerk_test@example.com",
}
_cache = {}


def client_for(kind):
    if kind not in _cache:
        uid, tok = token_for(EMAILS[kind])
        s = requests.Session()
        s.headers.update({"Authorization": f"Bearer {tok}"})
        s.uid = uid
        _cache[kind] = s
    return _cache[kind]


@pytest.fixture(scope="session")
def pro():
    return client_for("pro")


@pytest.fixture(scope="session")
def starter():
    return client_for("starter")


@pytest.fixture(scope="session")
def neww():
    return client_for("new")


@pytest.fixture(scope="session")
def admin():
    return client_for("admin")
