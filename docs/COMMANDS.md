# Commands: the one list (Claude, Codex, owner)

This is the only place commands live. Other docs link here instead of copying them (R-109, one source). Every command
below was run successfully on the live PC (`utkarsh-1`, checkout `D:\MarketMind`). **Last verified: 24 Oct 2026.**
When a command stops working or a better one replaces it, edit or delete it here in the same commit, and bump the date.
`tests/ops/test_commands_doc.py` fails when a script named here no longer exists or another doc grows its own copy.

**Playwright is off through 5 Jan 2027 (owner, 5 Dec 2026: defer the browser set for one month to unblock a release).** One
dated switch, `deploy/ops.conf` `PLAYWRIGHT_OFF_UNTIL=2027-01-05` (IST, inclusive; one reader `scripts/heavy-run.sh`
`heavy_playwright_off`). Until then no Playwright run starts: the gate's browser set and its next build (the gate prints
`[OFF] Playwright browser set: off until 2027-01-05 ...`), the nightly full suite's and `precheck client`'s client e2e,
`scripts/client-e2e.sh` and `scripts/collaboration-targeted-playwright.sh` (exit 3: not run, never a pass) and `mm smoke`.
The specs stay; Vitest, the production build and every safety, integrity and collector test still run. From 6 Jan it is
all on again with no code change. Every Playwright command below is paused until then. Guard: `tests/ops/test_playwright_off_until.py`.

**Faster releases through 2 Dec 2026 (owner, 12 Nov 2026: "one gate (about 5 min), deploy the app (about 10 min), then
deploy the collector (about 5 min). Can these times also be optimised until 2 Dec?").** One dated switch, `deploy/ops.conf`
`RELEASE_FAST_UNTIL=2026-12-02` (IST, inclusive; readers `scripts/heavy-run.sh` `heavy_release_fast` and
`deploy/docker/ReleaseSteps.ps1` `Test-MmReleaseFast`). Until then work already done on the SAME content is not done
again: a guard pass of the same tree (the gate's, the dev gate's or an agent's `mm guards`; the branch record is still
checked every run), the collector image when its build context is unchanged (its container keeps running), the ideas
watch when the deploy kept every Python service running. Nothing new is skipped; the safety, integrity and collector
tests and every post-deploy check run. Lines start `[FAST]`. Guards: `tests/ops/test_release_fast.py`,
`deploy/docker/tests/Test-ReleaseSteps.ps1`.

## Start here: one entry point, `scripts/mm.ps1` (owner, 20 Oct 2026)

The change-impact gate keeps each attempt's task logs, exit codes, and elapsed seconds under
`local-data/gate-logs/<sha8>/details/run.*`. Browser and Windows script diagnostics are included.
The existing gate-log retention policy also applies to these details.

Every routine job goes through this runner, from any shell. It picks the right shell for each job and carries the fixes
for the traps below, so agents stop mixing Git Bash, PowerShell and WSL by hand.

| From | Run |
|---|---|
| PowerShell | `.\scripts\mm.ps1 <command> [args]` |
| Git Bash | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/mm.ps1 <command> [args]` |

| Command | Does |
|---|---|
| `gate [sha] [-Full]` | T-2123: THE release gate, the change-impact gate (`scripts/run-gate.sh --impact` -> `scripts/impact-gate.sh`; selection `scripts/hotfix_plan.py impact`): the guard manifest, syntax of the changed files, the tests the change reaches since what runs live (`last-good.txt`) and the always-run lists of `tests/impact-always.txt` (safety; integrity on a schema change; collector continuity on capture code). T-2307: a change to what the browser draws (core/web except Vitest files, core/config/ui) also runs the Playwright browser set, the list `BROWSER_SET` of `core/web/playwright.config.ts` (39 specs, one reason each), on a next build of its own copy (one job, PW_WORKERS 4, 2 in the change freeze; off through 2027-01-05, see the note at the top). Measured 29 Oct off-market: web-only 26 s, a ideas module 65 s, a config file 40 s; 5-6 Nov with the browser set (nice 19): web change 2 m 28 s (the browser job 143 s: next build + 39 specs, 354 tests). Any time (in the change freeze at nice 15 / few processes). T-3643 / T-3796: on any client change, whatever the Playwright switch says, the type check of next build (`scripts/web-typecheck.cjs`; T-4123: then the JSDoc check of the JavaScript in `core/web/tsconfig.checkjs.json`, checkJs on `lib/` first, a file not yet clean carries `// @ts-nocheck`; the full gate runs the same script as job `webtsc` after the next build) and the CSS check (`scripts/web-csscheck.cjs`: every stylesheet through next build's own PostCSS and CSS-modules pipeline in pure mode, about 1 s). Evidence `local-data\gate-logs\<sha8>` (`RELEASE GATE PASSED for <sha8> (change-impact ...)`). `-Full`: the full suite with Playwright (the nightly report's run, evidence `local-data\gate-logs\nightly-<sha8>`; refused 08:15-15:45 IST on trading days). T-4049: every pytest test has a time
limit (`heavy_test_timeout`, 300 s; a hang fails as `TIMEOUT: <test> ran over <n> s`; Vitest: `testTimeout` of
`vitest.config.js`); the selection also picks the client unit tests that read a changed file by path or list its folder
by kind (`hotfix_plan.py walks_kind`); the dev gate's lane budget and the code-index timing guard are judged at rest
(`scripts/lane_budget.py`: a fixed calibration beside the work says how much slower a busy machine is, capped at 4x). Dry run of the selection only: `python scripts/hotfix_plan.py impact --root . --changed <file of paths>`; of the gate: `bash scripts/impact-gate.sh <sha> --changed <file>` (WSL, a Linux clone, never a Windows worktree) |
| `nightly [sha]` | T-2123: the full suite (`run-gate.sh` -> `release-gate.sh`, Playwright included; its client e2e is off through 2027-01-05) on develop as a REPORT, never a blocker: `scripts/nightly_report.py` writes `local-data\nightly\<date>-<sha8>.txt` and files or notes one `[nightly] <suite> failed` ticket per failed suite. The night rest starts it (`rest_cycle.py`) only outside a session day's MORNING_START-FREEZE_END and when the next MORNING_START is at least `deploy/ops.conf` NIGHTLY_RUN_MINUTES away, else `rest` prints `nightly suite skipped: too close to the morning start` (T-2387); refused in the change freeze. Stopping `run-gate.sh` (TERM / INT / HUP) stops every process it started |
| `guards [worktree\|sha]` | T-1704: the guard manifest `tests/guards.txt` (every repo-wide check: the architecture guards, the settings registry, T-400, T-1530 and every test that walks the repository) on one commit, about 15-45 s: Windows git makes a `core.eol=lf` archive of the commit (a worktree folder = its committed HEAD; default this checkout's HEAD), WSL unpacks it into `/dev/shm` and runs `scripts/guards.sh` (6 pytest processes, the collection's count must add up). Ends `GUARDS PASSED <sha8>`: the line every agent hands back with. Linux copy you already have: `bash scripts/guards.sh <dir> [label]`. Any time |
| `precheck <client\|python\|ops\|all>` | `scripts/precheck.sh` in WSL |
| `impact [worktree\|sha] [-Base <sha>]` | T-4049 (owner 17 Nov 2026: "should be caught before hand"): THE pre-gate check, required with `GUARDS PASSED` before hand-back or merge. Runs the release gate's own runner (`scripts/impact-precheck.sh` -> `scripts/impact-gate.sh`: guards, syntax, the change-impact selection of the commit's own `hotfix_plan.py`, the web type and CSS checks, a per-test time limit) on the committed head of a worktree (default this checkout) against what runs live (`last-good.txt`; `-Base` to compare with another commit), git in the main checkout, one heavy-run slot. Prints the gate's `[PASS]`/`[FAIL]`/`[OFF]` lines and why each failure failed, a "Not run here" line (the full suite is the nightly's; Playwright off through 2027-01-05; no image build or post-deploy check), then `PRECHECK PASSED <sha8>` or `PRECHECK FAILED <sha8>: <jobs>`; exit 75 = not started (heavy-work lock). Log `local-data\precheck-logs\<sha8>\`, never gate evidence: a deploy still needs `mm gate`. Any time |
| `test-js` | Desk/dashboard node tests (`scripts/test-js.sh`) |
| `deploy <sha> [service ...] [-OwnerReason '<why>']` | **T-3802 (owner 17 Nov 2026: "Only collector deployment should be blocked in market hours"): any time.** Inside the session hold (deploy/ops.conf FREEZE_START/END) it restarts only the app services the change reaches, each against the commit it runs (`scripts/hotfix_plan.py session`: the import graph, because every Python image holds all of core/), and prints one line with what restarts and what keeps running; market-data only with the owner's written reason (`-OwnerReason`, a restart drops the live quote stream), otherwise its part waits; the collector never (its change waits for `deploy collector` after the session end); an ideas restart pauses the Desk and alerts for about a minute; a jobs restart loses nothing (the session recorder re-reads the ideas inbox from its log); `ai` that is off stays off. Safety review 17 Nov: refused in session (exit 3, nothing restarted): a schema change, a dependency lock, a change that would leave market-data or the collector on old code beside the restarted services (unless `-OwnerReason` restarts market-data, or `-PartialDeploy '<why>'` accepts it, logged with the Windows user), a jobs restart over a running backtest, `-NoGate`, and (T-4082) a deploy that leaves the collector waiting while code or config files the collector shares with the app differ between the commit it runs (`last-good-collector.txt`) and the new one (`scripts/collector_drift.py`: the refusal names the files; a comparison that cannot be made counts as drift; `-PartialDeploy '<why>'` accepts it and the file list goes into the `PARTIAL` row of deploy-log.tsv). Exit 4 = nothing restarted, 5 = partial (the waiting services are written to `local-data\deploy-smoke\session-waits.json`; after the session the watchdog raises one report row naming them and the command; `release` stops there, no push, no PR). A deploy that waited into the session (Docker lock wait, or a long build) never starts (exit 75, `SESSION OPENED`); the hold is read again after the lock and right before the containers change. In session images build one at a time. Second review (17 Nov): a service the change reaches but the command did not name counts as waiting (the same old-code refusal, exit 5 and reminder); a start in session (`start-desired`, the morning start) only starts stopped containers (`--no-recreate`); a deploy that never started puts back the image tags its build moved; the collector is never changed under `MM_TEST_CLOCK=1`; a jobs restart needs a fresh watchdog record that no backtest runs (unknown = refused); an off-market deploy that fails its check inside the session rolls back only the services it recreated (market-data only with the owner's reason; what cannot be rolled back is an alert at once: `local-data\deploy-smoke\rollback-failed.json`, raised by the watchdog). `-Now` (Run-Docker) and `--now` (market_hours_guard.py) are test clocks: honoured only with `MM_TEST_CLOCK=1`. Off-market as before: Docker deploy of a gated SHA, then the post-deploy check (T-2123, `scripts/post_deploy_check.py` on Windows Python: every covered container `(healthy)` and its `services.json` `health_reads` answering 200 over HTTP through the web front door, web's build stamp; waits up to 180 s, seconds when warm; one attempt folder `local-data\deploy-smoke\<stamp>-<sha8>\`; a pass tops `good-history.txt`); a failed check redeploys the last good SHA from its commit-tagged images (T-1416: no rebuild when every `marketmind/<service>:<sha8>` exists). T-1488: refused unless `local-data\gate-logs\<sha8>\gate-<sha8>.log` says `RELEASE GATE PASSED` with `EXIT=0` `-NoGate '<reason>'` (off-market, targeted tests only) deploys anyway and the record keeps the reason. T-3378: a FAILED gate log of this exact commit stands; a same-tree commit's passed log (T-1707) counts only for a commit with no gate log of its own. Every deploy path (deploy, rollback, and `Run-Docker.ps1` run directly) adds a `local-data\deploy-smoke\deploy-log.tsv` row: time, sha, services, outcome, smoke folder, lane, evidence. **T-2442:** one deploy at a time: `deploy`, `rollback`, `hotfix`, `deploy collector` and `start-desired` hold `local-data\deploy-smoke\deploy.lock` for their whole run (a second one stops with `T-2442: another deploy is running (<what> <sha> ...)`, exit 2, nothing changed, after a few seconds' retry so a reader's probe never refuses it; a crashed one leaves no lock; `mm.ps1` releases it when the verb ends, also inside an open console). The night rest (`rest`, `rest-collector`) takes the same lock. A lock whose process is gone or that is older than `deploy/ops.conf` `DEPLOY_LOCK_MAX_MINUTES` (120) reads as stale: the watchdog stops waiting for it and writes one `deploy-lock` incident row. Each writes the **desired-stack record** `local-data\deploy-smoke\desired.json`: per service the commit that should run, who set it, when, why (the only writer: `scripts/mm.ps1` through `deploy/docker/DesiredStack.ps1`); a failed check puts back what the record wanted before, per service (after a deploy of some services that is two commits; last-good.txt then ends on the commit most services run), not last-good.txt for everything. While the record says `deploying` (also a deploy cut off by Ctrl+C, a closed window or a reboot) every reader takes each service's previous commit (`prev`), never the unchecked one; a service the record does not name comes from last-good.txt. `last-good.txt` stays the evidence of the last passed deploy. Before any container is recreated Run-Docker checks that every `marketmind/<service>:<sha8>` image of the up exists (built or reused) and otherwise stops with `T-2442: image pre-flight: missing ...`. A deploy while the stack rests for the night says `the stack is RESTING`, starts the app stack (for one service: the rest of it from the record first), then removes the resting mark and writes `awake` (one `deploy_woke` row in `rest-log.jsonl`); the collector stays at rest until the morning start. T-3521: every docker read before the up answers empty for a container the rest removed (never stops the deploy), and a kept container whose CPU limit was changed by hand (`docker update`) is recreated at compose's limit (jobs excepted: the watchdog owns its limit). T-3522: after an up that recreated jobs, the deploy sets the watchdog's market-time jobs CPU target (`watchdog.py --jobs-cpus`) before it queues the backtest rebuild (T-3413: `stale_check --request`; the jobs scheduler runs it as `backtest_stale_rebuild`, outside the change freeze, never beside a batch pass). Stubbed tests: `deploy/docker/tests/Test-DeployEvidence.ps1`, `Test-DesiredStack.ps1`, `Test-DeployImages.ps1`, `Test-LogCopy.ps1`, `tests/ops/test_t3522_jobs_cpus_before_rebuild.py` T-3796: the deploy waits up to 30 min for the Docker lock (Run-Docker's T-897 lock: the nightly snapshot or another deploy); a timed-out wait NEVER STARTED the deploy (Run-Docker exit 75 before any build): no check, no rollback, one line naming the holder and since when, and the command to run again; `-WaitMinutes <n>` (deploy, deploy collector, rollback) waits longer on purpose (tests `deploy/docker/tests/Test-RunDockerLock.ps1`, `Test-DeployNotStarted.ps1`) |
| `release <sha>` | Owner, 12 Nov 2026: the gate, the app deploy and the collector deploy in ONE command, in that order, each the very command of its row (own deploy lock, evidence, post-deploy check and rollback); stops at the first failure and prints one timing table (step, result, time, the time measured before) that also goes to `local-data\deploy-smoke\release-timings.tsv`. A passed gate log of the same tree is not run again (the deploy accepts it, T-1707). Any time (T-3802): in session its app deploy restarts only what the change reaches and the collector step is skipped for its window. Pipeline 17 Nov 2026: `release <sha> [-NoPush]` is the whole normal release: gate, deploy app, deploy collector (skipped, never refused, when nothing it is built from changed since `last-good-collector.txt` or outside its window), `push-develop <sha>` (develop to GitHub when the commit is on it; the pre-push dev gate as always) and `pr-develop <sha>` (the open develop -> main pull request, or a new one); one `[mm] release step i/5 <step>: <result> in <s> s` line per step; `-NoPush` stops after the deploys. Then the live check. Stub test: `deploy/docker/tests/Test-ReleaseSteps.ps1` |
| `deploy collector <sha>` | T-2123: THE only way to change the collector: its own compose project `marketmind-prod-feed` (`deploy/docker/compose.feed.yaml`) and image (`Run-Docker.ps1 -Action feed-up -ReuseImages`; the build context is `scripts/feed_context.py`'s import closure of `collector`). Refused 08:15-15:45 IST on trading days (the one hold rule), **no override** (`-NoGate` / `-AllowInSession` do not help), except the one dated value `deploy/ops.conf` `COLLECTOR_SESSION_DEPLOY_ON` (Muhurat Sun 8 Nov 2026, owner 7 Nov; printed, kept in the deploy-log row, nothing on any other date); a gated SHA; then its post-deploy check; a failure puts `local-data\deploy-smoke\last-good-collector.txt` back. T-2442: under the one deploy lock; its own desired record `local-data\deploy-smoke\desired-collector.json` (never in the app record), which the morning start reads for the collector. The first run moves the old container out of the app project (until then a full app `deploy` is refused: its `--remove-orphans` would remove it). Dry run: `Run-Docker.ps1 -Action feed-up -Ref <sha> -ReuseImages -DryRun`. Stubbed tests: `Test-DeployEvidence.ps1`, `Test-RunDockerCaptureHold.ps1`, `Test-DeployImages.ps1` (a web, ideas and full app plan never list the collector). T-3890, before or after an in-session (PARTIAL) app deploy: `python scripts/collector_drift.py --target <sha>` (read-only; `--running` defaults to last-good-collector.txt) lists the shared code and config files (core/shared, core/config, the top-level modules the collector imports) that differ between the commit the collector runs and `<sha>`: exit 0 none, 3 drift (file list), 2 unknown. Test: `tests/ops/test_t3890_collector_drift.py` |
| `rollback [sha] [service] [-DryRun] [-OwnerReason '<why>']` | T-3802: any time; in session it restarts only the services whose code differs from the target, by the deploy's session rules (market-data only with `-OwnerReason`). It takes **no `-PartialDeploy`**: a rollback that would leave market-data or the collector on other code than the rest is refused in session (exit 3); roll back off-market or name the services. T-1416: start the last good SHA (`local-data\deploy-smoke\last-good.txt`, or the SHA given) from its commit-tagged images `marketmind/<service>:<sha8>`: retag `:prod`, `up --no-build`, then the smoke; rebuilds only when a tag is missing. Every production build tags its images `:<sha8>` too; the daily cleanup keeps the images of last-good and the newest 3 smoke-passed commits (`local-data\deploy-smoke\good-history.txt`). `-DryRun` prints REUSE or BUILD and changes nothing (`Run-Docker.ps1 -Action up -Ref <sha> -ReuseImages -DryRun`). A full rollback is refused in market hours; one service any time. T-1488: only to a smoke-passed commit (`last-good.txt` or `good-history.txt`); any other commit is a `deploy`. Example: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 rollback -DryRun`; T-2442: a BUILD plan names the missing images (`BUILD (missing: marketmind/web:<sha8>, ...)`). A rollback takes the deploy lock and writes the desired-stack record like a deploy. Stubbed test: `deploy/docker/tests/Test-DeployImages.ps1` |
| `smoke [sha]` | on demand only (T-2123: never part of a deploy; off through 2027-01-05, exit 3): Playwright smoke of the live stack (`scripts/post-deploy-smoke.sh`, T-1133): the pages read-only, plus ONE write that changes nothing (T-1275, `scripts/smoke-write-probe.cjs`: POST `[]` to `/api/ideas/alerts/ack` through the web write proxy; only ideas' own 422 passes, the proxy's own 404 "Not found" (T-1273), 401 (no service token) or 502 fail); records the last good SHA. Evidence (T-1459): one folder per attempt, `local-data\deploy-smoke\<UTC stamp>-<sha8>\` (`attempt.txt`, `result.json`, screenshots), never overwritten, `latest.txt` names the newest; `deploy`/`rollback` add one `deploy-log.tsv` row per attempt (outcome, Run-Docker exit, folder). T-1661: a page's data read or a key API read (`perf-budget.json` `apiReads`) slower than 3x its budget FAILS the smoke (closed-market / Kite-login 503 excepted); a settled time over budget is a warning, printed first (`slow ...` lines) |
| `cleanup [-DryRun]` | daily cleanup (`deploy/docker/Daily-Cleanup.ps1`, T-1135); skips market hours. T-1569: the build cache is trimmed after the image removals (T-2987: after the age passes, lower least-recently-used targets 1 GB at a time down to half the cap, so a deploy's fresh build fits the cap too: `deploy/ops.conf` BUILD_CACHE_KEEP_GB, 4 GB) and the line reports the size `docker system df` measured before and after (`WARN:` when still above the 4 GB cap). Stubbed test: `deploy/docker/tests/Test-BuildCache.ps1`. T-1571: it also lists, then removes (`git worktree remove`, never forced, + `prune`, Windows git only) agent worktrees in `.claude\worktrees` that are merged into develop, clean, idle over 2 h and not locked by a running agent; `-DryRun` lists them only. Fixture test: `deploy/docker/tests/Test-AgentWorktrees.ps1` |
| `start-desired` | T-2442: start the app stack exactly as the desired-stack record says (`local-data\deploy-smoke\desired.json`; while no record exists yet: `last-good.txt`, else the newest `good-history.txt` commit (T-4338), for every service), from the commit-tagged images: `Run-Docker.ps1 -Action up -Ref <sha8> -ReuseImages -NoBuild`, one run per commit (one commit = the whole stack as before; after a deploy of some services two runs, each `-Service a,b`). Pre-flight first: every `marketmind/<service>:<sha8>` image it needs exists, otherwise `refused (T-2442 image pre-flight): missing ...`, exit 3, nothing started. Never a build. Under the one deploy lock. By hand inside the change freeze while the app stack runs it is refused (it would recreate services in session); `start` runs it with `-FromStart`; dry run of one commit: `Run-Docker.ps1 -Action up -Ref <sha8> -ReuseImages -NoBuild -DryRun` (`REFUSED: -NoBuild and missing ...` or `REUSE`). Stubbed test: `deploy/docker/tests/Test-DesiredStack.ps1` |
| `start` (or `morning`) `[-NoWait]` | T-2063: THE morning command (`deploy/docker/rest_cycle.py start`). Starts Ollama (ai-mode always), the production stack as the desired-stack record says (T-2442: `mm start-desired`, no build; allowed in the freeze because it starts the same images, the reason goes with it; refused with exit 3 while a deploy holds the deploy lock) and then the collector from its existing image (`-Action feed-up -StartOnly`: never a build, never a recreate of a running collector). T-2099: the host watchdog runs `mm start -NoWait` by itself from `deploy/ops.conf` MORNING_START on a session day (and after a PC restart, until that day's rest), never inside a deploy, logging each start / failed start in `rest-log.jsonl` and retrying with back-off. T-3598: after a Docker / WSL restart (not only a PC restart) the watchdog starts a collector that Docker left STOPPED (the app containers came back, it has restart "no") once from its existing image (`feed-up -StartOnly`), on any day, never while resting or in a deploy, one `vm_restart_collector_start` row; a crashed or removed collector is never started by it. T-2883: when the stack is already up in that window (a deploy during the rest started it) the watchdog starts Ollama by itself if it does not answer on :11434 (ai-mode always; at most 3 tries 10 min apart, `ai_start` / `ai_started` / `ai_start_gave_up` rows); `mm start` also writes its local-AI outcome as an `ai_start` row. It waits up to 15 min until every tier-1 service is `(healthy)`, runs `settings_overview.py --verify-live --expect-sha <ideas' recorded sha>` (it compares ideas' `/version`) and `go_no_go.py --no-log`, prints `NEXT: log in to Kite: http://127.0.0.1:4000/system#kite`, then waits (up to 180 min) for ideas `/health` `zerodha: connected`, then for the contract facts (`FRESH`), runs the go/no-go again and prints the backtest results / version and last night's chain line. Exit 0 = GO. It removes the resting marker and records the newest closed session as "awake" (that session's catch-up chain never stops the stack). Fake-host test: `tests/ops/test_t2063_rest_and_morning_start.py` |
| `rest [session]` | T-2063: stop the production stack (`Run-Docker.ps1 -Action down`: both projects, the collector's first, containers only, volumes and images stay; never the PC) and the local AI (`taskkill` of `ollama app.exe` / `ollama.exe`) for the night (T-3220: before a day without a session, ai-mode always and `deploy/ops.conf` `REST_KEEP_AI_OFF_DAYS=1` (default), it runs `Run-Docker.ps1 -Action down -Service <every app service but ai>` and keeps Ollama, so news keeps collecting; test `tests/ops/test_t3220_rest_keeps_ai_off_days.py`); writes `local-data\docker\watchdog\resting` first (the watchdog then shows one "resting" row) and a `rest-log.jsonl` row. Refused inside the change freeze, and (T-3899) from MORNING_START on a trading day until FREEZE_END also by hand: the watchdog's morning start would start the stack again at once (17 Nov 08:01 IST). Normally started by the watchdog once the after-close chain's summary is done (`deploy/ops.conf` `CHAIN_REST_ENABLED`, default 1). T-2442: refused while a deploy holds the deploy lock (the watchdog waits for it too). A deploy during the rest starts the app stack and clears the resting mark (see `deploy`). Morning: `start` |
| `rest-collector [session]` | T-2344: stop only the collector's project (`Run-Docker.ps1 -Action feed-down`) once its own after-close work is done: the day's tick tape compacted and every `collector: true` job of `core/config/batches.yaml` SUCCESS. The watchdog runs it by itself on today's verified session after the close; refused inside the change freeze (no override); a `rest-log.jsonl` row. T-2625: a `rest` or `rest-collector` that failed (e.g. the Run-Docker lock held by the after-close copy) or was refused by the deploy lock writes its outcome row, and the watchdog launches it again 5 min later, at most 6 times per session (`*_retry` / `*_gave_up` rows). The app stack still rests after the whole chain; `start` brings both up. Fake-host test: `tests/ops/test_t2063_rest_and_morning_start.py` |
| `dev up\|down [-Mirror] [-Debug]` | the local copy on http://localhost:3000 (T-1137; T-1575: the one local environment, `deploy/docker/environments.json`): own containers, data and images; Kite login refused; replay data, or `-Mirror` = production's live market data read-only. Never touches production; not refused in the change freeze, but a build waits for 15:45 (`docs/OPERATIONS.md`, "The local copy in the change freeze"). Prints its one URL; exit 1 when the stack did not come up. T-2440 `-Debug`: broker, ideas, trades and market-data start under debugpy (`deploy/docker/compose.dev-debug.yaml`; debugpy in the dev-only volume `marketmind-dev-debugpy`), debug ports 127.0.0.1:5678 ideas, 5679 broker, 5680 trades, 5681 market-data; then VS Code > Run and Debug > "Attach to ideas (local copy ...)". Production compose files never carry debugpy (`tests/ops/test_t2440_dev_debug.py`). `-Debug` (T-2440): the Python services run under debugpy on 127.0.0.1:5678-5681 (VS Code: Run and Debug > Attach to ...); production refuses it. |
| `ai on\|off\|status` | T-1258: depends on this host's ai-mode (`local-data\docker\ai-mode`, set once with `Run-Docker.ps1 -AiMode always\|on-demand`; unset = on-demand. T-1257: the AI app is the one news writer, no switch; an on-demand host writes news only while AI runs, and the local copy runs no writer (its stored news says "Stored news, not refreshed on the local copy")). **always** (this PC): `ai` runs with the stack (it writes the news, internet egress via `compose.ai-always.yaml`); `on` / `off` only load or unload the model in Ollama (`ai-router warm [--unload]`), never stop the container; `status` shows the container and whether a model is loaded (T-2668: and per model its share in VRAM, `100% GPU` or a `WARNING ... partly on main memory (N% GPU)` line; every ai request and warm load asks Ollama for all layers on the GPU, `num_gpu` 999, `AIAD_NUM_GPU` overrides, `auto` = Ollama decides; GET /v1/model carries the same `placement_warning`). **on-demand** (the T-1172 service): `on` / `off` start or stop only `ai` (compose profile `ai`; T-1225: its screens are the web app's AI tab) through `Run-Docker.ps1 -Action ai-on\|ai-off`, from the images the last full deploy built (never a build); `status` shows them. AI off is a normal state (exit 0); trading never waits on it. Any time, also in market hours. A deploy or rollback redeploys AI only if it is running. New 21 Oct: not yet run on the live PC. |
| (System › Health) **Restart…** on a failing service card | T-1519, not an `mm` verb: the button asks the host watchdog (POST `/api/ideas/system/restart` on ideas through the web write proxy, service token; one request file, no Docker in any container); the watchdog runs `docker restart marketmind-prod-<service>` on its next run under its own rules (services.json name; collector / jobs / ideas refused 08:15-15:45 IST on trading days without the in-session tick; `OWNER_RESTART_BUDGET` per hour, `deploy/ops.conf`) and writes `local-data\docker\watchdog
| (HTTP) `GET /ai/model`, `POST /ai/model/warm` | T-1221 / T-1271, the board's Start AI card (`/ai`), not an `mm` verb. Server :8000 relays to ai `GET /v1/model` / `POST /v1/model/warm` with the server's ai client token (capability `model/warm`). `GET` = model state `loaded\|idle\|loading\|unavailable` + `checked_at` (read-only; ai off = `unavailable`, never an error). `POST` (a write: the T-1190 service token, added by the web proxy) starts ONE background load in Ollama (the same load as `ai-router warm`; never starts or stops a container); 202 = started, 429 = one is running or one ran under a minute ago. The server sends core's calendar answer for today (`session_day`, `trading_day` from `core/shared/session.py`), so on an NSE holiday the model is kept only for the idle keep-alive (`AIAD_KEEP_ALIVE`, 30m), on a session day to the end the caller tells ai (`session_until`; else the end the watchdog told, G9). A start also clears today's `mm ai off` marker. Read from the PC through the web app (T-1575: the server publishes no port): `curl.exe -s http://127.0.0.1:4000/api/broker/ai/model`. Automatic: `deploy/docker/watchdog.py` loads the model with `ai-router warm --until <end>` on verified session days inside its warm window (the one hold rule over `AI_WARM_START`/`AI_WARM_END` = `CM_CAS.open-20m`/`FO.close+5m`: 08:55-15:45 IST on a regular day, 14:00-15:50 on Muhurat; G9) unless `mm ai off` ran today: off writes `local-data\docker\aiad-state\ai-manual-off` (the IST day) and the watchdog leaves the model off for the rest of that day's window; `mm ai on` or Start AI removes it. |

### Channel watch (T-4238, owner 19 Nov 2026: "i dont want any bot, chrome extension can be build to read that specific channel")

A read-only watcher of ONE studied Telegram option-alert channel. No bot, no Telegram login, no api id or key exists anywhere: the owner's own
Chrome, logged in to web.telegram.org, runs a small extension that only LOOKS at the channel's page (it never sends, clicks, scrolls or marks
anything read; it does nothing on any other chat) and hands each new message to the app. The app checks each new idea on our system and
shows the evidence and the measured chances on Ideas (the owner-only "Channel ideas" card) and one line on Research (Paper > Day review).
Decision support only; new command rows below were run in tests only until the first live day.

| Step | Command / action |
|---|---|
| 1. Load the extension (once) | Chrome: `chrome://extensions` > turn on Developer mode > Load unpacked > pick the folder `tools/channel-extension` (plain files, no build step). Open its Options once: type the channel name as the page shows it (a part of it is enough; a group with topics matches on the group or the topic name). |
| 2. Pair it | Open the app's **System > Settings** and press **Pair the channel extension**: the app makes its OWN local token on first use (kept in the ideas service's data folder, `channel-token`; not a Telegram credential, nothing to create by hand) and the extension, which watches that page, takes it and the app address by itself. If no extension answers, the card says so: copy the token (Show / Copy) and paste it in the extension's Options ("Test the connection" says whether the app takes it). Only the owner can make it (an owner write at the front door); "Make a new token" replaces it. |
| 3. Switch the watch on | After the first deploy that carries this change, apply core's new ai capabilities once: `Run-Docker.ps1 -Action aiad-token` (idempotent: it sets the `mia` client's list, now with `channel/read` and `channel/ingest`; without it the ai service answers 403 to the channel relay). Then `AIAD_CHANNEL_WATCH=1` for the `ai` service (default 0 = off: the ingest answers "off" and keeps nothing), then restart ai. Optional: `AIAD_CHANNEL_WINDOW_START` / `AIAD_CHANNEL_WINDOW_END` (session-owner anchors, defaults `CM_CAS.open+5m` and `FO.close-15m`: 09:20 to 15:25 in the current era), `AIAD_CHANNEL_MAX_POST_AGE_MINUTES`, `AIAD_CHANNEL_MIN_SAMPLE`, `AIAD_CHANNEL_TAKEABLE_SLACK_PCT`, `AIAD_CHANNEL_QUOTE_MAX_AGE_SECONDS`, `AIAD_CHANNEL_FAMILY_WINDOW_MINUTES` (each has its registry row). |
| 4. Open the channel | Open the channel in web.telegram.org (`/a` or `/k`, any tab of the same Chrome; the extension reads only what the page has rendered and never scrolls it; a message the channel edits is read again by its id). The toolbar badge says: ON reading, WAIT outside the window, OFF not on the channel, FIX "selectors need updating" (Telegram changed its page: edit `SELECTORS` in `tools/channel-extension/reader.js`, nothing is sent meanwhile), ERR the app is not reachable or refused the token, SET open the options. The extension asks the app for the window every minute (the card says "Waiting for the Chrome extension" when it stops). |
| The channel's measured record | `PYTHONPATH=ai/src:core python -m aiad.channel_watch.base_rates build local-data/research/alert-channel-audit --out local-data/models/eval/channel_base_rates.json` (WSL, `/opt/marketmind/aiad/.venv`): counts the R-117 audit store into setup buckets (aggregates only, no post text; the AI container reads the eval folder read-only). Without it the card says "no measured record is built yet". |
| Replay a recorded day | `ai-router channel replay <posts.json>` (a JSON list of `post_id, at, text, reply_to` of one day; the price at the post is our recorded 1-minute bar, never a live quote). `ai-router channel status` prints the watch's state. |
| Tests | `ai`: `pytest tests/test_channel_watch_*.py` (WSL, `PYTHONPATH=src`); core: `pytest ideas/tests/test_t4238_channel_router.py`; web: Vitest `tests/t4238-channel-*.test.*` (the extension's DOM reader runs on saved synthetic page fixtures); ops: none (the pairing token is the app's own, made by the ideas service). |

### Known problems (add a line whenever a command fails for an environment reason, and fix `mm.ps1` in the same commit)

| # | Symptom | Cause | Fix (in `mm.ps1`) |
|---|---|---|---|
| 1 | Deploy: "Could not unpack the committed core build context" / `tar: Cannot connect to D: resolve failed` | launched from Git Bash, Git's `tar` comes first on PATH and reads `D:` as a remote host | System32 first on PATH |
| 2 | Pipes, `$` or quotes vanish in `wsl.exe ... bash -c "..."` | PowerShell re-quotes the string | always run a script file in WSL |
| 3 | Run-Docker inside a PowerShell session stops at "Image ... Building" (NativeCommandError) | PowerShell 5.1 turns docker's stderr progress into errors | Run-Docker runs as a child `powershell.exe` |
| 4 | A PowerShell helper prints nothing and returns a wrong exit code | a function's output becomes its return value | progress goes to `Write-Host` / `Out-Host` |
| 5 | Message `"$sha: ..."` breaks parsing | `$name:` is read as a drive | write `${sha}:` |
| 6 | `cleanup-check.sh` from WSL lists Codex worktrees as stale | their gitdir paths are `D:/...`, invisible to WSL | run it from Windows Git Bash; never `git worktree prune` from WSL |
| 9 | bash: `cd: ...MarketMind
: No such file`, `trap: EXIT
: invalid signal` | a script saved by a Windows tool has CRLF line endings | every WSL script runs through `scripts/wsl-run.sh` (normalises to LF first); `.gitattributes` keeps code LF |
| 10 | After `wsl --shutdown` the app at 127.0.0.1:4000 refuses connections although every container is healthy | Docker Desktop stops forwarding published ports | restart the container (`docker restart marketmind-prod-web`); the watchdog does it after `READY_FAIL_LIMIT` refusing runs in a row, at most `RESTART_BUDGET` times an hour, then hands over (T-3499) |
| 8 | `mm gate` refused on an NSE holiday morning | the runner checked weekdays only | it uses `deploy/docker/MarketHoursHold.ps1` (exchange calendar) |
| 7 | Test results gone after a long WSL run | WSL shuts down when idle and `/dev/shm` is lost | copy results to a Windows path inside the same run |
| 13 | Disk 97 % busy, CPUs half idle, tests crawl while several agents test at once (23 Oct) | every suite read straight from `/mnt/d` / `/mnt/c` goes through WSL's Windows-drive bridge (`wslservice` ~425 MB/s) | copy the tree to `/dev/shm` or `/var/tmp` (`git archive <sha> \| tar -x -C /var/tmp/x`, or tar without node_modules/.next), get node_modules from `nm_for` (`scripts/nm-cache.sh`, known problem 21; never link `/opt` by hand), run there, delete after. Single small test files from `/mnt/d` are fine |
| 14 | A deploy rolled back with "<svc> does not run marketmind/<svc>:<sha8>" although the deploy was fine (23 Oct, ai) | Docker's containerd store gives each build a new index id even for identical images; the check compared ids, not content | fixed (T-1550): `mm.ps1` compares image content with one coverage rule. Still: don't `docker stop` production containers by hand before a deploy |
| 15 | `mm ai off` to free memory, then the AI stays off for the rest of the day and deploys skip it | `mm ai off` writes today's manual-off marker on purpose | to free memory only, unload the model: `ollama stop <model>` (check with `ollama ps`); use `mm ai off` only when AI should stay off today |
| 16 | `scripts/collaboration-targeted-playwright.sh` exits "no targeted Playwright specs supplied" | it needs the spec paths after the client dir | pass them: `bash scripts/collaboration-targeted-playwright.sh "$PWD/core/web" tests/e2e/<spec>.spec.ts ...` (all: `$(cd core/web && ls tests/e2e/*.spec.ts)`) |
| 17 | A gate "passed" while suites failed (d37fdbf2, 23 Oct) | its work folder in shared `/tmp` was deleted mid-run by another gate / an old shared-tmp cleanup | fixed (T-1561): one gate at a time, own folder under `/var/tmp/marketmind-gate-runs`, missing result = FAIL. Clean up only with `bash scripts/run-gate.sh --cleanup` |
| 18 | `docker run -v marketmind-dev-...:/v ... ls /v` from Git Bash: `cannot access 'V:/'` (24 Oct, T-1595) | Git Bash (MSYS) rewrites container paths that start with `/` into Windows paths | run `docker run` / `docker exec` with container paths from PowerShell (or `MSYS_NO_PATHCONV=1`); `scripts\dev-replay-day.ps1` is PowerShell |
| 19 | Every git command on Windows fails "fatal: Invalid path '/mnt'" (25 Oct, twice) | a git command run from WSL inside a Windows worktree (`/mnt/d/MarketMind/.claude/worktrees/...`, e.g. `precheck.sh` run in place or `git worktree repair`) wrote `core.worktree = /mnt/...` into the SHARED `.git/config` | remove that line from `D:\MarketMind\.git\config`; never run git, precheck or the gate from WSL inside a worktree folder: use `scripts/collaboration-wsl-check.sh <objects> <sha> precheck.sh ...` (its own disposable repo) or a `git archive` Linux copy. T-1628: never export `GIT_DIR` / `GIT_WORK_TREE` to make WSL git work there either: test fixtures then re-init the real repo (core.worktree) and write its `[user]`. Ops tests and fixture scripts strip every `GIT_*` (`scripts/git_env.py`), and every gate/precheck ends `[FAIL] shared git config` when the shared config has a core.worktree or another user |
| 20 | `test_t229_dashboard` LF-endings test fails only in a Linux copy made with Windows `git archive` | Windows git writes CRLF for `text=auto` files in an archive (e.g. `core/web/lib/desk-logic/desk-rows.js`) | make copies with `git -c core.eol=lf archive <sha>`; the gate's own copy (collaboration-wsl-check) is not affected |
| 12 | An agent says "No python on Windows" and edits by hand instead of running `scripts/tasks.py` or a test | `python3` on Windows is the Microsoft Store alias stub (`WindowsApps\python3.exe`), which runs nothing | on Windows always call `python` (Python 3.10, `C:\Users\utkar\AppData\Local\Programs\Python\Python310`) or `.venv-win\Scripts\python.exe`; never `python3`. Tests still run in WSL (`/opt/marketmind/mia/.venv/bin/python`) |
| 11 | A good deploy reports exit code 127 in Git Bash (255 / -1 in PowerShell) when Run-Docker.ps1 is called as `powershell.exe -Command "& ...; exit $LASTEXITCODE"` | not a missing command: `& docker ... \| Select-Object -First 1` cuts the pipe, so PowerShell 5.1 sets `$LASTEXITCODE = -1`, and the wrapper exits with it | Run-Docker.ps1 takes `@(& docker ...)[0]` and ends with `exit 0`; `mm.ps1` runs it with `-File` and was never affected; guard `tests/ops/test_t1468_native_exit_code.py` |
| 21 | Vitest `portfolio-xlsx.test.jsx` fails "expected 0.18.5 to match /^0\.20\./" outside any change (29 Oct, T-2135) | the shared WSL `/opt/marketmind/mia/web/node_modules` (a 15 Oct install, no provisioning script) has xlsx 0.18.5; the lock pins the SheetJS 0.20.3 tarball from cdn.sheetjs.com. Linking it by hand skips the lock check | never link `/opt/marketmind/mia/web/node_modules` by hand: `nm_for` (`scripts/nm-cache.sh`) checks the installed versions against the commit's lock (`node scripts/nm-check.cjs <lock> <node_modules>`, `[FAIL]` names each differing package) and otherwise uses a cached `npm ci` of the lock; one Vitest file runs through `scripts/collaboration-targeted.sh`. T-2290: every script (gates, smoke, perf probe, e2e node tests) calls `nm_for` with no default folder, so nothing needs `/opt/marketmind/mia/web/node_modules`; a `CLIENT_NM` override is checked against the lock first. T-2440: a new machine provisions WSL with `core/scripts/bootstrap-wsl.sh` (venvs, `/opt/node`, jq; never a web node_modules; `--dry-run` first) |
| 22 | A replay or study that was a minute's work runs for over an hour at 12 % CPU, with thousands of tiny file calls a second (7 Nov, T-3207: `trades.pullback_replay` over an hour unfinished from `/mnt/d`, 52 s from a Linux copy) | `shared.session.load()` stats its two files on every call; `rule.closed_candles` with no schedule calls it per row, and each stat crosses the Windows-drive bridge (known problem 13) | pass one loaded schedule (`Series` and the model bench now do), and run any study from a Linux copy (`git -c core.eol=lf archive <sha> core \| tar -x -C /var/tmp/<own folder>`); reading data from `/mnt/d` is fine |
| 23 | `python -m backtest.tools.fetch_history 'NIFTY 50' --end-date 2024-10-21 --minute-days 1756` in the jobs container stops at once: `NameError: name 'settings' is not defined` (8 Nov, T-3225) | a dead `settings` parameter threaded through `_catalogue` / `resolve` / `fetch_interval` that `main` never defined; that tool also writes `history/<SYMBOL>_<interval>.json` (not the backtest's own 1-minute store the research tools read) and rewrote every interval | parameter deleted, `--intervals` fetches only what is named; for 1-minute bars of a span use `backtest.core.cli fetch --symbols "NIFTY 50" --only minute --from 2020-01-01` (section "Backtest 1-minute bars for a span"); test `core/backtest/tests/test_t3225_minute_span_fetch.py` |
| 24 | `python -m jobs.cli run --job <name>` prints `Batch runner busy (reason another jobs run holds the lock)` / `another jobs run is active; exiting` (8 Nov 2026, research_rules started while backtest_run ran). | The jobs runner runs one job at a time (one lock); nothing was started. | Run jobs one after another: wait for the running job to finish, then start the next. The backtest 1-minute `fetch` is not a jobs job, but it writes the candle store the backtest reads: run it after `backtest_run`, never beside it. |
| 25 | A job or backtest started by hand (`docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m jobs.cli run --job X"`, `python -m backtest.core.cli ...`) printed only to the caller's terminal: `docker logs` and the Logs page showed nothing, the rebuild no progress (12 Nov 2026, T-3417) | `docker logs` shows only the container's PID 1 output | fixed in `shared.observability` (`container_stream`): a manual run's log lines and printed results now ALSO go to the container's stdout/stderr, once, so `docker logs marketmind-prod-jobs` and the Logs page show them; the rebuild logs one plain progress line per heartbeat (30 s) plus start / finish / stop |
| 26 | core pytest run with Windows Python (`.venv-win`, Python 3.10, older FastAPI) shows false failures: `iter_route_contexts` import errors, `+0530` `fromisoformat` TypeErrors in news tests (14 Nov) | the Windows venv is not the test environment; Linux runs the venv on Python 3.11 | run core tests only in WSL (`scripts/wsl-run.sh`, a Linux copy, `TMPDIR=/dev/shm`); never report a Windows-Python failure as a defect |
| 27 | `TZ=Asia/Kolkata date` in Git Bash prints UTC (no time-zone data), so an IST wait loop ended 5.5 h early on 16 Nov | This PC's clock is IST: use plain `date +%H%M` in Git Bash, or `[DateTime]::Now` in PowerShell; in WSL `TZ=Asia/Kolkata date` works |
| 28 | A backup restore into WSL (`/var/tmp`) filled D: to 0.2 GB on 16 Nov: Ubuntu went read-only, then would not start (`CreateInstance/E_FAIL`); the WSL disk and the live Docker disk both live on D: and never shrink by themselves | Check `Get-PSDrive D` first; restore large data to E: (never C:, owner 16 Nov); free D: by moving to E: or deleting only backups verified on E: (robocopy /L) |
| 29 | `powershell.exe: Invalid argument` (also `cmd.exe`) for every Windows program started in WSL from a Linux folder (`/var/tmp`, `/tmp`, `/root`); the nightly suite of 16 Nov failed 7 tests of `tests/ops/test_volume_copy_rollback_fallback.py` this way (T-3712) | since the WSL crash of row 28 the share `\\wsl.localhost\Ubuntu-22.04\` does not answer (`Test-Path` False; `\\wsl$\Ubuntu-22.04\` True), and WSL hands a Windows program its caller's Linux folder through that share | start Windows programs from a Windows-drive folder (`cd /mnt/d/MarketMind` first; a test passes `cwd=` the program's own folder). Owner step, off-market with the stack resting: restart the PC (or `wsl --shutdown`) to bring the share back |
| 30 | A deploy or `mm start` says `FAILED (Run-Docker exit 1)` while every service came up healthy (17 Nov 16:18, 19:30, 19:33 IST, T-4060) | after the up Run-Docker read a line from the jobs container with an inline `python -c "..."`: Windows PowerShell 5.1 drops the inner double quotes on the way to docker.exe, Python wrote a SyntaxError on stderr, and under ErrorAction Stop `2>&1` turns a stderr line into a terminating error | fixed: the reads after the up go through `Get-MmJobsLine` (DeployImages.ps1: plain words, never throws; a failed read is one plain line) and the line comes from `python -m jobs.cli rebuild-wait`. Never pass a quoted inline program to a native command from PowerShell |
| 31 | A core test that passes in the repository fails in a plain WSL copy of `core/` alone, e.g. `jobs/tests/test_owner_17nov_deploy_rebuild_wait.py::test_at_the_cut_off_a_younger_request_starts_with_the_normal_pool` (18-19 Nov, T-4078) | `shared.session.freeze_anchors` reads the day hold's window ends from `MIA_FREEZE_START` / `MIA_FREEZE_END` (what the deploy passes a container), else from `scripts/mm_policy.py` and `deploy/ops.conf` beside `core/`; a copy of `core/` alone has neither, so the whole trading day counts as held | copy the whole repository (`git -c core.eol=lf archive <sha> \| tar -x -C /var/tmp/x`, known problem 13), or set the two variables in the test; that test now sets them itself |
| 32 | Docker Desktop vanishes with no quit in its logs and a running `docker compose run` says `error waiting for container: unexpected EOF` (10 Dec 04:57:31 IST, nightly snapshot) | Docker Desktop had been started from a Claude desktop session (`mm start`, `docker desktop start`), so it was part of that app; the app updated itself and Windows ended all its processes (Event Viewer, AppXDeploymentServer: `ForceApplicationShutdownOption`) | never `docker desktop start` or run `Docker Desktop.exe` directly from a session; use `scripts\mm.ps1 start` (it starts Docker Desktop through `explorer.exe`, outside the caller). A Docker Desktop started the old way stays at risk until it is quit and opened from the Start menu |
| 33 | Docker Desktop is open but nothing loads; `docker ps` hangs; monitor.log says `dialing 192.168.65.7:2376: no route to host` (10 Dec, VM silent from 11:00:13 IST, seconds after the hourly safety copy started; down until noticed at 14:08) | the Docker VM froze; cause not proven. The watchdog only records `Docker is not answering` and does not restart it | `Get-Process 'Docker Desktop','com.docker.backend' \| Stop-Process -Force`, then `wsl --shutdown`, then `scripts\mm.ps1 start`. Collector ticks for the gap are lost |

## Which shell runs what

| Shell | Use it for | Do not use it for |
|---|---|---|
| **PowerShell** (Windows) | `git push`, Docker deploys, `wsl.exe ...` one-liners, Windows `python` | bash syntax (`&&`, `$VAR`, heredocs) |
| **Git Bash** (Windows) | `git` (not push of big batches), `grep`/`sed`, `python scripts/tasks.py` | `/mnt/...` paths, anything that runs in WSL |
| **WSL Ubuntu-22.04** (as root) | tests, precheck, the release gate | `git push` (hangs on HTTPS credentials) |

Rules that keep tripping agents:
- **Windows `python` needs Windows paths:** `D:/MarketMind/...` or relative paths. Git Bash's `/d/...` or `/c/...` and
  WSL's `/mnt/d/...` fail. WSL's Python needs `/mnt/d/...`.
- **Nested quotes break in `wsl.exe ... bash -c "..."` from PowerShell** (`|`, `$`, `^` get eaten). Anything with a pipe or
  a variable goes into a script file (session scratchpad, or `scripts/.tmp_*.sh`, deleted afterwards) and runs as
  `wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/c/.../script.sh`.
- **Machine paths keep the old folder names (T-2508 R2, 31 Oct 2026, deliberate):** the repository's top folders are
  `core/` (was `mia/`) and `ai/` (was `aiad/`), but the WSL test environment lives outside the repository and keeps its
  paths: `/opt/marketmind/mia/.venv` (core's Python), `/opt/marketmind/aiad/.venv` (ai's) and the deployed WSL copy under
  `/opt/marketmind/mia` (its `replay_lab/data`). Moving them means reinstalling on every machine for no gain, so scripts
  and docs name them as they are. Inside the images the code root stays `/opt/core` (`/opt/ai` for ai) and every data
  mount target is unchanged.
- **WSL tests need `TMPDIR=/dev/shm`** (the WSL disk's fsync is slow; the orchestrator suite otherwise takes 25+ min).
  `/dev/shm` is RAM (about 6 GB) shared by every agent's copies and test runs: `guards.sh` and `impact-gate.sh`
  stop at once when their temp dir has less than `HEAVY_TMP_MIN_FREE_MB` (1024 MB, `scripts/heavy-run.sh`)
  free, naming the dir and its free MB, and each removes only the folders it made (T-2628). What fills it, read-only:
  `bash scripts/heavy-run.sh tmp-report /dev/shm` (WSL).
- **Test copies go to `/var/tmp` (disk), never `/dev/shm` (owner, 11 Nov 2026; that night the Docker engine failed with
  ~1 GB free in the 12 GB WSL VM while agents' copies sat in RAM).** Keep only `TMPDIR` (the tests' small temp files) in
  `/dev/shm`. Measured 11 Nov (922 core tests, cold cache): copy and temp in RAM 37 s; copy on disk 43 s (+17 %); temp on
  disk 45 s (+20 %); both on disk 52 s (+38 %). `mm guards` and the change-impact gate already unpack to `/var/tmp`.
- **The shared heavy-work lock (owner, 11 Nov 2026).** The gate, the nightly suite, precheck, `mm guards`,
  `collaboration-targeted.sh` and the Playwright runners take a heavy-run slot and wait while a backtest runs in the jobs
  container (the host watchdog's `local-data\docker\watchdog\heavy-work.json`) or the VM has less than
  `deploy/ops.conf` VM_FREE_HOLD_MB free; after HEAVY_WORK_WAIT_MINUTES (30) they stop with one `REFUSED` line, exit 75:
  run again later. `MM_HEAVY_NO_WAIT=1` refuses at once. The memory budget per container: `docs/OPERATIONS.md` "Memory budget".
- **Nothing heavy 08:15-15:45 IST on trading days** (gate, builds, load tests share the WSL VM with the live stack).
  T-3888: inside that hold a `pytest` run with no test path, or with folders holding more than 40 test files, stops
  at once with one `refused:` line and exit 4 (`scripts/session_run_guard.py`, asked by the core and ops test set-up
  before anything is collected; 17 Nov: a loop that lost its path variable ran the whole core suite in market hours).
  Name the test files of the change; `mm guards` / `mm impact` hold a heavy-run slot and are let through. No override.
- **One gate at a time, and no load tests during it:** timing tests fail under extra load.

## Backtest rebuild by hand (owner 19 Nov 2026)

Owner, 19 Nov 2026: "the backtest rebuild must not trigger after each deploy; it is a heavy process ... it should run just once a day or in 2 days, when data changes". Interim switch `core/config/batches.yaml` `loop.stale_rebuild.on_deploy: false` (registry `ops.deploy_rebuild_wait`, UNCALIBRATED). With it false a code or config version change starts no heavy rebuild by itself: the deploy still queues the request (System says the results are for the older build), the jobs loop does not start it, `backtest_stale_rebuild` (after-close) and `backtest_run` (nightly) each print one line naming the switch and exit 0, and the previous results stay in use, labelled with the build they are for (entry checks show them as "previous build"). New data days are not added to the stored results until the rebuild runs. The owner decides when to rebuild (for example Saturday), off-market, with:

```powershell
# a full rebuild of the stored results for this code (about 20 minutes to hours; refused inside market hours; one at a time; resumable)
docker exec -w /opt/core marketmind-prod-jobs python -m backtest.core.stale_check --rebuild --force
# report only (CURRENT or STALE and what changed; starts nothing)
docker exec -w /opt/core marketmind-prod-jobs python -m backtest.core.stale_check
# Tests (WSL, from core): pytest jobs/tests/test_owner_19nov_rebuild_switch.py
```

To go back to a rebuild after every deploy set `on_deploy: true` (then the quiet-spell rules of `ops.deploy_rebuild_wait` apply).

## Backtest 1-minute bars for a span (T-3225)

The backtest's own 1-minute store (`data/backtest/minute/<SYMBOL>/<year>.json.gz` + `meta.json` "asked"), which the research tools read (`backtest.tools.groww_orb_replication`), fills over any span with the night fetch's own code: only the sessions the store has not asked, in windows under the Kite cap, recorded after each window (resumable).

```powershell
# Off-market only (refused, and a running one stops resumable, in the change freeze 08:15-15:45 IST on a trading day and the fetch blackout). Needs the Kite login. Not while the after-close chain or the night fetch runs.
# 1. What it would ask, no request (NIFTY 50 Jan 2020 - 21 Oct 2024: about 32 windows of 55 days + 1 instrument list, about 1-3 minutes):
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.core.cli fetch --symbols 'NIFTY 50' --only minute --from 2020-01-01 --plan"
# 2. The real run (re-run it if it stops: it carries on from meta.json):
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.core.cli fetch --symbols 'NIFTY 50' --only minute --from 2020-01-01"
# Tests: core/backtest/tests/test_t3225_minute_span_fetch.py, core/backtest/tests/test_t2797_t2798_night_fetch.py
```

A store that holds another instrument's bars for a whole span (T-2969: NIFTY NEXT 50 and PIIND 5-minute, found by the
coverage report) is refetched whole by its own token with `--refetch-whole`: it stages the T-2798 whole-span refetch
(`<data root>/backtest/_readjust/<interval>/<SYMBOL>`), the old store stays the one read until the new one is complete
and swapped in; a stopped run carries on when the same command runs again. Same rules as above (off-market, Kite login,
not beside `backtest_run`); then the coverage report:

```powershell
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.core.cli fetch --symbols 'NIFTY NEXT 50' PIIND --only 5minute --refetch-whole"
# Test: core/backtest/tests/test_t2969_refetch_whole.py
```

A session the store asked but holds short (T-3434: 21 Oct 2026, a regular session, held 16 bars from 15:14) is never asked
again by itself. Take it out of "asked" for the short stores only, then fetch (same rules as above: off-market, Kite login,
not beside `backtest_run`):

```powershell
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.tools.reask_session --session 2026-10-21"          # dry run: the short stores
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.tools.reask_session --session 2026-10-21 --apply"
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.core.cli fetch --only minute --from 2026-10-21"
# Test: core/backtest/tests/test_t3434_reask_session.py
```

## Correct stored 1-minute bars after a stream drop (T-3001, T-3190)

`collector.repair_bars`: a past day only, off-market, inside the collector container (its data volume); dry run unless `--apply` (each bars file backed up to `*.bak-t3001` first; corrected minutes are labelled HIST / HIST_BACKFILL). `--source archive` reads Kite's candles already in the minute archive (no Kite call). `--from-capture`: the minutes the capture check found lost. `--partial`: a drop shorter than a minute (no minute lost): only bars inside Kite's candle are replaced, a fuller stored bar is kept and reported.

```powershell
docker exec marketmind-prod-collector sh -c "cd /opt/core && python -m collector.repair_bars --day 2026-11-02 --from-capture --source archive"
docker exec marketmind-prod-collector sh -c "cd /opt/core && python -m collector.repair_bars --day 2026-11-02 --partial --source archive"
# T-3001 (2 Nov 11:03-11:07, off-market only): dry run, then the same with --apply. --apply is refused in the change
# freeze; the collector holds no freeze setting, so pass deploy/ops.conf's (unknown = the whole trading day held).
# No minute in the archive for a symbol: it is reported failed; then the same with --source kite (market-data's route).
$fz = @{}; Get-Content D:\MarketMind\deploy\ops.conf | ForEach-Object { if ($_ -match '^(FREEZE_START|FREEZE_END)=(.+)$') { $fz[$Matches[1]] = $Matches[2].Trim() } }
docker exec marketmind-prod-collector sh -c "cd /opt/core && python -m collector.repair_bars --day 2026-11-02 --from 11:03 --to 11:07 --source archive"
docker exec -e "MM_FREEZE_START=$($fz.FREEZE_START)" -e "MM_FREEZE_END=$($fz.FREEZE_END)" marketmind-prod-collector sh -c "cd /opt/core && python -m collector.repair_bars --day 2026-11-02 --from 11:03 --to 11:07 --source archive --apply"
# add --apply after reading the dry run. Tests (WSL, from core): pytest collector/tests/test_t3001_repair_bars.py collector/tests/test_t3190_repair_from_archive.py collector/tests/test_t3190_repair_sub_minute_gap.py
```

## Per-root data-quality row and index steps (T-3737 D-6, T-4180)

Read-only, past sessions, no Kite. The nightly `data_quality.reconcile_day` also writes `<data>/reconcile/sla-<session>.json` (per
index root: index minutes held, first-bar delay, option holes inside each contract's own span, bars failing the candle check; a
measurement, UNCALIBRATED, no target). The coverage report lists an index's overnight steps over 10 % (`index_steps`) for review.

```powershell
docker exec -w /opt/core marketmind-prod-jobs python -m data_quality.reconcile_day --session 2026-11-18 --sla-only
# Tests (WSL, from core): pytest data_quality/tests/test_t3737_root_sla.py backtest/tests/test_t4180_index_steps.py
```

## Real NSE F&O daily prices 2016 onward (T-3449)

NSE's public daily F&O bhavcopy (no Kite, no login) into the inbox `local-data/bhavcopy-inbox/fo`, then into the store
`<data root>/fo_eod/fo_eod.sqlite3` (tables `fo_eod`, `fo_files`; IV in `fo_iv`, `fo_term`). Source, layouts and flags:
`core/backtest/tools/fo_bhavcopy.py` and `fo_iv.py` docstrings.

```powershell
# 1. Fetch (the lead, after the close; refused 08:15-15:45 IST on a trading day). One request per session day, 3 s apart,
#    files already in the inbox skipped, stops at the first HTTP 403 / 429 (wait, run again: it resumes). ~2,600 days = ~2.5 h.
cd core; python -m backtest.tools.fo_bhavcopy fetch --from 2016-01-01 --to 2026-11-12
# 2. Load the inbox into the store (a file already loaded with the same bytes is skipped), then the IV of new dates:
python -m backtest.tools.fo_bhavcopy load; python -m backtest.tools.fo_iv
# 3. MODELLED premium vs REAL closes, 2025 onward, by moneyness / days to expiry / VIX (reads the backtest daily cache):
python -m backtest.tools.fo_model_check --out ..\local-data\reviews\fo-model-check.json
# Tests (WSL, from core): pytest backtest/tests/test_t3449_fo_real_prices.py
# Company research (core/fundamentals, store fundamentals.sqlite3 in jobs-state; config/fundamentals.yaml): the after-close
# job by hand (off-market only; it exits SKIPPED inside the hold), and the owner's re-enable of a source that refused us:
docker exec -w /opt/core marketmind-prod-jobs python -m fundamentals.job
docker exec -w /opt/core marketmind-prod-jobs python -m fundamentals.job --enable-source bse_announcements
# Tests (WSL, from core): pytest fundamentals/tests ; ai extraction (WSL, from ai): pytest tests/test_news_extract.py
# T-3454: research rows on day candles with costs futures price their development trades on these dated futures day bars
# (FUTURES_DAILY_BARS, backtest.research.futures_bars). Tests: pytest backtest/tests/test_t3454_futures_daily_bars.py
# 4. T-3524: the dated F&O stock list + membership history from every inbox file (about 18 min, ~300 MB; WSL, from core),
#    then its report (stocks per year, months UNKNOWN / COMPLETE, names that left):
python -m backtest.tools.fo_monthly_list --dir ../local-data/bhavcopy-inbox/fo; python -m backtest.tools.fo_monthly_list --report
# Tests (WSL, from core): pytest backtest/tests/test_t3524_fo_history_months.py backtest/tests/test_t3448_fo_membership_history.py backtest/tests/test_t2756_monthly_list_and_stored_universe.py
# 4b. T-3806: the dated contract lots core/backtest/data/fo_lots.json: printed (UDiFF) and DERIVED from the legacy files (~15 min,
#     Windows `python`, from core); --check-derived first proves the method on the UDiFF files (--truncate: with their traded
#     value cut the legacy way; exit 1 on any accepted lot that differs from the printed one, ~7 min each):
python -m backtest.tools.fo_monthly_list --dir ../local-data/bhavcopy-inbox/fo --check-derived --truncate
python -m backtest.tools.fo_monthly_list --dir ../local-data/bhavcopy-inbox/fo --lots
# 4c. T-3806: NSE CM bhavcopy (ONLY with the owner's yes; the F&O fetch's pacing and stops; one verified session asked first,
#     stops after 5 days in a row without a file; each answer in retrieved.jsonl). Fetch and build share ONE folder
#     (cm_bhavcopy.cm_inbox: MM_CM_BHAVCOPY_INBOX, else <data root>/cm_bhavcopy, else local-data/bhavcopy-inbox/cm); the
#     build refuses a session between the first and last file that has no file and no NO_FILE answer:
python -m backtest.tools.cm_bhavcopy fetch --from 2017-11-01 --to 2025-09-30
python -m backtest.tools.cm_bhavcopy --out <data root>/catalogue/cm_liquidity_universe.json.gz
# Tests (WSL, from core): pytest backtest/tests/test_t3806_point_in_time_coverage.py
# 5. T-3429: NSE's corporate-action adjustment days per stock (strike ladder replaced on the ex-date) into the committed record the
#    continuous futures check their detected split / bonus days against (CONFIRMED / NOT_A_CORPORATE_ACTION / UNKNOWN); ~25 min:
python -m backtest.tools.fo_adjustment_days --dir ../local-data/bhavcopy-inbox/fo --out config/fo_adjustment_days.json
# Tests (WSL, from core): pytest backtest/tests/test_t3429_nse_adjustment_days.py
# 6. T-3411: Kite's continuous futures roll bias against these dated contracts, per roll, development span (a COPIED data root with
#    backtest/futures_continuous, backtest/day and fo_eod/; WSL, from core, about 4 min for 224 underlyings):
python -m backtest.tools.roll_bias_study --root /var/tmp/<copy> --out /var/tmp/<copy>/roll_bias.json [--names NIFTY BANKNIFTY]
# Tests (WSL, from core): pytest backtest/tests/test_t3411_roll_bias.py backtest/tests/test_t3423_adjusted_continuous_futures.py
# 7. T-3238: REAL_OPTION_EOD: the MODELLED day-horizon option trades re-priced on these real NSE daily closes (entry at the close,
#    exit next open / horizon close; development span only) and the per-family model-minus-real gap (WSL, a COPIED data root):
python -m backtest.tools.fo_eod_layer --trades /var/tmp/<copy>/backtest/trades.jsonl --db /var/tmp/<copy>/fo_eod/fo_eod.sqlite3 --out /var/tmp/<copy>/fo_eod_layer.json
#    The T-3212 close-entry trades instead: `close_entry_pullback_study --mode development ... --build` then `--report --record <scratch>`
#    writes <work>/development/trades.jsonl in the layer's shape; pass it as --trades (HORIZON_CLOSE is its like-for-like exit).
# Tests (WSL, from core): pytest backtest/tests/test_t3238_fo_eod_layer.py
```

## Calibration of settings (T-4336, owner 21 Nov 2026)

```bash
# The table of every setting not yet calibrated, sourced or justified, with its class, state, reason and next step (reads the registry
# core/config/settings_registry.yaml, whose `calibration` block is the one record; writes calibration_inventory.json and .csv):
#   WSL, from core:  python -m ideas.calibration_inventory --out backtest/studies/results
# The studies (RESEARCH, read-only on a COPY of the backtest data; each has its pre-registration committed first; --register appends the
# tries to backtest/research_trials.jsonl; the pinned holdout is never read):
#   python -m backtest.tools.calibration_sweep --trades <backtest>/trades.jsonl.gz --day-root <backtest>/day --out <folder> --evaluated-at YYYY-MM-DD [--register]
#   python -m backtest.tools.calibration_cusum --trades <backtest>/trades.jsonl.gz --out <folder> [--evaluated-at YYYY-MM-DD --register]   # ~25 min
# Tests (WSL, from core): pytest ideas/tests/test_t4336_calibration_record.py ideas/tests/test_t4336_calibration_inventory.py ideas/tests/test_t3751_calibration_due.py backtest/tests/test_t4336_calibration_sweep.py backtest/tests/test_t4336_calibration_cusum.py
# Stage 3 (21 Nov 2026): every study has its pre-registration committed first (backtest/studies/t4336s3_*_preregistration.json); each reads a
# data-root COPY of the backup (the backup keeps every file gzipped: gunzip catalogue, vix, universe and minute_history first) and relaxes a
# rule only in a throwaway COPY of the code, never in the repository. Two replays must not share one catalogue folder (the second rewrites its
# eligibility file and the first ends 'INVALIDATED'): give each its own copy.
#   python -m backtest.tools.calibration_regime --root <data root> --out <folder> [--register --evaluated-at YYYY-MM-DD]   # regime bands, market-now line
#   python -m backtest.tools.calibration_model --root <data root> --db <fo_eod.sqlite3> --out <folder>                    # modelled premium against real closes, booking floor
#   python -m backtest.tools.calibration_expiry --work <folder of the roots r3 r2 r1 r0> --out <folder>                     # after four `backtest.core.cli run --layers MODELLED` replays with the floors 3, 2, 1, 0
#   python -m backtest.tools.calibration_stock --work <folder of the roots rq0 rq1 ...> --day-root <backtest/day> --out <folder>   # after one `run --layers EQUITY` replay per variant
#   python -m backtest.tools.calibration_records --tracker <tracker.sqlite3[.gz]> --ideas <orchestrator.sqlite3[.gz]> --out <folder>   # the owner's journal, the alert hold, the dry-run book
#   python -m backtest.tools.calibration_record --updates <updates.json>      # writes the registry's calibration blocks by text surgery, validated before the write
# Tests (WSL, from core): pytest backtest/tests/test_t4336s3_calibration_tools.py backtest/tests/test_t4336s3_calibration_expiry.py backtest/tests/test_t4336s3_calibration_records.py
```

## Research rules: run, check, add one (T-3231)

The after-close job `research_rules` runs every row of `core/backtest/studies/research_rules.yaml` by itself (Research > Tuning shows the result); nothing to run after a normal session. No Kite call, never an idea or an order.

```powershell
# Validate the registry and import every detector (no data read; seconds):
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.research_rules check"
# One rule again for a session, off-market (writes <data root>/backtest/research_rules/; measured 6 Nov backup: all 5 rules 2.1 min, 282 MB):
docker exec marketmind-prod-jobs sh -c "cd /opt/core && nice -n 10 python -m backtest.research_rules night --session 2026-11-09 --rule FLAG_POLE"
# Add a rule: pre-register it, give its study tool a research_rule(inp) function with a `tries` list (backtest/research_rules.py RuleInput, event()),
# then add ONE row to core/backtest/studies/research_rules.yaml (status NOT CERTIFIED). Tests: core/backtest/tests/test_t3231_research_rules.py,
# web Vitest file tests/t3231-research-rules.test.jsx
# T-3249 oscillator and crossover rows (OSC_* / XO_*, one detector backtest/tools/oscillator_rules.py, the rule in the row's params): each line is a
# cell timeframe | side | market type; latest.json lists them as market_cells. Estimated on a 10-year synthetic copy (8 Nov): first development
# ~15 min for the 22 textbook rows (one night), then ~5 min a night forward; plus 30 FAST variant rows (8 Nov, 15 fixed fast settings,
# 5-candle hold, each naming its textbook `baseline`; every try counted). Tests (WSL, from core): pytest backtest/tests -k oscillator
# T-3529 multi-leg research (spreads, straddle, iron condor on the library's daily index signals; templates in core/config/multileg_research.yaml;
# NOT CERTIFIED, MODELLED legs screen only, each row with a matched control; output backtest/multileg_research/latest.json). Off-market only:
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.multileg_research check"      # config, rows, controls (no data read)
docker exec marketmind-prod-jobs sh -c "cd /opt/core && nice -n 10 python -m backtest.multileg_research run --signal FLAG_POLE"
# Tests (WSL, from core): pytest backtest/tests/test_t3529_multileg_research.py backtest/tests/test_t3481_family_fingerprint.py
# Multi-leg certification path (owner 16 Nov 2026; core/config/multileg_certification.yaml). The paper record + certification report run inside
# the after-close paper_ledger job (ideas/paper_multileg.py; table paper_multileg in the paper-ledger file; report backtest/multileg_quotes/certification.json).
# Replay on recorded quotes (SIMULATED; the ideas JSON = Strategy idea alerts {alert_id, session, first_fired_at, detail}; run from a Linux copy, known problem 22):
python -m backtest.multileg_quotes replay --tapes <live_sessions root> --ideas <ideas.json> --from 2026-11-12 --to 2026-11-16 --out <report.md> [--json <rows.json>]
docker exec -w /opt/core marketmind-prod-jobs python -m backtest.multileg_certify show   # every family's state in words + its earliest date
# Replayed from recorded quotes (owner 16 Nov 2026 night; SIMULATED, its own table paper_multileg_replayed, counts at most half of the sessions and trades):
# the live proposer on past tapes, inputs cut at each decision. <root> = a restore ON E: of replay-data (live_sessions, catalogue/snapshots, minute_history/minute + day).
# Heavy: off-market only, one replay at a time, nice 19, 2048 MB (the scratchpad wrapper waits for scripts/heavy-run.sh's lock); D: needs 60 GB free.
python -m backtest.multileg_retro run --data <root> --from 2026-10-16 --to 2026-11-13 --exit-tapes <extra tape root> --ledger <paper ledger> --out <report.md> --json <rows.json>
python -m backtest.multileg_certify register   # once per frozen rule version: the window as every family's CANDIDATE window in core/backtest/holdout_spent.jsonl (refused if read)
# Owner only: approve a CERTIFIED family (takeable from then on) or withdraw it, through the existing go-live press (backtest.core.go_live):
docker exec -w /opt/core marketmind-prod-jobs python -m backtest.multileg_certify approve IRON_CONDOR NIFTY --who owner
docker exec -w /opt/core marketmind-prod-jobs python -m backtest.multileg_certify withdraw IRON_CONDOR NIFTY --who owner
# Tests (WSL, from core): pytest backtest/tests/test_multileg_certification_path.py backtest/tests/test_multileg_expedite.py ideas/tests/test_multileg_paper_record.py ideas/tests/test_multileg_expedite_card.py backtest/tests/test_t3553_package_sources_exit.py
# T-3611 step 7 news and macro event studies (pre-registered in backtest/studies/t3611_event_studies_preregistration.json; availability-based:
# visible at the news store's first sight, never published_at; forward sessions after 15 Nov only; thin tries INSUFFICIENT; output
# backtest/event_studies/latest.json, known-before reads cached in snapshots.jsonl beside it). Off-market only:
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.event_studies check"      # pre-registration and tries (no data read)
docker exec marketmind-prod-jobs sh -c "cd /opt/core && nice -n 10 python -m backtest.event_studies run"
# Tests (WSL, from core): pytest backtest/tests/test_t3611_event_studies.py
# T-3611 step 8 market intelligence on the existing pages (News filters, marks, the five news states, the event view; the quick
# view's instrument news, exposure links and graded event studies; Home Events card's Coming up; System's link to the
# News feed's source health). Tests (WSL): ai: pytest tests/test_t3611_news_page_marks.py; core: pytest
# broker/tests/test_t3611_news_marks_relay.py backtest/tests/test_t3611_event_studies_view.py ideas/tests/test_t3611_event_studies_route.py
# ideas/tests/test_t3611_events_upcoming.py; web Vitest file tests/t3611-news-intel.test.tsx
# T-4119 News › Drishti (ai GET /v1/news/drishti/intelligence via the broker's /api/broker/news/drishti/intelligence; prices
# from market-data's /api/market/recorded?interval=day, no Kite call; 0 credits a view). Load the paid 19 Nov answers first
# (0 credits): ai-router news drishti-saved D:\MarketMind\local-data\drishti\discovery\20261118T191545Z. Tests (WSL): ai:
# pytest tests/test_t4119_drishti_intel.py; core: pytest broker/tests/test_t4119_drishti_relay.py
# market_data/tests/test_t3109_recorded.py; web Vitest file tests/t4119-drishti-view.test.tsx
# T-4119 (19 Nov, sentiment reads, 0 credits, stored data only): ai GET /v1/news/drishti/reads?symbols=A,B&days=3&aggregate=true
# (per company / an index's members, with the measured value of the labels), the company facts of a saved run (loaded by the
# same `ai-router news drishti-saved <run folder>`: run it AGAIN after the deploy so stored stories gain their category and the
# results / calls / filings / block deals are kept), the known-before read in /v1/news/context. Tests (WSL): ai: pytest
# tests/test_t4119_drishti_reads.py tests/test_t4119_drishti_intel.py; core: pytest ideas/tests/test_t4119_news_sentiment.py
# ideas/tests/test_mood_service.py ideas/tests/test_t3611_alert_news_context.py; web Vitest file tests/t4119-drishti-view.test.tsx
# T-3610 / step 9 (broker VADER sentiment and the unread ticker reads deleted): core/broker pytest tests/test_retired_reads_and_tables.py
# T-3367: a library rule's cached development figure reruns only when its own cost, development bars or detector code changes; the night's
# latest.json says why per rule (development_rerun_because). Tests (WSL, from core): pytest backtest/tests/test_t3367_research_cache_key.py
# T-3446: the same night also runs the whole-search check (Hansen SPA / White Reality Check over every try's daily series, one synchronized
# seeded block bootstrap; Benjamini-Yekutieli across families; evidence tier labels beside each grade, never the grade): latest.json
# search_correction, per try in research_rules/search_correction.json, settings validation.yaml search_correction. Its cache format (series/1)
# is in the development key, so every rule reruns its development once ("cache format"). Measured 14 Nov (WSL, nice 19): 3,000 tries x 1,500
# sessions x 1,000 replicates 1.1 s. Tests (WSL, from core): pytest backtest/tests/test_t3446_search_correction.py
# Quant engine (audit 16 Nov 2026; core/backtest/quant: the one RNG rule and bootstrap, Monte Carlo, risk, permutation, Merton,
# per-alert first passage / volatility / time-of-day). SIMULATED / MODEL research output only, never a gate. Off-market, no Kite:
python -m backtest.quant risk --file <outcomes.jsonl> --capital <rupees> --seed 7 [--daily-loss-limit R] [--capital-limit R] [--ruin-threshold 0.5] [--extra-cost R]
python -m backtest.quant jump --file <day_bars.json> [--bootstrap 30]   # also: first-passage, profile (see backtest/quant/entry.py)
# Tests (WSL, from core): pytest backtest/tests/test_quant_resample.py backtest/tests/test_quant_risk.py backtest/tests/test_quant_jump.py backtest/tests/test_quant_alert_models.py
# What works so far (T-4333, owner 21 Nov 2026: the one ranked list of every stored strategy result, with R, R-squared, Kelly, Monte Carlo and the
# doubling-after-a-loss ruin; RESEARCH / PAPER / SIMULATED, never a gate). Research > Results reads it as GET /api/ideas/backtest/view/works (a kept part built
# in a process of its own when the night's files change). By hand, off-market, on any data root (a restored copy is fine; .gz files are read too):
python -m backtest.research.works_list build --root <data root> --out <file.json>   # about 35 s for 458 results
# Tests (WSL, from core): pytest backtest/tests/test_t4333_edge_risk.py backtest/tests/test_t4333_works_list.py ideas/tests/test_t4333_backtest_works_tab.py; Vitest: tests/t4333-works-card.test.jsx
# Exit study, PCR study (T-4333, owner 21 Nov 2026; RESEARCH / SIMULATED, pre-registered in backtest/studies/t4333_*_preregistration.json; sessions from 25 Apr 2024 never read;
# off-market, heavy: one heavy-run slot, WSL, a COPIED data root such as local-data/volume-backup/<day>/replay-data/data; MM_WSL_RUN_MAX_MIN=120 for the full run):
python -m backtest.research.exit_study run --root <data root> --out <result.json> [--sample 6000] [--only CELL ...]   # 40 exit rules x 8 cells on frozen entries, walk-forward 2018-21 / 2022-24
python -m backtest.research.exit_study register --evaluated-at YYYY-MM-DD   # every variant of every cell into core/backtest/research_trials.jsonl
python -m backtest.research.pcr_study run --root <data root> --out <result.json> [--fo-store <fo_eod.sqlite3 copy>]   # OI / volume / near-expiry PCR of the indexes, 168 tries per index
python -m backtest.research.pcr_study register --evaluated-at YYYY-MM-DD
python -m backtest.research.grader_power run --root <data root> --out <result.json> [--rules 100] [--negatives 200]   # does the library's grader see a planted edge / stay quiet on none (its own score + tiers, in the real library's context; about 5 min)
# Tests (WSL, from core): pytest backtest/tests/test_t4333_exit_rules.py backtest/tests/test_t4333_exit_capture.py backtest/tests/test_t4333_pcr_study.py backtest/tests/test_t4333_late_day_neighbours.py backtest/tests/test_t4333_grader_power.py backtest/tests/test_t3244_my_strategy_rules.py
# Edge search, stage 2 part 2 (T-4333, owner 21 Nov 2026; RESEARCH only, pre-registered in backtest/studies/t4333_*_preregistration.json; WSL, a COPIED data root, nice 10):
python -m backtest.tools.channel_style_study run --audit <audit dir> --data <data root> --out <result.json>   # how the studied channel trades, its published table checked, its ideas on our recorded option prices (9 tries)
python -m backtest.tools.qualified_list build --works <works payload> --neighbours <late-day result> --out <qualified list file>   # the frozen qualified list (who goes into the final run)
python -m backtest.tools.late_day_tuning run --data <data root> --out <result.json>   # the one small-edge line tuned on development data only, 24 tries, never the holdout
python -m backtest.tools.real_price_final_run run --data <data root> --list <qualified list file> --out <result.json>   # the list on our RECORDED option prices (measured spread, exact charges)
python -m backtest.tools.my_strategy_neighbours <YYYY-MM-DD>   # and backtest.tools.lane_scenarios_replay <YYYY-MM-DD>, late_day_tuning register, channel_style_study register: add their tries to core/backtest/research_trials.jsonl
# A row of the research rule library by hand (any row; the nightly job does the same): run_rule from backtest.research_rules on a copied data root (see the T-4333 result folders).
# Tests (WSL, from core): pytest backtest/tests/test_t4333_channel_style.py backtest/tests/test_t4333_qualified_list.py backtest/tests/test_t4333_my_neighbours.py backtest/tests/test_t4333_lane_scenarios_replay.py backtest/tests/test_t4333_late_day_tuning.py backtest/tests/test_t4333_real_price_final_run.py backtest/tests/test_t4333_edge_search.py ideas/tests/test_t3299_scenario_lane.py; Vitest: tests/t4333-edge-search-card.test.jsx
# Pricing model (owner 16 Nov 2026; backtest/quant pricing / surface / pricing_check; MODEL, never a gate; report
# local-data/reviews/2026-11-17-pricing-model-report.md). <day folder> = one day of market-data's chain archive
# (insight-data-state/archive/<YYYY-MM-DD>: chain_snapshots + chain_rows .jsonl.gz; from a backup, restored to E: only):
python -m backtest.quant price --forward 25000 --strike 25200 --days 7 --iv 0.14 --side CE [--jump-rate 3 --jump-mean -0.03 --jump-sd 0.04]
python -m backtest.quant surface --archive <day folder> --symbol NIFTY --at 10:00 [--min-oi 500] [--max-spread 0.10] [--save <data root>]   # cache: <data root>/backtest/quant_surface/<day>/<ROOT>.json.gz
python -m backtest.quant calibrate --archive <day folder> --symbol NIFTY --at 10:00 [--weight spread|vega]   # Merton-Q per expiry, about 1-5 s an expiry
# Tests (WSL, from core): pytest backtest/tests/test_quant_pricing.py
# T-3366: ANY analysis that reads a holdout records it first (append-only core/backtest/holdout_spent.jsonl; commit the new row), from a checkout
# where the ledger is writable (Windows, from core):
python -m backtest.core.holdout_once read --window BACKTEST_HOLDOUT --holdout-from <first holdout session> --reader "<ticket> (<analysis>)" --read-on <YYYY-MM-DD> --what "<file and rows read>" --approval-ref "<owner approval or omit>"
python -m backtest.core.holdout_once show      # "holdout spent on <date> by <what>" per window. Tests: pytest backtest/tests/test_t3366_holdout_reads.py
# T-4331 (owner 21 Nov 2026) RESEARCH, NOT CERTIFIED: the owner's hand method of marking NIFTY levels (year / month / week / day highs and lows as zones,
# 30m / 1h chop zones, chop-then-confirm, fade, break-retest, Supertrend and Heikin Ashi filters) against 200 random-level seeds and the previous-day levels,
# on stored NIFTY 50 5-minute and daily bars. A few minutes with 6 workers, off-market, no Kite; --data = a folder holding backtest/5minute/NIFTY_50 and
# backtest/day/NIFTY_50 (a copy of the nightly snapshot's replay-data, in a Linux folder); --holdout-ledger appends the READ event when the window is inside the pinned holdout:
python -m backtest.tools.hand_levels_study run --data <data root> --out core/backtest/studies/results/2026-11-21-hand-levels [--workers 6] [--from 2018-01-01 --to 2024-04-25 --warmup-from 2017-06-01] [--holdout-ledger core/backtest/holdout_spent.jsonl]
python -m backtest.tools.hand_levels_study register --evaluated-at 2026-11-21     # every variant and neighbour reading, both windows, as counted tries
# Tests (WSL, from core): pytest backtest/tests/test_t4331_hand_levels.py
# T-3591: the next session's live backtest verdict file (jobs step backtest_verdicts; the ideas service only reads it),
# off-market, no Kite. Tests (WSL, from core): pytest ideas/tests/test_t3591_verdict_file.py ideas/tests/test_backtest_gate.py
python -m backtest.core.live_verdict --session 2026-11-13
# T-3442 retune search (owner: never drop, retune): 43 rows in core/backtest/studies/research_rules_t3442_retune.yaml (a registry part,
# pre-registration t3442_retune_preregistration.json), graded nightly on selection signals up to 2021-12-31 only; 9,519 tries. T-3634: the night
# schedules each row by its measured cost (backtest/research/night_work.py, parallel workers); once a row is scored, its 2022-24 confirmation,
# ONCE per rule (the READ is written to holdout_spent.jsonl first; commit it), from a checkout where that ledger is writable, off-market:
python -m backtest.tools.retune_search confirm --rule RETUNE_XO_EMA_9_20_INDEX --session <YYYY-MM-DD>   # writes research_rules/retune_confirm/<rule>.json
python -m backtest.tools.retune_search tries   # tries the rows declare. Tests (WSL, from core): pytest backtest/tests/test_t3442_retune_search.py
```

## Backfill never-recorded 1-minute bars from Kite history (T-3187)

The after-close chain does this by itself for the session just closed (job `session_backfill`, System > Data shows the line); nothing to run after a normal session. These commands are for another span.

```powershell
# Off-market only (the real run refuses 08:15-15:45 IST on a trading day; a run that reaches that window stops and the next run carries on). Needs the Kite login. Not while the after-close chain runs: it spends the same budget.
# 1. What it would do, no network, nothing written (6 Nov backup: 526 stocks + 348 Nov option contracts = 874 reads, about 6 minutes at 2.5 per second; the 6 Nov nightly fetch ran nearer 2 per second, so allow 8):
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.tools.fetch_minute_history --set both --dry-run"
# 2. The real run, resumable (ledger minute_history/backfill_ledger.json). --set non-fno or --set options alone; --from/--to change the span (default 26 Oct - 6 Nov 2026); --only A,B narrows:
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.tools.fetch_minute_history --set both"
# 3. How much came back, per session and class (no Kite call), into the reviews folder:
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.tools.backfill_coverage --out /tmp/backfill-coverage.txt"
docker cp marketmind-prod-jobs:/tmp/backfill-coverage.txt local-data
eviews6-11-07-backfill-coverage.txt
# One session as the chain runs it, with its report reconcile/backfill_coverage-<session>.json:
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m jobs.cli run --job session_backfill --force-session <YYYY-MM-DD>"
# Tests: core/backtest/tests/test_t3187_minute_backfill.py, core/backtest/tests/test_t3187_session_backfill.py. Bid and ask quotes and expired contracts cannot be recovered from Kite history (the report says why, with the source).
```

## Options lane regime parity and config hash (T-3291)

```powershell
# After a deploy: the live qualification config hash (the `version` every lane log row records); compare it with the
# hash the replay report states. Prints `option_lane.qualification version=<12 hex> regime_bars=260 by_regime=on`:
docker exec marketmind-prod-ideas sh -c "cd /opt/core && python -m ideas.ideas.option_lane.config_hash"
# The router, qualification and live/replay regime parity tests (same 260 closed NIFTY 5-minute bars both ways):
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3291_regime_parity.py ideas/tests/test_t3291_regime_router.py ideas/tests/test_t3291_lane_qualification.py backtest/tests/test_t3291_lane_matrix.py backtest/tests/test_t2246_regime_report.py'
# Owner 12 Nov 2026: at most option_lane.max_open_alerts lane alerts open (check open_cap, lane log only) and option_lane.exit_plan close (held to the F&O close: idea exit, audit, replay judge, scorecard). Test:
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_lane_open_cap_hold_close.py'
# T-3364 one SMALL EDGE grader (Research page, library line by side, paper priority words); T-3360 / T-3359 pre-registered lane entry cut-off and managed exit (forward verdicts from the nightly scorecards: python -m backtest.tools.lane_entry_cutoff_study --scorecards DIR; python -m backtest.tools.lane_managed_exit_study --data-dir R --scorecards DIR); T-3361 overnight holds judged over the whole hold; T-3362 fire-time checks (ban list, results, market, risk, decay; same-minute same-side alerts one cap slot). Tests:
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3273_backtest_view.py backtest/tests/test_t3310_paper_priority.py backtest/tests/test_t3360_lane_entry_cutoff.py backtest/tests/test_t3359_lane_managed_exit.py backtest/tests/test_t3361_hold_scoring.py ideas/tests/test_t3362_lane_fire_checks.py'
# Switch one scenario on or off (MVP 029, staged): set `enabled: true|false` on its entry under option_lane.scenarios.entries of core/config/ideas.yaml (no code change), commit, gate, `scripts/mm.ps1 deploy <sha>` (an app deploy, any time; in session it restarts the services that read the file; the collector, its own project, is never touched). System › Settings shows each switch, maturity, version and settings hash. Test: ideas/tests/test_mvp_029_staged_enablement.py
```

## Stale open ideas: dry run (T-3223)

```powershell
# The open option ideas of earlier sessions the slow pass walks on their own stored levels, and the end each will get
# (plan exit, held plan, or a contract past expiry no bar read can reach). Reads the database only; --all adds stock ideas:
docker exec marketmind-prod-ideas sh -c "cd /opt/core && python -m ideas.ideas.stale_open_ideas"
# Tests:
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3223_stale_option_ideas.py ideas/tests/test_t3221_stale_stock_ideas.py'
```

## The confidence label (T-3200)

```powershell
# The label's tests (the confidence table, its nightly job and the regime word):
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_alert_confidence.py ideas/tests/test_market_regime.py ideas/tests/test_t3201_trade_alert_fold.py'
# The label's figures for one session, by hand (the after-close chain's job alert_confidence does this by itself):
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m ideas.alert_confidence_job --session <YYYY-MM-DD>"
```

## Alert messages in the browser (T-4239, T-3734)

A takeable idea and an alert that protects money reach you as a Chrome notification, the Alert box row and the spoken line, all
worded by one function (`core/web/components/alerts-global/alert-notice.js`; the idea's facts come from `core/ideas/alerts/notice.py`).
No bot, no phone service, nothing leaves the app (owner, 19 Nov 2026). It needs Chrome with a MarketMind tab open (System > Health >
Chrome notifications > Enable). Target hits and entries found are information: no notice until System > Health > "Target hits and
entries" is turned on. A protective alert repeats as the voice does; a takeable idea notifies only inside the session window.

```powershell
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t4239_alert_notice_facts.py'
# the Vitest file (copy to /var/tmp, see "One client unit-test file"): core/web/tests/t4239-alert-notice.test.jsx
```

## The pullback model bench (T-3207)

```powershell
# Does a plain numeric model predict a 20 EMA pullback holding? Off-market, read-only, no Kite, numpy only. Run from a Linux copy of core (known problem 22). --log: stamped start and end of each step, progress at least every 60 s, memory, tracebacks; each step has a time and a stall limit. Steps resume: a finished name or fold is kept in --work.
# 1. The live trigger points: python -m trades.pullback_replay --backup <backup> --out <reads.jsonl> --sample 30 --points-out <points.jsonl>
# 2. python -m backtest.tools.pullback_model_bench --data <backup>/replay-data/data/backtest --work /var/tmp/pullback_bench --build --fit --live <points.jsonl> --minutes <backup>/replay-data/data/minute_history/minute --report --out <txt> --log <log> --cpus 6 [--record] [--export ai/src/aiad/intelligence/pullback_model.json]
# --export writes only the models that passed the rule fixed in the tool (now: stocks, depth-3 trees, same day and two sessions) with their measured bands; ai/ tests check it reproduces the bench's probabilities
# Tests:
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider backtest/tests/test_t3207_pullback_model_bench.py'
```

## The measured spread table (T-3132)

```powershell
# Rebuild core/config/friction_table.json from an after-close copy (read-only; about 3 min, under 300 MB). Off-market only; the
# committed file changes the gate version, so it goes with a release.
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && ARROW_DEFAULT_MEMORY_POOL=system /opt/marketmind/mia/.venv/bin/python -m backtest.tools.friction_table --data /mnt/d/MarketMind/local-data/volume-backup/<date> --out config/friction_table.json'
```

## Tests (WSL, from PowerShell)

For the detached Paper Capital timing audit, use the two extracted snapshot files described in [the timing audit](../evidence/2026-12-06-paper-timing-audit.md#reproduce).

From `core/` in WSL:

```bash
/opt/marketmind/mia/.venv/bin/python -m ideas.paper_timing_audit \
  --ledger-copy /mnt/e/marketmind-paper-audit-20261206/orchestrator-paper-ledger.sqlite3 \
  --ideas-copy /mnt/e/marketmind-paper-audit-20261206/orchestrator.sqlite3 \
  --capital 100000 --check-session 2026-12-04 --delays 0 5 15 30 60 120
```


```powershell
# One Python test file or folder (core services); add -k NAME to pick tests
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t911_alert_service.py'
# T-4131 one HTTP chain (shared.observability.http_chain) and market_events in layers; the layer guard is in tests/ops/architecture (mm guards)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider shared/observability/tests/test_t4131_http_chain.py ideas/tests/test_t4131_market_events_layers.py ideas/tests/test_market_events.py market_data/tests/test_t827_replay_service.py'
# T-4132 the chain on trades and broker (headers, error shape, hidden portfolio bodies, budgets, broker body limit)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider trades/tests/test_t4132_http_chain.py shared/observability/tests/test_t4131_http_chain.py && cd broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t4132_http_chain.py'
# Paper capital 1-5 lakh (owner 19 Nov 2026): the paper ledger replayed on each capital (risk-budget lots, cash, heat cap, daily loss limit), GET /api/ideas/paper-capital (web Vitest file tests/paper-capital.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_paper_capital.py'
# Slow reads (T-4260, T-4199; measured read-only on a COPY of the stores, 21 Nov 2026): System > Strategies never waits for a resting or hanging collector off-session, the paper-capital replay parses its lot files once, closed trades are kept per change marker, Portfolio risk bars and event-risk news are asked together, the Ideas refresh line names the untimed rest of the build and never a count as seconds
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t4260_strategies_collector_not_waited.py ideas/tests/test_t4260_paper_capital_catalogue_lots_parsed_once.py ideas/tests/test_t4199_event_risk_news_together.py ideas/tests/test_t4199_build_counts_are_not_seconds.py trades/tests/test_t4199_closed_trades_kept.py trades/tests/test_t4199_risk_closes_together.py'
# T-4030 no page-local screen width in any stylesheet (static scan against core/config/ui/layout.json, a ledger that only shrinks): web Vitest file tests/t4030-no-width-hardcoding.test.js ("One client unit-test file" bullet)
# What changed feed and the pre-market / after-close briefs (T-3755 slices 1-2, T-3750 slice 1): the detectors, store, pass, GET /api/ideas/changes and GET /api/ideas/brief (web Vitest file tests/t3755-changes-brief.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3755_changes.py ideas/tests/test_t3755_changes_feed.py ideas/tests/test_t3750_briefs.py'
# Ops / Docker / policy tests (repository root)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops'
# T-1515 page speed: endpoint budgets (core/config/ui/perf-budget.json apiP95Ms / pages.desk.refreshP95Ms), the list
# reads encoded off the event loop, no config YAML re-parsed on a warm Ideas refresh, the config caches
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t1515_endpoint_budget.py ideas/tests/test_t1515_config_cache.py'
# T-1549 backtest rebuild resumes after a jobs restart (byte-identical result); T-1568 ideas event-loop hot paths
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider backtest/tests/test_t1549_rebuild_resume.py ideas/tests/test_t1568_loop_stalls.py'
# T-3292 slow reads (counted builds / fetches, no timing): the news page keeper; the chart levels' day read never asks for the forming day; T-3209 live-prices' recorded closes on the one shared client. T-3175: the inbox view=history is deleted (ideas/tests/test_t1723_session_ideas_and_history_view.py)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core/broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t3210_news_page_keeper.py tests/test_t2273_levels_day_read.py tests/test_t1928_chart_tail_topup.py tests/test_t3209_live_prices_one_client.py'
# T-3314 Ideas view and performance slow reads (counted builds, no timing): Ideas GET is served the kept monitor build
# while one build runs behind it (a write still waits); routes of included routers are found (http_perf.route_at: the
# Ideas' ?review= / ?testRun= reads hung on FastAPI 0.137); the performance matrix is rescored behind the read
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3314_desk_and_performance_reads.py ideas/tests/test_t3266_desk_view.py ideas/tests/test_t3293_desk_other_day.py ideas/tests/test_t1380_monitor_snapshot.py ideas/tests/test_t3222_paper_ledger_served_while_rescored.py'
# T-3210 / T-3224 the AI news read keeps each headline's tag check (counted tag checks, no timing)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/ai && PYTHONPATH=src TMPDIR=/dev/shm /opt/marketmind/aiad/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t3210_news_tag_check_kept.py'
# T-1515: /news with ai off (deadline + retry window); the smoke's page timing (node tests, no live stack)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core/broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t1515_news_ai_down.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && PATH=/opt/node/bin:$PATH node --test scripts/page-timing.test.cjs'
# T-1515 mocked page-load budget spec: core/web/tests/e2e/t1515-page-load-budget.spec.ts (run it with the targeted
# Playwright runner in an isolated Linux copy, "T-1434" bullet below; the gate's client e2e runs it too)
# T-3197 research cards: the move since the list against its call, the level's state, a corrected close is not a split (web Vitest file tests/t3197-watchlist-live.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3197_watchlist_live.py ideas/tests/test_t3098_watchlist_results.py'
# T-3141 an index reaches ideas with no volume, from every source; T-3142 the session answer names the open the live candle anchors on (web Vitest file tests/t3142-live-candle-session.test.js)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3141_index_no_volume.py ideas/tests/test_t3142_session_answer_open.py'
# T-3194 stops read on believable prices, one state per position, the at-the-line fact (web Vitest file tests/owner-5nov-plan-restart.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider trades/tests/test_t3194_stop_read.py trades/tests/test_t3194_position_state.py trades/tests/test_t3194_at_line.py'
# T-3177 Trades against Kite's book: open figure, sold lots in words, the session named, the check on what Kite shows now (web Vitest file tests/t3180-kite-book-basis.test.js; broker tests/test_broker_positions.py)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider trades/tests/test_t3180_kite_book_basis.py'
# T-3768 record chip on every idea alert (ideas/alert_record.py): kinds grouped apart, sent and paper lines apart, after costs, the reporting minimum, no advice words, the read cached on the outcome store's change (web Vitest file tests/t3768-alert-record.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3768_alert_record.py'
# T-3747 market mood: each part's definition, the label, the record and base-rate text, the routes' closed-market label, the history rebuild; the stored-news extraction (T-3834: each part's one read time and stale flag, the label by the score's place on the scale, dissent inside a part, an index's own members or the whole market said so; web Vitest files tests/mood-view.test.jsx, tests/t3834-mood-honest.test.jsx and the News › Insights row of tests/ui-wp1-screen-guard.test.jsx). Rebuild the record by hand (jobs container, off-market): python -m ideas.mood.history_job --max-days 20
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_mood_parts.py ideas/tests/test_mood_record.py ideas/tests/test_mood_service.py fundamentals/tests/test_news_stream.py'
# T-3144 My strategy live alerts: config, closed candles, Muhurat anchor, route, three-sided day (web Vitest file tests/t3144-my-strategy.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3144_my_strategies.py'
# T-3148 an index card reads its bars and levels; T-3149 every resampler and bar clock anchors on the day's real open, Kite's special-session grid is reported. Sunday check: after 14:35 on 8 Nov open a 15-minute NIFTY chart, then read `session_grid` in market-data's /health (`historical_cache.session_grid`) or its log line `session_grid day=... verdict=`: ON_SESSION_OPEN = Kite anchors on 14:20, OFF_SESSION_OPEN = it does not (bars are kept as Kite sends them, not stored while forming)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3148_index_card_bars.py ideas/tests/test_t3149_session_grid.py market_data/tests/test_t3149_special_session_grid.py'
# T-2988 the one 1m -> N-minute resampler (shared.contracts.engine_bars.resample, a named anchor): its edge rules and the golden bars of every former copy (ideas, backtest, the server chart); the guard is tests/ops/architecture/test_t2988_one_resampler.py
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t2988_one_resampler.py ideas/tests/test_t2988_resample_golden.py backtest/tests/test_t2988_resample_golden.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core/broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t2988_chart_rows_golden.py'
# T-3272 the Charts page's one prepared read GET /zerodha/chart/view[/mine] (parts, memory, a failed part's reason, the timing on fixed data printed with -s); web Vitest files tests/t3272-charts-page.test.jsx and tests/t3272-one-read.test.jsx ("One client unit-test file" bullet)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core/broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -s -p no:cacheprovider tests/test_t3272_chart_view.py'
# T-3273 the Research page's one prepared read per tab GET /api/ideas/backtest/view/{families,my-strategies,research-rules,run} (parts kept in memory, a changed input rebuilt behind the read, the grade, the equity curves in their own process, the timing on fixed data printed with -s); web Vitest file tests/t3273-backtest-page.test.jsx ("One client unit-test file" bullet)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -s -p no:cacheprovider ideas/tests/test_t3273_backtest_view.py'
# T-4244 the Research rules tab's 13 MB library is encoded once per file state (http_perf.KeptJson) and a big body's gzip is kept by its digest (counted work, no timing)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t4244_research_tab_kept_bytes.py ideas/tests/test_t2677_off_loop_bodies.py'
# Owner 7 Nov: the pullback read: the AI's checks and record (ai), the trigger, facts and panel data (trades), the after-close score (jobs); web Vitest file tests/pullback-read.test.jsx.
# T-3623: the verdict by numbers (numeric model, or the base rate with time and distance for an index), the base rate in the prompt, read-by-read record against 'fails' every time, hallucination count (AI page card: web Vitest tests/t1403-ai-screens.test.ts)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/ai && PYTHONPATH=src TMPDIR=/dev/shm /opt/marketmind/aiad/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pullback_read.py tests/test_t3207_pullback_model.py tests/test_t3623_pullback_verdict.py'
# T-3623 round 3 (dev panel, Track A explainer checks, Track B metrics, progress words) and T-3650 (the AI page's training rounds: ai view + route; server relay core/broker/tests/test_t3650_ai_rounds_relay.py; web Vitest tests/t3650-ai-rounds.test.tsx). The GPU runs themselves: ai/src/aiad/intelligence/round3_train.py / round3_infer.py in /opt/marketmind/lora-venv, off-market only
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/ai && PYTHONPATH=src TMPDIR=/dev/shm /opt/marketmind/aiad/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t3623_round3.py tests/test_t3650_model_rounds.py'
# T-3656 Round 3 rollout, T-3790: the explainer on the Ideas AI note, written by a code template (no language model, no Ollama tag) (ai alert_explainer + core ideas/alerts/second_opinion explainer_block, desk_ai_explain) and the research predictor's log and live figures (ai alert_research; web Vitest tests/t3656-explainer-live.test.tsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/ai && PYTHONPATH=src TMPDIR=/dev/shm /opt/marketmind/aiad/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t3656_alert_ai.py tests/test_t3651_second_opinion.py'
# T-4117 / T-4118: the guarded Drishti client (aiad.providers.drishti: price first, BEGIN IMMEDIATE reservations, live balance, reserve 700, no retries, append-only ledger, reconcile, answer cache, redaction, `to` = day after) and Drishti news in the news writer (OFF by default: AIAD_NEWS_DRISHTI=1). Fake Drishti only, 0 credits:
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/ai && PYTHONPATH=src TMPDIR=/dev/shm /opt/marketmind/aiad/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t4117_drishti_guard.py tests/test_t4117_drishti_v2_continuity.py tests/test_t4118_drishti_news.py'
# T-4067 (owner decision 19 Nov 2026): BSE's announcements feed read as a personal feed reader (aiad.news.official.parse_bse, owner-only on screen, one card for a filing both exchanges publish, back-off on 403 / 429 / 5xx), on a RECORDED answer (ai/tests/fixtures/news/bse_announcements_2026-11-19.xml, read once) and mocked HTTP; the broker passes the front door's owner mark; core's filing intake names a 5xx. No network:
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/ai && PYTHONPATH=src TMPDIR=/dev/shm /opt/marketmind/aiad/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t4067_bse_announcements.py tests/test_t3611_news_registry_releases.py tests/test_t4051_news_feed_recovery.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider fundamentals/tests/test_intake.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core/broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t4067_news_owner_mark.py tests/test_api_endpoints.py'
# T-4117: one-time, idempotent copy of v2's Drishti ledger, reservations and answer cache (the v2 spend counted; default source local-data/drishti/v2-drishti.sqlite3) into the ai data dir's drishti.sqlite3 (AIAD_DRISHTI_DB); run where the ai data lives:
python -m aiad.providers.drishti.v2_import [<v2 drishti.sqlite3>]
# T-4118: load the news of a saved, already-paid Drishti run (local-data/drishti/discovery/20261118T191545Z) into the news store, 0 credits, no request (idempotent; exit 3 = the writer lease is held):
ai-router news drishti-saved <run folder>
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3656_alert_research_log.py ideas/tests/test_t3651_second_opinion.py'
# T-3656 research predictor (Track B run C step 100), after the close only (a second resident 8B on the GPU): 1 export from a COPY of the ideas store, 2 score in the training venv, 3 live figures for the AI page, 4 append the predictions to the live store (inside the ideas container)
python -m ideas.alerts.second_opinion research-export --db <copy of trading.db> --out <dir>/export.jsonl
PYTHONPATH=/mnt/d/MarketMind/ai/src /opt/marketmind/lora-venv/bin/python -m aiad.intelligence.alert_research score --off-market --export <dir>/export.jsonl --out <dir>/preds.jsonl
PYTHONPATH=/mnt/d/MarketMind/ai/src /opt/marketmind/lora-venv/bin/python -m aiad.intelligence.alert_research metrics --export <dir>/export.jsonl --preds <dir>/preds.jsonl --out /mnt/d/MarketMind/local-data/models/eval/live/research_predictor.json
python -m ideas.alerts.second_opinion research-import --preds <dir>/preds.jsonl
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider trades/tests/test_pullback_read.py trades/tests/test_t3623_pullback_verdict_stored.py jobs/tests/test_pullback_outcomes.py'
# T-3397 the new Kite reads on screen: the charges check (History), the hedged pair's margin (Trades), your Kite alerts (Home) (web Vitest file tests/t3397-kite-reads.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider trades/tests/test_t3397_kite_calcs.py'
# T-3488 every Kite path spends the shared budget (core/kite_limiter.py) or is a named exception (guard tests/ops/architecture/test_t3488_kite_limiter.py, -s prints the inventory); the login calls take a slot. T-3523: alert ack / snooze send one client_ref per click (web Vitest file tests/t3523-alert-click-ref.test.js)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core/broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t3488_auth_kite_budget.py'
# T-3525/T-3527 strategies: the store, idea/paper strategies, life events, dissolve, the workbench read (payoff, Greeks, stress, margin with market-data mocked); web Vitest file tests/t3527-strategy-card.test.jsx
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider trades/tests/test_t3525_strategies.py trades/tests/test_t3527_strategy_workbench.py'
# T-3217 the GIFT NIFTY read of the next open on Trades: per leg with / against, the held-back record, stale says so (web Vitest file tests/t3217-gift-read.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider trades/tests/test_t3217_gift_read.py market_data/tests/test_t3217_gift_held_back.py'
# Measure it off-market (step 1 refuses in session; Windows Python, from core/ with PYTHONPATH=core): reads a day from a volume backup, then a sample for step 2
python -m trades.pullback_replay --backup local-data/volume-backup/<DATE> --out reads.jsonl --sample 30
# Step 2: seconds per read, GPU and memory on local Qwen. WSL cannot reach Ollama and Windows Python is 3.10, so a throwaway container of the AI image runs this worktree's code (no stack volume, no token); from PowerShell (known problem 18)
docker run --rm --gpus all --add-host host.docker.internal:host-gateway -v <worktree>/ai/src:/wt:ro -v <folder with reads.jsonl>:/sp -e PYTHONPATH=/wt -e AI_DATA_DIR=/tmp/aiad -e AI_OLLAMA_URL=http://host.docker.internal:11434 -e AI_OLLAMA_DOCKER_HOST=1 -e AI_OLLAMA_HOST=windows_host -e AI_ANALYSIS_PROVIDERS=local --entrypoint python marketmind/ai:prod -m aiad.intelligence.pullback_measure --reads /sp/reads.jsonl --off-market --also-load nomic-embed-text:latest
# T-3623 the fixed test set (development touches, known outcomes, three chronological splits, one touch per name and session, embargoed: train 2018-21 / validation 2022-23 / held_back 2024, read once), prompt versions scored nightly on validation only (job pullback_prompt_eval: off-market only via shared.session), LoRA data dry run; tests
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/ai && PYTHONPATH=src TMPDIR=/dev/shm /opt/marketmind/aiad/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t3623_prompt_versions.py tests/test_t3623_audit_replay_registry.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider jobs/tests/test_t3623_pullback_prompt_eval.py backtest/tests/test_t3623_pullback_testset.py'
# Rebuild the test set (off-market, from a Linux copy of core, known problem 22): the bench's --build into <work>, then the draw (fixed seed)
python -m backtest.tools.pullback_model_bench --data <backup>/replay-data/data/backtest --work /var/tmp/<own>/work --build --cpus 8
python -m backtest.tools.pullback_testset --work /var/tmp/<own>/work --out <worktree>/ai/src/aiad/intelligence/pullback_testset.jsonl
# Score prompt versions by hand (report only; --record <aiad.sqlite3> records and may promote): the same throwaway AI-image container as the measure step above, python -m aiad.intelligence.pullback_eval --off-market [--version v2] [--limit 20]
# LoRA data and plan, no training (full training needs torch/peft/transformers/bitsandbytes and the full Qwen3-8B weights, not on this PC): python -m aiad.intelligence.pullback_lora --off-market --dry-run --out <folder>
# Hand-run checks (read-only, off-market, from core with the core venv): python -m collector.first_bar_compare --store <collector data root> --session YYYY-MM-DD --kite fut.json (T-3071: an index future's first 1-minute bar against Kite's candle); python -m trades.console_compare <tradebook.csv>; T-3752: the owner's Console tradebook CSVs of an inbox folder paired into round trips, gross before charges, read-only: `python -m trades.console_import <inbox folder> [--out trips.json]` (tests: trades/tests/test_t3752_console_import.py) --day YYYY-MM-DD (a Zerodha Console Tradebook day against the Tracker's fills); python -m backtest.selection.cli build|train|report (the SHADOW selection-model research pipeline, T-184; no live effect)
# T-3623 hand-run fine-tune tools (off-market, GPU, the training venv /opt/marketmind/lora-venv; usage in each module's docstring): ai/src/aiad/intelligence/pullback_lora_train.py (QLoRA run), pullback_lora_gguf.py (GGUF for Ollama import), pullback_lora_serve.py (Ollama-shaped scorer on 127.0.0.1:11436), python -m aiad.intelligence.setup_scorecard / pullback_replay / pullback_audit / dev_panel / alert_lessons / overnight_report / round3_review (round 3 evaluation and the experiment folder)
# T-3111 alert truth: liquidity alerts on open legs only, a failed read never opens one, real hold words, history acks through the alert, stored Ideas verdicts and the day's story (web Vitest file tests/t3111-delivery.test.js)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3111_alert_truth.py'
# T-3109 News story briefing: vectors, citation and figure check, bounded queue (ai); price reaction (broker); recorded bars (market-data); web Vitest file tests/t3109-story-briefing.test.tsx
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/ai && TMPDIR=/dev/shm /opt/marketmind/aiad/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t3109_news_briefing.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core/broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t3109_news_briefing.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider market_data/tests/test_t3109_recorded.py'
# T-3099 News: one story per near-duplicate group, filters before the page cut, full details (ai, broker; web Vitest file tests/t3099-news-details.test.tsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/ai && TMPDIR=/dev/shm /opt/marketmind/aiad/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t3099_news_grouping.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core/broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t3099_news_details.py'
# T-1148 quotes from the stream first: market-data /quotes, ideas display reads, the engine view, the one rule
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider market_data/tests/test_t1148_stream_quotes.py ideas/tests/test_t1148_quiet_stream.py collector/tests/test_t1148_stream_quotes.py'
# T-2509 Ideas / header backend: Kite margin calculation (broker), sizing margin, Room today, header readiness / data,
# next-session events, Home's desk_action; the guard on the one Kite calculation is tests/ops/test_t2498_no_order_path.py
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider broker/tests/test_t2509_order_margin_route.py ideas/tests/test_t2509_size_margin.py ideas/tests/test_t2509_room_today.py ideas/tests/test_t2509_header_facts.py ideas/tests/test_t2509_events_next.py ideas/tests/test_t2128_dashboard_view.py'
# T-586 follow-up / T-1565 (one poller per browser, list deltas): the server deltas, the Ideas page’s conditional GET + bridge,
# the web data hub (Vitest, "One client unit-test file" bullet below: tests/t586-data-hub.test.js) and the mocked browser
# spec core/web/tests/e2e/t586-one-poller.spec.ts (targeted Playwright runner, as T-1515's)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t1565_list_deltas.py ideas/tests/test_t1564_read_etags.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && for f in tests/test_t586_desk_push.js tests/test_t1565_desk_delta.js; do /opt/node/bin/node --test $f || exit 1; done'
# Architecture guards (ownership, imports, UI maths, citations; T-1233..T-1241). T-1704: every develop push and the
# release gate's step 0 run the whole guard manifest instead (tests/guards.txt): `scripts\mm.ps1 guards [worktree|sha]`
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops/architecture'
# Regenerate docs/ARCHITECTURE.md section 2 after editing docs/architecture/owners.yaml (Git Bash; --check to compare)
python scripts/owners_table.py --write
# Regenerate core/config/session_days.json (the web client's day answers, T-1641) after editing session_schedule.yaml or
# market_calendar.json (Git Bash; `check` to compare; ideas/tests/test_t1641_special_sessions_everywhere.py guards it)
python core/shared/session.py write
# Regenerate core/web/tests/fixtures/config-context.json (T-1208: the Orchestrator's config/context payload for the client
# unit tests and e2e mocks) after editing any core/config file it reads (Windows `python`, from core/; `check` to compare;
# ideas/tests/test_t1208_config_context.py guards it)
cd mia && python -m ideas.config_context write
# T-1611 current-architecture drawings (SVG + architecture.json in core/web/public/architecture/current and
# docs/architecture/diagrams), generated from compose / environments / services / data-volumes, storage_stores.json,
# batches.yaml, kite_limits.yaml, front-door-routes.json, owners.yaml: regenerate after editing any of them (Windows
# `python` or the WSL venv; --check to compare). Guard: tests/ops/test_t1611_architecture_diagrams.py; view test:
# core/web/tests/t1611-architecture-view.test.jsx ("One client unit-test file" bullet below)
python scripts/architecture_diagrams.py
# T-2756: the monthly F&O stock list core/backtest/data/fo_list_monthly.json from NSE UDiFF F&O bhavcopy files in a folder
# (Windows `python`, from core/; the inbox is read-only). A new list changes the backtest fingerprint: commit, deploy, rebuild.
cd core && python -m backtest.tools.fo_monthly_list --dir ../local-data/bhavcopy-inbox/fo
# T-2589: the status block at the top of docs/CURRENT_STATE.md (live commit per service, last 5 releases, open P0/P1,
# what waits on the owner, in-session checks pending) from docs/BOARD.md + local-data/deploy-smoke (desired.json,
# deploy-log.tsv). The pre-commit hook (and pre-merge-commit) refreshes it on EVERY commit, so nobody runs it by hand;
# --check to compare. Without local-data (a worktree, a fresh clone) the live part last written on the live PC is kept.
# T-2601: after `git commit <paths>` the post-commit hook (`scripts/regen.py --post-commit`) puts the regenerated block
# into the real index too, so the commit leaves a clean tree (it read `MM docs/CURRENT_STATE.md` before).
# Tests: tests/ops/test_t2589_current_state.py; guard tests/ops/architecture/test_t2589_structure_docs_fresh.py
python scripts/current_state.py --write
# UI tokens / layout / perf budgets (T-1394): regenerate both ui-tokens.css + core/web/lib/ui-layout.js after an edit of
# core/config/ui/*.json (--check to compare); guard: tests/ops/test_ui_tokens.py
python scripts/ui_tokens.py --check
# Ideas / dashboard JS unit tests
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && /opt/node/bin/node tests/test_t911_alert_ids.js'
# Test tiers (T-2123, docs/PROCESS.md 5b): while developing run ONLY the targeted tests above (one file, one Vitest
# file); a push to develop runs scripts/dev-gate.sh (architecture lane + syntax); every deploy needs the change-impact
# gate (mm gate); the full suite runs nightly as a report (mm nightly). Precheck = one area of the full suite (T-1531: `release-gate.sh --area <area>`;
# all = the full gate), for a release candidate, not every push: client = vitest, next build, client e2e, dashboard JS,
# node --test (core/tests, tests/e2e/*.test.cjs); python = every core/ and ai/ pytest suite
# incl. backtest; ops = tests/ops, shell tests, Windows deploy-script tests (powershell.exe through WSL interop), the
# Docker context check; ops/all also run cleanup-check.sh
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/precheck.sh ops
# The FULL suite on HEAD (the nightly report's run, about 5 min; evidence in local-data/gate-logs/nightly-<sha>, T-3322; the release
# gate is `bash scripts/run-gate.sh --impact [--base <sha>] [sha]`, below `mm gate`). Owner 24 Oct 2026: no screenshots or
# visual baselines, no Docker image build (scripts/docker_context_check.py checks every COPY source against the deploy
# context; the deploy builds the images), no mutation floor. Memory (deploy/ops.conf GATE_*): GATE_JOBS = 3/4 of nproc (half
# in market hours), at most GATE_MAX_JOBS (10) and (free memory - GATE_MEM_RESERVE_MB 2048) / GATE_MB_PER_SLOT (750);
# no new job starts below GATE_MIN_FREE_MB (1024) free; at most 4 Playwright workers in market hours, 6 off-market; under a systemd scope MemoryHigh /
# MemoryMax (GATE_MEMORY_HIGH 5G / GATE_MEMORY_MAX 6G) when the cgroup has the memory controller (the log's first line
# says which); one extraction of the commit (web/ is a hard-link copy) and one shared Next build cache
# (/var/tmp/mm-next-cache); the page cache is dropped when it ends. Speed knobs (T-1253): GATE_JOBS, GATE_ORCH_SHARDS,
# GATE_TIMING_JOBS (4), GATE_TIMING_LANES (2; 1 = old serial lanes). Start order = longest chain first from the last
# gate's job seconds (~/.cache/marketmind-gate/job-secs.txt), free slots are backfilled; the "Sizing:" line and the
# per-suite table (secs, start, end, cpu, slots) show what a run used.
# T-1494: run-gate.sh (full suite; --impact is allowed, at low priority) and `precheck.sh client|all` refuse 08:15-15:45 IST on trading days themselves (exit 2,
# scripts/market_hours_guard.py, the same calendar rule as `mm gate`); no override (T-1773): a change goes live inside
# the session hold through the change-impact gate and `scripts/mm.ps1 deploy <sha>` (T-3802). Single test files are never refused.
# T-1521: the window is deploy/ops.conf FREEZE_START/FREEZE_END only (edit it there; every checker moves with it), and
# release-gate.sh asks the guard at its top, so the pre-push hook, the collaboration release and a direct call refuse too.
# G9 (24 Oct 2026): ONE hold rule (scripts/mm_policy.py day_window) for the gate, mm.ps1, Run-Docker, the volume and
# nightly scripts and the watchdog; FREEZE_START/END are schedule anchors (CM_CAS.open-60m, FO.close+5m) resolved per
# day: 08:15-15:45 on a regular day, Muhurat Sun 8 Nov 2026 13:20-15:50. Ask it:
# `python scripts/market_hours_guard.py --json [--now ISO | --day YYYY-MM-DD] [--start A --end B]` (PowerShell:
# deploy/docker/MarketHoursHold.ps1 Get-ChangeFreezeHold / Get-MarketHoursHold call it; no Python answering = held).
# T-1527: deploy/docker/run-docker.sh is only the gate's `context` command (its Linux deploy commands are deleted). MM_NOW=<ISO time> fixes the clock for a test.
# T-1561: fails CLOSED (a missing result, a [FAIL] line or a job that never reported fails it; "Jobs reported: N of N");
# work dir in /var/tmp/marketmind-gate-runs/run.* (never /tmp), one gate at a time (exit 3 when another runs).
# T-1704: step 0 = scripts/guards.sh on the commit (tests/guards.txt); a failing guard stops the gate before any suite,
# and the suites leave those files out (each test runs once). T-1709: the serial timing phase = the test files marked
# `pytestmark = pytest.mark.timing` (tests/ops/test_t1709_timing_marker.py flags an elapsed-time upper bound without it).
# T-1708: incremental: a suite that passed is skipped while its inputs (git tree ids: the whole tree for Python / ops /
# smoke, scripts/gate-cache.sh FRONT_INPUTS for the browser jobs), interpreters + packages, command and UTC day are the
# same ("Cache: on/off" line; stamps in ~/.cache/marketmind-gate/stamps). Off (everything runs) with GATE_NO_CACHE=1,
# when no full uncached gate passed in 7 days, or after a compose / Dockerfile / dependency-manifest change. Run
# GATE_NO_CACHE=1 weekly and before a compose or dependency change: GATE_NO_CACHE=1 bash scripts/run-gate.sh
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/run-gate.sh
```
- **How a page looks** is checked live in Chrome with the `mm-live-check` skill; no test takes or compares screenshots
  (owner 24 Oct 2026; `tests/ops/test_client_e2e_runner.py` fails on a `toHaveScreenshot` or `.screenshot(` in a gate suite).
- **Read the precheck's detailed log in the same script.** The `/tmp/precheck-logs.*` folder it prints is gone by the next
  `wsl.exe` command, so grep `client-e2e-logs/*.log` for `Error:` at the end of that same script.
- **Windows-native task worktree (23 Oct 2026):** WSL Git cannot read its Windows `.git` pointer. Run the existing
  read-only-object validation bridge from PowerShell: `wsl.exe -d Ubuntu-22.04 -u root -- env TMPDIR=/dev/shm PW_WORKERS=1 bash /mnt/c/Users/utkar/.codex/worktrees/web-live-query/MarketMind/scripts/collaboration-wsl-check.sh /mnt/d/MarketMind/.git/objects <full-commit-sha> precheck.sh client`.
  Substitute the current task worktree path and exact SHA. It runs `scripts/precheck.sh client` in a disposable Linux
  checkout of that commit. Do not export `GIT_DIR` / `GIT_WORK_TREE` into tests or rewrite the native pointer.
- **One client unit-test file (Vitest), without the 20-minute precheck:** in a script file, copy `core/web` to
  `/var/tmp/vt/core/web` without its Windows `node_modules` (`tar -C /mnt/d/MarketMind/core/web --exclude=./node_modules
  --exclude=./.next -cf - . | tar -C /var/tmp/vt/core/web -xf -`) and `core/config` beside it (`/var/tmp/vt/core/config`;
  the client imports `../../config/ui/*.json`: without it every chart file fails "Failed to load url"), then
  `PATH=/opt/node/bin:$PATH bash /mnt/d/MarketMind/scripts/collaboration-targeted.sh /var/tmp/vt/core/web tests/<file>.test.js` (it links node_modules that
  match the lock, known problem 21) and delete the copy. `tests/fact-homes.test.ts` (and any test that reads a Python
  file by its repository path) also reads `core/ideas/regime_vocab.py`, `core/ideas/desk_view_kpis.py`,
  `core/ideas/header_facts.py`, `core/trades/kite_check.py` and `core/trades/view_parts.py`: copy those files to the same
  paths under `/var/tmp/vt/core/` too (T-4080), or it fails with "no such file" in a plain copy.
- **T-1434 Backtest sample wording (verified 23 Oct; WSL, isolated Linux source copy, `core/web`):**
  `./node_modules/.bin/vitest run tests/t1403-page-screens.test.js --maxWorkers=2 --minWorkers=1`.
  The old `vitest run components/backtesting` filter selects no tests. For the mocked browser checks, from the
  Linux copy's repository root run `CI=1 PW_WORKERS=2 TMPDIR=/var/tmp nice -n 10 bash scripts/collaboration-targeted-playwright.sh "$PWD/core/web" tests/e2e/t1434-paper-sample-wording.spec.ts tests/e2e/t1394-backtest.spec.ts`.
  Ideas' shared logic is inside the web app (`core/web/lib/desk-logic`, T-1745); `core/web` and `core/config` are enough.
  The runner builds with dead backend ports and uses the browser test safety net; no live-service checks.
- **Ideas' page check (T-3266):** the ranked rows and a row opening its case are Vitest
  (`core/web/tests/t3266-desk-view.test.jsx`, SIMULATED Ideas view); the browser-only scroll of a row below the fold
  is `tests/e2e/t2086-page-scroll.spec.ts` (Playwright off until 5 Jan 2027, `deploy/ops.conf` PLAYWRIGHT_OFF_UNTIL).
- **Cleanup check (part of done, owner 18 Oct):** `bash scripts/cleanup-check.sh` (Git Bash or WSL) fails on untracked files,
  leftover `scripts/.tmp_*`, stale worktree records and merged local branches; `scripts/precheck.sh ops|all` runs it.
- The gate's verdict line is `RELEASE GATE PASSED for <sha>` or `RELEASE GATE FAILED ... — do not push`; `mm deploy` reads it (T-1488).
- The checkout has CRLF line endings: `test_t229` (LF endings) fails when run from `/mnt/d`, but passes inside the gate.
- **Secret scan of the git history (T-3734, read-only, offline):** `python scripts/secret_scan.py [repo]` (Git Bash or PowerShell, about 1 minute for the 11,900 commits) walks every added line of every commit on every branch for private-key blocks, cloud / code-host / chat tokens and a credential-named variable with a long literal; prints commit, file, kind and the first four characters masked, never a value. Exit 0 clean, 1 findings (revoke at the provider first; rewriting history is the owner's call), 2 git unreadable. 19 Nov 2026: one finding in the whole history, a redaction test's fake key block (listed in `KNOWN_FIXTURES`). Test: `pytest tests/ops/test_t3734_secret_scan.py`.

## Board (Git Bash or PowerShell, repository root)

```bash
python scripts/tasks.py add --owner Claude --title "..." --details "what, files, acceptance, test"
python scripts/tasks.py update T-123 --status "IN REVIEW; <sha> ..."
python -X utf8 scripts/tasks.py show T-123
python -X utf8 scripts/tasks.py list --owner Codex
python scripts/tasks.py export --check
python scripts/tasks.py update T-123 --check '{"kind":"http","path":"/api/ideas/status","json":"status","expect":"== ready"}'
python -X utf8 scripts/live_checks.py run [--record] [--any-time]
python -X utf8 scripts/live_check_pack.py run|dry-run|validate [--ticket T-123 ...]
python -X utf8 scripts/board_proposals.py propose [--day YYYY-MM-DD] [--since-days 3]
python -X utf8 scripts/board_proposals.py apply --confirm [T-123 ...]
python -X utf8 scripts/readiness_record.py [--day YYYY-MM-DD] [--offline]
```
- T-3743 DONE proposals: `board_proposals.py propose` reads the evidence files of `local-data/live-checks/` (the runner's
  `<day>.jsonl` and a hand sweep's `*-checks.jsonl`) and the board, and writes `local-data/live-checks/done-proposals.md`:
  READY (newest evidence PASS, IN REVIEW, commit in the live build), NOT LIVE, FAILED, OTHER. `apply --confirm` moves the
  READY tickets (or the named ones) to DONE with the evidence note through `tasks.py`; without `--confirm` it refuses.
  No network, never a ticket that is not READY. Test: `tests/ops/test_t3743_board_proposals.py`.
- T-3743 perf tickets: the watchdog's perf capture closes a `[perf]` ticket by itself after `PERF_AUTOCLOSE_SESSIONS` (5)
  session days in a row within budget, each with at least `PERF_AUTOCLOSE_MIN_PROBES` (3) probes inside the session
  (deploy/ops.conf; 0 sessions = off; "in session" is `shared.session`). Test: `tests/ops/test_t3743_perf_autoclose.py`.
- T-3754 readiness record: `readiness_record.py` reads the live app's reliability read (GET only) and the host's own
  records and writes `local-data/reviews/readiness-<day>.md` (the six gates: PASS only with evidence, an unread or
  unknown criterion keeps a gate PARTIAL) and one row a day in `readiness-history.jsonl` (days in a row without a FAIL).
  `--offline` reads no live app. Test: `tests/ops/test_t3754_readiness_record.py`.
- T-3743 live-check pack: after a deploy `live_check_pack.py run` reads the checks of `scripts/live_check_pack.yaml` (a
  route + JSON assertions, a `docker logs --since` pattern, a stored-file age) and prints one line per ticket in the board
  row's words (`T-3975 | PASS|FAIL|NEEDS-NEXT-SESSION | what, where, seen, HH:MM IST`) for the lead's `tasks.py update
  --status`. GET / docker logs / file stat only, never a write; `when: session` checks are NEEDS-NEXT-SESSION off-market
  (`shared.session` through `live_checks.phase_at`); `dry-run` lists the reads and makes none; exit 1 on a FAIL. Test:
  `tests/ops/test_t3743_live_check_pack.py`.
- T-2685 live checks: `--check '<json>'` (add/update; `none` removes) stores one validated check per ticket in the
  database and `docs/board.json` (not BOARD.md); kinds http / log / event, format in `scripts/live_checks.py`
  (`python scripts/live_checks.py validate '<json>'`). `live_checks.py run` GETs the live app read-only (one read at a
  time, skips while it is down), writes `local-data/live-checks/<IST day>.jsonl` + `latest.json` (FAILs listed for the
  lead); `--record` moves a PASS ticket that is IN REVIEW to DONE only when its commit is in the live build
  (`local-data/deploy-smoke/desired*.json`). It runs only 09:15-16:30 IST of a verified session day (`--any-time` to
  look now). The host watchdog starts `run --record` every 10 min in that window (deploy/ops.conf `LIVE_CHECKS_*`),
  never during the night rest. Test: `tests/ops/test_t2685_live_checks.py`.
- Commit `docs/board.json` and `docs/BOARD.md` with every change; never edit them by hand.
- Add a ticket before mentioning its ID in another row (a mention bumps the next ID; the next id also counts
  `docs/board-archive/2026-10.md`, the closed rows of early October).
- T-908: the database is `.collaboration/tasks.sqlite3` (git-ignored, rebuilt from `docs/board.json` whenever that
  file changed); `docs/board.json` is its lossless one-row-per-line dump and `docs/BOARD.md` its rendering, all three
  written in one transaction. A write refuses when `docs/BOARD.md` was edited by hand: adopt the edit with
  `python scripts/tasks.py import --force` then `export`, or drop it with `export --discard-hand-edits`. Resolve a git
  conflict in `docs/board.json`, then `export --discard-hand-edits`. Guard: `tests/ops/test_t908_board_from_db.py`.

## Deploy (PowerShell; only a SHA that passed the gate)

```powershell
# Deploy only through scripts\mm.ps1 (deploy / rollback): they check the evidence, run the post-deploy check and roll back.
# Any time (T-3802). Off-market: every changed service from new images, at the exact gated commit; in session: only the
# app services the change reaches (the printed line says which restart and which keep running)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <sha>
# Only some services (e.g. keep the jobs service running a backtest); comma or space separated
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <sha> ideas web
# market-data in session: only with the owner's written reason (a restart drops the live quote stream)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <sha> market-data -OwnerReason 'option chain OI frozen since 10:05'
# T-1487 / T-3802: in the session hold Run-Docker.ps1 refuses a whole-stack up/build/down and the collector, and restarts
# named app services only with a passed gate of the commit (or as a -ReuseImages rollback to a smoke-passed commit);
# -AllowInSession (owner emergency) needs -Reason '<why>', which deploy-log.tsv keeps.
# Stop production (keeps its data; start it again with a deploy). Only outside 08:15-15:45 IST on trading days
# T-4060: the night rest (scripts\mm.ps1 rest) is the only stop the host watchdog respects. On a session day, from
# MORNING_START until that day's night rest, the watchdog starts a stack stopped with this plain down again on its next
# run (within a minute: its morning start, "stack not up"; seen 17 Nov 19:30 IST). To keep it stopped: scripts\mm.ps1 rest
powershell -ExecutionPolicy Bypass -Command "& 'D:\MarketMind\deploy\docker\Run-Docker.ps1' -Action down"
# State of the stack
docker ps --format "{{.Names}} {{.Status}}"
# Morning go/no-go (T-1211; read-only: Docker health + the web origin 4000; exit 0 GO, 1 NO-GO; holidays skip; result in
# local-data\docker\orchestrator-state\morning-check, shown in Ideas pre-market checklist). Add --any-day on a holiday.
.\.venv-win\Scripts\python.exe scripts\go_no_go.py
# Schedule it Mon-Fri 08:30 IST (once per machine; -Remove unregisters)
powershell -ExecutionPolicy Bypass -File deploy\docker\Install-MorningCheck.ps1
# Late Kite login (owner 20 Nov 2026: "I will log in at 15:00; the system must download all the required details"): run it
# a minute or two AFTER the login of both accounts. Read-only (GET through the web origin 4000 and docker logs; no write, no
# Kite call of its own, no secret, never logs in or restarts): one line per item, PASS / WAIT (happens by itself, the line says
# when) / FAIL (the line says what to look at): both tokens, market-data's token, the collector's stream and tick counters,
# its re-warm after the late login, today's minute bars (NIFTY, RELIANCE) with the gap minutes, the ideas pass, the Trades sync,
# the jobs waiting for the login and capture_recover / session_backfill / backtest_fetch / live_reconcile (they run in the 16:00
# chain: the jobs loop starts nothing in the day hold 08:45-16:00), the readiness stages. Exit 0 no FAIL, 1 FAIL, 2 web down.
# Tests: pytest tests/ops/test_late_login_check.py
.\.venv-win\Scripts\python.exe scripts\late_login_check.py
# T-1151 / T-1915: live safety-settings check (GET only, through the web app's read proxy): every safety setting as the
# running services act on it vs its documented default, and the running commit. The Tracker answers
# for its own settings (/api/trades/settings-effective); freeze window and restart budget are read
# from this machine's deploy\ops.conf (host scripts read it). Exit 0 POLICY OK, 1 on any DIFFERS / UNVERIFIED row.
.\.venv-win\Scripts\python.exe scripts\settings_overview.py --verify-live --expect-sha <sha>
# T-1419: Docker Scout CVE scan of the local marketmind/*:prod images (read-only; local:// images, no registry lookup).
# Report: local-data\image-scan\<date>\ (summary.txt, summary.json, <service>.gitlab.json, <service>.txt) and one line per
# image (critical/high/medium/low) in local-data\image-scan\scans.jsonl. Skips market hours and a running gate (-Force runs
# anyway). Needs no Docker Hub login for local images on this PC; if Scout asks for one it prints LOGIN REQUIRED, exit 0.
# T-2345: Scout's trivy-* unpack folders go to the scan's own %TEMP%\mm-image-scan-<pid>, deleted at the end (also on a
# failed scan), with any trivy-* folder older than a day in %TEMP%. Stubbed test: deploy/docker/tests/Test-ImageScanTemp.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Scan-Images.ps1
# Schedule it weekly, Sunday 10:00 (once per machine; -WhatIf shows it, -Remove unregisters)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Install-ImageScan.ps1
# Retired scheduled tasks (owner 24 Oct 2026: "everything old should be removed"; their installers are deleted), once
# per machine: the WSL cache drop now runs in the watchdog's memory step every 30 min; the session latency log
# (local-data\latency, read by nothing) is replaced by the perf probe's apiReads in core/config/ui/perf-budget.json
Unregister-ScheduledTask -TaskName 'MarketMind WSL cache drop' -Confirm:$false -ErrorAction SilentlyContinue; Unregister-ScheduledTask -TaskName 'MarketMind session latency' -Confirm:$false -ErrorAction SilentlyContinue
```
- App: http://127.0.0.1:4000 (AI screens: its AI tab, `/ai`; the AI backend runs always on this PC, on demand elsewhere: `mm ai status`); the local copy: http://localhost:3000 (`mm dev up`). These two are the only environments (T-1575: `deploy/docker/environments.json`, [routes and environments](architecture/routes-and-environments.md)); the ports changed on 24 Oct 2026 (T-1603: live 4000, local 3000); old 3017 / 3100 / 8001 addresses are retired. After the first deploy on the new port, point Tailscale Serve at it once: `tailscale serve --bg http://127.0.0.1:4000`.
- A full deploy builds the AI image too; it starts it always on an ai-mode always host (T-1258), else only if AI is already running (T-1172, compose profile `ai`). After the up, `mm deploy|rollback` check that every service that rule covers (`Get-MmDeployServices`, `deploy/docker/DeployImages.ps1`; one service for a hotfix) runs and runs `marketmind/<service>:<sha8>` by image content (T-1550: the platform manifest that compose compares, `docker image inspect --platform linux/amd64`, not the per-build OCI index id, which changes on every rebuild of an unchanged image); otherwise NOT DEPLOYED and the rollback.
- T-2442: what runs is `local-data\deploy-smoke\desired.json` (per service), written only by `mm deploy|rollback`;
  `mm start` and the watchdog's morning start read it. `Run-Docker.ps1` run directly does not change it: deploy through
  `mm` or the next morning start puts the recorded commits back.
- Roll back = `scripts\mm.ps1 rollback [sha]` (T-1416): the commit-tagged images `marketmind/<service>:<sha8>` every
  production build also writes are retagged `:prod` and started without a build (a retag is under a second; the stack's
  start is health checks only); a missing tag rebuilds that SHA (`Run-Docker.ps1 -Action up -Ref <sha> -ReuseImages`).
  Never patch a live container.
- Builds (T-1418): every recipe installs its packages before it copies the source, so a code-only change reuses the package
  layer; pip and npm downloads stay in BuildKit cache mounts (`/root/.cache/pip`, `/root/.npm`; part of the build cache the
  daily cleanup trims to 4 GB, never in an image). Needs BuildKit (Docker Desktop and the gate's docker have buildx).
- Limits (T-1417): every container has `mem_limit` and `cpus` in `deploy/docker/compose.yaml`, about 2x its measured peak
  (source in the comment above each); `docker stats --no-stream` shows usage against them.
- Service names = container names = image names (T-1201, 21 Oct; not yet run on the live PC): `web`, `broker`, `ideas`,
  `trades`, `market-data`, `collector`, `jobs`, `ai` (T-1225: `ai-web` retired). The first full deploy after the rename removes the
  containers that still carry the old names (data folders unchanged); hotfixes are refused until it has run, and a
  rollback must target a commit from after the rename.

## Data volumes (T-946, owner 22 Oct 2026; PowerShell, repository root)

The live databases, quote tapes and caches are Docker named volumes `marketmind-prod-<key>` (the list:
`deploy/docker/data-volumes.json`); secrets and host-written files stay bind folders under `local-data\docker`.

```powershell
# 1. What the move would do (any time; stops nothing, copies nothing; report in local-data\volume-migration\<stamp>-dry-run).
#    Before the volume commit exists add -UseWorkingTreeTool (dry run only)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Migrate-ToVolumes.ps1 -DryRun
# 2. The move (refused 08:15-15:45 IST on trading days; refused when a volume already holds data). Stops the stack
#    (docker stop), copies each folder with the committed volume_copy.py of -Ref, verifies integrity + row counts,
#    writes local-data\volume-migration\<stamp>\report.txt. Starts nothing. Exit 0 = all VERIFIED.
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Migrate-ToVolumes.ps1 -Ref <volume sha>
# 3. Start on the volumes: deploy the gated volume commit (Run-Docker refuses while a volume is empty and its D: folder has data)
powershell -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <volume sha>
# Re-copy one volume from D: (replaces that volume's content; stack stopped by the script)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Migrate-ToVolumes.ps1 -Ref <volume sha> -Only tracker-state -ForceRecopy
# The two scheduled copies (once per machine; -Remove unregisters): hourly in-session safety copy, after-close copy to D:
# (once a day at 16:10, newest 1 day; owner 24 Oct, 1 day from 6 Nov). Run it again after a change of data-volumes.json times_ist: it
# replaces the task's triggers (24 Oct: drops the old 20:30 run)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Install-VolumeCopies.ps1
# T-1257 one-time copy of the server's stored headlines into ai (after the server+ai images of this release are deployed;
# outside market hours; from PowerShell through cmd /c - a PowerShell 5.1 pipe re-encodes the stream). Idempotent; never deletes the source.
#   cmd /c "docker exec marketmind-prod-broker python -m src.services.news_history_export | docker exec -i marketmind-prod-ai ai-router news archive-import -"
#   cmd /c "docker exec marketmind-prod-broker python -m src.services.news_history_export | docker exec -i marketmind-prod-ai ai-router news archive-import --verify-only -"
# Keep the verify JSON (per-date counts, both hashes, parity) as the owner's evidence before the server collector and news.db are retired.
# The external-disk copy: the newest verified backup (nightly snapshot with DRILL_OK, or after-close copy) to another
# drive, SHA-256 checked there, newest 2 kept (-Keep). Stops nothing. Exit 2 = drive not attached. Double-click
# Backup-MarketMind-Data.cmd does the same. -Verify <folder> re-checks a copy
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Copy-BackupToDrive.ps1 -Target E:\MarketMind-Backups
# T-3026: give freed space in the Docker and WSL disk files back to D: (nothing inside them is deleted). PowerShell as administrator, stack at rest; refuses otherwise (also under a deploy or the snapshot, near the snapshot or the trading morning). -DryRun runs every check and names the disk plan. Start again: scripts\mm.ps1 start
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Compact-Disks.ps1
# Run one by hand (-Force: outside its window). Results: local-data\volume-backup\copies.jsonl (+ watchdog incidents on failure)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Volume-Copy.ps1 -Mode safety -Force
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Volume-Copy.ps1 -Mode after-close
# 16 Nov 2026: after a copy was repaired by hand, write the day's state again from the markers on D: and E: (new rows only)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Volume-Copy.ps1 -Mode after-close -Recheck -Day 2026-11-16
# The restore drill of the newest copy of each kind on the external drive, by hand (off-market; receipt E:\MarketMind-Backups\restore-drill.json)
$env:PYTHONPATH = 'core'; .\.venv-win\Scripts\python.exe -m data_backup.snapshot external-drill --target E:\MarketMind-Backups --scratch-root E:\MarketMind-restore --force
# What is in the volumes / the safety copies
docker volume ls --filter name=marketmind-prod-
docker run --rm -v marketmind-prod-safety:/s:ro marketmind/ideas:prod ls -la /s
# T-1516 what each store holds, days, size, growth, retention, the copies, disk left: System > Storage
# (GET /api/ideas/operations/storage). The watchdog writes local-data\docker\watchdog\storage.json every run and measures the
# volumes (read-only container, core/data_backup/storage_survey.py) every 6 h outside 08:15-15:45 IST; the store list and
# the urgency limits are core/config/storage_stores.json. Measure now: delete "survey_attempt_at" from that file, then
python deploy\docker\watchdog.py
# T-1661 dev perf probe (watchdog-scheduled every 30 min while deploy\ops.conf PERF_CAPTURE_ENABLED=1; docs/OPERATIONS.md
# "Dev perf probe"). Run one by hand (read-only; writes local-data\perf-probe\<stamp>.json + latest.json):
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/perf-probe.sh
# Its slowness tickets ("[perf] ..." rows, owner Claude) are written by the watchdog with scripts/tasks.py on the checkout and
# LEFT UNCOMMITTED: the lead commits docs/board.json + docs/BOARD.md with the next board change. Tests (no live stack):
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops/test_t1661_perf_capture.py'
# (T-2290: the tests, the probe and the smoke take node_modules from nm_for, the cached `npm ci` of core/web's lock)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && PATH=/opt/node/bin:$PATH node --test tests/e2e/perf-probe.test.cjs tests/e2e/post-deploy-smoke.test.cjs'
# T-1551 tick spool keep rule (daily clean_spool in collector, its record on System > Storage)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider -k tick_spool_retention collector/tests ideas/tests/test_t1551_storage_cleanup.py ../tests/ops/test_t1551_tick_spool_retention_survey.py'
# Window tests (fixed clock, no Docker)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-VolumeMigrationHold.ps1
```
- **Rollback to the D: folders** (after the migration, before or after the deploy). `Run-Docker.ps1` always uses the
  WORKING TREE's `deploy/docker/compose.yaml` (only the images come from `-Ref`), so deploying an older SHA alone keeps
  the volumes. Put the pre-volume deploy files back, then deploy the last good SHA:
  `git checkout <pre-volume sha> -- deploy/docker/compose.yaml deploy/docker/Run-Docker.ps1 deploy/docker/run-docker.sh`
  and `scripts\mm.ps1 deploy <pre-volume sha>` (outside 08:15-15:45 IST); afterwards commit the revert
  (`git revert <volume commit>`) so the working tree and develop agree. The stack is then on the D: folders exactly as
  the migration found them (it never writes them); anything written to the volumes since is NOT in them (the volumes are
  kept, never deleted: copy back with the restore line below if needed). If the migration itself failed (exit 1),
  nothing was deployed: `docker start` the stopped containers (or deploy the current SHA) with the old compose file.
- A failed post-deploy smoke after the volume deploy makes `mm.ps1` redeploy the last good SHA with the CURRENT
  (volume) compose file: the data stays on the volumes, nothing is lost.
- **Restore one volume from a copy** (stack stopped: `Run-Docker.ps1 -Action down`, outside 08:15-15:45 IST), from the
  safety volume (`<stamp>` = `YYYYMMDD-HHMM`, newest 3 kept) or from the after-close copy on D: (`local-data\volume-backup\<date>\<key>\data`):
  `docker run --rm --network none --user 0 -v marketmind-prod-safety:/s:ro -v marketmind-prod-<key>:/v marketmind/ideas:prod sh -c "cp -a /s/<stamp>/<key>/. /v/ && chown -R 10001:10001 /v"`
  or `docker run --rm --network none --user 0 -v "D:/MarketMind/local-data/volume-backup/<date>/<key>/data:/b:ro" -v marketmind-prod-<key>:/v marketmind/ideas:prod sh -c "cp -a /b/. /v/ && chown -R 10001:10001 /v"`,
  then `python -m data_backup.snapshot verify --backup <the copy>` for the D: copy, then deploy. A safety copy holds the
  databases and today's tapes only (not the backtest cache or older bars); copy it over the volume, never into an empty
  one. Restoring the whole data root from the nightly snapshot works the same way per folder (`local-data\snapshots\<stamp>\data\<host folder>`).

## Tracker record repairs (trades container, PowerShell; outside 08:15-15:45 IST)

The live Tracker DB is the `tracker-state` volume (T-946): a repair runs INSIDE the trades container against it, never
against a `local-data\docker` copy (stale since the volume move). A delivery (CNC) sale from holdings stored as a short
(T-2389, JPL 29 Oct) is converted by the Tracker itself at its next account read while Kite still lists the holding;
when it cannot (the sold shares settled out of Holdings), the record says `holdings_sale_repair: NOT_REPAIRABLE` and
this manual fallback takes the owner's holding average. Dry run first (reads the DB read-only, the fills from the
server's journal; writes the 0600 plan under `/var/lib/core/tracker/repairs`), then apply (SQLite backup in the same
folder first, one transaction, re-read and verified; a second apply changes nothing):

```powershell
docker exec marketmind-prod-trades python -m trades.holdings_sale_repair --record <id> --holding-average <price>
docker exec marketmind-prod-trades python -m trades.holdings_sale_repair --apply --plan /var/lib/core/tracker/repairs/<plan>.json
```

T-2980 (the 4 Nov NIFTY 24500 CE stored carried, T-2810; the 4 Nov NIFTY 23450 CE trailing stop stored 594.30 for 593.35,
T-2793): the same dry run / apply pattern; the dry run lists each record's change, the records the Tracker already
corrected itself, and the events that keep 594.30 as history (never rewritten). Test: `core/trades/tests/test_t2980_one_off_repairs.py`

`--apply` is refused in the change freeze (`shared.session.live_data_write_refusal`); the trades container holds no
freeze setting, so the command passes `deploy/ops.conf` FREEZE_START / FREEZE_END (unknown = the whole trading day held).
`--plan latest` takes the newest dry-run plan in `--out`.

```powershell
# off-market only; 1. dry run (read-only, writes the plan), read its lines; 2. apply that plan
$fz = @{}; Get-Content D:\MarketMind\deploy\ops.conf | ForEach-Object { if ($_ -match '^(FREEZE_START|FREEZE_END)=(.+)$') { $fz[$Matches[1]] = $Matches[2].Trim() } }
docker exec marketmind-prod-trades python -m trades.repair_t2980 --db /var/lib/core/tracker/tracker.sqlite3 --out /var/lib/core/tracker/repairs
docker exec -e "MM_FREEZE_START=$($fz.FREEZE_START)" -e "MM_FREEZE_END=$($fz.FREEZE_END)" marketmind-prod-trades python -m trades.repair_t2980 --db /var/lib/core/tracker/tracker.sqlite3 --out /var/lib/core/tracker/repairs --apply --plan latest
```

T-3739 (a carried leg stored before 19 Nov 2026 kept only the money of its earlier-session part exits: their fills were
dropped from the record and, before 17 Nov, their charges never counted, so the closed leg showed "booked earlier" with
no fills behind it): `trades.repair_carried_fills` rebuilds `carry_in.fills_before` and `carry_in.charges_before` from
the server's stored fills with the fix's own functions, the same dry run / apply pattern and freeze refusal as above
(`--db`/`--out` default to `TRACKER_DB_PATH` and its `repairs` folder; a second run changes nothing); the dry run prints
each leg before / after (charges, net, how many fills it lists and what they add up to against its gross), or why it is
left alone. It needs the new trades code deployed first. Test: `core/trades/tests/test_t3739_repair_carried_fills.py`

```powershell
# off-market only, after the close; same $fz as above
docker exec marketmind-prod-trades python -m trades.repair_carried_fills
docker exec -e "MIA_FREEZE_START=$($fz.FREEZE_START)" -e "MIA_FREEZE_END=$($fz.FREEZE_END)" marketmind-prod-trades python -m trades.repair_carried_fills --apply --plan latest
```

T-4015 / T-3930 (an index option that expired with no exit fill was stored "Net not known", closed the next morning at
its last price): `trades.repair_expiry_settlement` books those stored legs at their settlement with the fix's own
functions (the index's official close of the expiry day from market-data's recorded day bar, no Kite call; closed at the
end of the contract's trading on its expiry day; entry charges an estimate, labelled, because a stored leg kept no
fills). Same dry run / apply pattern, freeze refusal and backup; a leg whose close or part exits are not known is listed
with the reason and left alone. It needs the new trades code deployed first and market-data up.
Test: `core/trades/tests/test_t4015_expiry_settlement_booked.py`

```powershell
# off-market only, after the close; same $fz as above
docker exec marketmind-prod-trades python -m trades.repair_expiry_settlement
docker exec -e "MIA_FREEZE_START=$($fz.FREEZE_START)" -e "MIA_FREEZE_END=$($fz.FREEZE_END)" marketmind-prod-trades python -m trades.repair_expiry_settlement --apply --plan latest
```

T-4203 (live 19 Nov: one close stored as four closed records; after a same-day re-entry the old build's wrong book day
renumbered the re-entry's open record leg 1 and it was closed with the carried leg's entry, exit and fills):
`trades.repair_duplicate_closes` marks each such copy SUPERSEDED (kept, with a pointer to the record that holds the real
leg and its previous values; never deleted, never counted). A copy is a closed record entered AFTER the time it says it
closed, equal in contract, side, quantity, entry, exit and exit time to another closed record, whose own entry time is
that of one more closed record (the re-entry's real leg); anything else is listed and left alone. Same dry run / apply
pattern, freeze refusal and backup as above. It needs the new trades code deployed first (so no new copy is stored).
Test: `core/trades/tests/test_t4203_one_close_one_record.py`

```powershell
# off-market only, after the close; same $fz as above
docker exec marketmind-prod-trades python -m trades.repair_duplicate_closes
docker exec -e "MIA_FREEZE_START=$($fz.FREEZE_START)" -e "MIA_FREEZE_END=$($fz.FREEZE_END)" marketmind-prod-trades python -m trades.repair_duplicate_closes --apply --plan latest
```

T-3370 (a): modelled charges vs Kite's charges calculation on the owner's real fills, over every day recorded (the trades
service appends each charges check it reads to `kite-charges-checks.sqlite3` beside the tracker database, or
`KITE_CHARGES_LOG_DB`; append-only). Read only. Test: `core/trades/tests/test_t3370_kite_charges_log.py`

```powershell
docker exec marketmind-prod-trades python -m trades.kite_charges_log [--since YYYY-MM-DD] [--json]
```

## Release (owner merges)

1. Commit by explicit path. `git push origin develop` from **PowerShell** (runs the syntax-only dev gate).
2. Full gate passed on that SHA -> deploy it (above) -> live check.
3. The owner opens and merges the develop -> main pull request on GitHub (`gh` is not signed in on this PC).
4. After the merge: `git fetch origin; git merge --ff-only origin/main; git push origin develop` keeps develop level with main.

## After-close chain (T-2063; jobs container)

```powershell
# the chain's summary for a session, printed, nothing written (read-only)
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m jobs.chain --session <YYYY-MM-DD> --print"
# the chain in its order (night-hold = the heavy jobs; after day_bars_final = waits for the day candles, ~16:05)
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m jobs.cli list"
```
```powershell
# targeted tests: chain order, a failure continues, the kept-later wait, no chain on a non-trading day, Muhurat, summary
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider jobs/tests/test_t2063_after_close_chain.py jobs/tests/test_t978_night_schedule.py'
# the night rest and the morning start (fake host)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops/test_t2063_rest_and_morning_start.py tests/ops/test_t2442_desired_stack.py'
# T-2442: the desired-stack record, the deploy lock and the image pre-flight (stubbed; Windows PowerShell)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-DesiredStack.ps1
```

### WSL VM size by the part of the day (T-3804)

Automatic on a machine that opts in: session size (`deploy/ops.conf` WSL_VM_SESSION_*, 12 GB / 12 CPUs) from the
morning start to the end of the session window of a session day, night size (WSL_VM_NIGHT_*, 22 GB / 16 CPUs)
otherwise. Only with the whole stack at rest: `mm start` switches before it starts the stack, `mm rest` after it stopped
it (before the nightly suite); nothing else ever stops a container for it. Refused (a plain `vm_size` row in
`local-data\docker\watchdog\rest-log.jsonl`, tried again at the next start or rest) inside the session window or within
WSL_VM_SWITCH_MINUTES of it, under a deploy, the nightly snapshot, an external copy or a compact, with a container or a
WSL test / study running. A failed switch or the wrong size inside the session window is one incident row.

Turn it on (the owner's PC, once, by the lead), then restart the watchdog task so it sees the variable:
`[Environment]::SetEnvironmentVariable('MM_WSL_VM_SWITCH', '1', 'User'); Stop-ScheduledTask 'MarketMind Docker watchdog';
Start-ScheduledTask 'MarketMind Docker watchdog'` (check the task name with `Get-ScheduledTask *MarketMind*`). Any other
machine leaves it unset (off); turn it off again with the same command and `$null`.

A stack that is already up before a session morning (a night release started it) is sized too (19 Nov 2026): a deploy
that starts the resting stack after 06:00 sets the session size first, and at 07:45 the watchdog runs
`scripts\mm.ps1 vm-align` (stop the stack, session size, start it again; refused while a deploy, a rebuild, a job or
a test run is going, and at any other time). Details: docs/OPERATIONS.md "WSL VM size by the part of the day".

```powershell
# by hand, off-market, with the stack at rest (mm rest first): the same function; it never stops a container
scripts\mm.ps1 vm-size
# by hand on a session morning between 06:00 and 07:50 IST, the stack up on the night size: stop, session size, start
scripts\mm.ps1 vm-align
# what the VM has now (MemTotal bytes, CPUs) and what .wslconfig says
docker info --format "{{.MemTotal}} {{.NCPU}}"; Get-Content $env:USERPROFILE\.wslconfig
# targeted tests (fake host, temp .wslconfig, fixed clock), then the budget and the heavy profile
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops/test_t3804_wsl_vm_size.py tests/ops/test_memory_budget.py tests/ops/test_jobs_dynamic_profile.py'
```

## Backtest (jobs container; never during market hours)

```powershell
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m jobs.cli run --job backtest_run --force-session <YYYY-MM-DD>"
```
- Regime report (T-2246, read-only on the cache; after a finished run): `python -m backtest.core.regime_report`
  in the jobs container (`--regime-source daily` = the rows' own daily trend, fast; `--since <YYYY-MM-DD>` = a fresh
  holdout; `--format json`). Before the jobs image carries the module, pipe it in (PowerShell, nothing is copied):
  `Get-Content -Raw core\backtest\core\regime_report.py | docker exec -i marketmind-prod-jobs sh -c "cd /opt/core && python - --out /tmp/t2246" > regime_report.md`
- About 20 minutes with 3 workers. Editing the ideas / strategies / costs / validation / risk / backtest config,
  `core/config/paper_ledger.yaml` (T-2735: the backtest's slippage) or `core/backtest/core/gate_store.py` makes the
  results stale until this rebuild.
- T-2735 / T-2647 option pricing benchmark (modelled vs recorded Kite premiums: every recorded contract by moneyness,
  days to expiry and index/stock, the REAL_OPTION trades' return error, and whether the model flips a family's
  after-cost sign; read-only on the cache, 34 min on the 5 Nov cache):
  `python -m backtest.tools.iv_benchmark --trades <trades.jsonl> --root <data root> --out <file.json> [--text <file.txt> --header <method.txt>]`.
  T-2998 premium model study (skew / days-to-expiry IV candidates fitted on sessions up to a fixed date, scored on the
  later ones; same tool, adds `--study-fit-end YYYY-MM-DD`). Tests: `backtest/tests/test_t2998_premium_model_study.py`.
  Premium PATH candidates (sticky strike / moneyness, spot beta, intraday IV drift, previous session's ATM IV): add
  `--study-set path`. Tests: `backtest/tests/test_t2998_premium_path_study.py`.
  T-2736 pre-registered study (development folds; `--holdout` scores the holdout ONCE per pre-registration):
  `python -m backtest.tools.preregistered_study --prereg backtest/studies/t2736_preregistration.json --trades NAME=FILE ... --out <dir>`.
  Off-market only; for a run against the live cache use a throwaway container with the replay-data volume mounted `:ro`.
  T-3021 44 EMA and paper-trial families (`backtest/studies/t3021_*_preregistration.json`; rows from the normal rebuild's
  trades file, after 15:45 only; the same command with `--holdout` once per file; never a second time):
  `python -m backtest.tools.preregistered_study --prereg backtest/studies/t3021_44ema_backtest_preregistration.json --trades live_rule=<trades.jsonl> --out <dir>`,
  `... --prereg backtest/studies/t3021_paper_trials_backtest_preregistration.json --trades own_rule=<trades.jsonl> --out <dir>`.
  Tests: `backtest/tests/test_t3021_new_families.py`, `ideas/tests/test_t3021_ema44_paper.py`.
  T-3103 alert filter lab (any setup against the recorded ideas; read-only over an after-close copy; off-market, about 10 min with `--grid`):
  `python -m backtest.tools.alert_filter_lab --data <local-data/volume-backup/DATE> --from 2026-10-15 --to 2026-11-06 [--config setup.json] [--report-day DATE] [--grid] --out r.json --txt r.txt`.
  The same on screen: Research > Test a setup, a job in the jobs service (`backtest.setup_runs`), off-market only.
  T-3165 the owner's index rule on closed day and week trends (Windows `.venv-win` python, `PYTHONPATH=core`, from `core/`; read-only on a copy, no holdout; about 10 min, one process): `python -m backtest.tools.owner_method_study --data <copy> --work <dir> --index-rule --existing <owner-method-test.json> --out j --txt t [--record] [--shuffles 200]`.
  T-3146 tuning the named setups for a stable region (Windows `.venv-win` python, `PYTHONPATH=core`, from `core/`; read-only on a copy, no holdout; rows about 15 min on 4 processes, each tuning minutes): `python -m backtest.tools.setup_tuning --rows --data <copy> --work <dir> --shard k/n`, `--tune N --work <dir>`, `--watchlists`, `--cost-check`, `--report --work <dir> --out j --txt t [--summary s] [--record]`; `--layer-a --data <copy>` (recorded premiums) needs pyarrow: WSL. T-3121's `setup_search --friction config/friction_table.json` now reads the measured table. T-3237 day-level luck test (does the day choice beat random sessions; one symbol a setup; seconds to a few minutes, one process): `--day-table N --data <copy> --work <dir>` (every candle's outcome), then `--day-luck N --work <dir> [--maps 2000 --shifts 500 --nested-maps 200 --nested-shifts 100]` (needs `tuned_N.json`). Tests: `backtest/tests/test_t3146_setup_tuning.py`.
  Tests: `backtest/tests/test_t3103_alert_filter.py`, `backtest/tests/test_t3103_setup_test.py`, `backtest/tests/test_t3125_named_setups.py`, `backtest/tests/test_t3129_idea_chart.py`; web `tests/t3103-setup-test.test.jsx`, `tests/t3125-named-setups.test.jsx` ("One client unit-test file" bullet).
  Named setups (T-3125): the one list is `core/config/my_strategies.yaml`; to refresh a card's figures and tuning notes, edit `core/backtest/setup_cards.json` (by id, read as saved, no recompute). Tries of a setup: `tries.jsonl` in the jobs run folder volume, per setup (T-3123).
  T-2737 owner-pattern study (pre-registration `backtest/studies/t2737_owner_pattern_preregistration.json`; ~1 min,
  one process, on the nightly volume copy as `MM_BACKTEST_DATA_DIR` with the Windows `.venv-win` python,
  `PYTHONPATH=core`): `python -m backtest.tools.owner_pattern_study --out <dir>` (development);
  `--holdout <dir>/owner_pattern_report.json` scores the holdout ONCE for the SUPPORTED variants (marker
  `holdout_spent_<digest>.json`); `--register <YYYY-MM-DD>` registers the trials. Off-market only.
  T-2954 variant search (pre-registration `backtest/studies/t2954_variant_search_preregistration.json`, 100 trials on
  ORB(60) / PDH / the re-sampled STAGED index signals; same setup as T-2737, ~7 min a step, one process at idle
  priority): `python -m backtest.tools.variant_search_study --register <YYYY-MM-DD>`, then `--out <dir>` (development),
  then `--out <dir> --holdout` (every trial's holdout ONCE; refused without the development report or when spent),
  then `--out <dir> --final` (the ranked table, reads no data). `--trades` = the nightly backtest trades file the staged
  signals come from (default: the 4 Nov volume copy). Tests: `backtest/tests/test_t2954_variant_search_study.py`.
- T-2645 coverage report (per symbol x store x interval: first/last bar, sessions vs the shared.session calendar, gap
  ranges, duplicate / invalid bars, short sessions, split/bonus adjustment check, provenance; read-only, no Kite):
  `python -m backtest.tools.coverage_report --root <data root> --out <dir> --day <YYYY-MM-DD>` (writes
  `<day>-backtest-coverage.txt` + `.json`; about 40 minutes for the whole cache; off-market only). The nightly volume
  copy `local-data/volume-backup/<day>/replay-data/data` is a safe `--root` (Windows `.venv-win` python, `PYTHONPATH=core`).
  T-2799: the merged rows are what the replay reads after the one candle check (`data_quality.split_valid`) and the
  series-start cut (`data.listing_start`); their `dropped` / `pre-list` columns count what the read path removed.
  T-2799 / T-2800 tests: `backtest/tests/test_t2799_night_cache_validity.py backtest/tests/test_t2800_past_special_sessions.py`
  (core, WSL, as the Tests section).
- T-2770 strategy matrix by timeframe (the research loop's matrix part once, every slice, live families included;
  writes `<out>/<timeframe>/strategy_matrix_card.json` + `matrix_night.json`, registers nothing):
  `python -m ideas.research_loop matrix --session <YYYY-MM-DD> --out <dir> [--max-minutes 600]`. In a throwaway jobs
  container COPY the checkout into the container first (`cp -r /repo/core /repo/deploy /repo/scripts /tmp/repo/`, then
  `cd /tmp/repo/core`): run straight from a Windows bind mount it is ~10x slower (9p reads), and without `scripts/`
  the change freeze reads as held all day (every slice STOPPED_FREEZE). Nightly it is the `research_loop` job's
  `--matrix-minutes` step.
- Owner-only approval commands (T-1152 / T-1263; never run by a job or an agent), in the jobs container
  (`cd /opt/core && python -m ...`): `backtest.core.certify approve FAMILY SIDE --ref REFERENCE` binds the approval
  to one evidence manifest (code, settings, dataset, cost model; a later change HOLDs it as MANIFEST_MISMATCH);
  `backtest.core.approvals withdraw|suspend|resume FAMILY SIDE --reason "why"`,
  `backtest.core.approvals rollback FAMILY SIDE --to <earlier manifest digest> --reason "why"`,
  `backtest.core.approvals show FAMILY SIDE` (read-only).
  T-2873: the same approve / withdraw (resume after a withdraw or suspend) is the owner's Go live button on Backtest
  > My strategies > Rules and strategies, one per backtest side (POST `/api/ideas/backtest/go-live/<FAMILY>/<SIDE>`
  `{"action": "APPROVE"|"WITHDRAW", "confirm": true}`, owner only; refused unless CERTIFIED for the rules in force).
  Every press, refused ones too, is a row of the gate store's append-only `go_live_presses` (who, when, family,
  certificate id, action, outcome); a new approval's reference is that row. Owner-only read:
  `GET /api/ideas/backtest/go-live/presses`.

## Budget report (T-491: evening p95 per service vs core/config/ui/perf-budget.json apiP95Ms, read-only, no Kite call)

```powershell
# The evening job (batches.yaml budget_report, 16:45); re-run one session. Report (T-1640, the jobs volume): /var/lib/core/jobs/budget_reports/budget-<date>.json in marketmind-prod-jobs
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m jobs.cli run --job budget_report --force-session <YYYY-MM-DD>"
# Tests (WSL)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t491_budget_report.py'
```

## Tomorrow's watchlist (T-2771: RESEARCH list for the next session from the stored closes, read-only inputs, no Kite call)

```powershell
# Nothing to run after a normal session: the chain builds the list and the jobs loop rebuilds it from the corrected closes each morning (`morning`, T-3190).
# One-off right after a deploy (no list yet for the next session): build it from the newest stored close (e.g. Wed 4 Nov
# -> the list for Thu 5 Nov). Idempotent: an existing list is kept; --force rebuilds; --session YYYY-MM-DD picks the close
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m ideas.tomorrow_watchlist build"
# What the premarket plan will serve (Morning brief, Ideas before 09:15, Home); the GIFT NIFTY gap is added at read time
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m ideas.tomorrow_watchlist show"
# The after-close job (batches.yaml tomorrow_watchlist, after outcome_records): fired record of that session's list + the next list
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m jobs.cli run --job tomorrow_watchlist --force-session <YYYY-MM-DD>"
# The evening stream list (batches.yaml evening_stream_list): tomorrow's stream stocks for the collector, with why each is on it
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m jobs.cli run --job evening_stream_list --force-session <YYYY-MM-DD>"
# T-3183 the test of removing stretched picks on rebuilt past lists (the list now keeps and flags them) (RESEARCH, development sessions only, about 10 s; off-market). Its 30 tries are in backtest/research_trials.jsonl; `register` adds a changed study's tries
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && PYTHONPATH=. /opt/marketmind/mia/.venv/bin/python -m backtest.tools.tomorrow_watchlist_stretch_study run --data /mnt/d/MarketMind/local-data/volume-backup/<date>/replay-data/data/backtest/day --out /dev/shm/stretch.json --workers 6'
# T-3215 the test of one side per pick and weighing the market's side on rebuilt past lists (RESEARCH, development sessions only, about a minute from a Linux copy of core, known problem 22; off-market). Its 14 tries are in backtest/research_trials.jsonl
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /var/tmp/<own copy>/core && PYTHONPATH=. /opt/marketmind/mia/.venv/bin/python -m backtest.tools.tomorrow_watchlist_side_study run --data /mnt/d/MarketMind/local-data/volume-backup/<date>/replay-data/data/backtest/day --out /dev/shm/side.json --workers 8'
# Tests (WSL; Vitest of the card: "One client unit-test file" bullet, tests/t2771-tomorrow-watchlist.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t2771_tomorrow_watchlist.py'
```

## Jobs-owned volume (T-1640: jobs writes only jobs-state; ideas and market-data read it read-only)

```powershell
# What the one-time copy at the first jobs start did (sources, sizes, verified); it never deletes the old files
docker exec marketmind-prod-jobs sh -c "cat /var/lib/core/jobs/moved-T-1640.json"
# T-3004: the scheduler view the ideas batch reads use (jobs loop writes it every tick; missing / other config = "could not be read")
docker exec marketmind-prod-jobs sh -c "head -c 600 /var/lib/core/jobs/batch_scheduler/scheduler-view.json"
# Run the same copy by hand (idempotent: copies only what is missing, never overwrites, exit 1 = a copy failed)
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m jobs.store_move"
# Tests (WSL)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider jobs/tests/test_t1640_store_move.py ../tests/ops/test_t1640_jobs_state_volume.py ../tests/ops/architecture/test_store_mounts.py'
```

## Alert review (T-1343: nightly flaw tags, read-only inputs, no Kite call)

```powershell
# The nightly job (batches.yaml alert_review, 16:45 after paper_ledger); re-run one session
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m jobs.cli run --job alert_review --force-session <YYYY-MM-DD>"
# Tests (WSL)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests -k alert_review'
```
- CLI: `python -m ideas.alert_review --session YYYY-MM-DD [--db D] [--ledger L] [--minute-dir M] [--tapes ROOT ...]
  [--tracker-url U | --no-tracker | --trades-file F] [--from-outcomes] [--allow-missing-bars] [--json OUT]`. DEFERRED
  (not a failure) while the session's paper-ledger run or archived 1-minute bars are missing. A live check runs it on
  read-only copies (sqlite3 backup API) in `/dev/shm`, never on the live files.
- Read: `GET /api/ideas/alert-review/board?weeks=1` (Ideas Review > "Alert flaws & tuning").

## Test a day (T-1383 sandbox: the live idea lanes over one recorded session, SIMULATED, no Kite / network / orders)

T-3101: the after-close chain's job `test_day_run` runs each trading day by itself (`python -m backtest.sandbox.day_runs
daily --session <YYYY-MM-DD>`, about 27 min a day; plus one recent recorded day with no run); it fails the job with its
reason on a failed or refused day. Tests: `backtest/tests/test_t3101_test_day_daily.py`.

T-3112 / T-3124: the next chain job `run_retention` (`python -m backtest.sandbox.run_retention night`) keeps the newest 5
listed Test a day runs whole, the other listed days with their report only, and the newest 30 Test a setup runs; an
older run is packed into the archive outbox (`test-day=<run>` / `setup-run=<run>`), Mirror-Archive.ps1 copies and
verifies it on E:, and only the next night, behind that receipt, are its files removed (status.json / request.json /
archived.json stay). Tests: `backtest/tests/test_t3112_run_retention.py`, `deploy\docker\tests\Test-MirrorArchive.ps1`.

```powershell
# 8 Nov 2026: pass --memory-budget-mb 2048 (the nightly job's value); the default 1200 aborts a full day at 09:15 (ABORTED_MEMORY_BUDGET).
# T-3266 options lane acceptance (8 Nov 2026): replay recorded days through the options lane alone and judge each day
# (expected triggers from the recorded tape vs alerts that reached Ideas, refused by which of the 4 checks, no tape,
# judged on 1-minute bars fetched after the session, seen late, delay). Two days at a time, ~2.5 min a pair; --judge-only
# re-judges existing run folders. Inputs: read-only copies of the data root, the decisions store and the paper ledger.
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/var/tmp /opt/marketmind/mia/.venv/bin/python -m backtest.sandbox.lane_check --days 2026-11-06,2026-11-08 --data-dir /var/tmp/replay-src/data --orchestrator-db /var/tmp/replay-src/orchestrator/orchestrator.sqlite3 --watchlist-ledger /var/tmp/replay-src/jobs/orchestrator-paper-ledger.sqlite3 --memory-budget-mb 2048 --out /var/tmp/lane-check'
# Review C (17 Nov 2026): one replayed day against what the live lane did (read-only on both): per live alert MATCHED (same
# contract, within one close) / DIFFERENT / LIVE ONLY with the replay's reason, and every REPLAY ONLY alert with the live
# lane's reason; writes local-data/live-checks/<day>-replay-vs-live.md (+ .json). Tests: backtest/tests/test_review_c_replay_vs_live.py
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/var/tmp /opt/marketmind/mia/.venv/bin/python -m backtest.sandbox.replay_vs_live --session 2026-11-16 --run /var/tmp/lane-check/<run folder of that day> --db /var/tmp/replay-src/orchestrator/orchestrator.sqlite3'
# One recorded day from its after-close volume backup (default --source local-data/volume-backup/<date>); refused
# 08:15-15:45 IST on trading days (CPU-heavy, ~1 h for a full day, ~0.8 GB RAM); output on the WSL disk, never a live volume
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/var/tmp /opt/marketmind/mia/.venv/bin/python -m backtest.sandbox.run_day --date 2026-10-22 --memory-budget-mb 2048 --out /var/tmp/test-a-day/2026-10-22-a'
# Tests (fixture day, two runs compared)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/var/tmp /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider backtest/tests -k run_day'
# The report of a run (T-1391): REPORT.md + report.json in the run folder; light (seconds), writes only into the run folder.
# Live side default = the store the run was copied from (read-only); or --live-db PATH / --snapshot <day_snapshot dir>;
# --trades-file F (owner's trades, JSON list of Tracker items) for the chased-fill tag
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/var/tmp /opt/marketmind/mia/.venv/bin/python -m backtest.sandbox.report --run /var/tmp/test-a-day/2026-10-22-a'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/var/tmp /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider backtest/tests -k sandbox_report'
# T-1552 / T-1553 stage-3 proof: the day twice (A option bars from Kite history, B from the recorded option tick tapes)
# and compare.json (bars per contract, ideas / entries / exits, verdict IDENTICAL | DIFFERENT | NO_OPTION_TAPES).
# Two full runs: after hours only. --bars-only compares the bars without the idea runs (seconds)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/var/tmp /opt/marketmind/mia/.venv/bin/python -m backtest.tools.stage3_compare --date 2026-10-26 --out /var/tmp/stage3/2026-10-26'
# One arm alone: run_day ... --option-bars stream (default kite_history)
# Tests: engine leases / contract bars / order updates, ideas switch, harness (fixture day)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider collector/tests/test_t1552_leases.py collector/tests/test_t1552_contract_bars.py ideas/tests/test_t1552_option_bars_switch.py backtest/tests/test_t1552_stage3_compare.py'
# T-2204 bar shadow (read-only, seconds, off-market): the leased contracts' stream-built 1m / 5m candles (tick tapes)
# vs the Kite bars market-data held that day (history_days.sqlite3, no Kite call); verdict vs the UNCALIBRATED
# option_bar_shadow threshold in config/ideas.yaml (T-2527). In the jobs container (inputs are its volumes):
docker exec marketmind-prod-jobs sh -c "cd /opt/core && python -m backtest.tools.option_bar_shadow --session 2026-10-29 --out /tmp/option_bar_shadow"
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider backtest/tests/test_t2204_option_bar_shadow.py'
```
- **Run and read a replay report (T-1595, PowerShell):**
  `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\dev-replay-day.ps1 -Date 2026-10-23` runs the
  recorded day in a one-off dev ideas container without network access and writes its report to the run folder.
  Use `-BackupDir <folder>` for another read-only after-close backup; `-Speed N` changes the simulation rate and
  `-NoWait` returns while it runs (`docker logs -f marketmind-dev-replay-day`). Read the report with
  `docker run --rm -v marketmind-dev-replay-data:/d marketmind/ideas:dev cat /d/test-a-day/<date>/REPORT.md`.
- The report: per alert the card facts, backtest-gate verdict, shown / held (and why), the written-rule check
  (alert_check R1-R10 vs the alert service), the paper outcome (T1 / stop / other exit, net after costs, MFE / MAE) and
  the nightly flaw tags; trades / stops / targets per family, gate verdict and alert filter (one day is
  INSUFFICIENT_SAMPLE), the held alerts' COUNTERFACTUAL; the diff vs live (SAME / TIMING / LEVELS / OUTCOME /
  ALERT_DIFF / LIVE_DEFECT / SANDBOX_ONLY / LIVE_ONLY with DATA_GAP / CONFIG_DRIFT / UNEXPLAINED), live latency vs the
  ideal (bar close + settle) and long live silences; the DATA_GAP list by kind. Every figure says SIMULATED or LIVE RECORD.
- Options: `--start/--end HH:MM` (IST window, default 09:15-15:45), `--speed N` (simulated seconds per wall second, 0 =
  flat out), `--orchestrator-db` / `--data-dir` (instead of `--source`), `--memory-budget-mb` (resident memory; T-2080: no address-space cap). The run folder holds
  `sandbox/orchestrator.sqlite3` (the copy, rewound to the start, after the run), `events.jsonl`, `passes.jsonl`,
  `engine.log` and `manifest.json` (DATA_GAP list, sim vs live counts, duration, peak RAM, fingerprint).
- Restart (T-1492): `--resume-from <earlier run folder> --start HH:MM` (at or after its end) continues that run with a
  fresh service over a copy of its sandbox store (no rewind), as a mid-session restart or deploy does; the manifest
  says `resumed_from` and lists `passes.card_errors` / `passes.history_conflicts`. The release gate's "restart
  mid-session over a recorded store" suite runs it on the fixture day (09:15-13:00, restart, 13:00-15:30; ~1.5 min):
  `wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/var/tmp /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider backtest/tests/test_restart_midday.py'`

## Cleanup

```powershell
# Docker build cache down to the 4 GB cap (`deploy/ops.conf` BUILD_CACHE_KEEP_GB, owner 16 Nov; keeps the most recent layers, so the next deploy stays
# quick). Never `docker builder prune -a` / without a limit: that drops the dependency caches too
docker builder prune -f --max-used-space 4gb
# Leftover gate folders in WSL
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/run-gate.sh --cleanup   # never touches a running gate (T-1561)
```

### Memory guard for test runs (T-1665, development tooling; switch `DEV_MEMORY_GUARD` in `deploy/ops.conf`)

```powershell
# Heavy-run slots in use and the low-memory hold (at most HEAVY_RUN_SLOTS=2 runs; the gate and precheck all take both)
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/heavy-run.sh status
# Leftover test processes (deleted folder, or older than ORPHAN_MAX_AGE_MIN=90): list, then stop (the watchdog does it every 15 min)
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/agent-scratch-cleanup.sh --processes --dry-run
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/agent-scratch-cleanup.sh --processes
# Lift a low-memory hold by hand (the watchdog lifts it above MEMORY_GUARD_RESUME_PCT=30 % free; it expires after 15 min unrefreshed)
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/heavy-run.sh release
```
A test run that prints `[heavy-run] ... waits:` is queued, not stuck: it names the runs holding the slots or the memory
hold. Tests: `tests/ops/test_t1665_memory_guard.py`; retirement: `docs/OPERATIONS.md` "Dev memory guard".
