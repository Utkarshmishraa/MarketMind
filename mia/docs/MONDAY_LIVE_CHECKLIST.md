# Monday 5 October 2026 — Live Session Checklist

> **Use this before every live session.** Complete all REQUIRED items before 09:10 IST.
> If any REQUIRED item fails, keep TEST mode ON and do not enable alert forwarding.

---

## Pre-session (before 09:10 IST)

### 1. Kite access token (REQUIRED)
- [ ] Log in to Kite web and refresh the access token
- [ ] Use MIA Settings → Connect Zerodha to persist the session in the installed WSL Server service. Do not copy tokens into checkout files or launch the Windows stack.
- [ ] Reconnect after 06:00 IST on the session day; Kite tokens expire at 06:00 the next day ([Kite documentation](https://www.kite.trade/docs/connect/v3/user/)).
- [ ] No restart is required after reconnect with the 4 Oct credential refresh fix. Verify actual quotes and candles, rather than credential presence alone.
- [ ] Run `wsl -- marketmind health`; in Orchestrator Markets confirm NIFTY 5m/15m/1h/daily charts. At market open quotes must have genuine fresh exchange timestamps.

### 1b. WSL env sync (if any `.env` file changed since last setup)
- [ ] Broker reconnect is handled through Settings; never replace `/etc/mia/orchestrator.env` with an old checkout `.env`.
- [ ] For intentional service configuration changes only, review the installed `/etc/mia/orchestrator.env` and restart `mia-orchestrator` under systemd. Preserve SHADOW and forwarding OFF.

### 2. TEST mode state (REQUIRED)
- [ ] Check: `curl http://127.0.0.1:8001/api/orchestrator/test-mode`
- [ ] Must be `{"enabled": false}` before going live
- [ ] If TEST mode is on: open `replay_lab/settings.yaml`, set `enabled: false`, restart Orchestrator

### 3. Stack health (REQUIRED)
- [ ] Run `scripts/mia-logs.ps1 -Level error` — no new errors since last restart
- [ ] `curl http://127.0.0.1:8001/health` → `"orchestrator": "healthy", "server": "healthy"`
- [ ] Orchestrator worker running: logs show "Ideas worker started" or "scan pass complete"

### 4. Alert forwarding (REQUIRED — must be OFF)
- [ ] `curl http://127.0.0.1:8001/api/orchestrator/inbox` → forwarding field is `false`
- [ ] Do NOT enable forwarding until you have reviewed at least one live session in the inbox
- [ ] Keep Orchestrator trading mode SHADOW for this observation session. A reviewed session alone is insufficient for ALERT release: the independent strategy report, current provider agreement, complete approved plan and frozen candles are still required.

### 4b. Record the real session (REQUIRED for subsequent validation)
- [ ] Before 09:15 IST start the existing recorder inside WSL and leave it running through 15:35: `cd /opt/mia && .venv/bin/python -m replay_lab.tools.live_session_recorder --date 2026-10-05 --stop 15:35`.
- [ ] Recorder is not automatically running merely because service health passes. Its event evidence belongs under `/opt/mia/replay_lab/data/live_sessions/2026-10-05/`.
- [ ] Verify Insight index source/time at market open. Its option route is `/api/market/option-chain/NIFTY`; closed, untimed or symbolic-expiry responses must stay unavailable to risk analysis.

### 5. NIFTY plan for 09:30 (REQUIRED)
- [ ] Check last close and prior-day structure (live chart `/chart` page, interval=day)
- [ ] Note directional bias (CE or PE) from the Orchestrator dashboard
- [ ] Note approximate opening-range levels to watch

---

## At market open (09:15–09:45 IST)

### 6. Opening-range watch
- [ ] Observe NIFTY 5m candles on live chart page (5m interval)
- [ ] Note high and low of the 9:15 and 9:20 candles
- [ ] Check Orchestrator `/dashboard` for any WATCHLIST events by 09:30

### 7. Inbox volume check
- [ ] `curl http://127.0.0.1:8001/api/orchestrator/inbox` — note initial count
- [ ] If count exceeds expected budget (>5 in first 30 min), check for TEST mode leakage

---

## During session (09:45–15:00 IST)

### 8. Monitoring
- [ ] Check `/dashboard` every 15–30 minutes for new ideas
- [ ] `scripts/mia-logs.ps1 -Service orchestrator -Tail 20` to spot errors
- [ ] Note any "database is locked" or timeout errors for post-session review

### 9. Screenshot intake
- [ ] For each signal or trade seen during the session: share screenshot with Claude
- [ ] Claude will file under `evidence/daily_trades/2026-10-05/` and update the index

---

## After session (after 15:30 IST)

### 10. Archive the session (T-001 output)
- [ ] **Skip on 5 Oct** (deployed version overwrites stored history; archived later with the fixed tool, board T-107): `replay_lab/tools/fetch_minute_history.py` archives today's bars
  ```
  python -m replay_lab.tools.fetch_minute_history --from 2026-10-05 --to 2026-10-05
  ```
- [ ] Verify files exist under `replay_lab/data/minute_history/minute/2026-10-05/`

### 11. Replay vs live comparison (T-003 — do after T-001)
- [ ] Run replay from Monday's archive
- [ ] Compare events: timing, symbols, number of watchlists vs live inbox

### 12. End-of-day review
- [ ] Review inbox: how many ideas, which triggered, any misses?
- [ ] Note any "why did this not fire?" questions for tomorrow's debugging
- [ ] Update `docs/PROJECT_TRACKER.md` with T-001 and T-003 status

---

## Reminder: what this session cannot do
- **No order execution** — all activity is research and monitoring only
- **Nothing leaves the app** — alerts stay in the Orchestrator inbox only
- **No live trade decisions from the AI** — Server and Orchestrator advise; you decide

---

*Owner: User (execute) + Claude (live-session recorder T-001) + Codex (Kite launcher T-004)*
