import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { get, post } from "../api";
import { AIResult } from "../types";
import { ErrorBox, ResultView, useAction, useAsync, useAuth } from "../ui";

const TASKS: { id: string; label: string; needs: "title" | "text"; blurb: string; draft?: boolean }[] = [
  { id: "generate_profile", label: "Generate a profile", needs: "title", blurb: "Draft a complete profile from a job title, grounded in your library", draft: true },
  { id: "convert_jd", label: "Convert an existing JD", needs: "text", blurb: "Paste any job description and restructure it into the profile template", draft: true },
  { id: "recommend_competencies", label: "Recommend competencies", needs: "title", blurb: "Technical and behavioral competencies used by similar roles" },
  { id: "recommend_kpis", label: "Recommend KPIs", needs: "title", blurb: "KPIs with types, weights and measurement methods" },
  { id: "recommend_responsibilities", label: "Recommend responsibilities", needs: "title", blurb: "Responsibility statements used by similar roles" },
  { id: "recommend_qualifications", label: "Recommend qualifications", needs: "title", blurb: "Education, experience and certifications" },
  { id: "estimate_grade", label: "Estimate grade", needs: "title", blurb: "Grade estimate with evidence from graded profiles" },
  { id: "future_skills", label: "Predict future skills", needs: "title", blurb: "Skills the role will need in the next 3–5 years" },
  { id: "industry_benchmark", label: "Benchmark against industry", needs: "title", blurb: "Typical scope, level and title variants (needs the Claude API)" },
  { id: "improve_writing", label: "Improve writing", needs: "text", blurb: "Clearer, more professional wording" },
  { id: "translate", label: "Translate", needs: "text", blurb: "Translate profile text into another language (needs the Claude API)" },
  { id: "find_similar", label: "Find similar profiles", needs: "title", blurb: "Semantic search across the whole library" },
];

export default function Assistant() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [task, setTask] = useState(TASKS[0]);
  const [input, setInput] = useState("");
  const [lang, setLang] = useState("Persian (Farsi)");
  const [result, setResult] = useState<AIResult | null>(null);
  const { busy, run } = useAction();
  const info = useAsync(() => get<{ generative_provider_configured: boolean }>("/api/ai/tasks"));
  const configured = info.data?.generative_provider_configured;

  async function runTask() {
    if (!input.trim()) return;
    setResult(null);
    const body: Record<string, string> = { task: task.id };
    if (task.needs === "title") body.job_title = input.trim(); else body.text = input.trim();
    if (task.id === "translate") body.target_language = lang;
    const r = await run(() => post<AIResult>("/api/ai", body));
    if (r) setResult(r);
  }
  const canCreate = user.role === "hr" || user.role === "admin";

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold">AI Assistant</h1>
        <p className="text-sm text-ink-muted">
          {configured ? "Answers come from Claude, grounded in your own profile library." : "Running in library mode: suggestions are mined from your own profiles. Set JPMS_ANTHROPIC_API_KEY on the server for generative drafting, rewriting and translation."}
        </p>
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-1.5">{TASKS.map((t) => (
          <button key={t.id} className={`block w-full rounded-xl border p-3 text-left text-sm transition-colors ${task.id === t.id ? "border-brand-ink bg-white shadow-sm" : "border-black/10 bg-white/60 hover:bg-white"}`} onClick={() => { setTask(t); setResult(null); }}>
            <div className="font-semibold">{t.label}</div><div className="text-xs text-ink-muted">{t.blurb}</div>
          </button>))}
        </div>
        <div className="lg:col-span-2">
          <div className="card p-4">
            <label className="label" htmlFor="ai-input">{task.needs === "title" ? "Job title" : "Paste text"}</label>
            {task.needs === "title" ? <input id="ai-input" className="input" placeholder="e.g. Senior Network Planning Specialist" value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => e.key === "Enter" && runTask()} />
              : <textarea id="ai-input" className="input" rows={8} placeholder="Paste the job description or profile text here…" value={input} onChange={(e) => setInput(e.target.value)} />}
            {task.id === "translate" && <div className="mt-2"><label className="label" htmlFor="ai-lang">Target language</label><input id="ai-lang" className="input max-w-xs" value={lang} onChange={(e) => setLang(e.target.value)} /></div>}
            <button className="btn-brand mt-3" disabled={busy || !input.trim()} onClick={runTask}>{busy ? "Working…" : `Run: ${task.label}`}</button>
          </div>
          {result && (
            <div className="card mt-4 p-4">
              <div className="mb-2 flex items-center justify-between"><h2 className="text-sm font-bold">Result</h2><span className="rounded bg-plane px-2 py-0.5 text-xs text-ink-muted">{result.provider === "anthropic" ? "Claude" : "Library analysis"}</span></div>
              {result.warning && <div className="mb-2"><ErrorBox message={result.warning} /></div>}
              <ResultView value={result.result} />
              {task.draft && canCreate && typeof result.result === "object" && result.result && (
                <div className="mt-4 border-t border-black/5 pt-3"><button className="btn-primary" onClick={() => navigate("/profiles/new", { state: { draft: { ...(result.result as object), job_title: (result.result as { job_title?: string }).job_title || input.trim().slice(0, 120) } } })}>Open in the editor →</button></div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
