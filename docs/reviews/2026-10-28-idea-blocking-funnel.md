# Why ideas get blocked, and what to do about each check (28 Oct 2026, READ-ONLY)

Owner 28 Oct: "check why ideas are getting blocked and how we can optimise them". Analysis only: no code, config,
board or commit change; no Kite call, no secret read; live reads were GETs through the front door
(http://127.0.0.1:4000/mia-backend/orchestrator/...). Decision support only: nothing here places, modifies or cancels
an order, and nothing recommends weakening the no-orders or read-only rules.

**Read the numbers as a small sample.** It covers 9 sessions (15, 16, 19, 21, 22, 23, 26, 27 and 28 Oct; 20 Oct had no
ideas), and most "after" results are paper fills. Every threshold named here is UNCALIBRATED or UNVALIDATED unless the
table says otherwise. No proposal below is a validated rule. Each one needs the pre-registered replay or forward-paper
evidence named in its row.

## 0. Sources and method

| Source (GET) | Used for |
|---|---|
| `/api/orchestrator/ideas?mode=live&session=D&events=full` (paged by `offset`) | 1,068 ideas with every event: backtest verdict and hold, entry evidence (`risk_gate_at_entry`, `intraday_regime`, `side_cap`, `direction_conflict`), `silent_reasons`, missed or late detection, end reasons |
| `/api/orchestrator/session-outcomes?date=D` | per-idea outcome (T1 first / stop first / expired / open / not entered), R, the journal (inbox status of each card, the first-shown quote) |
| `/api/orchestrator/paper-ledger/sessions/D` (LIVE) | paper net R and rupees per idea, 1 lot after costs (card entry, fallback slippage). **The common basis used for every comparison in section 3** |
| `/api/orchestrator/paper-ledger/sessions/D?kind=HELD`, `/paper-ledger?kind=HELD` | the held-idea counterfactual track (T-1588): recorded ask at the trigger, recorded bid at the exit. A harsher fill basis |
| `/api/orchestrator/inbox?status=APPROVED`, inbox counts | the 7 approvals with their risk-gate snapshot. Inbox totals: HELD_BACKTEST 1,732, LAPSED 1,650, ALERT_ONLY 661, APPROVED 7 |
| `/api/orchestrator/alert-review/board`, `/family-evidence` | tag cross-checks and the family edge verdicts |
| `mia/config/risk.yaml`, `mia/config/ideas.yaml`, `mia/config/settings_registry.yaml`, the code under `mia/orchestrator/ideas/` | thresholds, their status, routing precedence, segment coverage |

Each idea was given ONE funnel stage, in the order the code routes it (`ideas/store.py` save loop):
1. Was it never triggered?
2. Late detection (`missed_entry`, T-1339)?
3. Backtest hold (`backtest_hold`, mode `enforce_negative` since 22 Oct ~15:00)?
4. Against the intraday regime (`intraday_regime.held`, on since 26 Oct 12:32)?
5. Side cap (`side_cap.capped`, since 26 Oct 12:32)?
6. Paper only (26 Oct 12:27 to 27 Oct 09:35)?
7. Silent (`notify:false`, min_score)?
8. Otherwise it reached the Desk as approvable: approved, or lapsed after 30 minutes.

Section 3 also tests every check **independently**, because the checks overlap heavily.

## 1. Funnel

### 1a. Per family (9 sessions, 1,068 ideas)

| Family | Created | Approach-only, lapsed | Cancelled (underlying invalidation) | Withdrawn (re-derived) | Never triggered (expired) | **Triggered** | Late detection | **Backtest hold** | Against regime | Side cap | Paper only | Silent min_score | Routed to another idea's contract (dup) | **On Desk, lapsed** | **Approved** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| STAGED_BREAKDOWN (stock PE) | 505 | 38 | 59 | 5 | 130 | 273 | 16 | 128 | 0 | 1 | 1 | 0 | 8 | 119 | 0 |
| STAGED_BREAKOUT (stock CE) | 347 | 51 | 27 | 6 | 41 | 222 | 15 | 119 | 1 | 0 | 0 | 0 | 0 | 86 | 1 |
| INTRADAY_BREAKDOWN (stock PE) | 93 | 0 | 0 | 0 | 0 | 93 | 8 | 32 | 1 | 0 | 1 | 0 | 7 | 43 | 1 |
| INTRADAY_BREAKOUT (stock CE) | 34 | 0 | 0 | 0 | 0 | 34 | 1 | 12 | 5 | 2 | 0 | 0 | 1 | 11 | 2 |
| BREAKOUT (equity cash) | 46 | 0 | 0 | 0 | 0 | 46 | 0 | 0 | 2 | 0 | 0 | 17 | 0 | 27 | 0 |
| PULLBACK (equity cash) | 33 | 0 | 0 | 0 | 0 | 33 | 1 | 0 | 4 | 0 | 0 | 16 | 0 | 12 | 0 |
| INDEX STAGED_BREAKDOWN (NIFTY / BANKNIFTY PE) | 7 | 1 | 1 | 0 | 0 | 5 | 0 | 4 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| INDEX STAGED_BREAKOUT (CE) | 3 | 1 | 1 | 0 | 0 | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| **All** | **1,068** | 91 | 88 | 11 | 171 | **707** | 41 | **296** | 13 | 3 | 2 | 33 | 16 | **299** | **4** |

### 1b. Per session

| Session | Created | Not triggered (all four kinds) | Triggered | Late | Backtest hold | Regime | Side cap | Paper only | Silent | Dup | On Desk, lapsed | Approved |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 15 Oct | 107 | 37 | 70 | 0 | 0 (shadow) | - | - | - | 8 | 0 | 62 | 0 |
| 16 Oct | 112 | 28 | 84 | 0 | 0 (shadow) | - | - | - | 11 | 0 | 73 | 0 |
| 19 Oct | 22 | 0 | 22 | 0 | 0 (shadow) | - | - | - | 2 | 0 | 20 | 0 |
| 21 Oct | 22 | 0 | 22 | 0 | 0 (shadow) | - | - | - | 3 | 0 | 19 | 0 |
| 22 Oct | 211 | 98 | 113 | 3 | 0 (switched 15:00) | - | - | - | 2 | 14 | 94 | 0 |
| 23 Oct | 235 | 82 | 153 | 20 | 112 | - | - | - | 0 | 2 | 19 | 0 |
| 26 Oct | 122 | 61 | 61 | 0 | 52 | 0 | 0 | 2 | 1 | 0 | 6 | 0 |
| 27 Oct | 108 | 23 | 85 | 10 | 64 | 1 | 2 | 0 | 3 | 0 | 5 | 0 |
| 28 Oct | 129 | 32 | 97 | 8 | 68 | 12 | 1 | 0 | 3 | 0 | 1 | 4 |

What it shows:
- **Since 23 Oct, the Desk receives almost nothing approvable.** 396 triggered ideas over 23-28 Oct gave 37 approvable
  entries (31 lapsed, 2 routed to another idea, 4 approved).
- **Before 23 Oct, approvable ideas went unused.** 268 approvable entries lapsed unapproved (the owner was not taking
  option cards), so the lapse, not a check, was the stage that dropped them.
- **Of the 223 triggered option ideas since 26 Oct, only 11 passed all of: backtest hold, regime, side cap.** The
  overlaps:
  - 98 were held by the backtest gate alone.
  - 56 were held by backtest and also side-capped.
  - 43 were held by backtest and also against the regime.
  - 13 were blocked by regime and/or side cap only, without a backtest hold.

### 1c. Top blocking reasons (ideas; one idea can carry several)

| # | Reason | Ideas | Where it acts | Gate or label |
|---|---|---|---|---|
| 1 | Backtest verdict HOLD with expectancy after costs < 0 (`enforce_negative`) | **461** (322 after the trigger, 139 already at the card stage) | entry events (WATCHLIST / IDEA / ACTIVATED / NEW_IDEA) | gate (approvable only with an override reason) |
| 2 | On the Desk but not approved within `monitoring.approval_lapse.after_activation_minutes: 30` | **299** | inbox | lapse (owner action) |
| 3 | Setup never triggered: approach-only 91, never reached the entry 171, cancelled on underlying invalidation 88, withdrawn when re-derived 11 | **361** | idea lifecycle | rule outcome (not a check) |
| 4 | Static reward:risk (T2 basis) below 1.5 | **752** | every card | **label only** (`non_blocking_checks`) |
| 5 | Side cap, 4th or later same-side open option idea | 89 flagged (only 3 blocked first, the rest were already held) | first entry event | gate (information only, never approvable) |
| 6 | Against a fresh intraday NIFTY regime | 70 flagged (13 blocked first) | entry events | gate (information only) |
| 7 | Late detection: entry found more than 900 s after its bar closed (`monitoring.max_entry_age_minutes: 15`) | 61 flagged (41 first) | entry events | gate (shown once as information) |
| 8 | Duplicate contract: T-1315 / T-1352 routing to the idea that already holds the contract | 39 ideas carry `duplicate_option` silent events; 16 had no own entry card | save loop | routing |
| 9 | Silent: below min_score (equity cash) | 33 | save loop | routing |
| 10 | Liquidity THIN at the first-shown quote | 41 of the 52 cards that recorded one | Desk card | label at display, BLOCK at approval (overridable) |
| 11 | Paper only (owner switch, 26-27 Oct) | 19 option entries on 26 Oct (17 of them also held); 2 blocked first | Desk | gate (owner switch) |

The backtest verdicts themselves: **every one of the 680 verdicts on triggered ideas was HOLD (0 ELIGIBLE).** The reason
codes were:
- 715 REGIME_INELIGIBLE, 601 MODELLED_SCREEN_ONLY, 530 UNPROVEN_FAMILY, 378 DIRECTION_FILTER_DISAGREES, 299 NOT_CERTIFIED.
- About 250-270 each of T_STAT / CI / T1_RATE / DRAWDOWN / COST_STRESS / WALK_FORWARD fails.
- 236 NEGATIVE_EXPECTANCY.
- Data defects that also produce HOLD: **227 CONFIG_VERSION_MISMATCH, 70 NO_CACHE, 70 VIX_UNAVAILABLE**, 84
  NO_COMPLETE_RUN, 32 NO_CELL.

`enforce_negative` routes a verdict only on its expectancy figure. So these data-defect HOLDs went to the Desk as
"unknown", not as held.

### 1d. Checks whose blocks cannot be counted from the read APIs (gap)

- **Before creation:**
  - The staged strike chooser's NO_LIQUID_STRIKE (T-2013; kept only in the service's in-memory
    `state.strike_liquidity.refused`; `/ideas/status` does not expose it).
  - `max_ideas_per_side: 2`.
  - The index watch conditions (prev-day extreme / 15-minute hold / 09:45-14:30 window, already flagged in the 26 Oct
    review section 4).
  - None of these is persisted, so "how many ideas T-2013 stopped" is unknown.
- **At approval:** the risk gate's quote checks (`bid_ask_spread`, `option_volume`, `option_oi`, `premium_chase`,
  `quote_vs_levels`, `fo_ban`, `market_session`, `last_entry_time`) run only when someone opens or approves a card.
  For 1,068 ideas there are exactly 7 recorded verdicts (the approvals). One of them (ASIANPAINT 2240PE, 26 Oct) was a
  BLOCK on OI 190 < 250, overridden. The static stamp at entry has `last_entry_time` FAIL on 1 idea and `fo_ban`
  UNAVAILABLE on 1,307 of 1,403 stamps (static stamps never load the ban list).
- **Conclusion:** the approval-time risk gate has not been the binding constraint. The ideas never got that far.

## 2. Where each threshold comes from, and which checks overlap

| Check (file.key) | Value | Registry status / enforcement | Basis stated in the code or config | Primary source? |
|---|---|---|---|---|
| Backtest gate mode | `risk.yaml backtest_gate.mode` enforce_negative | NOT_APPLICABLE / ENFORCED / USER | owner decision T-1357, 22 Oct | owner decision |
| Backtest gate thresholds | min_trades 200, min_sessions 40, min_t_stat 3, break-even T1, CI low >= 0, stress, max_drawdown_r 9, WF share 0.5 | UNCALIBRATED / ADVISORY (`rules.backtest_gate_thresholds`) | D-16. t >= 3 follows Harvey, Liu & Zhu 2016 (RFS 29(1)), cited in `docs/reviews/2026-10/05-trading-domain.md` [R14] and `docs/designs/T-225-backtest-gate.md`. max_drawdown_r 9 is "no primary source" (T-878) | t >= 3 is an academic standard. The rest is house practice |
| historical_expectancy | `idea_gate.min_backtest_trades` 30, `min_backtest_expectancy_rupees` 0 | inside `rules.risk_gate_details` (NOT_APPLICABLE) | "30 = the validation.yaml rule of thumb" | guess / rule of thumb |
| Reward:risk | `entry.min_risk_reward` 1.5, `rr_basis` t2 | **UNVALIDATED / ADVISORY** | "advisor decision" T-349 | guess |
| Premium chase | `entry.max_premium_chase_percent` 10 | UNVALIDATED / ENFORCED | "practitioner convention, no exchange standard" (T-362) | convention |
| Last new entry | `entry.last_new_entry_time_ist` INDEX.close | UNVALIDATED / ENFORCED (row carries the SEBI 15 Oct 2026 CAS circular URL) | NSE/CMTR/73362 s.6.5, NSE/CMTR/74466 (the close is sourced; using it as the last entry is the house's choice) | boundary sourced |
| Spread | `option_quality.max_bid_ask_spread_percent` 2.0 | UNVALIDATED / ENFORCED / USER (PROVISIONAL T-496) | one taped session, 16 Oct | guess, under calibration |
| Option volume | `min_option_volume` 100 | UNVALIDATED / ENFORCED / USER | T-496 PROVISIONAL | guess |
| Option OI | `min_option_oi` 250 lots | UNVALIDATED / ENFORCED / USER | owner trial 24 Oct (500 -> 250), re-score ~3 Nov | owner trial |
| Strike liquidity (creation) | `ideas.yaml strike_liquidity` OI **500**, spread **1.5 %**, premium >= 100 ticks, 3 strikes | UNCALIBRATED / ENFORCED / USER | expert review 26 Oct #3, "no replay" | guess |
| Side cap | `side_cap.max_open_same_side` 3 | UNCALIBRATED / ENFORCED / USER | expert review 26 Oct #6, "risk reduction, no replay yet" | guess |
| Intraday regime hold | `intraday_regime.hold_against` true, max_age 15 min | UNCALIBRATED / ENFORCED / USER | T-1354 / T-2014 | owner preference |
| Late detection | `monitoring.max_entry_age_minutes` 15 | UNCALIBRATED / ENFORCED | T-1339 | guess |
| Approval lapse | `after_activation_minutes` 30 | NOT_APPLICABLE / ENFORCED | "user 9 Oct 2026" | owner preference |
| Expiry | `option_quality.min_days_to_expiry` 1, `staged.stock_min_sessions_to_expiry` 3 | UNCALIBRATED (stock row cites Zerodha's physical-settlement policy) | the 1-day margin is "the house's" (T-878); an expired contract is a fact | partly sourced |
| F&O ban | NSE `fo_secban.csv` | sourced (SEBI/HO/MRD/TPD-1/P/CIR/2025/79; NSE/SURV/71090, in `data.events_fo_ban`) | primary source | **yes** |
| Market session / open | CM_CAS.open | **VALIDATED** (NSE market timings URL) | primary source | **yes** |

Only F&O ban, market session and the expired-contract fact rest on primary sources. Every block that actually
stopped ideas in this window is a guess, an owner preference or house practice: the backtest thresholds, the side cap,
the regime hold, the late-detection window, the lapse, and the liquidity numbers.

**Overlaps (two checks blocking for the same reason):**
1. **Backtest gate vs `historical_expectancy`.** Both read the backtest expectancy after costs, with different minimums
   (200 trades / 40 sessions vs 30 trades) and different layer orders. On the approved cards, historical_expectancy
   FAILed or was UNAVAILABLE while the backtest gate had already held or overridden. `risk.yaml` itself says to drop
   historical_expectancy when the gate enforces (design 3.5); enforce_negative is a holding mode.
2. **Two liquidity rule sets that contradict each other:**
   - `strike_liquidity` (creation) uses OI >= 500 lots and spread <= 1.5 %.
   - `option_quality` (approval) uses OI >= 250 lots and spread <= 2.0 %.
   - The owner's 24 Oct trial lowered OI to 250 for calibration (T-496). T-2013 put 500 back in front of it.
   - So the trial cannot measure 250-499-lot contracts any more.
   - The first-shown THIN label is a third reading of the same quote.
3. **Four checks for "one market bet / wrong side":**
   - The backtest regime cell (REGIME_INELIGIBLE, DIRECTION_FILTER_DISAGREES, the ALIGNED/AGAINST regime key).
   - The intraday regime hold (T-1354).
   - The side cap (T-2014).
   - The direction arbiter (T-1353, off; label only, 3 conflicts).
   - Since 26 Oct, 101 of the 114 ideas flagged by regime or cap were already held by the backtest gate.
4. **Premium floor vs the costs inside the expectancy vs spread %.** All three penalise cheap contracts. The tick floor
   does not bite where NSE's tick is 0.01:
   - It becomes Rs 1, so 14 ideas under Rs 5 still appeared on 27-28 Oct (SUZLON 38CE 1.90, IDFCFIRSTB 73CE 2.29,
     IDEA 13CE 0.32).
   - The 0.32 one kept an older stored contract.
5. **Premium chase vs quote_vs_levels.** Both compare the live price with the card at approval.
6. **Late detection vs the approval lapse vs the expiry windows.** These are three clocks on the same "too old" question.

## 3. Did the blocked ideas win or lose afterwards?

Common basis: the paper ledger (1 lot, after costs, card entry, fallback slippage); triggered option ideas only. Each
check was tested on its own, over the sessions where it existed. "R/idea" = net R per closed idea.

| Check | Blocked: n / closed / wins | Blocked: net R (R/idea) | Blocked: Rs | Passed: n / closed / wins | Passed: net R (R/idea) | Passed: Rs | Reading |
|---|---|---|---|---|---|---|---|
| Backtest: expectancy < 0 (all 9 sessions) | 388 / 267 / 92 | -2.2 (-0.01) | -6,531 | 240 / 146 / 32 | **-35.3 (-0.24)** | -110,114 | blocked ideas did *better* than passed ones; the pass side ("unknown expectancy") leaks |
| ... same, 23-28 Oct only | 314 / 213 | -16.1 (-0.08) | -78,419 | 61 / 37 | -9.2 (-0.25) | -31,021 | same direction |
| ... held ideas on the harsher held-track fills | 184 closed, 68 wins | -21.6 (-0.12) | -103,557 | | | | at tape fills the held set loses: the hold protects money, but not because it picks losers |
| Against regime (26-28 Oct) | 53 / 34 / 8 | -3.6 (-0.11) | -9,491 | 170 / 103 / 30 | -27.0 (-0.26) | -93,383 | no protection shown |
| Side cap (26-28 Oct) | 64 / 40 / 9 | **-11.5 (-0.29)** | -43,295 | 159 / 97 / 29 | -19.1 (-0.20) | -59,579 | blocked the worse ideas (two days only; 27 Oct dominates) |
| R:R (T2) < 1.5 (label) | 483 / 301 / 87 | -51.6 (-0.17) | -166,565 | 145 / 112 / 37 | **+14.0 (+0.13)** | +49,921 | **looks strong, but it is the family.** INTRADAY_BREAKDOWN almost always passes (+29.2 R); the staged families almost always fail. Inside each family there is no gap (STAGED_BREAKOUT: fail +0.01, pass +0.24 on 5; STAGED_BREAKDOWN: fail -0.31, pass -0.97) |
| Premium < Rs 10 (proposal of 26 Oct) | 137 / 98 / 30 | -16.1 (-0.16) | -41,198 | 491 / 315 / 94 | -21.5 (-0.07) | -75,447 | protective on the 26 Oct finding's measure, now over 9 sessions |
| Premium < Rs 5 (about the 100-tick floor at a 0.05 tick) | 57 / 42 / 13 | -7.3 (-0.17) | -36,462 | 571 / 371 / 111 | -30.2 (-0.08) | -80,182 | protective |
| THIN at the first-shown quote | 24 / 17 / 5 | -1.7 (-0.10) | +563 | 7 / 3 / 0 | -2.2 (-0.74) | -9,529 | too few; paper flatters thin books (26 Oct review point 4) |
| Late detection | 40 / 29 / 9 | -1.9 (-0.06) | -7,261 | 588 / 384 / 115 | -35.7 (-0.09) | -109,384 | neutral |
| On the Desk, lapsed (not a check) | 260 / 172 | -16.9 (-0.10) | -34,252 | | | | the owner skipping these cost nothing on paper |

Family totals on paper (triggered, closed):
- **INTRADAY_BREAKDOWN +31.4 R / +106,159 Rs (79).** But +19.9 R of that came on 21 Oct alone (13 ideas, all PE on a
  down day).
- STAGED_BREAKOUT +1.8 R (128).
- INTRADAY_BREAKOUT -8.7 R (25).
- **STAGED_BREAKDOWN -62.2 R / -194,930 Rs (181).**

Index: 10 ideas, 6 triggered; 4 of the 6 closed at a stop (about -1 R each); none won. Equity cash: 79 triggered;
-11.9 gross R on 61 closed (no rupee model); blocked mainly by min_score (33) and the lapse (39).

Answers:
- **Mostly the blocks are not throwing away winners**, because almost everything lost: all option families are
  at-chance or negative (`/family-evidence`: STAGED_BREAKOUT "MEASURED_AT_CHANCE").
- **The backtest hold sorts the wrong way at the margin.** The ideas it lets through, the "unknown expectancy" ones
  (UNPROVEN, no figure, plus data-defect HOLDs), lost about 3x more per idea than the ideas it held.
- **Side cap and the premium floor show the only protective signal**, and both have only 2-9 sessions behind them.
- **The regime hold shows no edge either way.**

## 4. Recommendations per check (owner decides; no strategy invention)

Every row says whether the check is written only for **long options / long equity**, and what its segment-generic
form is for option buying, equity cash, and future option selling and futures.

| Check | Recommendation | Evidence needed before any change | Segment note: today and generic form |
|---|---|---|---|
| **Backtest hold (`enforce_negative`)** | **Recalibrate the routing, not the thresholds.** Today "expectancy < 0" holds and "unknown" passes, and unknown did worst (-0.24 R/idea). Option A: route "unknown / data-defect" the same as negative (held, visible, approvable with a reason). Option B: keep it as is and stop counting the hold as protection. Fix the data defects that create unknowns first (227 CONFIG_VERSION_MISMATCH, 70 NO_CACHE / VIX_UNAVAILABLE) | Held track (T-1588) already pre-registers the test: >= 30 forward sessions per market type, session t >= 2, stressed > 0. Add an "unknown" track beside "held" so both sides of the gate are measured on the same fills | Cells are family x side(CE/PE) x regime, and costs are modelled for **long premium only** (held track: "long premium only, else NOT_MODELLED"). Generic: a cell keyed by instrument (option / future / cash) x position direction (long / short) x delta direction, with a cost model per segment (sell-side STT on premium, margin carry for short options / futures, intraday cash charges) |
| **historical_expectancy** (risk gate, label) | **Merge into the backtest gate**, as `risk.yaml` already says for holding modes: one expectancy figure on the card, not two with different minimums | none (it removes a duplicate display; no routing change) | same as above |
| **Reward:risk >= 1.5 on T2** (label) | **Remove as a check; keep the ratio as a card fact.** It fails 752 of 1,068 by construction (staged targets T2 ~1.3 R) and only stands in for the family. A per-idea R:R adds nothing beyond the family's expectancy | A within-family test on >= 30 closed ideas per side showing R:R separates outcomes (today: none) | `reward_risk.measure` is distance based (T - entry over entry - stop). Generic: side-signed distances (short: entry - T over stop - entry); for short options the reward is capped at the premium collected; for futures and cash it is symmetric. Better: express everything in R and let the expectancy gate judge |
| **Premium floor (T-2013 min_premium_ticks 100)** | **Recalibrate to a cost-based floor**: no idea where round-trip cost (statutory + brokerage + measured half-spread x 2) exceeds X % of 1 R per lot. The tick floor is Rs 1 on 0.01-tick contracts and let 14 sub-Rs-5 ideas through on 27-28 Oct | Pre-registered replay over the R-111 sessions of "cost / R <= X" (X chosen before scoring; the 26 Oct Rs 10 / Rs 5 cut-offs are in-sample) | Written for **long options** (a cheap premium to buy). Generic: cost as a fraction of R works for option buying, option selling (cost vs premium collected / stop distance), futures and cash; no separate premium floor |
| **Strike liquidity at creation (OI 500 / spread 1.5 %)** vs **option_quality at approval (OI 250 / spread 2.0 %)** | **Merge into one liquidity rule set**, read in one place. Decide in T-496 (re-score ~3 Nov) which OI and spread values hold, then the creation filter and the approval check use the same numbers. Persist NO_LIQUID_STRIKE per side / strike (counts, reasons) so the block can be measured | T-496 re-score on >= 5 near-month taped sessions; the stored refusals; the recorded bid at exit (exit spread), never paper fills, because paper flatters thin books | Spread as % of premium penalises cheap long options. Generic: spread in ticks or as a fraction of R (works for futures and cash in bps); OI and volume in lots apply to options and futures; cash uses traded value / impact cost |
| **Premium chase 10 %** | **Keep** (approval-time protection, no evidence against it). Make it side-generic | its own counts once approvals exist (none blocked yet) | Uses the **ask** only (a buyer). Generic: adverse drift from the card entry in R units, side-signed (the bid for a sell) |
| **Side cap 3 per direction** | **Keep for now** (the only protective signal besides the floor: -0.29 vs -0.20 R/idea); **recalibrate** after the held track grows. Count held ideas in the evidence, not only in the slot | >= 20 sessions comparing capped and uncapped on the same fills; the 3 vs 2/4/5 sweep pre-registered | `direction_arbiter.direction` is already side-aware (a sold CE counts bearish). But the cap applies only to kind OPTION. Generic: count net delta direction across options, futures and cash ideas |
| **Intraday regime hold** | **Merge** with the backtest gate's regime alignment (one "wrong side of the market" rule) and recalibrate. It blocked 70, did not separate (-0.11 vs -0.26), and overlaps the gate's REGIME_INELIGIBLE / DIRECTION_FILTER_DISAGREES. Note the 26 Oct finding: the 5-minute regime flips; a session reference (NIFTY vs open / VWAP) separated better on one day | Replay of "5-min regime" vs "session open / VWAP" alignment over >= 20 sessions (R-111 lever O) | Uses the side-aware direction (generic for option buying and selling and futures); cash short is not offered (T-871) |
| **Direction arbiter** (off, label) | **Keep off / merge** into the regime-alignment rule above | none | side-aware |
| **Late detection (15 min)** | **Keep; recalibrate** to the family's bar size (a 15-minute old 1-minute setup is not the same as a 5-minute one). It was neutral (-0.06 vs -0.09) | latency histogram per family plus the alert-review LATE / VERY_OLD_ENTRY tags at n >= 30 | generic |
| **Approval lapse 30 min** | **Keep** (owner process). On paper the lapsed ideas lost -0.10 R/idea: skipping cost nothing | none | generic |
| **Never triggered / cancelled on underlying invalidation** | **Keep**. Not a check, the rule working. The T-1350 premium-below-stop cancel stays off (separate study) | T-1350 re-score over 10+ sessions | generic |
| **Paper-only switch** | **Keep as an owner switch** (off since 27 Oct 09:35) | owner | applies to OPTION ideas only |
| **F&O ban, market session, expiry, last entry time** | **Keep** (primary-sourced facts). Fix the static entry stamp: it shows fo_ban UNAVAILABLE on 1,307 / 1,403 stamps, which reads like a block on every card | none | generic. A ban period allows only position-reducing trades, which also blocks new short options and futures |
| **Silent min_score (equity cash)** | **Keep**; record its count per session on the funnel read | n >= 30 silent vs shown cash ideas | cash only today |
| **Duplicate contract routing (T-1315 / T-1352)** | **Keep** (one live idea per contract) | none | generic |

Three changes would make this funnel measurable every day. None loosens anything.
1. **Persist the pre-creation refusals** (NO_LIQUID_STRIKE, max_ideas_per_side, the index watch conditions) per session.
2. **Store the approval-time risk-gate verdict once per entry card at first display**, so its blocks can be counted even
   when nobody clicks approve.
3. **Add a funnel read** (created -> each check -> Desk -> approved / lapsed) that reuses the precedence of section 0.

Each one is a ticket for the lead, not code in this review.

## 5. Limits

- Nine sessions. The paper ledger fills at the card entry with fallback slippage. The held track fills at the recorded
  ask / bid and loses more (-21.6 R vs -15.1 R on the same 184 held ideas).
- Rupee totals follow lot size; read R.
- Open ideas (37 on 28 Oct) have no result yet.
- Equity cash has no rupee model in session outcomes.
- The regime and side-cap comparisons rest on 26-28 Oct only.
- The "against regime" flag is the gate's 5-minute snapshot at the alert.
- Approval-time quote checks are not observable (section 1d), so their protective value is unmeasured, not zero.
