# Alert pipeline map and one-alert-model proposal (T-911), 17 Oct 2026

Read-only research for ticket T-911 (owner idea, 17 Oct): "keep a track of the freshness of each alert and cool down
period (we should have unique id to each)". Constraint: R-109, one source of truth for every fact. Nothing was edited.
All paths are relative to `mia/` unless they start with `docs/`. Line numbers are from the 17 Oct `develop` working tree.
That tree has uncommitted edits, so treat lines as ±5.

Method: four read-only passes (idea engine / inbox / outbox; Trade Tracker; Desk rules; Next.js shell + AIAD) and
direct reads of the key files. The rules here are display, load-control and bookkeeping only. No part of the alert
path places, modifies or cancels an order.

---

## (a) Pipeline diagram

```
 SOURCES (writers)                       STORES (SQLite)                    RULES                         SURFACES
 ──────────────────                      ───────────────                    ─────                         ────────
 S1 Idea engine (staged/options/         idea_events (append-only,          policy.py notify budget  ┐
    equity/simulate) lifecycle.emit ───► T-498 triggers) ──accept_in──►     (session/sector/dup caps)│
    ids sha256(idea_id|type|n)[:16]                        │                                         │
 S2 Early-exit worker ───────────────►  early_exit_warnings│(PK pos,cause)                           │
    EARLYEXIT-<pos>-<cause>                                ▼                                         │
 S3 Index plan  INDEX_PLAN:NIFTY:<day> ─► notification_inbox (PK event_id, status,   ──► alert_budget │  GET /api/orchestrator/monitor
                                          history_json, never deleted)                (tier, 300 s   ├─►  (15 s poll, ETag; alert_seq
 S4 Tracker personal (pipeline A)                          ▲     │                    group stats,  │   nudges it)  alerts[] = newest
    personal_events (PK sha256 24) ── deliver_pending ─────┘     │                    flood flag)   │   30 held + 30 other; today's
    POST /inbox/personal-events (ALERT_ONLY)                      │                                  │   held CRITICAL re-added
 S5 Tracker setups/equity (pipeline B)                            ├─► alert_history (mirror,        │
    lifecycle_events + notification_outbox ── outbox.py ──────────┘    INSERT OR IGNORE)            │
    POST /inbox/events                                            │   alert_history_marks, ui_prefs │
                                                                  │                                  ▼
 S6 Desk-derived (browser only, not stored)                       │      ┌──────────── desk-model.js groupAlerts (300 s / flood all-day),
    alerts-fx.js classify: d:<pos>:STALE,                         │      │             looseOpen (T-758), criticalRows (T-612.3),
    d:<key>:STOP:<stop>, d:<key>:T<n>, appr:<id>  ─────────────────┼──────┤             RETIRED (T-890), capFold (user_cap)
                                                                  │      ├──────────── alerts-fx.js plan/soundBudget/coalesce/repeats,
 S7 Telegram (forward_approved, OFF) ◄── APPROVED rows only ───────┘      │             fired set (sessionStorage), T-888 merge
 S8 Legacy v1 trade-alarm.js / alerts-panel.js (localStorage acks)        ├──► Desk v2 :8001 (banner, rows, flood strip, sounds)
 S9 Next.js shell useGlobalAlerts (imports alerts-fx.js) ─────────────────┴──► Athena shell :3000 (CriticalBanner, siren/coins/chime)
                                                       alert_acks (append-only ACK / SNOOZE by alert_key) ◄── POST /alerts/ack, /snooze
 S10 Decision outbox delivery_outbox ── deliver_outbox ──► inbox (TRADE; SHADOW = no row)
 S11 Signal engine :8005 ──► engine_signals (observe mode: no inbox row) ──submit mode──► S1
 SSE /api/orchestrator/events: id-only hints (alert_raised/alert_acked); only trade-alarm.js subscribes (decision frames).
 AIAD: no user-visible alerts (reference_alerts table holds Liquide evidence only).
```

---

## (b) Per-source table

| # | Source | Types | ID scheme (uniqueness, idempotency) | Time fields stored | Store and retention | Path to UI |
|---|---|---|---|---|---|---|
| S1 | Idea engine: `orchestrator/ideas/lifecycle.py:77-84` `Idea.emit`; staged.py:554/658, simulate.py:118/264, lifecycle.py:204 | NEW_IDEA, WATCHLIST, APPROACHING, ACTIVATED, IDEA, TARGET_HIT, STOP_HIT, STOP_TRAILED, TIME_EXIT, EXPIRY_EXIT, CONVERTED, IDEA_CANCELLED, IDEA_EXPIRED | `event_id = stable_id(idea_id, type, len(events))` = sha256[:16] (lifecycle.py:31-32,79). `idea_id = stable_id("STAGED", root, side, session, cycle)`. Deterministic on re-run. The **position index** is part of the id, so a re-ordered history gets new ids; `history_check` flags DIVERGED/BEHIND (store.py:449-460). The table refuses a replace (no-replace trigger, store.py:107-109). | `at` (bar/event time), `bar_time`, `detected_at` (T-365), `code_commit`, `config_id`, `rule_version`. The quote age behind the event is **not** a column. Some events have it in `detail_json`; it is not a contract. | `idea_events` (store.py:228). Append-only: no update, no delete of LIVE rows (store.py:95-110). Kept forever. | `accept_in` into `notification_inbox` (store.py:654-657; source IDEAS/REPLAY, `event_at = event.at`). Silenced events never reach the inbox but are logged in `idea_notify_log` (store.py:83-86). Then /monitor. |
| S2 | Early-exit worker `ideas/early_exit.py:477-517` | EARLY_EXIT_WARNING (ACTION) | `EARLYEXIT-<position_key>-<cause>`. Ledger PK `(position_key, cause)` (early_exit.py:45-48) with INSERT OR IGNORE. **Once per position per cause, ever** (the session is not in the key). The ledger row and the inbox row are written in one transaction (T-366). Merged with STOP_NEAR → no alert. | `fired_at`, `session`. No quote/bar as-of in a column (it may be in `evidence_json`). | `early_exit_warnings` + inbox. No pruning. | Inbox ALERT_ONLY, then /monitor. |
| S3 | Index plan `ideas/service.py:1129-1141` | INDEX_PLAN | `INDEX_PLAN:NIFTY:<IST day>`: one per day, readable. | inbox `event_at`, `received_at` | inbox | /monitor queue |
| S4 | Tracker personal positions (pipeline A) `trade_tracker/personal_trades.py:613-646` `_emit`; checks in `_check` :1296-1361, `_time_check` :1508-1536, `_watch_lost_due` :1570-1608 | STOP_HIT (+INVALIDATION), STOP_NEAR, TARGET_n_HIT, TRAIL_MOVED, PLAN_EXIT_NEAR, PLAN_EXIT_REACHED, WATCH_LOST, PERSONAL_OPENED/CLOSED, POSITION_ADDED, USER_STOP_MOVED (EVENT_TYPES :46-47) | `sha256(leg_id|type|discriminator)[:24]`, INSERT OR IGNORE (:615-616). The discriminator sets the once-per rule: "" (once per leg), target level, new stop value, plan-exit HH:MM, `path|level` for STOP_NEAR, **`now` for WATCH_LOST** (unique per outage, not content-idempotent; outage state is in memory, so a restart can fire a second one). `events_seen` keeps the two STOP_HIT discriminators from both firing (:1313). Leg id = `stable_id(key, first_day)` (+`#2` on a same-day re-open). | `at` = emit time. The payload has `event_timestamp`, `quote_at`, `quote_basis`, `price_source`, `latency_seconds` (:631-636). That is the **only source that stores data as-of**, and it is in JSON only. REST `quote_at` is one process-wide fetch time, not per position (live_ticks.py:208-212). Gate: quote ≤ 30 s (`PERSONAL_QUOTE_MAX_AGE_SECONDS`, :130; `_quote_ok` :1265-1273). | `personal_events` (:75; `delivered` 0/1/2). No retention. | `deliver_pending` (:1655-1684) POSTs to `/api/orchestrator/inbox/personal-events` (orchestrator/ideas/router.py:1387-1408 → ALERT_ONLY, `event_at = event_timestamp`). No attempt counter: one 4xx sets `delivered=2` for good. `alert_seq` on `/api/tracker/personal/prices` (~1 s) triggers an immediate /monitor refresh (desk-live-prices.js:28). |
| S5 | Tracker setups / equity (pipeline B) `trade_tracker/lifecycle.py:16-79`, `storage.py:251-309`, `monitor.py` | TARGET_1_HIT, TARGET_2_HIT, STOP_HIT, INVALIDATED, EXPIRED, DATA_DEGRADED (reason QUOTE_STALE etc.) | `<trade_id>:<quote.event_id>` (quote id = sha256(token:observed_at:premium:spot), tracker_quotes.py:60). DATA_DEGRADED/EXPIRED use `<trade_id>:<state>:<now>`. A state-changed check under BEGIN IMMEDIATE gives idempotency. | Quote `observed_at` is in the id. Max quote age 60 s (`TRACKER_QUOTE_MAX_AGE_SECONDS`). | `lifecycle_events`, `notification_outbox` (attempts ≤ 5). No retention. | outbox.py every 2 s → `/api/orchestrator/inbox/events` → inbox → /monitor. |
| S6 | Desk-derived, `orchestrator/dashboard/alerts-fx.js:155-184` (browser) | QUOTE_STALE, STOP_APPROACHING, TARGET_APPROACHING; `appr:<event_id>` approach highlights (:702-732) | `d:<pos>:STALE`, `d:<key>:STOP:<stop>` (**contains the stop price**, so a trailed stop is a new id that flashes and sounds again), `d:<key>:T<n>`. Dedupe key `<pos|symbol>|<EVENT>` (:151). | **None.** `ageS: 0`, `at` undefined, always "fresh". | Not stored. Fired/acked ids live in sessionStorage `mia-fx-fired` / `mia-fx-acked` (500 each, :567-570). | Recomputed on every /monitor poll. Leaves `live` when the condition clears (:702-705), the only true auto-resolve in the system. |
| S7 | Telegram `orchestrator/api.py:186-216` `forward_approved` | Only APPROVED inbox rows | inbox event_id | `forwarded_at`, `forward_status` | inbox | OFF: `NOTIFICATION_FORWARDING_ENABLED` defaults "false" (inbox.py:40-41); notifier `TELEGRAM_DELIVERY_ENABLED` defaults false (telegram_bot/api.py:80). Personal and ALERT_ONLY rows are never forwarded (inbox.py:190). |
| S8 | Legacy v1 Desk `trade-alarm.js`, `alerts-panel.js` | Trade alarm tone | event ids | — | localStorage `acknowledged-trade-events` (1000), `alert-acks` (300) | Tone every 1.5 s until acknowledged, gated by `MIA_SOUND_GATE` |
| S9 | Athena shell `athena/app/client/components/alerts-global/useGlobalAlerts.js`, `model.js`, `fx.js` (imports alerts-fx.js, so the rules are not copied) | Same as server + S6 | Same ids. Ideas tracked as `idea:<event_id>` (useGlobalAlerts.js:77). | Shows age from `event_at` ("N s / N min", model.js:60-84) | localStorage `mm-alert-fired`, `mm-alert-acked` (`{day, ids}`, 500, model.js:11-12,34-42), `mia-fx-prefs`, `mm-sound-peer:<tab>` | Polls `/api/orchestrator/monitor?mode=live` every 15 s, `/alerts/acks?keys=` after each read, `/desk/day-policy` every 300 s. Silent while the Desk frame is present (coordinator.js). |

| S10 | Decision outbox (Orchestrator pipeline) `orchestrator/storage.py:62-65,304-350`; `deliver_outbox` `orchestrator/api.py:159-184` | WATCH_CE / WATCH_PE, ENTRY_TRIGGERED (TRADE category) | `{forecast_id}:{WATCH_CE\|WATCH_PE}`, `{trade_id}:ENTRY_TRIGGERED`, INSERT OR IGNORE | `event_at = event_timestamp` | `delivery_outbox(accepted)`. SHADOW events are accepted without an inbox row (the default mode is SHADOW). | Wakes on `notification_ready` or every 2 s, then inbox, then /monitor |
| S11 | Signal engine :8005 → `orchestrator/signal_router.py` | engine signals | `signal_id = sha256(symbol\|side\|session\|bar5.ts_open)[:16]` (signal_engine/state.py:28-31). Engine cooldown 30 min per symbol + daily max (state.py:84-135, rebuilt on restart). | `bar_open` vs `received_at` | `engine_signals` | **Observe mode by default: no inbox row** (signal_router.py:403-416). In submit mode it goes through `save_ideas` (S1). |

Supporting mechanics found:
- **Lapse sweep** (the only server-side expiry today, and it applies to approval-queue items, not alerts). It runs every
  60 s and on GET /inbox and /monitor (`orchestrator/api.py:236-254`, `ideas/monitor.py:196-315`).
  - PENDING → LAPSED 30 min after ACTIVATED / NEW_IDEA, at idea expiry, or at session end.
  - ALERT_ONLY rows never lapse.
- **SSE** at `/api/orchestrator/events` (`events.py:1-46`) carries `alert_raised` / `alert_acked` / `inbox_changed` /
  `quote_freshness_changed` id-only hints with a 256-event replay ring. Only `trade-alarm.js:58` subscribes, and only to
  `decision`. The Desk and the shell poll instead.

**Total: 8 producing sources** (S1-S6, S10, S11; S3 is minor; S11 is silent by default). Four of them (S1/S2, S4, S5,
S6) have independent id schemes and repeat rules. There are also 3 delivery or surface layers (S7 Telegram OFF, S8 v1
legacy, S9 shell).
AIAD creates **no** user-visible alerts. `aiad/src/aiad/api/app.py:775-796` `reference_alerts` holds Liquide evidence only.

---

## (c) Rules table, with conflicts

| Rule | Where | Key | Window or duration | CRITICAL | State lives |
|---|---|---|---|---|---|
| Tiering | `config/alerts.yaml:13-40`; `alert_budget.py`; desk regex fallback `desk-model.js:73-81` | event_type + held (category PERSONAL_TRADE/TRADE or position_id) | — | STOP_HIT, TRAILING_STOP_HIT, PLAN_EXIT_REACHED, TIME_EXIT, EXPIRY_EXIT | yaml |
| Tracker class | `personal_trades.py:62-65` `ALERT_CLASS` | event_type | — | STOP_HIT, PLAN_EXIT_REACHED | code (a second tier list) |
| Idea notify budget | `ideas/policy.py:32-158` | session/sector/15-min window/side caps, duplicate option, min_score | session | Indices are always notified | `idea_notify_log` |
| Grouping | yaml `grouping.window_seconds: 300` (:53); server `alert_budget.py:244-271` (stats only); desk `desk-model.js:93-107` | `position_id\|tradingsymbol\|symbol` + `\|event_type` | 300 s from the group's **last** event (chains without limit) | Never grouped | browser (rebuilt every poll) |
| Flood | yaml `load` (:70-76); `alert_budget.py:326-344`; desk `desk-model.js:101,1049,1076` | count of critical+action in the trailing 10 min > 10 | The desk then groups ACTION across the **whole feed / day** | Counted, never suppressed; fx plays sound for CRITICAL only | server flag, browser grouping |
| Opening quiet | yaml :59-64; `alert_budget.py:276-289`; fx plan | — | 0 min (off) | Stops are never quiet | yaml |
| User daily cap | yaml :78-86; `alert_history.py:265-301`; `desk-model.js:1066` capFold | pref `alert_cap` | IST day | Never caps own-trade CRITICAL | `ui_prefs` (server) |
| Feed trim | `ideas/monitor.py:648-681`; `config/ideas.yaml:235` `alerts_feed_size: 30` | event_id | newest 30 held + 30 other | Today's held CRITICAL re-added (**today only**, :677) | inbox |
| Ack | `alert_acks.py:86-161`; router :44-52 | `alert_key` = the **first event_id of the desk group** (desk) or the **event_id** (fx / shell) | **Never expires** (T-366, :9) | Allowed | `alert_acks` (server, append-only) |
| Snooze | `alert_acks.py:121-155` | alert_key | 5 / 15 min (`ALERT_SNOOZE_MINUTES`); listing lookback 36 h | Refused (409) | `alert_acks.snooze_until` |
| Derived acks | `alerts-fx.js:840-847`; shell model.js | `d:...` ids | session (fx) or IST day (shell) | — | **browser only** (sessionStorage / localStorage) |
| Fired set | fx `mia-fx-fired` (sessionStorage); shell `mm-alert-fired` (localStorage, IST day) | effect id | per tab session / per day | — | browser |
| Fresh / late / hold | `alerts-fx.js:20-29,188-223` | event_at age | fresh 600 s, LATE label 600 s, highlight hold 1800 s, max age 43200 s, same IST day only | CRITICAL always "fresh", holds until acknowledged | code constants |
| Sound budget | `alerts-fx.js:24,226-262`; yaml `sound.min_gap_seconds: 60` | dedupe key | non-critical: 8 s gap, 6 per 5 min, 300 s per key; coalesce 5 s by priority | **Bypasses** the budget; STOP_HIT repeats 3 × 20 s; siren ×2 | code (yaml 60 s affects only v1 `MIA_SOUND_GATE`) |
| T-888 merge | `alerts-fx.js:376-406`; `desk-v2.js:280` | event_id in group ids, or type + position within 300 s (`MERGE_WINDOW_MS`, hard-coded) | 300 s | One line, one ack, one sound; never capped | browser |
| T-758 prior day | `desk-model.js:1052-1055` | IST day of `latest.event_at` | Earlier-day ACTION loose groups become history | CRITICAL stays until acknowledged (date shown) | browser |
| T-890 retired | yaml `retired` :42-50; `desk-model.js:90-92` copy (checked by test_t905); Tracker labels them "retired rule"; server tiers them INFO | event_type | — | — | yaml (+1 checked copy) |
| Tracker once-per | `personal_trades.py:615-616`, discriminators | leg + type + discriminator | Life of the leg (no re-arm) | STOP_HIT once per leg | `personal_events` |
| Early-exit once-per | `early_exit.py:45-48` | (position_key, cause) | **Forever** | — | `early_exit_warnings` |
| Quote stale thresholds | Tracker alerts 30 s (`personal_trades.py:130`); desk / monitor 120 s (`ideas/monitor.py:725-738`, `quote_stale_seconds`); pipeline B 60 s | — | — | Stop/target alerts pause while stale | three configs |

### Conflicts: the same alert, two rules

1. **Ack scope (group vs event).** The desk acknowledges a group by its first event_id. fx and the shell acknowledge
   per event_id. Acknowledging an ACTION group on the desk clears only the first member in fx, so later members keep
   their highlight. Conversely, a new event that chains into an already-acknowledged group shows as acknowledged with no
   new prompt.
2. **Group ids drift.** Groups are rebuilt from a 30-row feed. When the oldest member falls off, the group id becomes
   the next member's id, and an acknowledged group comes back unacknowledged. This is a probable recurring source of
   "the alert came back".
3. **Earlier-day CRITICAL: three behaviours.**
   - desk-model keeps it until acknowledged (T-612.3 / T-758).
   - alerts-fx drops it (earlier IST day or older than 12 h, so no banner and no sound from fx).
   - The server re-adds only *today's* held CRITICAL (monitor.py:677), so after 30 newer held rows it disappears from
     the Desk entirely while still unacknowledged.
4. **Sound gap.** yaml says one sound per 60 s, CRITICAL only. fx never gaps CRITICAL (3 × 20 s repeats, siren × 2)
   and gaps non-CRITICAL at 8 s / 6 per 5 min / 300 s per key. The yaml value only limits the v1 trade alarm.
5. **`dedupe_seconds` is a phantom key.** `desk-model.js:975`, `desk-v2.js:282` and `alerts-panel.js:55` fall back to
   `m.config.dedupe_seconds`, which neither the yaml nor `public_config` (monitor.py:124) emits. When the policy is
   disabled the window is a hard-coded 300. The T-888 merge window is a second hard-coded 300000 ms.
6. **Flood scope.** The server flags flood from a 10-minute rate. The desk then groups ACTION across the whole feed
   (all day). fx keeps CRITICAL sound only. Three different scopes come from one flag.
7. **Tier lists.** yaml critical has 5 types. The Tracker `ALERT_CLASS` has 2 CRITICAL types and leaves TARGET_n_HIT
   and TRAIL_MOVED unclassed. The desk regex fallback treats any `*EXIT*` / `STOPPED` as critical. This breaks R-109
   (3 copies).
8. **Stale quote threshold.** 30 s (Tracker alert gate) vs 120 s (desk label / QUOTE_STALE) vs 60 s (pipeline B). A
   position can have its stop alert paused by the Tracker while the Desk still shows its price as fresh.
9. **Fired set scope.** fx uses sessionStorage, so a new tab can re-fire still-fresh events. The shell uses
   localStorage per IST day. Derived `d:` ids never expire inside a session, so QUOTE_STALE fires once per position per
   session even if quotes go stale again later.
10. **Derived alerts and the server.** Acks of `d:` ids are never sent to the server. A stale or approach alert
    acknowledged on the PC is unacknowledged on the phone.
11. **Re-arm.** A Tracker STOP_NEAR is once per leg per level and never re-arms when price moves away and returns. The
    derived STOP_APPROACHING clears and re-fires each time the condition re-enters. The desk can show both for one
    condition.
12. **v1 snooze guard.** `MIA_ALERT_ACKS.isSnoozed` reads `acks.get(key).tier`, which the server never returns. Only
    the server's `is_critical` check stops a CRITICAL snooze.

---

## (d) Gaps against a market-standard alerting model

| Standard element | Today | Gap |
|---|---|---|
| Stable unique id per occurrence **and** a condition (dedupe) key | Every emitter invents its own event_id. No `condition_key`. The desk derives a key (`pos\|type`) in the browser only. | No server-side "same condition" identity. Cooldowns cannot be keyed. |
| `fired_at` vs `data_as_of` | Only Tracker pipeline A stores `quote_at` / `latency_seconds`, and only in JSON. Idea events store bar time, not the quote age. Derived alerts have no time at all. | You cannot answer "how old was the price when this fired?" from one column. Data age at fire time is not shown on the alert. |
| Expiry / auto-resolve when the condition clears | No server alert ever resolves. ACK never expires. Only browser-derived alerts self-clear. Earlier-day handling is three different browser rules. | No `expires_at`, no RESOLVED state, no "condition cleared" event (e.g. STOP_NEAR when price moves away; WATCH_LOST has no "restored"). |
| Cooldown per condition key, with an escalation bypass | Only a browser sound budget (300 s per key, non-critical) and presentation grouping. The Tracker's once-per-leg and early-exit's once-forever are de-facto infinite cooldowns. | No server cooldown. No re-arm after the condition clears. No escalation rule (e.g. STOP_NEAR → STOP_HIT bypasses the cooldown). |
| CRITICAL never suppressed | Largely true in fx and the desk. But an earlier-day CRITICAL is dropped by fx and can fall out of the 30-row feed. | The safety claim depends on the feed size and the browser. |
| One server-side store (R-109) | inbox + idea_events + personal_events + lifecycle_events + early_exit_warnings + alert_history + browser-only derived alerts. Tier lists in 3 places, stale thresholds in 3, merge/group windows hard-coded twice. | No single alert record. |
| Acknowledgement persisted server-side | Server acks exist (alert_acks) for server alerts. Derived acks are browser-only. Group-vs-event key mismatch. | The ack key is not the alert's own identity. |
| Audit trail | Good: inbox `history_json`, append-only acks, `alert_history_marks`, append-only idea_events. | Missing: FIRED → RESOLVED / EXPIRED transitions and the suppression reason per occurrence. |

### References (read 17 Oct 2026)

- **Prometheus Alertmanager, concepts.** https://prometheus.io/docs/alerting/latest/alertmanager/
  - Grouping: "categorizes alerts of similar nature into a single notification".
  - Inhibition: suppresses alerts when certain other alerts are already firing.
  - Silences: mute for a given time.
- **Prometheus Alertmanager, configuration.** https://prometheus.io/docs/alerting/latest/configuration/
  - `group_wait` 30 s, `group_interval` 5 m, `repeat_interval` 4 h (re-notify only while unchanged and still firing).
  - `resolve_timeout` 5 m (an alert not refreshed is marked resolved).
  - `send_resolved`; inhibit rules with `equal` labels.
  - Model to copy: the alert is a *condition* that fires and resolves; notifications are rate-limited per group key.
- **PagerDuty, Send an Alert Event (Events API v2).** https://docs.pagerduty.com/developer/send-alert-event (the old
  developer.pagerduty.com overview redirects to docs.pagerduty.com)
  - A trigger whose `dedup_key` matches an open alert is applied to that alert. After it resolves, the same key opens a
    new alert.
  - acknowledge / resolve events refer to the `dedup_key`. With no open alert, they are dropped.
  - Model to copy: one key per condition; acknowledge and resolve are keyed by it.
- **ANSI/ISA-18.2-2016, Management of Alarm Systems for the Process Industries.**
  https://www.isa.org/products/ansi-isa-18-2-2016-management-of-alarm-systems-for
  - The reachable page confirms **only the title** of the standard. Its alarm-state model (unacknowledged /
    acknowledged / return-to-normal, shelving, suppression) and flood rates are not on that page, so this document does
    not cite them.
  - `config/alerts.yaml:2-3` already quotes ISA-18.2 / EEMUA 191 rates (1 per 10 min sustained, ~10 per 10 min burst).
    That repository claim has not been checked against the standard text. Buy or borrow the standard before relying on
    it (D-004).

---

## (e) Proposed design: ONE alert service (for the lead to review)

Owner direction (17 Oct, relayed by the lead): one purpose, one component. One alert service alone creates alerts and
owns the unique id, same-condition key, cooldown, expiry and auto-resolve, acknowledgement, and the single store.
- Producers (idea engine, Trade Tracker, early exit, decision outbox, signal engine) only report facts / conditions.
- The Desk's browser-derived checks move server-side into the service.
- Surfaces (Desk banner and sound, Athena shell global alerts, Telegram later) only render what the service decided.

### Where it lives, and why

**`mia/orchestrator/alerts/` (Orchestrator :8001), a package that is the only writer of the `alerts` and
`alert_events` tables in the Orchestrator database** (through `Repository.connect()`).

- **The Orchestrator already owns every piece the service replaces.** That is the inbox (the common sink), alert_acks,
  alert_history, alert_budget / the alerts.yaml tiers, the `/monitor` feed, SSE, and the forwarding switch. Putting the
  service here moves no data across a process boundary, and every surface already reads :8001.
- **Service boundaries hold.**
  - Alerting is presentation and bookkeeping, not a trading decision. The service never approves, sizes or orders (the
    Orchestrator must not place orders, and nothing here calls a broker).
  - The Tracker keeps doing what it may do, which is observe and record. It reports "STOP_HIT on leg X at 89.50, data as
    of T". It does not decide tier, cooldown or sound.
  - The notifier (:8003) stays "deliver only, no trading logic". It becomes a surface that reads decided alerts, and its
    forwarding stays OFF.
- **Not the notifier, and not a new process.**
  - A new :8006 service would add a hop, a second SQLite owner and a new failure mode on the path that protects money.
  - The notifier is deferred and Telegram-bound.
  - Inside the Orchestrator, a separate package with one public API meets "one component" without a new deployable.
  - A test enforces this: any write to `alerts` outside `orchestrator/alerts/` fails it, and so does any other alert-id
    scheme or cooldown in producers or browser code (R-109 guard, like `test_t905_alert_types.js`).
- **The inbox goes back to one purpose: the approval queue.** That covers PENDING / APPROVED / REJECTED / LAPSED
  decisions. ALERT_ONLY stops being an inbox status once the migration is done.

### The one record

`alerts` (one row per occurrence) + `alert_events` (append-only audit of every transition and every suppression).

| Field | Rule |
|---|---|
| `alert_id` | `sha256(condition_key \| occurrence_no)[:24]`. Unique per occurrence and deterministic, so a retry or restart re-derives the same id (INSERT OR IGNORE). This is the **only** id surfaces use, for display, ack, sound and history. |
| `condition_key` | `<subject_kind>:<subject_id>:<rule>[:<level>]`. Examples: `leg:<leg_id>:STOP_HIT`, `leg:<leg_id>:STOP_NEAR`, `leg:<leg_id>:TARGET:2`, `idea:<idea_id>:STOP_HIT`, `idea:<idea_id>:NEW_IDEA`, `account:<day>:WATCH_LOST`, `leg:<leg_id>:QUOTE_STALE`. It never contains a clock or a price, unlike today's `d:<key>:STOP:<stop>`. The PagerDuty `dedup_key` role. |
| `occurrence_no` | 1, 2, … A new occurrence only after the previous one RESOLVED / EXPIRED and its cooldown passed, or on escalation. |
| `rule`, `tier`, `presentation` | The tier is resolved once, here, from `alerts.yaml`; the Tracker's `ALERT_CLASS` and the desk regex are removed. `presentation` = `{banner, sound, repeat, group_key}`, decided here. The browser only executes it on the device that owns sound. |
| `producer`, `producer_ref` | The reporting component and its own fact id (idea event_id, personal_events id, `EARLYEXIT-…`, outbox id). Producers keep their append-only fact tables as evidence; `producer_ref` is the link. |
| `fired_at` | Service clock when the occurrence was created |
| `data_as_of`, `data_age_s`, `data_source` | From the report. `data_age_s = fired_at - data_as_of`, stored at fire time. NULL as-of is shown as "data time unknown", never as fresh. |
| `last_seen_at` | Last report that the condition still holds |
| `state` | `FIRING` → `ACKED`; `SNOOZED` (non-CRITICAL only, expires itself); `RESOLVED` (`resolve_reason`: CONDITION_CLEARED / POSITION_CLOSED / SUPERSEDED / SESSION_END); `EXPIRED` (TTL). A report inside cooldown writes only an `alert_events` row `SUPPRESSED(reason)`. **Nothing is ever deleted.** |
| `expires_at`, `cooldown_until`, `escalated_from` | See semantics |
| `acked_at`, `acked_by`, `snooze_until` | Server-side, keyed by `alert_id`, the same on every device |

### API between producers and the service

In-process producers (idea engine, early exit, decision outbox, signal router) call the Python function. The Trade
Tracker (:8002) uses HTTP. Both run the same code path.

```
alerts.report(Condition) -> Decision                       # orchestrator/alerts/service.py
POST /api/orchestrator/alerts/conditions                    # Tracker; replaces /inbox/personal-events for alerts
  { "producer": "TRACKER_PERSONAL", "producer_ref": "<personal_events.event_id>",   # idempotency key
    "subject": {"kind": "leg", "id": "<leg_id>", "symbol": "NIFTY25O2124500CE", "held": true},
    "rule": "STOP_NEAR", "level": null,
    "status": "active" | "cleared",            # "cleared" = the condition no longer holds (auto-resolve)
    "observed_at": "<ISO>", "data_as_of": "<ISO quote/bar time>", "data_source": "KITE_TICK",
    "price": 89.5, "evidence": {...}, "message": "..." }
 -> { "alert_id", "condition_key", "occurrence_no",
      "decision": "created|refreshed|resolved|suppressed_cooldown|duplicate", "state" }
```

- A repeat of the same `producer_ref` returns `duplicate` with the same `alert_id`, so a retry is safe. The Tracker
  keeps its `delivered` flag but gains an attempt counter, ending today's one-shot `delivered=2`.
- Producers report **facts and their clearing only**. Examples: the Tracker sends `cleared` for STOP_NEAR when price
  leaves the band, and for WATCH_LOST when reads recover. They never send tier, cooldown, sound or ack.

Read side, used by every surface; there is no other alert endpoint:
- `GET /api/orchestrator/alerts?open=1` (plus `&day=` for history). It is also embedded in `/monitor.alerts` so the
  15 s poll and ETag stay as they are.
- `POST /api/orchestrator/alerts/{alert_id}/ack` and `/snooze`.
- SSE `alert_changed {alert_id, state}`. It is an optional push; polling stays the guaranteed path.
- `alert_history` becomes a view over `alerts` + `alert_events`, so the R-101 CSV keeps working.

### Semantics

- **Fire / dedupe.** For an `active` report whose `condition_key` has an open occurrence (FIRING / ACKED / SNOOZED),
  only `last_seen_at` is updated. No new alert, no new sound.
- **Cooldown** per `condition_key` (alerts.yaml `cooldown_seconds` per rule, starting at 300 s as today's grouping;
  UNCALIBRATED). It starts at RESOLVED. A re-fire inside it is recorded as SUPPRESSED, never shown.
  - Today's implicit rules become explicit config: the Tracker's once-per-leg STOP_HIT, TARGET and PLAN_EXIT, and
    early exit's once-ever per cause.
- **Escalation bypass.** A higher-tier rule on the same subject always fires, ignores cooldown and flood, and resolves
  the lower one as SUPERSEDED. Pairs: STOP_NEAR → STOP_HIT, PLAN_EXIT_NEAR → PLAN_EXIT_REACHED, QUOTE_STALE → WATCH_LOST.
- **CRITICAL:**
  - never SUPPRESSED, snoozed, grouped, capped or flood-silenced;
  - never EXPIRED while unacknowledged;
  - when its position closes it is marked RESOLVED (POSITION_CLOSED) but stays in the open set until acknowledged,
    on any day (T-612.3). `GET ?open=1` always returns every unacknowledged CRITICAL, with no feed-size cap. This fixes
    conflict 3.
- **Auto-resolve.**
  - Condition rules (STOP_NEAR, QUOTE_STALE, WATCH_LOST, STOP/TARGET_APPROACHING) resolve on a `cleared` report, or when
    `last_seen_at` is older than `resolve_timeout` (Alertmanager's `resolve_timeout`; default 2 evaluation passes,
    against flapping).
  - Event rules (TARGET_n_HIT, TRAIL_MOVED, NEW_IDEA) resolve by ack or TTL.
- **TTL (`expires_at`, alerts.yaml, UNCALIBRATED):**
  - CRITICAL: none.
  - ACTION: session end, IST, from the session schedule. This replaces T-758's browser rule.
  - INFO and approaching: 30 min. This replaces fx `transient_hold_seconds`.
- **Freshness shown** on every line, from stored fields: "fired 10:42:05 · data 3 s old at fire · 4 min ago". STALE
  DATA is shown when `data_age_s` is over the one stale limit (R-109: one value replaces the 30 / 60 / 120 s
  thresholds).
- **Grouping and flood stay display-only.** The service supplies `group_key` (= `condition_key`, or `subject|rule` in
  flood). "Acknowledge group" acknowledges each member `alert_id`, so a group's identity can no longer drift
  (conflicts 1 and 2).
- **Sound.** It plays once per `alert_id` on the FIRING transition, as `presentation` says. The CRITICAL repeat schedule
  and the non-critical budget are defined in `alerts.yaml` only (conflict 4). Devices keep only mute, volume and the
  sound-owner election (device mechanics, not alert rules).
- **Desk-derived checks server-side.** The monitor build already has `quote_age_seconds`, stop and target distances
  and session state. A service evaluator runs those rules on every monitor build and on the Tracker price tick hint
  (`alert_seq`). It reports `active` / `cleared` for QUOTE_STALE, STOP_APPROACHING and TARGET_APPROACHING, so they get
  ids, acks across devices, and history.

### Migration order (alerts keep working at every step; each step ships with a test that fails on the old behaviour)

Lanes: the service, producers and server tests are Claude's lane. Browser changes in `mia/athena/app/client` (shell)
are Codex's lane, with Claude review. Desk v2 (:8001) is Claude's until its rebuild.

1. **One config (R-109), no behaviour change:**
   - one tier list (the Tracker `ALERT_CLASS` and the desk regex read alerts.yaml);
   - one stale limit;
   - one group / merge window (remove the phantom `dedupe_seconds` and the hard-coded 300000 ms);
   - one sound policy.
2. **Service in shadow.**
   - Create `orchestrator/alerts/` + tables.
   - Feed it from the existing sink: `inbox._note` already raises `alert_raised` for every alert row, so a shadow
     adapter calls `alerts.report` there, with no producer change.
   - Backfill today's inbox rows. `data_as_of` comes from payload `quote_at` / `evidence.bar_time` where present.
   - A parity test checks that every inbox alert row has exactly one `alerts` row, and that the open-set counts match
     the Desk's model on fixtures.
   - The UI is unchanged.
3. **Acks by `alert_id`.**
   - `/alerts/ack` accepts both key forms. An old key is mapped to its member `alert_id`s and logged.
   - Desk and shell send `alert_id`, and group-ack acknowledges every member.
   - `alert_acks` rows are migrated as `alert_events`.
   - Old acks stay honoured, so nothing re-escalates.
4. **The feed reads the service.** `/monitor.alerts` is served from `GET ?open=1` with the old fields (`event_id` =
   `producer_ref`) kept for compatibility, plus `alert_id`, `data_age_s`, `expires_at`, `presentation`. The Desk and
   shell render `presentation`, and their own grouping keys and day rules become fallbacks behind a feature check. This
   step adds CRITICAL-any-day and ACTION TTL.
5. **Producers report directly, with as-of and clears.** In order:
   - Tracker personal: `/alerts/conditions` with `data_as_of`, STOP_NEAR `cleared`, WATCH_LOST restore.
   - Then early exit, idea engine, Tracker pipeline B, decision outbox.
   - The inbox adapter of step 2 dedupes on `producer_ref`, so double reporting is harmless during the switch.
   - Cooldown and escalation are enabled per rule.
6. **Derived checks server-side.** The service evaluator emits QUOTE_STALE and APPROACHING. The browser derivation
   stays behind a flag for one release and is checked for parity on fixtures. Then delete `classify`'s derived branch
   and the sessionStorage / localStorage fired and acked sets (`mia-fx-fired`, `mia-fx-acked`, `mm-alert-fired`,
   `mm-alert-acked`).
7. **Retire the copies.**
   - Remove the ALERT_ONLY status from inbox writes (the inbox becomes the approval queue only).
   - `alert_history` becomes a view.
   - Remove the v1 `trade-alarm.js` / `alerts-panel.js` acks.
   - Add the guard test that any other alert-id / cooldown / tier code fails.
   - Telegram, when the owner switches it on, reads decided alerts the same way the Desk does.

### Open points for the lead

- Whether the early-exit "once per position per cause, ever" rule is intended. It is today's behaviour, and it would
  become cooldown = position lifetime.
- `targets_hit = n` is set before `_emit` succeeds (`trade_tracker/personal_trades.py:1316`). This is a possible lost
  TARGET alert. It belongs in a separate ticket, not in this design.
- Tracker pipeline A has no delivery attempt counter, while pipeline B allows 5 attempts. It is fixed by step 5, or
  can be a separate ticket.
- Several Tracker pipeline B ids embed `now` (`{trade_id}:{state}:{now}`), so they are not content-idempotent.
  `condition_key` makes this harmless once step 5 lands.
- The idea event id includes the event's position in the idea history (detected as DIVERGED, not stable).
  `condition_key` gives a stable identity regardless.
- All new TTL, cooldown and resolve_timeout values are UNCALIBRATED. The evening "Alert load" report is the evidence
  for tuning them.
