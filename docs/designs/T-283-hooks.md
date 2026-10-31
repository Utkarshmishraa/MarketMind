# T-283: hooks wanted in `ideas-view.js` (for the agent that owns it)

`core/orchestrator/dashboard/alert-acks.js` works today without touching `ideas-view.js`: it catches the **Ack** and
**Acknowledge all** clicks by event delegation on the document (capture phase), posts them to
`POST /api/orchestrator/alerts/ack`, and every 2 s decorates the existing `.alerts-feed .alert-row` nodes (`is-acked`,
disabled button, snooze buttons on ACTION rows, "snoozed 4m" chip). Limits of that approach, and the minimal hooks that
remove them. All hooks are optional; `window.MIA_ALERT_ACKS` exists only after `alert-acks.js` loads (it loads after
`ideas-view.js`), so call it lazily.

| # | Where | Hook | Why |
|---|---|---|---|
| 1 | `paintRow` / `groupAlerts` (`ACKS.has(g.id)`) | `const acked = ACKS.has(g.id) \|\| window.MIA_ALERT_ACKS?.isAckedGroup?.(g)` | After a reload or on the other device the badge counts (`updateAlertBadges`, "N critical unacknowledged", tab title) still count server-acknowledged alerts because `ACKS` is browser-local. `alert-acks.js` currently fixes only the row decoration. |
| 2 | ack button handler and `ackAll` handler | after `ACKS.add(g.id)`: `window.MIA_ALERT_ACKS?.ack?.(g.id, {symbol: alertName(g.latest), kind: g.latest.event_type, tier: g.tier})` | Lets the server key be the stable group id and the true `event_type` (today the key is built from the visible row text: IST date, tier, time, type, name). Then the delegated click listener can be removed. |
| 3 | `renderAlerts` | skip the beep for a snoozed ACTION group: `window.MIA_ALERT_ACKS?.isSnoozed?.(g.id)` (CRITICAL is never snoozed; do not call it for `tier === 'critical'`) | The chime/pulse for a snoozed ACTION alert should stay quiet until the snooze expires. |
| 4 | `trade-alarm.js` `accept()` (separate file, not ideas-view) | `window.MIA_ALERT_ACKS?.isAcked?.(event.decision_id)` | The banner/sound there uses its own `localStorage` set; a server ack should silence it on the other device too. |

Server contract (stable): `POST /api/orchestrator/alerts/ack {key, symbol, kind, tier?, by?, source?}`;
`POST /api/orchestrator/alerts/snooze {..., minutes}` (allowed lengths from `ALERT_SNOOZE_MINUTES`, default 5,15;
**409 for a CRITICAL alert**, by tier or by `alerts.yaml` critical event type); `GET /api/orchestrator/alerts/acks`
returns the current state per key (`acked`, `acked_at`, `snoozed`, `snooze_until`) and `?events=true` the append-only
event rows. Not an approval, not a gate: nothing hides an alert.
