from typing import Annotated, Literal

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


class CvConventions(BaseModel):
    """What CVs carry where you're applying. Norms differ by country, so nothing here is on by default."""

    personal_details: list[str] = Field(default_factory=list, max_length=8, description="Lines such as 'Date of birth: 4 May 2004'.")
    referees: Literal["none", "on_request", "listed"] = "none"
    referee_list: list[str] = Field(default_factory=list, max_length=4, description="One referee per item: name, title, contact.")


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
    company_sizes: list[Literal["Small (under 50)", "Medium (50 to 250)", "Large (over 250)"]] = Field(default_factory=list)
    cv_conventions: CvConventions = Field(default_factory=CvConventions)
    availability: str | None = Field(None, max_length=200)
    work_authorization: str | None = Field(None, max_length=200)
    journey: str | None = Field(None, max_length=8000, description="Your pitch: what you've built, run or achieved, in your own words. May be used as fact.")
    linkedin_text: str | None = Field(None, max_length=8000, description="Pasted from your LinkedIn, which doesn't let Scout read it. May be used as fact.")
    linkedin_posts: list[Annotated[str, Field(max_length=3000)]] = Field(default_factory=list, max_length=2, description="Posts you've written: used as fact and for your voice.")
    resume_link: str | None = Field(None, max_length=500, pattern=r"^https?://\S+$", description="A link to your resume, put in emails that don't have a CV or resume attached.")
    voice_sample: str | None = Field(None, max_length=4000, description="Your own writing, for tone only; never a source of facts.")

    @property
    def story(self) -> str | None:
        """Everything the user has said about themselves outside the CV. Usable as fact."""
        return "\n\n".join(filter(None, [self.journey, self.linkedin_text and f"From my LinkedIn:\n{self.linkedin_text}",
                                        *(f"A LinkedIn post I wrote:\n{p}" for p in self.linkedin_posts)])) or None

    @property
    def voice(self) -> str | None:
        """Their own writing, to match how they sound."""
        return "\n\n---\n\n".join(filter(None, [self.voice_sample, *self.linkedin_posts])) or None

    @property
    def student(self) -> bool:
        """Looking for SIWES or internships, maybe among other things."""
        return bool({"SIWES", "Internships"} & set(self.job_types))

    @property
    def student_only(self) -> bool:
        return self.student and set(self.job_types) <= {"SIWES", "Internships"}


class PortfolioItem(BaseModel):
    """A project or piece of work found on the candidate's GitHub or website."""

    name: str
    kind: str  # "github_repo" or "website"
    url: str
    description: str | None = None
    technologies: list[str] = Field(default_factory=list, description="Only ones named in the source.")
    highlights: list[str] = Field(default_factory=list)
    evidence: str = ""  # the source text this item was taken from; used to fact-check CV wording


class RoleIds(BaseModel):
    id: str  # exp1
    achievements: list[str] = []  # exp1-a1, in the order of the role's highlights


class FactIds(BaseModel):
    """Stable ids, in the same order as the profile's lists. See app/profile/facts.py."""

    experience: list[RoleIds] = []
    education: list[str] = []
    projects: list[str] = []
    next: dict[str, int] = {}  # last number used per prefix, so ids are never reused


NO_CV = "none"


class ProfileOut(BaseModel):
    id: str
    created_at: str
    updated_at: str
    source_type: str
    profile: CVProfile
    preferences: Preferences
    portfolio: list[PortfolioItem] = []
    confirmed_at: str | None = None
    fact_ids: FactIds = FactIds()

    @property
    def has_cv(self) -> bool:
        """False for the empty profile everyone starts with, until they upload a CV or type their details in."""
        return self.source_type != NO_CV
