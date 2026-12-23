"""Read a CSV or Excel sheet of companies. Column names are matched loosely
(e.g. "Company Name", "Organisation"; "Email Address", "E-mail"; "Website", "URL")."""

import csv
import io
import re

from app.outreach.research import EMAIL_RE

MAX_ROWS = 100  # per upload: keeps one upload within Gemini's free tier and Scout's daily send cap spirit

FIELDS = {
    "name": ["company", "company name", "companyname", "organisation", "organization", "employer", "business",
             "firm", "name"],
    "email": ["email", "e-mail", "email address", "emailaddress", "contact email", "hr email", "mail"],
    "website": ["website", "url", "site", "web", "domain", "homepage", "web address"],
    "contact_name": ["contact name", "contact", "contact person", "recipient", "hr contact", "person", "hiring manager"],
    "role": ["role", "position", "area", "department", "role or area", "job", "job title", "field"],
    "purpose": ["purpose", "type", "asking for", "request", "opportunity"],
}


class UploadError(ValueError):
    pass


def _norm(header) -> str:
    return re.sub(r"[^a-z0-9 -]", "", str(header or "").strip().lower())


def _rows(data: bytes) -> list[list[str]]:
    if data[:2] == b"PK":  # .xlsx is a zip
        try:
            import openpyxl
        except ImportError as exc:  # pragma: no cover
            raise UploadError("Excel support needs openpyxl (pip install -r requirements.txt).") from exc
        try:
            book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:
            raise UploadError("That file isn't a readable .xlsx workbook. Save it as .xlsx or .csv.") from exc
        sheet = book.worksheets[0]
        return [["" if c is None else str(c).strip() for c in row] for row in sheet.iter_rows(values_only=True)]
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise UploadError("Old .xls files aren't supported. Save the sheet as .xlsx or .csv.")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), dialect)]


def _columns(header: list[str]) -> dict[str, int]:
    norm = [_norm(h) for h in header]
    found: dict[str, int] = {}
    for field, names in FIELDS.items():
        for name in names:  # exact matches, most specific name first
            if name in norm and norm.index(name) not in found.values():
                found[field] = norm.index(name)
                break
    for field in ("name", "email", "website"):  # then looser: "Company (legal)", "Primary email"
        if field not in found:
            for i, h in enumerate(norm):
                if i not in found.values() and any(n in h for n in FIELDS[field][:3]):
                    found[field] = i
                    break
    return found


def purpose_from(text: str | None, default: str) -> str:
    t = (text or "").lower()
    if re.search(r"siwes|industrial", t):
        return "siwes"
    if "intern" in t:
        return "internship"
    if re.search(r"\bjob|role|full[- ]?time|employ|position", t):
        return "job"
    return default


def parse(data: bytes, default_purpose: str, default_role: str | None) -> list[dict]:
    rows = [r for r in _rows(data) if any(r)]
    if not rows:
        raise UploadError("The file is empty.")
    cols = _columns(rows[0])
    if "name" in cols:
        rows = rows[1:]
    else:  # no recognisable header: assume company, email, website
        cols = {"name": 0, "email": 1, "website": 2}
        if rows and not any(EMAIL_RE.search(c) for c in rows[0]) and len(rows) > 1:
            rows = rows[1:]  # probably a header Scout couldn't read
    out = []
    for row in rows:
        def cell(field):
            i = cols.get(field)
            return row[i].strip() if i is not None and i < len(row) and row[i] else None
        name = cell("name")
        if not name:
            continue
        email = EMAIL_RE.search(cell("email") or "")
        website = cell("website")
        if website and not re.match(r"https?://", website, re.I):
            website = "https://" + website.strip("/") + "/"
        out.append({
            "name": name[:200], "email": email.group(0).lower() if email else None, "website": website,
            "contact_name": cell("contact_name"), "role": cell("role") or default_role,
            "purpose": purpose_from(cell("purpose"), default_purpose),
        })
    if not out:
        raise UploadError("No company names found. Put company names in a column headed 'Company'.")
    if len(out) > MAX_ROWS:
        raise UploadError(f"That's {len(out)} companies; upload at most {MAX_ROWS} at a time.")
    return out
