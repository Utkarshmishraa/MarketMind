# RAG research: what retrieval MarketMind has, where it helps, and where plain SQL is better (31 Oct 2026)

RESEARCH ONLY. Nothing in this study changed code, config, a database, the board or a live service. No Kite call, no
secret read, no service started. Measurements were read-only queries against the copy of the live stores taken by the
nightly snapshot of 30 Oct 2026 04:30 IST (`local-data/snapshots/20261030-043004/data/`, opened in SQLite
`immutable` read-only mode, Windows Python 3.10, not inside the container). Where a number is not measured it says so.

Plain summary for the owner:

- MarketMind has **one** retrieval system: AIAD's knowledge library (`aiad/src/aiad/knowledge/store.py`). It is a
  keyword search (SQLite FTS5 with BM25 ranking) plus a small "hashed word" vector that is **not** a meaning-based
  embedding. No embedding model runs anywhere.
- It holds about 27,800 documents: news since 12 Oct 2026 and MarketMind's own NIFTY context records and idea reviews
  since 23 Oct 2026. It does not hold research reports, backtest results, the trade journal, rejections or rules.
- Since 29 Oct it is used: 173 of 187 Desk answers carried up to 3 library stories. It never touches a decision,
  an alert, a gate or a size.
- It can answer "what was known at time T" (immutable revisions), but that path is slow (about 2-3.5 s a query and
  growing) and the library only starts in October 2026, so **point-in-time RAG backtests over the 2016-2026 history
  are not possible today**, and any test with the local model over years it was trained on is contaminated.
- For "similar past setups", the right tool is **structured SQL plus a numeric nearest-neighbour search over the
  backtest's own trade features**, not text embeddings. That data already exists (117,486 scored backtest trades with
  regime, ADX, VWAP, volume ratio, VIX, opening range and time fields).

---

## A. Existing RAG architecture

### A.1 Map

```
                        WRITERS (into the library)                                   READERS (out of the library)
 AIAD news job (aiad/news/job.py, every 15 min, AIAD_NEWS_INTERVAL_SECONDS)
   RSS feeds -> collector -> news.sqlite3 (news_items) --index new stories--+
 AIAD intake (aiad/knowledge/intake.py, POST /v1/knowledge/intake,          |      AIAD runner _run_desk (Desk explain / ask /
   started by MIA jobs loop every 2 min in session, 30 min otherwise:       |        debrief): library.retrieve -> 3 docs x 220 chars
   batches.yaml loop.aiad_intake) pulls Orchestrator /history,              |      AIAD ask.py (Ask MarketMind, T-2450)
   /batch/daily, idea reviews -------------------------------------------+  |      Orchestrator ask_evidence_router.aiad_news
 MIA server knowledge_client.publish (company research ingest;           |  |        (facts card, news_only=true)
   the old bulk news republish is retired, T-2149) ----------------------+  |      MIA server grounded_research.ask (/knowledge/ask,
                                                                         v  v        rule text, no model) -> Dashboard ResearchDrawer
                          AIAD knowledge.sqlite3 (aiad-state volume)                MIA server company_research_service.ask_company
                          rag_documents  (current version)                          AIAD UI routes /v1/data/knowledge/* (no caller)
                          rag_revisions  (immutable, available_at)
                          rag_chunks + rag_chunks_fts (FTS5 BM25) + embedding_json (64-slot hash)
                          rag_query_cache (15 min TTL), rag_index_runs, intake_runs
                                    ^
 MIA jobs after-close chain: knowledge_refresh (batches.yaml) -> POST /v1/knowledge/refresh (FTS repair + optimise)

 NOTHING in the Orchestrator decision path, alert gates, risk, signal engine, tracker or replay_lab reads the library.
```

All services are Python (FastAPI) plus the Next.js web app (`mia/web`). **There are no NestJS services** (no
`@nestjs` dependency in `mia/web/package.json`; no other package.json outside worktrees and build output).

### A.2 The 20 questions

| # | Question | Answer | Evidence |
|---|---|---|---|
| 1 | What exists? | One knowledge store in AIAD: chunking, FTS5 BM25, hashed vectors, immutable revisions with `as_of` search, query cache, index refresh, evidence intake from MIA, news indexing. Plus: an extractive context compressor and a retriever comparison harness (evaluation only), a code-repository index (for the dead propose/apply endpoints), and MIA-side clients. | `aiad/src/aiad/knowledge/{store,intake,compressor,evaluation,contracts}.py`, `aiad/src/aiad/context/repository.py`, `mia/server/src/services/knowledge_client.py` |
| 2 | Who uses it? | Desk answers (`market/answer_question` via `runner._run_desk` + `intelligence/library.py`), Ask MarketMind (`intelligence/ask.py`), the Ask facts card news (`orchestrator/ask_evidence_router.py` `aiad_news`), the Dashboard research drawer (`/api/knowledge/ask` -> `grounded_research.ask`, fixed text, no model), company research ask (`company_research_service.ask_company`, 0 research documents stored). Decision explanations (`market/explain_decision`) do **not** use it. | code; request log below |
| 3 | Embedding models configured vs operational | Configured but dead: MIA server `EMBEDDING_MODEL=nomic-embed-text`, `CHROMA_PATH`, `CHROMA_COLLECTION` (`mia/server/src/core/settings.py:93-95,125-172`); nothing imports them (`mia/server/requirements.txt:16`: chromadb removed). Evaluation only: `aiad/knowledge/evaluation.py` can call a local Ollama embedding model (`nomic-embed-text:v1.5`) for the offline comparison. **Operational: none.** The store's `embedding_json` is a 64-slot MD5 hash of words (`store._vectorize`), which T-118 measured as close to random on its own. | code; `aiad/docs/evaluation/knowledge_heldout_v1_results_2026-10-05.json` |
| 4 | Indexes | `rag_chunks_fts` (FTS5 over chunk text, title, symbol, source type, source name, url, date; BM25 weights 1,1,1,0,0,0,0), B-tree indexes on documents (symbol, source type, updated_at, last_seen_at, indexed_at, seen expression), chunks by document, revisions by (document, available_at). No vector index (cosine is computed in Python over the FTS candidates). | `store._ensure_db` |
| 5 | What is indexed (snapshot 30 Oct) | 27,779 documents, 34,595 chunks, 34,086 revisions: `market_news` 14,343 (old server copy, published 12-21 Oct), `news` 10,209 (AIAD news job, to 29 Oct; a few feed items dated back to 2009), `orchestrator_decision` 3,145 (**all NIFTY "CONTEXT" cycles** of the engine T-2144 retires), `orchestrator_review` 82 (idea reviews 23-29 Oct). 458 distinct symbols; 13,096 of the old copy but only 4,008 of AIAD's own news carry a symbol. | read-only queries |
| 6 | Chunking | Text lowercased and whitespace-collapsed, then 800-character windows with 120 overlap (`RAG_CHUNK_SIZE`, `RAG_CHUNK_OVERLAP`); average 1.25 chunks per document, body 457 characters. Decision and review bodies are **raw JSON** chunked as text. | `store._chunk_text` |
| 7 | Retrieval method | Live: FTS5 `MATCH` of up to 12 non-stop words joined by OR, BM25 normalised to the best hit, then a blend: 0.55 BM25 + 0.12 word overlap + 0.12 freshness (30-day half-life) + 0.03 hashed cosine + symbol boost 0.12 + source boost; a lexical gate drops chunks sharing no meaningful word; grouped per document, deduplicated by URL (or title + source + time). Point in time: every revision available at `as_of` is loaded, re-chunked and re-hashed in Python, then ranked with a throwaway in-memory FTS5. No reranker. | `store.search_knowledge`, `_fetch_candidates`, `_historical_candidates`, `_apply_memory_bm25` |
| 8 | Context validation | On publish and on facts: `safety.check_context` (size 100 k chars, depth 8, lists of 300, credential-looking keys and values). On retrieval: `library.library_item` (news and notes only, never MIA's own records, never a story dated after now). **No relevance threshold, no entity check, no prompt-injection filter on excerpts.** | `intelligence/safety.py`, `intelligence/library.py` |
| 9 | How context reaches the model | A labelled `library` section inside the Desk/Ask evidence JSON: up to 3 documents, title (160 chars), date, source, best excerpt (220 chars), with the note "background only: not MIA's evidence, not advice". The search query is the **symbol only**, not the question. The compressor is not used in production. | `library.retrieve`, `runner._run_desk:353-380`, `ask.evidence_for` |
| 10 | Output evaluation | Code checks on every answer: every figure must be in the evidence (`grounding.ungrounded`), forbidden trade/advice wording (`safety.forbidden_content`), card-state check; Ask checks sentence by sentence and stops at the first failure. Every call is logged (`intelligence/request_log.py`). Retrieval quality is **not** measured online: owner ratings are `NOT_RECORDED` (`api/operations_summary.py:199`). | code |
| 11 | Staleness | Freshness only as a score term; documents never expire (the news store prunes after 30 days, the library keeps everything). Measured: Desk sources had a median age of 10.9 days, 90th percentile 15 days, one story was 9 years old. 63 documents had a publication time later than their index time (feed errors; the library rule hides them while they are "in the future"). | read-only queries on request log and store |
| 12 | Failures and bottlenecks | See section E: point-in-time search 1.9-3.4 s per query and linear in corpus size; every ingest wipes the whole query cache (0 cached rows at snapshot); `get_metrics()` counts run on every uncached search; publish batches of 100 took up to 187 s; wrong-company and off-topic sources. | measured |
| 13 | MIA <-> AIAD sharing | HTTP only with a service-client bearer token and capabilities (`knowledge/publish`, `search`, `purge`, `intake`). AIAD pulls MIA's public read-only Orchestrator routes; MIA never opens AIAD's database and vice versa. | `aiad/api/knowledge_routes.py`, `mia/batch_scheduler/aiad_intake.py` |
| 14 | Duplicate implementations | (a) two source types for news (`market_news`, `news`): 680 titles are in both, with no shared URL, so the URL dedupe misses them; the score boost names `market_news` but not `news`. (b) Two "ask" paths: MIA `grounded_research.ask` and AIAD `ask.py`. (c) Company research ask vs the library. (d) Three wording guards (AIAD, Orchestrator `_GUARD`, web `GUARD`; app review R5). (e) Two evaluation harnesses (`mia/docs/evaluation/*` from the MIA era, `aiad/knowledge/evaluation.py`). (f) Dead MIA Chroma settings. (g) AIAD UI knowledge routes with no caller. | code, queries |
| 15 | Incremental updates | Yes per document: content hash, unchanged documents only bump `last_seen_at`; changed ones get a new revision and fresh chunks. Intake keys records by a hash of their content (a changed record is a new document). Weak spots: each ingest clears the whole query cache; old revisions are never re-indexed in FTS (hence the slow point-in-time path). | `store.ingest_document`, `intake._index` |
| 16 | Can RAG run without AIAD? | No. The store lives only in AIAD; MIA's client returns `status: unavailable` with a reason. Everything deterministic keeps working. | `knowledge_client._empty` |
| 17 | Behaviour when retrieval or model is down | Store locked or missing: searches return empty, Desk answer says "library search failed (...)" and still answers from MIA evidence. AIAD off: intake exits `AI_OFF` (skipped, not an incident); facts card keeps a cached story list up to 6 h (`NEWS_STALE_S`); Ask/Desk say the AI is off; decisions unaffected. Model down: answers `unavailable` (192 of 1,518 Desk answers, 73 of 152 explanations in 15-29 Oct). | code, request log |
| 18 | Does RAG influence trading decisions? | **No.** No decision, gate, risk, signal or tracker module imports the knowledge search; the only Orchestrator callers are the read-only Ask evidence route and the AI text adapters. AIAD idea validation (`orchestrator/aiad_validation.py`) is advisory, queued, stored for review, and "never affects the idea or its alert" (`ideas/store.py:1072`). DECISIONS.md: "audit confirmed no LLM output reaches trading state". There is **no architecture test** that enforces this for the knowledge search specifically (recommendation J-9). | grep of `mia/orchestrator`, `mia/signal_engine`, `mia/trade_tracker`, `mia/insight_data` |
| 19 | Is retrieval point-in-time correct? | The store is: revisions are immutable (triggers block update and delete), `as_of` needs a timezone, and both publication time and availability time must be before `as_of` (`test_knowledge.py` covers this). The **corpus** is not historical: it starts in October 2026. | `store._historical_candidates`, `aiad/tests/test_knowledge.py:30-64,211` |
| 20 | Is it observable? | Partly: index state, refresh runs, intake runs, "answers that used the library" and the newest sources are on System > AI (T-2143). Not visible: relevance, wrong-entity rate, cache hit rate, point-in-time latency. | `api/operations_summary.py` |

---

## B. Implementation inventory

| Component | File / class / function | Config | Schema / store | Tests | State |
|---|---|---|---|---|---|
| Knowledge store | `aiad/src/aiad/knowledge/store.py`: `ingest_document`, `search_knowledge`, `_fetch_candidates`, `_historical_candidates`, `refresh_index`, `index_state`, `purge_source_type`, `import_from_sqlite` | env `AIAD_KNOWLEDGE_DB`, `RAG_CHUNK_SIZE` 800, `RAG_CHUNK_OVERLAP` 120, `RAG_QUERY_CACHE_TTL_SECONDS` 900, `RAG_FRESHNESS_HALF_LIFE_DAYS` 30, `RAG_DB_*_TIMEOUT` | `knowledge.sqlite3`: `rag_documents`, `rag_revisions` (immutable), `rag_chunks`, `rag_chunks_fts`, `rag_query_cache`, `rag_index_runs` | `aiad/tests/test_knowledge.py`, `test_t1415_knowledge_indexes.py`, `test_t2143_rag.py` | live |
| Publish contract | `aiad/knowledge/contracts.py` `KnowledgeDocument` (body <= 60,000 chars, 200 per batch) | - | - | `test_knowledge.py:92-115` | live |
| Routes | `aiad/api/knowledge_routes.py` `register_service_routes`, `register_ui_routes` | capabilities per client | request log rows | `test_t1206_intake_route.py` | live; UI routes have no caller |
| Evidence intake | `aiad/knowledge/intake.py` `run_once` (200 decisions, 30 reports, 5 reviews per run; NOT_LIVE modes skipped) | `batches.yaml` `loop.aiad_intake` (2 min in session) | `intake_runs`, `intake_review_checkpoints` | `mia/batch_scheduler/tests/test_t1206_aiad_intake_loop.py` | live; mostly indexes retired NIFTY CONTEXT cycles |
| News indexing | `aiad/news/job.py` `_index_into_knowledge` | `AIAD_NEWS_INTERVAL_SECONDS` 900, `AIAD_NEWS_ACTIVE_SOURCES` 24, `MARKETMIND_NEWS_WRITER` | `news.sqlite3` `news_items.rag_indexed` | `test_news_contract_and_job.py` | live |
| Index refresh | `store.refresh_index`; MIA `batch_scheduler/aiad_intake.py --refresh` | `batches.yaml` job `knowledge_refresh` (after close) | `rag_index_runs` | `mia/orchestrator/tests/test_t2143_knowledge_refresh_job.py` | live (2 runs in snapshot) |
| Library for answers | `aiad/intelligence/library.py` `retrieve`, `library_item` (3 docs, 220 chars) | constants | - | `test_t2143_rag.py` | live since 29 Oct |
| Ask MarketMind | `aiad/intelligence/ask.py`; Orchestrator `ask_evidence_router.py` | `ASK_PART_TIMEOUT_S` 1.5, `NEWS_KEEP_S` 120 | `ask_messages` (append-only) | `aiad/tests/test_t2450_ask.py`, `mia/orchestrator/tests/test_t2450_ask_evidence.py` | built (T-2450) |
| Output checks | `intelligence/grounding.py`, `safety.py`, `trade_desk.answer_checks` | - | - | `test_trade_desk.py`, `test_intelligence_*` | live |
| Context compressor | `aiad/knowledge/compressor.py` `compress` | - | - | via evaluation | evaluation only |
| Retriever comparison | `aiad/knowledge/evaluation.py` `compare_retrievers`, `evaluate_rankings`; CLI `ai-router` (`cli/main.py:763`) | `LEARNED_THRESHOLD` 0.55, `RRF_K` 60 | `aiad/docs/evaluation/knowledge_heldout_v1*.json` (36 questions, DRAFT, not reviewed) | `test_knowledge.py:72` | offline |
| MIA client | `mia/server/src/services/knowledge_client.py` `publish`, `search_knowledge`, `get_metrics`, `purge_source_type` | `ai_gateway` | MIA db only for checkpoints | `mia/server/tests/fake_aiad.py`, `test_news_context.py` | live |
| MIA grounded research | `mia/server/src/services/grounded_research.py` `intent`, `ask` (fixed text, `answer_source: rule_text`) | - | - | `mia/server/tests/test_grounded_research.py` | live (Dashboard drawer) |
| Company research | `mia/server/src/services/company_research_service.py` `ingest_company_document`, `ask_company` (pinned-IP fetch, 2 MB cap) | - | server `research_documents` (0 rows in snapshot) | `test_api_endpoints.py` | unused |
| Ticker snapshots | `ticker_intelligence_service.reset_ticker_history` purges `ticker_snapshot` | - | - | `test_ticker_intelligence.py` | no `ticker_snapshot` documents in the store |
| Dead config | `mia/server/src/core/settings.py` `chroma_path`, `chroma_collection`, `embedding_model` | env `CHROMA_*`, `EMBEDDING_MODEL` | - | - | dead (delete) |
| Code index | `aiad/context/repository.py` `RepositoryIndex` | - | `repository-index.sqlite3` | `test_agent.py` | serves dead `/v1/propose`, `/v1/apply` |
| MIA-era evaluations | `mia/docs/evaluation/rag-baseline.json`, `rag-current.json`, `real-embedding-comparison.json` | - | - | - | historical record |

---

## C. Knowledge source audit

Status words: AVAILABLE+INDEXED, AVAILABLE NOT INDEXED, PARTIAL, NOT AVAILABLE, UNSUITABLE (for text retrieval).
"Best home" says where each belongs; most of MarketMind's knowledge is numbers with times and belongs in SQL.

| Group | Source | Where it is | Status | Best home | Why |
|---|---|---|---|---|---|
| Market intelligence | News stories | AIAD `news.sqlite3`, library | AVAILABLE+INDEXED (from 12 Oct 2026) | keyword + optional vector search | text; needs entity tags and dedupe |
| | News AI summaries | `news_ai_summaries` (80 rows, qwen3:8b) | AVAILABLE NOT INDEXED | keep out of the library | model text is not a fact |
| | Old server news history | server `news.db` `news_history` (153,815 rows, 14-22 Oct) | PARTIAL (14,343 imported) | none more | duplicates of indexed news |
| | Market events (results dates, ban list, MPC, expiries) | `mia/market_events` JSON with `known_at` | AVAILABLE NOT INDEXED | relational, `events_between(as_of=...)` | already point-in-time; exact lookups beat search |
| | NIFTY context cycles, regime snapshots | Orchestrator `decisions`, `nifty_contexts`, `regime_snapshots` | PARTIAL (3,145 CONTEXT cycles indexed) | relational / time-series | numbers by time; retired engine (T-2144) |
| | OHLCV, option premiums, OI, chain snapshots | insight-data, replay cache, recorder | UNSUITABLE for embedding | time-series (Parquet/SQLite) | never embed prices |
| Strategy knowledge | Strategy definitions and values | `mia/config/strategies.yaml`, `settings_registry.yaml` (with citations), `rule_changelog.yaml` | AVAILABLE NOT INDEXED | relational / config read, plus keyword search for "what is the rule" | must be read exactly, with version |
| | Research and study reports | `docs/reviews/*.md`, `docs/research/*` | AVAILABLE NOT INDEXED | keyword search over sections, with status | prose with conclusions; status often draft |
| | Experiment register | `mia/replay_lab/research_trials.jsonl` (115 rows), runtime trial ledger | AVAILABLE NOT INDEXED | relational | ids, variants, layers, config versions |
| | Backtest results and certification | `trades.jsonl`, `rejected_candidates.jsonl`, gate store (replay-data volume) | AVAILABLE NOT INDEXED | relational / feature table | 117,486 scored trades with features |
| | Owner decisions | `docs/DECISIONS.md` | AVAILABLE NOT INDEXED | keyword search | short prose, stable |
| Trading history | Live ideas, events, outcomes | Orchestrator `ideas`, `idea_events`, `idea_outcomes` | PARTIAL (82 reviews indexed as JSON) | relational | numbers, states, times |
| | Rejection analysis | `alert_candidate_evaluations`, `rejected_candidates.jsonl` | AVAILABLE NOT INDEXED | relational | reason codes, counts |
| | Paper ledger, held track, day review feedback, alert review tags | Orchestrator tables | AVAILABLE NOT INDEXED | relational; the owner's own notes could be keyword-searched | mostly structured |
| | Personal fills and trade notes | tracker, server `trade_journal.py` (`broker_trade_notes`) | AVAILABLE NOT INDEXED | relational; notes owner-only | personal data |
| | AI validations of ideas | `ai_validations` | AVAILABLE NOT INDEXED | relational | model output, label as such |
| External research | Company documents | server `research_documents` (0 rows) | NOT AVAILABLE in practice | keyword + vector if ever used | nothing ingested |
| | Primary-source rule citations (NSE, SEBI) | registry citations (URL, date) | PARTIAL | relational with link | must be exact |
| | Broker / exchange docs full text | not stored | NOT AVAILABLE | keyword search if added | licence check first |
| Application knowledge | Architecture, commands, process docs | `docs/*.md`, `CLAUDE.md` | AVAILABLE NOT INDEXED | keyword search (or none) | for agents, not traders |
| | Board / tickets | `docs/board.json` | AVAILABLE NOT INDEXED | relational | already queryable |

Rule of thumb used above: **embed only prose whose meaning varies in wording** (news, research prose, the owner's
notes). Everything with a number, a time, a state or a reason code is answered exactly by SQL, and point-in-time
correctness comes from `known_at` / `available_at` columns, not from a search engine.

---

## D. Integration opportunities

Two kinds of retrieval must stay apart:

| Kind | Purpose | Allowed effect | Point-in-time rule |
|---|---|---|---|
| **Explanatory** | Show the trader context next to a card: related news, the family's backtest line, similar past setups and how they ended, known failure conditions | text and tables on screen, labelled; never changes a card, a gate or a size | only items whose `available_at` (and, for outcomes, whose exit time) is before the moment shown |
| **Predictive** | A retrieved signal used as an input to a rule (e.g. "skip if similar setups lost") | none today; it would be a new rule and goes through pre-registration, replay, certification and owner approval like any rule | strict: neighbours' outcomes must be closed before the query's entry minus an embargo |

Opportunities, best first:

| # | Opportunity | Kind | Source | Retrieval | Value |
|---|---|---|---|---|---|
| D1 | "Similar past setups" panel on a card: count, T1-before-stop rate, net R with interval, from the backtest of the same family, side, regime and volatility bucket, plus the nearest neighbours on ADX, VWAP distance, EMA alignment, volume ratio, opening-range position, time of day | explanatory | `trades.jsonl` features; live `idea_outcomes` | SQL filter + numeric kNN (section G.4) | high: answers "how did setups like this go" with real numbers |
| D2 | Failure conditions: the review flags of closed ideas (`STOPPED_BY_WICK`, `GAVE_BACK_GAINS`, ...) counted by family and regime | explanatory | `orchestrator_review` bodies, `idea_outcomes` | SQL group-by | medium-high |
| D3 | Known events next to a card (results today, ban list, MPC) | explanatory | `market_events` | `events_between(as_of=...)` | high, already exact |
| D4 | Research findings on a card ("H3a: flat by 15:15 helped STAGED PE in replay; UNCALIBRATED") | explanatory | the knowledge repository (section K) | SQL by family + keyword | medium |
| D5 | Better news context: entity-checked, deduplicated, age-limited | explanatory | library | BM25 + entity filter | medium (fixes the misses in E.3) |
| D6 | Retrieval-informed rule changes | predictive | D1 neighbours | research only | unknown; must be tested as a hypothesis, never shipped as RAG |

---

## E. Performance audit

### E.1 What was measured (read-only, snapshot 30 Oct 04:30 IST)

| Item | Measured | How |
|---|---|---|
| Direct FTS5 BM25 query (9 realistic queries, with and without symbol filter) | p50 13.9 ms, max 65 ms | read-only query on `knowledge.sqlite3`, warm |
| `get_metrics()` counts (run on every uncached search) | 7.9 ms | same |
| Point-in-time search candidate build, `as_of` 20 Oct (12,011 revisions) | about 1.9 s (0.83 s SQL + 1.02 s re-chunk and hash) before scoring | replicated `_historical_candidates` |
| Point-in-time search, `as_of` 29 Oct (27,110 revisions) | about 3.4 s (1.35 s SQL + 2.04 s re-chunk and hash) + 0.16 s in-memory FTS; grows linearly with the corpus | same |
| `knowledge/search` over HTTP (33 logged calls, 15-29 Oct) | p50 0.46 s, p95 3.97 s, 1 cache hit in 33 | AIAD request log |
| `knowledge/publish` (716 batches, 15-22 Oct, the retired server bulk publish) | p50 20 s, p95 85 s, worst 187 s per 100 documents | request log |
| `knowledge/intake` (928 runs) | p50 0.6 s, p95 2.9 s, 7 errors | request log |
| `knowledge/refresh` (2 runs) | 3.9 s | request log |
| Desk answers `market/answer_question` (1,518) | p50 3.7 s, p95 6.6 s; 192 unavailable | request log (qwen3:8b) |
| Decision explanations `market/explain_decision` (152) | p50 7.7 s, p95 42.7 s; 73 unavailable | request log |
| Query cache rows at snapshot | 0 | every ingest runs `DELETE FROM rag_query_cache` |
| Earlier synthetic (T-2143, 20,000 docs) | refresh 0.13 s, desk retrieval 40-42 ms | `docs/reviews/2026-10-29-overlooked-screens-rag.md` |
| Learned embeddings (2 Oct, 287 real news docs) | 16.4 s to embed 287 docs; query p95 1.86 s | `mia/docs/evaluation/real-embedding-comparison.json` |

Not measured: retrieval in the container under session load, cold-cache latency, memory of the FTS index under load,
GPU cost of an embedding model on today's GPU, Ask end-to-end times after T-2450 (no rows in the snapshot).

### E.2 Bottlenecks, in order

1. **Point-in-time search is a full scan.** Old revisions are not in the FTS index, so every `as_of` query loads and
   re-chunks every revision. At 27 k revisions it is about 3.5 s; a replay of thousands of decisions would take
   hours (84,184 MODELLED trades x 3.5 s = about 82 h, arithmetic only). Fix: index revisions' chunks with their
   `available_at` once (an FTS table over revision chunks plus a time filter), not per query.
2. **Search HTTP p50 0.46 s vs 14 ms in SQLite.** Every uncached search calls `_ensure_db` (schema statements),
   `get_metrics` (five counts) and then writes the cache under the write lock that intake and news ingest also take.
   Fix: cache the metrics (the AI page already has a 15 s background cache), skip the schema check after start-up,
   store cache rows outside the write lock.
3. **The query cache never survives.** Each ingest clears all of it; intake runs every 2 minutes in session, so the
   cache hit rate is near zero (1 of 33). Fix: key the cache by an index generation number or drop the cache (BM25 is
   cheap); measure first.
4. **Publish is per-document with a commit and a cache wipe each.** Batches took up to 187 s (now retired, but
   `publish` is still the only path for company research and any new source). Fix: one transaction per batch.
5. **Corpus noise.** 3,145 of 27,779 documents are NIFTY CONTEXT cycles of a retired engine; they dominate the
   `NIFTY` symbol (3,145 of 3,145 decisions are NIFTY). They are excluded from the Desk library but still cost
   index space and appear in plain searches.

Market-data collection is not touched by any of this: the library runs in the `ai` service and its jobs run in the
after-close chain or the intake loop, never in the collector project. No Redis or new vector database is justified:
the whole store is 223 MB and BM25 answers in milliseconds; the costs above are code paths, not the engine.

### E.3 Quality measured on real Desk answers (29 Oct, 187 answers after the library went live)

| Measure | Value | Note |
|---|---|---|
| Answers that carried library documents | 173 of 187 | 161 carried 3 |
| Sources whose title names the symbol or its first letters | 380 of 499 (76 %) | rough proxy, not a relevance label |
| Median source age at answer time | 10.9 days (p90 15 days; max 3,390 days) | no age limit exists |
| Visible faults in an 8-answer sample | ITC got "ITC Hotels" stories (another company); CGPOWER got budget/LTCG stories; the same title twice in one answer (BANKBARODA, ITC); a "Buy, Sell Or Hold" headline as context | entity tags and dedupe by URL only |
| Answers withheld by the checks (15-29 Oct) | 21 | figure or wording checks |

---

## F. Safety and data integrity

| Topic | Today | Gap | Fix |
|---|---|---|---|
| Decisions untouched by RAG | true in code (A.2 #18) | not guarded by a test | architecture test: no module under `mia/orchestrator` (except `ask_evidence_router`, `aiad_text`, `desk_ai_router`, `aiad_validation`), `signal_engine`, `trade_tracker`, `replay_lab` may call `/v1/knowledge/*` or import `knowledge_client` |
| Point in time | store correct (`available_at`, immutable revisions, aware `as_of`) | live searches have no `as_of`, so a Desk replay or a "Test a day" run would read today's library; library rule only hides future-dated items relative to "now" | every retrieval made on behalf of a past moment passes `as_of`; a test that a replayed explanation never cites a document with `available_at` after the replay time |
| Required metadata per item | source type, key, title, publisher, url, published_at, indexed_at/available_at, content hash, symbol | no `data_mode` (LIVE/REPLAY/SIMULATED) column, no `validation_status`, no `data_version`/`config_version` outside JSON bodies, no `experiment_id`, no `entity_confidence` | add these as columns (K.2) |
| Labels | intake skips SIMULATED/DEMO/MOCK/REPLAY/TEST; library note says "background only" | 738 decisions have no `mode` at all | refuse documents without a mode label at intake |
| Prompt injection | model has no tools; output guards (figures, wording) catch most effects | RSS text goes into the prompt as is (220 chars); no injection test | quote excerpts as data, strip imperative lines ("ignore", "you are"), add a test with an injected story |
| Contradictory sources | none detected; the newest of 3 is shown first | two stories can contradict silently | show both with dates; never resolve by model; a "sources disagree" marker when the same symbol has opposite-sentiment headlines is optional |
| Hallucination | figure check against evidence; sentence-level stop in Ask | wrong reasoning on right numbers is not caught (stated in `grounding.py`) | measure with an owner rating on a sample |
| Licensing | data stays on the machine; cloud CLIs only on opt-in (`AIAD_ANALYSIS_PROVIDERS`, live = local) | **UNVERIFIED (D-004):** the redistribution terms of Kite Connect data, NSE market data and publisher RSS text were not checked from primary sources in this study | before any cloud provider receives library excerpts or price evidence, record the Kite Connect terms, NSE data policy and publisher terms with URL and date; until then, local model only, links plus short excerpts |
| Privacy | personal fills and notes are not in the library; Ask v1 excludes positions; history in AIAD db | the owner's notes would be personal data if indexed | owner-only source types, never sent to a cloud provider |
| Secrets | `check_context` on publish and facts; intake uses explicit field lists | - | keep |

---

## G. RAG-assisted strategy research

### G.1 Questions the assistant should answer, and from what

| Question | Answer only from | Retrieval |
|---|---|---|
| Why did this setup fail? | the idea's events and review flags (`idea_events`, `orchestrator_review`), the bars around it, the family's known failure flags | SQL by idea id; no model needed for the facts, model only to word them |
| In which regimes is this family weak? | `regime_report` cells from `trades.jsonl` (n, expectancy, interval) | SQL group-by; never a text search |
| What evidence supports this strategy? | certification record, trial ledger rows, study reports marked VALIDATED | SQL + keyword search over the knowledge repository |
| Which backtests contradict it? | studies with the opposite sign on the same family x side x layer, with their split and n | SQL over the repository's structured fields |
| What changed since the last good run? | `config_snapshots`, `rule_changelog.yaml`, `idea_derivation_versions` | SQL by config version |

Rule for every answer: each claim carries its record id, time and data version; "not available" when no record
exists; generated text is never stored as a finding.

### G.2 Phase 3 answers: can retrieval improve explanations and risk assessment?

Explanations: yes, if the retrieved items are exact records (D1-D3) with times and provenance; the improvement is
measurable only with owner ratings (section L). Risk assessment: only as display. A retrieved "similar setups lost"
must never lower a size or block a card; if it predicts anything, that is a hypothesis for replay (D6).

### G.3 Phase 4: strategy intelligence assistant

Feasible on top of the existing Ask path once the knowledge repository (K.2) exists: the assistant asks SQL tools
(fixed, read-only queries) and the library, then words the result under the same figure and wording checks. It must
answer "not available" for anything without a record. Not feasible today: there are no structured findings to cite;
study reports are markdown with conclusions in prose.

### G.4 Phase 6: historical pattern retrieval - which method

Features available per backtest trade in `trades.jsonl` (`mia/replay_lab/backtest/engine.py`): family, side, layer,
interval, symbol, sector, session, `entry_at`, weekday, `regime` (NIFTY daily trend as of the previous close),
`market_trend`, `vix_level`, `vix_percentile`, `vix_state`, `vol_bucket`, `adx`, `ema_slope_atr`, `vwap`,
`volume_ratio`, `opening_high/low`, `prev_high/low`, `iv`, entry, stop, T1, costs, outcome, `first_touch_at`,
`exit_reason`, `net_rupees`.

| Method | Fits these features? | Point-in-time | Explainable | Verdict |
|---|---|---|---|---|
| Structured SQL filters (family, side, regime, vol bucket, time bucket, distance-to-level bucket) | yes | easy (`exit time < query entry - embargo`) | fully | **first choice**; already how `regime_report` works |
| Numeric nearest neighbour on standardised features within the filtered cell (Euclidean or Mahalanobis on z-scores; k = 50-200) | yes | same filter before the search | yes (list neighbours and their distances) | **second layer**, test against the cell average |
| Text/vector embeddings of a setup description | no: numbers turned into words lose their scale; distance means nothing | possible | weak | **reject** for numeric setups |
| Hybrid: SQL filter, then kNN, then show news for the neighbours' days | yes | yes | yes | good for explanation; news part only from Oct 2026 |

Rules: same instrument class and lot basis; scale features per instrument (ATR-normalised distances, not rupees);
same data layer (MODELLED vs REAL_OPTION never mixed); exclude rows with data-quality flags (ambiguous bars, missing
option history); neighbours only from sessions whose labelling horizon closed before the query session (embargo =
labelling horizon, as `widen_embargo` does); report n and a session-clustered interval, never a bare rate.
Do not assume kNN beats the plain cell average: the strategy study found gross edge of -0.03 to +0.02 R per trade,
so a neighbour signal must beat the cell average out of sample before it is shown as anything but description.

---

## H. Backtesting readiness

What `mia/replay_lab` has: 2016-2026 underlying history, a backtest engine with MODELLED and REAL_OPTION layers,
117,486 scored trades with features, rejected candidates with counterfactuals, the embargoed split
(`replay_lab/splits.py`), session-clustered bootstrap (`backtest/stats.py`), the trial ledger
(`replay_lab/trial_ledger.py`, `research_trials.jsonl`) and point-in-time universe and option catalogue
(T-1582/T-1583). What it lacks for RAG: a knowledge corpus before 12 Oct 2026, a fast `as_of` search, and a model
that has not seen the test years.

| Experiment | What it is | Possible today? | Why / how |
|---|---|---|---|
| A. Baseline | rule in force | **yes** | `trades.jsonl` (done in the 30 Oct strategy study) |
| B. + deterministic filters | regime, time, cost, intraday regime filters | **yes** | exactly H1-H5 of `docs/reviews/2026-10-30-strategy-research.md` |
| C. + RAG context | add retrieved news/records to the decision | **no** | the library starts 12 Oct 2026 (news) and 23 Oct (records); the S2 holdout is 25 Apr 2024 - 28 Oct 2026, so about 98 % of its 618 sessions have no knowledge to retrieve; the last 12-13 sessions are far under the 40-session rule; `as_of` search costs about 3.5 s a query |
| D. + RAG + AI evaluation | the local model judges each setup with context | **no, contaminated** | qwen3:8b was trained on public text up to its cutoff and may know what happened after historical dates; any test over those years leaks the future. Also about 4 s an answer (84 k trades = about 93 GPU-hours) and answers are not deterministic |
| E. + regime + RAG | deterministic regime plus C | regime part yes (B); RAG part no | as C |
| E'. + structured "similar setups" (no text) | neighbour statistics as a filter | **yes, as a pre-registered study** | point-in-time by construction from `trades.jsonl`; must be registered in the trial ledger and judged on the S2 holdout with the existing pass rule |

Validation plan for C, D, E (the only honest routes):

1. **Research-assistance mode (offline, now):** RAG and AI only help a person read records (find reviews, list
   studies, count flags). No metric of trading performance is claimed. Quality is measured as retrieval quality
   (section L), not as returns.
2. **Prospective shadow mode (from an agreed start date):** for every live card, record at card time, with
   `as_of = card time`: the retrieved items (ids, `available_at`), and, if D is tested, the model's verdict, frozen
   before the outcome exists. Nothing changes the card. After at least 40 sessions and 200 cards per family x side
   (risk.yaml `backtest_gate.min_*`), compare the pre-registered metric (net R per trade after costs, session-clustered
   90 % interval) of cards the verdict would have kept vs dropped, against the deterministic baseline B on the same
   cards. Register every variant in the trial ledger. Stop rule and metric are written before day 1.
3. **Contamination rule:** no AI-judged result on any date before the model's training cutoff is ever reported as
   evidence. Results from C/D/E before shadow data exist are reported as "not testable".

No RAG backtest numbers appear in this report because none can be produced without contamination.

---

## I. RAG vs non-RAG comparison

### I.1 What was safely executable read-only

Only retrieval measurements (section E) and the existing offline evaluations:

| Evaluation | Set | BM25 | Production blend | Hashed vector alone | Learned (nomic) | BM25 + learned (RRF) |
|---|---|---|---|---|---|---|
| T-118 held-out (5 Oct, 36 questions, 24 docs, author-labelled, DRAFT) Recall@1 | | 0.786 | 0.821 (after T-194) | 0.25 | 0.821 | 0.964 |
| same, Recall@3 | | 0.964 | 0.929 | 0.393 | 0.964 | 1.0 |
| same, false result on unanswerable questions | | 0.625 | 0.625 | 1.0 | 1.0 (0.875 with threshold) | 1.0 |
| MIA real news (2 Oct, 287 docs, 20 queries, title-derived labels) Recall@5 | | - | 0.8 (hash lexical) | - | 1.0 | - |

Reading: keyword BM25 already finds the right document most of the time on small sets; learned embeddings help
ranking at position 1 but **never abstain** (they always return something), which is the dangerous failure for a
trading context. Both sets are small and labelled by the same agent that built them; neither is evidence of decision
usefulness.

### I.2 Architectures A / B / C as research candidates

| Architecture | What | Risk | How to test |
|---|---|---|---|
| A. Deterministic only | cards, gates, facts card, SQL tables | none new | it is the baseline in every comparison |
| B. A + RAG context | A plus retrieved records and news shown to the trader | wrong-entity or stale context shown; no trading effect | retrieval metrics (L.1) + owner ratings on a fixed sample of cards; prospective, labelled, no outcome claim |
| C. B + AI evaluation, deterministic risk validation after it | the model writes a verdict; deterministic risk rules still decide | model leaks future (backtests), confident wrong reasoning, latency | only in prospective shadow mode (H, step 2); the verdict is recorded and never acted on until certified like any rule and approved by the owner |

Recommendation: keep A as the decision system, ship B for explanations once L.1 passes, and run C only as a shadow
experiment if the owner wants the evidence; never let C's verdict reach a card without the normal certification.

---

## J. Prioritised recommendations

| # | Recommendation | Value | Size | Risk | Evidence |
|---|---|---|---|---|---|
| J-1 | **Fast point-in-time search**: index revision chunks once with `available_at` (FTS over revision chunks + time filter) instead of re-chunking all revisions per query; a test that `as_of` results never include later documents (exists) plus a latency test | unlocks replays, shadow audits and "what was known then" | M | low (store only) | 1.9-3.4 s per `as_of` query, linear |
| J-2 | **Library hygiene**: entity check (symbol tag must match the company name map; reject ITC vs ITC Hotels), dedupe by normalised title within and across `market_news`/`news` (merge to one source type), an age limit for Desk context (e.g. 30 days, a registry value marked UNCALIBRATED), stop indexing retired NIFTY CONTEXT cycles and purge their current documents (revisions kept) | fewer wrong sources on the Desk | S | low | 76 % symbol-in-title, wrong-company and duplicate sources, 680 cross-type duplicate titles, 3,145 retired records |
| J-3 | **Structured "similar past setups"** research tool in `replay_lab` (SQL cell + numeric kNN, point-in-time, n and interval), pre-registered and in the trial ledger; show on the card only as description after the study | answers the trader's most useful question with real numbers | M | medium (must not become a hidden rule) | 117,486 featured trades; G.4 |
| J-4 | **Knowledge repository of findings** (K.2): structured rows with provenance and validation status; only owner-VALIDATED findings are published to the library | research memory that is auditable | M | low | conclusions today live only in markdown prose |
| J-5 | **Real-question evaluation set**: 100+ questions taken from the Ask/Desk request log, labelled by the owner (or reviewed), run weekly off-market; add an abstention threshold | the only way to know if any change helps | S-M | none | ratings `NOT_RECORDED`; current sets are 36 and 20 author-labelled questions |
| J-6 | **Search path speed**: metrics cached, no schema check per call, cache keyed by index generation (or removed), one transaction per publish batch | search 0.46 s -> tens of ms | S | low | E.1 |
| J-7 | **Search with the question, not only the symbol**, for Ask (symbol filter + question words) | answers about "results" find results stories | S | low | `library.retrieve` queries the symbol only |
| J-8 | **Learned embeddings as a hybrid (RRF with BM25)**, embedded off-market on the GPU only after J-5 shows BM25 misses that embeddings fix, with an abstention threshold | better ranking at position 1 | M | medium (GPU memory, re-index about 28 k docs, no abstention) | T-118: RRF R@1 0.964 vs 0.821 on 36 questions |
| J-9 | **Guard test**: decision, gate, risk, signal, tracker and replay modules never call the knowledge search or AIAD analysis | keeps "RAG never decides" true | S | none | A.2 #18 |
| J-10 | **Prompt-injection test and excerpt quoting** | closes an unguarded input | S | none | F |
| J-11 | **Delete dead parts**: MIA Chroma/embedding settings, AIAD UI knowledge routes with no caller, MIA `grounded_research` once Ask replaces the drawer, company research (0 documents) or move it to AIAD intake (AI_MIGRATION_PLAN phase 3) | less to break | S | low | B |
| J-12 | **Licence check from primary sources** (Kite Connect, NSE, publishers) before any cloud provider sees library text or price evidence | legal safety | S | none | F, D-004 |

---

## K. Architectural integration plan

### K.1 Principles

1. The library stays in AIAD; MIA publishes or AIAD pulls over HTTP only. No new service, no new database engine.
2. Exact facts come from MIA's own SQL through fixed read-only routes; the library holds prose only.
3. Every retrieved item carries `available_at`; anything shown for a past moment is fetched with `as_of`.
4. Model text never becomes a fact: findings are written by people or by deterministic tools, and validated by the
   owner.
5. All indexing and evaluation run in the after-close chain or the night; never in the collector project, never in
   session on the GPU.

### K.2 The knowledge repository (phase 10 of the brief)

A table in AIAD's knowledge database (or a JSONL register like `research_trials.jsonl` committed in the repo, if the
owner prefers git review), one row per finding:

| Field | Meaning |
|---|---|
| `finding_id` | stable id |
| `kind` | VALIDATED_OBSERVATION, FAILURE_PATTERN, BACKTEST_CONCLUSION, EXPERIMENT_REPORT, REGIME_SUMMARY, REJECTION_ANALYSIS, RISK_EVENT, LIMITATION |
| `statement` | one plain sentence written by a person or a deterministic tool |
| `scope` | family, side, layer, instrument class, regime |
| `evidence` | record ids, study module, report path and section |
| `experiment_id` | trial ledger key (ticket, study, layer, variant, config_version) |
| `data_version` / `config_version` | replay cache date, config hash |
| `metrics` | n, sessions, expectancy, interval, split |
| `source` | who or what produced it |
| `created_at`, `available_at` | times |
| `validation_status` | DRAFT, VALIDATED (owner, date), SUPERSEDED (by id), RETIRED |
| `limitations` | text |

Only VALIDATED rows are published to the library as `source_type = research_finding`; SUPERSEDED rows stay for
point-in-time answers. A generated summary may propose a DRAFT, never set VALIDATED.

### K.3 Phases

| Phase | Work | Depends on |
|---|---|---|
| 0 | J-9 guard test, J-10 injection test, J-12 licence record, J-11 deletions | none |
| 1 | J-2 hygiene, J-6 speed, J-7 question-aware search, J-5 evaluation set | 0 |
| 2 | J-1 point-in-time index; every past-moment retrieval passes `as_of` | 1 |
| 3 | J-4 repository; J-3 similar-setups study (pre-registered) | 2 for audits; J-3 needs only `trades.jsonl` |
| 4 | Optional: prospective shadow of architecture C; J-8 embeddings if J-5 shows the need | owner approvals |

---

## L. Acceptance criteria (measurable)

### L.1 Retrieval quality (on the reviewed real-question set, J-5)
- Recall@3 >= 0.90 and MRR >= 0.80 on answerable questions; false-result rate on unanswerable questions <= 0.20.
- Wrong-entity sources <= 2 % and duplicate sources in one answer = 0 on an audit of 100 Desk answers.
- Median age of Desk library sources <= the configured limit; no source older than the limit.
- Point-in-time: 0 documents with `available_at` or `published_at` after `as_of` in a test over 1,000 random cutoffs.

### L.2 Decision usefulness (explanatory only)
- Owner rating "useful" on >= 60 % of at least 50 rated answers that used the library, against a no-library control
  on the same cards (blind order).
- No trading-performance claim for any RAG or AI feature without a prospective shadow result meeting the existing
  pass rule (n >= 200, sessions >= 40, interval above 0, stressed expectancy > 0).

### L.3 Latency
- Live library search (HTTP inside the stack) p95 <= 150 ms; `as_of` search p95 <= 300 ms at 50 k revisions.
- Facts card unchanged: <= 1.5 s with the AI off.

### L.4 Resilience
- AI service off, store locked, or search failing: Desk, Ask facts card and every decision path still serve; the answer
  states the gap (tests exist for the Desk; add for Ask and the facts card).
- Guard test J-9 green on every develop push.

### L.5 Operating cost
- Index refresh <= 60 s; no indexing or embedding on the GPU in session; store growth recorded weekly on the Storage
  page; no new service or database engine.

---

## Owner approvals needed (multiple choice, recommendation first)

1. **Point-in-time search (J-1):**
   (a) **build the fast point-in-time index now, store-only change** (recommended); (b) later, after Ask is measured;
   (c) never, keep live search only.
2. **"Similar past setups" (J-3):**
   (a) **a pre-registered replay study first (SQL cell + numeric neighbours, point-in-time), shown on cards only as
   description if it passes** (recommended); (b) show neighbour statistics on cards now, labelled descriptive;
   (c) not now.
3. **Knowledge repository of findings (J-4):**
   (a) **structured findings; only the ones you validate go into the library** (recommended); (b) index every study
   report automatically, labelled DRAFT; (c) none, keep reports in docs only.
4. **Learned embedding model (J-8):**
   (a) **only after the real-question evaluation shows keyword search missing answers that embeddings find**
   (recommended); (b) add it now as a hybrid; (c) never.
5. **AI judging setups (architecture C):**
   (a) **never in backtests; only a prospective shadow test of 40+ sessions with a written metric, if you want the
   evidence** (recommended); (b) research-assistance mode only, no shadow test; (c) not at all.
