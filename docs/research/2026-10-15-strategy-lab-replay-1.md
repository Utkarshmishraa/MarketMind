# Strategy lab replay run 1 (15 Oct 2026): S01-S03, underlying only

`python -m strategy_lab.replay --history-dir <replay-data>/minute_history/minute --from 2026-08-31 --to 2026-10-14`
on 235 symbols (F&O stocks + NSE indices from the 15 Oct overnight Kite fetch). Raw output:
`2026-10-15-strategy-lab-replay-1.json`. Specs s01-orb-1, s02-trend-pullback-1, s03-vol-compression-1; parameters
were fixed in `config/research_strategies.yaml` before this first run (pre-registered; nothing was tuned on it).

| Strategy | Trades | Sessions | Target before stop | Mean R (gross) | 95% CI (session bootstrap) |
|---|---|---|---|---|---|
| S01_ORB | 302 | 23 | 47.0% | +0.005 | [-0.122, +0.138] |
| S02_TREND_PULLBACK | 4,047 | 23 | 47.2% | +0.057 | [-0.043, +0.155] |
| S03_VOL_COMPRESSION | 2,889 | 23 | 44.3% | +0.058 | [+0.012, +0.109] |

## How to read this

- **Underlying only, gross:** entry at the next 5-minute open, exit at 1R, the invalidation (checked first on an
  ambiguous bar) or 15:10. No option premium, bid/ask, theta, slippage or charges. MarketMind's earlier option studies
  found costs of roughly 0.1-0.3R per trade, larger than any number here, so **none of these is evidence that buying
  the CE/PE is profitable**.
- **Small and correlated sample:** 23 sessions; many trades on the same day are correlated, so the effective sample
  is close to the number of sessions. S03's interval excludes zero by a hair on gross R before costs; that is a
  reason to collect more data, not to act.
- **One window, no holdout:** the next step is a longer history (more sessions from Kite), a walk-forward split with an
  untouched holdout, option-level evaluation on recorded option bars, and a multiple-testing correction across the
  three strategies and any variants.
- Stage stays SHADOW for all three (observe-only on the Desk).
