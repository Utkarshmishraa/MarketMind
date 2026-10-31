# One market-data owner: design for stage 3 and the migration of every direct Kite call (T-1520)

Status (24 Oct 2026): stage 2 (one queue per endpoint class, single flight, day-piece history cache, counters) is
built; the measurements are in [market-data-calls.md](market-data-calls.md). Stage 3 is BUILT BUT NOT SWITCHED
(T-1552 / T-1553, owner approval 24 Oct): leases, contract bars, option tick tapes, the read switch (default
`kite_history`), the comparison harness and the order-update passthrough are in place; decisions keep reading option
bars from Kite history until a recorded day passes the harness (section 4, section 7).

Owner, 23 Oct 2026, 23:30: "optimise our data layer so it keeps fetching and data is passed to other services, no
direct Kite call". Target: ONE data-layer gateway owns every Kite call - history, quotes / LTP / OHLC, instruments,
option chains, positions / holdings / orders reads and the WebSocket stream. The login and session stay with the server
(`kite_auth_service.py`) and are used only by the gateway. The gateway keeps the data fresh on its own schedule
(the stream, plus a scheduled refresh of what consumers lease); every other service only READS from it: a pull API,
plus a change feed / push where it needs one (the existing events endpoint pattern). The guard
`tests/ops/architecture/test_kite_gateway.py` lists every caller outside the gateway as a named, ticketed exception
(`docs/architecture/owners.yaml` -> `kite_gateway`); each step below deletes one.

## 1. Why stage 3 is the large lever

On 23 Oct the history class ran at its limiter target (2.5/s) for most of the session: 41,271 Kite history calls, of
which ~25,400 were decisions' 1-minute reads. Replaying the day (Test a day, 09:15-10:49) shows what reaches Kite:
6,904 of 8,826 Kite-reaching reads were **1-minute reads of today's bars of option contracts**, each asking for the one
bar that just closed. The engine already streams the underlyings (216 symbols with stream-built `bars_1m` and 219 tick
tapes on 23 Oct) and `ideas/bar_source.py` already serves today's underlying bars from it; the engine streams
**no option-contract bars** (0 contracts in the 23 Oct `bars_1m`), so every option read goes to Kite. A history cache
cannot remove those reads (the newest bar is new every minute); a stream can.

## 2. Leased contracts: decisions read multi-day bars from the engine

Today the engine's lease (`collector.want(tokens, lease_s, tier)`, tiers D = positions, C = contracts; cap
`ws.watch_max`) adds a token to the one WebSocket for its LATEST price only: leased ticks never build bars.

Proposed (one engine, no second bar builder):

1. **Lease builds bars.** A leased token (tier C or D) gets the engine's normal 1m builder (`collector/bars.py`,
   the same one the universe uses), with `covers_from` = the first minute after the lease started and the
   subscription's first tick. The engine's existing gap rules apply (a WebSocket drop moves `covers_from` on).
2. **Back-fill once per lease.** When a lease starts, the gateway fills the lease's missing history once (today from
   09:15 plus the lookback the lease asks for, e.g. 7 days of 5m) through the day-piece cache; from then on the stream
   extends it. Completed days come from the day cache (disk), never twice.
3. **Read path unchanged for decisions.** `bar_source.read_candles` already asks `GET /bars/{token}?since=` first and
   falls through to history when the engine's series does not cover the window. For a leased contract the engine
   answers `covers_from` = back-fill start, so the multi-day window is served by the engine (history part from the
   back-fill, today from the stream). No new decisions code path; the fall-through stays the fail-closed safety net.
4. **Who leases.** The ideas service leases what it will read in the next pass: open staged contracts and held option
   positions (tier D, never evicted by C), then option-lane candidates ordered nearest-to-trigger first (T-1429 c).
   A lease is renewed by every read and expires 5 minutes after the last one.
5. **Capacity.** Kite allows 3 WebSocket connections x 3,000 instruments per API key (T-1148 notes); the engine holds
   ~220 universe tokens, the replay saw 161 distinct option tokens in 94 minutes. The cap and its eviction order
   (D before C, least recently read first) already exist; stage 3 raises `ws.watch_max` only with a measured
   subscription count.

### 2a. As built (T-1552 / T-1553, 24 Oct 2026)

- **Lease API** (live-signals, private network): `POST /leases` `{"contracts": [{"token", "symbol"}], "tier": "C"|"D",
  "ttl_s"}` starts or renews (renewal = the same call; it needs the machine service token, T-2502, else 401), `GET
  /leases` lists them. Refusals are named per token:
  `DISABLED`, `UNIVERSE` (a pinned universe token already has bars), `BAD_SYMBOL`, `SYMBOL_TAKEN`, `CAP`, `WATCH_CAP`.
  Config `config/signal_engine.yaml` `leases`: `max_contracts` 400 (inside `ws.watch_max` 1000; Kite allows 3000
  instruments per connection, https://kite.trade/docs/connect/v3/websocket/, retrieved 2026-10-22), `ttl_s` 300,
  `max_ttl_s` 900, `backfill`, `backfill_sessions` 1. A bar lease is also a watch lease (one socket, one room); a 30 s
  price read never shortens it; a position (tier D) evicting it ends it (`EVICTED`).
- **Who leases:** decisions' fast pass (`ideas/ideas/stream_leases.py`), every minute: tier D = contracts of
  ENTERED position links and ACTIVE option ideas, tier C = today's option ideas still PENDING / APPROACHING / WATCH.
  Off with `ideas.option_bars_lease: false` or `ORCHESTRATOR_ENGINE_BARS=false`; never in a sandbox run.
- **Bars** (`collector/leases.py`): the engine's `BarBuilder` on the FO session (09:15-15:30, also after the cash
  close in the closing-auction era). `stream_from` = the minute after the first tick was received (the minute the
  subscription began may be partial and is dropped). One back-fill per lease once that minute closed:
  `[open, stream_from)` from market-data (`/historical/{t}/minute`, segment FO, day cache); failure keeps the hole
  (fail closed). A WebSocket gap or queue overflow is a hole (`covers_from` moves past it), never a refill. Bars are
  written with the engine's bars (`bars_1m/symbol=<tradingsymbol>/date=`) at every flush and when the lease ends.
- **Tick tape** (T-1553): leased ticks go through the same spool as the universe's and are compacted per symbol at the
  close (`ticks/symbol=<tradingsymbol>/date=<day>/part.parquet`), so a replay can prove stage 3.
- **Read switch:** `ideas.option_bars_source` (config/ideas.yaml, registry `data.option_bars_source`, UNCALIBRATED):
  `kite_history` (default; the engine is never asked for an option contract) | `stream` (`GET /bars/{t}?leased=true`
  first, under bar_source's rules; T-2430: only the minutes the engine cannot prove complete and current go to one
  history read of that span, every bar labelled `stream` / `history_fallback`) | `measure` (history serves; the engine's
  proven minutes are compared, `timeliness.bar_source.option_measure`, log `bar_source_compare kind=option`). With
  `measure` or `stream` and `ideas.option_bars_lease_picks` on (default off), the fast pass also leases the contracts it
  picks (tier C, 150 s, at most `ideas.option_bars_pick_lease_max` at once) before reading their bars.
  Without `?leased=true` the engine answers UNKNOWN_TOKEN for a contract, so no other reader picks its bars up.

### 2b. Quotes from the stream first (T-1148, owner 24 Oct 2026: "lets get data from stream as that's more reliable and fast")

- **One rule** (`core/stream_quote.py`, shared by market-data and decisions): a token in the engine's `/ticks/latest`
  view is `LIVE` (a packet <= 10 s old), `QUIET` (no packet since, but the socket is connected, holds the token, and the
  last packet is from today within the engine's `ws.symbol_live_after_s`, 180 s, which `watch_state` now carries) or off
  the stream. Kite full mode sends a packet on every trade / book / OI change
  (https://kite.trade/docs/connect/v3/websocket/, retrieved 2026-10-22), so QUIET = nothing changed: its last price
  stands, labelled "last trade HH:MM · Kite stream (no update since)", never STALE (the T-1327 rule of the Tracker).
- **market-data `/api/market/quotes`** (stocks, indices; `InsightData.quotes`): names -> tokens from the day's NSE
  dump, ONE engine read (`_stream_view`, tier V, so an off-universe stock is leased by the read), LIVE / QUIET answered
  from the packet (`equity_quote`: Kite /quote shape, `feed: KITE_WEBSOCKET`, `stream` block, its own exchange
  `timestamp`). Only the rest go to Kite REST (`_rest_quotes`): the last REST body is answered at once while ONE
  background refresh runs; a reader waits (<= 2 s) only for a name it has nothing for, else it is `pending`. The engine
  keeps a universe token's latest packet without a read lease, so the first read is a stream answer too. `/health` ->
  `quotes_answered_by` (stream_live / stream_quiet / rest / pending).
- **market-data `/api/market/option-quotes`** is the decisions gate's input and stays gate-grade: the stream answers a
  LIVE two-sided book only; a QUIET contract still gets a Kite REST read (approving needs a recent full book or a fresh
  REST read, fail closed). Same engine read (`_stream_view`).
- **decisions** (`ideas/ideas/liquidity.py`, the T-1501 quote pick): the DISPLAY read (`prefetch(wait=False)`:
  exit values, display quotes) takes QUIET contracts from the stream (`ws_quotes.quiet_quote`, read `STREAM_QUIET`) and
  sends them to no REST batch; `display_quote` says `LAST_TRADE` with the label (as_of = the stream's check, the last
  update / trade times carried). The waiting read (worker pass, approval) and the Desk card build are unchanged: a QUIET
  book is never stored in the gate cache and `STREAM_QUIET` is a NOT_FRESH read. `providers.fetch_zerodha_quotes` and
  the server's dashboard quotes keep a QUIET stock VALID with `price_label`.
- **Leases** (item 3): tier D now covers every open idea status (`picks.OPEN_STATUSES`: TRIGGERED / ACTIVE / T1..T3),
  tier C every entry-pending status (`ENTRY_PENDING_STATUSES`, incl. WATCH_ONLY). Desk cards and the quick view show these
  rows; the Desk's own reads also lease what they quote (tier C, 30 s), the Tracker leases its positions (tier D).
- Not switched here: `/api/market/indices` and the recorder still build from Kite REST (follow-up).

## 3. What changes in the data: stream-built vs Kite history bars

| Property | Kite history bar | Engine stream-built bar |
|---|---|---|
| Source | Kite's own minute aggregation, fetched after the minute | engine aggregation of full-mode ticks as they arrive |
| Volume | Kite's minute volume (opening-auction match in the first bar, closing-auction volume in no minute bar) | difference of cumulative day volume between continuous-session ticks (`volume_glitch` / `volume_reset` handled; 591 / 216 events on 23 Oct); T-2068: a pre-open tick only starts the day at 0, so the opening match lands in the first bar; closing-auction ticks are ignored (NSE/CMTR/73362 sec. 6.1-6.2: auction quantities are indicative) |
| OHLC | exchange-side | from received ticks: a tick missed during a drop is a gap (series not served, falls through) |
| OI | `oi=1` column | latest tick OI per minute |
| Late corrections | re-read after 5 min (TODAY_TTL) | `bars_replaced` (205 on 23 Oct) when the engine reconciles a minute |
| Index volume | none (index) | FUT token volume (existing `has_fut`) |

Known differences already measured by the engine: `pdc_mismatch` (1,586 on 23 Oct) and `incomplete_bucket` (654). So
the switch is not "same data, fewer calls": it must be measured per family on recorded days before any rule reads
stream-built option bars (D-004: no assumption about equality).

## 4. The replay harness (run_day both ways)

`backtest/sandbox/run_day` already runs the live IdeasService on a recorded day from either Kite-history JSON
(`universe/options_minute/`, `minute_history/minute/`) or the engine's `market_minds/bars_1m` parquet
(`backtest/sandbox/ports.py` RecordedBars). The harness runs the SAME day twice and compares:

- **A (today's live behaviour):** underlyings from engine bars where the engine held them, option contracts from
  Kite-history 1m (`universe/options_minute`).
- **B (stage 3):** option contracts from stream-built 1m bars of their recorded ticks (the engine's builder run over
  the day's tick tape for each leased contract, from the minute its lease would have started), the rest as A.
- **Compare:** ideas created (family, symbol, side, trigger minute), entries (price, minute), exits (reason, price,
  minute), per-event detection delay, and the alert sequence; plus the Kite calls each run would make (the
  `count_run.py` counter plus the stage-2 cache replay `t1520/cache_replay.py`).
- **Pass rule (proposal, owner decides):** identical idea / entry / exit sets, or every difference explained by a
  recorded data difference (section 3) and none that turns a missed stop into a held position.

**Built (T-1552):** `python -m backtest.tools.stage3_compare --date <day> --out <dir>` (docs/COMMANDS.md "Test a
day"). Arm B is `run_day --option-bars stream`: `backtest.sandbox.ports.TapeOptionBars` rebuilds each taped
contract's session bars with the engine's own lease code (`collector.leases.ContractRuntime`, the FO-session
builder), Kite history before the tape starts (what the lease back-fill reads), no Kite bar after it. B is strict: a
minute the stream did not build stays missing, as it would live (live falls through to history only for a window the
engine cannot prove complete, i.e. a recorded gap). `compare.json` holds the per-contract bar diff (equal / different /
only_history / only_stream, largest differences) and the ideas / entries / exits diff; the verdict is IDENTICAL,
DIFFERENT or NO_OPTION_TAPES.

**First result: not possible on 23 Oct.** The backup has engine `bars_1m` and tick tapes for the 216 / 219 universe
symbols only and none for option contracts (they were never leased into bar building), so B has no input. The first
run needs one session with contract leases recording ticks (a recorder-only change: lease ticks written to the tick
tape, no read path switched), then the harness above on that day.

## 5. Migration order for every direct Kite caller (lowest risk first)

Each step: build behind the existing read path, replay / shadow-compare, switch, delete the old caller and its
`kite_gateway` exception (the guard fails until the exception is gone), live check. Positions and orders reads go last
because they drive the stop alerts.

| # | Caller (exception path) | Move to | Risk | Check before the switch |
|---|---|---|---|---|
| 1 | `core/ideas/operations.py` (reads limiter usage, no Kite call) | market-data `/health` (`kite_calls_by_family` + limiter usage) | none | card shows the same numbers |
| 2 | `server/.../candle_sync.py` + `mcp_sse_client.py` + `broker_config_service.py` (Kite MCP fallbacks) | delete: market-data history (day pieces) is the one source | low (fallback only) | holdings candle sync on a day with market-data down shows UNAVAILABLE, not MCP data |
| 3 | `server/.../broker_controller.py` (user-run diagnostics probe) | market-data diagnostics route through the gateway queues | low | probe result equal on the live machine |
| 4 | `server/.../holdings_sync_service.py` (holdings) | gateway account snapshot `GET /api/account/holdings` (daily + on demand) | low | Portfolio page equal |
| 5 | `collector/collector.py` (the WebSocket) | the stream stays in the live-signals process but is driven by the gateway contract: the gateway is the only one that asks Kite for a subscription (engine + leases); consumers read `/ticks`, `/bars` | medium | replay harness (section 4) on a recorded day with contract leases; tick counts per token equal |
| 6 | stage 3 proper: decisions option-contract bars from leases | `bar_source` engine-first for leased contracts | medium | harness pass rule; live: history class < 50 % of target in session |
| 7 | `server/.../trade_journal.py` (trades, orders, profile) | gateway account snapshot `GET /api/account/trades` with an incremental change feed | medium | fills and order evidence equal for a session (shadow-compare) |
| 8 | `server/.../margins_service.py` via `broker_positions` (margins) | gateway account snapshot `GET /api/account/margins` (start-of-day frozen value as today) | medium | sizing facts equal |
| 9 | `server/.../broker_positions.py` GTTs | gateway snapshot, refreshed every few seconds | medium | GTT list equal |
| 10 | `server/.../broker_positions.py` positions + orders (LAST) | gateway account snapshot refreshed on a 2-3 s schedule while positions are open, published on the change feed (positions change -> event); tracker subscribes instead of polling | **high: drives stop alerts** | shadow both for >= 2 sessions: every position change seen by the feed no later than the old 3 s poll; stop-alert latency p95 unchanged or better |

`kite_auth_service.py` stays (owner): login and session token; the gateway reads the session file it writes.

## 6. What stage 2 already provides for this plan

- One Kite REST client per class queue (`market_data/kite.py`) with the limits in one cited file
  (`core/config/kite_limits.yaml`), single flight on identical / contained misses, day-piece history kept on disk
  (`history_days.sqlite3`, bounded `INSIGHT_HISTORY_DAYS_MAX_MB`, default 256 MB) - the back-fill of a lease (step 2
  above) costs only the days not yet held. It is a cache, so the nightly snapshot leaves it out (T-1558:
  store `history-days-cache` in `core/config/storage_stores.json`, marked `"snapshot": {"excluded": true}`):
  after a restore the service starts without it and refills it from Kite on the first reads (one Kite call per
  missing day piece; `core/market_data/tests/test_t1558_history_days_restore.py`).
- Counters to measure each step: market-data `/health` -> `historical_cache` (requests, hits, misses, coalesced,
  upstream_calls, day_piece_hits, per caller) and `kite_calls_by_family`; server `/health/ready` -> `kite_reads`.

## 7. Order updates from the WebSocket (T-1552 item 5): contract for the trade tracker

The Kite WebSocket also carries the logged-in user's order updates: a text message `{"type": "order", "data": {...}}`
that KiteTicker hands to `on_order_update(ws, data)` (Kite Connect v3 WebSocket, "Postbacks and non-binary updates",
https://kite.trade/docs/connect/v3/websocket/; pykiteconnect `ticker.py` `_parse_text_message`, read 24 Oct 2026). The
collector passes them through READ-ONLY; nothing in the engine sends, changes or cancels an order.

- `GET {SIGNAL_ENGINE_URL}/orders/updates?after=<seq>&limit=<1..500>` ->
  `{"seq": int, "first_seq": int, "missed": bool, "updates": [{"seq", "received_at", "order": {...}}], "ws": {...},
  "kept": 500, "source": "KITE_WEBSOCKET_ORDER_UPDATE"}`. `seq` grows by one per update (per engine process, from 1);
  a reader keeps the last `seq` it handled and asks `after=` it. `missed: true` means the 500-update ring dropped
  updates the reader had not read (re-read the order book once). An engine restart starts again at 1 (`seq` lower
  than the reader's: reset the cursor).
- `GET {SIGNAL_ENGINE_URL}/orders/stream?after=<seq>&heartbeat_s=15` (server-sent events): one `data:` line with the
  same body per batch of new updates, and a heartbeat with the socket state; `once=true` ends after one event.
- `order` keeps only: order_id, exchange_order_id, parent_order_id, status, status_message, status_message_raw,
  order_timestamp, exchange_timestamp, exchange_update_timestamp, variety, exchange, tradingsymbol, instrument_token,
  order_type, transaction_type, validity, product, quantity, disclosed_quantity, price, trigger_price, average_price,
  filled_quantity, pending_quantity, cancelled_quantity, market_protection, tag, tags. User id, placed_by, app id,
  checksum and guid are dropped; updates live in memory only and are never logged.
- Not a positions source of truth: an update can be missed while the socket is down (`ws.connected` false). The
  tracker keeps its positions read as the authority and uses the feed to react sooner (step 10 of section 5).

## 8. Expected Kite-call saving and what Monday must prove (24 Oct 2026)

From the 23 Oct call table ([market-data-calls.md](market-data-calls.md)): 41,271 history calls, of which decisions'
1-minute reads ~25,400; in the replayed window 6,904 of 8,826 Kite-reaching reads (78 %) were 1-minute reads of option
contracts, the rest (1,922) underlyings and multi-day windows. So the option-contract 1-minute reads are between
~19,900 (78 % of 25,400) and 25,400 a day. With `stream` they are served by the engine for every leased contract whose
window it can prove complete; the cost is one back-fill read per new lease (161 distinct contracts in 94 minutes on
23 Oct: at most ~650 a session, mostly answered by the day cache). Expected: **about 19,000-25,000 fewer Kite history
calls a day (46-60 % of 41,271)**, plus the option 5m / 15m windows resampled from the same bars (not counted). An
illiquid contract whose own last tick is older than `ws.symbol_live_after_s` keeps reading history (fail closed), so
the measured saving will be below the upper end.

Monday 26 Oct (first session with T-1552 / T-1553 live; nothing is switched):
1. In session: `GET :8005/leases` shows leased contracts with `backfill: done`; `/health` -> `bar_leases` counts; no
   `bar_lease_refused` CAP / WATCH_CAP in the logs; decisions' `timeliness.stream_leases` renewals growing.
2. After the close (15:40 compaction): `ticks/symbol=<option>/date=2026-10-26/part.parquet` exist for the leased
   contracts, and the after-close volume backup holds them.
3. After hours: `python -m backtest.tools.stage3_compare --date 2026-10-26 --out /var/tmp/stage3/2026-10-26`.
   IDENTICAL -> propose the switch (`ideas.option_bars_source: stream`) to the owner; DIFFERENT -> every difference
   explained by a recorded data difference (section 3) and none turning a missed stop into a held position, else fix
   first. Then a live check: history class below 50 % of its target in session.
