import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id          TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    source_type TEXT NOT NULL,          -- 'pdf' or 'docx'
    raw_text    TEXT NOT NULL,          -- CV text as extracted; the source of truth for tailoring
    data        TEXT NOT NULL,          -- structured profile JSON (CVProfile)
    preferences TEXT NOT NULL,          -- job preferences JSON (Preferences)
    portfolio   TEXT NOT NULL DEFAULT '[]'  -- JSON list of PortfolioItem from GitHub / websites
);

CREATE TABLE IF NOT EXISTS jobs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source          TEXT NOT NULL,
    external_id     TEXT NOT NULL,
    title           TEXT NOT NULL,
    url             TEXT NOT NULL,
    company         TEXT,
    location        TEXT,
    remote          INTEGER,
    employment_type TEXT,
    experience      TEXT,
    salary          TEXT,
    description     TEXT NOT NULL,
    posted_at       TEXT,
    first_seen      TEXT NOT NULL,
    last_seen       TEXT NOT NULL,
    UNIQUE (source, external_id)
);
CREATE INDEX IF NOT EXISTS jobs_posted_at ON jobs (posted_at);

CREATE TABLE IF NOT EXISTS job_embeddings (
    job_id    INTEGER PRIMARY KEY REFERENCES jobs (id),
    model     TEXT NOT NULL,
    text_hash TEXT NOT NULL,           -- re-embed when the job text changes
    vector    BLOB NOT NULL            -- float32, L2-normalised
);

CREATE TABLE IF NOT EXISTS matches (
    profile_id TEXT NOT NULL REFERENCES profiles (id),
    job_id     INTEGER NOT NULL REFERENCES jobs (id),
    score      INTEGER NOT NULL,       -- 0-100
    verdict    TEXT NOT NULL,          -- strong / possible / weak
    best_role  TEXT,
    reasons    TEXT NOT NULL,          -- JSON list
    gaps       TEXT NOT NULL,          -- JSON list
    created_at TEXT NOT NULL,
    PRIMARY KEY (profile_id, job_id)
);

CREATE TABLE IF NOT EXISTS tailored_cvs (
    id         TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles (id),
    job_id     INTEGER NOT NULL REFERENCES jobs (id),
    cv         TEXT NOT NULL,          -- JSON TailoredCV
    report     TEXT NOT NULL,          -- JSON FactCheckReport
    created_at TEXT NOT NULL
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a database was created."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(profiles)")}
    if "portfolio" not in cols:
        with conn:
            conn.execute("ALTER TABLE profiles ADD COLUMN portfolio TEXT NOT NULL DEFAULT '[]'")
