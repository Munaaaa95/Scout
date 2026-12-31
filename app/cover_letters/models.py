from pydantic import BaseModel, Field, model_validator

from app.outreach.models import EmailParagraphDraft, RemovedSentence, SentenceBasis

# ---------- what Gemini writes ----------


class CoverLetterDraft(BaseModel):
    opening: list[str] = Field(
        description="1-3 sentences: why the candidate is writing, the exact role or opportunity, and why this "
                    "employer and role, using a specific, true detail if available.")
    body: list[EmailParagraphDraft] = Field(
        description="1-2 short paragraphs: one or two specific examples from the profile that match stated "
                    "requirements, each connected to the skill it shows. Don't repeat the whole CV.")
    interest: str = Field(description="One sentence restating interest and the value the candidate would add.")
    notes: list[str] = Field(default_factory=list)


# ---------- what Scout stores and renders ----------


class CoverLetter(BaseModel):
    full_name: str
    contact: list[str] = []
    date: str
    recipient: list[str] = []  # e.g. ["Ms Okafor", "Acme Ltd"]
    greeting: str  # "Dear Ms Okafor:" or "Dear Hiring Team:"
    paragraphs: list[str]
    closing: str = "Sincerely,"


class LetterReport(BaseModel):
    basis: list[SentenceBasis] = []  # what each checked sentence relies on
    removed: list[RemovedSentence] = []
    notes: list[str] = []
    warnings: list[str] = []


class CoverLetterOut(BaseModel):
    id: str
    profile_id: str
    target: str
    job_id: int | None
    company_id: int | None
    purpose: str
    title: str | None
    company: str | None
    created_at: str
    letter: CoverLetter
    report: LetterReport


class CoverLetterRequest(BaseModel):
    job_id: int | None = None
    company_id: int | None = None
    to_name: str | None = Field(None, max_length=60, pattern=r"^[^\n\r:,]+$",
                                description="e.g. 'Ms Okafor'. Default greeting: 'Dear Hiring Team:'.")

    @model_validator(mode="after")
    def _one_target(self):
        if (self.job_id is None) == (self.company_id is None):
            raise ValueError("Give exactly one of job_id or company_id.")
        return self


class CoverLetterEdit(BaseModel):
    greeting: str | None = Field(None, min_length=1, max_length=80)
    recipient: list[str] | None = None
    paragraphs: list[str] | None = Field(None, min_length=1)
