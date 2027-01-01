import sqlite3
from contextlib import closing
from datetime import date, timedelta

import pytest

from app import backup, db


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "scout.db"
    with closing(db.connect(p)) as conn, conn:
        conn.execute("INSERT INTO invites VALUES ('a@b.com', 't')")
    return p


def invites(p):
    with closing(sqlite3.connect(p)) as conn:
        return [r[0] for r in conn.execute("SELECT email FROM invites")]


def test_backs_up_once_a_day_while_in_use_and_keeps_a_week(path):
    (backup.folder(path)).mkdir()
    mine = backup.folder(path) / "scout-my-own-copy.db"
    mine.write_text("x")
    with closing(db.open_connection(path)) as busy:
        busy.execute("INSERT INTO invites VALUES ('unsaved@b.com', 't')")  # someone is halfway through saving
        first = backup.make(path, date(2027, 1, 1))
        busy.rollback()
    assert invites(first) == ["a@b.com"] and backup.make(path, date(2027, 1, 1)) is None
    for n in range(1, 10):
        backup.make(path, date(2027, 1, 1) + timedelta(days=n))
    kept = sorted(p.name for p in backup.folder(path).glob("scout-20*"))
    assert len(kept) == 7 and kept[-1] == "scout-2027-01-10.db" and mine.exists()


def test_a_failed_backup_leaves_the_older_ones(path, monkeypatch):
    good = backup.make(path, date(2027, 1, 1))
    monkeypatch.setattr(backup, "open_connection", lambda p: (_ for _ in ()).throw(sqlite3.OperationalError("disk")))
    with pytest.raises(sqlite3.OperationalError):
        backup.make(path, date(2027, 1, 2))
    assert [p.name for p in backup.folder(path).glob("*.db")] == [good.name] and invites(good) == ["a@b.com"]


def test_scout_makes_one_when_it_starts(client, tmp_path):
    import time
    for _ in range(50):
        if list((tmp_path / "backups").glob("scout-*.db")):
            return
        time.sleep(0.1)
    pytest.fail("no backup was made")
