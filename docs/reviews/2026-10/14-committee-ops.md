# Committee Review — Operations, Startup, Scheduling, Self-Healing
Review date: 2026-10-06  
Reviewer: Claude (independent, read-only; no code changed, no services restarted)  
Commit: d272289 (branch `product-review-2026-10`)  
Design reference: `docs/designs/R-095-startup-schedule.md`

## Verdict: APPROVED WITH NOTES

All P0 fixes from R-095 are correctly implemented and verified deployed. P1 gaps are real but not shipped yet — consistent with the "not safe without a live or replay test" note in the design doc. No safety blockers found.

---

## Safety checklist — all pass

- No `place_order`, `modify_order`, `cancel_order` anywhere in changed or reviewed files
- No hardcoded credentials, tokens or API keys
- Live data does not flow into mock/demo paths
- Orchestrator does not import Athena Python packages
- Dashboard JS does not call broker APIs
- Watchdog, launcher and timers never make trading decisions

---

## Findings

### MAJOR

**[MAJOR] mia/orchestrator/ideas/picks.py:811 — picks board is not holiday-aware**  
`weekday = local.weekday() < 5` does not consult the exchange calendar. On a weekday NSE holiday (next: 20 Oct 2026, Dussehra) the board evaluates from stale scan data for the full working day and generates notes saying the session is open when it is not. Fix: replace with `MarketSessionEngine.is_market_open_today(local.date())`. This was correctly identified as P1 in the design doc but is not in d272289; the design doc requires a unit test run before shipping. No live trade risk today because `session_open` also checks the scanner's `stale` flag, but the `weekday` guard on `_read_sources` (line ~821) is the real problem.

**[MAJOR] mia/batch_scheduler/runner.py — no freeze-window guard on on-boot catch-up**  
`mia-batches.timer` has `OnBootSec=5min` and `Persistent=true`. If WSL boots between 09:15 and 15:30 on a trading day (e.g. a crash during open), the runner starts the 90-minute `minute_history` / `session_options` Kite REST jobs 5 minutes later, competing with the live warm-up for Kite rate limits. The DEFERRED exit-code path exists in `runner.py:197` but is only triggered by the job itself signalling DEFERRED, and `replay_lab/tools/fetch_minute_history.py` has no such check. Fix: before running any job with a Kite dependency on a trading day, check `mm_policy.freeze_state()` and return DEFERRED if inside the freeze window. Correctly identified as P1 in the design doc; not in d272289.

### MINOR

**[MINOR] mia/signal_engine/service.py:253–255 — no re-warm after a failed warm-up when token becomes valid**  
`start_session(today)` is guarded by `self.session_day != today`. Once called (even with a failing REST backfill due to an expired token at 08:45), `session_day` is set and the method is never called again that day. The WebSocket `_on_gap` callback handles reconnection after disconnection but does not re-trigger a full REST backfill. A late Kite login after 08:45 therefore never fills the day's missing minute bars. Correctly identified as P1 in the design doc; not in d272289.

**[MINOR] mia/signal_engine/collector.py:454 — WS reconnect every 60 s on session_invalid 24×7**  
`_session_retry = 60.0` seconds (default, confirmed in `signal_engine.yaml`). With an expired overnight token the collector re-attempts the handshake every 60 s all night and on holidays. This is confirmed by reading `_supervise()` (collector.py:454). No credential is sent before the read; it is a low-severity waste of cycles. Correctly identified as P2 in the design doc; not in d272289.

**[MINOR] mia/orchestrator/ideas/service.py:689 — credential retry sleeps 300 s**  
A Kite login at 08:50 is noticed by the ideas worker up to 5 minutes late (one 300 s sleep cycle). The slow loop also misses the first pass. Impact is a delayed daily scan start; no trading-rule risk. Correctly identified as P2; not in d272289.

### NOTE

**[NOTE] scripts/watchdog.sh — Kite-token advisory not holiday-aware**  
`if [ "$ist_dow" -le 5 ] && [ "$ist_hm" -ge 0800 ] && [ "$ist_hm" -le 1545 ]` is weekday-only, not exchange-calendar aware. On 20 Oct (Dussehra) the advisory fires once per hour saying Kite token is expired, even though no session is active. Harmless; no action required before 20 Oct.

**[NOTE] mia/signal_engine/service.py — Athena ticker scanner runs 24×7**  
The design doc notes the `ticker_intelligence_service._scanner_loop` is not session-aware and makes external BSE/NSE calls off-hours. Out of scope for this reviewer's lane (Athena is Codex+Claude shared); flagging for the Athena owner. P1 in design doc; not in d272289.

**[NOTE] Active batch failure on deployed machine (not a code bug)**  
`journalctl -u mia-batches` shows last run (Mon 2026-10-05 22:00–00:11) ended with exit 1: `market_events 2026-10-05: FAILED (exit code 2) attempts=6` and `backtest_run 2026-10-05: FAILED`. The watchdog correctly reports the failure via the `batch-failed` advisory path. This is a runtime data issue, not a defect in the committed code, but it should be investigated before today's close.

---

## P0 fixes — verified correct

| Fix | File | Deployed |
|---|---|---|
| mia-recorder.timer `Persistent=true` | `mia/deploy/systemd/mia-recorder.timer:7` | yes — enabled, active, next 08:50 IST |
| mia-ban-list.timer `Persistent=true` | `mia/deploy/systemd/mia-ban-list.timer:9` | yes — enabled, active, next 08:05 IST |
| marketmind-preopen-check timer + service | `deploy/systemd/marketmind-preopen-check.{timer,service}` | yes — enabled, active, next 08:35 IST |
| Launcher calls `launch_tasks.py launch` then `go-no-go` | `scripts/Start-MarketMind.ps1:91–108` | code verified; requires live launch |
| `launch_tasks.py` guards by role, trading day, time window | `scripts/launch_tasks.py:44–66` | code verified |

`bootstrap-wsl.sh` installs and enables `marketmind-preopen-check.timer` (lines 123, 126, 134, 232). `post-update.sh` lists it in the timer check loop (line 41). The naming difference between the design doc (said `mia-preopen-check`) and the implementation (`marketmind-preopen-check`) is correctly resolved in the committed files.

---

## Rollback, idempotence and TZ safety

- `marketmind update` saves `prev` commit hash before install; runs `verify.py` after; rolls back via `mia update $prev && install-suite.sh --update` on failure. Mid-update failures exit via `set -Eeuo pipefail` trap; the rollback is then attempted. If rollback also fails, the operator is told explicitly to follow `docs/OPERATIONS.md`.  
- `install-suite.sh` is idempotent by design (each step is guarded or uses `||` patterns).  
- `runtime-perms.sh fix` is idempotent (chown/chmod only changes what is wrong).  
- All key Python modules use `ZoneInfo("Asia/Kolkata")` for IST and `timezone.utc` or `ZoneInfo("UTC")` for UTC. No naive datetimes found in the reviewed files. India has no DST, so `ZoneInfo("Asia/Kolkata")` is always UTC+5:30.  
- `market_calendar.json` `year: 2026` matches the current year; `MarketSessionEngine.calendar_verified()` will fail closed in 2027 until the calendar is updated (acceptable).

---

## Suggested actions before 20 October 2026

1. Fix `picks.py:811` (P1-1 from design doc) — small, unit-testable, ship before 08:30 IST on a trading day.
2. Add freeze-window guard to `batch_scheduler/runner.py` (P1-2) — needs a post-close test run.
3. Investigate `market_events 2026-10-05: FAILED (exit code 2)` before next batch run.
4. Optionally shorten ideas-worker credential retry to 60 s (P2 — one-line config change).
