# Approve to track: the trader's experience (UX design, 18 Oct 2026)

Companion to `docs/designs/approve-to-track-2026-10-18.md` (the "first design": states, server and alert changes,
tickets AT-1..AT-14). This one says what the trader sees, hears and does. Design only: no code, config or board change.
Owner inputs weighed (18 Oct): drop "observe mode" as a word; a call or put already bought from an alert is picked up
and tracked end to end automatically; approving means "I rely on this and may put money in".

---

## Summary (one screen)

1. **One question per new alert: "Am I taking this?"** The card has one main button, **Track this trade**. It records
   your decision and starts tracking. Nothing is ordered. Ignoring the card is fine: it lapses on its own, and
   dismissing it is a small secondary link.
2. **One click, no pop-up.** For a few seconds a quiet "Tracking · Undo" note sits on the card. A card whose checks
   failed is the only exception: it asks for a written reason, as it does today.
3. **You buy in Kite. The Desk notices** within about 20 seconds. The card moves from *Waiting for your buy* to *My
   trades*, with a short highlight and no sound. If the Desk is not sure which alert the buy belongs to, it asks.
4. **If you bought first, it still finds it.** A buy that matches a live alert (same contract, bought after the alert
   arrived) is picked up automatically. It is marked **"Picked up from your Kite buy"**, and a **Not this alert**
   link undoes the match at any time.
5. **A tracked trade gets one card with one plan.** It shows your buy price, the plan stop, the first target, how far
   you are towards the target or the stop as "trade R" (a ratio, never rupees), and the time left to the plan exit.
   There is one stop and one alert per event, and the card shows how old its price is.
6. **Loud only when money is at stake:** stop reached, plan exit time, expiry, or "not watched" (Kite logged out or
   stale data). Everything else is a quiet line on the card. A trade you did not track never makes a sound.
7. **After the exit** the card goes to *Ended today*. It says how the trade ended: at the plan stop, at a target, at
   the plan time, or early. The lesson ("did I follow the plan?") is a one-tap question you can answer now or in the
   evening review. What the plan would have done after an early exit is shown only in the evening review, never as a
   live regret number.
8. **Calm at the open.** When many alerts arrive, they queue quietly in rank order. Your tracked trades always stay on
   top and are never grouped or silenced. Only your top-ranked new alert chimes.

**Owner decisions still needed** (my recommended answer is in bold):
- **U-1 Button wording:** **"Track this trade"** (internally still "approve") rather than "Approve".
- **U-2 Pick-up scope:** pick up automatically **only buys made after the alert arrived and while it was live**.
  A buy made earlier gets a one-tap "Track with this alert's plan" instead.
- **U-3 Desk order:** **My trades at the top of the left column**, then alerts to decide, then waiting.
- **U-4 What the plan would have done after an early exit:** **evening review only**, never on the live Desk.
- **O-2 / O-4** from the first design (not asked yet): **engine signals stay not trackable** until they have
  evidence; **a stop reached on an alert you did not track is quiet**.

---

## 1. Ground rules this design keeps (checked in code and the board, 18 Oct)

- Nothing is ever ordered, modified or cancelled. Every action label or tooltip that records something says "recorded
  only" once, in the tooltip, not on every card.
- **No P&L figure on the Desk** (owner Q3, 9 Oct, T-612.7; strip without a P&L pill, `desk-v2.js` ~257). **Trade R is
  allowed:** the Desk row metric is the Tracker's `r_multiple_now` (`desk-model.js positionRow`). It is the trade's own
  move measured against its own stop distance. **Personal 1R / R budgets are gone** (T-882 / T-887). So the Desk may
  say "+0.6 R" for a trade, never "R of your budget". The case file shows open risk in rupees ("at current stop"),
  which is risk, not P&L. Rupee P&L stays on Review and Personal trades.
- Alert tiers and sounds come from `config/alerts.yaml` (ISA-18.2 load control: CRITICAL never grouped, capped or
  silenced; ACTION visible with no sound; INFO silent). The sound families come from `alerts-fx.js`: siren (stop),
  coins (target or exit), chime (approaching), consider (stale). New-idea chime: top-ranked only, none after 14:45.
  The opening quiet window is 0.
- Trading mode SHADOW, Telegram forwarding OFF, AI never approves or sizes, fail-closed gates, D-006 advisory limits,
  honest STALE / closed / TEST labels. One list on the left (T-846), card rows of 64 px. The phone has three tabs:
  Active / Ideas / Watch.
- No "Athena" anywhere on screen (owner, 17 Oct).

---

## 2. Core journeys (what he sees and hears)

Names on screen used below:
- **Decide** (lane: alerts waiting for his yes or no)
- **Waiting for your buy** (approved, not bought yet)
- **My trades** (open positions)
- **Ended today**
- **Watching** (plan, picks, engine signals: "watch only · not proven yet")

### (a) The main path: alert → track → buy → manage → exit → review
1. **10:07: an alert arrives.** A card appears at the top of *Decide*: `NIFTY 24500 CE · buy above 112 · SL 98 · T1 130
   · exit by 11:10`, with the checks line `checks OK` and its age `new · 10:07`. If it is the top-ranked alert, he hears
   one soft chime. Otherwise there is no sound. The card has a thin amber left edge (needs a decision).
2. **10:08: he presses `Track this trade`** (or `Shift+T` on the selected card). The card shows "Tracking ·
   Undo (8 s)". When the undo window ends, the card slides to *Waiting for your buy* with
   `waiting for your buy · 32 min left`. There is no sound and no dialog.
3. **10:09: he buys 2 lots in Kite at 114.** The Desk polls about every 15 s, so 3-20 s later the card moves to *My
   trades*: `Bought 114 (plan 112) · tracking`. The card is highlighted once for about 2 s. There is no sound: it is
   confirming what he just did.
4. **10:09-10:40: he holds.** The card shows `+0.4 R` (from the Tracker), `SL 98 · T1 130`, `exit in 31 min`, and
   `live · 3 s` in grey.
   - At T1-near he hears the "rise" sound once and sees a quiet line "Target 1 near".
   - At T1 reached he hears coins, and a banner says "Target reached: your plan's exit (take profit or trail)".
   - A trail moves the stop: one quiet line, "Stop trailed to 114 (your plan)".
5. **10:41: he exits in Kite.** Within about 20 s the card leaves *My trades* and appears in *Ended today* as
   `Ended · at target 1 · +1.1 R`. Under it there is one small question, "Followed the plan?  Yes · No · later". It
   never pops up and never blocks anything.
6. **Evening:** the review lists every tracked trade as plan against actual. It shows what the plan would have done
   (labelled COUNTERFACTUAL) and the lesson question for any trade still unanswered.

### (b) He bought first, without pressing Track (owner input 2)
1. A 10:07 alert, NIFTY 24500 CE, is still in *Decide*. He sees it in time and buys straight in Kite at 10:08.
2. 3-20 s later the Desk sees a buy on **exactly that contract**, made **after the alert arrived and while it was
   live**. It is the only live alert on that contract.
3. The *Decide* card disappears. *My trades* shows `Picked up from your Kite buy · tracking with the 10:07 alert's
   plan`, with a small link: **Not this alert**.
4. Everything from (a) step 4 onwards applies: the same plan, the same alerts.
5. If he clicks **Not this alert**, the trade stays watched as a personal position (generic rule levels, the same stop
   alerts) and the alert goes back to "followed for evidence". It is recorded, and there is no confirmation dialog: it
   is undoable bookkeeping.
6. Things it does **not** pick up silently:
   - **Two live alerts on the same contract, or a buy before the alert:** a quiet line on the position card,
     "Matches the 10:07 alert · Track with its plan?" (one tap).
   - **An alert whose checks REFUSED it** (incoherent levels, a notice): no plan is attached. The card says
     "Matches an alert whose plan failed checks · watched with standard rules".
   - **A buy on a different strike or expiry:** never matched (exact contract only).
7. Picked-up trades are marked "after entry" in the record and kept out of the tracked-alert quality statistics, as the
   first design says (O-3).

### (c) He tracks but never buys
1. The *Waiting for your buy* card counts down: `waiting · 32 min left`, then `5 min left` in grey. The countdown
   never turns red: there is no false urgency to enter.
2. **If the plan breaks before he buys** (stop crossed, or the idea is invalid), the card turns grey with
   `Plan no longer valid · stop crossed 10:21` and leaves the lane after about 60 s. He sees one quiet ACTION line and
   hears no sound. It reports facts, and does not tell him "do not enter".
3. **At lapse** (the idea's end, or the session close) the card goes to *Ended today* as `Tracked, not bought`, grey.
   There is no sound.
4. He can also press **Stop tracking** at any time. It records a skip and is the same as today's `Skip`, without the
   `window.confirm`.
5. Kite unreadable while waiting: the card says `buy not seen yet (Kite not readable since 10:30)`, never "not bought".

### (d) Early exit, partial exit, averaging down
- **Early exit** (he sells before the stop, target or time): *Ended today* says `Ended · you exited early · +0.2 R`.
  Nothing is shown about what the plan did afterwards. The lesson question offers reason chips from the fixed
  `FAILURE_CODES` list.
- **Partial exit** (sells 1 of 2 lots): the card stays in *My trades* and shows `1 of 2 lots left · sold 1 at 128`.
  The plan levels and R are unchanged (the Tracker R is per unit). One quiet INFO line. It ends only when the last lot
  is sold, and *Ended today* then shows `Ended · in two parts`.
- **Adding** (buys more, at a lower or higher price): `POSITION_ADDED` (INFO) gives the line `Added 1 lot at 104 ·
  avg now 109 · plan stop unchanged 98`. The case file's "risk at current stop" figure updates in rupees. The Desk
  never says "averaging down" and never comments on it (no advice). The plan stop is never moved for him.
- **He moves his own stop in Kite:** his stop wins and the card shows `SL 105 (yours)`. `USER_STOP_MOVED` gives a quiet
  line. There is only ever one stop on the card.

### (e) Stop, target, time, stale data, Kite logout
| Event | Card | Sound / banner | Ack |
|---|---|---|---|
| Stop near | amber `SL 98 · 3 pts away` | siren once (warn, as today) | none |
| **Stop reached** | red edge `Stop reached 98 · your plan says exit` | **siren ×3 (20 s apart), banner** | `A` / Acknowledge |
| Target 1 near / reached | green line / banner `Target reached: your planned exit` | rise / coins, banner on reached | Acknowledge |
| Plan exit time near | `exit in 5 min` | coins once (warn) | none |
| **Plan exit time reached, still holding** | red `Plan exit time 11:10 passed` | **coins + banner** (CRITICAL) | Acknowledge |
| Still holding N min later | same card, `passed 10 min ago` | **one** re-fire (AT-6), then silence | Acknowledge |
| Expiry exit | as plan exit | CRITICAL | Acknowledge |
| **Price stale** (no tick for N s) | the whole card greys, R shows `R —`, `STALE · last 10:31` | consider sound, banner | clears itself when the price returns |
| **Kite logged out / positions unreadable** | every tracked card greys and is outlined: `NOT WATCHED since 10:31 · check Kite` | siren, banner held until it recovers | stays until watched again |
| Market closed | `market closed · last price 15:30` | none | n/a |

Rules:
- A stale or not-watched card **never shows a live-looking R**: the R is dashed out, and the last known value moves to
  the case file with its time.
- When watching returns, the card says `watching again · 10:36` for one minute, quietly.
- If the stop was crossed while the Desk was not watching, the CRITICAL fires as LATE with the delay (as today, Q-009).

### (f) The 09:15-09:30 flood
1. Six alerts arrive in four minutes. The strip's load pill turns amber and then shows "flood" (more than 10 in the
   window). Flood mode is today's: ACTION is grouped, and only CRITICAL sounds.
2. *Decide* shows them in rank order with a counter, `6 to decide · newest 09:19`. Only rank 1 chimed. Hovering the
   list freezes it (the "N new" pill, as today), so a card never jumps under the cursor while he reads it.
3. **My trades stays above Decide** (U-3) and is never grouped, so a tracked trade's stop is never buried under new
   alerts.
4. Tracking is still one click per card. **There is no "track all" button and no bulk keyboard approval**: each one is
   a deliberate decision.
5. Unanswered cards simply lapse. Cards older than their actionable window grey out with `not actionable now` and
   lose the button.
6. After the third tracked trade, the button on a fourth card stays the same (personal limits are advisory, D-006),
   but the strip shows a fact pill, `3 trades open · open risk ₹X`. Nothing is blocked and nothing is advised.

---

## 3. Information hierarchy and layout

### 3.1 Loud and quiet: one ladder for the whole Desk
| Level | Used for | Visual | Sound |
|---|---|---|---|
| 1 CRITICAL | stop reached, plan exit or expiry reached, not watched (tracked or personal held positions only) | red banner at the top of the centre column; red card edge; tab title `(!)` | yes, always (also in flood) |
| 2 ACTION | stop near, target reached, plan no longer valid on a waiting card, stale price | amber or green line on the card; no banner except target reached | warn sounds as today; none in flood |
| 3 Decide | a new alert waiting for a yes or no | amber left edge, `needs a decision` | chime for rank 1 only |
| 4 Quiet facts | bought / picked up, trail moved, lots added, stop moved by you, lapsed | grey line on the card, 2 s highlight | none |
| 5 Evidence | alerts you did not track, engine signals | Watching / Ended today, folded | never |

Fresh against stale is read in one place on every card: the **age stamp at the right end of the sub line**. It reads
`live · 3 s` in grey, then `STALE · 10:31` in amber with the card desaturated, then `NOT WATCHED` with the card
outlined. Colour is never the only signal: the word is always there.

### 3.2 Minimum words per card (64 px row: name, sub, levels)
| Card | Line 1 (name + metric) | Line 2 (sub) | Line 3 (levels) | One primary action |
|---|---|---|---|---|
| Decide | `NIFTY 24500 CE` · `112` | `buy above · checks OK · new 10:07` | `SL 98 · T1 130 · exit 11:10` | **Track this trade** |
| Waiting | `NIFTY 24500 CE` · `112` | `waiting for your buy · 32 min left` | `SL 98 · T1 130` | **I bought this** (manual link) |
| My trade (tracked) | `NIFTY 24500 CE` · `+0.4 R` | `tracking · bought 114 · exit in 31 min · live 3 s` | `SL 98 · T1 130` | **Acknowledge** only while an alert is open; otherwise none |
| My trade (personal) | `BANKNIFTY 52000 PE` · `-0.2 R` | `personal · opened 10:20 · live 2 s` | `SL 180 (rule) · T1 —` | none (or `Track with alert's plan` when it matches) |
| Ended | `NIFTY 24500 CE` · `+1.1 R` | `at target 1 · 10:41` | `Followed the plan? Yes · No · later` | the lesson chips |

Secondary actions (dismiss, stop tracking, not this alert, copy symbol, chart) sit in the case file or behind the
card's `…`. They never sit beside the primary button at the same weight.

### 3.3 Wireframes at 1366x768 (three columns, `dv-3col`: list | case file | context)

Each column holds vertical cards. There are no full-width bands except the one-line strip, which exists today.

**Idle (market open, nothing pending)**
```
┌ strip: 10:02 OPEN · NIFTY 24480 ▲0.3% · BANKNIFTY … · VIX 13.1 · Kite ✓ · Sound on · Desk|Review ───────────┐
├──────────────────────────┬────────────────────────────────┬──────────────────────────────┤
│ MY TRADES  0             │  (case file: empty)            │ Market context (direction,   │
│  No open trades.         │                                │  levels; "context, not a     │
│ DECIDE  0                │  Nothing selected.             │  signal")                    │
│  No alert to decide.     │  New alerts appear on the left │ Alerts today  0              │
│  Last alert 09:48.       │  and chime only when top-ranked│                              │
│ WAITING FOR YOUR BUY 0   │                                │ Watchlist cards              │
│ ▸ Watching  4  (folded?) │                                │                              │
│ ▸ Ended today 2 (folded) │                                │                              │
└──────────────────────────┴────────────────────────────────┴──────────────────────────────┘
```
"Last alert 09:48" tells him the feed is alive. An empty lane is not mistaken for a broken Desk. If the Orchestrator is
down, the whole list greys, as today (T-886).

**Alert pending a decision**
```
├──────────────────────────┬────────────────────────────────┬──────────────────────────────┤
│ MY TRADES  0             │ NIFTY 24500 CE · buy above 112 │ Context                      │
│ DECIDE  1                │ ① Alert   new 10:07 (40 s)     │ Alerts today 1               │
│ ┃NIFTY 24500 CE     112  │ ② Plan    E 112 SL 98 T1 130   │                              │
│ ┃buy above·checks OK·10:07│           exit by 11:10       │                              │
│ ┃SL 98·T1 130·exit 11:10 │ ③ Checks  OK (5 of 5)          │                              │
│ ┃      [Track this trade]│ ④ Size    1 lot ₹2,800 · risk  │                              │
│ WAITING FOR YOUR BUY 0   │           at stop ₹980 (facts) │                              │
│ ▸ Watching 4             │ ⑤ [ Track this trade ] Shift+T│                              │
│ ▸ Ended today 2          │    Dismiss · recorded only     │                              │
└──────────────────────────┴────────────────────────────────┴──────────────────────────────┘
```
(┃ = the amber "needs a decision" edge.) The case file keeps the seven steps. Step ⑤ is the same single button.

**Waiting for the buy**
```
│ MY TRADES  0             │ NIFTY 24500 CE · tracking      │
│ DECIDE  0                │ ⑤ Tracked by you 10:08         │
│ WAITING FOR YOUR BUY 1   │ ⑥ My trade: buy not seen yet   │
│  NIFTY 24500 CE     112  │    (Kite read 10:09:40, 6 s)   │
│  waiting · 32 min left   │    [ I bought this ]           │
│  SL 98 · T1 130          │    Stop tracking               │
```

**Holding 1-3 tracked trades** (with one CRITICAL)
```
├──────────────────────────┬────────────────────────────────┬──────────────────────────────┤
│ MY TRADES  3             │ ■ STOP REACHED · BANKNIFTY     │ Context                      │
│ ▌BANKNIFTY 52000 PE -1.0R│   52000 PE · 98 · your plan    │ Alerts today 7 (1 critical)  │
│ ▌Stop reached 98 · exit? │   says exit   [Acknowledge A]  │                              │
│ ▌SL 98 · live 2 s        │ ─────────────────────────────  │                              │
│  NIFTY 24500 CE   +0.4 R │ NIFTY 24500 CE · tracking      │                              │
│  tracking·exit in 31 min │ Plan (as tracked 10:08) | Now  │                              │
│  SL 98 · T1 130 · live 3s│ entry  112        | bought 114 │                              │
│  RELIANCE 2900 CE   R —  │ stop    98        | 98 (plan)  │                              │
│  STALE · last 10:31      │ T1     130        | 16 pts away│                              │
│  SL 41 · T1 52           │ exit  11:10       | 31 min left│                              │
│ DECIDE  2                │ R now +0.4 · risk at stop ₹3,200│                             │
│  …                       │ Early-exit warnings: none      │                              │
│ WAITING 0 · ▸Watching ▸Ended                              │                              │
└──────────────────────────┴────────────────────────────────┴──────────────────────────────┘
```
(▌ = red CRITICAL edge.) At 1366x768 three trade cards (3 × 64 px plus the heading, about 230 px) leave room for at
least two *Decide* cards above the fold. Three is the design target. A fourth or later trade scrolls inside *My
trades*, and the lane heading keeps the count and any red dot visible.

**After the close (15:30+)**
```
│ MY TRADES  0 (or carried: "carried · market closed 15:30")│
│ DECIDE  0 · Market closed: alerts resume 09:15 Mon        │
│ ENDED TODAY 4 (open, not folded after the close)          │
│  NIFTY 24500 CE   +1.1 R  at target 1 · 10:41             │
│  Followed the plan?  Yes · No · later                     │
│  BANKNIFTY 52000 PE -1.0 R at plan stop · 11:02           │
│  RELIANCE 2900 CE  tracked, not bought                    │
│  → Evening review: plan against actual (Review tab)       │
```

### 3.4 Lane order (U-3)
Today the left column runs in lifecycle order: To approve, Approved · waiting, Active, Watching, Ended (T-846).
Recommendation: **My trades, Decide, Waiting, Watching, Ended.** The reason is that held money is the only thing that
can hurt him in the next 30 seconds. Trading terminals keep the positions panel pinned above the order or idea panel
for the same reason. When *My trades* is empty its lane is one line high, so the idle Desk still opens on *Decide*.
`g 1-5` follows the new order.

---

## 4. Interaction details

**Track (approve):**
- Primary label **Track this trade**. Tooltip: "Records that you are taking this alert, so the Desk tracks it end to
  end. Recorded only; nothing is ordered."
- One click, no `window.confirm`. A confirm dialog during the open trains him to click through confirms, which weakens
  the confirms that matter.
- **Undo window: 8 s**, done on the client. The decision is sent only when the window ends, so the server keeps its
  one compare-and-swap PENDING → APPROVED and no "un-approve" state is needed. If he closes the tab within the 8 s, the
  card is simply not tracked, and it is still pending on reload: a safe failure.
- After the undo window, **Stop tracking** (= today's Skip) is the undo while waiting.
- Gate states, unchanged from today:
  - **REFUSED:** there is no button, only a grey reason line, for example "no live option quote".
  - **OVERRIDE:** the button reads **Track anyway…** and opens the reason box, of at least `min_override_chars`. This
    is the only place with a second step.
  - **TEST:** never trackable.
- Read-only (remote or phone without the live session): no buttons, and the line "view only on this device".

**Picked up from your Kite buy:**
- The card says `Picked up from your Kite buy` in the sub line the first time. The case file keeps "Tracked: picked up
  after entry at 10:08 (matched 10:07 alert, exact contract)".
- **Not this alert** works throughout the trade, with no dialog, and appears in the history. After it, the card
  reads `personal`.
- An ambiguous match never auto-links. It shows the chooser that exists today (`chooser(row, …)`).

**What tracked adds, visibly, against personal:**
| | Tracked | Personal (untracked) |
|---|---|---|
| Sub line | `tracking` | `personal` |
| Levels | the plan's (or your Kite stop) | generic rule levels, marked `(rule)` |
| Plan exit time and the overdue reminder | yes | no |
| Early-exit warnings | yes | yes |
| CRITICAL stop alerts | yes, one per event | yes |
| Ended today plus the lesson question | yes | no (Review → closed trades) |
| Evening plan against actual | yes | no |

**Keyboard** (adds to today's sheet in `buildPop`; checked against the keydown handler, `desk-v2.js` ~2338-2352, where `t` is already the tier filter, so tracking uses Shift):
- `Shift+T`: track the selected Decide card (Shift makes it deliberate; lower-case `t` keeps cycling the tier filter).
- `U`: undo during the 8 s window.
- `X`: dismiss (asks nothing; recorded).
- `B`: "I bought this" on a waiting card.
- `Y` / `N`: answer the lesson question on a selected ended card.

There is deliberately no key for "Track anyway", which needs the reason box. Today's `a`, `Shift+A`, `s`, `j/k`, `g`
keys are unchanged. `Shift+A` still never acknowledges CRITICAL.

**Phone (portrait, around 390 px; tabs Active / Ideas / Watch):**
- The Active tab opens first when he holds anything, and Ideas otherwise.
- Tracking works on the phone only when that device is a live session. Otherwise it is view only, as today, because
  remote clients are refused by the server.
- One card per screen width. The primary button is full card width and at least 44 px high. Secondary actions go in
  the card's `…` sheet.
- A CRITICAL banner is sticky at the top of every tab. The tab badges count what needs him (an `Active 2 ●` red dot for
  CRITICAL).
- Sound plays only when the browser was unlocked by a tap, and the strip says "Enable sound" otherwise (today's T-909
  button). A phone is never the only alarm path for a held trade: the "not watched" state shows on every device.

---

## 5. What NOT to do (and how this stays decision support)

1. **No P&L ticker, no red and green rupee numbers flashing.** A live rupee figure invites chasing and revenge trades.
   Trade R plus the plan distances answer "how is it going" without the money emotion. This keeps owner Q3.
2. **No countdown pressure to enter.** The waiting countdown is grey and never red, and there is no "only 2 min left!".
   Urgency belongs to exits (risk), never to entries (opportunity).
3. **No imperative advice.** Write "Stop reached · your plan says exit", never "SELL NOW". Write "Plan no longer
   valid", never "do not enter". Write "lots the cash allows: 3", never "buy 3 lots". AI text never appears on a card
   as a recommendation.
4. **No confidence theatre.** No stars, percentages or "high conviction" badges on alerts. When a hit rate is shown,
   it shows with its n and its source, and engine signals keep "watch only · not proven yet".
5. **No bulk approve, no auto-track by rank.** Tracking means "I rely on this", so it must be a decision per alert.
6. **No modal dialogs during market hours,** except the override reason. Modals steal focus from a CRITICAL banner.
7. **Never two alerts or two stops for one trade** (G1 / AT-2). Duplicate alarms teach the trader to ignore alarms.
8. **No layout jumps.** Cards never reorder under the cursor (hover freeze, as today), and a new card never pushes a
   held trade off screen. My trades on top serves the same goal.
9. **Never hide staleness to look tidy.** A dashed R with "STALE · 10:31" beats a frozen number.
10. **No live regret.** "If you had held: +2.3 R" during the session pushes the next trade. Counterfactuals go only in
    the evening review, labelled COUNTERFACTUAL.
11. **No gamification:** no streaks, scores, confetti or "win rate today" on the Desk.
12. **Do not use "approve" in a way that sounds like authorising an order.** Hence U-1.

---

## 6. Where I disagree (with the first design or the owner's inputs)

| # | First design / owner input | My view | Recommendation |
|---|---|---|---|
| 1 | Button "Approve · track this trade" (design §1.2) | "Approve" reads to a retail F&O trader like a broker authorisation, and contradicts "nothing is ordered" | **"Track this trade"** on screen; the API and records keep APPROVED (U-1) |
| 2 | Owner input 2, "automatically adopt" any matching position; the existing `window_before_approval_minutes: 30` | Auto is right for the clean case. But a buy made **before** an alert existed was not made from it, and adopting it inflates "tracked" evidence and attaches a plan he never saw | Auto only for an exact contract bought **after the alert arrived and while it was live**, with one candidate; otherwise one-tap offer; **Not this alert** always available (U-2). Note: this replaces user decision D2 (5 Oct, "an unapproved match is a hint only", `config/ideas.yaml` comment); record it in DECISIONS when built |
| 3 | Waiting row "plan failed, do not enter" (§4.2) | "do not enter" is an instruction | "Plan no longer valid · stop crossed 10:21" (fact) |
| 4 | Ended row shows "the counterfactual plan result" (§4.2) on the Desk | live regret drives revenge trades | Desk shows how it ended plus R only; the counterfactual goes in the evening review only (U-4) |
| 5 | "One-tap lesson prompt" at close | asking at the emotional moment gets rushed answers | non-blocking chips with **later**; unanswered ones carry to the evening review |
| 6 | Owner input 3, "willing to invest" | tracking must not imply sizing or a recommendation to put money in | the case file shows sizing **facts** (lots the cash allows, risk at stop) only, as today (T-882) |
| 7 | Lane order: lifecycle (T-846) | held positions are the highest stake | My trades first (U-3) |
| 8 | First design: no undo; the existing Skip uses `window.confirm` | confirms slow him at the open; there is no undo of an accidental approve | an 8 s client undo before sending; Stop tracking and Skip without confirm (both are undoable bookkeeping) |
| 9 | ENTRY_DETECTED is ACTION without sound (AT-7) | agree: it confirms his own action. But ACTION counts towards the load window and could push a flood | **AT-7 as INFO tier** (counted 0) with a 2 s card highlight; no sound |

I agree with the rest of the first design: one plan and one alert per trade, the plan-exit re-fire once, quieter
untracked alerts (O-4), engine signals not trackable yet (O-2), and stocks getting the same tracking.

---

## 7. Build list (prioritised; small; mapped to the AT tickets)

Tests follow `docs/COMMANDS.md`: pytest in WSL with `TMPDIR=/dev/shm`; Desk browser suites
`node tests/e2e/<suite>-ui.cjs` with `PLAYWRIGHT_MODULE` set; JS unit tests `node tests/<file>.js`. Every UI item has a
Playwright test on fixtures with a fixed clock that fails on the old behaviour. Layout items add or update a baseline,
with the reason recorded.

**Phase A: makes tracking trustworthy (server first; no visible change yet)**
| # | What | Files | Acceptance (incl. the trader's UX check) | Maps to |
|---|---|---|---|---|
| UX-A1 | One plan per tracked trade | as AT-1 | the trade card's SL equals the tracked plan (or his Kite stop) | AT-1 |
| UX-A2 | One alert per event per trade | as AT-2 | UX: on a fixture where the stop is reached, he hears the siren sequence once and sees one banner, not two | AT-2 |
| UX-A3 | Pick up a Kite buy made from a live alert (U-2 rules) | `ideas/monitor.py _auto_link`, `config/ideas.yaml` (link window: after alert, while live) | exact contract + after alert + one candidate → ENTERED, history "picked up after entry"; buy before alert → hint only; two candidates → chooser | AT-9 (made automatic) |
| UX-A4 | Stock alerts trackable | as AT-3 | — | AT-3 |

**Phase B: the Desk you see (desk v2, Claude lane)**
| # | What | Files | Acceptance | Maps to |
|---|---|---|---|---|
| UX-B1 | Words: "Track this trade", "Decide", "Waiting for your buy", "My trades", "watch only · not proven yet"; no "observe" string | `dashboard/desk-model.js` (LANES titles, observed copy ~506), `desk-v2.js` (button ~1894, STAGE_WHY, keys sheet) | a fixture Desk has no "observe" or "approve" text visible; UX: a first-time reader can say what the button does | AT-11, AT-14 |
| UX-B2 | One click with an 8 s undo; Stop tracking and Skip without confirm | `desk-v2.js` (`decide`, `act.id === 'skip'` ~1912) | pressing U within 8 s sends nothing (network assert); after 8 s, one POST; UX: an accidental click is undone without a dialog | new |
| UX-B3 | My trades first in the left column | `desk-model.js COLUMNS.left / laneOrder` | with 3 tracked trades at 1366x768, the trades and 2 Decide cards are visible without scrolling (baseline) | new |
| UX-B4 | Waiting card: countdown (grey), "buy not seen yet", "plan no longer valid" | `desk-model.js waitingRow` (any exchange) | the fixed clock moves the countdown; Kite unreadable → "not seen yet"; UX: nothing turns red before a buy | AT-11 |
| UX-B5 | Tracked trade card: `tracking`/`personal`, `Picked up from your Kite buy`, "Not this alert" | `desk-model.js positionRow`, `desk-v2.js` actions, POST `/links/{id}/unlink` (exists) | Not this alert → the card reads `personal` and the rule levels show `(rule)` | AT-11, AT-14 |
| UX-B6 | Plan-against-now card in the case file | `desk-model.js caseSteps` step 6 | values from the stored snapshot; a stale price dashes R; no rupee P&L (assert) | AT-12 |
| UX-B7 | Stale and not-watched treatment of the whole card | `desk-model.js positionRow`, `desk-v2.css` | stale fixture: card desaturated, `R —`, "STALE · hh:mm"; UX: in 2 s a trader can say which trade is not live | new (extends T-886 greying) |
| UX-B8 | Keys Shift+T / U / X / B / Y / N | `desk-v2.js` keydown, `buildPop` | each key works on the selected card; no key acknowledges CRITICAL | new |

**Phase C: closing the loop**
| # | What | Files | Acceptance | Maps to |
|---|---|---|---|---|
| UX-C1 | Ended: how it ended plus R; non-blocking lesson chips with "later" | `desk-model.js` ended rows, `desk-v2.js`, POST journal | one answer per trade, persisted; "later" leaves it for the evening; no counterfactual on the Desk (assert) | AT-4, AT-5, AT-13 |
| UX-C2 | Plan exit overdue, one re-fire | as AT-6 | fixture: exactly one extra CRITICAL, then silence | AT-6 |
| UX-C3 | Evening review: tracked trades, plan against actual, the counterfactual labelled, unanswered lessons | `dashboard/desk-review.js` | — | AT-13 (review part) |
| UX-C4 | Entry seen as an INFO fact with a 2 s highlight | `config/alerts.yaml`, `alerts-fx.js` | not counted in the load window; no sound | AT-7 (tier changed) |
| UX-C5 | Untracked stop reached is quiet | as AT-8 | — | AT-8 (O-4) |

**Phase D: phone polish.** A full-width primary button of at least 44 px; Active opens first when holding; the `…`
sheet. Test: `desk-v2-*-ui.cjs` at 390x844.

**Order:** A1-A2 → B1, B2, B4, B5, B7 → A3 → B3, B6, B8 → C → D. A3 (pick-up) comes after the cards can show "Picked
up" and "Not this alert", so the trader never meets an automatic match he cannot see or undo.
