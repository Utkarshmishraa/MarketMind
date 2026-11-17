---
name: mm-deploy
description: Release and deploy MarketMind to the live Docker stack (deploy at any time, in-session deploy of the changed services, rollback, develop->main PR). Use whenever code is about to reach Docker or a deploy or smoke failed.
---

# Deploy

Commands: `docs/COMMANDS.md` ("Start here: scripts/mm.ps1", "Deploy", "Release"). Always through `scripts/mm.ps1`.

## Before
1. Clock and calendar (owner 17 Nov 2026, T-3802: only the collector deploy is blocked in market hours): a gated
   `mm.ps1 deploy <sha>` runs at any time. Inside the session hold (08:15-15:45 IST on a trading day) it restarts only
   the app services the change reaches and prints which restart and which keep running; market-data only with the
   owner's written reason (`-OwnerReason '<why>'`); the collector waits for `mm.ps1 deploy collector <sha>` after the
   session. An ideas restart pauses the Desk and alerts for about a minute: say so before deploying it in session.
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
