import asyncio
import base64
import email

import httpx2
import pytest

from app import who
from app import llm
from app.outreach import gmail
from app.portfolio import extract, sources
from app.portfolio.sources import FetchError, SourceDoc, split_links


def test_split_links():
    user, sites = split_links([
        "github.com/adaobi", "https://www.linkedin.com/in/ada", "adaobi.dev", "https://github.com/other",
        "https://x.com/ada", "notalink",
    ])
    assert user == "adaobi"
    assert sites == ["https://adaobi.dev"]


def test_private_addresses_refused(monkeypatch):
    def fake_resolve(host, *a, **k):
        return [(None, None, None, None, ({"internal.test": "192.168.1.5", "public.test": "93.184.216.34"}[host], 0))]
    monkeypatch.setattr(sources.socket, "getaddrinfo", fake_resolve)
    with pytest.raises(FetchError):
        sources._check_public("http://internal.test/admin")
    with pytest.raises(FetchError):
        sources._check_public("file:///etc/passwd")
    sources._check_public("https://public.test/")  # no error


GITHUB_ROUTES = {
    "/users/ada/repos": [
        {"name": "payments-recon", "description": "Reconciles payments", "fork": False, "archived": False,
         "stargazers_count": 5, "pushed_at": "2026-12-01", "html_url": "https://github.com/ada/payments-recon",
         "topics": ["fintech"], "homepage": None},
        {"name": "forked-lib", "fork": True, "html_url": "https://github.com/ada/forked-lib"},
    ],
    "/repos/ada/payments-recon/languages": {"Python": 1000, "Dockerfile": 20},
    "/repos/ada/payments-recon/readme": "# payments-recon\nA FastAPI service that matches 10k settlements a night.",
}


def gh_handler(request: httpx2.Request) -> httpx2.Response:
    path = request.url.path
    if path not in GITHUB_ROUTES:
        return httpx2.Response(404)
    body = GITHUB_ROUTES[path]
    return httpx2.Response(200, text=body) if isinstance(body, str) else httpx2.Response(200, json=body)


def test_fetch_github_skips_forks_and_reads_readme():
    async def go():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(gh_handler)) as c:
            return await sources.fetch_github(c, "ada", token=None)
    docs = asyncio.run(go())
    assert [d.id for d in docs] == ["gh:payments-recon"]
    assert "Languages: Python, Dockerfile" in docs[0].text and "10k settlements" in docs[0].text


def test_github_rate_limit_message():
    def limited(request):
        return httpx2.Response(403, headers={"x-ratelimit-remaining": "0"})
    async def go():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(limited)) as c:
            return await sources.fetch_github(c, "ada", token=None)
    with pytest.raises(FetchError, match="GITHUB_TOKEN"):
        asyncio.run(go())


SITE = {
    "https://ada.dev/": ("<html><nav>Menu</nav><h1>Ada</h1><p>I build payment systems.</p>"
                         "<a href='/projects'>Projects</a><a href='https://other.com/projects'>x</a>"
                         "<script>evil()</script></html>"),
    "https://ada.dev/projects": "<html><h2>Ledgerly</h2><p>A double-entry ledger in Go.</p></html>",
}


def site_handler(request: httpx2.Request) -> httpx2.Response:
    url = str(request.url)
    if url == "https://ada.dev/old":
        return httpx2.Response(301, headers={"location": "http://10.0.0.1/"})
    if url in SITE:
        return httpx2.Response(200, text=SITE[url], headers={"content-type": "text/html"})
    return httpx2.Response(404)


def test_fetch_site_reads_project_pages_and_checks_redirects(monkeypatch):
    def fake_check(url):
        if "10.0.0.1" in url:
            raise FetchError("private")
    monkeypatch.setattr(sources, "_check_public", fake_check)

    async def go(url):
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(site_handler)) as c:
            return await sources.fetch_site(c, url, 0)
    docs = asyncio.run(go("https://ada.dev/"))
    assert [d.id for d in docs] == ["web:0", "web:0.1"]
    assert "I build payment systems." in docs[0].text
    assert "Menu" not in docs[0].text and "evil" not in docs[0].text
    assert "double-entry ledger in Go" in docs[1].text
    with pytest.raises(FetchError):
        asyncio.run(go("https://ada.dev/old"))  # redirect to a private address is refused


def test_extract_keeps_evidence_and_drops_unmentioned_tech(monkeypatch):
    docs = [SourceDoc(id="gh:recon", kind="github_repo", url="https://github.com/ada/recon",
                      text="Repository: recon\nLanguages: Python\nA FastAPI service.")]

    async def fake_extract(*, system, user_content, schema):
        return schema(items=[
            schema.model_fields["items"].annotation.__args__[0](
                name="recon", source_ids=["gh:recon"], description="Payment reconciliation API",
                technologies=["Python", "FastAPI", "Kubernetes"], highlights=[]),
            schema.model_fields["items"].annotation.__args__[0](
                name="ghost", source_ids=["gh:missing"], technologies=[]),
        ])
    monkeypatch.setattr(llm, "extract", fake_extract)
    items = asyncio.run(extract.extract_items(docs))
    assert [i.name for i in items] == ["recon"]
    assert items[0].technologies == ["Python", "FastAPI"]  # Kubernetes isn't in the source
    assert "A FastAPI service." in items[0].evidence and items[0].url == "https://github.com/ada/recon"


def test_portfolio_api_needs_a_source(client, pdf_bytes):
    pid = client.post("/profiles", content=pdf_bytes, headers={"Content-Type": "application/pdf"}).json()["id"]
    # The stub CV profile has no links, so with none passed there's nothing to read.
    assert client.post(f"/profiles/{pid}/portfolio", json={}).status_code == 400
    item = {"name": "recon", "kind": "github_repo", "url": "https://github.com/ada/recon", "technologies": ["Go"]}
    res = client.put(f"/profiles/{pid}/portfolio", json=[item])
    assert res.status_code == 200 and res.json()["portfolio"][0]["name"] == "recon"
    assert client.get(f"/profiles/{pid}").json()["portfolio"][0]["technologies"] == ["Go"]


# ---------- Gmail ----------

def test_gmail_message_and_status(tmp_path, monkeypatch):
    raw = gmail.build_message(to="hr@acme.com", subject="Hello", body="Hi there",
                              attachments=[("Ada CV.docx", b"PK\x03\x04data", "application/octet-stream")])
    msg = email.message_from_bytes(base64.urlsafe_b64decode(raw))
    assert msg["To"] == "hr@acme.com" and msg["Subject"] == "Hello"
    parts = [p.get_filename() for p in msg.walk() if p.get_filename()]
    assert parts == ["Ada CV.docx"]

    monkeypatch.setenv("GMAIL_TOKEN_FILE", str(tmp_path / "none.json"))
    assert gmail.status()["connected"] is False


# ---------- Gmail web sign-in ----------

import json
from urllib.parse import parse_qs, urlparse

WEB_CLIENT = {"web": {
    "client_id": "123.apps.googleusercontent.com", "client_secret": "shh",
    "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token",
    "redirect_uris": ["http://localhost:8000/gmail/oauth/callback"],
}}


@pytest.fixture
def gmail_files(tmp_path, monkeypatch):
    secret = tmp_path / "client.json"
    secret.write_text(json.dumps(WEB_CLIENT))
    monkeypatch.setenv("GMAIL_CLIENT_SECRET_FILE", str(secret))
    monkeypatch.setenv("GMAIL_TOKEN_FILE", str(tmp_path / "token.json"))
    return secret


def test_connect_redirects_to_google_with_pkce(client, gmail_files):
    res = client.get("/gmail/connect", follow_redirects=False)
    assert res.status_code == 307
    url = urlparse(res.headers["location"])
    q = parse_qs(url.query)
    assert url.netloc == "accounts.google.com"
    assert q["redirect_uri"] == ["http://localhost:8000/gmail/oauth/callback"]
    assert q["scope"] == ["https://www.googleapis.com/auth/gmail.compose"]
    assert q["access_type"] == ["offline"] and q["code_challenge_method"] == ["S256"]
    assert q["state"][0] in gmail._pending


def test_callback_rejects_unknown_state_and_denial(client, gmail_files):
    assert "expired" in client.get("/gmail/oauth/callback?state=nope&code=x").text
    denied = client.get("/gmail/oauth/callback?error=access_denied")
    assert denied.status_code == 400 and "declined" in denied.text


def test_desktop_client_file_rejected(client, gmail_files):
    gmail_files.write_text(json.dumps({"installed": WEB_CLIENT["web"]}))
    res = client.get("/gmail/connect", follow_redirects=False)
    assert res.status_code == 500 and "Web application" in res.text


def test_callback_completes_sign_in(client, gmail_files, monkeypatch):
    start = client.get("/gmail/connect", follow_redirects=False)
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
    verifier = gmail._pending[state][0]
    used = {}

    class FakeCreds:
        refresh_token = "r"
        def to_json(self):
            return '{"token": "t", "refresh_token": "r"}'

    class FakeFlow:
        credentials = FakeCreds()
        def fetch_token(self, code):
            used["code"] = code

    def fake_flow(**kwargs):
        used.update(kwargs)
        return FakeFlow()

    monkeypatch.setattr(gmail, "_flow", fake_flow)
    monkeypatch.setattr(gmail, "profile_email", lambda: "ada@gmail.com")
    res = client.get(f"/gmail/oauth/callback?state={state}&code=abc")
    assert res.status_code == 200 and "ada@gmail.com" in res.text
    assert used["code"] == "abc" and used["code_verifier"] == verifier and used["state"] == state
    with who.acting_as(client.user_id):
        assert gmail.token_path().exists()
    # The same link can't be replayed.
    assert client.get(f"/gmail/oauth/callback?state={state}&code=abc").status_code == 400
