# Alert timeliness, Mon 26 Oct 2026 (live session)

Owner request (26 Oct, live): "check why our system is lagging in providing alerts on time; analyse each alert generated today".
Read-only investigation: copies of the live `orchestrator.sqlite3` and `tracker.sqlite3` (docker cp at 14:49:40 IST), the
decisions log (only since its last restart, 14:28), `GET /ideas/status`, `local-data/deploy-smoke/deploy-log.tsv`.
No code changed. Window covered: 09:15 to 14:49 IST (the rest of the session is not in this copy).

## Short answer

The alert service and the delivery to the screen are NOT the lag: an alert is saved in the same transaction as its
event (0.0 s for idea alerts, median 0.4 s for trade alerts) and the Desk showed it a median 2.6 s later (p90 6.3 s,
max 9.8 s, 67 alerts with a Desk "shown" mark; that includes the Desk's own 1.5 s mark debounce). Your own position
alerts from the trades service are on time (stop / trailing stop / targets: median 0.7-1.8 s from the tick).

All the lag is in the IDEAS service, BEFORE the alert exists: the time from the trigger bar's close to the idea event
being saved. Paper option-idea exits on 5-minute bars arrive 85-150 s after the bar close (this is the "late alerts up
to ~2.5 min" seen this morning), staged 1-minute ideas 17-72 s, equity 15-minute ideas 78-336 s. Three mechanisms, all
the same root: every idea decision waits in ONE Kite-history queue (2 requests/s, shared by the 1-minute fast pass
and the 5-minute slow pass), and the fast pass holds that queue for its first lane.

## How each delay was measured

| Step | Field | Source |
|---|---|---|
| origin, idea alerts | `idea_events.bar_time` = the trigger bar's CLOSE for every family (checked in code: `ideas/service.py` `_note_latency`, staged `bar.ts + 1 min`, intraday `bar.ts + bar length`) | orchestrator.sqlite3 |
| origin, own-position alerts | `personal_events.payload.quote_at` (Kite tick time, whole seconds) | tracker.sqlite3 |
| origin, fill-driven alerts (OPENED / CLOSED / ADDED, ENTRY_DETECTED) | the matching COMPLETE order's `broker_orders.last_update_at` (exchange time) | tracker.sqlite3 |
| origin, liquidity / desk checks | `alert_events.data_age_s` (age of the quote when the alert fired) | orchestrator.sqlite3 |
| saved | `idea_events.detected_at`, `personal_events.emitted_at` | both |
| alerted | `alert_events.at` for FIRED / REFIRED | orchestrator.sqlite3 |
| shown | first `alert_history_marks` SHOWN for the alert's event (posted by the Desk 1.5 s after it rendered the row) | orchestrator.sqlite3 |

172 FIRED / REFIRED alerts (test=0) from 09:22 to 14:49. 170 have an origin time; the 2 without one (MONITORING_FAILED
10:33, EARLY_EXIT_WARNING 10:51) are rule outputs with no market timestamp. Not counted as alerts: 331 events the
alert service marked NOT_ALERT (253 option ideas HELD_BACKTEST, 58 watchlist HELD_BACKTEST: on the Desk, no alert by
design) and 39 SUPPRESSED (cooldown / duplicates). Those are not late, they are not alerts.

## Distribution per alert kind (origin -> alerted, seconds)

All 170: median 4.1 s, p90 29.5 s, max 149.1 s; 2474 s in total.

| From | Kind | n | median s | p90 s | max s | n outside restart windows | median / max outside |
|---|---|---|---|---|---|---|---|
| ideas (option) | STOP_HIT | 1 | 115.2 | 115.2 | 115.2 | 0 | - |
| ideas (option) | TARGET_2_HIT | 3 | 85.8 | 93.6 | 95.5 | 3 | 85.8 / 95.5 |
| ideas (option) | TARGET_3_HIT | 1 | 85.8 | 85.8 | 85.8 | 1 | 85.8 / 85.8 |
| ideas (stock) | NEW_IDEA | 2 | 77.8 | 87.8 | 90.3 | 2 | 77.8 / 90.3 |
| ideas (option) | TRAILING_STOP_HIT | 4 | 60.5 | 130.7 | 149.1 | 3 | 33.5 / 87.6 |
| links | ENTRY_AGAINST_EVIDENCE | 1 | 32.0 | 32.0 | 32.0 | 0 | - |
| ideas (option) | NEW_IDEA | 1 | 27.1 | 27.1 | 27.1 | 1 | 27.1 / 27.1 |
| ideas (option) | TARGET_1_HIT | 1 | 25.7 | 25.7 | 25.7 | 1 | 25.7 / 25.7 |
| ideas (option) | STOP_TRAILED | 1 | 23.1 | 23.1 | 23.1 | 1 | 23.1 / 23.1 |
| ideas (option) | IDEA | 4 | 23.0 | 29.4 | 31.1 | 3 | 20.5 / 25.5 |
| ideas (option) | ACTIVATED | 3 | 22.5 | 24.9 | 25.5 | 2 | 23.0 / 25.5 |
| ideas (option) | APPROACHING | 26 | 18.5 | 65.6 | 72.2 | 22 | 16.9 / 65.4 |
| links | ENTRY_DETECTED | 11 | 16.6 | 27.3 | 29.3 | 7 | 18.0 / 27.3 |
| ideas (option) | SIGNAL_INVALIDATED | 1 | 16.4 | 16.4 | 16.4 | 0 | - |
| trades | STOP_NEAR | 1 | 11.0 | 11.0 | 11.0 | 1 | 11.0 / 11.0 |
| liquidity watch | LIQUIDITY_IMPROVED | 8 | 10.7 | 23.4 | 28.6 | 5 | 20.0 / 28.6 |
| liquidity watch | LIQUIDITY_WORSENED | 16 | 5.3 | 15.9 | 23.5 | 12 | 7.0 / 23.5 |
| trades | PERSONAL_OPENED | 24 | 3.6 | 5.6 | 6.3 | 17 | 3.2 / 6.1 |
| trades | POSITION_ADDED | 3 | 3.4 | 3.7 | 3.8 | 3 | 3.4 / 3.8 |
| desk check | STOP_APPROACHING | 7 | 2.8 | 3.1 | 3.2 | 5 | 0.8 / 3.2 |
| trades | PERSONAL_CLOSED | 22 | 2.7 | 3.6 | 4.3 | 16 | 2.5 / 3.9 |
| trades | STOP_HIT | 4 | 1.8 | 7.6 | 9.9 | 4 | 1.8 / 9.9 |
| desk check | TARGET_APPROACHING | 2 | 1.5 | 1.5 | 1.5 | 1 | 1.5 / 1.5 |
| trades | TRAILING_STOP_HIT | 5 | 1.0 | 2.2 | 2.8 | 5 | 1.0 / 2.8 |
| trades | TRAIL_MOVED | 11 | 0.9 | 3.7 | 4.8 | 8 | 0.9 / 3.7 |
| trades | TARGET_2_HIT | 1 | 0.8 | 0.8 | 0.8 | 1 | 0.8 / 0.8 |
| trades | TARGET_1_HIT | 6 | 0.7 | 2.5 | 3.7 | 5 | 0.7 / 3.7 |

Same reading for EVERY live idea event today (386, including the ones that only reach the Desk lists and raise no
alert), bar close -> saved: staged breakout entries median 18.6 s / p90 52 s / max 101 s (105 events); staged breakdown
entries 28.9 / 85 / 950 s (70); staged exits (stop trailed, targets, stops) 7-30 s median, max 73 s; intraday 5-minute
exits (targets, stops, trailing) 83-95 s median, max 229 s; intraday entries 27-110 s; equity PULLBACK entries
90 / 287 / 336 s. By hour the staged median grows from 13 s (09h) to 32 s (12h-14h): more ideas are open and each pass
has more contracts to fetch.

## Root causes, ranked by seconds lost

Seconds lost = origin -> alerted minus a floor (5 s bar settle for bar rules, 3 s for the 30 s workers, 1 s for ticks),
summed over today's alerts. Restart windows are counted under the mechanism that ran (see the restart section).

| Rank | Cause | Alerts | Seconds lost | Per alert |
|---|---|---|---|---|
| 1 | C2 staged option ideas (1-minute bars): fast pass queue on Kite history | 37 | 724 | 17-72 s |
| 2 | C1 intraday option ideas (5-minute bars): exits and entries decided only by the slow pass | 9 | 719 | 84-150 s (worst per alert) |
| 3 | C5 linking a new position to its idea only on the 30 s early-exit worker | 12 | 178 | 17-32 s |
| 4 | C6 liquidity / desk checks: quote age on the 30 s monitor cadence | 33 | 155 | 2-29 s |
| 5 | C3 equity ideas (15-minute bars): slow pass equity sweep | 2 | 146 (and 336 s on a Desk-only idea) | 78-90 s |
| 6 | C7 trades service tick / fill -> event | 77 | 133 | 0.7-3.6 s, on time |
| - | C4 staged symbol missed by the quote screen, caught by the 15 min cold refresh | 0 alerts, 4 Desk events | - | 105-950 s |

C1 and C2 have one root: every idea decision waits in ONE Kite-history queue (2 requests/s), shared by the 1-minute
fast pass and the 5-minute slow pass, and the fast pass holds that queue for itself during its first lane. The option
contracts it fetches are already streamed by the signal engine but not read from there.

### C2. Staged 1-minute ideas wait in the fast pass queue

Evidence: APPROACHING 26 alerts median 18.5 s, p90 65.6 s, max 72.2 s (DABUR / GODREJCP 10:41:12); IDEA median 23 s,
ACTIVATED 22.5 s. Status read at 14:52: last fast pass 48.9 s, armed lane 28.4 s, 79 armed symbols, 78 history calls in
the pass. The fast pass starts 5 s after each 1-minute close (`mia/orchestrator/ideas/service.py` ~L1945
`next_bar_close + bar_settle_s`) and works through the armed lane symbol by symbol (`_fast_lanes` L1576, least recently
checked first); an idea is saved when its chunk is simulated, so its delay is its place in the queue. The queue is long
because each option contract's 1-minute premium bars come from Kite history (`mia/config/ideas.yaml` L346
`option_bars_source: kite_history`; `mia/orchestrator/bar_source.py` L88) at 2 req/s (`service.py` L288
`IDEAS_KITE_HISTORY_RPS` default 2.0), while the underlying bars already come from the engine (`engine_served` 4149 of
4474 reads). The status read shows `stream_leases` 82 contracts leased into the engine, yet `option_engine_served 0` and
`option_history_reads 1949` (since 14:28).

Fix (no code here):
1. Turn on `option_bars_source: stream` (built behind the switch in T-1552) after its replay proof, so the fast pass reads
   the leased contracts' 1-minute bars from the engine instead of Kite history. This removes almost all fast-pass history
   calls; expected staged delay ~5-10 s regardless of how many ideas are open.
2. Kite documents the historical endpoint at 3 req/s ("Historical candle: 3req/second",
   https://kite.trade/docs/connect/v3/exceptions/ , retrieved 26 Oct 2026); the code runs 2.0/s as a margin. Raising it
   needs the shared `kite-limiter` budget checked (the same API key serves the NIFTY pipeline and market-data), so it is
   an owner decision, not a silent change.
3. In the armed lane, put the symbols whose live quote is within `hot_atr` of the trigger first (today: least recently
   checked first).

### C1. Intraday option exits wait for the 5-minute slow pass (worst per alert)

Evidence: BANDHANBNK T2 + T3 (bar 09:25) alerted 09:26:25 = 85.8 s; YESBANK T2 95.5 s; CDSL T2 84.4 s; YESBANK trailing stop
87.6 s; SOLARINDS stop 115.2 s (11:46, hotfix window); NBCC trailing stop 149.1 s (10:37, 10:33 full deploy). Outside the
restart windows every 5-minute exit lands at 84-96 s, the slow pass's shape, not random. The decisions log shows each slow
pass using its whole budget, 150-153 s, for only 63-89 history calls (well under 2/s: it waits on the shared limiter).
This is the "late alerts up to ~2.5 min" seen this morning.

Why: `service.py` `_slow_pass` (L957-1040). The slow loop starts 5 s after each 5-minute close (`ideas/pacing.py` L100-102
`slow_interval_s` 300, `bar_settle_s` 5). At that same second the fast pass starts, and its armed lane takes the limiter
for itself (`service.py` L1772 `with self.limiter.hold()`, 28.4 s measured). The slow pass then runs the urgent equity
head, and the option lane shares the 2 req/s limiter with the rest of the equity sweep; each ACTIVE intraday idea needs
a Kite history top-up of its contract's 5-minute premium bars before `simulate_options` can see the exit (T-1340 fix).
The stop watch (T-939 / T-1340, `_stop_watch` L1493) only moves a crossed idea to the front of the option lane; it does
not decide. Beyond the 85 s, the rule itself is a 5-minute close rule: a stop crossed at 09:20:30 is decided on the 09:25
close, up to 5 more minutes by rule design (not counted above).

Fix (no code here):
1. The same `option_bars_source: stream` switch: read the contract's 1-minute engine bars, resample to 5 minutes with the
   existing `bar_source` resampler, and evaluate exits in the seconds after the close with no Kite call.
2. Until then: in the slow pass, top up and simulate the ACTIVE intraday ideas FIRST (before the equity head; a handful
   of calls), and let the fast pass's armed lane yield the limiter to them on a 5-minute close. Expected 85 s -> ~10-15 s.

### C5. ENTRY_DETECTED / ENTRY_AGAINST_EVIDENCE: 30 s link worker

Evidence: fill -> ENTRY_DETECTED median 16.6 s, max 29.3 s (BANKINDIA fill 09:49:51, alert 09:50:17); ENTRY_AGAINST_EVIDENCE
HDFCBANK 32 s; the same fills raised PERSONAL_OPENED in 3-6 s. The link is made only by the early-exit worker pass
(`mia/orchestrator/ideas/monitor.py` L1413, `mia/config/early_exit.yaml` L16 `worker_interval_seconds: 30`; alert written
in `ideas/store.py` L1874). Fix: run the auto-link step when the trades service's PERSONAL_OPENED / POSITION_ADDED
reaches decisions (the event already arrives), keep the 30 s pass as the safety net. Expected 17 s -> ~3 s.

### C6. Liquidity watch and desk checks: quote age

LIQUIDITY_WORSENED median 5.3 s (max 23.5 s), LIQUIDITY_IMPROVED 10.7 s (max 28.6 s), STOP_APPROACHING 2.8 s. The number is
the age of the quote the monitor worker used (`ideas/monitor.py` L1398, 30 s worker). Small; evaluate on the stream tick
for leased contracts once C1, C2 and C5 are done.

### C3. Equity 15-minute ideas: slow pass equity sweep

Two STOCK NEW_IDEA alerts at 77.8 s and 90.3 s; SHREEJISPG PULLBACK NEW_IDEA (Desk only) 335.6 s at 14:35, the first slow
pass after the 14:28 restart (the warm start `_day_ready` runs inside that first pass). The urgent equity sweep is
201-228 symbols on the shared limiter (`_slow_pass` L1004-1025). Fix: build the watchlist's 15-minute bars from the
engine's 1-minute bars (the `ORCHESTRATOR_UNDERLYING_BARS=engine` path, `bar_source.py` L61) so the sweep makes no
history calls, and after a restart finish the warm start before the first bar close instead of inside the first pass.

### C4. Staged symbol missed by the quote screen (Desk only today, the biggest single delays)

LICI APPROACHING bar 12:50 saved 13:05:49 (950 s); SUZLON IDEA + ACTIVATED bar 12:50 saved 12:55:18 (319 s); LTM / TCS IDEA
105 s. A symbol the per-pass quote screen does not show near its level (`pacing.py` L106 `hot_atr` 0.25) is re-checked
only by the screen lane (which stops at the next bar close) or the cold safety net every 15 minutes (L107
`cold_refresh_s` 900). None were alerts today (held / watch only), but the same path can delay an entry alert.
Fix: screen against the closed bar's high / low rather than the price 5 s after the close, and use a short cold refresh
for symbols that already have a staged watch open.

### C7. Trades service (own positions): on time

STOP_HIT median 1.8 s, TRAILING_STOP_HIT 1.0 s, TARGET_1_HIT 0.7 s, TRAIL_MOVED 0.9 s from the Kite tick; tracker event ->
decisions alert median 0.4 s, max 5.0 s. The two ~10 s cases (TATACONSUM STOP_NEAR 10:08:43, IREDA STOP_HIT 10:45:11) are
`KITE_WS_TICK_LAST`: the contract's last trade was ~10 s old (illiquid strike), not system lag. OPENED / CLOSED from
the exchange fill: median 3.6 s / 2.7 s (positions poll). All 81 tracker events today reached the alert service
(77 fired, 3 refreshed, 1 suppressed by cooldown). T-939's target (one quote cycle) holds for own positions.

## Delivery (alerted -> on screen)

Not a cause. The alert commit publishes a change hint on the event stream (`mia/orchestrator/events.py` `flush` after
COMMIT) and the browser re-reads `/alerts/history` at once (`mia/web/lib/desk-logic/desk-poll.js` CHANGE_PATHS).
Measured alerted -> Desk SHOWN mark: median 2.6 s, p90 6.3 s, max 9.8 s (67 alerts with a mark, including the Desk's
1.5 s mark debounce; info-tier alerts are not marked). With the stream down a page falls back to the 15 s alert poll
(`mia/web/components/alerts-global/model.js` ALERTS_POLL_MS); with the stream open a lost hint is covered by the 120 s
safety poll (`PUSH_SAFETY_MS`), a worst case not seen today. Owner acknowledgements came 4.6-31.6 s after the alert for
the ones acted on at once.

## Restart windows today (flagged in the table)

From `local-data/deploy-smoke/deploy-log.tsv` (deploy start -> done, flagged until 3 min after): 10:33:42-10:39:20 full
deploy febb5b00; decisions hotfixes 11:44:40-11:49:39 (4d4b690f), 11:52:44-11:57:43 (24eba0de), 12:07:43-12:12:47
(a6a8d330), 12:22:02-12:27:06 (8c3aa4a7); release 14:06:20-14:11:47 (167f62ee, all services); decisions hotfixes
14:19:38-14:24:38 (cdf2ea02) and 14:28:12-14:33:12 (8ecb8225; container created 14:28:06). The decisions service
restarted 8 times in session, not 3.

What was different: alerts in those windows were not much slower (41 alerts, same mechanisms; the worst were NBCC 149 s at
10:37 and SOLARINDS 115 s at 11:46, both C1 exits on a slow pass with a cold start). No tracker event was lost (all 81
reached the alert service), and the 14:06 release restarted trades too (14:05:58) with PERSONAL_OPENED / CLOSED still at
3.6-4.3 s. The visible costs of a restart: the first slow pass includes the warm start (SHREEJISPG 336 s at 14:35); the
in-memory timeliness block resets (so `/ideas/status` now only covers since 14:28: 8 events, p50 68.5 s, max 335.6 s);
and the decisions log before 14:28 is gone (`docker logs` keeps only the current container). Proposals: no decisions
hotfix in the first 3 minutes after a 5-minute close; compute the timeliness reading from `idea_events`
(`bar_time` / `detected_at`) instead of memory, so it survives restarts.

## Other findings (not delays of today's alerts)

- Three intraday exits of 23 Oct ideas (RBLBANK STOP_TRAILED bar 23 Oct 11:05, YESBANK TARGET_1_HIT 13:20, BEL
  TRAILING_STOP_HIT 13:45) were saved today at 09:16:48-09:17:10, 2.8 days after their bars: the morning catch-up of
  carried intraday ideas. Not alerted (the first alert today was 09:22), but they sit in today's Desk history.
- `/ideas/status` `staged_lane` is null while the fast pass reports `fast_armed` 79.

## Per-alert table

Delay = origin -> alerted. Saved = idea event / tracker event stored. Shown = first Desk SHOWN mark (- = info tier or no
Desk open). Origin of fill-driven alerts is the exchange fill time; of liquidity / desk checks the quote time.
Cause codes as above.

| # | Alerted (IST) | Symbol | Kind | From | Origin (bar close / tick / fill) | Saved | Alerted | Shown on Desk | Delay s (origin->alerted) | Step that ate the time | Restart window |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 09:22:23 | NIFTY  | PERSONAL_OPENED | trades | 09:22:20 | 09:22:22 | 09:22:23 | - | 3.6 | tick/fill -> tracker event: C7 tracker |  |
| 2 | 09:25:05 | NIFTY (STAGED_BREAKDOWN) | APPROACHING | ideas (option) | 09:25:00 | 09:25:05 | 09:25:05 | - | 5.4 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 3 | 09:26:25 | BANDHANBNK (INTRADAY_BREAKDOWN) | TARGET_2_HIT | ideas (option) | 09:25:00 | 09:26:25 | 09:26:25 | - | 85.8 | bar close -> idea saved (detection): C1 slow 5m pass |  |
| 4 | 09:26:25 | BANDHANBNK (INTRADAY_BREAKDOWN) | TARGET_3_HIT | ideas (option) | 09:25:00 | 09:26:25 | 09:26:25 | - | 85.8 | bar close -> idea saved (detection): C1 slow 5m pass |  |
| 5 | 09:26:35 | YESBANK (INTRADAY_BREAKDOWN) | TARGET_2_HIT | ideas (option) | 09:25:00 | 09:26:35 | 09:26:35 | - | 95.5 | bar close -> idea saved (detection): C1 slow 5m pass |  |
| 6 | 09:31:24 | CDSL (INTRADAY_BREAKDOWN) | TARGET_2_HIT | ideas (option) | 09:30:00 | 09:31:24 | 09:31:24 | - | 84.4 | bar close -> idea saved (detection): C1 slow 5m pass |  |
| 7 | 09:31:27 | YESBANK (INTRADAY_BREAKDOWN) | TRAILING_STOP_HIT | ideas (option) | 09:30:00 | 09:31:27 | 09:31:27 | - | 87.6 | bar close -> idea saved (detection): C1 slow 5m pass |  |
| 8 | 09:40:05 | JUBLFOOD (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 09:40:00 | 09:40:05 | 09:40:05 | - | 5.3 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 9 | 09:41:05 | SHREECEM (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 09:40:00 | 09:41:05 | 09:41:05 | - | 65.4 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 10 | 09:42:27 | NIFTY  | PERSONAL_CLOSED | trades | 09:42:24 | 09:42:27 | 09:42:27 | - | 3.5 | tick/fill -> tracker event: C7 tracker |  |
| 11 | 09:46:30 | GRWRHITECH (PULLBACK) | NEW_IDEA | ideas (stock) | 09:45:00 | 09:46:30 | 09:46:30 | 09:46:40 | 90.3 | bar close -> idea saved (detection): C3 equity sweep |  |
| 12 | 09:49:51 | BANKINDIA  | PERSONAL_OPENED | trades | 09:49:51 | 09:49:51 | 09:49:51 | - | 0.9 | tracker event -> alert (HTTP hop): C7 tracker |  |
| 13 | 09:50:13 | MFSL (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 09:50:00 | 09:50:13 | 09:50:13 | - | 13.4 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 14 | 09:50:17 | BANKINDIA  | ENTRY_DETECTED | links | 09:49:51 | - | 09:50:17 | 09:50:19 | 26.8 | fill -> link pass: C5 30 s link worker |  |
| 15 | 09:50:33 | CDSL (INTRADAY_BREAKDOWN) | TRAILING_STOP_HIT | ideas (option) | 09:50:00 | 09:50:33 | 09:50:33 | - | 33.5 | bar close -> idea saved (detection): C1 slow 5m pass |  |
| 16 | 09:50:48 | BANKINDIA  | LIQUIDITY_WORSENED | liquidity watch | 09:50:46 | - | 09:50:48 | 09:50:50 | 2.2 | quote -> monitor check: C6 quote age |  |
| 17 | 09:52:27 | ASIANPAINT  | PERSONAL_OPENED | trades | 09:52:25 | 09:52:26 | 09:52:27 | - | 2.3 | tick/fill -> tracker event: C7 tracker |  |
| 18 | 09:52:50 | ASIANPAINT  | LIQUIDITY_WORSENED | liquidity watch | 09:52:41 | - | 09:52:50 | 09:52:52 | 8.9 | quote -> monitor check: C6 quote age |  |
| 19 | 09:52:50 | ASIANPAINT  | ENTRY_DETECTED | links | 09:52:25 | - | 09:52:50 | 09:52:52 | 25.9 | fill -> link pass: C5 30 s link worker |  |
| 20 | 09:53:52 | BANKINDIA  | STOP_HIT | trades | 09:53:52 | 09:53:52 | 09:53:52 | 09:53:55 | 0.9 | tick/fill -> tracker event: C7 tracker |  |
| 21 | 09:53:54 | BANKINDIA  | PERSONAL_CLOSED | trades | 09:53:54 | 09:53:54 | 09:53:54 | - | 0.4 | tracker event -> alert (HTTP hop): C7 tracker |  |
| 22 | 09:54:27 | ASIANPAINT  | STOP_APPROACHING | desk check | 09:54:24 | - | 09:54:27 | - | 3.2 | quote -> monitor check: C6 quote age |  |
| 23 | 09:54:37 | ASIANPAINT  | PERSONAL_CLOSED | trades | 09:54:35 | 09:54:37 | 09:54:37 | - | 2.7 | tick/fill -> tracker event: C7 tracker |  |
| 24 | 09:55:13 | POLICYBZR (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 09:55:00 | 09:55:13 | 09:55:13 | - | 13.1 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 25 | 09:55:44 | NIFTY  | PERSONAL_OPENED | trades | 09:55:43 | 09:55:43 | 09:55:44 | - | 1.1 | tracker event -> alert (HTTP hop): C7 tracker |  |
| 26 | 09:57:17 | NIFTY  | TRAIL_MOVED | trades | 09:57:17 | 09:57:17 | 09:57:17 | 09:57:20 | 0.6 | tick/fill -> tracker event: C7 tracker |  |
| 27 | 09:57:44 | NIFTY  | TARGET_1_HIT | trades | 09:57:44 | 09:57:44 | 09:57:44 | 09:57:46 | 0.4 | tick/fill -> tracker event: C7 tracker |  |
| 28 | 09:58:20 | NIFTY  | PERSONAL_CLOSED | trades | 09:58:17 | 09:58:19 | 09:58:20 | - | 3.2 | tick/fill -> tracker event: C7 tracker |  |
| 29 | 09:58:30 | NIFTY  | PERSONAL_OPENED | trades | 09:58:27 | 09:58:30 | 09:58:30 | - | 3.4 | tick/fill -> tracker event: C7 tracker |  |
| 30 | 10:00:13 | SUNPHARMA (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:00:00 | 10:00:13 | 10:00:13 | - | 13.3 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 31 | 10:00:13 | RADICO (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:00:00 | 10:00:13 | 10:00:13 | - | 13.3 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 32 | 10:00:13 | PIDILITIND (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:00:00 | 10:00:13 | 10:00:13 | - | 13.8 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 33 | 10:00:15 | EICHERMOT (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:00:00 | 10:00:15 | 10:00:15 | - | 15.5 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 34 | 10:01:09 | NIFTY  | PERSONAL_CLOSED | trades | 10:01:08 | 10:01:09 | 10:01:09 | - | 2.0 | tick/fill -> tracker event: C7 tracker |  |
| 35 | 10:05:16 | INDUSTOWER (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:05:00 | 10:05:16 | 10:05:16 | - | 16.4 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 36 | 10:05:16 | CUMMINSIND (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:05:00 | 10:05:16 | 10:05:16 | - | 16.9 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 37 | 10:05:16 | IDEA (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:05:00 | 10:05:16 | 10:05:16 | - | 16.9 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 38 | 10:08:12 | TATACONSUM  | PERSONAL_OPENED | trades | 10:08:12 | 10:08:12 | 10:08:12 | - | 0.8 | tick/fill -> tracker event: C7 tracker |  |
| 39 | 10:08:26 | TATACONSUM  | LIQUIDITY_WORSENED | liquidity watch | 10:08:11 | - | 10:08:26 | 10:08:28 | 14.5 | quote -> monitor check: C6 quote age |  |
| 40 | 10:08:26 | TATACONSUM  | ENTRY_DETECTED | links | 10:08:12 | - | 10:08:26 | 10:08:28 | 14.6 | fill -> link pass: C5 30 s link worker |  |
| 41 | 10:08:43 | TATACONSUM  | STOP_NEAR | trades | 10:08:32 | 10:08:42 | 10:08:43 | 10:08:45 | 11.0 | tick/fill -> tracker event: C7 tracker |  |
| 42 | 10:10:18 | RELIANCE (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:10:00 | 10:10:18 | 10:10:18 | - | 18.5 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 43 | 10:10:18 | BAJAJ-AUTO (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:10:00 | 10:10:18 | 10:10:18 | - | 18.5 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 44 | 10:10:18 | ADANIPORTS (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:10:00 | 10:10:18 | 10:10:18 | - | 18.5 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 45 | 10:10:19 | LAURUSLABS (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:10:00 | 10:10:19 | 10:10:19 | - | 19.5 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 46 | 10:10:20 | ONGC (STAGED_BREAKOUT) | IDEA | ideas (option) | 10:10:00 | 10:10:20 | 10:10:20 | - | 20.5 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 47 | 10:10:20 | ONGC (STAGED_BREAKOUT) | ACTIVATED | ideas (option) | 10:10:00 | 10:10:20 | 10:10:20 | 10:10:29 | 20.5 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 48 | 10:10:27 | CIPLA (INTRADAY_BREAKOUT) | NEW_IDEA | ideas (option) | 10:10:00 | 10:10:27 | 10:10:27 | - | 27.1 | bar close -> idea saved (detection): C1 slow 5m pass |  |
| 49 | 10:11:27 | POWERGRID  | PERSONAL_OPENED | trades | 10:11:24 | 10:11:27 | 10:11:27 | - | 3.8 | tick/fill -> tracker event: C7 tracker |  |
| 50 | 10:11:31 | POWERGRID  | LIQUIDITY_WORSENED | liquidity watch | 10:11:24 | - | 10:11:31 | 10:11:35 | 7.4 | quote -> monitor check: C6 quote age |  |
| 51 | 10:11:31 | POWERGRID  | ENTRY_DETECTED | links | 10:11:24 | - | 10:11:31 | 10:11:33 | 7.5 | fill -> link pass: C5 30 s link worker |  |
| 52 | 10:12:51 | KOTAKBANK  | PERSONAL_OPENED | trades | 10:12:50 | 10:12:50 | 10:12:51 | - | 1.5 | tracker event -> alert (HTTP hop): C7 tracker |  |
| 53 | 10:13:08 | KOTAKBANK  | ENTRY_DETECTED | links | 10:12:50 | - | 10:13:08 | 10:13:10 | 18.0 | fill -> link pass: C5 30 s link worker |  |
| 54 | 10:14:17 | SONACOMS (STAGED_BREAKOUT) | IDEA | ideas (option) | 10:14:00 | 10:14:17 | 10:14:17 | - | 17.3 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 55 | 10:14:50 | KOTAKBANK  | TRAIL_MOVED | trades | 10:14:50 | 10:14:50 | 10:14:50 | 10:14:52 | 0.4 | tick/fill -> tracker event: C7 tracker |  |
| 56 | 10:15:25 | UNOMINDA (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:15:00 | 10:15:25 | 10:15:25 | - | 25.2 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 57 | 10:21:17 | TATACONSUM  | TRAIL_MOVED | trades | 10:21:17 | 10:21:17 | 10:21:17 | 10:21:20 | 0.9 | tick/fill -> tracker event: C7 tracker |  |
| 58 | 10:24:22 | POWERGRID  | LIQUIDITY_IMPROVED | liquidity watch | 10:23:53 | - | 10:24:22 | 10:24:26 | 28.6 | quote -> monitor check: C6 quote age |  |
| 59 | 10:25:25 | KOTAKBANK  | STOP_APPROACHING | desk check | 10:25:22 | - | 10:25:25 | - | 3.1 | quote -> monitor check: C6 quote age |  |
| 60 | 10:25:54 | TATACONSUM  | TARGET_1_HIT | trades | 10:25:54 | 10:25:54 | 10:25:54 | 10:25:57 | 0.7 | tick/fill -> tracker event: C7 tracker |  |
| 61 | 10:26:57 | KOTAKBANK  | TRAILING_STOP_HIT | trades | 10:26:57 | 10:26:57 | 10:26:57 | 10:27:00 | 0.8 | tick/fill -> tracker event: C7 tracker |  |
| 62 | 10:27:00 | KOTAKBANK  | PERSONAL_CLOSED | trades | 10:26:58 | 10:27:00 | 10:27:00 | - | 2.6 | tick/fill -> tracker event: C7 tracker |  |
| 63 | 10:28:23 | ONGC (STAGED_BREAKOUT) | STOP_TRAILED | ideas (option) | 10:28:00 | 10:28:23 | 10:28:23 | - | 23.1 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 64 | 10:32:25 | ONGC (STAGED_BREAKOUT) | TARGET_1_HIT | ideas (option) | 10:32:00 | 10:32:25 | 10:32:25 | - | 25.7 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 65 | 10:32:26 | TATACONSUM  | PERSONAL_CLOSED | trades | 10:32:24 | 10:32:26 | 10:32:26 | - | 3.0 | tick/fill -> tracker event: C7 tracker |  |
| 66 | 10:33:16 |   | MONITORING_FAILED | monitor | - | - | 10:33:16 | - | - | -: no origin time recorded |  |
| 67 | 10:33:52 | LT  | ENTRY_DETECTED | links | 10:33:49 | - | 10:33:52 | 10:33:57 | 3.7 | fill -> link pass: - | full deploy febb5b00 |
| 68 | 10:33:54 | LT  | PERSONAL_OPENED | trades | 10:33:49 | 10:33:51 | 10:33:54 | - | 5.7 | tracker event -> alert (HTTP hop): - | full deploy febb5b00 |
| 69 | 10:36:05 | MCX (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:35:00 | 10:36:05 | 10:36:05 | - | 65.8 | bar close -> idea saved (detection): - | full deploy febb5b00 |
| 70 | 10:37:29 | NBCC (INTRADAY_BREAKDOWN) | TRAILING_STOP_HIT | ideas (option) | 10:35:00 | 10:37:29 | 10:37:29 | - | 149.1 | bar close -> idea saved (detection): - | full deploy febb5b00 |
| 71 | 10:39:02 | POWERGRID  | PERSONAL_CLOSED | trades | 10:38:59 | 10:39:01 | 10:39:02 | - | 3.1 | tick/fill -> tracker event: - | full deploy febb5b00 |
| 72 | 10:40:04 | AUBANK  | ENTRY_DETECTED | links | 10:39:59 | - | 10:40:04 | 10:40:06 | 5.5 | fill -> link pass: - | full deploy febb5b00 |
| 73 | 10:40:04 | AUBANK  | PERSONAL_OPENED | trades | 10:39:59 | 10:40:01 | 10:40:04 | - | 5.5 | tick/fill -> tracker event: - | full deploy febb5b00 |
| 74 | 10:40:27 | POLICYBZR (STAGED_BREAKDOWN) | APPROACHING | ideas (option) | 10:40:00 | 10:40:27 | 10:40:27 | - | 27.4 | bar close -> idea saved (detection): - | full deploy febb5b00 |
| 75 | 10:41:12 | DABUR (STAGED_BREAKDOWN) | APPROACHING | ideas (option) | 10:40:00 | 10:41:12 | 10:41:12 | - | 72.2 | bar close -> idea saved (detection): - | full deploy febb5b00 |
| 76 | 10:41:12 | GODREJCP (STAGED_BREAKDOWN) | APPROACHING | ideas (option) | 10:40:00 | 10:41:12 | 10:41:12 | - | 72.2 | bar close -> idea saved (detection): - | full deploy febb5b00 |
| 77 | 10:41:43 | AUBANK  | LIQUIDITY_WORSENED | liquidity watch | 10:41:41 | - | 10:41:43 | 10:41:45 | 2.2 | quote -> monitor check: - | full deploy febb5b00 |
| 78 | 10:44:32 | IREDA  | PERSONAL_OPENED | trades | 10:44:26 | 10:44:29 | 10:44:32 | - | 6.1 | tick/fill -> tracker event: C7 tracker |  |
| 79 | 10:44:53 | IREDA  | ENTRY_DETECTED | links | 10:44:26 | - | 10:44:53 | 10:44:55 | 27.3 | fill -> link pass: C5 30 s link worker |  |
| 80 | 10:45:11 | IREDA  | STOP_HIT | trades | 10:45:02 | 10:45:11 | 10:45:11 | 10:45:14 | 9.9 | tick/fill -> tracker event: C7 tracker |  |
| 81 | 10:45:24 | AUBANK  | LIQUIDITY_IMPROVED | liquidity watch | 10:45:02 | - | 10:45:24 | 10:45:27 | 21.2 | quote -> monitor check: C6 quote age |  |
| 82 | 10:46:05 | SGMART (PULLBACK) | NEW_IDEA | ideas (stock) | 10:45:00 | 10:46:05 | 10:46:05 | 10:46:09 | 65.4 | bar close -> idea saved (detection): C3 equity sweep |  |
| 83 | 10:46:53 | NIFTY  | PERSONAL_OPENED | trades | 10:46:48 | 10:46:51 | 10:46:53 | - | 5.4 | tick/fill -> tracker event: C7 tracker |  |
| 84 | 10:47:09 | ONGC (STAGED_BREAKOUT) | TRAILING_STOP_HIT | ideas (option) | 10:47:00 | 10:47:09 | 10:47:09 | - | 9.1 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 85 | 10:48:29 | IREDA  | LIQUIDITY_WORSENED | liquidity watch | 10:48:22 | - | 10:48:29 | 10:48:32 | 7.0 | quote -> monitor check: C6 quote age |  |
| 86 | 10:49:54 | AUBANK  | TRAIL_MOVED | trades | 10:49:54 | 10:49:54 | 10:49:54 | 10:49:57 | 0.7 | tick/fill -> tracker event: C7 tracker |  |
| 87 | 10:50:13 | NIFTY  | TRAIL_MOVED | trades | 10:50:13 | 10:50:13 | 10:50:13 | 10:50:16 | 1.0 | tick/fill -> tracker event: C7 tracker |  |
| 88 | 10:51:03 | IREDA  | EARLY_EXIT_WARNING | early exit | - | - | 10:51:03 | 10:51:07 | - | -: no origin time recorded |  |
| 89 | 10:51:04 | AUBANK  | TARGET_1_HIT | trades | 10:51:04 | 10:51:04 | 10:51:04 | 10:51:07 | 0.7 | tick/fill -> tracker event: C7 tracker |  |
| 90 | 10:52:57 | AUBANK  | PERSONAL_CLOSED | trades | 10:52:54 | 10:52:57 | 10:52:57 | - | 3.9 | tick/fill -> tracker event: C7 tracker |  |
| 91 | 10:55:26 | NYKAA (STAGED_BREAKOUT) | APPROACHING | ideas (option) | 10:55:00 | 10:55:26 | 10:55:26 | - | 26.2 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 92 | 10:56:52 | IREDA  | LIQUIDITY_IMPROVED | liquidity watch | 10:56:32 | - | 10:56:52 | 10:56:55 | 20.0 | quote -> monitor check: C6 quote age |  |
| 93 | 11:00:26 | CGPOWER  | PERSONAL_OPENED | trades | 11:00:23 | 11:00:25 | 11:00:26 | - | 3.2 | tick/fill -> tracker event: C7 tracker |  |
| 94 | 11:00:29 | CGPOWER  | LIQUIDITY_WORSENED | liquidity watch | 11:00:23 | - | 11:00:29 | 11:00:34 | 6.9 | quote -> monitor check: C6 quote age |  |
| 95 | 11:00:30 | CGPOWER  | ENTRY_DETECTED | links | 11:00:23 | - | 11:00:30 | 11:00:32 | 7.1 | fill -> link pass: C5 30 s link worker |  |
| 96 | 11:05:51 | NIFTY  | STOP_APPROACHING | desk check | 11:05:51 | - | 11:05:51 | - | 0.3 | quote -> monitor check: C6 quote age |  |
| 97 | 11:06:55 | NIFTY  | TRAILING_STOP_HIT | trades | 11:06:55 | 11:06:55 | 11:06:55 | 11:06:58 | 0.8 | tick/fill -> tracker event: C7 tracker |  |
| 98 | 11:07:05 | NIFTY  | PERSONAL_CLOSED | trades | 11:07:02 | 11:07:05 | 11:07:05 | - | 3.6 | tick/fill -> tracker event: C7 tracker |  |
| 99 | 11:08:24 | NIFTY  | PERSONAL_OPENED | trades | 11:08:20 | 11:08:23 | 11:08:24 | - | 4.4 | tick/fill -> tracker event: C7 tracker |  |
| 100 | 11:10:39 | NIFTY  | PERSONAL_CLOSED | trades | 11:10:38 | 11:10:38 | 11:10:39 | - | 1.3 | tick/fill -> tracker event: C7 tracker |  |
| 101 | 11:10:54 | NIFTY  | PERSONAL_OPENED | trades | 11:10:49 | 11:10:52 | 11:10:54 | - | 5.2 | tick/fill -> tracker event: C7 tracker |  |
| 102 | 11:12:09 | IREDA  | LIQUIDITY_WORSENED (re-fire) | liquidity watch | 11:12:05 | - | 11:12:09 | 11:12:14 | 3.8 | quote -> monitor check: C6 quote age |  |
| 103 | 11:15:12 | PIDILITIND (STAGED_BREAKDOWN) | APPROACHING | ideas (option) | 11:15:00 | 11:15:12 | 11:15:12 | - | 12.2 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 104 | 11:15:38 | NIFTY  | PERSONAL_CLOSED | trades | 11:15:36 | 11:15:38 | 11:15:38 | - | 2.6 | tick/fill -> tracker event: C7 tracker |  |
| 105 | 11:16:19 | NIFTY  | PERSONAL_OPENED | trades | 11:16:17 | 11:16:18 | 11:16:19 | - | 2.2 | tick/fill -> tracker event: C7 tracker |  |
| 106 | 11:17:27 | LT  | PERSONAL_CLOSED | trades | 11:17:25 | 11:17:26 | 11:17:27 | - | 2.3 | tick/fill -> tracker event: C7 tracker |  |
| 107 | 11:20:32 | NIFTY  | STOP_APPROACHING | desk check | 11:20:31 | - | 11:20:32 | - | 0.8 | quote -> monitor check: C6 quote age |  |
| 108 | 11:25:27 | PIIND (STAGED_BREAKDOWN) | APPROACHING | ideas (option) | 11:25:00 | 11:25:27 | 11:25:27 | - | 27.4 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 109 | 11:28:42 | NIFTY  | POSITION_ADDED | trades | 11:28:39 | 11:28:42 | 11:28:42 | - | 3.8 | tick/fill -> tracker event: C7 tracker |  |
| 110 | 11:29:30 | IREDA  | LIQUIDITY_WORSENED (re-fire) | liquidity watch | 11:29:15 | - | 11:29:30 | 11:29:33 | 14.7 | quote -> monitor check: C6 quote age |  |
| 111 | 11:31:20 | IREDA  | PERSONAL_CLOSED | trades | 11:31:19 | 11:31:20 | 11:31:20 | - | 1.9 | tick/fill -> tracker event: C7 tracker |  |
| 112 | 11:40:29 | ICICIBANK (STAGED_BREAKDOWN) | APPROACHING | ideas (option) | 11:40:00 | 11:40:29 | 11:40:29 | - | 29.4 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 113 | 11:44:40 | NIFTY  | LIQUIDITY_WORSENED | liquidity watch | 11:44:39 | - | 11:44:40 | 11:44:46 | 1.0 | quote -> monitor check: - | decisions hotfix 4d4b690f |
| 114 | 11:45:15 | NIFTY  | LIQUIDITY_IMPROVED | liquidity watch | 11:45:13 | - | 11:45:15 | 11:45:17 | 1.2 | quote -> monitor check: - | decisions hotfix 4d4b690f |
| 115 | 11:46:55 | SOLARINDS (INTRADAY_BREAKDOWN) | STOP_HIT | ideas (option) | 11:45:00 | 11:46:55 | 11:46:55 | - | 115.2 | bar close -> idea saved (detection): - | decisions hotfix 4d4b690f |
| 116 | 11:54:31 | KPITTECH (STAGED_BREAKDOWN) | IDEA | ideas (option) | 11:54:00 | 11:54:31 | 11:54:31 | - | 31.1 | bar close -> idea saved (detection): - | decisions hotfix 24eba0de |
| 117 | 11:55:16 | SONACOMS (STAGED_BREAKOUT) | SIGNAL_INVALIDATED | ideas (option) | 11:55:00 | 11:55:16 | 11:55:16 | - | 16.4 | bar close -> idea saved (detection): - | decisions hotfix 24eba0de |
| 118 | 11:55:22 | KPITTECH (STAGED_BREAKDOWN) | ACTIVATED | ideas (option) | 11:55:00 | 11:55:22 | 11:55:22 | - | 22.5 | bar close -> idea saved (detection): - | decisions hotfix 24eba0de |
| 119 | 11:57:03 | TATAPOWER  | PERSONAL_OPENED | trades | 11:56:59 | 11:57:02 | 11:57:03 | - | 4.3 | tick/fill -> tracker event: - | decisions hotfix 24eba0de |
| 120 | 11:57:28 | TATAPOWER  | LIQUIDITY_WORSENED | liquidity watch | 11:57:11 | - | 11:57:28 | 11:57:31 | 17.1 | quote -> monitor check: - | decisions hotfix 24eba0de |
| 121 | 11:57:28 | TATAPOWER  | ENTRY_DETECTED | links | 11:56:59 | - | 11:57:28 | 11:57:31 | 29.3 | fill -> link pass: - | decisions hotfix 24eba0de |
| 122 | 12:00:40 | NIFTY  | STOP_APPROACHING (re-fire) | desk check | 12:00:37 | - | 12:00:40 | - | 3.1 | quote -> monitor check: - | decisions hotfix 24eba0de |
| 123 | 12:02:01 | NIFTY  | STOP_HIT | trades | 12:02:00 | 12:02:01 | 12:02:01 | 12:02:03 | 1.2 | tick/fill -> tracker event: C7 tracker |  |
| 124 | 12:05:25 | LAURUSLABS (STAGED_BREAKOUT) | IDEA | ideas (option) | 12:05:00 | 12:05:25 | 12:05:25 | - | 25.5 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 125 | 12:05:25 | LAURUSLABS (STAGED_BREAKOUT) | ACTIVATED | ideas (option) | 12:05:00 | 12:05:25 | 12:05:25 | - | 25.5 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 126 | 12:07:43 | NIFTY  | LIQUIDITY_WORSENED (re-fire) | liquidity watch | 12:07:42 | - | 12:07:43 | 12:07:52 | 1.0 | quote -> monitor check: - | decisions hotfix a6a8d330 |
| 127 | 12:13:04 | CGPOWER  | TRAIL_MOVED | trades | 12:13:03 | 12:13:04 | 12:13:04 | 12:13:07 | 1.5 | tick/fill -> tracker event: - | decisions hotfix a6a8d330 |
| 128 | 12:14:00 | CGPOWER  | PERSONAL_CLOSED | trades | 12:13:57 | 12:14:00 | 12:14:00 | - | 3.5 | tick/fill -> tracker event: - | decisions hotfix a6a8d330 |
| 129 | 12:16:10 | CDSL  | LIQUIDITY_IMPROVED | liquidity watch | 12:16:02 | - | 12:16:10 | - | 8.5 | quote -> monitor check: C6 quote age |  |
| 130 | 12:20:30 | HAVELLS (STAGED_BREAKDOWN) | APPROACHING | ideas (option) | 12:20:00 | 12:20:30 | 12:20:30 | - | 30.5 | bar close -> idea saved (detection): C2 fast-pass queue |  |
| 131 | 12:22:21 | ASHOKLEY  | PERSONAL_OPENED | trades | 12:22:18 | 12:22:20 | 12:22:21 | - | 3.7 | tick/fill -> tracker event: - | decisions hotfix 8c3aa4a7 |
| 132 | 12:22:34 | ASHOKLEY  | ENTRY_DETECTED | links | 12:22:18 | - | 12:22:34 | 12:22:37 | 16.6 | fill -> link pass: - | decisions hotfix 8c3aa4a7 |
| 133 | 12:24:34 | NIFTY  | PERSONAL_CLOSED | trades | 12:24:33 | 12:24:34 | 12:24:34 | - | 1.7 | tick/fill -> tracker event: - | decisions hotfix 8c3aa4a7 |
| 134 | 12:28:39 | NIFTY  | PERSONAL_OPENED | trades | 12:28:37 | 12:28:37 | 12:28:39 | - | 2.8 | tracker event -> alert (HTTP hop): - | decisions hotfix 8c3aa4a7 |
| 135 | 12:28:43 | TATAPOWER  | TRAIL_MOVED | trades | 12:28:43 | 12:28:43 | 12:28:43 | 12:28:46 | 0.9 | tick/fill -> tracker event: - | decisions hotfix 8c3aa4a7 |
| 136 | 12:30:42 | NIFTY  | POSITION_ADDED | trades | 12:30:42 | 12:30:42 | 12:30:42 | - | 0.5 | tracker event -> alert (HTTP hop): C7 tracker |  |
| 137 | 12:31:05 | NIFTY  | TRAIL_MOVED | trades | 12:31:05 | 12:31:05 | 12:31:05 | 12:31:08 | 0.8 | tick/fill -> tracker event: C7 tracker |  |
| 138 | 12:34:05 | ASHOKLEY  | LIQUIDITY_WORSENED | liquidity watch | 12:33:42 | - | 12:34:05 | 12:34:12 | 23.5 | quote -> monitor check: C6 quote age |  |
| 139 | 12:35:09 | ASHOKLEY  | LIQUIDITY_IMPROVED | liquidity watch | 12:35:05 | - | 12:35:09 | 12:35:13 | 4.9 | quote -> monitor check: C6 quote age |  |
| 140 | 12:39:54 | NIFTY  | STOP_APPROACHING | desk check | 12:39:54 | - | 12:39:54 | - | 0.5 | quote -> monitor check: C6 quote age |  |
| 141 | 12:41:04 | NIFTY  | TRAILING_STOP_HIT | trades | 12:41:03 | 12:41:04 | 12:41:04 | 12:41:06 | 1.2 | tick/fill -> tracker event: C7 tracker |  |
| 142 | 12:44:35 | TATAPOWER  | TARGET_APPROACHING | desk check | 12:44:34 | - | 12:44:35 | - | 1.5 | quote -> monitor check: C6 quote age |  |
| 143 | 12:53:45 | ASHOKLEY  | TARGET_1_HIT | trades | 12:53:42 | 12:53:43 | 12:53:45 | 12:53:48 | 3.7 | tracker event -> alert (HTTP hop): C7 tracker |  |
| 144 | 12:53:45 | ASHOKLEY  | TRAIL_MOVED | trades | 12:53:42 | 12:53:43 | 12:53:45 | 12:53:48 | 3.7 | tracker event -> alert (HTTP hop): C7 tracker |  |
| 145 | 12:53:45 | ASHOKLEY  | TRAILING_STOP_HIT | trades | 12:53:43 | 12:53:44 | 12:53:45 | 12:53:48 | 2.8 | tick/fill -> tracker event: C7 tracker |  |
| 146 | 12:56:38 | ASHOKLEY  | LIQUIDITY_WORSENED (re-fire) | liquidity watch | 12:56:37 | - | 12:56:38 | 12:56:41 | 0.6 | quote -> monitor check: C6 quote age |  |
| 147 | 12:58:06 | ASHOKLEY  | PERSONAL_CLOSED | trades | 12:58:06 | 12:58:06 | 12:58:06 | - | 0.9 | tick/fill -> tracker event: C7 tracker |  |
| 148 | 13:01:24 | TATAPOWER  | TARGET_1_HIT | trades | 13:01:23 | 13:01:24 | 13:01:24 | 13:01:26 | 1.2 | tick/fill -> tracker event: C7 tracker |  |
| 149 | 13:04:01 | TATAPOWER  | TARGET_2_HIT | trades | 13:04:01 | 13:04:01 | 13:04:01 | 13:04:04 | 0.8 | tick/fill -> tracker event: C7 tracker |  |
| 150 | 13:05:55 | TATAPOWER  | PERSONAL_CLOSED | trades | 13:05:54 | 13:05:55 | 13:05:55 | - | 1.5 | tick/fill -> tracker event: C7 tracker |  |
| 151 | 13:15:05 | NIFTY  | POSITION_ADDED (re-fire) | trades | 13:15:02 | 13:15:05 | 13:15:05 | - | 3.4 | tick/fill -> tracker event: C7 tracker |  |
| 152 | 13:22:22 | NIFTY  | PERSONAL_OPENED | trades | 13:22:21 | 13:22:22 | 13:22:22 | - | 1.5 | tick/fill -> tracker event: C7 tracker |  |
| 153 | 13:36:51 | NIFTY  | TRAIL_MOVED | trades | 13:36:50 | 13:36:51 | 13:36:51 | 13:36:55 | 1.9 | tick/fill -> tracker event: C7 tracker |  |
| 154 | 13:42:50 | NIFTY  | TRAILING_STOP_HIT | trades | 13:42:50 | 13:42:50 | 13:42:50 | 13:42:54 | 1.0 | tick/fill -> tracker event: C7 tracker |  |
| 155 | 14:08:40 | HDFCBANK  | PERSONAL_OPENED | trades | 14:08:37 | 14:08:37 | 14:08:40 | - | 3.7 | tracker event -> alert (HTTP hop): - | release 167f62ee (all) |
| 156 | 14:09:08 | HDFCBANK  | ENTRY_AGAINST_EVIDENCE | links | 14:08:37 | - | 14:09:08 | 14:09:11 | 32.0 | fill -> link pass: - | release 167f62ee (all) |
| 157 | 14:11:55 | NIFTY  | PERSONAL_CLOSED | trades | 14:11:51 | 14:11:54 | 14:11:55 | - | 4.3 | tick/fill -> tracker event: - | release 167f62ee (all) |
| 158 | 14:12:35 | NIFTY  | PERSONAL_CLOSED | trades | 14:12:32 | 14:12:35 | 14:12:35 | - | 3.6 | tick/fill -> tracker event: - | release 167f62ee (all) |
| 159 | 14:14:37 | HDFCBANK  | STOP_APPROACHING | desk check | 14:14:34 | - | 14:14:37 | - | 2.8 | quote -> monitor check: - | release 167f62ee (all) |
| 160 | 14:17:08 | NIFTY  | PERSONAL_OPENED | trades | 14:17:05 | 14:17:06 | 14:17:08 | - | 3.6 | tracker event -> alert (HTTP hop): C7 tracker |  |
| 161 | 14:17:08 | NIFTY  | STOP_HIT | trades | 14:17:06 | 14:17:06 | 14:17:08 | 14:17:10 | 2.3 | tracker event -> alert (HTTP hop): C7 tracker |  |
| 162 | 14:19:37 | NIFTY  | LIQUIDITY_WORSENED | liquidity watch | 14:19:37 | - | 14:19:37 | 14:19:44 | 0.7 | quote -> monitor check: C6 quote age |  |
| 163 | 14:19:37 | HDFCBANK  | LIQUIDITY_WORSENED | liquidity watch | 14:19:37 | - | 14:19:37 | 14:19:44 | 0.7 | quote -> monitor check: C6 quote age |  |
| 164 | 14:20:12 | NIFTY  | LIQUIDITY_IMPROVED | liquidity watch | 14:20:12 | - | 14:20:12 | 14:20:19 | 0.0 | quote -> monitor check: - | decisions hotfix cdf2ea02 |
| 165 | 14:20:12 | HDFCBANK  | LIQUIDITY_IMPROVED | liquidity watch | 14:20:00 | - | 14:20:12 | 14:20:19 | 12.9 | quote -> monitor check: - | decisions hotfix cdf2ea02 |
| 166 | 14:29:50 | NIFTY  | PERSONAL_CLOSED | trades | 14:29:47 | 14:29:49 | 14:29:50 | - | 3.2 | tick/fill -> tracker event: - | decisions hotfix 8ecb8225 |
| 167 | 14:30:35 | NIFTY  | PERSONAL_OPENED | trades | 14:30:29 | 14:30:30 | 14:30:35 | - | 6.3 | tracker event -> alert (HTTP hop): - | decisions hotfix 8ecb8225 |
| 168 | 14:30:35 | NIFTY  | TRAIL_MOVED | trades | 14:30:30 | 14:30:30 | 14:30:35 | 14:30:38 | 4.8 | tracker event -> alert (HTTP hop): - | decisions hotfix 8ecb8225 |
| 169 | 14:30:49 | NIFTY  | TARGET_APPROACHING | desk check | 14:30:48 | - | 14:30:49 | - | 1.5 | quote -> monitor check: - | decisions hotfix 8ecb8225 |
| 170 | 14:30:55 | NIFTY  | TARGET_1_HIT | trades | 14:30:55 | 14:30:55 | 14:30:55 | 14:30:58 | 0.1 | tick/fill -> tracker event: - | decisions hotfix 8ecb8225 |
| 171 | 14:39:25 | NIFTY  | PERSONAL_CLOSED | trades | 14:39:24 | 14:39:25 | 14:39:25 | - | 1.5 | tick/fill -> tracker event: C7 tracker |  |
| 172 | 14:48:20 | NIFTY  | PERSONAL_OPENED | trades | 14:48:18 | 14:48:19 | 14:48:20 | - | 2.1 | tick/fill -> tracker event: C7 tracker |  |
