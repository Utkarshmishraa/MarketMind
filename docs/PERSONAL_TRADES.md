# Personal trades (source `PERSONAL`)

User request, 5 Oct 2026: *"I have an active position in the market; it should automatically be added to the list to
track and alert me. I want proper information on all trades open or closed in my account to analyse later. Load my
position details, analyse them, track automatically, and suggest target and stoploss. Mark them as personal trades."*

Personal trades are the user's **own broker positions**. MIA records them as evidence and shows its **rule levels**
next to them as decision support. MIA never places, modifies or cancels an order, never approves anything, and
MIA stays in SHADOW mode. Telegram forwarding stays off: events wait in the Orchestrator approval inbox.

```
Kite ──GET /portfolio/positions, /instruments, /user/profile──► Athena :8000
Athena  ◄──GET /broker/kite/positions── Trade Tracker :8002 (poller, market hours only)
Tracker ──POST /api/orchestrator/levels──► Orchestrator :8001 (MIA rule levels, existing engines/config)
Tracker ──POST /api/orchestrator/inbox/personal-events──► Orchestrator approval inbox (category PERSONAL_TRADE)
```

## Safety notes

- Read-only broker access. Athena only calls Kite `GET` endpoints. The Tracker reaches Athena and the Orchestrator
  on local hosts only (`localhost`, `127.0.0.1`, `::1`). Any other host is refused.
- Raw account or portfolio bodies are never logged or stored. Positions are normalised to the fields below. Fills
  are stored in Athena's existing `broker_fills` table, keyed by a SHA-256 of the Kite user id.
- Unknown numbers are `null` (T-154), never 0. Kite sends `average_price: 0` when it doesn't know the basis, so
  Athena reports that as `null`.
- Fail-safe tracking. If a position read fails or is incomplete, MIA closes nothing and emits no event. If the
  levels are UNAVAILABLE, no level events are raised. The Tracker asks for levels again after
  `PERSONAL_LEVELS_RETRY_SECONDS`.
- **Not part of MIA's risk-day state.** Personal positions are stored in their own Tracker tables
  (`personal_positions`, `personal_events`). `GET /api/tracker/risk-day` reads only `tracked_setups`, so personal
  trades never count towards MIA's trade count, consecutive losses or daily loss. Nothing in MIA's risk engine
  reads broker positions. The `daily_loss_remaining` check in the levels response is therefore always UNAVAILABLE.
- Every levels response carries `"label": "MIA rule levels — decision support, not advice"`. Every event message
  starts with "Your position (personal trade) — MIA rule levels, decision support only, no orders placed".
- POST endpoints sit behind the existing cross-site guard (`market_observability.web_guard`). A browser request
  from a foreign origin, or one marked `Sec-Fetch-Site: cross-site`, gets 403.

## Limits

- Kite's API returns **only today's** orders and trades. Older history comes from two sources: the local daily
  capture (`trade_journal`, running since it was installed) and a **Zerodha Console tradebook CSV import**.
- Kite positions carry no opening time. `opened_at` is when the Tracker first saw the position
  (`opened_at_basis: FIRST_SEEN_BY_TRACKER`). A carried overnight position has `opened_at: null` and
  `opened_at_basis: CARRIED_FROM_EARLIER_SESSION`. In that case the Orchestrator uses the current underlying quote
  for the entry implied volatility and says so in `notes`.
- Fill pairs in the history endpoint are same-day FIFO (`same-day-fifo-v1`). Overnight positions are not
  reconstructed; they appear as `unmatched_quantity`.
- The exit price of a closed personal trade is Kite's day-average exit (`KITE_DAY_AVERAGE_EXIT`) when the net
  row is still there. Otherwise it is the last polled LTP (`LAST_POLLED_LTP`), which is approximate.
- Net P&L uses `config/costs.yaml` through `replay_lab.outcomes.costs_for`. That file covers **bought options
  only**. Other kinds report gross P&L, `net_pnl: null` and a reason.
- Short options get no rule levels: MIA's option rules cover bought options only. They are still tracked
  (`PERSONAL_OPENED` / `PERSONAL_CLOSED`).
- The tradebook import needs an account to attach fills to. That account comes from the Kite profile when the
  session is valid, or else from the single account already in `broker_fills`. Otherwise the import returns 503.
  MIA never guesses the account.

## Athena (:8000)

### `GET /broker/kite/positions`

Response 200:

```json
{
  "status": "AVAILABLE", "source": "KITE", "personal": true, "as_of": "2026-10-05T04:30:00+00:00",
  "open": [Position], "net": [Position], "day": [Position],
  "limitations": ["..."]
}
```

`open` is `net` filtered to `quantity != 0`. Net rows with quantity 0 are positions closed today.

`Position` fields:

```json
{
  "tradingsymbol": "APLAPOLLO26OCT2140PE", "exchange": "NFO", "instrument_token": 12345, "product": "NRML",
  "quantity": 700, "overnight_quantity": 0, "buy_quantity": 700, "sell_quantity": 0,
  "average_price": 51.0, "buy_price": 51.0, "sell_price": null, "last_price": 52.0,
  "pnl": 700.0, "unrealised": 700.0, "realised": 0.0, "multiplier": 1.0,
  "kind": "OPTION", "underlying": "APLAPOLLO", "expiry": "2026-10-27", "strike": 2140.0, "option_type": "PE",
  "lot_size": 350, "lots": 2, "side": "BUY", "instrument_resolved": true
}
```

- `kind` is one of `OPTION | FUTURE | EQUITY | null`. It is derived from the Kite instrument dump
  (`/instruments/{exchange}`, cached per IST day). When the instrument can't be resolved, kind, underlying and
  option type come from the symbol pattern, and expiry, strike and lot size are `null`.
- `lots` is `null` unless the quantity is a whole number of lots.

Errors:

| Status | When |
|---|---|
| 503 `"Kite session not valid on this machine today (T-207)"` | Kite returned 403 |
| 503 `"Kite is not configured on this machine"` | No key or token configured |
| 503 `"Broker positions unavailable (...)"` | Network error, non-200 or non-success response |

### `GET /broker/kite/trades/history?from=YYYY-MM-DD&to=YYYY-MM-DD`

Response 200:

```json
{
  "status": "AVAILABLE", "source": "PERSONAL", "from": "2026-10-01", "to": "2026-10-05",
  "methodology_version": "same-day-fifo-v1",
  "fills": [{"trade_id": "T1", "order_id": "O1", "symbol": "X", "exchange": "NFO", "product": "MIS", "side": "BUY",
             "quantity": 500, "price": 30.0, "at": "2026-10-01T04:30:00+00:00", "source": "CONSOLE_CSV"}],
  "pairs": [{"symbol": "X", "quantity": 500, "entry_at": "...", "exit_at": "...", "gross_pnl": 3250.0, "costs": null,
             "entry_trade_id": "T1", "exit_trade_id": "T2", "session_date": "2026-10-01"}],
  "sessions": ["2026-10-01"], "unmatched_quantity": 0, "gross_pnl": 3250.0, "limitations": ["..."]
}
```

Fills captured from Kite have no `source` key. Imported fills have `"source": "CONSOLE_CSV"` and an empty
`product`.

Errors:

- 422 when `to < from` or the range is longer than `PERSONAL_HISTORY_MAX_DAYS`.
- 503 when no account can be resolved.

### `POST /broker/kite/tradebook/import` (multipart field `file`)

The input is a Zerodha Console tradebook CSV with these required columns: `symbol, trade_date, exchange, trade_type,
quantity, price, trade_id, order_id, order_execution_time`. Extra columns such as isin, segment, series and auction
are ignored.

- Each row is validated: buy or sell, a positive whole quantity, a positive price, a time with no future
  timestamp, and `trade_date` equal to the IST date of `order_execution_time`.
- Bad rows are reported and skipped, never guessed.
- Rows are deduplicated by `trade_id` per account, across sessions, and stored in `broker_fills`.

Response 200:

```json
{"status": "IMPORTED", "rows": 3, "inserted": 2, "duplicates": 0, "rejected": 1,
 "errors": ["row 4: quantity must be a positive whole number"], "sessions": ["2026-10-01"],
 "from": "2026-10-01", "to": "2026-10-01"}
```

Errors:

| Status | When |
|---|---|
| 422 | Not a tradebook, no valid rows, too large or too many rows |
| 503 | No account |
| 403 | Cross-site request |

## Orchestrator (:8001)

### `POST /api/orchestrator/levels`

Request:

```json
{
  "kind": "OPTION", "tradingsymbol": "APLAPOLLO26OCT2140PE", "underlying": "APLAPOLLO", "side": "BUY",
  "expiry": "2026-10-27", "strike": 2140, "option_type": "PE", "instrument_token": 12345,
  "entry_price": 51.0, "quantity": 700, "lot_size": 350, "opened_at": "2026-10-01T10:50:00+05:30",
  "trail_state": {"peak": 61.0, "stop": 42.0, "trail_level": null, "notices": 0, "targets_hit": 1}
}
```

- `trail_state` is optional and applies to options only. It is the `trailing.state` from the previous answer
  with the new `peak`.
- For EQUITY, `tradingsymbol` can stand in for `underlying`, and `lot_size` defaults to 1.

Response 200 (always 200; check `status`):

```json
{
  "label": "MIA rule levels — decision support, not advice",
  "status": "AVAILABLE",
  "kind": "OPTION", "side": "BUY", "tradingsymbol": "APLAPOLLO26OCT2140PE", "underlying": "APLAPOLLO",
  "entry_price": 51.0, "quantity": 700, "lot_size": 350,
  "stop": 42.0, "targets": [57.0, 62.0, 67.0], "underlying_invalidation": 2179.7,
  "trailing": {"mode": "apply", "step_r": 0.5, "lock_r": 0.75, "max_notices": 3, "tick": 0.05,
               "initial_stop": 42.0, "trailing_stop": 42.0, "moved": false,
               "state": {"peak": null, "stop": 42.0, "trail_level": null, "notices": 0, "targets_hit": 0}},
  "method": "staged.staged_levels: ...", "config_version": "<ideas.yaml hash>", "risk_config_version": "<risk.yaml hash>",
  "inputs": {"atr": 45.0, "atr_session": "2026-09-30", "spot": 2159.9, "spot_source": "UNDERLYING_1M_CLOSE_AT_ENTRY",
             "implied_vol": 0.31},
  "risk": {"rupees_to_stop": 6300.0, "rupees_to_stop_per_lot": 3150.0, "lots": 2.0,
           "per_trade_limit": 1500, "within_limit": false, "daily_limit": 2500, "within_daily_limit": false,
           "reward_risk_t1": 0.67, "min_reward_risk": 1.5,
           "checks": [{"name": "risk_reward", "status": "FAIL", "...": "..."},
                      {"name": "per_trade_risk", "status": "FAIL", "...": "..."},
                      {"name": "daily_loss_remaining", "status": "UNAVAILABLE", "...": "..."}],
           "config": {"file": "config/risk.yaml", "version": "..."}, "note": "..."},
  "reasons": [], "notes": [], "as_of": "..."
}
```

The numbers above are illustrative. The real values come from the engines and config.

Methods (no new numbers):

- **OPTION** (BUY only) uses `staged.staged_levels`. The `ideas.yaml` `staged.target_atr` and `stop_atr` moves of
  the underlying are priced with the entry implied volatility, with a floor at `min_risk_pct`.
- **ATR** comes from the last completed daily context before the entry session (`equity.daily_contexts` over the
  idea store's daily bars, refreshed from Kite the way `IdeasService.refresh_daily` does).
- **Spot at entry** is the underlying's 1-minute close at `opened_at`. If that isn't available, the current
  quote is used and noted.
- **Trailing** (options) applies `exits.trailing` through `lifecycle.manage_exits` at the supplied peak.
- **EQUITY / FUTURE** use `equity.flash_levels` (`equity.flash`). For futures the rule runs on the futures price
  with the underlying's ATR. Trailing is `not_applicable`.
- **Risk** uses the idea gate's `risk_reward`, `per_trade_risk` and `daily_loss_remaining` checks on the whole
  position (`lots = quantity / lot_size`). `daily_loss_remaining` is always UNAVAILABLE because personal trades
  are not in the risk-day state.

When an input is missing, the response has `status: UNAVAILABLE`, `stop: null`, `targets: []` and `reasons`. That
covers bad or missing fields, a short option, no ATR, no spot, an implied volatility that can't be solved,
unordered levels, and Kite being down.

### `POST /api/orchestrator/inbox/personal-events`

This endpoint is for Tracker use only.

- It accepts only `category: "PERSONAL_TRADE"` with `source: "PERSONAL"`. Anything else gets 422.
- Items are filed as category `PERSONAL_TRADE`, status `ALERT_ONLY` (T-229, 5 Oct 2026; was `PENDING_APPROVAL`).
  They appear in the alerts feed and in the position's alert log. They are never pending, never counted as pending
  and cannot be approved. The T-218 card fields (`contract`, `avg_price`, `levels`) stay in the payload. A migration
  moved the earlier pending personal rows to `ALERT_ONLY` with the note `T-229: personal event, not approvable`.
- It is idempotent on `event_id`. The same `event_id` with different content gets 409.

### T-229 monitoring endpoints (Orchestrator)

Design: `docs/designs/T-229-monitoring-focus.md`. Timings come from `mia/config/ideas.yaml` `monitoring:`. They are
bookkeeping and touch no broker.

- `GET /api/orchestrator/monitor?mode=live[&segment=FNO|STOCK]` returns `{as_of, version, active, active_reason,
  waiting, queue{items, blocked, held, counts}, alerts, closed_today, catalogue, counts, config}`.
  - `active` lists the OPEN Tracker positions, ordered by entry time (carried positions first). Each row carries
    `verdict`, `contract_state` and its link to an approved idea. An unapproved idea on the same contract appears
    only as a `hint`.
  - When the Tracker is down, `active` is `null` with `active_reason`. It is never an empty list.
  - `version` changes only when the drawn data changes.
- `GET /api/orchestrator/inbox?view=queue` returns the actionable pending ideas, oldest first.
- Pending ideas lapse automatically (`LAPSED`, `decision_note 'lapsed: <reason>'`). Approving an item that has passed
  its window returns 409 and lapses it.
- Approving an F&O entry idea creates a `WAITING_ENTRY` link. An OPEN BUY position on the exact Kite tradingsymbol,
  in the same session and opened no earlier than `approval − link.window_before_approval_minutes`, auto-links when
  the match is unique (`ENTERED`, basis `AUTO_SYMBOL`). It moves to `CLOSED` when the position closes.
- `POST /api/orchestrator/links/{link_id}/enter` with `{position_id}` records "I took this". `.../skip` and
  `.../unlink` are the other actions. An unlinked position never auto-links to that idea again. These endpoints are
  covered by the cross-site guard.

The existing `/api/orchestrator/inbox/events` is not used: it hardcodes category `TRADE` and the Telegram
message formatter.

## Trade Tracker (:8002)

The poller runs every `PERSONAL_TRADES_POLL_SECONDS`, and only during the NSE session. The session comes from
`config/market_calendar.json` and the `PERSONAL_SESSION_OPEN_IST` / `PERSONAL_SESSION_CLOSE_IST` times. If the
calendar year is unverified, the market is treated as closed.

Each poll does the following:

1. Reads Athena positions.
2. Upserts each open position as PERSONAL. Its id is `sha256(PERSONAL|exchange|tradingsymbol|product|first-seen
   IST date)[:16]`; a re-open on the same day adds `#2`, `#3` and so on to the date.
3. Asks for levels once per new position. It asks again when the average price or quantity changes, when
   levels were UNAVAILABLE (after the retry wait), and when the premium peak passes `trail_level + step_r × R`.
4. Checks `last_price` against the levels.
5. Delivers undelivered events to the inbox. Events are deduplicated by
   `event_id = sha256(position|type|discriminator)[:24]`.

### Events

| Type | When | Raised |
|---|---|---|
| `PERSONAL_OPENED` | A new open position appears | Once per position |
| `STOP_NEAR` | Distance to the current stop ≤ `PERSONAL_STOP_NEAR_PCT_OF_RISK` % of the initial risk (entry − initial stop) | Once per stop value |
| `STOP_HIT` | LTP at or through the current stop | Once |
| `TARGET_n_HIT` | LTP at or through target n | Once each |
| `TRAIL_MOVED` | The Orchestrator's trailing rule raised the stop (bought options, `exits.trailing.mode: apply`) | Once per new stop |
| `PERSONAL_CLOSED` | A successful read no longer lists the position (quantity 0 or gone), or its side flipped | Once |
| `LIMIT_STOP_ADVISED` | The rule stop risks more than the per-trade limit; advises the stop that keeps the loss inside it (T-226) | Once per position; again only when averaging / a partial fill moves that stop by ≥ `PERSONAL_LIMIT_READVISE_PCT_OF_RISK` % of limit ÷ quantity |
| `LIMIT_LOSS_EXIT` | LTP reached the limit stop | Once per advice |

Event payload (posted to the inbox):

```json
{"event_id": "…24 hex…", "category": "PERSONAL_TRADE", "source": "PERSONAL", "mode": "PERSONAL",
 "event_type": "STOP_NEAR", "position_id": "…16 hex…", "tradingsymbol": "APLAPOLLO26OCT2140PE", "exchange": "NFO",
 "underlying": "APLAPOLLO", "kind": "OPTION", "side": "BUY", "quantity": 700, "price": 44.0,
 "event_timestamp": "2026-10-05T04:31:00+00:00",
 "levels": {"stop": 42.0, "targets": [57.0, 62.0, 67.0], "underlying_invalidation": 2179.7, "method": "...",
            "label": "MIA rule levels — decision support, not advice", "config_version": "..."},
 "current_stop": 42.0,
 "message": "Your position (personal trade) — MIA rule levels, decision support only, no orders placed. APLAPOLLO26OCT2140PE at 44.0 is near the MIA rule stop 42.0 (within 25% of the initial risk)."}
```

### `GET /api/tracker/personal/positions`

Returns open positions plus those closed today (IST):

```json
{"as_of": "...", "source": "PERSONAL", "label": "Your positions (personal trades) — ...",
 "sync": {"last_sync_at": "...", "last_sync_status": "OK|DEGRADED", "last_error": null, "market": "OPEN",
          "open_positions": 1, "opened": 0, "closed": 0},
 "items": [{"id": "…", "source": "PERSONAL", "tradingsymbol": "…", "exchange": "NFO", "instrument_token": 12345,
            "kind": "OPTION", "underlying": "APLAPOLLO", "expiry": "2026-10-27", "strike": 2140.0, "option_type": "PE",
            "product": "NRML", "side": "BUY", "quantity": 700, "lots": 2, "lot_size": 350, "avg_price": 51.0,
            "ltp": 52.0, "pnl": 700.0, "pnl_pct": 1.96, "opened_at": "…", "opened_at_basis": "FIRST_SEEN_BY_TRACKER",
            "status": "OPEN", "closed_at": null, "exit_price": null,
            "levels": {"status": "AVAILABLE", "stop": 42.0, "targets": [57.0, 62.0, 67.0], "trailing_stop": null,
                       "current_stop": 42.0, "underlying_invalidation": 2179.7, "method": "…",
                       "label": "MIA rule levels — decision support, not advice", "config_version": "…", "reasons": []},
            "risk": {"rupees_to_stop": 6300.0, "per_trade_limit": 1500, "within_limit": false, "reward_risk_t1": 0.67},
            "events": [{"type": "PERSONAL_OPENED", "at": "…", "price": 52.0, "message": "Your position (personal trade) — …"}]}]}
```

`trailing_stop` is non-null only after the stop has moved away from the initial rule stop.

T-229 additions:

- `?status=open|closed|all` filters the list. The default `all` keeps the earlier behaviour, and `?open_only=true`
  is the same as `status=open`.
- Each item also carries `first_seen` and `verdict: {action, tone, stop, headline}` (HOLD / TIGHTEN / BOOK / EXIT).
  The verdict is `null` for closed positions and when LTP, entry or stop is unknown.
- `trade_tracker.personal_trades.verdict_for` computes the verdict. It ports Athena's `positionAdvice`, and
  `trade_tracker/tests/test_position_verdict.py` checks parity.

### `GET /api/tracker/personal/trades?from=YYYY-MM-DD&to=YYYY-MM-DD`

Returns closed personal trades whose IST close date is in the range:

```json
{"from": "…", "to": "…", "source": "PERSONAL", "costs_config_version": "…", "limitations": ["…"],
 "items": [{"id": "…", "source": "PERSONAL", "tradingsymbol": "…", "kind": "OPTION", "underlying": "…", "side": "BUY",
            "product": "NRML", "entry_at": "…", "entry_at_basis": "FIRST_SEEN_BY_TRACKER", "entry_price": 51.0,
            "exit_at": "…", "exit_price": 60.0, "exit_price_basis": "KITE_DAY_AVERAGE_EXIT", "quantity": 700,
            "lot_size": 350, "gross_pnl": 6300.0, "costs": {"total": 123.45, "...": "costs_for breakdown"},
            "net_pnl": 6176.55, "net_pnl_reason": null, "broker_realised": 6300.0, "r_multiple": 1.0,
            "hold_minutes": 30.0, "outcome": "T1_BEFORE_STOP",
            "levels_at_entry": {"stop": 42.0, "targets": [60.0, 65.0, 72.0], "...": "..."},
            "events": ["PERSONAL_OPENED", "TARGET_1_HIT", "TRAIL_MOVED", "PERSONAL_CLOSED"]}]}
```

`outcome` is one of:

- `T1_BEFORE_STOP`: the first of TARGET_1_HIT and STOP_HIT was the target.
- `STOP_FIRST`: the first of the two was the stop.
- `NEITHER`: levels were known but neither event happened.
- `NO_LEVELS`: no levels were available at entry.

### `POST /api/tracker/personal/sync`

Forces one read now, even outside market hours, and returns the `sync` state. The cross-site guard applies, and
calls closer together than `PERSONAL_SYNC_MIN_SECONDS` get 429.

## Configuration (environment; defaults in brackets)

| Variable | Service | Meaning |
|---|---|---|
| `PERSONAL_TRADES_ENABLED` [true] | Tracker | Turns the poller on or off |
| `PERSONAL_TRADES_POLL_SECONDS` [60] | Tracker | Poll interval |
| `ATHENA_API_BASE_URL` [http://127.0.0.1:8000] | Tracker | Athena base URL (local only) |
| `ORCHESTRATOR_API_BASE_URL` [http://127.0.0.1:8001] | Tracker | Orchestrator base URL (local only) |
| `PERSONAL_TRADES_INBOX_PATH` [/api/orchestrator/inbox/personal-events] | Tracker | Inbox path; empty means no delivery |
| `PERSONAL_STOP_NEAR_PCT_OF_RISK` [25] | Tracker | STOP_NEAR threshold, as % of the initial risk |
| `PERSONAL_LIMIT_READVISE_PCT_OF_RISK` [25] | Tracker | Re-advise LIMIT_STOP_ADVISED only when the limit stop moves by at least this % of limit ÷ quantity |
| `PERSONAL_LEVELS_RETRY_SECONDS` [300] | Tracker | Wait before asking again after UNAVAILABLE levels |
| `PERSONAL_SYNC_MIN_SECONDS` [10] | Tracker | Minimum gap between manual syncs |
| `PERSONAL_TRADES_HTTP_TIMEOUT_SECONDS` [10] | Tracker | Upstream HTTP timeout |
| `PERSONAL_SESSION_OPEN_IST` [09:15] | Tracker | Session window start |
| `PERSONAL_SESSION_CLOSE_IST` [15:30] | Tracker | Session window end |
| `MARKET_CALENDAR_PATH` [mia/config/market_calendar.json] | Tracker | Market calendar file |
| `KITE_API_BASE_URL` [https://api.kite.trade] | Athena | Kite base URL |
| `BROKER_POSITIONS_TIMEOUT_SECONDS` [8] | Athena | Kite request timeout |
| `PERSONAL_HISTORY_MAX_DAYS` [400] | Athena | Longest history range |
| `TRADEBOOK_IMPORT_MAX_BYTES` [5 MB] | Athena | Largest import file |
| `TRADEBOOK_IMPORT_MAX_ROWS` [50000] | Athena | Most rows per import |
