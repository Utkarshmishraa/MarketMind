# IN REVIEW closure audit — 13 Oct 2026

The owner approved closing evidence-complete tickets while leaving explicit gaps open. This pass reviewed the 59 IN REVIEW rows present on `develop` at `fdc881ef`, then completed browser checks against the same working tree at `dba37c74`. Eight met their recorded scope and have been moved from the active board to the October archive. The remaining 51 stay IN REVIEW; their rows describe the open acceptance or reviewer work.

## Closed

| Ticket | Evidence for closure |
|---|---|
| T-529 | Recorded live read-only audit covered Personal trades, Portfolio, Dashboard, Market insight and F&O at 1366/1920 (10/10 HTTP 200, no browser/5xx errors, overflow or text below 12 px); old-code regression, 25 affected tests and 4 visuals passed. Desk scope remains separately assigned to T-531. |
| T-557 | Exit-study report contains 19 preregistered variants across real/modelled evidence with held-out results. The owner decided to keep current exit rules and rebuild entry signals first; this ticket required a study and decision, not changing live rules. |
| T-622 | Mocked WSL Playwright `tests/e2e/desk-v2-ui.cjs` exited 0 with all assertions passing, including the text floor and sound-control layout checks. |
| T-609 | `tests/ops/test_launch_opens_only_mia_dashboard.py` passed in the ops suite; its acceptance is one MIA dashboard tab. |
| T-652 | Node desk model/contract tests: 35 passed; mocked WSL Playwright `tests/e2e/desk-v2-ui.cjs` exited 0, including the bearish option-side label and price-direction checks. |
| T-623 | `bash scripts/precheck.sh ops` on clean HEAD `fdc881ef`: **PRECHECK PASSED**, 529 passed, 9 skipped. |
| T-645 | Existing row records all three develop regressions green and 20 tests passing; acceptance is the orchestrator suite green. |
| T-647 | `node --test mia/tests/test_t389_desk_model.js mia/tests/test_t647_desk_review_contract.js`: **35 passed, 0 failed**; the carried closed-leg contract is asserted. |

## Kept open

The other 51 tickets remain IN REVIEW because their own status/scope still calls for one or more of: a live Kite or Docker check (T-287, T-429, T-485, T-508, T-521, T-526, T-548, T-722, T-732); a reboot, replayed session, or production/install run (T-297, T-507, T-517, T-564, T-565, T-567); unfinished ticket slices or dependent consumers (T-292, T-370, T-371, T-487, T-488, T-495, T-498, T-501, T-502, T-504, T-547, T-552, T-566, T-586, T-591, T-606, T-620, T-633, T-642); pending owner/peer UX or product review (T-348, T-366, T-520, T-607, T-608, T-610, T-611, T-612, T-725, T-739); or exact acceptance suites/evidence not yet verified (T-452, T-516, T-618, T-653, T-654, T-657, T-659). T-526/T-722/T-732 also depend on market-session broker or account-facing observations; no account values, credentials, or write actions were used here.

Some reasons overlap; the current board row is authoritative for each ticket. The attempted Windows Vitest run could not start because filesystem `realpath` returned EPERM; this is not recorded as a pass. The mocked Desk Playwright suite was rerun in WSL and exited 0 with all assertions passing. Targeted WSL ops checks passed (21 tests); the clean ops precheck passed as above.
