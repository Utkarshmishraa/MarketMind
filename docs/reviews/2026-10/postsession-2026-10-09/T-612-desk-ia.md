# T-612 / T-611: what the desk is for, and the case file as boxes (expert review, 9 Oct 2026)

Date: 9 Oct 2026, about 20:00 IST, after the close. This review is read-only: no code changed, nothing committed.
Panel: a trading-terminal UX designer, an intraday options trader and an information architect (Claude agents).
Tickets: T-612 (what the desk is for) and T-611 (the case file as boxes). Related: T-546 (three columns), T-603 (tabs),
T-606 (columns by purpose), T-592 (D-05: fired ideas stay listed in time order) and `C-ui-dynamism.md` (DK1-DK9).

What the user said (9 Oct, about 19:30):
- (a) "space utilisation is high and information visible is low": put the seven steps in boxes, one after the other.
- (b) "desk should have one task: to show alerts and ideas and all stages of it... why do we need to show closed user
  trades there???"

Inputs read:
- Code: `desk-model.js` (LANES, COLUMNS, buildDesk, caseSteps), `desk-v2.js` (renderCase, decisionBar, stepNode),
  `desk-v2.css` (the `.dv-3col` grid) and `desk-watch.js`.
- Idea states: `ideas/lifecycle.py`, `ideas/staged.py`, `ideas/monitor.py`, `inbox.py`.
- Screens: `docs/designs/screens/2026-10-09-t606/after-1673-optbuy.png`, `.../t546/after-desk-1366.png` and
  `.../t603/*`.
- Personal trades v2 (`components/personal-v2/*`): it has **no alert feed, no acknowledge and no sound**. That matters
  for section 1.

---

## 1. The desk's one job

> **The desk is MarketMind's idea and alert blotter. It shows every idea MarketMind raised today, at whatever stage it
> has reached (watch, approve, waiting, active, ended), plus every alert that needs you now. It is where you decide.
> It is not where you account for your money.**

### 1.1 How professional terminals split this (sources read 9 Oct 2026)

| Platform | How it splits ideas and alerts from positions and P&L | Source |
|---|---|---|
| Zerodha Kite 3.0 | Marketwatch, Orders, Positions and Holdings are **separate pages**. The Positions page holds open positions with P&L and the exit actions. Nothing about positions sits on the watch or order surface. | https://zerodha.com/z-connect/kite/kite-3-0-everything-just-got-better (6 Dec 2017) |
| Zerodha Kite alerts | Alerts are a **separate object with their own management pages** (create, modify, delete, "how will I be notified"). They are not part of the positions page. | https://support.zerodha.com/category/trading-and-markets/alerts-and-nudges/kite-alerts |
| TradingView | The **Alerts Manager** is its own panel: active alerts plus a log of the ones that fired, with last-trigger time, sorting and search. | https://www.tradingview.com/blog/en/brave-new-alerts-manager-21213 (9 Oct 2020) |
| TradingView | The **trading panel (Account Manager)** is a different surface: Account Summary plus Positions, Orders, History and Notifications log pages. | https://in.tradingview.com/support/solutions/43000786138-what-is-the-account-manager/ |
| Sensibull | The **Positions page** is its own page: positions grouped by underlying, P&L, an optional show/hide of closed positions, and P&L or price alerts tied to the position. Analysis of ideas happens in the separate Strategy Builder. | https://blog.sensibull.com/2022/09/02/trade-better-with-sensibull-positions-page/ (2 Sep 2022) |
| Bloomberg EMSX | The order blotter is a table of a trader's **current orders**, managed separately from routes and fills. | https://www.mathworks.com/help/datafeed/emsx.emsxorderblotter.html |

Limit on these sources: the public Bloomberg material we read is API documentation. It shows that orders and routes are
separate objects. It does not show the Terminal's screen layout, so we do not claim a Bloomberg screen design.

**The pattern.** Every one of these products keeps two blotters apart:
- an **intent blotter**: the watchlist, the ideas, the alerts and the orders you are working;
- a **position blotter**: holdings and positions, P&L, closed and history.

They are linked by a click, not merged. Closed P&L in particular lives only with positions and history (Sensibull even
lets you hide it there). MarketMind already has a position blotter: **Personal trades** (`/personal-trades`, :3000).

### 1.2 What belongs on the desk, and what does not

| Item | On the desk? | Reason |
|---|---|---|
| Ideas to approve, held, blocked | **Yes, in the left column** | The decision is the desk's reason to exist. |
| Approved and waiting for your entry | **Yes, in the left column** | It is still an idea, and it lapses on its own clock. |
| Open position **linked to an MIA idea** (link ENTERED) | **Yes**, as the **Active** stage of that idea | It is the same idea, one stage further on. Its T1, T2 and stop alerts are the idea's own events. |
| Open personal position **not linked** to any idea | **Alerts only** (see 1.3) | No MIA idea exists, so it has no idea stage. Its stop and target alerts still have to ring somewhere. |
| Stop, target, time-exit and trail alerts on any open position | **Yes, in the alert feed** (plus the CRITICAL banner and sound) | Personal trades has no alert feed, no acknowledge and no sound. Moving the alerts there would silently lose them. |
| Watch stage: staged watchlist cards, approaching, Today's plan, picks, observed | **Yes, in the right column** | They are the earliest stage of the lifecycle. |
| Ideas that ended today: lapsed, rejected, skipped, expired, stopped, target reached | **Yes**, as an "Ended today" fold in time order | D-05 / T-592: a fired idea stays visible with its label. |
| **Closed personal trades** and the "Closed today (n) · gross ₹" fold | **No. Move to Personal trades** | This is P&L accounting, not a decision. Today it costs the right column a lane, and on a closed row it fills the case file with four N/A boxes (DK2). |
| Personal P&L totals (the P&L pill, net and gross) | **No (recommended), see decision Q3** | P&L on a decision screen tempts revenge or "make it back" trading. The risk-budget-used figure is relevant to approving, so it stays. |
| Unlinked personal trades in "Done today" | **No** | Personal trades owns them. |

### 1.3 Your open positions: the recommendation

There were three options. We recommend **Option B, the split**:
- **Option A:** all open positions stay as rows.
- **Option B:** linked positions stay as the Active stage, and unlinked positions become alert-only.
- **Option C:** everything moves to Personal trades.

How Option B works:
1. **A position linked to an MIA idea** (link state ENTERED) is shown as the idea's **Active** stage in the left column.
   - It gets a compact row: the contract, a mini ladder (LTP between the stop and T1), R now, and the T1/T2/stop chip.
   - It shows no ₹ P&L total. Its case file is the same seven boxes; My trade and Outcome are now filled in.
2. **A personal position not linked to any idea** gets no lane row.
   - Its alerts (stop reached, T1 reached, time exit, early exit, trailing) still arrive in the right-column alert feed,
     the CRITICAL banner and the trade-alarm sound, exactly as today.
   - Selecting such an alert opens a slim **"Position alert"** case file: box 1 Alert, box 6 My trade (fills, LTP, stop,
     targets) and box 4 risk at the current stop. It also has an **Open in Personal trades** link. The other steps
     collapse to chips.
   - One line in the left column says "3 personal positions open (not from MIA ideas) → Personal trades". The count is
     honest, so you never read it as "no positions".
3. **Closed trades of either kind** leave the desk:
   - A linked trade appears once in "Ended today" as its idea's final stage (for example "T1 reached · closed 14:02"),
     with no ₹ P&L figure.
   - An unlinked trade appears only on Personal trades.

**Safety note for the build (it must be a test).** Today `buildDesk` builds `criticalRows` only from rows whose
`lane === 'mine'` (`desk-model.js`, `criticalRows`). The banner, the tab title and the sound all read it. If we remove
the `mine` lane without care, CRITICAL alerts on unlinked positions disappear.
- The CRITICAL set must be built from alert groups attached to an open position (linked or not), whatever lane the row is
  in.
- Alert gates fail closed (CLAUDE.md), and this one must too.
- Acceptance for T-612.3 below: on a fixture, a stop-hit on an unlinked position still raises the banner, the tab-title
  count and the sound cue.

---

## 2. The idea lifecycle: the backbone of the desk

### 2.1 Stages, mapped from the real states

Today the desk has no single "stage" field. The states are spread over three records:
- the **idea** (`ideas/lifecycle.py`, `staged.py`): status, plus events;
- the **inbox item** (`inbox.py`, `monitor.py`): status;
- the **approval link** (`monitor.py`): state.

We propose one pure function, `ideaStage(row)`, in `desk-model.js` that maps them to the eight desk stages below.

| # | Desk stage | Comes from (real states) | Where it shows |
|---|---|---|---|
| S1 | **Watch** | idea status `WATCH`, `WATCH_ONLY`, `APPROACHING`; event `APPROACHING`, `WATCHLIST`; row kinds `watch`, `plan`, `pick`, `observed`, `approaching` | right column: watchlist cards + Watch fold |
| S2 | **Trigger set** ("BUY above ₹X") | staged idea status `PENDING` (event `IDEA`, not yet `ACTIVATED`) | right column: on its watch card, chip "TRIGGER SET" |
| S3 | **To approve** | inbox `PENDING_APPROVAL` (`ACTIVATED` / `NEW_IDEA`); also `HELD_BACKTEST` and gate-blocked (shown, not approvable) | left lane 1 |
| S4 | **Approved · waiting** | inbox `APPROVED` + link `WAITING_ENTRY` | left lane 2 |
| S5 | **Active** | link `ENTERED` (your position open), idea `ACTIVE` | left lane 3 |
| S5a | Active sub-state | events `TARGET_HIT` (with `targets_hit` = 1 or 2, so T1 / T2), `STOP_TO_COST`, `STOP_TRAILED`, early-exit warning | a chip on the Active row: "T1 ✓ · stop at cost" |
| S6 | **Ended · win/exit** | idea `CLOSED` through the final `TARGET_HIT`, `TIME_EXIT`, `EXPIRY_EXIT`, `TRAILING_STOP_HIT`; link `CLOSED` | Ended today fold |
| S7 | **Ended · stopped** | idea `CLOSED` through `STOP_HIT`, or `CONVERTED` (FLASH_STOP_BREACHED; the follow-up is a new idea) | Ended today fold |
| S8 | **Ended · did not happen** | inbox `LAPSED`, `REJECTED`; link `LAPSED`, `SKIPPED`; idea `EXPIRED` (IDEA_EXPIRED), `CANCELLED`, `UNDERLYING_INVALIDATION` | Ended today fold |

Notes:
- **An idea you did not approve but that the engine keeps tracking** (idea `ACTIVE`, no link) is shown as **"Running
  (paper)"**. It belongs in Ended today once it closes, never in Active, because Active means *your* position. Its T1 and
  stop events are paper outcomes. They are labelled "paper" and never sound.
- **A revived lapsed link** (`LAPSED` → `ENTERED`, `monitor.py` `_revivable`) simply moves the row to Active. The Ended
  entry is removed, and the move is recorded in its events card.
- **One row per idea, keyed by `idea_id`.** A staged idea's IDEA → ACTIVATED rows are already merged into one (9 Oct
  demo-review rule). The stage moves; the row does not split.

### 2.2 How the columns show "all stages"

- A **stage strip** sits at the top of the left column, one line, 28 px:
  `Watch 7 › Trigger 2 › Approve 4 › Waiting 1 › Active 2 › Ended 12`.
  - Each count is a button. It scrolls to and highlights that lane: Watch and Trigger scroll the right column, the
    others the left.
  - Counts respect the current tab (T-603).
  - A stage with a new item pulses once (not under `prefers-reduced-motion`).
  - This is the "kanban" view, kept to one line, so it costs no columns.
- **Left column (act):** lanes stacked in lifecycle order.
  1. **To approve**
  2. **Approved · waiting**
  3. **Active** (linked positions, plus the "n personal positions → Personal trades" line)
  4. **Ended today**: a fold, collapsed by default, newest at the bottom, time order (D-05)
- **Right column (watch and listen), top to bottom:**
  1. NIFTY context and sound row
  2. CRITICAL / URGENT banners
  3. the alert feed lines (all alerts, including those on unlinked positions)
  4. the **watchlist cards** (Watch / Trigger set)
  5. the Watch fold (Today's plan, picks, observed)
  - **Removed from the right column:** My trades, the Closed today fold and Done today. This also fixes DK1 (the empty
    right rail after 14:30): the alert feed and the Watch fold fill the space, and no P&L table does.
- **Keyboard:** j/k walk the left lanes in stage order, then the right column. `g` then 1-4 jumps to a left lane.

### 2.3 D-05 (T-592) on the desk

- Once an idea fires (it reaches S3 or later), it never leaves the desk for the rest of the session.
- When it ends, it moves to **Ended today** **in the time order it first fired** (`sortAt` = first ACTIVATED / NEW_IDEA
  detection time). The order is stable across polls.
- Each ended row carries a **label, a time and a reason**, for example:
  - `LAPSED 11:55 · approval window passed (30 min from detection)`
  - `REJECTED 11:31 · your note`
  - `SKIPPED 12:10`
  - `EXPIRED 14:30 · entry level did not trade before the cut-off`
  - `STOPPED 13:05 · 80.00 (paper)`
  - `T2 ✓ 14:20`
- These come from the existing `decision_note` and link reasons, cleaned up as `desk-model.js` already does ("lapsed:
  lapsed: ..." becomes "lapsed: ...").
- The fold header counts by label, for example `Ended today 12 · 5 lapsed · 3 rejected · 2 stopped · 2 target`.
- Ended rows open the same case file, read-only. Step 7 Outcome is filled from the session outcomes when they exist.
- This replaces **Done today** (up to 200 inbox rows, a mix of trades and decisions). Decisions on non-idea items go to
  Review → Alert history.

---

## 3. The case file as seven boxes (T-611)

### 3.1 Principles

1. **Seven fixed boxes in reading order**: 1 Alert, 2 Idea, 3 Evidence, 4 Risk and size, 5 Decision, 6 My trade,
   7 Outcome.
   - Each box shows a title, a status chip and **2-4 headline facts**: label on the left, value in tabular numbers on
     the right, toned.
   - **A box never shows prose.** Notes, sources and full lines open when you expand the box.
2. **A step that does not apply collapses to a chip** (`④ Risk · N/A`) in one shared chip row at the bottom of the grid.
   Its reason is in the tooltip and opens on click.
   - This generalises the 9 Oct watch-row `dv-naline` rule to every row kind.
   - It removes DK2 (four dashed N/A boxes, about 13 % of the viewport).
3. **The current step is outlined** in its tone: `dec` for "your decision", `now` for critical, `warn` for amber.
   Finished steps are muted; future steps are dim.
   - So the grid itself is the progress indicator. No separate stepper is needed.
4. **Expanding a box:** a click, Enter, or the keys `1`-`7` expand that box **in place across the full grid width**, one
   at a time.
   - Esc collapses it.
   - The expanded step is remembered per row kind (try/catch localStorage).
   - It survives poll rebuilds through the existing `keepCaseView`.
5. **The case header shrinks to two lines, with Approve / Reject in it.**
   - Line 1: name, kind, tags (`MAY BE CARRIED`, `RULE-MATCH UNPROVEN`, `exp 27 Oct · 18 d`).
   - Line 2: symbol, Copy, Kite, Chart and "why?", with the decision buttons right-aligned in the same header.
   - This removes the separate 42 px decision bar. The buttons still **click the step-5 buttons** (the T-520 rule: one
     handler, one in-flight guard).
6. **Units and labels do not change:** premium vs price vs index points, UNPROVEN, SIMULATED/TEST and gross/net basis.
   A headline never drops a label to save space.
   - If a value does not fit, it wraps to a second line. It is never cut off with an ellipsis.
7. The events card, the market context card and the AI assistant stay **under** the grid. They are reached by scrolling
   the case body, as today.

### 3.2 Headline facts per box (built from fields `caseSteps` already computes)

| Box | Idea to approve | Approved · waiting | Active (linked) | Position alert (unlinked) | Ended |
|---|---|---|---|---|---|
| 1 Alert | `NEW IDEA 11:25` · tier chip · `approve by 11:55` | `approved 11:10` | newest alert: `T1 reached 13:40` / `STOP 13:05` + Ack | same as Active, with Ack | final event + time |
| 2 Idea | `BUY CE above 100.00` · `SL 80.00 · T1 130 · T2 150` · mini ladder bar · horizon | same | `as approved` + mini ladder with LTP marker | chip | same as approval |
| 3 Evidence | `Checks PASS 7/12 (2 UNAVAIL)` · `Backtest n=101 · −₹128/lot · UNPROVEN` · `Spread 2.5 % of risk OK` · `Premium +1.5 % (chase 5 %)` | `as at approval` | `as at approval` | chip | as at approval |
| 4 Risk and size | `1 lot loses ₹2,445 = 1.5 R` · `fits 1 lot` · `day budget 16.6 % used` · `worst ₹6,500 (0 premium)` | same | `at stop −₹1,040 = −0.6 R` · `R now +0.8` | `at stop` + `R now` | chip |
| 5 Decision | `YOUR DECISION` · approval-window reason · (buttons live in the header) | `APPROVED 11:10 · recorded only` | `APPROVED 11:10` | chip | `REJECTED / LAPSED + time + reason` |
| 6 My trade | chip (not entered) | `NOT ENTERED · lapses in 42 min` + `I took this` / `Skip` | `1 lot @ 100.00 · LTP 112.00 (4 s)` · `stop 90.00 trailed` · `T1 ✓` | same + `Open in Personal trades` | `closed 14:02 · exit 130.00` (no ₹ total; it is on Personal trades) |
| 7 Outcome | chip | chip | `OPEN` | chip | `T1 · +1.5 R (1 lot, after costs)` from the outcomes |

The example numbers come from the T-606 fixture and the user's brief. The build reads the real fields; it assumes no
values.

### 3.3 Space budget

The column widths come from `desk-v2.css` today:

| Width | Left column | Right column | Centre |
|---|---|---|---|
| 1366 | `clamp(320px, 28vw, 440px)` = 382 px | fixed 450 px | about **490 px** (too narrow for a grid) |
| 1673 | 440 px | 450 px | about **740 px** |

Proposal (T-611.3): set the right column to `clamp(340px, 26vw, 450px)`. That gives 355 px at 1366 and 435 px at 1673,
so the centre becomes about **585 px at 1366** and **about 755 px at 1673**. The alert lines and cards already wrap at
360 px (they are capped and scroll inside their own areas).

Height:
- At 1366x768, the strip takes about 78 px today (two rows, DK3), which leaves about 670 px for the desk.
- The new header takes about 60 px.
- That leaves about **590 px** for the box grid.
- A box with a 22 px head, 4 facts × 19 px and 12 px padding is about **110 px**.
- Four rows of two boxes is 4 × 110 + 3 × 6 ≈ **460 px**. It fits, with room for the chip row.
- At 1673x908 there are about **740 px**. Three rows of three is about 350 px. It fits, and the events card starts above
  the fold.

### 3.4 Wireframe at 1366x768 (two box columns; idea to approve; My trade and Outcome are N/A, so they are chips)

```
┌ strip (unchanged here; one-row strip = C-ui DK3, separate ticket) ─────────────────────────────────────────────────┐
├ LEFT 382 ───────────────┬ CENTRE ≈585 ─────────────────────────────────────────┬ RIGHT 355 ──────────────────────┤
│Watch 7›Trig 2›Appr 4›Wait│ NIFTY OCT 25100 CE · exp 27 Oct   Idea to approve   │ NIFTY ctx · Trend up  why? 🔊   │
│ 1›Active 2›Ended 12      │ MAY BE CARRIED  RULE-MATCH UNPROVEN  18 d           │┌URGENT──────────────────────────┐│
│[Opt buy 6][Opt sell][Eq 2│ NIFTY26OCT25100CE ⧉ Kite Chart why?  [Approve][Reject]││ 25150 CE stop level reached   ││
│ ][Other][All]            ├──────────────────────────┬──────────────────────────┤│ [Acknowledge]                  ││
│TO APPROVE            4   │①Alert          DECIDE    │②Idea              BUY CE ││└────────────────────────────────┘│
│▌NIFTY 25100 CE  R:R 1.50 │ NEW IDEA      11:25      │ Entry  above 100.00      ││ ALERTS                          │
│ 11:25 now 101.50 DECIDE  │ Approve by    11:55      │ SL 80.00 · T1 130 · T2150││ 13:40 25250 CE T1 reached  Ack │
│ NIFTY 25200 CE  BLOCKED  │ Tier          decide·quiet│ ▕SL━━━━●E━━━━T1━━━T2▏    ││ 13:05 25150 CE STOP   CRITICAL │
│ NIFTY 25250 CE  HELD     ├──────────────────────────┼──────────────────────────┤│ … (own scroll, capped)         │
│ NIFTY 2515x CE  CHASE    │③Evidence  RULE-MATCH UNPR│④Risk & size   ADVISORY   ││ WATCHLIST CARDS (Watch/Trigger)│
│APPROVED · WAITING    1   │ Checks  PASS 7/12        │ 1 lot  −₹2,445 = 1.5 R   ││ ┌card┐ ┌card┐                  │
│ SIM NIFTY OCT…  WAITING  │ Backtest n=101 −₹128/lot │ Fits   1 lot             ││ └────┘ └────┘                  │
│ACTIVE                2   │   UNPROVEN               │ Day    16.6 % used       ││ WATCH (plan · picks · observed)│
│ 25550 CE ▕──●─▏ +0.8R T1✓│ Spread  2.5 % risk · OK  │ Worst  −₹6,500 (zero)    ││  ▸ fold                         │
│ 25500 CE ▕─●──▏ +0.4R    ├──────────────────────────┴──────────────────────────┤│                                 │
│ 3 personal positions →PT │⑤Decision   YOUR DECISION  · window 30 min from      ││                                 │
│▸ ENDED TODAY 12 · 5 lapsed│  detection · lapses 11:55 · nothing is ordered     ││                                 │
│   3 rej · 2 stop · 2 tgt │ [⑥ My trade · not entered] [⑦ Outcome · at close]   ││                                 │
│ j/k move · Enter open    │ ── scroll: events · market context · AI assistant ──││                                 │
└──────────────────────────┴─────────────────────────────────────────────────────┴─────────────────────────────────┘
```

Box 5 spans both columns when boxes 6 and 7 are chips. When box 6 or 7 has content, the order is 5 | 6, then 7 | chip
row.

### 3.5 Wireframe at 1673x908 (three box columns)

```
├ LEFT 440 ──────────────────┬ CENTRE ≈755 ─────────────────────────────────────────────────────────┬ RIGHT 435 ─────────┤
│ Watch 7 › Trigger 2 › Approve│ NIFTY OCT 25100 CE · exp 27 Oct · Idea to approve   MAY BE CARRIED  RULE-MATCH UNPROVEN │
│ 4 › Waiting 1 › Active 2 ›  │ NIFTY26OCT25100CE ⧉  Kite  Chart  why?                          [ Approve ] [ Reject ]  │
│ Ended 12                    ├──────────────────────┬─────────────────────────────────────────────┤ banners · alerts ·  │
│ tabs                        │①Alert       DECIDE   │②Idea                                BUY CE  │ watchlist cards ·   │
│ TO APPROVE 4                │ NEW IDEA   11:25     │ Entry above 100.00 · SL 80.00 · T1 130 · T2 150│ Watch fold          │
│ APPROVED · WAITING 1        │ Approve by 11:55     │ ▕SL 80━━━━━━━●E 100━━━━━━T1 130━━━━T2 150▏  │                     │
│ ACTIVE 2 (+3 personal → PT) │ decide · no sound    │ −₹1,300/lot at SL · +₹1,950 at T1 · OPTION  │                     │
│ ▸ ENDED TODAY 12            ├──────────────────────┼──────────────────────┬──────────────────────┤                     │
│                             │③Evidence  UNPROVEN   │④Risk & size ADVISORY │⑤Decision YOUR DECISION│                    │
│                             │ Checks PASS 7/12     │ 1 lot −₹2,445 = 1.5 R│ Window 30 min        │                     │
│                             │ Backtest n=101       │ Fits 1 lot           │ Lapses 11:55 (30 m)  │                     │
│                             │  −₹128/lot UNPROVEN  │ Day 16.6 % used      │ Recorded only        │                     │
│                             │ Spread OK · prem +1.5%│ Worst −₹6,500       │                      │                     │
│                             ├──────────────────────┴──────────────────────┴──────────────────────┤                     │
│                             │ [⑥ My trade · not entered]  [⑦ Outcome · written at the close]      │                     │
│                             │ events (timeline) · market context · AI assistant  (above the fold) │                     │
```

On an Active row the third row holds **⑥ My trade** (spanning 2 columns, with the ladder and LTP marker) and
**⑦ Outcome**.

---

## 4. Build plan (small tickets, in order)

Ticket numbers are proposals for the lead to assign (T-611.x for the case file, T-612.x for the desk structure). Every
ticket includes:
- `node --test mia/tests/*.js`;
- `node tests/e2e/desk-v2-ui.cjs` (run in WSL; fixture only, no Kite);
- a manual check at 1366 and 1673 with screenshots under `docs/designs/screens/2026-10-xx-t611/`.

No ticket touches order paths, gates or the server, and every ticket is outside the freeze.

| Order | Ticket | What | Files | Acceptance | Tests |
|---|---|---|---|---|---|
| 1 | **T-611.1 [CODEX-OK]** | A pure `headline` array on every step from `caseSteps`: at most 4 `{k, v, tone}` per step, picked from the step's existing `lines` and fields per the table in 3.2. N/A steps get `headline: []` and a `chipText`. No new numbers are computed. | `desk-model.js` | Each kind (idea, waiting, position linked or unlinked, closed, decided, watch kinds) returns ≤ 4 facts per step. Labels such as UNPROVEN, gross/net and units are kept. Missing values read `UNKNOWN` / `UNAVAILABLE`, never 0. | new `mia/tests/test_t611_step_headlines.js` (one case per kind; idea case asserts `Checks PASS`, `Backtest n=`, `1 lot … R`) |
| 2 | **T-611.2** | Render the boxes: a CSS grid (`.dv-boxes`) with 2 columns when the centre is under 700 px wide and 3 columns at 700 px or more (a container query on the case column). Box = head + headline `<dl>`. N/A steps go into one chip row (for every row kind). Click / Enter / `1`-`7` expands a box in place across the full width; Esc collapses. The remembered expanded step survives `keepCaseView`. | `desk-v2.js` (`renderCase`, `stepNode` → `boxNode`), `desk-v2.css` | At 1366x768 and 1673x908 the fixture idea row shows all non-N/A box heads and their facts, plus Approve/Reject, without scrolling. An expanded box shows today's full lines and notes. DOM stays ≤ 3,000 nodes; render ≤ 4 ms budget. | `desk-v2-ui.cjs`: new T-611 block with bounding-box asserts (every `.dv-box` bottom ≤ viewport bottom at both sizes; expand / Esc; key `3` opens Evidence) |
| 3 | **T-611.3 [CODEX-OK]** | Right column width `--dv-rightw: clamp(340px, 26vw, 450px)`. Check that the alert lines, banners and cards wrap with no horizontal scroll. | `desk-v2.css`, `desk-watch.css` | Centre ≥ 580 px at 1366. No horizontal scroll in the right column at 1366/1673. | `desk-v2-ui.cjs` width assert (centre width ≥ 580 at 1366) |
| 4 | **T-611.4** | Header in two lines with Approve/Reject inside it. Remove the separate `.dv-decbar`; the header buttons still click the step-5 buttons (T-520). The override reason input opens in the expanded box 5. | `desk-v2.js` (`renderCase`, `decisionBar`), `desk-v2.css` | One submission per click (existing in-flight test still passes). Header ≤ 64 px at 1366. Read-only mode shows no buttons. | existing T-520 e2e asserts + header height assert |
| 5 | **T-612.1 [CODEX-OK]** | Pure `ideaStage(row)` → `{stage: 'watch' / 'trigger' / 'approve' / 'waiting' / 'active' / 'ended', sub, label, at, reason, paper}` using the mapping table in 2.1, plus a `STAGES` registry (id, label, order, column). | `desk-model.js` | Every state in table 2.1 maps as listed. Unknown states map to their nearest earlier stage with `sub: 'UNKNOWN STATE'`, so nothing is hidden. Paper (unapproved ACTIVE) is never `active`. | new `mia/tests/test_t612_idea_stage.js` (table-driven, one case per state, including a revived LAPSED → ENTERED link) |
| 6 | **T-612.2** | Stage strip at the top of the left column: per-tab counts; a click scrolls to and highlights the lane (right column for watch/trigger); one pulse on increase (reduced-motion safe). | `desk-v2.js`, `desk-v2.css`, `desk-model.js` (counts from `ideaStage`) | Counts equal the lane totals on every tab. Strip ≤ 28 px, one line at 1366. | `desk-v2-ui.cjs` T-612 block; node test on the counts |
| 7 | **T-612.3** | Lanes by stage: LEFT = approve, waiting, **active** (linked ENTERED positions only, compact row: mini ladder, R now, T1/T2/stop chip, no ₹ total), plus the "n personal positions → Personal trades" line. Remove the `mine` lane, the Closed-today fold and closed rows from the desk. Unlinked-position alerts stay in the alert feed and open the slim "Position alert" case file. **`criticalRows` is rebuilt from position alert groups, independent of lane.** | `desk-model.js` (LANES, COLUMNS, buildDesk, criticalRows, tabBadges), `desk-v2.js` | Fixture with one linked and one unlinked open position plus two closed trades: no closed row anywhere on the desk; the linked position is in Active; the unlinked position has no row but its STOP alert shows the banner, tab-title count and sound cue; the personal count line is correct; when the Tracker is down, the line says UNKNOWN, never 0. | `test_t606_desk_columns.js` updated; new `test_t612_active_lane.js`; `desk-v2-ui.cjs` banner-on-unlinked-stop assert; `test_t603_desk_tabs.js` still passes |
| 8 | **T-612.4 (= T-592)** | "Ended today" fold replaces Done today: ideas only, ordered by first-fired time, with label, time and reason (2.3); counts by label in the header; read-only case file. | `desk-model.js` (`doneRows` → `endedRows`), `desk-v2.js` | A lapsed idea stays in its time slot with LAPSED and its time; the order is stable across 3 polls; a rejected or a stopped idea shows its label. | T-592 acceptance + `desk-v2-ui.cjs` order-stability assert |
| 9 | **T-612.5** | Right column order: context, banners, alert feed, watchlist cards (Watch / Trigger set, "TRIGGER SET" chip from `ideaStage`), Watch fold (plan, picks, observed). | `desk-v2.js`, `desk-v2.css`, `desk-watch.js`, `desk-watch.css` | No My trades / Done today in the right column. A staged idea in `PENDING` shows TRIGGER SET on its card. DK1 is closed (no empty rail after 14:30 in the fixture with cards hidden). | `test_desk_watch.js` + `desk-v2-ui.cjs` |
| 10 | **T-612.6 [CODEX-OK]** | Text follow-up: keyboard help (j/k order, `g` 1-4), desk tour steps, coach content naming "My trades", the "Done today" glossary entry. | `desk-tour.js`, `coach-content.json`, `desk-v2.js` (help text only) | No visible text names a removed lane. | `grep -n "My trades\|Done today" mia/orchestrator/dashboard/*.js *.json` is empty except the changelog comments; node tests pass |
| 11 | *(only if Q3 = A)* **T-612.7 [CODEX-OK]** | Remove the P&L pill from the desk strip and keep the risk-budget pill. | `desk-v2.js` (`renderStrip`) | The strip shows risk used and no ₹ P&L. Personal trades is unchanged. | node strip test + e2e |

Suggested order: 1 → 3 → 2 → 4 (T-611 first, because it answers request (a) on its own), then T-612: 5 → 7 → 8 → 9
→ 6 (stage strip) → 10 → 11. Tickets 1, 3, 5, 10 and 11 are small, have named files and a test command, and fit Codex's smallest
model. Tickets 7 and 8 touch the alert and banner path: Claude builds them and a specialist reviews them.

---

## 5. Decisions for the user (multiple choice, recommendation first)

**Q1. What is the desk for?**
- **A (recommended):** ideas and alerts at every stage. Positions and P&L belong to Personal trades.
- B: keep it as today (ideas plus My trades with the closed fold).

**Q2. Your open positions on the desk?**
- **A (recommended):** positions from an MIA idea you approved stay as that idea's "Active" stage (no ₹ total). Personal
  positions with no MIA idea show only through their alerts, plus a "n personal positions → Personal trades" line.
- B: every open position keeps a row.
- C: no open positions on the desk; alerts only.

**Q3. Personal P&L in the desk strip?**
- **A (recommended):** remove the P&L pill and keep "risk budget used" (it matters for approving).
- B: keep it as today.

**Q4. Closed trades?**
- **A (recommended):** remove them from the desk entirely. A closed MIA-idea trade shows once in "Ended today" as the
  idea's final stage, with no ₹ figure.
- B: keep a collapsed "Closed today" fold.

**Q5. Case file layout?**
- **A (recommended):** seven boxes in a grid (2 columns at 1366, 3 at 1673), N/A steps as chips, a box expands in place.
- B: one horizontal row of seven narrow boxes, with details in a panel underneath.
- C: keep the tall sections.

**Q6. To fit the boxes at 1366, narrow the right column from 450 px to about 355 px?**
- **A (recommended):** yes, `clamp(340px, 26vw, 450px)`.
- B: no, keep 450 px and accept a 2-column grid at about 490 px (fewer facts per box).

**Q7. Watch-stage items (cards, plan, picks, observed)?**
- **A (recommended):** keep them in the right column under the alerts; the stage strip shows their count.
- B: give them a left-column lane too.

**Q8. Ideas the engine tracks after you did not approve them (paper)?**
- **A (recommended):** they never show as Active. Their final result shows in Ended today labelled "paper", with no
  sound.
- B: hide them entirely after the approval window.
