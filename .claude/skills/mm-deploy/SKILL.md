---
name: mm-deploy
description: Release and deploy MarketMind to the live Docker stack (full deploy, one-service hotfix, rollback, develop->main PR). Use whenever code is about to reach Docker or a deploy or smoke failed.
---

# Deploy and hotfix

Commands: `docs/COMMANDS.md` ("Start here: scripts/mm.ps1", "Deploy", "Release"). Always through `scripts/mm.ps1`.

## Before
1. Clock and calendar: 08:15-15:45 IST on a trading day is the freeze. Only the hotfix lane runs then (one service,
   small diff; `mm.ps1 hotfix <sha> <service>` refuses the rest). Nights and weekends are open.
2. Gate rule: trading days need the full gate on the exact SHA (`mm.ps1 gate`). Weekend and off-market, the owner's
   current instruction (memory "weekend gates off") allows the targeted tests of what changed instead. Check memory
   for the latest rule before deciding.
3. The SHA is committed on `develop`, the board rows are updated, and `bash scripts/cleanup-check.sh` passes.

## Deploy
4. `scripts\mm.ps1 deploy <sha> [service]` from PowerShell. It builds, deploys, runs the post-deploy smoke and rolls
   back to the last good SHA on a failed smoke. Never patch a live container.
5. After a `decisions` deploy, read `curl.exe -s http://127.0.0.1:4000/mia-backend/orchestrator/api/orchestrator/ideas/status`
   (through the web app; no service publishes a port): `error` must be null, `fast_pass_failures` 0 and `card_errors`
   empty (the cards the last pass failed to build, by symbol and stage). After any deploy, `docker ps`
   shows every container healthy; then run `mm-live-check` for the shipped tickets.
6. Failure: read `local-data/deploy-smoke/deploy-log.tsv` (one row per attempt) and that attempt's folder
   `local-data/deploy-smoke/<UTC stamp>-<sha8>/` (`attempt.txt`, `result.json`, screenshots; never overwritten) first; `mm.ps1 rollback -DryRun` shows what a
   rollback would reuse. Unknown cause: ask a fresh expert agent with the raw logs.

## Release
7. `git push origin develop` from PowerShell (never `--no-verify`). Raise the develop -> main pull request; the owner
   merges it. Only `main` and `develop` are pushed; never `product-review-2026-10` or agent branches.
8. Tell the owner in plain words what shipped, what was verified live and what waits for a market session.
