/** Competency library: browse, define levels, maintenance workflow (propose -> review -> approve -> retire). */
import { useState } from "react";
import { atLeast, get, post, put } from "../api";
import { useI18n } from "../i18n";
import { Empty, ErrorBox, Field, Modal, Section, useAction, useAsync, useAuth, useDebounced } from "../ui";

interface Row { id: number; code: string; name: string; name_fa: string; name_en: string; comp_type: string; status: string; version: number; level_count: number; used_in: number }
interface Level { level: string; definition_fa: string; definition_en: string; indicators: { fa: string; en: string }[] }
interface Detail extends Row { definition_fa: string; definition_en: string; levels: Level[] }
const LEVELS = ["Basic", "Intermediate", "Advanced", "Expert"];
const BADGE: Record<string, string> = { active: "bg-green-100 text-green-900", proposed: "bg-gray-200 text-gray-800", in_review: "bg-blue-100 text-blue-900", retired: "bg-red-100 text-red-900" };

export default function Library() {
  const { user } = useAuth();
  const { lang } = useI18n();
  const canAuthor = atLeast(user.role, "hr");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("active");
  const dq = useDebounced(q, 250);
  const list = useAsync(() => get<Row[]>("/api/library/competencies", { q: dq, status: canAuthor ? status : "active" }), [dq, status]);
  const [open, setOpen] = useState<number | "new" | null>(null);
  const { busy, run } = useAction();
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div><h1 className="text-xl font-bold">{lang === "fa" ? "کتابخانهٔ شایستگی" : "Competency library"}</h1><p className="text-sm text-ink-muted">{lang === "fa" ? "تعریف، سطح‌ها و شاخص‌های رفتاری هر شایستگی" : "Definitions, levels and behavioural indicators"}</p></div>
        <div className="flex gap-2">
          {atLeast(user.role, "admin") && <button className="btn-ghost" disabled={busy} onClick={async () => { const r = await run(() => post<{ created: number }>("/api/library/seed-starter"), "Starter set loaded"); if (r) list.reload(); }}>Load starter set</button>}
          {canAuthor && <button className="btn-brand" onClick={() => setOpen("new")}>+ {lang === "fa" ? "پیشنهاد شایستگی" : "Propose competency"}</button>}
        </div>
      </div>
      <div className="card flex flex-wrap gap-2 p-3">
        <input className="input max-w-sm" placeholder={lang === "fa" ? "جست‌وجو…" : "Search…"} value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" />
        {canAuthor && <select className="input w-40" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"><option value="active">active</option><option value="proposed">proposed</option><option value="in_review">in review</option><option value="retired">retired</option><option value="all">all</option></select>}
      </div>
      <ErrorBox message={list.error} />
      {(list.data ?? []).length === 0 ? <Empty title={lang === "fa" ? "کتابخانه خالی است" : "The library is empty"}>{lang === "fa" ? "شایستگی پیشنهاد دهید یا مجموعهٔ اولیه را بارگذاری کنید." : "Propose a competency or load the starter set."}</Empty> : (
        <div className="card overflow-x-auto"><table className="w-full text-sm"><thead><tr><th className="th">Code</th><th className="th">{lang === "fa" ? "نام" : "Name"}</th><th className="th">Type</th><th className="th">Levels</th><th className="th">Used</th><th className="th">Status</th></tr></thead>
          <tbody>{list.data!.map((c) => <tr key={c.id} className="cursor-pointer border-t border-black/5 hover:bg-plane" onClick={() => setOpen(c.id)}><td className="td font-mono text-xs">{c.code}</td><td className="td font-medium">{c.name}{c.name_en && c.name_en !== c.name && <div className="text-xs font-normal text-ink-muted">{c.name_en}</div>}</td><td className="td">{c.comp_type}</td><td className="td">{c.level_count}</td><td className="td">{c.used_in}</td><td className="td"><span className={`rounded-full px-2 py-0.5 text-xs ${BADGE[c.status] ?? ""}`}>{c.status.replace("_", " ")}</span></td></tr>)}</tbody></table></div>
      )}
      {open !== null && <Editor id={open} canAuthor={canAuthor} onClose={() => setOpen(null)} onDone={() => { setOpen(null); list.reload(); }} />}
    </div>
  );
}

function Editor({ id, canAuthor, onClose, onDone }: { id: number | "new"; canAuthor: boolean; onClose: () => void; onDone: () => void }) {
  const { user } = useAuth();
  const { lang } = useI18n();
  const cur = useAsync(() => (id === "new" ? Promise.resolve(null) : get<Detail>(`/api/library/competencies/${id}`)), [id]);
  const impact = useAsync(() => (id !== "new" && canAuthor ? get<{ count: number; profiles: { id: number; job_title: string }[] }>(`/api/library/competencies/${id}/impact`) : Promise.resolve(null)), [id]);
  const d = cur.data;
  const [f, setF] = useState<{ name_fa: string; name_en: string; comp_type: string; category: string; definition_fa: string; definition_en: string; levels: Level[] } | null>(null);
  const form = f ?? { name_fa: d?.name_fa ?? "", name_en: d?.name_en ?? "", comp_type: d?.comp_type ?? "Technical", category: "", definition_fa: d?.definition_fa ?? "", definition_en: d?.definition_en ?? "", levels: d?.levels?.length ? d.levels : [] };
  const { busy, run } = useAction();
  const [comment, setComment] = useState("");
  const editable = canAuthor && (id === "new" || d?.status === "proposed" || d?.status === "in_review" || (d?.status === "active" && atLeast(user.role, "oa")));
  const set = (patch: Partial<typeof form>) => setF({ ...form, ...patch });
  const setLevel = (lv: string, patch: Partial<Level>) => set({ levels: form.levels.some((l) => l.level === lv) ? form.levels.map((l) => (l.level === lv ? { ...l, ...patch } : l)) : [...form.levels, { level: lv, definition_fa: "", definition_en: "", indicators: [], ...patch }] });
  const save = async () => {
    const body = { ...form, name: form.name_fa || form.name_en };
    const r = await run(() => (id === "new" ? post("/api/library/competencies", body) : put(`/api/library/competencies/${id}`, body)), "Saved");
    if (r) onDone();
  };
  const act = async (a: string, extra: Record<string, unknown> = {}) => { const r = await run(() => post(`/api/library/competencies/${id}/${a}`, { comment, ...extra }), "Done"); if (r) onDone(); };
  if (cur.loading) return null;
  return (
    <Modal title={id === "new" ? (lang === "fa" ? "شایستگی جدید" : "New competency") : `${d?.code} · ${d?.name}`} onClose={onClose} wide>
      <div className="grid gap-x-3 md:grid-cols-2">
        <Field label="نام فارسی"><input className="input" dir="rtl" disabled={!editable} value={form.name_fa} onChange={(e) => set({ name_fa: e.target.value })} /></Field>
        <Field label="English name"><input className="input" disabled={!editable} value={form.name_en} onChange={(e) => set({ name_en: e.target.value })} /></Field>
        <Field label="تعریف فارسی"><textarea className="input" dir="rtl" rows={2} disabled={!editable} value={form.definition_fa} onChange={(e) => set({ definition_fa: e.target.value })} /></Field>
        <Field label="English definition"><textarea className="input" rows={2} disabled={!editable} value={form.definition_en} onChange={(e) => set({ definition_en: e.target.value })} /></Field>
        <Field label="Type"><select className="input" disabled={!editable} value={form.comp_type} onChange={(e) => set({ comp_type: e.target.value })}>{["Technical", "Behavioral", "Leadership", "Digital", "AI", "Future"].map((t) => <option key={t}>{t}</option>)}</select></Field>
      </div>
      <Section title={lang === "fa" ? "سطح‌ها" : "Levels"}>
        <div className="space-y-3">{LEVELS.map((lv) => {
          const l = form.levels.find((x) => x.level === lv);
          return (
            <div key={lv} className="rounded-xl border border-black/10 p-2"><div className="mb-1 text-sm font-semibold">{lv}</div>
              <div className="grid gap-2 md:grid-cols-2"><textarea className="input" dir="rtl" rows={2} placeholder="تعریف سطح" disabled={!editable} value={l?.definition_fa ?? ""} onChange={(e) => setLevel(lv, { definition_fa: e.target.value })} aria-label={`${lv} fa`} /><textarea className="input" rows={2} placeholder="Level definition" disabled={!editable} value={l?.definition_en ?? ""} onChange={(e) => setLevel(lv, { definition_en: e.target.value })} aria-label={`${lv} en`} />
                <input className="input" dir="rtl" placeholder="شاخص رفتاری" disabled={!editable} value={l?.indicators[0]?.fa ?? ""} onChange={(e) => setLevel(lv, { indicators: [{ fa: e.target.value, en: l?.indicators[0]?.en ?? "" }] })} /><input className="input" placeholder="Behavioural indicator" disabled={!editable} value={l?.indicators[0]?.en ?? ""} onChange={(e) => setLevel(lv, { indicators: [{ fa: l?.indicators[0]?.fa ?? "", en: e.target.value }] })} /></div>
            </div>);
        })}</div>
      </Section>
      {impact.data && impact.data.count > 0 && <p className="mb-2 text-xs text-ink-secondary">{lang === "fa" ? `در ${impact.data.count} شرح شغل استفاده شده است. بازنشستگی یا جایگزینی آن‌ها را تغییر نمی‌دهد.` : `Used in ${impact.data.count} profile(s). Retiring or replacing does not change them.`}</p>}
      <div className="flex flex-wrap items-center gap-2">
        {editable && <button className="btn-primary" disabled={busy || !(form.name_fa || form.name_en)} onClick={save}>{lang === "fa" ? "ذخیره" : "Save"}</button>}
        {d && canAuthor && d.status === "proposed" && <button className="btn-brand" disabled={busy} onClick={() => act("submit")}>{lang === "fa" ? "ارسال برای بررسی" : "Submit for review"}</button>}
        {d && atLeast(user.role, "oa") && d.status === "in_review" && <><input className="input w-64" placeholder="Comment (required to return)" value={comment} onChange={(e) => setComment(e.target.value)} /><button className="btn-primary" disabled={busy} onClick={() => act("approve")}>Approve</button><button className="btn-danger" disabled={busy || !comment} onClick={() => act("reject")}>Return</button></>}
        {d && atLeast(user.role, "oa") && d.status === "active" && <button className="btn-ghost" disabled={busy} onClick={() => window.confirm("Retire this competency? Existing profiles keep it.") && act("retire")}>Retire</button>}
      </div>
    </Modal>
  );
}
