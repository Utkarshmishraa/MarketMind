# Market Minds intraday options signal engine — the user's specification (5 Oct 2026 ~21:30 IST)

Source: the user's master prompt, saved verbatim in substance. Requirement R-084, tickets T-240 … T-247.
The design (`docs/designs/T-240-signal-engine.md`) records how each point is met, adjusted or declined and why.

## Mandate
Before writing or modifying any code, scan and audit the local workspace (existing modules, data folders, scripts).
Do not duplicate or overwrite existing work; build on what is already in the repository.

## Operating environment and hardware guardrails
- Asset class: NSE/BSE options (index and stock F&O). Broker API: Zerodha Kite Connect (WebSocket streaming +
  historical REST).
- Storage: local NVMe only, no cloud dependency; shared via a synchronised folder structure (`market_minds_data/`)
  between the development desktop (RTX 2060) and the production laptop (Lenovo Legion Pro 7).
- Production laptop: RTX 5070 Ti, 32 GB RAM. A local Qwen 14B model is resident in VRAM (about 10 GB).
  RULE: strictly prohibit GPU acceleration (no RAPIDS cuDF, no PyTorch CUDA dataframes) for data wrangling,
  time-series transforms or indicator calculation. Polars, DuckDB and Numba run on CPU multi-threading only, to
  avoid out-of-memory crashes and latency spikes in volatile windows.
- Philosophy: no alert is better than a false trade alarm. False positives are catastrophic in options (theta,
  slippage). Optimise for high-conviction, strictly filtered setups.

## Technology stack (user-verified)
1. Zerodha Kite Connect API and WebSockets. WebSockets are stateless/fire-and-forget; lost packets cannot be fetched
   retroactively. Historical API: 1-minute minimum candles, no raw tick history, so client-side tick aggregation is
   mandatory. Docs: https://kite.trade/docs/connect/v3/websocket/ and https://kite.trade/docs/pykiteconnect/v4/
2. Polars and PyArrow for data processing (multi-threaded, vectorised; replaces Pandas for parquet/CSV).
   Docs: https://docs.pola.rs/
3. DuckDB and Parquet for storage and analytics: Hive-partitioned Parquet (`symbol=X/date=Y.parquet`) is the primary
   write target for tick/bar data. DuckDB stays strictly read-only during live trading (no concurrent write-lock
   crashes). Docs: https://duckdb.org/docs/
4. Numba for indicator performance (JIT CPU: EMAs, RSI, ATR). Docs: https://numba.readthedocs.io/
5. Tailscale for remote dashboard monitoring without public IP exposure. Docs: https://tailscale.com/docs/

## Architecture and data flow
```
Kite WebSocket -> Asyncio collector (auto-reconnect and local disk queue)
   |-> Redis (hot state: LTP, latest indicators)
   v
Parquet batch writer (Hive partitioned: symbol=X/date=Y.parquet)
   v
DuckDB views (read-only analytics and backtesting queries)
   v
Streaming indicator engine (Numba CPU JIT, per symbol)
   v
Signal state machine [WATCH -> ARMED -> TRIGGERED -> COOLDOWN]
   v
Alert gateway (MTF filter + 44/200 EMA + volume/ATR gates) -> FastAPI / Tailscale dashboard
```

## Signal logic (CE / long setup) — all conditions true simultaneously for ARMED -> TRIGGERED
1. Macro trend: price > 200 EMA on the 15-minute timeframe AND higher-timeframe (1H) RSI > 50.
2. Pullback and trigger zone (44 EMA + big green candle): price retraces and touches or pierces the 44 EMA on the
   5-minute chart; forms a "big green candle" (high-momentum bullish candle whose body closes strong above the 44 EMA).
3. Momentum reclaim: 5-minute RSI pulls back into the 40-50 zone, then crosses back above 50.
4. Value anchor: current price > previous day close (PDC).
5. Liquidity: volume > 1.5x its 20-period moving average.
6. Volatility: ATR above a minimum threshold (avoid dead, choppy options stuck in theta decay).
7. Temporal window: strict execution window 09:30 - 14:30 IST.
8. Cooldown: strict 30-minute lockout per symbol after an alert.
PE / short setup is the exact inverse.

## Implementation steps requested
1. Workspace audit: document what exists (config loaders, DB connectors, mock collectors) and what must be created
   or refactored.
2. Resilient data pipeline: async Kite WebSocket collector with local NVMe file-queue buffering, auto-reconnect, and
   batch-writing to Hive-partitioned Parquet.
3. CPU-optimised indicator engine: Numba functions for EMAs (9, 21, 44, 200), RSI (14), ATR (14), volume averages,
   CPU only.
4. State machine and alert gateway: WATCH -> ARMED -> TRIGGERED -> COOLDOWN with all MTF, 44 EMA and volume filters
   applied before dispatching notifications.

All changes ship in one pull request, high priority for the 6 Oct release together with the other review changes.
