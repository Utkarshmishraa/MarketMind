# Evidence based board review, 11 Oct 2026

The owner asked to clear `IN REVIEW` tickets where recorded work is complete.
This review closes only work with a merged implementation and passing tests for
its acceptance. The owner merged PR #5 at its exact frozen SHA; that PR's strict
gate passed. The review does not infer approval for unrelated design decisions,
live checks or research.

## Closed

| Ticket | Closure evidence |
|---|---|
| T-474 | Merged `c089b53`; metadata discovery, admission and fallback regression set passed (122); full AIAD suite passed 1,359, with one platform skip |
| T-475 | Merged `c46fb05`; targeted safety suite passed 646; the full AIAD suite passed 1,359, with one platform skip |
| T-594 | Merged `caae16d` plus Claude's retirement-test follow-up; unit absence checks and full ops suite passed (537, 9 platform skips); live installation was not an acceptance requirement and was not attempted |
| T-646 | Merged Tracker-contract implementation; its mocked cross-page browser regressions and full 223-case browser suite passed; 1,312 client unit tests passed |
| T-649 | Merged one-copy/one-announcement implementation; 21 targeted unit tests and the mocked global-alert Playwright regression passed; full browser/unit suites passed |
| T-668 | Owner merged the exact frozen, fully validated PR #5 head `ce58027f94ddc40b8848368e201a8aaa9af42903`; strict release report records all suites and elapsed time |
| T-667 | Owner selected “Insight reference”; the existing UI label already uses Insight and its contract preserves the actual `upstream_source`. This records the decision without changing provider IDs or gates. |

The PR #5 strict gate completed in 773.984 seconds including wrapper overhead:
both production builds; 1,312 client unit tests; 223 mocked browser cases; 18
visual checks; Python and operations suites; and the existing mutation floor.
This validates the merged PR head, not the new post-merge T-669/T-371 work.

## Still open at the 11 Oct review (later dispositions are recorded below)

- **T-452:** rerun its layout-shift and 390 px desk-width acceptance against the
  current fixture build; T-663 fixed the named Next.js layout shifts, but does
  not prove the desk viewport portion.
- **T-584:** exact candidate `6e195cce` passes 1,312 Vitest cases, 230 mocked
  Playwright tests and 18 visual checks. Root causes and fixes are recorded in
  the board row. The remaining acceptance is the owner's live-screen review;
  keep IN REVIEW until that review.
- **T-593 — verified complete 12 Oct:** the read-only served-build scan at
  1366x768, 390x844 and 1920x1080 returned HTTP 200 on all six Portfolio and
  Development samples, with no visible text below 12 px, browser errors or
  horizontal overflow. Synthetic rows exercised Development ticket metadata;
  other API calls and non-local origins were blocked; no writes or service
  changes occurred. The current client service also passes all 1,410 Vitest
  tests, including the font-floor regression.
- **T-595 — verified complete 12 Oct:** the current-candidate mocked Playwright
  rerun passed 25 functional and 4 visual cases across Market Insight,
  Portfolio and Personal Trades at 1366x768 and 1673x908. The Personal Trades
  spec includes the <=10% largest-empty-area assertion from T-595-r2. All data
  is fixture-only and no visual baseline changed.
- **T-601 — verified complete 12 Oct:** the integrated T-673 builder uses
  expiry-specific identities and permits MODELLED replay without dated NFO
  snapshots. Current-candidate weekly identity, replay rejection and DTE suites
  pass (34 tests). The refreshed NIFTY/BANKNIFTY replay and T-597 DTE tables are
  in `T-601-index-backtest.md`; their synthetic option expectancy is negative
  across all four family/interval groups, and only two strict stored-stat
  holdout sessions are available. This closes the implementation/evidence
  ticket, not a profitability claim; REAL_OPTION history remains unavailable.
- **T-614 — verified complete 12 Oct:** with pytest installed in the existing
  isolated AIAD Python 3.11 venv and web dependencies installed from the exact
  lockfile with lifecycle scripts disabled, the AIAD suite passes (1,359 passed,
  1 skipped, one Starlette deprecation warning) and `aiad-web` `tsc --noEmit`
  passes. The suite includes the T-614 navigation/API-presence check, AIAD
  service API tests, and the MIA trade-desk tests.
- **T-650 — verified complete 12 Oct:** exact-SHA mocked Playwright passed at
  1366x768 and 1673x908. It checks first-row spacing, remaining iframe height,
  removal of the in-frame About row, and the shell help links; targeted Vitest
  passed 10 tests. No T-650 screenshot baseline file exists, so measured
  geometry assertions are the visual acceptance.
- **T-674 — verified complete 12 Oct:** the Node smoke-policy regression and
  Python wrapper test both pass. The allowlist accepts only loopback GET 503s
  for the exact optional catalogue/chart paths; all other failures remain
  blocking.
- **T-671 — verified complete 12 Oct:** the dispatcher regression and ops suite
  pass. The runner has also been exercised on the exact T-595 archive, with 16
  functional and 2 visual mocked browser tests passing; snapshots were not
  updated and backend calls stayed on loopback fixtures.
- **T-678 — verified complete 12 Oct:** current-candidate mocked Playwright
  passed 15 cases: page title/tab agreement on 14 desktop routes and canonical
  names in phone navigation. The targeted shell Vitest suite previously passed
  43 tests; no screenshots were changed in this verification.
- **T-679 — verified complete 12 Oct:** the architecture report documents the
  evidence-based Windows Docker boundary, replay-only Compose scope, broker
  exclusion, state and rollback expectations, and the staged implementation
  plan delivered with T-681. This closes the design-review ticket; runtime
  acceptance remains separate.
- **T-371:** the probability/sizing slice passes, but the broader D-005
  regime-conditioned decision audit remains open; do not close the umbrella row.

Other review rows remain unchanged until their own acceptance is reconciled.
Board totals are generated from the rows by `scripts/board_summary.py`.

## T-533 follow-up

The T-552 mocked browser fixture now checks four one-line index names with full
titles, the low/high bound spans and their fit, and 13 px heatmap symbols at
1366x768 and 1920x1080. The first run exposed an assertion bug: adjacent bound
spans do not contain a separating text node, while the measured range rows fit
their available width. The assertion now inspects the spans individually; no
layout change is needed. T-533 remains IN REVIEW until owner live-screen
acceptance.


## Owner review follow-up, 13 Oct 2026

The owner asked to close fixed tickets and reconcile the remaining Codex work. The
owner's explicit instruction is recorded as acceptance for the completed, merged
items below. Current merged main/develop SHA: `e3fcf3e3`.

Closed from IN REVIEW after checking their recorded acceptance evidence and merged
ancestry: T-533, T-584, T-670, T-673, T-678, T-680, T-681, T-682, T-720, T-721,
T-723, T-724, T-729, T-730, T-733, T-734, T-735, T-736, T-737, and T-738.
T-426 was closed as implemented by T-370 (`531eb549`). T-731 and T-388 are
SUPERSEDED: the final stacked chart layout is T-735, and Windows Docker plus
private Tailscale access replaces the old WSL-mirrored topology.

Still in review: T-722 (live KiteTicker state), T-732 (live margin/reachability
check), and T-452 (rerun the original layout-shift audit, including Desk at
390 px). At 15:24 IST the owner reported a live Kite session, but this execution
environment could not reach the Docker named pipe, localhost port 3300, or the
Tailnet hostname. No secrets or account figures were read; no broker writes were
made. The after-15:45 evidence tickets T-429 and T-485 were not run before their
allowed window.

Codex IN PROGRESS remains T-286 (re-scope state migration to Windows storage),
T-368 (replay inputs and historical rule execution), T-371 (remaining D-005
regime audit), and T-725 (dead-code/component audit). T-287 moved to IN REVIEW: its
shared gateway and WebSocket implementation are merged, with live verification
blocked by the host access issue above.
