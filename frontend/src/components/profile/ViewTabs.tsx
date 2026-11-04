/** Read-only profile tabs: Overview, Work (responsibilities + KPIs), Requirements. */
import { fmtDateTime } from "../../api";
import { ProfileDetail, WorkflowEvent } from "../../types";
import { Empty, Level, Section, useTaxonomy } from "../../ui";

export type Txt = (field: string) => string;

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mb-5">
      <h3 className="mb-1.5 border-l-4 border-brand pl-2 text-sm font-bold">{title}</h3>
      <div className="whitespace-pre-wrap text-sm leading-relaxed text-ink-secondary">{children}</div>
    </section>
  );
}
const blank = <span className="text-ink-muted">Not defined</span>;

const CONDITION_LABELS: Record<string, string> = { mode: "Work mode", travel: "Travel", shift: "Shifts", hours: "Working hours", physical: "Physical requirements", environment: "Environment" };
const SUCCESS_LABELS: Record<string, string> = { top_performer: "Top performer characteristics", behaviors: "Behaviour indicators", critical_experiences: "Critical experiences", success_factors: "Success factors", failure_risks: "Failure risks" };

export function OverviewTab({ p, txt, events }: { p: ProfileDetail; txt: Txt; events: WorkflowEvent[] }) {
  const { tax } = useTaxonomy();
  const c = p.collaboration ?? {};
  const collab = [["Direct reports", c.direct_reports], ["Matrix reports to", c.matrix_reports], ["Key customers", c.key_customers], ["Key suppliers", c.key_suppliers], ["Relations", c.relations], ["Committees & forums", c.committees]].filter(([, v]) => v);
  const conditions = Object.entries(CONDITION_LABELS).filter(([k]) => p.work_conditions?.[k]);
  const success = Object.entries(SUCCESS_LABELS).filter(([k]) => p.success_profile?.[k]);
  const signatures = events.filter((e) => e.signature);
  const custom = (tax?.custom_fields ?? []).filter((d) => p.custom_fields?.[d.name] !== undefined && p.custom_fields?.[d.name] !== "");
  return (
    <div>
      <Block title="Mission">{txt("mission") || blank}</Block>
      <Block title="Context">{txt("context") || blank}</Block>
      {(p.business_value || p.success_definition) && (
        <div className="grid gap-4 md:grid-cols-2">
          {p.business_value && <Block title="Business value">{p.business_value}</Block>}
          {p.success_definition && <Block title="Success definition">{p.success_definition}</Block>}
        </div>
      )}
      <Block title="Collaboration">
        {collab.length > 0 ? (
          <dl className="grid gap-2 md:grid-cols-2">{collab.map(([label, value]) => <div key={label} className="rounded-lg bg-plane p-2.5"><dt className="text-xs font-semibold text-ink-muted">{label}</dt><dd>{value}</dd></div>)}</dl>
        ) : txt("collaboration_text") || blank}
      </Block>
      <Block title="Authorities">
        {txt("authorities_text") || (p.authority_matrix.length === 0 && blank)}
        {p.authority_matrix.length > 0 && (
          <table className="mt-2 w-full text-sm"><thead><tr><th className="th pl-0">Area</th><th className="th">Authority</th><th className="th">Limit</th></tr></thead>
            <tbody>{p.authority_matrix.map((a, i) => <tr key={i} className="border-t border-black/5"><td className="td pl-0 font-medium">{a.area}</td><td className="td">{a.authority}</td><td className="td">{a.limit}</td></tr>)}</tbody></table>
        )}
      </Block>
      <Block title="General working condition">
        {txt("working_conditions") || (conditions.length === 0 && blank)}
        {conditions.length > 0 && <dl className="mt-2 grid gap-2 md:grid-cols-3">{conditions.map(([k, label]) => <div key={k} className="rounded-lg bg-plane p-2.5"><dt className="text-xs font-semibold text-ink-muted">{label}</dt><dd>{p.work_conditions[k]}</dd></div>)}</dl>}
      </Block>
      <Block title="Performance standards">{txt("performance_standards") || blank}</Block>
      {success.length > 0 && (
        <Block title="Success profile"><dl className="grid gap-2 md:grid-cols-2">{success.map(([k, label]) => <div key={k} className="rounded-lg bg-plane p-2.5"><dt className="text-xs font-semibold text-ink-muted">{label}</dt><dd>{p.success_profile[k]}</dd></div>)}</dl></Block>
      )}
      {custom.length > 0 && (
        <Block title="Additional information"><dl className="grid gap-2 md:grid-cols-3">{custom.map((d) => <div key={d.id} className="rounded-lg bg-plane p-2.5"><dt className="text-xs font-semibold text-ink-muted">{d.label}</dt><dd>{String(p.custom_fields[d.name])}</dd></div>)}</dl></Block>
      )}
      <Block title="Signoff">
        <div className="grid grid-cols-2 gap-2 md:grid-cols-3">
          {["Line Manager", "Functional Manager", "OA / HR", "HoD", "CHRO (if required)", "CEO/COO (if required)"].map((role) => <div key={role} className="rounded-lg border border-dashed border-black/15 p-2.5 text-xs text-ink-muted">{role}:</div>)}
        </div>
        {signatures.length > 0 ? (
          <ul className="mt-3 space-y-1">{signatures.map((s) => <li key={s.id} className="rounded-lg bg-green-50 px-3 py-2 text-xs text-green-900">✍️ <b>{s.actor}</b> ({s.actor_role}) signed at “{s.to_state}” · {fmtDateTime(s.created_at)} · <span title={s.signature} className="font-mono">{s.signature.slice(0, 16)}…</span></li>)}</ul>
        ) : <p className="mt-2 text-xs text-ink-muted">No digital signatures yet — the final approval is signed with the approver's password.</p>}
      </Block>
    </div>
  );
}

export function WorkTab({ p, txt }: { p: ProfileDetail; txt: Txt }) {
  return (
    <div>
      <Section title="Roles & responsibilities">
        {p.responsibilities.length === 0 ? (txt("responsibilities_text") ? <div className="whitespace-pre-wrap text-sm text-ink-secondary">{txt("responsibilities_text")}</div> : <Empty title="No responsibilities recorded yet" />) : (
          <ol className="space-y-2">
            {p.responsibilities.map((r, i) => (
              <li key={r.id ?? i} className="flex gap-3 rounded-lg bg-plane p-3 text-sm">
                <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand text-xs font-bold text-brand-ink">{i + 1}</span>
                <div className="flex-1">
                  {r.text}
                  <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-xs text-ink-muted">
                    {r.pct_time != null && <span>{r.pct_time}% of time</span>}
                    {r.frequency && <span>{r.frequency}</span>}
                    {r.key_tasks && <span>Key tasks: {r.key_tasks}</span>}
                    {r.deliverables && <span>Deliverables: {r.deliverables}</span>}
                    {r.decision_authority && <span>Decides: {r.decision_authority}</span>}
                  </div>
                </div>
              </li>
            ))}
          </ol>
        )}
      </Section>
      <Section title="KPIs">
        {p.kpis.length === 0 ? <Empty title="No KPIs defined" /> : (
          <table className="w-full text-sm">
            <thead><tr><th className="th pl-0">KPI</th><th className="th">Type</th><th className="th">Weight</th><th className="th">Owner</th><th className="th">Measurement</th></tr></thead>
            <tbody>{p.kpis.map((k, i) => (
              <tr key={k.id ?? i} className="border-t border-black/5">
                <td className="td pl-0 font-medium">{k.name}{k.formula && <div className="text-xs font-normal text-ink-muted">= {k.formula}</div>}</td>
                <td className="td">{k.kpi_type}</td><td className="td tabular-nums">{k.weight != null ? `${k.weight}%` : "—"}</td><td className="td">{k.owner || "—"}</td><td className="td text-xs text-ink-muted">{k.measurement_method}</td>
              </tr>))}
            </tbody>
          </table>
        )}
      </Section>
    </div>
  );
}

const QUAL_LABELS: Record<string, string> = { education: "Education", experience: "Experience", certification: "Professional certifications", language: "Languages", software: "Software knowledge", license: "Licenses", training: "Mandatory training", preferred: "Preferred qualifications" };
const LEARNING_LABELS: Record<string, string> = { mandatory_course: "Mandatory courses", recommended_course: "Recommended courses", certification: "Certifications", learning_path: "Learning paths", development_plan: "Development plans", coaching: "Coaching", mentoring: "Mentoring" };
const LEVELS = ["Basic", "Intermediate", "Advanced", "Expert"];

export function RequirementsTab({ p, txt }: { p: ProfileDetail; txt: Txt }) {
  const technical = p.profile_competencies.filter((c) => c.competency.comp_type !== "Behavioral");
  const behavioral = p.profile_competencies.filter((c) => c.competency.comp_type === "Behavioral");
  const groups = new Map<string, typeof p.qualifications>();
  p.qualifications.forEach((q) => groups.set(q.qual_type, [...(groups.get(q.qual_type) ?? []), q]));
  const learning = new Map<string, typeof p.learning_items>();
  p.learning_items.forEach((l) => learning.set(l.item_type, [...(learning.get(l.item_type) ?? []), l]));
  return (
    <div>
      <Section title={`Competencies (${p.profile_competencies.length})`}>
        {technical.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr><th className="th pl-0">Competency</th><th className="th">Type</th><th className="th">Required</th><th className="th">Desired</th><th className="th">Importance</th><th className="th">Assessment</th></tr></thead>
              <tbody>{technical.map((c) => (
                <tr key={c.id} className="border-t border-black/5">
                  <td className="td pl-0 font-medium">{c.competency.name}</td><td className="td text-ink-secondary">{c.competency.category || c.competency.comp_type}</td>
                  <td className="td"><LevelDots level={c.required_level} /></td><td className="td"><LevelDots level={c.desired_level} /></td><td className="td">{c.importance || "—"}</td><td className="td text-xs text-ink-muted">{c.assessment_method}</td>
                </tr>))}
              </tbody>
            </table>
          </div>
        )}
        <div className={technical.length ? "mt-4" : ""}>
          <div className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-ink-muted">Behavioral</div>
          {behavioral.length ? <div className="flex flex-wrap gap-2">{behavioral.map((c) => <span key={c.id} className="rounded-full bg-brand/25 px-3 py-1 text-sm font-medium">{c.competency.name}</span>)}</div> : <p className="whitespace-pre-wrap text-sm text-ink-secondary">{txt("behavioral_text") || "None defined"}</p>}
        </div>
      </Section>

      <Section title="Skills matrix">
        {p.profile_skills.length === 0 ? <Empty title="No skills defined" /> : (
          <div className="grid gap-2 md:grid-cols-2">{p.profile_skills.map((s) => (
            <div key={s.id} className="flex items-center justify-between rounded-lg bg-plane px-3 py-2 text-sm"><span>{s.skill.name} <span className="ml-1 rounded bg-white px-1.5 py-0.5 text-[10px] uppercase text-ink-muted">{s.requirement}</span></span><Level value={s.level} /></div>
          ))}</div>
        )}
      </Section>

      <Section title="Qualifications">
        {groups.size === 0 && !p.education_text && !p.experience_text ? <Empty title="No qualifications recorded" /> : (
          <div className="space-y-3">
            {[...groups.entries()].map(([type, quals]) => (
              <div key={type}><div className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">{QUAL_LABELS[type] ?? type}</div>
                {quals.map((q, i) => <p key={q.id ?? i} className="whitespace-pre-wrap text-sm text-ink-secondary">{q.text} {!q.mandatory && <span className="text-xs text-ink-muted">(preferred)</span>}</p>)}</div>
            ))}
            {groups.size === 0 && <><p className="text-sm text-ink-secondary">{txt("education_text")}</p><p className="text-sm text-ink-secondary">{txt("experience_text")}</p></>}
          </div>
        )}
      </Section>

      <Section title="Learning & development">
        {learning.size === 0 && !p.trainings_text ? <Empty title="No learning items defined" /> : (
          <div className="space-y-3">
            {[...learning.entries()].map(([type, items]) => (
              <div key={type}><div className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">{LEARNING_LABELS[type] ?? type}</div>
                <ul className="list-disc pl-5 text-sm text-ink-secondary">{items.map((l, i) => <li key={l.id ?? i}>{l.title}{l.description && <span className="text-ink-muted"> — {l.description}</span>}</li>)}</ul></div>
            ))}
            {learning.size === 0 && <p className="whitespace-pre-wrap text-sm text-ink-secondary">{txt("trainings_text")}</p>}
          </div>
        )}
      </Section>
    </div>
  );
}

function LevelDots({ level }: { level: string }) {
  const i = LEVELS.indexOf(level);
  if (!level) return <span className="text-ink-muted">—</span>;
  if (i < 0) return <span className="text-sm">{level}</span>;
  return (
    <span className="inline-flex items-center gap-1" title={level}>
      {LEVELS.map((l, idx) => <span key={l} className={`h-2 w-2 rounded-full ${idx <= i ? "bg-series-1" : "bg-grid"}`} />)}
      <span className="ml-1 text-xs text-ink-secondary">{level}</span>
    </span>
  );
}
