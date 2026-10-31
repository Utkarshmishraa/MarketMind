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
  trial of STAGED / BREAKOUT / PULLBACK in `core/replay_lab/research_trials.jsonl` and the runtime ledger
  (`/data/backtest/trials.jsonl`). Earlier trials' p-values are not stored and none was significant, so they are counted
  in m and ranked after ours (the most favourable assumption for us that still pays the full count).
- **Selection (one variant per class):** among the class's variants with at least 300 development trades (NIFTY: 60)
  and a development mean of at most 3 ideas per trading day, the highest development 95 % lower bound; ties:
  expectancy. None qualifies: the class gets no holdout run.
- **Holdout (once):** the selected variant of each class on its held-out sessions, primary layer (plus the secondary
  layers, reported). **A setup qualifies for code** only when its primary-layer holdout 95 % lower bound is > 0 **and**
  its holdout one-sided p is < 0.05 after Holm across the R-113 holdout tests plus the two earlier holdout tests of the
  same families (R-111 V1, R-112 N8). If it qualifies: its filter and quality cap go behind a flag default OFF in
  `core/orchestrator/ideas` (option ideas stay PAPER ONLY, T-2018; the owner approves going live), with tests. Otherwise
  nothing is implemented.
- Trials: every variant x layer is a STUDY_VARIANT row in `core/replay_lab/research_trials.jsonl`, ticket R-113.

## 2. Results (run 26 Oct 2026 16:10-16:20 IST, after the pre-registration commit 501fbff3)

Run offline in throwaway `--network none` containers from the decisions image (nice 19, at most 2 CPUs, at most 6 GB),
the replay data volume and this branch's `core/` mounted read-only; Kite never contacted. Tool:
`core/replay_lab/tools/high_conviction_study.py` (reuses `option_rebuild_study`, `target_exit_study`, `study_common`,
`trial_ledger`; no new engine). Inputs: the engine's `trades.jsonl` of 25 Oct 16:57 (291,380 trades; ideas config
99b4472f5cb5, costs aedff726567a) and the engine's EQUITY layer re-run on the 214 cached F&O stocks (19,871 trades,
2016-11..2026-10, 5.4 minutes on 2 workers).

Checks before scoring: re-costing the engine's own option trades at its own 0.5 % fallback with `net_per_lot`
reproduces the engine's cost on 289 of 293 sampled trades to within Rs 2 (4 differ by Rs 12-13). Measured slippage
(`option_rebuild_study spreads`, the same 6 recorded sessions as R-111, 16-26 Oct, now with 26 Oct complete:
636 contracts): stock options 0.90-1.25 % of the mid per side, index 0.12-0.24 %. The R-111 liquidity rule now passes
28 stocks (+ NIFTY): ADANIENT, AXISBANK, BAJAJ-AUTO, BAJFINANCE, BHARTIARTL, BHEL, BSE, COFORGE, DIVISLAB, DLF, ETERNAL,
HCLTECH, HDFCBANK, HINDUNILVR, ICICIBANK, INFY, LT, M&M, MARUTI, MCX, RELIANCE, SBIN, SHRIRAMFIN, SUNPHARMA, TATASTEEL,
TCS, TRENT, ULTRACEMCO (R-111, with 26 Oct only half recorded: 27 incl. NIFTY).

Holm m = 124: the 11 R-113 variants + 113 earlier ledger trials of the same families (76 STAGED study rows in
`research_trials.jsonl`, 5 STAGED alert-review rows and 32 BREAKOUT / PULLBACK certification attempts in the runtime
ledger).

### 2a. Development, primary layers (no holdout touched)

"Ideas/day" counts every trading day of the span (NIFTY 50 sessions), zero days included. Options per 1 lot, cash per
Rs 1 lakh notional, all after measured costs. "Cost x2" = expectancy with the half-spread (cash: slippage) doubled.

**Stock options, R-111 liquid names, MODELLED 5minute: development 2016-10-18..2026-10-09 (1,858 sessions with a candidate)**

| Variant | n | Ideas/day mean (0 / 1 / 2 / 3+ days, max) | Net Rs/lot [session 95 %] | Hit | Cost | Cost x2 | Worst day | Max DD | p(exp>0) Holm |
|---|---|---|---|---|---|---|---|---|---|
| SO0 baseline STAGED on L27 | 23939 | 9.67 (25 / 0 / 0 / 75 %, 36) | -273 [-299 to -247] | 56.7 % | 229 | -421 | -45,966 (2026-09-29) | -6,527,514 | - |
| SO1 L27 + P10 + D | 10392 | 4.20 (27 / 5 / 7 / 61 %, 21) | -287 [-332 to -239] | 57.8 % | 258 | -476 | -38,837 (2022-02-25) | -2,985,132 | 1.000 |
| SO2 SO1 + M | 7359 | 2.97 (42 / 8 / 7 / 43 %, 21) | -278 [-330 to -224] | 58.5 % | 261 | -469 | -31,517 (2022-03-17) | -2,046,913 | 1.000 |
| SO3 SO2 + A | 3481 | 1.41 (53 / 14 / 10 / 22 %, 15) | -238 [-303 to -169] | 59.4 % | 266 | -434 | -24,045 (2020-05-12) | -831,646 | 1.000 |
| SO4 SO3 + Q | 244 | 0.10 (93 / 5 / 2 / 0 %, 2) | -284 [-582 to 32] | 55.7 % | 207 | -428 | -16,138 (2023-02-14) | -72,691 | 1.000 |

**NIFTY options, MODELLED 5minute: development 2016-10-21..2026-10-01 (998 sessions with a candidate)**

| Variant | n | Ideas/day mean (0 / 1 / 2 / 3+ days, max) | Net Rs/lot [session 95 %] | Hit | Cost | Cost x2 | Worst day | Max DD | p(exp>0) Holm |
|---|---|---|---|---|---|---|---|---|---|
| NO0 baseline STAGED on NIFTY | 1010 | 0.41 (60 / 40 / 0 / 0 %, 2) | -229 [-394 to -64] | 59.3 % | 110 | -264 | -18,594 (2020-04-03) | -238,745 | - |
| NO1 D | 842 | 0.34 (66 / 34 / 0 / 0 %, 2) | -172 [-362 to 2] | 60.6 % | 110 | -207 | -18,594 (2020-04-03) | -158,444 | 1.000 |
| NO2 D + M | 608 | 0.25 (75 / 24 / 0 / 0 %, 2) | -131 [-338 to 81] | 61.5 % | 109 | -165 | -18,594 (2020-04-03) | -107,330 | 1.000 |
| NO3 D + M + first idea per day | 606 | 0.25 (75 / 25 / 0 / 0 %, 1) | -140 [-347 to 75] | 61.4 % | 109 | -174 | -18,594 (2020-04-03) | -112,630 | 1.000 |

**Stocks, cash (BREAKOUT + PULLBACK), EQUITY 15minute: development 2016-10-18..2026-10-09 (1,839 sessions with a candidate)**

| Variant | n | Ideas/day mean (0 / 1 / 2 / 3+ days, max) | Net Rs per Rs 1 lakh [session 95 %] | Hit | Cost | Cost x2 | Worst day | Max DD | p(exp>0) Holm |
|---|---|---|---|---|---|---|---|---|---|
| SC0 baseline every cash idea | 14310 | 5.78 (26 / 3 / 3 / 68 %, 30) | -256 [-324 to -188] | 57.0 % | 278 | -356 | -58,379 (2024-01-16) | -3,997,424 | - |
| SC1 M + A | 11260 | 4.55 (30 / 5 / 7 / 58 %, 30) | -284 [-364 to -208] | 56.8 % | 280 | -384 | -49,907 (2024-04-26) | -3,399,098 | 1.000 |
| SC2 SC1 + D | 6307 | 2.55 (45 / 9 / 9 / 36 %, 23) | -293 [-392 to -195] | 55.7 % | 273 | -393 | -43,899 (2021-01-20) | -1,996,864 | 1.000 |
| SC3 SC2 BUY only | 4367 | 1.76 (63 / 6 / 6 / 25 %, 23) | -287 [-419 to -155] | 61.3 % | 313 | -387 | -43,899 (2021-01-20) | -1,428,808 | 1.000 |
| SC4 SC2 + Q | 2479 | 1.00 (45 / 9 / 45 / 0 %, 2) | -427 [-558 to -297] | 53.6 % | 257 | -527 | -21,319 (2019-06-20) | -1,096,108 | 1.000 |

Selected by the pre-registered rule (best development lower bound among variants with enough trades and at most 3
ideas per day): **SO3** (SO4 has 244 < 300 trades), **NO2**, **SC2** (SC1 has 4.55 ideas per day).

### 2b. Development, secondary layers (reported, never used for selection)

| Layer | Variant | n | Net Rs/lot [95 %] | Hit | Unadjusted p |
|---|---|---|---|---|---|
| Stock options REAL_OPTION (12 sessions) | SO0 / SO1 / SO2 / SO3 / SO4 | 49 / 27 / 6 / 5 / 0 | -110 / -127 / +1,129 / +874 / - (all intervals span 0) | 59 / 56 / 83 / 80 % / - | 0.60 / 0.63 / 0.14 / 0.14 / - |
| Stock options MODELLED minute (375 sessions) | SO0 / SO1 / SO2 / SO3 | 5078 / 2977 / 2064 / 925 | -434 / -414 / -393 / -429 (all intervals below 0) | 59 % | 1.00 |
| Stock options MODELLED minute | **SO4** | 122 (0.25 per day) | **+459 [12 to 868]** | 72.1 % | 0.022 (Holm, m = 124: 1.000) |
| NIFTY REAL_OPTION (1 session) | NO0-NO3 | 1 | +2,744 | 100 % | - |
| NIFTY MODELLED minute (205 sessions) | NO0 / NO1 / NO2 / NO3 | 211 / 178 / 112 / 110 | -418 / -362 / -566 / -490 (all intervals span 0) | 58-61 % | 0.89-0.93 |

The one positive cell (SO4 on the 1-minute MODELLED layer) is a secondary-layer result among 124 trials; the same rule
on the primary layer is -284 [-582 to +32]. It is expected by chance and is not evidence.

### 2c. Holdout, scored once, the selected variant per class

| Class, variant | Layer, held-out sessions | n | Ideas/day mean (0 / 1 / 2 / 3+ days, max) | Net [session 95 %] | Hit | Worst day | Max DD | p(exp>0) Holm (m = 5) |
|---|---|---|---|---|---|---|---|---|
| Stock options SO3 | **MODELLED 5minute**, 2024-04-24..2026-10-22 (614) | 1607 | 2.59 (30 / 15 / 16 / 40 %, 17) | **-453 Rs/lot [-652 to -271]** | 58.7 % | -74,919 (2026-03-30) | -744,624 | 1.000 |
| | REAL_OPTION, 2026-10-16..22 (4) | 4 | 1.00 | -356 [-4,442 to 1,131] | 50.0 % | -4,442 | -5,445 | (0.700) |
| | MODELLED minute, 2026-04-24..10-22 (120) | 356 | 2.87 | -568 [-952 to -210] | 57.0 % | -22,867 | -219,263 | (0.999) |
| NIFTY options NO2 | **MODELLED 5minute**, 2024-04-12..2026-10-21 (329) | 203 | 0.32 (68 / 32 / 0 / 0 %, 2) | **-307 Rs/lot [-842 to 196]** | 60.6 % | -17,259 (2026-04-10) | -104,887 | 1.000 |
| | REAL_OPTION, 2026-10-22 (1) | 1 | 1.00 | -4,020 | 0 % | -4,020 | -4,020 | - |
| | MODELLED minute, 2026-04-29..10-22 (65) | 48 | 0.40 | -444 [-1,638 to 651] | 62.5 % | -10,622 | -33,691 | (0.777) |
| Stocks cash SC2 | **EQUITY 15minute**, 2024-05-06..2026-10-23 (608) | 2517 | 4.10 (22 / 14 / 10 / 54 %, 76) | **-190 per Rs 1 lakh [-340 to -36]** | 54.0 % | -45,665 (2025-02-12) | -615,067 | 1.000 |

## 3. Verdict

**No setup qualifies. Nothing was implemented** in `core/orchestrator/ideas`: the pre-registered rule allowed code
only for a setup whose holdout 95 % lower bound is above 0, and every selected setup's holdout expectancy is below 0
(stock options -453 Rs per lot, NIFTY -307, cash -190 per Rs 1 lakh).

In plain words:

1. **Fewer ideas did not mean better ideas.** The filters the evidence favoured (liquid names, premium floor, NIFTY
   direction of the session, NIFTY daily trend, the stock's own trend, a cost-share quality score with a daily cap)
   cut the idea count from about 10 a day to 0.1-1.4 a day, and the result stayed negative on every primary layer.
   With the market's direction the NIFTY loss shrank (-229 -> -131 Rs per lot) but never turned positive; on the
   holdout it was -307.
2. **The loss is in the trade's shape, not in the choice of idea.** Hit rates are 54-62 %, which looks good, but the
   first target sits closer than the stop (options about 0.7 R in premium, logic review 1b; cash median 0.52-0.58 R
   in the 19,871 cash trades): break-even needs about 59 % (options) and 64-66 % (cash) before costs. No entry filter
   changes that arithmetic.
3. **Costs make it worse, never better**: doubling the measured spread costs another 35-200 Rs per lot (options) and
   about 100 Rs per Rs 1 lakh (cash).
4. **Ideas per day**: the selected setups would show 1.4 (stock options), 0.25 (NIFTY) and 2.6 (cash) ideas per day
   on development, but each of them loses money; showing them as "solid" would repeat today's problem with fewer cards.
5. **What would change this**: a different payoff shape (target at or beyond the risk) tested as a new, pre-registered
   family, and a longer REAL record (today 4-5 weeks). R-111 tried T1 at 1.0-1.5 R on the 2026 sessions only and found
   no edge after costs; R-113 did not re-test it (no new evidence favoured it).

Recommendation (owner decision, not applied): keep every current option and cash family "measured, not recommended";
build the "few but solid" card below so the Desk says "No setup qualifies today" honestly instead of showing held
cards; let any future setup earn its place through this same pre-registered holdout path, then a forward paper period.

## 4. Design: the "few but solid" card (no live switch; nothing built)

- **One evidence source.** A setup appears only when a committed setup record exists (proposed
  `core/config/setups.yaml`, read like `family_basis.yaml`: display read model, never a second gate), written from a
  study report whose holdout lower bound is > 0. Each record: setup name in plain words, rule (filters + daily cap),
  asset class, layer, holdout window, n, hit rate, expectancy after costs with its 95 % interval (per lot or per
  Rs 1 lakh), worst day, max drawdown, ideas per day, study file and date. Today the file would be empty.
- **Where the rule runs.** At idea creation in `core/orchestrator/ideas` behind a flag default OFF (`ideas.yaml
  setups.enabled: false`): an idea is tagged with a setup only if it passes that setup's filters, and the causal daily
  cap (the first N qualifying ideas of the session, `market_schedule` session date) is counted in the idea store so a
  restart cannot reset it. Option ideas stay PAPER ONLY (T-2018) until the owner approves going live. Fail closed: no
  record, a stale record (study older than the configured age) or a missing input (no NIFTY bar) = no tag.
- **What the Desk shows.** A first section "Few but solid" above the other lists, one vertical card per tagged idea
  (owner layout rule: cards in vertical columns). Each card: the idea (contract or stock, side, entry / stop / target),
  then its setup's own evidence line in plain words, for example "Tested on 614 unseen days: 1,607 trades, won 58.7 %,
  after costs -453 Rs per lot (range -652 to -271), worst day -74,919 Rs". No ticket codes on screen (T-1473). Options
  carry the PAPER ONLY label. When no idea is tagged the section shows one line: **"No setup qualifies today"**, with
  "no setup has passed an unseen-data test after costs yet" when the setup file is empty, or "none of the N setups
  triggered" when it is not.
- **Tests when it is built.** Python: the tag needs every filter; the cap counts only the session's first N; a stale or
  missing record means no tag; the flag off means no tag. Playwright on mocked data with a fixed clock (no screenshots):
  empty setup file -> "No setup qualifies today"; one tagged idea -> the card shows n, hit rate, expectancy with its
  interval and worst day; an option idea -> PAPER ONLY; a third tagged idea on a cap of 2 -> not in the section.

## 5. Limits

- Options: the engine labels each idea T1-or-stop over 2 sessions (the gate's labelling), not the live trailing plan
  (R-111 / R-112 scored the intraday plans on 2026 only and found no edge either). MODELLED premiums use a constant
  realised-vol IV on a synthetic strike grid; REAL_OPTION covers about 4 weeks (4-12 sessions per class here).
- The liquidity class (28 names) and the measured spreads come from 6 recorded sessions in Oct 2026 and are applied to
  all history.
- Cash: today's F&O stock list replayed over 2016-2026 (survivorship bias, which flatters the result; it was still
  negative); cash slippage is the configured 0.05 % per side (no recorded cash bid / ask).
- The holdout is the same late period on which R-111 V1, R-112 N8 and the gate's family tables were scored for other
  rules of these families; it is counted in Holm (m = 5) but it is not pristine. 26 Oct is not in the replay.
- The daily cap is causal (first N of the day); a whole-day ranking was not tested because it would use later ideas.

Reproduction (offline, read-only data): the commands in the docstring of `core/replay_lab/tools/high_conviction_study.py`
(`equity`, `evaluate`, `holdout`, `register`). The committed `equity` command re-created the cash trade file
byte-identically, and after the guard fixes (family names imported from the engine, Holm through `study_common.holm`)
`evaluate` re-created the development tables byte-identically; the holdout was not re-run. The 25 trials (11 variants x the layers each was scored on) are in
`core/replay_lab/research_trials.jsonl`, ticket R-113.
