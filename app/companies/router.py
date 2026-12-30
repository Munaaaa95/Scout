import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.companies import parse, repository, service
from app.companies.repository import CompanyListOut
from app.config import get_settings
from app.deps import get_background_conn, get_conn
from app.outreach import repository as outreach_repo
from app.outreach.target import Purpose
from app.profile import repository as profiles

router = APIRouter(tags=["company lists"])


@router.post(
    "/profiles/{profile_id}/company-lists", response_model=CompanyListOut, status_code=202,
    summary="Upload a CSV or Excel (.xlsx) list of companies; Scout researches each and drafts a tailored email",
    description="Send the file as the raw request body. Columns are matched by name: Company (required), Email, "
                "Website, Contact name, Role or area, Purpose (job / internship / SIWES). Rows without a purpose "
                "use `purpose`. Emails then appear in the review queue (or are sent, if auto-send is on).",
    openapi_extra={"requestBody": {"required": True, "content": {
        "text/csv": {"schema": {"type": "string", "format": "binary"}},
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
            "schema": {"type": "string", "format": "binary"}},
    }}},
)
async def upload(
    profile_id: str, request: Request,
    purpose: Purpose = Query("job", description="What to ask each company for: job, internship or siwes."),
    role: str | None = Query(None, max_length=100, description="Role or area to ask about, e.g. 'Software engineering'."),
    filename: str | None = Query(None, max_length=200),
    conn: sqlite3.Connection = Depends(get_conn),
    background: sqlite3.Connection = Depends(get_background_conn),
) -> CompanyListOut:
    if not profiles.get(conn, profile_id):
        raise HTTPException(404, "Profile not found.")
    data = await request.body()
    if not data:
        raise HTTPException(400, "Send the CSV or Excel file as the request body.")
    if len(data) > get_settings().max_upload_bytes:
        raise HTTPException(413, "File too large.")
    try:
        rows = parse.parse(data, purpose, role)
    except parse.UploadError as exc:
        raise HTTPException(400, str(exc)) from exc
    list_id = repository.create_list(conn, profile_id, filename, purpose, role, rows,
                                     blocked=lambda e: outreach_repo.is_blocked(conn, e))
    service.start(background, list_id)
    return repository.get_list(conn, list_id)


@router.get("/profiles/{profile_id}/company-lists", response_model=list[CompanyListOut])
def lists(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> list[CompanyListOut]:
    return repository.lists_for_profile(conn, profile_id)


@router.get("/company-lists/{list_id}", response_model=CompanyListOut, summary="Progress, company by company")
def get_list(list_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> CompanyListOut:
    found = repository.get_list(conn, list_id)
    if not found:
        raise HTTPException(404, "List not found.")
    return found


@router.post("/company-lists/{list_id}/retry", response_model=CompanyListOut, summary="Try failed companies again")
async def retry(
    list_id: str, conn: sqlite3.Connection = Depends(get_conn),
    background: sqlite3.Connection = Depends(get_background_conn),
) -> CompanyListOut:
    if not repository.get_list(conn, list_id, with_rows=False):
        raise HTTPException(404, "List not found.")
    repository.requeue(conn, list_id, ("failed",))
    service.start(background, list_id)
    return repository.get_list(conn, list_id)

