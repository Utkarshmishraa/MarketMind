# T-240 — Market Minds intraday signal engine: audit, decisions, design, build plan

Requirement R-084 (spec: `docs/designs/T-240-signal-engine-spec.md`). Lead architect: Claude. Written 5 Oct 2026 night
for the 6 Oct release (install on the RTX 5070 Ti before 09:15 IST). Everything here is binding for the build agents
(`docs/reviews/2026-10/BUILD-RULES.md` applies). Paths are relative to `D:\Projects\MarketMind`.

Headline: **nothing in the repository subscribes to a Kite WebSocket, stores ticks, or computes the 44/200 EMA
pullback logic.** The pieces that exist (1-minute history, indicator maths, idea pipeline, approval inbox, systemd
conventions, credential access) are reused. The new work is one new package `core/signal_engine/`, one new service
`mia-collector` (:8005), one new Orchestrator router, one new YAML. No existing file's behaviour changes.

## 1. Audit (evidence)

### 1.1 What exists, per spec piece
| Spec piece | Exists? | Evidence | Verdict |
|---|---|---|---|
| Kite WebSocket / `KiteTicker` | **No.** No `KiteTicker`, no Kite websocket client anywhere. Every `websocket` hit is a *server* route (Athena `/ws/scan-status`, `/ws/portfolio`: `athena/app/ai/src/controllers/news_controller.py:259,303`; Insight `/ws/live`: `insight_data/api.py:188`) or the origin guard (`market_observability/web_guard.py:91-115`). Live prices are REST polling (`insight_data/kite.py:93-99` `/quote`, 400 per call, `MIN_INTERVAL=0.35` at :21). | Build. All 3 allowed Kite connections are unused today. |
| `kiteconnect` / Twisted | `kiteconnect==5.2.2` in `core/requirements/runtime.lock.txt:50`; venv has Twisted 26.4.0, autobahn 19.11.2, `websockets` 16.1.1 (`pip list`, `/opt/marketmind/mia/.venv`). `KiteTicker` is importable today. | Reuse `KiteTicker` (threaded). |
| Credentials / one session per key (T-207) | Athena owns the login and writes `athena/app/ai/.env.local`; other services re-read it on every call: `insight_data/kite.py:37-52` `credentials()` (env `ATHENA_KITE_ENV_FILE`), `orchestrator/config.py:21-48`, `orchestrator/providers.py:181` `zerodha_credentials()`. 403 handling: `replay_lab/kite_session.py` (`EXIT_KITE_SESSION=77`). `docs/BOARD.md` T-207 (row ~61). | Collector re-reads the same file (never logs in, never writes it). |
| Tick/bar storage | No tick storage. Per-symbol 1-minute JSON files from `replay_lab/tools/fetch_minute_history.py:21,87-120` → `replay_lab/data/minute_history/minute/<SYMBOL>.json` (`{symbol, kind, instrument_token, from, to, candles:[[ts,o,h,l,c,v]]}`; F&O underlyings + 22 sector indices incl. NIFTY 50 / NIFTY BANK, `:23-26`); archived daily by `insight_data/archive.py` (gzip JSONL). Insight minute option-chain snapshots in SQLite `snapshots.db` (`insight_data/snapshots.py:165`). Session timing recorder `replay_lab/tools/live_session_recorder.py` records *inbox events only* (not market data) under `replay_lab/data/live_sessions/` (`mia-recorder.service.in`). | New tick spool + Parquet store. Minute history is reused as warm-up. |
| Data directory convention | Per-machine, git-ignored `replay_lab/data/` (`scripts/machine-data.sh:12,32-37`: `marketmind data export/import` tars it minus `*.sqlite3*`, `*.db`, `.env*`, `*token*`). Runtime DBs under `/var/lib/mia/...` (`mia-insight-data.service.in:19`). No `market_minds_data/` anywhere. | One root (see D5). |
| Indicators | Python (non-vectorised, `Candle` objects): `orchestrator/indicators.py` — `vwap:12`, `ema:63`, `ema_series:74`, `atr_series:120`, `supertrend_series:145`, `rsi_series:238`. `config/indicators.yaml` already lists EMA_20, **EMA_44, EMA_200**, RSI, ATR, VWAP (5m) as *display* specs. `orchestrator/ideas/series.py:77` `session_vwap`. No Numba/Polars. | New `indicators.py` (the spec wants Numba). Existing Python code is **not** imported (service boundary); it is used as an independent cross-check oracle in tests only if importable from the test path. |
| Multi-timeframe data | 1m history for ~235 symbols nightly (above); 15m/day universe bars `replay_lab/data/universe/{day,15minute}` (`machine-data.sh:19`); Orchestrator pulls 5m/15m by REST every 5 min (`orchestrator/ideas/service.py:119 _history, :171 intraday_pass, :321 worker`). | 5m/15m/1H are aggregated from 1m by the engine; history provides warm-up. |
| Idea/signal pipeline | `orchestrator/ideas/*`: `lifecycle.py` (`Idea`, `open_idea`), `options.py` (`find_intraday_signal:83` opening-range signal, `choose_contract:142`, `premium_levels:167` underlying invalidation → premium stop, targets `ideas.yaml options.targets_r [1.0,1.5,2.33]`), `staged.py` (STAGED_BREAKOUT/BREAKDOWN), `policy.py:12` budgets, `risk_gate.py`, `backtest_gate.py` (verdicts; `UNPROVEN_FAMILY` hold, :49,196-197), `store.py` (`save_ideas` routes each event to the inbox), `router.py` (`/api/orchestrator/inbox*`, approve/reject). Inbox: `orchestrator/inbox.py` (statuses `PENDING_APPROVAL…`, `forwarding_enabled()` env `NOTIFICATION_FORWARDING_ENABLED` default false, :40-41). | Signals become ideas of a new family through this path. |
| Approval / notifier | Approve/reject `router.py:417,483`; Telegram forwarding off by default (`inbox.py:40`); notifier `telegram_bot/`. `backtest_gate.mode: shadow` (`config/risk.yaml:107`). | Unchanged. The engine never talks to the notifier. |
| Config loaders | `core/config/*.yaml` (`ideas`, `risk`, `strategies`, `costs`, `indicators`, `backtest`…) loaded per module with a `config_version` hash (e.g. `risk_gate.load_config`). `strategies.yaml:147-162` STAGED families as `UNPROVEN`. | New `signal_engine.yaml`; one new key block in `strategies.yaml`. |
| Observability | `market_observability/client.py:37 TelemetryClient`, `configure(service)` :103; Orchestrator `operations.py:17 SERVICES` (allow-list; unknown services are rejected). | Register `SIGNAL_ENGINE`; no new logging backend. |
| Supervision | systemd units `core/deploy/systemd/*.service.in` rendered by `core/scripts/bootstrap-wsl.sh:251-282`; `scripts/watchdog.sh:76-83`, `scripts/verify.py:22-33` health lists; `Start-MarketMind.ps1:56` port list; ports 8000-8004, 8766 used, **8005 free**. | New unit `mia-collector.service`, port 8005. |

### 1.2 Environment (measured on this machine; the live RTX machine must be re-checked at install)
- Python **3.10.12** in `/opt/marketmind/mia/.venv` (`bootstrap-wsl.sh:18 PY="python3.10"`).
- Installed: numpy 2.2.6, pandas 2.3.3, scipy 1.15.3, PyYAML, httpx 0.28.1, fastapi 0.111.0, uvicorn 0.54.0, kiteconnect 5.2.2.
  **Not installed:** polars, pyarrow, duckdb, numba, llvmlite, redis.
- Wheels exist for cp310 manylinux (verified with `pip download --only-binary=:all: --no-deps`):
  polars 1.44.2 (pure-python wheel), pyarrow 25.0.1, duckdb 1.5.6, numba 0.68.0, llvmlite 0.50.0.
  **Not verified:** that numba 0.68 accepts numpy 2.2.6 and that the resolver keeps the locked pins — builder C must
  test in a throwaway venv (`python3.10 -m venv /tmp/v && /tmp/v/bin/pip install -c requirements/runtime.lock.txt ...`).
- WSL on this dev box: `.wslconfig` memory=6GB, processors=4, swap 2GB; `free -m` total 5929 MB, 4 usable; `nproc`=4.
  The RTX laptop's `.wslconfig` is **unknown** — the engine budget is therefore "< 400 MB RSS, ≤ 2 threads".
- Redis: not installed (`which redis-server` empty, `systemctl is-active redis-server` = inactive).
- Disk: WSL root 941 GB free here; `/var/lib/mia` is not readable by the dev user (service-owned).
- Install behaviour: `mia update` → `app.sh:105-127` runs `bootstrap-wsl.sh` (`set -Eeuo pipefail`); if it exits non-zero
  the previous commit is checked out and re-bootstrapped (rollback), and `marketmind update` additionally rolls back
  on `verify.py` failure (`scripts/marketmind.sh:60-100`). Python deps: `pip install -r runtime.lock.txt` only when the
  lock hash changed (`bootstrap-wsl.sh:172-180`). **Therefore any failing `pip install` added to that path rolls back the
  whole release.**
- Kite WebSocket limits (https://kite.trade/docs/connect/v3/websocket/, read 5 Oct): **3 connections per API key, 3000
  instruments per connection**; modes `ltp` (8 B), `quote` (44 B, no depth), `full` (184 B, adds depth, OI and
  timestamps); 1-byte heartbeat when idle; **no replay of lost packets and no ordering guarantee stated**. Quote mode
  carries no exchange timestamp, so the engine uses `full` (a few hundred instruments is a trivial load).

## 2. Conflicts and decisions (final)
**D1 (a) Alert gateway → existing pipeline.** A TRIGGERED signal is never a notification. The engine POSTs it
(`/api/orchestrator/signals/intraday`, loopback) to the Orchestrator, which names the contract, maps levels, runs the
existing risk gate and creates an idea of family `INTRADAY_44EMA_PULLBACK` (kind OPTION, side BUY, horizon OPTION,
`strategies.yaml` status UNPROVEN) through `IdeaStore.save_ideas` → approval inbox `PENDING_APPROVAL`. Nothing is
forwarded (`NOTIFICATION_FORWARDING_ENABLED` stays false), nothing is ordered. **Tonight's default is
`gateway.mode: observe`**: the signal is recorded and shown on the Engine panel, but **no inbox item is created**; the
user flips `gateway.mode: submit` in `signal_engine.yaml` after seeing the morning's observed signals (board T-247:
"observe-only by default"). One engine, two states; no code path changes between them.

**D2 (b) Redis: NO.** Reasons: a second daemon to install, supervise, secure and keep in step with
`marketmind update`/rollback on a machine that must be ready by 09:15; the hot state (latest LTP, indicators, state
machine) of ≤ 300 symbols is a few MB inside one process; the only consumers are the Orchestrator dashboard (via an
HTTP endpoint) and tests; persistence needs (crash recovery) are met by the tick spool + SQLite. The package
exposes hot state through `GET :8005/state`. If the user insists later: add a `HotStateSink` protocol with `publish(symbol, dict)`
(already the single call-site in `service.py`), a `redis_sink.py` using `redis-py`, an apt `redis-server`
bound to 127.0.0.1 with `appendonly no`, and a unit dependency — ~2 hours; nothing else changes.

**D3 (c) New libraries are optional.** They live in `core/requirements/signal-engine.optional.txt`, **not** in
`runtime.lock.txt`. `bootstrap-wsl.sh` installs them after the lock step as
`pip install --quiet -c requirements/runtime.lock.txt -r requirements/signal-engine.optional.txt || warn "…"`
(never fatal; stamp `.optional-hash` written only on success so every update retries). Constraint file = the lock, so
a conflict fails the optional install, never moves a locked pin. Imports are lazy, inside `capabilities.py`
(C). Status rule (`strict_stack: true`, default, because the user specified this stack and the philosophy is "no alert
is better than a false alarm"): if any of pyarrow, polars, duckdb, numba is missing → engine `DISABLED`, reason
`MISSING_PACKAGE: numba` (names every missing package), the service stays up and healthy, collects nothing, emits
nothing; Engine strip shows the reason. `strict_stack: false` runs on pure-Python indicators and NDJSON.gz storage is
**not** provided: pyarrow remains mandatory for storage (DISABLED if absent in either mode). The pure-Python indicator
implementations exist in any case (they are the test oracle, `indicators.py::*_ref`), so `strict_stack:false` costs no code.

**D4 (d) CPU-only guard.** (1) `guard.py::apply_cpu_guard(cfg)` is the *first* statement of `__main__`, before any
import of numba/polars/pyarrow: sets `CUDA_VISIBLE_DEVICES=""`, `NVIDIA_VISIBLE_DEVICES=void`, `NUMBA_DISABLE_CUDA=1`,
`NUMBA_NUM_THREADS`, `POLARS_MAX_THREADS`, `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`,
`ARROW_DEFAULT_MEMORY_POOL=system` from `cpu.threads` (default 2). (2) The unit repeats them as `Environment=` and adds
`DevicePolicy=closed` (denies `/dev/dxg` and any NVIDIA device node; pseudo devices stay allowed) so even a stray CUDA
import cannot reach the GPU. (3) `guard.py::gpu_evidence()` reports into `/health`: env values, whether any of
`cupy, cudf, torch, numba.cuda, pycuda` is in `sys.modules`, and whether `/proc/self/maps` mentions `libcuda|libnvidia|libdxcore`.
`/health.cpu_guard.ok` is false if any is true → engine DEGRADED. **Proof for the user**: `curl :8005/health | jq .cpu_guard`
and `systemctl show mia-collector -p DevicePolicy`. A test asserts the env after `apply_cpu_guard`.

**D5 (e) One data root.** `signal_engine.data.root`, default `<mia>/replay_lab/data/market_minds` (env override
`MIA_SIGNAL_DATA_DIR`) — i.e. **inside the existing per-machine data directory**, not a second `market_minds_data/` tree.
Reasons: `marketmind data export/import` already moves that directory between machines without databases or secrets;
permissions/ownership/`runtime-perms` already cover it; no new sync mechanism. Layout:
```
market_minds/
  spool/YYYY-MM-DD/ticks-HH.ndjson      crash-safe tick queue, kept 3 days after verified compaction
  ticks/symbol=NIFTY_BANK/date=2026-10-06/part.parquet     (compacted post-session, one file per symbol-day)
  bars_1m/symbol=RELIANCE/date=2026-10-06/part.parquet     (rewritten every 5 min in session, final at 15:35)
  state/engine.sqlite3                  signals, transitions, daily counters   (excluded from export by *.sqlite3*)
```
**Deliberate deviation from the spec**: `symbol=X/date=Y/part.parquet` instead of `symbol=X/date=Y.parquet`, because DuckDB
`hive_partitioning` parses `date=Y.parquet` as the value `Y.parquet`; a directory per date makes
`read_parquet('…/symbol=*/date=*/part.parquet', hive_partitioning=true)` work (A must test it). Symbols are
filesystem-safe (`" "`→`_`, as `fetch_minute_history` does). Sync story: only the live machine collects ticks; the
dev machine receives them via `marketmind data export` (live) → `import` (dev) for replay work; bars of the nightly
`minute_history` already flow the same way. No cloud, no second root, no watcher.

**D6 (f) Collector: new supervised service, one connection, no login.** `mia-collector.service`
(`core/deploy/systemd/mia-collector.service.in`, :8005 loopback, `PartOf=mia.target`, `Restart=on-failure`, hosts
collector + engine + gateway in one process; threads: Twisted ticker thread, spool writer thread, asyncio main loop with
uvicorn for health). Credentials: `credentials()` pattern of `insight_data/kite.py:37-52` copied into `collector.py` (the
engine must not import another service's package): re-read `ATHENA_KITE_ENV_FILE` (default Athena's `.env.local`) on every
(re)connect; keys never logged, never in `/health`, never returned. Connection budget: **exactly one** WebSocket
(`ws.connections: 1`, hard-asserted ≤ 1 in code; Kite allows 3, none are used by Athena/Insight). Token expiry/403 →
status DEGRADED `KITE_SESSION_INVALID`, retry every 60 s re-reading the file (Athena replaces it on login); never attempts a login.
Subscription list (no Kite REST at start): (1) every `minute_history/minute/*.json` header with `kind: STOCK`
(the ~215 F&O underlyings) plus indices `universe.indices` (default `NIFTY 50`, `NIFTY BANK`) → `instrument_token`;
(2) volume source for indices: the nearest-expiry FUT token of NIFTY / BANKNIFTY from Insight's cached instruments file
`$INSIGHT_DATA_CACHE/instruments-NFO-<date>.csv` (written by `insight_data/kite.py:101-127`; segment `NFO-FUT`) —
indices carry no volume, so the liquidity gate would otherwise be unknowable. Missing universe → `DISABLED NO_UNIVERSE (run marketmind data bootstrap)`;
missing FUT token → index signals blocked with condition `volume` = unknown (fail closed). Subscribed mode `full`.
Option-contract ticks are **out of tonight's scope** (`universe.subscribe_options: false`; premium comes from the
Orchestrator's existing REST path when it names the contract).

**D7 Where the signal logic runs.** On the **underlying** (index/stock) 5m/15m/1H series — the spec's conditions
(200 EMA, RSI, PDC, volume, ATR) are properties of a tradable price series with real volume, which option premiums
(illiquid, strike-hopping, expiry-decaying) are not. The option contract is named afterwards by the Orchestrator's existing
`options.choose_contract` + `premium_levels` (`ideas/options.py:142,167`). The signal carries the underlying and the
contract is a *consequence*, not an input.

**D8 (g) Unspecified thresholds → config, all UNCALIBRATED.** Section 5.2 defines each precisely. Rules:
every number is a key in the **new** `core/config/signal_engine.yaml`; nothing hard-coded; no existing yaml trading
value is edited (only a new `INTRADAY_44EMA_PULLBACK` block appended to `strategies.yaml`, status UNPROVEN — a new key for a
new mechanism, allowed by BUILD-RULES 4). Each default is commented `# UNCALIBRATED (T-246)`; `config_hash` (sha256 of the
normalised `rules`+`gateway` blocks) is stamped on every signal, state row and Engine panel.

**D9 (h) Honesty about "validated".** The spec says the logic is validated. It is **not validated on this system**: no
backtest, no live record. The family is `UNPROVEN` in `strategies.yaml`; every signal payload carries
`calibrated:false, family_status:"UNPROVEN"`; the idea's first reason line is
`UNPROVEN: rules not validated on this system (T-246 report pending)`; the Engine strip permanently shows
"UNPROVEN · UNCALIBRATED". Correction to the board wording "held by the shadow backtest gate": with the committed
`backtest_gate.mode: shadow` (`risk.yaml:107`) the gate **stores and shows** `HOLD · UNPROVEN_FAMILY` but does **not** block
routing (`backtest_gate.py:196-197`; routing change only in `enforce`, which needs T-187 + user approval). So the real
protection is (i) `gateway.mode: observe` by default and (ii) a human approving each idea. T-246's report gates any
change of either.

**D10 (i) Levels are not invented.** The engine supplies *evidence only*: `trigger_close` (underlying entry
reference) and `invalidation` (the extreme of the pullback: lowest low of the ARMED window for CE, highest high for PE —
a structural level, same role as `IntradaySignal.invalidation` in `ideas/options.py:60-80`). The Orchestrator maps it with the existing
`premium_levels(entry, spot, invalidation, contract, at, params)` (stop floor `min_risk_pct 17.5`, targets
`targets_r`) and the existing risk gate (`risk.yaml:19 entry.min_risk_reward: 1.5`). Expected and accepted consequence from
`docs/reviews/2026-10/05-trading-domain.md` (≈ section 4, lines 197-203): with `targets_r[0]=1.0` T1 reward:risk is below the
1.5 gate, so many signals will show `BLOCKED by risk gate` with the reason. That is correct fail-closed behaviour; the
engine/gateway must **not** widen targets, shrink stops or relax the gate to pass it. Option-buying framing from that review:
the idea label says "option buying", never "proven".

**D11 Other rule checks.** No order APIs (grep gate in tests). Logging only via `market_observability.configure("SIGNAL_ENGINE")`
(no file logger; operational events through `TelemetryClient.emit`; the tick spool and Parquet are *data*, not logs). SQLite
via a local `connect_db()` with `journal_mode=WAL`, `busy_timeout=30000` (same pragmas as `ideas/store.py:59-70`).
Replay/demo data flagged: payload `mode:"LIVE"|"REPLAY"`; the router refuses REPLAY into the live store. Project Insight
untouched (only its cached instruments *file* is read). AI: none. Orchestrator never imports `signal_engine`; the
engine never imports `orchestrator`, `athena`, `insight_data` or `replay_lab`: HTTP + files only.

## 3. Target design

### 3.1 Module layout (`core/signal_engine/`, new)
| File | Owner | Responsibility |
|---|---|---|
| `__init__.py`, `__main__.py` | C | `python -m signal_engine` → guard → config → service |
| `types.py` | C (step 0) | frozen dataclasses (3.3); no logic |
| `config.py` | C (step 0) | load `core/config/signal_engine.yaml` (+ env `MIA_SIGNAL_ENGINE_CONFIG`), validate, `config_hash`, `Config.rules/…` |
| `guard.py` | C | `apply_cpu_guard`, `gpu_evidence` |
| `capabilities.py` | C | lazy import probes → `{package: version|None}`, status reason |
| `collector.py`, `spool.py` | A | KiteTicker wrapper, reconnect/backoff, tick → queue → spool; fake ticker for tests |
| `bars.py` | A | tick→1m, 1m→5m/15m/60m aggregation, per-symbol `TimeframeStack` |
| `warmup.py` | A | history loader (minute_history files + REST gap fill via collector's own httpx GET) |
| `store.py` | A | Parquet writer (`symbol=/date=/part.parquet`), spool compaction, read-only DuckDB views |
| `indicators.py` | B | Numba batch + Python reference + streaming `IndicatorSeries` |
| `rules.py` | B | pure CE/PE evaluators |
| `state.py` | B | state machine `step()` + `StateStore` (SQLite) |
| `gateway.py` | C | HTTP POST to Orchestrator, retry/idempotency, observe/submit |
| `service.py`, `health.py` | C | glue loop, FastAPI app on :8005, status/health model |
| tests under `core/signal_engine/tests/` | each owner (files named per owner) | |

### 3.2 Data flow
```
Athena .env.local (token, re-read) ──► collector.py ─ KiteTicker(full, 1 conn) ─ thread ─► queue.SimpleQueue
                                                                         │
   spool.py  ◄── asyncio consumer (batch ≤ 200 ms) ─────────────────────┘     ► NDJSON spool (fsync each 1 s)
        │                      │
        │                      └─► bars.BarBuilder (1m, exchange-time, 2 s grace) ─► closed 1m
        │                                       └─► TimeframeStack → closed 5m / 15m / 60m (closed bars only)
        │                                                  └─► IndicatorSeries (per symbol × tf)
        │                                                          └─► rules.evaluate (on each CLOSED 5m bar)
        │                                                                 └─► state.step ─► Signal ─► gateway
        ▼ post-session / 5-min flush                                                          │ HTTP POST
   store.py  Parquet (bars_1m every 5 min, ticks at 15:35)  ◄── DuckDB read-only views        ▼
                                                                       Orchestrator /api/orchestrator/signals/intraday
   service.py: /health /state /signals  ─── polled by Orchestrator (Engine strip), never by the browser directly
```

### 3.3 Types (exact; C creates `types.py` in step 0, all agents import it)
```python
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

Side = Literal["CE", "PE"]
TF = Literal["1m", "5m", "15m", "60m"]

@dataclass(frozen=True, slots=True)
class Tick:
    token: int; symbol: str
    ts_exchange: Optional[datetime]      # tz-aware UTC; None if the packet had none
    ts_recv: datetime                    # tz-aware UTC, local clock
    ltp: float
    volume_cum: Optional[int]            # day cumulative volume_traded; None for indices
    ltq: Optional[int]
    prev_close: Optional[float]          # packet ohlc.close = previous session close

@dataclass(frozen=True, slots=True)
class Bar:
    symbol: str; tf: TF
    ts_open: datetime                    # tz-aware IST, bucket start (09:15-anchored)
    o: float; h: float; l: float; c: float; v: int
    source: Literal["TICKS", "HIST", "HIST_BACKFILL"]
    n_ticks: int = 0

@dataclass(frozen=True, slots=True)
class Snapshot:                          # indicators as of one CLOSED bar
    ts_open: datetime; close: float
    ema9: Optional[float]; ema21: Optional[float]; ema44: Optional[float]; ema200: Optional[float]
    rsi14: Optional[float]; atr14: Optional[float]
    vol_ma20_prev: Optional[float]       # SMA of the 20 bars BEFORE this bar (excludes it)
    warm: bool                           # every period fully seeded (>= warmup_bars_multiple * period bars)

@dataclass(frozen=True, slots=True)
class Condition:
    id: str                              # e.g. "macro_ema200_15m"
    label: str                           # human sentence with values
    ok: Optional[bool]                   # None = unknown (warm-up/missing data) -> counts as NOT satisfied
    value: Optional[float]; threshold: Optional[float]

@dataclass(frozen=True, slots=True)
class MarketContext:
    symbol: str; ts_close: datetime      # close time of bar5 (IST, tz-aware)
    bar5: Bar; prev5: Optional[Bar]
    snaps5: tuple[Snapshot, ...]         # last >= arm_lookback_bars+1 closed 5m snapshots, oldest first; [-1] is bar5
    snap15: Optional[Snapshot]; snap60: Optional[Snapshot]   # latest CLOSED 15m / 60m
    pdc: Optional[float]
    bars5: tuple[Bar, ...]               # same window as snaps5
    gap_open: bool                       # data gap not yet back-filled for this symbol
    volume_known: bool

@dataclass
class SymbolState:
    symbol: str
    state: Literal["WATCH", "ARMED", "TRIGGERED", "COOLDOWN"] = "WATCH"
    side: Optional[Side] = None
    armed_at: Optional[datetime] = None; armed_bars: int = 0
    touch_extreme: Optional[float] = None      # CE: lowest low since arming; PE: highest high
    zone_visited: bool = False
    cooldown_until: Optional[datetime] = None
    signals_today: int = 0; session: Optional[str] = None
    reason: str = ""                           # last decisive reason, shown in /state

@dataclass(frozen=True, slots=True)
class Transition:
    symbol: str; at: datetime; frm: str; to: str; side: Optional[Side]
    reason: str; conditions: tuple[Condition, ...]

@dataclass(frozen=True, slots=True)
class Signal:
    signal_id: str                       # sha256(symbol|side|session|bar5.ts_open)[:16]
    symbol: str; token: int; side: Side; session: str   # "2026-10-06"
    trigger_bar: Bar; trigger_close: float; invalidation: float; pdc: Optional[float]
    conditions: tuple[Condition, ...]; config_hash: str
    data_quality: dict                   # {"gap_open": False, "bar_sources": {"5m": "TICKS"}, "warm": True}
```

### 3.4 Message contracts

Engine → Orchestrator `POST /api/orchestrator/signals/intraday` (loopback only):
```json
{ "schema_version": 1, "source": "SIGNAL_ENGINE", "mode": "LIVE",
  "signal_id": "9f3c1a77b2d04e11", "family": "INTRADAY_44EMA_PULLBACK", "family_status": "UNPROVEN", "calibrated": false,
  "symbol": "NIFTY", "underlying_label": "NIFTY 50", "token": 256265, "side": "CE", "session": "2026-10-06",
  "trigger_bar": {"tf": "5m", "ts_open": "2026-10-06T10:20:00+05:30", "o": 24512.4, "h": 24561.0, "l": 24508.8, "c": 24557.3, "v": 1820400, "source": "TICKS"},
  "trigger_close": 24557.3, "invalidation": 24488.1, "pdc": 24471.0,
  "conditions": [
    {"id": "macro_ema200_15m", "ok": true, "value": 24557.3, "threshold": 24390.2, "label": "5m close 24,557.30 > 15m EMA200 24,390.20"},
    {"id": "macro_rsi_60m", "ok": true, "value": 57.4, "threshold": 50, "label": "1H RSI 57.4 > 50"},
    {"id": "touch_ema44", "ok": true, "value": 24508.8, "threshold": 24511.6, "label": "5m low 24,508.80 touched EMA44 24,503.10 (+0.25 ATR tolerance)"}
  ],
  "config_hash": "c41d…", "engine_version": "T-240.1", "data_quality": {"gap_open": false, "warm": true, "bar_sources": {"5m": "TICKS"}} }
```
Orchestrator response: `{"status":"accepted|duplicate|observed|blocked|refused","idea_id":"…","reason":"…"}`; `duplicate` is success (idempotent on
`signal_id`); network/5xx → engine retries 3× with 2 s back-off, then marks the signal `delivery:"FAILED"` in SQLite
(kept for the panel, **not** re-fired after 5 minutes: a stale entry is worse than none).

Engine health `GET :8005/health` (no secrets):
```json
{ "status": "READY|DEGRADED|DISABLED", "reason": "OK|MISSING_PACKAGE: numba|KITE_SESSION_INVALID|NO_UNIVERSE|…",
  "mode": "observe", "session_open": true, "ws": {"state": "connected", "connections": 1, "reconnects_today": 0},
  "last_tick_age_s": 0.4, "symbols": {"subscribed": 217, "ticking": 214, "gap_open": 0},
  "signals_today": {"triggered": 1, "submitted": 0, "blocked": 0}, "queue": {"depth": 3, "dropped": 0},
  "disk": {"free_mb": 812345, "spool_mb": 41}, "rss_mb": 212,
  "packages": {"pyarrow": "25.0.1", "polars": "1.44.2", "duckdb": "1.5.6", "numba": "0.68.0"},
  "cpu_guard": {"ok": true, "cuda_visible_devices": "", "gpu_modules": [], "gpu_libs_mapped": false},
  "config_hash": "c41d…", "calibrated": false, "family_status": "UNPROVEN" }
```
`GET /state` (per-symbol: state, side, last snapshots), `GET /signals?date=` (today's signals with conditions and delivery).
Orchestrator `GET /api/orchestrator/signal-engine` proxies `/health` + today's signals (2 s timeout; on error returns
`{"status":"DISABLED","reason":"ENGINE_UNREACHABLE"}`), the only thing the dashboard JS calls.

### 3.5 Bars and timeframe consistency

- Time base: `ts_exchange` (fallback `ts_recv` with a counter `no_exchange_ts`). 1m bucket = exchange minute; a bar is
  **closed** when a tick of a later minute arrives or `flush(now)` passes minute-end + `close_grace_seconds` (2). Ticks older than the
  closed watermark are dropped and counted (`late_ticks`), never merged (no repainting).
- Volume of a 1m bar = `volume_cum` delta between the last tick of the bar and the last tick of the previous bar (baseline: first tick
  of the session minus nothing → previous cum from `Tick.volume_cum` of the earliest tick; if cum decreases, treat as reset: baseline = 0 and log once).
  Index bars take volume from the FUT token's bars (D6).
- Minutes with no tick produce **no bar** (identical to Kite history, which omits empty minutes); series are bar-indexed.
- Aggregation, session-anchored at 09:15 IST: 5m, 15m = `floor((t-09:15)/N)`; 60m buckets 09:15, 10:15 … 14:15, 15:15 (last is a 15-minute bucket) — same as Kite's `60minute`. A higher-TF bar closes only when its
  last 1m slot has closed (the 5m bar 09:15 closes at 09:20 + grace). Signals read **closed** bars only (`snap15`, `snap60` are the last
  *closed* ones), so values never change after publication.
- Warm-up at start (`warmup.py`): (1) 1m candles from `minute_history/minute/<SYM>.json` aggregated with the same `aggregate()`
  (zero API calls); (2) today's missing minutes (late start / restart / gap) and FUT history for NIFTY/BANKNIFTY via Kite REST
  `GET /instruments/historical/{token}/minute` with the existing pacing (≤ 2.5 calls/s; 217 symbols ≈ 90 s; counted in
  `/health`); (3) spool replay for today's ticks. A 15m EMA200 needs `warmup_bars_multiple × 200` bars (default 3 → 600 bars ≈ 24 sessions):
  if history is shorter the indicator reports `warm=false`, the condition is `ok=None`, no signal (`WARMUP`).
- Previous-day close (PDC): the first packet's `ohlc.close` of the session (Kite's previous close); cross-check against the
  prior session's last stored 1m close — mismatch > 0.3 % logs one `pdc_mismatch` warning and the tick value wins; missing → condition unknown.
- Reconciliation with historical candles: every 30 min and at 15:35 the engine fetches the last N minutes of 1m history for symbols
  that had gaps or `reconcile.sample` (default 20) random symbols; mismatching bars (> `reconcile.tolerance_pct` 0.05 on OHLC or
  > 2 % volume) are **replaced in the stored Parquet** with `source=HIST` and counted in `/health.reconcile`; the in-memory series used for
  signals already published is *not* rewritten (no repainting) — but a bar that was missing (gap) is back-filled (`HIST_BACKFILL`) and the
  symbol's indicators are recomputed from the corrected series.

### 3.6 State machine
One state per symbol (CE and PE are mutually exclusive because the macro filters are opposite). Evaluated **only on a closed
5m bar** (`ts_close` = bar open + 5 min), in this order, first matching row wins:

| From | Condition (on this closed 5m bar) | To | Side effects |
|---|---|---|---|
| any | `ts_close` after `window.end` (14:30:00) or session ended | WATCH (ARMED cleared; COOLDOWN kept until expiry) | transition logged `WINDOW_CLOSED` |
| any | `gap_open` or a required indicator `warm=false` | unchanged state, **no emission** | reason `DATA_GAP` / `WARMUP` |
| WATCH | window open (`ts_close` ≥ 09:30:00 and ≤ 14:30:00) ∧ side-macro true (C1,C4) ∧ **touch** ∧ zone visited since touch (or same bar) ∧ not in cooldown ∧ `signals_today < max_signals_per_symbol_day` | ARMED | `armed_at`, `touch_extreme`, record conditions |
| ARMED | **trigger** (all of: macro, `big_candle`, `rsi_cross`, C4 PDC, volume, atr, window) | TRIGGERED | build `Signal`; `signals_today += 1` |
| ARMED | macro false ∨ close < EMA44 − `invalidate_below_ema_atr`·ATR ∨ RSI5 < `rsi_disarm_below` ∨ `armed_bars > armed_max_bars` | WATCH | reason names which; conditions logged |
| ARMED | otherwise | ARMED (`armed_bars += 1`, update `touch_extreme`) | |
| TRIGGERED | gateway call made (or observe-mode record) — transient within the same step | COOLDOWN | `cooldown_until = ts_close + 30 min` (`cooldown.minutes`); applies to both sides |
| COOLDOWN | `ts_close` ≥ `cooldown_until` | WATCH | bars before expiry cannot satisfy touch/zone for the next arming (`armed lookback starts at cooldown_until`) |
| any | new session (first bar of a new date) | WATCH, counters reset | cooldown cleared |

Persistence and restart: `signals` (PK `signal_id`) and `transitions` tables in `state/engine.sqlite3` (WAL, busy_timeout 30000).
State is a pure function of today's closed bars plus the `signals` table, so recovery = warm-up (3.5) → replay today's closed 5m bars
through `step()` with `emit=False` → mark states; a replayed trigger whose `signal_id` already exists is *not* re-emitted; one that
does not exist and is older than `gateway.max_signal_age_min` (5) is stored as `STALE_ON_RECOVERY` and never sent. Cooldown is
rebuilt from the `signals` table. At 14:30 ARMED states drop to WATCH; at 15:35 the session-end job flushes Parquet, compacts the spool, resets state, and the
service idles until 08:45 next trading day (market calendar `core/config/market_calendar.json`, read directly).

### 3.7 Rule evaluators (pseudocode; every number is a config key, section 5)
All "ATR" is the 5m ATR14 at the evaluated bar; ε comparisons are strict as written; any `None` input → `Condition.ok=None`.
```python
def evaluate(side, ctx, st, cfg):                         # rules.py, pure
    r = cfg.rules; s = +1 if side == "CE" else -1         # PE = mirror image through s
    b, sn = ctx.bar5, ctx.snaps5[-1]; a = sn.atr14
    # C1 macro trend (15m EMA200, 1H RSI)
    c1a = s*(b.c - ctx.snap15.ema200) > 0
    c1b = s*(ctx.snap60.rsi14 - r.macro.rsi_1h_level) > 0                       # CE: > 50, PE: < 50
    # C4 value anchor
    c4  = s*(b.c - ctx.pdc) > 0
    # C2a touch / pierce of the 5m EMA44 (this bar or any bar since arming / within arm_lookback_bars)
    def touched(x, snap, atr_x):                          # x is a bar, snap its snapshot
        near   = (x.l <= snap.ema44 + r.pullback.touch_tolerance_atr*atr_x) if s>0 else (x.h >= snap.ema44 - r.pullback.touch_tolerance_atr*atr_x)
        pierce = (x.l >= snap.ema44 - r.pullback.max_pierce_atr*atr_x) if s>0 else (x.h <= snap.ema44 + r.pullback.max_pierce_atr*atr_x)
        return near and pierce                            # touched or pierced, but not a collapse through the EMA
    # C3a RSI zone visited: some bar in the lookback has RSI5 in zone (CE [40,50]; PE [50,60])
    # C2b big candle (trigger bar):
    body   = s*(b.c - b.o); rng = b.h - b.l
    big    = body >= r.big_candle.body_atr_min*a
             and rng > 0 and body/rng >= r.big_candle.body_to_range_min
             and ((b.c - b.l)/rng if s>0 else (b.h - b.c)/rng) >= r.big_candle.close_in_range_min
             and s*(b.c - sn.ema44) >= r.big_candle.close_beyond_ema_atr*a
    # C3b RSI reclaim: previous bar on the pullback side of 50 and this bar across it
    cross  = s*(prev.rsi14 - r.rsi.cross_level) <= 0 and s*(sn.rsi14 - r.rsi.cross_level) > 0
    # C5 liquidity: bar volume > 1.5 x SMA20 of the 20 PREVIOUS 5m bars (excludes the trigger bar)
    c5 = ctx.volume_known and b.v > r.volume.ratio_min * sn.vol_ma20_prev
    # C6 volatility: ATR14 (5m) >= max(atr_min_pct_of_price % of close, per-symbol floor)
    c6 = a >= max(r.atr.min_pct_of_price/100*b.c, r.atr.min_abs_by_symbol.get(sym, 0))
    # C7 window, C8 cooldown are enforced by state.step (table 3.6), but are reported as Conditions too.
    return Evaluation(arm_ok = c1a and c1b and c4 and touch_seen and zone_seen,
                      trigger_ok = c1a and c1b and c4 and big and cross and c5 and c6 and window_ok and not cooldown, conditions=[...all with values...])
```
CE parameters: zone [40, 50], cross level 50 upwards, `touch` uses lows, `big` is a green candle.
PE (exact inverse): `macro.rsi_1h_level` same 50 but `<`, price < EMA200(15m), price < PDC, touch uses **highs** reaching up
to EMA44 from below, zone [50, 60] (= 100 − [40, 50], config `pe.rsi_zone`), cross level 50 **downwards**, red candle with
close in the bottom `close_in_range_min` of its range and `close ≤ EMA44 − close_beyond_ema_atr·ATR`.
`invalidation` = CE: min(low of ARMED bars incl. trigger bar), PE: max(high …); if that makes risk < 0.25 ATR or > 3 ATR the
signal is still emitted but carries `invalidation_quality:"NARROW|WIDE"` and the Orchestrator's risk gate decides (the engine does not move it).

### 3.8 Indicators (B)
`indicators.py`: `ema(values, period)`, `sma(values, period)`, `rsi_wilder(closes, period=14)`, `atr_wilder(h, l, c, period=14)`
return `list[float|None]` (None until seeded). Algorithms: EMA seeded by the SMA of the first `period` values then `α=2/(p+1)`; RSI/ATR
Wilder smoothing seeded by the simple mean of the first `period` changes/true ranges (true range uses the previous close; the first bar's TR = h−l).
Numba: `@njit(cache=False, nogil=True)` array kernels (`_ema_nb` …) used when `numba` imports (cache off: the service user's home/`__pycache__`
may be read-only); pure-Python `*_ref` versions always present and bit-for-bit equal within 1e-9 (test). Streaming: `IndicatorSeries(tf, periods)`
with `seed(bars)` (batch) and `push(bar) -> Snapshot` (O(1) update using the same recurrences); test: seed(N)+push(M) equals batch(N+M).
Polars: `polars_batch(df)` computes the same columns with `ewm_mean`-compatible SMA seeding **only for T-246 replay**; it must match
`ema()` within 1e-6 or the replay uses the numba path (decision left to D with a test). Thread caps from the guard.

### 3.9 Failure modes
| Failure | Detection | Behaviour | Logged / alerted (via `market_observability`) |
|---|---|---|---|
| WebSocket drop | `on_close/on_error`, tick age > 10 s in session | KiteTicker auto-reconnect (`reconnect_interval` 5 s, ≤ 50 tries) then our supervisor loop re-creates it with back-off 5→60 s; status DEGRADED | `ws_disconnected` (≤ 1/min), `ws_reconnected` with gap seconds |
| Data gap (ticks are not replayable) | disconnect span / minutes with no ticks while the symbol had ticks before and the market is open | affected symbols `gap_open=true`; no signal for them; on reconnect REST back-fill the minutes (`HIST_BACKFILL`), recompute indicators, clear flag | `gap_detected{symbols,minutes}`, `gap_backfilled` |
| Token expired / not logged in | 403 / `TokenException` / no token in file | DEGRADED `KITE_SESSION_INVALID`, retry 60 s re-reading the file; never login; no orders | one `kite_session_invalid` per 10 min (T-207: expected on a non-live machine) |
| Disk full / write error | `OSError`/free < `disk.min_free_mb` (500) | **fail closed**: stop emitting signals (no evidence, no alert), keep in-memory state, DEGRADED `DISK` | `disk_low` |
| Package missing | capability probe at start | DISABLED with names (D3); service stays up | `engine_disabled{reason}` once |
| Clock skew | `ts_recv − ts_exchange` median > 5 s for 2 min | bars/windows use exchange time; DEGRADED `CLOCK_SKEW`; signals still allowed only if skew < `clock.max_skew_s` (15) | `clock_skew` |
| Orchestrator down | gateway POST fails | 3 retries, then `delivery=FAILED` (not re-fired later); engine keeps running | `gateway_failed` |
| Queue overflow | `SimpleQueue` depth > 50 000 | drop oldest ticks, count `dropped`, DEGRADED | `queue_overflow` |
| Crash/restart | systemd `Restart=on-failure` | spool replay + recovery (3.6) | `engine_started{recovered_bars}` |
| Corrupt spool line | JSON error | skip the line, count | `spool_corrupt` |

### 3.10 Operations, UI and security surface
- Telemetry: `configure("SIGNAL_ENGINE")`; add `'SIGNAL_ENGINE'` to `orchestrator/operations.py:17 SERVICES` (one-line edit, C). Events listed above
  appear in the existing Operations tab. Add `mia-collector` to `scripts/watchdog.sh` CHECKS (`http://127.0.0.1:8005/health`),
  `scripts/verify.py` SERVICES (**warn, not fail**, so a missing engine never rolls back a release) and `Start-MarketMind.ps1` port list (shared files: minimal edits, C).
- `/health` returns 200 always (even DISABLED) so supervision sees "up"; the *reason* is in the body.
- Orchestrator dashboard (`orchestrator/dashboard/index.html`, one small additive block + JS poll of `/api/orchestrator/signal-engine`
  every 30 s with the existing poll loop): **Engine strip** `READY|DEGRADED|DISABLED` badge, reason, last tick age, symbols
  ticking/subscribed, signals today (triggered / submitted / blocked), mode `OBSERVE|SUBMIT`, and the fixed text
  `UNPROVEN · UNCALIBRATED rules — not validated on this system`. A table of today's signals: time, symbol, side, status
  (observed/accepted/blocked + reason), expandable condition list.
- Signal idea card (reasons list of the idea): first line the UNPROVEN notice; then one line per condition with the value and
  threshold (`✓ 5m close 24,557.30 > 15m EMA200 24,390.20`), the invalidation level and the `config_hash`; unknown conditions are impossible on a
  triggered signal (all true by construction). Blocked signals (risk gate / contract not found / ban list) are listed with the reason and never reach the inbox.
- Phone access: unchanged (T-231 home Wi-Fi behind the existing login). Tailscale: documentation only (out of scope, needs the user).

## 4. Orchestrator integration (C; shared files edited minimally)
New `orchestrator/signals_router.py` (`build_router(config, service, live) -> APIRouter`, included in `api.py` with one line next to
`build_ideas_router`, ~api.py:340-343). Endpoints: `POST /api/orchestrator/signals/intraday`, `GET /api/orchestrator/signal-engine`.
POST logic: (1) validate schema (`schema_version==1`, `source=="SIGNAL_ENGINE"`, `mode=="LIVE"`, else `refused`; REPLAY never touches the live store);
(2) `duplicate` if idea_id (= `stable_id(family, symbol, side, session, trigger_bar.ts_open)`) already stored; (3) fail-closed checks:
engine `gateway.mode == "observe"` → store signal record only, return `observed`; symbol F&O-banned (`ban_list.banned_symbols`) → `blocked BAN_LIST`;
session not live/outside 09:30-14:30 → `blocked WINDOW`; `max_ideas_per_session` (default 3, `signal_engine.yaml gateway`) exceeded → `blocked BUDGET`;
(4) contract: `service.catalogue()` + `options.choose_contract(contracts, spot=trigger_close, side, session, params)`; none → `blocked NO_CONTRACT`;
(5) entry premium: latest 1m close of the chosen contract via the same helper pattern as `service.staged_pass` (`ideas/service.py:238-295`, option 1m history through `_history`), then
`options.premium_levels(entry, spot, invalidation, contract, at, params)`; `None` → `blocked LEVELS`; (6) build `Idea` (`lifecycle.open_idea`, kind `OPTION`, side `BUY`, family
`INTRADAY_44EMA_PULLBACK`, horizon `OPTION`, reasons = UNPROVEN line + condition lines, `underlying_invalidation=invalidation`) and `store.save_ideas([idea])`, which applies the
existing backtest-gate shadow verdict and inbox routing; the T-198 risk gate runs at approval as for all ideas. Returns `accepted` + `idea_id`. No call to the notifier, no order API.
`strategies.yaml` gains `INTRADAY_44EMA_PULLBACK: {class: UNPROVEN, mapping: none, status: UNPROVEN, vehicle: option_buying}` (no `direction_filter`: the engine's own macro filter applies;
documented). `policy.py` budgets are untouched (a separate engine cap applies); `silence_duplicate_options` still dedups one option idea per underlying/side/session by earliest.

## 5. Configuration
### 5.1 `core/config/signal_engine.yaml` (new; C creates in step 0)
```yaml
schema_version: 1
enabled: true                 # also env MIA_SIGNAL_ENGINE=off in /etc/mia/orchestrator.env
strict_stack: true            # missing pyarrow/polars/duckdb/numba -> DISABLED (D3)
data: {root: null, spool_keep_days: 3, bars_flush_minutes: 5, disk: {min_free_mb: 500}}   # null -> <mia>/replay_lab/data/market_minds
universe: {indices: ["NIFTY 50", "NIFTY BANK"], stocks: fno_all, max_symbols: 300, subscribe_options: false, index_volume_from: FUT}
ws: {connections: 1, mode: full, reconnect_interval_s: 5, reconnect_tries: 50, stale_after_s: 10}
cpu: {threads: 2}
sessions: {watch_from: "08:45", idle_after: "15:40", close_grace_seconds: 2}
warmup: {bars_multiple: 3, rest_calls_per_second: 2.5, fut_history_days: 3}
reconcile: {every_minutes: 30, sample: 20, tolerance_pct: 0.05, volume_tolerance_pct: 2.0}
clock: {max_skew_s: 15}
gateway:
  mode: observe               # observe (record + show only) | submit (create approvable ideas). User decision.
  url: http://127.0.0.1:8001/api/orchestrator/signals/intraday
  max_ideas_per_session: 3    # UNCALIBRATED
  max_signal_age_min: 5
  retries: 3
rules:                        # EVERY value below: UNCALIBRATED (T-246), uncalibrated != validated
  indicators: {ema: [9, 21, 44, 200], rsi: 14, atr: 14, vol_ma: 20}
  window: {start: "09:30", end: "14:30"}      # bar-close time, inclusive
  cooldown: {minutes: 30, max_signals_per_symbol_day: 2}
  macro: {ema200_tf: 15m, rsi_tf: 60m, rsi_1h_level: 50}
  pullback: {touch_tolerance_atr: 0.25, max_pierce_atr: 1.0, arm_lookback_bars: 6, armed_max_bars: 12}
  rsi: {pe_zone_mirror: true, zone_lo: 40, zone_hi: 50, cross_level: 50, disarm_below: 35}   # PE zone = [100-hi, 100-lo]
  big_candle: {body_atr_min: 0.8, body_to_range_min: 0.55, close_in_range_min: 0.70, close_beyond_ema_atr: 0.25}
  invalidate_below_ema_atr: 1.0
  volume: {ratio_min: 1.5, ma_excludes_trigger_bar: true}
  atr: {min_pct_of_price: 0.10, min_abs_by_symbol: {}}
  pdc: {mismatch_warn_pct: 0.3}
```
Rationale for the proposed definitions: *big candle* = body ≥ 0.8 ATR, ≥ 55 % of the range, close in the top 30 % of the range, and
closing at least 0.25 ATR beyond the EMA44 — momentum plus "closes strong above the EMA" without a fixed point value.
*Touch/pierce* in ATR units (instrument-independent): low within +0.25 ATR of EMA44 but not more than 1 ATR below it. *RSI reclaim*: some bar in the
armed window had RSI5 in 40-50, then RSI5 goes from ≤ 50 to > 50 on the trigger bar. *Volume MA* excludes the trigger bar (otherwise the bar inflates its own
average). Known weakness: a rolling 20-bar MA at 09:30 still contains yesterday's quiet afternoon bars, which flatters the ratio at the open; T-246 must
report ratio distribution by time of day. ATR floor 0.10 % of price is a placeholder; T-246 prints the per-symbol ATR% distribution so the user can set it.

## 6. Build plan for tonight
Rules for all agents: `BUILD-RULES.md`; engine package imports nothing from other MIA services; tests in `core/signal_engine/tests/`
(`conftest.py` by C adds `core/` to path; run: `cd /mnt/d/Projects/MarketMind/core && /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider signal_engine/tests`).
Tests needing polars/pyarrow/duckdb/numba use `pytest.importorskip`, **and** builders install the optional packages in a throwaway venv
(`python3.10 -m venv /tmp/se-venv --system-site-packages` is not allowed to alter `/opt`) to run them for real. Nobody installs into `/opt/marketmind`.
### Step 0 (C, first 20 min — unblocks everyone)
`core/config/signal_engine.yaml` (5.1), `signal_engine/__init__.py`, `types.py` (3.3 verbatim), `config.py`
(`load_config(path=None) -> Config`; attribute access `cfg.rules.pullback.touch_tolerance_atr`; `config_hash(cfg) -> str`; env override of root), `tests/conftest.py`.
### Agent A — collector, bars, store (T-241)
Files: `collector.py`, `spool.py`, `bars.py`, `warmup.py`, `store.py`, `tests/fake_ticker.py`, `tests/test_collector.py`, `test_bars.py`, `test_store.py`, `test_warmup.py`.
Interfaces:
```python
# collector.py
class TickerPort(Protocol):                         # real: KiteTickerAdapter ; test: FakeTicker
    def start(self, tokens: list[int], on_tick: Callable[[list[dict]], None], on_state: Callable[[str, str], None]) -> None
    def stop(self) -> None
def read_credentials(env_file: Path | None = None) -> tuple[str | None, str | None]       # same pattern as insight_data/kite.py:37
class Collector:
    def __init__(self, cfg, port: TickerPort, spool: "SpoolWriter", universe: "Universe", clock=time.time)
    async def run(self, sink: Callable[[Tick], None]) -> None     # supervise: reconnect/back-off, token re-read, gap events
    def stats(self) -> dict                                       # ws state, last_tick_age_s, reconnects, dropped, gaps
@dataclass class Universe: tokens: dict[str, int]; volume_token: dict[str, int]; kinds: dict[str, str]
def load_universe(cfg, mia_root: Path, insight_cache: Path | None) -> Universe              # D6; raises NoUniverse
# spool.py
class SpoolWriter: def __init__(self, root: Path, fsync_every_s: float = 1.0); def append(self, t: Tick) -> None; def close(self)
def replay_spool(root: Path, day: date) -> Iterator[Tick]      # skips corrupt lines, counts them
# bars.py
class BarBuilder: def __init__(self, symbol: str, grace_s: int = 2); def on_tick(self, t: Tick) -> list[Bar]; def flush(self, now_exchange: datetime) -> list[Bar]; late_ticks: int
def aggregate(bars_1m: Sequence[Bar], tf: str, include_partial: bool = False) -> list[Bar]       # 09:15-anchored, Kite-compatible
class TimeframeStack:
    def __init__(self, symbol: str, caps: dict[str, int]); def add_1m(self, bar: Bar) -> dict[str, list[Bar]]   # newly CLOSED 5m/15m/60m
    def series(self, tf: str) -> list[Bar]; def seed(self, bars_1m: Sequence[Bar]) -> None
# warmup.py
def load_minute_history(path: Path, upto: date) -> list[Bar]
async def fetch_today_minutes(client: httpx.AsyncClient, base: str, auth: str, token: int, symbol: str, start: datetime, end: datetime, limiter) -> list[Bar]   # source HIST
# store.py
class ParquetStore:
    def __init__(self, root: Path)
    def write_bars(self, symbol: str, day: date, bars: Sequence[Bar]) -> Path          # tmp + atomic rename; zstd
    def compact_ticks(self, day: date) -> dict[str, int]                               # spool -> ticks/symbol=/date=/part.parquet, verify count, then mark spool deletable
    def replace_bars(self, symbol: str, day: date, fresh: Sequence[Bar]) -> int        # reconciliation
def duckdb_views(root: Path):                                                          # read_only connection, hive_partitioning=true
```
Order: types → `bars.py`+tests (pure, fastest) → `spool.py` → `store.py` → `collector.py` + FakeTicker → `warmup.py`.
Acceptance: (1) fake ticks over 2 sessions give 1m/5m/15m/60m bars equal to a hand-computed table, and equal to `aggregate()` of the
same 1m (and, for a recorded fixture of Kite minute candles, equal to the Kite-style 5m/15m/60m bucketing); (2) late tick never mutates a closed bar; (3) volume from cumulative deltas incl. reset; (4) kill the process mid-stream (truncated last NDJSON line) → `replay_spool` yields every complete tick, no duplicates, bars rebuilt identically; (5) FakeTicker disconnect/reconnect → gap event, no duplicate bars, `last_tick_age_s` rises then resets; (6) token file changes between connects → new token used, never logged (test greps captured logs); (7) Parquet written atomically, readable by `duckdb_views` read-only with `hive_partitioning=true`, symbol/date columns correct, a second writer never blocks a reader; (8) `Collector` asserts `connections <= 1` and imports no order API (`place_order|modify_order|cancel_order` grep over the package = 0).

### Agent B — indicators, rules, state machine (T-242, T-243)
Files: `indicators.py`, `rules.py`, `state.py`, `tests/test_indicators.py`, `test_rules.py`, `test_state.py`.
```python
# indicators.py
def ema(values: Sequence[float], period: int) -> list[float | None]; def sma(...); def rsi_wilder(closes, period=14); def atr_wilder(h, l, c, period=14)
def ema_ref(...); def rsi_ref(...); def atr_ref(...)                       # pure Python oracles (numba path must match to 1e-9)
class IndicatorSeries:
    def __init__(self, tf: str, ema_periods=(9, 21, 44, 200), rsi=14, atr=14, vol_ma=20, warm_multiple=3)
    def seed(self, bars: Sequence[Bar]) -> None; def push(self, bar: Bar) -> Snapshot; def snapshots(self, n: int) -> tuple[Snapshot, ...]
def have_numba() -> bool
# rules.py
@dataclass(frozen=True) class Evaluation: side: Side; arm_ok: bool; trigger_ok: bool; touch: bool; zone_visited: bool; conditions: tuple[Condition, ...]; invalidation: float | None
def evaluate(side: Side, ctx: MarketContext, st: SymbolState, rules_cfg) -> Evaluation          # pure; 3.7
# state.py
def step(st: SymbolState, ctx: MarketContext, cfg, *, emit: bool = True) -> tuple[SymbolState, list[Transition], Signal | None]   # pure, deterministic, returns a NEW state
class StateStore:
    def __init__(self, path: Path); def record(self, transitions: Sequence[Transition]) -> None
    def save_signal(self, sig: Signal, delivery: str, response: dict | None) -> bool           # False if signal_id exists
    def signals(self, session: str) -> list[dict]; def today_state(self, session: str) -> dict[str, SymbolState]
```
Acceptance: (1) EMA/RSI/ATR equal a reference computed independently in the test (hand-checked small series + numpy loop) to 1e-9; numba == ref; streaming == batch; (2) warm-up flags false until `warm_multiple × period` bars;
(3) table-driven rule tests for **every boundary**: touch exactly at tolerance, pierce at max_pierce, body 0.79 vs 0.80 ATR, close in range 0.69/0.70, RSI 50.0 vs 50.01, zone edges 40/50, volume 1.50 vs 1.51× (strictly greater), ATR floor, PDC equal (not >), each condition `None` → not satisfied; (4) PE tests are the mirrored fixtures of CE (same code path, negated prices);
(5) state machine: full WATCH→ARMED→TRIGGERED→COOLDOWN→WATCH walk; window edges 09:29:59/09:30/14:30/14:30:01; ARMED expiry/disarm reasons; 30-minute cooldown exact; `max_signals_per_symbol_day`; gap/warm-up suppress emission; new-session reset; (6) restart recovery: replaying the same bars with `emit=False` after a crash reproduces the same state and does not re-emit; `signal_id` deterministic; (7) SQLite uses WAL + busy_timeout 30000 (assert pragmas); (8) every Transition carries the Conditions values that decided it.

### Agent C — gateway, Orchestrator, dashboard, config, packaging, docs (T-244, T-245 + glue)
Order: Step 0 → `guard.py`, `capabilities.py`, `health.py` → Orchestrator side (`signals_router.py`, `strategies.yaml` block, `operations.py`, `api.py` include) with tests using a throwaway Orchestrator app and temp DB (no Kite) → `gateway.py` → `service.py` (after A and B land) → dashboard strip → packaging (`requirements/signal-engine.optional.txt`, `bootstrap-wsl.sh` best-effort install + unit render + `systemctl enable` and `start || true` **outside** the `UNITS` list that gates the health wait, `mia-collector.service.in` with `DevicePolicy=closed`, `UMask=0027`, `User=@USER@`, env caps, `ExecStart=@APP_DIR@/.venv/bin/python -m signal_engine`, `watchdog.sh`, `verify.py` WARN-only, `Start-MarketMind.ps1` port 8005) → `docs/OPERATIONS.md` section.
```python
# gateway.py
class Gateway:
    def __init__(self, cfg, client: httpx.AsyncClient | None = None, store: StateStore | None = None)
    async def deliver(self, sig: Signal) -> dict   # builds the 3.4 JSON; observe mode still POSTs (Orchestrator answers "observed"); retries; never raises
def signal_to_payload(sig: Signal, cfg, engine_version: str) -> dict
# guard.py: apply_cpu_guard(cfg) -> dict ; gpu_evidence() -> dict ; capabilities.py: probe() -> dict[str, str | None]; status_reason(cfg, probe) -> tuple[str, str]
# service.py: async def main() -> None ; def create_app(engine) -> FastAPI   # /health /state /signals
```
Acceptance: (1) Orchestrator tests: valid LIVE payload in `submit` mode → one `PENDING_APPROVAL` inbox item with all condition lines and the UNPROVEN line, `backtest_gate` verdict stored (shadow, `HOLD UNPROVEN_FAMILY`), nothing forwarded (`NOTIFICATION_FORWARDING_ENABLED` unset), same payload again → `duplicate`; `observe` → `observed`, no inbox row; REPLAY/ wrong schema → `refused`; banned symbol, no contract, risk-gate-failing levels → `blocked` with reason and no inbox row; (2) strategies.yaml/gate tests still pass (full orchestrator suite, `insight_data`, `trade_tracker`); (3) `apply_cpu_guard` sets the env keys before numba import (subprocess test); `/health` reports DISABLED with the missing package name when polars is masked (monkeypatch import) and the service stays up; (4) installer: `bootstrap-wsl.sh` passes `bash -n` and an optional-install failure path (simulated `pip` failure) prints a warning and continues (shell test like `scripts/test-*.sh`); the lock file and `.lock-hash` logic untouched; (5) `node --check` on the dashboard JS; strip renders READY/DEGRADED/DISABLED from a stubbed endpoint; (6) grep: no `place_order|modify_order|cancel_order` in any new file; no secrets or token values in `/health`, `/state`, logs.
If a fifth agent is available, split C: C1 = Orchestrator side + dashboard + strategies/operations; C2 = engine glue + packaging + docs.

### Agent D — replay validation for T-246 (after B's `rules.py`/`state.py` and A's `aggregate()` are importable, ~+90 min)
Files: `core/replay_lab/signal_engine_replay.py` (new), `core/replay_lab/reports/signal_engine_T-246.md/.json` (output). It may import `signal_engine` (replay_lab is a tool, not a service).
Flow: for each symbol in `replay_lab/data/minute_history/minute/*.json` → `aggregate` 5m/15m/60m → `IndicatorSeries` → `step()` day by day with PDC from the prior session (`emit=True`, state reset each day) → list of `Signal`s. Outcomes on the **underlying**: MFE/MAE in ATR and in R (R = |trigger_close − invalidation|), share reaching +1R / +1.5R before −1R within the session, bars to resolution; counts per symbol, side, hour, month, regime-free. Option P&L only via the existing modelled path if reuse of `replay_lab/backtest/engine.py` BS pricing + `config/costs.yaml` takes < 30 min — else the report says "option P&L after costs not computed" (never invented). Also prints: ATR% distribution per symbol (to set `atr.min_pct_of_price`), volume-ratio distribution by time of day, how many signals the risk gate's `min_risk_reward 1.5` would block given `targets_r`.
Report states: sample sizes, date span, "UNCALIBRATED, no claim of edge; parameters not tuned on this sample (any tuning must use a holdout)"; the family remains UNPROVEN. Acceptance: deterministic (same output twice), a unit test on a synthetic day with one planted setup yields exactly one signal with the expected conditions; the report is generated by a command documented in its header (`python -m replay_lab.signal_engine_replay --from … --to …`). Replay data is labelled `mode: REPLAY` everywhere and never posted to the Orchestrator.
### Order and timeline
`t+0 C: step 0` → `A: bars/spool/store` ∥ `B: indicators → rules → state` ∥ `C: guard/capabilities/health/router/config/packaging` → `t+~2h A collector+warmup, B finished` → `C: gateway + service.py + dashboard` → `D: replay` → lead integrates, runs the full gates (BUILD-RULES 6) and a **throwaway** instance on a spare port with the FakeTicker (no Kite) before the release train (T-247).

### Out of tonight's scope (explicit)
Redis (D2); Tailscale (documentation only, user must install it); option-contract tick subscription and option-premium indicators; same-time-of-day volume baselines; any
parameter tuning; enabling `gateway.mode: submit` (user decision after observing); changing `backtest_gate.mode` or the risk gate; Telegram/Notifier; AI explanation of signals (AIAD migration rule: no new AI in MIA); GPU anything;
cloud sync; a second Kite connection; multi-timeframe 3m/1m rules; 2060/dev-machine collection (the dev box lacks a live token by T-207).
### Release checklist for the live machine (for T-247, user-facing)
Update MarketMind → `marketmind verify` (collector row may say WARN, not FAIL) → `curl -s localhost:8005/health | jq '.status,.reason,.packages,.cpu_guard'` expects `READY`, four packages versioned, `cpu_guard.ok:true`;
if `DISABLED MISSING_PACKAGE`, run `sudo -u mia /opt/marketmind/mia/.venv/bin/pip install -c /opt/marketmind/mia/requirements/runtime.lock.txt -r /opt/marketmind/mia/requirements/signal-engine.optional.txt` then `sudo systemctl restart mia-collector`;
check `free -m` and `.wslconfig` (engine < 400 MB, 2 threads); at 09:16 confirm `last_tick_age_s` < 10 and `symbols.ticking` ≈ subscribed; after the close confirm `market_minds/ticks/` and `bars_1m/` exist for the day.
