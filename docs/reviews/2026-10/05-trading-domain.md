# 05 — Trading-domain review (R-079)

Track: trading-domain research for T-232. Date: 5 Oct 2026. Branch `product-review-2026-10`. Read-only review; this
file is the only output. Nothing here is personal investment advice: it checks the **system's rules** against
published regulation, research and practitioner convention, and says how to test each proposed change on MIA's own
data before adopting it (T-187).

## 0. How to read this

- **Rule as implemented** cites `file:line` in `mia/` (config) or the code.
- **Verdict**: KEEP (consistent with evidence), CHANGE (evidence or arithmetic says the rule is wrong or
  incomplete), NEEDS DATA (plausible, but only MIA's own labelled outcomes can decide).
- **Sources** are listed in section 15 with an ID (`[S..]` regulator / exchange / broker, `[R..]` research,
  `[B..]` books). Web sources were read on 5 Oct 2026, mostly through search summaries of the page; where the
  primary PDF was not opened this is said. Books were **not** re-fetched: they are cited from general knowledge and
  marked `BOOK — page refs UNVERIFIED`. Anything else I could not confirm is marked **UNVERIFIED**.
- Arithmetic marked *(derived)* is mine, from the system's own numbers; check it before relying on it.
- Evidence grades used for indicators: **A** peer-reviewed and replicated; **B** peer-reviewed or large working
  paper, limited replication or different market; **C** practitioner only; **D** none found.

### The five facts that frame everything else

1. **The base rate is against the default instrument.** SEBI: 93 % of ~1 crore individual F&O traders lost money
   over FY22–FY24 (average loss ≈ ₹2 lakh including costs; only 1 % made more than ₹1 lakh) [S1]; 91 % lost in FY25,
   net loss ₹1,05,603 crore, mostly in weekly index options [S2]. 71 % of individual intraday traders in the cash
   segment lost in FY23; 80 % of those with more than 500 trades a year [S3].
2. **MIA's own backtest agrees.** All four option families lose after costs on development data
   (staged CE −₹789, staged PE −₹614, intraday CE −₹486, intraday PE −₹898 per trade; `docs/BACKTEST.md:119-124`),
   with T1-before-stop ≈ 52 % and median reward:risk ≈ 0.72.
3. **52 % is below the no-skill baseline for these levels** *(derived)*. With a target 0.28 ATR away and a stop
   0.44 ATR away (`config/ideas.yaml:77-78`), a driftless random walk reaches the target first
   0.44 / (0.44 + 0.28) = **61 %** of the time. A 52–55 % hit rate with these levels is evidence of *negative*
   edge after theta, spread and the stop-first rule, not of "nearly there".
4. **Break-even hit rate after costs is ≈ 64–69 %** *(derived, section 4)* at reward:risk 0.72. Liquide's own
   public claim is a 70 % hit rate [S16]; at 0.72 R:R even 70 % is roughly break-even after costs.
5. **The per-trade limit is smaller than one lot's technical risk** for most contracts, so the system "fits" the
   trade by pulling the stop in (limit stop) instead of declining the trade. On 5 Oct this produced 31
   LIMIT_STOP_ADVISED and 9 LIMIT_LOSS_EXIT against 1 rule STOP_HIT
   (`evidence/sessions/2026-10-05-laptop-33v4igm1/REPORT.md` § Personal trades). Section 3 explains why that is the
   wrong repair.

---

## 1. Buying index and stock options intraday as the default instrument

**Rule as implemented.** Every intraday family is routed to bought options: `config/strategies.yaml:133-162`
(`vehicle: option_buying` for INTRADAY_* and STAGED_*), `config/strategies.yaml:179-184` (INDEX_LEVELS). The engine
buys CE on a break up and PE on a break down (`orchestrator/ideas/options.py:83-123`,
`orchestrator/ideas/staged.py:134-171`); short options have no rules (`orchestrator/ideas/levels.py:54-55`). The
library file already carries the right caveat: "Option buying is only a VEHICLE … never a strategy in itself"
(`config/strategies.yaml:126-128`).

**What regulators and research say.**
- Loss statistics: see fact 1 [S1][S2][S3]. SEBI's July 2024 consultation paper: individual index-option holding
  periods average under 30 minutes; up to 40 % of expiry-day notional turnover is in the last hour; 85 % of 92.5 lakh
  individuals in NSE index derivatives lost in FY24 [S4]. Proprietary traders and FPIs made ₹33,000 crore and
  ₹28,000 crore gross in FY24, largely by algorithm [S1] — the counterparties are faster and better capitalised.
- Structural expected value: at-the-money straddles lose about 3 % a week on average (Coval & Shumway 2001) [R3];
  the variance risk premium is negative for buyers (Carr & Wu 2009) [R4]; the same positive seller's premium is
  documented for NIFTY options [R4b]. A long option therefore starts with negative carry; the directional signal has
  to overcome theta + the volatility premium + spread before it earns anything.
- Retail option behaviour: retail buyers overpay for expected volatility, pay very large spreads and lose 5–14 %
  on average around earnings (de Silva, Smith & So 2025) [R5]; retail lost money daily in 0DTE S&P options [R6].
  (Bryzgalova, Pavlova & Sikorskaya, JF 2023, on retail option losses: cited from memory, details **UNVERIFIED** [R7].)
- Day-trading base rates outside India: fewer than 1 % of Taiwanese day traders are predictably profitable after
  fees [R1]; 97 % of Brazilians who day-traded futures for 300+ days lost [R2]. Zerodha's own data: under 1 % of
  active traders beat a fixed deposit over three years; overtrading is the main cause [S19].
- When practitioners *do* buy options: for a fast, large expected move, with implied volatility not already
  elevated, enough time to expiry that theta is small relative to the expected move, and a liquid near-the-money
  strike (Natenberg; Zerodha Varsity options module — `BOOK/COURSE, UNVERIFIED` [B6]).

**Verdict: CHANGE (the default), KEEP (SHADOW mode and the "vehicle" framing).**

**Recommended rule.**
1. Split every intraday idea into **signal** and **vehicle**. First measure the signal on the underlying alone:
   T1-before-stop and expectancy in ATR units with cash-intraday costs. If the underlying signal does not beat the
   61 % baseline (fact 3), no option wrapper can rescue it and the family stays held.
2. Choose the vehicle per idea by expected cost in R, not by default: (a) cash intraday (position size can be
   matched to the rupee limit exactly; linear payoff; no theta/IV; `costs.yaml:60-69`), (b) long option only when
   round-trip cost ≤ a configured fraction of R and days to expiry ≥ a floor (section 8), (c) no trade.
   Futures rarely fit a ₹1,500 limit (one NIFTY lot of 65 moves ₹65 a point) *(derived)*.
3. Never present option buying as "proven". The class label should describe the underlying signal only (section 10).

**Validate on MIA data.** The EQUITY backtest layer already exists (`config/backtest.yaml:124-135` in the engine
block). Run the STAGED_* and INTRADAY_* entry rules through it with underlying stop/targets (0.44 / 0.28 ATR) and
report: hit rate vs 61 %, expectancy in R after cash costs, per regime. Then compare with the MODELLED and
REAL_OPTION layers for the same trades: the difference is the vehicle drag in rupees.

---

## 2. Position sizing: ₹1,500 per trade, ₹2,500 per day

**Rule as implemented.** `config/risk.yaml:15` `max_risk_per_trade_rupees: 1500` (one lot, |entry − stop| × lot);
`:12` `max_daily_loss_rupees: 2500`; `:6` `max_trades_per_day: 2`; `:7` one open trade; `:8` pause after 2
consecutive losses; `:16` 30-minute cooldown after a stop; `:53` `idea_gate.lots: 1`. Checks:
`orchestrator/ideas/risk_gate.py:202-232`, `:269-299`; index engine `orchestrator/risk.py:252-281`. There is **no
account-size key anywhere in `risk.yaml`** (grep: none), so the limits are absolute rupees, not a fraction of
capital. Personal trades are not subject to trade-count, cooldown or daily-loss checks
(`docs/PERSONAL_TRADES.md:210` — `daily_loss_remaining` is always UNAVAILABLE for them); 20 personal positions were
opened on 5 Oct against a system limit of 2.

**What practitioners say.**
- Size from risk: position size = (capital × risk %) ÷ (entry − stop). The stop comes from the market; size is the
  free variable (Van Tharp, R-multiples and position sizing [R18][B1]; Zerodha Varsity defers to Tharp [S20]).
- Typical limits: 1 % of capital per trade (Tharp), at most 2 % (Elder), and stop trading for the month after a 6 %
  drawdown (Elder's 6 % rule) [R17][B2]. Carver sizes by volatility target and warns that small accounts cannot
  size finely because of minimum lot sizes [B3 — UNVERIFIED page].
- Trade count: more trades → more losers (80 % of >500-trades-a-year cash intraday traders lost [S3]); the average
  loss-maker trades more than the average profit-maker [S3]; overtrading after losses is Zerodha's stated top cause,
  hence its Kill Switch (12-hour lockout) and Nudge [S19].
- Daily stop conventions: 2–3 R or a fixed % per day is common desk practice — practitioner convention, no primary
  source found (**UNVERIFIED**).

**Assessment.**
- ₹2,500 per day = 1.67 × the per-trade limit, so after one full loss the second trade may risk at most ₹1,000
  (`risk_gate.py:214-232` enforces this). Coherent with `max_trades_per_day: 2` and the 2-loss pause.
- Whether ₹1,500 is prudent depends on capital, which the system does not know: it is 1 % of ₹1.5 lakh, 2 % of
  ₹75,000. SEBI's average *annual* loss per F&O trader is ≈ ₹1.1 lakh [S2]: at ₹2,500 a day that is 44 losing days.
- There is no weekly or monthly brake. A run of maximum-loss days is unbounded.
- The cap of 2 trades is a system-idea rule only; the user's own behaviour (20 entries in one session) is outside it.

**Verdict.** Per-trade and daily rupee limits: **KEEP** the structure, **NEEDS DATA** for the amounts (account
size). Missing rules: **CHANGE**.

**Recommended rules.**
1. Add `trading.capital_rupees` (user-entered, stays local) and show both limits as % of capital on the Risk page;
   warn when per-trade risk > 1 % or daily > 2.5 % (Tharp/Elder defaults; configurable).
2. Add `max_weekly_loss_rupees` and `max_monthly_loss_rupees` (start: 6 % of capital per month, Elder) → when hit,
   new ideas are HELD for the rest of the period.
3. Apply the trade-count, cooldown and daily-loss arithmetic to **personal trades as information**: the Active
   trades panel shows "trade 7 today (your limit: 2)", "daily loss ₹x of ₹2,500", and after the limit a standing
   red banner. Decision support only — no blocking of the user's own orders is possible or intended.
4. Count a trade against the day at entry, not at notification.

**Validate.** From the Tracker's personal-trade history: P&L by trade number within the day (1st, 2nd, 3rd…10th+)
and P&L of trades opened within 30 minutes of a losing exit versus others. If trades after the 2nd, or within the
cooldown, are net negative, the limits are confirmed on the user's own data.

---

## 3. Stops for long options, and the "limit stop"

**Rule as implemented.**
- Staged family: stop = Black-Scholes premium at an adverse underlying move of 0.44 daily ATR, but never tighter
  than 12 % below entry (`staged.py:277-291`; `ideas.yaml:78-79`). Intraday family: underlying invalidation
  (opening-range edge / prior-day level / VWAP) mapped to premium, floor 17.5 % (`options.py:167-185`;
  `ideas.yaml:43`). Stops are evaluated on premium bars (`lifecycle.py:173-183`).
- **Limit stop** (personal trades): when the rule stop risks more than ₹1,500, the system advises a tighter stop at
  entry − limit ÷ quantity (TIGHTEN), and says EXIT when LTP reaches it
  (`trade_tracker/personal_trades.py:186-193`, `:473-503`).
- Time stop and underlying-invalidation exit exist but are off (`ideas.yaml:111-116`).
- Idea cards: a rule stop above the limit is a BLOCK (`risk_gate.py:202-211`), which is the correct treatment.

**What practice says.**
- A stop belongs where the trade idea is wrong (structure / volatility), and size is adjusted to it; when the
  smallest tradable size still exceeds the risk budget, the trade is **skipped**, not squeezed
  (Tharp [B1], Elder [B2], Carver on minimum size [B3]; formula in [R18]). Pulling the stop inside normal noise keeps
  the rupee loss per trade but raises the probability of that loss, usually lowering expectancy.
- Stops add value when returns trend and subtract value when they do not (Kaminski & Lo 2014: under a random walk a
  stop always lowers expected return) [R8]. A stop inside the noise band is the random-walk case.
- For options specifically, practitioners prefer an **underlying-level** trigger (the thesis lives in the
  underlying; premium also moves with IV and time) plus a **premium/rupee backstop** and a **time stop** — desk
  convention, no primary source found (**UNVERIFIED**). The system already computes
  `underlying_invalidation` (`levels.py:186`) but exits on premium only.
- Execution reality in India: NSE discontinued stop-loss-market orders for options on 27 Sep 2021; Zerodha blocks
  market orders on all stock options; a stop is an SL-limit order and can be jumped in a fast move or a wide book
  [S17]. Realised loss can exceed the planned stop; backtests that fill at the stop price are optimistic.

**Why the limit stop is the wrong repair** *(derived, illustrative)*. NIFTY lot = 65 [S7]. With daily ATR ≈ 1 % of
≈ 22,750 ≈ 230 points, a 0.44 ATR stop ≈ 100 index points ≈ ₹50–55 of premium at delta 0.5–0.55 ≈ ₹3,300–3,600 per
lot — more than twice the ₹1,500 limit. The limit stop then sits ≈ ₹23 of premium ≈ 42–46 index points ≈ 0.19 ATR
from entry, well inside one hour's normal range. Stock options are similar (example in `PERSONAL_TRADES.md:306`:
lot 350 at ₹51; the 12 % minimum stop alone is ₹2,142 per lot). The 5 Oct counts (9 limit exits vs 1 rule stop,
4 T1 hits) are what that arithmetic predicts.

**Verdict: CHANGE.**

**Recommended rule.**
1. **Before entry** (ideas): keep BLOCK when one lot's rule-stop risk exceeds the limit. Add the suggestion text
   "one lot risks ₹X > ₹1,500: skip, or use the cash vehicle sized to ₹1,500" instead of any tighter stop.
2. **After entry** (personal trades already held): keep showing the rupee limit as a **loss backstop**
   ("EXIT at −₹1,500" is legitimate risk control), but stop calling it a stop that makes the trade valid. Replace
   TIGHTEN wording with: "This position's rule stop risks ₹X (N × your limit). The limit exit at ₹Y is inside
   normal noise (Z ATR). Position is oversized for the limit." Record `oversize_ratio = rule risk ÷ limit`.
3. Evaluate option stops on the **underlying invalidation close** (1- or 5-minute close beyond the level) with the
   premium stop as backstop; turn on `exits.underlying_invalidation` in replay first (T-186).
4. Add a **time stop** in replay (`ideas.yaml:111-113`: 45 minutes without T1) — theta and opportunity cost.
5. Backtest fills: stop fills at min(stop, next bar open) − slippage, never at the stop price when the bar gaps.

**Validate.** For every LIMIT_LOSS_EXIT in the Tracker history, label what happened next from minute bars:
(a) rule stop hit first, (b) T1 hit first, (c) neither by close. If (b) + (c-positive) exceeds (a), the limit stop
is cutting trades that would have worked. Also report MAE (in ATR) of winning trades: any stop tighter than the
80th percentile MAE of winners is inside noise by construction.

---

## 4. Targets, reward:risk and the accuracy metric

**Rule as implemented.**
- Staged: T1/T2/T3 at 0.28 / 0.52 / 0.76 ATR underlying moves, stop 0.44 ATR (`ideas.yaml:77-78`); intraday family:
  targets at 1.0 / 1.5 / 2.33 R (`ideas.yaml:44`); equity "flash": target 0.75 ATR, stop 1.5 ATR, with the config's
  own comment "reward:risk is 0.5 — needs a >67 % hit rate" (`ideas.yaml:29-31`).
- Gate: `entry.min_risk_reward: 1.5` to T1 (`risk.yaml:19`; `risk_gate.py:186-199`). Board T-217: engine levels
  give 0.5–1.14, so every entry idea BLOCKs; user decision to keep both (`docs/BOARD.md:71`).
- Accuracy = T1 before stop, with net rupees (`validation.yaml:40-50`; labelling `exit_policy: t1_or_stop`).
- **Three different exit models coexist**: the labeller exits everything at T1 (`validation.yaml:50`); the lifecycle
  holds to T3 with the stop ratcheting to cost then T1 (`lifecycle.py:161-197`); the personal-trade verdict says
  "Book part at T1; keep the rest" (`personal_trades.py:180-185`).

**Expectancy arithmetic** *(derived)*. Per trade in R (R = initial risk), with cost c in R:
E = p × RR − (1 − p) − c, so break-even p* = (1 + c) ÷ (1 + RR).

| R:R to T1 | No-skill hit rate 1 ÷ (1 + RR) | Break-even, c = 0.10 R | Break-even, c = 0.18 R |
|---|---|---|---|
| 0.50 (equity flash) | 66.7 % | 73.3 % | 78.7 % |
| 0.72 (staged, measured median) | 58.1 % | 64.0 % | 68.6 % |
| 1.00 (intraday T1) | 50.0 % | 55.0 % | 59.0 % |
| 1.14 (best engine level) | 46.7 % | 51.4 % | 55.1 % |
| 1.50 (gate minimum) | 40.0 % | 44.0 % | 47.2 % |

c = 0.18 R is one round trip of a ₹50 × 350 contract with `costs.yaml` rates (≈ ₹89 charges + ₹175 slippage at
0.5 % a side ≈ ₹264) against R = ₹1,500. Smaller R makes c larger.

**What practice and research say.**
- A hit rate means nothing without the payoff ratio; expectancy in R is the standard summary (Tharp) [R18][B1].
  High-hit-rate / small-target systems look good until costs: this is exactly how advisory "accuracy" is marketed.
  Liquide publishes "70 % hit rate" [S16]; MIA's replay measured its reference alerts at 33 % T1-before-stop on six
  trades (`docs/LIQUIDE_PLAN.md:77`) — too few to conclude, but the gap between claimed and measured is the point.
- SEBI now requires performance claims by advisers, analysts and algo providers to be verified by PaRRVA (pilot
  Dec 2025, full operation 4 May 2026) because unverified accuracy claims were pervasive [S15].
- Scaling out (partial booking at T1) raises the share of green trades and lowers the average win; net effect on
  expectancy can go either way and must be measured (secondary source [R20]; no peer-reviewed study found — **C**).
- A "1.5 minimum R:R" is a practitioner heuristic (Elder, Varsity: **UNVERIFIED** page), not a law: a 0.7 R:R
  system with a true 75 % hit rate is fine; a 2:1 system at 30 % is not. The gate that matters is expectancy with a
  confidence interval — which T-225 already computes.

**One-lot problem.** At `idea_gate.lots: 1` a position cannot be partly booked. "Book part at T1" and a three-target
ladder are only executable with ≥ 2–3 lots, which the ₹1,500 limit almost never allows. The lifecycle (hold whole
position to T3 with a ratcheting stop) is executable; the verdict text is not.

**Verdict.**
- T1-before-stop as the *headline* accuracy metric: **CHANGE** — keep it, never show it alone.
- Min R:R 1.5 while levels give 0.5–1.14: **KEEP the block for now** (it is preventing known-negative trades),
  **CHANGE the design**: the gate should be expectancy-based per certified cell, with R:R as a default for
  uncertified cells.
- Liquide-derived levels (0.28 / 0.44 ATR): **CHANGE** — they fail on MIA's own data and on arithmetic.
- Ladder / partial booking text for one-lot positions: **CHANGE**.

**Recommended rules.**
1. Every place that shows "T1 x %" also shows, for the same trades: n, the **no-skill baseline** for those levels,
   the **break-even rate after costs**, expectancy in R and ₹ with a confidence interval, profit factor, average
   win ÷ average loss, median MAE and MFE in R, max drawdown, longest losing streak.
2. One exit policy per family, the same in labels, lifecycle, card text and verdicts. For one lot: "exit all at
   T1" **or** "hold with ratchet to T3" — pick by measured expectancy, label by what the user is told.
3. `verdict_for`: when quantity equals one lot, never say "Book part"; say "T1 reached — exit, or hold with stop at
   entry" (the lifecycle rule).
4. Candidate level designs for T-187 (replay, not live): (a) retest entry (`ideas.yaml:119-122`, shorter stop);
   (b) stop 0.30 ATR / single target 0.45–0.60 ATR; (c) intraday-family R targets with exit at session close
   (as in the ORB literature [R10]). Judge each against its own no-skill baseline.
5. Equity flash (R:R 0.5, `ideas.yaml:29-31`): hold from approval until a cell shows > 79 % T1 rate with CI — which
   is implausible; redesign rather than wait.

**Validate.** The outcome ledger already stores MFE/MAE and first touch (`docs/LIQUIDE_PLAN.md:40`). Produce the
table above per family × regime from development sessions; add the baseline and break-even columns. No new data
needed.

---

## 5. Trailing stops for intraday option positions

**Rule as implemented.** `ideas.yaml:95-106`: mode `apply`; when the premium high is 0.5 R beyond the last trail
level, stop = high − 0.75 R, at most 3 moves; plus the lifecycle ratchet (T1 → stop to entry, T2 → stop to T1;
`lifecycle.py:193-195`, `:228-246`). Turned on at the user's request on two sessions of replay (cost 2.5 % of P&L,
cut the worst loss from −₹3,185 to −₹699; `ideas.yaml:100-103`), flagged experimental.

**Evidence.**
- Stops/trailing help in trending (serially correlated) series and hurt in mean-reverting or random ones
  (Kaminski & Lo) [R8]; stop-loss overlays improved momentum portfolios on monthly data (Han, Zhou & Zhu) [R9].
  Neither is intraday or options. No rigorous study of trailing stops on intraday long-option premium was found
  (**D**).
- Practitioner preference is to trail on the **underlying** (structure, VWAP, or an ATR "chandelier") rather than on
  premium, because premium falls with time and IV even when the underlying holds, and wide option spreads print
  false lows (LeBeau / Elder — `BOOK, UNVERIFIED`).
- The ORB studies that report an edge hold winners to the **close** with only the initial stop [R10]; early
  profit-locking is what converts a positive-skew strategy into a negative-skew one.

**Assessment.** With T1 at ≈ 0.72 R, the first trail (at +0.5 R → stop at −0.25 R) and the T1 ratchet (stop to
entry) both fire before any real profit is locked; three notices in a short move is also alert load (section 11).
The honest summary of the current evidence is the config's own: too small to adopt.

**Verdict: NEEDS DATA** (keep `apply` as experimental; it is a risk-reducing choice the user made knowingly).

**Recommended.** Measure, per family: exit efficiency = realised R ÷ MFE R; share of trailed stop-outs that later
reached T2/T3; expectancy with trailing off / current / underlying-based trail (close below session VWAP or below
the breakout level). Adopt through T-187 only when the ≥ 20-session replay shows expectancy not worse and drawdown
better. Trail on 5-minute closes, not 1-minute lows, for stock options.

---

## 6. Entry rules and the evidence behind each confirmation

**Rules as implemented.**
- Staged: close beyond the previous-day high/low held 15 minutes on the VWAP side, 09:45–14:30; then a 6 % premium
  pullback and entry above the last 5-minute premium high; untriggered ideas expire 15:00; immediate "at" entry on
  3× bar volume (`ideas.yaml:64-82`; `staged.py:134-214`).
- Intraday: first 5-minute close through the 30-minute opening range **and** the prior-day level, beyond VWAP,
  bar volume ≥ 3× the session average, daily MACD histogram and EMA9 agreeing (`options.py:55-123`;
  `ideas.yaml:40-41`).
- Equity: 20-session high/low break with RSI 55–78, volume ≥ 1.5× average, EMA20 > EMA50; or EMA20 pullback in a
  stacked trend (`equity.py:114-151`; `ideas.yaml:18-27`).
- Session rules: no entries 09:15–09:30 (`risk.yaml:38`), none after 14:45 (`risk.yaml:23`), expiry-day caution
  until 11:00 (`risk.yaml:40`).
- `config/indicators.yaml:100-103` already treats EMA20/EMA44/Supertrend as one confirmation, not three.

**Evidence quality.**

| Element | Evidence | Grade | Note for MIA |
|---|---|---|---|
| Opening-range breakout | Zarattini, Barbon & Aziz 2024: 5-minute ORB on US "stocks in play" (top 20 by relative volume), stop 10 % of ATR, exit at close, 2016–2023, Sharpe 2.8 net of commission [R10]; Zarattini & Aziz 2023 on QQQ [R10]; Holmberg et al. 2013 on crude-oil futures (cited in `strategies.yaml:89`, not re-fetched). Independent replication on indices: gross edge reproduced, **net ≈ zero** [R10d] | B (working papers, US, one decade, bull market) | MIA's variant differs on every parameter: 30-minute range, extra prior-day condition, option vehicle, R targets, no "stocks in play" ranking. Calling the family PROVEN (`strategies.yaml:133-146`) overstates it |
| Relative volume ("in play") | The ORB edge is concentrated in abnormal-volume names [R10] | B | MIA uses bar volume vs the session's earlier bars (3×), not volume vs the same time-of-day average over prior days. Test the paper's definition |
| Prior-day high/low break held 15 min | No direct study found. Related: trading-range breaks on daily DJIA (Brock et al. 1992), which did not survive out of sample (Sullivan et al. 1999) — both cited in `strategies.yaml:61-64`, not re-fetched | D for the intraday form | Fitted to 15 Liquide events (`ideas.yaml:62-63`); a hypothesis |
| VWAP side | Zarattini & Aziz 2023: VWAP trend rule on QQQ/TQQQ 2018–2023 [R10c] | C–B (one instrument, in-sample) | Reasonable as a filter; unproven as an edge |
| Daily trend filter (EMA / MACD) | Time-series momentum is robust at 1–12-month horizons (Moskowitz et al.; cited in `strategies.yaml:33`, not re-fetched) | A for 12-month, **D** for EMA9 / MACD histogram | `option_bias` uses EMA9 + MACD histogram (`options.py:55-60`), which is not the published filter. The gate's S1 uses 252/126-session lookbacks — use that one |
| RSI bands, Supertrend | Indian studies report many false signals; results sensitive to parameters [R11c]. Supertrend: no peer-reviewed robust evidence found | D | Display context only; do not count as confirmation |
| Intraday technical rules in general | 7,846 rules on 5-minute SPY: none significant after data-snooping correction (Marshall, Cahan & Cahan 2008) [R11]; of 95 modern TA studies 56 positive, most with snooping / cost problems (Park & Irwin 2007) [R12] | A (for the caution) | The prior for any intraday rule set is "no net edge" |
| No trade 09:15–09:30 | Indian intraday volatility is U- or reverse-J-shaped; the first ~20 minutes are the most volatile [R15]; spreads are widest at the open (standard microstructure; **UNVERIFIED** primary) | B | Sensible for option buyers (IV and spreads unsettled). But note the ORB evidence takes its entry at 09:20–09:35; test 09:20 / 09:30 / 09:45 starts in replay |
| Last entry 14:45 | 40 % of expiry-day notional turnover is in the last hour [S4]; broker intraday square-off around 15:20–15:25 (**UNVERIFIED** time); last-half-hour momentum exists (Gao et al., `strategies.yaml:97-105`, disabled) | C | KEEP. A 14:45 entry with a 2-session horizon becomes an overnight long option — make that explicit on the card |
| Staged watch → entry on pullback | No published evidence; logically reduces chase | D | Measure fill rate: on 5 Oct, 66 of 88 staged ideas expired and 35 "activated after expiry" (REPORT § Ideas) — the pullback entry often does not trade |

**Verdict.** Session windows: **KEEP**. Staged/intraday entry rules: **NEEDS DATA** (they are unproven variants).
"PROVEN" status for INTRADAY_* and PULLBACK (`mapping: variant` / `approximate`): **CHANGE** to a status that says
"published class, MIA variant untested".

**Recommended.** (1) Backtest the published 5-minute ORB as specified [R10] on NSE F&O stocks first — a faithful
replication tells you whether the class works in India before testing MIA's variant. (2) Replace `option_bias` with
the S1 filter the gate already uses. (3) Add relative volume vs same-time-of-day average. (4) Report per-condition
ablation: expectancy with each confirmation removed; delete conditions that do not add out-of-sample expectancy.

---

## 7. Regime filters and event days

**Rule as implemented.** Regime = NIFTY trend (ADX ≥ 20 and EMA20 slope) × volatility (India VIX ≥ 80th percentile
of 252 sessions = HIGH_VOL) × alignment with the symbol's own trend (`config/selection.yaml:68-80`;
`strategies.yaml:21-25`); the index engine blocks RANGE_BOUND / UNCERTAIN / LOW_VOLATILITY for option buying and
cautions on HIGH_VOLATILITY (`orchestrator/risk.py:311-317`); expiry day blocked before 11:00
(`risk.py:319-326`). **Events are context only**: "Nothing here is a trading rule" (`config/market_events.yaml:2`);
the stock evidence block has `event_risk_status` (`risk.py:451-452`) but the idea engine does not use results
dates, RBI days or the Budget. Today (5–7 Oct 2026) is an RBI MPC meeting with the decision on 7 Oct 10:00
(`market_events.yaml` rbi_mpc). When VIX is missing the gate holds (43 VIX_UNAVAILABLE on 5 Oct) — correct.

**Evidence.**
- Volatility-managed exposure improves risk-adjusted returns (Moreira & Muir 2017) and momentum crashes cluster in
  high-volatility rebounds (Daniel & Moskowitz 2016) — cited in `strategies.yaml:110-112`, not re-fetched (**A**
  for portfolios; not specific to option buyers).
- For an option **buyer**, high IV cuts both ways: bigger moves, dearer premium. The variance risk premium is
  positive for sellers in India [R4b]; whether MIA's CE/PE buys do better in HIGH_VOL is an empirical question.
- Events: IV rises into and collapses after scheduled events; retail buyers lose 5–14 % around earnings from
  overpaying and spreads [R5]. Indian practitioner notes: NIFTY ATM IV falling sharply within hours of the Budget
  speech; NIFTY moving 2–3 % intraday on 10 of 12 Budget days 2014–2023 [R21] (broker commentary, **C**).
- Expiry day: 0DTE retail losses [R6]; SEBI's expiry-day measures (one weekly per exchange, 2 % ELM on short
  options, intraday limits) [S5]; SEBI's interim order alleging index manipulation on 18 Bank Nifty expiry days
  [S22]. Expiry-day index behaviour is the least trustworthy tape for a breakout rule.
- MIA's own hint (2 sessions): CE against a NIFTY downtrend 19 % T1, PE with the trend 70 %
  (`docs/LIQUIDE_PLAN.md:81`) — consistent with trend alignment mattering, far too small to rely on.

**Verdict.** Regime dimensions and fail-closed on missing VIX: **KEEP**. Thresholds (ADX 20, VIX 80th pct):
**NEEDS DATA**. No event filter in the idea path: **CHANGE**.

**Recommended rule.** Add an `event_risk` check to the idea gate, blocking (fail closed when the calendar is not
loaded, like `fo_ban`): (a) the underlying's results / board-meeting date on the entry day or within the holding
horizon; (b) index and bank ideas on RBI decision day until 30 minutes after the announcement; (c) Budget day:
index ideas informational only; (d) index ideas on the index's own expiry day: keep the 11:00 block, and require
next-expiry contracts (already `index_min_days_to_expiry: 2`). Show India VIX level, percentile and 1-day change on
every card.

**Validate.** Tag every backtest trade with event flags from `market_events` (`known_at` prevents look-ahead) and
report expectancy for event vs non-event trades, and by regime cell, before choosing thresholds.

---

## 8. F&O ban, liquidity, strike, expiry, lot sizes

**Rules as implemented.**
- Ban: an underlying on the day's NSE ban list FAILs; list not loaded = UNAVAILABLE; indices exempt
  (`risk_gate.py:378-394`; `risk.yaml:75-76`).
- Liquidity: spread ≤ 2 % of premium, day volume ≥ 100 contracts, OI ≥ 500 contracts (`risk.yaml:26-28`) — but
  these are **advisory checks that need a live quote which phase 1 does not fetch** (`risk.yaml:72-74`), so at
  approval they read UNAVAILABLE and do not affect the verdict.
- Strike: stocks first out-of-the-money; indices nearest in-the-money 100-strike (`ideas.yaml:73`;
  `staged.py:112-131`; `options.py:142-155`).
- Expiry: stocks ≥ 6–7 days (`ideas.yaml:42`, `:75`), indices ≥ 2 days (`:76`), exit 2 days before expiry (`:46`);
  `risk.yaml:29` `min_days_to_expiry: 1`.
- Lot size: from the current Kite catalogue; the modelled backtest applies **today's lot to all history**
  (`backtest.yaml:121-122`).

**What the rules and research say.**
- Ban: a stock enters the ban above 95 % of MWPL and leaves below 80 %. From 1 Oct 2025 MWPL is the lower of 15 % of
  free float or 65× average daily delivery value (floor 10 % of free float), open interest is delta-based (FutEq),
  and positions in the ban period must reduce delta exposure day over day; intraday MWPL monitoring began
  3 Nov 2025 [S10]. Blocking new ideas in banned names is correct.
- Stock-option liquidity is thin away from the money and early in the series; spreads of 1–5 % of premium are
  common in illiquid strikes [S26 — weak secondary]. Zerodha blocks market orders on every stock option and NSE has
  no SL-M for options [S17]: entries and exits are limit orders, so the spread is a real cost and a stop can fail
  to fill.
- Physical settlement: ITM stock options held to expiry are exercised into delivery; delivery margins start four
  days before expiry (10 % → 25 % → 45 % of exchange margin, then 25 % and 50 % of contract value); Zerodha blocks
  fresh long OTM stock options on the last two days (Monday and Tuesday of expiry week) [S18]. Exiting two days
  before expiry is consistent with this; the margin ramp actually starts at E−4.
- Expiry calendar: NSE index and stock derivatives expire on **Tuesday** since 1 Sep 2025 [S6]; one weekly index
  series per exchange since 20 Nov 2024 (NIFTY on NSE) [S5]. SEBI has said it is considering ending or lengthening
  weekly expiries; a consultation paper was expected after the Sep 2025 board meeting — current status
  **UNVERIFIED** [S21].
- Lot sizes: NIFTY 75 → 65, BANKNIFTY 35 → 30, FINNIFTY 65 → 60, MIDCPNIFTY 140 → 120 for contracts after the
  30 Dec 2025 monthly expiry [S7]; index contract value was raised to ₹15–20 lakh from 20 Nov 2024 [S5]; stock
  derivative lots are set for ₹5–10 lakh contract value (2015 rule; current band **UNVERIFIED**) [S23]. Earlier
  NIFTY lots (75 → 50 → 25 → 75) are recalled, **UNVERIFIED**.
- Strike: for a short intraday hold, near-the-money / slightly ITM (delta ≈ 0.5–0.7) gives the most move per rupee
  of spread and the least theta share; OTM is cheaper per lot (fits a rupee limit) but needs a larger move to pay
  the spread — practitioner guidance (**C**, [B6] UNVERIFIED).
- Theta *(derived)*: ATM theta per day ≈ premium ÷ (2 × days to expiry): ≈ 25 % a day at 2 days, 10 % at 5 days,
  5 % at 10 days. A 2-day index option held over the 2-session labelling horizon (`validation.yaml:47`) loses
  about half its time value if the index is flat.

**Verdict.**
- F&O ban check: **KEEP**. Add an early warning when open interest is near the limit (**NEEDS DATA**: NSE publishes
  MWPL usage; source for an intraday feed **UNVERIFIED**).
- Liquidity checks not enforced at approval: **CHANGE** — this is the most concrete gap in the gate.
- Thresholds: **CHANGE** spread to an R-based limit; volume/OI **NEEDS DATA**.
- Strike rule: **NEEDS DATA**. Index 2-day minimum: **CHANGE** to a higher floor pending data.
- Today's lot applied to history: **CHANGE**.
- `risk.yaml:29` (1 day) contradicts `ideas.yaml:76` (2 days): **CHANGE** to one source of truth.

**Recommended rules.**
1. A live quote is mandatory for an option idea to be approvable; no quote = UNAVAILABLE = not approvable.
2. Spread limit tied to risk *(derived)*: (ask − bid) × lot ≤ 10 % of the idea's rupee risk, and ≤ 2 % of premium.
   At R = ₹1,500 and lot 350 that is a spread ≤ ₹0.43.
3. Volume/OI floors per contract from measured data: start at day volume ≥ 500 contracts and OI ≥ 1,000 contracts
   for stock options (uncalibrated; purpose is exit certainty for one lot, so calibrate on "could one lot have
   exited within 2 ticks of mid in every minute after entry").
4. Index `index_min_days_to_expiry`: test 2 / 3 / 5 trading days; default 3 until measured. Never the expiry day's
   own series.
5. Stock options: no new ideas from E−4 (margin ramp) rather than E−2; contracts roll to next month in expiry week.
6. Backtest in **R and premium %**; rupees only with the contract's own lot (`lot_size_basis: CONTRACT`), or with a
   dated lot-size table.

**Validate.** From archived chain snapshots (T-164/T-183): median and 90th-percentile spread % by underlying,
moneyness, time of day and days to expiry; then recompute net expectancy with measured half-spreads. Strike test:
same entries on first-OTM vs ATM vs first-ITM in the REAL_OPTION layer.

---

## 9. Costs — `config/costs.yaml` against published rates (read 5 Oct 2026)

| Item | `costs.yaml` | Published (Zerodha charges page [S9]; Budget 2026 [S8]) | Result |
|---|---|---|---|
| Options brokerage | ₹20 per executed order (`:11`) | "Flat Rs. 20 per executed order" | Match |
| Options STT | 0.15 % sell side on premium (`:17`) | 0.15 % sell side on premium; raised from 0.10 % on 1 Apr 2026 | Match |
| STT on exercise | 0.15 % of intrinsic (`:20`) | 0.15 % of intrinsic (raised from 0.125 %); stock options held to expiry are delivered, with a further 0.1 % on contract value [S18] | Match; delivery leg not modelled (system exits before expiry) |
| NSE transaction charge, options | 0.03553 % of premium (`:25`) | NSE 0.03553 % (on premium) | Match |
| SEBI fee | ₹10 / crore | ₹10 / crore | Match |
| Stamp duty, options | 0.003 % buy side | 0.003 % or ₹300 / crore buy side | Match |
| GST | 18 % on brokerage + SEBI + transaction | Same | Match |
| IPFT | ₹0.01 / crore | Page text: "₹0.01 per crore + GST" | Match to the page; the figure looks low — **UNVERIFIED** against the NSE circular; immaterial |
| **Equity NSE transaction charge** | **0.00297 %** (`:64`, `:76`) | **0.00307 %** | **Stale — CHANGE** (0.00297 % was the 1 Oct 2024 rate [S24]; date of the later revision UNVERIFIED) |
| Equity intraday STT / stamp / brokerage | 0.025 % sell; 0.003 % buy; 0.03 % capped ₹20 | Same | Match |
| Equity delivery STT / stamp / DP | 0.1 % both; 0.015 % buy; ₹15.34 | Same | Match |
| Futures | not present | Brokerage 0.03 % capped ₹20; STT **0.05 %** sell (from 1 Apr 2026); NSE 0.00183 %; stamp 0.002 % buy | **Missing** — needed for `vehicle: cash_or_futures` (`strategies.yaml:81`) |
| Slippage, options | half spread when quoted; else 0.5 % of premium per side; min one tick (`:42-49`) | n/a | **Optimistic**: the gate allows a 2 % spread (1 % per side); stock-option spreads of 1–5 % are common [S26]. Stress ×2 (`backtest.yaml:155`) only reaches 1 % |
| Orders per round trip | 2 (`:12`) | n/a | Understates when targets are laddered (each partial exit is another ₹20 + GST) |

**Verdict.** Options statutory block: **KEEP** (accurate). Equity transaction charge: **CHANGE** to 0.00307 %.
Futures block: **CHANGE** (add). Slippage: **NEEDS DATA** — replace the fallback with the measured median
half-spread per liquidity bucket and stress at the 90th percentile, not ×2.

**Cost in perspective** *(derived)*: ≈ ₹264 per round trip on a ₹17,500 premium position ≈ 0.18 R at R = ₹1,500;
two trades a day ≈ ₹530 ≈ 21 % of the daily loss limit, before any loss. SEBI: the average individual spent
₹26,000 on F&O transaction costs in FY24 [S1].

**Process.** `as_of` is good practice. Add a quarterly re-read of [S9] plus a check after each Union Budget and NSE
charge circular; the scoreboard already records the file hash.

---

## 10. Backtesting standards and what "proven" can honestly mean

**As implemented.** Chronological split with the latest 25 % of sessions as single-use holdout
(`validation.yaml:8`), calibration sessions excluded from holdout (`:17`), expanding walk-forward from 10 sessions
(`:11`), ≥ 20 sessions and ≥ 30 development / 10 holdout trades (`:21-26`), session-clustered bootstrap 90 %
interval (`backtest.yaml:150-152`), cost stress ×2 (`:155`), Benjamini–Hochberg FDR 0.10 across cells
(`validation.yaml:60`), single-use holdout ledger, stop-first on ambiguous bars (`:40`), fail-closed gate
(`risk.yaml:96-125`). Option premiums before ~3 months ago are Black-Scholes from the underlying with realised
volatility × 1.15 (`backtest.yaml:96-102`); Kite keeps no expired-contract history (`docs/BACKTEST.md:32-34`).
Classes are labelled PROVEN from literature with `citation_verified: false` (`strategies.yaml:17-18`).

This is a stronger framework than most retail systems have. The gaps are in what it cannot see.

**What the standards say.**
- Multiple testing: with many trials, the best backtest is expected to look good by chance; deflate the Sharpe
  ratio by the number of trials and estimate the probability of backtest overfitting (Bailey & López de Prado;
  Bailey, Borwein, López de Prado & Zhu) [R13]. New findings should clear t ≈ 3, not 2 (Harvey, Liu & Zhu 2016)
  [R14]. Published anomalies decay out of sample and after publication (McLean & Pontiff 2016, cited in
  `strategies.yaml:78`; magnitudes recalled, **UNVERIFIED**).
- Data-snooping in technical rules specifically: [R11][R12]. Aronson's whole book is this point [B5 — UNVERIFIED
  page].
- Walk-forward and purged/embargoed cross-validation for overlapping labels (López de Prado, *Advances in Financial
  Machine Learning* [B4 — UNVERIFIED page]). MIA's 2-session label horizon overlaps consecutive sessions: a
  1-session embargo between train and test folds is needed.
- Sample size *(derived)*: the 95 % interval on a hit rate is ± 18 points at n = 30, ± 5.6 at n = 300, ± 3.1 at
  n = 1,000. Telling a 63 % system from the 58 % no-skill baseline with 80 % power needs ≈ 750 independent trades;
  trades cluster within sessions, so the effective n is smaller. Thirty trades cannot certify anything.
- Survivorship / look-ahead in the universe: today's NIFTY 500 and today's F&O list applied to ten years of history
  (`ideas.yaml:8-12`; `backtest.yaml` `universes`) includes only names that survived and grew into the lists.
- Modelled option prices: Black-Scholes with flat realised-volatility IV has no skew, no intraday IV change, no
  event premium, no spread widening in fast markets — precisely the things that hurt a breakout buyer. The two-session
  cross-check (`docs/BACKTEST.md:126-128`) is encouraging and far too small.
- Fill realism: SL-limit stops can gap [S17]; entries "above the last 5-minute premium high" fill at the ask in a
  moving book.

**Verdict.** Framework (holdout, single-use ledger, FDR, bootstrap, stop-first, fail-closed): **KEEP**.
`min_trades: 30`: **CHANGE**. Universe membership: **CHANGE**. "PROVEN" label: **CHANGE**. Modelled layer as the
deciding layer for options (`risk.yaml:121`): **NEEDS DATA** — acceptable for *holding* ideas, not for *certifying*.

**Recommended.**
1. Rename statuses: `PUBLISHED_PRIOR` (literature exists for the class) → `REPLICATED_IN` (the published rule,
   as published, has positive net expectancy on NSE data, CI low > 0, t ≥ 3) → `CERTIFIED` (MIA's own variant passes
   development + single-use holdout per regime cell) → `LIVE_CONFIRMED` (≥ 3 months / ≥ 100 paper or tracked trades
   with realised expectancy inside the backtest interval). Only the last may be called proven in the UI.
2. Gate minimums: `min_trades` ≥ 200 per cell with ≥ 40 distinct sessions and ≥ 2 distinct market regimes
   (uncalibrated; purpose: CI narrower than the edge claimed). Keep `ci_low > 0` and add `t ≥ 3` on session-level
   mean R.
3. Keep a **trial ledger**: every family × parameter × exit × filter variant ever evaluated, with dates. Report the
   count on every certification and compute a deflated statistic [R13].
4. Point-in-time universe: index constituents and F&O eligibility as of each session (NSE archives; availability of
   a clean history **UNVERIFIED**). Until then, label results `SURVIVORSHIP_BIASED`.
5. One-session embargo between walk-forward train and test folds; fold unit month is fine.
6. Options evidence: (a) treat MODELLED as a screen that can only say HOLD; (b) certify on REAL_OPTION as it
   accumulates; (c) buy or build history — NSE publishes end-of-day F&O bhavcopies (settlement prices, OI, IV
   derivable) which give a daily IV series per underlying to replace the 1.15 × realised proxy; intraday expired
   option history needs a vendor (**UNVERIFIED** availability/price). The Kite subscription ending ≈ 4 Nov makes the
   daily archive (T-183) the scarce asset.
7. Decay monitor: a certified cell is suspended when its trailing-50-trade expectancy falls below the backtest CI
   low.

**Validate.** Re-run certification with the stricter minimums in shadow and report how many cells survive; if
none, that is the honest answer for now.

---

## 11. Alerts, checklists, journaling (R-082 session outcomes)

**As implemented.** Notification budgets (`ideas.yaml:53-59`), one-per-sector and 15-minute windows
(`orchestrator/ideas/policy.py:18-62`); personal-trade events STOP_NEAR, TRAIL_MOVED, LIMIT_STOP_ADVISED,
LIMIT_LOSS_EXIT, TARGET hits. On 5 Oct: 138 inbox rows, 98 of them personal-trade events, 31 LIMIT_STOP_ADVISED for
20 positions, 287 idea events held by the backtest gate, and **zero ideas approved** (REPORT § Approval inbox,
§ Findings 3).

**Evidence and practice.**
- Alert fatigue is measured in clinical decision support: 49–96 % of alerts are overridden; override rates rise
  with alert volume and repetition, and a meaningful share of overrides are wrong [R16]. The transferable design
  rules: fewer alerts, each tied to a required action, tiered by severity, no repeats without new information.
- For a discretionary trader the only alerts worth an interruption are state changes that need a decision now:
  entry trigger on an approvable idea, stop/invalidation hit, target hit, risk limit hit, data/feed failure.
  Everything else belongs on the screen, not in a notification (practitioner convention; **C**).
- Pre-trade checklists and written plans are standard desk practice (Elder's trade plan and grading [B2];
  Schwager's interviews repeatedly stress risk rules and review [B7] — `BOOK, UNVERIFIED`). SEBI's finding that
  loss-makers trade more [S3] and Zerodha's Kill Switch/Nudge [S19] are the institutional versions of the same idea.
- Journaling: record plan and outcome in R, exit reason, MAE/MFE, rule adherence and emotional state; review by tag
  (Steenbarger's deliberate-practice framing; field lists in [R19] — vendor source, **C**).

**Verdict.** Budgets and de-duplication: **KEEP**. Personal-trade alert volume and repeated advisories: **CHANGE**.
Journal / session-outcome record: **CHANGE** (build; R-082).

**Recommended.**
1. Alert tiers. **Interrupt** (sound / Telegram later): entry trigger on an approvable idea; stop or underlying
   invalidation hit; T1 hit; per-trade or daily limit reached; feed stale while a position is open. **Screen only**:
   watchlist, approaching, trail moved, stop near, limit-stop advice (once per position at open, as a position
   attribute, not an event stream). Target: ≤ 10 interrupts per session; report the count daily.
2. Pre-trade checklist on the approval card, answered by the system where it can: regime cell and eligibility;
   event risk; liquidity (spread in ₹ and % of R); one-lot rupee risk vs limit; R:R and the break-even hit rate for
   it; trades taken today / daily loss used; "what invalidates this" (underlying level); planned exit time.
3. Journal record per trade (system ideas and personal trades), for the R-082 outcomes panel:

| Group | Fields |
|---|---|
| Identity | trade id, source (MIA idea / personal), linked idea id, family, strategy class, config version |
| Context at entry | date/time, underlying, contract, DTE, moneyness/delta, IV and IV percentile, India VIX, regime cell, alignment, event flags, time bucket, spread % and ₹ at entry |
| Plan | entry, stop (premium and underlying), targets, planned R:R, rupee risk, lots, oversize ratio vs limit, planned exit rule |
| Gate state | risk-gate verdict and each check, backtest-gate verdict, override reason if any |
| Execution | actual entry/exit price and time, slippage vs idea price, order count, costs itemised |
| Path | MAE and MFE in R and ATR, time to MFE, time in trade, first touch (T1 / stop / neither), ambiguous bars |
| Outcome | gross and net ₹, net R, exit reason (target / rule stop / limit exit / trail / time / manual / expiry), what price did next (did it reach T1 or the rule stop after exit) |
| Process | followed plan? (Y/N + which rule broken), trade number of the day, minutes since last loss, free-text note, optional mood tag |

4. Failure reasons as a fixed vocabulary so they can be counted: `NO_FOLLOW_THROUGH` (MFE < 0.5 R, already
   `validation.yaml:43`), `REVERSED_AFTER_T1`, `STOPPED_THEN_WORKED`, `IV_CRUSH`, `THETA_TIME_OUT`,
   `SPREAD_SLIPPAGE`, `AGAINST_REGIME`, `EVENT`, `OVERSIZED_LIMIT_EXIT`, `LATE_ENTRY_CHASE`, `DATA_GAP`.
5. Weekly review page: expectancy by family, regime, time bucket, trade number, rule-adherence flag.

**Validate.** Count interrupts per session before/after; measure time from alert to user action and the share of
alerts never opened. If limit-stop advisories are acted on < 20 % of the time, they are noise.

---

## 12. Human-in-the-loop approval and "decision support, not advice" under Indian regulation

**As implemented.** MIA never places orders (repo rule); ideas need Orchestrator approval; modes
SHADOW / PAPER / ALERT (`risk.yaml:127-141`); Telegram forwarding off; cards and levels are labelled "MIA rule
levels — decision support, not advice" (`levels.py:23`); a held idea can be approved with a written override reason
(`risk.yaml:49-52`). The engine's levels are reverse-engineered from a SEBI-registered research analyst's paid
alerts (`ideas.yaml:62-63`; Liquide is RA INH000009816 [S16]); AIAD's local model explains evidence.

**What the regulations say (summary, not legal advice).**
- **Research Analysts Regulations 2014**: nobody may act as, or hold out as, a research analyst without
  registration; a buy/sell/hold recommendation with price targets on a named security, given to others, is research
  [S12]. **Investment Advisers Regulations 2013**: advice for consideration needs registration; general market
  comment that names no security is exempt [S12b]. A tool a person builds and uses **only for their own trading**
  is not providing a service to anyone — that is my reading; it is the question to put to a professional.
- **Finfluencer circular (29 Jan 2025)**: regulated entities may not associate with unregistered advisers or anyone
  making return claims; "education" may not use the last three months' prices to imply a recommendation [S13].
- **RA/IA amendments (Dec 2024)**: a registered adviser/analyst who uses AI remains solely responsible and must
  disclose the extent of AI use to clients [S14] — applies to registered entities, shows the regulator's direction.
- **Performance claims**: PaRRVA (CARE Ratings with NSE as data centre) verifies past-performance claims of IAs, RAs
  and algo providers; pilot 8 Dec 2025, full operation 4 May 2026; after a transition only verified metrics may be
  communicated [S15].
- **Retail algo framework** (SEBI circular 4 Feb 2025 [S11]; exchange standards effective in phases, full
  applicability 1 Apr 2026 [S11b]): API orders must come from a registered static IP and carry an exchange algo
  tag; above 10 orders per second per exchange/segment the strategy must be registered through the broker;
  third-party algo platforms must be empanelled; "black box" algo providers need RA registration. This governs
  **orders**. MIA sends none; it uses the Kite API for data.

**What the system must not do or claim.**
1. Must not send its ideas, levels or verdicts to anyone other than the user (no shared Telegram group, no
   screenshots posted as calls, no "family and friends" channel). The moment output is distributed, the
   "personal tool" position is gone and RA/IA questions arise. The Notifier should be technically limited to the
   owner's chat id.
2. Must not publish or share accuracy / return figures. Internally, stop using "proven" and "accuracy" without the
   qualifiers in sections 4 and 10; externally, say nothing.
3. Must not place, modify or cancel orders, or pre-fill a broker order ticket through the API, without first
   meeting the algo framework (static IP, tagging) — and that would be a new product decision, not a feature.
4. Must not redistribute Liquide's alerts or screenshots, and should not describe its levels as "Liquide's". Using a
   subscriber's own paid alerts as a private benchmark may still be limited by Liquide's terms of use and by
   copyright in the content — **NEEDS LEGAL CHECK**. (The domain evidence in this review is a second reason to
   stop anchoring on those levels.)
5. Must not let the local AI's explanation read as a recommendation; it explains evidence and never changes a
   verdict (already the rule).
6. Wording: imperative text ("Enter the trade now", "EXIT", "BOOK") is acceptable for the owner's own screen;
   keep the label, and prefer conditional wording tied to the rule ("Rule: exit — LTP at stop"), which is also
   better decision hygiene.
7. Kite Connect terms (personal use, no redistribution of market data) — **UNVERIFIED**, check before any phone /
   remote access beyond the owner (T-231).

**Human-in-the-loop quality.** Approval is only a control if the human can say no meaningfully. On 5 Oct every idea
was BLOCKed or HELD and none approved; the override path ("Approve anyway" + 10 characters, `risk.yaml:52`) is then
the only way to act, which trains override behaviour (section 11, [R16]). Keep overrides rare by design: log them,
show the count, and review each one in the weekly review.

**Verdict.** No-order, approval-first, SHADOW default, fail-closed gates: **KEEP**. Distribution limits, claims
wording, Liquide dependence: **CHANGE / NEEDS LEGAL CHECK** as marked. Items for a SEBI-registered professional or
securities lawyer: (a) personal-use boundary if a second person ever sees the output; (b) Liquide terms/copyright;
(c) any future order automation; (d) Kite API terms.

---

## 13. Prioritised rule changes

Each goes through T-187 (candidate → development/walk-forward → single-use holdout → user approval). "Validate"
uses data MIA already has unless stated.

| # | Change | Reason | Source | Validate on MIA data before adopting |
|---|---|---|---|---|
| 1 | Show the **no-skill baseline and cost-adjusted break-even hit rate** beside every T1 rate; never show accuracy alone; add expectancy (R, ₹, CI), profit factor, MAE/MFE, drawdown | 52 % T1 is below the 61 % baseline of the current levels; headline accuracy misleads | §4 arithmetic; [R18]; [S15] | Recompute from the outcome ledger; no rule change, reporting only — adopt immediately |
| 2 | **Stop tightening to fit the limit**: oversize → skip (ideas) / flag as oversized with rupee backstop (held positions); drop TIGHTEN wording | Limit stop sits inside noise (≈ 0.19 ATR on NIFTY); 9 limit exits vs 1 rule stop on 5 Oct | [B1][B2][R8][S17] | Label what price did after each LIMIT_LOSS_EXIT (T1 first / rule stop first / neither) |
| 3 | **Measure the signal on the underlying first**; choose vehicle (cash intraday / option / none) by cost in R | Option buying is negative-carry and loses in every MIA backtest layer; ₹1,500 cannot be sized in lots | [S1][S2][R3][R4][R5] | Run staged/intraday entries through the EQUITY layer; compare to MODELLED / REAL_OPTION |
| 4 | **Make live-quote liquidity checks blocking**; spread ≤ 10 % of rupee risk and ≤ 2 % of premium | Liquidity checks are advisory and unfetched; stock-option spreads are the largest unmodelled cost | [S17][S26] | Spread distribution from chain snapshots; recompute net expectancy with measured half-spread |
| 5 | **One exit policy** per family across labeller, lifecycle, card and verdict; no "book part" on one lot | Three exit models coexist; partial booking is impossible at one lot | §4 | Compare expectancy: all-out at T1 vs ratchet-to-T3 vs time exit at close |
| 6 | Replace Liquide-derived levels with candidates that have R:R ≥ 1 after costs (retest entry, 0.30 / 0.45–0.60 ATR, hold-to-close) | Current levels lose on MIA data and need a 64–69 % hit rate | §4; [R10] | Replay each candidate against its own baseline; ≥ 20 sessions, then holdout |
| 7 | **Event-risk gate** (results day, RBI decision, Budget, own-expiry day), fail closed | No event rule in the idea path; IV crush and retail losses cluster at events | [R5][R21][S22] | Tag backtest trades with `market_events`; compare expectancy event vs non-event |
| 8 | Certification minimums: ≥ 200 trades, ≥ 40 sessions, ≥ 2 regimes, t ≥ 3; trial ledger; 1-session embargo; rename PROVEN | n = 30 gives ± 18-point intervals; multiple testing | [R13][R14][R11] | Shadow re-certification; report surviving cells |
| 9 | Point-in-time universe and contract-true lot sizes; report in R | Survivorship bias; NIFTY lot changed 75 → 65 in Jan 2026 | [S7] | Re-run backtest with dated membership where available; label the rest biased |
| 10 | Add capital, weekly and monthly loss brakes; show trade count / cooldown / daily loss for **personal** trades | No account-relative limit; 20 personal entries vs a limit of 2 | [R17][S3][S19] | P&L by trade-number-of-day and by minutes-since-loss from Tracker history |
| 11 | Alert tiers; limit-stop advice once per position; ≤ 10 interrupts a session | 98 personal-trade events, 31 repeated advisories | [R16] | Interrupt count; share of alerts acted on |
| 12 | `costs.yaml`: equity NSE charge 0.00307 %; add futures block (STT 0.05 %); measured slippage with 90th-percentile stress | One stale rate; missing vehicle; optimistic fallback | [S9][S8] | Diff net expectancy before/after |
| 13 | Index options: minimum 3 trading days to expiry (test 2 / 3 / 5); stock options: no new ideas from E−4; single `min_days_to_expiry` source | Theta ≈ 25 % a day at 2 DTE; delivery margin ramp from E−4 | §8; [S18] | Expectancy by DTE bucket in REAL_OPTION |
| 14 | Replace `option_bias` (EMA9 + MACD) with the S1 trend filter; add time-of-day relative volume; ablate each confirmation | Short-EMA/MACD filters have no robust evidence; published ORB edge is in relative-volume names | [R10][R11][R12] | Ablation table: expectancy with each condition removed, out of sample |
| 15 | Trailing: keep experimental; test underlying-based trail on 5-minute closes | No evidence for premium trailing intraday | [R8][R9] | Exit efficiency and "trailed out then reached T2" share |
| 16 | Notifier restricted to the owner; no shared output; legal check on Liquide content and Kite terms | RA/IA regulations apply to recommendations given to others | [S12][S13][S16] | n/a — professional/legal check |

---

## 14. Metrics the system must report every trading day

All for MIA ideas (notified, and all), reference alerts, and personal trades separately; 1 lot; after costs; with
the config version. "—" when not measurable, never 0.

**Outcome**
1. Ideas generated / entered / labelled / unlabelled (with reason).
2. T1-before-stop rate, with n, the **no-skill baseline** for the levels used, and the **break-even rate after costs**.
3. Expectancy per trade in R and ₹, with a session-clustered confidence interval; cumulative since inception.
4. Profit factor; average win ÷ average loss; win and loss counts; largest win and loss in R.
5. Net ₹ for the day; equity curve; **max drawdown** (₹, R, days) and current drawdown; longest losing streak.
6. Median MAE and MFE in R (winners and losers separately); exit efficiency (realised R ÷ MFE R).
7. Time to T1, time in trade, share of trades carried overnight.
8. Outcome mix: target / rule stop / limit exit / trailing / time / expiry / manual; failure-reason counts (§11).

**Cost and execution**
9. Costs per trade in ₹ and R (charges, slippage separately); cost as % of gross.
10. Spread % at entry (median, 90th pct); slippage of actual entry vs idea price (personal trades).
11. Entry fill rate (ideas whose entry level traded before expiry); late/expired activations.

**Risk discipline**
12. Per-trade risk vs limit: count and list of oversize trades, oversize ratio; limit exits and what price did next.
13. Daily loss used vs limit; trades taken vs limit; trades inside the cooldown; consecutive losses; week- and
    month-to-date loss vs brakes.
14. Overrides: count, reasons, and their outcomes.

**Breakdowns** (same headline numbers by)
15. Family; CE vs PE; regime cell and alignment; time-of-day bucket; DTE bucket; moneyness; index vs stock; event
    vs non-event day; trade number of the day.

**Gates and model health**
16. Risk-gate verdict counts with the failing check (store the verdict at event time — today it cannot be rebuilt,
    REPORT § Risk gate); backtest-gate verdict counts by reason.
17. Would-have outcomes of BLOCKed / HELD ideas (does the gate remove losers? — the T-198 question).
18. Modelled vs real-option P&L on the same trades (model error); IV proxy error.
19. Certified cells: trailing-50-trade expectancy vs backtest CI (decay); sample size per cell; trial-ledger count.
20. Selection model calibration (Brier, reliability) when in use.

**Alerts and data**
21. Interrupt-tier alerts sent; alerts acted on; median alert-to-action time.
22. Data quality: stale-quote minutes, missing VIX/ban-list/catalogue periods, unlabelled trades, batch failures.

---

## 15. Sources

**Regulators, exchanges, brokers** (read 5 Oct 2026; "summary" = read through a search summary of the page, primary
PDF not opened)

- [S1] SEBI press release, 23 Sep 2024, updated study FY22–FY24 — https://www.sebi.gov.in/media-and-notifications/press-releases/sep-2024/updated-sebi-study-reveals-93-of-individual-traders-incurred-losses-in-equity-fando-between-fy22-and-fy24-aggregate-losses-exceed-1-8-lakh-crores-over-three-years_86906.html — supports 93 %, ≈ ₹2 lakh, ₹1.8 lakh crore, 1 % above ₹1 lakh, ₹26,000 costs, prop/FPI profits (summary; figures cross-checked in Business Standard, Taxmann).
- [S2] SEBI FY25 study, 7 Jul 2025 — Business Standard https://www.business-standard.com/amp/markets/news/net-losses-of-traders-in-fo-widens-in-fy25-sebi-study-125070701221_1.html ; Moneylife https://moneylife.in/article/91-percentage-of-retail-traders-lost-money-in-derivatives-losses-in-fo-surged-41-percentage-to-rs105-lakh-crore-in-fy25-sebi-study/77613.html — 91 %, ₹1,05,603 crore, ₹1.1 lakh per person, weekly index options (secondary; SEBI PDF not opened).
- [S3] SEBI press release, Jul 2024, intraday cash study — https://www.sebi.gov.in/media-and-notifications/press-releases/jul-2024/sebi-study-finds-that-7-out-of-10-individual-intraday-traders-in-equity-cash-segment-make-losses_84948.html — 71 % lost, 80 % for > 500 trades, loss-makers trade more (summary).
- [S4] SEBI consultation paper on index derivatives, 30 Jul 2024 — Business Standard https://www.business-standard.com/amp/markets/capital-market-news/sebi-proposes-crackdown-on-speculative-index-derivatives-trading-124073100452_1.html — holding period < 30 min, 40 % of expiry turnover in last hour, 85 % lost (secondary).
- [S5] SEBI circular 1 Oct 2024, explained by Zerodha — https://zerodha.com/z-connect/business-updates/sebis-new-rules-for-index-derivatives-heres-whats-changing — one weekly per exchange from 20 Nov 2024, ₹15–20 lakh contract, upfront premium, 2 % ELM (summary).
- [S6] Expiry day to Tuesday from 1 Sep 2025 — https://www.hdfcsec.com/blog/details/revision-of-nse-bse-expiry-day-of-derivatives-contracts (summary; NSE circular not opened).
- [S7] Index lot sizes from Jan 2026 — https://zerodha.com/marketintel/bulletin/429705/revision-in-lot-size-of-index-derivative-contracts-from-december-30-2025 ; https://hdfcsky.com/news/nse-revises-market-lot-sizes-for-major-index-derivatives-effective-january-2026 (summary).
- [S8] Budget 2026 STT — https://www.outlookmoney.com/invest/stt-hike-from-april-1-2026-budget-what-it-means-for-futures-and-options-traders ; https://elplaw.in/wp-content/uploads/2026/02/Budget-Buzz-Capital-Markets-Increase-in-STT-in-FO-Segment.pdf — futures 0.02 → 0.05 %, options 0.10 → 0.15 %, exercise 0.125 → 0.15 %, from 1 Apr 2026 (summary; Finance Act not opened).
- [S9] Zerodha charges — https://zerodha.com/charges/ — page fetched 5 Oct 2026; all rates in section 9.
- [S10] SEBI circular 29 May 2025 (FutEq OI, MWPL, ban-period rule) — https://www.business-standard.com/amp/markets/news/sebi-fo-revamp-new-oi-metric-position-limits-july-december-rollout-125052901798_1.html ; https://zerodha.com/z-connect/kite/a-short-brief-on-the-new-sebi-measures-for-the-fo-space ; https://www.5paisa.com/blog/sebis-fo-ban-rules-put-delta-based-trading-restrictions-under-the-spotlight (summary).
- [S11] SEBI circular 4 Feb 2025, retail algo — https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html (summary). [S11b] Implementation from 1 Apr 2026 (10 OPS, static IP, tagging) — https://fyers.in/notice-board/new-sebi-framework-for-retail-algo-trading-from-april-01-2026/ ; https://community.upstox.com/t/important-new-sebi-exchange-mandates-for-api-trading-effective-1st-april-2026/14822 (summary).
- [S12] SEBI investor page on research analysts — https://investor.sebi.gov.in/research_analyst.html . [S12b] IA Regulations 2013 text — https://icmai.in/upload/pd/SEBI-IA-Regulations-2013.pdf (summary; my reading of the personal-use boundary is not legal advice).
- [S13] Finfluencer circular 29 Jan 2025 — https://www.legal500.com/developments/thought-leadership/securities-law-update-sebi-imposes-restrictions-on-intermediaries-and-finfluencers/ (summary).
- [S14] RA/IA amendments Dec 2024 incl. AI responsibility — https://www.azbpartners.com/bank/overhaul-of-the-regulatory-framework-for-investment-advisers-and-research-analysts/ (summary).
- [S15] PaRRVA — https://www.business-standard.com/amp/markets/news/sebi-launches-return-verification-framework-parrva-to-curb-fake-performance-claims-125120800842_1.html (summary).
- [S16] Liquide — https://liquide.life/ — SEBI RA INH000009816; "70 % hit rate" claim (summary of the site).
- [S17] Zerodha: market orders blocked on stock options — https://support.zerodha.com/category/trading-and-markets/trading-faqs/articles/market-orders-monthly-options ; SL-M discontinued for options 27 Sep 2021 — https://zerodha.com/marketintel/bulletin/305785/stop-loss-market-sl-m-orders-blocked-for-index-options ; SL-limit as substitute — https://support.zerodha.com/category/trading-and-markets/charts-and-orders/order/articles/how-to-use-sl-l-order-like-a-sl-m-order (summary).
- [S18] Zerodha physical-settlement policy — https://support.zerodha.com/category/trading-and-markets/margin-leverage-and-product-and-order-types/articles/policy-on-physical-settlement — page fetched 5 Oct 2026 (margin schedule, fresh long OTM blocked Monday/Tuesday, exercise STT).
- [S19] Zerodha on overtrading / Kill Switch — https://www.businesstoday.in/amp/markets/stocks/story/zerodhas-nithin-kamath-says-biggest-reason-active-traders-lose-money-is-overtrading-368316-2023-01-31 ; "< 1 % beat FD" — https://officechai.com/stories/less-than-1-of-stock-traders-make-more-returns-than-an-fd-over-a-3-year-period-zerodha-ceo/ (secondary).
- [S20] Zerodha Varsity, position sizing — https://zerodha.com/varsity/chapter/position-sizing-for-active-trader/ — page fetched; gives principles and refers to Van Tharp, no fixed % rule in this chapter.
- [S21] SEBI considering weekly-expiry changes — https://www.outlookmoney.com/news/sebi-to-float-consultation-paper-on-endin-futures-and-options-weekly-expiry-soon-tuhin-kanta-pandey (secondary; outcome UNVERIFIED).
- [S22] SEBI interim order, Jane Street, 3 Jul 2025 — https://blogs.law.ox.ac.uk/oblb/blog-post/2025/07/jane-street-and-expiry-day-trap-unpacking-sebis-crackdown-algorithmic (secondary; allegations, contested).
- [S23] Stock-derivative lot sizing ₹5–10 lakh (2015) — https://www.business-standard.com/article/pti-stories/sebi-raises-equity-derivative-lot-size-to-rs-5-lakh-115071300904_1.html (current band UNVERIFIED).
- [S24] NSE transaction charges from 1 Oct 2024 — https://zerodha.com/marketintel/bulletin/391488/revision-in-transactions-charges-from-1st-october-2024 (summary).
- [S25] India VIX methodology — https://www.nseindia.com/products-services/indices-indiavix-index (not opened; listed for reference).
- [S26] Indian option spreads, illiquid strikes — https://onetradejournal.com/glossary/bid-ask-spread ; https://premium.capitalmind.in/2015/12/optionalysis-the-stock-option-liquidity-matrix-and-the-rules-of-trading-an-illiquid-market/ (weak secondary; replace with MIA's measured spreads).

**Research**

- [R1] Barber, Lee, Liu & Odean, day-trading skill, Taiwan — https://faculty.haas.berkeley.edu/odean/papers/day%20traders/Day%20Trading%20Skill%20110523.pdf (summary).
- [R2] Chague, De-Losso & Giovannetti, "Day Trading for a Living?" — https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3423101 (summary).
- [R3] Coval & Shumway (2001), "Expected Option Returns", J. Finance 56(3) — https://deepblue.lib.umich.edu/items/455dbe73-b56b-44f3-841f-c7751deffc7a (abstract).
- [R4] Carr & Wu (2009), "Variance Risk Premiums", RFS 22(3) — https://engineering.nyu.edu/sites/default/files/2019-01/CarrReviewofFinStudiesMarch2009-a.pdf (summary). [R4b] "Dynamics of variance risk premium: Evidence from India" — https://ideas.repec.org/a/eee/reveco/v70y2020icp321-334.html (abstract).
- [R5] de Silva, Smith & So, "Losing is Optional", Review of Finance 2025 — https://www.gsb.stanford.edu/faculty-research/publications/losing-optional-retail-option-trading-expected-announcement (abstract).
- [R6] Beckmeyer, Branger & Gayda, retail 0DTE — summary at https://www.cxoadvisory.com/individual-investing/retail-0dte-option-trader-performance (secondary).
- [R7] Bryzgalova, Pavlova & Sikorskaya, J. Finance 78(6), 2023 — citation confirmed, findings UNVERIFIED.
- [R8] Kaminski & Lo (2014), "When do stop-loss rules stop losses?", J. Financial Markets 18 — https://dspace.mit.edu/handle/1721.1/114876 (abstract).
- [R9] Han, Zhou & Zhu, "Taming Momentum Crashes" — summary at https://quantpedia.com/three-methods-to-fix-momentum-crashes/ (secondary).
- [R10] Zarattini, Barbon & Aziz (2024) — https://papers.ssrn.com/abstract=4729284 ; [R10b] Zarattini & Aziz, "Can Day Trading Really Be Profitable?" — https://papers.ssrn.com/abstract=4416622 ; [R10c] VWAP paper — https://concretumgroup.com/volume-weighted-average-price-vwap-the-holy-grail-for-day-trading-systems/ ; [R10d] index replication, net ≈ zero — https://www.mql5.com/en/blogs/post/776235 (working papers and a practitioner blog; summaries).
- [R11] Marshall, Cahan & Cahan (2008), intraday technical analysis, SPY — summary via CXO Advisory https://www.cxoadvisory.com/?p=1805 (secondary; exact page UNVERIFIED). [R11c] Indian RSI/MACD/Supertrend studies — https://ideas.repec.org/a/icf/icfjaf/v20y2014i1p76-91.html ; https://arxiv.org/pdf/2405.14262 (abstract level; quality mixed).
- [R12] Park & Irwin (2007), J. Economic Surveys 21(4) — https://ideas.repec.org/a/bla/jecsur/v21y2007i4p786-826.html (abstract).
- [R13] Bailey & López de Prado, Deflated Sharpe Ratio — https://papers.ssrn.com/abstract=2460551 ; Probability of Backtest Overfitting — https://papers.ssrn.com/abstract=2326253 (abstracts).
- [R14] Harvey, Liu & Zhu (2016), RFS — https://zendy.io/pdf-viewer/10.1093/rfs/hhv059 (summary).
- [R15] Indian intraday volatility pattern — https://mpra.ub.uni-muenchen.de/89689/ ; https://iima.ac.in/sites/default/files/rnpfiles/19191060542012-11-03.pdf (summaries).
- [R16] Alert override / fatigue in clinical decision support — https://pmc.ncbi.nlm.nih.gov/articles/PMC5387195/ ; https://psnet.ahrq.gov/issue/effects-workload-work-complexity-and-repeated-alerts-alert-fatigue-clinical-decision-support (summaries; analogy from another domain).
- [R17] Elder's 2 % and 6 % rules — https://www.incrediblecharts.com/trading/6_percent_rule.php (secondary).
- [R18] R-multiple / expectancy framework — https://www.luxalgo.com/library/concept/r-multiple-framework.md (secondary summary of Tharp).
- [R19] Journal fields — https://www.tradezella.com/blog/what-to-write-in-trading-journal (vendor; practitioner).
- [R20] Scaling out — https://www.luxalgo.com/library/concept/scaling-out/ (secondary).
- [R21] Budget / RBI day behaviour — https://www.share.market/buzz/press/budget-day-derivatives-strategy-industry-quote/ ; https://onetradejournal.com/glossary/iv-crush (broker / practitioner commentary).

**Books** (not re-fetched; page references UNVERIFIED)

- [B1] Van K. Tharp, *Trade Your Way to Financial Freedom*; *Definitive Guide to Position Sizing*.
- [B2] Alexander Elder, *Come Into My Trading Room*; *The New Trading for a Living*.
- [B3] Robert Carver, *Systematic Trading*.
- [B4] Marcos López de Prado, *Advances in Financial Machine Learning*.
- [B5] David Aronson, *Evidence-Based Technical Analysis*. Ernest Chan, *Algorithmic Trading* (backtest pitfalls).
- [B6] Sheldon Natenberg, *Option Volatility and Pricing*; Zerodha Varsity options modules.
- [B7] Jack Schwager, *Market Wizards* series.

## 16. Limits of this review

- No trader or adviser was interviewed; "practitioner" means published books, broker education and desk convention.
- Several primary documents (SEBI study PDFs, NSE circulars, the Finance Act) were read through reputable summaries,
  not opened; the marked ones should be opened before a number is quoted outside this repo.
- The session study contains counts only; nothing here uses the user's P&L, and section 2 cannot judge the limits
  without the account size.
- The derived arithmetic assumes driftless prices and linear premium response for small moves; real options are
  convex and decay, which moves the baselines by a few points, not the conclusions.
- Regulation in section 12 is a summary for engineering decisions, not legal advice.
