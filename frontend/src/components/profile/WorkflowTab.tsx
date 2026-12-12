/** Approval workflow, quality gate, change requests and the activity trail. */
import { useState } from "react";
import { fmtDateTime, get, post, roleLabel } from "../../api";
import { ChangeRequest, ProfileDetail, WorkflowEvent } from "../../types";
import { Empty, ErrorBox, Field, Modal, Section, StatusPill, useAction, useAsync, useTaxonomy } from "../../ui";

interface Options { status: string; actions: { action: string; target: string; needs_signature: boolean }[]; final_approval_role?: string; final_approval_strict?: boolean }
interface Gate { blocking: string[]; warnings: string[]; ok: boolean }

const LABEL: Record<string, string> = { submit: "Submit for approval", approve: "Approve", return: "Return for changes", reject: "Reject", withdraw: "Withdraw from review", archive: "Archive", restore: "Restore", force_publish: "Publish immediately (final approver)" };
const NEEDS_COMMENT = new Set(["reject", "return", "force_publish"]);

export function WorkflowTab({ p, events, onChanged, reloadEvents }: { p: ProfileDetail; events: WorkflowEvent[]; onChanged: () => void; reloadEvents: () => void }) {
  const { tax } = useTaxonomy();
  const options = useAsync(() => get<Options>(`/api/profiles/${p.id}/workflow/options`), [p.id, p.status]);
  const gate = useAsync(() => get<Gate>(`/api/profiles/${p.id}/validate`), [p.id, p.version]);
  const requests = useAsync(() => get<ChangeRequest[]>(`/api/profiles/${p.id}/change-requests`), [p.id]);
  const { busy, run } = useAction();
  const [comment, setComment] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [suggest, setSuggest] = useState(false);

  const stages = tax?.workflow_stages.filter((s) => s.enabled) ?? [];
  const chain = ["Draft", ...stages.map((s) => s.name), "Published"];
  const currentIdx = chain.indexOf(p.status);

  async function act(action: string, needsSig: boolean) {
    setError("");
    if (NEEDS_COMMENT.has(action) && !comment.trim()) return setError("Please write a comment explaining this action.");
    const r = await run(() => post(`/api/profiles/${p.id}/workflow`, { action, comment, password, expected_status: p.status }), action === "approve" && needsSig ? "Signed and published" : "Done");
    if (r) { setComment(""); setPassword(""); onChanged(); reloadEvents(); options.reload(); }
    else { onChanged(); options.reload(); } // a failed action may mean someone else already acted: show the current state
  }
  async function addComment() {
    if (!comment.trim()) return;
    const r = await run(() => post(`/api/profiles/${p.id}/workflow`, { action: "comment", comment }), "Comment added");
    if (r) { setComment(""); reloadEvents(); }
  }
  const acts = options.data?.actions ?? [];
  const signing = acts.some((a) => a.needs_signature);

  return (
    <div>
      <Section title="Approval workflow">
        <ol className="mb-4 flex flex-wrap items-center gap-1 text-xs" aria-label="Workflow stages">
          {chain.map((s, i) => (
            <li key={s} className="flex items-center gap-1">
              <span className={`rounded-full px-2.5 py-1 ${i === currentIdx ? "bg-brand font-semibold text-brand-ink" : i < currentIdx ? "bg-green-100 text-green-900" : "bg-plane text-ink-muted"}`}>{s}</span>
              {i < chain.length - 1 && <span className="text-ink-muted">›</span>}
            </li>
          ))}
          {p.status === "Archived" && <li className="ml-2"><StatusPill status="Archived" /></li>}
        </ol>

        {p.status === "Draft" && gate.data && (gate.data.blocking.length > 0 || gate.data.warnings.length > 0) && (
          <div className="mb-4 rounded-xl border border-black/10 p-3 text-sm">
            <div className="mb-1 font-semibold">Readiness check</div>
            {gate.data.blocking.map((b) => <div key={b} className="text-status-critical">✗ {b}</div>)}
            {gate.data.warnings.map((w) => <div key={w} className="text-amber-700">⚠ {w}</div>)}
            {gate.data.blocking.length === 0 && <div className="text-green-800">✓ Ready to submit</div>}
          </div>
        )}

        {options.data?.final_approval_role && <p className="mb-3 rounded-lg bg-plane p-2 text-xs text-ink-secondary">Final approval (publishing) is given by the <b>{roleLabel(options.data.final_approval_role)}</b>{options.data.final_approval_strict !== false && " only"}. Until then the changes stay in review.</p>}
        {acts.length === 0 ? <p className="text-sm text-ink-muted">You have no workflow actions available for this profile at “{p.status}”.</p> : (
          <div>
            <Field label="Comment" hint="Required when returning to draft or publishing immediately."><textarea className="input" rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Add context for the next reviewer or the author" /></Field>
            {signing && <Field label="Digital signature — re-enter your password" hint="Your signature records who approved, when, and a fingerprint of the exact content approved."><input type="password" className="input max-w-sm" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>}
            <div className="flex flex-wrap gap-2">
              {acts.map((a) => <button key={a.action} className={a.action === "reject" || a.action === "return" ? "btn-danger" : a.action === "approve" || a.action === "submit" || a.action === "force_publish" ? "btn-primary" : "btn-ghost"} disabled={busy || (a.action === "submit" && gate.data?.ok === false)} onClick={() => act(a.action, a.needs_signature)} title={`→ ${a.target}`}>{LABEL[a.action] ?? a.action}{a.needs_signature && " ✍️"}</button>)}
              <button className="btn-ghost" disabled={busy || !comment.trim()} onClick={addComment}>Comment only</button>
            </div>
            <div className="mt-2"><ErrorBox message={error} /></div>
          </div>
        )}
        {acts.length === 0 && <div className="mt-3"><Field label="Comment"><div className="flex gap-2"><input className="input" value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Add a comment to the activity trail" /><button className="btn-ghost" disabled={busy || !comment.trim()} onClick={addComment}>Comment</button></div></Field></div>}
      </Section>

      <Section title="Change requests" actions={<button className="btn-ghost" onClick={() => setSuggest(true)}>Suggest a change</button>}>
        {(requests.data ?? []).length === 0 ? <Empty title="No suggestions for this profile">Anyone can propose a change; HR reviews it.</Empty> : (
          <ul className="space-y-2">{(requests.data ?? []).map((r) => (
            <li key={r.id} className="rounded-lg border border-black/10 p-3 text-sm">
              <div className="flex items-center justify-between"><span className="font-medium">{r.section || "General"} · by {r.requested_by}</span><span className={`rounded-full px-2 py-0.5 text-xs ${r.status === "open" ? "bg-amber-100 text-amber-900" : r.status === "accepted" ? "bg-green-100 text-green-900" : "bg-gray-200 text-gray-700"}`}>{r.status}</span></div>
              <p className="mt-1 whitespace-pre-wrap">{r.proposed_text}</p>{r.rationale && <p className="text-xs text-ink-muted">Why: {r.rationale}</p>}{r.resolution_note && <p className="text-xs text-ink-secondary">Resolution: {r.resolution_note}</p>}
            </li>))}
          </ul>
        )}
      </Section>

      <Section title="Activity trail">
        {events.length === 0 ? <p className="text-sm text-ink-muted">No activity yet.</p> : (
          <ul className="space-y-2">{events.map((e) => (
            <li key={e.id} className="rounded-lg border border-black/5 p-3 text-sm">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium">{e.event_type === "comment" ? "💬 Comment" : e.signature ? "✍️ Signed" : e.event_type === "edit" ? "✏️ Edit" : "→ Transition"}{e.to_state && <span className="text-ink-secondary"> {e.from_state || "•"} → {e.to_state}</span>}</span>
                <span className="text-xs text-ink-muted">{fmtDateTime(e.created_at)}</span>
              </div>
              <div className="text-xs text-ink-muted">{e.actor}{e.actor_role && ` (${e.actor_role})`}{e.signature && <> · fingerprint <span className="font-mono">{e.signature.slice(0, 16)}…</span></>}</div>
              {e.comment && <div className="mt-1 text-ink-secondary">{e.comment}</div>}
            </li>))}
          </ul>
        )}
      </Section>
      {suggest && <SuggestModal p={p} onClose={() => setSuggest(false)} onDone={() => { setSuggest(false); requests.reload(); }} />}
    </div>
  );
}

function SuggestModal({ p, onClose, onDone }: { p: ProfileDetail; onClose: () => void; onDone: () => void }) {
  const { busy, run } = useAction();
  const [section, setSection] = useState("");
  const [text, setText] = useState("");
  const [why, setWhy] = useState("");
  return (
    <Modal title={`Suggest a change to “${p.job_title}”`} onClose={onClose}>
      <Field label="Section"><select className="input" value={section} onChange={(e) => setSection(e.target.value)}><option value="">General</option>{["Mission", "Responsibilities", "Competencies", "Qualifications", "KPIs", "Grade / level", "Reporting line", "Working conditions"].map((s) => <option key={s}>{s}</option>)}</select></Field>
      <Field label="What should change?"><textarea className="input" rows={4} value={text} onChange={(e) => setText(e.target.value)} /></Field>
      <Field label="Why? (optional)"><textarea className="input" rows={2} value={why} onChange={(e) => setWhy(e.target.value)} /></Field>
      <div className="flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy || !text.trim()} onClick={async () => { const r = await run(() => post(`/api/profiles/${p.id}/change-requests`, { section, proposed_text: text, rationale: why }), "Suggestion sent to HR"); if (r) onDone(); }}>Send</button></div>
    </Modal>
  );
}
