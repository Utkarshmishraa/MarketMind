# Deep scan: decisions service, session of Mon 26 Oct 2026

Scope: `mia/orchestrator` (ideas passes, daily scan, backtest gate, alerts, monitor, jobs it runs). Read-only sources:
`docker logs marketmind-prod-decisions` (only from 15:51 IST: the container was recreated then, so the session's own
container log is gone), a copy of `orchestrator-observability.sqlite3` (operational events 06:48-16:53 IST, 129,869
rows), a copy of `orchestrator.sqlite3` (ideas, events, alerts, scans), and the GET reads `ideas/status` and
`batch-health` at ~16:55 IST. Times are IST. Already-ticketed symptoms get evidence on their ticket, not a new one.

## Summary

| # | Issue | Severity | Ticket | State |
|---|---|---|---|---|
| 1 | Evening daily scan refetches 450 days for ~710 symbols every day (false corporate action) | P1 | T-2053 | fixed 6e937103 |
| 2 | Backtest gate logs the same verdict of a held event on every pass | P3 | T-2056 | fixed c4c20847 |
| 3 | Isolated Kite quote 403s reported as "Kite session expired"; decisions drops the whole quote batch | P2 | T-2062 | TODO |
| 4 | 25 entered staged option ideas and 1 not-entered intraday idea still ACTIVE after the close | P1 | T-1962 | evidence added |
| 5 | Backtest gate blind for 37 % of today's entry checks after in-session deploys | P2 | T-1358 | evidence added |
| 6 | Decisions recreated 9 times in session (hotfix deploys) | P2 | process | reported |
| 7 | Desk monitor build slow (175 lines, p50 1.24 s) | P2 | T-1265 | evidence added |
| 8 | Smaller: stop watch degraded, system status timeout, pre-login outcome bars, SSE gaps | P3 | known / none | reported |

## 1. Daily scan: a corrected newest close treated as a corporate action (P1, T-2053)

**Evidence.** `idea_daily_readjusted` WARN for 713 symbols 16:05:07-16:17:42 (one per second), each
`first_moved=2026-10-23` with a small change (ABB 6144->6140, ABSLAMC 907.4->889.05, INDIA_VIX 16.81->16.86).
`ideas/status.daily_readjusted.symbols` lists 713. Market-data's Kite log: 1,460 historical requests from
`orchestrator-candles` 16:05-16:17 (106-120 a minute, the limiter's ceiling) = the T-2053 screenshot (~1,006 in 15 min,
every read slow). The same mass readjust ran **every evening**: 710 (16 Oct), 708 (19 Oct), 702 (21 Oct), 712
(22 Oct), 706 (23 Oct), 713 (26 Oct).

**Root cause.** `mia/orchestrator/ideas/service.py` `refresh_daily`: each evening it re-reads a 10-day overlap and,
if any stored close moved, assumes Kite re-adjusted the history (T-498) and refetches the whole 450-day series. The
only moved session was always the newest stored one: until 24 Oct (446ce557) the scan ran at 15:35 and stored the
day bar before the official close was final; the next evening's overlap read saw the final close. A corporate action
moves every bar before the ex-date (the whole overlap), never only the newest one.

**Fix (6e937103).** `IdeasService.close_corrected_only`: when the only moved session is the newest stored one, the
overlap is upserted (that bar corrected) with no full refetch; counted in `ideas/status.daily_close_corrected`, one
INFO summary line. A moved older session still refetches (T-498 unchanged). Expected: tonight-style scan 743 history
calls instead of 1,456 and ~6 min instead of 12.7. Since 446ce557 the scan stores final bars (16:05), so from 27 Oct
the count should be near 0; the fix also covers any later close correction. Test:
`orchestrator/tests/test_t2053_daily_close_correction.py` (fails on the old code).

The second half of the T-2053 window (16:20-16:34, `backtest` caller at 120/min) is the backtest rebuild for the new
code version (item 5), not the ideas scan.

## 2. Backtest gate verdict logged on every pass (P3, T-2056)

**Evidence.** 3,889 `backtest_gate_verdict` rows 09:15-15:12 for ~290 entry events; INTRADAY_BREAKDOWN 2,119 rows
for 35 events; event `f45f686d8a1fd055` (BREAKOUT HOLD UNPROVEN_FAMILY) logged 80 times, once every 5-minute pass.
None of those events is in `idea_events`.

**Root cause.** `mia/orchestrator/ideas/backtest_gate.py` `verdicts_for` logs every evaluation; a held entry event is
never saved, so `IdeaStore._backtest_verdicts` re-asks for it every pass (by design: a rebuilt cache may release it).

**Fix (c4c20847).** `backtest_gate.log_verdict` writes the line only when the (verdict, code, mode) is new or changed
for that event in the IST session. Re-evaluation is unchanged. Test: `orchestrator/tests/test_t2056_verdict_log_once.py`.

## 3. Isolated Kite quote 403s become "Kite session expired" (P2, T-2062, TODO)

**Evidence.** 17 `idea_quote_batch_failed ... HTTP 503 (Kite session expired: log in again from MIA Settings)
backoff_s=30` 11:32-15:37, each failing 2-21 symbols. In the same minutes market-data logged 29 Kite `quote` 403s
among 12,749 quote 200s (and 40,853 historical 200s): the session was valid. Callers: orchestrator, -liquidity,
-market-context, insight-recorder.

**Root cause (to confirm).** market-data maps any single Kite 403 on `/quote` to the session-expired 503 (owner:
market-data); decisions' liquidity quote batch (`orchestrator/ideas/liquidity.py`) then drops every symbol of the batch
and backs off 30 s, which feeds "no live quote" on cards (T-1972 / T-1990 symptoms). **Plan:** market-data keeps the
session-expired answer for a 403 only when the session check also fails (else a typed per-request error); decisions
retries the batch once without the failing symbol instead of a 30 s back-off. Test on both sides.

## 4. Option ideas still ACTIVE after the close (P1, T-1962 RECURRING, evidence)

At 16:52 (DB copy): 25 entered STAGED_BREAKOUT / STAGED_BREAKDOWN option ideas opened 26 Oct still `ACTIVE`
(e.g. LAURUSLABS, GLENMARK, JSWSTEEL, BOSCHLTD, INDIANB, CHOLAFIN) with no exit event, and CIPLA INTRADAY_BREAKOUT
(NEW_IDEA only, never entered) still `ACTIVE`. Plus Friday's 5 option ideas still ACTIVE. Same as T-1962; the
RECURRING investigation comes before any fix.

## 5. Backtest gate blind after in-session deploys (P2, T-1358, evidence)

`backtest_version_mismatch` at every restart: blind share 0 (11:52) -> 0.074 -> 0.104 -> 0.333 -> 0.343 -> 0.346 ->
0.37 (15:51). batch-health 16:58: 81 of 219 entry checks had no figure, 67 held on the older version's figure; changed
files `config/ideas.yaml`, `orchestrator/ideas/options.py`, `orchestrator/ideas/staged.py`. The rebuild only started at
15:52 (stale rebuild) and was at 141 of 755 stocks by 16:58. The weekend `backtest_run` for 23 Oct was deferred at
09:00 ("stopped at the live-session open").

## 6. Nine decisions restarts in session (P2, process)

`supervisor_started` 10:33, 11:44, 11:52, 12:07, 12:22, 14:05, 14:19, 14:28 and 15:51 (hotfix deploys inside the
08:15-15:45 window; one `CONFIG_CHANGED_MID_SESSION` at 14:05 for alerts.yaml, ideas.yaml, settings_registry.yaml).
Side effects seen: SSE resync gaps (7), `risk_budget_margins_unavailable ConnectError` (3), `stream_lease_failed`
(2), a WATCH_CE forecast setup dropped at the 15:51 restart (`FORECAST_RESET_BY_RESTART`), and item 5. No code fix;
the lead decides on fewer, batched hotfixes.

## 7. Desk monitor build slow (P2, T-1265, evidence)

175 `monitor_build_slow` lines 09:21-16:49: total p50 1.24 s, mean 1.54 s, max 6.4 s. Largest parts (mean):
`build` 0.82 s, `annotate.row.card_facts` 0.64 s (max 11.9 s), `annotate.row.backtest` 0.57 s,
`annotate.row.sizing` 0.48 s, `annotate.row.equity_quote` 0.37 s. Slow endpoints are auto-ticketed by the perf
capture (T-1983/T-2034 observed-signals, T-2017/T-2022 risk-day, T-1928).

## 8. Smaller items

- `idea_stop_watch_degraded` 85 lines 09:53-15:37 ("no live quote came back for this contract", "quote is N s old"):
  T-1990 (item 3 is one likely cause).
- `system_status_source_timeout source=http_5xx` 11 lines 11:44-16:02: T-1466 / T-2042.
- `observed_outcome_bars_unavailable PermissionError` 3 lines 07:03-07:13 and 5 Kite historical 403s 06:53-07:13:
  outcome bars asked for before the morning Kite login, every 5 minutes until it. Low; no ticket.
- `sse_resync reason=gap` 7: a subscriber reconnected after the 256-event ring moved on (13:06, 13:24, 15:07); the
  resync worked. No action.
- No alert anomalies: 172 fired, 222 refreshed, 6 refired after cooldown, 145 expired by TTL; no stuck FIRING alert.
