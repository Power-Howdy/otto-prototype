"""Per-visitor session state and the signals that feed BD summaries and the HubSpot intent score."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..models import AccessContext

OFFERINGS = ["Augmented Intelligence", "Brand PR", "Campaign & Content", "Corporate Communications",
             "Frictionless Media"]


@dataclass
class Stats:
    questions: int = 0
    topics: set[str] = field(default_factory=set)
    offerings: set[str] = field(default_factory=set)
    case_studies: set[str] = field(default_factory=set)
    pdfs: set[str] = field(default_factory=set)
    videos: set[str] = field(default_factory=set)
    charts: list[str] = field(default_factory=list)
    pricing_interest: bool = False
    meeting_requested: bool = False
    meeting_booked: bool = False
    materials_sent: bool = False
    handoffs: list[str] = field(default_factory=list)
    conflict_blinded: bool = False

    def intent_score(self, verified: bool) -> int:
        score = min(self.questions, 8) * 5
        score += 15 if verified else 0
        score += 20 if self.pricing_interest else 0
        score += 10 if "team" in self.topics or "timing" in self.topics else 0
        score += 30 if self.meeting_requested else 0
        score += 20 if self.meeting_booked else 0
        score += 5 * min(len(self.pdfs) + len(self.videos), 3)
        return min(score, 100)


@dataclass
class Session:
    id: str
    ctx: AccessContext
    created_at: float = field(default_factory=time.time)
    last_at: float = field(default_factory=time.time)
    history: list = field(default_factory=list)      # Claude message history
    transcript: list[dict] = field(default_factory=list)
    stats: Stats = field(default_factory=Stats)
    verify_offered: bool = False
    conflict_explained: set[str] = field(default_factory=set)
    last_views: dict = field(default_factory=dict)   # case_study_id -> CaseStudyView shown this session
    focus: list[str] = field(default_factory=list)   # case study ids from the latest search, best first
    pending_offer: str | None = None                 # what Otto last offered ("chart", "pdf") for "yes" replies
    lead_email: str | None = None                   # any work email captured (verify, meeting, materials)
    ended: bool = False
    alerted_start: bool = False

    def tag(self, text: str) -> None:
        t = text.lower()
        rules = {
            "pricing": ("price", "pricing", "cost", "fee", "budget", "charge", "rate card"),
            "team": ("team", "who would", "people", "staff"),
            "timing": ("timeline", "timing", "when could", "how fast", "start"),
            "compliance": ("mlr", "compliance", "regulatory", "review"),
            "ai": ("ai ", "augmented", "artificial intelligence"),
        }
        for topic, words in rules.items():
            if any(w in t for w in words):
                self.stats.topics.add(topic)
        if "pricing" in self.stats.topics:
            self.stats.pricing_interest = True
        for o in OFFERINGS:
            if o.lower().split()[0] in t:
                self.stats.offerings.add(o)
