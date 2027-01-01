"""A copy of the database every day, in a `backups` folder beside it, keeping the newest seven."""

import asyncio
import logging
import os
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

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


async def daily_forever(db_path: Path) -> None:
    while True:
        try:
            if made := await asyncio.to_thread(make, db_path):
                log.info("Backed up the database to %s", made)
        except Exception:  # try again next time; Scout itself carries on
            log.exception("The daily backup failed")
        await asyncio.sleep(CHECK_EVERY)
