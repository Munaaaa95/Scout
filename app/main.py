import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI

from app import accounts, backup, owner, trace
from app.config import get_settings
from app.db import connect
from app.jobs.router import router as jobs_router
from app.matching.router import router as matching_router
from app.companies import service as company_lists
from app.companies.router import router as companies_router
from app.cover_letters.router import router as letters_router
from app.discovery import service as discovery
from app.discovery.router import router as discovery_router
from app.outreach import gmail, queue
from app.outreach.direct import router as direct_router
from app.outreach.uploads import resume_router, siwes_letter_router
from app.outreach.queue import router as queue_router
from app.outreach.router import router as outreach_router
from app.portfolio.router import router as portfolio_router
from app.profile.router import router as profile_router
from app.tailoring.router import router as tailoring_router
from app.tracker.router import router as tracker_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.db_path = get_settings().db_path
    app.state.db = connect(app.state.db_path)  # for background work; requests open their own
    trace.configure(app.state.db_path)
    gmail.encrypt_saved()
    queue.recover_interrupted(app.state.db)  # before anything can start sending
    discovery.recover(app.state.db)
    company_lists.resume_all(app.state.db)  # finish lists interrupted by a restart
    retries = asyncio.create_task(queue.retry_forever(app.state.db))
    daily = asyncio.create_task(discovery.daily_forever(app.state.db))
    backups = asyncio.create_task(backup.daily_forever(app.state.db_path))
    yield
    for loop in (daily, retries, backups):
        loop.cancel()
        with suppress(asyncio.CancelledError):
            await loop
    await discovery.stop_all()
    trace.configure(None)
    app.state.db.close()


app = FastAPI(title="Scout", version="0.1.0", lifespan=lifespan, dependencies=[Depends(accounts.guard)])
app.include_router(accounts.router)
app.include_router(owner.router)
app.include_router(profile_router)
app.include_router(portfolio_router)
app.include_router(jobs_router)
app.include_router(discovery_router)
app.include_router(matching_router)
app.include_router(tailoring_router)
app.include_router(letters_router)
app.include_router(queue_router)
app.include_router(direct_router)
app.include_router(siwes_letter_router)
app.include_router(resume_router)
app.include_router(companies_router)
app.include_router(tracker_router)
app.include_router(outreach_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
