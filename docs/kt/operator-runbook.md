# MarketMind operator runbook (KT-4, T-2304)

**Draft 30 Oct 2026 — Claude to review with the owner.** Written against develop `933bef21`, built from
[docs/OPERATIONS.md](../OPERATIONS.md) and [docs/COMMANDS.md](../COMMANDS.md). Every command below is copied from
COMMANDS.md; if they ever disagree, COMMANDS.md wins and this page is out of date.

How to read the commands:
- Run them from **PowerShell** in `D:\MarketMind`. `mm` means `.\scripts\mm.ps1` (from Git Bash:
  `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/mm.ps1 <command> [args]`).
- `<sha>` is a full or short develop commit. `<YYYY-MM-DD>` is a session date.
- Times are IST on a regular trading day. Special sessions (Muhurat Sun 8 Nov 2026: freeze 13:20-15:50) move every
  time with them, because all of them are schedule anchors resolved by `mia/market_schedule.py`.
- MarketMind never places an order, so nothing here can trade.
- Trying a change on your own machine first: [local development from VS Code](local-development.md).

---

## 1. A trading day

```mermaid
gantt
  dateFormat HH:mm
  axisFormat %H:%M
  section Machine
  Watchdog morning start (MORNING_START)   :m1, 08:00, 15m
  Owner logs in to Kite                     :crit, m2, 08:05, 20m
  Change freeze (no deploys, no gate builds):active, f1, 08:15, 450m
  Market (cash 09:15-15:30)                 :mk, 09:15, 375m
  After-close chain in jobs (from 16:00)    :c1, 16:00, 180m
  Collector rests after its own jobs        :c2, 16:30, 30m
  Night rest (app stack + Ollama stop)      :r1, 19:00, 30m
```
The chain, collector-rest and night-rest bars are typical, not fixed times: each starts when its conditions are met.

| Time | What happens | Who |
|---|---|---|
| **08:00** (`MORNING_START=CM_CAS.open-75m`) | The host watchdog runs `mm start -NoWait`: Ollama, the app stack from `local-data\deploy-smoke\last-good.txt` (no build), then the collector from its existing image. Also on the first watchdog run after a PC restart. A failed start is retried with back-off and alerts as service down. | watchdog |
| ~08:05 | **Log in to Kite** at http://127.0.0.1:4000/system#kite. This is the owner's only step every day (the token expires daily). Jobs that need Kite wait for it (LOGIN_NEEDED). | **owner** |
| 08:15 | **Change freeze** starts (`FREEZE_START=CM_CAS.open-60m`). No deploy, rollback of the whole stack, full gate, collector deploy, rest or `wsl --shutdown`. The hotfix lane is the only way to change code. | rule |
| 08:30 | The scheduled go/no-go (`scripts/go_no_go.py`) writes GO / NO-GO; a NO-GO shows on the Desk pre-market checklist. | scheduled task |
| 08:55-15:45 | The watchdog keeps the AI model loaded (its warm window) unless `mm ai off` ran today. | watchdog |
| 09:15-15:30 | Market. Watch the Desk; System > Health if anything looks off. | owner |
| **15:45** | Freeze ends (`FREEZE_END=FO.close+5m`). Releases are allowed from here, night included. | rule |
| **16:00** | The after-close chain starts in `jobs` (`mia/config/batches.yaml`, close + 30 min): every job in order, one at a time; a failed job is recorded and the chain goes on; `chain_summary` closes it. | jobs |
| after its own jobs | **The collector rests**: once the day's tick tape is compacted and every `collector: true` job (signal_outcomes, live_reconcile, kite_archive) succeeded, the watchdog runs `mm rest-collector <session>`. | watchdog |
| ~18:30-19:00 | **Night rest**: once the chain summary is done and every `critical: true` job (insight_archive, kite_archive, backtest_fetch, backtest_run) succeeded, the watchdog runs `mm rest <session>`: both projects stop (containers only; volumes and images stay) and Ollama stops. The PC is never shut down. Then the nightly full suite runs as a report. | watchdog |
| 04:30 | The nightly snapshot runs (Docker engine only). | scheduled task |

To see what the chain did or still has to do:
```powershell
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m batch_scheduler.chain --session <YYYY-MM-DD> --print"
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m batch_scheduler.cli list"
```

---

## 2. What the watchdog does by itself

`deploy/docker/watchdog.py`, a Windows scheduled task every minute (`WIN_WATCHDOG_INTERVAL_MINUTES=1`), on the host,
never in a container. Thresholds are in `deploy/ops.conf`.

- **Heals:** a container unhealthy for `READY_FAIL_LIMIT=3` runs is restarted, at most `RESTART_BUDGET=3` per hour with
  back-off `0 120 600` s; past that it hands over to you (an incident, no restart). Before restarting decisions it saves
  a stack dump in `diagnostics\`. A capture problem with the collector in session is an **alert, never a restart**.
- **Reports:** each problem is one incident in `local-data\docker\watchdog\service-alerts.json`, which becomes one
  CRITICAL `SERVICE_DOWN` alert with sound, resolved when healthy. History in `incidents.jsonl`.
- **Disk:** warns below `DISK_WARN_GB=20`, fails below `DISK_FAIL_GB=10` on the Docker data drive; storage survey every
  6 h off-market (`storage.json`).
- **Memory:** below `MEMORY_GUARD_FREE_PCT=20` % free Windows memory it drops the WSL page cache and holds new heavy test
  runs until `MEMORY_GUARD_RESUME_PCT=30` %; stops leftover test processes.
- **Owner restarts:** runs a **Restart…** you asked for on System > Health, under its own rules.
- **Perf probe:** every 30 min while `PERF_CAPTURE_ENABLED=1`, and one `[perf]` ticket per slow page or read.
- **Morning start, collector rest, night rest:** as in section 1; every action is one row in
  `local-data\docker\watchdog\rest-log.jsonl`. While resting it shows one "resting" row and heals nothing.
- A deploy writes a maintenance flag that pauses healing (expires after 2 hours).

---

## 3. Reading System > Health and the slow list

Open http://127.0.0.1:4000/system (tab **Health**).
- **Kite login** card: logged in and "good until". Logged out = log in here (`#kite`).
- **One card per service:** OK / WARN / FAULT / UNAVAILABLE with reasons. A failing card has **Restart…**: the drawer
  says why, what a restart costs (`deploy/docker/services.json` `restart` text), the command to run by hand, and a
  confirm button. The watchdog runs it on its next run (about a minute); the result shows on the card. live-signals,
  jobs and decisions are refused 08:15-15:45 unless you tick the in-session cost; at most `OWNER_RESTART_BUDGET=2` per
  service per hour.
- **Watchdog** verdict: "checking every service" is good. "not reporting to the board" for 10 minutes = the button is off;
  run commands by hand.
- **Nightly jobs** with the stale-backtest warning; **Data collection** (ticks, bars, gaps per dataset).
- **Slow pages and APIs** card (the slow list): worst first, in plain words ("Options takes 6.5 s to finish (budget
  2.0 s)"). Same answer as `GET /api/operations/slow`. Each entry has a `[perf]` ticket on the board. Budgets are in
  `mia/config/ui/perf-budget.json`. Act on them in the next development session; they are not incidents.
- Other tabs: **Jobs** (every job, its result and history; the chain summary), **Storage** (each store, size, growth, disk left).

---

## 4. Run the gate

Before every deploy, on the exact commit. Allowed any time (in the freeze at low priority).
```powershell
.\scripts\mm.ps1 gate <sha>
```
- Pass = `RELEASE GATE PASSED for <sha8> (change-impact ...)` and evidence in `local-data\gate-logs\<sha8>\`.
- `-Full` runs the whole suite with Playwright (the nightly's run); refused 08:15-15:45 on trading days.
- A fail names the suite. Fix the code; never weaken a guard or an always-run list.

---

## 5. Deploy (off-market)

```powershell
# All services from new images, at the exact gated commit
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <sha>
# Only one service (e.g. keep the jobs service running a backtest)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <sha> decisions
```
- Refused without a passed gate log for that SHA, and refused in market hours.
- After the up it runs the post-deploy check (`scripts/post_deploy_check.py`: every covered container healthy and its
  `health_reads` answering 200, up to 180 s). A failed check redeploys the last good SHA by itself.
- Evidence: `local-data\deploy-smoke\<stamp>-<sha8>\`; one row in `local-data\deploy-smoke\deploy-log.tsv`; a pass tops
  `good-history.txt` and becomes `last-good.txt`.
- The collector is never part of an app deploy (section 8).
- Then: live check in Chrome (skill `mm-live-check`), `git push origin develop`, and the develop -> main pull request.

State of the stack at any time:
```powershell
docker ps --format "{{.Names}} {{.Status}}"
```

---

## 6. Hotfix in session (the only way in during the freeze)

```powershell
.\scripts\mm.ps1 hotfix <sha> <service>
```
Rules (`scripts/hotfix_plan.py`, enforced, not advice):
1. Only for a defect seen live (wrong data, broken page, failed service), with the test that reaches it.
2. **One** service, one of `web`, `server`, `decisions`, `trades`. Docs, board and repo tooling may ride along.
3. **Refused** (wait for 15:45 and the full gate): two services; `deploy/`, compose or Dockerfile; `package*.json`,
   `mia/requirements/`, `pyproject.toml`; schema migrations; `mia/config/` (risk limits, calendars, settings); shared MIA
   code; the capture services `live-signals`, `jobs`, `market-data`; a changed source file no test reaches.
4. It runs the reduced gate (`scripts/hotfix-check.sh`, target under 90 s, low priority), deploys only that service,
   runs its post-deploy check and rolls back by itself on failure.
5. Announce it first: the service restarts for about a minute.
6. Build the hotfix from what runs live (`last-good.txt`), and live-check the page right after.

Evidence: `local-data/deploy-smoke/hotfix/<stamp>-<sha8>-<service>/` and `hotfix/log.tsv`.
Dry run of the checks only (WSL): `bash scripts/hotfix-check.sh <sha> <service>`.

**Emergency market-data fix (owner-approved, T-2208).** Only when market-data's trading data is wrong (option chain,
OI, analytics) and the owner says so:
```powershell
.\scripts\mm.ps1 hotfix <sha> market-data -OwnerReason '<the owner reason, e.g. chain OI frozen since 10:05>'
```
- The same checks run for market-data alone; the change must touch only market-data's own files (`mia/insight_data/`).
- The reason is required (empty = refused) and recorded with who ran it (the Windows user) in
  `local-data\deploy-smoke\deploy-log.tsv`, lane `emergency`.
- Only market-data restarts: its minute Recorder misses those minutes. The collector (`live-signals`, its own project)
  is never touched, and `jobs` / `live-signals` stay refused even with a reason.
- The post-deploy check and the automatic rollback run as always; live-check the market-data page right after.

---

## 7. Roll back

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 rollback -DryRun
.\scripts\mm.ps1 rollback [sha] [service]
```
- No SHA = `last-good.txt`. Only to a smoke-passed commit (`last-good.txt` or `good-history.txt`); any other commit is a
  `deploy`.
- Reuses the commit-tagged images `marketmind/<service>:<sha8>` (retag `:prod`, start without a build); rebuilds only
  when a tag is missing. `-DryRun` prints REUSE or BUILD and changes nothing.
- A **full** rollback is refused in market hours; **one service** is allowed any time.
- Never patch a live container. In an incident the first action is rollback or stop; the fix is built after 15:45.

---

## 8. Deploy the collector (off-market only)

```powershell
.\scripts\mm.ps1 deploy collector <sha>
```
- The ONLY way to change `live-signals`. Refused 08:15-15:45 on trading days with **no override**; needs a gated SHA.
- Its own project (`deploy/docker/compose.feed.yaml`) and image; then its post-deploy check; a failure puts
  `local-data\deploy-smoke\last-good-collector.txt` back.
- Dry run: `Run-Docker.ps1 -Action feed-up -Ref <sha> -ReuseImages -DryRun`.
- Do it in the evening after the collector's own jobs, or before 08:15 on a trading morning.

---

## 9. Start and rest by hand

```powershell
.\scripts\mm.ps1 start            # or: morning; add -NoWait to stop after the start
.\scripts\mm.ps1 rest <session>
.\scripts\mm.ps1 rest-collector <session>
```
- `start`: Ollama, the app stack from `last-good.txt`, the collector from its image; waits for health (up to 15 min),
  runs `settings_overview.py --verify-live` and the go/no-go, prints `NEXT: log in to Kite:
  http://127.0.0.1:4000/system#kite`, waits for the login (up to 180 min), then for the contract facts, and prints the
  backtest state and last night's chain line. Exit 0 = GO. Allowed in the freeze (it restarts the same images).
- `rest`: both projects down (collector first; containers only) and Ollama stopped. Refused in the freeze.
- `rest-collector`: only the collector's project. Refused in the freeze (no override).
- A session started with `mm start` (a morning catch-up) is never stopped by the night rest.
- To keep the stack up at night: `CHAIN_REST_ENABLED=0` in `deploy/ops.conf`.

Readiness checks on their own:
```powershell
.\.venv-win\Scripts\python.exe scripts\go_no_go.py
.\.venv-win\Scripts\python.exe scripts\settings_overview.py --verify-live --expect-sha <sha>
```

---

## 10. Incidents

An **incident** (the only freeze exception) is: a required service down and not self-healed in 5 minutes, wrong or stale
data shown as live, or a safety rule at risk. You declare it; the first action is rollback or stop.

### Service down
1. Wait 2 minutes: the watchdog restarts an unhealthy container (budget 3 per hour).
2. Look at System > Health and the logs: `docker logs marketmind-prod-<service>`; `docker ps --format "{{.Names}} {{.Status}}"`.
3. Still down: **Restart…** on its card (or wait for the watchdog hand-over).
4. Caused by a deploy: off-market `mm rollback`; in session `mm rollback <sha> <service>` for one service, or the hotfix lane.
5. Collector (live-signals) stream down in session: it is an alert, not a restart. Ticks lost in the gap are lost for
   good; decide whether a restart is worth it (its card says the cost). Never deploy it in session.
6. App at 127.0.0.1:4000 refuses connections but every container is healthy (after `wsl --shutdown`): the watchdog
   restarts web within a minute; by hand `docker restart marketmind-prod-web` (COMMANDS.md known problem 10).

### Kite session expired
- Symptom: Kite login card says Logged out, prices stale, Insight empty, snapshots not recording.
- Log in again at http://127.0.0.1:4000/system#kite. No restart is needed: market-data reads the new token on its next
  request; jobs waiting with LOGIN_NEEDED continue by themselves.
- **Never** log in on a dev machine (it logs the live machine out).

### Backtest stale or version mismatch
- Symptom: System > Health nightly jobs warn "stale backtest" / version mismatch; cards say "Backtest not available".
  Since D-011 the backtest is advisory, so cards still reach Ready to take; only the advisory line is missing.
- Cause: a deploy changed an input of the fingerprint (`gate_config_version` in
  `mia/replay_lab/backtest/gate_store.py`); the status names which input changed.
- The deploy starts the stale check by itself, and `backtest_stale_rebuild` runs after each close. Off-market you can
  run the backtest now (about 20 minutes; never in market hours):
```powershell
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m batch_scheduler.cli run --job backtest_run --force-session <YYYY-MM-DD>"
```

### Night rest held
- Symptom: the stack is still up late; `rest-log.jsonl` has `rest_held` (or `collector_rest_held`) with one plain reason.
- Read the chain summary (section 1 command, or System > Jobs). Usually a `critical: true` job failed or is still
  waiting for a retry.
- Re-run the failed job off-market with `--force-session` (same form as the backtest command above), or decide to rest
  anyway with `.\scripts\mm.ps1 rest <session>`. The next morning start catches the session up.

### Disk or memory high
- Disk: the watchdog warns at 20 GB free and fails at 10 GB. See System > Storage. Free space:
```powershell
.\scripts\mm.ps1 cleanup -DryRun
.\scripts\mm.ps1 cleanup
docker builder prune -f --max-used-space 6gb
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/run-gate.sh --cleanup
```
  (`cleanup` skips market hours.) Never delete a volume.
- Memory: the watchdog holds heavy test runs below 20 % free and drops the WSL cache. Check usage with
  `docker stats --no-stream`. To free the AI's memory without turning AI off for the day, unload the model with
  `ollama stop <model>` (check with `ollama ps`), not `mm ai off` (known problem 15). Leftover test processes:
```powershell
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/agent-scratch-cleanup.sh --processes --dry-run
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/agent-scratch-cleanup.sh --processes
```
- Never run `wsl --shutdown` inside the freeze.

---

## 11. Dry run for the KT-4 acceptance (off-market)

1. Note the SHA that runs now: the first line of `local-data\deploy-smoke\last-good.txt` (call it `<old>`).
2. `.\scripts\mm.ps1 gate <sha>` on the develop SHA to release -> `RELEASE GATE PASSED`.
3. `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <sha>` -> DEPLOYED, check passed; read the
   new `deploy-log.tsv` row. `last-good.txt` now names `<sha>`.
4. Roll back to `<old>` (it is in `good-history.txt`). A bare `rollback` would restart `<sha>` itself, because
   `last-good.txt` already moved: first `.\scripts\mm.ps1 rollback <old> -DryRun` (REUSE lines), then
   `.\scripts\mm.ps1 rollback <old>`. System > Health all OK.
5. Deploy `<sha>` again as in step 3.
