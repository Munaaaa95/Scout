"""Render a TailoredCV as a clean, single-column DOCX that applicant tracking systems parse well."""

import io
import re

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

from app.tailoring.models import TailoredCV


def _heading(document, text: str):
    p = document.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(2)
    run = p.add_run(text.upper())
    run.bold = True
    run.font.size = Pt(11)


def _dates(start: str | None, end: str | None, current: bool) -> str:
    end = "Present" if current else end
    return " - ".join(x for x in (start, end) if x)


def render_docx(cv: TailoredCV) -> bytes:
    document = docx.Document()
    style = document.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    for section in document.sections:
        section.top_margin = section.bottom_margin = Pt(42)
        section.left_margin = section.right_margin = Pt(50)

    name = document.add_paragraph()
    name.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = name.add_run(cv.full_name)
    run.bold = True
    run.font.size = Pt(18)

    contact = " | ".join(filter(None, [cv.email, cv.phone, cv.location, *cv.links]))
    if contact:
        p = document.add_paragraph(contact)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if cv.headline:
        p = document.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run(cv.headline).italic = True

    if cv.summary:
        _heading(document, "Summary")
        document.add_paragraph(cv.summary)

    if cv.skills:
        _heading(document, "Skills")
        document.add_paragraph(", ".join(cv.skills))

    if cv.experience:
        _heading(document, "Experience")
        for exp in cv.experience:
            p = document.add_paragraph()
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(0)
            p.add_run(exp.title).bold = True
            p.add_run(f" | {exp.company}" + (f", {exp.location}" if exp.location else ""))
            dates = _dates(exp.start_date, exp.end_date, exp.is_current)
            if dates:
                p.add_run(f"  ({dates})")
            for bullet in exp.highlights:
                document.add_paragraph(bullet, style="List Bullet")

    if cv.projects:
        _heading(document, "Projects")
        for proj in cv.projects:
            p = document.add_paragraph()
            p.add_run(proj.name).bold = True
            if proj.link:
                p.add_run(f" ({proj.link})")
            if proj.description:
                p.add_run(f": {proj.description}")

    if cv.education:
        _heading(document, "Education")
        for edu in cv.education:
            p = document.add_paragraph()
            p.add_run(", ".join(filter(None, [edu.qualification, edu.institution]))).bold = True
            extra = ", ".join(filter(None, [edu.grade, _dates(edu.start_date, edu.end_date, False)]))
            if extra:
                p.add_run(f" ({extra})")

    if cv.certifications:
        _heading(document, "Certifications")
        for cert in cv.certifications:
            document.add_paragraph(cert, style="List Bullet")

    if cv.languages:
        _heading(document, "Languages")
        document.add_paragraph(", ".join(cv.languages))

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def filename(cv: TailoredCV, company: str | None) -> str:
    base = f"{cv.full_name} CV" + (f" - {company}" if company else "")
    return re.sub(r"[^\w\- ]+", "", base).strip() + ".docx"
