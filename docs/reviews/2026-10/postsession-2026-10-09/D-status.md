# D. Release / QA status after the 9 Oct 2026 session (T-551, agent D)

Read-only audit made 9 Oct 2026 15:30-15:50 IST by the release/QA lead agent. No code, board or config was changed and nothing was committed. Sources: `docs/BOARD.md` (status block generated 15:41 after `8f26f18`), `docs/CODEX-QUEUE.md`, `docs/CURRENT_STATE.md`, `git log` and `git merge-base --is-ancestor` against the live SHA, the re-review folder `docs/reviews/2026-10/rereview-2026-10-09/`, and read-only checks on the live machine.

## 1. What is live

| Item | Value | Evidence |
|---|---|---|
| Live SHA | **9d448d9** "T-546 record review status (195fe4f)" | `git -C /opt/marketmind log -1` = 9d448d94df28; `/opt/marketmind/.deployed` does not exist (the deploy writes no marker file) |
| origin/main | 9d448d9 (same) | `git rev-parse origin/main` |
| Deployed | 13:45 IST via the hotfix lane, guard OK, 0 loop stalls | Codex queue RELEASE DONE |
| Deploys today | 12348f9 09:08, a68a0bb 09:52, ed45617 11:31 (rolled back 11:40, 5740fbb), 41af2e2 12:40, b3771f2 13:21 (auto-rolled back by the guard), 9d448d9 13:45 | Codex queue, T-526 row |
| origin/develop | e127f75 (15:41) = local HEAD; 11 commits ahead of live | `git log 9d448d9..origin/develop` |
| Health at 15:43 | :8000 200, :8001 200 (/health/ready 200), :8004 200, :8005 200; no failed systemd units | curl inside WSL |
| Ollama at 15:43 | WSL `ollama.service` active and bound to 127.0.0.1:11434 (pid 37286); no Windows `ollama.exe` running; NRestarts counter 1125 (from the crash loop) | systemctl, ss, tasklist |
| Owner keep-alive task | `MarketInteliAssist-WSL` **not registered** (only "MarketMind Evening Study" and "MarketMind WSL Watchdog" exist for Utkarsh Mishra) | Get-ScheduledTask |

**On develop but not live (built-not-deployed code):** `24efbf7` T-539, `fd743fa` T-540, `037cecf` T-541 desk label, `a7ea804` T-524 (e2e only). The other 7 commits are board or queue records only (bfbbe08, 178243b, 6209f8a, c486c3a, 1cb7f5b, 8f26f18, e127f75).

**Uncommitted in the shared checkout (not on develop, not live):** the T-370 dead-code move: `archive/` (untracked), about 60 `D` rows under `mia/athena/app/ai/` and `mia/athena/app/client/components/`, and edits to `mia/orchestrator/config.py`, `engine.py`, `dashboard/dashboard.js` and 4 Athena services (`live_prices_service.py`, `recommendation_service.py`, `ticker_intelligence_service.py`, `zerodha_service.py`). These files are held by the Codex queue. Re-review F-06 says `Update-MarketMind.ps1` can stash and hard-reset this checkout, so this work is at risk until it is committed (T-426 and the T-463 follow-up wait for it).

**Counts by class (every row created or changed on 9 Oct, plus the user rows):**

| Class | Rows |
|---|---|
| FIXED-LIVE (built, deployed in 9d448d9, agent-verified; none is user-accepted, so none is DONE) | 82 |
| BUILT-NOT-DEPLOYED (fully or partly) | 4 (T-539, T-540, T-541 desk part, T-524 e2e) |
| IN PROGRESS | 3 real (T-511, T-551, T-552); T-509 is listed as IN PROGRESS but is built and live |
| TODO, touched today | 32 (20 new or active today + 12 Codex rows reassigned today) |
| NEEDS-USER | 6 actions + 12 pending decisions + live acceptance for the 82 FIXED-LIVE rows |

"Verified" below means agent tests and specialist review recorded in the row; the user's acceptance on the live machine (R-086) is still needed for every row.

## 2. FIXED-LIVE

`*` = the row says "this commit" with no SHA; the SHA was found in `git log` by the ticket id.

| Ticket | Title (short) | Owner | SHA | Live? | What is left |
|---|---|---|---|---|---|
| T-228 | After T-215 the non-root operator (not in group mia) cannot read runti… | Claude | b1231a5 | yes | Takes effect after an update + new WSL login: user checks operator access |
| T-416 | Dashboard v2 and Market insight v2 colours on tokens v1.1. Both CSS mo… | Codex | ba1a010 | yes | User acceptance on the live machine |
| T-417 | counting basis stated on the v1 Personal trades KPI strip (8 Oct item … | Claude | 615aaa0 * | yes | User acceptance on the live machine |
| T-418 | stale repo paths in the run commands. The docs still say /mnt/d/Projec… | Claude | 615aaa0 * | yes | User acceptance on the live machine |
| T-425 | candles-integrity API says UNAVAILABLE instead of zero counts when Ath… | Claude | e0bd300 * | yes | User acceptance on the live machine |
| T-427 | Backtesting symbol box not prefilled with RELIANCE (dummy-data audit 8… | Claude | e0bd300 * | yes | User acceptance on the live machine |
| T-428 | document the live-price switches in docs/PERSONAL_TRADES.md (T-421 fol… | Claude | 615aaa0 * | yes | User acceptance on the live machine |
| T-431 | Data integrity fixes from the audit (in this build): C1 cumulative-vol… | Claude | 18ba384 9d48fd7 | yes | User acceptance on the live machine |
| T-432 | Fail-closed gates from the red team (in this build): C6 Athena alert g… | Claude | 18ba384 9d48fd7 | yes | User acceptance on the live machine |
| T-433 | K4 part (in this build): a paper idea whose bar opens through the stop… | Claude | 9d48fd7 | yes | User acceptance on the live machine |
| T-434 | Loopback guards by hostname, not text prefix (in this build): option_g… | Claude | 9d48fd7 | yes | User acceptance on the live machine |
| T-435 | News feed in publication-time order and through the shared connect_db(… | Claude | 18ba384 | yes | User acceptance on the live machine |
| T-436 | /portfolio stops returning news headlines as "positions" with a bias (… | Claude | b9acf3c * | yes | User acceptance on the live machine |
| T-437 | link routes check the mode before the body (02 FT-52; T-269 claimed it… | Claude | 35bf60f * | yes | User acceptance on the live machine |
| T-438 | polling hygiene (03 V12). Files: mia/orchestrator/dashboard/release-ui… | Claude | 585d832 * | yes | User acceptance on the live machine |
| T-439 | telemetry collector survives ClientDisconnect (03 V10) and /api/runtim… | Claude | c2df573 * | yes | User acceptance on the live machine |
| T-440 | cross-page consistency check in marketmind verify (02 E-3; T-276 claim… | Claude | 397b244 | yes | User acceptance on the live machine |
| T-441 | batch state hardening (01 F11, P1-9 rest) and schedule signal_engine.o… | Claude | 86250ed, 98cf973, fb15cf7 * | yes | User acceptance on the live machine |
| T-443 | one IST session-date helper (01 F8, D12). Files: mia/orchestrator/api.… | Claude | c2df573 * | yes | User acceptance on the live machine |
| T-444 | morning go/no-go lines: clock offset (01 F8: security_guards.clock_sta… | Claude | 5f091b9 * | yes | User acceptance on the live machine |
| T-445 | watchdog coverage (01 F18, F19, P2-7). Files: scripts/watchdog.sh + ne… | Claude | 1e11796 | yes | Add the F-18 omitted timers (aiad-warm/cool, insight archive/compare) |
| T-446 | operational events: kite_state_changed {from,to,host}, snapshot_minute… | Claude | 3eae1e5 | yes | User acceptance on the live machine |
| T-448 | operations and process notes. docs/OPERATIONS.md: no "restart insight-… | Claude | 171b7f7 * | yes | User acceptance on the live machine |
| T-449 | audit and design docs sync. docs/audit/2026-10/RULES-VERIFICATION.md s… | Claude | 615aaa0 * | yes | User acceptance on the live machine |
| T-450 | retention switches. Verify reports archived after 400 days (01 P3: mia… | Codex | 05c732d | yes | Leftover in Codex queue Next #3 |
| T-451 | faster /session/today (02 FT-51, 03 V14). Files: mia/athena/app/ai/src… | Claude | ba99948 | yes | User acceptance on the live machine |
| T-453 | Telegram formatter out of the Orchestrator (01 §4.7, P2-8). Files: mia… | Claude | 655ffa9 | yes | User acceptance on the live machine |
| T-454 | restart prompt in the phone / remote scripts reads the freeze window i… | Claude | 5f091b9 * | yes | User acceptance on the live machine |
| T-455 | trade-alarm.js without innerHTML (13c) and the early-exit label says w… | Claude | 5f091b9 * | yes | User acceptance on the live machine |
| T-456 | wording batch. Bollinger "potential long/short" becomes context wordin… | Claude | 98cf973 * | yes | User acceptance on the live machine |
| T-457 | test hygiene. signal_engine/tests/test_validation.py calls validation.… | Claude | 98cf973 * | yes | User acceptance on the live machine |
| T-458 | picks provenance (audit P-001 leftover, T-365). Files: mia/orchestrato… | Claude | aecc4b8 * | yes | User acceptance on the live machine |
| T-459 | desk v2 honesty: "+N in Stocks / F&O" when the segment chip hides rows… | Claude | 956b64c | yes | Leftover (desk sound note) in Codex queue Next #2 |
| T-460 | personal analytics by trade number of the day (1-5 / 6-15 / 16+) and a… | Claude | aecc4b8 * | yes | User acceptance on the live machine |
| T-461 | charges today in R on the Personal trades v2 day block (risk second op… | Claude | 585d832 * | yes | User acceptance on the live machine |
| T-462 | news labels (T-402 MF2, MF4, MF5): "MarketMind keyword rule, possible … | Codex | 49cf28f | yes | User acceptance on the live machine |
| T-463 | holdings T1 and pledged quantity; missing day change is null, not 0 (T… | Claude | 6886ef1, c2df573 * | yes | Follow-up: zerodha_service.py None day change (Codex queue Next #4, after T-370) |
| T-464 | LAN refuses compute and maintenance writes on http and https: backtest… | Claude | 796fefd * | yes | User acceptance on the live machine |
| T-465 | /chat and AIAD links on the LAN say "AIAD runs on the desk PC only" in… | Claude | 359931c * | yes | User acceptance on the live machine |
| T-466 | AIAD web wording, port and streaming accessibility (T-404 MF4 + should… | Claude | 6d18836 | yes | "Combined specialist review before the release" noted; no review result recorded in the row |
| T-467 | Development page handoff text from config (T-403 MF6): C:\DONOTDELETE\… | Claude | 86250ed * | yes | User acceptance on the live machine |
| T-468 | tokens v1.1 for the remaining v2 modules and "why" button targets (T-3… | Codex | b61676b | yes | User acceptance on the live machine |
| T-469 | Orchestrator frame fallback (T-389 should-fix, desk 7 Oct #10): a fail… | Claude | 98cf973 * | yes | User acceptance on the live machine |
| T-470 | Research lab honesty label (T-399 MF1, MF3 label part): "daily engine,… | Claude | e0bd300 * | yes | User acceptance on the live machine |
| T-471 | session outcomes comparisons (04 §8): by regime, gate verdict, hour, t… | Claude | 585d832 * | yes | User acceptance on the live machine |
| T-472 | AIAD trade-desk evidence: CONTEXT and INFORMATIONAL in GLOSSARY, compa… | Claude | 8313fd7 | yes | User acceptance on the live machine |
| T-473 | AIAD intake and connector hygiene + docstrings: NOT_LIVE gains REPLAY … | Claude | 57d6676 | yes | Leftover docstring in Codex queue Next #1 |
| T-476 | the evening study uses a fresh export (PMO L7: the 8 Oct study used a … | Claude | 1648af6 | yes | User acceptance on the live machine |
| T-477 | Kite broker routes default to http://127.0.0.1:8000 (user-direction re… | Claude | 796fefd * | yes | User acceptance on the live machine |
| T-478 | ignore .env files at any depth (UD-7a). Files: .gitignore + new tests/… | Claude | 35bf60f * | yes | User acceptance on the live machine |
| T-480 | home-screen web app manifest, no service worker (UD-6). Files: new mia… | Claude | 615aaa0 * | yes | User acceptance on the live machine |
| T-481 | WIP warning in the board summary (UD-8, PMO 3.3): --check prints WARN … | Claude | aecc4b8 * | yes | User acceptance on the live machine |
| T-482 | docs/RUN-AND-DEBUG.md (under 200 lines) with a test that every systemd… | Claude | 1a77dd8 | yes | User acceptance on the live machine |
| T-483 | fill mia/config/event_calendar.yaml (ships events: [], so the R-100 ev… | Claude | b161569 * | yes | User acceptance on the live machine |
| T-484 | leading metrics in the evening report (PMO L1-L12): L2 deploys during … | Claude | f000183 | yes | User acceptance on the live machine |
| T-508 | AIAD answers fail "validation failure" (user 9 Oct 07:26: market/answe… | Claude | 5a29d88 * | yes | User acceptance on the live machine |
| T-509 | UI text too small on every page (user 9 Oct: "screen has ample space b… | Claude | e73a1da * | yes | Row says IN PROGRESS but the fonts commit is live since the 09:08 deploy; set IN REVIEW + SHA; re-measure the 12 px floor (UI-C01 was measured before the deploy) |
| T-510 | Personal trades v2 trade file uses the screen (user 9 Oct 07:45 screen… | Claude | e73a1da * | yes | Row says TODO but built in e73a1da (live); set IN REVIEW + SHA; user visual check |
| T-512 | Trade R from the AVERAGE entry when lots are added (re-review D-01): t… | Claude | e9a0ee8 | yes | User acceptance on the live machine |
| T-513 | One risk-at-stop and a working daily-budget meter (re-review D-02, D-0… | Claude | 26eb358 | yes | User acceptance on the live machine |
| T-515 | Desk AI: one validation failure is not 'AIAD down' (re-review E-01): d… | Claude | 8b5dec0 | yes | Follow-up: server passes validation.failure_type (untracked) |
| T-519 | demo-check false FAILs in session (9 Oct 09:25): it read collector.wat… | Claude | ff82897 * | yes | User acceptance on the live machine |
| T-520 | Desk v2 layout (user 9 Oct 09:40, live screenshot 1673x908): the Morni… | Claude | 8af273a | yes | Edge case went to T-524 (fixed by T-546) |
| T-521 | Live chart readability (user 9 Oct 09:50): charts too crowded with eve… | Claude | 71c4b47 | yes | User live look at 1673 px |
| T-522 | Home page hydration warning (live check 9 Oct 09:40): React errors #41… | Codex | d2661c0 | yes | User acceptance on the live machine |
| T-525 | Desk watchlist cards are dead ends (user 9 Oct 10:30): clicking a card… | Claude | 5590e58 | yes | Row still says "HELD from deploy" but 5590e58 is in live 9d448d9; correct the row |
| T-526 | Every option idea blocked LIQUIDITY_NO_QUOTE (live 9 Oct 10:30): bid_a… | Claude | 037fba2 27fdb16 ed45617 5740fbb | yes | Watch insight_data load at the next open |
| T-527 | Case file scroll jumps back to the top on every poll (user 9 Oct 11:25… | Claude | de7dd8f 5740fbb | yes | User acceptance on the live machine |
| T-529 | Live-data UI audit + card layout (user 9 Oct 12:00): every page showin… | Claude | 51c4af0 (audit doc) * | yes | Audit only; fixes split into T-531..T-537 |
| T-530 | Orchestrator stalled in market hours (user 9 Oct ~11:55 'WSL services … | Claude | c954008 | yes | Watch event_loop_lag_ms / event_loop_blocked log at the next open |
| T-531 | Desk v2 cards + layout from the T-529 audit (docs/reviews/2026-10/t529… | Claude | 88d1027 | yes | User acceptance on the live machine |
| T-532 | Personal trades v2 + trade file from the T-529 audit: V1 first screen … | Claude | 5e5e735 | yes | User acceptance on the live machine |
| T-533 | Dashboard v2 CSS from the T-529 audit: B1 Indices table not clipped at… | Codex | 1a29236 | yes | User acceptance on the live machine |
| T-534 | Market insight v2 from the T-529 audit: M1 one header row at 1366 (old… | Codex | d3f4391 | yes | User acceptance on the live machine |
| T-535 | Personal trades v1 + routes from the T-529 audit: P1 KPI tiles equal h… | Codex | d59c524 | yes | User acceptance on the live machine |
| T-538 | No index F&O recommendations today + NIFTY 'OI-change premium flow' IN… | Claude | e61dad5 | yes | D-A and D-B decided and built; D-B 94354a6 live |
| T-542 | Chart unavailable for a listed stock (user 9 Oct ~12:55: "No Kite inst… | Claude | 72730dd * | yes | User acceptance on the live machine |
| T-543 | Possible levels bug (user trade review 9 Oct): CLOSED idea ANANDRATHI2… | Codex | b5281f0 | yes | Read-only diagnosis report; no code change |
| T-544 | Small fixes from T-532: CopyKiteSymbol text 11 px -> 13 px (T-509 floo… | Codex | cdad21c | yes | User acceptance on the live machine |
| T-545 | Underlying chart 500 in the desk card modal (user 9 Oct ~13:05: 'Under… | Claude | e7bc409 * | yes | User acceptance on the live machine |
| T-546 | BLOCKER desk layout (user 9 Oct ~13:10): 'the entire section of idea d… | Claude | 195fe4f | yes | User acceptance on the live machine |
| T-548 | Open stock-option positions priced 16-20 s old (demo check 13:45: AURO… | Claude | (none in row) | yes | No code (diagnosis); display part is T-550 |

## 3. BUILT-NOT-DEPLOYED

| Ticket | Title (short) | Owner | SHA | Live? | What is left |
|---|---|---|---|---|---|
| T-539 | Closed trade values / day P&L of a carried leg from the previous close (Kite day/M2M basis) | Claude | 24efbf7 | no (develop) | Promote. The deploy needs an Athena + Tracker restart (row). The row still says "Not pushed", but it is on origin/develop. Follow-ups named in the row have no tickets: risk-day budget basis, carried-leg charges, close_price after 15:30 |
| T-540 | Desk says why there is no index idea today (staged rule's own NIFTY levels) | Claude | fd743fa | no | Promote, then user check on a quiet NIFTY day |
| T-541 | Closed trades collapsible | Claude | 5e5e735, 88d1027, d59c524 live; **037cecf not live** | partly | Desk "Closed today" gross/net label fix (037cecf) needs promotion |
| T-524 | Desk 3-column edge case | Claude | a7ea804 (e2e only); fix itself = T-546 195fe4f live | fix yes, test no | Promote the e2e; user check with three banners on a short screen |

## 4. IN PROGRESS / TODO

### 4a. IN PROGRESS
| Ticket | Title (short) | Owner | SHA | Live? | What is left |
|---|---|---|---|---|---|
| T-511 | Full re-review with Codex | Claude | 27e016b, 6e02d4e | docs | Merge the Codex areas into SUMMARY.md and ticket the MEDIUM/LOW findings (section 7). SUMMARY.md still says "Codex areas A/B pending" |
| T-551 | Post-session review 9 Oct (client feedback on targets) | Claude | — | — | 4 review agents running; this file is part D |
| T-552 | Single page, no wasted space (Dashboard v2 first) | Claude | — | — | Started 15:46 |
| T-509 | UI text too small | Claude | e73a1da (live since 09:08) | yes | **Row mislabelled**: see section 6 |

### 4b. TODO created or active today
| Ticket | Title (short) | Owner | Sev | What is left |
|---|---|---|---|---|
| T-514 | Stock SELL (cash short) ideas intraday only (SEBI 5 Jan 2024) | Claude | HIGH | Fetch the primary source first (D-004), then label or expire shorts the same day. Live cards still say POSITIONAL 0-10 days |
| T-516 | AIAD grounding: numbers with letters attached (24500CE, Rs900, 3R) + E-03/E-04/E-05 | Claude | HIGH | Changes which answers pass; needs a replay over the AIAD request log |
| T-517 | Root timers run scripts the service user can rewrite | Claude | HIGH | After the session; security |
| T-549 | WSL instance restarted ~26 times 13:52-14:41, shut down 14:38-14:41 in market hours | Claude | HIGH | Find what killed the keep-alive at the 13:45 deploy. Paired with T-507 |
| T-536 | Open P&L disagrees on one screen (v2 header vs trade file) | Codex | HIGH | Codex queue Now #1 |
| T-537 | Portfolio header contradicts every other page | Codex | HIGH | Codex queue Now #2 |
| T-518 | One Ollama runtime | Claude | MED | Operational part done 15:42 (checked 15:43: WSL ollama.service serving, no Windows ollama.exe). Left: health FAILs when the WSL service is not the one serving (acceptance), confirm the Windows autostart stays disabled after a reboot, then fix the row (section 6) |
| T-523 | Stock idea alert latency 458 s at the open | Claude | MED | Re-measure (planned 11:00/14:00); no result in the row |
| T-547 | Dashboard v2 shows "UNAVAILABLE · timed out" at 12 s on first load | Codex | MED | Queue Now #3 |
| T-550 | Quiet contracts: "last exchange update N s ago · stream live" | Codex | MED | Queue Now #4 |
| T-442 | Read requests change nothing (GET /decision) | Codex | MED | Deferred; needs a user decision + an AIAD change |
| T-447 | AIAD timers (01 P0-2) | Codex | MED | Not started |
| T-474 | AIAD KV-cache estimate from GGUF metadata | Codex | MED | Deferred (changes model memory estimates) |
| T-475 | Advice guard add-only hits | Codex | MED | Not started |
| T-426 | Remove the dead demo branch (old desk) | Codex | LOW | Rides with the uncommitted T-370 work |
| T-452 | Layout-shift and phone-width check | Codex | LOW | Not started |
| T-479 | Remove the duplicate Phone-Access icons | Codex | LOW | LAN/phone is PARKED by the user |
| T-429 / T-430 / T-485 | Read-only evidence after 15:45 | Codex | — | Due tonight; `docs/reviews/2026-10/codex-live-evidence-2026-10.md` does not exist yet |
| T-510 | Trade file uses the screen | Claude | — | **Built in e73a1da (live)**; row says TODO (section 6) |

### 4c. Codex rows reassigned today (status TODO; Claude reviews 15 Oct)
T-286 (ADR-5 state/secrets out of the checkout), T-287 (single Kite client; interim T-413 live), T-292 (FT defect batch; FT-53 43b3f1d **live**), T-305 (variant A/B; needs the user), T-347 (targets vs 1.5R minimum; user decides 15 Oct), T-366 (P0-7 alert freshness), T-367 (P0-8 security hardening), T-368 (replay integrity; parked stash bb166d72be86), T-371 (hard-coded win rates/Kelly), T-373 (options mechanics, scope changed by D-001), T-376 (tracking vs Console tradebook), T-388 (Tailscale; PARKED).

## 5. NEEDS-USER

| Ticket | What | Owner | Status | What is left |
|---|---|---|---|---|
| T-507 | Run `Move-MarketMind-Owner.cmd` **as administrator** (re-registers keep-alive task `MarketInteliAssist-WSL` + "Web Access Reapply" for the owner) | User | TODO "after 15:45"; checked 15:43: task NOT registered | Acceptance: `Get-ScheduledTask MarketInteliAssist-WSL` exists for the owner and `wsl --list --running` still shows Ubuntu after 5 min with every window closed. Two in-market WSL outages today trace here (04:05-05:11 and 13:52-14:41, T-549). Re-review F-02 (watchdog does not run on battery) and F-03 (Repair) were mapped to T-507 in SUMMARY.md, but the T-507 row does not mention battery |
| T-113 | Rotate the Kite API secret, paste it in MIA Settings on the live PC | User | TODO (9 Oct after 15:45) | Do it before the next Kite login. Never on the dev machine |
| T-486 | (1) `marketmind demo-check --no-ai` once 10:00-15:00; (2) compare Kite opening_balance on a morning with no pay-in | User | TODO (9-14 Oct) | No 9 Oct result recorded in the row; Codex records (1) in T-485 |
| T-518 | Confirm the WSL-Ollama choice survives a reboot (Windows startup shortcut moved to `%USERPROFILE%\MarketMind-disabled-startup`) | User + Claude | decided 14:58 | One reboot check |
| T-228 | Check operator access after the update + a new WSL login (group mia, env files 600 root) | User | IN REVIEW, live | Open a new WSL login and read a runtime log without sudo |
| T-298 | Arrange a professional legal review | User | BLOCKED | Unchanged |
| Decisions PENDING | D-03, D-04, D-14 (before gate enforce); D-05 (after the first live session: overdue); D-08, D-13 (next release); D-15 (before 4 Nov); D-18, D-19, D-22 (after 20 labelled sessions); D-33 (after D-12); D-34 (15 Oct). Also T-305 (default variant), T-347 (target levels, 15 Oct), T-442 (GET /decision), T-496 (slippage calibration) | User | PENDING | Ask as multiple choice, recommendation first |
| Live acceptance | The 82 FIXED-LIVE rows (section 2). Priority for a first pass: T-512/T-513 (R and risk numbers), T-526 (option quotes), T-530 (stall fix), T-546 (desk layout), T-521 (charts), T-509/T-510 (fonts), T-525 (watch cards), T-539/T-541 after promotion | User | — | DONE only after the user accepts on the live machine (R-086) |

## 6. Inconsistencies found

1. **T-509** says IN PROGRESS with no SHA, but `e73a1da` (fonts) has been live since the 09:08 deploy (12348f9). Codex's UI-C01 (text down to 9.5 px) was measured at 08:30-08:40, **before** that deploy. The 12 px floor has not been re-measured on the live build.
2. **T-510** says TODO, but `e73a1da` built it (trade file width, two-column steps), and it is live.
3. **T-518**: the Status column says TODO, while the Reviewer column holds the decision and "DONE 15:42". The text is in the wrong column, and it reports the work as done inside the freeze (15:42, market closed). The acceptance (health FAILs when WSL is not serving) is not built.
4. **T-525** still says "HELD from deploy", but `5590e58` is an ancestor of live 9d448d9 (it shipped with the T-526 batch).
5. **T-539** says "Not pushed". It is on origin/develop (not live).
6. **T-541** reads as fully built. The desk label fix `037cecf` is not live.
7. **About 40 IN REVIEW rows say "this commit" with no SHA:** T-417, T-418, T-425, T-427, T-428, T-436-T-439, T-441, T-443, T-444, T-448, T-449, T-454-T-458, T-460, T-461, T-463-T-465, T-467, T-469-T-471, T-477, T-478, T-480, T-481, T-483, T-508, T-519, T-542, T-545. Each was mapped from `git log` (section 2, marked `*`) and is live. T-533/T-534/T-535/T-544 give a SHA but no date. T-529 and T-548 have no code by design.
8. **No SHA cited in a row is missing from develop.** Every cited SHA exists and is an ancestor of origin/develop. No row claims "live" falsely, except the stale "HELD" in T-525 (the opposite case).
9. **`docs/CURRENT_STATE.md` is stale:** its newest hand-off (06:40) says "Live = e0bd300". Live has been 9d448d9 since 13:45, with 5 deploys and 2 rollbacks since then.
10. **HIGH TODO rows older than today:** T-366 (audit P0-7 alert freshness), T-367 (audit P0-8 security: local API token, MCP allow-list), T-447 (01 P0-2 AIAD timers). All went to Codex for after 15 Oct, with no date.
11. **Board table format:** in "P0 — Monday 5 Oct live session" (BOARD.md ~line 251-254), the `|---|` separator comes **after** the T-211/T-228 rows, so the table renders badly and parsers may skip those rows.
12. **Re-review SUMMARY.md** says MEDIUM/LOW findings "are ticketed in the 15:45 merge". That has not happened yet (T-511 is still IN PROGRESS). See section 7.
13. **Codex queue** says "Not yours: `mia/trade_tracker/*` (T-539 in progress)", but T-539 is built and on develop. The hold can be released after promotion.
14. **No `.deployed` marker** on the live machine. Ask whether `scripts/promote-main.sh` should write one, so the live SHA is not inferred from `git log` (see F-07).

## 7. Untracked findings proposed as new tickets

From the re-review area files (T-511), from row follow-ups, and from this audit. HIGH findings all have tickets except as noted. `[CODEX-OK]` = small, named files, clear acceptance.

| # | Source | Sev | Proposed ticket | Files / acceptance |
|---|---|---|---|---|
| 1 | platform F-02 | HIGH | Windows watchdog task runs on battery: add `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries` [CODEX-OK] | `Install-WslWatchdog.ps1`; a Pester or ops test asserts both settings; or add it to the T-507 row explicitly |
| 2 | platform F-06 | MED | Update must never stash or hard-reset a checkout with uncommitted work: refuse and name the files | `Update-MarketMind.ps1`; test with a dirty fixture repo. Urgent while T-370 sits uncommitted |
| 3 | platform F-07 | MED | Release gate prints PASSED with SKIPped suites; write the gated SHA + suite results to a marker the deploy checks (fold into T-504) | `scripts/release-gate.sh`, `scripts/promote-main.sh` |
| 4 | platform F-08 | MED | CLAUDE.md says develop runs only syntax checks, but `dev-gate.sh` runs full suites: align the doc or the hook [CODEX-OK, doc side] | `CLAUDE.md`, `docs/PROCESS.md` |
| 5 | platform F-04 | MED | Windows watchdog acts only 08:15-15:45 and only while the owner is logged on: decide on overnight/S4U | `Install-WslWatchdog.ps1`, `Get-MmWslAction` |
| 6 | trading C-05 | MED | Stock levels use NSE price bands for tick size (0.10 / 0.50 / 1.00 / 5.00 above Rs 1,000, since 15 Apr 2025; NSE circular first, D-004) | equity level rounding; tests per band |
| 7 | trading C-06 | MED | Option minimum slippage tick 0.01 for stock options on underlyings below Rs 250 (since 3 Nov 2025) (with T-496) | `costs.yaml`, cost model test |
| 8 | trading C-07 | MED | An open equity or futures leg makes the whole daily budget UNAVAILABLE; model exit charges for equity/futures | risk-day budget; fixture with one futures leg |
| 9 | trading C-04 | MED | FT-53: the last trigger bar allowed (closing 15:00) can never pass the 15:00 equity approval cut-off; make the two rules agree | `ideas.yaml` equity.last_trigger_ist vs the approval cut-off; test |
| 10 | data D-04 | MED | Pre-market plan India VIX is always null: `vix_block` must read `vix.current` [CODEX-OK] | `vix_block` + unit test with the Insight payload |
| 11 | data D-05 | MED | Market-context NO_OPTION_DATA / "Insight not answering" when Insight is up (3 s timeout over 4 parallel calls) | timeout or sequencing + reason text; related T-491 |
| 12 | data D-06 | MED | Epoch-0 Kite F&O timestamps before the open give `as_of` 1970 and IV from the year 1970: treat ts<=0 as missing [CODEX-OK] | `kite_time` + IV guard; unit test |
| 13 | data D-07 | MED | Tracker REST fallback stamps `price_at` with the fetch time while Kite `last_price` lags; label the age honestly | Athena positions + tracker fallback |
| 14 | data D-08 | MED | Stale limits differ: desk 120 s, Personal 30 s; one limit or labelled bases (user decision) | `monitoring.quote_stale_seconds`, `PERSONAL_QUOTE_MAX_AGE_SECONDS` |
| 15 | data D-09 | MED | Equity hand-off events (ACTIVE, DATA_DEGRADED) stored PENDING_APPROVAL never lapse; inbox counts inflated (49) | `queue_categories` / lapse sweep; test |
| 16 | data D-11 + AI E-08 | MED | Carried leg reported `carried: false` next to the `carried_overnight_nrml` rule (check whether T-539 `carry` already fixes it) | personal summary + tracker positions; test |
| 17 | AI E-06 | MED | No prompt-size check against the 4096-token context (prompts up to about 3.4k tokens + max_tokens); trim sections | AIAD prompt builder; test (partly T-500) |
| 18 | AI E-07 | MED | Watch-only row figures put into the question are not grounded evidence: move them into ctx.evidence | `desk-ai.js` + AIAD desk route |
| 19 | AI E-09 | MED | WATCHLIST event sends `price: 0.0` for an unknown price: send null [CODEX-OK] | event builder + test |
| 20 | Codex UI-C01 | MED | Re-measure the 12 px font floor on the live build with the existing T-511 harness (13 routes × 3 widths) and record the result in T-509 [CODEX-OK] | read-only; harness `t511-review.cjs` |
| 21 | T-539 row | MED | T-539 follow-ups: risk-day budget basis, carried-leg charges, close_price after 15:30 | trade_tracker; one ticket each |
| 22 | T-515 row | LOW | Server passes `validation.failure_type` to the desk, so the row explains the refusal | desk AI route + `desk-ai.js` |
| 23 | trading C-10 | LOW | Target-hit stop move uses `max()` against an already-trailed stop [CODEX-OK] | `ideas/lifecycle.py`; test where the trail is above entry |
| 24 | trading C-11 | LOW | Kelly / required R:R mixes the T1 hit rate with the T2 payoff (display) | card risk display; or fold into T-371 |
| 25 | trading C-12 | LOW | `nice_premium` rounds the stop toward entry and breaks the 12 % min_risk floor: round away from entry [CODEX-OK] | `nice_premium` + test |
| 26 | trading C-14 | LOW | Staged cards 14:45-15:00 are born failing last_entry_time: align idea_expiry with last_new_entry_time_ist | `ideas.yaml` / gate config |
| 27 | trading C-15 | LOW | `ideas.yaml:47` comment says option cards are intraday, which contradicts D-001 carry [CODEX-OK] | comment only |
| 28 | trading C-13 | LOW | Add `options.py:87` hard-coded 14:30 cut-off to T-492's list (board edit) | board |
| 29 | data D-12 | LOW | Index feed sends open/high/low 0 and breadth 0/0 before 09:00: show UNAVAILABLE (same class as T-425) [CODEX-OK] | Dashboard v2 breadth KPI + test |
| 30 | data D-13 | LOW | Two NIFTY 50 breadth figures (Insight vs Orchestrator /breadth) | pick one source |
| 31 | data D-15 | LOW | Monitor alerts feed mixes previous days without a date; `criticalAlerts` counts them (add to T-366 scope) | board edit |
| 32 | data D-16 | LOW | The inbox field `provenance` is the quarantine marker; serve code_commit/config_id (T-458) on reads (T-498) | board edit |
| 33 | AI E-12 | LOW | Grounding ignores the sign (-1.8 % passes against +1.8 %) | grounding.py; or document as a limit |
| 34 | AI E-13 | LOW | `finance_forecast_explain` uses ungrounded text/generate and has no UI caller: remove via T-370 | Athena service |
| 35 | AI E-14 | LOW | Browser aborts at 140 s, server waits 150 s + 15 s: the next Ask says "busy" [CODEX-OK] | align timeouts in `desk-ai.js` + route |
| 36 | AI E-15 | LOW | Past-date debrief mixes in today's Tracker summary [CODEX-OK] | debrief route passes the date to the tracker read; test |
| 37 | AI E-16 | LOW | 20-min explanation cache can state a stale elapsed time | cache key / prompt wording |
| 38 | platform F-13 | LOW | Watchdog passes the AIAD token as a curl argument (visible in /proc cmdline): use `-H @file` / stdin [CODEX-OK] | `scripts/watchdog.sh` |
| 39 | platform F-14 | LOW | Conflicting journald drop-ins (500M/30d vs 20G/120d): remove the dead one [CODEX-OK] | deploy journald conf |
| 40 | platform F-15 | LOW | Stale firewall rule TCP 3000 for 100.64.0.0/10 on Any profile: remove (admin, user) | Windows firewall; related T-388 |
| 41 | platform F-16 | LOW | `marketmind restart/stop/maintenance on` and `mia update` ignore the freeze: add the guard | `marketmind` CLI |
| 42 | platform F-17 | LOW | unattended-upgrades with Persistent=true can run in market hours after a WSL restart | apt timer config |
| 43 | platform F-18 | LOW | T-445 timer list omits aiad-warm/cool, aiad-reference-daily, insight archive/compare (add to T-445) | board edit |
| 44 | Codex FN-C01/C02 | LOW | Verification gaps: supervised approve→track flow outside the session; observe one audible live alert and one labelled AI answer | user acceptance checklist |
| 45 | this audit | LOW | Promote writes `/opt/marketmind/.deployed` (SHA, time, gate result) [CODEX-OK] | `scripts/promote-main.sh` / deploy |
| 46 | this audit | LOW | Fix the P0 table separator in BOARD.md and the row inconsistencies in section 6 (lead edits) | board |

Already covered (not re-proposed): C-01→T-514, C-02→D-35, C-03→T-347, C-08→T-501, C-09→T-493, D-01→T-512, D-02/D-03→T-513, D-10→T-373, D-14→T-539 (pnl_today), E-01→T-515, E-02..E-05→T-516, E-10/E-11→T-475/T-499, E-17→T-444/T-500, F-01→T-517, F-03→T-507 (Codex follow-up), F-05→T-518, F-09/F-10→T-367, F-11→T-491, F-12→T-490, F-19→T-228.

## 8. Before the next session's 09:15

9 Oct 2026 is a Friday. The next regular NSE session is **Monday 12 Oct**, unless NSE announces a special session. The 08:15-15:45 freeze does not apply on the weekend, so releases can go out on Sat/Sun.

Tonight / weekend:
- [ ] **User (admin):** run `Move-MarketMind-Owner.cmd` as administrator; check `Get-ScheduledTask MarketInteliAssist-WSL` for the owner, and that `wsl --list --running` still shows Ubuntu after 5 min with every window closed (T-507, T-549).
- [ ] **User:** rotate the Kite API secret and paste it into MIA Settings on the live PC (T-113). Kite login only on the live laptop.
- [ ] **Lead:** commit or park the uncommitted T-370 work **before** any Update runs (F-06 risk), or tell the user not to run Update until then.
- [ ] **Lead:** promote develop with T-539/T-540/T-541 (037cecf)/T-524 using `bash scripts/promote-main.sh` (full gate). Deploy only after `git ls-remote` shows the SHA on main; the T-539 deploy needs an Athena + Tracker restart. Post RELEASE DONE in `docs/CODEX-QUEUE.md`.
- [ ] **Lead:** fix the board rows in section 6 (T-509, T-510, T-518, T-525, T-539, T-541, SHAs for the "this commit" rows, P0 table separator), run `python scripts/board_summary.py`, and write a new `docs/CURRENT_STATE.md` hand-off (live SHA, what changed, open HIGHs).
- [ ] **Lead:** ticket the section 7 findings (the T-511 merge), with F-02 (battery) explicitly in T-507 or as its own [CODEX-OK] row.
- [ ] **Codex:** T-429/T-430/T-485 evidence for 9 Oct (the evidence file does not exist yet).
- [ ] **User/lead:** reboot once and check the Windows Ollama does not come back and WSL `ollama.service` serves (T-518).
- [ ] **Decide** whether T-514 (stock shorts shown as POSITIONAL) gets an interim label or expiry before Monday. It is the open HIGH that affects what the user sees on a card.

Monday 12 Oct, 08:00-09:15:
- [ ] `wsl -u root -- marketmind go-no-go` and `marketmind session verify`: GO, exit 0.
- [ ] `marketmind demo-check --no-ai`: 0 FAIL (T-486 part 1 can be recorded at 10:00-15:00).
- [ ] Kite login (user, live laptop), then the ban list for 12 Oct is loaded and not the previous-day fallback (D-35).
- [ ] AIAD answers one desk question with qwen3.5:9b-q8_0 on the GPU (WSL Ollama).
- [ ] At 09:15-09:30 watch for `event_loop_blocked` / lag > 2 s (T-530), insight_data option-quote load (T-526), and WSL restarts (T-549).
- [ ] Re-measure stock idea alert latency at the open (T-523).
