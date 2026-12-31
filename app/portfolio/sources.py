"""Fetch raw material from GitHub and personal websites.

Each fetched thing becomes a SourceDoc: an id, a URL and plain text. Gemini
later turns these into portfolio items, and the text is kept as evidence.
"""

import asyncio
import ipaddress
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx2
import lxml.html

MAX_REPOS = 8
README_CHARS = 4000
PAGE_CHARS = 6000
MAX_EXTRA_PAGES = 4
MAX_REDIRECTS = 5
GITHUB_API = "https://api.github.com"


@dataclass
class SourceDoc:
    id: str
    kind: str  # "github_repo" or "website"
    url: str
    text: str


class FetchError(RuntimeError):
    pass


# ---------- link detection ----------

GITHUB_USER = re.compile(r"(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9-]{1,39})/?(?:[?#].*)?$", re.I)
SKIP_SITES = ("linkedin.com", "twitter.com", "x.com", "facebook.com", "instagram.com", "github.com", "medium.com")


def split_links(links: list[str]) -> tuple[str | None, list[str]]:
    """From CV links, pick the GitHub username and the personal sites worth reading."""
    username, sites = None, []
    for link in links:
        link = link.strip()
        m = GITHUB_USER.match(link)
        if m and not username:
            username = m.group(1)
            continue
        url = link if re.match(r"https?://", link, re.I) else f"https://{link}"
        host = (urlparse(url).hostname or "").lower()
        if host and "." in host and not any(host == s or host.endswith("." + s) for s in SKIP_SITES):
            sites.append(url)
    return username, sites


# ---------- GitHub ----------

def _gh_headers(token: str | None) -> dict:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


async def _gh_get(client: httpx2.AsyncClient, path: str, token: str | None, **kwargs) -> httpx2.Response:
    r = await client.get(f"{GITHUB_API}{path}", headers={**_gh_headers(token), **kwargs.pop("headers", {})}, **kwargs)
    if r.status_code == 403 and r.headers.get("x-ratelimit-remaining") == "0":
        raise FetchError("GitHub's hourly limit for anonymous requests is used up; set GITHUB_TOKEN in .env.")
    if r.status_code == 404:
        raise FetchError(f"GitHub returned 404 for {path}.")
    r.raise_for_status()
    return r


async def fetch_github(client: httpx2.AsyncClient, username: str, token: str | None) -> list[SourceDoc]:
    repos = (await _gh_get(client, f"/users/{username}/repos", token,
                           params={"per_page": 100, "type": "owner", "sort": "pushed"})).json()
    repos = [r for r in repos if not r.get("fork") and not r.get("archived")]
    # Most starred first, then most recently active.
    repos.sort(key=lambda r: (r.get("stargazers_count", 0), r.get("pushed_at") or ""), reverse=True)
    repos = repos[:MAX_REPOS]

    async def one(repo: dict) -> SourceDoc:
        name = repo["name"]
        langs, readme = {}, ""
        try:
            langs = (await _gh_get(client, f"/repos/{username}/{name}/languages", token)).json()
        except (FetchError, httpx2.HTTPError):
            pass
        try:
            readme = (await _gh_get(client, f"/repos/{username}/{name}/readme", token,
                                    headers={"Accept": "application/vnd.github.raw"})).text
        except (FetchError, httpx2.HTTPError):
            pass
        text = "\n".join(filter(None, [
            f"Repository: {name}",
            f"Description: {repo['description']}" if repo.get("description") else "",
            f"Languages: {', '.join(langs)}" if langs else "",
            f"Topics: {', '.join(repo['topics'])}" if repo.get("topics") else "",
            f"Stars: {repo['stargazers_count']}" if repo.get("stargazers_count") else "",
            f"Live site: {repo['homepage']}" if repo.get("homepage") else "",
            "README:\n" + readme[:README_CHARS] if readme.strip() else "",
        ]))
        return SourceDoc(id=f"gh:{name}", kind="github_repo", url=repo["html_url"], text=text)

    return list(await asyncio.gather(*(one(r) for r in repos)))


# ---------- websites ----------

def _check_public(url: str) -> None:
    """Refuse URLs that point at this machine or a private network."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchError(f"Not a web address: {url}")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise FetchError(f"Can't resolve {parsed.hostname}.") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise FetchError(f"{parsed.hostname} points to a private address; only public sites are read.")


def page_text(html: str) -> tuple[str, list[str]]:
    """Visible text of a page, plus its links."""
    doc = lxml.html.fromstring(html)
    links = [a.get("href") for a in doc.iter("a") if a.get("href")]
    for bad in doc.xpath("//script|//style|//noscript|//svg|//nav|//footer"):
        bad.drop_tree()
    text = re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t\r\f\v]+", " ", doc.text_content())).strip()
    return text, links


async def _get_page(client: httpx2.AsyncClient, url: str) -> tuple[str, str, list[str]]:
    # Follow redirects by hand so every hop is checked before it's requested.
    for _ in range(MAX_REDIRECTS + 1):
        await asyncio.to_thread(_check_public, url)
        r = await client.get(url, follow_redirects=False)
        if r.is_redirect and r.headers.get("location"):
            url = urljoin(url, r.headers["location"])
            continue
        break
    else:
        raise FetchError("Too many redirects.")
    r.raise_for_status()
    final = str(r.url)
    if "html" not in r.headers.get("content-type", ""):
        raise FetchError(f"{url} isn't a web page.")
    text, links = page_text(r.text)
    return final, text, links


PROJECT_HINT = re.compile(r"project|work|portfolio|case|about|resume|cv|career|contact|join", re.I)


async def fetch_site(
    client: httpx2.AsyncClient, url: str, index: int, allowed: Callable[[str], bool] | None = None
) -> list[SourceDoc]:
    """The page itself plus up to a few same-site pages that look like project or about pages.

    `allowed`, if given, says whether a URL may be read (e.g. robots.txt); others are skipped.
    """
    if allowed and not allowed(url):
        raise FetchError(f"{url} asks automated readers not to visit it (robots.txt).")
    final, text, links = await _get_page(client, url)
    docs = [SourceDoc(id=f"web:{index}", kind="website", url=final, text=text[:PAGE_CHARS])]
    host = urlparse(final).hostname
    extra = []
    for href in links:
        full = urljoin(final, href).split("#")[0]
        if urlparse(full).hostname == host and full.rstrip("/") != final.rstrip("/") and PROJECT_HINT.search(full):
            if full not in extra and (allowed is None or allowed(full)):
                extra.append(full)
    for n, page in enumerate(extra[:MAX_EXTRA_PAGES], 1):
        try:
            p_url, p_text, _ = await _get_page(client, page)
            docs.append(SourceDoc(id=f"web:{index}.{n}", kind="website", url=p_url, text=p_text[:PAGE_CHARS]))
        except (FetchError, httpx2.HTTPError):
            continue
    return docs
