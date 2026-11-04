import time

from sqlalchemy import inspect, text

from conftest import new_profile


def test_migration_adds_missing_columns_and_keeps_data(client, users):
    """An installed database from an older version gains new columns without losing rows."""
    from app.database import engine, migrate

    emp = client.post("/api/employees", json={"employee_no": "M-1", "full_name": "Migrant", "job_title": "Analyst"}, headers=users["hr"]).json()
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE employees DROP COLUMN job_title"))
        conn.execute(text("ALTER TABLE job_profiles DROP COLUMN is_template"))
    assert "job_title" not in {c["name"] for c in inspect(engine).get_columns("employees")}
    added = migrate()
    assert {"employees.job_title", "job_profiles.is_template"} <= set(added)
    assert migrate() == []  # idempotent
    row = client.get(f"/api/employees/{emp['id']}", headers=users["manager"]).json()
    assert row["full_name"] == "Migrant" and row["job_title"] == ""  # row survived, new column has its default
    p = new_profile(client, users["hr"], "After Migration")
    assert p["is_template"] is False
    assert client.get("/api/profiles", headers=users["hr"]).status_code == 200


def _rsa_pair():
    from cryptography.hazmat.primitives.asymmetric import rsa

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private, private.public_key()


def test_oidc_bearer_tokens(client, users, monkeypatch):
    """Entra-ID-style access tokens are validated and mapped to roles (verified with a locally generated key)."""
    import jwt

    from app import config
    from app.services import oidc

    private, public = _rsa_pair()
    monkeypatch.setattr(config.settings, "oidc_issuer", "https://login.example.com/tenant/v2.0")
    monkeypatch.setattr(config.settings, "oidc_audience", "api://jpms")
    monkeypatch.setattr(config.settings, "oidc_role_map", '{"JPMS-Admin": "admin", "JPMS-HR": "hr"}')

    class FakeClient:
        def get_signing_key_from_jwt(self, token):
            return type("K", (), {"key": public})()

    monkeypatch.setattr(oidc, "_client", lambda: FakeClient())

    def token(**over):
        claims = {"iss": config.settings.oidc_issuer, "aud": "api://jpms", "exp": int(time.time()) + 600, "preferred_username": "sso.user@example.com",
                  "name": "Sso User", "roles": ["JPMS-HR"], **over}
        return jwt.encode(claims, private, algorithm="RS256")

    ok = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token()}"})
    assert ok.status_code == 200 and ok.json()["role"] == "hr" and ok.json()["username"] == "sso.user@example.com"
    assert client.get("/api/profiles", headers={"Authorization": f"Bearer {token()}"}).status_code == 200
    # the identity provider is the source of truth: when it no longer asserts a mapped role the user is demoted
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token(roles=['Unmapped'])}"}).json()["role"] == "employee"
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token(preferred_username='fresh@example.com', roles=['Unmapped'])}"}).json()["role"] == "employee"
    # ...including when the token carries no roles at all (all groups removed) while a role map is configured
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token()}"}).json()["role"] == "hr"
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token(roles=[])}"}).json()["role"] == "employee"
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token(preferred_username='boss2@example.com', roles=['JPMS-Admin'])}"}).json()["role"] == "admin"
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token(aud='api://someone-else')}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token(exp=int(time.time()) - 5)}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token(iss='https://evil.example.com')}"}).status_code == 401
    other_private, _ = _rsa_pair()
    forged = jwt.encode({"iss": config.settings.oidc_issuer, "aud": "api://jpms", "exp": int(time.time()) + 600, "preferred_username": "x"}, other_private, algorithm="RS256")
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    # SSO-provisioned accounts have no local password and cannot log in locally
    assert client.post("/api/auth/login", json={"username": "sso.user@example.com", "password": "anything-long"}).status_code == 401


def test_sso_users_can_sign_workflow_actions_by_identity(client, users, monkeypatch):
    import jwt

    from app import config
    from app.services import oidc

    private, public = _rsa_pair()
    monkeypatch.setattr(config.settings, "oidc_issuer", "https://login.example.com/tenant/v2.0")
    monkeypatch.setattr(config.settings, "oidc_audience", "")
    monkeypatch.setattr(config.settings, "oidc_role_map", '{"Boss": "admin"}')
    monkeypatch.setattr(oidc, "_client", lambda: type("C", (), {"get_signing_key_from_jwt": lambda self, t: type("K", (), {"key": public})()})())
    tok = jwt.encode({"iss": config.settings.oidc_issuer, "exp": int(time.time()) + 600, "preferred_username": "sso.admin@example.com", "roles": ["Boss"]}, private, algorithm="RS256")
    h = {"Authorization": f"Bearer {tok}"}
    p = new_profile(client, users["hr"], "Signed By SSO Admin")
    client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "force_publish", "comment": "SSO publish"}, headers=h)
    assert client.get(f"/api/profiles/{p['id']}", headers=users["hr"]).json()["status"] == "Published"  # identity is the signature (no local password)


def test_scheduler_is_disabled_in_tests_and_scan_is_callable():
    from app.config import settings
    from app.services import reviews

    assert settings.scan_interval_hours == 0
    reviews.start_scheduler()
    assert reviews._started is False
