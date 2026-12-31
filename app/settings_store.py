"""Settings changed from the dashboard (kept in the database, not .env)."""
import sqlite3

from pydantic import BaseModel, Field


class AppSettings(BaseModel):
    auto_send: bool = Field(
        False, description="Send emails that pass every check without waiting for your approval. Emails Scout "
                           "can't settle on its own (no recipient, missing SIWES details, unrequested attachment) "
                           "still wait in your review queue. Daily cap and do-not-contact list still apply.")
    paused: bool = Field(False, description="Stops every send, yours and auto-send's, until you turn it off.")
    pause_reason: str | None = None


def get(conn: sqlite3.Connection) -> AppSettings:
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'settings'").fetchone()
    return AppSettings.model_validate_json(row["value"]) if row else AppSettings()


def put(conn: sqlite3.Connection, settings: AppSettings) -> AppSettings:
    with conn:
        conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES ('settings', ?)",
                     (settings.model_dump_json(),))
    return settings
