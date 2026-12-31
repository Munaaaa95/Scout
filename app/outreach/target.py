"""What an email or cover letter is about: a posted job, or a company from an uploaded list.

`purpose` is what the candidate is asking for: a job, an internship, or a SIWES
placement. For companies without a posting the email says exactly that, so one
email is both the inquiry and the cold email.
"""

import re
from dataclasses import dataclass
from typing import Literal

from app.jobs.models import JobOut

Purpose = Literal["job", "internship", "siwes"]
PURPOSES = ("job", "internship", "siwes")

SOURCE_NAMES = {"myjobmag": "MyJobMag", "hotnigerianjobs": "HotNigerianJobs", "himalayas": "Himalayas"}


@dataclass
class Target:
    kind: Literal["job", "company"]
    purpose: Purpose
    company: str | None
    role: str | None = None  # the posted title, or the role/area asked about
    description: str = ""  # the job posting text, if any
    url: str | None = None  # the posting, or the company website
    source: str | None = None  # where the posting was found
    job_id: int | None = None
    company_id: int | None = None

    @property
    def key(self) -> str:
        return f"job-{self.job_id}" if self.kind == "job" else f"company-{self.company_id}"

    @property
    def label(self) -> str:
        """What's being applied or asked for, in words: 'Backend Engineer role', 'SIWES placement'."""
        if self.purpose == "siwes":
            return "SIWES placement" + (f" in {self.role}" if self.role and self.kind == "company" else "")
        if self.purpose == "internship":
            if self.kind == "job":
                return f"{self.role} role" if self.role else "internship"
            return f"{self.role} internship" if self.role else "internship"
        return f"{self.role} role" if self.role else "role"

    @property
    def found_on(self) -> str | None:
        """Where the candidate found the posting, for a cover letter's opening."""
        if self.kind != "job" or not self.source or self.source in ("web search", "added by you"):
            return None
        if self.source in SOURCE_NAMES:
            return SOURCE_NAMES[self.source]
        return f"{self.company}'s careers page" if self.company else None

    def payload(self) -> dict:
        """For prompts."""
        return {
            "type": "posted job" if self.kind == "job" else "company with no posting (unsolicited)",
            "asking_for": {"job": "a job", "internship": "an internship", "siwes": "a SIWES placement"}[self.purpose],
            "role_or_area": self.role, "company": self.company, "posting": self.description[:6000] or None,
        }


def purpose_of_job(job: JobOut) -> Purpose:
    text = f"{job.title}\n{job.description}"
    if re.search(r"\bsiwes\b|industrial (training|attachment)", text, re.I):
        return "siwes"
    if re.search(r"\bintern(ship)?s?\b", job.title, re.I):
        return "internship"
    return "job"


def from_job(job: JobOut) -> Target:
    return Target(kind="job", purpose=purpose_of_job(job), company=job.company, role=job.title,
                  description=job.description, url=job.url, source=job.source, job_id=job.id)


def from_company(row) -> Target:
    """From a `companies` row."""
    return Target(kind="company", purpose=row["purpose"], company=row["name"], role=row["role"],
                  url=row["website"], company_id=row["id"])


class TargetNotFound(LookupError):
    pass


def load_target(conn, profile_id: str, job_id: int | None, company_id: int | None) -> Target:
    """The job or uploaded company to write about. Raises TargetNotFound."""
    from app.jobs import repository as jobs

    if job_id is not None:
        job = jobs.get(conn, job_id)
        if not job:
            raise TargetNotFound("Job not found.")
        return from_job(job)
    row = conn.execute("SELECT * FROM companies WHERE id = ? AND profile_id = ?", (company_id, profile_id)).fetchone()
    if not row:
        raise TargetNotFound("Company not found for this profile.")
    return from_company(row)
