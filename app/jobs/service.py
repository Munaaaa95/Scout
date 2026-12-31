import asyncio
import logging
import sqlite3

import httpx2

from app import trace
from app.config import get_settings
from app.jobs import repository
from app.jobs.models import RefreshResult, SourceResult
from app.jobs.sources import Source, build_sources

log = logging.getLogger(__name__)

USER_AGENT = "Scout/0.1 (personal job search assistant)"


async def _fetch_one(client: httpx2.AsyncClient, source: Source):
    try:
        return source, await source.fetch(client), None
    except httpx2.HTTPStatusError as exc:
        return source, [], f"HTTP {exc.response.status_code} from {source.url}"
    except httpx2.HTTPError as exc:
        return source, [], f"Could not reach {source.url}: {type(exc).__name__}"
    except Exception as exc:  # a malformed feed shouldn't stop the other sources
        log.exception("Parsing %s failed", source.name)
        return source, [], f"Could not read {source.name}: {exc}"


async def refresh_jobs(conn: sqlite3.Connection, transport: httpx2.AsyncBaseTransport | None = None) -> RefreshResult:
    settings = get_settings()
    sources = build_sources(settings.job_feeds, settings.company_boards)
    async with httpx2.AsyncClient(
        timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT}, transport=transport
    ) as client:
        results = await asyncio.gather(*(_fetch_one(client, s) for s in sources))

    all_jobs, summaries = [], []
    for source, jobs, error in results:
        all_jobs += jobs
        trace.record("page", "Read a job board", source.url, ok=not error)
        summaries.append(SourceResult(source=source.name, fetched=len(jobs), error=error))
    new, updated = repository.upsert_many(conn, all_jobs)
    return RefreshResult(sources=summaries, new=new, updated=updated)
