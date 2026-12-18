"""Loads approved content (case studies, assets, KB, companies) from the seed folder.

Stand-in for the SharePoint ingestion pipeline: in the real build, records are extracted by an LLM,
approved by a human in the asset library, then versioned here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from .config import SEED_DIR
from .models import Asset, CaseStudy, Company, KBDoc


@dataclass
class Content:
    case_studies: dict[str, CaseStudy]
    assets: dict[str, Asset]
    kb: dict[str, KBDoc]
    companies: list[Company]
    sector_default_competitors: dict[str, list[str]]
    free_domains: set[str]
    disposable_domains: set[str]
    _by_domain: dict[str, Company] = field(default_factory=dict)
    _by_name: dict[str, Company] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for c in self.companies:
            self._by_name[c.name.lower()] = c
            for d in c.domains:
                self._by_domain[d.lower()] = c

    def company_for_domain(self, domain: str) -> Company | None:
        domain = domain.lower()
        # exact match, then walk up subdomains (mail.veridian.test -> veridian.test)
        parts = domain.split(".")
        for i in range(len(parts) - 1):
            hit = self._by_domain.get(".".join(parts[i:]))
            if hit:
                return hit
        return None

    def company(self, name: str) -> Company | None:
        return self._by_name.get(name.lower())

    def family(self, name: str) -> set[str]:
        """Company + parent + every company sharing that parent + children. Lower-cased."""
        names = {name.lower()}
        c = self.company(name)
        root = (c.parent if c and c.parent else name).lower()
        names.add(root)
        for other in self.companies:
            if other.parent and other.parent.lower() == root:
                names.add(other.name.lower())
        return names

    def competitors_for(self, cs: CaseStudy) -> list[str]:
        if cs.competitor_list:
            return cs.competitor_list
        return self.sector_default_competitors.get(f"{cs.sector}/{cs.sub_sector}", [])

    def all_identifying_names(self) -> set[str]:
        """Every client/brand/parent name across all case studies (and their companies' families)."""
        out: set[str] = set()
        for cs in self.case_studies.values():
            out.update(cs.identifying_names())
        return out


def _read(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8")) or []


@lru_cache(maxsize=4)
def load_content(seed_dir: str = str(SEED_DIR)) -> Content:
    d = Path(seed_dir)
    domains = _read(d / "domains.yaml")
    return Content(
        case_studies={c["id"]: CaseStudy(**c) for c in _read(d / "case_studies.yaml")},
        assets={a["id"]: Asset(**a) for a in _read(d / "assets.yaml")},
        kb={k["id"]: KBDoc(**k) for k in _read(d / "kb.yaml")},
        companies=[Company(**c) for c in domains["companies"]],
        sector_default_competitors=domains.get("sector_default_competitors", {}),
        free_domains=set(domains.get("free_email_domains", [])),
        disposable_domains=set(domains.get("disposable_email_domains", [])),
    )
