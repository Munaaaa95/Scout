import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query

from app.deps import get_conn
from app.jobs import repository, service, student as student_jobs
from app.jobs.models import JobOut, RefreshResult

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post("/refresh", response_model=RefreshResult, summary="Fetch the latest jobs from every configured source")
async def refresh(conn: sqlite3.Connection = Depends(get_conn)) -> RefreshResult:
    try:
        return await service.refresh_jobs(conn)
    except ValueError as exc:  # bad SCOUT_JOB_FEEDS / SCOUT_COMPANY_BOARDS
        raise HTTPException(500, str(exc)) from exc


@router.post("/internships/refresh", response_model=RefreshResult,
             summary="Fetch internship and SIWES openings from MyJobMag's internships section (at most once an hour)")
async def refresh_internships(conn: sqlite3.Connection = Depends(get_conn)) -> RefreshResult:
    return await student_jobs.refresh(conn)


@router.get("", response_model=list[JobOut], summary="Search stored jobs, newest first")
def search(
    q: str | None = Query(None, description="Words to find in title, company or description"),
    location: str | None = None,
    remote: bool | None = None,
    source: str | None = Query(None, description="e.g. myjobmag, hotnigerianjobs, greenhouse:moniepoint"),
    student: bool = Query(False, description="Only internships and postings that mention SIWES or industrial training"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[JobOut]:
    return repository.search(conn, q=q, location=location, remote=remote, source=source, student=student, limit=limit, offset=offset)


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> JobOut:
    job = repository.get(conn, job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    return job
