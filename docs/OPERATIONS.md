# MarketMind operator guide — when nobody is available to help

Everything here is safe to run during market hours unless it says otherwise. MarketMind never places orders, so
no command in this guide can trade. Run commands in **Windows PowerShell** (Start → "PowerShell") unless a line
starts with `$` inside WSL. `wsl -u root -- …` runs a command as administrator inside WSL.

## 0. The Desktop icons

| Icon | What it does | When |
|---|---|---|
| **MarketMind** | Starts WSL and every service, opens VS Code (two log terminals) and the dashboards | Every morning, and after any reboot |
| **Update MarketMind** | `git pull` + deploy + health check; rolls back by itself if the new version fails to install | Only outside market hours (it asks first during 09:00–15:35) |
| **Repair MarketMind** | Checks GPU/WSL/local AI/VS Code/terminal profile and fixes what it can; `-CheckOnly` changes nothing | When something about the machine (not the app) looks wrong |
| **MarketMind Terminal** | A WSL shell | To run the `$` commands below |

## 1. Every market morning (before 09:15 IST)

1. Click **MarketMind**. Wait for the browser tabs (≈1–2 min).
2. MIA → **Settings → Connect Zerodha** (the Kite token expires every day). Everything uses this one session.
3. Check everything is up:
   ```
   wsl -- marketmind health
   ```
   All lines must say **PASS**. The last line lists every service as `=ok`.
4. MIA → **Session control**: the four checks should turn PASS (recorder shows PASS after 09:00).
5. Snapshots recording (after 09:15 `last_minute` moves every minute):
   ```
   curl.exe -s http://localhost:8004/api/snapshots/status
   ```

## 2. Everyday commands

| Goal | Command |
|---|---|
| Is everything healthy? | `wsl -- marketmind health` |
| Full check (every service, every API route, every page, News as the browser sees it) with a written report | `wsl -u root -- marketmind verify` (report: `/var/log/marketmind/verify/<time>.md`) |
| Which services are running? | `wsl -- marketmind status` |
| Start everything | `wsl -u root -- marketmind start` |
| Restart everything (≈1 min, data is safe) | `wsl -u root -- marketmind restart` |
| Stop everything (also pauses the watchdog) | `wsl -u root -- marketmind stop` |
| Restart one service | `wsl -u root -- systemctl restart mia-orchestrator` (names in §6) |
| Live logs of MIA / AIAD | `wsl -- marketmind watch mia` · `wsl -- marketmind watch aiad` |
| Last log lines of one service | `wsl -u root -- journalctl -u mia-athena -n 100 --no-pager` |
| What went wrong recently (watchdog reports) | `wsl -- marketmind incidents` then `wsl -- marketmind incident <file>` |
| Deployed version | `wsl -- mia version` |
| Deep self-check of MIA | `wsl -- mia doctor` |
| Kite session state | `curl.exe -s http://localhost:8000/broker/kite/status` |
| Today's risk state (trades, losses, last stop) | `curl.exe -s http://localhost:8002/api/tracker/risk-day` |
| Trading mode (must be `"mode":"SHADOW"`) | `curl.exe -s http://localhost:8001/api/orchestrator/status` |
| Telegram forwarding (must be `"forwarding_enabled": false`) | `curl.exe -s http://localhost:8001/api/orchestrator/inbox` |

The **watchdog** checks every service each minute and restarts a broken one by itself (at most 3 times per hour
per service, then it writes an incident and waits for you).

## 3. Something is wrong — what to do

| Symptom | Do this |
|---|---|
| A `marketmind health` line says **FAIL** | Wait 2 minutes (the watchdog may be fixing it), run health again. Still FAIL: `wsl -u root -- systemctl reset-failed <service>` then `wsl -u root -- systemctl restart <service>` |
| `AIAD API … FAIL` right after an update or restart | Same as above for `aiad-api`. MIA keeps working without AIAD (AI is advisory only) |
| Dashboard (localhost:3000) does not open | `wsl -- marketmind health`; if WSL itself is not running, click **MarketMind** |
| "Kite session expired" / prices stale / Insight empty | MIA → Settings → Connect Zerodha again. Then `wsl -u root -- systemctl restart mia-insight-data` |
| News page shows "Failed to fetch" | `wsl -u root -- marketmind verify` — the "news from …" lines say whether the API answers and whether the browser is allowed (CORS); the report has Athena's error lines. Quick try: `wsl -u root -- systemctl restart mia-athena`, wait 1 min, reload |
| Insight (:4173) panels empty during the session | Check Kite (above); `curl.exe -s http://localhost:8004/health` must say `"kite_logged_in": true` |
| Snapshots not recording after 09:15 | `curl.exe -s http://localhost:8004/api/snapshots/status` → read `last_error`; usually Kite login; then `wsl -u root -- systemctl restart mia-insight-data` |
| Every decision says NO_TRADE | Normal. Read the reasons in the Orchestrator. `DAILY_RISK_STATE_UNAVAILABLE` → `wsl -u root -- systemctl restart mia-tracker`; `OPTION_*_UNAVAILABLE` → Kite login / before 09:15 |
| "Daily loss of Rs … reached the Rs 2,500 limit" | Working as intended: no new entries for the rest of the day |
| The PC rebooted | Click **MarketMind**, then Connect Zerodha, then health |
| WSL will not start / everything is down | PowerShell: `wsl --shutdown`, wait 10 s, click **MarketMind** |
| AI answers are slow or failing | Ignore during the session (advisory only). To switch AI off for MIA: `wsl -u root -- sh -c "echo AIAD_VALIDATION=off >> /etc/mia/orchestrator.env && systemctl restart mia-orchestrator"` |
| Update says "git pull failed (local changes or a diverged branch)" | Updates after 5 Oct back up and realign by themselves. On an older copy, in PowerShell inside the MarketMind folder: `git stash push -u -m before-update`, `git branch backup-before-update`, `git fetch origin`, `git checkout main`, `git reset --hard origin/main`, then **Update MarketMind** again (your old state stays in the stash and the backup branch) |
| Git says `Unable to create '...\.git\index.lock': File exists` | Another Git is running or one crashed. Close VS Code and the Update/Repair windows; `Get-Process git -ErrorAction SilentlyContinue` must print nothing (wait, or restart the PC); then `Remove-Item .git\index.lock` in the MarketMind folder and repeat the command |
| Update says "Refusing: /opt/mia has local changes" | It now lists the files. Generated `aiad/build` files are discarded automatically; anything else: send the list to the developers |
| Health shows `AIAD API … HTTP 502` | `wsl -u root -- systemctl reset-failed aiad-api` then `wsl -u root -- systemctl restart aiad-api`; if it keeps failing, run **Update MarketMind** (fix T-168) |
| Disk getting full | `wsl -- df -h /` and `wsl -u root -- du -sh /var/lib/aiad /var/lib/mia /opt/marketmind`. Retention: AIAD `AIAD_REQUEST_DETAIL_DAYS` in `/etc/aiad/aiad.env`, snapshots `INSIGHT_SNAPSHOT_DAYS` in `/etc/mia/orchestrator.env` (restart the service after changing) |

## 4. An update broke something — roll back

Updates roll back by themselves when the install fails **or when the release check (`marketmind verify`) fails
afterwards** — the previous version is redeployed and checked again; the FAIL report shows what broke. If the new version installs but behaves badly:

1. See the previous versions: `wsl -- tail -5 /var/log/mia-deploy.log` (each line: `old -> new`).
2. Go back to a known-good version (tags are listed with `wsl -- git -C /opt/marketmind tag -l "known-good-*"`):
   ```
   wsl -u root -- marketmind update known-good-2026-10-05
   ```
   or to a commit from the log: `wsl -u root -- marketmind update <commit>`.
3. `wsl -- marketmind health`.

Do not update during market hours unless something is already broken.

## 5. Safety rules (never change these yourself)

- Mode stays **SHADOW** (`/api/orchestrator/status`); Telegram forwarding stays **OFF** (`/api/orchestrator/inbox`).
- MarketMind never places, modifies or cancels orders. Your manual trades are separate — note them on
  **Session control → Note something odd** (contract, side, entry/exit time and price) for the after-close review.
- Never paste tokens, passwords or account numbers into notes, chats or tickets.

## 6. Services, ports and where data lives

| Service (unit) | Port | Purpose |
|---|---|---|
| `mia-athena` | 8000 | Kite session, quotes, news, portfolio |
| `mia-orchestrator` | 8001 | Decisions, risk, ideas, approval inbox (dashboard at /dashboard) |
| `mia-tracker` | 8002 | Trade lifecycle and the daily risk state |
| `mia-client` | 3000 | MIA dashboard (Session control, System links, News, Settings) |
| `mia-insight-data` | 8004 | Option chain / OI analytics / instruments from Kite; minute snapshots |
| `mia-insight` | 4173 | Insight dashboard (Kite data) |
| `mia-insight-reference` | 4174 | Original Insight (remote server), comparison only |
| `aiad-api` / `aiad-web` | 8766 / 3100 | AI app (advisory only) |
| Ollama (Windows app) | 11434 | Local AI models |

| Data | Where |
|---|---|
| Decisions + evidence + AI validations | `/opt/mia/orchestrator/data/orchestrator.sqlite3` |
| Option-chain minute snapshots | `/var/lib/mia/insight-data/snapshots.db` |
| Session notes and screenshots | MIA Session control (`/opt/mia/athena/app/ai/data/session/`) |
| Remote-vs-Kite comparisons | `/opt/marketmind/evidence/insight-reference/compare-*/report.md` |
| Watchdog incidents | `/var/log/marketmind/incidents` |
| Deploy history | `/var/log/mia-deploy.log`, `/var/log/marketmind-install.log` |

Full Monday procedure: [`MONDAY_RUNBOOK.md`](MONDAY_RUNBOOK.md). Tickets and owners: [`BOARD.md`](BOARD.md).
