import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"


def get_embedding_model() -> str:
    return os.getenv("GEMINI_EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL


def get_gemini_models() -> list[str]:
    """GEMINI_MODEL may list several models, comma-separated: first is primary, the rest are fallbacks."""
    return _csv(os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL)


def get_quick_model() -> str:
    """For sorting and scoring, where speed matters more than writing. Defaults to the last model listed."""
    return os.getenv("GEMINI_QUICK_MODEL") or get_gemini_models()[-1]


@dataclass(frozen=True)
class Settings:
    db_path: Path
    max_upload_bytes: int
    job_feeds: list[str]
    company_boards: list[str]
    match_max_age_days: int
    max_sends_per_day: int


def get_settings() -> Settings:
    return Settings(
        db_path=Path(os.getenv("SCOUT_DB_PATH", "data/scout.db")),
        max_upload_bytes=int(os.getenv("SCOUT_MAX_UPLOAD_MB", "10")) * 1024 * 1024,
        job_feeds=_csv(os.getenv("SCOUT_JOB_FEEDS", "myjobmag,hotnigerianjobs")),
        company_boards=_csv(os.getenv("SCOUT_COMPANY_BOARDS", "greenhouse:moniepoint,ashby:lemfi,greenhouse:canonical")),
        match_max_age_days=int(os.getenv("SCOUT_MATCH_MAX_AGE_DAYS", "30")),
        max_sends_per_day=int(os.getenv("SCOUT_MAX_SENDS_PER_DAY", "15")),
    )


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]
