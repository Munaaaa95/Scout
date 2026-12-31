"""Job sources. Each turns one public feed or API into a list of Job.

Only official feeds and public APIs are used. Boards that disallow automated
access (e.g. Jobberman's robots.txt blocks /job/ and /api/) are deliberately
not included.
"""

import html
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import httpx2
import lxml.html
from lxml import etree

from app.jobs.models import Job

LAGOS_TZ = timezone(timedelta(hours=1))
_SAFE_XML = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, recover=True)


# ---------- helpers ----------

def html_to_text(fragment: str | None) -> str:
    if not fragment or not fragment.strip():
        return ""
    text = lxml.html.fromstring(f"<div>{fragment}</div>").text_content()
    return re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def _clean(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def _rss_date(value: str | None) -> str | None:
    """RSS dates; Nigerian feeds sometimes omit the zone, which means Lagos time."""
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LAGOS_TZ)
    return dt.isoformat()


def _ms_date(value: int | None) -> str | None:
    return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat() if value else None


def _is_remote(*texts: str | None) -> bool | None:
    joined = " ".join(t for t in texts if t).lower()
    if not joined:
        return None
    return True if re.search(r"remote|home[- ]based|work from home|anywhere|worldwide", joined) else None


def _rss_items(content: bytes) -> list[etree._Element]:
    root = etree.fromstring(content, _SAFE_XML)
    return [] if root is None else root.findall(".//item")


def _text(item: etree._Element, tag: str) -> str | None:
    return _clean(item.findtext(tag))


def himalayas_jobs(data: dict, country: str, now: datetime) -> list[Job]:
    """Remote jobs from Himalayas' search API that people in `country` can take and that haven't expired.

    Its terms (himalayas.app/terms#api): link to the applicationLink it gives, and name Himalayas as the source.
    """
    jobs = []
    for j in data.get("jobs") or []:
        places = j.get("locationRestrictions") or []
        link, title, expires = j.get("applicationLink"), j.get("title"), j.get("expiryDate")
        if not (link and title) or (places and country not in places) or (expires and expires < now.timestamp()):
            continue
        low, high = j.get("minSalary"), j.get("maxSalary")
        pay = " - ".join(f"{x:,.0f}" for x in dict.fromkeys([low, high]) if x)
        jobs.append(Job(
            source="himalayas",
            external_id=j.get("guid") or link,
            title=title,
            url=link,
            company=_clean(j.get("companyName")),
            location=country if places else "Worldwide",
            remote=True,
            employment_type=j.get("employmentType"),
            experience=", ".join(j.get("seniority") or []) or None,
            salary=f"{j.get('currency') or ''} {pay} {j.get('salaryPeriod') or ''}".strip() if pay else None,
            description=html_to_text(j.get("description")),
            posted_at=datetime.fromtimestamp(j["pubDate"], timezone.utc).isoformat() if j.get("pubDate") else None,
        ))
    return jobs


# ---------- sources ----------

class Source:
    name: str
    url: str

    def parse(self, response: httpx2.Response) -> list[Job]:
        raise NotImplementedError

    async def fetch(self, client: httpx2.AsyncClient) -> list[Job]:
        response = await client.get(self.url)
        response.raise_for_status()
        return self.parse(response)


class MyJobMag(Source):
    """myjobmag.com aggregate feed: latest ~100 jobs with structured fields."""

    name = "myjobmag"
    url = "https://www.myjobmag.com/aggregate_feed.xml"

    def parse(self, response):
        jobs = []
        for item in _rss_items(response.content):
            job_id, link = _text(item, "id"), _text(item, "link")
            title = _text(item, "position") or _text(item, "title")
            if not (job_id and link and title):
                continue
            hours = _text(item, "working_hours")
            jobs.append(Job(
                source=self.name,
                external_id=job_id,
                title=title,
                url=link,
                company=_text(item, "company"),
                location=_text(item, "location") or _text(item, "region"),
                remote=_is_remote(hours, _text(item, "location")),
                employment_type=", ".join(filter(None, [_text(item, "contract"), hours])) or None,
                experience=_text(item, "experience"),
                salary=_text(item, "salary"),
                description="\n\n".join(filter(None, [
                    html_to_text(_text(item, "introduction")),
                    html_to_text(_text(item, "description")),
                ])),
                posted_at=_rss_date(_text(item, "pubDate")),
            ))
        return jobs


class HotNigerianJobs(Source):
    """hotnigerianjobs.com RSS. One item per employer post, which may list several roles.

    The site's robots.txt signals use=reference: keep only what the feed
    publishes and always link back to the post.
    """

    name = "hotnigerianjobs"
    url = "https://www.hotnigerianjobs.com/feed/rss.xml"

    def parse(self, response):
        jobs = []
        for item in _rss_items(response.content):
            link, title = _text(item, "link"), _text(item, "title")
            if not (link and title):
                continue
            match = re.search(r"/hotjobs/(\d+)/", link)
            description = html_to_text(_text(item, "description"))
            jobs.append(Job(
                source=self.name,
                external_id=match.group(1) if match else link,
                title=title,
                url=link,
                company=_hnj_company(title),
                location=_location_from_text(description),
                remote=_is_remote(title, description),
                description=description,
                posted_at=_rss_date(_text(item, "pubDate")),
            ))
        return jobs


def _hnj_company(title: str) -> str | None:
    """Titles are either "Company Job Recruitment (N Positions)" or "Role at Company"."""
    if " at " in title:
        return _clean(title.rsplit(" at ", 1)[1])
    # The last "Job Recruitment"/"Vacancies" marker ends the company name ("Recruitment Plus Ltd Job Recruitment").
    return _clean(re.sub(r"\s+(Job\s+)?(Recruitment|Vacanc(y|ies)|Recruiting)\b(?!.*\b(Recruitment|Vacanc)).*$", "", title, flags=re.I))


def _location_from_text(text: str) -> str | None:
    match = re.search(r"\bin ([A-Z][A-Za-z\- ]+? State|Abuja|Lagos|FCT)\b", text)
    return match.group(1) if match else None


class Greenhouse(Source):
    def __init__(self, board: str):
        self.board = board
        self.name = f"greenhouse:{board}"
        self.url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"

    def parse(self, response):
        jobs = []
        for j in response.json().get("jobs", []):
            location = _clean((j.get("location") or {}).get("name"))
            jobs.append(Job(
                source=self.name,
                external_id=str(j["id"]),
                title=j["title"].strip(),
                url=j["absolute_url"],
                company=_clean(j.get("company_name")) or self.board,
                location=location,
                remote=_is_remote(location),
                description=html_to_text(html.unescape(j.get("content") or "")),
                posted_at=j.get("first_published") or j.get("updated_at"),
            ))
        return jobs


class Lever(Source):
    def __init__(self, company: str):
        self.company = company
        self.name = f"lever:{company}"
        self.url = f"https://api.lever.co/v0/postings/{company}?mode=json"

    def parse(self, response):
        jobs = []
        for j in response.json():
            cats = j.get("categories") or {}
            workplace = j.get("workplaceType")
            jobs.append(Job(
                source=self.name,
                external_id=j["id"],
                title=j["text"].strip(),
                url=j["hostedUrl"],
                company=self.company,
                location=_clean(cats.get("location")),
                remote=True if workplace == "remote" else _is_remote(cats.get("location")),
                employment_type=_clean(cats.get("commitment")),
                description="\n\n".join(filter(None, [j.get("descriptionPlain"), j.get("additionalPlain")])).strip(),
                posted_at=_ms_date(j.get("createdAt")),
            ))
        return jobs


class Ashby(Source):
    def __init__(self, board: str):
        self.board = board
        self.name = f"ashby:{board}"
        self.url = f"https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true"

    def parse(self, response):
        jobs = []
        for j in response.json().get("jobs", []):
            if j.get("isListed") is False:
                continue
            comp = j.get("compensation") or {}
            jobs.append(Job(
                source=self.name,
                external_id=j["id"],
                title=j["title"].strip(),
                url=j.get("jobUrl") or j.get("applyUrl"),
                company=self.board,
                location=_clean(j.get("location")),
                remote=True if j.get("isRemote") else None,
                employment_type=_clean(j.get("employmentType")),
                salary=_clean(comp.get("compensationTierSummary")) if j.get("shouldDisplayCompensationOnJobPostings") else None,
                description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
                posted_at=j.get("publishedAt"),
            ))
        return jobs


FEEDS = {"myjobmag": MyJobMag, "hotnigerianjobs": HotNigerianJobs}
ATS = {"greenhouse": Greenhouse, "lever": Lever, "ashby": Ashby}


def build_sources(feeds: list[str], company_boards: list[str]) -> list[Source]:
    """feeds: names from FEEDS. company_boards: "greenhouse:moniepoint", "lever:acme", ..."""
    sources: list[Source] = []
    for name in feeds:
        if name not in FEEDS:
            raise ValueError(f"Unknown feed {name!r}; choose from {sorted(FEEDS)}.")
        sources.append(FEEDS[name]())
    for spec in company_boards:
        kind, _, board = spec.partition(":")
        if kind not in ATS or not re.fullmatch(r"[A-Za-z0-9_.-]+", board):
            raise ValueError(f"Bad company board {spec!r}; use e.g. 'greenhouse:moniepoint'.")
        sources.append(ATS[kind](board))
    return sources
