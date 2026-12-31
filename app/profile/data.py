"""Export or delete everything Scout holds about one profile."""

import json
import sqlite3

# Tables with a profile_id column. The do-not-contact list is kept: opt-outs are permanent.
TABLES = ("outreach", "cover_letters", "tailored_cvs", "matches", "job_decisions", "tracker_outcomes", "companies",
          "company_lists", "discovery_runs", "audit_log")
_JSON = ("data", "preferences", "portfolio", "research", "report", "cv", "letter", "reasons", "gaps", "result")
_BY_EMAIL = ("outreach_versions", "replies")


def _rows(conn, sql: str, *params) -> list[dict]:
    out = []
    for r in conn.execute(sql, params):
        d = dict(r)
        for k in _JSON:
            if isinstance(d.get(k), str):
                try:
                    d[k] = json.loads(d[k])
                except ValueError:
                    pass
        out.append(d)
    return out


def export(conn: sqlite3.Connection, profile_id: str) -> dict:
    out = {"profile": _rows(conn, "SELECT * FROM profiles WHERE id = ?", profile_id)}
    for t in TABLES:
        out[t] = _rows(conn, f"SELECT * FROM {t} WHERE profile_id = ?", profile_id)
    for t in _BY_EMAIL:
        out[t] = _rows(conn, f"SELECT * FROM {t} WHERE outreach_id IN (SELECT id FROM outreach WHERE profile_id = ?)", profile_id)
    out["jobs"] = _rows(conn, "SELECT * FROM jobs WHERE id IN (SELECT job_id FROM matches WHERE profile_id = ?"
                              " UNION SELECT job_id FROM job_decisions WHERE profile_id = ?)", profile_id, profile_id)
    return out


def delete(conn: sqlite3.Connection, profile_id: str) -> None:
    with conn:
        for t in _BY_EMAIL:
            conn.execute(f"DELETE FROM {t} WHERE outreach_id IN (SELECT id FROM outreach WHERE profile_id = ?)", (profile_id,))
        for t in TABLES:
            conn.execute(f"DELETE FROM {t} WHERE profile_id = ?", (profile_id,))
        conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
