# T-2507 One job per page, one home per fact (owner, 31 Oct 2026)

Owner: "Why are we not following one role and responsibility across the application, my ask since the inception? The app
has every detail but it is not organised. Work at a granular level, figure things out and fix them once and for all.
Break things if needed. UX should be involved. Information must be clear, crisp and easy to understand. Cleanup is
mandatory: do not leave dead code."

Inputs: the read-only audit of every page and model (31 Oct, 15 repeated facts, 14 duplicated computations, 16 facts with
no home), the System merge findings, the live System audit. Builds on `T-1394-layout-system.md` (shell, page template,
cards, drawer); this document replaces its section 6 page contents and adds the fact registry that enforces them.

## 1. Rules (every page, every card)

1. **One job per page.** Each page answers one question (section 2). A card that answers another page's question is
   deleted or becomes a one-line link "see <Page> ›".
2. **One home per fact.** Every fact is listed once in `mia/web/lib/fact-homes.json` with its home (page > card) and the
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
  accounts (login, API key, permissions, Kite API use, broker accounts, holdings import) | Services and jobs (services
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

- `mia/web/lib/fact-homes.json`: fact id, home page and card, computing module and function, allowed links.
- `mia/web/tests/fact-homes.test.ts`: for each fact, follows each page's imports and fails when a page other than the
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
