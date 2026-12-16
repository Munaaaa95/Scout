from typing import Literal

from pydantic import BaseModel, Field

from app.jobs.models import JobOut

Verdict = Literal["strong", "possible", "weak"]


class Assessment(BaseModel):
    """Gemini's judgement of one job against the candidate."""

    job_id: int
    best_role: str | None = Field(
        None, description="If the posting lists several roles, the one that fits the candidate best."
    )
    score: int = Field(description="0-100 fit score, using the bands in the instructions.")
    verdict: Verdict
    reasons: list[str] = Field(description="Why it fits, each citing evidence from the CV. 1-3 items.")
    gaps: list[str] = Field(
        description="Stated requirements or preference conflicts the CV does not cover. Empty if none."
    )


class AssessmentBatch(BaseModel):
    assessments: list[Assessment]


class MatchRequest(BaseModel):
    shortlist: int = Field(30, ge=1, le=100, description="How many shortlisted jobs Gemini should score.")
    rescore: bool = Field(False, description="Score again even if a job was already scored for this profile.")


class MatchRunResult(BaseModel):
    eligible: int  # jobs that passed freshness and location filters
    shortlisted: int
    scored: int
    already_scored: int
    failed: int
    errors: list[str] = []


class MatchOut(BaseModel):
    job: JobOut
    score: int
    verdict: Verdict
    best_role: str | None
    reasons: list[str]
    gaps: list[str]
    matched_at: str
