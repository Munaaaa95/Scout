"""With a resume uploaded, emails carry a CV tailored to that job or company; the file itself is the fallback."""
import sqlite3

import pytest

from app import db, latex, llm
from app.jobs import repository as jobs
from app.jobs.models import Job
from app.outreach import gmail, writer
from app.profile.models import Preferences
from app.tailoring.models import FactCheckReport, TailoredCV
from tests.test_discovery import scout  # noqa: F401  (the fixture)

PDF, PDF2 = b"%PDF-1.4 resume", b"%PDF-1.4 newer"
FORM = {"to": "hr@zeta.com", "company": "Zeta Ltd", "role": "Software", "purpose": "job"}
LINK = "https://example.com/cv"


@pytest.fixture
def tailoring(monkeypatch):
    """What gets tailored. Set result to an error to make it fail."""
    state = {"jobs": [], "error": None}

    async def tailor(profile, raw_text, job, *rest):
        state["jobs"].append(job)
        if state["error"]:
            raise state["error"]
        return TailoredCV(full_name=profile.full_name, headline=f"For {job.company}"), FactCheckReport()
    monkeypatch.setattr("app.tailoring.service.tailor", tailor)
    return state


def test_company_without_a_posting_gets_a_tailored_cv(scout, tailoring, monkeypatch):  # noqa: F811
    client, pid, _ = scout
    client.put(f"/profiles/{pid}/resume", content=PDF)
    o = client.post(f"/profiles/{pid}/direct-emails", json=FORM | {"details": "They make skincare."}).json()
    assert o["tailored_cv_id"] and o["resume_id"] is None and writer.ATTACHED_LINE in o["body"]
    assert "They make skincare." in tailoring["jobs"][0].description and "no posting" in tailoring["jobs"][0].description
    assert not any("didn't ask for one" in w for w in o["report"]["warnings"]) and not any("unrequested" in h for h in o["report"]["hold_reasons"])
    doc = client.get(f"/tailored-cvs/{o['tailored_cv_id']}").json()
    assert (doc["job_id"], doc["company"], doc["job_title"]) == (None, "Zeta Ltd", "Software")
    assert client.get(f"/tailored-cvs/{doc['id']}/pdf").content[:5] == b"%PDF-"
    [row] = [r for r in client.get(f"/profiles/{pid}/tracker").json()["rows"] if r["target"] == o["target"]]
    assert row["tailored_cv_id"] == doc["id"]
    # Swap to the uploaded file and back.
    assert client.put(f"/outreach/{o['id']}", json={"attach_resume": True}).json()["tailored_cv_id"] is None
    back = client.put(f"/outreach/{o['id']}", json={"attach_cv": True}).json()
    assert back["tailored_cv_id"] == doc["id"] and back["resume_id"] is None
    sent = {}
    monkeypatch.setattr(gmail, "create_draft", lambda **k: sent.update(k) or "d1")
    client.post(f"/outreach/{o['id']}/approve")
    assert client.post(f"/outreach/{o['id']}/send", json={"confirm": True}).json()["status"] == "sent"
    assert [a[0] for a in sent["attachments"]] == ["Ada_Obi_CV.pdf"]


def test_job_cv_is_tailored_once_and_only_when_it_will_be_sent(scout, tailoring):  # noqa: F811
    client, pid, _ = scout
    conn = client.app.state.db
    jobs.upsert_many(conn, [Job(source="myjobmag", external_id="z", title="Analyst", url="https://x/z", company="Kudi", description="SQL. Ask hr@kudi.com.")])
    jid = conn.execute("SELECT id FROM jobs WHERE external_id = 'z'").fetchone()["id"]
    assert client.post(f"/profiles/{pid}/outreach", json={"job_id": jid}).json()["tailored_cv_id"] is None
    client.put(f"/profiles/{pid}/resume", content=PDF)
    assert client.post(f"/profiles/{pid}/outreach", json={"job_id": jid, "attach_cv": False}).json()["tailored_cv_id"] is None
    assert tailoring["jobs"] == []
    first, second = (client.post(f"/profiles/{pid}/outreach", json={"job_id": jid}).json() for _ in range(2))
    assert first["tailored_cv_id"] == second["tailored_cv_id"] is not None and len(tailoring["jobs"]) == 1


def test_your_own_details_download_as_a_cv(client, pdf_bytes):
    pid = client.post("/profiles", content=pdf_bytes, headers={"Content-Type": "application/pdf"}).json()["id"]
    assert client.get(f"/profiles/{pid}/cv/pdf").content[:5] == b"%PDF-"
    assert "Paystack" in client.get(f"/profiles/{pid}/cv/tex").text and client.get(f"/profiles/{pid}/cv/docx").content[:2] == b"PK"


def test_latex_makes_the_pdf_when_it_can(monkeypatch, tmp_path):
    from app.tailoring.render import render_pdf
    calls, cv = [], TailoredCV(full_name="Ada Latex Test")
    drawn = render_pdf(cv)
    monkeypatch.setattr(latex, "engine", lambda: "tectonic")
    monkeypatch.setattr(latex, "_compile", lambda program, tex: calls.append(tex) or b"%PDF-latex")
    assert render_pdf(cv) == b"%PDF-latex" == render_pdf(cv) and len(calls) == 1 and "Ada Latex Test" in calls[0]
    monkeypatch.setattr(latex, "_compile", lambda program, tex: None)  # it failed: still a PDF
    assert render_pdf(TailoredCV(full_name="Ada Other"))[:5] == drawn[:5] == b"%PDF-"


def test_file_is_attached_as_it_is_when_tailoring_fails(scout, tailoring, monkeypatch):  # noqa: F811
    client, pid, _ = scout
    tailoring["error"] = llm.LLMError("Gemini is busy.")
    path = f"/profiles/{pid}/resume"
    prefs = client.get(f"/profiles/{pid}").json()["preferences"]
    client.put(f"/profiles/{pid}/preferences", json=prefs | {"resume_link": LINK})
    linked = client.post(f"/profiles/{pid}/direct-emails", json=FORM | {"company": "Beta", "to": "hr@beta.com"}).json()
    assert linked["resume_id"] is None and LINK in linked["body"]
    assert client.put(path, content=b"\x89PNG\r\n\x1a\nphoto").status_code == 415  # a photo isn't a resume
    client.put(path + "?filename=cv.pdf", content=PDF)

    o = client.post(f"/profiles/{pid}/direct-emails", json=FORM).json()
    assert o["resume_id"] and writer.ATTACHED_LINE in o["body"] and LINK not in o["body"]
    assert any("couldn't tailor it: Gemini is busy." in w for w in o["report"]["warnings"])
    # Take it off, and the link comes back. Put it on again.
    off = client.put(f"/outreach/{o['id']}", json={"attach_resume": False}).json()
    assert off["resume_id"] is None and LINK in off["body"] and "attached" not in off["body"]
    client.put(f"/outreach/{o['id']}", json={"attach_resume": True})
    client.post(f"/outreach/{o['id']}/approve")
    # A newer resume needs approving again.
    client.put(path, content=PDF2)
    assert client.get(f"/outreach/{o['id']}").json()["status"] == "draft"
    client.post(f"/outreach/{o['id']}/approve")
    sent = {}
    monkeypatch.setattr(gmail, "create_draft", lambda **k: sent.update(k) or "d1")
    assert client.post(f"/outreach/{o['id']}/send", json={"confirm": True}).json()["status"] == "sent"
    assert sent["attachments"] == [("Ada_Obi_Resume.pdf", PDF2, "application/pdf")]
    assert client.get(f"/profiles/{pid}/siwes-letter").json() is None  # kept apart


def test_resume_and_siwes_letter_together(scout, tailoring):  # noqa: F811
    client, pid, _ = scout
    tailoring["error"] = llm.LLMError("busy")
    client.put(f"/profiles/{pid}/resume", content=PDF)
    client.put(f"/profiles/{pid}/siwes-letter", content=PDF)
    o = client.post(f"/profiles/{pid}/direct-emails", json=FORM | {"purpose": "siwes"}).json()
    assert writer.SIWES_CV_LINE in o["body"] and o["resume_id"] != o["siwes_letter_id"]
    client.delete(f"/profiles/{pid}/resume")
    now = client.get(f"/outreach/{o['id']}").json()
    assert now["resume_id"] is None and now["siwes_letter_id"] and writer.SIWES_LINE in now["body"]


def test_posts_give_facts_and_voice():
    p = Preferences(linkedin_posts=["We shipped Gizmo today!"], voice_sample="Hey, quick one.")
    assert "We shipped Gizmo" in p.story and "quick one" not in p.story
    assert "We shipped Gizmo" in p.voice and "quick one" in p.voice


def test_tailored_cvs_survive_the_upgrade(tmp_path):
    path = tmp_path / "old.db"
    db.connect(path).close()
    old = sqlite3.connect(path)
    old.executescript("DROP TABLE tailored_cvs; CREATE TABLE tailored_cvs (id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, job_id INTEGER NOT NULL,"
                      " cv TEXT NOT NULL, report TEXT NOT NULL, created_at TEXT NOT NULL); INSERT INTO tailored_cvs VALUES ('t1', 'p1', 7, '{}', '{}', 't');")
    old.close()
    conn = db.connect(path)
    assert [tuple(r) for r in conn.execute("SELECT id, job_id, company_id FROM tailored_cvs")] == [("t1", 7, None)]
    assert "REFERENCES tailored_cvs " in conn.execute("SELECT sql FROM sqlite_master WHERE name = 'outreach'").fetchone()[0]
    conn.close()


def test_letters_stored_before_resumes_existed_still_work(tmp_path):
    path = tmp_path / "old.db"
    db.connect(path).close()
    old = sqlite3.connect(path)
    old.executescript("ALTER TABLE siwes_letters DROP COLUMN doc; ALTER TABLE outreach DROP COLUMN resume_id;"
                      "PRAGMA foreign_keys = OFF; INSERT INTO siwes_letters VALUES ('l1', 'p1', 'f.pdf', 'pdf', x'25', 1, 't');")
    old.close()
    conn = db.connect(path)
    assert conn.execute("SELECT doc FROM siwes_letters").fetchone()["doc"] == "siwes"
    conn.close()
