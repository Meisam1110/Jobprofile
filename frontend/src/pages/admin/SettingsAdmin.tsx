import { useEffect, useState } from "react";
import { get, put } from "../../api";
import { WorkflowStage } from "../../types";
import { Field, Loading, Section, useAction, useAsync, useTaxonomy } from "../../ui";

interface WorkflowCfg { stages: WorkflowStage[]; review_cycle_months: number; require_signature_on_publish: boolean; final_approval_role?: string; final_approval_strict?: boolean; warning?: string | null }
interface EvalCfg { factors: { key: string; label: string; weight: number }[]; bands: { max: number; grade: string }[] }

export function WorkflowTab() {
  const { reload } = useTaxonomy();
  const cfg = useAsync(() => get<WorkflowCfg>("/api/admin/workflow"));
  const ev = useAsync(() => get<EvalCfg>("/api/admin/evaluation"));
  const { busy, run } = useAction();
  const [wf, setWf] = useState<WorkflowCfg | null>(null);
  const [scale, setScale] = useState<EvalCfg | null>(null);
  useEffect(() => { if (cfg.data) setWf(cfg.data); }, [cfg.data]);
  useEffect(() => { if (ev.data) setScale(ev.data); }, [ev.data]);
  if (!wf || !scale) return <Loading />;
  const setStage = (i: number, patch: Partial<WorkflowStage>) => setWf({ ...wf, stages: wf.stages.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  const saveWf = async () => { const r = await run(() => put<WorkflowCfg>("/api/admin/workflow", wf), "Workflow saved"); if (r) { reload(); if (r.warning) alert(r.warning); } };
  const saveScale = async () => { await run(() => put("/api/admin/evaluation", scale), "Evaluation scale saved"); };
  return (
    <div>
      <Section title="Approval workflow" actions={<button className="btn-primary" disabled={busy} onClick={saveWf}>Save workflow</button>}>
        <p className="mb-3 text-sm text-ink-secondary">Profiles move Draft → each enabled stage in this order → Published. Switch off stages you don't need, and choose the minimum role that may approve or return a profile at each stage. The last approval is always a digital signature.</p>
        <table className="mb-3 w-full text-sm"><thead><tr><th className="th pl-0">Stage</th><th className="th">Enabled</th><th className="th">Who can act (minimum role)</th></tr></thead>
          <tbody>{wf.stages.map((s, i) => <tr key={s.name} className="border-t border-black/5"><td className="td pl-0 font-medium">{i + 1}. {s.name}</td><td className="td"><input type="checkbox" checked={s.enabled} onChange={(e) => setStage(i, { enabled: e.target.checked })} aria-label={`Enable ${s.name}`} /></td><td className="td"><select className="input w-40" value={s.role} onChange={(e) => setStage(i, { role: e.target.value })} aria-label={`Role for ${s.name}`}><option value="manager">Manager</option><option value="hr">HR</option><option value="oa">OA specialist</option><option value="admin">Administrator</option></select></td></tr>)}</tbody></table>
        <div className="mb-4 rounded-xl border border-black/10 p-3">
          <div className="mb-2 text-sm font-semibold">Final approval</div>
          <p className="mb-2 text-xs text-ink-secondary">The step that publishes a profile (the last enabled stage, or a signed “publish immediately”) is reserved for one role, whatever is chosen per stage above. Everyone else can edit and review, but the changes only become final when this person signs.</p>
          <div className="flex flex-wrap items-center gap-6">
            <Field label="Who gives the final approval" className="mb-0"><select className="input w-52" value={wf.final_approval_role ?? "oa"} onChange={(e) => setWf({ ...wf, final_approval_role: e.target.value })} aria-label="Final approval role"><option value="oa">OA specialist</option><option value="hr">HR</option><option value="admin">Administrator</option></select></Field>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={wf.final_approval_strict !== false} onChange={(e) => setWf({ ...wf, final_approval_strict: e.target.checked })} /> Only this exact role (higher roles cannot publish on their behalf)</label>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-6">
          <Field label="Review cycle (months)" className="mb-0"><input type="number" min={1} max={120} className="input w-28" value={wf.review_cycle_months} onChange={(e) => setWf({ ...wf, review_cycle_months: Number(e.target.value) })} /></Field>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={wf.require_signature_on_publish} onChange={(e) => setWf({ ...wf, require_signature_on_publish: e.target.checked })} /> Require a digital signature to publish</label>
        </div>
      </Section>

      <Section title="Job evaluation scale" actions={<button className="btn-primary" disabled={busy} onClick={saveScale}>Save scale</button>}>
        <p className="mb-3 text-sm text-ink-secondary">Evaluators score each factor 1–5. The weighted average is mapped to a suggested grade using the bands below (a score up to the “max” gets that grade).</p>
        <div className="grid gap-6 md:grid-cols-2">
          <div><h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">Factors</h3>{scale.factors.map((f, i) => <div key={f.key} className="mb-1.5 flex gap-2"><input className="input" value={f.label} onChange={(e) => setScale({ ...scale, factors: scale.factors.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)) })} aria-label="Factor" /><input className="input w-24" type="number" step="0.05" min={0.05} value={f.weight} onChange={(e) => setScale({ ...scale, factors: scale.factors.map((x, j) => (j === i ? { ...x, weight: Number(e.target.value) } : x)) })} aria-label="Weight" /></div>)}</div>
          <div><h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">Score bands → grade</h3>{scale.bands.map((b, i) => <div key={i} className="mb-1.5 flex items-center gap-2 text-sm"><span>up to</span><input className="input w-24" type="number" step="0.1" value={b.max} onChange={(e) => setScale({ ...scale, bands: scale.bands.map((x, j) => (j === i ? { ...x, max: Number(e.target.value) } : x)) })} aria-label="Max score" /><span>→ grade</span><input className="input w-24" value={b.grade} onChange={(e) => setScale({ ...scale, bands: scale.bands.map((x, j) => (j === i ? { ...x, grade: e.target.value } : x)) })} aria-label="Grade" /></div>)}</div>
        </div>
      </Section>
    </div>
  );
}

export function OrganizationTab({ onBranding }: { onBranding: () => void }) {
  const brand = useAsync(() => get<{ org_name: string }>("/api/admin/branding"));
  const [name, setName] = useState("");
  const { busy, run } = useAction();
  useEffect(() => { if (brand.data) setName(brand.data.org_name); }, [brand.data]);
  return (
    <Section title="Organization name">
      <p className="mb-3 text-sm text-ink-secondary">Shown on the sign-in page and in the sidebar.</p>
      <div className="flex max-w-lg gap-2"><input className="input" value={name} disabled={brand.loading} onChange={(e) => setName(e.target.value)} placeholder="e.g. Acme Telecom" aria-label="Organization name" /><button className="btn-primary" disabled={busy} onClick={async () => { await run(() => put("/api/admin/branding", { org_name: name }), "Saved"); onBranding(); }}>Save</button></div>
    </Section>
  );
}
