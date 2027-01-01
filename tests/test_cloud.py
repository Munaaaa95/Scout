"""Encrypted backups in Backblaze, with a pretend Backblaze."""
import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone

import httpx2
import pytest

from app import backup, cli, cloud, vault
from tests.test_accounts import bob  # noqa: F401  (a fixture)
from tests.test_backup import invites, path  # noqa: F401  (path is a fixture)


class Backblaze:
    def __init__(self):
        self.files, self.down, self.busy, self.buckets, self.calls = {}, False, 0, [{"id": "b1", "name": None}], []

    def __call__(self, req):
        call = req.url.path.split("/")[3]
        self.calls.append(call)
        no = lambda status, code: httpx2.Response(status, json={"status": status, "code": code, "message": code})
        if self.down:
            raise httpx2.ConnectError("no internet")
        if call == "b2_authorize_account":
            if req.headers["authorization"] != httpx2.BasicAuth("id", "secret")._auth_header:
                return no(401, "unauthorized")
            return httpx2.Response(200, json={"authorizationToken": "account", "apiInfo": {"storageApi": {
                "apiUrl": "https://api.test", "downloadUrl": "https://files.test", "allowed": {"buckets": self.buckets}}}})
        assert req.headers["authorization"] == ("upload" if call == "b2_upload_file" else "account")
        if call == "b2_list_file_names":  # two to a page, to check every page is read
            names = sorted(n for n in self.files if n >= req.url.params.get("startFileName", ""))
            return httpx2.Response(200, json={"files": [{"fileName": n, "fileId": "id-" + n} for n in names[:2]], "nextFileName": names[2] if len(names) > 2 else None})
        if call == "b2_get_upload_url":
            return httpx2.Response(200, json={"uploadUrl": "https://pod.test/b2api/v4/b2_upload_file/b1/x", "authorizationToken": "upload"})
        if call == "b2_upload_file":
            if self.busy:
                self.busy -= 1
                return no(503, "service_unavailable")
            assert hashlib.sha1(req.content).hexdigest() == req.headers["x-bz-content-sha1"]
            self.files[req.headers["x-bz-file-name"]] = req.content
            return httpx2.Response(200, json={})
        if call == "b2_download_file_by_id":
            return httpx2.Response(200, content=self.files[req.url.params["fileId"][3:]])
        assert call == "b2_delete_file_version"
        del self.files[json.loads(req.content)["fileName"]]
        return httpx2.Response(200, json={})


@pytest.fixture
def b2(monkeypatch):
    there = Backblaze()
    monkeypatch.setattr(cloud, "transport", httpx2.MockTransport(there))
    monkeypatch.setenv("B2_KEY_ID", "id")
    monkeypatch.setenv("B2_APPLICATION_KEY", "secret")
    return there


def test_each_backup_is_sent_once_encrypted_and_a_month_is_kept(path, b2):  # noqa: F811
    folder = backup.folder(path)
    for n in range(33):
        backup.make(path, date(2027, 1, 1) + timedelta(days=n))
        assert cloud.send_newest(folder)
    b2.files["my-own-file.txt"] = b"x"
    calls = len(b2.calls)
    assert cloud.send_newest(folder) is None and len(b2.calls) == calls  # nothing new, so nothing asked
    ours = sorted(n for n in b2.files if n.startswith("scout-"))
    assert len(ours) == 30 and ours[-1] == "scout-2027-02-02.db.enc" and "my-own-file.txt" in b2.files
    assert all(b"SQLite" not in data and b"a@b.com" not in data for data in b2.files.values())
    assert cloud.status(folder)["last"] and not cloud.status(folder)["problem"]


def test_a_busy_backblaze_is_tried_again(path, b2):  # noqa: F811
    backup.make(path)
    b2.busy = 2
    assert cloud.send_newest(backup.folder(path)) in b2.files


def test_failures_are_kept_to_show_and_warn_only_after_a_missed_day(path, b2, monkeypatch):  # noqa: F811
    folder = backup.folder(path)
    backup.make(path, date(2027, 1, 1))
    b2.down = True
    with pytest.raises(cloud.CloudError):
        cloud.send_newest(folder)
    s = cloud.status(folder)
    assert "couldn't reach" in s["error"] and s["problem"] is None
    cloud._remember(folder, since=(datetime.now(timezone.utc) - timedelta(days=2)).isoformat())
    assert "couldn't reach" in cloud.status(folder)["problem"]
    b2.down = False
    assert cloud.send_newest(folder)
    assert cloud.status(folder)["error"] is None and cloud.status(folder)["problem"] is None
    monkeypatch.setenv("B2_APPLICATION_KEY", "wrong")
    backup.make(path, date(2027, 1, 2))
    with pytest.raises(cloud.CloudError, match="refused the key"):
        cloud.send_newest(folder)


def test_a_key_for_every_bucket_is_refused(path, b2):  # noqa: F811
    backup.make(path)
    b2.buckets = None
    with pytest.raises(cloud.CloudError, match="limited to one bucket"):
        cloud.send_newest(backup.folder(path))


def test_back_up_and_restore_from_the_command_line(path, b2, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setenv("SCOUT_DB_PATH", str(path))
    assert cli.main(["backup"]) == 0 and len(b2.files) == 1
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO invites VALUES ('later@b.com', 't')")
    conn.close()
    assert cli.main(["restore"]) == 0  # the database in use is left alone
    assert len(invites(path)) == 2 and "hasn't been changed" in capsys.readouterr().out
    [beside] = backup.folder(path).glob("restored-*.db")
    assert invites(beside) == ["a@b.com"]
    for f in path.parent.glob("scout.db*"):  # a new computer
        f.unlink()
    assert cli.main(["restore", "--day", "2020-01-01"]) == 1 and not path.exists()
    assert cli.main(["restore"]) == 0 and invites(path) == ["a@b.com"]


def test_without_the_key_a_backup_stays_shut(path, b2, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setenv("SCOUT_DB_PATH", str(path))
    cli.main(["backup"])
    vault.key_path().unlink()
    assert cli.main(["restore"]) == 1 and "can't be unlocked" in capsys.readouterr().err
    assert not vault.key_path().exists() and not list(backup.folder(path).glob("restored-*"))


def test_only_the_owner_is_told(client, bob, b2, tmp_path):  # noqa: F811
    folder = tmp_path / "backups"
    folder.mkdir(exist_ok=True)
    cloud._remember(folder, since="2026-01-01T00:00:00+00:00", at=None, error="Broken.")
    assert client.get("/status").json()["backup_problem"] == "Broken." and bob.get("/status").json()["backup_problem"] is None
    assert client.get("/owner").json()["cloud_backup"]["on"] is True and bob.get("/owner").status_code == 403
