"""Three-file bulk import: analysis, mapping, preview, idempotent apply into drafts, error report, history."""
import csv
import io

from conftest import PASSWORD

FA = ("کد شغل,عنوان شغل,هدف شغل,وظایف و مسئولیت‌ها,رده,بخش\n"
      "BJ-1,کارشناس برنامه‌ریزی,برنامه‌ریزی ظرفیت,\"1. تحلیل ترافیک\n2. تهیهٔ طرح توسعه\",3,شبکه بالک\n"
      "BJ-2,کارشناس مالی,تحلیل مالی,گزارش ماهانه,3,مالی بالک\n"
      "BJ-1,تکراری,x,y,3,شبکه بالک\n"
      ",بدون کد,x,y,3,شبکه\n"
      "BJ-3,رتبهٔ نامعتبر,x,y,99,شبکه\n")
EN = "Job Code,Title,Mission\nBJ-1,Planning Specialist,Plans capacity\nBJ-ZZ,Ghost,Nobody\n"
JOBID = "Employee No,Job ID,Start Date\nBE-1,BJ-1,2026-01-01\nBE-404,BJ-1,\nBE-1,NOPE,\n"


def up(client, who, path, **files):
    payload = {k: (f"{k}.csv", v.encode("utf-8"), "text/csv") for k, v in files.items() if k in ("fa", "en", "jobid")}
    data = {k: v for k, v in files.items() if k == "mapping"}
    return client.post(path, files=payload, data=data, headers=who)


def test_analyze_suggests_a_mapping_for_persian_and_english_headers(client, users):
    r = up(client, users["hr"], "/api/bulk/analyze", fa=FA, en=EN, jobid=JOBID).json()
    assert r["fa"]["suggested_mapping"] == {"job_code": "کد شغل", "title": "عنوان شغل", "mission": "هدف شغل", "responsibilities": "وظایف و مسئولیت‌ها", "grade": "رده", "division": "بخش"}
    assert r["en"]["suggested_mapping"]["title"] == "Title" and r["jobid"]["suggested_mapping"] == {"employee_no": "Employee No", "job_code": "Job ID", "start_date": "Start Date"}
    assert r["fa"]["rows"] == 5 and len(r["fa"]["sha256"]) == 64 and r["fa"]["required"] == ["job_code", "title"]
    assert up(client, users["employee"], "/api/bulk/analyze", fa=FA).status_code == 403
    assert client.post("/api/bulk/analyze", headers=users["hr"]).status_code == 422
    for kind in ("fa", "en", "jobid"):
        assert client.get(f"/api/bulk/template/{kind}", headers=users["hr"]).content.startswith(b"\xef\xbb\xbf")


def test_preview_apply_creates_drafts_is_idempotent_and_reports_errors(client, users):
    hr = users["hr"]
    client.post("/api/employees", json={"employee_no": "BE-1", "full_name": "Bulk Employee"}, headers=hr)
    pre = up(client, hr, "/api/bulk/preview", fa=FA, en=EN, jobid=JOBID).json()
    plan = pre["plan"]
    assert (plan["create"], plan["duplicates"], plan["incomplete"], plan["translations"], plan["assignments"], plan["unmapped"]) == (3, 1, 1, 1, 1, 3)
    codes = {i["code"] for i in pre["issues"]}
    assert {"duplicate", "missing_required", "unknown_grade", "unmatched_en", "unmapped_employee", "unmapped_job"} <= codes
    assert all(i["fa"] and i["en"] for i in pre["issues"]) and pre["trace_id"] and pre["already_imported"] is False
    # preview wrote nothing
    assert not [p for p in client.get("/api/profiles", params={"q": "BJ-1"}, headers=hr).json()["items"]]
    csv_text = client.get(f"/api/bulk/{pre['batch_id']}/errors.csv", headers=hr).content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert {r["code"] for r in rows} >= {"duplicate", "unmapped_job"} and any(r["row"] == "4" and r["file"] == "fa" for r in rows) and rows[0]["message_fa"]
    applied = client.post(f"/api/bulk/{pre['batch_id']}/apply", headers=hr).json()
    assert applied["result"]["created"] == 3 and applied["result"]["translations"] == 1 and applied["result"]["failed"] == []
    # drafts, Persian reference language, responsibilities split into records, English translation saved as a machine-style draft
    one = client.get("/api/profiles", params={"q": "کارشناس برنامه‌ریزی"}, headers=hr).json()["items"][0]
    d = client.get(f"/api/profiles/{one['id']}", headers=hr).json()
    assert d["status"] == "Draft" and d["language"] == "fa" and d["job_code"] == "BJ-1" and [r["text"] for r in d["responsibilities"]] == ["تحلیل ترافیک", "تهیهٔ طرح توسعه"]
    en = client.get(f"/api/profiles/{one['id']}/translations", headers=hr).json()[0]
    assert en["language"] == "en" and en["fields"]["job_title"] == "Planning Specialist" and en["meta"]["mission"]["status"] == "draft"
    # the employee now holds a position of that job through an assignment
    asg = client.get("/api/assignments", params={"employee_id": client.get("/api/employees", params={"q": "BE-1"}, headers=hr).json()["items"][0]["id"]}, headers=hr).json()
    assert asg[0]["position_code"] == "POS-BJ-1" and asg[0]["is_current"] is True
    # applying again, or re-uploading the same files, never duplicates anything
    assert client.post(f"/api/bulk/{pre['batch_id']}/apply", headers=hr).status_code == 409
    again = up(client, hr, "/api/bulk/preview", fa=FA, en=EN, jobid=JOBID).json()
    assert again["already_imported"] is True and again["plan"]["create"] == 0 and again["plan"]["unchanged"] == 3
    assert client.post(f"/api/bulk/{again['batch_id']}/apply", headers=hr).status_code == 409
    assert len(client.get("/api/profiles", params={"q": "BJ-"}, headers=hr).json()["items"]) == 3
    hist = client.get("/api/bulk/batches", headers=hr).json()
    assert hist[-1]["status"] == "applied" and hist[-1]["files"]["fa"] == "fa.csv" and hist[-1]["uploaded_by"] == "hr1"


def test_changed_rows_update_drafts_and_a_published_job_goes_back_to_draft_and_mapping_can_be_corrected(client, users):
    from conftest import publish

    hr, admin = users["hr"], users["admin"]
    pid = client.get("/api/profiles", params={"q": "BJ-2"}, headers=hr).json()["items"][0]["id"]
    publish(client, admin, pid)
    changed = FA.replace("تحلیل مالی", "تحلیل مالی و بودجه")
    pre = up(client, hr, "/api/bulk/preview", fa=changed).json()
    assert pre["plan"]["update"] == 1 and pre["plan"]["create"] == 0
    res = client.post(f"/api/bulk/{pre['batch_id']}/apply", headers=hr).json()["result"]
    assert res["updated"] == 1 and res["created"] == 0
    after = client.get(f"/api/profiles/{pid}", headers=hr).json()
    assert after["mission"] == "تحلیل مالی و بودجه" and after["status"] == "Draft"          # published content is never silently replaced
    # unknown column names: the user maps them by hand
    odd = "X1,X2,X3\nOD-1,عنوان عجیب,هدف\n"
    assert up(client, hr, "/api/bulk/preview", fa=odd).json()["issues"][0]["code"] == "missing_column"
    mapped = up(client, hr, "/api/bulk/preview", fa=odd, mapping='{"fa": {"job_code": "X1", "title": "X2", "mission": "X3"}}').json()
    assert mapped["plan"]["create"] == 1 and mapped["issue_count"] == 0
    assert up(client, hr, "/api/bulk/preview", fa=odd, mapping="not json").status_code == 422
