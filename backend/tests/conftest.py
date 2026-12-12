"""Shared fixtures: one temp database per test session, users for every role."""
import os
import sys
import tempfile
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
_DB = Path(tempfile.mkdtemp()) / "jpms_test.db"
# Set JPMS_TEST_DATABASE_URL=postgresql+psycopg2://... to run the whole suite against PostgreSQL
# (the schema is wiped first, so use a throw-away database).
_URL = os.environ.get("JPMS_TEST_DATABASE_URL", "")
if _URL.startswith("postgresql"):
    import sqlalchemy

    _eng = sqlalchemy.create_engine(_URL, isolation_level="AUTOCOMMIT")
    with _eng.connect() as _c:
        _c.execute(sqlalchemy.text("DROP SCHEMA public CASCADE"))
        _c.execute(sqlalchemy.text("CREATE SCHEMA public"))
    _eng.dispose()
os.environ["JPMS_DATABASE_URL"] = _URL or f"sqlite:///{_DB}"
os.environ["JPMS_SCAN_INTERVAL_HOURS"] = "0"  # no background thread in tests
os.environ["JPMS_CAPTCHA_ENABLED"] = "false"  # the CAPTCHA has its own tests; everything else signs in directly
os.environ.pop("JPMS_ANTHROPIC_API_KEY", None)

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.similarity import INDEX

PASSWORD = "Str0ng-Passw0rd!"


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def _login(client, username, password=PASSWORD):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def admin(client):
    r = client.post("/api/auth/setup", json={"username": "boss", "full_name": "The Boss", "email": "boss@example.com", "password": PASSWORD})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def users(client, admin):
    """Headers for each role (admin created via first-run setup)."""
    out = {"admin": admin}
    for role in ("hr", "manager", "employee", "oa"):
        r = client.post("/api/users", json={"username": f"{role}1", "full_name": role.title(), "role": role, "password": PASSWORD}, headers=admin)
        assert r.status_code == 201, r.text
        out[role] = _login(client, f"{role}1")
    return out


@pytest.fixture(autouse=True)
def _fresh_index():
    INDEX.dirty = True
    yield


def new_profile(client, headers, title, **extra):
    body = {"job_title": title, "grade_code": "3", "mission": f"Mission of {title}", "responsibilities": [{"text": f"Do the work of {title}"}], **extra}
    r = client.post("/api/profiles", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def publish(client, headers, pid, password=PASSWORD):
    """Drive a profile from Draft to Published through the whole chain. The final approval is
    reserved for the OA specialist, so the whole chain is driven with that user's login."""
    headers = _login(client, "oa1")
    assert client.post(f"/api/profiles/{pid}/workflow", json={"action": "submit"}, headers=headers).status_code == 200
    for _ in range(10):
        status = client.get(f"/api/profiles/{pid}", headers=headers).json()["status"]
        if status == "Published":
            return
        r = client.post(f"/api/profiles/{pid}/workflow", json={"action": "approve", "password": password}, headers=headers)
        assert r.status_code == 200, r.text
    raise AssertionError("never published")
