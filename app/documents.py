"""Shared layout for CVs and cover letters, in the style of the classic LaTeX résumé.

Three outputs from the same content:
- `.tex` source (article class, standard packages only) to compile on Overleaf or locally;
- a text-based PDF, compiled from that source when this computer has LaTeX (see app/latex.py),
  otherwise drawn with PyMuPDF in the same layout;
- a DOCX in the same layout for editing in Word.

Layout: name centred in large small caps, a centred contact line, section headings
in small caps over a full-width rule, entries with the title on the left and dates
on the right (italic organisation and location underneath), compact bullets.
Single column, no tables in the DOCX, no header/footer content, Times-style serif:
ATS-safe per the CV rules.
"""

import html
import io
import re

import docx
import pymupdf
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

# A4, margins as in the usual LaTeX résumé templates.
PAGE = pymupdf.paper_rect("a4")
MARGIN_PT = 40
TEXT_WIDTH_PT = PAGE.width - 2 * MARGIN_PT
FONT = "Times New Roman"
BODY_PT = 10.5

# ---------- DOCX ----------


def new_docx() -> docx.Document:
    document = docx.Document()
    style = document.styles["Normal"]
    style.font.name = FONT
    style.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    style.font.size = Pt(BODY_PT)
    style.paragraph_format.space_after = Pt(0)
    style.paragraph_format.space_before = Pt(0)
    for section in document.sections:
        section.page_width, section.page_height = Pt(PAGE.width), Pt(PAGE.height)
        section.top_margin = section.bottom_margin = Pt(MARGIN_PT)
        section.left_margin = section.right_margin = Pt(MARGIN_PT)
    return document


def docx_name(document, name: str, contact: list[str], headline: str | None = None) -> None:
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(name)
    run.bold = True
    run.font.small_caps = True
    run.font.size = Pt(22)
    if contact:
        p = document.add_paragraph(" | ".join(contact))
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.runs[0].font.size = Pt(9.5)
    if headline:
        p = document.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run(headline).italic = True


def docx_heading(document, text: str) -> None:
    """Small caps over a full-width rule (a paragraph bottom border, not a table or shape)."""
    p = document.add_paragraph()
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(3)
    run = p.add_run(text)
    run.font.small_caps = True
    run.font.size = Pt(12.5)
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in {"w:val": "single", "w:sz": "6", "w:space": "1", "w:color": "000000"}.items():
        bottom.set(qn(k), v)
    border.append(bottom)
    p._p.get_or_add_pPr().append(border)


def docx_row(document, left: str, right: str = "", *, bold: bool = False, italic: bool = False,
             space_before: float = 0) -> None:
    """Left text and right-aligned text on one line, using a right tab stop (ATS-safe; no table)."""
    p = document.add_paragraph()
    p.paragraph_format.space_before = Pt(space_before)
    p.paragraph_format.tab_stops.add_tab_stop(Pt(TEXT_WIDTH_PT), WD_TAB_ALIGNMENT.RIGHT)
    r = p.add_run(left)
    r.bold, r.italic = bold, italic
    if right:
        r = p.add_run("\t" + right)
        r.italic = italic


def docx_bullets(document, items: list[str]) -> None:
    for item in items:
        p = document.add_paragraph(item, style="List Bullet")
        p.paragraph_format.space_after = Pt(0)


def docx_bytes(document) -> bytes:
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


# ---------- PDF (HTML laid out by PyMuPDF) ----------

CSS = f"""
body {{ font-family: serif; font-size: {BODY_PT}pt; line-height: 1.2; }}
h1 {{ text-align: center; font-size: 22pt; font-weight: bold; margin: 0; }}
.contact {{ text-align: center; font-size: 9.5pt; margin: 2pt 0 0 0; }}
.headline {{ text-align: center; font-style: italic; margin: 2pt 0 0 0; }}
h2 {{ font-size: 12.5pt; font-weight: normal; margin: 9pt 0 3pt 0; padding-bottom: 1pt;
      border-bottom: 0.6pt solid black; }}
h2 .sc {{ font-size: 10pt; }}
h1 .sc {{ font-size: 17pt; }}
table.row {{ width: 100%; border-collapse: collapse; margin: 0; }}
table.row td {{ padding: 0; vertical-align: top; }}
td.r {{ text-align: right; white-space: nowrap; }}
.gap {{ margin-top: 4pt; }}
ul {{ margin: 1pt 0 2pt 12pt; padding: 0; }}
li {{ margin: 0 0 1pt 0; }}
p {{ margin: 0 0 6pt 0; }}
p.tight {{ margin: 0; }}
"""


def esc(text: str | None) -> str:
    return html.escape(text or "")


def html_small_caps(text: str) -> str:
    """LaTeX-style small caps: capitals full size, the rest as smaller capitals."""
    out = []
    for word in text.split():
        out.append(esc(word[0].upper()) + f'<span class="sc">{esc(word[1:].upper())}</span>')
    return " ".join(out)


def html_name(name: str, contact: list[str], headline: str | None = None) -> str:
    parts = [f"<h1>{html_small_caps(name)}</h1>"]
    if contact:
        parts.append(f'<p class="contact">{" | ".join(esc(c) for c in contact)}</p>')
    if headline:
        parts.append(f'<p class="headline">{esc(headline)}</p>')
    return "".join(parts)


def html_heading(text: str) -> str:
    return f"<h2>{html_small_caps(text)}</h2>"


def html_rows(rows: list[tuple[str, str, bool, bool]], gap: bool = True) -> str:
    """rows: (left, right, bold, italic), already escaped."""
    cells = []
    for left, right, bold, italic in rows:
        wrap = (lambda t: f"<b>{t}</b>") if bold else (lambda t: f"<i>{t}</i>") if italic else (lambda t: t)
        r = f"<i>{right}</i>" if italic and right else right
        cells.append(f'<tr><td>{wrap(left)}</td><td class="r">{r}</td></tr>')
    return f'<table class="row{" gap" if gap else ""}">{"".join(cells)}</table>'


def html_bullets(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>" if items else ""


def html_to_pdf(body: str) -> bytes:
    story = pymupdf.Story(html=body, user_css=CSS)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    where = PAGE + (MARGIN_PT, MARGIN_PT, -MARGIN_PT, -MARGIN_PT)
    more = True
    while more:
        device = writer.begin_page(PAGE)
        more, _ = story.place(where)
        story.draw(device)
        writer.end_page()
    writer.close()
    return buf.getvalue()


def page_count(pdf: bytes) -> int:
    with pymupdf.open("pdf", pdf) as doc:
        return doc.page_count


# ---------- LaTeX ----------

TEX_PREAMBLE = r"""\documentclass[11pt]{article}
% Generated by Scout. Compiles on Overleaf or any TeX distribution (pdfLaTeX, XeLaTeX, LuaLaTeX or Tectonic).
\usepackage{iftex}
\usepackage[a4paper,margin=0.55in]{geometry}
\ifPDFTeX
  \usepackage[T1]{fontenc}
  \usepackage{lmodern}
  \input{glyphtounicode}
  \pdfgentounicode=1  % ATS-readable text
\else
  \usepackage{fontspec}
  \defaultfontfeatures{Ligatures={NoCommon,TeX}}  % no joined letters, so "efficient" stays searchable
  \setmainfont{lmroman10-regular.otf}[BoldFont=lmroman10-bold.otf, ItalicFont=lmroman10-italic.otf,
    BoldItalicFont=lmroman10-bolditalic.otf, SmallCapsFont=lmromancaps10-regular.otf]
\fi
\usepackage{textcomp}
\usepackage{titlesec}
\usepackage[hidelinks]{hyperref}
\usepackage{enumitem}
\usepackage{tabularx}
\pagestyle{empty}
\setlength{\parindent}{0pt}
\raggedright
\titleformat{\section}{\scshape\raggedright\large}{}{0em}{}[\titlerule]
\titlespacing*{\section}{0pt}{8pt}{4pt}
\setlist[itemize]{leftmargin=0.15in, itemsep=1pt, topsep=2pt, parsep=0pt, label=\textbullet}
\newcommand{\entry}[4]{%
  \begin{tabularx}{\textwidth}{@{}X@{\extracolsep{\fill}}r@{}}
    \textbf{#1} & #2 \\
    \textit{#3} & \textit{#4} \\
  \end{tabularx}\vspace{-2pt}}
\newcommand{\twocol}[2]{%
  \begin{tabularx}{\textwidth}{@{}X@{\extracolsep{\fill}}r@{}}
    #1 & #2 \\
  \end{tabularx}\vspace{-2pt}}
"""

_TEX_SPECIAL = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
    "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}


def tex(text: str | None) -> str:
    """Escape text for LaTeX."""
    escaped = re.sub(r"[\\&%$#_{}~^]", lambda m: _TEX_SPECIAL[m.group(0)], text or "")
    return escaped.replace("\u2014", "---").replace("\u2013", "--").replace("\u20a6", r"\textnaira{}")


def tex_link(url: str) -> str:
    target = url if re.match(r"https?://|mailto:", url) else ("mailto:" + url if "@" in url else "https://" + url)
    return r"\href{" + tex(target) + "}{" + tex(url) + "}"


def tex_name(name: str, contact: list[str], headline: str | None = None) -> str:
    lines = [r"\begin{center}", r"  {\Huge\scshape " + tex(name) + r"}\\[3pt]"]
    if contact:
        items = [tex_link(c) if ("@" in c or "." in c and " " not in c and not c.startswith("+")) else tex(c)
                 for c in contact]
        lines.append("  \\small " + r" $|$ ".join(items) + (r"\\[2pt]" if headline else ""))
    if headline:
        lines.append(r"  \textit{" + tex(headline) + "}")
    lines.append(r"\end{center}")
    return "\n".join(lines)


def tex_bullets(items: list[str]) -> str:
    if not items:
        return ""
    return "\\begin{itemize}\n" + "\n".join(f"  \\item {tex(i)}" for i in items) + "\n\\end{itemize}"
