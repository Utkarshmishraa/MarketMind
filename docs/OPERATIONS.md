# MarketMind operator guide — when nobody is available to help

Everything here is safe to run during market hours unless it says otherwise. MarketMind never places orders, so
no command in this guide can trade. **Runtime: Docker Desktop** (`deploy/docker/compose.yaml`). Every command lives in
one place, [docs/COMMANDS.md](COMMANDS.md), run through `scripts/mm.ps1`; this guide does not copy them.

T-1162/T-1178/T-1204 (21-22 Oct 2026): the WSL/systemd runtime is retired: the desktop launchers (MarketMind, Update,
Repair, Tools, Morning Check, session export/import/study, data build, ban-list load, engine mode, fault drills, crash
report), the `marketmind` and `mia` CLIs, the WSL and Windows watchdogs, the permission and post-update scripts and the
cold-start drill are deleted. WSL Ubuntu-22.04 keeps only the release gate's test environment
(`core/scripts/bootstrap-wsl.sh`). Paths such as `/opt/mia` or `/var/lib/mia` in the feature sections further down
describe the retired WSL layout and are kept as history until each section is rewritten.

## 0. Starting points

| Need | Where |
|---|---|
| Deploy, smoke, gate, dev stack, on-demand AI | `scripts/mm.ps1` ([docs/COMMANDS.md](COMMANDS.md)) |
| Morning start / night rest (T-2063) | `scripts/mm.ps1 start` (the one morning command), `scripts/mm.ps1 rest` (the watchdog runs it after the after-close chain) |
| Start/stop/rebuild the Docker app | `deploy/docker/Run-Docker.ps1` (through `scripts/mm.ps1`) |
| Self-healing | `deploy/docker/watchdog.py` (scheduled task `deploy/docker/Install-DockerWatchdog.ps1`; thresholds in `deploy/ops.conf`) |
| Nightly snapshot and daily cleanup | `deploy/docker/Install-NightlySnapshot.ps1`, `deploy/docker/Install-DailyCleanup.ps1` |
| Backup to an external disk | `Backup-MarketMind-Data.cmd` |

## 0a. The routines, one page each (owner hand-over, T-3753)

The goal: you run, change and push MarketMind alone from VS Code. Each routine below is one short entry: when, which
command (by its row in [docs/COMMANDS.md](COMMANDS.md); this guide never copies a command), what a good result looks
like and when to stop and ask. A routine that changes here changes in its own section further down, not in a second page.

| Routine | When | Run (row in COMMANDS.md "Start here") | A good result | Stop and ask when |
|---|---|---|---|---|
| Morning | every trading day before 09:15 | `start` | every service healthy, go/no-go GO, then the Kite login link (section 1) | a service stays unhealthy after two minutes, or go/no-go says NO-GO |
| Release | after a feature is finished | `guards`, `impact`, then `gate`, then `deploy` (or `release`, which does gate + app + collector) | `RELEASE GATE PASSED <sha>`, then DEPLOYED, smoke passed | the gate fails: read the first failing test, never skip it; never weaken a guard |
| Roll back | a deploy behaves badly | `rollback` (section 4) | the previous commit runs again, named in the record | market-data is involved in session: it needs your written reason (`-OwnerReason`) |
| Collector deploy | only off-market, only for capture changes | `deploy collector` | collector healthy, ticks flowing | any time between 08:15 and 15:45 on a trading day: it is refused, with no override |
| Restore | a data volume is lost or wrong | the "Data volumes" section of COMMANDS.md (restore to the E: drive, never C:) | the restored copy is read-only checked before anything replaces live data | free space on D: is under 150 GB (a restore into the VM once filled the drive, known problem 28) |
| Night rest | by itself after the after-close chain | `rest` (the watchdog runs it) | System > Jobs shows the chain finished, the stack is down | `rest_held` stays set: read the chain summary (section 3) |

**One change, end to end, from VS Code** (the test of this hand-over). Every step is a row of COMMANDS.md:
1. Make a ticket first (`python scripts/tasks.py add ...`, the Board section). Work in your own git worktree on a
   temporary branch (never on `main`, never push to `main`).
2. Change the code with a test that fails on the old behaviour (the Tests section: run only the tests of the area).
3. Before you hand it back: `guards` and `impact` on the worktree must print `GUARDS PASSED <sha>` and
   `PRECHECK PASSED <sha>`.
4. Merge into `develop`, run `gate` on that exact commit, then `deploy` it (in the session hold the deploy restarts only
   the services the change reaches).
5. Check it live (http://127.0.0.1:4000): read the page the change touches, scroll it, press its buttons; only then
   move the ticket to DONE with the evidence (`tasks.py update ... --status DONE --note ...`).
6. Push `develop` and raise the develop to main pull request; you merge it.

**Local development without Kite.** `dev up` starts the local copy on http://localhost:3000 with recorded replay data
(Dev section of COMMANDS.md). A development machine never logs in to Kite: it allows one session per key and a login
there would log the live machine out.

**Never, in any routine:** place, change or cancel an order (the system has no such code); paste a token or password
into a note or a ticket; run `wsl --shutdown` inside the session hold; delete a data volume to free space.
The trader learning track (what the figures mean) is education only and never personal advice.

## 1. Every market morning (before 09:15 IST)

1. Run **one command**: `.\scripts\mm.ps1 start` (or `morning`; T-2063). It starts the local AI (Ollama) and the
   production stack from the last good release (no build), waits until every service is healthy, runs the readiness
   checks (`settings_overview --verify-live`, the morning go/no-go), prints **NEXT: log in to Kite** with the link
   (http://127.0.0.1:4000/system#kite) and waits for the login.
2. Log in to Kite there (the token expires every day; everything uses this one session). That is your only step: once
   Kite is connected the command waits for the instrument list and warm-up (contract facts FRESH), runs the go/no-go
   again and prints the backtest state and last night's chain line. Jobs that need Kite (a catch-up of a missed chain)
   wait for the login on their own (LOGIN_NEEDED) and run as soon as it changes. `-NoWait` stops after step 1.
3. core → **Session control**: the checks should turn PASS (recorder shows PASS after 09:00).
4. The scheduled go/no-go (`scripts/go_no_go.py`, T-1211) still runs by itself Mon-Fri 08:30 IST
   (`deploy/docker/Install-MorningCheck.ps1`); a NO-GO shows in Ideas pre-market checklist.

## 1a. After the close: one chain, then the machine rests (T-2063, owner 26 Oct 2026)

- **One chain.** At 16:00 IST (close + 30 min, `core/config/batches.yaml`; Muhurat and other special sessions move it
  with their own close) the jobs container runs every batch job in the listed order in ONE pass: the evening jobs, then
  the heavy backtest and research jobs that used to wait for 01:30 / 02:00, then `chain_summary`. Each job starts when
  the one before it ends, under its own timeout; a failed job is recorded and the chain goes on. A non-trading day has
  no session, so no chain.
- **What still waits.** Only the jobs that read the day's daily candles (`vix_history`, `replay_universe`) wait inside the chain until the day bars are final (`not_before: day_bars_final`, about 16:05).
  That is only "prices have stopped": **an evening's day close is provisional** (T-3186; 6 Nov: 193 of 223 names held the pre-auction price, Kite's final close seen next morning, time unknown). After the morning Kite login and before the pre-open the corrected closes come in by themselves, nothing to run: ideas re-reads `idea_daily_bars` (System field `daily_close_reread`, the saved scan's `day_close`), the jobs loop's `day_close_reread` re-reads `backtest/day` and `universe/day` (progress in `backtest/day_close_reread.json`, retried every 5 min until the login). Both share market-data's one settled read per token (about 750 Kite reads); a corrected close keeps every held bar. Login after the pre-open: the next evening's chain corrects it instead.
  **Capture check and recovery** (T-3186): `live_reconcile` also writes `reconcile/capture-<session>.json` (indices, F&O stocks, stream-only stocks, options; System > Data shows it). `capture_recover` then fills what is missing from Kite history into `minute_history`, by itself (no read when nothing is lost, at most 100 a run, never in the change freeze, after the next login when Kite is out). A loss still not recovered is one critical alert; nothing restarts.
  **Minute backfill** (T-3187, owner 7 Nov): `session_backfill`, after `backtest_fetch`, reads the session's 1-minute bars of the stocks without derivatives and the option contracts live or the replay asked for into the files the replay reads, by itself. Its own budget, on top of the evening's reads: about 575 Kite reads a night, 4-5 minutes, under market-data's limiter (3 history reads a second, Kite lists no daily cap); a stock complete on the stream costs no read. No login: it runs after the next login. It writes `reconcile/backfill_coverage-<session>.json`; System > Data shows the line, and only the job failing is an incident. **The watchlist on the corrected closes** (T-3190): once ideas' settled scan is saved, the loop's `watchlist_settled` rebuilds the coming session's list once. The evening stream list is not rebuilt: the collector has already read it at its start.
  The heavy jobs (`hold: night`) never start inside the 08:45-15:45 market-day hold. Why the night times went: see the
  header of `core/config/batches.yaml` (office hours replaced by the owner's 26 Oct decision; one job at a time, so no
  shared Kite history budget; the Kite token is safest the same evening).
- **The summary.** `chain_summary` checks every job's result and writes one summary (System > Jobs: GET
  `/api/ideas/batch-health` field `chain`; file `chain/latest.json` next to the
  scheduler state): ok / failed / waiting / not run, when it ended, and "Machine can close at ~HH:MM IST (typical),
  ~HH:MM at the worst" from the measured run times of the last 10 sessions.
- **The rest.** The host watchdog (every minute) reads that summary from the jobs container; once the newest closed
  session's chain is done (no job waiting, deferred or due for a retry) AND every `critical: true` job in
  `core/config/batches.yaml` succeeded (insight_archive, kite_archive, backtest_fetch, backtest_run; T-2098), it runs
  `scripts\mm.ps1 rest <session>` once; otherwise it writes one `rest_held` reason to the rest log and the stack stays up.
  The rest: the production stack stops
  (`Run-Docker.ps1 -Action down`: containers only, volumes and images stay) and the local AI (Ollama) stops. Never
  inside the change freeze, never during a deploy, never for a session you started the machine for with `mm start` (a
  morning catch-up). While it rests the watchdog shows one "resting" row (no incident, no healing, no perf probe). The
  04:30 nightly snapshot still runs (it needs the Docker engine only). Off: `CHAIN_REST_ENABLED=0` in `deploy/ops.conf`.
- **Weekend and holiday nights keep the AI up for news (T-3220, owner 7 Nov 2026).** When the rested session's next
  session is not the next calendar day (a Friday, the day before a holiday, a special-session gap; read from
  `core/shared/session.py`) and the machine's ai-mode is `always`, the rest stops every app service except `ai`
  (`Run-Docker.ps1 -Action down -Service <all but ai>`: the collector's project first as always, then
  `compose rm --stop`) and keeps Ollama running, so news keeps collecting, cleaning and embedding. The resting marker
  lists `kept: ["ai"]`: the watchdog shows "kept running for news: ai" on its resting row, reports and heals nothing,
  and an ai container that restarts in the night does not end the rest. The trading morning's start brings the other
  services up (a running ai is left as it is). Before a trading next day the rest is full, as before. The rest-log row
  says which (`keep_ai`). Off: `REST_KEEP_AI_OFF_DAYS=0` in `deploy/ops.conf` (default 1).
  Log: `local-data\docker\watchdog\rest-log.jsonl`. Code: `deploy/docker/rest_cycle.py`.
- **AI only when used (T-3495, owner 13 Nov 2026: "ai should go down with stack; only up when required or used").**
  `REST_KEEP_AI_OFF_DAYS=0`: every rest stops ai and Ollama. The watchdog (`rest_cycle.ai_demand_step`) starts them
  again (`rest_cycle.py ai-up`: Ollama, then `Run-Docker.ps1 -Action ai-on`, ai added to the resting marker's `kept`)
  when the ideas service asked the AI for something while they were off (`core/ideas/ai_demand.py` writes
  `local-data\docker\restart-requests\ai-demand.json`) and, while the stack rests, for one news run every
  `AI_NEWS_EVERY_MINUTES` (180); ai it started stops again (`ai-down`; Ollama too while resting) after
  `AI_IDLE_STOP_MINUTES` (20) without a use, never inside the freeze. With the stack up an always machine's ai stays
  with the stack. Rest-log rows `ai_start` / `ai_up` / `ai_stop` / `ai_down`. Off: `AI_ON_USE=0`. The collector is never touched.
- **The rest waits for a running backtest rebuild (T-3085).** Before it stops the stack the watchdog reads the rebuild's own
  state over HTTP (`GET /api/ideas/batch-health` on the web front door, `backtest_version.rebuild`: the rebuild's progress
  file; one that wrote no progress for 45 min counts as killed, not running). While it runs, or the state cannot be read,
  the rest waits: one `rest_held` row saying so; then `rest_wait_ended` and the normal rest. Hard limit: `NIGHTLY_RUN_MINUTES`
  before the next `MORNING_START` (`deploy/ops.conf`), so the night's full suite still fits. T-3443 (13 Nov 2026: a chain
  that ended at 07:55 stopped the stack at 07:59 on a trading day): from that limit on, and on a session day from
  `MORNING_START` to `FREEZE_END`, the watchdog never starts a rest; a chain that ends that late only records done (one
  `rest_skipped` row) and the stack stays up. `scripts\mm.ps1 rest` by hand does not wait. `start_failed` now means an attempt that never
  brought the stack up (not a stack that came up and then rested or was being deployed).
- **The collector rests first (T-2344).** The collector does not wait for the whole chain (backtests until ~18:30-19:00):
  on today's verified trading day after the close, once its own end of day is done (the day's tick tape compacted:
  the spool `.compacted` marker) and every `collector: true` job of `core/config/batches.yaml` succeeded
  (live_reconcile, kite_archive: the jobs that read its live bars and tick tape), the
  watchdog runs `scripts\mm.ps1 rest-collector <session>` once: only the collector's project stops
  (`Run-Docker.ps1 -Action feed-down`, the same command the full rest runs first); the app stack keeps running and
  rests after the chain. Never in the change freeze (no override), never during a deploy, never after `mm start`;
  until then one `collector_rest_held` reason per change in the rest log, then one `collector_rest` row. The morning
  start brings both projects up, and the watchdog never morning-starts the stack again for a collector resting today.
- **Stuck jobs hold a rest for a bounded time only (T-3304).** A job that waits (DEFERRED, SKIPPED) or failed with no
  retry left, with nothing else of the chain still to run, holds the night rest (and a `collector: true` job the
  collector's rest) at most `REST_HOLD_MAX_MINUTES` (`deploy/ops.conf`, 120) from the first watchdog run that saw it;
  then the rest goes ahead with one `rest_hold_over` / `collector_rest_hold_over` row and one `incidents.jsonl` row
  naming the jobs. A job still to run or with a retry pending holds as before.
- **The nightly full suite does not depend on the rest (T-3304).** The rest starts it as before and writes one `nightly`
  row; when no rest decided it for the newest closed session, the watchdog starts it itself from
  `NIGHTLY_FALLBACK_MINUTES` (30) before its latest start (`NIGHTLY_RUN_MINUTES` before the next `MORNING_START`), once.
- **The trades price stream off market (T-3305).** While the collector rests (shared.session's quiet spell) the trades
  tick feed shows "collector resting" and retries after 30 s, 60 s, 120 s, then every 300 s (one INFO
  `personal_tick_stream_resting` line each, with the error message); in session it retries every 2 s and logs
  `personal_tick_stream_down` as before.
- **Which version starts in the morning (T-2442).** One file says what should run:
  `local-data\deploy-smoke\desired.json`, per service the commit, who set it, when and why. Only `mm deploy` and
  `mm rollback` write it (the collector has its own, `desired-collector.json`, written by
  `mm deploy collector`). `mm start` and the watchdog's morning start start exactly that, from the images already on the
  machine; they never build. If an image is missing they stop before starting anything and name it
  (`refused (T-2442 image pre-flight): missing marketmind/<service>:<sha8>`): deploy a gated commit. After a deploy
  of some services (an in-session deploy restarts only what the change reaches) the file names two commits and the
  morning start keeps both, so such a deploy is never undone by the next start. `last-good.txt` is still the record of the last deploy that passed its check. A deploy that is cut
  off (Ctrl+C, a closed window, a reboot) leaves the file saying `deploying`; the morning start then starts what ran
  before it, never the unchecked version.
- **One deploy at a time (T-2442).** A deploy, rollback, collector deploy or start holds
  `local-data\deploy-smoke\deploy.lock` while it runs. A second one stops at once and names the first
  (`T-2442: another deploy is running ...`); run it again when the first has finished. The watchdog neither starts nor
  rests the stack while the lock is held; the night rest takes the same lock. If a deploy crashes, its lock goes with
  it: nothing to delete by hand. A lock held longer than `DEPLOY_LOCK_MAX_MINUTES` (deploy/ops.conf, 120), or whose
  process is gone, is called stale: the watchdog stops waiting for it and writes one `deploy-lock` incident; look at
  that process (a deploy window left open on a prompt) and close it.
- **A deploy during the night rest (T-2442)** says `the stack is RESTING`, starts the app stack on the new version
  (for a one-service deploy the other services from `desired.json` first), then removes the resting mark and records
  that session as awake (one `deploy_woke` row in the rest log), as `mm start` would. The collector stays at rest until
  the morning start. The stack then stays up for the night; the morning start finds it up and does nothing.
- **Not done in the evening any more** (the stack is down): the 17:30 / 19:00 / 21:30 ban-list slots; the morning
  slots (07:30-08:55) take the list once `mm start` ran. A failed job's 15 / 60-minute back-off retry runs only while
  the stack is up; the next start's recovery pass catches the session up.

## 2. Everyday checks

| Goal | Where |
|---|---|
| Container health | `docker ps` (health column), `docker logs <container>` |
| Every service's warnings, errors, job results, restarts and incidents together | System › Logs (`/logs`, owner only; T-3414). `docker logs` is still the full console of one container (and the only one for ai) |
| Kite session state, today's risk state | the quick checks in [docs/COMMANDS.md](COMMANDS.md) |
| What restarted and why | the Docker watchdog log and incidents (`deploy/docker/watchdog.py`) |

## 3. Something is wrong — what to do

| Symptom | Do this |
|---|---|
| A container is unhealthy | Wait 2 minutes (the Docker watchdog restarts it at most `RESTART_BUDGET` times an hour), then check `docker logs`. Redeploy the last good SHA (`scripts/mm.ps1 deploy <sha>` or `mm rollback`; T-3802: any time, in session only the services whose code differs restart, market-data only with the owner's reason) |
| A service card on System › Health is WARN / FAULT / UNAVAILABLE (T-1519) | Its header has **Restart…**: the drawer says why (the board's verdict, its reasons and what the watchdog saw), what a restart does and costs (`deploy/docker/services.json` `restart`), the command to run by hand (docs/COMMANDS.md) with a Copy button, and a Restart button behind a confirm dialog. The button only asks: ideas records one request, the **host watchdog** decides and runs it on its next run (about a minute) and the answer shows on the card (`Restart · done / refused / failed`, the reason in the drawer). Rules the watchdog enforces itself: the name must be in services.json and have a container; collector, jobs and ideas are refused 08:15-15:45 IST on a trading day unless you ticked the in-session cost; at most `OWNER_RESTART_BUDGET` (deploy/ops.conf, 2) per service per hour; one request at a time; a request older than 10 minutes, or one during a deploy, is refused. Every decision is one `owner-restart` row in `local-data\docker\watchdog\incidents.jsonl`; the last results are in `local-data\docker\watchdog\restarts.json`. No watchdog report for 10 minutes = the button is off and the page says to run the command by hand |
| "Kite session expired" / prices stale / Insight empty | System → Kite (`/system#kite`) → log in again. No restart needed: Insight data reads the new token on its next request (`market_data/kite.py` `credentials()`) |
| Snapshots not recording after 09:15 | the snapshots status endpoint → read `last_error`; usually Kite login (log in again; the next snapshot picks the token up by itself) |
| Every decision says NO_TRADE | Normal. Read the reasons in the Orchestrator. `DAILY_RISK_STATE_UNAVAILABLE` → the tracker container; `OPTION_*_UNAVAILABLE` → Kite login / before 09:15 |
| DAILY_BUDGET_USED "Realised net loss today ₹… has used your daily budget ₹… (3 R)" | Information only (D-006, T-400): nothing is blocked and no order is placed. The daily budget is `daily_limit_r` x 1R, and 1R is your `risk_pct` x Kite start-of-day cash (GET /api/ideas/risk-day). You decide whether to trade on |
| AI answers are slow or failing | Ignore during the session (advisory only, on demand: `scripts/mm.ps1 ai status`) |
| Backtest stale / version mismatch on System > Health, cards say "Backtest not available" | A deploy changed an input of the backtest fingerprint (`gate_config_version`, `core/backtest/core/gate_store.py`; the status names the input). Advisory only since D-011: cards still reach Ready to take. owner 19 Nov 2026: while `loop.stale_rebuild.on_deploy` is false (batches.yaml) no deploy, `backtest_stale_rebuild` or `backtest_run` rebuilds by itself and the previous results stay in use, labelled; start it by hand off-market with `python -m backtest.core.stale_check --rebuild --force` (docs/COMMANDS.md, Backtest rebuild by hand). With the switch true: `backtest_stale_rebuild` runs after each close; off-market run `backtest_run` now with the `jobs.cli run --job ... --force-session` pattern of section 7 (about 20 minutes, never in market hours) |
| The stack is still up late (`rest_held` / `collector_rest_held` in `rest-log.jsonl`) | Read the chain summary (System > Jobs): usually a `critical: true` job failed or waits for a retry. Re-run it off-market with `--force-session`, or rest anyway with `mm rest <session>`; the next morning start catches the session up |
| Disk or memory high | Disk: the watchdog warns at 60 GB free and fails at 10 GB; System > Storage reads Watch under 150 GB and Act now under 60 GB on its Data drive row (T-3889: the drive's own free space from the watchdog, never the VM disk; what fills it, days left and what the compaction gives back) (`deploy/ops.conf` DISK_WATCH_GB, DISK_WARN_GB; owner 16 Nov 2026); free space with `mm cleanup [-DryRun]` and the gate's `--cleanup`, never by deleting a volume. Memory: `docker stats --no-stream`; free the AI's memory with `ollama stop <model>`, not `mm ai off` (COMMANDS known problem 15); leftover test processes: `scripts/agent-scratch-cleanup.sh --processes`. Never `wsl --shutdown` inside the freeze |
| Collector (live-signals) stream down in session | An alert, not an automatic restart: ticks lost in the gap are lost for good; its card says what a restart costs. T-3484: Docker never restarts the collector either (restart "no"): a crash in session stays an incident until the owner acts (`scripts\mm.ps1 start` starts it from its image); after a PC or Docker restart the watchdog's start step starts it by itself. Never deploy it in session. One dated exception (owner, 7 Nov 2026: "exception this sunday"): on Muhurat Sun 8 Nov 2026 only, `deploy/ops.conf` `COLLECTOR_SESSION_DEPLOY_ON` lets `scripts\mm.ps1 deploy collector <sha>` run inside the freeze (13:20-15:50) so a stream problem can be fixed that day. It costs the ticks until the collector is back and a back-fill, and the command prints and logs that. The gate is refused inside the freeze, so have the fix gated before 13:20 or pass `-NoGate '<reason>'`. Owner restart, rest and every other date stay refused. Emptied 12 Nov 2026 (T-3159): no collector change in the freeze on any date now |
| The collector logs `Collector stalled`, market-data logs `Engine ticks read skipped` many times, or the collector's memory is near its limit (19 Nov 2026: at its 1 GiB limit it stalled for up to 20 s and one stall closed a healthy Kite socket: 24.5 s of ticks lost) | Nothing restarts it. Read its `/health` inside the container ("After a deploy" below): `receive` (pauses of the process counted in `stalls` / `last_stall`; the age of the newest frame, packet and fed tick tells a silent Kite from a busy collector), `loop_lag`, `disk.spool_fsync` (how long the disk took for the tick spool; it no longer waits on the event loop), `gap_refills` (the day's feed breaks and what was refilled) and `readiness.segments` (stocks and F&O each judged in their own session: stocks stop at their close, F&O is watched to its own). Memory: `docker stats --no-stream marketmind-prod-collector` against its 2g limit (compose.feed.yaml); raising it live needs the owner's word (`docker update --memory`, no restart) and the memory budget below. A pause is never read as a silent feed: the socket is closed only after `ws.stale_after_s` of silence the collector was awake to see |
| An alert / log line says `<index> has had no ticks since HH:MM` (or `ticks arrive but its 1-minute series ends at HH:MM`); System > Data collection shows an act row for that index (T-4232, 19 Nov 2026) | The collector judges every recorded index spot (the engine's NIFTY 50 / NIFTY BANK / NIFTY FIN SERVICE and the six stream-only ones: MIDCPNIFTY, NIFTYNXT50, SENSEX, BANKEX, NIFTYFPI, SENSEX50) in its own INDEX continuous session (`shared.session.index_feed_judged_from`; never frozen 15:15-15:35, never a weekend). Silent = no tick for `INDEX_SILENT_AFTER_S` (120 s) and a series behind = its newest closed bar trails the tick minute by `INDEX_SERIES_BEHIND_MIN` (3): both UNCALIBRATED (the tapes of 17-19 Nov hold every index with a longest gap of 3.4-4.1 s, 16-20.6 s over a reconnect). One WARN line, one CAPTURE_LOSS alert per index (`index_feed_check`, resolves by itself), and the minutes are refilled from Kite's candles (the engine's three through the gap refill; a stream-only index by reading its minutes through market-data and putting the ones its series lacks, a stream minute is never replaced). Read `index_feed` in the collector's `/health` (per index: last tick time, silence, series end, open incidents, the day's refills). Nothing restarts; a failed refill keeps the minutes marked missing (readers use Kite history) and is one WARN line |
| Git says `Unable to create '...\.git\index.lock': File exists` | Another Git is running or one crashed. `Get-Process git -ErrorAction SilentlyContinue` must print nothing (wait, or restart the PC); then `Remove-Item .git\index.lock` in the MarketMind folder and repeat the command |

## 4. A deploy broke something — roll back

A deploy through `scripts/mm.ps1` runs the post-deploy smoke and, when it fails, puts back by itself what
`local-data/deploy-smoke/desired.json` wanted before it (T-2442: per service; after a deploy of some services that is two commits;
before the first deploy with the record, `last-good.txt`), from the images already on the machine, and the record then
names what runs again. If the new version deploys but behaves badly, redeploy the last good SHA or `mm rollback`
(T-3802: any time; in session only the services whose code differs restart, market-data only with the owner's reason).

After a rollback the scheduled data copies run with the rolled-back image's own tools. The host script
`deploy/docker/Volume-Copy.ps1` asks that image's snapshot tool to copy one volume (`--volume`). An image built before
24 Oct 2026 (T-1558) does not know that option. The after-close copy then retries without it and copies the whole volume,
refetchable caches included, so the copy is a little bigger but still verified. `copies.jsonl` and the day's `report.json`
name those volumes under `volume_arg_unsupported`. Nothing else needs doing; the next deploy of a current image takes
the one-volume copy again.

## 5. Safety rules (never change these yourself)

- Mode stays **SHADOW** (`/api/ideas/status`).
- MarketMind never places, modifies or cancels orders. Your manual trades are separate — note them on
  **Session control → Note something odd** (contract, side, entry/exit time and price) for the after-close review.
- Never paste tokens, passwords or account numbers into notes, chats or tickets.

## 6. Services, ports and where data lives

The services, their ports (only the web app publishes one: 127.0.0.1:4000 live, 127.0.0.1:3000 for the local copy)
and every route from the browser to a service: [routes and environments](architecture/routes-and-environments.md).
Ollama (local AI models) runs on the PC itself, port 11434.

Data (T-946, owner 22 Oct 2026): the live data is in **Docker named volumes** (ext4 inside the Docker VM, on the Docker
Desktop disk), not on D:. T-841 measured the D: bind 100-200x slower per SQLite commit (22 Oct: 1000 commits 2852 ms vs
22 ms; 20000 tape appends 11202 vs 9 ms), and Windows/WSL processes cannot see its SQLite locks. The one list is
`deploy/docker/data-volumes.json`; compose mounts them at the same container paths as before.

| Volume (prod) | Former D: folder | Holds (writers) |
|---|---|---|
| `marketmind-prod-orchestrator-state` | `orchestrator-state` (minus `morning-check`) | orchestrator / evidence / observability / paper-ledger SQLite, scheduler state, market events, settings snapshots (ideas, jobs) |
| `marketmind-prod-tracker-state` | `tracker-state` | tracker SQLite (trades; jobs reads it read-only) |
| `marketmind-prod-insight-data-state` | `insight-data-state` | instrument master, snapshots.db, daily instrument files (market-data, jobs; collector reads) |
| `marketmind-prod-replay-data` | `replay-data` | quote tapes (`live_sessions`), signal-engine ticks/bars/spool + engine.sqlite3, backtest cache, minute history |
| `marketmind-prod-server-state` | `server-state` (minus `.env.local`) | news.db, chroma, logs, session exports (server) |
| `marketmind-prod-server-candles` | `server-candles/zerodha` | candle cache (server) |
| `marketmind-prod-kite-limiter` | `kite-limiter` | shared Kite rate-limiter state (five services) |
| `marketmind-prod-aiad-state` | `aiad-state` (minus `session_token`, regenerated at start) | ai SQLite (ai) |
| `marketmind-prod-client-cache` | `client-cache` | Next.js cache (web; disposable, not copied) |

Still bind folders under `local-data/docker/` (secrets, host-written or hand-edited, rarely written): `secrets`
(service token), `aiad-client` (ai client token), `insight-session` (`session.env`), `server-state/.env.local` (the
Kite env file, mounted at `/var/lib/mia/server-kite`; the server writes it by atomic rename), `server-candles/config`
and `server-candles/tickers`, `orchestrator-state/morning-check` (written by `scripts/go_no_go.py` on Windows),
`watchdog` (the host watchdog), `archive-outbox` (read by `Mirror-Archive.ps1`). The other D: folders under
`local-data/docker/` are the frozen pre-migration copy (the rollback), not live data: never edit them.

Copies: hourly 09:00-16:00 IST on trading days a low-priority safety copy of every database and today's tapes into the
volume `marketmind-prod-safety` (newest 3); after the close (16:10, once a day) a verified copy of every volume to
`local-data/volume-backup/<date>/<volume>/` (the newest day; an older day is deleted only once its verified copy is on
the external drive; T-3084: the Run-Docker lock is held only while the volumes are copied, so a deploy never waits for the
external drive, and that copy and the delete behind it hold their own lock, `Global\MarketMind-ExternalCopy`: a second
copy waits 20 min then stops, `Compact-Disks.ps1` refuses); the nightly snapshot (04:30, `local-data/snapshots`) reads the volumes too, leaving out secrets, the web build cache and refetchable caches (T-1558: the market-data history cache
`insight-data-state/history_days.sqlite3`, refilled from Kite after a restore; the list is the stores marked `"snapshot": {"excluded": true}` in `core/config/storage_stores.json`).
`deploy/docker/Copy-BackupToDrive.ps1` copies the newest verified one of those (nightly snapshot with a passed restore
drill, or after-close copy) to the external disk, never the live files (`Backup-MarketMind-Data.cmd [F:\MarketMind-Backups]`,
default `E:\MarketMind-Backups`; it checks every file's SHA-256 and keeps its newest 2 copies of each kind; re-check a copy with
`-Verify <folder>`; the Kite key, secret and session are never in a copy: enter them again in Settings after a restore).
T-3028 (owner 6 Nov 2026): both copies are incremental and compressed: the newest verified copy is the base, an
unchanged file is a hard link to its verified copy there, a changed database or text file is stored gzip-compressed
(`<path>.gz`, checked by its own SHA-256 and by the SHA-256 of what it decompresses to), so every copy is still a full
tree that verifies and restores file by file (the restore drill decompresses and re-checks every database). Measured on
the 5 Nov copy: the full tree 12.8 GB is 5.4 GB compressed, and a day changes about 5.4 GB raw = about 1.3 GB written.
The nightly snapshot is copied to the external drive right after it verified, and older snapshots on D: are deleted
only once that copy exists (`Snapshot-Retention.ps1`).
T-3541: the nightly snapshot then runs the restore drill of the copies ON the external drive itself
(`python -m data_backup.snapshot external-drill --target E:\MarketMind-Backups --scratch-root E:\MarketMind-restore`, from
`core`): since 16 Nov 2026 it takes the newest finished copy (COPIED_FROM) of EACH kind, the nightly snapshot and the
after-close volume backup, restores each into a new `restore-drill-<time>` folder under `E:\MarketMind-restore`, re-checks
every file's bytes, every database's integrity and row counts and that every manifest is finished, deletes each restored
tree once it passed (room for the largest one only) and writes its receipt `restore-drill.json` (history
`restore-drill.jsonl`, one entry per kind under `copies`) next to the copies; the copies and the live data are never
changed. Off-market only (shared.session), at most every `deploy/ops.conf` `EXTERNAL_DRILL_EVERY_DAYS` (7) days after a
passed drill; a failed one is tried again the next night, keeps its scratch folder for inspection and raises a plain
incident (one `external_drill` line in `local-data/snapshots/nightly.jsonl`). Run it by hand off-market with `--force`.
T-3789 (19 Nov 2026): a whole drill takes about 3 h and runs last in the 04:30 task, behind a snapshot of over 2 h, so a
weekday night leaves it 90-115 min (17 Nov: stopped at the pre-open and written down as failed; 18 and 19 Nov: not
started). It is now done in parts over the nights it needs: it starts when 30 min or more are left before the hold
(`Nightly-Snapshot.ps1 -DrillMinMinutes`), is told that time (`--budget-minutes`), records every manifest folder that
restored and verified at once (`continues` in the receipt) and, stopped for the market or its time, reads "restore
drill in progress: N of M parts" (waiting, never failed). The next night restores only the remaining parts of the same
copies while they are still on the drive (the drive keeps the newest 2), else it starts again with the newest; it
passes only when every part of every kind passed, and a real fault fails it as before.

What each backup holds, and which one a recovery needs (16 Nov 2026):

| Backup | Where | Holds | Leaves out |
|---|---|---|---|
| Hourly safety copy | volume `marketmind-prod-safety` (newest 1) | every SQLite database (online backup) and today's live tape/bar files, in session only | everything else; not a full tree, never copied off the PC |
| After-close volume backup (16:10) | `local-data/volume-backup/<date>/<volume>/`, then `E:\MarketMind-Backups\<PC>-volume-backup-<date>` | every data volume of `data-volumes.json` with `copy` (all but the web cache), one verified snapshot per volume, laid out by volume key | secrets, each volume's refetchable caches (T-1558), the raw capture originals and replay-check (P2), the host bind folders |
| Nightly snapshot (04:30) | `local-data/snapshots/<stamp>/`, then `E:\MarketMind-Backups\<PC>-snapshot-<stamp>` | the data root with every volume laid over its old folder name, so the night's job results too, plus the host bind folders under the data root (morning check and the others above; secret files left out) | secrets (Kite env file, service and client tokens), refetchable caches, the raw capture originals and replay-check (P2), the web cache |

Since 16 Nov 2026 (storage audit P2) both the after-close backup and the nightly snapshot also leave out the whole raw
capture originals (`replay-data/market_minds/raw/date=*/raw-*.parquet`, about 3.3 GB a session; their reduced copy
`raw/date=*/reduced/` stays in) and the 8 Nov replay investigation (`jobs-state/replay-check`, read by nothing). The one
list is the storage registry `core/config/storage_stores.json` (`snapshot.excluded` with `paths`); each manifest names
it (`excluded_patterns`). The raw originals reach the external drive by their own path: the Kite archive
(`E:\MarketMind-archive\date=<day>\raw_ticks`, Mirror-Archive.ps1, verified file by file), kept there with
`deploy/ops.conf` ARCHIVE_RAW_KEEP_EXTERNAL_SESSIONS = 0 (every day kept whole; a number N keeps N sessions, then only
the reduced kept set, bars and summary, `raw-pruned.json` saying what went: the owner decides). On the live volume the whole raw day stays
`signal_engine.yaml` `capture.keep_raw_sessions` (3) sessions; the D: outbox copy goes as soon as its external receipt
verifies and the live originals are gone. A reader of an older day (the Test-a-day package block) says "raw ticks for <day> are archived on the
external drive" instead of failing.

A full recovery of the live databases uses the newest verified **after-close volume backup**, plus two things it no
longer carries: the raw capture days from the Kite archive on the external drive (copy `date=<day>\raw_ticks\*.parquet`
back to `market_minds/raw/date=<day>/` for the days a replay needs). The F&O end-of-day store stays in every backup
(its source, the bhavcopy zips in `local-data/bhavcopy-inbox`, is in no backup; since 17 Nov 2026 Mirror-Archive.ps1
copies the whole inbox to `E:\MarketMind-archive\bhavcopy-inbox` each night, with a `manifest.json` and the
`mirrored.json` receipt in the inbox once every file's SHA-256 matched on the drive; copy it back to restore). The weekly external restore drill proves both backup kinds (the newest
snapshot copy and the newest volume-backup copy); the Kite archive days are verified by Mirror-Archive.ps1 each night.
The volume backup itself: it is per volume, so each
`<date>\<volume>` folder restores one-to-one into its named volume (`data_backup.snapshot drill --backup <folder>\<volume>
--scratch <new folder>` restores and verifies it; then copy the restored tree into the empty volume with the stack
stopped, as `docs/COMMANDS.md` Data volumes shows), and it is the copy replays read. The nightly snapshot is the newer
point in time (it adds the night's job results and the host folders); use it when the volume backup is older or damaged,
mapping each folder back by `data-volumes.json` `host_dir`. Neither holds a secret: after a restore enter the Kite key and
log in again in Settings and run `-Action aiad-token`. A day or snapshot that is only on the external drive (moved there
by hand, finished with its receipt) counts as kept there (`Snapshot-Retention.ps1` names them, `kept_external`).

Results are recorded per part (16 Nov 2026): the D: backup's row says what the D: backup did, and every step that writes
to the external drive has its own row (`copies.jsonl` mode `external-copy`; `nightly.jsonl` events `external_copy`,
`external_drill`, `mirror`), so a failed external step never marks a finished backup failed; the page's External drive
row names the failed step, its reason and the command to run it again. After repairing a copy by hand, write the day's
state again from the markers: `powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Volume-Copy.ps1 -Mode
after-close -Recheck [-Day yyyy-MM-dd]` (appends new rows, never edits old ones). A folder of the final name already on
the drive is accepted when it is the same backup verified file by file, else moved aside as `<name>.replaced-<time>`
(T-3788: named in the copy's result line and `copy_status.json`, removed after `BACKUP_REPLACED_MAX_DAYS`, 0 = kept,
awaiting the owner). Each step of the nightly snapshot waits at most `-StepMaxMinutes` (240); a hung step is stopped
with its children and its row says so. `Compact-Disks.ps1` never starts within `COMPACT_SNAPSHOT_GAP_MINUTES` (180) of
the nightly snapshot or the trading morning, or the longest measured run (`compact-disks-last.txt.minutes`) when longer.
The live checkout is `D:\MarketMind`, so the host data root is `D:\MarketMind\local-data` (git-ignored). Disk: the volumes grow inside the Docker Desktop disk (C: unless
its data root was moved): check with `docker system df -v`. Commands, rollback and restore: `docs/COMMANDS.md`, Data volumes.
The WSL paths (`/opt/mia/...`, `/var/lib/mia/...`) and the WSL permission tooling (`marketmind perms`, runtime-perms and
operator-group scripts) are retired (T-1204).

### 6a. Secret and session files (T-1774, review MM-10)

Every file below holds a credential. Never open, print, copy into a ticket or commit one; check a file only by its
presence, size or time. All live under `local-data/docker/` (git-ignored) on the host; "mounted" is the path inside
the containers. On Windows the files keep the user profile's NTFS permissions (Docker Desktop ignores mode bits); on a
Linux host the modes shown apply.

| File (host) | Mounted at / by | Holds | Permissions | Rotation | Backups |
|---|---|---|---|---|---|
| `server-state/.env.local` | `/var/lib/mia/server-kite/.env.local` (`SERVER_KITE_ENV_FILE`), server, read-write | Kite API key, API secret and the day's access token | written only by the server (atomic rename); keep it readable by the server user only | access token: at every Kite login (Kite expires it each morning); key/secret: on the Kite developer console only | excluded (`data-volumes.json` server-state `exclude`, nightly snapshot leaves secrets out) |
| `insight-session/session.env` | `/var/lib/mia/insight-session/session.env` (`INSIGHT_KITE_SESSION_FILE`), written by the server, mounted read-only where it is read | the read-only market-data copy of the API key + access token (`kite_auth_service.sync_insight_kite_session`; removed when the token is gone) | read-only bind for its readers | follows every Kite login (same token) | excluded (bind folder, not a volume) |
| `secrets/service-token` | `/run/marketmind/service-token` (`MARKETMIND_SERVICE_TOKEN_FILE`), read-only in web and every core service, not ai | the write-route token between core services (T-1190), 32 random bytes as hex | folder 0750, file 0640, group 10001 on Linux | created once by `Run-Docker.ps1` when absent; to rotate delete it, then run the deploy (all services restart with the new one) | excluded |
| `aiad-client/client-token` | `/run/aiad/client-token` (`AIAD_CLIENT_TOKEN_FILE`), read-only in server and ideas | core's ai client token (T-795) | read-only bind | `Run-Docker.ps1 -Action aiad-token` after deleting the file (it revokes the old client first); restart server and ideas | excluded |
| `aiad-state/session_token` (in the `aiad-state` volume) | ai's own data dir, ai only | ai's local session token | 0600 (best effort) | new on every ai start | excluded (`data-volumes.json` aiad-state `exclude`) |

No other file of the stack holds a secret: databases, logs, deploy evidence and the board must not contain one. A new
secret file is added to this table, to the snapshot exclusions and
to `data-volumes.json` `exclude` in the same change.

## 7. Training-data archive (T-183)

The Kite subscription ends around **4 Nov 2026**; every recorded session before then cannot be fetched again.
After each session the `insight_archive` job (jobs container, `core/config/batches.yaml`: 30 min after the close on
trading days; a run missed while the stack was down catches up on the next start) exports every completed, not yet archived session to
`/var/lib/mia/jobs/archive/YYYY-MM-DD/` (T-1640: the jobs-owned volume `jobs-state`; market-data reads it read-only):

- `chain_snapshots`, `chain_rows`, `index_snapshots` `.jsonl.gz` — that day's minute option-chain snapshots;
- `minute_bars.jsonl.gz` — that day's candles from the `fetch_minute_history` files (added on a later run when the
  bars are fetched after the archive was written; the original files are never changed);
- `manifest.json` — row counts per table and symbol, sha256 and size of each file, creation time, code commit.

Snapshot pruning (`INSIGHT_SNAPSHOT_DAYS`, T-3028: the last 5 trading days before today stay) **never deletes a day
without a verified archive** that holds all of its snapshots, AND without that day's Kite archive verified on D: with
its external-drive receipt (`mirrored.json`, written by `Mirror-Archive.ps1` after every file matched on the external
drive; the archive day then stays in `archive-outbox` as the D: compressed copy). Kept days and why are reported in the
Operations log (`insight_snapshot_prune_kept`); a pruned day keeps its ATM IV (`atm_iv_daily`) for the option guide.
The nightly compaction then gives the freed space back (`data-volumes.json` `compaction.also`). The prune runs once a
day outside the change freeze, in the background (never while the recorder records in session); its result is
`snapshot-prune.json` next to `snapshots.db` (System > Storage). **Never roll the host scripts back to a
`Mirror-Archive.ps1` older than T-3028 once receipts exist:** the old script deletes each outbox day after the copy, and
those D: archive days are then the only copy of the raw days the live stores already dropped besides the external drive.

| Task | Command (PowerShell) |
|---|---|
| Archive now (never in market hours) | `docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job insight_archive --force-session <YYYY-MM-DD>"` (the pattern in [`COMMANDS.md`](COMMANDS.md)); log: `docker logs --tail 50 marketmind-prod-jobs` |
| Did it run? | `docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli status"` (last successful session per job) |
| What is archived, sizes, estimate to 4 Nov | `docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m market_data.archive --list"` |
| Check every checksum | same command with `--verify` (exit code 1 and `FAILED` lines when a file is damaged) |
| Restore a day into a separate database | same command with `--restore 2026-10-05 --db /var/lib/mia/insight-data/restored.db` (without `--db` it loads into the live `snapshots.db`; minutes already there are kept) |

Settings (the jobs container's environment in `deploy/docker/compose.yaml`; defaults in brackets): `MIA_ARCHIVE_DIR`
[`/var/lib/mia/jobs/archive`, also set read-only in market-data], `INSIGHT_ARCHIVE_REQUIRED` [on; `off` lets pruning delete unarchived days],
`MIA_MINUTE_HISTORY_DIR` [`/opt/mia/replay_lab/data/minute_history`], `MIA_ARCHIVE_UNTIL` [2026-11-04, for the
estimate], `MIA_ARCHIVE_CLOSE_MARGIN_MIN` [10]. One session is about 3-4 MB (2 symbols x 375 minutes x 82 strike
rows, plus about 1 MB of bars for 235 symbols), about 75 MB until 4 Nov. Copy the archive folder off the machine
from time to time: `docker cp marketmind-prod-jobs:/var/lib/mia/jobs/archive D:\MarketMind-archive`.

Tickets and owners: [`BOARD.md`](BOARD.md).

## 7a. Session day: what the answers mean (folded from the session-day and owner-away runbooks, T-2529)

Before 09:15: `mm start` (section 1), Kite login, go/no-go GO, every service healthy on System > Health, recording on
(`curl.exe -s http://127.0.0.1:4000/api/market-data/snapshots/status` -> `"recording": true`, `last_minute` moves every
minute after 09:15). Telegram forwarding stays off. Your positions appear in Ideas and Trades pages by themselves;
add a note on a trade for anything core cannot see.

| Block on a card | Meaning (none of these is an error) |
|---|---|
| `OPTION_PREMIUM_UNAVAILABLE`, `OPTION_SPREAD_UNAVAILABLE` | no fresh Kite quote / bid+ask for the contract (before 09:15, or Kite logged out) |
| `EXCESSIVE_BID_ASK_SPREAD`, `INSUFFICIENT_OPTION_*` | a real quote, too wide or too thin per `config/risk.yaml` |
| `DAILY_RISK_STATE_UNAVAILABLE` | decisions could not read today's trades from the trades service: fail closed; check its card and `docker logs --tail 50 marketmind-prod-trades` |
| `PROVIDER_DISAGREEMENT` | fewer than two independent fresh price sources agree; Kite-derived data never counts twice (T-148) |
| `EXPIRY_DAY_EARLY_BLOCK` / `EXPIRY_DAY_CAUTION` | the contract expires today (Kite's real expiry, T-157) |

AI failures (`/api/ideas/ai-validations` `error_code`; core keeps running): `AIAD_UNAVAILABLE` -> `mm ai status`
and `docker logs --tail 50 marketmind-prod-ai`; `MODEL_UNAVAILABLE` -> Ollama / the model (`ollama list`); `TIMEOUT` /
`INVALID_RESPONSE` -> model overloaded or answer failed validation; `AUTH_FAILED` -> the ai client token (section
6a); `RESOURCE_EXHAUSTED` -> more than 3 queued.

Where the session's record is: decisions and their immutable evidence, `ai_validations` and `delivery_outbox` in the
orchestrator database (volume `orchestrator-state`); minute chain snapshots in market-data's `snapshots.db`; risk-day
state at `/api/trades/risk-day`; evidence of one decision at `GET /api/ideas/evidence/{decision_id}/image`.

| What you see | Do this |
|---|---|
| Phone / Tailscale link does not open | `tailscale.exe status`; if stopped, tray icon -> Connect; then `tailscale.exe serve status` (section 11) |
| http://127.0.0.1:4000 does not open, no `marketmind-prod-*` containers | the night rest ran or the PC restarted: `mm start`, then log in to Kite (normal every morning) |
| `mm start` prints `stack start FAILED` | the line above names the cause; `Run-Docker.ps1 -Action up -Ref (Get-Content local-data\deploy-smoke\last-good.txt) -ReuseImages` shows the full error |
| A page is broken after a deploy | `mm rollback` (`-DryRun` first; in market hours one service only) |
| "Kite not connected" | log in at http://127.0.0.1:4000/system#kite; a single 403 on one quote is not a logout (T-2064) |
| Morning NO-GO | the line after "NO-GO because"; "last night's batch chain" after a release or a skipped night is expected; otherwise run the session on the deployed release and write it on the board, never hot-fix it in session |
| Slow pages after the close | expected while the after-close chain runs; it ends with "Machine can close at ~HH:MM" |

When Claude is away, the owner or Codex never deploys, changes `deploy/ops.conf` or the gate, deletes volumes or
backups, stops the stack in the freeze or flips a trading switch; record what happened on the board (`tasks.py add`, P1).

## 8. New since 5 Oct 2026 (what each piece does and how to check it)

| Piece | Check | If it is wrong |
|---|---|---|
| Release gate (every release) | `scripts/mm.ps1 gate` ([`COMMANDS.md`](COMMANDS.md)) ends with RELEASE GATE PASSED | Do not push; the FAIL lines name the suite and test |
| Risk gate on approval cards (T-181) | Each pending card shows PASS / BLOCK / UNAVAILABLE with reasons; reward:risk 1.5 comes from `core/config/risk.yaml`; the per-trade and daily rupee checks are removed from the gate (T-400: size is shown against 1R = your `risk_pct` x Kite start-of-day cash, advisory) | UNAVAILABLE "needs a live quote" is normal in phase 1; BLOCK means a limit is broken — the card is still shown |
| Trailing-stop notices | STOP_TRAILED cards give the new stop, current premium and next/final target (`exits.trailing` in `core/config/ideas.yaml`) | Set `mode: "off"` there and deploy to stop them |
| Kite contract facts (T-189) | `curl.exe -s http://127.0.0.1:4000/api/ideas/contract-facts` (through the web app: no service publishes a port) — NIFTY FRESH after 08:35 IST | CONTRACT_FACTS_MISSING/EARLY blocks NIFTY ideas on purpose: check the market-data service is healthy (System > Health, `docker ps`) |
| After-close batches (T-024) | `docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli status"`; `docker logs --tail 50 marketmind-prod-jobs` | It retries missed days on the next run; exit 75 (busy) is normal |
| Historical backtest (T-190) | Approval cards show a Backtest row (REAL_OPTION or MODELLED); `docs/ARCHITECTURE.md` section 11 | "UNAVAILABLE" until the nightly fetch/run has data for that symbol; fetches never run 08:45-15:45 IST |
| Manual trade journal (T-166) | core Session control → Manual trades; records are evidence only | Never changes core's risk or notifications |
| ai model admission (T-117) | ai → Overview → Model admission: why a model is allowed or refused (VRAM/RAM after reserves) | A refusal means the model is not loaded at all — see the reason shown |

## 8a. News meaning search and story briefing (T-3109, T-2453)

A News story's drawer holds its briefing (`GET /api/broker/news/{id}/briefing`): what is known (local model, every sentence
checked by code against the reports it cites), earlier related stories (30 days), the price since the first report (recorded
bars, `GET /api/market/recorded`, no Kite call) and what it touches. Code: `ai/src/aiad/news/vectors.py`, `briefing.py`,
`core/broker/src/services/news_briefing.py`, `core/web/components/ai/news/StoryBriefing.tsx`. A machine needs
`ollama pull nomic-embed-text` once; without it meaning search answers "unavailable", keyword search and everything else stay.

T-3220 (owner 7 Nov 2026): the news clock (`ai/src/aiad/news/job.py`) runs whenever the ai container runs, at one cadence
at every hour (AIAD_NEWS_INTERVAL_SECONDS, default 900, never under 300), weekends and holidays included; it reads no
session rule and calls no broker (public RSS only). Only the night rest pauses it (the whole stack stops); T-3495: while
the stack rests the watchdog starts ai for one news run every `AI_NEWS_EVERY_MINUTES` (above). Every item goes
through the one sanitiser, `ai/src/aiad/knowledge/sanitize.py` (markup and scripts, unicode, tracking links, instructions
to an AI, e-mail and phone numbers, length), in the collector and in `knowledge.store.ingest_document`; a run's
`dropped` counts what it refused. The news store finds a story by its link or its content hash (`news_fingerprints`).

Measured on this PC, 6 Nov 2026 off-market, 3,600 real stories, RTX 5070 Ti laptop 12 GB:

| What | Result |
|---|---|
| Speed | 120-127 stories a second (162 requests, one request p50 0.17 s); a day's 900 reports in 8 s, 30 days in under 4 minutes |
| A request's limit | the model's context is 2048 tokens; a request above it answers HTTP 400, so a request carries at most 4,000 characters |
| GPU memory beside Qwen | 7,355 -> 7,866 MiB (+510 MiB), both 100% GPU, when two models are allowed |
| This PC's Ollama today | `OLLAMA_MAX_LOADED_MODELS=1`: one embedding request **evicts Qwen** (GPU 7,388 -> 2,414 MiB). The next Ask's first word went from 0.03 s to 3.6-4.2 s; with both running, 6.9 s, and embedding fell to 2.9 stories a second |
| With two models allowed (a scratch server, the real one untouched) | no eviction; an Ask 1.34 s -> 2.19 s only while a request runs, the same 1.4 s after; embedding 71 stories a second meanwhile |
| Search quality, 24 real queries on the 3,600 stories, judged by a title rule per query | precision at 5: learned 0.592, learned cut to 256 dimensions 0.525, BM25 0.417, hashed 0.058. MRR: 0.844 / 0.825 / 0.795 / 0.164. Found in the top 5: 0.958 / 0.917 / 0.875 / 0.208 |
| The library's held-out set (24 documents, 36 questions, a draft, small) | recall at 1: BM25 0.786, hashed 0.25, today's hybrid 0.821, learned 0.821, BM25 + learned 0.964. Recall at 3: 0.964 / 0.393 / 0.929 / 0.964 / 1.0 |
| A plain scan at 27,000 vectors (768 dimensions, one core, Python 3.11) | 0.47 s, 107 MiB in the file; sqlite-vec 0.026 s, the same file |

So the rule is: **embedding never pushes Qwen out while it is in use.** `vectors.embed_pending` asks `/api/ps` before every
request and waits while another model is resident, except off-session when that model has been idle for 10 minutes or more
(its 30-minute keep-alive has under 20 left), and in the after-close chain's pass. In a session on this setting, new stories
are found by keyword (labelled) on one model. Owner 6 Nov chose two, GPU only (T-3122): `OLLAMA_MAX_LOADED_MODELS=2` on the host
and `AIAD_NEWS_EMBED_BESIDE_MODEL=1` on `ai` removes the wait: an owner decision (a machine setting). `AIAD_NEWS_EMBED_MODEL=`
(empty) switches meaning search off.

Store: a blob column in `news.sqlite3` (`news_vectors`, through `store.connect`), a plain scan. Chosen over sqlite-vec because
the scan runs once per story and is then remembered, so 0.47 s against 0.026 s buys little, while sqlite-vec adds a native
wheel to the hash-locked requirements and `enable_load_extension` on the connect path. Vectors are kept 30 days of publication
and go with their story when the store prunes it. The ask-question side of the library (T-2453) would embed a question just
before Qwen answers, so it waits for the same setting.

## 9. Why one machine works and another does not (same code)

Each machine keeps its own state that is never in git: the daily Kite login, replay data (stock list and bars),
1-minute history, backtest stats, the news cache and the loaded AI model. In Docker that state is the stack's named
volumes and `local-data\docker` binds (section 6); the morning go/no-go and System > Health say what is missing. The
WSL `marketmind verify` / `marketmind data status|bootstrap|export|import` CLI is deleted (T-1204). Moving a machine:
[`MIGRATION_CHECKLIST.md`](MIGRATION_CHECKLIST.md) and the backup / restore rows in [`COMMANDS.md`](COMMANDS.md);
tokens and `.env` files are never copied, and each machine logs in to Kite itself.


## 10. After-market study across machines

The WSL `marketmind session export|import|list` tool (`scripts/session_transfer.py`) and the nightly session bundle
(`scripts/session_bundle.py`) are deleted (P19, 24 Oct 2026): they read `/etc/mia`, journald and the systemd units,
none of which exist in Docker. A session's record now comes from the Docker jobs and the host backups: the
`kite_archive` job (Parquet per dataset + checksummed manifest, copied and verified on the external drive by
`deploy/docker/Mirror-Archive.ps1`), the scoreboard / paper-ledger / alert-review jobs, the daily settings file
(`orchestrator-state/settings_daily/`) and `Backup-MarketMind-Data.cmd` (a copy of `local-data`).

## 11. Remote access

The supported remote path for this Windows Docker deployment is Tailscale Serve; access is controlled by the
Tailscale account and tailnet policy. Install and sign in to Tailscale on the PC and each device, then
`tailscale serve --bg http://127.0.0.1:4000` once (check: `tailscale serve status` shows the HTTPS name ->
`http://127.0.0.1:4000`; stop remote access only: `tailscale serve off`; stopping Docker does not remove the rule).
Never Tailscale Funnel or router port forwarding. If the address fails after a PC restart, `Get-Service Tailscale`
first (it did not start by itself on 24 Oct), or the tray icon -> Connect. The retired Wi-Fi gateway,
phone passcode, and legacy `/login` routes are removed. The owner's Tailscale logins get the same app as localhost;
other logins get the tester view (T-1917, "Private access from another device").

**Kite callback and machine role (T-760).** The Kite redirect is per host and kept outside git: this machine's tailnet
HTTPS name + `/kite-callback`, saved once with `Run-Docker.ps1 -Action up -KiteRedirectUrl https://<tailnet
name>/kite-callback` and registered exactly so in the Kite developer app (a localhost callback works only for logins on
the PC itself; none saved = Settings shows NOT CONFIGURED). `-MachineRole live` only on the PC that owns the Kite
session, `-MachineRole dev` elsewhere; unset, Settings says "Machine role not set" instead of guessing.

## Keeping logs and the session record (Docker runtime; T-1205)

Application logs: every container logs to Docker's bounded `local` driver (10 MB x 3 files, `bounded-logging` in
`deploy/docker/compose.yaml`); read one with `docker logs marketmind-prod-<service>` (for example `-jobs`, `-ideas`).
Every record goes through `shared.observability`; credentials are redacted. The Operations collector
(`orchestrator-observability.sqlite3`, T-567) keeps an index of events (requests, batch events, warnings with message and
traceback) hot for 14 days; the batch scheduler's outcome per job and session is in
`jobs-state/batch_scheduler/state.json` (T-1640: the jobs-owned volume, read-only in ideas) and on the Batch page.

The old journald layer, the `marketmind logs ...` / `marketmind session ...` commands and the 19:20 systemd session-bundle
timer are retired with the WSL runtime, and their scripts (`mm_logs.py`, `session_bundle.py`, `session_transfer.py`) are
deleted (P19). Raw Operations events leave the hot store only after their verified daily `ops-events` archive file holds
them (the session-bundle prune gate went with the bundle). The evening budget report (T-491) is the `budget_report`
jobs batch: `jobs-state/budget_reports/budget-<date>.json` (T-1640), weighted p95 per service against
`core/config/ui/perf-budget.json` `apiP95Ms`.

**Telemetry and decision evidence have their own files (T-567).** Next to `orchestrator.sqlite3` (trading data only):

| File | Holds | Hot window (`core/config/logging.yaml`, to calibrate) |
|---|---|---|
| `orchestrator-observability.sqlite3` | `operational_events`, `operational_reports` | `retention.operations_events_days` 7 (T-2972, owner 6 Nov 2026) |
| `orchestrator-evidence.sqlite3` | `decision_evidence` (append-only; UPDATE/DELETE blocked except by retention) | `retention.decision_evidence_days` 30 |

Older days of both are archived first (`ops-events-<day>`, `decision-evidence-<day>.jsonl.gz` + `.sha256`, kept
indefinitely) and only then deleted, hourly, by the Orchestrator (off the event loop). Telemetry is queued in memory and
written every 5 s or 500 rows in one transaction (`telemetry_writer`); a full queue (20,000) drops new events and logs
`telemetry_queue_overflow` with the count - a request is never blocked. `GET /api/ideas/operations/summary` shows the
writer's `queued / dropped / commits / written`.

*First start after the update:* the Orchestrator moves the old rows out of `orchestrator.sqlite3` in a background
thread (small chunks: copy, re-read and compare, then delete exactly those rows; an emptied old table is dropped). It
is idempotent and safe to stop at any time; the next start continues. Log line `side_store_migration` (complete,
rows moved per table, seconds); a row that does not match is kept and reported as a WARNING. Pruning waits until it is
done. At the 9 Oct size (~340 MB evidence, ~290 MB telemetry) expect a few minutes of extra disk I/O: deploy outside
market hours. The ideas container runs it on start; there is no manual step.

*Shrinking `orchestrator.sqlite3`.* After the move the file keeps its size (free pages are reused by new trading
rows). The old WSL procedure (stop the systemd units, VACUUM by hand) is retired with that runtime (T-1204/T-1205).
Under Docker the database is a named volume that ideas, jobs and trades hold open, so a VACUUM is a one-off,
ticketed, owner-approved job outside market hours, never a routine command; the volumes are never removed.

## Signal engine (R-084, T-240..T-247): the 44/200 EMA pullback collector

The `collector` container (:8005 on the backend network only) streams ticks from Kite over ONE WebSocket, builds 1m/5m/15m/60m bars, runs the
44/200 EMA pullback rules and hands each TRIGGERED signal to the Orchestrator. It is **optional**: a missing engine never
makes the platform unhealthy. Its numbers are **UNPROVEN and
UNCALIBRATED** (no backtest or live record on this system yet); it never places orders and never notifies.

**Mode (your decision).** `core/config/signal_engine.yaml` -> `gateway.mode`:
`observe` (default) records signals and shows them in the dashboard **Engine strip**, no inbox item; T-3021: an accepted
44 EMA signal is also a silent paper idea (Being tested on paper, never an alert) for the paper ledger and the proof
rule, capped per session and per symbol (T-3074: `ideas.yaml` `monitoring.engine_paper`; a capped signal is recorded with
reason PAPER_CAPPED and counted in `counts.paper_capped` of `GET /api/ideas/signals`), and the family has its own backtest row (`backtest/core/ema44.py`, the live rule's code); `submit` lets the
Orchestrator create an approvable idea (family `INTRADAY_44EMA_PULLBACK`, UNPROVEN) in the approval inbox, where the
usual risk gate applies (with the committed `targets_r[0]=1.0` most signals will be BLOCKED by the 1.5 reward:risk gate: that is the
fail-closed behaviour, do not widen targets). The config is baked into the image: commit the flipped file and deploy
that commit for the one service, `scripts/mm.ps1 deploy <sha> collector` ([`COMMANDS.md`](COMMANDS.md)).

**CPU only.** The container gets no GPU (`deploy/docker/compose.yaml` gives it no `gpus` / `devices`) and `cpus: 2`;
`collector/guard.py` also refuses to import torch/cupy/cudf. Proof: the `cpu_guard` block of the engine's `/health`
(System > Health, or `docker exec marketmind-prod-collector python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8005/health').read().decode())"`).

**Packages.** pyarrow, polars, duckdb and numba are installed into the collector image at build time
(`requirements/signal-engine.optional.txt`, constrained by the lock). Without them `/health` says `DISABLED` /
`MISSING_PACKAGE: numba, ...`: the image is wrong, so fix the recipe in `deploy/docker/compose.yaml` and redeploy
collector; never `pip install` into a running container.

**After a deploy (live machine).** collector publishes no port: read its `/health` inside its container (the
command above) or on System > Health.
1. The deploy's smoke passed (`scripts\mm.ps1 deploy`, [`COMMANDS.md`](COMMANDS.md)); the engine is optional, so a WARN
   for it never fails the platform.
2. `/health` (`status`, `reason`, `packages`, `cpu_guard`, `indicator_backend`, `warmup`): expect `READY`, `OK`, four package versions,
   `cpu_guard.ok: true`, `indicator_backend: "numba"`, `warmup.state: "done"` (warm-up takes about 2-3 minutes after 08:45).
   Before the 09:15 open `ws` may be `idle`; `session_invalid` means Server has no Kite token today (log in via System → Kite, `/system#kite`).
3. `docker stats --no-stream marketmind-prod-collector`: the engine stays under 400 MB RSS (`rss_mb`), 2 threads.
4. 09:16: `last_tick_age_s` under 10 and `symbols.ticking` close to `symbols.subscribed`.
5. Home: Engine strip shows READY, `observe-only`, signals observed/submitted; "Signals today" lists each signal with its eight condition values.
6. After 15:40: `market_minds/bars_1m/` and `market_minds/ticks/` (under `replay_lab/data/`) hold today's partitions.

**Where data lives.** `replay_lab/data/market_minds/{spool,ticks,bars_1m,state}`; the SQLite state is machine state (a volume), never copied between machines.

**Tick spool clean-up (T-1551).** One owner, one setting: the engine's `clean_spool` runs once a day on every day (after
the close and the day's end of day on a trading day, any time on a weekend or holiday) and keeps `data.spool_keep_days`
(`core/config/signal_engine.yaml`) days before today. A past day without a `.compacted` marker is turned into Parquet ticks
first (verified), then removed; a day whose compaction fails stays and is named in `spool/cleanup.json`, the record that
System > Storage shows as "Last clean-up" (older than 36 h, failed or missing = Check). Nothing else (batches, jobs,
watchdog, Daily-Cleanup.ps1) deletes the spool. T-3028: right after it the same clean-up applies
`data.ticks_keep_sessions` (5 trading days) to `market_minds/ticks/`: an older day is deleted only when its Kite archive
day holds as many ticks, verifies on D: and has the external-drive receipt; a kept day and why are in
`ticks/cleanup.json`. Older tick tapes are read from the archive's `ticks.parquet` (backtest.sandbox.ports).

## Session hold, morning check, self-healing and drills (T-255, R-078)

The rules are in `docs/PROCESS.md`; the numbers are in **one file**, `deploy/ops.conf` (freeze window, disk and clock
limits, watchdog thresholds and back-off, drill budgets). The holiday calendar is `core/config/market_calendar.json`.

**Session hold (T-3802, owner 17 Nov 2026: only the collector deploy is blocked in market hours).** On an NSE trading
day, 08:15-15:45 IST (`deploy/docker/MarketHoursHold.ps1`, holiday-aware): a gated `scripts/mm.ps1 deploy <sha>` restarts
only the app services the change reaches and says which restart and which keep running; market-data only with the
owner's written reason (`-OwnerReason`); the collector never (`mm deploy collector` after the session, no override). Held
in the window: the collector, heavy jobs and rebuilds in the jobs container, the full suite / nightly, the compaction,
any WSL shutdown, `mm rest`. `mm gate` (change-impact) runs at low priority.

**The local copy in the session hold (T-2440, checked 31 Oct 2026 in `scripts/mm.ps1` and `Run-Docker.ps1`).**
`mm dev up` / `mm dev down` are not refused 08:15-15:45 IST: the freeze hold is computed only for the production stack
(`$Stack -eq 'prod'`). They never change the live stack: their own compose projects (`marketmind-dev`,
`marketmind-dev-feed`), containers, volumes, images (`marketmind/<service>:dev`), port 3000 and data folder
(`local-data\docker-dev`, its own watchdog maintenance flag), all from `deploy/docker/environments.json`; Kite login is
refused (`MARKETMIND_ROLE=dev`); `down` removes only the `:dev` images and the `-Debug` volume. What they share with the
live stack, and why a dev **build** waits for 15:45 on a trading day all the same:
- the machine-wide Run-Docker lock (`Global\MarketMind-RunDocker`): a dev up holds it while it builds, so an in-session
  `mm deploy` waits up to 30 min behind it (T-3796: then it says it never started; `-WaitMinutes` waits longer) (the T-2442 deploy lock `deploy.lock` is not taken by `dev`);
- the CPU, memory and BuildKit cache of the one WSL VM (the "nothing heavy in session" rule: a first build or one after
  a code change is heavy; a `dev up` of unchanged images is not);
- reads only: the first start (or `-ReseedReplay`) copies production's replay volume mounted read-only; `-Mirror` reads
  production's market data through its GET-only relay on the market-mirror network.
`-Debug` (debug ports on 127.0.0.1:5678-5681, `compose.dev-debug.yaml`) changes only the dev containers.

**Morning check.** `scripts/go_no_go.py` (GO / NO-GO with reasons, read-only, thresholds in `deploy/ops.conf`) is the
only morning go/no-go. T-1211: it reads Docker (`docker inspect`, the watchdog's reader) and the services through the
published web origin only, fails closed, and is scheduled Mon-Fri 08:30 IST by `deploy/docker/Install-MorningCheck.ps1`.

**Machine role.** Live machines are the names in `local-data/live-machines.txt` (kept on the machine, outside Git: the repository is public); override with `MARKETMIND_ROLE=live|dev`.

**Self-healing.** `deploy/docker/watchdog.py` restarts a container that stays `unhealthy` for `READY_FAIL_LIMIT` runs,
at most `RESTART_BUDGET` times an hour (`deploy/ops.conf`). The WSL watchdog and the systemd fault drills are retired
(T-1204).

**The jobs service's CPU limit follows market time (T-3134, owner 6 Nov 2026).** `deploy/ops.conf` `JOBS_CPUS_SESSION`
(4) inside the FREEZE window of a session day and all day on a day the calendar cannot verify, `JOBS_CPUS_OFF_MARKET`
(4) otherwise. **Owner 14 Nov 2026 night: power is dynamic, CPUs and memory together, three profiles** (all in
`deploy/ops.conf`): SESSION 4 CPUs / `JOBS_MEMORY_MB` 4608 MB (compose.yaml starts here); OFF_IDLE (off-market, nothing
heavy) 4 CPUs / 4608 MB; OFF_HEAVY (off-market and a `JOBS_HEAVY_JOBS` job, backtest_run, backtest_stale_rebuild,
research_rules or fo_eod_load, runs in the container (`docker top`) or is still due in the after-close chain (scheduler
state)) `JOBS_CPUS_HEAVY` 18 / `JOBS_MEMORY_HEAVY_MB` 12288 MB, the 14 Nov rebuild's config, never while Windows uses more
than `JOBS_HEAVY_WINDOWS_RAM_MAX_PCT` (85 %, UNCALIBRATED) of its RAM (one `jobs_heavy_held` rest-log row per streak).
T-3803: above that ceiling nothing new gets the heavy profile, but a container whose heavy job is running keeps its
limits until the job ends (one `jobs_heavy_kept` row per streak, said on System > Health), and the ceiling turns a
profile back only 10 minutes after the last change (no flip-flop); the SESSION profile is never held back by either rule.
Memory and swap are set equal (no swap) and memory is lowered only once the container uses less than the new limit. The
deploy's `--jobs-cpus` step gives the stale-cache rebuild the heavy profile off-market. The WSL VM (22 GB / 22 CPUs) is
only the ceiling. Each watchdog run compares the running limit with that value and, only when they
differ, runs `docker update --cpus` on `marketmind-prod-jobs`: no restart, never the collector's project, never a one-off
`docker run` of the jobs image, not while the stack rests or a deploy runs. Each change is one `jobs_cpus` row in
`local-data\docker\watchdog\rest-log.jsonl`. A failed update is one row per failing streak and a `CPU limit not changed`
incident line on System (retried every run); the container is otherwise left alone. `compose.yaml` starts at the session
value, so a recreated container is safe and the watchdog corrects it within a minute. Backtest workers come from the limit:
min(`parallel.max_workers`, CPUs - 1, what the live memory limit holds), at most half the CPUs in the fetch blackout: 12 heavy, 3 idle, 2 in session. A worker
pool keeps the size it started with. `max_workers` is set by memory, not CPUs: 12 fit the 12 GB heavy limit below the 92 % stop
(`core/config/backtest.yaml` has the numbers). Editing `backtest.yaml` leaves the gate version alone unless `engine` or
`gate_cache` change, but its whole-file `config_version` moves, so the per-symbol statistics read STALE until the next run.

**Dev perf probe and slowness tickets (T-1661 part B, owner 24 Oct: "capture slowness automatically ... keep these
checks till we are developing").** Only while `PERF_CAPTURE_ENABLED=1` in `deploy/ops.conf` (missing or 0 = off), the
watchdog (`deploy/docker/perf_capture.py`, called once per run; no other scheduled task):
- every `PERF_PROBE_EVERY_MINUTES` (30), in session and off-market, but never during a deploy (maintenance flag), starts
  `scripts/perf-probe.sh` in WSL, detached: ONE headless browser opens every page of the live app in turn, read-only
  (`post-deploy-smoke.cjs --probe`: no write probe, no screenshots, every non-GET aborted), and records each page's
  settled time (no `/api` read in flight for 1 s, 20 s cap) and every data read's time and size, plus
  the key API reads of `core/config/ui/perf-budget.json` `apiReads`, timed directly through the front door. Output:
  `local-data\perf-probe\<UTC stamp>.json` + `latest.json` (+ `probe.log`); the probe keeps the newest
  `PERF_PROBE_KEEP` (48 = one day) itself (the one trim; `tests/e2e/perf-probe.test.cjs` guards it).
- Budgets: `perf-budget.json` (page `settledMs`, else 3000 ms; read `reads[name]` / `reads.default` /
  `defaults.readMs`, else 500 ms; API `budgetMs`, else `apiP95Ms[service]`).
- A page, read or API over budget in 2 probes in a row, or a row of `GET /api/ideas/operations/slow`
  (part A, when built; kinds page / read / api) over budget for 15 minutes, gets ONE board ticket owned by Claude, with a
  stable key at the start of its title: `[perf] /option-chain settled`, `[perf] read atm-signals`,
  `[perf] api market-data /api/market/option-chain/{symbol}` (+ " over budget"). It runs
  `python -X utf8 scripts/tasks.py add` / `update --note` on the checkout (`D:\MarketMind`); later numbers are appended at
  most every 2 hours; 24 h within budget (measured by a probe) adds one "Recovered" note. It never closes a ticket (the
  lead does, after a live check); a ticket the lead closed is never reused (a new regression gets a new row).
- **The watchdog leaves `docs/board.json` and `docs/BOARD.md` changed and uncommitted in the checkout.** The lead commits
  them with the next board change (`git status` in `D:\MarketMind` shows them). State: `local-data\docker\watchdog\perf-capture.json`.

**Retire the dev perf probe** (when development ends; one clean delete, owner 24 Oct "i dont want unnecessary things
left around"): set `PERF_CAPTURE_ENABLED=0` first if it has to stop at once, then in one commit delete
`deploy/docker/perf_capture.py`, `scripts/perf-probe.sh`, `tests/ops/test_t1661_perf_capture.py`, the `_perf()` loader
and its one call in `deploy/docker/watchdog.py` (and its `perf probe:` print line), the three `PERF_*` keys and their
comment in `deploy/ops.conf`,
the `--probe` / `--keep` branch of `scripts/post-deploy-smoke.cjs` (`reportProbe`, `writeProbeFiles`, `probeOver`,
`fileStamp`, `PROBE*`) with its tests in `tests/e2e/perf-probe.test.cjs`, this paragraph and the COMMANDS.md line; then
remove `local-data\perf-probe` and `local-data\docker\watchdog\perf-capture.json`. Keep the smoke's settled time, the
per-read / API-read budgets and the 3x-budget deploy failure (they are the release check, not the dev probe).

**Release gate.** `scripts/release-gate.sh` also runs Ideas modules' behaviour tests (`node --test core/tests`),
the React Ideas' client e2e specs (Playwright on mocks), and the ops tests.

**One gate, one job table (T-642, T-1531).** `scripts/release-gate.sh` runs every suite on bounded workers
(`GATE_JOBS`); test files that assert on wall-clock time (its `TIMING` list) run afterwards one pytest process per file.
Each job has an area (`area_of`: client, python, ops); `scripts/precheck.sh <area>` is `release-gate.sh --area <area>`,
so a precheck runs exactly the gate's suites of that area and ends `GATE AREA <area> PASSED`, never the release verdict.

**Faster release gate (T-929, 17 Oct 2026).** `scripts/release-gate.sh` runs the same suites with the same names, paths
and arguments (pinned by `tests/ops/test_t929_gate_selection_guard.py`); only the scheduling changed:
- The orchestrator suite (about 3,250 tests, 5.5 min in one process) runs as `GATE_ORCH_SHARDS` (default 4) pytest
  processes. It is collected once with its normal command (`--collect-only`), `scripts/gate_shards.py` deals whole files
  into the shards (collection order kept; balanced by the per-file seconds of earlier runs, seed
  `scripts/gate-shard-weights.json`, cache `~/.cache/marketmind-gate/`), and the one verdict line adds the shards up.
  The suite FAILS ("SHARD CHECK FAILED") when the tests that ran differ from the collected count. pytest-xdist is not in
  the deployed venv and is not needed. `GATE_ORCH_SHARDS=1` runs it as one process as before.
- The longest chains start first: orchestrator shards, then both next builds and the client e2e.
- `GATE_JOBS` defaults to 6 slots, 4 on a trading weekday 08:15-15:45 IST so the live Docker stack keeps headroom.
- CPU priority: the parallel-phase pytest runs and the informational mutation floor run at nice 10.
- The TIMING files still run last, one process per file, with nothing else running.
- Measured 17 Oct (Saturday, live Docker running): 9 min 5 s before, 7 min 11 s and 7 min 25 s after (both passed, same counts).
- The end of the log has a table (duration, start, end per job, longest first) and the critical path.

**Runtime state inside the checkout (ADR-5): design only, nothing moved.** Databases, tokens and data still live under
`/opt/marketmind`, so a re-clone is not yet a safe repair. Target: `/var/lib/mia/{orchestrator,tracker,server,replay,
batch,ops}` and `/var/lib/mia/secrets/kite.env` (600, service user), set through the existing environment variables
(`ORCHESTRATOR_DB_PATH`, `TRACKER_DB_PATH`, `SERVER_KITE_ENV_FILE`, ...). Migration (separate PR, outside market hours):
stop services, copy with checksums, point units at the new paths, start, verify, keep the old copy until a clean
session, then remove; rollback = point units back. Prerequisite: a restore test from the nightly session bundle.

## NSE history files (owner 6 Nov 2026: no bulk download)

No daily owner downloads. From 14 Oct 2026 history builds from the app's own daily F&O and stock lists. Before that, back to 1 Oct 2025 (T-2756):

- **F&O stocks:** `core/backtest/data/fo_list_monthly.json`, symbols only, from the owner's monthly NSE UDiFF F&O bhavcopy files (`local-data/bhavcopy-inbox/fo`; rebuild command in `docs/COMMANDS.md`; a new list changes the backtest fingerprint). Trades say `fo_membership_basis: FO_LIST_MONTHLY`. NSE changes the list on circular dates, so a join or exit can be up to about a month off. A stock that has left today's NFO catalogue is replayed on the lots NSE printed for its contracts (`core/backtest/data/fo_lots.json`, UDiFF files from 8 Jul 2024, `fo_monthly_list --lots`; T-3127); a session before that counts `LOT_NOT_KNOWN`, one without bars `FO_MEMBER_NO_BARS`.
- **Cash stocks:** the house liquidity rule on the stored daily bars, built inside the backtest run (`catalogue/stored_daily_universe.json.gz`). Trades say `universe_basis: STORED_DAILY_SURVIVORS`. It cannot see delisted stocks, so these trades count as labelled evidence in the recent-only sample and never in a gate cell or a certification. `stats.json` `evidence_basis` counts each basis apart.

Earlier sessions stay NOT_EVALUATED. All of these sessions fall in the holdout, so a family still has no development sessions and stays "recent sessions only". More NSE files are optional, for a later decision to look further back (T-1582).

## F&O ban list (T-216)

NSE publishes the ban list as a static file; Kite has no ban-list API. Sources: the jobs container's ban-list slots (Mon-Fri,
`ban_list_slots_ist` in `core/config/batches.yaml`; one gentle request per attempt, attempts 90 s apart, trade date from the file header, skips a loaded list and closed
days, exits 0 when NSE is unreachable), the nightly `market_events` batch, and the **Load F&O ban list** panel on the Batch page
(paste NSE's text, symbols per line or comma-separated; tick "No stocks in ban" for an empty list). Check:
`docker logs --tail 200 marketmind-prod-jobs` (the `ban_list` runs). The incident `FO_BAN_LIST_NOT_LOADED` clears as soon
as a list (even an empty one) is stored for the day.

**MWPL levels for the near-ban line (T-2284 / T-991).** NSE Clearing publishes the combined OI file
(`combineoi_<DDMMYYYY>.zip`: MWPL and Future Equivalent OI per stock) around 18:30-19:00 IST, after the chain and the
night rest, so the jobs container fetches the PREVIOUS session's file on a session-day morning at
`combined_oi_slots_ist` (08:10 and 08:35 on a regular day; schedule anchors), one request each, and pushes it to
ideas (`POST /api/ideas/ban-list/mwpl`, labelled with the file's own trade date). A bad or missing file
writes nothing; the second slot skips a stored file. Check: `GET /api/ideas/ban-list/mwpl` (newest as_of and
row count) or the `combined_oi` runs in `docker logs marketmind-prod-jobs`.

## Scanner, per-stock indicators and the price-action pre-filter (R-088, T-310..T-312)

Display and observe only: no alert, no approvable item, no order. UNPROVEN, every threshold UNCALIBRATED (`scanner:` block of
`core/config/signal_engine.yaml`, design `543472879:docs/designs/T-310-scanner.md`). The engine (:8005) computes it from the same ticks and
CLOSED bars as the signal rules: previous-day close/high/low (PDC, PDH, PDL), change and gap vs PDC, rising/falling/flat, breakout /
breakdown (a closed 5m bar beyond PDH/PDL when `confirm_on_close`), opening-range breakout, inside day, time-of-day relative volume.
- `GET :8005/scanner` and `GET :8005/indicators/{symbol}` (Orchestrator: `/api/ideas/scanner`, `/api/ideas/indicators/{symbol}`,
  GET-only, symbol `[A-Z0-9&-]`; engine down -> HTTP 502 with `engine: "UNREACHABLE"`). Engine DISABLED/DEGRADED/scanner off -> 200 with
  `stale: true`, a `reason` and empty lists. Unknown values are `null`, never 0.
- Check on a session day: the `scanner` block of the engine's `/health` (read inside collector, see "CPU only" above; stocks with
  PDC / PDH+PDL / volume profile / formed opening range, `stale_prev_session`, refreshes), and the scanner through the Orchestrator relay
  `curl.exe -s http://127.0.0.1:4000/api/ideas/scanner` (`universe`, `ticking`, `counts`).
  `with_pdh_pdl` far below the stock count means the stored history lacks the previous trading day (PDH/PDL stay null on purpose; the
  engine falls back to its own stored bars of that day); run the nightly minute-history update.
- Pre-filter (`scanner.prefilter`, default on, `require_tag: false`): the CE rules run only while the 5m close is >= `min_move_pct` above
  PDC, the PE rules only while >= that far below; with `require_tag` also a breakout/ORB tag. Unknown inputs fail closed. The result is a
  condition `prefilter` on every signal and `data_quality.prefilter` (`passed`, `change_pct`, `tag`). Switch off with
  `scanner.prefilter.enabled: false` (restart the engine). The previous close now follows the design: the tick's value wins, a >0.3%
  difference to the stored close is logged as `pdc_mismatch`.
- Replay comparison (off / on / on + require_tag on the same cached history, descriptive only, nothing tuned):
  `cd /mnt/d/MarketMind/core && /opt/marketmind/mia/.venv/bin/python -m collector.replay_report --prefilter-compare --out local-data/reports/10-prefilter-replay.md [--sessions N] [--symbols A B]`
  (about 5 s per symbol; keep the process attached to the WSL session or it is killed). Report: the `--out` file (reports go to `local-data/reports/`, never under `docs/`).

## Insight computed analytics: option confluence, signal radar / trade guide, smart money (R-065)

`core/market_data` (`signals.py`, `signals_api.py`, config `core/config/insight_signals.yaml`) computes `GET /api/confluence/{symbol}?range=N`,
`/api/signals/decision/{symbol}` and `/api/signals/smart-money/{symbol}` (previously HTTP 501) from the recorded Kite snapshots
(`snapshots.db`) and, while the session is open, the live chain. They keep working when Kite is closed: the last recorded session is used and
the payload says so (`source: KITE_CLOSED`, `note`). Every payload carries `provider: KITE`, `computed: true`, `status` (OK / PARTIAL /
INSUFFICIENT_DATA + `reason`), `snapshot_first/last`, `snapshots_used` and a `components` list (value, vote, effective weight).
INSUFFICIENT_DATA is HTTP 200 with null values; nothing is zero-filled. Weights and thresholds are config keys and UNCALIBRATED.

- PCR = sum PE / sum CE over ATM+-5 (OI and volume). OI change, price change and build-up are measured from the first snapshot of the session
  (`change_window`): price up and OI up long build-up, price down and OI up short build-up, price down and OI down long unwinding, price up and
  OI down short covering. Writer pressure = (dPE - dCE) / (|dPE| + |dCE|). Walls = max PE OI (support) / max CE OI (resistance) inside the
  recorded ATM+-20 window; max pain = strike minimising writers' payout over the same window. Flow (Rs) = |OI change| x LTP per build-up class.
- Trend: AlphaTrend (Kivanc Ozbilgic's published TradingView indicator, RSI "no volume" mode, ATR 14 x 1.0 on 5-minute bars built from the
  per-minute snapshots, warmed up from the previous recorded session) and TrendDir = tanh((close - EMA21) / ATR14), for the underlying and the
  ATM options. Confluence score = weighted mean of group scores (positioning 35, price action 30, wall proximity 15; straddle decay 20 is a
  regime factor, not directional); a missing component drops out and the rest re-weight. T-898: max-pain pull and wall position no longer vote (vote 0, shown as facts only); every cut-off is UNCALIBRATED.
- T-898 (17 Oct 2026): there are no trade guide cards any more. The seller (iron condor) and buyer strategy cards, with their targets, stops and
  probability of profit, were removed: MarketMind shows evidence, never a strategy to place. The payload says `STRATEGY_REMOVED`.
- Also computed (same module family, `atm_api.py`, `history_api.py`): `/api/signals/atm-signals` (OTT = Anil Ozeksi's published Optimized Trend Tracker,
  length 2 / 1.4 %, ADX = Wilder 14; rows show a neutral pattern label (no BUY / SELL verb, T-898) from the rule written in `insight_signals.yaml`, TQS = the strike score aligned with the trade
  direction), `/api/smart-oi/*`, `/api/buildup-lab/*`, `/api/price-vs-oi/*` (aggregates of recorded snapshot rows, changes since the session's first
  snapshot; candle volume = option contracts traded). `/api/trades/*` answers NOT_APPLICABLE: Insight has no paper-trading bot and its toggle /
  square-off POSTs answer 409; the Trade Tracker (:8002) is the lifecycle record.
- Recording: the recorder now stores NIFTY, BANKNIFTY, FINNIFTY and MIDCPNIFTY by default (`INSIGHT_SNAPSHOT_SYMBOLS`, no env change needed on the
  machine; takes effect when the market-data container restarts). Measured disk cost: about 2.5 MB per symbol per session in `snapshots.db`, so about 10 MB a
  day and about 310 MB at the default 30-day retention (the nightly archive of each completed session is about the same size again). FINNIFTY and
  MIDCPNIFTY show INSUFFICIENT_DATA until their first recorded session (or until Kite is open and the live chain answers).
- Check: `curl.exe -s "http://127.0.0.1:4000/api/market-data/confluence/NIFTY?range=2"` (the web app's market-data relay; market-data
  publishes no port): `status`, `source`, `summary.overall_bias`, `strikes`; tests `market_data/tests/test_signals.py`.

## Today's picks / breakout watch board (R-093, T-324..T-326)

`GET /api/ideas/picks` (Orchestrator :8001): up to `board.max_picks` (5) stocks nearing a breakout / breakdown with entry, stop and
targets, tracked from WATCHING to their outcome. Decision support only: nothing is approved, alerted or ordered; a triggered pick is not an
idea (the existing pipeline creates the idea; the board only links its `idea_id`). Settings: `core/config/picks.yaml` (all UNCALIBRATED).
Design and score rationale: `543472879:docs/designs/T-324-picks.md`.
- Re-ranks only at `board.rescore_times_ist` (and refills a slot when a pick becomes INVALID / EXPIRED); a triggered pick is locked in its slot.
- Persistence: tables `picks_rows`, `picks_events`, `picks_sessions` in the orchestrator database (append-only events, one board per session date).
- Worker `picks_board` (supervised, not required) evaluates every `board.evaluate_seconds`; it follows `IDEAS_WORKER_ENABLED`.
- Engine down: HTTP 200 with `engine: UNREACHABLE`, daily-scan fields only, no live state changes. `trading.max_trades_per_day` in risk.yaml is now 5.
- Evening review: `marketmind session report` has a "Picks board" section (counts and mean R on the underlying only).

## Market-data labels and the regime vocabulary (T-282, T-279)

- `/market/regime` and `/signals` no longer say `LIVE` unconditionally (T-2144: `/breadth` retired with the NIFTY engine). The status comes
  from the exchange calendar and clock (`ideas/market_status.py`): `LIVE` only while trading and when the stored
  snapshot was captured in today's IST session; `CLOSED` after the close, on weekends and holidays; `STALE` when the
  snapshot is from an earlier session or the calendar is unverified; `UNAVAILABLE` without a capture time. `as_of` is the
  snapshot's own capture time and `session` names the market session. Limit: within a session `LIVE` does not yet check
  snapshot age; rely on `as_of`.
- Breadth `top_contributors` are ranked by |net_change|. With no real moves (after the close every change is 0) the list is
  empty and `contributors_status` is `UNAVAILABLE`.
- One regime vocabulary: the backtest gate's (`TREND_UP | TREND_DOWN | RANGE`, as of the previous daily close).
  `ideas/regime_vocab.py` maps the live regime into it (rename only; breakout/volatility labels stay `UNMAPPED`),
  keeps the native label and the capture time. It is attached to `/market/regime` as `canonical_regime` and stored in idea
  evidence (`IdeaStore.regime_source`, previously unwired). The gate itself is unchanged.

## Security hardening: same-origin, framing, Host guard, config snapshot, clock (T-290, T-289)

- **Private remote access:** Windows Tailscale Serve is the only remote app entry point. The tailnet controls who can
  connect; the app uses the same owner view as localhost. Browser writes still require same-origin requests to block CSRF.
- **Framing (FT-36):** Next and the Orchestrator send `X-Frame-Options: SAMEORIGIN` and
  `Content-Security-Policy: frame-ancestors 'self'` (the Orchestrator also lists the allowed loopback origins so the
  web page can embed the dashboard). A foreign page cannot frame core.
- **Host guard (F-5):** optional. When enabled with `MIA_HOST_GUARD=on`, localhost, 127.0.0.1, `[::1]`, configured
  names, and private `*.ts.net` names are allowed; other hosts are refused.
- **Config snapshot (ADR-11):** the first NIFTY context refresh of each IST trading day (T-2144: was the retired
  decision cycle) stores a SHA-256 and a copy of
  `core/config/*.yaml` in `config_snapshots` (orchestrator DB, never deleted). A later difference stores a new row
  and raises one `CONFIG_CHANGED_MID_SESSION` Operations event naming the files. Read-only; no behaviour changes.
- **Clock (P1-8):** `ideas.security_guards.clock_status()` reads `chronyc tracking` or `timedatectl`
  (WARN above `MIA_CLOCK_WARN_SECONDS`, default 2) or compares a server `Date` header. It is not yet shown on the
  Operations page and no Kite call was added for it; wiring it into Operations/status is a follow-up.
- **Import boundaries (ADR-8):** `ideas/tests/test_t290_t289_hardening.py` scans imports (Orchestrator may not
  import Server or ai; Server may not import Orchestrator). It runs in the existing orchestrator pytest line of
  `scripts/release-gate.sh`, so no gate edit was needed.
- Not done tonight: ADR-16 numbered migrations, ADR-5 secrets move (too risky).
- **Service token on every write (T-1190, 22 Oct 2026):** every POST/PUT/PATCH/DELETE route of ideas, trades and
  server answers `401 {"detail": "service token required"}` unless it carries `X-MarketMind-Service-Token` equal to the
  machine's token (`shared/observability/service_token.py`, constant-time compare; reads are unchanged). The token is
  `local-data/docker/secrets/service-token` (git-ignored), created once by `Run-Docker.ps1` / `run-docker.sh` when it
  is missing and mounted read-only at `/run/marketmind` into web, broker, ideas, trades, market-data, collector
  and jobs; ai only reads core and does not get it. The browser never sees it: the web server routes proxied writes
  through `/api/service-write/...`, which adds the header server-side. No token file = every write is refused (fail
  closed) and the service logs `service_token_unconfigured` once. To rotate: delete the file, run the deploy again
  (it writes a new one), and restart all seven services together. Never print or paste the token.
- **The AI container's internet access is NOT limited to the news sites (T-1457, 23 Oct 2026).** Plain Docker networks
  filter by network, not by domain: there is no per-site allow-list without an extra egress proxy, and none is
  installed. What the setup in `deploy/docker/compose.yaml` and `compose.ai-always.yaml` enforces, and what it does not:
  - *Measured 24 Oct (T-1500, throwaway networks only):* `internal: true` also blocks Ollama on host.docker.internal:11434 and port 4000 (local models break); a normal bridge and a bridge without masquerade both leave everything open, because Docker Desktop proxies outbound traffic itself (docs.docker.com network create / port publishing, retrieved 24 Oct 2026). The only setup that keeps local models working is an internal network plus a single-target relay to host.docker.internal:11434; on this PC ai has full internet on purpose for the news feeds (T-1258).
  - *Enforced:* no published port, so nothing outside Docker can open a connection to ai; core reaches it only on the
    `backend` network (`internal: true`, no internet) with its client token, and only its bearer-token service routes
    accept the Host name `ai`. The container runs as user 10001 with a read-only root file system, `cap_drop: ALL`,
    `no-new-privileges` and a `noexec` `/tmp`. It gets no core service token (T-1190), so every core write route refuses
    it, and it mounts no Kite file or other secret. `AIAD_ANALYSIS_PROVIDERS=local`: only local Qwen, no cloud model.
  - *Not enforced:* which hosts it may reach. On this PC (ai-mode `always`, T-1258) `ai-egress` is full outbound
    internet, to any domain, IP or port. `ollama-egress` is also a normal bridge network (not `internal`), so even on
    an on-demand host the container has outbound internet, not only Ollama. Through `host.docker.internal` it can
    reach any port the Windows host exposes to Docker, not only Ollama's 11434. On `backend` it can still READ the
    other services' GET routes (broker, ideas, trades, market-data, collector), as core itself does.
  - *What would close the gap (not done; an owner decision, analyse cost and overlap first):* an allow-list egress
    proxy as ai's only route out with `ai-egress` / `ollama-egress` made `internal`, or Windows firewall rules for the
    Docker subnet. Until then the protection is what the container holds (no secrets, no write token, no broker
    access) rather than where it can connect. Turning ai on or off: `docs/COMMANDS.md` (`mm ai`).

## T-323 risk budget (display only)

GET /api/ideas/risk-budget shows `one_r`, `daily_budget_rupees`, `equity`, `equity_source`, `live_cash`, `your_setting`, `recommended` and `unavailable` (T-400: there are no rupee ceilings and no `ceilings` / `effective_per_trade` keys). 1R = `risk_pct` x the capital base; the base is Kite start-of-day cash (`opening_balance` at the first successful read at or after the 09:00 pre-open, frozen for the day), read through the server's same-origin GET /kite/margins route. Until the live machine shows whether `opening_balance` includes pledged collateral, base = opening_balance - collateral, labelled "KITE_MARGINS (collateral relation unverified)". The optional `risk_budget.equity.trading_capital_cap_rupees` (was `manual_rupees`) caps it: the lower wins. Margins not read -> 1R and the daily budget are UNAVAILABLE (never a typed fallback). GET /api/ideas/risk-day gives the daily budget block (used = realised net loss after charges + each open leg from its average entry to its current stop, charges included). Nothing is enforced (D-006). See 543472879:docs/designs/T-323-risk-budget.md.

## T-300 signal engine shadow outcomes (observe-only evidence)

The ideas service's outcome worker (`ideas.observed_signals`, table `observed_signal_outcomes`) walks the 1-minute bars of
the underlying after each OBSERVED engine signal: first of stop / 1R / 1.5R / time exit (stop wins a same-bar tie), MAE and
MFE in R, direction-aware (CE long, PE short); final rows never change. T-2989 (12 Nov 2026) deleted the collector's second
copy (`collector.outcomes`, table `signal_outcomes`, after-close job `signal_outcomes`), which nothing read; an old
`engine.sqlite3` keeps its table untouched.

## Disk space and ai restarts (T-285, T-291)

- Free disk space is the "Disk space" line of the morning go/no-go (`scripts/go_no_go.py`: WARN under `DISK_WARN_GB`
  (60), NO-GO under `DISK_FAIL_GB` (10), both in `deploy/ops.conf`) and a check of the Docker watchdog
  (`deploy/docker/watchdog.py`). The WSL-era `scripts/disk_guard.py` was imported by nothing and is deleted (T-1526).
- ai stays ADVISORY: the go/no-go "Local AI model (advisory)" line reports it without failing; in Docker it is on
  demand (`scripts/mm.ps1 ai on|off|status`) and trading never waits on it.
- Local model in market hours (T-1221, T-1271, T-2206). The Docker watchdog loads the model ONCE per trading day at
  the warm window start (08:55 IST; the market calendar, `core/shared/session.py`), so the first answer at the open
  is fast; a failed load is retried every 10 minutes until one succeeds. After that the model stays loaded until
  the session end the watchdog told ai (`--until`; 15:45 on a regular day), every request and the Start AI card keeping
  it for the time left (owner decision 30 Oct 2026, T-2459, replacing the 30-minute idle unload of T-2206); with no
  told end, or off-market, it is kept only for the idle keep-alive (`AIAD_KEEP_ALIVE`, 30 minutes). The watchdog loads
  it once per day; the next question or the Start AI card loads it again if it was unloaded by hand. Turned
  off by hand with `scripts\mm.ps1 ai off`, it stays off for the rest of that day's window (marker
  `local-data\docker\aiad-state\ai-manual-off`, holds the IST day only); `mm ai on` or the Start AI card on `/ai`
  loads it again and removes the marker. State: `GET /ai/model` on the server (:8000; `loaded`, `idle`, `loading`,
  `unavailable`, with the time of the check). Start: `POST /ai/model/warm` (needs the service token; the web app adds
  it): one load at a time, at most one start a minute (429 otherwise). The server tells ai whether today is a
  session, so a Start AI on an NSE holiday is never bounded by a session end (idle 30 minutes either way).

## Dev memory guard (T-1665, development tooling)

Owner 24 Oct 2026: "again memory is throttling ... we should cleanup this automatically" (Windows 25.9 / 31.4 GB used,
WSL 12.1 GB of its 14 GB cap; one Playwright run with ~12 headless Chromium; an orphan next-server from a deleted
`/var/tmp` copy ran 5.7 h). Three parts, one switch (`DEV_MEMORY_GUARD` in `deploy/ops.conf`, all values there and in
the settings registry):
- **Heavy-run limit** (`scripts/heavy-run.sh`): `client-e2e.sh`, `collaboration-targeted-playwright.sh`,
  `collaboration-targeted.sh` (Vitest), `precheck.sh` and `mm guards` take one slot each, `precheck all` and the release
  gate two. A caller waits and prints why; it never fails. Playwright workers are sized from free WSL memory (one per
  `PW_GB_PER_WORKER` = 1.5 GB, at least 1, at most the run's default).
  **How many run in parallel** (owner 16 Nov 2026: "every work can happen in parallel without blocking anything"):
  in session (the change freeze of a session day, `scripts/market_hours_guard.py --held`; an unknown answer counts as
  in session) and while a backtest runs: `HEAVY_RUN_SLOTS` (2). Off-market: the smallest of `HEAVY_RUN_SLOTS_MAX` (6),
  the slots in use + free WSL MB / `HEAVY_RUN_SLOT_MB` (2500) and WSL CPUs / 4 (22 CPUs: 5), at least 1, asked again
  while a caller waits. Every caller prints one line with the count and why. The memory holds (`VM_FREE_HOLD_*`,
  `WINDOWS_FREE_FLOOR_MB`) still stop every new run. Light work takes no slot: the perf probe off-market (one browser,
  read-only). `mm guards` of a tree + manifest that already PASSED answers at once (`GUARDS PASSED <sha8> (recorded
  <time>)`); a second caller of a tree whose guards are running waits for that run's result; a failure is never
  recorded. `scripts/wsl-run.sh` ends a wrapped script after `WSL_RUN_MAX_MINUTES` (45; the gates and precheck
  `WSL_RUN_LONG_MAX_MINUTES` 240; `MM_WSL_RUN_MAX_MIN=0` for none), so a stuck run frees its slot.
  **What holds the slots** (WSL, root): `bash scripts/heavy-run.sh status` (slots in use of the count now, the one
  "why" line, each holder's label and pid, and a memory hold); `cat /mnt/d/MarketMind/local-data/docker/watchdog/heavy-work.json`
  (backtest running, VM and Windows free memory); `bash scripts/heavy-run.sh tmp-report /dev/shm` (what fills the temp RAM).
- **Orphan reaper** (`scripts/agent-scratch-cleanup.sh --processes`, every `REAPER_EVERY_MINUTES` = 15 by the host
  watchdog when the Ubuntu distro is running, and in the daily cleanup): stops next-server, Playwright, headless Chromium
  and node test runners whose folder was deleted or that are older than `ORPHAN_MAX_AGE_MIN` (90), never one below a
  running gate or a held slot, never one in `/opt`. T-3786: it also removes old test temp folders from the memory disk
  `/dev/shm`: pytest's `pytest-of-*/pytest-N` older than `WSL_RUN_MAX_MINUTES` and the guards / gate temp roots older
  than `WSL_RUN_LONG_MAX_MINUTES` (not while a gate runs), never one whose pytest lock names a live pid or that a live
  process works in, holds a file in or names in `TMPDIR`. Every other idle leftover it ends is one list, `REAPER_RULES` in
  `deploy/ops.conf` (owner 16 Nov 2026: orphaned Git Bash `tail.exe -f` a day old, a 17-hour wait loop on a finished
  task): orphaned Git Bash tail / sleep and `wsl.exe` tail / sleep wrappers (30 min); Git Bash wait loops on a Claude
  task file (6 h, or at once when the task already ended); orphaned `wslhost.exe` / `conhost.exe` (30 min, never Docker
  Desktop's, never a console another process still uses); orphaned `robocopy.exe` (6 h); WSL test runners, sleep and
  tail whose wrapper is gone (the wsl-run limit); one-off Docker containers not named `marketmind-*` (3 h) and the
  throwaway replay volumes no container uses. Never a `marketmind-prod` container or volume or the safety volume; the
  WSL and Docker parts pause while a release gate runs. The Windows list comes from powershell.exe through WSL interop.
  Stale test copies in `/var/tmp` / `/dev/shm` are removed only when no live process works in them. `--dry-run` prints
  what would be ended. Log: `/var/log/marketmind-reaper.log` (last 500 lines, one plain line per end: what, how old, why).
- **Memory guard** (`deploy/docker/watchdog.py`): below `MEMORY_GUARD_FREE_PCT` (20 %, owner 24 Oct "make it 20%")
  Windows free memory it sets the hold in WSL through `scripts/wsl-run.sh` (which drops the WSL page cache), again every
  5 minutes while low; new heavy runs wait until free memory is above `MEMORY_GUARD_RESUME_PCT` (30 %). A hold the
  watchdog stops refreshing expires after `HOLD_MAX_MIN` (15). System > Health, Overall drawer, shows one plain line
  under the Watchdog line. It never touches a container.
- **WSL cache drop** (T-1279, not part of the guard and not switched by `DEV_MEMORY_GUARD`): every 30 minutes, while the
  Ubuntu distro is up, the watchdog's memory step runs `deploy/docker/wsl-cache-drop.sh` through `scripts/wsl-run.sh`;
  the script drops only when the cache holds over a quarter of the VM or an eighth is free but stranded. It replaced the
  'MarketMind WSL cache drop' scheduled task (24 Oct). Keep it when the guard is retired.

**Retirement (one step per part, nothing left around):** delete `scripts/heavy-run.sh` and its `source` /
`heavy_run_acquire` / `heavy_pw_workers` lines in `client-e2e.sh`, `collaboration-targeted-playwright.sh`,
`precheck.sh`, `run-gate.sh` and `release-gate.sh`; delete the reaper block in `scripts/agent-scratch-cleanup.sh`; delete
the T-1665 section and `memory` lines in `deploy/docker/watchdog.py` (keep the T-1279 cache drop and the `memory`
state it writes), the `memory` field in
`core/ideas/system_status.py` / `ops_board.py`, `core/web/components/ai/model.ts` and the `board-memory` line in
`core/web/components/system/SystemHealth.jsx`; delete the "Dev memory guard" keys in `deploy/ops.conf` and their
settings-registry entries; delete `tests/ops/test_t1665_memory_guard.py`, `core/web/tests/e2e/t1665-system-memory-line.spec.ts`,
this section and the COMMANDS.md block. Until then `DEV_MEMORY_GUARD=0` turns all three off (a held state is lifted on
the next watchdog run).

## Memory budget of the WSL VM (owner, 11 Nov 2026)

Owner: "make the heavy processes lighter going forward so they do not break our system at run time". At 23:30 on 11 Nov
the Docker engine answered 500s and had to be restarted: the jobs container sat at its 6 GB limit running a backtest
with about 10 workers, the VM had about 1 GB free and 3 of 4 GB swap in use, and agents ran full Vitest and Playwright
copies in `/dev/shm` (RAM) at the same time. One VM holds everything: `%USERPROFILE%\.wslconfig`, swap 4 GB; Docker and
every Ubuntu test run share it. Its size follows the part of the day (T-3804, owner 17 Nov 2026: "wsl should be
restarted with less power for market hours so we have memory and cpu and ram for us as well"): 12 GB / 12 CPUs in the
session, 22 GB / 16 CPUs at night (owner 14 Nov 2026; 20GB from 12 Nov 21:45, 12GB before), see "WSL VM size by the part
of the day" below.

| Container | Limit (compose) | Measured peak, MB (watchdog `memory.jsonl`, 28 Oct - 19 Nov, hourly and at each start) |
|---|---|---|
| ideas | 3584m (19 Nov: was 4g; the room the collector's 2g needs in the night VM, 1.96x its recorded peak) | 1830 (12 Nov; 2708 before T-1417) |
| broker | 1g | 679 |
| collector | 2g (19 Nov, owner: it reached 1g in session and stalled; set live 09:42, in compose from the next collector deploy) | 1485 (19 Nov 09:43-09:53, docker stats each minute after the raise, warm-up on the old code; 1013 of 1024 before it: measure again after the warm-up fix) |
| market-data | 640m | 623 |
| ai | 1g | 751 (19 Nov) |
| trades | 352m | 252 (17 Nov) |
| web | 512m | 198 (12 Nov) |
| **live services** | 9.0 GB of limits | **5818** |
| jobs (backtests) | **dynamic (owner 14 Nov night)**: 4608m session / idle (compose), 12 GB + 18 CPUs set live for a heavy job; no swap, 12 workers (768 MB a worker, T-3480); WSL 22 GB ceiling | 12 workers measured 10 of 12 GB (T-3480) |
| Docker engine, kernel, page cache | - | ~1024 reserved (UNCALIBRATED) |
| test runs (gate, guards, Vitest) | - | 1536 headroom while a backtest runs; ~6 GB when none does |
| **total of peaks** | | 5818 + 12288 + 1024 + 1536 = **20666 of 22528 MB** |
| **total of limits (T-3379)** | 9184 + 12288 = 21472 | + 1024 Docker = **22496 of 22528 MB** (32 MB to spare: the next limit raised needs a bigger night VM or another limit lowered) |

T-3379 (board review 12 Nov: the limits summed above the VM): every container's limit plus the Docker reserve must fit
the VM; the owner chose a bigger VM over a lower jobs limit (14 Nov). The jobs row is budgeted at its heavy ceiling
(`JOBS_MEMORY_HEAVY_MB`), since the watchdog raises it live. The VM sizes and the reserve are `deploy/ops.conf`
WSL_VM_NIGHT_MEMORY_MB / WSL_VM_SESSION_MEMORY_MB / VM_DOCKER_RESERVE_MB, the limits are compose.yaml;
`tests/ops/test_memory_budget.py` fails when the limits (jobs at its heavy ceiling) do not fit the night size or the
measured peaks (jobs at its session limit) do not fit the session size, and the watchdog warns (`heavy-work.json`
`vm.size_warning`, never a hold) while the live VM differs from the size of the part of the day.

### WSL VM size by the part of the day (T-3804, owner 17 Nov 2026)

| Part | When (the one session owner, `core/shared/session.py`) | `.wslconfig` | ops.conf |
|---|---|---|---|
| session | a session day (an unverified day too) from MORNING_START to FREEZE_END | memory=12GB processors=12 | WSL_VM_SESSION_MEMORY_MB / _CPUS |
| night | everything else: after the close, nights, weekends, holidays | memory=22GB processors=16 | WSL_VM_NIGHT_MEMORY_MB / _CPUS |

One function, `deploy/docker/rest_cycle.py` `do_vm_size`, does every switch, and only on a machine that opts in
(user environment `MM_WSL_VM_SWITCH=1`, the owner's PC; docs/COMMANDS.md). It never stops a container: it runs only with
the whole stack already at rest, at two moments:
1. **Morning start** (`mm start`, run by the watchdog at MORNING_START, the stack still resting): the session size, then
   the stack starts. A stack that is already up at MORNING_START gets no start, so two more moments size it for the
   session (19 Nov 2026: on 18 and 19 Nov a night release had the whole stack up before 08:00 and the VM kept the night
   size all session):
   - **a deploy that starts the resting stack** (`mm deploy` -> `rest_cycle.py vm-size --wake`, before anything
     starts, so nothing is stopped): the session size once the night's last rest time is over (NIGHTLY_RUN_MINUTES
     before the morning start, 06:00: no rest can follow, so that stack is the session's); before it the night size
     stays, for the heavy night jobs. Only when the switch failed and Docker does not answer does the deploy stop,
     with nothing started;
   - **the minutes before the morning start** (`align_step` in the watchdog -> `scripts\mm.ps1 vm-align`, once per
     session morning, from WSL_VM_SWITCH_MINUTES + 5 min before MORNING_START until WSL_VM_SWITCH_MINUTES before it,
     07:45-07:50): a stack that is up on another size is stopped the way the night rest stops it (both projects),
     then the morning start runs (the switch, then everything up from the desired-stack record), so the collector is
     back before the session window as on any morning. Refused, with nothing stopped (one `vm_align` row), while a
     deploy, the snapshot, an external copy, a backtest rebuild, any job in the jobs container, a test run in WSL or
     a container outside the production stack is going, and at any other time of day. The launch counts as the
     morning's start attempt: the 08:00 start waits for it and takes over when it did not bring the stack up.
   Inside the session window nothing ever restarts: the watchdog's warning and the `wsl-vm-size` incident say what was
   tried, that the owner has no step today, and when the next automatic moment is.
2. **Night rest** (`mm rest`, after the whole after-close chain, the stack just stopped): the night size, then the
   nightly suite. The chain's heavy jobs therefore run on the session size: their heavy profile is held (OFF_IDLE, one
   `jobs_heavy_held` row) because it is granted only on the night size (review 17 Nov 2026: a switch after the
   collector's rest stopped the jobs container mid-chain; this way no running job is ever ended).

Refused (one plain `vm_size` row in `rest-log.jsonl`, tried again at the next of the two moments, never an incident):
inside the session window or when it begins within WSL_VM_SWITCH_MINUTES (10, the longest a whole switch may take), a
deploy or the rest holding the deploy lock, Compact-Disks.ps1's own refusals (the Run-Docker lock: a deploy, the nightly
snapshot; the external-copy lock: Copy-BackupToDrive, Mirror-Archive, a compact; any running container; a test, gate,
study or AI-training process in WSL), and the hard rule asked again just before `wsl --shutdown`. The switch: `.wslconfig`
memory= and processors= written atomically (temp file + replace; every other line and comment stays; a header with a
trailing comment is recognised; one dated `# MarketMind vm-size` line), the owner's file before the first switch kept
forever as `.wslconfig.mm-backup-<date>`, then the proven restart (`wsl --shutdown`, `docker desktop stop`, `docker
desktop start`, as Compact-Disks.ps1), the engine answering and `docker info` showing the size, every step counting
down to a deadline WSL_VM_SWITCH_MINUTES after the start (so before the window), under the deploy lock and the
maintenance flag. A failure puts the earlier `.wslconfig` back, says which size is in force (the VM kept its size; the
next boot gets the earlier size; or the VM already runs the new size until its next restart) and the stack starts on
whatever size exists. Incidents (System > Health, `wsl-vm-size`): one per failed switch, and one per session day when
the VM is not at the session size inside the session window. A non-trading day keeps the night size. By hand,
off-market, with the stack at rest: `scripts\mm.ps1 vm-size`.

Where switching is on, the jobs heavy profile is held below the night size and says so in plain words ("Night jobs run
small: ...") in the watchdog's jobs note and on System > Health (the machine memory row); where it is off (no
MM_WSL_VM_SWITCH=1, or a watchdog that does not see it) nothing is held for the VM size, only clamped to what the VM has.
A refused row names the containers that blocked it; the same containers blocking two moments in a row raise one plain
alert naming them. Every switch moment writes one line (`mm-start.log`, the rest row's `vm_switch`): switching ON/OFF,
what this process sees and what the user environment holds (a mismatch means: restart the watchdog task).

Session size 16 GB / 16 CPUs (owner 18 Nov 2026): the live containers' limits with jobs at its session limit plus the
Docker reserve (14,304 MB) fit it, so the T-3804 exception of 17 Nov (12 GB session VM, 2,016 MB over) is deleted. The size warning compares the VM with the
part of the day's size only, so this gap raises no warning. The heavy jobs profile asks for at most the VM's CPUs and
its memory minus the Docker reserve: the owner's JOBS_CPUS_HEAVY 18 in the 16-CPU night VM gives 16, said in one plain
line (`config` and `clamped` in the watchdog's jobs note and the rest-log row); the owner decides the value.

The live services keep their limits (none is lowered: a session must never be starved); the budget counts their
measured peaks. Only jobs is lowered, and it cannot overlap the tests: the shared heavy-work lock (`scripts/heavy-run.sh`
`heavy_work_why`, `deploy/ops.conf` HEAVY_WORK_*) makes every test runner wait, then refuse with one line, while a backtest
runs or the VM has less than VM_FREE_HOLD_MB free; the reverse, the backtest rebuild stops itself (resumable) when the VM
has less than `core/config/backtest.yaml` `parallel.vm_free_min_mb` free. The host watchdog writes
`local-data\docker\watchdog\heavy-work.json` every run and an incident row below VM_FREE_INCIDENT_MB (UNCALIBRATED).
Test copies live in `/var/tmp` (disk), only the tests' temp files in `/dev/shm`. The numbers are checked by
`tests/ops/test_memory_budget.py`; change a limit there and here together.

## Reporting baseline for hit rates (T-293)

Reporting only; no rule, threshold or gate changes. `core/backtest/baseline.py` is the one place that computes and
prints a T1 / hit rate. A rate is shown only together with its n, the no-skill rate for the same stop/target geometry
(driftless walk: 1/(1+RR); `shuffle_baseline` measures it from stored bars), the break-even rate after costs
((1+c)/(1+RR), c from `config/costs.yaml` via the cost model) and a Wilson interval. Below `reporting.min_n`
(`config/validation.yaml`, default 30) the text says "n too small" and withholds the figure; with no baseline it says
so instead of printing a bare percentage. Expectancy gets a seeded session-clustered bootstrap interval; MAE/MFE are
medians in R for winners and losers separately.

Where it shows: an additive `baseline` object in the scoreboard JSON (per system and session), in the backtest
`stats.json` summaries (so also in `backtest_for` lookups and the picks board's backtest block; stats files written
before T-293 have none until the next `backtest.core.cli run`) and in the replay session-review `by_kind` stats.
Existing fields are unchanged.

## Option selection guide (R-092 / T-316, T-320): information only

`GET /api/ideas/option-guide?symbol=NIFTY&side=BUY|SELL&stop=<underlying level>[&entry=&expiry=YYYY-MM-DD&exit_minutes=60&hold_trading_days=0]` (T-400: the old `realised_loss` / `open_risk` query values are gone; the server computes the daily budget)
(`BUY` = long CE, `SELL` = long PE). It reads the chain from the Insight data service on loopback (:8004, never Kite) and returns
the ATM strike and one strike either side: modelled Black-Scholes delta and theta from the chain IV (European approximation,
rate from `core/config/option_guide.yaml`), mid premium, spread %, OI and volume in lots, risk per lot at the TECHNICAL stop
(MODELLED, the larger of delta x move and a Black-Scholes reprice at the planned exit time, plus costs from `costs.yaml` and exit
slippage), lots that fit 1R available = min(1R, daily budget left) from the T-400 daily budget block (`DOES_NOT_FIT` at 0; UNAVAILABLE when the block is missing; the stop is never tightened),
theta cost to the planned exit, trading-day count to expiry from `market_calendar.json`, IV percentile (null until
`iv_history.min_days` sessions are stored in the Insight `snapshots.db`) and `EVENT_IN_WINDOW` from `core/config/event_calendar.yaml`.
A debit-spread alternative appears only when `hold_trading_days` > 0. A null or implausible IV shows n/a, never a number.
There is no rupee ceiling and no fallback: without the daily budget block (Kite margins not read) the budget is UNAVAILABLE and no row can claim FITS.
`event_calendar.yaml` ships empty: add RBI policy, Budget and result dates only from a primary source (schema in its header).
Nothing is selected, ranked, alerted or ordered. Design and open data gaps: `543472879:docs/designs/T-316-option-guide.md`.

## Signal engine data back-fill and validation report (T-302 / T-301)

`python -m collector.backfill [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--symbols A B] [--dry-run] [--data-dir D] [--root R]`
(run in `core/`, WSL venv) fills the engine's Hive Parquet store (`replay_lab/data/market_minds/bars_1m/symbol=X/date=Y/part.parquet`)
from the nightly `minute_history/minute/*.json` files. Idempotent and resumable; a partition that already has a part file is never
touched (live wins). Back-filled partitions carry the sidecar `_source.json` (`{"source": "BACKFILL"}`) and bars tagged
`HIST_BACKFILL`; a part file without the sidecar is live-recorded. `--dry-run` writes nothing. No Kite call. The warm-up
(`warmup.load_minute_history(..., store_root)`) reads the store through an in-memory DuckDB view over backfill + live partitions,
but only for sessions the nightly file lacks and that precede its newest session (the file wins; today and yesterday stay on the
REST/spool path). `collector.backfill.view_bars` / `view_sessions` are the read-only helpers.

`python -m collector.validation [--out local-data/reports/13-engine-validation.md] [--folds 4]` writes the standalone cost-aware
walk-forward report of the signal-engine family (pre-filter off / on / on+tag, 1R and 1.5R, costs from `costs.yaml`, held-out final
period, Wilson and bootstrap intervals, Holm/Bonferroni, MODELLED option leg). It is not part of `strategies.yaml` or the backtest
gate and changes no engine or trading value; the family stays UNPROVEN and observe-only.

## Signal engine library and licence record (T-307, verified 5 Oct 2026, installed versions read 6 Oct 2026)

| Library | Installed | Licence | Used for | Notes |
|---|---|---|---|---|
| polars | 1.44.2 | MIT | optional fast frames | pure-Python fallback exists; GPU engine blocked by the CPU guard |
| duckdb | 1.5.6 | MIT | read-only SQL views over the Parquet store | in-memory, read-only during a session |
| pyarrow | 25.0.1 | Apache-2.0 | Parquet read/write | |
| numba | 0.68.0 | BSD-2-Clause | optional JIT for indicators | pure-Python fallback; the indicator backend is reported in /health |
| numpy | 2.2.6 | BSD-3-Clause | indicator arithmetic | |
| kiteconnect | 5.2.2 | MIT | Kite WebSocket client (the engine never logs in) | |
| numta, ta-numba, jbqlab | not installed | n/a | verified to exist, NOT used | ta-numba needs Python 3.11 (this venv is 3.10) |
| spectre | not installed | n/a | the PyPI name is a placeholder | do not install |
| cudf and other GPU libraries | not installed | n/a | not used | CPU-only rule, enforced by the guard in `collector/guard.py` |

Licences are as published by each project on PyPI at the verification date; re-check before adding a library.

## Option ideas are paper only (owner 26 Oct 2026)

One switch, `OPTION_PAPER_ONLY` (environment of the `ideas` service; code default ON in
`core/ideas/ideas/paper_only.py`, not shared config, so it can change in a one-service hotfix). While ON, every
option idea family (STAGED_BREAKOUT / STAGED_BREAKDOWN, INTRADAY_BREAKOUT / INTRADAY_BREAKDOWN, BREAKOUT, PULLBACK, any
other) is still generated, stored and tracked as a paper outcome, but raises no alert (no sound, no banner), is never in
Ready to take / Take with care, carries `paper_only: {label: "PAPER ONLY"}` and its approval is REFUSED with "Paper only:
option ideas are being rebuilt; no option idea can be approved until a family proves itself". Stock ideas and your own
position alerts (stop / target / trail / exit of a taken trade) are unchanged. Turn it off with `OPTION_PAPER_ONLY=false`
on the ideas container (owner decision, once a family proves itself).

## Live liquidity quote at approval (T-278 / T-318, R-092)

An option idea in the live inbox carries a `liquidity` block (spread %, bid/ask, volume and open interest in units and in
lots, lot size, source, as_of, limits, verdict, reasons). Verdict `OK` / `THIN` (a limit fails) / `NO_QUOTE` (no usable
quote: Insight unreachable, not a live feed, chain older than the quote age limit (`ideas.yaml approval_quote.max_quote_age_seconds`, 60 s), contract or lot size not
found, one-sided book, volume or OI missing). THIN and NO_QUOTE add `blocked_by: ["LIQUIDITY_THIN" | "LIQUIDITY_NO_QUOTE"]`
to the item and APPROVE answers 409 with the reason; there is no override (a missing quote is not an overridable risk).

- Source: the Kite-built Insight option chain on loopback (`INSIGHT_OPTION_BASE_URL`, :8004). Orchestrator never calls Kite
  for this. One chain read is cached for `IDEAS_QUOTE_TTL_SECONDS` (default 10; a failed read is cached too) with a single
  in-flight request per underlying and expiry, so inbox polls add no Kite traffic.
- Units: Insight volume and OI are units; the `option_quality` limits in `risk.yaml` are lots, so units / lot size is compared.
- Limits are the existing UNVALIDATED `max_bid_ask_spread_percent`, `min_option_volume`, `min_option_oi`; none were changed.
- Live mode and pending entry cards only; replay/demo never fetch a live quote. The Insight chain covers a window around
  the money, so a far strike reads NO_QUOTE (fail closed).
- Settings: `IDEAS_QUOTE_TTL_SECONDS`, `IDEAS_QUOTE_TIMEOUT_SECONDS` (3), all UNCALIBRATED in the registry. The quote age limit is `ideas.yaml approval_quote.max_quote_age_seconds` (60) read by `params.quote_max_age_seconds` only (T-2500; the old variable is retired; a missing value fails closed).

## Alert acknowledge / snooze and session mode (T-283, D-25)

Alert acknowledgements are stored server-side in the Orchestrator database table `alert_acks` (append-only: one row per
acknowledge or snooze with its timestamp, `by` and `source` = phone / desktop; created idempotently on first use, never
deleted), so an acknowledgement survives a reload and is the same on the phone and the desktop.
`POST /api/ideas/alerts/ack`, `POST /api/ideas/alerts/snooze` and `GET /api/ideas/alerts/acks`
(`?events=true` for the event rows). A snooze expires on its own and is refused (HTTP 409) for a CRITICAL alert
(stop hit / exit / daily limit on a held position); acknowledging never hides an alert and approves nothing.
Environment (defaults in brackets): `ALERT_SNOOZE_MINUTES` [5,15] allowed snooze lengths; `ALERT_ACK_LOOKBACK_HOURS` [36]
how far back `GET /alerts/acks` reads.
`GET /api/ideas/session/mode` returns `PRE_OPEN | LIVE | CLOSING | CLOSED | HOLIDAY | UNKNOWN` from the exchange
calendar (`config/market_calendar.json` through `MarketSessionEngine`), never from the browser clock; UNKNOWN when the
calendar is not verified for today. PRE_OPEN is the schedule's pre-open (`core/shared/session.py`: 09:00-09:15 on a regular day). The
dashboard shows it as a badge in the top bar (`alert-acks.js`). Hooks wanted in `ideas-view.js`: `543472879:docs/designs/T-283-hooks.md`.

## Chrome notifications for alerts (T-3102)

System > Health, card "Chrome notifications": **Enable Chrome notifications** (Chrome asks once), its state for this browser
(on, off, blocked by Chrome), **Send a test**, today's counts and the last alert's chain. The header shows "Chrome alerts off"
or "Chrome alerts blocked" to the owner until it is on. It needs Chrome running with a MarketMind tab open, visible or in the
background: with every tab closed nothing arrives, and a phone gets nothing (`docs/DECISIONS.md`, 6 Nov 2026). If a test shows
nothing, check Windows notification settings for Chrome and Focus assist. Blocked: allow it from the lock icon beside the
address, then reload. `GET /api/ideas/alerts/delivery[?key=<alert id>]` reads the record (owner only). "With no tab open" in the
counts means no owner tab handled that alert. Places, modifies or cancels no order.

## Early-exit warnings before the stop (T-331, R-096)

"Consider exiting before the stop: <reason>" appears on an open position's row in the monitor (and in its detail and chart
panel) when standard adverse-move evidence appears while the price is still above the rule stop: underlying beyond the
invalidation level, a 5-minute close back through VWAP / EMA20 against you, two adverse widening bars on above-average
volume, NIFTY turning against the trade, the last-exit time near, or price close to the stop with adverse closes. It is a
warning only: the rule stop is not moved, nothing is ordered, and the thresholds are UNCALIBRATED (`core/config/early_exit.yaml`,
registered in the settings registry; `enabled: false` switches it off). Each cause fires once per position (table
`early_exit_warnings`, created idempotently, never deleted) as one quiet ACTION-tier alert `EARLY_EXIT_WARNING`, grouped by the
alert budget; a near-stop warning after the Tracker's STOP_NEAR is merged, not repeated. Causes without data (no bars, no
invalidation level) are listed under `early_exit.not_evaluated` in `/api/ideas/monitor`, never shown as "all clear".
The bar source must be registered once (`early_exit.set_bars_source`, see `543472879:docs/designs/T-331-early-exit.md`). Evidence of
usefulness: `docs/reviews/2026-10/14-early-exit-study.md` (the tool that wrote it was retired, T-3170).

## Engine leftovers, optional filters and scanner universe (T-280, T-281, T-303, T-306; all observe-only, UNPROVEN)

Every new switch below defaults to the old behaviour. Config: `core/config/signal_engine.yaml`; each is registered in `settings_registry.yaml`.

- **Restart (T-281).** After a mid-session restart the spool replay rebuilds minutes the REST back-fill already installed; they are
  now skipped (the Kite bar stays), so a minute is never duplicated in `rt.today`, the Parquet flush, VWAP or relative volume, and the
  forming minute is kept and closed once. A trigger found while replaying the spool that is older than `gateway.max_signal_age_min` is
  no longer dropped silently: the Gateway stores it as `STALE` (counted under `failed`) and never sends it.
- **Reconcile sample (T-281).** `reconcile.live_enabled: true` makes the engine compare, every `reconcile.every_minutes`, a rotating
  `reconcile.sample` of symbols with Kite 1m candles through its own REST helper (the same rate-limited call as the back-fill, read-only:
  nothing stored or installed changes). Result: `/health` field `reconcile` and the log event `reconcile_sample`. Default OFF (no extra
  Kite calls). Offline comparison of two bar files, no network: `python -m collector.reconcile_sample --engine e.json --kite k.json
  [--out report.json] [--fail-on-mismatch]` (files: `SYMBOL -> [[ts,o,h,l,c,v]]`).
- **Candidate filters (T-303).** `candidate_filters.vwap_side | pdh_pdl | rvol` (all `enabled: false`): each is one more fail-closed trigger
  condition (unknown input = not satisfied; arming unchanged), recorded in the signal's conditions and `data_quality.filters`. Enabling
  one changes the stamped `config_hash` (with all off the hash is unchanged). Compare each off/on on identical data (not run yet):
  `python -m collector.replay_report --filter-compare --out local-data/reports/14-candidate-filters-replay.md [--sessions N]`.
- **Scanner universe (T-306).** `scanner.universe.mode: fno_all` (default, unchanged) or `liquidity_top_n` (top `top_n` stocks by average
  daily turnover over `lookback_sessions` of the nightly history; `universe.max_symbols` is not applied). Preview first, nothing is applied:
  `python -m collector.universe_rank [--top-n 400] [--json]` prints the ranked list, the exclusions with reasons, the version hash and
  the difference to the current list. The list can only reach 400 if the nightly history job stores more than the F&O stocks. Switching
  the mode changes what the engine subscribes to: restart the engine, check `universe_ranked` in the log.
- **T-280:** the `INTRADAY_44EMA_PULLBACK` block was not added to `strategies.yaml`: it changes the backtest-gate cache version
  (`543472879:docs/designs/T-280-note.md`).

## T-335 (6 Oct 2026): idea level coherence

`stop >= entry` on option ideas seen on 6 Oct was the trailed (current) stop after target 1 / 2, not a creation bug (initial
stops were all below entry); WATCH_ONLY 0.0/0.0 rows are unpriced watches. `/api/ideas/list` now carries
`levels_valid`, `levels_issue`, `initial_stop`, `stop_trailed`; an entry card with incoherent initial levels is
`blocked_by INVALID_LEVELS` and cannot be approved (409, no override); `session_outcomes` drops R/rupees for such rows
(`summary.levels_invalid`). Stored rows are not rewritten. See `543472879:docs/designs/T-335-invalid-levels.md`.

## Two different outcome trackers (do not mix them up)
- The T-300 shadow scoreboard (signal engine, 1R / 1.5R targets walked on the underlying) records outcomes of observed
  engine signals that were never sent as ideas.
- The Picks board tracks its own listed setups to T1 / T2 / T3 or the stop on the underlying (`marketmind session report`,
  "Picks board"). Its `max_triggered_per_day` is an evidence-tracking cap, not the risk gate's `max_trades_per_day`.
Their numbers are separate evidence sets; neither approves a trade.

## Startup-schedule P1/P2 closures (R-095, 6 Oct 2026; shipped untested against a live session, verified by fake-clock tests)

- **Batch catch-up never competes with the live session.** Jobs marked `kite_heavy: true` in `core/config/batches.yaml`
  (`minute_history`, `session_options`, `replay_universe`, `backtest_fetch`) are DEFERRED (not run, state `DEFERRED` with
  the reason) when the runner starts on a trading day inside the live window: from the session start that
  `core/shared/session.py` gives (G8: no setting of its own) to `live_window_end_ist` (`FO.close`: 15:40 since 3 Aug
  2026). DEFERRED is not final: the next run after the close runs them. Light jobs are unaffected; weekends,
  NSE holidays and the time after the window run everything; `run --job X --force-session D` is an explicit operator override and bypasses the guard.
- **Signal engine re-warm after a late Kite login.** If `start_session` ran with no usable Kite credential, the engine
  runs the REST back-fill once (all symbols) when the credential appears later in the same session (not before 09:16, not
  after the close). Idempotent; never logs in.
- **Collector reconnect noise.** With an invalid session the collector retries every 60 s only on a trading day between
  08:30 and 15:45 IST; outside that it retries every 900 s (`MARKETMIND_COLLECTOR_IDLE_RETRY_S`).
- **Ideas worker** credential-unavailable retry is 60 s (was 300 s); `IDEAS_CREDENTIAL_RETRY_SECONDS` overrides.

## Private access from another device

Windows Tailscale Serve exposes the local Docker app only to the owner's tailnet. Check the HTTPS name with
`tailscale serve status`; open it from a device signed into the authorized tailnet. Setup and stop commands: section
11. The retired Wi-Fi gateway, WSL port proxy, passcode login and automatic reapply task have been removed.

**Owner vs testers (T-1917).** `MIA_OWNER_TAILSCALE_LOGINS` is a comma list (case-insensitive) of the owner's Tailscale
logins. It is machine-only (never commit the value): set it once as a Windows user environment variable,
`[Environment]::SetEnvironmentVariable('MIA_OWNER_TAILSCALE_LOGINS', '<login>[,<login>...]', 'User')`, open a new
terminal and redeploy the web container; `deploy/docker/compose.yaml` passes it from the deploying shell to the web
container. Check: `docker inspect marketmind-prod-web --format '{{range .Config.Env}}{{println .}}{{end}}' | Select-String MIA_OWNER`. Roles (`core/web/lib/host-guard.mjs` `accessRole`, from the request headers):
- **owner**: this PC (loopback, not through Serve) or a Tailscale login in the list: every page, writes allowed.
- **tester**: any other signed-in Tailscale login (owner 16 Nov 2026): every page and tab but System
  (`components/shell/nav.js` `testerPageAllowed`; System answers "Not available on this screen"), the owner's trades and
  ideas included; every write and every read that starts work (AI explanation or ask, knowledge search, a forced
  re-fetch) is refused, as are System's logs and Kite API list and the Development board and Kite login APIs (view only).
- Unset or empty: fails closed (committee review 13 Nov 2026): no Tailscale login is the owner (testers only; the owner only on this PC), and a production up or build of `web` on the live machine is refused until the list exists (`deploy/docker/OwnerList.ps1`, test `deploy/docker/tests/Test-OwnerList.ps1`). Simplest: put the list in the machine-only file `local-data/docker/owner-tailscale-logins` (git-ignored); every deploy reads it when the variable is not set.

## Targets: the shadow study vs the paper ideas (T-448)

- `ideas.observed_signals` (T-2989: the one outcome engine) scores the signal engine's OBSERVED signals on the underlying at fixed `TARGETS_R = (1.0, 1.5)`
  (the first two of `ideas.yaml options.targets_r: [1.0, 1.5, 2.33]`), with no premium and no costs (shadow evidence).
- Paper ideas and picks show their own T1-T3 from `ideas.yaml` / `picks.yaml`; the two are not the same measurement.
- Expected alert load: the alert budget in `alerts.yaml` (tiers, dedupe 300 s) was measured at most 5 interrupting alerts an
  hour on 8 Oct (T-273, verified live; board and stakeholder status doc); exits always sound. T-3092 (6 Nov 2026): every new idea notifies; `alerts.yaml idea_flow` decides how loudly.
