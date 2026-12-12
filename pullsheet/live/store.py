"""Where the live watch keeps what it has seen. Four small tables beside Sift's
own; none of Sift's tables or constraints change."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from pullsheet import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS live_source_state (
    key TEXT PRIMARY KEY, last_checked_at TEXT, status TEXT, error TEXT,
    items_seen INTEGER NOT NULL DEFAULT 0, baseline_set INTEGER NOT NULL DEFAULT 0,
    from_cache INTEGER NOT NULL DEFAULT 0
);
-- The baseline: every notice link the watcher has already seen.
CREATE TABLE IF NOT EXISTS live_items (
    url TEXT PRIMARY KEY, source_key TEXT NOT NULL, title TEXT,
    first_seen_at TEXT NOT NULL, in_baseline INTEGER NOT NULL DEFAULT 0,
    forgotten INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS live_notices (
    id INTEGER PRIMARY KEY, url TEXT NOT NULL, source_key TEXT NOT NULL,
    title TEXT, first_seen_at TEXT NOT NULL, stage TEXT NOT NULL,
    source_text TEXT, fetched_at TEXT, fields TEXT, reasoning TEXT, entity TEXT,
    timeline TEXT NOT NULL DEFAULT '[]', feed_check TEXT,
    recall_ids TEXT NOT NULL DEFAULT '[]', run_id INTEGER, error TEXT,
    elapsed_seconds REAL,
    -- A replayed notice is read again as a new row; the earlier reading stays.
    superseded INTEGER NOT NULL DEFAULT 0,
    CHECK (stage IN ('found', 'reading', 'read', 'matched', 'not_applicable', 'error'))
);
CREATE TABLE IF NOT EXISTS live_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

_ready: set[str] = set()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = db.connect(db.DB_PATH)
    conn.execute("PRAGMA busy_timeout = 30000")
    key = str(db.DB_PATH)
    if key not in _ready:
        conn.executescript(SCHEMA)
        conn.commit()
        _ready.add(key)
    return conn


def get_meta(conn: sqlite3.Connection, key: str) -> Any:
    row = conn.execute("SELECT value FROM live_meta WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute("INSERT INTO live_meta (key, value) VALUES (?, ?) "
                 "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                 (key, json.dumps(value)))
    conn.commit()


def update_notice(conn: sqlite3.Connection, notice_id: int, **cols: Any) -> None:
    sets = ", ".join(f"{name} = ?" for name in cols)
    values = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in cols.values()]
    conn.execute(f"UPDATE live_notices SET {sets} WHERE id = ?", (*values, notice_id))
    conn.commit()
