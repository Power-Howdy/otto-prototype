"""Agent tools. Each returns (result for the model, UI events for the browser).

Every tool re-applies the access policy for the current visitor. The model only ever names ids;
it never supplies client names, numbers or file paths.
"""
from __future__ import annotations

from typing import Any

from ..access.policy import AccessPolicy, CaseStudyView
from ..charts import ChartError, build_chart, pricing_chart
from ..content import Content
from ..knowledge.provider import KnowledgeProvider
from . import copy
from .session import OFFERINGS, Session

TOOLS: list[dict] = [
    {
        "name": "search_knowledge",
        "description": "Search /prompt's approved case studies and knowledge base (offerings, pricing approach, "
                       "FAQ, awards, team). Always search before answering anything about /prompt or its work. "
                       "Results are already filtered for what this visitor may see.",
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What to look for, in plain words."},
            "sector": {"type": "string", "description": "Optional filter, e.g. Pharma, CPG, Oncology."},
            "offering": {"type": "string", "enum": OFFERINGS},
        }, "required": ["query"]},
    },
    {
        "name": "show_chart",
        "description": "Draw a chart of one approved metric from a case study returned by search_knowledge. "
                       "The server supplies the numbers. Headline: one short takeaway; use only numbers from the metric.",
        "input_schema": {"type": "object", "properties": {
            "case_study_id": {"type": "string"},
            "metric_id": {"type": "string"},
            "chart_type": {"type": "string", "enum": ["bar", "line", "stat"]},
            "headline": {"type": "string"},
        }, "required": ["case_study_id", "metric_id", "chart_type"]},
    },
    {
        "name": "show_pricing_chart",
        "description": "Show the approved illustrative $50k / $100k / $150k pricing range chart.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "share_pdf",
        "description": "Put an approved PDF on screen. Use an asset id listed on a case study returned by search_knowledge.",
        "input_schema": {"type": "object", "properties": {"asset_id": {"type": "string"}}, "required": ["asset_id"]},
    },
    {
        "name": "play_video",
        "description": "Play an approved video case study inline, optionally from a named chapter.",
        "input_schema": {"type": "object", "properties": {
            "asset_id": {"type": "string"}, "chapter_title": {"type": "string"}}, "required": ["asset_id"]},
    },
    {
        "name": "offer_verification",
        "description": "Show the work-email form that lets the visitor unlock client names.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "offer_meeting",
        "description": "Show the meeting booking form for the visitor's /prompt lead.",
        "input_schema": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]},
    },
    {
        "name": "request_handoff",
        "description": "Alert the BD team that this visitor needs a human (question Otto can't answer).",
        "input_schema": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]},
    },
]
for _t in TOOLS:
    _t["eager_input_streaming"] = True  # inputs are validated in Toolbox.execute


def card(v: CaseStudyView) -> dict:
    return {"id": v.id, "title": v.title, "client": v.client, "brand": v.brand, "named": v.named,
            "sector": f"{v.sector} · {v.sub_sector}" if v.sub_sector else v.sector,
            "offerings": v.offerings, "outcome": v.outcome,
            "assets": [{"id": a.id, "type": a.type, "title": a.title} for a in v.assets]}


def view_for_model(v: CaseStudyView) -> dict:
    d = v.model_dump(exclude={"content_version"})
    d["metrics"] = [{"id": m.id, "label": m.label, "unit": m.unit, "value": m.value, "baseline": m.baseline,
                     "period": m.period, "has_series": bool(m.series)} for m in v.metrics]
    d["assets"] = [{"id": a.id, "type": a.type, "title": a.title,
                    "chapters": [c.title for c in a.chapters]} for a in v.assets]
    if v.conflict_blinded:
        d["note"] = f"Client withheld for this visitor. If you mention this case study, say: {copy.CONFLICT_EXPLANATION}"
    elif not v.named:
        d["note"] = "Client blinded. Use the descriptor only; never guess or confirm who it is."
    return d


class Toolbox:
    def __init__(self, session: Session, provider: KnowledgeProvider, policy: AccessPolicy, content: Content,
                 on_handoff=None):
        self.s = session
        self.provider = provider
        self.policy = policy
        self.content = content
        self.on_handoff = on_handoff

    # -- helpers --
    def _visible_view(self, case_study_id: str) -> CaseStudyView | None:
        return self.provider.get_case_study(case_study_id, self.s.ctx)

    def _asset_view(self, asset_id: str):
        for v in self.policy.visible_views(self.s.ctx):
            for a in v.assets:
                if a.id == asset_id:
                    return v, a
        return None, None

    @staticmethod
    def _str(args: dict, key: str, required: bool = True) -> str | None:
        val = args.get(key)
        if val is None and not required:
            return None
        if not isinstance(val, str) or (required and not val.strip()):
            raise ValueError(f"'{key}' must be a non-empty string")
        return val

    # -- dispatcher --
    def execute(self, name: str, args: Any) -> tuple[dict, list[dict]]:
        if not isinstance(args, dict):
            return {"error": "INVALID_JSON"}, []
        try:
            fn = getattr(self, f"t_{name}")
        except AttributeError:
            return {"error": f"unknown tool {name}"}, []
        try:
            return fn(args)
        except ValueError as e:
            return {"error": str(e)}, []

    # -- tools --
    def t_search_knowledge(self, args: dict):
        query = self._str(args, "query")
        sector = self._str(args, "sector", required=False)
        offering = self._str(args, "offering", required=False)
        res = self.provider.search(query, self.s.ctx, sector=sector, offering=offering)
        events = []
        if res.case_studies:
            self.s.focus = [v.id for v in res.case_studies]
        for v in res.case_studies:
            self.s.last_views[v.id] = v
            self.s.stats.case_studies.add(v.id)
            self.s.stats.offerings.update(v.offerings)
            if v.conflict_blinded:
                self.s.stats.conflict_blinded = True
        if res.case_studies:
            events.append({"type": "cards", "items": [card(v) for v in res.case_studies]})
        if any(k.topic == "pricing" for k in res.kb):
            self.s.stats.pricing_interest = True
        result = {"case_studies": [view_for_model(v) for v in res.case_studies],
                  "knowledge": [{"id": k.id, "title": k.title, "text": k.text} for k in res.kb]}
        if res.empty:
            result["note"] = "Nothing approved matches. Say you don't have that and offer a human."
        return result, events

    def t_show_chart(self, args: dict):
        cid = self._str(args, "case_study_id")
        v = self._visible_view(cid)
        if not v:
            return {"error": "case study not available"}, []
        try:
            spec = build_chart(v, self._str(args, "metric_id"), args.get("chart_type", "bar"),
                               args.get("headline") if isinstance(args.get("headline"), str) else None)
        except ChartError as e:
            return {"error": str(e)}, []
        self.s.stats.charts.append(f"{cid}:{spec.metric_id}")
        return ({"shown": True, "headline": spec.headline,
                 "points": [p.model_dump() for p in spec.points], "unit": spec.unit},
                [{"type": "chart", "spec": spec.model_dump()}])

    def t_show_pricing_chart(self, args: dict):
        spec = pricing_chart()
        self.s.stats.pricing_interest = True
        self.s.stats.charts.append("pricing")
        return {"shown": True, "headline": spec.headline}, [{"type": "chart", "spec": spec.model_dump()}]

    def t_share_pdf(self, args: dict):
        aid = self._str(args, "asset_id")
        v, a = self._asset_view(aid)
        if not a or a.type != "pdf":
            return {"error": "That PDF isn't available to this visitor."}, []
        self.s.stats.pdfs.add(aid)
        return ({"shown": True, "title": a.title},
                [{"type": "pdf", "asset": {"id": a.id, "title": a.title, "description": a.description,
                                           "pages": a.pages, "url": f"/assets/{a.id}?session={self.s.id}"}}])

    def t_play_video(self, args: dict):
        aid = self._str(args, "asset_id")
        v, a = self._asset_view(aid)
        if not a or a.type != "video":
            return {"error": "That video isn't available to this visitor."}, []
        start = 0
        chapter = args.get("chapter_title")
        if isinstance(chapter, str):
            for c in a.chapters:
                if chapter.lower() in c.title.lower():
                    start = c.start_seconds
        self.s.stats.videos.add(aid)
        asset = self.content.assets[aid]
        return ({"shown": True, "title": a.title, "start_seconds": start},
                [{"type": "video", "asset": {"id": a.id, "title": a.title, "url": asset.url or "",
                                             "transcript": a.transcript, "start": start,
                                             "chapters": [c.model_dump() for c in a.chapters]}}])

    def t_offer_verification(self, args: dict):
        if self.s.ctx.verified:
            return {"shown": False, "note": "Visitor already verified."}, []
        self.s.verify_offered = True
        return {"shown": True}, [{"type": "action", "action": "verify"}]

    def t_offer_meeting(self, args: dict):
        self.s.stats.meeting_requested = True
        return {"shown": True}, [{"type": "action", "action": "meeting"}]

    def t_request_handoff(self, args: dict):
        reason = self._str(args, "reason")
        self.s.stats.handoffs.append(reason[:200])
        if self.on_handoff:
            self.on_handoff(self.s, reason)
        return {"done": True}, [{"type": "action", "action": "meeting"}]
