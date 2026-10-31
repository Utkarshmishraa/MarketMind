# T-375 test strategy (audit N-001..N-011): what was added, what it found, what the gate still does not run

Agent: Claude (tests only, no production code changed). 7 Oct 2026. Source: docs/audit/2026-10/W2-N-test-suite.md.

## 1. New files

| File | Covers (missing-tests list) | Result on the working tree |
|---|---|---|
| `core/orchestrator/tests/test_temporal_invariance.py` | item 2: prefix invariance of the equity pass, intraday-option pass, staged pass (replay and live walk) and the picks board; seeded random walks, no Hypothesis. Real recorded session check runs read-only when `replay_lab.backtest.data_root` is readable, else SKIPPED with the reason | 6 passed, 1 skipped (replay cache not readable here: `/opt/marketmind/.../replay_lab/data` is permission denied for this user) |
| `core/orchestrator/tests/test_invalid_inputs.py` | item 7: None / NaN / +-inf / negative / zero / string / bool / list / dict for risk_gate, risk, picks, early_exit, liquidity (incl. the REAL `option_quote` path, bypassing the conftest stub through a function captured at import), risk_budget, option_guide, alert_budget | 641 passed, 25 skipped (documented), 34 xfailed (findings below) |
| `core/signal_engine/tests/test_invalid_inputs.py` | item 7 for `rules.evaluate` and `outcomes.evaluate` | 154 passed, 8 skipped, 10 xfailed |
| `core/orchestrator/tests/test_semantic_rules.py` | item 4: one rule-removal test per semantic survivor (R16 R08 G09 G10 G21 L07 A05 B02 OG03 OG08 OG12 P06 E08 I01 I03 I04 I06 I07 K01 K03), expected values worked by hand | 27 passed |
| `scripts/mutation_floor.py` | item 12 / N-009: runs the tools/N mutant catalogue on a private copy of `core/` against the current tests and fails under `--floor` | smoke runs below |
| `scripts/release-gate.sh` (one line) | non-blocking `[INFO]` stage that prints the score of the 27 semantic canaries; never touches `failed`; `MUTATION_FLOOR_SKIP=1` skips it | `bash -n` ok |

The conftest perfect-quote stub was NOT removed (the gates agent decides when). `test_invalid_inputs.py` and `test_liquidity_quote.py` exercise the real path.

Known xfails are `strict=True`: each flips to a failure (XPASS) the day the production bug is fixed, which is the signal to delete the marker.

## 2. Findings (production bugs the new tests exposed; all F1-F12 FIXED 7 Oct 2026, xfail markers removed: fail closed on NaN, inf, non-numbers and impossible zero/negative values; no threshold changed)

| ID | Module | Finding | Test |
|---|---|---|---|
| T375-F1 | ideas/risk_gate.py `_quote_vs_levels` | A card stop of 0 or a negative number passes the live-price-vs-card check (stop is only validated by `_num`, no `> 0`) | `test_gate_bad_card_stop_never_passes_quote_vs_levels[neg/zero]`, `test_gate_zero_and_negative_stop_...` |
| T375-F2 | risk.py `RiskEngine.evaluate` | `minutes_to_close = NaN` blocks nothing: `nan < 15` and `nan < 30` are both False, and `is None` is the only absence test, so the close-time rules are skipped (I-006 class) | `test_risk_bad_number_never_allows_an_entry[minutes_to_close-nan]` |
| T375-F3 | ideas/picks.py `build_source` / `_num` | `_num` does not check `isfinite`; entry NaN or +inf, stop NaN / -inf / negative / 0, and target NaN / +-inf build a pick source (distance, trigger and R:R then run on non-finite levels) | `test_picks_bad_level_builds_no_source` |
| T375-F4 | ideas/picks.py `refresh_row` | A NEGATIVE or -inf `tick_age_s` counts as fresh (`age <= max_tick_age`, no `age >= 0`); a clock-skewed or corrupt age keeps a quote usable | `test_picks_bad_tick_age_is_stale_not_fresh[neg/-inf]` |
| T375-F5 | ideas/liquidity.py `build_quote` | An unreadable or missing limit (None, NaN, string...) silently disables that check: a 5-lot quote is `OK` when `min_option_volume` is unreadable (fail-OPEN; the risk_gate side reports UNAVAILABLE, liquidity does not) | `test_liquidity_bad_limits_never_turn_a_thin_quote_ok` |
| T375-F6 | risk_budget.py `build_budget` | Equity NaN / +-inf / negative produces a NaN, infinite or negative `one_r` and effective budget (`if equity` is true for all of them) | `test_risk_budget_bad_equity_gives_no_one_r` |
| T375-F7 | risk_budget.py `idea_sizing` | A NaN stop gives `FITS` by the capital cap alone (loss per lot is NaN, `by_risk` None, `by_cap` set) | `test_risk_budget_bad_sizing_input_never_fits[stop-nan]` |
| T375-F8 | option_guide.py `_lots_fit` / `build_guide` | A negative budget gives `lots_fit` = -1 and `fit_status` `FITS` (only 0 is DOES_NOT_FIT) | `test_option_guide_negative_budget_never_fits` |
| T375-F9 | alert_budget.py `_positive` | `load_config` accepts NaN / inf for `grouping.window_seconds`, `sound.min_gap_seconds`, and inf for `load.flood_threshold` (an infinite flood threshold means a flood can never be flagged) | `test_alert_budget_bad_config_number_is_refused` |
| T375-F10 | signal_engine/rules.py | A -inf trigger-bar open, +inf 1H RSI or +inf 15m EMA200 / PDC can satisfy a condition (comparison against an infinity is true); NaN, None and strings are handled | `test_rules_bad_trigger_bar_price...[o--inf]`, `...snapshot...[rsi14-inf]`, `...macro_and_pdc...[inf]` |
| T375-F11 | signal_engine/outcomes.py | An infinite entry or stop on the profit side is scored instead of `INVALID_RISK` (risk = inf > 0) | `test_outcomes_bad_entry_or_stop_is_invalid_risk_or_raises` |
| T375-F12 | signal_engine/outcomes.py | A +inf bar high or -inf bar low yields non-finite MFE / MAE / R values in a COMPLETE row | `test_outcomes_bad_bar_value_never_yields_a_non_finite_result` |

Observations that are not findings: `liquidity.build_quote` raises `TypeError` (unhashable) on a list/dict chain `source`; `option_quote` catches it and answers NO_QUOTE, so the public path is safe. `risk_gate` reports malformed quote fields as UNAVAILABLE and zero volume/OI as FAIL (both block). Prefix invariance held on every seed and path tested: no look-ahead was found in the equity, intraday-option, staged, or picks paths on synthetic data.

Mutant A05 (CRITICAL may be grouped) is EQUIVALENT: `open_groups` is only written for non-CRITICAL alerts (`if tier != CRITICAL: open_groups[key] = group`), so removing the `tier != CRITICAL` test in the `if` cannot change the output. The guarding rule is the second one; `test_a05_...` pins the behaviour, but the mutant cannot be killed. Mutant K01 (`MAX_SIZE = 300 -> 100`) no longer applies: the cap is 1500 since T-369; `test_k01_...` pins the requirement instead (>= 1300 bars).

## 3. Mutation floor

`python scripts/mutation_floor.py --set semantic --floor 0.5` (the gate line) or `--set all` (whole 148-mutant catalogue, about 20 min serial; `--workers 4`). It reuses `docs/audit/2026-10/tools/N/mutants.py` (module -> tests map `OWNER`) and extends each module's net with the T-375 tests through `-k` selectors. Each mutant is applied and restored in a private copy of `core/` (the checkout is never written). A module whose unmutated net is red is reported `BASELINE_RED` and left out of the score: on 7 Oct (working tree with other agents' uncommitted changes) picks, early_exit, option_guide and the pipeline nets were red (`test_early_exit::test_close_back_through_vwap_and_ema...`, four `test_option_guide` Greeks tests), so those 9 canaries were not scored.

Measured on the working tree, semantic set: 13 of 18 scored killed (72 percent); survivors IS1..IS4 (Insight signals, no test written: a different lane/file) and A05 (equivalent). Before T-375 the same set was 0 of 27.

Not covered yet: IS1..IS5 (Insight confluence value oracle, item 1), PL1..PL3 (seam and golden replay, items 3 and 5), indicator parity beyond the five scalar canaries. The 39 boundary-only survivors need the boundary generator (item 6).

## 4. Client and PowerShell tests the gate does not run

`scripts/release-gate.sh` runs the client vitest suite but none of these. List for the gates agent / the machine with a browser:

Playwright (`cd core/athena/app/client && npm run test:e2e`; needs `npm run dev` on :3000, the config starts it, plus Chromium; several tests hit live Athena/Orchestrator and are only meaningful on the live machine; the "isolated fixture" tests stub the API):
- `tests/e2e/all-pages-verification.spec.ts` (7 tests: every page content/viewport/requests, backtesting/development/batches workspaces, isolated backtest + chat fixture, settings and portfolio tabs, Orchestrator priority controls, isolated chart, live Kite replay chart)
- `tests/e2e/dashboard-index-selection.spec.ts` (1)
- `tests/e2e/dashboard-redesign.spec.ts` (2 listed by static count; includes trades review, stale-response ordering, Kite-down dashboard)
- `tests/e2e/market-desk-readability.spec.ts` (2: company tiles / favourites / research freshness; news pagination)
- `tests/e2e/new-pages.spec.ts` (4: dashboard signals, news feed, backtesting flow, old /chat redirect)

Suggested gate wiring (not done, not mine): run only the "isolated fixture" tests with `--grep "isolated fixture"` against a dev server on a spare port, as the `tests/e2e/*-ui.cjs` step does for the Orchestrator dashboard.

PowerShell (Windows-only, `powershell -File scripts/tests/<name>`): `Test-CrashReport.ps1`, `Test-OpsScripts.ps1`, `Test-PhoneAccess.ps1`, `Test-RemoteAccess.ps1`. They need Windows PowerShell; the WSL gate cannot run them, so they belong in a Windows-side pre-push step.

Untested packages from N-009 (telegram_bot, market_observability, batch_scheduler) are untouched here (items 13 and 14 remain open).
