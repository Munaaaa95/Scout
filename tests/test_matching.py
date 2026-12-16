import asyncio
from datetime import datetime, timezone

import pytest

from app import llm
from app.db import connect
from app.jobs import repository as jobs_repo
from app.jobs.models import Job, JobOut
from app.matching import repository as matches_repo
from app.matching import scorer, shortlist
from app.matching.models import Assessment, AssessmentBatch, MatchRequest
from app.matching.service import run_matching
from app.profile import repository as profiles
from app.profile.models import CVProfile, Experience, Preferences

NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)
PROFILE = CVProfile(
    full_name="Ada Obi", location="Lagos, Nigeria", headline="Backend Engineer",
    skills=["Python", "FastAPI", "PostgreSQL"],
    experience=[Experience(title="Backend Engineer", company="Paystack", highlights=["Built Python services"])],
)
PREFS = Preferences(target_roles=["Backend Engineer"], locations=["Lagos"], remote=True)


def job(id=1, title="Backend Engineer", company="Acme", location="Lagos", remote=None,
        source="myjobmag", posted_at="2026-12-10T00:00:00+00:00", description="Python APIs") -> JobOut:
    return JobOut(id=id, source=source, external_id=str(id), title=title, url=f"https://x/{id}", company=company,
                  location=location, remote=remote, description=description, posted_at=posted_at,
                  first_seen="x", last_seen="x")


# ---------- filters ----------

@pytest.mark.parametrize("location, ok", [
    ("Remote, Portugal", False), ("Home based - Americas", False), ("London", False),
    ("Remote", True), ("Remote, Nigeria", True), ("Home based - Worldwide", True), ("Remote, EMEA", True),
])
def test_remote_region(location, ok):
    assert shortlist.remote_region_ok(location, ["lagos", "nigeria"]) is ok


def test_filters():
    home = shortlist.home_places(PROFILE, PREFS)
    keep = lambda j, prefs=PREFS: shortlist.passes_filters(j, prefs, 30, home, now=NOW)
    assert keep(job())
    assert not keep(job(location="Abuja"))                      # wrong city, not remote
    assert keep(job(location=None))                             # unknown location kept
    assert not keep(job(posted_at="2026-10-01T00:00:00+00:00"))  # stale feed post
    assert keep(job(source="greenhouse:acme", posted_at="2022-01-01T00:00:00+00:00"))  # open ATS role, any age
    assert keep(job(location="Home based - EMEA", remote=True))
    assert not keep(job(location="Remote, Poland", remote=True))
    assert not keep(job(remote=True, location="Remote"), Preferences(locations=["Lagos"], remote=False))


def test_keyword_prescore_prefers_title_matches():
    jobs = [job(1, "Driver", company="A", description="drive"), job(2, "Python Backend Engineer", company="B"),
            job(3, "Accountant", company="C", description="python")]
    assert [j.id for j in shortlist.keyword_prescore(jobs, PROFILE, PREFS, limit=2)] == [2, 3]


def test_diversify_caps_each_company():
    ranked = [job(i, company="Canonical") for i in range(6)] + [job(10, company="LemFi")]
    picked = shortlist.diversify(ranked, limit=5, per_company=4)
    assert [j.id for j in picked] == [0, 1, 2, 3, 10]


# ---------- scorer ----------

def test_scorer_clamps_and_drops_unknown_ids(monkeypatch):
    async def fake_extract(**kwargs):
        assert "<candidate>" in kwargs["user_content"] and '"job_id": 1' in kwargs["user_content"]
        return AssessmentBatch(assessments=[
            Assessment(job_id=1, score=140, verdict="weak", reasons=["r"], gaps=[]),
            Assessment(job_id=1, score=10, verdict="weak", reasons=["dup"], gaps=[]),
            Assessment(job_id=99, score=90, verdict="strong", reasons=["?"], gaps=[]),
            Assessment(job_id=2, score=60, verdict="strong", reasons=["r"], gaps=["g"]),
        ])
    monkeypatch.setattr(llm, "extract", fake_extract)
    out = asyncio.run(scorer.score_batch([job(1), job(2)], PROFILE, PREFS))
    assert [(a.job_id, a.score, a.verdict) for a in out] == [(1, 100, "strong"), (2, 60, "possible")]


# ---------- full run with Gemini stubbed ----------

@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOUT_DB_PATH", str(tmp_path / "m.db"))
    conn = connect(tmp_path / "m.db")
    yield conn
    conn.close()


def test_run_matching_end_to_end(db, monkeypatch):
    today = datetime.now(timezone.utc).isoformat()
    jobs_repo.upsert_many(db, [
        Job(source="myjobmag", external_id="1", title="Backend Engineer", url="https://x/1", company="Kudi",
            location="Lagos", description="Python FastAPI", posted_at=today),
        Job(source="myjobmag", external_id="2", title="Accountant", url="https://x/2", company="Firm",
            location="Lagos", description="Audit", posted_at=today),
        Job(source="myjobmag", external_id="3", title="Backend Engineer", url="https://x/3", company="Far",
            location="Kano", description="Python", posted_at=today),  # filtered out: wrong city
    ])
    p = profiles.create(db, source_type="pdf", raw_text="cv", profile=PROFILE)
    p = profiles.update(db, p.id, preferences=PREFS)

    embedded: list[int] = []

    async def fake_embed(texts, *, task_type, dims=768):
        if task_type == "RETRIEVAL_DOCUMENT":
            embedded.append(len(texts))
        # "Backend" texts point one way, everything else another.
        return [[1.0, 0.0] if "Backend" in t else [0.0, 1.0] for t in texts]

    scored_batches: list[list[int]] = []

    async def fake_score(jobs, profile, prefs):
        scored_batches.append([j.id for j in jobs])
        return [
            Assessment(job_id=j.id, score=90, verdict="strong", reasons=["r"], gaps=[]) if "Backend" in j.title
            else Assessment(job_id=j.id, score=20, verdict="weak", reasons=["r"], gaps=[])
            for j in jobs
        ]

    monkeypatch.setattr(llm, "embed", fake_embed)
    monkeypatch.setattr(scorer, "score_batch", fake_score)

    result = asyncio.run(run_matching(db, p, MatchRequest(shortlist=5)))
    assert (result.eligible, result.shortlisted, result.scored, result.failed) == (2, 2, 2, 0)
    assert embedded == [2] and scored_batches == [[1, 2]]  # most similar first

    again = asyncio.run(run_matching(db, p, MatchRequest(shortlist=5)))
    assert (again.scored, again.already_scored) == (0, 2)
    assert embedded == [2]  # embeddings came from the cache

    matches = matches_repo.list_matches(db, p.id)
    assert [(m.job.title, m.verdict) for m in matches] == [("Backend Engineer", "strong"), ("Accountant", "weak")]
    assert [m.job.title for m in matches_repo.list_matches(db, p.id, min_score=50)] == ["Backend Engineer"]


def test_matches_api(client):
    assert client.get("/profiles/nope/matches").status_code == 404
    assert client.post("/profiles/nope/matches").status_code == 404
