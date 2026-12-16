import sqlite3
from datetime import datetime, timezone

from app.jobs.models import Job, JobOut

_FIELDS = list(Job.model_fields)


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


def row_to_job(row: sqlite3.Row) -> JobOut:
    data = dict(row)
    data["remote"] = None if data["remote"] is None else bool(data["remote"])
    return JobOut(**data)


def search(
    conn: sqlite3.Connection,
    *,
    q: str | None = None,
    location: str | None = None,
    remote: bool | None = None,
    source: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[JobOut]:
    where, params = [], []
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
    sql = "SELECT * FROM jobs"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY posted_at IS NULL, posted_at DESC, id DESC LIMIT ? OFFSET ?"
    return [row_to_job(r) for r in conn.execute(sql, (*params, limit, offset))]


def get(conn: sqlite3.Connection, job_id: int) -> JobOut | None:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return row_to_job(row) if row else None
