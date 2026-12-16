import asyncio
import json

import httpx2
import pytest

from app.db import connect
from app.jobs import repository
from app.jobs.service import refresh_jobs
from app.jobs.sources import build_sources

MYJOBMAG_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<item>
  <id>111</id><link>https://www.myjobmag.com/a_fields.php?id=111</link>
  <title>Backend Engineer at Kudi</title><position>Backend Engineer</position>
  <introduction>Kudi builds payments.</introduction><company>Kudi</company>
  <experience>3 - 5 years</experience>
  <description>&lt;p&gt;Build &lt;b&gt;APIs&lt;/b&gt; in Python.&lt;/p&gt;</description>
  <contract>Permanent</contract><working_hours>Full Time , Remote</working_hours>
  <salary>NGN 800,000</salary><location>Lagos</location><region>Lagos</region>
  <pubDate>Wed, 16 Dec 2026 10:19:32</pubDate>
</item>
<item><id></id><title>Broken item without id</title></item>
</channel></rss>"""

HNJ_XML = b"""<?xml version="1.0"?>
<!DOCTYPE rss [<!ENTITY xxe SYSTEM "file:///c:/windows/win.ini">]>
<rss version="2.0"><channel>
<item>
  <title>Stretch-it Concepts Limited Job Recruitment (5 Positions)</title>
  <link>https://www.hotnigerianjobs.com/hotjobs/1008454/stretchit.html</link>
  <description>Stretch-it Concepts Limited is recruiting in Lagos State: Driver, Sales Manager. &amp;xxe;</description>
  <pubDate>Tue, 15 Dec 2026 18:24:11 +0100</pubDate>
</item>
<item>
  <title>Deepwater Drilling Engineer at Scruples Resource Limited (SRL)</title>
  <link>https://www.hotnigerianjobs.com/hotjobs/1008400/deepwater.html</link>
  <description>Remote role for an experienced drilling engineer.</description>
  <pubDate>Tue, 15 Dec 2026 09:00:00 +0100</pubDate>
</item>
</channel></rss>"""

GREENHOUSE = {"jobs": [{
    "id": 4034390101, "title": "Software Engineer ", "absolute_url": "https://job-boards.greenhouse.io/moniepoint/jobs/4034390101",
    "company_name": "Moniepoint", "location": {"name": "Lagos, Nigeria"},
    "content": "&lt;p&gt;We move money.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Go&lt;/li&gt;&lt;/ul&gt;",
    "first_published": "2026-12-15T10:56:45-05:00", "updated_at": "2026-12-15T11:00:00-05:00",
}]}

LEVER = [{
    "id": "lev-1", "text": "Data Analyst", "hostedUrl": "https://jobs.lever.co/acme/lev-1",
    "categories": {"location": "Abuja", "commitment": "Full-time"}, "workplaceType": "remote",
    "descriptionPlain": "Analyse data.", "additionalPlain": "Nice office.", "createdAt": 1765843200000,
}]

ASHBY = {"jobs": [
    {"id": "ash-1", "title": "Product Designer", "jobUrl": "https://jobs.ashbyhq.com/acme/ash-1", "location": "Remote",
     "isRemote": True, "isListed": True, "employmentType": "FullTime", "descriptionPlain": "Design things.",
     "publishedAt": "2026-12-10T09:00:00Z", "shouldDisplayCompensationOnJobPostings": True,
     "compensation": {"compensationTierSummary": "$40K - $60K"}},
    {"id": "ash-2", "title": "Hidden", "jobUrl": "https://x", "isListed": False},
]}


def handler(request: httpx2.Request) -> httpx2.Response:
    url = str(request.url)
    if "myjobmag" in url:
        return httpx2.Response(200, content=MYJOBMAG_XML)
    if "hotnigerianjobs" in url:
        return httpx2.Response(200, content=HNJ_XML)
    if "greenhouse" in url:
        return httpx2.Response(200, json=GREENHOUSE)
    if "lever" in url:
        return httpx2.Response(200, json=LEVER)
    if "ashbyhq" in url and "/acme" in url:
        return httpx2.Response(200, json=ASHBY)
    return httpx2.Response(404)


def parse(source_name: str, spec: str | None = None):
    source = build_sources([source_name] if not spec else [], [spec] if spec else [])[0]
    return source.parse(handler(httpx2.Request("GET", source.url)))


def test_myjobmag():
    jobs = parse("myjobmag")
    assert len(jobs) == 1  # broken item skipped
    j = jobs[0]
    assert (j.title, j.company, j.location, j.remote) == ("Backend Engineer", "Kudi", "Lagos", True)
    assert j.salary == "NGN 800,000" and j.experience == "3 - 5 years"
    assert "Build APIs in Python." in j.description
    assert j.posted_at == "2026-12-16T10:19:32+01:00"  # no zone in feed => Lagos time


def test_hotnigerianjobs_and_xxe_blocked():
    jobs = parse("hotnigerianjobs")
    assert [j.company for j in jobs] == ["Stretch-it Concepts Limited", "Scruples Resource Limited (SRL)"]
    assert jobs[0].external_id == "1008454"
    assert jobs[0].location == "Lagos State"
    assert jobs[1].remote is True
    assert "[fonts]" not in jobs[0].description  # external entity not expanded


def test_greenhouse_lever_ashby():
    gh = parse("", "greenhouse:moniepoint")[0]
    assert gh.title == "Software Engineer" and gh.description.startswith("We move money.")
    lv = parse("", "lever:acme")[0]
    assert lv.remote is True and lv.employment_type == "Full-time" and lv.posted_at.startswith("2025-12-16")
    ash = parse("", "ashby:acme")
    assert [a.title for a in ash] == ["Product Designer"] and ash[0].salary == "$40K - $60K"


def test_bad_config_rejected():
    with pytest.raises(ValueError):
        build_sources(["jobberman"], [])
    with pytest.raises(ValueError):
        build_sources([], ["greenhouse:../../etc"])


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOUT_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("SCOUT_JOB_FEEDS", "myjobmag,hotnigerianjobs")
    monkeypatch.setenv("SCOUT_COMPANY_BOARDS", "greenhouse:moniepoint,lever:acme,ashby:missing")
    c = connect(tmp_path / "t.db")
    yield c
    c.close()


def test_refresh_dedupes_and_reports_failures(conn):
    transport = httpx2.MockTransport(handler)
    first = asyncio.run(refresh_jobs(conn, transport=transport))
    by_source = {s.source: s for s in first.sources}
    assert by_source["myjobmag"].fetched == 1 and by_source["hotnigerianjobs"].fetched == 2
    assert by_source["ashby:missing"].error and "404" in by_source["ashby:missing"].error
    assert first.new == 5 and first.updated == 0

    second = asyncio.run(refresh_jobs(conn, transport=transport))
    assert second.new == 0 and second.updated == 5


def test_search(conn):
    asyncio.run(refresh_jobs(conn, transport=httpx2.MockTransport(handler)))
    assert [j.title for j in repository.search(conn, q="python api")] == ["Backend Engineer"]
    assert {j.source for j in repository.search(conn, remote=True)} == {"myjobmag", "hotnigerianjobs", "lever:acme"}
    assert [j.company for j in repository.search(conn, location="abuja")] == ["acme"]
    newest_first = [j.posted_at for j in repository.search(conn)]
    assert newest_first == sorted(newest_first, reverse=True)


def test_jobs_api(client):
    assert client.get("/jobs").json() == []
    assert client.get("/jobs/999").status_code == 404
