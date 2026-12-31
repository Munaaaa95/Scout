import sqlite3

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from app import llm
from app.deps import confirmed_profile, get_conn
from app.matching import repository, service
from app.matching.models import MatchOut, MatchRequest, MatchRunResult
from app.profile import repository as profiles

router = APIRouter(prefix="/profiles/{profile_id}/matches", tags=["matching"])


def _profile(conn: sqlite3.Connection, profile_id: str):
    profile = profiles.get(conn, profile_id)
    if not profile:
        raise HTTPException(404, "Profile not found.")
    return profile


@router.post("", response_model=MatchRunResult, summary="Shortlist stored jobs for this profile and score them with Gemini")
async def run(
    profile_id: str,
    request: MatchRequest = Body(default_factory=MatchRequest),
    conn: sqlite3.Connection = Depends(get_conn),
) -> MatchRunResult:
    profile = confirmed_profile(conn, profile_id)
    try:
        return await service.run_matching(conn, profile, request)
    except llm.LLMRateLimited as exc:
        raise HTTPException(503, str(exc)) from exc
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("", response_model=list[MatchOut], summary="Scored matches, best first")
def list_matches(
    profile_id: str,
    min_score: int = Query(0, ge=0, le=100),
    limit: int = Query(50, ge=1, le=200),
    conn: sqlite3.Connection = Depends(get_conn),
) -> list[MatchOut]:
    _profile(conn, profile_id)
    return repository.list_matches(conn, profile_id, min_score=min_score, limit=limit)
