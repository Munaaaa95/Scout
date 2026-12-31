"""Emails connect the person to the company, in their own voice, and the pitch reaches everything Scout writes."""
import asyncio
import json

import pytest

from app import llm
from app.outreach import writer
from app.outreach.models import CompanyFact, CompanyResearch, EmailDraft, EmailParagraphDraft
from app.outreach.target import Target
from app.profile.models import Preferences
from app.tailoring import tailor as tailor_mod
from app.tailoring.models import ClaimVerdict, TailoringDraft, VerificationResult
from tests.test_outreach import PROFILE
from tests.test_tailoring import JOB

PITCH = "I founded a shop on Telegram that made ₦2 million in 6 months with 200+ customers."
LINK = "https://drive.google.com/file/d/12345678901234/view"


def capture(monkeypatch, draft):
    seen = []

    async def extract(*, system, user_content, schema, quick=False):
        seen.append(user_content)
        if schema is not VerificationResult:
            return draft
        claims = json.loads(user_content.split("<claims>\n")[1].split("\n</claims>")[0])
        return VerificationResult(verdicts=[ClaimVerdict(claim_id=c["claim_id"], supported=True) for c in claims])
    monkeypatch.setattr(llm, "extract", extract)
    return seen


def write(monkeypatch, draft, **kw):
    seen = capture(monkeypatch, draft)
    target = Target(kind="company", purpose="internship", company="Oyster", role="AI")
    return seen, asyncio.run(writer.write_email(
        profile=PROFILE, raw_text="raw", portfolio=[], target=target, site_text="", cv=None, match_reasons=[],
        research=CompanyResearch(facts=[CompanyFact(text="Oyster matches skincare to a person's skin.", source_url="https://o")]), **kw))


DRAFT = EmailDraft(
    opening=["I’m Ada Obi, a backend engineer."],
    connection=["I'd love to intern at Oyster — you match skincare to a person's skin.", "I hope this email finds you well."],
    proof=[EmailParagraphDraft(sentences=["My Telegram shop made ₦2 million in 6 months.", "It made ₦9 million last year."])],
    fit="I'd bring what I learned from 200+ customers.", ask="")


def test_email_order_voice_and_pitch(monkeypatch):
    seen, (_, body, report) = write(monkeypatch, DRAFT, journey=PITCH, resume_link=LINK)
    assert body.split("\n\n")[:-1] == [
        "Hello Oyster team,", "I'm Ada Obi, a backend engineer.",
        "I'd love to intern at Oyster, you match skincare to a person's skin.",
        "My Telegram shop made ₦2 million in 6 months.", "I'd bring what I learned from 200+ customers.",
        f"You can read my resume here: {LINK}",
        "Would Oyster be open to taking me on as an intern in AI? Thank you for your time."]
    assert all(PITCH in s for s in seen)  # the writer and the fact-checker both see it
    reasons = {r.text: r.reason for r in report.removed}
    assert "stock phrase" in reasons["I hope this email finds you well."] and "9" in reasons["It made ₦9 million last year."]
    assert not report.hold_reasons and not any("pitched" in w for w in report.warnings)


def test_a_generic_email_is_held_and_a_missing_pitch_is_mentioned(monkeypatch):
    _, (_, body, report) = write(monkeypatch, DRAFT.model_copy(update={
        "opening": ["I have 50 awards."], "connection": [], "fit": None, "proof": [EmailParagraphDraft(sentences=["I build services in Python."])]}))
    assert "specific to Oyster" in report.hold_reasons[0] and any("pitched yourself" in w for w in report.warnings)
    assert body.split("\n\n")[1].startswith("My name is Ada Obi") and "I'd like to intern in AI at Oyster." in body


def test_request_is_named_once_and_reads_well():
    def ask(role):
        return writer.fixed_ask(Target(kind="company", purpose="job", company="Oyster", role=role))
    assert ask("machine learning") == "Does Oyster have any openings in machine learning?"
    assert ask("AI Engineer") == "Does Oyster have any openings for an AI Engineer or a similar role?"
    target = Target(kind="company", purpose="job", company="Oyster", role="AI")
    assert writer.asks_to_join("I'd love to join Oyster.", target) and not writer.asks_to_join("Oyster sells skincare.", target)


@pytest.mark.parametrize("cv, siwes", [(True, False), (False, True), (True, True), (False, False)])
def test_resume_link_gives_way_to_the_attached_cv(cv, siwes):
    start = f"Hello X,\n\n{writer.attachment_line(False, link=LINK)}\n\nThanks"
    changed = writer.swap_attachment_line(start, cv, siwes=siwes, link=LINK)
    assert (LINK in changed) is not cv and ("introduction letter" in changed) is siwes
    assert writer.swap_attachment_line(changed, False, link=LINK) == start
    assert writer.sensitive_problem(start) is None  # digits in a link aren't an account number


def test_pitch_reaches_the_tailored_cv(monkeypatch):
    seen = capture(monkeypatch, TailoringDraft(headline="Founder with 200+ customers", summary=None, skills=[], roles=[]))
    cv, _ = asyncio.run(tailor_mod.tailor(PROFILE, "raw", JOB, story=PITCH))
    assert PITCH in seen[0] and PITCH in json.loads(seen[1].split("<claims>\n")[1].split("\n</claims>")[0])[0]["sources"]
    assert cv.headline == "Founder with 200+ customers"


def test_pitch_is_saved_and_the_link_checked(client, pdf_bytes):
    pid = client.post("/profiles", content=pdf_bytes, headers={"Content-Type": "application/pdf"}).json()["id"]
    prefs = client.get(f"/profiles/{pid}").json()["preferences"]
    saved = client.put(f"/profiles/{pid}/preferences", json=prefs | {"journey": PITCH, "linkedin_text": "Led a club", "resume_link": LINK}).json()
    assert saved["preferences"]["journey"] == PITCH
    assert "Led a club" in Preferences.model_validate(saved["preferences"]).story
    assert client.put(f"/profiles/{pid}/preferences", json=prefs | {"resume_link": "javascript:x"}).status_code == 422
