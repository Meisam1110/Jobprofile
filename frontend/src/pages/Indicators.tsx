/** Key indicators limited to the viewer's scope, each opening the list behind it. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { get } from "../api";
import { useI18n } from "../i18n";
import { Empty, ErrorBox, Loading, Section, useAsync } from "../ui";

interface Metric { value: number | Record<string, number> | null; numerator?: number; denominator?: number; drill: string | null; sample?: number; note?: string; responsibilities_linked_percent?: number | null }
interface Data { scope_profiles: number; scope_positions: number; metrics: Record<string, Metric> }
const TITLES: Record<string, [string, string]> = {
  position_coverage: ["Position coverage", "پوشش پست‌ها با نسخهٔ جاری"], profiles_without_owner: ["Jobs without an owner", "شرح شغل بدون مالک"], overdue_reviews: ["Overdue review tasks", "وظایف بازبینی عقب‌افتاده"],
  overdue_review_dates: ["Past review date", "گذشتن از سررسید بازبینی"], avg_approval_hours: ["Average approval time (hours)", "میانگین زمان تأیید (ساعت)"], delayed_steps: ["Delayed approval steps", "مراحل تأیید با تأخیر"],
  translation: ["Translation status", "وضعیت ترجمه"], competency_coverage: ["Library competency coverage (%)", "پوشش شایستگی کتابخانه (٪)"],
};

export default function Indicators() {
  const { lang, num } = useI18n();
  const data = useAsync(() => get<Data>("/api/indicators"));
  const [open, setOpen] = useState<string | null>(null);
  const list = useAsync(() => (open ? get<{ items: Record<string, string>[]; total: number }>("/api/indicators/items", { metric: open }) : Promise.resolve(null)), [open]);
  if (data.loading) return <Loading />;
  if (data.error) return <ErrorBox message={data.error} />;
  const d = data.data!;
  const show = (m: Metric) => (m.value === null ? "—" : typeof m.value === "object" ? Object.entries(m.value).map(([k, v]) => `${k} ${num(v)}`).join(" · ") : num(m.value));
  return (
    <div className="space-y-4">
      <div><h1 className="text-xl font-bold">{lang === "fa" ? "شاخص‌های کلیدی" : "Key indicators"}</h1><p className="text-sm text-ink-muted">{lang === "fa" ? `فقط در دامنهٔ شما: ${num(d.scope_profiles)} شرح شغل، ${num(d.scope_positions)} پست فعال` : `Within your scope: ${d.scope_profiles} jobs, ${d.scope_positions} active positions`}</p></div>
      <div className="grid gap-3 md:grid-cols-4">{Object.entries(d.metrics).map(([k, m]) => (
        <button key={k} type="button" disabled={!m.drill} onClick={() => setOpen(m.drill)} className={`card p-4 text-start ${m.drill ? "hover:border-brand-ink" : ""}`}>
          <div className="text-xs uppercase tracking-wide text-ink-muted">{TITLES[k]?.[lang === "fa" ? 1 : 0] ?? k}</div><div className="mt-1 text-xl font-bold">{show(m)}</div>
          {m.denominator !== undefined && <div className="text-xs text-ink-muted">{num(m.numerator ?? 0)} / {num(m.denominator)}</div>}{m.sample !== undefined && <div className="text-xs text-ink-muted">n = {num(m.sample)}</div>}
        </button>))}</div>
      {open && (
        <Section title={open.replace(/_/g, " ")} actions={<button className="btn-ghost" onClick={() => setOpen(null)}>✕</button>}>
          {(list.data?.items ?? []).length === 0 ? <Empty title={lang === "fa" ? "موردی نیست" : "Nothing to show"} /> : <ul className="divide-y divide-black/5 text-sm">{list.data!.items.map((i, k) => <li key={k} className="py-1.5">{i.profile_id ? <Link className="font-medium text-series-1 hover:underline" to={`/profiles/${i.profile_id}`}>{i.job_title || i.title}</Link> : <b>{i.title}</b>} <span className="text-xs text-ink-muted">{i.position_code ?? i.job_code} {i.detail}</span></li>)}</ul>}
        </Section>
      )}
    </div>
  );
}
