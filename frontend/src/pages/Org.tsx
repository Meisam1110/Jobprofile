import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { atLeast, del, get, post, put, upload } from "../api";
import { Employee, GapAnalysis, OrgNode, Paged, Position } from "../types";
import { CoverageBar, Empty, ErrorBox, Field, Level, Loading, Modal, Pager, ProfilePicker, Tabs, useAction, useAsync, useAuth, useDebounced } from "../ui";

export default function Org() {
  const { user } = useAuth();
  const tabs = (atLeast(user.role, "manager") ? ["Org chart", "People", "Positions"] : ["Org chart"]) as readonly string[];
  const [tab, setTab] = useState("Org chart");
  return (
    <div className="space-y-4">
      <div><h1 className="text-xl font-bold">Organization</h1><p className="text-sm text-ink-muted">Units, people and positions connected to job profiles.</p></div>
      <div className="card"><Tabs tabs={tabs} active={tab} onChange={setTab} /><div className="p-5">{tab === "Org chart" && <Chart />}{tab === "People" && <People />}{tab === "Positions" && <Positions />}</div></div>
    </div>
  );
}

// ---------------------------------------------------------------- org chart
function flatten(nodes: OrgNode[]): OrgNode[] { return nodes.flatMap((n) => [n, ...flatten(n.children)]); }

function Chart() {
  const { user } = useAuth();
  const canEdit = atLeast(user.role, "hr");
  const tree = useAsync(() => get<OrgNode[]>("/api/org/tree"));
  const [edit, setEdit] = useState<{ node?: OrgNode; parent?: OrgNode } | null>(null);
  const { busy, run } = useAction();
  if (tree.loading && !tree.data) return <Loading />;
  if (tree.error) return <ErrorBox message={tree.error} />;
  const nodes = tree.data ?? [];
  return (
    <div>
      <div className="mb-3 flex justify-between"><p className="text-sm text-ink-muted">Counts show active profiles, employees, positions and vacancies per unit.</p>{canEdit && <button className="btn-brand" onClick={() => setEdit({})}>+ Add unit</button>}</div>
      {nodes.length === 0 ? <Empty title="No organization units yet">Units are created automatically when you import profiles or employees, or add them here.</Empty> : (
        <ul className="space-y-1">{nodes.map((n) => <Node key={n.id} node={n} depth={0} canEdit={canEdit} onAdd={(parent) => setEdit({ parent })} onEdit={(node) => setEdit({ node })} onDelete={(node) => window.confirm(`Delete “${node.name}”?`) && run(() => del(`/api/org/units/${node.id}`), "Unit deleted").then(tree.reload)} busy={busy} />)}</ul>
      )}
      {edit && <UnitModal node={edit.node} parent={edit.parent} all={flatten(nodes)} onClose={() => setEdit(null)} onDone={() => { setEdit(null); tree.reload(); }} />}
    </div>
  );
}

function Node({ node, depth, canEdit, onAdd, onEdit, onDelete, busy }: { node: OrgNode; depth: number; canEdit: boolean; onAdd: (p: OrgNode) => void; onEdit: (n: OrgNode) => void; onDelete: (n: OrgNode) => void; busy: boolean }) {
  const [open, setOpen] = useState(depth < 1);
  return (
    <li>
      <div className="flex items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-plane" style={{ marginLeft: depth * 20 }}>
        <button className="w-5 text-ink-muted" onClick={() => setOpen((o) => !o)} aria-label={open ? "Collapse" : "Expand"} aria-expanded={open} disabled={node.children.length === 0}>{node.children.length ? (open ? "▾" : "▸") : "·"}</button>
        <span className="font-medium">{node.name}</span><span className="rounded bg-plane px-1.5 py-0.5 text-[10px] uppercase text-ink-muted">{node.unit_type}{node.code && ` · ${node.code}`}</span>
        <span className="ml-auto flex gap-3 text-xs text-ink-muted"><span title="Profiles">📁 {node.profiles}</span><span title="Employees">👤 {node.employees}</span><span title="Positions">💺 {node.positions}</span>{node.vacancies > 0 && <span className="text-amber-700" title="Vacancies">⚠ {node.vacancies} vacant</span>}</span>
        {canEdit && <span className="flex gap-1 text-xs"><button className="text-series-1 hover:underline" onClick={() => onAdd(node)}>+ sub-unit</button><button className="text-series-1 hover:underline" onClick={() => onEdit(node)}>edit</button><button className="text-status-critical hover:underline" disabled={busy} onClick={() => onDelete(node)}>delete</button></span>}
      </div>
      {open && node.children.length > 0 && <ul className="space-y-1">{node.children.map((c) => <Node key={c.id} node={c} depth={depth + 1} canEdit={canEdit} onAdd={onAdd} onEdit={onEdit} onDelete={onDelete} busy={busy} />)}</ul>}
    </li>
  );
}

function UnitModal({ node, parent, all, onClose, onDone }: { node?: OrgNode; parent?: OrgNode; all: OrgNode[]; onClose: () => void; onDone: () => void }) {
  const { busy, run } = useAction();
  const [name, setName] = useState(node?.name ?? "");
  const [code, setCode] = useState(node?.code ?? "");
  const [type, setType] = useState(node?.unit_type ?? (parent ? (parent.unit_type === "division" ? "department" : "team") : "division"));
  const [parentId, setParentId] = useState<number | "">(node ? node.parent_id ?? "" : parent?.id ?? "");
  const save = async () => {
    const body = { name, code, unit_type: type, parent_id: parentId === "" ? null : parentId };
    const r = await run(() => (node ? put(`/api/org/units/${node.id}`, body) : post("/api/org/units", body)), "Saved");
    if (r) onDone();
  };
  return (
    <Modal title={node ? "Edit unit" : "Add unit"} onClose={onClose}>
      <Field label="Name"><input className="input" value={name} onChange={(e) => setName(e.target.value)} autoFocus /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Type"><select className="input" value={type} disabled={!!node} onChange={(e) => setType(e.target.value)}><option value="division">Division</option><option value="department">Department</option><option value="team">Team</option></select></Field>
        <Field label="Code"><input className="input" value={code} onChange={(e) => setCode(e.target.value)} /></Field>
      </div>
      <Field label="Parent unit"><select className="input" value={parentId} onChange={(e) => setParentId(e.target.value ? Number(e.target.value) : "")}><option value="">(top level)</option>{all.filter((n) => n.id !== node?.id).map((n) => <option key={n.id} value={n.id}>{n.name} ({n.unit_type})</option>)}</select></Field>
      <div className="mt-3 flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy || !name.trim()} onClick={save}>Save</button></div>
    </Modal>
  );
}

// ------------------------------------------------------------------- people
function People() {
  const { user } = useAuth();
  const canEdit = atLeast(user.role, "hr");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("active");
  const dq = useDebounced(q, 300);
  const list = useAsync(() => get<Paged<Employee>>("/api/employees", { q: dq, page, status, page_size: 25 }), [dq, page, status]);
  const [selected, setSelected] = useState<number | null>(null);
  const [editing, setEditing] = useState<Employee | "new" | null>(null);
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <input className="input max-w-72" placeholder="Search name, number or title…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search people" />
        <select className="input w-auto" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }} aria-label="Status"><option value="active">Active</option><option value="inactive">Inactive</option><option value="">All</option></select>
        {canEdit && <div className="ml-auto flex gap-2"><ImportButton label="Import CSV / Excel" url="/api/employees/import" onDone={list.reload} /><button className="btn-brand" onClick={() => setEditing("new")}>+ Add person</button></div>}
      </div>
      <ErrorBox message={list.error} />
      {list.data && list.data.items.length === 0 ? <Empty title="No people found">{canEdit ? <>Import a CSV/Excel file with columns <code>Employee No, Full Name, Email, Job Title, Department, Manager, Job Code, Skills</code> (skills like <code>Python:4; SQL:3</code>).</> : "Nobody matches."}</Empty> : (
        <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr><th className="th pl-0">Name</th><th className="th">Role (profile)</th><th className="th">Unit</th><th className="th">Manager</th><th className="th">Skills</th></tr></thead>
          <tbody>{list.data?.items.map((e) => (
            <tr key={e.id} className="cursor-pointer border-t border-black/5 hover:bg-plane" onClick={() => setSelected(e.id)}>
              <td className="td pl-0"><div className="font-medium">{e.full_name}</div><div className="text-xs text-ink-muted">{e.employee_no}</div></td>
              <td className="td">{e.profile_title ? <span>{e.profile_title}</span> : <span className="text-ink-muted">{e.job_title || "—"} <span className="rounded bg-amber-100 px-1 text-[10px] text-amber-900">no profile</span></span>}</td>
              <td className="td text-ink-secondary">{e.org_unit || "—"}</td><td className="td text-ink-secondary">{e.manager || "—"}</td><td className="td tabular-nums">{e.skills.length}</td>
            </tr>))}</tbody></table></div>
      )}
      {list.data && <Pager page={page} total={list.data.total} pageSize={25} onPage={setPage} />}
      {selected !== null && <PersonModal id={selected} canEdit={canEdit} onClose={() => setSelected(null)} onEdit={(e) => { setSelected(null); setEditing(e); }} />}
      {editing && <EmployeeForm emp={editing === "new" ? null : editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); list.reload(); }} />}
    </div>
  );
}

function GapView({ title, gap }: { title: string; gap: GapAnalysis | null }) {
  if (!gap) return null;
  return (
    <div className="mb-4">
      <div className="mb-1 flex items-center justify-between"><h3 className="text-sm font-bold">{title}</h3><CoverageBar value={gap.coverage} /></div>
      {!gap.has_requirements ? <p className="text-sm text-ink-muted">This role has no required skills or competencies defined yet.</p> : gap.gaps.length === 0 ? <p className="text-sm text-green-800">No gaps — all requirements are met.</p> : (
        <table className="w-full text-sm"><thead><tr><th className="th pl-0">Gap</th><th className="th">Required</th><th className="th">Current</th></tr></thead><tbody>{gap.gaps.map((g) => <tr key={g.name} className="border-t border-black/5"><td className="td pl-0">{g.name}<span className="ml-1 text-[10px] uppercase text-ink-muted">{g.requirement}</span></td><td className="td"><Level value={g.required} /></td><td className="td"><Level value={g.current} /></td></tr>)}</tbody></table>
      )}
      {gap.future.length > 0 && <p className="mt-1 text-xs text-ink-muted">Future skills to build: {gap.future.map((f) => f.name).join(", ")}</p>}
    </div>
  );
}

function PersonModal({ id, canEdit, onClose, onEdit }: { id: number; canEdit: boolean; onClose: () => void; onEdit: (e: Employee) => void }) {
  const d = useAsync(() => get<Employee & { gap_current: GapAnalysis | null; gap_aspiration: GapAnalysis | null }>(`/api/employees/${id}`), [id]);
  const e = d.data;
  return (
    <Modal title={e?.full_name ?? "Employee"} onClose={onClose} wide>
      {!e ? <Loading /> : (
        <div>
          <p className="mb-3 text-sm text-ink-secondary">{e.employee_no} · {e.job_title || "—"} · {e.org_unit || "no unit"}{e.manager && ` · reports to ${e.manager}`}</p>
          <p className="mb-3 text-sm">Current profile: {e.profile_id ? <Link className="text-series-1 underline" to={`/profiles/${e.profile_id}`} onClick={onClose}>{e.profile_title}</Link> : <span className="text-ink-muted">none assigned</span>}</p>
          <GapView title="Skills vs current role" gap={e.gap_current} />
          <GapView title="Skills vs aspiration role" gap={e.gap_aspiration} />
          <h3 className="mb-1 text-sm font-bold">Recorded skills</h3>
          {e.skills.length === 0 ? <p className="text-sm text-ink-muted">No skills recorded.</p> : <div className="grid gap-1.5 md:grid-cols-2">{e.skills.map((s) => <div key={s.name} className="flex items-center justify-between rounded bg-plane px-2 py-1 text-sm">{s.name}<Level value={s.level} /></div>)}</div>}
          {canEdit && <div className="mt-4 flex justify-end"><button className="btn-primary" onClick={() => onEdit(e)}>Edit</button></div>}
        </div>
      )}
    </Modal>
  );
}

function EmployeePicker({ label, valueName, onPick }: { label: string; valueName?: string; onPick: (e: Employee | null) => void }) {
  const [q, setQ] = useState("");
  const dq = useDebounced(q, 250);
  const hits = useAsync(() => (dq.length >= 2 ? get<Paged<Employee>>("/api/employees", { q: dq, page_size: 8 }) : Promise.resolve(null)), [dq]);
  return (
    <div className="relative"><span className="label">{label}</span>
      <input className="input" placeholder="Search…" value={q || valueName || ""} onChange={(e) => { setQ(e.target.value); if (!e.target.value) onPick(null); }} aria-label={label} />
      {q && hits.data && hits.data.items.length > 0 && <div className="absolute z-30 mt-1 w-full overflow-hidden rounded-lg border border-black/10 bg-white shadow-lg">{hits.data.items.map((e) => <button key={e.id} type="button" className="block w-full px-3 py-2 text-left text-sm hover:bg-plane" onClick={() => { onPick(e); setQ(""); }}>{e.full_name} <span className="text-xs text-ink-muted">{e.employee_no}</span></button>)}</div>}
    </div>
  );
}

function EmployeeForm({ emp, onClose, onDone }: { emp: Employee | null; onClose: () => void; onDone: () => void }) {
  const { busy, run } = useAction();
  const tree = useAsync(() => get<OrgNode[]>("/api/org/tree"));
  const [f, setF] = useState({ employee_no: emp?.employee_no ?? "", full_name: emp?.full_name ?? "", email: emp?.email ?? "", job_title: emp?.job_title ?? "", org_unit_id: emp?.org_unit_id ?? null as number | null, profile_id: emp?.profile_id ?? null as number | null, profile_title: emp?.profile_title ?? "", aspiration_profile_id: emp?.aspiration_profile_id ?? null as number | null, manager_id: emp?.manager_id ?? null as number | null, manager: emp?.manager ?? "", status: emp?.status ?? "active", skills: emp?.skills ?? [] as { name: string; level: number }[] });
  const units = useMemo(() => flatten(tree.data ?? []), [tree.data]);
  const save = async () => {
    const body = { ...f, profile_title: undefined, manager: undefined };
    const r = await run(() => (emp ? put(`/api/employees/${emp.id}`, body) : post("/api/employees", body)), "Saved");
    if (r) onDone();
  };
  return (
    <Modal title={emp ? "Edit person" : "Add person"} onClose={onClose} wide>
      <div className="grid gap-x-3 md:grid-cols-3">
        <Field label="Employee number *"><input className="input" disabled={!!emp} value={f.employee_no} onChange={(e) => setF({ ...f, employee_no: e.target.value })} /></Field>
        <Field label="Full name *" className="md:col-span-2"><input className="input" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Email"><input className="input" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Job title"><input className="input" value={f.job_title} onChange={(e) => setF({ ...f, job_title: e.target.value })} /></Field>
        <Field label="Status"><select className="input" value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="active">Active</option><option value="inactive">Inactive</option></select></Field>
        <Field label="Org unit"><select className="input" value={f.org_unit_id ?? ""} onChange={(e) => setF({ ...f, org_unit_id: e.target.value ? Number(e.target.value) : null })}><option value="">—</option>{units.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>
        <ProfilePicker label="Job profile (current role)" selectedLabel={f.profile_title} onPick={(p) => setF({ ...f, profile_id: p.id, profile_title: p.job_title })} />
        <EmployeePicker label="Manager" valueName={f.manager} onPick={(m) => setF({ ...f, manager_id: m?.id ?? null, manager: m?.full_name ?? "" })} />
      </div>
      <div className="mt-3 text-xs font-semibold uppercase tracking-wide text-ink-muted">Skills (level 1–5)</div>
      {f.skills.map((s, i) => (
        <div key={i} className="mb-1.5 flex gap-2"><input className="input" value={s.name} placeholder="Skill" onChange={(e) => setF({ ...f, skills: f.skills.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)) })} aria-label="Skill" /><select className="input w-28" value={s.level} onChange={(e) => setF({ ...f, skills: f.skills.map((x, j) => (j === i ? { ...x, level: Number(e.target.value) } : x)) })} aria-label="Level">{[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>Level {n}</option>)}</select><button className="btn-ghost" onClick={() => setF({ ...f, skills: f.skills.filter((_, j) => j !== i) })} aria-label="Remove skill">✕</button></div>
      ))}
      <button className="btn-ghost" onClick={() => setF({ ...f, skills: [...f.skills, { name: "", level: 3 }] })}>+ Add skill</button>
      <div className="mt-4 flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy || !f.employee_no.trim() || !f.full_name.trim()} onClick={save}>Save</button></div>
    </Modal>
  );
}

// ---------------------------------------------------------------- positions
function Positions() {
  const { user } = useAuth();
  const canEdit = atLeast(user.role, "hr");
  const [filter, setFilter] = useState<"" | "vacant" | "noprofile">("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const dq = useDebounced(q, 300);
  const list = useAsync(() => get<Paged<Position>>("/api/positions", { q: dq, page, vacant: filter === "vacant" ? true : undefined, no_profile: filter === "noprofile" ? true : undefined, page_size: 25 }), [dq, page, filter]);
  const [editing, setEditing] = useState<Position | "new" | null>(null);
  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <input className="input max-w-64" placeholder="Search code or title…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} aria-label="Search positions" />
        <select className="input w-auto" value={filter} onChange={(e) => { setFilter(e.target.value as typeof filter); setPage(1); }} aria-label="Filter"><option value="">All positions</option><option value="vacant">Vacant only</option><option value="noprofile">Without a profile</option></select>
        {canEdit && <div className="ml-auto flex gap-2"><ImportButton label="Import CSV / Excel" url="/api/positions/import" onDone={list.reload} /><button className="btn-brand" onClick={() => setEditing("new")}>+ Add position</button></div>}
      </div>
      <ErrorBox message={list.error} />
      {list.data && list.data.items.length === 0 ? <Empty title="No positions found">{canEdit ? <>Import a file with columns <code>Position Code, Title, Job Code, Department, Employee No, Vacant</code>.</> : ""}</Empty> : (
        <table className="w-full text-sm"><thead><tr><th className="th pl-0">Position</th><th className="th">Profile</th><th className="th">Unit</th><th className="th">Holder</th></tr></thead>
          <tbody>{list.data?.items.map((p) => (
            <tr key={p.id} className={`border-t border-black/5 ${canEdit ? "cursor-pointer hover:bg-plane" : ""}`} onClick={() => canEdit && setEditing(p)}>
              <td className="td pl-0"><div className="font-medium">{p.position_code}</div><div className="text-xs text-ink-muted">{p.title}</div></td>
              <td className="td">{p.profile_id ? <Link className="hover:underline" to={`/profiles/${p.profile_id}`} onClick={(e) => e.stopPropagation()}>{p.profile_title}</Link> : <span className="rounded bg-amber-100 px-1.5 text-xs text-amber-900">no profile</span>}</td>
              <td className="td text-ink-secondary">{p.org_unit || "—"}</td><td className="td">{p.is_vacant ? <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-900">VACANT</span> : p.incumbent || "—"}</td>
            </tr>))}</tbody></table>
      )}
      {list.data && <Pager page={page} total={list.data.total} pageSize={25} onPage={setPage} />}
      {editing && <PositionForm pos={editing === "new" ? null : editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); list.reload(); }} />}
    </div>
  );
}

function PositionForm({ pos, onClose, onDone }: { pos: Position | null; onClose: () => void; onDone: () => void }) {
  const { busy, run } = useAction();
  const tree = useAsync(() => get<OrgNode[]>("/api/org/tree"));
  const [f, setF] = useState({ position_code: pos?.position_code ?? "", title: pos?.title ?? "", profile_id: pos?.profile_id ?? null as number | null, profile_title: pos?.profile_title ?? "", org_unit_id: pos?.org_unit_id ?? null as number | null, incumbent_id: pos?.incumbent_id ?? null as number | null, incumbent: pos?.incumbent ?? "", is_vacant: pos?.is_vacant ?? false, status: pos?.status ?? "approved" });
  const units = useMemo(() => flatten(tree.data ?? []), [tree.data]);
  const save = async () => { const body = { ...f, profile_title: undefined, incumbent: undefined }; const r = await run(() => (pos ? put(`/api/positions/${pos.id}`, body) : post("/api/positions", body)), "Saved"); if (r) onDone(); };
  const remove = async () => { if (pos && window.confirm("Delete this position?")) { await run(() => del(`/api/positions/${pos.id}`), "Deleted"); onDone(); } };
  return (
    <Modal title={pos ? "Edit position" : "Add position"} onClose={onClose}>
      <div className="grid gap-x-3 md:grid-cols-2">
        <Field label="Position code *"><input className="input" disabled={!!pos} value={f.position_code} onChange={(e) => setF({ ...f, position_code: e.target.value })} /></Field>
        <Field label="Title"><input className="input" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
        <ProfilePicker label="Job profile" selectedLabel={f.profile_title} onPick={(p) => setF({ ...f, profile_id: p.id, profile_title: p.job_title })} />
        <Field label="Org unit"><select className="input" value={f.org_unit_id ?? ""} onChange={(e) => setF({ ...f, org_unit_id: e.target.value ? Number(e.target.value) : null })}><option value="">—</option>{units.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></Field>
        <EmployeePicker label="Incumbent" valueName={f.incumbent} onPick={(e) => setF({ ...f, incumbent_id: e?.id ?? null, incumbent: e?.full_name ?? "", is_vacant: e ? false : f.is_vacant })} />
        <Field label="Status"><select className="input" value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="approved">Approved</option><option value="planned">Planned</option><option value="frozen">Frozen</option></select></Field>
      </div>
      <label className="mb-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={f.is_vacant} disabled={!!f.incumbent_id} onChange={(e) => setF({ ...f, is_vacant: e.target.checked })} /> Vacant (open vacancy)</label>
      <div className="flex justify-between">{pos ? <button className="btn-danger" onClick={remove}>Delete</button> : <span />}<div className="flex gap-2"><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy || !f.position_code.trim()} onClick={save}>Save</button></div></div>
    </Modal>
  );
}

function ImportButton({ label, url, onDone }: { label: string; url: string; onDone: () => void }) {
  const ref = useRef<HTMLInputElement>(null);
  const { busy, run } = useAction();
  const [result, setResult] = useState<{ created: number; updated: number; errors: { row: number; error: string }[] } | null>(null);
  return (
    <>
      <input ref={ref} type="file" accept=".csv,.xlsx,.xlsm" hidden onChange={async (e) => { const file = e.target.files?.[0]; e.target.value = ""; if (!file) return; const r = await run(() => upload<NonNullable<typeof result>>(url, file)); if (r) { setResult(r); onDone(); } }} />
      <button className="btn-ghost" disabled={busy} onClick={() => ref.current?.click()}>{busy ? "Importing…" : label}</button>
      {result && <Modal title="Import finished" onClose={() => setResult(null)}><p className="text-sm">Created <b>{result.created}</b>, updated <b>{result.updated}</b>.</p>{result.errors.length > 0 && <ul className="mt-2 max-h-48 list-disc overflow-auto pl-5 text-sm text-status-critical">{result.errors.map((er, i) => <li key={i}>Row {er.row}: {er.error}</li>)}</ul>}</Modal>}
    </>
  );
}
