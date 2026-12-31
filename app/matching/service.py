import asyncio
import sqlite3
from collections.abc import Callable

from app import llm, who
from app.config import get_settings
from app.jobs.models import JobOut
from app.jobs.repository import VISIBLE, row_to_job
from app.matching import repository, scorer, shortlist
from app.matching.models import MatchRequest, MatchRunResult
from app.profile.models import ProfileOut

SCORE_BATCH = 8  # jobs per Gemini request
CONCURRENCY = 4  # Gemini requests in flight at once
# Jobs embedded per run. Keeps the first run within Gemini's free tier (100 embeddings/minute).
EMBED_CANDIDATES = 90
MAX_PER_COMPANY = 4  # so one big employer can't fill the whole shortlist


def _all_jobs(conn: sqlite3.Connection) -> list[JobOut]:
    return [row_to_job(r) for r in conn.execute(f"SELECT * FROM jobs WHERE {VISIBLE}", (who.me(),))]


async def score_jobs(conn: sqlite3.Connection, profile: ProfileOut, to_score: list[JobOut],
                     on_progress: Callable[[int, int], None] | None = None) -> tuple[int, list[str]]:
    """Score jobs a few batches at a time, saving each batch as it's ready. Returns (how many, problems)."""
    semaphore, scored, errors = asyncio.Semaphore(CONCURRENCY), 0, set()

    async def score(batch: list[JobOut]) -> None:
        nonlocal scored
        async with semaphore:
            try:
                found = await scorer.score_batch(batch, profile.profile, profile.preferences)
            except llm.LLMError as exc:
                errors.add(str(exc))
                return
        repository.save(conn, profile.id, found)
        scored += len(found)
        if on_progress:
            on_progress(scored, len(to_score))

    await asyncio.gather(*(score(to_score[i:i + SCORE_BATCH]) for i in range(0, len(to_score), SCORE_BATCH)))
    return scored, sorted(errors)


async def run_matching(conn: sqlite3.Connection, profile: ProfileOut, request: MatchRequest,
                       on_progress: Callable[[int, int], None] | None = None) -> MatchRunResult:
    prefs, max_age = profile.preferences, get_settings().match_max_age_days
    home = shortlist.home_places(profile.profile, prefs)
    eligible = [j for j in _all_jobs(conn) if shortlist.passes_filters(j, prefs, max_age, home)]

    # Jobs already scored since the profile last changed don't need Gemini again.
    done = set() if request.rescore else repository.scored_since(conn, profile.id, profile.updated_at)
    candidates = shortlist.keyword_prescore(eligible, profile.profile, prefs, EMBED_CANDIDATES)
    ranked = await shortlist.rank(conn, candidates, profile.profile, prefs, profile.portfolio)
    top = shortlist.diversify(ranked, request.shortlist, MAX_PER_COMPANY)
    to_score = [j for j in top if j.id not in done]

    scored, errors = await score_jobs(conn, profile, to_score, on_progress)

    return MatchRunResult(
        eligible=len(eligible),
        shortlisted=len(top),
        scored=scored,
        already_scored=len(top) - len(to_score),
        failed=len(to_score) - scored,
        errors=errors,
    )
