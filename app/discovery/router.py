import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import audit, llm
from app.deps import confirmed_profile, get_background_conn, get_conn
from app.discovery import service
from app.discovery.models import AddJobRequest, DiscoveryRun
from app.discovery.postings import PostingError, parse_posting, read_page
from app.discovery.search import NothingToSearch
from app.jobs import repository as jobs
from app.jobs.models import JobOut
from app.matching import repository as matches
from app.matching import scorer
from app.profile import repository as profiles

router = APIRouter(prefix="/profiles/{profile_id}", tags=["discovery"])


@router.post("/discovery", response_model=DiscoveryRun, status_code=202,
             summary="Search job boards and the web for openings and employers that fit, then score them")
async def start(profile_id: str, conn: sqlite3.Connection = Depends(get_conn),
                background: sqlite3.Connection = Depends(get_background_conn)) -> DiscoveryRun:
    profile = confirmed_profile(conn, profile_id)
    try:
        service.start(background, profile)
    except NothingToSearch as exc:
        raise HTTPException(400, str(exc)) from exc
    return service.latest(conn, profile_id)


@router.get("/discovery", response_model=DiscoveryRun | None, summary="The latest search and how far it has got")
def progress(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> DiscoveryRun | None:
    if not profiles.get(conn, profile_id):
        raise HTTPException(404, "Profile not found.")
    return service.latest(conn, profile_id)


@router.post("/jobs", response_model=JobOut, status_code=201, summary="Add a job you found, by link or pasted text")
async def add_job(profile_id: str, body: AddJobRequest, conn: sqlite3.Connection = Depends(get_conn)) -> JobOut:
    profile = confirmed_profile(conn, profile_id)
    url, text = "", body.text or ""
    try:
        if body.url and body.url.strip():
            url, text = await read_page(body.url.strip())
        job = await parse_posting(text, url)
    except PostingError as exc:
        raise HTTPException(400, str(exc)) from exc
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    jobs.upsert_many(conn, [job])
    row = conn.execute("SELECT id FROM jobs WHERE source = ? AND external_id = ?", (job.source, job.external_id)).fetchone()
    saved = jobs.get(conn, row["id"])
    matches.decide(conn, profile_id, saved.id, "saved")
    audit.record(conn, profile_id, "Added a job", f"{saved.title} at {saved.company or 'unknown company'}")
    try:
        matches.save(conn, profile_id, await scorer.score_batch([saved], profile.profile, profile.preferences))
    except llm.LLMError:
        pass  # it's on the board; Find matches can score it later
    return saved


class Decision(BaseModel):
    decision: Literal["saved", "hidden"] | None


@router.put("/jobs/{job_id}/decision", status_code=204, summary="Save a job to your applications, or hide it")
def decide(profile_id: str, job_id: int, body: Decision, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    if not profiles.get(conn, profile_id) or not jobs.get(conn, job_id):
        raise HTTPException(404, "Profile or job not found.")
    matches.decide(conn, profile_id, job_id, body.decision)
