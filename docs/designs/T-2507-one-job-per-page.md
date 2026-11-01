# T-2507 One job per page, one home per fact (owner, 31 Oct 2026)

Owner: "Why are we not following one role and responsibility across the application, my ask since the inception? The app
has every detail but it is not organised. Work at a granular level, figure things out and fix them once and for all.
Break things if needed. UX should be involved. Information must be clear, crisp and easy to understand. Cleanup is
mandatory: do not leave dead code."

Inputs: the read-only audit of every page and model (31 Oct, 15 repeated facts, 14 duplicated computations, 16 facts with
no home), the System merge findings, the live System audit. Builds on `543472879:docs/designs/T-1394-layout-system.md` (shell, page template,
cards, drawer); this document replaces its section 6 page contents and adds the fact registry that enforces them.

## 1. Rules (every page, every card)

1. **One job per page.** Each page answers one question (section 2). A card that answers another page's question is
   deleted or becomes a one-line link "see <Page> ›".
2. **One home per fact.** Every fact is listed once in `core/web/lib/fact-homes.json` with its home (page > card) and the
   one function that computes it. A guard test fails when a page other than the home renders that fact's component or
   calls its function (section 6).
3. **One computation per fact.** A figure is computed in one module; pages format it with the shared formatters
   (`lib/ui-core/money.js`, `lib/ist-format.js`). No page-local price, rupee, percent, time or age formatter.
4. **Clear at a glance.** A card leads with one number or short answer, a label that says what it means, and at most 3
   lines before the point. Explanations go in the drawer. No internal codes or jargon on screen.
5. **Urgency order.** Every page ranks act now, then watch, then information.
6. **One name per fact** (section 5). The same fact never has two labels; one label never means two facts.
7. **Cleanup in the same change.** A move deletes the old copy, its CSS, its model code and its tests in the same
   commit. No shims, aliases or unused exports. `bash scripts/cleanup-check.sh` and the dead-code guard must pass.

## 2. Pages and their one job

| Page | The one question it answers | Owns |
|---|---|---|
| Header strip (every page) | Can I trust the system right now, and does anything need me? | Session state and time left; Kite state with its expiry time; data freshness (live feed and collector); open trades count and money at risk at stops; index prices (previous close when closed); alert count |
| Dashboard | How is the market moving today, and what is the plan? | Index day range, gap, breadth; sectors; biggest moves; heatmap; NIFTY plan and its levels (one place); events today and next session; morning brief (before open) / evening recap (after close) / yesterday's result (in session) |
| Desk | Which idea do I take, watch or reject? | Ideas (ready, watch only with the reason on the row), the selected idea's levels, evidence with the family's backtest figure, the decision, alert history (Review) |
| Trades | What is my money doing? | Open positions with open P&L, net today, won/lost, open risk per trade (the breakdown of the header total), rules broken (named), losses in a row, today's loss against the personal limit (advisory), cash available for sizing; History (trades, performance, journal, evening notes); Holdings |
| Options | Where is open interest building in the option chain? | Chain KPIs with their window in the label, OI by strike, change in OI, max pain, near-money signals, liquidity and cost, contract search |
| Charts | What does the price chart of this symbol show, with my levels? | Chart, one list of trade levels, shown session range, contract price (contracts only) |
| News | Which stories touch my trades, watchlist and the market? | Stories by group, story summary |
| Backtest | Does each idea family make money after costs? | Families, certification, rules and strategies register with results, paper results, tuning, test a day, my strategies |
| System | Is the machine fine, and what do I fix? | Health (with the before-you-trade checks), Kite and accounts, Services and jobs, Storage and settings, AI |

## 3. The fact registry (one home each)

`fact-homes.json` carries every row below. "Elsewhere" is the only thing other pages may show.

| Fact | Home (page > card) | Computed by (one module) | Elsewhere |
|---|---|---|---|
| Index price and change | Header strip | `shell/market-panel.js indicesView` | nothing |
| Index day range, gap, previous close, breadth | Dashboard > index cards | `lib/market-day.js` (new, from `dashboard/model.js gapFor/breadthView`) | nothing (Options "NIFTY today" and "Price" cards deleted; Charts "Day range" KPI deleted for indices) |
| Session state, phase, time left | Header strip | one web reader of `market_schedule` (`lib/session-phase.js`, from `shell/model.js shellPhase`) | nothing; `settings/model.js phaseFor` and `dashboard/schedule.js phaseAt` deleted |
| Kite state and expiry | Header chip (state + expiry time) | `lib/kite-state.js` (from `shell/model.js kiteView`) | System Health shows it only when not fine; Kite tab shows the login steps; `settings/model.js kiteState`, `session/model.js kiteCheck`, `health-summary kiteItem` call the one reader |
| Data freshness and collector health | Header chip; detail in System > Services and jobs | `lib/data-freshness.js` | Checks data row deleted |
| Open trades count, money at risk | Header strip (total); Trades (per trade) | `/risk-day` via `lib/open-risk.js` | Desk "Open trades" KPI deleted |
| Net today, won/lost, losses in a row, rules broken | Trades KPI strip | `lib/personal-trades.js dayNetView` | Dashboard "My day" KPI and drawer deleted; Desk day-net and losses KPIs deleted (Desk keeps the losses warning banner) |
| Cash available | Trades KPI strip | `lib/account-cash.js` (one of `settings/model.js liveCashLine`, `session/model.js cashCheck`, holdings cash) | Holdings KPI keeps holdings value only; Kite tab and Checks copies deleted |
| Ideas ready / watch only | Desk lanes | `desk-model.js` | Dashboard "To approve" card becomes "N ideas on the Desk ›" |
| Idea levels (entry, stop, targets) | Desk > Levels card | `lib/position-levels.js` (one of the 7 level functions) | Desk case header keeps stop and "to stop" only; Options "Key levels" idea rows deleted |
| Trade levels of an owned trade | Trades > trade file | `lib/position-levels.js` | Charts draws them and lists them once (the "Levels drawn" table deleted) |
| Open alerts | Alert rail | `alerts-global/model.js` | nothing |
| Alert history | Desk > Review > Alert history | `desk-review.js` | Desk "Earlier alerts" drawer deleted; Trades card renamed "Alerts on your trades" (a filter, not a copy) |
| Option walls, max pain, PCR (window named) | Options KPI strip and ladder | `lib/option-context.js` (one of `wallsSummary` and option-context) | Options research "Key levels" OI rows and the Max pain card deleted; Dashboard chain card deleted; Charts "Option chain" card deleted (its toolbar lines stay); Desk keeps the one-line walls sentence about the idea's strike |
| News stories | News | `lib/story-match.js` (one of 4 matchers) | Dashboard "Market news" card deleted (KPI links to News); Options "News" card becomes a link |
| NIFTY plan and levels | Dashboard > NIFTY plan | `premarket-plan` view | Morning brief levels deleted; Desk NIFTY drawer plan section becomes a link |
| Events today and next session | Dashboard > Events | plan calendar | Morning brief calendar deleted |
| Sectors, biggest moves | Dashboard cards | `dashboard/model.js` | Morning brief sector and mover sections deleted |
| Backtest family results | Backtest | `backtesting/model.js` | Desk evidence chip shows net per trade and sample size from the same rows; Desk "backtest not current" banner becomes a link |
| Rules and strategies register | Backtest > My strategies | `lib/strategy-register.js` | Kite tab copy deleted |
| Services up/down | System > Services and jobs | `system-screens.js serviceCards` | Health one line; Checks service lines and Accounts status table deleted |
| Jobs (through the day, after close, ban list) | System > Services and jobs | `jobs-model.js` | Services "Nightly jobs" KPI and card deleted; `system/model.js jobRow/afterCloseChainView` deleted |
| F&O ban list loader | System > Services and jobs > ban list | `lib/ban-list.js` | Health and Checks loaders deleted |
| Settings | System > Storage and settings > Every setting | settings registry | Checks Controls, Services Every setting, Kite tab Rules, Accounts table deleted |
| Storage and backups | System > Storage and settings | `storage-model.js` | Health one word |
| AI state | System > AI | `ai/model.ts` | Health one line; Accounts AI row deleted |
| Evening review notes | Trades > History > Journal | journal | Checks notes form deleted |

## 4. System, Trades and Desk structure after the move

- **System** (5 tabs): Health (what needs you, with every before-you-trade check and its fix in the drawer) | Kite and
  accounts (login, API key, permissions, Kite API use, broker accounts; the holdings import is deleted, T-2590) |
  Services and jobs (services
  with restart, one job list, ban list, data collection, slow pages, incidents) | Storage and settings (stores,
  backups, disk, every setting) | AI. Checks and the Accounts system-status table are retired.
- **Trades** gains the per-trade risk card, named rule breaks, cash available and today's loss against the limit;
  History gains the evening notes.
- **Desk** loses the money KPIs; its KPI strip is Ready, Watch only (with reason), Alerts sent today, NIFTY side (rule).

## 5. One name per fact

| Fact | The one name |
|---|---|
| Day net P&L | Net today |
| Open trades count | Open trades |
| Status read age (header) | Status read |
| Market regime (Dashboard) vs Desk rule side | Market trend / NIFTY side (rule) |
| Charts candle range | Shown session range |
| PCR | Puts vs calls (ATM ±20) etc.: the window is in the label |
| Levels | Trade levels (Desk, Charts) / Previous day and events (Dashboard) / Key strikes (Options) |
| Alerts | Sent today / Need you / On your trades |
| Ideas on a symbol's history | Past ideas on <symbol> |

## 6. Enforcement (so it stays fixed)

- `core/web/lib/fact-homes.json`: fact id, home page and card, computing module and function, allowed links.
- `core/web/tests/fact-homes.test.ts`: for each fact, follows each page's imports and fails when a page other than the
  home imports the fact's computing function or card component; fails when a label from section 5 appears with another
  name for the same fact. It must fail on the code of 31 Oct (recorded in the ticket).
- Shared formatters only: a guard fails on a new local price/rupee/percent/time/age formatter outside `lib/ui-core`
  and `lib/ist-format.js`.
- Dead code: the move deletes every component, model function, CSS class and test it orphans; `cleanup-check.sh` and
  `tests/ops/test_css_dead_classes.py` pass.

## 7. Order of work (agents split by file ownership, at most 5)

1. **Foundations** (one agent first): the registry, the guard test, the shared modules of section 3 (market-day,
   session-phase, kite-state, data-freshness, open-risk, account-cash, position-levels, story-match), deleting the
   copies they replace (M1-M14 of the audit).
2. **Pages in parallel** (after 1 merges): Dashboard; Desk; Trades and Holdings; Options, Charts and News; System.
3. Header strip, renames, then the whole-app live check on the local copy at 1366 and on the phone; the owner looks
   before anything is released.

## 8. Adopted from the UX review (31 Oct; overrides sections 2-6 where they differ)

The review's point: put a fact where the trader decides, not where its data comes from. Changes to the registry:

### 8.1 Registry changes
- Every row gets `kind`: `fact` (one home, guarded) or `action` (one component, may open from any drawer: Kite login,
  ban-list load, NSE retry, restart, add note). The guard checks facts only. Rows also get `derived_from`, so a Desk
  fact built from the Trades or account readers (Room today, Size) is legal and is not a copy.
- **Cash / money needed per lot**: home is the **Desk > Size** card ("1 lot needs ₹x · risks ₹y to stop · cash/margin
  covers N lots · today's room allows N"). It states limits only. The app never suggests or sets a size (AI and app
  rule). Trades and Holdings do not show cash.
- **Room today** (today's loss against the personal limit, plus losses in a row; advisory, D-006): one Desk KPI. Trades
  keeps Net today.
- **Per-trade risk**: a column on each Trades open row ("₹4,200 to stop"). The header total links to Trades sorted by
  risk.
- **Idea against the NIFTY plan**: one Desk line ("Plan: calls above 24,350 · now 24,410 · agrees"). The plan stays on
  the Dashboard.
- **Backtest staleness** sits on the Desk "Past results" chip (net per trade, trades, as-of date). No separate banner.
- **This idea's alerts**: a filter of the one alert history, shown in the Desk case.
- **Readiness**: a header chip, "Ready to trade" or "1 to fix: <worst item>", opens Health. It replaces the System pill
  and the "No orders" chip; "No orders, decision support only" moves to the ? menu. Health lists every check with its
  fix in the drawer. Checks retires only when every check maps to a Health item with the same rule (one test each), the
  fixes work from the drawer, evening notes with screenshots work in the Journal, and the alerts-per-day cap is found by
  searching Every setting.
- **Previous-day high/low** goes on the Dashboard NIFTY range bar. Max pain becomes an Options ladder marker. Data
  freshness covers prices and capture in one header chip. Evening notes also open from the evening recap card.

### 8.2 KPI strips and cards per page (urgency order: act now / watch / info)

Rule: one short label and one value; the age stays top-right as T-1394 specifies. Phase-aware values are marked (p).

### Header strip (every page)
Session "In session · 3 h 19 m left" (p) · Kite "Kite OK until 06:00" · Data "Prices 2 s · capture OK" ·
Ready "Ready" or "1 to fix: …" · Open risk "3 open · ₹16,394 at stops" · Alerts "2 need you" · index rows (previous
close as text when closed). Delete the "Status read" age (tooltip on Data), the System pill and the "No orders" chip.

### Dashboard: "How is the market moving, and what is the plan?"
KPIs: **Opening gap** (p: pre-open "pre-open price vs close", after 09:15 "+62 pts") · **Market trend** · **Stocks up /
down** · **Sectors up** (n of m, leader) · **Next event** (time + name, next session's after close) · **News on your
trades** (count ›).
Cards:
- Act now: *Ideas on the Desk* (one line "2 ready ›", hidden at 0).
- Watch: *NIFTY plan* (two levels, where price is against them, at most 3 lines); *NIFTY 50 today* (range bar with
  yesterday's high/low and today's open marked); *Bank NIFTY today*; *Events* (today, plus the next session after close).
- Info: *Sectors*; *Biggest moves*; *Heatmap*; phase card: *Morning brief* (pre-open: overnight cues + yesterday's
  result) / *Yesterday's result* (in session, one line) / *Evening recap* (after close, with "Add evening notes ›").
- Delete: the Breadth card (it repeats the KPI); "Levels to watch" (merged into the range bar).
- Weekend/holiday: "Closed until Mon 09:15" replaces the gap tile; the phase card shows last session's recap and the
  week's result link; Events shows Monday.

### Desk: "Which idea do I take, watch or reject, and how big?"
KPIs: **Ready** (n) · **Not takeable now** (n, top reason in the value line, e.g. "4 · price ran") · **Alerts today** ·
**Favoured side** (Calls/Puts, from the rules) · **Room today** ("₹6,000 left · 1 loss in a row", advisory, amber when
near).
Cards (the selected idea):
- Act now: *Decision* (Take / Watch / Reject, with the time the idea expires); *Size* (risk for 1 lot, cash covers N
  lots, room allows N; the trader picks, the app never suggests a size).
- Watch: *Trade levels* (entry, stop, targets, now; the case header keeps stop and "to stop" only); *Against the plan*
  (one line); *Past results* (net per trade, trades, as-of date; stale state on the chip).
- Info: *Option strike context* (one line: between the biggest put and call strikes); *This idea's alerts*; *AI note*
  (labelled with its provider; one-sentence summary, the rest in the drawer); *How it was ranked* → drawer only.
- Fold "Four questions" into Decision (one answer line each, the rest in the drawer). Rename lanes "Ready",
  "Not takeable now", "Done today".

### Trades > Today: "What is my money doing?"
KPIs: **Net today** (after charges) · **Open P&L** · **Won / lost** · **Profit given back** (from today's best) ·
**Rules broken** ("No stop ×2").
List (left): *Needs you* (near stop, target hit, no stop, expires today) → *Open* (P&L, ₹ to stop, time left for
intraday) → *Carried* → *Closed today*.
Cards: Act now: *Alerts on your trades*. Watch: *Selected trade* (levels, plan, rules; charges and basis in the drawer).
Info: *Fills synced HH:MM* as a card footer, not a pill. "FIFO legs" and "Reconcile" go into the drawer.

### Trades > History
KPIs (its own, not a copy of Today): **Net this period** · **Win rate** · **Average win / loss** · **Worst day** ·
**Trades**. Cards: *Trades* (range picker) · *Results by idea type* · *Journal and evening notes* · *Import tradebook*
(at the bottom, collapsed). Default range: this week on weekends.

### Trades > Holdings
KPIs: **Holdings value** · **Today** · **Total P&L** · **Needs a look** (n). Cards: Act now *Needs a look* (rule written
on the card: "down today and below your buy price") · Watch *Keep an eye on* · Info *News on what you hold*,
*Concentration*. Delete Cash and "Imported list" from the strip.

### Options: "Where are option positions building?"
KPIs: **Nearest strike** (and expiry, "Thu · 2 days") · **Most put positions at** · **Most call positions at** · **Puts vs
calls · near price** · **Expected move by expiry** (was ATM straddle). Delete "OI share" (repeats puts vs calls).
Cards: Watch: *Positions by strike* (ladder with max pain and the spot marked) · *Change today* · *Near-price
signals* (plain: "Calls being written at 24,500"). Info: *What this means* (one line) · *Easy to trade?* (was
Liquidity and cost) · *Find a contract* · *Past ideas on NIFTY*. Rules/reference → Help.

### Charts: "What does this chart show, with my levels?"
KPIs: **Price now** (contracts only, "from the open" in the label) · **To your stop** · **To Target 1** · **Chart high-low**
· **Volume today**. Delete "Last candle" (its time goes to the chart's corner as an age).
Cards: Watch *Trade levels* (one list) · Info *Chart high-low* · *Past ideas on this symbol* · *Open in Trades ›*.
Learn → Help. The toolbar groups its about 20 toggles into 3 menus (Lines, Indicators, Options lines).

### News
KPIs: **Your trades and holdings** (n) · **Watchlist and ideas** (n) · **Market-wide** (n) · **Newest** (age) ·
**Feed** (OK / age). Cards in that order, then *Other stocks*. Rename "India effect, no stock named" → "Market-wide".

### Backtest > Idea types
KPIs: **Make money** · **Lose money** · **Passed all tests** (n of m) · **Trades tested** · **Results as of**.
Cards: Act now *Needs a look* · Watch *Idea types, ranked* (net per trade after costs, trades, win rate) · *Closest to
passing* (names the one missing test) · Info: *By market trend* → the drawer only (it is in every family drawer
already). Paper tab: "Target 1 first" → "Hit Target 1 before the stop"; delete "Scores built".

### System > Health
KPIs: **Ready to trade** · **Kite** (good until) · **Services** (n of m up) · **Tonight's jobs** (n of m) · **Backups**.
Cards: Act now *Needs fixing* (each with its fix in the drawer) · Watch *Trading readiness*, *Automation* · Info
*Safety*, *AI*. Move *Daily reliability* to Services and jobs. Other tabs keep their current KPIs. Services: delete "Data"
(→ "Data collection" card) and "Incidents today" (Health owns it); "Kite API use" shows the limit ("12 of 10/s").

### 8.3 Names (replaces section 5)

| Old name | Proposed | Note |
|---|---|---|
| Net today | Net today | add "after charges" in the drawer basis |
| Open trades | Open trades | header reads "3 open · ₹x at stops" |
| Status read | (remove) | a system-internal age; tooltip on the Data chip |
| Market trend / NIFTY side (rule) | Market trend / **Favoured side** | "(rule)" means nothing to a trader; the drawer says which rule |
| Shown session range | **Chart high-low** | |
| Puts vs calls (ATM ±20) | **Puts vs calls · near price** / **· whole chain** | only two windows on screen; "ATM ±20" in the drawer; drop the ±2 one from the face |
| Trade levels | Trade levels | |
| Previous day and events | split: range bar marks "Yesterday's high/low"; card **Events** | two facts, two places |
| Key strikes (Options) | **Most put / call positions at** | "OI" becomes "open positions" on the face |
| Sent today / Need you / On your trades | **Alerts today** / Need you / On your trades | |
| Past ideas on <symbol> | Past ideas on <symbol> | |
| (not covered) Watch only | **Not takeable now** + reason | audit 7.5 |
| Ready to take | **Ready** | |
| Certified | **Passed all tests** | |
| Idea families | **Idea types** | everywhere, one rename |
| ATM straddle | **Expected move by expiry** | |
| At the money | **Nearest strike** | |
| Max pain | (ladder marker, drawer) | off the KPI strip |
| Build-up, writers, confluence (Desk Market context) | "Calls being written", "Puts being bought" | words in `option-context.js` |
| Given back | **Profit given back** | |
| Rule broken | **Rules broken: <name> ×n** | audit 7.4 |
| Evidence chip | **Past results** | with net per trade and sample size |
| CHASE / DECIDE | **Price ran past entry** / **Decide now** | |
| p95 (services) | **Slow replies** | p95 in the drawer |
| Answers that pass | **Answers with sources** | |
| SHADOW, No orders | (? menu) | constants, not statuses |
| Liquidity and cost | **Easy to trade?** | |
| India effect | **Market-wide** | |

### 8.4 Added for the trader

1. **Days to expiry and expiry-day warning** on every idea row and open trade ("Expires today", "2 days"). Options
   sellers and buyers both need it; it is segment-generic.
2. **Square-off time** for intraday trades on the open row (from `market_schedule`, never a hard-coded time).
3. **Margin, not just cash.** For option selling and futures, "cash covers N lots" must use margin required. Label the
   Size card "Money needed per lot" so it works for buy and sell.
4. **Readiness verdict** in the header (section 2.2). Today nothing says "you can trade" in one word.
5. **Holiday / special session line** in the Session chip ("Muhurat session 18:00-19:00", "Closed for Diwali, opens
   Mon").
6. **What changed since I last looked**: a "new since HH:MM" count on the Alerts chip and on Desk lanes.
7. **One alert history page.** Desk > Review > Alert history is the home; make the rail's "see all" open it, and let
   Trades' card filter it.
8. **Desk Review "Today" (audit row 15)** is still unverified. Open it before the Desk agent starts, or the Desk may
   keep a third copy of the day's outcome.
9. **Next session's events after the close and on the weekend** (T-2506 adds it; make sure the weekend shows Monday).
10. **Phone decision view**: on a phone, the Desk case should be Decision + Size + Trade levels only. T-2506 says
    "check on the phone" but defines no phone content.

### 8.5 Guard additions
- Fail on a KPI strip with more than 6 tiles.
- Fail on a banned word on a card face outside drawers: PCR, OI, ATM, FIFO, p95, CHASE, DECIDE, SHADOW, family, gate.
- Before the Desk work: open Desk Review "Today" (audit row 15) and remove any third copy of the day's results.

### 8.6 Desk Review "Today" (audit row 15, checked 31 Oct)
`lib/desk-logic/desk-review.js` section `today` shows alert counts, idea outcomes, paper results and your trades, and has
its own number formatters (`sgn`, `fix`). Decision:
- **Today's idea outcomes** (hits, stops, R, rupees after costs per idea): home is Desk > Review > Today. The Desk owns
  ideas.
- **Paper results**: Backtest > Paper only. **Your trades**: Trades only. Review > Today links to both.
- **Dashboard Evening recap**: market recap only, plus the link "Ideas today ›" to Review > Today. The Ideas, Hits,
  Stops and Total R tiles are deleted from the recap and from `drawerTiles.js`.
- `desk-review.js` uses the shared formatters; its local `sgn`/`fix`/`r2` are deleted (wave 1 formatters, M5).
