"""Single SQLite database for verification, audit, outbox, transcripts and admin switches.

The production build would use Postgres (pgvector + full-text); the tables map 1:1.
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS verification (
  email TEXT PRIMARY KEY,
  code_hash TEXT,
  salt TEXT,
  code_expires_at REAL,
  attempts INTEGER DEFAULT 0,
  created_at REAL
);
CREATE TABLE IF NOT EXISTS rate_events (
  key TEXT, kind TEXT, at REAL
);
CREATE INDEX IF NOT EXISTS rate_idx ON rate_events(key, kind, at);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at REAL, session_id TEXT, email TEXT, company TEXT, classification TEXT,
  tier INTEGER, case_study TEXT, decision TEXT, rule TEXT, content_version INTEGER
);
CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT, payload TEXT, status TEXT DEFAULT 'pending',
  attempts INTEGER DEFAULT 0, next_attempt_at REAL, created_at REAL, last_error TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, created_at REAL, last_at REAL, ctx TEXT, ended INTEGER DEFAULT 0,
  summary TEXT
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, at REAL, role TEXT, content TEXT, events TEXT
);
CREATE TABLE IF NOT EXISTS switches (
  key TEXT PRIMARY KEY, value TEXT
);
CREATE TABLE IF NOT EXISTS dev_mailbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, to_addr TEXT, subject TEXT, body TEXT
);
"""


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            if self.path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)

    def execute(self, sql: str, params: tuple | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, params)

    def query(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    def switch(self, key: str, default: str = "") -> str:
        row = self.one("SELECT value FROM switches WHERE key=?", (key,))
        return row["value"] if row else default

    def set_switch(self, key: str, value: str) -> None:
        self.execute("INSERT INTO switches(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, value))
