# Stabilization audit — 3 October 2026

Phase 0 of the production-stabilization programme (R-058). Based on read-only inspection of the code,
the running WSL machine (systemd units, journals, sockets) and git history. Claude ran two independent
read-only audits: runtime/configuration and security/secrets. A third (tests, lint, code health) was
interrupted by a rate limit and is **pending**. Secret values were never printed.

Priorities: **P0** blocks safe deployment · **P1** serious reliability/security risk · **P2** cleanup.

## Real stack

| Layer | Fact |
|---|---|
| Runtime | WSL2 Ubuntu 22.04, systemd as PID 1, Caddy 2.11 installed |
| Python services | Server (FastAPI :8000), Orchestrator (:8001), Trade Tracker (:8002), Notifier (:8003, not installed) — Python 3.10.12 |
| Client | Next.js 14.2.5 / React 18.3.1, Node 20 (now pinned in `.nvmrc`), `package-lock.json` |
| Data | SQLite (WAL) per service; no migration tool (schema created on start) |
| AI | Local Ollama only; Server selects `qwen3:14b` at ≥10 GB VRAM, else `qwen3:8b` |
| External | Zerodha Kite (direct), Project Insight remote API (read-only), Telegram (deferred) |

## Findings and status

| # | Pri | Finding | Evidence | Status |
|---|---|---|---|---|
| A1 | P0 | uvicorn `--workers 2`: multi-worker supervisor killed workers whose event loop blocked >5 s (1,673 Server / 514 Orchestrator worker deaths on 3 Oct), dropping user requests; every delivery/forwarding loop ran twice against one SQLite file | `wsl/units/*.service`, `orchestrator/api.py:225-237`, journal | **Fixed** (T-081): single worker, deployed and verified (1 process each, healthy in 4 s) |
| A2 | P0 | Insight quotes without a source timestamp were stamped "now" and shown as VALID/LIVE | `orchestrator/adapters/insight.py` | **Fixed** (T-080), regression test |
| A3 | P0 | Kite credentials in two places; systemd EnvironmentFile copy overrides a refreshed token | `/etc/mia/server.env`, `app_factory.py:66`, `kite_auth_service.py` | **Fixed for new installs**: bootstrap keeps credentials only in `.env.local`. Current machine: remove ZERODHA_* from `/etc/mia/server.env` (T-084) |
| A4 | P0 | Caddy config invalid; running Caddy serves its default page; a reload would fail | `wsl/Caddyfile:80`, `caddy validate` | Open (T-085). Not used by bootstrap; access is via `localhost:3000` |
| A5 | P0 | Browser calls APIs directly on `:8000/:8001`; CORS allows only `localhost:3000` → any other origin (Caddy, LAN host, `mia.local`) shows "Research unavailable / Status unknown" | `api-client.js:21-25`, `app_factory.py:290`, `orchestrator/api.py:257` | Open (T-085): route browser traffic through Next server proxies; Orchestrator CORS headers fixed (T-078) |
| A6 | P1 | `mia.target` had no `PartOf` → stopping the target did not stop services; no stop timeout (90 s SIGKILL) | `wsl/units/mia.target` | **Fixed**: `PartOf=mia.target`, `TimeoutStopSec=20` |
| A7 | P1 | Installed client unit drifted from repo; rollback = hand-made `.next-before-*` copies | `/etc/systemd/system/mia-client.service` | **Fixed for new installs**: units rendered from `deploy/systemd/*.in`; `mia update` rolls back. Current machine migrates with `bootstrap.ps1 -ReplaceUnits` (T-086) |
| A8 | P1 | `wsl/install-wsl.ps1` targets distro `Ubuntu` (installed name `Ubuntu-22.04`) | `install-wsl.ps1:32,45,58` | **Superseded** by `bootstrap.ps1` |
| A9 | P1 | No deterministic Python install: shared venv, fastapi pin conflict (Server `==0.111.0`, Orchestrator `>=0.115`), no manifests for tracker/notifier | requirements files | **Fixed**: `requirements/runtime.lock.txt` (117 pins frozen from the working runtime) |
| A10 | P1 | All databases on the `/mnt/d` 9p mount (WAL over 9p; "disk I/O error" on read); tracker/notifier/orchestrator storage without `busy_timeout` | `storage.py` files | **Fixed for new installs** (`/opt/mia` is WSL-native). busy_timeout open (T-087) |
| A11 | P1 | Services run as root; `/etc/mia/orchestrator.env` 755; `.env.local` 777 on drvfs | `ps`, `ls -l` | **Fixed for new installs** (`mia` user, 640/600) |
| A12 | P1 | Health is shallow: Server `/health` static; Orchestrator always HTTP 200; Kite validity not checked | `system_controller.py:16`, `orchestrator/api.py:547` | Partly: `mia health`/`mia doctor` check endpoints, Kite validity, ports, GPU, disk. Readiness endpoints open (T-088) |
| S1 | P0 | Kite access token returned to the browser by token exchange | `kite_auth_service.py:138` | **Fixed**: removed from response (client never used it); 8 auth tests pass |
| S2 | P0 | Kite API **secret** stored in browser localStorage during OAuth; left behind on failure paths | `settings/page.jsx:1066-1072`, `kite-callback/page.jsx:39` | Open (T-083): keep the secret server-side. **Rotate the Kite API secret** as a precaution |
| S3 | P1 | No authentication/CSRF protection on mutating endpoints (incl. inbox approve/reject, Kite disconnect); body-less POSTs work cross-site | routers | Open (T-089): require JSON + custom header / local token; loopback binding mitigates |
| S4 | P1 | SSRF: research document ingest fetches any URL | `company_research_service.py:145-151` | Open (T-089): https + public-host allowlist |
| S5 | P1 | `0.0.0.0` bindings in legacy Server launchers/Dockerfile | `server/scripts/*.cmd`, `start-all.sh`, `Dockerfile.ai` | Open; systemd/bootstrap bind 127.0.0.1 |
| S6 | P2 | Build cache tracked in git (`.next-validation/`, 372 files with local paths) | git index | **Fixed**: untracked + ignored |
| S7 | P2 | `.gitignore` gaps (`.venv-wsl/`, evidence webp/gif/pdf, `*.pkl`) | `.gitignore` | **Fixed** |
| S8 | — | Secrets in git history | `git log --all -S` per real value; added-file scan | **None found** — no rotation or history rewrite required for history |

No `place_order`, `modify_order` or `cancel_order` call exists anywhere (re-verified).

## Pending phases

- Tests/lint/type/code-health audit (rerun; known pre-existing failures F-020, F-021, F-026, F-027).
- Readiness/dependency health endpoints with version/commit (T-088).
- Caddy/HTTPS and same-origin API routing (T-085).
- CI gate (lint, tests, build, secret scan) — repository has no `.github/workflows`.
- Clean-machine validation of `bootstrap.ps1` on a fresh Windows/WSL install (the RTX 5070 Ti PC is
  the first real run; the WSL half was validated on this machine in an isolated directory — see tracker T-082).
