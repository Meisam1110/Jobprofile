import time

import pytest

from app import security
from conftest import PASSWORD


def test_starts_uninitialized_and_protected(client):
    # Runs first (module order): no account exists yet, nothing is readable.
    assert client.get("/api/auth/status").json()["initialized"] is False
    assert client.get("/api/health").status_code == 200
    for path in ("/api/profiles", "/api/analytics/dashboard", "/api/taxonomy", "/api/search?q=x", "/api/employees", "/api/reports"):
        assert client.get(path).status_code == 401, path
    assert client.post("/api/ai", json={"task": "chat"}).status_code == 401
    assert client.post("/api/profiles", json={"job_title": "x"}).status_code == 401


def test_first_run_setup(client, admin):
    assert client.get("/api/auth/status").json()["initialized"] is True
    again = client.post("/api/auth/setup", json={"username": "evil", "password": PASSWORD})
    assert again.status_code == 409  # setup is a one-time door
    me = client.get("/api/auth/me", headers=admin).json()
    assert me["role"] == "admin" and me["username"] == "boss"


def test_setup_rejects_weak_password(client):
    # (a second setup is refused anyway, so test the validator directly)
    assert security.validate_password_strength("short") is not None
    assert security.validate_password_strength("password") is not None
    assert security.validate_password_strength("a-long-enough-one") is None


def test_login_wrong_password_and_throttling(client, admin):
    for _ in range(5):
        assert client.post("/api/auth/login", json={"username": "boss", "password": "wrong-wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "boss", "password": PASSWORD}).status_code == 429  # locked out
    from app import models
    from app.database import SessionLocal

    with SessionLocal() as db:
        db.query(models.LoginFailure).delete()
        db.commit()
    assert client.post("/api/auth/login", json={"username": "boss", "password": PASSWORD}).status_code == 200


def test_no_default_accounts(client, admin):
    for name in ("admin", "hr", "demo"):
        r = client.post("/api/auth/login", json={"username": name, "password": "demo"})
        assert r.status_code == 401


def test_token_expiry_and_tampering(client, admin):
    token = security.make_token("boss", hours=1)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    expired = security.make_token("boss", hours=-1)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    forged = token[:-4] + ("0000" if not token.endswith("0000") else "1111")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_password_hash_roundtrip():
    stored = security.hash_password("another-Secret-1")
    assert stored.startswith("pbkdf2$") and "another" not in stored
    assert security.verify_password("another-Secret-1", stored)
    assert not security.verify_password("another-secret-1", stored)
    assert not security.verify_password("x", "garbage")


def test_change_password(client, users):
    h = users["employee"]
    assert client.post("/api/auth/change-password", json={"current_password": "nope", "new_password": "Brand-New-Pass9"}, headers=h).status_code == 403
    assert client.post("/api/auth/change-password", json={"current_password": PASSWORD, "new_password": "short"}, headers=h).status_code == 422
    assert client.post("/api/auth/change-password", json={"current_password": PASSWORD, "new_password": "Brand-New-Pass9"}, headers=h).status_code == 200
    assert client.post("/api/auth/login", json={"username": "employee1", "password": "Brand-New-Pass9"}).status_code == 200
    client.post("/api/auth/change-password", json={"current_password": "Brand-New-Pass9", "new_password": PASSWORD}, headers=h)


def test_user_management_and_last_admin(client, users):
    admin = users["admin"]
    assert client.get("/api/users", headers=users["employee"]).status_code == 403
    assert client.post("/api/users", json={"username": "x1", "role": "hr", "password": PASSWORD}, headers=users["hr"]).status_code == 403
    bad_role = client.post("/api/users", json={"username": "x2", "role": "superuser", "password": PASSWORD}, headers=admin)
    assert bad_role.status_code == 422
    dup = client.post("/api/users", json={"username": "hr1", "role": "hr", "password": PASSWORD}, headers=admin)
    assert dup.status_code == 409
    boss = next(u for u in client.get("/api/users", headers=admin).json() if u["username"] == "boss")
    # the only administrator can be neither demoted nor deactivated
    assert client.patch(f"/api/users/{boss['id']}", json={"role": "hr"}, headers=admin).status_code == 409
    assert client.patch(f"/api/users/{boss['id']}", json={"is_active": False}, headers=admin).status_code == 409
    # a deactivated user is locked out immediately, even with a valid token
    r = client.post("/api/users", json={"username": "temp1", "role": "manager", "password": PASSWORD}, headers=admin).json()
    tok = client.post("/api/auth/login", json={"username": "temp1", "password": PASSWORD}).json()["token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    client.patch(f"/api/users/{r['id']}", json={"is_active": False}, headers=admin)
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_role_enforced_on_writes(client, users):
    r = client.post("/api/profiles", json={"job_title": "Should Not Exist"}, headers=users["employee"])
    assert r.status_code == 403
    assert client.post("/api/profiles", json={"job_title": "Nope"}, headers=users["manager"]).status_code == 403


def test_api_keys(client, users):
    admin = users["admin"]
    assert client.post("/api/api-keys", json={"name": "bi", "role": "admin"}, headers=admin).status_code == 422
    made = client.post("/api/api-keys", json={"name": "power-bi", "role": "employee"}, headers=admin)
    assert made.status_code == 201
    key = made.json()["key"]
    assert key.startswith("jpms_")
    listing = client.get("/api/api-keys", headers=admin).json()
    assert listing[0]["name"] == "power-bi" and "key" not in listing[0] and "key_hash" not in listing[0]
    h = {"X-API-Key": key}
    assert client.get("/api/profiles", headers=h).status_code == 200          # read-only access works
    assert client.post("/api/profiles", json={"job_title": "x"}, headers=h).status_code == 403  # read-only
    assert client.get("/api/profiles", headers={"X-API-Key": "jpms_wrong"}).status_code == 401
    client.delete(f"/api/api-keys/{listing[0]['id']}", headers=admin)
    assert client.get("/api/profiles", headers=h).status_code == 401  # revoked
