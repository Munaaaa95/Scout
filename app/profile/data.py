"""Export or delete everything Scout holds about one profile."""

import base64
import json
import sqlite3

from app import who

# Tables with a profile_id column. The do-not-contact list is kept: opt-outs are permanent.
TABLES = ("outreach", "cover_letters", "tailored_cvs", "matches", "job_decisions", "tracker_outcomes", "companies",
          "company_lists", "discovery_runs", "audit_log")
_JSON = ("data", "preferences", "portfolio", "research", "report", "cv", "letter", "reasons", "gaps", "result", "fact_ids", "contact")
_BY_EMAIL = ("outreach_versions", "replies")
_LETTERS = "letter_id IN (SELECT id FROM cover_letters WHERE profile_id = ?)"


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
    out["letter_versions"] = _rows(conn, f"SELECT * FROM letter_versions WHERE {_LETTERS}", profile_id)
    out["siwes_letters"] = [dict(r) | {"content": base64.b64encode(r["content"]).decode()} for r in conn.execute(
        "SELECT * FROM siwes_letters WHERE profile_id = ?", (profile_id,))]
    out["jobs"] = _rows(conn, "SELECT * FROM jobs WHERE id IN (SELECT job_id FROM matches WHERE profile_id = ?"
                              " UNION SELECT job_id FROM job_decisions WHERE profile_id = ?)", profile_id, profile_id)
    return out


def busy(conn: sqlite3.Connection, profile_id: str) -> bool:
    """Is a search, a company list or an email for this profile going on right now?"""
    from app.companies import service as lists
    from app.discovery import service as discovery

    sending = conn.execute("SELECT 1 FROM outreach WHERE profile_id = ? AND status = 'sending'", (profile_id,)).fetchone()
    list_ids = [r["id"] for r in conn.execute("SELECT id FROM company_lists WHERE profile_id = ?", (profile_id,))]
    return bool(sending or discovery.is_running(profile_id) or any(lists.is_running(i) for i in list_ids))


def delete(conn: sqlite3.Connection, profile_id: str) -> None:
    with conn:
        for t in _BY_EMAIL:
            conn.execute(f"DELETE FROM {t} WHERE outreach_id IN (SELECT id FROM outreach WHERE profile_id = ?)", (profile_id,))
        conn.execute(f"DELETE FROM letter_versions WHERE {_LETTERS}", (profile_id,))
        conn.execute("DELETE FROM siwes_letters WHERE profile_id = ?", (profile_id,))
        for t in TABLES:
            conn.execute(f"DELETE FROM {t} WHERE profile_id = ?", (profile_id,))
        conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        if not conn.execute("SELECT 1 FROM profiles WHERE user_id = ?", (who.me(),)).fetchone():
            conn.execute("UPDATE call_log SET detail = '' WHERE user_id = ?", (who.me(),))  # it names pages read for you; the counts stay, for the caps
