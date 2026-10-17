# T-869 step 3: pre-registration of staged-entry improvement candidates (REPLAY ONLY)

**Fixed 18 Oct 2026 03:10 IST, before any candidate was scored.** Author: Claude (research agent for the product owner).
Nothing here changes a live rule, config file or the backtest implementation; the study runs on a copy of the backtest
cache with the repo code read-only.

## What was looked at before this file was written

- The fresh backtest (`stats.json` generated 17 Oct 2026 19:31 UTC, config_version `95e0bc968a04`), and its
  `trades.jsonl`: MODELLED|5minute STAGED_BREAKOUT CE 48,875 trades, STAGED_BREAKDOWN PE 29,350 trades, 2016-10-21 to
  2026-10-16.
- A re-run of the same engine path (`replay_lab.backtest.engine` functions, unchanged) that reproduced all 78,225 staged
  trades exactly (same keys, same net rupees) and added diagnostic features per trade.
- The diagnosis tables were computed on the **development split only** (below). The holdout split was not looked at.

## Split (fixed here)

`replay_lab.splits.chronological_split` (validation.yaml: holdout_fraction 0.25, calibration sessions moved to
development) over the 2,468 sessions that have a staged MODELLED|5minute trade, then a 2-session embargo:

| Part | Sessions | From | To |
|---|---|---|---|
| development | 1,852 | 2016-10-21 | 2024-04-18 (+ the 3 calibration sessions 29 Sep-1 Oct 2026) |
| embargo | 2 | 2024-04-19 | 2024-04-22 |
| holdout | 614 | 2024-04-23 | 2026-10-16 |

## Diagnosis that motivates the candidates (development only)

1. Every staged trade in the 5-minute MODELLED layer is the immediate "5-minute breakout close with a volume surge"
   entry (cycle 1). The watch -> pullback -> "buy above the last 5-minute premium high" path never activates on 5-minute
   bars (`plan_idea`'s `last_5m_high` rule needs five 1-minute bars per bucket), and indices have no immediate path, so
   the 10-year cells judge the immediate entry on stocks only.
2. The modelled premium is fair at entry (no over-payment, levels-IV = model IV), and the premium levels map exactly
   to the designed underlying distances (T1 +0.28 ATR, stop -0.44 ATR). So the loss is not a pricing artefact.
3. Gross result is close to zero (CE -0.043 R, PE -0.054 R per trade); costs are 0.17 R (CE) / 0.20 R (PE) per trade,
   73 % / 87 % of the net loss. Theta over the hold is -0.06 / -0.08 R. The premium reward:risk is 0.70, so the
   gross break-even T1 rate is ~58.5 %, while T1 is reached 56.0 % (CE) / 54.4 % (PE).
4. On the underlying, from the activation spot, T1-before-stop is 58.4 % (CE) / 57.2 % (PE) against a timed
   no-skill rate of 60.0 % / 59.5 %: the entry is slightly worse than chance (D-19).
5. Where it is worse: the further the spot already is beyond the level at activation (CE >= 0.5 ATR: -0.35 R; PE
   >= 0.35 ATR: -0.34 to -0.66 R); PE activations after 14:00 (-0.31 / -0.42 R, underlying 49-54 % vs 59 % no-skill);
   NIFTY moving against the side (CE -0.25 vs -0.18 R); cheap contracts (premium per lot < Rs 2,000: costs 0.36-0.39 R);
   less than 15 calendar days to expiry (CE -0.25 R vs -0.18 to -0.20 R).

The thresholds below were read from these development tables; that is why only the holdout decides.

## Candidates (fixed; scored on CE and PE separately; Holm across all 14 tests)

| ID | Rule (applied to the current staged trades unless stated) | Source of the idea |
|---|---|---|
| V0 | Current rule (baseline) | backtest as built |
| V1 NEAR | Keep only activations with the spot at most 0.20 ATR beyond the broken level | diagnosis 5; Osler (2000/2003) support/resistance (T-869 step 2 list) |
| V2 CUT14 | No activation after 14:00 IST | diagnosis 5; Gao, Han, Li & Zhou (2018) intraday momentum concentrates in the first and last half-hour |
| V3 NIFTY | Keep only when the NIFTY 50 return 09:15 -> activation has the side's sign | diagnosis 5; T-869 step 2 C6 |
| V4 COST | Skip when the ex-ante round-trip cost of a T1 exit (`replay_lab.outcomes.costs_for(entry, t1)`, config/costs.yaml) exceeds 15 % of the T1 reward in rupees | diagnosis 3; costs.yaml (sourced charges) |
| V5 WIDE | Stop and targets at twice the ATR multiples (stop 0.88, T1 0.56, T2 1.04, T3 1.52 ATR), priced by the same `levels_from_inputs` with the same 12 % min-risk floor, relabelled with the same `label_option_trade`, horizon and costs | diagnosis 3 (fixed costs per R halve when R doubles); same reward:risk shape |
| V6 DTE15 | Skip contracts with fewer than 15 calendar days to expiry | diagnosis 5; Zerodha Varsity Theta / Greek interactions (theta accelerates near expiry) |
| V7 COMBO | V1 + V2 + V3 + V4 together (filters only) | the four filters |

## Outcomes and decision rule (fixed)

- Primary (per family, holdout): **difference in mean net R per trade, variant minus V0** (net R = net rupees / risk
  rupees, MODELLED premium, 1 lot, config/costs.yaml). Session-clustered paired bootstrap (2,000 resamples, seed 869),
  one-sided p = share of resamples with difference <= 0. **Holm** across the 14 (variant x family) tests, alpha 0.05.
- Secondary: the variant's own mean net R with a session-clustered 95 % CI; total net rupees; n; the **D-19 measure**
  (underlying T1-before-stop from the activation spot at the variant's distances minus the trade's timed no-skill rate,
  session-clustered 95 % CI); development results for the same rule (no refit).
- A variant is **recommended for the next deliberate backtest rebuild** only if on the holdout its Holm-adjusted p < 0.05
  with n >= 200 (validation.yaml holdout_trades), the development difference has the same sign, and it is not an
  artefact of trade count (per-trade R, not totals). It is called **a working signal** only if, in addition, its own
  holdout net R CI lower bound is > 0 and its D-19 CI lower bound is > 0. Otherwise it is at most harm reduction.
- No live rule or config changes from this study. Any adoption needs the owner to see this evidence (D-18) and a
  deliberate rebuild; the REAL_OPTION layer (2 sessions) cannot confirm anything yet.

## Limitations known in advance

MODELLED premiums use a constant realised-volatility IV (no IV moves, no bid-ask beyond costs.yaml slippage); the
5-minute layer has no pullback entries and no indices (diagnosis 1); the 2-session labelling horizon carries trades
overnight; the T-976 THIN liquidity verdict needs live quotes and cannot be replayed, so premium per lot and V4 are the
only liquidity proxies.
