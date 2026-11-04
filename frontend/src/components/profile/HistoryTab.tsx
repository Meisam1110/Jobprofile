/** Version history (diff + restore) and translations. */
import { useState } from "react";
import { atLeast, del, fmtDateTime, get, post, put } from "../../api";
import { ProfileDetail, Version } from "../../types";
import { Empty, Field, Section, useAction, useAsync, useAuth } from "../../ui";

interface Diff { fields: { field: string; a: unknown; b: unknown }[]; lists: Record<string, { added: string[]; removed: string[]; changed: { item: string }[] }> }

const show = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

export function HistoryTab({ p, onChanged }: { p: ProfileDetail; onChanged: () => void }) {
  const { user } = useAuth();
  const canEdit = atLeast(user.role, "hr");
  const versions = useAsync(() => get<Version[]>(`/api/profiles/${p.id}/versions`), [p.id, p.version]);
  const [pair, setPair] = useState<number[]>([]);
  const [diff, setDiff] = useState<Diff | null>(null);
  const { busy, run } = useAction();
  const list = versions.data ?? [];
  const toggle = (n: number) => { setDiff(null); setPair((x) => (x.includes(n) ? x.filter((i) => i !== n) : [...x, n].slice(-2))); };
  async function compare() {
    const [a, b] = [...pair].sort((x, y) => x - y);
    const r = await run(() => get<Diff>(`/api/profiles/${p.id}/versions/${a}/diff/${b}`));
    if (r) setDiff(r);
  }
  async function restore(n: number) {
    if (!window.confirm(`Restore version ${n}? The profile returns to Draft and a new version is recorded.`)) return;
    const r = await run(() => post(`/api/profiles/${p.id}/versions/${n}/restore`), `Version ${n} restored`);
    if (r) onChanged();
  }
  const listChanges = diff ? Object.entries(diff.lists).filter(([, v]) => v.added.length || v.removed.length || v.changed.length) : [];
  return (
    <Section title="Version history" actions={<button className="btn-ghost" disabled={pair.length !== 2 || busy} onClick={compare}>Compare selected versions</button>}>
      <p className="mb-2 text-xs text-ink-muted">Every save is recorded and cannot be altered. Tick two versions to see what changed.</p>
      <ul className="space-y-1.5">
        {list.map((v) => (
          <li key={v.id} className="flex items-center gap-3 rounded-lg bg-plane px-3 py-2 text-sm">
            <input type="checkbox" checked={pair.includes(v.version_no)} onChange={() => toggle(v.version_no)} aria-label={`Select version ${v.version_no}`} />
            <span className="w-10 font-semibold">v{v.version_no}</span>
            <span className="flex-1">{v.change_note || "No note"}</span>
            <span className="text-xs text-ink-muted">{v.changed_by} · {fmtDateTime(v.created_at)}</span>
            {canEdit && v.version_no !== p.version && <button className="text-xs text-series-1 hover:underline" disabled={busy} onClick={() => restore(v.version_no)}>Restore</button>}
          </li>
        ))}
      </ul>
      {diff && (
        <div className="mt-4 rounded-xl border border-black/10 p-3">
          <h3 className="mb-2 text-sm font-bold">Changes between v{Math.min(...pair)} and v{Math.max(...pair)}</h3>
          {diff.fields.length === 0 && listChanges.length === 0 && <p className="text-sm text-ink-muted">No differences.</p>}
          {diff.fields.map((f) => (
            <div key={f.field} className="mb-2 text-sm"><div className="text-xs font-semibold uppercase text-ink-muted">{f.field.replaceAll("_", " ")}</div>
              <div className="grid gap-2 md:grid-cols-2"><div className="whitespace-pre-wrap rounded bg-red-50 p-2 text-xs">{show(f.a)}</div><div className="whitespace-pre-wrap rounded bg-green-50 p-2 text-xs">{show(f.b)}</div></div></div>
          ))}
          {listChanges.map(([name, v]) => (
            <div key={name} className="mb-2 text-sm"><div className="text-xs font-semibold uppercase text-ink-muted">{name}</div>
              {v.added.map((x) => <div key={x} className="text-xs text-green-800">+ {x}</div>)}{v.removed.map((x) => <div key={x} className="text-xs text-red-800">− {x}</div>)}{v.changed.map((x) => <div key={x.item} className="text-xs text-amber-800">~ {x.item} (modified)</div>)}</div>
          ))}
        </div>
      )}
    </Section>
  );
}

// -------------------------------------------------------------- languages
const FIELDS: [string, string][] = [["job_title", "Job title"], ["mission", "Mission"], ["context", "Context"], ["responsibilities_text", "Roles & responsibilities"], ["collaboration_text", "Collaboration"], ["authorities_text", "Authorities"], ["education_text", "Education"], ["experience_text", "Experience"], ["trainings_text", "Trainings"], ["behavioral_text", "Behavioral competencies"], ["working_conditions", "Working conditions"], ["performance_standards", "Performance standards"]];
export const RTL = new Set(["fa", "ar", "he", "ur"]);
const COMMON = [["fa", "Persian (فارسی)"], ["ar", "Arabic (العربية)"], ["en", "English"], ["fr", "French"], ["de", "German"], ["tr", "Turkish"], ["es", "Spanish"], ["ru", "Russian"]];

interface Translation { language: string; fields: Record<string, string> }

export function LanguagesTab({ p, onChanged }: { p: ProfileDetail; onChanged: () => void }) {
  const { user } = useAuth();
  const canEdit = atLeast(user.role, "hr");
  const trs = useAsync(() => get<Translation[]>(`/api/profiles/${p.id}/translations`), [p.id]);
  const [lang, setLang] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [newLang, setNewLang] = useState("");
  const { busy, run } = useAction();
  const open = (l: string, f: Record<string, string> = {}) => { setLang(l); setFields(f); };
  async function save() {
    const r = await run(() => put(`/api/profiles/${p.id}/translations/${lang}`, { fields }), "Translation saved");
    if (r) { trs.reload(); onChanged(); }
  }
  async function auto() {
    const r = await run(() => post<{ fields: Record<string, string> }>(`/api/profiles/${p.id}/translations/${lang}/auto`));
    if (r) setFields((f) => ({ ...f, ...r.fields }));
  }
  async function remove(l: string) { if (window.confirm(`Delete the ${l} translation?`)) { await run(() => del(`/api/profiles/${p.id}/translations/${l}`), "Deleted"); setLang(null); trs.reload(); onChanged(); } }
  const dir = lang && RTL.has(lang) ? "rtl" : "ltr";
  return (
    <Section title={`Languages — original: ${p.language}`}>
      <div className="mb-3 flex flex-wrap gap-2">
        {(trs.data ?? []).map((t) => <button key={t.language} className={`btn-ghost ${lang === t.language ? "border-brand-ink" : ""}`} onClick={() => open(t.language, t.fields)}>{t.language.toUpperCase()}</button>)}
        {canEdit && (
          <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); const l = newLang.trim().toLowerCase(); if (l && l !== p.language) { open(l, trs.data?.find((t) => t.language === l)?.fields ?? {}); setNewLang(""); } }}>
            <input className="input w-44" list="lang-list" placeholder="Add language code…" value={newLang} onChange={(e) => setNewLang(e.target.value.split(" ")[0])} aria-label="Language code" />
            <datalist id="lang-list">{COMMON.map(([c, n]) => <option key={c} value={c}>{n}</option>)}</datalist>
            <button className="btn-ghost" type="submit">Add</button>
          </form>
        )}
      </div>
      {(trs.data ?? []).length === 0 && !lang && <Empty title="No translations yet">Add a language to keep the profile available in more than one language. Exports and the profile view can then be switched to it.</Empty>}
      {lang && (
        <div>
          <div className="mb-2 flex items-center justify-between"><h3 className="text-sm font-bold">Translation: {lang.toUpperCase()}</h3>
            {canEdit && <div className="flex gap-2"><button className="btn-ghost" disabled={busy} onClick={auto}>✨ AI translate</button><button className="btn-primary" disabled={busy} onClick={save}>Save</button>{trs.data?.some((t) => t.language === lang) && <button className="btn-danger" onClick={() => remove(lang)}>Delete</button>}</div>}</div>
          {FIELDS.map(([key, label]) => {
            const original = key === "job_title" ? p.job_title : (p as unknown as Record<string, string>)[key];
            if (!original && !fields[key]) return null;
            return (
              <div key={key} className="mb-3 grid gap-2 md:grid-cols-2">
                <div><span className="label">{label} (original)</span><div className="whitespace-pre-wrap rounded-lg bg-plane p-2 text-sm" dir={RTL.has(p.language) ? "rtl" : "ltr"}>{original || "—"}</div></div>
                <div><span className="label">{label} ({lang})</span><textarea className="input" dir={dir} rows={key === "job_title" ? 1 : 3} value={fields[key] ?? ""} disabled={!canEdit} onChange={(e) => setFields((f) => ({ ...f, [key]: e.target.value }))} /></div>
              </div>
            );
          })}
        </div>
      )}
    </Section>
  );
}
