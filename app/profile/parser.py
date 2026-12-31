"""Turn an uploaded CV file into plain text."""

import io

import docx
import pymupdf
import pymupdf4llm


MIN_TXT = 50  # bytes; anything shorter isn't a CV


class UnsupportedFileError(ValueError):
    pass


class ScannedPdfError(UnsupportedFileError):
    """The PDF is pictures of pages, with no text in it."""


MAX_SCAN_PAGES = 5
MIN_PDF_TEXT = 40  # characters; a scan has none, or only a stray page number


def scan_pages(data: bytes) -> list[bytes]:
    """The pages of a scanned PDF as PNG images."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.page_count > MAX_SCAN_PAGES:
            raise UnsupportedFileError(f"This is a scan of {doc.page_count} pages. Scout reads scanned CVs of up to {MAX_SCAN_PAGES}.")
        return [page.get_pixmap(dpi=170).tobytes("png") for page in doc]


def detect_type(data: bytes) -> str:
    """Identify the file by its leading bytes, not by a client-supplied name."""
    if data.startswith(b"%PDF"):
        return "pdf"
    if data.startswith(b"PK\x03\x04"):  # DOCX is a zip archive
        return "docx"
    if len(data) >= MIN_TXT and b"\x00" not in data:
        return "txt"
    raise UnsupportedFileError("Only PDF, Word (.docx) and text files are supported.")


def pdf_to_text(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.page_count and sum(len(p.get_text().strip()) for p in doc) < MIN_PDF_TEXT:
            raise ScannedPdfError("This PDF is a scan with no text in it, and Scout couldn't read the pages. Upload the "
                                  "original PDF or Word file.")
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


def txt_to_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def extract_text(data: bytes) -> tuple[str, str]:
    """Return (file_type, text)."""
    file_type = detect_type(data)
    text = {"pdf": pdf_to_text, "docx": docx_to_text, "txt": txt_to_text}[file_type](data)
    text = text.strip()
    if not text:
        raise UnsupportedFileError(
            "No text found in the file."
        )
    return file_type, text
