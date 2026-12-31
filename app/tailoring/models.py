from pydantic import BaseModel, Field

from app.profile.models import Education, Experience, Project

# ---------- what Gemini writes ----------


class DraftBullet(BaseModel):
    text: str
    sources: list[int] = Field(description="Indexes of the original bullets (in this role) this bullet is based on.")


class DraftRole(BaseModel):
    role_index: int = Field(description="Index of the role in the candidate's experience list.")
    bullets: list[DraftBullet]


class DraftProject(BaseModel):
    project_index: int
    description: str | None = None


class DraftPortfolioProject(BaseModel):
    portfolio_index: int = Field(description="Index of the item in the candidate's portfolio list.")
    description: str = Field(description="One or two sentences, true to the portfolio item.")


class TailoringDraft(BaseModel):
    headline: str | None = Field(None, description="Short professional title, true to the candidate's experience.")
    summary: str | None = Field(None, description="2-3 sentences, built only from facts in the profile.")
    skills: list[str] = Field(
        description="Skills from the candidate's list or from portfolio technologies only, most relevant first."
    )
    roles: list[DraftRole]
    projects: list[DraftProject] = Field(default_factory=list)
    portfolio_projects: list[DraftPortfolioProject] = Field(
        default_factory=list, description="Up to 3 portfolio items that best show what this job needs."
    )
    notes: list[str] = Field(default_factory=list, description="Briefly, what was emphasised for this job and why.")
    keywords: list[str] = Field(
        default_factory=list, description="Up to 15 skills, tools and qualifications the posting asks for, as it spells them.")
    section_order: list[str] = Field(
        default_factory=list,
        description="Sections in order of importance for this job, from: summary, skills, experience, projects, "
                    "education, certifications, languages.",
    )


# ---------- what the verifier returns ----------


class ClaimVerdict(BaseModel):
    claim_id: str
    supported: bool
    problem: str | None = Field(None, description="If unsupported: what the claim adds that the sources don't state.")


class VerificationResult(BaseModel):
    verdicts: list[ClaimVerdict]


# ---------- what Scout stores and renders ----------


class TailoredCV(BaseModel):
    full_name: str
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: list[str] = []
    headline: str | None = None
    summary: str | None = None
    skills: list[str] = []
    experience: list[Experience] = []
    projects: list[Project] = []
    education: list[Education] = []
    certifications: list[str] = []
    languages: list[str] = []
    section_order: list[str] = []  # empty: the default order (see render.SECTIONS)


class Correction(BaseModel):
    section: str  # e.g. "summary", "Backend Engineer at Paystack"
    rejected: str  # what the model wrote
    reason: str
    action: str  # what Scout did instead


class FactCheckReport(BaseModel):
    corrections: list[Correction] = []
    dropped_skills: list[str] = []
    notes: list[str] = []  # the model's own notes on what it emphasised
    keywords_covered: list[str] = []  # the posting's key terms that the CV contains
    keywords_missing: list[str] = []  # ones it doesn't; never added, because the profile doesn't support them
    warnings: list[str] = []  # CV-rule issues Scout can't fix without changing facts: for you to look at


class TailorRequest(BaseModel):
    job_id: int


class TailoredOut(BaseModel):
    id: str
    profile_id: str
    job_id: int
    job_title: str
    company: str | None
    created_at: str
    cv: TailoredCV
    report: FactCheckReport
