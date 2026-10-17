# Desk UI re-ramp: specification (16 Oct 2026)

**Status:** proposal for ONE ticket, to be built by Codex. Read-only research; no code, test, baseline or board change was made.
**Surface:** Desk v2, the trading desk served by the Orchestrator (`mia/orchestrator/dashboard/`, plain JS, no React), :8001; in the
Docker stack it is reached through the client proxy at `http://127.0.0.1:3300/orchestrator-ui`.
**Owner's complaint (16 Oct):** the Desk is hard to read. The selected-card area wastes space, the user has to scroll even when the
screen has room for every detail, and too much has to be read as long text. Wanted: a neat, clean UI where details are visible
without reading long sentences.

**How the evidence was gathered.** The live Desk had no rows at 20:15 IST (after the close: `/monitor` queue 0, active 0), so every
measurement below was taken on the **SIMULATED fixture of `tests/e2e/desk-v2-ui.cjs`**. That fixture server was run unchanged from a
scratch copy, with the page clock shifted to 11:30 IST in session. The fixture has 4 ideas to approve (one DECIDE, one BLOCKED, one
HELD, one CHASE), 1 approved waiting idea, 12 open positions (one with a CRITICAL `STOP_HIT`, one with an ACTION `TARGET_1_HIT`),
watch rows and 80 ended rows. The page was opened in the built-in browser at **1920x1080, 1536x864, 1366x768 and 1280x720**, and
measured with `getBoundingClientRect` scripts. Only selection, Esc and step-open clicks were made. Nothing was approved, rejected,
acknowledged, submitted or changed, and Kite was never touched.

---

## 1. Findings

Severity follows the mission scale (`docs/missions/2026-10-ui-quality-mission.md` §6): P0 = wrong trading information, a misleading
status or a blocked workflow; P1 = a broken primary workflow; P2 = inconsistent or responsive-layout fault; P3 = cosmetic.
"Measured" means measured in the browser on the fixture, with the selected row named.

| # | Finding | Evidence (measured) | Where | Sev |
|---|---|---|---|---|
| F1 | **CRITICAL and URGENT banners are clipped inside a fixed-height strip and need a scroll.** On the wide desk (≥1200 px) the strip above the case file (`.dv-right`) is fixed at 76 px (100 px below 1560 px) with `overflow-y:auto`. The context line takes the first 30 px. The URGENT banner (96 px) is cut, and the desk's own CRITICAL banner (`STOP_HIT 11:29 · 89.50`) is entirely below the fold of that strip. The STALE-prices banner lands in the same hidden overflow. | `.dv-right` clientHeight 76 / scrollHeight 192 at 1920 (116 px hidden); 100 / 275 at 1536; 100 / 313 at 1280. The CRITICAL banner's top is 156 px inside a 76 px box. | `desk-v2.css:659`, `:680`, `:526-528`; `desk-v2.js:369-378` (banners placed inside `rightCol`) | **P0** |
| F2 | **The selected-card pane is mostly empty on large screens.** The 7 steps are boxes fixed at 148 px (row 1) and 113 px (row 2), each showing at most 4 facts. Below them is a chip row, then nothing. At ≥1800 px the side cards move to a 300 px column, so the space under the boxes is blank. | 1920x1080: the boxes cover **21 %** of the case pane for an idea and **12 %** for a position. Blank area under the content: idea 553 px x 1124 px ≈ **45 %** of the pane; position 676 px ≈ **56 %**. 1536x864: boxes 38 % (idea) and 22 % (position). Inside the boxes, **33 %** of each box's area is padding or empty, and the value column ends 63-392 px before the box's right edge. | `desk-v2.css:575-587`, `:445`, `:452`; `desk-v2.js:1169-1250`; `desk-model.js:1548` (`HEADLINE_MAX 4`) | P1 |
| F3 | **Details sit behind clicks, and opening one moves the summary away.** The full content of a step (its lines, notes, ladder) is only in the "detail row". A click opens it and `scrollIntoView` scrolls the case body, which pushes the box row (entry / stop / targets) out of view. | 1366x768, `q:25100`, step 2 opened: detail 460 px tall, case-body scroll range 227 → **693 px**, detail top moves to y=297 and the box faces scroll above the viewport. 1280x720: case-body scroll 296 px **before** anything is opened. | `desk-v2.js:1282-1289` (`openBox` → `scrollIntoView`), `:1253-1275` | P1 |
| F4 | **No freshness or age in the case file header.** The idea's quote age ("17 s") appears only in the list row's sub-line, which is cut by an ellipsis. The case header shows the name, kind, tags, symbol and buttons, but no age and no "as of" time. A stale position is shown in grey text in box 6 only. | 1366: case header (67 px) text has no age token. The list sub-line reads `…triggered 11:25 IST · now 1…` (ellipsis). | `desk-v2.js:1077-1123` | P1 |
| F5 | **The list column spends 175-181 px on chrome before the first row**, made up of 2 rows of desk tabs, the stage strip, the tier-filter chips and, at 1280, a 2-line key legend in the footer. | List header 181 px at 1366 and 1280, 175 px at 1536. Rows fully visible: **4 at 1280x720, 5 at 1366x768, 6 at 1536x864**. | `desk-v2.css:488-502`, `:631`, `:80`, `:126`; `desk-v2.js:270-353` | P1 |
| F6 | **The same levels are repeated up to 6 times** for one idea: list row `E 100.00 · SL 80.00 · T1 130.00`; box 2 facts; box 2 mini-ladder labels; and, once box 2 is opened, the lead sentence, the 4 key cards and the price ladder. The side is shown 3 times (header kind, box 2 chip, row sub-line). The "nothing is ordered" disclaimer appears 3 times (header label, box 5 "Records", the step notes). | 1366, `q:25100`, step 2 open: entry / stop / T1 in 6 places. | `desk-v2.js:1086-1088`, `:1291-1306`, `:1424-1434`; `desk-format.js:290-307`; `desk-model.js:1340-1350`, `:1483-1487` | P2 |
| F7 | **Long prose where a label and value would do.** These visible text blocks are over 12 words. AI panel "This row has no MIA idea or decision behind it: nothing for the AI to explain. You can still ask about today below." (23 words). Idea lead sentence (27 words). Position risk sentence (25+ words). Watch lead (30+ words). NA line "Steps 3–6 · Evidence, risk, decision and your trade don't apply to an observe-only signal." (15 words). The stale banner (20 words). The CRITICAL banner tail "· your decision; MarketMind places no orders". The context-card fallback (28 words). Full list in §3. | measured on `pos:p3`, `obs:o1`, `plan:today`, step 2 open | `desk-format.js:238, 249, 297, 315, 376-379, 450, 457`; `desk-ai.js:290`; `desk-v2.js:719, 726-734, 1067` | P2 |
| F8 | **The status strip wraps to 2 rows below 1600 px** and the right strip adds 76-100 px, so the case file starts at y≈194-198. | Case pane top: y=140 at 1920; y=194 at 1366 and 1280; y=198 at 1536. | `desk-v2.css:37`, `:685-691`, `:659`, `:680` | P2 |
| F9 | **Box contents are low-value and fixed in count.** For a new idea, box 1 spends its 4 facts on `Event NEW IDEA / Detected / Tier DECIDE (no siren) / Sound top-ranked #1`. Box 5 spends 2 facts on `Status YOUR DECISION / Records your decision only · nothing is ordered`. Meanwhile spread, volume/OI, quote age, break-even and the rule reason are only behind clicks. | 1366, `q:25100` facts dump | `desk-model.js:1314-1319`, `:1483-1487` | P2 |
| F10 | **Number and age formats are inconsistent.** Rupees: `₹1,432.9` (one decimal, `money()` uses max 2 decimals), `₹2,85,000`, `−₹1,300`. Percent: `2.5 % of 1-lot risk` (with a space) next to `+1.5%`. Ages: `3s` in rows, `Kite 2800 s STALE` and `Prices 2800 s old` in the strip and banner (47 minutes written in raw seconds), `28 s old` on the context line. | t589 fixture (stale quotes) at 1280 | `desk-format.js:17`, `:169`; `desk-v2.js:614`, `:733`; `desk-model.js:1395`, `:1411` | P2 |
| F11 | **Too many font sizes (6) and too many small labels.** 12, 13, 13.5, 14, 14.5 and 17 px. 186 visible text nodes sit at the 12 px floor. Most values are 13 px. Nothing is under 12 px (the T-583 floor holds). | computed styles, 1280 | `desk-v2.css` (passim) | P3 |
| F12 | **Contrast passes WCAG AA, but box edges barely show.** Text tokens on their surfaces are 4.98-15.7:1 in dark mode (`--dv-dim` on `--dv-act-bg` is 4.98:1, the lowest) and 4.57-17.3:1 in light mode (`--dv-dim` on `--dv-s3` 4.57:1). The box border `--dv-line` on `--dv-s1` is 1.37:1, so cards separate weakly (the non-text minimum is 3:1, WCAG 1.4.11). | computed contrast ratios | `desk-v2.css:9-25` | P3 |
| F13 | **The rule basis is hidden.** The header shows `RULE-MATCH UNPROVEN` but not which rule fired. The reason ("why: …") is in the closed box-2 notes and behind the `why?` button. | 1366 header text | `desk-v2.js:1096`, `:1124-1137`; `desk-model.js:1338`, `:1703-1706` | P2 |
| F14 | **The market-context side card can show "Reading the market context for NIFTY from Insight…"** under the steps, using about 90 px, until a 6 s timer runs. It only starts counting once the card is in view, which at ≥1800 px is the far-right column. | 1366 / 1920, `q:25100` | `desk-v2.js:1517-1539` | P3 |
| F15 | **T-882 wording residue in model text the UI renders** (not caused by the layout; recorded so the re-ramp does not spread it): `"Loading this card's sizing, daily budget and card facts…"` (`desk-model.js:1424`), `'Entry sizing: not in this record (1R or the stop unknown).'` (`:1469`), `rText` fallback `'R unknown (1R not confirmed)'` (`:117`), the plan why-term `'1R and the capital cap'` (`:1710`), the glossary entry "Trade R and account R … your 1R" (`:1654`), and the give-back title `"… R at today's 1R"` (`:1078`). These are desk-model.js strings, so they are out of scope for a UI-only ticket. **New ticket (Claude lane): T-882 model wording residue.** | code read | listed | P2 (separate ticket) |

What works and must be kept: at 1366x768, with no step open, the idea's entry, stop and targets and the decision status are on screen
with no scroll (box 2 at y 303-378). The trade's own "Trade R now" is deliberately kept (af045f8d keeps `tradeR`; it is the trade's own
multiple, not a personal 1R). The strip has no P&L figure. Approve and Reject are click-only and labelled "recorded only". The
contrast tokens pass AA.

---

## 2. Target layout

### 2.1 Principles
1. **One fixed "ticket" at the top of the case pane** holds everything a trader needs to act or not act. It never scrolls, and nothing
   opens above it.
2. **Every detail is visible as a label and value.** The step boxes with "open to see more" are replaced by **fact cards that show
   every `lines` entry of the step inline**. Notes, bases and sources move into an ⓘ tooltip on the card title.
3. **Space follows content.** Fact cards flow in 2 columns (case pane under 1100 px) or 3 columns (1100 px and wider), with no fixed
   heights. On a large screen more details show; the screen never shows a blank half.
4. **Alerts that need you are never inside a scroll container.** CRITICAL, URGENT and data-health banners live in a full-width
   alert bar between the status strip and the columns.
5. **Read-only context is one line.** The NIFTY context and bias share one 28 px line above the ticket, and the details open in a
   popover, not inline.

### 2.2 Grid (all desk widths 1200 px and up; the phone layout under 700 px stays as is)

```
#desk-v2 grid:  rows  [strip 36px] [alertbar auto, 0 when empty] [main 1fr]
                cols  [list var(--dv-listw)] [case 1fr]
--dv-listw: clamp(380px, 24vw, 420px)        (1280→380, 1366→380, 1536→380, 1920→420)  lead review 16 Oct: 340 clipped the watch cards (T-531)
case pane rows: [market line 28px] [ticket auto, sticky] [facts 1fr, own scroll]
facts columns:  case pane <1100px → 2 × 1fr ;  ≥1100px → 3 × 1fr ;  ≥1500px → 3 × 1fr + aside 300px (AI · events · context)
```

Between 1200 and 1599 px the status strip **must be one row**. Below 1600 px it drops VIX, the Load pill text (dot only, the text
goes to the title), the `↻ hh:mm:ss` time (its title carries it) and the `Tour` chip. Those elements are already hidden at
1600-1799 (`desk-v2.css:475`), so this extends an existing rule.

### 2.3 Wireframe at 1366x768 (idea `q:25100` selected; numbers from the fixture)

```
y=0   ┌─────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
      │ IN SESSION 11:30 │ NIFTY 25,184.30 +103.20 │ BANKNIFTY … │ ● Kite 3s │ SHADOW · fwd OFF │ Open risk ₹1,724 │ 🔊 │Desk|Review│Live|TEST│↻│?│  36px
y=36  ├─────────────────────────────────────────────────────────────────────────────────────────────────────────────┤
      │ ■ CRITICAL  NIFTY 13th w OCT 25150 CE · STOP HIT 11:29 · 89.50                         [Show] [Acknowledge]   │  32px / line
      │ ▲ ACTION    NIFTY 13th w OCT 25250 CE · T1 HIT 11:28            +1 more ▾                                      │  (max 3 lines, then "+N")
y=104 ├──────────────────────────────┬──────────────────────────────────────────────────────────────────────────────┤
      │[Opt buy 4][Opt sell 0][Equity 0][⋯]│ NIFTY ▲ Trend up · R 25,250 · S 25,100 · checks PASS · 28s ▸ │ Bias CALLS 10:05 ▸│ 28px
      │ Watch 3 · Trig 1 · Appr 4 · Wait 1 · Open 12 · End 80  ⚲ │├──────────────────────────────────────────────────────────┤
      │ TO APPROVE · 4                 │ NIFTY OCT 25100 CE   [▲ BUY CE · bullish] [DECIDE] [OPTION · may carry]         │ ticket
      │◇ NIFTY OCT 25100 CE  R:R 1.50  │ [exp 27 Oct · 11d]  ● quote 17s · detected 11:25          recorded only [Approve][Reject] │
      │  ▲ BUY CE · 11:25 · 101.50 · 17s│ NIFTY26OCT25100CE [Copy] [Open Kite ↗] [Chart]                                │
      │  E 100.00 · SL 80.00 · T1 130.00 DECIDE│ ┌ENTRY ≥──────┬STOP─────────┬T1──────────┬T2──────────┬NOW─────────┐   │
      │◇ NIFTY OCT 25200 CE  BLOCKED   │ │ 100.00     │ 80.00       │ 130.00      │ 150.00      │ 101.50     │   │ 20px values
      │ …  (64px rows, 7 visible)      │ │ premium     │ −₹1,300/lot │ +₹1,950/lot │ +₹3,250/lot │ +1.5% · 17s │   │
      │                                │ └─────────────┴─────────────┴─────────────┴─────────────┴─────────────┘   │
      │                                │ SL ◆────────E ■──●now──────────────T1 ┆─────────T2 ┆  (premium ₹)            │ 24px
      │                                │ Basis: [Rule: SIMULATED reason ⓘ] [RULE-MATCH UNPROVEN] [Checks PASS 1/2] [Backtest —] │
y≈410 │                                ├──────────────────────────────────────────────────────────────────────────────┤
      │                                │ EVIDENCE ⓘ                         │ RISK · 1 LOT (facts) ⓘ                     │ facts grid
      │                                │ Checks       PASS · 1/2 run        │ Loss at stop   ₹1,433 all-in              │ (scrolls only
      │                                │ Backtest     UNAVAILABLE           │ Cash per lot   ₹6,500                     │  if needed;
      │                                │ Quote        OK 101.00 / 101.50 · 3s│ Lots cash allows 43                       │  the ticket
      │                                │ Spread       0.50% (≤ 2.5%)        │ Kite cash      ₹2,85,000 · 09:00          │  stays)
      │                                │ Volume / OI  480 / 5,200 lots      │ Worst case     ₹6,513 / lot               │
      │                                │ Premium      +1.5% vs entry (chase 10%)│ Break-even  48.6% hit rate             │
      │                                ├────────────────────────────────────┼───────────────────────────────────────────┤
      │                                │ TIMELINE                           │ AI ▸ (one line, opens a popover) · EVENTS │
y=768 └────────────────────────────────┴──────────────────────────────────────────────────────────────────────────────┘
```

**No-scroll budget at 1366x768.** Strip 36 + alert bar 72 (2 lines) + market line 28 + ticket ≈ 210 (header 2 x 26, levels 64,
ladder 24, basis 28, gaps 40) puts the ticket's bottom at y≈350 even with two alert lines. The facts grid gets about 400 px, which
fits Evidence and Risk (7 lines x 20 px + title) with no scroll.
**At 1280x720:** strip 36 + alert bar 72 + line 28 + ticket 236 (the header wraps to 3 lines) ends at y≈372. The ticket is complete;
the facts grid scrolls inside itself.

### 2.4 At 1536x864 and 1920x1080
- The ticket is the same, one row taller at most. The levels row adds **T3** when present.
- The facts grid has 3 columns: Evidence | Risk · 1 lot | Decision and timeline. At 1920 the aside (300 px) holds the AI line, the
  events list and the context card, beside the grid, from the ticket's bottom to the pane's bottom.
- Target: **blank area in the case pane ≤ 15 %** for the idea and the position fixture rows (measured: 45 % and 56 % today).

### 2.5 Ticket content per row kind (always inside the viewport, no scroll, at 1366x768 and up)

| Field (`data-field`) | Idea / waiting | Open position | Watch rows (pick, observed, plan, index watch, paper) | Ended / decided |
|---|---|---|---|---|
| `instrument` | contract display name (`row.name`) | `row.name` | `row.name` | `row.name` |
| `direction` | `M.ideaSideOf(...)` label with glyph ▲ / ▼ | side + qty: `▲ BUY 65 (1 lot)` | trigger side (`plainWatchLevels` side) | as idea |
| `status` | `row.chip` (DECIDE, BLOCKED, HELD, CHASE, WAITING) | `row.chip` (HOLD, STOP REACHED, T1 HIT …) | INFORMATION ONLY | `row.stage.label` |
| `horizon` | `horizonOf()` text: OPTION · may carry / SHORT TERM (0-10 sessions) / POSITIONAL (1-3 months) / INTRADAY | product tag (MIS / NRML · carried) | — | as idea |
| `age` | quote age from `liquidity.as_of` or `row.premium`; detected HH:MM | `quote_age_seconds` / STALE as of / closed · last | trigger price age if any | ended HH:MM |
| `entry` | ENTRY ≥ / ≤ trigger (unit: premium or price) | AVG entry | TRIGGER | ENTRY |
| `stop` | STOP + `−₹x/lot` | CURRENT STOP (trailed: initial in the sub-line) | STOP or "none set" | STOP |
| `target` (T1..T3) | each with `+₹x/lot` | each | T1 | each |
| `now` | premium now and % vs entry | LTP + age | last price + distance % | — |
| `basis` | rule reason (`whyLine(row).text`, cut to 8 words plus a tooltip) + RULE-MATCH UNPROVEN + Checks verdict + Backtest verdict | "Your trade" / "From MIA idea <name>" | "Information only" + family status (UNPROVEN) | decision note |
| actions | Approve / Reject (step-5 buttons, same handler) | Acknowledge (box-1 action) | none | none |

All values come from what the case file already computes: `M.caseSteps(row, …)` headline and lines, `M.levelsOfItem`, `F.plainIdea` /
`plainPosition` / `plainWatchRow` **cards** (their `sentence` is no longer rendered), `M.whyLine`. **No new number is computed** in
the view layer beyond formatting.

---

## 3. Content rewrite (old text → new text)

Rule: a visible string is at most 12 words. Anything longer becomes a label and value, a chip, an icon or a tooltip (`title`
attribute or an ⓘ popover). The full old wording stays in the tooltip, where it still adds information.

| Where (file:line) | Old visible text | New |
|---|---|---|
| `desk-format.js:297` plainIdea lead | "The idea: enter only if the premium trades above ₹100.00. Stop ₹80.00, first target ₹130.00. If the stop is hit, 1 lot loses about ₹1,300 before charges." | **Removed.** The ticket's levels row says it: `ENTRY ≥ 100.00 premium · STOP 80.00 −₹1,300/lot · T1 130.00 +₹1,950/lot` |
| `desk-format.js:238` plainPosition sentence | "You bought 1 lot (65 qty) at ₹100.00 (average). It is now ₹110.00 (+1.00 trade R)." | **Removed.** Ticket: `AVG 100.00 · NOW 110.00 · 3s · Trade R +1.00` |
| `desk-format.js:249` risk sentence | "If the price falls to the stop ₹90.00, you lose about ₹650 before charges." | Risk card row `If stop fills  −₹650 gross` (with charges when known: `−₹712 incl. charges`) |
| `desk-format.js:241` | "No stop is set, so the possible loss cannot be measured and no stop alert can fire." | Chip `NO STOP` (amber) + tooltip with the old sentence |
| `desk-format.js:315` plainIdeaRisk | "With 1 lot, if the stop is hit you lose about ₹1,432.9 including charges and slippage." | `Loss at stop  ₹1,433 all-in` |
| `desk-format.js:376-379` watch lead | "Watch only: if SIMSTK1 rises above ₹101.00 (its 20-day high), the rule would BUY with a stop at ₹95.00 (₹6.00 below, risk per share) and a first target at ₹110.00. Nothing to approve now." | Ticket: `TRIGGER ≥ 101.00 · 20-day high`, `STOP 95.00 · ₹6.00/share`, `T1 110.00`, chip `INFORMATION ONLY` |
| `desk-format.js:450` naLine | "Steps 3–6 · Evidence, risk, decision and your trade don't apply to an observe-only signal." | **Not rendered.** Cards that do not apply are omitted; one muted chip `Observe-only` in the basis row, with that tooltip |
| `desk-format.js:456-457` contextText | "Market context unavailable: Insight returned no context for NIFTY (the Insight service is not answering, or it has no data for this symbol yet). Nothing is inferred." | `Context: UNAVAILABLE` (amber) + ⓘ tooltip |
| `desk-format.js:456` | "Reading the market context for NIFTY from Insight…" | `Context: loading…` |
| `desk-ai.js:290` | "This row has no MIA idea or decision behind it: nothing for the AI to explain. You can still ask about today below." | `AI: no idea to explain · Ask ▸` |
| `desk-ai.js:290` | "Open a row: the AI explains why it fired, what to check and the data quality. Or ask about today below." | `AI ▸ Explain · Ask` |
| `desk-v2.js:719` CRITICAL banner | "NAME · stop hit at 11:29 · 89.50 · your decision; MarketMind places no orders" | `■ CRITICAL  NAME · STOP HIT 11:29 · 89.50` [Show] [Acknowledge]; the no-orders line goes to the title |
| `desk-v2.js:718` | " · this position is closed now (Personal trades)" / " · not on the desk (position not tracked)" | chip `CLOSED` / `NOT TRACKED` |
| `desk-v2.js:726` TEST banner | "TEST DATA · replay (2026-10-05) · never forwarded, never approvable · your live trades stay on top · press Live to return" | `TEST DATA · replay 05 Oct · not approvable` [Live] |
| `desk-v2.js:727` | "Orchestrator not answering (HTTP 503); retrying. Rows are the last known (11:29); nothing is inferred." | `Orchestrator DOWN · rows as of 11:29 · retrying` |
| `desk-v2.js:728` | "Positions UNKNOWN since 11:29: Trade Tracker unavailable (reason)." | `Positions UNKNOWN since 11:29 · Tracker down` + reason in the title |
| `desk-v2.js:731` | "Option quotes unavailable: …. Option ideas cannot pass the liquidity checks (shown NO QUOTE) until Kite answers again; nothing is approved or ordered." | `Option quotes UNAVAILABLE · ideas show NO QUOTE` + detail in the title |
| `desk-v2.js:733` stale banner | "Prices 2800 s old (limit 120 s): stops and targets are not watched; stop/target alerts are paused until quotes are fresh." | `⏸ Prices STALE 47m (limit 2m) · stop/target alerts paused` |
| `desk-v2.js:734` opening | "Opening: new ideas are collected silently; CRITICAL on your trades still interrupts." | `Opening · new ideas silent · CRITICAL still sounds` |
| `desk-v2.js:614` Kite pill | "Kite 2800 s STALE" | `Kite STALE 47m` |
| `desk-v2.js:170` | "Read-only here · act on the desk PC" | `READ-ONLY` (title keeps the sentence) |
| `desk-v2.js:1067` empty case | "Select a row to open its case file. Selecting never reorders the list." | `Select a row` (+ `j / k` hint as `<kbd>`) |
| `desk-v2.js:232` | "▸ Watchlist cards (0) · trigger and levels per watched idea" | `▸ Watchlist (0)` |
| `desk-v2.js:350-352` list footer | "j k move · Enter open · a ack · s snooze · c copy · f chart · t filter · ? keys · Approve is click-only" | **Removed.** The `?` button title says `Keys (?) · Approve is click-only` |
| `desk-model.js:1342` Entry condition | "only if the premium trades above 100.00 (stop-limit: trigger 100.00, limit a little above)" | `ENTRY ≥ 100.00` (sub `premium · stop-limit`) |
| `desk-model.js:1362` Quality checks | "PASS · 1 of 2 evaluated · edge NONE SHOWN" | `Checks  PASS · 1/2 run` + chip `Edge: none shown` |
| `desk-model.js:1380` Backtest | "n 40 · ₹-120/lot after costs · real option prices · UNPROVEN · LOSES MONEY in this backtest" | `Backtest  n 40 · −₹120/lot · real · UNPROVEN` (red tone when negative) |
| `desk-model.js:1393` Spread | "1.00 = ₹65/lot (2.5% of the 1-lot risk) · 0.50% (limit ≤ 2.5%)" | `Spread  0.50% (≤ 2.5%) · ₹65/lot` |
| `desk-model.js:1396` Volume / OI | "480 lots (limit ≥ 50 lots) · OI 5,200 lots (limit ≥ 500 lots)" | `Vol / OI  480 / 5,200 lots (≥ 50 / 500)` |
| `desk-model.js:1404` India VIX | "12.84 (close 2026-10-15) · +1.20 % 1-day · 1-year percentile 34 (n 248) · context only" | `VIX  12.84 · +1.2% · p34 (1y)` + tooltip |
| `desk-model.js:1406` Conflict | "engines disagree on NIFTY: bullish … · bearish … · information only, nothing is blocked" | chip `⚠ Engines disagree` + tooltip listing both |
| `desk-model.js:1433` 1 lot | "risk to stop ₹1,300 + charges ₹62.7 + slippage ₹70.2 = ₹1,432.9" | `Loss at stop  ₹1,433 all-in` with the sum `1,300 + 63 + 70` in the tooltip |
| `desk-model.js:1448` risk note | "Source: …; today GET /api/orchestrator/risk-day. Facts only (T-882): no personal risk percent, daily budget or capital cap; nothing is enforced or ordered. The stop is never tightened to fit." | ⓘ tooltip on the card title `RISK · 1 LOT (facts)` |
| `desk-model.js:1464` At current stop | "−₹650 if the stop 90.00 fills (from entry 100.00, gross: charges not included)" | `If stop fills  −₹650 gross` |
| `desk-model.js:1483-1487` box 5 | `Status YOUR DECISION` · `Records your decision only · nothing is ordered` | Status chip in the ticket; `recorded only` once, next to Approve |
| `desk-model.js:1317-1319` box 1 | `Event NEW IDEA` · `Detected 11:25` · `Tier DECIDE (no siren)` · `Sound top-ranked #1` | ticket `age` field `detected 11:25`; `top-ranked #1` as a chip in the basis row; Tier dropped (the status chip says it) |
| `desk-model.js:1509` stale note | "Prices 2800 s old (limit 120 s): stop/target alerts paused (the Tracker raises no price alert from a stale quote)." | ticket `age` field `STALE 47m · alerts paused` |
| `desk-v2.js:1444` | "Details: every figure, its basis and source" | **Removed** (every figure is shown; bases in ⓘ) |
| `desk-v2.js:1088` | " · approved, waiting for your entry" | status chip `WAITING · lapses 12:00 (29m)` |
| `desk-model.js:1523` waiting note | "Buy in Kite (you place the order); an exact-symbol buy links automatically, otherwise use "I took this". Bookkeeping only." | buttons [I took this] [Skip] + ⓘ tooltip |
| `desk-v2.js:1110` carry note (`carry.notes`) | multi-sentence gap / weekend notes | chips `CARRIED OVERNIGHT` `3 trading days to expiry` + ⓘ |

The model strings stay exactly as they are in `desk-model.js` and `desk-format.js`. The new wording is produced by a **new pure view
module** (§9) that maps the model's `{k, v, tone}` lines to compact labels. The model's text is kept and used as the tooltip.

---

## 4. Design system (Desk v2 tokens; same names as `desk-v2.css:8-26`, values below)

**Spacing scale (px):** 4 · 8 · 12 · 16 · 24. Card padding 8/12. Gap between cards 8. Ticket section gap 8. No other values.

**Type scale (4 sizes, replaces 12 / 13 / 13.5 / 14 / 14.5 / 17):**

| Token | Size / line | Use |
|---|---|---|
| `--dv-fs-meta` | 12 / 16, 600 caps +0.05em for labels | labels, chips, ages, card titles |
| `--dv-fs-body` | 14 / 20 | values in fact cards, list sub-lines, banners |
| `--dv-fs-title` | 16 / 22, 700 | instrument name (ticket and list row name) |
| `--dv-fs-level` | 20 / 26, 600, mono tabular | ticket levels (ENTRY / STOP / T1-T3 / NOW) |

**Colour tokens (dark; light in brackets). All text pairs are ≥ 4.5:1 on `--dv-s1` / `--dv-s2`, checked:**

| Meaning | Token | Glyph + word (never colour alone) |
|---|---|---|
| Bullish / long CE / up move | `--dv-up` #79b8ff (#1f5f99) 8.4:1 | ▲ `BUY CE · bullish` |
| Bearish / long PE / down move | `--dv-down` #f0883e (#944308) 6.9:1 | ▼ `BUY PE · bearish` |
| Stop level | `--dv-crit` #ff8a80 (#b3261e) | ◆ `STOP` |
| Target | `--dv-up` | ┆ `T1` |
| CRITICAL | `--dv-crit` on `--dv-crit-bg` 6.7:1 | ■ |
| ACTION | `--dv-act` #f2b544 on `--dv-act-bg` 7.8:1 | ▲ (triangle) |
| DECIDE | `--dv-dec` #c9b3ff on `--dv-dec-bg` 8.9:1 | ◇ |
| INFO / WAITING | `--dv-info` #9aa9bd 7.3:1 | ○ |
| Done / T1 hit | `--dv-ok` #7fd8b4 10.3:1 | ✓ |
| **Fresh** | text `--dv-tx`; age chip `--dv-mu`; dot `--dv-ok` | `● 3s` |
| **Ageing** (> 50 % of the stale limit) | `--dv-act` age chip | `● 70s` |
| **Stale** | values `--dv-dim` + dotted underline; age chip `--dv-act` on `--dv-act-bg` (4.98:1) | `⏸ STALE 47m` |
| **Market closed** | `--dv-dim`, neutral, no amber | `CLOSED · last 15:29` |
| **TEST / replay / SIMULATED** | `--dv-demo` stripes (existing `.is-test`) | `TEST` chip on every row and the ticket |
| Card border | **new** `--dv-line-strong` #4a5462 dark (3.0:1 on s1) / #9aa4b1 light | — |

The stale limit is `monitor.config.quote_stale_seconds`, read through `M.stripFacts().staleLimit`, as today. The ageing threshold
(50 %) is presentation only and labelled as such in the CSS comment. It is not a trading rule.

**Number formatting (one helper set in the new view module, built on `F.price` / `F.money`):**
- Prices and premiums: 2 decimals, en-IN grouping, tabular (`25,184.30`, `101.50`). No ₹ sign on levels; the unit is in the label
  (`premium`, `price`, `points`).
- Rupee amounts: ₹ and en-IN grouping. **Whole rupees when |v| ≥ 100** (`₹1,433`, `₹2,85,000`); 2 decimals under ₹100. Sign as
  `+` / `−` (U+2212) for a gain or a loss per lot.
- Percent: 1 decimal, no space (`0.5%`, `+1.5%`). Two decimals only where the model gives a limit with two decimals.
- Age: `<90 s → "Ns"`, `<90 min → "Nm"`, else `"Nh Mm"`. Never raw seconds above 90 (`2800 s` → `47m`).
- Time: `HH:MM` IST today, `DD Mon HH:MM` on another day (existing `F.stamp`).
- Unknown: the word `UNKNOWN` or `—` with a reason tooltip. Never 0 and never blank (existing rule).

---

## 5. Interaction

**Selection and keyboard** (keep every existing key; desk-v2.js:1846-1890):
- `j` / `↓`, `k` / `↑`: next or previous row (unchanged). The ticket updates in place with no scroll jump. The list scrolls the row
  into view (`block: 'nearest'`).
- `Enter`: focus moves to the ticket's first action (Approve if present, else Copy). `Esc` returns focus to the list.
- `1`-`7`: **scroll the facts grid to that step's card and flash it** (the `is-flash` class exists), instead of opening a detail row.
  Esc clears the flash. A step with no card (not applicable) does nothing.
- `[` / `]` tabs, `g` + `1-5` lanes, `a`, `A`, `s`, `c`, `f`, `t`, `?`: unchanged. **No key approves or rejects** (unchanged).
- Focus ring: 2 px `--dv-focus` on every focusable element (unchanged). The ticket is `role="region"` with
  `aria-label="Selected: <instrument>"`, and each level has `aria-label="Stop 80.00 premium"`.
- The tab order inside the case pane is the ticket actions, then the fact cards' ⓘ buttons, then the aside.

**States** (each with a fixture and an assertion in §8):

| State | List | Ticket | Facts grid |
|---|---|---|---|
| Loading (no `/monitor` yet) | 5 skeleton rows of 64 px (fixed height, CLS 0) | `Loading desk…` | hidden |
| Idea detail loading (`_detail === 'loading'`) | normal | levels shown (from the row) | Evidence / Risk show `loading…` rows with fixed height |
| Detail read failed (`_detail === 'error'`) | normal | normal | amber row `Evidence read failed · retrying` (+ reason tooltip) |
| Empty tab | lane empty text in one muted line (existing `lane.empty`) | `Select a row` | hidden |
| Orchestrator down (`monitorError`) | rows greyed (`is-dim`) | alert bar `Orchestrator DOWN · rows as of HH:MM · retrying` | unchanged, values `--dv-dim` |
| Tracker down | Active lane empty line in amber | alert bar line | — |
| Stale quotes | row metric struck through (existing) + `STALE` chip | `age` field `⏸ STALE 47m · alerts paused`; NOW value dim + dotted | Quote row amber |
| Market closed | — | `CLOSED · last 15:29` (neutral) | — |
| Row left the list (`gone`) | — | ticket greyed + chip `LEFT THE LIST` | greyed |
| TEST data | striped rows (existing) | `TEST` chip, Approve absent (existing rule) | — |
| Read-only (phone / LAN) | — | `READ-ONLY` chip instead of Approve / Reject | — |

---

## 6. Constraints Codex must keep (each one is tested in §8)
1. **No P&L figure on the Desk** (owner Q3 / T-612.7; DECISIONS). No open or realised P&L in the strip, ticket, cards, ladder or
   rows. `F.plainPosition(..., {noPnl: true})` stays. A closed trade's P&L stays in Review only.
2. **No 1R / daily-budget / risk-percent wording** in anything the re-ramp renders (T-882). The trade's own "Trade R" may stay
   (af045f8d). Strings from desk-model that still carry 1R wording (F15) must not become **more** visible. Example: the loading
   text of step 4 renders as `loading…`, not the model sentence.
3. **Facts-only risk:** Loss at stop all-in, cash per lot, lots the Kite cash allows, Kite cash with its time, worst case, open risk.
   No "recommended size", no advice verb.
4. **Demo / replay / SIMULATED / TEST labelling** stays on every row, the ticket and the alert bar (`.is-test`, `TEST` chip).
5. **No order buttons.** Only Approve / Reject (recorded only, click-only, the same step-5 handler and in-flight guard,
   `desk-v2.js:1311-1331`, `:1569-1585`), Acknowledge, Snooze, I took this, Skip, Copy, `Open Kite` (a plain link, nothing
   pre-filled), Chart. No buy / sell / exit / modify control.
6. **Data contracts unchanged: UI only, no server change.** `desk-model.js` exports and return shapes (`buildDesk`, `caseSteps` step
   objects `{n, id, title, state, chip, lines, notes, headline, actions, ladder, bar, message}`, `SETTINGS`, `LANES`, `STAGES`,
   `ROW_HEIGHT_PX 64`) are not edited. The endpoints, polling cadences (`desk-v2.js:42-58`) and `DETAIL_KEYS` are unchanged. The
   node tests in `mia/tests/test_t389_desk_model.js`, `test_desk_plain_2026_10_09.js`, `test_t602_desk_detail.js`,
   `test_t603_desk_tabs.js` and `test_t606_desk_columns.js` pass unedited (except the two `.dv-right` / column lines in
   `test_t606_desk_columns.js:70-71` if they assert CSS; any edit needs its reason in the commit).
7. **CRITICAL is never grouped, snoozed or hidden.** The alert bar shows up to 3 CRITICAL lines, then `+N more CRITICAL`, which
   opens the full list. URGENT (alerts-fx) and the desk CRITICAL for the same event both stay (dedupe is an owner decision, not
   this ticket).
8. **CLS 0** across 20 polls at 1366 and 1920 (the existing T-531 assertion), with fixed heights for the strip, the market line and
   the ticket's level row. T-883 (a CLS flake at 1920) must not get worse.
9. Fonts ≥ 12 px (T-583); WCAG AA text contrast; no horizontal scroll; the phone layout (≤ 700 px) keeps its current behaviour.
10. Files outside the Desk stay untouched: `mia/athena/app/client/**`; in `docs/BOARD.md` only the T-886 row.

---

## 7. Acceptance

Every check runs on the SIMULATED fixture with the page clock fixed at 11:30 IST, at 1280x720, 1366x768, 1536x730 (the owner's
125 % laptop), 1536x864, 1673x908 (the owner's screen) and 1920x1080 unless a size is named (lead review, 16 Oct: the owner's sizes added).

**FUNCTIONAL**
- F-1 For `q:25100`, `wait:w1`, `pos:p3` and `pick:1`, each ticket field in §2.5 (`instrument`, `direction`, `status`, `horizon` where
  it applies, `age`, `entry`, `stop`, `target`, `basis`) exists, is non-empty, and its text matches the model value. Examples: entry
  `100.00`, stop `80.00`, T1 `130.00`, T2 `150.00`, stop per lot `−₹1,300`.
- F-2 Every `lines` entry of every non-N/A step from `M.caseSteps(row, …)` appears as a label in the facts grid (count equal, by `k`).
- F-3 Approve / Reject in the ticket POST once per click to `/inbox/{id}/approve|reject` (the existing `posts` recorder). They are
  absent on BLOCKED, HELD, TEST, watch, pick and observed rows and in read-only mode.
- F-4 Acknowledge in the alert bar and on the ticket of `pos:p3` POSTs `/alerts/ack`. CRITICAL has no Snooze.
- F-5 Keys: `j` / `k` move the selection, `1`-`7` flash the matching card, `Esc` returns focus to the list, and no key causes a POST to
  approve or reject.
- F-6 No text matching `/P&L|profit|\bloss\b(?! at stop)/i` with a rupee figure, no `/\b1R\b|1 R =|daily budget|risk percent/i`, and no
  `<button>` whose text matches `/buy|sell|exit|place|order/i` in `#desk-v2` (excluding the `?` popover's glossary, see F15).
- F-7 The stale fixture (`/__fixture/t589?on=1`): ticket `age` reads `STALE 47m` (not `2800 s`) and the Kite pill reads `Kite STALE
  47m`.
- F-8 Detail loading (`/__fixture/detail?mode=slow`) shows `loading…` in Evidence and Risk; `mode=fail` shows `Evidence read
  failed · retrying`.

**UX** (a trader finds the signal in seconds and can tell fresh from stale)
- U-1 **No scroll for the key fields:** at 1366x768 and up, with `q:25100`, `pos:p3` and `wait:w1` selected, every ticket field's
  bounding box is inside the viewport and the case pane, `document.scrollingElement.scrollTop === 0` and the ticket has no scrolled
  ancestor (each ancestor's `scrollTop === 0`). At 1280x720 the same holds for instrument, direction, status, age, entry, stop and T1.
- U-2 **Alerts visible:** every `.dv-alertbar` line (CRITICAL / URGENT / stale / feed) has its bounding box inside the viewport, and
  no ancestor has `overflow: auto|scroll` with `scrollHeight > clientHeight`. (Today: CRITICAL top 156 px inside a 76 px box.)
- U-3 **Space used:** at 1920x1080 and 1536x864, blank area inside `.dv-case` (8 px sample grid, a point is used when it is inside a
  card, the ticket or the aside) is ≤ 15 % for `q:25100` and `pos:p3`. (Today 45 % and 56 % at 1920.)
- U-4 **Short text:** no visible text node in `.dv-case` and `.dv-alertbar` has more than 12 words (tooltips exempt).
- U-5 **List density:** the list header (tabs + stage + filter) is ≤ 72 px. Fully visible rows: ≥ 7 at 1366x768 and ≥ 6 at
  1280x720. (Today 181 px, 5 and 4.)
- U-6 **Status strip one row** at 1280, 1366 and 1536 (all children share one centre line; nothing clipped).
- U-7 **Fresh vs stale is not colour only:** stale shows `⏸` + the word `STALE`; fresh shows `●` + an age; closed shows `CLOSED`.
- U-8 **Type scale:** the computed font sizes in `#desk-v2` (excluding the `?` popover) are a subset of {12, 14, 16, 20} px.
- U-9 **Opening content never moves the ticket:** pressing `2` and `4` keeps the ticket's `getBoundingClientRect().top` unchanged.

---

## 8. Tests

### 8.1 New e2e spec: `tests/e2e/desk-reramp-ui.cjs`
The pattern is `tests/e2e/desk-v2-ui.cjs`: a plain node script with a fixture HTTP server on `listen(0)`, headless Chromium from
`PLAYWRIGHT_MODULE`, `ctx.clock.setFixedTime(T0)` with T0 = 11:30 IST today, and the SIMULATED fixtures. The release gate picks it up
automatically (`scripts/release-gate.sh:235` globs `tests/e2e/*-ui.cjs`). Each case below **fails on the current layout** for the
reason given.

| Case | Asserts | Fails today because |
|---|---|---|
| `R1 key fields in view, no scroll` (1366x768, 1536x730, 1536x864, 1673x908, 1920x1080; rows `q:25100`, `pos:p3`, `wait:w1`) | U-1, F-1 | there is no ticket and no `age` in the case pane (F4). After `2` is pressed the box faces scroll out (F3). |
| `R1b 1280x720 core fields` | U-1 (reduced field set) | the case body already scrolls 296 px; no `age` |
| `R2 alerts never clipped` (1280, 1366, 1920; default fixture has a CRITICAL `STOP_HIT` and an ACTION `T1`) | U-2 | the CRITICAL banner sits in `.dv-right`'s hidden overflow (F1) |
| `R3 no blank half` (1536, 1920; `q:25100`, `pos:p3`) | U-3 | 45 % / 56 % blank (F2) |
| `R4 short text` (all sizes; `q:25100`, `pos:p3`, `obs:o1`, `plan:today`, step-open) | U-4 | AI note 23 words, idea lead 27 words, NA line 15 words (F7) |
| `R5 list density` (1280, 1366) | U-5 | header 181 px, 4 / 5 rows (F5) |
| `R6 strip one row` (1280, 1366, 1536) | U-6 | strip wraps to 2 rows below 1600 (F8) |
| `R7 formats` (t589 on) | F-7, §4 number rules (`₹1,433`, `0.5%`) | `2800 s`, `₹1,432.9`, `2.5 %` (F10) |
| `R8 fresh / stale / closed cues` | U-7 | the case header has no age or state cue |
| `R9 type scale` | U-8 | 6 sizes in use (F11) |
| `R10 ticket stays put` | U-9 | `openBox` → `scrollIntoView` moves the content (F3) |
| `R11 constraints` | F-3, F-4, F-6 (no P&L, no 1R, no order buttons, Approve recorded once) | passes today (a guard against regressions: it must keep passing) |
| `R12 states` | §5 table: loading skeleton, detail slow / fail, Orchestrator down (`/__fixture/slowmon` plus an error mode), empty tab, read-only (served on a non-loopback host name, as the existing phone test does) | no skeleton; the "Loading this card's sizing, daily budget…" text is visible (F15) |
| `R13 CLS` | CLS = 0 across 20 polls at 1366 and 1920 with the ticket open | regression guard (T-531 / T-883) |

To avoid a second 300-line fixture copy, **step 1 (§10) moves the fixture server out of `desk-v2-ui.cjs` into
`tests/e2e/desk-fixture.cjs`** (`module.exports = {createServer, T0, istAt, iso}`). The file name does not match `*-ui.cjs`, so the
gate does not run it as a test. `desk-v2-ui.cjs` then `require`s it with no behaviour change.

### 8.2 Existing tests to update (layout-bound assertions only; safety assertions keep their meaning)
- `tests/e2e/desk-v2-ui.cjs`: the T-611.2 box and chip-row blocks (~lines 1500-1560: `.dv-box`, `.dv-boxdetail`, `chip-row`,
  `na-line`, box-6 `details.dv-details > summary`). Rewrite them against the ticket and facts grid, keeping the T-612.7 "no P&L" and
  T-882 "no 1R" assertions word for word.
- Same file: the T-546 / T-846 / T-854 right-strip height blocks (~lines 440-500, 1409-1450: `.dv-right` 76 / 100 px, `.dv-hdrrow`
  heights). Replace them with the market-line (28 px) and alert-bar assertions.
- Same file: the T-603 / T-785 tab-row height block (~lines 775-790), for the new one-row tabs; and the list footer key legend if
  asserted.
- `mia/tests/test_t606_desk_columns.js:70-71` only if it asserts the removed right-column CSS.
- Every edit names the old assertion and why it changed in the commit message (mission rule: never weaken a safety assertion).

### 8.3 Visual baselines
The Desk has **no committed pixel baselines today**. Its e2e scripts write evidence screenshots to `SHOTS`
(`desk-v2-ui.cjs:488, 519, 525, 572, 627, 715`), and `docs/designs/screens/2026-10-09-*` holds hand-taken before/after images. Proposed:
- `docs/designs/screens/2026-10-16-desk-reramp/before-{1280,1366,1536,1920}-idea.png` and `…-position.png`. **Reason:** the record
  of the current layout for the owner's review (take them from the fixture before step 2).
- `…/after-{1280,1366,1536,1920}-{idea,position,stale,critical}.png`. **Reason:** the new layout is a design proposal and needs the
  owner's acceptance (mission §4: "baselines are proposals until the user accepts them"). Fixture data only; no live P&L.
- `desk-reramp-ui.cjs` writes the same set to `SHOTS` on every run, so the gate keeps evidence. Pixel comparison is not added for
  the Desk in this ticket, because geometry assertions R1-R10 are the regression. A pixel-diff harness for the plain-JS Desk is a
  separate proposal.

---

## 9. Files to change, and test commands

**Change (Desk only):**
- `mia/orchestrator/dashboard/desk-v2.js`: layout skeleton (alert bar, market line, ticket, facts grid, aside), `renderCase` /
  `boxGrid` replaced by `renderTicket` + `renderFacts`, `openBox` scroll removed, keys `1`-`7`, list header compaction, footer
  removed.
- `mia/orchestrator/dashboard/desk-v2.css`: grid, tokens (type scale, `--dv-line-strong`, ageing / stale states), removal of the
  `.dv-right` fixed heights and box-grid rules no longer used.
- **New** `mia/orchestrator/dashboard/desk-view.js`: pure and node-testable (`module.exports` + `window.MIA_DESK_VIEW`, the same
  dual-export pattern as `desk-format.js:488-492`). Functions: `ticketOf(row, steps, src, now)` → the §2.5 fields;
  `factCards(steps)` → `[{id, title, rows:[{label, value, tone, tip}], tip}]` using the §3 table; `fmtAge`, `fmtRupees`, `fmtPct`
  per §4; `wordCount`. Loaded in `index.html` after `desk-format.js` and before `desk-v2.js`.
- `mia/orchestrator/dashboard/index.html`: one `<script src="/desk-view.js">` line.
- `mia/orchestrator/dashboard/desk-ai.js`: only the two strings in §3 and a collapsed-by-default one-line mode (the panel attaches
  to `.dv-side` / the aside as now).
- Tests: **new** `tests/e2e/desk-reramp-ui.cjs`, **new** `tests/e2e/desk-fixture.cjs`, **new** `mia/tests/test_desk_view.js` (pure
  unit tests of `desk-view.js`: formats, word limits, ticket fields per row kind, no P&L / 1R in the output); **edit**
  `tests/e2e/desk-v2-ui.cjs` as in §8.2.
- Evidence: `docs/designs/screens/2026-10-16-desk-reramp/*.png` (fixture only).

**Do not change:** `desk-model.js`, `desk-format.js` (new helpers go to `desk-view.js`), any server file,
`mia/athena/app/client/**` (including its pixel baselines), and any `docs/BOARD.md` row other than T-886.

**Commands (WSL, repo root):**
```bash
node --check mia/orchestrator/dashboard/desk-view.js mia/orchestrator/dashboard/desk-v2.js
node --test mia/tests/test_desk_view.js mia/tests/test_t389_desk_model.js mia/tests/test_desk_plain_2026_10_09.js \
            mia/tests/test_t602_desk_detail.js mia/tests/test_t603_desk_tabs.js mia/tests/test_t606_desk_columns.js
node --test mia/tests/*.js                                     # docs/AGENT_GUIDE.md:49, all desk node tests
PLAYWRIGHT_MODULE=/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test \
  SHOTS=/tmp/desk-reramp-shots node tests/e2e/desk-reramp-ui.cjs
PLAYWRIGHT_MODULE=/opt/marketmind/mia/athena/app/client/node_modules/@playwright/test node tests/e2e/desk-v2-ui.cjs
bash scripts/precheck.sh python                                # before every push (CLAUDE.md); the Desk e2e scripts run in the release gate
```
Outside the 08:15-15:45 IST freeze only: the gate shares the WSL VM with the live Docker stack (owner memory, 16 Oct hangs).

---

## 10. Steps (each separately committable, small, with its test)

1. **Extract the fixture.** Move `desk-v2-ui.cjs` lines 9-315 (fixture data + server) into `tests/e2e/desk-fixture.cjs`;
   `desk-v2-ui.cjs` requires it. No behaviour change. Test: `node tests/e2e/desk-v2-ui.cjs` passes unchanged. Take the "before"
   screenshots.
2. **Add the red tests.** Create `tests/e2e/desk-reramp-ui.cjs` with R1-R13. Commit with R1-R10 and R12 marked `KNOWN-RED (T-886)`
   in its output, and **not** in the gate glob yet (name it `desk-reramp-ui.cjs.pending`, or guard it with `DESK_RERAMP=1`). Test:
   run it; R1-R10 fail for the reasons in §8.1 and R11 / R13 pass.
3. **`desk-view.js` + unit tests.** Pure formatting (`fmtAge`, `fmtRupees`, `fmtPct`), `ticketOf`, `factCards` with the §3
   mapping. Test: `node --test mia/tests/test_desk_view.js`. Nothing is rendered yet.
4. **Alert bar.** Move `fxBanners` and `banners` out of `.dv-right` into a full-width `.dv-alertbar` row (auto height, max 3
   lines + `+N`). Remove the `.dv-right` fixed heights. Test: R2 green; `desk-v2-ui.cjs` T-524 / T-854 blocks updated.
5. **Market line.** NIFTY context + bias in one 28 px line; details in a popover. Test: R6 partial, CLS R13.
6. **One-row status strip below 1600.** Hide VIX, the Load text, the refresh time and Tour there (titles keep the text). Test: R6.
7. **Compact list header.** Tabs in one 32 px row (`Other` / `All` in a `⋯` menu); the stage strip and the tier filter in one 28 px
   row (filter as a dropdown button); footer legend removed. Test: R5; T-603 / T-785 blocks updated.
8. **Ticket.** `renderTicket` from `MIA_DESK_VIEW.ticketOf`; Approve / Reject still click the step-5 buttons (kept in a hidden
   store, as `headerDecision` does today). Test: R1, R1b, R8, R10, F-3.
9. **Facts grid.** `renderFacts` replaces `boxGrid`: every line inline, notes as ⓘ, keys `1`-`7` flash, no detail row, no
   `scrollIntoView`. Test: R3, R4, F-2; T-611.2 blocks rewritten.
10. **Aside.** AI as a one-line collapsed panel, events and context as compact cards; at ≥1500 px case width they move into the
    300 px aside. Test: R3 at 1920, R4.
11. **Tokens and formats.** The 4-size type scale, `--dv-line-strong`, ageing / stale / closed states, the §4 number rules applied
    through `desk-view.js`. Test: R7, R9, U-7.
12. **States + finish.** Loading skeleton, detail slow / fail, Orchestrator down, read-only. Rename the spec to `desk-reramp-ui.cjs`
    so the gate runs it. Take the "after" screenshots. Test: full `desk-reramp-ui.cjs` + `desk-v2-ui.cjs` + `node --test mia/tests/*.js`
    green; then the release gate outside the freeze.

Codex edits only its own T-886 row in `docs/BOARD.md` (status + SHA, then `python scripts/board_summary.py`); no other row. The ticket is IN REVIEW after Claude's review;
DONE needs the owner's acceptance on the live machine (R-086).

---

## 11. Not verified / open
- **The live Desk was not seen with real rows.** After the close the live `/monitor` had 0 ideas and 0 positions, so every
  measurement uses the SIMULATED fixture of `desk-v2-ui.cjs`. Real ideas with long contract names, many alerts or a flood may wrap
  differently; re-check at the owner's 1673x908 on the live machine after the build.
- The owner's own screen sizes and the 125 % laptop scaling (1536x730 in the mission) were not measured separately; 1536x864 was.
- The light theme was checked for contrast by token values only, not visually.
- The phone layout (≤ 700 px) was not reviewed (out of scope; unchanged).
- Decided by the lead as product owner (16 Oct; the owner delegates product decisions, these are not owner rules):
  (a) URGENT (alerts-fx) and CRITICAL (desk) banners for the same event merge into one line at the higher severity (one event,
  one alert). That changes the alert contract, so it is T-888 (Claude), after T-886; in T-886 both banners stay, as in §6.7.
  (b) "R:R" and "Trade R now" stay: both are the trade's own reward / risk multiples from its own stop, not a personal 1R (T-882).
- F15 (T-882 wording residue in `desk-model.js`) is added to T-887 (Claude); this UI ticket only keeps it from spreading.
