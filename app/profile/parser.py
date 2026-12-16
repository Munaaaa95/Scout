"""Turn an uploaded CV file into plain text."""

import io

import docx
import pymupdf
import pymupdf4llm


class UnsupportedFileError(ValueError):
    pass


def detect_type(data: bytes) -> str:
    """Identify the file by its leading bytes, not by a client-supplied name."""
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):  # DOCX is a zip archive
        return "docx"
    raise UnsupportedFileError("Only PDF and DOCX files are supported.")


def pdf_to_text(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        return pymupdf4llm.to_markdown(doc)


def docx_to_text(data: bytes) -> str:
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # python-docx raises several types for bad zips
        raise UnsupportedFileError("The file is not a readable DOCX document.") from exc

    lines = [p.text for p in document.paragraphs]
    # CVs often put sections in tables; keep their cell text too.
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append(" | ".join(dict.fromkeys(cells)))  # merged cells repeat
    return "\n".join(lines)


def extract_text(data: bytes) -> tuple[str, str]:
    """Return (file_type, text)."""
    file_type = detect_type(data)
    text = pdf_to_text(data) if file_type == "pdf" else docx_to_text(data)
    text = text.strip()
    if not text:
        raise UnsupportedFileError(
            "No text found in the file. Scanned/image-only CVs aren't supported yet."
        )
    return file_type, text
