import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app import llm
from app.deps import NEEDS, confirmed_profile, get_conn
from app.outreach.target import TargetNotFound, load_target
from app.profile import repository as profiles
from app.tailoring import repository, service
from app.tailoring.models import TailoredCV, TailoredOut, TailorRequest
from app.tailoring.render import MEDIA_TYPES, filename, render
from app.tailoring.tailor import general_cv

router = APIRouter(tags=["tailoring"])


def _file(cv: TailoredCV, fmt: str) -> Response:
    return Response(render(cv, fmt), media_type=MEDIA_TYPES[fmt],
                    headers={"Content-Disposition": f'attachment; filename="{filename(cv, fmt)}"'})


@router.post(
    "/profiles/{profile_id}/tailored-cvs", response_model=TailoredOut, status_code=201,
    summary="Tailor the CV to a job, or to a company with no posting; every change is fact-checked against the original",
)
async def create(profile_id: str, body: TailorRequest, conn: sqlite3.Connection = Depends(get_conn)) -> TailoredOut:
    profile = confirmed_profile(conn, profile_id)
    try:
        return await service.make(conn, profile, load_target(conn, profile_id, body.job_id, body.company_id))
    except TargetNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/profiles/{profile_id}/cv/{fmt}", summary="Download your own details as a CV in the LaTeX layout, not tailored to a job")
def download_general(profile_id: str, fmt: Literal["pdf", "docx", "tex"], conn: sqlite3.Connection = Depends(get_conn)) -> Response:
    profile = profiles.get(conn, profile_id)
    if not profile:
        raise HTTPException(404, "Profile not found.")
    if not profile.has_cv:
        raise HTTPException(409, "Add your CV first. There's nothing to download yet.", headers={NEEDS: "cv"})
    return _file(general_cv(profile), fmt)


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
    return _file(_get(conn, tailored_id).cv, fmt)
