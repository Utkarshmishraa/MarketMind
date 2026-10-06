# T-369: one indicator convention, continuous live EMA, warm-up gates

Audit findings: C-001 (live EMA200 re-seeded on a 300-bar window), C-004 (ideas/series first-value seeding, no warm-up),
C-006 (nine implementations), C-007 (`minimum_candles` not enforced), K-010 (live vs Day-replay regime differ). Orchestrator
side only; Athena's Wilder module (`athena/.../wilder_indicators.py`) is another agent's change.

## Convention (all Python families except Insight signals and Athena research)

EMA(n): alpha 2/(n+1), seed = SMA of the first n values, first value at index n-1. Wilder RMA / ATR / RSI: alpha 1/n, SMA seed,
RSI 100 when the average loss is 0. MACD(12,26,9): TA-Lib style, histogram first defined at index 33. Before its first
defined index an indicator is `None`, never a partial value.

## Which implementation each consumer uses

| Consumer | Implementation | Notes |
|---|---|---|
| Live F&O candidate engine, replay_report | `signal_engine/indicators.py` (`IndicatorSeries`, EMA 9/21/44/200, RSI14, ATR14) | warm = 3 x longest period; reference implementation |
| NIFTY technical pipeline (regime/direction), Day replay, option charts | `orchestrator/indicators.py` (`ema`, `atr`, `rsi`, series variants; `compute_snapshot`) | input = `CandleManager.closed_history` (whole retained history); gates from `config/indicators.yaml minimum_candles` |
| Ideas, equity setups, backtest, selection regime, early exit, option bias | `orchestrator/ideas/series.py` (`ema`, `wilder`, `rsi`, `atr`, `macd_histogram`) | converted to the convention above; `DailyContext` indicator fields are `Optional` |
| Insight option signals | `insight_data/signals.py` | own AlphaTrend/OTT scripts (ATR = SMA of TR by the published script); not changed |
| Athena stock research | `athena/.../wilder_indicators.py` | Wilder (separate agent, C-003) |
| Chart overlays (JS) | `chartIndicators.js` | display only, not changed |

`orchestrator/tests/test_t369_indicators.py` pins EMA 9/20/44/200, RSI14 and ATR14 of the signal_engine, orchestrator and
ideas implementations to one textbook reference on a 1,200-bar fixture (parity test) and adds the warm-up and continuity tests.

## C-001 / K-010 fix

`CandleBuffer.MAX_SIZE` 300 -> 1500 and `CandleManager.closed_history(interval)`; `pipeline.py` computes the 5m snapshot from
`closed_history("5m")` instead of `latest_closed("5m", 300)`. The EMA seed now sits at the oldest retained bar, so each new
bar only updates the recursion. Proof on real Kite NIFTY 5m data (5,100 bars, 68 sessions, independent oracle,
`docs/audit/2026-10/tools/C/t369_live_vs_continuous.py`):

| scenario | max abs diff vs continuous EMA200 | `close > EMA200` flips |
|---|---|---|
| old 300-bar window | 25.92 (p95 15.68) | 63 of 4,100 |
| long-running process | 0.0002 | 0 |
| cold start with 14 days (750 bars), growing | 0.374 right after restart, p95 0.049, mean 0.009 | 0 |
| cold start with 30 days (1,500 bars) | 0.0002 | 0 |

Residual: a restart seeds from the 14-day fetch (`pipeline.py` `14 * 24 * 60`); the first ~100 bars after a restart can be up
to 0.37 points off. Fetching 30 days (Kite allows 100 days of 5m) removes it; that is a one-token change on a line owned by
others (recommended, with `replay.py` `session_date - 14 days` so the Day replay seeds identically).

## Warm-up gates (C-007)

`compute_snapshot` reads `config/indicators.yaml minimum_candles` once (missing or invalid fails loudly):
EMA_20 40, EMA_44 88, EMA_200 200, SUPERTREND 14, RSI 28, BOLLINGER_BANDS 40. Below a gate that indicator is `None` and
`sufficient_data` is False until every gate is met. Consumers already treat `None` as "no vote". The 15m call
(`closed_15 >= 5`) now gets EMA_200 only with 200 15m bars.

Side effects: `find_setups` returns nothing without ATR/EMA20/EMA50/RSI; pullback setups and `short_term_levels` need EMA200
(below 200 daily sessions only breakouts remain, the stacked-trend score bonus is not awarded); `option_bias` needs MACD and
EMA9; `selection.regime.adx` has its first value at index 2n-1 and `trend()` is UNAVAILABLE until then. Early-exit's EMA20
level is judged only once 20 option bars exist (earlier a 5-bar "EMA20" was a partial value).

## Not done

- `broader_context` / Day-replay `warmup_complete` still flags 200 bars (replay.py is owned by others); it should read
  `minimum_candles` too.
- Insight AlphaTrend/OTT and the JS chart overlays keep their own formulas (documented above).
- 15m regime in the pipeline still uses `latest_closed("15m", 300)`: 300 15m bars, so its EMA200 is a 100-bar-seed value;
  raise it to `closed_history("15m")` (a second `pipeline.py` line, left to the pipeline owner).
