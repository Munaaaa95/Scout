"""SIWES and internships are shown whatever the role."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx2
import pytest

from app.db import connect
from app.discovery import search
from app.jobs import repository, student
from app.jobs.models import Job, JobOut
from app.matching.shortlist import passes_filters
from app.profile.models import Preferences

NOW = datetime.now(timezone.utc)


def out(title, description="", **k):
    return JobOut(**{"id": 1, "source": "myjobmag", "external_id": "1", "url": "", "first_seen": "", "last_seen": ""} | k, title=title, description=description)


@pytest.mark.parametrize("title, description, kind", [
    ("SIWES / I.T Student", "", "siwes"), ("Trainee", "Open to industrial training students", "siwes"), ("Data Analyst (Intern)", "", "internship"),
    ("Internal Auditor", "work with interns", None), ("IT Officer", "", None)])
def test_what_counts(title, description, kind):
    assert out(title, description).student == kind


def page(title, company, closes=None):
    data = {"@type": "JobPosting", "title": title, "hiringOrganization": {"name": company}, "datePosted": NOW.isoformat(),
            "validThrough": (closes or NOW + timedelta(days=5)).isoformat(), "jobLocation": [{"address": {"addressLocality": "Ikeja", "addressRegion": "Lagos"}}]}
    return f'<html><script type="application/ld+json">{json.dumps(data)}</script><li id="printable">Any field. <b>Send to hr@acme.ng</b></li></html>'


def site(request):
    path = request.url.path
    if path == "/robots.txt":
        return httpx2.Response(200, text="User-agent: *\nDisallow: /profile")
    if path.endswith("/internships-volunteering"):
        return httpx2.Response(200, text="".join(f'<li class="job-list-li"><h2><a href="/job/{x}">x</a></h2></li>' for x in ("siwes-acme", "closed", "known", "broken")))
    pages = {"/job/siwes-acme": page("SIWES Student", "Acme &amp; Co"), "/job/closed": page("Intern", "Old", NOW - timedelta(days=1)), "/job/known": page("Intern", "Kudi"),
             "/job/broken": "<html>no details</html>"}
    return httpx2.Response(200, text=pages[path]) if path in pages else httpx2.Response(404)


def test_internships_page_is_read_once_an_hour_without_duplicates(tmp_path, monkeypatch):
    monkeypatch.setattr(student, "_last_read", float("-inf"))
    monkeypatch.setattr("app.outreach.research._check_public", lambda url: None)
    conn = connect(tmp_path / "s.db")
    repository.upsert_many(conn, [Job(source="hotnigerianjobs", external_id="9", title="Intern", company="Kudi", url="https://x")])
    first = asyncio.run(student.refresh(conn, transport=httpx2.MockTransport(site)))
    assert first.new == 1 and first.sources[0].error is None
    [siwes] = [j for j in repository.search(conn, student=True) if j.student == "siwes"]
    assert (siwes.company, siwes.location, siwes.apply_email) == ("Acme & Co", "Ikeja, Lagos", "hr@acme.ng")
    assert asyncio.run(student.refresh(conn, transport=httpx2.MockTransport(site))).sources == []  # not asked again yet
    conn.close()


def test_old_openings_are_left_out(tmp_path):
    conn = connect(tmp_path / "s.db")
    repository.upsert_many(conn, [Job(source="myjobmag", external_id=str(d), title="Intern", url="", posted_at=(NOW - timedelta(days=d)).isoformat()) for d in (3, 90)]
                           + [Job(source="myjobmag", external_id="x", title="Accountant", url="")])
    assert [j.external_id for j in repository.search(conn, student=True)] == ["3"]
    conn.close()


def test_no_role_is_needed_and_only_student_jobs_are_scored(client, pdf_bytes):
    prefs = Preferences(job_types=["SIWES"], locations=["Lagos"])
    assert passes_filters(out("HR Intern", location="Lagos"), prefs, 30) and not passes_filters(out("Senior Engineer", location="Lagos"), prefs, 30)
    assert passes_filters(out("Intern", location="All"), prefs, 30)
    pid = client.post("/profiles", content=pdf_bytes, headers={"Content-Type": "application/pdf"}).json()["id"]
    profile = client.get(f"/profiles/{pid}").json()
    from app.profile.models import ProfileOut
    p = ProfileOut.model_validate(profile | {"preferences": prefs.model_dump(), "profile": profile["profile"] | {"experience": [], "headline": None}})
    labels = [label for label, _ in search.plan(p)]
    assert labels == ["SIWES and internships in Lagos", "Companies to contact in Lagos"]
    p.preferences.job_types = ["Full-time jobs"]
    with pytest.raises(search.NothingToSearch):
        search.plan(p)
