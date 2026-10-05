# Alignment of the user's "Verification Prompt — Market Minds" draft with what was built (5 Oct 2026, night)

Principle applied (user): do not force anyone's decision on functionality or logic; use industry-adopted methods. So
where the draft and the build differ I state the difference, give the industry-standard practice and the evidence, and
list what needs the user's confirmation. Nothing here changes a trading rule.

## 1. Verified facts (checked live on 5 Oct from this machine)
| Draft item | Result | Evidence |
|---|---|---|
| `numta` exists | VERIFIED | PyPI, 0.2.0 (27 Feb 2026), MIT, Python >=3.8. "GPU batch" capability NOT checked (do not rely on it). |
| `ta-numba` exists | VERIFIED, with a catch | PyPI 0.4.0 (13 Feb 2026), MIT, **needs Python >=3.11; the MIA venv is 3.10** (AIAD's venv is 3.11). Not used. |
| `jbqlab` exists | VERIFIED | PyPI 1.0.3 (23 Feb 2026), MIT, Python >=3.10. Not used (the repo already has its own backtest engine with costs, holdout and certification). |
| `Spectre` (GPU backtester) | PARTLY FALSE as stated | The PyPI name `spectre` is an empty placeholder (0.0.1, 2017). The GPU backtester of that name is a separate GitHub project, not installable from PyPI under that name. Not used. |
| Polars / DuckDB / PyArrow / Numba | VERIFIED, in use | polars 1.44.2 (Sep 2026), duckdb 1.5.6, pyarrow 25.0.1 (Apache-2.0), numba 0.68.0 (BSD); all Python >=3.10, installed and tested in the MIA venv. |
| Kite client | VERIFIED, in use | `kiteconnect` 5.2.2 (MIT), the official client. |
| RAPIDS `cudf-cu12` | exists (26.8.1, Apache-2.0, Python >=3.11) | **Not used** on purpose: the 5070 Ti's VRAM is occupied by the local Qwen model, and the master prompt forbids GPU data work. Blackwell (sm_120) support was not tested because nothing in the engine touches the GPU. |
| Claim M: layout `symbol=X/date=Y.parquet` | **FALSE for DuckDB** | Tested: with a file named `date=2026-10-05.parquet`, DuckDB 1.5.6 exposes **no `date` column**. The directory layout `symbol=X/date=Y/part.parquet` returns `date` typed as a real date. The build uses the directory layout. |
| Claims A–D (Kite ticks not replayable, history is minute candles, 3 connections / 3000 instruments per key) | VERIFIED against Kite's WebSocket docs by the design agent; the engine is built around them (spool + gap detection + REST back-fill of minute candles). |
Not verified tonight (marked as such, do not rely on them): the MQL5 "42% to 61% over 127 trades" statistic, the JoeBlowTA /
TZ RSI Screener / moonbdbot descriptions, Polars benchmark numbers, Tailscale free-tier limits (check tailscale.com/pricing;
my recollection is a free personal plan with a small user count and about 100 devices — verify before relying on it).

## 2. Alignment: draft versus build
| Draft item | Built? | Notes |
|---|---|---|
| Kite WebSocket collector, asyncio, auto-reconnect, disk-backed queue (Claim N) | YES | `mia/signal_engine/collector.py`, `spool.py`: crash-safe spool, replay after crash, gap events. Never logs in. |
| Parquet cold store, DuckDB read-only (Claims K, M) | YES (layout corrected) | Hive directory layout; DuckDB in-memory read-only views; no write connection during the session. |
| Redis hot state (Claim J) | NO, by architect decision | In-process state exposed on `:8005/state`, plus SQLite/Parquet. One fewer service to supervise on the live machine. Easy to add later if wanted; not needed for 235-400 symbols. |
| Streaming indicator engine on a *verified* library | YES, own code | EMA/RSI(Wilder)/ATR/volume MA written in NumPy/Numba with a pure-Python fallback and checked against hand-computed values and the existing indicator module; no unverifiable library is used. |
| Signal state machine WATCH→ARMED→TRIGGERED→COOLDOWN | YES | `state.py`, persisted, idempotent per bar. |
| MTF gate: 15m EMA200, 1H RSI>50, 5m RSI 40–50 then reclaim 50, price > PDC, volume > 1.5x MA20, ATR floor, 09:30–14:30, 30-min cooldown | YES | `rules.py`; every threshold in `mia/config/signal_engine.yaml`. |
| **44 EMA touch + "big green candle" trigger zone** | YES — but **NOT in this draft** | The master prompt you gave me includes it; the draft's section 4 does not. Needs your confirmation which is intended (T-305). |
| Cooldown / alert flooding | built, but see 3 | Observe-only by default. |
| Scanner over the top 400 liquid symbols | PARTLY | The universe is the ~235 F&O symbols with nightly 1-minute history plus indices. Indices borrow volume from their futures. A liquidity-ranked 400-symbol universe is a follow-up (T-306). |
| VWAP, PDH/PDL, relative volume indicators | NO | Only PDC is built. Candidates as optional, config-switchable filters (T-303). |
| Back-fill 60 days of 1-minute candles into Parquet; DuckDB views | PARTLY | The nightly job already holds 66 sessions for 235 symbols in the existing format and the engine warms up from it; they are not yet in the engine's Parquet layout (T-302). |
| Backtest with costs, slippage, spread, walk-forward, promote only if out-of-sample survives | **NO for this engine** | The repo has the machinery (costs, holdout, certification: T-225) but the signal family is not wired into it. Only a descriptive replay exists (underlying only, no costs). This is the most important open item (T-301). |
| Shadow mode one week before going live | PARTLY | Observe mode exists, but observed signals are **not outcome-tracked**, so a week of shadow would produce no scored evidence (T-300). |
| Remote access without a public IP (Tailscale) | NO | Built: home Wi-Fi only, behind a login (your earlier choice). Tailscale was not built (needs your install and a decision; T-304). |
| FastAPI + WebSocket remote dashboard | YES (different shape) | The Engine strip on the Orchestrator page; phone access behind a login. No separate engine dashboard. |
| GPU usage | NONE | CPU only (Polars/DuckDB/Numba), enforced by a guard that hides the GPU and blocks GPU modules. Blackwell compatibility is therefore moot for the engine. |

## 3. What the evidence says about the rules (industry-standard review, not our preference)
- Replay over 66 sessions (42 evaluable): about 28 signals per day across the universe, 27.8% reach 1R before the stop,
  mean -0.07R gross on the underlying, before any option cost. See `08-signal-engine-replay.md`. No evidence of an edge.
- Industry-standard handling of a rule set like this: (1) fix the rules and the costs model BEFORE looking at results;
  (2) evaluate net of brokerage/STT/exchange charges/GST/slippage/spread; (3) walk-forward or a held-out period with a
  minimum trade count and a confidence interval; (4) adjust for multiple testing when several variants are tried;
  (5) run forward in shadow mode and compare with the backtest; (6) only then allow it to alert. T-300, T-301 and T-305
  implement exactly that order. Variants (RSI-only vs RSI + 44 EMA candle; index-only vs all symbols; extra regime filters
  such as ADX or India VIX) are compared on the SAME data under the SAME costs, not chosen by taste.
- Known failure modes of trend-pullback systems documented in practice: signal clustering in volatile days (the replay
  shows signals concentrate after 11:00 and on some days reach 43), whipsaw in range-bound sessions, option theta and
  spread making a correct underlying call unprofitable on long options, and look-ahead from repainting (the engine uses
  closed candles only).

## 4. Gaps turned into tickets
See `docs/BOARD.md` T-300 … T-306. Highest priority: T-300 (outcome tracking for observed signals) and T-301 (cost-aware
walk-forward validation through the existing certification machinery).

## 5. Needs the user's confirmation (no default is being forced)
1. Which rule set is the intended one: the draft's (RSI-only trigger) or the master prompt's (adds the 44 EMA touch + big
   candle)? Proposal: run both as named variants in replay and in shadow and compare on the same data (T-305).
2. Remote access outside the home network: Tailscale (industry-standard WireGuard mesh, no public IP) — yes/no. The build
   currently reaches only the home Wi-Fi.
3. Scanner universe: keep the ~235 F&O symbols or switch to a liquidity-ranked top 400.
