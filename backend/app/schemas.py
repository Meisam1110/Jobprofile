"""Pydantic schemas (API contracts)."""
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------- taxonomy
class GradeOut(ORMModel):
    id: int
    code: str
    rank: int
    band: str = ""


class RoleFamilyOut(ORMModel):
    id: int
    name: str


class JobFamilyOut(ORMModel):
    id: int
    name: str
    role_family_id: int | None = None


class OrgUnitOut(ORMModel):
    id: int
    name: str
    code: str = ""
    unit_type: str = "department"
    parent_id: int | None = None


class CompetencyOut(ORMModel):
    id: int
    code: str = ""
    status: str = "active"
    name: str
    comp_type: str
    category: str = ""


class SkillOut(ORMModel):
    id: int
    name: str
    category: str = ""


# --------------------------------------------------------- profile parts
class ResponsibilityIn(BaseModel):
    title: str = ""
    text: str
    pct_time: float | None = None
    frequency: str = ""
    key_tasks: str = ""
    deliverables: str = ""
    decision_authority: str = ""
    sort_order: int = 0


class ResponsibilityOut(ResponsibilityIn, ORMModel):
    id: int


class KPIIn(BaseModel):
    name: str
    kpi_type: str = "Individual"
    weight: float | None = None
    owner: str = ""
    formula: str = ""
    measurement_method: str = ""


class KPIOut(KPIIn, ORMModel):
    id: int


class ProfileCompetencyIn(BaseModel):
    name: str = ""
    code: str = ""  # library code (preferred over the name when given)
    reason: str = ""
    responsibilities: list[int] = Field(default_factory=list)  # sort_order of related responsibilities
    comp_type: str = "Technical"
    category: str = ""
    required_level: str = ""
    desired_level: str = ""
    importance: str = ""
    assessment_method: str = ""


class ProfileCompetencyOut(ORMModel):
    id: int
    reason: str = ""
    responsibility_refs: list[int] = Field(default_factory=list)
    competency: CompetencyOut
    required_level: str = ""
    desired_level: str = ""
    importance: str = ""
    assessment_method: str = ""


class ProfileSkillIn(BaseModel):
    name: str
    requirement: str = "required"
    level: int = Field(3, ge=1, le=5)
    category: str = ""


class ProfileSkillOut(ORMModel):
    id: int
    skill: SkillOut
    requirement: str
    level: int


class QualificationIn(BaseModel):
    qual_type: str
    text: str
    mandatory: bool = True


class QualificationOut(QualificationIn, ORMModel):
    id: int


class LearningIn(BaseModel):
    item_type: str
    title: str
    description: str = ""


class LearningOut(LearningIn, ORMModel):
    id: int


class CareerPathIn(BaseModel):
    to_profile_id: int
    path_type: str = "next"
    promotion_criteria: str = ""
    readiness_level: str = ""


class CareerPathEdge(BaseModel):
    id: int
    profile_id: int
    title: str
    grade: str = ""
    path_type: str
    direction: str  # incoming|outgoing
    promotion_criteria: str = ""
    readiness_level: str = ""
    auto: bool = False


# --------------------------------------------------------------- profile
class ProfileCreate(BaseModel):
    """Everything a profile contains. Used for create, update (merged) and restore."""

    job_title: str = Field(min_length=1, max_length=255)  # in the reference language of the profile (Persian)
    job_title_en: str = ""
    owner: str = ""
    job_code: str = ""
    position_code: str = ""
    sub_family: str = ""
    band: str = ""
    org_level: str = ""
    location: str = ""
    employment_type: str = "Full-time"
    reports_to: str = ""
    direct_reports: int = 0
    job_category: str = ""
    flsa_status: str = ""
    language: str = "en"
    document_version: str = "1.0"
    grade_code: str | None = None
    role_family: str | None = None
    job_family: str | None = None
    division: str | None = None
    department: str | None = None
    is_template: bool = False
    mission: str = ""
    context: str = ""
    business_value: str = ""
    success_definition: str = ""
    responsibilities_text: str = ""
    collaboration_text: str = ""
    authorities_text: str = ""
    education_text: str = ""
    experience_text: str = ""
    trainings_text: str = ""
    behavioral_text: str = ""
    working_conditions: str = ""
    performance_standards: str = ""
    collaboration: dict[str, Any] = Field(default_factory=dict)
    authority_matrix: list[Any] = Field(default_factory=list)
    success_profile: dict[str, Any] = Field(default_factory=dict)
    work_conditions: dict[str, Any] = Field(default_factory=dict)
    signoff: dict[str, Any] = Field(default_factory=dict)
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    evaluation: dict[str, Any] = Field(default_factory=dict)
    responsibilities: list[ResponsibilityIn] = Field(default_factory=list)
    kpis: list[KPIIn] = Field(default_factory=list)
    competencies: list[ProfileCompetencyIn] = Field(default_factory=list)
    skills: list[ProfileSkillIn] = Field(default_factory=list)
    qualifications: list[QualificationIn] = Field(default_factory=list)
    learning: list[LearningIn] = Field(default_factory=list)


class ProfileSummary(ORMModel):
    id: int
    job_title: str
    job_code: str = ""
    location: str = ""
    reports_to: str = ""
    direct_reports: int = 0
    status: str
    is_active: bool
    is_template: bool = False
    version: int
    updated_at: datetime
    approved_date: datetime | None = None
    grade: GradeOut | None = None
    role_family: RoleFamilyOut | None = None
    job_family: JobFamilyOut | None = None
    division: OrgUnitOut | None = None
    department: OrgUnitOut | None = None


class ProfileDetail(ProfileSummary):
    merge_info: dict[str, Any] | None = None  # set when a save was merged with a colleague's concurrent changes
    position_code: str = ""
    sub_family: str = ""
    band: str = ""
    org_level: str = ""
    employment_type: str = ""
    job_category: str = ""
    flsa_status: str = ""
    language: str = "en"
    mission: str = ""
    context: str = ""
    business_value: str = ""
    success_definition: str = ""
    responsibilities_text: str = ""
    collaboration_text: str = ""
    authorities_text: str = ""
    education_text: str = ""
    experience_text: str = ""
    trainings_text: str = ""
    behavioral_text: str = ""
    working_conditions: str = ""
    performance_standards: str = ""
    collaboration: dict[str, Any] = Field(default_factory=dict)
    authority_matrix: list[Any] = Field(default_factory=list)
    success_profile: dict[str, Any] = Field(default_factory=dict)
    work_conditions: dict[str, Any] = Field(default_factory=dict)
    signoff: dict[str, Any] = Field(default_factory=dict)
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    evaluation: dict[str, Any] = Field(default_factory=dict)
    document_version: str = "1.0"
    source_file: str = ""
    created_at: datetime
    created_by: str = ""
    next_review_date: datetime | None = None
    responsibilities: list[ResponsibilityOut] = Field(default_factory=list)
    kpis: list[KPIOut] = Field(default_factory=list)
    profile_competencies: list[ProfileCompetencyOut] = Field(default_factory=list)
    profile_skills: list[ProfileSkillOut] = Field(default_factory=list)
    qualifications: list[QualificationOut] = Field(default_factory=list)
    learning_items: list[LearningOut] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)


class PagedProfiles(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[ProfileSummary]


# --------------------------------------------------------------- workflow
class WorkflowAction(BaseModel):
    action: str  # submit|approve|reject|archive|restore|comment|force_publish
    comment: str = ""
    password: str = ""  # re-entered to digitally sign (required when publishing)
    allow_untranslated: bool = False  # final approver may publish before the English translation is approved (when the policy requires it)
    effective_date: datetime | None = None  # publishing: when the new version replaces the current one (default: now)
    expected_status: str = ""  # status the client saw; a different current status means someone else acted first (409)


class WorkflowEventOut(ORMModel):
    id: int
    event_type: str
    from_state: str = ""
    to_state: str = ""
    actor: str = ""
    actor_role: str = ""
    comment: str = ""
    signature: str = ""
    created_at: datetime


class VersionOut(ORMModel):
    id: int
    version_no: int
    change_note: str = ""
    changed_by: str = ""
    created_at: datetime


class NotificationOut(ORMModel):
    id: int
    notif_type: str
    message: str
    profile_id: int | None = None
    is_read: bool
    created_at: datetime


class ChangeRequestIn(BaseModel):
    section: str = ""
    proposed_text: str = Field(min_length=1)
    rationale: str = ""


class ChangeRequestOut(ORMModel):
    id: int
    profile_id: int
    requested_by: str
    section: str = ""
    proposed_text: str = ""
    rationale: str = ""
    status: str
    resolution_note: str = ""
    resolved_by: str = ""
    created_at: datetime
    resolved_at: datetime | None = None


# --------------------------------------------------------------------- AI
class AIRequest(BaseModel):
    task: str
    profile_id: int | None = None
    job_title: str | None = None
    text: str | None = None
    target_language: str | None = None
    question: str | None = None


class AIResponse(BaseModel):
    task: str
    provider: str  # "anthropic" | "heuristic"
    result: Any
    warning: str | None = None


# ------------------------------------------------------------------- auth
class LoginRequest(BaseModel):
    username: str
    password: str
    captcha_id: str = ""
    captcha_answer: str = ""


class SetupRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9._@-]+$")
    full_name: str = ""
    email: str = ""
    password: str


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9._@-]+$")
    full_name: str = ""
    email: str = ""
    role: str = "employee"
    password: str = ""  # empty only for directory (Active Directory) accounts
    auth_source: str = "local"  # local | ldap (an account mapped to a directory identity, signs in with the domain password)
    external_id: str = ""  # stable directory id of a mapped account
    employee_id: int | None = None


class UserUpdate(BaseModel):
    full_name: str | None = None
    email: str | None = None
    role: str | None = None
    is_active: bool | None = None
    password: str | None = None
    employee_id: int | None = None
    external_id: str | None = None


class UserOut(ORMModel):
    id: int
    username: str
    full_name: str = ""
    email: str = ""
    role: str
    auth_source: str = "local"
    external_id: str = ""
    is_active: bool
    employee_id: int | None = None
    created_at: datetime
    last_login: datetime | None = None


class LoginResponse(BaseModel):
    token: str
    user: UserOut
