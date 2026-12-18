"""Builds AccessContext from a verified email (shared by API, evals and tests)."""
from __future__ import annotations

from ..models import AccessContext
from .enrichment import Enricher


def apply_verified_email(ctx: AccessContext, email: str, enricher: Enricher) -> AccessContext:
    domain = email.rsplit("@", 1)[1].lower()
    r = enricher.resolve(domain)
    return ctx.model_copy(update={
        "email": email.lower(),
        "verified": True,
        "company": r.company,
        "company_family": r.family,
        "classification": r.classification,
    })
