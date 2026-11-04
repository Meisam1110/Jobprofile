"""AI assistant service.

Two providers behind one interface:
  * "anthropic"  — when JPMS_ANTHROPIC_API_KEY is set, tasks are answered by the
    Claude API, grounded with the most similar profiles from the library.
  * "heuristic"  — offline fallback that mines the library (similar profiles,
    competency co-occurrence, grade k-NN, employee skill matching) so the AI
    features still return evidence-based output without a key. An empty library
    simply yields sparse suggestions.
"""
from __future__ import annotations

import json
import re
from collections import Counter

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from . import talent
from .similarity import INDEX, estimate_grade

TASKS = [
    "generate_profile", "convert_jd", "improve_writing", "recommend_competencies", "recommend_kpis",
    "recommend_responsibilities", "recommend_qualifications", "estimate_grade", "suggest_career_path",
    "suggest_learning", "find_missing_skills", "find_similar", "benchmark", "industry_benchmark",
    "executive_summary", "translate", "chat", "find_successors", "match_employees", "future_skills",
    "capability_gap",
]


def anthropic_available() -> bool:
    return bool(settings.anthropic_api_key)


def profile_brief(profile: models.JobProfile, max_len: int = 1800) -> str:
    comps = ", ".join(pc.competency.name for pc in profile.profile_competencies[:25] if pc.competency)
    parts = [
        f"Title: {profile.job_title}",
        f"Grade/Level: {profile.grade.code if profile.grade else profile.org_level}",
        f"Division: {profile.division.name if profile.division else ''}",
        f"Location: {profile.location}",
        f"Reports to: {profile.reports_to}",
        f"Mission: {profile.mission[:400]}",
        f"Responsibilities: {(profile.responsibilities_text or '; '.join(r.text for r in profile.responsibilities))[:600]}",
        f"Education: {profile.education_text[:200]}",
        f"Experience: {profile.experience_text[:200]}",
        f"Competencies: {comps}",
    ]
    return "\n".join(p for p in parts if p.split(": ", 1)[-1])[:max_len]


def call_anthropic(system: str, user: str, max_tokens: int = 2500) -> str:
    response = httpx.post(
        f"{settings.anthropic_base_url}/v1/messages",
        headers={"x-api-key": settings.anthropic_api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": settings.anthropic_model, "max_tokens": max_tokens, "system": system,
              "messages": [{"role": "user", "content": user}]},
        timeout=90,
    )
    response.raise_for_status()
    return "".join(block.get("text", "") for block in response.json().get("content", []))


def _system_prompt(db: Session) -> str:
    grades = ", ".join(g.code for g in db.query(models.Grade).order_by(models.Grade.rank))
    behavioral = [n for (n,) in db.query(models.Competency.name).filter_by(comp_type="Behavioral").limit(8)]
    return (
        "You are the AI assistant inside an enterprise Job Profile Management System. "
        "Job profiles follow this template: Mission, Context, Roles & Responsibilities, Collaboration "
        "(Direct Reports / Matrix Reports / Key Customers / Key Suppliers), Authorities, Education, Experience, "
        "Technical Competencies (name, type, level Basic/Intermediate/Advanced/Expert), Behavioral Competencies, "
        "Trainings, General Working Condition, Performance Standards. "
        f"Grades in use: {grades}. "
        + (f"Behavioral values in use: {', '.join(behavioral)}. " if behavioral else "")
        + "Ground answers in the reference profiles provided, use the organization's own terminology, be concise."
    )


PROFILE_JSON = (
    'Return ONLY JSON with keys: job_title, mission, context, responsibilities (array of {"text"}), '
    'collaboration_text, authorities_text, education_text, experience_text, '
    'competencies (array of {"name","comp_type","category","required_level"}), '
    'kpis (array of {"name","kpi_type","weight"}), qualifications (array of {"qual_type","text"}), '
    'trainings_text, working_conditions, performance_standards, grade_code.'
)


def _similar(db: Session, *, profile_id: int | None, text: str | None, top: int = 6):
    return [(db.get(models.JobProfile, pid), score) for pid, score in INDEX.similar(db, profile_id=profile_id, text=text, top=top)]


def run_task(db: Session, task: str, *, profile: models.JobProfile | None, job_title: str | None,
             text: str | None, question: str | None, target_language: str | None) -> tuple[str, object, str | None]:
    """Dispatch an AI task. Returns (provider, result, warning)."""
    neighbors = _similar(db, profile_id=profile.id if profile else None,
                         text=None if profile else f"{job_title or ''} {text or ''}", top=6)
    warning = None
    if anthropic_available() and task not in {"find_successors", "match_employees", "capability_gap", "find_similar"}:
        try:
            reference = "\n\n---\n".join(profile_brief(p, 900) for p, _ in neighbors if p)
            return "anthropic", _run_anthropic(db, task, profile, job_title, text, question, target_language, reference), None
        except Exception as exc:
            warning = f"The Claude API call failed ({type(exc).__name__}); showing library-based results instead."
    return "heuristic", _run_heuristic(db, task, profile, job_title, text, question, target_language, neighbors), warning


def _parse_json(raw: str):
    stripped = raw.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.S)
    if fence:
        stripped = fence.group(1).strip()
    start = min([i for i in (stripped.find("{"), stripped.find("[")) if i >= 0], default=-1)
    if start >= 0:
        try:
            return json.loads(stripped[start:])
        except json.JSONDecodeError:
            pass
    return raw


def _run_anthropic(db, task, profile, job_title, text, question, target_language, reference):
    briefs = f"Reference profiles from this organization's library:\n{reference}\n\n" if reference else ""
    subject = profile_brief(profile) if profile else (text or job_title or "")
    prompts = {
        "generate_profile": f"{briefs}Draft a complete job profile for: {job_title or text}. {PROFILE_JSON}",
        "convert_jd": f"{briefs}Convert this existing job description into the template. {PROFILE_JSON}\n\n{text}",
        "improve_writing": f"Improve the writing of this job-profile text: clear, active voice, professional HR tone, keep the meaning. Return only the improved text.\n\n{text or subject}",
        "recommend_competencies": f"{briefs}Recommend technical and behavioral competencies for:\n{subject}\nReturn JSON array of {{name, comp_type, category, required_level, importance}}.",
        "recommend_kpis": f"{briefs}Recommend 6-10 KPIs for:\n{subject}\nReturn JSON array of {{name, kpi_type, weight, measurement_method}} with weights summing to 100.",
        "recommend_responsibilities": f"{briefs}Recommend 8-12 responsibility statements for:\n{subject}\nReturn JSON array of strings.",
        "recommend_qualifications": f"{briefs}Recommend qualifications for:\n{subject}\nReturn JSON array of {{qual_type (education|experience|certification|language|software|license|training|preferred), text, mandatory}}.",
        "estimate_grade": f"{briefs}Estimate the grade for:\n{subject}\nReturn JSON {{grade, rationale}}.",
        "suggest_career_path": f"{briefs}Suggest previous roles, next roles and lateral moves for:\n{subject}\nReturn JSON {{previous: [], next: [], lateral: []}}.",
        "suggest_learning": f"{briefs}Suggest mandatory courses, recommended courses and certifications for:\n{subject}\nReturn JSON {{mandatory: [], recommended: [], certifications: []}}.",
        "find_missing_skills": f"{briefs}What skills/competencies are missing or under-specified here compared to similar roles?\n{subject}\nReturn JSON array of {{name, reason}}.",
        "executive_summary": f"Write a five-sentence executive summary of this job profile:\n{subject}",
        "translate": f"Translate this job profile content to {target_language or 'Persian (Farsi)'}. Keep section headings. Return only the translation.\n\n{text or subject}",
        "benchmark": f"{briefs}Benchmark this profile against the internal reference profiles: scope, grade alignment, competency coverage, gaps.\n{subject}",
        "industry_benchmark": f"Benchmark this role against typical industry practice (scope, grade/level, competencies, typical title variants, market pay-band positioning in general terms):\n{subject}",
        "future_skills": f"Predict the skills this role will need in the next 3-5 years and why.\n{subject}\nReturn JSON array of {{name, reason, horizon}}.",
        "chat": f"{briefs}Job profile under discussion:\n{subject}\n\nQuestion: {question}",
    }
    raw = call_anthropic(_system_prompt(db), prompts.get(task) or prompts["chat"])
    return _parse_json(raw) if task not in {"improve_writing", "translate", "executive_summary", "chat", "benchmark", "industry_benchmark"} else raw


# ---------------------------------------------------------------- heuristic
def _top_behavioral(db: Session, n: int = 5) -> list[str]:
    rows = (
        db.query(models.Competency.name, func.count(models.ProfileCompetency.id))
        .join(models.ProfileCompetency, models.ProfileCompetency.competency_id == models.Competency.id)
        .filter(models.Competency.comp_type == "Behavioral")
        .group_by(models.Competency.name).order_by(func.count(models.ProfileCompetency.id).desc()).limit(n).all()
    )
    return [name for name, _ in rows]


def _mine_competencies(neighbors) -> list[dict]:
    counter: Counter = Counter()
    levels: dict[str, Counter] = {}
    cats: dict[str, str] = {}
    for profile, score in neighbors:
        if not profile:
            continue
        for pc in profile.profile_competencies:
            if pc.competency and pc.competency.comp_type != "Behavioral":
                counter[pc.competency.name] += score
                levels.setdefault(pc.competency.name, Counter())[pc.required_level or "Intermediate"] += 1
                cats[pc.competency.name] = pc.competency.category
    return [{"name": n, "comp_type": "Technical", "category": cats.get(n, ""), "required_level": levels[n].most_common(1)[0][0],
             "support": round(w, 2)} for n, w in counter.most_common(15)]


FUTURE_SKILL_RULES = [
    (r"network|transmission|radio|core|telecom|5g|ran", [
        ("Network automation (Python, Ansible, APIs)", "Manual configuration is being replaced by automated, intent-based operations"),
        ("Cloud-native network functions / virtualization", "Networks are moving to virtualized and containerized functions"),
        ("AI-driven network optimization", "Predictive optimization and fault prediction are becoming standard")]),
    (r"financ|account|audit|budget|revenue|treasury", [
        ("Data analytics and visualization", "Finance increasingly relies on self-service analytics"),
        ("Process automation (RPA / workflow tools)", "Routine reconciliation and reporting are being automated"),
        ("AI-assisted forecasting", "Forecasting is shifting to machine-learning-assisted models")]),
    (r"market|sales|customer|brand|commercial|digital", [
        ("Customer analytics and segmentation", "Personalization depends on data-driven insight"),
        ("Digital channel and CX design", "Customer journeys are moving to digital channels"),
        ("Generative AI for content and service", "Content and support workflows are being augmented by generative AI")]),
    (r"hr|human|talent|recruit|learning|people", [
        ("People analytics", "Workforce decisions are increasingly evidence-based"),
        ("AI-assisted talent processes", "Screening, learning and mobility use AI recommendations"),
        ("Skills-based workforce planning", "Organizations plan around skills rather than only roles")]),
    (r"secur|risk|compliance|audit", [
        ("Cloud and application security", "Attack surface is shifting to cloud and APIs"),
        ("AI risk and governance", "AI adoption introduces new model and data risks"),
        ("Threat intelligence and automation", "Detection and response are being automated")]),
]
GENERIC_FUTURE_SKILLS = [
    ("Data literacy", "Every role increasingly consumes and produces data"),
    ("Working effectively with AI tools", "AI assistants change how work is planned and executed"),
    ("Adaptability and continuous learning", "Role content is changing faster than formal training cycles"),
]


def _run_heuristic(db: Session, task, profile, job_title, text, question, target_language, neighbors):
    title = (profile.job_title if profile else None) or job_title or "Untitled role"
    top = [{"id": p.id, "title": p.job_title, "grade": p.grade.code if p.grade else "", "similarity": s} for p, s in neighbors if p]
    best = neighbors[0][0] if neighbors and neighbors[0][0] else None

    if task == "recommend_competencies":
        mined = _mine_competencies(neighbors)
        return mined + [{"name": n, "comp_type": "Behavioral", "required_level": "Expected"} for n in _top_behavioral(db)]

    if task == "find_missing_skills":
        mined = _mine_competencies(neighbors)
        have = {pc.competency.name.lower() for pc in profile.profile_competencies if pc.competency} if profile else set()
        return [{"name": m["name"], "reason": f"Present in similar roles (support {m['support']})"} for m in mined if m["name"].lower() not in have][:10]

    if task == "estimate_grade":
        return estimate_grade(db, title, text or "")

    if task in {"generate_profile", "convert_jd"}:
        mined = _mine_competencies(neighbors)
        grade = estimate_grade(db, title, text or "")
        draft = {
            "job_title": title,
            "note": ("Draft assembled from the most similar profiles in your library. Set JPMS_ANTHROPIC_API_KEY for generative drafting."
                     if best else "The library has no comparable profiles yet, so this is an empty skeleton. Add profiles or set JPMS_ANTHROPIC_API_KEY for generative drafting."),
            "based_on": top,
            "mission": best.mission if best else "",
            "context": best.context if best else "",
            "responsibilities": [{"text": r.text} for r in (best.responsibilities if best else [])][:12],
            "education_text": best.education_text if best else "",
            "experience_text": best.experience_text if best else "",
            "competencies": mined + [{"name": n, "comp_type": "Behavioral", "required_level": "Expected"} for n in _top_behavioral(db)],
            "trainings_text": best.trainings_text if best else "",
            "working_conditions": best.working_conditions if best else "",
            "performance_standards": best.performance_standards if best else "",
            "grade_code": grade.get("grade"),
        }
        if task == "convert_jd" and text:
            draft["context"] = draft["context"] or ""
            draft["responsibilities_text"] = text
            from .importer import split_sentences

            draft["responsibilities"] = [{"text": s} for s in split_sentences(text)[:20]] or draft["responsibilities"]
        return draft

    if task == "recommend_responsibilities":
        seen, out = set(), []
        for p, _ in neighbors:
            for r in (p.responsibilities if p else [])[:6]:
                if r.text[:60].lower() not in seen:
                    seen.add(r.text[:60].lower())
                    out.append(r.text)
        return out[:12]

    if task == "recommend_kpis":
        mined: Counter = Counter()
        for p, s in neighbors:
            for k in (p.kpis if p else []):
                mined[(k.name, k.kpi_type, k.measurement_method)] += s
        if mined:
            return [{"name": n, "kpi_type": t, "measurement_method": m} for (n, t, m), _ in mined.most_common(8)]
        return [
            {"name": "Delivery against annual objectives", "kpi_type": "Individual", "weight": 30, "measurement_method": "Performance agreement scoring"},
            {"name": "Quality / accuracy of outputs", "kpi_type": "Individual", "weight": 20, "measurement_method": "Error rate, rework"},
            {"name": "Stakeholder satisfaction", "kpi_type": "Team", "weight": 15, "measurement_method": "Internal survey"},
            {"name": "Process / SLA compliance", "kpi_type": "Department", "weight": 20, "measurement_method": "SLA dashboard"},
            {"name": "Contribution to strategic initiatives", "kpi_type": "Strategic", "weight": 15, "measurement_method": "Milestone completion"},
        ]

    if task == "recommend_qualifications":
        out = []
        if best:
            for q in best.qualifications:
                out.append({"qual_type": q.qual_type, "text": q.text, "mandatory": q.mandatory})
        return out or [{"qual_type": "education", "text": "", "mandatory": True}, {"qual_type": "experience", "text": "", "mandatory": True}]

    if task == "suggest_career_path":
        if not profile:
            return {"previous": [], "next": [], "lateral": top[:3]}
        edges_out = db.query(models.CareerPath).filter_by(from_profile_id=profile.id).all()
        edges_in = db.query(models.CareerPath).filter_by(to_profile_id=profile.id).all()
        return {"previous": [{"id": e.from_profile.id, "title": e.from_profile.job_title} for e in edges_in],
                "next": [{"id": e.to_profile.id, "title": e.to_profile.job_title} for e in edges_out],
                "lateral": top[:3]}

    if task == "suggest_learning":
        source = profile or best
        lines = [t.strip() for t in (source.trainings_text if source else "").split("\n") if t.strip()]
        items = [{"item_type": "mandatory_course", "title": l[:200]} for l in lines[:6]]
        items += [{"item_type": "recommended_course", "title": f"Develop: {g['name']}"} for g in
                  (talent.profile_requirements(source).values() if source else []) if g["level"] >= 4][:4]
        return items

    if task in {"find_similar", "benchmark"}:
        result: dict = {"similar_profiles": top}
        if neighbors:
            grades = Counter(p.grade.code for p, _ in neighbors if p and p.grade)
            result["grade_distribution_of_similar"] = dict(grades)
            if profile:
                result["your_competency_count"] = len(profile.profile_competencies)
                result["similar_avg_competency_count"] = round(sum(len(p.profile_competencies) for p, _ in neighbors if p) / max(len(neighbors), 1), 1)
        return result

    if task == "industry_benchmark":
        return {"note": "Industry benchmarking needs the generative provider (set JPMS_ANTHROPIC_API_KEY).", "internal_reference": top}

    if task == "future_skills":
        corpus = f"{title} {profile.mission if profile else ''}".lower()
        out = [{"name": n, "reason": r, "horizon": "3-5 years"} for pattern, items in FUTURE_SKILL_RULES if re.search(pattern, corpus) for n, r in items]
        return out or [{"name": n, "reason": r, "horizon": "3-5 years"} for n, r in GENERIC_FUTURE_SKILLS]

    if task == "find_successors" and profile:
        return talent.match_employees(db, profile, top=10, exclude_incumbents=True)

    if task == "match_employees" and profile:
        return talent.match_employees(db, profile, top=10)

    if task == "capability_gap" and profile:
        incumbents = db.query(models.Employee).filter_by(profile_id=profile.id, status="active").all()
        gaps: Counter = Counter()
        coverages = []
        for emp in incumbents:
            analysis = talent.gap_analysis(emp, profile)
            if analysis["coverage"] is not None:
                coverages.append(analysis["coverage"])
            for g in analysis["gaps"]:
                gaps[g["name"]] += 1
        return {"incumbents": len(incumbents), "average_coverage": round(sum(coverages) / len(coverages), 1) if coverages else None,
                "most_common_gaps": [{"name": n, "employees": c} for n, c in gaps.most_common(10)]}

    if task == "executive_summary":
        if not profile:
            return f"No stored profile selected; most similar roles: {', '.join(t['title'] for t in top[:3]) or 'none yet'}."
        grade = profile.grade.code if profile.grade else profile.org_level
        return (
            f"{profile.job_title} is a level-{grade or 'unassigned'} role"
            f"{' in ' + profile.division.name if profile.division else ''}"
            f"{' (' + profile.location + ')' if profile.location else ''}, reporting to {profile.reports_to or 'N/A'} "
            f"with {profile.direct_reports} direct subordinates. "
            f"Mission: {(profile.mission or 'not defined')[:220]}. "
            f"The profile defines {len(profile.responsibilities)} responsibilities and {len(profile.profile_competencies)} competencies, "
            f"measured by: {(profile.performance_standards or 'the annual performance agreement')[:120]}. "
            f"Workflow status: {profile.status} (revision {profile.version})."
        )

    if task == "improve_writing":
        src = text or ""
        improved = re.sub(r"[ \t]+", " ", src).strip()
        improved = re.sub(r"\s+([,.;:])", r"\1", improved)
        improved = re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), improved)
        return {"improved": improved, "note": "Basic clean-up only (spacing, punctuation, capitalization). Set JPMS_ANTHROPIC_API_KEY for full rewriting."}

    if task == "translate":
        return {"note": "Translation needs the generative provider (set JPMS_ANTHROPIC_API_KEY). You can also type translations by hand in the Translations tab.", "original": text}

    # chat fallback: keyword answers grounded in the profile
    if profile and question:
        q = question.lower()
        if "employee" in q or "match" in q or "who" in q:
            return talent.match_employees(db, profile, top=8)
        if "competenc" in q:
            return [f"{pc.competency.name} - {pc.required_level}" for pc in profile.profile_competencies if pc.competency] or "No competencies are defined yet."
        if "career" in q or "path" in q or "next" in q:
            return _run_heuristic(db, "suggest_career_path", profile, None, None, None, None, neighbors)
        if "kpi" in q or "performance" in q:
            return profile.performance_standards or "As per performance agreement"
        if "report" in q:
            return {"reports_to": profile.reports_to, "direct_reports": profile.direct_reports, "collaboration": profile.collaboration}
        if "grade" in q or "level" in q:
            return {"grade": profile.grade.code if profile.grade else profile.org_level, "band": profile.band}
        if "similar" in q:
            return top
        return profile_brief(profile)
    return {"similar_profiles": top}
