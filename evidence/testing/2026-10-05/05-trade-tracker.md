# 05 — Trade Tracker (:8002) — test committee agent 5 (T-097)

- Date: Mon 5 Oct 2026, ~06:30–06:50 IST (pre-open; live SHADOW session 09:15)
- Checkout: `D:\Projects\MarketMind\mia` @ `2ffc434`; live Tracker `/version` reports commit `2ffc434`
  (`known-good-2026-10-05-90-g2ffc434`), started 06:22:50 IST, systemd `NRestarts=0`, bound `127.0.0.1:8002`.
- Mode: read-only. Only GET requests to the live Tracker. No restart, no sync, no manual trade created, no code edits.
  Lifecycle probes ran against a temporary SQLite DB with SIMULATED data (scratchpad script `probe5.py`), not the live DB.
- Automated suite (WSL):
  `cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m pytest trade_tracker/tests orchestrator/tests -q -p no:cacheprovider -k "tracker or personal or manual"`
  → **53 passed, 412 deselected, 0 failed** (17.1 s).
  The `-k` filter misses several tracker suites, so these were also run:
  `test_stock_tracking.py test_entry_handoff.py test_paper_trades_proxy.py test_review_regressions.py` → **25 passed, 0 failed**.
  Total: **78 passed / 0 failed**.

## Results

| ID | Check | Expected | Observed | PASS/FAIL/BLOCKED | Evidence |
|---|---|---|---|---|---|
| TT-01 | Option lifecycle: target 1 / target 2 / stop / invalidation | Correct terminal state per level, persisted | TARGET_1_HIT, TARGET_2_HIT, STOP_HIT, INVALIDATED all hit and persisted; duplicate quote returns the same event | PASS | `test_tracker_lifecycle.py::test_persisted_lifecycle_and_duplicate_event[4 cases]`; probe: PE invalidation → INVALIDATED; premium==stop → STOP_HIT |
| TT-02 | Option time exit | EXPIRED at contract expiry without a fabricated quote | EXPIRED emitted with `price_available: false`, no quote fetched | PASS (contract expiry only, see F-05-3) | `test_autonomous_tracker.py::test_monitor_expires_without_fabricating_quote`; probe at `setup.expiry` → EXPIRED |
| TT-03 | Stock-option lifecycle (CE + PE) | Same machine for stock underlyings, exact contract identity in message | TARGET_2_HIT for RELIANCE CE/PE; wrong underlying rejected | PASS | `test_stock_tracking.py` (3 tests) |
| TT-04 | Equity (cash) lifecycle BUY/SELL target/stop | STOP_HIT / TARGET_HIT, terminal states sticky | BUY 95→STOP_HIT, 110→TARGET_HIT, 100→ACTIVE; SELL 105→STOP_HIT, 90→TARGET_HIT; STOP_HIT stays sticky | PASS (probe only, no unit test — F-05-2) | probe5.py output |
| TT-05 | Equity time exit | Intraday idea closes at end of session/horizon | No time exit: `equity_transition` only knows TARGET/STOP; `CLOSED` is never set by any code path | FAIL | `trade_tracker/lifecycle.py:6-24`, `storage.py:97-165` (F-05-3) |
| TT-06 | Stale-quote guard (options) | Age >60 s, future-dated, quality≠VALID, SIMULATED quote on ALERT setup → DATA_DEGRADED; never a target/stop | All four → DATA_DEGRADED even with premium 150 (above T2); naive timestamp rejected | PASS | probe5.py; `lifecycle.py:26-50`; `test_stock_tracking.py::test_target_one_memory_survives_degradation_and_restart` |
| TT-07 | Stale-quote guard (equity) | Same guard | Guard lives only in Orchestrator `/equity-quote` (rejects >60 s, quality≠VALID). Tracker trusts `quality: VALID` and has no age check of its own | PASS WITH NOTE | `orchestrator/tracker_quotes.py:12-33`, `monitor.py:7-31` (F-05-4) |
| TT-08 | Outage → DATA_DEGRADED → recovery | Degraded on 503, recovers after restart; T1 memory kept | DATA_DEGRADED then TARGET_2_HIT after restart; T1 memory kept through degradation | PASS | `test_autonomous_tracker.py::test_monitor_targets_and_restores_after_outage` |
| TT-09 | Outbox delivery | Changed states queued once, delivered to Orchestrator inbox (not Telegram), removed after `accepted` | One outbox row per change; marked delivered after accept; delivery URL defaults to `:8001/api/orchestrator/inbox/events` | PASS (see F-05-5) | `test_lifecycle_notification_flow.py`, `test_approval_inbox_flow.py`, `api.py:25-38` |
| TT-10 | Restart persistence | Setups, state, T1 memory and outbox survive a new repository on the same DB | Verified for option, stock-option and equity (probe: TARGET_HIT + 1 outbox row after reopen) | PASS (code + tests; no live restart by rule) | `test_tracker_lifecycle.py`, `test_stock_tracking.py`, probe5.py |
| TT-11 | Immutable setup / contract identity | Changed setup or mismatched quote refused | `ValueError immutable` / `match` | PASS | `test_tracker_lifecycle.py::test_contract_identity_and_original_setup_cannot_change` |
| TT-12 | `GET /api/tracker/risk-day` live | 200, full schema, IST date, bad date 422 | 200 for today and 2026-10-02 (all zeros, `source: TRACKER`); `date=bad` → 422 | PASS | live GET |
| TT-13 | Risk-day fail-closed in Orchestrator | Missing / invalid tracker state blocks | 7 tests pass (₹2,500 daily limit, unknown P&L counts as loss) | PASS | `test_daily_risk_state.py` |
| TT-14 | Manual trades API (GET only) | 200, `source: MANUAL`, `evidence_only: true`, excluded from risk-day | 200, `evidence_only: true`, 0 items today; exclusion from paper trades and risk-day covered by test | PASS | live GET; `test_manual_trades.py` (7 tests incl. cross-site refusal) |
| TT-15 | Personal positions: real open position visible | 200, position listed, label says decision support, no order capability | 200; 1 OPEN NIFTY 22400 CE (BUY, NRML, 1 lot); label "MIA rule levels — decision support, not advice"; page label "…decision support only, no orders placed"; no account identifier keys in body | PASS | live GET (symbol/levels only printed) |
| TT-16 | Personal positions: levels and risk numbers present | stop, targets, rupees-to-stop, per-trade limit | **levels UNAVAILABLE**: "underlying spot at entry unavailable (needed for the entry implied volatility)"; all risk fields `null`. Sync `last_error`: Athena positions 503 (Kite returned 502) — Kite session not logged in yet at 06:30 | FAIL (pre-login; recheck after Kite login) | live GET (F-05-1) |
| TT-17 | Personal trades (closed) GET | 200, limitations listed, from>to → 422, missing params → 422 | 200, 0 closed trades 28 Sep–5 Oct, 3 limitations, costs config version present; 422 on both bad inputs | PASS | live GET |
| TT-18 | Personal trades excluded from MIA risk-day | trades_taken unaffected by the personal position | Live: personal position OPEN, risk-day `trades_taken: 0`; unit tests assert exclusion | PASS | live GET; `test_personal_trades.py:101`, `test_personal_levels.py:56` |
| TT-19 | No order capability | Zero `place_order/modify_order/cancel_order` in tracker; no order routes | grep: zero hits in `trade_tracker/`; OpenAPI mutating routes are evidence/monitoring only (manual-trades POST/PATCH, personal sync, `/api/trades`, `/api/equity-ideas`, observations, `/api/tracker/trades`) | PASS | grep + live `/openapi.json` |
| TT-20 | Personal fail-safe | Failed read never closes or emits; non-local upstream refused | Pass | PASS | `test_personal_trades.py::test_failed_read_never_closes_or_emits`, `test_non_local_upstream_refused` |
| TT-21 | Live active setups | Consistent with SHADOW pre-open | `/api/trades/active` 0, `/api/equity-ideas/active` 0 | PASS | live GET |

Counts: **21 checks — 18 PASS (2 with notes), 2 FAIL, 0 BLOCKED**. Tests: 78 passed, 0 failed.

## Findings

### P0 (blocks Monday)
None. Fail-closed behaviour is correct in every degraded case that was tested.

### P1 (fix this week; some need checking at the open today)

- **F-05-1 — The personal position shows no levels and no risk numbers (TT-16).** The user's open NIFTY 22400 CE shows
  `levels.status = UNAVAILABLE` and all `risk` fields are `null`. Reason: "underlying spot at entry unavailable".
  The sync also failed: Athena `/broker/kite/positions` returned 503 because Kite returned 502. That is expected
  before the daily Kite login. `orchestrator/ideas/levels.py:264` falls back to the current underlying quote, and the
  Tracker retries levels every `PERSONAL_LEVELS_RETRY_SECONDS` (300 s; `personal_trades.py:309`), so this should clear
  after login. **Pre-open condition:** after Kite login, and again at about 09:20, `GET /api/tracker/personal/positions`
  must show `levels.status != UNAVAILABLE` with a stop, targets and `risk.rupees_to_stop`. If the position was opened on
  an earlier day, the fallback uses today's spot instead of spot at entry. The levels are then approximate and should
  say so in `reasons`. Suspected files: `orchestrator/ideas/levels.py:157-270`, `trade_tracker/personal_trades.py:300-320`.
- **F-05-2 — The equity (cash) lifecycle has no tests.** No test covers `equity_transition`, `poll_equity_once`,
  `observe_equity`, `equity_monitoring_state` or `POST /api/equity-ideas`. A SIMULATED probe today showed correct
  behaviour, but a regression would go unnoticed. Add a test module like `test_autonomous_tracker.py` for equity.
- **F-05-3 — Time exits are missing.** (a) Equity ideas have no time or horizon exit. `CLOSED` is in the terminal set,
  but no code sets it, so an intraday equity idea stays ACTIVE, and keeps being polled, until a target or stop prints,
  possibly days later. (b) Option setups only reach `EXPIRED` at `setup.expiry` (the contract expiry from
  `trade_setup`). The Tracker has no intraday session-end exit. Whether intraday SHADOW/PAPER setups should close at
  15:15–15:30 IST is a strategy decision for the Orchestrator. Log it for the owner; do not tune it silently.
  Suspected files: `trade_tracker/lifecycle.py`, `trade_tracker/monitor.py`, `orchestrator/handoff.py`.
- **F-05-6 — The test filter in the committee command misses tracker suites.** `-k "tracker or personal or manual"`
  does not select `test_stock_tracking.py`, `test_entry_handoff.py`, `test_paper_trades_proxy.py` or
  `test_review_regressions.py`, which were run separately here (25 passed). Update the command in
  `docs/TESTING_COMMITTEE.md` and any gate script that uses it.

### P2 (later)

- **F-05-4 — The equity monitor compares the wrong time.** `observe_equity` stores the poll time `now` as
  `last_observed_at` (`storage.py:142`). `poll_equity_once` then compares the next quote's `observed_at` with that poll
  time (`monitor.py:27`). A quote observed between the previous quote and the previous poll is dropped. The Tracker also
  has no staleness check of its own and relies on Orchestrator `/equity-quote`. The option path stores
  `quote.observed_at`, which is correct. Store `observed_at` and add a local age check of 60 s or less.
- **F-05-5 — One stuck event can block outbox delivery.** `deliver_events` stops the loop on any HTTP error
  (`api.py:35-36`), and `pending_notifications` returns the oldest 20 events. A permanently rejected event, such as a 409
  conflict or a 422, stays first in the queue and blocks every later lifecycle event. Today's payloads are deterministic,
  so a conflict is unlikely, but an attempt count and dead-letter state would make this safe. A non-`accepted` 200
  (`skipped`) is also never marked and is retried forever.
- **F-05-7 — Loopback write routes can bypass Orchestrator approval.** `POST /api/trades`, `/api/equity-ideas` and
  `/api/trades/{id}/observations` accept setups and observations from any local caller. The cross-site guard and the
  127.0.0.1 binding are the only protection. A local process could inject a `mode: LIVE` observation and produce
  TARGET/STOP events in the inbox. These still need approval and forwarding is OFF. Consider a shared-secret header
  from the Orchestrator (for area 10).
- **F-05-8 — `risk_day` counts option setups only.** Equity ideas are not counted, although the docstring calls it
  "account-wide". This may be intended because the limits are F&O premium limits. Record the decision in the tracker.
- **F-05-9 — Shutdown cleanup is incomplete.** `lifespan` cancels the personal worker but never awaits it
  (`api.py:62-70`). This is harmless but can log "Task was destroyed but it is pending" on stop.

## Pre-open conditions from this area
1. Kite login, then confirm `GET :8002/api/tracker/personal/positions` → `sync.last_sync_status` OK, and the open
   position shows a stop, targets and `risk.rupees_to_stop` (F-05-1).
2. `GET :8002/api/tracker/risk-day` → 200, `trades_taken` 0 at the open. The personal position must not be counted.
