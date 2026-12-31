import asyncio
import json
import re

import httpx2
import pytest

from app import llm
from app.jobs import repository as jobs_repo
from app.jobs.models import Job, JobOut
from app.outreach import gmail, research, writer
from app.outreach.models import CompanyResearch, EmailDraft, EmailParagraphDraft, ResearchDraft
from app.outreach.target import Target, from_job
from app.portfolio import sources
from app.portfolio.sources import FetchError, SourceDoc
from app.profile.models import CVProfile, Experience
from app.tailoring.models import ClaimVerdict, TailoredCV, VerificationResult

PROFILE = CVProfile(
    full_name="Ada Obi", email="ada@example.com", phone="+234 800 000 0000", location="Lagos",
    links=["https://www.linkedin.com/in/adaobi", "github.com/adaobi"], skills=["Python", "FastAPI"],
    experience=[Experience(title="Backend Engineer", company="Paystack", start_date="Jan 2022", is_current=True,
                           highlights=["Built a payment reconciliation service in Python handling 2M transactions/day"])],
)
JOB = JobOut(id=3, source="myjobmag", external_id="3", title="Python Developer", url="https://myjobmag.com/job/3",
             company="Acme", description="We need Python and FastAPI. Send your CV to careers@acme.com.",
             first_seen="x", last_seen="x")


# ---------- recipients ----------

def test_find_recipients_prefers_hiring_addresses_and_skips_boards():
    text = ("Contact info@acme.com or careers@acme.com. Don't reply to noreply@acme.com. "
            "Posted via jobs@myjobmag.com. Careers@acme.com.")
    assert research.find_recipients(text) == ["careers@acme.com", "info@acme.com"]
    assert research.website_for("hr@acme.co") == "https://acme.co/"
    assert research.website_for("acme.hiring@gmail.com") is None
    assert research.website_for(None) is None


def test_posting_requests_cv():
    assert research.posting_requests_cv("Interested candidates should send their CV to hr@acme.com.")
    assert research.posting_requests_cv("Applications to careers@acme.com in PDF.")
    assert not research.posting_requests_cv("Apply on our careers page. Questions: info@acme.com")
    assert not research.posting_requests_cv("Send us your CV via the form.")  # no address to send it to


# ---------- robots.txt ----------

def test_robots_rules_limit_what_is_read(monkeypatch):
    monkeypatch.setattr(sources, "_check_public", lambda url: None)
    monkeypatch.setattr(research, "_check_public", lambda url: None)
    pages = {
        "https://acme.com/robots.txt": "User-agent: *\nDisallow: /work\n",
        "https://acme.com/": "<html><p>Acme builds payroll software.</p><a href='/about'>About</a>"
                             "<a href='/work'>Work</a></html>",
        "https://acme.com/about": "<html><p>Founded in Lagos.</p></html>",
        "https://acme.com/work": "<html><p>secret</p></html>",
    }

    def handler(request):
        url = str(request.url)
        if url not in pages:
            return httpx2.Response(404)
        kind = "text/plain" if url.endswith(".txt") else "text/html"
        return httpx2.Response(200, text=pages[url], headers={"content-type": kind})

    async def go(root):
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as c:
            robots = await research._robots(c, root)
            return await sources.fetch_site(c, root, 0, allowed=lambda u: robots.can_fetch("Scout", u))

    docs = asyncio.run(go("https://acme.com/"))
    assert [d.url for d in docs] == ["https://acme.com/", "https://acme.com/about"]

    pages["https://acme.com/robots.txt"] = "User-agent: *\nDisallow: /\n"
    with pytest.raises(FetchError, match="robots.txt"):
        asyncio.run(go("https://acme.com/"))


def test_research_keeps_only_cited_facts_without_new_numbers(monkeypatch):
    docs = [SourceDoc(id="web:0", kind="website", url="https://acme.com/", text="Acme runs payroll for 500 firms.")]

    async def fake_read_site(url):
        return docs, None

    async def fake_extract(*, system, user_content, schema):
        assert schema is ResearchDraft
        F = schema.model_fields["facts"].annotation.__args__[0]
        return ResearchDraft(about="Acme runs payroll.", facts=[
            F(text="Acme runs payroll for 500 firms.", source_ids=["web:0"]),
            F(text="Acme runs payroll for 900 firms.", source_ids=["web:0"]),   # number not in source
            F(text="Acme raised $10M.", source_ids=[]),                         # no source
        ])

    monkeypatch.setattr(research, "read_site", fake_read_site)
    monkeypatch.setattr(llm, "extract", fake_extract)
    found, site_text = asyncio.run(research.research(from_job(JOB), "https://acme.com/", ["careers@acme.com"]))
    assert [f.text for f in found.facts] == ["Acme runs payroll for 500 firms."]
    assert found.facts[0].source_url == "https://acme.com/" and found.about == "Acme runs payroll."
    assert "500 firms" in site_text and found.pages_read == ["https://acme.com/"]


# ---------- writer ----------

def fake_llm(draft: EmailDraft, rejected: dict[str, str], seen: dict | None = None, prompts: list | None = None):
    async def fake_extract(*, system, user_content, schema):
        if prompts is not None:
            prompts.append(system)
        if schema is EmailDraft:
            return draft
        if schema is ResearchDraft:
            return ResearchDraft()
        assert schema is VerificationResult
        claims = json.loads(re.search(r"<claims>\n(.*)\n</claims>", user_content, re.S).group(1))
        if seen is not None:
            seen.update({c["claim_id"]: c["claim"] for c in claims})
        return VerificationResult(verdicts=[
            ClaimVerdict(claim_id=c["claim_id"], supported=c["claim_id"] not in rejected,
                         problem=rejected.get(c["claim_id"])) for c in claims])
    return fake_extract


DRAFT = EmailDraft(
    opening=["I'm a backend engineer writing about the Python Developer role at Acme.",
             "Dear [Hiring Manager], hello."],
    proof=[EmailParagraphDraft(sentences=[
        "At Paystack I built a Python reconciliation service handling 2M transactions a day.",
        "I have 10 years of FastAPI experience.",          # number not in any source
        "I led a team of engineers.",                       # verifier rejects
        "My CV is attached.",                               # Scout writes the attachment line
        "Could we arrange a call next week?",               # a second ask
        "My BVN is on file.",                               # sensitive
        "I am VERY keen.",                                  # shouting
    ])],
    ask="I'd welcome a short call about the role.",
    notes=["Led with payments."],
)


def run_writer(monkeypatch, rejected, cv=None, draft=DRAFT, seen=None, prompts=None, **kwargs):
    monkeypatch.setattr(llm, "extract", fake_llm(draft, rejected, seen, prompts))
    return asyncio.run(writer.write_email(
        profile=PROFILE, raw_text="raw", portfolio=[], target=kwargs.pop("target", from_job(JOB)),
        research=CompanyResearch(), site_text="",
        cv=cv, match_reasons=["Python backend work"], **kwargs))


def test_writer_follows_email_rules(monkeypatch):
    seen, prompts = {}, []
    subject, body, report = run_writer(monkeypatch, {"proof0s2": "adds leadership"}, seen=seen, prompts=prompts)
    assert "<scout_email_rules>" in prompts[0] and "Voice" in prompts[0]
    assert subject == "Application: Python Developer - Ada Obi"
    assert body == (
        "Hello Acme team,\n\n"
        "I'm a backend engineer writing about the Python Developer role at Acme.\n\n"
        "At Paystack I built a Python reconciliation service handling 2M transactions a day.\n\n"
        "I would be glad to send my CV if that would be helpful.\n\n"
        "I'd welcome a short call about the role. Thank you for your time.\n\n"
        "Best regards,\nAda Obi\n+234 800 000 0000\nada@example.com\n"
        "https://www.linkedin.com/in/adaobi\ngithub.com/adaobi"
    )
    reasons = {r.text: r.reason for r in report.removed}
    assert reasons["I led a team of engineers."] == "adds leadership"
    assert "numbers not in" in reasons["I have 10 years of FastAPI experience."]
    assert "placeholder" in reasons["Dear [Hiring Manager], hello."]
    assert "attaching" in reasons["My CV is attached."]
    assert "second ask" in reasons["Could we arrange a call next week?"]
    assert "BVN" in reasons["My BVN is on file."] and "all-caps" in reasons["I am VERY keen."]
    assert "proof0s1" not in seen  # pre-filtered sentences never reach the verifier
    assert any("specific to Acme" in h for h in report.hold_reasons)


def test_writer_named_greeting_attachment_role_and_ask_fallback(monkeypatch):
    draft = EmailDraft(opening=["I build payment systems in Python."],
                       proof=[EmailParagraphDraft(sentences=[f"Point {n}." for n in "ABCDEF"])],
                       ask="Let me know if we can talk.")
    _, body, _ = run_writer(monkeypatch, {"asks0": "untrue"}, cv=TailoredCV(full_name="Ada Obi"), draft=draft,
                            attached=True, to_name="Ms Okafor")
    paragraphs = body.split("\n\n")
    assert paragraphs[0] == "Hello Ms Okafor,"
    assert paragraphs[1] == "I build payment systems in Python. I'd like to apply for the Python Developer role at Acme."
    assert paragraphs[2] == "Point A. Point B. Point C. Point D." and paragraphs[3] == "Point E. Point F."
    assert paragraphs[4] == "I have attached my CV."
    assert paragraphs[5] == "I'd welcome the chance to talk about the Python Developer role. Thank you for your time."


def test_writer_fails_when_no_proof_survives(monkeypatch):
    draft = EmailDraft(opening=["Hello."], proof=[EmailParagraphDraft(sentences=["I invented Python."])], ask="Call?")
    with pytest.raises(llm.LLMError):
        run_writer(monkeypatch, {"proof0s0": "untrue"}, draft=draft)


def test_sensitive_and_contractions():
    assert writer.sensitive_problem("Call me on 08012345678", phone="0801 234 5678") is None
    assert writer.sensitive_problem("My NIN is 12345678901", phone="0801 234 5678")
    assert writer.sensitive_problem("Account: 0123456789") is not None
    assert writer.expand_contractions("I’m sure it's fine; I can't wait.") == "I am sure it is fine; I cannot wait."


# ---------- review queue API ----------

@pytest.fixture
def setup(client, pdf_bytes, monkeypatch):
    """A profile, jobs, stubbed Gemini and Gmail. Returns (client, pid, job ids, gmail log)."""
    pid = client.post("/profiles", content=pdf_bytes, headers={"Content-Type": "application/pdf"}).json()["id"]
    client.post(f"/profiles/{pid}/confirm")
    conn = client.app.state.db
    jobs_repo.upsert_many(conn, [
        Job(source="myjobmag", external_id="a", title="Python Developer", url="https://myjobmag.com/a",
            company="Acme", description="Python and FastAPI. Send your CV to careers@acme.com."),
        Job(source="greenhouse:x", external_id="b", title="Engineer", url="https://boards.greenhouse.io/x/b",
            company="X", description="Apply on our site."),
        Job(source="myjobmag", external_id="c", title="Data Analyst", url="https://myjobmag.com/c",
            company="Beta", description="Questions? Write to info@beta.com."),
    ])
    ids = {r["external_id"]: r["id"] for r in conn.execute("SELECT id, external_id FROM jobs")}

    async def no_site(url):
        return [], "skipped in tests"
    monkeypatch.setattr(research, "read_site", no_site)

    async def no_search(prompt):
        return []
    monkeypatch.setattr(llm, "search_grounded", no_search)
    draft = EmailDraft(opening=["I am writing about the Python Developer role."],
                       proof=[EmailParagraphDraft(sentences=["I build services in Python."])],
                       ask="I would welcome a short call.")
    monkeypatch.setattr(llm, "extract", fake_llm(draft, {}))

    log = {"drafts": [], "sent": [], "deleted": [], "gone": set()}

    def create_draft(*, to, subject, body, attachments=None):
        log["drafts"].append({"to": to, "subject": subject, "body": body, "attachments": attachments or []})
        return f"d{len(log['drafts'])}"

    def send(draft_id):
        log["sent"].append(draft_id)
        return f"m-{draft_id}"

    def delete(draft_id):
        log["deleted"].append(draft_id)
        return draft_id not in log["gone"]

    monkeypatch.setattr(gmail, "create_draft", create_draft)
    monkeypatch.setattr(gmail, "send_draft_checked", send)
    monkeypatch.setattr(gmail, "delete_draft", delete)
    return client, pid, ids, log


def make_tailored_cv(client, pid, job_id):
    from app.tailoring import repository as tailored
    from app.tailoring.models import FactCheckReport
    return tailored.create(client.app.state.db, pid, job_id, TailoredCV(full_name="Ada Obi"), FactCheckReport())


def test_review_flow_draft_approve_send(setup):
    client, pid, ids, log = setup
    res = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"]})
    assert res.status_code == 201, res.text
    o = res.json()
    assert o["status"] == "draft" and o["to"] == "careers@acme.com" and o["to_source"] == "job posting"
    assert o["subject"] == "Application: Python Developer - Ada Obi"
    assert o["research"]["website"] == "https://acme.com/" and o["research"]["recipients_found"] == ["careers@acme.com"]
    assert any("asks for a CV by email" in w for w in o["report"]["warnings"])
    assert o["body"].startswith("Hello Acme team,") and "Ada Obi" in o["body"]

    oid = o["id"]
    assert client.post(f"/outreach/{oid}/send", json={"confirm": True}).status_code == 409  # not approved
    assert client.get(f"/profiles/{pid}/outreach?status=draft").json()[0]["id"] == oid

    assert client.post(f"/outreach/{oid}/approve").json()["status"] == "approved"
    # Editing after approval sends it back for review.
    edited = client.put(f"/outreach/{oid}", json={"body": "Dear Mr Ade,\n\nMy own words.\n\nAda"}).json()
    assert edited["status"] == "draft" and edited["approved_at"] is None
    client.post(f"/outreach/{oid}/approve")

    assert client.post(f"/outreach/{oid}/send", json={}).status_code == 400  # needs confirm
    sent = client.post(f"/outreach/{oid}/send", json={"confirm": True})
    assert sent.status_code == 200, sent.text
    assert sent.json()["status"] == "sent" and sent.json()["gmail_message_id"] == "m-d1"
    assert log["drafts"][0]["body"] == "Dear Mr Ade,\n\nMy own words.\n\nAda" and log["drafts"][0]["attachments"] == []

    assert client.post(f"/outreach/{oid}/send", json={"confirm": True}).status_code == 409
    assert client.put(f"/outreach/{oid}", json={"subject": "x"}).status_code == 409

    # A second email to the same address about the same job is refused.
    again = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"]}).json()["id"]
    client.post(f"/outreach/{again}/approve")
    res = client.post(f"/outreach/{again}/send", json={"confirm": True})
    assert res.status_code == 409 and "already emailed" in res.json()["detail"]
    assert log["sent"] == ["d1"]


def test_approval_blocks_sensitive_details_placeholders_and_missing_greeting(setup):
    client, pid, ids, _ = setup
    oid = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"]}).json()["id"]
    for text, expected in [("Dear Hiring Team,\n\nMy password is hunter2.", "password"),
                           ("Dear [Name],\n\nHello.", "placeholder"),
                           ("Hello there.", "greeting")]:
        client.put(f"/outreach/{oid}", json={"body": text})
        res = client.post(f"/outreach/{oid}/approve")
        assert res.status_code == 400 and expected in res.json()["detail"], text


def test_no_address_in_posting_needs_recipient(setup):
    client, pid, ids, _ = setup
    o = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["b"]}).json()
    assert o["to"] is None and any("no email address" in w for w in o["report"]["hold_reasons"])
    assert client.post(f"/outreach/{o['id']}/approve").status_code == 400
    assert client.put(f"/outreach/{o['id']}", json={"to": "not-an-email"}).status_code == 422
    fixed = client.put(f"/outreach/{o['id']}", json={"to": "jane@x.com"}).json()
    assert fixed["to"] == "jane@x.com" and fixed["to_source"] == "you"
    assert client.post(f"/outreach/{o['id']}/approve").json()["status"] == "approved"


def test_attaches_cv_only_when_posting_asks(setup):
    client, pid, ids, log = setup
    t = make_tailored_cv(client, pid, ids["a"])
    o = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"], "to_name": "Ms Okafor"}).json()
    assert o["tailored_cv_id"] == t.id and "I have attached my CV." in o["body"]
    assert o["body"].startswith("Hello Ms Okafor,")
    # A CV made for another job can't be attached.
    bad = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["b"], "tailored_cv_id": t.id})
    assert bad.status_code == 400
    client.post(f"/outreach/{o['id']}/approve")
    client.post(f"/outreach/{o['id']}/send", json={"confirm": True})
    [(name, data, mime)] = log["drafts"][0]["attachments"]
    assert name == "Ada_Obi_CV.pdf" and data[:5] == b"%PDF-" and mime == "application/pdf"  # PDF unless Word is asked for

    # Job c only gives an address for questions: a cold first contact, so no attachment by default.
    make_tailored_cv(client, pid, ids["c"])
    cold = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["c"]}).json()
    assert cold["to"] == "info@beta.com" and cold["tailored_cv_id"] is None
    assert "I would be glad to send my CV" in cold["body"]
    # You can still choose to attach it; the attachment line follows, with a warning.
    on = client.put(f"/outreach/{cold['id']}", json={"attach_cv": True}).json()
    assert on["tailored_cv_id"] and "I have attached my CV." in on["body"]
    assert any("cold first contact" in w for w in on["report"]["warnings"])
    off = client.put(f"/outreach/{cold['id']}", json={"attach_cv": False}).json()
    assert off["tailored_cv_id"] is None and "I would be glad to send my CV" in off["body"]
    assert not any("cold first contact" in w for w in off["report"]["warnings"])


def test_do_not_contact_list(setup):
    client, pid, ids, _ = setup
    oid = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"]}).json()["id"]
    client.post(f"/outreach/{oid}/approve")
    assert client.post("/do-not-contact", json={"address": "@ACME.com", "reason": "asked to stop"}).status_code == 201
    assert client.post("/do-not-contact", json={"address": "nonsense"}).status_code == 422
    res = client.post(f"/outreach/{oid}/send", json={"confirm": True})
    assert res.status_code == 409 and "do-not-contact" in res.json()["detail"]
    # New drafts skip blocked posting addresses and refuse blocked recipients you give.
    o = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"]}).json()
    assert o["to"] is None and any("do-not-contact" in w for w in o["report"]["hold_reasons"])
    assert client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"], "to": "x@acme.com"}).status_code == 409
    assert client.put(f"/outreach/{o['id']}", json={"to": "hr@acme.com"}).status_code == 409
    assert [b["address"] for b in client.get("/do-not-contact").json()] == ["@acme.com"]
    assert client.delete("/do-not-contact/@acme.com").status_code == 204
    assert client.post(f"/outreach/{oid}/send", json={"confirm": True}).status_code == 200


def test_daily_cap_and_gmail_failures_leave_it_approved(setup, monkeypatch):
    client, pid, ids, log = setup
    oid = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"]}).json()["id"]
    client.post(f"/outreach/{oid}/approve")

    monkeypatch.setenv("SCOUT_MAX_SENDS_PER_DAY", "0")
    assert client.post(f"/outreach/{oid}/send", json={"confirm": True}).status_code == 429
    monkeypatch.setenv("SCOUT_MAX_SENDS_PER_DAY", "15")

    def not_connected(**kwargs):
        raise gmail.GmailNotConnected("Gmail isn't connected yet.")
    monkeypatch.setattr(gmail, "create_draft", not_connected)
    res = client.post(f"/outreach/{oid}/send", json={"confirm": True})
    assert res.status_code == 409 and "connected" in res.json()["detail"]
    o = client.get(f"/outreach/{oid}").json()
    assert o["status"] == "approved" and "connected" in o["error"]


def test_send_uses_approved_version_not_gmail_edits(setup):
    client, pid, ids, log = setup
    oid = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"]}).json()["id"]
    assert client.post(f"/outreach/{oid}/gmail-draft").json()["gmail_draft_id"] == "d1"
    client.post(f"/outreach/{oid}/approve")
    assert client.post(f"/outreach/{oid}/send", json={"confirm": True}).json()["status"] == "sent"
    # The review draft (which could have been edited in Gmail) is replaced by a fresh one from Scout's text.
    assert log["deleted"] == ["d1"] and log["sent"] == ["d2"]


def test_draft_gone_in_gmail_is_not_resent(setup):
    client, pid, ids, log = setup
    oid = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"]}).json()["id"]
    client.post(f"/outreach/{oid}/gmail-draft")
    client.post(f"/outreach/{oid}/approve")
    log["gone"].add("d1")
    res = client.post(f"/outreach/{oid}/send", json={"confirm": True})
    assert res.status_code == 409 and "Sent folder" in res.json()["detail"]
    o = client.get(f"/outreach/{oid}").json()
    assert o["status"] == "approved" and o["gmail_draft_id"] is None
    assert len(log["drafts"]) == 1 and log["sent"] == []  # nothing made or sent behind your back


def test_discard_removes_gmail_draft(setup):
    client, pid, ids, log = setup
    oid = client.post(f"/profiles/{pid}/outreach", json={"job_id": ids["a"]}).json()["id"]
    client.post(f"/outreach/{oid}/gmail-draft")
    assert client.post(f"/outreach/{oid}/discard").json()["status"] == "discarded"
    assert log["deleted"] == ["d1"]
    assert client.post(f"/outreach/{oid}/approve").status_code == 409


def test_sign_in_explains_gmail_api_errors(client, monkeypatch):
    def api_disabled(**kwargs):
        raise RuntimeError("Gmail API error 403: Gmail API is disabled. Enable it.")
    monkeypatch.setattr(gmail, "finish_web_auth", api_disabled)
    res = client.get("/gmail/oauth/callback?state=s&code=c")
    assert res.status_code == 502 and "Enable it" in res.text and "sign-in was saved" in res.text
