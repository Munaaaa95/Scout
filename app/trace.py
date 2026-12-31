"""A log of every model call and outside request, and the usage limits you set.

Call sites (the Gemini client, page reading, Gmail) don't have a database connection, so
startup says where to write with `configure`. Until then nothing is logged or limited.
Only names, addresses of pages and token counts are kept, never prompts or documents.
"""

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import who
from app.db import open_connection

log = logging.getLogger(__name__)
_db_path: Path | None = None


def configure(db_path: Path | None) -> None:
    global _db_path
    _db_path = db_path


def record(kind: str, name: str, detail: str = "", *, tokens_in: int = 0, tokens_out: int = 0, ok: bool = True) -> None:
    """kind: 'model', 'page' or 'gmail'. A logging problem never stops the work itself."""
    if _db_path is None:
        return
    try:
        conn = open_connection(_db_path)
        try:
            with conn:
                conn.execute("INSERT INTO call_log (at, kind, name, detail, tokens_in, tokens_out, ok, user_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                             (datetime.now(timezone.utc).isoformat(), kind, name, detail[:300], tokens_in or 0, tokens_out or 0, int(ok), who.me()))
        finally:
            conn.close()
    except sqlite3.Error:
        log.exception("Couldn't log a %s call", kind)


def usage(conn: sqlite3.Connection) -> dict:
    """Your model calls and tokens in the last 24 hours and 30 days."""
    out = {}
    for label, days in (("day", 1), ("month", 30)):
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        r = conn.execute("SELECT COUNT(*) AS calls, COALESCE(SUM(tokens_in + tokens_out), 0) AS tokens FROM call_log"
                         " WHERE kind = 'model' AND at >= ? AND user_id = ?", (since, who.me())).fetchone()
        out[label] = {"calls": r["calls"], "tokens": r["tokens"]}
    return out


def limit_reached() -> str | None:
    """Why no more model calls may be made now, or None."""
    if _db_path is None:
        return None
    from app import owner, settings_store

    conn = open_connection(_db_path)
    try:
        if problem := owner.gemini_problem(conn):
            return problem
        s = settings_store.get(conn)
        if s.daily_token_limit is None and s.monthly_token_limit is None:
            return None
        used = usage(conn)
    finally:
        conn.close()
    for limit, key, words in ((s.daily_token_limit, "day", "24 hours"), (s.monthly_token_limit, "month", "30 days")):
        if limit is not None and used[key]["tokens"] >= limit:
            return f"You've reached your limit of {limit:,} Gemini tokens in {words}. Raise it in Settings, or wait."
    return None


def recent(conn: sqlite3.Connection, limit: int = 100) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT at, kind, name, detail, tokens_in, tokens_out, ok FROM call_log"
                                          " WHERE user_id = ? ORDER BY id DESC LIMIT ?", (who.me(), limit))]
