/** API client: bearer-token auth, readable errors, authenticated downloads. */
import { Session, UserRecord } from "./types";

const KEY = "jpms_session";

export function getSession(): Session | null {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}
export function setSession(session: Session | null) {
  if (session) localStorage.setItem(KEY, JSON.stringify(session));
  else localStorage.removeItem(KEY);
}
export function currentUser(): UserRecord | null {
  return getSession()?.user ?? null;
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(formatDetail(detail) || `Request failed (${status})`);
    this.status = status;
    this.detail = detail;
  }
}

/** Turn whatever the server returned into a sentence a person can read. */
export function formatDetail(detail: unknown): string {
  if (!detail) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (typeof d === "object" && d && "msg" in d ? `${(d as { loc?: string[] }).loc?.slice(1).join(".") ?? ""} ${(d as { msg: string }).msg}`.trim() : String(d))).join("; ");
  }
  if (typeof detail === "object") {
    const d = detail as { message?: string; issues?: string[]; duplicates?: { job_title: string }[] };
    const parts = [d.message ?? ""];
    if (d.issues?.length) parts.push(d.issues.join("; "));
    if (d.duplicates?.length) parts.push(`Existing: ${d.duplicates.map((x) => x.job_title).join(", ")}`);
    return parts.filter(Boolean).join(" - ");
  }
  return String(detail);
}

export const errorMessage = (e: unknown) => (e instanceof Error ? e.message : String(e));

function authHeaders(): Record<string, string> {
  const s = getSession();
  return s ? { Authorization: `Bearer ${s.token}` } : {};
}

async function handle(res: Response, path: string): Promise<Response> {
  if (res.ok) return res;
  let detail: unknown = res.statusText;
  try {
    const body = await res.json();
    detail = body.detail ?? body;
  } catch {
    /* keep statusText */
  }
  if (res.status === 401 && getSession() && !path.startsWith("/api/auth/login")) {
    setSession(null);
    window.dispatchEvent(new Event("jp-auth-expired"));
  }
  throw new ApiError(res.status, detail);
}

type Query = Record<string, string | number | boolean | undefined | null>;
export function qs(query?: Query): string {
  if (!query) return "";
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown; query?: Query } = {}): Promise<T> {
  const url = path + qs(opts.query);
  const isForm = opts.body instanceof FormData;
  const res = await handle(
    await fetch(url, {
      method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
      headers: { ...(isForm ? {} : { "content-type": "application/json" }), ...authHeaders() },
      body: opts.body === undefined ? undefined : isForm ? (opts.body as FormData) : JSON.stringify(opts.body),
    }),
    path,
  );
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const get = <T,>(path: string, query?: Query) => api<T>(path, { query });
export const post = <T,>(path: string, body?: unknown, query?: Query) => api<T>(path, { method: "POST", body: body ?? {}, query });
export const put = <T,>(path: string, body: unknown) => api<T>(path, { method: "PUT", body });
export const patch = <T,>(path: string, body: unknown) => api<T>(path, { method: "PATCH", body });
export const del = (path: string) => api<void>(path, { method: "DELETE" });

export function upload<T>(path: string, file: File, fields: Record<string, string> = {}): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  for (const [k, v] of Object.entries(fields)) form.append(k, v);
  return api<T>(path, { method: "POST", body: form });
}

/** Download a file from an authenticated endpoint (links can't carry the token). */
export async function download(path: string, query?: Query, fallbackName = "download") {
  const res = await handle(await fetch(path + qs(query), { headers: authHeaders() }), path);
  const disposition = res.headers.get("content-disposition") ?? "";
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
  const plain = /filename="?([^";]+)"?/i.exec(disposition);
  const name = utf8 ? decodeURIComponent(utf8[1]) : plain ? plain[1] : fallbackName;
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export const rank: Record<string, number> = { employee: 0, manager: 1, hrbp: 2, hr: 3, oa: 4, admin: 5 };
export const ROLE_LABEL: Record<string, string> = { employee: "Employee", manager: "Manager", hrbp: "HR business partner", hr: "HR", oa: "OA specialist", admin: "Administrator" };
export const roleLabel = (role: string | undefined) => ROLE_LABEL[role ?? ""] ?? role ?? "";
export const atLeast = (role: string | undefined, min: string) => (rank[role ?? ""] ?? -1) >= rank[min];

export const SERIES = ["#2a78d6", "#1baf7a", "#eda100", "#008300", "#4a3aa7", "#e34948"];
export const SEQUENTIAL = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#1c5cab", "#104281"];

export const STATUS_STYLE: Record<string, string> = {
  Draft: "bg-gray-200 text-gray-800",
  Published: "bg-green-100 text-green-900",
  Archived: "bg-gray-100 text-gray-500",
  "Executive Approval": "bg-blue-100 text-blue-900",
};
export const statusStyle = (s: string) => STATUS_STYLE[s] ?? "bg-amber-100 text-amber-900";

// Dates are stored in UTC and shown in the viewer's time zone; Persian UI uses the Persian (Jalali) calendar and digits.
const locale = () => (document.documentElement.lang === "fa" ? "fa-IR-u-ca-persian" : undefined);
const asDate = (s: string) => new Date(s.endsWith("Z") || s.includes("+") ? s : s + "Z");
export const fmtDate = (s?: string | null) => (s ? asDate(s).toLocaleDateString(locale()) : "—");
export const fmtDateTime = (s?: string | null) => (s ? asDate(s).toLocaleString(locale()) : "—");
