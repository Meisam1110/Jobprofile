"""Record-level access: who may see which profile, drafts vs the current published version, assignments, scopes."""
from datetime import timedelta

import pytest
from conftest import PASSWORD, _login, new_profile, publish

from app import models


def mk_user(client, admin, username, role, employee_id=None):
    r = client.post("/api/users", json={"username": username, "full_name": username, "role": role, "password": PASSWORD, "employee_id": employee_id}, headers=admin)
    assert r.status_code == 201, r.text
    return _login(client, username)


@pytest.fixture(scope="module")
def world(client, users):
    """Network > Planning (Eve reports to Mia), Finance (Fay); jobs A (planner) and B (analyst), both published."""
    hr, admin = users["hr"], users["admin"]
    unit = lambda name, typ, parent=None: client.post("/api/org/units", json={"name": name, "unit_type": typ, "parent_id": parent}, headers=hr).json()
    network = unit("Scope Network", "division")
    planning = unit("Scope Planning", "department", network["id"])
    finance = unit("Scope Finance", "division")
    emp = lambda no, name, unit_id, manager=None: client.post("/api/employees", json={"employee_no": no, "full_name": name, "org_unit_id": unit_id, "manager_id": manager}, headers=hr).json()
    mia = emp("S-MIA", "Mia Manager", planning["id"])
    eve = emp("S-EVE", "Eve Employee", planning["id"], mia["id"])
    fay = emp("S-FAY", "Fay Finance", finance["id"])
    A = new_profile(client, hr, "Scope Network Planner", division="Scope Network", department="Scope Planning")
    B = new_profile(client, hr, "Scope Finance Analyst", division="Scope Finance")
    C = new_profile(client, hr, "Scope Never Published")
    for p in (A, B):
        publish(client, admin, p["id"])
    pos = lambda code, profile, unit_id: client.post("/api/positions", json={"position_code": code, "title": code, "profile_id": profile["id"], "org_unit_id": unit_id}, headers=hr).json()
    pA, pB, pC = pos("S-PA", A, planning["id"]), pos("S-PB", B, finance["id"]), pos("S-PC", C, planning["id"])
    asg = lambda e, p: client.post("/api/assignments", json={"employee_id": e["id"], "position_id": p["id"]}, headers=hr)
    assert asg(eve, pA).status_code == 201 and asg(fay, pB).status_code == 201
    mia_pos = pos("S-PM", C, planning["id"])
    assert asg(mia, mia_pos).status_code == 201
    heads = {"eve": mk_user(client, admin, "scope_eve", "employee", eve["id"]), "mia": mk_user(client, admin, "scope_mia", "manager", mia["id"]),
             "fay": mk_user(client, admin, "scope_fay", "employee", fay["id"]), "hrbp": mk_user(client, admin, "scope_hrbp", "hrbp")}
    hrbp_id = next(u["id"] for u in client.get("/api/users", headers=hr).json() if u["username"] == "scope_hrbp")
    assert client.put(f"/api/users/{hrbp_id}/scope", json={"unit_ids": [network["id"]]}, headers=admin).status_code == 200
    return {"A": A, "B": B, "C": C, "pA": pA, "pB": pB, "eve_emp": eve, "mia_emp": mia, "fay_emp": fay, "network": network, "finance": finance, "planning": planning, **heads}


def test_employee_sees_only_the_published_profile_of_their_valid_assignment(client, users, world):
    eve, A, B, C = world["eve"], world["A"], world["B"], world["C"]
    mine = client.get("/api/me/profile", headers=eve).json()
    assert mine["linked"] and len(mine["items"]) == 1
    item = mine["items"][0]
    assert item["position"]["code"] == "S-PA" and item["profile"]["content"]["job_title"] == "Scope Network Planner" and item["profile"]["status"] == "Published"
    assert client.get(f"/api/profiles/{A['id']}/published", headers=eve).status_code == 200
    # everything else is invisible - UI list, search, autocomplete, details, exports, AI, dashboard, compare
    listed = client.get("/api/profiles", params={"page_size": 100}, headers=eve).json()
    assert [p["job_title"] for p in listed["items"]] == ["Scope Network Planner"] and listed["total"] == 1
    assert client.get("/api/search", params={"q": "Scope"}, headers=eve).json()["results"][0]["job_title"] == "Scope Network Planner"
    assert [r["job_title"] for r in client.get("/api/search", params={"q": "Scope"}, headers=eve).json()["results"]] == ["Scope Network Planner"]
    assert [r["job_title"] for r in client.get("/api/search/autocomplete", params={"q": "Scope"}, headers=eve).json()] == ["Scope Network Planner"]
    assert client.get(f"/api/profiles/{B['id']}/published", headers=eve).status_code == 404     # another job: same answer as "does not exist"
    assert client.get(f"/api/profiles/{C['id']}/published", headers=eve).status_code == 404     # never published
    assert client.get(f"/api/profiles/{A['id']}", headers=eve).status_code == 403                # the working copy is not for employees
    for path in (f"/api/profiles/{A['id']}/versions", f"/api/profiles/{A['id']}/workflow", f"/api/profiles/{A['id']}/translations"):
        assert client.get(path, headers=eve).status_code == 403, path
    assert client.get(f"/api/profiles/{B['id']}/export", params={"fmt": "json"}, headers=eve).status_code == 404
    assert client.get(f"/api/profiles/{A['id']}/export", params={"fmt": "json"}, headers=eve).status_code == 200
    assert client.get("/api/export/json", headers=eve).json() and {p["job_title"] for p in client.get("/api/export/json", headers=eve).json()} == {"Scope Network Planner"}
    assert client.get("/api/analytics/dashboard", headers=eve).status_code == 403
    assert client.get("/api/compare", params={"a": A["id"], "b": B["id"]}, headers=eve).status_code == 403
    assert client.post("/api/ai", json={"task": "executive_summary", "profile_id": B["id"]}, headers=eve).status_code == 403
    assert client.get("/api/employees", headers=eve).status_code == 403 and client.get("/api/assignments", headers=eve).status_code == 403
    assert client.get(f"/api/profiles/{B['id']}/change-requests", headers=eve).status_code == 403
    assert client.post(f"/api/profiles/{B['id']}/change-requests", json={"section": "x", "proposed_text": "y"}, headers=eve).status_code == 404


def test_unapproved_edits_never_reach_employees_and_effective_dates_are_respected(client, users, world):
    hr, oa, eve, A = users["hr"], users["oa"], world["eve"], world["A"]
    # HR starts a new version: the working copy changes, the published one must not
    assert client.put(f"/api/profiles/{A['id']}", json={"job_title": "Scope Planner RENAMED", "mission": "Secret new mission", "base_version": client.get(f"/api/profiles/{A['id']}", headers=hr).json()["version"]}, headers=hr).status_code == 200
    assert client.get(f"/api/profiles/{A['id']}", headers=hr).json()["status"] == "Draft"
    seen = client.get("/api/me/profile", headers=eve).json()["items"][0]["profile"]
    assert seen["content"]["job_title"] == "Scope Network Planner" and "Secret" not in str(seen)
    assert [p["job_title"] for p in client.get("/api/profiles", headers=eve).json()["items"]] == ["Scope Network Planner"]
    assert [r["job_title"] for r in client.get("/api/search", params={"q": "RENAMED"}, headers=eve).json()["results"]] == []
    assert [r["job_title"] for r in client.get("/api/search", params={"q": "Planner"}, headers=eve).json()["results"]] == ["Scope Network Planner"]
    assert client.get(f"/api/profiles/{A['id']}/export", params={"fmt": "json"}, headers=eve).status_code == 409   # would expose the draft
    # publish the new version with a FUTURE effective date: the current one stays valid until then
    wf = lambda **kw: client.post(f"/api/profiles/{A['id']}/workflow", json=kw, headers=oa)
    wf(action="submit")
    for _ in range(8):
        if client.get(f"/api/profiles/{A['id']}", headers=hr).json()["status"] == "Executive Approval":
            break
        assert wf(action="approve").status_code == 200
    future = (models.utcnow() + timedelta(days=30)).isoformat()
    assert wf(action="approve", password=PASSWORD, effective_date=future).json()["status"] == "Published"
    view = client.get(f"/api/profiles/{A['id']}/published", headers=eve).json()
    assert view["content"]["job_title"] == "Scope Network Planner" and len(view["pending_versions"]) == 1 and view["pending_versions"][0]["version_no"] > view["version_no"]
    assert client.get("/api/profiles", headers=eve).json()["items"][0]["job_title"] == "Scope Network Planner"
    # when the date arrives the new version becomes the current one
    from app.database import SessionLocal

    with SessionLocal() as db:
        row = db.query(models.ProfileVersion).filter_by(profile_id=A["id"], is_published=True).order_by(models.ProfileVersion.version_no.desc()).first()
        row.effective_date = models.utcnow()
        db.commit()
    now_seen = client.get("/api/me/profile", headers=eve).json()["items"][0]["profile"]
    assert now_seen["content"]["job_title"] == "Scope Planner RENAMED" and now_seen["version_no"] == view["pending_versions"][0]["version_no"] and now_seen["pending_versions"] == []


def test_assignments_decide_who_sees_what(client, users, world):
    hr, eve, A, eve_emp, pA = users["hr"], world["eve"], world["A"], world["eve_emp"], world["pA"]
    assignments = client.get("/api/assignments", params={"employee_id": eve_emp["id"]}, headers=hr).json()
    assert len(assignments) == 1 and assignments[0]["is_current"] and assignments[0]["is_primary"]
    # a second primary in the same period is refused; a position can be held in another period
    other = client.post("/api/positions", json={"position_code": "S-PX", "title": "X"}, headers=hr).json()
    assert client.post("/api/assignments", json={"employee_id": eve_emp["id"], "position_id": other["id"]}, headers=hr).status_code == 409
    assert client.post("/api/assignments", json={"employee_id": eve_emp["id"], "position_id": other["id"], "is_primary": False}, headers=hr).status_code == 201
    assert client.post("/api/assignments", json={"employee_id": eve_emp["id"], "position_id": pA["id"]}, headers=hr).status_code == 409   # already holds it
    assert client.post("/api/assignments", json={"employee_id": eve_emp["id"], "position_id": other["id"], "start_date": "2030-05-01", "end_date": "2030-01-01"}, headers=hr).status_code == 422
    # the position knows its holder; ending the assignment removes access and frees the position
    cur = client.get("/api/assignments", params={"employee_id": eve_emp["id"], "position_id": pA["id"]}, headers=hr).json()[0]
    assert client.get("/api/positions", params={"q": "S-PA"}, headers=hr).json()["items"][0]["incumbent"] == "Eve Employee"
    assert client.put(f"/api/assignments/{cur['id']}", json={"end_date": "2020-01-01", "start_date": "2019-01-01"}, headers=hr).status_code == 200
    assert client.get("/api/profiles", headers=eve).json()["items"] == []
    assert client.get(f"/api/profiles/{A['id']}/published", headers=eve).status_code == 404
    mine = client.get("/api/me/profile", headers=eve).json()["items"]
    assert [i["position"]["code"] for i in mine] == ["S-PX"] and mine[0]["profile"] is None and mine[0]["note"] == "no_profile"
    assert client.get("/api/positions", params={"q": "S-PA"}, headers=hr).json()["items"][0]["is_vacant"] is True
    # restore access with a new assignment
    assert client.post("/api/assignments", json={"employee_id": eve_emp["id"], "position_id": pA["id"], "is_primary": False}, headers=hr).status_code == 201
    assert [p["job_title"] for p in client.get("/api/profiles", headers=eve).json()["items"]] == ["Scope Planner RENAMED"]


def test_manager_scope_is_the_reporting_tree(client, users, world):
    mia, fay = world["mia"], world["fay"]
    A, B = world["A"], world["B"]
    assert client.get(f"/api/profiles/{A['id']}/published", headers=mia).status_code == 200           # Eve reports to Mia
    assert client.get(f"/api/profiles/{B['id']}/published", headers=mia).status_code == 404           # Fay does not
    assert [e["full_name"] for e in client.get("/api/employees", headers=mia).json()["items"]] == ["Eve Employee", "Mia Manager"]
    assert client.get(f"/api/employees/{world['fay_emp']['id']}", headers=mia).status_code == 404
    assert client.get("/api/analytics/dashboard", headers=mia).status_code == 403
    assert client.get(f"/api/profiles/{A['id']}", headers=mia).status_code == 403                    # not the author, not an approver: no draft access


def test_hr_business_partner_sees_only_their_units(client, users, world):
    hrbp, A, B = world["hrbp"], world["A"], world["B"]
    titles = [p["job_title"] for p in client.get("/api/profiles", params={"page_size": 100}, headers=hrbp).json()["items"]]
    assert "Scope Network Planner" in titles or "Scope Planner RENAMED" in titles
    assert not any("Finance" in t for t in titles)
    assert client.get(f"/api/profiles/{B['id']}/published", headers=hrbp).status_code == 404
    emps = {e["full_name"] for e in client.get("/api/employees", params={"page_size": 100}, headers=hrbp).json()["items"]}
    assert {"Eve Employee", "Mia Manager"} <= emps and "Fay Finance" not in emps
    assert client.get("/api/analytics/dashboard", headers=hrbp).status_code == 200
    assert client.post("/api/profiles", json={"job_title": "HRBP cannot author"}, headers=hrbp).status_code == 403


def test_approvers_can_open_the_profile_waiting_for_them(client, users, world):
    hr, mgr = users["hr"], users["manager"]
    p = new_profile(client, hr, "Scope Under Review")
    assert client.get(f"/api/profiles/{p['id']}", headers=mgr).status_code == 403          # drafts: no
    client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "submit"}, headers=hr)
    assert client.get(f"/api/profiles/{p['id']}", headers=mgr).status_code == 200          # the manager stage is theirs to review
    assert p["id"] in [t["id"] for t in client.get("/api/tasks", headers=mgr).json()["awaiting_my_action"]]
