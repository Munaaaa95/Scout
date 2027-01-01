"""A copy of the database every day, in a `backups` folder beside it, keeping the newest seven.
With Backblaze set up, an encrypted copy of each goes there too (app/cloud.py)."""

import asyncio
import logging
import os
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from app import cloud
from app.db import open_connection

log = logging.getLogger(__name__)
KEEP = 7
CHECK_EVERY = 1800  # seconds


def folder(db_path: Path) -> Path:
    return db_path.parent / "backups"


def make(db_path: Path, today: date | None = None) -> Path | None:
    """Today's backup, unless there is one. SQLite copies safely while Scout is in use. A copy only counts, and older
    ones are only removed, once it has been checked."""
    target = folder(db_path) / f"scout-{today or date.today()}.db"
    if target.exists():
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    part.unlink(missing_ok=True)
    with closing(open_connection(db_path)) as source, closing(sqlite3.connect(part)) as copy:
        source.backup(copy)
        copy.execute("PRAGMA journal_mode = DELETE")  # so the backup is one file, easy to copy elsewhere
        if (found := copy.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
            raise sqlite3.DatabaseError(f"the copy is damaged: {found}")
    os.replace(part, target)
    for old in sorted(target.parent.glob("scout-????-??-??.db"))[:-KEEP]:
        old.unlink()
    return target


def check(path: Path) -> None:
    """Raises sqlite3.DatabaseError unless this is a whole Scout database."""
    with closing(sqlite3.connect(path)) as conn:
        if (found := conn.execute("PRAGMA integrity_check").fetchone()[0]) != "ok":
            raise sqlite3.DatabaseError(f"it's damaged: {found}")
        conn.execute("SELECT COUNT(*) FROM users")


def restore(db_path: Path, day: str | None = None) -> tuple[Path, bool]:
    """Fetch a backup from Backblaze. Returns (where it was put, whether that's the live database).
    It only becomes the live one if there isn't one: a database that's there is never touched."""
    name, data = cloud.fetch(day)
    live = not db_path.exists()
    target = db_path if live else folder(db_path) / f"restored-{name}"
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    try:
        part.write_bytes(data)
        check(part)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return target, live


async def daily_forever(db_path: Path) -> None:
    while True:
        try:
            if made := await asyncio.to_thread(make, db_path):
                log.info("Backed up the database to %s", made)
        except Exception:  # try again next time; Scout itself carries on
            log.exception("The daily backup failed")
        try:
            if sent := await asyncio.to_thread(cloud.send_newest, folder(db_path)):
                log.info("Sent %s to Backblaze", sent)
        except Exception as exc:
            log.warning("The backup didn't reach Backblaze: %s", exc)
        await asyncio.sleep(CHECK_EVERY)
