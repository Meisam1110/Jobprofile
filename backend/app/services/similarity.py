"""Profile similarity, duplicate detection and grade estimation.

Pure-corpus techniques (TF-IDF cosine over title + mission + responsibilities
+ competencies) so recommendations work with no external AI provider.
"""
from __future__ import annotations

import math
import re
import time
from collections import Counter, defaultdict

from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from .. import models

_WORD = re.compile(r"[^\W\d_][\w&/+-]{1,}", re.UNICODE)
STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "are", "all", "per", "etc", "will", "them",
    "their", "from", "into", "such", "have", "has", "been", "ensure", "provide", "support",
    "manage", "other", "related",
}


def tokens(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text or "") if w.lower() not in STOPWORDS and len(w) > 2]


def profile_text(profile: models.JobProfile) -> str:
    comp_names = " ".join(pc.competency.name for pc in profile.profile_competencies if pc.competency)
    return " ".join(
        [
            (profile.job_title or "") + " " + (profile.job_title or ""),  # title weighted x2
            profile.mission or "",
            (profile.responsibilities_text or "")[:1500],
            comp_names,
        ]
    )


class SimilarityIndex:
    """In-memory TF-IDF index, rebuilt lazily and invalidated on writes."""

    def __init__(self):
        self.vectors: dict[int, Counter] = {}
        self.idf: dict[str, float] = {}
        self.titles: dict[int, str] = {}
        self.dirty = True
        self.signature: tuple | None = None
        self.checked_at = 0.0

    @staticmethod
    def _signature(db: Session) -> tuple:
        return db.query(func.count(models.JobProfile.id), func.max(models.JobProfile.updated_at)).one()

    def build(self, db: Session):
        profiles = (
            db.query(models.JobProfile)
            .options(selectinload(models.JobProfile.profile_competencies).joinedload(models.ProfileCompetency.competency))
            .filter(models.JobProfile.is_active.is_(True))
            .all()
        )
        docs = {p.id: Counter(tokens(profile_text(p))) for p in profiles}
        self.titles = {p.id: p.job_title for p in profiles}
        df: Counter = Counter()
        for counter in docs.values():
            df.update(counter.keys())
        n = max(len(docs), 1)
        self.idf = {term: math.log(n / (1 + freq)) + 1 for term, freq in df.items()}
        self.vectors = docs
        self.dirty = False
        self.signature = self._signature(db)
        self.checked_at = time.monotonic()

    def ensure(self, db: Session):
        # With several worker processes a write in another process cannot flip our `dirty` flag, so every few
        # seconds compare a cheap signature (row count + newest change) of the table with the one we indexed.
        if not self.dirty and time.monotonic() - self.checked_at > 3:
            self.checked_at = time.monotonic()
            self.dirty = self._signature(db) != self.signature
        if self.dirty:
            self.build(db)

    def _weighted(self, counter: Counter) -> dict[str, float]:
        return {t: f * self.idf.get(t, 1.0) for t, f in counter.items()}

    def cosine(self, a: Counter, b: Counter) -> float:
        wa, wb = self._weighted(a), self._weighted(b)
        common = set(wa) & set(wb)
        num = sum(wa[t] * wb[t] for t in common)
        den = math.sqrt(sum(v * v for v in wa.values())) * math.sqrt(sum(v * v for v in wb.values()))
        return num / den if den else 0.0

    def similar(self, db: Session, profile_id: int | None = None, text: str | None = None, top: int = 10):
        self.ensure(db)
        query_vec = self.vectors.get(profile_id) if profile_id else Counter(tokens(text or ""))
        if not query_vec:
            return []
        scores = [(pid, self.cosine(query_vec, vec)) for pid, vec in self.vectors.items() if pid != profile_id]
        scores.sort(key=lambda x: -x[1])
        return [(pid, round(score, 4)) for pid, score in scores[:top] if score > 0.05]


INDEX = SimilarityIndex()


def find_duplicates(db: Session, threshold: float = 0.82, limit: int = 100):
    """Pairs of highly similar active profiles.

    Candidate pairs must share a *rare* title word (one used by < 8 % of
    profiles), which keeps the scan close to linear on large libraries.
    """
    INDEX.ensure(db)
    ids = list(INDEX.vectors)
    if len(ids) < 2:
        return []
    title_tokens = {pid: set(tokens(INDEX.titles.get(pid, ""))) for pid in ids}
    doc_freq = Counter(t for toks in title_tokens.values() for t in toks)
    cutoff = max(8, int(0.08 * len(ids)))
    buckets: dict[str, list[int]] = defaultdict(list)
    for pid, toks in title_tokens.items():
        for t in toks:
            if doc_freq[t] <= cutoff:
                buckets[t].append(pid)
    seen: set[tuple[int, int]] = set()
    pairs = []
    for members in buckets.values():
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                key = (min(a, b), max(a, b))
                if key in seen:
                    continue
                seen.add(key)
                score = INDEX.cosine(INDEX.vectors[a], INDEX.vectors[b])
                if score >= threshold:
                    pairs.append({"a_id": key[0], "a_title": INDEX.titles[key[0]], "b_id": key[1], "b_title": INDEX.titles[key[1]], "score": round(score, 3)})
    pairs.sort(key=lambda x: -x["score"])
    return pairs[:limit]


def check_title(db: Session, title: str, exclude_id: int | None = None) -> dict:
    """Duplicate guard used when creating/renaming a profile."""
    title_clean = " ".join(title.lower().split())
    query = db.query(models.JobProfile.id, models.JobProfile.job_title, models.JobProfile.status, models.JobProfile.is_active)
    exact = [
        {"id": i, "job_title": t, "status": s}
        for i, t, s, active in query.all()
        if " ".join(t.lower().split()) == title_clean and i != exclude_id and active
    ]
    similar = []
    for pid, score in INDEX.similar(db, text=f"{title} {title}", top=5):
        if pid != exclude_id and score >= 0.6 and pid not in {e["id"] for e in exact}:
            similar.append({"id": pid, "job_title": INDEX.titles.get(pid, ""), "similarity": score})
    return {"exact": exact, "similar": similar}


def estimate_grade(db: Session, job_title: str, text: str = "") -> dict:
    """Estimate grade from the most similar existing graded profiles (k-NN vote)."""
    matches = INDEX.similar(db, text=f"{job_title} {job_title} {text}", top=12)
    votes: Counter = Counter()
    evidence = []
    for pid, score in matches:
        profile = db.get(models.JobProfile, pid)
        if profile and profile.grade:
            votes[profile.grade.code] += score
            if len(evidence) < 5:
                evidence.append({"id": pid, "title": profile.job_title, "grade": profile.grade.code, "similarity": score})
    if not votes:
        return {"grade": None, "confidence": 0, "evidence": [], "note": "No comparable graded profiles yet."}
    grade, weight = votes.most_common(1)[0]
    return {"grade": grade, "confidence": round(weight / sum(votes.values()), 2), "evidence": evidence}
