import { useState } from "react";
import { del, fmtDateTime, get, patch, post, roleLabel } from "../../api";
import { Employee, Paged, UserRecord } from "../../types";
import { Empty, ErrorBox, Field, Modal, Section, useAction, useAsync, useAuth } from "../../ui";

const ROLE_HELP: Record<string, string> = {
  employee: "View profiles, own career & skills, suggest changes",
  manager: "+ review early workflow stages, see people, reports and talent insight",
  hrbp: "+ sees the profiles, people and positions of the org units they cover (assigned by an administrator); reviews, does not author",
  hr: "+ create / edit / import profiles, manage org data, give the intermediate approvals",
  oa: "+ the FINAL approval: only the OA specialist publishes (and signs) profiles",
  admin: "+ users, API keys, workflow, taxonomy, backup and audit (cannot publish)",
};

export function UsersTab() {
  const { user: me } = useAuth();
  const users = useAsync(() => get<UserRecord[]>("/api/users"));
  const [editing, setEditing] = useState<UserRecord | "new" | null>(null);
  const { busy, run } = useAction();
  const isAdmin = me.role === "admin";
  return (
    <Section title="User accounts" actions={isAdmin && <button className="btn-brand" onClick={() => setEditing("new")}>+ Add user</button>}>
      <ErrorBox message={users.error} />
      <table className="w-full text-sm"><thead><tr><th className="th pl-0">User</th><th className="th">Role</th><th className="th">Last sign-in</th><th className="th">Status</th><th /></tr></thead>
        <tbody>{users.data?.map((u) => (
          <tr key={u.id} className="border-t border-black/5"><td className="td pl-0"><div className="font-medium">{u.full_name || u.username}</div><div className="text-xs text-ink-muted">{u.username}{u.email && ` · ${u.email}`}</div></td><td className="td">{roleLabel(u.role)}{u.auth_source === "ldap" && <span className="ml-1 rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-900" title="Signs in with the Active Directory account; role follows the AD groups">AD</span>}</td><td className="td text-xs text-ink-muted">{fmtDateTime(u.last_login)}</td><td className="td">{u.is_active ? <span className="text-green-800">Active</span> : <span className="text-ink-muted">Disabled</span>}</td>
            <td className="td text-right">{isAdmin && <button className="text-xs text-series-1 hover:underline" disabled={busy} onClick={() => setEditing(u)}>Edit</button>}</td></tr>))}</tbody></table>
      <div className="mt-3 grid gap-1 text-xs text-ink-muted md:grid-cols-2">{Object.entries(ROLE_HELP).map(([r, t]) => <div key={r}><b className="text-ink-secondary">{roleLabel(r)}:</b> {t}</div>)}</div>
      {editing && <UserForm u={editing === "new" ? null : editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); users.reload(); }} run={run} />}
    </Section>
  );
}

function UserForm({ u, onClose, onDone, run }: { u: UserRecord | null; onClose: () => void; onDone: () => void; run: <T>(fn: () => Promise<T>, ok?: string) => Promise<T | undefined> }) {
  const [f, setF] = useState({ username: u?.username ?? "", full_name: u?.full_name ?? "", email: u?.email ?? "", role: u?.role ?? "employee", password: "", is_active: u?.is_active ?? true, employee_id: u?.employee_id ?? null as number | null });
  const [empQ, setEmpQ] = useState("");
  const emps = useAsync(() => (empQ.length >= 2 ? get<Paged<Employee>>("/api/employees", { q: empQ, page_size: 6 }) : Promise.resolve(null)), [empQ]);
  const save = async () => {
    const r = await run(() => (u ? patch(`/api/users/${u.id}`, { full_name: f.full_name, email: f.email, role: f.role, is_active: f.is_active, employee_id: f.employee_id, ...(f.password ? { password: f.password } : {}) }) : post("/api/users", { username: f.username, full_name: f.full_name, email: f.email, role: f.role, password: f.password, employee_id: f.employee_id })), "Saved");
    if (r) onDone();
  };
  return (
    <Modal title={u ? `Edit ${u.username}` : "Add user"} onClose={onClose}>
      <div className="grid gap-x-3 md:grid-cols-2">
        <Field label="Username"><input className="input" disabled={!!u} value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} autoComplete="off" /></Field>
        <Field label="Role"><select className="input" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>{Object.keys(ROLE_HELP).map((r) => <option key={r} value={r}>{roleLabel(r)}</option>)}</select></Field>
        <Field label="Full name"><input className="input" value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Email (for notifications)"><input className="input" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        {u?.auth_source === "ldap" ? <div className="mb-3 rounded-lg bg-blue-50 p-2 text-xs text-blue-900 md:col-span-2">This person signs in with their Active Directory account — there is no local password. If AD group mapping is configured, their role is reset from AD groups at every sign-in.</div> : null}
        {u?.auth_source !== "ldap" && <Field label={u ? "New password (leave empty to keep)" : "Password (8+ characters)"}><input className="input" type="password" autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>}
        <Field label="Linked employee record" hint="Lets the person see their own career page"><input className="input" placeholder={f.employee_id ? `Linked (#${f.employee_id})` : "Search employees…"} value={empQ} onChange={(e) => setEmpQ(e.target.value)} />
          {emps.data && emps.data.items.length > 0 && <div className="mt-1 rounded-lg border border-black/10 bg-white">{emps.data.items.map((e) => <button key={e.id} type="button" className="block w-full px-3 py-1.5 text-left text-sm hover:bg-plane" onClick={() => { setF({ ...f, employee_id: e.id }); setEmpQ(""); }}>{e.full_name} <span className="text-xs text-ink-muted">{e.employee_no}</span></button>)}</div>}
          {f.employee_id && <button type="button" className="mt-1 text-xs text-status-critical hover:underline" onClick={() => setF({ ...f, employee_id: null })}>Unlink</button>}</Field>
      </div>
      {u && <label className="mb-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={f.is_active} onChange={(e) => setF({ ...f, is_active: e.target.checked })} /> Account is active</label>}
      <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={!f.username.trim() || (!u && f.password.length < 8)} onClick={save}>Save</button></div>
    </Modal>
  );
}

interface KeyRow { id: number; name: string; prefix: string; role: string; is_active: boolean; created_at: string; last_used: string | null }

export function ApiKeysTab() {
  const keys = useAsync(() => get<KeyRow[]>("/api/api-keys"));
  const { busy, run } = useAction();
  const [name, setName] = useState("");
  const [role, setRole] = useState("employee");
  const [created, setCreated] = useState("");
  return (
    <Section title="API keys">
      <p className="mb-3 text-sm text-ink-secondary">Keys let other systems (HRIS, ATS, LMS, Power BI) call the REST API with the header <code>X-API-Key</code>. Read-only keys can fetch data but not change it.</p>
      <div className="mb-3 flex flex-wrap items-end gap-3">
        <Field label="Name" className="mb-0"><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Power BI" /></Field>
        <Field label="Access" className="mb-0"><select className="input" value={role} onChange={(e) => setRole(e.target.value)}><option value="employee">Read-only</option><option value="manager">Manager</option><option value="hr">HR (read/write)</option></select></Field>
        <button className="btn-brand" disabled={busy || !name.trim()} onClick={async () => { const r = await run(() => post<{ key: string }>("/api/api-keys", { name, role })); if (r) { setCreated(r.key); setName(""); keys.reload(); } }}>Create key</button>
      </div>
      {created && <div className="mb-3 rounded-lg bg-amber-50 p-3 text-sm"><b>Copy this key now — it will not be shown again:</b><div className="mt-1 break-all rounded bg-white p-2 font-mono text-xs">{created}</div><button className="mt-2 text-xs text-series-1 hover:underline" onClick={() => setCreated("")}>I have copied it</button></div>}
      {(keys.data ?? []).length === 0 ? <Empty title="No API keys yet" /> : (
        <table className="w-full text-sm"><thead><tr><th className="th pl-0">Name</th><th className="th">Prefix</th><th className="th">Access</th><th className="th">Last used</th><th /></tr></thead>
          <tbody>{keys.data!.map((k) => <tr key={k.id} className={`border-t border-black/5 ${k.is_active ? "" : "opacity-50"}`}><td className="td pl-0 font-medium">{k.name}</td><td className="td font-mono text-xs">{k.prefix}…</td><td className="td">{k.role === "employee" ? "read-only" : k.role}</td><td className="td text-xs text-ink-muted">{fmtDateTime(k.last_used)}</td><td className="td text-right">{k.is_active ? <button className="text-xs text-status-critical hover:underline" onClick={() => window.confirm(`Revoke “${k.name}”?`) && run(() => del(`/api/api-keys/${k.id}`), "Revoked").then(keys.reload)}>Revoke</button> : <span className="text-xs text-ink-muted">revoked</span>}</td></tr>)}</tbody></table>
      )}
    </Section>
  );
}
