import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { get } from "../api";
import { Empty, ErrorBox, ProfilePicker, Section, useAsync } from "../ui";

interface Result {
  a: { id: number; job_title: string }; b: { id: number; job_title: string };
  fields: Record<string, { a: unknown; b: unknown; different: boolean }>;
  competencies: { only_a: string[]; only_b: string[]; shared: { name: string; a_level: string; b_level: string; different: boolean }[] };
  skills: { only_a: string[]; only_b: string[]; shared: { name: string; a_level: number; b_level: number; different: boolean }[] };
  responsibilities: { a: string[]; b: string[] }; kpis: { only_a: string[]; only_b: string[]; shared: string[] };
  qualifications: { a: { type: string; text: string }[]; b: { type: string; text: string }[] };
}
const LABELS: Record<string, string> = { job_title: "Job title", job_code: "Job code", grade: "Level / grade", location: "Location", reports_to: "Reports to", direct_reports: "Subordinates", mission: "Mission", context: "Context", authorities_text: "Authorities", education_text: "Education", experience_text: "Experience", trainings_text: "Trainings", working_conditions: "Working conditions", performance_standards: "Performance standards", status: "Status" };
const show = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : String(v));

export default function Compare() {
  const [params, setParams] = useSearchParams();
  const a = params.get("a") ?? "", b = params.get("b") ?? "";
  const [showSame, setShowSame] = useState(false);
  const result = useAsync(() => (a && b ? get<Result>("/api/compare", { a, b }) : Promise.resolve(null)), [a, b]);
  const names = useAsync(async () => ({ a: a ? (await get<{ job_title: string }>(`/api/profiles/${a}`)).job_title : "", b: b ? (await get<{ job_title: string }>(`/api/profiles/${b}`)).job_title : "" }), [a, b]);
  const pick = (key: "a" | "b") => (p: { id: number }) => { const n = new URLSearchParams(params); n.set(key, String(p.id)); setParams(n); };
  const r = result.data;

  function downloadCsv() {
    if (!r) return;
    const rows: string[][] = [["Section", "Item", r.a.job_title, r.b.job_title]];
    Object.entries(r.fields).filter(([, v]) => v.different).forEach(([k, v]) => rows.push(["Field", LABELS[k] ?? k, show(v.a), show(v.b)]));
    r.competencies.only_a.forEach((c) => rows.push(["Competency", c, "required", "—"])); r.competencies.only_b.forEach((c) => rows.push(["Competency", c, "—", "required"]));
    r.competencies.shared.filter((c) => c.different).forEach((c) => rows.push(["Competency level", c.name, c.a_level, c.b_level]));
    r.skills.only_a.forEach((c) => rows.push(["Skill", c, "yes", "—"])); r.skills.only_b.forEach((c) => rows.push(["Skill", c, "—", "yes"]));
    r.kpis.only_a.forEach((c) => rows.push(["KPI", c, "yes", "—"])); r.kpis.only_b.forEach((c) => rows.push(["KPI", c, "—", "yes"]));
    const csv = rows.map((row) => row.map((c) => `"${String(c).replaceAll('"', '""')}"`).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a"); link.href = url; link.download = "profile-comparison.csv"; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div><h1 className="text-xl font-bold">Compare profiles</h1><p className="text-sm text-ink-muted">Put two roles side by side; differences are highlighted.</p></div>
        {r && <div className="no-print flex gap-2"><button className="btn-ghost" onClick={downloadCsv}>Download differences (CSV)</button><button className="btn-ghost" onClick={() => window.print()}>Print / save as PDF</button></div>}
      </div>
      <div className="card no-print flex flex-wrap items-end gap-4 p-4">
        <div className="min-w-64 flex-1"><ProfilePicker label="Profile A" selectedLabel={names.data?.a} onPick={pick("a")} /></div>
        <div className="min-w-64 flex-1"><ProfilePicker label="Profile B" selectedLabel={names.data?.b} onPick={pick("b")} /></div>
        <label className="flex items-center gap-2 pb-2 text-sm text-ink-secondary"><input type="checkbox" checked={showSame} onChange={(e) => setShowSame(e.target.checked)} /> Show identical fields</label>
      </div>
      <ErrorBox message={result.error} />
      {!r && !result.error && <Empty title="Select two profiles to compare" />}
      {r && (
        <>
          <div className="card overflow-hidden">
            <table className="w-full text-sm">
              <thead className="bg-plane"><tr><th className="th w-44">Field</th><th className="th"><Link className="hover:underline" to={`/profiles/${r.a.id}`}>{r.a.job_title}</Link></th><th className="th"><Link className="hover:underline" to={`/profiles/${r.b.id}`}>{r.b.job_title}</Link></th></tr></thead>
              <tbody>{Object.entries(r.fields).filter(([, v]) => showSame || v.different).map(([k, v]) => (
                <tr key={k} className={`border-t border-black/5 ${v.different ? "bg-amber-50/60" : ""}`}><td className="td font-medium">{LABELS[k] ?? k}{v.different && <span className="ml-1 text-xs text-amber-700">≠</span>}</td><td className="td whitespace-pre-wrap text-ink-secondary">{show(v.a).slice(0, 700)}</td><td className="td whitespace-pre-wrap text-ink-secondary">{show(v.b).slice(0, 700)}</td></tr>
              ))}</tbody>
            </table>
            {Object.values(r.fields).every((v) => !v.different) && !showSame && <p className="p-4 text-sm text-ink-muted">No field differences.</p>}
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <ListCard title={`Competencies only in ${r.a.job_title}`} items={r.competencies.only_a} tone="bg-blue-50" />
            <div className="card p-4"><h3 className="mb-2 text-sm font-bold">Shared competencies ({r.competencies.shared.length})</h3><ul className="max-h-72 space-y-1 overflow-auto text-sm">{r.competencies.shared.map((c) => <li key={c.name} className={`flex justify-between gap-2 rounded px-2 py-1 ${c.different ? "bg-amber-50" : ""}`}><span>{c.name}</span><span className="whitespace-nowrap text-xs text-ink-muted">{c.a_level || "—"} / {c.b_level || "—"}</span></li>)}{r.competencies.shared.length === 0 && <li className="text-ink-muted">None</li>}</ul></div>
            <ListCard title={`Competencies only in ${r.b.job_title}`} items={r.competencies.only_b} tone="bg-emerald-50" />
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <ListCard title="Skills only in A" items={r.skills.only_a} tone="bg-blue-50" />
            <ListCard title="Shared KPIs" items={r.kpis.shared} tone="bg-plane" />
            <ListCard title="Skills only in B" items={r.skills.only_b} tone="bg-emerald-50" />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Section title={`Responsibilities — ${r.a.job_title} (${r.responsibilities.a.length})`}><ul className="max-h-80 list-disc space-y-1 overflow-auto pl-4 text-sm text-ink-secondary">{r.responsibilities.a.map((t, i) => <li key={i}>{t}</li>)}</ul></Section>
            <Section title={`Responsibilities — ${r.b.job_title} (${r.responsibilities.b.length})`}><ul className="max-h-80 list-disc space-y-1 overflow-auto pl-4 text-sm text-ink-secondary">{r.responsibilities.b.map((t, i) => <li key={i}>{t}</li>)}</ul></Section>
          </div>
        </>
      )}
    </div>
  );
}

function ListCard({ title, items, tone }: { title: string; items: string[]; tone: string }) {
  return <div className="card p-4"><h3 className="mb-2 text-sm font-bold">{title} ({items.length})</h3><ul className="max-h-72 space-y-1 overflow-auto text-sm">{items.map((c) => <li key={c} className={`rounded px-2 py-1 ${tone}`}>{c}</li>)}{items.length === 0 && <li className="text-ink-muted">None</li>}</ul></div>;
}
