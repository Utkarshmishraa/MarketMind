# AI migration plan — AI responsibility moves from MIA to AIAD

Decision (user, 4 Oct 2026): AI belongs solely to AIAD. MIA keeps market data, deterministic analysis,
Orchestrator decisions/risk, tracking and UI; it calls AIAD for anything model-driven.

## Done (4 Oct)

- MIA's **AI** and **Data** tabs removed (4 Oct; T-1225 later moved every AI screen back into MIA's AI tab and retired AIAD's own web page). Code remains in MIA history
  (`web/app/ai`, `app/data`, last present in MIA commit `fa9609a`).
- AIAD runs next to MIA (today the Docker service `ai`, `:8766` API inside the stack, no page) and analyses watchdog incidents.

## What still runs AI inside MIA (to move)

| MIA component | Purpose | Target in AIAD |
|---|---|---|
| `server/src/services/ollama_client.py`, `ai_runtime_manager.py`, `hardware.py`, GPU/LLM status APIs | model runtime, routing, GPU stats | AIAD `models`, `hardware`, `providers` (already exist) |
| `rag_repository.py`, `knowledge_bridge.py`, `retrieval_evaluation.py`, knowledge controller | RAG store, evidence intake, retrieval eval | AIAD `context`/`storage` + a data/evidence view (the old Data tab) |
| `grounded_research.py`, chat APIs, research lab "Chat & evidence" pane | grounded Q&A | AIAD chat (exists) with MIA evidence via the intelligence API |
| `company_research_service.py` (document ingest — has an SSRF finding) | research documents | AIAD intake with an https/public-host allowlist |
| Orchestrator `/api/orchestrator/ideas/{id}/explain` + `explanation` (direct Ollama) | trade explanations | AIAD `/v1/intelligence/analyze` (service-client bearer token, already built for MIA) |

## Phases (each one ticketed in both trackers, reviewed, deployable on its own)

1. **Contract** — define MIA → AIAD calls on AIAD's existing `/v1/intelligence/*` service-client API
   (bearer token issued to MIA, stored only in `/etc/mia/orchestrator.env`). Owner: Claude (architecture), Codex review.
2. **Explanations** — Orchestrator and Server explanation calls go through AIAD; MIA keeps a deterministic
   fallback text when AIAD is down. Remove MIA's direct Ollama calls.
3. **Knowledge & RAG** — AIAD owns the knowledge store; MIA publishes market events/news to it (read-only
   ingestion) instead of indexing itself. Migrate `news.db` knowledge tables with a verified copy.
4. **Chat & research UI** — research lab chat pane links to AIAD chat; remove MIA chat backend.
5. **Clean-up** — delete MIA AI services, Ollama settings and AI tests; AIAD rule "no Server dependency"
   holds because AIAD only consumes MIA's public HTTP API.

Constraints: AIAD governance applies to every AIAD change (ticket in `docs/governance/CHANGE_RECORD.json`,
`claude/`/`codex/` branch, `check_workflow.py`, independent review, human merge). Not before Monday's live
session: phases start after the test committee's GO and the live-day evidence review.
