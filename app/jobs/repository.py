import sqlite3
from datetime import datetime, timedelta, timezone

from app import who
from app.config import get_settings
from app.jobs.models import Job, JobOut

_FIELDS = list(Job.model_fields)
OWN = "added by you"
VISIBLE = f"(source != '{OWN}' OR added_by = ?)"  # board jobs are for everyone; ones added by hand only for who added them


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def upsert_many(conn: sqlite3.Connection, jobs: list[Job]) -> tuple[int, int]:
    """Insert new jobs and refresh existing ones. Returns (new, updated)."""
    now, new, updated = _now(), 0, 0
    cols = ", ".join(_FIELDS)
    marks = ", ".join("?" for _ in _FIELDS)
    refresh = ", ".join(f"{f} = excluded.{f}" for f in _FIELDS if f not in ("source", "external_id"))
    with conn:
        for job in jobs:
            exists = conn.execute(
                "SELECT 1 FROM jobs WHERE source = ? AND external_id = ?", (job.source, job.external_id)
            ).fetchone()
            values = [getattr(job, f) for f in _FIELDS]
            conn.execute(
                f"INSERT INTO jobs ({cols}, first_seen, last_seen) VALUES ({marks}, ?, ?)"
                f" ON CONFLICT (source, external_id) DO UPDATE SET {refresh}, last_seen = excluded.last_seen",
                (*values, now, now),
            )
            if exists:
                updated += 1
            else:
                new += 1
    return new, updated


def add_own(conn: sqlite3.Connection, job: Job) -> int:
    """Store a job someone added by hand, for them only. Returns its id."""
    if who.me():  # two people can add the same advert without sharing it
        job = job.model_copy(update={"external_id": f"{who.me()}|{job.external_id}"})
    upsert_many(conn, [job])
    with conn:
        conn.execute("UPDATE jobs SET added_by = ? WHERE source = ? AND external_id = ?", (who.me(), job.source, job.external_id))
    return conn.execute("SELECT id FROM jobs WHERE source = ? AND external_id = ?", (job.source, job.external_id)).fetchone()["id"]


def row_to_job(row: sqlite3.Row) -> JobOut:
    data = dict(row)
    data["remote"] = None if data["remote"] is None else bool(data["remote"])
    return JobOut(**data)


def _old(job: JobOut) -> bool:
    """A job-board post too old to still be open. Company career boards (such as greenhouse:acme) list only open roles."""
    if not job.posted_at or ":" in job.source or job.source == OWN:
        return False
    try:
        posted = datetime.fromisoformat(job.posted_at)
    except ValueError:
        return False
    posted = posted if posted.tzinfo else posted.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - posted > timedelta(days=get_settings().match_max_age_days)


def search(
    conn: sqlite3.Connection,
    *,
    q: str | None = None,
    location: str | None = None,
    remote: bool | None = None,
    source: str | None = None,
    student: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[JobOut]:
    where, params = [VISIBLE], [who.me()]
    for word in (q or "").split():
        where.append("(title LIKE ? OR company LIKE ? OR description LIKE ?)")
        params += [f"%{word}%"] * 3
    if location:
        where.append("location LIKE ?")
        params.append(f"%{location}%")
    if remote is not None:
        where.append("remote = 1" if remote else "(remote IS NULL OR remote = 0)")
    if source:
        where.append("source = ?")
        params.append(source)
    sql = "SELECT * FROM jobs WHERE " + " AND ".join(where)
    sql += " ORDER BY posted_at IS NULL, posted_at DESC, id DESC"
    if student:
        found = [j for j in map(row_to_job, conn.execute(sql, params)) if j.student and not _old(j)]
        return found[offset:offset + limit]
    sql += " LIMIT ? OFFSET ?"
    return [row_to_job(r) for r in conn.execute(sql, (*params, limit, offset))]


def get(conn: sqlite3.Connection, job_id: int) -> JobOut | None:
    row = conn.execute(f"SELECT * FROM jobs WHERE id = ? AND {VISIBLE}", (job_id, who.me())).fetchone()
    return row_to_job(row) if row else None
