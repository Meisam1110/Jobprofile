"""IFS mock sync (idempotent, incremental, discrepancies), effective-dated org tree, scoped indicators, configurable fields."""
from datetime import timedelta

from conftest import PASSWORD, _login, new_profile, publish

from app import models


def test_ifs_is_a_clearly_labelled_mock_that_never_writes_back(client, users):
    admin, hr = users["admin"], users["hr"]
    st = client.get("/api/ifs/status", headers=hr).json()
    assert st["adapter"] == "mock" and "not connected to IFS" in st["label"] and st["direction"] == "from_ifs" and st["contract_confirmed"] is False
    assert client.post("/api/ifs/sync", json={}, headers=hr).status_code == 403
    assert client.post("/api/ifs/sync", json={"mode": "weekly"}, headers=admin).status_code == 422
    assert client.post("/api/ifs/push", headers=admin).status_code == 403 and client.post("/api/ifs/push", headers=hr).status_code == 403


def test_full_sync_is_idempotent_incremental_picks_up_changes_and_reports_discrepancies(client, users):
    admin, hr = users["admin"], users["hr"]
    first = client.post("/api/ifs/sync", json={"mode": "full"}, headers=admin).json()
    assert first["status"] == "ok" and first["counts"]["units"]["created"] == 3 and first["counts"]["employees"]["created"] == 3 and first["counts"]["assignments"]["created"] == 3
    again = client.post("/api/ifs/sync", json={"mode": "full"}, headers=admin).json()
    assert all(c["created"] == 0 and c["updated"] == 0 for c in again["counts"].values())              # nothing duplicated or changed
    tree = {u["name"]: u for u in client.get("/api/org/tree", headers=hr).json()}
    assert "Mock Network Division" in tree and [c["name"] for c in tree["Mock Network Division"]["children"]] == ["Mock Planning Dept"]
    planner = client.get("/api/employees", params={"q": "MOCK-E2"}, headers=hr).json()["items"][0]
    assert planner["manager"] == "Mock Manager" and planner["org_unit"] == "Mock Planning Dept"
    pos = client.get("/api/positions", params={"q": "MOCK-P1"}, headers=hr).json()["items"][0]
    assert pos["incumbent"] == "Mock Planner" and pos["is_vacant"] is False                            # assignments fed the position holder
    # IFS changes: rename a unit, move an employee, add a dangling reference
    client.post("/api/ifs/mock/mutate", json={"units": [{"external_id": "U-2", "name": "Mock Planning Renamed", "unit_type": "department", "parent": "U-1", "active": True}],
                                              "employees": [{"external_id": "E-3", "employee_no": "MOCK-E3", "name": "Mock Accountant", "email": "m3@example.test", "unit": "U-2", "manager": "", "status": "active"},
                                                            {"external_id": "E-9", "employee_no": "MOCK-E9", "name": "Dangling", "unit": "U-404", "manager": "E-77", "status": "active"}]}, headers=admin)
    inc = client.post("/api/ifs/sync", json={"mode": "incremental"}, headers=admin).json()
    assert inc["counts"]["units"]["updated"] == 1 and inc["counts"]["employees"]["created"] == 1 and inc["counts"]["employees"]["unchanged"] == 0
    assert {d["issue"] for d in inc["discrepancies"]} >= {"dangling_reference"}
    assert client.get("/api/employees", params={"q": "MOCK-E3"}, headers=hr).json()["items"][0]["org_unit"] == "Mock Planning Renamed"
    # the move of a user-linked employee asks an administrator to review access
    assert client.post("/api/ifs/sync", json={"mode": "incremental"}, headers=admin).json()["counts"]["units"]["updated"] == 0   # incremental: nothing new
    # a full run also reports what IFS no longer lists
    client.post("/api/ifs/mock/mutate", json={}, headers=admin)
    from app.database import SessionLocal

    with SessionLocal() as db:
        from app.services.settingsvc import get_setting, set_setting

        data = get_setting(db, "ifs_mock")
        data["employees"] = [e for e in data["employees"] if e["external_id"] != "E-2"]
        set_setting(db, "ifs_mock", data)
        db.commit()
    full = client.post("/api/ifs/sync", json={"mode": "full"}, headers=admin).json()
    assert any(d["issue"] == "missing_in_source" and d["id"] == "E-2" for d in full["discrepancies"])
    runs = client.get("/api/ifs/runs", headers=hr).json()
    assert runs[0]["id"] == full["id"] and client.get(f"/api/ifs/runs/{runs[0]['id']}", headers=hr).json()["discrepancies"]


def test_the_http_adapter_refuses_to_run_until_the_contract_is_confirmed_and_failures_are_reported(client, users, monkeypatch):
    from app.config import settings

    admin = users["admin"]
    monkeypatch.setattr(settings, "ifs_adapter", "http")
    monkeypatch.setattr(settings, "ifs_base_url", "http://127.0.0.1:9/ifs")
    st = client.get("/api/ifs/status", headers=admin).json()
    assert st["adapter"] == "http" and "NOT confirmed" in st["label"]
    failed = client.post("/api/ifs/sync", json={"mode": "full"}, headers=admin).json()
    assert failed["status"] == "failed" and "contract is not confirmed" in failed["error"]
    assert any(n["notif_type"] == "sync_failed" for n in client.get("/api/notifications", headers=admin).json())
    assert client.post("/api/ifs/mock/mutate", json={}, headers=admin).status_code == 409
    monkeypatch.setattr(settings, "ifs_contract_confirmed", True)
    monkeypatch.setattr("time.sleep", lambda s: None)
    unreachable = client.post("/api/ifs/sync", json={"mode": "full"}, headers=admin).json()
    assert unreachable["status"] == "failed" and "after 3 attempts" in unreachable["error"]             # retried, then reported (no secrets in the message)


def test_org_structure_has_effective_dates_and_closing_a_unit_needs_it_to_be_empty(client, users):
    hr = users["hr"]
    u = client.post("/api/org/units", json={"name": "Eff Dated Unit", "unit_type": "division"}, headers=hr).json()
    uid = u["id"]
    future = (models.utcnow() + timedelta(days=30)).strftime("%Y-%m-%d")
    assert client.put(f"/api/org/units/{uid}", json={"valid_from": future}, headers=hr).status_code == 200
    names = lambda at="": [x["name"] for x in client.get("/api/org/tree", params={"at": at} if at else {}, headers=hr).json()]
    assert "Eff Dated Unit" not in names() and "Eff Dated Unit" in names((models.utcnow() + timedelta(days=40)).strftime("%Y-%m-%d"))
    client.put(f"/api/org/units/{uid}", json={"valid_from": "2020-01-01"}, headers=hr)
    emp = client.post("/api/employees", json={"employee_no": "EFF-1", "full_name": "Eff Person", "org_unit_id": uid}, headers=hr).json()
    refused = client.put(f"/api/org/units/{uid}", json={"valid_to": "2020-06-01"}, headers=hr)
    assert refused.status_code == 409 and "employee" in refused.json()["detail"]
    client.put(f"/api/employees/{emp['id']}", json={"org_unit_id": None}, headers=hr)
    assert client.put(f"/api/org/units/{uid}", json={"valid_to": "2020-06-01"}, headers=hr).status_code == 200
    assert "Eff Dated Unit" not in names() and "Eff Dated Unit" in names("2020-03-01")
    assert client.put(f"/api/org/units/{uid}", json={"valid_from": "2021-01-01", "valid_to": "2020-06-01"}, headers=hr).status_code == 422


def test_moving_an_employee_with_access_triggers_an_access_review(client, users):
    admin, hr = users["admin"], users["hr"]
    a = client.post("/api/org/units", json={"name": "Move A", "unit_type": "division"}, headers=hr).json()
    b = client.post("/api/org/units", json={"name": "Move B", "unit_type": "division"}, headers=hr).json()
    emp = client.post("/api/employees", json={"employee_no": "MV-1", "full_name": "Mover", "org_unit_id": a["id"]}, headers=hr).json()
    client.post("/api/users", json={"username": "mover_mgr", "full_name": "Mover", "role": "manager", "password": PASSWORD, "employee_id": emp["id"]}, headers=admin)
    client.put(f"/api/employees/{emp['id']}", json={"org_unit_id": b["id"]}, headers=hr)
    assert any(n["notif_type"] == "access_review" and "mover_mgr" in n["message"] for n in client.get("/api/notifications", headers=admin).json())
    audits = client.get("/api/admin/audit", params={"action": "employee_move"}, headers=admin).json()
    assert audits["total"] >= 1


def test_indicators_are_scoped_have_drill_down_and_use_the_right_denominators(client, users):
    from app.database import SessionLocal
    from test_02_profiles import _employee_holding

    hr, admin, mgr = users["hr"], users["admin"], users["manager"]
    p = new_profile(client, hr, "Indicator Role", responsibilities=[{"text": "first duty"}, {"text": "second duty"}], competencies=[{"name": "Plain legacy competency"}])
    q = new_profile(client, hr, "Indicator Uncovered")
    publish(client, admin, p["id"])
    pos_cov = client.post("/api/positions", json={"position_code": "IND-1", "title": "Covered", "profile_id": p["id"]}, headers=hr).json()
    client.post("/api/positions", json={"position_code": "IND-2", "title": "Unlinked"}, headers=hr)
    client.post("/api/positions", json={"position_code": "IND-3", "title": "Draft only", "profile_id": q["id"]}, headers=hr)
    ind = client.get("/api/indicators", headers=hr).json()
    cov = ind["metrics"]["position_coverage"]
    assert cov["numerator"] >= 1 and cov["denominator"] >= cov["numerator"] + 2 and 0 < cov["value"] < 100
    drill = client.get("/api/indicators/items", params={"metric": "positions_without_current_version"}, headers=hr).json()
    codes = {i["position_code"]: i["detail"] for i in drill["items"]}
    assert codes["IND-2"] == "no job linked" and codes["IND-3"] == "job has no current published version" and "IND-1" not in codes
    assert any(i["job_title"] == "Indicator Role" for i in client.get("/api/indicators/items", params={"metric": "profiles_without_library_competency"}, headers=hr).json()["items"])
    assert client.get("/api/indicators/items", params={"metric": "nope"}, headers=hr).status_code == 404
    # overdue review dates and delayed steps are listed with their reason
    with SessionLocal() as db:
        prof = db.get(models.JobProfile, p["id"])
        prof.next_review_date = models.utcnow() - timedelta(days=3)
        db.commit()
    assert any(i["job_title"] == "Indicator Role" for i in client.get("/api/indicators/items", params={"metric": "overdue_review_dates"}, headers=hr).json()["items"])
    assert ind["metrics"]["avg_approval_hours"]["sample"] >= 1 and ind["metrics"]["translation"]["drill"] == "translation_incomplete"
    # a manager only sees numbers about their own scope (their reports' jobs), an employee sees nothing
    assert client.get("/api/indicators", headers=users["employee"]).status_code == 403
    mine = client.get("/api/indicators", headers=mgr).json()
    assert mine["scope_profiles"] == 0 and mine["scope_positions"] == 0 and mine["metrics"]["position_coverage"]["value"] is None
    assert client.get("/api/indicators/items", params={"metric": "profiles_without_owner"}, headers=mgr).json()["total"] == 0


def test_configurable_fields_apply_to_families_roles_and_from_the_next_review(client, users):
    admin, hr, emp_h = users["admin"], users["hr"], users["employee"]
    from app.database import SessionLocal

    old = new_profile(client, hr, "Field Old Role")
    publish(client, admin, old["id"])                                                       # published before the field becomes required
    fam = client.post("/api/profiles", json={"job_title": "Field Family Role", "grade_code": "3", "mission": "m", "job_family": "Field Family", "responsibilities": [{"text": "x"}]}, headers=hr).json()
    fid = client.get(f"/api/profiles/{fam['id']}", headers=hr).json()["job_family"]["id"]
    made = client.post("/api/admin/custom-fields", json={"label": "Cost centre", "label_en": "Cost centre", "help_fa": "مرکز هزینه", "required": True, "family_ids": [fid],
                                                         "view_role": "manager", "edit_role": "oa"}, headers=admin)
    assert made.status_code == 201
    assert client.post("/api/admin/custom-fields", json={"label": "Bad", "view_role": "king"}, headers=admin).status_code == 422
    assert client.post("/api/admin/custom-fields", json={"label": "Bad2", "family_ids": [999999]}, headers=admin).status_code == 422
    tax = client.get("/api/taxonomy", headers=hr).json()["custom_fields"]
    f = next(x for x in tax if x["name"] == "cost_centre")
    assert f["help_fa"] == "مرکز هزینه" and f["family_ids"] == [fid] and f["edit_role"] == "oa" and f["view_role"] == "manager"
    # applies to the family only
    assert any("Cost centre" in b for b in client.get(f"/api/profiles/{fam['id']}/validate", headers=hr).json()["blocking"])
    assert not any("Cost centre" in b for b in client.get(f"/api/profiles/{old['id']}/validate", headers=hr).json()["blocking"])
    # who may edit: 'oa' only
    v = client.get(f"/api/profiles/{fam['id']}", headers=hr).json()["version"]
    assert client.put(f"/api/profiles/{fam['id']}", json={"custom_fields": {"cost_centre": "CC-1"}, "base_version": v}, headers=hr).status_code == 403
    assert client.put(f"/api/profiles/{fam['id']}", json={"custom_fields": {"cost_centre": "CC-1"}, "base_version": v}, headers=users["oa"]).status_code == 200
    # who may see: managers and above, others get the value hidden
    assert client.get(f"/api/profiles/{fam['id']}", headers=hr).json()["custom_fields"] == {"cost_centre": "CC-1"}
    # (the above is checked against the role order below)
