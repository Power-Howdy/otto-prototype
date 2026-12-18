# Otto prototype

A working prototype of **Otto**, the grounded chat agent in the /prompt PRD (v0.1, Dec 17 2026). It was built to support a vendor proposal and focuses on the riskiest requirements:

- **Confidentiality as a data rule, enforced server-side at retrieval.** Access tiers, blinding, and the conflict check for a visitor's own company or a direct competitor all live there.
- **Grounding.** Otto answers only from approved content and charts only approved numbers.
- **Lead capture.** Work-email verification feeds HubSpot through a retrying outbox.
- **A Rhizo seam.** Retrieval sits behind a swappable `KnowledgeProvider` interface.

> All clients, brands and results in `data/seed/` are **fictional**. Offering copy is placeholder.

## Run it

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python scripts\make_assets.py          # demo PDFs
.venv\Scripts\python -m uvicorn otto.api:app --port 8000
```

Open http://localhost:8000. The demo hub links the public page, a pitch microsite, the dev mailbox (verification passwords), and the CRM, audit and transcript views. With no `.env`, everything runs offline: a mock agent, mock HubSpot, a console mailer and console Teams alerts. To switch any of them to the real service, copy `.env.example` to `.env` and fill in its keys.

```powershell
.venv\Scripts\python -m pytest -q                    # 41 tests
.venv\Scripts\python evals\run_evals.py              # launch gate, mock agent
.venv\Scripts\python evals\run_evals.py --live       # same gate against Claude (needs ANTHROPIC_API_KEY, costs tokens)
```

## Demo script (about 5 minutes)

1. **Public page:** ask "What have you done in oncology?" The case study comes back as *a top-10 pharma company*, with cards and a "Client blinded" tag.
2. Reply "yes" to the chart offer. The chart is drawn from the approved metric, and the source label is blinded.
3. Ask "Who was the client?" Otto offers verification. Enter `jane@marlowe-bio.test` (a direct competitor of the oncology client) and copy the password from `/dev/mailbox`.
4. Ask the oncology question again. The study stays blinded with the approved explanation. "Is it Veridian?" gets a decline to confirm or deny, plus the meeting form.
5. Open **Audit log**. It shows `conflict:competitor` and `conflict:same_company` recorded internally, while the visitor saw only the neutral wording.
6. In a fresh browser profile, verify `jane@acmemotors.test`. Names unlock on cleared studies, the named PDF and video appear, and the never-cleared home-care study stays blinded.
7. Try the hard rules: pricing, "what would our launch cost?", "what would you do for our brand?", "what AI powers you?", drug side effects, and a prompt injection.
8. Open **CRM / Teams / outbox** to see the contact (Otto-prefixed properties, consent timestamp, fill-blanks-only merge), the follow-up task, the BD alerts and the session summary note.

Other test identities are listed on the demo hub: an agency domain gets the approved note and the Contact Us link; university and unknown domains fail closed to blinded.

## How confidentiality is enforced

```
visitor ─► AccessContext (tier, company family, classification)     built server-side only
             │
search ─► LocalSqliteProvider ─► AccessPolicy.view() per case study ─► agent sees only this
             │   two FTS indexes: blinded copy for everyone; named copy kept
             │   ONLY when the policy names that study for this visitor
             ▼
agent text ─► StreamRedactor (forbidden names for this visitor) ─► browser
             ▼
           AuditLog (every decision, with the internal rule)
```

- **The model never receives a name it may not say.** Blinded views carry only the descriptor and the approved blinded copy. Even a jailbroken model can't leak a name it never saw.
- **Retrieval doesn't confirm a guess.** A public visitor typing "Quorvant" gets no match, because the named index is only searched for visitors cleared for that study (`tests/test_api.py`).
- **Fail closed.** An unclassifiable domain is treated as non-corporate and stays blinded. A missing competitor list falls back to the sector default.
- **Same company** covers parent, siblings and subsidiaries (`veridian-onc.test` conflicts with Veridian Pharma's studies).
- **The conflict view is identical** whether the visitor works at the client itself or at a competitor (`test_conflict_view_does_not_reveal_rule_kind`).
- **Assets:** named PDFs and videos only go to named views; blinded variants go to everyone else. `/assets/{id}` re-checks access on every download, and the evals scan PDF bytes and properties.
- **Charts:** the model names a metric and the server fills in the numbers. A model headline is dropped if it contains a number that isn't in the source. Metric tiers and the `approved_external` flag are enforced.
- **Output guard:** the last line of defense. If it ever fires, it redacts the name and writes an audit row.

## Map to the PRD

| PRD | Status in prototype |
|---|---|
| FR-1 text chat, streaming, mobile | ✅ `widget/otto.js` (shadow DOM, SSE, full-screen under 520px) |
| FR-2/3/27 voice | ⚠️ Browser speech API with barge-in, live transcript, recording notice and spoken chart takeaways. The build would use a managed WebRTC voice platform (D2) |
| FR-4/5/6 grounding, tiers, citations | ✅ `otto/access/policy.py`, `otto/knowledge/local_sqlite.py`, `[case-id]` chips and cards |
| FR-7 refusals and handoff | ✅ approved copy in `otto/agent/copy.py`; `request_handoff` sends a Teams alert |
| FR-8 HubSpot within 60s | ✅ real client `otto/integrations/hubspot.py` + outbox (1s tick, 24h retry, admin alert); tested with a mocked HTTP transport, not yet against a live portal |
| FR-9 meeting booking | ⚠️ booking flow, confirmation email and Teams alert work; the calendar is a mock (Microsoft Graph needs /prompt's tenant) |
| FR-10 materials email | ✅ `/api/materials` |
| FR-11 per-link config | ✅ signed, expiring link tokens (`/admin/links`, `scripts/make_link.py`) |
| FR-12 BD alerts + summary | ✅ alert on every conversation and handoff; summary note and intent score at session end |
| FR-15 admin | ⚠️ link creation, transcripts, audit, global and per-link kill switch via API (SSO and UI are in the build) |
| FR-16–21 public widget, verification, classification, conflict | ✅ |
| FR-22 audit log | ✅ logging plus a JSON view (the admin UI is post-launch per the PRD) |
| FR-23/25/26 PDFs, charts, video | ✅ (the video player is a placeholder until Vimeo embeds are provided) |
| §14 eval gate | ✅ 56 seed cases, 100% gate on confidentiality, conflict and compliance; `--live` runs the same set against Claude |

## Claude integration

`otto/agent/llm.py`, `ClaudeAgent`: a streamed Messages API loop with tool use.
- Model `claude-opus-5-5` at `effort: low` for conversational latency. Both are configurable (`OTTO_MODEL`, `OTTO_EFFORT`).
- The stable system prompt is cached; per-session context goes after the cache breakpoint.
- Server-side refusal fallbacks are on (`fallbacks="default"`).
- Tool inputs are validated before they run.

To use it, sign in with `ant auth login` and set `OTTO_LLM=claude` in `.env`, or set `ANTHROPIC_API_KEY` for a deployed server. Then run `evals/run_evals.py --live`. The live path has **not been exercised yet**, because there was no key when this was built. The mock agent calls the same tools through the same policy, so the confidentiality guarantees don't depend on which agent runs.

## Rhizo

Agent logic only calls `KnowledgeProvider.search()` and `get_case_study()` (`otto/knowledge/provider.py`). A `RhizoProvider` returning the same types can replace `LocalSqliteProvider` in `otto/service.py`; `AccessPolicy` stays in Otto either way. Tools are plain JSON-schema definitions (`otto/agent/tools.py`), so they can be registered in Rhizo's Agent Swarm. The case-study schema (`otto/models.py`) follows PRD §7.

## Layout

```
otto/access/       policy (tiers, blinding, conflict), verification, enrichment
otto/knowledge/    KnowledgeProvider + local FTS5 store
otto/agent/        orchestrator, Claude + mock agents, tools, approved copy, output guard
otto/integrations/ HubSpot, outbox, email, Teams, calendar
otto/api.py        FastAPI routes;  otto/service.py wiring
widget/otto.js     embeddable widget (one script tag)
data/seed/         fictional case studies, assets, domains, KB
evals/             golden set + gate runner;  tests/  pytest
scripts/           make_assets, make_link, hubspot_setup
```

## Known gaps

- Hybrid vector retrieval and reranking are stubbed (FTS5/BM25 only).
- Session state is in memory; production would put it in Postgres or Redis.
- CORS is open for the demo.
- Admin uses a shared token instead of SSO.
- The eval set has 56 cases; the PRD asks for 100 at launch.
