"""Normalized data model — the job profile is the master record.

  OrgUnit ─┬─ JobProfile ─┬─ Responsibility / ProfileKPI / Qualification / LearningItem
  RoleFamily┤             ├─ ProfileCompetency ── Competency
  JobFamily ┤             ├─ ProfileSkill ─────── Skill
  Grade ────┘             ├─ CareerPath (from/to) / SuccessionEntry ── Employee
                          ├─ ProfileVersion / WorkflowEvent / ChangeRequest
                          ├─ ProfileTranslation / Attachment
  Employee ── Position ── OrgUnit      User / ApiKey / Setting / Webhook / AuditLog / Notification
"""
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    """Naive UTC timestamp (the schema stores naive UTC everywhere)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------- taxonomy
class OrgUnit(Base):
    """Division / department / team hierarchy."""

    __tablename__ = "org_units"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    code: Mapped[str] = mapped_column(String(32), index=True, default="")
    unit_type: Mapped[str] = mapped_column(String(32), default="department")  # division|department|team
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"), nullable=True)
    external_id: Mapped[str] = mapped_column(String(64), default="", index=True)  # id in the source system (IFS)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    parent = relationship("OrgUnit", remote_side=[id], backref="children")
    __table_args__ = (UniqueConstraint("name", "unit_type", name="uq_orgunit_name_type"),)


class RoleFamily(Base):
    __tablename__ = "role_families"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")


class JobFamily(Base):
    __tablename__ = "job_families"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    role_family_id: Mapped[int | None] = mapped_column(ForeignKey("role_families.id"), nullable=True)
    role_family = relationship("RoleFamily", backref="job_families")


class Grade(Base):
    """Level structure: 1, 2, 2H, 3, 3H, 4, 5 (editable by admins)."""

    __tablename__ = "grades"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True)
    rank: Mapped[int] = mapped_column(Integer, default=0)
    band: Mapped[str] = mapped_column(String(64), default="")
    description: Mapped[str] = mapped_column(Text, default="")


class Competency(Base):
    __tablename__ = "competencies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    # Technical | Behavioral | Leadership | Digital | AI | Future
    comp_type: Mapped[str] = mapped_column(String(32), default="Technical", index=True)
    category: Mapped[str] = mapped_column(String(64), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    # library fields: a stable code, Persian/English names and definitions, owner, lifecycle and version
    code: Mapped[str] = mapped_column(String(64), default="", index=True)
    name_fa: Mapped[str] = mapped_column(String(255), default="")
    name_en: Mapped[str] = mapped_column(String(255), default="")
    definition_fa: Mapped[str] = mapped_column(Text, default="")
    definition_en: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    owner: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)  # proposed | in_review | active | retired
    version: Mapped[int] = mapped_column(Integer, default=1)
    replaced_by_id: Mapped[int | None] = mapped_column(ForeignKey("competencies.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    levels = relationship("CompetencyLevel", back_populates="competency", cascade="all, delete-orphan", order_by="CompetencyLevel.rank")
    __table_args__ = (UniqueConstraint("name", "comp_type", name="uq_comp_name_type"),)


class Skill(Base):
    __tablename__ = "skills"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    category: Mapped[str] = mapped_column(String(64), default="")


# ------------------------------------------------------------- job profile
class JobProfile(Base):
    __tablename__ = "job_profiles"
    id: Mapped[int] = mapped_column(primary_key=True)

    # Module 2 — Job Information
    job_title: Mapped[str] = mapped_column(String(255), index=True)
    job_title_en: Mapped[str] = mapped_column(String(255), default="")
    owner: Mapped[str] = mapped_column(String(128), default="", index=True)  # content owner (reviews, escalations)
    search_text: Mapped[str] = mapped_column(Text, default="")  # normalised text (ی/ي, ک/ك, half-spaces, digits) for searching; kept by an ORM event
    job_code: Mapped[str] = mapped_column(String(64), default="", index=True)
    position_code: Mapped[str] = mapped_column(String(64), default="")
    sub_family: Mapped[str] = mapped_column(String(255), default="")
    band: Mapped[str] = mapped_column(String(64), default="")
    org_level: Mapped[str] = mapped_column(String(64), default="")
    location: Mapped[str] = mapped_column(String(255), default="")
    employment_type: Mapped[str] = mapped_column(String(64), default="Full-time")
    reports_to: Mapped[str] = mapped_column(String(255), default="")
    direct_reports: Mapped[int] = mapped_column(Integer, default=0)
    job_category: Mapped[str] = mapped_column(String(128), default="")
    flsa_status: Mapped[str] = mapped_column(String(64), default="")
    language: Mapped[str] = mapped_column(String(16), default="en")

    role_family_id: Mapped[int | None] = mapped_column(ForeignKey("role_families.id"), nullable=True)
    job_family_id: Mapped[int | None] = mapped_column(ForeignKey("job_families.id"), nullable=True)
    grade_id: Mapped[int | None] = mapped_column(ForeignKey("grades.id"), nullable=True)
    division_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"), nullable=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"), nullable=True)

    # Module 3 — Job Purpose
    mission: Mapped[str] = mapped_column(Text, default="")
    context: Mapped[str] = mapped_column(Text, default="")
    business_value: Mapped[str] = mapped_column(Text, default="")
    success_definition: Mapped[str] = mapped_column(Text, default="")

    # Template sections kept verbatim
    responsibilities_text: Mapped[str] = mapped_column(Text, default="")
    collaboration_text: Mapped[str] = mapped_column(Text, default="")
    authorities_text: Mapped[str] = mapped_column(Text, default="")
    education_text: Mapped[str] = mapped_column(Text, default="")
    experience_text: Mapped[str] = mapped_column(Text, default="")
    trainings_text: Mapped[str] = mapped_column(Text, default="")
    behavioral_text: Mapped[str] = mapped_column(Text, default="")
    working_conditions: Mapped[str] = mapped_column(Text, default="")
    performance_standards: Mapped[str] = mapped_column(Text, default="")

    # Structured blocks
    collaboration: Mapped[dict] = mapped_column(JSON, default=dict)  # Module 9
    authority_matrix: Mapped[list] = mapped_column(JSON, default=list)  # Module 10 [{area, authority, limit}]
    success_profile: Mapped[dict] = mapped_column(JSON, default=dict)  # Module 12
    work_conditions: Mapped[dict] = mapped_column(JSON, default=dict)  # Module 14
    signoff: Mapped[dict] = mapped_column(JSON, default=dict)
    custom_fields: Mapped[dict] = mapped_column(JSON, default=dict)
    evaluation: Mapped[dict] = mapped_column(JSON, default=dict)  # job-evaluation factor scores

    # Lifecycle
    status: Mapped[str] = mapped_column(String(32), default="Draft", index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_template: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    document_version: Mapped[str] = mapped_column(String(32), default="1.0")
    approved_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_review_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source_file: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    created_by: Mapped[str] = mapped_column(String(128), default="system")
    updated_by: Mapped[str] = mapped_column(String(128), default="system")

    role_family = relationship("RoleFamily")
    job_family = relationship("JobFamily")
    grade = relationship("Grade")
    division = relationship("OrgUnit", foreign_keys=[division_id])
    department = relationship("OrgUnit", foreign_keys=[department_id])

    responsibilities = relationship(
        "Responsibility", back_populates="profile", cascade="all, delete-orphan", order_by="Responsibility.sort_order"
    )
    kpis = relationship("ProfileKPI", back_populates="profile", cascade="all, delete-orphan")
    profile_competencies = relationship(
        "ProfileCompetency", back_populates="profile", cascade="all, delete-orphan"
    )
    profile_skills = relationship("ProfileSkill", back_populates="profile", cascade="all, delete-orphan")
    qualifications = relationship("Qualification", back_populates="profile", cascade="all, delete-orphan")
    learning_items = relationship("LearningItem", back_populates="profile", cascade="all, delete-orphan")
    versions = relationship(
        "ProfileVersion", back_populates="profile", cascade="all, delete-orphan", order_by="ProfileVersion.version_no"
    )
    workflow_events = relationship(
        "WorkflowEvent", back_populates="profile", cascade="all, delete-orphan", order_by="WorkflowEvent.created_at"
    )
    attachments = relationship("Attachment", back_populates="profile", cascade="all, delete-orphan")
    translations = relationship("ProfileTranslation", back_populates="profile", cascade="all, delete-orphan")


class Responsibility(Base):
    """Module 4 — responsibilities with % of time, cadence and authority."""

    __tablename__ = "responsibilities"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    text: Mapped[str] = mapped_column(Text)
    pct_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    frequency: Mapped[str] = mapped_column(String(32), default="")  # daily|weekly|monthly|quarterly|adhoc
    key_tasks: Mapped[str] = mapped_column(Text, default="")
    deliverables: Mapped[str] = mapped_column(Text, default="")
    decision_authority: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    profile = relationship("JobProfile", back_populates="responsibilities")


class ProfileKPI(Base):
    """Module 5 — KPI management."""

    __tablename__ = "profile_kpis"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    kpi_type: Mapped[str] = mapped_column(String(32), default="Individual")  # Individual|Team|Department|Strategic
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)
    owner: Mapped[str] = mapped_column(String(128), default="")
    formula: Mapped[str] = mapped_column(Text, default="")
    measurement_method: Mapped[str] = mapped_column(Text, default="")
    profile = relationship("JobProfile", back_populates="kpis")


class ProfileCompetency(Base):
    """Module 6 — competency requirements per profile."""

    __tablename__ = "profile_competencies"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    competency_id: Mapped[int] = mapped_column(ForeignKey("competencies.id"), index=True)
    required_level: Mapped[str] = mapped_column(String(32), default="")
    desired_level: Mapped[str] = mapped_column(String(32), default="")
    importance: Mapped[str] = mapped_column(String(32), default="")
    assessment_method: Mapped[str] = mapped_column(String(128), default="")
    reason: Mapped[str] = mapped_column(Text, default="")  # why this competency / level (e.g. from the AI suggestion)
    responsibility_refs: Mapped[list] = mapped_column(JSON, default=list)  # sort_order of the responsibilities it relates to
    profile = relationship("JobProfile", back_populates="profile_competencies")
    competency = relationship("Competency")


class ProfileSkill(Base):
    """Module 8 — skills matrix (levels 1–5)."""

    __tablename__ = "profile_skills"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    skill_id: Mapped[int] = mapped_column(ForeignKey("skills.id"), index=True)
    requirement: Mapped[str] = mapped_column(String(16), default="required")  # required|preferred|future
    level: Mapped[int] = mapped_column(Integer, default=3)
    profile = relationship("JobProfile", back_populates="profile_skills")
    skill = relationship("Skill")


class Qualification(Base):
    """Module 7."""

    __tablename__ = "qualifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    # education|experience|certification|language|software|license|training|preferred
    qual_type: Mapped[str] = mapped_column(String(32), index=True)
    text: Mapped[str] = mapped_column(Text)
    mandatory: Mapped[bool] = mapped_column(Boolean, default=True)
    profile = relationship("JobProfile", back_populates="qualifications")


class CareerPath(Base):
    """Module 11 — career ladder/lattice edges between profiles."""

    __tablename__ = "career_paths"
    id: Mapped[int] = mapped_column(primary_key=True)
    from_profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    to_profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    path_type: Mapped[str] = mapped_column(String(16), default="next")  # next|lateral
    promotion_criteria: Mapped[str] = mapped_column(Text, default="")
    readiness_level: Mapped[str] = mapped_column(String(64), default="")
    auto: Mapped[bool] = mapped_column(Boolean, default=False)  # derived by the importer, not curated
    from_profile = relationship("JobProfile", foreign_keys=[from_profile_id])
    to_profile = relationship("JobProfile", foreign_keys=[to_profile_id])
    __table_args__ = (UniqueConstraint("from_profile_id", "to_profile_id", "path_type", name="uq_career_edge"),)


class LearningItem(Base):
    """Module 13 — learning & development linked to a profile."""

    __tablename__ = "learning_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    # mandatory_course|recommended_course|certification|learning_path|development_plan|coaching|mentoring
    item_type: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    profile = relationship("JobProfile", back_populates="learning_items")


class ProfileTranslation(Base):
    """Multi-language profiles: translated text fields per language."""

    __tablename__ = "profile_translations"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    language: Mapped[str] = mapped_column(String(16))
    fields: Mapped[dict] = mapped_column(JSON, default=dict)
    # per field: {source_hash, status: draft|needs_review|approved, manual: bool, by, at}
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str] = mapped_column(String(128), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    profile = relationship("JobProfile", back_populates="translations")
    __table_args__ = (UniqueConstraint("profile_id", "language", name="uq_profile_language"),)


class ProfileVersion(Base):
    __tablename__ = "profile_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON)
    change_note: Mapped[str] = mapped_column(Text, default="")
    changed_by: Mapped[str] = mapped_column(String(128), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # A published version is immutable and is what employees see. "Current" = the newest published version whose
    # effective_date has arrived; a newer one waiting for its date does not replace it early.
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    effective_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_by: Mapped[str] = mapped_column(String(128), default="")
    profile = relationship("JobProfile", back_populates="versions")
    __table_args__ = (UniqueConstraint("profile_id", "version_no", name="uq_profile_version"),)


class WorkflowEvent(Base):
    """Approval trail: transitions, comments, signatures."""

    __tablename__ = "workflow_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(32), default="transition")  # transition|comment|signature|edit
    from_state: Mapped[str] = mapped_column(String(32), default="")
    to_state: Mapped[str] = mapped_column(String(32), default="")
    actor: Mapped[str] = mapped_column(String(128), default="")
    actor_role: Mapped[str] = mapped_column(String(64), default="")
    comment: Mapped[str] = mapped_column(Text, default="")
    signature: Mapped[str] = mapped_column(String(255), default="")  # integrity hash of the signed content
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    profile = relationship("JobProfile", back_populates="workflow_events")


class ChangeRequest(Base):
    """Employee/manager suggestions for a profile, triaged by HR."""

    __tablename__ = "change_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    requested_by: Mapped[str] = mapped_column(String(128))
    section: Mapped[str] = mapped_column(String(64), default="")
    proposed_text: Mapped[str] = mapped_column(Text, default="")
    rationale: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open|accepted|rejected
    resolution_note: Mapped[str] = mapped_column(Text, default="")
    resolved_by: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    profile = relationship("JobProfile")


class Attachment(Base):
    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    filename: Mapped[str] = mapped_column(String(512))
    content_type: Mapped[str] = mapped_column(String(128), default="")
    path: Mapped[str] = mapped_column(String(1024))
    uploaded_by: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    profile = relationship("JobProfile", back_populates="attachments")


# ------------------------------------------------------------ organization
class Employee(Base):
    __tablename__ = "employees"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_no: Mapped[str] = mapped_column(String(32), unique=True)
    external_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    full_name: Mapped[str] = mapped_column(String(255), index=True)
    email: Mapped[str] = mapped_column(String(255), default="")
    job_title: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default="active")
    hire_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"), nullable=True)
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("job_profiles.id"), nullable=True, index=True)
    aspiration_profile_id: Mapped[int | None] = mapped_column(ForeignKey("job_profiles.id"), nullable=True)
    manager_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    skills: Mapped[list] = mapped_column(JSON, default=list)  # [{name, level 1-5}]
    org_unit = relationship("OrgUnit")
    profile = relationship("JobProfile", foreign_keys=[profile_id])
    aspiration_profile = relationship("JobProfile", foreign_keys=[aspiration_profile_id])
    manager = relationship("Employee", remote_side=[id])


class Position(Base):
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(primary_key=True)
    position_code: Mapped[str] = mapped_column(String(64), unique=True)
    external_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    title: Mapped[str] = mapped_column(String(255), default="")
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("job_profiles.id"), nullable=True, index=True)
    org_unit_id: Mapped[int | None] = mapped_column(ForeignKey("org_units.id"), nullable=True)
    incumbent_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    is_vacant: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="approved")  # approved|planned|frozen
    profile = relationship("JobProfile")
    org_unit = relationship("OrgUnit")
    incumbent = relationship("Employee")


class SuccessionEntry(Base):
    """Succession planning: who could take over a role, and when."""

    __tablename__ = "succession_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    readiness: Mapped[str] = mapped_column(String(32), default="1-2 years")  # Ready now|1-2 years|3+ years
    notes: Mapped[str] = mapped_column(Text, default="")
    added_by: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    profile = relationship("JobProfile")
    employee = relationship("Employee")
    __table_args__ = (UniqueConstraint("profile_id", "employee_id", name="uq_succession"),)


# ------------------------------------------------------------------ system
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(128), unique=True)
    full_name: Mapped[str] = mapped_column(String(255), default="")
    email: Mapped[str] = mapped_column(String(255), default="")
    role: Mapped[str] = mapped_column(String(32), default="employee")  # employee|manager|hr|oa|admin
    password_hash: Mapped[str] = mapped_column(String(255), default="")
    auth_source: Mapped[str] = mapped_column(String(16), default="local")  # local | ldap | oidc
    external_id: Mapped[str] = mapped_column(String(128), default="", index=True)  # stable directory id (survives user-name / e-mail changes)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_login: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    employee = relationship("Employee")


class ApiKey(Base):
    """Integration keys (HRIS, ATS, LMS, Power BI...) — only a hash is stored."""

    __tablename__ = "api_keys"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    prefix: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(128), unique=True)
    role: Mapped[str] = mapped_column(String(32), default="employee")  # employee = read-only
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_used: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Setting(Base):
    """Key/value configuration (workflow, evaluation scale, secrets...)."""

    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)


class CustomFieldDef(Base):
    """Dynamic metadata: admin-defined extra fields on job profiles."""

    __tablename__ = "custom_field_defs"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)  # storage key
    label: Mapped[str] = mapped_column(String(128))
    field_type: Mapped[str] = mapped_column(String(16), default="text")  # text|number|date|select|boolean
    options: Mapped[list] = mapped_column(JSON, default=list)
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    label_en: Mapped[str] = mapped_column(String(128), default="")
    help_fa: Mapped[str] = mapped_column(String(255), default="")
    help_en: Mapped[str] = mapped_column(String(255), default="")
    family_ids: Mapped[list] = mapped_column(JSON, default=list)  # job families it applies to (empty = every job)
    view_role: Mapped[str] = mapped_column(String(16), default="employee")  # minimum role that sees the value
    edit_role: Mapped[str] = mapped_column(String(16), default="hr")  # minimum role that edits it
    required_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # "required" applies from the next review on


class Webhook(Base):
    """Outbound event notifications (Teams/Slack-compatible 'text' + JSON data)."""

    __tablename__ = "webhooks"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    url: Mapped[str] = mapped_column(String(1024))
    events: Mapped[list] = mapped_column(JSON, default=list)  # [] = all events
    secret: Mapped[str] = mapped_column(String(128), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_status: Mapped[str] = mapped_column(String(64), default="")
    last_attempt: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(128), index=True)
    # review_due|approval_pending|profile_expired|competency_changed|grade_changed|
    # workflow_assigned|manager_review|employee_request|profile_published|change_resolved
    notif_type: Mapped[str] = mapped_column(String(32))
    message: Mapped[str] = mapped_column(Text)
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("job_profiles.id"), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[str] = mapped_column(String(128), index=True)
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str] = mapped_column(String(64), default="")
    entity_id: Mapped[str] = mapped_column(String(64), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class ProfilePresence(Base):
    """Advisory 'who is editing this profile right now' (heartbeat from the editor)."""

    __tablename__ = "profile_presence"
    __table_args__ = (UniqueConstraint("profile_id", "username", name="uq_presence"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id", ondelete="CASCADE"), index=True)
    username: Mapped[str] = mapped_column(String(128))
    full_name: Mapped[str] = mapped_column(String(255), default="")
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LoginFailure(Base):
    """Failed sign-in attempts, kept in the database so the throttle works across worker processes."""

    __tablename__ = "login_failures"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(255), index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Assignment(Base):
    """An employee holding a position for a period. Jobs, positions, employees and assignments are separate records:
    one job (profile) can be tied to many positions, and an employee's visible profile comes from a valid assignment."""

    __tablename__ = "assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"), index=True)
    start_date: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    end_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    employee = relationship("Employee")
    position = relationship("Position")


class UserScope(Base):
    """Org units a user covers (e.g. the units an HR business partner looks after); the whole sub-tree is included."""

    __tablename__ = "user_scopes"
    __table_args__ = (UniqueConstraint("user_id", "unit_id", name="uq_user_scope"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("org_units.id", ondelete="CASCADE"), index=True)


class CaptchaUse(Base):
    """Spent CAPTCHA challenges (a solved challenge works once)."""

    __tablename__ = "captcha_uses"
    nonce: Mapped[str] = mapped_column(String(64), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# ------------------------------------------------------------ competency library
class CompetencyLevel(Base):
    """What a level of a competency means, with observable behavioural indicators (Persian and English)."""

    __tablename__ = "competency_levels"
    __table_args__ = (UniqueConstraint("competency_id", "level", name="uq_comp_level"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    competency_id: Mapped[int] = mapped_column(ForeignKey("competencies.id", ondelete="CASCADE"), index=True)
    level: Mapped[str] = mapped_column(String(32))  # Basic | Intermediate | Advanced | Expert
    rank: Mapped[int] = mapped_column(Integer, default=1)
    definition_fa: Mapped[str] = mapped_column(Text, default="")
    definition_en: Mapped[str] = mapped_column(Text, default="")
    indicators: Mapped[list] = mapped_column(JSON, default=list)  # [{"fa": "...", "en": "..."}]
    competency = relationship("Competency", back_populates="levels")


class CompetencyTemplate(Base):
    """A suggested set of competencies for a job family and/or grade, importable into a profile and adjustable there."""

    __tablename__ = "competency_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True)
    job_family_id: Mapped[int | None] = mapped_column(ForeignKey("job_families.id"), nullable=True)
    grade_code: Mapped[str] = mapped_column(String(16), default="")
    items: Mapped[list] = mapped_column(JSON, default=list)  # [{code, level, importance}]
    created_by: Mapped[str] = mapped_column(String(128), default="")


class GlossaryTerm(Base):
    """Persian / English glossary for job titles, internal terms and competencies (used to check translations)."""

    __tablename__ = "glossary_terms"
    id: Mapped[int] = mapped_column(primary_key=True)
    fa: Mapped[str] = mapped_column(String(255), index=True)
    en: Mapped[str] = mapped_column(String(255), index=True)
    kind: Mapped[str] = mapped_column(String(24), default="term")  # job_title | term | competency
    note: Mapped[str] = mapped_column(String(255), default="")


class AIUsage(Base):
    """Who used which AI operation with which model, and when. No prompt or personal text is stored."""

    __tablename__ = "ai_usage"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(128), index=True)
    operation: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64), default="")
    profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_chars: Mapped[int] = mapped_column(Integer, default=0)
    output_chars: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# --------------------------------------------------------- configurable workflow
class WorkflowDefinition(Base):
    """An immutable, versioned approval workflow. Open requests stay bound to the version they were submitted with."""

    __tablename__ = "workflow_definitions"
    __table_args__ = (UniqueConstraint("name", "version", name="uq_wf_def_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    definition: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WorkflowRequest(Base):
    __tablename__ = "workflow_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    definition_id: Mapped[int] = mapped_column(ForeignKey("workflow_definitions.id"))
    submitted_by: Mapped[str] = mapped_column(String(128), default="")
    content_version: Mapped[int] = mapped_column(Integer, default=0)  # profile version the approvers are looking at
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)  # open | approved | returned | rejected | cancelled
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    definition = relationship("WorkflowDefinition")
    tasks = relationship("WorkflowTask", back_populates="request", cascade="all, delete-orphan")


class WorkflowTask(Base):
    __tablename__ = "workflow_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("workflow_requests.id", ondelete="CASCADE"), index=True)
    step_key: Mapped[str] = mapped_column(String(64))
    step_name: Mapped[str] = mapped_column(String(128), default="")
    group_key: Mapped[str] = mapped_column(String(64), default="")
    assignee_role: Mapped[str] = mapped_column(String(32), default="")
    assignee_user: Mapped[str] = mapped_column(String(128), default="", index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending | approved | rejected | returned | skipped | cancelled
    decided_by: Mapped[str] = mapped_column(String(128), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    comment: Mapped[str] = mapped_column(Text, default="")
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reminded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    request = relationship("WorkflowRequest", back_populates="tasks")


class Delegation(Base):
    """Temporary substitute: `to_user` may act on tasks addressed to `from_user` between the two dates."""

    __tablename__ = "delegations"
    id: Mapped[int] = mapped_column(primary_key=True)
    from_user: Mapped[str] = mapped_column(String(128), index=True)
    to_user: Mapped[str] = mapped_column(String(128), index=True)
    start_date: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    end_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String(128), default="")


# --------------------------------------------------------------- periodic review
class ReviewPolicy(Base):
    """Review interval at organisation, job-family or job level (the most specific one wins)."""

    __tablename__ = "review_policies"
    __table_args__ = (UniqueConstraint("scope", "scope_id", name="uq_review_policy_scope"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(16))  # org | family | job
    scope_id: Mapped[int] = mapped_column(Integer, default=0)
    interval_months: Mapped[int] = mapped_column(Integer, default=24)
    reapproval_on_keep: Mapped[bool] = mapped_column(Boolean, default=False)


class ReviewCampaign(Base):
    __tablename__ = "review_campaigns"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    filters: Mapped[dict] = mapped_column(JSON, default=dict)  # {"unit_ids": [], "family_ids": []}
    due_date: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | closed
    created_by: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ReviewTask(Base):
    """A review the owner of a job has to do. (profile, period) is unique, so re-running the scan never duplicates it."""

    __tablename__ = "review_tasks"
    __table_args__ = (UniqueConstraint("profile_id", "period_key", name="uq_review_task_period"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("review_campaigns.id"), nullable=True, index=True)
    period_key: Mapped[str] = mapped_column(String(32))  # e.g. 2027-03-01 or campaign:12
    owner: Mapped[str] = mapped_column(String(128), default="", index=True)
    due_date: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | kept_valid | change_proposed | cancelled
    decision_note: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[str] = mapped_column(String(128), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_reminder_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ProfileAck(Base):
    """An employee confirms they received a published version (separate from any approval)."""

    __tablename__ = "profile_acks"
    __table_args__ = (UniqueConstraint("profile_id", "version_no", "username", name="uq_profile_ack"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    profile_id: Mapped[int] = mapped_column(ForeignKey("job_profiles.id"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    username: Mapped[str] = mapped_column(String(128), index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- bulk import
class ImportBatch(Base):
    """History of bulk imports (files, who, when, outcome). Previewed first, applied only on confirmation."""

    __tablename__ = "import_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), default="triple")  # fa/en/job-id files
    files: Mapped[dict] = mapped_column(JSON, default=dict)  # {"fa": {"name","sha256"}, ...}
    mapping: Mapped[dict] = mapped_column(JSON, default=dict)
    uploaded_by: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(16), default="previewed")  # previewed | applied | failed
    rows_ok: Mapped[int] = mapped_column(Integer, default=0)
    rows_failed: Mapped[int] = mapped_column(Integer, default=0)
    report: Mapped[dict] = mapped_column(JSON, default=dict)
    trace_id: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# -------------------------------------------------------- custom roles / sync
class Role(Base):
    """A custom role: a named set of permissions (the built-in roles keep their fixed meaning)."""

    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(48), unique=True)
    name_fa: Mapped[str] = mapped_column(String(128), default="")
    name_en: Mapped[str] = mapped_column(String(128), default="")
    permissions: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[str] = mapped_column(String(128), default="")


class UserRole(Base):
    """A role given to a user for a scope and (optionally) a period."""

    __tablename__ = "user_roles"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role_key: Mapped[str] = mapped_column(String(48))
    scope_type: Mapped[str] = mapped_column(String(16), default="org")  # self | reports_direct | reports_all | unit | unit_tree | job_family | org
    scope_value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String(128), default="")


class SyncRun(Base):
    __tablename__ = "sync_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(24), default="ifs")
    mode: Mapped[str] = mapped_column(String(16), default="full")  # full | incremental
    trigger: Mapped[str] = mapped_column(String(16), default="manual")  # manual | scheduled
    adapter: Mapped[str] = mapped_column(String(16), default="mock")  # mock | http
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | ok | failed
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    discrepancies: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# keep the normalised search column in step with the text columns, whatever code path saves the profile
from sqlalchemy import event as _event  # noqa: E402

_SEARCH_COLS = ("job_title", "job_title_en", "job_code", "mission", "context", "location", "reports_to", "responsibilities_text", "education_text",
                "experience_text", "trainings_text", "performance_standards")


def compute_search_text(p: "JobProfile") -> str:
    from .services.fa import norm

    return norm(" \n ".join(str(getattr(p, c, "") or "") for c in _SEARCH_COLS))


@_event.listens_for(JobProfile, "before_insert")
@_event.listens_for(JobProfile, "before_update")
def _refresh_search_text(_mapper, _connection, target):
    target.search_text = compute_search_text(target)
