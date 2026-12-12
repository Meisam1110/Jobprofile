/** Pick competencies from the library (with level definitions) or from AI suggestions checked against the library. */
import { useState } from "react";
import { get, post } from "../../api";
import { useI18n } from "../../i18n";
import { CompetencyRow } from "../../types";
import { Empty, Modal, useAction, useAsync, useDebounced } from "../../ui";

interface Lib { id: number; code: string; name: string; name_en: string; comp_type: string; category: string; level_count: number }
interface Detail { levels: { level: string; definition_fa: string; definition_en: string; indicators: { fa: string; en: string }[] }[]; definition_fa: string; definition_en: string }
interface Suggestion { code: string; name: string; comp_type: string; required_level: string; responsibilities: number[]; reason: string; level_definition_fa: string }

export function LibraryPicker({ profileId, have, onAdd, onClose }: { profileId?: number; have: string[]; onAdd: (rows: CompetencyRow[]) => void; onClose: () => void }) {
  const { lang } = useI18n();
  const [q, setQ] = useState("");
  const dq = useDebounced(q, 250);
  const list = useAsync(() => get<Lib[]>("/api/library/competencies", { q: dq, limit: 50 }), [dq]);
  const [sel, setSel] = useState<number | null>(null);
  const detail = useAsync(() => (sel ? get<Detail>(`/api/library/competencies/${sel}`) : Promise.resolve(null)), [sel]);
  const [level, setLevel] = useState("");
  const [sugg, setSugg] = useState<Suggestion[] | null>(null);
  const [gaps, setGaps] = useState<number[]>([]);
  const { busy, run } = useAction();
  const chosen = list.data?.find((x) => x.id === sel);
  const row = (c: { code: string; name: string; comp_type: string }, lv: string, extra: Partial<CompetencyRow> = {}): CompetencyRow => ({ name: c.name, code: c.code, comp_type: c.comp_type, category: "", required_level: lv, desired_level: "", importance: "essential", assessment_method: "", ...extra });
  const suggest = async () => {
    if (!profileId) return;
    const r = await run(() => post<{ suggestions: Suggestion[]; uncovered_responsibilities: number[] }>("/api/ai/suggest-competencies", { profile_id: profileId, language: lang }));
    if (r) { setSugg(r.suggestions); setGaps(r.uncovered_responsibilities); }
  };
  return (
    <Modal title={lang === "fa" ? "افزودن شایستگی از کتابخانه" : "Add from the competency library"} onClose={onClose} wide>
      <div className="mb-3 flex gap-2"><input className="input" placeholder={lang === "fa" ? "جست‌وجوی نام، کد یا تعریف…" : "Search name, code or definition…"} value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search the library" />
        {profileId && <button className="btn-brand whitespace-nowrap" disabled={busy} onClick={suggest}>✨ {lang === "fa" ? "پیشنهاد از وظایف" : "Suggest from responsibilities"}</button>}</div>
      {sugg && (
        <div className="mb-4 rounded-xl border border-black/10 p-3">
          <div className="mb-2 text-sm font-semibold">{lang === "fa" ? "پیشنهادها (همه از کتابخانه و با سطح تعریف‌شده)" : "Suggestions (all from the library, with defined levels)"}</div>
          {sugg.length === 0 ? <Empty title={lang === "fa" ? "موردی پیدا نشد" : "Nothing found"} /> : sugg.map((s) => (
            <div key={s.code} className="flex items-start justify-between gap-2 border-t border-black/5 py-2 text-sm first:border-0">
              <div><b>{s.name}</b> <span className="text-xs text-ink-muted">{s.code} · {s.required_level}</span><div className="text-xs text-ink-secondary">{s.reason}</div></div>
              <button className="btn-ghost whitespace-nowrap" disabled={have.includes(s.code)} onClick={() => onAdd([row(s, s.required_level, { reason: s.reason, responsibilities: s.responsibilities })])}>{have.includes(s.code) ? "✓" : "+"}</button>
            </div>))}
          {gaps.length > 0 && <div className="mt-2 text-xs text-amber-800">{lang === "fa" ? "وظایف بدون شایستگی مرتبط: " : "Responsibilities without a match: "}{gaps.map((g) => g + 1).join(", ")}</div>}
        </div>
      )}
      <div className="grid gap-3 md:grid-cols-2">
        <ul className="max-h-80 overflow-auto rounded-xl border border-black/10">
          {(list.data ?? []).map((c) => <li key={c.id}><button type="button" className={`flex w-full items-center justify-between px-3 py-2 text-start text-sm hover:bg-plane ${sel === c.id ? "bg-brand/20" : ""}`} onClick={() => { setSel(c.id); setLevel(""); }}><span>{c.name}<span className="ms-1 text-xs text-ink-muted">{c.code} · {c.comp_type}</span></span><span className="text-xs text-ink-muted">{c.level_count}</span></button></li>)}
          {list.data?.length === 0 && <li className="p-3 text-sm text-ink-muted">{lang === "fa" ? "موردی نیست. کتابخانه را از صفحهٔ «کتابخانهٔ شایستگی» پر کنید." : "Nothing here. Fill the library on the Competency library page."}</li>}
        </ul>
        <div className="text-sm">
          {chosen && detail.data ? (
            <>
              <div className="font-semibold">{chosen.name} <span className="text-xs text-ink-muted">{chosen.code}</span></div>
              <p className="mb-2 text-xs text-ink-secondary">{lang === "fa" ? detail.data.definition_fa : detail.data.definition_en || detail.data.definition_fa}</p>
              <div className="space-y-1.5">{detail.data.levels.map((l) => <label key={l.level} className={`block cursor-pointer rounded-lg border p-2 ${level === l.level ? "border-brand-ink bg-brand/20" : "border-black/10"}`}><input type="radio" name="lvl" checked={level === l.level} onChange={() => setLevel(l.level)} /> <b>{l.level}</b><div className="text-xs">{lang === "fa" ? l.definition_fa : l.definition_en || l.definition_fa}</div>{l.indicators.slice(0, 2).map((i, k) => <div key={k} className="text-xs text-ink-muted">• {lang === "fa" ? i.fa : i.en || i.fa}</div>)}</label>)}</div>
              <button className="btn-primary mt-2" disabled={!level || have.includes(chosen.code)} onClick={() => { onAdd([row(chosen, level)]); setSel(null); }}>{have.includes(chosen.code) ? "✓" : lang === "fa" ? "افزودن" : "Add"}</button>
            </>
          ) : <p className="text-ink-muted">{lang === "fa" ? "یک شایستگی را انتخاب کنید تا تعریف سطح‌ها را ببینید." : "Select a competency to see what each level means."}</p>}
        </div>
      </div>
    </Modal>
  );
}
