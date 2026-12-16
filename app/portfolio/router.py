import os
import sqlite3

import httpx2
from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel

from app import llm
from app.deps import get_conn
from app.portfolio.extract import extract_items
from app.portfolio.sources import FetchError, fetch_github, fetch_site, split_links
from app.profile import repository as profiles
from app.profile.models import PortfolioItem, ProfileOut

router = APIRouter(prefix="/profiles/{profile_id}/portfolio", tags=["portfolio"])

USER_AGENT = "Scout/0.1 (personal job search assistant)"


class PortfolioRequest(BaseModel):
    github_username: str | None = None
    urls: list[str] = []
    use_cv_links: bool = True  # also read GitHub / websites listed on the CV


class SourceStatus(BaseModel):
    source: str
    ok: bool
    detail: str | None = None


class PortfolioResult(BaseModel):
    profile: ProfileOut
    sources: list[SourceStatus]


@router.post("", response_model=PortfolioResult,
             summary="Read GitHub and portfolio sites, and save the projects found on the profile")
async def refresh(
    profile_id: str,
    body: PortfolioRequest = Body(default_factory=PortfolioRequest),
    conn: sqlite3.Connection = Depends(get_conn),
) -> PortfolioResult:
    profile = profiles.get(conn, profile_id)
    if not profile:
        raise HTTPException(404, "Profile not found.")

    cv_user, cv_sites = split_links(profile.profile.links) if body.use_cv_links else (None, [])
    req_user, req_sites = split_links(body.urls)
    username = body.github_username or req_user or cv_user
    sites = list(dict.fromkeys(req_sites + cv_sites))
    if not username and not sites:
        raise HTTPException(400, "No GitHub username or website found. Pass github_username or urls.")

    docs, statuses = [], []
    async with httpx2.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        if username:
            try:
                found = await fetch_github(client, username, os.getenv("GITHUB_TOKEN") or None)
                docs += found
                statuses.append(SourceStatus(source=f"github:{username}", ok=True, detail=f"{len(found)} repositories read"))
            except (FetchError, httpx2.HTTPError) as exc:
                statuses.append(SourceStatus(source=f"github:{username}", ok=False, detail=str(exc)))
        for i, url in enumerate(sites):
            try:
                found = await fetch_site(client, url, i)
                docs += found
                statuses.append(SourceStatus(source=url, ok=True, detail=f"{len(found)} page(s) read"))
            except (FetchError, httpx2.HTTPError) as exc:
                statuses.append(SourceStatus(source=url, ok=False, detail=str(exc) or type(exc).__name__))

    if not docs:
        raise HTTPException(502, {"message": "Couldn't read any source.", "sources": [s.model_dump() for s in statuses]})
    try:
        items = await extract_items(docs)
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc

    updated = profiles.update(conn, profile_id, portfolio=items)
    return PortfolioResult(profile=updated, sources=statuses)


@router.put("", response_model=ProfileOut, summary="Edit or remove portfolio items")
def replace(profile_id: str, items: list[PortfolioItem], conn: sqlite3.Connection = Depends(get_conn)) -> ProfileOut:
    updated = profiles.update(conn, profile_id, portfolio=items)
    if not updated:
        raise HTTPException(404, "Profile not found.")
    return updated
