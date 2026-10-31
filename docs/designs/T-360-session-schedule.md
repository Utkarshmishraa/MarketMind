# T-360 Session-timing source of truth (D-003, E-001, E-003, F-004, RV-001, RV-005, RV-011)

Status: IN REVIEW (implementation in the working tree, 6 Oct 2026; not committed). Reviewer: Claude review agent (named
by the lead). Inputs read: docs/audit/2026-10/REMEDIATION-RULES.md, FINAL-VERDICT.md section 3 item 1,
W4-EXPERT-decisions.md section 3, RULES-VERIFICATION.md RV-001/RV-005/RV-007/RV-011, W1-E-market-data.md E-001/E-003/
E-016, X-data-temporal-crossexam.md (D-X1, D-X2) and X-derivatives-crossexam.md XD-007 (via the schedule file notes).

## 1. Primary sources (D-004)

| Rule | Source | Read |
|---|---|---|
| Closing Auction Session for stocks with derivatives from 3 Aug 2026: continuous 09:15-15:15, CAS 15:15-15:35 (reference 15:15-15:20, order entry 15:20-15:25, limit-only + random close 15:25-15:30, matching 15:30-15:35), post-close 15:50-16:00; non-F&O stocks continuous to 15:30 | NSE/CMTR/74466 https://nsearchives.nseindia.com/content/circulars/CMTR74466.zip | via W4 section 0 (P2), 6 Oct 2026 |
| Equity derivatives (index and stock) normal market 09:15-15:40 from 3 Aug 2026; pre-open 09:00-09:08; trade modification to 16:15; contract close = VWAP 15:10-15:40 | NSE/FAOP/74467 https://nsearchives.nseindia.com/content/circulars/FAOP74467.zip | via W4 section 0 (P1), 6 Oct 2026 |
| Published index uses CTS LTP of CAS stocks: frozen 15:15 until the official close after the auction | NSE/CMTR/73362 section 6.5 https://nsearchives.nseindia.com/content/circulars/CMTR73362.pdf | via W4 (P3) |
| Equity pre-open 09:00-09:15 | NSE/CMTR/74466 FAQ Q2 | via W4 |
| Holidays 2026 (FO = CM) | NSE/FAOP/71777 https://nsearchives.nseindia.com/content/circulars/FAOP71777.pdf + https://www.nseindia.com/api/holiday-master?type=trading (15 Jan addition) | via W4 (P5, P6) |
| Index option expiry instant stays 15:30 (index close fixed by the auction; options trade on at intrinsic to 15:40) | X-derivatives-crossexam XD-007 (reverses RV-007) | 6 Oct 2026 |

This agent did not re-open the circulars (no network use in this session); the URLs and times are the ones the audit
recorded as OPENED. The lead should spot-check CMTR74466/FAOP74467 once before closing the ticket.

## 2. What existed when this agent resumed (previous agent killed by a rate limit)

Found in the uncommitted tree and verified by running `orchestrator/tests/test_t360_session_schedule.py`
(32 passed, 1 failed: the hard-coded-close guard listed 4 remaining literals):

- DONE: `core/config/session_schedule.yaml` (two effective-dated eras NSE-PRE-CAS 2000-01-01..2026-08-02 and
  NSE-CAS-2026-08 from 2026-08-03; circular ids + nsearchives URLs + verified_on; holiday_sources incl. FAOP71777;
  segments CM_CAS, CM_NONCAS, FO, INDEX with auction/frozen/preopen/official_close_known_at/close_method).
- DONE: `core/market_schedule.py`, the single reader: stdlib only (own YAML-subset parser, parity-tested against
  PyYAML), eras with no overlap/gap check, `status()` OPEN/HOLIDAY/WEEKEND/UNVERIFIED (no era, unverified holiday year,
  pending special session, broken file), `health()`, `check_observed()` (data-contradicts-schedule), anchors
  (`CM_CAS.close-30m`, `FO.close`, `CM_CAS.official_close+5m`) via `resolve_time()`, `option_expiry_at()`.
- DONE: consumers: orchestrator/session.py (MarketSessionEngine phases per era, new CLOSING_AUCTION phase, UNKNOWN on
  UNVERIFIED -> no new decisions, `schedule_status()`), orchestrator/api.py health `session_schedule`, candles.py (day
  candle final at official close), replay.py (index window per era, no 15:29 index bar look-ahead), ideas/service.py and
  ideas/simulate.py (`session_close_at`), ideas/options.py, option_guide.py, replay_lab/selection/features.py,
  signal_engine bars.py (in_session/bucket_end per era: CAS-era auction bars excluded), collector.py (market_open is
  holiday- and schedule-aware, E-016), service.py (session_open, is_trading_day fails closed, start-of-session
  data-vs-schedule validation `_validate_schedule` -> HIGH `data_contradicts_schedule` event + /health block),
  warmup.py (`observe_last_session` raw last bar), validation.py, scanner.py (SESSION_MINUTES as capacity),
  insight_data chain.py (UNVERIFIED state, `index_frozen`), archive.py, options.py, market_events/sources.py, Athena
  market_state_service.py (loads market_schedule.py BY PATH; holiday + UNVERIFIED states), trade_tracker
  manual_trades.py (fill window 09:15-15:40 in the CAS era, RV-005) and personal_trades.py, batch_scheduler jobs.py/
  runner.py + batches.yaml anchors (`CM_NONCAS.close`, `FO.close` per session date), scripts/mm_policy.py
  (`market_schedule()` by path, `fo_close()`), scripts/coldstart_drill.sh, risk.yaml/settings_registry.yaml notes.
- DONE: E-003: `signal_engine/bars.py check_pdc` returns the tick's official previous close only; a missing tick PDC is
  None (fails closed) instead of the last stored 1m close; tests updated.
- HALF-DONE: `batch_scheduler/jobs.py` Settings defaults `time(15, 30)` (lines 65/70), `orchestrator/test_mode.py`
  `last_sessions` `time(15, 30)`, `orchestrator/ideas/backtest_gate.py covered_through` default `time(15, 30)`;
  no cross-service tests for Tracker/Insight/Athena/batch defaults; no design note.

## 3. Finished in this session

- `core/batch_scheduler/jobs.py`: defaults are schedule anchors (`DEFAULT_CLOSE_SPEC = "CM_NONCAS.close"`,
  `DEFAULT_LIVE_END_SPEC = "FO.close"`); an explicit fixed time is still honoured; no row -> 23:59 (fail closed).
- `core/orchestrator/test_mode.py` `last_sessions`: today counts once that day's official close is known
  (15:30 pre-CAS, 15:35 CAS era); no row -> not yet.
- `core/orchestrator/ideas/backtest_gate.py` `covered_through`: same rule when `close` is not given.
- New `core/orchestrator/tests/test_t360_services.py` (15 tests): Tracker accepts 15:35/15:40 CAS-era fills, rejects
  15:41 and 15:35 pre-CAS and an uncovered date; personal_trades bounds; Insight chain OPEN/frozen/POST-CLOSE/
  HOLIDAY/UNVERIFIED; Athena OPEN 15:35 CAS / closed pre-CAS / closed_holiday / unverified 2027; signal engine
  in_session per era, session_open, unverified day, scanner capacity >= longest era session; startup check flags a
  CAS-era file ending 15:29; batch defaults per era; backtest coverage and replay sessions wait for the official close.
- Existing `test_t360_session_schedule.py` covers: reader == PyYAML, sources present, eras before/after 3 Aug, index
  option expiry 15:30 both eras, OPEN/HOLIDAY/WEEKEND/UNVERIFIED (2027, Muhurat pending), broken/missing file fails
  closed, MarketSessionEngine phases pre-CAS (equal to the old table) and CAS era, a FAKE schedule (closes moved)
  moves engine phases, batch times and simulate close while the old era is untouched, anchors, the contradiction
  detector (late, early, extra bars) and the RV-001 guard (no new hard-coded 15:30/375 in Python).

Sharing: no copied reader. Services with the mia root on PYTHONPATH `import market_schedule`; Athena and scripts load
the same file by path (`spec_from_file_location`), checked by `test_athena_and_scripts_load_the_same_reader_file`,
so no parity test is needed.

## 4. Hard-coded session times: site list

Replaced by the schedule (this ticket): signal_engine bars.py SESSION_CLOSE/in_session/bucket_end, collector.py
market_open + gap minutes, service.py session_open, validation.py expiry, insight_data chain.py market_session,
archive.py F&O close, options.py expiry instant, orchestrator candles.py day close_time, replay.py index window,
ideas/service.py (2 sites), ideas/simulate.py, ideas/options.py, option_guide.py, test_mode.py, backtest_gate.py,
session.py phase table, replay_lab/selection/features.py, market_events/sources.py, Athena market_state_service.py,
trade_tracker manual_trades.py + personal_trades.py, batch_scheduler jobs.py (+ batches.yaml), scripts/mm_policy.py,
scripts/coldstart_drill.sh.

Intentionally fixed (commented in place): scanner.py `SESSION_MINUTES = 375` (capacity >= every era, tested);
candles.py `"day": 375` placeholder (close_time set from the schedule); insight_data/options.py `or time(15, 30)`
when no era covers an expiry (value equals both eras; fail-open only for a pricing instant, listed for the lead);
scripts/launch_tasks.py recorder 08:50-15:30 / ban list / pre-open check windows (launcher policy, comment explains).

Not changed, listed for the lead (owned by other agents now, or a behaviour change the lead must decide):

| File:line | Literal | Suggested change |
|---|---|---|
| orchestrator/ideas/staged.py:342 | `time(15, 30)` expiry instant | `market_schedule.option_expiry_at(contract.expiry)` (same value, XD-007) |
| orchestrator/ideas/equity.py:165 | `SESSION_MINUTES = 375` | `schedule.session_minutes(day, "CM_CAS")` (360 in CAS era) for volume pace |
| orchestrator/ideas/router.py:215,222 | `"day": 375` | bar length from the schedule (official close) |
| orchestrator/risk.py:232 + config/risk.yaml:21 | `last_new_entry_time_ist "14:45"` | anchor `CM_CAS.close-30m` (= 14:45 CAS era, 15:00 pre-CAS; reader must call `market_schedule.resolve_time`) |
| orchestrator/ideas/risk_gate.py | already reads the schedule (equity cutoff); the `last_entry_time` check reads risk.yaml literal | as above |
| orchestrator/pipeline.py | no session literal found by grep | none |
| config/early_exit.yaml:46 (reader ideas/early_exit.py:99) | `last_exit_ist "15:15"` | anchor `CM_CAS.close` (same value; W4 3.3.6) |
| config/ideas.yaml:142 (reader ideas/monitor.py:58) | `approval_lapse.session_close "15:30"` | W4 3.3.6: 15:15 (`CM_CAS.close`) for index/F&O-stock ideas: BEHAVIOUR CHANGE, lead decides; monitor.py `_trading_day` also ignores the UNVERIFIED year |
| config/picks.yaml:24 (ideas/picks.py:95) | `session_end_ist "15:30"` | `CM_CAS.close` for F&O stocks (behaviour change) |
| config/selection.yaml:62 | `session_minutes: 375` | per-era minutes (selection features volume pace) |
| config/backtest.yaml:65 | `bars_per_session minute: 375` | per-era (360 CAS era) bar-count check |
| config/strategies.yaml:104 | `position_window "15:00-15:30"` | anchor to `CM_CAS.close` |
| replay_lab/backtest/engine.py:51 | `SESSION_CLOSE = time(15, 30)` | T-377 owner; per-era close |
| replay_lab/replay_ideas.py:68, staged_replay.py:72 | Kite fetch `to 15:30:00` | `FO.close` (options bars to 15:39 are valid data) |
| orchestrator/http_perf.py:56 | day-chart TTL 15:35 | `CM_CAS.official_close` (same value CAS era) |
| orchestrator/observed_signals.py:36, signal_router.py:143, ideas/options.py:85 | 14:30 policy cut-offs | policy literals; consider `CM_CAS.close-45m` |
| orchestrator/dashboard/dashboard.js:373 | text "09:15-15:30 IST" | read `/health session_schedule` |
| orchestrator/dashboard/replay-view.js:69 | "after the 15:30 IST close" | use the API's last_sessions |
| scripts/Collect-CrashReport.ps1:9,91,120; scripts/crash_report_wsl.sh:10 | market-hours 09:15-15:30 | 09:00-15:40 (FO close) or mm_policy.fo_close |
| deploy/systemd/marketmind-preopen-check.*, mia-ban-list.timer | comments 15:30 | comments only |

## 5. Not done (and why)

- E-003 second half: PDH/PDL/close/volume from the DAY candle (scanner.prev_day_levels still uses 1m history; the
  1m `levels.close` is now only the diagnostic comparator). Needs a day-candle loader; separate change.
- Circular watch (W4 3.3.4) and daily NSE holiday API cross-check (3.3.2): need network fetchers; not built.
- `session_regime_id` tags on stored bars (W4 3.3.5): not built; eras are resolvable by date via `era_for()`.
- Spot-derived values after 15:15 marked UNAVAILABLE everywhere (RV-003): chain.py exposes `index_frozen`; the
  consumers (IV/delta/VWAP) do not yet act on it.
- Startup check covers signal-engine STOCK files only; index files carry frozen/official-close bars by design.
  The audit saw 6 symbols keeping 375 bars after 3 Aug: if they are in the engine universe they will raise the HIGH
  contradiction every start: the lead must check whether they are non-CAS stocks (then the check needs a CM_NONCAS
  segment per symbol) or a data problem.

## 6. Tests

`orchestrator/tests/test_t360_session_schedule.py` (33) and `orchestrator/tests/test_t360_services.py` (15) pass;
broad suite (orchestrator, trade_tracker, insight_data, signal_engine), 6 Oct late evening: 16 failures, none in
T-360 files: 9 backtest/gate tests (TypeError in replay_lab/selection/regime.py from the in-progress wilder() change
in orchestrator/ideas/series.py, another agent), 6 settings registry/enforcement tests (other tickets' registry rows),
test_r101_alert_history dashboard wiring (dashboard JS). trade_tracker, insight_data, signal_engine green.

Scope note (coordinator, 7 Oct): the morning release needs the schedule file, reader, UNVERIFIED state, startup
validation and the high-impact consumers (session engine, signal engine, tracker windows, previous close): all in
place. The lower-impact literals in the section 4 table are deferred.
