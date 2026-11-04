"""Concurrent editing: three-way merge, conflicts, stale workflow actions, presence."""
from conftest import PASSWORD, _login, new_profile


def second_hr(client, users):
    r = client.post("/api/users", json={"username": "hr2", "full_name": "Second HR", "role": "hr", "password": PASSWORD}, headers=users["admin"])
    assert r.status_code in (201, 409), r.text
    return _login(client, "hr2")


def put(client, who, pid, **body):
    return client.put(f"/api/profiles/{pid}", json=body, headers=who)


def test_edits_to_different_fields_are_merged(client, users):
    a, b = users["hr"], second_hr(client, users)
    p = new_profile(client, a, "Concurrent Merge Role")
    base = p["version"]
    # both open the profile at the same version; A saves first
    assert put(client, a, p["id"], mission="Mission by A", base_version=base).status_code == 200
    r = put(client, b, p["id"], context="Context by B", base_version=base)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["mission"] == "Mission by A" and out["context"] == "Context by B"      # nobody's work was lost
    assert out["merge_info"]["changed_by"] == ["hr1"] and "mission" in out["merge_info"]["their_fields"]
    versions = client.get(f"/api/profiles/{p['id']}/versions", headers=a).json()
    assert "merged with changes by hr1" in versions[0]["change_note"]


def test_same_field_edited_differently_is_a_conflict_the_user_resolves(client, users):
    a, b = users["hr"], second_hr(client, users)
    p = new_profile(client, a, "Concurrent Conflict Role")
    base = p["version"]
    put(client, a, p["id"], mission="Mission by A", context="Context by A", base_version=base)
    r = put(client, b, p["id"], mission="Mission by B", purpose_dummy="ignored", base_version=base)
    assert r.status_code == 409
    d = r.json()["detail"]
    assert d["code"] == "conflict" and d["changed_by"] == ["hr1"]
    assert [c["path"] for c in d["conflicts"]] == ["mission"]
    c = d["conflicts"][0]
    assert c["theirs"] == "Mission by A" and c["mine"] == "Mission by B"
    assert d["merged"]["context"] == "Context by A"                                    # non-conflicting changes are already merged
    assert client.get(f"/api/profiles/{p['id']}", headers=a).json()["mission"] == "Mission by A"   # nothing was saved yet
    # B chooses their own text and re-submits against the current version
    ok = put(client, b, p["id"], **{**d["merged"], "mission": "Mission by B"}, base_version=d["current_version"])
    assert ok.status_code == 200 and ok.json()["mission"] == "Mission by B" and ok.json()["context"] == "Context by A"


def test_list_fields_merge_added_and_removed_items(client, users):
    a, b = users["hr"], second_hr(client, users)
    p = new_profile(client, a, "Concurrent List Role", responsibilities=[{"text": "Keep"}, {"text": "Drop"}])
    base = p["version"]
    first = [{"text": "Keep"}, {"text": "Added by A"}]                                 # A removes 'Drop', adds one
    assert put(client, a, p["id"], responsibilities=first, base_version=base).status_code == 200
    r = put(client, b, p["id"], responsibilities=[{"text": "Keep"}, {"text": "Drop"}, {"text": "Added by B"}], base_version=base)
    assert r.status_code == 200, r.text
    texts = [x["text"] for x in r.json()["responsibilities"]]
    assert texts == ["Keep", "Added by A", "Added by B"]


def test_editing_the_same_list_item_differently_conflicts(client, users):
    a, b = users["hr"], second_hr(client, users)
    p = new_profile(client, a, "Concurrent Item Role", responsibilities=[{"text": "Original"}])
    base = p["version"]
    assert put(client, a, p["id"], responsibilities=[{"text": "Edited by A"}], base_version=base).status_code == 200
    r = put(client, b, p["id"], responsibilities=[{"text": "Edited by B"}], base_version=base)
    assert r.status_code == 409 and r.json()["detail"]["conflicts"][0]["path"] == "responsibilities"


def test_identical_edits_and_unknown_base_versions(client, users):
    a, b = users["hr"], second_hr(client, users)
    p = new_profile(client, a, "Concurrent Same Role")
    base = p["version"]
    put(client, a, p["id"], mission="Same text", base_version=base)
    assert put(client, b, p["id"], mission="Same text", base_version=base).status_code == 200   # both wanted the same thing
    stale = put(client, b, p["id"], mission="x", base_version=0)
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "stale"
    assert put(client, b, p["id"], mission="Last writer wins without base_version").status_code == 200  # legacy / API clients


def test_workflow_action_on_a_state_someone_else_already_changed(client, users):
    hr, mgr, oa = users["hr"], users["manager"], users["oa"]
    p = new_profile(client, hr, "Concurrent Workflow Role")
    wf = lambda who, **kw: client.post(f"/api/profiles/{p['id']}/workflow", json=kw, headers=who)
    assert wf(hr, action="submit", expected_status="Draft").status_code == 200
    assert wf(mgr, action="approve", expected_status="Under Review").json()["status"] == "HR Review"
    late = wf(oa, action="approve", expected_status="Under Review")                    # a second approver clicked on stale screen
    assert late.status_code == 409 and late.json()["detail"]["code"] == "stale_status"
    assert client.get(f"/api/profiles/{p['id']}", headers=hr).json()["status"] == "HR Review"   # nothing advanced twice


def test_presence_shows_who_else_is_editing(client, users):
    a, b = users["hr"], second_hr(client, users)
    p = new_profile(client, a, "Presence Role")
    assert client.post(f"/api/profiles/{p['id']}/presence", headers=a).json() == {"editing": []}
    seen = client.post(f"/api/profiles/{p['id']}/presence", headers=b).json()
    assert [x["username"] for x in seen["editing"]] == ["hr1"]
    assert [x["username"] for x in client.get(f"/api/profiles/{p['id']}/presence", headers=a).json()["editing"]] == ["hr2"]
    assert client.post(f"/api/profiles/{p['id']}/presence", headers=users["employee"]).status_code == 403
