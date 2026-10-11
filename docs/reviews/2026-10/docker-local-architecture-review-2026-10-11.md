# MarketMind local Docker architecture review

Date: 11 Oct 2026  
Scope: Windows-hosted, local Docker deployment and data architecture; no live migration or data access performed.  
Source: owner-approved implementation prompt supplied 11 Oct 2026. This review supersedes the earlier “Docker declined for now” direction only for the Docker target; it does not authorize a production migration.

## Executive recommendation

Use Docker Compose on Windows with Docker Desktop's WSL 2 backend as the target deployment, but migrate in reversible phases. Keep the current WSL/systemd deployment intact until a Docker development stack has passed the acceptance checks and the owner approves a separate migration plan. The first useful deliverable is an isolated replay-only Compose stack: no Kite credentials, no order endpoints, no production volumes, and only the web UI bound to `127.0.0.1` on Windows. Retain separate containers for the existing service boundaries; do not collapse the application into one container.

Keep Ollama on Windows for the first phase. AIAD remains optional and must degrade independently. Compose's private network should carry server-to-server traffic; publish only the UI port to loopback. Existing Next.js API routes remain the browser's same-origin boundary. T-676 centralizes server-side backend origins, and T-677 adds an explicit private-network allowlist for Compose service names; both are groundwork, not a completed Compose deployment.

No Dockerfile or Compose file exists in the inspected checkout. The `docker` executable is not available on this shell's PATH, so container startup, resource usage, and GPU passthrough cannot be measured here. This is a verified environment limitation, not proof that Docker Desktop is absent from the physical laptop.

## 1. Current architecture and active responsibilities

The deployed model described by `docs/ARCHITECTURE.md` and `docs/OPERATIONS.md` is one repository checkout at `/opt/marketmind` in WSL Ubuntu 22.04, with `mia/` and `aiad/` source trees and systemd managing long-running processes and timers. Windows `.cmd` and PowerShell tools start, update, repair, and check the WSL stack.

The main long-running components are Athena API (8000), Next.js client (3000), Orchestrator (8001), Tracker (8002), Insight data (8004), signal collector (8005), Insight UI (4173), AIAD API/web (8766/3100), and the LAN gateway (3010). The Telegram notifier is documented as deferred. Service files are split across `deploy/systemd/` and `mia/deploy/systemd/`. The market-day batch scheduler is an existing Python module configured by `mia/config/batches.yaml`; systemd timers also cover the watchdog, pre-open check, recorder, archives, knowledge intake, model warm/cool, disk guard, and session bundle. The exact installed-unit inventory varies by machine and must be checked on the target host before migration.

MIA uses Python 3.10, AIAD Python 3.11, and the client and AIAD web use Node packages. SQLite is used for application and evidence state; this review found no requirement for a new database server, Redis, Kubernetes, or cloud services. The service boundaries are meaningful: Athena owns the Kite session and market API; Orchestrator owns signal decisions and risk gates; Tracker owns personal trade lifecycle; Insight data owns Kite-built chain and history; AIAD is advisory.

## 2. Existing Docker/WSL deployment problems

Verified in the repository: the current deployment is WSL/systemd, not Docker; there are no tracked Dockerfiles or Compose manifests. The local shell cannot invoke Docker. The current frontend's server-side API handlers default to loopback, which does not reach sibling containers. T-676 adds centralized server backend configuration, and T-677 allows only exact, named service origins when `MARKETMIND_DOCKER_NETWORK=1`. Their targeted tests passed on the testing branch, but no Compose topology has exercised them yet.

The principal migration risks are translating systemd timers and completion-aware jobs, preserving SQLite and archive permissions, keeping local services off public interfaces, and avoiding two simultaneous Kite sessions. Docker Desktop adds a WSL 2 VM and host/guest filesystem boundary; storing write-heavy SQLite files on Windows bind mounts may create locking and I/O surprises. The live system also depends on Windows launch/watchdog behavior and host Ollama. These are integration risks to test, not reasons to rewrite the business services.

## 3. Recommended placement of components

| Component | Initial development Compose | Later live target, subject to a separate approval |
|---|---|---|
| Next.js client | Container; publish `127.0.0.1:3000` only | Container; same loopback-only host binding |
| Athena, Orchestrator, Tracker, Insight data, collector | Separate Linux containers on a private Compose network; no host-published API ports | Same service boundaries unless measurements justify consolidation |
| Insight UI | Optional profile if a page still needs it; verify actual use before including | Retain only if current product routes need it |
| AIAD API/web | Optional Compose profile; AI failures cannot gate core readiness | Optional, independent health/readiness; do not block core market processing |
| Ollama/Qwen | Windows host service; no model copied into the image | Keep on Windows initially; assess GPU-in-container only with measured reliability and performance |
| Windows scheduler/lifecycle | No unattended live schedule in the first replay-only slice | Windows Task Scheduler may start the stack and notify; application state and the NSE calendar decide readiness and completion |
| Job scheduler | Keep existing Python job definitions and durable per-session state; no production timer conversion in phase 1 | Replace systemd timers only after a tested single scheduler design handles recovery and completion |
| Kite/Fyers access | Disabled; replay fixtures only, no tokens or `.env` mounts | Athena remains the only Kite session owner. Manual daily Kite login stays explicit; do not run a dev and live login for the same API key |

Compose should use a private default network and service DNS names. The browser should continue to call same-origin Next.js routes; Next.js server code calls the APIs over that private network. Publishing every API port would increase exposure and add browser CORS/auth paths without a product benefit.

## 4. Service lifecycle and schedule

Keep the requested 07:30 startup, 08:00 manual-auth reminder, 08:30 readiness, 09:15 live processing, and 15:30 end-of-normal-collection as desired operating milestones, not hard-coded assumptions about every exchange day. The NSE calendar and `mia/market_schedule.py` remain the source of session dates and special sessions. The current `batch_scheduler` already tracks job outcomes per trading session, recovers missed sessions, applies timeouts/retries, and defers Kite-heavy jobs during the live window; reuse that logic.

Recommended later lifecycle: a Windows scheduled task starts Docker Desktop/Compose when the owner is signed in; the application reports manual-auth and data readiness; one scheduler owns the existing jobs and durable checkpoints; after-close workloads continue until required jobs report success or a visible failure; only then may optional/expensive containers stop. A fixed-time `docker compose down` is unsafe. During phase 1, do not install scheduled tasks or convert timers.

## 5. Broker authentication and data readiness

Athena and Insight data use Kite Connect for market data, and current code checks token validity through service health/status paths. The live setup requires the user's manual Kite login and has a one-session-per-key constraint. Keep Kite tokens outside source, images, logs, browser configuration, and development mounts. In a later live deployment, use a host-protected secret file or Windows credential mechanism mounted only into the owning service, with least privilege and a documented rotation path.

The repository includes an Insight remote-provider adapter and FYERS-labelled upstream status in fixtures/docs; the inspected code does not establish a separate, currently active Fyers login workflow for this deployment. Verify provider ownership and token handling with the owner before mapping any Fyers credential. If required data is missing or stale, readiness must say so and block misleading signals; optional AIAD absence must not be reported as broker-data failure.

## 6. Ten-year index history and selective options data

Current repository configuration requests about 10 years of daily and 5-minute history, but only about 2 years of 1-minute history (`mia/config/backtest.yaml`, interval limits). The W6 audit reports NIFTY 50 and NIFTY BANK 5-minute data from 2016-10, only 496 sessions of 1-minute data from 2024-10, zero volume on the cached index bars, and just 21 sessions of real NIFTY option-minute data (none for BANKNIFTY). Therefore, the current evidence does **not** support a claim of 10 years of one-minute data or realistic 10-year option execution backtests.

The Kite historical-data documentation describes archived candles spanning “several years” and supported intervals, but does not promise the exact NIFTY 50 ten-year minute coverage needed here. The code already has chunked, resumable, gzip-yearly cache support and configured per-request limits. Before increasing the horizon, run a bounded, read-only coverage probe after owner approval and manual authentication; retain source, instrument identity, IST timestamps, session and quality metadata, and gaps. Do not fill gaps with synthetic volume or modelled premiums labelled as real.

Use the index OHLC series for signal-direction and breakout tests. Derive 5/15-minute candles from trusted one-minute records where available. Keep option-execution evidence separate and selective: actionable/evaluated contracts, strike/type/expiry/lot metadata, observed premiums, spreads/OI when actually available, and outcomes/costs. Preserve rejected/invalidated signal evidence. Existing daily archives hold compressed chain snapshots and bars; no full contract-tick archive is recommended.

## 7. Storage estimate and SSD decision

No Docker volume inventory, host free-space reading, live database size, or model-directory size was taken in this review. Do not buy an SSD based on this report. First collect the approved host inventory and daily growth measurements without opening credentials or changing data.

For a planning estimate, 10 years of NIFTY 50 one-minute candles at 248 sessions/year × 375 bars/session is about 930,000 bars. The repository's own gzip-yearly planning value of 15 bytes/bar implies about 14 MB of compressed candle payload, before indexes, metadata, backups, and any additional symbols. Treat this as a lower-bound estimate from configuration, not an observed benchmark. A practical first capacity budget should include at least several times the payload for SQLite indexes, replay outputs, temporary exports, and independent backups.

The existing Insight archive documentation estimates roughly 3–4 MB/session for its broader two-index/market-universe archive and about 75 MB through 4 Nov 2026. Log policy records a measured worst day near 360 MB and budgets 20 GB for journald with 10 GB kept free. These dominate the small NIFTY-only compressed series. Docker's JSON logs need explicit rotation and must not replace the existing checksummed session/operations archives. Estimate option evidence after measuring actual candidate frequency and retained rows; do not multiply the full chain archive by ten years.

For durable write-heavy SQLite state, start with named Docker volumes inside Docker's Linux VM and use the application's SQLite-aware backup/export workflow. Avoid placing active SQLite databases directly on NTFS bind mounts until lock/recovery tests pass. Keep a separate, checksummed backup outside the container/primary volume; a second partition in the same laptop is not a full backup. Never use `docker compose down -v` in operational instructions.

## 8. Performance and resources

The owner prompt identifies a 32 GB Windows laptop with RTX 5070 Ti, while older repo docs describe a different dev machine. Treat the prompt as the target and update machine inventory only after verification. The owner-requested host readiness check on 11 Oct found no `docker` executable in Windows PATH, no Docker Desktop executable at either standard Program Files path, and WSL returned `E_ACCESSDENIED` before the Linux-side check could run. The bundled Windows Python and Git runtimes work; Docker Desktop and Compose are therefore unavailable to start or validate containers in this session. No installation, daemon start, service restart, secret read, or live endpoint call was attempted. Install/start Docker Desktop with its WSL 2 backend (and grant this Windows account WSL access), then rerun `docker version`, `docker compose version`, and `docker info` before container acceptance. Actual available RAM/GPU cannot be measured here. Begin with modest Compose CPU/memory defaults only after measuring the existing stack under representative replay load; hard limits can starve market collection or databases. Keep model weights on their current host location, set Docker log rotation, bound build cache, and record idle, market-hour, and post-market measurements. Docker Desktop supports NVIDIA GPU passthrough on Windows through its WSL 2 backend, subject to current Windows, driver, and WSL kernel prerequisites; do not enable it until the host is checked.

## 9. Reliability, security, and monitoring

Retain service-specific health/readiness endpoints and dependency checks. Use restart policies for unexpected process exit, but do not let healthcheck restarts erase durable state or hide repeated failure. Put APIs on an internal network, bind the only initial host port to `127.0.0.1`, require no public port or LAN exposure, and keep read-only remote access rules unchanged. Keep alerts-only behavior: no order APIs, no order container, no automatic orders. Every container should run as a non-root service user where practical, use read-only source/image layers, explicit writable data paths, resource/log limits, and no secrets in image build args.

## 10. Retain, improve, consolidate, defer

- Retain MIA's service ownership boundaries, SQLite, the NSE-aware schedule, `batch_scheduler`, Kite limiter, data provenance, health checks, and release gate.
- Improve by adding repeatable container builds, Compose health/dependency wiring, private-network configuration tests, bounded logs, volume backup/restore drills, and a Windows operator guide.
- Consolidate only the nine timer entry points after proving one scheduler preserves their market-calendar behavior, recovery, retry, and completion semantics. Do not combine decision services to save a container without measurement.
- Defer full live migration, deleting/replacing Windows scripts, public/LAN exposure, timer conversion, Kite secret mounts, GPU containerisation, and data relocation until the development stack passes tests and a separate migration/rollback plan is approved.

## 11. Phased ticket plan

1. **T-679 — Phase 1 architecture review and implementation plan (this report).** Owner review required before code. No infrastructure mutation.
2. **T-680 — Docker host readiness and local prerequisites.** Verify Docker Desktop/WSL 2, disk, GPU driver, license fit, and a clean repository build; no secrets or live data.
3. **T-681 — Replay-only Compose baseline.** Containerize the client and minimum required APIs with fixtures/replay, loopback-only UI, private service network, no Kite, persistent disposable dev volumes, health checks and capped logs.
4. **T-682 — Data-volume and backup/restore proof.** SQLite integrity, service-user permissions, restart persistence, archive export/import and no-volume-deletion guard.
5. **T-683 — Optional AIAD integration.** Verify core operation while AIAD is stopped; keep Ollama host-side initially and measure impact.
6. **T-684 — Market calendar and lifecycle scheduler design/prototype.** NSE holidays/special sessions, manual login delay, interruptions, durable checkpoints, completion-driven stop, notifications and overrides.
7. **T-685 — Live-like isolated acceptance.** Replay-data end-to-end tests, failure drills, latency/resource/log/storage budgets, Windows browser access, restart and rollback.
8. **T-686 — Production migration proposal.** Inventory/backup actual state, compare results, exact cutover/rollback steps and owner approval. Only then create a migration implementation ticket.

Dependencies: T-680 → T-681 → T-682; T-683 can follow the baseline; T-684 can be designed in parallel but must join acceptance at T-685; T-686 waits for the prior checks. Existing T-676/T-677 code is preparatory and is tested, but it does not fulfill T-681.

## 12. Open decisions and confidence

The target (Windows + Docker Desktop, no cloud, no automatic trading, manual Kite login) is owner-confirmed by the supplied prompt. Still needs owner review: whether the target Docker machine is the live RTX 5070 Ti or a separate dev host; which services must be present in the first replay-only slice; whether AIAD/Ollama remains Windows-hosted; permitted Kite/Fyers use in the later Docker deployment; Windows credential storage mechanism; and what machine/disk backup destination is available.

Confidence is high for repository topology, systemd timers, data paths, and configured historical horizons; medium for current external provider operation; low for runtime resource use and storage capacity because no representative replay load or storage inventory has been measured. T-681 has since implemented and exercised the local-only baseline; this report does not authorize or validate a live production migration.

## 13. 11 Oct update after Docker Desktop installation

After the original host-readiness check recorded in T-680, the owner installed Docker Desktop. This session reports Docker Engine 29.8.2 and Compose 5.5.1. The committed T-681 images built successfully from source `242a2e70`; the focused client security/redirect suite passed 69 tests, the Compose contract suite passed 8 tests, and the certification regression suite passed 98 tests (the combined Python run passed 106 tests). The isolated review stack reached healthy state across five services. All 21 static Athena page routes returned HTTP 200, and the retired `/audit` and `/ledger-maintenance` routes now return a browser-followable 307 to `/settings`. The owner’s existing stack on port 3300 stayed running; the current isolated build is available on loopback at port 3301.

The local browser assets are minified and source maps are disabled. A scan of the emitted static assets found no source maps or server-secret variable names. Python source runs in separate API containers, not in browser assets. JavaScript delivered to a browser remains inspectable by design. For LAN phone access, Compose publishes a separate passcode-protected, read-only gateway; credential and account-write routes are refused server-side. The updated LAN gateway has unit coverage but was not restarted against the owner’s existing phone session in this check. Plain HTTP on a LAN can expose the passcode and session to a device monitoring that network, so keep it on trusted private Wi-Fi.

This validates a local review stack only. Backup/restore proof, resource measurements under replay load, phone validation against the updated gateway, and a production migration/rollback remain outstanding and require their own acceptance.

### Sources

- Repository: `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md`, `docs/PROJECT_CONTEXT.md`, `docs/BACKTEST.md`, `mia/config/backtest.yaml`, `mia/config/batches.yaml`, `docs/audit/2026-10/W6-index-options-10y.md`, `mia/replay_lab/backtest/data.py`, `mia/insight_data/archive.py`, T-676/T-677 commits.
- [Docker Desktop on Windows with WSL 2](https://docs.docker.com/desktop/features/wsl/)
- [Docker Desktop GPU support on Windows](https://docs.docker.com/desktop/features/gpu/)
- [Docker Desktop license terms](https://docs.docker.com/subscription-billing/desktop-license/)
- [Kite Connect historical data API](https://www.kite.trade/docs/connect/v3/historical/)
