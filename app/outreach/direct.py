"""Write to someone when an email address is all you have: no posting, no website needed.

If they're hiring, it's kept as a job you added, so a CV can be tailored and attached. If you're only asking
whether there's an opening, it's kept as a company, and the email never claims a vacancy.
"""

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import llm
from app.companies import repository as companies
from app.deps import confirmed_profile, get_conn
from app.discovery.postings import norm
from app.jobs import repository as jobs
from app.jobs.models import Job
from app.matching import repository as matches
from app.outreach import contacts, queue, repository
from app.outreach.models import EmailAddress, OutreachOut
from app.outreach.target import Purpose, load_target
from app.tailoring.models import TailorRequest
from app.tailoring.router import create as tailor_cv

router = APIRouter(tags=["outreach"])
LIST_NAME = "Companies you emailed directly"
KIND = {"job": None, "internship": "Internship", "siwes": "SIWES"}


class DirectEmail(BaseModel):
    to: EmailAddress
    company: str = Field(min_length=1, max_length=200, pattern=r"\S")
    role: str = Field(min_length=1, max_length=100, pattern=r"\S", description="Job title, or the area of work.")
    purpose: Purpose = "job"
    hiring: bool = Field(False, description="True if you know they're hiring for this. Otherwise the email asks whether they are.")
    details: str | None = Field(None, max_length=12_000, description="Anything you know: an advert's text, a message, who told you.")
    to_name: str | None = Field(None, max_length=100, description="How to greet them, e.g. 'Ms Okafor'.")
    website: str | None = Field(None, max_length=500)
    asked_for_cv: bool = Field(False, description="They asked for a CV: tailor one and attach it. Only when hiring.")


def _job(conn: sqlite3.Connection, profile_id: str, b: DirectEmail) -> int:
    job = Job(source="added by you", external_id=f"direct:{b.to.lower()}|{norm(b.company)}|{norm(b.role)}|{b.purpose}",
              title=b.role.strip(), company=b.company.strip(), url="", employment_type=KIND[b.purpose],
              description=(b.details or "").strip() or f"{b.role.strip()} at {b.company.strip()}")
    job_id = jobs.add_own(conn, job)
    matches.decide(conn, profile_id, job_id, "saved")
    return job_id


def _company(conn: sqlite3.Connection, profile_id: str, b: DirectEmail, website: str | None) -> int:
    """A row for this company; the same one if an earlier try failed."""
    row = conn.execute(
        "SELECT id FROM companies WHERE profile_id = ? AND lower(name) = lower(?) AND lower(email) = lower(?) AND role = ? AND purpose = ?"
        " AND outreach_id IS NULL AND status = 'failed'", (profile_id, b.company.strip(), b.to, b.role.strip(), b.purpose)).fetchone()
    if row:
        company_id = row["id"]
    else:
        list_id = companies.create_list(conn, profile_id, LIST_NAME, b.purpose, b.role.strip(), [
            {"name": b.company.strip(), "email": b.to, "website": website, "contact_name": b.to_name, "purpose": b.purpose,
             "role": b.role.strip()}], blocked=lambda e: False, status="working")
        company_id = conn.execute("SELECT id FROM companies WHERE list_id = ?", (list_id,)).fetchone()["id"]
    with conn:
        conn.execute("UPDATE companies SET status = 'working', error = NULL, website = ?, contact_name = ?, notes = ? WHERE id = ?",
                     (website, b.to_name, (b.details or "").strip() or None, company_id))
    return company_id


@router.post("/profiles/{profile_id}/direct-emails", response_model=OutreachOut, status_code=201,
             summary="Draft an email to an address you have, with no posting needed")
async def create(profile_id: str, body: DirectEmail, conn: sqlite3.Connection = Depends(get_conn)) -> OutreachOut:
    profile = confirmed_profile(conn, profile_id)
    if repository.is_blocked(conn, body.to):
        raise HTTPException(409, f"{body.to} is on your do-not-contact list.")
    contact = await contacts.check(body.to, "you")
    if contact.status == "invalid":  # say so before spending time on a draft
        raise HTTPException(400, contact.detail)
    website = (body.website or "").strip() or None
    if website and "://" not in website:
        website = f"https://{website}"
    body.to_name = (body.to_name or "").strip() or None

    company_id = job_id = None
    if body.hiring:
        job_id = _job(conn, profile_id, body)
    else:
        company_id = _company(conn, profile_id, body, website)
    try:
        cv_id = None
        if body.hiring and body.asked_for_cv:
            cv_id = repository.latest_tailored_cv(conn, profile_id, job_id) or (await tailor_cv(profile_id, TailorRequest(job_id=job_id), conn)).id
        o = await queue.draft_outreach(conn, profile, load_target(conn, profile_id, job_id, company_id), to=body.to, to_source="you",
                                       to_name=body.to_name, company_url=website, tailored_cv_id=cv_id, cv_requested=bool(cv_id))
    except BaseException as exc:  # includes the page being closed: don't leave it marked as working
        if company_id:
            reason = getattr(exc, "detail", None) or getattr(exc, "message", None) or str(exc) or "Interrupted."
            companies.set_status(conn, company_id, "failed", error=str(reason))
        if isinstance(exc, queue.OutreachError):
            raise HTTPException(exc.status, exc.message) from exc
        if isinstance(exc, llm.LLMError):
            raise HTTPException(503 if isinstance(exc, llm.LLMRateLimited) else 502, str(exc)) from exc
        raise
    if company_id:
        companies.set_status(conn, company_id, "drafted", outreach_id=o.id)
    return o
