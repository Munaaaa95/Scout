"""One search of the job market, start to finish, in the background: job boards and the web at once, scoring as it goes."""

import asyncio
import logging
import sqlite3
from datetime import datetime, timedelta, timezone

from app import audit, llm, owner, settings_store, who
from app.companies import repository as companies
from app.discovery import search
from app.discovery.models import DiscoveryRun, RunResult
from app.discovery.postings import norm
from app.jobs import repository as jobs
from app.jobs import service as job_feeds
from app.jobs import student
from app.matching import repository as matches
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
            (profile.id, "Checking job boards and the web", RunResult(queries=[q for q, _ in searches]).model_dump_json(), _now())).lastrowid
    with who.acting_as(who.owner_of(conn, profile.id)):  # the task keeps this after we leave
        _running[profile.id] = asyncio.create_task(_run(conn, run_id, profile, searches))


def start_daily(conn: sqlite3.Connection) -> int:
    """Start one for each profile (confirmed, if it has a CV) whose owner has daily search on and that was not searched in the last day. Returns how many."""
    started, since = 0, (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    for profile in profiles.list_all(conn):
        with who.acting_as(who.owner_of(conn, profile.id)):
            if not settings_store.get(conn).daily_search or owner.is_blocked(conn, who.me()):
                continue
        last = latest(conn, profile.id)
        if profile.has_cv and not profile.confirmed_at or is_running(profile.id) or last and last.started_at > since:
            continue
        try:
            start(conn, profile)
            started += 1
        except search.NothingToSearch:
            continue
    return started


async def daily_forever(conn: sqlite3.Connection) -> None:
    while True:
        try:
            start_daily(conn)
        except Exception:  # one bad round mustn't end the daily search
            log.exception("The daily search couldn't start")
        await asyncio.sleep(900)


async def _run(conn: sqlite3.Connection, run_id: int, profile: ProfileOut, searches: list[tuple[str, str]]) -> None:
    """Job boards and the web are searched at the same time, and board jobs are scored while the web search goes on."""
    result = RunResult(queries=[q for q, _ in searches])
    boards_read = asyncio.Event()
    web = asyncio.create_task(_web(conn, profile, searches, boards_read, result))

    def progress(done: int, total: int) -> None:
        result.matches = _good(conn, profile)
        _save(conn, run_id, f"Scoring what fits you: {done} of {total} done", result)

    try:
        await _boards(conn, profile, result, boards_read)
        if not profile.has_cv:  # nothing to score against: what was found is under All jobs
            _save(conn, run_id, "Finishing the web search", result)
            await web
            return _finish(conn, run_id, profile, result)
        _save(conn, run_id, "Scoring what fits you", result)
        try:
            run = await matching.run_matching(conn, profile, MatchRequest(), progress)
            result.problems += [f"Some jobs couldn't be scored: {e}" for e in run.errors]
        except llm.LLMError as exc:
            result.problems.append(f"Some jobs couldn't be scored: {exc}")

        if not web.done():
            _save(conn, run_id, "Finishing the web search", result)
        # Web openings were found for this person, so score any the shortlist left out.
        web_ids, done = await web, matches.scored_since(conn, profile.id, profile.updated_at)
        left = [j for j in (jobs.get(conn, i) for i in web_ids if i not in done) if j]
        result.problems += [f"Some jobs couldn't be scored: {e}" for e in (await matching.score_jobs(conn, profile, left, progress))[1]]

        result.matches = _good(conn, profile)
        _finish(conn, run_id, profile, result)
    except Exception as exc:  # the page shows why
        log.exception("Job market search failed")
        result.problems.append(str(exc) or type(exc).__name__)
        _save(conn, run_id, "The search stopped early.", result, "failed")
    finally:
        web.cancel()  # does nothing if it has finished


def _finish(conn: sqlite3.Connection, run_id: int, profile: ProfileOut, result: RunResult) -> None:
    _save(conn, run_id, "Finished", result, "done")
    audit.record(conn, profile.id, "Searched the job market",
                 f"{result.board_jobs} new board jobs, {result.remote_jobs} remote jobs, {result.web_jobs} web openings, {result.companies} companies")


def _good(conn: sqlite3.Connection, profile: ProfileOut) -> int:
    return len(matches.list_matches(conn, profile.id, min_score=GOOD, limit=200))


async def _boards(conn: sqlite3.Connection, profile: ProfileOut, result: RunResult, boards_read: asyncio.Event) -> None:
    async def remote():
        roles = ["internship"] if profile.preferences.student_only else search.wanted_roles(profile)
        return await search.remote_jobs(roles) if profile.preferences.remote is not False else ([], None)

    feeds_stored = asyncio.Event()
    internships = asyncio.create_task(student.refresh(conn, feeds_stored)) if profile.preferences.student else None
    try:
        found, (remote_jobs, problem) = await asyncio.gather(job_feeds.refresh_jobs(conn), remote())
    except BaseException:
        if internships:
            internships.cancel()
        raise
    feeds_stored.set()
    result.board_jobs = found.new
    result.problems += [f"{s.source} couldn't be read." for s in found.sources if s.error]
    result.remote_jobs, _ = jobs.upsert_many(conn, remote_jobs)
    result.problems += [problem] if problem else []
    if internships:
        extra = await internships
        result.board_jobs += extra.new
        result.problems += [f"{s.source} couldn't be read." for s in extra.sources if s.error]
    boards_read.set()


async def _web(conn: sqlite3.Connection, profile: ProfileOut, searches: list[tuple[str, str]], boards_read: asyncio.Event,
               result: RunResult) -> list[int]:
    """Search the web, keep what checks out, and return the ids of the openings found."""
    answers = await asyncio.gather(*(llm.search_grounded(prompt) for _, prompt in searches), return_exceptions=True)
    statements: list[tuple[str, str, str]] = []
    limited = False
    for (label, _), answer in zip(searches, answers):
        if isinstance(answer, llm.LLMRateLimited):
            limited = True
        elif isinstance(answer, llm.LLMError):
            result.problems.append(f"The web search for {label} failed: {answer}")
        elif isinstance(answer, BaseException):
            raise answer
        else:
            statements += answer
    if limited:
        result.problems.append("Gemini refused Google Search because of your plan's limit, so some or all of the web search was skipped. "
                               "Job boards were still searched.")
    try:
        leads = await search.to_leads(statements)
    except llm.LLMError as exc:
        result.problems.append(f"The web results couldn't be read: {exc}")
        return []
    await boards_read.wait()  # so an opening already on a job board isn't added twice
    web_ids = await _keep_postings(conn, leads, result)
    _suggest_companies(conn, profile, leads, result)
    return web_ids


async def _keep_postings(conn, leads, result: RunResult) -> list[int]:
    postings = [x for x in leads if x[0].kind == "posting"][:search.MAX_POSTINGS]
    if not postings:
        return []
    known = {(norm(r["company"]), norm(r["title"])) for r in conn.execute("SELECT company, title FROM jobs WHERE source NOT IN ('web search', ?)", (jobs.OWN,))}
    postings = [x for x in postings if (norm(x[0].company), norm(x[0].title)) not in known]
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
