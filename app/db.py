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
    confirmed_at TEXT,                  -- when you confirmed the details; cleared when they change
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

CREATE TABLE IF NOT EXISTS outreach (
    id              TEXT PRIMARY KEY,
    profile_id      TEXT NOT NULL REFERENCES profiles (id),
    job_id          INTEGER REFERENCES jobs (id),       -- a posted job, or
    company_id      INTEGER REFERENCES companies (id),  -- a company from an uploaded list
    purpose         TEXT NOT NULL DEFAULT 'job',        -- job / internship / siwes: what the email asks for
    tailored_cv_id  TEXT REFERENCES tailored_cvs (id),  -- attached when set
    cover_letter_id TEXT REFERENCES cover_letters (id), -- attached when set
    to_email        TEXT,
    to_source       TEXT,              -- 'job posting' or 'you'
    subject         TEXT NOT NULL,
    body            TEXT NOT NULL,
    research        TEXT NOT NULL,     -- JSON CompanyResearch
    report          TEXT NOT NULL,     -- JSON EmailReport
    status          TEXT NOT NULL,     -- draft / approved / sending / sent / discarded
    approved_by     TEXT,              -- 'you' or 'auto-send'
    auto_retry      INTEGER NOT NULL DEFAULT 0, -- 1: auto-send couldn't send it yet and will try again
    gmail_draft_id  TEXT,
    gmail_message_id TEXT,
    error           TEXT,              -- last send error, if any
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    approved_at     TEXT,
    sent_at         TEXT,
    follow_up_of    TEXT               -- the first email, if this follows one up
);
CREATE INDEX IF NOT EXISTS outreach_profile ON outreach (profile_id, created_at);

CREATE TABLE IF NOT EXISTS cover_letters (
    id         TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles (id),
    job_id     INTEGER REFERENCES jobs (id),
    company_id INTEGER REFERENCES companies (id),
    purpose    TEXT NOT NULL DEFAULT 'job',
    letter     TEXT NOT NULL,          -- JSON CoverLetter
    report     TEXT NOT NULL,          -- JSON LetterReport
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS company_lists (
    id         TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES profiles (id),
    filename   TEXT,
    purpose    TEXT NOT NULL,          -- default for rows that don't say
    role       TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS companies (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id      TEXT NOT NULL REFERENCES company_lists (id),
    profile_id   TEXT NOT NULL REFERENCES profiles (id),
    name         TEXT NOT NULL,
    email        TEXT,
    website      TEXT,
    contact_name TEXT,
    purpose      TEXT NOT NULL,        -- job / internship / siwes
    role         TEXT,                 -- role or area asked about
    status       TEXT NOT NULL,        -- pending / working / drafted / failed / skipped
    outreach_id  TEXT,
    error        TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS companies_list ON companies (list_id);

CREATE TABLE IF NOT EXISTS tracker_outcomes (
    profile_id TEXT NOT NULL REFERENCES profiles (id),
    target     TEXT NOT NULL,          -- 'job-<id>' or 'company-<id>'
    outcome    TEXT,                   -- applied / replied / interview / offer / rejected / no_response / withdrawn
    notes      TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (profile_id, target)
);

CREATE TABLE IF NOT EXISTS app_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL                -- JSON
);

CREATE TABLE IF NOT EXISTS outreach_versions (
    outreach_id TEXT NOT NULL,         -- earlier wording of an email, kept when it's edited
    subject     TEXT NOT NULL,
    body        TEXT NOT NULL,
    replaced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS replies (
    outreach_id TEXT NOT NULL,
    text        TEXT NOT NULL,         -- pasted in by you
    label       TEXT NOT NULL,
    summary     TEXT NOT NULL,
    answer      TEXT,
    received_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_decisions (
    profile_id TEXT NOT NULL,
    job_id     INTEGER NOT NULL,
    decision   TEXT NOT NULL,          -- saved / hidden
    PRIMARY KEY (profile_id, job_id)
);

CREATE TABLE IF NOT EXISTS discovery_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id  TEXT NOT NULL,
    status      TEXT NOT NULL,         -- running / done / failed
    step        TEXT NOT NULL,
    result      TEXT NOT NULL,         -- JSON RunResult
    started_at  TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         TEXT NOT NULL,
    profile_id TEXT,
    action     TEXT NOT NULL,
    detail     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS do_not_contact (
    address    TEXT PRIMARY KEY,       -- lower-case email address, or '@domain' for a whole domain
    reason     TEXT,
    created_at TEXT NOT NULL
);
"""


def open_connection(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def connect(db_path: Path) -> sqlite3.Connection:
    """Open the database at startup, creating or upgrading its tables."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = open_connection(db_path)
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Bring databases created by older versions up to date."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(profiles)")}
    if "portfolio" not in cols:
        with conn:
            conn.execute("ALTER TABLE profiles ADD COLUMN portfolio TEXT NOT NULL DEFAULT '[]'")
    if "confirmed_at" not in cols:
        with conn:
            conn.execute("ALTER TABLE profiles ADD COLUMN confirmed_at TEXT")

    # outreach.job_id became optional (emails to uploaded companies), with company_id, purpose and
    # cover_letter_id added. SQLite can't drop NOT NULL, so rebuild the table.
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(outreach)")]
    if "company_id" not in cols:
        create = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS outreach"):]
        create = create[:create.index(");") + 2]
        with conn:
            conn.execute("ALTER TABLE outreach RENAME TO outreach_old")
            conn.execute(create)
            conn.execute(f"INSERT INTO outreach ({', '.join(cols)}) SELECT {', '.join(cols)} FROM outreach_old")
            conn.execute("DROP TABLE outreach_old")
            conn.execute("CREATE INDEX IF NOT EXISTS outreach_profile ON outreach (profile_id, created_at)")
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(outreach)")}
    if "approved_by" not in cols:
        with conn:
            conn.execute("ALTER TABLE outreach ADD COLUMN approved_by TEXT")
    if "auto_retry" not in cols:
        with conn:
            conn.execute("ALTER TABLE outreach ADD COLUMN auto_retry INTEGER NOT NULL DEFAULT 0")
    if "follow_up_of" not in cols:
        with conn:
            conn.execute("ALTER TABLE outreach ADD COLUMN follow_up_of TEXT")
