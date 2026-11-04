import { useState } from "react";
import { Link } from "react-router-dom";
import { get, put } from "../api";
import { GapAnalysis } from "../types";
import { CoverageBar, Empty, ErrorBox, Level, Loading, ProfilePicker, Section, useAction, useAsync } from "../ui";

interface Brief { id: number; job_title: string; grade: string }
interface Career {
  linked: boolean;
  employee?: { id: number; full_name: string; job_title: string; skills: { name: string; level: number }[] };
  current_profile?: Brief | null; aspiration?: Brief | null; gap_current?: GapAnalysis | null; gap_aspiration?: GapAnalysis | null;
  next_roles?: (Brief & { path_type: string; readiness_level: string; promotion_criteria: string; coverage: number | null; gap_count: number })[];
}

function GapTable({ gap }: { gap: GapAnalysis }) {
  if (!gap.has_requirements) return <p className="text-sm text-ink-muted">This role has no required skills or competencies defined yet.</p>;
  return (
    <div>
      <div className="mb-2"><CoverageBar value={gap.coverage} /></div>
      {gap.gaps.length === 0 ? <p className="text-sm text-green-800">You meet every requirement. 🎉</p> : (
        <table className="w-full text-sm"><thead><tr><th className="th pl-0">To develop</th><th className="th">Required</th><th className="th">You</th></tr></thead>
          <tbody>{gap.gaps.map((g) => <tr key={g.name} className="border-t border-black/5"><td className="td pl-0">{g.name}</td><td className="td"><Level value={g.required} /></td><td className="td"><Level value={g.current} /></td></tr>)}</tbody></table>
      )}
      {gap.future.length > 0 && <p className="mt-2 text-xs text-ink-muted">Skills that will matter soon: {gap.future.map((f) => f.name).join(", ")}</p>}
    </div>
  );
}

export default function MyCareer() {
  const career = useAsync(() => get<Career>("/api/me/career"));
  const { busy, run } = useAction();
  const [skills, setSkills] = useState<{ name: string; level: number }[] | null>(null);
  const [target, setTarget] = useState<{ id: number; job_title: string } | null>(null);
  const gap = useAsync(() => (target ? get<GapAnalysis>("/api/me/gap", { profile_id: target.id }) : Promise.resolve(null)), [target?.id]);
  if (career.loading && !career.data) return <Loading />;
  if (career.error) return <ErrorBox message={career.error} />;
  const c = career.data!;
  if (!c.linked) return <div className="mx-auto max-w-xl"><Empty title="Your account is not linked to an employee record">Ask HR or an administrator to link your account (Administration → Users) so you can see your role, skill gaps and career options here.</Empty></div>;
  const mySkills = skills ?? c.employee!.skills;

  return (
    <div className="space-y-4">
      <div><h1 className="text-xl font-bold">My career</h1><p className="text-sm text-ink-muted">{c.employee!.full_name} · {c.employee!.job_title}</p></div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Section title="My current role">
          {c.current_profile ? <><Link className="text-base font-semibold hover:underline" to={`/profiles/${c.current_profile.id}`}>{c.current_profile.job_title}</Link><div className="mb-3 text-xs text-ink-muted">Level {c.current_profile.grade || "—"}</div>{c.gap_current && <GapTable gap={c.gap_current} />}</> : <p className="text-sm text-ink-muted">No job profile is assigned to you yet.</p>}
        </Section>
        <Section title="My aspiration">
          <ProfilePicker label="Role I am aiming for" selectedLabel={c.aspiration?.job_title} onPick={async (p) => { await run(() => put("/api/me/aspiration", { profile_id: p.id }), "Aspiration saved"); career.reload(); }} />
          {c.aspiration && <div className="mt-3"><Link className="font-semibold hover:underline" to={`/profiles/${c.aspiration.id}`}>{c.aspiration.job_title}</Link>{c.gap_aspiration && <div className="mt-2"><GapTable gap={c.gap_aspiration} /></div>}</div>}
        </Section>
      </div>

      <Section title="Where I could go next">
        {(c.next_roles ?? []).length === 0 ? <p className="text-sm text-ink-muted">No career steps are defined from your current role yet.</p> : (
          <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">{c.next_roles!.map((r) => (
            <Link key={r.id + r.path_type} to={`/profiles/${r.id}`} className="rounded-xl border border-black/10 p-3 hover:border-series-1">
              <div className="font-medium">{r.job_title}</div><div className="text-xs text-ink-muted">{r.path_type === "lateral" ? "Lateral move" : "Next step"} · Level {r.grade || "—"}{r.readiness_level && ` · ${r.readiness_level}`}</div>
              <div className="mt-2"><CoverageBar value={r.coverage} /></div>{r.promotion_criteria && <p className="mt-1 text-xs text-ink-secondary">{r.promotion_criteria}</p>}
            </Link>))}</div>
        )}
      </Section>

      <Section title="Compare myself with any role"><div className="max-w-md"><ProfilePicker selectedLabel={target?.job_title} onPick={setTarget} /></div>{target && gap.data && <div className="mt-3"><GapTable gap={gap.data} /></div>}</Section>

      <Section title="My skills" actions={skills && <button className="btn-primary" disabled={busy} onClick={async () => { const r = await run(() => put("/api/me/skills", { skills: mySkills }), "Skills saved"); if (r) { setSkills(null); career.reload(); } }}>Save skills</button>}>
        <p className="mb-2 text-xs text-ink-muted">Rate yourself from 1 (awareness) to 5 (mastery). Your manager and HR use this for development planning.</p>
        {mySkills.map((s, i) => <div key={i} className="mb-1.5 flex gap-2"><input className="input" value={s.name} placeholder="Skill" onChange={(e) => setSkills(mySkills.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} aria-label="Skill" /><select className="input w-28" value={s.level} onChange={(e) => setSkills(mySkills.map((x, j) => (j === i ? { ...x, level: Number(e.target.value) } : x)))} aria-label="Level">{[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>Level {n}</option>)}</select><button className="btn-ghost" onClick={() => setSkills(mySkills.filter((_, j) => j !== i))} aria-label="Remove">✕</button></div>)}
        <button className="btn-ghost" onClick={() => setSkills([...mySkills, { name: "", level: 3 }])}>+ Add skill</button>
      </Section>
    </div>
  );
}
