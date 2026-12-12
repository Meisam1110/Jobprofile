"""Competency library: lifecycle, levels, templates, impact, selection into profiles."""
from conftest import new_profile

LEVELS = [{"level": "Basic", "definition_fa": "اجرا طبق الگو", "definition_en": "Runs analyses from a template", "indicators": [{"fa": "الگو را اجرا می‌کند", "en": "Runs the template"}]},
          {"level": "Advanced", "definition_fa": "طراحی روش", "definition_en": "Designs the method", "indicators": ["Explains data limits"]}]


def propose(client, hr, name="تحلیل آزمایشی", **kw):
    r = client.post("/api/library/competencies", json={"name": name, "name_fa": name, "name_en": kw.pop("name_en", "Test analysis"), "comp_type": "Technical",
                                                       "definition_fa": "تعریف", "definition_en": "Definition", "levels": LEVELS, **kw}, headers=hr)
    assert r.status_code == 201, r.text
    return r.json()


def activate(client, users, comp):
    assert client.post(f"/api/library/competencies/{comp['id']}/submit", headers=users["hr"]).json()["status"] == "in_review"
    assert client.post(f"/api/library/competencies/{comp['id']}/approve", headers=users["oa"]).json()["status"] == "active"


def test_maintenance_workflow_and_roles(client, users):
    hr, oa, emp = users["hr"], users["oa"], users["employee"]
    c = propose(client, hr, "تحلیل چرخهٔ عمر")
    assert c["status"] == "proposed" and c["code"].startswith("C-") and [l["level"] for l in c["levels"]] == ["Basic", "Advanced"]
    assert client.post("/api/library/competencies", json={"name": "تحلیل چرخهٔ عمر", "comp_type": "Technical"}, headers=hr).status_code == 409   # same name+type
    # employees only ever see active competencies
    assert c["id"] not in [x["id"] for x in client.get("/api/library/competencies", params={"status": "all"}, headers=emp).json()]
    assert client.get(f"/api/library/competencies/{c['id']}", headers=emp).status_code == 404
    assert client.post(f"/api/library/competencies/{c['id']}/approve", headers=oa).status_code == 409           # not submitted yet
    assert client.post(f"/api/library/competencies/{c['id']}/submit", headers=emp).status_code == 403
    assert client.post(f"/api/library/competencies/{c['id']}/submit", headers=hr).status_code == 200
    assert client.post(f"/api/library/competencies/{c['id']}/approve", headers=hr).status_code == 403          # review is for the OA specialist
    assert client.post(f"/api/library/competencies/{c['id']}/reject", json={}, headers=oa).status_code == 422   # a reason is mandatory
    assert client.post(f"/api/library/competencies/{c['id']}/reject", json={"comment": "Add indicators"}, headers=oa).json()["status"] == "proposed"
    activate(client, users, c)
    assert client.get(f"/api/library/competencies/{c['id']}", headers=emp).json()["levels"][0]["definition_fa"] == "اجرا طبق الگو"
    assert client.put(f"/api/library/competencies/{c['id']}", json={"definition_en": "Changed"}, headers=hr).status_code == 403   # active: approver only
    edited = client.put(f"/api/library/competencies/{c['id']}", json={"definition_en": "Changed"}, headers=oa).json()
    assert edited["version"] == 2 and edited["definition_en"] == "Changed"
    assert client.post("/api/library/competencies", json={"name": "x", "levels": [{"level": "Godlike"}]}, headers=hr).status_code == 422
    assert client.get("/api/library/competencies", params={"q": "چرخه"}, headers=emp).json()[0]["code"] == c["code"]


def test_selection_in_profiles_validates_codes_levels_and_keeps_history_when_retired(client, users):
    hr, oa = users["hr"], users["oa"]
    c = propose(client, hr, "شایستگی انتخابی")
    comp_row = lambda **kw: {"code": c["code"], "required_level": "Basic", "importance": "essential", "reason": "Needed for reporting", "responsibilities": [0], **kw}
    p = new_profile(client, hr, "Library Selection Role", competencies=[])
    put = lambda body: client.put(f"/api/profiles/{p['id']}", json={**body, "base_version": client.get(f"/api/profiles/{p['id']}", headers=hr).json()["version"]}, headers=hr)
    assert put({"competencies": [comp_row()]}).status_code == 422                       # proposed, not active yet
    activate(client, users, c)
    assert put({"competencies": [comp_row(required_level="Expert")]}).status_code == 422   # not a defined level
    assert put({"competencies": [{"code": "C-NOPE", "required_level": "Basic"}]}).status_code == 422
    ok = put({"responsibilities": [{"text": "Prepare reports"}], "competencies": [comp_row()]})
    assert ok.status_code == 200
    row = ok.json()["profile_competencies"][0]
    assert row["competency"]["code"] == c["code"] and row["reason"] == "Needed for reporting" and row["responsibility_refs"] == [0]
    # impact lists the profile; retiring does not change it
    imp = client.get(f"/api/library/competencies/{c['id']}/impact", headers=hr).json()
    assert imp["count"] == 1 and imp["profiles"][0]["id"] == p["id"]
    assert client.post(f"/api/library/competencies/{c['id']}/retire", json={"replaced_by_id": c["id"]}, headers=oa).status_code == 422
    assert client.post(f"/api/library/competencies/{c['id']}/retire", headers=oa).json()["status"] == "retired"
    assert client.get(f"/api/profiles/{p['id']}", headers=hr).json()["profile_competencies"][0]["competency"]["code"] == c["code"]   # record unchanged
    assert put({"competencies": [comp_row()]}).status_code == 200                       # may stay on the profile that already had it
    other = new_profile(client, hr, "Library Other Role")
    assert client.put(f"/api/profiles/{other['id']}", json={"competencies": [comp_row()], "base_version": other["version"]}, headers=hr).status_code == 422   # but not be newly added


def test_replace_templates_and_starter_set(client, users):
    hr, oa, admin = users["hr"], users["oa"], users["admin"]
    old, new = propose(client, hr, "قدیمی"), propose(client, hr, "جایگزین", name_en="Replacement")
    activate(client, users, old), activate(client, users, new)
    retired = client.post(f"/api/library/competencies/{old['id']}/retire", json={"replaced_by_id": new["id"]}, headers=oa).json()
    assert retired["status"] == "retired" and retired["replaced_by_id"] == new["id"]
    mi = client.get("/api/library/merge-impact", params={"source_id": old["id"], "target_id": new["id"]}, headers=hr).json()
    assert mi["source"]["count"] == 0 and mi["profiles_with_both"] == []
    # templates by job family / grade, resolved into editor rows
    assert client.post("/api/library/templates", json={"name": "T bad", "items": [{"code": old["code"], "level": "Basic"}]}, headers=hr).status_code == 422   # retired
    t = client.post("/api/library/templates", json={"name": "Template A", "grade_code": "3", "items": [{"code": new["code"], "level": "Advanced", "importance": "essential"}]}, headers=hr)
    assert t.status_code == 201
    rows = client.get(f"/api/library/templates/{t.json()['id']}/items", headers=hr).json()
    assert rows[0]["code"] == new["code"] and rows[0]["required_level"] == "Advanced"
    assert [x["name"] for x in client.get("/api/library/templates", params={"grade_code": "3"}, headers=hr).json()] == ["Template A"]
    assert client.post("/api/library/seed-starter", headers=hr).status_code == 403
    first = client.post("/api/library/seed-starter", headers=admin).json()["created"]
    assert first == 8 and client.post("/api/library/seed-starter", headers=admin).json()["created"] == 0   # idempotent
    starter = client.get("/api/library/competencies", params={"q": "تحلیل داده"}, headers=hr).json()
    assert starter and starter[0]["level_count"] == 4 and starter[0]["status"] == "active"
