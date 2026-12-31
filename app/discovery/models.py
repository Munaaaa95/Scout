from typing import Literal

from pydantic import BaseModel, Field, model_validator


# ---------- what Gemini returns ----------

class LeadDraft(BaseModel):
    statement_id: int = Field(description="The id of the statement this comes from.")
    kind: Literal["posting", "company"] = Field(
        description="posting: an open role the statement names. company: an employer worth contacting, with no role named.")
    title: str | None = Field(None, description="The job title exactly as the statement gives it. Null for a company.")
    company: str = Field(description="The employer's name exactly as the statement gives it.")
    location: str | None = Field(None, description="As stated, or null.")
    remote: bool | None = Field(None, description="Only if the statement says so.")


class LeadBatch(BaseModel):
    leads: list[LeadDraft]


class JobPostingDraft(BaseModel):
    """A pasted or fetched job posting. Nothing inferred."""

    is_job_posting: bool = Field(description="False if the text isn't a job, internship or placement advert.")
    title: str | None = Field(None, description="As written.")
    company: str | None = Field(None, description="As written; null if the text doesn't name the employer.")
    location: str | None = None
    remote: bool | None = Field(None, description="Only if stated.")
    employment_type: str | None = Field(None, description="e.g. Full time, Internship, Contract; only if stated.")
    salary: str | None = Field(None, description="As written, only if stated.")


# ---------- API ----------

class AddJobRequest(BaseModel):
    url: str | None = Field(None, max_length=2000)
    text: str | None = Field(None, max_length=50_000)

    @model_validator(mode="after")
    def _one(self):
        if bool((self.url or "").strip()) == bool((self.text or "").strip()):
            raise ValueError("Give either a link or the text of the posting.")
        return self


class RunResult(BaseModel):
    queries: list[str] = []
    board_jobs: int = 0  # new jobs from the feeds and company boards
    remote_jobs: int = 0  # new remote jobs from Himalayas
    web_jobs: int = 0  # openings found by the web search
    companies: int = 0  # employers suggested with no posting
    matches: int = 0  # jobs scoring 55 or more for this profile
    problems: list[str] = []


class DiscoveryRun(BaseModel):
    id: int
    status: Literal["running", "done", "failed"]
    step: str
    result: RunResult
    started_at: str
    finished_at: str | None
