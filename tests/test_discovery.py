"""Searching the job market, adding jobs, confirming the profile, follow-ups, replies, pausing, and your data."""
import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone

import pytest

from app import who
from app import llm
from app.discovery import postings, search
from app.discovery import service as discovery
from app.discovery.models import JobPostingDraft, LeadBatch, LeadDraft
from app.jobs import repository as jobs_repo
from app.jobs.models import Job, RefreshResult, SourceResult
from app.jobs.sources import himalayas_jobs
from app.matching.models import Assessment, AssessmentBatch
from app.outreach import after_sending, gmail, queue, research
from app.outreach.after_sending import FollowUpDraft, ReplyDraft
from app.outreach.models import EmailDraft, EmailParagraphDraft, ResearchDraft
from app.portfolio.sources import SourceDoc
from app.profile.models import Preferences
from app.tailoring.models import ClaimVerdict, TailoredCV, VerificationResult
from app.tailoring.tailor import keyword_check

TXT = {"Content-Type": "text/plain"}
CV_TEXT = b"Ada Obi, Backend Engineer in Lagos. Built payment reconciliation service in Python at Paystack."
STATEMENTS = [("Acme is hiring a Data Analyst in Lagos.", "https://jobs.example.com/1", "example"),
              ("Zeta Ltd builds payroll software for schools.", "https://zeta.com/about", "zeta"),
              ("Gone Co is hiring a Python Developer in Abuja.", "https://jobs.example.com/gone", "example")]
LEADS = [LeadDraft(statement_id=0, kind="posting", title="Data Analyst", company="Acme", location="Lagos"),
         LeadDraft(statement_id=1, kind="company", company="Zeta Ltd"),
         LeadDraft(statement_id=2, kind="posting", title="Python Developer", company="Gone Co"),
         LeadDraft(statement_id=0, kind="posting", title="Chief Executive", company="Acme"),  # not in the statement
         LeadDraft(statement_id=1, kind="company", company="Invented Inc"),
         LeadDraft(statement_id=9, kind="company", company="Acme")]


@pytest.fixture
def scout(client, monkeypatch):
    """A confirmed profile, with Gemini, Google Search, web pages and Gmail faked."""
    answers = {LeadBatch: LeadBatch(leads=LEADS), ResearchDraft: ResearchDraft(),
               EmailDraft: EmailDraft(opening=["I am writing about the role."], connection=["Your work is close to mine."],
                                      proof=[EmailParagraphDraft(sentences=["I build services in Python."])], ask="May we talk?"),
               FollowUpDraft: FollowUpDraft(sentences=["I also know FastAPI."], ask="Is the role still open?")}

    async def extract(*, system, user_content, schema, quick=False):
        if schema is VerificationResult:
            claims = json.loads(re.search(r"<claims>\n(.*)\n</claims>", user_content, re.S).group(1))
            return VerificationResult(verdicts=[ClaimVerdict(claim_id=c["claim_id"], supported="untrue" not in c["claim"]) for c in claims])
        if schema is AssessmentBatch:
            ids = [int(i) for i in re.findall(r'"job_id": (\d+)', user_content)]
            return AssessmentBatch(assessments=[Assessment(job_id=i, score=75, verdict="possible", reasons=["Python"], gaps=[]) for i in ids])
        return answers[schema]

    async def grounded(prompt):
        return STATEMENTS if "one sentence per opening" in prompt.replace("\n", " ") else []

    async def page(url):
        if "gone" in url:
            raise postings.PostingGone("gone")
        return url, "Data Analyst at Acme. " + "We need Python and SQL. " * 10

    async def feeds(conn):
        return RefreshResult(sources=[SourceResult(source="myjobmag", error="HTTP 503")], new=0, updated=0)

    async def embed(texts, **k):
        return [[1.0, 0.0] for _ in texts]

    async def no_site(url):
        return [], "skipped in tests"
    monkeypatch.setattr(llm, "extract", extract)
    monkeypatch.setattr(llm, "search_grounded", grounded)
    monkeypatch.setattr(llm, "embed", embed)
    async def remote(roles):
        return [], None
    monkeypatch.setattr(search, "remote_jobs", remote)
    monkeypatch.setattr(search, "read_page", page)
    monkeypatch.setattr("app.discovery.router.read_page", page)
    monkeypatch.setattr("app.jobs.service.refresh_jobs", feeds)

    async def no_internships(conn, wait_for=None):
        return RefreshResult(sources=[], new=0, updated=0)
    monkeypatch.setattr("app.jobs.student.refresh", no_internships)
    monkeypatch.setattr(research, "read_site", no_site)
    monkeypatch.setattr(gmail, "create_draft", lambda **k: "d1")
    monkeypatch.setattr(gmail, "send_draft_checked", lambda d: "m1")
    monkeypatch.setattr(gmail, "delete_draft", lambda d: True)
    pid = client.post("/profiles", content=CV_TEXT, headers=TXT).json()["id"]
    client.post(f"/profiles/{pid}/confirm")
    client.put(f"/profiles/{pid}/preferences", json={"target_roles": ["Data Analyst"], "locations": ["Lagos"], "job_types": ["SIWES"]})
    return client, pid, answers


def finish(client, pid):
    for _ in range(200):
        run = client.get(f"/profiles/{pid}/discovery").json()
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError(run)


# ---------- your details ----------

def test_nothing_runs_until_details_are_confirmed(client):
    res = client.post("/profiles", content=CV_TEXT, headers=TXT)
    assert res.status_code == 201 and res.json()["source_type"] == "txt" and res.json()["confirmed_at"] is None
    pid, profile = res.json()["id"], res.json()["profile"]
    for path, body in (("matches", {}), ("discovery", {}), ("jobs", {"text": "x"}), ("tailored-cvs", {"job_id": 1}),
                       ("cover-letters", {"job_id": 1}), ("outreach", {"job_id": 1}), ("company-lists", {})):
        res = client.post(f"/profiles/{pid}/{path}", json=body)
        assert res.status_code == 409 and "confirm" in res.json()["detail"], path
    assert client.post(f"/profiles/{pid}/confirm").json()["confirmed_at"]
    client.put(f"/profiles/{pid}/preferences", json={"target_roles": ["X"]})
    assert client.get(f"/profiles/{pid}").json()["confirmed_at"]  # preferences aren't CV facts
    assert client.put(f"/profiles/{pid}/profile", json=profile).json()["confirmed_at"] is None


# ---------- the search ----------

def test_search_finds_scores_and_lists_only_sourced_leads(scout):
    client, pid, _ = scout
    res = client.post(f"/profiles/{pid}/discovery")
    assert res.status_code == 202 and res.json()["status"] == "running"
    run = finish(client, pid)
    assert run["status"] == "done", run
    r = run["result"]
    assert (r["web_jobs"], r["companies"], r["matches"]) == (1, 1, 1)  # invented, misquoted and expired ones are gone
    assert r["problems"] == ["myjobmag couldn't be read."] and r["queries"][:2] == ["SIWES and internships in Lagos", "Data Analyst in Lagos"]
    [match] = client.get(f"/profiles/{pid}/matches").json()
    assert match["job"]["source"] == "web search" and match["job"]["url"] == "https://jobs.example.com/1"
    assert "SQL" in match["job"]["description"]
    rows = {x["company"]: x for x in client.get(f"/profiles/{pid}/tracker").json()["rows"]}
    assert rows["Zeta Ltd"]["list_status"] == "suggested" and rows["Zeta Ltd"]["purpose"] == "siwes"
    assert rows["Zeta Ltd"]["url"] == "https://zeta.com/" and rows["Zeta Ltd"]["stage"] == "found"
    # Searching again doesn't repeat anything.
    client.post(f"/profiles/{pid}/discovery")
    again = finish(client, pid)["result"]
    assert (again["web_jobs"], again["companies"]) == (0, 0)
    # Hiding a job takes it off both lists.
    assert client.put(f"/profiles/{pid}/jobs/{match['job']['id']}/decision", json={"decision": "hidden"}).status_code == 204
    assert client.get(f"/profiles/{pid}/matches").json() == []
    assert "Acme" not in {x["company"] for x in client.get(f"/profiles/{pid}/tracker").json()["rows"]}


def test_search_reports_limits_and_needs_a_role(scout, monkeypatch):
    client, pid, _ = scout

    async def limited(prompt):
        raise llm.LLMRateLimited("slow down")
    monkeypatch.setattr(llm, "search_grounded", limited)
    client.post(f"/profiles/{pid}/discovery")
    run = finish(client, pid)
    assert run["status"] == "done" and any("refused Google Search" in p for p in run["result"]["problems"])


def test_interrupted_search_is_closed_on_restart(scout):
    client, pid, _ = scout
    conn = client.app.state.db
    with conn:
        conn.execute("INSERT INTO discovery_runs (profile_id, status, step, result, started_at) VALUES (?, 'running', 'x', '{}', 't')", (pid,))
    discovery.recover(conn)
    run = client.get(f"/profiles/{pid}/discovery").json()
    assert run["status"] == "failed" and "restarted" in run["step"]


def test_himalayas_jobs_are_open_to_nigeria_current_and_credited():
    now = datetime(2026, 12, 30, tzinfo=timezone.utc)
    job = {"title": "Engineer", "companyName": "Acme", "applicationLink": "https://himalayas.app/a?utm_source=api", "guid": "g",
           "locationRestrictions": ["Ghana", "Nigeria"], "pubDate": now.timestamp() - 9, "expiryDate": now.timestamp() + 9,
           "minSalary": 10, "maxSalary": 30, "currency": "USD", "salaryPeriod": "annual", "description": "<p>Hi</p>"}
    data = {"jobs": [job, job | {"locationRestrictions": ["Germany"]}, job | {"expiryDate": 5}, job | {"locationRestrictions": []}]}
    jobs = himalayas_jobs(data, "Nigeria", now)
    assert [j.location for j in jobs] == ["Nigeria", "Worldwide"]
    assert jobs[0].url == job["applicationLink"] and jobs[0].salary == "USD 10 - 30 annual" and jobs[0].source == "himalayas"


def test_timed_out_model_goes_last_for_a_while(monkeypatch):
    monkeypatch.setattr(llm, "get_gemini_models", lambda: ["a", "b"])
    monkeypatch.setattr(llm, "_timed_out", {"a": time.monotonic()})
    assert llm._models() == ["b", "a"]
    llm._timed_out["a"] -= llm.SKIP_AFTER_TIMEOUT + 1
    assert llm._models() == ["a", "b"]


def test_own_website():
    assert search.own_website("Zeta Ltd", "https://www.zeta.com/about") == "https://zeta.com/"
    assert search.own_website("Zeta Ltd", "https://jobs.example.com/zeta") is None


# ---------- adding a job ----------

def test_add_job_from_text_or_link(scout):
    client, pid, answers = scout
    answers[JobPostingDraft] = JobPostingDraft(is_job_posting=True, title="Data Analyst", company="Made Up Plc", location="Lagos")
    text = "Data Analyst wanted in Lagos. " + "You will use Python and SQL every day. " * 4
    res = client.post(f"/profiles/{pid}/jobs", json={"text": text})
    assert res.status_code == 201, res.text
    job = res.json()
    assert job["company"] is None and job["location"] == "Lagos" and job["source"] == "added by you"  # employer wasn't in the text
    [row] = client.get(f"/profiles/{pid}/tracker").json()["rows"]
    assert row["saved"] and row["match_score"] == 75
    assert client.post(f"/profiles/{pid}/jobs", json={"url": "https://jobs.example.com/1"}).json()["company"] is None
    assert client.post(f"/profiles/{pid}/jobs", json={"url": "https://jobs.example.com/gone"}).status_code == 400
    assert client.post(f"/profiles/{pid}/jobs", json={}).status_code == 422
    assert "too short" in client.post(f"/profiles/{pid}/jobs", json={"text": "Hi there"}).json()["detail"]
    answers[JobPostingDraft] = JobPostingDraft(is_job_posting=False)
    assert client.post(f"/profiles/{pid}/jobs", json={"text": text}).status_code == 400


def test_private_links_are_refused():
    with pytest.raises(postings.PostingError):
        asyncio.run(postings.read_page("http://127.0.0.1:8000/settings"))


# ---------- after sending ----------

def sent_email(client, pid, days_ago):
    conn = client.app.state.db
    jobs_repo.upsert_many(conn, [Job(source="myjobmag", external_id="1", title="Data Analyst", url="https://x/1", company="Acme", description="Python")])
    jid = conn.execute("SELECT id FROM jobs").fetchone()["id"]
    o = client.post(f"/profiles/{pid}/outreach", json={"job_id": jid, "to": "hr@acme.com"}).json()
    client.post(f"/outreach/{o['id']}/approve")
    assert client.post(f"/outreach/{o['id']}/send", json={"confirm": True}).status_code == 200
    age(client, o["id"], days_ago)
    return o["id"]


def age(client, oid, days):
    conn = client.app.state.db
    with conn:
        conn.execute("UPDATE outreach SET sent_at = ? WHERE id = ?", ((datetime.now(timezone.utc) - timedelta(days=days)).isoformat(), oid))


def due(client, pid):
    return client.get(f"/profiles/{pid}/tracker").json()["rows"][0]["follow_up_due"]


def test_follow_ups_wait_a_week_and_stop_at_two(scout):
    client, pid, _ = scout
    oid = sent_email(client, pid, days_ago=2)
    assert not due(client, pid) and client.post(f"/outreach/{oid}/follow-up").status_code == 409
    age(client, oid, 20)
    assert due(client, pid)
    for n in (1, 2):
        f = client.post(f"/outreach/{oid}/follow-up")
        assert f.status_code == 201, f.text
        f = f.json()
        assert f["status"] == "draft" and f["follow_up_of"] == oid and f["subject"].startswith("Following up: ")
        assert "I also know FastAPI." in f["body"] and f["body"].startswith("Hello ")
        assert client.post(f"/outreach/{oid}/follow-up").status_code == 409  # one at a time
        client.post(f"/outreach/{f['id']}/approve")
        assert client.post(f"/outreach/{f['id']}/send", json={"confirm": True}).status_code == 200
        age(client, f["id"], 20 - 8 * n + 4)
    assert not due(client, pid)
    assert "Two follow-ups" in client.post(f"/outreach/{oid}/follow-up").json()["detail"]


def test_replies_stop_follow_ups_and_optouts_are_permanent(scout):
    client, pid, answers = scout
    oid = sent_email(client, pid, days_ago=10)
    f = client.post(f"/outreach/{oid}/follow-up").json()
    client.post(f"/outreach/{f['id']}/approve")
    answers[ReplyDraft] = ReplyDraft(label="interested", summary="They want a call.", answer=["Thank you.", "This is untrue.", "Would Monday suit you?"])
    r = client.post(f"/outreach/{oid}/reply", json={"text": "Can we talk?"}).json()
    assert r["answer"] == "Thank you. Would Monday suit you?"  # unsupported sentence removed
    assert client.get(f"/profiles/{pid}/tracker").json()["rows"][0]["outcome"] == "replied"
    res = client.post(f"/outreach/{f['id']}/send", json={"confirm": True})
    assert res.status_code == 409 and "outcome" in res.json()["detail"]
    answers[ReplyDraft] = ReplyDraft(label="unsubscribe", summary="They asked you to stop.", answer=["Sorry."])
    assert client.post(f"/outreach/{oid}/reply", json={"text": "Stop"}).json()["answer"] is None
    assert client.get("/do-not-contact").json()[0]["address"] == "hr@acme.com"
    assert len(client.get(f"/outreach/{oid}/history").json()["replies"]) == 2


def test_bounce_pauses_all_sending(scout, monkeypatch):
    client, pid, _ = scout
    monkeypatch.setattr(queue, "auto_hold", lambda *a, **k: "Outside sending hours.")  # or auto-send beats the manual send on weekdays
    client.put("/settings", json={"auto_send": True})
    oid = sent_email(client, pid, days_ago=1)
    assert client.post(f"/outreach/{oid}/bounced").status_code == 204
    status = client.get("/status").json()
    assert status["paused"] and "hr@acme.com" in status["pause_reason"] and status["auto_send"]
    conn = client.app.state.db
    jobs_repo.upsert_many(conn, [Job(source="myjobmag", external_id="2", title="Engineer", url="https://x/2", company="Beta", description="Python")])
    client.put("/settings", json={"auto_send": False})
    assert client.get("/settings").json()["paused"]  # changing one setting leaves the other
    jid = conn.execute("SELECT id FROM jobs WHERE external_id = '2'").fetchone()["id"]
    o = client.post(f"/profiles/{pid}/outreach", json={"job_id": jid, "to": "hr@beta.com"}).json()
    client.post(f"/outreach/{o['id']}/approve")
    assert "paused" in client.post(f"/outreach/{o['id']}/send", json={"confirm": True}).json()["detail"]
    assert client.put("/settings", json={"paused": False}).json()["pause_reason"] is None
    assert client.post(f"/outreach/{o['id']}/send", json={"confirm": True}).status_code == 200


def test_auto_send_hours_and_gap(scout):
    client, pid, _ = scout
    conn, wednesday = client.app.state.db, datetime(2026, 12, 30, 10, 0).astimezone()

    def hold(*args):
        with who.acting_as(client.user_id):
            return queue.auto_hold(*args)

    assert hold(conn, wednesday) is None
    assert "weekdays" in hold(conn, wednesday.replace(hour=20))
    assert "weekdays" in hold(conn, wednesday + timedelta(days=3))
    oid = sent_email(client, pid, 0)
    with conn:
        conn.execute("UPDATE outreach SET sent_at = ? WHERE id = ?", (wednesday.astimezone(timezone.utc).isoformat(), oid))
    assert "between emails" in hold(conn, wednesday + timedelta(minutes=4))
    assert hold(conn, wednesday + timedelta(minutes=21)) is None


# ---------- contacts, subjects, versions, keywords ----------

def test_website_address_is_offered_but_never_auto_sent(scout, monkeypatch):
    client, pid, answers = scout
    docs = [SourceDoc(id="web:0", kind="website", url="https://www.acme.com/contact",
                      text="Write to jane.doe@acme.com, careers@acme.com or press@other.com")]
    assert [c.text for c in research.site_contacts(docs)] == ["careers@acme.com"]  # no named people, no other domains

    async def site(url):
        return docs, None
    monkeypatch.setattr(research, "read_site", site)
    client.put("/settings", json={"auto_send": True})
    monkeypatch.setattr(queue, "auto_hold", lambda conn: None)
    conn = client.app.state.db
    jobs_repo.upsert_many(conn, [Job(source="myjobmag", external_id="1", title="Data Analyst", url="https://x/1", company="Acme", description="Python")])
    jid = conn.execute("SELECT id FROM jobs").fetchone()["id"]
    o = client.post(f"/profiles/{pid}/outreach", json={"job_id": jid, "company_url": "https://acme.com"}).json()
    assert o["to"] == "careers@acme.com" and o["to_source"] == "company website" and o["status"] == "draft"
    assert any("acme.com/contact" in h for h in o["report"]["hold_reasons"])
    assert len(o["report"]["subject_options"]) == 3 and o["subject"] == o["report"]["subject_options"][0]
    client.put(f"/outreach/{o['id']}", json={"subject": "Mine"})
    assert client.get(f"/outreach/{o['id']}/history").json()["versions"][0]["subject"] == o["subject"]


def test_keyword_check_reports_but_never_adds():
    job = jobs_repo.JobOut(id=1, source="s", external_id="1", title="Engineer", url="", description="Needs Python, C++ and Go.", first_seen="", last_seen="")
    cv = TailoredCV(full_name="Ada", skills=["Python", "Google Ads"])
    assert keyword_check(["Python", "C++", "Go", "Rust", "python"], job, cv) == (["Python"], ["C++", "Go"])


def test_voice_and_journey_are_optional_and_bounded():
    assert Preferences.model_validate({"target_roles": ["X"]}).job_types == []
    with pytest.raises(ValueError):
        Preferences(journey="x" * 9000)


# ---------- your data ----------

def test_activity_export_and_delete(scout):
    client, pid, _ = scout
    sent_email(client, pid, 1)
    actions = [a["action"] for a in client.get(f"/profiles/{pid}/activity").json()]
    assert actions[:3] == ["Sent an email", "Approved an email", "Drafted an email"] and "Confirmed CV details" in actions
    data = client.get(f"/profiles/{pid}/export").json()
    assert data["outreach"][0]["to_email"] == "hr@acme.com" and data["profile"][0]["data"]["full_name"] == "Ada Obi"
    client.post("/do-not-contact", json={"address": "no@x.com"})
    assert client.delete(f"/profiles/{pid}").status_code == 204
    conn = client.app.state.db
    assert client.get(f"/profiles/{pid}").status_code == 404
    assert conn.execute("SELECT COUNT(*) FROM outreach").fetchone()[0] == 0
    assert len(client.get("/do-not-contact").json()) == 1  # opt-outs are kept
