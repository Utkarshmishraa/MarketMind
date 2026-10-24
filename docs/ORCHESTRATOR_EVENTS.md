# Orchestrator event stream: change events (T-586)

Server side shipped 9 Oct 2026 (T-586). Desk client 17 Oct 2026: `desk-poll.js` holds the page's ONE stream
(`MIA_DESK_POLL.events`; `new EventSource('/api/orchestrator/events')` from trade-alarm.js gets a facade on it) and a
250 ms coalescer; desk-v2.js re-reads the URLs a `change` names (`desk-poll.js` `CHANGE_PATHS`, the one type -> URL map
of the Desk and the web app) with `refreshNow`, `resync` with `refreshAll`.

One stream per BROWSER (24 Oct 2026, T-586 follow-up): the web app's tabs elect one leader tab
(`mia/web/lib/data-hub.js`, BroadcastChannel heartbeat; the oldest visible tab). Only the leader opens this stream and
fetches the shared reads; it relays every frame to the other tabs and to the framed Desk (`desk-poll.js` `createBridge`,
postMessage), and drops the answers a `change` names in every tab, so the next read is one request for the browser.
Push first: while the stream is open, a read an event covers polls only every `PUSH_SAFETY_MS` (120 s); when it is not,
the normal cadence comes back. A hidden tab polls nothing while the stream is open (a `whileHidden` alert source is woken
by its event instead). The list reads answer deltas (`since=<cursor>`, `http_perf.DELTA_READS`, T-1565).
Tests: `mia/tests/test_t586_desk_push.js`, `mia/web/tests/t586-data-hub.test.js`, `mia/web/tests/e2e/t586-one-poller.spec.ts`,
`tests/e2e/desk-v2-a-ui.cjs` (T-586 case; Desk cases in `tests/e2e/desk-v2-cases.cjs`). Polling stays
the fallback and the source of the data: an event only says *what changed*, never *what it now is*.

Code: `mia/orchestrator/events.py` (bus, store hooks), `mia/orchestrator/api.py` (`/api/orchestrator/events`),
publish points in `mia/orchestrator/ideas/store.py`, `mia/orchestrator/inbox.py`, `mia/orchestrator/alert_acks.py`.
Tests: `mia/orchestrator/tests/test_t586_change_events.py`.

## Endpoint

`GET /api/orchestrator/events` on the Orchestrator (:8001), `Content-Type: text/event-stream`, never gzipped
(`http_perf.SelectiveGZip` bypasses it). Browsers reach it only through the web app's
`/mia-backend/orchestrator` proxy (same origin; no CORS, T-1599). It sends `Cache-Control: no-cache, no-transform`:
without `no-transform` Next's response compression gzips the proxied stream and holds every frame until it ends (T-1651).

- Resume: the browser's `EventSource` sends `Last-Event-ID` on reconnect by itself. For a first connect that should
  resume (for example after a page reload), pass `?last_event_id=<id>`. The header wins when both are present.
- `GET /api/orchestrator/events/stats`: in-memory counters (`subscribers`, `peak_subscribers`, `connects`,
  `disconnects`, `published`, `changes`, `drops`, `resync_slow_consumer`, `resync_gap`, `replayed`, `seq`, `epoch`,
  `ring_size`, `ring_oldest`, `queue_size`, `heartbeat_seconds`). The same counters go to market_observability as
  `sse_subscriber_connected`, `sse_subscriber_disconnected` and `sse_resync` (WARNING). These are throttled to one
  per event name every 30 s.

## Frames

| Frame | Meaning |
|---|---|
| `: connected` | Comment, first frame of every connection. |
| `: heartbeat` | Comment after 15 s without an event. It keeps proxies open and lets a client detect a dead stream (no frame for more than 30 s = reconnect). |
| `event: decision` | Full persisted decision payload. Unchanged since T-223: `trade-alarm.js` listens for it. |
| `event: change` | A small change hint (below). |
| `event: resync` | The server could not deliver every event to this client. Re-read everything once. |

Every `decision`, `change` and `resync` frame has an SSE `id: <epoch>-<seq>`:

- `epoch` is a random 8-hex id per Orchestrator process.
- `seq` is a process-wide counter that starts at 1 and increases by one per frame. It is the stream version.

## `change` data

```json
{"type": "new_idea", "ids": ["IDEA-ID"], "seq": 42, "epoch": "1a2b3c4d", "at": "2026-10-09T10:15:00.123+00:00",
 "schema": 1, "status": "ACTIVE"}
```

| Field | Always | Meaning |
|---|---|---|
| `type` | yes | One of the types below. |
| `ids` | yes | Affected ids, de-duplicated, at most 50. With more than 50, `ids` is `[]`, `truncated: true` and `count` is set: re-read the whole list. |
| `seq`, `epoch` | yes | Same values as the SSE id. |
| `at` | yes | Server UTC time of publication (after COMMIT). |
| `schema` | yes | `1`. A new field may be added without a bump. Removing or renaming a field bumps it. |
| extras | no | Small scalars only, listed per type. They are omitted when one transaction mixes values. |

| `type` | `ids` | Extras | Published when | Re-read |
|---|---|---|---|---|
| `new_idea` | idea ids | `status` | The live ideas pass stores an idea for the first time, including a T-361 successor | `/ideas`, `/monitor` |
| `idea_state_changed` | idea ids | `status` or `link_state` | A stored idea's status changes or it gains new events (stage moves), a withdrawal, or an idea-position link is created or changes state | `/ideas`, `/monitor` |
| `inbox_changed` | inbox `event_id`s | `status` | Any live inbox row is inserted, approved or rejected, lapsed, restored or migrated | `/inbox`, `/monitor` |
| `alert_raised` | inbox `event_id`s | `category` | A new inbox row that belongs in the alerts feed: status `ALERT_ONLY`, or category `TRADE` / `PERSONAL_TRADE`. This may be a superset of what the feed shows; the feed's tiering stays server side. | `/monitor`, `/alerts/history` |
| `alert_acked` | alert keys | `action` (`ACK` / `SNOOZE`) | `POST /alerts/ack` or `/alerts/snooze` committed | `/alerts/acks` |
| `position_changed` | Tracker `position_id` (or `trade_id`, or the `event_id`) | `category` | A Trade Tracker event was accepted (`POST /inbox/events`, `/inbox/personal-events`) | `/monitor`, personal positions |
| `decision_recorded` | `decision_id` | `decision`, `mode` | A decision cycle persisted a decision (the full payload follows as `event: decision`, just before) | `/history/latest` |
| `quote_freshness_changed` | | | Reserved, not emitted yet. Quote age keeps coming from the 1 s price poll; T-551 E2 is the price-streaming follow-up. | |
| `monitor_changed` | `<mode>:<segment or all>` | `version`, `built_at`, `segment` | T-1380: the one-writer `/monitor` snapshot was rebuilt (after a change hint while a screen is open, or a price refresh with an open position) and its version changed. The raw hints above no longer make screens re-read `/monitor`; this one does, and the read is served from the new snapshot. | `/monitor` |

## Alert ids (T-911)

One alert service (`orchestrator/alerts/`) creates every alert. Each alert has a stable `alert_id`
(`sha256(kind|subject|IST session)[:24]`); a repeat of the same alert in the same session is `alert_key = <alert_id>#n`.
Every alert carries `data_as_of`, `data_age_s`, `data_source` and `expires_at` (tier TTL from `config/alerts.yaml`,
`service.ttl_seconds` / `ttl_by_kind`). A repeat inside the kind's cooldown is stored as SUPPRESSED; an escalated or
critical alert always fires. `STOP_HIT` resolves an open `STOP_NEAR` for the same subject. Acknowledgements are stored
by `alert_id` (`POST /api/orchestrator/alerts/{alert_id}/ack`); old key-based acks were carried over. The open list is
`GET /api/orchestrator/alerts`; `/monitor` alerts carry the same ids.

Replay (`mode=replay`) stores never publish. Replay data stays out of the live stream.

## Ordering and delivery

1. Hints are published only after the SQLite transaction commits (`IdeaStore.connect()` / `Inbox.connect()` flush on
   COMMIT and drop on rollback). A client that re-reads on a hint always sees the change.
2. All hints from one transaction are coalesced into one event per type.
3. Every subscriber receives frames in `seq` order, without duplicates. `seq` can skip numbers for a client only through
   a `resync`.
4. Delivery is best effort and in memory. An Orchestrator restart loses the buffer: the new `epoch` turns any old
   Last-Event-ID into a `resync`.
5. Writers never wait for subscribers. Publishing takes a short thread lock (sequence, ring append, one
   `call_soon_threadsafe` per subscriber) and does no I/O. SQLite writers stay in their worker threads.

## Backpressure and resync

- Each subscriber has a bounded queue of 256 frames. When it fills (a slow or stalled client), the queue is cleared
  and replaced by one `resync`. Later frames are dropped until the client reads that `resync`, then delivery resumes.
  Nothing is buffered without bound and no writer is slowed down.
- Ring buffer: the last 256 frames. On reconnect with `Last-Event-ID`:
  - same epoch and every missed frame still in the ring: those frames are replayed in order, then the live stream
    continues;
  - same epoch and the id is current: nothing is replayed;
  - frames already left the ring: `resync` with `reason: "gap"`;
  - a different epoch (restart): `resync` with `reason: "restarted"`;
  - an unparsable id: `resync` with `reason: "bad_last_event_id"`.
- `resync` data is `{"type": "resync", "reason": "slow_consumer" | "gap" | "restarted" | "bad_last_event_id",
  "seq", "epoch", "at", "schema"}`. Its id is the current `seq`: everything up to it is covered by the client's
  re-read.

## Client rules (desk v2 after the rebuild, Next.js)

```js
const es = new EventSource('/mia-backend/orchestrator/api/orchestrator/events');   // one per browser: the hub's leader tab (T-1651: via the proxy)
es.addEventListener('change', e => { const c = JSON.parse(e.data); POLL.refreshNow(SOURCES[c.type]); });
es.addEventListener('resync', () => POLL.refreshAll());
es.onerror = () => { /* EventSource reconnects by itself with Last-Event-ID; keep the polls running */ };
```

- Map `type` to the endpoints in the table and debounce re-reads (for example 250 ms per endpoint). Never render from
  the hint itself.
- Keep the existing polls as the fallback. While the stream is healthy (a frame or heartbeat less than 30 s old), they
  may slow down (B-performance: monitor 30 s). When it is not, they go back to the normal cadence.
- Ignore unknown `type` values and unknown fields (forward compatible).
- Fresh versus stale stays the page's job: the hint only shortens the time to the next re-read.
