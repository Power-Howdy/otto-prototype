"""Content schema (PRD §7) and access context (PRD §3-4)."""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class Tier(int, Enum):
    PUBLIC = 0   # T0 - blinded
    VERIFIED = 1  # T1 - named, subject to conflict check
    DEEP = 2      # T2 - deeper data, microsite "Deep" links only


class Classification(str, Enum):
    CLIENT_SIDE = "client_side"
    AGENCY = "agency"
    NON_CORPORATE = "non_corporate"


class Metric(BaseModel):
    id: str
    label: str                       # e.g. "Share of voice"
    unit: str = ""                   # "%", "M", "x" ...
    value: float
    baseline: float | None = None
    period: str = ""                 # "6 months, 2025"
    series: list[tuple[str, float]] | None = None  # for line charts
    tier: Tier = Tier.VERIFIED       # minimum tier that may see this number
    approved_external: bool = True   # not approved => never shown or charted
    chartable: bool = True


class Chapter(BaseModel):
    title: str
    start_seconds: int


class Asset(BaseModel):
    id: str
    type: Literal["pdf", "video"]
    title: str
    description: str = ""
    pages: int | None = None
    tier: Tier = Tier.VERIFIED       # minimum tier for this (named) asset
    named: bool = True               # True = shows the client; False = blinded cut
    blinded_variant_id: str | None = None
    file: str | None = None          # path under data/assets for PDFs
    url: str | None = None           # Vimeo embed URL for video
    transcript: str = ""
    chapters: list[Chapter] = Field(default_factory=list)
    approved: bool = True


class BlindedVersion(BaseModel):
    title: str
    challenge: str
    approach: str
    outcome: str


class CaseStudy(BaseModel):
    id: str
    title: str
    year: int
    client_name: str
    client_descriptor: str           # "a top-10 pharma company"
    brand_name: str | None = None
    brand_descriptor: str | None = None
    sector: str                      # "Pharma" | "CPG" | ...
    sub_sector: str = ""             # "Oncology", "Home care" ...
    offerings: list[str]
    challenge: str
    approach: str
    outcome: str
    tier: Tier = Tier.VERIFIED       # minimum tier for the named version
    client_approval_on_file: bool = False  # cleared for named use?
    never_in_agent: bool = False
    client_domains: list[str] = Field(default_factory=list)
    client_parent_company: str | None = None
    competitor_list: list[str] = Field(default_factory=list)  # empty => sector default
    blinded: BlindedVersion
    metrics: list[Metric] = Field(default_factory=list)
    assets: list[str] = Field(default_factory=list)
    owner: str = ""
    last_reviewed: str = ""
    version: int = 1

    def identifying_names(self) -> list[str]:
        names = [self.client_name]
        if self.brand_name:
            names.append(self.brand_name)
        if self.client_parent_company:
            names.append(self.client_parent_company)
        return names


class KBDoc(BaseModel):
    """Approved non-case-study content: offerings, pricing approach, FAQ, awards..."""
    id: str
    title: str
    text: str
    topic: str = "general"
    version: int = 1


class Company(BaseModel):
    name: str
    domains: list[str]
    parent: str | None = None
    classification: Classification
    sector: str | None = None


class AccessContext(BaseModel):
    """Everything the server knows about who is asking. Built server-side only."""
    session_id: str
    channel: Literal["public", "microsite"] = "public"
    link_id: str | None = None
    link_tier_cap: Tier = Tier.VERIFIED   # microsite "Deep" links raise this to T2
    prospect_company: str | None = None   # from link metadata (greeting only - never unlocks)
    sector_hint: str | None = None
    bd_owner: str | None = None
    featured: list[str] = Field(default_factory=list)
    email: str | None = None
    verified: bool = False
    company: str | None = None
    company_family: list[str] = Field(default_factory=list)  # company + parent + siblings/subsidiaries
    classification: Classification | None = None

    @property
    def tier(self) -> Tier:
        if self.verified and self.classification == Classification.CLIENT_SIDE:
            return self.link_tier_cap
        return Tier.PUBLIC
