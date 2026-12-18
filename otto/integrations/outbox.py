"""Persistent outbox: every CRM write, email and alert goes through here (PRD §11 Rules).

'No email is ever dropped': jobs are stored in SQLite before any network call, retried with
exponential backoff for up to 24 hours, then marked dead and raised to the admin.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Callable

from ..db import DB

log = logging.getLogger("otto.outbox")
MAX_AGE_SECONDS = 24 * 3600


class Outbox:
    def __init__(self, db: DB, on_dead: Callable[[dict], None] | None = None):
        self.db = db
        self.handlers: dict[str, Callable[[dict], None]] = {}
        self.on_dead = on_dead
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def register(self, kind: str, handler: Callable[[dict], None]) -> None:
        self.handlers[kind] = handler

    def enqueue(self, kind: str, payload: dict) -> int:
        now = time.time()
        cur = self.db.execute("INSERT INTO outbox(kind,payload,status,attempts,next_attempt_at,created_at)"
                              " VALUES(?,?, 'pending', 0, ?, ?)", (kind, json.dumps(payload), now, now))
        self._wake.set()
        return cur.lastrowid

    def process_due(self, now: float | None = None) -> int:
        now = now or time.time()
        rows = self.db.query("SELECT * FROM outbox WHERE status='pending' AND next_attempt_at<=? ORDER BY id LIMIT 50",
                             (now,))
        done = 0
        for r in rows:
            handler = self.handlers.get(r["kind"])
            payload = json.loads(r["payload"])
            try:
                if handler is None:
                    raise RuntimeError(f"no handler for {r['kind']}")
                handler(payload)
                self.db.execute("UPDATE outbox SET status='done', attempts=attempts+1 WHERE id=?", (r["id"],))
                done += 1
            except Exception as e:  # noqa: BLE001 - any failure is retried
                attempts = r["attempts"] + 1
                if now - r["created_at"] >= MAX_AGE_SECONDS:
                    self.db.execute("UPDATE outbox SET status='dead', attempts=?, last_error=? WHERE id=?",
                                    (attempts, str(e)[:500], r["id"]))
                    log.error("outbox job %s (%s) dead after 24h: %s", r["id"], r["kind"], e)
                    if self.on_dead:
                        self.on_dead({"id": r["id"], "kind": r["kind"], "error": str(e)[:300]})
                else:
                    delay = min(300, 2 ** attempts)
                    self.db.execute("UPDATE outbox SET attempts=?, next_attempt_at=?, last_error=? WHERE id=?",
                                    (attempts, now + delay, str(e)[:500], r["id"]))
                    log.warning("outbox job %s (%s) failed, retry in %ss: %s", r["id"], r["kind"], delay, e)
        return done

    def start(self, interval: float = 1.0) -> None:
        if self._thread:
            return

        def loop():
            while not self._stop.is_set():
                try:
                    self.process_due()
                except Exception:  # noqa: BLE001
                    log.exception("outbox loop error")
                self._wake.wait(interval)
                self._wake.clear()

        self._thread = threading.Thread(target=loop, name="otto-outbox", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def stats(self) -> dict:
        rows = self.db.query("SELECT status, COUNT(*) n FROM outbox GROUP BY status")
        return {r["status"]: r["n"] for r in rows}
