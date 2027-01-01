import json
from datetime import datetime, timedelta

import pytest
from google.oauth2.credentials import Credentials

from app import vault, who
from app.outreach import gmail

SIGN_IN = {"token": "access-abc", "refresh_token": "refresh-xyz", "client_id": "c", "client_secret": "s",
           "token_uri": "https://oauth2.googleapis.com/token", "expiry": "2099-01-01T00:00:00Z"}


def plain(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(SIGN_IN))
    return path


def test_a_saved_sign_in_is_unreadable_on_disk_and_still_works():
    with who.acting_as("ada"):
        gmail._save(Credentials.from_authorized_user_info(SIGN_IN, gmail.SCOPES))
        saved = gmail.token_path().read_bytes()
        assert b"refresh" not in saved and b"access-abc" not in saved
        creds = gmail.credentials()
    assert (creds.token, creds.refresh_token) == ("access-abc", "refresh-xyz")
    assert vault.key_path().parent != gmail.token_path().parent


def test_starting_encrypts_older_sign_ins_once():
    with who.acting_as(""):
        old = plain(gmail.token_path())
    with who.acting_as("ada"):
        mine = plain(gmail.token_path())
        assert gmail.credentials().refresh_token == "refresh-xyz"  # usable before it's encrypted, too
        gmail.encrypt_saved()
        first = mine.read_bytes()
        assert b"refresh" not in first + old.read_bytes()
        gmail.encrypt_saved()
        assert mine.read_bytes() == first and gmail.credentials().refresh_token == "refresh-xyz"
    assert not list(mine.parent.glob("*.part"))


def test_scout_encrypts_them_when_it_starts(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setenv("SCOUT_DB_PATH", str(tmp_path / "scout.db"))
    with who.acting_as("ada"):
        mine = plain(gmail.token_path())
    with TestClient(app):
        assert b"refresh" not in mine.read_bytes()


def test_a_refreshed_sign_in_is_saved_encrypted(monkeypatch):
    def refresh(self, request):
        self.token, self.expiry = "access-new", datetime(2099, 1, 1)

    monkeypatch.setattr(Credentials, "refresh", refresh)
    with who.acting_as("ada"):
        expired = Credentials.from_authorized_user_info(SIGN_IN, gmail.SCOPES)
        expired.expiry = datetime(2020, 1, 1) + timedelta(days=1)
        gmail._save(expired)
        gmail.credentials()
        assert b"access-new" not in gmail.token_path().read_bytes() and gmail.credentials().token == "access-new"


@pytest.mark.parametrize("key", [None, b"damaged", vault.Fernet.generate_key()])
def test_without_the_right_key_it_asks_to_connect_again(key):
    with who.acting_as("ada"):
        gmail._save(Credentials.from_authorized_user_info(SIGN_IN, gmail.SCOPES))
        vault.key_path().unlink()
        if key:
            vault.key_path().write_bytes(key)
        status = gmail.status()
        assert status["connected"] is False and "Connect Gmail again" in status["detail"]
        assert vault.key_path().exists() is bool(key)  # reading never makes a new key


def test_a_failed_save_keeps_the_old_sign_in(monkeypatch):
    with who.acting_as("ada"):
        mine = plain(gmail.token_path())
        monkeypatch.setattr(vault, "encrypt", lambda text: (_ for _ in ()).throw(OSError("disk full")))
        gmail.encrypt_saved()
        assert json.loads(mine.read_text()) == SIGN_IN
