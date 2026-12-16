from pydantic import BaseModel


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


class SourceResult(BaseModel):
    source: str
    fetched: int = 0
    error: str | None = None


class RefreshResult(BaseModel):
    sources: list[SourceResult]
    new: int
    updated: int
