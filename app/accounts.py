"""Accounts: signing up, signing in, and the check that keeps everyone to their own things.

`guard` runs before every route. A route is private unless it's listed in PUBLIC, and an id in its address must belong
to the person signed in; anyone else's looks like it doesn't exist. Passwords are kept as scrypt hashes and session
tokens as SHA-256 hashes, so neither can be read back from the database.
"""

import base64
import hashlib
import hmac
import ipaddress
import os
import logging
import secrets
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app import audit, mail, owner, who
from app.db import open_connection
from app.deps import get_conn
from app.outreach.models import EmailAddress

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["accounts"])

COOKIE = "scout_session"
SESSION_DAYS = 30
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 3
MAX_FAILURES, FAILURE_WINDOW = 8, 15 * 60  # wrong passwords for one address from one place, and for how long they count
CODE_MINUTES, CODE_TRIES, CODES_A_DAY = 15, 5, 10  # so all the guesses at a six-digit code in a day come to 50

PUBLIC = {"/", "/dashboard", "/assets/{name}", "/health", "/auth/me", "/auth/sign-up", "/auth/sign-in", "/auth/sign-out",
          "/auth/verify", "/auth/send-code", "/auth/forgot", "/auth/reset"}  # these check the session or a code themselves
OWNERS = {  # id in the address -> who it belongs to
    "profile_id": "SELECT user_id FROM profiles WHERE id = ?",
    "outreach_id": "SELECT p.user_id FROM outreach x JOIN profiles p ON p.id = x.profile_id WHERE x.id = ?",
    "tailored_id": "SELECT p.user_id FROM tailored_cvs x JOIN profiles p ON p.id = x.profile_id WHERE x.id = ?",
    "letter_id": "SELECT p.user_id FROM cover_letters x JOIN profiles p ON p.id = x.profile_id WHERE x.id = ?",
    "list_id": "SELECT p.user_id FROM company_lists x JOIN profiles p ON p.id = x.profile_id WHERE x.id = ?",
}
MISSING = {"profile_id": "Profile not found.", "outreach_id": "Email not found.", "list_id": "List not found."}


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------- passwords ----------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${base64.b64encode(salt).decode()}${base64.b64encode(_scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)).decode()}"


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def password_matches(password: str, stored: str) -> bool:
    _, n, r, p, salt, expected = stored.split("$")
    return hmac.compare_digest(_scrypt(password, base64.b64decode(salt), int(n), int(r), int(p)), base64.b64decode(expected))


_failures: dict[tuple[str, str], list[float]] = {}
_lock = threading.Lock()


def _check_attempts(key: tuple[str, str], message: str = "Too many wrong passwords. Wait 15 minutes, then try again.") -> None:
    since = time.monotonic() - FAILURE_WINDOW
    with _lock:
        for k in [k for k, times in _failures.items() if times[-1] < since]:
            del _failures[k]
        if len([t for t in _failures.get(key, []) if t >= since]) >= MAX_FAILURES:
            raise HTTPException(429, message)


def _failed(key: tuple[str, str]) -> None:
    with _lock:
        _failures.setdefault(key, []).append(time.monotonic())


# ---------- accounts and sessions ----------

class UserOut(BaseModel):
    id: str
    name: str
    email: str
    owner: bool
    needs_code: bool  # must type the code Scout emailed before using anything


def _user(row: sqlite3.Row) -> UserOut:
    # The owner isn't held up, or a mistake in the mail settings would lock out the one person who can fix it.
    return UserOut(id=row["id"], name=row["name"], email=row["email"], owner=bool(row["is_owner"]),
                   needs_code=mail.on() and not row["verified_at"] and not row["is_owner"])


def by_email(conn: sqlite3.Connection, email: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def session_user(conn: sqlite3.Connection, token: str | None) -> UserOut | None:
    if not token:
        return None
    row = conn.execute("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ? AND u.blocked = 0",
                       (_digest(token), _now().isoformat())).fetchone()
    return _user(row) if row else None


def _start_session(conn: sqlite3.Connection, request: Request, response: Response, user_id: str) -> None:
    token = secrets.token_urlsafe(32)
    with conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ? OR token_hash = ?",
                     (_now().isoformat(), _digest(request.cookies.get(COOKIE, ""))))
        conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                     (_digest(token), user_id, _now().isoformat(), (_now() + timedelta(days=SESSION_DAYS)).isoformat()))
    # Lax: other websites can't use it to change anything here.
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https" or os.getenv("SCOUT_PUBLIC_URL", "").startswith("https://"), path="/")


def set_password(conn: sqlite3.Connection, user_id: str, password: str, keep_token: str = "") -> None:
    """Also signs the account out everywhere else."""
    hashed = hash_password(password)
    with conn:
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hashed, user_id))
        conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user_id, _digest(keep_token)))


def _on_this_computer(request: Request) -> bool:
    try:
        return ipaddress.ip_address(request.client.host).is_loopback
    except (AttributeError, ValueError):
        return False


def _becomes_owner(conn: sqlite3.Connection, request: Request) -> bool:
    return _on_this_computer(request) and not conn.execute("SELECT 1 FROM users WHERE is_owner = 1").fetchone()


def _claim(conn: sqlite3.Connection, user_id: str) -> None:
    """Give this account everything made before Scout had accounts."""
    conn.execute("UPDATE jobs SET added_by = ?, external_id = ? || '|' || external_id WHERE source = 'added by you' AND added_by = ''",
                 (user_id, user_id))
    for table in ("profiles", "do_not_contact", "call_log", "audit_log"):
        conn.execute(f"UPDATE {table} SET user_id = ? WHERE user_id = ''", (user_id,))
    conn.execute("UPDATE app_settings SET key = ? WHERE key = 'settings'", (f"settings:{user_id}",))


# ---------- codes sent by email ----------

MESSAGES = {
    "verify": ("Your Scout code: {code}", "Your code is {code}. Type it into Scout to confirm this email address is yours.\n\n"
               "It works for {minutes} minutes. If you didn't create a Scout account, ignore this email."),
    "reset": ("Your Scout password code: {code}", "Your code is {code}. Type it into Scout to choose a new password.\n\n"
              "It works for {minutes} minutes. If you didn't ask for this, ignore it: your password hasn't changed."),
}


def _code_hash(user_id: str, code: str) -> str:
    return hashlib.sha256(f"{user_id}|{code}".encode()).hexdigest()


def send_code(conn: sqlite3.Connection, user_id: str, email: str, purpose: str) -> None:
    """Email a new code, replacing any earlier one. Raises HTTPException if it's too soon or can't be sent."""
    now, code = _now(), f"{secrets.randbelow(10**6):06d}"
    row = conn.execute("SELECT * FROM email_codes WHERE user_id = ? AND purpose = ?", (user_id, purpose)).fetchone()
    day_start, count = now.isoformat(), 0
    if row:
        if row["sent_at"] > (now - timedelta(minutes=1)).isoformat():
            raise HTTPException(429, "Scout has just sent a code. Wait a minute before asking for another.")
        if row["day_start"] > (now - timedelta(days=1)).isoformat():
            day_start, count = row["day_start"], row["day_count"]
        if count >= CODES_A_DAY:
            raise HTTPException(429, "That's too many codes for one day. Try again tomorrow, or ask Scout's owner.")
    with conn:
        conn.execute("INSERT OR REPLACE INTO email_codes (user_id, purpose, code_hash, expires_at, tries, sent_at, day_start, day_count)"
                     " VALUES (?, ?, ?, ?, 0, ?, ?, ?)", (user_id, purpose, _code_hash(user_id, code),
                     (now + timedelta(minutes=CODE_MINUTES)).isoformat(), now.isoformat(), day_start, count + 1))
    subject, body = MESSAGES[purpose]
    try:
        mail.send(email, subject.format(code=code), body.format(code=code, minutes=CODE_MINUTES))
    except mail.MailError as exc:
        raise HTTPException(502, str(exc)) from exc


def use_code(conn: sqlite3.Connection, user_id: str, purpose: str, code: str) -> bool:
    """Is this the code? Each try is counted before it's compared, and a code works once."""
    with conn:
        counted = conn.execute("UPDATE email_codes SET tries = tries + 1 WHERE user_id = ? AND purpose = ? AND tries < ? AND expires_at > ?",
                               (user_id, purpose, CODE_TRIES, _now().isoformat())).rowcount
        return bool(counted and conn.execute("UPDATE email_codes SET code_hash = '', expires_at = '' WHERE user_id = ? AND purpose = ? AND code_hash = ?",
                                             (user_id, purpose, _code_hash(user_id, code.strip()))).rowcount)


def _verified(conn: sqlite3.Connection, user_id: str) -> None:
    """Their email is proven. If it's the one the server was told is the owner's, and there's no owner yet, that's them."""
    with conn:
        conn.execute("UPDATE users SET verified_at = COALESCE(verified_at, ?) WHERE id = ?", (_now().isoformat(), user_id))
        conn.execute("UPDATE users SET is_owner = 1 WHERE id = ? AND email = ? AND NOT EXISTS (SELECT 1 FROM users WHERE is_owner = 1)",
                     (user_id, _owner_email()))


def _owner_email() -> str:
    return os.getenv("SCOUT_OWNER_EMAIL", "").strip().lower()


def _may_join(conn: sqlite3.Connection, email: str, here: bool) -> None:
    """Raises HTTPException if this email may not create an account."""
    if not here and not mail.on():
        raise HTTPException(403, "Scout isn't taking new accounts yet: its owner needs to set up email first.")
    if mail.on() and email == _owner_email():
        return  # they still have to prove it's theirs
    rule = owner.site(conn).signups
    if rule == "closed":
        raise HTTPException(403, "Scout isn't taking new accounts.")
    if rule == "invite" and not conn.execute("SELECT 1 FROM invites WHERE email = ?", (email,)).fetchone():
        raise HTTPException(403, f"{email} hasn't been invited. Check the spelling, or ask Scout's owner to invite this exact address.")


# ---------- the check before every route ----------

async def guard(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    route = request.scope.get("route")
    if getattr(route, "path", None) in PUBLIC:
        return
    user = session_user(conn, request.cookies.get(COOKIE))
    if not user:
        raise HTTPException(401, "Sign in to Scout first.")
    if user.needs_code:
        raise HTTPException(403, "Confirm your email with the code Scout sent you first.")
    for name, value in request.path_params.items():
        if sql := OWNERS.get(name):
            row = conn.execute(sql, (value,)).fetchone()
            if not row or row["user_id"] != user.id:
                raise HTTPException(404, MISSING.get(name, "Not found."))
    who.become(user.id)


# ---------- routes ----------

class SignUp(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"\S")
    email: EmailAddress
    password: str = Field(min_length=8, max_length=200)


class SignIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class Me(BaseModel):
    user: UserOut | None
    first: bool = Field(description="Signing up here and now makes this the owner's account.")
    signups: str = Field(description="invite, open or closed")
    mail_on: bool = Field(description="Scout can send codes, so a forgotten password can be reset by email.")


@router.get("/me", response_model=Me, summary="Who is signed in, if anyone")
def me(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Me:
    return Me(user=session_user(conn, request.cookies.get(COOKIE)), first=_becomes_owner(conn, request),
              signups=owner.site(conn).signups, mail_on=mail.on())


@router.post("/sign-up", response_model=UserOut, status_code=201, summary="Create an account and sign in")
def sign_up(body: SignUp, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_conn)) -> UserOut:
    from app.outreach import gmail

    user_id, email = uuid.uuid4().hex, body.email.lower()
    here = _on_this_computer(request)
    # Whoever runs Scout is at its computer (or named in SCOUT_OWNER_EMAIL), so that's how the first owner is known.
    owns = _becomes_owner(conn, request)
    if not owns:
        place = ("sign-up", request.client.host if request.client else "")
        _check_attempts(place, "Too many sign-ups from here. Wait 15 minutes, then try again.")
        _failed(place)
        _may_join(conn, email, here)
    hashed = hash_password(body.password)
    # What was here before accounts goes to someone at this computer, never to a stranger who gets here first.
    claims = owns
    try:
        with conn:
            conn.execute("INSERT INTO users (id, name, email, password_hash, created_at, is_owner) VALUES (?, ?, ?, ?, ?, ?)",
                         (user_id, body.name.strip(), email, hashed, _now().isoformat(), int(owns)))
            if claims:
                _claim(conn, user_id)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "There's already an account with that email. Sign in instead.") from exc
    if claims:
        gmail.claim_token(user_id)
    _start_session(conn, request, response, user_id)
    user = _user(by_email(conn, email))
    if user.needs_code:
        _try_sending(conn, user)
    return user


def _try_sending(conn: sqlite3.Connection, user: UserOut) -> None:
    """The next page has a button to send it again, so trouble here doesn't stop them signing in."""
    try:
        send_code(conn, user.id, user.email, "verify")
    except HTTPException:
        pass


@router.post("/sign-in", response_model=UserOut, summary="Sign in with your email and password")
def sign_in(body: SignIn, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_conn)) -> UserOut:
    key = (body.email.strip().lower(), request.client.host if request.client else "")
    _check_attempts(key)
    row = by_email(conn, body.email)
    # An unknown address takes as long as a wrong password, so the time taken doesn't show who has an account.
    good = password_matches(body.password, row["password_hash"]) if row else bool(hash_password(body.password)) and False
    if not good:
        _failed(key)
        raise HTTPException(401, "That email and password don't match an account.")
    with _lock:
        _failures.pop(key, None)
    if row["blocked"]:
        raise HTTPException(403, "This account is blocked. Ask Scout's owner about it.")
    _start_session(conn, request, response, row["id"])
    user = _user(row)
    if user.needs_code:
        _try_sending(conn, user)
    return user


# ---------- confirming an email, and forgotten passwords ----------

def _session(request: Request, conn: sqlite3.Connection) -> UserOut:
    if not (user := session_user(conn, request.cookies.get(COOKIE))):
        raise HTTPException(401, "Sign in to Scout first.")
    return user


class Code(BaseModel):
    code: str = Field(max_length=20)


WRONG_CODE = "That code is wrong or too old. Check it, or ask for a new one."


@router.post("/verify", response_model=UserOut, summary="Confirm your email with the code Scout sent")
def verify(body: Code, request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> UserOut:
    user = _session(request, conn)
    if user.needs_code:
        if not use_code(conn, user.id, "verify", body.code):
            raise HTTPException(400, WRONG_CODE)
        _verified(conn, user.id)
    return _session(request, conn)


@router.post("/send-code", status_code=204, summary="Email the code to confirm your address again")
def resend(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    user = _session(request, conn)
    if user.needs_code:
        send_code(conn, user.id, user.email, "verify")


class Forgot(BaseModel):
    email: str = Field(max_length=254)


@router.post("/forgot", status_code=204, summary="Email a code to choose a new password")
def forgot(body: Forgot, request: Request, later: BackgroundTasks, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    if not mail.on():
        raise HTTPException(409, "Scout can't send email yet. Ask its owner to reset your password.")
    row = by_email(conn, body.email)
    if row and not row["blocked"]:
        # Sent afterwards, and never reported, so the answer is the same whether or not there's an account.
        later.add_task(_send_reset, request.app.state.db_path, row["id"], row["email"])


def _send_reset(db_path, user_id: str, email: str) -> None:
    conn = open_connection(db_path)
    try:
        send_code(conn, user_id, email, "reset")
    except HTTPException as exc:
        log.warning("A password code wasn't sent: %s", exc.detail)
    finally:
        conn.close()


class Reset(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=20)
    new: str = Field(min_length=8, max_length=200)


@router.post("/reset", response_model=UserOut, summary="Choose a new password with the code; signs you out everywhere else")
def reset(body: Reset, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_conn)) -> UserOut:
    row = by_email(conn, body.email)
    if not row or row["blocked"] or not use_code(conn, row["id"], "reset", body.code):
        raise HTTPException(400, WRONG_CODE)
    set_password(conn, row["id"], body.new)
    _verified(conn, row["id"])  # they read the email, so it's theirs
    _start_session(conn, request, response, row["id"])
    return _user(by_email(conn, row["email"]))


@router.post("/sign-out", status_code=204, summary="Sign out of this browser")
def sign_out(request: Request, response: Response, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    with conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_digest(request.cookies.get(COOKIE, "")),))
    response.delete_cookie(COOKIE, path="/")


def _confirm_password(conn: sqlite3.Connection, request: Request, password: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (who.me(),)).fetchone()
    key = (row["email"], request.client.host if request.client else "")
    _check_attempts(key)
    if not password_matches(password, row["password_hash"]):
        _failed(key)
        raise HTTPException(403, "That isn't your current password.")
    return row


class NewPassword(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=8, max_length=200)


@router.put("/password", status_code=204, summary="Change your password; signs you out everywhere else")
def change_password(body: NewPassword, request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    row = _confirm_password(conn, request, body.current)
    set_password(conn, row["id"], body.new, request.cookies.get(COOKIE, ""))
    audit.record(conn, None, "Changed your password")


class DeleteAccount(BaseModel):
    password: str = Field(max_length=200)


@router.post("/delete-account", status_code=204, summary="Delete your account and everything in it")
async def delete_account(body: DeleteAccount, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_conn)) -> None:
    from fastapi.concurrency import run_in_threadpool

    from app.outreach import gmail
    from app.profile import data

    row = await run_in_threadpool(_confirm_password, conn, request, body.password)
    ids = [r["id"] for r in conn.execute("SELECT id FROM profiles WHERE user_id = ?", (row["id"],))]
    if any(data.busy(conn, i) for i in ids):
        raise HTTPException(409, "Scout is still working for you. Wait for it to finish, then delete your account.")
    for i in ids:
        data.delete(conn, i)
    with conn:
        conn.execute("DELETE FROM job_embeddings WHERE job_id IN (SELECT id FROM jobs WHERE added_by = ?)", (row["id"],))
        conn.execute("DELETE FROM jobs WHERE added_by = ?", (row["id"],))
        conn.execute("DELETE FROM app_settings WHERE key = ?", (f"settings:{row['id']}",))
        for table in ("sessions", "do_not_contact", "audit_log", "email_codes"):
            conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (row["id"],))
        # Only the token counts stay, with nobody's name on them, so the caps on everyone together still add up.
        conn.execute("UPDATE call_log SET user_id = 'deleted', detail = '' WHERE user_id = ?", (row["id"],))
        conn.execute("DELETE FROM users WHERE id = ?", (row["id"],))
    gmail.forget_token()
    response.delete_cookie(COOKIE, path="/")
