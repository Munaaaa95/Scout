"""Cold emails: company research, the drafted email, its fact-check report, and the review queue."""
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

EMAIL_PATTERN = r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$"
EmailAddress = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=EMAIL_PATTERN)]

# ---------- what Gemini writes ----------


class _Fact(BaseModel):
    text: str = Field(description="One fact about the company, as the source states it.")
    source_ids: list[str] = Field(description="Ids of the sources that state it.")


class ResearchDraft(BaseModel):
    about: str | None = Field(None, description="One or two sentences on what the company does, from the sources.")
    facts: list[_Fact] = Field(
        default_factory=list,
        description="Up to 6 specific facts (products, customers, markets, mission, engineering work) a candidate "
                    "could mention to show they know the company.",
    )


class EmailParagraphDraft(BaseModel):
    sentences: list[str]


class EmailDraft(BaseModel):
    opening: list[str] = Field(
        description="1-2 sentences: who the candidate is, with their strongest true credentials.")
    connection: list[str] = Field(
        default_factory=list,
        description="2-3 sentences: why this company in particular. A specific thing it does, and how that relates to something "
                    "the candidate has done. Empty if nothing specific is known about the company.")
    proof: list[EmailParagraphDraft] = Field(
        description="1-3 short paragraphs of 1-4 sentences: the candidate's most relevant and most memorable true work, told as a story.")
    fit: str | None = Field(None, description="One sentence: what the candidate would bring to this company, naming their real strengths.")
    ask: str = Field(description="Exactly one clear, low-pressure ask.")
    notes: list[str] = Field(default_factory=list, description="Briefly, what the email leads with and why.")


# ---------- what Scout stores ----------


class CompanyFact(BaseModel):
    text: str
    source_url: str


class ContactCheck(BaseModel):
    status: Literal["valid", "risky", "invalid", "unknown"]
    confidence: int  # 0-100
    detail: str


class CompanyResearch(BaseModel):
    website: str | None = None
    pages_read: list[str] = []
    site_error: str | None = None  # why the website couldn't be read, if it couldn't
    about: str | None = None
    about_basis: Literal["sourced", "inferred"] = "inferred"  # inferred: Scout's own summary. Every fact below is sourced.
    facts: list[CompanyFact] = []
    recipients_found: list[str] = []  # addresses printed in the job posting
    contacts: list[CompanyFact] = []  # general addresses printed on the company's own site (text), and the page
    searched: bool = False  # facts came from a Google search (Gemini grounding), not the website


class RemovedSentence(BaseModel):
    text: str
    reason: str


class Evidence(BaseModel):
    quote: str  # found word for word in the source
    source: str  # 'your CV and story', 'the job', 'company research'...
    fact_id: str | None = None  # e.g. exp1-a2, when it's one of your achievements


class SentenceBasis(BaseModel):
    text: str
    evidence: list[Evidence]


class EmailReport(BaseModel):
    basis: list[SentenceBasis] = []  # what each checked sentence relies on
    removed: list[RemovedSentence] = []  # sentences the fact-check took out
    notes: list[str] = []  # the writer's own notes
    warnings: list[str] = []  # things to sort out before sending
    subject_options: list[str] = []  # other subjects you could use
    hold_reasons: list[str] = []  # why auto-send must leave this for you to review


Status = Literal["draft", "approved", "sending", "sent", "discarded"]


class OutreachOut(BaseModel):
    id: str
    profile_id: str
    target: str  # 'job-<id>' or 'company-<id>'
    job_id: int | None
    company_id: int | None
    purpose: str  # job / internship / siwes
    job_title: str | None  # the posted title, or the role/area asked about
    company: str | None
    job_url: str | None  # the posting, or the company website
    tailored_cv_id: str | None
    cover_letter_id: str | None
    siwes_letter_id: str | None = None  # your school's letter, attached when set
    resume_id: str | None = None  # the resume you uploaded, attached when set
    to: str | None
    to_source: str | None
    subject: str
    body: str
    status: Status
    approved_by: str | None  # 'you' or 'auto-send'
    research: CompanyResearch
    report: EmailReport
    gmail_draft_id: str | None
    gmail_message_id: str | None
    error: str | None
    created_at: str
    updated_at: str
    approved_at: str | None
    sent_at: str | None
    follow_up_of: str | None = None
    contact: ContactCheck | None = None
    queued: bool = False  # approved in a batch, and waiting for its turn to go out


# ---------- requests ----------


class OutreachRequest(BaseModel):
    job_id: int | None = Field(None, description="A posted job. Give this or company_id.")
    company_id: int | None = Field(None, description="A company from an uploaded list.")
    tailored_cv_id: str | None = Field(
        None, description="CV to attach. Default: the newest tailored CV for this job, if any."
    )
    to: EmailAddress | None = Field(None, description="Recipient. Default: an address printed in the job posting.")
    company_url: str | None = Field(
        None, description="Company website to research. Default: the recipient's domain, unless it's webmail."
    )
    to_name: str | None = Field(
        None, max_length=60, pattern=r"^[^\n\r,]+$",
        description="How to greet the recipient, e.g. 'Ms Okafor' or 'Dr Bello'. Default: 'Dear Hiring Team,'.")
    attach_cv: bool | None = Field(
        None, description="Default: attach only when the posting asks for a CV by email (the email rules advise "
                          "against attachments on other cold first contacts).")

    @model_validator(mode="after")
    def _one_target(self):
        if (self.job_id is None) == (self.company_id is None):
            raise ValueError("Give exactly one of job_id or company_id.")
        return self


class BlockRequest(BaseModel):
    address: str = Field(description="An email address, or '@domain.com' for a whole organisation.",
                         pattern=r"^([^@\s]+@|@)[A-Za-z0-9.-]+\.[A-Za-z]{2,}$", max_length=254)
    reason: str | None = Field(None, max_length=200, description="e.g. 'asked not to be contacted', 'bounced'.")


class BlockedOut(BaseModel):
    permanent: bool = False  # they asked not to be contacted, so it can't be taken off
    address: str
    reason: str | None
    created_at: str


class BatchRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=50)


class BatchResult(BaseModel):
    approved: int
    problems: dict[str, str]  # email id -> why it couldn't be approved


class OutreachEdit(BaseModel):
    to: EmailAddress | None = None
    subject: str | None = Field(None, min_length=1, max_length=200)
    body: str | None = Field(None, min_length=1)
    attach_cv: bool | None = Field(None, description="false removes the CV attachment.")
    attach_resume: bool | None = Field(None, description="Attach the resume you uploaded (instead of a tailored CV), or take it off.")
    attach_siwes_letter: bool | None = Field(None, description="Attach your school's SIWES letter, or take it off.")
    attach_cover_letter: bool | None = Field(None, description="Attach the newest cover letter for this job/company.")
