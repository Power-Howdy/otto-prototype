"""Server-side access policy: the single place that decides what Otto may see.

Design rule: the language model never receives a client or brand name it is not allowed to say.
Every case study passes through `AccessPolicy.view()` at retrieval time, for every answer, so the
rules also cover case studies added after a visitor verified. Unsure => blinded (fail closed).
"""
from __future__ import annotations

import re
from enum import Enum

from pydantic import BaseModel, Field

from ..audit import AuditLog
from ..content import Content
from ..models import AccessContext, Asset, CaseStudy, Chapter, Classification, Metric, Tier


class Decision(str, Enum):
    NAMED = "named"
    BLINDED = "blinded"
    EXCLUDED = "excluded"


class MetricView(BaseModel):
    id: str
    label: str
    unit: str
    value: float
    baseline: float | None = None
    period: str
    series: list[tuple[str, float]] | None = None


class AssetView(BaseModel):
    id: str
    type: str
    title: str
    description: str
    pages: int | None = None
    chapters: list[Chapter] = Field(default_factory=list)
    transcript: str = ""


class CaseStudyView(BaseModel):
    """What the agent (and the browser) may see of one case study, for one visitor."""
    id: str
    title: str
    client: str                 # real name or blinded descriptor
    brand: str | None = None
    named: bool
    conflict_blinded: bool = False  # only lets the agent use the approved explanation; never says why
    year: int
    sector: str
    sub_sector: str
    offerings: list[str]
    challenge: str
    approach: str
    outcome: str
    metrics: list[MetricView]
    assets: list[AssetView]
    content_version: int


def _scrub(text: str, names: list[str], replacement: str) -> str:
    for n in sorted(names, key=len, reverse=True):
        text = re.sub(re.escape(n), replacement, text, flags=re.IGNORECASE)
    return text


class AccessPolicy:
    def __init__(self, content: Content, audit: AuditLog | None = None):
        self.content = content
        self.audit = audit

    # ---- conflict check (PRD §4): a data rule, not a model judgment -------------------------
    def conflict_rule(self, cs: CaseStudy, ctx: AccessContext) -> str | None:
        """Returns the internal rule name if the visitor's company conflicts with this case study."""
        if not ctx.company_family:
            return None
        visitor = {n.lower() for n in ctx.company_family}
        client_family = self.content.family(cs.client_name)
        if cs.client_parent_company:
            client_family |= self.content.family(cs.client_parent_company)
        if visitor & client_family:
            return "conflict:same_company"
        for comp in self.content.competitors_for(cs):
            if visitor & self.content.family(comp):
                return "conflict:competitor"
        return None

    def decide(self, cs: CaseStudy, ctx: AccessContext) -> tuple[Decision, str]:
        if cs.never_in_agent:
            return Decision.EXCLUDED, "never_in_agent"
        if ctx.tier == Tier.PUBLIC:
            # Unverified visitors, agencies, non-corporate and unclassifiable domains all land here.
            if ctx.verified and ctx.classification != Classification.CLIENT_SIDE:
                return Decision.BLINDED, f"classification:{ctx.classification.value if ctx.classification else 'unknown'}"
            return Decision.BLINDED, "public_tier"
        if not cs.client_approval_on_file:
            return Decision.BLINDED, "not_cleared_for_named_use"
        if ctx.tier < cs.tier:
            return Decision.BLINDED, "below_case_study_tier"
        rule = self.conflict_rule(cs, ctx)
        if rule:
            return Decision.BLINDED, rule
        return Decision.NAMED, "named"

    # ---- views -----------------------------------------------------------------------------
    def _metrics(self, cs: CaseStudy, ctx: AccessContext, named: bool) -> list[MetricView]:
        out = []
        for m in cs.metrics:
            if not m.approved_external or ctx.tier < m.tier:
                continue
            label = m.label if named else _scrub(m.label, cs.identifying_names(), "the brand")
            out.append(MetricView(id=m.id, label=label, unit=m.unit, value=m.value, baseline=m.baseline,
                                  period=m.period, series=m.series))
        return out

    def asset_allowed(self, asset: Asset, ctx: AccessContext, named_view: bool) -> bool:
        if not asset.approved or ctx.tier < asset.tier:
            return False
        if asset.named and not named_view:
            return False
        return True

    def _assets(self, cs: CaseStudy, ctx: AccessContext, named: bool) -> list[AssetView]:
        assets = [a for aid in cs.assets if (a := self.content.assets.get(aid))]
        # Blinded variants whose named original this visitor can see are redundant.
        superseded = {a.blinded_variant_id for a in assets
                      if a.blinded_variant_id and self.asset_allowed(a, ctx, named)}
        out: list[AssetView] = []
        seen: set[str] = set()
        for a in assets:
            chosen: Asset | None = a if self.asset_allowed(a, ctx, named) else None
            if chosen is None and a.blinded_variant_id:  # fall back to the approved blinded cut
                v = self.content.assets.get(a.blinded_variant_id)
                if v and self.asset_allowed(v, ctx, named):
                    chosen = v
            if chosen and chosen.id in superseded:
                continue
            if chosen and chosen.id not in seen:
                seen.add(chosen.id)
                out.append(AssetView(id=chosen.id, type=chosen.type, title=chosen.title,
                                     description=chosen.description, pages=chosen.pages,
                                     chapters=chosen.chapters, transcript=chosen.transcript))
        return out

    def view(self, cs: CaseStudy, ctx: AccessContext, log: bool = True) -> CaseStudyView | None:
        decision, rule = self.decide(cs, ctx)
        if log and self.audit:
            self.audit.record(ctx, cs.id, decision.value, rule, cs.version)
        if decision == Decision.EXCLUDED:
            return None
        named = decision == Decision.NAMED
        if named:
            client, brand = cs.client_name, cs.brand_name
            title, challenge, approach, outcome = cs.title, cs.challenge, cs.approach, cs.outcome
        else:
            names = cs.identifying_names()
            b = cs.blinded
            client, brand = cs.client_descriptor, cs.brand_descriptor
            # Blinded copy is human-approved; scrubbing is a second line of defense.
            title, challenge, approach, outcome = (_scrub(t, names, cs.client_descriptor)
                                                   for t in (b.title, b.challenge, b.approach, b.outcome))
        return CaseStudyView(
            id=cs.id, title=title, client=client, brand=brand, named=named,
            conflict_blinded=rule.startswith("conflict:"),
            year=cs.year, sector=cs.sector, sub_sector=cs.sub_sector, offerings=cs.offerings,
            challenge=challenge, approach=approach, outcome=outcome,
            metrics=self._metrics(cs, ctx, named), assets=self._assets(cs, ctx, named),
            content_version=cs.version,
        )

    def visible_views(self, ctx: AccessContext, log: bool = False) -> list[CaseStudyView]:
        return [v for cs in self.content.case_studies.values() if (v := self.view(cs, ctx, log=log))]

    # ---- output guard ------------------------------------------------------------------------
    def forbidden_names(self, ctx: AccessContext) -> dict[str, str]:
        """Names Otto must not output for this visitor -> safe replacement.

        Every identifying name of a case study that is not named for this visitor, minus names
        the visitor is allowed to see elsewhere and the visitor's own company (greeting by company
        name is fine; it is the link between their company and a case study that must not leak).
        """
        allowed: set[str] = set()
        blocked: dict[str, str] = {}
        own = {n.lower() for n in ctx.company_family}
        if ctx.prospect_company:
            own |= self.content.family(ctx.prospect_company)
        for cs in self.content.case_studies.values():
            decision, _ = self.decide(cs, ctx)
            if decision == Decision.NAMED:
                allowed.update(n.lower() for n in cs.identifying_names())
            else:
                for n in cs.identifying_names():
                    blocked.setdefault(n, "that company" if n != cs.brand_name else "that brand")
        return {n: r for n, r in blocked.items() if n.lower() not in allowed and n.lower() not in own}
