import sqlite3
from collections.abc import Iterator

from fastapi import HTTPException, Request

from app.db import open_connection
from app.profile import repository as profiles
from app.profile.models import ProfileOut


NEEDS = "X-Scout-Needs"  # tells the web app to offer a CV upload, not just show the message


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    """A connection for this request only. Requests run in several threads, and sharing one
    connection between them mixes up their results."""
    conn = open_connection(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_background_conn(request: Request) -> sqlite3.Connection:
    """The app's own connection, for work that outlives the request. Use it only on the event loop."""
    return request.app.state.db


def confirmed_profile(conn: sqlite3.Connection, profile_id: str) -> ProfileOut:
    """The profile, once you've confirmed its details. Nothing is searched or written from an unchecked CV."""
    profile = search_profile(conn, profile_id)
    if not profile.has_cv:
        raise HTTPException(409, "Add your CV first. Scout needs it for this.", headers={NEEDS: "cv"})
    return profile


def search_profile(conn: sqlite3.Connection, profile_id: str) -> ProfileOut:
    """For looking for jobs, which works without a CV. One that's there must still be confirmed."""
    profile = profiles.get(conn, profile_id)
    if not profile:
        raise HTTPException(404, "Profile not found.")
    if profile.has_cv and not profile.confirmed_at:
        raise HTTPException(409, "Check the details Scout read from your CV and confirm them on the Profile page first.")
    return profile
