"""Settings changed from the dashboard (kept in the database, not .env)."""
import sqlite3

from pydantic import BaseModel, Field, model_validator

from app import who

TIERS = {1: "Manual", 2: "Approve each", 3: "Approve in batches", 4: "Automatic"}


class AppSettings(BaseModel):
    tier: int = Field(2, ge=1, le=4, description="1: Scout only drafts and you send. 2: you approve and send each email. "
                                                 "3: you can also approve several at once, sent spaced out. 4: auto-send.")
    auto_send: bool = Field(
        False, description="Send emails that pass every check without waiting for your approval. Emails Scout "
                           "can't settle on its own (no recipient, missing SIWES details, unrequested attachment) "
                           "still wait in your review queue. Daily cap and do-not-contact list still apply.")
    paused: bool = Field(False, description="Stops every send, yours and auto-send's, until you turn it off.")
    pause_reason: str | None = None
    daily_search: bool = Field(False, description="Search the job market once a day for each confirmed profile while Scout runs.")
    daily_token_limit: int | None = Field(None, ge=1, description="Most Gemini tokens in 24 hours. Empty: no limit.")
    monthly_token_limit: int | None = Field(None, ge=1, description="Most Gemini tokens in 30 days. Empty: no limit.")

    @model_validator(mode="after")
    def _tier_and_auto_send_agree(self):
        """auto_send is tier 4 under its older name; whichever one was given decides."""
        if "tier" in self.model_fields_set:
            self.auto_send = self.tier == 4
        elif self.auto_send:
            self.tier = 4
        return self


def _key() -> str:
    return f"settings:{who.me()}" if who.me() else "settings"


def get(conn: sqlite3.Connection) -> AppSettings:
    """The settings of whoever this is being done for."""
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (_key(),)).fetchone()
    return AppSettings.model_validate_json(row["value"]) if row else AppSettings()


def put(conn: sqlite3.Connection, settings: AppSettings) -> AppSettings:
    with conn:
        conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)",
                     (_key(), settings.model_dump_json()))
    return settings
