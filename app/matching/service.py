import asyncio
import sqlite3

from app import llm
from app.config import get_settings
from app.jobs.models import JobOut
from app.jobs.repository import row_to_job
from app.matching import repository, scorer, shortlist
from app.matching.models import MatchRequest, MatchRunResult
from app.profile.models import ProfileOut

SCORE_BATCH = 8  # jobs per Gemini request
CONCURRENCY = 3  # Gemini requests in flight at once
# Jobs embedded per run. Keeps the first run within Gemini's free tier (100 embeddings/minute).
EMBED_CANDIDATES = 90
MAX_PER_COMPANY = 4  # so one big employer can't fill the whole shortlist


def _all_jobs(conn: sqlite3.Connection) -> list[JobOut]:
    return [row_to_job(r) for r in conn.execute("SELECT * FROM jobs")]


async def run_matching(conn: sqlite3.Connection, profile: ProfileOut, request: MatchRequest) -> MatchRunResult:
    prefs, max_age = profile.preferences, get_settings().match_max_age_days
    home = shortlist.home_places(profile.profile, prefs)
    eligible = [j for j in _all_jobs(conn) if shortlist.passes_filters(j, prefs, max_age, home)]

    # Jobs already scored since the profile last changed don't need Gemini again.
    done = set() if request.rescore else repository.scored_since(conn, profile.id, profile.updated_at)
    candidates = shortlist.keyword_prescore(eligible, profile.profile, prefs, EMBED_CANDIDATES)
    ranked = await shortlist.rank(conn, candidates, profile.profile, prefs, profile.portfolio)
    top = shortlist.diversify(ranked, request.shortlist, MAX_PER_COMPANY)
    to_score = [j for j in top if j.id not in done]

    semaphore = asyncio.Semaphore(CONCURRENCY)

    async def score(batch: list[JobOut]):
        async with semaphore:
            try:
                return await scorer.score_batch(batch, profile.profile, prefs), None
            except llm.LLMError as exc:
                return [], str(exc)

    batches = [to_score[i : i + SCORE_BATCH] for i in range(0, len(to_score), SCORE_BATCH)]
    results = await asyncio.gather(*(score(b) for b in batches))

    scored, errors = 0, []
    for assessments, error in results:
        repository.save(conn, profile.id, assessments)
        scored += len(assessments)
        if error:
            errors.append(error)

    return MatchRunResult(
        eligible=len(eligible),
        shortlisted=len(top),
        scored=scored,
        already_scored=len(top) - len(to_score),
        failed=len(to_score) - scored,
        errors=sorted(set(errors)),
    )
