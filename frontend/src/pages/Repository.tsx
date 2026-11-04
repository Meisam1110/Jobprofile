import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { atLeast, fmtDate, get, post } from "../api";
import { Paged, ProfileSummary, SearchHit } from "../types";
import { Empty, ErrorBox, Modal, Pager, StatusPill, useAction, useAsync, useAuth, useTaxonomy, useToast } from "../ui";

interface SearchResponse { query: string; parsed: Record<string, string>; results: SearchHit[] }
type Row = { id: number; job_title: string; job_code: string; division: string; grade: string; status: string; sub: string; right: string; is_template?: boolean; is_active?: boolean };

export default function Repository() {
  const { user } = useAuth();
  const { tax } = useTaxonomy();
  const toast = useToast();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [showTemplates, setShowTemplates] = useState(false);
  const [bulk, setBulk] = useState<"grade" | "division" | null>(null);
  const [localQ, setLocalQ] = useState(params.get("q") ?? "");
  const { busy, run } = useAction();
  const canEdit = atLeast(user.role, "hr");

  const f = {
    q: params.get("q") ?? "", status: params.get("status") ?? "", grade: params.get("grade") ?? "", division: params.get("division") ?? "",
    department: params.get("department") ?? "", job_family: params.get("job_family") ?? "", template: params.get("template") ?? "",
    archived: params.get("archived") === "1", sort: params.get("sort") ?? "job_title", desc: params.get("desc") === "1", page: Number(params.get("page") ?? 1),
  };
  useEffect(() => setLocalQ(f.q), [f.q]);
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    value ? next.set(key, value) : next.delete(key);
    if (key !== "page") next.delete("page");
    setParams(next);
    setSelected(new Set());
  };

  const key = params.toString();
  const result = useAsync<{ rows: Row[]; total: number; parsed?: Record<string, string>; searching: boolean }>(async () => {
    if (f.q) {
      const r = await get<SearchResponse>("/api/search", { q: f.q, limit: 100, status: f.status, grade: f.grade, division: f.division, include_archived: f.archived });
      return { searching: true, total: r.results.length, parsed: r.parsed, rows: r.results.map((h) => ({ id: h.id, job_title: h.job_title, job_code: h.job_code, division: h.division, grade: h.grade, status: h.status, sub: h.location, right: `matched: ${h.match}` })) };
    }
    const p = await get<Paged<ProfileSummary>>("/api/profiles", {
      status: f.status, grade: f.grade, division: f.division, department: f.department, job_family: f.job_family,
      template: f.template || undefined, active: f.archived ? undefined : true, sort: f.sort, desc: f.desc, page: f.page, page_size: 25,
    });
    return { searching: false, total: p.total, rows: p.items.map((x) => ({ id: x.id, job_title: x.job_title, job_code: x.job_code, division: x.division?.name ?? "", grade: x.grade?.code ?? "", status: x.status, sub: x.location, right: fmtDate(x.updated_at), is_template: x.is_template, is_active: x.is_active })) };
  }, [key]);

  const rows = result.data?.rows ?? [];
  const allSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const toggle = (id: number) => setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const hasFilters = Boolean(f.q || f.status || f.grade || f.division || f.department || f.job_family || f.template || f.archived);

  async function bulkAction(action: string, value?: string) {
    const r = await run(() => post<{ updated: number }>("/api/profiles/bulk", { ids: [...selected], action, value }));
    if (r) { toast.ok(`${r.updated} profile${r.updated === 1 ? "" : "s"} updated`); setSelected(new Set()); setBulk(null); result.reload(); }
  }
  const sortHeader = (label: string, col: string) => (
    <button className="inline-flex items-center gap-1 font-semibold uppercase tracking-wide" onClick={() => { const next = new URLSearchParams(params); next.set("sort", col); f.sort === col && !f.desc ? next.set("desc", "1") : next.delete("desc"); next.delete("page"); setParams(next); }}>
      {label}{f.sort === col && <span aria-hidden>{f.desc ? "▼" : "▲"}</span>}
    </button>
  );
  const parsedChips = useMemo(() => Object.entries(result.data?.parsed ?? {}), [result.data]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div><h1 className="text-xl font-bold">Job Profiles</h1><p className="text-sm text-ink-muted">{result.data ? `${result.data.total.toLocaleString()} ${f.q ? "results" : "profiles"}` : "Loading…"}</p></div>
        {canEdit && (
          <div className="flex gap-2">
            <button className="btn-ghost" onClick={() => setShowTemplates(true)}>From template…</button>
            <Link to="/import-export" className="btn-ghost">Import</Link>
            <Link to="/profiles/new" className="btn-brand">+ New profile</Link>
          </div>
        )}
      </div>

      <div className="card p-3">
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); set("q", localQ.trim()); }}>
          <input className="input max-w-80" placeholder="Search… or try “published level 3 finance”" value={localQ} onChange={(e) => setLocalQ(e.target.value)} aria-label="Search profiles" />
          <button className="btn-primary" type="submit">Search</button>
          <select className="input max-w-44" value={f.division} onChange={(e) => set("division", e.target.value)} aria-label="Division"><option value="">All divisions</option>{tax?.divisions.map((d) => <option key={d.id} value={d.name}>{d.name}</option>)}</select>
          <select className="input max-w-32" value={f.grade} onChange={(e) => set("grade", e.target.value)} aria-label="Grade"><option value="">All levels</option>{tax?.grades.map((g) => <option key={g.id} value={g.code}>Level {g.code}</option>)}</select>
          <select className="input max-w-44" value={f.status} onChange={(e) => set("status", e.target.value)} aria-label="Status"><option value="">All statuses</option>{tax?.statuses.map((s) => <option key={s} value={s}>{s}</option>)}</select>
          <select className="input max-w-36" value={f.template} onChange={(e) => set("template", e.target.value)} aria-label="Templates"><option value="">Profiles + templates</option><option value="true">Templates only</option><option value="false">No templates</option></select>
          <label className="flex items-center gap-1.5 text-sm text-ink-secondary"><input type="checkbox" checked={f.archived} onChange={(e) => set("archived", e.target.checked ? "1" : "")} /> Include archived</label>
          {hasFilters && <button type="button" className="btn-ghost" onClick={() => { setParams(new URLSearchParams()); setSelected(new Set()); }}>Clear</button>}
        </form>
        {(parsedChips.length > 0 || f.job_family || f.department) && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-ink-muted">
            {parsedChips.length > 0 && <span>Understood:</span>}
            {parsedChips.map(([k, v]) => <span key={k} className="rounded-full bg-brand/30 px-2 py-0.5 font-medium text-brand-ink">{k}: {v}</span>)}
            {f.job_family && <span className="rounded-full bg-plane px-2 py-0.5">job family: {f.job_family}</span>}
            {f.department && <span className="rounded-full bg-plane px-2 py-0.5">department: {f.department}</span>}
          </div>
        )}
      </div>

      {canEdit && selected.size > 0 && (
        <div className="card flex flex-wrap items-center gap-2 border-brand bg-brand/10 p-3 text-sm" role="toolbar" aria-label="Bulk actions">
          <strong>{selected.size} selected</strong>
          <button className="btn-ghost" onClick={() => setBulk("grade")}>Set grade…</button>
          <button className="btn-ghost" onClick={() => setBulk("division")}>Set division…</button>
          <button className="btn-ghost" disabled={busy} onClick={() => bulkAction("set_template")}>Mark as template</button>
          <button className="btn-ghost" disabled={busy} onClick={() => bulkAction("unset_template")}>Unmark template</button>
          <button className="btn-ghost" disabled={busy} onClick={() => bulkAction("restore")}>Restore</button>
          <button className="btn-danger" disabled={busy} onClick={() => window.confirm(`Archive ${selected.size} profiles? They stay recoverable.`) && bulkAction("archive")}>Archive</button>
          {selected.size === 2 && <button className="btn-primary" onClick={() => { const [a, b] = [...selected]; navigate(`/compare?a=${a}&b=${b}`); }}>Compare the two</button>}
          <button className="ml-auto text-xs text-ink-muted hover:underline" onClick={() => setSelected(new Set())}>Clear selection</button>
        </div>
      )}

      <ErrorBox message={result.error} />
      <div className="card overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-plane">
            <tr>
              {canEdit && <th className="th w-8"><input type="checkbox" checked={allSelected} onChange={() => setSelected(allSelected ? new Set() : new Set(rows.map((r) => r.id)))} aria-label="Select all" /></th>}
              <th className="th">{f.q ? "Job title" : sortHeader("Job title", "job_title")}</th>
              <th className="th">Division</th>
              <th className="th">{f.q ? "Level" : sortHeader("Level", "grade")}</th>
              <th className="th">{f.q ? "Status" : sortHeader("Status", "status")}</th>
              <th className="th text-right">{f.q ? "Match" : sortHeader("Updated", "updated_at")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className={`cursor-pointer border-t border-black/5 hover:bg-plane ${r.is_active === false ? "opacity-60" : ""}`} onClick={() => navigate(`/profiles/${r.id}`)}>
                {canEdit && <td className="td" onClick={(e) => e.stopPropagation()}><input type="checkbox" checked={selected.has(r.id)} onChange={() => toggle(r.id)} aria-label={`Select ${r.job_title}`} /></td>}
                <td className="td"><div className="font-medium">{r.job_title}{r.is_template && <span className="ml-2 rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-900">TEMPLATE</span>}</div><div className="text-xs text-ink-muted">{r.job_code}{r.sub && ` · ${r.sub}`}</div></td>
                <td className="td text-ink-secondary">{r.division || "—"}</td>
                <td className="td">{r.grade ? <span className="rounded bg-plane px-1.5 py-0.5 text-xs font-semibold">{r.grade}</span> : <span className="text-ink-muted">—</span>}</td>
                <td className="td"><StatusPill status={r.status} /></td>
                <td className="td text-right text-xs text-ink-muted">{r.right}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {result.data && rows.length === 0 && (
          <div className="p-6">
            <Empty title={hasFilters ? "No profiles match these filters" : "No job profiles yet"}>
              {hasFilters ? "Try clearing a filter or searching with different words." : canEdit ? <>Create one with <b>+ New profile</b> or <Link className="text-series-1 underline" to="/import-export">import your existing profiles</Link>.</> : "Profiles will appear here once HR publishes them."}
            </Empty>
          </div>
        )}
      </div>
      {!f.q && result.data && <Pager page={f.page} total={result.data.total} pageSize={25} onPage={(p) => set("page", String(p))} />}

      {bulk && (
        <Modal title={bulk === "grade" ? "Set grade" : "Set division"} onClose={() => setBulk(null)}>
          <BulkValue kind={bulk} onApply={(v) => bulkAction(bulk === "grade" ? "set_grade" : "set_division", v)} />
        </Modal>
      )}
      {showTemplates && <TemplatePicker onClose={() => setShowTemplates(false)} />}
    </div>
  );
}

function BulkValue({ kind, onApply }: { kind: "grade" | "division"; onApply: (v: string) => void }) {
  const { tax } = useTaxonomy();
  const [v, setV] = useState("");
  return (
    <div>
      {kind === "grade" ? (
        <select className="input" value={v} onChange={(e) => setV(e.target.value)} aria-label="Grade"><option value="">(clear grade)</option>{tax?.grades.map((g) => <option key={g.id} value={g.code}>Level {g.code} — {g.band}</option>)}</select>
      ) : (
        <><input className="input" list="bulk-div" value={v} onChange={(e) => setV(e.target.value)} placeholder="Division name" aria-label="Division" /><datalist id="bulk-div">{tax?.divisions.map((d) => <option key={d.id} value={d.name} />)}</datalist></>
      )}
      <p className="mt-2 text-xs text-ink-muted">Applies to every selected profile and is recorded in each one's version history.</p>
      <div className="mt-3 flex justify-end"><button className="btn-primary" onClick={() => onApply(v)}>Apply</button></div>
    </div>
  );
}

function TemplatePicker({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const { busy, run } = useAction();
  const templates = useAsync(() => get<Paged<ProfileSummary>>("/api/profiles", { template: true, active: true, page_size: 100 }));
  const items = templates.data?.items ?? [];
  return (
    <Modal title="Start from a template" onClose={onClose}>
      {templates.loading ? <p className="text-sm text-ink-muted">Loading…</p> : items.length === 0 ? (
        <Empty title="No templates yet">Open any profile and choose “Mark as template”, or select profiles in the list and use the bulk action.</Empty>
      ) : (
        <ul className="max-h-96 space-y-1.5 overflow-auto">
          {items.map((t) => (
            <li key={t.id}>
              <button className="flex w-full items-center justify-between rounded-lg border border-black/10 px-3 py-2 text-left text-sm hover:bg-plane" disabled={busy}
                onClick={async () => { const c = await run(() => post<{ id: number }>(`/api/profiles/${t.id}/duplicate`)); if (c) navigate(`/profiles/${c.id}/edit`); }}>
                <span className="font-medium">{t.job_title}</span><span className="text-xs text-ink-muted">Level {t.grade?.code ?? "—"} · {t.division?.name ?? ""}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Modal>
  );
}
