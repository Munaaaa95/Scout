import asyncio
import io

import docx

from app import llm
from app.jobs.models import Job, JobOut
from app.profile.models import CVProfile, Education, Experience
from app.tailoring import tailor as tailor_mod
from app.tailoring.models import (
    ClaimVerdict, DraftBullet, DraftRole, TailoredCV, TailoringDraft, VerificationResult,
)
from app.tailoring.render import filename, render_docx

PROFILE = CVProfile(
    full_name="Ada Obi", email="ada@example.com", location="Lagos, Nigeria", headline="Backend Engineer",
    summary="Backend engineer.", skills=["Python", "FastAPI", "PostgreSQL", "Docker"],
    experience=[
        Experience(title="Backend Engineer", company="Paystack", start_date="Jan 2022", is_current=True, highlights=[
            "Built a payment reconciliation service in Python handling 2M transactions/day",
            "Cut settlement report generation time from 40 min to 3 min",
        ]),
        Experience(title="Software Intern", company="Andela", start_date="Jun 2021", end_date="Dec 2021",
                   highlights=["Wrote REST APIs in Django"]),
    ],
    education=[Education(institution="University of Lagos", qualification="BSc Computer Science")],
)
JOB = JobOut(id=7, source="greenhouse:canonical", external_id="7", title="Python Engineer", url="https://x",
             company="Canonical", description="Python, Kubernetes", first_seen="x", last_seen="x")


def run(monkeypatch, draft: TailoringDraft, rejected: dict[str, str]):
    """Run tailor() with the writer returning `draft` and the verifier rejecting claim ids in `rejected`."""
    seen_claims = {}

    async def fake_extract(*, system, user_content, schema):
        if schema is TailoringDraft:
            return draft
        assert schema is VerificationResult
        import json, re
        claims = json.loads(re.search(r"<claims>\n(.*)\n</claims>", user_content, re.S).group(1))
        seen_claims.update({c["claim_id"]: c for c in claims})
        return VerificationResult(verdicts=[
            ClaimVerdict(claim_id=c["claim_id"], supported=c["claim_id"] not in rejected,
                         problem=rejected.get(c["claim_id"]))
            for c in claims
        ])

    monkeypatch.setattr(llm, "extract", fake_extract)
    cv, report = asyncio.run(tailor_mod.tailor(PROFILE, "raw cv text", JOB))
    return cv, report, seen_claims


def test_honest_draft_is_used_and_facts_are_copied(monkeypatch):
    draft = TailoringDraft(
        headline="Python Backend Engineer", summary="Python backend engineer focused on payments.",
        skills=["python", "Docker"],
        roles=[
            DraftRole(role_index=0, bullets=[
                DraftBullet(text="Developed a Python reconciliation service processing 2M payments a day", sources=[0]),
            ]),
            DraftRole(role_index=1, bullets=[DraftBullet(text="Built RESTful APIs with Django", sources=[0])]),
        ],
        notes=["Led with Python."],
    )
    cv, report, claims = run(monkeypatch, draft, rejected={})
    assert cv.headline == "Python Backend Engineer"
    assert cv.skills == ["Python", "Docker", "FastAPI", "PostgreSQL"]  # relevant first, original spelling, none lost
    # The rules want 3-5 bullets per role, so the unused original bullet is added back after the tailored one.
    assert cv.experience[0].highlights == ["Developed a Python reconciliation service processing 2M payments a day",
                                           "Cut settlement report generation time from 40 min to 3 min"]
    assert (cv.experience[0].title, cv.experience[0].company, cv.experience[0].is_current) == ("Backend Engineer", "Paystack", True)
    assert cv.education == PROFILE.education
    assert report.corrections == [] and report.notes == ["Led with Python."]
    assert "Python Backend Engineer" == claims["headline"]["claim"]


def test_untrue_content_is_rejected_or_reverted(monkeypatch):
    draft = TailoringDraft(
        headline="Staff Engineer", summary="Led a team of 10 building Kubernetes platforms.",
        skills=["Kubernetes", "Python"],
        roles=[
            DraftRole(role_index=0, bullets=[
                DraftBullet(text="Cut report time from 40 min to 1 min", sources=[1]),            # new number
                DraftBullet(text="Led the payments platform team", sources=[0]),                   # verifier rejects
                DraftBullet(text="Built ML pipelines", sources=[]),                                # no source
                DraftBullet(text="Did something", sources=[9]),                                    # bad index only
            ]),
            # role 1 omitted entirely; an out-of-range role is ignored
            DraftRole(role_index=5, bullets=[DraftBullet(text="Invented job", sources=[0])]),
        ],
    )
    cv, report, _ = run(monkeypatch, draft, rejected={"r0b1": "adds leadership", "headline": "inflates seniority",
                                         "summary": "adds a team and Kubernetes"})
    assert cv.headline == "Backend Engineer" and cv.summary == "Backend engineer."   # originals restored
    assert "Kubernetes" not in cv.skills and report.dropped_skills == ["Kubernetes"]
    assert cv.experience[0].highlights == PROFILE.experience[0].highlights[::-1]  # reverted to originals, deduped
    assert cv.experience[1].highlights == ["Wrote REST APIs in Django"]  # omitted role kept with its bullets
    assert len(cv.experience) == 2
    reasons = " | ".join(c.reason for c in report.corrections)
    assert "numbers not in the original (1)" in reasons
    assert "adds leadership" in reasons and "didn't cite any original bullet" in reasons
    assert {c.section for c in report.corrections} >= {"headline", "summary"}


def test_missing_verdict_counts_as_unsupported(monkeypatch):
    async def no_verdicts(**kwargs):
        return VerificationResult(verdicts=[])
    monkeypatch.setattr(llm, "extract", no_verdicts)
    problems = asyncio.run(tailor_mod.verify({"summary": ("x", "y")}))
    assert problems == {"summary": "the fact-checker gave no verdict"}


def test_number_check():
    assert tailor_mod.unsupported_numbers("from 40 min to 2 min for 5 teams", "from 40 min to 3 min") == {"2", "5"}
    assert tailor_mod.unsupported_numbers("handling 2,000,000 transactions", "2000000 a day") == set()


def test_render_docx():
    cv = TailoredCV(**PROFILE.model_dump(include={"full_name", "email", "location", "headline", "summary", "skills",
                                                    "experience", "education"}))
    doc = docx.Document(io.BytesIO(render_docx(cv)))
    text = [p.text for p in doc.paragraphs]
    assert text[0] == "Ada Obi"
    assert "Experience" in text and "Wrote REST APIs in Django" in text
    assert "Backend Engineer\tJan 2022 – Present" in text  # dates right-aligned on a tab stop, LaTeX style
    heading = doc.paragraphs[text.index("Experience")]
    assert heading.runs[0].font.small_caps and heading._p.pPr.find(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pBdr") is not None  # rule under heading
    assert filename(cv) == "Ada_Obi_CV.pdf" and filename(cv, "docx") == "Ada_Obi_CV.docx"
    assert filename(TailoredCV(full_name="Chiamaka O'Neil-Eze"), "tex") == "Chiamaka_ONeil-Eze_CV.tex"


def test_tailoring_api(client, pdf_bytes, monkeypatch):
    from app.jobs import repository as jobs_repo
    pid = client.post("/profiles", content=pdf_bytes, headers={"Content-Type": "application/pdf"}).json()["id"]
    client.post(f"/profiles/{pid}/confirm")
    jobs_repo.upsert_many(client.app.state.db, [Job(source="myjobmag", external_id="1", title="Python Engineer",
                                                    url="https://x/1", company="Canonical", description="Python")])
    job_id = jobs_repo.search(client.app.state.db)[0].id

    async def fake_tailor(profile, raw_text, job, portfolio=None, *ids_and_conventions):
        from app.tailoring.models import FactCheckReport
        assert "Paystack" in raw_text
        return TailoredCV(full_name=profile.full_name, experience=profile.experience), FactCheckReport()

    monkeypatch.setattr("app.tailoring.service.tailor", fake_tailor)
    assert client.post(f"/profiles/{pid}/tailored-cvs", json={"job_id": 999}).status_code == 404
    res = client.post(f"/profiles/{pid}/tailored-cvs", json={"job_id": job_id})
    assert res.status_code == 201, res.text
    tid = res.json()["id"]
    assert res.json()["company"] == "Canonical"
    assert [t["id"] for t in client.get(f"/profiles/{pid}/tailored-cvs").json()] == [tid]
    d = client.get(f"/tailored-cvs/{tid}/docx")
    assert d.status_code == 200 and d.content[:2] == b"PK"
    assert 'filename="Ada_Obi_CV.docx"' in d.headers["content-disposition"]


def test_portfolio_projects_and_skills(monkeypatch):
    from app.profile.models import PortfolioItem
    from app.tailoring.models import DraftPortfolioProject
    portfolio = [
        PortfolioItem(name="Ledgerly", kind="website", url="https://ada.dev/projects", technologies=["Go"],
                      description="A double-entry ledger in Go.", evidence="Ledgerly: a double-entry ledger in Go."),
        PortfolioItem(name="recon", kind="github_repo", url="https://github.com/ada/recon", technologies=["Python"],
                      description="Payment reconciliation API", evidence="A FastAPI service for reconciliation."),
    ]
    draft = TailoringDraft(
        skills=["Go", "Python", "Rust"],
        roles=[],
        portfolio_projects=[
            DraftPortfolioProject(portfolio_index=0, description="Built Ledgerly, a double-entry ledger written in Go"),
            DraftPortfolioProject(portfolio_index=1, description="Reconciliation API used by 500 merchants"),  # new number
            DraftPortfolioProject(portfolio_index=7, description="Not a real item"),
        ],
    )

    async def fake_extract(*, system, user_content, schema):
        if schema is TailoringDraft:
            assert '"portfolio_index": 0' in user_content and "Ledgerly" in user_content
            return draft
        import json, re
        claims = json.loads(re.search(r"<claims>\n(.*)\n</claims>", user_content, re.S).group(1))
        return VerificationResult(verdicts=[ClaimVerdict(claim_id=c["claim_id"], supported=True) for c in claims])

    monkeypatch.setattr(llm, "extract", fake_extract)
    cv, report = asyncio.run(tailor_mod.tailor(PROFILE, "raw", JOB, portfolio))
    assert cv.skills[:2] == ["Go", "Python"] and "Rust" not in cv.skills  # Go comes from the portfolio
    assert report.dropped_skills == ["Rust"]
    assert [(p.name, p.description, p.link) for p in cv.projects] == [
        ("Ledgerly", "Built Ledgerly, a double-entry ledger written in Go", "https://ada.dev/projects"),
        ("recon", "Payment reconciliation API", "https://github.com/ada/recon"),  # reverted: 500 isn't in the source
    ]
    assert any("500" in c.reason for c in report.corrections)


# ---------- Scout CV rules (app/prompts/cv_rules.md) ----------

def test_writer_prompt_includes_cv_rules():
    prompt = tailor_mod.writer_prompt()
    assert "<scout_cv_rules>" in prompt and "Responsible for" in prompt


def test_style_rules_revert_bullets_and_bullet_count(monkeypatch):
    profile = PROFILE.model_copy(update={"experience": [
        Experience(title="Backend Engineer", company="Paystack", start_date="Jan 2022", is_current=True,
                   highlights=[f"Built service {n}." for n in "ABCDEFG"]),
    ]})
    draft = TailoringDraft(skills=[], roles=[DraftRole(role_index=0, bullets=[
        DraftBullet(text="Responsible for building service A", sources=[0]),
        DraftBullet(text="I built service B", sources=[1]),
        DraftBullet(text="Built [service] C", sources=[2]),
        DraftBullet(text="Shipped service D.", sources=[3]),
        DraftBullet(text="Shipped service E", sources=[4]),
        DraftBullet(text="Shipped service F", sources=[5]),
    ])], section_order=["experience", "Skills", "bogus", "experience"])

    async def fake_extract(*, system, user_content, schema):
        if schema is TailoringDraft:
            return draft
        import json, re
        claims = json.loads(re.search(r"<claims>\n(.*)\n</claims>", user_content, re.S).group(1))
        return VerificationResult(verdicts=[ClaimVerdict(claim_id=c["claim_id"], supported=True) for c in claims])

    monkeypatch.setattr(llm, "extract", fake_extract)
    cv, report = asyncio.run(tailor_mod.tailor(profile, "raw", JOB))
    # First three reverted to originals, end periods dropped, capped at 5 bullets.
    assert cv.experience[0].highlights == ["Built service A", "Built service B", "Built service C",
                                           "Shipped service D", "Shipped service E"]
    reasons = " | ".join(c.reason for c in report.corrections)
    assert "Responsible for" in reasons and "first-person pronoun" in reasons and "placeholder" in reasons
    assert cv.section_order[:2] == ["experience", "skills"] and "bogus" not in cv.section_order
    assert len(cv.section_order) == 7
    assert any("no measurable result" in w for w in report.warnings)


def test_rule_warnings():
    profile = PROFILE.model_copy(update={"experience": [
        Experience(title="Intern", company="Andela", start_date="2019", end_date="June 2020",
                   highlights=["Responsible for testing"]),
        Experience(title="Engineer", company="Paystack", start_date="Jan 2022", is_current=True,
                   highlights=["Cut costs by 5%"]),
    ]})
    cv = TailoredCV(full_name="Ada Obi", experience=profile.experience)
    warnings = " | ".join(tailor_mod.rule_warnings(cv, profile))
    assert "'Responsible for testing' starts with 'Responsible for'" in warnings
    assert "mixed formats" in warnings and "reverse chronological" in warnings
    assert "1 bullet(s) have no measurable result" in warnings
    long_cv = TailoredCV(full_name="Ada", experience=[profile.experience[1].model_copy(
        update={"highlights": ["Built a thing " * 25] * 60})])
    assert "the CV rules allow at most 2" in " ".join(tailor_mod.rule_warnings(long_cv, profile))


def test_spelled_numbers_in_source_allow_numerals():
    assert tailor_mod.unsupported_numbers("Led 5 engineers", "worked with five engineers") == set()
    assert tailor_mod.unsupported_numbers("Led five engineers", "worked with engineers") == set()  # words ignored
    assert tailor_mod.unsupported_numbers("Led 6 engineers", "worked with five engineers") == {"6"}


def test_render_follows_section_order():
    cv = TailoredCV(full_name="Ada Obi", skills=["Python"], education=PROFILE.education,
                    experience=PROFILE.experience, section_order=["education", "experience"])
    text = [p.text for p in docx.Document(io.BytesIO(render_docx(cv))).paragraphs]
    assert text.index("Education") < text.index("Experience") < text.index("Skills")
    from app.tailoring.render import render_pdf, render_tex
    import pymupdf
    pdf_text = pymupdf.open("pdf", render_pdf(cv))[0].get_text()
    assert pdf_text.index("DUCATION") < pdf_text.index("XPERIENCE") < pdf_text.index("KILLS")
    tex = render_tex(cv)
    assert tex.index(r"\section{Education}") < tex.index(r"\section{Experience}") and r"\end{document}" in tex


# ---------- small additions, tense and voice ----------

def test_a_listed_addition_sinks_a_claim_even_if_the_checker_says_supported():
    from app.tailoring.models import ClaimVerdict
    assert ClaimVerdict(claim_id="a", supported=True).objection is None
    assert "by phone" in ClaimVerdict(claim_id="a", supported=True, additions=["by phone"]).objection
    assert ClaimVerdict(claim_id="a", supported=False, problem="adds a tool").objection == "adds a tool"


def test_finished_roles_are_written_in_the_past_tense():
    from app.tailoring.tailor import past_tense
    assert past_tense("Run the Instagram page") == "Ran the Instagram page"
    assert past_tense("Design and build flyers") == "Designed and built flyers"
    assert past_tense("Apply fixes") == "Applied fixes"
    for same in ("Built the API", "Customer calls handled", "Cut costs", "Designed and built flyers", ""):
        assert past_tense(same) == same


def test_cover_letters_must_speak_as_i():
    from app.cover_letters.writer import voice_problem
    for bad in ("Ada Obi applies for the role.", "Application is submitted for the role.", "Technical experience includes SQL.", "The candidate knows SQL."):
        assert voice_problem(bad, "Ada Obi")
    for good in ("I am Ada Obi, and I write SQL.", "My experience includes SQL.", "At Kudi, I built an API.", "Your experience page drew me in."):
        assert not voice_problem(good, "Ada Obi")


def test_the_letter_writer_isn_t_given_the_bullet_rules():
    from app.cover_letters.writer import LETTER_SECTIONS, letter_rules
    rules = letter_rules()
    assert all(f"## {name}" in rules for name in LETTER_SECTIONS) and "personal pronouns" not in rules
