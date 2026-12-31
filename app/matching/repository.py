import json
import sqlite3
from datetime import datetime, timezone

from app.jobs import repository as jobs_repo
from app.matching.models import Assessment, MatchOut


def scored_since(conn: sqlite3.Connection, profile_id: str, since: str) -> set[int]:
    """Job ids already scored for this profile after `since` (the profile's last update)."""
    rows = conn.execute(
        "SELECT job_id FROM matches WHERE profile_id = ? AND created_at >= ?", (profile_id, since)
    )
    return {r["job_id"] for r in rows}


def save(conn: sqlite3.Connection, profile_id: str, assessments: list[Assessment]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO matches (profile_id, job_id, score, verdict, best_role, reasons, gaps, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (profile_id, a.job_id, a.score, a.verdict, a.best_role, json.dumps(a.reasons), json.dumps(a.gaps), now)
                for a in assessments
            ],
        )


def decide(conn: sqlite3.Connection, profile_id: str, job_id: int, decision: str | None) -> None:
    """Your own say on a job, whatever its score: 'saved', 'hidden', or None to undo."""
    with conn:
        conn.execute("DELETE FROM job_decisions WHERE profile_id = ? AND job_id = ?", (profile_id, job_id))
        if decision:
            conn.execute("INSERT INTO job_decisions VALUES (?, ?, ?)", (profile_id, job_id, decision))


def list_matches(conn: sqlite3.Connection, profile_id: str, *, min_score: int = 0, limit: int = 50) -> list[MatchOut]:
    rows = conn.execute(
        "SELECT * FROM matches WHERE profile_id = ? AND score >= ? AND job_id NOT IN"
        " (SELECT job_id FROM job_decisions WHERE profile_id = matches.profile_id AND decision = 'hidden') ORDER BY score DESC, created_at DESC LIMIT ?",
        (profile_id, min_score, limit),
    ).fetchall()
    out = []
    for r in rows:
        job = jobs_repo.get(conn, r["job_id"])
        if job:
            out.append(MatchOut(
                job=job, score=r["score"], verdict=r["verdict"], best_role=r["best_role"],
                reasons=json.loads(r["reasons"]), gaps=json.loads(r["gaps"]), matched_at=r["created_at"],
            ))
    return out
