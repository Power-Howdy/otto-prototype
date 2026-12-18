"""Domain -> company, family and classification (PRD §4, FR-18).

Order: /prompt override list (domains.yaml) -> HubSpot company record (if configured) -> unknown.
Unknown or low-confidence domains are NON_CORPORATE, so they stay blinded (fail closed).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import httpx

from ..content import Content
from ..models import Classification

log = logging.getLogger("otto.enrichment")


@dataclass
class EnrichmentResult:
    domain: str
    company: str | None
    family: list[str] = field(default_factory=list)
    classification: Classification = Classification.NON_CORPORATE
    source: str = "unknown"


class Enricher:
    def __init__(self, content: Content, hubspot_token: str = ""):
        self.content = content
        self.hubspot_token = hubspot_token

    def resolve(self, domain: str) -> EnrichmentResult:
        domain = domain.lower().strip()
        c = self.content.company_for_domain(domain)
        if c:
            return EnrichmentResult(domain, c.name, sorted(self.content.family(c.name)), c.classification, "override_list")
        if self.hubspot_token:
            hit = self._hubspot_lookup(domain)
            if hit:
                return hit
        return EnrichmentResult(domain, None, [], Classification.NON_CORPORATE, "unknown")

    def _hubspot_lookup(self, domain: str) -> EnrichmentResult | None:
        """Uses HubSpot company data as first external source. Classification must be set
        explicitly (custom property `otto_classification`); otherwise we fail closed."""
        try:
            r = httpx.post(
                "https://api.hubapi.com/crm/v3/objects/companies/search",
                headers={"Authorization": f"Bearer {self.hubspot_token}"},
                json={"filterGroups": [{"filters": [{"propertyName": "domain", "operator": "EQ", "value": domain}]}],
                      "properties": ["name", "domain", "otto_classification", "hs_parent_company_id"], "limit": 1},
                timeout=5,
            )
            r.raise_for_status()
            results = r.json().get("results", [])
        except httpx.HTTPError as e:
            log.warning("HubSpot company lookup failed for %s: %s", domain, e)
            return None
        if not results:
            return None
        props = results[0]["properties"]
        try:
            cls = Classification(props.get("otto_classification") or "non_corporate")
        except ValueError:
            cls = Classification.NON_CORPORATE
        name = props.get("name")
        return EnrichmentResult(domain, name, sorted(self.content.family(name)) if name else [], cls, "hubspot")
