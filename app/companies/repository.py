import sqlite3
import uuid
from datetime import datetime, timezone

from pydantic import BaseModel


class CompanyRow(BaseModel):
    id: int
    list_id: str
    name: str
    email: str | None
    website: str | None
    contact_name: str | None
    purpose: str
    role: str | None
    status: str  # suggested / pending / working / drafted / failed / skipped
    outreach_id: str | None
    error: str | None


class CompanyListOut(BaseModel):
    id: str
    profile_id: str
    filename: str | None
    purpose: str
    role: str | None
    created_at: str
    counts: dict[str, int]
    rows: list[CompanyRow] | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_list(conn: sqlite3.Connection, profile_id: str, filename: str | None, purpose: str, role: str | None,
                rows: list[dict], blocked, status: str = "pending") -> str:
    lid, now = str(uuid.uuid4()), _now()
    with conn:
        conn.execute("INSERT INTO company_lists (id, profile_id, filename, purpose, role, created_at)"
                     " VALUES (?, ?, ?, ?, ?, ?)", (lid, profile_id, filename, purpose, role, now))
        for r in rows:
            skip = blocked(r["email"])
            conn.execute(
                "INSERT INTO companies (list_id, profile_id, name, email, website, contact_name, purpose, role,"
                " status, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (lid, profile_id, r["name"], r["email"], r["website"], r["contact_name"], r["purpose"], r["role"],
                 "skipped" if skip else status, "On your do-not-contact list." if skip else r.get("why"), now),
            )
    return lid


def rows(conn: sqlite3.Connection, list_id: str) -> list[CompanyRow]:
    return [CompanyRow(**{k: r[k] for k in CompanyRow.model_fields})
            for r in conn.execute("SELECT * FROM companies WHERE list_id = ? ORDER BY id", (list_id,))]


def get_list(conn: sqlite3.Connection, list_id: str, with_rows: bool = True) -> CompanyListOut | None:
    row = conn.execute("SELECT * FROM company_lists WHERE id = ?", (list_id,)).fetchone()
    if not row:
        return None
    counts = {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM companies WHERE list_id = ? GROUP BY status", (list_id,))}
    return CompanyListOut(**dict(row), counts=counts, rows=rows(conn, list_id) if with_rows else None)


def lists_for_profile(conn: sqlite3.Connection, profile_id: str) -> list[CompanyListOut]:
    ids = [r["id"] for r in conn.execute(
        "SELECT id FROM company_lists WHERE profile_id = ? ORDER BY created_at DESC", (profile_id,))]
    return [get_list(conn, i, with_rows=False) for i in ids]


def next_pending(conn: sqlite3.Connection, list_id: str):
    return conn.execute("SELECT * FROM companies WHERE list_id = ? AND status = 'pending' ORDER BY id LIMIT 1",
                        (list_id,)).fetchone()


def set_status(conn: sqlite3.Connection, company_id: int, status: str, *, outreach_id: str | None = None,
               error: str | None = None) -> None:
    with conn:
        conn.execute("UPDATE companies SET status = ?, outreach_id = coalesce(?, outreach_id), error = ? WHERE id = ?",
                     (status, outreach_id, error, company_id))


def requeue(conn: sqlite3.Connection, list_id: str, statuses: tuple[str, ...]) -> int:
    marks = ", ".join("?" for _ in statuses)
    with conn:
        return conn.execute(f"UPDATE companies SET status = 'pending', error = NULL WHERE list_id = ? AND status IN ({marks})",
                            (list_id, *statuses)).rowcount


def unfinished_lists(conn: sqlite3.Connection) -> list[str]:
    return [r["list_id"] for r in conn.execute(
        "SELECT DISTINCT list_id FROM companies WHERE status IN ('pending', 'working')")]
