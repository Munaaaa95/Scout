"""Whose work is being done right now.

A request runs as the person signed in; background work (company lists, daily search, waiting emails) runs as the
owner of the profile it's for. Settings, Gmail, limits and the do-not-contact list all follow this, so one person's
can never be used for another's. "" means nobody: things made before Scout had accounts.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_current: ContextVar[str] = ContextVar("scout_user", default="")


def me() -> str:
    return _current.get()


def become(user_id: str) -> None:
    """For the rest of this request."""
    _current.set(user_id)


@contextmanager
def acting_as(user_id: str) -> Iterator[None]:
    token = _current.set(user_id)
    try:
        yield
    finally:
        _current.reset(token)


def owner_of(conn: sqlite3.Connection, profile_id: str) -> str:
    row = conn.execute("SELECT user_id FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    return row["user_id"] if row else ""
