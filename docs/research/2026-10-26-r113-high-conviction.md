# Few but solid: does any small set of setups make money after measured costs on sessions it was never tuned on? (R-113, REPLAY ONLY)

**No live change from this report alone.** Research only (ticket R-113). Nothing places, modifies or cancels an order;
Kite is never contacted; the replay data volume is mounted read-only in throwaway `--network none` containers.
Follows R-111 (`docs/research/2026-10-26-option-rebuild.md`), R-112 (`docs/research/2026-10-26-nifty-option-study.md`),
the logic review (`docs/reviews/2026-10-26-logic-expert-review.md`) and the one-day alert review
(`docs/reviews/2026-10-26-alert-outcomes.md`).

Owner (26 Oct 2026): "we are okay to see few trades but those should be solid researched and analysed. we missed our
client today." Goal: a SMALL set of setups with a positive expectancy after measured costs on held-out sessions, and how
many qualifying ideas per day they give (target 1-3 per day; zero on many days is acceptable).

## 1. Pre-registration (written 26 Oct 2026 ~16:30 IST, before any R-113 variant was scored)

Every threshold below is **UNCALIBRATED ("to calibrate")**; none comes from an exchange rule. Each lever is taken from
evidence already in the repo (cited), not from a new look at the data.

### Candidates (the existing engines only)

- **Options**: the trades of the existing backtest engine (`replay_lab.backtest.engine`, run of 25 Oct 2026 16:57,
  `/data/backtest/trades.jsonl`, the same run the backtest gate uses: the live staged engine with `config/ideas.yaml`,
  each idea labelled T1-or-stop over 2 sessions per `config/validation.yaml labelling`). Families STAGED_BREAKOUT (CE)
  and STAGED_BREAKDOWN (PE). INTRADAY_BREAKOUT / BREAKDOWN are not used: they exist only from 1 Jan 2026 and are
  clearly negative (review section 0: -449 / -580 Rs per lot on 13.5k trades).
  - **Primary layer: MODELLED, interval 5minute** (the longest history, 2016-10..2026-10, and the gate's long period).
  - Secondary layers, reported, never used for selection: REAL_OPTION (real Kite 1-minute premiums, 25 Sep..23 Oct 2026)
    and MODELLED minute (Oct 2024..Oct 2026) as a concordance check.
  - A trade whose 2-session horizon is not complete at the end of the data (`horizon_complete` false) is left out.
- **Stocks (cash)**: the existing EQUITY layer of the same engine (`engine.run(layers=["EQUITY"])`: the live equity
  engine `orchestrator.ideas.simulate.simulate_equity` on 5-minute bars resampled to 15 minutes; BREAKOUT and PULLBACK;
  BUY = FLASH swing up to 10 sessions, SELL = intraday short; quantity = Rs 1 lakh notional; costs.yaml equity blocks).
  The cached run has only 7 sessions (no point-in-time Total Market file before Oct 2026), so R-113 re-runs the same
  engine with `engine.equity.universe: fo` (the cached F&O stocks, every cached session 2016-2026) into a scratch file.
  Known bias: today's F&O list applied to all history (survivorship); stated in the results.
- 26 Oct 2026 is in-sample only (it is not in the replay data; the one-day review used it to pick levers).

### Costs (the same for every variant of a class)

- Options: statutory and broker charges via `replay_lab.outcomes.costs_for` (`config/costs.yaml`, 1 lot) with the
  R-111 **measured** half-spread per side (`option_rebuild_study spreads`, recorded Kite bid / ask, per kind and premium
  bucket) on entry and exit, through `option_rebuild_study.costs_with` + `target_exit_study.net_per_lot`. The exit price
  is the engine's (entry + gross / quantity). A cost-x2 row (half-spread doubled) is reported as stress.
- Cash: the engine's `costs.yaml equity_intraday` / `equity_delivery` (slippage 0.05 % per side: UNCALIBRATED; no cash
  bid / ask is recorded). Result scaled to exactly Rs 1 lakh notional. A cost-x2 row is reported as stress.

### Levers (definitions fixed here)

- **L27, liquid stock options**: the R-111 liquidity class (median OI >= 500 lots and median quoted spread <= 1.5 % from
  the recorded quotes, `option_rebuild_study.liquid`; R-111 found 27 such underlyings). Stock options only.
- **P10, premium floor**: option entry premium >= Rs 10 (alert review rule 1: under Rs 10, 3 of 14 won, -5.6 R).
- **D, session direction**: CE / BUY only when the last NIFTY 50 5-minute bar that closed by the entry time closed above
  the session's first-bar open; PE / SELL only below it; no NIFTY bar or equal: no idea (R-111 lever O; alert review
  rule 2: PE ideas lost 7.3 R on a day NIFTY rose).
- **M, market daily trend not against**: CE / BUY not when the NIFTY daily trend (previous close, the gate's
  `market_trend`) is TREND_DOWN; PE / SELL not when TREND_UP; UNAVAILABLE: no idea.
- **A, own trend aligned**: the stock's own daily EMA trend points the idea's way (the engine's `alignment` ALIGNED).
- **Q, quality score and cap**: quality score = measured round-trip cost at T1 / gross T1 reward (the share of the
  first target eaten by costs; lower is better; R-111: costs decide the sign). An idea qualifies only when the score
  is <= 0.15, and at most the **first 2 qualifying ideas per day** are kept (chronological; ideas at the same minute in
  score order). The cap is causal on purpose: ranking a whole day's ideas at the close would use later information.

### Variants (11, fixed; plus one baseline per class, the live rules at measured costs, not counted)

| Class | Code | Rule set |
|---|---|---|
| Stock options | SO0 | baseline: STAGED on L27 names, measured costs |
| Stock options | SO1 | L27 + P10 + D |
| Stock options | SO2 | SO1 + M |
| Stock options | SO3 | SO2 + A |
| Stock options | SO4 | SO3 + Q |
| NIFTY options | NO0 | baseline: STAGED on NIFTY, measured index costs |
| NIFTY options | NO1 | D |
| NIFTY options | NO2 | D + M |
| NIFTY options | NO3 | D + M + at most the first idea per day |
| Stocks cash | SC0 | baseline: every BREAKOUT / PULLBACK idea (BUY and SELL), Rs 1 lakh |
| Stocks cash | SC1 | M + A |
| Stocks cash | SC2 | SC1 + D |
| Stocks cash | SC3 | SC2, BUY only (the live Equity section is BUY only, T-871) |
| Stocks cash | SC4 | SC2 + Q |

"Confirmation hold" is not a variant: R-111 (5- / 15-minute closes) and T-1228 (hourly closes) found it worse on
MODELLED, so the evidence does not favour it. "Time window" is not a separate variant: the staged engine already
enters only 09:45-14:30, and R-112's window changed nothing.

### Split, statistics and the decision rule

- Split per class on its primary layer: `target_exit_study.split_for` over the sessions that have a candidate
  (validation.yaml `holdout_fraction` 0.25, the latest 25 %; calibration and looked-at sessions stay in development).
  **Development sessions only** for every variant.
- **Known limit of the holdout:** these are the same late sessions on which R-111 (V1) and R-112 (N8) and the gate's
  family tables were already scored for other rules of the same families. No R-113 variant has been scored there, but
  the holdout is not pristine; no newer session exists (26 Oct is not in the replay).
- Per variant: n, sessions with an idea, ideas per trading day (mean; share of trading days with 0 / 1 / 2 / 3+; max),
  expectancy net Rs per lot (options) or per Rs 1 lakh (cash) with a session-bootstrap 95 % interval, one-sided
  bootstrap p of expectancy <= 0, hit rate (net > 0), worst day, max drawdown (chronological), mean cost, cost-x2
  expectancy. Trading days = the NIFTY 50 5-minute sessions inside the span.
- **Holm across all variants incl. prior ledger trials of the same families**: the 11 R-113 variants plus every earlier
  trial of STAGED / BREAKOUT / PULLBACK in `mia/replay_lab/research_trials.jsonl` and the runtime ledger
  (`/data/backtest/trials.jsonl`). Earlier trials' p-values are not stored and none was significant, so they are counted
  in m and ranked after ours (the most favourable assumption for us that still pays the full count).
- **Selection (one variant per class):** among the class's variants with at least 300 development trades (NIFTY: 60)
  and a development mean of at most 3 ideas per trading day, the highest development 95 % lower bound; ties:
  expectancy. None qualifies: the class gets no holdout run.
- **Holdout (once):** the selected variant of each class on its held-out sessions, primary layer (plus the secondary
  layers, reported). **A setup qualifies for code** only when its primary-layer holdout 95 % lower bound is > 0 **and**
  its holdout one-sided p is < 0.05 after Holm across the R-113 holdout tests plus the two earlier holdout tests of the
  same families (R-111 V1, R-112 N8). If it qualifies: its filter and quality cap go behind a flag default OFF in
  `mia/orchestrator/ideas` (option ideas stay PAPER ONLY, T-2018; the owner approves going live), with tests. Otherwise
  nothing is implemented.
- Trials: every variant x layer is a STUDY_VARIANT row in `mia/replay_lab/research_trials.jsonl`, ticket R-113.

## 2. Results

(Added after the run; the section above is not edited after this commit.)
