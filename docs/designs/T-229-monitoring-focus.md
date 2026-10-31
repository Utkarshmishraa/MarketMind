# T-229 — Monitoring focus: Active trades, compact approval queue, no expired contracts (R-074) — design, phase 1

Status: **DESIGN ONLY (5 Oct 2026, ~15:40 IST).** No code, config, board or deployment was changed. Owner Claude;
reviewer: Claude review agent (BOARD.md T-229). Decision support only: nothing here places, modifies or cancels an
order. Approval stays with the Orchestrator, Telegram forwarding stays OFF, and AI approves nothing.

> R-074 (user, 5 Oct, after the first live SHADOW session; `evidence/feedback/2026-10-05/session-notes.md`):
> "I was too much overwhelmed by the frequent shifting of the trades and not able to monitor what matters most."
> Notes: personal stop/target/trail events fill the F&O approval queue; approved items get lost in the list and the
> trade actually taken cannot be selected; closed personal trades show everywhere; an expired idea, "IDFCFIRSTB OCT
> 82 CE", is shown as an active trade although the user never bought it ("track only if bought").

Grounding: the `develop` working tree and the live services on the RTX 2060 machine, read with HTTP GETs only
(15:29 IST: `/api/orchestrator/inbox?mode=live&limit=500`, `/api/orchestrator/ideas?mode=live&limit=500`,
`/api/orchestrator/personal/positions`, `/api/tracker/personal/positions`). No Kite call was made; contract-listing
facts below come from code and stored payloads.

---

## 0. Summary

**Root causes (measured, not guessed):**

| # | Symptom | Root cause | Evidence |
|---|---------|------------|----------|
| RC1 | Personal events in the approval queue | Tracker POSTs every PERSONAL_TRADE event to `/api/orchestrator/inbox/personal-events`. That route files it as `PENDING_APPROVAL`, the same status as a trade idea (`ideas/router.py` `accept_personal_event`). | Today: **98 of 138** inbox items are PERSONAL_TRADE, all PENDING. Types: 31 LIMIT_STOP_ADVISED, 20 OPENED, 18 CLOSED, 10 TRAIL_MOVED, 9 LIMIT_LOSS_EXIT, 6 STOP_NEAR, 4 TARGET_1_HIT, 1 STOP_HIT. Between 1 and 22 arrive per hour. |
| RC2 | Queue never empties | Pending items never lapse. `Inbox` has no expiry, and the UI caps the list at 150 rows, newest first. | **386 PENDING_APPROVAL**, dating back to 15 Sep (FNO 157, STOCK 229). The only APPROVED item in the database is a personal OPENED event. |
| RC3 | Approved item "lost" | Approving an OPTION_IDEA only sets `notification_inbox.status=APPROVED` (`Inbox.decide`). Nothing links it to the idea card or to a position, and nothing tracks it. Only STOCK_IDEA queues a Tracker hand-off (`_queue_equity_handoff`). The approved row keeps its place in the "newest" list and the next refresh rebuilds it there. | `router.py approve()`; `inbox.py decide()`; `ideas-view.js decide()` only greys the buttons. |
| RC4 | "Active trades" shows trades never bought | The ideas view groups MIA *paper* ideas by `idea.status === 'ACTIVE'` under the heading **"Active trades"** (`ideas-view.js renderColumns`). Those are recorded ideas, not the user's positions. | 28 option ideas from today are ACTIVE (30 in total), and none of them was bought except as noted below. |
| RC5 | IDFCFIRSTB OCT 82 CE "expired" yet active | **Premature, future-dated IDEA_EXPIRED.** The live intraday pass reruns `staged.simulate_staged` on bars up to *now*. When the entry has not traded yet, it emits `IDEA_EXPIRED` stamped at the 15:00 cut-off even though 15:00 has not arrived (`staged.py`, `if activated_at is None`). Events are append-only (`IdeaStore.save_ideas`), and a later pass appends `ACTIVATED`. `ideas` status is overwritten to ACTIVE, and the events are sorted by `at`, so the card shows **ACTIVE · IDEA EXPIRED**. | IDFCFIRSTB idea `75f1d5271b87acb1`: WATCHLIST 10:55, IDEA 11:24, ACTIVATED 12:31, IDEA_EXPIRED 15:00, status ACTIVE. **35 ideas** have both ACTIVATED and IDEA_EXPIRED (16 of the 30 ACTIVE options show IDEA_EXPIRED as their last event). |
| RC6 | Contract "does not exist" | The contract itself is very likely listed. Staged contracts are picked from the Kite instrument dump (`watch_market.catalogue` drops expired NFO rows), and the expiry is 27 Oct 2026 with token 20866306. *Not verified against today's dump: no Kite call was allowed.* What is missing is a **re-check**. Nothing re-validates a stored idea, saved watch or position contract against today's instrument list on later days or after expiry, and no `contract_state` field exists. | `watch_market.parse_instruments`; `ideas/store.py` (no validity field). |
| RC7 | Closed trades everywhere | Tracker `positions()` returns OPEN plus **today's CLOSED** rows. Athena *Personal trades → Open positions* renders every item, and its header says "N open" while counting the closed rows as well. | Tracker has 20 positions today: **18 CLOSED, 2 OPEN**. |
| RC8 | Constant reshuffling | (a) Every 60 s `ideas-view.js render()` rebuilds the cards with `replaceChildren` and **destroys every chart** (`charts.forEach(remove)`). (b) Cards are sorted by the **last event time**, so every lifecycle event moves a card. (c) Group membership depends on stop-proximity. (d) The inbox is rebuilt and re-opens the first 3 pending rows (`row.open = … < 3`), collapsing the row the user opened. (e) A new personal event arrives every few minutes and pushes everything down. (f) Personal chart panels appear and disappear with each of the 20 open/close cycles. (g) Counts include stale and personal items. | Code references in §2. |
| RC9 | "Stop approaching" never populates | `refreshQuotes()` is dead code: it is never called and `refreshGeneration` is never declared. The `quotes` map stays empty, so every active idea reads "Current premium unavailable". | `ideas-view.js` lines 246–264. |

**Useful signal:** 4 of the user's 20 positions today used the exact tradingsymbol of an MIA idea, each opened 12–55
min after the idea's ACTIVATED event: 360ONE 1060 CE, KEI 4700 CE, TMPV 285 CE and HYUNDAI 1980 PE. Auto-linking by
tradingsymbol would have caught all four. HYUNDAI had **two** ideas on the same contract, so the matcher must handle
ambiguity.

**Proposal (3 batches):**

1. **Batch 1, backend:**
   - Fix the premature expiry and void the bad events.
   - Personal events become `ALERT_ONLY`, never pending.
   - Pending items lapse.
   - Add a contract-validity check.
   - Add an `idea_position_links` table with an auto/manual link, and one read endpoint, `/api/orchestrator/monitor`.
   - The Tracker gains an open-only filter and a server-side verdict.
2. **Batch 2, Orchestrator page:**
   - An **Active trades** table at the top.
   - A compact **Approval queue** (pending ideas only).
   - **Approved — waiting for entry**.
   - An alerts feed.
   - The MIA paper ideas are renamed and moved below.
   - Rows are patched by key and never re-rendered wholesale.
3. **Batch 3, Athena:**
   - The same Active trades panel at the top of the Dashboard.
   - Personal trades shows open positions only, with closed trades in history.
   - Today's trades collapses closed rows into a count.

---

## 1. Current state, panel by panel

### 1.1 Orchestrator page (`core/orchestrator/dashboard/`), Triggered tab (default)

| Panel (file) | Lists | Sort | Refresh | Why it shifts |
|---|---|---|---|---|
| Segment bar F&O / Stocks (`ideas-view.js`) | "N live · M to approve" | — | 60 s | M includes the 386 stale pending items and the personal events, so it never falls. |
| Lifecycle KPI filters (Priority / Active / Target hits / Stop approaching / Closed) | Counts of the idea cards | — | 60 s | Counts jump as ideas activate or close. "Stop approaching" is always 0 (RC9). |
| Watchlist & pending ideas (`renderPending`) | Chips for untriggered ideas, plus expired ones behind a button | Store order | 60 s | Full rebuild. |
| Idea groups "Stop approaching / **Active trades** / Target hits / Other outcomes" (`renderColumns`) | MIA ideas (paper), 2-column cards with charts inside `<details>` | Near-stop first, then **last event time desc** | 60 s, full rebuild, charts destroyed | RC4, RC8a–c. |
| Approval inbox (`renderInbox`, sticky right column) | **Every** inbox row of the segment: ideas, watchlist, index plan, TRADE and **PERSONAL_TRADE**, all statuses, up to 150 | `event_at` desc ("Newest") or asc | 60 s, full rebuild | RC1, RC2, RC8d–e. Category chips appear and disappear with their counts. |
| Trade alarm (`trade-alarm.js`) | ALERT_CE/PE decisions in PAPER/ALERT only | — | SSE + 2 s poll | Inactive in SHADOW, so it is not a cause today. |

Markets tab (`option-alerts.js`): manual watches; one `<details>` with four charts per open personal position, synced
every 60 s from `/api/orchestrator/personal/positions`. A panel is added when a position opens and removed when it
closes. Today that meant 20 cycles. The first panel ever added is opened automatically.

Evidence / Replay / Operations tabs (`dashboard.js`, 30 s): no trade rows, so they are out of scope.

### 1.2 Athena client (`core/athena/app/client/`)

| Place | Lists | Refresh | Issue |
|---|---|---|---|
| Dashboard (`app/dashboard/page.jsx` → `SignalHeatmapDashboard`) | Heatmap and research; **no trades** | — | No "what I hold" view at the top. |
| Orchestrator (`app/orchestrator/page.jsx`) | An iframe of :8001 | — | Inherits §1.1. |
| Personal trades (`components/personal/PersonalTrades.jsx`) | "Open positions" = **all** Tracker items, including today's CLOSED (RC7); a "Closed personal trades" table | 15 s | 18 closed cards sit among 2 open ones. The verdict is computed client-side (`lib/personal-trades.js positionAdvice`), so the Orchestrator page cannot show it. |
| Session → Today's trades (`ManualTradeJournal.jsx`, `lib/journal-view.js`) | Kite open rows (filtered correctly) **plus every closed trade today** (`closedRow`), then manual journal rows; it already offers an *idea_id link* when recording a manual trade | 30 s | Closed rows dominate the list. The idea link exists only for manually typed trades. |

### 1.3 What "approve" does today

The approve handler is `POST /api/orchestrator/inbox/{event_id}/approve` (`ideas/router.py`):

1. It runs the risk-gate and backtest-gate override checks.
2. It calls `Inbox.decide` → `status=APPROVED`, `forward_status` NULL.
3. The forwarder (`api.py`, `pending_forward`) leaves the row as `FORWARDING_DISABLED`.
4. A STOCK_IDEA additionally queues an `EquityIdea` hand-off to the Tracker (`/api/equity-ideas`). An OPTION_IDEA,
   WATCHLIST or INDEX_PLAN item gets **nothing else**.

As a result, the idea card does not know it was approved, the Tracker never hears about it, and no position is ever
linked to it.

---

## 2. Design

Principles:

- **Show what the user holds first.**
- **One place per kind of thing.**
- **Order is fixed by immutable keys.**
- **Every threshold comes from config.**
- **Nothing is deleted.** Old rows change status with a recorded reason.

### 2.1 State model

```
 idea event (IDEA / NEW_IDEA / ACTIVATED)
        │  inbox: PENDING_APPROVAL ──reject──▶ REJECTED (history)
        │            │ lapse (cut-off / invalidated / contract invalid / new session) ──▶ LAPSED (history)
        │            ▼ approve
        │        APPROVED ──creates──▶ link WAITING_ENTRY ──skip──▶ SKIPPED (history)
        │                                   │ lapse ─────────────▶ LAPSED (history)
        │                                   │ Kite position, same tradingsymbol (auto) / "I took this" (manual)
        │                                   ▼
        │                               ENTERED ──position closed──▶ CLOSED (history)
 personal Kite position (Tracker) ─────────▶ Active row (source PERSONAL), linked to an idea if one matches
 PERSONAL_TRADE event ─▶ inbox ALERT_ONLY (never pending) ─▶ alert log of that Active row + alerts feed
```

The new inbox statuses are `ALERT_ONLY` and `LAPSED`. Neither is counted as pending. The approval-gate statuses
`HELD_BACKTEST` and `INFO_ONLY` are unchanged.

### 2.2 Active trades (top of the Orchestrator Triggered tab and of the Athena Dashboard)

**Rows:**

- Every **OPEN** Tracker personal position, whether or not it is linked to an idea.
- Every link in state **ENTERED** whose position is still OPEN. These are the same rows, enriched with the idea.

Nothing else appears. MIA paper ideas are **not** Active trades, and closed positions leave the table (§2.4).

**Columns** (one line per row; Zerodha naming via `display_name`, e.g. "NIFTY 6th w OCT 22500 CE"):

| Column | Source |
|---|---|
| Name + copy-symbol + source chip (`Personal` / `MIA idea · linked auto|manual`) | Tracker position; link table |
| Qty (lots) · Avg | Tracker `quantity`, `lots`, `avg_price` |
| LTP · quote age | Tracker `ltp`, `as_of`; stale beyond `monitoring.quote_stale_seconds` is shown as "stale" |
| P&L ₹ / % | Tracker `pnl`, `pnl_pct` |
| SL: current / trailed | Tracker `levels.current_stop`, `trailing_stop` |
| T1 / T2 | Tracker `levels.targets[0..1]` |
| Verdict HOLD / TIGHTEN / BOOK / EXIT + one-line headline | **Tracker `verdict` (new, server-side, §2.7)** |
| Last alert (type · time) + expand to the alert log | Tracker `events` (`PERSONAL_*`, `LIMIT_*`, `TRAIL_MOVED`…) |
| Contract state | §2.5 (`VALID` hidden; anything else shown in red) |

**Order:** by entry time ascending. That is `opened_at`, or `first_seen` for carried positions, with carried
positions first and `position_id` breaking ties. The order **never** follows `updated_at`, P&L or verdict. A new
position is appended at the bottom. The verdict colour changes in place.

**Expand:** a row expands in place (`<details>`, open state remembered per `position_id`) to show the alert log, the
idea's reasons and invalidation when linked, and a "Charts" button that focuses the existing Markets-tab panel.

**Empty state:** "No open positions in Kite · N approved ideas waiting for entry".

### 2.3 Approval queue and "Approved — waiting for entry"

- The **approval queue** shows only `PENDING_APPROVAL` rows of categories OPTION_IDEA, STOCK_IDEA, INDEX_PLAN and
  WATCHLIST that have not lapsed, for the current segment.
  - Each row is one line by default: time · name · BUY CE/PE · entry/SL/T1 · R:R · gate badge · Approve/Reject.
  - Rows are ordered by `event_at` **ascending**, so the oldest actionable item stays on top and new items append
    below. The order never changes on refresh.
  - The risk-gate BLOCK and backtest HELD lists stay as their own collapsed sub-lists, unchanged from T-198/T-225.
- **Approved — waiting for entry** lists links in state WAITING_ENTRY. Each row shows the name, the approved time,
  the entry condition, "lapses at HH:MM", and the buttons **"I took this"** and **"Skip"**.
  - "I took this" opens a chooser of the user's OPEN positions, filtered to the same tradingsymbol first and then the
    same underlying.
  - A row lapses automatically at the idea's lapse time (§2.6).
- **Alerts feed** (collapsed `<details>` under the queue): the newest `monitoring.alerts_feed_size` ALERT_ONLY and
  TRADE events. Each alert also appears in its Active row's alert log. Alerts are acknowledged as a group, not one by
  one. Nothing in this feed is approvable.

### 2.4 Closed trades

- Tracker `GET /api/tracker/personal/positions` gains `status=open|closed|all`, with **default `all`** for backward
  compatibility. Every live view calls `status=open`.
- A position that closes while on screen is greyed with "Closed · net ₹…" for `monitoring.closed_linger_seconds`
  (default 60) and is then removed. A "N closed today → history" link leads to Personal trades → Closed.
- The Athena Personal trades "Open positions" section filters to OPEN, and its header count is correct.
- ManualTradeJournal's "From your Kite account" shows open rows plus a one-line "N closed today · net ₹… · show"
  toggle, collapsed by default.
- The Orchestrator ideas view hides "Other recorded outcomes" (closed or expired ideas) behind a **History** toggle.

### 2.5 Contract validity

The check lives in a new module, `core/orchestrator/contract_validity.py`, owned by the Orchestrator:

```
contract_state(contract, catalogue_rows | None, today) -> VALID | EXPIRED | INVALID_CONTRACT | UNVERIFIED
```

- `EXPIRED`: `contract.expiry < today` (IST). No Kite call is needed.
- `INVALID_CONTRACT`: the catalogue loaded and no row has the same `instrument_token` **and** `tradingsymbol`.
  `parse_instruments` already drops expired NFO rows, so this also catches symbol and lot changes.
- `UNVERIFIED`: the catalogue is unavailable (no Kite session). The row is shown with an amber "contract not
  verified" chip. It is never silently treated as valid, and never hidden. Hiding it would hide a real position.
- The catalogue comes from `watch_market.catalogue()`. It is already cached for `cache_ttl_seconds` (3600), so the
  check adds no extra Kite calls.

The check is applied at four points:

1. **Idea save:** `IdeaStore.save_ideas`, or the staged pass before it, refuses to create an idea on an EXPIRED or
   INVALID_CONTRACT contract and logs `idea_contract_invalid` through `market_observability`.
2. **Read models:** `/api/orchestrator/monitor` and `/api/orchestrator/ideas` add `contract_state`. An idea whose
   contract is not VALID or UNVERIFIED is reported with the status `EXPIRED` or `INVALID_CONTRACT` instead of ACTIVE.
   This is a display state; the stored status is not rewritten.
3. **Pending and waiting:** a pending inbox row or a WAITING_ENTRY link whose contract is not VALID lapses with that
   reason (§2.6).
4. **Saved Markets watches:** `workspace.js` already drops unknown tokens. Add a visible "removed: contract expired"
   note instead of dropping them silently.

### 2.6 Lapse rules (all from config)

`core/config/ideas.yaml` gets a new block (values are proposals and need user confirmation):

```yaml
monitoring:
  approval_lapse:
    option_idea: idea_expiry          # same cut-off as staged.idea_expiry ("15:00"); untriggered ideas lapse there
    after_activation_minutes: 30      # an ACTIVATED/NEW_IDEA entry is actionable this long after its event
    stock_idea_sessions: 1            # stock ideas lapse at the close of the Nth session after the event
    index_plan: session_close
    watchlist: session_close
  link:
    auto_link: true
    window_before_approval_minutes: 30   # a position opened shortly BEFORE approval still auto-links
    waiting_lapse: idea_invalidation_or_session_close
  closed_linger_seconds: 60
  alerts_feed_size: 30
  quote_stale_seconds: 120
  poll_seconds: 15                       # monitor endpoint polling from both UIs
```

- **Pending lapse:** a pending row lapses at the earliest of:
  - the category cut-off;
  - its idea leaving an actionable status (STOP_HIT, TARGET_*, EXPIRED, CLOSED);
  - a contract state other than VALID or UNVERIFIED;
  - the session ending.
- **Mechanics:** a sweep runs on every `/monitor` and `/inbox` read and in the existing 60 s inbox background loop. It
  is idempotent and writes `LAPSED` with `decision_note='lapsed: <reason>'`.

### 2.7 Verdict on the server

- Port `positionAdvice` (`lib/personal-trades.js`) to the Tracker as `verdict_for(position)` in
  `trade_tracker/personal_trades.py`. It uses the same rules, and the per-trade limit comes from `risk.yaml` via the
  levels payload, as today.
- Add `verdict: {action, headline, stop}` to `_view`.
- Athena uses the server verdict and keeps the JS function only as a fallback for older Tracker builds.
- A parity test runs the same fixture set through both implementations.
- The Tracker already raises `LIMIT_STOP_ADVISED` and `LIMIT_LOSS_EXIT` (T-226), so this is a single source, not new
  logic.

### 2.8 Stability rules (both UIs)

1. **One poll.** `GET /api/orchestrator/monitor` runs every `monitoring.poll_seconds`. The response carries a
   `version` hash of its rows. If the version is unchanged, the UI does no DOM work at all.
2. **Keyed patching.**
   - Rows are kept in a `Map<key, element>`. The key is the `position_id`, the link id or the inbox `event_id`.
   - On each poll, only changed cells are written (`textContent`, `data-tone`). New keys are inserted at their sorted
     position, using the fixed keys from §2.2 and §2.3. Removed keys go through the linger rule.
   - The React panels use stable `key=` and memoised rows.
3. **No auto-open and no auto-collapse.**
   - `<details>` state is stored per key (in memory, plus `localStorage` for UI preference only).
   - The inbox's "open first 3 pending" rule is removed. A newly arriving pending row is highlighted for 10 s instead.
4. **Charts are never torn down by a data refresh.** `render()` stops calling `charts.forEach(remove)`. Charts are
   created once per card and updated with `series.update`/`setData`.
5. **Counts come from the server.** `/monitor` returns `counts` computed with the same filters as the lists. A count
   changes only when a row enters or leaves.
6. **Personal chart panels** (Markets tab) are keyed by `position_id` and never auto-open. A closed position's panel
   gets a "closed" label and is removed after the linger time.
7. **Dead code:** remove `refreshQuotes()` (RC9), or wire it with a declared generation counter. Recommendation:
   remove it, because LTP and stop distance now come from the Tracker on the Active rows.

---

## 3. API changes

### Orchestrator (:8001)

| Endpoint | Change |
|---|---|
| `GET /api/orchestrator/monitor?mode=live` (**new**) | Returns `{as_of, version, active[], waiting[], queue{items[], blocked[], held[], counts}, alerts[], closed_today{count, net_pnl}, catalogue{status, loaded_at}, config{poll_seconds, closed_linger_seconds, quote_stale_seconds}}`. It reads Tracker `/api/tracker/personal/positions?status=open` over HTTP (as `personal_positions` already does), the inbox, the ideas store and the link table, and runs the lapse sweep and the auto-link pass. Read-only towards the broker. If the Tracker is down, it returns `active: null` with a reason. It never returns an empty list as if no position were open. |
| `POST /api/orchestrator/links/{link_id}/enter` (**new**) | Body `{position_id}`: the user's "I took this". Validates that the position is OPEN and is not linked elsewhere. |
| `POST /api/orchestrator/links/{link_id}/skip` (**new**) | WAITING_ENTRY → SKIPPED with an optional note. |
| `POST /api/orchestrator/links/{link_id}/unlink` (**new**) | ENTERED → WAITING_ENTRY, to undo a wrong auto-link. Audited. |
| `POST /api/orchestrator/inbox/{id}/approve` | For OPTION_IDEA, STOCK_IDEA and INDEX_PLAN, also creates the WAITING_ENTRY link with its `lapse_at`. The existing STOCK hand-off is unchanged. |
| `POST /api/orchestrator/inbox/personal-events` | Files rows with initial status `ALERT_ONLY`. The Tracker needs no change. |
| `GET /api/orchestrator/inbox` | Adds `view=queue` (actionable pending only, used by the UI). The existing parameters still serve history. `pending_by_segment` excludes `ALERT_ONLY` and `LAPSED`. |
| `GET /api/orchestrator/ideas` | Adds `contract_state` and a display `status` (§2.5), plus `approval` (`{inbox_status, link_state}`) on each idea. |

All new POSTs are user bookkeeping. They touch no broker, are rejected in replay mode for live links, and are logged
through `market_observability`.

### Trade Tracker (:8002)

| Endpoint | Change |
|---|---|
| `GET /api/tracker/personal/positions` | `status=open|closed|all` (default `all`), plus `verdict` on each item (§2.7). |

The Tracker makes no trading decision. The verdict is the same advisory label already shown in Athena.

---

## 4. Data model and migration

The new table goes in the Orchestrator ideas database. The live and replay stores are separate, as for the inbox,
and `Repository/connect` uses WAL with `busy_timeout=30000`.

```sql
CREATE TABLE IF NOT EXISTS idea_position_links (
  link_id TEXT PRIMARY KEY,                 -- sha256(inbox_event_id)[:16]
  idea_id TEXT NOT NULL, inbox_event_id TEXT NOT NULL UNIQUE, category TEXT NOT NULL, segment TEXT NOT NULL,
  tradingsymbol TEXT, exchange TEXT, instrument_token INTEGER, underlying TEXT,
  session TEXT NOT NULL,                    -- IST date of approval
  state TEXT NOT NULL CHECK (state IN ('WAITING_ENTRY','ENTERED','SKIPPED','LAPSED','CLOSED')),
  state_reason TEXT, link_basis TEXT CHECK (link_basis IN ('AUTO_SYMBOL','MANUAL') OR link_basis IS NULL),
  position_id TEXT UNIQUE,                  -- Tracker personal position id; one idea per position
  approved_at TEXT NOT NULL, lapse_at TEXT, entered_at TEXT, closed_at TEXT, updated_at TEXT NOT NULL,
  history_json TEXT NOT NULL DEFAULT '[]'   -- every transition {at, from, to, basis, note}
);
CREATE INDEX IF NOT EXISTS links_state ON idea_position_links(state, session);
```

`ALTER TABLE idea_events ADD COLUMN void_reason TEXT` (RC5). Read models skip voided events, but they stay in the
database and in the audit trail.

### Auto-link pass

The pass runs on each `/monitor` read and is debounced to `poll_seconds`.

- **Candidate positions:** OPEN, BUY, with no existing link.
- **Match:** the same `tradingsymbol` and exchange as a WAITING_ENTRY link of the same session, with the position's
  `opened_at` (or `first_seen`) no earlier than `approved_at - window_before_approval_minutes`.
- **Exactly one candidate link:** the pair moves to ENTERED with basis AUTO_SYMBOL.
- **More than one candidate** (the HYUNDAI case): nothing is linked, and the row shows a "Link to idea?" chooser.
- **Hint for unapproved ideas:** a personal position matching an *unapproved* idea's contract shows a hint, "matches
  MIA idea (not approved)". This is display only, and no link is created.
- **Close:** when the position closes, the link moves to CLOSED.

### Migrations

All migrations are idempotent and run in `Inbox.initialize` and `IdeaStore` init.

1. **Personal events:** `UPDATE notification_inbox SET status='ALERT_ONLY', decision_note='T-229: personal event,
   not approvable' WHERE category='PERSONAL_TRADE' AND status='PENDING_APPROVAL'` (98 rows today).
2. **Stale pending:** pending rows whose session is before today become `LAPSED` with the reason `T-229 migration:
   session ended` (about 249 rows). Today's rows go through the normal sweep.
3. **Bogus expiry events:** void any `IDEA_EXPIRED` event of an idea that has an `ACTIVATED` or `NEW_IDEA` event
   recorded later, i.e. `rowid` greater than the expiry row's. Reason: `premature expiry (RC5)`. This affects 35
   ideas. Their inbox rows, if any, become `LAPSED` with the same reason.
4. **Engine fix (`staged.py`):** emit `IDEA_EXPIRED` only when the session clock has passed the cut-off. That means
   the bars reach `expiry`, or `now >= expiry` is passed in by the live pass. Until then the idea stays PENDING.
   - Replay is unaffected, because full-session bars always reach the cut-off.
   - Rationale: an idea must not be shown as expired at 11:24 for a 15:00 cut-off.

No rows are deleted. Every change carries a reason, so the audit history stays intact.

---

## 5. What fits on a 1366 × 768 laptop (Orchestrator Triggered tab, browser chrome ~110 px → ~650 px visible)

```
┌ top bar (one line, 44 px): Orchestrator · tabs · NIFTY · providers · SHADOW · clock ───────────────────────────┐
├ ACTIVE TRADES · 2 open · net +₹1,240 · 3 closed today → history ──────────────── (≈ 44 + 5×36 px = 224 px) ─────┤
│ Name ▸copy · src  │ Qty·Avg   │ LTP·age │ P&L ₹ / %   │ SL now/trail │ T1 / T2   │ Verdict              │ Last alert │
│ NIFTY 6th w OCT 22500 CE · Personal │ 130·136.7 │ 141.2 12s │ +585 +3.3% │ 86 / —  │ 176 / 215 │ HOLD — stop 86 │ OPENED 14:30 │
│ … (max 5 rows visible, then the table scrolls inside; header sticky)                                          │
├──────────────── main column (1fr) ──────────────────────────────┬──── right column (340 px, sticky) ─────────────┤
│ MIA ideas · triggered (paper, not your trades) · [History]      │ APPROVAL QUEUE · F&O 3 · Stocks 2              │
│   compact cards, fixed order by trigger time asc                │   one-line rows, oldest first, Approve/Reject  │
│ Watchlist & pending (collapsed by default)                      │ APPROVED — WAITING FOR ENTRY · 1               │
│                                                                 │   name · lapses 15:00 · [I took this] [Skip]   │
│                                                                 │ ▸ Alerts feed (12)                             │
└─────────────────────────────────────────────────────────────────┴────────────────────────────────────────────────┘
```

- **Above the fold:** Active trades (all rows up to 5), the queue header with its first 4–5 rows, and the waiting
  list. Everything else is below the fold.
- **Width:** the Active trades table has 9 columns and needs about 960 px. At 1366 it uses the full width above the
  two-column split. Below 1100 px the existing breakpoint stacks the columns, and the table hides the "Last alert"
  and "T1/T2" columns, which move into the expanded row.
- **Athena Dashboard (≈1366 minus the side nav, ~1140 px):** the same table sits at the top in compact form, without
  the "Last alert" column, and the heatmap follows below it.

---

## 6. Batches, files, tests

All three batches are Claude-owned (T-229). Before editing, each batch must:

- Claim its files on `docs/BOARD.md` and re-read them.
- Check `git status` for concurrent edits. Note that `evidence/testing/2026-10-04/*` is untracked work by another
  session; leave it alone.
- Not deploy during market hours.

### Batch 1 — backend (Orchestrator + Tracker)

**Files:**

- `core/orchestrator/inbox.py`: statuses `ALERT_ONLY` and `LAPSED`, the migrations, `lapse()`, and
  `pending_by_segment` exclusions.
- `core/orchestrator/ideas/router.py`:
  - `accept_personal_event` → ALERT_ONLY;
  - approve → create the link;
  - `/monitor`, `/links/*`;
  - `inbox?view=queue`;
  - ideas `contract_state`/`approval`.
- `core/orchestrator/ideas/store.py`: the link table, `void_reason`, the voided-event filter in `ideas()`, and the
  auto-link pass.
- `core/orchestrator/ideas/staged.py`: the expiry fix (RC5).
- `core/orchestrator/contract_validity.py` (**new**).
- `core/orchestrator/ideas/monitor.py` (**new**): assembles `/monitor` and runs the lapse sweep and auto-link.
- `core/config/ideas.yaml`: the `monitoring:` block.
- `core/trade_tracker/personal_trades.py`: `status` filter and `verdict_for`.
- `core/docs` / `docs/PERSONAL_TRADES.md`: endpoint notes.

**Tests:**

- `orchestrator/tests/test_notification_inbox.py`: personal → ALERT_ONLY, never pending; migrations idempotent;
  lapse reasons.
- `test_approval_inbox_flow.py`: approve creates WAITING_ENTRY; skip/enter/unlink transitions; replay isolation.
- **New** `test_monitor_links.py`:
  - auto-link on a unique symbol match;
  - no link when 2 candidates match;
  - no link outside the window;
  - a position closing moves the link to CLOSED;
  - Tracker down → `active: null`;
  - the order stays stable across polls when `updated_at` changes;
  - the `version` is unchanged when the data is unchanged.
- **New** `test_contract_validity.py`: EXPIRED by date, INVALID_CONTRACT by a missing token or symbol, UNVERIFIED
  with no catalogue, and no new idea on an invalid contract.
- `test_staged*`: a live pass at 11:30 with an unfilled entry emits no IDEA_EXPIRED, while a full session still
  does. The migration voids the IDFCFIRSTB-shaped fixture.
- `trade_tracker/tests/test_personal_trades.py`: `status=open` filters out CLOSED, and the verdict matches the JS
  fixtures (HOLD/TIGHTEN/BOOK/EXIT, parity cases).

**Acceptance:**

- The live inbox queue has 0 PERSONAL_TRADE rows.
- No pending item is older than its lapse.
- IDFCFIRSTB `75f1d5271b87acb1` no longer shows IDEA_EXPIRED as an event.
- `/monitor` returns the 2 open positions only.
- The full pytest suites for orchestrator and trade_tracker pass.

### Batch 2 — Orchestrator page

**Files:**

- `core/orchestrator/dashboard/active-trades.js` (**new**): keyed table, queue, waiting list, alerts feed, one poll.
- `index.html`: the section host at the top of the Triggered view, plus the script tag.
- `workspace.js`: Triggered = [active-trades, triggered-ideas].
- `ideas-view.js`:
  - remove the inbox rendering (it moves to active-trades.js);
  - rename the groups to "MIA ideas · triggered (paper)";
  - fixed sort by `entry_at` ascending;
  - stop the chart teardown on refresh;
  - History toggle;
  - remove `refreshQuotes`.
- `option-alerts.js`: personal panels keyed by `position_id`, no auto-open, linger-then-remove.
- `dashboard.css`: compact table styles and the 1366 layout.

**Tests:**

- Orchestrator `test_explain_dashboard.py`-style static checks: script served; no `place_order`; no Telegram call.
- A Playwright check at 1366×768 in `evidence/testing/…`:
  - the Active table is above the fold;
  - no row moves between two polls with changed LTP;
  - an opened `<details>` stays open after a poll;
  - 0 personal rows appear in the queue.

**Acceptance:** the user can see their open trades, SL and verdict without scrolling, and a refresh moves nothing.

### Batch 3 — Athena client

**Files:**

- `components/personal/ActiveTradesPanel.jsx` (**new**) and its `.module.css`.
- `lib/active-trades.js` (**new**): `/monitor` fetch, row view helpers, stable sort.
- `components/SignalHeatmapDashboard.jsx`: mount the panel at the top.
- `components/personal/PersonalTrades.jsx`: Open = `status=open`, with a correct header count.
- `lib/personal-trades.js`: `getPersonalPositions({status})`; prefer the server verdict.
- `lib/journal-view.js` and `ManualTradeJournal.jsx`: closed rows collapse into a count.

**Tests:**

- Vitest for `lib/active-trades.js`: stable order, key reuse, linger, server verdict preferred.
- Vitest for `journal-view`: closed rows collapsed.
- The existing personal-trades tests are updated.

**Acceptance:**

- The Athena Dashboard top shows the same rows as the Orchestrator Active table.
- Personal trades shows open positions only, with closed trades in the history table.
- Today's trades shows "N closed" collapsed.

---

## 7. Decisions needed from the user (record on BOARD under T-229 before Batch 1)

- **D1:** Lapse rules and default values in §2.6, in particular the 30 min actionable window after an activation and
  the stock-idea lapse of 1 session.
- **D2:** Auto-link window before approval (30 min proposed). Also: should a position bought on an idea the user
  never approved auto-link? The proposal is **no**: show a hint and let the user click "I took this".
- **D3:** Should closed rows linger for 60 s or disappear immediately?
- **D4:** Should the ≈249 pre-today pending rows be marked LAPSED by migration? Recommended.
- **D5:** Is the "Approved — waiting" flow needed for stock ideas in phase 1, or for F&O only? Recommendation: F&O
  first. Stock ideas keep the existing Tracker equity hand-off.

## 8. Out of scope / follow-ups

- The live LTP cadence is the Tracker poll, 60 s in session. Faster LTP would need Athena's tick stream; that is a
  separate ticket.
- Telegram stays OFF. When forwarding is enabled later, only queue items and ENTERED-row alerts should be eligible.
- Insight is untouched.
