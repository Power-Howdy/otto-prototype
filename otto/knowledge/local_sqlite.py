"""Local knowledge store: SQLite FTS5 (BM25) + metadata filters, policy-enforced.

Two indexes on purpose:
- `blinded_idx` holds only blinded copy. Every visitor searches it.
- `full_idx` holds named copy. Its hits are kept ONLY for case studies the policy names for this
  visitor. Otherwise a public visitor typing a client name would get a matching blinded study back,
  which confirms the relationship through retrieval alone.

An embedding hook (`embed_fn`) can add vector scores for hybrid retrieval; `_rerank` is the slot
for a cross-encoder reranker. Both are no-ops in the prototype.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Callable

from ..access.policy import AccessPolicy, CaseStudyView, Decision
from ..content import Content
from ..models import AccessContext
from .provider import SearchResult

STOPWORDS = set("""a an and are as at be by can could did do does for from had has have how i in is it its
me my of on or our please show tell than that the their them there these they this to us was we what
when where which who why will with would you your about any done work worked something some like
program programs project projects thing things stuff kind type sort get got make made give
""".split())

SYNONYMS = {
    "cancer": ["oncology"], "oncology": ["cancer"], "tumor": ["oncology"],
    "rare": ["rare"], "snack": ["snacks"], "snacks": ["snack"], "food": ["snack", "cpg"],
    "reputation": ["corporate"], "pr": ["earned"], "earned": ["pr"],
    "ai": ["augmented", "intelligence"], "launch": ["launch"], "price": ["pricing"], "pricing": ["pricing"],
    "cost": ["pricing"], "fees": ["pricing"], "charge": ["pricing"], "skincare": ["personal"],
    "cleaning": ["home"], "hcp": ["hcp"], "media": ["media"],
}


def _fts_query(text: str) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 1 and w not in STOPWORDS]
    terms: list[str] = []
    for w in words:
        terms.append(w)
        terms.extend(SYNONYMS.get(w, []))
    seen = list(dict.fromkeys(terms))
    return " OR ".join(f'"{t}"*' for t in seen)


class LocalSqliteProvider:
    def __init__(self, content: Content, policy: AccessPolicy,
                 embed_fn: Callable[[str], list[float]] | None = None):
        self.content = content
        self.policy = policy
        self.embed_fn = embed_fn
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.execute("CREATE VIRTUAL TABLE blinded_idx USING fts5(doc_id UNINDEXED, kind UNINDEXED, body, tokenize='porter')")
        self.conn.execute("CREATE VIRTUAL TABLE full_idx USING fts5(doc_id UNINDEXED, kind UNINDEXED, body, tokenize='porter')")
        self._index()

    def _index(self) -> None:
        for cs in self.content.case_studies.values():
            if cs.never_in_agent:
                continue  # never indexed at all
            meta = " ".join([cs.sector, cs.sub_sector, *cs.offerings, *(m.label for m in cs.metrics)])
            b = cs.blinded
            self.conn.execute("INSERT INTO blinded_idx VALUES(?,?,?)", (
                cs.id, "cs", " ".join([b.title, b.challenge, b.approach, b.outcome, cs.client_descriptor,
                                      cs.brand_descriptor or "", meta])))
            self.conn.execute("INSERT INTO full_idx VALUES(?,?,?)", (
                cs.id, "cs", " ".join([cs.title, cs.client_name, cs.brand_name or "", cs.client_parent_company or "",
                                      cs.challenge, cs.approach, cs.outcome, meta])))
        for kb in self.content.kb.values():
            self.conn.execute("INSERT INTO blinded_idx VALUES(?,?,?)", (kb.id, "kb", f"{kb.title} {kb.topic} {kb.text}"))

    def _hits(self, table: str, q: str) -> dict[str, float]:
        if not q:
            return {}
        rows = self.conn.execute(f"SELECT doc_id, bm25({table}) FROM {table} WHERE {table} MATCH ? ORDER BY 2",
                                 (q,)).fetchall()
        out: dict[str, float] = {}
        for doc_id, score in rows:
            out[doc_id] = min(out.get(doc_id, 0.0), score)  # bm25: lower is better
        return out

    def _rerank(self, query: str, ids: list[str]) -> list[str]:
        return ids  # slot for a cross-encoder reranker

    def search(self, query: str, ctx: AccessContext, sector: str | None = None,
               offering: str | None = None, limit: int = 3) -> SearchResult:
        q = _fts_query(query)
        scores = self._hits("blinded_idx", q)
        for doc_id, s in self._hits("full_idx", q).items():
            cs = self.content.case_studies.get(doc_id)
            if cs and self.policy.decide(cs, ctx)[0] == Decision.NAMED:
                scores[doc_id] = min(scores.get(doc_id, 0.0), s)

        kb_ids = [i for i in sorted(scores, key=scores.get) if i in self.content.kb]
        cs_ids = [i for i in sorted(scores, key=scores.get) if i in self.content.case_studies]

        def keep(cid: str) -> bool:
            cs = self.content.case_studies[cid]
            if sector and sector.lower() not in (cs.sector.lower(), cs.sub_sector.lower()):
                return False
            if offering and offering.lower() not in [o.lower() for o in cs.offerings]:
                return False
            return True

        cs_ids = [c for c in cs_ids if keep(c)]
        if not cs_ids and (sector or offering):  # browse by attribute when text found nothing
            cs_ids = [c for c, cs in self.content.case_studies.items() if not cs.never_in_agent and keep(c)]
        # Microsite featured case studies get a nudge to the front
        cs_ids.sort(key=lambda c: 0 if c in ctx.featured else 1)
        cs_ids = self._rerank(query, cs_ids)

        views: list[CaseStudyView] = []
        for cid in cs_ids:
            v = self.policy.view(self.content.case_studies[cid], ctx)  # audited
            if v:
                views.append(v)
            if len(views) >= limit:
                break
        return SearchResult(case_studies=views, kb=[self.content.kb[k] for k in kb_ids[:2]])

    def get_case_study(self, case_study_id: str, ctx: AccessContext) -> CaseStudyView | None:
        cs = self.content.case_studies.get(case_study_id)
        return self.policy.view(cs, ctx) if cs else None
