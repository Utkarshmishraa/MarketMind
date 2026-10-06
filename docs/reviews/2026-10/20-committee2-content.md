# Committee 2 - Education content and UX copy review

Reviewer: independent education-content / UX-copy reviewer (Indian F&O domain). Date: 2026-10-06. Read-only on code.
Scope read in full: `mia/orchestrator/dashboard/coach-content.json`; trigger/limits sentences in `mia/orchestrator/premarket_plan.py`;
banner labels in `alerts-fx.js`; reason strings in `ideas/early_exit.py`; Quote/Sizing lines in `ideas-view.js` and `coach.js`; chips and
tooltips in `picks-panel.js`; Athena `purpose=` lines; all 209 entries of `config/settings_registry.yaml` listed programmatically (about 90 read
closely, every cost, lot-size, ban, limit and early-exit entry included). `plan-panel.js` has no teaching prose beyond "Decision support - not orders".
Disclaimer text in coach-content.json is good (education, not advice).

## Facts verified (no change needed)
| Claim | Result | Source |
|---|---|---|
| Lot sizes NIFTY 65, BANKNIFTY 30, FINNIFTY 60, MIDCPNIFTY 120 (registry `rules.instrument_list`) | CORRECT (effective Jan 2026) | https://fyers.in/notice-board/revision-in-index-derivatives-contracts-lot-size/ |
| STT options sell side 0.15 percent of premium and 0.15 percent on exercise (`rules.costs_stt`) | CORRECT from 1 Apr 2026 (futures 0.05) | https://groww.in/blog/what-is-stt ; https://www.5paisa.com/news/stt-hike-on-fo-to-take-effect-from-april-1-amid-rising-options-activity |
| Brokerage Rs 20 flat per executed options order; 0.03 percent or Rs 20 for intraday equity; GST 18 percent; SEBI fee Rs 10 per crore | CORRECT (Zerodha-style schedule) | https://support.zerodha.com (charges pages) |
| Break-even win rate 1/(1+RR): 1.5 gives 40 percent, 1.0 gives 50 percent | CORRECT arithmetic | - |
| F&O ban: entered at 95 percent of MWPL, lifted at 80 percent, only reducing positions allowed, penalty on fresh positions | CORRECT | https://indiainfoline.com/knowledge-center/derivatives/why-are-stocks-banned-in-f-and-o |
| Early-exit/limits wording matches `risk.yaml` (2 stops in a row, 30 minute cooldown, 15 minute opening window, spread 2 percent) | CONSISTENT today | `mia/config/risk.yaml` |

## MAJOR

**M1. "STOP HIT: exit now" reads as an instruction** (`alerts-fx.js`, events.STOP_HIT.label; also used for TRAILING_STOP_HIT and LIMIT_LOSS_EXIT).
The app is decision support; the exit must be framed as the user's own plan. Also the daily-loss exit shares the label.
Replace: `label: 'Stop level reached: your plan says exit'`.
Add per type (if the label can be set per alert type): TRAILING_STOP_HIT `'Trailing stop reached: your plan says exit'`; LIMIT_LOSS_EXIT `'Daily loss limit reached: your plan says stop for the day'`.
`TARGET_HIT` (same file): replace `'Target hit: consider booking / trailing'` and the detail `T${level} hit: consider booking / trailing` with
`'Target reached: time for the exit you planned (book or trail)'`. "Booking" is jargon for a beginner; say "take profit".

**M2. "A loss bigger than 1 R means the plan was not followed" and "The loss is already inside your plan" are false** (`coach-content.json`, fields `r_so_far.if_bad`, `stop_hit.why`).
Gaps, fast moves, slippage, wide option spreads and costs routinely give a loss beyond 1 R even when the plan is followed perfectly. The text blames the user and hides a core risk (a stop is a trigger, not a guaranteed price).
Replace `r_so_far.if_bad`: `"A loss near 1 R is the plan working. A loss clearly bigger than 1 R can come from a gap, slippage or costs; note it, then check whether you widened the stop or added size."`
Replace `stop_hit.why`: `"The stop is the price at which your idea is wrong. The loss is planned, but the exit price can be worse than the stop in a fast market."`

**M3. Trigger sentences say "if price trades above X then the setup has triggered"** (`premarket_plan.py` `pick_triggers`, line 180) but the pro checklist (`discipline.pro[5]`) and the picks tooltip say a CLOSED 5-minute bar counts, not a wick. The two contradict and the first one teaches wick entries.
Replace the first sentence: `f"If a 5-minute bar closes {side_word} {_fmt(entry)} then the setup has triggered (a brief touch is not enough): stop {_fmt(stop)}"`.
Or, if the rule on a given pick is touch-based, add: `" This pick triggers on a touch, so false breaks are more likely."` Same fix for `scan_triggers` ("If a 5-minute bar closes above PDH ...").

**M4. "Add only to a winner, within the plan" (discipline.mistakes[1].remedy) conflicts with the product** (one lot, max_open_trades 1, "never average down") and encourages pyramiding for a newbie who has not seen a validated edge.
Replace: `"Never add to a loser. Do not add to a winner either until you have a written plan for it; the app sizes for one trade at a time."`

**M5. "The system will not let a thin quote be approved" (quote.if_bad) and "do not look for a way around it" (flags.if_bad) are absolute.** True only while `risk_gate_mode: enforce` and `backtest_gate_allow_override: False`; in `annotate` mode the statement is false and a user may over-trust the gate.
Replace `quote.if_bad`: `"Do not take it. In enforce mode the risk gate also blocks approval; in annotate mode only you stand in the way."`

**M6. Missing essentials a newbie needs before a first trade.** None of the coach text covers: order type, MIS vs NRML, auto square-off, option-buying risk, margin, charges. Add a section `discipline.basics` (or a new "Before your first trade" card) with this ready-to-paste copy:
```
"basics_title": "Before your first trade",
"basics": [
 "An option buyer can lose the whole premium. Most individual F&O traders lose money: SEBI's study of FY25 found about 91 percent did. This tool does not change those odds.",
 "Order types: a limit order sets the price you accept; a market order takes whatever price is there, which can be bad when the spread is wide. Prefer limit orders on options.",
 "MIS is an intraday product and your broker closes it near 3:20 to 3:25 pm, usually with a fee (Zerodha: Rs 50 plus GST per square-off order). NRML keeps the position overnight and needs more care.",
 "A stop-loss order is not a guaranteed price. In a gap or a fast market the exit can be worse than your stop.",
 "Margin: buying an option needs the premium in your account. Check the amount before you place the order.",
 "Charges are paid on every trade, win or lose: brokerage, STT (0.15 percent of premium on the sell side), exchange fees, GST and stamp duty. Keep the cost small compared with your stop.",
 "Never average down. Lot sizes change: check the lot size on the contract before you size anything."
]
```
Sources: https://support.zerodha.com/category/account-opening/getting-started/charges/articles/auto-square-off ; https://moneylife.in/article/91-percentage-of-retail-traders-lost-money-in-derivatives-losses-in-fo-surged-41-percentage-to-rs105-lakh-crore-in-fy25-sebi-study/77613.html . The auto square-off time and fee are broker-specific (UNVERIFIED for the user's broker): word as "check your broker's time".

## MINOR

**m1. Relative-volume threshold is inconsistent**: `rel_volume.good` says "Above 1.0", pro check 3 and Scanner say "2x or more", the engine uses 3.0 (`min_bar_volume_ratio`). Replace `rel_volume.good`: `"1.0 means usual volume. 2 times or more means the stock is in play; below 1.0 the move may be thin."` Also soften `rel_volume.why`: `"Breakouts on heavy volume are often more reliable than on thin volume, though this is a tendency, not a rule."`

**m2. Terms: Approve or "Skip" vs "Reject"** (`READY_TO_DECIDE.next_step` and `sizing.if_bad` say Skip; the tour says Reject). Pick one: `"Approve or Reject"` in the stage text; keep "Skip" only for ideas you never open. Also "stop" vs "stop-loss": keep "stop" everywhere and add once in the glossary: `"Stop (stop-loss): the price where you exit if the idea is wrong."` Define R once in the tour: `"R is the amount you risk on one trade. +1 R means you gained that amount."`

**m3. Risk percent clash**: mistakes[5] says "risk about 2 percent of equity at most" while the real limit is a rupee cap (Rs 1,500) and the common beginner guidance is 1 percent or less. Replace: `"One lot until the setup is validated. Risk 1 percent of your equity or less per trade while learning; your Rs per-trade limit is the hard cap."`

**m4. Partial booking with one lot**: `at_target.why` and `tg_target` say "book part", but the app runs one lot, which cannot be split. Add: `"With a single lot you cannot book part: choose to exit all or to trail the stop."` Also mistakes[8] "partial exits cost an extra order" is fine.

**m5. Hard-coded numbers in teaching text drift from config** (30 minutes, 2 stops, 15 minutes, 1.5, 2 percent spread). Either read from config or add "at the time of writing" and point to Rules and limits: `"Your own limits are on the Rules and limits page."`

**m6. "Look at" ordering for READY stage starts with reward:risk, then stop risk** - fine; but WATCHING `next_step` plus a ranked picks list can feed overtrading. Add to `stages.WATCHING.next_step`: `"Nothing to do yet. Most days only one or two setups are worth taking; skipping a day is a valid result."` and show the daily trade limit next to the picks title.

**m7. early_exit reasons**
- `UNDERLYING_INVALIDATION`: "the idea's premise is broken" is a conclusion. Replace: `"... (5m bar HH:MM): the level your idea depended on has failed on a closed bar."`
- `_cause_near_stop`: "is X% of the initial risk above the stop" hard-codes "above" (right for bought options, wrong for any short equity); use "{above/below}" by `sign`.
- `_cause_time`: "do not carry the trade past it by accident" is good but add "(your broker may square off an MIS position for a fee)".
- Message tail "The rule stop is unchanged." is good; add `" This is a rule-based prompt, not a prediction."`

**m8. Athena purpose lines**: Orchestrator `"Where trade ideas are checked and approved"` can imply the system approves trades. Replace: `"Where trade ideas are checked by the rules and you decide. Look at Active trades first, then the approval queue. Nothing is placed for you."` Others (chart, insight, news, portfolio, settings) are plain and safe. Insight: define OI/PCR once: `"Open interest (OI) is contracts still open; put/call ratio (PCR) compares puts with calls."`

**m9. Registry (Rules and limits) clarity** - sample of 60+ entries
- `how_to_change` on 150+ entries is `Ask Claude: ... (T-187)`. For a beginner reading the page this is developer-speak with an internal ticket id. Replace the shared string with: `"Change through the settings route (validated and logged); ask your developer or Claude. Internal ref T-187."`
- Jargon without a plain line: `rules.min_option_oi` -> `"Open interest (OI) is how many contracts are open. Low OI means few buyers and sellers, so wide spreads and hard exits. Minimum accepted: 500."`; `data.events_fo_ban` -> `"F&O ban list: stocks at 95 percent of the exchange position limit; only closing trades are allowed there. If the list cannot be loaded, stock F&O ideas are blocked."` (replace "fail closed"); `rules.option_guide_plan` "theta cost horizon" -> `"Time decay (theta) is the premium lost to time. This sets the minutes used to estimate it."`; `ops.backtest_stats`, `ops.selection_model`, `ops.validation_*` ("bootstrap", "walk-forward", "logistic_l2") are research settings: add `"Research setting: no need to change it for trading."`
- `rules.costs_exchange` `ipft_rupees_per_crore: 0.01` looks wrong: IPFT on NSE options is Rs 50 per crore of premium (Zerodha support page, via search, https://support.zerodha.com/category/account-opening/charges-at-zerodha/statutory-and-exchange/articles/ipft-charges). Effect on a typical trade is about a rupee, so MINOR; owner should verify against the current NSE circular (UNVERIFIED beyond the broker page).
- `rules.indicator_set` interpretations contain corrupted characters ("price above VWAP � intraday buyers...") - encoding bug visible to users; fix to "-" or an en dash. The Bollinger text `"price near lower band with RSI oversold -> potential long"` is a signal-like suggestion; replace with `"Price near the lower band with a low RSI shows a stretched move; it is context, not a buy signal."` Supertrend note "Most reliable when combined with EMA alignment" is an unsupported claim: change to `"Often used together with EMA direction."`
- `limits.lots`: "1 lot" statements fine. `alerts.forwarding` copy is accurate and safe.

## NOTES
- **N1 (query for owner)**: `reward_risk` copy says "(to Target 1)" and examples at 1.5 = 40 percent, but `rules.option_idea_levels.targets_r` starts at 1.0, so Target 1 may be 1.0 R (break-even 50 percent) while `min_risk_reward` is 1.5 "to T1". Confirm what T1 is for option ideas, and make the chips and the 40 percent example match. Not tuned here.
- **N2**: Weekly expiry day: NSE moved NIFTY weekly expiry to Tuesday from Sept 2025 and the app mentions "expiry day" only generically; no incorrect day is stated. Keep it that way, or read it from the contract (UNVERIFIED current exchange schedule).
- **N3**: Picks chips are well framed: "UNPROVEN selection", "UNCALIBRATED", "Decision support - not orders", SIMULATED banner, "do not treat the rank as validated" are accurate and should stay. `score` copy "not a probability of winning" is good.
- **N4**: No Kelly or fractional-Kelly text exists in the reviewed user-facing files (only in `risk_budget.py/yaml` and Athena sizing code); if added later, state "Kelly overstates safe size; use a small fraction" and do not show it to beginners.
- **N5**: `discipline.pro[3]` spread "under about 1 to 2 percent of the premium" matches `risk.yaml` `max_bid_ask_spread_percent: 2.0`, but many stock options trade wider; add "index options are usually tighter".
- **N6**: Opening quiet window: 15 minutes (09:15-09:30) in coach and `risk.yaml`; opening-range definition for ideas is 30 minutes (`opening_range_minutes`). Both are correct but different; add one line: `"The opening range used for levels is the first 30 minutes; the no-new-entry window is the first 15."`
- **N7**: The disclaimer should also appear on Learn mode's first open, plus a one-line SEBI-style statement: `"MIA is a decision-support tool, not a SEBI-registered investment adviser. You make and own every trade decision."` (wording to be confirmed by whoever owns compliance; UNVERIFIED legal sufficiency).

## Verdict
Safe in intent (no promises of profit; no engine edge is claimed; unproven labels are prominent). Fix M1-M3 before the next release because they affect behaviour at the moment of a stop, a target or a trigger; M4-M6 before a beginner uses it unsupervised.
