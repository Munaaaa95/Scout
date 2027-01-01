"""What only Scout's owner decides: who may join, who is blocked, and how much Gemini everyone may use."""

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app import audit, backup, cloud, mail, who
from app.deps import get_conn
from app.outreach.models import EmailAddress


class SiteSettings(BaseModel):
    signups: Literal["invite", "open", "closed"] = Field("invite", description="invite: only emails you've added. open: anyone. closed: nobody new.")
    person_daily_tokens: int | None = Field(150_000, ge=1, description="Most Gemini tokens each person but you may use in 24 hours. Empty: no cap.")
    total_daily_tokens: int | None = Field(None, ge=1, description="Most for everyone together, you included, in 24 hours.")
    total_monthly_tokens: int | None = Field(None, ge=1, description="Most for everyone together, you included, in 30 days.")


def site(conn: sqlite3.Connection) -> SiteSettings:
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'site'").fetchone()
    return SiteSettings.model_validate_json(row["value"]) if row else SiteSettings()


def _tokens(conn: sqlite3.Connection, days: int, user_id: str | None = None) -> int:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    mine, params = (" AND user_id = ?", (since, user_id)) if user_id is not None else ("", (since,))
    return conn.execute(f"SELECT COALESCE(SUM(tokens_in + tokens_out), 0) FROM call_log WHERE kind = 'model' AND at >= ?{mine}", params).fetchone()[0]


def is_blocked(conn: sqlite3.Connection, user_id: str) -> bool:
    row = conn.execute("SELECT blocked FROM users WHERE id = ?", (user_id,)).fetchone()
    return bool(row and row["blocked"])


def is_owner(conn: sqlite3.Connection, user_id: str) -> bool:
    row = conn.execute("SELECT is_owner FROM users WHERE id = ?", (user_id,)).fetchone()
    return bool(row and row["is_owner"])


def person_cap(conn: sqlite3.Connection) -> int | None:
    """The owner's cap on whoever this is being done for. The owner has none of their own."""
    return None if is_owner(conn, who.me()) else site(conn).person_daily_tokens


def gemini_problem(conn: sqlite3.Connection) -> str | None:
    """Why the owner's rules stop this person's next Gemini request, or None."""
    if is_blocked(conn, who.me()):
        return "This account is blocked."
    s, cap = site(conn), person_cap(conn)
    if cap is not None and _tokens(conn, 1, who.me()) >= cap:
        return f"You've used the {cap:,} Gemini tokens you're allowed in 24 hours. Try again later, or ask Scout's owner for more."
    for limit, days, words in ((s.total_daily_tokens, 1, "today"), (s.total_monthly_tokens, 30, "this month")):
        if limit is not None and _tokens(conn, days) >= limit:
            return f"Everyone together has used all the Gemini tokens allowed {words}. Try again later, or ask Scout's owner for more."
    return None


# ---------- routes ----------

def owner_only(conn: sqlite3.Connection = Depends(get_conn)) -> None:
    if not is_owner(conn, who.me()):
        raise HTTPException(403, "Only Scout's owner can do that.")


router = APIRouter(prefix="/owner", tags=["owner"], dependencies=[Depends(owner_only)])


class Person(BaseModel):
    id: str
    name: str
    email: str
    joined: str
    owner: bool
    confirmed: bool
    blocked: bool
    tokens_today: int
    tokens_month: int


class Overview(BaseModel):
    settings: SiteSettings
    people: list[Person]
    invites: list[str]  # emails that haven't joined yet
    mail_on: bool
    tokens_today: int
    tokens_month: int
    cloud_backup: dict


@router.get("", response_model=Overview, summary="People, invitations and Gemini use. Never what's in anyone's account")
def overview(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Overview:
    people = [Person(id=r["id"], name=r["name"], email=r["email"], joined=r["created_at"], owner=bool(r["is_owner"]),
                     confirmed=bool(r["verified_at"]), blocked=bool(r["blocked"]), tokens_today=_tokens(conn, 1, r["id"]),
                     tokens_month=_tokens(conn, 30, r["id"])) for r in conn.execute("SELECT * FROM users ORDER BY created_at")]
    invites = [r["email"] for r in conn.execute("SELECT email FROM invites WHERE email NOT IN (SELECT email FROM users) ORDER BY created_at DESC")]
    return Overview(settings=site(conn), people=people, invites=invites, mail_on=mail.on(), tokens_today=_tokens(conn, 1), tokens_month=_tokens(conn, 30),
                    cloud_backup=cloud.status(backup.folder(request.app.state.db_path)))


@router.put("/settings", response_model=SiteSettings, summary="Change who may join and the Gemini caps")
def put_settings(body: SiteSettings, conn: sqlite3.Connection = Depends(get_conn)) -> SiteSettings:
    changes = body.model_dump(exclude_unset=True)
    saved = site(conn).model_copy(update=changes)
    with conn:
        conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES ('site', ?)", (saved.model_dump_json(),))
    audit.record(conn, None, "Changed Scout's rules", ", ".join(f"{k}: {v}" for k, v in changes.items()))
    return saved


class Invite(BaseModel):
    email: EmailAddress


@router.post("/invites", status_code=204, summary="Let this email create an account")
def invite(body: Invite, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    with conn:
        conn.execute("INSERT OR IGNORE INTO invites (email, created_at) VALUES (?, ?)", (body.email.lower(), datetime.now(timezone.utc).isoformat()))


@router.delete("/invites/{address}", status_code=204, summary="Take back an invitation that hasn't been used")
def uninvite(address: str, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    with conn:
        conn.execute("DELETE FROM invites WHERE email = ?", (address.lower(),))


class Blocked(BaseModel):
    blocked: bool


@router.put("/people/{user_id}", status_code=204, summary="Block someone (signs them out and stops their emails and searches), or let them back in")
def block(user_id: str, body: Blocked, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Person not found.")
    if row["is_owner"]:
        raise HTTPException(409, "You can't block the owner.")
    with conn:
        conn.execute("UPDATE users SET blocked = ? WHERE id = ?", (int(body.blocked), user_id))
        if body.blocked:
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    audit.record(conn, None, "Blocked someone" if body.blocked else "Unblocked someone", row["email"])


@router.post("/test-email", status_code=204, summary="Send yourself an email, to check Scout's own email works")
async def test_email(conn: sqlite3.Connection = Depends(get_conn)) -> None:
    to = conn.execute("SELECT email FROM users WHERE id = ?", (who.me(),)).fetchone()["email"]
    try:
        await run_in_threadpool(mail.send, to, "Scout can send email", "This is a test. Scout's sign-up and password codes will arrive like this one.")
    except mail.MailError as exc:
        raise HTTPException(502, str(exc)) from exc
