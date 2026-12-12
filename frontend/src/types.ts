export interface Grade { id: number; code: string; rank: number; band: string }
export interface NamedRef { id: number; name: string }
export interface OrgUnitRef extends NamedRef { code: string; unit_type: string; parent_id: number | null }
export interface JobFamilyRef extends NamedRef { role_family_id: number | null }

export interface ProfileSummary {
  id: number; job_title: string; job_code: string; location: string; reports_to: string; direct_reports: number;
  status: string; is_active: boolean; is_template: boolean; version: number; updated_at: string; approved_date: string | null;
  grade: Grade | null; role_family: NamedRef | null; job_family: NamedRef | null; division: OrgUnitRef | null; department: OrgUnitRef | null;
}
export interface Responsibility { id?: number; title?: string; text: string; pct_time: number | null; frequency: string; key_tasks: string; deliverables: string; decision_authority: string; sort_order: number }
export interface KPI { id?: number; name: string; kpi_type: string; weight: number | null; owner: string; formula: string; measurement_method: string }
export interface ProfileCompetency { id: number; reason?: string; responsibility_refs?: number[]; competency: { id: number; code?: string; status?: string; name: string; comp_type: string; category: string }; required_level: string; desired_level: string; importance: string; assessment_method: string }
export interface ProfileSkill { id: number; skill: { id: number; name: string; category: string }; requirement: string; level: number }
export interface Qualification { id?: number; qual_type: string; text: string; mandatory: boolean }
export interface LearningItem { id?: number; item_type: string; title: string; description: string }
export interface AuthorityRow { area: string; authority: string; limit: string }

export interface ProfileDetail extends ProfileSummary {
  position_code: string; sub_family: string; band: string; org_level: string; employment_type: string; job_category: string;
  flsa_status: string; language: string; mission: string; context: string; business_value: string; success_definition: string;
  responsibilities_text: string; collaboration_text: string; authorities_text: string; education_text: string; experience_text: string;
  trainings_text: string; behavioral_text: string; working_conditions: string; performance_standards: string;
  collaboration: Record<string, string>; authority_matrix: AuthorityRow[]; success_profile: Record<string, string>;
  work_conditions: Record<string, string>; signoff: Record<string, string>; custom_fields: Record<string, unknown>;
  evaluation: Record<string, unknown>; document_version: string; source_file: string; created_at: string; created_by: string;
  merge_info?: { from_version: number; to_version: number; changed_by: string[]; changed_by_names?: string[]; their_fields: string[] } | null;
  next_review_date: string | null; responsibilities: Responsibility[]; kpis: KPI[]; profile_competencies: ProfileCompetency[];
  profile_skills: ProfileSkill[]; qualifications: Qualification[]; learning_items: LearningItem[]; languages: string[];
}

/** Editable form model (mirrors the API's ProfileCreate). */
export interface CompetencyRow { name: string; code?: string; reason?: string; responsibilities?: number[]; comp_type: string; category: string; required_level: string; desired_level: string; importance: string; assessment_method: string }
export interface SkillRow { name: string; requirement: string; level: number; category: string }
export interface ProfileForm {
  job_title: string; job_code: string; position_code: string; sub_family: string; org_level: string; location: string;
  employment_type: string; reports_to: string; direct_reports: number; job_category: string; flsa_status: string; language: string;
  grade_code: string; role_family: string; job_family: string; division: string; department: string; is_template: boolean;
  mission: string; context: string; business_value: string; success_definition: string;
  responsibilities_text: string; collaboration_text: string; authorities_text: string; education_text: string; experience_text: string;
  trainings_text: string; behavioral_text: string; working_conditions: string; performance_standards: string;
  collaboration: Record<string, string>; authority_matrix: AuthorityRow[]; success_profile: Record<string, string>;
  work_conditions: Record<string, string>; custom_fields: Record<string, unknown>;
  responsibilities: Responsibility[]; kpis: KPI[]; competencies: CompetencyRow[]; skills: SkillRow[];
  qualifications: Qualification[]; learning: LearningItem[]; change_note: string; reapproval: boolean;
}

export interface Paged<T> { total: number; page: number; page_size: number; items: T[] }
export interface CustomFieldDef { id: number; name: string; label: string; field_type: string; options: string[]; required: boolean }
export interface WorkflowStage { name: string; enabled: boolean; role: string }
export interface Taxonomy {
  grades: Grade[]; divisions: OrgUnitRef[]; departments: OrgUnitRef[]; role_families: NamedRef[]; job_families: JobFamilyRef[];
  statuses: string[]; competency_types: string[]; competency_levels: string[]; custom_fields: CustomFieldDef[]; workflow_stages: WorkflowStage[];
}
export interface UserRecord { id: number; username: string; full_name: string; email: string; role: string; auth_source?: string; is_active: boolean; employee_id: number | null; created_at: string; last_login: string | null }
export interface Session { token: string; user: UserRecord }
export interface WorkflowEvent { id: number; event_type: string; from_state: string; to_state: string; actor: string; actor_role: string; comment: string; signature: string; created_at: string }
export interface Version { id: number; version_no: number; change_note: string; changed_by: string; created_at: string }
export interface CareerEdge { id: number; profile_id: number; title: string; grade: string; path_type: string; direction: string; promotion_criteria: string; readiness_level: string; auto: boolean }
export interface Notification { id: number; notif_type: string; message: string; profile_id: number | null; is_read: boolean; created_at: string }
export interface ChangeRequest { id: number; profile_id: number; profile_title?: string; requested_by: string; section: string; proposed_text: string; rationale: string; status: string; resolution_note: string; resolved_by: string; created_at: string }
export interface Employee { id: number; employee_no: string; full_name: string; email: string; job_title: string; status: string; org_unit_id: number | null; org_unit: string; profile_id: number | null; profile_title: string; aspiration_profile_id: number | null; manager_id: number | null; manager: string; skills: { name: string; level: number }[] }
export interface Position { id: number; position_code: string; title: string; profile_id: number | null; profile_title: string; org_unit_id: number | null; org_unit: string; incumbent_id: number | null; incumbent: string; is_vacant: boolean; status: string }
export interface GapItem { name: string; required: number; current: number; gap: number; kind: string; requirement: string }
export interface GapAnalysis { coverage: number | null; gaps: GapItem[]; met: GapItem[]; future: GapItem[]; extra_skills: string[]; has_requirements: boolean }
export interface OrgNode { id: number; name: string; code: string; unit_type: string; parent_id: number | null; profiles: number; employees: number; positions: number; vacancies: number; children: OrgNode[] }
export interface MatchRow { employee_id: number; employee_no: string; full_name: string; job_title: string; current_profile: string; coverage: number; gap_count: number; is_incumbent: boolean }
export interface AIResult { task: string; provider: string; result: unknown; warning: string | null }
export interface SearchHit { id: number; job_title: string; job_code: string; location: string; status: string; grade: string; division: string; match: string }
