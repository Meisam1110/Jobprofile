from conftest import PASSWORD, new_profile, publish

FULL = {
    "grade_code": "3", "division": "Network", "department": "Planning", "job_family": "Network Planning", "role_family": "Network",
    "mission": "Plan the network.", "context": "Fast growth.",
    "responsibilities": [{"text": "Plan capacity", "pct_time": 60, "frequency": "weekly"}, {"text": "Report results", "pct_time": 40}],
    "kpis": [{"name": "Availability", "weight": 60}, {"name": "Delivery", "weight": 40}],
    "competencies": [{"name": "Capacity Planning", "comp_type": "Technical", "category": "Specialized Knowledge", "required_level": "Advanced"},
                     {"name": "Integrity", "comp_type": "Behavioral", "required_level": "Expected"}],
    "skills": [{"name": "Python", "requirement": "preferred", "level": 3}],
    "qualifications": [{"qual_type": "education", "text": "BSc Telecom"}],
    "learning": [{"item_type": "mandatory_course", "title": "Safety induction"}],
}


def test_create_full_profile_and_job_code(client, users):
    p = new_profile(client, users["hr"], "Capacity Planner", **FULL)
    assert p["job_code"].startswith("JP-N") and p["version"] == 1 and p["status"] == "Draft"
    assert len(p["responsibilities"]) == 2 and len(p["kpis"]) == 2 and len(p["profile_competencies"]) == 2
    assert p["grade"]["code"] == "3" and p["division"]["name"] == "Network" and p["learning_items"][0]["title"] == "Safety induction"
    q = new_profile(client, users["hr"], "Capacity Planner Two", division="Network")
    assert q["job_code"] != p["job_code"]  # generated codes never collide


def test_duplicate_title_blocked_unless_confirmed(client, users):
    new_profile(client, users["hr"], "Unique Title Alpha")
    r = client.post("/api/profiles", json={"job_title": "unique  title ALPHA"}, headers=users["hr"])
    assert r.status_code == 409 and r.json()["detail"]["duplicates"]
    ok = client.post("/api/profiles?allow_duplicate=true", json={"job_title": "unique title alpha"}, headers=users["hr"])
    assert ok.status_code == 201
    check = client.get("/api/profiles/check-title", params={"title": "Unique Title Alpha"}, headers=users["hr"]).json()
    assert len(check["exact"]) == 2


def test_job_code_must_be_unique(client, users):
    a = new_profile(client, users["hr"], "Code Holder", job_code="CUSTOM-1")
    assert a["job_code"] == "CUSTOM-1"
    r = client.post("/api/profiles", json={"job_title": "Code Thief", "job_code": "CUSTOM-1"}, headers=users["hr"])
    assert r.status_code == 409


def test_partial_update_keeps_other_lists(client, users):
    """Regression: a PUT with only one key used to wipe KPIs, competencies and qualifications."""
    p = new_profile(client, users["hr"], "Partial Update Role", **FULL)
    r = client.put(f"/api/profiles/{p['id']}", json={"responsibilities": [{"text": "Only this one"}]}, headers=users["hr"]).json()
    assert [x["text"] for x in r["responsibilities"]] == ["Only this one"]
    assert len(r["kpis"]) == 2 and len(r["profile_competencies"]) == 2 and len(r["qualifications"]) == 1 and len(r["learning_items"]) == 1
    assert r["mission"] == "Plan the network." and r["grade"]["code"] == "3" and r["division"]["name"] == "Network"
    r = client.put(f"/api/profiles/{p['id']}", json={"mission": "New mission"}, headers=users["hr"]).json()
    assert r["mission"] == "New mission" and len(r["responsibilities"]) == 1


def test_update_validation(client, users):
    p = new_profile(client, users["hr"], "Validate Me")
    assert client.put(f"/api/profiles/{p['id']}", json={"grade_code": "99"}, headers=users["hr"]).status_code == 422
    assert client.put(f"/api/profiles/{p['id']}", json={"skills": [{"name": "x", "level": 9}]}, headers=users["hr"]).status_code == 422
    assert client.put("/api/profiles/999999", json={"mission": "x"}, headers=users["hr"]).status_code == 404


def test_archive_sets_inactive_and_blocks_edits(client, users):
    """Regression: archiving through the workflow left is_active=True."""
    p = new_profile(client, users["hr"], "To Archive")
    r = client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "archive"}, headers=users["hr"]).json()
    assert r["status"] == "Archived" and r["is_active"] is False
    assert client.put(f"/api/profiles/{p['id']}", json={"mission": "x"}, headers=users["hr"]).status_code == 409
    listed = client.get("/api/profiles", params={"active": True, "q": "To Archive"}, headers=users["hr"]).json()
    assert listed["total"] == 0
    r = client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "restore"}, headers=users["hr"]).json()
    assert r["status"] == "Draft" and r["is_active"] is True


def test_versions_diff_and_restore(client, users):
    hr = users["hr"]
    p = new_profile(client, hr, "Versioned Role", **FULL)
    pid = p["id"]
    client.put(f"/api/profiles/{pid}", json={"mission": "Changed mission", "kpis": [{"name": "Availability", "weight": 100}], "change_note": "retune"}, headers=hr)
    versions = client.get(f"/api/profiles/{pid}/versions", headers=hr).json()
    assert [v["version_no"] for v in versions] == [2, 1] and versions[0]["change_note"] == "retune"
    diff = client.get(f"/api/profiles/{pid}/versions/1/diff/2", headers=hr).json()
    assert any(f["field"] == "mission" and f["b"] == "Changed mission" for f in diff["fields"])
    assert diff["lists"]["kpis"]["removed"] == ["Delivery"]
    restored = client.post(f"/api/profiles/{pid}/versions/1/restore", headers=hr).json()
    assert restored["mission"] == "Plan the network." and len(restored["kpis"]) == 2 and restored["version"] == 3
    assert client.get(f"/api/profiles/{pid}/versions/42", headers=hr).status_code == 404


def test_quality_gate_blocks_incomplete_submission(client, users):
    hr = users["hr"]
    empty = client.post("/api/profiles", json={"job_title": "Bare Minimum"}, headers=hr).json()
    check = client.get(f"/api/profiles/{empty['id']}/validate", headers=hr).json()
    assert not check["ok"] and "Mission is empty" in check["blocking"] and "No grade / level is assigned" in check["blocking"]
    r = client.post(f"/api/profiles/{empty['id']}/workflow", json={"action": "submit"}, headers=hr)
    assert r.status_code == 422 and r.json()["detail"]["issues"]
    skewed = new_profile(client, hr, "Skewed Weights", kpis=[{"name": "a", "weight": 30}], responsibilities=[{"text": "x", "pct_time": 50}])
    warnings = client.get(f"/api/profiles/{skewed['id']}/validate", headers=hr).json()["warnings"]
    assert any("KPI weights" in w for w in warnings) and any("time shares" in w for w in warnings)


def test_full_workflow_with_signature(client, users):
    hr, mgr, emp, admin, oa = users["hr"], users["manager"], users["employee"], users["admin"], users["oa"]
    p = new_profile(client, hr, "Workflow Role")
    pid = p["id"]
    wf = lambda who, action, **kw: client.post(f"/api/profiles/{pid}/workflow", json={"action": action, **kw}, headers=who)
    assert wf(emp, "submit").status_code == 403                  # employees cannot submit
    assert wf(hr, "approve").status_code == 400                  # not in review yet
    assert wf(hr, "submit").json()["status"] == "Under Review"
    assert wf(emp, "approve").status_code == 403                 # role gate
    assert wf(mgr, "approve").json()["status"] == "HR Review"    # manager can act at 'Under Review'
    assert wf(mgr, "approve").status_code == 403                 # HR Review needs hr
    assert wf(hr, "reject").status_code == 422                   # a reason is mandatory
    assert wf(hr, "approve").json()["status"] == "Business Review"
    assert wf(mgr, "approve").json()["status"] == "Organization Design Review"
    assert wf(hr, "approve").json()["status"] == "Compensation Review"
    assert wf(hr, "approve").json()["status"] == "Executive Approval"
    assert wf(hr, "approve").status_code == 403                  # the final approval is reserved for the OA specialist
    assert wf(admin, "approve", password=PASSWORD).status_code == 403   # ...even an administrator cannot publish
    assert wf(oa, "approve").status_code == 403                  # publishing requires a signature...
    assert wf(oa, "approve", password="wrong-password").status_code == 403
    done = wf(oa, "approve", password=PASSWORD, comment="Approved by the OA specialist").json()
    assert done["status"] == "Published" and done["approved_date"] and done["next_review_date"]
    events = client.get(f"/api/profiles/{pid}/workflow", headers=hr).json()
    signed = [e for e in events if e["signature"]]
    assert signed and len(signed[0]["signature"]) == 64 and signed[0]["actor"] == "oa1" and signed[0]["actor_role"] == "oa"
    assert wf(hr, "submit").status_code == 400                   # cannot resubmit a published profile


def test_reject_returns_to_draft_and_notifies_author(client, users):
    hr, mgr = users["hr"], users["manager"]
    p = new_profile(client, hr, "Rejected Role")
    client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "submit"}, headers=hr)
    r = client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "reject", "comment": "Mission is too vague"}, headers=mgr).json()
    assert r["status"] == "Draft"
    notes = client.get("/api/notifications", headers=hr).json()
    assert any(n["notif_type"] == "profile_rejected" and "too vague" in n["message"] for n in notes)
    assert any(n["notif_type"] == "manager_review" for n in client.get("/api/notifications", headers=mgr).json())


def test_editing_published_profile_requires_reapproval(client, users):
    hr, admin = users["hr"], users["admin"]
    p = new_profile(client, hr, "Published Then Edited")
    publish(client, admin, p["id"])
    assert client.get(f"/api/profiles/{p['id']}", headers=hr).json()["status"] == "Published"
    minor = client.put(f"/api/profiles/{p['id']}", json={"context": "typo fix", "reapproval": False}, headers=hr).json()
    assert minor["status"] == "Published"
    major = client.put(f"/api/profiles/{p['id']}", json={"mission": "Different scope"}, headers=hr).json()
    assert major["status"] == "Draft"
    events = client.get(f"/api/profiles/{p['id']}/workflow", headers=hr).json()
    assert any("re-approval required" in e["comment"] for e in events)


def test_grade_and_competency_change_notifications(client, users):
    hr, admin = users["hr"], users["admin"]
    p = new_profile(client, hr, "Notify On Change", **FULL)
    client.put(f"/api/profiles/{p['id']}", json={"grade_code": "4"}, headers=hr)
    client.put(f"/api/profiles/{p['id']}", json={"competencies": [{"name": "Brand New Skill", "comp_type": "Technical"}]}, headers=hr)
    kinds = {n["notif_type"] for n in client.get("/api/notifications", headers=admin).json()}
    assert {"grade_changed", "competency_changed"} <= kinds


def test_force_publish_is_reserved_for_the_final_approver(client, users):
    p = new_profile(client, users["hr"], "Force Published")
    wf = lambda who, **kw: client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "force_publish", **kw}, headers=who)
    assert wf(users["hr"], comment="x", password=PASSWORD).status_code == 403
    assert wf(users["admin"], comment="Urgent", password=PASSWORD).status_code == 403   # admin is not the final approver
    assert wf(users["oa"], password=PASSWORD).status_code == 422                       # a reason is mandatory
    assert wf(users["oa"], comment="Urgent", password=PASSWORD).json()["status"] == "Published"


def test_workflow_options_reflect_role(client, users):
    p = new_profile(client, users["hr"], "Options Role")
    opts = lambda who: {a["action"] for a in client.get(f"/api/profiles/{p['id']}/workflow/options", headers=who).json()["actions"]}
    assert "submit" in opts(users["hr"]) and "archive" in opts(users["hr"])
    assert client.get(f"/api/profiles/{p['id']}/workflow/options", headers=users["employee"]).status_code == 403   # a draft is invisible to employees


def test_bulk_actions(client, users):
    hr = users["hr"]
    ids = [new_profile(client, hr, f"Bulk Role {i}")["id"] for i in range(3)]
    assert client.post("/api/profiles/bulk", json={"ids": ids, "action": "set_grade", "value": "2H"}, headers=hr).json() == {"updated": 3}
    assert {client.get(f"/api/profiles/{i}", headers=hr).json()["grade"]["code"] for i in ids} == {"2H"}
    client.post("/api/profiles/bulk", json={"ids": ids, "action": "set_template"}, headers=hr)
    assert client.get("/api/profiles", params={"template": True, "q": "Bulk Role"}, headers=hr).json()["total"] == 3
    client.post("/api/profiles/bulk", json={"ids": ids[:2], "action": "archive"}, headers=hr)
    assert client.get("/api/profiles", params={"active": True, "q": "Bulk Role"}, headers=hr).json()["total"] == 1
    assert client.post("/api/profiles/bulk", json={"ids": ids, "action": "explode"}, headers=hr).status_code == 422
    assert client.post("/api/profiles/bulk", json={"ids": [], "action": "archive"}, headers=hr).status_code == 422
    assert client.post("/api/profiles/bulk", json={"ids": ids, "action": "archive"}, headers=users["manager"]).status_code == 403


def test_duplicate_as_template(client, users):
    hr = users["hr"]
    p = new_profile(client, hr, "Template Source", **FULL)
    clone = client.post(f"/api/profiles/{p['id']}/duplicate", headers=hr).json()
    assert clone["job_title"] == "Template Source (Copy)" and clone["status"] == "Draft" and clone["job_code"] != p["job_code"]
    assert len(clone["responsibilities"]) == 2 and len(clone["kpis"]) == 2 and clone["version"] == 1


def test_career_path_edges(client, users):
    hr = users["hr"]
    a, b = new_profile(client, hr, "Step One"), new_profile(client, hr, "Step Two")
    assert client.post(f"/api/profiles/{a['id']}/career-path", json={"to_profile_id": a["id"]}, headers=hr).status_code == 422
    assert client.post(f"/api/profiles/{a['id']}/career-path", json={"to_profile_id": b["id"], "readiness_level": "1-2 years"}, headers=hr).status_code == 201
    assert client.post(f"/api/profiles/{a['id']}/career-path", json={"to_profile_id": b["id"]}, headers=hr).status_code == 409
    edges = client.get(f"/api/profiles/{a['id']}/career-path", headers=hr).json()
    assert edges[0]["title"] == "Step Two" and edges[0]["direction"] == "outgoing" and edges[0]["auto"] is False
    assert client.get(f"/api/profiles/{b['id']}/career-path", headers=hr).json()[0]["direction"] == "incoming"
    assert client.delete(f"/api/profiles/career-path/{edges[0]['id']}", headers=hr).status_code == 204


def test_translations(client, users):
    hr = users["hr"]
    p = new_profile(client, hr, "Translated Role")
    assert client.put(f"/api/profiles/{p['id']}/translations/en", json={"fields": {"mission": "x"}}, headers=hr).status_code == 422
    r = client.put(f"/api/profiles/{p['id']}/translations/fa", json={"fields": {"job_title": "نقش ترجمه‌شده", "mission": "ماموریت", "bogus": "ignored"}}, headers=hr)
    assert r.status_code == 200 and "bogus" not in r.json()["fields"]
    assert client.get(f"/api/profiles/{p['id']}", headers=hr).json()["languages"] == ["fa"]
    auto = client.post(f"/api/profiles/{p['id']}/translations/de/auto", headers=hr).json()   # without an API key: clearly marked mock drafts
    assert auto["provider"] == "mock" and "job_title" in auto["applied"] or auto["proposals"]
    assert client.delete(f"/api/profiles/{p['id']}/translations/fa", headers=hr).status_code == 204


def _employee_holding(client, users, profile, tag):
    """A signed-in employee who holds a position whose job is `profile` (through an assignment)."""
    from conftest import PASSWORD, _login

    hr, admin = users["hr"], users["admin"]
    e = client.post("/api/employees", json={"employee_no": f"{tag}-E", "full_name": f"{tag} employee", "job_title": "x"}, headers=hr).json()
    pos = client.post("/api/positions", json={"position_code": f"{tag}-P", "title": "x", "profile_id": profile["id"]}, headers=hr).json()
    assert client.post("/api/assignments", json={"employee_id": e["id"], "position_id": pos["id"]}, headers=hr).status_code == 201
    assert client.post("/api/users", json={"username": f"{tag}_user", "full_name": f"{tag} user", "role": "employee", "password": PASSWORD, "employee_id": e["id"]}, headers=admin).status_code == 201
    return _login(client, f"{tag}_user")


def test_change_requests_flow(client, users):
    hr, admin = users["hr"], users["admin"]
    p = new_profile(client, hr, "Suggested Changes")
    emp = _employee_holding(client, users, p, "cr")
    # a draft is invisible: nobody without draft access can even suggest changes to it until it is published
    assert client.post(f"/api/profiles/{p['id']}/change-requests", json={"section": "Experience", "proposed_text": "x"}, headers=emp).status_code == 404
    publish(client, admin, p["id"])
    r = client.post(f"/api/profiles/{p['id']}/change-requests", json={"section": "Experience", "proposed_text": "Require 5 years", "rationale": "market"}, headers=emp)
    assert r.status_code == 201 and r.json()["status"] == "open"
    assert any(n["notif_type"] == "employee_request" for n in client.get("/api/notifications", headers=hr).json())
    assert client.get("/api/change-requests", headers=emp).status_code == 403
    open_list = client.get("/api/change-requests", params={"status": "open"}, headers=hr).json()
    rid = next(x["id"] for x in open_list if x["profile_id"] == p["id"])
    assert client.post(f"/api/change-requests/{rid}/resolve", json={"status": "maybe"}, headers=hr).status_code == 422
    done = client.post(f"/api/change-requests/{rid}/resolve", json={"status": "accepted", "note": "Will do"}, headers=hr).json()
    assert done["status"] == "accepted" and done["resolved_by"] == "hr1"
    assert client.post(f"/api/change-requests/{rid}/resolve", json={"status": "rejected"}, headers=hr).status_code == 409
    assert any(n["notif_type"] == "change_resolved" for n in client.get("/api/notifications", headers=emp).json())
    assert client.post(f"/api/profiles/{p['id']}/change-requests", json={"proposed_text": ""}, headers=emp).status_code == 422


def test_snapshots_record_the_saved_grade_not_a_stale_one(client, users):
    """Regression: snapshots/diffs used the previous grade after a grade change."""
    hr = users["hr"]
    p = new_profile(client, hr, "Snapshot Grade", division="Ops")
    client.put(f"/api/profiles/{p['id']}", json={"grade_code": "4", "division": "Finance"}, headers=hr)
    snap = client.get(f"/api/profiles/{p['id']}/versions/2", headers=hr).json()["snapshot"]
    assert snap["grade_code"] == "4" and snap["division"] == "Finance"
    diff = client.get(f"/api/profiles/{p['id']}/versions/1/diff/2", headers=hr).json()
    assert {f["field"] for f in diff["fields"]} >= {"grade_code", "division"}


def test_job_evaluation(client, users):
    hr = users["hr"]
    p = new_profile(client, hr, "Evaluated Role")
    r = client.put(f"/api/profiles/{p['id']}/evaluation", json={"scores": {"knowhow": 4, "problem_solving": 4, "accountability": 4}}, headers=hr).json()
    assert r["weighted"] == 4.0 and r["suggested_grade"] == "4"
    assert client.put(f"/api/profiles/{p['id']}/evaluation", json={"scores": {"knowhow": 4}}, headers=hr).status_code == 422
    assert client.put(f"/api/profiles/{p['id']}/evaluation", json={"scores": {"knowhow": 9, "problem_solving": 1, "accountability": 1}}, headers=hr).status_code == 422
    assert client.get(f"/api/profiles/{p['id']}/evaluation", headers=hr).json()["evaluation"]["suggested_grade"] == "4"


def test_custom_fields_validation_and_required(client, users):
    admin, hr = users["admin"], users["hr"]
    assert client.post("/api/admin/custom-fields", json={"label": "Cost Centre", "field_type": "text", "required": True}, headers=users["hr"]).status_code == 403
    client.post("/api/admin/custom-fields", json={"label": "Cost Centre", "field_type": "text", "required": True}, headers=admin)
    client.post("/api/admin/custom-fields", json={"label": "Remote Days", "field_type": "number"}, headers=admin)
    client.post("/api/admin/custom-fields", json={"label": "Risk Class", "field_type": "select", "options": ["Low", "High"]}, headers=admin)
    assert client.post("/api/admin/custom-fields", json={"label": "Cost Centre"}, headers=admin).status_code == 409
    assert client.post("/api/admin/custom-fields", json={"label": "Bad", "field_type": "select"}, headers=admin).status_code == 422
    p = new_profile(client, hr, "Custom Field Role", custom_fields={"remote_days": "3"})
    assert p["custom_fields"]["remote_days"] == 3.0
    assert client.post("/api/profiles", json={"job_title": "Bad Select", "custom_fields": {"risk_class": "Medium"}}, headers=hr).status_code == 422
    gate = client.get(f"/api/profiles/{p['id']}/validate", headers=hr).json()
    assert any("Cost Centre" in b for b in gate["blocking"])  # required field blocks submission
    client.put(f"/api/profiles/{p['id']}", json={"custom_fields": {"cost_centre": "CC-100"}}, headers=hr)
    assert client.get(f"/api/profiles/{p['id']}/validate", headers=hr).json()["ok"] is True
    for field in client.get("/api/taxonomy", headers=hr).json()["custom_fields"]:  # leave no required field behind for other tests
        assert client.delete(f"/api/admin/custom-fields/{field['id']}", headers=admin).status_code == 204
    assert client.get("/api/taxonomy", headers=hr).json()["custom_fields"] == []


def test_listing_filters_sorting_and_escape(client, users):
    hr = users["hr"]
    new_profile(client, hr, "Percent 100% Role")
    new_profile(client, hr, "Underscore_Role")
    assert client.get("/api/profiles", params={"q": "100%"}, headers=hr).json()["total"] == 1   # % is literal, not a wildcard
    assert client.get("/api/profiles", params={"q": "Underscore_"}, headers=hr).json()["total"] == 1
    assert client.get("/api/profiles", params={"q": "x_nothing"}, headers=hr).json()["total"] == 0
    page = client.get("/api/profiles", params={"sort": "job_title", "desc": True, "page_size": 3}, headers=hr).json()
    titles = [i["job_title"] for i in page["items"]]
    assert titles == sorted(titles, reverse=True) and page["page_size"] == 3
    assert client.get("/api/profiles", params={"page_size": 1000}, headers=hr).status_code == 422


def test_final_approver_is_configurable_and_listed_in_options(client, users):
    admin, hr, oa = users["admin"], users["hr"], users["oa"]
    cfg = client.get("/api/admin/workflow", headers=admin).json()
    assert cfg["final_approval_role"] == "oa" and cfg["final_approval_strict"] is True
    p = new_profile(client, hr, "Final Approver Role")
    client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "submit"}, headers=oa)
    # walk to the last stage as OA
    for _ in range(10):
        if client.get(f"/api/profiles/{p['id']}", headers=hr).json()["status"] == "Executive Approval":
            break
        client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "approve"}, headers=oa)
    opts = lambda who: client.get(f"/api/profiles/{p['id']}/workflow/options", headers=who).json()
    assert [a["action"] for a in opts(users["admin"])["actions"] if a["action"] in ("approve", "reject")] == []
    assert {a["action"] for a in opts(oa)["actions"]} >= {"approve", "reject"}
    assert opts(oa)["final_approval_role"] == "oa"
    inbox = lambda who: [t["id"] for t in client.get("/api/tasks", headers=who).json()["awaiting_my_action"]]
    assert p["id"] in inbox(oa) and p["id"] not in inbox(users["admin"]) and p["id"] not in inbox(hr)
    assert any(n["notif_type"] == "approval_pending" for n in client.get("/api/notifications", headers=oa).json())

    # an organisation without an OA specialist can hand the final approval to HR (non-strict = HR and above)
    bad = {**cfg, "final_approval_role": "employee"}
    assert client.put("/api/admin/workflow", json=bad, headers=admin).status_code == 422
    assert client.put("/api/admin/workflow", json={**cfg, "final_approval_role": "hr", "final_approval_strict": False}, headers=admin).status_code == 200
    assert client.post(f"/api/profiles/{p['id']}/workflow", json={"action": "approve", "password": PASSWORD}, headers=users["admin"]).json()["status"] == "Published"
    client.put("/api/admin/workflow", json=cfg, headers=admin)  # restore
