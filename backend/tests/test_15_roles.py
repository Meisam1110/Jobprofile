"""Custom roles, permissions vs scopes, temporary / combined assignments, auditor, effective access."""
from datetime import timedelta

import pytest
from conftest import PASSWORD, _login, new_profile, publish

from app import models


def mkuser(client, admin, name, role="employee"):
    r = client.post("/api/users", json={"username": name, "full_name": name, "role": role, "password": PASSWORD}, headers=admin)
    assert r.status_code in (201, 409), r.text
    uid = next(u["id"] for u in client.get("/api/users", headers=admin).json() if u["username"] == name)
    return _login(client, name), uid


def mkrole(client, admin, key, perms):
    r = client.post("/api/roles", json={"key": key, "name_fa": key, "name_en": key, "permissions": perms}, headers=admin)
    assert r.status_code in (201, 409), r.text


@pytest.fixture(scope="module")
def org(client, users):
    hr, admin = users["hr"], users["admin"]
    unit = lambda n, t, parent=None: client.post("/api/org/units", json={"name": n, "unit_type": t, "parent_id": parent}, headers=hr).json()
    n, nd, f = unit("RB Network", "division"), None, unit("RB Finance", "division")
    nd = unit("RB Planning", "department", n["id"])
    A = new_profile(client, hr, "RB Network Job", division="RB Network", department="RB Planning")
    B = new_profile(client, hr, "RB Finance Job", division="RB Finance")
    publish(client, admin, A["id"]), publish(client, admin, B["id"])
    D = new_profile(client, hr, "RB Network Draft Job", division="RB Network")                    # never published
    return {"net": n, "fin": f, "A": A, "B": B, "D": D}


def test_catalog_and_role_management_rules(client, users):
    admin, hr = users["admin"], users["hr"]
    cat = client.get("/api/permissions", headers=hr).json()
    assert {"view", "view_draft", "approve", "publish", "manage_library"} <= set(cat["permissions"]) and "unit_tree" in cat["scopes"]
    assert client.post("/api/roles", json={"key": "hr", "permissions": ["view"]}, headers=admin).status_code == 422       # built-in names are reserved
    assert client.post("/api/roles", json={"key": "bad_perm", "permissions": ["fly"]}, headers=admin).status_code == 422
    assert client.post("/api/roles", json={"key": "no_perm", "permissions": []}, headers=admin).status_code == 422
    assert client.post("/api/roles", json={"key": "viewer_x", "permissions": ["view"]}, headers=hr).status_code == 403
    mkrole(client, admin, "viewer_x", ["view"])
    assert client.post("/api/roles", json={"key": "viewer_x", "permissions": ["view"]}, headers=admin).status_code == 409


def test_view_and_view_draft_are_separate_permissions_limited_to_their_scope(client, users, org):
    admin, hr = users["admin"], users["hr"]
    mkrole(client, admin, "unit_reader", ["view"])
    mkrole(client, admin, "unit_auditor_drafts", ["view", "view_draft"])
    tok, uid = mkuser(client, admin, "rb_reader")
    assert client.get("/api/profiles", headers=tok).json()["items"] == []                                                # nothing without a role
    assert client.post(f"/api/users/{uid}/roles", json={"role_key": "unit_reader", "scope_type": "unit_tree", "scope_value": 99999}, headers=admin).status_code == 422
    assert client.post(f"/api/users/{uid}/roles", json={"role_key": "unit_reader", "scope_type": "unit_tree", "scope_value": org["net"]["id"]}, headers=admin).status_code == 201
    titles = [p["job_title"] for p in client.get("/api/profiles", params={"page_size": 100}, headers=tok).json()["items"]]
    assert titles == ["RB Network Job"]                                                                                  # published, inside the unit tree only
    assert client.get(f"/api/profiles/{org['A']['id']}/published", headers=tok).status_code == 200
    assert client.get(f"/api/profiles/{org['B']['id']}/published", headers=tok).status_code == 404
    assert client.get(f"/api/profiles/{org['D']['id']}/published", headers=tok).status_code == 404                       # never published
    assert client.get(f"/api/profiles/{org['D']['id']}", headers=tok).status_code == 403                                 # 'view' does not include drafts
    tok2, uid2 = mkuser(client, admin, "rb_drafts")
    client.post(f"/api/users/{uid2}/roles", json={"role_key": "unit_auditor_drafts", "scope_type": "unit_tree", "scope_value": org["net"]["id"]}, headers=admin)
    assert client.get(f"/api/profiles/{org['D']['id']}", headers=tok2).status_code == 200                                # drafts inside the scope
    assert client.get(f"/api/profiles/{org['B']['id']}/published", headers=tok2).status_code == 404                      # still nothing outside it
    assert client.get(f"/api/profiles/{org['A']['id']}", headers=tok2).json()["job_title"] == "RB Network Job"
    assert client.put(f"/api/profiles/{org['D']['id']}", json={"mission": "x"}, headers=tok2).status_code == 403          # viewing is not editing


def test_temporary_and_combined_assignments(client, users, org):
    admin = users["admin"]
    mkrole(client, admin, "family_reader", ["view"])
    tok, uid = mkuser(client, admin, "rb_combo")
    now = models.utcnow()
    past, future = (now - timedelta(days=2)).strftime("%Y-%m-%d"), (now + timedelta(days=30)).strftime("%Y-%m-%d")
    expired = client.post(f"/api/users/{uid}/roles", json={"role_key": "unit_reader", "scope_type": "unit_tree", "scope_value": org["net"]["id"], "valid_to": past}, headers=admin).json()
    assert client.get("/api/profiles", headers=tok).json()["items"] == []                                                # the temporary role has ended
    assert client.post(f"/api/users/{uid}/roles", json={"role_key": "unit_reader", "scope_type": "org", "valid_from": future}, headers=admin).status_code == 201
    assert client.get("/api/profiles", headers=tok).json()["items"] == []                                                # not started yet
    assert client.post(f"/api/users/{uid}/roles", json={"role_key": "unit_reader", "scope_type": "org", "valid_from": future, "valid_to": past}, headers=admin).status_code == 422
    ok = client.post(f"/api/users/{uid}/roles", json={"role_key": "unit_reader", "scope_type": "unit", "scope_value": org["fin"]["id"], "valid_to": future}, headers=admin)
    assert ok.status_code == 201
    assert [p["job_title"] for p in client.get("/api/profiles", headers=tok).json()["items"]] == ["RB Finance Job"]       # active temporary assignment
    client.post(f"/api/users/{uid}/roles", json={"role_key": "unit_reader", "scope_type": "unit_tree", "scope_value": org["net"]["id"]}, headers=admin)
    assert {p["job_title"] for p in client.get("/api/profiles", headers=tok).json()["items"]} == {"RB Finance Job", "RB Network Job"}   # combined roles add up
    eff = client.get(f"/api/users/{uid}/effective-access", headers=admin).json()
    assert len(eff["custom_roles"]) == 4 and sum(1 for r in eff["custom_roles"] if r["active"]) == 2 and any(r["temporary"] for r in eff["custom_roles"])
    assert eff["permissions"]["view"][0]["source"] == "role:employee" and any(p["source"] == "custom" for p in eff["permissions"]["view"]) and eff["can_view_published"] == 2
    assert client.get(f"/api/users/{uid}/effective-access", headers=tok).status_code == 200 and client.get(f"/api/users/{uid + 1}/effective-access", headers=tok).status_code == 403
    assert client.delete(f"/api/users/{uid}/roles/{expired['id']}", headers=admin).status_code == 204
    r = next(r for r in client.get("/api/roles", headers=admin).json() if r["key"] == "unit_reader")
    assert client.delete(f"/api/roles/{r['id']}", headers=admin).status_code == 409                                         # still assigned


def test_library_permission_job_family_scope_and_the_auditor(client, users, org):
    admin, hr = users["admin"], users["hr"]
    mkrole(client, admin, "librarian", ["manage_library"])
    tok, uid = mkuser(client, admin, "rb_librarian")
    body = {"name": "RB competency", "levels": [{"level": "Basic", "definition_fa": "a", "definition_en": "a"}]}
    assert client.post("/api/library/competencies", json=body, headers=tok).status_code == 403
    client.post(f"/api/users/{uid}/roles", json={"role_key": "librarian"}, headers=admin)
    assert client.post("/api/library/competencies", json=body, headers=tok).status_code == 201                              # the permission opens exactly this
    assert client.get("/api/admin/audit", headers=tok).status_code == 403
    # job-family scope
    fam = client.post(f"/api/profiles", json={"job_title": "RB Family Job", "grade_code": "3", "mission": "m", "job_family": "RB Family", "responsibilities": [{"text": "x"}]}, headers=hr).json()
    publish(client, admin, fam["id"])
    fid = client.get(f"/api/profiles/{fam['id']}", headers=hr).json()["job_family"]["id"]
    mkrole(client, admin, "family_viewer", ["view"])
    ftok, fuid = mkuser(client, admin, "rb_family")
    client.post(f"/api/users/{fuid}/roles", json={"role_key": "family_viewer", "scope_type": "job_family", "scope_value": fid}, headers=admin)
    assert [p["job_title"] for p in client.get("/api/profiles", headers=ftok).json()["items"]] == ["RB Family Job"]
    # the auditor: all published profiles, the audit log, no drafts, no writes
    atok, auid = mkuser(client, admin, "rb_auditor", "auditor")
    seen = {p["job_title"] for p in client.get("/api/profiles", params={"page_size": 200}, headers=atok).json()["items"]}
    assert {"RB Network Job", "RB Finance Job", "RB Family Job"} <= seen and "RB Network Draft Job" not in seen
    assert client.get(f"/api/profiles/{org['D']['id']}", headers=atok).status_code == 403
    assert client.get("/api/admin/audit", headers=atok).status_code == 200 and client.get("/api/admin/ai-usage", headers=atok).status_code == 200
    assert client.post("/api/profiles", json={"job_title": "Auditor cannot write"}, headers=atok).status_code == 403
    assert client.get("/api/admin/backup", headers=atok).status_code == 403
    assert client.get("/api/analytics/dashboard", headers=atok).status_code == 403


def test_a_custom_role_can_be_the_approver_of_a_workflow_step(client, users):
    import copy

    from app.services import wfengine

    admin, hr, oa = users["admin"], users["hr"], users["oa"]
    mkrole(client, admin, "panel_member", ["approve"])
    ptok, puid = mkuser(client, admin, "rb_panel")
    client.post(f"/api/users/{puid}/roles", json={"role_key": "panel_member"}, headers=admin)
    other, _ = mkuser(client, admin, "rb_not_panel")
    defn = {"steps": [{"key": "panel", "name": "Panel", "approvers": {"type": "role", "role": "panel_member"}, "rule": "any"},
                      {"key": "final", "name": "Final", "approvers": {"type": "role", "role": "oa"}, "rule": "any", "final": True}], "options": {"resubmit": "all"}}
    assert client.post("/api/workflows/validate", json={"definition": {**defn, "steps": [{**defn["steps"][0], "approvers": {"type": "role", "role": "ghost_role"}}, defn["steps"][1]]}}, headers=hr).json()["valid"] is False
    d = client.post("/api/workflows", json={"name": "CustomRole", "definition": defn}, headers=admin).json()
    assert client.post(f"/api/workflows/{d['id']}/activate", headers=admin).status_code == 200
    assert client.put("/api/workflows-engine", json={"engine": "definitions", "return_in_flight_to_draft": True}, headers=admin).status_code == 200
    try:
        p = new_profile(client, hr, "RB Panel Role")
        client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "submit"}, headers=hr)
        act = lambda who: client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "approve"}, headers=who)
        assert act(other).status_code == 403 and act(users["admin"]).status_code == 403          # nobody else holds the role
        assert act(ptok).status_code == 200
        assert [t["step"] for t in client.get("/api/workflow-tasks", headers=oa).json() if t["profile_id"] == p["id"]] == ["Final"]
    finally:
        client.put("/api/workflows-engine", json={"engine": "linear", "return_in_flight_to_draft": True}, headers=admin)
