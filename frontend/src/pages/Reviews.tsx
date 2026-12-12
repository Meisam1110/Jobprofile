/** Periodic reviews: my tasks, policies, campaigns and acknowledgements overview. */
import { useState } from "react";
import { atLeast, fmtDate, get, post, put } from "../api";
import { useI18n } from "../i18n";
import { Empty, ErrorBox, Field, Modal, Section, useAction, useAsync, useAuth } from "../ui";
import { Link } from "react-router-dom";

interface Task { id: number; profile_id: number; job_title: string; owner: string; due_date: string; status: string; overdue: boolean; decision_note: string }
interface Campaign { id: number; name: string; due_date: string; status: string; total: number; overdue: number; percent_done: number; by_status: Record<string, number> }

export default function Reviews() {
  const { user } = useAuth();
  const { lang } = useI18n();
  const hr = atLeast(user.role, "hr");
  const tasks = useAsync(() => get<Task[]>("/api/review-tasks"), []);
  const camps = useAsync(() => (atLeast(user.role, "hrbp") ? get<Campaign[]>("/api/review-campaigns") : Promise.resolve([])), []);
  const settings = useAsync(() => (hr ? get<{ default_interval_months: number; policies: { id: number; scope: string; scope_id: number; interval_months: number; reapproval_on_keep: boolean }[]; settings: { ack_enabled: boolean } }>("/api/review-settings") : Promise.resolve(null)), []);
  const [decide, setDecide] = useState<{ task: Task; kind: "keep" | "change" } | null>(null);
  const [text, setText] = useState("");
  const [camp, setCamp] = useState({ name: "", due_date: "" });
  const [months, setMonths] = useState(24);
  const { busy, run } = useAction();
  const mine = (tasks.data ?? []).filter((t) => t.status === "open" || t.status === "awaiting_confirmation");
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold">{lang === "fa" ? "بازبینی دوره‌ای" : "Periodic reviews"}</h1>
      <ErrorBox message={tasks.error} />
      <Section title={lang === "fa" ? "وظایف بازبینی" : "Review tasks"} actions={hr && <button className="btn-ghost" disabled={busy} onClick={async () => { await run(() => post("/api/review-run"), "Done"); tasks.reload(); }}>{lang === "fa" ? "اجرای اکنون" : "Run now"}</button>}>
        {mine.length === 0 ? <Empty title={lang === "fa" ? "وظیفهٔ بازبینی باز ندارید" : "No open review tasks"} /> : (
          <table className="w-full text-sm"><thead><tr><th className="th ps-0 text-start">Job</th><th className="th text-start">Owner</th><th className="th text-start">Due</th><th className="th text-start">Status</th><th /></tr></thead>
            <tbody>{mine.map((t) => <tr key={t.id} className="border-t border-black/5"><td className="td ps-0"><Link className="font-medium text-series-1 hover:underline" to={`/profiles/${t.profile_id}`}>{t.job_title}</Link></td><td className="td">{t.owner || "—"}</td><td className={`td ${t.overdue ? "font-semibold text-status-critical" : ""}`}>{fmtDate(t.due_date)}</td><td className="td">{t.status.replace("_", " ")}</td>
              <td className="td text-end">{t.status === "open" && <><button className="btn-primary me-1" onClick={() => { setDecide({ task: t, kind: "keep" }); setText(""); }}>{lang === "fa" ? "همچنان معتبر است" : "Still valid"}</button><button className="btn-ghost" onClick={() => { setDecide({ task: t, kind: "change" }); setText(""); }}>{lang === "fa" ? "پیشنهاد تغییر" : "Propose change"}</button></>}
                {t.status === "awaiting_confirmation" && atLeast(user.role, "oa") && <button className="btn-brand" onClick={async () => { await run(() => post(`/api/review-tasks/${t.id}/confirm`, {}), "Confirmed"); tasks.reload(); }}>Confirm</button>}</td></tr>)}</tbody></table>
        )}
      </Section>
      {atLeast(user.role, "hrbp") && (
        <Section title={lang === "fa" ? "کمپین‌های بازبینی" : "Review campaigns"}>
          {(camps.data ?? []).length === 0 ? <Empty title="No campaigns" /> : <table className="mb-4 w-full text-sm"><thead><tr><th className="th ps-0 text-start">Campaign</th><th className="th text-start">Due</th><th className="th text-start">Progress</th><th className="th text-start">Overdue</th><th /></tr></thead>
            <tbody>{camps.data!.map((c) => <tr key={c.id} className="border-t border-black/5"><td className="td ps-0 font-medium">{c.name}<div className="text-xs font-normal text-ink-muted">{Object.entries(c.by_status).map(([k, v]) => `${k}: ${v}`).join(" · ")}</div></td><td className="td">{fmtDate(c.due_date)}</td><td className="td"><div className="h-2 w-32 rounded bg-plane"><div className="h-2 rounded bg-series-2" style={{ width: `${c.percent_done}%` }} /></div><span className="text-xs">{c.percent_done}%</span></td><td className="td">{c.overdue}</td>
              <td className="td text-end">{hr && c.status === "open" && <><button className="btn-ghost me-1" onClick={async () => { await run(() => post(`/api/review-campaigns/${c.id}/remind`), "Reminders sent"); camps.reload(); }}>Remind</button><button className="btn-ghost" onClick={async () => { await run(() => post(`/api/review-campaigns/${c.id}/escalate`), "Escalated"); camps.reload(); }}>Escalate</button></>}</td></tr>)}</tbody></table>}
          {hr && <div className="flex flex-wrap items-end gap-2"><Field label="Name" className="mb-0"><input className="input" value={camp.name} onChange={(e) => setCamp({ ...camp, name: e.target.value })} /></Field><Field label="Due date" className="mb-0"><input className="input" type="date" value={camp.due_date} onChange={(e) => setCamp({ ...camp, due_date: e.target.value })} /></Field>
            <button className="btn-brand" disabled={busy || !camp.name || !camp.due_date} onClick={async () => { const r = await run(() => post<{ tasks_created: number }>("/api/review-campaigns", camp), "Campaign created"); if (r) { setCamp({ name: "", due_date: "" }); camps.reload(); tasks.reload(); } }}>Create for all published jobs</button></div>}
        </Section>
      )}
      {hr && settings.data && (
        <Section title={lang === "fa" ? "بازهٔ بازبینی" : "Review interval"}>
          <p className="mb-2 text-sm text-ink-secondary">Default {settings.data.default_interval_months} months. Policies: {settings.data.policies.map((p) => `${p.scope}${p.scope_id ? "#" + p.scope_id : ""}=${p.interval_months}m`).join(", ") || "none"}</p>
          <div className="flex items-end gap-2"><Field label="Organisation interval (months)" className="mb-0"><input className="input w-28" type="number" min={1} max={120} value={months} onChange={(e) => setMonths(Number(e.target.value))} /></Field>
            <button className="btn-primary" disabled={busy} onClick={async () => { await run(() => put("/api/review-policies", { scope: "org", interval_months: months }), "Saved"); settings.reload(); }}>Save</button></div>
        </Section>
      )}
      {decide && (
        <Modal title={decide.kind === "keep" ? (lang === "fa" ? "تأیید اعتبار نسخهٔ فعلی" : "Confirm the current version is still valid") : (lang === "fa" ? "پیشنهاد تغییر" : "Propose a change")} onClose={() => setDecide(null)}>
          <Field label={decide.kind === "keep" ? (lang === "fa" ? "دلیل (الزامی)" : "Reason (required)") : "Note"}><textarea className="input" rows={3} value={text} onChange={(e) => setText(e.target.value)} /></Field>
          <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={() => setDecide(null)}>Cancel</button><button className="btn-primary" disabled={busy || (decide.kind === "keep" && !text.trim())} onClick={async () => { const r = await run(() => post(`/api/review-tasks/${decide.task.id}/${decide.kind === "keep" ? "keep-valid" : "propose-change"}`, decide.kind === "keep" ? { reason: text } : { note: text }), "Saved"); if (r) { setDecide(null); tasks.reload(); } }}>Save</button></div>
        </Modal>
      )}
    </div>
  );
}
