"""Stage 1: cheap filtering and embedding similarity to pick jobs worth scoring."""

import hashlib
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import numpy as np

from app import llm
from app.config import get_embedding_model
from app.jobs.models import JobOut
from app.jobs.sources import ATS
from app.profile.models import CVProfile, PortfolioItem, Preferences

JOB_TEXT_CHARS = 1000  # enough for similarity; keeps embedding within free-tier token limits


def profile_text(profile: CVProfile, prefs: Preferences, portfolio: list[PortfolioItem] = ()) -> str:
    parts = []
    if prefs.target_roles:
        parts.append("Looking for: " + ", ".join(prefs.target_roles))
    parts += [p for p in (profile.headline, profile.summary) if p]
    if profile.skills:
        parts.append("Skills: " + ", ".join(profile.skills))
    for exp in profile.experience:
        parts.append(f"{exp.title} at {exp.company}. " + " ".join(exp.highlights))
    for item in portfolio:
        parts.append(f"Project {item.name}: {item.description or ''} " + ", ".join(item.technologies))
    for edu in profile.education:
        parts.append(" ".join(filter(None, [edu.qualification, edu.institution])))
    return "\n".join(parts)


def job_text(job: JobOut) -> str:
    head = " | ".join(filter(None, [job.title, job.company, job.location]))
    return f"{head}\n{job.description[:JOB_TEXT_CHARS]}"


OPEN_REGIONS = ("africa", "emea", "worldwide", "anywhere", "global")
_REMOTE_WORDS = re.compile(r"remote|home[- ]based|work from home|hybrid|[-,;/()|]", re.I)


def remote_region_ok(location: str | None, home: list[str]) -> bool:
    """A remote job is open to the candidate unless it's tied to some other place ("Remote, Portugal")."""
    rest = _REMOTE_WORDS.sub(" ", location or "").strip().lower()
    if not rest:
        return True
    return any(region in rest for region in (*OPEN_REGIONS, *home))


def home_places(profile: CVProfile, prefs: Preferences) -> list[str]:
    """Lower-cased places the candidate counts as home: preferred locations plus the CV's location parts."""
    parts = list(prefs.locations) + re.split(r"[,/]", profile.location or "")
    return [p.strip().lower() for p in parts if p.strip()]


def passes_filters(
    job: JobOut, prefs: Preferences, max_age_days: int, home: list[str] | None = None, now: datetime | None = None
) -> bool:
    if prefs.student_only and not job.student:
        return False
    now = now or datetime.now(timezone.utc)
    home = home if home is not None else [loc.lower() for loc in prefs.locations]
    # Company boards list only open roles (some stay open for years), so age matters only for job-board feeds.
    if job.posted_at and job.source.split(":")[0] not in ATS:
        try:
            posted = datetime.fromisoformat(job.posted_at)
            if posted.tzinfo is None:
                posted = posted.replace(tzinfo=timezone.utc)
            if now - posted > timedelta(days=max_age_days):
                return False
        except ValueError:
            pass
    if prefs.remote is False and job.remote:
        return False
    if job.remote:
        # Only a remote role the candidate can actually take counts.
        return remote_region_ok(job.location, home)
    if prefs.locations and job.location:
        here = job.location.lower()
        if here in ("all", "nigeria", "nationwide"):
            return True
        wanted = [loc.lower() for loc in prefs.locations]
        return any(w in here or here in w for w in wanted)
    return True


_STOPWORDS = {
    "and", "the", "for", "with", "of", "in", "at", "to", "a", "an", "or", "on", "senior", "junior",
    "lead", "intern", "manager", "officer", "executive", "limited", "ltd", "plc", "nigeria", "job",
}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9+#.]*[a-z0-9+#]|[a-z]", text.lower()) if len(w) > 1} - _STOPWORDS


def keyword_prescore(jobs: list[JobOut], profile: CVProfile, prefs: Preferences, limit: int) -> list[JobOut]:
    """Free first cut: keep the `limit` jobs sharing the most role/skill words with the profile.

    Title matches count triple. Ties go to the most recent posting.
    """
    if len(jobs) <= limit:
        return jobs
    role_words = _words(" ".join(prefs.target_roles + [profile.headline or ""] + [e.title for e in profile.experience]))
    skill_words = _words(" ".join(profile.skills))
    wanted = role_words | skill_words

    def score(job: JobOut) -> tuple[int, str]:
        title, body = _words(job.title), _words(job.description[:JOB_TEXT_CHARS])
        return (3 * len(title & wanted) + len(body & wanted), job.posted_at or "")

    return diversify(sorted(jobs, key=score, reverse=True), limit, per_company=max(1, limit // 6))


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _normalise(vectors: list[list[float]]) -> np.ndarray:
    arr = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    return arr / np.where(norms == 0, 1, norms)


async def job_vectors(conn: sqlite3.Connection, jobs: list[JobOut]) -> np.ndarray:
    """Embeddings for jobs, computing and caching only the missing or stale ones."""
    model = get_embedding_model()
    texts = {j.id: job_text(j) for j in jobs}
    cached = {
        row["job_id"]: row
        for row in conn.execute(
            f"SELECT * FROM job_embeddings WHERE job_id IN ({','.join('?' * len(jobs))})", [j.id for j in jobs]
        )
    } if jobs else {}

    stale = [
        j.id for j in jobs
        if j.id not in cached or cached[j.id]["model"] != model or cached[j.id]["text_hash"] != _hash(texts[j.id])
    ]
    if stale:
        fresh = _normalise(await llm.embed([texts[i] for i in stale], task_type="RETRIEVAL_DOCUMENT"))
        with conn:
            conn.executemany(
                "INSERT OR REPLACE INTO job_embeddings (job_id, model, text_hash, vector) VALUES (?, ?, ?, ?)",
                [(i, model, _hash(texts[i]), v.tobytes()) for i, v in zip(stale, fresh)],
            )
        for i, v in zip(stale, fresh):
            cached[i] = {"vector": v.tobytes()}

    return np.stack([np.frombuffer(cached[j.id]["vector"], dtype=np.float32) for j in jobs])


async def rank(
    conn: sqlite3.Connection, jobs: list[JobOut], profile: CVProfile, prefs: Preferences,
    portfolio: list[PortfolioItem] = (),
) -> list[JobOut]:
    """Jobs sorted by similarity to the profile, most similar first."""
    if not jobs:
        return []
    query = _normalise(await llm.embed([profile_text(profile, prefs, portfolio)], task_type="RETRIEVAL_QUERY"))[0]
    sims = (await job_vectors(conn, jobs)) @ query
    order = np.argsort(-sims, kind="stable")
    return [jobs[i] for i in order]


def diversify(ranked: list[JobOut], limit: int, per_company: int) -> list[JobOut]:
    """Top `limit` jobs in rank order, with at most `per_company` from any one employer."""
    picked, counts = [], {}
    for job in ranked:
        key = (job.company or job.source).strip().lower()
        if counts.get(key, 0) < per_company:
            picked.append(job)
            counts[key] = counts.get(key, 0) + 1
            if len(picked) == limit:
                break
    return picked
