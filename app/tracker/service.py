"""Where each application stands, from what Scout has done plus the outcome you record.

An application is a posted job or an uploaded company. Its stage is the furthest of:
found -> matched -> started (CV tailored or cover letter written) -> email drafted
-> email approved -> email sent, unless you've recorded an outcome (applied, replied,
interview, offer, rejected, no response, withdrawn), which takes precedence.
"""

import sqlite3
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel

from app.jobs.repository import row_to_job
from app.outreach.target import from_job

Outcome = Literal["applied", "replied", "interview", "offer", "rejected", "no_response", "withdrawn"]
FINISHED = {"offer", "rejected", "no_response", "withdrawn"}
STAGES = {
    "failed": "Research failed", "skipped": "Skipped", "found": "Found", "matched": "Matched",
    "started": "Application started", "email_drafted": "Email drafted", "email_approved": "Email approved",
    "email_sent": "Email sent", "applied": "Applied", "replied": "Replied", "interview": "Interviewing",
    "offer": "Offer", "rejected": "Rejected", "no_response": "No response", "withdrawn": "Withdrawn",
}
MIN_MATCH = 55  # 'possible' or better


class TrackerRow(BaseModel):
    target: str
    kind: str  # job / company
    company: str | None
    title: str | None
    purpose: str
    source: str | None
    url: str | None
    match_score: int | None = None
    verdict: str | None = None
    tailored_cv_id: str | None = None
    cover_letter_id: str | None = None
    outreach_id: str | None = None
    email_status: str | None = None
    email_to: str | None = None
    approved_by: str | None = None
    sent_at: str | None = None
    email_error: str | None = None
    list_status: str | None = None  # for uploaded companies: pending / working / drafted / failed / skipped
    list_error: str | None = None
    outcome: Outcome | None = None
    notes: str | None = None
    stage: str
    stage_label: str
    finished: bool
    updated_at: str | None = None
    follow_up_due: bool = False
    saved: bool = False


class Tracker(BaseModel):
    counts: dict[str, int]
    finished: int
    rows: list[TrackerRow]


_EMAIL_RANK = {"sent": 5, "sending": 4, "approved": 3, "draft": 2, "discarded": 0}


def _latest_email(conn, profile_id: str) -> dict[str, sqlite3.Row]:
    best: dict[str, sqlite3.Row] = {}
    for r in conn.execute("SELECT * FROM outreach WHERE profile_id = ? ORDER BY created_at", (profile_id,)):
        key = f"job-{r['job_id']}" if r["job_id"] is not None else f"company-{r['company_id']}"
        cur = best.get(key)
        if cur is None or _EMAIL_RANK[r["status"]] >= _EMAIL_RANK[cur["status"]]:
            best[key] = r
    return best


def _latest(conn, sql: str, profile_id: str) -> dict[str, str]:
    out = {}
    for r in conn.execute(sql, (profile_id,)):
        out[r["k"]] = r["id"]  # ordered by created_at, so the newest wins
    return out


def build(conn: sqlite3.Connection, profile_id: str) -> Tracker:
    emails = _latest_email(conn, profile_id)
    cvs = _latest(conn, "SELECT CASE WHEN job_id IS NOT NULL THEN 'job-' || job_id ELSE 'company-' || company_id"
                        " END AS k, id FROM tailored_cvs WHERE profile_id = ? ORDER BY created_at", profile_id)
    letters = _latest(conn, "SELECT CASE WHEN job_id IS NOT NULL THEN 'job-' || job_id ELSE 'company-' || company_id"
                            " END AS k, id FROM cover_letters WHERE profile_id = ? ORDER BY created_at", profile_id)
    outcomes = {r["target"]: r for r in conn.execute("SELECT * FROM tracker_outcomes WHERE profile_id = ?", (profile_id,))}
    matches = {f"job-{r['job_id']}": r for r in conn.execute("SELECT * FROM matches WHERE profile_id = ?", (profile_id,))}

    job_keys = {k for k, m in matches.items() if m["score"] >= MIN_MATCH}
    decided = {f"job-{r['job_id']}": r["decision"] for r in conn.execute(
        "SELECT * FROM job_decisions WHERE profile_id = ?", (profile_id,))}
    job_keys = {k for k in job_keys if decided.get(k) != "hidden"} | {k for k, d in decided.items() if d == "saved"}
    job_keys |= {k for k in [*emails, *cvs, *letters, *outcomes] if k.startswith("job-")}
    rows: list[TrackerRow] = []
    for key in job_keys:
        job = conn.execute("SELECT * FROM jobs WHERE id = ?", (int(key[4:]),)).fetchone()
        if not job:
            continue
        t = from_job(row_to_job(job))
        m = matches.get(key)
        rows.append(_row(key, "job", t.company, t.role, t.purpose, job["source"], job["url"], emails.get(key),
                         cvs.get(key), letters.get(key), outcomes.get(key), m,
                         None, None, job["first_seen"]))
    for c in conn.execute("SELECT * FROM companies WHERE profile_id = ? ORDER BY id", (profile_id,)):
        key = f"company-{c['id']}"
        rows.append(_row(key, "company", c["name"], c["role"], c["purpose"], "your list", c["website"],
                         emails.get(key), cvs.get(key), letters.get(key), outcomes.get(key), None,
                         c["status"], c["error"], c["created_at"]))
    due = _follow_ups_due(conn, profile_id)
    for r in rows:
        r.saved = decided.get(r.target) == "saved"
        r.follow_up_due = r.outreach_id in due
    rows.sort(key=lambda r: r.updated_at or "", reverse=True)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r.stage] = counts.get(r.stage, 0) + 1
    return Tracker(counts=counts, finished=sum(r.finished for r in rows), rows=rows)


def _follow_ups_due(conn, profile_id: str) -> set[str]:
    """Sent emails (the latest per application) that may be followed up now."""
    from app.outreach import repository as outreach
    from app.outreach.after_sending import why_not

    sent = [r for r in _latest_email(conn, profile_id).values() if r["status"] == "sent"]
    return {r["id"] for r in sent if why_not(conn, outreach.get(conn, r["id"])) is None}


def _row(key, kind, company, title, purpose, source, url, email, cv_id, letter_id, outcome, match,
         list_status, list_error, created) -> TrackerRow:
    times = [created]
    if email is not None and email["status"] != "discarded":
        stage = {"draft": "email_drafted", "approved": "email_approved", "sending": "email_approved",
                 "sent": "email_sent"}[email["status"]]
        times.append(email["updated_at"])
    elif cv_id or letter_id:
        stage = "started"
    elif list_status in ("failed", "skipped"):
        stage = list_status
    elif match is not None:
        stage = "matched"
        times.append(match["created_at"])
    else:
        stage = "found"
    if outcome is not None and outcome["outcome"]:
        stage = outcome["outcome"]
        times.append(outcome["updated_at"])
    return TrackerRow(
        target=key, kind=kind, company=company, title=title, purpose=purpose, source=source, url=url,
        match_score=match["score"] if match else None, verdict=match["verdict"] if match else None,
        tailored_cv_id=cv_id, cover_letter_id=letter_id,
        outreach_id=email["id"] if email is not None else None,
        email_status=email["status"] if email is not None else None,
        email_to=email["to_email"] if email is not None else None,
        approved_by=email["approved_by"] if email is not None else None,
        sent_at=email["sent_at"] if email is not None else None,
        email_error=email["error"] if email is not None else None,
        list_status=list_status, list_error=list_error,
        outcome=outcome["outcome"] if outcome is not None else None,
        notes=outcome["notes"] if outcome is not None else None,
        stage=stage, stage_label=STAGES[stage], finished=stage in FINISHED,
        updated_at=max(t for t in times if t),
    )


def set_outcome(conn: sqlite3.Connection, profile_id: str, target: str, outcome: str | None, notes: str | None) -> None:
    with conn:
        conn.execute(
            "INSERT INTO tracker_outcomes (profile_id, target, outcome, notes, updated_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (profile_id, target) DO UPDATE SET outcome = excluded.outcome, notes = excluded.notes,"
            " updated_at = excluded.updated_at",
            (profile_id, target, outcome, notes, datetime.now(timezone.utc).isoformat()),
        )
