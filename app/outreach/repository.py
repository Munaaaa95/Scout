import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from app.outreach.models import BlockedOut, CompanyResearch, EmailReport, OutreachOut

_SELECT = (
    "SELECT o.*, coalesce(j.title, c.role) AS title, coalesce(j.company, c.name) AS company_name,"
    " coalesce(j.url, c.website) AS url FROM outreach o"
    " LEFT JOIN jobs j ON j.id = o.job_id LEFT JOIN companies c ON c.id = o.company_id"
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_out(row: sqlite3.Row) -> OutreachOut:
    return OutreachOut(
        id=row["id"], profile_id=row["profile_id"],
        target=f"job-{row['job_id']}" if row["job_id"] is not None else f"company-{row['company_id']}",
        job_id=row["job_id"], company_id=row["company_id"], purpose=row["purpose"],
        job_title=row["title"], company=row["company_name"], job_url=row["url"],
        tailored_cv_id=row["tailored_cv_id"], cover_letter_id=row["cover_letter_id"], to=row["to_email"], to_source=row["to_source"],
        subject=row["subject"], body=row["body"], status=row["status"], approved_by=row["approved_by"],
        research=CompanyResearch.model_validate_json(row["research"]),
        report=EmailReport.model_validate_json(row["report"]),
        gmail_draft_id=row["gmail_draft_id"], gmail_message_id=row["gmail_message_id"], error=row["error"],
        created_at=row["created_at"], updated_at=row["updated_at"],
        approved_at=row["approved_at"], sent_at=row["sent_at"], follow_up_of=row["follow_up_of"],
    )


def create(
    conn: sqlite3.Connection, *, profile_id: str, job_id: int | None, company_id: int | None, purpose: str,
    tailored_cv_id: str | None, cover_letter_id: str | None, to: str | None, to_source: str | None,
    subject: str, body: str, research: CompanyResearch, report: EmailReport,
    follow_up_of: str | None = None,
) -> OutreachOut:
    oid, created = str(uuid.uuid4()), now()
    with conn:
        conn.execute(
            "INSERT INTO outreach (id, profile_id, job_id, company_id, purpose, tailored_cv_id, cover_letter_id,"
            " to_email, to_source, subject, body, research, report, status, created_at, updated_at, follow_up_of)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?)",
            (oid, profile_id, job_id, company_id, purpose, tailored_cv_id, cover_letter_id, to, to_source,
             subject, body, research.model_dump_json(), report.model_dump_json(), created, created, follow_up_of),
        )
    return get(conn, oid)


def get(conn: sqlite3.Connection, outreach_id: str) -> OutreachOut | None:
    row = conn.execute(f"{_SELECT} WHERE o.id = ?", (outreach_id,)).fetchone()
    return _row_to_out(row) if row else None


def list_for_profile(conn: sqlite3.Connection, profile_id: str, status: str | None = None) -> list[OutreachOut]:
    sql, params = f"{_SELECT} WHERE o.profile_id = ?", [profile_id]
    if status:
        sql += " AND o.status = ?"
        params.append(status)
    return [_row_to_out(r) for r in conn.execute(sql + " ORDER BY o.created_at DESC", params)]


def update(conn: sqlite3.Connection, outreach_id: str, **fields) -> OutreachOut | None:
    """Set columns (to_email, subject, body, status, ...). Always bumps updated_at."""
    fields["updated_at"] = now()
    sets = ", ".join(f"{k} = ?" for k in fields)
    with conn:
        if "subject" in fields or "body" in fields:  # keep the wording being replaced
            conn.execute("INSERT INTO outreach_versions SELECT id, subject, body, ? FROM outreach WHERE id = ?", (now(), outreach_id))
        conn.execute(f"UPDATE outreach SET {sets} WHERE id = ?", (*fields.values(), outreach_id))
    return get(conn, outreach_id)


def transition(conn: sqlite3.Connection, outreach_id: str, from_status: str, to_status: str, **fields) -> bool:
    """Change status only if it's still `from_status`. False if someone else got there first."""
    fields.update(status=to_status, updated_at=now())
    sets = ", ".join(f"{k} = ?" for k in fields)
    with conn:
        cur = conn.execute(
            f"UPDATE outreach SET {sets} WHERE id = ? AND status = ?", (*fields.values(), outreach_id, from_status)
        )
    return cur.rowcount == 1


def versions(conn: sqlite3.Connection, outreach_id: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT subject, body, replaced_at FROM outreach_versions WHERE outreach_id = ? ORDER BY replaced_at DESC", (outreach_id,))]


def follow_ups(conn: sqlite3.Connection, first_id: str) -> list[OutreachOut]:
    return [_row_to_out(r) for r in conn.execute(
        f"{_SELECT} WHERE o.follow_up_of = ? AND o.status != 'discarded' ORDER BY o.created_at", (first_id,))]


def save_reply(conn: sqlite3.Connection, outreach_id: str, text: str, label: str, summary: str, answer: str | None, at: str) -> None:
    with conn:
        conn.execute("INSERT INTO replies VALUES (?, ?, ?, ?, ?, ?)", (outreach_id, text, label, summary, answer, at))


def replies(conn: sqlite3.Connection, outreach_id: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT label, summary, answer, received_at FROM replies WHERE outreach_id = ? ORDER BY received_at DESC", (outreach_id,))]


def recover_interrupted(conn: sqlite3.Connection, message: str) -> int:
    """Emails left in 'sending' when Scout stopped go back to approved, for a person to check. Returns how many."""
    with conn:
        return conn.execute(
            "UPDATE outreach SET status = 'approved', auto_retry = 0, error = ?, updated_at = ?"
            " WHERE status = 'sending'", (message, now())).rowcount


def waiting_for_retry(conn: sqlite3.Connection) -> list[str]:
    """Ids of auto-approved emails that couldn't be sent yet, oldest first."""
    return [r["id"] for r in conn.execute(
        "SELECT id FROM outreach WHERE status = 'approved' AND approved_by = 'auto-send' AND auto_retry = 1"
        " ORDER BY approved_at")]


def sent_in_last_day(conn: sqlite3.Connection) -> int:
    """Emails sent in the last 24 hours, counting any being sent right now."""
    since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    return conn.execute(
        "SELECT COUNT(*) FROM outreach WHERE (status = 'sent' AND sent_at >= ?) OR status = 'sending'", (since,)
    ).fetchone()[0]


def already_sent(conn: sqlite3.Connection, o: OutreachOut) -> bool:
    """Has this address already had an email about this job, or (no posting) about this request?"""
    if o.follow_up_of:
        return False  # after_sending limits follow-ups
    if o.job_id is not None:
        where, params = "job_id = ?", [o.job_id]
    else:
        where, params = "job_id IS NULL AND purpose = ?", [o.purpose]
    row = conn.execute(
        f"SELECT 1 FROM outreach WHERE {where} AND lower(to_email) = lower(?) AND status IN ('sent', 'sending')"
        " AND id != ?", (*params, o.to, o.id),
    ).fetchone()
    return row is not None


def latest_tailored_cv(conn: sqlite3.Connection, profile_id: str, job_id: int) -> str | None:
    row = conn.execute(
        "SELECT id FROM tailored_cvs WHERE profile_id = ? AND job_id = ? ORDER BY created_at DESC LIMIT 1",
        (profile_id, job_id),
    ).fetchone()
    return row["id"] if row else None


def latest_cover_letter(conn: sqlite3.Connection, profile_id: str, job_id: int | None,
                        company_id: int | None) -> str | None:
    col, value = ("job_id", job_id) if job_id is not None else ("company_id", company_id)
    row = conn.execute(
        f"SELECT id FROM cover_letters WHERE profile_id = ? AND {col} = ? ORDER BY created_at DESC LIMIT 1",
        (profile_id, value),
    ).fetchone()
    return row["id"] if row else None


def match_reasons(conn: sqlite3.Connection, profile_id: str, job_id: int | None) -> list[str]:
    if job_id is None:
        return []
    row = conn.execute("SELECT reasons FROM matches WHERE profile_id = ? AND job_id = ?", (profile_id, job_id)).fetchone()
    return json.loads(row["reasons"]) if row else []


# ---------- do-not-contact list ----------

def block(conn: sqlite3.Connection, address: str, reason: str | None) -> BlockedOut:
    address = address.strip().lower()
    with conn:
        conn.execute("INSERT OR REPLACE INTO do_not_contact (address, reason, created_at) VALUES (?, ?, ?)",
                     (address, reason, now()))
    return BlockedOut(address=address, reason=reason, created_at=now())


def unblock(conn: sqlite3.Connection, address: str) -> bool:
    with conn:
        return conn.execute("DELETE FROM do_not_contact WHERE address = ?", (address.strip().lower(),)).rowcount == 1


def blocked_list(conn: sqlite3.Connection) -> list[BlockedOut]:
    return [BlockedOut(**dict(r)) for r in conn.execute("SELECT * FROM do_not_contact ORDER BY created_at DESC")]


def is_blocked(conn: sqlite3.Connection, address: str | None) -> bool:
    """Blocked if the address itself or its whole domain is on the list."""
    if not address:
        return False
    address = address.strip().lower()
    domain = "@" + address.rsplit("@", 1)[-1]
    return conn.execute("SELECT 1 FROM do_not_contact WHERE address IN (?, ?)", (address, domain)).fetchone() is not None
