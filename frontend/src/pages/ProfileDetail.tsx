import { useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { atLeast, download, fmtDate, get, post } from "../api";
import { AITab } from "../components/profile/AITab";
import { CareerTab, EvaluationTab } from "../components/profile/CareerTab";
import { HistoryTab, RTL } from "../components/profile/HistoryTab";
import { QualityTab } from "../components/profile/QualityTab";
import { TranslationsTab } from "../components/profile/TranslationsTab";
import { OverviewTab, RequirementsTab, WorkTab } from "../components/profile/ViewTabs";
import { WorkflowTab } from "../components/profile/WorkflowTab";
import { ProfileDetail as Detail, WorkflowEvent } from "../types";
import { PublishedProfile, PublishedView } from "../components/profile/PublishedProfile";
import { ErrorBox, Loading, Meta, StatusPill, Tabs, useAction, useAsync, useAuth } from "../ui";

export default function ProfileDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { busy, run } = useAction();
  const profile = useAsync(() => get<Detail>(`/api/profiles/${id}`), [id]);
  const events = useAsync(() => get<WorkflowEvent[]>(`/api/profiles/${id}/workflow`), [id]);
  const [viewLang, setViewLang] = useState("");
  const translations = useAsync(() => (viewLang ? get<{ language: string; fields: Record<string, string> }[]>(`/api/profiles/${id}/translations`) : Promise.resolve([])), [id, viewLang]);
  const [exportOpen, setExportOpen] = useState(false);

  const p = profile.data;
  const canEdit = atLeast(user.role, "hr");
  const tabs = useMemo(() => ["Overview", "Work", "Requirements", "Career & Talent", ...(canEdit ? ["Evaluation", "Quality"] : []), "Languages", "History", "Workflow", "AI"] as const, [canEdit]);
  type Tab = (typeof tabs)[number];
  const tab = (tabs.includes(params.get("tab") as Tab) ? params.get("tab") : "Overview") as Tab;

  // people without draft access (employees, managers outside the review) get the current published version instead
  const published = useAsync(() => (profile.error && /published version/i.test(profile.error) ? get<PublishedView>(`/api/profiles/${id}/published`) : Promise.resolve(null)), [id, profile.error]);
  if (published.data) return <PublishedProfile view={published.data} />;
  if ((profile.loading && !p) || published.loading) return <Loading text="Loading profile…" />;
  if (profile.error || !p) return <ErrorBox message={published.error || profile.error || "Profile not found"} />;

  const overlay = viewLang ? translations.data?.find((t) => t.language === viewLang)?.fields ?? {} : {};
  const txt = (field: string) => overlay[field] || ((p as unknown as Record<string, string>)[field] ?? "");
  const title = overlay.job_title || p.job_title;
  const dir = viewLang ? (RTL.has(viewLang) ? "rtl" : "ltr") : RTL.has(p.language) ? "rtl" : "ltr";
  const reloadAll = () => { profile.reload(); events.reload(); };

  const exportAs = (fmt: string) => { setExportOpen(false); run(() => download(`/api/profiles/${p.id}/export`, { fmt, lang: viewLang || undefined }, `profile.${fmt}`)); };

  return (
    <div className="space-y-4">
      <div className="card p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0" dir={dir}>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-bold">{title}</h1><StatusPill status={p.status} />
              {p.is_template && <span className="rounded bg-blue-100 px-2 py-0.5 text-xs font-semibold text-blue-900">TEMPLATE</span>}
              {!p.is_active && <span className="rounded bg-gray-200 px-2 py-0.5 text-xs">Archived</span>}
            </div>
            <div className="mt-1 text-sm text-ink-muted" dir="ltr">{p.job_code} · {p.division?.name ?? "No division"} · {p.location || "No location"} · revision {p.version}</div>
          </div>
          <div className="no-print flex flex-wrap items-center gap-2">
            {p.languages.length > 0 && (
              <select className="input w-auto" value={viewLang} onChange={(e) => setViewLang(e.target.value)} aria-label="View language">
                <option value="">{p.language.toUpperCase()} (original)</option>{p.languages.map((l) => <option key={l} value={l}>{l.toUpperCase()}</option>)}
              </select>
            )}
            <div className="relative">
              <button className="btn-ghost" onClick={() => setExportOpen((o) => !o)} aria-expanded={exportOpen} disabled={busy}>Export ▾</button>
              {exportOpen && <div className="absolute right-0 z-20 mt-1 w-44 overflow-hidden rounded-lg border border-black/10 bg-white shadow-lg">{[["pdf", "PDF"], ["docx", "Word"], ["pptx", "PowerPoint"], ["json", "JSON"]].map(([f, l]) => <button key={f} className="block w-full px-3 py-2 text-left text-sm hover:bg-plane" onClick={() => exportAs(f)}>{l}</button>)}</div>}
            </div>
            <button className="btn-ghost" onClick={() => window.print()}>Print</button>
            <button className="btn-ghost" onClick={() => navigate(`/compare?a=${p.id}`)}>Compare</button>
            {canEdit && p.status !== "Archived" && (
              <>
                <button className="btn-ghost" disabled={busy} onClick={async () => { const c = await run(() => post<{ id: number }>(`/api/profiles/${p.id}/duplicate`), "Duplicated as a new draft"); if (c) navigate(`/profiles/${c.id}/edit`); }}>Duplicate</button>
                <button className="btn-ghost" disabled={busy} onClick={async () => { const r = await run(() => post("/api/profiles/bulk", { ids: [p.id], action: p.is_template ? "unset_template" : "set_template" }), p.is_template ? "No longer a template" : "Marked as template"); if (r) reloadAll(); }}>{p.is_template ? "Unmark template" : "Mark as template"}</button>
                <Link className="btn-primary" to={`/profiles/${p.id}/edit`}>Edit</Link>
              </>
            )}
          </div>
        </div>
        <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2 md:grid-cols-4">
          <Meta label="Level / grade" value={p.grade ? `${p.grade.code}${p.grade.band ? ` — ${p.grade.band}` : ""}` : p.org_level} />
          <Meta label="Reports to" value={p.reports_to} /><Meta label="Subordinates" value={String(p.direct_reports)} /><Meta label="Employment" value={p.employment_type} />
          <Meta label="Role family" value={p.role_family?.name} /><Meta label="Job family" value={p.job_family?.name} /><Meta label="Department" value={p.department?.name} />
          <Meta label="Approved" value={fmtDate(p.approved_date)} /><Meta label="Next review" value={fmtDate(p.next_review_date)} /><Meta label="Category" value={p.job_category} /><Meta label="Position code" value={p.position_code} /><Meta label="Document version" value={p.document_version} />
        </dl>
      </div>

      <div className="card">
        <Tabs tabs={tabs} active={tab} onChange={(t) => setParams({ tab: t }, { replace: true })} />
        <div className="p-5" dir={tab === "Overview" || tab === "Work" || tab === "Requirements" ? dir : "ltr"}>
          {tab === "Overview" && <OverviewTab p={p} txt={txt} events={events.data ?? []} />}
          {tab === "Work" && <WorkTab p={p} txt={txt} />}
          {tab === "Requirements" && <RequirementsTab p={p} txt={txt} />}
          {tab === "Career & Talent" && <CareerTab p={p} />}
          {tab === "Evaluation" && <EvaluationTab p={p} onChanged={reloadAll} />}
          {tab === "Languages" && <TranslationsTab p={p} onChanged={reloadAll} />}
          {tab === "History" && <HistoryTab p={p} onChanged={reloadAll} />}
          {tab === "Workflow" && <WorkflowTab p={p} events={events.data ?? []} onChanged={reloadAll} reloadEvents={events.reload} />}
          {tab === "AI" && <AITab p={p} />}
          {tab === "Quality" && <QualityTab p={p} />}
        </div>
      </div>
    </div>
  );
}
