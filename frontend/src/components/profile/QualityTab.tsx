/** Rule-based quality review of a profile: overlaps, vague wording, missing links, translation problems. */
import { get } from "../../api";
import { useI18n } from "../../i18n";
import { ProfileDetail } from "../../types";
import { Empty, ErrorBox, Loading, Section, useAsync } from "../../ui";

interface Issue { type: string; severity: string; section: string; message_en: string; message_fa: string; refs: number[] }

export function QualityTab({ p }: { p: ProfileDetail }) {
  const { lang } = useI18n();
  const q = useAsync(() => get<{ issues: Issue[]; counts: Record<string, number>; ok: boolean }>(`/api/profiles/${p.id}/quality-check`), [p.id, p.version]);
  if (q.loading) return <Loading />;
  if (q.error) return <ErrorBox message={q.error} />;
  const d = q.data!;
  return (
    <Section title={lang === "fa" ? "بررسی کیفیت شرح شغل" : "Quality review"}>
      <p className="mb-3 text-xs text-ink-muted">{lang === "fa" ? "این بررسی بر پایهٔ قاعده است و فقط برای بازبینی انسانی نشانه می‌گذارد؛ چیزی تغییر نمی‌کند." : "Rule-based; it only flags items for a person to review. Nothing is changed."}</p>
      {d.issues.length === 0 ? <Empty title={lang === "fa" ? "مشکلی پیدا نشد" : "No issues found"} /> : (
        <ul className="space-y-2">{d.issues.map((i, k) => <li key={k} className={`rounded-lg border p-2 text-sm ${i.severity === "error" ? "border-red-300 bg-red-50" : "border-amber-200 bg-amber-50"}`}><span className="me-2 rounded bg-white/70 px-1.5 py-0.5 text-[10px] font-semibold uppercase">{i.type.replace("_", " ")}</span>{lang === "fa" ? i.message_fa : i.message_en}<span className="ms-2 text-xs text-ink-muted">[{i.section}]</span></li>)}</ul>
      )}
    </Section>
  );
}
