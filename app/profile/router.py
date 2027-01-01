import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import audit, llm
from app.deps import get_conn
from app.config import get_settings
from app.profile import data as profile_data
from app.profile import repository, required
from app.profile.extractor import structure_cv
from app.profile.models import CVProfile, Preferences, ProfileOut
from app.profile.parser import MIN_PDF_TEXT, ScannedPdfError, UnsupportedFileError, extract_text, scan_pages

router = APIRouter(prefix="/profiles", tags=["profiles"])


async def read_cv(data: bytes) -> tuple[str, str, CVProfile]:
    """(file type, text, structured details) of a CV file. Scanned PDFs are read by Gemini."""
    try:
        try:
            source_type, text = await run_in_threadpool(extract_text, data)
        except ScannedPdfError as scanned:
            source_type, text = "scan", await llm.transcribe(await run_in_threadpool(scan_pages, data))
            if len(text) < MIN_PDF_TEXT:
                raise scanned
    except UnsupportedFileError as exc:
        raise HTTPException(415, str(exc)) from exc
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc

    try:
        profile = await structure_cv(text)
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    return source_type, text, profile


@router.post(
    "",
    response_model=ProfileOut,
    status_code=201,
    summary="Upload a CV (raw PDF or DOCX bytes as the request body)",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}},
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {
                    "schema": {"type": "string", "format": "binary"}
                },
            },
        }
    },
)
async def upload_cv(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> ProfileOut:
    max_bytes = get_settings().max_upload_bytes
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > max_bytes:
            raise HTTPException(413, f"File is larger than {max_bytes // (1024 * 1024)} MB.")
    if not data:
        raise HTTPException(400, "Send the CV file as the request body.")

    source_type, text, profile = await read_cv(bytes(data))
    created = repository.add_cv(conn, source_type=source_type, raw_text=text, profile=profile)
    audit.record(conn, created.id, "Added a CV", created.profile.full_name)
    return created


class ProfileSummary(BaseModel):
    id: str
    full_name: str
    created_at: str


@router.get("", response_model=list[ProfileSummary], summary="Your profiles, newest first")
def list_profiles(conn: sqlite3.Connection = Depends(get_conn)) -> list[ProfileSummary]:
    return [ProfileSummary(id=p.id, full_name=p.profile.full_name, created_at=p.created_at)
            for p in repository.list_mine(conn)]


@router.post("/start", response_model=ProfileSummary, summary="Your newest profile, or an empty one to start with if you have none")
def start(conn: sqlite3.Connection = Depends(get_conn)) -> ProfileSummary:
    p = repository.start(conn)
    return ProfileSummary(id=p.id, full_name=p.profile.full_name, created_at=p.created_at)


@router.get("/{profile_id}", response_model=ProfileOut)
def get_profile(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> ProfileOut:
    found = repository.get(conn, profile_id)
    if not found:
        raise HTTPException(404, "Profile not found.")
    return found


@router.put("/{profile_id}/profile", response_model=ProfileOut, summary="Correct the extracted profile")
def put_profile(profile_id: str, body: CVProfile, conn: sqlite3.Connection = Depends(get_conn)) -> ProfileOut:
    if gaps := required.problem(body):
        raise HTTPException(400, gaps)
    updated = repository.update(conn, profile_id, profile=body)
    if not updated:
        raise HTTPException(404, "Profile not found.")
    return updated


@router.post("/{profile_id}/confirm", response_model=ProfileOut, summary="Confirm the details are right, so Scout may use them")
def confirm(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> ProfileOut:
    found = repository.get(conn, profile_id)
    if found and (gaps := required.problem(found.profile)):
        raise HTTPException(400, gaps)
    if found and not found.has_cv:
        raise HTTPException(400, "Upload your CV or fill in your details first.")
    updated = repository.confirm(conn, profile_id)
    if not updated:
        raise HTTPException(404, "Profile not found.")
    audit.record(conn, profile_id, "Confirmed CV details")
    return updated


@router.get("/{profile_id}/activity", summary="What Scout did and what you approved, newest first")
def activity(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    return audit.recent(conn, profile_id)


@router.get("/{profile_id}/export", summary="Everything Scout holds about this profile, as JSON")
def export(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> JSONResponse:
    if not repository.get(conn, profile_id):
        raise HTTPException(404, "Profile not found.")
    return JSONResponse(profile_data.export(conn, profile_id),
                        headers={"Content-Disposition": 'attachment; filename="scout-data.json"'})


@router.delete("/{profile_id}", status_code=204, summary="Delete this profile and everything made from it")
async def delete(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    if not repository.get(conn, profile_id):
        raise HTTPException(404, "Profile not found.")
    if profile_data.busy(conn, profile_id):
        raise HTTPException(409, "Scout is still working on this profile. Wait for it to finish, then delete it.")
    profile_data.delete(conn, profile_id)
    audit.record(conn, None, "Deleted a profile")


@router.put("/{profile_id}/preferences", response_model=ProfileOut, summary="Set job preferences")
def put_preferences(profile_id: str, body: Preferences, conn: sqlite3.Connection = Depends(get_conn)) -> ProfileOut:
    updated = repository.update(conn, profile_id, preferences=body)
    if not updated:
        raise HTTPException(404, "Profile not found.")
    return updated
