/** Persian (reference) -> English translation, section by section, with status, review and no silent overwrite of manual edits. */
import { useEffect, useState } from "react";
import { atLeast, del, get, post, put } from "../../api";
import { useI18n } from "../../i18n";
import { ProfileDetail } from "../../types";
import { Empty, ErrorBox, Section, useAction, useAsync, useAuth } from "../../ui";

const FIELDS: [string, string, string][] = [
  ["job_title", "Job title", "عنوان شغل"], ["mission", "Mission / purpose", "هدف شغل"], ["context", "Context", "زمینه و جایگاه شغل"], ["business_value", "Business value", "ارزش کسب‌وکاری"],
  ["success_definition", "Definition of success", "تعریف موفقیت"], ["responsibilities_text", "Responsibilities (text)", "وظایف (متن)"], ["collaboration_text", "Collaboration", "تعاملات"],
  ["authorities_text", "Authorities", "اختیارات"], ["education_text", "Education", "تحصیلات"], ["experience_text", "Experience", "تجربه"], ["trainings_text", "Trainings", "دوره‌های آموزشی"],
  ["behavioral_text", "Behavioral expectations", "انتظارات رفتاری"], ["working_conditions", "Working conditions", "شرایط کار"], ["performance_standards", "Performance standards", "استانداردهای عملکرد"],
];
interface Tr { language: string; fields: Record<string, string>; meta: Record<string, { status: string; manual: boolean; by?: string }>; summary: { fields: Record<string, string>; counts: Record<string, number>; complete: boolean } }
interface Proposal { field: string; current: string; proposed: string }
const BADGE: Record<string, string> = { approved: "bg-green-100 text-green-900", draft: "bg-amber-100 text-amber-900", needs_review: "bg-red-100 text-red-900", missing: "bg-gray-200 text-gray-700" };

export function TranslationsTab({ p, onChanged }: { p: ProfileDetail; onChanged: () => void }) {
  const { user } = useAuth();
  const { lang: ui, t } = useI18n();
  const canEdit = atLeast(user.role, "hr");
  const target = p.language === "fa" ? "en" : "fa";
  const trs = useAsync(() => get<Tr[]>(`/api/profiles/${p.id}/translations`), [p.id, p.version]);
  const warn = useAsync(() => get<{ warnings: { field: string; fa: string; expected_en: string }[] }>(`/api/profiles/${p.id}/translations/${target}/glossary-check`), [p.id, p.version, trs.data]);
  const cur = trs.data?.find((x) => x.language === target);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const { busy, run } = useAction();
  useEffect(() => { setDraft(cur?.fields ?? {}); }, [cur]);
  const src = p as unknown as Record<string, string>;
  const rows = FIELDS.filter(([k]) => (src[k] ?? "").trim());
  const label = (en: string, fa: string) => (ui === "fa" ? fa : en);
  const status = (k: string) => cur?.summary.fields[k] ?? "missing";

  const save = async (field: string, st: "draft" | "approved") => {
    const r = await run(() => put(`/api/profiles/${p.id}/translations/${target}`, { fields: { [field]: draft[field] ?? "" }, status: st }), st === "approved" ? "Approved" : "Saved as draft");
    if (r) { trs.reload(); onChanged(); }
  };
  const auto = async () => {
    const r = await run(() => post<{ proposals: Proposal[]; applied: string[]; provider: string }>(`/api/profiles/${p.id}/translations/${target}/auto`));
    if (r) { setProposals(r.proposals); trs.reload(); }
  };
  const accept = async (pr: Proposal) => {
    const r = await run(() => put(`/api/profiles/${p.id}/translations/${target}`, { fields: { [pr.field]: pr.proposed }, status: "draft" }));
    if (r) { setProposals((x) => x.filter((y) => y.field !== pr.field)); trs.reload(); }
  };
  if (trs.error) return <ErrorBox message={trs.error} />;
  return (
    <Section title={`${p.language === "fa" ? "ترجمهٔ انگلیسی از متن فارسی" : "Translation"} (${target.toUpperCase()})`}
      actions={canEdit && <div className="flex gap-2"><button className="btn-ghost" disabled={busy} onClick={auto}>{t("Draft translation")}</button>
        {cur && <button className="btn-ghost" disabled={busy} onClick={async () => { if (window.confirm("Delete this translation?")) { await run(() => del(`/api/profiles/${p.id}/translations/${target}`)); trs.reload(); } }}>✕</button>}</div>}>
      {cur && <div className="mb-3 flex flex-wrap gap-2 text-xs">{Object.entries(cur.summary.counts).map(([k, v]) => <span key={k} className={`rounded-full px-2 py-0.5 ${BADGE[k] ?? ""}`}>{k.replace("_", " ")}: {v}</span>)}{cur.summary.complete && <span className="rounded-full bg-green-100 px-2 py-0.5 text-green-900">✓ complete</span>}</div>}
      {(warn.data?.warnings ?? []).length > 0 && <div className="mb-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-900">{warn.data!.warnings.map((w) => <div key={w.field + w.fa}>⚠ “{w.fa}” → <b>{w.expected_en}</b> ({w.field})</div>)}</div>}
      {proposals.length > 0 && (
        <div className="mb-4 space-y-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm">
          <div className="font-semibold">A machine proposal differs from a translation a person already made. Nothing was overwritten:</div>
          {proposals.map((pr) => <div key={pr.field} className="grid gap-2 md:grid-cols-2"><div><div className="text-xs text-ink-muted">Current ({pr.field})</div><div className="whitespace-pre-wrap">{pr.current}</div></div><div><div className="text-xs text-ink-muted">Proposed</div><div className="whitespace-pre-wrap">{pr.proposed}</div>
            <div className="mt-1 flex gap-2"><button className="btn-primary" onClick={() => accept(pr)}>Use proposal (as draft)</button><button className="btn-ghost" onClick={() => setProposals((x) => x.filter((y) => y.field !== pr.field))}>Keep current</button></div></div></div>)}
        </div>
      )}
      {rows.length === 0 ? <Empty title="Nothing to translate yet" /> : (
        <div className="space-y-4">
          {rows.map(([k, en, fa]) => (
            <div key={k} className="rounded-xl border border-black/10 p-3">
              <div className="mb-2 flex items-center justify-between"><div className="text-sm font-semibold">{label(en, fa)}</div><span className={`rounded-full px-2 py-0.5 text-xs ${BADGE[status(k)] ?? ""}`}>{status(k).replace("_", " ")}</span></div>
              <div className="grid gap-3 md:grid-cols-2">
                <div dir={p.language === "fa" ? "rtl" : "ltr"} className="whitespace-pre-wrap rounded-lg bg-plane p-2 text-sm">{src[k]}</div>
                <div>
                  <textarea className="input" dir={target === "fa" ? "rtl" : "ltr"} rows={Math.min(8, Math.max(2, (src[k] ?? "").split("\n").length + 1))} readOnly={!canEdit} value={draft[k] ?? ""} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} aria-label={`${en} translation`} />
                  {canEdit && <div className="mt-1 flex gap-2"><button className="btn-ghost" disabled={busy} onClick={() => save(k, "draft")}>Save draft</button><button className="btn-primary" disabled={busy || !(draft[k] ?? "").trim()} onClick={() => save(k, "approved")}>Approve</button></div>}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </Section>
  );
}
