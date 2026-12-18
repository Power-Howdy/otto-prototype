"""KnowledgeProvider: the seam that lets Otto move onto Rhizo without a rewrite (PRD §12).

Agent logic only ever calls `search()`. The local SQLite provider can be replaced by a
RhizoProvider (hybrid RAG + knowledge graph) that returns the same types. Whatever the backend,
results MUST pass through AccessPolicy before reaching the agent; that stays in Otto.
"""
from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, Field

from ..access.policy import CaseStudyView
from ..models import AccessContext, KBDoc


class SearchResult(BaseModel):
    case_studies: list[CaseStudyView] = Field(default_factory=list)
    kb: list[KBDoc] = Field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.case_studies and not self.kb


class KnowledgeProvider(Protocol):
    def search(self, query: str, ctx: AccessContext, sector: str | None = None,
               offering: str | None = None, limit: int = 3) -> SearchResult: ...

    def get_case_study(self, case_study_id: str, ctx: AccessContext) -> CaseStudyView | None: ...
