"""Active Directory sign-in, tested against ldap3's in-memory directory (no real domain controller was available)."""
import json

import pytest
from conftest import PASSWORD, new_profile

ldap3 = pytest.importorskip("ldap3")
BASE = "DC=corp,DC=local"
URL = "ldaps://dc1.corp.local"


def _person(sam, name, groups=(), password="Dom@in-Pass1", employee_id=None, mail=None):
    return f"CN={name},OU=Staff,{BASE}", {
        "objectClass": ["top", "person", "organizationalPerson", "user"], "objectCategory": "person",
        "sAMAccountName": sam, "userPrincipalName": f"{sam}@corp.local", "displayName": name, "cn": name,
        "mail": mail or f"{sam}@corp.local", "memberOf": list(groups), "userPassword": password,
        **({"employeeID": employee_id} if employee_id else {}),
    }


@pytest.fixture()
def directory(monkeypatch):
    """An in-memory domain with a service account, three users and group-mapped roles."""
    from app.config import settings
    from app.services import ldapauth

    server = ldap3.Server("dc1.corp.local", get_info=ldap3.OFFLINE_AD_2012_R2)
    boot = ldap3.Connection(server, user=f"CN=svc,OU=Service,{BASE}", password="svc-pass", client_strategy=ldap3.MOCK_SYNC)
    boot.strategy.add_entry(f"CN=svc,OU=Service,{BASE}", {"objectClass": ["top", "person", "user"], "userPassword": "svc-pass", "sAMAccountName": "svc"})
    entries = {
        "oa.user": _person("oa.user", "Olivia Analyst", [f"CN=JPMS-OA,OU=Groups,{BASE}"], employee_id="E-77"),
        "hr.user": _person("hr.user", "Hamid Resources", [f"CN=JPMS-HR,OU=Groups,{BASE}", f"CN=Other,OU=Groups,{BASE}"]),
        "plain.user": _person("plain.user", "Pooya Plain", [f"CN=Everyone,OU=Groups,{BASE}"]),
    }
    for dn, attrs in entries.values():
        boot.strategy.add_entry(dn, attrs)
    boot.bind()
    monkeypatch.setattr(ldapauth, "CLIENT_STRATEGY", ldap3.MOCK_SYNC)
    monkeypatch.setitem(ldapauth._SERVERS, URL, server)
    for key, value in {"ldap_url": URL, "ldap_domain": "corp.local", "ldap_base_dn": BASE, "ldap_bind_dn": f"CN=svc,OU=Service,{BASE}",
                       "ldap_bind_password": "svc-pass", "ldap_default_role": "employee",
                       "ldap_allow_unmapped": True, "ldap_group_map": json.dumps({"JPMS-OA": "oa", f"CN=JPMS-HR,OU=Groups,{BASE}": "hr"})}.items():
        monkeypatch.setattr(settings, key, value)
    return boot


def login(client, user, password):
    return client.post("/api/auth/login", json={"username": user, "password": password})


def test_directory_users_sign_in_with_roles_from_groups(client, users, directory):
    assert client.get("/api/auth/status").json()["ldap_enabled"] is True
    r = login(client, "oa.user", "Dom@in-Pass1")
    assert r.status_code == 200, r.text
    assert r.json()["user"]["role"] == "oa" and r.json()["user"]["auth_source"] == "ldap" and r.json()["user"]["full_name"] == "Olivia Analyst"
    assert login(client, "HR.User", "Dom@in-Pass1").json()["user"]["role"] == "hr"        # user names are case-insensitive; DN-based mapping
    assert login(client, "plain.user", "Dom@in-Pass1").json()["user"]["role"] == "employee"  # no mapped group -> default role
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).json()
    assert me["role"] == "oa"
    listed = {u["username"]: u for u in client.get("/api/users", headers=users["admin"]).json()}
    assert listed["oa.user"]["auth_source"] == "ldap"


def test_wrong_empty_and_unknown_credentials_are_refused(client, users, directory):
    assert login(client, "oa.user", "wrong").status_code == 401
    assert login(client, "oa.user", "").status_code == 422 or login(client, "oa.user", "").status_code == 401   # empty password = anonymous bind trap
    assert login(client, "nobody", "Dom@in-Pass1").status_code == 401
    injection = login(client, "*)(objectClass=*", "x")
    assert injection.status_code == 401                                                   # filter characters are escaped
    assert login(client, "oa.user*", "Dom@in-Pass1").status_code == 401                   # no wildcard matching


def test_roles_follow_the_directory_and_default_role_none_refuses(client, users, directory, monkeypatch):
    from app.config import settings

    assert login(client, "plain.user", "Dom@in-Pass1").json()["user"]["role"] == "employee"
    dn = f"CN=Pooya Plain,OU=Staff,{BASE}"
    directory.modify(dn, {"memberOf": [(ldap3.MODIFY_REPLACE, [f"CN=JPMS-HR,OU=Groups,{BASE}"])]})
    assert login(client, "plain.user", "Dom@in-Pass1").json()["user"]["role"] == "hr"      # promoted by group membership
    directory.modify(dn, {"memberOf": [(ldap3.MODIFY_REPLACE, [f"CN=Everyone,OU=Groups,{BASE}"])]})
    assert login(client, "plain.user", "Dom@in-Pass1").json()["user"]["role"] == "employee"  # and demoted again
    monkeypatch.setattr(settings, "ldap_default_role", "none")
    assert login(client, "plain.user", "Dom@in-Pass1").status_code == 401                  # not in any mapped group -> no access
    assert login(client, "oa.user", "Dom@in-Pass1").status_code == 200


def test_local_break_glass_admin_still_works_and_cannot_be_hijacked(client, users, directory):
    assert login(client, "boss", PASSWORD).status_code == 200                              # local account, local password
    assert login(client, "boss", "Dom@in-Pass1").status_code == 401
    # a directory account with the same name as a local account must not take it over
    name, attrs = _person("hr1", "Impostor", [f"CN=JPMS-OA,OU=Groups,{BASE}"])
    directory.strategy.add_entry(name, attrs)
    assert login(client, "hr1@corp.local", "Dom@in-Pass1").status_code == 401
    assert login(client, "hr1", PASSWORD).status_code == 200


def test_directory_user_is_linked_to_the_employee_record_and_can_sign(client, users, directory):
    hr = users["hr"]
    client.post("/api/employees", json={"employee_no": "E-77", "full_name": "Olivia Analyst", "job_title": "OA Specialist"}, headers=hr)
    token = login(client, "oa.user", "Dom@in-Pass1").json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/auth/me", headers=h).json()["employee"]["full_name"] == "Olivia Analyst"   # linked by employeeID
    p = new_profile(client, hr, "Directory Signed Role")
    wf = lambda **kw: client.post(f"/api/profiles/{p['id']}/workflow", json=kw, headers=h)
    wf(action="submit")
    for _ in range(8):
        if client.get(f"/api/profiles/{p['id']}", headers=hr).json()["status"] == "Executive Approval":
            break
        assert wf(action="approve").status_code == 200
    assert wf(action="approve", password="wrong").status_code == 403                      # the signature is re-checked against the directory
    done = wf(action="approve", password="Dom@in-Pass1", comment="OA approved")
    assert done.status_code == 200 and done.json()["status"] == "Published"
    sig = [e for e in client.get(f"/api/profiles/{p['id']}/workflow", headers=hr).json() if e["signature"]]
    assert sig and sig[0]["actor"] == "oa.user" and sig[0]["actor_role"] == "oa"
    assert client.post("/api/auth/change-password", json={"current_password": "x", "new_password": "Another-Passw0rd!"}, headers=h).status_code == 400  # no local password


def test_unreachable_directory_is_reported_not_treated_as_wrong_password(client, users, monkeypatch):
    from app.config import settings
    from app.services import ldapauth

    monkeypatch.setattr(ldapauth, "CLIENT_STRATEGY", None)
    for key, value in {"ldap_url": "ldap://127.0.0.1:1", "ldap_base_dn": BASE, "ldap_bind_dn": "", "ldap_timeout": 2}.items():
        monkeypatch.setattr(settings, key, value)
    r = login(client, "somebody", "Dom@in-Pass1")
    assert r.status_code == 503 and "not reachable" in r.json()["detail"]
    assert login(client, "boss", PASSWORD).status_code == 200                              # local administrator still gets in during an outage


def test_admin_can_test_the_directory_connection(client, users, directory):
    admin = users["admin"]
    assert client.post("/api/admin/ldap/test", json={}, headers=users["hr"]).status_code == 403
    ok = client.post("/api/admin/ldap/test", json={"username": "hr.user"}, headers=admin).json()
    assert ok["ok"] and ok["user"]["role"] == "hr" and ok["user"]["name"] == "Hamid Resources"
    missing = client.post("/api/admin/ldap/test", json={"username": "ghost"}, headers=admin).json()
    assert missing["ok"] and "No unique user" in missing["message"]
    info = client.get("/api/admin/system", headers=admin).json()
    assert info["ldap_enabled"] and info["ldap_group_mappings"] == 2


def test_unmapped_directory_users_are_refused_by_default_and_mapping_uses_the_stable_id(client, users, directory, monkeypatch):
    from app.config import settings

    admin = users["admin"]
    monkeypatch.setattr(settings, "ldap_allow_unmapped", False)             # the secure default: only mapped users may sign in
    dn, attrs = _person("new.user", "Nina Newcomer", [f"CN=JPMS-HR,OU=Groups,{BASE}"])
    directory.strategy.add_entry(dn, attrs)
    assert login(client, "new.user", "Dom@in-Pass1").status_code == 401     # authenticated by the domain, but nobody mapped this account
    # an administrator maps the directory identity beforehand (no local password), using the stable organisation id
    monkeypatch.setattr(settings, "ldap_id_attr", "employeeID")
    dn, attrs = _person("renamed.old", "Rita Renamed", [f"CN=JPMS-HR,OU=Groups,{BASE}"], employee_id="E-900")
    directory.strategy.add_entry(dn, attrs)
    made = client.post("/api/users", json={"username": "rita.legacy", "full_name": "Rita", "role": "employee", "auth_source": "ldap", "external_id": "E-900"}, headers=admin)
    assert made.status_code == 201 and made.json()["auth_source"] == "ldap"
    assert client.post("/api/users", json={"username": "rita.twin", "role": "employee", "auth_source": "ldap", "external_id": "E-900"}, headers=admin).status_code == 409
    r = login(client, "renamed.old", "Dom@in-Pass1")                         # the directory user name differs from the mapped one ...
    assert r.status_code == 200, r.text
    assert r.json()["user"]["username"] == "renamed.old" and r.json()["user"]["role"] == "hr"      # ... same account (renamed), role from groups
    assert [u["username"] for u in client.get("/api/users", headers=admin).json() if u["external_id"] == "E-900"] == ["renamed.old"]   # never a second account
    assert login(client, "renamed.old", "Dom@in-Pass1").status_code == 200
    # a user mapped only by user name (no stable id yet) is accepted and gets the id recorded
    client.post("/api/users", json={"username": "plain.user2", "role": "employee", "auth_source": "ldap"}, headers=admin)
    dn, attrs = _person("plain.user2", "Pia Plain", [], employee_id="E-901")
    directory.strategy.add_entry(dn, attrs)
    assert login(client, "plain.user2", "Dom@in-Pass1").status_code == 200
    assert [u["external_id"] for u in client.get("/api/users", headers=admin).json() if u["username"] == "plain.user2"] == ["E-901"]


def test_captcha_is_required_and_validated_on_the_server(client, users, monkeypatch):
    import base64

    from app.config import settings

    assert client.get("/api/auth/status").json()["captcha_enabled"] is False        # the test suite runs without it
    monkeypatch.setattr(settings, "captcha_enabled", True)
    assert client.get("/api/auth/status").json()["captcha_enabled"] is True
    body = lambda ch, answer: {"username": "boss", "password": PASSWORD, "captcha_id": ch["id"] if ch else "", "captcha_answer": answer}
    ch = client.get("/api/auth/captcha").json()
    assert ch["image"].startswith("data:image/png;base64,") and base64.b64decode(ch["image"].split(",")[1])[:4] == b"\x89PNG"
    assert client.post("/api/auth/login", json=body(None, "")).status_code == 400                          # no challenge at all
    bad = client.post("/api/auth/login", json=body(ch, "WRONG"))
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "captcha_invalid"
    forged = dict(ch, id=ch["id"].rsplit(".", 1)[0] + ".deadbeef" * 4)
    assert client.post("/api/auth/login", json=body(forged, "AAAAA")).status_code == 400
    # the wrong, correct-looking guess used up the challenge: a challenge allows ONE attempt
    assert client.post("/api/auth/login", json=body(ch, "WRONG2")).status_code == 400


def test_captcha_accepts_the_right_answer_exactly_once(client, users, monkeypatch):
    from app.config import settings
    from app.services import captcha as cap

    monkeypatch.setattr(settings, "captcha_enabled", True)
    monkeypatch.setattr(cap.secrets, "choice", lambda alphabet: "A")           # the answer is "AAAAA" in this test
    attempt = lambda ch, ans: client.post("/api/auth/login", json={"username": "boss", "password": PASSWORD, "captcha_id": ch["id"], "captcha_answer": ans})
    ch = client.get("/api/auth/captcha").json()
    assert attempt(ch, "aaaaa").status_code == 200                               # case-insensitive
    assert attempt(ch, "AAAAA").status_code == 400                               # a solved challenge cannot be replayed
    monkeypatch.setattr(settings, "captcha_ttl_seconds", -5)
    expired = client.get("/api/auth/captcha").json()
    assert attempt(expired, "AAAAA").status_code == 400                          # expired
