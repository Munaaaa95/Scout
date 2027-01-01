"""Gmail access for Scout.

Scope: gmail.compose only, which lets Scout create drafts and send them, but
not read your mailbox. Nothing is sent until you approve it,
unless you turn on auto-send.

Uses a Google OAuth client of type "Web application". One-time setup:
    1. Start Scout:  uvicorn app.main:app
    2. Open http://localhost:8000/gmail/connect and approve access.
Check it works:
    python -m app.outreach.gmail status
    python -m app.outreach.gmail test-draft    # puts a test draft in your own Drafts folder
"""

import base64
import json
import logging
import os
import secrets
import sys
import threading
import time
from email.message import EmailMessage
from pathlib import Path

from app import trace, vault, who

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]
API = "https://gmail.googleapis.com/gmail/v1/users/me"
PENDING_TTL = 600  # seconds a sign-in may take before it has to start again


class GmailNotConnected(RuntimeError):
    pass


class GmailAuthError(RuntimeError):
    pass


def client_secret_path() -> Path:
    return Path(os.getenv("GMAIL_CLIENT_SECRET_FILE", "secrets/gmail_client_secret.json"))


def token_path() -> Path:
    """Where the sign-in of whoever this is being done for is kept: one file each."""
    old = Path(os.getenv("GMAIL_TOKEN_FILE", "data/gmail_token.json"))
    return old.parent / "gmail_tokens" / f"{who.me()}.json" if who.me() else old


def claim_token(user_id: str) -> None:
    """The Gmail connected before Scout had accounts goes to the account that takes over the rest."""
    with who.acting_as(""):
        old = token_path()
    with who.acting_as(user_id):
        new = token_path()
    if old.exists():
        new.parent.mkdir(parents=True, exist_ok=True)
        os.replace(old, new)


def forget_token() -> None:
    token_path().unlink(missing_ok=True)


def redirect_uri() -> str:
    """Must match an "Authorised redirect URI" on the OAuth client exactly."""
    return os.getenv("GMAIL_REDIRECT_URI", "http://localhost:8000/gmail/oauth/callback")


def _flow(**kwargs):
    from google_auth_oauthlib.flow import Flow

    secret = client_secret_path()
    if not secret.exists():
        raise GmailAuthError(
            f"No OAuth client file at {secret}. In Google Cloud Console open Clients, pick your "
            "Web application client, click Download JSON, and save it there."
        )
    config = json.loads(secret.read_text())
    if "web" not in config:
        raise GmailAuthError(
            "That OAuth client file isn't for a Web application client. Create a client of type "
            "'Web application' and download its JSON."
        )
    return Flow.from_client_config(config, SCOPES, redirect_uri=redirect_uri(), **kwargs)


# state -> (PKCE code verifier, created at, whose sign-in it is). In memory: a sign-in must finish in the same app run.
_pending: dict[str, tuple[str, float, str]] = {}
_lock = threading.Lock()


def start_web_auth() -> str:
    """Begin sign-in. Returns the Google URL to send the browser to."""
    flow = _flow()
    state = secrets.token_urlsafe(24)
    url, _ = flow.authorization_url(state=state, prompt="consent", access_type="offline")
    now = time.time()
    with _lock:
        for s, (_, created, _user) in list(_pending.items()):
            if now - created > PENDING_TTL:
                del _pending[s]
        _pending[state] = (flow.code_verifier, now, who.me())
    return url


def finish_web_auth(*, state: str, code: str) -> str:
    """Complete sign-in from Google's redirect. Saves the token and returns the connected address."""
    with _lock:
        entry = _pending.pop(state, None)
    if entry is None or time.time() - entry[1] > PENDING_TTL or entry[2] != who.me():
        raise GmailAuthError("This sign-in link has expired or was already used. Start again at /gmail/connect.")
    flow = _flow(state=state, code_verifier=entry[0], autogenerate_code_verifier=False)
    try:
        flow.fetch_token(code=code)
    except Exception as exc:  # oauthlib raises several error types for a bad or reused code
        raise GmailAuthError(f"Google didn't accept the sign-in: {exc}") from exc
    if not flow.credentials.refresh_token:
        raise GmailAuthError("Google didn't return a refresh token. Remove Scout's access in your Google "
                             "account settings and connect again.")
    _save(flow.credentials)
    return profile_email()


def _save(creds) -> None:
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, creds.to_json())


def _write(path: Path, text: str) -> None:
    """Encrypted, and swapped in whole, so stopping halfway can't lose the sign-in that was there."""
    part = path.with_suffix(".part")
    part.write_bytes(vault.encrypt(text))
    os.replace(part, path)


def encrypt_saved() -> None:
    """At startup: encrypt sign-ins saved before Scout encrypted them."""
    with who.acting_as(""):
        old = token_path()
    for path in [old, *(old.parent / "gmail_tokens").glob("*.json")]:
        try:
            if path.exists() and (data := path.read_bytes()).lstrip().startswith(b"{"):
                _write(path, data.decode())
        except Exception:  # that one still works as it is; try again at the next start
            log.exception("Couldn't encrypt the Gmail sign-in in %s", path)


def credentials():
    """Saved credentials, refreshed if needed. Raises GmailNotConnected if sign-in is needed."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    path = token_path()
    if not path.exists():
        raise GmailNotConnected("Gmail isn't connected yet. Connect it in Settings.")
    data = path.read_bytes()
    try:
        text = data.decode() if data.lstrip().startswith(b"{") else vault.decrypt(data)
    except vault.CantDecrypt as exc:
        raise GmailNotConnected("Scout can't unlock the saved Gmail sign-in, because its key is missing or has "
                                "changed. Connect Gmail again in Settings.") from exc
    creds = Credentials.from_authorized_user_info(json.loads(text), SCOPES)
    if not creds.valid:
        if not creds.refresh_token:
            raise GmailNotConnected("Gmail sign-in has no refresh token. Connect it again in Settings.")
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            # Apps in Google's "Testing" mode get refresh tokens that expire after 7 days.
            raise GmailNotConnected(
                "Gmail sign-in has expired (apps in Testing mode must sign in again every 7 days). "
                "Connect it again in Settings."
            ) from exc
        _save(creds)
    return creds


def _session():
    from google.auth.transport.requests import AuthorizedSession

    return AuthorizedSession(credentials())


def _check(response) -> dict:
    if response.status_code >= 400:
        try:
            message = response.json()["error"]["message"]
        except (ValueError, KeyError):
            message = response.text[:200]
        raise RuntimeError(f"Gmail API error {response.status_code}: {message}")
    return response.json() if response.content else {}


def profile_email() -> str:
    return _check(_session().get(f"{API}/profile", timeout=30))["emailAddress"]


def build_message(*, to: str, subject: str, body: str, sender: str | None = None,
                  attachments: list[tuple[str, bytes, str]] | None = None) -> str:
    """RFC 2822 message, base64url-encoded as the Gmail API expects."""
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    if sender:
        msg["From"] = sender
    msg.set_content(body)
    for filename, data, mime in attachments or []:
        maintype, _, subtype = mime.partition("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def create_draft(*, to: str, subject: str, body: str, attachments: list[tuple[str, bytes, str]] | None = None) -> str:
    """Create a Gmail draft. Returns the draft id."""
    raw = build_message(to=to, subject=subject, body=body, attachments=attachments)
    draft_id = _check(_session().post(f"{API}/drafts", json={"message": {"raw": raw}}, timeout=60))["id"]
    trace.record("gmail", "Made a Gmail draft")
    return draft_id


def send_draft(draft_id: str) -> str:
    """Send an existing draft. Returns the sent message id."""
    return _check(_session().post(f"{API}/drafts/send", json={"id": draft_id}, timeout=60))["id"]


class DraftGone(RuntimeError):
    """The Gmail draft no longer exists (sent or deleted in Gmail)."""


def send_draft_checked(draft_id: str) -> str:
    """Like send_draft, but raises DraftGone if Gmail no longer has the draft."""
    response = _session().post(f"{API}/drafts/send", json={"id": draft_id}, timeout=60)
    if response.status_code == 404:
        raise DraftGone(draft_id)
    message_id = _check(response)["id"]
    trace.record("gmail", "Sent an email")
    return message_id


def delete_draft(draft_id: str) -> bool:
    """Delete a draft. False if it was already gone (sent or deleted in Gmail)."""
    response = _session().delete(f"{API}/drafts/{draft_id}", timeout=30)
    if response.status_code == 404:
        return False
    _check(response)
    return True


def status() -> dict:
    try:
        return {"connected": True, "email": profile_email()}
    except GmailNotConnected as exc:
        return {"connected": False, "detail": str(exc)}


def _main(argv: list[str]) -> int:
    from dotenv import load_dotenv

    load_dotenv()
    cmd = argv[0] if argv else "status"
    try:
        if cmd == "auth":
            print("Start Scout (uvicorn app.main:app), then open http://localhost:8000/gmail/connect "
                  "in your browser to connect Gmail.")
        elif cmd == "status":
            print(json.dumps(status(), indent=2))
        elif cmd == "test-draft":
            me = profile_email()
            draft = create_draft(to=me, subject="Scout test draft",
                                 body="This draft was created by Scout to check Gmail access. You can delete it.")
            print(f"Created draft {draft} addressed to {me}. Check your Gmail Drafts folder.")
        else:
            print(__doc__)
            return 2
    except GmailNotConnected as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
