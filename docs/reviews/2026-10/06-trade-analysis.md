# 06 — Trade analysis of the first live session, Mon 5 Oct 2026 (R-080, R-082)

Track: trade analyst for T-232 / T-235 / T-236. Branch `product-review-2026-10`. Read-only: no code, config,
commits, restarts, logins or order calls. This file holds conclusions, patterns, rates and proposals only. The
user's quantities, prices, rupee P&L and account identifiers are in `evidence/private/2026-10-05-trade-analysis.md`
(gitignored, on the analysis machine).

This is an analysis of system behaviour and trade records, not investment advice. **One session is a tiny sample.**
Every filter below is a hypothesis with its counts. Nothing here is a proven rule, and nothing should change a
trading rule before it is tested on more sessions (T-186 / T-187).

Units: `R` for a MIA idea = entry premium minus initial stop, one lot. `R_limit` for the user's trades = result
divided by the per-trade limit in `config/risk.yaml` (`max_risk_per_trade_rupees`). "Daily limit" =
`max_daily_loss_rupees`. Rupee figures in this file are MIA's own one-lot modelled results. Times are IST.

---

## 1. Key numbers

**MIA option ideas (67 entry legs with a verified entry, 1 lot each, after modelled costs)**

| | |
|---|---|
| T1 before stop / stop first / neither by 15:30 | 21 / 18 / 28 (31 % / 27 % / 42 %) |
| T1 rate among resolved legs | 54 % (break-even at the ideas' reward:risk ≈ 59 % before costs) |
| Reward:risk to T1 | median 0.71 (0.62–1.11); 0 of 67 reach the configured minimum 1.5 |
| Risk per lot | median ₹3,162; 1 of 67 inside the ₹1,500 per-trade limit |
| Result, exit at T1 or the initial stop ("static") | −₹48,857 (−₹729 per leg, −0.26 R per leg) |
| Result, MIA's own exit management ("lifecycle") | −₹75,597 (−₹1,128 per leg) |
| Entry alert recorded after the trigger bar | median 15.3 minutes (8.2–21.9) |
| Legs already at T1 or the stop when the alert was recorded | 9 of 67 (7 at T1, 2 at the stop) |
| Staged ideas that never activated | 29; 28 finished the day below their entry level |

**The user's trades (from stored broker fills)**

| | |
|---|---|
| Orders / legs | 55 orders (35 buys); 20 legs (1 carried in), 18 closed, 2 open at the close |
| Closed legs | 7 winners, 11 losers; +3.3 R_limit gross, about +1.9 R_limit after charges |
| Day including the two open positions | about +1.65 R_limit gross, about +0.25 R_limit after charges |
| Largest losses | 6.5× and 3.1× the per-trade limit (65 % of all gross losses) |
| Largest win | 8.5 R_limit (47 % of all gross wins) |
| Daily limit | passed at 10:23 (open positions included), 10:46 realised (2.7×); realised trough 4.2× |
| Equity range in the session | −3.9× to +10.1× the daily limit; 86 % of the peak given back in the last 1 h 48 m |
| Personal EXIT alerts | 9 sent: 3 false, 2 materially late (5 and 46 minutes), 1 duplicate |
| Closed P&L shown by the Personal trades view | 3.3× the true figure; wrong on 6 of 18 closed legs, sign wrong on 2 |

---

## 2. Data and its limits

| Data | Source | Limits |
|---|---|---|
| MIA ideas, events, inbox, index decisions | Orchestrator SQLite on the analysis machine (`ideas`, `idea_events`, `notification_inbox`, `decisions`) | Event time is the bar time. The wall-clock recording time exists only for entry-type events (`detail_json.backtest_gate.evaluated_at`). Exit and expiry events have none. |
| The user's fills | Athena `broker_fills` (60 fills, 55 orders, one account) | Exact. The carried position's cost is Kite's net average, not a verified fill. Charges are modelled (statutory rates in `costs.yaml` plus brokerage per order), not the contract note. |
| Tracker positions and alerts | Tracker SQLite (`personal_positions` 20, `personal_events` 99) | Entry, exit and P&L are wrong for every re-entered contract (finding F2). Used for the alert record and the MIA levels only. |
| Option premium paths | 1-minute candles fetched once per contract after the close through the Orchestrator chart endpoint (111 of 112 contracts) | **No 5 Oct minute bars exist on disk.** One watch-only contract returned nothing. Bars stamped 15:30–15:39 were cut. 5 contracts have fewer than 360 bars; their MFE/MAE are lower bounds. |
| NIFTY path | same endpoint, 375 one-minute bars | Complete. |
| Costs for MIA ideas | `replay_lab.outcomes.costs_for`, `costs.yaml` version `e88ca28c82ff`, fallback slippage 0.5 % per side | Modelled; 44 % of the static net loss is modelled cost. |

Further limits:

- 71 entry legs were recorded. 2 duplicate another family's idea (same contract, minute and price). 2 have a
  recorded entry price that never traded in the final 1-minute series (OIL 450 CE 09:50, UNITDSPR 1380 CE 14:15).
  All four are excluded: 67 legs remain.
- Six idea records were rewritten during the session under the same `idea_id`; the first entry's outcome is not in
  the record and was labelled from candles.
- The risk-gate verdict is computed on read and never stored. Two static checks were recomputed (risk per lot,
  reward:risk). Spread, volume and open-interest checks cannot be rebuilt.
- The backtest gate returned HOLD on all 67 legs (shadow mode, no cache, VIX unavailable). It cannot be evaluated.
- Legs still open at 15:30 are marked at the 15:29 close. That is a mark, not an exit the system produced.
- Same-bar ambiguity uses `stop_first` (repo rule) on 1-minute bars.
- Hypothetical results assume a fill at the stated level. A fast market does not always give it.
- This is the analysis machine's record. The live machine's alert latency may differ; its aggregate counts
  (`evidence/sessions/2026-10-05-laptop-33v4igm1/REPORT.md`) are close to these.

---

## 3. Part A — the trades MIA triggered

### 3.1 Market

NIFTY gapped up 0.49 %, made its high at 09:50, fell 1.0 % to its low at 12:08, jumped back at 13:30–13:40 and
closed +0.60 % on the day but only +0.10 % from the open. Range 1.0 × ATR. A range day with two reversals.

MIA's 09:30 index plan named a bullish level and a bearish level. NIFTY closed above the bullish level on 4
minutes, spent 183 minutes below the bearish level and reached two of the three downside levels. MIA recorded no
NIFTY idea and no follow-up to the plan. The index pipeline wrote 1,702 decisions, all `NO_TRADE` with `LOW` data
confidence (both quote sources `STALE` under the freshness rule).

### 3.2 Funnel

| | STAGED_BREAKOUT (CE) | STAGED_BREAKDOWN (PE) | INTRADAY_BREAKDOWN | INTRADAY_BREAKOUT |
|---|---|---|---|---|
| Ideas opened | 59 | 30 | 7 | 1 |
| Entered (ideas) | 38 | 20 | 7 | 1 |
| Entry legs | 41 | 22 | 7 | 1 |
| Never entered | 21 | 10 | 0 | 0 |

Equity ideas: 35 new (19 BREAKOUT, 16 PULLBACK). 9 reached the target the same day, 0 stopped, 26 are open
(multi-day horizon). Target 2.5–3.7 % against a stop near 5 % (reward:risk median 0.5). Not judged here.

### 3.3 Outcomes by family

"Static" = the scoreboard label (`label_option_trade`): first of T1 or the initial stop, else the 15:29 close.
"Lifecycle" = MIA's recorded exit management (T1 moves the stop to cost, trailing, T2/T3).

| Family | n | T1 first | Stop first | Neither | T1 rate | Static net ₹ | Lifecycle net ₹ |
|---|---|---|---|---|---|---|---|
| **All** | 67 | 21 | 18 | 28 | 31 % | −48,857 | −75,597 |
| STAGED_BREAKOUT | 39 | 13 | 13 | 13 | 33 % | −30,990 | −46,258 |
| STAGED_BREAKDOWN | 20 | 6 | 4 | 10 | 30 % | −11,860 | −22,099 |
| INTRADAY_BREAKDOWN | 7 | 2 | 1 | 4 | 29 % | −4,265 | −5,499 |
| INTRADAY_BREAKOUT | 1 | 0 | 0 | 1 | — | −1,741 | −1,741 |
| CE | 40 | 13 | 13 | 14 | 32 % | −32,732 | −47,999 |
| PE | 27 | 8 | 5 | 14 | 30 % | −16,126 | −27,598 |

No family was positive. The rates sit close to the development backtest (T1 before stop ≈ 52 % of resolved,
reward:risk ≈ 0.72, negative after costs; `docs/BACKTEST.md`).

Time to outcome: T1 legs median 30 minutes (11 of 21 inside 30 minutes); stop legs median 48 minutes. T1 legs had
a median worst move of 0.09 R (14 of 21 never went beyond −0.25 R). Stop legs had a median best move of 0.13 R (2
of 18 were ever +0.25 R). Winners worked almost at once. Losers never worked.

### 3.4 By time of day

| Entry time | n | T1 | Stop | Neither | Static net ₹ |
|---|---|---|---|---|---|
| 09:45–10:29 | 25 | 10 | 10 | 5 | −16,979 |
| — CE | 20 | 8 | 9 | 3 | −18,523 |
| — PE | 5 | 2 | 1 | 2 | +1,544 |
| 10:30–11:59 | 10 | 4 | 1 | 5 | −2,398 |
| 12:00–13:29 | 18 | 2 | 6 | 10 | −23,817 |
| 13:30–15:00 | 14 | 5 | 1 | 8 | −5,663 |

CE breakouts clustered at 09:46–10:19, around the NIFTY high. PE breakdowns clustered at 12:00–12:30, around the
NIFTY low. Both families bought the extremes of a range day. The 12:00–13:29 bucket holds 49 % of the static loss.

### 3.5 By market position at entry

| NIFTY against the 09:30 plan levels | CE: n / T1 / stop / net ₹ | PE: n / T1 / stop / net ₹ |
|---|---|---|
| Above the bullish level | 4 / 0 / 3 / −15,137 | — |
| Between the levels | 24 / 12 / 7 / −4,483 | 8 / 2 / 0 / −7,379 |
| Below the bearish level | 12 / 1 / 3 / −13,112 | 19 / 6 / 5 / −8,747 |

NIFTY's 30-minute drift at entry: with the idea's direction 40 legs (10 T1, 14 stops, −₹45,250); against it 17
legs (8 T1, 3 stops, +₹2,388). Agreeing with the short-term index drift did not help on this day.

### 3.6 Gates

- **Backtest gate:** HOLD on 67 of 67 (`UNPROVEN_FAMILY` 59, `VIX_UNAVAILABLE` 8; `NO_CACHE` on all;
  `DIRECTION_FILTER_DISAGREES` on 46). Its regime-alignment field did not separate results (T1 rate 30–32 % in each
  group).
- **Risk gate (recomputed):** risk per lot within the limit on 1 of 67; reward:risk ≥ 1.5 on 0 of 67. With
  `idea_gate.mode: enforce` every idea of the day is a BLOCK. Risk size did not predict the result: the 13 legs
  with the largest risk (> ₹4,500) were the only positive group (+₹13,058).
- **Inbox:** 4 entered option ideas reached the approval inbox. All items lapsed; none was approved.

### 3.7 Alert timeliness

The idea engine wrote its events in batches about every 14 minutes.

- An entry event was recorded 8.2–21.9 minutes after its trigger bar (median 15.3, p90 19.3).
- At that moment 58 legs were live, 7 had already reached T1 and 2 had already hit the stop.
- Entering at the first price after the alert (64 legs enterable): T1 first 15, stop first 19, neither 30; net
  −₹56,751 against −₹41,301 for the same legs at the trigger price. The price was more than 5 % from the entry on 34
  of 67 legs.
- The second-best lifecycle result of the day (ITC 265 CE, +2.0 R, T3 in 7 minutes) was recorded as "activated"
  8 minutes after the trade had finished.

### 3.8 The premature-expiry ideas

33 of the 67 legs belong to ideas that also carry an `IDEA_EXPIRED` event (voided later as "premature expiry
(RC5)"). Their results: 11 T1, 7 stops, 15 neither, −₹559 per leg. The other 34 legs: 10 / 11 / 13, −₹894 per leg.
The affected ideas were ordinary trades, neither better nor worse. The harm is the message ("entry did not trade,
cancel any pending order") on trades that had activated.

### 3.9 What the trigger filtered out

29 staged ideas never activated. Their premium ended the day a median 22 % below the entry level; 28 of 29 ended
below it. The "premium must trade through the entry" rule kept MIA out of 29 failing setups. One idea traded
through its entry and was not activated.

### 3.10 Exit management

- 18 legs reached T1 on MIA's record. 8 of them ended at 0 R or below (stop to cost, nothing booked at T1). 4
  reached T2, 2 reached T3.
- 4 legs were stopped by the trailing rule before T1 for small losses; 2 of them later reached T1.
- The lifecycle result is ₹26,740 worse than a full exit at T1 on the same legs.
- Variants on the same legs (69-leg basis, static −₹49,534): 30-minute time stop −₹39,520; 60-minute −₹50,709;
  single target at T2 −₹77,518.

### 3.11 Filters as hypotheses

One day, overlapping groups, small counts. None removes only losers.

| Hypothesis | Legs removed | T1 legs lost | Stops removed | Neither removed | Static ₹ saved |
|---|---|---|---|---|---|
| No CE while NIFTY is below the plan's bearish level (no PE above the bullish level) | 12 | 1 | 3 | 8 | 13,112 |
| No CE while NIFTY is above the bullish level in the first hour | 4 | 0 | 3 | 1 | 15,137 |
| No new entries 12:00–13:30 | 18 | 2 | 6 | 10 | 23,817 |
| No "immediate" entries (no watch stage) | 12 | 2 | 3 | 7 | 14,089 |
| Premium outside ₹10–50 | 35 | 7 | 11 | 17 | 50,615 |
| Fewer than 3 lots traded in the 5 minutes before entry | 6 | 1 | 2 | 3 | 9,484 |

---

## 4. Part B — the user's trades against MIA's levels and alerts

### 4.1 The 20 legs (no prices or quantities)

A leg is one flat-to-flat run in one contract. Size: "base" = the smallest tradable unit throughout, "scaled" =
size was added during the leg or the leg opened above the base size. MAE / MFE = worst / best open result inside
the leg, in R_limit.

| # | Instrument | Opened | Hold | Size | Result R_limit | MAE | MFE | MIA idea on the same contract |
|---|---|---|---|---|---|---|---|---|
| 1 | NIFTY CE, next-day expiry (carried in) | — | — | base | +2.8 | 0.0 | +3.3 | none |
| 2 | NIFTY CE | 09:16 | 4 m | base | +0.2 | 0.0 | +0.8 | none |
| 3 | NIFTY CE | 09:19 | 1 m | base | −0.1 | −0.2 | +0.2 | none |
| 4 | NIFTY CE | 09:21 | 38 m | scaled | +0.1 | −0.2 | +3.1 | none |
| 5 | NIFTY CE | 09:23 | 83 m | scaled | **−6.5** | −7.7 | +3.1 | none |
| 6 | Stock CE | 10:09 | 23 m | base | −1.1 | −1.8 | +0.2 | Active; bought 22 min after the trigger, 9 % below MIA's entry |
| 7 | Stock PE | 10:20 | 49 m | base | −0.8 | −0.9 | +1.9 | none |
| 8 | Stock CE | 10:38 | 116 m | base | +2.3 | −0.4 | +3.2 | Active, never shown in the inbox; 41 min after, 17 % below |
| 9 | NIFTY PE | 10:48 | 9 m | base | −0.2 | −0.3 | +0.7 | none |
| 10 | Stock CE | 10:54 | 25 m | base | −0.5 | −0.5 | +1.2 | Active; T1 already reached (not yet recorded); 21 min after, 16 % above |
| 11 | NIFTY CE | 10:57 | 27 m | base | −0.9 | −1.3 | +0.2 | none |
| 12 | Stock PE | 11:24 | 163 m | base | −0.4 | −0.5 | +0.9 | Active; 55 min after, 7 % below |
| 13 | NIFTY PE | 11:31 | 57 m | scaled | +1.9 | −0.6 | +5.2 | none |
| 14 | NIFTY PE | 11:32 | 52 m | scaled | +2.1 | −0.2 | +7.8 | none |
| 15 | NIFTY CE | 12:28 | 77 m | scaled | **+8.5** | −0.8 | +11.5 | none |
| 16 | NIFTY CE | 12:30 | 97 m | scaled | −0.2 | −3.9 | +8.6 | none |
| 17 | NIFTY PE | 14:08 | 5 m | scaled | −0.9 | −2.4 | +0.1 | none |
| 18 | NIFTY CE | 14:13 | 48 m | scaled | **−3.1** | −3.2 | +0.8 | none |
| 19 | NIFTY CE | 14:29 | open | scaled | open −1.5 | −1.8 | 0.0 | none |
| 20 | NIFTY CE | 15:12 | open | scaled | open −0.2 | −0.1 | +1.2 | none |

- 4 of the 5 stock legs were on MIA idea contracts, all while the idea was active: 1 winner, 3 losers, +0.3
  R_limit together. MIA's own one-lot lifecycle result on the same four ideas was −₹4,553.
- 15 of 20 legs were NIFTY options expiring the next day. MIA had no idea for NIFTY. Its staged rule needs at
  least 2 days to expiry for an index contract, and its plan named the following week's contracts.

### 4.2 Timing, holding and exits

- Entries on MIA contracts came 21–55 minutes after MIA's trigger, at prices from 17 % below to 16 % above MIA's
  entry. One was bought after MIA's T1 had been reached but before the system recorded it (F1).
- Holding time, closed legs: median 48 minutes (1–163). Winners median 52 minutes, losers 27 minutes.
- MIA TARGET_1 alerts on 4 legs: exits at or above the at-entry T1 on 3, below it on 1.
- MIA's trailed stop was followed to the exact price once. It was hit while the leg was open on two legs; on one
  of them the Tracker had already discarded it (F5).
- 7 of 20 sell orders were at round prices.

### 4.3 How the alerts behaved

| Alert | Sent | Finding |
|---|---|---|
| LIMIT_STOP_ADVISED | 31 | One at the open of 19 of 20 legs, because every position exceeds the limit at one unit, plus 12 on adds. 31 % of all personal alerts. Noise. |
| LIMIT_LOSS_EXIT | 9 | 3 false (true open loss 0.5× the limit, zero, and a profit). 2 late against the 1-minute candles: 5 minutes, and 46 minutes although the premium stayed below the level for four full minutes. 1 duplicate. 3 sound. |
| STOP_HIT | 1 | False: the stop was priced from an average belonging to earlier trades in the same contract. It also switched off limit checks for a leg that was then scaled up five more times. |
| STOP_NEAR | 6 | One was followed a minute later by the Tracker discarding that trailed stop when size was added. |
| TARGET_1_HIT | 4 | Lags against the first 1-minute touch: 0.7, 9.8, 9.8 and 81 minutes (a one-minute spike never seen). The target moved up on two legs when size was added. |
| TRAIL_MOVED | 10 | Stops were moved **away** from the price on 5 legs when size was added (7 downward moves). |

Followed or not: an EXIT alert was acted on within 10 minutes on 2 legs. On the largest loser the position was held
32–40 minutes after a valid EXIT alert; the loss grew from 2.5 R_limit at the alert to 6.5 R_limit at the exit. The three false EXIT alerts were not acted on. One of them was on the day's best trade.

The Tracker saw each new position 3–59 seconds after the fill (median 28 s).

### 4.4 If the verdict had been followed mechanically (hypothetical)

| Version | Rule | Day result, R_limit (gross, open legs at the last price) |
|---|---|---|
| Actual | — | +1.65 |
| H-correct | Exit the leg when its open loss first reaches the per-trade limit, computed from the true average | **+8.8** |
| H-as-delivered | Exit at the price and time of each EXIT / STOP_HIT alert the Tracker actually sent | **−0.25** |

H-correct stops 7 legs at −1 R_limit each and touches no winner (the worst open loss of any winning leg was 0.84
of the limit). H-as-delivered gains on 7 legs and loses 9.0 R_limit on one: the false EXIT on the best trade.

The limit rule, computed correctly and on time, was worth about +7 R_limit on this day. As delivered it would have
been worse than what the user did. BOOK and TIGHTEN are not simulated: BOOK is a partial exit and the verdict is
never stored.

### 4.5 Over-trading indicators and limits

| Indicator | Observed | Configured (`risk.yaml`; applies to MIA ideas, not checked on personal trades) |
|---|---|---|
| New legs | 19 (+1 carried); 35 buy orders | `max_trades_per_day: 2` |
| Buy orders per hour (09:15 onward) | 6, 7, 6, 2, 7, 4, 3 | — |
| Positions open together | up to 5 legs | `max_open_trades: 1` |
| Consecutive losing closes | 6 (10:31–11:24), then 4 (14:07–15:01) | `max_consecutive_losses: 2`, 30-minute cooldown |
| Same contract re-entered | one contract in 5 legs, one in 3, two in 2 | — |
| Direction changes on NIFTY | 6 | — |
| Adds to an open leg | 16: 15 above the running average, 1 below it (after two EXIT alerts) | — |
| Rule-stop risk of a one-unit position | 1.6×–3.5× the per-trade limit on all 20 legs | 1× |
| Rule-stop risk at the largest size | up to 12× | 1× |
| Worst realised losses | 6.5×, 3.1×, 1.1× the per-trade limit | 1× |
| Daily limit | passed 10:23 (open included), 10:46 realised at 2.7×; trough 4.2× | 1× |
| Activity after the realised breach | 12 new legs, 25 buy orders | — |

Two facts that qualify the table:

- The legs opened after the daily-limit breach made +6.2 R_limit closed, almost all from one trade. The day ended
  positive only because trading continued past the limit. That is one observation, not evidence about the limit.
- For next-day-expiry NIFTY options the per-trade limit equals about 23 premium points at one unit, 11.5 at two
  and 7.7 at three. The median 1-minute range of the contracts traded was 6–8 points (p90 10–14). At two or more
  units the limit stop sits inside ordinary one-minute movement.

Adds: the best trade (8.5 R_limit) came from adding into a rising position. Three other legs were +3.1, +3.1 and
+8.6 R_limit at their best and closed at +0.1, −6.5 and −0.2 after adds near the top had raised the average.

### 4.6 The two positions open at the close

Both are NIFTY calls expiring Tue 6 Oct, both scaled, both below their true average at the last price (−1.5 and
−0.2 R_limit).

- Premium at risk: 21.6× the per-trade limit, 12.9× the daily limit.
- Time value is 35 % of that premium (7.6× the per-trade limit) and is zero at expiry.
- Break-even at expiry needs NIFTY 0.17 % and 0.30 % above Monday's close. An unchanged NIFTY close on Tuesday
  gives about −9.2 R_limit. Both expire worthless 0.47 % below Monday's close.
- The Tracker shows a wrong average and a wrong stop for both (F2), and it checks prices only in market hours. An
  opening gap arrives with no usable MIA level.

---

## 5. Part C — what went wrong, what to avoid, how to improve

### (i) System faults — wrong, late or noisy output

| # | Fault | Evidence | Proposed change | Validation on more sessions |
|---|---|---|---|---|
| F1 | Idea alerts arrive 8–22 minutes late | 14-minute batch cycle; 9 of 67 legs resolved before the alert; entry at the alert price ₹15,450 worse on 64 legs | Split the slow universe scan from a fast loop (≤ 60 s) over contracts already at WATCHLIST / IDEA. Record `recorded_at` on every event. Show the price now; do not say "enter now" past T1, at the stop or beyond the chase limit. | p90 latency ≤ 90 s and no leg resolved before its alert, over 5 sessions. |
| F2 | Personal entry, exit and P&L use Kite's day-average price | Wrong entry on 8 of 20 legs (every re-entry), wrong exit on 6 of 18, displayed closed P&L 3.3× the true figure, sign wrong on 2 legs, 2 intraday legs flagged "carried" | Build each leg from fills (Athena already stores them) or from buy/sell quantity-and-value deltas between polls. | Tracker leg P&L equals the fills P&L exactly for 5 sessions; a unit test replays a five-re-entry sequence. |
| F3 | Alerts computed from the wrong basis | 3 of 9 EXIT alerts false; 1 false STOP_HIT that silenced a leg scaled up five more times; H-as-delivered −0.25 against H-correct +8.8 R_limit | Follows from F2. A STOP_HIT must not switch off limit checks. | Replay of the day's fills: no EXIT while the true open loss is below the limit. |
| F4 | The price used for personal alerts lags | EXIT 46 minutes late; T1 10 minutes late twice; one T1 touch never seen. The Tracker reads `last_price` from the positions call once a minute | Use quotes or the WebSocket, or test levels against 1-minute candle highs and lows. Stamp each alert with the age of its price. | Alert time minus first 1-minute touch: p95 ≤ 90 s. |
| F5 | Adding size moves the stop away and shifts the targets | 5 legs, 7 downward stop moves; a trailed stop discarded 3 minutes before it broke | A stop never moves away from the price. Targets stay fixed for the leg unless the user resets them. | Count of stop moves away from price per session = 0. |
| F6 | Idea records rewritten; expiry notices for activated ideas | 6 ideas rewritten in place; 2 recorded entries that never traded; 33 legs with a voided expiry | Legs are append-only. No trigger from an unfinished candle. No IDEA_EXPIRED after an activation. | Re-running the day up to any earlier time gives the same legs as the full day. |
| F7 | No guidance on the index | 1,702 index decisions, all NO_TRADE with LOW confidence; plan levels never followed up; 15 of 20 user legs were NIFTY | Fix source freshness. Emit alert-only "level broken and held N minutes" events for the plan levels. | A replay of 5 Oct shows a "below the bearish level, held" event near 10:40. |
| F8 | LIMIT_STOP_ADVISED is noise | 31 alerts; fires on every position | Show the limit stop as a field on the card; alert only on EXIT (partly done in `e5ca6aa`). | Personal alerts per leg ≤ 2 on a replay of the day. |
| F9 | Outcomes cannot be computed at the close | No session minute bars on disk; scoreboard "0 labelled"; risk-gate verdict not stored; backtest gate HOLD on 100 % | Archive 1-minute bars for every idea and personal contract at 15:32, then label. Store the risk-gate verdict with the event. | The panel in section 6 is complete by 15:35 with no missing rows. |

### (ii) Rule and strategy weaknesses

| # | Weakness | Evidence | Proposed change | Validation |
|---|---|---|---|---|
| W1 | Reward:risk to T1 is about 0.7 by construction (T1 0.28 ATR, stop 0.44 ATR) | Break-even T1 rate ≈ 59 %; observed 54 % of resolved, 31 % of all; backtest ≈ 52 %. 0 of 67 pass `min_risk_reward: 1.5` | Decide which is right, the levels or the gate. Test T1 at ≥ 1 R and a stop sized to the limit. | T-186 replay on ≥ 20 sessions: expectancy per leg with a confidence interval. |
| W2 | One lot risks about twice the per-trade limit | Median ₹3,162; 1 of 67 within ₹1,500 | Choose strikes or stops so one lot fits the limit, or set the limit to the real per-lot risk. | Share of ideas passing the gate, and their expectancy, on the replay. |
| W3 | Exit management gives winners back | 8 of 18 T1 legs ended ≤ 0 R; lifecycle ₹26,740 worse than a full exit at T1 | Test booking all or half at T1. Test removing the pre-T1 trail. | Same replay, variants on identical legs. |
| W4 | No range-day or time-of-day filter | 12:00–13:30: 2 T1 of 18; CE below the bearish level: 1 of 12; CE bought at the high, PE at the low | Test the hypotheses in 3.11, the index-level one first. | ≥ 20 sessions; keep a filter only if it holds out of sample. |
| W5 | Losers show no progress | Stop legs: median best move 0.13 R; T1 legs: median worst move 0.09 R | Test a no-progress exit (for example 30 minutes without +0.25 R). | Same replay. |
| W6 | What works | 28 of 29 non-activated ideas ended below their entry level | Keep the "premium must trade through" trigger. Find out why one idea traded through and did not activate. | — |

### (iii) Process and discipline observations (facts from the record)

1. 55 orders and 20 legs in one session. 15 legs in next-day-expiry NIFTY options. One contract traded in 5 legs.
2. Every position exceeded the per-trade limit at MIA's rule stop from the first unit. Scaled positions reached
   12× the limit at the rule stop.
3. Two losses, 6.5× and 3.1× the limit, are 65 % of gross losses. On the first, the position was held 32–40
   minutes after a valid EXIT alert. On the second, the alert came 46 minutes late.
4. The daily limit was passed at 10:23 and trading continued. The later legs recovered the loss, almost entirely
   through one trade.
5. The equity peak was 10× the daily limit. 86 % of it was given back by the close.
6. Adds were almost always into strength. The largest win and three of the largest give-backs come from the same
   habit.
7. Winners were held about twice as long as losers.
8. Two positions were carried into expiry day, with wrong levels on the card.
9. Stock trades followed MIA ideas 21–55 minutes after the trigger, at prices far from MIA's entry.

Validation for the process items: the panel in section 6 shows these same numbers every day at 15:35, so the
pattern can be compared across sessions instead of judged from one.

---

## 6. Part D — specification of the "Session outcomes" panel (R-082, T-236)

Goal: at 15:35 the panel shows, without manual work, everything in sections 3 and 4. Computed once by a labelling
job after the 15:32 bar archive; the page reads stored rows.

### 6.1 Table 1 — MIA idea legs (one row per entry leg)

| Column | Content |
|---|---|
| Idea, leg | `idea_id`, `leg_no`, family, underlying, contract, CE/PE, lot size |
| Trigger | `trigger_at` (bar time), `recorded_at` (wall clock), latency in minutes |
| Levels | entry, initial stop, T1/T2/T3, risk per lot ₹, reward:risk to T1 |
| Gates at entry | risk gate verdict and failed checks; backtest gate verdict and codes; regime alignment |
| Delivery | notify flag, inbox status (shown / lapsed / approved), time first shown |
| Market at entry | NIFTY against the plan levels, NIFTY 30-minute drift, minutes since the level broke |
| At the alert | price when recorded, distance from entry %, state (live / already T1 / already stopped) |
| Static outcome | T1_BEFORE_STOP / STOP_FIRST / NEITHER / NO_DATA, first-touch time, minutes to outcome, MFE R, MAE R |
| Lifecycle outcome | exit type, exit time, exit price, R, targets reached, trail moves |
| Money (1 lot) | gross ₹, cost ₹, net ₹ for static and for lifecycle |
| Flags | bars missing, entry never traded, record superseded, duplicate of another family, expiry voided |

Default order: open legs first, then by trigger time, newest on top. One click from a row to its chart.

### 6.2 Summary block for Table 1

- Funnel per family: ideas → watch → entry alert → entered legs → T1 / stop / neither / open.
- T1 rate (of all and of resolved), break-even rate implied by the median reward:risk, net ₹ and R per leg, static
  and lifecycle side by side.
- Breakdowns: family, CE/PE, entry-time bucket, NIFTY position against the plan levels, gate verdict, premium band,
  risk band, immediate vs staged entry.
- Timeliness: latency median / p90 / max; legs resolved before their alert; at-alert result against at-trigger
  result.
- Never-entered ideas: count, and where their premium ended against the entry level.
- Three best and three worst legs. Data-quality line (rows with flags, contracts without bars).
- Rolling comparison with the last 20 sessions once they exist.

### 6.3 Table 2 — personal legs (shown locally only; never exported with figures)

| Column | Content |
|---|---|
| Leg | contract, leg number for the day, first and last fill time, hold |
| Size | fills (time, side, quantity, price), largest size, adds above / below the running average |
| Money | true average entry and exit from fills, gross, charges, net, R_limit |
| Path | MAE and MFE in ₹ and R_limit, peak time, result against the peak |
| MIA link | idea id, idea state at entry, minutes after MIA's trigger, entry against MIA's entry %, MIA levels at entry |
| Alerts | each alert: type, time, price, age of that price, basis average used, valid or not against the fills, lag against the first 1-minute touch, time to the next fill |
| Limits | open loss against the per-trade limit over time, limit breached at, verdict history |

Summary: orders and legs per hour, winners / losers, payoff ratio, share of the result from the largest win and
loss, limit multiples, daily-limit timeline, equity curve with low, high and end, give-back from the peak, positions
open at the close with premium at risk, time value and break-even.

### 6.4 Fields that must be recorded during the session and are missing today

**Orchestrator database**

| Table.column (new unless marked) | Why |
|---|---|
| `idea_events.recorded_at` | Wall-clock time of every event. Today only entry events carry it, inside `detail_json.backtest_gate.evaluated_at`. Exit and expiry events have none. |
| `idea_legs` (`idea_id`, `leg_no`, `entry_at`, `entry`, `stop0`, `targets_json`, `exit_at`, `exit_price`, `exit_type`, `superseded_by`) | Legs are overwritten inside `ideas.payload_json` today (6 records rewritten). |
| `idea_events.leg_no` | Ties exit events to their leg; only IDEA events carry a `cycle` today. |
| `idea_events.detail_json.price_at_record`, `.bid`, `.ask`, `.spread`, `.volume`, `.oi`, `.iv`, `.underlying_spot` | Price and liquidity when the alert was recorded; needed for chase and spread checks. |
| `idea_events.risk_gate_json` (verdict, each check, limits version) | The verdict is computed on read and lost. |
| `idea_events.market_json` (index spot, position against plan levels, 30-minute drift) | Breakdown by market position without a refetch. |
| `idea_outcomes` (`idea_id`, `leg_no`, `outcome`, `first_touch_at`, `mfe_r`, `mae_r`, `gross`, `cost`, `net`, `lifecycle_exit_type`, `lifecycle_net`, `bars_source`, `label_version`, `costs_version`, `flags`) | The labelled result the panel reads. |
| `notification_inbox.idea_id`, `.leg_no`, `.first_shown_at` | Link a card to its leg and measure when the user could see it. Today the idea id is only inside `payload_json`. |
| `index_plan_events` (`session`, `level`, `direction`, `crossed_at`, `held_minutes`, `contract`) | The plan is written once at 09:30 and never followed up. |
| `idea_position_links` (exists, 0 rows) — fill `idea_id`, `position_id`, `link_basis`, `entered_at`, plus new `idea_state_at_entry`, `minutes_after_trigger`, `entry_vs_idea_pct` | Section 4.1's last column, automatically. |

**Tracker database**

| Table.column (new unless marked) | Why |
|---|---|
| `personal_positions.payload.fills` (order id, time, side, quantity, price) | Entry and exit from fills, not from Kite's day average. |
| `personal_positions.payload.leg_entry_price`, `.leg_exit_price`, `.leg_realised`, `.max_quantity`, `.quantity_path` | True leg figures. Today `avg_price`, `exit_price` and `pnl` are day-level values for the contract. |
| `personal_positions.payload.day_buy_quantity`, `.day_sell_quantity`, `.day_buy_value`, `.day_sell_value` at open and at close | Athena's positions response already has `buy_quantity`, `sell_quantity`, `buy_price`, `sell_price`; the Tracker drops them. They allow the leg to be rebuilt even without fills. |
| `personal_positions.opened_at` from the first fill; `opened_at_basis = FILL` | Two intraday legs were flagged `CARRIED_FROM_EARLIER_SESSION`, with no open time. |
| `personal_positions.payload.mae`, `.mfe`, `.peak_at` | Path of the leg. |
| `personal_positions.payload.ltp_at`, `.ltp_source` | Age and source of the price; the positions `last_price` lags. |
| `personal_positions.payload.limit_stop`, `.stop_history` (time, stop, reason) | Stops moved away from the price with no record of why. |
| `personal_events.payload.ltp_at`, `.basis_avg`, `.open_loss`, `.limit_stop`, `.condition_first_true_at` | Whether an alert was valid and how late it was. |
| `personal_verdict_log` (`position_id`, `at`, `verdict`, `stop`, `ltp`) | HOLD / TIGHTEN / BOOK / EXIT is computed on read and never stored, so "was the verdict followed" cannot be answered. |
| `personal_events.acted_at`, `.action` (from the next fill) | Response time to each alert. |
| `personal_day_state` (`session`, `at`, `realised`, `unrealised`, `open_legs`, `open_units`, `daily_limit_breached_at`) | Daily-limit timeline and equity curve. |

**Files**

| Path | Why |
|---|---|
| `replay_lab/data/minute_history/minute/<CONTRACT>_minute.json` for every idea contract and every personal contract, plus the index, written at 15:32 | No session minute bars were on disk; every outcome in this report needed a refetch after the close. |
| `replay_lab/data/live_sessions/<date>/session_log.jsonl`: add `recorded_at` and `price_at_record` per event | The recorder logs inbox lag only for the events that reach the inbox. |

---

## 7. Ten conclusions

1. MIA's option ideas lost on the day in every family: 31 % reached T1 first, against a break-even near 59 %.
2. The loss is built into the levels: reward:risk to T1 is about 0.7 and one lot risks about twice the per-trade
   limit, so the configured risk gate blocks every idea.
3. Entry alerts were recorded a median 15 minutes late. Nine legs were already decided when the alert appeared.
4. MIA's exit management made the result worse than a plain exit at T1 by about ₹27,000 across 67 one-lot legs.
5. The trigger rule works as a filter: 28 of 29 ideas that never activated ended below their entry level.
6. The Personal trades view is wrong for every re-entered contract: closed P&L was shown at 3.3× the true figure.
7. Because of that, 3 of 9 EXIT alerts and the only STOP_HIT were false, and two valid EXIT alerts were 5 and 46
   minutes late.
8. A correct per-trade limit exit would have added about 7 R_limit on the day; the alerts as delivered would have
   cost slightly.
9. The user's result came from one carried position and one pyramided trade; two losses of 6.5× and 3.1× the limit
   and an 86 % give-back from the equity peak took most of it back.
10. None of this can be seen at 15:35 today. The panel in section 6 needs the listed fields and a bar archive at
    the close.
