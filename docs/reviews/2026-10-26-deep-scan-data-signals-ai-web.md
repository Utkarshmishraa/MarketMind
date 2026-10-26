# Deep scan 26 Oct 2026 — market data, live signals, AI, web logs

Scope: market-data (`insight_data`), live-signals (`signal_engine`), the AI container (AIAD) and the web server's own
answers, for the trading session of Mon 26 Oct 2026 (times IST). Read-only evidence:

- Container stdout (`docker logs --since 12h`) covers only the time after the 15:51 redeploy (the session's containers
  were replaced); the AI container has 2 lines. So the session itself was read from the Operations store: a read-only
  `docker cp` copy of `orchestrator-observability.sqlite3` (1.41 M events, 182 k today) and of AIAD's `aiad.sqlite3`.
- GET reads through http://127.0.0.1:4000: `/api/operations/{board,summary,slow,events}`, `/api/system/status`.
- `local-data/docker/watchdog/incidents.jsonl`, `local-data/perf-probe/latest.json`.

Already ticketed and not repeated here: T-1976 (history limiter at the ceiling), T-1993 (PDC mismatch, 636 lines
today), T-1955/T-1957/T-1961 (slow APIs), T-2053 (history calls after the close; evidence added), T-1970 (news tags).

## Findings

| # | Issue | Evidence (26 Oct, IST) | Root cause (code) | Fix | Severity | Ticket |
|---|---|---|---|---|---|---|
| 1 | A one-off Kite 403 is reported as "session expired" | 29 single `/quote` 403s 11:28-15:37 (~30 ms each) between 200s with the same token; `snapshot_failed ... Kite session expired` x13; market-data `/api/market/option-quotes` 503 x17 and `/api/market/quotes` 503 x5 to decisions (liquidity, market context) | `mia/insight_data/kite.py` `_get`: every 403 became `SESSION_EXPIRED` / `TOKEN_EXPIRED` (503 + Retry-After + kite-login tag), although only a TokenException is the session | Only TokenException (or an unreadable body) is `TOKEN_EXPIRED`; any other 403 is `REFUSED` (HTTP 502) with Kite's error type + message; `kite_market_request` events carry `error_type`, so the next 403 names its cause (the cause of today's 403s is unknown until then) | P1 | T-2064 IN REVIEW |
| 2 | Option quotes never came from the stream | 3,688 `watch_subscription_changed` lines: contracts added, dropped 30 s later, re-added on the next read (1-minute and 5-minute cycles); 2,664 REST `/quote` calls by orchestrator-liquidity for 2,673 option-quotes reads; option-quotes p50 1.65 s, p90 2.0 s in session (T-1967) | `mia/signal_engine/collector.py` `WATCH_LEASE_S = 30` is shorter than its readers' cadence (liquidity check 60 s, Desk contract pass 5 min), so every read found a just-subscribed contract with no tick and fell to Kite REST | Lease 330 s (5-minute pass + margin, inside ws.watch_max 1000; peak watched today 373) | P1 | T-1967 IN REVIEW |
| 3 | Index option contract facts EARLY 08:35-09:00 | T-1950 (live 08:45); Friday's list read from disk at 06:50 reported as `kite_fetched_at 06:50` | `insight_data.kite.instrument_day` used the quiet-spell day (switches at the 09:00 pre-open) while decisions wants a list from 08:35; the disk read stamped `fetched_at = now` | One rule `market_schedule.instrument_list_day` (today from `INSTRUMENT_LIST_READY` 08:35 on an OPEN day; Kite: fetch "ideally at around 08:30 AM", kite.trade/docs/connect/v3/market-quotes, read 26 Oct); a disk list carries its file time; a Kite answer identical to the previous session's list is served as that day's and never stored as today's (retry after 60 s) | P1 | T-1950 IN REVIEW |
| 4 | A restart in session blocks live-signals for 8-27 s and signals for 7-8 min | Restarts 10:33 / 14:05 (hotfix deploys); `session_started` 10:41:33 (1,156,950 ticks replayed) / 14:13:09 (3,946,502); Tracker `personal_tick_stream_down ReadTimeout` at 10:41:33, 14:12:51, 14:13:03; 430 `incomplete_bucket` and 546 re-logged `volume_glitch` per restart; AIAD refused a Desk explain at 10:41 (host CPU 98 %) | `mia/signal_engine/service.py` `start_session` runs `collector.recover()` synchronously on the event loop after a serial per-symbol warm-up | Plan: chunked replay that yields to the loop with the live pump paused (order kept); serve ticks from the watch book meanwhile; replays do not re-log | P1 | T-2067 TODO |
| 5 | Auction ticks counted as volume glitches | `volume_glitch` outside replays only 09:00:23-09:15 (543 lines, counts up to 500/symbol) and 15:28 (LT 1,112,179 -> 32,017) | `mia/signal_engine/bars.py` `_volume_delta` treats any decrease as a feed glitch and keeps the high-water mark; auction volume is probably indicative (unverified) | Plan: verify from NSE/Kite primary sources, then set the baseline from the auction match only; compare the 09:15 bar volume with Kite | P2 | T-2068 TODO |
| 6 | Library ERROR at our own WebSocket stop | `kiteconnect.ticker` ERROR "Connection closed: None - None" 15:40:00, 0.05 s after `ws_idle_market_quiet`; the session's only live-signals ERROR | pykiteconnect `KiteTicker._on_close` always logs ERROR | One-shot filter armed by `KiteTickerAdapter.stop` (disarmed by `start`); `ws_disconnected` still records it; an unexpected close keeps its ERROR | P3 | T-2065 IN REVIEW |
| 7 | Browser 5xx during in-session restarts (web) | ~60 CLIENT 5xx, all at 10:33:13-27, 11:44:37-52, 14:05:39-14:06:04 (+3 singles); no upstream 5xx then | the web proxy answers 502/503 while an upstream container restarts (no retry) | Ticket only (web is Codex's area): one retry of an idempotent GET on connection refused | P3 | T-2069 TODO |
| 8 | History calls after the close | historical 15:40-16:30: orchestrator-candles 1,559, backtest 1,183; 16:30-17:00 replay-lab 2,219, backtest 1,393 (83 % of the limit) | known | evidence added | P1 | T-2053 |

## Checked, no new issue

- **Kite session / stream:** one WebSocket connect per start (08:45, 10:33, 14:05), 0 reconnects, 0 `pinned_subscription_missing`,
  `ws_idle_market_quiet` at 15:40 as designed. Pre-login 06:48-07:16: market-data chain warm-up, option chain, history and
  the server's margins answered "not logged in" (Kite login 07:24); expected.
- **market-data 5xx:** only the items above, one Kite 502 on history at 16:07 (Kite's), and 06:48-07:16 pre-login.
  `snapshot_minute_missed` once (14:06, the restart minute).
- **AI (AIAD):** 432 requests today; 3 unavailable (2 CPU-load admission refusals at 10:41 and 16:20 with the host CPU at
  98-99 %, 1 explain answer rejected by the stop-level validator); explain validation 4 pass / 5 fail today (the 7-day
  30 % pass rate is mostly 22 Oct's 137 failures; T-499/T-508 cover the validator). No queue backlog, p95 5.5 s.
- **Web:** no 5xx outside the restart windows; slow pages already in T-1955/T-1957/T-1961/T-2053.

## Needed outside this batch's files

- `mia/orchestrator/instruments.py` `KITE_FACTS_READY = dtime(8, 35)` duplicates `market_schedule.INSTRUMENT_LIST_READY`;
  `ContractFactsStore._boundary` should call `market_schedule.instrument_list_day` and the constant be deleted
  (orchestrator area).
- `mia/orchestrator/ideas/ws_quotes.py` docstring still says the read "leases the contracts on it for 30 s".
