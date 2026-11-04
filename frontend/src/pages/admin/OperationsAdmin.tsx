import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { del, download, fmtDateTime, get, post, upload } from "../../api";
import { Empty, ErrorBox, Field, Modal, Pager, Section, useAction, useAsync, useAuth } from "../../ui";

interface System { version: string; database: string; ai_configured: boolean; ai_model: string | null; smtp_configured: boolean; sso_enabled: boolean; ldap_enabled?: boolean; ldap_server?: string; ldap_default_role?: string; ldap_group_mappings?: number; scan_interval_hours: number; last_scan: { at: string | null; result: { review_due: number; expired: number } | null }; counts: Record<string, number> }
interface Hook { id: number; name: string; url: string; events: string[]; has_secret: boolean; last_status: string; last_attempt: string | null }

export function IntegrationsTab() {
  const sys = useAsync(() => get<System>("/api/admin/system"));
  const hooks = useAsync(() => get<{ events: string[]; items: Hook[] }>("/api/admin/webhooks"));
  const { busy, run } = useAction();
  const [f, setF] = useState({ name: "", url: "", secret: "", events: [] as string[] });
  const s = sys.data;
  const badge = (ok: boolean, on: string, off: string) => <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${ok ? "bg-green-100 text-green-900" : "bg-gray-200 text-gray-700"}`}>{ok ? on : off}</span>;
  return (
    <div>
      <Section title="System status">
        {!s ? <p className="text-sm text-ink-muted">Loading…</p> : (
          <dl className="grid gap-3 text-sm md:grid-cols-2">
            <div className="flex items-center justify-between rounded-lg bg-plane p-3"><dt>Generative AI (Claude API){s.ai_model && <span className="ml-1 text-xs text-ink-muted">{s.ai_model}</span>}</dt><dd>{badge(s.ai_configured, "Configured", "Library mode — set JPMS_ANTHROPIC_API_KEY")}</dd></div>
            <div className="flex items-center justify-between rounded-lg bg-plane p-3"><dt>E-mail notifications (SMTP)</dt><dd>{badge(s.smtp_configured, "Configured", "Not configured — set JPMS_SMTP_HOST")}</dd></div>
            <div className="flex items-center justify-between rounded-lg bg-plane p-3"><dt>Single sign-on (Entra ID / OIDC)</dt><dd>{badge(s.sso_enabled, "Enabled", "Off — set JPMS_OIDC_ISSUER")}</dd></div>
            <div className="rounded-lg bg-plane p-3"><div className="flex items-center justify-between"><dt>Active Directory sign-in (LDAP)</dt><dd>{badge(!!s.ldap_enabled, "Enabled", "Off — set JPMS_LDAP_URL")}</dd></div>
              {s.ldap_enabled && <LdapTest server={s.ldap_server ?? ""} mappings={s.ldap_group_mappings ?? 0} defaultRole={s.ldap_default_role ?? "employee"} />}</div>
            <div className="flex items-center justify-between rounded-lg bg-plane p-3"><dt>Database · version</dt><dd className="text-xs">{s.database} · v{s.version}</dd></div>
            <div className="rounded-lg bg-plane p-3 md:col-span-2"><dt className="text-xs font-semibold uppercase text-ink-muted">Records</dt><dd className="mt-1 flex flex-wrap gap-x-5 gap-y-1">{Object.entries(s.counts).map(([k, v]) => <span key={k}><b>{v.toLocaleString()}</b> {k.replaceAll("_", " ")}</span>)}</dd></div>
          </dl>
        )}
        <p className="mt-3 text-xs text-ink-muted">These switches are environment settings on the server (see the installation guide). Microsoft Teams and Outlook integrate through webhooks (below) and e-mail notifications; Power BI reads the REST API with a read-only API key.</p>
      </Section>
      <Section title="Webhooks (Teams-compatible)">
        <p className="mb-3 text-sm text-ink-secondary">Send a message to Microsoft Teams, Slack or any HTTP endpoint when profiles are created, submitted, approved, published, or when changes are suggested. Teams “incoming webhook” URLs work directly.</p>
        {(hooks.data?.items ?? []).length === 0 ? <Empty title="No webhooks yet" /> : (
          <table className="mb-4 w-full text-sm"><thead><tr><th className="th pl-0">Name</th><th className="th">Events</th><th className="th">Last delivery</th><th /></tr></thead>
            <tbody>{hooks.data!.items.map((h) => <tr key={h.id} className="border-t border-black/5"><td className="td pl-0 font-medium">{h.name}<div className="max-w-xs truncate text-xs font-normal text-ink-muted">{h.url}</div></td><td className="td text-xs">{h.events.length ? h.events.join(", ") : "all events"}</td><td className="td text-xs text-ink-muted">{h.last_status || "never"}{h.last_attempt && ` · ${fmtDateTime(h.last_attempt)}`}</td><td className="td text-right text-xs"><button className="mr-3 text-series-1 hover:underline" disabled={busy} onClick={async () => { await run(() => post(`/api/admin/webhooks/${h.id}/test`), "Test sent"); hooks.reload(); }}>test</button><button className="text-status-critical hover:underline" onClick={async () => { await run(() => del(`/api/admin/webhooks/${h.id}`), "Deleted"); hooks.reload(); }}>delete</button></td></tr>)}</tbody></table>
        )}
        <div className="grid gap-3 md:grid-cols-3"><Field label="Name" className="mb-0"><input className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field><Field label="URL" className="mb-0 md:col-span-2"><input className="input" value={f.url} onChange={(e) => setF({ ...f, url: e.target.value })} placeholder="https://…" /></Field></div>
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">{(hooks.data?.events ?? []).map((e) => <label key={e} className="flex items-center gap-1.5 text-xs"><input type="checkbox" checked={f.events.includes(e)} onChange={(ev) => setF({ ...f, events: ev.target.checked ? [...f.events, e] : f.events.filter((x) => x !== e) })} />{e}</label>)}</div>
        <p className="mt-1 text-xs text-ink-muted">Leave all unticked to receive every event.</p>
        <button className="btn-brand mt-3" disabled={busy || !f.url.trim()} onClick={async () => { const r = await run(() => post("/api/admin/webhooks", f), "Webhook added"); if (r) { setF({ name: "", url: "", secret: "", events: [] }); hooks.reload(); } }}>Add webhook</button>
      </Section>
    </div>
  );
}

function LdapTest({ server, mappings, defaultRole }: { server: string; mappings: number; defaultRole: string }) {
  const { busy, run } = useAction();
  const [name, setName] = useState("");
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  return (
    <div className="mt-2 text-xs text-ink-secondary">
      <div>Server {server} · {mappings} group mapping{mappings === 1 ? "" : "s"} · default role {defaultRole}</div>
      <div className="mt-2 flex gap-2"><input className="input" placeholder="Domain username to look up (optional)" value={name} onChange={(e) => setName(e.target.value)} aria-label="Directory user to test" />
        <button className="btn-ghost whitespace-nowrap" disabled={busy} onClick={async () => { const r = await run(() => post<{ ok: boolean; message: string }>("/api/admin/ldap/test", { username: name })); if (r) setResult(r); }}>Test connection</button></div>
      {result && <div role="status" className={`mt-2 rounded-lg p-2 ${result.ok ? "bg-green-50 text-green-900" : "bg-red-50 text-red-900"}`}>{result.message}</div>}
    </div>
  );
}

export function DataTab() {
  const { busy, run } = useAction();
  const { user } = useAuth();
  const isAdmin = user.role === "admin";
  const sys = useAsync(() => (isAdmin ? get<System>("/api/admin/system") : Promise.resolve(null)), [isAdmin]);
  const [dupList, setDupList] = useState<{ a_id: number; a_title: string; b_id: number; b_title: string; score: number }[] | null>(null);
  const [scan, setScan] = useState<{ review_due: number; expired: number; checked: number } | null>(null);
  const restoreRef = useRef<HTMLInputElement>(null);
  const [showReset, setShowReset] = useState(false);
  return (
    <div>
      <Section title="Data quality">
        <div className="grid gap-4 md:grid-cols-2">
          <div><h3 className="text-sm font-semibold">Duplicate detection</h3><p className="mb-2 text-xs text-ink-muted">Finds pairs of highly similar active profiles that may be merged or retired.</p><button className="btn-primary" disabled={busy} onClick={async () => { const r = await run(() => get<NonNullable<typeof dupList>>("/api/analytics/duplicates")); if (r) setDupList(r); }}>Scan for duplicates</button>
            {dupList && <ul className="mt-3 max-h-64 space-y-1.5 overflow-auto text-sm">{dupList.map((d) => <li key={`${d.a_id}-${d.b_id}`} className="rounded-lg bg-plane p-2.5"><Link className="font-medium hover:underline" to={`/profiles/${d.a_id}`}>{d.a_title}</Link> <span className="text-ink-muted">↔</span> <Link className="font-medium hover:underline" to={`/profiles/${d.b_id}`}>{d.b_title}</Link><span className="ml-2 text-xs text-ink-muted">{(d.score * 100).toFixed(0)}% similar</span> <Link className="ml-2 text-xs text-series-1 hover:underline" to={`/compare?a=${d.a_id}&b=${d.b_id}`}>compare</Link></li>)}{dupList.length === 0 && <li className="text-ink-muted">No likely duplicates found.</li>}</ul>}</div>
          <div><h3 className="text-sm font-semibold">Review reminders</h3><p className="mb-2 text-xs text-ink-muted">The server checks automatically every {sys.data?.scan_interval_hours ?? 24} hours; run it now to notify HR about profiles that are due or overdue.</p><button className="btn-primary" disabled={busy} onClick={async () => { const r = await run(() => post<NonNullable<typeof scan>>("/api/admin/review-scan")); if (r) setScan(r); }}>Run review scan</button>
            {scan && <p className="mt-2 rounded-lg bg-plane p-3 text-sm">{scan.checked} published profiles checked · {scan.review_due} due for review · {scan.expired} long overdue.</p>}</div>
        </div>
      </Section>
      {isAdmin && <><Section title="Backup & restore">
        <p className="mb-3 text-sm text-ink-secondary">A backup is a single file containing everything (profiles, people, users, settings, history). Keep copies somewhere safe. Restoring replaces the current data; the current database is saved first.</p>
        <div className="flex flex-wrap gap-2"><button className="btn-primary" disabled={busy} onClick={() => run(() => download("/api/admin/backup"))}>⬇ Download backup</button>
          <input ref={restoreRef} type="file" accept=".db,.sqlite" hidden onChange={async (e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f && window.confirm("Replace ALL current data with this backup?")) { const r = await run(() => upload<{ previous_database_saved_as: string }>("/api/admin/restore", f)); if (r) { alert(`Restored. The previous database was saved as:\n${r.previous_database_saved_as}`); window.location.reload(); } } }} />
          <button className="btn-ghost" disabled={busy} onClick={() => restoreRef.current?.click()}>Restore from backup…</button></div>
      </Section>
      <Section title="Remove all data">
        <p className="mb-3 text-sm text-ink-secondary">Deletes every job profile, employee, position, org unit, competency and skill — for example to clear a trial import before loading real data. User accounts, settings, grades, custom fields and the audit log are kept. <b>This cannot be undone</b>; download a backup first.</p>
        <button className="btn-danger" onClick={() => setShowReset(true)}>Remove all data…</button>
      </Section></>}
      {showReset && <ResetModal onClose={() => setShowReset(false)} />}
    </div>
  );
}

function ResetModal({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState("");
  const { busy, run } = useAction();
  return (
    <Modal title="Remove all data" onClose={onClose}>
      <p className="mb-3 text-sm">Type <b>DELETE ALL DATA</b> to confirm.</p>
      <input className="input" value={text} onChange={(e) => setText(e.target.value)} aria-label="Confirmation" autoFocus />
      <div className="mt-3 flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-danger" disabled={busy || text !== "DELETE ALL DATA"} onClick={async () => { const r = await run(() => post("/api/admin/reset-data", { confirm: text }), "All data removed"); if (r) { onClose(); window.location.assign("/"); } }}>Delete everything</button></div>
    </Modal>
  );
}

interface AuditRow { id: number; actor: string; action: string; entity: string; entity_id: string; detail: Record<string, unknown>; created_at: string }

export function AuditTab() {
  const { user } = useAuth();
  const [page, setPage] = useState(1);
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const log = useAsync(() => get<{ total: number; items: AuditRow[] }>("/api/admin/audit", { page, action, actor, page_size: 50 }), [page, action, actor]);
  if (user.role !== "admin") return <ErrorBox message="Administrators only." />;
  return (
    <Section title="Audit log" actions={<span className="text-xs text-ink-muted">{log.data?.total.toLocaleString()} entries</span>}>
      <div className="mb-3 flex gap-2"><input className="input max-w-52" placeholder="Filter by action (e.g. update)" value={action} onChange={(e) => { setAction(e.target.value); setPage(1); }} aria-label="Action" /><input className="input max-w-52" placeholder="Filter by user" value={actor} onChange={(e) => { setActor(e.target.value); setPage(1); }} aria-label="User" /></div>
      <ErrorBox message={log.error} />
      <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr><th className="th pl-0">When</th><th className="th">User</th><th className="th">Action</th><th className="th">Entity</th><th className="th">Detail</th></tr></thead>
        <tbody>{log.data?.items.map((r) => <tr key={r.id} className="border-t border-black/5"><td className="td whitespace-nowrap pl-0 text-xs text-ink-muted">{fmtDateTime(r.created_at)}</td><td className="td">{r.actor}</td><td className="td font-medium">{r.action}</td><td className="td text-ink-secondary">{r.entity} {r.entity_id && `#${r.entity_id}`}</td><td className="td max-w-xs truncate text-xs text-ink-muted" title={JSON.stringify(r.detail)}>{Object.keys(r.detail ?? {}).length ? JSON.stringify(r.detail) : ""}</td></tr>)}</tbody></table></div>
      {log.data && <Pager page={page} total={log.data.total} pageSize={50} onPage={setPage} />}
    </Section>
  );
}
