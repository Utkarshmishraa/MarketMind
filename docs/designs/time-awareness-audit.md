# Time-awareness audit (24 Oct 2026, develop @ 4cafc005, read-only)

Rule under audit (CLAUDE.md, owner 24 Oct): every decision that depends on time reads `core/market_schedule.py`
(day_state / is_trading_day, window / open_time / close_time, era_for, special_session, day_bar_end, quiet_since,
bars_final_at, previous_session / next_session, resolve_time anchors), IST via `orchestrator.clock`
(server: `market_state_service`). Off-market: serve last good data labelled, never block on a source that cannot
change. In session: freshness rules. Unknown days fail closed.

Method: five parallel read-only reviews (server, orchestrator, jobs+deploy, data/signals/tracker, web+aiad), top
findings spot-checked by reading the code (trade_journal loop, capital snapshot loop, batch runner calendar,
personal poll, LIVE_SESSIONS, Muhurat row, calendar coverage). Nothing was edited or run.

## Facts that cut across groups

* **F1. `Schedule.window/open_time/close_time/era_for` do not check the day.** On a Saturday they still return
  09:00 / 09:15 / 15:30. Any caller that does not also call `is_trading_day`/`day_state` sees a session on a
  weekend or holiday (root of H-ORC-1, H-ORC-2, loop recorder).
* **F2. Two "is trading day" answers.** `Schedule.is_trading_day` is tri-state (None = UNKNOWN), but
  `MarketSessionEngine.is_market_open_today` (`orchestrator/session.py:175`) returns `is True`, and the batch
  scheduler's `ExchangeCalendar.is_trading_day` uses it, so UNKNOWN becomes "closed" (fails OPEN for holds).
  `ExchangeCalendar.answer()` (`batch_scheduler/jobs.py:430`) exists and is never called.
* **F3. Calendar coverage: `core/config/market_calendar.json` holds only 2026.** Every day from Fri 1 Jan 2027 is
  UNKNOWN; every F2 caller then misbehaves (10 weeks away; T-766 warning fires 30 days ahead).
* **F4. Containers run on UTC (no `TZ` in compose).** Every bare `date.today()` is the previous IST day between
  00:00 and 05:30 IST (server data_fetcher, candle_sync, broker_controller, index_constituents, web desk-review).
* **F5. Muhurat Sun 8 Nov 2026** (`session_schedule.yaml:195`): span 14:05-15:50, CM pre-open 14:05-14:20,
  continuous 14:20-15:15, CM auction to 15:35, F&O to 15:40. Anything with a fixed 09:15/09:30/15:30 or a
  `weekday() < 5` rule is wrong that day. Whether Kite's Muhurat 15m/60m candles anchor at 09:15 or 14:20 is
  UNVERIFIED (needs a primary source before changing bucket anchors).
* **F6. The T-492 ratchet is narrow.** `core/orchestrator/tests/test_t492_session_time_literals.py` scans only
  orchestrator, signal_engine, insight_data, trade_tracker, batch_scheduler, data_quality, strategy_lab, server/src;
  only `"09:00|08|15|30"`, `"15:15..15:40"` quoted or `time(9|15, ...)`. It misses: `time(9,45)`, `time(11,0)`,
  `time(14,30)`, `time(8,35)`, `time(8,0)`, `"16:00"`, arithmetic (`9*60+15`, `15*60+30`), `(9,16)` tuples,
  `replace(hour=9, minute=15)`, every `weekday() < 5` rule, all YAML (`ideas.yaml`, `signal_engine.yaml`,
  `batches.yaml`, `backtest.yaml`, `ops.conf`), and the folders aiad, core/web, deploy, scripts, market_events,
  replay_lab, top-level mia modules. Allowlist today: 15 files (service.py 4, index_plan 1, levels 1, staged 2,
  session 1, signal_router 1, nifty_context 1, bars 1, scanner 1, options 1, jobs 2, validate 1, strategies 1,
  session_controller 1, market_state_service 1).

## Ranked list (cost first) - top 25

| # | Group | file:line | Problem | Cost |
|---|---|---|---|---|
| 1 | G10 web | `core/web/lib/personal-poll.js:11-13`, `hooks/query-core.ts:110`, `hooks/usePersonalTrades.ts:56` | Trades page polls prices every 1 s and positions every 5 s whenever any position is open, at any hour (no phase input) | ~3,600 + 720 req/h per visible browser overnight/weekend with a carried position; reaches tracker -> orchestrator -> insight |
| 2 | G1 server | `server/src/services/holdings_sync_service.py:158-161,274`; `controllers/news_controller.py:322-343` (`/ws/portfolio`) | Holdings sync caches only success (60 s); portfolio socket ticks every 5 s; logged out = Kite `/portfolio/holdings` (15 s timeout) + MCP fallback (30 s) every tick | ~720 Kite calls/h per open tab logged out; 60/h logged in off-market for unchanged data; warning log each tick |
| 3 | G1 server | `server/src/services/trade_journal.py:270-276` (started `app_factory.py:194`) | Broker fill capture every 60 s, 24x7, 2 Kite calls each (`/user/profile`, `/trades`) | ~120 Kite calls/h all night, ~5,800 per weekend |
| 4 | G3 insight | `insight_data/chain.py:832-871` (`option_quotes`, `OPTION_QUOTE_TTL` 10 s, `_recent_quote` 60 s) | Option quotes ignore quiet_since: refetch every 10 s off-market, block readers up to 2 s, 503 when logged out instead of Friday's last quote | ~360 Kite `/quote`/h per active contract set at night (fed by #5, #8, #12) |
| 5 | G5 tracker | `trade_tracker/api.py:89-109`, `trade_tracker/monitor.py` | monitor_quotes loop every 2 s, 24x7, per tracked item (tracker-quote / equity-quote) with no session gate | ~30 reads/min into insight off-market; drives #4 |
| 6 | G3 insight | `insight_data/kite.py:253-268` (`instruments()`), `:135-145`, `:26` | Instrument dump keyed by calendar day: Sat/Sun/holiday never has today's file -> Kite read; logged out -> no fallback to last session's file; no single-flight; rejected-token skip checked before the limiter queue only; rejection memory-only. ROOT CAUSE of the 6-12 s members/catalogue hang after a weekend restart | Catalogue, chains, OI and option validation 503 all weekend after a restart; 6-12 s blocked reads; N duplicate 3.5 MB NFO downloads per day logged in |
| 7 | G6 orch workers | `orchestrator/risk_budget_router.py:72-95`, `capital_snapshot.py:66-73,112-122` | Capital snapshot calls Kite margins every 60 s from IST midnight until the "pre-open" read is stored; per F1 it also stores a "first read" row on Sat/Sun/holiday (and UNKNOWN) at 09:00 | ~60 Kite `/user/margins`/h, ~540 per night every calendar day, ~840 on Muhurat morning; a bogus weekend capital row |
| 8 | G6 orch workers | `orchestrator/ideas/early_exit.py:648-660` -> `liquidity.prefetch_contract_quotes`; `liquidity.py` `quote_freshness` (~815) | Early-exit pass prefetches option quotes every 30 s, 24x7 when any position is open; quote older than 60 s labelled stale even off-market | ~120 batches/h at night; logged-out failures raise night `ideas_quote_batch` incidents (22 Oct 06:12-06:45 evidence); weekend exit values read "N s old" |
| 9 | G8 jobs | `batch_scheduler/runner.py:306,316,325,399,427`; `jobs.py:154` (`night_hold_reason`), `:430` | Holds use the bool calendar (F2): on UNKNOWN / SPECIAL_PENDING weekdays no night hold, no pre-open guard, `in_live_window` False, `seconds_to_night_hold` None -> the 01:30/02:00 backtest chain (up to ~4 h) can run into the session; Kite-heavy catch-ups not deferred | Session-time CPU/Kite contention on every 2027 day until the 2027 calendar lands (F3); login/dependency retries stop at once |
| 10 | G10 web | `lib/data-hub.js:31` `pollPeriod`, `hooks/query-core.ts:122` `periodOf`, `lib/use-shell-status.js:68-71`, `lib/desk-logic/desk-model.js:1488-1511`, `hooks/useMarketInsight.ts:60-110`, `components/market-insight/SmartOiTab.jsx:128,135`, `components/dashboard/useDashboardData.js:43`, `components/alerts-global/useGlobalAlerts.js:236-245` | No poll period looks at the market phase. Shell ~1,200 req/h, Desk ~1,400 req/h, Market Insight ~1,500-1,800 req/h, scan status 360 req/h, all 24x7; SmartOi defaults to LIVE mode at night; owner alerts tab keeps polling while hidden when the push stream is down | ~4,000+ req/h per visible browser at night; dashboard heatmap reads reach Kite quote batches every 60 s off-market |
| 11 | G6 orch workers | `orchestrator/instruments.py:205` (`KITE_FACTS_READY` 08:35), `fresh()` 330-340, `due()` 350-365, worker 410-422 | Contract facts go STALE at every IST midnight and EARLY at 08:35 on every calendar day; weekend reload after token lapse fails and retries every 120 s per underlying | ~30 insight instrument calls/h per underlying all weekend; `lot_size()` -> `CONTRACT_FACTS_STALE`: weekend cards lose sizing with a wrong "stale" reason |
| 12 | G5 tracker | `trade_tracker/personal_trades.py:2196-2199,1106`, `:180` | Off-hours positions sync every 900 s all night/weekend/holiday with ALL_READS (positions + GTTs + fills); `market_open` re-parses `market_calendar.json` on every call | ~12 Kite account calls/h, ~290 per weekend day; logged out re-opens the outage incident each run |
| 13 | G2 server mkt | `server/src/services/data_fetcher.py:134-144,193,427,690,283-297` | Daily candle cache "fresh = newest bar <= 2 calendar days old" and `date.today()` (UTC, F4): Monday and post-holiday reads refetch Kite then Yahoo every read; in session an unfinished day bar is saved and then counted fresh (an 11:00 bar kept as the close); own "15 holidays a year" estimate | 1-2 s per holding/ticker read on Mondays and after breaks; WRONG day closes in holding analysis, analyze_ticker, backtest, scanner |
| 14 | G7 orch ideas | `orchestrator/market_context.py:318-330,346,545-551`; `nifty_context.py:135,194`; `desk_watch.py:342` | Market context `stale = age > 180 s` regardless of phase: NIFTY/BANKNIFTY context STALE all weekend, every staged NIFTY idea's label UNAVAILABLE, Desk shows "Market Insight is stale"; `cache_seconds: 15` -> 4 insight reads per Desk read off-market | Wrong labels all weekend + needless reads |
| 15 | G7 orch ideas | `orchestrator/ideas/service.py:467-476` (`last_completed_session`), `:656-690` | Daily scan fires at `official_close_known_at` (15:35) and stores today's day bar before the CM post-close (15:50-16:00) settles; `refresh_daily` then skips today | Ranking/volume use a partial day bar for the evening and the next pre-open |
| 16 | G2 server mkt | `server/src/services/market_data/dashboard_market.py:97,122`; `controllers/prices_controller.py:62-120` | Dashboard quotes VALID only if <= 60 s old (unless the stream says QUIET): heatmap reads STALE all night/weekend and a minute after the close; price stream always takes a signal-engine lease and sends `ohlcFresh: True` / `KITE_WEBSOCKET` at night | Wrong labels on the main screen; lease and websocket churn at night |
| 17 | G2 server mkt | `server/src/services/broker_positions.py:226-227,274-308`; `market_data/dashboard_market.py:57-75` | Instrument list cached by calendar IST day: refetched every weekend/holiday day; insight down -> catalogue 503 (`broker_controller.py:21`) and price stream "unavailable" though yesterday's list is valid. Members read: memory-only 24 h cache, 10 s niftyindices.com timeout on every restart (being fixed) | Blocked first reads after restarts; 503 off-market |
| 18 | G4 signals | `signal_engine/collector.py:788-799` (`_supervise`) | KiteTicker started at any hour; expired token -> ~4 websocket handshakes/h all night/weekend + `kite_session_invalid` noise; valid token -> an idle socket open all evening | Kite handshakes and log noise off-market |
| 19 | G9 ops | `scripts/market_hours_guard.py:49-75`, `deploy/docker/MarketHoursHold.ps1:23-36,90-123`, `scripts/mm_policy.py:126-138`, `deploy/docker/ops.conf:13-14` | Change freeze coded three times with own weekday + holiday + IST-by-hand rules and fixed 08:15/15:45; only `watchdog.py:1112` uses the schedule. On Muhurat a full deploy/gate is allowed 13:00-14:05 (no lead); "15:45 IST" printed as the freeze end (`mm.ps1:333,343`, `hotfix-check.sh:40,87`, `DeployEvidence.ps1:239`, `hotfix_plan.py:345`) while Muhurat ends 15:50 | Cold services at Muhurat pre-open; three rules to drift |
| 20 | G8 jobs | `batch_scheduler/loop.py:78-81,98-101,139-142`; `batches.yaml:68`; `scripts/live_session_recorder.py:189` | Loop day rule is `weekday() < 5 or special_session` (not holiday-aware): on weekday holidays the recorder polls decisions every 60 s 08:50-15:35 and writes a `live_sessions/<holiday>/session_log.jsonl`; the day hold blocks catch-up all holiday. Recorder stops 15:35, before the 15:40 F&O close, every CAS day; on Muhurat it starts 5 h early | Last 5 min of F&O events never recorded; a fake "session" log on holidays |
| 21 | G7 orch ideas | `orchestrator/ideas/service.py:53` (`LIVE_SESSIONS`), `:808-809`; `session.py:164` | CLOSING_AUCTION (15:15-15:40, F&O still trades) is excluded from the live passes, so ACTIVE option ideas get no stop/target/trail tracking in the last 25 min. The session.py docstring says the exclusion is deliberate for entries; confirm the monitor covers exits before changing | Possible missed or late exit events daily (confirm first) |
| 22 | G9 ops (aiad) | `ai/src/aiad/core/warm.py:51-55,86-103`; `providers/ollama_provider.py:105-108`; `deploy/docker/watchdog.py:326,388-425` | Historical finding, resolved by G9: AIAD once used its own 08:55-15:45 market window and weekday check unless the Start AI hint arrived. A weekday holiday could hold the GPU ~5.75 h; Muhurat could trigger 30 min keep-alive and reload every 10 min (`AI_WARM_RETRY_S`). The caller now supplies the verified session end. | Historical impact: GPU held on holidays; model reload churn on Muhurat |
| 23 | G1 server | `server/src/services/live_prices_service.py:215-260` | Holdings prices: off-market re-parses every holding's 5-year candle JSON every 5 s per portfolio socket; 09:00-09:15 and after the close serves `offline_close` (often the previous day per #13) labelled historical | CPU/disk every 5 s per tab; portfolio a day off after the close |
| 24 | G4 signals | `signal_engine/scanner.py:27,72,134,277`, `filters.py:36`, `bars.py:33,89`, `service.py:86,313,316,355,370,489,620`, `leases.py:131`, `config/signal_engine.yaml:42-43,96`; `insight_data/history_days.py:54,104` | Fixed 09:15 anchor / 09:30 ORB end / `(9,16)` rewarm / 08:45-15:40 watch / 09:30-14:30 window: on Muhurat no ORB ever forms, relative volume compares offset 305+ with a normal day (near zero) and then skews the profile; rewarm at 09:16 Sunday clears its flag before any bar, so a late Muhurat login never rewarms | Muhurat signals silently wrong/empty; next sessions' volume profile distorted |
| 25 | G7 orch ideas | `ideas.yaml:121-123`, `index_plan.PLAN_AT time(9,30)`, `staged.py:274,354`, `desk_watch.py:465`, `premarket_plan.py:485-517`, `premarket_plan_router.py:100-108`, `session_mode.py:15-19,38` | Muhurat: no staged watchlist, no NIFTY plan, `staged.py:274` `max()` of an empty opening-range list raises ValueError (latent); premarket plan: weekend bias "not today" stale, "set at 09:30" message on weekends, evening recap visible from literal 15:30; session_mode PRE_OPEN from 08:00 (Muhurat: 08:00-14:05) | Silent empty special session; wrong weekend labels |

Further items (lower cost) are in each group below.

## Work groups (disjoint files; one agent each)

### G1 - server: Kite account loops
Files: `core/server/src/services/trade_journal.py`, `holdings_sync_service.py`, `live_prices_service.py`,
`kite_auth_service.py`, `core/server/src/controllers/news_controller.py` (only `ws_portfolio`), `zerodha_service.py`
(log level only).
1. #3 fill capture: run `capture()` while `ms.bars_final_at(now)` is None, plus one run once it turns non-None
   (mark the day done); otherwise wait until `session_open_at(next_session(today))`; 5 min on an unverified day.
2. #2 holdings: cache failures by credential fingerprint; off-market (`bars_final_at(now)` not None) reuse the
   snapshot until `quiet_since` changes (one sync per quiet spell); `ws_portfolio` ~60 s off-market.
3. #23 live prices: one day-close read once `bars_final_at(now, day_bars=True)` is set, memoised per
   `quiet_since` value.
4. Low: `kite_auth_service.py:37-90` cache rejected tokens until the credentials change, back off unreachable;
   `:113` `hour < 6` is the broker's token reset (Kite fact, keep but document).

### G2 - server: market data reads
Files: `core/server/src/services/data_fetcher.py`, `candle_sync.py`, `broker_positions.py`,
`market_data/dashboard_market.py`, `controllers/prices_controller.py`, `controllers/broker_controller.py`,
`controllers/session_controller.py`, `ticker_intelligence_service.py`, `chart_history_service.py` (line 720/751
only), `market_state_service.py` (line 139 only), `market_data_service.py`, `decision_evidence_service.py`.
1. #13 data_fetcher and `candle_sync.py:294-312,385`: expected last bar = `quiet_since(now).date()` when quiet,
   else `previous_session(today)`; never write a day bar while `bars_final_at(now, day_bars=True)` is None; replace
   `_count_expected_bars` with a schedule session count; IST date instead of `date.today()` (F4). `candle_sync`
   docstring claims an APScheduler that does not exist.
2. #16 dashboard_market quotes: when `bars_final_at(now)` is set and the quote is from that session, VALID with
   "close <date>"; 60 s rule only in session. prices_controller: off-market one snapshot packet, `ohlcFresh: False`,
   no lease.
3. #17 broker_positions: cache by session day (`previous_session(today, inclusive=True)` on non-trading days,
   labelled `as_of`; fail closed only on UNKNOWN). Members: persist last good list, serve at once, refresh in the
   background once per session day (in progress elsewhere; coordinate).
4. `ticker_intelligence_service.py:3178-3213`: startup full scan only if the last scan is older than
   `quiet_since(now)`; post-close scan at `bars_final_at`, not the first post_close minute; `:2405` reuse snapshot
   when `analyzed_at >= quiet_since(now)`.
5. `chart_history_service.py:720` opening range `(9*60+15)*60` -> `session_open_at(day, "CM_CAS")`; `:751` "1D =
   last 4 days" -> `previous_session`; `INTERVAL_MINUTES['day']=375` -> `session_minutes`.
6. `session_controller.py:90-110`: `is_trading_day` first ("no session today"), stop = schedule close + offset
   (Muhurat 15:50), drop the "08:50" text literal.
7. `market_state_service.py:139` `dtime(9,0)` -> CM pre-open start from `window(day, "CM_CAS", "preopen")`
   (ratchet entry goes away).
8. `market_data_service.py:48` (300 s) key on `quiet_since`; `broker_controller.py:247` IST date.

### G3 - insight_data: instruments, option quotes, labels
Files: `core/insight_data/kite.py`, `chain.py` (option_quotes and last_sessions only), `signals.py`,
`history_days.py` (54/104), `options.py` (75), `core/stream_quote.py`, `core/index_constituents.py`.
1. #6 `instruments()`: key by `quiet_since(now).date()` when quiet, else today IST; on Kite error serve newest
   on-disk file labelled with its date; single-flight per exchange; re-check `_rejected` after
   `kite_limiter.acquire`; persist the rejection fingerprint; replace the former 08:35 readiness cutoff with "before
   today's pre-open start keep the last session's file".
2. #4 option_quotes: store the wall time with each body; use `serve_window(built_wall, OPTION_QUOTE_SERVE_STALE,
   quiet_since(now))`; do not refetch a body built after `since`.
3. `signals.py:635`: in session past `stale_after_seconds` the label is `KITE_CLOSED` "Kite is closed" - should be
   STALE; pick CLOSED from `quiet_since`, STALE from age (as `label_chain`).
4. `stream_quote.py:56`: LIVE only while `quiet_since(now)` is None; after the F&O close (CM post-close packets
   15:40-16:00) QUIET "last trade HH:MM" (wrong "live" label ~20 min a day).
5. `chain.py:494` last_sessions: use `quiet_since(now).date()` as the last completed session when quiet.
6. `options.py:75` fallback `time(15,30)` fails open; return None (unknown).
7. `history_days.py:54` `SESSION_OPEN (9,15)` -> `open_time(day,"CM_CAS")` (wait for F5 Kite anchor evidence).
8. `index_constituents.py:159` IST date (F4).

### G4 - signal_engine
Files: `core/signal_engine/collector.py`, `service.py`, `scanner.py`, `filters.py`, `bars.py`, `leases.py`,
`validation.py`, `core/config/signal_engine.yaml`.
1. #18 `_supervise`: do not start the ticker port while `quiet_since(now)` is set and the next pre-open is far;
   `_session_tick` starts it from the pre-open lead.
2. #24 anchors: `session_window(day)[0]` / `open_time(day,"CM_CAS")` for `orb_end`, minute offsets, relative
   volume, reconcile/backfill starts (`service.py:370,489,620`, `leases.py:131`); rewarm at `open_time + 1 min`
   (`service.py:355`); `watch_from`/`idle_after` (`service.py:313,316`, yaml 42-43) -> pre-open start minus lead
   and `close_time(day,"FO")`; `RETRY_WINDOW ((8,30),(15,45))` (`service.py:86`) -> schedule; yaml window
   09:30-14:30 (line 96, read by `orchestrator/signal_router.py:139-151`) -> anchors "CM_CAS.open+15m".."FO.close-70m"
   (coordinate with G7 for signal_router.py). `bars.py:89` bucket anchor only after F5 verification.
3. `validation.py:128,152` expiry weekday from `weekday()`: take from instrument expiry data (contract rule).

### G5 - trade_tracker
Files: `core/trade_tracker/api.py`, `monitor.py`, `personal_trades.py`, `order_history.py`.
1. #5 monitor_quotes: when `quiet_since(now)` is set and the item's `last_observed_at >= since`, skip.
2. #12 off-hours sync: on WEEKEND/HOLIDAY (`day_state`), or once `last_sync_at >= quiet_since(now)`, skip until
   the next pre-open unless requested; cache `market_open`'s calendar by mtime (or use `market_schedule.load`).
3. `order_history.py:159-163`: `final=True` only when `now >= bars_final_at(now, day_bars=True)` (~16:05), not
   the end of the trading window (~15:40).
4. `monitor.py:57` INTRADAY ends at the calendar date change; use `close_time`. `personal_trades.py:175-176` env
   overrides of session open/close: delete or route through the schedule.

### G6 - orchestrator: background workers that call out
Files: `core/orchestrator/risk_budget_router.py`, `capital_snapshot.py`, `instruments.py`,
`ideas/early_exit.py`, `ideas/liquidity.py`, `ideas/picks.py`.
1. #7 capital snapshot: `is_trading_day(today) is not True` -> return and sleep to the next session's pre-open;
   before the pre-open sleep to `sched.at(today, preopen)`; `_first_read` requires a trading day.
2. #8 early exit: when `quiet_since(now)` is set skip the prefetch, serve last good values "last close";
   `quote_freshness`: a quote at/after `quiet_since(now)` is CLOSED, not stale.
3. #11 contract facts: on non-trading days facts loaded after `previous_session(today)`'s 08:35 are fresh (still
   check nearest expiry); 08:35 boundary only on OPEN days; UNKNOWN fails closed; worker sleeps to the next session.
   `KITE_FACTS_READY` 08:35 is a Kite fact, not a session time: move next to the schedule or cite it.
4. Picks (`picks.py:1066-1076`, 970-994): runs every 15 s 24x7; after the close the scanner is STALE so each pass
   makes up to 15 `/indicators` calls (up to ~3,600 engine reads/h 15:15-24:00). When `quiet_since(now)` is set,
   evaluate once and sleep to the next pre-open.

### G7 - orchestrator: ideas, context, plan, labels, clock seam
Files: `core/orchestrator/ideas/service.py`, `market_context.py`, `nifty_context.py`, `desk_watch.py`,
`premarket_plan.py`, `premarket_plan_router.py`, `session_mode.py`, `session.py`, `ideas/staged.py`,
`ideas/index_plan.py`, `core/config/ideas.yaml`, `batch_health.py`, `backtest_freshness.py`, `signal_router.py`,
`observed_signals.py`, plus the clock-bypass list; `core/orchestrator/tests/test_t492_session_time_literals.py`.
1. #15 daily scan: `last_completed_session` returns today only once `now >= bars_final_at(now, day_bars=True)`.
2. #14 market context: `q = quiet_since(now)`; if `q` and `as_of >= q` not stale, label "market closed, last
   close data", keep until the next pre-open; same in `nifty_context.context_view` (194) and `desk_watch.py:342`.
3. #21 CLOSING_AUCTION exit tracking: confirm with the monitor; if uncovered, run ACTIVE-idea exit tracking while
   `sched.in_continuous(now, "FO")`; entries stay on LIVE_SESSIONS.
4. #25 premarket plan: bias day vs `previous_session(today, inclusive=True)`; plan message only on trading days;
   recap `visible = quiet_since(now) is not None` (drop `15*60+30`, lines 508/517); recap date = last completed
   session; `outcomes()` walk -> `previous_session`. `session_mode.py:15-19,38` PRE_OPEN only for the schedule's
   pre-open. Muhurat staged/plan times (`ideas.yaml:121-123` 09:45/14:30/15:00, `PLAN_AT 09:30`, `staged.py:274
   time(9,45)` [ValueError on empty list], `:354 time(9,20)`, `desk_watch.py:465 time(9,45)`,
   `observed_signals.py:49` / `signal_router.py:151 dtime(14,30)`): anchors via `resolve_time`
   ("CM_CAS.open+30m" ...) or an explicit "special session: not run" label.
5. `nifty_context.py:30` `PRE_BREAK_NOTICE_AT time(15,15)` -> `window(day,"INDEX","frozen")[0]`;
   `session.py:92` `_EXPIRY_CAUTION_END time(11,0)` -> open + 105 min; `session.py:220` 09:15 fallback.
6. `batch_health.py:235,295`, `backtest_freshness.py:197`: use `ExchangeCalendar.answer()` and show UNKNOWN (now
   UNKNOWN reads "not a trading day, no batch expected").
7. Policy flag (owner): Mon 9 Nov previous-day levels come from the ~1 h Muhurat session (`service.py:824-841`).
8. Clock seam: IST decisions that bypass `clk` (replay/sandbox sees real time): `premarket_plan.py:575,604,657,662`,
   `premarket_plan_router.py:92,101,106`, `market_context.py:338,548`, `decision_scheduler.py:100,104,186-188`,
   `pipeline.py:207,397,511`, `tracker_quotes.py:25`, `session_mode.py:24`, `signal_router.py:238`,
   `observed_signals.py:357`, `risk_budget_router.py:61,75`, `ban_list.py:100,275,323`, `ideas/levels.py:169,230,341,352`,
   `ideas/router.py:938,980,1030,1720,1799,1977`, `api.py:551` (own IST offset),633,693,813,958,1171,
   `why_quiet.py:113,124`, `forecast.py:221,286`. (Split with G6 for the two files it owns.)
9. LAST, after G1-G9 land: widen the T-492 ratchet (F6): all mia packages + aiad + deploy + scripts + YAML,
   arithmetic and tuple forms, `weekday() < 5` outside market_schedule. Never weaken it.

### G8 - batch scheduler, night/evening jobs, data quality
Files: `core/batch_scheduler/runner.py`, `jobs.py`, `loop.py`, `retry_policy.py`, `core/config/batches.yaml`,
`core/config/backtest.yaml`, `core/replay_lab/backtest/data.py` (508-517 only), `core/replay_lab/replay_ideas.py:175`,
`core/data_quality/validate.py`, `core/market_events/ban_retry.py`, `core/strategy_lab/user_replay.py`,
`scripts/live_session_recorder.py`.
1. #9: pass `self.calendar.answer` (tri-state) to `night_hold_reason`, `night_hold_starts`,
   `night_start_decision`; `in_live_window` = `market_schedule.quiet_since(now) is None` (09:00 pre-open to F&O
   close, Muhurat included, UNKNOWN fails closed). This removes the separate fixed 09:15 start (jobs.py:157, yaml:39).
2. #20 loop: recorder gate `is_trading_day(day) is True`; holds use `may_be_session`; recorder window
   `resolve_time("CM_CAS.open-25m")` .. `resolve_time("FO.close")` passed as `--stop` (recorder default 15:35).
3. `batches.yaml:56-68` slots 16:00/16:20/16:45/20:00, day_hold 08:45, retry_hold 08:15: parse with
   `_time_or_anchor` (e.g. "CM_NONCAS.close+30m", "CM_CAS.open-30m").
4. Login-needed retry only at the next fixed slot (`retry_policy.py:25-27`, `runner.py:502-505`): a login at 20:05
   waits to 01:30; run one pass when `/var/lib/mia/insight-session/session.env` changes while LOGIN_NEEDED is open.
   `backtest_tail` sits after `minute_history` (90 min) and `session_options` (60 min) in the 16:20 pass and can hit
   its 17:00 finish-by having fetched nothing: order it first or give it its own pass at `bars_final_at(day_bars)`.
5. Backtest blackout: the former weekday list (`backtest.yaml:48-49`, `data.py:508-517`, `replay_ideas.py:175`) is
   removed; `is_trading_day(day) is not False` and the session anchors now define the window. The scheduler's parsed
   the scheduler's parsed night weekday list (jobs.py:178) was unused; keep only the calendar-based rule.
6. `data_quality/validate.py:10,61-63,139` `SESSION_OPEN time(9,15)` / `9*60+15`: Muhurat day marked INCOMPLETE
   (~305 "missing" bars) and 15m bars SUSPECT; use `open_time(day, segment)`.
7. `ban_retry.py:21` "16:00" cutoff -> anchor; `user_replay.py:41` own FREEZE (08:15,15:45) -> the one freeze rule (G9).

### G9 - deploy, freeze, Windows tasks, AIAD timers
Files: `scripts/market_hours_guard.py`, `scripts/mm_policy.py`, `deploy/docker/MarketHoursHold.ps1`,
`deploy/docker/ops.conf`, `deploy/docker/Install-*.ps1`, `deploy/docker/Volume-Copy.ps1`, `scripts/mm.ps1`
(text only), `scripts/hotfix-check.sh`, `deploy/docker/DeployEvidence.ps1`, `scripts/hotfix_plan.py`,
`deploy/docker/watchdog.py`, `ai/src/aiad/core/warm.py`, `ai/src/aiad/providers/ollama_provider.py`,
`ai/src/aiad/api/app.py`, `ai/src/aiad/news/job.py`, `ai/src/aiad/api/operations_summary.py`.
1. #19 one freeze rule: anchors `FREEZE_START=CM_CAS.open-60m`, `FREEZE_END=FO.close+5m` via `resolve_time`, hold
   `max(end, session_span end)` on a special day; `mm_policy.is_trading_day/previous_trading_day` ->
   `may_be_session`/`previous_session`; PowerShell reads exported `session_days.json`, not a regex YAML parser and
   `AddMinutes(330)`; print the computed end, not "15:45".
2. `Install-MorningCheck.ps1:22` Mon-Fri 08:30 trigger: Muhurat Sunday check never runs. Daily triggers (script
   already skips closed days) and fire at `open_time - 45m`.
3. Windows tasks assume host clock = IST (`Install-NightlySnapshot.ps1:14` 04:30, `Install-DailyCleanup.ps1:10`,
   `Install-VolumeCopies.ps1:22`, `Install-ImageScan.ps1:11`): register in UTC from IST or assert host TZ.
   `Volume-Copy.ps1` after-close copy runs on weekends/holidays (two identical copies with keep_days 2).
4. #22 AIAD keep-alive: caller passes the session end (watchdog `ai-router warm --until HH:MM` from
   `session_span`; Start AI relay sends the span end); unknown day = idle keep-alive; delete the weekday fallback,
   AIAD's separate market-window setting, the watchdog's fixed 08:55-15:45 window, and its weekday fallback
   (`watchdog.py:1127`) are retired.
5. AIAD news every 15 min 24x7 (`news/job.py:27-30,94-101`, ~2,300 fetches/day, 2/3 off-market; no GPU): 60 min
   off-session using the day answer MIA already pushes (T-1271) or a read-only `session_days.json` mount; keep 15
   min when unknown (news is not a gate).
6. `operations_summary.py:205-206` reports an evidence-intake cadence of 120 s that nothing runs (retired WSL
   timer): separate ticket, wrong status text.
7. IST by hand (+5:30 / 330): `AiMode.ps1:55`, `Scan-Images.ps1:32-33`, `Migrate-ToVolumes.ps1:68`,
   `watchdog.py:329,1291`, `market_hours_guard.py:30`, `perf_capture.py:36`, `volume_copy.py:54`,
   `live_session_recorder.py:27`, `data_backup/storage_survey.py:39`, `scripts/tasks.py:57,415` (formatting,
   low; use ZoneInfo).

### G10 - core/web polling and dates (Codex lane; Claude review)
Files: `core/web/hooks/query-core.ts`, `core/web/lib/data-hub.js`, `core/web/lib/use-live-query.js`,
`core/web/lib/personal-poll.js`, `hooks/usePersonalTrades.ts`, `lib/use-shell-status.js`,
`lib/desk-logic/desk-model.js`, `desk-review.js`, `desk-ai.js`, `desk-poll.js`, `components/desk/*`,
`hooks/useMarketInsight.ts`, `components/market-insight/SmartOiTab.jsx`, `OiAnalyticsTab.jsx`,
`components/dashboard/useDashboardData.js`, `components/alerts-global/useGlobalAlerts.js`, `coordinator.js`,
`components/chart/LiveChart.jsx`, `PairedChart.jsx`, `live-candle.js`, `hooks/useNews.ts`,
`useContractQuickView.js`, `lib/ban-list.js`, `Strip.jsx`, `alert-box.js`.
1. One helper `sessionPeriod(ms, session)` in query-core used by `periodOf`, `pollPeriod`, `liveQueryOptions`:
   OPEN/PRE_MARKET -> ms; closed after `bars_final_at` / weekend / holiday -> max(ms, 15 min); unknown -> ms.
   Phase from the shell's `sessionMode` (server) or `phaseAt` over `schedule.session_days`; re-arm at
   `opens_in_seconds` as `use-shell-status.js:85-93` does. Covers #1 (no prices poll off-market, positions 15
   min), #10 (shell, Desk SOURCES, Insight, scan status, charts, quick view, news 5 min). `Strip.jsx:32` and
   `alert-box.js:83` stale thresholds must use the effective period or every weekend shows amber/"stale".
2. SmartOi default mode from `is_market_open` (as PriceVsOi); hidden-tab alerts polling off-market at
   `PUSH_SAFETY_MS`; dashboard heatmap/indices read once after `bars_final_at` on a closed day.
3. Own day rules: `desk-model.js:1025-1060` weekday + holidays (Muhurat missing from next-session and DTE: Fri 6
   Nov carry says "Next session Mon 9 Nov") -> `nearestSession`/`dayStatus` from `components/dashboard/schedule.js`;
   `ban-list.js:51-56` 16:00 roll + weekend skip -> `nearestSession(schedule, today, 1)`; `desk-review.js:617-620`
   UTC "yesterday" + weekend skip -> `nearestSession(schedule, istToday, -1)`.
4. Times: `OiAnalyticsTab.jsx:12-14,27,50` axis 09:15-15:40, drops after 15:45 -> `tradingWindow(schedule,
   day)`; `live-candle.js:16-20`, `desk-review.js:627` 09:15 anchor (after F5 evidence); `desk-ai.js:59-63,199`
   `afterClose` 15:30 literal appears dead - confirm and delete.

## Places that keep their own time rule (consolidated)

Weekday / holiday rules outside market_schedule: `core/batch_scheduler/loop.py:81`, `scripts/market_hours_guard.py:72`,
`deploy/docker/MarketHoursHold.ps1:96-101`, `scripts/mm_policy.py:129,132-138`, `deploy/docker/watchdog.py:1127`,
`ai/src/aiad/core/warm.py:88`, `core/replay_lab/backtest/data.py:514`, `core/replay_lab/replay_ideas.py:175`,
`core/web/lib/desk-logic/desk-model.js:1025`, `core/web/lib/ban-list.js:55`, `core/web/lib/desk-logic/desk-review.js:619`,
`core/server/src/services/data_fetcher.py:283-297` (holiday estimate), `core/signal_engine/validation.py:128,152` (expiry weekday).

Fixed session / market times outside the schedule (beyond the T-492 allowlist): `server/.../chart_history_service.py:720`
(9*60+15), `session_controller.py:96-103` (15:35, 08:50 text), `market_state_service.py:139` (allowlisted 09:00),
`kite_auth_service.py:113` (hour<6, Kite fact), `insight_data/kite.py:26` (08:35), `insight_data/api.py:395,401`
(06:00, 07:35, Kite facts), `insight_data/history_days.py:54`, `insight_data/options.py:75` (allowlisted, fails open),
`signal_engine/scanner.py:27,72,134,277`, `filters.py:36`, `bars.py:33,89`, `service.py:86,313,316,355,370,489,490,620`,
`leases.py:131`, `config/signal_engine.yaml:42-43,96`, `orchestrator/instruments.py:205` (08:35),
`session_mode.py:15-19`, `session.py:92,220`, `nifty_context.py:30`, `premarket_plan.py:508,517`, `staged.py:274,354`,
`desk_watch.py:465`, `observed_signals.py:49`, `signal_router.py:151`, `index_plan.py` PLAN_AT, `replay_check.py:33`
(08:15/15:45), `storage_view.py:38` (10:00/16:00), `config/ideas.yaml:121-123`, `batches.yaml:39,56-68`,
`backtest.yaml:48`, `deploy/docker/ops.conf:13-14`, `MarketHoursHold.ps1:91`, `data-volumes.json:39-40`,
`strategy_lab/user_replay.py:41`, `data_quality/validate.py:10,63,139`, `scripts/live_session_recorder.py:189`,
`market_events/ban_retry.py:21`, `deploy/docker/watchdog.py:326`, `ai/.../warm.py:51-55` (the retired AIAD-local session window),
`scripts/dev-replay-day.ps1:26-27`, `core/web/components/market-insight/OiAnalyticsTab.jsx:12-14`,
`core/web/components/chart/live-candle.js:16-20`, `core/web/lib/desk-logic/desk-ai.js:63`, freeze-end text
(`mm.ps1:333,343`, `hotfix-check.sh:40,87`, `DeployEvidence.ps1:239`, `hotfix_plan.py:345`).

Freshness by age alone (no phase): `dashboard_market.py:97,122` (60 s), `market_context.py:346` (180 s),
`liquidity.quote_freshness` (60 s), `data_fetcher.py:134-144` (2 calendar days), `candle_sync.py:385` (calendar
days), `chain.py:832-871` option quotes (10 s / 60 s), web `Strip.jsx:32`, `alert-box.js:83` (multiples of the poll).

Calendar-day cache keys (should be session-day): `insight_data/kite.py:258`, `server/.../broker_positions.py:226`,
`orchestrator/instruments.py` `fresh()`, `capital_snapshot.stored_today`.

## Already correct (not to touch)

insight_data chain/indices/quotes/history_days caches and `warm_chains` (quiet_since); recorder `snapshots.py:386`;
`quote_tape` live-only; chart_history_service bars_final_at; backtest_tail and backtest coverage; batch job due-times
are anchors and night jobs never run twice over a weekend; ban-list download holiday- and Muhurat-aware; watchdog
freeze and AI warm decision via `session_span`; decision scheduler idle on CLOSED/HOLIDAY/UNKNOWN; ideas entry passes
gated on `_live`; monitor quote labels and tracker quote endpoints; market_status data_status; alert expiry anchor;
`MarketSessionEngine` windows; web: hidden-tab pause, one leader tab, shell index cadence from the server session,
IndexSpark, `schedule.session_days` phase incl. specials, `trading-window.js`, `ageOf` with `closed`, LiveChart
LIVE->CLOSED, Personal closed trades poll only in session; server: market_state_service, trade_journal report freeze,
system_controller AI warm relay, AI status / news caches (not market-bound).

## Sequencing notes

* G3 #6 is the root cause of the members/catalogue hang being fixed now: give it to the same agent or merge first.
* F3 (2027 holiday list) is not code: NSE publishes the list in December; it turns every F2 bug live on 1 Jan.
* F5: get a primary source (Kite/NSE) on Muhurat candle anchoring before G4/G10 change bucket anchors.
* G7 item 9 (ratchet widening) runs last so it locks in the other groups' removals.
