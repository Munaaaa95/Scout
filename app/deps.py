import sqlite3
from collections.abc import Iterator

from fastapi import Request

from app.db import open_connection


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
