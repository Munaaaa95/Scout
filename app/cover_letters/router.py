import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from app import audit, documents, llm
from app.cover_letters import repository
from app.cover_letters.models import CoverLetterEdit, CoverLetterOut, CoverLetterRequest
from app.cover_letters.render import render, render_pdf
from app.cover_letters.writer import write_letter
from app.deps import confirmed_profile, get_conn
from app.outreach import repository as outreach_repo
from app.outreach.models import CompanyResearch
from app.outreach.research import find_recipients, research, website_for
from app.outreach.target import TargetNotFound, load_target
from app.profile import repository as profiles
from app.tailoring import repository as tailored
from app.tailoring.render import MEDIA_TYPES, filename

router = APIRouter(tags=["cover letters"])


@router.post("/profiles/{profile_id}/cover-letters", response_model=CoverLetterOut, status_code=201,
             summary="Write a fact-checked cover letter for a job or an uploaded company")
async def create(profile_id: str, body: CoverLetterRequest, conn: sqlite3.Connection = Depends(get_conn)) -> CoverLetterOut:
    profile = confirmed_profile(conn, profile_id)
    try:
        target = load_target(conn, profile_id, body.job_id, body.company_id)
    except TargetNotFound as exc:
        raise HTTPException(404, str(exc)) from exc

    cv_id = outreach_repo.latest_tailored_cv(conn, profile_id, target.job_id, target.company_id)
    cv = tailored.get(conn, cv_id).cv if cv_id else None
    recipients = find_recipients(target.description)
    company_url = target.url if target.kind == "company" else website_for(recipients[0] if recipients else None)
    try:
        found, site_text = await research(target, company_url, recipients)
    except llm.LLMError:
        found, site_text = None, ""
    try:
        letter, report = await write_letter(
            profile=profile.profile, raw_text=profiles.get_raw_text(conn, profile_id) or "",
            portfolio=profile.portfolio, target=target, research=found or CompanyResearch(), site_text=site_text,
            cv=cv, match_reasons=outreach_repo.match_reasons(conn, profile_id, target.job_id),
            to_name=body.to_name, siwes=profile.preferences.siwes, journey=profile.preferences.story,
            voice=profile.preferences.voice,
        )
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    pages = documents.page_count(await run_in_threadpool(render_pdf, letter))
    if pages > 1:
        report.warnings.append(f"The letter runs to {pages} pages; the rules allow one. Shorten it.")
    audit.record(conn, profile_id, "Wrote a cover letter", target.company or target.label)
    return repository.create(conn, profile_id=profile_id, job_id=target.job_id, company_id=target.company_id,
                             purpose=target.purpose, letter=letter, report=report)


@router.get("/profiles/{profile_id}/cover-letters", response_model=list[CoverLetterOut])
def list_for_profile(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> list[CoverLetterOut]:
    if not profiles.get(conn, profile_id):
        raise HTTPException(404, "Profile not found.")
    return repository.list_for_profile(conn, profile_id)


def _get(conn: sqlite3.Connection, letter_id: str) -> CoverLetterOut:
    found = repository.get(conn, letter_id)
    if not found:
        raise HTTPException(404, "Cover letter not found.")
    return found


@router.get("/cover-letters/{letter_id}", response_model=CoverLetterOut)
def get_one(letter_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> CoverLetterOut:
    return _get(conn, letter_id)


@router.put("/cover-letters/{letter_id}", response_model=CoverLetterOut, summary="Edit the letter's text")
def edit(letter_id: str, body: CoverLetterEdit, conn: sqlite3.Connection = Depends(get_conn)) -> CoverLetterOut:
    found = _get(conn, letter_id)
    changes = body.model_dump(exclude_none=True)
    if "to whom it may concern" in (changes.get("greeting") or "").lower():
        raise HTTPException(400, "The CV rules never use \"To whom it may concern\"; use \"Dear Hiring Team:\".")
    return repository.update_letter(conn, letter_id, found.letter.model_copy(update=changes))


@router.get("/cover-letters/{letter_id}/versions", summary="Earlier wording, newest first")
def versions(letter_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    _get(conn, letter_id)
    return repository.versions(conn, letter_id)


@router.get("/cover-letters/{letter_id}/{fmt}",
            summary="Download: pdf (LaTeX layout), tex (LaTeX source) or docx (Word), matching the CV")
def download(letter_id: str, fmt: Literal["pdf", "docx", "tex"], conn: sqlite3.Connection = Depends(get_conn)) -> Response:
    found = _get(conn, letter_id)
    name = filename(found.letter, fmt, kind="Cover_Letter")
    return Response(content=render(found.letter, fmt), media_type=MEDIA_TYPES[fmt],
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
