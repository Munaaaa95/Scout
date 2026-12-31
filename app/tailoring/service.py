"""Tailor the CV to a posted job, or to a company with no posting, and store it."""

import sqlite3

from app import audit
from app.jobs import repository as jobs
from app.jobs.models import JobOut
from app.outreach.models import CompanyResearch
from app.outreach.target import Target
from app.profile import repository as profiles
from app.profile.models import ProfileOut
from app.tailoring import repository
from app.tailoring.models import TailoredOut
from app.tailoring.tailor import tailor


def as_job(target: Target, research: CompanyResearch | None = None) -> JobOut:
    """What's known about a company with no posting, in the shape of one."""
    known = [f"There is no posting. The candidate is asking {target.company} for a {target.label}.", target.notes]
    if research:
        known += [research.about, *(f.text for f in research.facts)]
    return JobOut(id=0, source="company", external_id="", title=target.role or target.label, company=target.company,
                  description="\n".join(filter(None, known)), url=target.url or "", first_seen="", last_seen="")


async def make(conn: sqlite3.Connection, profile: ProfileOut, target: Target, research: CompanyResearch | None = None) -> TailoredOut:
    """Raises LLMError, including when the fact-check fails: Scout never returns a CV it couldn't verify."""
    job = jobs.get(conn, target.job_id) if target.job_id is not None else as_job(target, research)
    cv, report = await tailor(
        profile.profile, profiles.get_raw_text(conn, profile.id) or "", job, profile.portfolio,
        profile.fact_ids, profile.preferences.cv_conventions, profile.preferences.story,
    )
    audit.record(conn, profile.id, "Tailored a CV", f"{job.title} at {job.company or 'unknown company'}")
    return repository.create(conn, profile.id, target.job_id, cv, report, company_id=target.company_id)
