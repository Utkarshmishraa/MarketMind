# T-370 dead code and dead settings: candidate list (9 Oct 2026)

Ticket: T-370 (Audit P1-3, D-007, L-001, L-004, H-008). Status: started; UNCOMMITTED in the shared checkout (to be
committed after the 9 Oct session). User rule: removed code is MOVED to `archive/removed-code/2026-10-09/<path>`
(see the README there), never deleted. Lead review on 15 Oct.

## Method

- **Python call graph**: AST of every non-test `.py` under `mia/` and `aiad/` (frozen `mia/Project insight` and
  `mia/insight-reference` excluded). A module is a candidate when its stem/file name appears in no other tracked
  non-test file; a top-level function/class/method when its name occurs exactly once (its definition) in all
  tracked non-test code. Each hit was then re-checked by `git grep` across the WHOLE repo including tests, scripts,
  deploy units and `docs/audit/**/tools` (this caught `PersonalTracker._leg_costs`, used by the W6 charges oracle:
  kept).
- **Client**: every `components/**` and `lib/**` file checked for an import (`@/*` = `mia/athena/app/client/*`).
- **Routes**: every FastAPI decorator path; the literal prefix (and last two segments) searched in all non-test
  code of other files (JS, TS, Python clients, shell, units).
- **Config**: every leaf key of `mia/config/*.yaml` whose name occurs in no non-test code; cross-checked against
  `settings_registry.yaml` `enforcement`.
- **Decision rule**: removed only when zero references AND not a setting the user may set AND not a route.
  Everything else is "hide/keep" with the reason.

Totals: **167 candidates** (59 removed + 8 config + 5 ALERT-chain groups + 11 keep groups + 84 routes); **59 moved** (49 whole files + 10 code blocks in 7 files); everything else hide/keep for the 15 Oct review.

## A. Removed (moved to the archive): 59 (49 files + 10 code blocks)

| # | Item | Evidence | Risk |
|---|---|---|---|
| A1-A38 | 38 zero-byte Python files: `mia/athena/app/ai/core/{chroma_store,embedder,llm}.py`, `prompts/{analysis,doc_analysis}.py`, `routers/{analyze,analyze_doc,health,rag,strategies}.py`, `strategies/{base,contrarian,ensemble,insider,macro,momentum,sector_rotation,sentiment,value}.py`, `src/backtesting/{__init__,cache,engine,jobs,metrics}.py`, `src/news/{__init__,clustering,collector,deduplicator,enrichment,normalizer,persistence}.py`, `src/storage/{__init__,bootstrap,database,health,migrations,vector_store}.py` | 0 bytes each; `git grep` finds no `routers.`/`prompts.`/`from strategies`/`src.backtesting`/`src.news`/`src.storage` import; Athena boots from `main.py` -> `src.app_factory` | None: empty files. Side benefit: `app/ai/core` no longer shadows `mia/athena/core` as a namespace package |
| A39 | `mia/athena/app/ai/=2.0` (0 bytes) | stray artefact of an unquoted `pip install pkg>=2.0` | None |
| A40-A41 | `mia/athena/app/{app_factory_current,logging_config_current}.patch` (0 bytes) | no reference | None |
| A42-A44 | `mia/athena/lib/{news-schema,ticker-detector,types}/index.ts` (0 bytes) | client tsconfig maps `@/*` to `app/client/*`, so `@/lib/types` never resolves here; no other import | None |
| A45 | `mia/athena/core/contracts/athena_module.py` (`AthenaModule` ABC) | only reference: A46 | Low: unused plugin scaffold |
| A46 | `mia/athena/modules/knowledge/module.py` (`KnowledgeModule`) | 0 references; no module loader exists | Low |
| A47 | `mia/athena/app/client/components/TopPicks.jsx` | no import (only `TopPicksTable` in `market-insight/AtmSignalsTable.jsx:115`, a different component) | Low: client vitest 742/742 green |
| A48 | `mia/athena/app/client/components/sections/DataState.jsx` | no import (live code uses `DataStateBar` from `market-insight/ui`) | Low |
| A49 | `mia/athena/app/client/components/trades/TradeJournal.jsx` + `TradeJournal.module.css` | no import; replaced by `ManualTradeJournal.jsx` (`personal-v2/JournalView.jsx:6`) | Low. `getTradeJournal`/`saveTradeReview` in `lib/api-client` stay (exported API) |
| A50 | `mia/orchestrator/engine.py:43-71` `_InFlightDecision` + `alert_release_blocks` (NIFTY ALERT release guard) | 0 callers in code and tests; `pipeline.py:30-43` `NIFTY_ALERT_PATH_ENABLED = False`, T-409 records CONTEXT only. Stale docs still describe it: `docs/audit/2026-10/MAP-decision-lineage.md:32`, `docs/designs/T-225-backtest-gate.md:52` | Low-medium: it was a fail-closed gate, but on a path that cannot run. Re-enabling the NIFTY ALERT path must restore it (README section 3) |
| A51 | `mia/orchestrator/config.py:8` `_read_env_value` | 0 callers (`_kite_credentials` parses the env file itself) | None |
| A52 | `mia/athena/app/ai/src/services/ticker_intelligence_service.py:561` `_fetch_kite_equities` | 0 callers (universe built by `_fetch_nse_equities`/`_fetch_bse_equities`) | Low |
| A53 | same file `:2782` `_build_live_alert_message` | 0 callers | Low |
| A54 | `mia/athena/app/ai/src/services/zerodha_service.py:169` `_load_snapshot_analysis` + `:55` `_analysis_snapshot_path` | loader has 0 callers; the path helper was used only by it; env `ZERODHA_ANALYSIS_SNAPSHOT_PATH` set nowhere (units, ops.conf, registry) | Low |
| A55 | `live_prices_service.py:110` `_build_instrument_keys`; `recommendation_service.py:50` `_current_price_and_atr` | 0 callers each | Low |
| (A56) | `mia/orchestrator/dashboard/dashboard.js` DEMO branch: `renderMode(mode, isDemo)` demo block (393-400), `isDemo`/`analysis` locals (430-431), `if (isDemo && analysis)` branch (453-458) | `isDemo` initialised `false`, `analysis` `null`, never reassigned | Low: node --test 181/181. `#demo-banner` HTML, `.demo-banner`/`.mode-demo` CSS and the desk-v2 hook (`desk-v2.js:533`) KEPT so a future demo source can still be labelled (honest data). Counted as one of the 10 code blocks |

## B. Hide/keep: config keys and registry rows (8)

Not removed: all are settings the user may set, and `settings_registry.yaml` is being edited by another agent in
this checkout. Lead decision needed (15 Oct).

| # | Key / row | Evidence | Proposal |
|---|---|---|---|
| B1 | `indicators.yaml evidence_weights` (registry `rules.indicator_evidence_weights`, line 1001, NOT_ENFORCED) | no reader (C-007) | remove key + row together (needs the user: trading-rule file) |
| B2 | `indicators.yaml correlation_groups` (registry `ignored` pattern, line 5054) | no reader | remove key + ignore rule together |
| B3 | registry `rules.indicator_min_candles` (line 1024) says NOT_ENFORCED / "No code reads" | STALE: `orchestrator/indicators.py:10-32` (T-369) reads `minimum_candles` as the warm-up gate | correct the row to ENFORCED with that evidence (registry fix, not a removal) |
| B4 | `ideas.yaml equity.pullback.touch_sessions` (registry `rules.stock_idea_levels` ENFORCED) | `ideas/equity.py:137-160` reads `ema_touch_pct`, `rsi_min`, `rsi_max` but never `touch_sessions` | either implement or mark the leaf NOT_ENFORCED; the row over-claims |
| B5 | `risk.yaml backtest_gate.on_missing` | comment says "documentation of the rule"; no reader | keep as documentation, or move into a comment |
| B6 | `broker_rules.yaml zerodha.mis_square_off_ist.{cas_stocks,non_cas_stocks}` | only `.fo` is read (client `settings-v2/model.js:297`, `personal-v2/server-config.js:53`) | keep (documented broker facts, ADVISORY) |
| B7 | `selection.yaml news.sentiment_column` (null) | no reader of the leaf | keep until the selection pipeline owner confirms |
| B8 | `strategies.yaml classes.*.{counter_evidence,citation_verified}` | documentation fields of the strategy library (ADVISORY); not read by code | keep (evidence metadata) |

`limits.stock_options` (registry NOT_ENFORCED) is read by `orchestrator/risk.py` RiskEngine: not dead.

## C. Hide/keep: the NIFTY ALERT_CE / ALERT_PE downstream chain (D-007 core)

The producer is dead by construction (`pipeline.py:30-43`), but every consumer below also reads HISTORICAL recorded
decisions, Telegram text, AIAD validation or the old desk. Removing them changes behaviour on stored data, so they
need the lead's trading-logic review and new tests. Not removed.

| # | Location | Note |
|---|---|---|
| C1 | `orchestrator/engine.py` `_map_decision` ENTRY_TRIGGERED -> ALERT_* | unreachable (ForecastEngine never sets ENTRY_TRIGGERED); a guard test exists (`test_t409_nifty_context.py:147`) |
| C2 | `orchestrator/handoff.py:5` `tracked_setup`; `storage.py:52,296,337-340` `tracker_handoffs`; `api.py:248` `deliver_handoffs`; `api.py:632-638` | ALERT hand-off to the Tracker; dormant |
| C3 | `ideas/backtest_gate.py:754` `pipeline_release_gate` ALERT side map | tested (`test_backtest_gate_enforce.py:366`) |
| C4 | `dashboard/option-alerts.js:120,216`, `dashboard/trade-alarm.js:46` | old desk alarm on ALERT tokens |
| C5 | `telegram_bot/api.py:21-24`, `aiad_validation.py:30`, `aiad/src/aiad/intelligence/market.py:26`, `replay.py:174`, `storage.py:413` | token vocabularies and history readers; keep |

## D. Hide/keep: code reached only by tests or by hand (11)

| # | Item | Why kept |
|---|---|---|
| D1 | `orchestrator/risk.py:412,417` `RiskEngine.record_trade_entry/exit` | 0 callers: the RiskEngine's `consecutive_losses`/`daily_loss_points` therefore never change. A DATA-FLOW FINDING for the lead (risk rule), not dead code to delete |
| D2 | `orchestrator/ideas/service.py:556` `intraday_pass` | documented as the manual-run entry point |
| D3 | `orchestrator/ideas/store.py:1110` `save_equity_handoff`; `signal_engine/state.py:303` `update_delivery` | write paths of existing tables; removing hides a schema half |
| D4 | `orchestrator/instruments.py:176,187` `zerodha_symbol_for`, `validate_cross_mapping`; `levels.py:35,48`; `candles.py:93,194` | small registry/tracker APIs |
| D5 | `athena src/core/logging_config.py:40,61,82` `debug_event/warning_event/error_event`; `request_context.py:69,138` | logger API symmetry (L-004 "unused loggers"): keep the API, decide with the logging owner |
| D6 | `athena src/services/platform_service.py:71-116` 8 dir getters; `ai_gateway.py:75,133`; `portfolio_service.py:99`; `settings.py:222` `reset_settings` | public helpers, 0 callers; low value to move, decide in review |
| D7 | `athena src/dto/broker_dto.py:6`, `zerodha_dto.py:67,75`; `orchestrator/contracts.py:40` `TradingMode`; `signal_engine/guard.py:19` `GpuImportRefused`; `signal_engine/bars.py:39` `use_schedule`; `signal_engine/indicators.py:100` `rsi_ref` | types/test seams |
| D8 | test-only: `aiad trial_defs.ai012_prompt/save_ai012`, `fno_analytics.*`, `margins_service.clear_cache`, `kite_names.kite_expiry_label`, `capital_snapshot.reset_memory`, `explain.dashboard_evidence`, `stop_check.near_level`, `baseline.cost_rupees_from_model`, `replay_report._target`, `spool.replay_spool`, client `lib/{alert-decision,chart-window,dashboard-time,module-insights,ticker-query,ticker-universe-refresh}.js`, `components/NewsCard.jsx`, `components/ui/AiChip.jsx` | used by tests; removing needs the tests moved too |
| D9 | scripts by hand: `athena/app/ai/tools/verify_equity_references.py` (test-referenced), `athena/scripts/make_sanitized_zip.py`, `replay_lab/tools/{inspect_history,reverse_engineer}.py` | operator tools |
| D10 | `athena/app/ai/.env.example` (0 bytes) | env file: not touched (secrets rule) |
| D11 | `PersonalTracker._leg_costs` (`personal_trades.py:1546`) | 0 callers in product code but used by `docs/audit/2026-10/tools/W6/charges_oracle.py:65`: restored |

## E. Routes with no caller found in the repo (hide/keep, 84 of 363)

Not removed: routes may be called by the user, curl runbooks or the live machine; check the access logs first
(`journalctl -u mia-* | grep '<path>'` over a week) before hiding. Strongest candidates (no caller in code or tests):
`athena wealth_routes.py:144,159,172,246,261,277,304,313,328,339` (`/wealth/recommendations*`, `/wealth/macro/collect`,
`/wealth/sentiment/analyse`, `/wealth/regime/classify`, `/wealth/fact-check`, `/wealth/signals/*`),
`broker_controller.py:297` `/broker/kite/ws-status`, `knowledge_controller.py:237` `/dedupe`,
`research_controller.py:24` `/research/sources/india`, `ticker_controller.py:90,127,150`
(`/tickers/maintenance/reset-history`, `/tickers/crossovers`, `/tickers/alerts/stream`),
`insight_data/api.py:179` `/api/provider/status`, `orchestrator/api.py:1440,1448,1479`
(`/ai-validations`, `/setup`, `/options`), `ideas/router.py:163` `/ideas/status`,
`telegram_bot/api.py:172,205`, `trade_tracker/api.py:292,298` (`/api/tracker/performance*`).
The aiad `/v1/*` hits are false positives (the web app builds paths from a base URL).

## Tests (9 Oct, after the moves)

- orchestrator + trade_tracker pytest: 2778 passed, 25 skipped
- Athena pytest: 501 passed, 1 failed (`test_development_workspace.py::test_development_page_reads_the_single_marketmind_board`:
  `KeyError: 'T-083'`, caused by the 9 Oct board archive in `docs/BOARD.md`, not by T-370)
- client vitest: 62 files, 742 passed
- desk JS `node --test mia/tests/*.js`: 181 passed
- tests/ops: 389 passed
