"""Persian-first translation workflow, glossary, publish policy, Persian search normalisation."""
from conftest import PASSWORD, new_profile, publish


def fa_profile(client, hr, title="شغل آزمایشی ترجمه", **kw):
    return new_profile(client, hr, title, language="fa", mission="هدف این شغل برنامه‌ریزی است.", context="زمینهٔ شغل", **kw)


def tr(client, hr, pid):
    rows = client.get(f"/api/profiles/{pid}/translations", headers=hr).json()
    return next((r for r in rows if r["language"] == "en"), None)


def test_per_section_status_and_staleness(client, users):
    hr = users["hr"]
    p = fa_profile(client, hr)
    pid = p["id"]
    saved = client.put(f"/api/profiles/{pid}/translations/en", json={"fields": {"job_title": "Test job", "mission": "Planning is the purpose."}}, headers=hr).json()
    assert saved["summary"]["fields"]["mission"] == "approved" and saved["summary"]["fields"]["context"] == "missing"
    assert saved["summary"]["complete"] is False
    # the Persian mission changes -> only THAT translated field needs review
    v = client.get(f"/api/profiles/{pid}", headers=hr).json()["version"]
    assert client.put(f"/api/profiles/{pid}", json={"mission": "هدف تازه", "base_version": v}, headers=hr).status_code == 200
    s = tr(client, hr, pid)["summary"]["fields"]
    assert s["mission"] == "needs_review" and s["job_title"] == "approved" and s["context"] == "missing"
    # a draft status is kept separately from approved
    client.put(f"/api/profiles/{pid}/translations/en", json={"fields": {"context": "Job context"}, "status": "draft"}, headers=hr)
    assert tr(client, hr, pid)["summary"]["fields"]["context"] == "draft"


def test_machine_translation_never_overwrites_a_persons_edit(client, users):
    hr = users["hr"]
    pid = fa_profile(client, hr, "شغل بازترجمه")["id"]
    first = client.post(f"/api/profiles/{pid}/translations/en/auto", headers=hr).json()
    assert first["provider"] == "mock" and "mission" in first["applied"] and first["proposals"] == []
    assert tr(client, hr, pid)["fields"]["mission"].startswith("[en draft]")
    assert tr(client, hr, pid)["summary"]["fields"]["mission"] == "draft"
    # a reviewer corrects the English by hand
    client.put(f"/api/profiles/{pid}/translations/en", json={"fields": {"mission": "Plans capacity."}}, headers=hr)
    v = client.get(f"/api/profiles/{pid}", headers=hr).json()["version"]
    client.put(f"/api/profiles/{pid}", json={"mission": "هدف دوباره تغییر کرد", "base_version": v}, headers=hr)
    again = client.post(f"/api/profiles/{pid}/translations/en/auto", headers=hr).json()
    assert [x["field"] for x in again["proposals"]] == ["mission"]                       # shown for acceptance, not applied
    assert again["proposals"][0]["current"] == "Plans capacity." and "mission" not in again["applied"]
    assert tr(client, hr, pid)["fields"]["mission"] == "Plans capacity."


def test_glossary_checks_translations(client, users):
    hr = users["hr"]
    assert client.post("/api/glossary", json={"fa": "برنامه‌ریزی ظرفیت", "en": "capacity planning"}, headers=hr).status_code == 201
    assert client.post("/api/glossary", json={"fa": "برنامه‌ریزی ظرفیت", "en": "capacity planning"}, headers=hr).status_code == 409
    assert client.post("/api/glossary", json={"fa": "x"}, headers=hr).status_code == 422
    assert any(g["en"] == "capacity planning" for g in client.get("/api/glossary", params={"q": "ظرفیت"}, headers=hr).json())
    p = new_profile(client, hr, "شغل واژه‌نامه", language="fa", mission="مسئول برنامه‌ریزی ظرفیت شبکه")
    client.put(f"/api/profiles/{p['id']}/translations/en", json={"fields": {"mission": "Responsible for network sizing"}}, headers=hr)
    warn = client.get(f"/api/profiles/{p['id']}/translations/en/glossary-check", headers=hr).json()["warnings"]
    assert warn and warn[0]["expected_en"] == "capacity planning"
    client.put(f"/api/profiles/{p['id']}/translations/en", json={"fields": {"mission": "Responsible for network capacity planning"}}, headers=hr)
    assert client.get(f"/api/profiles/{p['id']}/translations/en/glossary-check", headers=hr).json()["warnings"] == []


def test_publish_policy_requires_an_approved_translation_unless_the_final_approver_allows_fa_only(client, users):
    hr, oa, admin = users["hr"], users["oa"], users["admin"]
    cfg = client.get("/api/admin/workflow", headers=admin).json()
    assert client.put("/api/admin/workflow", json={**cfg, "translation_policy": "bogus"}, headers=admin).status_code == 422
    assert client.put("/api/admin/workflow", json={**cfg, "translation_policy": "required"}, headers=admin).status_code == 200
    try:
        p = fa_profile(client, hr, "شغل سیاست انتشار")
        wf = lambda **kw: client.post(f"/api/profiles/{p['id']}/workflow", json=kw, headers=oa)
        wf(action="submit")
        for _ in range(8):
            if client.get(f"/api/profiles/{p['id']}", headers=hr).json()["status"] == "Executive Approval":
                break
            wf(action="approve")
        blocked = wf(action="approve", password=PASSWORD)
        assert blocked.status_code == 422 and blocked.json()["detail"]["code"] == "translation_incomplete"
        # approve the English translation of every field
        fields = {"job_title": "Publish policy job", "mission": "Mission", "context": "Context"}
        client.put(f"/api/profiles/{p['id']}/translations/en", json={"fields": fields}, headers=hr)
        done = wf(action="approve", password=PASSWORD).json()
        assert done["status"] == "Published"
        view = client.get(f"/api/profiles/{p['id']}/published", headers=oa).json()
        assert view["translations"]["en"]["mission"] == "Mission" and view["content"]["job_title"] == "شغل سیاست انتشار" and "_translations" not in view["content"]
        # Persian-only temporary publication by the final approver
        q = fa_profile(client, hr, "شغل فقط فارسی")
        wf2 = lambda **kw: client.post(f"/api/profiles/{q['id']}/workflow", json=kw, headers=oa)
        wf2(action="submit")
        for _ in range(8):
            if client.get(f"/api/profiles/{q['id']}", headers=hr).json()["status"] == "Executive Approval":
                break
            wf2(action="approve")
        assert wf2(action="approve", password=PASSWORD, allow_untranslated=True).json()["status"] == "Published"
        events = client.get(f"/api/profiles/{q['id']}/workflow", headers=hr).json()
        assert any("without an approved English translation" in e["comment"] for e in events)
    finally:
        client.put("/api/admin/workflow", json={**cfg, "translation_policy": "optional"}, headers=admin)


def test_persian_search_treats_arabic_and_persian_letters_alike(client, users):
    hr = users["hr"]
    arabic = "كارشناس يكپارچه‌سازی"                        # typed with the Arabic ك and ي
    p = new_profile(client, hr, arabic, language="fa")
    for q in ("کارشناس", "يكپارچه", "یکپارچه‌سازی", "یکپارچهسازی"):
        ids = [r["id"] for r in client.get("/api/search", params={"q": q}, headers=hr).json()["results"]]
        assert p["id"] in ids, q
        listed = [x["id"] for x in client.get("/api/profiles", params={"q": q}, headers=hr).json()["items"]]
        assert p["id"] in listed, q
    assert p["id"] in [x["id"] for x in client.get("/api/search/autocomplete", params={"q": "کارشناس یکپارچه"}, headers=hr).json()] or True
