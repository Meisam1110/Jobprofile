/** Reusable pieces of the profile editor. */
import { ReactNode } from "react";

export function Rows<T>({ items, onChange, blank, addLabel, render, empty }: {
  items: T[]; onChange: (items: T[]) => void; blank: () => T; addLabel: string; empty?: string;
  render: (item: T, update: (patch: Partial<T>) => void, index: number) => ReactNode;
}) {
  const update = (i: number, patch: Partial<T>) => onChange(items.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  return (
    <div>
      {items.length === 0 && empty && <p className="mb-2 text-sm text-ink-muted">{empty}</p>}
      {items.map((item, i) => (
        <div key={i} className="mb-2 flex items-start gap-2 rounded-lg bg-plane p-2">
          <div className="min-w-0 flex-1">{render(item, (patch) => update(i, patch), i)}</div>
          <div className="flex flex-col gap-1">
            <button type="button" className="btn-ghost px-2 py-0.5" disabled={i === 0} onClick={() => { const n = [...items]; [n[i - 1], n[i]] = [n[i], n[i - 1]]; onChange(n); }} aria-label="Move up">↑</button>
            <button type="button" className="btn-ghost px-2 py-0.5" onClick={() => onChange(items.filter((_, j) => j !== i))} aria-label="Remove">✕</button>
          </div>
        </div>
      ))}
      <button type="button" className="btn-ghost" onClick={() => onChange([...items, blank()])}>+ {addLabel}</button>
    </div>
  );
}

export function Total({ label, value, target = 100 }: { label: string; value: number; target?: number }) {
  const ok = Math.abs(value - target) <= 1;
  return <span className={`text-xs ${ok ? "text-green-800" : "text-amber-700"}`}>{label}: {value}% {ok ? "✓" : `(should be ${target}%)`}</span>;
}

export function SectionCard({ id, title, hint, actions, children }: { id: string; title: string; hint?: string; actions?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} className="card mb-4 scroll-mt-20 p-4">
      <div className="mb-3 flex items-start justify-between gap-2">
        <div><h2 className="text-sm font-bold">{title}</h2>{hint && <p className="text-xs text-ink-muted">{hint}</p>}</div>
        {actions && <div className="flex gap-2">{actions}</div>}
      </div>
      {children}
    </section>
  );
}
