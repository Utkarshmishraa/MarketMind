# Handover: Claude → Codex, 18 Oct 2026

Claude is near its usage limit. Codex takes care of the system until Claude is back. All rules in `CLAUDE.md` still apply
(no orders, no secrets, SHADOW, Telegram OFF, freeze 08:15-15:45 IST on trading days, never `--no-verify`, ticket first,
DONE needs the owner).

## Where things stand

- **Live (Docker, 127.0.0.1:3300):** commit 540ed821 (+ Tracker at 89825e7a). Backtest results current (rebuilt 18 Oct 01:01).
- **GitHub main:** f6caa1fc (PR #67).
- **develop (local, ahead of main):** your footer/tab fixes, the one alert service (T-911), loop incidents + snapshot
  guard (T-1002/T-989), gate builds Docker images (T-979), the staged-ideas study (T-869, docs only), and three
  test-root-cause fixes (T-979 credential helper, T-565 per-thread count, T-994 limiter spacing). Last gate on e1899b35
  passed everything except T-994, now fixed in e3caf043. A full gate on the develop tip was started by Claude.

## Releasing what is on develop (only if the gate passed)

Run outside the freeze, in WSL as root:

```bash
cd /mnt/d/MarketMind && PATH=/opt/node/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin TMPDIR=/dev/shm bash scripts/release-gate.sh
```

1. The gate must end with `RELEASE GATE PASSED for <sha>`. If not, fix the root cause (see below); never weaken a test.
2. `git push origin develop`, then open the PR: `gh pr create --base main --head develop`. The owner merges.
3. Deploy that exact gated SHA from new images (PowerShell):
   `powershell -ExecutionPolicy Bypass -Command "& 'D:\MarketMind\deploy\docker\Run-Docker.ps1' -Action up -Ref <sha>"`
   No unverified build reaches Docker (owner, 17 Oct).
4. Check the app at 127.0.0.1:3300 (Desk, Ideas, alerts list, System page) and `docker ps` shows all services healthy.

## If something breaks

| Symptom | First check | Likely fix |
|---|---|---|
| Alerts missing / doubled after deploy | `GET /api/orchestrator/alerts` and `/monitor` `alerts` | New alert service (`mia/orchestrator/alerts/`). Tests: `pytest mia/orchestrator/tests/test_t911_alert_service.py`. Roll back by deploying the previous SHA (540ed821) with `-Ref`; do not patch live. |
| "Backtest results stale" warning | Nightly job ran? (01:30-04:30 window) | Rerun: `docker exec marketmind-local-scheduler-1 sh -c "cd /opt/mia && python -m batch_scheduler.cli run --job backtest_run --force-session <session>"` (about 20 min). Never during market hours. |
| A background loop keeps failing | System page incident WORKER_FAILING | Read the service log in `docker logs`; the incident clears itself on recovery. |
| Gate fails on `docker images` | `docker-images.log` in the gate logs | Usually a missing COPY in `deploy/docker/compose.yaml`. |
| Gate fails on a timing test | Rerun once to see if it repeats | If it repeats, ticket it RECURRING and find the cause; no sleeps or looser floors. |
| Kite logged out | Live machine only | Owner logs in again; never log in to Kite from a dev machine. |

## Rules for this period

- Don't change the same files twice in a row without merging first. You own `mia/athena/app/client/` and its tests.
  If you must touch services (Python, `tests/e2e/desk-v2-*`, the route ledger, `settings_registry.yaml`, migrations),
  write the ticket and keep the change small.
- Every change gets a ticket via `python scripts/tasks.py add|update`; commit `docs/board.json` + `docs/BOARD.md` with it.
- Run `scripts/precheck.sh all` before every push.

## Next work (your queue, in order)

One System page (T-985); Charts/News/Backtest with paper results (T-984, display cards on mocked data); living
Development page (T-987); own-trade wording replacing HOLD (T-982). Claude-side backlog waits for Claude.
