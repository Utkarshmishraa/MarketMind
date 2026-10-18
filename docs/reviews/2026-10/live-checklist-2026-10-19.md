# Live check list for Monday 19 Oct 2026 (review queue)

Built 18 Oct from every IN REVIEW ticket on the board (137). Each row: tick it, write the evidence in one line (endpoint + value, screenshot path, log line), and the result: PASS -> owner accepts at end of day -> DONE; FAIL -> ticket reopens with the evidence. Rule (T-980): no ticket stays IN REVIEW more than 2 market days without a recorded live check. Checks are read-only; nothing heavy runs 08:15-15:45.

## Now (weekend / no market needed: screens, docs, gate, Docker, research) - 13

| Done | Ticket | What to check | Evidence | Result |
|---|---|---|---|---|
| [x] | T-910 | Trades page throws React hydration errors (#418 / #423 / #425) | 18 Oct, deploy ab34ef08: /personal-trades loaded, browser console has 0 errors (no React #418/#423/#425) | PASS (Claude, awaiting owner) |
| [ ] | T-925 | Market Insight reads the session schedule through the shared reader, not its own regex parser | | |
| [x] | T-929 | Release gate runs faster without losing any check (owner 17 Oct: it takes too long) | 18 Oct: gate ab34ef08 total wall time 5m 24s, all 28 jobs, no check removed | PASS (Claude, awaiting owner) |
| [x] | T-931 | All shown times use one readable IST format; AIAD Market prints raw ISO timestamps | 18 Oct: AI app Market tab (127.0.0.1:3100) shows '09:38 IST', 0 raw ISO stamps on the page | PASS (Claude, awaiting owner) |
| [ ] | T-932 | Trades: a carried trade's events show their date, not only the time | | |
| [ ] | T-933 | Measure how fast an unknown symbol is answered (old defect: 4-8.6 s) | | |
| [x] | T-944 | Session page help says 'open interest' for the ban rule; it is delta-adjusted (FutEq) open interest since Oct 2025 | 18 Oct: components/session-v2/teaching.js says delta-adjusted (FutEq) open interest | PASS (Claude, awaiting owner) |
| [ ] | T-954 | Supertrend: one formula (the server rule); the old dashboard overlay and the dead client copy go | | |
| [ ] | T-957 | Market regime has one owner, the Orchestrator (Athena calls ATR 1.2% LOW, the Orchestrator HIGH) | | |
| [x] | T-983 | Top bar shows page tabs only; secondary items move to a slim footer bar | 18 Oct: top bar = 9 page tabs + IST clock; secondary links in footer; footer/tab e2e + 23 visual checks passed in gate ab34ef08 | PASS (Claude, awaiting owner) |
| [ ] | T-367 | Harden local API mutations and tool access | | |
| [ ] | T-503 | Persist manual holdings and audit market-news tagging | | |
| [ ] | T-568 | Reduce equity-scan latency with a measured fast lane | | |

## Before 09:15 (login, overnight jobs, start-up) - 27

| Done | Ticket | What to check | Evidence | Result |
|---|---|---|---|---|
| [ ] | T-829 | every entered LIVE idea has exactly one row; non-LIVE rows separate. Test: pytest replay_lab/tests/test_paper_ledger.py. After T-828. Owner go-ahead 16 Oct ('te | | |
| [ ] | T-847 | a fixture with two stale instruments still serves every other context row and both index rows; test fails on the old behaviour. Root cause: signal_engine/health | | |
| [ ] | T-862 | index context rows present within 2 minutes of a restart in a replay/fixture test (Kite never contacted). Test (cwd mia/): pytest signal_engine/tests -k t862. B | | |
| [ ] | T-876 | Unsourced trading values that gate the inbox: label, wire and replay-test | | |
| [ ] | T-877 | Citations: re-cite, read the unread, verify the class library, correct over-claims | | |
| [ ] | T-878 | D-006 and fail-closed gaps; unlabelled house margins | | |
| [ ] | T-901 | Mandatory cleanup: remove retired / unused code, folders and build caches | | |
| [ ] | T-907 | Keep one backup: automatic snapshot retention after a verified nightly run | | |
| [ ] | T-913 | Leftovers from the single-source fixes: client 15:30 copies, one retired-alert list in the client, plan quiet window parse | | |
| [ ] | T-914 | After a Kite login, the Tracker reads positions immediately (no stale warning gap) | | |
| [ ] | T-915 | Nightly scoreboard and backtest jobs stop failing (report folder read-only; missing old contract lists abort the whole run) | | |
| [ ] | T-919 | Evening session bundle reads nightly reports from the same folder the jobs write to | | |
| [ ] | T-930 | A failed nightly job is not retried over and over all day (scoreboard / backtest showed 18 attempts in a row) | | |
| [ ] | T-948 | The last read requests that still save something (picks board, first-use tables, first capital reading of the day) | | |
| [ ] | T-961 | Athena serves /zerodha/live-prices, /refresh-snapshot and /market-state from one controller (two mount them) | | |
| [ ] | T-966 | Desk takes ~15 s to fill with data: most reads wait ~8.5 s before starting; the pre-market plan read takes 5.9 s | | |
| [ ] | T-971 | Nightly backtest: only the new day is computed (full recompute only when code or settings change), stocks in parallel; ~1.5 h -> minutes, lower memory | | |
| [ ] | T-974 | Nightly-jobs container gets 6 GB and 4 processors (the backtest rebuild thrashed at 3 GB / 1.5 CPUs) | | |
| [ ] | T-978 | Heavy nightly jobs move to the night (about 01:30-04:30); only small jobs run right after the close (owner uses the laptop for office work 17:00-21:00) | | |
| [ ] | T-989 | A missed 04:30 backup snapshot must not run during market hours when the laptop wakes late | | |
| [ ] | T-825 | Trades reconcile said MISMATCH before the open (Kite ₹15,100 · MIA ₹0) | | |
| [ ] | T-814 | first nightly.jsonl line ok=true; RPO 24 h in STORAGE-BUDGET.md. Trial run 15 Oct 20:37 FAILED (logged ok=false after 1654 s, stuck container stopped, partial f | | |
| [ ] | T-754 | Display broker GTT exit triggers separately from MIA rule risk | | |
| [ ] | T-292 | Small defect batch: FT-24 FT-29 FT-31..FT-35 FT-38..FT-42 FT-47 FT-50 FT-53 and parameter validation; some may be covered by WS-E/WS-F, the review verifies each | | |
| [ ] | T-452 | Codex: layout-shift and phone-width check (02 FT-28, E-gaps). File: new `tests/e2e/cls-check.cjs` | | |
| [ ] | T-564 | Orchestrator froze again 15:00-15:31 (59 x 30 s, after the T-530 fix): remaining synchronous SQLite calls on the event loop (ideas/service.py _prev_context/_hot_symbols - | | |
| [ ] | T-732 | Resolve local Docker operational UI failures: Development board, UX register notes, margin reachability, and previous-session minute-history status/action. | | |

## 09:15-09:30 (opening, first alerts, flood control) - 10

| Done | Ticket | What to check | Evidence | Result |
|---|---|---|---|---|
| [ ] | T-805 | FUNCTIONAL the rows sum to the pill's totals; a contract traded twice in a day (23000 PE) shows both legs; UX readable at 1366 and 390 without page scroll. Test | | |
| [ ] | T-860 | both fields on every staged item (UNAVAILABLE with the reason when an event is missing); by_hour already exists. Test (cwd mia/): pytest orchestrator/tests -k t | | |
| [ ] | T-869 | a D-19 table on >= 100 held-out ideas per family with CIs. Test: the study's own tests (orchestrator/tests/test_target_exit_study.py). STEP 1 DONE 16 Oct ~18:00 | | |
| [ ] | T-873 | Market times from the sourced session schedule only (no 15:30 / 15:15 / 15:00 / 14:30 literals) | | |
| [ ] | T-874 | The owner's timing rules become advisory (D-006); trailing outcomes reported with and without | | |
| [ ] | T-911 | One alert service: the only creator of alerts (unique id, data freshness, expiry, cooldown); producers only report facts | | |
| [ ] | T-920 | Settings: the 'no trade in the opening minutes' row cites a check that no longer exists | | |
| [ ] | T-928 | The first 15 minutes after the open are still a hard block in the old risk engine, with a fixed 15 that no setting controls | | |
| [ ] | T-949 | Check why no NIFTY decision passed the old risk engine on 15-16 Oct (0 of 1,260) | | |
| [ ] | T-968 | Keep the market context warm during market hours so the first Desk open after a quiet spell is fast (still ~6 s when Insight is cold) | | |

## Mid-session (live ideas, alerts, Desk, positions) - 70

| Done | Ticket | What to check | Evidence | Result |
|---|---|---|---|---|
| [ ] | T-823 | pip-audit shows no starlette advisory; release gate PASSED; all services healthy. Research 15 Oct night: PyPI has fastapi 0.143.2 and starlette 1.7.0; the fix i | | |
| [ ] | T-830 | Paper ledger: honest scoring and API | | |
| [ ] | T-831 | a fixture session gives the live verdicts; Kite never contacted (asserted). Owner go-ahead 16 Oct ('test the target and exit variants on today's recorded sessio | | |
| [ ] | T-832 | Paper ledger page replaces the 'Smart trade bot (paper trading)' stub | | |
| [ ] | T-833 | Desk v2 Review links Session outcomes to the paper ledger | | |
| [ ] | T-839 | Top bar Kite 'connected' time restarts at 0 on every navigation | | |
| [ ] | T-850 | Trades: NIFTY option leg shows 'Spot UNAVAILABLE · quote missing' | | |
| [ ] | T-857 | REPLAY table per variant with n, T1 rate, R and rupees, labelled REPLAY; default behaviour unchanged. Test (cwd mia/): pytest orchestrator/tests -k t857. After | | |
| [ ] | T-859 | summary.stop_slippage per family with n and basis; no rule change without the owner. Test (cwd mia/): pytest orchestrator/tests -k t859. | | |
| [ ] | T-867 | the gate log shows test_scanner_service.py run, 0 skipped. Test: bash scripts/release-gate.sh (signal_engine job). | | |
| [ ] | T-875 | Indicator definitions to the standard (Supertrend, option relative volume, tick rounding, risk-free rate, regime EMA44) | | |
| [ ] | T-886 | spec section 7 FUNCTIONAL F-1..F-8 and UX U-1..U-9 at 1280x720, 1366x768, 1536x730, 1536x864, 1673x908, 1920x1080. Test: node --test mia/tests/*.js; node tests/ | | |
| [ ] | T-895 | Market Insight redesign: visuals over text, no wasted space | | |
| [ ] | T-896 | Signal Engine tracks NIFTY FIN SERVICE (FINNIFTY) so FINNIFTY legs get a spot | | |
| [ ] | T-909 | One sound on / off button in the top bar on every page; no volume slider | | |
| [ ] | T-917 | Live machine knows it is the live machine ('Machine role not set' in Settings) | | |
| [ ] | T-922 | Delete the old removed-code archive folder; git history is the recovery copy | | |
| [ ] | T-927 | Desk list rebuild under half a second on a busy day (per-row risk-gate annotation is the cost) | | |
| [ ] | T-934 | Desk: recheck direction / missing-value wording and the long index picker on real-shaped data | | |
| [ ] | T-935 | Desk: a backtest with 1 or a few trades says 'too few trades to judge' instead of '100%' | | |
| [ ] | T-936 | Old stored replay ideas show proper names on the Desk | | |
| [ ] | T-937 | Desk on a phone: the page jumps while it loads (layout shift 0.109) | | |
| [ ] | T-938 | Desk and old dashboard show raw timestamps in two places (tooltips and the latest-quote line) | | |
| [ ] | T-950 | Sizing response still sends dead 1R fields ('unit_r: 1R (budget unit)') | | |
| [ ] | T-951 | NIFTY card data timeouts: the option chain misses the 5 s budget half the time and Kite candle reads time out | | |
| [ ] | T-952 | Desk re-ramp layout check (R3 1366 'filled area') failed once under gate load, passed on retry | | |
| [ ] | T-955 | Option charges in one place (SENSEX trades get the BSE fee everywhere, including the paper ledger) | | |
| [ ] | T-956 | Trading-day and holiday answers come from market_schedule everywhere (10 copies disagree) | | |
| [ ] | T-959 | Age and freshness text: one helper per bundle with the same thresholds (100 s reads four ways today) | | |
| [ ] | T-960 | IST time formatting: remove the 13 copies, use lib/ist-format.js and desk-format.js | | |
| [ ] | T-962 | VWAP: one session-reset implementation (the early-exit VWAP does not reset by session) | | |
| [ ] | T-963 | Kite instrument list: one client and one cache policy in Athena | | |
| [ ] | T-964 | ATM strike: one function (ties round differently: spot 24575 gives 24600 or 24550) | | |
| [ ] | T-967 | Remaining ATM-strike copies (option guide, NIFTY pipeline, signal-engine validation, backtest engine) call the one rule | | |
| [ ] | T-969 | Coach tooltip check failed once under gate load ('tooltip opens' timed out), passed on retry | | |
| [ ] | T-970 | No 'Athena' anywhere the owner looks: screens, served messages, tooltips, Settings, help text | | |
| [ ] | T-977 | Record every order (placed, changed, cancelled, filled) read-only and show plain execution lessons on the owner's own trades | | |
| [ ] | T-979 | The release gate also builds the Docker images, so a build that would fail in Docker never passes the gate | | |
| [ ] | T-981 | Keep the money you make: find from the owner's own trades what turns winning days into losing ones, and design the app's help (research + data first) | | |
| [ ] | T-994 | Kite rate-limiter test saw one gap of 0.4475 s against its 0.45 s floor under gate load | | |
| [ ] | T-1000 | Tracker's own stop / target monitors never ran under Docker (refused the 'orchestrator' address, failed every 2 s) | | |
| [ ] | T-1002 | A background loop that fails continuously raises one clear incident, and warnings show the error type | | |
| [ ] | T-1014 | Trades page says 'no Tracker contract rows': find why the Tracker returns no contract rows for the owner's positions | | |
| [ ] | T-1015 | after a gated deploy, http://127.0.0.1:3100 loads with live AI API answers labelled by provider; docker ps shows aiad-web healthy. Test: pytest tests/ops/test_t | | |
| [ ] | T-883 | Release gate: desk-v2-ui T-531 layout-shift assertion flaky at 1920x1080 (CLS 0.027 across polls) | | |
| [ ] | T-757 | RECURRING personal figures: product conversion reconciliation and broker stop risk | | |
| [ ] | T-758 | RECURRING Desk session hygiene and broker plan display | | |
| [ ] | T-756 | RECURRING Docker URL contract audit after live data-path verification | | |
| [ ] | T-753 | RECURRING Docker data-path wiring: paused ideas and unreachable personal levels | | |
| [ ] | T-749 | Show per-instrument feed health and explicit influence classification in trader UI | | |
| [ ] | T-287 | ADR-6 single Kite market-data client: phase 1 callers move to :8004 with one token bucket (P1-7); phase 2 WebSocket ticker bars (P2-5) | | |
| [ ] | T-370 | of settings and dormant ALERT-chain findings remains open. UX: n/a | | |
| [ ] | T-373 | Correct options exit labels and premium-stop mechanics | | |
| [ ] | T-442 | Keep read-only idea requests free of state changes | | |
| [ ] | T-490 | Harden broker-login role checks, passcodes and incident handling | | |
| [ ] | T-491 | Add cached platform health and performance monitoring | | |
| [ ] | T-494 | Persist journal, alert timing, overrides and carry outcomes | | |
| [ ] | T-495 | Claude: event annotation from `market_events` (results, RBI, Budget) into EVENT_IN_WINDOW and the card checklist, "event data unavailable: reason" when unreadable; India  | | |
| [ ] | T-496 | Calibrate option liquidity, slippage and near-ban warnings | | |
| [ ] | T-498 | Claude: provenance and data hygiene (audit K5, K7): staged level inputs (ATR, IV, buffer, spot) stored per event, idea history append-only, Insight/Athena outputs shown o | | |
| [ ] | T-499 | Redesign AI answer guarding and evidence grounding | | |
| [ ] | T-508 | AIAD answers fail "validation failure" (user 9 Oct 07:26: market/answer_question and text-generate, qwen3.5:9b-q8_0 at 49 tok/s, both runs FAIL), so the desk AI assistant | | |
| [ ] | T-516 | AIAD grounding checks numbers with letters attached (re-review E-02, E-03, E-04, E-05): 24500CE, Rs900, 3R, 10k, 37pts; the month rule must not hide '72 may'; small integ | | |
| [ ] | T-521 | Live chart readability (user 9 Oct 09:50): charts too crowded with every marking (levels, trades, indicators) - add toggles to turn line groups off (remembered per browse | | |
| [ ] | T-548 | Open stock-option positions priced 16-20 s old (demo check 13:45: AUROPHARMA26OCT1700CE 20.1 s, OIL26OCT440PE 16.1 s, KOTAKBANK26OCT450CE 5.1 s, ANANDRATHI26OCT2040PE 20  | | |
| [ ] | T-566 | Inbox/monitor diet (T-551 B): /monitor p50 5.8 s p95 40.7 s, /inbox p50 4.3 s p95 35.8 s, 1.6 MB average; annotate_gate runs per row serially (3 s signal-engine call + sy | | |
| [ ] | T-585 | Remove legacy dashboard polls and excess DOM under Desk v2 | | |
| [ ] | T-586 | Push instead of poll for the desk (T-551 C E1): the server already has /api/orchestrator/events (only trade-alarm.js uses it); send small 'changed' events (new idea, aler | | |
| [ ] | T-587 | Fit Insight, Trades, Portfolio and Desk to one screen | | |
| [ ] | T-590 | Show immediate feedback for safe Desk actions | | |

## 15:15-15:45 (close, expiry, session end) - 15

| Done | Ticket | What to check | Evidence | Result |
|---|---|---|---|---|
| [ ] | T-852 | Desk: approvable cards read UNAVAILABLE ('all ideas are blocked or unavailable') | | |
| [ ] | T-863 | fixture with both rows shows one; no '0.00' entry or stop text. Test: node --test mia/tests/test_t863_*.js and desk e2e. BUILT 16 Oct. ROOT CAUSE (research agen | | |
| [ ] | T-879 | Attribution sweep: our recommendations are no longer credited to the owner | | |
| [ ] | T-918 | Settings and Trades pages speak plainly: real times not codes, correct enforcement labels, closed (not STALE) on holidays, no ticket numbers, one-line notice for missing  | | |
| [ ] | T-924 | Last leftovers of the removed personal budget: Desk and old dashboard wording, coach text, registry status of the house margins, dead helper | | |
| [ ] | T-939 | Stop-hit alerts arrive about 14 minutes after the price crossed the stop (16 Oct median) | | |
| [ ] | T-953 | C:/Program Files/Git/observed-signals still saves bar outcomes on a read after the session closes | | |
| [ ] | T-976 | Option alerts show how easy the contract is to exit (bid / ask, spread %, volume, open interest, age of the last trade) and THIN contracts are watch-only, not entry alert | | |
| [ ] | T-817 | Dashboard: say the session state once; plain words instead of internal IDs; tidy toolbar | | |
| [ ] | T-376 | Verify personal-trade P&L, charges, reconciliation and accuracy | | |
| [ ] | T-488 | Claude: ADR-16 database layer: one connect helper in market_contracts, numbered `PRAGMA user_version` migrations with a backup first (01 F9, §4.5, P2-3; T-289 closed with | | |
| [ ] | T-501 | Claude: risk and sizing records: ordered alternatives when a lot does not fit (lower delta, farther expiry, debit spread, skip; never tighten, R-083); `planned_risk_per_l | | |
| [ ] | T-502 | Codex takeover: activated-idea STOP_HIT / invalidation visible ACTION, held TIME_EXIT / EXPIRY_EXIT CRITICAL (desk 7 Oct #5, with D-24); early-exit VWAP/EMA cause on unde | | |
| [ ] | T-523 | Reduce stock-idea detection latency below 90 seconds | | |
| [ ] | T-606 | Desk columns by purpose (user 9 Oct ~18:35): LEFT column only ideas to act on (To approve + Pending / approved-waiting); RIGHT column My trades (open + the closed-today f | | |

## After close (reports, history, analytics) - 2

| Done | Ticket | What to check | Evidence | Result |
|---|---|---|---|---|
| [ ] | T-916 | MIDCPNIFTY chart loads (chart looks up indices by Kite's real names from the one name map) | | |
| [ ] | T-504 | Claude: release tooling and trust: replay soak in the promote sequence, known-good and CalVer tags, version in the app header, release note per version (UD-3, UD-14, PMO  | | |
