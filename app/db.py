import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE,  -- lower-case
    password_hash TEXT NOT NULL,         -- scrypt; see app/accounts.py
    created_at    TEXT NOT NULL,
    is_owner      INTEGER NOT NULL DEFAULT 0,  -- decides who joins and what they may use; see app/owner.py
    blocked       INTEGER NOT NULL DEFAULT 0,
    verified_at   TEXT                   -- when they proved the email is theirs
);

CREATE TABLE IF NOT EXISTS email_codes (
    user_id    TEXT NOT NULL,
    purpose    TEXT NOT NULL,          -- verify / reset
    code_hash  TEXT NOT NULL,          -- '' once used
    expires_at TEXT NOT NULL,
    tries      INTEGER NOT NULL,
    sent_at    TEXT NOT NULL,
    day_start  TEXT NOT NULL,          -- codes are limited per 24 hours, counted from here
    day_count  INTEGER NOT NULL,
    PRIMARY KEY (user_id, purpose)
);

CREATE TABLE IF NOT EXISTS invites (
    email      TEXT PRIMARY KEY,       -- lower-case; may create an account
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,       -- the browser holds the token itself
    user_id    TEXT NOT NULL REFERENCES users (id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profiles (
    id          TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    source_type TEXT NOT NULL,          -- 'pdf' or 'docx'
    raw_text    TEXT NOT NULL,          -- CV text as extracted; the source of truth for tailoring
    data        TEXT NOT NULL,          -- structured profile JSON (CVProfile)
    preferences TEXT NOT NULL,          -- job preferences JSON (Preferences)
    confirmed_at TEXT,                  -- when you confirmed the details; cleared when they change
    fact_ids    TEXT,                   -- JSON FactIds: stable ids for roles, achievements, schools, projects
    portfolio   TEXT NOT NULL DEFAULT '[]', -- JSON list of PortfolioItem from GitHub / websites
    user_id     TEXT NOT NULL DEFAULT ''    -- whose it is; '' if made before Scout had accounts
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
    added_by        TEXT NOT NULL DEFAULT '',  -- the user, for jobs added by hand; only they see those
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
    job_id     INTEGER REFERENCES jobs (id),       -- a posted job, or
    company_id INTEGER REFERENCES companies (id),  -- a company with no posting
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
    contact         TEXT,              -- JSON ContactCheck for to_email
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
    created_at   TEXT NOT NULL,
    notes        TEXT                  -- what you know about them, in your words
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

CREATE TABLE IF NOT EXISTS siwes_letters (
    id         TEXT PRIMARY KEY,       -- files attached as they are; see app/outreach/uploads.py
    profile_id TEXT NOT NULL REFERENCES profiles (id),
    doc        TEXT NOT NULL DEFAULT 'siwes',  -- siwes (the school's letter) / resume
    filename   TEXT NOT NULL,          -- as uploaded
    kind       TEXT NOT NULL,          -- pdf / docx / png / jpg
    content    BLOB NOT NULL,
    current    INTEGER NOT NULL,       -- 0: replaced, kept because an email it went with was sent
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS letter_versions (
    letter_id   TEXT NOT NULL,         -- earlier wording of a cover letter, kept when it's edited
    letter      TEXT NOT NULL,
    replaced_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS call_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         TEXT NOT NULL,
    kind       TEXT NOT NULL,          -- model / page / gmail
    name       TEXT NOT NULL,          -- the model, or what was done
    detail     TEXT NOT NULL,
    tokens_in  INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    ok         INTEGER NOT NULL DEFAULT 1,
    user_id    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS call_log_at ON call_log (at);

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
    detail     TEXT NOT NULL,
    user_id    TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS do_not_contact (
    user_id    TEXT NOT NULL DEFAULT '',  -- whose list it's on
    address    TEXT NOT NULL,          -- lower-case email address, or '@domain' for a whole domain
    reason     TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, address)
);
"""


def open_connection(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA synchronous = NORMAL")  # safe with WAL, and much quicker
    return conn


def connect(db_path: Path) -> sqlite3.Connection:
    """Open the database at startup, creating or upgrading its tables."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = open_connection(db_path)
    conn.execute("PRAGMA journal_mode = WAL")  # reading and saving don't wait for each other; kept in the file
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
    if "fact_ids" not in cols:
        with conn:
            conn.execute("ALTER TABLE profiles ADD COLUMN fact_ids TEXT")
    if "notes" not in {r["name"] for r in conn.execute("PRAGMA table_info(companies)")}:
        with conn:
            conn.execute("ALTER TABLE companies ADD COLUMN notes TEXT")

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
    if "contact" not in cols:
        with conn:
            conn.execute("ALTER TABLE outreach ADD COLUMN contact TEXT")
    if "siwes_letter_id" not in cols:
        with conn:
            conn.execute("ALTER TABLE outreach ADD COLUMN siwes_letter_id TEXT")
    if "resume_id" not in cols:
        with conn:
            conn.execute("ALTER TABLE outreach ADD COLUMN resume_id TEXT")
    # tailored_cvs.job_id became optional (CVs for companies with no posting). The new table takes the old one's
    # name, so outreach's references stay right.
    cols = [r["name"] for r in conn.execute("PRAGMA table_info(tailored_cvs)")]
    if "company_id" not in cols:
        create = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS tailored_cvs"):]
        create = create[:create.index(");") + 2].replace("tailored_cvs", "tailored_cvs_new", 1)
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DROP TABLE IF EXISTS tailored_cvs_new")
            conn.execute(create)
            conn.execute(f"INSERT INTO tailored_cvs_new ({', '.join(cols)}) SELECT {', '.join(cols)} FROM tailored_cvs")
            conn.execute("DROP TABLE tailored_cvs")
            conn.execute("ALTER TABLE tailored_cvs_new RENAME TO tailored_cvs")
    if "doc" not in {r["name"] for r in conn.execute("PRAGMA table_info(siwes_letters)")}:
        with conn:
            conn.execute("ALTER TABLE siwes_letters ADD COLUMN doc TEXT NOT NULL DEFAULT 'siwes'")
    # Accounts. Anything from before them has no user until someone at this computer signs up.
    for table, column in (("profiles", "user_id"), ("jobs", "added_by"), ("call_log", "user_id"), ("audit_log", "user_id")):
        if column not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
            with conn:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
    if "user_id" not in {r["name"] for r in conn.execute("PRAGMA table_info(do_not_contact)")}:
        create = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS do_not_contact"):]
        create = create[:create.index(");") + 2].replace("do_not_contact", "do_not_contact_new", 1)
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DROP TABLE IF EXISTS do_not_contact_new")
            conn.execute(create)
            conn.execute("INSERT INTO do_not_contact_new (address, reason, created_at) SELECT address, reason, created_at FROM do_not_contact")
            conn.execute("DROP TABLE do_not_contact")
            conn.execute("ALTER TABLE do_not_contact_new RENAME TO do_not_contact")
    with conn:
        conn.execute("CREATE INDEX IF NOT EXISTS profiles_user ON profiles (user_id)")
    if "is_owner" not in {r["name"] for r in conn.execute("PRAGMA table_info(users)")}:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("ALTER TABLE users ADD COLUMN is_owner INTEGER NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE users ADD COLUMN blocked INTEGER NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE users ADD COLUMN verified_at TEXT")
            conn.execute("UPDATE users SET is_owner = 1 WHERE id = (SELECT id FROM users ORDER BY created_at LIMIT 1)")
