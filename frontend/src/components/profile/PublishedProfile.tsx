/** Read-only view of the CURRENT PUBLISHED version (what people without draft access are allowed to see). */
import { fmtDateTime } from "../../api";
import { useI18n } from "../../i18n";
import { Section } from "../../ui";

export interface PublishedView {
  id: number; version_no: number; effective_date: string | null; published_by: string; status: string;
  content: Record<string, unknown>; translations?: Record<string, Record<string, string>>; pending_versions: { version_no: number; effective_date: string | null }[];
}
type Row = Record<string, unknown>;
const text = (v: unknown) => (typeof v === "string" ? v : v == null ? "" : String(v));
const rows = (v: unknown): Row[] => (Array.isArray(v) ? (v as Row[]) : []);

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return <Section title={title}>{children}</Section>;
}
const Prose = ({ value }: { value: unknown }) => (text(value).trim() ? <p className="whitespace-pre-wrap text-sm leading-7">{text(value)}</p> : null);

export function PublishedProfile({ view }: { view: PublishedView }) {
  const { t, num, lang } = useI18n();
  // show the approved translation when the interface language differs from the language the profile was written in
  const own = (view.content.language as string) || "fa";
  const overlay = lang !== own ? view.translations?.[lang] ?? {} : {};
  const c = { ...view.content, ...Object.fromEntries(Object.entries(overlay).filter(([, v]) => v)) } as Record<string, unknown>;
  const pending = view.pending_versions.find((v) => v.effective_date);
  const resp = rows(c.responsibilities);
  const comps = rows(c.competencies);
  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div className="card p-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h1 className="text-xl font-bold">{text(c.job_title)}</h1>
            <div className="mt-1 text-sm text-ink-muted">{[text(c.job_code), text(c.division), text(c.department)].filter(Boolean).join(" · ")}</div>
          </div>
          <span className="rounded-full bg-green-100 px-3 py-1 text-xs font-medium text-green-900">{t("Current published version")}</span>
        </div>
        <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-4">
          <div><dt className="text-xs text-ink-muted">{t("Version")}</dt><dd className="font-medium">{num(view.version_no)}</dd></div>
          <div><dt className="text-xs text-ink-muted">{t("Effective from")}</dt><dd className="font-medium">{view.effective_date ? fmtDateTime(view.effective_date) : "—"}</dd></div>
          <div><dt className="text-xs text-ink-muted">{t("Grade")}</dt><dd className="font-medium">{text(c.grade_code) || "—"}</dd></div>
          <div><dt className="text-xs text-ink-muted">{t("Reports to")}</dt><dd className="font-medium">{text(c.reports_to) || "—"}</dd></div>
        </dl>
        {pending && <p className="mt-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-900">{t("A newer version takes effect on")} {fmtDateTime(pending.effective_date!)}</p>}
        <p className="mt-3 text-xs text-ink-muted">{t("This is the approved version. Drafts and proposals are not shown.")}</p>
      </div>
      {text(c.mission) && <Block title={t("Mission / purpose")}><Prose value={c.mission} /></Block>}
      {text(c.context) && <Block title={t("Context")}><Prose value={c.context} /></Block>}
      {resp.length > 0 && (
        <Block title={t("Responsibilities")}>
          <ol className="list-decimal space-y-2 ps-5 text-sm leading-7">{resp.map((r, i) => <li key={i}>{text(r.text)}{text(r.key_tasks) && <div className="text-xs text-ink-muted">{text(r.key_tasks)}</div>}</li>)}</ol>
        </Block>
      )}
      {rows(c.kpis).length > 0 && (
        <Block title={t("Key performance indicators")}>
          <ul className="list-disc space-y-1 ps-5 text-sm">{rows(c.kpis).map((k, i) => <li key={i}>{text(k.name)}{k.weight != null && <span className="text-ink-muted"> — {num(String(k.weight))}%</span>}</li>)}</ul>
        </Block>
      )}
      {comps.length > 0 && (
        <Block title={t("Competencies")}>
          <table className="w-full text-sm"><thead><tr><th className="th ps-0 text-start">{t("Competencies")}</th><th className="th text-start">{t("Required level")}</th></tr></thead>
            <tbody>{comps.map((k, i) => <tr key={i} className="border-t border-black/5"><td className="td ps-0">{text(k.name)}<div className="text-xs text-ink-muted">{text(k.comp_type)}</div></td><td className="td">{text(k.required_level)}</td></tr>)}</tbody></table>
        </Block>
      )}
      {rows(c.skills).length > 0 && <Block title={t("Skills")}><div className="flex flex-wrap gap-2">{rows(c.skills).map((s, i) => <span key={i} className="rounded-full bg-plane px-2.5 py-1 text-xs">{text(s.name)}</span>)}</div></Block>}
      {rows(c.qualifications).length > 0 && <Block title={t("Qualifications")}><ul className="list-disc space-y-1 ps-5 text-sm">{rows(c.qualifications).map((q, i) => <li key={i}>{text(q.text)}</li>)}</ul></Block>}
      {text(c.education_text) && <Block title={t("Education")}><Prose value={c.education_text} /></Block>}
      {text(c.experience_text) && <Block title={t("Experience")}><Prose value={c.experience_text} /></Block>}
      {text(c.authorities_text) && <Block title={t("Authorities")}><Prose value={c.authorities_text} /></Block>}
      {text(c.collaboration_text) && <Block title={t("Collaboration")}><Prose value={c.collaboration_text} /></Block>}
      {text(c.working_conditions) && <Block title={t("Working conditions")}><Prose value={c.working_conditions} /></Block>}
    </div>
  );
}
