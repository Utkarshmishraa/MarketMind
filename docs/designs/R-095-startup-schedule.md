# R-095 audit: everything recurring starts at launch and the scheduler takes work at the right time

Requirement (6 Oct): "every health check and scan and all should start when we launch the application, and the
scheduler should take up the tasks at the required times when the market is open."

Status: AUDIT ONLY (read of committed state, branch `product-review-2026-10`). No code changed, nothing restarted,
no Kite call, no `.env` read. Verification below is by reading code, not by running it; items marked (verify) need a
live or replayed run before anyone trusts them.

Calendar helper that exists and should be the single source: `mia/orchestrator/session.py::MarketSessionEngine`
(`current_session`, `is_market_open_today`, reads `mia/config/market_calendar.json`; year not verified = fail
closed). Independent copies of the same rule exist in `signal_engine/service.py::is_trading_day`,
`trade_tracker/personal_trades.py::market_open`, `batch_scheduler` `ExchangeCalendar`, `insight_data/chain.py::market_session`
(holiday list), and `scripts/mm_policy.py` / `MarketMind-Policy.ps1` (freeze window, uses `deploy/ops.conf`).
Systemd `OnCalendar=Mon..Fri` is NOT holiday-aware; only code is.

How launch works today: `Start-MarketMind.ps1` runs `systemctl start marketmind.target mia-athena mia-orchestrator
mia-tracker mia-client aiad-api aiad-web marketmind-watchdog.timer`, then waits for :8001/:3000/:3100 and opens the
browser. Every enabled unit is `WantedBy=mia.target`, so insight-data, insight, collector, lan-gateway and the
timers start with the target (they are enabled by `mia/scripts/bootstrap-wsl.sh`). The launcher itself runs NO
health check beyond a 150 s wait, no go/no-go, no scan trigger.

## Matrix

Legend: Auto = starts at launch without a click. Sess = session/holiday aware.

### Services (systemd, mia.target)

| Item | Auto | Should run | Trigger | Sess | Gap | Fix / risk |
|---|---|---|---|---|---|---|
| mia-athena :8000 | yes | always | systemd | n/a | Inside it: ticker scanner (`ticker_intelligence_service._scanner_loop`, default ON, full deep scan every 120 s) and news ingestion (15 min) run 24x7 incl. nights, weekends, holidays. Scanner is not session-aware: wasted external calls (BSE/NSE) off-hours (verify what each scan fetches). | P1: gate scanner interval by session (slow poll off-hours). Touches Athena (shared with Codex lane); risk medium. News 24x7 is fine. |
| mia-orchestrator :8001 | yes | always | systemd | partly | Workers below. | see workers |
| mia-tracker :8002 | yes | always | systemd | n/a | `monitor_quotes` polls Orchestrator every 2 s 24x7 (local only, cheap). Personal tracker is calendar-aware. | none |
| mia-insight-data :8004 | yes | always | systemd | yes | Minute snapshot recorder (`snapshots.Recorder.run`) is spawned in lifespan, gated by `market_session()["is_market_open"]` (weekday + holiday list). Self-starting. | none |
| mia-insight :4173 | yes | always | systemd | n/a | none | none |
| mia-insight-reference :4174 | yes | always | systemd | n/a | none | none |
| mia-collector :8005 (signal engine) | yes if enabled | connect pre-open, trade 09:15-15:30 | systemd + own `_session_loop` | yes | (a) Kite WebSocket is opened at launch and kept 24x7; with an expired token it retries the handshake every 60 s all night and on holidays (collector.py `_supervise`; no session gate on connect, only on the stale watchdog). (b) `start_session` (warm-up: history + REST backfill + spool replay) runs once per day at >= 08:45; if the token is invalid at that moment the REST backfill fails and `session_day` is already set, so there is no re-warm after a late login (verify how `_on_gap` on first connect covers it). (c) A launch at 10:30 starts warm-up immediately (ok). | P1: allow a single re-run of `start_session` when warm-up had failures and the token becomes valid; P2: do not connect outside watch_from-10min..idle_after on trading days. Both change live code: do not ship untested. |
| mia-client :3000 | yes | always | systemd | n/a | Dashboard polls Orchestrator (30 s). Nothing server-side depends on the tab (decision cycle moved server-side, T-260). | none |
| mia-lan-gateway | yes | always | systemd | n/a | none | none |
| aiad-api :8766 / aiad-web :3100 | yes (launcher) | always | systemd | n/a | none | none |
| marketmind-watchdog.timer (scripts/watchdog.sh) | yes (launcher + enabled) | every minute, always | systemd timer | partly | Heals services 24x7 (good). Kite-token advice only 08:00-15:45 Mon-Fri (not holiday-aware: advice noise on a holiday, harmless). Hits `/health` each minute, which probes Insight/Kite token state (cheap, cached? verify). | none |
| Watch-MarketMindWsl.ps1 (Windows task) | only if `Install-WslWatchdog` was run on a live machine | market hours only (freeze window, calendar aware) | Task Scheduler | yes | Only starts WSL when it is down inside 08:30-15:45; if WSL is down at 08:00 nothing starts it until 08:30. Acceptable. | none |
| Launch-MarketMind.cmd / Start-MarketMind.ps1 | manual click | - | user | - | Does not start the recorder, ban list, scan or a pre-open check even when launched mid-session (see timers). | P0-1, P0-2 below |

### Orchestrator supervised workers (`api.py` lifespan, all spawned at startup, no tab needed)

| Worker | Auto | Should run | Sess | Gap | Fix |
|---|---|---|---|---|---|
| deliver_outbox, deliver_handoffs, deliver_equity_handoffs, forward_approved (3-5 s loops) | yes | always (local) | n/a | none; forwarding stays OFF by policy | none |
| operations_probe (`operations.batch`, 60 s) | yes | always (local probes) | n/a | none | none |
| lapse_sweeper (monitoring.sweep_seconds) | yes | always | n/a | none | none |
| decision_scheduler (T-260) | yes | 09:00-09:14 every 60 s, 09:15-15:29 every 30 s | yes (MarketSessionEngine) | none; heartbeat supervised (max_silence 300). UNKNOWN calendar year = idle (fail closed). | none |
| ideas_worker (`ideas/service.py::worker` + `_slow_loop`) | yes | daily scan after close or when stale; fast/slow passes only in live sessions | yes (`_live`, `last_completed_session` use the calendar) | `_credentials_ready` only checks that a token is present, not valid; with no/expired token it sleeps 300 s, so a login at 08:50 is noticed up to 5 min late. A launch at any time runs `scan()` immediately if the stored scan is not for the last completed session (Kite REST; fine pre-open, heavy mid-session). | P2: shorten the 300 s credential retry to 60 s. Low risk, config-like. |
| picks_board (R-093) | yes | evaluate 30 s while a board can form | NO | Gated by `weekday` only (picks.py ~805), not the exchange calendar: on a weekday holiday (next: 20 Oct) it can still form a board from stale scan data and runs 24x7 (local fetches only, no Kite). | P1: use `MarketSessionEngine.is_market_open_today`. Small, unit-testable; safe to ship before 08:30 only with the unit test run. |
| contract_facts (T-189) | yes | load at start, refresh daily after 08:35 | partly | If Insight-data/Kite token is invalid it retries every 60 s (cheap local HTTP to :8004). | none |

### systemd timers and one-shots

| Unit | Auto | Should run | Trigger | Sess | Gap | Fix |
|---|---|---|---|---|---|---|
| mia-recorder.timer -> mia-recorder.service (inbox timing evidence) | timer yes | 08:50-15:35 on trading days | `OnCalendar Mon..Fri 08:50`, `Persistent=false` | no (holiday = empty log) | If the machine/WSL is launched after 08:50 (the normal case for a late launch) the recorder is NEVER started that day: evidence for the session is lost. Recorder is idempotent (single-instance lock, resumes seen ids) so starting it late is safe. | P0-2: add `Persistent=true` to the timer and have the launcher start `mia-recorder.service --no-block` when inside 08:50-15:35 on a trading day. |
| mia-ban-list.timer (T-216) | yes | 08:05, 08:40, 17:30 trading days | OnCalendar, `Persistent=false` | no | Missed if launched after 08:40: the F&O ban list then stays yesterday's; the risk gate fails closed for stock F&O ideas, so launch late = fewer ideas, silently. `--scheduled-retry` appears idempotent (verify). | P0-3: `Persistent=true` and a launch-time `systemctl start --no-block mia-ban-list.service` on trading days before 15:30. |
| mia-batches.timer (T-024) | yes | after close 16:00/16:20/17:05/20:00, plus catch-up on boot | OnCalendar + `OnBootSec=5min` + Persistent | yes (batch ExchangeCalendar, recovery_sessions=5) | The on-boot catch-up can start the 90-minute `minute_history` / `session_options` Kite REST jobs for the previous session at 09:20 while the live session is running (competes with ideas/warm-up for Kite rate limit). Runner has a Kite-blackout DEFERRED path but no market-hours guard (verify). | P1: runner refuses Kite-REST jobs inside the freeze window (mm_policy / ops.conf FREEZE_START..END) and reports DEFERRED. Behaviour change in the runner; not before 08:30 untested. |
| mia-insight-archive.timer | yes | 15:50, 20:00 trading days, catch-up | Persistent=true | weekday only | none | none |
| mia-insight-compare.timer (T-143) | yes | market hours every 15 min | OnCalendar | no | Runs on holidays (remote Insight call + Kite-built data) and is unnecessary load. | P2 |
| aiad-warm.timer 08:55 / aiad-cool.timer 16:00 | yes | pre-open / after close | Persistent=true | weekday only | Warms the model on holidays; a late launch after 16:00 can warm a model that cool already missed. Harmless GPU use. | P2 |
| aiad-knowledge-intake.timer (2 min) | yes | always | systemd | n/a | none | none |
| aiad-reference-daily 16:30 | yes | after close | Persistent | weekday only | fine | none |
| marketmind-session-bundle.timer 19:20 Mon-Fri, 08:00 Tue-Sat | yes | nightly | Persistent | weekday only | fine | none |
| Install-StudySchedule / Study-MarketMindSession | manual install | nightly | Windows task | - | outside the launch path | none |

### Health, verify, go/no-go, scans

| Item | Auto | Should run | Trigger | Gap | Fix |
|---|---|---|---|---|---|
| /health (orchestrator), /health/live,/ready (athena), :8005/:8004 health | yes (watchdog every minute) | always | watchdog | collector health is session aware (DEGRADED only inside session) so no false heal overnight | none |
| Morning Check (`marketmind go-no-go`, Morning-Check.cmd) | NO, manual click | 08:30-08:45 trading days and at every launch | user | The requirement says health checks start at launch; today nobody runs it unless the user remembers. Read-only (GET, git, df), exit 0/1/2. | P0-1: launcher runs `go-no-go` after readiness and shows the verdict; plus a `mia-preopen-check` timer 08:35 Mon-Fri (Persistent) writing to `/var/log/marketmind/verify` (script already does). |
| `marketmind verify` (verify.py) | no, update-time only | after update | Update script | correct place | none |
| Signal-engine warm-up | yes (08:45 via `_session_loop`, or at once on a mid-session launch) | pre-open | engine | see collector (b) | P1 |
| Scanner (`signal_engine/scanner.py`) | yes (fed by the collector) | session | engine | stale payload outside session is by design | none |
| Daily idea scan | yes (ideas_worker) | after close and on launch if stale | worker | see ideas_worker | none |
| live_session_recorder / insight snapshots | see recorder / insight-data | | | | |

## Prioritised fix list

P0 (violates "starts at launch" tonight)
1. Launch-time pre-open check. `scripts/Start-MarketMind.ps1`: after the readiness loop, call
   `wsl ... marketmind go-no-go` (read-only) and print the verdict; new `mia-preopen-check.service/.timer`
   (08:35 Mon..Fri, Persistent) in `mia/deploy/systemd` + one line in `mia/scripts/bootstrap-wsl.sh` / `scripts/post-update.sh` timer list.
2. Recorder after a late launch. `mia/deploy/systemd/mia-recorder.timer`: `Persistent=true`; launcher starts
   `mia-recorder.service --no-block` when IST is 08:50-15:35 on a trading day (use `scripts/mm_policy.py` freeze state).
3. Ban list after a late launch. `mia/deploy/systemd/mia-ban-list.timer`: `Persistent=true`; launcher starts
   `mia-ban-list.service --no-block` on a trading day before 15:30.

P1
4. `mia/orchestrator/ideas/picks.py` (~line 805): holiday-aware via MarketSessionEngine instead of `weekday`.
5. `mia/batch_scheduler/runner.py`: no Kite-REST job inside the freeze window on boot catch-up (DEFERRED). **CLOSED 6 Oct** (`kite_heavy` jobs, live window 09:15-15:30, tests `test_batch_live_window_r095.py`).
6. `mia/signal_engine/service.py`: one re-warm when warm-up had failures and the token becomes valid. **CLOSED 6 Oct** (`_maybe_rewarm`, `tests/test_rewarm_r095.py`).
7. Athena ticker scanner (`ticker_intelligence_service._scanner_loop`): slow poll off-session.

P2: ideas credential retry 300 s -> 60 s (**CLOSED 6 Oct**, `IDEAS_CREDENTIAL_RETRY_SECONDS`); collector connect window (**CLOSED 6 Oct** as a slower retry: 900 s outside 08:30-15:45 on trading days, the socket attempt itself is unchanged); compare timer and aiad warm/cool on holidays (OPEN).

Also closed 6 Oct (follow-ups to the watchdog and bundle rows): watchdog Kite-token advisory is holiday-aware; `session_bundle.default_day` skips NSE holidays; daily `marketmind-disk-guard.timer` (19:30 IST) records disk-growth history. Items 4 (picks holiday gate) and 7 (Athena ticker scanner) are not part of this batch (still open unless closed elsewhere).

## Safe before 08:30 IST today with no live market to test

Safe (config/script only, reversible, nothing touches trading logic or Kite from new code):
- Fix 2 timer line (`Persistent=true`) and fix 3 timer line, applied with Update-MarketMind (needs a daemon-reload; the
  update path is blocked inside the freeze window 08:30-15:45, so land and run it before 08:30 or after 15:45).
- Fix 1 launcher change: read-only go/no-go call plus the 08:35 timer. Failure mode is a printed NO-GO, not an action.
- Launcher start of recorder/ban-list: only `systemctl start` of existing, idempotent units.

Not safe without a live or replay test: 4 (needs its unit test run; low risk but verify), 5, 6, 7 and the P2 collector
connect window. Ship these after the close with a replay or a Monday run.
