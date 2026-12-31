import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import audit, llm
from app.deps import get_conn
from app.config import get_settings
from app.profile import data as profile_data
from app.profile import repository
from app.profile.extractor import structure_cv
from app.profile.models import CVProfile, Preferences, ProfileOut
from app.profile.parser import UnsupportedFileError, extract_text

router = APIRouter(prefix="/profiles", tags=["profiles"])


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

    try:
        source_type, text = await run_in_threadpool(extract_text, bytes(data))
    except UnsupportedFileError as exc:
        raise HTTPException(415, str(exc)) from exc

    try:
        profile = await structure_cv(text)
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc

    created = repository.create(conn, source_type=source_type, raw_text=text, profile=profile)
    audit.record(conn, created.id, "Added a CV", created.profile.full_name)
    return created


class ProfileSummary(BaseModel):
    id: str
    full_name: str
    created_at: str


@router.get("", response_model=list[ProfileSummary], summary="All profiles, newest first")
def list_profiles(conn: sqlite3.Connection = Depends(get_conn)) -> list[ProfileSummary]:
    return [ProfileSummary(id=p.id, full_name=p.profile.full_name, created_at=p.created_at)
            for p in repository.list_all(conn)]


@router.get("/{profile_id}", response_model=ProfileOut)
def get_profile(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> ProfileOut:
    found = repository.get(conn, profile_id)
    if not found:
        raise HTTPException(404, "Profile not found.")
    return found


@router.put("/{profile_id}/profile", response_model=ProfileOut, summary="Correct the extracted profile")
def put_profile(profile_id: str, body: CVProfile, conn: sqlite3.Connection = Depends(get_conn)) -> ProfileOut:
    updated = repository.update(conn, profile_id, profile=body)
    if not updated:
        raise HTTPException(404, "Profile not found.")
    return updated


@router.post("/{profile_id}/confirm", response_model=ProfileOut, summary="Confirm the details are right, so Scout may use them")
def confirm(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> ProfileOut:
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
    from app.companies import service as lists
    from app.discovery import service as discovery

    if not repository.get(conn, profile_id):
        raise HTTPException(404, "Profile not found.")
    list_ids = [r["id"] for r in conn.execute("SELECT id FROM company_lists WHERE profile_id = ?", (profile_id,))]
    sending = conn.execute("SELECT 1 FROM outreach WHERE profile_id = ? AND status = 'sending'", (profile_id,)).fetchone()
    if sending or discovery.is_running(profile_id) or any(lists.is_running(i) for i in list_ids):
        raise HTTPException(409, "Scout is still working on this profile. Wait for it to finish, then delete it.")
    profile_data.delete(conn, profile_id)
    audit.record(conn, None, "Deleted a profile")


@router.put("/{profile_id}/preferences", response_model=ProfileOut, summary="Set job preferences")
def put_preferences(profile_id: str, body: Preferences, conn: sqlite3.Connection = Depends(get_conn)) -> ProfileOut:
    updated = repository.update(conn, profile_id, preferences=body)
    if not updated:
        raise HTTPException(404, "Profile not found.")
    return updated
