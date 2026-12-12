import { FormEvent, useCallback, useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { atLeast, get, getSession, post, roleLabel, setSession } from "./api";
import { LangSwitch, useI18n } from "./i18n";
import Admin from "./pages/Admin";
import Approvals from "./pages/Approvals";
import Assistant from "./pages/Assistant";
import AuthScreen from "./pages/AuthScreen";
import Compare from "./pages/Compare";
import BulkImport from "./pages/BulkImport";
import Dashboard from "./pages/Dashboard";
import Indicators from "./pages/Indicators";
import Library from "./pages/Library";
import Reviews from "./pages/Reviews";
import ImportExport from "./pages/ImportExport";
import MyCareer from "./pages/MyCareer";
import MyProfile from "./pages/MyProfile";
import Org from "./pages/Org";
import ProfileDetail from "./pages/ProfileDetail";
import ProfileEdit from "./pages/ProfileEdit";
import Reports from "./pages/Reports";
import Repository from "./pages/Repository";
import { Notification, Session, Taxonomy, UserRecord } from "./types";
import { AuthContext, ErrorBox, Loading, Modal, TaxonomyContext, ToastProvider, useAction, useDebounced, useToast } from "./ui";

interface AuthStatus { initialized: boolean; app_name: string; org_name: string; sso_enabled: boolean; ldap_enabled?: boolean; captcha_enabled?: boolean; ai_configured: boolean }

const NAV: { to: string; label: string; icon: string; min: string }[] = [
  { to: "/", label: "Dashboard", icon: "📊", min: "hrbp" },
  { to: "/my-profile", label: "My job profile", icon: "📄", min: "employee" },
  { to: "/indicators", label: "Key indicators", icon: "📌", min: "manager" },
  { to: "/library", label: "Competency library", icon: "📚", min: "employee" },
  { to: "/reviews", label: "Periodic reviews", icon: "🔄", min: "hr" },
  { to: "/profiles", label: "Job Profiles", icon: "📁", min: "employee" },
  { to: "/approvals", label: "Approvals", icon: "✅", min: "manager" },
  { to: "/compare", label: "Compare", icon: "⚖️", min: "hr" },
  { to: "/org", label: "Organization", icon: "🏢", min: "manager" },
  { to: "/reports", label: "Reports", icon: "📈", min: "hrbp" },
  { to: "/my-career", label: "My Career", icon: "🧭", min: "employee" },
  { to: "/assistant", label: "AI Assistant", icon: "✨", min: "hr" },
  { to: "/import-export", label: "Import / Export", icon: "🔁", min: "hr" },
  { to: "/bulk-import", label: "Bulk import", icon: "📥", min: "hr" },
  { to: "/admin", label: "Administration", icon: "🛡️", min: "hr" },
];

const NOTIF_LABEL: Record<string, string> = {
  review_due: "Review due", approval_pending: "Approval pending", profile_expired: "Profile expired", competency_changed: "Competency changed",
  grade_changed: "Grade changed", workflow_assigned: "Workflow assigned", manager_review: "Manager review", employee_request: "Employee request",
  profile_published: "Published", profile_rejected: "Returned to draft", change_resolved: "Suggestion resolved", workflow_comment: "Comment",
};

export default function App() {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [session, setSessionState] = useState<Session | null>(getSession());
  const [failed, setFailed] = useState("");

  const loadStatus = useCallback(() => {
    get<AuthStatus>("/api/auth/status").then(setStatus).catch((e) => setFailed(String(e.message ?? e)));
  }, []);
  useEffect(loadStatus, [loadStatus]);
  useEffect(() => {
    const expire = () => { setSessionState(null); loadStatus(); };
    window.addEventListener("jp-auth-expired", expire);
    return () => window.removeEventListener("jp-auth-expired", expire);
  }, [loadStatus]);
  useEffect(() => { if (status?.app_name) document.title = status.org_name ? `${status.app_name} · ${status.org_name}` : status.app_name; }, [status]);

  if (failed) return <div className="p-8 text-status-critical">Cannot reach the server: {failed}</div>;
  if (!status) return <Loading text="Connecting…" />;

  const startSession = (s: Session) => { setSession(s); setSessionState(s); loadStatus(); };
  if (!session) return <ToastProvider><AuthScreen initialized={status.initialized} ldap={!!status.ldap_enabled} captcha={!!status.captcha_enabled} orgName={status.org_name} appName={status.app_name} onSession={startSession} /></ToastProvider>;

  return (
    <ToastProvider>
      <Authenticated session={session} status={status} onLogout={() => { setSession(null); setSessionState(null); loadStatus(); }} onUser={(u) => startSession({ ...session, user: u })} onStatus={loadStatus} />
    </ToastProvider>
  );
}

function Authenticated({ session, status, onLogout, onUser, onStatus }: { session: Session; status: AuthStatus; onLogout: () => void; onUser: (u: UserRecord) => void; onStatus: () => void }) {
  const user = session.user;
  const { t } = useI18n();
  const [tax, setTax] = useState<Taxonomy | null>(null);
  const [showPassword, setShowPassword] = useState(false);
  const loadTax = useCallback(() => { get<Taxonomy>("/api/taxonomy").then(setTax).catch(() => {}); }, []);
  useEffect(loadTax, [loadTax]);
  const refreshUser = useCallback(() => { get<{ username: string }>("/api/auth/me").then(() => onUser(user)); }, [onUser, user]);

  return (
    <AuthContext.Provider value={{ user, logout: onLogout, refreshUser }}>
      <TaxonomyContext.Provider value={{ tax, reload: loadTax }}>
        <div className="flex min-h-screen">
          <aside className="fixed inset-y-0 z-20 flex w-56 flex-col border-black/10 bg-brand-ink text-white ltr:left-0 ltr:border-r rtl:right-0 rtl:border-l">
            <div className="flex items-center gap-2 px-4 py-4">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand text-lg font-black text-brand-ink">JP</div>
              <div className="min-w-0">
                <div className="truncate text-sm font-bold leading-tight">{t("Job Profile Management")}</div>
                <div className="truncate text-[11px] text-white/60">{status.org_name}</div>
              </div>
            </div>
            <nav className="mt-2 flex-1 space-y-0.5 overflow-y-auto px-2" aria-label="Main">
              {NAV.filter((n) => atLeast(user.role, n.min)).map((n) => (
                <NavLink key={n.to} to={n.to} end={n.to === "/"} className={({ isActive }) => `flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm ${isActive ? "bg-brand font-semibold text-brand-ink" : "text-white/80 hover:bg-white/10"}`}>
                  <span aria-hidden>{n.icon}</span>{t(n.label)}
                </NavLink>
              ))}
            </nav>
            <div className="border-t border-white/10 p-3 text-xs">
              <div className="truncate font-semibold">{user.full_name || user.username}</div>
              <div className="text-white/60">{t(roleLabel(user.role))}</div>
              <div className="mt-2 flex gap-1.5">
                <button className="flex-1 rounded-md bg-white/10 px-2 py-1 text-white/80 hover:bg-white/20" onClick={() => setShowPassword(true)}>{t("Password")}</button>
                <button className="flex-1 rounded-md bg-white/10 px-2 py-1 text-white/80 hover:bg-white/20" onClick={onLogout}>{t("Sign out")}</button>
              </div>
            </div>
          </aside>
          <div className="min-w-0 flex-1 ltr:ml-56 rtl:mr-56">
            <header className="no-print sticky top-0 z-10 flex items-center justify-between gap-4 border-b border-black/10 bg-surface/95 px-6 py-2.5 backdrop-blur">
              <GlobalSearch />
              <div className="flex items-center gap-2"><LangSwitch className="border border-black/10 bg-white text-ink-secondary hover:bg-plane" /><Bell /></div>
            </header>
            <main className="p-6">
              <Routes>
                <Route path="/" element={atLeast(user.role, "hrbp") ? <Dashboard /> : <Navigate to="/my-profile" />} />
                <Route path="/my-profile" element={<MyProfile />} />
                <Route path="/indicators" element={atLeast(user.role, "manager") ? <Indicators /> : <Navigate to="/" />} />
                <Route path="/library" element={<Library />} />
                <Route path="/reviews" element={atLeast(user.role, "hr") ? <Reviews /> : <Navigate to="/" />} />
                <Route path="/bulk-import" element={atLeast(user.role, "hr") ? <BulkImport /> : <Navigate to="/" />} />
                <Route path="/profiles" element={<Repository />} />
                <Route path="/profiles/new" element={<ProfileEdit />} />
                <Route path="/profiles/:id" element={<ProfileDetail />} />
                <Route path="/profiles/:id/edit" element={<ProfileEdit />} />
                <Route path="/approvals" element={atLeast(user.role, "manager") ? <Approvals /> : <Navigate to="/" />} />
                <Route path="/compare" element={atLeast(user.role, "hr") ? <Compare /> : <Navigate to="/" />} />
                <Route path="/org" element={atLeast(user.role, "manager") ? <Org /> : <Navigate to="/" />} />
                <Route path="/reports" element={atLeast(user.role, "hrbp") ? <Reports /> : <Navigate to="/" />} />
                <Route path="/my-career" element={<MyCareer />} />
                <Route path="/assistant" element={atLeast(user.role, "hr") ? <Assistant /> : <Navigate to="/" />} />
                <Route path="/import-export" element={atLeast(user.role, "hr") ? <ImportExport /> : <Navigate to="/" />} />
                <Route path="/admin" element={atLeast(user.role, "hr") ? <Admin onBranding={onStatus} /> : <Navigate to="/" />} />
                <Route path="*" element={<Navigate to="/" />} />
              </Routes>
            </main>
          </div>
        </div>
        {showPassword && <PasswordModal onClose={() => setShowPassword(false)} />}
      </TaxonomyContext.Provider>
    </AuthContext.Provider>
  );
}

function GlobalSearch() {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const debounced = useDebounced(q, 200);
  const [hits, setHits] = useState<{ id: number; job_title: string; job_code: string; grade: string }[]>([]);
  useEffect(() => {
    if (debounced.length < 2) return setHits([]);
    get<typeof hits>("/api/search/autocomplete", { q: debounced }).then(setHits).catch(() => setHits([]));
  }, [debounced]);
  return (
    <form className="relative w-[28rem] max-w-full" onSubmit={(e) => { e.preventDefault(); if (q.trim()) { navigate(`/profiles?q=${encodeURIComponent(q.trim())}`); setQ(""); setHits([]); } }} role="search">
      <input className="input" placeholder="Search profiles — title, code, competency, or “level 3 finance managers”" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search job profiles" />
      {hits.length > 0 && (
        <div className="absolute z-20 mt-1 w-full overflow-hidden rounded-lg border border-black/10 bg-white shadow-lg">
          {hits.map((h) => (
            <button key={h.id} type="button" className="flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-plane" onClick={() => { setQ(""); setHits([]); navigate(`/profiles/${h.id}`); }}>
              <span>{h.job_title}</span><span className="text-xs text-ink-muted">{h.job_code}{h.grade && ` · L${h.grade}`}</span>
            </button>
          ))}
        </div>
      )}
    </form>
  );
}

function Bell() {
  const navigate = useNavigate();
  const [count, setCount] = useState(0);
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Notification[]>([]);
  const refresh = useCallback(() => { get<{ count: number }>("/api/notifications/unread-count").then((r) => setCount(r.count)).catch(() => {}); }, []);
  useEffect(() => { refresh(); const t = setInterval(refresh, 45000); return () => clearInterval(t); }, [refresh]);
  useEffect(() => { if (open) get<Notification[]>("/api/notifications").then(setItems).catch(() => {}); }, [open]);
  return (
    <div className="relative">
      <button className="btn-ghost relative" onClick={() => setOpen((o) => !o)} aria-label={`Notifications (${count} unread)`} aria-expanded={open}>
        🔔{count > 0 && <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-status-critical px-1 text-[10px] font-bold text-white">{count > 99 ? "99+" : count}</span>}
      </button>
      {open && (
        <div className="absolute right-0 mt-2 w-96 overflow-hidden rounded-xl border border-black/10 bg-white shadow-lg">
          <div className="flex items-center justify-between border-b border-black/5 px-4 py-2 text-sm font-semibold">
            Notifications
            <button className="text-xs font-normal text-series-1 hover:underline" onClick={() => post("/api/notifications/read-all").then(() => { setCount(0); setItems((l) => l.map((n) => ({ ...n, is_read: true }))); })}>Mark all read</button>
          </div>
          <div className="max-h-96 overflow-auto">
            {items.length === 0 && <div className="p-4 text-sm text-ink-muted">You are all caught up.</div>}
            {items.map((n) => (
              <button key={n.id} className={`block w-full border-b border-black/5 px-4 py-2.5 text-left text-sm hover:bg-plane ${n.is_read ? "text-ink-muted" : ""}`}
                onClick={() => { post(`/api/notifications/${n.id}/read`).then(refresh); setOpen(false); if (n.profile_id) navigate(`/profiles/${n.profile_id}`); }}>
                <span className="mr-1.5 rounded bg-plane px-1.5 py-0.5 text-[10px] font-semibold uppercase text-ink-secondary">{NOTIF_LABEL[n.notif_type] ?? n.notif_type}</span>
                {n.message}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function PasswordModal({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const { busy, run } = useAction();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (next !== again) return setError("The new passwords do not match.");
    setError("");
    const r = await run(() => post("/api/auth/change-password", { current_password: current, new_password: next }));
    if (r) { toast.ok("Password changed"); onClose(); }
  }
  return (
    <Modal title="Change password" onClose={onClose}>
      <form onSubmit={submit}>
        <label className="label" htmlFor="cp">Current password</label>
        <input id="cp" type="password" className="input mb-3" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
        <label className="label" htmlFor="np">New password (8+ characters)</label>
        <input id="np" type="password" className="input mb-3" autoComplete="new-password" required minLength={8} value={next} onChange={(e) => setNext(e.target.value)} />
        <label className="label" htmlFor="np2">Repeat new password</label>
        <input id="np2" type="password" className="input mb-3" autoComplete="new-password" required value={again} onChange={(e) => setAgain(e.target.value)} />
        <ErrorBox message={error} />
        <div className="mt-3 flex justify-end gap-2"><button type="button" className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy}>Change password</button></div>
      </form>
    </Modal>
  );
}
