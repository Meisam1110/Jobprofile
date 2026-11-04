import { Link, useNavigate } from "react-router-dom";
import { atLeast, get } from "../api";
import { BarList, ColumnChart, Donut, HeatMap, StatTile } from "../charts";
import { ErrorBox, Loading, useAsync, useAuth } from "../ui";

interface DashboardData {
  total_profiles: number; active_profiles: number; templates: number; by_status: Record<string, number>; by_grade: Record<string, number>;
  by_division: { name: string; count: number }[]; by_department: { name: string; count: number }[]; by_job_family: { name: string; count: number }[];
  competency_distribution: Record<string, number>; top_competencies: { name: string; count: number }[]; outdated_profiles: number; review_cycle_months: number;
  awaiting_approval: number; avg_review_age_days: number | null; career_path_coverage: number; succession_coverage: number; profiles_missing_grade: number;
  headcount: number; vacancies: number; missing_profiles: { positions_without_profile: number; employees_without_profile: number };
  open_change_requests: number; skill_gap_distribution: { name: string; count: number }[];
}
interface HeatData { grades: string[]; rows: Record<string, number | string>[] }

export default function Dashboard() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const dash = useAsync(() => get<DashboardData>("/api/analytics/dashboard"));
  const heat = useAsync(() => get<HeatData>("/api/analytics/heatmap"));
  if (dash.loading && !dash.data) return <Loading text="Loading analytics…" />;
  if (dash.error) return <ErrorBox message={dash.error} />;
  const d = dash.data!;
  const canEdit = atLeast(user.role, "hr");

  if (d.total_profiles === 0) return <GettingStarted canEdit={canEdit} isAdmin={user.role === "admin"} />;

  const statusData = Object.entries(d.by_status).sort((a, b) => b[1] - a[1]).map(([name, count]) => ({ name, count }));
  const reviewYears = d.avg_review_age_days ? (d.avg_review_age_days / 365).toFixed(1) : "—";
  const grades = heat.data?.grades ?? ["1", "2", "2H", "3", "3H", "4", "5"];
  const typeData = Object.entries(d.competency_distribution).map(([name, count]) => ({ name, count }));

  return (
    <div className="space-y-5">
      <div className="flex items-end justify-between">
        <div><h1 className="text-xl font-bold">Executive Dashboard</h1><p className="text-sm text-ink-muted">Job architecture health across the organization</p></div>
        <Link to="/profiles" className="btn-brand">Browse profiles →</Link>
      </div>

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatTile label="Active profiles" value={d.active_profiles.toLocaleString()} hint={`${d.total_profiles - d.active_profiles} archived · ${d.templates} templates`} onClick={() => navigate("/profiles")} />
        <StatTile label="Awaiting approval" value={d.awaiting_approval} tone={d.awaiting_approval > 0 ? "warning" : "good"} hint="In the review workflow" onClick={() => atLeast(user.role, "manager") && navigate("/approvals")} />
        <StatTile label={`Overdue for review (>${d.review_cycle_months} mo)`} value={d.outdated_profiles} tone={d.outdated_profiles > 0 ? "critical" : "good"} hint={`Average review age ${reviewYears} years`} />
        <StatTile label="Open change requests" value={d.open_change_requests} tone={d.open_change_requests > 0 ? "warning" : "good"} hint="Suggestions from the organization" onClick={() => atLeast(user.role, "hr") && navigate("/approvals")} />
        <StatTile label="Career-path coverage" value={`${d.career_path_coverage}%`} hint="Profiles with a defined next role" />
        <StatTile label="Succession coverage" value={`${d.succession_coverage}%`} hint="Published roles with a named successor" />
        <StatTile label="Headcount · vacancies" value={`${d.headcount.toLocaleString()} · ${d.vacancies}`} hint="From the employee and position registers" />
        <StatTile label="Missing profiles" value={d.missing_profiles.positions_without_profile + d.missing_profiles.employees_without_profile} tone={d.missing_profiles.positions_without_profile + d.missing_profiles.employees_without_profile > 0 ? "warning" : "good"}
          hint={`${d.missing_profiles.positions_without_profile} positions · ${d.missing_profiles.employees_without_profile} people without a profile`} />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Profiles by grade"><ColumnChart data={d.by_grade} order={grades} />{d.profiles_missing_grade > 0 && <p className="mt-2 text-xs text-amber-700">{d.profiles_missing_grade} profiles have no grade yet.</p>}</Card>
        <Card title="Profiles by division" className="lg:col-span-2"><BarList data={d.by_division} maxRows={10} onClick={(n) => navigate(`/profiles?division=${encodeURIComponent(n)}`)} /></Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Workflow status"><Donut data={statusData.slice(0, 6)} /></Card>
        <Card title="Top required competencies" className="lg:col-span-2"><BarList data={d.top_competencies} color="#1baf7a" maxRows={10} /></Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Profiles by department"><BarList data={d.by_department} color="#4a3aa7" maxRows={8} onClick={(n) => navigate(`/profiles?department=${encodeURIComponent(n)}`)} /></Card>
        <Card title="Competency mix"><BarList data={typeData} color="#eda100" maxRows={8} /></Card>
        <Card title="Skill gap distribution" hint="Employees below the level their current role requires"><BarList data={d.skill_gap_distribution} color="#e34948" maxRows={8} empty="No skill data yet — import employees with skills" /></Card>
      </div>

      <Card title="Job family × grade heat map" hint="Top 25 job families — darker cells mean more profiles at that level">
        {heat.data && <HeatMap grades={grades} rows={heat.data.rows} />}
      </Card>
      <Card title="Largest job families"><BarList data={d.by_job_family} color="#2a78d6" maxRows={12} onClick={(n) => navigate(`/profiles?job_family=${encodeURIComponent(n)}`)} /></Card>
    </div>
  );
}

function Card({ title, hint, children, className = "" }: { title: string; hint?: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={`card p-4 ${className}`}>
      <h2 className="text-sm font-bold">{title}</h2>
      {hint && <p className="mb-2 text-xs text-ink-muted">{hint}</p>}
      <div className={hint ? "" : "mt-3"}>{children}</div>
    </div>
  );
}

function GettingStarted({ canEdit, isAdmin }: { canEdit: boolean; isAdmin: boolean }) {
  const steps = [
    { n: 1, title: "Load your existing profiles", body: "Import an Excel or CSV workbook, or a Word / PDF job description. Columns are matched by name, so most files work as they are.", to: "/import-export", cta: "Open Import", show: canEdit },
    { n: 2, title: "…or write the first profile", body: "Create a profile from scratch, or let the AI draft one from a job title.", to: "/profiles/new", cta: "New profile", show: canEdit },
    { n: 3, title: "Add your people and positions", body: "Import employees (with skills) and positions to unlock skill-gap analysis, succession planning and vacancy tracking.", to: "/org", cta: "Open Organization", show: canEdit },
    { n: 4, title: "Invite your team", body: "Create accounts for HR, managers and employees, and set up the approval workflow stages.", to: "/admin", cta: "Open Administration", show: isAdmin },
  ].filter((s) => s.show);
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <div>
        <h1 className="text-xl font-bold">Welcome</h1>
        <p className="text-sm text-ink-muted">{canEdit ? "The system is empty. Here is the quickest way to get started:" : "No job profiles have been published yet. Please check back soon."}</p>
      </div>
      {steps.map((s) => (
        <div key={s.n} className="card flex items-start gap-4 p-4">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-brand text-sm font-bold text-brand-ink">{s.n}</div>
          <div className="flex-1"><div className="font-semibold">{s.title}</div><p className="text-sm text-ink-muted">{s.body}</p></div>
          <Link to={s.to} className="btn-primary whitespace-nowrap">{s.cta}</Link>
        </div>
      ))}
    </div>
  );
}
