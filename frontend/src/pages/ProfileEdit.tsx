import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import { ApiError, atLeast, errorMessage, get, post, put } from "../api";
import { useI18n } from "../i18n";
import { ConflictDialog, ConflictInfo } from "../components/profile/ConflictDialog";
import { LibraryPicker } from "../components/profile/LibraryPicker";
import { Rows, SectionCard, Total } from "../components/profile/editor";
import { AIResult, CompetencyRow, ProfileDetail, ProfileForm } from "../types";
import { ErrorBox, Field, Loading, useAction, useAsync, useAuth, useDebounced, useTaxonomy, useToast } from "../ui";

const EMPTY: ProfileForm = {
  job_title: "", job_code: "", position_code: "", sub_family: "", org_level: "", location: "", employment_type: "Full-time", reports_to: "", direct_reports: 0,
  job_category: "", flsa_status: "", language: "en", grade_code: "", role_family: "", job_family: "", division: "", department: "", is_template: false,
  mission: "", context: "", business_value: "", success_definition: "", responsibilities_text: "", collaboration_text: "", authorities_text: "", education_text: "",
  experience_text: "", trainings_text: "", behavioral_text: "", working_conditions: "", performance_standards: "", collaboration: {}, authority_matrix: [], success_profile: {},
  work_conditions: {}, custom_fields: {}, responsibilities: [], kpis: [], competencies: [], skills: [], qualifications: [], learning: [], change_note: "", reapproval: true,
};

const SECTIONS = [["basics", "Basics"], ["purpose", "Purpose"], ["responsibilities", "Responsibilities"], ["kpis", "KPIs"], ["competencies", "Competencies"], ["skills", "Skills"], ["qualifications", "Qualifications"], ["relations", "Relationships & authority"], ["success", "Success & conditions"], ["learning", "Learning"], ["extra", "Additional fields"], ["save", "Save"]] as const;
const QUAL_TYPES: [string, string][] = [["education", "Education"], ["experience", "Experience"], ["certification", "Professional certification"], ["language", "Language"], ["software", "Software knowledge"], ["license", "License"], ["training", "Mandatory training"], ["preferred", "Preferred qualification"]];
const LEARN_TYPES: [string, string][] = [["mandatory_course", "Mandatory course"], ["recommended_course", "Recommended course"], ["certification", "Certification"], ["learning_path", "Learning path"], ["development_plan", "Development plan"], ["coaching", "Coaching"], ["mentoring", "Mentoring"]];
const IMPORTANCE = ["", "Critical", "High", "Medium", "Low"];

function fromDetail(p: ProfileDetail): ProfileForm {
  return {
    ...EMPTY, job_title: p.job_title, job_code: p.job_code, position_code: p.position_code, sub_family: p.sub_family, org_level: p.org_level, location: p.location,
    employment_type: p.employment_type, reports_to: p.reports_to, direct_reports: p.direct_reports, job_category: p.job_category, flsa_status: p.flsa_status, language: p.language,
    grade_code: p.grade?.code ?? "", role_family: p.role_family?.name ?? "", job_family: p.job_family?.name ?? "", division: p.division?.name ?? "", department: p.department?.name ?? "",
    is_template: p.is_template, mission: p.mission, context: p.context, business_value: p.business_value, success_definition: p.success_definition,
    responsibilities_text: p.responsibilities_text, collaboration_text: p.collaboration_text, authorities_text: p.authorities_text, education_text: p.education_text,
    experience_text: p.experience_text, trainings_text: p.trainings_text, behavioral_text: p.behavioral_text, working_conditions: p.working_conditions, performance_standards: p.performance_standards,
    collaboration: p.collaboration ?? {}, authority_matrix: p.authority_matrix ?? [], success_profile: p.success_profile ?? {}, work_conditions: p.work_conditions ?? {}, custom_fields: p.custom_fields ?? {},
    responsibilities: p.responsibilities.map((r) => ({ title: r.title ?? "", text: r.text, pct_time: r.pct_time, frequency: r.frequency, key_tasks: r.key_tasks, deliverables: r.deliverables, decision_authority: r.decision_authority, sort_order: r.sort_order })),
    kpis: p.kpis.map((k) => ({ name: k.name, kpi_type: k.kpi_type, weight: k.weight, owner: k.owner, formula: k.formula, measurement_method: k.measurement_method })),
    competencies: p.profile_competencies.map((c) => ({ name: c.competency.name, code: c.competency.code ?? "", reason: c.reason ?? "", responsibilities: c.responsibility_refs ?? [], comp_type: c.competency.comp_type, category: c.competency.category, required_level: c.required_level, desired_level: c.desired_level, importance: c.importance, assessment_method: c.assessment_method })),
    skills: p.profile_skills.map((s) => ({ name: s.skill.name, requirement: s.requirement, level: s.level, category: s.skill.category })),
    qualifications: p.qualifications.map((q) => ({ qual_type: q.qual_type, text: q.text, mandatory: q.mandatory })),
    learning: p.learning_items.map((l) => ({ item_type: l.item_type, title: l.title, description: l.description })),
  };
}

/** Merge an AI / import draft (loosely shaped) into the form. */
function mergeDraft(base: ProfileForm, d: Record<string, unknown>): ProfileForm {
  const str = (k: string) => (typeof d[k] === "string" && d[k] ? (d[k] as string) : undefined);
  const out: ProfileForm = { ...base };
  for (const k of ["job_title", "job_code", "location", "reports_to", "mission", "context", "responsibilities_text", "collaboration_text", "authorities_text", "education_text", "experience_text", "trainings_text", "behavioral_text", "working_conditions", "performance_standards", "org_level"] as const) {
    const v = str(k);
    if (v) (out as unknown as Record<string, unknown>)[k] = v;
  }
  if (str("grade_code")) out.grade_code = str("grade_code")!;
  if (typeof d.direct_reports === "number") out.direct_reports = d.direct_reports;
  if (d.collaboration && typeof d.collaboration === "object") out.collaboration = d.collaboration as Record<string, string>;
  if (Array.isArray(d.responsibilities) && d.responsibilities.length) out.responsibilities = (d.responsibilities as { text?: string }[]).filter((r) => r.text).map((r, i) => ({ text: String(r.text), pct_time: null, frequency: "", key_tasks: "", deliverables: "", decision_authority: "", sort_order: i }));
  if (Array.isArray(d.competencies)) out.competencies = (d.competencies as Partial<CompetencyRow>[]).filter((c) => c.name).map((c) => ({ name: c.name!, comp_type: c.comp_type ?? "Technical", category: c.category ?? "", required_level: c.required_level ?? "", desired_level: "", importance: "", assessment_method: "" }));
  if (Array.isArray(d.qualifications)) out.qualifications = (d.qualifications as { qual_type: string; text: string; mandatory?: boolean }[]).filter((q) => q.text).map((q) => ({ qual_type: q.qual_type, text: q.text, mandatory: q.mandatory !== false }));
  if (Array.isArray(d.kpis)) out.kpis = (d.kpis as { name: string; kpi_type?: string; weight?: number }[]).filter((k) => k.name).map((k) => ({ name: k.name, kpi_type: k.kpi_type ?? "Individual", weight: k.weight ?? null, owner: "", formula: "", measurement_method: "" }));
  return out;
}

export default function ProfileEdit() {
  const { id } = useParams();
  const isNew = !id;
  const navigate = useNavigate();
  const location = useLocation();
  const { user } = useAuth();
  const { tax } = useTaxonomy();
  const toast = useToast();
  const { busy, run } = useAction();
  const { lang: uiLang } = useI18n();
  const [form, setForm] = useState<ProfileForm>({ ...EMPTY, language: uiLang });  // new profiles are written in the interface language (Persian is the reference language)
  const [original, setOriginal] = useState<ProfileDetail | null>(null);
  const [error, setError] = useState("");
  const [dirty, setDirty] = useState(false);
  const [conflict, setConflict] = useState<ConflictInfo | null>(null);
  const [picker, setPicker] = useState(false);
  const [others, setOthers] = useState<{ username: string; full_name: string }[]>([]);
  const [dup, setDup] = useState<{ exact: { id: number; job_title: string }[]; similar: { id: number; job_title: string }[] } | null>(null);
  const loaded = useAsync(async () => (isNew ? null : get<ProfileDetail>(`/api/profiles/${id}`)), [id]);
  const catalog = useAsync(() => get<{ items: { name: string; comp_type: string; category: string }[] }>("/api/competencies", { limit: 500 }));

  useEffect(() => {
    if (loaded.data) { setOriginal(loaded.data); setForm(fromDetail(loaded.data)); setDirty(false); }
  }, [loaded.data]);
  useEffect(() => {
    const draft = (location.state as { draft?: Record<string, unknown> } | null)?.draft;
    if (isNew && draft) { setForm((f) => mergeDraft(f, draft)); setDirty(true); toast.ok("Imported draft loaded — review it, then save."); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  // "who else is editing" heartbeat (advisory; saving never needs a lock - concurrent edits are merged)
  useEffect(() => {
    if (isNew || !id) return;
    let alive = true;
    const beat = () => post<{ editing: { username: string; full_name: string }[] }>(`/api/profiles/${id}/presence`).then((r) => alive && setOthers(r.editing)).catch(() => undefined);
    beat();
    const timer = window.setInterval(beat, 20000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [id, isNew]);

  const set = <K extends keyof ProfileForm>(key: K, value: ProfileForm[K]) => { setForm((f) => ({ ...f, [key]: value })); setDirty(true); };
  const titleQ = useDebounced(form.job_title, 500);
  useEffect(() => {
    if (titleQ.trim().length < 3) return setDup(null);
    get<NonNullable<typeof dup>>("/api/profiles/check-title", { title: titleQ, exclude_id: id }).then(setDup).catch(() => setDup(null));
  }, [titleQ, id]);

  const timeTotal = useMemo(() => form.responsibilities.reduce((s, r) => s + (r.pct_time ?? 0), 0), [form.responsibilities]);
  const weightTotal = useMemo(() => form.kpis.reduce((s, k) => s + (k.weight ?? 0), 0), [form.kpis]);
  const canEdit = atLeast(user.role, "hr");
  if (!canEdit) return <ErrorBox message="You do not have permission to edit job profiles." />;
  if (!isNew && loaded.loading && !original) return <Loading />;
  if (loaded.error) return <ErrorBox message={loaded.error} />;

  // ------------------------------------------------------------------ AI
  async function ai(task: string, extra: Record<string, unknown> = {}): Promise<AIResult | undefined> {
    if (!form.job_title.trim() && !original) { toast.error("Enter a job title first — the AI works from it."); return undefined; }
    return run(() => post<AIResult>("/api/ai", { task, profile_id: original?.id, job_title: form.job_title, text: form.mission, ...extra }));
  }
  const note = (r: AIResult) => r.warning && toast.error(r.warning);
  async function aiDraft() {
    const r = await ai("generate_profile");
    if (r && typeof r.result === "object" && r.result) {
      note(r);
      setForm((f) => mergeDraft(f, r.result as Record<string, unknown>));
      setDirty(true);
      const noteText = (r.result as { note?: string }).note;
      toast.ok(noteText ?? "Draft generated — review every section before saving.");
    }
  }
  async function aiCompetencies() {
    const r = await ai("recommend_competencies"); if (!r) return; note(r);
    const items = (Array.isArray(r.result) ? r.result : []) as Partial<CompetencyRow>[];
    const have = new Set(form.competencies.map((c) => c.name.toLowerCase()));
    const add = items.filter((c) => c.name && !have.has(c.name.toLowerCase())).map((c) => ({ name: c.name!, comp_type: c.comp_type ?? "Technical", category: c.category ?? "", required_level: c.required_level ?? "Intermediate", desired_level: "", importance: c.importance ?? "", assessment_method: "" }));
    set("competencies", [...form.competencies, ...add]);
    toast.ok(add.length ? `Added ${add.length} suggested competencies — remove any you don't want.` : "No new competencies to suggest.");
  }
  async function aiKpis() {
    const r = await ai("recommend_kpis"); if (!r) return; note(r);
    const items = (Array.isArray(r.result) ? r.result : []) as { name: string; kpi_type?: string; weight?: number; measurement_method?: string }[];
    const have = new Set(form.kpis.map((k) => k.name.toLowerCase()));
    const add = items.filter((k) => k.name && !have.has(k.name.toLowerCase())).map((k) => ({ name: k.name, kpi_type: k.kpi_type ?? "Individual", weight: k.weight ?? null, owner: "", formula: "", measurement_method: k.measurement_method ?? "" }));
    set("kpis", [...form.kpis, ...add]);
    toast.ok(add.length ? `Added ${add.length} suggested KPIs.` : "No new KPIs to suggest.");
  }
  async function aiResponsibilities() {
    const r = await ai("recommend_responsibilities"); if (!r) return; note(r);
    const items = (Array.isArray(r.result) ? r.result : []) as string[];
    const have = new Set(form.responsibilities.map((x) => x.text.toLowerCase()));
    const add = items.filter((t) => typeof t === "string" && !have.has(t.toLowerCase())).map((text, i) => ({ text, pct_time: null, frequency: "", key_tasks: "", deliverables: "", decision_authority: "", sort_order: form.responsibilities.length + i }));
    set("responsibilities", [...form.responsibilities, ...add]);
    toast.ok(add.length ? `Added ${add.length} suggested responsibilities.` : "No new responsibilities to suggest.");
  }
  async function aiQualifications() {
    const r = await ai("recommend_qualifications"); if (!r) return; note(r);
    const items = (Array.isArray(r.result) ? r.result : []) as { qual_type: string; text: string; mandatory?: boolean }[];
    const add = items.filter((q) => q.text && !form.qualifications.some((x) => x.text === q.text)).map((q) => ({ qual_type: q.qual_type, text: q.text, mandatory: q.mandatory !== false }));
    set("qualifications", [...form.qualifications, ...add]);
    toast.ok(add.length ? `Added ${add.length} suggested qualifications.` : "No suggestions available yet.");
  }
  async function aiLearning() {
    const r = await ai("suggest_learning"); if (!r) return; note(r);
    const raw = r.result as unknown;
    let items: { item_type: string; title: string }[] = [];
    if (Array.isArray(raw)) items = (raw as { item_type?: string; title?: string }[]).filter((x) => x.title).map((x) => ({ item_type: x.item_type ?? "recommended_course", title: x.title! }));
    else if (raw && typeof raw === "object") {
      const o = raw as Record<string, string[]>;
      items = [...(o.mandatory ?? []).map((t) => ({ item_type: "mandatory_course", title: t })), ...(o.recommended ?? []).map((t) => ({ item_type: "recommended_course", title: t })), ...(o.certifications ?? []).map((t) => ({ item_type: "certification", title: t }))];
    }
    const add = items.filter((l) => !form.learning.some((x) => x.title === l.title)).map((l) => ({ ...l, description: "" }));
    set("learning", [...form.learning, ...add]);
    toast.ok(add.length ? `Added ${add.length} learning suggestions.` : "No learning suggestions available.");
  }
  async function aiGrade() {
    const r = await ai("estimate_grade"); if (!r) return; note(r);
    const g = (r.result as { grade?: string | null; confidence?: number; note?: string } | null);
    if (g?.grade) { set("grade_code", g.grade); toast.ok(`Suggested grade ${g.grade}${g.confidence ? ` (confidence ${Math.round(g.confidence * 100)}%)` : ""}`); }
    else toast.error(g?.note ?? "Not enough comparable graded profiles to estimate.");
  }
  async function aiImprove() {
    if (!form.mission.trim()) return toast.error("Write a mission first.");
    const r = await ai("improve_writing", { text: form.mission }); if (!r) return; note(r);
    const text = typeof r.result === "string" ? r.result : (r.result as { improved?: string })?.improved;
    if (text) { set("mission", text); toast.ok("Mission rewritten — check the wording."); }
  }

  // ---------------------------------------------------------------- save
  async function save() {
    setError("");
    if (!form.job_title.trim()) { setError("A job title is required."); document.getElementById("basics")?.scrollIntoView(); return; }
    const body = {
      ...form, direct_reports: Number(form.direct_reports) || 0, grade_code: form.grade_code || null, role_family: form.role_family || null, job_family: form.job_family || null,
      division: form.division || null, department: form.department || null,
      responsibilities: form.responsibilities.filter((r) => r.text.trim()).map((r, i) => ({ ...r, sort_order: i })), kpis: form.kpis.filter((k) => k.name.trim()),
      competencies: form.competencies.filter((c) => c.name.trim()), skills: form.skills.filter((s) => s.name.trim()), qualifications: form.qualifications.filter((q) => q.text.trim()),
      learning: form.learning.filter((l) => l.title.trim()),
    };
    try {
      const saved = await run(async () => {
        if (!isNew) {
          try {
            return await put<ProfileDetail>(`/api/profiles/${id}`, { ...body, base_version: original?.version });
          } catch (e) {
            const detail = e instanceof ApiError && e.status === 409 && typeof e.detail === "object" ? (e.detail as { code?: string }) : null;
            if (detail?.code === "conflict") { setConflict(detail as unknown as ConflictInfo); return undefined; }
            throw e;
          }
        }
        try { return await post<ProfileDetail>("/api/profiles", body); }
        catch (e) {
          if (e instanceof ApiError && e.status === 409 && typeof e.detail === "object" && e.detail && "duplicates" in (e.detail as object)) {
            if (!window.confirm(`${e.message}\n\nCreate it anyway?`)) throw new Error("Cancelled — not saved.");
            return post<ProfileDetail>("/api/profiles", body, { allow_duplicate: true });
          }
          throw e;
        }
      });
      if (saved) {
        setDirty(false);
        if (saved.merge_info) toast.ok(`Saved. Your changes were combined with ${(saved.merge_info.changed_by_names ?? saved.merge_info.changed_by).join(", ") || "a colleague"}'s.`);
        else toast.ok(isNew ? "Profile created" : "Profile saved");
        navigate(`/profiles/${saved.id}`);
      }
    } catch (e) { setError(errorMessage(e)); }
  }

  const applyResolution = (merged: Record<string, unknown>) => {
    if (!conflict || !original) return;
    setForm((f) => ({ ...f, ...(merged as Partial<ProfileForm>), change_note: f.change_note }));
    setOriginal({ ...original, version: conflict.current_version });
    setConflict(null);
    setDirty(true);
    toast.ok("Choices applied. Review the form, then save again.");
  };
  const inReview = original && !["Draft", "Archived"].includes(original.status);
  const cfDefs = tax?.custom_fields ?? [];

  return (
    <div className="mx-auto flex max-w-6xl gap-6">
      <nav className="sticky top-20 hidden h-fit w-44 shrink-0 lg:block" aria-label="Sections">
        <ul className="space-y-0.5 text-sm">{SECTIONS.map(([key, label]) => <li key={key}><a className="block rounded-lg px-3 py-1.5 text-ink-secondary hover:bg-white" href={`#${key}`} onClick={(e) => { e.preventDefault(); document.getElementById(key)?.scrollIntoView({ behavior: "smooth" }); }}>{label}</a></li>)}</ul>
      </nav>
      <div className="min-w-0 flex-1">
        {others.length > 0 && <div role="status" className="mb-3 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">✋ <b>{others.map((o) => o.full_name).join(", ")}</b> {others.length === 1 ? "is" : "are"} also editing this profile right now. You can both keep working — when you save, changes in different places are combined automatically, and if you both change the same field you will be asked which version to keep.</div>}
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-xl font-bold">{isNew ? "New job profile" : `Edit: ${original?.job_title ?? ""}`}</h1>
          <div className="flex gap-2">
            {isNew && <button className="btn-brand" disabled={busy} onClick={aiDraft}>✨ AI draft from title</button>}
            <button className="btn-ghost" onClick={() => { if (!dirty || window.confirm("Discard your changes?")) navigate(-1); }}>Cancel</button>
            <button className="btn-primary" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save profile"}</button>
          </div>
        </div>
        <ErrorBox message={error} />
        {inReview && <div className="my-3 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">This profile is “{original!.status}”. Saving changes sends it back to Draft so it is reviewed again{original!.status === "Published" ? " (unless you untick re-approval below for a minor edit)" : ""}.</div>}

        <SectionCard id="basics" title="Job information" actions={<button className="btn-ghost" disabled={busy} onClick={aiGrade}>✨ Estimate grade</button>}>
          <div className="grid gap-x-3 md:grid-cols-3">
            <Field label="Job title *" className="md:col-span-2"><input className="input" value={form.job_title} onChange={(e) => set("job_title", e.target.value)} />{dup && (dup.exact.length > 0 || dup.similar.length > 0) && <span className="mt-1 block text-xs text-amber-700">{dup.exact.length > 0 ? `A profile with this title already exists: ${dup.exact.map((d) => d.job_title).join(", ")}` : `Similar profiles: ${dup.similar.map((d) => d.job_title).join(", ")}`}</span>}</Field>
            <Field label="Job code" hint="Leave blank to generate"><input className="input" value={form.job_code} onChange={(e) => set("job_code", e.target.value)} /></Field>
            <Field label="Grade / level"><select className="input" value={form.grade_code} onChange={(e) => set("grade_code", e.target.value)}><option value="">— none —</option>{tax?.grades.map((g) => <option key={g.id} value={g.code}>{g.code}{g.band ? ` — ${g.band}` : ""}</option>)}</select></Field>
            <Field label="Division"><input className="input" list="dl-div" value={form.division} onChange={(e) => set("division", e.target.value)} /><datalist id="dl-div">{tax?.divisions.map((d) => <option key={d.id} value={d.name} />)}</datalist></Field>
            <Field label="Department"><input className="input" list="dl-dep" value={form.department} onChange={(e) => set("department", e.target.value)} /><datalist id="dl-dep">{tax?.departments.map((d) => <option key={d.id} value={d.name} />)}</datalist></Field>
            <Field label="Role family"><input className="input" list="dl-rf" value={form.role_family} onChange={(e) => set("role_family", e.target.value)} /><datalist id="dl-rf">{tax?.role_families.map((d) => <option key={d.id} value={d.name} />)}</datalist></Field>
            <Field label="Job family"><input className="input" list="dl-jf" value={form.job_family} onChange={(e) => set("job_family", e.target.value)} /><datalist id="dl-jf">{tax?.job_families.slice(0, 300).map((d) => <option key={d.id} value={d.name} />)}</datalist></Field>
            <Field label="Sub family"><input className="input" value={form.sub_family} onChange={(e) => set("sub_family", e.target.value)} /></Field>
            <Field label="Location of the job"><input className="input" value={form.location} onChange={(e) => set("location", e.target.value)} /></Field>
            <Field label="Reports to"><input className="input" value={form.reports_to} onChange={(e) => set("reports_to", e.target.value)} /></Field>
            <Field label="Number of subordinates"><input type="number" min={0} className="input" value={form.direct_reports} onChange={(e) => set("direct_reports", Number(e.target.value))} /></Field>
            <Field label="Employment type"><select className="input" value={form.employment_type} onChange={(e) => set("employment_type", e.target.value)}>{["Full-time", "Part-time", "Contractor", "Vendor", "Consultant", "Intern"].map((t) => <option key={t}>{t}</option>)}</select></Field>
            <Field label="Job category"><input className="input" list="dl-cat" value={form.job_category} onChange={(e) => set("job_category", e.target.value)} /><datalist id="dl-cat"><option value="Managerial" /><option value="Professional" /><option value="Technical" /><option value="Support" /><option value="Executive" /></datalist></Field>
            <Field label="Position code"><input className="input" value={form.position_code} onChange={(e) => set("position_code", e.target.value)} /></Field>
            <Field label="FLSA / exemption (optional)"><input className="input" value={form.flsa_status} onChange={(e) => set("flsa_status", e.target.value)} /></Field>
            <Field label="Profile language"><select className="input" value={form.language} onChange={(e) => set("language", e.target.value)}>{[["en", "English"], ["fa", "Persian"], ["ar", "Arabic"], ["fr", "French"], ["de", "German"], ["tr", "Turkish"], ["es", "Spanish"], ["ru", "Russian"]].map(([c, n]) => <option key={c} value={c}>{n}</option>)}</select></Field>
          </div>
          <label className="mt-1 flex items-center gap-2 text-sm"><input type="checkbox" checked={form.is_template} onChange={(e) => set("is_template", e.target.checked)} /> Use as a template (offered when creating new profiles)</label>
        </SectionCard>

        <SectionCard id="purpose" title="Job purpose" actions={<button className="btn-ghost" disabled={busy} onClick={aiImprove}>✨ Improve writing</button>}>
          <Field label="Mission (position summary)"><textarea className="input" rows={3} value={form.mission} onChange={(e) => set("mission", e.target.value)} dir={form.language === "fa" || form.language === "ar" ? "rtl" : "ltr"} /></Field>
          <Field label="Context (why the role exists, environment)"><textarea className="input" rows={3} value={form.context} onChange={(e) => set("context", e.target.value)} /></Field>
          <div className="grid gap-x-3 md:grid-cols-2">
            <Field label="Business value"><textarea className="input" rows={2} value={form.business_value} onChange={(e) => set("business_value", e.target.value)} /></Field>
            <Field label="Success definition"><textarea className="input" rows={2} value={form.success_definition} onChange={(e) => set("success_definition", e.target.value)} /></Field>
          </div>
        </SectionCard>

        <SectionCard id="responsibilities" title="Roles & responsibilities" hint="Order matters — put the most important first." actions={<><Total label="Time" value={timeTotal} /><button className="btn-ghost" disabled={busy} onClick={aiResponsibilities}>✨ Suggest</button></>}>
          <Rows items={form.responsibilities} onChange={(v) => set("responsibilities", v)} addLabel="Add responsibility" empty="No responsibilities yet." blank={() => ({ text: "", pct_time: null, frequency: "", key_tasks: "", deliverables: "", decision_authority: "", sort_order: 0 })}
            render={(r, u) => (
              <div className="space-y-1.5">
                <textarea className="input" rows={2} placeholder="Responsibility" value={r.text} onChange={(e) => u({ text: e.target.value })} aria-label="Responsibility" />
                <div className="grid gap-1.5 md:grid-cols-5">
                  <input className="input" type="number" min={0} max={100} placeholder="% time" value={r.pct_time ?? ""} onChange={(e) => u({ pct_time: e.target.value === "" ? null : Number(e.target.value) })} aria-label="Percent of time" />
                  <select className="input" value={r.frequency} onChange={(e) => u({ frequency: e.target.value })} aria-label="Frequency"><option value="">Frequency</option>{["daily", "weekly", "monthly", "quarterly", "ad hoc"].map((f) => <option key={f}>{f}</option>)}</select>
                  <input className="input" placeholder="Key tasks" value={r.key_tasks} onChange={(e) => u({ key_tasks: e.target.value })} aria-label="Key tasks" />
                  <input className="input" placeholder="Deliverables" value={r.deliverables} onChange={(e) => u({ deliverables: e.target.value })} aria-label="Deliverables" />
                  <input className="input" placeholder="Decision authority" value={r.decision_authority} onChange={(e) => u({ decision_authority: e.target.value })} aria-label="Decision authority" />
                </div>
              </div>)} />
        </SectionCard>

        <SectionCard id="kpis" title="KPIs" hint="Individual, team, department or strategic measures." actions={<><Total label="Weights" value={weightTotal} /><button className="btn-ghost" disabled={busy} onClick={aiKpis}>✨ Suggest</button></>}>
          <Rows items={form.kpis} onChange={(v) => set("kpis", v)} addLabel="Add KPI" empty="No KPIs yet." blank={() => ({ name: "", kpi_type: "Individual", weight: null, owner: "", formula: "", measurement_method: "" })}
            render={(k, u) => (
              <div className="grid gap-1.5 md:grid-cols-6">
                <input className="input md:col-span-2" placeholder="KPI name" value={k.name} onChange={(e) => u({ name: e.target.value })} aria-label="KPI name" />
                <select className="input" value={k.kpi_type} onChange={(e) => u({ kpi_type: e.target.value })} aria-label="KPI type">{["Individual", "Team", "Department", "Strategic"].map((t) => <option key={t}>{t}</option>)}</select>
                <input className="input" type="number" min={0} max={100} placeholder="Weight %" value={k.weight ?? ""} onChange={(e) => u({ weight: e.target.value === "" ? null : Number(e.target.value) })} aria-label="Weight" />
                <input className="input" placeholder="Owner" value={k.owner} onChange={(e) => u({ owner: e.target.value })} aria-label="Owner" />
                <input className="input" placeholder="Formula" value={k.formula} onChange={(e) => u({ formula: e.target.value })} aria-label="Formula" />
                <input className="input md:col-span-6" placeholder="Measurement method" value={k.measurement_method} onChange={(e) => u({ measurement_method: e.target.value })} aria-label="Measurement method" />
              </div>)} />
        </SectionCard>

        <SectionCard id="competencies" title="Competency framework" hint="Technical, behavioral, leadership, digital, AI and future competencies." actions={<div className="flex gap-2"><button className="btn-brand" onClick={() => setPicker(true)}>📚 Library</button><button className="btn-ghost" disabled={busy} onClick={aiCompetencies}>✨ Suggest</button></div>}>
          <datalist id="comp-catalog">{catalog.data?.items.map((c) => <option key={c.name + c.comp_type} value={c.name} />)}</datalist>
          <Rows items={form.competencies} onChange={(v) => set("competencies", v)} addLabel="Add competency" empty="No competencies yet." blank={() => ({ name: "", comp_type: "Technical", category: "", required_level: "Intermediate", desired_level: "", importance: "", assessment_method: "" })}
            render={(c, u) => (
              <div className="grid gap-1.5 md:grid-cols-6">
                <input className="input md:col-span-2" list="comp-catalog" placeholder="Competency" value={c.name} onChange={(e) => { const m = catalog.data?.items.find((x) => x.name === e.target.value); u({ name: e.target.value, ...(m ? { comp_type: m.comp_type, category: m.category } : {}) }); }} aria-label="Competency" />
                <select className="input" value={c.comp_type} onChange={(e) => u({ comp_type: e.target.value })} aria-label="Type">{tax?.competency_types.map((t) => <option key={t}>{t}</option>)}</select>
                <select className="input" value={c.required_level} onChange={(e) => u({ required_level: e.target.value })} aria-label="Required level"><option value="">Required…</option>{[...(tax?.competency_levels ?? []), "Expected"].map((t) => <option key={t}>{t}</option>)}</select>
                <select className="input" value={c.desired_level} onChange={(e) => u({ desired_level: e.target.value })} aria-label="Desired level"><option value="">Desired…</option>{tax?.competency_levels.map((t) => <option key={t}>{t}</option>)}</select>
                <select className="input" value={c.importance} onChange={(e) => u({ importance: e.target.value })} aria-label="Importance">{IMPORTANCE.map((t) => <option key={t} value={t}>{t || "Importance…"}</option>)}</select>
                <input className="input md:col-span-3" placeholder="Category (e.g. Functional Knowledge)" value={c.category} onChange={(e) => u({ category: e.target.value })} aria-label="Category" />
                <input className="input md:col-span-3" placeholder="Assessment method" value={c.assessment_method} onChange={(e) => u({ assessment_method: e.target.value })} aria-label="Assessment method" />
              </div>)} />
          <Field label="Behavioral competencies — free text (optional)" className="mt-3"><textarea className="input" rows={2} value={form.behavioral_text} onChange={(e) => set("behavioral_text", e.target.value)} /></Field>
        </SectionCard>

        <SectionCard id="skills" title="Skills matrix" hint="Level 1 (awareness) to 5 (mastery). Used for gap analysis and employee matching.">
          <Rows items={form.skills} onChange={(v) => set("skills", v)} addLabel="Add skill" empty="No skills yet." blank={() => ({ name: "", requirement: "required", level: 3, category: "" })}
            render={(s, u) => (
              <div className="grid gap-1.5 md:grid-cols-4">
                <input className="input md:col-span-2" placeholder="Skill" value={s.name} onChange={(e) => u({ name: e.target.value })} aria-label="Skill" />
                <select className="input" value={s.requirement} onChange={(e) => u({ requirement: e.target.value })} aria-label="Requirement"><option value="required">Required</option><option value="preferred">Preferred</option><option value="future">Future</option></select>
                <select className="input" value={s.level} onChange={(e) => u({ level: Number(e.target.value) })} aria-label="Level">{[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>Level {n}</option>)}</select>
              </div>)} />
        </SectionCard>

        <SectionCard id="qualifications" title="Qualifications" actions={<button className="btn-ghost" disabled={busy} onClick={aiQualifications}>✨ Suggest</button>}>
          <Rows items={form.qualifications} onChange={(v) => set("qualifications", v)} addLabel="Add qualification" empty="No qualifications yet." blank={() => ({ qual_type: "education", text: "", mandatory: true })}
            render={(q, u) => (
              <div className="grid gap-1.5 md:grid-cols-5">
                <select className="input" value={q.qual_type} onChange={(e) => u({ qual_type: e.target.value })} aria-label="Type">{QUAL_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                <input className="input md:col-span-3" placeholder="Requirement" value={q.text} onChange={(e) => u({ text: e.target.value })} aria-label="Requirement" />
                <label className="flex items-center gap-1.5 text-sm"><input type="checkbox" checked={q.mandatory} onChange={(e) => u({ mandatory: e.target.checked })} /> Mandatory</label>
              </div>)} />
        </SectionCard>

        <SectionCard id="relations" title="Organizational relationships & authority">
          <div className="grid gap-x-3 md:grid-cols-2">
            {([["direct_reports", "Direct reports"], ["matrix_reports", "Matrix reports to"], ["key_customers", "Key customers (internal / external stakeholders)"], ["key_suppliers", "Key suppliers"], ["relations", "Cross-functional teams"], ["committees", "Committees & decision forums"]] as const).map(([k, label]) => (
              <Field key={k} label={label}><input className="input" value={form.collaboration[k] ?? ""} onChange={(e) => set("collaboration", { ...form.collaboration, [k]: e.target.value })} /></Field>
            ))}
          </div>
          <Field label="Authorities (free text)"><textarea className="input" rows={2} value={form.authorities_text} onChange={(e) => set("authorities_text", e.target.value)} placeholder="e.g. As per delegation of authority" /></Field>
          <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">Authority matrix</div>
          <Rows items={form.authority_matrix} onChange={(v) => set("authority_matrix", v)} addLabel="Add authority" empty="No structured authorities (financial, approval, hiring, contract, disciplinary…)." blank={() => ({ area: "Financial", authority: "", limit: "" })}
            render={(a, u) => (
              <div className="grid gap-1.5 md:grid-cols-3">
                <input className="input" list="dl-auth" placeholder="Area" value={a.area} onChange={(e) => u({ area: e.target.value })} aria-label="Area" /><datalist id="dl-auth">{["Financial", "Approval", "Budget ownership", "Hiring", "Contract approval", "Decision rights", "Disciplinary", "Delegation"].map((x) => <option key={x} value={x} />)}</datalist>
                <input className="input" placeholder="Authority" value={a.authority} onChange={(e) => u({ authority: e.target.value })} aria-label="Authority" />
                <input className="input" placeholder="Limit" value={a.limit} onChange={(e) => u({ limit: e.target.value })} aria-label="Limit" />
              </div>)} />
        </SectionCard>

        <SectionCard id="success" title="Success profile & work conditions">
          <div className="grid gap-x-3 md:grid-cols-2">
            {([["top_performer", "Top performer characteristics"], ["behaviors", "Behaviour indicators"], ["critical_experiences", "Critical experiences"], ["success_factors", "Success factors"], ["failure_risks", "Failure risks"]] as const).map(([k, label]) => (
              <Field key={k} label={label}><textarea className="input" rows={2} value={form.success_profile[k] ?? ""} onChange={(e) => set("success_profile", { ...form.success_profile, [k]: e.target.value })} /></Field>
            ))}
            <Field label="Performance standards"><textarea className="input" rows={2} value={form.performance_standards} onChange={(e) => set("performance_standards", e.target.value)} /></Field>
          </div>
          <div className="grid gap-x-3 md:grid-cols-3">
            <Field label="Work mode"><select className="input" value={form.work_conditions.mode ?? ""} onChange={(e) => set("work_conditions", { ...form.work_conditions, mode: e.target.value })}><option value="">—</option><option>Office</option><option>Hybrid</option><option>Remote</option></select></Field>
            {([["travel", "Travel"], ["shift", "Shift work"], ["hours", "Working hours"], ["physical", "Physical requirements"], ["environment", "Environment"]] as const).map(([k, label]) => (
              <Field key={k} label={label}><input className="input" value={form.work_conditions[k] ?? ""} onChange={(e) => set("work_conditions", { ...form.work_conditions, [k]: e.target.value })} /></Field>
            ))}
          </div>
          <Field label="General working condition (free text)"><textarea className="input" rows={2} value={form.working_conditions} onChange={(e) => set("working_conditions", e.target.value)} /></Field>
        </SectionCard>

        <SectionCard id="learning" title="Learning & development" actions={<button className="btn-ghost" disabled={busy} onClick={aiLearning}>✨ Suggest</button>}>
          <Rows items={form.learning} onChange={(v) => set("learning", v)} addLabel="Add learning item" empty="No learning items yet." blank={() => ({ item_type: "mandatory_course", title: "", description: "" })}
            render={(l, u) => (
              <div className="grid gap-1.5 md:grid-cols-5">
                <select className="input" value={l.item_type} onChange={(e) => u({ item_type: e.target.value })} aria-label="Type">{LEARN_TYPES.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select>
                <input className="input md:col-span-2" placeholder="Title" value={l.title} onChange={(e) => u({ title: e.target.value })} aria-label="Title" />
                <input className="input md:col-span-2" placeholder="Notes" value={l.description} onChange={(e) => u({ description: e.target.value })} aria-label="Notes" />
              </div>)} />
          <Field label="Trainings — free text (optional)" className="mt-3"><textarea className="input" rows={2} value={form.trainings_text} onChange={(e) => set("trainings_text", e.target.value)} /></Field>
          <div className="grid gap-x-3 md:grid-cols-2">
            <Field label="Education — free text (optional)"><textarea className="input" rows={2} value={form.education_text} onChange={(e) => set("education_text", e.target.value)} /></Field>
            <Field label="Experience — free text (optional)"><textarea className="input" rows={2} value={form.experience_text} onChange={(e) => set("experience_text", e.target.value)} /></Field>
          </div>
        </SectionCard>

        <SectionCard id="extra" title="Additional fields" hint="Defined by your administrator.">
          {cfDefs.length === 0 ? <p className="text-sm text-ink-muted">No custom fields are defined. Administrators can add them under Administration → Custom fields.</p> : (
            <div className="grid gap-x-3 md:grid-cols-3">
              {cfDefs.map((d) => {
                const v = form.custom_fields[d.name];
                const setV = (x: unknown) => set("custom_fields", { ...form.custom_fields, [d.name]: x });
                return (
                  <Field key={d.id} label={`${d.label}${d.required ? " *" : ""}`}>
                    {d.field_type === "select" ? <select className="input" value={String(v ?? "")} onChange={(e) => setV(e.target.value)}><option value="">—</option>{d.options.map((o) => <option key={o}>{o}</option>)}</select>
                      : d.field_type === "boolean" ? <input type="checkbox" checked={Boolean(v)} onChange={(e) => setV(e.target.checked)} />
                      : <input className="input" type={d.field_type === "number" ? "number" : d.field_type === "date" ? "date" : "text"} value={String(v ?? "")} onChange={(e) => setV(e.target.value)} />}
                  </Field>
                );
              })}
            </div>
          )}
        </SectionCard>

        <SectionCard id="save" title="Save">
          <Field label="Change note" hint="Stored in the version history."><input className="input" value={form.change_note} onChange={(e) => set("change_note", e.target.value)} placeholder="What changed and why?" /></Field>
          {original?.status === "Published" && <label className="mb-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={form.reapproval} onChange={(e) => set("reapproval", e.target.checked)} /> Send back for approval (untick only for minor typo fixes)</label>}
          <ErrorBox message={error} />
          <div className="mt-2 flex justify-end gap-2"><button className="btn-ghost" onClick={() => navigate(-1)}>Cancel</button><button className="btn-primary" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save profile"}</button></div>
        </SectionCard>
      </div>
      {picker && <LibraryPicker profileId={original?.id} have={form.competencies.map((c) => c.code ?? "").filter(Boolean)} onAdd={(rows) => { set("competencies", [...form.competencies, ...rows]); toast.ok(`${rows.length} competency added`); }} onClose={() => setPicker(false)} />}
      {conflict && <ConflictDialog info={conflict} onResolve={applyResolution} onClose={() => setConflict(null)} />}
    </div>
  );
}
