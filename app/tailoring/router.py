import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app import audit, llm
from app.deps import confirmed_profile, get_conn
from app.jobs import repository as jobs
from app.profile import repository as profiles
from app.tailoring import repository
from app.tailoring.models import TailoredOut, TailorRequest
from app.tailoring.render import MEDIA_TYPES, filename, render
from app.tailoring.tailor import tailor

router = APIRouter(tags=["tailoring"])


@router.post(
    "/profiles/{profile_id}/tailored-cvs", response_model=TailoredOut, status_code=201,
    summary="Tailor the CV to a job; every change is fact-checked against the original",
)
async def create(profile_id: str, body: TailorRequest, conn: sqlite3.Connection = Depends(get_conn)) -> TailoredOut:
    profile = confirmed_profile(conn, profile_id)
    job = jobs.get(conn, body.job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    try:
        cv, report = await tailor(
            profile.profile, profiles.get_raw_text(conn, profile_id) or "", job, profile.portfolio
        )
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        # Includes a failed fact-check: Scout never returns a CV it couldn't verify.
        raise HTTPException(502, str(exc)) from exc
    audit.record(conn, profile_id, "Tailored a CV", f"{job.title} at {job.company or 'unknown company'}")
    return repository.create(conn, profile_id, job.id, cv, report)


@router.get("/profiles/{profile_id}/tailored-cvs", response_model=list[TailoredOut])
def list_for_profile(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> list[TailoredOut]:
    if not profiles.get(conn, profile_id):
        raise HTTPException(404, "Profile not found.")
    return repository.list_for_profile(conn, profile_id)


def _get(conn: sqlite3.Connection, tailored_id: str) -> TailoredOut:
    found = repository.get(conn, tailored_id)
    if not found:
        raise HTTPException(404, "Tailored CV not found.")
    return found


@router.get("/tailored-cvs/{tailored_id}", response_model=TailoredOut)
def get_one(tailored_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> TailoredOut:
    return _get(conn, tailored_id)


@router.get("/tailored-cvs/{tailored_id}/{fmt}",
            summary="Download the tailored CV: pdf (LaTeX layout), tex (LaTeX source for Overleaf) or docx (Word)")
def download(tailored_id: str, fmt: Literal["pdf", "docx", "tex"], conn: sqlite3.Connection = Depends(get_conn)) -> Response:
    t = _get(conn, tailored_id)
    return Response(
        content=render(t.cv, fmt), media_type=MEDIA_TYPES[fmt],
        headers={"Content-Disposition": f'attachment; filename="{filename(t.cv, fmt)}"'},
    )
