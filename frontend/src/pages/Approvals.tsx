import { useState } from "react";
import { Link } from "react-router-dom";
import { atLeast, fmtDate, get, post } from "../api";
import { ChangeRequest } from "../types";
import { Empty, ErrorBox, Loading, Modal, Section, StatusPill, useAction, useAsync, useAuth } from "../ui";

interface Tasks {
  awaiting_my_action: { id: number; job_title: string; job_code: string; status: string; grade: string; division: string; waiting_since: string; created_by: string }[];
  my_drafts: { id: number; job_title: string; job_code: string; updated_at: string }[];
  open_change_requests: number;
}

export default function Approvals() {
  const { user } = useAuth();
  const tasks = useAsync(() => get<Tasks>("/api/tasks"));
  const canTriage = atLeast(user.role, "hr");
  const requests = useAsync(() => (canTriage ? get<ChangeRequest[]>("/api/change-requests", { status: "open" }) : Promise.resolve([])), [canTriage]);
  const [resolving, setResolving] = useState<ChangeRequest | null>(null);
  if (tasks.loading && !tasks.data) return <Loading />;
  if (tasks.error) return <ErrorBox message={tasks.error} />;
  const t = tasks.data!;
  const age = (d: string) => { const days = Math.floor((Date.now() - new Date(d.endsWith("Z") ? d : d + "Z").getTime()) / 86400000); return days <= 0 ? "today" : `${days} day${days === 1 ? "" : "s"}`; };

  return (
    <div className="space-y-4">
      <div><h1 className="text-xl font-bold">Approvals</h1><p className="text-sm text-ink-muted">Profiles waiting for you, your drafts and suggestions from the organization.</p></div>
      <Section title={`Waiting for your review (${t.awaiting_my_action.length})`}>
        {t.awaiting_my_action.length === 0 ? <Empty title="Nothing is waiting for you">Profiles appear here when they reach a workflow stage you are responsible for.</Empty> : (
          <table className="w-full text-sm"><thead><tr><th className="th pl-0">Profile</th><th className="th">Stage</th><th className="th">Level</th><th className="th">Author</th><th className="th">Waiting</th><th /></tr></thead>
            <tbody>{t.awaiting_my_action.map((p) => (
              <tr key={p.id} className="border-t border-black/5"><td className="td pl-0"><Link className="font-medium hover:underline" to={`/profiles/${p.id}?tab=Workflow`}>{p.job_title}</Link><div className="text-xs text-ink-muted">{p.job_code} · {p.division}</div></td><td className="td"><StatusPill status={p.status} /></td><td className="td">{p.grade || "—"}</td><td className="td text-ink-secondary">{p.created_by}</td><td className="td text-ink-muted">{age(p.waiting_since)}</td><td className="td text-right"><Link className="btn-primary py-0.5" to={`/profiles/${p.id}?tab=Workflow`}>Review</Link></td></tr>
            ))}</tbody></table>
        )}
      </Section>
      {t.my_drafts.length > 0 && (
        <Section title={`My drafts (${t.my_drafts.length})`}>
          <ul className="space-y-1.5">{t.my_drafts.map((d) => <li key={d.id} className="flex items-center justify-between rounded-lg bg-plane px-3 py-2 text-sm"><Link className="font-medium hover:underline" to={`/profiles/${d.id}`}>{d.job_title}</Link><span className="text-xs text-ink-muted">{d.job_code} · edited {fmtDate(d.updated_at)}</span></li>)}</ul>
        </Section>
      )}
      {canTriage && (
        <Section title={`Suggested changes (${requests.data?.length ?? 0} open)`}>
          {(requests.data ?? []).length === 0 ? <Empty title="No open suggestions" /> : (
            <ul className="space-y-2">{(requests.data ?? []).map((r) => (
              <li key={r.id} className="rounded-lg border border-black/10 p-3 text-sm">
                <div className="flex items-center justify-between gap-2"><Link className="font-medium hover:underline" to={`/profiles/${r.profile_id}`}>{r.profile_title}</Link><span className="text-xs text-ink-muted">{r.section || "General"} · {r.requested_by} · {fmtDate(r.created_at)}</span></div>
                <p className="mt-1 whitespace-pre-wrap">{r.proposed_text}</p>{r.rationale && <p className="text-xs text-ink-muted">Why: {r.rationale}</p>}
                <div className="mt-2 flex gap-2"><button className="btn-ghost py-0.5" onClick={() => setResolving(r)}>Resolve…</button><Link className="btn-ghost py-0.5" to={`/profiles/${r.profile_id}/edit`}>Open editor</Link></div>
              </li>))}
            </ul>
          )}
        </Section>
      )}
      {resolving && <ResolveModal r={resolving} onClose={() => setResolving(null)} onDone={() => { setResolving(null); requests.reload(); tasks.reload(); }} />}
    </div>
  );
}

function ResolveModal({ r, onClose, onDone }: { r: ChangeRequest; onClose: () => void; onDone: () => void }) {
  const { busy, run } = useAction();
  const [note, setNote] = useState("");
  const resolve = async (status: string) => { const ok = await run(() => post(`/api/change-requests/${r.id}/resolve`, { status, note }), `Marked ${status}`); if (ok) onDone(); };
  return (
    <Modal title="Resolve suggestion" onClose={onClose}>
      <p className="mb-2 whitespace-pre-wrap rounded-lg bg-plane p-3 text-sm">{r.proposed_text}</p>
      <label className="label" htmlFor="res-note">Note to the requester</label>
      <textarea id="res-note" className="input" rows={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Explain what you decided and why" />
      <div className="mt-3 flex justify-end gap-2"><button className="btn-danger" disabled={busy} onClick={() => resolve("rejected")}>Decline</button><button className="btn-primary" disabled={busy} onClick={() => resolve("accepted")}>Accept</button></div>
    </Modal>
  );
}
