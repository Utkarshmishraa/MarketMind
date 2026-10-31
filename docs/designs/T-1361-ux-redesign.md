# T-1361 UX redesign + T-1360 one alert box: page-by-page spec

Status: DRAFT for owner approval (22 Oct 2026). No code until the owner approves.
Inputs: today's live UI QA (12 pages at 1366x768 and 1920x1080, scratchpad `uiqa/out`), owner messages 22 Oct
(15:00-15:40), T-1348 (Desk header, left column, case header; being built), T-1359 (plain-language layer), T-1357 (Held by
backtest), T-1334 (hard to exit: skipped, folded footer), the alert code paths listed in section 1.4.
Invariants kept: decision support only (no order placement; no "buy now" wording), honest labels (LIVE / DELAYED / STALE /
REPLAY / PAPER / SIMULATED always shown), no score, rating or STRONG BUY wording (D-008, D-009), personal limits are
advisory (D-006), sound policy unchanged, Desk type scale 12/14/16/20, cards in vertical columns (R-108), plain words.

The user: a live options trader who is not a market expert. He lost about Rs 40,000 today. He needs to see in seconds:
(1) is any of my money in danger now, (2) is there anything to decide, (3) is the data fresh. Everything else is secondary.

Owner mandate 22 Oct ~15:45: redesign everything for a flawless experience. The **3-second test** every screen must pass
(checked in each ticket's UX acceptance): within 3 seconds of opening any page the trader can say
**what do I hold** (top bar "Open risk" pill + Trades), **what needs a decision now** (Alert box + Desk Ideas list),
**what changed** (Alert box, newest first, ages). The redesign therefore puts the same three anchors in the same place
on every page: top bar (open trades + open risk in rupees; no P&L figure, owner 22 Oct), right Alert box (changes and decisions), page grid (the page's
own job).

Mockup (fixture data only, no live data, no external scripts): `docs/designs/T-1361-mockup/index.html` - Desk at 1366
and 1920, Dashboard, Trades, Alert box states (new CRITICAL flashing, mixed, empty, feed unreadable, phone); since
T-1382 also the Desk Board view with its detail drawer, the space-optimised List, List | Board side by side and the space
budget (section 2.1).

---

## 0. Design rules for every page

| Rule | Spec |
|---|---|
| R1 One alert place | All alerts live in the right-side Alert box (section 1.3). No page shows its own alert banner, toast or floating line. |
| R2 Card grid (owner 15:40) | A page's content is a grid of **equal-height compact cards, at most 10 visible (2 rows x up to 5 columns)**. Columns follow the width: 3 at 1366, 4 at 1600, 5 at 1920, 1 on a phone. Card height = (free viewport height - gaps) / 2, so 2 rows fill the screen with no page scroll at 1366x768 (about 300 px) and 1920x1080 (about 450 px). Content never grows a card: extra rows scroll inside the card body, or sit behind "Show details" inside the card. More than 10 cards: a "More (n)" card in slot 10 opens the second view (same grid, page 2). |
| R3 Wide surfaces | A chart canvas, the option-chain ladder, a long table and the Dev board columns cannot be a 300 px card. They are a **wide card** spanning 2 or 3 columns of the same grid and count as 2 or 3 of the 10 slots. Still equal height (1 row) or both rows (tall card = 2 slots per column). Flagged as an exception to R2 for the owner. |
| R3b Lists are not grids | The Desk left column (T-1348 idea cards, about 86 px each) and the Trades left list are scrolling **lists**, not the grid. They keep T-1348's spec. |
| R4 First line = answer | Each card's first line is the fact in plain words with its age ("Loss if every stop fills: Rs 16,394 · 11 s"). Jargon, codes, counts, config and debug text go behind "Show details" or a "?" glossary. |
| R5 Rupees first | Money is shown in rupees (per lot and for the position); points and R are secondary, behind Show details. |
| R6 One colour language | Section 3.2. Green = fine / in your favour, amber = careful / stale / act, red = against you / money at risk, purple = new idea to decide, grey = information. Direction (up/down) uses blue/orange text **with a sign**, never a filled tile, so orange-down is never confused with amber-careful. |
| R7 Freshness | Every live number shows its age ("8 s"). Over the stale limit: amber chip "STALE 2 min", number greyed. Unavailable: grey card "Not available: <reason in plain words> · last good 12:03". Never a blank, never a spinner over 10 s. |
| R8 No developer text on trader pages | No API paths (`GET /api/operations/board`), ticket ids (`T-391`), config keys (`net_today = pnl_tod...`), commit hashes, "UNCALIBRATED band" notes in the first line. They move to Show details or the System page. |
| R9 One line per fact | A count appears once per screen. Today the Desk shows "120 alerted, 37 failed a gate, 6 duplicates" in the header and the same counts in chips, lane heads and the Watchlist footer: one place only. |

---

## 1. Global shell

### 1.1 Top bar (every web page and the Desk frame; 36 px, one line)

```
| MarketMind | Dashboard Desk Trades Charts Options News Backtest System | Open: 3 trades · risk Rs 16,394 at the stops | SHADOW · IN SESSION 3 h 19 m · Kite OK · Data 2 s | 12:03:48 |
```

- Left: name + 8 page links (section 1.2). Active page: filled pill.
- Centre-right: **Open risk pill** (owner decision 22 Oct: open risk only in the top bar, never a P&L figure; the earlier
  rule Q3 / T-612.7 stands): open trades count and the rupees at risk if every open stop fills, red outline when any
  open trade is within 10 % of its stop. Click -> Trades. Read from the same Trades payload (no new maths in the browser).
- Right: ONE status chip group in plain words: mode (SHADOW, always visible: safe default), session ("IN SESSION · 3 h 19 m left" / "CLOSED · opens 09:15"), Kite ("Kite OK · 06:41 left" / red "Kite logged out"), data age ("Data 2 s" / amber "Data 1 min old"). Click opens a small "why?" popover with the details that today sit in separate WS, Kite, System 5/5 and load chips.
- REMOVED from the top bar: the bell "Alerts" chip (`Strip.jsx` AlertsButton: the box replaces it), the speaker button (moves into the box header), the separate WS chip (folded into "Data").
- REMOVED: the bottom status bar's duplicate controls (SHADOW pill, "?", System 5/5, five icon buttons, short commit hash, Portfolio / Paper ledger links). Mode and system state live in the top bar; the commit hash moves to System. The bottom bar is deleted.

### 1.2 Navigation: 12 pages -> 8

| Today | After | Why |
|---|---|---|
| Dashboard | **Dashboard** (market today) | home |
| Desk (`/orchestrator`) | **Desk** | ideas + my trades |
| Trades (`/personal-trades`) + Portfolio (`/portfolio`, footer) | **Trades**, tabs: Today · History · Holdings | one place for "my money"; Portfolio is one Kite holdings card |
| Insight (`/market-insight`) | **Options** (rename; plain word) | it is the option chain / OI page |
| Charts | **Charts** | |
| AI (`/ai`, service health) | moves into **System**, tab "AI service" | it is health data, not trading information |
| AI News (`/ai/news`) | **News** (own top-level link) | read by the trader; was hidden behind AI |
| Backtest + Paper ledger (footer) | **Backtest**, tabs: Idea families · Paper results · Replay a day · Run a backtest | both answer "has this kind of setup worked?" |
| System | **System**, tabs: Health · Kite login · Settings · AI service · Jobs | |
| Dev board (`/development`, local only) | System tab "Dev board" (local only) | developer tool, not a trader page |

Old URLs redirect to the new tab (`/portfolio` -> `/personal-trades?tab=holdings`, `/paper-ledger` -> `/backtesting?tab=paper`, `/ai` -> `/system?tab=ai`, `/development` -> `/system?tab=dev`). Keyboard shortcuts keep their letters (h, d, t, i, c, a -> News).

### 1.3 The ONE Alert box (T-1360)

**Position and size.** Fixed right rail on every page (web shell and the Desk), below the top bar, full height.
Width: 280 px at 1366, 320 px at >= 1600. The page grid uses the remaining width (1366 - 280 = 1086 px). It never
overlaps content and never floats. The box is always present; it never hides (owner: "so user can see it in one place").

```
+--------------------------------+
| ALERTS  2 need you    [spk] [v]|  header: count of unacked CRITICAL+ACTION, sound toggle, collapse (to 40 px strip)
|--------------------------------|
|# RED  12:02 · 40 s             |  pinned: unacknowledged CRITICAL (your money), newest first
| AXISBANK NOV 1200 PE           |
| Stop reached: about -Rs 625    |
| on your 1 lot                  |
| [Open on Desk]        [Seen]   |
|--------------------------------|
|# AMBER 11:58 · 4 min           |  then everything else, newest first
| KALYANKJIL OCT 530 PE          |
| Target 1 reached: +Rs 8,505.   |
| Your plan: book or trail.      |
| [Open]                [Seen]   |
|--------------------------------|
|# PURPLE 11:51 · 11 min  x2     |  new entry idea to decide (repeats folded xN, alerts.yaml grouping 300 s)
| HDFCBANK NOV 1700 PE           |
| New idea: becomes a trade only |
| if premium rises above Rs 53.4 |
| [Open]                [Seen]   |
|--------------------------------|
|# AMBER  Prices 2 min old       |  data health (stale prices, Kite logged out, Orchestrator down, positions unknown)
| Stops are not being watched    |
|--------------------------------|
| > Seen today (14)              |  folded
| > Information today (13)       |  folded, silent (INFO tier)
| Checked 12:03:46 · 2 s         |  footer: last poll time + age; amber when > 2 polls missed
+--------------------------------+
```

**Content rule.** One item = tier stripe (left 4 px, tier colour) + time "hh:mm · age" + contract + ONE plain line (max 2
lines, 14 px) with rupees when money is involved + buttons. No codes (STOP_HIT, PENDING_APPROVAL), no ids. The full
event text is in the Desk case file.

**Sources.** Only the one alert service feed (`orchestrator/alerts/service.py` via the monitor alerts view) and the
existing rules in `alerts-fx.js` (classify, tier, sound, mute; T-1181: no copy). Data-health items come from the same
monitor payload fields the Desk banners use today (`monitorError`, `trackerDown`, option quotes UNAVAILABLE, stale prices,
Kite session ended).

**Order.** Unacknowledged CRITICAL pinned at the top (newest first), then all other items newest first. (Owner asked
"newest first"; pinning CRITICAL is a safety decision: a stop hit must not scroll away under ten new-idea chimes.
Flagged for the owner.)

**Tiers and colours** (alerts.yaml tiers, one colour language):

| Tier | Events (examples) | Colour | Sound (unchanged) |
|---|---|---|---|
| CRITICAL (your money) | STOP_HIT, TRAILING_STOP_HIT, PLAN_EXIT_REACHED, TIME_EXIT, EXPIRY_EXIT on a held trade | red `--crit` | as today (siren / coins, repeats, 60 s min gap) |
| ACTION | TARGET_x_HIT, STOP_NEAR, EARLY_EXIT_WARNING, PLAN_EXIT_NEAR, WATCH_LOST, idea STOP_HIT while tracked | amber `--act` (target hit: green `--ok`) | as today |
| NEW IDEA | entry alert to decide, APPROACHING | purple `--dec` | as today (chime); hard-to-exit (T-1334) and held-by-backtest (T-1357) never appear here and never chime |
| DATA | stale prices, quotes unavailable, Kite logged out, Orchestrator down, positions unknown | amber, red when positions are unwatched | as today (QUOTE_STALE consider) |
| INFO | everything else | grey, folded count only | none |

**Flash rules** (timings from `alerts-fx.js` CONFIG.flash, WCAG 2.3.1 kept):
- New CRITICAL: the box border and the item flash (<= 3 flashes/s, max 5 s), then a static red outline until "Seen". Tab title counts CRITICAL only (alerts.yaml `tab_title_counts`).
- New ACTION / NEW IDEA / DATA: one 1 s pulse of the item, then a static tint until Seen. No border flash.
- The box header count flashes once on any new unacked item.
- Opening quiet window: no flash for non-stop items (as today). Reduced motion: static outline only.
- When the box is collapsed (40 px strip), the strip shows the count and flashes by the same rules; a new CRITICAL re-opens it.

**Acknowledge.** "Seen" on each item = today's Acknowledge (POST `/alerts/ack`, same body as `model.ackBody`): stops its
flash and repeats, moves it to "Seen today". "Seen all" exists for non-CRITICAL only; each CRITICAL needs its own Seen.
Phone / LAN read-only: no Seen button (as today). "Open on Desk" = the T-1261 focus message (`?focus=<id>`): the Desk
selects, scrolls to and flashes that card.

**Empty state.** "Nothing needs you right now." + "Checked 12:03:46 · 2 s" + "Seen today (n)". If the feed is
unreadable: amber "Alerts not readable since 12:01 (2 min). Your stops are not being watched here." Never an empty white box.

**Phone (< 780 px).** The rail becomes a bottom bar "Alerts · 2" (tier colour of the worst item) that opens a full-height
sheet with the same list. A new CRITICAL shows one sticky line at the top of the page until opened (the only exception to
"no banner", phone only, because there is no rail). Phone never plays sound (unchanged, T-394 section 7).

**Desk inside the web shell.** `/orchestrator` embeds the Desk frame. The shell box is the one box; the Desk frame hides
its own box when embedded (postMessage handshake `{mm: 'shell-alert-box', v: 1}`), exactly as the shell banner hides
today. The stand-alone Desk (:8001) shows its own box from the same component code (`alerts-fx.js` render target), so
there is one design and one rule set.

### 1.4 What is removed (retire means delete: code, CSS, tests rewritten for the box)

| Today | File | After |
|---|---|---|
| Shell CRITICAL banner | `core/web/components/alerts-global/CriticalBanner.jsx`, `CriticalBanner.module.css`, mount in `GlobalAlerts.jsx` / `shell/Shell.jsx:144` | deleted; `AlertBox.jsx` mounted in Shell |
| Top-bar Alerts chip + count | `core/web/components/shell/Strip.jsx` `AlertsButton` (l.104-117), `alerts-global/alert-count.js` count export | deleted (focus helpers move to the box) |
| Top-bar speaker button | `Strip.jsx` sound pill, `alerts-global/sound-toggle.js` UI | moved into the box header (same toggle logic) |
| Desk URGENT banner `aside#fx-banner` (+ Acknowledge all, More) | `core/orchestrator/dashboard/alerts-fx.js` l.849-900 (`renderBanner`, `bannerTone` UI part) | renders box items instead |
| Desk entry-alarm banner `aside.trade-alarm` | `core/orchestrator/dashboard/trade-alarm.js` l.6 | entry alarms become NEW IDEA items |
| Moving banners into Desk v2 | `desk-model.js` `adoptAlertControls` (l.2048-2057) | deleted |
| Desk banner slot + alert bar | `desk-v2.js` `dv-fxbanners`, `dv-banners`, `dv-alertbar` (l.277-290, 406-436), `renderBanners` (l.755-823): CRITICAL lines, "+N more", Orchestrator DOWN, Positions UNKNOWN, Option quotes unavailable, Prices STALE | CRITICAL and data-health lines become box items; TEST DATA stays as a page label (honest data rule), opening quiet window becomes a header chip |
| "N alerts not on a row" chip + popover, flood-mode chip | `desk-v2.js` l.993-1002 | box (flood grouping = xN folding) |
| "12 info alerts today (no sound, no banner...)" line | `desk-model.js` l.1973, desk header | box footer "Information today (n)" |
| Losing-streak amber banner | already a header chip (T-1348, `lossPatternBanner`) | stays a header chip (it is a day fact, not an event) |
| Dashboard "Needs you" block (0 critical / 20 to decide / 3 active / 0 waiting) | `core/web/components/dashboard/*` "From the Desk" card | deleted; the box shows it |
| Page data banners (Options: STALE LIMIT NOT LOADED / CONFIG / SPOT FROZEN / EXPIRY DAY / DATED; Charts: frozen zone, closed note, missing contract; Trades: positions sync warning) | `market-insight/InsightScreen.jsx` l.135-148, `chart/LiveChartView.jsx` l.360-383, `personal/PersonalTrades.jsx` l.251-257 | not alerts: become a state chip in the affected card's header (R7). Kite session ended (`settings/model.js` l.132) becomes a DATA item in the box + the System Kite card |
| Insight tour banner | `market-insight/parts.jsx` TourBanner | moves to the "?" help, not a banner |

---

## 2. Pages

Widths below: content area = viewport - Alert box (280 / 320 px). Slot numbers = order of the 10 cards.

### 2.1 Desk (`/orchestrator`) — Claude

**Purpose:** see my open trades and the few ideas worth deciding on, in plain words.
**First 3 facts:** (1) my open trades with rupees now and rupees at the stop; (2) ideas to decide, each with its four
traffic-light answers; (3) data age.

Left column = T-1348 exactly (2-line header, day strip, My trades, ONE Ideas list with phase chips, folded footer
"Hard to exit (n)" and "Held by backtest (n)", 86 px cards, column clamp(380px, 30vw, 520px)). Centre = T-1348 compact
case header card (max 3 lines) + the case file as a card grid (R2).

```
1366 (box 280, left 400, centre ~660 = 2 columns x 2 rows = 4 cards, "More (5)")
+-------------------+---------------------------------------+-----------+
| header 2 lines (T-1348)                                    |  ALERTS   |
+-------------------+---------------------------------------+  box      |
| day strip         | CASE HEADER card (3 lines, T-1348)    |           |
| MY TRADES         +-------------------+-------------------+           |
|  card 86px        | 1 FOUR QUESTIONS  | 2 MONEY           |           |
|  card             |  green/amber/red  |  at stop -Rs 5,938|           |
| IDEAS (phase chip)|  + what next line |  at T1 +Rs 4,061  |           |
|  card             +-------------------+-------------------+           |
|  card             | 3 DECISION / MY   | More (5): Evidence|           |
|  ...              |   TRADE           |  Idea, AI, Context|           |
| > Hard to exit (4)|                   |  Events           |           |
| > Held by bt (39) |                   |                   |           |
+-------------------+-------------------+-------------------+-----------+
1920 (box 320, left 480, centre ~1100 = 3 columns x 2 rows = 6 cards, "More (3)")
 centre: [Four questions][Money][Decision or My trade] / [Evidence][AI note][More: Idea, Context, Events]
```

Flag: at 1366 the Desk centre fits 2 columns, not 3-4, because of the left list and the box. Proposal: 2 x 2 at 1366,
3 x 2 at 1920, rest behind "More". Alternative if the owner wants more cards at 1366: collapse the left column to 300 px
while a card is open (T-1348 asked for wider; conflict, owner to choose).

Case-file cards (replace the 7-step panels: Alert / Idea / Evidence / Risk / Decision / AI / Market context / Events):
1. **Four questions** (T-1359 `plain` block): "Has this kind of setup made money before?" "Is the possible gain bigger than the possible loss?" "Can you get out easily?" "Is it still on time?" — each a coloured dot + 1 line answer + basis behind "?". Bottom: what-happens-next line.
2. **Money** (rupees): per lot and for the lots: at stop, at T1, T2, T3, now; lots your cash allows. Levels E / SL / T1 inline.
3. **Decision** (idea) or **My trade** (held): Track / Not for me buttons (existing actions), or fills, LTP + age, current stop, your GTT.
4. **Evidence**: backtest family result in words ("Lost money in the past: -Rs 211 per trade after costs, 406 trades"), checks passed n of 11 (list behind Show details).
5. **AI note**: 2 sentences, labelled "AI · qwen3:8b · not advice".
6. **Idea**: rule, invalidation, horizon in words.
7. **Market context**: NIFTY direction in words + age.
8. **Events**: this card's timeline (scrolls inside).

Remove: segment chips (Opt buy / Opt sell / Equity), stage chips (Watch / Trig / Appr / Wait / Open / End) — T-1348;
"Watching · plan, picks, observed", Ended date tabs, Watchlist, "Options to watch" — T-1348; the header's
"F&O today: 120 alerted, 37 failed a gate, 6 duplicates" sentence (one count chip, details behind why?); "NIFTY bias"
long text (chip "NIFTY: no clear side" + why?); "Measured: no edge shown (55.9% vs 60.3%, 8 held-out sessions,
MODELLED)" in the header (moves into card 4 in words); "UNKNOWN · quote time missing" (becomes grey "No live price" chip);
the "Open Orchestrator standalone" tooltip overlapping the header (T-1324); duplicate SL/E/T bar + level tiles (one inline
level line in the case header).
Wording: "Ended today · read-only" -> "Ended 10:02 · withdrawn (the price fell back before entry)".
"ENTRY >= 88.00 premium" -> "Buy above Rs 88.00". "STOP 75.50 -Rs 5,938/lot" -> "Stop Rs 75.50 · lose Rs 5,938 per lot".
States: no selection -> "Pick a trade or idea on the left."; price stale -> amber "Price 2 min old" chip on the card and
Money card greyed; Orchestrator down -> box DATA item + cards keep last values with "as of 12:01".

#### Board view (option, owner comparing) — T-1382, mockup only

Owner 22 Oct ~18:10 asked to compare a Board with the list Desk before anything is built. Mockup views "Desk — Board
1366 / 1920" and "List | Board side by side". Nothing is built until the owner chooses.
- **Layout:** top bar (open risk only, never P&L) + one 30 px market line (indices, "NIFTY: no clear side ?", losing-streak
  chip, List · Board toggle) + four equal-width columns + one 26 px footer + the one Alert box (280 / 320 px).
- **Columns and how a card moves** (each head says it in one line): **Waiting for entry** (nearest to the entry or trigger
  first; the rest behind "more (n)"; moves to Decide now at the entry price) -> **Decide now** (entry reached, newest
  first; Track it and buy in Kite, or Not for me) -> **In my trades** (matched Kite buys, money at risk first; leaves on
  exit) -> **Done today** (exits, ended ideas, Not for me; compact 46 px cards; clears tomorrow). A move is announced in
  the Alert box as a NEW IDEA-tier item ("INFY 1140 PE moved to Decide now: the premium reached the entry Rs 38.20") and
  the card glides to its new column (one 1 s pulse; reduced motion: no animation). Demo button "Play: INFY reaches its entry".
- **Card:** the list Desk's 4-line card exactly (T-1348): contract · price, age, source + % to entry · E / SL / T1 + R:R ·
  four plain-words dots + side + chips; held trades show rupees now on line 2. The column says the phase, so WAITING /
  ENTRY REACHED / DECIDE chips are not repeated; only exception chips show (CHASE, Weak R:R, STOP REACHED, NEAR STOP,
  TARGET 1 SOON). Equal heights per column (86 px; Done 46 px); a column never cuts a card.
- **Hard to exit / Held by backtest:** one folded footer line with counts (never alert, never chime).
- **Detail drawer:** a click on any card slides a drawer over the board from the right, left of the Alert box, 45 % of
  the board width; Esc or "Close · Esc" shuts it. Inside: the 3-line case card (contract + phase + Close; E / SL / T1 in
  rupees + now; Track this idea / Not for me / Copy / Kite / Chart) and the half-height card grid, Four questions and
  Money first (1 column x 4 rows at 1366, 2 x 4 at 1920; "more" on a card opens it to 2 rows).
- **Trade-off (measured):** the drawer covers In my trades and Done today while open; on a normal day (3 trades,
  3 decisions) the board is 69-76 % empty space. Designer's recommendation: the space-optimised List (below) as the
  default Desk, the Board as the second view for busy mornings with many waiting ideas. Owner decides.

#### Space budget (owner 22 Oct ~18:20: "ux is required here.. we need to space optimization") — T-1382

Measured: "built" = the list Desk as built under T-1348 (working tree 22 Oct) on the Playwright desk fixture (12 trades,
85 ideas; no plain-language block, so Four questions / Money were absent); the mockup columns are measured live in the
mockup's "Space budget" view (fixture 3 trades, 3 to decide, 12 waiting). Empty space = card and area pixels with no text,
dot or chart, as a share of the case (or board) area. Before screenshots: `docs/designs/T-1361-mockup/before-list-*.jpg`.

| 1366x768 | List as built | List, approved mockup | **List, space-optimised** | Board, drawer closed | Board, drawer open |
|---|---|---|---|---|---|
| Chrome above the first list card | 118 px | 172 px | **99 px** | 146 px | 146 px |
| Chrome above the case cards | 262 px | 254 px | **165 px** | - | 135 px |
| Full-width alert banners | 64 px | 0 | **0** | 0 | 0 |
| Open trades visible, no scroll | 1 of 12 | 3 | **3** | 3 | 0 (under the drawer) |
| Decisions visible | 2 | 1 | **3** | 3 | 3 |
| Waiting ideas visible | 0 | 1 | **1** (one-line nearest) | 6 | 6 |
| Case cards visible, no scroll | 3 + More | 3 + More | **8** | 0 | 4 |
| Empty space in the case / board area | 82 % | 52 % | **34 %** | 69 % | 21 % |
| "?" help buttons in the first view | 7 | 6 | **1** | 1 | 1 |
| Facts shown twice | 8 | 3 | **0** | 0 | 0 |

| 1920x1080 | List as built | List, approved mockup | **List, space-optimised** | Board, drawer closed | Board, drawer open |
|---|---|---|---|---|---|
| Chrome above the first list card | 120 px | 143 px | **99 px** | 146 px | 146 px |
| Chrome above the case cards | 264 px | 162 px | **165 px** | - | 135 px |
| Open trades / decisions / waiting visible | 2 of 12 / 2 / 1 | 3 / 2 / 2 | **3 / 3 / 3** | 3 / 3 / 9 | 0 / 3 / 9 |
| Case cards visible, no scroll | 5 + More | 5 + More | **8** | 0 | 8 |
| Empty space in the case / board area | 85 % | 51 % | **48 %** | 76 % | 44 % |

Where the pixels go today (built list Desk, 1366): top strip 40 px + NOTE and CRITICAL banners 64 px + a 34 px row of
count / trend / bias chips + a 97 px case header = 262 px before the first case card; My trades is a short scroll box
(1 of 12 trades visible); the case pane uses its top half for 4 cards of 122 px and leaves 246 px blank (the T-1377
reserve); the Decision card repeats the Track / Reject buttons of the case header; the AI card is one "Show" button in a
122 px box. Facts shown twice: expiry (title and chip), DECIDE / ENTRY REACHED and side (row and case header), open /
to-decide counts (header chip and section heads), Track / Reject (header and Decision card), NIFTY trend and NIFTY bias
(two chips), the phase chip on rows inside a section that names the phase, SIMULATED on every row plus the TEST chip.

Space-optimised List (mockup "Desk — List 1366 / 1920 (space-optimised)"), rules for D2 / D3:
1. Alerts only in the Alert box: no banner rows (0 px). One 30 px market line replaces the top strip + header chip row;
   counts live in the section heads only; trend and bias are one chip with "?".
2. Left list = the Board's sections stacked: My trades (money at risk first, always fully shown) -> Decide now (entry
   reached) -> Waiting for entry (nearest first, fills the rest; if no full card fits, the nearest shows as a 46 px
   one-line card, never blank) -> one 24 px folded line "Done today n · Hard to exit n · Held by backtest n".
3. Same 4-line card as the Board; no phase chip (the section says it); exception chips only.
4. Case header = 3 lines and carries the decision buttons; the Decision card is deleted.
5. Case cards are half height (T-1377) in 4 equal rows that fill the pane: 2 x 4 = 8 cards at 1366, 3 x 4 at 1920 with
   Four questions, Money, Past results and Events open tall. "more" on a card opens it to 2 rows (the grid scrolls inside);
   there is no reserved blank half and no "More (n)" card while all 8 fit. Reconciles T-1377 (half-height + expandable)
   with R2 (max 10 cards): the old 2 rows hold 4 half rows, still at most 10 cards.
6. Empty / unavailable states are one 12 px line ("Nothing to decide.", "AI note: not available · last good 12:01"), never
   a full-size card.

### 2.2 Dashboard (`/dashboard`) — Codex

**Purpose:** how is the market moving today, in one look.
**First 3 facts:** NIFTY and BANKNIFTY change (with age); how many NIFTY 50 stocks are up vs down; my day in rupees.

```
1366 (3 cols x 2 rows)                         1920 (5 cols x 2 rows)
[NIFTY 50  ][NIFTY BANK][My day Rs  ]          [NIFTY][BANK][FIN][MIDCAP][My day]
[Breadth   ][Sectors   ][Movers     ]          [VIX  ][Breadth][Sectors   ][Movers]
 More (4): Fin NIFTY, Midcap, VIX, Heatmap      wide card: Heatmap (3 slots) on page 2
```

- My day card: "Today: -Rs 32,908 after charges · 9 closed · 3 open (+Rs 621)" + "Loss if every stop fills: Rs 16,394". Link "Open Trades".
- Heatmap (50 tiles) moves to page 2 as a wide card; on page 1 the Sectors card answers the same question in 6 lines.
- Remove: "From the Desk ... decisions happen on the desk", "Needs you" counts (box), "price move only, not a recommendation" repeated per card (one footer line), "Index prices · as of ... 7 s" strip (age goes into each card).
- States: "NIFTY 50 · STALE 3 min" amber chip; market closed: "Closed · last session 21 Oct" grey chip, values kept.

### 2.3 Trades (`/personal-trades`, tabs Today · History · Holdings) — Codex

**Purpose:** what my money is doing now.
**First 3 facts:** P&L today after charges; loss if every stop fills; each open trade's rupees now and at its stop.

```
1366: list (left, 340 px, R3b) + 2 cols x 2 rows grid for the selected trade
[Today strip: Net today -Rs 32,908 · Open -Rs 220 · If all stops fill -Rs 16,394 · 11 trades]   (header line, not a card row of 7 tiles)
| OPEN (3)        | [Now: +Rs 405 (6.70, 17 s)] [At stop: -Rs 10,621 incl. charges] |
|  KALYANKJIL ... | [Targets: T1 +Rs 8,505 / T2 / T3] [Plan & broker GTT in words ]  |
|  AXISBANK ...   |  More: Chart, Journal, P&L basis, Events                         |
| CLOSED (71) >   |
1920: same, 4 cols x 2 rows; Journal and Chart cards visible on page 1.
```

- Merge: the 7 top tiles (Realised, Gross, Charges, Open P&L, Loss if every stop fills, Given back from peak, Trades today) -> one header line with 4 numbers; the rest behind Show details.
- Remove developer text: "net_today = pnl_tod...", "TODAY_CARRY_AT_P...", "Tracker charges_tod...", "Reconcile: not comparable" (-> System), "Spot Rs 534.60 · 3 s" repeated under every row.
- Filters "All 74 / Open 3 / Closed 71 / Rule broken 4 / No stop 1" -> two chips only: "Rule broken (4)", "No stop (1)" (red); the list sections already show Open / Closed.
- Holdings tab = today's Portfolio page (2.10).
- Wording: "If the price falls to MIA rule stop Rs 4.05, you lose about Rs 10,620.74 including charges" -> "At the stop (Rs 4.05) you lose about Rs 10,621". "Trade R +0.04" -> behind Show details.
- States: positions unreadable -> card chip "Positions not read since 12:01 (3 min)" + DATA item in the box.

### 2.4 Options (`/market-insight`, was Insight) — Codex

**Purpose:** where option sellers and buyers are crowding, for NIFTY / BANKNIFTY.
**First 3 facts:** spot + age; the strikes with the most put and call open interest ("support 22,000 · resistance 23,000"); put/call ratio in words.

```
1366: [Spot & expiry][Support / resistance][Put-call ratio] / [OI ladder (tall: 2 slots)][OI change chart (wide 2)]
1920: [Spot][Expiry][Support/resist][PCR][Build-up] / [OI ladder tall][OI change wide 3]
```
- Merge: the 6 top tiles + the "OI concentration" tab repeat the same Put OI max / Call OI max / max pain -> one "Support / resistance" card.
- Plain wording: "PCR (OI) 1.49 ±2" -> "More puts than calls near the price (1.49): traders are protecting against a fall"; "MAX PAIN 22800 descriptive only" -> behind Show details.
- Remove: "shaded 0.80-1.20 band: UNCALIBRATED" first-line text (Show details), STALE/CONFIG/DATED banners (card chips).
- States: "LIVE time n/a" -> grey chip "Spot time unknown"; dated option data -> amber chip "From 21 Oct, not today".

### 2.5 Charts (`/chart`) — Codex

**Purpose:** see a trade's or idea's premium with my levels.
**First 3 facts:** premium now + age; my stop / entry / targets drawn; distance to stop in rupees.

```
1366: [Picker (list, 220 px)] [Premium chart (wide 2 slots, tall)] ; right column inside the grid: [Session facts] [Levels]
1920: [Picker] [Premium chart wide 3, tall] [Session facts] [Levels]; underlying chart = second view tab "Underlying"
```
- One chart at a time (premium default, toggle "Underlying"): today two stacked charts each half-visible at 1366.
- Levels card: "Stop Rs 4.05 · Rs 2.65 below now · -Rs 10,733 for your 3 lots" (rupees).
- Remove: "My trade lines are drawn solid white and red/green, never amber like PDH/PDL" (legend icon), "Click the chart, then <- -> steps one candle" (help "?"), contract code duplicated in footer.
- Fix (QA): "?" popovers render 0x0 (`LiveChart_whyWrap`) — use the shared Glossary popover.

### 2.6 News (`/ai/news`) — Codex

**Purpose:** what news could move the market today.
**First 3 facts:** the 3 newest India stories that name NIFTY / my symbols; feed age; source count.

```
1366: 3 cols x 2 rows of story cards; filter line above (window, search, region)
1920: 5 cols x 2 rows; "More (n)" -> page 2
```
- Remove from the first view: Knowledge (RAG) document counts, "4 source or feed errors" (-> System, AI service), the match-tag lines ("NIFTY50 · name match · SENSEX · name match ...") -> one chip "NIFTY".
- Wording: "Reported by 6 outlets (not fact verification)" -> "6 outlets" chip + "?".
- States: feed older than 30 min -> amber "News 42 min old"; none -> "No India market stories in the last 3 days."

### 2.7 Backtest (`/backtesting`, tabs Idea families · Paper results · Replay a day · Run a backtest) — Codex

**Purpose:** has each kind of idea made money before, after costs.
**First 3 facts:** per idea family: lost or made money per trade after costs (rupees), how many trades, held or not held from alerts (T-1357).

```
Idea families tab, 1366: 3 cols x 2 rows — one card per family (4 today) + "Held by backtest (n)" + "How to read this"
  [Staged breakdown            ]
  [Lost money: -Rs 360 per trade after costs   (red)]
  [Target 1 hit 57% · needs 71% to break even ]
  [55,320 trades · 2016-2026 · REPLAY          ]
  [Held from alerts today: 39 ideas (T-1357)   ]
1920: 5 cols x 2 rows.
```
- Paper results tab = today's Paper ledger, as cards; "Too few trades to judge (2 of 30)" kept (honest), rule hashes (`equity-breakout-v1@1f3eb15ee1f3`) behind Show details, "Gate HOLD / embargo / holdout" chips -> one plain chip ("Not judged yet: 2 of 30 trades").
- Run a backtest tab: the form (today the right half of the page).
- Remove: "Unproven" status next to a negative figure (contradiction for a reader: say "Lost money in testing"), "Evidenc..." truncated column.

### 2.8 System (`/system`, tabs Health · Kite login · Settings · AI service · Jobs · Dev board) — Codex

**Purpose:** is everything running, and the Kite login.
**First 3 facts:** Kite connected (time left); today's checks PASS/FAIL count; data feeds fresh.

```
1366 Health tab: [Kite][Today's checks 5/5][Data feeds][Nightly jobs][AI service][Version & deploy]
1920: 5 cols x 2 rows, Settings search as a card.
```
- Remove: "PLATFORM OPERATIONS GET /api/operations/board · as-of time unavailable" and the skeleton bars that never resolve (QA: 5 failed requests at 1366) -> card "Operations board: not readable · last good 08:55".
- AI service tab = today's `/ai` page as cards (AI status, Model & GPU, Queue, Answers, Usefulness, Jobs); "P50 / P95 / throughput" behind Show details, first line "AI ready · answers in about 4 s".
- Dev board tab: local only, unchanged content (it is a developer tool; R2 exempt, wide columns).

### 2.9 Trades > Holdings (was Portfolio) — Codex

**Purpose:** long-term holdings from Kite.
**First facts:** total value, total P&L in rupees, each holding's P&L.
- One card per holding (grid), plus "Imported list" and "Upload / Add stock" in one card.
- Remove: "Personal trade P&L · Trade Tracker contract" disclosure, "Personal trades (T-391)" link text, the 1-slice donut (show it only with >= 2 holdings).
- State: "Kite holdings read 12:05 · 2 min".

---

## 3. Shared components (Desk and web look like one app)

### 3.1 Components

| Component | Web (`core/web/components/ui/`) | Desk (`core/orchestrator/dashboard/`) | Spec |
|---|---|---|---|
| `Card` | `Card.tsx` (extend) | `desk-v2.css .dv-card` | equal height via grid row, header 14 px bold + state chip right, body 14 px scrolls inside (`overflow:auto`), footer 12 px age line; padding 12; radius 8; border 1 px `--line` |
| `CardGrid` | new `CardGrid.tsx` | `.dv-grid` | `grid-template-columns: repeat(auto-fill, minmax(300px,1fr))`, `grid-auto-rows: calc((100dvh - var(--chrome)) / 2 - gap)`, max 10 children then `MoreCard`; `span` 2/3 for wide; phone 1 col, auto height |
| `Chip` | `StatusChip.tsx` | `.dv-chip` | 12 px, tier colour bg + border token, text always a word (never colour only) |
| `Light` (traffic light answer) | new | T-1359 | dot + one line + "?" basis |
| `Money` | new `Money.tsx` | `desk-format.js` | "Rs 5,938" / "-Rs 5,938" / "+Rs 4,061", per-lot and total |
| `Age` | `StatusChip` variant | `.dv-age` | "8 s" grey, amber > stale limit, red > 3x limit |
| `Glossary` "?" | new `Glossary.tsx` reading one shared JSON | `desk-model.js` glossary | one file `core/config/glossary.yaml` (T-1359 server half): premium, SL, T1/T2/T3, OI, spread, R:R, expiry, PCR, max pain, expectancy |
| `ShowDetails` | new | `.dv-more` | inside the card body, never grows the card |
| `AlertBox` | new `alerts-global/AlertBox.jsx` | `alerts-fx.js` render target | section 1.3 |
| `EmptyState` / `ErrorState` | existing | `.dv-empty` | "Not available: <reason> · last good hh:mm" |

### 3.2 Colour tokens (one set, `globals.css` :root and `desk-v2.css` :root; same names, same values)

| Meaning | Token | Use |
|---|---|---|
| fine / in your favour | `--ok` `--okBg` | target hit, check PASS, green light |
| careful / stale / act | `--act` `--actBg` `--actL` | stale data, near stop, amber light |
| against you / money at risk | `--crit` `--critBg` `--critL` | stop hit, loss, red light, FAIL |
| new idea to decide | `--dec` `--decBg` | NEW IDEA items, Ideas list "to decide" chip |
| information | `--info` `--infoBg` | INFO, ended, read-only |
| price direction | `--up` / `--down` | text with + / - sign only, never fills or tier stripes |

Type scale: 12 / 14 / 16 / 20 everywhere (web pages adopt the Desk scale). Numbers in tabular figures.

---

## 4. Build split (small tickets, order of work)

Order: B0 -> D1 + W1 in parallel -> D2, W2 -> W3..W8 -> D3. Every UI ticket: Playwright / desk ui test on mocked data
with a fixed clock that fails on the old behaviour; layout changes add a visual baseline (fixture data, stated reason);
FUNCTIONAL + UX acceptance; `scripts/precheck.sh client` (web) or `ops` + `python` (Desk). After 15:45 only for
`alerts-fx.js` (shared by web and Desk).

| # | Owner | Ticket | Files | Acceptance FUNCTIONAL / UX | Test to add |
|---|---|---|---|---|---|
| B0 | Claude | Shared tokens + glossary + card grid CSS contract | `core/web/app/globals.css`, `core/orchestrator/dashboard/desk-v2.css`, `core/config/glossary.yaml` (with T-1359) | same token names/values in both; glossary served once / a guard test fails on a token drift | `tests/ops/test_shared_tokens.py` |
| D1 | Claude | Alert box model + Desk render (T-1360 Desk half) | `alerts-fx.js` (box render target replaces `fx-banner`), `trade-alarm.js` (items not aside), `desk-v2.js` (delete banner slot, alert bar, not-on-a-row chip), `desk-model.js` (delete `adoptAlertControls`, info line) | every CRITICAL/ACTION/NEW IDEA/DATA event in the box, newest first with CRITICAL pinned, Seen acks via `/alerts/ack`, sound unchanged / no `.fx-banner`, `.trade-alarm`, `.dv-banner` node exists; new CRITICAL flashes <= 5 s then static; box visible at 1366 and 1920 without covering content | `tests/e2e/desk-alert-box-ui.cjs` |
| W1 | Codex | Alert box in the web shell (T-1360 web half) | new `alerts-global/AlertBox.jsx` + `.module.css`, `GlobalAlerts.jsx`, `shell/Shell.jsx`, `shell/Strip.jsx` (delete AlertsButton, move sound toggle), delete `CriticalBanner.*`, `alert-count.js` count, dead `watch_only` arg in `useGlobalAlerts.js` | same items as D1 on every page, one box on `/orchestrator` (frame hides its own), phone bottom bar + sheet / no CriticalBanner, no Alerts chip; 280 px at 1366 | `core/web/tests/e2e/t1360-alert-box.spec.ts` (+ update `global-alert-sound.spec.ts`) |
| W2 | Codex | Shell: top bar with Open risk pill + one status group, 8-page nav, redirects, bottom bar removed | `shell/nav.js`, `shell/Strip.jsx`, `shell/Shell.jsx`, `app/portfolio`, `app/paper-ledger`, `app/ai`, `app/development` redirects | old URLs land on the right tab, shortcuts work, Open risk pill shows open count / rupees at the stops from the Trades payload, never a P&L figure (assert absent) / top bar one line at 1366, no bottom bar, 3-second test passes on every page | `core/web/tests/e2e/t1361-shell-nav.spec.ts` |
| W3 | Codex | `CardGrid` + `Card` + `MoreCard` + `Money` + `Glossary` + `ShowDetails` | `core/web/components/ui/*` | max 10 cards, equal heights, content scrolls inside / no page scroll at 1366x768 on a fixture page | `core/web/tests/e2e/t1361-card-grid.spec.ts` (+ baseline) |
| W4 | Codex | Dashboard as grid; remove Needs-you block | `core/web/components/dashboard/*` | cards per 2.2, My day in rupees / first 3 facts above the fold at 1366 | `t1361-dashboard.spec.ts` (+ baseline) |
| W5 | Codex | Trades: header line, filters, Holdings tab | `core/web/components/personal/*`, `holdings/*`, `app/personal-trades` | 4-number header, 2 red filter chips, Holdings tab = portfolio data / no developer text (assert absent strings) | `t1361-trades.spec.ts` (+ baseline) |
| W6 | Codex | Options page grid + plain wording + chips not banners | `core/web/components/market-insight/*` | one support/resistance card, banners -> chips / PCR sentence in words | `t1361-options.spec.ts` |
| W7 | Codex | Charts: one chart + levels in rupees + fix 0x0 "?" | `core/web/components/chart/*` | levels card in rupees; "?" visible size > 0 / one chart visible fully at 1366 | `t1361-charts.spec.ts` |
| W8 | Codex | News, Backtest (+ Paper results tab), System (+ AI, Dev board tabs) | `ai/*`, `backtesting/*`, `paper-ledger/*`, `system/*`, `DevelopmentBoard.jsx` | per 2.6-2.8; no `GET /api/...` text; skeletons resolve or say "not readable" in 10 s | `t1361-secondary-pages.spec.ts` |
| D2 | Claude | Desk case file as card grid (on T-1348 + T-1359) | `desk-v2.js`, `desk-v2.css`, `desk-model.js`, `desk-view.js` | 8 cards per 2.1, 2x2 at 1366, 3x2 at 1920, More view / four questions + Money visible without scroll | `tests/e2e/desk-case-cards-ui.cjs` (+ reramp re-baseline with reason) |
| D3 | Claude | Desk wording pass + remove header counts/long chips | `desk-model.js`, `desk-v2.js` | strings per 2.1; counts appear once / no "UNKNOWN", "PENDING_APPROVAL", "MODELLED" in first lines | extend `desk-left-column-ui.cjs` |

Live check for DONE (each ticket): owner Chrome at 1366x768 and 1920x1080 during or after a session, one new alert seen
in the box, screenshot recorded in the day's check list.

## 5. Owner decisions (22 Oct ~15:50)

Approved as in the mockup and this spec, with the open-risk-only top bar (no P&L figure). The four open points go
with the designer's choices: CRITICAL pinned on top; Desk 2 x 2 case cards at 1366; wide/tall card exception for charts,
the OI ladder, tables and the Dev board; Insight renamed Options, News its own item, AI health inside System.

### Former open points

1. CRITICAL pinned above newer items in the box (safety) vs strict newest first.
2. Desk at 1366 fits 2 x 2 case cards (left list 400 + box 280); keep, or narrow the left list while a card is open.
3. Wide / tall card exception (R3) for charts, the OI ladder, tables and the Dev board.
4. Rename "Insight" to "Options"; News as its own nav item; AI health moved into System.
