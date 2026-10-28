# Database index audit (T-2125, 29 Oct 2026)

Goal (owner 28 Oct): find the hot reads of every SQLite store, check each with `EXPLAIN QUERY PLAN` on a test database of
realistic size, and add a composite index only where a hot read scans. Indexes only: no data rewrite, no second schema.
Each index is created by its table's own owner (`CREATE INDEX IF NOT EXISTS` in that store's initialize, or a numbered
migration where the table is migration-owned).

## How it was measured

- No production database was opened. Every test database was built by the store's own code (`IdeaStore.initialize`,
  `Inbox.initialize`, `signal_router._SCHEMA`, `TradeRepository.initialize`, `SnapshotStore.connect`) in `/dev/shm`
  and filled with synthetic rows: 10,000 ideas / 50,000 idea events over 60 sessions, 10,000 inbox rows, 20,000 alerts /
  100,000 alert events / 100,000 alert refs / 5,000 acks, 200,000 engine signals (400 observed), 3,000 tracked setups /
  24,000 lifecycle events / 24,000 outbox rows, 3,000 personal positions / 45,000 personal events, 30,000 chain
  snapshots / 600,000 chain rows. No `ANALYZE` (the live files have no `sqlite_stat1`, so the planner works the same way).
- Each read is the SQL from the code (file:line below), best of 7 runs, Python 3.11 / SQLite 3.37.2 in WSL.
- Tests (`pytest`; they fail on the old schema and pass on the new): `mia/orchestrator/tests/test_t2125_ideas_index.py`,
  `test_t2125_inbox_index.py`, `test_t2125_engine_signals_index.py`, `mia/trade_tracker/tests/test_t2125_tracker_index.py`.
  Where a read can run on an empty store, the test captures the real statement from the method (sqlite3 trace).

## Hot reads: before and after

| Store / read (code) | Before: plan, ms | Index added | After: plan, ms |
|---|---|---|---|
| ideas: same-symbol siblings on every save (`ideas/store.py` 1200) | SCAN ideas, 0.36 | `ideas_session_symbol (opened_session, symbol)` | SEARCH, 0.002 |
| ideas: direction arbiter on every save (`ideas/store.py` 1443) | SCAN ideas, 0.35 | same | SEARCH, 0.002 |
| ideas: `/ideas?session=` page (`ideas/store.py` 2080) | SCAN + TEMP B-TREE, 0.33 | same | SEARCH, 0.074 |
| ideas: `/ideas` newest page, no session | SCAN + TEMP B-TREE, 5.37 | `ideas_entry (entry_at)` | index walk under LIMIT, 0.076 |
| ideas: staged withdrawn / staged approaching (1355, 2022) | SCAN ideas, 0.44 / 0.33 | `ideas_session_symbol` | SEARCH, 0.021 / 0.041 |
| why-quiet session ideas (`why_quiet.py` 98) | SCAN ideas, 0.40 | `ideas_session_symbol` | SEARCH, 0.055 |
| idea outcomes of a session (`ideas/store.py` 2220) | SCAN + TEMP B-TREE, 0.47 | `idea_outcomes_session (session, entry_bar_time)` | SEARCH, no sort, 0.22 |
| inbox `items()` newest 50 (`inbox.py` 263) | SCAN + TEMP B-TREE, 3.98 | `inbox_time (COALESCE(event_at, received_at))` | index walk, no sort, 0.050 |
| inbox `items(status=)` (`inbox.py` 263) | SEARCH inbox_status + TEMP B-TREE, 1.56 | `inbox_status_time (status, COALESCE(event_at, received_at))` | SEARCH, no sort, 0.050 |
| inbox `select()` approval queue (`inbox.py` 289) | SEARCH inbox_status + TEMP B-TREE, 1.01 | same | SEARCH, no sort, 0.54 |
| observed-signal families, all sessions (`observed_signals.py` 455) | SCAN engine_signals, 8.57 | `engine_signals_status (status, session)` | SEARCH, 0.13 |
| observed sessions still to settle (`observed_signals.py` 504) | SCAN engine_signals, 11.11 | same | SEARCH, 0.091 |
| accepted signals of a session (`signal_router.py` 319) | SEARCH engine_signals_session, 0.15 | same (covering) | 0.020 |
| tracker: lifecycle events of a setup, per setup per pass (`trade_tracker/storage.py` 221, 275) | SCAN lifecycle_events, 0.45 | `idx_lifecycle_trade (trade_id)` | SEARCH, 0.005 |
| tracker: pending outbox (`trade_tracker/storage.py` 319) | SCAN notification_outbox, 0.33 | `idx_outbox_pending (delivered, outcome)` | SEARCH, 0.002 |
| tracker: undelivered personal events, every pass (`personal_trades.py` 2434) | SCAN + TEMP B-TREE, 0.99 | migration 4: partial `idx_personal_events_undelivered (at) WHERE delivered=0` | partial-index walk, 0.040 |

## Already indexed (checked, no change)

Idea events by idea (`idea_events_idea`, 0.83 ms for a 200-idea page), idea annotations (UNIQUE autoindex), alerts by
day / open / producer+session / refs by alert, alert history by session, engine signals per session, open personal
positions, personal events per position, chain snapshot header and chain rows (T-1415 indexes), signal-engine `signals`
and `transitions` by session.

## Reads that need a code change, not an index (follow-up T-2130: done, see below)

| Read | Why an index cannot help |
|---|---|
| `insight_data/snapshots.py` 254, 256, 258, 270, 276, 354: `captured_at LIKE 'day%'` | SQLite uses an index for LIKE only on a NOCASE column or with `case_sensitive_like`; the day summary scans every snapshot (1.8 ms at 30,000, growing every day). Use `captured_at >= 'day' AND captured_at < 'day+1'` |
| `inbox.py` 297 `counts()` | the `provenance` filter reads every row; a count per status needs the filter dropped once no REPLAYED_INTO_LIVE rows remain (1.3 ms) |
| `alert_acks.py` 207 `action='ACK' OR acked_at >= ?` | returns every acknowledgement ever written (ACKs never expire), so the result is the table; bound the read instead (1.5 ms at 5,000) |
| `trade_tracker/personal_trades.py` 1618 `substr(first_seen,1,10) >= ?`, `trade_tracker/storage.py` 422 `date(created_at) = ?` | a function on the column hides it from any index; compare the raw ISO text with a range |
| `ideas/journal.py` 390 `json_extract(payload_json,'$.idea_id') IN` | one idea's process notes (one click) scan the inbox; pass the event ids (primary key) as the other caller does |
| `alerts/service.py` 247 `alerts WHERE position_id=?` | scans alerts (1.2 ms at 20,000) but runs only when a position closes, so not hot. An `alerts(position_id)` index belongs in the next numbered decisions migration (on its own it would trigger a full backup of the decisions file) |

### Done (T-2130, 29 Oct)

Same method (test stores built by each store's own initialize code in `/dev/shm`, fake rows at the sizes above, best
of 7, Python 3.11 / SQLite 3.37.2 in WSL). Tests capture the real statements, assert the plan uses the index and that
the answers equal the old SQL's; they fail on the old code.

| Read | Change | Before: plan, ms | After: plan, ms |
|---|---|---|---|
| snapshot day counts / summary / timeline / chain headers and rows / prune / archive export | `snapshots.day_range(day)`: `captured_at >= day AND < day-prefix end` ('2026-10-29' -> '2026-10-2:', exactly the LIKE rows); new `chain_snapshots_captured`, `index_snapshots_captured (captured_at)` for the all-symbol reads | summary SCAN 0.89, snapshot counts SCAN 1.02, index counts SCAN 0.46, timeline expiry SEARCH (symbol) 0.29 | SEARCH 0.072 / 0.050 / 0.005 / 0.006 (day-rows count 1.32 -> 0.95: the day's own rows dominate) |
| inbox `counts()` | covering index `inbox_status_provenance (status, provenance)`: the count reads index entries, never the rows | SCAN (rows with payload JSON), 6.39 | covering index walk, 0.26 |
| GET `/alerts/acks` without keys | bounded: acks since `alert_acks.ack_window_start` (00:00 IST of the trading day before the last opened session, `market_schedule`), snoozes since the lookback, plus every ack of an alert still open (T-366 kept); `idx_alert_acks_at (acked_at)`; keys lookup unchanged | SCAN, 2.05, 3,782 of 5,000 rows | SEARCH, 0.074, 128 rows |
| tracker leg records (`personal_trades._records_today`) | `first_seen >= ? OR status='OPEN' OR closed_at >= ?` (identical to the substr() form); tracker migration 5 indexes first_seen and closed_at (shares migration 4's pending backup) | SCAN, 0.93 | MULTI-INDEX OR of three SEARCHes, 0.14 |
| paper trades of a day / daily performance (`storage.py`) | range `[day - 1, day + 2)` on idx_pt_created in front of the unchanged `date(created_at) = ?` | SCAN 0.28 / 0.80 | SEARCH 0.012 / 0.013 |
| `journal.load` without event ids, `held_track.held_ideas` | the inbox indexes the idea id expression (`inbox_idea` on `inbox.IDEA_ID_EXPR`, json_valid-guarded); both readers use that one text. Event ids alone would drop rows that name the idea under another id (early-exit warnings), so the results would change | SCAN, 7.25 | SEARCH inbox_idea, 0.008 |
| `alerts WHERE position_id=?` | not changed: decisions migration 6 is live, so a migration for this index alone forces a full backup; TODO line in `persistence_migrations.py` for the next migration | | |

## Not SQLite

The jobs-state ledger is `batch_scheduler/state.json` plus `results/*.json` (JSON files, no query plan). The signal
engine's ticks and bars are not stored in SQLite; the only SQLite bar store is `orchestrator/ideas/barcache.py`
(primary-key reads only).

## Slow pages and these reads

The perf tickets (inbox 0.6-1.4 s, ideas 0.6-1.3 s, observed-signals 0.5-1.1 s, monitor, history, acks) are far above
the SQL time measured here (single-digit ms even before). The indexes remove the scans that grow with history, but most
of those endpoints' time is outside SQLite (payload JSON decode, Python assembly, event-loop waits) and needs its own
profiling.

## Inventory: every SQLite table by owner file

Counted from the `CREATE TABLE` statements in MIA and AIAD code (scripts and tests excluded), after this change; the
number is the table's secondary indexes. The ticket's "74 tables, 40 primary key only" was a subset; across all stores it
is 150 tables, 80 with no secondary index. A "(0)" table may still be served by its composite primary key or a UNIQUE
constraint (for example `idea_annotations`, `chain_rows`, `personal_carry_outcomes`); most are small run logs, config
rows or single-key lookups.

| Owner file | Tables (secondary indexes) |
|---|---|
| `aiad/src/aiad/context/repository.py` | context_migrations (0), projects (0), files (0), skips (0) |
| `aiad/src/aiad/intelligence/comparison.py` | provider_comparisons (0) |
| `aiad/src/aiad/knowledge/intake.py` | intake_runs (0), intake_review_checkpoints (0) |
| `aiad/src/aiad/knowledge/store.py` | rag_documents (6), rag_revisions (1), rag_chunks (1), rag_query_cache (0) |
| `aiad/src/aiad/news/store.py` | news_items (1), news_aliases (0), news_runs (0), news_writer_lease (0), news_archive (0), news_archive_captures (1) |
| `aiad/src/aiad/storage/db.py` | meta (0), capability_observations (0), observation_reviews (0), category_signoffs (0), api_clients (0), reference_alerts (1), reference_reports (0), intelligence_requests (1), schema_migrations (0) |
| `mia/insight_data/history_days.py` | history_days (1) |
| `mia/insight_data/instrument_master.py` | instrument_versions (2), instrument_loads (0) |
| `mia/insight_data/snapshots.py` | chain_snapshots (1), chain_rows (0), index_snapshots (0) |
| `mia/market_observability/ops_minutes.py` | operational_minutes (0) |
| `mia/orchestrator/aiad_validation.py` | ai_validations (1) |
| `mia/orchestrator/alert_acks.py` | alert_acks (1) |
| `mia/orchestrator/alert_candidates.py` | alert_candidate_evaluations (1) |
| `mia/orchestrator/alert_history.py` | alert_history (1), alert_history_marks (0), ui_prefs (1) |
| `mia/orchestrator/alert_review.py` | alert_review_tags (1), alert_review_runs (0) |
| `mia/orchestrator/ban_list.py` | fno_ban_list (1), fno_ban_list_loads (0), fno_ban_list_attempts (1) |
| `mia/orchestrator/capital_snapshot.py` | capital_snapshots (0) |
| `mia/orchestrator/config_snapshot.py` | config_snapshots (1) |
| `mia/orchestrator/day_review.py` | day_review_feedback (1), day_review_feedback_history (0) |
| `mia/orchestrator/held_track.py` | paper_held_track (1), paper_held_track_runs (0) |
| `mia/orchestrator/ideas/barcache.py` | bar_cache_meta (0), bar_cache_series (0), bar_cache_bars (0) |
| `mia/orchestrator/ideas/early_exit.py` | early_exit_warnings (1) |
| `mia/orchestrator/ideas/persistence_migrations.py` | idea_alert_snapshots (1), idea_marks (0), idea_process_journal (1), alerts (3), alert_events (1), alert_refs (1), idea_card_verdicts (2) |
| `mia/orchestrator/ideas/picks.py` | picks_rows (0), picks_events (1), picks_sessions (0) |
| `mia/orchestrator/ideas/store.py` | idea_position_links (2), idea_outcomes (1), idea_annotations (0), idea_quarantine (0), provenance_migrations (0), idea_notify_log (1), contract_checks (0), idea_contract_attachments (2), idea_direction_conflicts (2), idea_side_cap (1), idea_derivation_versions (0), idea_daily_bars (0), idea_scans (0), ideas (2), idea_events (2), equity_handoffs (0) |
| `mia/orchestrator/inbox.py` | notification_inbox (4), inbox_migrations (0) |
| `mia/orchestrator/observed_signals.py` | observed_signal_outcomes (1) |
| `mia/orchestrator/paper_ledger.py` | paper_ledger (2), paper_ledger_runs (0) |
| `mia/orchestrator/paper_replay.py` | paper_replay (1), paper_replay_runs (0) |
| `mia/orchestrator/provenance.py` | config_registry (0) |
| `mia/orchestrator/side_stores.py` | operational_events (2), operational_reports (0), side_store_migrations (0), decision_evidence (1) |
| `mia/orchestrator/signal_router.py` | engine_signals (2) |
| `mia/orchestrator/storage.py` | tracker_handoffs (0), provider_health (0), delivery_outbox (0), observations (1), decisions (1), paper_trades (1), technical_snapshots (1), breadth_snapshots (1), regime_snapshots (1), forecasts (1), daily_summaries (0) |
| `mia/orchestrator/tuning_decisions.py` | tuning_decisions (0) |
| `mia/replay_lab/backtest/gate_store.py` | cells (2), certifications (0), regime_daily (0), sample_trades (0), runs (0), family_demotions (0), approval_actions (0) |
| `mia/server/src/services/company_research_service.py` | research_company_profiles (0), research_documents (2), research_fundamental_snapshots (1) |
| `mia/server/src/services/finance_service.py` | bank_account (0), transaction_entry (0), salary_credit_event (0) |
| `mia/server/src/services/knowledge_repository.py` | stock_objects (1), market_events (4) |
| `mia/server/src/services/market_feed.py` | news_history (1), ingestion_runs (0) |
| `mia/server/src/services/ticker_intelligence_service.py` | ticker_universe (2), ticker_universe_listings (0), ticker_alerts (2), ticker_watchlist (0), ticker_scan_runs (0), ticker_scan_progress (0) |
| `mia/server/src/services/trade_journal.py` | broker_fills (0), broker_trade_notes (0), broker_trade_reports (0) |
| `mia/signal_engine/outcomes.py` | signal_outcomes (1) |
| `mia/signal_engine/state.py` | signals (1), transitions (1) |
| `mia/strategy_lab/ledger.py` | research_ledger (1) |
| `mia/strategy_lab/user_store.py` | user_strategy_versions (0), user_strategy_state (0), user_strategy_runs (0) |
| `mia/trade_tracker/manual_trades.py` | manual_trades (1) |
| `mia/trade_tracker/migrations.py` | broker_orders (1), broker_order_events (0), personal_positions (1), personal_events (2), personal_carry_outcomes (0), personal_idea_link_events (1) |
| `mia/trade_tracker/storage.py` | tracked_setups (0), lifecycle_events (1), notification_outbox (1), equity_setups (0) |
| `mia/trade_tracker/trade_advice.py` | personal_trade_advice (0) |
