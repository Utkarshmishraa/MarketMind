# Committee review 14 - data integrity, replay validity, test quality

> Lens: data integrity, replay/backtest validity, test quality.
> Commit: d272289. Read-only review. Reviewer: Claude Code, 2026-10-06.

## BLOCKERS

### test_idea_lifecycle_t252.py:316,333 -- fetch_option_quote missing (2 tests permanently fail)

Both test_fresh_quote_feeds_the_risk_gate_checks and test_a_failed_quote_is_an_error_not_an_exception
call orchestrator.ideas.liquidity.fetch_option_quote which does not exist (AttributeError). Fails every
run. Blocks the release gate. Fix: update call sites to the replacement function or mark xfail.

### test_settings_registry.py:24 -- 30+ config keys not in settings_registry.yaml

All keys in config/early_exit.yaml (enabled, bar_minutes, 8 severity entries, 6 sub-blocks) and
signal_engine.yaml candidate_filters (vwap_side, pdh_pdl, rvol) are unregistered. Fails every run.
Fix: add missing keys with explanations to config/settings_registry.yaml.

## MAJOR

### test_backtest_gate + test_monitor_links + test_idea_risk_gate -- 3 order-dependent failures

test_shadow_hold_routes_exactly_as_with_the_gate_off, test_approve_enter_unlink_skip_over_http, and
test_enforce_mode_requires_an_override_reason_to_approve_a_blocked_idea pass in isolation but fail
in the full orchestrator/tests run (1147 passed, 6 failed, 205 s). A module-level singleton (gate
cache or approval inbox) is modified by an earlier test and not reset. Fix: isolate the mutable state
in function-scoped fixtures or add explicit teardown.

### signal_engine/validation.py -- main() CLI not covered by any test

The CLI that writes the engine-validation report reads backtest.yaml, costs.yaml, validation.yaml and
minute-history files. No test exercises this path. A YAML schema change would not be caught.
Fix: add a CLI test similar to test_cli_compare_report_is_deterministic_and_descriptive.

## MINOR

### signal_engine/validation.py:510-519 -- Holm applied per-period (m=6 each), not jointly (m=12)

Dev and holdout are each corrected separately; the 12-total comparisons are not jointly corrected.
Design choice is valid but not stated in the limitations section. Add a sentence clarifying this.

### signal_engine/store.py:168-170 -- args-doubling pattern is correct but fragile

The subquery repeats the same predicates as the outer query so args is doubled. This is correct but
a future predicate addition without updating the doubling will produce a wrong parameter count silently.
Add a comment explaining the invariant.

## NOTE

### insight_data/signals.py -- all indicator formulas verified correct

AlphaTrend, OTT (mavg vs ott[-3] = 2-bars-back, correct), ADX (Wilder), max pain, writer pressure,
PCR, confluence weighted mean, certainty_pct all match docstrings. INSUFFICIENT_DATA propagated
correctly; no placeholder numbers. Verified by test_too_few_snapshots_is_insufficient_not_invented.

### signal_engine/validation.py -- no look-ahead bias found

Chronological split, holdout never seen during dev, realised-vol uses only prior-session closes,
trade outcomes from bar close only, option leg uses trigger-close timestamp forward.

### signal_engine/backfill.py -- idempotency and crash-safety correct

Sidecar before Parquet; crash leaves sidecar-only (re-backfillable); live partition never overwritten;
second run is no-op. TZ consistent via to_ist(). All cases covered in test_backfill.py.

### insight_data/snapshots.py -- four-index default and bounded retention confirmed

SYMBOLS defaults to NIFTY,BANKNIFTY,FINNIFTY,MIDCPNIFTY. 30-day retention enforced with archive guard.

### test_athena_never_imports_orchestrator -- passes on d272289 in both isolated and hardening runs

verify_equity_references.py is correctly listed as the known exception. Earlier reported failure
not reproduced on the committed HEAD.

### Release gate -- no uncovered active suite

All directories listed in scripts/release-gate.sh are covered. mia/tests/ does not exist (exit-5).
signal_engine.validation.main() is a standalone report tool; gap addressed in MAJOR above.

## Test results (read-only on working tree)

| Suite | Result |
|-------|--------|
| signal_engine/tests | 486 passed |
| insight_data/tests | 38 passed |
| orchestrator/tests/test_t290_t289_hardening.py (isolated) | 6 passed |
| orchestrator/tests (full) | 1147 passed, 6 failed |

Full-suite failures: 2 permanent stale-API (BLOCKER), 1 settings-registry (BLOCKER), 3 order-dependent (MAJOR).
