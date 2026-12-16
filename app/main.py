from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.db import connect
from app.jobs.router import router as jobs_router
from app.matching.router import router as matching_router
from app.outreach.router import router as outreach_router
from app.portfolio.router import router as portfolio_router
from app.profile.router import router as profile_router
from app.tailoring.router import router as tailoring_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.db = connect(get_settings().db_path)
    yield
    app.state.db.close()


app = FastAPI(title="Scout", version="0.1.0", lifespan=lifespan)
app.include_router(profile_router)
app.include_router(portfolio_router)
app.include_router(jobs_router)
app.include_router(matching_router)
app.include_router(tailoring_router)
app.include_router(outreach_router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
