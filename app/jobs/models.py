import re
from typing import Literal

from pydantic import BaseModel, computed_field

SIWES = re.compile(r"\bsiwes\b|\bindustrial (training|attachment)\b|\bI\.?T\.? students?\b", re.I)
INTERN = re.compile(r"\bintern(ship)?s?\b", re.I)


class Job(BaseModel):
    """A job listing as fetched from a source, normalised across sources."""

    source: str  # e.g. "myjobmag", "hotnigerianjobs", "greenhouse:moniepoint"
    external_id: str  # the source's own id for the listing
    title: str
    url: str  # always link back to the original listing
    company: str | None = None
    location: str | None = None
    remote: bool | None = None
    employment_type: str | None = None
    experience: str | None = None
    salary: str | None = None
    description: str = ""  # plain text
    posted_at: str | None = None  # ISO 8601


class JobOut(Job):
    id: int
    first_seen: str
    last_seen: str

    @computed_field
    @property
    def student(self) -> Literal["siwes", "internship"] | None:
        """Is this for students or interns?"""
        if self.source == "added by you" and self.employment_type in ("Internship", "SIWES"):
            return self.employment_type.lower()
        if SIWES.search(self.title) or SIWES.search(self.description):
            return "siwes"
        return "internship" if INTERN.search(self.title) else None

    @computed_field
    @property
    def apply_email(self) -> str | None:
        """The employer's address printed in the posting, if there is one."""
        from app.outreach.research import find_recipients  # imported here because it imports this module

        return next(iter(find_recipients(self.description)), None) if "@" in self.description else None


class SourceResult(BaseModel):
    source: str
    fetched: int = 0
    error: str | None = None


class RefreshResult(BaseModel):
    sources: list[SourceResult]
    new: int
    updated: int
