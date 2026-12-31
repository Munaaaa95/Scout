"""Internship and SIWES openings: how to recognise one, and MyJobMag's internships section.

Employers rarely name a position when they take SIWES students, so these are gathered and shown whatever the
role. The job boards' feeds only carry their newest 100 posts of every kind, so most never appear there.
"""

import asyncio
import html
import json
import logging
import re
import sqlite3
import time
from datetime import datetime, timezone
from urllib.parse import urljoin

import httpx2
import lxml.html

from app import trace
from app.jobs import repository
from app.jobs.models import Job, SourceResult, RefreshResult
from app.jobs.sources import html_to_text

log = logging.getLogger(__name__)
LISTING = "https://www.myjobmag.com/jobs-by-field/internships-volunteering"
PAGES = 4  # about 18 openings each, covering roughly the last three weeks
AT_ONCE = 5
FRESH_FOR = 3600  # seconds before looking again
_last_read = float("-inf")
_lock = asyncio.Lock()


def _key(company: str | None, title: str | None) -> tuple[str, str]:
    from app.discovery.postings import norm

    return norm(company), norm(title)


def listing_links(page: bytes) -> list[tuple[str, str]]:
    """(url, "Title at Company") for each opening on a listing page."""
    found = lxml.html.fromstring(page).xpath('//li[@class="job-list-li"]//h2/a[starts-with(@href, "/job/")]')
    return list(dict.fromkeys((urljoin(LISTING, a.get("href")), " ".join(a.text_content().split())) for a in found))


def posting(page: bytes, url: str, now: datetime) -> Job | None:
    """The opening on a posting page, from the details the page publishes for search engines. None if it has closed."""
    tree = lxml.html.fromstring(page)
    data = None
    for script in tree.xpath('//script[@type="application/ld+json"]'):
        try:
            found = json.loads(script.text or "", strict=False)
        except ValueError:
            continue
        if isinstance(found, dict) and found.get("@type") == "JobPosting":
            data = found
    if not data or not data.get("title"):
        return None
    try:
        if data.get("validThrough") and datetime.fromisoformat(data["validThrough"]) < now:
            return None
    except (TypeError, ValueError):
        pass  # no usable closing date
    for junk in tree.xpath("//script|//style|//ins"):
        junk.drop_tree()
    body = tree.xpath('//*[@id="printable"]')
    text = "\n".join(filter(None, (" ".join(x.split()) for x in body[0].itertext()))) if body else ""
    places = data.get("jobLocation") or []
    address = ((places[0] if isinstance(places, list) else places) or {}).get("address") or {} if places else {}
    where = list(dict.fromkeys(filter(None, (address.get("addressLocality"), address.get("addressRegion")))))
    return Job(source="myjobmag", external_id=url.rsplit("/", 1)[1], url=url, title=html.unescape(data["title"]).strip(),
               company=html.unescape((data.get("hiringOrganization") or {}).get("name") or "").strip() or None,
               location=", ".join(where) or None, description=text or html_to_text(data.get("description")),
               posted_at=data.get("datePosted"))


async def refresh(conn: sqlite3.Connection, wait_for: asyncio.Event | None = None,
                  transport: httpx2.AsyncBaseTransport | None = None) -> RefreshResult:
    """Store openings from the internships section that Scout doesn't have. Looks at most once an hour.

    wait_for: set once the ordinary feeds are stored, so an opening in both isn't kept twice."""
    global _last_read
    async with _lock:
        if time.monotonic() - _last_read < FRESH_FOR:
            return RefreshResult(sources=[], new=0, updated=0)
        result = await _refresh(conn, wait_for, transport)
        if not result.sources[0].error:
            _last_read = time.monotonic()
        return result


async def _refresh(conn, wait_for, transport) -> RefreshResult:
    from app.outreach.research import ROBOTS_AGENT, USER_AGENT, _robots  # imports this package

    limit, error = asyncio.Semaphore(AT_ONCE), None
    async with httpx2.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}, transport=transport) as client:
        async def read(url: str) -> bytes | None:
            async with limit:
                try:
                    r = await client.get(url)
                    r.raise_for_status()
                    return r.content
                except httpx2.HTTPError as exc:
                    log.info("Couldn't read %s: %s", url, exc)
                    return None

        if not (await _robots(client, LISTING)).can_fetch(ROBOTS_AGENT, LISTING):
            return RefreshResult(sources=[SourceResult(source="MyJobMag internships", error="The site asks automated readers not to.")], new=0, updated=0)
        pages = await asyncio.gather(*(read(LISTING if n == 1 else f"{LISTING}/{n}") for n in range(1, PAGES + 1)))
        links = list(dict.fromkeys(link for page in pages if page for link in listing_links(page)))
        if not links:
            error = "The internships page couldn't be read."
        trace.record("page", "Read a job board", LISTING, ok=not error)
        if wait_for:
            await wait_for.wait()
        rows = conn.execute("SELECT source, external_id, company, title FROM jobs WHERE source != ?", (repository.OWN,)).fetchall()
        ids = {r["external_id"] for r in rows if r["source"] == "myjobmag"}
        known = {_key(r["company"], r["title"]) for r in rows}
        wanted = [url for url, _ in links if url.rsplit("/", 1)[1] not in ids]

        async def one(url: str) -> Job | None:
            page = await read(url)
            try:
                return posting(page, url, datetime.now(timezone.utc)) if page else None
            except Exception:  # one odd page shouldn't lose the rest
                log.exception("Couldn't understand %s", url)
                return None
        found = [j for j in await asyncio.gather(*(one(u) for u in wanted)) if j]
    fresh = {}
    for j in found:
        if _key(j.company, j.title) not in known:
            fresh.setdefault(_key(j.company, j.title), j)
    new, updated = repository.upsert_many(conn, list(fresh.values()))
    return RefreshResult(sources=[SourceResult(source="MyJobMag internships", fetched=len(links), error=error)], new=new, updated=updated)
