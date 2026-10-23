# Every Kite call path, measured (T-1520, 23 Oct 2026)

Owner ask (23 Oct 2026, 23:25 and 23:30): one market-data owner so no data is fetched twice; "optimise our data layer so
it keeps fetching and data is passed to other services, no direct Kite call". This page is stage 1: what calls Kite
today, how often, and what read replaces each path that is not the data-layer gateway (`mia/insight_data`). The plan
for moving them is [market-data-owner.md](market-data-owner.md); the guard that keeps the list from growing is
`tests/ops/architecture/test_kite_gateway.py` (exceptions in `docs/architecture/owners.yaml` -> `kite_gateway`).

## Sources and method

- 23 Oct after-close volume backup `local-data/volume-backup/2026-10-23` (read-only, `mode=ro&immutable=1`):
  `orchestrator-observability.sqlite3`. Market-data records every Kite REST call it makes as `kite_market_request`
  (endpoint family, status, duration, caller tag; **not sampled**): those counts are exact. Route logs (`http_request`)
  are a 25 % sample that over-samples slow requests, so they are used only to split a caller's exact total across its
  routes (share of the joined sample), never as totals.
- The server's own Kite REST reads (positions, orders, GTTs, trades, margins) are not logged per call. They are
  estimated from the server's route counts (sample x4) and each route's cache rule in the code; marked "est.".
- Session = 09:15-15:30 IST. Scripts: session scratchpad `t1520/m2.py`, `m4.py`, `m8.py` (T-1429 method: `t1429/`).
- Kite limits per endpoint class (one API key for every service): quote 1/s, historical 3/s, other 10/s
  (https://kite.trade/docs/connect/v3/exceptions/, retrieved 2026-10-23; now in `mia/config/kite_limits.yaml`).

## Totals, 23 Oct (IST day)

| Endpoint class | Kite calls (day) | in session | busiest minute | latency p50 / p99 |
|---|---:|---:|---:|---:|
| historical (`/instruments/historical`) | 41,271 (55 failed: 41 x 403, 14 x no answer) | 34,365 | 150/min = 2.5/s, the limiter target (13 minutes at >= 2.33/s) | 53 / 183 ms |
| quote (`/quote`) | 16,103 (200 failed: 175 x 403, 22 x no answer, 3 x 503) | 13,938 | 48/min = 0.8/s, the target | 59 / 136 ms |
| other, market-data (`/instruments/{exchange}`) | 4 | 0 | - | - |
| other, server (positions, GTTs, trades, orders, margins) | est. 17,000-19,000 | est. 16,000-18,000 | - | not logged |
| WebSocket (KiteTicker) | 1 connection, 20 connects (10 reconnects, 7 drops, 6 stale) | - | - | - |

Historical calls per IST hour: 09h 3,099 · 10h 6,264 · 11h 6,155 · 12h 6,123 · 13h 5,181 · 14h 6,148 · 15h 2,908 ·
16h 2,163 · 00-01h (night jobs) 2,689. The history class runs at its limiter target for most of the session: demand,
not the limiter, is what has to fall (T-1429).

## Every call path

`Calls` are 23 Oct, IST day (session in brackets). Replacement = the read that replaces a non-gateway path.

### Through the gateway (market-data, `mia/insight_data`) - stays; the cache is what changes

| Service (caller tag) | module:function -> route | Endpoint | Calls | Cacheability |
|---|---|---|---:|---|
| decisions (`orchestrator`) | `orchestrator/candles.py:fetch_zerodha_candles` via `bar_source.read_candles` (ideas fast/slow pass, pipeline) -> `/api/market/historical/{t}/minute` | historical | ~25,400 | Today's last completed 1m bar of **option contracts** (the engine streams no option bars) and underlyings the engine lacks: one new bar per call; only the newest bar is new. Replay of 23 Oct: 6,904 of 8,826 Kite-reaching reads in 09:15-10:49 were option-contract 1m reads |
| decisions | same -> `/historical/{t}/15minute` | historical | ~3,670 | Multi-day (21-day) windows: completed days immutable (day cache), today's completed bars |
| decisions | same -> `/historical/{t}/5minute` | historical | ~3,330 | 7-day option / underlying windows: as above |
| decisions | same -> `/historical/{t}/day` | historical | ~1,300 | Completed days only: fully cacheable |
| decisions | `orchestrator/providers.py` (quotes), `orchestrator/market_context.py` (indices), option chain -> `/api/market/quotes`, `/indices`, `/option-chain` | quote | 5,519 (5,084): ~4,500 quotes, ~790 indices, ~220 chain | Live prices: 1.5 s coalescing (T-1104); WebSocket-servable for subscribed tokens (T-1148) |
| decisions (tag missing: `unknown`) | `orchestrator/ideas/liquidity.py` -> `/api/market/option-quotes` | quote | ~3,560 of 6,063 `unknown` | Live option bid/ask: WebSocket-servable once leased (T-1314 serves WS quotes first) |
| web / Desk (`unknown`) | option chain, OI analytics, indices, server dashboard quotes -> `/option-chain`, `/oi/analytics`, `/indices`, `/quotes` | quote | ~2,500 of 6,063 `unknown` | Chain snapshot (3 s TTL, served while rebuilt, T-951); indices serve-stale (T-1267) |
| market-data recorder (`insight-recorder`) | `insight_data/snapshots.py` Recorder (minute chain + index snapshots), `chain.py` previous-session day bars | quote 4,521 (4,398); historical 610 | Must be live each minute (snapshot); day bars cacheable |
| live-signals (`signal-engine`) | `signal_engine/warmup.py:fetch_today_minutes` (warm-up, gap back-fill, reconcile sample) -> `/historical/{t}/minute` | historical | 1,070 (1,064) | Today's completed minutes of engine symbols: day cache (today piece) shares them with decisions. **Also took a second shared-limiter slot per call** (removed, T-1520) |
| server charts (`server-chart`) | `server/src/services/chart_history_service.py` -> `/historical` 5minute / day / 15minute | historical | 596 (455) | Chart windows: completed days cacheable |
| jobs, night (`backtest`) | `replay_lab/backtest/*` via `insight_data/gateway_client.py` | historical | 2,489 (0) | Completed days: fully cacheable (and kept on disk) |
| jobs, night (`replay-lab`) | `replay_lab/tools/fetch_*` via `gateway_client.py` | historical | 2,156 (0) | Completed days: fully cacheable |
| market-data itself | `insight_data/kite.py:instruments` (NSE, NFO, BSE, BFO dumps) | other | 4 | Once per exchange per day (already) |

### Not through the gateway (named exceptions in owners.yaml `kite_gateway`; to move)

| Service | module:function | Endpoint (Kite) | Calls (23 Oct) | Caller | Cacheability | Replacement read |
|---|---|---|---:|---|---|---|
| server (for trades) | `server/src/services/broker_positions.py:positions` <- `/broker/kite/positions` | `GET /portfolio/positions` | est. ~6,950 (~6,680) | tracker's 3 s personal-positions poll, Desk | Live (drives stop alerts); identical concurrent reads now share one call (single flight, T-1520); no TTL | market-data account snapshot, refreshed by the gateway on its own schedule; tracker reads it (and its change feed) |
| server | `broker_positions.py:gtts` <- `/broker/kite/gtts` | `GET /gtt/triggers` | est. ~6,550 (~6,340) | tracker / Desk poll | Changes only on a user action: a few seconds' TTL is safe | gateway account snapshot |
| server | `server/src/services/trade_journal.py:capture`, `order_book` <- `/broker/kite/trade-journal` | `GET /user/profile`, `/trades`, `/orders` | est. 3,000-4,500 (15 s capture cache, 5 s order-book cache) | tracker / Desk (~6,800 route reads) | Fills append-only: incremental | gateway account snapshot (trades, orders) |
| server | `server/src/services/margins_service.py:margins` <- `/broker/kite/margins` | `GET /user/margins/equity` | est. <= 2,250 (10 s cache) | decisions sizing facts, Desk | Start-of-day value frozen; live value 10 s | gateway account snapshot |
| server | `broker_positions.py:order_book`, `order_history` <- `/broker/kite/orders`, `/orders/history` | `GET /orders`, `/orders/{id}` | est. ~190 + ~64 | trades `order_history.py` | Change-driven | gateway account snapshot + order change feed |
| server | `holdings_sync_service.py:_try_kite_api_direct` (+ Kite MCP fallback) | `GET /portfolio/holdings` | est. ~16 | Portfolio page | Daily | gateway account snapshot (holdings). The REST read had **no rate budget at all**; it now goes through `broker_positions._get_json` |
| server | `candle_sync.py:_fetch_via_mcp`, `mcp_sse_client.py` | Kite MCP `get_historical_data` | rare (fallback after the market-data read fails) | holdings candle sync | Completed days | delete the MCP branch: market-data history only |
| server | `server/src/controllers/broker_controller.py:kite_diagnostics` | profile, margins, quote, ltp, historical (one each) | user-run | Settings diagnostics | none needed | a market-data diagnostics route through the gateway queues |
| server | `server/src/services/kite_auth_service.py` | `POST /session/token`, `GET /user/profile` | 1-2 per day (login) | the owner at login | - | **stays** (owner 23 Oct: login/session stay where they are); the gateway is its only user |
| live-signals | `signal_engine/collector.py:KiteTickerPort` | WebSocket (KiteTicker, full mode) | 1 connection, 216 engine symbols + 219 tick tapes | engine, server price stream, decisions option quotes (T-1314) | Push | the gateway holds the stream and publishes ticks / bars; consumers lease tokens (stage 3 design) |
| decisions | `orchestrator/operations.py` | none: reads `kite_limiter.usage()` counts | 0 Kite calls | System "Kite API use" card | - | market-data `/health` (`kite_calls_by_family`, limiter usage) |
| replay_lab | none direct: every history read goes through `insight_data/gateway_client.py` (HTTP, caller `replay-lab` / `backtest`) | - | (counted above) | - | - | already a gateway read |
| trades | none direct: positions / orders through the server routes above | - | (counted above) | - | - | the gateway account snapshot replaces the server hop |

## What stage 2 changed on these paths (measured where possible)

- **History by day piece** (`insight_data/history_days.py`, replaces the T-1173 window cache): completed days are held
  (disk, bounded), today's completed bars only, one Kite call per missing range, contained / identical misses in
  flight share one call. Replay of the 23 Oct decisions request stream (Test-a-day 09:15-10:49, 27,845 bar reads;
  the 8,826 that reach Kite in live = option contracts + multi-day windows, which matches the live 10h rate of
  ~6,260/h): **Kite calls 8,826 -> 8,658 (-1.9 %), candle rows fetched 268,169 -> 182,449 (-32 %)**, answers identical
  (0 mismatches). The full stream: 27,845 -> 27,677 (-0.6 %), rows -25 %. The decisions side already holds its bars
  (T-1429), so almost every read it sends asks for the newest bar, which must come from Kite: the day cache removes
  the re-reads of held days and cross-caller / restart re-reads (market-data restart: held days come back from disk,
  0 Kite calls; test `test_restart_with_a_warm_day_cache_makes_no_kite_call`), not the per-minute newest-bar reads.
- **One queue per endpoint class, limiter in one place**: the per-process `MIN_INTERVAL` spacer is gone, the class
  queue covers the slot grant only (a slow answer no longer delays the next grant), limits live in
  `mia/config/kite_limits.yaml` with the citation. At 53 ms p50 these change throughput only for slow answers
  (p99 183 ms; the 0.4 s historical slot is longer).
- **Engine double reservation removed**: every engine history read took a slot of the shared historical budget AND
  market-data took another for the same Kite call: 1,070 extra slots on 23 Oct, bunched in warm-up and the 12:25 gap
  refill (219 symbols at once), and counted twice on the "Kite API use" card.
- **Server single flight**: identical concurrent reads (same URL and session) share one Kite call; counters on the
  server `/health/ready` -> `kite_reads` (`kite_calls`, `merged`, `errors`, `by_family`). Not cached after the call.
- **Holdings REST read** now uses the shared budget (it had none).

The large lever is not in stage 2: ~25,000 of the 41,000 daily history calls are 1-minute reads of today's bars of
option contracts the engine does not stream. Leasing those contracts into the stream (stage 3) removes them.
