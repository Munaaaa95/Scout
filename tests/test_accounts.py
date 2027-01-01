"""Signing up and in, and keeping each person's things to themselves."""
import re
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import accounts, cli, db, settings_store, who
from app.companies import service as lists
from app.discovery import service as discovery
from app.cover_letters.models import CoverLetterDraft
from app.outreach.models import EmailParagraphDraft
from app.tailoring.models import TailoringDraft
from app.outreach import gmail, queue, repository
from tests.conftest import sign_up
from tests.test_discovery import scout  # noqa: F401  (the fixture)

LOGIN = {"email": "ada@example.com", "password": "correct horse"}


def browser(client, ip="127.0.0.1"):
    return TestClient(client.app, client=(ip, 50000))


@pytest.fixture
def bob(client):
    client.put("/owner/settings", json={"signups": "open"})
    c = browser(client)
    c.user_id = sign_up(c, "bob@example.com")
    return c


def routes(app):
    """(method, path) of every route, however FastAPI nests them."""
    return [(m.upper(), p) for p, ops in app.openapi()["paths"].items() for m in ops]


# ---------- signing in ----------

def test_sign_up_sign_out_and_sign_in(client):
    assert client.get("/auth/me").json()["user"]["name"] == "Ada Obi"
    assert client.post("/auth/sign-out").status_code == 204
    assert client.get("/auth/me").json() == {"user": None, "first": False, "signups": "invite", "mail_on": False} and client.get("/profiles").status_code == 401
    assert client.post("/auth/sign-in", json=LOGIN | {"password": "wrong"}).status_code == 401
    assert client.post("/auth/sign-in", json=LOGIN | {"email": "nobody@example.com"}).status_code == 401
    res = client.post("/auth/sign-in", json=LOGIN | {"email": " ADA@example.com "})
    assert res.status_code == 200 and client.get("/profiles").status_code == 200
    cookie = res.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_sign_up_rules(client):
    client.put("/owner/settings", json={"signups": "open"})
    new = browser(client)
    form = {"name": "Eve", "email": "eve@example.com", "password": "long enough"}
    for bad in ({"password": "short"}, {"email": "eve"}, {"name": "  "}):
        assert new.post("/auth/sign-up", json=form | bad).status_code == 422
    taken = new.post("/auth/sign-up", json=form | {"email": "ADA@example.com"})
    assert taken.status_code == 409 and new.get("/profiles").status_code == 401


def test_nothing_secret_is_stored_readably(client):
    conn = client.app.state.db
    row, session = conn.execute("SELECT * FROM users").fetchone(), conn.execute("SELECT * FROM sessions").fetchone()
    assert row["password_hash"].startswith("scrypt$") and "correct horse" not in row["password_hash"]
    assert session["token_hash"] != client.cookies[accounts.COOKIE]
    assert accounts.hash_password("a") != accounts.hash_password("a")


def test_guessing_is_slowed_down(client):
    accounts._failures.clear()
    guess, elsewhere = browser(client, "10.0.0.9"), browser(client, "10.0.0.10")
    for _ in range(accounts.MAX_FAILURES):
        assert guess.post("/auth/sign-in", json=LOGIN | {"password": "no"}).status_code == 401
    assert guess.post("/auth/sign-in", json=LOGIN).status_code == 429
    assert elsewhere.post("/auth/sign-in", json=LOGIN).status_code == 200  # a guesser can't lock the owner out
    accounts._failures.clear()


def test_sessions_expire(client):
    conn = client.app.state.db
    with conn:
        conn.execute("UPDATE sessions SET expires_at = ?", ((datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),))
    assert client.get("/profiles").status_code == 401


def test_changing_the_password_signs_out_other_browsers(client):
    phone = browser(client)
    phone.post("/auth/sign-in", json=LOGIN)
    assert client.put("/auth/password", json={"current": "nope", "new": "battery staple"}).status_code == 403
    assert client.put("/auth/password", json={"current": LOGIN["password"], "new": "battery staple"}).status_code == 204
    assert client.get("/profiles").status_code == 200 and phone.get("/profiles").status_code == 401
    assert phone.post("/auth/sign-in", json=LOGIN).status_code == 401
    assert phone.post("/auth/sign-in", json=LOGIN | {"password": "battery staple"}).status_code == 200


# ---------- everyone to their own ----------

def test_every_route_needs_signing_in_unless_listed(client):
    stranger, checked = browser(client), 0
    for method, path in routes(client.app):
        if path in accounts.PUBLIC:
            continue
        res = stranger.request(method, re.sub(r"\{\w+\}", "1", path), follow_redirects=False)
        assert res.status_code == 401, f"{method} {path} gave {res.status_code}"
        checked += 1
    assert checked > 50
    assert stranger.get("/gmail/oauth/callback?state=s&code=c").status_code == 401  # not in the public list of routes


def test_every_id_in_an_address_is_checked(client):
    # job_id is checked by the jobs repository, target against the profile, address is on your own list.
    # user_id is only used by the owner's routes, which nobody else may call.
    known = {*accounts.OWNERS, "user_id", "job_id", "target", "address", "fmt", "name"}
    assert {n for _, p in routes(client.app) for n in re.findall(r"\{(\w+)\}", p)} <= known


def test_another_account_cannot_reach_any_of_it(scout, bob):  # noqa: F811
    client, pid, answers = scout
    answers[TailoringDraft] = TailoringDraft(skills=["Python"], roles=[])
    answers[CoverLetterDraft] = CoverLetterDraft(opening=["Zeta needs Python."], interest="I would bring care to Zeta.",
                                                 body=[EmailParagraphDraft(sentences=["I build services in Python."])])
    conn = client.app.state.db
    email = client.post(f"/profiles/{pid}/direct-emails", json={"to": "hr@zeta.com", "company": "Zeta", "role": "Analyst", "hiring": True,
                                                                "asked_for_cv": True}).json()
    letter = client.post(f"/profiles/{pid}/cover-letters", json={"job_id": email["job_id"]}).json()
    client.post(f"/profiles/{pid}/direct-emails", json={"to": "hr@yam.com", "company": "Yam", "role": "Analyst"})
    ids = {"profile_id": pid, "outreach_id": email["id"], "tailored_id": email["tailored_cv_id"], "letter_id": letter.get("id"),
           "list_id": conn.execute("SELECT id FROM company_lists").fetchone()["id"], "job_id": email["job_id"], "target": "job-1", "fmt": "pdf"}
    assert ids["tailored_id"] and ids["letter_id"]
    before, checked = list(conn.iterdump()), 0
    for method, path in routes(client.app):
        names = re.findall(r"\{(\w+)\}", path)
        if not names or names in (["name"], ["address"]) or path.startswith("/owner"):
            continue
        res = bob.request(method, path.format(**ids))
        assert res.status_code == 404, f"{method} {path} gave {res.status_code}"
        checked += 1
    assert checked > 40 and list(conn.iterdump()) == before
    assert client.get(f"/jobs/{ids['job_id']}").status_code == 200  # the owner still can

    assert bob.get("/profiles").json() == [] and bob.get("/jobs").json() == []
    client.put("/settings", json={"tier": 3})
    bob.put("/settings", json={"tier": 3})
    batch = bob.post("/outreach/approve-batch", json={"ids": [email["id"]]}).json()
    assert batch["approved"] == 0 and client.get(f"/outreach/{email['id']}").json()["status"] == "draft"


def test_settings_lists_limits_and_history_are_separate(scout, bob):  # noqa: F811
    client, pid, _ = scout
    client.put("/settings", json={"tier": 4, "paused": True, "daily_token_limit": 5})
    client.post("/do-not-contact", json={"address": "hr@acme.com"})
    client.post(f"/profiles/{pid}/direct-emails", json={"to": "hr@zeta.com", "company": "Zeta", "role": "Analyst"})
    with who.acting_as(client.user_id):
        from app import trace
        trace.record("model", "m", tokens_in=9)
    mine, theirs = client.get("/status").json(), bob.get("/status").json()
    assert (mine["tier"], mine["paused"], mine["review_queue"], mine["do_not_contact"]) == (4, True, 1, 1)
    assert (theirs["tier"], theirs["paused"], theirs["review_queue"], theirs["do_not_contact"]) == (2, False, 0, 0)
    assert bob.get("/usage").json()["day"]["tokens"] == 0 and bob.get("/usage").json()["calls"] == []
    assert bob.get("/do-not-contact").json() == [] and bob.delete("/do-not-contact/hr@acme.com").status_code == 404
    assert bob.post("/do-not-contact", json={"address": "hr@acme.com"}).status_code == 201  # both can list one address


def test_background_work_runs_as_the_profiles_owner(scout, bob, monkeypatch):  # noqa: F811
    """Nobody is signed in when these run, so each must find the owner itself."""
    client, pid, _ = scout
    seen, conn = {}, client.app.state.db

    async def one(conn_, row):
        seen["list"] = who.me()

    async def run(*a):
        seen["search"] = who.me()

    monkeypatch.setattr(lists, "_running", {})  # not other tests' finished work
    monkeypatch.setattr(discovery, "_running", {})
    monkeypatch.setattr(lists, "_one", one)
    monkeypatch.setattr(discovery, "_run", run)
    monkeypatch.setattr(discovery.search, "plan", lambda p: [("q", "job")])
    with conn:
        conn.execute("INSERT INTO company_lists VALUES ('L', ?, 'f', 'job', NULL, 't')", (pid,))
        conn.execute("INSERT INTO companies (list_id, profile_id, name, purpose, status, created_at) VALUES ('L', ?, 'A', 'job', 'working', 't')", (pid,))

    async def work():
        import asyncio
        monkeypatch.setattr(lists.repository, "next_pending", lambda c, i, rows=[{"id": 1}]: rows.pop() if rows else None)
        lists.resume_all(conn)
        assert discovery.start_daily(conn) == 0  # Ada hasn't turned it on
        with who.acting_as(bob.user_id):
            settings_store.put(conn, settings_store.AppSettings(daily_search=True))
        assert discovery.start_daily(conn) == 0  # and Bob turning it on isn't Ada turning it on
        with who.acting_as(client.user_id):
            settings_store.put(conn, settings_store.AppSettings(daily_search=True))
        assert discovery.start_daily(conn) == 1
        await asyncio.gather(*lists._running.values(), *discovery._running.values())

    client.portal.call(work)
    assert seen == {"list": client.user_id, "search": client.user_id} and who.me() == ""


def test_waiting_emails_go_out_from_their_owners_gmail(scout, bob, monkeypatch):  # noqa: F811
    client, pid, _ = scout
    conn = client.app.state.db
    client.put("/settings", json={"tier": 3})
    monkeypatch.setattr(queue, "auto_hold", lambda c: None)
    sender = []
    monkeypatch.setattr(gmail, "create_draft", lambda **k: "d1")
    monkeypatch.setattr(gmail, "send_draft_checked", lambda d: sender.append(who.me()) or "m1")
    oid = client.post(f"/profiles/{pid}/direct-emails", json={"to": "hr@zeta.com", "company": "Zeta", "role": "Analyst"}).json()["id"]
    assert client.post("/outreach/approve-batch", json={"ids": [oid]}).json()["approved"] == 1
    assert client.portal.call(queue.retry_waiting, conn) == 1 and sender == [client.user_id]
    with who.acting_as(bob.user_id):
        assert repository.sent_in_last_day(conn) == 0  # Ada's sending doesn't use up Bob's day


def test_each_account_connects_its_own_gmail(client, bob, tmp_path, monkeypatch):
    monkeypatch.setenv("GMAIL_TOKEN_FILE", str(tmp_path / "token.json"))
    with who.acting_as(client.user_id):
        ada = gmail.token_path()
    with who.acting_as(bob.user_id):
        assert gmail.token_path() != ada
    # A Google sign-in one person started can't be finished in someone else's browser.
    monkeypatch.setitem(gmail._pending, "s1", ("v", __import__("time").time(), client.user_id))
    assert bob.get("/gmail/oauth/callback?state=s1&code=c").status_code == 400


def test_gmail_connect_points_to_the_address_google_returns_to(client, monkeypatch):
    c = TestClient(client.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 1))
    c.post("/auth/sign-in", json=LOGIN)
    res = c.get("/gmail/connect", follow_redirects=False)
    assert res.status_code == 400 and "http://localhost:8000/" in res.text
    monkeypatch.setenv("GMAIL_REDIRECT_URI", "https://scout.example.com/gmail/oauth/callback")  # hosted, opened locally
    assert "https://scout.example.com/" in c.get("/gmail/connect", follow_redirects=False).text


# ---------- what was here before accounts ----------

def before_accounts(client, tmp_path, monkeypatch):
    """Turn the database back into one from before accounts, with a CV, a job, settings and Gmail in it."""
    conn, uid = client.app.state.db, client.user_id
    monkeypatch.setenv("GMAIL_TOKEN_FILE", str(tmp_path / "token.json"))
    (tmp_path / "token.json").write_text("{}")
    client.put("/settings", json={"tier": 3})
    client.post("/do-not-contact", json={"address": "hr@acme.com"})
    with conn:
        conn.execute("INSERT INTO jobs (source, external_id, title, url, description, first_seen, last_seen) VALUES ('added by you', 'x', 'Mine', '', '', 't', 't')")
        for t in ("profiles", "do_not_contact", "call_log", "audit_log"):
            conn.execute(f"UPDATE {t} SET user_id = '' WHERE user_id = ?", (uid,))
        conn.execute("UPDATE app_settings SET key = 'settings'")
        conn.execute("DELETE FROM users")
        conn.execute("DELETE FROM sessions")


def test_first_account_on_this_computer_takes_over_what_was_there(scout, tmp_path, monkeypatch):  # noqa: F811
    client, pid, _ = scout
    before_accounts(client, tmp_path, monkeypatch)
    far = browser(client, "203.0.113.5")  # someone elsewhere who gets here first gets nothing
    assert far.get("/auth/me").json()["first"] is False
    assert far.post("/auth/sign-up", json=LOGIN | {"name": "Stranger", "email": "stranger@example.com"}).status_code == 403
    ada = browser(client)
    uid = sign_up(ada, "ada2@example.com")
    assert [p["id"] for p in ada.get("/profiles").json()] == [pid] and [j["title"] for j in ada.get("/jobs").json()] == ["Mine"]
    assert ada.get("/settings").json()["tier"] == 3 and len(ada.get("/do-not-contact").json()) == 1
    assert (tmp_path / "gmail_tokens" / f"{uid}.json").exists() and not (tmp_path / "token.json").exists()
    ada.put("/owner/settings", json={"signups": "open"})
    late = browser(client)
    sign_up(late, "late@example.com")
    assert late.get("/profiles").json() == [] and late.get("/jobs").json() == []


def test_old_databases_are_upgraded_without_losing_anything(tmp_path):
    path = tmp_path / "old.db"
    db.connect(path).close()
    old = sqlite3.connect(path)
    old.executescript("DROP INDEX profiles_user; ALTER TABLE profiles DROP COLUMN user_id; ALTER TABLE jobs DROP COLUMN added_by;"
                      "ALTER TABLE call_log DROP COLUMN user_id; ALTER TABLE audit_log DROP COLUMN user_id; DROP TABLE do_not_contact;"
                      "CREATE TABLE do_not_contact (address TEXT PRIMARY KEY, reason TEXT, created_at TEXT NOT NULL);"
                      "INSERT INTO do_not_contact VALUES ('a@b.com', 'bounced', 't');"
                      "INSERT INTO audit_log (at, action, detail) VALUES ('t', 'x', 'y');")
    old.close()
    for _ in range(2):
        conn = db.connect(path)
        assert conn.execute("SELECT user_id, address, reason FROM do_not_contact").fetchall()[0][:] == ("", "a@b.com", "bounced")
        assert conn.execute("SELECT user_id FROM audit_log").fetchone()[0] == ""
        conn.close()


# ---------- leaving, and the command line ----------

def test_deleting_an_account_removes_only_that_account(scout, bob, pdf_bytes, tmp_path, monkeypatch):  # noqa: F811
    client, pid, _ = scout
    monkeypatch.setenv("GMAIL_TOKEN_FILE", str(tmp_path / "token.json"))
    client.post(f"/profiles/{pid}/direct-emails", json={"to": "hr@zeta.com", "company": "Zeta", "role": "Analyst", "hiring": True})
    kept = bob.post("/profiles", content=pdf_bytes).json()["id"]
    assert client.post("/auth/delete-account", json={"password": "wrong"}).status_code == 403
    assert client.post("/auth/delete-account", json={"password": LOGIN["password"]}).status_code == 204
    assert client.get("/profiles").status_code == 401 and client.post("/auth/sign-in", json=LOGIN).status_code == 401
    dump = "\n".join(client.app.state.db.iterdump())
    assert pid not in dump and client.user_id not in dump and "Zeta" not in dump
    assert [p["id"] for p in bob.get("/profiles").json()] == [kept]


def test_reset_password_from_the_command_line(client, bob, monkeypatch, capsys):
    monkeypatch.setattr("getpass.getpass", lambda prompt: "brand new one")
    assert cli.main(["reset-password", "Ada@example.com"]) == 0 and "Password changed" in capsys.readouterr().out
    assert client.get("/profiles").status_code == 401 and bob.get("/profiles").status_code == 200
    assert client.post("/auth/sign-in", json=LOGIN | {"password": "brand new one"}).status_code == 200
    with pytest.raises(SystemExit, match="several accounts"):
        cli.main(["parse", "cv.pdf"])
