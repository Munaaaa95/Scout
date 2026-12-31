"""Emailing an address with no posting, details that must be filled in, and quick scoring."""
import asyncio

import pytest
from google.genai import errors

from app import llm
from app.discovery import service as discovery
from app.jobs.models import JobOut
from app.matching.models import AssessmentBatch
from app.profile import required
from app.profile.models import CVProfile
from tests.conftest import FAKE_PROFILE
from tests.test_discovery import finish, scout  # noqa: F401  (the fixture)

FORM = {"to": "hr@zeta.com", "company": "Zeta Ltd", "role": "Data Analyst"}


def test_asking_a_company_never_claims_a_vacancy_and_keeps_what_you_know(scout):  # noqa: F811
    client, pid, _ = scout
    res = client.post(f"/profiles/{pid}/direct-emails", json=FORM | {"details": "They build payroll software.", "to_name": "Ms Okafor"})
    assert res.status_code == 201, res.text
    o = res.json()
    assert o["to"] == "hr@zeta.com" and o["status"] == "draft" and o["job_id"] is None and o["tailored_cv_id"] is None
    assert o["body"].startswith("Hello Ms Okafor,") and "have any openings for a Data Analyst" in o["body"]
    assert client.app.state.db.execute("SELECT status, notes FROM companies").fetchone()[:] == ("drafted", "They build payroll software.")
    assert client.post(f"/outreach/{o['id']}/approve").status_code == 200


def test_applying_when_they_are_hiring_is_kept_as_a_job(scout):  # noqa: F811
    client, pid, _ = scout
    o = client.post(f"/profiles/{pid}/direct-emails", json=FORM | {"hiring": True, "purpose": "internship"}).json()
    assert o["subject"].startswith("Application: Data Analyst") and o["purpose"] == "internship" and o["job_id"]
    [row] = [r for r in client.get(f"/profiles/{pid}/tracker").json()["rows"] if r["company"] == "Zeta Ltd"]
    assert row["kind"] == "job" and row["email_to"] == "hr@zeta.com"


def test_a_requested_cv_is_tailored_and_attached(scout, monkeypatch):  # noqa: F811
    from app.tailoring import repository as tailored
    from app.tailoring.models import TailoredCV, FactCheckReport
    client, pid, _ = scout

    async def tailor(profile_id, body, conn):
        cv = TailoredCV(full_name="Ada Obi", skills=[], experience=[], education=[], projects=[], certifications=[], languages=[], links=[])
        return tailored.create(conn, profile_id, body.job_id, cv, FactCheckReport())
    monkeypatch.setattr("app.outreach.direct.tailor_cv", tailor)
    o = client.post(f"/profiles/{pid}/direct-emails", json=FORM | {"hiring": True, "asked_for_cv": True}).json()
    assert o["tailored_cv_id"] and "I have attached my CV." in o["body"]
    assert not any("unrequested" in r.lower() for r in o["report"]["hold_reasons"])


def test_a_failed_draft_can_be_tried_again_without_a_second_row(scout, monkeypatch):  # noqa: F811
    client, pid, _ = scout
    works = llm.extract

    async def down(**k):
        raise llm.LLMError("Gemini is down")
    monkeypatch.setattr(llm, "extract", down)
    assert client.post(f"/profiles/{pid}/direct-emails", json=FORM).status_code == 502
    monkeypatch.setattr(llm, "extract", works)
    assert client.post(f"/profiles/{pid}/direct-emails", json=FORM).status_code == 201
    assert [r["status"] for r in client.app.state.db.execute("SELECT status FROM companies")] == ["drafted"]


def test_bad_addresses_are_refused_before_drafting(scout, monkeypatch):  # noqa: F811
    client, pid, _ = scout
    for gap in ({"to": "not-an-address"}, {"company": " "}, {"role": ""}):
        assert client.post(f"/profiles/{pid}/direct-emails", json=FORM | gap).status_code == 422
    client.post("/do-not-contact", json={"address": "@zeta.com"})
    assert client.post(f"/profiles/{pid}/direct-emails", json=FORM).status_code == 409
    monkeypatch.setattr("app.outreach.contacts._lookup", lambda d: False)
    res = client.post(f"/profiles/{pid}/direct-emails", json=FORM | {"to": "hr@no-such-place.example"})
    assert res.status_code == 400 and "doesn't accept email" in res.json()["detail"]


# ---------- details that must be filled in ----------

def test_details_with_gaps_are_neither_saved_nor_confirmed(client, pdf_bytes):
    p = client.post("/profiles", content=pdf_bytes, headers={"Content-Type": "application/pdf"}).json()
    gaps = p["profile"] | {"email": " ", "phone": None}
    gaps["experience"] = [p["profile"]["experience"][0] | {"is_current": False, "end_date": ""}]
    res = client.put(f"/profiles/{p['id']}/profile", json=gaps)
    assert res.status_code == 400
    assert all(w in res.json()["detail"] for w in ("email", "phone", "end date (or tick I work here now) for Backend Engineer"))
    assert client.get(f"/profiles/{p['id']}").json()["profile"]["email"] == "ada@example.com"
    assert client.post(f"/profiles/{p['id']}/confirm").status_code == 200


def test_missing_lists_every_gap():
    assert required.missing(FAKE_PROFILE) == []
    assert required.missing(CVProfile(full_name="Ada", email="ada")) == [
        "phone", "a valid email address", "at least one skill", "at least one job or school"]


# ---------- speed and links ----------

@pytest.mark.parametrize("first, expected", [(503, ["light", "light"]), (None, ["light", "main"])])
def test_quick_work_uses_the_light_model_and_retries_only_when_busy(monkeypatch, first, expected):
    monkeypatch.setenv("GEMINI_MODEL", "main,light")
    monkeypatch.delenv("GEMINI_QUICK_MODEL", raising=False)
    monkeypatch.setattr(llm, "_timed_out", {})
    monkeypatch.setattr(llm, "BUSY_RETRIES", (0.01, 0.01))
    calls = []

    async def once(model, *a):
        calls.append(model)
        if len(calls) == 1:
            raise errors.APIError(first, {"error": {"code": first, "message": "busy", "status": "X"}}) if first else TimeoutError()
        return AssessmentBatch(assessments=[])
    monkeypatch.setattr(llm, "_extract_once", once)
    asyncio.run(llm.extract(system="s", user_content="u", schema=AssessmentBatch, quick=True))
    assert calls == expected


def test_board_jobs_are_scored_while_the_web_search_is_still_going(scout, monkeypatch):  # noqa: F811
    from app.jobs import repository as jobs
    from app.jobs.models import Job, RefreshResult
    client, pid, _ = scout
    seen = []

    async def feeds(conn):
        jobs.upsert_many(conn, [Job(source="myjobmag", external_id="1", title="Data Intern", url="https://x/1", company="Kudi", location="Lagos", description="SQL")])
        return RefreshResult(sources=[], new=1, updated=0)

    async def slow(prompt):
        for _ in range(100):
            await asyncio.sleep(0.02)
            seen.append(client.app.state.db.execute("SELECT count(*) FROM matches").fetchone()[0])
            if seen[-1]:
                return []
        return []
    monkeypatch.setattr("app.jobs.service.refresh_jobs", feeds)
    monkeypatch.setattr(llm, "search_grounded", slow)
    client.post(f"/profiles/{pid}/discovery")
    assert finish(client, pid)["result"]["matches"] == 1 and seen[-1] == 1
    assert not discovery.is_running(pid)


def test_a_posting_s_own_address_is_offered():
    j = JobOut(id=1, source="s", external_id="1", title="T", url="", description="Send your CV to jobs@acme.ng.", first_seen="", last_seen="")
    assert j.model_dump()["apply_email"] == "jobs@acme.ng"


def test_a_busy_model_is_asked_again_when_the_other_is_hanging(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "main,light")
    monkeypatch.setattr(llm, "_timed_out", {})
    monkeypatch.setattr(llm, "BUSY_RETRIES", (0.01, 0.01))
    monkeypatch.setattr(llm, "MODEL_TIMEOUT", 0.05)
    calls = []

    async def once(model, *a):
        calls.append(model)
        if model == "main":
            await asyncio.sleep(5)
        if len(calls) == 2 or len(calls) == 4:
            raise errors.APIError(503, {"error": {"code": 503, "message": "busy", "status": "X"}})
        return AssessmentBatch(assessments=[])
    monkeypatch.setattr(llm, "_extract_once", once)
    for _ in range(2):  # the second request doesn't wait for main at all
        asyncio.run(llm.extract(system="s", user_content="u", schema=AssessmentBatch))
    assert calls == ["main", "light", "light", "light", "light"]
