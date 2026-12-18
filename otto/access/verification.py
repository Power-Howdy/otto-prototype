"""Work-email verification: one password per person (PRD §4, FR-17, D10).

- Rejects malformed, free and disposable domains.
- Issues a 6-digit code (stored hashed), valid for return visits for 30 days.
- Rate-limits code requests and guesses per email and per session.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from dataclasses import dataclass

from ..config import Settings
from ..content import Content
from ..db import DB

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}$")


class VerificationError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class Issued:
    email: str
    domain: str
    code: str  # returned only so the mailer can send it; never sent to the browser


def normalize(email: str) -> str:
    return email.strip().lower()


class VerificationService:
    def __init__(self, db: DB, content: Content, settings: Settings):
        self.db = db
        self.content = content
        self.s = settings

    # ---- validation ----
    def check_email(self, email: str) -> str:
        email = normalize(email)
        if not EMAIL_RE.match(email):
            raise VerificationError("invalid", "That doesn't look like an email address. Could you check it?")
        domain = email.rsplit("@", 1)[1]
        if domain in self.content.free_domains:
            raise VerificationError("free_domain", "I need a company email address for this, not a personal one. Could you use your work email?")
        if domain in self.content.disposable_domains:
            raise VerificationError("disposable_domain", "I can't use a temporary email address. Could you use your work email?")
        return domain

    # ---- rate limiting ----
    def _rate(self, key: str, kind: str, limit: int) -> None:
        now = time.time()
        window = now - self.s.rate_window_minutes * 60
        n = self.db.one("SELECT COUNT(*) n FROM rate_events WHERE key=? AND kind=? AND at>?", (key, kind, window))["n"]
        if n >= limit:
            raise VerificationError("rate_limited", "Too many attempts. Please wait a few minutes and try again.")
        self.db.execute("INSERT INTO rate_events(key,kind,at) VALUES(?,?,?)", (key, kind, now))

    # ---- issue / confirm ----
    def issue(self, email: str, session_id: str) -> Issued:
        email = normalize(email)
        domain = self.check_email(email)
        self._rate(f"email:{email}", "request", self.s.max_code_requests)
        self._rate(f"session:{session_id}", "request", self.s.max_code_requests * 2)
        code = f"{secrets.randbelow(10**6):06d}"
        salt = secrets.token_hex(8)
        self.db.execute(
            "INSERT INTO verification(email,code_hash,salt,code_expires_at,attempts,created_at) VALUES(?,?,?,?,0,?)"
            " ON CONFLICT(email) DO UPDATE SET code_hash=excluded.code_hash, salt=excluded.salt,"
            " code_expires_at=excluded.code_expires_at, attempts=0",
            (email, self._hash(code, salt), salt, time.time() + self.s.code_ttl_days * 86400, time.time()),
        )
        return Issued(email, domain, code)

    def confirm(self, email: str, code: str, session_id: str) -> str:
        """Returns the verified domain, or raises."""
        email = normalize(email)
        code = re.sub(r"\D", "", code or "")
        self._rate(f"email:{email}", "attempt", self.s.max_code_attempts)
        self._rate(f"session:{session_id}", "attempt", self.s.max_code_attempts * 2)
        row = self.db.one("SELECT * FROM verification WHERE email=?", (email,))
        if not row or row["code_expires_at"] < time.time():
            raise VerificationError("expired", "That password has expired. I can send you a new one.")
        if not hmac.compare_digest(row["code_hash"], self._hash(code, row["salt"])):
            raise VerificationError("wrong_code", "That password doesn't match. Please check the email and try again.")
        return email.rsplit("@", 1)[1]

    @staticmethod
    def _hash(code: str, salt: str) -> str:
        return hashlib.sha256(f"{salt}:{code}".encode()).hexdigest()
