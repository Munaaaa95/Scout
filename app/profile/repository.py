import sqlite3
import uuid
from datetime import datetime, timezone

from pydantic import TypeAdapter

from app import who
from app.profile import facts
from app.profile.models import NO_CV, CVProfile, FactIds, PortfolioItem, Preferences, ProfileOut

_ITEMS = TypeAdapter(list[PortfolioItem])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_out(row: sqlite3.Row) -> ProfileOut:
    profile = CVProfile.model_validate_json(row["data"])
    return ProfileOut(
        id=row["id"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        source_type=row["source_type"],
        profile=profile,
        preferences=Preferences.model_validate_json(row["preferences"]),
        portfolio=_ITEMS.validate_json(row["portfolio"]),
        confirmed_at=row["confirmed_at"],
        # Profiles from before ids existed get them in order, and keep them from the next edit on.
        fact_ids=FactIds.model_validate_json(row["fact_ids"]) if row["fact_ids"] else facts.assign(profile),
    )


def create(conn: sqlite3.Connection, *, source_type: str, raw_text: str, profile: CVProfile) -> ProfileOut:
    profile_id, now = str(uuid.uuid4()), _now()
    with conn:
        conn.execute(
            "INSERT INTO profiles (id, created_at, updated_at, source_type, raw_text, data, preferences, fact_ids, user_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (profile_id, now, now, source_type, raw_text, profile.model_dump_json(), Preferences().model_dump_json(),
             facts.assign(profile).model_dump_json(), who.me()),
        )
    return get(conn, profile_id)


def start(conn: sqlite3.Connection) -> ProfileOut:
    """Your newest profile. Someone new gets an empty one, so they can use Scout before adding a CV."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")  # two tabs opened at once mustn't make two
        if not (mine := list_mine(conn)):
            user = conn.execute("SELECT name, email FROM users WHERE id = ?", (who.me(),)).fetchone()
            now = _now()
            empty = CVProfile(full_name=user["name"] if user else "", email=user["email"] if user else None)
            conn.execute("INSERT INTO profiles (id, created_at, updated_at, source_type, raw_text, data, preferences, fact_ids, user_id)"
                         " VALUES (?, ?, ?, ?, '', ?, ?, ?, ?)",
                         (str(uuid.uuid4()), now, now, NO_CV, empty.model_dump_json(), Preferences().model_dump_json(),
                          facts.assign(empty).model_dump_json(), who.me()))
            mine = list_mine(conn)
    return mine[0]


def add_cv(conn: sqlite3.Connection, *, source_type: str, raw_text: str, profile: CVProfile) -> ProfileOut:
    """A CV you uploaded. The first one fills in your empty profile, keeping what you'd already done there."""
    empty = next((p for p in list_mine(conn) if not p.has_cv), None)
    if not empty:
        return create(conn, source_type=source_type, raw_text=raw_text, profile=profile)
    with conn:
        conn.execute("UPDATE profiles SET updated_at = ?, source_type = ?, raw_text = ?, data = ?, fact_ids = ?, confirmed_at = NULL WHERE id = ?",
                     (_now(), source_type, raw_text, profile.model_dump_json(), facts.assign(profile).model_dump_json(), empty.id))
    return get(conn, empty.id)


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
        if before := get(conn, profile_id):
            sets.append("fact_ids = ?")
            params.append(facts.assign(profile, before.profile, before.fact_ids).model_dump_json())
        sets.append("data = ?")
        params.append(profile.model_dump_json())
        sets.append("confirmed_at = NULL")  # changed details need confirming again
        sets.append("source_type = CASE source_type WHEN ? THEN 'typed' ELSE source_type END")
        params.append(NO_CV)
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


def list_mine(conn: sqlite3.Connection) -> list[ProfileOut]:
    return [_row_to_out(r) for r in conn.execute("SELECT * FROM profiles WHERE user_id = ? ORDER BY created_at DESC", (who.me(),))]


def list_all(conn: sqlite3.Connection) -> list[ProfileOut]:
    """Everyone's. For background work and the command line, never for a page."""
    return [_row_to_out(r) for r in conn.execute("SELECT * FROM profiles ORDER BY created_at DESC")]
