import sqlite3
import uuid
from datetime import datetime, timezone

from app.tailoring.models import FactCheckReport, TailoredCV, TailoredOut


def _row_to_out(row: sqlite3.Row) -> TailoredOut:
    return TailoredOut(
        id=row["id"], profile_id=row["profile_id"], job_id=row["job_id"], company_id=row["company_id"],
        job_title=row["title"], company=row["company"], created_at=row["created_at"],
        cv=TailoredCV.model_validate_json(row["cv"]),
        report=FactCheckReport.model_validate_json(row["report"]),
    )


_SELECT = ("SELECT t.*, coalesce(j.title, c.role) AS title, coalesce(j.company, c.name) AS company FROM tailored_cvs t"
           " LEFT JOIN jobs j ON j.id = t.job_id LEFT JOIN companies c ON c.id = t.company_id")


def create(conn: sqlite3.Connection, profile_id: str, job_id: int | None, cv: TailoredCV, report: FactCheckReport,
           company_id: int | None = None) -> TailoredOut:
    tid = str(uuid.uuid4())
    with conn:
        conn.execute(
            "INSERT INTO tailored_cvs (id, profile_id, job_id, company_id, cv, report, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (tid, profile_id, job_id, company_id, cv.model_dump_json(), report.model_dump_json(),
             datetime.now(timezone.utc).isoformat()),
        )
    return get(conn, tid)


def get(conn: sqlite3.Connection, tailored_id: str) -> TailoredOut | None:
    row = conn.execute(f"{_SELECT} WHERE t.id = ?", (tailored_id,)).fetchone()
    return _row_to_out(row) if row else None


def list_for_profile(conn: sqlite3.Connection, profile_id: str) -> list[TailoredOut]:
    rows = conn.execute(f"{_SELECT} WHERE t.profile_id = ? ORDER BY t.created_at DESC", (profile_id,))
    return [_row_to_out(r) for r in rows]
