"""Email, Teams alerts and calendar adapters, each with a real and a mock implementation."""
from __future__ import annotations

import datetime as dt
import logging
import secrets
import smtplib
import time
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import httpx

from ..db import DB

log = logging.getLogger("otto.messaging")


# ---------- Email ----------
class ConsoleMailer:
    """Dev mailer: logs the email and stores it for the /dev/mailbox page."""

    def __init__(self, db: DB):
        self.db = db

    def send(self, to: str, subject: str, body: str) -> None:
        self.db.execute("INSERT INTO dev_mailbox(at,to_addr,subject,body) VALUES(?,?,?,?)",
                        (time.time(), to, subject, body))
        log.info("[console mail] to=%s subject=%s\n%s", to, subject, body)


class SMTPMailer:
    def __init__(self, host: str, port: int, user: str, password: str, sender: str):
        self.host, self.port, self.user, self.password, self.sender = host, port, user, password, sender

    def send(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.sender, to, subject
        msg.set_content(body)
        with smtplib.SMTP(self.host, self.port, timeout=15) as s:
            s.starttls()
            if self.user:
                s.login(self.user, self.password)
            s.send_message(msg)


# ---------- Teams ----------
class ConsoleAlerts:
    def __init__(self):
        self.sent: list[dict] = []

    def send(self, title: str, facts: dict, text: str = "") -> None:
        self.sent.append({"title": title, "facts": facts, "text": text})
        log.info("[teams alert] %s | %s | %s", title, facts, text)


class TeamsWebhookAlerts:
    def __init__(self, url: str):
        self.url = url

    def send(self, title: str, facts: dict, text: str = "") -> None:
        card = {"@type": "MessageCard", "@context": "http://schema.org/extensions", "summary": title,
                "themeColor": "111111", "title": title,
                "sections": [{"facts": [{"name": k, "value": str(v)} for k, v in facts.items()], "text": text}]}
        r = httpx.post(self.url, json=card, timeout=10)
        if r.status_code >= 400:
            raise RuntimeError(f"Teams webhook {r.status_code}: {r.text[:200]}")


# ---------- Calendar ----------
class MockCalendar:
    """Stand-in for Microsoft Graph free/busy + event creation (needs /prompt's M365 tenant)."""

    tz = ZoneInfo("America/New_York")

    def __init__(self):
        self.booked: list[dict] = []

    def slots(self, owner: str | None, count: int = 4) -> list[str]:
        day = dt.datetime.now(self.tz).replace(minute=0, second=0, microsecond=0)
        out: list[str] = []
        taken = {b["slot"] for b in self.booked}
        while len(out) < count:
            day += dt.timedelta(days=1)
            if day.weekday() >= 5:
                continue
            for hour in (10, 14):
                s = day.replace(hour=hour).isoformat()
                if s not in taken and len(out) < count:
                    out.append(s)
        return out

    def book(self, owner: str | None, slot: str, attendee_email: str, subject: str) -> dict:
        if slot not in self.slots(owner, count=20):
            raise ValueError("That slot is no longer available.")
        ev = {"id": secrets.token_hex(6), "slot": slot, "owner": owner, "attendee": attendee_email,
              "subject": subject, "join_url": f"https://teams.example/meet/{secrets.token_hex(4)}"}
        self.booked.append(ev)
        return ev
