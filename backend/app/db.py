from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS resume (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL UNIQUE,
    data TEXT NOT NULL,
    template_id TEXT NOT NULL DEFAULT 'classic',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_session (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL UNIQUE,
    messages TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    job_id INTEGER NOT NULL,
    job_kind TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    company TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    salary TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'submitted',
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'liepin',
    contact_email TEXT NOT NULL DEFAULT '',
    jd_url TEXT NOT NULL DEFAULT '',
    status_source TEXT NOT NULL DEFAULT 'manual',
    last_reply_at TEXT NOT NULL DEFAULT '',
    email_subject TEXT NOT NULL DEFAULT '',
    email_sent_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (session_id, job_id, job_kind)
);

CREATE INDEX IF NOT EXISTS idx_applications_session ON applications (session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS email_replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    application_id INTEGER,
    uid TEXT NOT NULL,
    from_addr TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    snippet TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'unknown',
    is_read INTEGER NOT NULL DEFAULT 0,
    received_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (session_id, uid)
);

CREATE INDEX IF NOT EXISTS idx_replies_session ON email_replies (session_id, received_at DESC);

CREATE TABLE IF NOT EXISTS official_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    salary TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    contact_email TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (session_id, url, title)
);

CREATE INDEX IF NOT EXISTS idx_official_session ON official_jobs (session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS liepin_applies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    job_id INTEGER NOT NULL,
    job_kind TEXT NOT NULL,
    idempotency_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    request_id TEXT NOT NULL DEFAULT '',
    response TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (session_id, job_id, job_kind)
);
"""

APPLICATION_MIGRATIONS = {
    "source": "TEXT NOT NULL DEFAULT 'liepin'",
    "contact_email": "TEXT NOT NULL DEFAULT ''",
    "jd_url": "TEXT NOT NULL DEFAULT ''",
    "status_source": "TEXT NOT NULL DEFAULT 'manual'",
    "last_reply_at": "TEXT NOT NULL DEFAULT ''",
    "email_subject": "TEXT NOT NULL DEFAULT ''",
    "email_sent_at": "TEXT NOT NULL DEFAULT ''",
}
REPLY_MIGRATIONS = {
    "is_read": "INTEGER NOT NULL DEFAULT 0",
}
RESUME_MIGRATIONS = {
    "template_id": "TEXT NOT NULL DEFAULT 'classic'",
}


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, definition in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = Path(get_settings().database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000")
    conn.execute("PRAGMA synchronous = NORMAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    import time

    last_error: Exception | None = None
    for attempt in range(5):
        try:
            with connect() as conn:
                conn.execute("PRAGMA journal_mode = WAL")
                conn.executescript(SCHEMA)
                _ensure_columns(conn, "applications", APPLICATION_MIGRATIONS)
                _ensure_columns(conn, "resume", RESUME_MIGRATIONS)
                _ensure_columns(conn, "email_replies", REPLY_MIGRATIONS)
            return
        except sqlite3.OperationalError as exc:
            last_error = exc
            time.sleep(0.2 * (attempt + 1))
    if last_error is not None:
        raise last_error


def db_health() -> dict[str, object]:
    import shutil
    import time

    path = Path(get_settings().database_path)
    started = time.perf_counter()
    result: dict[str, object] = {
        "ok": False,
        "path": str(path),
        "journal_mode": "",
        "writable": False,
    }
    try:
        base = path.parent if path.parent.exists() else Path.cwd()
        result["disk_free_mb"] = round(shutil.disk_usage(base).free / 1048576, 1)
    except OSError:
        pass
    try:
        with connect() as conn:
            check_row = conn.execute("PRAGMA quick_check(1)").fetchone()
            result["quick_check"] = str(check_row[0]) if check_row else ""
            mode_row = conn.execute("PRAGMA journal_mode").fetchone()
            result["journal_mode"] = str(mode_row[0]) if mode_row else ""
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("ROLLBACK")
            result["writable"] = True
            result["ok"] = result["quick_check"] == "ok"
    except sqlite3.Error as exc:
        result["error"] = str(exc)
    result["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
    return result
