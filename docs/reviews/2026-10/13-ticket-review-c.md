# Independent ticket review -- 13-C (2026-10-06)

Reviewer: Claude review agent (independent -- did not build these tickets).
Commit reviewed: 3725a2f (HEAD on product-review-2026-10).
Scope: T-321, T-322, T-324, T-325, T-326, T-327, T-328, T-229 UI, T-225 UI parts, WS-D/E/F
(T-266..T-273 where UI), T-230, T-231, and every other IN REVIEW/IN PROGRESS UI/alert/settings ticket.

Safety result: PASS -- no place_order/modify_order/cancel_order in changed files; no hardcoded
credentials; no live data in demo/replay; Orchestrator does not import Athena packages; Dashboard
JS uses same-origin /api/orchestrator only; R-083 verified (TIGHTEN removed, positionAdvice deleted,
risk.yaml ceilings 2500/1500 Rs unchanged; max_trades_per_day raised 2->5 per user decision).

## Verdict table

| Ticket | Verdict | Evidence | Notes |
|---|---|---|---|
| T-321 | BLOCKED | test_every_setting_is_registered_or_ignored_with_a_reason FAILS: 5 keys in validation.yaml reporting.* unregistered | Add registry entries or ignored rule with reason for each key |
| T-322 | APPROVED WITH NOTES | 128/128 alert_budget tests pass; tier, flood, quiet-window, sound-gap, queue-cap all tested | D-24 pending user confirmation of uncalibrated values |
| T-324 | APPROVED WITH NOTES | test_picks.py 128/128; picks-ui.cjs e2e PASS; engine UNREACHABLE fallback tested | Weights UNCALIBRATED; D-05 pending |
| T-325 | APPROVED WITH NOTES | Stability and hysteresis tested; cap 5 verified; R-083 ceilings unchanged | enforce_min_rr: false (annotate-only, documented as current intent) |
| T-326 | APPROVED | All lifecycle transitions covered; restart persistence tested | -- |
| T-327 | APPROVED | picks-ui.cjs e2e PASS at 1366x768 and 390x844; hover-freeze and pill verified | -- |
| T-328 | APPROVED WITH NOTES | Backtest/ack fields on every pick; NO_BACKTEST_EVIDENCE flag informational only | Missing evidence shown, never faked |
| T-229 (UI) | APPROVED WITH NOTES | test_t229_dashboard.py + test_t254_desk.py 52/52 pass; queue = entry ideas only; watch card no Approve/Reject | Waiting for user live-session check; D-05 pending |
| T-225 (UI) | APPROVED WITH NOTES | test_backtest_gate_enforce.py passes; gate stays shadow; UNPROVEN ideas separated | Gate enforce stays OFF pending D-03/D-04/D-16 |
| T-266 (WS-C) | APPROVED | 61/61 WS-C tests pass; 0 voided expiries; idea rows not rewritten | Waiting for live acceptance |
| T-267 (WS-C) | APPROVED WITH NOTES | Timeliness tests pass; recorded_at and outcome fields present | WAITING LIVE: p50 under 90 s needs real session |
| T-268 (WS-C) | APPROVED | Batch tests pass; replay_universe 0 files is FAILED with incident | -- |
| T-269 (WS-C) | APPROVED | Watch card no Approve/Reject; TEST rows blocked | -- |
| T-270 (WS-D) | APPROVED | 42/42 pass; fills-based P&L; stops never move away | WAITING LIVE: fills vs fills P&L match needs real session |
| T-271 (WS-D) | APPROVED | TIGHTEN removed; positionAdvice deleted; one server verdict tested | -- |
| T-272 (WS-E) | APPROVED WITH NOTES | 52/52 pass; wheel locked to Ctrl/Meta; Live default tested | WAITING LIVE: measured dock size needs real browser |
| T-273 (WS-E) | APPROVED WITH NOTES | test_orchestrator_chart_ui.js 7/7 pass; R-090 load control tested | WAITING LIVE: 12 interrupts/hr claim needs live session; D-24 pending |
| T-277 (WS-F) | APPROVED WITH NOTES | Athena client vitest 244/244 pass; portfolio-broker, personal-blotter tests pass | WAITING LIVE: same figure on every page needs user acceptance |
| T-230 | DONE | Session study at evidence/sessions/2026-10-05-laptop-33v4igm1/REPORT.md; no account data | Already closed on board |
| T-231 | APPROVED WITH NOTES | test_committee_security.py 9/9 pass; phone-readonly.test.js pass; cross-site guard tested | D-27 pending (user enabling). HTTPS not enforced until user action |
| T-310 / T-311 | BLOCKED | tests/e2e/scanner-ui.cjs FAILS: "order frozen while hovering" assertion fails -- rows re-order during pointer-over polls | root.matches(':hover') unreliable in page.evaluate() context; must fix and re-run before release gate |

## Findings

[BLOCKER] mia/orchestrator/tests/test_settings_registry.py:24 -- T-321: 5 keys in mia/config/validation.yaml unregistered: reporting.min_n, reporting.ci_level, reporting.bootstrap_samples, reporting.bootstrap_seed, reporting.shuffle_max_starts. Fix: add registry entries or ignored rule with reason.

[BLOCKER] tests/e2e/scanner-ui.cjs:94 -- T-310: "order frozen while hovering" fails in headless Chromium. Actual: 'ABC,GHI,JKL,PQR,STU,YZA,BCD,DEF,HIJ,MNO,KLM,QRS,VWX,EFG,NOP'; Expected (before): 'GHI,PQR,YZA,DEF,ABC,HIJ,MNO,JKL,QRS,VWX,STU,EFG,BCD,NOP,KLM'. root.matches(':hover') may not reflect hover state during page.evaluate() polls. This e2e test is part of the release gate.

[MINOR] mia/orchestrator/dashboard/trade-alarm.js:8,36 -- innerHTML used for static SVG speaker icon. Not user-controlled data (no XSS path), but inconsistent with the project textContent-only rule enforced on scanner-panel.js and picks-panel.js. No test currently bans innerHTML in trade-alarm.js.

[NOTE] alerts.yaml flood_threshold == amber_max == 10: first alert above amber immediately triggers flood mode with no amber step. Documented as intentional (ISA-18.2 burst model); session report should verify this is not too aggressive.

[NOTE] T-263 (ADR-9 atomic approval) and WS-B (T-264, T-265) are IN PROGRESS -- not in scope; no verdict issued.

## Safety checklist

| Check | Result |
|---|---|
| No order execution calls | PASS |
| No hardcoded credentials | PASS |
| Live data not in demo/replay | PASS |
| Orchestrator does not call Athena DB directly | PASS |
| Dashboard JS does not call broker APIs | PASS |
| No auto-approval from demo/replay/manual charts | PASS |
| R-083 no stop tightening | PASS |

Review by Claude (independent). Commit 3725a2f. Tests run in WSL Ubuntu-22.04.
