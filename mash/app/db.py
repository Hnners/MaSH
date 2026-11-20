"""SQLite storage for M.A.S.H. Everything lives in /data so it is included in HA backups."""
import os
import sqlite3
from contextlib import contextmanager

DATA_DIR = os.environ.get("MASH_DATA", "/data")
DB_PATH = os.path.join(DATA_DIR, "mash.db")
FILES_DIR = os.path.join(DATA_DIR, "files")

SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'other',
    description TEXT DEFAULT '',
    make TEXT DEFAULT '',
    model TEXT DEFAULT '',
    registration TEXT DEFAULT '',
    odometer_entity TEXT DEFAULT '',
    manual_mileage REAL,
    manual_mileage_date TEXT,
    purchase_date TEXT,
    notes TEXT DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    interval_value INTEGER,
    interval_unit TEXT DEFAULT 'months',
    interval_miles INTEGER,
    fixed_due_date TEXT,
    last_done_date TEXT,
    last_done_mileage REAL,
    notify INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL DEFAULT 'manual',
    entity_slug TEXT,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    title TEXT NOT NULL,
    mileage REAL,
    cost REAL,
    provider TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    user TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS log_tasks (
    log_id INTEGER NOT NULL REFERENCES logs(id) ON DELETE CASCADE,
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    PRIMARY KEY (log_id, task_id)
);
CREATE TABLE IF NOT EXISTS warranties (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER REFERENCES assets(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    provider TEXT DEFAULT '',
    start_date TEXT,
    expiry_date TEXT NOT NULL,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER REFERENCES assets(id) ON DELETE SET NULL,
    log_id INTEGER REFERENCES logs(id) ON DELETE SET NULL,
    warranty_id INTEGER REFERENCES warranties(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other',
    filename TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    mime TEXT DEFAULT 'application/octet-stream',
    size INTEGER DEFAULT 0,
    user TEXT DEFAULT '',
    uploaded_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS mot_tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    test_number TEXT,
    completed_date TEXT,
    result TEXT,
    expiry_date TEXT,
    odometer REAL,
    odometer_unit TEXT,
    defects TEXT DEFAULT '',
    UNIQUE(asset_id, test_number)
);
CREATE TABLE IF NOT EXISTS notifications_sent (
    key TEXT PRIMARY KEY,
    sent_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def init():
    os.makedirs(FILES_DIR, exist_ok=True)
    with connect() as con:
        con.executescript(SCHEMA)


@contextmanager
def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def rows(con, sql, params=()):
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def row(con, sql, params=()):
    r = con.execute(sql, params).fetchone()
    return dict(r) if r else None


def get_meta(key, default=None):
    with connect() as con:
        r = row(con, "SELECT value FROM meta WHERE key=?", (key,))
    return r["value"] if r else default


def set_meta(key, value):
    with connect() as con:
        con.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
