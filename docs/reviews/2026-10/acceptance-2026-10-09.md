# Acceptance verify sweep, 9 Oct 2026 (IN REVIEW to DONE)

Made on 9 Oct 2026 between about 16:55 and 17:40 IST by the QA lead agent, for the user's "verify sweep + bulk accept" (decision of 9 Oct). Each IN REVIEW row was checked against its own acceptance column. The live machine was read-only: no restarts, no writes, no secrets read. docs/BOARD.md was not edited; the lead applies the user's bulk acceptance. FAIL rows go back to TODO with the reason given.

## PASS IDs (copy-ready)

```
T-228, T-416, T-417, T-418, T-425, T-427, T-428, T-430, T-431, T-432, T-433, T-434, T-435, T-436, T-437, T-438, T-439, T-440, T-443, T-444, T-445, T-446, T-448, T-450, T-451, T-453, T-454, T-455, T-456, T-457, T-458, T-460, T-461, T-462, T-463, T-464, T-465, T-466, T-467, T-468, T-469, T-470, T-471, T-472, T-473, T-476, T-477, T-478, T-480, T-481, T-482, T-483, T-484, T-512, T-513, T-515, T-519, T-522, T-524, T-525, T-527, T-531, T-534, T-535, T-536, T-537, T-538, T-539, T-540, T-541, T-542, T-543, T-544, T-545, T-546, T-550, T-555, R-072, R-073, R-092
```

## Summary

| Class | Count |
|---|---|
| PASS | 80 |
| FAIL | 9 |
| NOT-LIVE | 26 |
| DEFER-SESSION | 4 |
| USER-LOOK | 5 |
| **Total IN REVIEW rows** | **124** (120 T- tickets + 4 R- requirements) |

## Method and live baseline

- **Live SHA: `e712b87`.**
  - `git -C /opt/marketmind log -1` = e712b873ae4f, a 16:02 commit. The checkout was updated at 16:19 IST, the Next build (BUILD_ID) was written at 16:20, and every mia-* / aiad-* service restarted between 16:20:21 and 16:20:50 IST.
  - `/opt/marketmind/.deployed` does not exist, because T-581 (which writes it) is not live.
  - A commit counts as live when `git merge-base --is-ancestor <sha> e712b87` succeeds. Where a row had no SHA, it was found with `git log --all --grep <id>`.
- **Test runs** on a git archive of e712b87 in WSL (`/tmp/qa-e712b87`, same method as `scripts/release-gate.sh`; root, `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider`, venv `/opt/mia/.venv`, aiad `/var/tmp/aiad-test`):
  - Python suites:
    - orchestrator: 2698 passed, 24 skipped (every skip is in test_invalid_inputs);
    - signal_engine: 744 passed, 8 skipped (also test_invalid_inputs);
    - insight_data 114, trade_tracker 204, market_observability 10, athena 543, scripts/tests 6;
    - aiad: 1311 passed, 1 skipped;
    - tests/ops: 426 passed, 8 skipped. The 8 skips are test_root_gitignore_env, which needs a git tree; re-run in the deployed git tree: 8 passed.
  - Web: vitest 79 files / 1256 passed; `node --test mia/tests/*.js` 229/229.
  - Browser: every `tests/e2e/*-ui.cjs` passed (incl. desk-v2-ui), and the browser smoke passed.
  - Shell and PowerShell: test-session-report.sh 22/22, test-runtime-perms.sh 47/47, `scripts/tests/Test-OpsScripts.ps1` (Windows, on the archive) ALL PASSED.
  - Result: every named test that exists at e712b87 passed.
- **Live read-only checks:**
  - Playwright specs against the live :3000 build: home-hydration, news-labels, personal-trades-v2-layout. They reuse the running server, and each spec mocks its own network calls.
  - GETs on :8000, :8001 and :3000.
  - journalctl, file-mode stat and Get-ScheduledTask.
  - No POST was sent and no env or credential file was read.
- **What PASS means:** the named test (or the commit's test, when the acceptance names none) exists at e712b87 and passed, or a live read-only check met the acceptance.

## PASS

| Ticket | Short title | SHA | Evidence |
|---|---|---|---|
| T-228 | After T-215 the non-root operator (not in group mia) cannot read runti… | b1231a5 | D-11 is DECIDED on the board; scripts/test-runtime-perms.sh at e712b87: 47 pass, 0 fail. Live: utkarsh is in group mia; /etc/mia/athena.env, orchestrator.env and /etc/aiad/aiad.env are all 600 root:root (stat only, not read); /var/lib/mia/archive and insight-data are 2750 mia:mia |
| T-416 | Dashboard v2 and Market insight v2 colours on tokens v1.1. Both CSS mo… | ba1a010 | t416-tokens-v11, market-insight-v2, dashboard-v2 tests present and pass (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-417 | counting basis stated on the v1 Personal trades KPI strip (8 Oct item … | 615aaa0 | personal-analytics, personal-blotter, personal-trades tests pass (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-418 | stale repo paths in the run commands. The docs still say /mnt/d/Projec… | 615aaa0 | git grep /mnt/d/Projects/MarketMind in AGENT_GUIDE / OPERATIONS / README at e712b87 prints nothing; test_everything_is_a_script, test_lan_access, test_remote_access, test_t343_single_launcher pass (tests/ops: 426 passed) |
| T-425 | candles-integrity API says UNAVAILABLE instead of zero counts when Ath… | e0bd300 | t425-candles-integrity-unavailable.test.js passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-427 | Backtesting symbol box not prefilled with RELIANCE (dummy-data audit 8… | e0bd300 | t427-backtest-symbol-empty, research-rail-caveat, research-proxy-route pass (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-428 | document the live-price switches in docs/PERSONAL_TRADES.md (T-421 fol… | 615aaa0 | docs/PERSONAL_TRADES.md:408-410 lists all three switches with true / 0.25 / 50, matching live_ticks.py:43,48 and collector.py:31; trade_tracker test_live_ticks.py passes (trade_tracker suite: 204 passed) |
| T-430 | one-off read-only checks for T-147, T-083 and T-191, after 15:45 on 9 … | a2a3bcc | codex-live-evidence-2026-10.md at e712b87 has the dated 9 Oct T-430 block with the three checks (Kite status key names only, localStorage grep, :8004 instruments 200); no values printed |
| T-431 | Data integrity fixes from the audit (in this build): C1 cumulative-vol… | 18ba384, 9d48fd7 | commit tests test_bars_volume_glitch (signal_engine suite: 744 passed), test_history_fetch_failure and test_t369_indicators (orchestrator suite at e712b87: 2698 passed) pass |
| T-432 | Fail-closed gates from the red team (in this build): C6 Athena alert g… | 18ba384, 9d48fd7 | test_alert_gate_missing_inputs (athena suite: 543 passed) and signal-router validation tests (orchestrator suite at e712b87: 2698 passed) pass |
| T-433 | K4 part (in this build): a paper idea whose bar opens through the stop… | 9d48fd7 | orchestrator/tests/test_stop_gap_fill.py passes (orchestrator suite at e712b87: 2698 passed) |
| T-434 | Loopback guards by hostname, not text prefix (in this build): option_g… | 9d48fd7 | named orchestrator/tests/test_loopback_url.py exists and passes, plus test_loopback_guard_parsing.py (orchestrator suite at e712b87: 2698 passed) |
| T-435 | News feed in publication-time order and through the shared connect_db(… | 18ba384 | market_feed.py at e712b87 has 0 sqlite3.connect; tests/test_t402_news_order.py passes (athena suite: 543 passed) |
| T-436 | /portfolio stops returning news headlines as "positions" with a bias (… | b9acf3c | tests/test_ft49_portfolio_view.py passes (athena suite: 543 passed) |
| T-437 | link routes check the mode before the body (02 FT-52; T-269 claimed it… | 35bf60f | orchestrator/tests/test_ft52_link_mode_first.py passes (orchestrator suite at e712b87: 2698 passed) |
| T-438 | polling hygiene (03 V12). Files: mia/orchestrator/dashboard/release-ui… | 585d832 | mia/tests/test_v12_poll_visibility.js passes (node --test mia/tests/*.js at e712b87: 229/229) |
| T-439 | telemetry collector survives ClientDisconnect (03 V10) and /api/runtim… | c2df573 | test_v10_client_disconnect.py (orchestrator suite at e712b87: 2698 passed) and market_observability test_runtime_rss.py (10 passed) pass |
| T-440 | cross-page consistency check in marketmind verify (02 E-3; T-276 claim… | 397b244 | scripts/tests/test_verify_consistency.py passes (scripts/tests: 6 passed) |
| T-443 | one IST session-date helper (01 F8, D12). Files: mia/orchestrator/api.… | c2df573 | orchestrator/tests/test_no_date_today.py passes (orchestrator suite at e712b87: 2698 passed) |
| T-444 | morning go/no-go lines: clock offset (01 F8: security_guards.clock_sta… | 5f091b9 | tests/ops/test_policy_and_go_no_go.py passes (tests/ops: 426 passed) |
| T-445 | watchdog coverage (01 F18, F19, P2-7). Files: scripts/watchdog.sh + ne… | 1e11796 (+5ed6a81) | tests/ops/test_watchdog_coverage.py passes (tests/ops: 426 passed). D-status lists the F-18 omitted timers as a leftover; that is not part of this acceptance |
| T-446 | operational events: kite_state_changed {from,to,host}, snapshot_minute… | 3eae1e5 | orchestrator/tests/test_kite_transition_events.py passes (orchestrator suite at e712b87: 2698 passed) |
| T-448 | operations and process notes. docs/OPERATIONS.md: no "restart insight-… | 171b7f7 | git grep 08:30 docs/DECISIONS.md is empty; OPERATIONS.md has TARGETS_R and HTTP 401; test_everything_is_a_script passes (tests/ops: 426 passed) |
| T-450 | retention switches. Verify reports archived after 400 days (01 P3: mia… | 05c732d | tests/test_v13_news_retention.py (athena suite: 543 passed) and orchestrator test_market_events.py (orchestrator suite at e712b87: 2698 passed) pass |
| T-451 | faster /session/today (02 FT-51, 03 V14). Files: mia/athena/app/ai/src… | ba99948 | tests/test_v14_session_today_cache.py passes (athena suite: 543 passed) |
| T-453 | Telegram formatter out of the Orchestrator (01 §4.7, P2-8). Files: mia… | 655ffa9 | orchestrator/tests/test_t290_t289_hardening.py passes (orchestrator suite at e712b87: 2698 passed) |
| T-454 | restart prompt in the phone / remote scripts reads the freeze window i… | 5f091b9 | scripts/tests/Test-OpsScripts.ps1 run on a git archive of e712b87: ALL PASSED, incl. the 4 T-454 checks; Set-PhoneAccess and Set-RemoteAccess contain no 09:00/15:35 and call Get-MmFreeze |
| T-455 | trade-alarm.js without innerHTML (13c) and the early-exit label says w… | 5f091b9 | test_trade_alarm_no_innerhtml.js and test_t341_alerts_fx.js pass (node --test mia/tests/*.js at e712b87: 229/229) |
| T-456 | wording batch. Bollinger "potential long/short" becomes context wordin… | 98cf973 | git grep 'potential long' mia/config is empty; test_settings_registry, test_ideas_engine, test_t363_message_wording pass (orchestrator suite at e712b87: 2698 passed) |
| T-457 | test hygiene. signal_engine/tests/test_validation.py calls validation.… | 98cf973 | signal_engine test_validation.py (signal_engine suite: 744 passed), test_t290_t289_hardening.py and test_dte_config_consistency.py (orchestrator suite at e712b87: 2698 passed) pass |
| T-458 | picks provenance (audit P-001 leftover, T-365). Files: mia/orchestrato… | aecc4b8 | orchestrator/tests/test_picks_provenance.py passes (orchestrator suite at e712b87: 2698 passed) |
| T-460 | personal analytics by trade number of the day (1-5 / 6-15 / 16+) and a… | aecc4b8 | trade_tracker test_personal_net_and_analytics.py passes (trade_tracker suite: 204 passed) |
| T-461 | charges today in R on the Personal trades v2 day block (risk second op… | 585d832 | charges-in-r and personal-trades-v2 tests pass (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-462 | news labels (T-402 MF2, MF4, MF5): "MarketMind keyword rule, possible … | 49cf28f | t402-news-labels.test.jsx passes (vitest full suite at e712b87: 79 files / 1256 passed); tests/e2e/news-labels.spec.ts run with Playwright against the live :3000 build: passed |
| T-463 | holdings T1 and pledged quantity; missing day change is null, not 0 (T… | 6886ef1, c2df573 | tests/test_t401_holdings_t1.py and test_holdings_sync_kite_only.py pass (athena suite: 543 passed). The zerodha_service None day-change follow-up is outside this acceptance |
| T-464 | LAN refuses compute and maintenance writes on http and https: backtest… | 796fefd | tests/web-access.test.js passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-465 | /chat and AIAD links on the LAN say "AIAD runs on the desk PC only" in… | 359931c | tests/t404-aiad-lan.test.jsx passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-466 | AIAD web wording, port and streaming accessibility (T-404 MF4 + should… | 6d18836 | mia/tests/test_t404_aiad_web.js passes (node --test mia/tests/*.js at e712b87: 229/229) |
| T-467 | Development page handoff text from config (T-403 MF6): C:\DONOTDELETE\… | 86250ed | tests/t403-handoff.test.jsx passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-468 | tokens v1.1 for the remaining v2 modules and "why" button targets (T-3… | b61676b | tests/t393-tokens-v11-rest.test.js passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-469 | Orchestrator frame fallback (T-389 should-fix, desk 7 Oct #10): a fail… | 98cf973 | tests/orchestrator-frame-fallback.test.jsx passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-470 | Research lab honesty label (T-399 MF1, MF3 label part): "daily engine,… | e0bd300 | t399-engine-label and t427-backtest-symbol-empty pass (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-471 | session outcomes comparisons (04 §8): by regime, gate verdict, hour, t… | 585d832 | orchestrator/tests/test_session_outcomes_breakdowns.py passes (orchestrator suite at e712b87: 2698 passed) |
| T-472 | AIAD trade-desk evidence: CONTEXT and INFORMATIONAL in GLOSSARY, compa… | 8313fd7 | aiad tests/test_trade_desk_evidence.py passes (aiad suite: 1311 passed) |
| T-473 | AIAD intake and connector hygiene + docstrings: NOT_LIVE gains REPLAY … | 3670c93, 57d6676 | aiad test_knowledge_intake.py and test_mia_connector.py pass (aiad suite: 1311 passed) |
| T-476 | the evening study uses a fresh export (PMO L7: the 8 Oct study used a … | 1648af6 | test_study_fresh_export.py and test_everything_is_a_script.py pass (tests/ops: 426 passed) |
| T-477 | Kite broker routes default to http://127.0.0.1:8000 (user-direction re… | 796fefd | kite-routes-loopback and lan-links tests pass (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-478 | ignore .env files at any depth (UD-7a). Files: .gitignore + new tests/… | 35bf60f | git check-ignore: deploy/.env is ignored and deploy/x.env.example is not (.gitignore is identical at e712b87); tests/ops/test_root_gitignore_env.py: 8 passed in the deployed git tree /opt/marketmind (it skips inside a git archive) |
| T-480 | home-screen web app manifest, no service worker (UD-6). Files: new mia… | 615aaa0 | tests/manifest.test.js passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-481 | WIP warning in the board summary (UD-8, PMO 3.3): --check prints WARN … | aecc4b8 | tests/ops/test_board_summary_wip.py passes (tests/ops: 426 passed) |
| T-482 | docs/RUN-AND-DEBUG.md (under 200 lines) with a test that every systemd… | 1a77dd8 | the commit's test tests/ops/test_run_and_debug_doc.py passes (tests/ops: 426 passed). Row typo: the acceptance names tests/ops/test_run_doc.py, which does not exist; the lead should correct the row |
| T-483 | fill mia/config/event_calendar.yaml (ships events: [], so the R-100 ev… | b161569 | event_calendar.yaml at e712b87: both entries (2026-12-04, 2027-02-05) have https RBI sources; test_option_guide.py and test_event_calendar_sources.py pass (orchestrator suite at e712b87: 2698 passed) |
| T-484 | leading metrics in the evening report (PMO L1-L12): L2 deploys during … | f000183 | scripts/test-session-report.sh at e712b87: 22 passed, 0 failed |
| T-512 | Trade R from the AVERAGE entry when lots are added (re-review D-01): t… | e9a0ee8 | trade_tracker test_t512_trade_r_average_entry.py passes (trade_tracker suite: 204 passed) |
| T-513 | One risk-at-stop and a working daily-budget meter (re-review D-02, D-0… | 26eb358 | t513-one-risk-at-stop.test.jsx and dashboard-v2.test.jsx (vitest full suite at e712b87: 79 files / 1256 passed), plus mia/tests/test_t513_one_risk_at_stop.js (node --test mia/tests/*.js at e712b87: 229/229), pass |
| T-515 | Desk AI: one validation failure is not 'AIAD down' (re-review E-01): d… | 8b5dec0 | mia/tests/test_desk_ai.js passes (node --test mia/tests/*.js at e712b87: 229/229) |
| T-519 | demo-check false FAILs in session (9 Oct 09:25): it read collector.wat… | ff82897 | tests/ops/test_demo_readiness.py passes (tests/ops: 426 passed) |
| T-522 | Home page hydration warning (live check 9 Oct 09:40): React errors #41… | d2661c0 | tests/e2e/home-hydration.spec.ts run with Playwright against the live :3000 production build: passed (no #418/#425) |
| T-524 | Desk v2 3-column layout edge case (T-520 review): on a short screen wi… | a7ea804 (fix 195fe4f) | desk-v2-ui e2e at e712b87: all assertions passed; the T-546 block injects three URGENT/CRITICAL banners with the watchlist open at 1366x768 and asserts Approve stays visible and the page does not grow |
| T-525 | Desk watchlist cards are dead ends (user 9 Oct 10:30): clicking a card… | 5590e58 | desk-v2-ui e2e at e712b87: all assertions passed ('[ok] T-525 watchlist cards': every card kind opens its case file, stable order, current/SL/T1 shown) |
| T-527 | Case file scroll jumps back to the top on every poll (user 9 Oct 11:25… | de7dd8f | desk-v2-ui e2e at e712b87: all assertions passed ('[ok] T-527 case file scroll kept') |
| T-531 | Desk v2 cards + layout from the T-529 audit (docs/reviews/2026-10/t529… | 88d1027 | desk-v2-ui e2e at e712b87: all assertions passed ('[ok] T-531 two-column watch cards' at 1366x768 and 1920x1080, incl. ellipsis/clip and CLS checks) |
| T-534 | Market insight v2 from the T-529 audit: M1 one header row at 1366 (old… | d3f4391 | tests/market-insight-v2.test.jsx passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-535 | Personal trades v1 + routes from the T-529 audit: P1 KPI tiles equal h… | d59c524 | live GET http://127.0.0.1:3000/fno/analytics returns 307 to /dashboard; t535-personal-ui and removed-routes tests pass (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-536 | Open P&L disagrees on one screen (T-529 V4): Personal trades v2 header… | 8c4e404 | tests/personal-trades-v2.test.jsx (header open P&L == sum of trade files) passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-537 | Portfolio header contradicts every other page (T-529 F1/F2): 'UNVERIFI… | f9a6f75 | tests/d31-portfolio-lan.test.jsx passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-538 | No index F&O recommendations today + NIFTY 'OI-change premium flow' IN… | e61dad5, 94354a6 | docs/reviews/2026-10/t538-fno-diagnosis.md is present at e712b87; insight_data test_t372_definitions.py passes (insight_data: 114 passed) |
| T-539 | Closed trade values do not match (user 9 Oct ~12:30). Evidence: NIFTY2… | 24efbf7, 9529c40 | trade_tracker test_t539_day_pnl_basis.py passes (trade_tracker suite: 204 passed) |
| T-540 | F&O view says why there is no index idea (T-538 decision D-A, user 9 O… | fd743fa | orchestrator test_desk_watch.py (orchestrator suite at e712b87: 2698 passed) and mia/tests/test_desk_watch.js pass |
| T-541 | Closed trades collapsible (user 9 Oct ~12:50): closed trades fold into… | 5e5e735, 88d1027, d59c524, 037cecf | v2: personal-trades-v2-layout.spec.ts 'closed group toggles and remembers its state' passed against live :3000; desk: desk-v2-ui e2e at e712b87: all assertions passed (T-541 fold block at 1366) |
| T-542 | Chart unavailable for a listed stock (user 9 Oct ~12:55: "No Kite inst… | 72730dd | live GET :8000/zerodha/candles/history?symbol=ANANDRATHI&interval=5minute&range=1D returns 200 with 9 Oct candles; test_chart_history_service.py passes |
| T-543 | Possible levels bug (user trade review 9 Oct): CLOSED idea ANANDRATHI2… | b5281f0 | docs/reviews/2026-10/t543-wrong-side-stops.md is present at e712b87: trailed vs unpriced rows, and a builder trace showing stop < entry < T1 < T2 < T3 |
| T-544 | Small fixes from T-532: CopyKiteSymbol text 11 px -> 13 px (T-509 floo… | cdad21c | kite-copy.test.js (vitest full suite at e712b87: 79 files / 1256 passed) and trade_tracker test_personal_trades.py (trade_tracker suite: 204 passed) pass |
| T-545 | Underlying chart 500 in the desk card modal (user 9 Oct ~13:05: 'Under… | e7bc409 | live GET :8001/api/orchestrator/ideas/<id>/chart?instrument=underlying returns 200 with 336 candles for 2 option ideas with targets (HDFCLIFE, RADICO) and 2 without (ICICIBANK, NHPC); test_t545_idea_chart_levels.py passes |
| T-546 | BLOCKER desk layout (user 9 Oct ~13:10): 'the entire section of idea d… | 195fe4f | desk-v2-ui e2e at e712b87: all assertions passed ('[ok] T-546 three-column layout' at 1366/1673/1920) |
| T-550 | Quiet contracts look broken (T-548): next to a position's price show '… | ec42eee | tests/personal-trades-v2.test.jsx passes (vitest full suite at e712b87: 79 files / 1256 passed) |
| T-555 | F-06 (re-review 9 Oct, never ticketed until the T-551 D audit): Update… | 0396472 | tests/ops/test_f06_update_refuses_dirty_checkout.py passes (tests/ops: 426 passed) |
| R-072 | Personal trades (user, 5 Oct): show stop-loss and targets, or say dire… | - | its task T-226 is SUPERSEDED by T-271, which is DONE (user bulk acceptance 9 Oct) |
| R-073 | Markets tab (user, 5 Oct): default charts 1m/5m/15m/1h (1D selectable)… | - | its task T-227 is SUPERSEDED by T-398 Live chart v2, which is DONE (user acceptance 8 Oct) |
| R-092 | (user, 5 Oct night) Research which CE/PE to buy for maximum gain when … | - | docs/reviews/2026-10/12-option-selection-research.md is present at e712b87. T-316, T-319 and T-320 are DONE (user, 9 Oct); T-317 is superseded by T-323 (user-accepted) and T-318 by T-278 (DONE) |

## FAIL (back to TODO with the reason)

| Ticket | Short title | SHA | Reason |
|---|---|---|---|
| T-441 | batch state hardening (01 F11, P1-9 rest) and schedule signal_engine.o… | 86250ed, 98cf973, fb15cf7 | The tests pass, but the acceptance asks for a per-job log per session and `recovery_sessions: 20`. The row says both were left out on purpose (recovery stays 5, no per-job log file). The user or lead must change the acceptance, or the work must be built. |
| T-449 | audit and design docs sync. docs/audit/2026-10/RULES-VERIFICATION.md s… | 615aaa0 | (1) RULES-VERIFICATION.md at e712b87 still marks R-14 'OUTDATED (since 3 Aug 2026)', but the acceptance allows only R-73, R-21..R-23 and partial R-39. (2) `git grep -n "source R-8" -- docs/designs/` prints docs/designs/T-400-risk-and-sizing-tickets.md:206, but it must print nothing. |
| T-459 | desk v2 honesty: "+N in Stocks / F&O" when the segment chip hides rows… | 956b64c (+2d1113d) | The named test mia/tests/test_t426_no_dead_demo.js does not exist at e712b87 or anywhere in git history (it belongs to T-426, which waits for T-370). test_hidden_counts.js and test_alert_flow_audit.js pass. |
| T-509 | UI text too small on every page (user 9 Oct: "screen has ample space b… | e73a1da | The row's own re-measure (T-583, a5afd61) shows the 12 px floor is not met: /portfolio has a minimum of 11 px, and /development has 11.67 px with 183 text leaves under 12 px. The acceptance is recorded as still open. |
| T-510 | Personal trades v2 trade file uses the screen (user 9 Oct 07:45 screen… | e73a1da | The acceptance needs the personal-trades-v2 e2e to pass. tests/e2e/personal-trades-v2-layout.spec.ts against the live :3000 build fails at 1366x768 in 2 of 2 runs: 'Key figures' is only 94.4% in the viewport (spec line 79 needs 100%). So the key cards are not fully on the first screen. |
| T-529 | Live-data UI audit + card layout (user 9 Oct 12:00): every page showin… | 51c4af0 (audit) | The acceptance needs no clipped text at 1366x768 on every live page. The live personal-trades v2 e2e at 1366x768 fails (Key figures clipped, 94.4% visible), and the T-583 font floor is still open. The audit doc exists, but the outcome the acceptance asks for is not met. |
| T-530 | Orchestrator stalled in market hours (user 9 Oct ~11:55 'WSL services … | c954008 | The acceptance needs no 'database is locked' in a full session. After c954008 went live (13:45 IST), the mia-orchestrator journal holds 267 'database is locked' lines and 178 event_loop_blocked / event_loop_lag lines between 13:45 and 15:31 IST. The first is at 15:00 IST (t365_config_registry_failed, picks_evaluate_failed, decision_cycle_failed). Follow-ups: T-563, T-564, T-565. |
| T-532 | Personal trades v2 + trade file from the T-529 audit: V1 first screen … | 5e5e735 | The acceptance needs the list, key cards and ladder visible at 1366 without scrolling, and the e2e passing. tests/e2e/personal-trades-v2-layout.spec.ts '1366x768: list, key cards and ladder above the fold' fails against the live :3000 build in 2 of 2 runs: Key figures is 94.4% in the viewport. The 1920 test and the closed-group test pass. |
| R-103 | (user, 6 Oct) Multi-agent forensic audit and production-readiness prog… | - | The acceptance is FINAL-VERDICT.md plus T-360..T-377. T-366, T-367, T-368, T-370, T-371, T-373 and T-376 are still TODO. |

## NOT-LIVE (built, but not in e712b87)

Every SHA below fails `git merge-base --is-ancestor <sha> e712b87`. Re-check these after the next promotion.

**Note for the lead: Codex's "pytest unavailable" claim is wrong.**
- The Codex rows T-556, T-559, T-569, T-572..T-575, T-578 and T-580 say the WSL pytest runner is unavailable because `/opt/marketmind/mia/.venv` is missing.
- On this machine, `/opt/marketmind/mia/.venv/bin/python` and `/opt/mia/.venv/bin/python` both exist (python3.10 with pytest); this sweep used them.
- Nobody has run the regressions for those rows yet. Run them before the promotion.

| Ticket | Short title | SHA | Note |
|---|---|---|---|
| T-547 | Dashboard v2 'Your day' and 'Needs you' show 'UNAVAILABLE · timed out'… | 76b92ef | Built on develop; not deployed |
| T-551 | Post-session review 9 Oct (user, client feedback: 'none of the targets… | 9f29da0 (docs) | Review docs only; they reach the live checkout with the next promotion |
| T-552 | Single-page, no wasted space, visual not text (user/client 9 Oct 15:45… | 76b92ef | Built on develop; not deployed |
| T-556 | P0 signal engine stale previous close (T-551 A, 9 Oct): signal_engine/… | 3f6f8ba | Built on develop; not deployed |
| T-558 | Outcome accounting: 'T1 hit' then closes at 0.0% (nothing booked at T1… | a573b23 | Built on develop; not deployed |
| T-559 | Approaching alert never fires for indices (T-551 A): the approaching c… | bdf7c54 | Built on develop; not deployed |
| T-560 | Observe-mode signals record outcomes (T-551 A): all 20 observed signal… | ce9664a | Built on develop; not deployed |
| T-562 | Correct docs/reviews/2026-10/t538-fno-diagnosis.md figures per docs/re… | f29b37c (docs) | Doc correction only |
| T-565 | One long-lived SQLite connection per database so the WAL survives betw… | b96a2cf | Row says 'not deployed'; the T-564 sqlite_pool.close_all() note applies |
| T-569 | Context cards wait 3 s and show 'unavailable' (market-context, nifty-c… | 15f5a1b | Built on develop; not deployed |
| T-571 | Windows WSL watchdog task stops on battery (platform F-02, HIGH): add … | 2261969 | Built on develop; not deployed |
| T-572 | Pre-market plan India VIX always null (data D-04): vix_block must read… | 85771a6 | Built on develop; not deployed |
| T-573 | Epoch-0 Kite F&O timestamps before the open give as_of 1970 and IV fro… | c9c3a98 | Built on develop; not deployed |
| T-574 | WATCHLIST event sends price 0.0 for an unknown price (AI E-09): send n… | 3db5095 | Built on develop; not deployed |
| T-575 | nice_premium rounds the stop toward entry and breaks the 12% min_risk … | dd8e230 | Built on develop; not deployed |
| T-576 | ideas.yaml:47 comment says option cards are intraday, contradicting D-… | d4c272e | Built on develop; not deployed |
| T-577 | Desk AI timeouts mismatch (AI E-14): browser aborts at 140 s, server w… | 9dc6161 | Built on develop; not deployed |
| T-578 | Past-date debrief mixes in today's Tracker summary (AI E-15): the debr… | f5e180f | Built on develop; not deployed |
| T-579 | Watchdog passes the AIAD token as a curl argument, visible in /proc cm… | c32bff9 | Built on develop; not deployed |
| T-580 | Conflicting journald drop-ins (500M/30d vs 20G/120d) (platform F-14): … | df9e9df | Built on develop; not deployed |
| T-581 | Promote writes /opt/marketmind/.deployed (SHA, time, gate result) (sta… | 231a9be, 2d5a1b9 | Built on develop; not deployed |
| T-582 | CLAUDE.md says develop runs only syntax checks but dev-gate.sh runs ch… | c6acdcc | Built on develop; not deployed |
| T-583 | Re-measure the 12 px font floor on the live build with the T-511 harne… | a5afd61 (docs) | Evidence doc only; its result counts against T-509 (FAIL) |
| T-584 | Live feel release 1 on the Next.js pages (T-551 C items A-C): tick fla… | de17a12, 1d94ba3 | Built on develop; not deployed |
| T-591 | BANKNIFTY back in the idea engine (user decided 9 Oct ~16:40; T-551 A:… | 2cdcd3b | Built on develop; not deployed |
| T-600 | Development board cut at the bottom with a shared scroll bar (user 9 O… | ebe6974 | The row says it was previewed on the live page, but ebe6974 is not in e712b87 |

## DEFER-SESSION (needs market hours; the check to run on Monday 12 Oct)

| Ticket | Short title | SHA | Check to run |
|---|---|---|---|
| T-429 | daily live evidence 9-14 Oct, read-only, after 15:45 only (for T-164, … | a2a3bcc | Only the 9 Oct block can exist yet. On 12, 13 and 14 Oct after 15:45, check that codex-live-evidence-2026-10.md has a dated block for each day with the four readings, and that anything not PASS is written as a FAIL line. The 9 Oct block is present and records the go-no-go 'NO-GO because: Deployed commit' as a FAIL line. |
| T-485 | read-only evidence after 15:45, appended to docs/reviews/2026-10/codex… | a2a3bcc | The ticket is daily. After 15:45 on each trading day, check for one dated block (alert timeliness p50/p90 per kind, npm audit, pip-audit) with no secret in it. The 9 Oct block is present, but p50/p90 and pip-audit are 'unavailable'. |
| T-526 | Every option idea blocked LIQUIDITY_NO_QUOTE (live 9 Oct 10:30): bid_a… | ba1a010 (re-land; history 27fdb16, 037fba2, 5740fbb) | Monday 12 Oct, 09:30-15:00. In the desk inbox (GET /api/orchestrator/inbox or the desk), stock option ideas must show bid_ask_spread / option_volume / option_oi / quote_vs_levels as PASS/FAIL on real numbers with a quote age. There must be no blanket LIQUIDITY_NO_QUOTE for liquid contracts, and no quote timeouts in the insight_data journal. |
| T-548 | Open stock-option positions priced 16-20 s old (demo check 13:45: AURO… | (no code) | Monday, in session, with an open stock-option position. GET the Tracker personal positions: every open leg must have price_source=KITE_WS_TICK and an age taken from the exchange time. A quiet contract must show 'delayed' only after 30 s with no packet. |

## USER-LOOK (needs the user's eyes)

| Ticket | Short title | SHA | Evidence so far | What to look at |
|---|---|---|---|---|
| T-507 | Live laptop outage 9 Oct 04:05-05:11: WSL powered off 41 s after Repai… | 5d3d141 | Task 'MarketMind-WSL-KeepAlive' (Utkarsh Mishra) is registered and Running now. The acceptance names 'MarketInteliAssist-WSL', which is still missing (renamed with the user's approval). | After the next logon or reboot: close every window, wait 5 minutes, run `wsl --list --running`. Ubuntu-22.04 must still be listed. Also accept the renamed task in place of the name in the acceptance. |
| T-508 | AIAD answers fail "validation failure" (user 9 Oct 07:26: market/answe… | 5a29d88 | aiad tests, incl. test_t508_word_dates.py, pass (aiad suite: 1311 passed). A live answer needs an LLM call, so this read-only sweep did not make one. | On the desk, click Ask or Explain on an idea. An answer must appear, not 'validation failure' or 'unavailable'. |
| T-520 | Desk v2 layout (user 9 Oct 09:40, live screenshot 1673x908): the Morni… | 8af273a, 8fc8803 | desk-v2-ui e2e at e712b87: all assertions passed, but its T-520 region assertions were replaced by T-546's three-column layout ('supersedes T-520 regions'). 'All 7 watchlist rows visible at 1673x908' no longer holds by design (T-531: 2 of 4 card rows, the rest scroll inside). | Decide whether T-520 is closed by T-546's layout. If yes, look at the desk at 1673x908 and confirm that the ideas column starts right under the strip. |
| T-521 | Live chart readability (user 9 Oct 09:50): charts too crowded with eve… | 71c4b47 | chart-v2 and chart-v2-display tests pass (vitest full suite at e712b87: 79 files / 1256 passed). The row itself asks for a live look at 1673 px. | Open a live chart with your own trades at 1673 px wide. The Show toggles (Levels / My trades / Indicators / Labels) must work and stay set after a reload. No label may be drawn twice on one candle. |
| T-533 | Dashboard v2 CSS from the T-529 audit: B1 Indices table not clipped at… | 1a29236 | t533-dashboard-readability.test.js passes (vitest full suite at e712b87: 79 files / 1256 passed). The acceptance asks for 1366 and 1920 screenshots, which no test covers. T-552 (not live yet) will change Dashboard v2 again. | Dashboard v2 at 1366 wide: the Indices table shows Day range with names on one line, the heatmap is as tall as the Indices card, and words are not in bold mono. |
