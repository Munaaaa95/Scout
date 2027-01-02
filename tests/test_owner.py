"""Scout's own email and codes, who may join, blocking, and Gemini caps only the owner sets."""
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app import accounts, cli, db, mail, trace, who
from app.discovery import service as discovery
from app.outreach import queue
from tests.conftest import sign_up
from tests.test_accounts import bob, browser, routes  # noqa: F401
from tests.test_discovery import scout  # noqa: F401

EVE = {"name": "Eve", "email": "eve@example.com", "password": "long enough"}
FAR = "203.0.113.5"


@pytest.fixture
def inbox(monkeypatch):
    """Scout's email set up, with what it sends kept here."""
    sent = []
    monkeypatch.setenv("SCOUT_SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(mail, "send", lambda to, subject, body: sent.append((to, re.search(r"\d{6}", body)[0] if re.search(r"\d{6}", body) else body)))
    return sent


def age_codes(client):
    """As if the last code was sent a while ago."""
    conn = client.app.state.db
    with conn:
        conn.execute("UPDATE email_codes SET sent_at = ?", ((datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),))


def invited(client, email="eve@example.com"):
    assert client.post("/owner/invites", json={"email": email}).status_code == 204
    return browser(client, FAR)


# ---------- joining ----------

def test_joining_is_invite_only_until_the_owner_says_otherwise(client, inbox):
    eve = browser(client, FAR)
    assert "hasn't been invited" in eve.post("/auth/sign-up", json=EVE).json()["detail"]
    client.post("/owner/invites", json={"email": "EVE@example.com"})
    assert client.get("/owner").json()["invites"] == ["eve@example.com"]
    client.put("/owner/settings", json={"signups": "closed"})
    assert eve.post("/auth/sign-up", json=EVE).status_code == 403
    client.put("/owner/settings", json={"signups": "invite"})
    assert eve.post("/auth/sign-up", json=EVE).status_code == 201
    o = client.get("/owner").json()
    assert o["invites"] == [] and [(p["email"], p["owner"]) for p in o["people"]] == [("ada@example.com", True), ("eve@example.com", False)]
    client.put("/owner/settings", json={"signups": "open"})
    assert browser(client, FAR).post("/auth/sign-up", json=EVE | {"email": "new@example.com"}).status_code == 201


def test_without_email_nobody_elsewhere_can_join(client):
    client.put("/owner/settings", json={"signups": "open"})
    assert "set up email" in browser(client, FAR).post("/auth/sign-up", json=EVE).json()["detail"]
    assert browser(client).post("/auth/sign-up", json=EVE).json()["needs_code"] is False  # at this computer, fine


def test_nothing_works_until_the_email_is_confirmed(client, inbox):
    eve = invited(client)
    assert eve.post("/auth/sign-up", json=EVE).json()["needs_code"] is True
    for method, path in routes(client.app):
        if path not in accounts.PUBLIC:
            assert eve.request(method, re.sub(r"\{\w+\}", "1", path), follow_redirects=False).status_code == 403, path
    to, code = inbox[-1]
    wrong = f"{(int(code) + 1) % 10**6:06d}"
    assert to == "eve@example.com" and eve.post("/auth/verify", json={"code": wrong}).status_code == 400
    assert eve.post("/auth/verify", json={"code": f" {code} "}).json()["needs_code"] is False
    assert eve.get("/profiles").json() == [] and eve.get("/owner").status_code == 403
    assert browser(client).post("/auth/verify", json={"code": code}).status_code == 401  # needs their own session


def test_codes_cannot_be_guessed_reused_or_flooded(client, inbox):
    eve = invited(client)
    eve.post("/auth/sign-up", json=EVE)
    code = inbox[-1][1]
    for i in range(accounts.CODE_TRIES):
        eve.post("/auth/verify", json={"code": f"{(int(code) + 1 + i) % 10**6:06d}"})
    assert eve.post("/auth/verify", json={"code": code}).status_code == 400  # right, but too late
    assert eve.post("/auth/send-code").status_code == 429  # a minute apart
    for _ in range(accounts.CODES_A_DAY - 1):
        age_codes(client)
        assert eve.post("/auth/send-code").status_code == 204
    age_codes(client)
    assert "one day" in eve.post("/auth/send-code").json()["detail"]
    conn = client.app.state.db
    assert inbox[-1][1] not in str([tuple(r) for r in conn.execute("SELECT * FROM email_codes")])
    with conn:
        conn.execute("UPDATE email_codes SET expires_at = ?", ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),))
    assert eve.post("/auth/verify", json={"code": inbox[-1][1]}).status_code == 400  # too old


def test_the_owner_is_never_locked_out_by_mail_settings(client, inbox):
    assert client.get("/profiles").status_code == 200 and client.get("/auth/me").json()["user"]["needs_code"] is False


def test_forgotten_password(client, inbox):
    lost, other = browser(client, FAR), {"email": "nobody@example.com"}
    assert lost.post("/auth/forgot", json=other).status_code == lost.post("/auth/forgot", json={"email": "Ada@example.com"}).status_code == 204
    assert [to for to, _ in inbox] == ["ada@example.com"]
    form = {"email": "ada@example.com", "code": inbox[-1][1], "new": "a new password"}
    assert lost.post("/auth/reset", json=form | other).status_code == 400
    assert lost.post("/auth/reset", json=form).status_code == 200 and lost.get("/profiles").status_code == 200
    assert client.get("/profiles").status_code == 401  # signed out everywhere else
    assert browser(client).post("/auth/reset", json=form).status_code == 400  # a code works once
    assert browser(client).post("/auth/sign-in", json={"email": "ada@example.com", "password": "a new password"}).status_code == 200


def test_someone_who_signs_up_with_your_email_loses_it_when_you_reset(client, inbox):
    thief = invited(client)
    thief.post("/auth/sign-up", json=EVE)
    real = browser(client, "198.51.100.7")
    real.post("/auth/forgot", json={"email": EVE["email"]})
    assert real.post("/auth/reset", json={"email": EVE["email"], "code": inbox[-1][1], "new": "mine now ok"}).json()["needs_code"] is False
    assert thief.get("/auth/me").json()["user"] is None


def test_a_hosted_scout_knows_its_owner_by_email(client, inbox, monkeypatch):
    conn = client.app.state.db
    with conn:
        conn.execute("DELETE FROM users")
    monkeypatch.setenv("SCOUT_OWNER_EMAIL", "Boss@example.com")
    boss = browser(client, FAR)
    assert boss.post("/auth/sign-up", json=EVE | {"email": "boss@example.com"}).json()["owner"] is False  # not until it's proven
    assert boss.post("/auth/verify", json={"code": inbox[-1][1]}).json()["owner"] is True
    assert boss.get("/owner").status_code == 200


def test_cookie_is_secure_behind_https(client, monkeypatch):
    login = {"email": "ada@example.com", "password": "correct horse"}
    assert "secure" not in browser(client).post("/auth/sign-in", json=login).headers["set-cookie"].lower()
    monkeypatch.setenv("SCOUT_PUBLIC_URL", "https://scout.example.com")
    assert "secure" in browser(client).post("/auth/sign-in", json=login).headers["set-cookie"].lower()


# ---------- the owner's controls ----------

def test_only_the_owner_reaches_the_owners_routes(client, bob):  # noqa: F811
    mine = [(m, p) for m, p in routes(client.app) if p.startswith("/owner")]
    assert len(mine) >= 6
    for method, path in mine:
        assert bob.request(method, re.sub(r"\{\w+\}", "1", path), json={}).status_code == 403, path


def test_blocking_stops_everything_and_can_be_undone(scout, bob, pdf_bytes, monkeypatch):  # noqa: F811
    client, _, _ = scout
    conn = client.app.state.db
    pid = bob.post("/profiles", content=pdf_bytes).json()["id"]
    bob.post(f"/profiles/{pid}/confirm")
    bob.put("/settings", json={"daily_search": True, "tier": 3})
    oid = bob.post(f"/profiles/{pid}/direct-emails", json={"to": "hr@zeta.com", "company": "Zeta", "role": "Analyst"}).json()["id"]
    assert bob.post("/outreach/approve-batch", json={"ids": [oid]}).json()["approved"] == 1
    assert client.put(f"/owner/people/{bob.user_id}", json={"blocked": True}).status_code == 204
    assert client.put(f"/owner/people/{client.user_id}", json={"blocked": True}).status_code == 409
    login = {"email": "bob@example.com", "password": "correct horse"}
    assert bob.get("/profiles").status_code == 401 and "blocked" in bob.post("/auth/sign-in", json=login).json()["detail"]
    monkeypatch.setattr(queue, "auto_hold", lambda c: None)
    started = []
    monkeypatch.setattr(discovery, "start", lambda c, p: started.append(p.id))
    assert client.portal.call(queue.retry_waiting, conn) == 0 and discovery.start_daily(conn) == 0 and started == []
    with who.acting_as(bob.user_id):
        assert "blocked" in trace.limit_reached()
    client.put(f"/owner/people/{bob.user_id}", json={"blocked": False})
    assert bob.post("/auth/sign-in", json=login).status_code == 200


def used(user_id, tokens):
    with who.acting_as(user_id):
        trace.record("model", "m", "https://page", tokens_in=tokens)
        return trace.limit_reached()


def test_people_cannot_get_round_the_gemini_cap(client, bob, pdf_bytes):  # noqa: F811
    client.put("/owner/settings", json={"person_daily_tokens": 1000})
    assert bob.get("/usage").json()["owner_daily_cap"] == 1000 and client.get("/usage").json()["owner_daily_cap"] is None
    assert used(bob.user_id, 999) is None and "1,000" in used(bob.user_id, 1)
    assert used(client.user_id, 5000) is None  # the owner isn't held to it
    bob.put("/settings", json={"daily_token_limit": 10**9, "person_daily_tokens": None})
    pid = bob.post("/profiles", content=pdf_bytes).json()["id"]
    assert bob.delete(f"/profiles/{pid}").status_code == 204  # deleting your CV doesn't wipe the count
    assert "1,000" in used(bob.user_id, 0)
    assert "https" not in str(bob.get("/usage").json()["calls"][1:])


def test_caps_on_everyone_together_survive_deleted_accounts(client, bob):  # noqa: F811
    client.put("/owner/settings", json={"person_daily_tokens": None, "total_daily_tokens": 1000})
    assert used(bob.user_id, 900) is None
    bob.post("/auth/delete-account", json={"password": "correct horse"})
    assert "today" in used(client.user_id, 100)
    client.put("/owner/settings", json={"total_daily_tokens": None, "total_monthly_tokens": 500})
    assert "this month" in used(client.user_id, 0)


# ---------- upgrading, sending, command line ----------

def test_the_first_existing_account_becomes_the_owner(tmp_path):
    path = tmp_path / "old.db"
    db.connect(path).close()
    old = sqlite3.connect(path)
    old.executescript("DROP TABLE users; CREATE TABLE users (id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,"
                      " password_hash TEXT NOT NULL, created_at TEXT NOT NULL);"
                      "INSERT INTO users VALUES ('b', 'B', 'b@x.com', 'h', '2026-02'), ('a', 'A', 'a@x.com', 'h', '2026-01');")
    old.close()
    for _ in range(2):
        conn = db.connect(path)
        assert [r["id"] for r in conn.execute("SELECT id FROM users WHERE is_owner = 1")] == ["a"]
        conn.close()


def test_make_owner(client, bob):  # noqa: F811
    assert cli.main(["make-owner", "bob@example.com"]) == 0
    assert bob.get("/owner").status_code == 200 and client.get("/owner").status_code == 403


def test_mail_is_encrypted_and_errors_are_plain(monkeypatch):
    import smtplib
    log = []

    class Server:
        def __init__(self, host, port, **k): log.append(("open", host, port))
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, context): log.append(("tls", context.check_hostname))
        def login(self, user, password):
            log.append("login")
            if password == "bad":
                raise smtplib.SMTPAuthenticationError(535, b"no")
        def send_message(self, msg): log.append((msg["To"], msg["From"]))

    monkeypatch.setattr(smtplib, "SMTP", Server)
    for k, v in {"HOST": "smtp.x.com", "PORT": "", "USER": "me@x.com", "PASSWORD": "ok", "FROM": ""}.items():
        monkeypatch.setenv(f"SCOUT_SMTP_{k}", v)
    mail.send("a@b.com", "Hi", "Body")
    assert log == [("open", "smtp.x.com", 587), ("tls", True), "login", ("a@b.com", "Scout <me@x.com>")]
    monkeypatch.setenv("SCOUT_SMTP_PASSWORD", "bad")
    with pytest.raises(mail.MailError, match="SCOUT_SMTP_PASSWORD"):
        mail.send("a@b.com", "Hi", "Body")
