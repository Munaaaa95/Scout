"""A plain record of what Scout did and what you approved, shown under Settings."""

import sqlite3
from datetime import datetime, timezone


def record(conn: sqlite3.Connection, profile_id: str | None, action: str, detail: str = "") -> None:
    with conn:
        conn.execute("INSERT INTO audit_log (at, profile_id, action, detail) VALUES (?, ?, ?, ?)",
                     (datetime.now(timezone.utc).isoformat(), profile_id, action, detail[:500]))


def recent(conn: sqlite3.Connection, profile_id: str, limit: int = 100) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT at, action, detail FROM audit_log WHERE profile_id = ? OR profile_id IS NULL ORDER BY id DESC LIMIT ?",
        (profile_id, limit))]
