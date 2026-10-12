# Windows data ownership and market streaming plan

Updated 13 Oct 2026. This document records the intended single-host architecture, the current implementation, and
the remaining migration work before WSL can be removed.

## Data ownership

The Windows checkout owns persistent application data at
`C:\DONOTDELETE\MarketMind\local-data\`. This path is Git-ignored. Docker containers are replaceable processes:
they read and write host bind mounts, and must not own durable market data in container layers or Docker-managed
named volumes. The Windows Docker runner creates the local directories and exports their path as
`MARKETMIND_DATA_ROOT`; `deploy/docker/compose.yaml` binds every service's persistent path below that root.

| Host directory | Container path | Owner / contents |
|---|---|---|
| `local-data/docker/athena-state` | `/opt/mia/athena/app/ai/data` | Athena database, news/cache data and server-side Kite configuration |
| `local-data/docker/athena-candles` | `/opt/mia/athena/data` | Historical candles, holdings snapshots and related Athena files |
| `local-data/docker/insight-session` | `/var/lib/mia/insight-session` | Shared Kite session file; writable by Athena and read-only in Insight Data |
| `local-data/docker/orchestrator-state` | `/var/lib/mia/orchestrator` | Orchestrator databases and decision evidence |
| `local-data/docker/tracker-state` | `/var/lib/mia/tracker` | Tracker database |
| `local-data/docker/insight-data-state` | `/var/lib/mia/insight-data` | Option-chain snapshots and instrument catalogue cache |
| `local-data/docker/replay-data` | `/opt/mia/replay_lab/data` | Kite historical candles, backtest/replay datasets, live-session evidence and signal spool |
| `local-data/docker/client-cache` | `/app/.next/cache` | Disposable Next.js build cache (safe to recreate) |

`local-data/` can contain a Kite API key, API secret and session token. It must remain ignored by Git, excluded from
Docker build contexts and backups shared outside the owner's machine, and must never be printed by migration or health
checks. Keep secret session files separate from non-secret market history where practical. Back up the host directory
to a second local disk or encrypted removable storage; Docker image and container lifecycle must not delete it.

## Migration status and source inventory

On 13 Oct 2026, the Ubuntu-22.04 WSL instance was found running the existing systemd stack. Its persistent app data
includes (sizes are source file sizes, not a promise that every file remains current):

- `/opt/marketmind/mia/orchestrator/data/`: `orchestrator.sqlite3` (~762 MB), `orchestrator-evidence.sqlite3`
  (~349 MB), and `orchestrator-observability.sqlite3` (~575 MB).
- `/opt/marketmind/mia/trade_tracker/data/tracker.sqlite3` (~12 MB).
- `/opt/marketmind/mia/athena/data/news.db` (~362 MB), plus historical candles under
  `/opt/marketmind/mia/athena/data/zerodha/`.
- `/opt/marketmind/mia/replay_lab/data/`: backtest trades (~403 MB), gate database (~70 MB), VIX history, replay
  state and dated recorder sessions.
- `/var/lib/mia/insight-data/`: snapshot database (~90 MB) and dated NSE/NFO instrument catalogue CSV files.
- `/var/lib/mia/study/`, `/var/lib/mia/db-backups/`, `/var/lib/mia/state-backups/`, and `/var/lib/aiad/` contain
  dated study snapshots, prior SQLite backups and AIAD state. Preserve them as history, including redundant copies.

The running WSL services included Athena, Client, Orchestrator, Tracker, Insight Data, Insight UI, the Kite WebSocket
collector, and AIAD API/Web. WSL timers also cover ingestion, after-close batches, backups, recorder and watchdog work.
The Windows Compose stack now includes the Kite WebSocket collector on the private backend network, but still does
not replace the Insight UI, AIAD or WSL scheduled jobs. A data copy by itself is not a safe full WSL retirement:
first move those service responsibilities to Windows/Docker or explicitly retire them, then verify the app against the
migrated state.

Migration snapshot recorded 13 Oct 2026: with WSL writers stopped, the selected WSL application-data roots were
archived to `local-data/migration/wsl-app-data-20261013.tar` and extracted under
`local-data/migration/wsl-snapshot/`. The archive excludes `.env*`, key, PEM, and session files. The source-to-snapshot
comparison checked 23,462 files / 12,289,594,113 bytes with zero SHA-256 mismatches. The active Docker bind-mount
folders under `local-data/docker/` have been populated from the existing Docker-local state plus the verified WSL
market/history databases; the historical `athena/data/news.db` is copied to the configured Athena `DB_PATH`. All 10
SQLite databases in the active data root passed read-only `PRAGMA integrity_check`. The original WSL data has not been
deleted. The Docker stack still needs to read this state successfully, and the owner needs to verify Kite and
historical charts before the WSL copy can be removed. Keep the C: archive as the recovery copy through a full market-day
check. Never copy or publish raw secrets into logs or Git.

Docker validation on 13 Oct: the committed candidate `c2a336a3` built successfully and the host bind mounts resolved,
but Athena restarted before becoming healthy. The startup exception is `PermissionError` while opening the host-mounted
`athena-state/.env.local`: its preserved mode is `0600`, so container UID 10001 cannot read it. The container permission
behavior was reproduced using a disposable non-secret file. No credential contents were inspected and no permission
changes were applied; the running stack was stopped to avoid a restart loop. The configured WSL `.env.local` and
`/var/lib/mia/insight-session/session.env` paths were absent, so no WSL secrets were copied; the active config file came
from the preserved prior Docker volume snapshot. Owner approval is pending for a narrowly scoped Windows ACL and
container read permission fix. Keep the WSL originals and the C: recovery archive until Docker health and owner-side
Kite/chart checks pass.

## Market data flow

The code already contains a good ingestion foundation:

1. `mia/signal_engine/collector.py` owns the KiteTicker adapter. Its callback enters a thread-safe queue path; the
   collector writes an append-only spool, sends data to a sink, and acknowledges only after the write. Connection
   gaps are emitted for bounded REST backfill instead of being hidden.
2. `mia/trade_tracker/live_ticks.py` consumes the signal engine's SSE tick stream for open positions, so it can
   evaluate stops and targets without a second KiteTicker or a tight REST quote loop.
3. `mia/kite_limiter.py` provides a shared, endpoint-family request budget for REST calls across processes. Keep REST
   for login/session, instrument catalogues, historical backfill, snapshots and recovery; do not use quote REST as a
   substitute for the live stream.
4. Athena, Insight Data and Orchestrator still have direct Kite REST adapters for required snapshots. Inventory each
   remaining call and route high-frequency LTP consumers through the shared stream before removing those reads. Do not
   count Insight's Kite-derived values as independent confirmation.
5. Client pages combine REST polling with SSE/WebSocket routes. Move high-frequency price and status updates to the
   existing stream/event path where useful; retain REST for initial page loads and low-frequency configuration or
   history. Stream disconnects must show stale/unavailable state and reconnect with bounded backoff.

For this single Windows host, keep the stream pipeline simple: one authoritative KiteTicker, bounded in-memory
queues, a durable local spool, a separate candle/storage worker, and independent scanner/decision consumers. Alert the
operator if queue or spool backlog grows; never block Kite's callback on SQLite, AI, network delivery or UI work. Use
the existing SQLite stores and JSON/CSV market history while they meet measured throughput and retention needs. Add
Redis only if measured cross-process fan-out requires it; Kafka or TimescaleDB would add operations and backup cost
without a demonstrated need on this one-machine deployment. Select SQLite WAL or Parquet for durable tick/candle
history from write/query benchmarks, and document retention and backup behavior.

MarketMind is read-only decision support. It does not call Kite order endpoints, place/modify/cancel orders, or need an
order-management state machine. Risk budgets and gates explain whether an idea is admissible; they do not authorize a
live order. Do not add an order path as part of the data migration.

## Cutover checklist

1. Start Docker Desktop and confirm the Windows bind-mount path is writable from its Linux engine.
2. Stop WSL writers outside market hours, checkpoint SQLite WAL files, then copy the complete MIA/AIAD application
   data and historical Kite datasets to `local-data/` without printing secret contents.
3. Generate source and destination manifests (relative path, byte count, SHA-256); verify them, then run `PRAGMA
   integrity_check` against each copied SQLite database using a read-only connection.
4. Set Compose's `MARKETMIND_DATA_ROOT` through `Run-Docker.ps1`, start the services and verify existing ideas,
   trades, insight history, instrument catalogue and chart candles.
5. Port AIAD and batch/timer jobs, or document tested Windows-native replacements. Confirm only one Kite session owner
   and one intended KiteTicker connection are active.
6. Run the route/browser suite and a full market-day soak. Keep the WSL source and backups untouched until all
   acceptance checks pass; then remove WSL application data and finally retire the Ubuntu distro as a separate
   cutover step.
