# Independent ticket review -- 13-A (2026-10-06)

Reviewer: Claude review agent (independent -- did not build these tickets).
Commit reviewed: 3725a2f (HEAD on product-review-2026-10).
Scope: T-260..T-277, T-251, T-255, T-307, and IN REVIEW / IN PROGRESS WS-A / WS-B / WS-G / ops tickets.
Cross-reference: 13-ticket-review-c.md covers T-266..T-277 and T-321/T-322/T-324..T-328 in detail; this
review independently re-verifies those tickets and adds WS-A / WS-B / WS-G / T-307 coverage.

## Safety result: PASS

- No place_order / modify_order / cancel_order in any changed file (grep confirmed on all .py/.js/.jsx diff).
- No hardcoded credentials or tokens.
- Orchestrator does not import Athena packages (test_orchestrator_never_imports_athena_or_aiad passes).
- Dashboard JS client never calls broker APIs directly (kite reference in personal-trades.js is a UI connected-state flag, not an API call).
- positionAdvice (TIGHTEN) deleted from JS client (confirmed: personal-trades.js:296 comment; no grep hit in production code paths).
- Forwarding switch is OFF by default; test_turning_forwarding_on_sends_nothing_retroactively passes.

## Test summary

| Suite | Result |
|---|---|
| tests/ops/ (102) | ALL PASS |
| mia/signal_engine/tests/ (467) | ALL PASS |
| mia/trade_tracker/tests/ (92) | ALL PASS |
| orchestrator WS-A (scheduler + supervisor + http + approval, 36) | ALL PASS |
| orchestrator WS-C lifecycle + timeliness + evidence batch (43) | ALL PASS |
| orchestrator desk + alert_budget + t229_dashboard (95) | ALL PASS |
| orchestrator logs_retention + operations (27) | ALL PASS |
| orchestrator settings_registry + settings_overview (19) | ALL PASS |
| orchestrator review_regressions + scanner_ui + picks_ui (27) | ALL PASS |
| scanner_proxy (11) | ALL PASS |
| tests/ops/test_policy_and_go_no_go + test_fault_drill (35) | ALL PASS |
| tests/ops/test_watchdog_lib.sh | ALL PASS |
| mia/athena/app/ai/tests/ (99) | ALL PASS |
| Full suite (orchestrator + trade_tracker, ~1282 tests) | 1 FAIL -- see finding F-1 |

## Findings

[MAJOR] mia/orchestrator/tests/test_t290_t289_hardening.py:124 -- F-1: test_athena_never_imports_orchestrator FAILS when run in the full combined orchestrator+trade_tracker suite but PASSES in isolation. The production boundary is correct (verify_equity_references.py is an offline developer script in the known-exception set). This is a test pollution or ordering issue; the boundary guard is unreliable as a release-gate check in the full run. Action: investigate conftest fixture pollution; run this test last or in an isolated pytest invocation until fixed.

[MAJOR] docs/OPERATIONS.md -- F-2: T-307: the library-and-licence table required by the ticket description (keep a short table in docs/OPERATIONS.md) is NOT present in docs/OPERATIONS.md. The content exists in docs/reviews/2026-10/09-draft-alignment.md but was never copied to the required location. Acceptance criterion is not met for the target file.

[MINOR] tests/e2e/scanner-ui.cjs -- F-3 (also in 13-C): scanner-ui.cjs e2e order-frozen-while-hovering assertion fails in headless Chromium; this blocks the release gate and therefore T-276 and T-255.

[NOTE] T-263 (ADR-9 atomic approval): forwarding-safety part tested and passing (3 tests in test_ws_a_http.py). The BEGIN IMMEDIATE transaction for recording risk/backtest verdicts is still IN PROGRESS per the board.

## Verdict table

| Ticket | Verdict | Evidence | Notes / open items |
|---|---|---|---|
| T-260 | WAITING LIVE | test_ws_a_scheduler.py 9/9 pass; single-flight and no-browser-run verified by test_scheduler_runs_every_interval_in_session_with_no_browser | 30-min replay gap-as-fault require a real session |
| T-261 | APPROVED WITH NOTES | test_ws_a_supervisor.py 9/9 pass; sqlite error restart, stale heartbeat/ready-503, kill-and-restart all tested | watchdog-restarts-unit needs WS-G watchdog (T-275 IN PROGRESS) before full acceptance |
| T-262 | APPROVED WITH NOTES | test_ws_a_http.py 11/11 pass; gzip on JSON not SSE, slow-DB non-blocking, chart TTL, SSE cursor, 2-s poll removed all tested | under-2-MB/min and 10-concurrent-health-under-1-s need a running service |
| T-263 | IN PROGRESS | Forwarding-guard 3 tests pass; ADR-9 atomic approval still being built | Not reviewable yet |
| T-264 | IN PROGRESS | test_logs_retention.py + test_operations.py 27/27 pass | Journald sizing and archive-before-prune tested offline; bundle in progress |
| T-265 | IN PROGRESS | session_bundle.py and test-session-export.sh present in diff | marketmind session verify exit-0 needs live deploy |
| T-266 | APPROVED (confirmed from 13-C) | test_idea_lifecycle_t252.py: 0 voided expiries, lifecycle guards, idea rows not rewritten | WAITING LIVE: 5 Oct replay acceptance |
| T-267 | APPROVED WITH NOTES (confirmed from 13-C) | test_ideas_timeliness.py pass; fake-harness p50 under 90 s, no leg before alert | WAITING LIVE: real p50 needs a live session |
| T-268 | APPROVED (confirmed from 13-C) | test_batch_evidence_loop_t252.py: 0-file FAILED with incident; 8/8 batches; no false incident | -- |
| T-269 | APPROVED (confirmed from 13-C) | No Approve/Reject on watch card; TEST rows blocked; one queue row tested | -- |
| T-270 | APPROVED (confirmed from 13-C) | 92/92 trade_tracker tests pass; fills-based P&L, stops not moved | WAITING LIVE: 5 Oct fill-sequence match is user acceptance |
| T-271 | APPROVED | positionAdvice deleted in JS (comment + grep); TIGHTEN not in Python production paths; server verdict tested | -- |
| T-272 | APPROVED WITH NOTES (confirmed from 13-C) | test_t254_desk.py pass; wheel locked to Ctrl/Meta; Live default tested | WAITING LIVE: measured dock dimensions need a live browser |
| T-273 | WAITING LIVE (confirmed from 13-C) | test_alert_budget.py pass; tier/flood/quiet-window tested | 12-interrupts/hr from 5 Oct 98 events requires the real event file |
| T-274 | IN PROGRESS | test_policy_and_go_no_go.py 35/35 pass; freeze window 08:30-15:45 and MIA_ROLE guard tested; docs/PROCESS.md present | Morning go/no-go log evidence not yet present |
| T-275 | IN PROGRESS | test_watchdog_lib.sh ALL PASS; back-off intervals tested | Live-machine drill results not evidenced; WSL watchdog needs deploy |
| T-276 | IN PROGRESS -- BLOCKED | tests/e2e/smoke.cjs + release-gate.sh present | Gate blocked by scanner-ui.cjs e2e failure (finding F-3) |
| T-277 | APPROVED WITH NOTES (confirmed from 13-C) | Athena client tests 99/99; portfolio-broker, personal-blotter pass | WAITING LIVE: same figure on every page needs user acceptance |
| T-251 | IN PROGRESS | test_logs_retention.py 27/27 pass | Bundle and archival still being built |
| T-255 | IN PROGRESS -- BLOCKED | Ops/policy/watchdog tests pass | Gate blocked by scanner-ui.cjs failure; not completable until T-276/F-3 fixed |
| T-307 | BLOCKED | Table verified in 09-draft-alignment.md (polars 1.44.2, duckdb 1.5.6, pyarrow 25.0.1, numba 0.68.0, kiteconnect 5.2.2; dated 5 Oct) | Table NOT in docs/OPERATIONS.md; acceptance criterion not met for target file (finding F-2) |

## Rollup

BLOCKED (action needed before release gate): T-307 (copy table to OPERATIONS.md), T-276 and T-255 (gate blocked by scanner-ui.cjs e2e; see 13-C).
WAITING LIVE (code fine; acceptance needs the live machine): T-260, T-272, T-273.
IN PROGRESS (not reviewable): T-263, T-264, T-265, T-274, T-275, T-251, T-255.
APPROVED or APPROVED WITH NOTES: T-261, T-262, T-266..T-271, T-277.
Test health concern (F-1): test_athena_never_imports_orchestrator is order-sensitive; must be stabilised before the full-suite run is used as a release gate.
