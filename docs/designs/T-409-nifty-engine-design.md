# T-409 design: the NIFTY decision engine (option stop/target, source rule, entry trigger, carry, validation)

Status: DESIGN (market-expert panel, 8 Oct 2026). No code or config was changed. The user approved "experts design it,
I approve" for the NIFTY decision engine (8 Oct 2026); the decisions this design needs are listed in section 9.

Panel roles (Claude, each role written separately, then reconciled):
- **Deriv**: NSE index-options practitioner (NIFTY weeklies, Kite, Zerodha products).
- **RM**: risk manager (R, sizing, gap risk, fail-closed behaviour).
- **Quant**: quantitative researcher (evidence, replay, multiple testing).

Rules applied: CLAUDE.md, docs/PROCESS.md and D-004. Every market rule or method below has a source in section 1. The
user's statements (account base, trade counts, "carry allowed") are information, not evidence. Anything without a primary
or reputable source is marked UNVERIFIED. Thresholds that no source fixes are marked UNCALIBRATED and must come from
replay data, never from a guessed number. D-006 holds: personal limits are advisory and never gates.

---

## 0. What the code does today (read 8 Oct 2026, working tree on `develop` at a932949 plus uncommitted edits)

| Fact | Where | Consequence |
|---|---|---|
| `NIFTY_ALERT_PATH_ENABLED = False`; the pipeline passes `option_stop=None`, `option_target_1=None` | `core/orchestrator/pipeline.py:35`, `:364-365` | `RiskEngine._index_plan_blocks` always adds `OPTION_STOP_UNAVAILABLE` and `OPTION_TARGET_UNAVAILABLE`, so the risk decision is never ALLOWED |
| `ForecastEngine.evaluate` only reaches `WATCH_CE/PE` and `ARMED`; nothing sets `ENTRY_TRIGGERED` | `core/orchestrator/forecast.py`; `engine._map_decision` | `ALERT_CE/PE` is unreachable (documented in T-362/T-370) |
| ARMED fires on the **current** close above `entry_trigger_level`; the 5-minute series is `closed_history`, so the close is a closed bar, but the trigger and the invalidation are fixed percentages (`level × 1.002`, `close × 0.995` when VWAP is None) and the chase limit is `× 1.003` | `forecast._build_watch_levels`, `evaluate` | Levels ignore volatility: 0.5 % is about 1 ATR on a quiet day and a fraction of it on an event day. Not sourced |
| **The "two independent providers" rule cannot pass.** `providers_agree` needs at least two different `independence_key`s. Anything whose upstream contains KITE/ZERODHA (including Insight, which is Kite-built) is keyed ZERODHA. The only other key is a real `FYERS` upstream, and the Insight services are now Kite-built (`docs/ARCHITECTURE.md` section 2) | `core/orchestrator/engine.py:99-131`; `providers.fetch_fyers_indices` | `provider_agreement` is False whenever only Kite is live. `RiskEngine` then adds `PROVIDER_DISAGREEMENT` with the text "Independent price providers disagree", which is **false**: nothing disagrees, there is only one source. `DecisionEngine.create_decision` also forces NO_TRADE on it. This is a second, independent cause of the T-409 symptom, beside the missing option plan. To confirm on the live machine: count decisions with `provider_agreement = true` since 1 Oct (expected 0) |
| Staged option ideas already alert NIFTY options end to end: ARMED lane for NIFTY 50 first (T-267), closed 1-minute and 5-minute bars (T-361), contract chooser (`choose_staged_contract`, index: nearest 100-strike on the ITM side, `index_min_days_to_expiry: 2`), premium levels (`staged_levels`), lifecycle with trailing (`exits.trailing`), early-exit warnings (`early_exit.yaml`, including `underlying_invalidation`), alert-quality gate (`risk_gate.py`), backtest gate (shadow), approval inbox, Tracker link | `core/orchestrator/ideas/service.py:639-`, `staged.py`, `lifecycle.py`, `config/ideas.yaml` | A second NIFTY entry engine would alert the **same instrument, same direction, often the same minute**: one bet counted twice (panel 8 Oct, Q4 "correlated alerts") |
| `staged_levels` hard-codes `0.065` as the rate and `time(15, 30)` as the expiry instant; `premium_levels` (opening-range options) reads `options.risk_free_rate` (0.052) and `market_schedule.option_expiry_at` | `staged.py:342-349`; `options.py:171-180` | Two pricing conventions in one product. RULES-VERIFICATION R-18 (rate 5.2089 %, RBI 9 Sep 2026) and R-14/XD-007 (expiry instant from the schedule) apply. Small for weeklies, but it is the same mistake T-377 fixed elsewhere |
| Both level methods annualise by **calendar** time (/365) and reprice at the **entry** instant | `staged.py:342`; `options.py:175` | Theta between entry and the stop being reached is ignored; T-400 asks for trading-time theta. See 2.4 |

---

## 1. Sources

How checked: **OPENED** = primary text read on the date; **SEARCH** = abstract/summary confirmed by a search on the date,
full text not opened; **REPO** = verified earlier in this repository on the date shown, not reopened today.

| Key | Source | URL | Checked | How | Used for |
|---|---|---|---|---|---|
| N1 | NSE/FAOP/74467 (29 May 2026), F&O trading modalities with CAS | https://nsearchives.nseindia.com/content/circulars/FAOP74467.zip | 6 Oct 2026 | REPO (OPENED in W4) | F&O continuous 09:15-15:40 from 3 Aug 2026 |
| N2 | NSE/CMTR/74466 (29 May 2026) + FAQ | https://nsearchives.nseindia.com/content/circulars/CMTR74466.zip | 6 Oct 2026 | REPO (OPENED) | CAS stocks continuous to 15:15, auction 15:15-15:35 |
| N3 | NSE/CMTR/73362 (18 Mar 2026), CAS SOP section 6.5 | https://nsearchives.nseindia.com/content/circulars/CMTR73362.pdf | 6 Oct 2026 | REPO (OPENED) | published index frozen 15:15-15:35 |
| N4 | NSE, NIFTY 50 F&O product page (contract style, expiry day, final settlement price = closing index value on the last trading day) | https://www.nseindia.com/static/products-services/equity-derivatives-nifty50 | 8 Oct 2026 | SEARCH (page timed out on fetch; the search summary also printed "physical settled", which contradicts N5 and the repo record: treat that word as a search artefact; settlement mode UNVERIFIED today, cash settlement REPO) | European style; weekly expiry Tuesday, previous trading day on a holiday; final settlement on the index close |
| N5 | NSE/FAOP/68747 (25 Jun 2025), expiry day rule | https://nsearchives.nseindia.com/content/circulars/FAOP68747.pdf | 7 Oct 2026 | REPO (RULES-VERIFICATION RV-006) | holiday expiry moves to the previous trading day |
| N6 | SEBI circular of 1 Oct 2024, "Measures to strengthen equity index derivatives framework" (relayed by Zerodha Z-Connect and Business Standard) | https://zerodha.com/z-connect/business-updates/sebis-new-rules-for-index-derivatives-heres-whats-changing ; https://www.business-standard.com/amp/markets/news/sebi-announces-six-key-changes-to-curb-speculation-in-derivatives-trading-124100101316_1.html | 8 Oct 2026 | SEARCH (secondary relays; SEBI PDF not opened) | one weekly benchmark index per exchange; extra 2 % ELM on short index options on expiry day (sellers only); no calendar-spread benefit on expiry day |
| N7 | RBI 91-day T-bill auction, 9 Sep 2026 (cut-off 5.2089 %) | https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=63554 | 7 Oct 2026 | REPO (T-377, OPENED) | risk-free rate for IV/BS (`config/market_rates.yaml`) |
| K1 | Kite Connect v3, historical candles | https://kite.trade/docs/connect/v3/historical/ | 8 Oct 2026 | OPENED | intervals (minute, 3, 5, 10, 15, 30, 60, day); `oi=1`; "exchanges flush the instrument_token for futures and options contracts for every expiry"; `continuous=1` only for NFO/MCX **futures**. The page does not say whether the forming candle is returned, so the code must treat the last candle as possibly incomplete |
| K2 | Kite Connect v3, market quotes | https://kite.trade/docs/connect/v3/market-quotes/ | 8 Oct 2026 | OPENED | `/quote` fields: last_price, ohlc, volume, average_price, depth (bid/ask, quantity, orders), timestamp, last_trade_time, oi; up to 500 instruments per call; a missing key means no data |
| Z1 | Zerodha, intraday auto square-off timings | https://support.zerodha.com/category/trading-and-markets/trading-faqs/market-sessions/articles/intraday-auto-square-off-timings | 8 Oct 2026 | REPO (OPENED by the 8 Oct panel) | F&O MIS squared off at 15:26 (may vary) |
| Z2 | Zerodha support, "How to use Stoploss-limit (SL) order like a SL-M order" and related SL articles | https://support.zerodha.com/category/trading-and-markets/charts-and-orders/order/articles/how-to-use-sl-l-order-like-a-sl-m-order | 8 Oct 2026 | SEARCH | NSE stopped SL-M for options from 27 Sep 2021; option stops are SL-limit orders, which can stay unfilled through a fast move or a gap |
| Z3 | Zerodha Varsity, Option Theory (Delta parts 1-3, Gamma parts 1-2, Theta, Vega) | https://zerodha.com/varsity/chapter/gamma-part-1/ | 8 Oct 2026 | OPENED (Gamma part 1) | delta is the first-order sensitivity and changes with the underlying; gamma is the second order. A linear delta mapping is only valid for small moves |
| L1 | Stoll (1969), "The relationship between put and call option prices", J. Finance 24(5) 801-824 | https://ideas.repec.org/a/bla/jfinan/v24y1969i5p801-24.html | 8 Oct 2026 | SEARCH | put-call parity for European options: C − P = PV(F − K); used as an internal consistency check (section 3) |
| L2 | Derman (1999), "Regimes of volatility", Risk 4, 55-59 (Goldman Sachs QS note) | https://hpirotte.ulb.be/INGESTriskmgt/readings/Derman%20(1999)%20-%20Volatility%20regimes.pdf | 8 Oct 2026 | SEARCH | implied vol does not stay fixed when the index moves (sticky strike vs sticky delta regimes): "price the stop with entry IV" is a model assumption to be measured, not a fact |
| L3 | Muravyev and Pearson (2020), "Options trading costs are lower than you think", RFS 33(11) 4973-5014 | https://ideas.repec.org/a/oup/rfinst/v33y2020i11p4973-5014..html | 8 Oct 2026 | SEARCH (abstract) | effective spreads are below quoted spreads only for traders who **time** executions; an alert follower does not, so the quoted half-spread is the honest cost per side |
| L4 | Kaminski and Lo (2014), "When do stop-loss rules stop losses?", J. Financial Markets 18 | https://dspace.mit.edu/handle/1721.1/114876 | 5 Oct 2026 | REPO (abstract) | stops add value only when returns have momentum; whether a stop helps is an empirical question per setup |
| L5 | Wilder (1978), New Concepts in Technical Trading Systems (ATR definition, as summarised) | https://en.wikipedia.org/wiki/Average_true_range | 8 Oct 2026 | SEARCH (secondary summary of the book) | ATR = Wilder average of true range (includes gaps) |
| L6 | Gao, Han, Li and Zhou (2018), "Market intraday momentum", JFE 129, 394-414 | https://ideas.repec.org/a/eee/jfinec/v129y2018i2p394-414.html | 8 Oct 2026 | SEARCH (abstract) | first half-hour return predicts the last half-hour (US ETFs). Used only to say that the 15:15-15:40 window may carry information that the frozen index cannot show; NOT evidence for NIFTY |
| Q1 | Harvey, Liu and Zhu (2016), "…and the cross-section of expected returns", RFS 29(1) | https://www.nber.org/papers/w20592 | 8 Oct 2026 | REPO (8 Oct panel, SEARCH) | t > 3 after heavy specification search |
| Q2 | Bailey and López de Prado (2014), "The deflated Sharpe ratio", JPM 40(5) | https://papers.ssrn.com/abstract=2460551 | 8 Oct 2026 | REPO (8 Oct panel, SEARCH) | correct for the number of variants tried |
| Q3 | Bailey, Borwein, López de Prado and Zhu (2015/2017), "The probability of backtest overfitting", J. Computational Finance | https://papers.ssrn.com/abstract=2326253 | 8 Oct 2026 | SEARCH (abstract) | CSCV estimate of the probability that the selected variant is overfit |
| J1 | Jones and Shemesh (2018), "Option mispricing around nontrading periods", J. Finance 73(2) | https://ideas.repec.org/a/bla/jfinan/v73y2018i2p861-900.html | 8 Oct 2026 | REPO (8 Oct panel) | option returns are lower over non-trading periods, mainly weekends (US) |
| R1 | Repository: `docs/audit/2026-10/RULES-VERIFICATION.md` (R-14, R-17, R-18, R-39, RV-003), `DECISION-LEDGER.md` (D-001 note of 8 Oct, D-002, D-005, D-007), `docs/designs/T-361-closed-bar-staged.md`, `T-400-risk-and-sizing.md`, `docs/reviews/2026-10/market-expert-panel-2026-10-08.md` | in repo | 8 Oct 2026 | read | project rules and earlier verified facts |

What the panel could not find: no exchange, regulator or broker publishes a premium-percentage stop, an ATR multiple, a
"noise floor", a chase limit or a spread limit for option buying. All of those are design choices and stay UNCALIBRATED
until replay data sets them.

---

## 2. Question A: is a NIFTY engine needed at all? (reuse, distinct purpose, or retire)

### Deriv
- The staged engine already produces the NIFTY CE/PE plan the pipeline was meant to produce: watch at the previous-day
  high/low, an entry on the premium's 5-minute high after a pullback, ATR-based levels priced with entry IV, trailing,
  early exits, gates and the approval flow.
- The pipeline's own setup (EMA/Supertrend/RSI trend with a fixed 0.2 % trigger above the nearest resistance) is a
  different idea (trend continuation), but its levels are not volatility-scaled and it has never produced one entry.
- Two engines on NIFTY would alert the same contract on the same move. That is one bet sounded twice.

### RM
- One instrument, one direction, one move = one risk. If both engines alert, the user can double the exposure without
  noticing. The T-400 related-position check would catch it only after the second entry.

### Quant
- The pipeline's family has zero recorded trades, so nothing is known about it. The staged NIFTY family is UNPROVEN too,
  but it at least has a lifecycle and a replay harness (`replay_lab/staged_replay.py`, backtest gate in shadow).
- What the pipeline does have that the staged engine lacks is **context**: 5-minute and 15-minute trend state, breadth
  from the 50 constituents, hourly trend. Whether that context improves the staged NIFTY ideas is testable in replay at
  almost no build cost (a label on each staged NIFTY idea, compared afterwards).

### Reconciled recommendation
1. **Retire the pipeline's own entry alert (ALERT_CE/ALERT_PE) permanently.** Keep `NIFTY_ALERT_PATH_ENABLED = False`,
   and finish D-007: remove the unreachable ALERT hand-off chain after the call-graph test (engine ALERT branch,
   `handoff.tracked_setup`, `api.deliver_handoffs`, release ALERT gate, evidence-image entry plan), hiding rather than
   deleting where in doubt.
2. **Give the pipeline a distinct purpose: the NIFTY market-context card.** It publishes facts (5m/15m trend state,
   breadth, hourly trend, ATR, data integrity, session phase), with WATCH/ARMED renamed to context words
   ("trend up, near resistance 25,140"), never an entry and never a sound.
3. **Attach that context to every staged NIFTY idea as a label, not a gate** ("context agrees / disagrees / unavailable").
   In replay, compare staged NIFTY ideas with and without agreement (section 6). Only if agreement improves net
   expectancy with the promotion statistics of section 6 may it become a filter, by a later decision.
4. **If the user prefers a second NIFTY entry family** (option B in section 9), it must be built inside the ideas
   engine as a new family (`NIFTY_TREND`), reusing the staged contract chooser, level method, lifecycle, gates and inbox.
   It must never be a parallel alert path in `pipeline.py`. Sections 3-6 then apply to it unchanged.

Sections 3-6 below are written so that they apply to the staged NIFTY ideas (which already alert) and to a
`NIFTY_TREND` family if the user chooses it.

---

## 3. Question 1: option stop and first target

### Deriv
- **Invalidation belongs to the underlying.** The trade's premise is "NIFTY breaks and holds beyond level L". It is
  wrong when NIFTY closes back through an invalidation level, whatever the premium does. A pure premium-percentage stop
  ignores where the premise breaks: on a high-IV morning a 20 % premium drop can be a 0.3-ATR wiggle; on a quiet
  afternoon it can be well past invalidation.
- **Map it to premium by full revaluation, not by delta alone.** Delta is first order and changes with the move
  [Z3]; for an ATM weekly near expiry gamma is large, so `ΔP ≈ delta × ΔS` misprices a 0.4-ATR move. `staged_levels`
  already reprices with Black-Scholes at the invalidation spot (correct in principle).
- **Implied vol moves with the index** [L2]. Index skew usually lifts put IV and lowers call IV on a fall (and the
  opposite on a rally), so a fixed-entry-IV stop is a model assumption. Measure the error (section 6, metric M7).
- **Theta.** The premium stop is priced at the entry instant. If the underlying reaches invalidation 90 minutes later,
  the real premium is lower than the modelled stop, so the premium stop fires slightly **before** the underlying
  invalidation. That is the safe direction for a buyer; record which of the two fired.
- **Expiry and the contract.** `index_min_days_to_expiry: 2` already keeps the engine off the contract expiring today
  or tomorrow. That avoids the expiry-day gamma and pin behaviour on the traded contract, and the 2 % ELM is a seller's
  cost only [N6]. Keep it. On the expiry day itself (Tuesday, or the earlier day after a holiday [N4, N5]) the next-week
  contract still sees larger index moves around the 15:30 settlement window, so keep the soft `EXPIRY_DAY_CAUTION`.
- **Stops are alerts, not orders here.** The user places stops in Kite; options take SL-limit only, never SL-M [Z2], so a
  fast move or a gap can skip the limit. The modelled exit must therefore be the first tradable bid after the trigger,
  never the stop price itself.

### RM
- 1R is defined by the **premium** stop, because that is what the user loses per lot: `risk per lot = (entry − stop) ×
  lot + round-trip costs` (T-400). The underlying invalidation is the reason; the premium stop is the unit.
- **Noise floor.** A stop inside the premium's normal 5-minute noise is hit by noise. Today's floor is a fixed
  percentage (`staged.min_risk_pct 12`, `options.min_risk_pct 17.5`). Both are fitted or conventional, not sourced.
  Proposed floor (each part UNCALIBRATED, tuned in replay):
  `stop distance ≥ max(min_risk_pct × entry, k_spread × quoted spread, k_noise × premium ATR(14) on 5-minute bars)`.
  The stop is never **tightened** to make lots fit (R-083); a wider floor means fewer lots or DOES_NOT_FIT.
- **Spreads and slippage.** Entry = the **ask** at the decision instant (a buyer pays the ask). Stop and target exits =
  the **bid**, minus `costs.yaml` slippage (0.5 % per side, min 0.05; UNCALIBRATED). Effective spreads are lower only
  for traders who time their orders [L3]; an alert follower does not, so use the quoted half-spread at least.
- **Reward:risk all-in.** `R:R = (T − E − c) / (E − S + c)` with `c` = round-trip costs per unit. `risk.yaml
  entry.rr_basis: t2` and `min_risk_reward: 1.5` stay.
- **What fits at 1 % (illustration with the user's figure, information only).** Base Rs 1,00,259 → 1R ≈ Rs 1,003.
  NIFTY lot 65 (Kite facts). Round-trip costs for one lot near Rs 120 premium, from `costs.yaml` rates: about Rs 65.
  So one lot fits only when `entry − stop ≤ (1,003 − 65) / 65 ≈ 14.4` points. With the 12 % floor that is an entry of
  about Rs 120 or less; with 17.5 % about Rs 82. Many NIFTY ideas will honestly read **DOES_NOT_FIT** at 1 %. That is
  the correct output, not a bug (T-400 lots that fit).

### Quant
- The staged target/stop ATR multiples were fitted to 15 external events (ideas.yaml says "a hypothesis"). Any new
  family must not refit them on the same days.
- Kaminski and Lo [L4]: a stop helps only where there is momentum. So the stop rule itself is a hypothesis to test, by
  comparing (a) premium stop only, (b) underlying close beyond invalidation only, (c) whichever first.

### Reconciled recommendation (lead's technical decision; no user choice needed)
1. **Reuse `staged_levels` for every NIFTY option plan** (one method, not two). Fix it first:
   - rate from `config/market_rates.yaml` (as `premium_levels` does), not `0.065`;
   - expiry instant from `market_schedule.option_expiry_at`, not `time(15, 30)`;
   - return the entry delta and the IV used, and the basis of the stop (`UNDERLYING_MAPPED` or `NOISE_FLOOR`).
2. **Stop** = `min(premium at the underlying invalidation (full BS revaluation, entry IV, entry time), entry × (1 −
   min_risk_pct), entry − k_spread × spread, entry − k_noise × premium ATR)`, floored to the tick. `k_spread` and
   `k_noise` start switched off (0) and are set only from replay (section 6). The underlying invalidation level is
   `stop_atr × ATR(5m, 14)` beyond the entry spot, as today.
3. **First target** = the existing `target_atr[0]` underlying move priced the same way; the R:R gate measures all-in
   costs (entry at ask, exit at bid).
4. **Dual watch, one unit.** The premium stop defines R and the lifecycle exit. The underlying close beyond the
   invalidation is the existing `early_exit.underlying_invalidation` warning (already enabled). Replay variant (c)
   ("whichever first") decides later whether the underlying close becomes an exit.
5. **Expiry**: keep `index_min_days_to_expiry: 2`, the soft expiry-day caution, and the existing 15:30 expiry instant
   (XD-007).
6. **Modelled exits**: stop fill = the bid at the first minute after the trigger; a gap-through fill = the first
   traded premium of the next session (section 5). Never the stop price.

---

## 4. Question 2: "independent sources must agree" when Kite is the only live source

### Deriv
- Kite is the only live feed. Insight is computed from Kite, so it is not independent (project rule, ARCHITECTURE
  section 2). A rule that needs a second live source can never pass, and today it labels that state "disagree".
- The useful question is not "does a second vendor agree" but "is this Kite data fresh, internally consistent and
  usable for this decision". The derivatives market supplies its own cross-checks:
  - **Futures vs spot**: the near-month future must sit within a carry band of the spot.
  - **Put-call parity** [L1]: for European NIFTY options [N4], `C − P = PV(F − K)`. The forward implied from the ATM
    call and put mids must match the futures price within the spreads.
  - **Quote vs candle**: the last closed 5-minute close must match the quote stream for the same minute.
- These detect stale ticks, a frozen instrument, a wrong token or a bad expiry mapping. They cannot detect a price that
  is wrong for the whole Kite feed. That limit must be said on every card ("single live source: Kite").
- NSE's own end-of-day files are a genuinely independent source, but only after the close. They are suitable for a
  daily reconciliation, not for a live check. (Live scraping of nseindia.com is not an API and T-411 shows NSE blocks
  automated clients.)

### RM
- **Fail closed** on anything that makes the decision unverifiable: stale spot, stale option quote, no depth, crossed
  quotes, a future/spot or parity break beyond the band. The block names the check, never "providers disagree".
- Do not fail closed on "no second vendor": that would mean the engine can never alert, which is today's bug.

### Quant
- The bands must come from data: record basis and parity residuals on every cycle for 20 sessions, then set each band
  at a high percentile of normal conditions (for example the 99.5th) and re-check monthly. Until then the checks run in
  **report-only** mode for the bands and **blocking** mode for the hard facts (age, crossed or empty quotes).
- After 15:15 the index is frozen [N3]: spot-based checks (basis, spot vs strike) are UNAVAILABLE then, by schedule,
  not failures (RULES-VERIFICATION RV-003).

### Reconciled recommendation (lead's technical decision; user approval asked in U2 because it changes a stated rule)
1. Replace the boolean `provider_agreement` with a **source state**: `AGREE` (two independent keys within tolerance),
   `DISAGREE` (two keys beyond tolerance: still a hard block), `SINGLE_SOURCE` (one key: not a block by itself). The
   card always says which.
2. Add **data-integrity checks** (new module `orchestrator/data_integrity.py`), each PASS / FAIL / UNAVAILABLE:
   | Check | Rule | Fails closed on |
   |---|---|---|
   | `SPOT_FRESH` | NIFTY quote `timestamp` age ≤ `freshness_seconds` (60 s today) during the continuous INDEX session | stale or missing |
   | `OPTION_QUOTE_FRESH` | option `last_trade_time` and quote `timestamp` age ≤ limit | stale or missing |
   | `OPTION_DEPTH_SANE` | best bid > 0, best ask > bid, ask − bid ≥ tick (0.05) [K2] | crossed, empty or one-sided book |
   | `CANDLE_CONTINUITY` | the session's 5-minute bars have no missing bucket up to the last closed one; the last bar is closed (section 5) | gap or forming bar |
   | `FUT_SPOT_BASIS` | `|F − S·e^{rT}| / S ≤ band_basis` (dividends ignored for the band; UNCALIBRATED band) | beyond band (blocking only after the band is calibrated) |
   | `PARITY_FORWARD` | forward from ATM CE/PE mids `K + (C − P)·e^{rT}` vs F within `band_parity` plus half the two spreads | beyond band (same) |
   | `SESSION_PHASE` | spot-based checks UNAVAILABLE in the INDEX frozen window 15:15-15:35 (schedule) | n/a (no new entries then anyway) |
3. `RiskEngine`: drop `PROVIDER_DISAGREEMENT` for `SINGLE_SOURCE`; keep it for `DISAGREE`; add `DATA_INTEGRITY_<CHECK>`
   blocks for blocking FAILs and UNAVAILABLEs. `LOW_DATA_CONFIDENCE` stays, but `direction.data_confidence` must stop
   counting "providers agree" as an input.
4. **Daily independent reconciliation** (batch, 16:00+): compare the recorded Kite NIFTY close, the NIFTY near-month
   future settlement and a sample of option closes with NSE's published end-of-day files (index close per N4's final
   settlement basis, F&O bhavcopy). A mismatch beyond tolerance marks that session's data SUSPECT in replay and shows a
   notice. URLs and file formats to be verified when built (UNVERIFIED today).
5. Card wording: "Data: single live source (Kite). Checked: fresh, book sane, futures and put-call parity consistent."

---

## 5. Question 3: the entry trigger (what makes an entry actionable)

### Deriv
- An entry is actionable only when (a) the setup's condition is true on a **closed** bar, (b) a tradable contract has a
  sane, liquid book at that moment, and (c) the price the user would pay is still close to the plan.
- Today's ARMED state fires on any cycle whose close is beyond the trigger; it then expires after 5 minutes and nothing
  ever converts it to an entry.

### RM
- The entry price on the card is the **ask at the decision instant**, never the trigger level (T-361 H-003 did the same
  for equities). The approval gate already refuses a live quote more than `approval_quote.max_entry_drift_percent`
  from the card, or beyond the stop or T2.

### Quant
- A closed-bar rule is what makes replay and live identical (T-361 temporal invariance). Any trigger evaluated on a
  forming bar cannot be replayed honestly. Kite does not document whether the forming candle is returned [K1], so the
  code must decide closure from the clock, not from the API.

### Reconciled recommendation (lead's technical decision)
1. **Closed bar** (T-361): a 5-minute bucket `[t, t+5m)` is closed when `now ≥ t + 5m` and either its last minute has
   arrived or the first later bar has. The event time is that closing moment. A bar is never re-read after closing.
2. **Trigger event** (staged NIFTY: unchanged; `NIFTY_TREND` if chosen): the first closed 5-minute NIFTY bar whose close
   is beyond the trigger level, where the trigger level is volatility-scaled: `level ± entry_buffer_atr × ATR(5m, 14)`
   (replacing the fixed 0.2 %), and the level is a named structure (previous-day high/low, opening-range high/low,
   prior swing), never `close × 1.005`.
3. **Chase limit**: no entry if that close is more than `max_chase_atr × ATR` beyond the trigger (replacing the fixed
   0.3 %). UNCALIBRATED starting value equal to the staged `max_gap_atr` convention, set from replay.
4. **Actionable = all of**: trigger event on a closed bar; contract chosen by `choose_staged_contract`; option quote
   fresh with a sane book (section 4); spread, volume, OI within `risk.yaml option_quality`; a valid plan
   `stop < ask < T1` with all-in R:R ≥ 1.5 on `rr_basis`; time between 09:30 (opening rule) and 14:45 (last entry);
   data-integrity blocking checks PASS. Then the state is `ENTRY_TRIGGERED` and the idea event is the entry alert.
5. **Validity window**: the alert stays approvable for `monitoring.approval_lapse.after_activation_minutes` (30) or
   until the underlying closes back through the invalidation, whichever first; then it lapses (T-361 rule 3).
6. **Withdrawal**: if a later pass no longer derives the trigger from the same closed bars, the idea is withdrawn with
   a reason (T-361 rule 4); this cannot happen with closed bars unless the data was corrected, so a withdrawal is also
   a data-quality signal.

---

## 6. Question 4: carry allowed (D-001, user 8 Oct) and the 15:15 / 15:40 timings

Facts: F&O trades to 15:40 [N1]; the index is frozen 15:15-15:35 and stocks are in the closing auction [N2, N3]; Zerodha
squares off F&O MIS at 15:26 [Z1]; index options settle on the index close at 15:30 on expiry [N4, XD-007]; option
stops are SL-limit [Z2] and do not protect a position across the night; option returns over non-trading periods are
lower (US evidence) [J1]. The user has decided that ideas are not closed at 15:15 (D-001 note, 8 Oct). The panel
advised intraday-only; the user's decision stands and this design makes carry honest rather than re-arguing it.

### Deriv
- After 15:15 the spot is frozen, so a spot-based stop, delta or IV cannot be evaluated. NIFTY near-month futures keep
  trading to 15:40 and are the only live underlying then (D-002 target, RV-003).
- MIS positions are closed by the broker at 15:26; carry needs NRML. The card must say this.
- On Friday and before a holiday the overnight period is longer and the user said earlier he does not want weekend
  holds (D-001 answer of 6 Oct).

### RM
- A carried long option's overnight loss is not capped by the stop: the next open can be below the stop. Worst case is
  the premium, i.e. `entry / (entry − stop)` R (for a 12 % stop: about 8.3R; 17.5 %: about 5.7R).
- The gap risk must be shown from **measured** NIFTY overnight gaps (Kite daily bars: open vs previous close, the 95th
  percentile of the absolute gap over the last 250 sessions, recomputed nightly), priced with the option's IV: "a
  typical bad night (95th percentile gap, X points) would take this premium to Y, about Z R". No assumed number.
- The 1R of the next day is computed from the next day's start-of-day cash (T-400); a carried position's open risk
  counts in the next day's daily budget from 09:15.

### Quant
- Carried outcomes must not be mixed with intraday outcomes (panel Q1 finding). Every idea needs two marks.

### Reconciled recommendation
1. **No new entries after 14:45** (`risk.yaml`, unchanged). Entry alerts and the new-idea sound stop at 14:45 (user
   choice of 8 Oct).
2. **15:15 checkpoint** for every open NIFTY idea: record the **15:15 mark** (bid of the option, plus the spot at the
   last continuous minute). Emit one notice: "15:15: index frozen until about 15:35; MIS squared off at 15:26; carrying
   needs NRML; your plan stop does not work overnight; a bad night (95th pct gap) ≈ Z R". Exit and stop sounds keep
   playing.
3. **15:15-15:40**: the lifecycle and early-exit evaluate the **premium** stop/targets on the option's own bars and use
   NIFTY futures (not spot) for the underlying invalidation. Spot-derived values show "frozen".
4. **Overnight**: the idea state becomes `CARRIED`. The next session's first event is evaluated on the first closed
   1-minute option bar from 09:15: if it opened through the stop, the recorded exit is that first traded price, labelled
   `GAP_THROUGH_STOP`.
5. **Weekends and holidays**: on the last trading day before a non-trading day the 15:15 notice says "plan says exit
   before the weekend/holiday" (user's own D-001 words); the idea is not force-closed (user decision), but its carried
   outcome is reported separately as `CARRIED_WEEKEND`. (Confirm in U3.)
6. **Expiry**: the engine never trades the contract expiring today or tomorrow (`index_min_days_to_expiry: 2`), so a
   carried NIFTY idea never reaches its own expiry overnight. `exit_days_before_expiry: 2` stays.
7. **Outcomes**: label every idea twice: (a) `outcome_intraday` at the earlier of its exit or the 15:15 mark; (b)
   `outcome_final` at its real exit. Validation tables report both; promotion (section 7) uses (a) unless the family is
   explicitly validated for carry. `validation.yaml labelling.horizon_sessions: 2` then stays valid for (b) only.

---

## 7. Question 5: validation before any NIFTY engine alert reaches the user

Today the staged NIFTY ideas already reach the user, labelled UNPROVEN (backtest gate in shadow). For a new
`NIFTY_TREND` family, and for any change in sections 3-5 that alters entries or levels, the plan is:

### Stage 0: specification frozen
- Write the rule and every parameter in `ideas.yaml` with a version hash before any test. Count every variant tried;
  that count feeds the deflated statistics [Q2] and PBO [Q3].

### Stage 1: point-in-time replay
- Closed bars only, the same code path as live (`simulate_*` with `now=`), temporal-invariance test passing.
- Premiums: real recorded option minute bars where the chain archive has them (`REAL_OPTION|minute`); Kite does not
  keep expired option tokens [K1], so older sessions use the modelled layer (`MODELLED|5minute`) and are reported
  separately.
- Fills: entry at ask (or modelled mid + half modelled spread), exits at bid, costs from `costs.yaml`, and a stress run
  at 1.5× costs (`backtest.yaml gate_cache.cost_stress_multiplier`).
- Sample: **≥ 200 trades over ≥ 60 sessions, including ≥ 8 NIFTY expiry days and ≥ 8 pre-weekend sessions**, split
  by month folds (walk-forward). 200 matches the D-001 carry rule; with a win rate near 45 % the standard error of the
  hit rate is about 3.5 points, enough to separate a 1.5 R:R break-even (40 %) from no edge only roughly, which is why
  the expectancy CI below decides, not the hit rate.

### Stage 2: live shadow
- **≥ 20 sessions and ≥ 50 shadow entries**, computed live, stored, never sounded and never in the inbox.
- Reconciliation each evening: replay of the same session must reproduce ≥ 95 % of live shadow events with identical
  time and levels (differences are bugs or data errors); live ask at the event vs replay entry (slippage
  distribution).

### Promotion criteria (all required; lead checks, user approves the switch)
| # | Metric | Rule |
|---|---|---|
| M1 | Net expectancy per trade in R (intraday outcome, after costs) | > 0, and the lower bound of the session-clustered bootstrap 95 % CI > 0 |
| M2 | t-statistic of M1 | ≥ 3 if more than about 10 variants were tried (Q1), else ≥ 2, plus the deflated Sharpe ratio reported (Q2) |
| M3 | Stressed expectancy (1.5× costs) | > 0 |
| M4 | Walk-forward share of positive month folds | ≥ 0.5 (`backtest_gate.min_walk_forward_positive_share`) |
| M5 | Max drawdown, 1 lot, in daily budgets | ≤ 3 (`backtest_gate.max_drawdown_daily_budgets`) |
| M6 | Probability of backtest overfitting (CSCV) | reported; < 0.5 required |
| M7 | Stop-model error: modelled premium stop vs real premium at the moment spot touched the invalidation (real-option sessions) | median and 90th pct reported; if the stop is systematically too tight (real premium lower), raise the noise floor |
| M8 | Incremental value vs the staged NIFTY family on the same sessions (`NIFTY_TREND` only) | the new family's trades not already covered by a staged NIFTY idea within 15 minutes must themselves pass M1-M3; otherwise retire it as a duplicate |
| M9 | Live-shadow vs replay agreement | ≥ 95 % (Stage 2) |
| M10 | Context label (section 2.3) | staged NIFTY ideas with "context agrees" vs "disagrees": difference in M1 with CI; only a CI excluding 0 makes it a filter |

### What stays labelled UNPROVEN
- Every NIFTY family until M1-M9 pass, including the staged NIFTY family (today).
- Carried outcomes (`outcome_final` beyond 15:15) until a separate ≥ 200-trade carried sample passes M1-M3; weekend
  carries reported separately and never pooled.
- Trailing (`exits.trailing apply`), the noise-floor constants, the chase and buffer ATR multiples, the data-integrity
  bands until their 20-session calibration.
- Expiry-day entries (next-week contract on the expiry day) until ≥ 30 such trades exist.
- The context label until M10 is measured.

---

## 8. Builder work list (files, functions, tests)

Order: A and B fix the false block and unify pricing (safe, behaviour-honest); C-E build the plan; F-H validation.

| # | File / function | Change | Tests (must fail on the old code) |
|---|---|---|---|
| A1 | `orchestrator/engine.py` `providers_agree` | return a `SourceState` (`AGREE`/`DISAGREE`/`SINGLE_SOURCE`) with the keys seen; keep a bool wrapper for existing callers during migration | `test_t409_source_state.py`: Kite + Insight(KITE_LIVE) → `SINGLE_SOURCE` (old: False labelled disagree); Kite + FYERS_LIVE within tolerance → `AGREE`; beyond → `DISAGREE` |
| A2 | `orchestrator/risk.py` `RiskContext`, `evaluate` | `provider_agreement: bool` → `source_state`; `PROVIDER_DISAGREEMENT` only on `DISAGREE`; new `DATA_INTEGRITY_*` blocks | single source with all integrity PASS has no PROVIDER block; DISAGREE still blocks; a FAIL names the check |
| A3 | `orchestrator/engine.py` `DecisionEngine.create_decision` | stop forcing NO_TRADE on single source; reasons say "single live source (Kite)" | decision text never says "disagree" for one source |
| A4 | `orchestrator/direction.py`, `forecast._assess_trade_quality` | stop treating `provider_agreement` as evidence | data_confidence unchanged by source count alone |
| B1 | new `orchestrator/data_integrity.py` | checks of section 4 table; bands from config, `mode: report` until calibrated; spot checks UNAVAILABLE in the INDEX frozen window via `market_schedule` | each check: PASS/FAIL/UNAVAILABLE fixtures; crossed book FAILs; 15:20 spot check UNAVAILABLE; parity residual computed against a hand-worked example |
| B2 | `orchestrator/pipeline.py` `run_analysis` | fetch one Kite `/quote` batch for NIFTY spot, near-month FUT, ATM CE/PE (shared limiter T-374/T-413); run B1; publish context card fields; keep `NIFTY_ALERT_PATH_ENABLED = False` | pipeline output has `data_integrity` and `source_state`; no ALERT token reachable (existing T-370 test kept) |
| B3 | `orchestrator/ideas/staged.py` `staged_levels` | rate from `market_rates`, expiry from `market_schedule.option_expiry_at`; return delta, IV and stop basis; optional `k_spread`/`k_noise` floors (default 0) | same inputs → rate 0.052 used (old 0.065); expiry-day instant from the schedule; stop basis reported; floors off reproduce today's stop exactly |
| C1 | `orchestrator/ideas/staged.py` (plan) and `risk_gate.py` | all-in R:R (entry ask, exit bid, `costs.yaml`) for NIFTY option plans | an idea passing on mid prices but failing all-in is shown failing |
| C2 | `orchestrator/ideas/service.py` staged NIFTY | attach the pipeline context label (`agrees`/`disagrees`/`unavailable`) to NIFTY staged ideas; never a gate | label stored on the idea; gate verdict unchanged by it |
| D1 | `orchestrator/ideas/lifecycle.py` `step_option` | 15:15 mark; after 15:15 underlying invalidation from NIFTY FUT; `CARRIED` state; next-session `GAP_THROUGH_STOP` exit at the first traded price | fixture: open idea at 15:15 gets a mark; overnight gap below stop records the open, not the stop; weekend carry labelled |
| D2 | `orchestrator/ideas/early_exit.py` | underlying invalidation uses FUT after 15:15 (spot frozen) | 15:20 warning evaluated on FUT bars, spot ignored |
| D3 | `orchestrator/ideas/messages.py` | 15:15 notice text (index frozen, MIS 15:26, NRML, stop not active overnight, gap risk in R); "single live source (Kite)" line | message snapshot tests |
| D4 | new nightly job (batch scheduler) `overnight_gap_stats` | 95th percentile absolute NIFTY overnight gap over 250 sessions from Kite daily bars; stored with date | value recomputed from a fixture; missing data → gap risk UNAVAILABLE (not 0) |
| E1 | `config/validation.yaml` + outcome labelling (`replay_lab`, `ideas/review.py`) | two outcomes per idea (`outcome_intraday`, `outcome_final`) | an idea carried overnight has both; intraday uses the 15:15 mark |
| F1 | new batch `eod_reconcile` | NSE end-of-day files vs recorded Kite closes; SUSPECT flag | mismatch fixture flags the session (source URLs verified when built) |
| G1 | `forecast.py` (only if option B, `NIFTY_TREND`) | move the trend setup into `orchestrator/ideas/` as a family: ATR-scaled trigger/chase, named levels, `ENTRY_TRIGGERED` on a closed bar, plan from B3, shadow-only flag | temporal invariance (T-361 property over 18 sessions); no event on a forming bar; chase beyond `max_chase_atr` → no entry |
| H1 | D-007 removal | ALERT hand-off chain (engine ALERT branch, `handoff.tracked_setup`, `api.deliver_handoffs`, release ALERT gate, evidence-image entry plan) after a call-graph test | call-graph test proves no caller; release gate suite green |

Commands (from `docs/COMMANDS.md`): orchestrator pytest for A-E and G; `replay_lab` tests for E1; the release gate
before push. The change freeze applies (no changes 08:30-15:45 IST on trading days).

---

## 9. Decisions for the user

| # | Decision | Panel recommendation |
|---|---|---|
| U1 | What the NIFTY engine is for: **(A)** retire its own entry alerts and keep it as the NIFTY market-context card that labels the staged NIFTY ideas; or **(B)** build a second NIFTY entry family (`NIFTY_TREND`, trend continuation) inside the ideas engine, shadow-only until it passes section 7; or **(C)** retire it completely | **A** (B duplicates the staged NIFTY alerts on the same moves; C loses the context that can be tested for free) |
| U2 | Replace "two independent live sources must agree" with: single-source data-integrity checks (fail closed), a "single live source: Kite" line on every card, and a daily reconciliation against NSE's end-of-day files. A real second-vendor disagreement still blocks | APPROVE |
| U3 | Carry on the last trading day before a weekend or holiday: the 15:15 notice says "plan says exit before the weekend/holiday" and the outcome is reported separately; it is not force-closed | APPROVE (matches your 6 Oct words; carry stays allowed on weeknights per your 8 Oct decision) |
| U4 | Accept that at 1 % risk many NIFTY ideas will show **DOES_NOT_FIT** (one lot needs a premium stop of about 14 points or less), and the stop is never tightened to fit | ACCEPT (alternatively choose a lower-premium strike rule later, which is a new tested variant) |
| U5 | Promotion rule: no NIFTY engine change that alters entries or levels sounds an alert until ≥ 200 replay trades (≥ 60 sessions) and ≥ 20 live shadow sessions pass M1-M9 | APPROVE |

Lead decides (technical, recorded here; no user input needed): one level method (`staged_levels`, fixed rate and
expiry instant); premium stop defines R with the underlying invalidation as warning; entry at ask and exits at bid;
closed-bar trigger with ATR-scaled buffer and chase; spot frozen 15:15-15:35 → futures; two outcome marks; the
UNPROVEN labels of section 7.
