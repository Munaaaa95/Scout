"""Render a cover letter in the same LaTeX layout and font as the CV (the CV rules ask for matching)."""

from app import documents as d
from app import latex
from app.cover_letters.models import CoverLetter
from app.tailoring.render import MEDIA_TYPES  # noqa: F401  (re-exported for the router)


def render_docx(letter: CoverLetter) -> bytes:
    doc = d.new_docx()
    d.docx_name(doc, letter.full_name, letter.contact)
    for i, line in enumerate([letter.date, ""] + letter.recipient + [""]):
        p = doc.add_paragraph(line)
        if i == 0:
            p.paragraph_format.space_before = d.Pt(14)
    doc.add_paragraph(letter.greeting).paragraph_format.space_after = d.Pt(6)
    for text in letter.paragraphs:
        doc.add_paragraph(text).paragraph_format.space_after = d.Pt(8)
    doc.add_paragraph(letter.closing)
    doc.add_paragraph(letter.full_name).paragraph_format.space_before = d.Pt(18)
    return d.docx_bytes(doc)


def render_html(letter: CoverLetter) -> str:
    e = d.esc
    recipient = "<br>".join(e(x) for x in letter.recipient)
    return (
        d.html_name(letter.full_name, letter.contact)
        + f'<p style="margin-top:16pt">{e(letter.date)}</p><p>{recipient}</p>'
        + f"<p>{e(letter.greeting)}</p>"
        + "".join(f"<p>{e(p)}</p>" for p in letter.paragraphs)
        + f'<p>{e(letter.closing)}</p><p style="margin-top:18pt">{e(letter.full_name)}</p>'
    )


def render_pdf(letter: CoverLetter) -> bytes:
    return latex.compile(render_tex(letter)) or d.html_to_pdf(render_html(letter))


def render_tex(letter: CoverLetter) -> str:
    t = d.tex
    parts = [
        d.TEX_PREAMBLE, r"\setlength{\parskip}{8pt}", r"\begin{document}", d.tex_name(letter.full_name, letter.contact),
        r"\vspace{10pt}", t(letter.date), r" \\ ".join(t(x) for x in letter.recipient) or "",
        t(letter.greeting), *[t(p) for p in letter.paragraphs], t(letter.closing),
        r"\vspace{12pt}" + "\n" + t(letter.full_name), r"\end{document}",
    ]
    return "\n\n".join(p for p in parts if p) + "\n"


def render(letter: CoverLetter, fmt: str) -> bytes:
    if fmt == "pdf":
        return render_pdf(letter)
    if fmt == "docx":
        return render_docx(letter)
    if fmt == "tex":
        return render_tex(letter).encode("utf-8")
    raise ValueError(f"Unknown format {fmt}")
