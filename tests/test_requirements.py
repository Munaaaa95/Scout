"""Requirements from SCOUT_PROJECT.md that cut across the app: fact ids, evidence, autonomy tiers, address
checks, permanent opt-outs, usage limits, scanned CVs, CV conventions and the command line."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pymupdf
import pytest

from app import who
from app import cli, llm, trace
from app.db import connect
from app.discovery import service as discovery
from app.jobs import repository as jobs_repo
from app.jobs.models import Job
from app.outreach import contacts, queue, repository, writer
from app.profile import facts
from app.profile.models import CvConventions, CVProfile, Education, Experience, Project
from app.tailoring.models import DraftBullet, DraftRole, TailoredCV, TailoringDraft
from app.tailoring.render import render_docx, render_pdf, render_tex
from app.tailoring.tailor import tailor
from tests.test_discovery import TXT, scout  # noqa: F401  (a fixture)


def job(client, n="1", company="Acme", title="Data Analyst", description="Python"):
    conn = client.app.state.db
    jobs_repo.upsert_many(conn, [Job(source="myjobmag", external_id=n, title=title, url=f"https://x/{n}", company=company, description=description)])
    return conn.execute("SELECT id FROM jobs WHERE external_id = ?", (n,)).fetchone()["id"]


def draft(client, pid, to="hr@acme.com", **kw):
    res = client.post(f"/profiles/{pid}/outreach", json={"job_id": job(client, **kw), "to": to})
    assert res.status_code == 201, res.text
    return res.json()


def approve_and_send(client, oid):
    client.post(f"/outreach/{oid}/approve")
    return client.post(f"/outreach/{oid}/send", json={"confirm": True})


# ---------- PRF-2: stable ids ----------

def profile(*bullets, extra=()):
    return CVProfile(full_name="Ada", experience=[Experience(title="Engineer", company="Paystack", highlights=list(bullets)), *extra],
                     education=[Education(institution="Unilag")], projects=[Project(name="Ledger")])


def test_ids_survive_edits_and_moves_and_are_never_reused():
    first = profile("Built a payments service in Python", "Cut costs by a third", "Mentored two interns")
    a = facts.assign(first)
    assert a.experience[0].achievements == ["exp1-a1", "exp1-a2", "exp1-a3"] and (a.education, a.projects) == (["edu1"], ["proj1"])
    # Reworded and moved, one removed, one added.
    second = profile("Mentored two interns", "Built the payments service in Python and Go", "Ran the on-call rota")
    b = facts.assign(second, first, a)
    assert b.experience[0].achievements == ["exp1-a3", "exp1-a1", "exp1-a4"]
    third = profile("Mentored two interns", extra=[Experience(title="Tutor", company="Gomycode", highlights=["Taught SQL"])])
    c = facts.assign(third, second, b)
    assert c.experience[1].id == "exp2" and c.experience[1].achievements == ["exp2-a1"]
    d = facts.assign(profile("Mentored two interns", "Won a prize"), third, c)
    assert d.experience[0].achievements == ["exp1-a3", "exp1-a5"]


def test_ids_are_kept_through_the_api_and_stay_out_of_prompts(client, pdf_bytes):
    p = client.post("/profiles", content=pdf_bytes, headers={"Content-Type": "application/pdf"}).json()
    assert p["fact_ids"]["experience"][0] == {"id": "exp1", "achievements": ["exp1-a1"]}
    p["profile"]["experience"][0]["highlights"].insert(0, "Led the on-call rota")
    again = client.put(f"/profiles/{p['id']}/profile", json=p["profile"]).json()
    assert again["fact_ids"]["experience"][0]["achievements"] == ["exp1-a2", "exp1-a1"]
    assert "exp1" not in json.dumps(again["profile"])


# ---------- CVT-1, EML-6: where each line comes from ----------

def test_tailored_lines_name_their_achievements(monkeypatch):
    from app.tailoring.models import ClaimVerdict, VerificationResult
    p = profile("Built a payments service", "Wrote its tests", "Mentored two interns", "Ran reviews")

    async def extract(*, system, user_content, schema, quick=False):
        if schema is TailoringDraft:
            return TailoringDraft(skills=[], roles=[DraftRole(role_index=0, bullets=[
                DraftBullet(text="Built and tested a payments service.", sources=[0, 1]), DraftBullet(text="Led 9 interns", sources=[2])])])
        claims = json.loads(user_content.split("<claims>\n")[1].split("\n</claims>")[0])
        return VerificationResult(verdicts=[ClaimVerdict(claim_id=c["claim_id"], supported=True) for c in claims])
    monkeypatch.setattr(llm, "extract", extract)
    j = jobs_repo.JobOut(id=1, source="s", external_id="1", title="Engineer", url="", first_seen="", last_seen="")
    cv, report = asyncio.run(tailor(p, "raw", j, conventions=CvConventions(personal_details=["Date of birth: 4 May 2004"], referees="on_request")))
    assert [t.text for t in report.trace] == cv.experience[0].highlights
    assert [t.source_ids for t in report.trace] == [["exp1-a1", "exp1-a2"], ["exp1-a3"], ["exp1-a4"]]
    assert report.trace[1].sources == ["Mentored two interns"]  # the invented number was refused
    assert cv.personal == ["Date of birth: 4 May 2004"] and cv.referees == ["Available on request"]


def test_only_real_quotes_count_as_evidence():
    sources = {"candidate": json.dumps({"bullet": "Built a \"fast\" service\nin Python"}), "target": "We need SQL."}
    found = writer.find_evidence(["Built a \"fast\" service", "won a Nobel prize", "need SQL"], sources)
    assert [(e.quote, e.source) for e in found] == [('Built a "fast" service', "your CV and pitch"), ("need SQL", "the job")]


def test_conventions_show_only_when_set():
    plain, full = TailoredCV(full_name="Ada"), TailoredCV(full_name="Ada", personal=["Nationality: Nigerian"], referees=["Dr Bello, Unilag"])
    assert b"Referees" not in render_tex(plain).encode() and "Dr Bello, Unilag" in render_tex(full)
    assert "Dr Bello, Unilag" in pymupdf.open("pdf", render_pdf(full))[0].get_text() and render_docx(full)


# ---------- APR-3: tiers ----------

def test_tiers_and_auto_send_stay_in_step(client):
    assert client.get("/settings").json()["tier"] == 2
    assert client.put("/settings", json={"auto_send": True}).json()["tier"] == 4
    assert client.put("/settings", json={"tier": 3}).json()["auto_send"] is False
    assert client.put("/settings", json={"auto_send": False}).json()["tier"] == 3
    assert client.put("/settings", json={"tier": 9}).status_code == 422


def test_settings_saved_before_tiers_existed_keep_their_meaning(client):
    conn = client.app.state.db
    with conn:
        conn.execute("INSERT INTO app_settings VALUES (?, ?)", (f"settings:{client.user_id}", '{"auto_send": true, "paused": false}',))
    assert client.get("/settings").json()["tier"] == 4


def test_manual_mode_never_sends_but_records_yours(scout):
    client, pid, _ = scout
    client.put("/settings", json={"tier": 1})
    o = draft(client, pid)
    assert client.post(f"/outreach/{o['id']}/sent-by-me").status_code == 409  # not approved yet
    res = approve_and_send(client, o["id"])
    assert res.status_code == 409 and "manual" in res.json()["detail"]
    assert client.post(f"/outreach/{o['id']}/sent-by-me").json()["status"] == "sent"


def test_first_email_to_a_company_is_never_automatic(scout, monkeypatch):
    client, pid, _ = scout
    monkeypatch.setattr(queue, "auto_hold", lambda conn: None)
    client.put("/settings", json={"tier": 4})
    first = draft(client, pid)
    assert first["status"] == "draft" and "first email to Acme" in " ".join(first["report"]["hold_reasons"])
    assert approve_and_send(client, first["id"]).status_code == 200
    second = draft(client, pid, n="2", title="Python Developer")
    assert second["status"] == "sent" and second["approved_by"] == "auto-send"


def test_batch_goes_out_one_at_a_time(scout, monkeypatch):
    client, pid, _ = scout
    a, b = draft(client, pid), draft(client, pid, to="hr@beta.com", n="2", company="Beta")
    broken = draft(client, pid, to="hr@gamma.com", n="3", company="Gamma")
    client.put(f"/outreach/{broken['id']}", json={"body": "Hello [name]"})
    ids = [a["id"], b["id"], broken["id"]]
    assert client.post("/outreach/approve-batch", json={"ids": ids}).status_code == 409  # not turned on
    client.put("/settings", json={"tier": 3})
    res = client.post("/outreach/approve-batch", json={"ids": ids}).json()
    assert res["approved"] == 2 and "placeholder" in res["problems"][broken["id"]]
    assert client.get(f"/outreach/{a['id']}").json()["queued"]

    noon = datetime(2026, 12, 30, 12, 0).astimezone()
    hold = queue.auto_hold
    monkeypatch.setattr(queue, "auto_hold", lambda conn: "closed")
    retry = lambda: client.portal.call(queue.retry_waiting, client.app.state.db)  # noqa: E731
    assert retry() == 0
    monkeypatch.setattr(queue, "auto_hold", lambda conn: hold(conn, noon))
    client.put("/settings", json={"tier": 2})
    assert retry() == 0  # a stricter mode stops the queue
    client.put("/settings", json={"tier": 3})
    assert retry() == 1 and client.get(f"/outreach/{a['id']}").json()["status"] == "sent"
    assert client.get(f"/outreach/{b['id']}").json()["status"] == "approved"  # waits for the gap


# ---------- CNT-3, CNT-5, SND-3, PRV-4 ----------

@pytest.mark.parametrize("address,source,mail,status,sure", [
    ("careers@acme.com", "job posting", True, "valid", True), ("ada@acme.com", "you", True, "valid", True),
    ("acme.jobs@gmail.com", "job posting", True, "risky", False), ("hr@acme.com", "job posting", None, "unknown", False),
    ("hr@acmee.com", "you", False, "invalid", False)])
def test_address_checks(monkeypatch, address, source, mail, status, sure):
    contacts._cache.clear()
    monkeypatch.setattr(contacts, "_lookup", lambda domain: mail)
    found = asyncio.run(contacts.check(address, source))
    assert found.status == status and (found.confidence >= contacts.AUTO_SEND_CONFIDENCE) == sure
    contacts._cache.clear()


def test_dead_domains_cant_be_approved_and_unchecked_ones_arent_sent(scout, monkeypatch):
    client, pid, _ = scout
    monkeypatch.setattr(contacts, "accepts_mail", lambda d: asyncio.sleep(0, False))
    o = draft(client, pid)
    assert o["contact"]["status"] == "invalid" and client.post(f"/outreach/{o['id']}/approve").status_code == 400
    monkeypatch.setattr(contacts, "accepts_mail", lambda d: asyncio.sleep(0, True))
    fixed = client.put(f"/outreach/{o['id']}", json={"to": "jobs@acme.com"}).json()
    assert fixed["contact"]["status"] == "valid" and fixed["report"]["hold_reasons"] == []
    monkeypatch.setattr(contacts, "accepts_mail", lambda d: asyncio.sleep(0, None))
    res = approve_and_send(client, o["id"])
    assert res.status_code == 409 and "Nothing was sent" in res.json()["detail"]


def test_one_email_per_company_and_role_unless_the_first_reached_nobody(scout):
    client, pid, _ = scout
    first = draft(client, pid)
    assert approve_and_send(client, first["id"]).status_code == 200
    other = draft(client, pid, to="ceo@acme.com")
    res = approve_and_send(client, other["id"])
    assert res.status_code == 409 and "hr@acme.com" in res.json()["detail"]
    client.post(f"/outreach/{first['id']}/bounced")
    client.put("/settings", json={"paused": False})
    assert client.post(f"/outreach/{other['id']}/send", json={"confirm": True}).status_code == 200


def test_opt_outs_are_permanent(client):
    with who.acting_as(client.user_id):
        repository.block(client.app.state.db, "hr@acme.com", repository.OPTED_OUT)
    client.post("/do-not-contact", json={"address": "HR@acme.com", "reason": "mistake"})
    assert client.delete("/do-not-contact/hr@acme.com").status_code == 409
    assert client.get("/do-not-contact").json()[0]["permanent"] is True
    client.post("/do-not-contact", json={"address": "x@acme.com"})
    assert client.delete("/do-not-contact/x@acme.com").status_code == 204


# ---------- PLT-5, PLT-6 ----------

def test_model_calls_are_logged_and_limited(client, monkeypatch):
    reply = SimpleNamespace(parsed=CVProfile(full_name="Ada"), usage_metadata=SimpleNamespace(
        prompt_token_count=900, candidates_token_count=100, thoughts_token_count=None))
    fake = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=lambda **k: asyncio.sleep(0, reply))))
    monkeypatch.setattr(llm, "get_client", lambda: fake)
    def ask():
        with who.acting_as(client.user_id):
            asyncio.run(llm.extract(system="s", user_content="secret text", schema=CVProfile))
    ask()
    client.put("/settings", json={"daily_token_limit": 1000})
    used = client.get("/usage").json()
    assert used["day"] == {"calls": 1, "tokens": 1000} and used["calls"][0]["detail"] == "CVProfile" and "secret" not in json.dumps(used)
    with pytest.raises(llm.LLMLimitReached, match="1,000"):
        ask()
    client.put("/settings", json={"daily_token_limit": None})
    ask()


def test_nothing_is_logged_outside_a_running_app():
    trace.record("model", "x")
    assert trace.limit_reached() is None


# ---------- PRF-9, EML-7, DSC-6, RSR-5 ----------

def test_scanned_cv_is_read_as_images(client, monkeypatch):
    doc = pymupdf.open()
    doc.new_page().draw_rect((50, 50, 200, 200), fill=(0, 0, 0))
    seen = []

    async def transcribe(pages):
        seen.extend(pages)
        return "Ada Obi, Backend Engineer at Paystack, Lagos. Python." if len(seen) == 1 else ""
    monkeypatch.setattr(llm, "transcribe", transcribe)
    res = client.post("/profiles", content=doc.tobytes(), headers={"Content-Type": "application/pdf"})
    assert res.status_code == 201 and res.json()["source_type"] == "scan" and seen[0].startswith(b"\x89PNG")
    res = client.post("/profiles", content=doc.tobytes(), headers={"Content-Type": "application/pdf"})
    assert res.status_code == 415 and "scan" in res.json()["detail"]


def test_letter_versions_are_kept(client, pdf_bytes):
    from app.cover_letters import repository as letters
    from app.cover_letters.models import CoverLetter, LetterReport
    pid = client.post("/profiles", content=pdf_bytes, headers={"Content-Type": "application/pdf"}).json()["id"]
    lid = letters.create(client.app.state.db, profile_id=pid, job_id=job(client), company_id=None, purpose="job", report=LetterReport(),
                         letter=CoverLetter(full_name="Ada", date="d", greeting="Dear Hiring Team:", paragraphs=["First."])).id
    client.put(f"/cover-letters/{lid}", json={"paragraphs": ["Second."]})
    assert client.get(f"/cover-letters/{lid}/versions").json()[0]["letter"]["paragraphs"] == ["First."]
    assert client.get(f"/profiles/{pid}/export").json()["letter_versions"]
    client.delete(f"/profiles/{pid}")
    assert client.app.state.db.execute("SELECT COUNT(*) FROM letter_versions").fetchone()[0] == 0


def test_daily_search_runs_once_a_day_for_confirmed_profiles(scout, monkeypatch):
    client, pid, _ = scout
    conn, started = client.app.state.db, []
    monkeypatch.setattr(discovery, "start", lambda conn, p: started.append(p.id))
    assert discovery.start_daily(conn) == 0  # off by default
    client.put("/settings", json={"daily_search": True})
    assert discovery.start_daily(conn) == 1 and started == [pid]
    for hours, expected in ((2, 0), (30, 1)):
        with conn:
            conn.execute("DELETE FROM discovery_runs")
            conn.execute("INSERT INTO discovery_runs (profile_id, status, step, result, started_at) VALUES (?, 'done', '', '{}', ?)",
                         (pid, (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()))
        assert discovery.start_daily(conn) == expected


def test_student_filter(client):
    for n, (title, text) in enumerate([("Software Intern", ""), ("Internal Auditor", "International firm"), ("Trainee", "SIWES students welcome")]):
        job(client, n=str(n), title=title, description=text)
    assert {j["title"] for j in client.get("/jobs?student=true").json()} == {"Software Intern", "Trainee"}


# ---------- PLT-1 ----------

def test_command_line_parses_confirms_and_applies(scout, tmp_path, monkeypatch, capsys, pdf_bytes):
    from app.discovery.models import JobPostingDraft
    _, _, answers = scout
    monkeypatch.setenv("SCOUT_DB_PATH", str(tmp_path / "cli.db"))
    (tmp_path / "cv.pdf").write_bytes(pdf_bytes)
    (tmp_path / "job.txt").write_text("Data Analyst at Acme. We need Python and SQL. " * 5, encoding="utf-8")
    assert cli.main(["parse", str(tmp_path / "cv.pdf")]) == 0 and "[exp1-a1]" in capsys.readouterr().out
    apply = ["apply", "--job", str(tmp_path / "job.txt"), "--out", str(tmp_path / "out")]
    assert cli.main(apply) == 1 and "confirm" in capsys.readouterr().err
    conn = connect(tmp_path / "cli.db")
    pid = conn.execute("SELECT id FROM profiles").fetchone()["id"]
    conn.close()
    assert cli.main(["confirm", pid[:8]]) == 0
    from app.cover_letters.models import CoverLetterDraft
    from app.outreach.models import EmailParagraphDraft
    answers[JobPostingDraft] = JobPostingDraft(is_job_posting=True, title="Data Analyst", company="Acme")
    answers[TailoringDraft] = TailoringDraft(skills=["Python"], roles=[])
    answers[CoverLetterDraft] = CoverLetterDraft(opening=["Acme needs Python."], interest="I would bring care to Acme.",
                                                 body=[EmailParagraphDraft(sentences=["I build services in Python."])])
    assert cli.main(apply) == 0, capsys.readouterr().err
    assert {"Ada_Obi_CV.pdf", "Ada_Obi_CV.docx", "Ada_Obi_Cover_Letter.pdf", "email.txt", "fact-check.json"} <= {f.name for f in (tmp_path / "out").iterdir()}
