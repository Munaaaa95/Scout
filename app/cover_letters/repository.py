import sqlite3
import uuid
from datetime import datetime, timezone

from app.cover_letters.models import CoverLetter, CoverLetterOut, LetterReport

_SELECT = (
    "SELECT l.*, coalesce(j.title, c.role) AS title, coalesce(j.company, c.name) AS company_name"
    " FROM cover_letters l LEFT JOIN jobs j ON j.id = l.job_id LEFT JOIN companies c ON c.id = l.company_id"
)


def _row_to_out(row: sqlite3.Row) -> CoverLetterOut:
    return CoverLetterOut(
        id=row["id"], profile_id=row["profile_id"],
        target=f"job-{row['job_id']}" if row["job_id"] is not None else f"company-{row['company_id']}",
        job_id=row["job_id"], company_id=row["company_id"], purpose=row["purpose"],
        title=row["title"], company=row["company_name"], created_at=row["created_at"],
        letter=CoverLetter.model_validate_json(row["letter"]), report=LetterReport.model_validate_json(row["report"]),
    )


def create(conn: sqlite3.Connection, *, profile_id: str, job_id: int | None, company_id: int | None, purpose: str,
           letter: CoverLetter, report: LetterReport) -> CoverLetterOut:
    lid = str(uuid.uuid4())
    with conn:
        conn.execute(
            "INSERT INTO cover_letters (id, profile_id, job_id, company_id, purpose, letter, report, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (lid, profile_id, job_id, company_id, purpose, letter.model_dump_json(), report.model_dump_json(),
             datetime.now(timezone.utc).isoformat()),
        )
    return get(conn, lid)


def get(conn: sqlite3.Connection, letter_id: str) -> CoverLetterOut | None:
    row = conn.execute(f"{_SELECT} WHERE l.id = ?", (letter_id,)).fetchone()
    return _row_to_out(row) if row else None


def list_for_profile(conn: sqlite3.Connection, profile_id: str) -> list[CoverLetterOut]:
    rows = conn.execute(f"{_SELECT} WHERE l.profile_id = ? ORDER BY l.created_at DESC", (profile_id,))
    return [_row_to_out(r) for r in rows]


def update_letter(conn: sqlite3.Connection, letter_id: str, letter: CoverLetter) -> CoverLetterOut:
    with conn:
        conn.execute("INSERT INTO letter_versions SELECT id, letter, ? FROM cover_letters WHERE id = ?",
                     (datetime.now(timezone.utc).isoformat(), letter_id))
        conn.execute("UPDATE cover_letters SET letter = ? WHERE id = ?", (letter.model_dump_json(), letter_id))
    return get(conn, letter_id)


def versions(conn: sqlite3.Connection, letter_id: str) -> list[dict]:
    return [{"letter": CoverLetter.model_validate_json(r["letter"]), "replaced_at": r["replaced_at"]} for r in conn.execute(
        "SELECT letter, replaced_at FROM letter_versions WHERE letter_id = ? ORDER BY replaced_at DESC", (letter_id,))]
