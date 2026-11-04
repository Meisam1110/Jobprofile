"""Key/value settings stored in the database, with sensible defaults."""
from __future__ import annotations

import copy

from sqlalchemy.orm import Session

from .. import models

GRADE_SCALE = [
    ("1", "Support"),
    ("2", "Professional"),
    ("2H", "Senior Professional"),
    ("3", "Specialist / Manager"),
    ("3H", "Lead Specialist / Senior Manager"),
    ("4", "General Manager / Executive"),
    ("5", "C-Level"),
]

DEFAULT_WORKFLOW = {
    # role = minimum role that may act (approve/reject) at that stage
    "stages": [
        {"name": "Under Review", "enabled": True, "role": "manager"},
        {"name": "HR Review", "enabled": True, "role": "hr"},
        {"name": "Business Review", "enabled": True, "role": "manager"},
        {"name": "Organization Design Review", "enabled": True, "role": "hr"},
        {"name": "Compensation Review", "enabled": True, "role": "hr"},
        {"name": "Executive Approval", "enabled": True, "role": "oa"},
    ],
    # who gives the FINAL approval (the step that publishes). With strict on, only this exact role may.
    "final_approval_role": "oa",
    "final_approval_strict": True,
    "require_signature_on_publish": True,
    "review_cycle_months": 24,
}

# Job-evaluation scale: factor weights and the points -> grade mapping.
DEFAULT_EVALUATION = {
    "factors": [
        {"key": "knowhow", "label": "Know-how (knowledge, breadth, people skills)", "weight": 0.35},
        {"key": "problem_solving", "label": "Problem solving (thinking environment & challenge)", "weight": 0.30},
        {"key": "accountability", "label": "Accountability (freedom to act, impact, magnitude)", "weight": 0.35},
    ],
    # factor scores are 1-5; weighted score is mapped to a grade by these upper bounds (inclusive)
    "bands": [
        {"max": 1.4, "grade": "1"},
        {"max": 2.0, "grade": "2"},
        {"max": 2.5, "grade": "2H"},
        {"max": 3.2, "grade": "3"},
        {"max": 3.7, "grade": "3H"},
        {"max": 4.4, "grade": "4"},
        {"max": 5.0, "grade": "5"},
    ],
}

DEFAULTS: dict[str, dict] = {"workflow": DEFAULT_WORKFLOW, "evaluation": DEFAULT_EVALUATION, "branding": {"org_name": ""}}


def get_setting(db: Session, key: str, default: dict | None = None) -> dict:
    row = db.get(models.Setting, key)
    if row is not None and row.value:
        return row.value
    if default is not None:
        return copy.deepcopy(default)
    return copy.deepcopy(DEFAULTS.get(key, {}))


def set_setting(db: Session, key: str, value: dict) -> None:
    row = db.get(models.Setting, key)
    if row is None:
        db.add(models.Setting(key=key, value=value))
    else:
        row.value = value


def seed_reference_data(db: Session) -> None:
    """Create the minimum configuration the app needs to work: the grade
    scale. No profiles, people, competencies or accounts are ever created."""
    if db.query(models.Grade).count() == 0:
        for rank, (code, band) in enumerate(GRADE_SCALE, start=1):
            db.add(models.Grade(code=code, rank=rank, band=band))
        db.commit()
