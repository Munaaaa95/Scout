"""Gmail access for Scout.

Scope: gmail.compose only, which lets Scout create drafts and send them, but
not read your mailbox. Scout creates drafts; nothing is sent until you approve.

One-time setup (opens a browser to sign in):
    python -m app.outreach.gmail auth
Check it works:
    python -m app.outreach.gmail status
    python -m app.outreach.gmail test-draft    # puts a test draft in your own Drafts folder
"""

import base64
import json
import os
import sys
from email.message import EmailMessage
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]
API = "https://gmail.googleapis.com/gmail/v1/users/me"


class GmailNotConnected(RuntimeError):
    pass


def client_secret_path() -> Path:
    return Path(os.getenv("GMAIL_CLIENT_SECRET_FILE", "secrets/gmail_client_secret.json"))


def token_path() -> Path:
    return Path(os.getenv("GMAIL_TOKEN_FILE", "data/gmail_token.json"))


def authorize() -> str:
    """Run Google's sign-in in the browser and save the token. Returns the connected address."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    secret = client_secret_path()
    if not secret.exists():
        raise GmailNotConnected(
            f"No OAuth client file at {secret}. Download it from Google Cloud Console "
            "(Clients > your Desktop client > Download JSON) and save it there."
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True, prompt="consent")
    _save(creds)
    return profile_email()


def _save(creds) -> None:
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(creds.to_json())


def credentials():
    """Saved credentials, refreshed if needed. Raises GmailNotConnected if sign-in is needed."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    path = token_path()
    if not path.exists():
        raise GmailNotConnected("Gmail isn't connected yet. Run: python -m app.outreach.gmail auth")
    creds = Credentials.from_authorized_user_file(str(path), SCOPES)
    if not creds.valid:
        if not creds.refresh_token:
            raise GmailNotConnected("Gmail sign-in has no refresh token. Run: python -m app.outreach.gmail auth")
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            # Apps in Google's "Testing" mode get refresh tokens that expire after 7 days.
            raise GmailNotConnected(
                "Gmail sign-in has expired (apps in Testing mode must sign in again every 7 days). "
                "Run: python -m app.outreach.gmail auth"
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
                  attachment: tuple[str, bytes, str] | None = None) -> str:
    """RFC 2822 message, base64url-encoded as the Gmail API expects."""
    msg = EmailMessage()
    msg["To"] = to
    msg["Subject"] = subject
    if sender:
        msg["From"] = sender
    msg.set_content(body)
    if attachment:
        filename, data, mime = attachment
        maintype, _, subtype = mime.partition("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def create_draft(*, to: str, subject: str, body: str, attachment: tuple[str, bytes, str] | None = None) -> str:
    """Create a Gmail draft. Returns the draft id."""
    raw = build_message(to=to, subject=subject, body=body, attachment=attachment)
    return _check(_session().post(f"{API}/drafts", json={"message": {"raw": raw}}, timeout=60))["id"]


def send_draft(draft_id: str) -> str:
    """Send an existing draft. Returns the sent message id."""
    return _check(_session().post(f"{API}/drafts/send", json={"id": draft_id}, timeout=60))["id"]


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
            print(f"Connected Gmail: {authorize()}")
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
