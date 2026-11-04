/** Shown when two people edited the same field at the same time: pick which version to keep. */
import { useState } from "react";
import { Modal } from "../../ui";

export interface Conflict { path: string; base: unknown; theirs: unknown; mine: unknown }
export interface ConflictInfo { message: string; current_version: number; changed_by: string[]; changed_by_names?: string[]; conflicts: Conflict[]; merged: Record<string, unknown> }

/** Human-readable preview of any field value. */
export function preview(v: unknown): string {
  if (v === null || v === undefined || v === "") return "(empty)";
  if (typeof v === "string") return v;
  if (Array.isArray(v)) {
    if (v.length === 0) return "(empty list)";
    return v.map((x) => (typeof x === "object" && x ? String((x as Record<string, unknown>).text ?? (x as Record<string, unknown>).name ?? (x as Record<string, unknown>).title ?? JSON.stringify(x)) : String(x))).map((t) => `• ${t}`).join("\n");
  }
  if (typeof v === "object") return JSON.stringify(v, null, 1);
  return String(v);
}

export function setPath(obj: Record<string, unknown>, path: string, value: unknown): Record<string, unknown> {
  const keys = path.split(".");
  const root: Record<string, unknown> = { ...obj };
  let cur = root;
  keys.slice(0, -1).forEach((k) => {
    cur[k] = { ...((cur[k] as Record<string, unknown>) ?? {}) };
    cur = cur[k] as Record<string, unknown>;
  });
  cur[keys[keys.length - 1]] = value;
  return root;
}

export function ConflictDialog({ info, onResolve, onClose }: { info: ConflictInfo; onResolve: (merged: Record<string, unknown>) => void; onClose: () => void }) {
  const [choice, setChoice] = useState<Record<string, "mine" | "theirs">>({});
  const who = (info.changed_by_names ?? info.changed_by).join(", ") || "A colleague";
  const done = info.conflicts.every((c) => choice[c.path]);
  const apply = () => {
    let merged = info.merged;
    for (const c of info.conflicts) merged = setPath(merged, c.path, choice[c.path] === "mine" ? c.mine : c.theirs);
    onResolve(merged);
  };
  return (
    <Modal title="Someone changed the same fields" onClose={onClose} wide>
      <p className="mb-3 text-sm text-ink-secondary">{who} saved changes while you were editing. Everything you both changed in <b>different</b> places has already been combined. For the {info.conflicts.length === 1 ? "field" : "fields"} below you both changed the same thing — choose which version to keep.</p>
      <div className="space-y-4">
        {info.conflicts.map((c) => (
          <fieldset key={c.path} className="rounded-xl border border-black/10 p-3">
            <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-ink-muted">{c.path.replace(/[._]/g, " ")}</legend>
            <div className="grid gap-3 md:grid-cols-2">
              {(["theirs", "mine"] as const).map((side) => (
                <label key={side} className={`cursor-pointer rounded-lg border p-2 text-sm ${choice[c.path] === side ? "border-brand-ink bg-brand/20" : "border-black/10"}`}>
                  <div className="mb-1 flex items-center gap-2 font-medium"><input type="radio" name={`c-${c.path}`} checked={choice[c.path] === side} onChange={() => setChoice({ ...choice, [c.path]: side })} />{side === "theirs" ? `${who}'s version (saved)` : "Your version"}</div>
                  <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words font-sans text-xs text-ink-secondary">{preview(side === "theirs" ? c.theirs : c.mine)}</pre>
                </label>
              ))}
            </div>
          </fieldset>
        ))}
      </div>
      <div className="mt-4 flex justify-end gap-2"><button className="btn-ghost" onClick={onClose}>Keep editing</button><button className="btn-primary" disabled={!done} onClick={apply}>Apply my choices</button></div>
    </Modal>
  );
}
