"""Company lists, unsolicited job/internship/SIWES emails, auto-send, cover letters, the tracker and dashboard."""
import asyncio
import io
import json
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import docx
import pymupdf
import pytest

from app import db as db_mod, llm
from app.companies import parse
from app.cover_letters import writer as letter_writer
from app.cover_letters.models import CoverLetterDraft
from app.jobs import repository as jobs_repo
from app.jobs.models import Job
from app.outreach import gmail, queue, repository, research, writer
from app.outreach.models import CompanyResearch, EmailDraft, EmailParagraphDraft, ResearchDraft
from app.outreach.target import Target
from app.profile.models import CVProfile, Education, Experience, SiwesDetails
from app.tailoring.models import ClaimVerdict, VerificationResult
from app.tracker import router as tracker_router

PROFILE = CVProfile(
    full_name="Ada Obi", email="ada@example.com", phone="+234 800 000 0000",
    skills=["Python"], education=[Education(institution="Covenant University", qualification="Computer Science")],
    experience=[Experience(title="Intern", company="Andela", highlights=["Wrote REST APIs in Django"])],
)
SIWES = SiwesDetails(level="300 level", duration="six months", start_date="June 2027", end_date="November 2027")


def fake_llm(rejected=(), email=None, letter=None, calls=None):
    email = email or EmailDraft(opening=["I am a Computer Science student who builds web services."],
                                connection=["Your payments work is close to what I built."],
                                proof=[EmailParagraphDraft(sentences=["At Paystack I built a payment service in Python."])],
                                ask="Would you consider me?")
    letter = letter or CoverLetterDraft(
        opening=["Acme's payments work is why I am applying."],
        body=[EmailParagraphDraft(sentences=["At Paystack I built a payment service in Python.", "I am a hard-working team player."])],
        interest="I would bring the same care to Acme.")

    async def extract(*, system, user_content, schema, quick=False):
        if calls is not None:
            calls.append(schema.__name__)
        if schema is EmailDraft:
            return email
        if schema is CoverLetterDraft:
            return letter
        if schema is ResearchDraft:
            return ResearchDraft()
        claims = json.loads(re.search(r"<claims>\n(.*)\n</claims>", user_content, re.S).group(1))
        return VerificationResult(verdicts=[
            ClaimVerdict(claim_id=c["claim_id"], supported=not any(r in c["claim"] for r in rejected),
                         problem="generic" if any(r in c["claim"] for r in rejected) else None) for c in claims])
    return extract


# ---------- database migration ----------

def test_old_outreach_table_is_migrated(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE outreach (id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, job_id INTEGER NOT NULL,
          tailored_cv_id TEXT, to_email TEXT, to_source TEXT, subject TEXT NOT NULL, body TEXT NOT NULL,
          research TEXT NOT NULL, report TEXT NOT NULL, status TEXT NOT NULL, gmail_draft_id TEXT,
          gmail_message_id TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          approved_at TEXT, sent_at TEXT);
        INSERT INTO outreach VALUES ('o1', 'p1', 7, NULL, 'hr@x.com', 'job posting', 'S', 'B', '{}', '{}',
          'sent', NULL, 'm1', NULL, 't', 't', 't', 't');
    """)
    old.commit()
    old.close()
    conn = db_mod.connect(path)
    row = conn.execute("SELECT * FROM outreach").fetchone()
    assert row["id"] == "o1" and row["job_id"] == 7 and row["purpose"] == "job" and row["company_id"] is None
    assert row["auto_retry"] == 0
    conn.execute("INSERT INTO outreach (id, profile_id, company_id, subject, body, research, report, status,"
                 " created_at, updated_at) VALUES ('o2', 'p1', 1, 's', 'b', '{}', '{}', 'draft', 't', 't')")  # job optional now


# ---------- parsing uploads ----------

def test_parse_csv_with_loose_headers():
    data = ("Company Name;E-mail Address;Web;Contact Person;Purpose\n"
            "Acme Ltd;HR@Acme.com ;acme.com;Ms Okafor;SIWES\n"
            "Beta;;https://beta.io/;;internship\n"
            ";nobody@x.com;;;\n").encode("cp1252")
    rows = parse.parse(data, "job", "Software engineering")
    assert rows == [
        {"name": "Acme Ltd", "email": "hr@acme.com", "website": "https://acme.com/", "contact_name": "Ms Okafor",
         "role": "Software engineering", "purpose": "siwes"},
        {"name": "Beta", "email": None, "website": "https://beta.io/", "contact_name": None,
         "role": "Software engineering", "purpose": "internship"},
    ]


def test_parse_xlsx_and_errors():
    import openpyxl
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["Organisation", "Email", "Role"])
    sheet.append(["Gamma", "jobs@gamma.ng", "Data"])
    buf = io.BytesIO()
    book.save(buf)
    assert parse.parse(buf.getvalue(), "internship", None) == [
        {"name": "Gamma", "email": "jobs@gamma.ng", "website": None, "contact_name": None, "role": "Data",
         "purpose": "internship"}]
    with pytest.raises(parse.UploadError, match="empty"):
        parse.parse(b"\n\n", "job", None)
    with pytest.raises(parse.UploadError, match="at most"):
        parse.parse(("Company\n" + "\n".join(f"C{i}" for i in range(101))).encode(), "job", None)
    with pytest.raises(parse.UploadError, match=".xls"):
        parse.parse(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "job", None)


# ---------- unsolicited emails ----------

def company(purpose, role=None):
    return Target(kind="company", purpose=purpose, company="Acme", role=role, company_id=1)


def write(monkeypatch, target, siwes=None, **kw):
    monkeypatch.setattr(llm, "extract", fake_llm(**kw))
    return asyncio.run(writer.write_email(profile=PROFILE, raw_text="raw", portfolio=[], target=target,
                                          research=CompanyResearch(), site_text="", cv=None, match_reasons=[],
                                          siwes=siwes))


def test_siwes_email_states_exactly_what_is_asked(monkeypatch):
    subject, body, report = write(monkeypatch, company("siwes", "software engineering"), SIWES)
    assert subject == "SIWES Internship Inquiry - Ada Obi, Computer Science, Covenant University"
    assert "I'm a 300 level Computer Science student at Covenant University." in body
    assert "My SIWES placement runs for six months from June 2027 to November 2027." in body
    assert "My school provides a letter of introduction, a log book and ITF forms, which I can supply on request." in body
    # Scout's own ask, as a question (no vacancy assumed); the model's ask is ignored.
    assert "Would Acme be open to hosting me for my SIWES placement?" in body and "Would you consider me?" not in body
    assert "I'd like to do my SIWES placement in software engineering at Acme." in body
    assert report.hold_reasons == []


def test_missing_siwes_details_hold_the_email(monkeypatch):
    _, _, report = write(monkeypatch, company("siwes"), SiwesDetails(level="300 level"))
    assert "duration, start date" in report.hold_reasons[0]


def test_internship_and_job_inquiries(monkeypatch):
    subject, body, _ = write(monkeypatch, company("internship", "data analysis"))
    assert subject == "Internship Inquiry: data analysis - Ada Obi"
    assert "Would Acme be open to taking me on as an intern in data analysis?" in body
    subject, body, _ = write(monkeypatch, company("job", "Backend Engineer"))
    assert subject == "Job Inquiry: Backend Engineer - Ada Obi"
    assert "Does Acme have any openings for a Backend Engineer or a similar role?" in body


def test_company_search_keeps_grounded_statements(monkeypatch):
    async def grounded(prompt):
        assert '"Acme"' in prompt and "SIWES placement" in prompt
        return [("Acme builds payroll software for SMEs.", "https://x/1", "acme.com"),
                ("I could not find more about this company.", "https://x/2", "y")]
    monkeypatch.setattr(llm, "search_grounded", grounded)
    found, text = asyncio.run(research.research(company("siwes"), None, []))
    assert [f.text for f in found.facts] == ["Acme builds payroll software for SMEs."]
    assert found.searched and found.pages_read == ["acme.com"] and "payroll" in text


# ---------- API: uploads, auto-send, cover letters, tracker ----------

@pytest.fixture
def app_client(client, pdf_bytes, monkeypatch):
    pid = client.post("/profiles", content=pdf_bytes, headers={"Content-Type": "application/pdf"}).json()["id"]
    client.post(f"/profiles/{pid}/confirm")
    monkeypatch.setattr(queue, "auto_hold", lambda conn: None)
    # These tests are about companies you've written to before; tests/test_requirements.py covers first contact.
    monkeypatch.setattr(repository, "first_to_company", lambda conn, o: False)
    async def no_site(url):
        return [], "skipped in tests"
    async def no_search(prompt):
        return []
    monkeypatch.setattr(research, "read_site", no_site)
    monkeypatch.setattr(llm, "search_grounded", no_search)
    monkeypatch.setattr(llm, "extract", fake_llm(rejected=["hard-working"]))
    log = {"drafts": [], "sent": []}

    def create_draft(*, to, subject, body, attachments=None):
        log["drafts"].append({"to": to, "subject": subject, "attachments": attachments or []})
        return f"d{len(log['drafts'])}"
    monkeypatch.setattr(gmail, "create_draft", create_draft)
    monkeypatch.setattr(gmail, "send_draft_checked", lambda d: log["sent"].append(d) or f"m-{d}")
    monkeypatch.setattr(gmail, "delete_draft", lambda d: True)
    monkeypatch.setattr(gmail, "status", lambda: {"connected": True, "email": "ada@gmail.com"})
    return client, pid, log


def wait_for_list(client, list_id, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        found = client.get(f"/company-lists/{list_id}").json()
        if not {"pending", "working"} & set(found["counts"]):
            return found
        time.sleep(0.05)
    raise AssertionError(f"list still running: {found['counts']}")


CSV = b"Company,Email,Contact name\nAcme,hr@acme.com,Ms Okafor\nBeta,careers@beta.com,\nGone,x@blocked.com,\nNoMail,,\n"


def test_upload_researches_and_drafts_each_company(app_client):
    client, pid, log = app_client
    client.post("/do-not-contact", json={"address": "@blocked.com"})
    res = client.post(f"/profiles/{pid}/company-lists?purpose=internship&role=Backend&filename=c.csv", content=CSV,
                      headers={"Content-Type": "text/csv"})
    assert res.status_code == 202, res.text
    done = wait_for_list(client, res.json()["id"])
    status = {r["name"]: r["status"] for r in done["rows"]}
    assert status == {"Acme": "drafted", "Beta": "drafted", "Gone": "skipped", "NoMail": "drafted"}

    emails = {o["company"]: o for o in client.get(f"/profiles/{pid}/outreach").json()}
    acme = emails["Acme"]
    assert acme["status"] == "draft" and acme["to"] == "hr@acme.com" and acme["to_source"] == "your list"
    assert acme["body"].startswith("Hello Ms Okafor,") and acme["purpose"] == "internship"
    assert acme["subject"] == "Internship Inquiry: Backend - Ada Obi" and acme["target"].startswith("company-")
    assert emails["NoMail"]["report"]["hold_reasons"] and log["sent"] == []  # approval needed: nothing sent

    tracker = client.get(f"/profiles/{pid}/tracker").json()
    stages = {r["company"]: r["stage"] for r in tracker["rows"]}
    assert stages == {"Acme": "email_drafted", "Beta": "email_drafted", "Gone": "skipped", "NoMail": "email_drafted"}
    assert client.get(f"/profiles/{pid}/company-lists").json()[0]["counts"]["drafted"] == 3
    bad = client.post(f"/profiles/{pid}/company-lists", content=b"Name\n", headers={"Content-Type": "text/csv"})
    assert bad.status_code == 400


def test_auto_send_sends_only_emails_that_pass(app_client, monkeypatch):
    client, pid, log = app_client
    assert client.get("/settings").json()["auto_send"] is False
    client.put("/settings", json={"auto_send": True})
    res = client.post(f"/profiles/{pid}/company-lists?purpose=job", content=CSV, headers={"Content-Type": "text/csv"})
    wait_for_list(client, res.json()["id"])
    emails = {o["company"]: o for o in client.get(f"/profiles/{pid}/outreach").json()}
    assert emails["Acme"]["status"] == "sent" and emails["Acme"]["approved_by"] == "auto-send"
    assert emails["Beta"]["status"] == "sent"
    assert emails["NoMail"]["status"] == "draft"  # no recipient: waits for you
    assert len(log["sent"]) == 3  # Acme, Beta, Gone (not blocked in this test)

    # The daily cap still applies: the email is approved but waits, with the reason recorded.
    monkeypatch.setenv("SCOUT_MAX_SENDS_PER_DAY", "3")
    row = client.app.state.db.execute("SELECT id FROM companies WHERE name = 'NoMail'").fetchone()
    o = client.post(f"/profiles/{pid}/outreach", json={"company_id": row["id"], "to": "hr@nomail.com"}).json()
    assert o["status"] == "approved" and "at most 3" in o["error"]
    tracker = {r["company"]: r for r in client.get(f"/profiles/{pid}/tracker").json()["rows"]}
    assert tracker["Acme"]["stage"] == "email_sent" and tracker["NoMail"]["stage"] == "email_approved"
    assert client.get("/status").json()["auto_send"] is True


def waiting_email(client, pid, monkeypatch, to="hr@acme.com"):
    """An auto-approved email held back by the daily cap."""
    client.put("/settings", json={"auto_send": True})
    conn = client.app.state.db
    jobs_repo.upsert_many(conn, [Job(source="myjobmag", external_id=to, title="Python Developer", url="https://x/1",
                                     company=to.split("@")[1], description="Python.")])
    job_id = conn.execute("SELECT id FROM jobs WHERE external_id = ?", (to,)).fetchone()["id"]
    monkeypatch.setenv("SCOUT_MAX_SENDS_PER_DAY", "0")
    o = client.post(f"/profiles/{pid}/outreach", json={"job_id": job_id, "to": to}).json()
    assert o["status"] == "approved" and "try again automatically" in o["error"]
    return o["id"]


def retry(client):
    return client.portal.call(queue.retry_waiting, client.app.state.db)


def test_auto_send_retries_after_cap_and_gmail_sign_in(app_client, monkeypatch):
    client, pid, log = app_client
    first, second = (waiting_email(client, pid, monkeypatch, to) for to in ("hr@acme.com", "hr@beta.com"))
    assert retry(client) == 0 and log["sent"] == []  # cap still reached

    monkeypatch.setenv("SCOUT_MAX_SENDS_PER_DAY", "1")
    create_draft = gmail.create_draft

    def not_connected(**kwargs):
        raise gmail.GmailNotConnected("Gmail isn't connected yet.")
    monkeypatch.setattr(gmail, "create_draft", not_connected)
    assert retry(client) == 0
    assert "connected" in client.get(f"/outreach/{first}").json()["error"]

    monkeypatch.setattr(gmail, "create_draft", create_draft)
    client.put("/settings", json={"auto_send": False})
    assert retry(client) == 0  # off: nothing goes out
    client.put("/settings", json={"auto_send": True})
    assert retry(client) == 1  # oldest first, up to the cap
    assert client.get(f"/outreach/{first}").json()["status"] == "sent"
    assert client.get(f"/outreach/{second}").json()["status"] == "approved"
    monkeypatch.setenv("SCOUT_MAX_SENDS_PER_DAY", "15")
    assert retry(client) == 1 and retry(client) == 0
    assert len(log["sent"]) == 2


def test_auto_send_never_retries_uncertain_blocked_or_edited_emails(app_client, monkeypatch):
    client, pid, log = app_client
    uncertain, blocked, edited = (waiting_email(client, pid, monkeypatch, to)
                                  for to in ("hr@acme.com", "hr@beta.com", "hr@gamma.com"))
    monkeypatch.setenv("SCOUT_MAX_SENDS_PER_DAY", "15")
    client.post("/do-not-contact", json={"address": "hr@beta.com"})
    client.put(f"/outreach/{edited}", json={"subject": "Mine"})
    client.post(f"/outreach/{edited}/approve")  # your approval now, so sending is up to you

    attempts = []

    def timeout(draft_id):  # Gmail may have sent it before the connection dropped
        attempts.append(draft_id)
        raise RuntimeError("timed out")
    monkeypatch.setattr(gmail, "send_draft_checked", timeout)
    assert retry(client) == 0 and retry(client) == 0
    assert len(attempts) == 1
    assert client.get(f"/outreach/{uncertain}").json()["error"] == "timed out"
    assert "do-not-contact" in client.get(f"/outreach/{blocked}").json()["error"]
    assert client.get(f"/outreach/{edited}").json()["approved_by"] == "you"


def test_interrupted_send_is_freed_on_restart_but_not_resent(app_client, monkeypatch):
    client, pid, log = app_client
    oid = waiting_email(client, pid, monkeypatch)
    monkeypatch.setenv("SCOUT_MAX_SENDS_PER_DAY", "15")
    conn = client.app.state.db
    with conn:
        conn.execute("UPDATE outreach SET status = 'sending', gmail_draft_id = 'd9'")
    assert client.post(f"/outreach/{oid}/discard").status_code == 409  # stuck

    from fastapi.testclient import TestClient
    with TestClient(client.app, cookies=client.cookies) as restarted:  # startup runs recovery, then the retry loop
        o = restarted.get(f"/outreach/{oid}").json()
        assert o["status"] == "approved" and "Sent folder" in o["error"]
        assert restarted.portal.call(queue.retry_waiting, restarted.app.state.db) == 0 and log["sent"] == []
        # It had in fact gone out: Gmail no longer has the draft, so a manual send is refused.
        monkeypatch.setattr(gmail, "delete_draft", lambda d: False)
        res = restarted.post(f"/outreach/{oid}/send", json={"confirm": True})
        assert res.status_code == 409 and log["sent"] == []
        assert restarted.post(f"/outreach/{oid}/discard").status_code == 200


def test_cover_letter_rules_and_downloads(app_client):
    client, pid, _ = app_client
    conn = client.app.state.db
    jobs_repo.upsert_many(conn, [Job(source="myjobmag", external_id="1", title="Python Developer", url="https://x/1",
                                     company="Acme", description="Python. Send CV and cover letter to hr@acme.com.")])
    job_id = conn.execute("SELECT id FROM jobs").fetchone()["id"]
    res = client.post(f"/profiles/{pid}/cover-letters", json={"job_id": job_id, "to_name": "Ms Okafor"})
    assert res.status_code == 201, res.text
    letter, report = res.json()["letter"], res.json()["report"]
    assert letter["greeting"] == "Dear Ms Okafor:" and letter["recipient"] == ["Ms Okafor", "Acme"]
    text = " ".join(letter["paragraphs"])
    assert "I found the Python Developer posting on MyJobMag." in text
    assert "hard-working" not in text and any(r["reason"] == "generic" for r in report["removed"])
    assert letter["paragraphs"][-1].endswith("I can be reached at +234 800 000 0000 or ada@example.com. "
                                             "Thank you for your time and consideration.") or "reached at" in text
    lid = res.json()["id"]
    pdf = client.get(f"/cover-letters/{lid}/pdf")
    assert pdf.headers["content-type"] == "application/pdf"
    assert "Dear Ms Okafor:" in pymupdf.open("pdf", pdf.content)[0].get_text()
    assert r"\end{document}" in client.get(f"/cover-letters/{lid}/tex").text
    assert "Dear Ms Okafor:" in [p.text for p in docx.Document(io.BytesIO(client.get(f"/cover-letters/{lid}/docx").content)).paragraphs]
    assert client.put(f"/cover-letters/{lid}", json={"greeting": "To whom it may concern:"}).status_code == 400

    # The posting asks for a CV and cover letter by email: both are attached, as PDF.
    from app.tailoring import repository as tailored
    from app.tailoring.models import FactCheckReport, TailoredCV
    tailored.create(conn, pid, job_id, TailoredCV(full_name="Ada Obi"), FactCheckReport())
    o = client.post(f"/profiles/{pid}/outreach", json={"job_id": job_id}).json()
    assert o["cover_letter_id"] == lid and "I have attached my CV and cover letter." in o["body"]
    tracker = client.get(f"/profiles/{pid}/tracker").json()["rows"][0]
    assert tracker["stage"] == "email_drafted" and tracker["cover_letter_id"] == lid


def test_letter_writer_names_role_and_company(monkeypatch):
    monkeypatch.setattr(llm, "extract", fake_llm(letter=CoverLetterDraft(
        opening=["To whom it may concern, I like software."],
        body=[EmailParagraphDraft(sentences=["I wrote REST APIs in Django."])], interest="")))
    target = Target(kind="job", purpose="job", company="Acme", role="Python Developer", source="greenhouse:acme", job_id=1)
    letter, report = asyncio.run(letter_writer.write_letter(
        profile=PROFILE, raw_text="raw", portfolio=[], target=target, research=CompanyResearch(), site_text="",
        cv=None, match_reasons=[]))
    assert letter.greeting == "Dear Hiring Team:"
    assert letter.paragraphs[0] == ("I am writing to apply for the Python Developer role at Acme. "
                                    "I found the Python Developer posting on Acme's careers page.")
    assert any("stock phrase" in r.reason for r in report.removed)
    assert letter.paragraphs[-1].startswith("I would welcome the chance to bring this experience to the "
                                            "Python Developer role at Acme.")


def test_tracker_outcomes_status_and_dashboard(app_client, monkeypatch, tmp_path):
    client, pid, _ = app_client
    monkeypatch.setattr(tracker_router, "FRONTEND", tmp_path / "dist")
    conn = client.app.state.db
    jobs_repo.upsert_many(conn, [Job(source="myjobmag", external_id="9", title="Analyst", url="https://x/9",
                                     company="Zeta", description="Excel")])
    job_id = conn.execute("SELECT id FROM jobs").fetchone()["id"]
    from app.matching import repository as matches
    from app.matching.models import Assessment
    matches.save(conn, pid, [Assessment(job_id=job_id, score=70, verdict="possible", reasons=["x"], gaps=[])])
    row = client.get(f"/profiles/{pid}/tracker").json()["rows"][0]
    assert (row["stage"], row["match_score"], row["finished"]) == ("matched", 70, False)
    assert client.put(f"/profiles/{pid}/tracker/job-{job_id}", json={"outcome": "offer", "notes": "Yay"}).status_code == 204
    t = client.get(f"/profiles/{pid}/tracker").json()
    assert t["rows"][0]["stage_label"] == "Offer" and t["finished"] == 1 and t["rows"][0]["notes"] == "Yay"
    assert client.put(f"/profiles/{pid}/tracker/nonsense", json={"outcome": "offer"}).status_code == 400

    status = client.get("/status").json()
    assert status["gmail"]["email"] == "ada@gmail.com" and status["max_sends_per_day"] == 15
    assert client.get("/profiles").json()[0]["id"] == pid
    page = client.get("/dashboard")
    assert page.status_code == 200 and "npm run build" in page.text
    assert client.get("/", follow_redirects=False).headers["location"] == "/dashboard"

    # Once the React app is built, it's served instead.
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "index.html").write_text("<div id=root></div>")
    (tmp_path / "dist" / "assets" / "app.js").write_text("1")
    (tmp_path / "secret.txt").write_text("no")
    assert client.get("/dashboard").text == "<div id=root></div>"
    assert client.get("/assets/app.js").headers["content-type"].startswith("text/javascript")
    for bad in ("missing.js", "..%5Cindex.html", "..%5C..%5Csecret.txt", "..%2Findex.html"):
        assert client.get(f"/assets/{bad}").status_code == 404, bad


def test_simultaneous_requests_dont_mix_up_results(app_client):
    client, pid, _ = app_client
    paths = [f"/profiles/{pid}", f"/profiles/{pid}/tracker", f"/profiles/{pid}/outreach", "/profiles"]
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda i: client.get(paths[i % 4]).status_code, range(300)))
    assert set(codes) == {200}


def test_failed_companies_can_be_retried(app_client):
    client, pid, _ = app_client
    lid = client.post(f"/profiles/{pid}/company-lists?purpose=job", content=CSV, headers={"Content-Type": "text/csv"}).json()["id"]
    wait_for_list(client, lid)
    conn = client.app.state.db
    with conn:
        conn.execute("UPDATE companies SET status = 'failed' WHERE name = 'Acme'")
    assert client.post(f"/company-lists/{lid}/retry").status_code == 200
    wait_for_list(client, lid)
    assert "failed" not in client.get(f"/company-lists/{lid}").json()["counts"]
