# MarketMind runbook — detection, self-healing, debugging

## What heals itself

| Layer | Detects | Action | Where to look |
|---|---|---|---|
| systemd (every service) | process exits/crashes | restart after 5 s (max 5 per 2 min) | `journalctl -u <unit>` |
| Watchdog (every 60 s, `marketmind-watchdog.timer`) | service stopped/failed (incl. systemd's restart limit tripped) | reset + start, incident report | `marketmind incidents` |
| Watchdog | service running but health endpoint failing 3 checks in a row | incident report, then restart | same |
| Watchdog | 3 restarts of a unit within an hour | **stops restarting**, writes a `needs-human` incident (prevents flapping) | same |
| Watchdog advisories (no restart) | Kite token expired/missing on a market day 08:00–15:45 IST · platform `degraded` · disk < 3 GB | incident report once per window | same |
| Local AI (AIAD, fallback Ollama) | every incident | appends *likely cause, evidence lines, next commands* (advisory) | bottom of each report |

Health endpoints checked: Athena `:8000/health`, Orchestrator `:8001/health`, Tracker `:8002/api/tracker/status`,
Client `:3000/dashboard`, AIAD API `:8766/v1/health` (session token), AIAD Web `:3100/`.

The watchdog never touches broker orders, credentials, trading mode, approvals or trading rules.

**Maintenance mode** — deliberate stops are not failures: `marketmind stop`, `marketmind update`, the
migration script and `marketmind maintenance on` pause healing (the watchdog logs `healing paused`).
`marketmind start` / `marketmind maintenance off` resume it, and the flag expires after 2 hours so
self-healing can never stay off by accident. A plain `systemctl stop <unit>` is treated as a failure and
undone within a minute — use `marketmind stop` or maintenance mode for planned work.

## When something is wrong

1. Look at the **MIA servers** / **AIAD servers** terminals: incidents and restarts are printed in red/green.
2. `wsl -- marketmind health` → which layer fails.
3. `wsl -- marketmind incident` → latest report: unit state, health of all endpoints, ports, memory/disk,
   last 150 log lines (secrets redacted), restarts, and the AI analysis.
4. Deeper: `wsl -- mia doctor`, `journalctl -u mia-orchestrator -n 300`, `systemctl status 'mia-*' 'aiad-*'`.

| Symptom | Likely cause | Fix |
|---|---|---|
| Quotes STALE / `403 Kite` / "Quotes stale" pill | daily Kite token expired | MIA → Settings → Connect Zerodha |
| Fyers/Insight DELAYED off-market | Insight sends no source time when closed | expected; LIVE during market hours |
| `needs-human` incident | repeated crash after restarts | read the report's log lines + AI analysis; `marketmind restart` after fixing |
| Dashboard shows an old UI | a Windows process on :3000 | launcher stops it; never run `start-market-stack.ps1` |
| AIAD answers 401 | API restarted, token rotated; web proxy re-reads it | `systemctl restart aiad-web` |
| No AI analysis in reports | Ollama not reachable | `curl 127.0.0.1:11434/api/version`; start Ollama (Windows app or `systemctl start ollama`) |

## Fault-injection drill (test committee agent 1)

```bash
sudo systemctl kill -s KILL mia-orchestrator      # expect: systemd restart within ~5 s
sudo systemctl stop mia-tracker                    # expect: watchdog starts it within 60 s + incident
sudo systemctl kill -s STOP mia-athena             # freeze: expect health failures, restart after ~3 min + AI analysis
wsl -- marketmind incidents                        # reports exist, secrets redacted, analysis appended
```
