# Orchestrator desk: trader / risk-manager review for the 8 Oct session

Date: 7 Oct 2026 (early morning IST). Reviewer: Claude subagent acting as an index/stock F&O intraday trader and risk
manager (read-only; no files other than this one written, no services touched, no Kite).
Scope: MarketMind `product-review-2026-10` @ `bc562e9`. Preview of the current tree: `http://localhost:8101/dashboard`
(empty temp data, SHADOW, market CLOSED at 03:01 IST, two seeded NIFTY 13 Oct weekly CE positions) and
`http://localhost:3990/orchestrator`. Code read: `mia/orchestrator/dashboard/{ideas-view,alerts-fx,alert-acks}.js`,
`alerts-fx.css`, `mia/orchestrator/ideas/{messages,lifecycle,options,picks,risk_gate}.py`,
`mia/orchestrator/{alert_budget,alert_history}.py`, `mia/config/{alerts,early_exit,risk,guardrails,ideas,picks}.yaml`,
`docs/designs/T-360-session-schedule.md`, `athena/app/client/lib/market-display.js`.
Limits: no live or replayed alert flow was exercised in the browser (empty data), so feed behaviour for targets / stops /
cap is from code reading. Exchange rules are taken from the circulars T-360 cites; I did not re-open them.

## 1. The two-second test

What works: open trades sit top-left in an outlined "ACTIVE TRADES" box with LTP, current stop and T1; the guided tour
says "look here first"; CRITICAL stops are never grouped, snoozed or capped and get a sound with a 60 s gap; the
"Alert load GREEN · 0 in 10 min" meter is a good flood indicator; SHADOW / "Telegram forwarding OFF" / "not orders"
chips are visible.

What fails the two-second test:
- **The most important warning on screen renders green.** The STALE PRICE banner ("stop and target are NOT being
  watched") is drawn with a green border, green fill and a green "NOTE" pill (screenshot, 1600x1000). Green on this
  desk means target/good. Cause: `alerts-fx.js:323` sets `data-sev` to `'good'` for every non-critical banner, and the
  base `.fx-banner` style in `alerts-fx.css:23-24` is the green token.
- It also fires while the market is CLOSED (03:01, "CLOSED" chip next to it): `alerts-fx.js:93` does not check the
  session. Out of hours it is noise; in hours the colour understates it.
- Counts disagree: the feed header says "Alerts · 1" while the body says "2 info events" and the banner shows two rows
  (`ideas-view.js:2196` counts summary rows, not alerts).
- A held position card shows `HOLD` and directly under it "Risk at stop ₹18,270.2 · budget ₹1,500 · 0 lot(s) fit ·
  SKIP SIZE" (`ideas-view.js:497-499`). For a trade already open, "SKIP" next to "HOLD" is a contradictory instruction.
  The header also says "open P&L ₹0" while the card shows "(-0.1%)" (LTP 240.00 vs avg 240.27, about -₹70).
- At 1600 px the header row runs off the right edge (Learn ON / menu clipped).

Colour coding in the feed itself is consistent (`ideas-view.js:2113-2120`: stop/exit/loss red, target green, other
ACTION yellow, INFO neutral). The banner is the exception.

## 2. Alert wording

Good: every card carries "RULE-MATCH (unproven)", "Your decision", "no orders placed", SEBI loss statistic, both-sided
"if target / if stop" arithmetic, "check the live price first", and the T-361 "moved since trigger" figure. Nothing
reads as a guarantee. Kite symbol format (`NIFTY26O1322600CE`) and the weekly display name ("NIFTY 13th w OCT 22600 CE",
13 Oct 2026 = Tuesday) are correct; weekly vs monthly is derived from the tradingsymbol pattern
(`market_contracts/kite_names.py:90`), which is the right source.

Problems:
- **"If you buy: X above ₹Y (limit)" / "use LIMIT orders"** (`messages.py:125`, `:130`). A buy *above* the current
  premium is a stop-limit (Kite "SL") order with trigger Y. A plain LIMIT buy at Y while LTP < Y fills immediately at
  the lower market price, i.e. before the setup confirms. This is the one line a trader may copy straight into the
  order window.
- **Index levels printed in rupees**: "Invalidation: NIFTY below ₹22,700", "approaching its previous-day high ₹X",
  "Spot ₹X" (`messages.py:81-82`, `:111-112`, `:119`, `:143-144`, `:227-228`). On the same card the premium is also ₹.
  Under pressure a trader can read the underlying level as the premium stop. `render_index_levels` (`:153-171`)
  already prints plain points; do the same here.
- **Horizon labels contradict intraday-only.** `lifecycle.py:12-13`: "Flash Trade (0-10 days)", "Short Term (1-3 months)",
  "Options (until targets, stop or expiry week)"; `ideas.yaml:27-37` (`max_sessions: 10 / 63`) and `:44`
  (`exit_days_before_expiry: 2`); CONVERTED says "the idea continues as Short Term. Your decision whether to hold"
  (`messages.py:205-212`); "Expiry-week exit" (`:239-240`). No card says INTRADAY or gives a square-off time. On a desk
  that must not carry overnight, these cards invite carry.
- **"DO NOT CHASE" is time-based, not price-based** (`athena/app/client/lib/market-display.js:13,19`): a trigger 16 min
  old gets "DO NOT CHASE" even if the premium is still at entry; a 2-minute-old trigger already 20% through entry gets no
  caveat. The approval gate already has the right measure (`risk.yaml:20` `max_premium_chase_percent: 10`). The
  date-only fallback there also assumes 15:30 (`:10`).
- Early-exit label "acting on every warning lost R in MIA's study" (`alerts-fx.js:29`, `ideas-view.js:504`) is honest
  but self-cancelling: the desk raises a warning and in the same breath says acting on it loses. Say what it is for
  ("review the position; not a stop").
- Partial-target text "Book partial profit at the current price ₹X" / "book a partial lot" (`messages.py:193-194`) is
  phrased as an instruction; the rest of the file uses "Plan rule: ... Your decision." Fine for a paper idea, but the
  "current price" is the event price and can be minutes old by the time it is read.
- Monthly contracts display as "NIFTY OCT 22400 CE" with no day; add the expiry date for the trader.

## 3. Cap, history, ack / snooze

- **The per-day cap hides alerts about the trader's own open positions.** `alert_budget.tier_of`
  (`alert_budget.py:142-152`) makes ACTION apply *only* to held positions (TARGET_n_HIT, STOP_TRAILED, STOP_NEAR,
  EARLY_EXIT_WARNING incl. the "high" UNDERLYING_INVALIDATION / NEAR_STOP causes). The cap (`ideas-view.js:2133-2135`,
  `:2148`) keeps the *oldest* N action groups of the day and folds every later one into "N more alerts today (cap
  reached)", placed at the bottom of the feed (`:2177`, `at: -Infinity`). With "5/day" chosen, an afternoon early-exit
  warning or trail on a live position goes into a collapsed line at the bottom. CRITICAL is correctly exempt, but the
  ACTION tier is exactly the "act before the stop" layer the user asked for (R-096).
- **Paper-idea stops are silent.** A non-held alert is always INFO (`alert_budget.py:145-146`), so STOP_HIT /
  "Setup invalidated" of an idea the trader took manually but has not linked or logged is folded into "N info events",
  no sound. In SHADOW mode that is the normal way ideas are traded.
- **TIME_EXIT / EXPIRY_EXIT are not tiered**: absent from `alerts.yaml:265-269`, so a time exit on a held position is
  INFO server-side, while the client fallback treats any `EXIT` as CRITICAL (`ideas-view.js:1980,1989`). Same event,
  two severities depending on which side stamps it.
- History: `alert_history` is append-only and records SHOWN / COLLAPSED / CAPPED / ACKED / SNOOZED; good for the
  evening review.
- Ack / snooze: 14 px icon buttons (✓ and an alarm-clock SVG) with tooltip-only labels (`ideas-view.js:2096`,
  `alert-acks.js:104-115`). Discoverable on a mouse with hover; not at a glance, and not on touch. CRITICAL correctly has
  no snooze (`alert-acks.js:148,192`). The banner's text "Acknowledge" buttons are clear.

## 4. Market-rule correctness

- Closing-auction era (T-360): the schedule reader and core consumers are in place. Remaining 15:30 literals that matter
  on the desk: `config/picks.yaml:24 session_end_ist "15:30"` (`picks.py:417,465,828-834`) lets cash-price picks for F&O
  stocks trigger/close 15:15-15:30, when those stocks are in the closing auction and not trading continuously;
  `config/ideas.yaml:142` approval lapse 15:30; `dashboard.js:402` tooltip "09:15-15:30"; `early_exit.yaml:46`
  "15:15" literal (value right, not anchored). All listed in T-360 section 4 as deferred.
- Entry cut-off 14:45 (`risk.yaml:21`) and stock approval cut-off 15:00 (CM_CAS close - 15) are sensible.
- Expiry: gate `min_days_to_expiry: 1` (no fresh entry on expiry day) and idea generator `min_days_to_expiry: 7` are
  consistent and conservative. NIFTY weekly expiry Tuesday is reflected in the seeded contract.
- Ban list: `fo_ban` FAIL is non-overridable; a list not loaded is UNAVAILABLE (fails closed, overridable with a
  written reason) and indices are exempt (`risk_gate.py:530-546`). Correct.
- Overnight carry / intraday-only: see section 2; the idea families are positional by design and nothing on the desk
  labels a card intraday or states a square-off time. The early-exit time reminder (15:15 - 20 min) is the only
  intraday exit cue. Also check the broker's current MIS auto-square-off time for CAS-era F&O stocks before relying on
  any stock intraday card (not verified here).

## 5. Top 10 issues (ranked by risk to a live session)

| # | Label | Issue | Evidence | Minimal fix |
|---|---|---|---|---|
| 1 | MUST-FIX-BEFORE-OPEN | Daily cap collapses ACTION alerts on held positions (targets, trails, early-exit incl. high severity), newest first, to the bottom of the feed | `ideas-view.js:2133-2135,2148,2177`; `alert_budget.py:142-152` | Apply the cap to non-held rows only, or exempt `position_id` rows and EARLY_EXIT_WARNING severity high; never place the cap line below live rows |
| 2 | MUST-FIX-BEFORE-OPEN | "Buy above ₹Y (limit)" / "use LIMIT orders": a limit buy above LTP fills immediately, before the trigger | `messages.py:125,130` | Say "buy only if premium trades above ₹Y (stop-limit: trigger ₹Y, limit ₹Y + buffer)"; drop "use LIMIT orders" |
| 3 | MUST-FIX-BEFORE-OPEN | STALE PRICE ("stop not being watched") banner is green with a "NOTE" pill | screenshot 1600x1000; `alerts-fx.js:323`, `alerts-fx.css:23-24,32` | Map `warn` to amber (`data-sev="warn"` + amber token); keep green only for `good` |
| 4 | MUST-FIX-BEFORE-OPEN | No intraday label / square-off time; horizons say 0-10 days, 1-3 months, "until expiry week"; CONVERTED invites holding | `lifecycle.py:12-13`; `ideas.yaml:27-37,44`; `messages.py:205-212,239-240` | For the live desk either hide FLASH/SHORT_TERM/CONVERTED cards or prefix every card "POSITIONAL - not intraday"; add "intraday only, exit by <FO/CM close anchor>" to option cards |
| 5 | SHOULD | Paper-idea STOP_HIT / invalidation is INFO (silent, collapsed); TIME_EXIT/EXPIRY_EXIT untiered and inconsistent with client fallback | `alert_budget.py:145-146`; `alerts.yaml:265-269`; `ideas-view.js:1980,1989` | Make idea STOP_HIT/invalidation ACTION (visible, no sound) when the idea was ACTIVATED; add TIME_EXIT/EXPIRY_EXIT to the critical list for held rows |
| 6 | SHOULD | Index/underlying levels printed with ₹ next to premium ₹ levels | `messages.py:81-82,111-112,119,143-144,227-228` | Print underlying levels as points (`22,700`) with the symbol, premiums with ₹ |
| 7 | SHOULD | "DO NOT CHASE" decided by age (15 min), not by premium drift | `athena/app/client/lib/market-display.js:13,19` | Use live premium vs entry against `max_premium_chase_percent`; show "age N min" separately |
| 8 | SHOULD | Cash picks can trigger / close 15:15-15:30 during the closing auction; other 15:30 literals | `config/picks.yaml:24`; `picks.py:417,465,834`; `ideas.yaml:142`; `dashboard.js:402` | Anchor `session_end` to `CM_CAS.close` for F&O stocks (T-360 section 4 table); read the tooltip from `/health session_schedule` |
| 9 | SHOULD | Held card shows "SKIP SIZE · 0 lot(s) fit" under HOLD; header open P&L ₹0 vs card -0.1%; stale banner fires when market closed | screenshot; `ideas-view.js:497-499`; `alerts-fx.js:93` | Hide entry sizing on open positions (or label "entry sizing, info"); reconcile header P&L with the card; suppress QUOTE_STALE outside the FO session |
| 10 | LATER | Ack/snooze are 14 px tooltip-only icons; "Alerts · 1" vs "2 info events"; header clips at 1600 px; early-exit label self-cancelling; monthly label has no date; client `/orchestrator` iframe is blank with no fallback (in the preview it frames `127.0.0.1:8001`, blocked by `frame-ancestors`, a preview-port artifact) | `ideas-view.js:2096,2196`; `alert-acks.js:104-115`; `alerts-fx.js:29`; browser console on :3990 | Text labels on hover-less devices; count alerts not rows; wrap header; reword early-exit; add date to monthly; show "Orchestrator unreachable" when the frame fails |

## 6. Verdict

Safe to watch in SHADOW tomorrow; the safety rails (no orders, approval gate fail-closed, CRITICAL never grouped /
snoozed / capped, ban list fail-closed) hold. Before anyone *acts* on desk alerts: fix 1-4, or at minimum leave the
"Alerts/day" cap on "No cap", do not place limit buys from "above" cards, and treat any non-intraday horizon card as
not for this desk.
