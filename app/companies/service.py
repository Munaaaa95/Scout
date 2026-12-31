"""Work through an uploaded list in the background: research each company and draft its email.

One company at a time, to stay inside Gemini's free-tier rate limits. With auto-send on,
emails that pass every check are sent as they're drafted (daily cap applies).
"""

import asyncio
import logging
import sqlite3

from app import llm, who
from app.companies import repository
from app.outreach import queue
from app.outreach import repository as outreach_repo
from app.outreach.target import from_company
from app.profile import repository as profiles

log = logging.getLogger(__name__)
RATE_LIMIT_WAIT = 60  # seconds to wait once when Gemini rate limits us
_running: dict[str, asyncio.Task] = {}


def start(conn: sqlite3.Connection, list_id: str) -> None:
    """Process the list's pending companies, unless that's already happening."""
    task = _running.get(list_id)
    if task and not task.done():
        return
    owner = conn.execute("SELECT profile_id FROM company_lists WHERE id = ?", (list_id,)).fetchone()
    with who.acting_as(who.owner_of(conn, owner["profile_id"]) if owner else ""):  # the task keeps this after we leave
        _running[list_id] = asyncio.create_task(process_list(conn, list_id))


def is_running(list_id: str) -> bool:
    task = _running.get(list_id)
    return bool(task and not task.done())


async def process_list(conn: sqlite3.Connection, list_id: str) -> None:
    while row := repository.next_pending(conn, list_id):
        repository.set_status(conn, row["id"], "working")
        try:
            await _one(conn, row)
        except Exception as exc:  # one company's failure mustn't stop the list
            log.exception("Company %s failed", row["id"])
            repository.set_status(conn, row["id"], "failed", error=str(exc) or type(exc).__name__)


async def _one(conn: sqlite3.Connection, row) -> None:
    profile = profiles.get(conn, row["profile_id"])
    if row["email"] and outreach_repo.is_blocked(conn, row["email"]):
        repository.set_status(conn, row["id"], "skipped", error="On your do-not-contact list.")
        return
    for attempt in range(2):
        try:
            o = await queue.draft_outreach(
                conn, profile, from_company(row), to=row["email"], to_source="your list" if row["email"] else None,
                to_name=row["contact_name"], company_url=row["website"],
            )
            repository.set_status(conn, row["id"], "drafted", outreach_id=o.id)
            return
        except llm.LLMRateLimited as exc:
            if attempt == 0:
                await asyncio.sleep(RATE_LIMIT_WAIT)
                continue
            repository.set_status(conn, row["id"], "failed", error=str(exc))
        except llm.LLMError as exc:
            repository.set_status(conn, row["id"], "failed", error=str(exc))
            return
        except queue.OutreachError as exc:
            repository.set_status(conn, row["id"], "failed", error=exc.message)
            return


def resume_all(conn: sqlite3.Connection) -> None:
    """On startup: pick up lists that were interrupted."""
    for list_id in repository.unfinished_lists(conn):
        repository.requeue(conn, list_id, ("working",))
        start(conn, list_id)
