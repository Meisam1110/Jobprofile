/** Admin tabs: approval workflows (versioned definitions), roles & effective access, IFS synchronisation, glossary. */
import { useState } from "react";
import { del, fmtDateTime, get, post, put } from "../../api";
import { Empty, ErrorBox, Field, Section, useAction, useAsync } from "../../ui";

interface Def { id: number; name: string; version: number; is_active: boolean; steps: number }

export function WorkflowDefsTab() {
  const list = useAsync(() => get<{ engine: string; final_approval_role: string; items: Def[] }>("/api/workflows"));
  const { busy, run } = useAction();
  const [name, setName] = useState("Default");
  const [json, setJson] = useState("");
  const [result, setResult] = useState<{ valid: boolean; errors: string[]; steps?: { key: string; name: string; stage: number; parallel: boolean; role: string | null; users: string[]; needs: number; final: boolean }[] } | null>(null);
  const load = async (id: number) => { const r = await run(() => get<{ definition: unknown; name: string }>(`/api/workflows/${id}`)); if (r) { setJson(JSON.stringify(r.definition, null, 2)); setName(r.name); } };
  const parse = () => { try { return JSON.parse(json); } catch { setResult({ valid: false, errors: ["The JSON is not valid"] }); return null; } };
  return (
    <div>
      <Section title="Approval workflow engine" actions={<div className="flex gap-2"><button className="btn-ghost" disabled={busy} onClick={async () => { await run(() => post("/api/workflows/seed-default"), "Sample workflow created and activated"); list.reload(); }}>Create sample</button>
        <button className="btn-primary" disabled={busy || !(list.data?.items ?? []).some((d) => d.is_active)} onClick={async () => { const to = list.data?.engine === "definitions" ? "linear" : "definitions"; await run(() => put("/api/workflows-engine", { engine: to, return_in_flight_to_draft: window.confirm("Profiles that are in the middle of an approval will go back to Draft. Continue?") }), `Engine: ${to}`); list.reload(); }}>{list.data?.engine === "definitions" ? "Switch back to linear stages" : "Use configurable workflow"}</button></div>}>
        <ErrorBox message={list.error} />
        <p className="mb-3 text-sm text-ink-secondary">Current mode: <b>{list.data?.engine === "definitions" ? "configurable workflow (definitions)" : "linear stages"}</b>. Final approval is given by the <b>{list.data?.final_approval_role}</b>. Steps in the same <code>group</code> run in parallel; a request keeps the version it was submitted with.</p>
        {(list.data?.items ?? []).length === 0 ? <Empty title="No workflow definitions yet" /> : <table className="w-full text-sm"><thead><tr><th className="th ps-0 text-start">Name</th><th className="th text-start">Version</th><th className="th text-start">Steps</th><th /></tr></thead>
          <tbody>{list.data!.items.map((d) => <tr key={d.id} className="border-t border-black/5"><td className="td ps-0 font-medium">{d.name}{d.is_active && <span className="ms-2 rounded-full bg-green-100 px-2 py-0.5 text-xs text-green-900">active</span>}</td><td className="td">v{d.version}</td><td className="td">{d.steps}</td>
            <td className="td text-end"><button className="text-xs text-series-1 hover:underline" onClick={() => load(d.id)}>Open</button>{!d.is_active && <button className="ms-3 text-xs text-series-1 hover:underline" onClick={async () => { await run(() => post(`/api/workflows/${d.id}/activate`), "Activated"); list.reload(); }}>Activate</button>}</td></tr>)}</tbody></table>}
      </Section>
      <Section title="Definition editor (JSON)">
        <Field label="Name"><input className="input max-w-xs" value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <textarea className="input font-mono text-xs" rows={14} value={json} onChange={(e) => setJson(e.target.value)} aria-label="Workflow definition JSON" placeholder='{"steps": [...], "options": {...}}' />
        <div className="mt-2 flex gap-2"><button className="btn-ghost" disabled={busy || !json} onClick={async () => { const d = parse(); if (d) { const r = await run(() => post<{ valid: boolean; errors: string[]; steps: never[] }>("/api/workflows/preview", { definition: d })); if (r) setResult(r); } }}>Validate &amp; preview</button>
          <button className="btn-primary" disabled={busy || !json} onClick={async () => { const d = parse(); if (d) { const r = await run(() => post("/api/workflows", { name, definition: d }), "Saved as a new version"); if (r) list.reload(); } }}>Save new version</button></div>
        {result && <div className="mt-3 text-sm">{result.errors.length > 0 && <ul className="mb-2 list-disc ps-5 text-status-critical">{result.errors.map((e) => <li key={e}>{e}</li>)}</ul>}
          {result.steps && <ol className="space-y-1">{result.steps.map((s) => <li key={s.key} className="rounded-lg bg-plane p-2">Stage {s.stage}{s.parallel && " (parallel)"} · <b>{s.name}</b> — {s.role ?? s.users.join(", ")} · needs {s.needs}{s.final && " · FINAL"}</li>)}</ol>}</div>}
      </Section>
    </div>
  );
}

interface Role { id: number; key: string; name_en: string; permissions: string[]; assigned: number }
export function RolesTab() {
  const roles = useAsync(() => get<Role[]>("/api/roles"));
  const cat = useAsync(() => get<{ permissions: string[]; scopes: string[] }>("/api/permissions"));
  const users = useAsync(() => get<{ id: number; username: string }[]>("/api/users"));
  const { busy, run } = useAction();
  const [f, setF] = useState({ key: "", name_en: "", name_fa: "", permissions: [] as string[] });
  const [asg, setAsg] = useState({ user_id: 0, role_key: "", scope_type: "org", scope_value: "", valid_to: "" });
  const [eff, setEff] = useState<Record<string, unknown> | null>(null);
  return (
    <div>
      <Section title="Custom roles (permissions)">
        <ErrorBox message={roles.error} />
        {(roles.data ?? []).length === 0 ? <Empty title="No custom roles" /> : <table className="mb-3 w-full text-sm"><tbody>{roles.data!.map((r) => <tr key={r.id} className="border-t border-black/5"><td className="td ps-0 font-medium">{r.key}<div className="text-xs font-normal text-ink-muted">{r.name_en}</div></td><td className="td text-xs">{r.permissions.join(", ")}</td><td className="td text-xs">{r.assigned} assigned</td><td className="td text-end"><button className="text-xs text-status-critical hover:underline" onClick={async () => { await run(() => del(`/api/roles/${r.id}`), "Deleted"); roles.reload(); }}>Delete</button></td></tr>)}</tbody></table>}
        <div className="grid gap-2 md:grid-cols-3"><Field label="Key" className="mb-0"><input className="input" value={f.key} onChange={(e) => setF({ ...f, key: e.target.value })} /></Field><Field label="Name (EN)" className="mb-0"><input className="input" value={f.name_en} onChange={(e) => setF({ ...f, name_en: e.target.value })} /></Field><Field label="نام (FA)" className="mb-0"><input className="input" dir="rtl" value={f.name_fa} onChange={(e) => setF({ ...f, name_fa: e.target.value })} /></Field></div>
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">{(cat.data?.permissions ?? []).map((p) => <label key={p} className="flex items-center gap-1.5 text-xs"><input type="checkbox" checked={f.permissions.includes(p)} onChange={(e) => setF({ ...f, permissions: e.target.checked ? [...f.permissions, p] : f.permissions.filter((x) => x !== p) })} />{p}</label>)}</div>
        <button className="btn-brand mt-3" disabled={busy || !f.key || f.permissions.length === 0} onClick={async () => { const r = await run(() => post("/api/roles", f), "Role created"); if (r) { setF({ key: "", name_en: "", name_fa: "", permissions: [] }); roles.reload(); } }}>Add role</button>
      </Section>
      <Section title="Give a role to a person (scope and period)">
        <div className="grid gap-2 md:grid-cols-5">
          <select className="input" value={asg.user_id} onChange={(e) => setAsg({ ...asg, user_id: Number(e.target.value) })} aria-label="User"><option value={0}>User…</option>{(users.data ?? []).map((u) => <option key={u.id} value={u.id}>{u.username}</option>)}</select>
          <select className="input" value={asg.role_key} onChange={(e) => setAsg({ ...asg, role_key: e.target.value })} aria-label="Role"><option value="">Role…</option>{(roles.data ?? []).map((r) => <option key={r.id}>{r.key}</option>)}</select>
          <select className="input" value={asg.scope_type} onChange={(e) => setAsg({ ...asg, scope_type: e.target.value })} aria-label="Scope">{(cat.data?.scopes ?? []).map((s) => <option key={s}>{s}</option>)}</select>
          <input className="input" placeholder="scope id (unit / family)" value={asg.scope_value} onChange={(e) => setAsg({ ...asg, scope_value: e.target.value })} aria-label="Scope id" />
          <input className="input" type="date" value={asg.valid_to} onChange={(e) => setAsg({ ...asg, valid_to: e.target.value })} aria-label="Valid until" />
        </div>
        <div className="mt-2 flex gap-2"><button className="btn-primary" disabled={busy || !asg.user_id || !asg.role_key} onClick={async () => { await run(() => post(`/api/users/${asg.user_id}/roles`, { role_key: asg.role_key, scope_type: asg.scope_type, scope_value: asg.scope_value ? Number(asg.scope_value) : null, valid_to: asg.valid_to || null }), "Assigned"); roles.reload(); }}>Assign</button>
          <button className="btn-ghost" disabled={!asg.user_id} onClick={async () => { const r = await run(() => get<Record<string, unknown>>(`/api/users/${asg.user_id}/effective-access`)); if (r) setEff(r); }}>Show effective access</button></div>
        {eff && <pre className="mt-3 max-h-72 overflow-auto rounded-lg bg-plane p-3 text-xs">{JSON.stringify(eff, null, 2)}</pre>}
      </Section>
    </div>
  );
}

export function IfsTab() {
  const st = useAsync(() => get<{ adapter: string; label: string; contract_confirmed: boolean; write_enabled: boolean; direction: string; schedule: { enabled: boolean; interval_hours: number }; last_run: { status: string; mode: string; finished_at: string; error: string } | null }>("/api/ifs/status"));
  const runs = useAsync(() => get<{ id: number; mode: string; trigger: string; status: string; started_at: string; discrepancy_count: number; error: string; counts: Record<string, Record<string, number>> }[]>("/api/ifs/runs"));
  const [detail, setDetail] = useState<{ discrepancies: { entity: string; id: string; issue: string; detail: string }[] } | null>(null);
  const { busy, run } = useAction();
  return (
    <Section title="IFS synchronisation (from IFS into this system)">
      <ErrorBox message={st.error} />
      {st.data && <div className={`mb-3 rounded-lg p-3 text-sm ${st.data.adapter === "mock" ? "bg-amber-50 text-amber-900" : "bg-plane"}`}><b>{st.data.label}</b><div className="text-xs">Write-back to IFS: {st.data.write_enabled ? "enabled (not implemented)" : "disabled"} · API contract {st.data.contract_confirmed ? "confirmed" : "not confirmed"}</div></div>}
      <div className="mb-3 flex flex-wrap gap-2">
        <button className="btn-primary" disabled={busy} onClick={async () => { await run(() => post("/api/ifs/sync", { mode: "incremental" }), "Synchronised"); runs.reload(); st.reload(); }}>Sync now (incremental)</button>
        <button className="btn-ghost" disabled={busy} onClick={async () => { await run(() => post("/api/ifs/sync", { mode: "full" }), "Full synchronisation done"); runs.reload(); st.reload(); }}>Full sync</button>
        <button className="btn-ghost" disabled={busy} onClick={async () => { await run(() => put("/api/ifs/schedule", { enabled: !st.data?.schedule.enabled, interval_hours: st.data?.schedule.interval_hours ?? 24 }), "Schedule updated"); st.reload(); }}>{st.data?.schedule.enabled ? "Turn scheduled sync off" : "Turn scheduled sync on"}</button>
      </div>
      {(runs.data ?? []).length === 0 ? <Empty title="No runs yet" /> : <table className="w-full text-sm"><thead><tr><th className="th ps-0 text-start">Started</th><th className="th text-start">Mode</th><th className="th text-start">Status</th><th className="th text-start">Changes</th><th className="th text-start">Discrepancies</th></tr></thead>
        <tbody>{runs.data!.map((r) => <tr key={r.id} className="border-t border-black/5"><td className="td ps-0">{fmtDateTime(r.started_at)}</td><td className="td">{r.mode} · {r.trigger}</td><td className="td">{r.status}{r.error && <div className="text-xs text-status-critical">{r.error}</div>}</td><td className="td text-xs">{Object.entries(r.counts).map(([k, c]) => `${k} +${c.created}/~${c.updated}`).join(" ")}</td>
          <td className="td">{r.discrepancy_count > 0 ? <button className="text-series-1 hover:underline" onClick={async () => { const d = await run(() => get<{ discrepancies: never[] }>(`/api/ifs/runs/${r.id}`)); if (d) setDetail(d); }}>{r.discrepancy_count}</button> : 0}</td></tr>)}</tbody></table>}
      {detail && <ul className="mt-3 space-y-1 rounded-lg bg-plane p-3 text-xs">{detail.discrepancies.map((d, i) => <li key={i}><b>{d.entity}</b> {d.id}: {d.issue} — {d.detail}</li>)}</ul>}
    </Section>
  );
}

export function GlossaryTab() {
  const list = useAsync(() => get<{ id: number; fa: string; en: string; kind: string }[]>("/api/glossary"));
  const [f, setF] = useState({ fa: "", en: "", kind: "term" });
  const { busy, run } = useAction();
  return (
    <Section title="Persian / English glossary">
      {(list.data ?? []).length === 0 ? <Empty title="No terms yet" /> : <table className="mb-3 w-full text-sm"><tbody>{list.data!.map((g) => <tr key={g.id} className="border-t border-black/5"><td className="td ps-0" dir="rtl">{g.fa}</td><td className="td">{g.en}</td><td className="td text-xs text-ink-muted">{g.kind}</td><td className="td text-end"><button className="text-xs text-status-critical hover:underline" onClick={async () => { await run(() => del(`/api/glossary/${g.id}`)); list.reload(); }}>Delete</button></td></tr>)}</tbody></table>}
      <div className="flex flex-wrap items-end gap-2"><Field label="فارسی" className="mb-0"><input className="input" dir="rtl" value={f.fa} onChange={(e) => setF({ ...f, fa: e.target.value })} /></Field><Field label="English" className="mb-0"><input className="input" value={f.en} onChange={(e) => setF({ ...f, en: e.target.value })} /></Field>
        <select className="input w-36" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })} aria-label="Kind"><option value="term">term</option><option value="job_title">job title</option><option value="competency">competency</option></select>
        <button className="btn-brand" disabled={busy || !f.fa || !f.en} onClick={async () => { const r = await run(() => post("/api/glossary", f), "Added"); if (r) { setF({ fa: "", en: "", kind: "term" }); list.reload(); } }}>Add</button></div>
    </Section>
  );
}
