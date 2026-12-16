from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool

from app.outreach import gmail

router = APIRouter(prefix="/gmail", tags=["outreach"])


@router.get("/status", summary="Is Gmail connected, and as which address?")
async def status() -> dict:
    return await run_in_threadpool(gmail.status)
