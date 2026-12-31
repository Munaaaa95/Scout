from typing import Literal

from pydantic import BaseModel, Field


class Experience(BaseModel):
    title: str
    company: str
    location: str | None = None
    start_date: str | None = Field(None, description="As written in the CV, e.g. 'Jan 2022' or '2022'.")
    end_date: str | None = Field(None, description="As written; null if current or not stated.")
    is_current: bool = False
    highlights: list[str] = Field(default_factory=list, description="Bullet points, verbatim or lightly cleaned.")


class Education(BaseModel):
    institution: str
    qualification: str | None = Field(None, description="Degree or certificate, e.g. 'BSc Computer Science'.")
    start_date: str | None = None
    end_date: str | None = None
    grade: str | None = None


class Project(BaseModel):
    name: str
    description: str | None = None
    link: str | None = None


class CVProfile(BaseModel):
    """Everything stated in the CV. Nothing inferred."""

    full_name: str
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    headline: str | None = Field(None, description="Professional title or tagline, if the CV states one.")
    summary: str | None = None
    links: list[str] = Field(default_factory=list, description="LinkedIn, GitHub, portfolio, etc.")
    skills: list[str] = Field(default_factory=list)
    experience: list[Experience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)


class SiwesDetails(BaseModel):
    """What a SIWES placement request must state (email rules, SIWES section)."""

    institution: str | None = Field(None, description="Defaults to the newest education entry.")
    course: str | None = Field(None, description="e.g. 'Computer Science'. Defaults to the newest education entry.")
    level: str | None = Field(None, description="e.g. '300 level'.")
    duration: str | None = Field(None, description="e.g. 'six months'.")
    start_date: str | None = Field(None, description="Proposed start, e.g. 'June 2027'.")
    end_date: str | None = None
    documents: list[str] = Field(
        default_factory=lambda: ["a letter of introduction", "a log book", "ITF forms"],
        description="What the institution provides. Check with your SIWES unit; it varies by institution.",
    )


class Preferences(BaseModel):
    """What the user wants in a job. Set by the user, not extracted."""

    target_roles: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    remote: bool | None = None
    min_salary: int | None = None
    salary_currency: str | None = None
    notes: str | None = None
    siwes: SiwesDetails | None = None
    job_types: list[Literal["Full-time jobs", "Internships", "SIWES", "Contract work"]] = Field(default_factory=list)
    excluded_industries: list[str] = Field(default_factory=list)
    availability: str | None = Field(None, max_length=200)
    work_authorization: str | None = Field(None, max_length=200)
    journey: str | None = Field(None, max_length=4000, description="Your own account of your niche and path; may be used as fact.")
    voice_sample: str | None = Field(None, max_length=4000, description="Your own writing, for tone only; never a source of facts.")


class PortfolioItem(BaseModel):
    """A project or piece of work found on the candidate's GitHub or website."""

    name: str
    kind: str  # "github_repo" or "website"
    url: str
    description: str | None = None
    technologies: list[str] = Field(default_factory=list, description="Only ones named in the source.")
    highlights: list[str] = Field(default_factory=list)
    evidence: str = ""  # the source text this item was taken from; used to fact-check CV wording


class ProfileOut(BaseModel):
    id: str
    created_at: str
    updated_at: str
    source_type: str
    profile: CVProfile
    preferences: Preferences
    portfolio: list[PortfolioItem] = []
    confirmed_at: str | None = None
