/** Career path, succession, talent matches and job evaluation. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { atLeast, del, get, post, put } from "../../api";
import { CareerEdge, ProfileDetail } from "../../types";
import { CoverageBar, Empty, Field, ProfilePicker, Section, useAction, useAsync, useAuth } from "../../ui";

interface SuccessionData {
  incumbents: { id: number; full_name: string; employee_no: string }[];
  entries: { id: number; employee_id: number; full_name: string; employee_no: string; readiness: string; notes: string; coverage: number | null }[];
  suggested: { employee_id: number; full_name: string; job_title: string; coverage: number; gap_count: number }[];
}
interface Match { employee_id: number; full_name: string; employee_no: string; job_title: string; current_profile: string; coverage: number; gap_count: number; is_incumbent: boolean }

export function CareerTab({ p }: { p: ProfileDetail }) {
  const { user } = useAuth();
  const canEdit = atLeast(user.role, "hr");
  const canSee = atLeast(user.role, "manager");
  const edges = useAsync(() => get<CareerEdge[]>(`/api/profiles/${p.id}/career-path`), [p.id]);
  const { busy, run } = useAction();
  const [target, setTarget] = useState<{ id: number; job_title: string } | null>(null);
  const [kind, setKind] = useState("next");
  const [readiness, setReadiness] = useState("1-2 years");
  const [criteria, setCriteria] = useState("");

  const list = edges.data ?? [];
  const previous = list.filter((e) => e.direction === "incoming" && e.path_type === "next");
  const next = list.filter((e) => e.direction === "outgoing" && e.path_type === "next");
  const lateral = list.filter((e) => e.path_type === "lateral");

  async function add() {
    if (!target) return;
    const ok = await run(() => post(`/api/profiles/${p.id}/career-path`, { to_profile_id: target.id, path_type: kind, readiness_level: readiness, promotion_criteria: criteria }), "Career step added");
    if (ok) { setTarget(null); setCriteria(""); edges.reload(); }
  }
  const remove = async (id: number) => { if (window.confirm("Remove this career step?")) { await run(() => del(`/api/profiles/career-path/${id}`), "Removed"); edges.reload(); } };

  return (
    <div>
      <Section title="Career path">
        <div className="grid gap-4 md:grid-cols-3">
          <Column title="← Previous roles (feeder)" edges={previous} empty="No feeder roles mapped" canEdit={canEdit} onRemove={remove} />
          <div className="rounded-xl border-2 border-brand bg-brand/10 p-4 text-center"><div className="text-xs font-semibold uppercase text-ink-muted">Current role</div><div className="mt-1 font-bold">{p.job_title}</div><div className="text-sm text-ink-secondary">Level {p.grade?.code ?? p.org_level ?? "—"}</div></div>
          <Column title="Next roles →" edges={next} empty="No next roles mapped yet" canEdit={canEdit} onRemove={remove} />
        </div>
        {lateral.length > 0 && <div className="mt-4"><Column title="Lateral moves" edges={lateral} empty="" canEdit={canEdit} onRemove={remove} /></div>}
        {canEdit && (
          <div className="mt-4 rounded-xl bg-plane p-3">
            <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-muted">Add a career step from this role</div>
            <div className="grid gap-3 md:grid-cols-4">
              <div className="md:col-span-2"><ProfilePicker label="Target role" selectedLabel={target?.job_title} onPick={(t) => setTarget(t)} /></div>
              <Field label="Type"><select className="input" value={kind} onChange={(e) => setKind(e.target.value)}><option value="next">Promotion / next role</option><option value="lateral">Lateral move</option></select></Field>
              <Field label="Readiness"><select className="input" value={readiness} onChange={(e) => setReadiness(e.target.value)}><option>Ready now</option><option>1-2 years</option><option>3+ years</option></select></Field>
            </div>
            <Field label="Promotion criteria"><input className="input" value={criteria} onChange={(e) => setCriteria(e.target.value)} placeholder="What must someone demonstrate to make this step?" /></Field>
            <button className="btn-primary" disabled={!target || busy} onClick={add}>Add step</button>
          </div>
        )}
      </Section>
      {canSee && <SuccessionPanel p={p} canEdit={canEdit} />}
      {canSee && <MatchesPanel p={p} />}
    </div>
  );
}

function Column({ title, edges, empty, canEdit, onRemove }: { title: string; edges: CareerEdge[]; empty: string; canEdit: boolean; onRemove: (id: number) => void }) {
  return (
    <div>
      <h3 className="mb-2 text-sm font-bold">{title}</h3>
      <div className="space-y-2">
        {edges.map((e) => (
          <div key={e.id + e.direction} className="rounded-lg border border-black/10 bg-white p-3 text-sm">
            <Link to={`/profiles/${e.profile_id}`} className="font-medium hover:underline">{e.title}</Link>
            <div className="text-xs text-ink-muted">Level {e.grade || "—"}{e.readiness_level && ` · ${e.readiness_level}`}{e.auto && " · derived from title"}</div>
            {e.promotion_criteria && <div className="mt-1 text-xs text-ink-secondary">{e.promotion_criteria}</div>}
            {canEdit && <button className="mt-1 text-xs text-status-critical hover:underline" onClick={() => onRemove(e.id)}>Remove</button>}
          </div>
        ))}
        {edges.length === 0 && empty && <div className="text-sm text-ink-muted">{empty}</div>}
      </div>
    </div>
  );
}

function SuccessionPanel({ p, canEdit }: { p: ProfileDetail; canEdit: boolean }) {
  const data = useAsync(() => get<SuccessionData>(`/api/profiles/${p.id}/succession`), [p.id]);
  const { busy, run } = useAction();
  const d = data.data;
  async function add(employee_id: number, readiness: string) { await run(() => post(`/api/profiles/${p.id}/succession`, { employee_id, readiness }), "Successor added"); data.reload(); }
  async function remove(id: number) { await run(() => del(`/api/succession/${id}`), "Removed"); data.reload(); }
  return (
    <Section title="Succession planning">
      {!d ? <p className="text-sm text-ink-muted">Loading…</p> : (
        <>
          <p className="mb-3 text-sm text-ink-secondary">Current holder{d.incumbents.length === 1 ? "" : "s"}: {d.incumbents.length ? d.incumbents.map((i) => i.full_name).join(", ") : <span className="text-ink-muted">none recorded</span>}</p>
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-ink-muted">Named successors</h3>
          {d.entries.length === 0 ? <Empty title="No successors named yet">Pick from the suggestions below, ranked by skill match.</Empty> : (
            <table className="mb-4 w-full text-sm"><tbody>{d.entries.map((e) => (
              <tr key={e.id} className="border-t border-black/5"><td className="td pl-0 font-medium">{e.full_name}<div className="text-xs font-normal text-ink-muted">{e.employee_no}</div></td><td className="td"><span className="rounded bg-plane px-2 py-0.5 text-xs">{e.readiness}</span></td><td className="td"><CoverageBar value={e.coverage} /></td>{canEdit && <td className="td text-right"><button className="text-xs text-status-critical hover:underline" onClick={() => remove(e.id)}>Remove</button></td>}</tr>
            ))}</tbody></table>
          )}
          <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-ink-muted">Suggested by skill match</h3>
          {d.suggested.length === 0 ? <p className="text-sm text-ink-muted">No suggestions — add employees with skills and give this profile required skills or competencies.</p> : (
            <table className="w-full text-sm"><tbody>{d.suggested.map((s) => (
              <tr key={s.employee_id} className="border-t border-black/5"><td className="td pl-0 font-medium">{s.full_name}<div className="text-xs font-normal text-ink-muted">{s.job_title}</div></td><td className="td"><CoverageBar value={s.coverage} /></td><td className="td text-xs text-ink-muted">{s.gap_count} gaps</td>
                {canEdit && <td className="td text-right"><button className="btn-ghost py-0.5" disabled={busy} onClick={() => add(s.employee_id, "1-2 years")}>Add as successor</button></td>}</tr>
            ))}</tbody></table>
          )}
        </>
      )}
    </Section>
  );
}

function MatchesPanel({ p }: { p: ProfileDetail }) {
  const matches = useAsync(() => get<Match[]>(`/api/profiles/${p.id}/matches`), [p.id]);
  return (
    <Section title="Employees who match this profile">
      {!matches.data ? <p className="text-sm text-ink-muted">Loading…</p> : matches.data.length === 0 ? <Empty title="No matches">Matching needs employees with skills and a profile with required skills or competencies.</Empty> : (
        <table className="w-full text-sm"><thead><tr><th className="th pl-0">Employee</th><th className="th">Current role</th><th className="th">Skill coverage</th><th className="th">Gaps</th></tr></thead>
          <tbody>{matches.data.map((m) => <tr key={m.employee_id} className="border-t border-black/5"><td className="td pl-0 font-medium">{m.full_name}{m.is_incumbent && <span className="ml-2 rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-900">INCUMBENT</span>}</td><td className="td text-ink-secondary">{m.current_profile || m.job_title || "—"}</td><td className="td"><CoverageBar value={m.coverage} /></td><td className="td tabular-nums">{m.gap_count}</td></tr>)}</tbody></table>
      )}
    </Section>
  );
}

// ------------------------------------------------------------- evaluation
interface EvalData { scale: { factors: { key: string; label: string; weight: number }[]; bands: { max: number; grade: string }[] }; evaluation: { scores?: Record<string, number>; weighted?: number; suggested_grade?: string; notes?: string; evaluated_by?: string; at?: string } }

export function EvaluationTab({ p, onChanged }: { p: ProfileDetail; onChanged: () => void }) {
  const { user } = useAuth();
  const canEdit = atLeast(user.role, "hr");
  const data = useAsync(() => get<EvalData>(`/api/profiles/${p.id}/evaluation`), [p.id]);
  const { busy, run } = useAction();
  const [scores, setScores] = useState<Record<string, number>>({});
  const [notes, setNotes] = useState("");
  const d = data.data;
  if (!d) return <p className="text-sm text-ink-muted">Loading…</p>;
  const current = { ...(d.evaluation.scores ?? {}), ...scores };
  async function save() {
    const r = await run(() => put(`/api/profiles/${p.id}/evaluation`, { scores: current, notes: notes || d!.evaluation.notes || "" }), "Evaluation saved");
    if (r) { setScores({}); data.reload(); }
  }
  async function apply(grade: string) {
    const r = await run(() => put(`/api/profiles/${p.id}`, { grade_code: grade, change_note: "Grade set from job evaluation" }), `Grade set to ${grade}`);
    if (r) onChanged();
  }
  return (
    <Section title="Job evaluation">
      <p className="mb-3 text-sm text-ink-secondary">Score each factor from 1 (lowest) to 5 (highest). The weighted score suggests a grade; the scale is configurable by administrators.</p>
      <div className="space-y-3">
        {d.scale.factors.map((f) => (
          <div key={f.key} className="flex items-center justify-between gap-3 rounded-lg bg-plane p-3">
            <div><div className="text-sm font-medium">{f.label}</div><div className="text-xs text-ink-muted">weight {Math.round(f.weight * 100)}%</div></div>
            <div className="flex gap-1" role="radiogroup" aria-label={f.label}>
              {[1, 2, 3, 4, 5].map((n) => <button key={n} role="radio" aria-checked={current[f.key] === n} disabled={!canEdit} className={`h-8 w-8 rounded-lg border text-sm font-semibold ${current[f.key] === n ? "border-brand-ink bg-brand text-brand-ink" : "border-black/15 bg-white hover:bg-plane"}`} onClick={() => setScores((s) => ({ ...s, [f.key]: n }))}>{n}</button>)}
            </div>
          </div>
        ))}
      </div>
      {canEdit && <><Field label="Notes" className="mt-3"><textarea className="input" rows={2} defaultValue={d.evaluation.notes ?? ""} onChange={(e) => setNotes(e.target.value)} /></Field><button className="btn-primary" disabled={busy} onClick={save}>Calculate & save</button></>}
      {d.evaluation.weighted !== undefined && (
        <div className="mt-4 rounded-xl border border-black/10 p-3 text-sm">
          <div>Weighted score <b>{d.evaluation.weighted}</b> → suggested grade <b>{d.evaluation.suggested_grade}</b>{d.evaluation.suggested_grade === p.grade?.code ? " (matches the current grade)" : p.grade ? ` (current grade: ${p.grade.code})` : ""}</div>
          <div className="text-xs text-ink-muted">Evaluated by {d.evaluation.evaluated_by}</div>
          {canEdit && d.evaluation.suggested_grade && d.evaluation.suggested_grade !== p.grade?.code && <button className="btn-brand mt-2" disabled={busy} onClick={() => apply(d.evaluation.suggested_grade!)}>Apply grade {d.evaluation.suggested_grade}</button>}
        </div>
      )}
    </Section>
  );
}
