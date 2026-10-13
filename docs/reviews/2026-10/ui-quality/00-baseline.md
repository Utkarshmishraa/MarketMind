# T-616 phase 1: UI quality baseline (9 Oct 2026, 20:36 to 21:10 IST)

Author: Claude QA/frontend baseline agent. Mission: `docs/missions/2026-10-ui-quality-mission.md`. Nothing was fixed and no
application code was changed.

**Two versions were tested; keep them apart.**

| What | Commit | Notes |
|---|---|---|
| Suites (precheck, desk e2e) | repo HEAD: `b0f96e0` for the precheck, which started 20:36; `b7d3964` for the desk e2e and the reruns | Clean `git archive` copies in WSL `/tmp`. |
| Live app (measurements, screenshots) | `/opt/marketmind` at `400fd07` (`main`, 18:01) | 44 commits behind develop. T-606, T-607, T-608 and T-610 are on develop and **not deployed**, so several live defects below may already be fixed on develop (marked *fixed on develop, unverified live*). |

The live run happened after the close (market CLOSED, Kite quotes about 3 h old). In-session behaviour (polling under load, live
P&L motion) is not in this baseline.

## 1. Suite results

### 1a. `scripts/precheck.sh all` (HEAD `b0f96e0`)

| Stage | Result |
|---|---|
| client vitest | **84 files / 1,298 tests passed** |
| client `next build` | passed |
| orchestrator/tests | **1 failed**, 2,795 passed, 24 skipped |
| signal_engine/tests | 745 passed, 8 skipped |
| trade_tracker/tests | 204 passed |
| insight_data/tests | 115 passed |
| market_observability/tests | 10 passed |
| athena tests (`-k "not native_windows"`) | 543 passed, 1 deselected |
| tests/ops | **1 failed**, 445 passed, 8 skipped |
| Overall | **PRECHECK FAILED (all)** |

Failing tests:
1. `mia/orchestrator/tests/test_t360_session_schedule.py::test_no_new_hard_coded_session_close_in_python`. Cause:
   `replay_lab/tools/target_exit_study.py:52-54` hard-coded 09:15-15:30. **Already fixed by `67007cc` (20:47).** The test
   was rerun on `b7d3964` and passed (33 passed).
2. `tests/ops/test_study_fresh_export.py::test_fresh_session_behaviour`. It fails only in the precheck environment.
   - The precheck copies the repo to WSL `/tmp`. The test then hands `/tmp/.../scripts/MarketMind-Shared.ps1` to Windows
     `powershell.exe`, which cannot resolve a WSL `/tmp` path ("is not recognized as the name of a cmdlet").
   - It is a harness problem, not a product defect: either the test skips when the path is not on `/mnt/<drive>`, or
     `precheck.sh` stages the copy on `/mnt/c`. It needs its own ticket.

### 1b. Desk browser suites `tests/e2e/*-ui.cjs` (HEAD `b7d3964`, Chromium from `/home/utkarsh/.cache/ms-playwright`)

| Suite | Result | Time |
|---|---|---|
| alert-acks-ui | PASS | 18 s |
| alerts-fx-ui | PASS | 40 s |
| coach-ui | PASS | 4 s |
| **desk-v2-ui** | **FAIL** (2 of 2 runs, deterministic): `AssertionError: T-527: the last step stays in view` (`tests/e2e/desk-v2-ui.cjs:789`) | 63 s |
| ideas-view-ui | PASS | 8 s |
| observed-ui | PASS | 8 s |
| outcomes-ui | PASS | 4 s |
| picks-ui | PASS | 10 s |
| plan-ui | PASS | 5 s |
| scanner-ui | PASS | 7 s |

- **9 of 10 suites pass.**
- desk-v2-ui stops at its first failed assertion, so every check after the T-527 block did not run at HEAD. Treat those
  checks as unexecuted, not passed.
- `scripts/release-gate.sh` runs every `*-ui.cjs` (lines 106-120), so **the release gate is red at HEAD** until this is fixed.

Not run here:
- The client Playwright specs (`mia/athena/app/client/tests/e2e/*.spec.ts`). T-618 runs them in the gate through
  `scripts/client-e2e.sh`. T-615 already records the Portfolio spec failure.
- `tests/e2e/run-smoke.sh`.

## 2. Live measurements (read-only)

How it was measured:
- Headless Chromium against 127.0.0.1 on the live laptop: Athena :3000, desk :8001, AIAD :3100.
- **Every request that was not GET, HEAD or OPTIONS was aborted in the browser and recorded**, so no page load could write.
  Nothing was clicked and no service was restarted.
- One fresh browser context per viewport (empty localStorage, which is what a first-time viewer sees). The page was measured
  6 s after the first meaningful content appeared.
- Script: kept in the agent scratchpad, not committed. Its logic: `measure()` walks the DOM. The lead can ask for the script
  to be added under `scripts/` if wanted.
- Screenshots: `docs/designs/screens/2026-10-09-ui-baseline/<route>_<WxH>.png`, 104 files, viewport only. **They show
  personal P&L. Do not git-add them.**

Column meanings:
- *Doc wider*: `documentElement` or `body` `scrollWidth` is greater than the viewport width.
- *Sideways scrollers*: visible elements with `overflow-x: auto|scroll` whose content is wider than the box (name, then
  client→scroll width).
- *Page V-scroll*: the document is taller than the viewport.
- *Inner V-scrollers*: count of visible `overflow-y: auto|scroll` boxes whose content overflows.
- *Min font*: the smallest computed `font-size` among visible text.
- *FCP / first content*: first-contentful-paint, then the time until `main` (or `#desk-v2`) holds more than 200 characters
  of non-"Loading…" text. "n/a (iframe)" means the page content is an iframe.
- *Writes blocked*: POSTs the page tried during load (all by design, see defect D-13).

Console errors and failed requests:
- **Zero console errors, zero page errors and zero 4xx/5xx or timed-out requests on all 104 loads.**
- Aborted Next.js `_rsc` prefetches (cancelled when the page closed) were excluded as noise.

<!-- table generated from the capture JSON -->
| Route | Size | Console err | Failed req | Doc wider | Sideways scrollers | Page V-scroll (doc h / vh) | Inner V-scrollers | Min font px (sample) | Text nodes < 12 px | FCP / first content ms | Slow req > 3 s | Writes blocked | DOM nodes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| /dashboard | 1280x720 | 0 | 0 | no | div.DashboardV2_movers.DashboardV2_fillBody (196->208) | no | 4 | 12 | 0 | 84 / 140 | 0 | 1 | 630 |
| /dashboard | 1366x768 | 0 | 0 | no | 0 | no | 2 | 12 | 0 | 148 / 181 | 0 | 1 | 623 |
| /dashboard | 1536x730 | 0 | 0 | no | 0 | no | 4 | 12 | 0 | 80 / 117 | 0 | 1 | 625 |
| /dashboard | 1673x908 | 0 | 0 | no | 0 | no | 0 | 12 | 0 | 68 / 84 | 0 | 1 | 624 |
| /personal-trades | 1280x720 | 0 | 0 | no | 0 | **YES 8060/720** | 2 | 12 | 0 | 76 / 107 | 0 | 1 | 1411 |
| /personal-trades | 1366x768 | 0 | 0 | no | 0 | **YES 8002/768** | 2 | 12 | 0 | 68 / 88 | 0 | 1 | 1412 |
| /personal-trades | 1536x730 | 0 | 0 | no | 0 | **YES 7906/730** | 2 | 12 | 0 | 64 / 92 | 0 | 0 | 1411 |
| /personal-trades | 1673x908 | 0 | 0 | no | 0 | **YES 7906/908** | 2 | 12 | 0 | 72 / 81 | 0 | 1 | 1411 |
| /market-insight | 1280x720 | 0 | 0 | no | nav.MarketInsightV2_rail (500->1234); div.MarketInsightV2_tblWrap | no | 1 | 12 | 0 | 80 / 116 | 0 | 1 | 408 |
| /market-insight | 1366x768 | 0 | 0 | no | nav.MarketInsightV2_rail (500->1234); div.MarketInsightV2_tblWrap (482->764) | no | 1 | 12 | 0 | 92 / 108 | 2 | 1 | 408 |
| /market-insight | 1536x730 | 0 | 0 | no | nav.MarketInsightV2_rail; div.MarketInsightV2_tblWrap | no | 1 | 12 | 0 | 64 / 81 | 0 | 1 | 407 |
| /market-insight | 1673x908 | 0 | 0 | no | nav.MarketInsightV2_rail; div.MarketInsightV2_tblWrap | no | 1 | 12 | 0 | 72 / 86 | 0 | 0 | 408 |
| /chart | 1280x720 | 0 | 0 | no | 0 | no | 1 (ChartV2_root 519->9078) | 12 | 0 | 84 / 107 | 0 | 1 | 907 |
| /chart | 1366x768 | 0 | 0 | no | 0 | no | 1 (ChartV2_root 607->9052) | 12 | 0 | 84 / 120 | 0 | 1 | 916 |
| /chart | 1536x730 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 64 / 88 | 0 | 1 | 907 |
| /chart | 1673x908 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 76 / 79 | 0 | 1 | 907 |
| /news | 1280x720 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 68 / 101 | 0 | 1 | 357 |
| /news | 1366x768 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 64 / 82 | 0 | 1 | 348 |
| /news | 1536x730 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 64 / 91 | 0 | 1 | 357 |
| /news | 1673x908 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 60 / 83 | 0 | 1 | 358 |
| /portfolio | 1280x720 | 0 | 0 | no | 0 | no | 0 | 12 | 0 | 84 / 128 | 0 | 1 | 147 |
| /portfolio | 1366x768 | 0 | 0 | no | 0 | no | 0 | 12 | 0 | 84 / 73 | 0 | 1 | 145 |
| /portfolio | 1536x730 | 0 | 0 | no | 0 | no | 0 | 12 | 0 | 76 / 77 | 0 | 0 | 143 |
| /portfolio | 1673x908 | 0 | 0 | no | 0 | no | 0 | 12 | 0 | 60 / 97 | 0 | 1 | 143 |
| /session | 1280x720 | 0 | 0 | no | 0 | no | 1 (SessionV2_root 519->2858) | 12 | 0 | 108 / 150 | 1 | 1 | 376 |
| /session | 1366x768 | 0 | 0 | no | 0 | no | 1 (SessionV2_root 607->2742) | 12 | 0 | 68 / 91 | 1 | 1 | 377 |
| /session | 1536x730 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 88 / 116 | 1 | 1 | 376 |
| /session | 1673x908 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 120 / 150 | 1 | 1 | 375 |
| /settings | 1280x720 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 80 / 124 | 0 | 1 | 487 |
| /settings | 1366x768 | 0 | 0 | no | 0 | no | 1 (SettingsV2_root 607->3177) | 12 | 0 | 76 / 90 | 0 | 1 | 489 |
| /settings | 1536x730 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 76 / 100 | 0 | 1 | 488 |
| /settings | 1673x908 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 76 / 87 | 0 | 1 | 489 |
| /system | 1280x720 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 84 / 902 | 0 | 1 | 219 |
| /system | 1366x768 | 0 | 0 | no | 0 | no | 1 (SystemLinks_page 607->976) | 12 | 0 | 76 / 778 | 0 | 0 | 220 |
| /system | 1536x730 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 84 / 999 | 0 | 0 | 218 |
| /system | 1673x908 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 52 / 570 | 0 | 0 | 219 |
| /batches | 1280x720 | 0 | 0 | no | 0 | no | 2 | 12 | 0 | 72 / 86 | 1 | 1 | 213 |
| /batches | 1366x768 | 0 | 0 | no | 0 | no | 2 | 12 | 0 | 88 / 126 | 0 | 0 | 211 |
| /batches | 1536x730 | 0 | 0 | no | 0 | no | 2 | 12 | 0 | 68 / 91 | 0 | 0 | 212 |
| /batches | 1673x908 | 0 | 0 | no | 0 | no | 2 | 12 | 0 | 76 / 77 | 0 | 1 | 212 |
| /development | 1280x720 | 0 | 0 | no | 0 | no | 5 | 12 | 0 | 56 / 187 | 0 | 1 | 1180 |
| /development | 1366x768 | 0 | 0 | no | 0 | no | 5 (columns up to 338->49576) | 12 | 0 | 76 / 308 | 0 | 1 | 1181 |
| /development | 1536x730 | 0 | 0 | no | 0 | no | 5 | 12 | 0 | 68 / 192 | 0 | 1 | 1180 |
| /development | 1673x908 | 0 | 0 | no | 0 | no | 5 | 12 | 0 | 148 / 341 | 0 | 0 | 1180 |
| /ux-designs | 1280x720 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 76 / 201 | 0 | 0 | 420 |
| /ux-designs | 1366x768 | 0 | 0 | no | 0 | no | 1 (UxDesigns_page 607->2121) | 12 | 0 | 72 / 176 | 0 | 1 | 418 |
| /ux-designs | 1536x730 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 64 / 183 | 0 | 0 | 418 |
| /ux-designs | 1673x908 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 92 / 296 | 0 | 1 | 419 |
| /insight | 1280x720 | 0 | 0 | no | 0 | no | 0 | 12 | 0 | 72 / n/a (iframe) | 9 | 5 | 104 |
| /insight | 1366x768 | 0 | 0 | no | 0 | no | 0 | 12 | 0 | 80 / n/a (iframe) | 3 | 5 | 106 |
| /insight | 1536x730 | 0 | 0 | no | 0 | no | 0 | 12 | 0 | 80 / n/a (iframe) | 5 | 5 | 104 |
| /insight | 1673x908 | 0 | 0 | no | 0 | no | 0 | 12 | 0 | 56 / n/a (iframe) | 5 | 0 | 106 |
| /chat (redirect to AIAD) | 1280x720 | 0 | 0 | no | 0 | no | 0 | 12.48 | 0 | 80 / 88 | 0 | 0 | 65 |
| /chat | 1366x768 | 0 | 0 | no | 0 | no | 0 | 12.48 | 0 | 64 / 92 | 0 | 0 | 65 |
| /chat | 1536x730 | 0 | 0 | no | 0 | no | 0 | 12.48 | 0 | 72 / 142 | 0 | 0 | 65 |
| /chat | 1673x908 | 0 | 0 | no | 0 | no | 0 | 12.48 | 0 | 60 / 90 | 0 | 0 | 65 |
| /audit (redirect to /settings) | 1280x720 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 120 / 148 | 0 | 1 | 487 |
| /audit | 1366x768 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 108 / 146 | 0 | 0 | 487 |
| /audit | 1536x730 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 124 / 155 | 0 | 1 | 487 |
| /audit | 1673x908 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 120 / 140 | 0 | 1 | 487 |
| /backtesting | 1280x720 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 68 / 85 | 0 | 0 | 149 |
| /backtesting | 1366x768 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 112 / 128 | 0 | 1 | 144 |
| /backtesting | 1536x730 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 88 / 81 | 0 | 1 | 144 |
| /backtesting | 1673x908 | 0 | 0 | no | 0 | no | 0 | 12 | 0 | 148 / 194 | 0 | 0 | 145 |
| /ledger-maintenance (redirect to /settings) | 1280x720 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 148 / 189 | 0 | 1 | 487 |
| /ledger-maintenance | 1366x768 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 112 / 149 | 0 | 1 | 487 |
| /ledger-maintenance | 1536x730 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 140 / 164 | 0 | 1 | 487 |
| /ledger-maintenance | 1673x908 | 0 | 0 | no | 0 | no | 1 | 12 | 0 | 88 / 139 | 0 | 1 | 487 |
| /orchestrator (desk in frame) | 1280x720 | 0 | 0 | no | 0 | no | 0 (frame 2) | 12 (frame: **11**, 4 nodes < 12 px, **12,146 DOM**) | 0 | 48 / n/a (iframe) | 11 | 6 | 102 |
| /orchestrator | 1366x768 | 0 | 0 | no | 0 | no | 0 (frame 2) | 12 (frame: **11**, 4 nodes < 12 px, 12,146 DOM) | 0 | 76 / n/a (iframe) | 1 | 6 | 101 |
| /orchestrator | 1536x730 | 0 | 0 | no | 0 | no | 0 (frame 2) | 12 (frame: **11**, 4 nodes < 12 px, 12,146 DOM) | 0 | 80 / n/a (iframe) | 2 | 6 | 102 |
| /orchestrator | 1673x908 | 0 | 0 | no | 0 | no | 0 (frame 2) | 12 (frame: **11**, 9 nodes < 12 px, 12,146 DOM) | 0 | 84 / n/a (iframe) | 2 | 6 | 103 |
| desk :8001 | 1280x720 | 0 | 0 | no | 0 | no | 2 (dv-list 431->5135, dv-casebody 494->1310) | **11** `b "AI assistant"` | 5 | 264 / **987** | 4 | 1 | **12,139** |
| desk :8001 | 1366x768 | 0 | 0 | no | 0 | no | 2 | **11** `b "AI assistant"` | 5 | 272 / **1,200** | 4 | 1 | **12,139** |
| desk :8001 | 1536x730 | 0 | 0 | no | 0 | no | 2 | **11** `b "AI assistant"` | 5 | 228 / **985** | 4 | 1 | **12,139** |
| desk :8001 | 1673x908 | 0 | 0 | no | 0 | no | 2 | **10.83** `small.num "20:53:30 IST"` | 12 | 240 / **1,049** | 2 | 1 | **12,139** |
| AIAD ?tab=chat | 1280x720 | 0 | 0 | no | 0 | YES 910/720 | 0 | 12.48 | 0 | 52 / 76 | 0 | 0 | 70 |
| AIAD ?tab=chat | 1366x768 | 0 | 0 | no | 0 | YES 938/768 | 0 | 12.48 | 0 | 100 / 107 | 0 | 0 | 70 |
| AIAD ?tab=chat | 1536x730 | 0 | 0 | no | 0 | YES 916/730 | 0 | 12.48 | 0 | 52 / 72 | 0 | 0 | 70 |
| AIAD ?tab=chat | 1673x908 | 0 | 0 | no | 0 | YES 1019/908 | 0 | 12.48 | 0 | 88 / 116 | 0 | 0 | 70 |
| AIAD ?tab=repo | all 4 | 0 | 0 | no | 0 | no | 0 | 12.48 | 0 | 36-76 / 67-165 | 0 | 0 | 49 |
| AIAD ?tab=market | all 4 | 0 | 0 | no | 0 | YES 8054/vh | 0 | **11.56** `code "ENTRY_TRIGGER_UNAVAILABLE"` | 10 | 40-56 / 63-142 | 0 | 0 | 1297 |
| AIAD ?tab=knowledge | all 4 | 0 | 0 | no | 0 | no | 0 | 12.48 | 0 | 40-60 / 70-83 | 0 | 0 | 65 |
| AIAD ?tab=requests | all 4 | 0 | 0 | no | 0 | YES 6734/vh | 0 | 12.48 | 0 | 40-64 / 42-84 | 0 | 0 | 1279 |
| AIAD ?tab=history | all 4 | 0 | 0 | no | 0 | YES 8145/vh | 0 | 12.48 | 0 | 40-52 / 68-177 | 0 | 0 | 1513 |
| AIAD ?tab=overview | all 4 | 0 | 0 | no | 0 | YES 5058-5159/vh | 0 | 12.48 | 0 | 36-64 / 68-98 | 0 | 0 | 520 |

Notes on the table:
- **Document width:** no route made the document wider than the viewport at any size.
- **Element leaks:** no visible element extended past the right edge. The only off-viewport boxes are clipped by an
  `overflow: hidden` ancestor:
  - Market insight: question buttons out to x=1,787, inside the sideways rail.
  - Desk: `span.dw-chiptext` out to x=1,999, `#fx-ctl` and `button.fx-test`. They are clipped, which is defect D-07.
- **Slow requests (>3 s) during load:**
  - Orchestrator `market-context?symbol=NIFTY|BANKNIFTY`: 3.3-3.6 s.
  - `premarket-plan`: 3.6-4.2 s, also through Athena on /session, on every load.
  - `nifty-context`: 3.3 s.
  - `batch-health`: 3.4 s.
  - Insight :4173 `oi/analytics`, `option-chain`, `smart-money`, `decision`: 3.8-4.1 s.
  - Athena `market-insight/signals/atm-signals`, `smart-money`: 3.3 s.
  - Static desk files (`alerts-fx.js` 3.97 s, `coach-content.json` 3.45 s) and `/health` (3.4 s) were also slow during
    the desk load (see D-09).
- **/system first content (570-999 ms)** is the slowest Athena page. Every other Athena route shows content within 75-310 ms.

## 3. Top defects found

Severity follows the mission: P0 = wrong trading information, misleading status or blocked workflow; P1 = broken primary
workflow or recurring defect; P2 = inconsistency or responsive; P3 = cosmetic. Screenshots are named `<route>_<size>.png` in the
baseline folder.

| ID | Sev | Route / size | Defect | Repro | Suspected root cause |
|---|---|---|---|---|---|
| D-01 | **P1** | desk e2e, HEAD `b7d3964` | `desk-v2-ui.cjs` fails deterministically: "T-527: the last step stays in view". The release gate is red, and every desk-v2 check after the T-527 block is unexecuted. | WSL: `PLAYWRIGHT_BROWSERS_PATH=/home/utkarsh/.cache/ms-playwright node tests/e2e/desk-v2-ui.cjs` on a clean archive of HEAD | A recent desk layout change. Candidates are `9b460d1` (T-606 follow-up, "widen left idea list") and `63fed83` (T-606 columns): the case column becomes narrower/taller, or the pinned decision bar covers the last `.dv-flow` step after scrolling to the bottom. scrollTop is kept (that assertion passes); only the visibility check fails. |
| D-02 | **P1** | /personal-trades, all 4 sizes (live) | The page itself scrolls: document 7,906-8,060 px tall in a 720-908 px viewport. Trade list and trade file get about 250 px each. This is the recurring "cut at the bottom". | Open `/personal-trades` at 1536x730, then `document.documentElement.scrollHeight` | T-607 root cause: visually hidden, absolutely placed copy fields inside the list and file scrollers had no positioned ancestor and pushed the document. *Fixed on develop `854dcb8`, unverified live.* T-632's mocked route sweep found the same containing-block omission on Athena's clipped shell and page scroll roots (`CriticalBanner` and sr-only page headings); the shared roots now establish the positioning context. 171 client e2e tests and 10 visual tests pass; no visual baseline changed because the fix changes positioning context without changing rendered geometry. |
| D-03 | **P1** | /chart, all sizes (live) | The candle chart starts at y≈620 at 1366x768; only about 140 px of chart is visible. `ChartV2_root` scrolls 607→9,052 px, with the shell header plus the page's own "Live chart" header above it. The chart is the page's primary content. | Open `/chart` at 1366x768 (`athena-chart_1366x768.png`) | Toolbar help text and notes sat above the chart, and the page root was an inner scroller. T-610 `f8521eb` put notes below it. T-641 moves all chart controls into one compact full-width row, separate from the one-row status strip: mocked chart height is 543 px at 1536x730 (was 385), 491 at 1280x720, 721 at 1673x908 and 893 at 1920x1080; no page/sideways scroll and text stays ≥12 px. The 1366x768 and 1673x908 images were regenerated from the mocked real-browser run because the final chart now shows the index rail open first, Ideas and My trades collapsed below it, and the compact controls above the grid; the previous screenshots captured the old wrapped toolbar and rail state. |
| D-04 | **P1** | desk + /personal-trades (live) | The same closed trade (NIFTY 13 Oct 22600 PE) shows different P&L and charges on two surfaces. The desk case file says "loss ₹1,036.75 before charges (**charges UNKNOWN**)" and the lane shows −₹1,037. Personal trades says "loss ₹1,181.42 after charges", with charges ₹144.67. Each figure is labelled, but the desk calls UNKNOWN a value the app already knows. | Desk at 1366x768, first closed row; Personal trades with the same row selected (`desk-8001_1366x768.png`, `athena-personal-trades_1536x730.png`) | The desk case file reads Tracker closed-trade data without the `costs.yaml` charge model that Personal trades applies, so there are two P&L builders. Check whether it should be P0 under "wrong trading information". |
| D-05 | **P1** | /personal-trades band, 1536x730 (others likely) | Summary-band money values overrun into the next column: "Charges today ₹2,327.75 = 1.43 R (acct" overlaps "₹0.00" (Open P&L), and "₹7,415.38 · 4.55 R (acct" overlaps "12" (Trades today). The numbers read as one string. | `athena-personal-trades_1536x730.png`, top band | Fixed-width band grid. Values are `nowrap` with no `min-width: 0` or ellipsis, and long "= x R (acct)" suffixes are inline. T-607 made the band compact, so re-measure on develop. |
| D-06 | **P1** | desk :8001 + frame, all sizes | Desk performance: 12,139 DOM nodes (budget 3,000), first content 1.0-1.8 s (Athena pages ~0.1 s). During load, Orchestrator static files and `/health` take 3.4-4.0 s, so the server is busy with slow handlers (`market-context` 3.3-3.6 s, `premarket-plan` 3.6-4.2 s). | Load `:8001/` with DevTools network open | The hidden v1 dashboard still lives in the DOM and polls (T-585, see the inventory: dashboard.js `fetchAll` 30 s, context-panel ×2, engine-strip, release-ui, trade-alarm, option-alerts). Slow synchronous handlers block the event loop (T-526, T-566). This is a recurring defect. |
| D-07 | P2 | desk right column, all 4 sizes, direct and framed | The sound control row overflows. The "Alert sound" label is drawn over the NIFTY-bias "why?" chip, "Sound test" is cut at the right edge, and `#fx-ctl` and `button.fx-test` are clipped by the column. | `desk-8001_1366x768.png` top-right | `adoptFx` moves the alerts-fx controls into `#dv-fxslot` next to `#dv-watchslot` in the narrow right column created by T-606. `.dw-slot` uses max-width 52%, with `nowrap` chips and no wrap or priority rule. Same family as T-529 D7. |
| D-08 | P2 | Athena shell, every page | The shell header is 2 rows (~140 px) at 1366 and wider, and **3 rows (~180 px) at 1280**: Learn/Tour/refresh/density wrap. Pages also repeat Learn/Tour in their own header (Dashboard, Session, Chart, Personal trades), so two sets of the same controls show. | `athena-dashboard_1280x720.png`, `athena-session_1366x768.png` | `shell-v2/Strip.jsx` layout. Page-level `TopBar`/`PageFrame` duplicate the shell controls. *T-607 header one row on develop, unverified live;* the duplicated page controls are not in T-607. |
| D-09 | P2 | /dashboard 1280x720 (also 1536x730) | Cards in the bottom band clip content. Realised net shows "+₹19,493…" (money value cut by an ellipsis). Movers % is cut ("+4.7"; Movers scrolls sideways 196→208). Sector names wrap into 2-line labels that overlap the next row ("Informat ion…", "Automo bile an…"). Daily-budget text is cut. | `athena-dashboard_1280x720.png` | `DashboardV2_fillBody` cards have fixed heights with `nowrap`/ellipsis on figures. The 3-row shell (D-08) leaves about 470 px. Sector bars use a fixed label column. |
| D-10 | P2 | /market-insight, all sizes (live) | The question tabs scroll sideways (rail 500→1,234 px; the third tab is cut at "Is th"), and the answer table wrap scrolls sideways (482→764). Two Kite chips side by side read "KITE_CLOSED" and "KITE ACTIVE". | `athena-market-insight_1366x768.png` | *T-608 `a7f8935` on develop ("every question a visible tab, no sideways scroll"), unverified live.* The source mode and broker session were separate builders. T-628 combines them into one settings link, for example `KITE ACTIVE · RECORDED DATA`, preserving both facts without showing contradictory Kite statuses. |
| D-11 | P2 | desk :8001, all sizes | Font floor broken: 11 px (`b "AI assistant"`, 4-5 nodes) at 1280-1536, and **10.83 px** (strip clock `small.num`, 12 nodes < 12 px) at 1673x908, the live machine's size. | Load `:8001/` at 1673x908 and scan computed font sizes | A desk-v2.css strip media query at 1600 px and wider (the T-529 D11 "strip exception"), plus a `small` inside a scaled `em` context. It conflicts with the standing ≥12 px rule (T-509/T-593). |
| D-12 | P2 | /session, /settings, /ux-designs, /system, /development, /news | "One screen per page" is not met: the page root is an inner scroller (Session 607→2,742 px, Settings 607→3,177, UX designs 607→2,121, System 607→976). Development columns hold up to 49,576 px each, with 5 nested scrollers. | Measure `scrollHeight` of the page root | **T-629 Session:** root fills the shell viewport; readiness remains visible, primary panels contain overflow, Controls is collapsed. **Settings:** section rail and Kite status remain visible while selected content scrolls in its panel. **UX designs:** instructions collapse by default; cards use a bounded region. **System:** four groups share a compact 2×2 grid with all 21 fixture services visible. **Development:** each stage shows two task previews; remaining rows are available in an explicit collapsed list. **News:** its existing bounded root and feed region already keep filters and the newest story in the shell viewport; no layout code change was needed. Fixed-time 1366×768 screenshots capture the resulting states. |
| D-13 | P3 | every Athena page, desk | Every page view writes. Athena sends `POST /mia-backend/orchestrator/api/operations/events` (batched telemetry, `lib/telemetry.js`), and the desk sends `POST /api/orchestrator/alerts/history/marks` (alert "displayed" marks, `alert-acks.js:283`). This is by design, but a read-only viewer (LAN read-only mode) gets refused writes, and "GET-only" audits always see writes. | Block non-GET requests in the browser and load any page | Design choice; record the behaviour for LAN read-only mode (refused silently? retried?). Not a UI bug. |
| D-14 | P3 | Athena shell, all pages | The version tag on the live machine reads **"development"**. | Any page, top-left | The Next config returned the literal fallback `development` when the build environment had no CalVer. T-630 now resolves the promoted CalVer first, then the build SHA for an untagged production build; local builds display `dev`. The version is still compiled into the same plain shell label, so geometry and screenshots do not change. |
| D-15 | P2 | desk frame (/orchestrator), 1536x730, fresh profile | On first load the desk tour card opens over the ideas list. | `athena-orchestrator_1536x730.png` | `desk-tour.js` starts when its localStorage flag is missing (first visit only). The open question is whether it should start inside the Athena frame and in market hours. |
| D-16 | P2 | desk strip, 1280-1536 | The status strip wraps to 2-3 rows (~95 px at 1366): "↻ 20:46:39" and "?" drop to row 3. T-529 D8 recurring. | `desk-8001_1366x768.png` | Strip pills have no priority/overflow rule below 1600 px. |
| D-17 | P3 | /personal-trades | Resolved in T-631 (`d8dfc53`): the range chip now reads weekday + day + month (for example, "Thu 10 Sep – Sat 10 Oct") using the shared IST date formatter. | Personal trades filter row | The short numeric formatter was ambiguous. This is a text-only change; no visual baseline refresh was needed because the control geometry is unchanged. |
| D-18 | P2 (Codex T-617) | AIAD ?tab=market | The "Trade desk" table is still live: entry/stop/targets have **no unit (premium vs underlying)**, and intraday option ideas show status "ACTIVE" at 20:44, after the close. The page scrolls (8,054 px), and its `code` labels are 11.56 px. Other AIAD tabs also scroll (5,000-8,145 px). | `aiad-market_1366x768.png` | T-614 (remove the AIAD trade desk) is not deployed. The status comes from the idea lifecycle without an end-of-session lapse. |
| D-19 | P3 | /personal-trades, option legs | The Tracker payload includes `underlying_ltp`, `underlying_as_of` and `underlying_source`, but the trade file showed only the spot with no age and the list omitted the underlying quote. | T-639 mocked Playwright at 1366×768 and 1673×908 | Resolved in T-639 (`fcb467a`): the trade file shows underlying spot + age with source/timestamp in its title, and each option row shows a compact spot/age line beneath the premium. Missing price or timestamp stays explicitly unavailable with the Tracker reason in the title. The list label is compact to keep the age readable in the narrow column. |
| D-20 | P2 | /market-insight v2, opened drawers and Reference sections, 1280/1673 | Full option chain and confluence tables widened their inner wrappers (chain 1132→1047 px); the Reference paper journal and ATM matrix also scrolled sideways. | T-640 fixture Playwright, old-build failure plus 1280/1673 browser checks | Resolved in T-640 (`15c0a48`): the chain drawer opens in the selectable compact mode; confluence uses Key/Calls/Puts column choices with a sticky strike; Reference ATM rows use a fixed, wrapping table and the journal uses compact trade cards. Four drawer screenshots refreshed because the visible column layout changed. No page widening or inner sideways scrolling in any tested state. |
| D-21 | P3 | Dashboard v2, index tiles + heatmap, in session / closed | Refresh intervals were represented as 5 s for indices and 15 s for companies in session, 60 s after close, but tests only checked the interval config and did not exercise timer callbacks. | T-635 fake-timer unit test (fixed fixtures; no live requests) | T-635 (`3ac662d`) exports the same scheduler used by both polling hooks and proves 3 index ticks / 1 heatmap tick in 15 s, then 1 tick each over 60 s while closed. The cadence was already in place in `851231a`; no visual geometry changed, so screenshots were not refreshed. |
| D-22 | P3 | Market Insight, Personal trades and Athena shell after 15:30 | Old quote timestamps could still show amber STALE on Insight panels and the shell Kite pill; Personal trades said `closed · 15:30` but did not consistently identify the official close. | T-636 mocked closed-session browser checks at fixed time; stale/error fixtures | Resolved in T-636: closed Insight data is neutral `closed · last 15:30`, shell Kite status uses a muted close marker even when age is unavailable, and Personal trades uses the same wording for fills and price status. No layout geometry changed; visual screenshots were not refreshed. The desk pill remains in Claude's lane. |
| D-23 | P2 | /personal-trades v2 closed-trades list, in session | After the initial Tracker trades response, a just-closed trade did not appear until the user changed range or refreshed manually. | Mocked Playwright with fixed session time; old build made only one trades request after 30 s | Resolved in T-637 (`9b995b1`): closed trades now refresh every 30 s while the Tracker reports market OPEN; hidden tabs skip timer requests and refresh on visibility return, and closed sessions do not start a poll. The range remains in the load callback dependencies, so changing the date range resets the poll. No layout geometry changed and screenshots were not refreshed. |
| D-24 | P2 | /personal-trades trade file, key figures and Learn glossary | At 1673 px the six key figures expanded to four columns, leaving an unbalanced grid; after opening the glossary, turning Learn off left the glossary visible. Closed trade entry and exit dates showed numeric month-day strings such as `09-09`. | T-638 mocked Playwright at 1366/1673 and fixed 9 Sep fixture; old build showed 4 columns and retained glossary after Learn OFF | Resolved in T-638 (`b816f73`): force 3 columns at desktop widths 1300 px and above, close and hide the glossary when Learn turns off, and format trade dates as day + short month (`9 Sep`). Four T-607 fixture screenshots refreshed to record the card layout change. |
| D-25 | P1 | Personal trades v1/v2, Dashboard v2 Your day, Portfolio | The Next.js pages read P&L aliases and `costs.total`, which excluded square-off charges and could diverge from Tracker's T-620 per-leg contract or hide the source reason. | T-646 mocked fixture with gross 1,500, charges 220 (including square-off), net 1,280, and a distinct `costs.total` of 161; old-build browser checks failed because contract values were absent. | Resolved in T-646 (`6a5b0bd`, evidence `a053606`): all four pages read Tracker `*_since_entry` / `*_today` values and display their bases/reasons; unknown aggregates remain unavailable with the Tracker reason. Four fixture suites that failed on HEAD now pass with versioned contract data and unchanged assertions; KpiStrip retains its completed-leg count and charges breakdown. Targeted Vitest: 158 original focused tests plus 35 regression tests passed. Playwright current-build execution remains unverified because Chromium is missing from the Ubuntu environment. |
| D-26 | P2 | Global critical alert banner, all Next.js routes | The visible alert message and assertive live region exposed the same words to assistive technology, causing duplicate announcements and ambiguous text matching in the alert regression. | T-649: mocked STOP_HIT fixture in `global-alert-sound.spec.ts`; existing test comment documented the duplicate accessible copy. | Resolved in T-649 (`395bdfb`): the sighted message remains visible and is `aria-hidden`; the assertive live region retains the announcement as the sole accessible message copy. The mocked Playwright assertion checks both. Focused Vitest: 21 passed; current browser run could not start because Chromium is missing from the Ubuntu Playwright environment. No visual baseline changed because rendered geometry is unchanged. |
| D-27 | P2 | /orchestrator, 1366×768 and 1673×908 | The frame page retained an inline About/action row above an iframe with a 680 px minimum height, so it consumed the bounded shell's remaining space and could scroll or clip at laptop heights. | T-650 fixture Playwright checks iframe height and the first embedded lane row relative to the shell; the old page also exposes a visible About row. | T-650 (`2e80d87`) removes the visible page header, moves the purpose and standalone link into the existing `?` help popover, and lets the iframe flex into the full content viewport. The regression spec is present. Targeted Vitest: 10 passed. The Playwright runner could not start because Chromium is absent; the connected real-browser tab showed build `ea514721`, so the edited frame and required 1366/1673 screenshots were not verified/refreshed in this pass. |
| D-28 | P2 | Athena Next.js routes and AIAD web views, 1366×768 | The chart drawer did not manage keyboard focus; Portfolio and Backtesting had low-contrast links/buttons; AIAD memory/disk progress bars were unnamed. CardGuide also mutated form labels after server render, causing a hydration warning on streamed pages. | T-648 axe-core Playwright scans on fixture data across 21 Athena routes and 10 AIAD views at 1366×768; keyboard-only Market insight flow checks tab navigation, dialog focus, Escape and focus return. | Resolved in T-648: shared ChartDrawer traps focus, moves focus to Close, handles Escape and restores focus to its launcher; Portfolio upload and ResearchWorkspace links now use accessible contrast; AIAD shared and disk meters expose meaningful progress names; CardGuide skips form labels to avoid post-render mutation/hydration warnings. All 31 route views pass axe with no serious/critical findings; keyboard browser regression passes. Targeted Athena Vitest 45 passed; AIAD typecheck passed. No visual baseline changed because geometry is unchanged. |
| D-29 | P3 | AIAD web, all tabs at 1366×768 and 1673×908 | Overview originally rendered Registry, Storage, and Admission inline with its own hardware, models, routing and trust sections, yielding 2,304 px of page content; Chat exceeded the 768 px viewport at 938 px. | T-651 mocked Playwright checks all ten AIAD tabs at both sizes; the old layout failed with Overview at 2,304 px and Chat at 938 px. Fixture screenshots cover Overview and Chat at 1366×768. | Resolved in T-651: the application shell is viewport-bound; tab content uses a contained scroll area; Overview has a balanced 2x2 grid; Registry, Storage, Admission are separate tabs; Chat fills available height with its conversation area. All 20 view/size checks and ten axe scans pass. Screenshots were added because T-651 establishes the first one-screen visual baseline for these two fixture views. |

Previously recorded and still visible live: T-529 D3 (watchlist text clipped), D6 (lane rows truncate the key facts, e.g. "NIFTY 13t…"), D7 (context chip cut at 1366) and D10 (case file cut at the bottom).

### 12 Oct visual updates for T-608 and T-610

The clean-copy visual run found expected screenshot differences after the documented layout changes. These four fixture images were refreshed on Linux Chromium and visually reviewed; the only visible changes are the documented table/toolbar changes:

- `market-insight-v2-1366x768-linux.png` — Q1's open-interest-by-strike table is now open by default; the full table is intentionally visible.
- `market-insight-v2-1673x908-linux.png` — same default-open table at the taller viewport; OI bars expand to occupy the remaining panel height.
- `live-chart-1366x768-linux.png` — trade/idea visibility moved from inline level controls into one collapsible Overlays menu.
- `live-chart-1673x908-linux.png` — same compact toolbar change at the taller viewport; the fixture now includes the two independent overlay controls.

The update is limited to those four named screenshots; chart and Insight data, trade values, and server responses remain mocked.

### 13 Oct visual update for T-738

The clean-copy client precheck found two T-607 fixture screenshots still using the earlier open-trade wording. T-738 changes
the sentence from “You bought…” to “You currently hold…” so it describes the remaining position after partial exits.
Only these two screenshots were refreshed from the stable mocked browser run; fixture values, layout geometry and other
screenshots are unchanged:

- `personal-trades-v2-1366x768-linux.png` — records the current-holding sentence at 1366×768.
- `personal-trades-v2-1673x908-linux.png` — records the same sentence at 1673×908.

## 4. What this baseline does not cover

- **No in-session run.** Polling under load and stale-state transitions need a run between 09:15 and 15:30 (read-only).
- **Default views only.** Modals, drawers and tabs other than the default view were not opened (no clicks were allowed).
  Phase 2 coverage tells where tests exist; the T-617 route sweep on mocks should open them.
- **No fixture-data screenshots.** The mission's fixture-data screenshots at 1920x1080 were not taken (the lead asked for the
  live app at 4 sizes). Visual baselines on fixtures are phase 05.
- **AIAD is measured only.** AIAD numbers are measured, but its inventory rows are left to Codex (T-617).
