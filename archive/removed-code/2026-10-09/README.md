# Removed code, 9 Oct 2026 (T-370, decision D-007)

User rule: removed code is KEPT in this folder, never deleted. Every file here sits at its ORIGINAL repository path
below `archive/removed-code/2026-10-09/`. Nothing in this folder is imported, served or tested.
Full candidate list with evidence: `docs/reviews/2026-10/T-370-dead-code-candidates.md`.

Evidence standard for every item: zero references in `mia/`, `aiad/`, `scripts/`, `deploy/`, `tests/` and
`docs/audit/**/tools` (git grep of the file stem / symbol name; AST check of Python definitions; client imports
checked against `@/*` -> `mia/athena/app/client/*`). Config the user may set and HTTP routes were NOT removed.

## 1. Whole files (moved as they were)

| Original path | What it was | Why it is dead |
|---|---|---|
| `mia/athena/app/ai/core/{chroma_store,embedder,llm}.py` | 0-byte placeholders | empty; never imported (`main.py` only imports `src.app_factory`) |
| `mia/athena/app/ai/prompts/{analysis,doc_analysis}.py` | 0-byte placeholders | empty; never imported |
| `mia/athena/app/ai/routers/{analyze,analyze_doc,health,rag,strategies}.py` | 0-byte placeholders | empty; Athena routes live in `src/controllers` and `src/api` |
| `mia/athena/app/ai/strategies/*.py` (9 files) | 0-byte placeholders | empty; never imported |
| `mia/athena/app/ai/src/backtesting/*.py` (5 incl. `__init__`) | 0-byte package | empty; never imported |
| `mia/athena/app/ai/src/news/*.py` (7 incl. `__init__`) | 0-byte package | empty; news lives in `src/controllers/news_controller.py` and services |
| `mia/athena/app/ai/src/storage/*.py` (6 incl. `__init__`) | 0-byte package | empty; never imported |
| `mia/athena/app/ai/=2.0` | 0-byte file | stray artefact of an unquoted `pip install x>=2.0` |
| `mia/athena/app/{app_factory_current,logging_config_current}.patch` | 0-byte files | empty patch files |
| `mia/athena/lib/{news-schema,ticker-detector,types}/index.ts` | 0-byte files | empty; the client's `@/lib` is `mia/athena/app/client/lib` |
| `mia/athena/core/contracts/athena_module.py` | `AthenaModule` ABC (48 lines) | only subclass is KnowledgeModule below; no loader exists |
| `mia/athena/modules/knowledge/module.py` | `KnowledgeModule` scaffold (39 lines) | no reference anywhere |
| `mia/athena/app/client/components/TopPicks.jsx` | old Top picks card | no import anywhere (client or tests) |
| `mia/athena/app/client/components/sections/DataState.jsx` | old data-state helper | no import; the live one is `DataStateBar` in `market-insight/ui` |
| `mia/athena/app/client/components/trades/TradeJournal.jsx` + `TradeJournal.module.css` | old trade journal (T-071) | no import; replaced by `ManualTradeJournal.jsx` |

## 2. Functions removed from files that stay (fragments; each file here holds only the removed blocks)

| Original file | Removed | Why |
|---|---|---|
| `mia/orchestrator/engine.py` | `_InFlightDecision`, `alert_release_blocks` | the NIFTY ALERT release guard; no caller since T-409 (NIFTY pipeline records CONTEXT only, `pipeline.NIFTY_ALERT_PATH_ENABLED = False`) |
| `mia/orchestrator/config.py` | `_read_env_value` | no caller (`_kite_credentials` parses the file itself) |
| `mia/athena/app/ai/src/services/ticker_intelligence_service.py` | `_fetch_kite_equities`, `_build_live_alert_message` | no caller |
| `mia/athena/app/ai/src/services/zerodha_service.py` | `_load_snapshot_analysis`, `_analysis_snapshot_path` | no caller (the path helper was used only by the loader; its env `ZERODHA_ANALYSIS_SNAPSHOT_PATH` is set nowhere) |
| `mia/athena/app/ai/src/services/live_prices_service.py` | `_build_instrument_keys` | no caller |
| `mia/athena/app/ai/src/services/recommendation_service.py` | `_current_price_and_atr` | no caller (`_fetch_live_price_atr` is called directly) |
| `mia/orchestrator/dashboard/dashboard.js` | DEMO branch of `renderMode` and `fetchAll` | `isDemo` was always `false`, `analysis` always `null`. The `#demo-banner` element, CSS and the desk-v2 hook were KEPT so a future demo source can still be labelled |

## 3. How to restore

- A whole file: move it back to the same path without the `archive/removed-code/2026-10-09/` prefix
  (PowerShell: `Move-Item archive\removed-code\2026-10-09\<path> <path>`), then run that service's tests.
- A function: copy the block from the fragment file back into the original file (each block header names the
  original line), restore any import it needs, run the affected suite.
- Or take the whole pre-T-370 state from git: `git show <commit-before-T-370>:<path>`.
