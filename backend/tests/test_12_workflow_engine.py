"""Configurable workflow engine: versioned definitions, parallel steps, quorum, conditions, delegation, deadlines, resubmission."""
import copy
from datetime import timedelta

import pytest
from conftest import PASSWORD, _login, new_profile

from app import models
from app.services import wfengine


@pytest.fixture(scope="module")
def engine(client, users):
    """Switch the engine on for this module (with the sample workflow) and off again afterwards."""
    admin = users["admin"]
    assert client.post("/api/workflows/seed-default", headers=admin).status_code == 201
    assert client.put("/api/workflows-engine", json={"engine": "definitions", "return_in_flight_to_draft": True}, headers=admin).status_code == 200
    yield
    client.put("/api/workflows-engine", json={"engine": "linear"}, headers=admin)


def mkuser(client, admin, name, role, employee_id=None):
    r = client.post("/api/users", json={"username": name, "full_name": name, "role": role, "password": PASSWORD, "employee_id": employee_id}, headers=admin)
    assert r.status_code in (201, 409), r.text
    return _login(client, name)


def act(client, who, pid, action, **kw):
    return client.post(f"/api/profiles/{pid}/workflow", json={"action": action, **kw}, headers=who)


def status(client, hr, pid):
    return client.get(f"/api/profiles/{pid}", headers=hr).json()["status"]


def tasks(client, hr, pid):
    return client.get("/api/workflow-requests", params={"profile_id": pid}, headers=hr).json()[0]["tasks"]


def test_definitions_are_validated_versioned_and_previewed(client, users):
    admin, hr = users["admin"], users["hr"]
    good = copy.deepcopy(wfengine.DEFAULT_DEFINITION)
    assert client.post("/api/workflows/validate", json={"definition": good}, headers=hr).json()["valid"] is True
    bad = copy.deepcopy(good)
    bad["steps"][-1]["approvers"]["role"] = "hr"                                  # the final approval must be the OA specialist
    bad["steps"][0]["rule"] = "bogus"
    bad["steps"].append({"key": "manager", "approvers": {"type": "users", "users": []}})
    errs = client.post("/api/workflows/validate", json={"definition": bad}, headers=hr).json()["errors"]
    assert any("final approval" in e for e in errs) and any("rule" in e for e in errs) and any("duplicated" in e for e in errs) and any("at least one user" in e for e in errs)
    assert client.post("/api/workflows", json={"name": "Bad", "definition": bad}, headers=admin).status_code == 422
    assert client.post("/api/workflows", json={"name": "Chain", "definition": good}, headers=hr).status_code == 403
    v1 = client.post("/api/workflows", json={"name": "Chain", "definition": good}, headers=admin).json()
    v2 = client.post("/api/workflows", json={"name": "Chain", "definition": good}, headers=admin).json()
    assert (v1["version"], v2["version"], v1["is_active"]) == (1, 2, False)
    p = new_profile(client, hr, "Workflow Preview Role", grade_code="3")
    prev = client.post("/api/workflows/preview", json={"definition_id": v1["id"], "profile_id": p["id"]}, headers=hr).json()
    assert prev["valid"] and [s["key"] for s in prev["steps"]] == ["manager", "hrbp", "structure", "final"]
    assert [s["stage"] for s in prev["steps"]] == [1, 2, 2, 3] and prev["steps"][1]["parallel"] and prev["steps"][3]["final"] and prev["steps"][3]["role"] == "oa"
    assert prev["steps"][0]["note"].startswith("no manager found")                  # nobody above the author: falls back to the role
    assert client.put("/api/workflows-engine", json={"engine": "definitions", "return_in_flight_to_draft": True}, headers=admin).status_code in (200, 409)


def test_full_run_with_parallel_steps_binding_signature_and_no_self_approval(client, users, engine):
    admin, hr, oa = users["admin"], users["hr"], users["oa"]
    mgr, hrbp, hr2 = users["manager"], mkuser(client, admin, "wf_hrbp", "hrbp"), mkuser(client, admin, "wf_hr2", "hr")
    p = new_profile(client, hr, "Engine Full Role")
    pid = p["id"]
    assert act(client, users["employee"], pid, "submit").status_code == 403
    assert act(client, hr, pid, "submit").json()["status"] == "In Approval"
    t = tasks(client, hr, pid)
    assert [(x["step"].startswith("بررسی مدیر"), x["assignee_role"], x["status"]) for x in t] == [(True, "manager", "pending")]
    assert act(client, hr, pid, "approve").status_code == 403                       # the author may not approve (and has no task of their own)
    assert act(client, hrbp, pid, "approve").status_code == 403                     # not their stage yet
    assert act(client, mgr, pid, "approve").json()["status"] == "In Approval"
    # two reviews now run in PARALLEL
    t = tasks(client, hr, pid)
    assert {(x["assignee_role"], x["status"]) for x in t if x["status"] == "pending"} == {("hrbp", "pending"), ("hr", "pending")}
    assert act(client, hrbp, pid, "approve").status_code == 200
    assert act(client, oa, pid, "approve", password=PASSWORD).status_code == 403    # structure review still open: the final stage has not started
    assert act(client, hr, pid, "approve").status_code == 403                       # hr is the author here -> no self approval
    assert act(client, admin, pid, "approve").status_code == 403                    # a step addressed to a role is for people WITH that role
    assert act(client, hr2, pid, "approve").status_code == 200
    # the final stage: only the OA specialist, with a signature
    opts = client.get(f"/api/profiles/{pid}/workflow/options", headers=oa).json()
    assert [a["action"] for a in opts["actions"] if a["action"] == "approve"] and any(a["needs_signature"] for a in opts["actions"])
    assert act(client, admin, pid, "approve", password=PASSWORD).status_code == 403
    assert act(client, oa, pid, "approve").status_code == 403                       # signature required
    assert act(client, oa, pid, "approve", password="wrong").status_code == 403
    done = act(client, oa, pid, "approve", password=PASSWORD, comment="Final").json()
    assert done["status"] == "Published" and done["approved_date"]
    ev = client.get(f"/api/profiles/{pid}/workflow", headers=hr).json()
    assert any(e["signature"] and e["actor"] == "oa1" for e in ev)
    req = client.get("/api/workflow-requests", params={"profile_id": pid}, headers=hr).json()[0]
    assert req["status"] == "approved" and req["workflow"].startswith("Default v")
    # the published version exists and employees with an assignment would see it
    assert client.get(f"/api/profiles/{pid}/versions", headers=hr).json()[0]["change_note"].startswith("Published")


def test_return_reject_and_resubmission_keeps_earlier_approvals(client, users, engine):
    admin, hr, oa, mgr = users["admin"], users["hr"], users["oa"], users["manager"]
    hrbp = mkuser(client, admin, "wf_hrbp", "hrbp")
    p = new_profile(client, hr, "Engine Return Role")
    pid = p["id"]
    act(client, hr, pid, "submit")
    act(client, mgr, pid, "approve")                                                 # manager step approved
    assert act(client, hrbp, pid, "return").status_code == 422                       # a reason is required
    assert act(client, hrbp, pid, "return", comment="Fix the mission").json()["status"] == "Draft"
    assert [x["status"] for x in tasks(client, hr, pid) if x["step"].startswith("بررسی HRBP")] == ["returned"]
    assert not any(x["status"] == "pending" for x in tasks(client, hr, pid))         # everything else was cancelled
    # editing + resubmitting: the manager's approval (before the returning step) is carried over
    v = client.get(f"/api/profiles/{pid}", headers=hr).json()["version"]
    client.put(f"/api/profiles/{pid}", json={"mission": "Better mission", "base_version": v}, headers=hr)
    assert act(client, hr, pid, "submit").json()["status"] == "In Approval"
    cur = client.get("/api/workflow-requests", params={"profile_id": pid}, headers=hr).json()[0]
    assert [(x["status"], x["comment"][:12]) for x in cur["tasks"] if x["step"].startswith("بررسی مدیر")] == [("approved", "carried over")]
    assert {x["assignee_role"] for x in cur["tasks"] if x["status"] == "pending"} == {"hrbp", "hr"}
    # an outright rejection ends the request
    assert act(client, hrbp, pid, "reject", comment="Not needed").json()["status"] == "Draft"
    assert client.get("/api/workflow-requests", params={"profile_id": pid}, headers=hr).json()[0]["status"] == "rejected"
    # editing while a request is open withdraws it
    act(client, hr, pid, "submit")
    v = client.get(f"/api/profiles/{pid}", headers=hr).json()["version"]
    client.put(f"/api/profiles/{pid}", json={"mission": "Edited during approval", "base_version": v}, headers=hr)
    assert status(client, hr, pid) == "Draft" and client.get("/api/workflow-requests", params={"profile_id": pid}, headers=hr).json()[0]["status"] == "cancelled"
    assert act(client, hr, pid, "submit").status_code == 200 and act(client, hr, pid, "withdraw").json()["status"] == "Draft"


def test_quorum_conditions_user_steps_and_delegation(client, users):
    admin, hr, oa = users["admin"], users["hr"], users["oa"]
    a, b, c = (mkuser(client, admin, n, "manager") for n in ("q_a", "q_b", "q_c"))
    defn = {"steps": [
        {"key": "panel", "name": "Panel", "approvers": {"type": "users", "users": ["q_a", "q_b", "q_c"]}, "rule": "quorum", "quorum": 2},
        {"key": "senior", "name": "Only grade 4", "condition": {"grades": ["4"]}, "approvers": {"type": "role", "role": "hr"}, "rule": "any"},
        {"key": "final", "name": "Final", "approvers": {"type": "role", "role": "oa"}, "rule": "any", "final": True}],
        "options": {"allow_author_approval": False, "resubmit": "all", "require_signature_on_final": True}}
    created = client.post("/api/workflows", json={"name": "Quorum", "definition": defn}, headers=admin).json()
    assert client.post(f"/api/workflows/{created['id']}/activate", headers=admin).status_code == 200
    assert client.put("/api/workflows-engine", json={"engine": "definitions", "return_in_flight_to_draft": True}, headers=admin).status_code == 200
    try:
        p = new_profile(client, hr, "Engine Quorum Role", grade_code="3")
        pid = p["id"]
        act(client, hr, pid, "submit")
        assert len(tasks(client, hr, pid)) == 3
        assert act(client, users["manager"], pid, "approve").status_code == 403           # not on the panel
        assert act(client, a, pid, "approve").status_code == 200
        assert act(client, a, pid, "approve").status_code in (403, 409)                   # one decision per person per step
        # q_b is away: q_c covers by delegation (a delegation must name an active user and valid dates)
        assert client.post("/api/delegations", json={"to_user": "nobody-here"}, headers=b).status_code == 422
        assert client.post("/api/delegations", json={"to_user": "q_c", "start_date": "2030-02-01", "end_date": "2030-01-01"}, headers=b).status_code == 422
        d = client.post("/api/delegations", json={"to_user": "q_c"}, headers=b).json()
        assert client.get("/api/workflow-tasks", headers=c).json()                         # c sees the panel task (own seat)
        assert act(client, c, pid, "approve").status_code == 200                           # quorum of 2 reached
        assert not any(x["status"] == "pending" and x["step"] == "Panel" for x in tasks(client, hr, pid))   # the third seat was released
        assert [x["step"] for x in tasks(client, hr, pid) if x["status"] == "pending"] == ["Final"]        # grade 3: the 'senior' step does not apply
        assert client.get("/api/workflow-requests", params={"profile_id": pid}, headers=hr).json()[0]["tasks"]
        assert client.delete(f"/api/delegations/{d['id']}", headers=users["employee"]).status_code == 204 and client.get("/api/delegations", headers=b).json()
        assert client.delete(f"/api/delegations/{d['id']}", headers=b).status_code == 204
        assert act(client, oa, pid, "approve", password=PASSWORD).json()["status"] == "Published"
        # grade 4 does get the conditional step
        q = new_profile(client, hr, "Engine Grade Four", grade_code="4")
        act(client, hr, q["id"], "submit"), act(client, a, q["id"], "approve"), act(client, b, q["id"], "approve")
        assert [x["step"] for x in tasks(client, hr, q["id"]) if x["status"] == "pending"] == ["Only grade 4"]
    finally:
        client.put("/api/workflows-engine", json={"engine": "linear"}, headers=admin)


def test_open_requests_keep_their_workflow_version_deadlines_remind_and_escalate_once(client, users):
    from app.database import SessionLocal

    admin, hr, oa, mgr = users["admin"], users["hr"], users["oa"], users["manager"]
    v1 = {"steps": [{"key": "m", "name": "Manager v1", "approvers": {"type": "role", "role": "manager"}, "rule": "any", "due_days": 2, "remind_days": 1, "escalate_to": "oa"},
                    {"key": "final", "name": "Final", "approvers": {"type": "role", "role": "oa"}, "rule": "any", "final": True}], "options": {"resubmit": "all"}}
    d1 = client.post("/api/workflows", json={"name": "Versioned", "definition": v1}, headers=admin).json()
    client.post(f"/api/workflows/{d1['id']}/activate", headers=admin)
    client.put("/api/workflows-engine", json={"engine": "definitions", "return_in_flight_to_draft": True}, headers=admin)
    try:
        p = new_profile(client, hr, "Engine Versioned Role")
        act(client, hr, p["id"], "submit")
        v2 = copy.deepcopy(v1)
        v2["steps"][0].update(name="Manager v2", approvers={"type": "role", "role": "hr"})
        d2 = client.post("/api/workflows", json={"name": "Versioned", "definition": v2}, headers=admin).json()
        assert client.post(f"/api/workflows/{d2['id']}/activate", headers=admin).status_code == 200
        req = client.get("/api/workflow-requests", params={"profile_id": p["id"]}, headers=hr).json()[0]
        assert req["workflow"] == "Versioned v1"                                           # the open request is bound to v1
        assert act(client, mgr, p["id"], "approve").status_code == 200                      # ...so the manager (not hr) still decides it
        other = new_profile(client, hr, "Engine Versioned Two")
        act(client, hr, other["id"], "submit")
        assert client.get("/api/workflow-requests", params={"profile_id": other["id"]}, headers=hr).json()[0]["workflow"] == "Versioned v2"
        # deadlines: reminder inside the window, escalation after it - each exactly once
        third = new_profile(client, hr, "Engine Deadline Role")
        client.post(f"/api/workflows/{d1['id']}/activate", headers=admin)
        act(client, hr, third["id"], "submit")
        with SessionLocal() as db:
            for t in db.query(models.WorkflowTask).filter_by(status="pending", step_key="m").all():
                if t.request.profile_id == third["id"]:
                    t.due_at = models.utcnow() + timedelta(hours=10)                      # within the 1-day reminder window
            db.commit()
        first = client.post("/api/workflows-deadlines", headers=admin).json()
        assert first["reminded"] >= 1 and first["escalated"] == 0
        assert client.post("/api/workflows-deadlines", headers=admin).json()["reminded"] == 0     # idempotent
        with SessionLocal() as db:
            for t in db.query(models.WorkflowTask).filter_by(status="pending", step_key="m").all():
                if t.request.profile_id == third["id"]:
                    t.due_at = models.utcnow() - timedelta(hours=1)
            db.commit()
        esc = client.post("/api/workflows-deadlines", headers=admin).json()
        assert esc["escalated"] >= 1 and client.post("/api/workflows-deadlines", headers=admin).json()["escalated"] == 0
        assert any("Overdue" in n["message"] for n in client.get("/api/notifications", headers=oa).json())
    finally:
        client.put("/api/workflows-engine", json={"engine": "linear"}, headers=admin)
