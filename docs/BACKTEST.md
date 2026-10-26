# Per-trade historical backtest (T-190)

User request (5 Oct 2026): *"Since we have Kite historical data access, every trade reaching the Orchestrator
layer must be backtested on the largest set of data available."*

Status: **SHADOW evidence.** Every option idea on the approval card carries the historical record of its own
symbol and family, and the risk gate shows an advisory `historical_expectancy` check. Nothing here approves,
blocks, sizes or routes a trade, and nothing places orders. Code: `mia/replay_lab/backtest/`; config:
`mia/config/backtest.yaml` (every period, interval, threshold and rate limit lives there).

## What is tested

The idea families the Orchestrator publishes, replayed with the **same engine functions** (imported, unchanged):

| Family | Engine | Entry | Levels |
|---|---|---|---|
| `STAGED_BREAKOUT` (CE) / `STAGED_BREAKDOWN` (PE) | `orchestrator.ideas.staged.simulate_staged` | previous-day high/low break held 15 min on the VWAP side → watchlist → premium pullback → entry above the last 5-minute premium high (or the immediate 5-minute volume-surge "at" entry); up to 2 cycles per side | targets/stop = 0.28/0.52/0.76 and 0.44 daily ATR moves priced with the entry IV (`staged_levels`) |
| `INTRADAY_BREAKOUT` (CE) / `INTRADAY_BREAKDOWN` (PE) | `orchestrator.ideas.options` | first 5-minute close through the opening range and prior-day level beyond VWAP on a volume surge, daily MACD/EMA bias | underlying invalidation mapped to a premium stop; targets in R (`premium_levels`) |

Each activated idea becomes one trade, labelled by the shared labeller `replay_lab.outcomes.label_option_trade`
(the same one the scoreboard and the selection pipeline use):

- outcome: **T1 before the stop** / stop first / neither (time exit at the last close of the horizon);
- horizon `labelling.horizon_sessions` (2) from `config/validation.yaml`; a bar touching both T1 and the stop
  counts as the **stop** (T-053);
- rupees for **1 lot after costs** (`config/costs.yaml`: brokerage, STT, exchange, SEBI, stamp, GST, slippage).

Equity ideas are not backtested yet (the card says UNAVAILABLE).

## Data limits — read before trusting a number

- **Expired option contracts have no Kite history.** Only live (unexpired) contracts can be fetched, so real
  option candles exist only for roughly the last 2–3 months of monthly series. Older sessions cannot be
  replayed on real premiums at all. **MODELLED** replay can still run on underlying candles without historical
  option catalogues; it uses an explicitly configured synthetic strike grid and today's lot only to scale rupees.
- Underlying candles go back years: 5-minute bars (Kite: ≤ 100 days per request) and 1-minute bars (≤ 60 days
  per request). Defaults: 730 days of 5-minute bars, 60 days of 1-minute bars (plus the 1-minute archive already
  kept by `minute_history`), 1,100 days of daily bars.
- Lot sizes are today's (from the current catalogue). Historical lot sizes changed; rupee figures use today's lot.

## Two layers, never mixed

| Layer | Card label | What it is | Covers |
|---|---|---|---|
| `REAL_OPTION` (`REAL_OPTION\|minute`) | **Real option 1m** | The engine on real Kite 1-minute premiums of live contracts of the same underlying (the idea's own contract and the others in the catalogue). In older sessions the nearest *live* expiry can be 2–3 months out (`months_to_expiry` on each trade). | sessions where a live contract traded |
| `MODELLED` (`MODELLED\|5minute`, `MODELLED\|minute`) | **Modelled 5m / 1m** | The same engine on the underlying's own candles. The contract is synthetic (configured expiry calendar: last Thursday of the month until Aug 2025, Tuesday from 1 Sep 2025, NIFTY weekly; strike spacing is the configured 1% of prior close, scaled to session open) and its premium is **Black-Scholes-priced from the underlying** with a realised-volatility IV proxy (20-session close-to-close vol × 1.15, clipped to 10–120 %). Today's lot size is used only to scale rupee figures. These are estimates, not proof that a specific contract was listed or selectable then. Because premium levels are ATR/invalidation moves priced with that same IV, a modelled T1/stop touch is the underlying-equivalent level being reached. | the long period (5-minute bars resampled from the 1-minute archive where no 5-minute file exists) |

Modelled caveats: real IV changes (crush/expansion, skew), historical option chains, strike spacing and lot sizes
are absent; holidays are not moved in the expiry
calendar; the 5-minute series sees the 15-minute hold and pullbacks at 5-minute granularity (a watch confirms at
the earliest at the 4th 5-minute close beyond the level). The tooltip and every stored trade say which layer
and basis they come from.

## Statistics

Written to `<data root>/backtest/stats.json` (trades behind them: `backtest/trades.jsonl`). For every layer:

- per (symbol, family, side), per (family, side) across the universe, and per (family, side, NIFTY daily trend
  from `replay_lab.selection.regime`, as of the previous close);
- n, T1-before-stop rate, expectancy and total (₹ per lot after costs), worst trade, worst day, max drawdown,
  average time to T1, period covered, sessions, ambiguous bars.

**Development / holdout:** within each layer, the most recent `split.holdout_fraction` (25 %) of sessions is the
holdout (`replay_lab.splits`). Both are reported; the card and the risk-gate check use **development** numbers;
the holdout appears in the tooltip and must never be used to tune rules (T-052, T-187).

## How to run (WSL, deployed venv)

```bash
cd /opt/marketmind/mia           # or /mnt/c/DONOTDELETE/MarketMind/mia (data root then resolves to /opt/...)
.venv/bin/python -m replay_lab.backtest.cli fetch                  # incremental, resumable, Kite read-only
.venv/bin/python -m replay_lab.backtest.cli fetch --only day 5minute --symbols RELIANCE NIFTY
.venv/bin/python -m replay_lab.backtest.cli run                    # all underlyings, both layers (no Kite calls)
.venv/bin/python -m replay_lab.backtest.cli run --symbols APLAPOLLO --layers REAL_OPTION
.venv/bin/python -m replay_lab.backtest.cli report [--symbol RELIANCE]
.venv/bin/python -m replay_lab.backtest.cli lookup RELIANCE STAGED_BREAKOUT CE
```

`fetch` needs the Kite session, read the same way as the other replay fetch tools
(`orchestrator.config.load_settings()`; credentials never printed). The server session file is readable only
by the `mia` service user, so run it as that user, the way the `mia-batches` service does:

```bash
wsl -u root -- runuser -u mia -- env PYTHONPATH=/opt/marketmind/mia PYTHONUNBUFFERED=1 \
    sh -c 'cd /opt/marketmind/mia && .venv/bin/python -m replay_lab.backtest.cli fetch'
```

**Kite limits (critical):** the live scanner shares the key. `fetch` refuses to send any request between
`fetch.blackout_ist` 08:45 and 15:45 IST on weekdays and stops cleanly (exit 0, `status: STOPPED`) when the
window starts mid-run; it paces requests at `rate_limit_per_second` (2/s; Kite allows 3) and stops after
`max_runtime_minutes`. Files are written atomically per symbol, so a stopped run resumes where it left off.
A Kite 403 (expired session) ends the run with exit 2. A full first fetch is about 220 symbols × (1 daily + 8
five-minute + 1–2 one-minute requests) + up to 600 option contracts ≈ 3,000 requests ≈ 25–30 minutes.

After each session (`mia/config/batches.yaml`, T-2063, owner 26 Oct 2026; was 01:30 / 02:00 under T-978): in the one
after-close chain, straight after the evening jobs: `backtest_fetch`, then `backtest_run --gate` and
`backtest_certify`, each when the one before it ends. They never start inside the 08:45-15:45 market-day hold or in the
30 minutes before the open (`hold: night`); a machine that was off after the close catches up at its next start
before the hold, otherwise in the next chain. When the results are older than the last session's chain by the next
morning hold, the Desk status strip and the Operations page say "Backtest results are from <date>; the after-close
run did not finish" (`orchestrator/backtest_freshness.py`).

**Compute (T-971, 17 Oct 2026).** `run` splits the work into one unit per F&O underlying and one per stock and runs
them in a process pool (`--workers N`, env `MIA_BACKTEST_WORKERS`, else `parallel.workers` in backtest.yaml, else
min(4, CPUs - 1) of the container's CPU quota; at most half the CPUs inside the weekday blackout). Results are merged
in the serial order, so trades, rejected candidates, `stats.json` and the gate cache are exactly the serial ones.
It is also incremental: every MODELLED / EQUITY (layer, interval, symbol) keeps its trades in
`backtest/incremental/` under the data root with a resume point (the latest session before which every trade's
horizon has ended and no simulated idea is still open) and a digest of the inputs before it. A night with one new
session recomputes only from the resume point; changed history before it (a backfill), a new lot, or any change of
code or settings (`gate_config_version` and the other inputs in `incremental.store_key`) recomputes that symbol, or
everything, in full. REAL_OPTION is always recomputed. `run --full` ignores the store; deleting the folder is safe.
The cells and the gate cache are always rebuilt from all merged trades.

## Reading the approval card

One compact row under the risk-gate box:

`[Backtest · Modelled 5m] Oct 24–Sep 26 · n 312 · T1 54% · ₹210/lot · worst ₹-3,100   all staged breakout CE: n 9,800 · T1 51% · ₹-40/lot`

- The chip names the layer: blue = **Real option** candles, purple = **Modelled** premiums. The card shows the
  first layer with trades for this symbol, in the order real option → modelled 5m → modelled 1m.
- Period, number of trades, T1-before-stop rate, expectancy per lot after costs and worst trade are for **this
  symbol and family, development sessions**. Negative expectancy is shown in red.
- The grey text is the same family across the whole universe.
- Hover for every layer's development and holdout numbers, worst day, max drawdown and time to T1.
- The risk-gate list may show `? / ✗ Backtest expectancy` — **advisory**: it reads `idea_gate.min_backtest_trades`
  (30) and `min_backtest_expectancy_rupees` (0) from `risk.yaml` and never changes the verdict (phase 1).

## First run (5 Oct 2026, 03:17–03:22 IST): cached data only, no Kite fetch

The Kite session file is readable only by the `mia` user, so the first run used the caches already on disk:
1-minute archive 1 Jul–1 Oct 2026 (66 sessions, 219 underlyings; MIDCPNIFTY, NIFTYNXT50 and NIFTYFPI have no
cached candles) and real option candles for 28 Sep–1 Oct only. The "5-minute" series is therefore the same
period resampled, not two years. 16,257 trades in 5 min of CPU. Development 1 Jul–7 Sep (49 sessions), holdout
8 Sep–1 Oct (17 sessions); real-option layer: 3 sessions only. Development numbers, ₹ per lot after costs:

| Family | MODELLED 5m | REAL_OPTION |
|---|---|---|
| STAGED_BREAKOUT CE | n 2,216 · T1 52 % · −₹789 | n 40 · T1 33 % · −₹2,329 (1 session) |
| STAGED_BREAKDOWN PE | n 2,407 · T1 52 % · −₹614 | n 46 · T1 72 % · +₹294 (2 sessions) |
| INTRADAY_BREAKOUT CE | n 548 · T1 44 % · −₹486 | n 3 |
| INTRADAY_BREAKDOWN PE | n 683 · T1 35 % · −₹898 | n 10 |

Cross-check on the same two sessions (30 Sep, 1 Oct): modelled vs real staged CE T1 26 % vs 31 %, staged PE
73 % vs 77 % — the modelled layer tracks the real one in direction, slightly pessimistic. Median reward:risk to T1
is ≈ 0.7–0.74 in both layers, so a ~52 % T1 rate loses money after costs. `avg_time_to_t1_minutes` counts
wall-clock minutes, overnight included (horizon 2 sessions).

## Not done / next

- Equity (FLASH / SHORT_TERM) families.
- IV for the modelled layer from the idea contract's own IV at lookup time (the batch uses the realised proxy).
- Calibrating the IV proxy against the real-option layer once enough overlap exists; lot-size history.
