# Expert opinion: D-19 (underlying-first vs premium-only) and D-22 (minimum days to expiry)

Panel: index-options trader, derivatives quant and risk manager (Claude agents), 9 Oct 2026, after the close. This was
a read-only review: the only file written is this one, and nothing was committed. Requested by the user ("get an expert
opinion on all these questions as they are market related"). Inputs: `CLAUDE.md`, `docs/DECISIONS.md`, `docs/BOARD.md`
rows D-19, D-22, T-591 and T-294, `A-signals-and-ideas.md` and `T-591-banknifty.md` (this folder), `05-trading-domain.md`
sections 1, 7, 8 and 13, and the code named below.

Rules followed (D-004): market facts come from primary sources (SEBI, NSE, NSE Clearing) or recognised education and
practitioner sources, each with a URL and an access date. Numbers marked *(derived)* are arithmetic from a cited formula.
Every threshold not given by a source is marked **to calibrate by backtest**. Nothing here is investment advice: it is a
method recommendation for a decision-support system that runs in SHADOW mode and never places orders.

---

## 0. Answers in brief

| | Recommendation | Fallback | What would change our mind |
|---|---|---|---|
| **D-19** | **Judge the signal on the underlying first, then map it to the CE/PE.** The option stays the trade vehicle, and the premium P&L in net rupees stays the money truth (5 Oct accuracy decision). Report three numbers per family: underlying outcome, MODELLED premium outcome and REAL_OPTION premium outcome. The gaps between them are the vehicle drag. A family is only tuned on the vehicle side after its underlying signal beats the no-skill baseline on the hold-out. | Keep premium-only judging, but add the underlying outcome to every labelled trade and every card as a diagnostic column, plus an explicit "underlying reached T1, premium did not" state. | If REAL_OPTION shows that the premium tracks the underlying-equivalent level closely, with drag small and stable after T-557's re-pricing, underlying-first adds little and premium-only is enough. If the underlying signal beats its baseline but no premium mapping (any DTE or strike) is net positive, the problem is the vehicle, and D-19 option (b) or (c) (vehicle by cost, or cash) should come back to the user. |
| **D-22** | **Count the floor in trading sessions to expiry, not calendar days. Default for index options: at least 3 trading sessions (= `horizon_sessions` + 1) until measured. Test 2 / 3 / 5 sessions.** Stock options: no new ideas from E-4, i.e. at least 5 trading sessions to expiry, and roll to the next month. | Leave the index floor at today's value, but show "expiry in N sessions" on every index card and flag entries whose 2-session labelling horizon reaches the session before expiry or expiry day itself. | If the paired replay (§2.5) shows, on the hold-out, net expectancy per lot at a 2-session floor that is not worse than at 3, with n ≥ 30 per arm, and measured spreads on next-week contracts that are not wider. Or if the user narrows the product to intraday-only exits (D-001 allows carry today), which removes most of the overnight theta at 2 sessions. |

**Key finding for D-22 (from the code):** the current floor is in **calendar** days (`staged.choose_staged_contract`,
`mia/orchestrator/ideas/staged.py:178`, `(c.expiry - session).days >= minimum`). For a Tuesday weekly the only calendar
distances that occur are 6 (Wed), 5 (Thu), 4 (Fri), 1 (Mon) and 0 (Tue). So calendar floors of 2, 3 and 4 all behave the
same way: only Monday and Tuesday roll to the next weekly. **"Default 3" written as calendar days would change nothing.**
Measured in trading sessions to expiry (expiry day counted, entry day not), Wed = 4, Thu = 3, Fri = 2, Mon = 1, Tue = 0:

| Floor in trading sessions | Same as calendar floor (normal Tuesday week) | Weekdays that roll to the next weekly |
|---|---|---|
| 2 (today's behaviour) | 2, 3 or 4 | Mon, Tue |
| **3 (proposed default)** | 5 | **Fri**, Mon, Tue |
| 4 | 6 | Thu, Fri, Mon, Tue |
| 5 | 7 | every day (always the next weekly) |

Holiday weeks shift these values. 20 Oct 2026 is an NSE holiday (`config/market_calendar.json`), so the Kite list shows a
**Monday 19 Oct** NIFTY expiry. That is why the floor must be computed on the exchange calendar
(`orchestrator/option_guide.trading_days_between` and `market_schedule` already exist).

**Key finding for the E-4 rule:** the staged stock floor `staged.min_days_to_expiry: 6` (`mia/config/ideas.yaml:85`)
**allows entries on E-4.** Wednesday to the last Tuesday is 6 calendar days, and that Wednesday is E-4, the first day of
NSE Clearing delivery margins (§2.2). The intraday-option family's 7 (`ideas.yaml:50`) excludes E-4 in a normal week but
not in every holiday week.

---

## 1. D-19: measure the signal on the underlying first, or on the premium only?

### 1.1 What the evidence in the repo already shows

- 9 Oct: 5 of 52 option ideas saw the underlying reach the T1 underlying level while the premium never reached T1
  (HDFCLIFE, ADANIPORTS, HINDPETRO, FORTIS, KOTAKBANK). 1 idea went the other way (ANANDRATHI)
  (`A-signals-and-ideas.md` F6, §2.2). The mechanism is known: the premium targets are priced once at IDEA time, with
  the IDEA's IV and time to expiry, and never re-priced at activation (HDFCLIFE: IDEA 09:45, activation 14:46).
- The premium targets *are* underlying levels in disguise. `target_atr: [0.28, 0.52, 0.76]` and `stop_atr: 0.44` are
  underlying moves priced into premium with Black-Scholes at entry IV (`ideas.yaml:93-94`). The MODELLED backtest layer
  documents the same thing: a modelled T1 or stop touch is the underlying-equivalent level being reached
  (`replay_lab/backtest/engine.py` docstring).
- The no-skill baseline is defined on the underlying. A driftless walk hits +0.28 ATR before -0.44 ATR about 61 % of the
  time *(derived, `05-trading-domain.md` fact 3)*. The backtest T1 rate of about 52-55 % with these levels sits below it.
  That comparison is only valid on the underlying. The premium adds theta, IV and spread on top.
- Expired contracts have no Kite candles, so REAL_OPTION covers only recent live contracts. BANKNIFTY has n = 0 and NIFTY
  n = 2 in the staged REAL_OPTION layer (`T-591-banknifty.md` §3). Index 1-minute and 5-minute bars go back years.

### 1.2 Trade-offs

| | Underlying first, then map to CE/PE | Premium only (today) |
|---|---|---|
| What it measures | Directional skill of the rule: did price do what the setup claimed, within the horizon? | Whether the trade as carded made money: skill, theta, IV, spread and pricing errors mixed together |
| History available | Years of index and stock bars; no expired-contract gap | REAL_OPTION: about 100 days of live contracts (`backtest.yaml` options `days: 100`); otherwise MODELLED (model error) |
| Comparable across DTE and strike | Yes. One signal can be mapped to any contract, which is what D-22 needs (§2.5) | No. Every DTE or strike change changes the measured "signal" |
| Theta near expiry | Separated out. Theta shows up as the gap between the underlying and premium outcomes | Hidden inside the hit rate. A flat underlying can stop out a 2-DTE premium with no signal failure |
| IV change (vega) | Separated out (MODELLED vs REAL_OPTION gap) | Hidden. Varsity's vega chapter makes the point that a buyer can be right on direction and still lose when IV falls (cited in `A-signals-and-ideas.md` §3.1) |
| Spread and fills | Must be added back explicitly, or the signal looks better than the trade | Included, if the data is real |
| What the user sees and trades | A level on the index or stock, not the option price | The option price they actually trade |
| Risk of misuse | "Signal good, trade bad" can be shown as a success. Guard: never show an underlying hit rate without the net-rupee premium figure next to it | "Trade bad" gets blamed on the signal, and good signals get dropped because of a vehicle problem |

Practitioner method supports the split. Zerodha Varsity's strike-selection chapter starts from the expected move in the
underlying and the time it should take, then picks the strike and expiry. Fast moves suit further-OTM strikes; slower
moves suit near-the-money strikes or more time
(https://zerodha.com/varsity/chapter/re-introducing-call-put-options/, accessed 9 Oct 2026). Natenberg's *Option
Volatility and Pricing* (McGraw-Hill, 2nd ed. 2014) builds directional option trades the same way: a view on the
underlying, then a contract whose delta, theta and vega fit it (book, not re-read for this review; no page cited).
The structural cost of the vehicle is documented in research: long options carry negative expected returns before any
signal (Coval & Shumway 2001, J. Finance 56(3); variance risk premium, Carr & Wu 2009, RFS 22(3); India: Rev. Econ.
Finance 70 (2020); all cited in `05-trading-domain.md` [R3][R4][R4b]). So the signal has to earn enough on the underlying
to pay theta, the volatility premium and the spread. That can only be checked if the underlying result is measured on
its own.

### 1.3 Recommendation (D-19)

1. **Signal judgement = underlying.** For every staged and intraday option candidate, label the underlying path:
   - entry = the spot at activation;
   - stop = the underlying invalidation;
   - T1 = the underlying T1 level;
   - stop-first on ambiguous bars (T-053);
   - the same horizon as the premium label (`validation.yaml` `horizon_sessions: 2`).

   Report the T1-before-stop rate against its own no-skill baseline (computed per trade from its distances by
   `replay_lab/baseline.py`) with n and an interval, plus expectancy in R.
2. **Trade judgement = premium, net rupees.** Unchanged from the 5 Oct decision: T1 before the stop, always with net
   rupees after `costs.yaml`.
3. **Vehicle drag = the difference.** U → MODELLED is the theta and convexity drag (constant IV). MODELLED → REAL_OPTION
   is IV change plus spread and fills. Count the mismatch classes: underlying hit with premium miss, and the reverse.
4. **Gate order.** A family whose underlying signal does not beat its baseline on the hold-out stays held. No DTE,
   strike or exit tuning can rescue it. The certification thresholds are D-16 and stay **to calibrate**.
5. **On the card (when built, not part of this decision):** show the underlying level next to each premium target, and
   use the T-557 re-pricing at activation. Variant A2 ("re-price at activation + theta") already exists in
   `replay_lab/tools/target_exit_study.py`.

### 1.4 What the repo can measure, and the exact experiment (D-19)

| Step | Tool (exists / needs a ticket) | Command or change |
|---|---|---|
| 1. Candidates | Exists: `target_exit_study extract` (live staged engine over the backtest cache; IDEA-time levels, activation spot, ATR, premium path) | `python -m replay_lab.tools.target_exit_study extract --layer modelled --symbols NIFTY BANKNIFTY --since 2024-11-20 --out cand_idx_model.jsonl.gz --workers 4` and `... --layer real --out cand_real.jsonl.gz` |
| 2. Underlying path | **Needs a small ticket.** `Candidate` stores only the premium path. Add the underlying 1-minute bars from activation to the horizon end, plus `underlying_invalidation` and the underlying target levels | `replay_lab/tools/target_exit_study.py` (`Candidate`, `candidates_from_ideas`); test: a candidate round-trips with its underlying path |
| 3. Underlying label | **Same ticket.** A `U0` evaluator on the same candidates: the `outcomes.label_option_trade` logic applied to underlying levels, with cost proxy = NIFTY futures costs (`costs.yaml`) for indices and cash intraday for stocks | `python -m replay_lab.tools.target_exit_study evaluate cand_idx_model.jsonl.gz cand_real.jsonl.gz --json d19.json` with a new `U0 underlying` row next to `B0 baseline` |
| 4. Baseline | Exists: `replay_lab/baseline.py` (T-293: n, no-skill baseline, bootstrap interval, `min_n` 30) | Called by the evaluator per trade |
| 5. Split | Exists: `replay_lab/splits.py` + `validation.yaml` (latest 25 % hold-out; calibration sessions 29 Sep-1 Oct never in the hold-out) | Fixed before any result is read |
| 6. Live underlying-stop variant | Exists: `exit_experiments.py` variant `exits.underlying_invalidation` | `python -m replay_lab.tools.exit_experiments --sessions <dev sessions> --variants <underlying_invalidation variant> --json d19_exit.json` |

Output: one table per family × side × layer. Columns: n, underlying T1 rate (and baseline), MODELLED T1 rate, REAL T1
rate, net ₹ per lot, net R, and mismatch counts (U-hit/P-miss, P-hit/U-miss). Development and hold-out are reported
separately.

**Parameters:** the cost proxy for the underlying label, the decision margin over baseline and the minimum n per cell
are all **to calibrate by backtest** (D-16 pending). `min_n` 30 and the 25 % hold-out are existing repo settings, not
new values.

---

## 2. D-22: minimum days to expiry for index options, and the stock-option E-4 rule

### 2.1 Contract facts (primary sources, accessed 9 Oct 2026)

| Fact | Source |
|---|---|
| Each exchange may offer weekly expiry on only one benchmark index, from 20 Nov 2024 | SEBI circular **SEBI/HO/MRD/TPD-1/P/CIR/2024/132**, 1 Oct 2024, para 5.5.2-5.5.3. PDF read in full: https://www.sebi.gov.in/sebi_data/attachdocs/oct-2024/1727786261636.pdf |
| NSE keeps weeklies only on NIFTY 50. The last BANKNIFTY weekly expired on 13 Nov 2024 | NSE/FAOP/64506, 10 Oct 2024, https://nsearchives.nseindia.com/content/circulars/FAOP64506.pdf (verified in `T-591-banknifty.md`) |
| **BANKNIFTY: monthly and quarterly only**, expiring on the last Tuesday (from 1 Sep 2025), or the previous trading day when that Tuesday is a holiday | NSE/FAOP/68747, 25 Jun 2025, https://nsearchives.nseindia.com/content/circulars/FAOP68747.pdf. Live Kite list 9 Oct 2026: BANKNIFTY 27 Oct, 23 Nov (Mon; 24 Nov is a holiday), 29 Dec …; NIFTY 13 Oct, 19 Oct (Mon; 20 Oct is a holiday), 27 Oct … (`T-591-banknifty.md` §1) |
| Lot sizes NIFTY 65, BANKNIFTY 30; index contract value ₹15-20 lakh on the day of review (new contracts after 20 Nov 2024) | SEBI circular para 5.4; Kite NFO list via Insight :8004 (`T-591-banknifty.md`) |

### 2.2 Expiry-day and Oct 2024 framework rules: what each one means for a buyer

From the SEBI circular above (para 7 effective-date table):

| Measure (para) | Effective | Applies to | Effect on intraday option **buying** |
|---|---|---|---|
| Upfront collection of option premium from buyers (5.1) | 1 Feb 2025 | Buyers | The whole premium per lot is paid up front, with no intraday leverage. A next-week contract costs more per lot than a 2-session one, which matters for the R-100 capital cap (15 % of ₹3 lakh = ₹45,000) |
| Calendar-spread benefit removed on expiry day for the expiring leg (5.2) | 1 Feb 2025 | Spread positions | None for a single long option |
| Intraday monitoring of index position limits, at least 4 snapshots (5.3) | 1 Apr 2025 | Large positions | None at one or a few lots. A later SEBI circular of 1 Sep 2025 added intraday FutEq limits (₹5,000 cr net per entity) from 1 Oct 2025 (secondary report, circular not opened: https://www.scconline.com/blog/post/2025/09/03/sebi-equity-derivatives-intraday-limits-2025/). Not relevant to retail size |
| Contract size ₹15-20 lakh (5.4) | 20 Nov 2024 | All | Sets the lots above |
| One weekly benchmark per exchange (5.5) | 20 Nov 2024 | Product set | NIFTY is the only NSE weekly. SEBI's reason (5.5.1): expiry-day index options trading is largely speculative, with holding periods in minutes and higher index volatility through the day |
| **Additional 2 % ELM on short options on expiry day** (5.6) | 20 Nov 2024 | **Sellers** (open shorts at the start of the day and shorts opened that day in the expiring contract) | No margin on a long option. Any indirect effect on expiry-day liquidity or IV from dearer writing is a **hypothesis to measure** (snapshots §2.5), not a fact |

Expiry-day behaviour is the least reliable tape for a breakout rule. SEBI's own reasoning (5.5.1), the 0DTE retail-loss
evidence from the US (Beckmeyer, Branger & Gayda, "Retail Traders Love 0DTE Options… But Should They?", SSRN 4404704,
https://ssrn.com/abstract=4404704, abstract accessed 9 Oct 2026), and SEBI's interim order on BANKNIFTY expiry days
(`05-trading-domain.md` [S22], allegations, contested) all point the same way. The repo already never buys the
expiring series on its own expiry day (`index_min_days_to_expiry: 2`), and `risk.yaml` `min_days_to_expiry: 1` blocks
fresh entries on expiry day at the gate. The open question is the day before expiry and the carry into it.

**Stock options (physical settlement):**
- NSE Clearing levies **delivery margins on potential in-the-money long option positions from four trading days before
  expiry (E-4, end of day)**, collected in steps (20 % → 40 % → 60 % → … of the delivery margin from E-4 to E-1). Source:
  NSE Clearing circular 109/2018, 4 Sep 2018, modifying 67/2018 (reproduced by a member broker,
  https://m.phillipcapital.in/uploads/pdf/regulatory/Delivery%20margins%20for%20Physical%20Settlement%20in%20Equity%20Derivatives.pdf;
  the NSE PDF could not be retrieved on 9 Oct 2026, so the original is still to be re-opened).
- Zerodha's policy for the Tuesday-expiry calendar: E-4 is Wednesday (10 % of VaR + ELM + adhoc), E-3 Thursday (25 %),
  E-2 Friday (45 %), E-1 Monday (25 % of contract value), expiry Tuesday (50 % for long ITM, 25 % for long OTM within the
  band). Fresh long OTM positions in current-month stock options are blocked on Monday and Tuesday of expiry week
  (https://support.zerodha.com/category/trading-and-markets/margin-leverage-and-product-and-order-types/articles/policy-on-physical-settlement,
  accessed 9 Oct 2026). That is broker policy, not an exchange rule, but it is the user's broker.

Since carry is allowed (D-001), a stock-option idea opened on or after E-4 and held overnight can attract delivery margin
as soon as it is near the money. In the worst case it carries a delivery obligation for the full contract value. That
is a risk out of all proportion to a 1-lot premium trade.

### 2.3 Theta, gamma and vega by DTE for a short-horizon buyer

Standard Black-Scholes approximations for an at-the-money option (Hull, *Options, Futures and Other Derivatives*,
chapter on the Greeks; book, page not cited). Premium ≈ 0.4 · S · σ · √T, so:

| Quantity | Scales with | 2 cal. days | 3 | 5 | 7 | Source / status |
|---|---|---|---|---|---|---|
| Time value lost per day, as a share of premium (flat underlying, constant IV) | 1 / (2T) | ≈ 25 % | ≈ 17 % | ≈ 10 % | ≈ 7 % | *(derived)*; matches `05-trading-domain.md` §8 |
| % premium change per unit underlying move (leverage) | 1 / √T | 1.0× | 0.82× | 0.63× | 0.53× | *(derived)*, relative to 2 days |
| Theta cost per unit of leverage gained | 1 / √T | worst | | | best | *(derived)*: short DTE pays only when the move comes quickly |
| ATM gamma | rises sharply near expiry; ITM and OTM gamma fall towards zero | | | | | Varsity, Greek Interactions §20.3, https://zerodha.com/varsity/chapter/greek-interactions/ (accessed 9 Oct 2026) |
| Decay pattern | accelerates in the final days of the series | | | | | Varsity, Theta, https://zerodha.com/varsity/chapter/theta/ (accessed 9 Oct 2026) |

How to read it:
- **Short DTE is a bet on speed.** On 9 Oct, the NIFTY 13 Oct 22400 CE (2 trading sessions left) went from 140.55 at
  09:30 to 255.55 at 14:15 (+82 %) on an index move of about 0.9 % (`A-signals-and-ideas.md` §1.1). That is the gamma
  benefit. The same contract would lose roughly a quarter of its time value over a flat day *(derived)*.
- **The engine's stop is a fixed underlying distance mapped to premium** (0.44 ATR, floor 12 % of premium). At short
  DTE, theta moves the premium toward that stop with no underlying move. So a flat or slow tape produces "theta stops":
  the premium hits its stop while the underlying never reached invalidation. That is the D-19 mismatch in reverse, and
  it is why D-19 and D-22 should be measured together (§2.5).
- **Carry turns intraday theta into overnight theta.** With `horizon_sessions: 2` and carry allowed, a Friday entry on
  the 2-session weekly is held through Monday, the session before expiry. On that day both gamma and decay are at their
  extreme, and the weekend sits in between. Whether weekend calendar time is actually priced out of the premium by
  Friday's close is an empirical question for the snapshots (no source checked here).
- **Liquidity and spreads by DTE:** no primary source gives NIFTY weekly spreads by DTE. Practitioner sources describe
  spreads widening away from the money and in less active series (`05-trading-domain.md` [S26], weak). This must be
  **measured**: the T-164 chain recorder stores bid/ask/IV per strike every minute (`insight_data/snapshots.py`), but
  **only for the nearest expiry** (`chain.py` picks `expiries[0]`). So the repo can measure the spread curve for DTE 0-4
  sessions of the current weekly. It cannot measure next-week contracts, which are what a floor of 3 or more would buy.
- **Vega:** at longer DTE the premium carries more vega, so a buyer is more exposed to an IV drop after entry (for
  example after an event). The MODELLED layer uses one constant realised-volatility proxy for every expiry
  (`backtest.yaml` `realised_vol_multiplier: 1.15`, UNCALIBRATED), so it **cannot** show term-structure or IV-change
  effects. Only REAL_OPTION and the snapshots can.

### 2.4 Recommendation (D-22)

1. **Change the unit, not only the number.** Express both floors as **trading sessions to expiry** on the exchange
   calendar (expiry day counted, entry day not), using the existing `trading_days_between` / `market_schedule`. Today's
   index value 2 (calendar) then becomes "2 sessions" with identical behaviour in normal weeks, so the unit change on its
   own changes no behaviour.
2. **Index default: 3 trading sessions until measured.** This is not an invented number. It is `horizon_sessions + 1`
   (`validation.yaml`): the smallest floor at which the whole 2-session labelling horizon ends at least one session
   before the session preceding expiry. That keeps the labelled trade off E-1 and expiry day, the sessions SEBI singles
   out as speculative (circular 5.5.1). In practice it moves **Friday** NIFTY entries to the next weekly. For
   BANKNIFTY (monthly) it affects only the Friday before the last-Tuesday expiry, plus holiday-shifted weeks. The
   backtest's median BANKNIFTY DTE at entry is 15 days, so the floor rarely binds there. Revisit if `horizon_sessions`
   changes.
3. **Test grid: 2 / 3 / 5 sessions** (5 = always the next weekly). Add 4 if the data allows. Every value is **to
   calibrate by backtest**.
4. **Stock options: no new ideas from E-4.** Require at least **5 trading sessions to expiry**; otherwise use the next
   month. Raise `staged.min_days_to_expiry` from its calendar 6 (which lets E-4 through) and replace the intraday
   family's calendar 7 with the same session rule. For carried stock-option ideas: a plan-exit notice before the E-4
   close (when built; a ticket, not part of this decision). The `options.exit_days_before_expiry: 2` setting
   (`ideas.yaml:54`) contradicts the E-4 margin start and should be aligned (ticket).
5. **One source of truth:** keep the existing consistency test `orchestrator/tests/test_dte_config_consistency.py`
   (gate floor ≤ generation floors) and extend it to the session unit.

### 2.5 What the repo can measure, and the exact experiment (D-22)

**Design: a paired-vehicle replay.** The same signals are mapped to the contract that each floor would pick. The arms
differ only on days where the floor binds, so the comparison is paired and is run on that affected subset only.

| Step | Tool (exists / needs a ticket) | Detail |
|---|---|---|
| 1. Floor as a parameter in sessions | **Ticket:** `staged.choose_staged_contract` (`staged.py:176-180`) and `options.choose_contract` compute sessions to expiry via the exchange calendar. Tests fail on the current calendar logic for a Friday-before-Tuesday case and for the 19 Oct holiday week | Unit test: Friday 9 Oct with floor 3 picks 19 Oct, with floor 2 picks 13 Oct |
| 2. Override per run | **Ticket:** `target_exit_study extract --set staged.index_min_days_to_expiry=N` (dotted overrides already exist in `exit_experiments.py` `BASELINE`) | One candidate file per arm: N ∈ {2, 3, 5} sessions |
| 3. MODELLED arm comparison | Exists (`target_exit_study evaluate`, B0 and A2 rows) | Isolates theta and gamma geometry only (constant IV). Long history: NIFTY n ≈ 276, BANKNIFTY n ≈ 252 MODELLED 1-minute trades since 20 Nov 2024 (`T-591-banknifty.md` §3), of which only the floor-binding subset differs |
| 4. REAL_OPTION arm comparison | Exists: the backtest fetch already stores the **nearest 2 expiries**, ±3 strikes, 100 days (`backtest.yaml` `options`). That covers the current and next weekly for recent sessions | Limit: ±3 strikes around the close at fetch time, so older sessions' ATM may be missing (report the coverage) |
| 5. Spread and IV by DTE | Exists for the nearest expiry: T-164 `chain_rows` (bid, ask, iv per minute). **Ticket:** record the second expiry as well, so next-week spreads are measured, not assumed | Median and 90th-percentile half-spread % of premium by sessions-to-expiry × time of day × moneyness; feed the measured half-spreads into net expectancy in place of the `costs.yaml` slippage fallback |
| 6. Underlying control | The D-19 `U0` label (§1.4) on the same candidates | The underlying outcome is identical across arms by construction, so any difference is pure vehicle |

Metrics per arm, development and hold-out separately (`splits.py`):
- n and T1-before-stop with an interval (`baseline.py`);
- net ₹ per lot and net R after costs, measured spreads included;
- max drawdown per lot;
- share of **theta stops** (premium stopped, underlying never at invalidation);
- minutes to T1, by weekday and by activation time.

Adoption follows the existing promotion rule (`validation.yaml` `promotion`): hold-out net expectancy not worse
(`min_expectancy_gain_rupees: 0`), drawdown not worse, fold win share ≥ 0.5, `development_trades` ≥ 30 and
`holdout_trades` ≥ 10 per arm. These are existing repo settings, themselves marked uncalibrated.

**Honest sample warning (risk manager):** the floor binds only on 1-2 weekdays per NIFTY week, and staged NIFTY ideas
are sparse. Expect tens of affected trades, not hundreds. On 20 labelled sessions the result will very likely be
inconclusive. That is why the panel sets the interim default from a principle (horizon + 1, avoiding E-1 and expiry
day) rather than waiting for data, and treats the replay as the test that can overturn it.

---

## 3. How the two decisions interact

D-22 cannot be judged cleanly without D-19. If the signal is measured on the premium, changing the floor changes both the
"signal" and the vehicle at once. With the underlying label as a control (D-19), the DTE arms differ only in vehicle
drag. The order of work is therefore: (1) the underlying path and `U0` label (D-19 step 2-3), (2) the session-based floor
plus override (D-22 steps 1-2), (3) one combined replay report. It fits inside the existing T-294 ("evidence for D-18,
D-19, D-22") and T-557 (re-pricing at activation) without new families or live changes.

Tickets this implies (for the lead to add to `docs/BOARD.md`; nothing was built here):
- **(a)** Underlying path + U0 label in `target_exit_study`.
- **(b)** Session-based DTE floor + `--set` override.
- **(c)** T-164 recorder: also store the second expiry.
- **(d)** Stock-option E-4 floor, the `exit_days_before_expiry` alignment and a carry notice.
- **(e)** Re-open NSE Clearing circular 109/2018 from the NSE archive to replace the broker reproduction.

Safety: all of the above is replay or observe-only. SHADOW mode, Orchestrator approval first and the observe-only signal
engine are unchanged, no gate is loosened, and AI plays no part in any of it.

---

## 4. Sources (accessed 9 Oct 2026 unless marked)

**Primary (regulator, exchange, clearing)**
- SEBI circular SEBI/HO/MRD/TPD-1/P/CIR/2024/132, 1 Oct 2024, "Measures to Strengthen Equity Index Derivatives Framework
  for Increased Investor Protection and Market Stability", paras 5.1-5.6 and 7. Full text read:
  https://www.sebi.gov.in/sebi_data/attachdocs/oct-2024/1727786261636.pdf ; page:
  https://www.sebi.gov.in/legal/circulars/oct-2024/measures-to-strengthen-equity-index-derivatives-framework-for-increased-investor-protection-and-market-stability_87208.html
- NSE/FAOP/64506, 10 Oct 2024, discontinuation of BANKNIFTY / MIDCPNIFTY / FINNIFTY weeklies:
  https://nsearchives.nseindia.com/content/circulars/FAOP64506.pdf (verified in `T-591-banknifty.md`)
- NSE/FAOP/68747, 25 Jun 2025, expiry day revised to Tuesday; BANKNIFTY monthly and quarterly on the last Tuesday:
  https://nsearchives.nseindia.com/content/circulars/FAOP68747.pdf (verified in `T-591-banknifty.md`)
- NSE Clearing circular 109/2018, 4 Sep 2018 (delivery margins from E-4 on potential ITM long options), as reproduced by
  PhillipCapital:
  https://m.phillipcapital.in/uploads/pdf/regulatory/Delivery%20margins%20for%20Physical%20Settlement%20in%20Equity%20Derivatives.pdf
  (the original is still to be re-opened)
- Kite NFO instrument list via Insight `/api/instruments/{NIFTY,BANKNIFTY}`, fetched 9 Oct 2026 15:58 IST (`T-591-banknifty.md`)
- `config/market_calendar.json` 2026 holidays (20 Oct, 24 Nov)

**Broker and education**
- Zerodha, Policy on physical settlement:
  https://support.zerodha.com/category/trading-and-markets/margin-leverage-and-product-and-order-types/articles/policy-on-physical-settlement
- Zerodha Varsity, Theta: https://zerodha.com/varsity/chapter/theta/
- Zerodha Varsity, Greek Interactions (§20.3 gamma vs time): https://zerodha.com/varsity/chapter/greek-interactions/
- Zerodha Varsity, strike selection by time to expiry: https://zerodha.com/varsity/chapter/re-introducing-call-put-options/
  (2015-era monthly-series study; directionally relevant, numbers not transferable to weeklies)
- Zerodha Varsity, Vega: https://zerodha.com/varsity/chapter/vega/ (cited via `A-signals-and-ideas.md`; HTTP 429 on re-fetch today)

**Books and research (not re-read for this review)**
- S. Natenberg, *Option Volatility and Pricing*, 2nd ed., McGraw-Hill 2014
- J. C. Hull, *Options, Futures and Other Derivatives* (chapter on the Greeks: ATM premium and theta approximations)
- Beckmeyer, Branger & Gayda (2023), SSRN 4404704: https://ssrn.com/abstract=4404704 (abstract)
- Coval & Shumway (2001); Carr & Wu (2009); India variance risk premium (2020): see `05-trading-domain.md` [R3][R4][R4b]

**Secondary (context only)**
- SEBI intraday index-option position limits, 1 Sep 2025 circular (report):
  https://www.scconline.com/blog/post/2025/09/03/sebi-equity-derivatives-intraday-limits-2025/

**Repo**
- `mia/orchestrator/ideas/staged.py:176-180`; `mia/config/ideas.yaml:50,54,85-86,93-94`; `mia/config/risk.yaml:38`
- `mia/config/backtest.yaml` (`options`, `modelled`); `mia/config/validation.yaml`
- `mia/replay_lab/backtest/engine.py`; `mia/replay_lab/tools/target_exit_study.py`; `mia/replay_lab/tools/exit_experiments.py`
- `mia/replay_lab/baseline.py`; `mia/insight_data/snapshots.py`; `mia/orchestrator/tests/test_dte_config_consistency.py`
