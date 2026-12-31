"""The details a CV and an email can't do without. They must be filled in before a profile is saved or confirmed."""

import re

from app.profile.models import CVProfile

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")


def _blank(value: str | None) -> bool:
    return not (value or "").strip()


def missing(cv: CVProfile) -> list[str]:
    """What still has to be filled in, in words. Empty if nothing."""
    out = [label for label, value in (("full name", cv.full_name), ("email", cv.email), ("phone", cv.phone)) if _blank(value)]
    if not _blank(cv.email) and not EMAIL.match(cv.email.strip()):
        out.append("a valid email address")
    if not any(not _blank(s) for s in cv.skills):
        out.append("at least one skill")
    if not cv.experience and not cv.education:
        out.append("at least one job or school")
    for i, x in enumerate(cv.experience, 1):
        gaps = [label for label, value in (("job title", x.title), ("company", x.company), ("start date", x.start_date)) if _blank(value)]
        if not x.is_current and _blank(x.end_date):
            gaps.append("end date (or tick I work here now)")
        if gaps:
            out.append(f"{', '.join(gaps)} for {x.title.strip() or x.company.strip() or f'role {i}'}")
    for i, x in enumerate(cv.education, 1):
        gaps = [label for label, value in (("institution", x.institution), ("qualification", x.qualification),
                                           ("start date", x.start_date), ("end date", x.end_date)) if _blank(value)]
        if gaps:
            out.append(f"{', '.join(gaps)} for {x.institution.strip() or f'school {i}'}")
    if any(_blank(p.name) for p in cv.projects):
        out.append("a name for each project")
    return out


def problem(cv: CVProfile) -> str | None:
    gaps = missing(cv)
    return f"Not saved. Fill in: {'; '.join(gaps)}." if gaps else None
