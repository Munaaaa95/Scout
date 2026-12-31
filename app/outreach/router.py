from html import escape

from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse

from app.outreach import gmail

router = APIRouter(prefix="/gmail", tags=["outreach"])


def _page(title: str, message: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><title>Scout · {escape(title)}</title>"
        f"<body style='font-family:system-ui;max-width:36rem;margin:4rem auto;line-height:1.5'>"
        f"<h1>{escape(title)}</h1><p>{escape(message)}</p></body>",
        status_code=status,
    )


@router.get("/status", summary="Is Gmail connected, and as which address?")
async def status() -> dict:
    return await run_in_threadpool(gmail.status)


@router.get("/connect", summary="Open this in a browser to connect Gmail", response_class=RedirectResponse)
async def connect(request: Request):
    # Google sends people back to one address. A browser counts localhost and 127.0.0.1 as different sites, so
    # someone signed in on the other one would come back signed out.
    back, local = urlsplit(gmail.redirect_uri()), {"localhost", "127.0.0.1"}
    if request.url.hostname in local and back.hostname in local and request.url.hostname != back.hostname:
        return _page("Use Scout's other address", f"To connect Gmail, open Scout at {back.scheme}://{back.netloc}/ , sign in there, and connect it from that page.", 400)
    try:
        url = await run_in_threadpool(gmail.start_web_auth)
    except gmail.GmailAuthError as exc:
        return _page("Can't connect Gmail yet", str(exc), 500)
    return RedirectResponse(url)


@router.get("/oauth/callback", include_in_schema=False)
async def callback(state: str = "", code: str = "", error: str = ""):
    if error:
        reason = "You declined access." if error == "access_denied" else f"Google reported: {error}."
        return _page("Gmail not connected", f"{reason} You can try again at /gmail/connect.", 400)
    if not state or not code:
        return _page("Gmail not connected", "The sign-in response was incomplete. Start again at /gmail/connect.", 400)
    try:
        address = await run_in_threadpool(gmail.finish_web_auth, state=state, code=code)
    except gmail.GmailAuthError as exc:
        return _page("Gmail not connected", str(exc), 400)
    except Exception as exc:  # signed in and saved, but Gmail refused or couldn't be reached (e.g. API not enabled)
        return _page("Signed in, but Gmail isn't working yet",
                     f"Your sign-in was saved, but checking Gmail failed: {exc} Once that's fixed, "
                     "check /gmail/status; you shouldn't need to sign in again.", 502)
    return _page("Gmail connected", f"Scout can now create drafts in {address}. You can close this tab.")
