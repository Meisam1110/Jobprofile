/** AI assistant scoped to one profile: quick analyses and a chat. */
import { useState } from "react";
import { post } from "../../api";
import { AIResult, ProfileDetail } from "../../types";
import { ResultView, Section, useAction } from "../../ui";

const QUICK: [string, string][] = [
  ["executive_summary", "Executive summary"], ["recommend_competencies", "Recommend competencies"], ["find_missing_skills", "Find missing skills"],
  ["recommend_kpis", "Recommend KPIs"], ["estimate_grade", "Estimate grade"], ["suggest_career_path", "Suggest career path"], ["suggest_learning", "Suggest learning"],
  ["future_skills", "Future skills"], ["benchmark", "Benchmark vs internal roles"], ["industry_benchmark", "Benchmark vs industry"], ["find_successors", "Find internal successors"], ["capability_gap", "Capability gap"],
];

interface Turn { role: "user" | "ai"; label?: string; result?: AIResult; text?: string }

export function AITab({ p }: { p: ProfileDetail }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const { busy, run } = useAction();
  async function ask(task: string, label: string, q?: string) {
    setTurns((t) => [...t, { role: "user", text: label }]);
    const r = await run(() => post<AIResult>("/api/ai", { task, profile_id: p.id, question: q }));
    if (r) setTurns((t) => [...t, { role: "ai", result: r }]);
  }
  return (
    <Section title="AI assistant">
      <div className="mb-3 flex flex-wrap gap-2">{QUICK.map(([task, label]) => <button key={task} className="btn-ghost" disabled={busy} onClick={() => ask(task, label)}>{label}</button>)}</div>
      <div className="mb-3 max-h-[28rem] space-y-2 overflow-auto rounded-xl bg-plane p-3" aria-live="polite">
        {turns.length === 0 && <p className="p-3 text-sm text-ink-muted">Ask about this role — “What competencies should it have?”, “What career path follows it?”, “What employees match this profile?”</p>}
        {turns.map((t, i) => t.role === "user" ? (
          <div key={i} className="ml-auto w-fit max-w-[85%] rounded-xl bg-brand-ink px-3 py-2 text-sm text-white">{t.text}</div>
        ) : (
          <div key={i} className="max-w-[92%] rounded-xl bg-white p-3 shadow-sm">
            <div className="mb-1 text-[10px] uppercase tracking-wide text-ink-muted">{t.result!.provider === "anthropic" ? "Claude" : "Library analysis"}</div>
            {t.result!.warning && <div className="mb-2 rounded bg-amber-50 px-2 py-1 text-xs text-amber-900">{t.result!.warning}</div>}
            <ResultView value={t.result!.result} />
          </div>
        ))}
        {busy && <div className="text-sm text-ink-muted">Thinking…</div>}
      </div>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (question.trim()) { ask("chat", question.trim(), question.trim()); setQuestion(""); } }}>
        <input className="input" placeholder="Chat with this job profile…" value={question} onChange={(e) => setQuestion(e.target.value)} aria-label="Ask a question about this profile" />
        <button className="btn-brand" disabled={busy} type="submit">Ask</button>
      </form>
    </Section>
  );
}
