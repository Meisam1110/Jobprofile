"""Export job profiles to Word (official template layout), PDF, PowerPoint,
Excel, CSV and JSON. Translated content is used when a language is requested."""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

import openpyxl
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from fpdf import FPDF

from .. import models
from .profilesvc import TEXT_FIELDS, serialize_profile

FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
RTL_LANGS = {"fa", "ar", "he", "ur"}
_RTL_CHARS = re.compile(r"[֐-ࣿיִ-﷿ﹰ-﻿]")

TEMPLATE_SECTIONS = [
    ("Mission", "mission"),
    ("Context", "context"),
    ("Roles & Responsibilities", "responsibilities_text"),
    ("Collaboration", "collaboration_text"),
    ("Authorities", "authorities_text"),
]
REQUIREMENT_SECTIONS = [("Education", "education_text"), ("Experience", "experience_text")]
TAIL_SECTIONS = [
    ("Trainings", "trainings_text"),
    ("General Working Condition", "working_conditions"),
    ("Performance Standards", "performance_standards"),
]
QUAL_LABELS = {
    "education": "Education", "experience": "Experience", "certification": "Professional certifications",
    "language": "Languages", "software": "Software knowledge", "license": "Licenses",
    "training": "Mandatory training", "preferred": "Preferred qualifications",
}


# ----------------------------------------------------------- shared helpers
def _grade(p: models.JobProfile) -> str:
    return p.grade.code if p.grade else (p.org_level or "")


def text_for(p: models.JobProfile, lang: str | None) -> dict:
    """Section texts in the requested language (falls back to the original per field)."""
    base = {f: getattr(p, f) or "" for f in TEXT_FIELDS}
    base["job_title"] = p.job_title
    if lang and lang != p.language:
        tr = next((t for t in p.translations if t.language == lang), None)
        if tr:
            for k, v in (tr.fields or {}).items():
                if v:
                    base[k] = v
    return base


def collaboration_text(p: models.JobProfile, texts: dict) -> str:
    if texts.get("collaboration_text"):
        return texts["collaboration_text"]
    c = p.collaboration or {}
    parts = [("Direct reports", "direct_reports"), ("Matrix reports to", "matrix_reports"),
             ("Key customers", "key_customers"), ("Key suppliers", "key_suppliers"), ("Relations", "relations")]
    return "\n".join(f"{label}: {c[key]}" for label, key in parts if c.get(key))


def signers(p: models.JobProfile) -> list[dict]:
    """Signature events (digital signoff trail)."""
    return [
        {"actor": e.actor, "role": e.actor_role, "state": e.to_state, "at": e.created_at, "hash": e.signature}
        for e in p.workflow_events if e.signature
    ]


def profile_to_dict(p: models.JobProfile) -> dict:
    data = serialize_profile(p)
    data.update(
        id=p.id, status=p.status, version=p.version, level=_grade(p),
        approved_date=p.approved_date.isoformat() if p.approved_date else None,
        next_review_date=p.next_review_date.isoformat() if p.next_review_date else None,
        signatures=[{**s, "at": s["at"].isoformat()} for s in signers(p)],
    )
    return data


def to_json(p: models.JobProfile) -> bytes:
    return json.dumps(profile_to_dict(p), indent=2, ensure_ascii=False, default=str).encode("utf-8")


# ------------------------------------------------------------------- Word
def _set_rtl(paragraph) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    ppr.append(OxmlElement("w:bidi"))
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def _docx_section(document, heading: str, body: str, rtl: bool = False):
    table = document.add_table(rows=2, cols=1)
    table.style = "Table Grid"
    head = table.rows[0].cells[0].paragraphs[0]
    run = head.add_run(heading)
    run.bold = True
    run.font.size = Pt(11)
    para = table.rows[1].cells[0].paragraphs[0]
    para.add_run(body or "—").font.size = Pt(10)
    if rtl:
        _set_rtl(head)
        _set_rtl(para)
    document.add_paragraph().paragraph_format.space_after = Pt(2)


def _docx_table(document, headers: list[str], rows: list[list[str]]):
    table = document.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    for col, text in enumerate(headers):
        table.rows[0].cells[col].paragraphs[0].add_run(text).bold = True
    for r, row in enumerate(rows, start=1):
        for c, value in enumerate(row):
            table.rows[r].cells[c].text = str(value if value is not None else "")
    document.add_paragraph()


def to_docx(p: models.JobProfile, lang: str | None = None) -> bytes:
    """Replicates the official template: header block, boxed sections,
    Job Requirements + Competencies groups and the Signoff grid."""
    texts = text_for(p, lang)
    rtl = (lang or p.language) in RTL_LANGS
    document = Document()
    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("JOB PROFILE")
    run.bold = True
    run.font.size = Pt(15)
    run.font.color.rgb = RGBColor(0x1A, 0x1A, 0x1A)
    sub = document.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.add_run("Organization Architecture, HR").font.size = Pt(9)

    header = document.add_table(rows=2, cols=3)
    header.style = "Table Grid"
    cells = [
        ("Title of Position:", texts["job_title"]), ("Location of the Job:", p.location), ("Reports to:", p.reports_to),
        ("Number of subordinates:", str(p.direct_reports)), ("Level:", _grade(p)), ("Job Code:", p.job_code),
    ]
    for idx, (label, value) in enumerate(cells):
        para = header.rows[idx // 3].cells[idx % 3].paragraphs[0]
        para.add_run(label + "\n").bold = True
        para.add_run(value or "—").font.size = Pt(10)
    document.add_paragraph()

    for heading, attr in TEMPLATE_SECTIONS:
        body = collaboration_text(p, texts) if attr == "collaboration_text" else texts.get(attr, "")
        if attr == "responsibilities_text" and not body:
            body = "\n".join(f"{i}. {r.text}" for i, r in enumerate(p.responsibilities, 1))
        _docx_section(document, heading, body, rtl)

    document.add_paragraph().add_run("Job Requirements").bold = True
    for heading, attr in REQUIREMENT_SECTIONS:
        _docx_section(document, heading, texts.get(attr, ""), rtl)
    other_quals = [q for q in p.qualifications if q.qual_type not in ("education", "experience", "training")]
    if other_quals:
        _docx_table(document, ["Type", "Requirement", "Mandatory"],
                    [[QUAL_LABELS.get(q.qual_type, q.qual_type), q.text, "Yes" if q.mandatory else "Preferred"] for q in other_quals])

    document.add_paragraph().add_run("Competencies").bold = True
    tech = [pc for pc in p.profile_competencies if pc.competency and pc.competency.comp_type != "Behavioral"]
    if tech:
        _docx_table(document, ["Title", "Type", "Required level", "Desired level", "Importance"],
                    [[pc.competency.name, pc.competency.category or pc.competency.comp_type, pc.required_level, pc.desired_level, pc.importance] for pc in tech])
    behavioral = [pc.competency.name for pc in p.profile_competencies if pc.competency and pc.competency.comp_type == "Behavioral"]
    _docx_section(document, "Behavioral Competencies", "\n".join(f"• {b}" for b in behavioral) or texts.get("behavioral_text", ""), rtl)

    if p.profile_skills:
        _docx_table(document, ["Skill", "Requirement", "Level (1-5)"], [[s.skill.name, s.requirement, s.level] for s in p.profile_skills])
    if p.kpis:
        _docx_table(document, ["KPI", "Type", "Weight %", "Owner", "Measurement"],
                    [[k.name, k.kpi_type, k.weight if k.weight is not None else "", k.owner, k.measurement_method] for k in p.kpis])
    if p.authority_matrix:
        _docx_table(document, ["Area", "Authority", "Limit"],
                    [[a.get("area", ""), a.get("authority", ""), a.get("limit", "")] for a in p.authority_matrix if isinstance(a, dict)])
    if p.learning_items:
        _docx_table(document, ["Learning", "Type", "Notes"], [[l.title, l.item_type.replace("_", " "), l.description] for l in p.learning_items])

    for heading, attr in TAIL_SECTIONS:
        _docx_section(document, heading, texts.get(attr, ""), rtl)

    sigs = {s["state"]: s for s in signers(p)}
    grid = document.add_table(rows=3, cols=3)
    grid.style = "Table Grid"
    grid.rows[0].cells[0].merge(grid.rows[0].cells[2])
    grid.rows[0].cells[0].paragraphs[0].add_run("Signoff").bold = True
    labels = ["Line Manager:", "Functional Manager:", "OA:", "HoD:", "CHRO: (if required)", "CEO/COO: (if required)"]
    for idx, label in enumerate(labels):
        grid.rows[1 + idx // 3].cells[idx % 3].text = label
    if sigs:
        document.add_paragraph().add_run("Digital signatures").bold = True
        _docx_table(document, ["Signed by", "Role", "Stage reached", "When (UTC)", "Content hash"],
                    [[s["actor"], s["role"], s["state"], s["at"].strftime("%Y-%m-%d %H:%M"), (s["hash"] or "")[:16]] for s in sigs.values()])

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# -------------------------------------------------------------------- PDF
class _PDF(FPDF):
    pass


def _has_rtl(text: str) -> bool:
    return bool(_RTL_CHARS.search(text or ""))


def _pdf_setup() -> tuple[_PDF, bool]:
    pdf = _PDF()
    pdf.set_auto_page_break(auto=True, margin=14)
    unicode_ok = False
    regular, bold = FONT_DIR / "DejaVuSans.ttf", FONT_DIR / "DejaVuSans-Bold.ttf"
    if regular.exists() and bold.exists():
        pdf.add_font("DejaVu", "", str(regular))
        pdf.add_font("DejaVu", "B", str(bold))
        unicode_ok = True
    return pdf, unicode_ok


def _pdf_safe(text: str, unicode_ok: bool) -> str:
    text = text or "—"
    if not unicode_ok:
        text = text.encode("latin-1", "replace").decode("latin-1")
    # fpdf cannot wrap a single word longer than the line; soft-break very long tokens
    return " ".join(w if len(w) <= 60 else " ".join(w[i:i + 60] for i in range(0, len(w), 60)) for w in text.split(" "))


def to_pdf(p: models.JobProfile, lang: str | None = None) -> bytes:
    try:
        return _build_pdf(p, lang, shaping=True)
    except Exception:  # text shaping (HarfBuzz) unavailable or failed: plain rendering
        return _build_pdf(p, lang, shaping=False)


def _build_pdf(p: models.JobProfile, lang: str | None, shaping: bool) -> bytes:
    texts = text_for(p, lang)
    pdf, uni = _pdf_setup()
    family = "DejaVu" if uni else "Helvetica"
    pdf.add_page()
    pdf.set_fill_color(255, 203, 5)
    pdf.rect(0, 0, 210, 16, style="F")
    pdf.set_font(family, "B", 13)
    pdf.set_y(4)
    pdf.cell(0, 8, "JOB PROFILE", align="C")
    pdf.ln(14)

    def write(text: str, size: float, style: str = "", line: float = 5.0, fill: bool = False):
        text = _pdf_safe(text, uni)
        rtl = uni and shaping and _has_rtl(text)
        if shaping and uni:
            pdf.set_text_shaping(True, direction="rtl" if rtl else None)
        pdf.set_font(family, style, size)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(0, line, text, align="R" if rtl else "L", fill=fill, new_x="LMARGIN", new_y="NEXT")

    write(texts["job_title"], 14, "B", 7)
    write(f"Location: {p.location}  |  Reports to: {p.reports_to}  |  Subordinates: {p.direct_reports}  |  "
          f"Level: {_grade(p)}  |  Code: {p.job_code}  |  Status: {p.status} (rev {p.version})", 9)
    pdf.ln(2)
    pdf.set_fill_color(240, 240, 240)

    def section(heading: str, body: str):
        write(heading, 11, "B", 7, fill=True)
        write((body or "—")[:6000], 9, "", 4.6)
        pdf.ln(1.5)

    for heading, attr in TEMPLATE_SECTIONS:
        body = collaboration_text(p, texts) if attr == "collaboration_text" else texts.get(attr, "")
        if attr == "responsibilities_text" and not body:
            body = "\n".join(f"{i}. {r.text}" for i, r in enumerate(p.responsibilities, 1))
        section(heading, body)
    for heading, attr in REQUIREMENT_SECTIONS:
        section(heading, texts.get(attr, ""))
    other = [q for q in p.qualifications if q.qual_type not in ("education", "experience", "training")]
    if other:
        section("Other qualifications", "\n".join(f"- {QUAL_LABELS.get(q.qual_type, q.qual_type)}: {q.text}" for q in other))
    tech = [pc for pc in p.profile_competencies if pc.competency and pc.competency.comp_type != "Behavioral"]
    section("Competencies", "\n".join(f"- {pc.competency.name} ({pc.competency.category or pc.competency.comp_type}) - {pc.required_level}" for pc in tech))
    behavioral = [pc.competency.name for pc in p.profile_competencies if pc.competency and pc.competency.comp_type == "Behavioral"]
    section("Behavioral Competencies", "\n".join(f"- {b}" for b in behavioral) or texts.get("behavioral_text", ""))
    if p.profile_skills:
        section("Skills matrix", "\n".join(f"- {s.skill.name} [{s.requirement}] level {s.level}/5" for s in p.profile_skills))
    if p.kpis:
        section("KPIs", "\n".join(f"- {k.name} ({k.kpi_type}){f' - {k.weight:g}%' if k.weight is not None else ''}" for k in p.kpis))
    if p.learning_items:
        section("Learning & development", "\n".join(f"- {l.title} ({l.item_type.replace('_', ' ')})" for l in p.learning_items))
    for heading, attr in TAIL_SECTIONS:
        section(heading, texts.get(attr, ""))
    sig_lines = [f"{s['actor']} ({s['role']}) signed at stage '{s['state']}' on {s['at']:%Y-%m-%d %H:%M} UTC  [{(s['hash'] or '')[:12]}]" for s in signers(p)]
    section("Signoff", "\n".join(sig_lines) or "Line Manager | Functional Manager | OA | HoD | CHRO (if required) | CEO/COO (if required)")
    return bytes(pdf.output())


# ------------------------------------------------------------- PowerPoint
def to_pptx(p: models.JobProfile, lang: str | None = None) -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor as PRGB
    from pptx.util import Inches, Pt as PPt

    texts = text_for(p, lang)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]

    def slide(title: str):
        s = prs.slides.add_slide(blank)
        bar = s.shapes.add_shape(1, 0, 0, prs.slide_width, Inches(0.25))
        bar.fill.solid()
        bar.fill.fore_color.rgb = PRGB(0xFF, 0xCB, 0x05)
        bar.line.fill.background()
        box = s.shapes.add_textbox(Inches(0.6), Inches(0.45), Inches(12), Inches(0.9))
        box.text_frame.text = title
        box.text_frame.paragraphs[0].font.size = PPt(28)
        box.text_frame.paragraphs[0].font.bold = True
        return s

    def bullets(s, items: list[str], top: float = 1.5, size: int = 16):
        box = s.shapes.add_textbox(Inches(0.6), Inches(top), Inches(12.1), Inches(5.6))
        tf = box.text_frame
        tf.word_wrap = True
        for i, item in enumerate(items[:12]):
            para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            para.text = item[:220]
            para.font.size = PPt(size)
            para.space_after = PPt(6)

    s = slide(texts["job_title"])
    bullets(s, [f"Level {_grade(p)}  |  {p.division.name if p.division else '—'}  |  {p.location or '—'}",
                f"Reports to: {p.reports_to or '—'}  |  Subordinates: {p.direct_reports}",
                f"Status: {p.status}  |  Job code: {p.job_code or '—'}", "", (texts.get("mission") or "")[:600]], size=18)
    s = slide("Responsibilities")
    bullets(s, [r.text for r in p.responsibilities] or [(texts.get("responsibilities_text") or "—")[:600]], size=15)
    tech = [f"{pc.competency.name} - {pc.required_level}" for pc in p.profile_competencies if pc.competency and pc.competency.comp_type != "Behavioral"]
    behavioral = [pc.competency.name for pc in p.profile_competencies if pc.competency and pc.competency.comp_type == "Behavioral"]
    s = slide("Competencies")
    bullets(s, (tech[:9] or ["—"]) + (["Behavioral: " + ", ".join(behavioral)] if behavioral else []), size=15)
    s = slide("Requirements & success measures")
    bullets(s, [f"Education: {texts.get('education_text') or '—'}", f"Experience: {texts.get('experience_text') or '—'}",
                f"Performance standards: {texts.get('performance_standards') or '—'}"] +
            [f"KPI: {k.name}" + (f" ({k.weight:g}%)" if k.weight is not None else "") for k in p.kpis[:6]], size=15)
    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


# ------------------------------------------------------- bulk Excel / CSV
EXPORT_COLUMNS = [
    ("Job Title", "job_title"), ("Job Code", "job_code"), ("Division", "division"), ("Department", "department"),
    ("Location", "location"), ("Reports To", "reports_to"), ("Subordinates", "direct_reports"), ("Level", "level"),
    ("Role Family", "role_family"), ("Job Family", "job_family"), ("Status", "status"), ("Version", "version"),
    ("Template", "is_template"), ("Mission", "mission"), ("Context", "context"), ("Education", "education_text"),
    ("Experience", "experience_text"), ("Trainings", "trainings_text"), ("Working Conditions", "working_conditions"),
    ("Performance Standards", "performance_standards"),
]


def _flat(p: models.JobProfile) -> list:
    data = profile_to_dict(p)
    return [str(data.get(key, "") if data.get(key) is not None else "")[:32000] for _, key in EXPORT_COLUMNS]


def profiles_to_xlsx(profiles: list[models.JobProfile]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Job Profiles"
    ws.append([label for label, _ in EXPORT_COLUMNS])
    for p in profiles:
        ws.append(_flat(p))
    ws.freeze_panes = "A2"
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def profiles_to_csv(profiles: list[models.JobProfile]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([label for label, _ in EXPORT_COLUMNS])
    for p in profiles:
        writer.writerow(_flat(p))
    return ("﻿" + out.getvalue()).encode("utf-8")  # BOM so Excel opens UTF-8 correctly


IMPORT_TEMPLATE_COLUMNS = [
    "Title of Position", "Job Code", "Location of the Job", "Reports to", "Number of Subordinates", "Level",
    "Mission", "Context", "Roles & Responsibilities", "Collaboration", "Authorities", "Education", "Experience",
    "Technical Competencies", "Behavioral Competencies", "Trainings", "General Working Condition",
    "Performance Standards", "Division", "Job Family", "Role Family",
]


def import_template_xlsx() -> bytes:
    """Blank bulk-upload template (the importer reads columns by header name)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Job_Profile_Data"
    ws.append(IMPORT_TEMPLATE_COLUMNS)
    ws.append([
        "Example Senior Specialist", "", "Network - Transmission Planning", "Example Manager", "0", "3",
        "One-paragraph mission statement.", "Business context.",
        "Responsibility one. Responsibility two. Responsibility three.",
        "Direct Reports: None Matrix Reports to: None Key Customers: Operations Key Suppliers: Vendors",
        "As per Delegation of authority", "BSc Degree in a related field", "Minimum of 5 years of experience",
        "Network Planning and Design Specialized Knowledge Advanced English Literacy General Business Knowledge Intermediate",
        "Lead with Care\nCollaborate with Agility", "Relevant technical courses", "General working conditions",
        "As per performance agreement", "Network Group", "Network Planning", "Network",
    ])
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 24
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
