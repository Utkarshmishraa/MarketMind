# Market Inteli Assist — Standalone WSL Infrastructure Plan

> **Status**: Analysis + Design (not yet implemented)
> **Date**: 2026-10-03
> **Objective**: Turn MIA from a dev project into a reliable standalone application inside WSL2 on a Windows 11 workstation.

---

## 1. Current Architecture

### Services and ports
| Service | Port | Runtime | Start command |
|---------|------|---------|--------------|
| Athena API | 8000 | Python (FastAPI + uvicorn) | `uvicorn src.main:app` |
| Orchestrator | 8001 | Python (FastAPI + uvicorn) | `uvicorn orchestrator.main:app` |
| Trade Tracker | 8002 | Python (FastAPI + uvicorn) | `uvicorn trade_tracker.api:app` |
| Notifier (Telegram) | 8003 | Python (FastAPI + uvicorn) | `uvicorn telegram_bot.api:app` |
| Athena Client | 3000 | Node.js (Next.js) | `npm run dev` / `npm run start` |
| Project Insight | 4173 | Node.js (Vite) | `npm run preview` |

### Current startup
- Windows: `start-market-stack.ps1` — spawns each service as a background process, writes PIDs to `%LOCALAPPDATA%\MarketInteliAssist\started-services.json`
- Logs: per-service, per-session files in `%LOCALAPPDATA%\MarketInteliAssist\logs\`
- No automatic restart on crash
- No auto-start on Windows boot
- Requires VS Code terminal or PowerShell session to remain open

### Databases
- Athena: SQLite at `athena/app/ai/data/news.db` (or `DB_PATH` env var)
- Orchestrator: SQLite at `orchestrator/data/`
- Trade Tracker: SQLite at `trade_tracker/data/`

### Existing env var files
- `athena/app/ai/.env.local` — live Kite credentials (never commit)
- `orchestrator/.env.example` — safe connection settings template
- `config/` directory — instrument definitions

---

## 2. Problems Preventing Standalone Operation

1. **No auto-restart** — if Athena API crashes, the rest degrade silently
2. **No auto-start on boot** — must be manually launched after every restart
3. **Single-port access** — user must remember `:3000`, `:8000`, `:8001` etc.
4. **Logging is scattered** — no unified tail, no rotation policy enforced
5. **No health dashboard** — no single page to confirm all services are healthy
6. **No phone/remote access** — no secure path from phone to desktop
7. **Dev server in prod** — `npm run dev` (hot-reload) used for normal operation
8. **WSL not configured** — all services run on Windows; WSL2 migration not done
9. **No graceful shutdown** — services can leave SQLite in a bad state

---

## 3. Proposed Architecture (WSL2)

```
WINDOWS 11
│
├── Normal Windows work (Office, VS Code, browser)
│
└── WSL2 Ubuntu
     │
     └── Market Inteli Assist
          │
          ├── systemd (service manager)
          │    ├── mia-athena.service       :8000
          │    ├── mia-orchestrator.service :8001
          │    ├── mia-tracker.service      :8002
          │    ├── mia-notifier.service     :8003
          │    ├── mia-client.service       :3000 (Next.js prod build)
          │    └── mia-insight.service      :4173
          │
          ├── Caddy (reverse proxy)
          │    └── mia.local → :3000 (frontend)
          │         /api     → :8000 (Athena)
          │         /orch    → :8001 (Orchestrator)
          │         /health  → aggregated health endpoint
          │
          └── Tailscale (remote access — authenticated only)
```

---

## 4. Process Management Strategy

**Chosen approach**: `systemd` inside WSL2 (Ubuntu 22.04+ supports systemd natively with `systemd=true` in `.wslconfig`).

Why systemd over Docker Compose:
- No container overhead for a single-user workstation
- Native restart policies, dependency ordering and health checks
- `journalctl -f -u mia-*` replaces the custom log tail script
- `systemctl status mia-*` for instant health view

### Sample unit file: `mia-orchestrator.service`
```ini
[Unit]
Description=MIA Orchestrator
After=network.target mia-athena.service
Requires=mia-athena.service

[Service]
Type=simple
User=mia
WorkingDirectory=/opt/mia/orchestrator
EnvironmentFile=/opt/mia/config/orchestrator.env
ExecStart=/opt/mia/.venv/bin/uvicorn orchestrator.main:app --host 127.0.0.1 --port 8001
Restart=on-failure
RestartSec=5s
StartLimitBurst=5
StartLimitIntervalSec=60s
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
```

---

## 5. Auto-Start Strategy

1. Enable systemd in WSL2: add `systemd=true` to `%USERPROFILE%\.wslconfig`
2. Create a Windows Task Scheduler task that runs on login:
   ```
   Action: wsl.exe -d Ubuntu -e systemctl --user start mia.target
   Trigger: At log on
   ```
3. All `mia-*.service` units enabled with `systemctl enable`

---

## 6. Reverse Proxy Strategy

**Chosen tool**: Caddy (single binary, automatic HTTPS on LAN via self-signed, simple config)

```
# /etc/caddy/Caddyfile
mia.local {
    reverse_proxy /api*    localhost:8000
    reverse_proxy /orch*   localhost:8001
    reverse_proxy /track*  localhost:8002
    reverse_proxy /health  localhost:8001/api/health
    reverse_proxy *        localhost:3000
}
```

Windows hosts file: `127.0.0.1  mia.local` + WSL2 IP mapping via `wsl hostname -I`

---

## 7. Remote Access Strategy

**Chosen tool**: Tailscale (free tier, zero-config VPN mesh)

- Install Tailscale on WSL2 and on phone/laptop
- Expose `mia.local` only on the Tailscale interface
- No public ports opened on home router
- Access from anywhere: `http://mia.local` (Tailscale resolves the name)

---

## 8. Health Monitoring Strategy

Add a `/api/health` aggregation endpoint to the Orchestrator:

```json
{
  "platform": "healthy",
  "athena": "healthy",
  "insight": "healthy",
  "orchestrator": "healthy",
  "tracker": "healthy",
  "notifier": "deferred",
  "zerodha": "connected",
  "fyers": "connected",
  "telegram": "disabled",
  "last_market_update": "2026-10-03T09:45:12+05:30",
  "uptime_seconds": 86400
}
```

The Athena Client dashboard already has an IndexMonitor component; wire it to this endpoint.

---

## 9. Logging Strategy

With systemd: `journalctl -f -u 'mia-*'` replaces the PowerShell log tail script.

Until WSL2 migration:
- `scripts/mia-logs.ps1` (already created) provides unified tail on Windows
- Log rotation: add `logRotate` section to the start script (keep last 7 days, max 100MB per service)

No log should contain credentials, tokens, or raw portfolio bodies (enforced by `market_observability.client.sanitize`).

---

## 10. Resource Limits

Recommended `.wslconfig` (in `%USERPROFILE%\`):
```ini
[wsl2]
memory=6GB
processors=4
swap=2GB
localhostForwarding=true
```

Ollama (local AI) is started on-demand only; not auto-started.

---

## 11. Development vs Standalone Mode

| Mode | How to start | Frontend | Backend |
|------|-------------|----------|---------|
| Development | `.\start-market-stack.ps1 -Development` | `npm run dev` (hot reload) | `--reload` flag on uvicorn |
| Standalone | `systemctl start mia.target` (WSL) or `.\start-market-stack.ps1` | `npm run build && npm run start` | no `--reload` |

---

## 12. Update Workflow

```
Code changes pushed to enable-notification
↓
On WSL: git pull origin enable-notification
↓
market-intelli update  (script: pip install, npm build, systemctl restart mia.target)
↓
Health check passes
↓
Application available
```

---

## 13. Implementation Steps (prioritized)

### Phase 1 — Immediate (before Mon 5 Oct live session)
- [x] Fix `backtest_runs` missing table (migration SQL created)
- [x] Fix `database is locked` in operations.py (write lock added)
- [x] Centralized log viewer `scripts/mia-logs.ps1`
- [ ] Add `/api/health` aggregation endpoint to Orchestrator
- [ ] Enforce log rotation in `start-market-stack.ps1` (keep last 7 days)

### Phase 2 — This week
- [ ] Build Next.js client in production mode (`npm run build`) for standalone
- [ ] Add `market-intelli` PowerShell wrapper (start / stop / status / logs / update)
- [ ] Wire health endpoint to Athena dashboard status page

### Phase 3 — WSL2 migration
- [ ] Enable systemd in WSL2 (`systemd=true` in `.wslconfig`)
- [ ] Create systemd unit files for all six services
- [ ] Set up Caddy reverse proxy (single URL: `mia.local`)
- [ ] Install Tailscale for phone/laptop access
- [ ] Windows Task Scheduler trigger for auto-start on login

### Phase 4 — Polish
- [ ] Mobile-responsive health status page
- [ ] Startup order readiness checks (no sleep timers)
- [ ] Exponential backoff on broker reconnect
- [ ] Failure isolation: one crashed service does not kill others

---

## 14. Minimum Work to Reach Reliable Standalone Operation

The smallest path to "starts automatically, stays alive, accessible from phone":

1. **Phase 1 fixes** (done above) — stops the most visible crashes
2. **`market-intelli` wrapper** — one command to start/stop/status the whole stack
3. **Windows Task Scheduler entry** — auto-start on Windows login (until WSL2 migration)
4. **Tailscale** — 15-minute install; immediate phone access from anywhere
5. **`/api/health` endpoint** — single page to confirm all services are healthy

Total estimated effort: ~1 day of focused work for a reliable baseline.

The WSL2 migration (Phase 3) is the right long-term architecture but adds complexity. Do it after the baseline is stable.

---

*Generated: 2026-10-03 | Owner: Claude (architecture) + Codex (launcher/scripts)*
