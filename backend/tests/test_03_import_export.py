import io

import openpyxl
from docx import Document

from conftest import new_profile

HEADER = ["File Name", "Title of Position", "Location of the Job", "Reports to", "Number of Subordinates", "Level", "Mission", "Context",
          "Roles & Responsibilities", "Collaboration", "Authorities", "Education", "Experience", "Technical Competencies",
          "Behavioral Competencies", "Trainings", "General Working Condition", "Performance Standards", "Approved Date", "DIV"]
TECH = "Network Planning Specialized Knowledge Advance English Literacy General Business Knowledge Intermediate"


def row(title, file="", level="3", div="NWG", approved="3/11/2024", **kw):
    base = {"File Name": file or f"{title}.docx", "Title of Position": title, "Location of the Job": "Network - Planning", "Reports to": "Head of Planning",
            "Number of Subordinates": "2", "Level": level, "Mission": f"Mission for {title}", "Context": "Some context",
            "Roles & Responsibilities": "Plan the capacity of the network. Report the results to management.", "Collaboration":
            "Direct Reports: None Matrix Reports to: None Key Customers: Operations Key Suppliers: Vendors", "Authorities": "As per delegation",
            "Education": "BSc degree", "Experience": "5 years", "Technical Competencies": TECH,
            "Behavioral Competencies": "• Integrity\n• Agility", "Trainings": "Planning course", "General Working Condition": "Office",
            "Performance Standards": "As per agreement", "Approved Date": approved, "DIV": div}
    base.update(kw)
    return [base.get(h) for h in HEADER]


def workbook(rows, junk_rows=0, duplicate_header=False, sheet="Job_Profile_Data"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for i in range(junk_rows):
        ws.append([f"junk {i}"])
    ws.append(HEADER)
    if duplicate_header:
        ws.append(HEADER)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def upload(client, headers, content, name="data.xlsx", **form):
    return client.post("/api/import/excel", files={"file": (name, content)}, data=form, headers=headers)


def test_import_with_header_detection_junk_rows_and_duplicate_header(client, users):
    hr = users["hr"]
    content = workbook([row("Import Alpha Engineer", level="2"), row("Import Beta Manager"), row("Import Gamma Senior Manager", level="3h")],
                       junk_rows=7, duplicate_header=True)
    r = upload(client, hr, content, division_map='{"NWG": "Network Group"}')
    assert r.status_code == 200, r.text
    stats = r.json()
    assert stats["created"] == 3 and stats["errors"] == [] and stats["competencies"] >= 3
    found = client.get("/api/profiles", params={"q": "Import Beta"}, headers=hr).json()["items"][0]
    detail = client.get(f"/api/profiles/{found['id']}", headers=hr).json()
    assert detail["status"] == "Published" and detail["approved_date"].startswith("2024-03-11")
    assert detail["division"]["name"] == "Network Group" and detail["division"]["code"] == "NWG"
    assert detail["collaboration"]["key_customers"] == "Operations" and detail["collaboration"]["key_suppliers"] == "Vendors"
    levels = {c["competency"]["name"]: c["required_level"] for c in detail["profile_competencies"]}
    assert levels["Network Planning"] == "Advanced" and levels["English Literacy"] == "Intermediate" and levels["Integrity"] == "Expected"
    assert [r["text"] for r in detail["responsibilities"]][0].startswith("Plan the capacity")
    gamma = client.get("/api/profiles", params={"q": "Import Gamma"}, headers=hr).json()["items"][0]
    assert gamma["grade"]["code"] == "3H"  # '3h' normalized
    assert detail["version"] == 1 and detail["job_code"].startswith("JP-")


def test_import_is_idempotent_and_protects_edits(client, users):
    """Regression: re-importing used to create duplicates / overwrite edits."""
    hr = users["hr"]
    content = workbook([row("Idem Role One"), row("Idem Role Two")])
    assert upload(client, hr, content).json()["created"] == 2
    again = upload(client, hr, content).json()
    assert again["created"] == 0 and again["updated"] == 2
    assert client.get("/api/profiles", params={"q": "Idem Role"}, headers=hr).json()["total"] == 2
    one = client.get("/api/profiles", params={"q": "Idem Role One"}, headers=hr).json()["items"][0]
    client.put(f"/api/profiles/{one['id']}", json={"mission": "Hand edited in the app"}, headers=hr)
    third = upload(client, hr, content).json()
    assert third["skipped_modified"] == 1 and third["updated"] == 1
    assert client.get(f"/api/profiles/{one['id']}", headers=hr).json()["mission"] == "Hand edited in the app"
    forced = upload(client, hr, content, overwrite="true").json()
    assert forced["updated"] == 2
    assert client.get(f"/api/profiles/{one['id']}", headers=hr).json()["mission"] == "Mission for Idem Role One"


def test_own_template_round_trip(client, users):
    """Regression: importing the app's own blank template imported nothing."""
    hr = users["hr"]
    template = client.get("/api/import/template", headers=hr).content
    stats = upload(client, hr, template).json()
    assert stats["created"] == 1 and stats["errors"] == []
    p = client.get("/api/profiles", params={"q": "Example Senior Specialist"}, headers=hr).json()["items"][0]
    assert p["grade"]["code"] == "3"


def test_export_import_round_trip_via_csv(client, users):
    hr = users["hr"]
    new_profile(client, hr, "Csv Exported Role", division="Finance", job_family="Budgeting")
    csv_bytes = client.get("/api/export/csv", headers=hr).content
    assert csv_bytes.startswith(b"\xef\xbb\xbf") and b"Csv Exported Role" in csv_bytes
    r = client.post("/api/import/excel", files={"file": ("again.csv", csv_bytes)}, headers=hr)
    assert r.status_code == 200 and r.json()["errors"] == []


def test_import_isolates_bad_rows_and_rejects_bad_files(client, users):
    hr = users["hr"]
    good = row("Isolation Good Role")
    bad = row("x")  # title too short -> skipped, not fatal
    stats = upload(client, hr, workbook([good, bad])).json()
    assert stats["created"] == 1 and stats["skipped"] == 1
    assert upload(client, hr, b"not an excel file").status_code == 422
    assert upload(client, hr, b"title,level\n", name="x.exe").status_code == 415
    no_header = openpyxl.Workbook()
    no_header.active.append(["foo", "bar"])
    buf = io.BytesIO()
    no_header.save(buf)
    assert upload(client, hr, buf.getvalue()).status_code == 422
    assert upload(client, hr, workbook([good]), division_map="not json").status_code == 422
    assert client.post("/api/import/excel", files={"file": ("a.xlsx", workbook([good]))}, headers=users["manager"]).status_code == 403


def test_unnamed_date_column_and_excel_serial_dates(client, users):
    hr = users["hr"]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Title of Position", "Mission", "Level", "Column1", "Column2"])
    ws.append(["Serial Date Role", "m", "2", 136, 45508])           # 45508 = 2024-08-04 as an Excel serial
    buf = io.BytesIO()
    wb.save(buf)
    assert upload(client, hr, buf.getvalue()).json()["created"] == 1
    p = client.get("/api/profiles", params={"q": "Serial Date Role"}, headers=hr).json()["items"][0]
    assert p["approved_date"].startswith("2024-08-04")  # 136 is ignored, the serial is used


def test_truncated_title_recovered_from_file_name(client, users):
    hr = users["hr"]
    stats = upload(client, hr, workbook([row("Access Trans", file="Access Transmission Planning Senior Specialist.docx")])).json()
    assert stats["created"] == 1
    assert client.get("/api/profiles", params={"q": "Transmission Planning Senior"}, headers=hr).json()["total"] == 1


def test_career_ladder_derivation_keeps_curated_edges(client, users):
    hr = users["hr"]
    upload(client, hr, workbook([row("Ladder Planning Engineer", level="2"), row("Ladder Planning Senior Specialist", level="3"), row("Ladder Planning Manager", level="3")]))
    eng = client.get("/api/profiles", params={"q": "Ladder Planning Engineer"}, headers=hr).json()["items"][0]
    edges = client.get(f"/api/profiles/{eng['id']}/career-path", headers=hr).json()
    assert any(e["direction"] == "outgoing" and e["auto"] for e in edges)
    mgr = client.get("/api/profiles", params={"q": "Ladder Planning Manager"}, headers=hr).json()["items"][0]
    client.post(f"/api/profiles/{eng['id']}/career-path", json={"to_profile_id": mgr["id"], "path_type": "lateral"}, headers=hr)
    upload(client, hr, workbook([row("Ladder Planning Engineer", level="2")]), overwrite="true")  # re-derives auto edges
    kept = client.get(f"/api/profiles/{eng['id']}/career-path", headers=hr).json()
    assert any(e["path_type"] == "lateral" and not e["auto"] for e in kept)


# ----------------------------------------------------------------- Word
def make_template_docx(title="Word Imported Role", tech_table=True):
    d = Document()
    t = d.add_table(rows=2, cols=3)
    cells = [("Title of Position:", title), ("Location of the Job:", "Finance - Budgeting"), ("Reports to:", "CFO"),
             ("Number of subordinates:", "4"), ("Level:", "3H"), ("Reports to:", "CFO")]
    for i, (label, val) in enumerate(cells):
        t.rows[i // 3].cells[i % 3].text = f"{label}\n{val}"

    def box(heading, body):
        tbl = d.add_table(rows=2, cols=1)
        tbl.rows[0].cells[0].text = heading
        tbl.rows[1].cells[0].text = body
        return tbl

    box("Mission", "Lead the budgeting cycle.")
    box("Context", "Annual planning environment.")
    box("Roles & Responsibilities", "Prepare the annual budget. Track variances monthly. Advise the CFO.")
    box("Collaboration", "Direct Reports: Analysts Matrix Reports to: None Key Customers: CFO Key Suppliers: Business units")
    box("Authorities", "As per delegation of authority")
    box("Education", "Degree in finance")
    box("Experience", "8 years")
    tech = box("Technical Competencies", "")
    if tech_table:
        inner = tech.rows[1].cells[0].add_table(rows=3, cols=3)
        for r, vals in enumerate([("Title", "Type", "Level"), ("Budgeting", "Functional Knowledge", "Advanced"), ("Forecasting", "Specialized Knowledge", "Expert")]):
            for c, v in enumerate(vals):
                inner.rows[r].cells[c].text = v
    box("Behavioral Competencies", "• Integrity\n• Customer Centricity")
    box("Trainings", "Advanced Excel")
    box("General Working Condition", "Office based")
    box("Performance Standards", "Budget accuracy within 2%")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_word_import_of_official_template_layout(client, users):
    hr = users["hr"]
    r = client.post("/api/import/document", files={"file": ("p.docx", make_template_docx())}, headers=hr)
    assert r.status_code == 200, r.text
    draft = r.json()["draft"]
    assert draft["job_title"] == "Word Imported Role" and draft["grade_code"] == "3H" and draft["direct_reports"] == 4
    assert draft["reports_to"] == "CFO" and draft["location"] == "Finance - Budgeting"
    assert draft["mission"] == "Lead the budgeting cycle." and draft["collaboration"]["key_suppliers"] == "Business units"
    comps = {c["name"]: (c["category"], c["required_level"]) for c in draft["competencies"] if c["comp_type"] == "Technical"}
    assert comps == {"Budgeting": ("Functional Knowledge", "Advanced"), "Forecasting": ("Specialized Knowledge", "Expert")}
    assert [c["name"] for c in draft["competencies"] if c["comp_type"] == "Behavioral"] == ["Integrity", "Customer Centricity"]
    assert len(draft["responsibilities"]) == 3
    # nothing is saved by the import — the editor confirms it
    assert client.get("/api/profiles", params={"q": "Word Imported Role"}, headers=hr).json()["total"] == 0
    saved = client.post("/api/profiles", json={k: v for k, v in draft.items() if not k.startswith("_")}, headers=hr)
    assert saved.status_code == 201 and saved.json()["grade"]["code"] == "3H"


def test_word_import_freeform_and_errors(client, users):
    hr = users["hr"]
    d = Document()
    d.add_paragraph("Mission")
    d.add_paragraph("Keep the lights on.")
    d.add_paragraph("Responsibilities")
    d.add_paragraph("Monitor the systems every day. Fix incidents quickly.")
    buf = io.BytesIO()
    d.save(buf)
    r = client.post("/api/import/document", files={"file": ("free.docx", buf.getvalue())}, headers=hr).json()
    assert r["draft"]["mission"] == "Keep the lights on." and len(r["draft"]["responsibilities"]) == 2
    assert any("job title" in w.lower() for w in r["warnings"])
    assert client.post("/api/import/document", files={"file": ("x.docx", b"garbage")}, headers=hr).status_code == 422
    assert client.post("/api/import/document", files={"file": ("x.zip", b"data")}, headers=hr).status_code == 415
    text = client.post("/api/import/document", files={"file": ("jd.txt", b"We need an analyst to monitor KPIs and prepare weekly reports for the board.")}, headers=hr).json()
    assert text["source"] == "text" and text["provider"] == "heuristic" and text["warnings"]


# ----------------------------------------------------------------- exports
def test_single_profile_exports_in_every_format(client, users):
    hr = users["hr"]
    p = new_profile(client, hr, "Export Role", competencies=[{"name": "Planning", "comp_type": "Technical", "required_level": "Advanced"}],
                    kpis=[{"name": "Quality", "weight": 100}], skills=[{"name": "SQL", "level": 4}], learning=[{"item_type": "mandatory_course", "title": "Induction"}],
                    authority_matrix=[{"area": "Budget", "authority": "Approve", "limit": "10k"}])
    expected = {"pdf": (b"%PDF", "application/pdf"), "docx": (b"PK", "wordprocessingml"), "pptx": (b"PK", "presentationml"), "json": (b"{", "application/json")}
    for fmt, (magic, ctype) in expected.items():
        r = client.get(f"/api/profiles/{p['id']}/export", params={"fmt": fmt}, headers=hr)
        assert r.status_code == 200 and r.content.startswith(magic) and ctype in r.headers["content-type"], fmt
        assert "attachment" in r.headers["content-disposition"]
    assert client.get(f"/api/profiles/{p['id']}/export", params={"fmt": "exe"}, headers=hr).status_code == 422
    assert client.get(f"/api/profiles/{p['id']}/export", params={"fmt": "pdf"}).status_code == 401


def test_export_with_persian_content(client, users):
    """Regression: non-Latin titles broke the Content-Disposition header and the PDF."""
    hr = users["hr"]
    p = new_profile(client, hr, "کارشناس برنامه‌ریزی شبکه", mission="مسئول برنامه‌ریزی و بهینه‌سازی شبکه", language="fa")
    for fmt in ("pdf", "docx", "pptx", "json"):
        r = client.get(f"/api/profiles/{p['id']}/export", params={"fmt": fmt}, headers=hr)
        assert r.status_code == 200, fmt
        assert "filename*=UTF-8''" in r.headers["content-disposition"]
    pdf = client.get(f"/api/profiles/{p['id']}/export", params={"fmt": "pdf"}, headers=hr).content
    assert len(pdf) > 3000  # the Unicode font is embedded
    client.put(f"/api/profiles/{p['id']}/translations/en", json={"fields": {"job_title": "Network Planning Analyst", "mission": "Plans the network"}}, headers=hr)
    en = client.get(f"/api/profiles/{p['id']}/export", params={"fmt": "docx", "lang": "en"}, headers=hr)
    doc = Document(io.BytesIO(en.content))
    text = "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
    assert "Network Planning Analyst" in text and "Plans the network" in text


def test_bulk_exports(client, users):
    hr = users["hr"]
    new_profile(client, hr, "Bulk Export Role")
    x = client.get("/api/export/excel", headers=hr)
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert wb.active.max_row >= 2 and wb.active["A1"].value == "Job Title"
    import json

    data = json.loads(client.get("/api/export/json", headers=hr).content)
    assert any(p["job_title"] == "Bulk Export Role" for p in data) and "competencies" in data[0] and "signatures" in data[0]
