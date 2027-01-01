"""Using Scout before adding a CV."""
import json

import pytest

from app.jobs.models import Job
from app.profile.models import CVProfile
from tests.conftest import FAKE_PROFILE
from tests.test_discovery import CV_TEXT, TXT, finish, scout  # noqa: F401  (scout is a fixture)


@pytest.fixture
def new(scout):  # noqa: F811
    """Someone who has just signed up: their only profile is the empty one."""
    client, pid, _ = scout
    client.delete(f"/profiles/{pid}")
    return client, client.post("/profiles/start").json()["id"]


def test_everyone_starts_with_one_empty_profile_in_their_name(new):
    client, pid = new
    assert client.post("/profiles/start").json()["id"] == pid and len(client.get("/profiles").json()) == 1
    p = client.get(f"/profiles/{pid}").json()
    assert (p["source_type"], p["profile"]["full_name"], p["profile"]["email"]) == ("none", "Ada Obi", "ada@example.com")
    for path in ("tracker", "matches", "outreach", "company-lists", "tailored-cvs", "activity", "export", "resume", "siwes-letter"):
        assert client.get(f"/profiles/{pid}/{path}").status_code == 200, path


def test_searching_adding_and_saving_jobs_work_without_a_cv(new, monkeypatch):
    client, pid = new
    assert client.post(f"/profiles/{pid}/discovery").status_code == 400  # it has to know what to look for
    client.put(f"/profiles/{pid}/preferences", json={"target_roles": ["Data Analyst"], "locations": ["Lagos"]})
    assert client.post(f"/profiles/{pid}/discovery").status_code == 202
    run = finish(client, pid)
    assert run["status"] == "done" and run["result"]["web_jobs"] == 1 and run["result"]["matches"] == 0
    [job] = client.get("/jobs").json()

    async def posting(text, url):
        return Job(source="added by you", external_id="x", title="Analyst", company="Zeta", url="", description=text)
    monkeypatch.setattr("app.discovery.router.parse_posting", posting)
    added = client.post(f"/profiles/{pid}/jobs", json={"text": "Zeta is hiring a Data Analyst in Lagos. " * 10})
    assert added.status_code == 201, added.text
    assert client.get(f"/profiles/{pid}/matches").json() == []  # nothing is scored against nothing
    assert client.put(f"/profiles/{pid}/jobs/{job['id']}/decision", json={"decision": "saved"}).status_code == 204
    assert any(r["saved"] for r in client.get(f"/profiles/{pid}/tracker").json()["rows"])


def test_what_needs_a_cv_says_so(new):
    client, pid = new
    for path, body in (("matches", {}), ("tailored-cvs", {"job_id": 1}), ("cover-letters", {"job_id": 1}), ("outreach", {"job_id": 1}),
                       ("direct-emails", {"to": "hr@zeta.com", "company": "Zeta", "role": "Analyst"}), ("company-lists", {})):
        res = client.post(f"/profiles/{pid}/{path}", json=body)
        assert res.status_code == 409 and res.headers["x-scout-needs"] == "cv" and "Add your CV" in res.json()["detail"], path
    assert client.get(f"/profiles/{pid}/cv/pdf").status_code == 409
    assert client.post(f"/profiles/{pid}/confirm").status_code == 400


def test_the_first_cv_fills_in_the_same_profile(new):
    client, pid = new
    client.put(f"/profiles/{pid}/preferences", json={"journey": "I ran a shop."})
    made = client.post("/profiles", content=CV_TEXT, headers=TXT).json()
    assert made["id"] == pid and made["source_type"] == "txt" and made["profile"]["skills"]
    assert made["preferences"]["journey"] == "I ran a shop." and made["confirmed_at"] is None
    res = client.post(f"/profiles/{pid}/discovery")
    assert res.status_code == 409 and "x-scout-needs" not in res.headers  # there is one now, so it must be checked first
    assert client.post("/profiles", content=CV_TEXT, headers=TXT).json()["id"] != pid  # later ones are separate, as before


def test_details_can_be_typed_in_instead(new):
    client, pid = new
    assert client.put(f"/profiles/{pid}/profile", json=CVProfile(full_name="Ada Obi").model_dump()).status_code == 400
    res = client.put(f"/profiles/{pid}/profile", json=json.loads(FAKE_PROFILE.model_dump_json()))
    assert res.json()["source_type"] == "typed"
    assert client.post(f"/profiles/{pid}/confirm").json()["confirmed_at"]
    assert client.get(f"/profiles/{pid}/cv/docx").status_code == 200
