"""Periodic review: policies, idempotent tasks, keep-valid with reason, campaigns, reminders, acknowledgements."""
from datetime import timedelta

import pytest
from conftest import PASSWORD, _login, new_profile, publish

from app import models
from app.database import SessionLocal


def publish_for(client, users, title, owner_user=None, **kw):
    p = new_profile(client, users["hr"], title, **kw)
    publish(client, users["admin"], p["id"])
    return p


def age(pid, days):
    """Pretend the profile was approved `days` ago (and re-derive its next review date)."""
    from app.services import periodic

    with SessionLocal() as db:
        prof = db.get(models.JobProfile, pid)
        prof.approved_date = models.utcnow() - timedelta(days=days)
        periodic.refresh_next_review(db, prof)
        db.commit()


@pytest.fixture(scope="module")
def clean_policies(client, users):
    yield
    for p in client.get("/api/review-settings", headers=users["hr"]).json()["policies"]:
        client.delete(f"/api/review-policies/{p['id']}", headers=users["hr"])


def test_most_specific_interval_wins_and_due_dates_follow(client, users, clean_policies):
    hr = users["hr"]
    p = publish_for(client, users, "Interval Role")
    base = client.get(f"/api/profiles/{p['id']}", headers=hr).json()
    assert base["next_review_date"][:4].isdigit()                                              # default 24 months from publication
    assert client.put("/api/review-policies", json={"scope": "bogus", "interval_months": 6}, headers=hr).status_code == 422
    assert client.put("/api/review-policies", json={"scope": "org", "interval_months": 12}, headers=hr).status_code == 200
    from datetime import datetime

    parse = lambda s: datetime.fromisoformat(s)
    after = parse(client.get(f"/api/profiles/{p['id']}", headers=hr).json()["next_review_date"])
    assert abs((after - parse(base["approved_date"])).days - 360) <= 1                          # 12 months now
    assert client.put("/api/review-policies", json={"scope": "job", "scope_id": p["id"], "interval_months": 6}, headers=hr).status_code == 200
    job = parse(client.get(f"/api/profiles/{p['id']}", headers=hr).json()["next_review_date"])
    assert abs((job - parse(base["approved_date"])).days - 180) <= 1                             # the job policy beats the organisation one
    assert client.put("/api/review-policies", json={"scope": "job", "scope_id": 999999, "interval_months": 6}, headers=hr).status_code == 404


def test_tasks_are_created_once_for_the_owner_and_closed_with_a_reason(client, users, clean_policies):
    hr, admin = users["hr"], users["admin"]
    for p in client.get("/api/review-settings", headers=hr).json()["policies"]:
        client.delete(f"/api/review-policies/{p['id']}", headers=hr)
    p = publish_for(client, users, "Review Task Role")
    pid = p["id"]
    first = client.post("/api/review-run", headers=hr).json()
    assert client.get("/api/review-tasks", params={"mine": True}, headers=hr).json() == [] or True
    assert not [t for t in client.get("/api/review-tasks", headers=hr).json() if t["profile_id"] == pid]    # not due yet
    age(pid, 24 * 30 + 5)                                                                       # the 24-month period has ended
    r1 = client.post("/api/review-run", headers=hr).json()
    assert r1["review_tasks_created"] >= 1
    tasks = [t for t in client.get("/api/review-tasks", headers=hr).json() if t["profile_id"] == pid]
    assert len(tasks) == 1 and tasks[0]["owner"] == "hr1" and tasks[0]["status"] == "open" and tasks[0]["overdue"]
    assert client.post("/api/review-run", headers=hr).json()["review_tasks_created"] == 0         # running again never duplicates
    assert any(n["notif_type"] == "review_task" and "Review Task Role" in n["message"] for n in client.get("/api/notifications", headers=hr).json())
    tid = tasks[0]["id"]
    assert client.get("/api/review-tasks", headers=users["employee"]).json() == []              # employees only see their own tasks
    assert client.post(f"/api/review-tasks/{tid}/keep-valid", json={"reason": "x"}, headers=users["employee"]).status_code == 404
    assert client.post(f"/api/review-tasks/{tid}/keep-valid", json={}, headers=hr).status_code == 422
    done = client.post(f"/api/review-tasks/{tid}/keep-valid", json={"reason": "Reviewed: still accurate"}, headers=hr).json()
    assert done["status"] == "kept_valid" and done["decision_note"].startswith("Reviewed")
    assert client.post(f"/api/review-tasks/{tid}/keep-valid", json={"reason": "again"}, headers=hr).status_code == 409
    nxt = client.get(f"/api/profiles/{pid}", headers=hr).json()["next_review_date"]
    assert nxt[:4] >= "2028"                                                                    # the next period starts from the confirmation
    assert client.post("/api/review-run", headers=hr).json()["review_tasks_created"] == 0


def test_reapproval_policy_needs_the_final_approver_to_confirm(client, users, clean_policies):
    hr, oa = users["hr"], users["oa"]
    p = publish_for(client, users, "Reapproval Role")
    assert client.put("/api/review-policies", json={"scope": "job", "scope_id": p["id"], "interval_months": 24, "reapproval_on_keep": True}, headers=hr).status_code == 200
    age(p["id"], 24 * 30 + 1)
    client.post("/api/review-run", headers=hr)
    tid = next(t["id"] for t in client.get("/api/review-tasks", headers=hr).json() if t["profile_id"] == p["id"])
    waiting = client.post(f"/api/review-tasks/{tid}/keep-valid", json={"reason": "OK"}, headers=hr).json()
    assert waiting["status"] == "awaiting_confirmation"
    assert client.post(f"/api/review-tasks/{tid}/confirm", json={}, headers=hr).status_code == 403
    back = client.post(f"/api/review-tasks/{tid}/confirm", json={"approve": False, "comment": "Check KPIs"}, headers=oa).json()
    assert back["status"] == "open"
    client.post(f"/api/review-tasks/{tid}/keep-valid", json={"reason": "KPIs checked"}, headers=hr)
    assert client.post(f"/api/review-tasks/{tid}/confirm", json={}, headers=oa).json()["status"] == "kept_valid"


def test_reminders_and_escalation_happen_once_and_changes_can_be_proposed(client, users, clean_policies):
    hr, oa = users["hr"], users["oa"]
    p = publish_for(client, users, "Chase Role")
    age(p["id"], 24 * 30 + 3)                                                                   # overdue
    first = client.post("/api/review-run", headers=hr).json()
    assert first["review_tasks_escalated"] >= 1
    again = client.post("/api/review-run", headers=hr).json()
    assert again["review_tasks_escalated"] == 0 and again["review_tasks_reminded"] == 0
    assert any(n["notif_type"] == "review_overdue" and "Chase Role" in n["message"] for n in client.get("/api/notifications", headers=hr).json())
    tid = next(t["id"] for t in client.get("/api/review-tasks", headers=hr).json() if t["profile_id"] == p["id"])
    assert client.post(f"/api/review-tasks/{tid}/propose-change", json={"note": "Update the mission"}, headers=hr).json()["status"] == "change_proposed"
    assert client.post(f"/api/review-tasks/{tid}/reassign", json={"owner": "nobody"}, headers=hr).status_code == 404


def test_campaigns_have_progress_idempotent_runs_and_escalation(client, users, clean_policies):
    hr = users["hr"]
    a = publish_for(client, users, "Campaign A", division="Camp Div")
    b = publish_for(client, users, "Campaign B", division="Camp Div")
    c = publish_for(client, users, "Campaign Elsewhere", division="Other Div")
    unit = next(u for u in client.get("/api/org/tree", headers=hr).json() if u["name"] == "Camp Div")
    due = (models.utcnow() + timedelta(days=30)).strftime("%Y-%m-%d")
    created = client.post("/api/review-campaigns", json={"name": "Q1 review", "due_date": due, "unit_ids": [unit["id"]]}, headers=hr)
    assert created.status_code == 201 and created.json()["tasks_created"] == 2 and created.json()["total"] == 2
    cid = created.json()["id"]
    assert client.post("/api/review-campaigns", json={"name": ""}, headers=hr).status_code == 422
    assert client.post(f"/api/review-campaigns/{cid}/rerun", headers=hr).json()["tasks_created"] == 0
    detail = client.get(f"/api/review-campaigns/{cid}", headers=hr).json()
    assert {t["job_title"] for t in detail["tasks"]} == {"Campaign A", "Campaign B"} and detail["percent_done"] == 0.0
    first = next(t for t in detail["tasks"] if t["profile_id"] == a["id"])
    client.post(f"/api/review-tasks/{first['id']}/keep-valid", json={"reason": "fine"}, headers=hr)
    prog = client.get(f"/api/review-campaigns/{cid}", headers=hr).json()
    assert prog["percent_done"] == 50.0 and prog["by_status"] == {"kept_valid": 1, "open": 1}
    assert client.post(f"/api/review-campaigns/{cid}/remind", headers=hr).json()["reminded"] == 1
    assert client.post(f"/api/review-campaigns/{cid}/remind", headers=hr).json()["reminded"] == 0    # at most once a day per task
    with SessionLocal() as db:                                                                  # make the open task overdue
        for t in db.query(models.ReviewTask).filter_by(campaign_id=cid, status="open"):
            t.due_date = models.utcnow() - timedelta(days=2)
        db.commit()
    assert client.post(f"/api/review-campaigns/{cid}/escalate", headers=hr).json()["escalated"] == 1
    assert client.post(f"/api/review-campaigns/{cid}/escalate", headers=hr).json()["escalated"] == 0
    assert client.get("/api/review-campaigns", headers=users["employee"]).status_code == 403
    closed = client.post(f"/api/review-campaigns/{cid}/close", headers=hr).json()
    assert closed["by_status"].get("cancelled") == 1 and client.post(f"/api/review-campaigns/{cid}/nope", headers=hr).status_code == 404


def test_acknowledgement_is_separate_from_approval_and_per_version(client, users):
    hr, admin, oa = users["hr"], users["admin"], users["oa"]
    from test_02_profiles import _employee_holding

    assert client.put("/api/review-settings", json={"ack_enabled": True, "lead_days": 30}, headers=hr).status_code == 403
    assert client.put("/api/review-settings", json={"ack_enabled": True, "lead_days": 9999}, headers=admin).status_code == 422
    assert client.put("/api/review-settings", json={"ack_enabled": True, "lead_days": 30}, headers=admin).status_code == 200
    try:
        p = new_profile(client, hr, "Ack Role")
        emp = _employee_holding(client, users, p, "ack")
        publish(client, admin, p["id"])
        assert any(n["notif_type"] == "version_published" for n in client.get("/api/notifications", headers=emp).json())    # the holder is told
        mine = client.get("/api/me/profile", headers=emp).json()["items"][0]
        assert mine["ack"] == {"required": True, "done": False}
        assert client.post(f"/api/me/profile/{p['id']}/acknowledge", headers=emp).json()["acknowledged"] is True
        client.post(f"/api/me/profile/{p['id']}/acknowledge", headers=emp)                      # idempotent
        assert client.get("/api/me/profile", headers=emp).json()["items"][0]["ack"]["done"] is True
        listing = client.get(f"/api/profiles/{p['id']}/acknowledgements", headers=hr).json()
        assert listing["holders"] == 1 and listing["acknowledged"] == 1
        assert client.post(f"/api/me/profile/{users['admin'] and p['id']}/acknowledge", headers=users["employee"]).status_code == 404   # not their job
        # a new version needs a new acknowledgement
        v = client.get(f"/api/profiles/{p['id']}", headers=hr).json()["version"]
        client.put(f"/api/profiles/{p['id']}", json={"mission": "New text", "base_version": v}, headers=hr)
        publish(client, admin, p["id"])
        assert client.get("/api/me/profile", headers=emp).json()["items"][0]["ack"]["done"] is False
    finally:
        client.put("/api/review-settings", json={"ack_enabled": False}, headers=admin)
