import os
import re
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field

from app import audit, backup, cloud, latex, owner, settings_store, trace, who
from app.companies import service as lists
from app.config import get_gemini_models, get_settings
from app.deps import get_conn
from app.outreach import gmail
from app.outreach import repository as outreach_repo
from app.profile import repository as profiles
from app.settings_store import AppSettings
from app.tracker import service
from app.tracker.service import Outcome, Tracker

router = APIRouter(tags=["tracker"])
DASHBOARD = Path(__file__).resolve().parent.parent / "static" / "dashboard.html"  # says how to build the React app
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "dist"
# Set here because Windows can report the wrong type for .js, which browsers then refuse to run.
ASSET_TYPES = {".js": "text/javascript", ".css": "text/css"}


@router.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/dashboard")


@router.get("/dashboard", include_in_schema=False)
def dashboard():
    built = FRONTEND / "index.html"
    return FileResponse(built if built.is_file() else DASHBOARD, media_type="text/html",
                        headers={"Cache-Control": "no-cache"})  # so a new build shows up straight away


@router.get("/assets/{name}", include_in_schema=False)
def asset(name: str):
    folder = (FRONTEND / "assets").resolve()
    path = (folder / name).resolve()
    if path.parent != folder or not path.is_file():
        raise HTTPException(404, "Not found.")
    return FileResponse(path, media_type=ASSET_TYPES.get(path.suffix))


@router.get("/profiles/{profile_id}/tracker", response_model=Tracker,
            summary="Every application with its stage: started, email drafted / approved / sent, finished...")
def tracker(profile_id: str, conn: sqlite3.Connection = Depends(get_conn)) -> Tracker:
    if not profiles.get(conn, profile_id):
        raise HTTPException(404, "Profile not found.")
    return service.build(conn, profile_id)


class OutcomeIn(BaseModel):
    outcome: Outcome | None = Field(None, description="Leave empty to go back to Scout's own stage.")
    notes: str | None = Field(None, max_length=2000)


@router.put("/profiles/{profile_id}/tracker/{target}", status_code=204,
            summary="Record what happened: applied, replied, interview, offer, rejected, no_response, withdrawn")
def set_outcome(profile_id: str, target: str, body: OutcomeIn, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    if not profiles.get(conn, profile_id):
        raise HTTPException(404, "Profile not found.")
    if not re.fullmatch(r"(job|company)-\d+", target):
        raise HTTPException(400, "Target looks like 'job-12' or 'company-3'.")
    service.set_outcome(conn, profile_id, target, body.outcome, body.notes)


@router.get("/settings", response_model=AppSettings)
def get_settings_(conn: sqlite3.Connection = Depends(get_conn)) -> AppSettings:
    return settings_store.get(conn)


@router.put("/settings", response_model=AppSettings,
            summary="Turn auto-send on or off (off: every email waits for your approval)")
def put_settings(body: AppSettings, conn: sqlite3.Connection = Depends(get_conn)) -> AppSettings:
    changes = body.model_dump(exclude_unset=True)  # so changing one setting leaves the others alone
    if changes.get("paused") is False:
        changes["pause_reason"] = None
    if "tier" in changes:
        changes["auto_send"] = changes["tier"] == 4
    elif "auto_send" in changes:
        before = settings_store.get(conn).tier
        changes["tier"] = 4 if changes["auto_send"] else 2 if before == 4 else before
    saved = settings_store.put(conn, settings_store.get(conn).model_copy(update=changes))
    audit.record(conn, None, "Changed settings", ", ".join(f"{k}: {v}" for k, v in changes.items()))
    return saved


@router.get("/usage", summary="Gemini calls and tokens used, your limits, and the latest calls Scout made")
def usage(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    s = settings_store.get(conn)
    return {**trace.usage(conn), "daily_token_limit": s.daily_token_limit, "monthly_token_limit": s.monthly_token_limit, "owner_daily_cap": owner.person_cap(conn),
            "calls": trace.recent(conn)}


@router.get("/status", summary="Is everything Scout needs set up and working?")
async def status(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    try:
        mail = await run_in_threadpool(gmail.status)
    except Exception as exc:  # network trouble shouldn't break the dashboard
        mail = {"connected": False, "detail": f"Couldn't check Gmail: {exc}"}
    jobs = conn.execute("SELECT COUNT(*) AS n, MAX(last_seen) AS last FROM jobs").fetchone()
    running = [r["id"] for r in conn.execute("SELECT id FROM company_lists WHERE profile_id IN (SELECT id FROM profiles WHERE user_id = ?)", (who.me(),)) if lists.is_running(r["id"])]
    return {
        "gemini": {"configured": bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")),
                   "models": get_gemini_models()},
        "gmail": mail,
        "latex": latex.engine() is not None,
        "tier": settings_store.get(conn).tier,
        "auto_send": settings_store.get(conn).auto_send,
        "paused": settings_store.get(conn).paused,
        "pause_reason": settings_store.get(conn).pause_reason,
        "sends_today": outreach_repo.sent_in_last_day(conn),
        "max_sends_per_day": get_settings().max_sends_per_day,
        "jobs": {"stored": jobs["n"], "last_refreshed": jobs["last"]},
        "review_queue": conn.execute("SELECT COUNT(*) FROM outreach WHERE status = 'draft' AND profile_id IN (SELECT id FROM profiles WHERE user_id = ?)", (who.me(),)).fetchone()[0],
        "do_not_contact": conn.execute("SELECT COUNT(*) FROM do_not_contact WHERE user_id = ?", (who.me(),)).fetchone()[0],
        "company_lists_running": running,
        "backup_problem": cloud.status(backup.folder(request.app.state.db_path))["problem"] if owner.is_owner(conn, who.me()) else None,
    }
