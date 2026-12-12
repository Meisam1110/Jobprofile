/** Bulk import of FA.csv / EN.csv / Job ID.csv: analyse, map columns, preview, apply, history. */
import { useState } from "react";
import { api, download, fmtDateTime, get, post } from "../api";
import { useI18n } from "../i18n";
import { Empty, ErrorBox, Section, useAction, useAsync } from "../ui";

type Kind = "fa" | "en" | "jobid";
interface Info { filename: string; rows: number; headers: string[]; sample: string[][]; suggested_mapping: Record<string, string>; targets: string[]; required: string[] }
interface Preview { batch_id: number; trace_id: string; plan: Record<string, number>; issues: { file: string; row: number; column: string; fa: string; en: string }[]; issue_count: number; already_imported: boolean }
const NAMES: Record<Kind, [string, string]> = { fa: ["FA.csv — شرح شغل فارسی", "FA.csv — Persian job descriptions"], en: ["EN.csv — شرح شغل انگلیسی", "EN.csv — English job descriptions"], jobid: ["Job ID.csv — ارتباط کاربران با شناسه شغل", "Job ID.csv — employee to job mapping"] };

export default function BulkImport() {
  const { lang } = useI18n();
  const [files, setFiles] = useState<Partial<Record<Kind, File>>>({});
  const [info, setInfo] = useState<Partial<Record<Kind, Info>>>({});
  const [mapping, setMapping] = useState<Record<string, Record<string, string>>>({});
  const [prev, setPrev] = useState<Preview | null>(null);
  const [done, setDone] = useState<Record<string, unknown> | null>(null);
  const { busy, run } = useAction();
  const history = useAsync(() => get<{ id: number; trace_id: string; status: string; uploaded_by: string; created_at: string; files: Record<string, string>; rows_ok: number; rows_failed: number }[]>("/api/bulk/batches"), [done]);
  const form = () => { const f = new FormData(); (Object.keys(files) as Kind[]).forEach((k) => files[k] && f.append(k, files[k]!)); return f; };
  const analyse = async () => {
    const r = await run(() => api<Partial<Record<Kind, Info>>>("/api/bulk/analyze", { method: "POST", body: form() }));
    if (r) { setInfo(r); setMapping(Object.fromEntries(Object.entries(r).map(([k, v]) => [k, (v as Info).suggested_mapping]))); setPrev(null); setDone(null); }
  };
  const preview = async () => {
    const f = form(); f.append("mapping", JSON.stringify(mapping));
    const r = await run(() => api<Preview>("/api/bulk/preview", { method: "POST", body: f }));
    if (r) setPrev(r);
  };
  const apply = async () => { const r = await run(() => post<{ result: Record<string, unknown> }>(`/api/bulk/${prev!.batch_id}/apply`), "Imported as drafts"); if (r) { setDone(r.result); setPrev(null); } };
  const missing = (Object.keys(info) as Kind[]).some((k) => info[k]!.required.some((c) => !mapping[k]?.[c]));
  return (
    <div className="space-y-4">
      <div><h1 className="text-xl font-bold">{lang === "fa" ? "ورود / خروج اطلاعات — ورود انبوه" : "Bulk import"}</h1><p className="text-sm text-ink-muted">{lang === "fa" ? "ابتدا فایل‌ها بررسی و پیش‌نمایش می‌شوند؛ تا تأیید شما چیزی ذخیره نمی‌شود و نتیجه همیشه پیش‌نویس است." : "Files are analysed and previewed first; nothing is saved until you confirm, and the result is always drafts."}</p></div>
      <Section title={lang === "fa" ? "۱. فایل‌ها" : "1. Files"}>
        <div className="grid gap-3 md:grid-cols-3">{(["fa", "en", "jobid"] as Kind[]).map((k) => (
          <div key={k} className="rounded-xl border border-black/10 p-3"><div className="mb-2 text-sm font-semibold">{NAMES[k][lang === "fa" ? 0 : 1]}</div>
            <input type="file" accept=".csv,.xlsx" aria-label={NAMES[k][1]} onChange={(e) => setFiles({ ...files, [k]: e.target.files?.[0] })} />
            <a className="mt-2 block text-xs text-series-1 hover:underline" href="#" onClick={(e) => { e.preventDefault(); download(`/api/bulk/template/${k}`, undefined, `${k}-template.csv`); }}>{lang === "fa" ? "دانلود قالب" : "Download template"}</a></div>))}</div>
        <button className="btn-primary mt-3" disabled={busy || Object.keys(files).length === 0} onClick={analyse}>{lang === "fa" ? "بررسی ستون‌ها" : "Analyse columns"}</button>
      </Section>
      {Object.keys(info).length > 0 && (
        <Section title={lang === "fa" ? "۲. نگاشت ستون‌ها" : "2. Column mapping"} actions={<button className="btn-brand" disabled={busy || missing} onClick={preview}>{lang === "fa" ? "پیش‌نمایش" : "Preview"}</button>}>
          {(Object.keys(info) as Kind[]).map((k) => (
            <div key={k} className="mb-4"><div className="mb-1 text-sm font-semibold">{info[k]!.filename} <span className="text-xs font-normal text-ink-muted">({info[k]!.rows} rows)</span></div>
              <div className="grid gap-2 md:grid-cols-4">{info[k]!.targets.map((t) => (
                <label key={t} className="text-xs"><span className="mb-0.5 block font-semibold">{t}{info[k]!.required.includes(t) && " *"}</span>
                  <select className="input" value={mapping[k]?.[t] ?? ""} onChange={(e) => setMapping({ ...mapping, [k]: { ...mapping[k], [t]: e.target.value } })} aria-label={`${k} ${t}`}><option value="">—</option>{info[k]!.headers.map((h) => <option key={h} value={h}>{h}</option>)}</select></label>))}</div></div>))}
        </Section>
      )}
      {prev && (
        <Section title={lang === "fa" ? "۳. پیش‌نمایش" : "3. Preview"} actions={<div className="flex gap-2">{prev.issue_count > 0 && <button className="btn-ghost" onClick={() => download(`/api/bulk/${prev.batch_id}/errors.csv`, undefined, "errors.csv")}>{lang === "fa" ? "دانلود خطاها" : "Download errors"}</button>}<button className="btn-primary" disabled={busy || prev.already_imported} onClick={apply}>{lang === "fa" ? "اعمال (ساخت پیش‌نویس)" : "Apply (create drafts)"}</button></div>}>
          {prev.already_imported && <p className="mb-2 rounded-lg bg-amber-50 p-2 text-sm text-amber-900">{lang === "fa" ? "همین فایل‌ها قبلاً وارد شده‌اند." : "These exact files were already imported."}</p>}
          <div className="mb-3 flex flex-wrap gap-2 text-sm">{Object.entries(prev.plan).map(([k, v]) => <span key={k} className="rounded-full bg-plane px-2.5 py-1">{k}: <b>{v}</b></span>)}<span className="text-xs text-ink-muted">trace {prev.trace_id}</span></div>
          {prev.issues.length > 0 && <table className="w-full text-xs"><thead><tr><th className="th ps-0 text-start">File</th><th className="th text-start">Row</th><th className="th text-start">Column</th><th className="th text-start">{lang === "fa" ? "خطا" : "Problem"}</th></tr></thead><tbody>{prev.issues.slice(0, 50).map((i, k) => <tr key={k} className="border-t border-black/5"><td className="td ps-0">{i.file}</td><td className="td">{i.row}</td><td className="td">{i.column}</td><td className="td">{lang === "fa" ? i.fa : i.en}</td></tr>)}</tbody></table>}
        </Section>
      )}
      {done && <div role="status" className="rounded-xl border border-green-300 bg-green-50 p-3 text-sm text-green-900">{Object.entries(done).filter(([k]) => k !== "failed").map(([k, v]) => `${k}: ${v}`).join(" · ")}</div>}
      <Section title={lang === "fa" ? "تاریخچهٔ ورود" : "Import history"}>
        <ErrorBox message={history.error} />
        {(history.data ?? []).length === 0 ? <Empty title="No imports yet" /> : <table className="w-full text-sm"><thead><tr><th className="th ps-0 text-start">When</th><th className="th text-start">By</th><th className="th text-start">Files</th><th className="th text-start">OK</th><th className="th text-start">Failed</th><th className="th text-start">Status</th></tr></thead>
          <tbody>{history.data!.map((b) => <tr key={b.id} className="border-t border-black/5"><td className="td ps-0">{fmtDateTime(b.created_at)}</td><td className="td">{b.uploaded_by}</td><td className="td text-xs">{Object.values(b.files).join(", ")}</td><td className="td">{b.rows_ok}</td><td className="td">{b.rows_failed}</td><td className="td">{b.status} <span className="text-xs text-ink-muted">{b.trace_id}</span></td></tr>)}</tbody></table>}
      </Section>
    </div>
  );
}
