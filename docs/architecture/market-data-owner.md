# One market-data owner: design for stage 3 and the migration of every direct Kite call (T-1520)

Status: DESIGN. Nothing here is switched on. Stage 2 (one queue per endpoint class, single flight, day-piece history
cache, counters) is built; the measurements are in [market-data-calls.md](market-data-calls.md).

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
tapes on 23 Oct) and `orchestrator/bar_source.py` already serves today's underlying bars from it; the engine streams
**no option-contract bars** (0 contracts in the 23 Oct `bars_1m`), so every option read goes to Kite. A history cache
cannot remove those reads (the newest bar is new every minute); a stream can.

## 2. Leased contracts: decisions read multi-day bars from the engine

Today the engine's lease (`collector.want(tokens, lease_s, tier)`, tiers D = positions, C = contracts; cap
`ws.watch_max`) adds a token to the one WebSocket for its LATEST price only: leased ticks never build bars.

Proposed (one engine, no second bar builder):

1. **Lease builds bars.** A leased token (tier C or D) gets the engine's normal 1m builder (`signal_engine/bars.py`,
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

## 3. What changes in the data: stream-built vs Kite history bars

| Property | Kite history bar | Engine stream-built bar |
|---|---|---|
| Source | Kite's own minute aggregation, fetched after the minute | engine aggregation of full-mode ticks as they arrive |
| Volume | Kite's minute volume | difference of cumulative day volume between ticks (`volume_glitch` / `volume_reset` handled; 591 / 216 events on 23 Oct) |
| OHLC | exchange-side | from received ticks: a tick missed during a drop is a gap (series not served, falls through) |
| OI | `oi=1` column | latest tick OI per minute |
| Late corrections | re-read after 5 min (TODAY_TTL) | `bars_replaced` (205 on 23 Oct) when the engine reconciles a minute |
| Index volume | none (index) | FUT token volume (existing `has_fut`) |

Known differences already measured by the engine: `pdc_mismatch` (1,586 on 23 Oct) and `incomplete_bucket` (654). So
the switch is not "same data, fewer calls": it must be measured per family on recorded days before any rule reads
stream-built option bars (D-004: no assumption about equality).

## 4. The replay harness (run_day both ways)

`replay_lab/sandbox/run_day` already runs the live IdeasService on a recorded day from either Kite-history JSON
(`universe/options_minute/`, `minute_history/minute/`) or the engine's `market_minds/bars_1m` parquet
(`replay_lab/sandbox/ports.py` RecordedBars). The harness runs the SAME day twice and compares:

- **A (today's live behaviour):** underlyings from engine bars where the engine held them, option contracts from
  Kite-history 1m (`universe/options_minute`).
- **B (stage 3):** option contracts from stream-built 1m bars of their recorded ticks (the engine's builder run over
  the day's tick tape for each leased contract, from the minute its lease would have started), the rest as A.
- **Compare:** ideas created (family, symbol, side, trigger minute), entries (price, minute), exits (reason, price,
  minute), per-event detection delay, and the alert sequence; plus the Kite calls each run would make (the
  `count_run.py` counter plus the stage-2 cache replay `t1520/cache_replay.py`).
- **Pass rule (proposal, owner decides):** identical idea / entry / exit sets, or every difference explained by a
  recorded data difference (section 3) and none that turns a missed stop into a held position.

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
| 1 | `mia/orchestrator/operations.py` (reads limiter usage, no Kite call) | market-data `/health` (`kite_calls_by_family` + limiter usage) | none | card shows the same numbers |
| 2 | `server/.../candle_sync.py` + `mcp_sse_client.py` + `broker_config_service.py` (Kite MCP fallbacks) | delete: market-data history (day pieces) is the one source | low (fallback only) | holdings candle sync on a day with market-data down shows UNAVAILABLE, not MCP data |
| 3 | `server/.../broker_controller.py` (user-run diagnostics probe) | market-data diagnostics route through the gateway queues | low | probe result equal on the live machine |
| 4 | `server/.../holdings_sync_service.py` (holdings) | gateway account snapshot `GET /api/account/holdings` (daily + on demand) | low | Portfolio page equal |
| 5 | `signal_engine/collector.py` (the WebSocket) | the stream stays in the live-signals process but is driven by the gateway contract: the gateway is the only one that asks Kite for a subscription (engine + leases); consumers read `/ticks`, `/bars` | medium | replay harness (section 4) on a recorded day with contract leases; tick counts per token equal |
| 6 | stage 3 proper: decisions option-contract bars from leases | `bar_source` engine-first for leased contracts | medium | harness pass rule; live: history class < 50 % of target in session |
| 7 | `server/.../trade_journal.py` (trades, orders, profile) | gateway account snapshot `GET /api/account/trades` with an incremental change feed | medium | fills and order evidence equal for a session (shadow-compare) |
| 8 | `server/.../margins_service.py` via `broker_positions` (margins) | gateway account snapshot `GET /api/account/margins` (start-of-day frozen value as today) | medium | sizing facts equal |
| 9 | `server/.../broker_positions.py` GTTs | gateway snapshot, refreshed every few seconds | medium | GTT list equal |
| 10 | `server/.../broker_positions.py` positions + orders (LAST) | gateway account snapshot refreshed on a 2-3 s schedule while positions are open, published on the change feed (positions change -> event); tracker subscribes instead of polling | **high: drives stop alerts** | shadow both for >= 2 sessions: every position change seen by the feed no later than the old 3 s poll; stop-alert latency p95 unchanged or better |

`kite_auth_service.py` stays (owner): login and session token; the gateway reads the session file it writes.

## 6. What stage 2 already provides for this plan

- One Kite REST client per class queue (`insight_data/kite.py`) with the limits in one cited file
  (`mia/config/kite_limits.yaml`), single flight on identical / contained misses, day-piece history kept on disk
  (`history_days.sqlite3`, bounded `INSIGHT_HISTORY_DAYS_MAX_MB`, default 256 MB) - the back-fill of a lease (step 2
  above) costs only the days not yet held.
- Counters to measure each step: market-data `/health` -> `historical_cache` (requests, hits, misses, coalesced,
  upstream_calls, day_piece_hits, per caller) and `kite_calls_by_family`; server `/health/ready` -> `kite_reads`.
