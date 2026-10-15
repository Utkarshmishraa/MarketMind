# Cloud transformation: audit, gap analysis and roadmap (Stage A + B draft)

Written 15 Oct 2026 by Claude from a read-only audit of `main` @ `88d3e3c2` (develop is identical). This is the starting
point for the owner's "Master prompt: complete architectural transformation" (cloud-first trading intelligence
platform, Data Foundation v1 first). Implementation ledger: [`LEDGER.md`](LEDGER.md).

**Owner direction, 15 Oct 2026:** keep running on Docker now; move to an **Oracle Cloud Always Free** VM next week.
This supersedes the 11 Oct decision in `docs/DECISIONS.md` ("Windows + Docker Desktop, no cloud VM") once the owner
confirms the ADRs below.

Labels: **[V]** verified in code or primary source; **[I]** inference not yet tested.

---

## 1. Facts from primary sources (checked 15 Oct 2026)

| Fact | Source |
|---|---|
| Oracle Always Free Ampere A1 is now **1,500 OCPU-h + 9,000 GB-h per month = 2 OCPU / 12 GB** (not the older 4 / 24). Up to two A1 instances. **200 GB** block storage total including boot volumes (boot default 50 GB), 5 volume backups, 10 TB/month egress. | [Oracle Always Free resources](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) |
| Oracle may **reclaim idle Always Free instances**: over 7 days, 95th-percentile CPU < 20 %, network < 20 % and (A1) memory < 20 %. | same page |
| Kite WebSocket: **3 connections per API key, 3,000 instruments per connection**; modes ltp (8 B), quote (44 B), full (184 B, with depth). **Index packets carry no volume.** 1-byte heartbeat. | [Kite WebSocket](https://kite.trade/docs/connect/v3/websocket/) |
| Kite historical: intervals minute, 3/5/10/15/30/60minute, day; `oi=1`; `continuous=1` only for NFO/MCX **futures** day candles; **expired contracts' tokens cannot be fetched later unless cached by us.** | [Kite historical](https://kite.trade/docs/connect/v3/historical/) |
| Kite rate limits: quote 1/s, historical 3/s, orders 10/s, other 10/s. | [Kite exceptions](https://kite.trade/docs/connect/v3/exceptions/) |
| Kite data rights: forum staff answers say personal use only, no redistribution; **no written answer found on permanent retention or ML training.** | [forum 16295](https://kite.trade/forum/discussion/16295/clarification-on-historical-nse-equity-data-retention-and-personal-quantitative-research), [forum 42658](https://kite.trade/forum/discussion/comment/42658) |

---

## 2. Current implementation (factual assessment)

### 2.1 Topology [V]
Two products in one repo. **MIA** (`mia/`) is the trading platform; **AIAD** (`aiad/`) is the local LLM assistant.
Two deployments coexist:
- **WSL + systemd** (historical live): 7 MIA services + AIAD + timers (batches, ban list, recorder, watchdog, disk guard,
  pre-open check, session bundle).
- **Docker Compose** (`deploy/docker/compose.yaml`, run by Windows-only `Run-Docker.ps1`): 6 services: client :3000
  (published `127.0.0.1:3300`), athena :8000, orchestrator :8001, tracker :8002, insight-data :8004,
  signal-engine :8005. Internal `backend` network; only Kite readers get egress. Non-root, read-only rootfs,
  `cap_drop: ALL`, healthchecks, bounded logs. **No timers, no AIAD, no Project Insight UI (:4173).**

### 2.2 Market-data path [V]
```
Kite OAuth ─► Athena (only token exchange; writes .env.local; publishes key+token-only session.env, 0600)
Kite REST  ─► insight_data/kite.py (the single REST gateway: instruments, quotes, historical) ─► everyone else via :8004
Kite WS    ─► signal_engine/collector.py (one KiteTicker, mode full) ─► spool (NDJSON, fsync) ─► bars.py ─► Parquet/DuckDB
                                                                         └─► SSE ─► trade_tracker/live_ticks.py
Batches    ─► replay_lab/tools/fetch_* (minute history JSON, universe, VIX, options) ; backtest/data.py (gz partitions)
```
| Component | Files | Disposition |
|---|---|---|
| Kite login + token publish | `athena/app/ai/src/services/kite_auth_service.py`, `controllers/broker_controller.py`, client `app/kite-callback/` | **REFACTOR**: one credentials reader, one token-state model (06:00 IST rule), per-host redirect URL |
| REST gateway | `insight_data/kite.py`, `api.py` | **REFACTOR** into the Data Foundation Kite client: typed session errors, 429/5xx backoff, per-family locks |
| Rate limiter | `mia/kite_limiter.py` (flock, cross-process) | **REUSE** |
| Instrument master | `insight_data/kite.py:119-146` (keeps 1 day, deletes older dumps), `replay_lab/tools/catalogue.py` (NFO snapshots) | **REFACTOR**: append-only effective-dated instrument table for all exchanges |
| Historical fetchers | `replay_lab/tools/fetch_minute_history.py`, `fetch_universe.py`, `fetch_history.py`, `vix_history.py` | **REPLACE** with one checkpointed backfill job modelled on `replay_lab/backtest/data.py` (partitions + `meta.json` coverage) |
| Athena candle caches | `data_fetcher.py`, `candle_sync.py`, `chart_history_service.py` (mix Yahoo/Stooq/NSE/BSE into untagged `data/zerodha/*.json`) | **RELOCATE/REMOVE**: Kite candles from the canonical store; other vendors in a separately labelled store |
| WebSocket collector | `signal_engine/collector.py`, `spool.py`, `health.py` | **REUSE** (strongest component): add gap on queue overflow, keep OI/depth fields |
| Subscription manager | `collector.load_universe` + tracker leases | **REFACTOR** into explicit tiers A–D |
| Candle builder | `signal_engine/bars.py` | **REUSE**: add explicit volume-source field, handle tickless minutes |
| Canonical bar/tick store | Parquet + DuckDB (`signal_engine/store.py`) | **REUSE** |
| Validation | scattered (`collector` bad ticks, `orchestrator/data_integrity.py`) | **REFACTOR**: one validator + persisted quality state |
| Calendar | `mia/market_schedule.py` + `config/session_schedule.yaml` (good); `config/market_calendar.json` (**2026 only**, read directly by ~12 Python modules and ~11 client files) | **REUSE schedule; REFACTOR calendar readers** |
| Archive | `insight_data/archive.py` (sha256 manifest, verify, restore), `scripts/session_transfer.py`, `session_bundle.py` | **REUSE pattern; REFACTOR** for Docker paths and Parquet data |

### 2.3 Verified defects that threaten Data Foundation v1
1. **Kite session expiry is invisible to most callers [V].** `insight_data/api.py:27` maps `TOKEN_EXPIRED` to HTTP 503,
   while `replay_lab/kite_session.py:34`, `orchestrator/candles.py`, `signal_engine/service.py` and
   `chart_history_service.py` test for 401/403. Batches log per-symbol failures instead of stopping with exit 77.
2. **Holiday calendar covers 2026 only [V]** (`mia/config/market_calendar.json`: 18 dates, all 2026). From 1 Jan 2027
   every day becomes UNVERIFIED and the platform stops producing sessions. Needs the NSE 2027 circular.
3. **Minute-history retry loop is a no-op [V]** (`replay_lab/tools/fetch_minute_history.py:36-44`); the `day/` file write
   is non-atomic.
4. **Signal-engine backfill limiter is never applied** (`service.py:576` passes `None`) [V per audit agent].
5. **No time-versioned instrument identity**: old instrument dumps are deleted daily; expired contracts lose identity.
6. **Queue overflow drops ticks without a GapEvent**; no OHLC-invariant or corporate-action checks at ingest
   (W1-E E-004/E-006/E-010/E-011/E-012 still open).
7. **Mixed-vendor untagged candle cache** in Athena (honest-data invariant risk).

### 2.4 Deployment, security and operations [V]
- **No application login.** Trust is the hostname (loopback or `*.ts.net`). Cross-site guards pass requests with no
  `Origin`, and the client proxies `/mia-backend/*` to every backend. Audit findings R-001/R-002 are still open;
  T-367 (local API token) was reverted. `MARKETMIND_API_TOKEN_REQUIRED` in compose is read by no code.
  **Consequence: the app must never be internet-reachable; Tailscale-only is mandatory.**
- **Docker mode has no scheduled jobs**: batches, F&O ban list (stock-option alerts then fail closed), recorder,
  watchdog, disk guard, pre-open check, session bundle.
- **No backups for the Docker data root**; images are tagged `:dev` (no rollback image).
- Linux blockers: bind-mount dirs are created root-owned (containers run as 10001/1000); the client cache mount targets
  `/app/.next/cache` but the app lives in `/opt/mia/athena/app/client`; Kite redirect URL hard-coded to the laptop's
  tailnet name (`compose.yaml:109`, pinned by `tests/ops/test_docker_compose_contract.py`); `Run-Docker.ps1`, watchdog,
  disk guard, session bundle and promote/update are Windows/WSL/systemd-specific.
- arm64: official multi-arch bases; Next 14 lock has arm64 SWC. **Unverified on aarch64**: numba/llvmlite, duckdb,
  pyarrow, polars, curl_cffi pins (`signal-engine.optional.txt` says "checked as cp310 manylinux" = x86_64).
- Python 3.10 and Node 20 are at/after end of life [I]; plan an upgrade, not a blocker.
- Already good: internal-only networks, hardened containers, server-side secrets (0600, read-only to consumers), log
  redaction, MCP host allowlist, IST handled explicitly.

### 2.5 Trading logic status [V against board/commits]
Audit verdict 6 Oct: **PREVIEW ONLY**. Since then the P0 live-correctness fixes landed (session schedule T-360, closed-bar
staged T-361, fail-closed gates T-362, provenance T-365, index VWAP removed T-364, EMA200 T-369). Still open: point-in-time
replay and honest backtest evidence (T-368, T-751), local API token (T-367), calendar/session literals (T-492), personal
trade P&L audit (T-376), option exit mechanics (T-373). **No family has a positive after-cost expectancy.** Nothing in
this transformation activates alerts; the signal engine stays observe-only and trading mode SHADOW.

### 2.6 Size and duplication [V]
~95k Python production LOC in `mia/`, ~46k client LOC, ~12k AIAD; ~5,300 tests. Duplication hot spots: 4 Black-Scholes
copies, ~10 indicator implementations, ~8 candle resamplers, ~7 backtest/replay engines, 3 regime modules, 12+ calendar
readers, two Insight UIs (`Project insight` live on systemd only, `insight-reference` retired), legacy orchestrator
HTML desk alongside the Next.js client. Likely dead (verify before archiving per D-007): `telegram_bot` (no unit),
`insight-reference`, `athena/.../fno_analytics.py`, `dedupe.py`, `shared/contracts/recommendation.py`, Fyers paths,
unused deps (`sqlalchemy`, `sqlmodel`, `aiosqlite`, `diskcache`, `tenacity`, `peewee`, `APScheduler`, test libs in the
runtime lock).

---

## 3. Gap analysis against the Data Foundation v1 acceptance contract (master prompt Part 15)

| Acceptance criterion | Today | Gap |
|---|---|---|
| Kite auth works securely through the cloud app, laptop-independent | Flow exists in Athena + client; redirect pinned to laptop | Per-host redirect; VM tailnet name registered with Kite; app reachable only via tailnet |
| Instrument metadata versioned | 1-day dump, older deleted | Effective-dated instrument table, all exchanges, expired contracts retained |
| Historical backfills resumable and idempotent | Only `backtest/data.py` has coverage checkpoints | One checkpointed backfill engine; coverage report |
| Live subscriptions recover after disconnect | Yes (collector), plus spool replay | Gap on overflow; tiered subscriptions |
| Freshness and integrity observable | Per-instrument freshness for engine universe | Quality states persisted; dashboard/API |
| Invalid data cannot silently reach consumers | Partial | Single validator, consumers declare requirements |
| Candles deterministic and tested | Yes for engine bars | Tickless-minute handling; volume source labelled |
| Historical/live discrepancies detected | `reconcile` exists, `live_enabled: false` | Nightly reconciliation job with report |
| Storage limits and backpressure | Disk guard is VHDX-specific, warn only | `df`-based guard on the VM data volume, backpressure for non-essential jobs |
| Seven-day laptop outage within measured budget | Not designed; nothing depends on laptop in Docker mode except Kite login URL and backups | Measure daily growth; off-laptop operation; pending-transfer queue |
| Archive transfers resume and verify | Manifest/verify exists for Insight archive | Pull-based laptop receiver with checksums + ack |
| Cloud recovery tested | No | VM restart, container crash, token expiry, restore drills |
| Credentials protected | Server-side only, 0600 | Encrypted volume, tailnet ACL, no public ingress; app auth (T-367 successor) before any wider exposure |
| Existing capabilities preserved | n/a | Parity checklist before WSL/laptop retirement |

---

## 4. Proposed target architecture (ADRs, draft for owner confirmation)

**ADR-C1. Keep the modular monolith + Compose; no Kubernetes, no broker, no new services.** The six existing
containers already form the right boundaries (session/UI gateway, REST gateway, WS collector, decision, tracker).
Add only a **scheduler**. *Revised 15 Oct (T-762):* a small `scheduler` container running the existing batch
runner on the old systemd timer times, instead of host systemd timers, so the Windows laptop and the Linux VM use
one mechanism.

**ADR-C2. Storage: keep SQLite (WAL, `connect_db`) + Parquet/DuckDB for v1; do not introduce PostgreSQL now.**
Reasons: each SQLite DB has one owning writer; the data is ~12 GB and fits; `VACUUM INTO`/backup-API primitives and
integrity checks already exist; Postgres would add ~0.5–1 GB RAM on a 12 GB VM, a migration of 10+ databases with
ad-hoc schemas, and a second backup path. Revisit if measured lock contention or multi-writer needs appear. (The master
prompt lists Postgres only as a reference option.)

**ADR-C3. Cloud host = one Oracle A1 VM (2 OCPU / 12 GB, Ubuntu 22.04/24.04 arm64), data on a separate block volume.**
Budget: boot 50 GB + data volume ≤ 150 GB. Estimated steady RAM 2–3 GB [I]; nightly batches and image builds get
`cpus`/`mem_limit` caps so live services keep priority. Memory use above 20 % plus market-hours activity should avoid
idle reclamation [I, monitor]. AIAD/Ollama and the Playwright release gate **stay on the laptop** (optional, never a
dependency).

**ADR-C4. Access only through Tailscale on the VM.** OCI security list: no ingress except what Tailscale needs
(outbound only); SSH over Tailscale. `tailscale serve` → `127.0.0.1:3300`. The Kite redirect becomes
`https://<vm>.<tailnet>.ts.net/kite-callback` and works from the phone's Tailscale app. No Funnel, no public IP
listener. This is required because the app has no login (R-001/R-002).

**ADR-C5. One Kite session owner.** Kite issues one access token per login; when the VM becomes the owner, the laptop
stack must stop logging in (same rule as "no Kite on the dev machine"). Cutover is a single switch outside market hours.

**ADR-C6. Data retention.** Ingestion, processing and archival stay separate, and each dataset records its
retention policy. **Owner decision 15 Oct 2026: storing Kite data long term for personal research and ML is approved**
(owner to keep Zerodha's written confirmation on file). Redistribution remains out of scope.

**ADR-C7. Backups off-VM, laptop pulls, external disk on demand.** Nightly SQLite-consistent backup (`VACUUM INTO`) +
Parquet/candle archive with sha256 manifest. The laptop pulls pending batches when online (resumable, verified,
acknowledged); the VM releases data only after acknowledgement and retention rules. A separate on-demand step copies
verified data from the laptop to an external hard disk (copy-only; owner, 15 Oct: D: keeps everything and is
cleaned up by hand). **Laptop disk is a hard budget**
(owner, 15 Oct: the PC filled 400 GB and had to be formatted): the receiver refuses to download past a configured free-
space floor and reports what is pending instead.

**ADR-C8. Local AI is GPU-only.** On the laptop, the model must load fully on the GPU; no CPU/RAM offload (owner,
15 Oct: RAM reached 90 %+). If a model does not fit in VRAM, AIAD refuses to load it and reports why, rather than
spilling to system memory. AIAD stays optional and never a dependency of the cloud stack.

Target module boundaries (no code moves in milestone 1):
```
provider/kite      session, REST gateway, WS collector, limiter      (athena auth, insight_data/kite.py, signal_engine/collector.py)
data/foundation    instruments, backfill, validation, bars, store     (new package grown from bars.py/store.py/backtest/data.py)
intelligence/*     features, strategies, regime, risk (existing orchestrator; frozen until DF v1 passes)
ops/               scheduler, backup, archive, health, disk guard
ui                 Next.js client (Codex lane)
```

---

## 5. Prioritised roadmap

**M1 — Cloud-ready Docker (this week, before the Oracle move).** Every item is testable on the laptop.
| ID | Task | Acceptance |
|---|---|---|
| C-01 | Bash runner `deploy/docker/run-docker.sh` (git archive, SHA-tagged images, keep previous tag, pre-create data dirs owned 10001/1000, mode 0750) | `bash -n`, shellcheck; ops test asserts dirs/ownership plan; `up`/`down`/`rollback` on a Linux Docker host |
| C-02 | Parameterise Kite redirect (`MIA_KITE_REDIRECT_URL` from env, validated) and fix client cache mount target | compose contract test updated to require an env value, not the laptop hostname |
| C-03 | arm64 build check: `docker buildx build --platform linux/arm64` for all three images | builds succeed; `import pyarrow, polars, duckdb, numba` passes under emulation |
| C-04 | Scheduler: host systemd timers (IST calendars) running batches, ban list, recorder, pre-open check via `docker compose run --rm`; writable batch-state mount | unit files + ops tests; dry-run lists the right jobs |
| C-05 | Kite session-expiry propagation: Insight returns a distinct status (e.g. 401 + `TOKEN_EXPIRED` body) and all callers stop with the login message / exit 77 | regression tests that fail on today's 503 mapping |
| C-06 | Backup + restore script for the Docker data root (consistent SQLite, manifest, retention) and a restore drill | restore into a scratch root passes `PRAGMA integrity_check` and row counts |
| C-07 | Docker-aware watchdog and `df`-based disk guard with warn/critical thresholds | tests with fake `docker inspect` / `df` output |
| C-08 | NSE 2027 holiday calendar (primary source, URL+date) as soon as NSE publishes it; meanwhile a WARN from 1 Dec if next-year coverage is missing | test that fails when coverage < 30 days ahead |

**M2 — Oracle cutover (next week).** Provision VM + data volume, Tailscale, build images on the VM, copy data with
manifests, register the new Kite redirect, run a market-day soak in parallel-off mode (laptop stack stopped), restart
and token-expiry drills, then make the VM the Kite owner. Rollback = stop VM stack, start laptop Docker from its
untouched data.

**M3 — Data Foundation v1.** Effective-dated instrument master; unified checkpointed backfill engine with coverage
report; validator + quality states; tiered subscription manager; gap on overflow; nightly live/historical
reconciliation; storage forecast from measured growth; laptop archive receiver; recovery drills (Part 5.5).

**M4 — Cleanup and research foundation.** Calendar readers → `market_schedule`; dead code to `archive/removed-code/`
after call-graph checks; dependency pruning; Python/Node upgrade; then the feature/strategy/backtest interfaces
(S01–S03) in research/shadow only.

---

## 6. Owner decisions (15 Oct 2026)
1. **ADRs C1–C8 approved, including no PostgreSQL in v1.** The cloud move replaces the 11 Oct "no cloud VM" decision;
   the move happens later (timing set by the owner). Docker on the laptop remains the runtime until then.
2. **Storing Kite data long term for personal research/ML: approved** (ADR-C6).
3. **Backup target: the laptop pulls when online**, plus an on-demand push from the laptop to an external hard disk
   (ADR-C7). Laptop disk usage must stay bounded.
4. **Kite subscription will be renewed** (runs to about 4 Nov 2026).
5. **Local AI loads only on the GPU** (ADR-C8).
6. C-01..C-10 added to `docs/BOARD.md`; C-05 and C-01 start first.
