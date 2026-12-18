"""Append-only audit log of every access and blinding decision (PRD §4 'Data needed', FR-22)."""
from __future__ import annotations

import time

from .db import DB
from .models import AccessContext


class AuditLog:
    def __init__(self, db: DB):
        self.db = db

    def record(self, ctx: AccessContext, case_study: str | None, decision: str, rule: str,
               content_version: int | None = None) -> None:
        self.db.execute(
            "INSERT INTO audit(at,session_id,email,company,classification,tier,case_study,decision,rule,content_version)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (time.time(), ctx.session_id, ctx.email, ctx.company,
             ctx.classification.value if ctx.classification else None, int(ctx.tier),
             case_study, decision, rule, content_version),
        )

    def recent(self, limit: int = 200) -> list[dict]:
        return [dict(r) for r in self.db.query("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))]
