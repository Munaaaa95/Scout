"""Files the user gives Scout to attach as they are: their resume, and the SIWES letter from their school.

The resume goes with every new email that has no tailored CV attached; the letter goes with SIWES emails. Files are kept
on this computer and never sent to Gemini. Replacing or removing one changes every unsent email it's attached to, so
those go back to draft: approval always covers exactly what is sent.
"""

import io
import re
import sqlite3
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel

from app import audit
from app.config import get_settings
from app.deps import get_conn
from app.outreach import repository
from app.outreach.writer import swap_attachment_line
from app.profile import repository as profiles

Doc = Literal["siwes", "resume"]
COLUMN = {"siwes": "siwes_letter_id", "resume": "resume_id"}  # on the outreach table
LABEL = {"siwes": "SIWES letter", "resume": "resume"}
FILENAME = {"siwes": "SIWES_Letter", "resume": "Resume"}
ACCEPTS = {"siwes": ("pdf", "docx", "png", "jpg"), "resume": ("pdf", "docx")}
TYPES = {"pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "png": "image/png", "jpg": "image/jpeg"}


class FileInfo(BaseModel):
    id: str
    filename: str
    created_at: str


def kind_of(data: bytes) -> str | None:
    """File type from its contents, whatever its name says."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    try:
        return "docx" if "word/document.xml" in zipfile.ZipFile(io.BytesIO(data)).namelist() else None
    except zipfile.BadZipFile:
        return None


def current(conn: sqlite3.Connection, profile_id: str, doc: Doc) -> FileInfo | None:
    r = conn.execute("SELECT id, filename, created_at FROM siwes_letters WHERE profile_id = ? AND doc = ? AND current = 1", (profile_id, doc)).fetchone()
    return FileInfo(**dict(r)) if r else None


def attachment(conn: sqlite3.Connection, file_id: str, full_name: str) -> tuple[str, bytes, str] | None:
    """(file name, contents, type) to attach."""
    r = conn.execute("SELECT kind, content, doc FROM siwes_letters WHERE id = ?", (file_id,)).fetchone()
    name = "_".join(re.findall(r"\w+", full_name))
    return (f"{name}_{FILENAME[r['doc']]}.{r['kind']}", r["content"], TYPES[r["kind"]]) if r else None


async def _change(conn: sqlite3.Connection, profile_id: str, doc: Doc, new_id: str | None) -> int:
    """Point unsent emails at the new file, or take it off them, and tidy up old files. Returns how many changed."""
    from app.outreach.queue import EDITABLE, _forget_gmail_draft, _resume_link  # queue imports this module

    changed, column = 0, COLUMN[doc]
    for o in repository.list_for_profile(conn, profile_id):
        if getattr(o, column) and getattr(o, column) != new_id and o.status in EDITABLE:
            now = {"siwes_letter_id": o.siwes_letter_id, "resume_id": o.resume_id} | {column: new_id}
            await run_in_threadpool(_forget_gmail_draft, o.gmail_draft_id)
            body = swap_attachment_line(o.body, cv=bool(o.tailored_cv_id or now["resume_id"]), letter=bool(o.cover_letter_id), siwes=bool(now["siwes_letter_id"]),
                                        link=_resume_link(conn, profile_id))
            repository.update(conn, o.id, **{column: new_id}, body=body, status="draft", approved_at=None, approved_by=None,
                              gmail_draft_id=None, auto_retry=0)
            changed += 1
    with conn:  # files that went out with an email are kept with it
        conn.execute("DELETE FROM siwes_letters WHERE profile_id = ? AND doc = ? AND current = 0 AND id NOT IN"
                     f" (SELECT {column} FROM outreach WHERE {column} IS NOT NULL)", (profile_id, doc))
    return changed


def _profile(conn: sqlite3.Connection, profile_id: str):
    found = profiles.get(conn, profile_id)
    if not found:
        raise HTTPException(404, "Profile not found.")
    return found


def make_router(doc: Doc, path: str) -> APIRouter:
    router = APIRouter(prefix=f"/profiles/{{profile_id}}/{path}", tags=["outreach"])
    label = LABEL[doc]

    @router.get("", response_model=FileInfo | None, summary=f"The {label} on file, if any")
    def info(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> FileInfo | None:
        _profile(conn, profile_id)
        return current(conn, profile_id, doc)

    @router.put("", response_model=FileInfo, summary=f"Upload your {label} (raw bytes: {', '.join(ACCEPTS[doc])})")
    async def upload(profile_id: str, request: Request, filename: str = Query(label, max_length=200),
                     conn: sqlite3.Connection = Depends(get_conn)) -> FileInfo:
        _profile(conn, profile_id)
        limit, data = get_settings().max_upload_bytes, bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > limit:
                raise HTTPException(413, f"File is larger than {limit // (1024 * 1024)} MB.")
        kind = kind_of(bytes(data))
        if kind not in ACCEPTS[doc]:
            raise HTTPException(415, f"Upload your {label} as a PDF{', Word document (.docx), PNG or JPG' if doc == 'siwes' else ' or Word document (.docx)'}.")
        file_id = str(uuid.uuid4())
        with conn:
            conn.execute("UPDATE siwes_letters SET current = 0 WHERE profile_id = ? AND doc = ?", (profile_id, doc))
            conn.execute("INSERT INTO siwes_letters (id, profile_id, doc, filename, kind, content, current, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                         (file_id, profile_id, doc, Path(filename).name or label, kind, bytes(data), datetime.now(timezone.utc).isoformat()))
        await _change(conn, profile_id, doc, file_id)
        audit.record(conn, profile_id, f"Added a {label}", filename)
        return current(conn, profile_id, doc)

    @router.delete("", status_code=204, summary=f"Remove the {label}, and take it off unsent emails")
    async def remove(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> None:
        _profile(conn, profile_id)
        with conn:
            conn.execute("UPDATE siwes_letters SET current = 0 WHERE profile_id = ? AND doc = ?", (profile_id, doc))
        await _change(conn, profile_id, doc, None)
        audit.record(conn, profile_id, f"Removed the {label}")

    @router.get("/file", summary=f"Download the {label}: the one on file, or the one attached to an email")
    def download(profile_id: str, id: str | None = Query(None), conn: sqlite3.Connection = Depends(get_conn)) -> Response:
        p = _profile(conn, profile_id)
        file_id = id or getattr(current(conn, profile_id, doc), "id", None)
        if not conn.execute("SELECT 1 FROM siwes_letters WHERE id = ? AND profile_id = ? AND doc = ?", (file_id, profile_id, doc)).fetchone():
            raise HTTPException(404, f"No {label} found.")
        name, content, media = attachment(conn, file_id, p.profile.full_name)
        ascii_name = name.encode("ascii", "ignore").decode()
        return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{ascii_name}"', "X-Content-Type-Options": "nosniff"})

    return router


siwes_letter_router = make_router("siwes", "siwes-letter")
resume_router = make_router("resume", "resume")
