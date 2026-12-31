"""Render a TailoredCV as LaTeX source, PDF and DOCX, all in the LaTeX résumé layout (see app/documents.py)."""

import re

from app import documents as d
from app import latex
from app.tailoring.models import TailoredCV

SECTIONS = ["summary", "skills", "experience", "projects", "education", "certifications", "languages"]
OPTIONAL = ["personal", "referees"]  # country conventions: shown last, and only if you turned them on
TITLES = {"personal": "Personal Details", "referees": "Referees",
          "summary": "Summary", "skills": "Skills", "experience": "Experience", "projects": "Projects",
          "education": "Education", "certifications": "Certifications", "languages": "Languages"}
MAX_PAGES = 2  # the CV rules allow up to two pages

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MEDIA_TYPES = {"pdf": "application/pdf", "docx": DOCX_TYPE, "tex": "application/x-tex"}


def section_order(cv: TailoredCV) -> list[str]:
    order = [s for s in dict.fromkeys(cv.section_order) if s in SECTIONS]
    return order + [s for s in SECTIONS if s not in order] + OPTIONAL


def _dates(start: str | None, end: str | None, current: bool) -> str:
    end = "Present" if current else end
    return " – ".join(x for x in (start, end) if x)


def _contact(cv: TailoredCV) -> list[str]:
    return [x for x in [cv.phone, cv.email, cv.location, *cv.links] if x]


def _present(cv: TailoredCV, name: str) -> bool:
    return bool({"personal": cv.personal, "referees": cv.referees, "summary": cv.summary, "skills": cv.skills, "experience": cv.experience,
                 "projects": cv.projects, "education": cv.education,
                 "certifications": cv.certifications, "languages": cv.languages}[name])


# ---------- DOCX ----------

def render_docx(cv: TailoredCV) -> bytes:
    """Single column, standard serif font and headings, no tables, text boxes or header/footer content."""
    doc = d.new_docx()
    d.docx_name(doc, cv.full_name, _contact(cv), cv.headline)
    for name in section_order(cv):
        if not _present(cv, name):
            continue
        d.docx_heading(doc, TITLES[name])
        if name == "summary":
            doc.add_paragraph(cv.summary)
        elif name == "skills":
            p = doc.add_paragraph()
            p.add_run("Skills: ").bold = True
            p.add_run(", ".join(cv.skills))
        elif name == "experience":
            for i, e in enumerate(cv.experience):
                d.docx_row(doc, e.title, _dates(e.start_date, e.end_date, e.is_current), bold=True,
                           space_before=4 if i else 0)
                d.docx_row(doc, e.company, e.location or "", italic=True)
                d.docx_bullets(doc, e.highlights)
        elif name == "projects":
            for i, p in enumerate(cv.projects):
                d.docx_row(doc, p.name, p.link or "", bold=True, space_before=3 if i else 0)
                if p.description:
                    d.docx_bullets(doc, [p.description])
        elif name == "education":
            for i, e in enumerate(cv.education):
                d.docx_row(doc, e.institution, _dates(e.start_date, e.end_date, False), bold=True,
                           space_before=3 if i else 0)
                if e.qualification or e.grade:
                    d.docx_row(doc, e.qualification or "", e.grade or "", italic=True)
        elif name == "certifications":
            d.docx_bullets(doc, cv.certifications)
        elif name == "languages":
            doc.add_paragraph(", ".join(cv.languages))
        elif name in OPTIONAL:
            for line in getattr(cv, name):
                doc.add_paragraph(line)
    return d.docx_bytes(doc)


# ---------- PDF ----------

def render_html(cv: TailoredCV) -> str:
    e = d.esc
    out = [d.html_name(cv.full_name, _contact(cv), cv.headline)]
    for name in section_order(cv):
        if not _present(cv, name):
            continue
        out.append(d.html_heading(TITLES[name]))
        if name == "summary":
            out.append(f'<p class="tight">{e(cv.summary)}</p>')
        elif name == "skills":
            out.append(f'<p class="tight"><b>Skills:</b> {e(", ".join(cv.skills))}</p>')
        elif name == "experience":
            for i, x in enumerate(cv.experience):
                out.append(d.html_rows([(e(x.title), e(_dates(x.start_date, x.end_date, x.is_current)), True, False),
                                        (e(x.company), e(x.location), False, True)], gap=i > 0))
                out.append(d.html_bullets(x.highlights))
        elif name == "projects":
            for i, p in enumerate(cv.projects):
                out.append(d.html_rows([(e(p.name), e(p.link), True, False)], gap=i > 0))
                out.append(d.html_bullets([p.description] if p.description else []))
        elif name == "education":
            for i, x in enumerate(cv.education):
                rows = [(e(x.institution), e(_dates(x.start_date, x.end_date, False)), True, False)]
                if x.qualification or x.grade:
                    rows.append((e(x.qualification), e(x.grade), False, True))
                out.append(d.html_rows(rows, gap=i > 0))
        elif name == "certifications":
            out.append(d.html_bullets(cv.certifications))
        elif name == "languages":
            out.append(f'<p class="tight">{e(", ".join(cv.languages))}</p>')
        elif name in OPTIONAL:
            out += [f'<p class="tight">{e(line)}</p>' for line in getattr(cv, name)]
    return "".join(out)


def render_pdf(cv: TailoredCV) -> bytes:
    """A text-based PDF (selectable text, ATS-readable): compiled with LaTeX if it's installed, else drawn in the same layout."""
    return latex.compile(render_tex(cv)) or d.html_to_pdf(render_html(cv))


# ---------- LaTeX ----------

def render_tex(cv: TailoredCV) -> str:
    t = d.tex
    out = [d.TEX_PREAMBLE, r"\begin{document}", d.tex_name(cv.full_name, _contact(cv), cv.headline)]
    for name in section_order(cv):
        if not _present(cv, name):
            continue
        out.append(r"\section{" + TITLES[name] + "}")
        if name == "summary":
            out.append(t(cv.summary))
        elif name == "skills":
            out.append(r"\textbf{Skills:} " + t(", ".join(cv.skills)))
        elif name == "experience":
            for x in cv.experience:
                out.append(r"\entry{%s}{%s}{%s}{%s}" % (t(x.title), t(_dates(x.start_date, x.end_date, x.is_current)),
                                                        t(x.company), t(x.location)))
                out.append(d.tex_bullets(x.highlights))
        elif name == "projects":
            for p in cv.projects:
                out.append(r"\twocol{\textbf{%s}}{%s}" % (t(p.name), d.tex_link(p.link) if p.link else ""))
                out.append(d.tex_bullets([p.description] if p.description else []))
        elif name == "education":
            for x in cv.education:
                out.append(r"\entry{%s}{%s}{%s}{%s}" % (t(x.institution), t(_dates(x.start_date, x.end_date, False)),
                                                        t(x.qualification), t(x.grade)))
        elif name == "certifications":
            out.append(d.tex_bullets(cv.certifications))
        elif name == "languages":
            out.append(t(", ".join(cv.languages)))
        elif name in OPTIONAL:
            out.append(r" \\ ".join(t(line) for line in getattr(cv, name)))
    out.append(r"\end{document}")
    return "\n\n".join(x for x in out if x) + "\n"


def render(cv: TailoredCV, fmt: str) -> bytes:
    if fmt == "pdf":
        return render_pdf(cv)
    if fmt == "docx":
        return render_docx(cv)
    if fmt == "tex":
        return render_tex(cv).encode("utf-8")
    raise ValueError(f"Unknown format {fmt}")


def pages(cv: TailoredCV) -> int:
    """Pages of the rendered PDF: an actual count, not an estimate."""
    return d.page_count(render_pdf(cv))


def filename(cv: TailoredCV, fmt: str = "pdf", kind: str = "CV") -> str:
    """Firstname_Lastname_CV.pdf, as the email rules suggest."""
    name = "_".join(re.sub(r"[^\w\-]+", "", part) for part in cv.full_name.split())
    return f"{name.strip('_') or kind}_{kind}.{fmt}"
