# Strategy evidence matrix (15 Oct 2026)

Compiled read-only from the repo's audit, research and config files (sources: `docs/audit/2026-10/*` W1-A, W1-B,
W2-G, W2-H, W3-J, W6, X-quant; `docs/research/2026-10-t634-user-conditions-backtest.md`; `docs/BACKTEST.md`;
`docs/LIQUIDE_PLAN.md`; `docs/SELECTION_MODEL.md`; `core/config/*.yaml`). MOD = modelled (Black-Scholes) option
premiums, not real fills. **Bottom line: no strategy is verified positive after costs.**

| # | Strategy / family (file) | Product | Instruments | Evidence | Verdict | Runtime (15 Oct) |
|---|---|---|---|---|---|---|
| 1 | STAGED_BREAKOUT/BREAKDOWN, previous-day level break (`ideas.yaml staged`) | CE/PE buying | F&O stocks, NIFTY, BANKNIFTY | Stocks 10y MOD: net -0.10 to -0.21R, 0 of 11 years positive; index 10y MOD (W6): net -0.20 to -0.29R, gross negative (theta); 66 sessions -Rs 614..868/trade | NEGATIVE | generates ideas; backtest gate shadow |
| 2 | INTRADAY_BREAKOUT/BREAKDOWN, 30-min opening range + 3x volume | CE/PE buying | F&O stocks | 10y MOD net -0.12 to -0.27R; index untestable (no index volume) | NEGATIVE | active |
| 3 | INDEX_LEVELS (NIFTY 09:30 plan) | CE/PE buying | NIFTY | no replay engine | UNTESTED | active |
| 4 | NIFTY decision pipeline (regime/direction/forecast) | context | NIFTY | never replayed, no exits defined | UNTESTED | context only |
| 5 | Equity BREAKOUT/PULLBACK (Flash, Short-Term) | stock (cash) | NIFTY 500 | no backtest rows; Flash R:R 0.5 needs >67% hits | UNTESTED | generates stock ideas |
| 6 | Picks board | stock | cash | none | UNTESTED | display rank |
| 7 | Signal engine INTRADAY_44EMA_PULLBACK | CE/PE signal | indices + F&O stocks | n=890 / 34 sessions: net -0.567R, 36 of 36 cells negative | NEGATIVE | observe-only, never approvable |
| 8 | S01_ORB, S02_TREND_PULLBACK, S03_VOL_COMPRESSION (strategy lab, T-776) | CE/PE buying + stock | indices + stocks | none yet | UNTESTED | SHADOW, observe-only, ledger |
| 9 | User rules V1/V2/V3 (T-643) | NIFTY CE | NIFTY | from T-634; V1 = best of 24 cells, holdout spent; no forward test | UNPROVEN | deleted (owner 28 Oct, T-2122; research kept in docs/research/2026-10-t634-*) |
| 10 | NIFTY ORB (audit reference) | futures | NIFTY | 10y: gross +0.08R, 9 of 10 years positive; below costs after 2026 futures STT | NEGATIVE after costs | not a family |
| 11 | Regime layer / trend filter | filter | all | adds nothing beyond naive momentum; alignment effect not robust | NEGATIVE as an input | still used by the gate's cells |
| 12 | `strategies.yaml` classes S1-S5, R1 | literature priors | — | citations unverified | UNPROVEN on MIA data | read by the gate |
| 13 | Insight ATM BUY/SELL, "best seller trade" | buying + naked selling | indices | none; uncalibrated "conviction" | UNTESTED | display only |
| 14 | Exit variants (trailing apply, stop-to-cost, time stop) | CE/PE buying | — | trailing: 240 trades / 2 sessions | UNPROVEN | trailing ON |
| 15 | Selection model | ranker | — | 6 sessions, worse than the rule baseline | NEGATIVE/UNPROVEN | shadow, unused |
| 16 | Liquide imitation | CE/PE buying | — | 3 sessions, both negative | NEGATIVE (tiny n) | origin of #1 |

## User rules (T-634, NIFTY, 10 years, pre-declared, holdout 613 sessions)

| Rule | Holdout | Verdict |
|---|---|---|
| C1: big green 15m candle above rising EMA44 | n=261, T1 49.0% vs random walk 46.3%; net -0.31R; modelled CE -Rs 86/lot | no edge |
| C2: Supertrend green on 5m and 15m | n=302, T1 47.7% vs 45.7%; net -0.31R | no edge |
| C1 k=1.5 (became V1) | n=95, T1 55.8% [46-65]; futures net -0.18R [-0.39, +0.03] | hypothesis only (holdout spent) |
| V2, V3, PE mirrors, C1 AND C2 | not tested | untested |

## Segregation in code

- Option buying: staged, intraday, INDEX_LEVELS, the signal engine's CE/PE rule; stock options need >= 5 sessions to
  expiry, index options >= 3 sessions.
- Stock (cash): equity BREAKOUT/PULLBACK, picks.
- Both, judged separately: strategy lab S01-S03 (`strategy_lab/products.py`).
- Option selling: not enabled anywhere (only Insight's naked "best seller" display).

## Open evidence gaps

1. Real index-option premiums: 21 NIFTY sessions only; the 10-year index test used modelled premiums.
2. No archived bid/ask: slippage is a flat 0.5% of premium per side; at 1% the results worsen further.
3. No point-in-time universe, lot sizes or expiry weekdays for the 10-year stock test.
4. Trailing exits and T2/T3 targets are not modelled in long-history tests.
5. Index volume is zero: no index VWAP, no continuous futures-volume history.
6. Published `stats.json` is stale and in-sample; regime cells are confounded with the calendar.
7. Untested: S01-S03, V1-V3 forward, equity/picks/flash, INDEX_LEVELS, Insight signals.

## Notes

- `docs/reviews/2026-10/unverified-rules-and-live-alerts-2026-10-13.md` describes the 13-Oct lock-down; T-775
  (15 Oct, owner) set the backtest gate back to shadow and re-enabled the EMA44 rules observe-only.
- Everything shown on the Desk today is decision support for observation: SHADOW mode, no orders.
