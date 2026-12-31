import sqlite3
import uuid
from datetime import datetime, timezone

from pydantic import TypeAdapter

from app.profile.models import CVProfile, PortfolioItem, Preferences, ProfileOut

_ITEMS = TypeAdapter(list[PortfolioItem])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_out(row: sqlite3.Row) -> ProfileOut:
    return ProfileOut(
        id=row["id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        source_type=row["source_type"],
        profile=CVProfile.model_validate_json(row["data"]),
        preferences=Preferences.model_validate_json(row["preferences"]),
        portfolio=_ITEMS.validate_json(row["portfolio"]),
        confirmed_at=row["confirmed_at"],
    )


def create(conn: sqlite3.Connection, *, source_type: str, raw_text: str, profile: CVProfile) -> ProfileOut:
    profile_id, now = str(uuid.uuid4()), _now()
    with conn:
        conn.execute(
            "INSERT INTO profiles (id, created_at, updated_at, source_type, raw_text, data, preferences)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (profile_id, now, now, source_type, raw_text, profile.model_dump_json(), Preferences().model_dump_json()),
        )
    return get(conn, profile_id)


def get(conn: sqlite3.Connection, profile_id: str) -> ProfileOut | None:
    row = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    return _row_to_out(row) if row else None


def update(
    conn: sqlite3.Connection,
    profile_id: str,
    *,
    profile: CVProfile | None = None,
    preferences: Preferences | None = None,
    portfolio: list[PortfolioItem] | None = None,
) -> ProfileOut | None:
    sets, params = ["updated_at = ?"], [_now()]
    if profile is not None:
        sets.append("data = ?")
        params.append(profile.model_dump_json())
        sets.append("confirmed_at = NULL")  # changed details need confirming again
    if preferences is not None:
        sets.append("preferences = ?")
        params.append(preferences.model_dump_json())
    if portfolio is not None:
        sets.append("portfolio = ?")
        params.append(_ITEMS.dump_json(portfolio).decode())
    with conn:
        cur = conn.execute(f"UPDATE profiles SET {', '.join(sets)} WHERE id = ?", (*params, profile_id))
    return get(conn, profile_id) if cur.rowcount else None


def confirm(conn: sqlite3.Connection, profile_id: str) -> ProfileOut | None:
    with conn:
        conn.execute("UPDATE profiles SET confirmed_at = ? WHERE id = ?", (_now(), profile_id))
    return get(conn, profile_id)


def get_raw_text(conn: sqlite3.Connection, profile_id: str) -> str | None:
    row = conn.execute("SELECT raw_text FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    return row["raw_text"] if row else None


def list_all(conn: sqlite3.Connection) -> list[ProfileOut]:
    return [_row_to_out(r) for r in conn.execute("SELECT * FROM profiles ORDER BY created_at DESC")]
