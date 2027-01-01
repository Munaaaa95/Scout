"""Keeps an encrypted copy of each daily backup in a Backblaze B2 bucket, for when this computer is lost.

Backups are encrypted here with Scout's own key (app/vault.py) before they leave, so Backblaze can't read them.
Without that key nobody can, including you: keep a copy of it somewhere else.
API: https://www.backblaze.com/apidocs
"""

import hashlib
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx2

from app import vault

log = logging.getLogger(__name__)
AUTHORIZE = "https://api.backblazeb2.com/b2api/v4/b2_authorize_account"
KEEP = 30
LATE = timedelta(hours=36)  # a short break in the internet isn't worth a warning; a missed day is
NAME = re.compile(r"scout-\d{4}-\d\d-\d\d\.db\.enc")
transport: httpx2.BaseTransport | None = None  # tests put a pretend Backblaze here


class CloudError(RuntimeError):
    """With a reason fit to show."""


def on() -> bool:
    return bool(_key()[0] and _key()[1])


def _key() -> tuple[str, str]:
    return os.getenv("B2_KEY_ID", "").strip(), os.getenv("B2_APPLICATION_KEY", "").strip()


class Bucket:
    """The one bucket the application key is limited to."""

    def __enter__(self):
        self.http = httpx2.Client(timeout=120, transport=transport)
        try:
            found = self._call("GET", AUTHORIZE, auth=_key())["apiInfo"]["storageApi"]
            buckets = found["allowed"].get("buckets") or []
            if len(buckets) != 1:
                raise CloudError("The Backblaze key must be limited to one bucket. Make a new application key and choose your backup bucket for it.")
            self.id, self.api, self.files = buckets[0]["id"], found["apiUrl"], found["downloadUrl"]
        except BaseException:
            self.http.close()
            raise
        return self

    def __exit__(self, *_):
        self.http.close()

    token = ""

    def _send(self, method: str, url: str, **kwargs) -> httpx2.Response:
        if "auth" not in kwargs:
            kwargs["headers"] = {"Authorization": self.token} | kwargs.get("headers", {})
        try:
            r = self.http.request(method, url, **kwargs)
        except httpx2.HTTPError as exc:
            raise CloudError(f"Scout couldn't reach Backblaze ({type(exc).__name__}).") from exc
        if r.status_code < 400:
            return r
        try:
            code, message = r.json().get("code"), r.json().get("message")
        except ValueError:
            code, message = None, None
        if "auth" in kwargs and r.status_code == 401:
            raise CloudError("Backblaze refused the key. Check B2_KEY_ID and B2_APPLICATION_KEY in .env, then restart Scout.")
        if code == "unauthorized":
            raise CloudError("The Backblaze key isn't allowed to do that. It needs Read and Write access to the bucket.")
        raise CloudError(f"Backblaze said no: {message or code or r.status_code}")

    def _call(self, method: str, url: str, **kwargs) -> dict:
        data = self._send(method, url, **kwargs).json()
        if "auth" in kwargs:
            self.token = data["authorizationToken"]
        return data

    def backups(self) -> dict[str, str]:
        """{name: file id}, newest first."""
        found, start = {}, None
        while True:
            page = self._call("GET", f"{self.api}/b2api/v4/b2_list_file_names",
                              params={"bucketId": self.id, "prefix": "scout-", "maxFileCount": 1000} | ({"startFileName": start} if start else {}))
            found |= {f["fileName"]: f["fileId"] for f in page["files"] if NAME.fullmatch(f["fileName"])}
            if not (start := page.get("nextFileName")):
                return dict(sorted(found.items(), reverse=True))

    def upload(self, name: str, data: bytes) -> None:
        for attempt in (1, 2, 3):
            try:  # an upload address can be busy or expire, and then Backblaze wants a new one asked for
                to = self._call("GET", f"{self.api}/b2api/v4/b2_get_upload_url", params={"bucketId": self.id})
                self._send("POST", to["uploadUrl"], content=data, headers={
                    "Authorization": to["authorizationToken"], "X-Bz-File-Name": name, "Content-Type": "application/octet-stream",
                    "X-Bz-Content-Sha1": hashlib.sha1(data).hexdigest()})  # Backblaze checks it arrived whole
                return
            except CloudError:
                if attempt == 3:
                    raise

    def download(self, file_id: str) -> bytes:
        return self._send("GET", f"{self.files}/b2api/v4/b2_download_file_by_id", params={"fileId": file_id}).content

    def delete(self, name: str, file_id: str) -> None:
        self._call("POST", f"{self.api}/b2api/v4/b2_delete_file_version", json={"fileName": name, "fileId": file_id})


# ---------- sending each day's backup ----------

def _state_file(folder: Path) -> Path:
    return folder / "cloud.json"


def _state(folder: Path) -> dict:
    try:
        return json.loads(_state_file(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _remember(folder: Path, **changes) -> None:
    _state_file(folder).write_text(json.dumps(_state(folder) | changes), encoding="utf-8")


def send_newest(folder: Path) -> str | None:
    """Put the newest local backup in the bucket, unless it's there. Returns its name there if it was sent."""
    local = sorted(folder.glob("scout-????-??-??.db"))
    if not on() or not local or _state(folder).get("last") == local[-1].name:
        return None
    name, now = f"{local[-1].name}.enc", datetime.now(timezone.utc).isoformat()
    _remember(folder, since=_state(folder).get("since") or now)
    try:
        with Bucket() as bucket:
            there = bucket.backups()
            if sent := name not in there:
                bucket.upload(name, vault.encrypt_bytes(local[-1].read_bytes()))
                there = bucket.backups()
                if name not in there:
                    raise CloudError("The backup was sent, but Backblaze doesn't list it.")
            _remember(folder, last=local[-1].name, at=now, error=None)
            try:
                for old in list(there)[KEEP:]:
                    bucket.delete(old, there[old])
            except CloudError:  # today's is safe, which is what matters
                log.exception("Couldn't remove old backups from Backblaze")
    except CloudError as exc:
        _remember(folder, error=str(exc))
        raise
    return name if sent else None


def status(folder: Path) -> dict:
    """For Scout's owner. `problem` is set once a day has been missed."""
    s, problem = _state(folder), None
    if on() and (since := s.get("at") or s.get("since")):
        if datetime.now(timezone.utc) - datetime.fromisoformat(since) > LATE:
            problem = s.get("error") or "No backup has reached Backblaze for over a day."
    return {"on": on(), "last": s.get("at"), "error": s.get("error") if on() else None, "problem": problem}


def fetch(day: str | None = None) -> tuple[str, bytes]:
    """(name, the database) from the bucket: the newest, or the one from `day` (2027-01-31)."""
    with Bucket() as bucket:
        there = bucket.backups()
        name = f"scout-{day}.db.enc" if day else next(iter(there), None)
        if name not in there:
            have = ", ".join(n[6:16] for n in there) or "none"
            raise CloudError(f"There's no backup {f'from {day} ' if day else ''}in the bucket. There: {have}.")
        try:
            return name.removesuffix(".enc"), vault.decrypt_bytes(bucket.download(there[name]))
        except vault.CantDecrypt as exc:
            raise CloudError(f"That backup can't be unlocked with the key in {vault.key_path()}. Put back the key Scout had when it was made.") from exc
