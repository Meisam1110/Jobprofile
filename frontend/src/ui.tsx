/** Shared UI building blocks, contexts and hooks. */
import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { errorMessage, get, statusStyle } from "./api";
import { ProfileSummary, SearchHit, Taxonomy, UserRecord } from "./types";

// ------------------------------------------------------------------ contexts
export const AuthContext = createContext<{ user: UserRecord; logout: () => void; refreshUser: () => void } | null>(null);
export const useAuth = () => {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside provider");
  return ctx;
};

export const TaxonomyContext = createContext<{ tax: Taxonomy | null; reload: () => void }>({ tax: null, reload: () => {} });
export const useTaxonomy = () => useContext(TaxonomyContext);

// -------------------------------------------------------------------- toasts
interface Toast { id: number; kind: "ok" | "error"; text: string }
const ToastContext = createContext<{ ok: (t: string) => void; error: (t: string) => void }>({ ok: () => {}, error: () => {} });
export const useToast = () => useContext(ToastContext);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((kind: Toast["kind"], text: string) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, kind, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "error" ? 8000 : 3500);
  }, []);
  return (
    <ToastContext.Provider value={{ ok: (t) => push("ok", t), error: (t) => push("error", t) }}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`rounded-lg border px-4 py-3 text-sm shadow-lg ${t.kind === "ok" ? "border-green-200 bg-green-50 text-green-900" : "border-red-200 bg-red-50 text-red-900"}`}>
            {t.text}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

// --------------------------------------------------------------------- hooks
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  useEffect(() => {
    let live = true;
    setLoading(true);
    fnRef.current()
      .then((d) => live && (setData(d), setError("")))
      .catch((e) => live && setError(errorMessage(e)))
      .finally(() => live && setLoading(false));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { data, error, loading, reload: () => setTick((t) => t + 1), setData };
}

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Run an async action with a busy flag; errors become toasts. */
export function useAction() {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const run = useCallback(
    async <T,>(fn: () => Promise<T>, success?: string): Promise<T | undefined> => {
      setBusy(true);
      try {
        const r = await fn();
        if (success) toast.ok(success);
        return r;
      } catch (e) {
        toast.error(errorMessage(e));
        return undefined;
      } finally {
        setBusy(false);
      }
    },
    [toast],
  );
  return { busy, run };
}

// ---------------------------------------------------------------- components
export function Loading({ text = "Loading…" }: { text?: string }) {
  return <div className="p-6 text-sm text-ink-muted" role="status">{text}</div>;
}

export function ErrorBox({ message }: { message: string }) {
  return message ? <div className="rounded-lg bg-red-50 px-3 py-2 text-sm text-status-critical" role="alert">{message}</div> : null;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-black/15 p-8 text-center">
      <div className="text-sm font-semibold">{title}</div>
      {children && <div className="mt-1 text-sm text-ink-muted">{children}</div>}
    </div>
  );
}

export function StatusPill({ status }: { status: string }) {
  return <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ${statusStyle(status)}`}>{status}</span>;
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-40 flex items-start justify-center overflow-auto bg-black/40 p-4 pt-16" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label={title} className={`card w-full ${wide ? "max-w-4xl" : "max-w-lg"} p-5`}>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-base font-bold">{title}</h2>
          <button className="btn-ghost px-2 py-0.5" onClick={onClose} aria-label="Close">✕</button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Tabs<T extends string>({ tabs, active, onChange }: { tabs: readonly T[]; active: T; onChange: (t: T) => void }) {
  return (
    <div className="flex overflow-x-auto border-b border-black/10 px-2" role="tablist">
      {tabs.map((t) => (
        <button key={t} role="tab" aria-selected={active === t} className={`tab ${active === t ? "tab-active" : ""}`} onClick={() => onChange(t)}>
          {t}
        </button>
      ))}
    </div>
  );
}

export function Field({ label, hint, children, className = "" }: { label: string; hint?: string; children: ReactNode; className?: string }) {
  return (
    <label className={`mb-2 block ${className}`}>
      <span className="label">{label}</span>
      {children}
      {hint && <span className="mt-0.5 block text-xs text-ink-muted">{hint}</span>}
    </label>
  );
}

export function Pager({ page, total, pageSize, onPage }: { page: number; total: number; pageSize: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages <= 1) return null;
  return (
    <div className="flex items-center justify-between pt-3 text-sm">
      <button className="btn-ghost" disabled={page <= 1} onClick={() => onPage(page - 1)}>← Previous</button>
      <span className="text-ink-muted">Page {page} of {pages} · {total.toLocaleString()} items</span>
      <button className="btn-ghost" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next →</button>
    </div>
  );
}

export function Section({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="card mb-4 p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="text-sm font-bold">{title}</h2>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function Meta({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{label}</dt>
      <dd className="text-sm text-ink">{value || "—"}</dd>
    </div>
  );
}

/** Autocomplete over the profile library. */
export function ProfilePicker({ label, onPick, selectedLabel }: { label?: string; onPick: (p: SearchHit | ProfileSummary | { id: number; job_title: string }) => void; selectedLabel?: string }) {
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<{ id: number; job_title: string; job_code?: string; grade?: string }[]>([]);
  const debounced = useDebounced(q, 200);
  useEffect(() => {
    if (debounced.length < 2) return setHits([]);
    get<typeof hits>("/api/search/autocomplete", { q: debounced }).then(setHits).catch(() => setHits([]));
  }, [debounced]);
  return (
    <div className="relative">
      {label && <span className="label">{label}</span>}
      <input className="input" placeholder="Search a job profile…" value={q || selectedLabel || ""} onChange={(e) => setQ(e.target.value)} aria-label={label ?? "Search a job profile"} />
      {hits.length > 0 && q && (
        <div className="absolute z-30 mt-1 max-h-72 w-full overflow-auto rounded-lg border border-black/10 bg-white shadow-lg">
          {hits.map((h) => (
            <button key={h.id} type="button" className="flex w-full items-center justify-between px-3 py-2 text-left text-sm hover:bg-plane" onClick={() => { onPick(h); setQ(""); setHits([]); }}>
              <span>{h.job_title}</span>
              <span className="text-xs text-ink-muted">{h.job_code} {h.grade && `· L${h.grade}`}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function Level({ value, max = 5 }: { value: number; max?: number }) {
  return (
    <span className="inline-flex items-center gap-0.5" title={`${value}/${max}`}>
      {Array.from({ length: max }, (_, i) => <span key={i} className={`h-2 w-2 rounded-full ${i < value ? "bg-series-1" : "bg-grid"}`} />)}
    </span>
  );
}

export function CoverageBar({ value }: { value: number | null }) {
  if (value === null) return <span className="text-xs text-ink-muted">no requirements</span>;
  const color = value >= 80 ? "#008300" : value >= 50 ? "#eda100" : "#e34948";
  return (
    <span className="inline-flex items-center gap-2" title={`${value}% of required skills covered`}>
      <span className="h-2 w-24 overflow-hidden rounded bg-grid"><span className="block h-full rounded" style={{ width: `${value}%`, backgroundColor: color }} /></span>
      <span className="text-xs tabular-nums text-ink-secondary">{value}%</span>
    </span>
  );
}

/** Generic structured-result renderer for AI output. */
export function ResultView({ value }: { value: unknown }): JSX.Element {
  if (value === null || value === undefined || value === "") return <span className="text-sm text-ink-muted">—</span>;
  if (typeof value === "string") return <div className="whitespace-pre-wrap text-sm leading-relaxed">{value}</div>;
  if (typeof value === "number" || typeof value === "boolean") return <span className="text-sm">{String(value)}</span>;
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-sm text-ink-muted">Nothing found.</span>;
    return (
      <ul className="space-y-1 text-sm">
        {value.map((item, i) => (
          <li key={i} className="rounded-lg bg-plane px-3 py-1.5">
            {typeof item === "object" && item !== null ? <ObjectRow obj={item as Record<string, unknown>} /> : String(item)}
          </li>
        ))}
      </ul>
    );
  }
  return (
    <dl className="space-y-2 text-sm">
      {Object.entries(value as Record<string, unknown>).map(([k, v]) => (
        <div key={k}>
          <dt className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{k.replaceAll("_", " ")}</dt>
          <dd className="mt-0.5"><ResultView value={v} /></dd>
        </div>
      ))}
    </dl>
  );
}

function ObjectRow({ obj }: { obj: Record<string, unknown> }) {
  const main = obj.name ?? obj.title ?? obj.job_title ?? obj.full_name ?? obj.text;
  const rest = Object.entries(obj).filter(([k]) => !["name", "title", "job_title", "full_name", "text", "id", "employee_id"].includes(k));
  return (
    <span>
      <span className="font-medium">{String(main ?? "")}</span>
      {rest.length > 0 && <span className="ml-2 text-xs text-ink-muted">{rest.map(([k, v]) => `${k.replaceAll("_", " ")}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`).join(" · ")}</span>}
    </span>
  );
}
