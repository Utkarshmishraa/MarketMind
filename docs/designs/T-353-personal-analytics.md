# T-353 — Personal trades analytics (D-010)

Status: DESIGN (6 Oct 2026). Owner: Claude (architecture, Tracker, metrics); Codex (Athena client UI). Reviewer: the
other agent. Data-source verification and the MCP inventory: `docs/audit/2026-10/W5-analytics-data-sources.md`.

Hard rules (from D-010, CLAUDE.md): read-only broker data only; `place_order`, `modify_order`, `cancel_order` and every
GTT write are impossible to call (deny-by-default tool allowlist in `mcp_sse_client.call_tool`); the browser never
calls a broker or MCP; no number without its `n`; analytics describe the past, they approve nothing and raise no alert.

## 1. Data sources (summary of W5)

| Need | Source | Limit |
|---|---|---|
| Today's fills | Athena `trade_journal` (REST `/trades`, 60 s poll, `broker_fills`) — MCP `get_trades` fallback through the reused `mcp_sse_client` | current day only |
| Today's orders (incl. rejected/cancelled, for behaviour checks) | NEW: Athena capture of REST `/orders` (MCP `get_orders` fallback) into `broker_orders` | current day only |
| End-of-day positions (overnight carry, expiry) | Athena `/broker/kite/positions` (net + `overnight_quantity`) snapshot at 15:35 IST | snapshot |
| Back-history | Console Tradebook CSV/XLSX import (≤365 days per file) | user download |
| Plan (stop/targets) | Tracker `personal_positions.levels_at_entry` (MIA rule levels), user journal notes | only where recorded |
| Charges | `config/costs.yaml` per zerodha.com/charges (6 Oct 2026); Console P&L report for reconciliation only | model, versioned |
| Bars for MAE/MFE | Athena candle store (minute bars where present) | optional |

## 2. Persistence and history

**2.1 Nightly capture (Athena, 15:40 IST and on Athena start for the current day):** extend `trade_journal` (same DB,
WAL/busy_timeout via its `connection()`): fills already persisted every 60 s; add `broker_orders(account, order_id,
session_date, payload)` (status, status_message, placed/updated timestamps, qty, filled, price, trigger, product,
variety, tag; no raw body) and `broker_eod_positions(account, session_date, payload)`. A `capture_runs(account,
session_date, source, fills, orders, completed_at, status)` row makes gaps visible: a day with no run is
`MISSING` (shown as a hatched calendar cell), never zero.

**2.2 Console import (Tracker endpoint, file parsed server-side, never sent anywhere):** `POST
/api/tracker/personal/import` multipart CSV/XLSX. Header detection (UNVERIFIED column sets, must be confirmed on a real
export and fixture-tested): current `symbol, isin, trade_date, exchange, segment, series, trade_type, auction, quantity,
price, trade_id, order_id, order_execution_time` (+`expiry_date` in F&O); legacy `trade_date, tradingsymbol, exchange,
segment, trade_type, quantity, price, order_id, trade_id, order_execution_time`. Unknown header → 422 listing the
columns found. Rows keyed `(exchange, trade_id, trade_date)`; a fill already captured live is a duplicate (counted,
not inserted); conflicting price/qty for the same key → row rejected and listed. Import is idempotent (file sha256
stored in `import_batches`). Source label per fill: `LIVE_CAPTURE` | `CONSOLE_IMPORT` | `MCP`. The original file is not
kept (personal data); only normalised fills.

**2.3 Reconciliation rules**
1. Fills are the truth for prices and quantities; orders explain intent (rejections, cancels, modifications);
   positions are a cross-check: per contract per day, `Σ signed fills + overnight_qty == EOD net qty`, else the
   contract-day is flagged `UNRECONCILED` and excluded from metrics (count shown).
2. Partial fills: many fills per order; an order's fills aggregate to one execution for frequency metrics, but P&L uses
   each fill.
3. Round trip (a "trade"): FIFO per contract (exchange|tradingsymbol|product) across days; a trade opens when the
   position leaves 0 and closes when it returns to 0 (or flips: split into close + new open). Scale-ins/outs stay in
   one trade; `max_quantity`, entry VWAP and exit VWAP stored. Intraday uses the same FIFO (matches the existing
   `fills_basis` and `same-day-fifo-v1`); FIFO lot matching gives realised P&L per matched portion.
4. Overnight: carried legs need the prior day's fills (live or imported). Without them the trade is
   `BASIS_UNKNOWN` (P&L null, not 0) — never Kite's blended day average (T-253 rule).
5. Options expiry: a long option open at expiry with no closing fill closes at intrinsic value from the underlying
   settlement price (0 if OTM); ITM exercise adds STT 0.15% of intrinsic value; status `EXPIRED_WORTHLESS` /
   `EXERCISED`; settlement price source required, else `SETTLEMENT_UNKNOWN`. Short options symmetric.
6. Charges per executed order from `costs.yaml` (brokerage per order, STT, txn, GST, SEBI, stamp; segment-aware). When a
   segment is not modelled, net = null with reason. Console P&L charges, if imported, are shown beside the model with
   the difference.

## 3. Metrics (definitions; every output carries `n`)

Notation: trade i has net P&L `P_i` (gross `G_i`, charges `C_i`, `P_i = G_i − C_i`), initial risk `Risk_i =
|entry_i − stop_i| × qty_i` when a stop is recorded, `R_i = P_i / Risk_i`. Winners W = {P_i > 0}, losers L = {P_i < 0},
flat excluded from win rate denominators (count shown).

| Metric | Definition | Requires / min n |
|---|---|---|
| Realised P&L gross / net | Σ G_i ; Σ P_i | closed trades; net null if any C_i unknown (shows "n of N with costs") |
| Win rate | \|W\| / (\|W\|+\|L\|), Wilson 95% interval | n ≥ 1 shown, interval always; headline only n ≥ 20 |
| Avg win / avg loss | mean(P_i, W) ; mean(P_i, L) | each side n ≥ 5 |
| Payoff ratio | avg win / \|avg loss\| | both sides n ≥ 5 |
| Profit factor | Σ_W P_i / \|Σ_L P_i\| ; ∞ shown as "no losses (n=…)" | n ≥ 20 |
| Expectancy ₹ | mean(P_i) with bootstrap 95% CI (2000 resamples, fixed seed) | n ≥ 20 |
| Expectancy R | mean(R_i) over trades with a stop; "R unknown" count shown; never imputed | n_R ≥ 20 |
| Equity curve | E_t = Σ P_i for exits ≤ t (realised, exit-time order); daily points | ≥ 2 trades |
| Max drawdown | max_t (max_{s≤t} E_s − E_t), ₹ and % of peak equity if a capital baseline is configured; with peak/trough dates and recovery date or "not recovered" | ≥ 2 trades |
| Streaks | longest run of consecutive W / L by exit time; current streak | n ≥ 1 |
| Holding time | exit_at − first entry_at; median, IQR; by W/L | timestamps |
| Breakdowns | time-of-day (entry, 15-min buckets 09:15–15:30 IST), weekday, underlying, instrument kind, CE/PE, product, DTE bucket (0, 1, 2–3, 4–7, >7 calendar days at entry), lots (1, 2–3, 4+): per bucket n, net P&L, win rate (Wilson), expectancy | bucket rows with n < 5 greyed, no rate shown |
| MAE / MFE | per trade, worst/best price excursion between entry and exit from minute bars, in ₹ and R | bars covering the hold; else null |
| Costs paid / cost drag | Σ C_i ; Σ C_i / Σ \|G_i\| and Σ C_i / Σ_W G_i | n with costs |
| Trade frequency | trades per session day (median, max), executions per day | ≥ 5 days |
| Concentration | share of \|gross\| and of trades by underlying; Herfindahl Σ s_k² | n ≥ 10 |

## 4. Behaviour checks ("what to fix")

Each finding = rule, n, effect, exact trades listed, and the fixed caption: *"A pattern in your records, not a
diagnosis. Correlation only; small samples mislead."* Shown only when the minimum sample is met. Thresholds live in
`config/personal_analytics.yaml` (versioned), not code.

| Check | Measurable rule | Minimum | Literature basis |
|---|---|---|---|
| Revenge trading | A trade opened within 30 min after a losing exit on the same day whose size (lots) > 1.5× the user's median lots, or the count of entries in the 60 min after a loss > 2× the user's median 60-min entry rate. Report: rate after losses vs after wins, and expectancy of those trades vs the rest | ≥ 10 losing exits followed by a trade | loss-chasing / house-money: Thaler & Johnson 1990; Coval & Shumway 2005 (afternoon risk-taking after morning losses) |
| Averaging down | Adding to a position while it is at an unrealised loss (add price worse than current VWAP for long) | ≥ 5 occurrences | — |
| Disposition effect | median holding time of losers / winners > 1.0 with bootstrap CI excluding 1; and Odean's PGR − PLR where daily positions exist | ≥ 10 W and ≥ 10 L | Shefrin & Statman 1985; Odean 1998 |
| Overtrading | Days with trades > user's 90th percentile of trades/day: expectancy on those days vs others; cost drag on those days | ≥ 20 sessions | Barber & Odean 2000 |
| Opening-minutes entries | Entries 09:15–09:20 IST: expectancy and win rate vs rest | ≥ 10 such trades | — |
| Late-day entries | Entries after 14:45 IST (intraday products) | ≥ 10 | — |
| Oversizing | Trade lots > 2× the user's median lots (rolling 60 trades): expectancy and share of total loss | ≥ 5 such trades, ≥ 30 total | — |
| Stop discipline (needs plan) | Exit worse than the recorded stop by > 0.25 R | ≥ 10 trades with stops | — |

Citations are well-known papers; exact bibliographic details not re-opened today: UNVERIFIED (to verify before UI
copy links to them). The panel shows the top 3 findings ranked by ₹ impact (Σ net P&L of the flagged trades minus the
expectancy of the rest × their count), each with "show the N trades".

## 5. Backend (service boundary)

Trade Tracker (:8002) owns personal trades (`personal_trades.py`) and computes analytics; it reads Athena's local
read-only fills/orders/positions over HTTP (`_local()` guard) and never calls Kite. Athena (:8000) owns the Kite session
and capture. Orchestrator is not involved (no decision). The browser calls only Tracker (existing
`trackerBaseUrl()` pattern in `lib/personal-trades.js`).

New Tracker module `core/trade_tracker/personal_analytics.py` (pure functions over normalised trades) + routes:

```
GET  /api/tracker/personal/analytics?period=today|week|month|all|custom&from=&to=&basis=net|gross
200 {
 "as_of": "...Z", "period": {"from":"2026-09-01","to":"2026-10-06"}, "methodology_version": "pa-v1",
 "costs_config_version": "...", "coverage": {"sessions": 24, "missing_sessions": ["2026-09-12"],
   "unreconciled": 1, "basis_unknown": 2, "sources": {"LIVE_CAPTURE": 180, "CONSOLE_IMPORT": 412, "MCP": 0}},
 "overview": {"n_trades": 61, "net_pnl": {"value": -4210.5, "n": 58, "n_missing_costs": 3},
   "win_rate": {"value": 0.43, "ci95": [0.31, 0.56], "n": 60, "flat": 1},
   "expectancy_r": {"value": -0.12, "ci95": [-0.41, 0.15], "n": 37, "r_unknown": 24},
   "profit_factor": {"value": 0.82, "n": 60}, "max_drawdown": {"value": -9120, "peak_at": "...", "trough_at": "...", "recovered_at": null},
   "costs": {"value": 2875.4, "drag_pct_of_gross": 31.2, "n": 58}},
 "equity": [{"date": "2026-09-01", "equity": 820.0, "drawdown": 0.0, "n_trades": 3}],
 "calendar": [{"date": "2026-09-01", "net_pnl": 820.0, "n_trades": 3, "status": "CAPTURED|MISSING|NO_TRADES"}],
 "distribution": {"unit": "R|INR", "bins": [{"lo": -2, "hi": -1.5, "count": 4}], "n": 37},
 "breakdowns": {"time_of_day": [{"key": "09:15", "n": 9, "net_pnl": -1200, "win_rate": 0.33, "win_rate_ci95": [0.12,0.65], "expectancy": -133.3, "low_sample": false}],
   "weekday": [], "underlying": [], "option_type": [], "dte_bucket": [], "lots": [], "product": []},
 "behaviour": [{"id": "REVENGE", "rule": "entry within 30 min after a loss with lots > 1.5x median (2)",
   "config_version": "...", "n_flagged": 7, "n_base": 14, "effect": {"expectancy_flagged": -610, "expectancy_rest": -40},
   "impact_inr": -3990, "trade_ids": ["..."], "caption": "A pattern in your records, not a diagnosis..."}],
 "limitations": ["..."] }
GET  /api/tracker/personal/analytics/trades?period=...&sort=&filter=   -> trade rows (timeline) with plan vs outcome, R, MAE/MFE, events, source
GET  /api/tracker/personal/analytics/export.csv?period=...             -> trades + metric definitions header
POST /api/tracker/personal/import   (multipart; cross-site guard; size cap 5 MB) -> {"batch_id","rows","inserted","duplicates","rejected":[{"row","reason"}],"header_variant"}
```
Null means unknown; every metric object has `n`; a metric below its minimum returns `{"value": null, "n": k,
"reason": "LOW_SAMPLE", "min_n": 20}`.

Athena additions (read-only): `GET /broker/kite/fills?from=&to=` (exists in `broker_positions.py` history; expose),
`GET /broker/kite/orders?session_date=` and `/broker/kite/eod-positions?session_date=` from the capture tables.

## 6. UI (Athena client, Personal trades page)

Existing compact blotter and `DaySummary` stay on top, unchanged. A tab strip below them: **Today · Performance ·
Calendar · Trades · Behaviour · Import**. Period selector (Today / Week / Month / All / Custom) and Net/Gross toggle are
sticky in the Performance header; URL query holds the state (no localStorage for data).

```
┌ Personal trades ─────────────────────────────────────────── [Sync] ┐
│ [DaySummary — unchanged]                                           │
│ [Compact blotter — unchanged]                                      │
├ Today | Performance | Calendar | Trades | Behaviour | Import ──────┤
│ Period: (Today)(Week)(Month)(All)(Custom)    Basis: [Net|Gross]    │
│ Coverage: 24 sessions · 1 missing · 2 basis unknown  ⓘ             │
│┌Net P&L──┐┌Win rate──┐┌Exp. R────┐┌Profit f.┐┌Max DD───┐┌Costs───┐│
││ −₹4,210 ││ 43%      ││ −0.12R   ││ 0.82    ││ −₹9,120 ││ ₹2,875 ││
││ n=58    ││ 31–56% n60││ n=37 (24?)││ n=60    ││ 12–19 Sep││31% drag││
│└─────────┘└──────────┘└──────────┘└─────────┘└─────────┘└────────┘│
│ Equity curve (line) with drawdown band below (area, shaded)        │
│ ─────────────────────────────────────────────── hover: day, ₹, n   │
│ ┌ R distribution (histogram, 0 line) ┐ ┌ What to fix (top 3) ─────┐│
│ │  ▂▅█▃▁ | ▂▃▁                       │ │1 Revenge entries 7/14 … ││
│ └────────────────────────────────────┘ │  −₹3,990 [show 7 trades] ││
│ Breakdowns: [Time][Weekday][Underlying][CE/PE][DTE][Lots]          │
│ ┌bucket │ n │ net ₹ │ win% (CI) │ exp ₹ │ exp R ┐ sortable, n<5 grey│
└────────────────────────────────────────────────────────────────────┘
Calendar: month grid, cell colour = diverging net P&L (colour-blind safe, value + n as text),
hatched = MISSING capture, blank = no trades.  Trades: timeline rows
[time | contract | side lots | plan: entry/stop/T1 | outcome: exit, R, ₹ net | hold | MAE/MFE | source] → expand: fills,
events, journal note.  Behaviour: all checks with rule text, n, minimum, and "not enough data (k of 10)" when below.
Import: drop zone, header-variant preview of first 5 rows, result counts, rejected rows.
```

Components (new, `components/personal/analytics/`): `AnalyticsTabs`, `PeriodSelector`, `CoverageNote`, `MetricTile`
(value + n + CI + definition tooltip; renders "—, n=k (needs 20)" below min), `EquityDrawdownChart`, `PnlCalendar`,
`RDistribution`, `BreakdownTable` (sortable, keyboard, `aria-sort`), `FixPanel`, `TradeTimeline`, `BehaviourList`,
`ConsoleImport`, `ExportMenu` (CSV from Tracker; PDF via print stylesheet `@media print`). Lib: `lib/personal-analytics.js`
(fetchers + formatting only; no metric computed in the browser). Charts: existing chart library in the client
(confirm in package.json); colours from tokens; every chart has a table fallback and an `aria-label` summary.
Mobile (<768 px): tiles 2×3 grid, charts full width, tables become stacked cards with the sort control as a select,
calendar shows week rows. Comfort/compact density respected. Empty state: "No closed trades in this period" with
coverage; low-sample: tile value replaced by "needs n ≥ 20 (have k)".

## 7. Build plan (tickets)

| Ticket | Scope | Files (owner) | Tests |
|---|---|---|---|
| T-353a | MCP read-only tool allowlist + stop sending REST token + delete local CLI fallback (F-W5-1..4) | `mcp_sse_client.py`, `holdings_sync_service.py`, `candle_sync.py`, `requirements.txt` (Claude) | refuse 7 write/login names + unknown with 0 requests; allow 15 read names; drift test; existing R-004 tests green |
| T-353b | Capture orders + EOD positions + capture_runs; fills range/orders/eod endpoints | `trade_journal.py`, `broker_positions.py`, `broker_controller.py` (Claude) | MockTransport Kite; idempotent re-run; missing-day row |
| T-353c | Synthetic fixtures generator: seeded trades (options CE/PE, scale-in/out, partial fills, flips, overnight carry, expiry worthless/exercised, rejections, revenge/oversize/opening-minute patterns with known answers) + golden metric JSON | `core/trade_tracker/tests/fixtures/personal_synth.py` (Claude) | determinism (seed → same sha256) |
| T-353d | Reconciliation + FIFO round trips + charges (reuse `fills_basis`, `costs_for`; extend costs.yaml to all segments with source date) | `personal_analytics.py` (recon part), `config/costs.yaml` (Claude) | golden cases incl. UNRECONCILED, BASIS_UNKNOWN, expiry |
| T-353e | Metrics + behaviour checks + config yaml | `personal_analytics.py`, `config/personal_analytics.yaml` (Claude) | each metric vs hand-computed fixture; min-n → null+LOW_SAMPLE; Wilson/bootstrap fixed seed |
| T-353f | Tracker routes + Console import parser | `personal_trades.py` router, `personal_import.py` (Claude) | header variants, unknown header 422, duplicate/conflict rows, size cap, cross-site guard |
| T-353g | UI tabs, tiles, charts, tables, calendar, timeline, behaviour, import, export | `components/personal/analytics/*`, `lib/personal-analytics.js`, `PersonalTrades.jsx` (Codex) | jest/RTL with fixture JSON: low-sample rendering, no number without n, sorting, a11y (axe), mobile snapshot; verify on Windows localhost per AGENTS.md |
| T-353h | Review + evidence | tracker entry, review notes (other agent) | peer-code-review checklist; grep `place_order` zero in changed files |

Dependencies: a → b (fallback path); c before d/e; d → e → f → g. All offline-testable from T-353c fixtures; no test
touches Kite, MCP or a production DB.

Open questions for the user: capital baseline for drawdown %; whether imported Console history may be stored
indefinitely; whether MCP fallback is wanted at all (W5 says it adds no data).
