# AI migration plan — AI responsibility moves from core to ai

Decision (user, 4 Oct 2026): AI belongs solely to ai. core keeps market data, deterministic analysis,
Orchestrator decisions/risk, tracking and UI; it calls ai for anything model-driven.

## Done (4 Oct)

- core's **AI** and **Data** tabs removed (4 Oct; T-1225 later moved every AI screen back into core's AI tab and retired ai's own web page). Code remains in core history
  (`web/app/ai`, `app/data`, last present in core commit `fa9609a`).
- ai runs next to core (today the Docker service `ai`, `:8766` API inside the stack, no page) and analyses watchdog incidents.

## What still runs AI inside core (to move)

| core component | Purpose | Target in ai |
|---|---|---|
| `broker/src/services/ollama_client.py`, `ai_runtime_manager.py`, `hardware.py`, GPU/LLM status APIs | model runtime, routing, GPU stats | ai `models`, `hardware`, `providers` (already exist) |
| `rag_repository.py`, `knowledge_bridge.py`, `retrieval_evaluation.py`, knowledge controller | RAG store, evidence intake, retrieval eval | ai `context`/`storage` + a data/evidence view (the old Data tab) |
| `grounded_research.py`, chat APIs, research lab "Chat & evidence" pane | grounded Q&A | ai chat (exists) with core evidence via the intelligence API |
| `company_research_service.py` (document ingest — has an SSRF finding) | research documents | ai intake with an https/public-host allowlist |
| Orchestrator `/api/ideas/list/{id}/explain` + `explanation` (direct Ollama) | trade explanations | ai `/v1/intelligence/analyze` (service-client bearer token, already built for core) |

## Phases (each one ticketed in both trackers, reviewed, deployable on its own)

1. **Contract** — define core → ai calls on ai's existing `/v1/intelligence/*` service-client API
   (bearer token issued to core, stored only in `/etc/marketmind/ideas.env`). Owner: Claude (architecture), Codex review.
2. **Explanations** — Orchestrator and Server explanation calls go through ai; core keeps a deterministic
   fallback text when ai is down. Remove core's direct Ollama calls.
3. **Knowledge & RAG** — ai owns the knowledge store; core publishes market events/news to it (read-only
   ingestion) instead of indexing itself. Migrate `news.db` knowledge tables with a verified copy.
4. **Chat & research UI** — research lab chat pane links to ai chat; remove core chat backend.
5. **Clean-up** — delete core AI services, Ollama settings and AI tests; ai rule "no Server dependency"
   holds because ai only consumes core's public HTTP API.

Constraints: every ai change follows the root `CLAUDE.md` workflow and the product constraints in `ai/AGENTS.md`. Not before Monday's live
session: phases start after the test committee's GO and the live-day evidence review.
