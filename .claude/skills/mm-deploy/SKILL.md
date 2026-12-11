---
name: mm-deploy
description: Release and deploy MarketMind to the live Docker stack (deploy at any time, in-session deploy of the changed services, rollback, develop->main PR). Use whenever code is about to reach Docker or a deploy or smoke failed.
---

# Deploy

Commands: `docs/COMMANDS.md` ("Start here: scripts/mm.ps1", "Deploy", "Release"). Always through `scripts/mm.ps1`.

## Before
1. No hold on deploys (owner 11 Dec 2026, `deploy/ops.conf` DEPLOY_SESSION_HOLD=0): `mm.ps1 deploy <sha>` and
   `mm.ps1 deploy collector <sha>` run at any time. In market hours say first what pauses: an ideas restart stops the
   Ideas page and alerts for about a minute; a collector restart loses the ticks of the time it is down.
2. Gate rule: every deploy needs the change-impact gate on the exact SHA (`mm.ps1 gate`; low priority in session, never
   the full suite there). Check memory for the latest owner rule before deciding.
3. The SHA is committed on `develop`, the board rows are updated, and `bash scripts/cleanup-check.sh` passes.

## Deploy
4. `scripts\mm.ps1 deploy <sha> [service ...]` from PowerShell. It builds only what changed, restarts only what the
   change reaches, runs the post-deploy check and rolls the restarted services back on a failed check. Never patch a
   live container. A deploy that waited 30 min for the Docker lock says it never started (no rollback); run it again,
   or with `-WaitMinutes 60`.
5. After an `ideas` deploy, read `curl.exe -s http://127.0.0.1:4000/api/ideas/list/status`
   (through the web app; no service publishes a port): `error` must be null, `fast_pass_failures` 0 and `card_errors`
   empty (the cards the last pass failed to build, by symbol and stage). After any deploy, `docker ps`
   shows every container healthy; then run `mm-live-check` for the shipped tickets.
6. Failure: read `local-data/deploy-smoke/deploy-log.tsv` (one row per attempt) and that attempt's folder
   `local-data/deploy-smoke/<UTC stamp>-<sha8>/` (`attempt.txt`, `result.json`; never overwritten) first; `mm.ps1 rollback -DryRun` shows what a
   rollback would reuse. Unknown cause: ask a fresh expert agent with the raw logs.

## Release
7. `scripts\mm.ps1 release <sha>` (gate, deploy app, deploy collector when its window allows, push develop, PR), or
   `git push origin develop` from PowerShell (never `--no-verify`) and the develop -> main pull request; the owner
   merges it. Only `main` and `develop` are pushed.
8. Tell the owner in plain words what shipped, what was verified live and what waits for a market session.
