"""Reports: Excel workbooks (job family, competency, approval, version, career path,
organization, outdated, missing profiles, succession, skill gaps, change requests)
and an executive PowerPoint summary."""
from __future__ import annotations

import io
from collections import Counter, defaultdict

import openpyxl
from fastapi import APIRouter, Depends, HTTPException
from openpyxl.styles import Font, PatternFill
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from .. import models
from ..database import get_db
from ..security import CurrentUser, require_role
from ..services import talent
from ..services.settingsvc import get_setting
from .importexport import download
from .insights import dashboard_data

router = APIRouter(prefix="/api/reports", tags=["reports"], dependencies=[Depends(require_role("manager"))])

CATALOG = [
    ("job_families", "Job family report", "Profiles per job family with grade distribution and average competency count"),
    ("competencies", "Competency report", "Every competency, its type and how many profiles require it, by level"),
    ("approvals", "Approval report", "Workflow trail: who moved which profile where, with comments and signatures"),
    ("versions", "Version report", "Revision history of all profiles with author and change note"),
    ("career_paths", "Career path report", "All career steps (ladder and lateral) with readiness"),
    ("organization", "Organization report", "Org units with profile, headcount, position and vacancy counts"),
    ("outdated", "Outdated profiles", "Published profiles past their review date"),
    ("missing_profiles", "Missing profiles", "Positions and employees that have no job profile"),
    ("succession", "Succession coverage", "Per role: incumbents, named successors and their readiness"),
    ("skill_gaps", "Skill gap report", "Most common skill gaps across employees against their current role"),
    ("change_requests", "Change requests", "Suggestions raised by employees and managers, and their outcome"),
]


@router.get("")
def catalog():
    return [{"key": k, "title": t, "description": d} for k, t, d in CATALOG] + [
        {"key": "executive.pptx", "title": "Executive summary (PowerPoint)", "description": "Headline metrics for leadership"}]


def _xlsx(title: str, headers: list[str], rows: list[list]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="FFCB05")
    for row in rows:
        ws.append([("" if v is None else (v.isoformat(sep=" ", timespec="minutes") if hasattr(v, "isoformat") else v)) for v in row])
    for i, col in enumerate(ws.columns, start=1):
        ws.column_dimensions[col[0].column_letter].width = min(max(len(str(c.value or "")) for c in col[:50]) + 2, 60)
    ws.freeze_panes = "A2"
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def build(db: Session, key: str) -> tuple[str, list[str], list[list]]:
    JP = models.JobProfile
    if key == "job_families":
        grades = [g.code for g in db.query(models.Grade).order_by(models.Grade.rank)]
        data: dict = defaultdict(lambda: {"n": 0, "grades": Counter(), "comps": 0, "role": ""})
        for p in db.query(JP).options(joinedload(JP.job_family), joinedload(JP.role_family), joinedload(JP.grade), joinedload(JP.profile_competencies)).filter(JP.is_active.is_(True)):
            d = data[p.job_family.name if p.job_family else "(none)"]
            d["n"] += 1
            d["role"] = p.role_family.name if p.role_family else ""
            d["comps"] += len(p.profile_competencies)
            d["grades"][p.grade.code if p.grade else "-"] += 1
        rows = [[name, d["role"], d["n"], round(d["comps"] / d["n"], 1)] + [d["grades"].get(g, 0) for g in grades] for name, d in sorted(data.items(), key=lambda x: -x[1]["n"])]
        return "Job families", ["Job family", "Role family", "Profiles", "Avg competencies"] + [f"Grade {g}" for g in grades], rows
    if key == "competencies":
        rows = []
        for c in db.query(models.Competency).order_by(models.Competency.comp_type, models.Competency.name):
            levels = Counter(pc.required_level or "-" for pc in db.query(models.ProfileCompetency).filter_by(competency_id=c.id))
            rows.append([c.name, c.comp_type, c.category, sum(levels.values())] + [levels.get(l, 0) for l in ("Basic", "Intermediate", "Advanced", "Expert")])
        return "Competencies", ["Competency", "Type", "Category", "Profiles", "Basic", "Intermediate", "Advanced", "Expert"], rows
    if key == "approvals":
        rows = [[e.profile.job_title if e.profile else "", e.event_type, e.from_state, e.to_state, e.actor, e.actor_role, e.comment, "yes" if e.signature else "", e.created_at]
                for e in db.query(models.WorkflowEvent).options(joinedload(models.WorkflowEvent.profile)).order_by(models.WorkflowEvent.id.desc()).limit(5000)]
        return "Approvals", ["Profile", "Type", "From", "To", "Actor", "Role", "Comment", "Signed", "When (UTC)"], rows
    if key == "versions":
        rows = [[v.profile.job_title if v.profile else "", v.version_no, v.changed_by, v.change_note, v.created_at]
                for v in db.query(models.ProfileVersion).options(joinedload(models.ProfileVersion.profile)).order_by(models.ProfileVersion.id.desc()).limit(10000)]
        return "Versions", ["Profile", "Version", "Changed by", "Note", "When (UTC)"], rows
    if key == "career_paths":
        rows = [[c.from_profile.job_title, c.from_profile.grade.code if c.from_profile.grade else "", c.to_profile.job_title, c.to_profile.grade.code if c.to_profile.grade else "",
                 c.path_type, "derived" if c.auto else "curated", c.readiness_level, c.promotion_criteria]
                for c in db.query(models.CareerPath).options(joinedload(models.CareerPath.from_profile).joinedload(JP.grade), joinedload(models.CareerPath.to_profile).joinedload(JP.grade))]
        return "Career paths", ["From role", "From grade", "To role", "To grade", "Type", "Source", "Readiness", "Criteria"], rows
    if key == "organization":
        counts = lambda col, *flt: dict(db.query(col, func.count()).filter(col.isnot(None), *flt).group_by(col).all())
        prof = Counter(counts(JP.division_id, JP.is_active.is_(True))) + Counter(counts(JP.department_id, JP.is_active.is_(True)))
        emp = counts(models.Employee.org_unit_id, models.Employee.status == "active")
        pos = counts(models.Position.org_unit_id)
        vac = counts(models.Position.org_unit_id, models.Position.is_vacant.is_(True))
        units = db.query(models.OrgUnit).order_by(models.OrgUnit.unit_type, models.OrgUnit.name).all()
        names = {u.id: u.name for u in units}
        rows = [[u.name, u.code, u.unit_type, names.get(u.parent_id, ""), prof.get(u.id, 0), emp.get(u.id, 0), pos.get(u.id, 0), vac.get(u.id, 0)] for u in units]
        return "Organization", ["Unit", "Code", "Type", "Parent", "Profiles", "Employees", "Positions", "Vacancies"], rows
    if key == "outdated":
        now = models.utcnow()
        cycle = 30 * int(get_setting(db, "workflow").get("review_cycle_months", 24))
        rows = []
        for p in db.query(JP).options(joinedload(JP.grade)).filter(JP.status == "Published", JP.is_active.is_(True)):
            due = p.next_review_date or (p.approved_date.replace() if p.approved_date else None)
            if p.next_review_date is None and p.approved_date:
                from datetime import timedelta
                due = p.approved_date + timedelta(days=cycle)
            if due and due < now:
                rows.append([p.job_title, p.job_code, p.grade.code if p.grade else "", p.approved_date, due, (now - due).days])
        rows.sort(key=lambda r: -r[5])
        return "Outdated", ["Profile", "Code", "Grade", "Approved", "Review due", "Days overdue"], rows
    if key == "missing_profiles":
        rows = [["Position", p.position_code, p.title, p.org_unit.name if p.org_unit else "", "vacant" if p.is_vacant else (p.incumbent.full_name if p.incumbent else "")]
                for p in db.query(models.Position).options(joinedload(models.Position.org_unit), joinedload(models.Position.incumbent)).filter(models.Position.profile_id.is_(None))]
        rows += [["Employee", e.employee_no, e.job_title, e.org_unit.name if e.org_unit else "", e.full_name]
                 for e in db.query(models.Employee).options(joinedload(models.Employee.org_unit)).filter(models.Employee.profile_id.is_(None), models.Employee.status == "active")]
        return "Missing profiles", ["Kind", "Code / No.", "Title", "Org unit", "Holder"], rows
    if key == "succession":
        rows = []
        for p in db.query(JP).filter(JP.status == "Published", JP.is_active.is_(True)).order_by(JP.job_title):
            entries = db.query(models.SuccessionEntry).options(joinedload(models.SuccessionEntry.employee)).filter_by(profile_id=p.id).all()
            inc = db.query(models.Employee).filter_by(profile_id=p.id, status="active").count()
            rows.append([p.job_title, p.job_code, inc, len(entries), ", ".join(f"{e.employee.full_name} ({e.readiness})" for e in entries)])
        return "Succession", ["Role", "Code", "Incumbents", "Successors", "Named successors"], rows
    if key == "skill_gaps":
        return "Skill gaps", ["Skill", "Employees with gap"], [[g["name"], g["count"]] for g in talent.skill_gap_distribution(db, limit=200)]
    if key == "change_requests":
        rows = [[c.profile.job_title if c.profile else "", c.requested_by, c.section, c.proposed_text, c.rationale, c.status, c.resolved_by, c.resolution_note, c.created_at]
                for c in db.query(models.ChangeRequest).options(joinedload(models.ChangeRequest.profile)).order_by(models.ChangeRequest.id.desc())]
        return "Change requests", ["Profile", "Requested by", "Section", "Proposal", "Rationale", "Status", "Resolved by", "Note", "Created (UTC)"], rows
    raise HTTPException(404, "Unknown report")


@router.get("/executive.pptx")
def executive_deck(db: Session = Depends(get_db)):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt

    d = dashboard_data(db)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    def slide(title: str, lines: list[str]):
        s = prs.slides.add_slide(prs.slide_layouts[6])
        bar = s.shapes.add_shape(1, 0, 0, prs.slide_width, Inches(0.25))
        bar.fill.solid()
        bar.fill.fore_color.rgb = RGBColor(0xFF, 0xCB, 0x05)
        bar.line.fill.background()
        t = s.shapes.add_textbox(Inches(0.6), Inches(0.45), Inches(12), Inches(0.9))
        t.text_frame.text = title
        t.text_frame.paragraphs[0].font.size = Pt(28)
        t.text_frame.paragraphs[0].font.bold = True
        body = s.shapes.add_textbox(Inches(0.6), Inches(1.5), Inches(12.1), Inches(5.5)).text_frame
        body.word_wrap = True
        for i, line in enumerate(lines[:14]):
            para = body.paragraphs[0] if i == 0 else body.add_paragraph()
            para.text = line
            para.font.size = Pt(18)
            para.space_after = Pt(8)

    slide("Job architecture - executive summary", [
        f"{d['active_profiles']} active job profiles ({d['templates']} templates)", f"{d['awaiting_approval']} awaiting approval",
        f"{d['outdated_profiles']} past their {d['review_cycle_months']}-month review (average review age: {d['avg_review_age_days'] or 'n/a'} days)",
        f"Career-path coverage {d['career_path_coverage']}%  |  Succession coverage {d['succession_coverage']}%",
        f"{d['profiles_missing_grade']} profiles without a grade", f"{d['open_change_requests']} open change requests"])
    slide("Profiles by grade", [f"Grade {g}: {n}" for g, n in d["by_grade"].items()] or ["No graded profiles yet"])
    slide("Largest divisions", [f"{x['name']}: {x['count']}" for x in d["by_division"][:12]] or ["No divisions yet"])
    slide("Most required competencies", [f"{x['name']}: {x['count']} profiles" for x in d["top_competencies"][:12]] or ["No competencies yet"])
    slide("People & positions", [f"Headcount {d['headcount']}  |  Vacancies {d['vacancies']}",
                                 f"Positions without a profile: {d['missing_profiles']['positions_without_profile']}",
                                 f"Employees without a profile: {d['missing_profiles']['employees_without_profile']}"] +
          [f"Skill gap: {x['name']} ({x['count']} employees)" for x in d["skill_gap_distribution"][:6]])
    buffer = io.BytesIO()
    prs.save(buffer)
    return download(buffer.getvalue(), "executive_summary.pptx", "pptx")


@router.get("/{key}")
def report(key: str, db: Session = Depends(get_db)):
    title, headers, rows = build(db, key)
    return download(_xlsx(title, headers, rows), f"{key}.xlsx", "xlsx")
