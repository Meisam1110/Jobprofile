"""Import a single job profile from a Word document (official template layout
or a free-form document) or from a PDF / plain-text file.

Returns a *draft* (ProfileCreate-shaped dict) for review in the editor — it is
never saved automatically.
"""
from __future__ import annotations

import io
import re

from docx import Document

from .importer import (
    clean,
    normalize_grade,
    parse_behavioral_competencies,
    parse_collaboration,
    parse_int,
    parse_technical_competencies,
    split_sentences,
)

SECTION_MAP = {
    "mission": "mission", "position summary": "mission", "purpose": "mission", "job purpose": "mission",
    "context": "context",
    "roles & responsibilities": "responsibilities", "roles and responsibilities": "responsibilities",
    "responsibilities": "responsibilities", "key responsibilities": "responsibilities",
    "collaboration": "collaboration", "relationships": "collaboration",
    "authorities": "authorities", "authority": "authorities",
    "education": "education", "experience": "experience",
    "technical competencies": "technical", "behavioral competencies": "behavioral",
    "behavioural competencies": "behavioral",
    "trainings": "trainings", "training": "trainings",
    "general working condition": "working_conditions", "general working conditions": "working_conditions",
    "working conditions": "working_conditions",
    "performance standards": "performance",
}
HEADER_LABELS = {
    "title of position": "job_title", "job title": "job_title", "location of the job": "location",
    "reports to": "reports_to", "number of subordinates": "direct_reports", "level": "level",
    "job code": "job_code",
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[:：]+\s*$", "", text.strip().lower()))


def _cell_text(cell) -> str:
    return "\n".join(p.text for p in cell.paragraphs if p.text.strip()).strip()


def _nested_rows(cell) -> list[list[str]]:
    rows = []
    for table in cell.tables:
        for row in table.rows:
            rows.append([_cell_text(c) for c in row.cells])
    return rows


def parse_docx(content: bytes) -> dict:
    doc = Document(io.BytesIO(content))
    fields: dict[str, str] = {}
    tech_rows: list[list[str]] = []
    warnings: list[str] = []

    for table in doc.tables:
        n_rows, n_cols = len(table.rows), len(table.columns)
        first = _cell_text(table.rows[0].cells[0]) if n_rows else ""
        # Header block: cells like "Title of Position:\nValue"
        header_hits = 0
        for row in table.rows:
            for cell in row.cells:
                text = _cell_text(cell)
                label, _, value = text.partition("\n")
                key = HEADER_LABELS.get(_norm(label))
                if key and (key not in fields or not fields[key]):
                    fields[key] = value.strip()
                    header_hits += 1
        if header_hits:
            continue
        # Boxed section: heading row + body row
        key = SECTION_MAP.get(_norm(first))
        if key and n_rows >= 2:
            body_cell = table.rows[1].cells[0]
            fields[key] = _cell_text(body_cell)
            nested = _nested_rows(body_cell)
            if key == "technical" and nested:
                tech_rows = nested
            continue
        if key and n_rows == 1:
            continue  # heading-only banner ("Job Requirements", "Competencies")

    # Free-form fallback: headings in paragraphs
    if not fields.get("mission") and not fields.get("responsibilities"):
        current = None
        buckets: dict[str, list[str]] = {}
        for para in doc.paragraphs:
            text = para.text.strip()
            if not text:
                continue
            heading_key = SECTION_MAP.get(_norm(text))
            if heading_key:
                current = heading_key
                buckets.setdefault(current, [])
            elif current:
                buckets[current].append(text)
        for k, lines in buckets.items():
            fields.setdefault(k, "\n".join(lines))
        if not buckets:
            fields["_raw_text"] = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
            warnings.append("No recognizable sections found; the text was kept as raw content.")

    draft: dict = {
        "job_title": fields.get("job_title", "").strip(),
        "location": fields.get("location", ""),
        "reports_to": fields.get("reports_to", ""),
        "direct_reports": parse_int(fields.get("direct_reports", "")),
        "job_code": fields.get("job_code", ""),
        "grade_code": normalize_grade(fields.get("level", "")),
        "org_level": fields.get("level", ""),
        "mission": fields.get("mission", ""),
        "context": fields.get("context", ""),
        "responsibilities_text": fields.get("responsibilities", ""),
        "responsibilities": [{"text": s, "sort_order": i} for i, s in enumerate(split_sentences(fields.get("responsibilities", ""))[:40])],
        "collaboration_text": fields.get("collaboration", ""),
        "collaboration": parse_collaboration(fields.get("collaboration", "")),
        "authorities_text": fields.get("authorities", ""),
        "education_text": fields.get("education", ""),
        "experience_text": fields.get("experience", ""),
        "trainings_text": fields.get("trainings", ""),
        "behavioral_text": fields.get("behavioral", ""),
        "working_conditions": fields.get("working_conditions", ""),
        "performance_standards": fields.get("performance", ""),
    }
    competencies = []
    for row in tech_rows:
        if len(row) >= 3 and row[0].strip().lower() not in ("title", "competency name", "item", "row", ""):
            competencies.append({"name": row[0].strip(), "comp_type": "Technical", "category": row[1].strip(), "required_level": row[2].strip()})
    if not competencies:
        for c in parse_technical_competencies(fields.get("technical", "")):
            competencies.append({"name": c["name"], "comp_type": "Technical", "category": c["category"], "required_level": c["required_level"]})
    for name in parse_behavioral_competencies(fields.get("behavioral", "")):
        competencies.append({"name": name, "comp_type": "Behavioral", "required_level": "Expected"})
    draft["competencies"] = competencies
    quals = []
    for qtype, key in (("education", "education"), ("experience", "experience"), ("training", "trainings")):
        if fields.get(key):
            quals.append({"qual_type": qtype, "text": fields[key]})
    draft["qualifications"] = quals
    if fields.get("_raw_text"):
        draft["_raw_text"] = fields["_raw_text"]
    if not draft["job_title"]:
        warnings.append("No job title was found - please enter one.")
    return {"draft": draft, "warnings": warnings}


def extract_text(filename: str, content: bytes) -> str:
    """Plain text from a PDF / txt / md file (for AI-assisted conversion)."""
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content))
        return clean("\n".join((page.extract_text() or "") for page in reader.pages))
    return clean(content.decode("utf-8", errors="replace"))
