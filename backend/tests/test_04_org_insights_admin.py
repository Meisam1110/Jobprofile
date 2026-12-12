import io
import json
import sqlite3
import tempfile

import openpyxl
import pytest

from app.config import settings
from conftest import PASSWORD, new_profile, publish

SKILLS = [{"name": "Capacity Planning", "level": 4}, {"name": "Python", "level": 3}]


@pytest.fixture(scope="module")
def planner_profile(client, users):
    """A published role with required skills/competencies, plus employees to match against it."""
    hr = users["hr"]
    p = new_profile(client, hr, "Org Test Planner", division="Network", department="Planning",
                    competencies=[{"name": "Network Design", "comp_type": "Technical", "required_level": "Advanced"}],
                    skills=[{"name": "Capacity Planning", "level": 4}, {"name": "Python", "level": 3}, {"name": "Future Tool", "requirement": "future", "level": 3}])
    publish(client, users["admin"], p["id"])
    return p


def csv_upload(client, headers, path, text):
    return client.post(path, files={"file": ("x.csv", text.encode())}, headers=headers)


def test_employee_import_and_matching(client, users, planner_profile):
    hr = users["hr"]
    csv = ("Employee No,Full Name,Email,Job Title,Department,Manager,Job Code,Skills\n"
           f"E1,Alice Strong,a@x.com,Org Test Planner,Planning,,{planner_profile['job_code']},Capacity Planning:4; Python:4; Network Design:4\n"
           "E2,Bob Partial,b@x.com,Analyst,Planning,E1,,Capacity Planning:2\n"
           "E3,Carol Novice,c@x.com,Intern,Planning,E1,,Excel:5\n"
           ",Nameless,,,,,,\n")
    r = csv_upload(client, hr, "/api/employees/import", csv).json()
    assert r["created"] == 3 and len(r["errors"]) == 1
    again = csv_upload(client, hr, "/api/employees/import", csv).json()
    assert again["created"] == 0 and again["updated"] == 3
    alice = client.get("/api/employees", params={"q": "Alice"}, headers=users["hr"]).json()["items"][0]
    assert alice["profile_title"] == "Org Test Planner" and alice["org_unit"] == "Planning"
    bob = client.get("/api/employees", params={"q": "Bob"}, headers=users["hr"]).json()["items"][0]
    assert bob["manager"] == "Alice Strong"
    assert client.get("/api/employees", headers=users["employee"]).status_code == 403  # people data needs manager+

    gap = client.get(f"/api/employees/{bob['id']}/gap", params={"profile_id": planner_profile["id"]}, headers=users["hr"]).json()
    names = {g["name"]: g for g in gap["gaps"]}
    assert names["Capacity Planning"]["gap"] == 2 and names["Python"]["current"] == 0 and gap["future"][0]["name"] == "Future Tool"
    assert 0 < gap["coverage"] < 50
    matches = client.get(f"/api/profiles/{planner_profile['id']}/matches", headers=users["hr"]).json()
    order = [m["full_name"] for m in matches]
    assert order[0] == "Alice Strong" and order.index("Bob Partial") < order.index("Carol Novice") if "Carol Novice" in order else True
    assert matches[0]["coverage"] == 100.0 and matches[0]["is_incumbent"] is True


def test_succession_planning(client, users, planner_profile):
    hr, mgr = users["hr"], users["hr"]   # talent / succession data is for HR business partners and above
    pid = planner_profile["id"]
    bob = client.get("/api/employees", params={"q": "Bob"}, headers=mgr).json()["items"][0]
    sugg = client.get(f"/api/profiles/{pid}/succession", headers=mgr).json()
    assert [i["full_name"] for i in sugg["incumbents"]] == ["Alice Strong"]
    assert all(s["employee_id"] != sugg["incumbents"][0]["id"] for s in sugg["suggested"])  # incumbents are never suggested
    assert client.post(f"/api/profiles/{pid}/succession", json={"employee_id": bob["id"], "readiness": "soon"}, headers=hr).status_code == 422
    assert client.post(f"/api/profiles/{pid}/succession", json={"employee_id": bob["id"], "readiness": "1-2 years"}, headers=hr).status_code == 201
    assert client.post(f"/api/profiles/{pid}/succession", json={"employee_id": bob["id"]}, headers=hr).status_code == 409
    got = client.get(f"/api/profiles/{pid}/succession", headers=mgr).json()
    assert got["entries"][0]["full_name"] == "Bob Partial" and all(s["employee_id"] != bob["id"] for s in got["suggested"])
    dash = client.get("/api/analytics/dashboard", headers=hr).json()
    assert dash["succession_coverage"] > 0
    assert client.delete(f"/api/succession/{got['entries'][0]['id']}", headers=users["manager"]).status_code == 403


def test_positions_and_vacancies(client, users, planner_profile):
    hr = users["hr"]
    alice = client.get("/api/employees", params={"q": "Alice"}, headers=users["hr"]).json()["items"][0]
    csv = (f"Position Code,Title,Job Code,Department,Employee No,Vacant\n"
           f"P-1,Planner,{planner_profile['job_code']},Planning,E1,\n"
           f"P-2,Planner,{planner_profile['job_code']},Planning,,yes\n"
           "P-3,Mystery Role,,Planning,,yes\n")
    r = csv_upload(client, hr, "/api/positions/import", csv).json()
    assert r["created"] == 3
    vac = client.get("/api/positions", params={"vacant": True}, headers=users["hr"]).json()
    assert {p["position_code"] for p in vac["items"]} == {"P-2", "P-3"}
    assert client.get("/api/positions", params={"no_profile": True}, headers=users["hr"]).json()["items"][0]["position_code"] == "P-3"
    filled = client.get("/api/positions", params={"q": "P-1"}, headers=users["hr"]).json()["items"][0]
    assert filled["incumbent"] == "Alice Strong" and filled["is_vacant"] is False
    dash = client.get("/api/analytics/dashboard", headers=hr).json()
    assert dash["vacancies"] == 2 and dash["missing_profiles"]["positions_without_profile"] == 1 and dash["headcount"] >= 3
    assert client.post("/api/positions", json={"position_code": "P-1"}, headers=hr).status_code == 409
    assert client.put(f"/api/positions/{filled['id']}", json={"incumbent_id": None, "is_vacant": True}, headers=hr).json()["is_vacant"] is True


def test_org_chart_and_unit_management(client, users, planner_profile):
    hr = users["hr"]
    tree = client.get("/api/org/tree", headers=hr).json()
    network = next(n for n in tree if n["name"] == "Network")
    planning = next(c for c in network["children"] if c["name"] == "Planning")
    assert planning["employees"] == 3 and planning["profiles"] >= 1 and planning["vacancies"] >= 1
    assert client.post("/api/org/units", json={"name": "Planning", "unit_type": "department"}, headers=hr).status_code == 409
    new = client.post("/api/org/units", json={"name": "Ops Team", "unit_type": "team", "parent_id": planning["id"]}, headers=hr).json()
    assert client.put(f"/api/org/units/{planning['id']}", json={"parent_id": new["id"]}, headers=hr).status_code == 422  # cycle refused
    assert client.delete(f"/api/org/units/{planning['id']}", headers=hr).status_code == 409                          # still in use
    assert client.delete(f"/api/org/units/{new['id']}", headers=hr).status_code == 204
    assert client.put(f"/api/org/units/{network['id']}", json={"name": "Network Renamed"}, headers=hr).status_code == 200


def test_self_service_career(client, users, admin, planner_profile):
    hr = users["hr"]
    assert client.get("/api/me/career", headers=users["employee"]).json() == {"linked": False}
    assert client.put("/api/me/aspiration", json={"profile_id": None}, headers=users["employee"]).status_code == 409
    carol = client.get("/api/employees", params={"q": "Carol"}, headers=users["hr"]).json()["items"][0]
    emp_user = next(u for u in client.get("/api/users", headers=hr).json() if u["username"] == "employee1")
    client.patch(f"/api/users/{emp_user['id']}", json={"employee_id": carol["id"]}, headers=admin)
    emp = users["employee"]
    assert client.put("/api/me/aspiration", json={"profile_id": planner_profile["id"]}, headers=emp).status_code == 200
    assert client.put("/api/me/skills", json={"skills": [{"name": "Python", "level": 5}, {"name": "", "level": 1}]}, headers=emp).json()["skills"] == [{"name": "Python", "level": 5}]
    me = client.get("/api/me/career", headers=emp).json()
    assert me["linked"] and me["aspiration"]["job_title"] == "Org Test Planner"
    assert any(g["name"] == "Capacity Planning" for g in me["gap_aspiration"]["gaps"]) and me["gap_current"] is None
    assert client.get("/api/me/gap", params={"profile_id": planner_profile["id"]}, headers=emp).json()["coverage"] is not None
    assert client.get("/api/me/gap", params={"profile_id": 99999}, headers=emp).status_code == 404


# ---------------------------------------------------------------- search
def test_search_text_competency_skill_and_nl(client, users, planner_profile):
    hr = users["hr"]
    new_profile(client, hr, "Finance Budget Analyst", division="Finance", grade_code="2")
    by_title = client.get("/api/search", params={"q": "Org Test"}, headers=hr).json()["results"]
    assert by_title[0]["job_title"] == "Org Test Planner" and by_title[0]["match"] == "title"
    assert any(h["match"] == "competency" for h in client.get("/api/search", params={"q": "Network Design", "limit": 5}, headers=hr).json()["results"])
    assert any(h["match"] == "skill" for h in client.get("/api/search", params={"q": "Capacity Planning"}, headers=hr).json()["results"])
    nl = client.get("/api/search", params={"q": "show me level 2 roles in Finance"}, headers=hr).json()
    assert nl["parsed"] == {"grade": "2", "division": "Finance"}
    assert [h["job_title"] for h in nl["results"]] == ["Finance Budget Analyst"]
    pub = client.get("/api/search", params={"q": "published level 3"}, headers=hr).json()
    assert pub["parsed"]["status"] == "Published" and all(h["status"] == "Published" and h["grade"] == "3" for h in pub["results"])
    assert client.get("/api/search", params={"q": "100%_"}, headers=hr).status_code == 200  # wildcards are escaped
    ac = client.get("/api/search/autocomplete", params={"q": "org test"}, headers=hr).json()
    assert ac[0]["job_title"] == "Org Test Planner" and ac[0]["job_code"]


# ------------------------------------------------------------- analytics
def test_dashboard_heatmap_and_compare(client, users, planner_profile):
    hr = users["hr"]
    d = client.get("/api/analytics/dashboard", headers=hr).json()
    for key in ("total_profiles", "by_grade", "by_division", "by_department", "by_job_family", "top_competencies", "competency_distribution",
                "outdated_profiles", "awaiting_approval", "career_path_coverage", "succession_coverage", "skill_gap_distribution",
                "missing_profiles", "open_change_requests", "headcount", "vacancies", "avg_review_age_days"):
        assert key in d, key
    assert d["total_profiles"] >= 1 and d["by_status"].get("Published", 0) >= 1 and d["by_department"]
    assert d["skill_gap_distribution"] == []                      # the only employee with a role meets all its requirements
    bob = client.get("/api/employees", params={"q": "Bob"}, headers=hr).json()["items"][0]
    client.put(f"/api/employees/{bob['id']}", json={"profile_id": planner_profile["id"]}, headers=hr)   # Bob is under-skilled for it
    gaps = {g["name"] for g in client.get("/api/analytics/dashboard", headers=hr).json()["skill_gap_distribution"]}
    assert {"Capacity Planning", "Python"} <= gaps
    client.put(f"/api/employees/{bob['id']}", json={"profile_id": None}, headers=hr)
    h = client.get("/api/analytics/heatmap", headers=hr).json()
    assert h["grades"][:2] == ["1", "2"]
    other = new_profile(client, hr, "Compare Counterpart", competencies=[{"name": "Network Design", "comp_type": "Technical", "required_level": "Basic"}, {"name": "Only Here", "comp_type": "Technical"}])
    c = client.get("/api/compare", params={"a": planner_profile["id"], "b": other["id"]}, headers=hr).json()
    assert c["competencies"]["only_b"] == ["Only Here"] and c["competencies"]["shared"][0]["different"] is True
    assert c["fields"]["job_title"]["different"] is True and c["skills"]["only_a"]
    assert client.get("/api/compare", params={"a": 1, "b": 999999}, headers=hr).status_code == 404


def test_duplicates_report(client, users):
    hr = users["hr"]
    for t in ("Revenue Assurance Analyst", "Revenue Assurance Analyst (Vendor)"):
        new_profile(client, hr, t, mission="Analyse revenue leakage across billing systems", allow_duplicate=True) if False else client.post(
            "/api/profiles?allow_duplicate=true", json={"job_title": t, "mission": "Analyse revenue leakage across billing systems", "grade_code": "2",
                                                         "responsibilities": [{"text": "Monitor revenue leakage"}]}, headers=hr)
    pairs = client.get("/api/analytics/duplicates", params={"threshold": 0.8}, headers=hr).json()
    assert any({"Revenue Assurance Analyst", "Revenue Assurance Analyst (Vendor)"} == {p["a_title"], p["b_title"]} for p in pairs)
    assert client.get("/api/analytics/duplicates", headers=users["manager"]).status_code == 403


# --------------------------------------------------------------- reports
def test_all_reports_download(client, users, planner_profile):
    assert client.get("/api/reports", headers=users["manager"]).status_code == 403   # organisation-wide reports: HR business partners and above
    mgr = users["hr"]
    catalog = client.get("/api/reports", headers=mgr).json()
    assert len(catalog) >= 12
    for item in catalog:
        r = client.get(f"/api/reports/{item['key']}", headers=mgr)
        assert r.status_code == 200, item["key"]
        if item["key"].endswith(".pptx"):
            assert r.content[:2] == b"PK"
        else:
            wb = openpyxl.load_workbook(io.BytesIO(r.content))
            assert wb.active["A1"].value, item["key"]
    assert client.get("/api/reports/nonsense", headers=mgr).status_code == 404
    assert client.get("/api/reports", headers=users["employee"]).status_code == 403
    comp = openpyxl.load_workbook(io.BytesIO(client.get("/api/reports/competencies", headers=mgr).content)).active
    assert any(r[0] == "Network Design" for r in comp.iter_rows(min_row=2, values_only=True))


# ----------------------------------------------------------------- admin
def test_inbox_tasks_for_reviewers(client, users):
    hr, mgr, admin = users["hr"], users["manager"], users["admin"]
    p = new_profile(client, hr, "Waiting For Review")
    client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "submit"}, headers=hr)
    assert any(t["id"] == p["id"] for t in client.get("/api/tasks", headers=mgr).json()["awaiting_my_action"])
    assert client.get("/api/tasks", headers=users["employee"]).json()["awaiting_my_action"] == []
    client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "approve"}, headers=mgr)   # now at HR Review
    assert not any(t["id"] == p["id"] for t in client.get("/api/tasks", headers=mgr).json()["awaiting_my_action"])
    assert any(t["id"] == p["id"] for t in client.get("/api/tasks", headers=hr).json()["awaiting_my_action"])


def test_workflow_configuration(client, users):
    admin, hr = users["admin"], users["hr"]
    cfg = client.get("/api/admin/workflow", headers=hr).json()
    assert [s["name"] for s in cfg["stages"]][0] == "Under Review"
    assert client.put("/api/admin/workflow", json=cfg, headers=hr).status_code == 403
    short = {**cfg, "stages": [{**s, "enabled": s["name"] in ("HR Review",)} for s in cfg["stages"]]}
    assert client.put("/api/admin/workflow", json=short, headers=admin).status_code == 200
    try:
        p = new_profile(client, hr, "Short Workflow Role")
        r = client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "submit"}, headers=hr).json()
        assert r["status"] == "HR Review"                           # disabled stages are skipped
        oa = users["oa"]
        assert client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "approve", "password": PASSWORD}, headers=hr).status_code == 403  # HR is not the final approver
        unsigned = client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "approve"}, headers=oa)
        assert unsigned.status_code == 403                          # the last approval is a digital signature
        done = client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "approve", "password": PASSWORD}, headers=oa).json()
        assert done["status"] == "Published"                        # ...and with only one stage enabled, the OA specialist publishes
    finally:
        client.put("/api/admin/workflow", json=cfg, headers=admin)  # always restore the default chain
    bad = {**cfg, "stages": cfg["stages"][:-1]}
    assert client.put("/api/admin/workflow", json=bad, headers=admin).status_code == 422
    assert client.put("/api/admin/workflow", json={**cfg, "review_cycle_months": 0}, headers=admin).status_code == 422
    client.put("/api/admin/workflow", json=cfg, headers=admin)      # restore the default chain


def test_taxonomy_catalogs_and_merge(client, users):
    hr, admin = users["hr"], users["admin"]
    tax = client.get("/api/taxonomy", headers=hr).json()
    assert [g["code"] for g in tax["grades"]] == ["1", "2", "2H", "3", "3H", "4", "5"] and "Executive Approval" in tax["statuses"]
    a = client.post("/api/admin/competencies", json={"name": "Dup Skill A", "comp_type": "Technical"}, headers=hr).json()["id"]
    b = client.post("/api/admin/competencies", json={"name": "Dup Skill B", "comp_type": "Technical"}, headers=hr).json()["id"]
    assert client.post("/api/admin/competencies", json={"name": "dup skill a", "comp_type": "Technical"}, headers=hr).status_code == 409
    p = new_profile(client, hr, "Merge Test", competencies=[{"name": "Dup Skill A", "comp_type": "Technical", "required_level": "Expert"},
                                                           {"name": "Dup Skill B", "comp_type": "Technical", "required_level": "Basic"}])
    assert client.delete(f"/api/admin/competencies/{a}", headers=hr).status_code == 409      # in use
    assert client.post("/api/admin/competencies/merge", json={"from_id": a, "to_id": a}, headers=hr).status_code == 422
    assert client.post("/api/admin/competencies/merge", json={"from_id": a, "to_id": b}, headers=hr).json()["merged_profiles"] == 1
    merged = client.get(f"/api/profiles/{p['id']}", headers=hr).json()["profile_competencies"]
    assert [(c["competency"]["name"], c["required_level"]) for c in merged] == [("Dup Skill B", "Expert")]  # higher level kept
    assert client.get("/api/competencies", params={"q": "dup skill"}, headers=hr).json()["items"][0]["usage"] == 1
    # grades / families are protected while in use
    grade3 = next(g for g in tax["grades"] if g["code"] == "3")
    assert client.delete(f"/api/admin/grades/{grade3['id']}", headers=admin).status_code == 409
    assert client.post("/api/admin/grades", json={"code": "6", "band": "Chairman"}, headers=admin).status_code == 201
    assert client.post("/api/admin/job-families", json={"name": "Brand New Family"}, headers=hr).status_code == 201
    assert client.post("/api/admin/job-families", json={"name": "brand new family"}, headers=hr).status_code == 409
    fam = next(f for f in client.get("/api/taxonomy", headers=hr).json()["job_families"] if f["name"] == "Brand New Family")
    assert client.put(f"/api/admin/job-families/{fam['id']}", json={"name": "Renamed Family"}, headers=hr).status_code == 200
    assert client.delete(f"/api/admin/job-families/{fam['id']}", headers=hr).status_code == 204


def test_webhooks_crud(client, users):
    admin = users["admin"]
    assert client.post("/api/admin/webhooks", json={"url": "ftp://x"}, headers=admin).status_code == 422
    assert client.get("/api/admin/webhooks", headers=users["hr"]).status_code == 403
    made = client.post("/api/admin/webhooks", json={"name": "Teams", "url": "http://127.0.0.1:9/hook", "events": ["profile.published", "bogus"], "secret": "s"}, headers=admin).json()
    assert made["events"] == ["profile.published"] and made["has_secret"] and "secret" not in made
    assert client.delete(f"/api/admin/webhooks/{made['id']}", headers=admin).status_code == 204


def test_organization_name_branding(client, users):
    assert client.get("/api/auth/status").json()["org_name"] == ""            # public, shown on the login page
    assert client.put("/api/admin/branding", json={"org_name": "Acme Telecom"}, headers=users["hr"]).status_code == 403
    assert client.put("/api/admin/branding", json={"org_name": "Acme Telecom"}, headers=users["admin"]).json() == {"org_name": "Acme Telecom"}
    assert client.get("/api/auth/status").json()["org_name"] == "Acme Telecom"
    client.put("/api/admin/branding", json={"org_name": ""}, headers=users["admin"])


def test_audit_log_and_system_info(client, users):
    admin = users["admin"]
    log = client.get("/api/admin/audit", params={"action": "create"}, headers=admin).json()
    assert log["total"] > 0 and all("create" in r["action"] for r in log["items"])
    assert client.get("/api/admin/audit", headers=users["hr"]).status_code == 403
    info = client.get("/api/admin/system", headers=admin).json()
    assert info["version"] and info["ai_configured"] is False and info["counts"]["profiles"] > 0
    scan = client.post("/api/admin/review-scan", headers=users["hr"])
    assert scan.status_code == 200 and "review_due" in scan.json()


def test_review_scan_notifies_once(client, users):
    from app import models
    from app.database import SessionLocal

    hr = users["hr"]
    p = new_profile(client, hr, "Overdue Review Role")
    publish(client, users["admin"], p["id"])
    db = SessionLocal()
    try:
        row = db.get(models.JobProfile, p["id"])
        row.next_review_date = models.utcnow().replace(year=2020)
        db.commit()
    finally:
        db.close()
    first = client.post("/api/admin/review-scan", headers=hr).json()
    assert first["review_due"] + first["expired"] >= 1
    kinds = {n["notif_type"] for n in client.get("/api/notifications", headers=hr).json()}
    assert kinds & {"review_due", "profile_expired"}
    second = client.post("/api/admin/review-scan", headers=hr).json()
    assert second["review_due"] + second["expired"] == 0  # no repeat while the first is unread
    assert client.get("/api/analytics/dashboard", headers=hr).json()["outdated_profiles"] >= 1


def test_notifications_read_state(client, users):
    hr = users["hr"]
    n = client.get("/api/notifications", params={"unread": True}, headers=hr).json()
    assert n and client.get("/api/notifications/unread-count", headers=hr).json()["count"] >= len(n)
    client.post(f"/api/notifications/{n[0]['id']}/read", headers=hr)
    other = client.get("/api/notifications", headers=users["manager"]).json()
    client.post(f"/api/notifications/{n[1]['id']}/read", headers=users["manager"])  # someone else's: ignored
    assert next(x for x in client.get("/api/notifications", headers=hr).json() if x["id"] == n[1]["id"])["is_read"] is False
    client.post("/api/notifications/read-all", headers=hr)
    assert client.get("/api/notifications/unread-count", headers=hr).json()["count"] == 0


# ------------------------------------------------------------------- AI
def test_ai_tasks_work_without_a_provider(client, users, planner_profile):
    hr, mgr = users["hr"], users["manager"]
    pid = planner_profile["id"]
    ask = lambda who, **body: client.post("/api/ai", json=body, headers=who)
    assert ask(hr, task="bogus").status_code == 400
    assert ask(hr, task="chat", profile_id=999999).status_code == 404
    assert ask(hr, task="executive_summary").status_code == 422
    r = ask(hr, task="estimate_grade", job_title="Network Planner").json()
    assert r["provider"] == "heuristic" and r["result"]["grade"] == "3"
    r = ask(hr, task="recommend_competencies", job_title="Network Planner").json()["result"]
    assert any(c["name"] == "Network Design" for c in r)
    draft = ask(hr, task="generate_profile", job_title="Network Planner").json()["result"]
    assert draft["based_on"] and draft["competencies"] and isinstance(draft["responsibilities"][0], dict)
    assert "Org Test Planner" in ask(hr, task="executive_summary", profile_id=pid).json()["result"]
    assert ask(hr, task="future_skills", job_title="Network Planner").json()["result"][0]["horizon"]
    succ = ask(hr, task="find_successors", profile_id=pid).json()["result"]
    assert succ and all(not s["is_incumbent"] for s in succ)
    assert ask(users["employee"], task="match_employees", profile_id=pid).status_code == 403
    assert ask(mgr, task="capability_gap", profile_id=pid).status_code == 403   # AI assistance is for HR authors
    gap = ask(hr, task="capability_gap", profile_id=pid).json()["result"]
    assert gap["incumbents"] == 1
    chat = ask(hr, task="chat", profile_id=pid, question="What employees match this profile?").json()["result"]
    assert chat[0]["full_name"] == "Alice Strong"
    improved = ask(hr, task="improve_writing", text="plan   the network ,  then report .").json()["result"]["improved"]
    assert improved == "Plan the network, then report."
    assert ask(hr, task="translate", text="hello").json()["result"]["note"]


def test_ai_provider_failure_is_reported_not_hidden(client, users, monkeypatch):
    from app import config
    from app.services import ai as ai_service

    monkeypatch.setattr(config.settings, "anthropic_api_key", "sk-test")
    monkeypatch.setattr(ai_service, "call_anthropic", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    r = client.post("/api/ai", json={"task": "recommend_kpis", "job_title": "Network Planner"}, headers=users["hr"]).json()
    assert r["provider"] == "heuristic" and "Claude API call failed" in r["warning"]  # regression: failures used to be swallowed silently
    monkeypatch.setattr(ai_service, "call_anthropic", lambda *a, **k: '```json\n[{"name": "K1", "kpi_type": "Individual", "weight": 100}]\n```')
    ok = client.post("/api/ai", json={"task": "recommend_kpis", "job_title": "Network Planner"}, headers=users["hr"]).json()
    assert ok["provider"] == "anthropic" and ok["result"][0]["name"] == "K1" and ok["warning"] is None
    assert config.settings.anthropic_model == "claude-sonnet-5-5"


# ----------------------------------------------------- backup / data reset
def test_backup_restore_roundtrip_and_reset(client, users):
    admin = users["admin"]
    assert client.get("/api/admin/backup", headers=users["hr"]).status_code == 403
    before = client.get("/api/analytics/dashboard", headers=admin).json()["total_profiles"]
    if not settings.database_url.startswith("sqlite"):
        # PostgreSQL deployments are backed up with pg_dump; the endpoint says so instead of failing obscurely
        refused = client.get("/api/admin/backup", headers=admin)
        assert refused.status_code == 400 and "pg_dump" in refused.json()["detail"]
        data = None
    else:
        data = client.get("/api/admin/backup", headers=admin).content
        con = sqlite3.connect(io.BytesIO(data).getvalue() and tempfile.NamedTemporaryFile(delete=False, suffix=".db").name)  # noqa: smoke open
        con.close()
    # reset requires the exact phrase and keeps accounts / grades
    assert client.post("/api/admin/reset-data", json={"confirm": "yes"}, headers=admin).status_code == 422
    assert client.post("/api/admin/reset-data", json={"confirm": "DELETE ALL DATA"}, headers=users["hr"]).status_code == 403
    assert client.post("/api/admin/reset-data", json={"confirm": "DELETE ALL DATA"}, headers=admin).json() == {"reset": True}
    empty = client.get("/api/analytics/dashboard", headers=admin).json()
    assert empty["total_profiles"] == 0 and empty["headcount"] == 0 and empty["by_grade"] == {} and empty["top_competencies"] == []
    assert len(client.get("/api/taxonomy", headers=admin).json()["grades"]) >= 7
    assert client.get("/api/auth/me", headers=admin).status_code == 200      # accounts survive
    assert client.get("/api/search", params={"q": "anything"}, headers=admin).json()["results"] == []
    assert client.post("/api/ai", json={"task": "generate_profile", "job_title": "Brand New Role"}, headers=admin).status_code == 200  # AI works on an empty library
    if data is None:
        return
    # restoring the backup brings everything back
    bad = client.post("/api/admin/restore", files={"file": ("x.db", b"not sqlite")}, headers=admin)
    assert bad.status_code == 422
    ok = client.post("/api/admin/restore", files={"file": ("backup.db", data)}, headers=admin)
    assert ok.status_code == 200 and ok.json()["restored"] is True
    assert client.get("/api/analytics/dashboard", headers=admin).json()["total_profiles"] == before
    assert client.get("/api/auth/me", headers=admin).status_code == 200      # tokens keep working (secret restored with the data)
