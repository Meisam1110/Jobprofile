import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { download, upload } from "../api";
import { Empty, ErrorBox, Section, useAction, useTaxonomy } from "../ui";

interface ImportStats { created: number; updated: number; skipped: number; skipped_modified: number; competencies: number; career_edges: number; errors: { row: number | null; title: string; error: string }[] }
interface DraftResult { draft: Record<string, unknown>; warnings: string[]; source: string; provider?: string }

export default function ImportExport() {
  const navigate = useNavigate();
  const { tax } = useTaxonomy();
  const { busy, run } = useAction();
  const sheetRef = useRef<HTMLInputElement>(null);
  const docRef = useRef<HTMLInputElement>(null);
  const [overwrite, setOverwrite] = useState(false);
  const [divMap, setDivMap] = useState("");
  const [stats, setStats] = useState<ImportStats | null>(null);
  const [mapError, setMapError] = useState("");
  const [status, setStatus] = useState("");
  const [division, setDivision] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);

  function pickSheet() {
    setMapError("");
    if (divMap.trim()) {
      try { const parsed = JSON.parse(divMap); if (typeof parsed !== "object" || Array.isArray(parsed)) throw new Error(); } catch { return setMapError('Division names must be JSON, e.g. {"NWG": "Network Group", "FIN": "Finance"}'); }
    }
    sheetRef.current?.click();
  }
  async function onSheet(file: File) {
    setStats(null);
    const r = await run(() => upload<ImportStats>("/api/import/excel", file, { overwrite: String(overwrite), division_map: divMap }));
    if (r) setStats(r);
  }
  async function onDoc(file: File) {
    setWarnings([]);
    const r = await run(() => upload<DraftResult>("/api/import/document", file));
    if (r) { setWarnings(r.warnings); navigate("/profiles/new", { state: { draft: r.draft } }); }
  }
  const dl = (path: string, q?: Record<string, string>, name?: string) => run(() => download(path, q, name));

  return (
    <div className="max-w-4xl space-y-4">
      <div><h1 className="text-xl font-bold">Import & Export</h1><p className="text-sm text-ink-muted">Bring existing profiles in, and get your data out in the format you need.</p></div>

      <Section title="Import profiles from Excel or CSV">
        <p className="mb-3 text-sm text-ink-secondary">Columns are matched by <b>header name</b> (e.g. <i>Title of Position, Level, Mission, Roles & Responsibilities, Technical Competencies, Division</i>) and the header row is found automatically, so most existing workbooks import as they are. Re-importing updates matching profiles instead of duplicating them, and never overwrites profiles that were edited in the app unless you ask it to.</p>
        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} /> Overwrite profiles edited in the app</label>
          <button className="btn-ghost" onClick={() => dl("/api/import/template", undefined, "job_profile_import_template.xlsx")}>⬇ Download the blank template</button>
        </div>
        <details className="mt-3 text-sm"><summary className="cursor-pointer text-ink-secondary">Division codes → names (optional)</summary>
          <textarea className="input mt-2 font-mono text-xs" rows={3} placeholder='{"NWG": "Network Group", "FIN": "Finance"}' value={divMap} onChange={(e) => setDivMap(e.target.value)} aria-label="Division names JSON" />
          <p className="mt-1 text-xs text-ink-muted">Use this when the workbook only has division codes. You can also rename units later under Organization.</p></details>
        <div className="mt-2"><ErrorBox message={mapError} /></div>
        <input ref={sheetRef} type="file" accept=".xlsx,.xlsm,.csv" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onSheet(f); }} />
        <button className="btn-brand mt-3" disabled={busy} onClick={pickSheet}>{busy ? "Importing…" : "Choose a file and import"}</button>
        {stats && (
          <div className="mt-4 rounded-xl bg-green-50 p-4 text-sm" role="status">
            <div className="font-semibold">Import complete</div>
            <div>Created <b>{stats.created}</b> · updated <b>{stats.updated}</b> · skipped <b>{stats.skipped}</b>{stats.skipped_modified > 0 && <> · protected (edited in app) <b>{stats.skipped_modified}</b></>}</div>
            <div className="text-xs text-ink-secondary">{stats.competencies} competency assignments · {stats.career_edges} career steps derived</div>
            {stats.errors.length > 0 && <details className="mt-2"><summary className="cursor-pointer text-status-critical">{stats.errors.length} rows could not be imported</summary><ul className="mt-1 list-disc pl-5 text-xs">{stats.errors.map((er, i) => <li key={i}>Row {er.row} {er.title && `(${er.title})`}: {er.error}</li>)}</ul></details>}
          </div>
        )}
      </Section>

      <Section title="Import a single document (Word, PDF or text)">
        <p className="mb-3 text-sm text-ink-secondary">A Word document in your profile template is read section by section. PDFs and free-form documents are converted with AI assistance. You always get to review the draft in the editor before anything is saved.</p>
        <input ref={docRef} type="file" accept=".docx,.pdf,.txt,.md" hidden onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onDoc(f); }} />
        <button className="btn-brand" disabled={busy} onClick={() => docRef.current?.click()}>Choose a document</button>
        {warnings.length > 0 && <ul className="mt-2 list-disc pl-5 text-sm text-amber-800">{warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
      </Section>

      <Section title="Export">
        <div className="mb-3 grid gap-3 md:grid-cols-3">
          <label className="block"><span className="label">Status</span><select className="input" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All</option>{tax?.statuses.filter((s) => s !== "Archived").map((s) => <option key={s}>{s}</option>)}</select></label>
          <label className="block"><span className="label">Division</span><select className="input" value={division} onChange={(e) => setDivision(e.target.value)}><option value="">All</option>{tax?.divisions.map((d) => <option key={d.id}>{d.name}</option>)}</select></label>
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="btn-primary" disabled={busy} onClick={() => dl("/api/export/excel", { status, division })}>Excel</button>
          <button className="btn-ghost" disabled={busy} onClick={() => dl("/api/export/csv", { status, division })}>CSV</button>
          <button className="btn-ghost" disabled={busy} onClick={() => dl("/api/export/json", { status, division })}>JSON (full detail)</button>
        </div>
        <p className="mt-2 text-xs text-ink-muted">Individual profiles export to PDF, Word, PowerPoint and JSON from their own page. Ready-made reports are under <b>Reports</b>.</p>
      </Section>

      <Section title="API & integrations">
        <Empty title="Connect other systems">HRIS, ATS, LMS, Power BI and others can read and write through the REST API with an API key (Administration → API keys). Interactive documentation is available at <a className="text-series-1 underline" href="/docs" target="_blank" rel="noreferrer">/docs</a>. Webhooks (Teams-compatible) can announce publications and approvals.</Empty>
      </Section>
    </div>
  );
}
