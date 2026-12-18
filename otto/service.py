"""Wires everything together. One `Otto` instance per process (API, evals and tests each build one)."""
from __future__ import annotations

import logging
import secrets
import threading
import time
from pathlib import Path

from .access.context import apply_verified_email
from .access.enrichment import Enricher
from .access.policy import AccessPolicy
from .access.verification import VerificationService
from .agent import copy
from .agent.llm import ClaudeAgent, MockAgent
from .agent.orchestrator import Orchestrator
from .agent.session import Session
from .audit import AuditLog
from .config import Settings
from .content import load_content
from .db import DB
from .integrations.hubspot import HubSpotCRM, MockCRM
from .integrations.messaging import ConsoleAlerts, ConsoleMailer, MockCalendar, SMTPMailer, TeamsWebhookAlerts
from .integrations.outbox import Outbox
from .models import AccessContext, Classification

log = logging.getLogger("otto")
IDLE_END_SECONDS = 10 * 60


def _ms(t: float | None = None) -> str:
    return str(int((t or time.time()) * 1000))


class Otto:
    def __init__(self, settings: Settings, db_path: str | Path | None = None, start_workers: bool = False):
        self.s = settings
        self.content = load_content()
        self.db = DB(db_path if db_path is not None else settings.db_path)
        self.audit = AuditLog(self.db)
        self.policy = AccessPolicy(self.content, self.audit)
        from .knowledge.local_sqlite import LocalSqliteProvider
        self.provider = LocalSqliteProvider(self.content, self.policy)  # swap for RhizoProvider later
        self.enricher = Enricher(self.content, settings.hubspot_token)
        self.verification = VerificationService(self.db, self.content, settings)

        self.crm = HubSpotCRM(settings.hubspot_token, settings.hubspot_list_id) if settings.hubspot_token else MockCRM()
        self.mailer = (SMTPMailer(settings.mail_host, settings.mail_port, settings.mail_user, settings.mail_password,
                                  settings.mail_from) if settings.mail_host else ConsoleMailer(self.db))
        self.alerts = TeamsWebhookAlerts(settings.teams_webhook_url) if settings.teams_webhook_url else ConsoleAlerts()
        self.calendar = MockCalendar()

        self.outbox = Outbox(self.db, on_dead=self._outbox_dead)
        self.outbox.register("crm.upsert", self._job_upsert)
        self.outbox.register("crm.note", lambda p: self.crm.add_note(p["email"], p["body"]))
        self.outbox.register("email", lambda p: self.mailer.send(p["to"], p["subject"], p["body"]))
        self.outbox.register("teams", lambda p: self.alerts.send(p["title"], p["facts"], p.get("text", "")))

        self.agent = ClaudeAgent(settings) if settings.llm_mode == "claude" else MockAgent()
        self.orchestrator = Orchestrator(self.agent, self.provider, self.policy, self.content, self.audit,
                                         self.db, on_handoff=self._handoff)
        self.sessions: dict[str, Session] = {}
        self._lock = threading.Lock()
        if start_workers:
            self.outbox.start()
            threading.Thread(target=self._sweeper, daemon=True, name="otto-sweeper").start()

    # ---- sessions ----
    def new_session(self, ctx_fields: dict) -> Session:
        sid = secrets.token_urlsafe(16)
        ctx = AccessContext(session_id=sid, **ctx_fields)
        sess = Session(id=sid, ctx=ctx)
        with self._lock:
            self.sessions[sid] = sess
        self.db.execute("INSERT INTO sessions(id,created_at,last_at,ctx) VALUES(?,?,?,?)",
                        (sid, time.time(), time.time(), ctx.model_dump_json()))
        return sess

    def get_session(self, sid: str) -> Session | None:
        return self.sessions.get(sid)

    def killed(self, sess: Session) -> bool:
        if self.db.switch("kill:global") == "1":
            return True
        return bool(sess.ctx.link_id and self.db.switch(f"kill:link:{sess.ctx.link_id}") == "1")

    # ---- verification (PRD §4) ----
    def start_verification(self, sess: Session, email: str, consent: bool) -> None:
        issued = self.verification.issue(email, sess.id)  # raises VerificationError
        self.outbox.enqueue("email", {
            "to": issued.email, "subject": "Your Otto password",
            "body": (f"Your password for Otto is {issued.code}\n\nEnter it in the chat to see client names. "
                     f"It works on return visits for {self.s.code_ttl_days} days and only for {issued.email}.\n\n"
                     "If you didn't ask for this, you can ignore this email.\n\n/prompt")})
        # Lead capture happens now, before the password is used (PRD §11).
        self.capture_lead(sess, issued.email, "Pending verification", consent=consent)

    def confirm_verification(self, sess: Session, email: str, code: str) -> dict:
        self.verification.confirm(email, code, sess.id)  # raises VerificationError
        sess.ctx = apply_verified_email(sess.ctx, email, self.enricher)
        self.audit.record(sess.ctx, None, "verified", f"classification:{sess.ctx.classification.value}")
        self.capture_lead(sess, sess.ctx.email, "Verified")
        note = None
        if sess.ctx.classification != Classification.CLIENT_SIDE:
            note = copy.AGENCY_NOTE
        return {"verified": True, "unlocked": sess.ctx.classification == Classification.CLIENT_SIDE,
                "note": note, "contact_url": self.s.contact_us_url if note else None,
                "company": sess.ctx.company}

    # ---- HubSpot (PRD §11) ----
    def _owner(self, sess: Session) -> str | None:
        return sess.ctx.bd_owner or self.s.hubspot_public_owner_id or None

    def capture_lead(self, sess: Session, email: str, status: str | None = None, consent: bool | None = None,
                     **extra) -> None:
        sess.lead_email = sess.lead_email or email.lower()
        payload = {
            "email": email.lower(), "channel": "Microsite" if sess.ctx.channel == "microsite" else "Public site",
            "verification_status": status, "session_at": _ms(sess.created_at), "owner_id": self._owner(sess),
            "intent_score": sess.stats.intent_score(sess.ctx.verified),
            "offerings": "; ".join(sorted(sess.stats.offerings)) or None,
            "conflict_blinded": sess.stats.conflict_blinded, "pricing_interest": sess.stats.pricing_interest,
            "followup_subject": f"Follow up Otto lead ({sess.ctx.channel})",
            **{k: v for k, v in extra.items() if v not in (None, "")},
        }
        if consent is not None:
            payload["consent"] = consent
            payload["consent_at"] = _ms()
        self.outbox.enqueue("crm.upsert", payload)

    def _job_upsert(self, p: dict) -> None:
        cid, created = self.crm.upsert_contact(p)
        if created:
            self.crm.add_task(p["email"], p.get("followup_subject", "Follow up Otto lead"),
                              "New contact from Otto. See the Otto timeline note for the conversation.",
                              p.get("owner_id"))

    # ---- meetings / materials ----
    def book_meeting(self, sess: Session, form: dict) -> dict:
        email = form["email"].strip().lower()
        self.verification.check_email(email)  # same free/disposable rule
        ev = self.calendar.book(self._owner(sess), form["slot"], email, f"/prompt x {form.get('company') or 'you'}")
        sess.stats.meeting_booked = True
        sess.stats.meeting_requested = True
        first, _, last = (form.get("name") or "").strip().partition(" ")
        self.capture_lead(sess, email, consent=bool(form.get("consent")), firstname=first, lastname=last,
                          jobtitle=form.get("role"))
        self.outbox.enqueue("email", {"to": email, "subject": "Your meeting with /prompt",
                                      "body": f"You're booked for {ev['slot']} (US Eastern).\nJoin: {ev['join_url']}\n\n/prompt"})
        self._alert(sess, "Meeting booked via Otto", {"Slot": ev["slot"], "Need": form.get("need", "")})
        return ev

    def send_materials(self, sess: Session, email: str, consent: bool) -> dict:
        email = email.strip().lower()
        self.verification.check_email(email)
        views = [v for v in self.policy.visible_views(sess.ctx) if v.id in sess.stats.case_studies]
        lines = [f"- {v.title}" + "".join(f"\n  {a.title}: /assets/{a.id}" for a in v.assets if a.type == "pdf")
                 for v in views]
        body = "Here are the case studies we discussed:\n\n" + ("\n".join(lines) or "- (none yet)") + "\n\n/prompt"
        self.outbox.enqueue("email", {"to": email, "subject": "Case studies from /prompt", "body": body})
        sess.stats.materials_sent = True
        self.capture_lead(sess, email, consent=consent)
        return {"sent": True, "count": len(views)}

    # ---- BD alerts and summaries (FR-12, J4) ----
    def _alert(self, sess: Session, title: str, facts: dict) -> None:
        base = {"Who": sess.ctx.email or sess.lead_email or "Anonymous", "Company": sess.ctx.company or sess.ctx.prospect_company or "-",
                "Channel": sess.ctx.channel, "Session": sess.id}
        self.outbox.enqueue("teams", {"title": title, "facts": {**base, **facts}})

    def _handoff(self, sess: Session, reason: str) -> None:
        self._alert(sess, "Otto handoff requested", {"Reason": reason})

    def summary(self, sess: Session) -> str:
        st = sess.stats
        user_qs = [m["text"] for m in sess.transcript if m["role"] == "user"]
        angle = ("Pricing interest: lead with the outcomes-based model" if st.pricing_interest else
                 f"Lead with {sorted(st.offerings)[0]} proof" if st.offerings else "General capabilities interest")
        parts = [
            f"Otto session ({sess.ctx.channel}) - intent score {st.intent_score(sess.ctx.verified)}/100",
            f"Questions ({len(user_qs)}): " + " | ".join(q[:120] for q in user_qs[:10]),
            f"Offerings of interest: {', '.join(sorted(st.offerings)) or '-'}",
            f"Case studies shown: {', '.join(sorted(st.case_studies)) or '-'}",
            f"PDFs: {', '.join(sorted(st.pdfs)) or '-'}; videos: {', '.join(sorted(st.videos)) or '-'}; charts: {len(st.charts)}",
            f"Meeting: {'booked' if st.meeting_booked else 'requested' if st.meeting_requested else 'no'}; "
            f"materials sent: {'yes' if st.materials_sent else 'no'}",
            f"Conflict-blinded (BD only): {'yes' if st.conflict_blinded else 'no'}",
            f"Suggested follow-up angle: {angle}",
            f"Transcript: /admin/transcripts/{sess.id}",
        ]
        return "\n".join(parts)

    def end_session(self, sess: Session) -> None:
        if sess.ended or not sess.transcript:
            sess.ended = True
            return
        sess.ended = True
        text = self.summary(sess)
        self.db.execute("UPDATE sessions SET ended=1, summary=?, last_at=? WHERE id=?", (text, time.time(), sess.id))
        self._alert(sess, "Otto conversation", {"Intent": sess.stats.intent_score(sess.ctx.verified),
                                                "Questions": sess.stats.questions,
                                                "Assets": len(sess.stats.pdfs | sess.stats.videos)})
        email = sess.ctx.email or sess.lead_email
        if email:
            self.capture_lead(sess, email)  # refresh intent/offerings
            self.outbox.enqueue("crm.note", {"email": email, "body": text})

    def _sweeper(self) -> None:
        while True:
            time.sleep(30)
            now = time.time()
            for sess in list(self.sessions.values()):
                if not sess.ended and now - sess.last_at > IDLE_END_SECONDS:
                    try:
                        self.end_session(sess)
                    except Exception:  # noqa: BLE001
                        log.exception("end_session failed")

    def _outbox_dead(self, info: dict) -> None:
        try:
            self.alerts.send("Otto admin: outbox job failed for 24h", info)
        except Exception:  # noqa: BLE001
            log.error("Could not alert admin about dead job %s", info)
