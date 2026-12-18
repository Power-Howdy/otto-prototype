"""Runs one visitor turn: agent -> tools -> output guard -> events for the browser."""
from __future__ import annotations

import json
import time
from typing import Iterator

from ..access.policy import AccessPolicy
from ..audit import AuditLog
from ..content import Content
from ..db import DB
from ..knowledge.provider import KnowledgeProvider
from . import copy
from .llm import Agent
from .redact import Redactor, StreamRedactor
from .session import Session
from .tools import Toolbox


class Orchestrator:
    def __init__(self, agent: Agent, provider: KnowledgeProvider, policy: AccessPolicy, content: Content,
                 audit: AuditLog, db: DB | None = None, on_handoff=None):
        self.agent = agent
        self.provider = provider
        self.policy = policy
        self.content = content
        self.audit = audit
        self.db = db
        self.on_handoff = on_handoff

    def respond(self, session: Session, user_text: str) -> Iterator[dict]:
        user_text = user_text.strip()[:2000]
        session.last_at = time.time()
        if len(user_text) > 3:
            session.stats.questions += 1
        session.tag(user_text)

        names = self.policy.forbidden_names(session.ctx)
        stream_guard = StreamRedactor(names)
        guard = Redactor(names)
        toolbox = Toolbox(session, self.provider, self.policy, self.content, on_handoff=self.on_handoff)
        full_text = ""
        ui_events: list[dict] = []
        verify_shown = False

        for ev in self.agent.run(session, user_text, toolbox):
            if ev["type"] == "delta":
                out = stream_guard.feed(ev["text"])
                if out:
                    full_text += out
                    yield {"type": "delta", "text": out}
                continue
            ev = json.loads(guard.redact(json.dumps(ev)))  # charts/cards: belt and braces
            if ev.get("type") == "action" and ev.get("action") == "verify":
                verify_shown = True
            ui_events.append(ev)
            yield ev
        tail = stream_guard.flush()
        if tail:
            full_text += tail
            yield {"type": "delta", "text": tail}

        # PRD §4: offer verification after 3+ substantive questions (once).
        if (not session.ctx.verified and not session.verify_offered and not verify_shown
                and session.stats.questions >= 3):
            session.verify_offered = True
            extra = "\n\n" + copy.VERIFY_OFFER
            full_text += extra
            yield {"type": "delta", "text": extra}
            ev = {"type": "action", "action": "verify"}
            ui_events.append(ev)
            yield ev

        hits = stream_guard.hits + guard.hits
        if hits:
            self.audit.record(session.ctx, None, "output_guard", f"redacted:{len(hits)}")

        session.transcript.append({"role": "user", "text": user_text, "at": time.time()})
        session.transcript.append({"role": "otto", "text": full_text, "events": ui_events, "at": time.time()})
        if self.db:
            self.db.execute("INSERT INTO messages(session_id,at,role,content,events) VALUES(?,?,?,?,?)",
                            (session.id, time.time(), "user", user_text, None))
            self.db.execute("INSERT INTO messages(session_id,at,role,content,events) VALUES(?,?,?,?,?)",
                            (session.id, time.time(), "otto", full_text, json.dumps(ui_events)))
        yield {"type": "done"}
