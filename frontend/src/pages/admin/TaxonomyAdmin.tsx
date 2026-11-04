import { useState } from "react";
import { atLeast, del, get, post, put } from "../../api";
import { Paged } from "../../types";
import { Empty, Field, Modal, Pager, Section, useAction, useAsync, useAuth, useDebounced, useTaxonomy } from "../../ui";

export function TaxonomyTab() {
  const { user } = useAuth();
  const { tax, reload } = useTaxonomy();
  const { busy, run } = useAction();
  const isAdmin = user.role === "admin";
  const [grade, setGrade] = useState({ code: "", band: "" });
  const [rf, setRf] = useState("");
  const [jf, setJf] = useState("");
  if (!tax) return null;
  const rename = async (path: string, id: number, current: string) => { const name = window.prompt("New name", current); if (name && name.trim() && name !== current) { await run(() => put(`/api/admin/${path}/${id}`, { name }), "Renamed"); reload(); } };
  const remove = async (path: string, id: number, label: string) => { if (window.confirm(`Delete ${label}?`)) { await run(() => del(`/api/admin/${path}/${id}`), "Deleted"); reload(); } };
  return (
    <div>
      <Section title="Grades / levels" actions={<span className="text-xs text-ink-muted">Used for filters, analytics and job evaluation</span>}>
        <table className="mb-3 w-full text-sm"><tbody>{tax.grades.map((g) => (
          <tr key={g.id} className="border-t border-black/5"><td className="td pl-0 font-semibold">{g.code}</td><td className="td text-ink-secondary">{g.band || "—"}</td><td className="td text-right">{isAdmin && <><button className="mr-3 text-xs text-series-1 hover:underline" onClick={async () => { const band = window.prompt("Band / description", g.band); if (band !== null) { await run(() => put(`/api/admin/grades/${g.id}`, { band }), "Saved"); reload(); } }}>Edit</button><button className="text-xs text-status-critical hover:underline" onClick={() => remove("grades", g.id, `grade ${g.code}`)}>Delete</button></>}</td></tr>))}</tbody></table>
        {isAdmin && <div className="flex flex-wrap items-end gap-2"><Field label="Code" className="mb-0"><input className="input w-24" value={grade.code} onChange={(e) => setGrade({ ...grade, code: e.target.value })} /></Field><Field label="Band / meaning" className="mb-0"><input className="input w-64" value={grade.band} onChange={(e) => setGrade({ ...grade, band: e.target.value })} /></Field><button className="btn-ghost" disabled={busy || !grade.code.trim()} onClick={async () => { await run(() => post("/api/admin/grades", grade), "Grade added"); setGrade({ code: "", band: "" }); reload(); }}>Add grade</button></div>}
      </Section>

      <div className="grid gap-4 lg:grid-cols-2">
        <Section title={`Role families (${tax.role_families.length})`}>
          <ul className="mb-3 max-h-64 space-y-1 overflow-auto text-sm">{tax.role_families.map((r) => <li key={r.id} className="flex items-center justify-between rounded bg-plane px-2 py-1">{r.name}<span className="flex gap-2 text-xs"><button className="text-series-1 hover:underline" onClick={() => rename("role-families", r.id, r.name)}>rename</button><button className="text-status-critical hover:underline" onClick={() => remove("role-families", r.id, r.name)}>delete</button></span></li>)}{tax.role_families.length === 0 && <li className="text-ink-muted">None yet — created from imports and profiles.</li>}</ul>
          <div className="flex gap-2"><input className="input" placeholder="New role family" value={rf} onChange={(e) => setRf(e.target.value)} aria-label="New role family" /><button className="btn-ghost" disabled={busy || !rf.trim()} onClick={async () => { await run(() => post("/api/admin/role-families", { name: rf }), "Added"); setRf(""); reload(); }}>Add</button></div>
        </Section>
        <Section title={`Job families (${tax.job_families.length})`}>
          <ul className="mb-3 max-h-64 space-y-1 overflow-auto text-sm">{tax.job_families.slice(0, 200).map((r) => <li key={r.id} className="flex items-center justify-between rounded bg-plane px-2 py-1">{r.name}<span className="flex gap-2 text-xs"><button className="text-series-1 hover:underline" onClick={() => rename("job-families", r.id, r.name)}>rename</button><button className="text-status-critical hover:underline" onClick={() => remove("job-families", r.id, r.name)}>delete</button></span></li>)}{tax.job_families.length === 0 && <li className="text-ink-muted">None yet.</li>}{tax.job_families.length > 200 && <li className="text-xs text-ink-muted">Showing the first 200.</li>}</ul>
          <div className="flex gap-2"><input className="input" placeholder="New job family" value={jf} onChange={(e) => setJf(e.target.value)} aria-label="New job family" /><button className="btn-ghost" disabled={busy || !jf.trim()} onClick={async () => { await run(() => post("/api/admin/job-families", { name: jf }), "Added"); setJf(""); reload(); }}>Add</button></div>
        </Section>
      </div>
      <CompetencyCatalog />
    </div>
  );
}

interface CompRow { id: number; name: string; comp_type: string; category: string; usage: number }

function CompetencyCatalog() {
  const { tax } = useTaxonomy();
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [page, setPage] = useState(1);
  const dq = useDebounced(q, 300);
  const list = useAsync(() => get<Paged<CompRow> & { items: CompRow[] }>("/api/competencies", { q: dq, comp_type: type, limit: 20, page }), [dq, type, page]);
  const { busy, run } = useAction();
  const [merge, setMerge] = useState<CompRow | null>(null);
  const [adding, setAdding] = useState(false);
  return (
    <Section title="Competency catalog" actions={<button className="btn-ghost" onClick={() => setAdding(true)}>+ Add competency</button>}>
      <div className="mb-3 flex gap-2"><input className="input max-w-64" placeholder="Search…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search competencies" /><select className="input w-auto" value={type} onChange={(e) => { setType(e.target.value); setPage(1); }} aria-label="Type"><option value="">All types</option>{tax?.competency_types.map((t) => <option key={t}>{t}</option>)}</select></div>
      {(list.data?.items ?? []).length === 0 ? <Empty title="No competencies">They are created automatically when profiles use them, or add them here.</Empty> : (
        <table className="w-full text-sm"><thead><tr><th className="th pl-0">Competency</th><th className="th">Type</th><th className="th">Category</th><th className="th">Used by</th><th /></tr></thead>
          <tbody>{list.data!.items.map((c) => <tr key={c.id} className="border-t border-black/5"><td className="td pl-0 font-medium">{c.name}</td><td className="td">{c.comp_type}</td><td className="td text-ink-secondary">{c.category || "—"}</td><td className="td tabular-nums">{c.usage}</td><td className="td text-right text-xs"><button className="mr-3 text-series-1 hover:underline" onClick={() => setMerge(c)}>merge into…</button><button className="text-status-critical hover:underline" disabled={busy || c.usage > 0} title={c.usage > 0 ? "In use — merge it instead" : ""} onClick={async () => { if (window.confirm(`Delete “${c.name}”?`)) { await run(() => del(`/api/admin/competencies/${c.id}`), "Deleted"); list.reload(); } }}>delete</button></td></tr>)}</tbody></table>
      )}
      {list.data && <Pager page={page} total={list.data.total} pageSize={20} onPage={setPage} />}
      {merge && <MergeModal from={merge} onClose={() => setMerge(null)} onDone={() => { setMerge(null); list.reload(); }} />}
      {adding && <AddCompetency onClose={() => setAdding(false)} onDone={() => { setAdding(false); list.reload(); }} />}
    </Section>
  );
}

function MergeModal({ from, onClose, onDone }: { from: CompRow; onClose: () => void; onDone: () => void }) {
  const [q, setQ] = useState("");
  const dq = useDebounced(q, 250);
  const hits = useAsync(() => (dq.length >= 2 ? get<{ items: CompRow[] }>("/api/competencies", { q: dq, limit: 8 }) : Promise.resolve(null)), [dq]);
  const { busy, run } = useAction();
  return (
    <Modal title={`Merge “${from.name}” into…`} onClose={onClose}>
      <p className="mb-2 text-sm text-ink-secondary">All {from.usage} profile{from.usage === 1 ? "" : "s"} using it will switch to the competency you choose (the higher required level is kept). “{from.name}” is then removed.</p>
      <input className="input" placeholder="Search the competency to keep…" value={q} onChange={(e) => setQ(e.target.value)} autoFocus aria-label="Competency to keep" />
      <ul className="mt-2 space-y-1">{hits.data?.items.filter((c) => c.id !== from.id).map((c) => <li key={c.id}><button className="flex w-full justify-between rounded-lg border border-black/10 px-3 py-2 text-left text-sm hover:bg-plane" disabled={busy} onClick={async () => { const r = await run(() => post<{ merged_profiles: number }>("/api/admin/competencies/merge", { from_id: from.id, to_id: c.id })); if (r) onDone(); }}><span>{c.name}</span><span className="text-xs text-ink-muted">{c.comp_type} · {c.usage} profiles</span></button></li>)}</ul>
    </Modal>
  );
}

function AddCompetency({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { tax } = useTaxonomy();
  const { busy, run } = useAction();
  const [f, setF] = useState({ name: "", comp_type: "Technical", category: "" });
  return (
    <Modal title="Add competency" onClose={onClose}>
      <Field label="Name"><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} autoFocus /></Field>
      <div className="grid grid-cols-2 gap-3"><Field label="Type"><select className="input" value={f.comp_type} onChange={(e) => setF({ ...f, comp_type: e.target.value })}>{tax?.competency_types.map((t) => <option key={t}>{t}</option>)}</select></Field><Field label="Category"><input className="input" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} /></Field></div>
      <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy || !f.name.trim()} onClick={async () => { const r = await run(() => post("/api/admin/competencies", f), "Added"); if (r) onDone(); }}>Add</button></div>
    </Modal>
  );
}

export function CustomFieldsTab() {
  const { tax, reload } = useTaxonomy();
  const { busy, run } = useAction();
  const [f, setF] = useState({ label: "", field_type: "text", options: "", required: false });
  if (!tax) return null;
  const add = async () => {
    const r = await run(() => post("/api/admin/custom-fields", { label: f.label, field_type: f.field_type, required: f.required, options: f.options.split(",").map((s) => s.trim()).filter(Boolean) }), "Field added");
    if (r) { setF({ label: "", field_type: "text", options: "", required: false }); reload(); }
  };
  return (
    <Section title="Custom fields (dynamic metadata)">
      <p className="mb-3 text-sm text-ink-secondary">Add your own fields to every job profile — for example cost centre, risk class or remote-work days. They appear in the editor under “Additional fields”. A <b>required</b> field must be filled before a profile can be submitted for approval.</p>
      {tax.custom_fields.length === 0 ? <Empty title="No custom fields yet" /> : (
        <table className="mb-4 w-full text-sm"><thead><tr><th className="th pl-0">Label</th><th className="th">Type</th><th className="th">Options</th><th className="th">Required</th><th /></tr></thead>
          <tbody>{tax.custom_fields.map((c) => <tr key={c.id} className="border-t border-black/5"><td className="td pl-0 font-medium">{c.label}<div className="font-mono text-[10px] text-ink-muted">{c.name}</div></td><td className="td">{c.field_type}</td><td className="td text-xs text-ink-secondary">{c.options.join(", ") || "—"}</td><td className="td">{c.required ? "Yes" : "—"}</td><td className="td text-right"><button className="text-xs text-status-critical hover:underline" onClick={async () => { if (window.confirm(`Delete “${c.label}”? Values already saved on profiles are kept but hidden.`)) { await run(() => del(`/api/admin/custom-fields/${c.id}`), "Deleted"); reload(); } }}>delete</button></td></tr>)}</tbody></table>
      )}
      <div className="grid items-end gap-3 md:grid-cols-5">
        <Field label="Label" className="mb-0 md:col-span-2"><input className="input" value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} /></Field>
        <Field label="Type" className="mb-0"><select className="input" value={f.field_type} onChange={(e) => setF({ ...f, field_type: e.target.value })}>{["text", "number", "date", "select", "boolean"].map((t) => <option key={t}>{t}</option>)}</select></Field>
        <Field label="Options (comma separated)" className="mb-0"><input className="input" disabled={f.field_type !== "select"} value={f.options} onChange={(e) => setF({ ...f, options: e.target.value })} /></Field>
        <label className="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" checked={f.required} onChange={(e) => setF({ ...f, required: e.target.checked })} /> Required</label>
      </div>
      <button className="btn-brand mt-3" disabled={busy || !f.label.trim()} onClick={add}>Add field</button>
    </Section>
  );
}

export const canSeeTaxonomy = (role: string) => atLeast(role, "hr");
