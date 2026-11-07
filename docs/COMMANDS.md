# Commands: the one list (Claude, Codex, owner)

This is the only place commands live. Other docs link here instead of copying them (R-109, one source). Every command
below was run successfully on the live PC (`utkarsh-1`, checkout `D:\MarketMind`). **Last verified: 24 Oct 2026.**
When a command stops working or a better one replaces it, edit or delete it here in the same commit, and bump the date.
`tests/ops/test_commands_doc.py` fails when a script named here no longer exists or another doc grows its own copy.

## Start here: one entry point, `scripts/mm.ps1` (owner, 20 Oct 2026)

Every routine job goes through this runner, from any shell. It picks the right shell for each job and carries the fixes
for the traps below, so agents stop mixing Git Bash, PowerShell and WSL by hand.

| From | Run |
|---|---|
| PowerShell | `.\scripts\mm.ps1 <command> [args]` |
| Git Bash | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/mm.ps1 <command> [args]` |

| Command | Does |
|---|---|
| `gate [sha] [-Full]` | T-2123: THE release gate, the change-impact gate (`scripts/run-gate.sh --impact` -> `scripts/impact-gate.sh`; selection `scripts/hotfix_plan.py impact`): the guard manifest, syntax of the changed files, the tests the change reaches since what runs live (`last-good.txt`) and the always-run lists of `tests/impact-always.txt` (safety; integrity on a schema change; collector continuity on capture code). T-2307: a change to what the browser draws (core/web except Vitest files, core/config/ui) also runs the Playwright browser set, the list `BROWSER_SET` of `core/web/playwright.config.ts` (39 specs, one reason each), on a next build of its own copy (one job, PW_WORKERS 4, 2 in the change freeze). Measured 29 Oct off-market: web-only 26 s, a ideas module 65 s, a config file 40 s; 5-6 Nov with the browser set (nice 19): web change 2 m 28 s (the browser job 143 s: next build + 39 specs, 354 tests). Any time (in the change freeze at nice 15 / few processes). Evidence `local-data\gate-logs\<sha8>` (`RELEASE GATE PASSED for <sha8> (change-impact ...)`). `-Full`: the full suite with Playwright (the nightly report's run; refused 08:15-15:45 IST on trading days). Dry run of the selection only: `python scripts/hotfix_plan.py impact --root . --changed <file of paths>`; of the gate: `bash scripts/impact-gate.sh <sha> --changed <file>` (WSL, a Linux clone, never a Windows worktree) |
| `nightly [sha]` | T-2123: the full suite (`run-gate.sh` -> `release-gate.sh`, Playwright included) on develop as a REPORT, never a blocker: `scripts/nightly_report.py` writes `local-data\nightly\<date>-<sha8>.txt` and files or notes one `[nightly] <suite> failed` ticket per failed suite. The night rest starts it (`rest_cycle.py`) only outside a session day's MORNING_START-FREEZE_END and when the next MORNING_START is at least `deploy/ops.conf` NIGHTLY_RUN_MINUTES away, else `rest` prints `nightly suite skipped: too close to the morning start` (T-2387); refused in the change freeze. Stopping `run-gate.sh` (TERM / INT / HUP) stops every process it started |
| `guards [worktree\|sha]` | T-1704: the guard manifest `tests/guards.txt` (every repo-wide check: the architecture guards, the settings registry, T-400, T-1530 and every test that walks the repository) on one commit, about 15-45 s: Windows git makes a `core.eol=lf` archive of the commit (a worktree folder = its committed HEAD; default this checkout's HEAD), WSL unpacks it into `/dev/shm` and runs `scripts/guards.sh` (6 pytest processes, the collection's count must add up). Ends `GUARDS PASSED <sha8>`: the line every agent hands back with. Linux copy you already have: `bash scripts/guards.sh <dir> [label]`. Any time |
| `precheck <client\|python\|ops\|all>` | `scripts/precheck.sh` in WSL |
| `test-js` | Desk/dashboard node tests (`scripts/test-js.sh`) |
| `deploy <sha> [service]` | Docker deploy of a gated SHA, then the post-deploy check (T-2123, `scripts/post_deploy_check.py` on Windows Python: every covered container `(healthy)` and its `services.json` `health_reads` answering 200 over HTTP through the web front door, web's build stamp; waits up to 180 s, seconds when warm; one attempt folder `local-data\deploy-smoke\<stamp>-<sha8>\`; a pass tops `good-history.txt`); a failed check redeploys the last good SHA from its commit-tagged images (T-1416: no rebuild when every `marketmind/<service>:<sha8>` exists) (refused in market hours). T-1488: refused unless `local-data\gate-logs\<sha8>\gate-<sha8>.log` says `RELEASE GATE PASSED` with `EXIT=0` (one service: or a passed `hotfix` check of that SHA and service); `-NoGate '<reason>'` (off-market, targeted tests only) deploys anyway and the record keeps the reason. Every deploy path (deploy, rollback, hotfix, and `Run-Docker.ps1` run directly) adds a `local-data\deploy-smoke\deploy-log.tsv` row: time, sha, services, outcome, smoke folder, lane, evidence. **T-2442:** one deploy at a time: `deploy`, `rollback`, `hotfix`, `deploy collector` and `start-desired` hold `local-data\deploy-smoke\deploy.lock` for their whole run (a second one stops with `T-2442: another deploy is running (<what> <sha> ...)`, exit 2, nothing changed, after a few seconds' retry so a reader's probe never refuses it; a crashed one leaves no lock; `mm.ps1` releases it when the verb ends, also inside an open console). The night rest (`rest`, `rest-collector`) takes the same lock. A lock whose process is gone or that is older than `deploy/ops.conf` `DEPLOY_LOCK_MAX_MINUTES` (120) reads as stale: the watchdog stops waiting for it and writes one `deploy-lock` incident row. Each writes the **desired-stack record** `local-data\deploy-smoke\desired.json`: per service the commit that should run, who set it, when, why (the only writer: `scripts/mm.ps1` through `deploy/docker/DesiredStack.ps1`); a failed check puts back what the record wanted before, per service (after a web hotfix that is two commits; last-good.txt then ends on the commit most services run), not last-good.txt for everything. While the record says `deploying` (also a deploy cut off by Ctrl+C, a closed window or a reboot) every reader takes each service's previous commit (`prev`), never the unchecked one; a service the record does not name comes from last-good.txt. `last-good.txt` stays the evidence of the last passed deploy. Before any container is recreated Run-Docker checks that every `marketmind/<service>:<sha8>` image of the up exists (built or reused) and otherwise stops with `T-2442: image pre-flight: missing ...`. A deploy while the stack rests for the night says `the stack is RESTING`, starts the app stack (for one service: the rest of it from the record first), then removes the resting mark and writes `awake` (one `deploy_woke` row in `rest-log.jsonl`); the collector stays at rest until the morning start. Stubbed tests: `deploy/docker/tests/Test-DeployEvidence.ps1`, `Test-DesiredStack.ps1` |
| `deploy collector <sha>` | T-2123: THE only way to change the collector: its own compose project `marketmind-prod-feed` (`deploy/docker/compose.feed.yaml`) and image (`Run-Docker.ps1 -Action feed-up -ReuseImages`; the build context is `scripts/feed_context.py`'s import closure of `collector`). Refused 08:15-15:45 IST on trading days (the one hold rule), **no override** (`-NoGate` / `-AllowInSession` do not help), except the one dated value `deploy/ops.conf` `COLLECTOR_SESSION_DEPLOY_ON` (Muhurat Sun 8 Nov 2026, owner 7 Nov; printed, kept in the deploy-log row, nothing on any other date); a gated SHA; then its post-deploy check; a failure puts `local-data\deploy-smoke\last-good-collector.txt` back. T-2442: under the one deploy lock; its own desired record `local-data\deploy-smoke\desired-collector.json` (never in the app record), which the morning start reads for the collector. The first run moves the old container out of the app project (until then a full app `deploy` is refused: its `--remove-orphans` would remove it). Dry run: `Run-Docker.ps1 -Action feed-up -Ref <sha> -ReuseImages -DryRun`. Stubbed tests: `Test-DeployEvidence.ps1`, `Test-RunDockerCaptureHold.ps1`, `Test-DeployImages.ps1` (a web, ideas and full app plan never list the collector) |
| `rollback [sha] [service] [-DryRun]` | T-1416: start the last good SHA (`local-data\deploy-smoke\last-good.txt`, or the SHA given) from its commit-tagged images `marketmind/<service>:<sha8>`: retag `:prod`, `up --no-build`, then the smoke; rebuilds only when a tag is missing. Every production build tags its images `:<sha8>` too; the daily cleanup keeps the images of last-good and the newest 3 smoke-passed commits (`local-data\deploy-smoke\good-history.txt`). `-DryRun` prints REUSE or BUILD and changes nothing (`Run-Docker.ps1 -Action up -Ref <sha> -ReuseImages -DryRun`). A full rollback is refused in market hours; one service any time. T-1488: only to a smoke-passed commit (`last-good.txt` or `good-history.txt`); any other commit is a `deploy`. Example: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 rollback -DryRun`; T-2442: a BUILD plan names the missing images (`BUILD (missing: marketmind/web:<sha8>, ...)`). A rollback takes the deploy lock and writes the desired-stack record like a deploy. Stubbed test: `deploy/docker/tests/Test-DeployImages.ps1` |
| `smoke [sha]` | on demand only (T-2123: never part of a deploy): Playwright smoke of the live stack (`scripts/post-deploy-smoke.sh`, T-1133): the pages read-only, plus ONE write that changes nothing (T-1275, `scripts/smoke-write-probe.cjs`: POST `[]` to `/api/ideas/alerts/ack` through the web write proxy; only ideas' own 422 passes, the proxy's own 404 "Not found" (T-1273), 401 (no service token) or 502 fail); records the last good SHA. Evidence (T-1459): one folder per attempt, `local-data\deploy-smoke\<UTC stamp>-<sha8>\` (`attempt.txt`, `result.json`, screenshots), never overwritten, `latest.txt` names the newest; `deploy`/`hotfix`/`rollback` add one `deploy-log.tsv` row per attempt (outcome, Run-Docker exit, folder). T-1661: a page's data read or a key API read (`perf-budget.json` `apiReads`) slower than 3x its budget FAILS the smoke (closed-market / Kite-login 503 excepted); a settled time over budget is a warning, printed first (`slow ...` lines) |
| `cleanup [-DryRun]` | daily cleanup (`deploy/docker/Daily-Cleanup.ps1`, T-1135); skips market hours. T-1569: the build cache is trimmed after the image removals and the line reports the size `docker system df` measured before and after (`WARN:` when still above the 4 GB cap). Stubbed test: `deploy/docker/tests/Test-BuildCache.ps1`. T-1571: it also lists, then removes (`git worktree remove`, never forced, + `prune`, Windows git only) agent worktrees in `.claude\worktrees` that are merged into develop, clean, idle over 2 h and not locked by a running agent; `-DryRun` lists them only. Fixture test: `deploy/docker/tests/Test-AgentWorktrees.ps1` |
| `start-desired` | T-2442: start the app stack exactly as the desired-stack record says (`local-data\deploy-smoke\desired.json`; while no record exists yet: `last-good.txt` for every service), from the commit-tagged images: `Run-Docker.ps1 -Action up -Ref <sha8> -ReuseImages -NoBuild`, one run per commit (one commit = the whole stack as before; after a one-service hotfix two runs, each `-Service a,b`). Pre-flight first: every `marketmind/<service>:<sha8>` image it needs exists, otherwise `refused (T-2442 image pre-flight): missing ...`, exit 3, nothing started. Never a build. Under the one deploy lock. By hand inside the change freeze while the app stack runs it is refused (it would recreate services in session); `start` runs it with `-FromStart`; dry run of one commit: `Run-Docker.ps1 -Action up -Ref <sha8> -ReuseImages -NoBuild -DryRun` (`REFUSED: -NoBuild and missing ...` or `REUSE`). Stubbed test: `deploy/docker/tests/Test-DesiredStack.ps1` |
| `start` (or `morning`) `[-NoWait]` | T-2063: THE morning command (`deploy/docker/rest_cycle.py start`). Starts Ollama (ai-mode always), the production stack as the desired-stack record says (T-2442: `mm start-desired`, no build; allowed in the freeze because it starts the same images, the reason goes with it; refused with exit 3 while a deploy holds the deploy lock) and then the collector from its existing image (`-Action feed-up -StartOnly`: never a build, never a recreate of a running collector). T-2099: the host watchdog runs `mm start -NoWait` by itself from `deploy/ops.conf` MORNING_START on a session day (and after a PC restart, until that day's rest), never inside a deploy, logging each start / failed start in `rest-log.jsonl` and retrying with back-off. T-2883: when the stack is already up in that window (a deploy during the rest started it) the watchdog starts Ollama by itself if it does not answer on :11434 (ai-mode always; at most 3 tries 10 min apart, `ai_start` / `ai_started` / `ai_start_gave_up` rows); `mm start` also writes its local-AI outcome as an `ai_start` row. It waits up to 15 min until every tier-1 service is `(healthy)`, runs `settings_overview.py --verify-live --expect-sha <ideas' recorded sha>` (it compares ideas' `/version`) and `go_no_go.py --no-log`, prints `NEXT: log in to Kite: http://127.0.0.1:4000/system#kite`, then waits (up to 180 min) for ideas `/health` `zerodha: connected`, then for the contract facts (`FRESH`), runs the go/no-go again and prints the backtest results / version and last night's chain line. Exit 0 = GO. It removes the resting marker and records the newest closed session as "awake" (that session's catch-up chain never stops the stack). Fake-host test: `tests/ops/test_t2063_rest_and_morning_start.py` |
| `rest [session]` | T-2063: stop the production stack (`Run-Docker.ps1 -Action down`: both projects, the collector's first, containers only, volumes and images stay; never the PC) and the local AI (`taskkill` of `ollama app.exe` / `ollama.exe`) for the night; writes `local-data\docker\watchdog\resting` first (the watchdog then shows one "resting" row) and a `rest-log.jsonl` row. Refused inside the change freeze. Normally started by the watchdog once the after-close chain's summary is done (`deploy/ops.conf` `CHAIN_REST_ENABLED`, default 1). T-2442: refused while a deploy holds the deploy lock (the watchdog waits for it too). A deploy during the rest starts the app stack and clears the resting mark (see `deploy`). Morning: `start` |
| `rest-collector [session]` | T-2344: stop only the collector's project (`Run-Docker.ps1 -Action feed-down`) once its own after-close work is done: the day's tick tape compacted and every `collector: true` job of `core/config/batches.yaml` SUCCESS. The watchdog runs it by itself on today's verified session after the close; refused inside the change freeze (no override); a `rest-log.jsonl` row. T-2625: a `rest` or `rest-collector` that failed (e.g. the Run-Docker lock held by the after-close copy) or was refused by the deploy lock writes its outcome row, and the watchdog launches it again 5 min later, at most 6 times per session (`*_retry` / `*_gave_up` rows). The app stack still rests after the whole chain; `start` brings both up. Fake-host test: `tests/ops/test_t2063_rest_and_morning_start.py` |
| `dev up\|down [-Mirror] [-Debug]` | the local copy on http://localhost:3000 (T-1137; T-1575: the one local environment, `deploy/docker/environments.json`): own containers, data and images; Kite login refused; replay data, or `-Mirror` = production's live market data read-only. Never touches production; not refused in the change freeze, but a build waits for 15:45 (`docs/OPERATIONS.md`, "The local copy in the change freeze"). Prints its one URL; exit 1 when the stack did not come up. T-2440 `-Debug`: broker, ideas, trades and market-data start under debugpy (`deploy/docker/compose.dev-debug.yaml`; debugpy in the dev-only volume `marketmind-dev-debugpy`), debug ports 127.0.0.1:5678 ideas, 5679 broker, 5680 trades, 5681 market-data; then VS Code > Run and Debug > "Attach to ideas (local copy ...)". Production compose files never carry debugpy (`tests/ops/test_t2440_dev_debug.py`). `-Debug` (T-2440): the Python services run under debugpy on 127.0.0.1:5678-5681 (VS Code: Run and Debug > Attach to ...); production refuses it. |
| `hotfix <sha> <service> [-OwnerReason '<why>']` | the always-available light lane (T-1131, T-1253; the old order `<service> <sha>` still works): rules and changed-area selection in `scripts/hotfix_plan.py`, reduced gate `scripts/hotfix-check.sh` at nice 15 / ionice idle (Python parts, node, vitest and ops guards at once, then the wall-clock files one after the other; target under 90 s), then only that service, its post-deploy check, automatic rollback. **Refused** (waits for 15:45 + full gate): more than one service, a service other than the named one, `deploy/` / compose / Dockerfile, `package*.json` / `core/requirements/` / `pyproject.toml`, schema migrations (a `*migrat*` / `.sql` file or CREATE/ALTER/DROP TABLE in the diff), `core/config/` (risk limits, calendars, settings), shared MIA code, the capture services `collector` / `jobs` / `market-data` (T-2105: its minute Recorder), a changed source file no test reaches (web: every vitest file runs instead; no Playwright, no next build: T-2123). **T-2208 emergency path (owner 30 Oct):** `hotfix <sha> market-data -OwnerReason '<why>'` lets a market-data fix in during the freeze, only when its trading data is wrong and the owner gave the reason: the same checks for that one service (every other refusal stays: its own files only), then lane `emergency` in `deploy-log.tsv` with the check folder, the reason and the Windows user (`owner-reason.txt` in the evidence folder), the post-deploy check and the automatic rollback as always. market-data's minute Recorder misses the restart's minutes. Never `collector` (the collector, its own project: untouched) or `jobs`, reason or not; an empty reason is refused (`services.json` `emergency_hotfix`, `Get-MmEmergencyHotfix` in `deploy/docker/DeployEvidence.ps1`). Evidence: `local-data/deploy-smoke/hotfix/<stamp>-<sha8>-<service>/` (`plan.txt`, `gate.log`, `deploy.txt`) and `hotfix/log.tsv`. T-2442: the hotfix takes the deploy lock before its checks and sets only its service in the desired-stack record, so the morning start keeps it. Dry run of the checks only (WSL): `bash scripts/hotfix-check.sh <sha> <service>` |
| `ai on\|off\|status` | T-1258: depends on this host's ai-mode (`local-data\docker\ai-mode`, set once with `Run-Docker.ps1 -AiMode always\|on-demand`; unset = on-demand. T-1257: the AI app is the one news writer, no switch; an on-demand host writes news only while AI runs, and the local copy runs no writer (its stored news says "Stored news, not refreshed on the local copy")). **always** (this PC): `ai` runs with the stack (it writes the news, internet egress via `compose.ai-always.yaml`); `on` / `off` only load or unload the model in Ollama (`ai-router warm [--unload]`), never stop the container; `status` shows the container and whether a model is loaded (T-2668: and per model its share in VRAM, `100% GPU` or a `WARNING ... partly on main memory (N% GPU)` line; every AIAD request and warm load asks Ollama for all layers on the GPU, `num_gpu` 999, `AIAD_NUM_GPU` overrides, `auto` = Ollama decides; GET /v1/model carries the same `placement_warning`). **on-demand** (the T-1172 service): `on` / `off` start or stop only `ai` (compose profile `ai`; T-1225: its screens are the web app's AI tab) through `Run-Docker.ps1 -Action ai-on\|ai-off`, from the images the last full deploy built (never a build); `status` shows them. AI off is a normal state (exit 0); trading never waits on it. Any time, also in market hours. A deploy or rollback redeploys AI only if it is running. New 21 Oct: not yet run on the live PC. |
| (System › Services) **Restart…** on a failing service card | T-1519, not an `mm` verb: the button asks the host watchdog (POST `/api/ideas/system/restart` on ideas through the web write proxy, service token; one request file, no Docker in any container); the watchdog runs `docker restart marketmind-prod-<service>` on its next run under its own rules (services.json name; collector / jobs / ideas refused 08:15-15:45 IST on trading days without the in-session tick; `OWNER_RESTART_BUDGET` per hour, `deploy/ops.conf`) and writes `local-data\docker\watchdog
| (HTTP) `GET /ai/model`, `POST /ai/model/warm` | T-1221 / T-1271, the board's Start AI card (`/ai`), not an `mm` verb. Server :8000 relays to AIAD `GET /v1/model` / `POST /v1/model/warm` with the server's AIAD client token (capability `model/warm`). `GET` = model state `loaded\|idle\|loading\|unavailable` + `checked_at` (read-only; AIAD off = `unavailable`, never an error). `POST` (a write: the T-1190 service token, added by the web proxy) starts ONE background load in Ollama (the same load as `ai-router warm`; never starts or stops a container); 202 = started, 429 = one is running or one ran under a minute ago. The server sends MIA's calendar answer for today (`session_day`, `trading_day` from `core/shared/session.py`), so on an NSE holiday the model is kept only for the idle keep-alive (`AIAD_KEEP_ALIVE`, 30m), on a session day to the end the caller tells AIAD (`session_until`; else the end the watchdog told, G9). A start also clears today's `mm ai off` marker. Read from the PC through the web app (T-1575: the server publishes no port): `curl.exe -s http://127.0.0.1:4000/api/broker/ai/model`. Automatic: `deploy/docker/watchdog.py` loads the model with `ai-router warm --until <end>` on verified session days inside its warm window (the one hold rule over `AI_WARM_START`/`AI_WARM_END` = `CM_CAS.open-20m`/`FO.close+5m`: 08:55-15:45 IST on a regular day, 14:00-15:50 on Muhurat; G9) unless `mm ai off` ran today: off writes `local-data\docker\aiad-state\ai-manual-off` (the IST day) and the watchdog leaves the model off for the rest of that day's window; `mm ai on` or Start AI removes it. |

### Known problems (add a line whenever a command fails for an environment reason, and fix `mm.ps1` in the same commit)

| # | Symptom | Cause | Fix (in `mm.ps1`) |
|---|---|---|---|
| 1 | Deploy: "Could not unpack the committed MIA build context" / `tar: Cannot connect to D: resolve failed` | launched from Git Bash, Git's `tar` comes first on PATH and reads `D:` as a remote host | System32 first on PATH |
| 2 | Pipes, `$` or quotes vanish in `wsl.exe ... bash -c "..."` | PowerShell re-quotes the string | always run a script file in WSL |
| 3 | Run-Docker inside a PowerShell session stops at "Image ... Building" (NativeCommandError) | PowerShell 5.1 turns docker's stderr progress into errors | Run-Docker runs as a child `powershell.exe` |
| 4 | A PowerShell helper prints nothing and returns a wrong exit code | a function's output becomes its return value | progress goes to `Write-Host` / `Out-Host` |
| 5 | Message `"$sha: ..."` breaks parsing | `$name:` is read as a drive | write `${sha}:` |
| 6 | `cleanup-check.sh` from WSL lists Codex worktrees as stale | their gitdir paths are `D:/...`, invisible to WSL | run it from Windows Git Bash; never `git worktree prune` from WSL |
| 9 | bash: `cd: ...MarketMind
: No such file`, `trap: EXIT
: invalid signal` | a script saved by a Windows tool has CRLF line endings | every WSL script runs through `scripts/wsl-run.sh` (normalises to LF first); `.gitattributes` keeps code LF |
| 10 | After `wsl --shutdown` the app at 127.0.0.1:4000 refuses connections although every container is healthy | Docker Desktop stops forwarding published ports | restart the container (`docker restart marketmind-prod-web`); the watchdog now does it within a minute |
| 8 | `mm gate` refused on an NSE holiday morning | the runner checked weekdays only | it uses `deploy/docker/MarketHoursHold.ps1` (exchange calendar) |
| 7 | Test results gone after a long WSL run | WSL shuts down when idle and `/dev/shm` is lost | copy results to a Windows path inside the same run |
| 13 | Disk 97 % busy, CPUs half idle, tests crawl while several agents test at once (23 Oct) | every suite read straight from `/mnt/d` / `/mnt/c` goes through WSL's Windows-drive bridge (`wslservice` ~425 MB/s) | copy the tree to `/dev/shm` or `/var/tmp` (`git archive <sha> \| tar -x -C /var/tmp/x`, or tar without node_modules/.next), get node_modules from `nm_for` (`scripts/nm-cache.sh`, known problem 21; never link `/opt` by hand), run there, delete after. Single small test files from `/mnt/d` are fine |
| 14 | A deploy rolled back with "<svc> does not run marketmind/<svc>:<sha8>" although the deploy was fine (23 Oct, ai) | Docker's containerd store gives each build a new index id even for identical images; the check compared ids, not content | fixed (T-1550): `mm.ps1` compares image content with one coverage rule. Still: don't `docker stop` production containers by hand before a deploy |
| 15 | `mm ai off` to free memory, then the AI stays off for the rest of the day and deploys skip it | `mm ai off` writes today's manual-off marker on purpose | to free memory only, unload the model: `ollama stop <model>` (check with `ollama ps`); use `mm ai off` only when AI should stay off today |
| 16 | `scripts/collaboration-targeted-playwright.sh` exits "no targeted Playwright specs supplied" | it needs the spec paths after the client dir | pass them: `bash scripts/collaboration-targeted-playwright.sh "$PWD/core/web" tests/e2e/<spec>.spec.ts ...` (all: `$(cd core/web && ls tests/e2e/*.spec.ts)`) |
| 17 | A gate "passed" while suites failed (d37fdbf2, 23 Oct) | its work folder in shared `/tmp` was deleted mid-run by another gate / an old shared-tmp cleanup | fixed (T-1561): one gate at a time, own folder under `/var/tmp/marketmind-gate-runs`, missing result = FAIL. Clean up only with `bash scripts/run-gate.sh --cleanup` |
| 18 | `docker run -v marketmind-dev-...:/v ... ls /v` from Git Bash: `cannot access 'V:/'` (24 Oct, T-1595) | Git Bash (MSYS) rewrites container paths that start with `/` into Windows paths | run `docker run` / `docker exec` with container paths from PowerShell (or `MSYS_NO_PATHCONV=1`); `scripts\dev-replay-day.ps1` is PowerShell |
| 19 | Every git command on Windows fails "fatal: Invalid path '/mnt'" (25 Oct, twice) | a git command run from WSL inside a Windows worktree (`/mnt/d/MarketMind/.claude/worktrees/...`, e.g. `precheck.sh` run in place or `git worktree repair`) wrote `core.worktree = /mnt/...` into the SHARED `.git/config` | remove that line from `D:\MarketMind\.git\config`; never run git, precheck or the gate from WSL inside a worktree folder: use `scripts/collaboration-wsl-check.sh <objects> <sha> precheck.sh ...` (its own disposable repo) or a `git archive` Linux copy. T-1628: never export `GIT_DIR` / `GIT_WORK_TREE` to make WSL git work there either: test fixtures then re-init the real repo (core.worktree) and write its `[user]`. Ops tests and fixture scripts strip every `GIT_*` (`scripts/git_env.py`), and every gate/precheck ends `[FAIL] shared git config` when the shared config has a core.worktree or another user |
| 20 | `test_t229_dashboard` LF-endings test fails only in a Linux copy made with Windows `git archive` | Windows git writes CRLF for `text=auto` files in an archive (e.g. `core/web/lib/desk-logic/desk-model.js`) | make copies with `git -c core.eol=lf archive <sha>`; the gate's own copy (collaboration-wsl-check) is not affected |
| 12 | An agent says "No python on Windows" and edits by hand instead of running `scripts/tasks.py` or a test | `python3` on Windows is the Microsoft Store alias stub (`WindowsApps\python3.exe`), which runs nothing | on Windows always call `python` (Python 3.10, `C:\Users\utkar\AppData\Local\Programs\Python\Python310`) or `.venv-win\Scripts\python.exe`; never `python3`. Tests still run in WSL (`/opt/marketmind/mia/.venv/bin/python`) |
| 11 | A good deploy reports exit code 127 in Git Bash (255 / -1 in PowerShell) when Run-Docker.ps1 is called as `powershell.exe -Command "& ...; exit $LASTEXITCODE"` | not a missing command: `& docker ... \| Select-Object -First 1` cuts the pipe, so PowerShell 5.1 sets `$LASTEXITCODE = -1`, and the wrapper exits with it | Run-Docker.ps1 takes `@(& docker ...)[0]` and ends with `exit 0`; `mm.ps1` runs it with `-File` and was never affected; guard `tests/ops/test_t1468_native_exit_code.py` |
| 21 | Vitest `portfolio-xlsx.test.jsx` fails "expected 0.18.5 to match /^0\.20\./" outside any change (29 Oct, T-2135) | the shared WSL `/opt/marketmind/mia/web/node_modules` (a 15 Oct install, no provisioning script) has xlsx 0.18.5; the lock pins the SheetJS 0.20.3 tarball from cdn.sheetjs.com. Linking it by hand skips the lock check | never link `/opt/marketmind/mia/web/node_modules` by hand: `nm_for` (`scripts/nm-cache.sh`) checks the installed versions against the commit's lock (`node scripts/nm-check.cjs <lock> <node_modules>`, `[FAIL]` names each differing package) and otherwise uses a cached `npm ci` of the lock; one Vitest file runs through `scripts/collaboration-targeted.sh`. T-2290: every script (gates, hotfix check, smoke, perf probe, e2e node tests) calls `nm_for` with no default folder, so nothing needs `/opt/marketmind/mia/web/node_modules`; a `CLIENT_NM` override is checked against the lock first. T-2440: a new machine provisions WSL with `core/scripts/bootstrap-wsl.sh` (venvs, `/opt/node`, jq; never a web node_modules; `--dry-run` first) |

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
  and docs name them as they are. Inside the images the code root stays `/opt/mia` (`/opt/aiad` for ai) and every data
  mount target is unchanged.
- **WSL tests need `TMPDIR=/dev/shm`** (the WSL disk's fsync is slow; the orchestrator suite otherwise takes 25+ min).
  `/dev/shm` is RAM (about 6 GB) shared by every agent's copies and test runs: `guards.sh`, `impact-gate.sh` and
  `hotfix-check.sh` stop at once when their temp dir has less than `HEAVY_TMP_MIN_FREE_MB` (1024 MB, `scripts/heavy-run.sh`)
  free, naming the dir and its free MB, and each removes only the folders it made (T-2628). What fills it, read-only:
  `bash scripts/heavy-run.sh tmp-report /dev/shm` (WSL).
- **Nothing heavy 08:15-15:45 IST on trading days** (gate, builds, load tests share the WSL VM with the live stack).
- **One gate at a time, and no load tests during it:** timing tests fail under extra load.

## The measured spread table (T-3132)

```powershell
# Rebuild core/config/friction_table.json from an after-close copy (read-only; about 3 min, under 300 MB). Off-market only; the
# committed file changes the gate version, so it goes with a release.
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && ARROW_DEFAULT_MEMORY_POOL=system /opt/marketmind/mia/.venv/bin/python -m backtest.tools.friction_table --data /mnt/d/MarketMind/local-data/volume-backup/<date> --out config/friction_table.json'
```

## Tests (WSL, from PowerShell)

```powershell
# One Python test file or folder (MIA services); add -k NAME to pick tests
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t911_alert_service.py'
# Ops / Docker / policy tests (repository root)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops'
# T-1515 page speed: endpoint budgets (core/config/ui/perf-budget.json apiP95Ms / pages.desk.refreshP95Ms), the list
# reads encoded off the event loop, no config YAML re-parsed on a warm Desk refresh, the config caches
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t1515_endpoint_budget.py ideas/tests/test_t1515_config_cache.py'
# T-1549 backtest rebuild resumes after a jobs restart (byte-identical result); T-1568 ideas event-loop hot paths
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider backtest/tests/test_t1549_rebuild_resume.py ideas/tests/test_t1568_loop_stalls.py'
# T-1515: /news with AIAD off (deadline + retry window); the smoke's page timing (node tests, no live stack)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core/broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t1515_news_aiad_down.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && PATH=/opt/node/bin:$PATH node --test scripts/page-timing.test.cjs'
# T-1515 mocked page-load budget spec: core/web/tests/e2e/t1515-page-load-budget.spec.ts (run it with the targeted
# Playwright runner in an isolated Linux copy, "T-1434" bullet below; the gate's client e2e runs it too)
# T-3141 an index reaches ideas with no volume, from every source; T-3142 the session answer names the open the live candle anchors on (web Vitest file tests/t3142-live-candle-session.test.js)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3141_index_no_volume.py ideas/tests/test_t3142_session_answer_open.py'
# T-3177 Trades against Kite's book: open figure, sold lots in words, the session named, the check on what Kite shows now (web Vitest file tests/t3180-kite-book-basis.test.js; broker tests/test_broker_positions.py)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider trades/tests/test_t3180_kite_book_basis.py'
# T-3144 My strategy live alerts: config, closed candles, Muhurat anchor, route, three-sided day (web Vitest file tests/t3144-my-strategy.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3144_my_strategies.py'
# T-3148 an index card reads its bars and levels; T-3149 every resampler and bar clock anchors on the day's real open, Kite's special-session grid is reported. Sunday check: after 14:35 on 8 Nov open a 15-minute NIFTY chart, then read `session_grid` in market-data's /health (`historical_cache.session_grid`) or its log line `session_grid day=... verdict=`: ON_SESSION_OPEN = Kite anchors on 14:20, OFF_SESSION_OPEN = it does not (bars are kept as Kite sends them, not stored while forming)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3148_index_card_bars.py ideas/tests/test_t3149_session_grid.py market_data/tests/test_t3149_special_session_grid.py'
# T-3111 alert truth: liquidity alerts on open legs only, a failed read never opens one, real hold words, history acks through the alert, stored Desk verdicts and the day's story (web Vitest file tests/t3111-delivery.test.js)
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
# T-2509 Desk / header backend: Kite margin calculation (broker), sizing margin, Room today, header readiness / data,
# next-session events, the Dashboard's desk_action; the guard on the one Kite calculation is tests/ops/test_t2498_no_order_path.py
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider broker/tests/test_t2509_order_margin_route.py ideas/tests/test_t2509_size_margin.py ideas/tests/test_t2509_room_today.py ideas/tests/test_t2509_header_facts.py ideas/tests/test_t2509_events_next.py ideas/tests/test_t2128_dashboard_view.py'
# T-586 follow-up / T-1565 (one poller per browser, list deltas): the server deltas, the Desk's conditional GET + bridge,
# the web data hub (Vitest, "One client unit-test file" bullet below: tests/t586-data-hub.test.js) and the mocked browser
# spec core/web/tests/e2e/t586-one-poller.spec.ts (targeted Playwright runner, as T-1515's)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t1565_list_deltas.py ideas/tests/test_t1564_read_etags.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && for f in tests/test_t586_desk_push.js tests/test_t1565_desk_delta.js tests/test_desk_poll.js; do /opt/node/bin/node --test $f || exit 1; done'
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
# Desk / dashboard JS unit tests
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && /opt/node/bin/node tests/test_t911_alert_ids.js'
# Test tiers (T-2123, docs/PROCESS.md 5b): while developing run ONLY the targeted tests above (one file, one Vitest
# file); a push to develop runs scripts/dev-gate.sh (architecture lane + syntax); every deploy needs the change-impact
# gate (mm gate); the full suite runs nightly as a report (mm nightly). Precheck = one area of the full suite (T-1531: `release-gate.sh --area <area>`;
# all = the full gate), for a release candidate, not every push: client = vitest, next build, client e2e, dashboard JS,
# node --test (core/tests, tests/e2e/*.test.cjs); python = every core/ and ai/ pytest suite
# incl. backtest; ops = tests/ops, shell tests, Windows deploy-script tests (powershell.exe through WSL interop), the
# Docker context check; ops/all also run cleanup-check.sh
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/precheck.sh ops
# The FULL suite on HEAD (the nightly report's run, about 5 min; evidence in local-data/gate-logs/<sha>; the release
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
# scripts/market_hours_guard.py, the same calendar rule as `mm gate`); no override (T-1773): an urgent fix
# inside the freeze goes through `scripts/mm.ps1 hotfix <sha> <service>`. Single test files are never refused.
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
  `/dev/shm/vt/core/web` without its Windows `node_modules` (`tar -C /mnt/d/MarketMind/core/web --exclude=./node_modules
  --exclude=./.next -cf - . | tar -C /dev/shm/vt/core/web -xf -`) and `core/config` beside it (`/dev/shm/vt/core/config`;
  the client imports `../../config/ui/*.json`: without it every chart file fails "Failed to load url"), then
  `PATH=/opt/node/bin:$PATH bash /mnt/d/MarketMind/scripts/collaboration-targeted.sh /dev/shm/vt/core/web tests/<file>.test.js` (it links node_modules that
  match the lock, known problem 21) and delete the copy.
- **T-1434 Backtest sample wording (verified 23 Oct; WSL, isolated Linux source copy, `core/web`):**
  `./node_modules/.bin/vitest run tests/t1403-page-screens.test.js --maxWorkers=2 --minWorkers=1`.
  The old `vitest run components/backtesting` filter selects no tests. For the mocked browser checks, from the
  Linux copy's repository root run `CI=1 PW_WORKERS=2 TMPDIR=/var/tmp nice -n 10 bash scripts/collaboration-targeted-playwright.sh "$PWD/core/web" tests/e2e/t1434-paper-sample-wording.spec.ts tests/e2e/t1394-backtest.spec.ts`.
  The Desk's shared logic is inside the web app (`core/web/lib/desk-logic`, T-1745); `core/web` and `core/config` are enough.
  The runner builds with dead backend ports and uses the browser test safety net; no live-service checks.
- **The Desk's browser checks (T-1645):** the client Playwright specs `core/web/tests/e2e/*react-desk*.spec.ts` and
  `t1645-*.spec.ts`, run with the targeted Playwright runner
  (T-1434 bullet above) on the Desk's SIMULATED fixture `tests/e2e/desk-fixture.cjs`.
- **Cleanup check (part of done, owner 18 Oct):** `bash scripts/cleanup-check.sh` (Git Bash or WSL) fails on untracked files,
  leftover `scripts/.tmp_*`, stale worktree records and merged local branches; `scripts/precheck.sh ops|all` runs it.
- The gate's verdict line is `RELEASE GATE PASSED for <sha>` or `RELEASE GATE FAILED ... — do not push`; `mm deploy` reads it (T-1488).
- The checkout has CRLF line endings: `test_t229` (LF endings) fails when run from `/mnt/d`, but passes inside the gate.

## Board (Git Bash or PowerShell, repository root)

```bash
python scripts/tasks.py add --owner Claude --title "..." --details "what, files, acceptance, test"
python scripts/tasks.py update T-123 --status "IN REVIEW; <sha> ..."
python -X utf8 scripts/tasks.py show T-123
python -X utf8 scripts/tasks.py list --owner Codex
python scripts/tasks.py export --check
python scripts/tasks.py update T-123 --check '{"kind":"http","path":"/api/ideas/status","json":"status","expect":"== ready"}'
python -X utf8 scripts/live_checks.py run [--record] [--any-time]
```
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
# Deploy only through scripts\mm.ps1 (deploy / hotfix / rollback): they check the evidence, run the post-deploy check and roll back.
# All services from new images, at the exact gated commit
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <sha>
# Only one service (e.g. keep the jobs service running a backtest)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <sha> ideas
# T-1487: in the change freeze (08:15-15:45 IST, trading days) Run-Docker.ps1 refuses any -Service up unless
# scripts\mm.ps1 hotfix passes its PASSED evidence for that SHA and service, or it is a -ReuseImages rollback to a
# smoke-passed commit; -AllowInSession (owner emergency) needs -Reason '<why>', which deploy-log.tsv keeps.
# Stop production (keeps its data; start it again with a deploy). Only outside 08:15-15:45 IST on trading days
powershell -ExecutionPolicy Bypass -Command "& 'D:\MarketMind\deploy\docker\Run-Docker.ps1' -Action down"
# State of the stack
docker ps --format "{{.Names}} {{.Status}}"
# Morning go/no-go (T-1211; read-only: Docker health + the web origin 4000; exit 0 GO, 1 NO-GO; holidays skip; result in
# local-data\docker\orchestrator-state\morning-check, shown on the Desk pre-market checklist). Add --any-day on a holiday.
.\.venv-win\Scripts\python.exe scripts\go_no_go.py
# Schedule it Mon-Fri 08:30 IST (once per machine; -Remove unregisters)
powershell -ExecutionPolicy Bypass -File deploy\docker\Install-MorningCheck.ps1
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
- A full deploy builds the AI image too; it starts it always on an ai-mode always host (T-1258), else only if AI is already running (T-1172, compose profile `ai`). After the up, `mm deploy|rollback|hotfix` check that every service that rule covers (`Get-MmDeployServices`, `deploy/docker/DeployImages.ps1`; one service for a hotfix) runs and runs `marketmind/<service>:<sha8>` by image content (T-1550: the platform manifest that compose compares, `docker image inspect --platform linux/amd64`, not the per-build OCI index id, which changes on every rebuild of an unchanged image); otherwise NOT DEPLOYED and the rollback.
- T-2442: what runs is `local-data\deploy-smoke\desired.json` (per service), written only by `mm deploy|rollback|hotfix`;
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
# T-1257 one-time copy of the server's stored headlines into AIAD (after the server+ai images of this release are deployed;
# outside market hours; from PowerShell through cmd /c - a PowerShell 5.1 pipe re-encodes the stream). Idempotent; never deletes the source.
#   cmd /c "docker exec marketmind-prod-broker python -m src.services.news_history_export | docker exec -i marketmind-prod-ai ai-router news archive-import -"
#   cmd /c "docker exec marketmind-prod-broker python -m src.services.news_history_export | docker exec -i marketmind-prod-ai ai-router news archive-import --verify-only -"
# Keep the verify JSON (per-date counts, both hashes, parity) as the owner's evidence before the server collector and news.db are retired.
# The external-disk copy: the newest verified backup (nightly snapshot with DRILL_OK, or after-close copy) to another
# drive, SHA-256 checked there, newest 2 kept (-Keep). Stops nothing. Exit 2 = drive not attached. Double-click
# Backup-MarketMind-Data.cmd does the same. -Verify <folder> re-checks a copy
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Copy-BackupToDrive.ps1 -Target E:\MarketMind-Backups
# T-3026: give freed space in the Docker and WSL disk files back to D: (nothing inside them is deleted). PowerShell as administrator, stack at rest; refuses otherwise. -DryRun prints sizes. Start again: scripts\mm.ps1 start
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Compact-Disks.ps1
# Run one by hand (-Force: outside its window). Results: local-data\volume-backup\copies.jsonl (+ watchdog incidents on failure)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Volume-Copy.ps1 -Mode safety -Force
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Volume-Copy.ps1 -Mode after-close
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
server's journal; writes the 0600 plan under `/var/lib/mia/tracker/repairs`), then apply (SQLite backup in the same
folder first, one transaction, re-read and verified; a second apply changes nothing):

```powershell
docker exec marketmind-prod-trades python -m trades.holdings_sale_repair --record <id> --holding-average <price>
docker exec marketmind-prod-trades python -m trades.holdings_sale_repair --apply --plan /var/lib/mia/tracker/repairs/<plan>.json
```

## Release (owner merges)

1. Commit by explicit path. `git push origin develop` from **PowerShell** (runs the syntax-only dev gate).
2. Full gate passed on that SHA -> deploy it (above) -> live check.
3. The owner opens and merges the develop -> main pull request on GitHub (`gh` is not signed in on this PC).
4. After the merge: `git fetch origin; git merge --ff-only origin/main; git push origin develop` keeps develop level with main.

## After-close chain (T-2063; jobs container)

```powershell
# the chain's summary for a session, printed, nothing written (read-only)
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.chain --session <YYYY-MM-DD> --print"
# the chain in its order (night-hold = the heavy jobs; after day_bars_final = waits for the day candles, ~16:05)
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli list"
```
```powershell
# targeted tests: chain order, a failure continues, the kept-later wait, no chain on a non-trading day, Muhurat, summary
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider jobs/tests/test_t2063_after_close_chain.py jobs/tests/test_t978_night_schedule.py'
# the night rest and the morning start (fake host)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops/test_t2063_rest_and_morning_start.py tests/ops/test_t2442_desired_stack.py'
# T-2442: the desired-stack record, the deploy lock and the image pre-flight (stubbed; Windows PowerShell)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-DesiredStack.ps1
```

## Backtest (jobs container; never during market hours)

```powershell
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job backtest_run --force-session <YYYY-MM-DD>"
```
- Regime report (T-2246, read-only on the cache; after a finished run): `python -m backtest.core.regime_report`
  in the jobs container (`--regime-source daily` = the rows' own daily trend, fast; `--since <YYYY-MM-DD>` = a fresh
  holdout; `--format json`). Before the jobs image carries the module, pipe it in (PowerShell, nothing is copied):
  `Get-Content -Raw core\backtest\core\regime_report.py | docker exec -i marketmind-prod-jobs sh -c "cd /opt/mia && python - --out /tmp/t2246" > regime_report.md`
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
  The same on screen: Backtest > Test a setup, a job in the jobs service (`backtest.setup_runs`), off-market only.
  T-3165 the owner's index rule on closed day and week trends (Windows `.venv-win` python, `PYTHONPATH=core`, from `core/`; read-only on a copy, no holdout; about 10 min, one process): `python -m backtest.tools.owner_method_study --data <copy> --work <dir> --index-rule --existing <owner-method-test.json> --out j --txt t [--record] [--shuffles 200]`.
  T-3146 tuning the named setups for a stable region (Windows `.venv-win` python, `PYTHONPATH=core`, from `core/`; read-only on a copy, no holdout; rows about 15 min on 4 processes, each tuning minutes): `python -m backtest.tools.setup_tuning --rows --data <copy> --work <dir> --shard k/n`, `--tune N --work <dir>`, `--watchlists`, `--cost-check`, `--report --work <dir> --out j --txt t [--summary s] [--record]`; `--layer-a --data <copy>` (recorded premiums) needs pyarrow: WSL. T-3121's `setup_search --friction config/friction_table.json` now reads the measured table. Tests: `backtest/tests/test_t3146_setup_tuning.py`.
  Tests: `backtest/tests/test_t3103_alert_filter.py`, `backtest/tests/test_t3103_setup_test.py`, `backtest/tests/test_t3125_named_setups.py`, `backtest/tests/test_t3129_idea_chart.py`; web `tests/t3103-setup-test.test.jsx`, `tests/t3125-named-setups.test.jsx` ("One client unit-test file" bullet).
  Named setups (T-3125): the one list is `core/config/my_strategies.yaml`; to refresh a card's figures and tuning notes, edit `core/backtest/setup_cards.json` (by id, read as saved, no recompute). Tries of a setup: `tries.jsonl` in the jobs run folder volume, per setup (T-3123).
  T-2737 owner-pattern study (pre-registration `backtest/studies/t2737_owner_pattern_preregistration.json`; ~1 min,
  one process, on the nightly volume copy as `MIA_BACKTEST_DATA_DIR` with the Windows `.venv-win` python,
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
  (`cd /opt/mia && python -m ...`): `backtest.core.certify approve FAMILY SIDE --ref REFERENCE` binds the approval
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
# The evening job (batches.yaml budget_report, 16:45); re-run one session. Report (T-1640, the jobs volume): /var/lib/mia/jobs/budget_reports/budget-<date>.json in marketmind-prod-jobs
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job budget_report --force-session <YYYY-MM-DD>"
# Tests (WSL)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t491_budget_report.py'
```

## Tomorrow's watchlist (T-2771: RESEARCH list for the next session from the stored closes, read-only inputs, no Kite call)

```powershell
# One-off right after a deploy (no list yet for the next session): build it from the newest stored close (e.g. Wed 4 Nov
# -> the list for Thu 5 Nov). Idempotent: an existing list is kept; --force rebuilds; --session YYYY-MM-DD picks the close
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m ideas.tomorrow_watchlist build"
# What the premarket plan will serve (Morning brief, Desk before 09:15, Dashboard); the GIFT NIFTY gap is added at read time
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m ideas.tomorrow_watchlist show"
# The after-close job (batches.yaml tomorrow_watchlist, after outcome_records): fired record of that session's list + the next list
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job tomorrow_watchlist --force-session <YYYY-MM-DD>"
# The evening stream list (batches.yaml evening_stream_list): tomorrow's stream stocks for the collector, with why each is on it
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job evening_stream_list --force-session <YYYY-MM-DD>"
# T-3183 the stretch rule's test on rebuilt past lists (RESEARCH, development sessions only, about 10 s; off-market). Its 30 tries are in backtest/research_trials.jsonl; `register` adds a changed study's tries
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && PYTHONPATH=. /opt/marketmind/mia/.venv/bin/python -m backtest.tools.tomorrow_watchlist_stretch_study run --data /mnt/d/MarketMind/local-data/volume-backup/<date>/replay-data/data/backtest/day --out /dev/shm/stretch.json --workers 6'
# Tests (WSL; Vitest of the card: "One client unit-test file" bullet, tests/t2771-tomorrow-watchlist.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t2771_tomorrow_watchlist.py'
```

## Jobs-owned volume (T-1640: jobs writes only jobs-state; ideas and market-data read it read-only)

```powershell
# What the one-time copy at the first jobs start did (sources, sizes, verified); it never deletes the old files
docker exec marketmind-prod-jobs sh -c "cat /var/lib/mia/jobs/moved-T-1640.json"
# Run the same copy by hand (idempotent: copies only what is missing, never overwrites, exit 1 = a copy failed)
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.store_move"
# Tests (WSL)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider jobs/tests/test_t1640_store_move.py ../tests/ops/test_t1640_jobs_state_volume.py ../tests/ops/architecture/test_store_mounts.py'
```

## Alert review (T-1343: nightly flaw tags, read-only inputs, no Kite call)

```powershell
# The nightly job (batches.yaml alert_review, 16:45 after paper_ledger); re-run one session
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job alert_review --force-session <YYYY-MM-DD>"
# Tests (WSL)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests -k alert_review'
```
- CLI: `python -m ideas.alert_review --session YYYY-MM-DD [--db D] [--ledger L] [--minute-dir M] [--tapes ROOT ...]
  [--tracker-url U | --no-tracker | --trades-file F] [--from-outcomes] [--allow-missing-bars] [--json OUT]`. DEFERRED
  (not a failure) while the session's paper-ledger run or archived 1-minute bars are missing. A live check runs it on
  read-only copies (sqlite3 backup API) in `/dev/shm`, never on the live files.
- Read: `GET /api/ideas/alert-review/board?weeks=1` (Desk Review > "Alert flaws & tuning").

## Test a day (T-1383 sandbox: the live idea lanes over one recorded session, SIMULATED, no Kite / network / orders)

T-3101: the after-close chain's job `test_day_run` runs each trading day by itself (`python -m backtest.sandbox.day_runs
daily --session <YYYY-MM-DD>`, about 27 min a day; plus one recent recorded day with no run); it fails the job with its
reason on a failed or refused day. Tests: `backtest/tests/test_t3101_test_day_daily.py`.

```powershell
# One recorded day from its after-close volume backup (default --source local-data/volume-backup/<date>); refused
# 08:15-15:45 IST on trading days (CPU-heavy, ~1 h for a full day, ~0.8 GB RAM); output on the WSL disk, never a live volume
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/var/tmp /opt/marketmind/mia/.venv/bin/python -m backtest.sandbox.run_day --date 2026-10-22 --out /var/tmp/test-a-day/2026-10-22-a'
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
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m backtest.tools.option_bar_shadow --session 2026-10-29 --out /tmp/option_bar_shadow"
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
# Docker build cache down to the 10 GB cap (T-2315; keeps recent layers and the pip/npm caches, so the next deploy stays
# quick). Never `docker builder prune -a` / without a limit: that drops the dependency caches too
docker builder prune -f --max-used-space 10gb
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
# Commands: the one list (Claude, Codex, owner)

This is the only place commands live. Other docs link here instead of copying them (R-109, one source). Every command
below was run successfully on the live PC (`utkarsh-1`, checkout `D:\MarketMind`). **Last verified: 24 Oct 2026.**
When a command stops working or a better one replaces it, edit or delete it here in the same commit, and bump the date.
`tests/ops/test_commands_doc.py` fails when a script named here no longer exists or another doc grows its own copy.

## Start here: one entry point, `scripts/mm.ps1` (owner, 20 Oct 2026)

Every routine job goes through this runner, from any shell. It picks the right shell for each job and carries the fixes
for the traps below, so agents stop mixing Git Bash, PowerShell and WSL by hand.

| From | Run |
|---|---|
| PowerShell | `.\scripts\mm.ps1 <command> [args]` |
| Git Bash | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/mm.ps1 <command> [args]` |

| Command | Does |
|---|---|
| `gate [sha] [-Full]` | T-2123: THE release gate, the change-impact gate (`scripts/run-gate.sh --impact` -> `scripts/impact-gate.sh`; selection `scripts/hotfix_plan.py impact`): the guard manifest, syntax of the changed files, the tests the change reaches since what runs live (`last-good.txt`) and the always-run lists of `tests/impact-always.txt` (safety; integrity on a schema change; collector continuity on capture code). T-2307: a change to what the browser draws (core/web except Vitest files, core/config/ui) also runs the Playwright browser set, the list `BROWSER_SET` of `core/web/playwright.config.ts` (39 specs, one reason each), on a next build of its own copy (one job, PW_WORKERS 4, 2 in the change freeze). Measured 29 Oct off-market: web-only 26 s, a ideas module 65 s, a config file 40 s; 5-6 Nov with the browser set (nice 19): web change 2 m 28 s (the browser job 143 s: next build + 39 specs, 354 tests). Any time (in the change freeze at nice 15 / few processes). Evidence `local-data\gate-logs\<sha8>` (`RELEASE GATE PASSED for <sha8> (change-impact ...)`). `-Full`: the full suite with Playwright (the nightly report's run; refused 08:15-15:45 IST on trading days). Dry run of the selection only: `python scripts/hotfix_plan.py impact --root . --changed <file of paths>`; of the gate: `bash scripts/impact-gate.sh <sha> --changed <file>` (WSL, a Linux clone, never a Windows worktree) |
| `nightly [sha]` | T-2123: the full suite (`run-gate.sh` -> `release-gate.sh`, Playwright included) on develop as a REPORT, never a blocker: `scripts/nightly_report.py` writes `local-data\nightly\<date>-<sha8>.txt` and files or notes one `[nightly] <suite> failed` ticket per failed suite. The night rest starts it (`rest_cycle.py`) only outside a session day's MORNING_START-FREEZE_END and when the next MORNING_START is at least `deploy/ops.conf` NIGHTLY_RUN_MINUTES away, else `rest` prints `nightly suite skipped: too close to the morning start` (T-2387); refused in the change freeze. Stopping `run-gate.sh` (TERM / INT / HUP) stops every process it started |
| `guards [worktree\|sha]` | T-1704: the guard manifest `tests/guards.txt` (every repo-wide check: the architecture guards, the settings registry, T-400, T-1530 and every test that walks the repository) on one commit, about 15-45 s: Windows git makes a `core.eol=lf` archive of the commit (a worktree folder = its committed HEAD; default this checkout's HEAD), WSL unpacks it into `/dev/shm` and runs `scripts/guards.sh` (6 pytest processes, the collection's count must add up). Ends `GUARDS PASSED <sha8>`: the line every agent hands back with. Linux copy you already have: `bash scripts/guards.sh <dir> [label]`. Any time |
| `precheck <client\|python\|ops\|all>` | `scripts/precheck.sh` in WSL |
| `test-js` | Desk/dashboard node tests (`scripts/test-js.sh`) |
| `deploy <sha> [service]` | Docker deploy of a gated SHA, then the post-deploy check (T-2123, `scripts/post_deploy_check.py` on Windows Python: every covered container `(healthy)` and its `services.json` `health_reads` answering 200 over HTTP through the web front door, web's build stamp; waits up to 180 s, seconds when warm; one attempt folder `local-data\deploy-smoke\<stamp>-<sha8>\`; a pass tops `good-history.txt`); a failed check redeploys the last good SHA from its commit-tagged images (T-1416: no rebuild when every `marketmind/<service>:<sha8>` exists) (refused in market hours). T-1488: refused unless `local-data\gate-logs\<sha8>\gate-<sha8>.log` says `RELEASE GATE PASSED` with `EXIT=0` (one service: or a passed `hotfix` check of that SHA and service); `-NoGate '<reason>'` (off-market, targeted tests only) deploys anyway and the record keeps the reason. Every deploy path (deploy, rollback, hotfix, and `Run-Docker.ps1` run directly) adds a `local-data\deploy-smoke\deploy-log.tsv` row: time, sha, services, outcome, smoke folder, lane, evidence. **T-2442:** one deploy at a time: `deploy`, `rollback`, `hotfix`, `deploy collector` and `start-desired` hold `local-data\deploy-smoke\deploy.lock` for their whole run (a second one stops with `T-2442: another deploy is running (<what> <sha> ...)`, exit 2, nothing changed, after a few seconds' retry so a reader's probe never refuses it; a crashed one leaves no lock; `mm.ps1` releases it when the verb ends, also inside an open console). The night rest (`rest`, `rest-collector`) takes the same lock. A lock whose process is gone or that is older than `deploy/ops.conf` `DEPLOY_LOCK_MAX_MINUTES` (120) reads as stale: the watchdog stops waiting for it and writes one `deploy-lock` incident row. Each writes the **desired-stack record** `local-data\deploy-smoke\desired.json`: per service the commit that should run, who set it, when, why (the only writer: `scripts/mm.ps1` through `deploy/docker/DesiredStack.ps1`); a failed check puts back what the record wanted before, per service (after a web hotfix that is two commits; last-good.txt then ends on the commit most services run), not last-good.txt for everything. While the record says `deploying` (also a deploy cut off by Ctrl+C, a closed window or a reboot) every reader takes each service's previous commit (`prev`), never the unchecked one; a service the record does not name comes from last-good.txt. `last-good.txt` stays the evidence of the last passed deploy. Before any container is recreated Run-Docker checks that every `marketmind/<service>:<sha8>` image of the up exists (built or reused) and otherwise stops with `T-2442: image pre-flight: missing ...`. A deploy while the stack rests for the night says `the stack is RESTING`, starts the app stack (for one service: the rest of it from the record first), then removes the resting mark and writes `awake` (one `deploy_woke` row in `rest-log.jsonl`); the collector stays at rest until the morning start. Stubbed tests: `deploy/docker/tests/Test-DeployEvidence.ps1`, `Test-DesiredStack.ps1` |
| `deploy collector <sha>` | T-2123: THE only way to change the collector: its own compose project `marketmind-prod-feed` (`deploy/docker/compose.feed.yaml`) and image (`Run-Docker.ps1 -Action feed-up -ReuseImages`; the build context is `scripts/feed_context.py`'s import closure of `collector`). Refused 08:15-15:45 IST on trading days (the one hold rule), **no override** (`-NoGate` / `-AllowInSession` do not help), except the one dated value `deploy/ops.conf` `COLLECTOR_SESSION_DEPLOY_ON` (Muhurat Sun 8 Nov 2026, owner 7 Nov; printed, kept in the deploy-log row, nothing on any other date); a gated SHA; then its post-deploy check; a failure puts `local-data\deploy-smoke\last-good-collector.txt` back. T-2442: under the one deploy lock; its own desired record `local-data\deploy-smoke\desired-collector.json` (never in the app record), which the morning start reads for the collector. The first run moves the old container out of the app project (until then a full app `deploy` is refused: its `--remove-orphans` would remove it). Dry run: `Run-Docker.ps1 -Action feed-up -Ref <sha> -ReuseImages -DryRun`. Stubbed tests: `Test-DeployEvidence.ps1`, `Test-RunDockerCaptureHold.ps1`, `Test-DeployImages.ps1` (a web, ideas and full app plan never list the collector) |
| `rollback [sha] [service] [-DryRun]` | T-1416: start the last good SHA (`local-data\deploy-smoke\last-good.txt`, or the SHA given) from its commit-tagged images `marketmind/<service>:<sha8>`: retag `:prod`, `up --no-build`, then the smoke; rebuilds only when a tag is missing. Every production build tags its images `:<sha8>` too; the daily cleanup keeps the images of last-good and the newest 3 smoke-passed commits (`local-data\deploy-smoke\good-history.txt`). `-DryRun` prints REUSE or BUILD and changes nothing (`Run-Docker.ps1 -Action up -Ref <sha> -ReuseImages -DryRun`). A full rollback is refused in market hours; one service any time. T-1488: only to a smoke-passed commit (`last-good.txt` or `good-history.txt`); any other commit is a `deploy`. Example: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 rollback -DryRun`; T-2442: a BUILD plan names the missing images (`BUILD (missing: marketmind/web:<sha8>, ...)`). A rollback takes the deploy lock and writes the desired-stack record like a deploy. Stubbed test: `deploy/docker/tests/Test-DeployImages.ps1` |
| `smoke [sha]` | on demand only (T-2123: never part of a deploy): Playwright smoke of the live stack (`scripts/post-deploy-smoke.sh`, T-1133): the pages read-only, plus ONE write that changes nothing (T-1275, `scripts/smoke-write-probe.cjs`: POST `[]` to `/api/ideas/alerts/ack` through the web write proxy; only ideas' own 422 passes, the proxy's own 404 "Not found" (T-1273), 401 (no service token) or 502 fail); records the last good SHA. Evidence (T-1459): one folder per attempt, `local-data\deploy-smoke\<UTC stamp>-<sha8>\` (`attempt.txt`, `result.json`, screenshots), never overwritten, `latest.txt` names the newest; `deploy`/`hotfix`/`rollback` add one `deploy-log.tsv` row per attempt (outcome, Run-Docker exit, folder). T-1661: a page's data read or a key API read (`perf-budget.json` `apiReads`) slower than 3x its budget FAILS the smoke (closed-market / Kite-login 503 excepted); a settled time over budget is a warning, printed first (`slow ...` lines) |
| `cleanup [-DryRun]` | daily cleanup (`deploy/docker/Daily-Cleanup.ps1`, T-1135); skips market hours. T-1569: the build cache is trimmed after the image removals and the line reports the size `docker system df` measured before and after (`WARN:` when still above the 4 GB cap). Stubbed test: `deploy/docker/tests/Test-BuildCache.ps1`. T-1571: it also lists, then removes (`git worktree remove`, never forced, + `prune`, Windows git only) agent worktrees in `.claude\worktrees` that are merged into develop, clean, idle over 2 h and not locked by a running agent; `-DryRun` lists them only. Fixture test: `deploy/docker/tests/Test-AgentWorktrees.ps1` |
| `start-desired` | T-2442: start the app stack exactly as the desired-stack record says (`local-data\deploy-smoke\desired.json`; while no record exists yet: `last-good.txt` for every service), from the commit-tagged images: `Run-Docker.ps1 -Action up -Ref <sha8> -ReuseImages -NoBuild`, one run per commit (one commit = the whole stack as before; after a one-service hotfix two runs, each `-Service a,b`). Pre-flight first: every `marketmind/<service>:<sha8>` image it needs exists, otherwise `refused (T-2442 image pre-flight): missing ...`, exit 3, nothing started. Never a build. Under the one deploy lock. By hand inside the change freeze while the app stack runs it is refused (it would recreate services in session); `start` runs it with `-FromStart`; dry run of one commit: `Run-Docker.ps1 -Action up -Ref <sha8> -ReuseImages -NoBuild -DryRun` (`REFUSED: -NoBuild and missing ...` or `REUSE`). Stubbed test: `deploy/docker/tests/Test-DesiredStack.ps1` |
| `start` (or `morning`) `[-NoWait]` | T-2063: THE morning command (`deploy/docker/rest_cycle.py start`). Starts Ollama (ai-mode always), the production stack as the desired-stack record says (T-2442: `mm start-desired`, no build; allowed in the freeze because it starts the same images, the reason goes with it; refused with exit 3 while a deploy holds the deploy lock) and then the collector from its existing image (`-Action feed-up -StartOnly`: never a build, never a recreate of a running collector). T-2099: the host watchdog runs `mm start -NoWait` by itself from `deploy/ops.conf` MORNING_START on a session day (and after a PC restart, until that day's rest), never inside a deploy, logging each start / failed start in `rest-log.jsonl` and retrying with back-off. T-2883: when the stack is already up in that window (a deploy during the rest started it) the watchdog starts Ollama by itself if it does not answer on :11434 (ai-mode always; at most 3 tries 10 min apart, `ai_start` / `ai_started` / `ai_start_gave_up` rows); `mm start` also writes its local-AI outcome as an `ai_start` row. It waits up to 15 min until every tier-1 service is `(healthy)`, runs `settings_overview.py --verify-live --expect-sha <ideas' recorded sha>` (it compares ideas' `/version`) and `go_no_go.py --no-log`, prints `NEXT: log in to Kite: http://127.0.0.1:4000/system#kite`, then waits (up to 180 min) for ideas `/health` `zerodha: connected`, then for the contract facts (`FRESH`), runs the go/no-go again and prints the backtest results / version and last night's chain line. Exit 0 = GO. It removes the resting marker and records the newest closed session as "awake" (that session's catch-up chain never stops the stack). Fake-host test: `tests/ops/test_t2063_rest_and_morning_start.py` |
| `rest [session]` | T-2063: stop the production stack (`Run-Docker.ps1 -Action down`: both projects, the collector's first, containers only, volumes and images stay; never the PC) and the local AI (`taskkill` of `ollama app.exe` / `ollama.exe`) for the night; writes `local-data\docker\watchdog\resting` first (the watchdog then shows one "resting" row) and a `rest-log.jsonl` row. Refused inside the change freeze. Normally started by the watchdog once the after-close chain's summary is done (`deploy/ops.conf` `CHAIN_REST_ENABLED`, default 1). T-2442: refused while a deploy holds the deploy lock (the watchdog waits for it too). A deploy during the rest starts the app stack and clears the resting mark (see `deploy`). Morning: `start` |
| `rest-collector [session]` | T-2344: stop only the collector's project (`Run-Docker.ps1 -Action feed-down`) once its own after-close work is done: the day's tick tape compacted and every `collector: true` job of `core/config/batches.yaml` SUCCESS. The watchdog runs it by itself on today's verified session after the close; refused inside the change freeze (no override); a `rest-log.jsonl` row. T-2625: a `rest` or `rest-collector` that failed (e.g. the Run-Docker lock held by the after-close copy) or was refused by the deploy lock writes its outcome row, and the watchdog launches it again 5 min later, at most 6 times per session (`*_retry` / `*_gave_up` rows). The app stack still rests after the whole chain; `start` brings both up. Fake-host test: `tests/ops/test_t2063_rest_and_morning_start.py` |
| `dev up\|down [-Mirror] [-Debug]` | the local copy on http://localhost:3000 (T-1137; T-1575: the one local environment, `deploy/docker/environments.json`): own containers, data and images; Kite login refused; replay data, or `-Mirror` = production's live market data read-only. Never touches production; not refused in the change freeze, but a build waits for 15:45 (`docs/OPERATIONS.md`, "The local copy in the change freeze"). Prints its one URL; exit 1 when the stack did not come up. T-2440 `-Debug`: broker, ideas, trades and market-data start under debugpy (`deploy/docker/compose.dev-debug.yaml`; debugpy in the dev-only volume `marketmind-dev-debugpy`), debug ports 127.0.0.1:5678 ideas, 5679 broker, 5680 trades, 5681 market-data; then VS Code > Run and Debug > "Attach to ideas (local copy ...)". Production compose files never carry debugpy (`tests/ops/test_t2440_dev_debug.py`). `-Debug` (T-2440): the Python services run under debugpy on 127.0.0.1:5678-5681 (VS Code: Run and Debug > Attach to ...); production refuses it. |
| `hotfix <sha> <service> [-OwnerReason '<why>']` | the always-available light lane (T-1131, T-1253; the old order `<service> <sha>` still works): rules and changed-area selection in `scripts/hotfix_plan.py`, reduced gate `scripts/hotfix-check.sh` at nice 15 / ionice idle (Python parts, node, vitest and ops guards at once, then the wall-clock files one after the other; target under 90 s), then only that service, its post-deploy check, automatic rollback. **Refused** (waits for 15:45 + full gate): more than one service, a service other than the named one, `deploy/` / compose / Dockerfile, `package*.json` / `core/requirements/` / `pyproject.toml`, schema migrations (a `*migrat*` / `.sql` file or CREATE/ALTER/DROP TABLE in the diff), `core/config/` (risk limits, calendars, settings), shared MIA code, the capture services `collector` / `jobs` / `market-data` (T-2105: its minute Recorder), a changed source file no test reaches (web: every vitest file runs instead; no Playwright, no next build: T-2123). **T-2208 emergency path (owner 30 Oct):** `hotfix <sha> market-data -OwnerReason '<why>'` lets a market-data fix in during the freeze, only when its trading data is wrong and the owner gave the reason: the same checks for that one service (every other refusal stays: its own files only), then lane `emergency` in `deploy-log.tsv` with the check folder, the reason and the Windows user (`owner-reason.txt` in the evidence folder), the post-deploy check and the automatic rollback as always. market-data's minute Recorder misses the restart's minutes. Never `collector` (the collector, its own project: untouched) or `jobs`, reason or not; an empty reason is refused (`services.json` `emergency_hotfix`, `Get-MmEmergencyHotfix` in `deploy/docker/DeployEvidence.ps1`). Evidence: `local-data/deploy-smoke/hotfix/<stamp>-<sha8>-<service>/` (`plan.txt`, `gate.log`, `deploy.txt`) and `hotfix/log.tsv`. T-2442: the hotfix takes the deploy lock before its checks and sets only its service in the desired-stack record, so the morning start keeps it. Dry run of the checks only (WSL): `bash scripts/hotfix-check.sh <sha> <service>` |
| `ai on\|off\|status` | T-1258: depends on this host's ai-mode (`local-data\docker\ai-mode`, set once with `Run-Docker.ps1 -AiMode always\|on-demand`; unset = on-demand. T-1257: the AI app is the one news writer, no switch; an on-demand host writes news only while AI runs, and the local copy runs no writer (its stored news says "Stored news, not refreshed on the local copy")). **always** (this PC): `ai` runs with the stack (it writes the news, internet egress via `compose.ai-always.yaml`); `on` / `off` only load or unload the model in Ollama (`ai-router warm [--unload]`), never stop the container; `status` shows the container and whether a model is loaded (T-2668: and per model its share in VRAM, `100% GPU` or a `WARNING ... partly on main memory (N% GPU)` line; every AIAD request and warm load asks Ollama for all layers on the GPU, `num_gpu` 999, `AIAD_NUM_GPU` overrides, `auto` = Ollama decides; GET /v1/model carries the same `placement_warning`). **on-demand** (the T-1172 service): `on` / `off` start or stop only `ai` (compose profile `ai`; T-1225: its screens are the web app's AI tab) through `Run-Docker.ps1 -Action ai-on\|ai-off`, from the images the last full deploy built (never a build); `status` shows them. AI off is a normal state (exit 0); trading never waits on it. Any time, also in market hours. A deploy or rollback redeploys AI only if it is running. New 21 Oct: not yet run on the live PC. |
| (System › Services) **Restart…** on a failing service card | T-1519, not an `mm` verb: the button asks the host watchdog (POST `/api/ideas/system/restart` on ideas through the web write proxy, service token; one request file, no Docker in any container); the watchdog runs `docker restart marketmind-prod-<service>` on its next run under its own rules (services.json name; collector / jobs / ideas refused 08:15-15:45 IST on trading days without the in-session tick; `OWNER_RESTART_BUDGET` per hour, `deploy/ops.conf`) and writes `local-data\docker\watchdog
| (HTTP) `GET /ai/model`, `POST /ai/model/warm` | T-1221 / T-1271, the board's Start AI card (`/ai`), not an `mm` verb. Server :8000 relays to AIAD `GET /v1/model` / `POST /v1/model/warm` with the server's AIAD client token (capability `model/warm`). `GET` = model state `loaded\|idle\|loading\|unavailable` + `checked_at` (read-only; AIAD off = `unavailable`, never an error). `POST` (a write: the T-1190 service token, added by the web proxy) starts ONE background load in Ollama (the same load as `ai-router warm`; never starts or stops a container); 202 = started, 429 = one is running or one ran under a minute ago. The server sends MIA's calendar answer for today (`session_day`, `trading_day` from `core/shared/session.py`), so on an NSE holiday the model is kept only for the idle keep-alive (`AIAD_KEEP_ALIVE`, 30m), on a session day to the end the caller tells AIAD (`session_until`; else the end the watchdog told, G9). A start also clears today's `mm ai off` marker. Read from the PC through the web app (T-1575: the server publishes no port): `curl.exe -s http://127.0.0.1:4000/api/broker/ai/model`. Automatic: `deploy/docker/watchdog.py` loads the model with `ai-router warm --until <end>` on verified session days inside its warm window (the one hold rule over `AI_WARM_START`/`AI_WARM_END` = `CM_CAS.open-20m`/`FO.close+5m`: 08:55-15:45 IST on a regular day, 14:00-15:50 on Muhurat; G9) unless `mm ai off` ran today: off writes `local-data\docker\aiad-state\ai-manual-off` (the IST day) and the watchdog leaves the model off for the rest of that day's window; `mm ai on` or Start AI removes it. |

### Known problems (add a line whenever a command fails for an environment reason, and fix `mm.ps1` in the same commit)

| # | Symptom | Cause | Fix (in `mm.ps1`) |
|---|---|---|---|
| 1 | Deploy: "Could not unpack the committed MIA build context" / `tar: Cannot connect to D: resolve failed` | launched from Git Bash, Git's `tar` comes first on PATH and reads `D:` as a remote host | System32 first on PATH |
| 2 | Pipes, `$` or quotes vanish in `wsl.exe ... bash -c "..."` | PowerShell re-quotes the string | always run a script file in WSL |
| 3 | Run-Docker inside a PowerShell session stops at "Image ... Building" (NativeCommandError) | PowerShell 5.1 turns docker's stderr progress into errors | Run-Docker runs as a child `powershell.exe` |
| 4 | A PowerShell helper prints nothing and returns a wrong exit code | a function's output becomes its return value | progress goes to `Write-Host` / `Out-Host` |
| 5 | Message `"$sha: ..."` breaks parsing | `$name:` is read as a drive | write `${sha}:` |
| 6 | `cleanup-check.sh` from WSL lists Codex worktrees as stale | their gitdir paths are `D:/...`, invisible to WSL | run it from Windows Git Bash; never `git worktree prune` from WSL |
| 9 | bash: `cd: ...MarketMind
: No such file`, `trap: EXIT
: invalid signal` | a script saved by a Windows tool has CRLF line endings | every WSL script runs through `scripts/wsl-run.sh` (normalises to LF first); `.gitattributes` keeps code LF |
| 10 | After `wsl --shutdown` the app at 127.0.0.1:4000 refuses connections although every container is healthy | Docker Desktop stops forwarding published ports | restart the container (`docker restart marketmind-prod-web`); the watchdog now does it within a minute |
| 8 | `mm gate` refused on an NSE holiday morning | the runner checked weekdays only | it uses `deploy/docker/MarketHoursHold.ps1` (exchange calendar) |
| 7 | Test results gone after a long WSL run | WSL shuts down when idle and `/dev/shm` is lost | copy results to a Windows path inside the same run |
| 13 | Disk 97 % busy, CPUs half idle, tests crawl while several agents test at once (23 Oct) | every suite read straight from `/mnt/d` / `/mnt/c` goes through WSL's Windows-drive bridge (`wslservice` ~425 MB/s) | copy the tree to `/dev/shm` or `/var/tmp` (`git archive <sha> \| tar -x -C /var/tmp/x`, or tar without node_modules/.next), get node_modules from `nm_for` (`scripts/nm-cache.sh`, known problem 21; never link `/opt` by hand), run there, delete after. Single small test files from `/mnt/d` are fine |
| 14 | A deploy rolled back with "<svc> does not run marketmind/<svc>:<sha8>" although the deploy was fine (23 Oct, ai) | Docker's containerd store gives each build a new index id even for identical images; the check compared ids, not content | fixed (T-1550): `mm.ps1` compares image content with one coverage rule. Still: don't `docker stop` production containers by hand before a deploy |
| 15 | `mm ai off` to free memory, then the AI stays off for the rest of the day and deploys skip it | `mm ai off` writes today's manual-off marker on purpose | to free memory only, unload the model: `ollama stop <model>` (check with `ollama ps`); use `mm ai off` only when AI should stay off today |
| 16 | `scripts/collaboration-targeted-playwright.sh` exits "no targeted Playwright specs supplied" | it needs the spec paths after the client dir | pass them: `bash scripts/collaboration-targeted-playwright.sh "$PWD/core/web" tests/e2e/<spec>.spec.ts ...` (all: `$(cd core/web && ls tests/e2e/*.spec.ts)`) |
| 17 | A gate "passed" while suites failed (d37fdbf2, 23 Oct) | its work folder in shared `/tmp` was deleted mid-run by another gate / an old shared-tmp cleanup | fixed (T-1561): one gate at a time, own folder under `/var/tmp/marketmind-gate-runs`, missing result = FAIL. Clean up only with `bash scripts/run-gate.sh --cleanup` |
| 18 | `docker run -v marketmind-dev-...:/v ... ls /v` from Git Bash: `cannot access 'V:/'` (24 Oct, T-1595) | Git Bash (MSYS) rewrites container paths that start with `/` into Windows paths | run `docker run` / `docker exec` with container paths from PowerShell (or `MSYS_NO_PATHCONV=1`); `scripts\dev-replay-day.ps1` is PowerShell |
| 19 | Every git command on Windows fails "fatal: Invalid path '/mnt'" (25 Oct, twice) | a git command run from WSL inside a Windows worktree (`/mnt/d/MarketMind/.claude/worktrees/...`, e.g. `precheck.sh` run in place or `git worktree repair`) wrote `core.worktree = /mnt/...` into the SHARED `.git/config` | remove that line from `D:\MarketMind\.git\config`; never run git, precheck or the gate from WSL inside a worktree folder: use `scripts/collaboration-wsl-check.sh <objects> <sha> precheck.sh ...` (its own disposable repo) or a `git archive` Linux copy. T-1628: never export `GIT_DIR` / `GIT_WORK_TREE` to make WSL git work there either: test fixtures then re-init the real repo (core.worktree) and write its `[user]`. Ops tests and fixture scripts strip every `GIT_*` (`scripts/git_env.py`), and every gate/precheck ends `[FAIL] shared git config` when the shared config has a core.worktree or another user |
| 20 | `test_t229_dashboard` LF-endings test fails only in a Linux copy made with Windows `git archive` | Windows git writes CRLF for `text=auto` files in an archive (e.g. `core/web/lib/desk-logic/desk-model.js`) | make copies with `git -c core.eol=lf archive <sha>`; the gate's own copy (collaboration-wsl-check) is not affected |
| 12 | An agent says "No python on Windows" and edits by hand instead of running `scripts/tasks.py` or a test | `python3` on Windows is the Microsoft Store alias stub (`WindowsApps\python3.exe`), which runs nothing | on Windows always call `python` (Python 3.10, `C:\Users\utkar\AppData\Local\Programs\Python\Python310`) or `.venv-win\Scripts\python.exe`; never `python3`. Tests still run in WSL (`/opt/marketmind/mia/.venv/bin/python`) |
| 11 | A good deploy reports exit code 127 in Git Bash (255 / -1 in PowerShell) when Run-Docker.ps1 is called as `powershell.exe -Command "& ...; exit $LASTEXITCODE"` | not a missing command: `& docker ... \| Select-Object -First 1` cuts the pipe, so PowerShell 5.1 sets `$LASTEXITCODE = -1`, and the wrapper exits with it | Run-Docker.ps1 takes `@(& docker ...)[0]` and ends with `exit 0`; `mm.ps1` runs it with `-File` and was never affected; guard `tests/ops/test_t1468_native_exit_code.py` |
| 21 | Vitest `portfolio-xlsx.test.jsx` fails "expected 0.18.5 to match /^0\.20\./" outside any change (29 Oct, T-2135) | the shared WSL `/opt/marketmind/mia/web/node_modules` (a 15 Oct install, no provisioning script) has xlsx 0.18.5; the lock pins the SheetJS 0.20.3 tarball from cdn.sheetjs.com. Linking it by hand skips the lock check | never link `/opt/marketmind/mia/web/node_modules` by hand: `nm_for` (`scripts/nm-cache.sh`) checks the installed versions against the commit's lock (`node scripts/nm-check.cjs <lock> <node_modules>`, `[FAIL]` names each differing package) and otherwise uses a cached `npm ci` of the lock; one Vitest file runs through `scripts/collaboration-targeted.sh`. T-2290: every script (gates, hotfix check, smoke, perf probe, e2e node tests) calls `nm_for` with no default folder, so nothing needs `/opt/marketmind/mia/web/node_modules`; a `CLIENT_NM` override is checked against the lock first. T-2440: a new machine provisions WSL with `core/scripts/bootstrap-wsl.sh` (venvs, `/opt/node`, jq; never a web node_modules; `--dry-run` first) |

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
  and docs name them as they are. Inside the images the code root stays `/opt/mia` (`/opt/aiad` for ai) and every data
  mount target is unchanged.
- **WSL tests need `TMPDIR=/dev/shm`** (the WSL disk's fsync is slow; the orchestrator suite otherwise takes 25+ min).
  `/dev/shm` is RAM (about 6 GB) shared by every agent's copies and test runs: `guards.sh`, `impact-gate.sh` and
  `hotfix-check.sh` stop at once when their temp dir has less than `HEAVY_TMP_MIN_FREE_MB` (1024 MB, `scripts/heavy-run.sh`)
  free, naming the dir and its free MB, and each removes only the folders it made (T-2628). What fills it, read-only:
  `bash scripts/heavy-run.sh tmp-report /dev/shm` (WSL).
- **Nothing heavy 08:15-15:45 IST on trading days** (gate, builds, load tests share the WSL VM with the live stack).
- **One gate at a time, and no load tests during it:** timing tests fail under extra load.

## Backfill never-recorded 1-minute bars from Kite history (T-3187)

```powershell
# Owner, off-market only (the real run refuses 08:15-15:45 IST on a trading day; a run that reaches that window stops and the next run carries on). Needs the Kite login and this code released to jobs. Not while the after-close chain runs: it spends the same budget.
# 1. What it would do, no network, nothing written (6 Nov backup: 526 stocks + 348 Nov option contracts = 874 reads, about 6 minutes at 2.5 per second; the 6 Nov nightly fetch ran nearer 2 per second, so allow 8):
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m backtest.tools.fetch_minute_history --set both --dry-run"
# 2. The real run, resumable (ledger minute_history/backfill_ledger.json). --set non-fno or --set options alone; --from/--to change the span (default 26 Oct - 6 Nov 2026); --only A,B narrows:
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m backtest.tools.fetch_minute_history --set both"
# 3. How much came back, per session and class (no Kite call), into the reviews folder:
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m backtest.tools.backfill_coverage --out /tmp/backfill-coverage.txt"
docker cp marketmind-prod-jobs:/tmp/backfill-coverage.txt local-dataeviews6-11-07-backfill-coverage.txt
# Tests: core/backtest/tests/test_t3187_minute_backfill.py. Bid and ask quotes and expired contracts cannot be recovered from Kite history (the report says why, with the source).
```

## The measured spread table (T-3132)

```powershell
# Rebuild core/config/friction_table.json from an after-close copy (read-only; about 3 min, under 300 MB). Off-market only; the
# committed file changes the gate version, so it goes with a release.
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && ARROW_DEFAULT_MEMORY_POOL=system /opt/marketmind/mia/.venv/bin/python -m backtest.tools.friction_table --data /mnt/d/MarketMind/local-data/volume-backup/<date> --out config/friction_table.json'
```

## Tests (WSL, from PowerShell)

```powershell
# One Python test file or folder (MIA services); add -k NAME to pick tests
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t911_alert_service.py'
# Ops / Docker / policy tests (repository root)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops'
# T-1515 page speed: endpoint budgets (core/config/ui/perf-budget.json apiP95Ms / pages.desk.refreshP95Ms), the list
# reads encoded off the event loop, no config YAML re-parsed on a warm Desk refresh, the config caches
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t1515_endpoint_budget.py ideas/tests/test_t1515_config_cache.py'
# T-1549 backtest rebuild resumes after a jobs restart (byte-identical result); T-1568 ideas event-loop hot paths
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider backtest/tests/test_t1549_rebuild_resume.py ideas/tests/test_t1568_loop_stalls.py'
# T-1515: /news with AIAD off (deadline + retry window); the smoke's page timing (node tests, no live stack)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core/broker && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_t1515_news_aiad_down.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && PATH=/opt/node/bin:$PATH node --test scripts/page-timing.test.cjs'
# T-1515 mocked page-load budget spec: core/web/tests/e2e/t1515-page-load-budget.spec.ts (run it with the targeted
# Playwright runner in an isolated Linux copy, "T-1434" bullet below; the gate's client e2e runs it too)
# T-3141 an index reaches ideas with no volume, from every source; T-3142 the session answer names the open the live candle anchors on (web Vitest file tests/t3142-live-candle-session.test.js)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3141_index_no_volume.py ideas/tests/test_t3142_session_answer_open.py'
# T-3177 Trades against Kite's book: open figure, sold lots in words, the session named, the check on what Kite shows now (web Vitest file tests/t3180-kite-book-basis.test.js; broker tests/test_broker_positions.py)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider trades/tests/test_t3180_kite_book_basis.py'
# T-3144 My strategy live alerts: config, closed candles, Muhurat anchor, route, three-sided day (web Vitest file tests/t3144-my-strategy.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3144_my_strategies.py'
# T-3148 an index card reads its bars and levels; T-3149 every resampler and bar clock anchors on the day's real open, Kite's special-session grid is reported. Sunday check: after 14:35 on 8 Nov open a 15-minute NIFTY chart, then read `session_grid` in market-data's /health (`historical_cache.session_grid`) or its log line `session_grid day=... verdict=`: ON_SESSION_OPEN = Kite anchors on 14:20, OFF_SESSION_OPEN = it does not (bars are kept as Kite sends them, not stored while forming)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t3148_index_card_bars.py ideas/tests/test_t3149_session_grid.py market_data/tests/test_t3149_special_session_grid.py'
# T-3111 alert truth: liquidity alerts on open legs only, a failed read never opens one, real hold words, history acks through the alert, stored Desk verdicts and the day's story (web Vitest file tests/t3111-delivery.test.js)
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
# T-2509 Desk / header backend: Kite margin calculation (broker), sizing margin, Room today, header readiness / data,
# next-session events, the Dashboard's desk_action; the guard on the one Kite calculation is tests/ops/test_t2498_no_order_path.py
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider broker/tests/test_t2509_order_margin_route.py ideas/tests/test_t2509_size_margin.py ideas/tests/test_t2509_room_today.py ideas/tests/test_t2509_header_facts.py ideas/tests/test_t2509_events_next.py ideas/tests/test_t2128_dashboard_view.py'
# T-586 follow-up / T-1565 (one poller per browser, list deltas): the server deltas, the Desk's conditional GET + bridge,
# the web data hub (Vitest, "One client unit-test file" bullet below: tests/t586-data-hub.test.js) and the mocked browser
# spec core/web/tests/e2e/t586-one-poller.spec.ts (targeted Playwright runner, as T-1515's)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t1565_list_deltas.py ideas/tests/test_t1564_read_etags.py'
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && for f in tests/test_t586_desk_push.js tests/test_t1565_desk_delta.js tests/test_desk_poll.js; do /opt/node/bin/node --test $f || exit 1; done'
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
# Desk / dashboard JS unit tests
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && /opt/node/bin/node tests/test_t911_alert_ids.js'
# Test tiers (T-2123, docs/PROCESS.md 5b): while developing run ONLY the targeted tests above (one file, one Vitest
# file); a push to develop runs scripts/dev-gate.sh (architecture lane + syntax); every deploy needs the change-impact
# gate (mm gate); the full suite runs nightly as a report (mm nightly). Precheck = one area of the full suite (T-1531: `release-gate.sh --area <area>`;
# all = the full gate), for a release candidate, not every push: client = vitest, next build, client e2e, dashboard JS,
# node --test (core/tests, tests/e2e/*.test.cjs); python = every core/ and ai/ pytest suite
# incl. backtest; ops = tests/ops, shell tests, Windows deploy-script tests (powershell.exe through WSL interop), the
# Docker context check; ops/all also run cleanup-check.sh
wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/wsl-run.sh /mnt/d/MarketMind/scripts/precheck.sh ops
# The FULL suite on HEAD (the nightly report's run, about 5 min; evidence in local-data/gate-logs/<sha>; the release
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
# scripts/market_hours_guard.py, the same calendar rule as `mm gate`); no override (T-1773): an urgent fix
# inside the freeze goes through `scripts/mm.ps1 hotfix <sha> <service>`. Single test files are never refused.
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
  `/dev/shm/vt/core/web` without its Windows `node_modules` (`tar -C /mnt/d/MarketMind/core/web --exclude=./node_modules
  --exclude=./.next -cf - . | tar -C /dev/shm/vt/core/web -xf -`) and `core/config` beside it (`/dev/shm/vt/core/config`;
  the client imports `../../config/ui/*.json`: without it every chart file fails "Failed to load url"), then
  `PATH=/opt/node/bin:$PATH bash /mnt/d/MarketMind/scripts/collaboration-targeted.sh /dev/shm/vt/core/web tests/<file>.test.js` (it links node_modules that
  match the lock, known problem 21) and delete the copy.
- **T-1434 Backtest sample wording (verified 23 Oct; WSL, isolated Linux source copy, `core/web`):**
  `./node_modules/.bin/vitest run tests/t1403-page-screens.test.js --maxWorkers=2 --minWorkers=1`.
  The old `vitest run components/backtesting` filter selects no tests. For the mocked browser checks, from the
  Linux copy's repository root run `CI=1 PW_WORKERS=2 TMPDIR=/var/tmp nice -n 10 bash scripts/collaboration-targeted-playwright.sh "$PWD/core/web" tests/e2e/t1434-paper-sample-wording.spec.ts tests/e2e/t1394-backtest.spec.ts`.
  The Desk's shared logic is inside the web app (`core/web/lib/desk-logic`, T-1745); `core/web` and `core/config` are enough.
  The runner builds with dead backend ports and uses the browser test safety net; no live-service checks.
- **The Desk's browser checks (T-1645):** the client Playwright specs `core/web/tests/e2e/*react-desk*.spec.ts` and
  `t1645-*.spec.ts`, run with the targeted Playwright runner
  (T-1434 bullet above) on the Desk's SIMULATED fixture `tests/e2e/desk-fixture.cjs`.
- **Cleanup check (part of done, owner 18 Oct):** `bash scripts/cleanup-check.sh` (Git Bash or WSL) fails on untracked files,
  leftover `scripts/.tmp_*`, stale worktree records and merged local branches; `scripts/precheck.sh ops|all` runs it.
- The gate's verdict line is `RELEASE GATE PASSED for <sha>` or `RELEASE GATE FAILED ... — do not push`; `mm deploy` reads it (T-1488).
- The checkout has CRLF line endings: `test_t229` (LF endings) fails when run from `/mnt/d`, but passes inside the gate.

## Board (Git Bash or PowerShell, repository root)

```bash
python scripts/tasks.py add --owner Claude --title "..." --details "what, files, acceptance, test"
python scripts/tasks.py update T-123 --status "IN REVIEW; <sha> ..."
python -X utf8 scripts/tasks.py show T-123
python -X utf8 scripts/tasks.py list --owner Codex
python scripts/tasks.py export --check
python scripts/tasks.py update T-123 --check '{"kind":"http","path":"/api/ideas/status","json":"status","expect":"== ready"}'
python -X utf8 scripts/live_checks.py run [--record] [--any-time]
```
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
# Deploy only through scripts\mm.ps1 (deploy / hotfix / rollback): they check the evidence, run the post-deploy check and roll back.
# All services from new images, at the exact gated commit
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <sha>
# Only one service (e.g. keep the jobs service running a backtest)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\mm.ps1 deploy <sha> ideas
# T-1487: in the change freeze (08:15-15:45 IST, trading days) Run-Docker.ps1 refuses any -Service up unless
# scripts\mm.ps1 hotfix passes its PASSED evidence for that SHA and service, or it is a -ReuseImages rollback to a
# smoke-passed commit; -AllowInSession (owner emergency) needs -Reason '<why>', which deploy-log.tsv keeps.
# Stop production (keeps its data; start it again with a deploy). Only outside 08:15-15:45 IST on trading days
powershell -ExecutionPolicy Bypass -Command "& 'D:\MarketMind\deploy\docker\Run-Docker.ps1' -Action down"
# State of the stack
docker ps --format "{{.Names}} {{.Status}}"
# Morning go/no-go (T-1211; read-only: Docker health + the web origin 4000; exit 0 GO, 1 NO-GO; holidays skip; result in
# local-data\docker\orchestrator-state\morning-check, shown on the Desk pre-market checklist). Add --any-day on a holiday.
.\.venv-win\Scripts\python.exe scripts\go_no_go.py
# Schedule it Mon-Fri 08:30 IST (once per machine; -Remove unregisters)
powershell -ExecutionPolicy Bypass -File deploy\docker\Install-MorningCheck.ps1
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
- A full deploy builds the AI image too; it starts it always on an ai-mode always host (T-1258), else only if AI is already running (T-1172, compose profile `ai`). After the up, `mm deploy|rollback|hotfix` check that every service that rule covers (`Get-MmDeployServices`, `deploy/docker/DeployImages.ps1`; one service for a hotfix) runs and runs `marketmind/<service>:<sha8>` by image content (T-1550: the platform manifest that compose compares, `docker image inspect --platform linux/amd64`, not the per-build OCI index id, which changes on every rebuild of an unchanged image); otherwise NOT DEPLOYED and the rollback.
- T-2442: what runs is `local-data\deploy-smoke\desired.json` (per service), written only by `mm deploy|rollback|hotfix`;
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
# T-1257 one-time copy of the server's stored headlines into AIAD (after the server+ai images of this release are deployed;
# outside market hours; from PowerShell through cmd /c - a PowerShell 5.1 pipe re-encodes the stream). Idempotent; never deletes the source.
#   cmd /c "docker exec marketmind-prod-broker python -m src.services.news_history_export | docker exec -i marketmind-prod-ai ai-router news archive-import -"
#   cmd /c "docker exec marketmind-prod-broker python -m src.services.news_history_export | docker exec -i marketmind-prod-ai ai-router news archive-import --verify-only -"
# Keep the verify JSON (per-date counts, both hashes, parity) as the owner's evidence before the server collector and news.db are retired.
# The external-disk copy: the newest verified backup (nightly snapshot with DRILL_OK, or after-close copy) to another
# drive, SHA-256 checked there, newest 2 kept (-Keep). Stops nothing. Exit 2 = drive not attached. Double-click
# Backup-MarketMind-Data.cmd does the same. -Verify <folder> re-checks a copy
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Copy-BackupToDrive.ps1 -Target E:\MarketMind-Backups
# T-3026: give freed space in the Docker and WSL disk files back to D: (nothing inside them is deleted). PowerShell as administrator, stack at rest; refuses otherwise. -DryRun prints sizes. Start again: scripts\mm.ps1 start
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Compact-Disks.ps1
# Run one by hand (-Force: outside its window). Results: local-data\volume-backup\copies.jsonl (+ watchdog incidents on failure)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Volume-Copy.ps1 -Mode safety -Force
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Volume-Copy.ps1 -Mode after-close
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
server's journal; writes the 0600 plan under `/var/lib/mia/tracker/repairs`), then apply (SQLite backup in the same
folder first, one transaction, re-read and verified; a second apply changes nothing):

```powershell
docker exec marketmind-prod-trades python -m trades.holdings_sale_repair --record <id> --holding-average <price>
docker exec marketmind-prod-trades python -m trades.holdings_sale_repair --apply --plan /var/lib/mia/tracker/repairs/<plan>.json
```

## Release (owner merges)

1. Commit by explicit path. `git push origin develop` from **PowerShell** (runs the syntax-only dev gate).
2. Full gate passed on that SHA -> deploy it (above) -> live check.
3. The owner opens and merges the develop -> main pull request on GitHub (`gh` is not signed in on this PC).
4. After the merge: `git fetch origin; git merge --ff-only origin/main; git push origin develop` keeps develop level with main.

## After-close chain (T-2063; jobs container)

```powershell
# the chain's summary for a session, printed, nothing written (read-only)
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.chain --session <YYYY-MM-DD> --print"
# the chain in its order (night-hold = the heavy jobs; after day_bars_final = waits for the day candles, ~16:05)
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli list"
```
```powershell
# targeted tests: chain order, a failure continues, the kept-later wait, no chain on a non-trading day, Muhurat, summary
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider jobs/tests/test_t2063_after_close_chain.py jobs/tests/test_t978_night_schedule.py'
# the night rest and the morning start (fake host)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops/test_t2063_rest_and_morning_start.py tests/ops/test_t2442_desired_stack.py'
# T-2442: the desired-stack record, the deploy lock and the image pre-flight (stubbed; Windows PowerShell)
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-DesiredStack.ps1
```

## Backtest (jobs container; never during market hours)

```powershell
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job backtest_run --force-session <YYYY-MM-DD>"
```
- Regime report (T-2246, read-only on the cache; after a finished run): `python -m backtest.core.regime_report`
  in the jobs container (`--regime-source daily` = the rows' own daily trend, fast; `--since <YYYY-MM-DD>` = a fresh
  holdout; `--format json`). Before the jobs image carries the module, pipe it in (PowerShell, nothing is copied):
  `Get-Content -Raw core\backtest\core\regime_report.py | docker exec -i marketmind-prod-jobs sh -c "cd /opt/mia && python - --out /tmp/t2246" > regime_report.md`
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
  The same on screen: Backtest > Test a setup, a job in the jobs service (`backtest.setup_runs`), off-market only.
  T-3165 the owner's index rule on closed day and week trends (Windows `.venv-win` python, `PYTHONPATH=core`, from `core/`; read-only on a copy, no holdout; about 10 min, one process): `python -m backtest.tools.owner_method_study --data <copy> --work <dir> --index-rule --existing <owner-method-test.json> --out j --txt t [--record] [--shuffles 200]`.
  T-3146 tuning the named setups for a stable region (Windows `.venv-win` python, `PYTHONPATH=core`, from `core/`; read-only on a copy, no holdout; rows about 15 min on 4 processes, each tuning minutes): `python -m backtest.tools.setup_tuning --rows --data <copy> --work <dir> --shard k/n`, `--tune N --work <dir>`, `--watchlists`, `--cost-check`, `--report --work <dir> --out j --txt t [--summary s] [--record]`; `--layer-a --data <copy>` (recorded premiums) needs pyarrow: WSL. T-3121's `setup_search --friction config/friction_table.json` now reads the measured table. Tests: `backtest/tests/test_t3146_setup_tuning.py`.
  Tests: `backtest/tests/test_t3103_alert_filter.py`, `backtest/tests/test_t3103_setup_test.py`, `backtest/tests/test_t3125_named_setups.py`, `backtest/tests/test_t3129_idea_chart.py`; web `tests/t3103-setup-test.test.jsx`, `tests/t3125-named-setups.test.jsx` ("One client unit-test file" bullet).
  Named setups (T-3125): the one list is `core/config/my_strategies.yaml`; to refresh a card's figures and tuning notes, edit `core/backtest/setup_cards.json` (by id, read as saved, no recompute). Tries of a setup: `tries.jsonl` in the jobs run folder volume, per setup (T-3123).
  T-2737 owner-pattern study (pre-registration `backtest/studies/t2737_owner_pattern_preregistration.json`; ~1 min,
  one process, on the nightly volume copy as `MIA_BACKTEST_DATA_DIR` with the Windows `.venv-win` python,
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
  (`cd /opt/mia && python -m ...`): `backtest.core.certify approve FAMILY SIDE --ref REFERENCE` binds the approval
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
# The evening job (batches.yaml budget_report, 16:45); re-run one session. Report (T-1640, the jobs volume): /var/lib/mia/jobs/budget_reports/budget-<date>.json in marketmind-prod-jobs
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job budget_report --force-session <YYYY-MM-DD>"
# Tests (WSL)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t491_budget_report.py'
```

## Tomorrow's watchlist (T-2771: RESEARCH list for the next session from the stored closes, read-only inputs, no Kite call)

```powershell
# One-off right after a deploy (no list yet for the next session): build it from the newest stored close (e.g. Wed 4 Nov
# -> the list for Thu 5 Nov). Idempotent: an existing list is kept; --force rebuilds; --session YYYY-MM-DD picks the close
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m ideas.tomorrow_watchlist build"
# What the premarket plan will serve (Morning brief, Desk before 09:15, Dashboard); the GIFT NIFTY gap is added at read time
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m ideas.tomorrow_watchlist show"
# The after-close job (batches.yaml tomorrow_watchlist, after outcome_records): fired record of that session's list + the next list
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job tomorrow_watchlist --force-session <YYYY-MM-DD>"
# The evening stream list (batches.yaml evening_stream_list): tomorrow's stream stocks for the collector, with why each is on it
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job evening_stream_list --force-session <YYYY-MM-DD>"
# Tests (WSL; Vitest of the card: "One client unit-test file" bullet, tests/t2771-tomorrow-watchlist.test.jsx)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests/test_t2771_tomorrow_watchlist.py'
```

## Jobs-owned volume (T-1640: jobs writes only jobs-state; ideas and market-data read it read-only)

```powershell
# What the one-time copy at the first jobs start did (sources, sizes, verified); it never deletes the old files
docker exec marketmind-prod-jobs sh -c "cat /var/lib/mia/jobs/moved-T-1640.json"
# Run the same copy by hand (idempotent: copies only what is missing, never overwrites, exit 1 = a copy failed)
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.store_move"
# Tests (WSL)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider jobs/tests/test_t1640_store_move.py ../tests/ops/test_t1640_jobs_state_volume.py ../tests/ops/architecture/test_store_mounts.py'
```

## Alert review (T-1343: nightly flaw tags, read-only inputs, no Kite call)

```powershell
# The nightly job (batches.yaml alert_review, 16:45 after paper_ledger); re-run one session
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m jobs.cli run --job alert_review --force-session <YYYY-MM-DD>"
# Tests (WSL)
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/dev/shm /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ideas/tests -k alert_review'
```
- CLI: `python -m ideas.alert_review --session YYYY-MM-DD [--db D] [--ledger L] [--minute-dir M] [--tapes ROOT ...]
  [--tracker-url U | --no-tracker | --trades-file F] [--from-outcomes] [--allow-missing-bars] [--json OUT]`. DEFERRED
  (not a failure) while the session's paper-ledger run or archived 1-minute bars are missing. A live check runs it on
  read-only copies (sqlite3 backup API) in `/dev/shm`, never on the live files.
- Read: `GET /api/ideas/alert-review/board?weeks=1` (Desk Review > "Alert flaws & tuning").

## Test a day (T-1383 sandbox: the live idea lanes over one recorded session, SIMULATED, no Kite / network / orders)

T-3101: the after-close chain's job `test_day_run` runs each trading day by itself (`python -m backtest.sandbox.day_runs
daily --session <YYYY-MM-DD>`, about 27 min a day; plus one recent recorded day with no run); it fails the job with its
reason on a failed or refused day. Tests: `backtest/tests/test_t3101_test_day_daily.py`.

```powershell
# One recorded day from its after-close volume backup (default --source local-data/volume-backup/<date>); refused
# 08:15-15:45 IST on trading days (CPU-heavy, ~1 h for a full day, ~0.8 GB RAM); output on the WSL disk, never a live volume
wsl.exe -d Ubuntu-22.04 -u root -- bash -c 'cd /mnt/d/MarketMind/core && TMPDIR=/var/tmp /opt/marketmind/mia/.venv/bin/python -m backtest.sandbox.run_day --date 2026-10-22 --out /var/tmp/test-a-day/2026-10-22-a'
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
docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m backtest.tools.option_bar_shadow --session 2026-10-29 --out /tmp/option_bar_shadow"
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
# Docker build cache down to the 10 GB cap (T-2315; keeps recent layers and the pip/npm caches, so the next deploy stays
# quick). Never `docker builder prune -a` / without a limit: that drops the dependency caches too
docker builder prune -f --max-used-space 10gb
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
