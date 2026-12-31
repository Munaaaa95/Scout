"""One search of the job market, start to finish, in the background: job boards, then the web, then scoring."""

import asyncio
import logging
import sqlite3
from datetime import datetime, timezone

from app import audit, llm
from app.companies import repository as companies
from app.discovery import search
from app.discovery.models import DiscoveryRun, RunResult
from app.discovery.postings import norm
from app.jobs import repository as jobs
from app.jobs import service as job_feeds
from app.matching import repository as matches
from app.matching import scorer
from app.matching import service as matching
from app.matching.models import MatchRequest
from app.profile import repository as profiles
from app.profile.models import ProfileOut

log = logging.getLogger(__name__)
GOOD = 55
_running: dict[str, asyncio.Task] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _save(conn: sqlite3.Connection, run_id: int, step: str, result: RunResult, status: str = "running") -> None:
    with conn:
        conn.execute("UPDATE discovery_runs SET step = ?, result = ?, status = ?, finished_at = ? WHERE id = ?",
                     (step, result.model_dump_json(), status, None if status == "running" else _now(), run_id))


def latest(conn: sqlite3.Connection, profile_id: str) -> DiscoveryRun | None:
    r = conn.execute("SELECT * FROM discovery_runs WHERE profile_id = ? ORDER BY id DESC LIMIT 1", (profile_id,)).fetchone()
    return DiscoveryRun(id=r["id"], status=r["status"], step=r["step"], result=RunResult.model_validate_json(r["result"]),
                        started_at=r["started_at"], finished_at=r["finished_at"]) if r else None


def is_running(profile_id: str) -> bool:
    task = _running.get(profile_id)
    return bool(task and not task.done())


def recover(conn: sqlite3.Connection) -> None:
    """On startup: searches cut off by a restart can't continue."""
    with conn:
        conn.execute("UPDATE discovery_runs SET status = 'failed', step = 'Scout was restarted during this search. "
                     "Start it again.', finished_at = ? WHERE status = 'running'", (_now(),))


async def stop_all() -> None:
    tasks = [t for t in _running.values() if not t.done()]
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    _running.clear()


def start(conn: sqlite3.Connection, profile: ProfileOut) -> None:
    """Begin a search unless one is going. Raises NothingToSearch if there's nothing to look for."""
    searches = search.plan(profile)
    if is_running(profile.id):
        return
    with conn:
        run_id = conn.execute(
            "INSERT INTO discovery_runs (profile_id, status, step, result, started_at) VALUES (?, 'running', ?, ?, ?)",
            (profile.id, "Checking job boards", RunResult(queries=[q for q, _ in searches]).model_dump_json(), _now())).lastrowid
    _running[profile.id] = asyncio.create_task(_run(conn, run_id, profile, searches))


async def _run(conn: sqlite3.Connection, run_id: int, profile: ProfileOut, searches: list[tuple[str, str]]) -> None:
    result = RunResult(queries=[q for q, _ in searches])
    try:
        found = await job_feeds.refresh_jobs(conn)
        result.board_jobs = found.new
        result.problems += [f"{s.source} couldn't be read." for s in found.sources if s.error]

        if profile.preferences.remote is not False:
            _save(conn, run_id, "Searching remote jobs open to Nigeria", result)
            remote, problem = await search.remote_jobs(search.wanted_roles(profile))
            result.remote_jobs, _ = jobs.upsert_many(conn, remote)
            result.problems += [problem] if problem else []

        statements: list[tuple[str, str, str]] = []
        for label, prompt in searches:
            _save(conn, run_id, f"Searching the web: {label}", result)
            try:
                statements += await llm.search_grounded(prompt)
            except llm.LLMRateLimited:
                result.problems.append("Gemini refused Google Search because of your plan's limit, so the web search was skipped. "
                                       "Job boards were still searched.")
                break
            except llm.LLMError as exc:
                result.problems.append(f"The web search for {label} failed: {exc}")
        web_ids: list[int] = []
        try:
            leads = await search.to_leads(statements)
            web_ids = await _keep_postings(conn, run_id, leads, result)
            _suggest_companies(conn, profile, leads, result)
        except llm.LLMError as exc:
            result.problems.append(f"The web results couldn't be read: {exc}")

        _save(conn, run_id, "Scoring what fits you", result)
        await _score(conn, profile, web_ids, result)
        n = len(matches.list_matches(conn, profile.id, min_score=GOOD, limit=200))
        result.matches = n
        _save(conn, run_id, "Finished", result, "done")
        audit.record(conn, profile.id, "Searched the job market",
                     f"{result.board_jobs} new board jobs, {result.remote_jobs} remote jobs, {result.web_jobs} web openings, {result.companies} companies")
    except Exception as exc:  # the page shows why
        log.exception("Job market search failed")
        result.problems.append(str(exc) or type(exc).__name__)
        _save(conn, run_id, "The search stopped early.", result, "failed")


async def _keep_postings(conn, run_id: int, leads, result: RunResult) -> list[int]:
    postings = [x for x in leads if x[0].kind == "posting"][:search.MAX_POSTINGS]
    if not postings:
        return []
    known = {(norm(r["company"]), norm(r["title"])) for r in conn.execute("SELECT company, title FROM jobs WHERE source != 'web search'")}
    postings = [x for x in postings if (norm(x[0].company), norm(x[0].title)) not in known]
    _save(conn, run_id, f"Opening {len(postings)} postings", result)
    limit = asyncio.Semaphore(4)

    async def one(args):
        async with limit:
            return await search.to_job(*args)

    kept = [j for j in await asyncio.gather(*(one(p) for p in postings)) if j]
    result.web_jobs, _ = jobs.upsert_many(conn, kept)
    return [conn.execute("SELECT id FROM jobs WHERE source = ? AND external_id = ?", (j.source, j.external_id)).fetchone()["id"]
            for j in kept]


def _suggest_companies(conn, profile: ProfileOut, leads, result: RunResult) -> None:
    """Employers with no posting go on the board as suggestions. Nothing is drafted until you ask."""
    known = {norm(r["name"]) for r in conn.execute("SELECT name FROM companies WHERE profile_id = ?", (profile.id,))}
    types = {t.lower() for t in profile.preferences.job_types}
    purpose = "job" if not types or types & {"full-time jobs", "contract work"} else "siwes" if "siwes" in types else "internship"
    role = profile.preferences.target_roles[0] if profile.preferences.target_roles else None
    rows = [{"name": lead.company.strip(), "email": None, "website": search.own_website(lead.company, url), "contact_name": None,
             "purpose": purpose, "role": role, "why": text}
            for lead, text, url in leads if lead.kind == "company" and norm(lead.company) not in known][:search.MAX_COMPANIES]
    if rows:
        companies.create_list(conn, profile.id, "Suggested by Scout", purpose, role, rows, blocked=lambda e: False, status="suggested")
    result.companies = len(rows)


async def _score(conn, profile: ProfileOut, web_ids: list[int], result: RunResult) -> None:
    try:
        run = await matching.run_matching(conn, profile, MatchRequest())
        result.problems += run.errors
        # Web openings were found for this person, so score any the shortlist left out.
        done = matches.scored_since(conn, profile.id, profile.updated_at)
        left = [j for j in (jobs.get(conn, i) for i in web_ids if i not in done) if j]
        for i in range(0, len(left), matching.SCORE_BATCH):
            matches.save(conn, profile.id, await scorer.score_batch(left[i:i + matching.SCORE_BATCH], profile.profile, profile.preferences))
    except llm.LLMError as exc:
        result.problems.append(f"Some jobs couldn't be scored: {exc}")
