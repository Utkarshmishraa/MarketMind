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
| **Enable LAN Access** / **Disable LAN Access** | Open MIA from the phone or another PC on home Wi-Fi behind a login, or switch that off again (§11) | Once; again when the PC's Wi-Fi address changes |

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
| Runtime data permissions (T-215): report / correct | `wsl -u root -- marketmind perms check` · `wsl -u root -- marketmind perms fix` |

The **watchdog** checks every service each minute and restarts a broken one by itself (at most 3 times per hour
per service, then it writes an incident and waits for you).

## 3. Something is wrong — what to do

| Symptom | Do this |
|---|---|
| A `marketmind health` line says **FAIL** | Wait 2 minutes (the watchdog may be fixing it), run health again. Still FAIL: `wsl -u root -- systemctl reset-failed <service>` then `wsl -u root -- systemctl restart <service>` |
| `AIAD API … FAIL` right after an update or restart | Same as above for `aiad-api`. MIA keeps working without AIAD (AI is advisory only) |
| Dashboard (localhost:3000) does not open | `wsl -- marketmind health`; if WSL itself is not running, click **MarketMind** |
| "Kite session expired" / prices stale / Insight empty | MIA → Settings → Connect Zerodha again. No restart needed: Insight data reads the new token on its next request (`insight_data/kite.py` `credentials()`) |
| Desk AI says unavailable; `curl -s localhost:8000/ai/status` shows `"error": "AIAD HTTP 401"` | AIAD rejects MIA's client token (revoked or stale). After 15:45: `marketmind update $(git -C /opt/mia rev-parse HEAD)` re-registers the MIA client; never print the token. The desk keeps working without AI |
| News page shows "Failed to fetch" | `wsl -u root -- marketmind verify` — the "news from …" lines say whether the API answers and whether the browser is allowed (CORS); the report has Athena's error lines. Quick try: `wsl -u root -- systemctl restart mia-athena`, wait 1 min, reload |
| Insight (:4173) panels empty during the session | Check Kite (above); `curl.exe -s http://localhost:8004/health` must say `"kite_logged_in": true` |
| Snapshots not recording after 09:15 | `curl.exe -s http://localhost:8004/api/snapshots/status` → read `last_error`; usually Kite login (log in again; the next snapshot picks the token up by itself) |
| Every decision says NO_TRADE | Normal. Read the reasons in the Orchestrator. `DAILY_RISK_STATE_UNAVAILABLE` → `wsl -u root -- systemctl restart mia-tracker`; `OPTION_*_UNAVAILABLE` → Kite login / before 09:15 |
| DAILY_BUDGET_USED "Realised net loss today ₹… has used your daily budget ₹… (3 R)" | Information only (D-006, T-400): nothing is blocked and no order is placed. The daily budget is `daily_limit_r` x 1R, and 1R is your `risk_pct` x Kite start-of-day cash (GET /api/orchestrator/risk-day). You decide whether to trade on |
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

### Restore a SQLite backup (T-565)

Before T-565 (pooled connections + `synchronous=NORMAL`) every live database was copied with the SQLite online
backup API while the services ran: `/var/lib/marketmind/db-backups/2026-10-09-t565/`. File names are the source path
with `/` replaced by `__` (e.g. `opt__marketmind__mia__orchestrator__data__orchestrator.sqlite3`). `MANIFEST.json`
lists source, size, sha256, `quick_check` and row counts per table; `pairs.json` maps each copy to its source.
Restoring throws away everything written after the backup, so do it only outside 08:15-15:45 and only when needed.

1. Stop the services that write the file (orchestrator.sqlite3: `mia-orchestrator`; tracker.sqlite3: `mia-tracker`;
   snapshots.db: `mia-insight-data`; news.db: `mia-athena`):
   `wsl -u root -- systemctl stop mia-orchestrator`
2. Check the copy: `wsl -u root -- sha256sum /var/lib/marketmind/db-backups/2026-10-09-t565/<copy>` must match the
   manifest.
3. Keep the current file, then put the copy in place with its owner and mode (the `-wal`/`-shm` files belong to the
   old file and must go with it):
   ```
   wsl -u root -- bash -c 'D=/opt/marketmind/mia/orchestrator/data; B=/var/lib/marketmind/db-backups/2026-10-09-t565
     mkdir -p $D/replaced && mv $D/orchestrator.sqlite3* $D/replaced/
     cp -p $B/opt__marketmind__mia__orchestrator__data__orchestrator.sqlite3 $D/orchestrator.sqlite3'
   ```
4. `wsl -u root -- systemctl start mia-orchestrator`, then `wsl -- marketmind health`.
5. Delete `$D/replaced/` only once the restored service has run a full session without problems.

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
| `aiad-api` / `aiad-web` | 8766 / 3100 | AI app (advisory only) |
| Ollama (Windows app) | 11434 | Local AI models |

| Data | Where |
|---|---|
| Decisions + evidence + AI validations | `/opt/mia/orchestrator/data/orchestrator.sqlite3` |
| Option-chain minute snapshots | `/var/lib/mia/insight-data/snapshots.db` |
| Training-data archive (snapshots + 1-minute bars per session, T-183) | `/var/lib/mia/insight-data/archive/YYYY-MM-DD/` |
| 1-minute bars (`fetch_minute_history`) | `/opt/mia/replay_lab/data/minute_history/` |
| Session notes and screenshots | MIA Session control (`/opt/mia/athena/app/ai/data/session/`) |
| Watchdog incidents | `/var/log/marketmind/incidents` |
| Deploy history | `/var/log/mia-deploy.log`, `/var/log/marketmind-install.log` |

**Who may touch runtime data (T-215).** Every database (with its `-wal`/`-shm`), log, replay folder and cache above
belongs to the service user `mia`: directories `2750` (setgid), files `0640`, nothing world-writable. Credentials
are never group-readable: `/opt/mia/athena/app/ai/.env.local` is `600 mia:mia`; `/etc/mia/athena.env`,
`/etc/mia/orchestrator.env` and `/etc/aiad/aiad.env` are `600 root:root` (systemd reads them as root). Every
MIA/AIAD service runs with `UMask=0027`, so new files start that way.
**Operator read access (T-228 / D-11, user 9 Oct 2026):** the installer adds your WSL login user (`SUDO_USER`, else
the first uid >= 1000 login account; never root or `mia`) to group `mia` (`scripts/operator-group.sh`), so you can
read databases and logs without sudo after the next WSL login (`wsl --shutdown`, then reopen). Writing still needs
`sudo -u mia`.

- `wsl -u root -- marketmind perms check` lists world-writable paths, paths owned by anyone other than `mia`
  (for example a `replay.sqlite3-wal` left by a replay run as your own user) and wrong credential modes. It never
  opens credential files.
- `wsl -u root -- marketmind perms fix` corrects them in place. It is idempotent and safe while services run (they
  all run as `mia` and keep read/write); install, `marketmind update` and Repair run it automatically.
- Roots covered: `orchestrator/data`, `trade_tracker/data`, `telegram_bot/data`, `athena/data`,
  `athena/app/ai/data`, `replay_lab/data`, `replay_lab/reports`, `insight_data/.cache`, `logs` (under `/opt/mia`),
  `/var/lib/mia/insight-data` and `/var/lib/aiad`. Symlinks are never followed.
- Run replays or scripts that write this data as the service user, never as yourself:
  `wsl -u root -- runuser -u mia -- ...` (otherwise the service later hits "attempt to write a readonly database").
- Reading the data as your own user now needs root (`wsl -u root -- ...`); `mia doctor`, `marketmind status`,
  `health` and `incidents` still work without root.

## 7. Training-data archive (T-183)

The Kite subscription ends around **4 Nov 2026**; every recorded session before then cannot be fetched again.
After each session the timer `mia-insight-archive.timer` (weekdays 15:50 and 20:00 IST; a run missed while the PC
was off happens at the next start) exports every completed, not yet archived session to
`/var/lib/mia/insight-data/archive/YYYY-MM-DD/`:

- `chain_snapshots`, `chain_rows`, `index_snapshots` `.jsonl.gz` — that day's minute option-chain snapshots;
- `minute_bars.jsonl.gz` — that day's candles from the `fetch_minute_history` files (added on a later run when the
  bars are fetched after the archive was written; the original files are never changed);
- `manifest.json` — row counts per table and symbol, sha256 and size of each file, creation time, code commit.

Snapshot pruning (`INSIGHT_SNAPSHOT_DAYS`) **never deletes a day without a verified archive** that holds all of
its snapshots; kept days are reported in the Operations log (`insight_snapshot_prune_kept`).

| Task | Command (PowerShell) |
|---|---|
| Archive now | `wsl -u root -- systemctl start mia-insight-archive` then `wsl -u root -- journalctl -u mia-insight-archive -n 20` |
| Did it run? | `wsl -- systemctl list-timers mia-insight-archive.timer` |
| What is archived, sizes, estimate to 4 Nov | `wsl -u root -- runuser -u mia -- env INSIGHT_DATA_CACHE=/var/lib/mia/insight-data PYTHONPATH=/opt/mia /opt/mia/.venv/bin/python -m insight_data.archive --list` |
| Check every checksum | same command with `--verify` (exit code 1 and `FAILED` lines when a file is damaged) |
| Restore a day into a separate database | same command with `--restore 2026-10-05 --db /var/lib/mia/insight-data/restored.db` (without `--db` it loads into the live `snapshots.db`; minutes already there are kept) |

Settings (in `/etc/mia/orchestrator.env`; defaults in brackets): `MIA_ARCHIVE_DIR`
[`/var/lib/mia/insight-data/archive`], `INSIGHT_ARCHIVE_REQUIRED` [on; `off` lets pruning delete unarchived days],
`MIA_MINUTE_HISTORY_DIR` [`/opt/mia/replay_lab/data/minute_history`], `MIA_ARCHIVE_UNTIL` [2026-11-04, for the
estimate], `MIA_ARCHIVE_CLOSE_MARGIN_MIN` [10]. One session is about 3-4 MB (2 symbols x 375 minutes x 82 strike
rows, plus about 1 MB of bars for 235 symbols), about 75 MB until 4 Nov. Copy the archive folder off the machine
(e.g. to `D:\`) from time to time: `wsl -u root -- cp -r /var/lib/mia/insight-data/archive /mnt/d/MarketMind-archive`.

Full Monday procedure: [`MONDAY_RUNBOOK.md`](MONDAY_RUNBOOK.md). Tickets and owners: [`BOARD.md`](BOARD.md).

## 8. New since 5 Oct 2026 (what each piece does and how to check it)

| Piece | Check | If it is wrong |
|---|---|---|
| Release gate (every push) | `wsl -d Ubuntu-22.04 -- bash /mnt/c/DONOTDELETE/MarketMind/scripts/release-gate.sh HEAD` ends with RELEASE GATE PASSED | Do not push; the FAIL lines name the suite and test |
| Risk gate on approval cards (T-181) | Each pending card shows PASS / BLOCK / UNAVAILABLE with reasons; reward:risk 1.5 comes from `mia/config/risk.yaml`; the per-trade and daily rupee checks are removed from the gate (T-400: size is shown against 1R = your `risk_pct` x Kite start-of-day cash, advisory) | UNAVAILABLE "needs a live quote" is normal in phase 1; BLOCK means a limit is broken — the card is still shown |
| Trailing-stop notices | STOP_TRAILED cards give the new stop, current premium and next/final target (`exits.trailing` in `mia/config/ideas.yaml`) | Set `mode: "off"` there and deploy to stop them |
| Kite contract facts (T-189) | `curl -s localhost:8001/api/orchestrator/contract-facts` — NIFTY FRESH after 08:35 IST | CONTRACT_FACTS_MISSING/EARLY blocks NIFTY decisions on purpose: check Insight data :8004 is up |
| After-close batches (T-024) | `wsl -- systemctl list-timers mia-batches.timer`; `wsl -u root -- journalctl -u mia-batches -n 50` | It retries missed days on the next run; exit 75 (busy) is normal |
| Historical backtest (T-190) | Approval cards show a Backtest row (REAL_OPTION or MODELLED); `docs/BACKTEST.md` | "UNAVAILABLE" until the nightly fetch/run has data for that symbol; fetches never run 08:45-15:45 IST |
| Manual trade journal (T-166) | MIA Session control → Manual trades; records are evidence only | Never changes MIA's risk or notifications |
| AIAD model admission (T-117) | AIAD → Overview → Model admission: why a model is allowed or refused (VRAM/RAM after reserves) | A refusal means the model is not loaded at all — see the reason shown |

## 9. Why one machine works and another does not (same code)

Each machine keeps its own state that is never in git: the daily Kite login, replay data (stock list and bars),
1-minute history, backtest stats, the news cache and the loaded AI model. `wsl -u root -- marketmind verify` now
ends with **Machine readiness**: every missing piece is a WARN line with the exact fix.

```powershell
wsl -u root -- marketmind data status                 # what this machine has
wsl -u root -- marketmind data bootstrap              # build it from this machine's Kite login (after 15:45)
wsl -u root -- marketmind data export /mnt/c/Users/Public/mia-data.tgz   # on the machine that has it
wsl -u root -- marketmind data import /mnt/c/Users/Public/mia-data.tgz   # on the new machine
```
Export/import never includes databases, `.env` files or tokens; each machine still logs in to Kite itself.


## 10. After-market study across machines

The live session runs on the RTX 5070 Ti; the after-market study can run on another machine (RTX 2060).
`marketmind data export` deliberately carries no databases, so the session's evidence moves with
`marketmind session`:

**How to (3 steps)**
1. On the 5070 Ti, after 15:50: `wsl -u root -- marketmind session export /mnt/c/Users/<you>/Desktop/mia-2026-10-05.tgz`
2. Copy `mia-2026-10-05.tgz` to the study machine (USB / your own cloud folder; it holds your trade data).
3. On the study machine: `wsl -u root -- marketmind session import /mnt/c/Users/<you>/Desktop/mia-2026-10-05.tgz`

| Command | What it does |
|---|---|
| `marketmind session export [--date YYYY-MM-DD] <file.tgz>` | Default date: today (IST). Safe while services run. |
| `marketmind session import <file.tgz>` | Extracts into `/var/lib/mia/study/<hostname>-<date>/` (`mia`, 750/640), verifies every sha256, prints the study commands |
| `marketmind session list` | Imported studies (host, session, commit, files, size, import time) |

**What the archive holds.** Consistent online copies (SQLite backup API, read-only source, `busy_timeout` 30 s,
WAL included) of the Orchestrator database (decisions, ideas and idea events, approval inbox, Operations events),
the Trade Tracker database (tracked setups and **personal trades**) and the notifier database when present; that
day's recorder log, Session-control notes/screenshots and Insight archive; the batch scheduler state; that day's
watchdog incidents and verify reports; the day's journald log of every `mia-*`, `aiad-*` and `marketmind-*` unit
(credential-looking values redacted); `manifest.json` with hostname, deployed commit, date, sha256 and size of
every file, table row counts and anything that was not found. Locations are read from `/etc/mia/mia.conf`, the
path keys of `/etc/mia/*.env` (no other line is read out), the units' `Environment=` and `config/batches.yaml`.

**Never in the archive.** `.env` files, tokens, secrets, credentials, keys, cookies and symlinks: export refuses
(exit 3) if any such path would be included. Athena's `news.db` (portfolio/fills) and AIAD data are not exported.

**Import never touches the live databases.** It refuses an archive with unsafe paths, a checksum mismatch or an
already imported study (remove `/var/lib/mia/study/<name>` to import again). Study the copy, for example:
```
S=/var/lib/mia/study/<hostname>-2026-10-05
cd /opt/mia && runuser -u mia -- env PYTHONPATH=/opt/mia /opt/mia/.venv/bin/python -m replay_lab.tools.session_review \
    --date 2026-10-05 --orchestrator-db $S/db/orchestrator.sqlite3 --session-dir $S/files/athena_session --out $S/review
cd /opt/mia && runuser -u mia -- env PYTHONPATH=/opt/mia /opt/mia/.venv/bin/python -m replay_lab.tools.scoreboard \
    --mode live --sessions 2026-10-05 --ideas-db $S/db/orchestrator.sqlite3 --out $S/scoreboard
cd /opt/mia && runuser -u mia -- env PYTHONPATH=/opt/mia MIA_ARCHIVE_DIR=$S/files/insight_archive INSIGHT_DATA_CACHE=$S \
    /opt/mia/.venv/bin/python -m insight_data.archive --restore 2026-10-05 --db $S/db/snapshots-2026-10-05.db
```
If the Insight archive is listed as missing, run `wsl -u root -- systemctl start mia-insight-archive` on the 5070 Ti
first and export again (`--force` replaces the file).

**The file contains your account and trade data.** Move it only between your own machines; never share it,
attach it to tickets or commit it. Tests: `bash scripts/test-session-export.sh` (no root needed).

## 11. LAN access: phone and other PC at home, READ-ONLY (T-231, T-380)

Open MIA from the phone or another computer **on the same home network only**, behind a passcode, **read-only**.
Nothing is opened to the internet (no public IP; for away-from-home use the Tailscale scripts, T-304). Every MIA
service keeps listening on 127.0.0.1; this PC's `localhost:3000` is unchanged and never asks for a login.

**READ-ONLY:** viewing only; approve/skip/settings writes are refused (HTTP 403) until HTTPS exists. Remote pages
carry the response header `X-MIA-Access: read-only`.

**Switch ON** (MarketMind Tools > `lan-on`, or `Enable-LAN-Access.cmd`):

1. Windows must call the home Wi-Fi a **Private** network (Settings > Network & internet > Wi-Fi > your network >
   Private network). The script refuses on a Public network.
2. Type a passcode twice (at least 8 characters, hidden; Enter keeps the current one).
3. The script switches the gateway on, adds the port proxy and the firewall rule, then **tests every layer from
   this PC** and prints PASS/FAIL:
   (a) `mia-lan-gateway` active in WSL, (b) gateway answers on 127.0.0.1:3001 inside WSL, (c) Windows reaches the
   gateway, (d) port proxy + IP Helper, (e) firewall rule enabled on the Private profile and the adapter is
   Private, (f) `http://<LAN IP>:3000/login` loads and `/api/...` without login answers 303/401/403.
4. Open the printed address (e.g. `http://192.168.1.14:3000`) on the phone / other PC and enter the passcode.

If (c) fails (WSL localhost forwarding off or broken after a WSL restart), the script **falls back** to the WSL VM
address (`wsl hostname -I`, a private 172.x address only this PC can reach): the gateway also listens there and
the port proxy points to it. That address changes when WSL restarts: run Enable LAN Access again. With
`networkingMode=mirrored` the loopback path works and is used (the port proxy stays: skipping it would need the
gateway to listen on the LAN address, which the 127.0.0.1-only rule forbids).

**Switch OFF** (`lan-off`, `Disable-LAN-Access.cmd`): removes the port proxy and the firewall rule, stops the
gateway and **verifies** nothing answers on `<LAN IP>:3000` ([PASS] LAN access is OFF).

**Devices** (`lan-devices`, or `Set-PhoneAccess.ps1 -ListDevices | -AllowDevice <ip> | -RevokeDevice <ip>`):
with no device listed the firewall allows the whole local subnet. List the phone's and the other PC's IP
addresses to allow only them (stored in `%ProgramData%\MarketMind\lan-devices.json`, shared by all Windows users).
The gateway cannot see the client's address behind the Windows port proxy, so device control is the **firewall
rule's RemoteAddress**; the passcode stays required. Reserve the devices' addresses in the router (DHCP) or
update the list when they change.

**Diagnose** (`lan-diagnose`, `Diagnose-LAN-Access.cmd`, Diagnose LAN Access): read-only. All layer checks plus
DHCP change (this PC's address vs the stored one), `netsh interface portproxy show v4tov4`, firewall rule vs the
adapter's profile, third-party firewall / VPN adapters, `Test-NetConnection`, WSL curl, and the gateway's
last-hour traffic peak. Prints "Blocked at layer X: do Y" and saves
`%LOCALAPPDATA%\MarketMind\lan-diagnose-<stamp>.txt` (no secrets). If every layer passes on the PC but the phone
still cannot connect: same Wi-Fi (not guest, not mobile data), router "AP/client isolation" off, VPN on the phone
off.

**Traffic monitor:** the gateway writes one JSON line per minute (requests per class: page/api/static/events/
login) to its journal (`journalctl -u mia-lan-gateway`), a WARNING line when a minute exceeds
`MIA_WEB_RATE_ALERT_PER_MIN` (default 300) and refuses a 6th concurrently logged-in device
(`MIA_WEB_MAX_SESSIONS`, default 5; HTTP 429). Both in `/etc/mia/lan-gateway.env` (no secrets).

**Rules:** the port proxy and the firewall never use 0.0.0.0 / any or a public address and never the Public
profile; Tailscale proxies (100.64.0.0/10) are never touched. Wi-Fi traffic is plain HTTP (read-only for that
reason). A new passcode ends every login; 5 wrong passcodes in 15 minutes pause the login for the network.

## Keeping all logs: logging, retention and the nightly session bundle (T-251, R-077)

The requirement is that every log needed for post-market analysis is still there afterwards. Three layers do it;
all values live in one file, `mia/config/logging.yaml` (override any value with `MIA_<SECTION>_<KEY>`).

| Layer | What it holds | Kept |
|---|---|---|
| journald | one JSON line per application log record (time, level, service, logger, message, exception type and traceback, request id; credentials redacted) plus systemd/uvicorn lines of `mia-*`, `aiad-*`, `marketmind-*`, `ollama` (covers `mia-collector`) | at least 45 days even at the worst measured volume; up to 120 days |
| Operations collector (`orchestrator-observability.sqlite3`, T-567) | an index of events (requests, batch events, application warnings with message and traceback) | 14 days hot, then archived |
| Archive `/var/lib/mia/archive/<yyyy>/<mm>/` | `ops-events-<day>.jsonl.gz`, `ops-reports-<day>…`, `incidents-<day>.tar.gz` (each with a `.sha256`) and `bundle-<day>/` | indefinitely; low disk only warns |

**Numbers, before and after**

| | Before | After |
|---|---|---|
| journald | 500 MB / 30 days (a 361 MB storm day pushed a week out; real reach 3 days) | `SystemMaxUse=20480M`, `SystemKeepFree=10240M`, `MaxRetentionSec=120day`: 45 days x 360 MB (worst measured day) = 16.2 GB fits; normal days (17-50 MB) reach the 120 days |
| Application log messages | discarded (only logger name and exception class were kept) | message and traceback in journald and in Operations (message 2,000 / traceback 6,000 characters, credentials redacted) |
| Operations rows | deleted after 14 days, no copy | archived (compressed, checksummed, verified) then deleted after 14 days |
| Incident reports | deleted after 30 days | kept in the folder 400 days (T-265), then archived (verified) and only then removed from the folder |
| Operations volume | 34,306 empty `athena.app` INFO rows/day (23 %), every successful request recorded | plain INFO records stay in journald only; fast successful GETs recorded for 25 % (`sampled` says so), errors, writes and slow requests always |
| Session record | manual export, or 16:15 Windows task (before minute bars and the scoreboard) | bundle after the batches at 19:20 IST, rerun 08:00 next morning if incomplete; study report published at 19:45 |

**Archive-before-prune.** The Orchestrator archives whole UTC days of `operational_events` and `operational_reports`
older than the window, re-reads the file, compares every row key and only then deletes those rows. If the archive
cannot be written, nothing is deleted and a warning appears in Operations. The watchdog does the same for incident
files once a day (`marketmind logs archive-incidents`). Safe to run repeatedly.

**Nightly session bundle** (`marketmind-session-bundle.timer`, Mon-Fri 19:20 IST plus Tue-Sat 08:00 IST):
waits up to 90 minutes for `market_events`, `insight_archive`, `minute_history` and `scoreboard`, then writes
`bundle-<day>/` with the session export (Orchestrator DB reduced to day-1..day+1 for the evidence/telemetry tables),
`journal.jsonl.gz`, `ops_events.jsonl.gz`, `scoreboard/` and `manifest.json` (sha256 of every file, `complete`,
reasons). A bundle with missing jobs is marked INCOMPLETE and replaced by the next run; a complete bundle is never
replaced by an incomplete one. Off-VM mirror (T-265): `archive.mirror: auto` puts a verified copy in the Windows
owner's `%LOCALAPPDATA%\MarketMind\bundles` (through `/mnt/c`); every run also copies earlier bundles the mirror
missed. Mirror copies older than `archive.mirror_keep_days` (60) are removed only while the local bundle verifies;
the bundles in the archive are never deleted. An unreachable mirror or low free space writes an incident file and
never deletes. `marketmind session verify [--date D]` re-checks every sha256 (local and mirror): exit 0 all good,
1 a mismatch, 2 no bundle. Incident reports stay in the folder 400 days, then go into a verified archive tarball.

**Commands (run inside WSL as root, or `wsl -u root -- marketmind ...`)**

- `marketmind logs coverage` - date range in journald, Operations DB, archive and bundles, gaps and failures.
- `marketmind logs show --service orchestrator --since "2 hours ago" --grep "error"`; `--day 2026-10-05` reads the
  bundle when journald no longer has the day.
- `marketmind session bundles` (also in `marketmind session list`), `session bundle [--date D] [--force]`,
  `session bundle-status`, `session bundle-verify --all`.
- `marketmind logs journald-conf [--install]` shows or applies the journald limits (done by every install/update;
  file `/etc/systemd/journald.conf.d/zz-marketmind.conf`, named to sort after the older `mia.conf`).

**Telemetry and decision evidence have their own files (T-567).** Next to `orchestrator.sqlite3` (trading data only):

| File | Holds | Hot window (`mia/config/logging.yaml`, to calibrate) |
|---|---|---|
| `orchestrator-observability.sqlite3` | `operational_events`, `operational_reports` | `retention.operations_events_days` 14 |
| `orchestrator-evidence.sqlite3` | `decision_evidence` (append-only; UPDATE/DELETE blocked except by retention) | `retention.decision_evidence_days` 30 |

Older days of both are archived first (`ops-events-<day>`, `decision-evidence-<day>.jsonl.gz` + `.sha256`, kept
indefinitely) and only then deleted, hourly, by the Orchestrator (off the event loop). Telemetry is queued in memory and
written every 5 s or 500 rows in one transaction (`telemetry_writer`); a full queue (20,000) drops new events and logs
`telemetry_queue_overflow` with the count - a request is never blocked. `GET /api/operations/summary` shows the
writer's `queued / dropped / commits / written`.

*First start after the update:* the Orchestrator moves the old rows out of `orchestrator.sqlite3` in a background
thread (small chunks: copy, re-read and compare, then delete exactly those rows; an emptied old table is dropped). It
is idempotent and safe to stop at any time; the next start continues. Log line `side_store_migration` (complete,
rows moved per table, seconds); a row that does not match is kept and reported as a WARNING. Pruning waits until it is
done. At the 9 Oct size (~340 MB evidence, ~290 MB telemetry) expect a few minutes of extra disk I/O: deploy outside
market hours. Manual / install run (same code, idempotent; `U` = `MIA_USER` from `/etc/mia/mia.conf`):
`cd /opt/mia && sudo -u "$U" env PYTHONPATH=/opt/mia .venv/bin/python -m orchestrator.side_stores migrate --db orchestrator/data/orchestrator.sqlite3`

*Shrinking `orchestrator.sqlite3` (offline only, never while services run).* After the move the file keeps its size
(free pages are reused by new trading rows). To give the space back, once, outside market hours:

```bash
U=$(. /etc/mia/mia.conf; echo "$MIA_USER")
sudo systemctl stop mia.target                   # nothing may hold the database open (check: no mia-* unit active)
cd /opt/mia/orchestrator/data && df -h .         # VACUUM needs free space about the size of the file
sudo -u "$U" cp -p orchestrator.sqlite3 orchestrator.sqlite3.pre-vacuum   # backup; delete after a good restart
sudo -u "$U" /opt/mia/.venv/bin/python - <<'EOF'
import sqlite3
c = sqlite3.connect("orchestrator.sqlite3", isolation_level=None)
left = c.execute("SELECT name FROM sqlite_master WHERE name IN ('operational_events','operational_reports','decision_evidence')").fetchall()
assert not left, f"migration not finished: {left} (start the Orchestrator once, wait for side_store_migration complete)"
c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); c.execute("VACUUM")
print(c.execute("PRAGMA integrity_check").fetchone()[0])   # expect: ok
EOF
sudo systemctl start mia.target                  # or Start MarketMind
```

**Windows disk.** WSL cannot see the Windows drive's real free space. The mirror check in `marketmind logs coverage`
reports the free space at the mirror path (`/mnt/d/...`); the launcher/Update scripts and `marketmind verify` should
add a Windows-side check (WARN below 20 GB) - open item for the verify/launcher workstream.

## Signal engine (R-084, T-240..T-247): the 44/200 EMA pullback collector

`mia-collector` (:8005, loopback) streams ticks from Kite over ONE WebSocket, builds 1m/5m/15m/60m bars, runs the
44/200 EMA pullback rules and hands each TRIGGERED signal to the Orchestrator. It is **optional**: a missing engine never
makes the platform unhealthy, fails `marketmind verify` or rolls back an Update. Its numbers are **UNPROVEN and
UNCALIBRATED** (no backtest or live record on this system yet); it never places orders and never notifies.

**Mode (your decision).** `mia/config/signal_engine.yaml` -> `gateway.mode`:
`observe` (default) records signals and shows them in the dashboard **Engine strip**, no inbox item; `submit` lets the
Orchestrator create an approvable idea (family `INTRADAY_44EMA_PULLBACK`, UNPROVEN) in the approval inbox, where the
usual risk gate applies (with the committed `targets_r[0]=1.0` most signals will be BLOCKED by the 1.5 reward:risk gate: that is the
fail-closed behaviour, do not widen targets). Flip the file, then `sudo systemctl restart mia-collector`. Telegram stays off.

**CPU only.** The unit sets `CUDA_VISIBLE_DEVICES=""`, 2 threads and `DevicePolicy=closed` (no `/dev/dxg`, no NVIDIA node);
`signal_engine/guard.py` also refuses to import torch/cupy/cudf. Proof: `curl -s localhost:8005/health | jq .cpu_guard` and
`systemctl show mia-collector -p DevicePolicy`.

**Packages.** pyarrow, polars, duckdb and numba are installed best-effort by `mia update` (`requirements/signal-engine.optional.txt`,
constrained by the lock; a failure only warns). Without them `/health` says `DISABLED` / `MISSING_PACKAGE: numba, ...`; fix with
`sudo -u mia /opt/marketmind/mia/.venv/bin/pip install -c /opt/marketmind/mia/requirements/runtime.lock.txt -r /opt/marketmind/mia/requirements/signal-engine.optional.txt && sudo systemctl restart mia-collector`.

**After an Update (live machine).**
1. `marketmind verify`: the engine line may be WARN, never FAIL.
2. `curl -s localhost:8005/health | jq '.status,.reason,.packages,.cpu_guard,.indicator_backend,.warmup'`: expect `READY`, `OK`, four package versions,
   `cpu_guard.ok: true`, `indicator_backend: "numba"`, `warmup.state: "done"` (warm-up takes about 2-3 minutes after 08:45).
   Before the 09:15 open `ws` may be `idle`; `session_invalid` means Athena has no Kite token today (log in via MIA Settings).
3. `free -m` and `.wslconfig`: the engine stays under 400 MB RSS (`rss_mb`), 2 threads.
4. 09:16: `last_tick_age_s` under 10 and `symbols.ticking` close to `symbols.subscribed`.
5. Dashboard: Engine strip shows READY, `observe-only`, signals observed/submitted; "Signals today" lists each signal with its eight condition values.
6. After 15:40: `market_minds/bars_1m/` and `market_minds/ticks/` (under `replay_lab/data/`) hold today's partitions.

**Where data lives.** `replay_lab/data/market_minds/{spool,ticks,bars_1m,state}`; the SQLite state is excluded from `marketmind data export`.

## Change freeze, morning check, self-healing and drills (T-255, R-078)

The rules are in `docs/PROCESS.md`; the numbers are in **one file**, `deploy/ops.conf` (freeze window, disk and clock
limits, watchdog thresholds and back-off, drill budgets). The holiday calendar is `mia/config/market_calendar.json`.

**Change freeze.** On an NSE trading day, 08:30-15:45 IST, `Update MarketMind`, `Repair MarketMind` and
`marketmind update` **refuse**. Release window: 15:45-20:00. Between 20:00 and 08:30 before a trading day they warn.
Real incident only: `Update-MarketMind.ps1 -Force -Reason "what is broken"` (or `wsl -u root -- marketmind update
--force-reason "what is broken"`); the typed reason (10+ characters) is logged as an incident
(`marketmind incidents`, `%LOCALAPPDATA%\MarketMind\incidents`). `-Yes` never bypasses it. `Repair-MarketMind.ps1
-CheckOnly` is always allowed. `marketmind status` prints the machine role and the current freeze state.

**Morning check (08:30-09:00).** Double-click **Morning Check** (or `wsl -u root -- marketmind go-no-go`). One screen,
GO or NO-GO with reasons and the next action; read-only; logged to `/var/log/marketmind/verify/go-no-go-*.md` (a NO-GO
also writes an incident). Exit codes: 0 GO, 1 NO-GO, 2 not armed (not the live machine; `--any-machine` to look anyway).
A WARN never blocks (AI model, "not available in this build" fields, an unreachable clock reference). Any red: run the
session on the deployed release and fix after 15:45. The mia-collector (:8005) and AIAD are never required.

**Machine role.** Live machines are the names in `deploy/live-machines.txt` (WSL's hostname = the Windows computer
name); override with `MARKETMIND_ROLE=live|dev` or `MIA_ROLE` in `/etc/mia/mia.conf`. The go/no-go, the evening study
task and the Windows WSL watchdog only arm on live machines.

**Self-healing.** `watchdog.sh` (every minute) restarts a required service when its readiness fails (`/health` says
`ready: false`, or no 200) for `READY_FAIL_LIMIT` minutes, with back-off (`RESTART_BACKOFF_SECONDS`) and at most
`RESTART_BUDGET` restarts an hour, then files a needs-human incident. AIAD and mia-collector
are healed and reported but never make `platform` degraded in `/var/lib/marketmind/status.json`. The Windows task
**MarketMind WSL Watchdog** (live machines, every 2 minutes, installed by Update) starts WSL and the services if they
are down during market hours, logs `%LOCALAPPDATA%\MarketMind\wsl-watchdog.log` and shows a notification; it never
runs `wsl --shutdown`, `--update` or a restart. `Watch-MarketMindWsl.ps1 -DryRun` shows its decision.

**Fault drills (after 15:45, dev machine or live with `--i-know`).** `wsl -u root -- bash scripts/fault-drill.sh
[--dry-run] [--only kill9,stop,freeze,db-lock,kite]`: kill -9, stop and SIGSTOP of each required service (restart within
the budgets in `ops.conf`), a write-locked COPY of the Orchestrator DB, and a mock Kite-invalid that must turn the morning
check NO-GO. Refuses in market hours. Report: `/var/log/marketmind/drills/drill-<time>.md`.

**Release gate.** `scripts/release-gate.sh` now also runs the dashboard behaviour test (`node --test`), the ops tests and
a **browser smoke**: Orchestrator and Tracker from the archived commit on spare ports, temp databases, SIMULATED
fixtures, no Kite (`tests/e2e/`). No Chromium means the gate FAILS; `GATE_ALLOW_NO_BROWSER=1` skips it knowingly.

**Parallel release gate (T-642).** `scripts/release-gate-parallel.sh [commit]` runs the same suites as
`scripts/release-gate.sh` on bounded workers (`GATE_JOBS`, default 4; a next build, the client e2e and the mutation floor
count 2) and prints the same `[PASS]/[FAIL]/[SKIP]` lines, the same final line and exit codes, plus wall time per suite.
Python suites run on one export of the commit, the web clients on a second one; test files that assert on wall-clock time
(its `TIMING` list) run afterwards one pytest process per file with nothing else running. Measured 9-10 Oct on this
laptop: about 7 min against 15 min serial, same verdicts. `GATE_KEEP=1` keeps the per-suite logs. Swap it in only when
`pgrep -af release-gate` is empty (bash reads a running script from disk): `cp scripts/release-gate-parallel.sh
scripts/.release-gate.new && mv scripts/.release-gate.new scripts/release-gate.sh` (same-directory rename, never an
in-place edit), LF line endings.

**Runtime state inside the checkout (ADR-5): design only, nothing moved.** Databases, tokens and data still live under
`/opt/marketmind`, so a re-clone is not yet a safe repair. Target: `/var/lib/mia/{orchestrator,tracker,athena,replay,
batch,ops}` and `/var/lib/mia/secrets/kite.env` (600, service user), set through the existing environment variables
(`ORCHESTRATOR_DB_PATH`, `TRACKER_DB_PATH`, `ATHENA_KITE_ENV_FILE`, ...). Migration (separate PR, outside market hours):
stop services, copy with checksums, point units at the new paths, start, verify, keep the old copy until a clean
session, then remove; rollback = point units back. Prerequisite: a restore test from the nightly session bundle.

## F&O ban list (T-216)

NSE publishes the ban list as a static file; Kite has no ban-list API. Sources: `mia-ban-list.timer` (Mon-Fri 08:05, 08:40,
17:30 IST; one gentle request per attempt, attempts 90 s apart, trade date from the file header, skips a loaded list and closed
days, exits 0 when NSE is unreachable), the nightly `market_events` batch, and the **Load F&O ban list** panel on the Batch page
(paste NSE's text, symbols per line or comma-separated; tick "No stocks in ban" for an empty list). Check:
`systemctl list-timers mia-ban-list.timer`, `journalctl -u mia-ban-list -n 30`. The incident `FO_BAN_LIST_NOT_LOADED` clears as soon
as a list (even an empty one) is stored for the day.

## Scanner, per-stock indicators and the price-action pre-filter (R-088, T-310..T-312)

Display and observe only: no alert, no approvable item, no order. UNPROVEN, every threshold UNCALIBRATED (`scanner:` block of
`mia/config/signal_engine.yaml`, design `docs/designs/T-310-scanner.md`). The engine (:8005) computes it from the same ticks and
CLOSED bars as the signal rules: previous-day close/high/low (PDC, PDH, PDL), change and gap vs PDC, rising/falling/flat, breakout /
breakdown (a closed 5m bar beyond PDH/PDL when `confirm_on_close`), opening-range breakout, inside day, time-of-day relative volume.
- `GET :8005/scanner` and `GET :8005/indicators/{symbol}` (Orchestrator: `/api/orchestrator/scanner`, `/api/orchestrator/indicators/{symbol}`,
  GET-only, symbol `[A-Z0-9&-]`; engine down -> HTTP 502 with `engine: "UNREACHABLE"`). Engine DISABLED/DEGRADED/scanner off -> 200 with
  `stale: true`, a `reason` and empty lists. Unknown values are `null`, never 0.
- Check on a session day: `curl -s localhost:8005/health | jq .scanner` (stocks with PDC / PDH+PDL / volume profile / formed opening
  range, `stale_prev_session`, refreshes), `curl -s localhost:8005/scanner | jq '.universe,.ticking,.counts'`.
  `with_pdh_pdl` far below the stock count means the stored history lacks the previous trading day (PDH/PDL stay null on purpose; the
  engine falls back to its own stored bars of that day); run the nightly minute-history update.
- Pre-filter (`scanner.prefilter`, default on, `require_tag: false`): the CE rules run only while the 5m close is >= `min_move_pct` above
  PDC, the PE rules only while >= that far below; with `require_tag` also a breakout/ORB tag. Unknown inputs fail closed. The result is a
  condition `prefilter` on every signal and `data_quality.prefilter` (`passed`, `change_pct`, `tag`). Switch off with
  `scanner.prefilter.enabled: false` (restart the engine). The previous close now follows the design: the tick's value wins, a >0.3%
  difference to the stored close is logged as `pdc_mismatch`.
- Replay comparison (off / on / on + require_tag on the same cached history, descriptive only, nothing tuned):
  `cd /mnt/c/DONOTDELETE/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m signal_engine.replay_report --prefilter-compare --out docs/reviews/2026-10/10-prefilter-replay.md [--sessions N] [--symbols A B]`
  (about 5 s per symbol; keep the process attached to the WSL session or it is killed). Report: `docs/reviews/2026-10/10-prefilter-replay.md`.

## Insight computed analytics: option confluence, signal radar / trade guide, smart money (R-065)

`mia/insight_data` (`signals.py`, `signals_api.py`, config `mia/config/insight_signals.yaml`) computes `GET /api/confluence/{symbol}?range=N`,
`/api/signals/decision/{symbol}` and `/api/signals/smart-money/{symbol}` (previously HTTP 501) from the recorded Kite snapshots
(`snapshots.db`) and, while the session is open, the live chain. They keep working when Kite is closed: the last recorded session is used and
the payload says so (`source: KITE_CLOSED`, `note`). Every payload carries `provider: KITE`, `computed: true`, `status` (OK / PARTIAL /
INSUFFICIENT_DATA + `reason`), `snapshot_first/last`, `snapshots_used` and a `components` list (value, vote, effective weight).
INSUFFICIENT_DATA is HTTP 200 with null values; nothing is zero-filled. Weights and thresholds are config keys and UNCALIBRATED.

- PCR = sum PE / sum CE over ATM+-5 (OI and volume). OI change, price change and build-up are measured from the first snapshot of the session
  (`change_window`): price up and OI up long build-up, price down and OI up short build-up, price down and OI down long unwinding, price up and
  OI down short covering. Writer pressure = (dPE - dCE) / (|dPE| + |dCE|). Walls = max PE OI (support) / max CE OI (resistance) inside the
  recorded ATM+-20 window; max pain = strike minimising writers' payout over the same window. Flow (Rs) = |OI change| x LTP per build-up class.
- Trend: AlphaTrend (Kivanc Ozbilgic's published TradingView indicator, RSI "no volume" mode, ATR 14 x 1.0 on 5-minute bars built from the
  per-minute snapshots, warmed up from the previous recorded session) and TrendDir = tanh((close - EMA21) / ATR14), for the underlying and the
  ATM options. Confluence score = weighted mean of group scores (positioning 35, price action 30, wall proximity 15; straddle decay 20 is a
  regime factor, not directional); a missing component drops out and the rest re-weight.
- Trade guide cards are rule templates for decision support, not orders: seller = defined-risk iron condor at the OI walls (premiums are recorded LTPs,
  probability of profit is a risk-neutral lognormal model value, theta is Black-Scholes); buyer = ATM option in the signalled direction with fixed
  percentage target/stop rules. Cards are omitted (with `*_strategy_status`) when a leg is illiquid or IV is missing.
- Also computed (same module family, `atm_api.py`, `history_api.py`): `/api/signals/atm-signals` (OTT = Anil Ozeksi's published Optimized Trend Tracker,
  length 2 / 1.4 %, ADX = Wilder 14; BUY/SELL rows follow the rule written in `insight_signals.yaml`, TQS = the strike score aligned with the trade
  direction), `/api/smart-oi/*`, `/api/buildup-lab/*`, `/api/price-vs-oi/*` (aggregates of recorded snapshot rows, changes since the session's first
  snapshot; candle volume = option contracts traded). `/api/tracker/*` answers NOT_APPLICABLE: Insight has no paper-trading bot and its toggle /
  square-off POSTs answer 409; the Trade Tracker (:8002) is the lifecycle record.
- Recording: the recorder now stores NIFTY, BANKNIFTY, FINNIFTY and MIDCPNIFTY by default (`INSIGHT_SNAPSHOT_SYMBOLS`, no env change needed on the
  machine; takes effect when `mia-insight-data` restarts). Measured disk cost: about 2.5 MB per symbol per session in `snapshots.db`, so about 10 MB a
  day and about 310 MB at the default 30-day retention (the nightly archive of each completed session is about the same size again). FINNIFTY and
  MIDCPNIFTY show INSUFFICIENT_DATA until their first recorded session (or until Kite is open and the live chain answers).
- Check: `curl -s localhost:8004/api/confluence/NIFTY?range=2 | jq '.status,.source,.summary.overall_bias,(.strikes|length)'`; tests `insight_data/tests/test_signals.py`.

## Everything is a script

User rule (5 Oct 2026): nobody types a WSL or shell command. Every operational step is either automatic (Update, a timer,
the watchdog) or ONE Windows icon. The older sections above still show the commands because they are what the icons run;
read them as "what happens underneath", not as steps to perform. Audit of every place that told a human to run `wsl ...`,
`marketmind ...`, `systemctl ...`, `curl ...`, `POST ...`, `sudo ...` or to edit a yaml/env file:

| Situation | Automatic mechanism or the icon that does it |
|---|---|
| After an update: `marketmind perms fix`, enabling the timers (ban-list retry, session bundle, evening study, WSL watchdog, Insight archive, batches), journald limits, optional engine packages | **Update MarketMind** runs `marketmind post-update` itself after the deploy (idempotent) and prints `POST-UPDATE: OK (N done, M already fine)`; a problem there is reported as ATTENTION but never rolls the release back |
| Readiness warning "replay universe bars / 1-minute history missing" told you to run `marketmind data bootstrap` | **Build MarketMind Data** icon: checks the Kite login through the status endpoint (says plainly if you are not logged in), refuses on a trading day inside the freeze window (same rule and typed `-Force -Reason` as Update), runs the bootstrap, shows progress. The warnings now say "double-click Build MarketMind Data" |
| Insight archive missing before an export (`systemctl start mia-insight-archive`) | `marketmind session export` (so **Export MarketMind Session** and **Study MarketMind Session**) starts the archiver itself and waits (`scripts/ensure-archive.sh`) |
| Fault drills (`bash scripts/fault-drill.sh`, T-224) | **Run Fault Drills** icon (`Run-FaultDrills.ps1`): refuses on a trading day before 15:45 IST (no override); on the live machine you must type `DRILL`; prints PASS/FAIL with timings; report copied to `%LOCALAPPDATA%\MarketMind\incidents` and `/var/log/marketmind/incidents` |
| Signal engine mode (edit `gateway.mode` in `signal_engine.yaml`) | **Signal Engine Mode** icon (chooser observe / submit / show state). Stored outside git in `/etc/mia/signal_engine.override.yaml` (survives updates; a damaged file means observe). `submit` needs the typed word `SUBMIT` after the replay warning (about 28 signals a day, no edge); only `mia-collector` restarts; refused inside the freeze unless forced with a typed reason |
| F&O ban list not loaded (`POST /api/orchestrator/ban-list`, "paste into the Batch page") | The retry timer (08:05, 08:40, 17:30 IST) loads it by itself. **Load F&O Ban List** icon: one NSE attempt, otherwise Notepad opens for pasting NSE's list (or just symbols, or `NONE`), then it is validated (same rules as the Batch-page panel) and loaded. The Batch-page panel still works |
| Update finished: "is it ready?" | **Update MarketMind** ends with the read-only Morning Check summary (GO / NO-GO), a "What to do next" line and one final `UPDATE MARKETMIND: ...` line |
| Nightly study and session bundle | Timer-driven and idempotent: `marketmind-session-bundle.timer` (19:20 IST, retry 08:00), the "MarketMind Evening Study" task (19:45 IST, rerun 08:00). Re-running either is harmless; **Study MarketMind Session** only triggers the same steps early |
| `wsl -- marketmind health` / `status` / `incidents`, `curl .../broker/kite/status`, `curl .../risk-day`, `df -h`, `journalctl` to answer "what state is it in?" | **Status MarketMind** icon (read-only): role, deployed commit, services and readiness, Kite state, signal engine mode and state, last night's batch chain and bundle, timers, disk. Before the open use **Morning Check** |
| `marketmind verify` after a release | Runs inside Update and rolls back by itself on failure; nobody runs it |
| `marketmind start` / `restart`, `systemctl restart <service>`, `reset-failed` | The **MarketMind** icon starts everything; the watchdog restarts a failed service; **Update** and **Repair MarketMind** restart the stack. Repair now also restarts Ollama itself (after 15:45) |
| Rolling back to a known-good release (`marketmind update known-good-...`) | Automatic when an update fails verification. Choosing an older release by hand is not a one-click action yet (see "Still needs a decision" below) |
| WSL hung (`wsl --shutdown`) | The Windows watchdog starts WSL and the services in market hours; **Repair MarketMind** restarts WSL when asked after a WSL update. A user-run `wsl --shutdown` is no longer needed |
| `marketmind perms check` hints, "run as root" messages in the Linux tools | Messages now point to Update/Repair; the "run as root" lines only appear when a developer runs a tool by hand in a terminal |
| LAN access | **Enable / Disable LAN Access** commands |

Developer-only commands (kept, never required for operation): `marketmind logs ...`, `marketmind session bundle|bundles|report`,
`marketmind data export|import` (moving data between machines), `marketmind ai ...`, `marketmind attach|detach`, `mia doctor`,
`journalctl`, the backtest runner in `docs/BACKTEST.md`.

**New commands behind the icons** (run as root inside WSL by the scripts, listed so they are testable and discoverable):
`marketmind overview`, `post-update [--check]`, `archive ensure`, `drill [--dry-run]`, `ban-list fetch|load|status`,
`engine mode observe|submit|status`. All print plain English and end with one status line (`POST-UPDATE: OK`,
`F&O BAN LIST: LOADED`, `SIGNAL ENGINE MODE: OBSERVE`, `MARKETMIND STATUS: OK`, `FAULT DRILLS: OK`, `BUILD MARKETMIND DATA: OK`,
`UPDATE MARKETMIND: OK`) and exit non-zero on failure. Windows icons (created by `Install-DesktopLauncher.ps1`, which Update runs,
so they appear after an update): **Status MarketMind**, **Build MarketMind Data**, **Load F&O Ban List**, **Signal Engine Mode**,
**Run Fault Drills**.

**Still needs a decision or another owner (found by the audit):**
- One-off layout switch for a machine that still has separate MIA/AIAD clones (`sudo bash scripts/migrate-to-monorepo.sh`, printed by
  `marketmind update` and `docs/releases/2026-10-05-analysis-machine.md`). Making Update run it by itself stops services for about 2
  minutes and moves data; it was not automated without the user's go-ahead.
- Choosing an older release by hand (rollback to a named `known-good-*` tag) has no icon yet.
- Athena client text (`SessionControl.jsx` "restart (wsl -u root -- marketmind restart)") and the Orchestrator `batch_health.py`
  manual-load hint (`POST ...`) belong to the Codex/UI lane: handoff to change the wording to "Update MarketMind" / "Load F&O Ban List".
- Docs owned elsewhere that still show typed commands: `README.md`, `docs/MONDAY_RUNBOOK.md`, `docs/RUNBOOK.md`, `docs/RTX5070TI_SETUP.md`
  (provider logins for Claude/Codex are interactive by nature), `docs/handoffs/RTX5070-SESSION-STUDY.md`, `docs/BACKTEST.md`.
- `AIAD_VALIDATION=off` (switching AI validation off by editing `/etc/mia/orchestrator.env`) is an AIAD-lane switch with no icon.

## Today's picks / breakout watch board (R-093, T-324..T-326)

`GET /api/orchestrator/picks` (Orchestrator :8001): up to `board.max_picks` (5) stocks nearing a breakout / breakdown with entry, stop and
targets, tracked from WATCHING to their outcome. Decision support only: nothing is approved, alerted or ordered; a triggered pick is not an
idea (the existing pipeline creates the idea; the board only links its `idea_id`). Settings: `mia/config/picks.yaml` (all UNCALIBRATED).
Design and score rationale: `docs/designs/T-324-picks.md`.
- Re-ranks only at `board.rescore_times_ist` (and refills a slot when a pick becomes INVALID / EXPIRED); a triggered pick is locked in its slot.
- Persistence: tables `picks_rows`, `picks_events`, `picks_sessions` in the orchestrator database (append-only events, one board per session date).
- Worker `picks_board` (supervised, not required) evaluates every `board.evaluate_seconds`; it follows `IDEAS_WORKER_ENABLED`.
- Engine down: HTTP 200 with `engine: UNREACHABLE`, daily-scan fields only, no live state changes. `trading.max_trades_per_day` in risk.yaml is now 5.
- Evening review: `marketmind session report` has a "Picks board" section (counts and mean R on the underlying only).

## Market-data labels and the regime vocabulary (T-282, T-279)

- `/api/orchestrator/breadth`, `/market/regime` and `/signals` no longer say `LIVE` unconditionally. The status comes
  from the exchange calendar and clock (`orchestrator/market_status.py`): `LIVE` only while trading and when the stored
  snapshot was captured in today's IST session; `CLOSED` after the close, on weekends and holidays; `STALE` when the
  snapshot is from an earlier session or the calendar is unverified; `UNAVAILABLE` without a capture time. `as_of` is the
  snapshot's own capture time and `session` names the market session. Limit: within a session `LIVE` does not yet check
  snapshot age; rely on `as_of`.
- Breadth `top_contributors` are ranked by |net_change|. With no real moves (after the close every change is 0) the list is
  empty and `contributors_status` is `UNAVAILABLE`.
- One regime vocabulary: the backtest gate's (`TREND_UP | TREND_DOWN | RANGE`, as of the previous daily close).
  `orchestrator/regime_vocab.py` maps the live regime into it (rename only; breakout/volatility labels stay `UNMAPPED`),
  keeps the native label and the capture time. It is attached to `/market/regime` as `canonical_regime` and stored in idea
  evidence (`IdeaStore.regime_source`, previously unwired). The gate itself is unchanged.

## Security hardening: phone read-only, framing, Host guard, config snapshot, clock (T-290, T-289)

- **Phone sessions are read-only until HTTPS exists (S1).** Requests that arrive through the phone gateway are
  refused with 403 ("Phone access is read-only until HTTPS is set up") for every POST/PUT/PATCH/DELETE except the
  login and logout calls. Viewing stays unchanged. Approve and change things on the PC. The check lives in
  `athena/app/client/lib/web-access.mjs` (`phoneReadOnly`); it lifts per request when the gateway reports
  `x-forwarded-proto: https`, or globally with `MIA_WEB_PHONE_WRITES=allow` (do not set this on plain HTTP).
- **Lockout:** 5 wrong passcodes lock the phone login for 15 minutes (`MIA_WEB_LOGIN_MAX_FAILURES`,
  `MIA_WEB_LOGIN_WINDOW_MINUTES`). It is one counter for the whole gateway, not per device: the Windows port
  proxy hides each phone's address, so a per-device key cannot be trusted. Not done for that reason.
- **Framing (FT-36):** Next and the Orchestrator send `X-Frame-Options: SAMEORIGIN` and
  `Content-Security-Policy: frame-ancestors 'self'` (the Orchestrator also lists the allowed loopback origins so the
  Athena page can embed the dashboard). A foreign page cannot frame MIA.
- **Host guard (F-5):** still OFF by default. Decision: turning it on without a live check through the phone
  gateway and the Next rewrites could lock the user out. Switch it on with `MIA_HOST_GUARD=on` (and
  `MIA_ALLOWED_HOSTS` for extra names) in the service environment after that check; localhost, 127.0.0.1 and `[::1]`
  are always allowed, and only browser requests are tested.
- **Config snapshot (ADR-11):** the first decision cycle of each IST trading day stores a SHA-256 and a copy of
  `mia/config/*.yaml` in `config_snapshots` (orchestrator DB, never deleted). A later difference stores a new row
  and raises one `CONFIG_CHANGED_MID_SESSION` Operations event naming the files. Read-only; no behaviour changes.
- **Clock (P1-8):** `orchestrator.security_guards.clock_status()` reads `chronyc tracking` or `timedatectl`
  (WARN above `MIA_CLOCK_WARN_SECONDS`, default 2) or compares a server `Date` header. It is not yet shown on the
  Operations page and no Kite call was added for it; wiring it into Operations/status is a follow-up.
- **Import boundaries (ADR-8):** `orchestrator/tests/test_t290_t289_hardening.py` scans imports (Orchestrator may not
  import Athena or AIAD; Athena may not import Orchestrator). It runs in the existing orchestrator pytest line of
  `scripts/release-gate.sh`, so no gate edit was needed.
- Not done tonight: ADR-16 numbered migrations, ADR-5 secrets move (too risky).

## T-323 risk budget (display only)

GET /api/orchestrator/risk-budget shows `one_r`, `daily_budget_rupees`, `equity`, `equity_source`, `live_cash`, `your_setting`, `recommended` and `unavailable` (T-400: there are no rupee ceilings and no `ceilings` / `effective_per_trade` keys). 1R = `risk_pct` x the capital base; the base is Kite start-of-day cash (`opening_balance` at the first successful read at or after the 09:00 pre-open, frozen for the day), read through Athena's read-only loopback route GET /broker/kite/margins (refused from the LAN / phone). Until the live machine shows whether `opening_balance` includes pledged collateral, base = opening_balance - collateral, labelled "KITE_MARGINS (collateral relation unverified)". The optional `risk_budget.equity.trading_capital_cap_rupees` (was `manual_rupees`) caps it: the lower wins. Margins not read -> 1R and the daily budget are UNAVAILABLE (never a typed fallback). GET /api/orchestrator/risk-day gives the daily budget block (used = realised net loss after charges + each open leg from its average entry to its current stop, charges included). Nothing is enforced (D-006). See docs/designs/T-323-risk-budget.md.

## T-300 signal engine shadow outcomes (observe-only evidence)

After the close, `python -m signal_engine.outcomes [--date YYYY-MM-DD]` (run from `mia/` with the MIA venv; default is the
last session that has OBSERVED engine signals) walks the stored 1-minute bars of the underlying after each observed signal
and records, in the engine's own `state/engine.sqlite3` table `signal_outcomes`: first of stop / 1R / 1.5R / 14:30 time exit
(stop wins a same-bar tie), MAE and MFE in R, minutes to the event, direction-aware (CE long, PE short). Idempotent: a
COMPLETE row is never rewritten, NO_DATA / OPEN rows are re-evaluated on the next run, nothing is deleted. It reads Parquet
bars and writes only that table; it never calls Kite or any order API. Exit 0 also when there is nothing to do, 2 when
pyarrow is missing.

Not wired into the nightly flow yet: no existing post-close hook runs engine jobs (the session bundle only waits for
`market_events`, `insight_archive`, `minute_history`, `scoreboard`). Until a timer exists, run it by hand after 15:45 IST
(the engine flushes the day's bars at the session end): `sudo -u mia /opt/marketmind/mia/.venv/bin/python -m
signal_engine.outcomes` from `/opt/marketmind/mia`. Proposed timer for the next unit-file batch: Mon-Fri 15:50 IST (and a
rerun at 19:00 IST) with the same command, `Persistent=true`, ordered after the signal engine service; no unit file was
added here. The session report (`marketmind session report`) shows the section "Signal engine shadow outcomes" (per session
and cumulative: signals, outcomes, hit rate to 1R / 1.5R with Wilson 95% intervals against the break-even rate 1/(1+RR),
mean R, MAE, MFE), labelled UNPROVEN / observe-only. The standard session export does not include `engine.sqlite3`, so the
section is filled when the report runs on the recording machine (or `SESSION_ENGINE_DB` points at a copy) and says
"not available" otherwise.

## Disk guard and AIAD restarts (T-285, T-291)

- `scripts/disk_guard.py` (shown in `marketmind overview` / Status MarketMind, and as the "Disk space" line of the
  morning go/no-go) measures the Windows drive that holds the WSL disk (`ext4.vhdx`, found through the Lxss registry key
  with `reg.exe`; every Windows drive is checked when that is not available). WARN under `DISK_WARN_GB` (20), NO-GO
  under `DISK_FAIL_GB` (10), both in `deploy/ops.conf`. It also lists the stores in `DISK_STORES` (replay lab data,
  market_minds parquet, logs, journald, SQLite databases) with growth per day, from one sample a day in
  `/var/lib/marketmind/disk-guard.json` (written when the overview runs as a user who can write there, or by
  `sudo python3 scripts/disk_guard.py record`). Sizes of root-only folders need root. Nothing is ever deleted.
- AIAD was never crash-looping: the journal shows clean systemd stops/restarts (deploys, `marketmind restart`). The
  only "failures" were `aiad-web` exiting 143 (SIGTERM) on every stop, which `SuccessExitStatus=143` now treats as a
  clean stop. AIAD stays ADVISORY: `scripts/verify.py` ADVISORY set, `watchdog-lib.sh is_required`, `marketmind health`
  and the go/no-go "Local AI model (advisory)" line report it without failing readiness, update or the watchdog.

## Reporting baseline for hit rates (T-293)

Reporting only; no rule, threshold or gate changes. `mia/replay_lab/baseline.py` is the one place that computes and
prints a T1 / hit rate. A rate is shown only together with its n, the no-skill rate for the same stop/target geometry
(driftless walk: 1/(1+RR); `shuffle_baseline` measures it from stored bars), the break-even rate after costs
((1+c)/(1+RR), c from `config/costs.yaml` via the cost model) and a Wilson interval. Below `reporting.min_n`
(`config/validation.yaml`, default 30) the text says "n too small" and withholds the figure; with no baseline it says
so instead of printing a bare percentage. Expectancy gets a seeded session-clustered bootstrap interval; MAE/MFE are
medians in R for winners and losers separately.

Where it shows: an additive `baseline` object in the scoreboard JSON (per system and session), in the backtest
`stats.json` summaries (so also in `backtest_for` lookups and the picks board's backtest block; stats files written
before T-293 have none until the next `replay_lab.backtest.cli run`), in the replay session-review `by_kind` stats, and
as the "Reporting baseline" section at the end of the session report. Existing fields are unchanged.

## Option selection guide (R-092 / T-316, T-320): information only

`GET /api/orchestrator/option-guide?symbol=NIFTY&side=BUY|SELL&stop=<underlying level>[&entry=&expiry=YYYY-MM-DD&exit_minutes=60&hold_trading_days=0]` (T-400: the old `realised_loss` / `open_risk` query values are gone; the server computes the daily budget)
(`BUY` = long CE, `SELL` = long PE). It reads the chain from the Insight data service on loopback (:8004, never Kite) and returns
the ATM strike and one strike either side: modelled Black-Scholes delta and theta from the chain IV (European approximation,
rate from `mia/config/option_guide.yaml`), mid premium, spread %, OI and volume in lots, risk per lot at the TECHNICAL stop
(MODELLED, the larger of delta x move and a Black-Scholes reprice at the planned exit time, plus costs from `costs.yaml` and exit
slippage), lots that fit 1R available = min(1R, daily budget left) from the T-400 daily budget block (`DOES_NOT_FIT` at 0; UNAVAILABLE when the block is missing; the stop is never tightened),
theta cost to the planned exit, trading-day count to expiry from `market_calendar.json`, IV percentile (null until
`iv_history.min_days` sessions are stored in the Insight `snapshots.db`) and `EVENT_IN_WINDOW` from `mia/config/event_calendar.yaml`.
A debit-spread alternative appears only when `hold_trading_days` > 0. A null or implausible IV shows n/a, never a number.
There is no rupee ceiling and no fallback: without the daily budget block (Kite margins not read) the budget is UNAVAILABLE and no row can claim FITS.
`event_calendar.yaml` ships empty: add RBI policy, Budget and result dates only from a primary source (schema in its header).
Nothing is selected, ranked, alerted or ordered. Design and open data gaps: `docs/designs/T-316-option-guide.md`.

## Signal engine data back-fill and validation report (T-302 / T-301)

`python -m signal_engine.backfill [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--symbols A B] [--dry-run] [--data-dir D] [--root R]`
(run in `mia/`, WSL venv) fills the engine's Hive Parquet store (`replay_lab/data/market_minds/bars_1m/symbol=X/date=Y/part.parquet`)
from the nightly `minute_history/minute/*.json` files. Idempotent and resumable; a partition that already has a part file is never
touched (live wins). Back-filled partitions carry the sidecar `_source.json` (`{"source": "BACKFILL"}`) and bars tagged
`HIST_BACKFILL`; a part file without the sidecar is live-recorded. `--dry-run` writes nothing. No Kite call. The warm-up
(`warmup.load_minute_history(..., store_root)`) reads the store through an in-memory DuckDB view over backfill + live partitions,
but only for sessions the nightly file lacks and that precede its newest session (the file wins; today and yesterday stay on the
REST/spool path). `signal_engine.backfill.view_bars` / `view_sessions` are the read-only helpers.

`python -m signal_engine.validation [--out docs/reviews/2026-10/13-engine-validation.md] [--folds 4]` writes the standalone cost-aware
walk-forward report of the signal-engine family (pre-filter off / on / on+tag, 1R and 1.5R, costs from `costs.yaml`, held-out final
period, Wilson and bootstrap intervals, Holm/Bonferroni, MODELLED option leg). It is not part of `strategies.yaml` or the backtest
gate and changes no engine or trading value; the family stays UNPROVEN and observe-only.

## Signal engine library and licence record (T-307, verified 5 Oct 2026, installed versions read 6 Oct 2026)

| Library | Installed | Licence | Used for | Notes |
|---|---|---|---|---|
| polars | 1.44.2 | MIT | optional fast frames | pure-Python fallback exists; GPU engine blocked by the CPU guard |
| duckdb | 1.5.6 | MIT | read-only SQL views over the Parquet store | in-memory, read-only during a session |
| pyarrow | 25.0.1 | Apache-2.0 | Parquet read/write | |
| numba | 0.68.0 | BSD-2-Clause | optional JIT for indicators | pure-Python fallback; the indicator backend is reported in /health |
| numpy | 2.2.6 | BSD-3-Clause | indicator arithmetic | |
| kiteconnect | 5.2.2 | MIT | Kite WebSocket client (the engine never logs in) | |
| numta, ta-numba, jbqlab | not installed | n/a | verified to exist, NOT used | ta-numba needs Python 3.11 (this venv is 3.10) |
| spectre | not installed | n/a | the PyPI name is a placeholder | do not install |
| cudf and other GPU libraries | not installed | n/a | not used | CPU-only rule, enforced by the guard in `signal_engine/guard.py` |

Licences are as published by each project on PyPI at the verification date; re-check before adding a library.

## Live liquidity quote at approval (T-278 / T-318, R-092)

An option idea in the live inbox carries a `liquidity` block (spread %, bid/ask, volume and open interest in units and in
lots, lot size, source, as_of, limits, verdict, reasons). Verdict `OK` / `THIN` (a limit fails) / `NO_QUOTE` (no usable
quote: Insight unreachable, not a live feed, chain older than `IDEAS_QUOTE_MAX_AGE_SECONDS`, contract or lot size not
found, one-sided book, volume or OI missing). THIN and NO_QUOTE add `blocked_by: ["LIQUIDITY_THIN" | "LIQUIDITY_NO_QUOTE"]`
to the item and APPROVE answers 409 with the reason; there is no override (a missing quote is not an overridable risk).

- Source: the Kite-built Insight option chain on loopback (`INSIGHT_OPTION_BASE_URL`, :8004). Orchestrator never calls Kite
  for this. One chain read is cached for `IDEAS_QUOTE_TTL_SECONDS` (default 10; a failed read is cached too) with a single
  in-flight request per underlying and expiry, so inbox polls add no Kite traffic.
- Units: Insight volume and OI are units; the `option_quality` limits in `risk.yaml` are lots, so units / lot size is compared.
- Limits are the existing UNVALIDATED `max_bid_ask_spread_percent`, `min_option_volume`, `min_option_oi`; none were changed.
- Live mode and pending entry cards only; replay/demo never fetch a live quote. The Insight chain covers a window around
  the money, so a far strike reads NO_QUOTE (fail closed).
- Settings: `IDEAS_QUOTE_TTL_SECONDS`, `IDEAS_QUOTE_TIMEOUT_SECONDS` (3), `IDEAS_QUOTE_MAX_AGE_SECONDS` (60), all UNCALIBRATED in the registry.

## Alert acknowledge / snooze and session mode (T-283, D-25)

Alert acknowledgements are stored server-side in the Orchestrator database table `alert_acks` (append-only: one row per
acknowledge or snooze with its timestamp, `by` and `source` = phone / desktop; created idempotently on first use, never
deleted), so an acknowledgement survives a reload and is the same on the phone and the desktop.
`POST /api/orchestrator/alerts/ack`, `POST /api/orchestrator/alerts/snooze` and `GET /api/orchestrator/alerts/acks`
(`?events=true` for the event rows). A snooze expires on its own and is refused (HTTP 409) for a CRITICAL alert
(stop hit / exit / daily limit on a held position); acknowledging never hides an alert and approves nothing.
Environment (defaults in brackets): `ALERT_SNOOZE_MINUTES` [5,15] allowed snooze lengths; `ALERT_ACK_LOOKBACK_HOURS` [36]
how far back `GET /alerts/acks` reads.
`GET /api/orchestrator/session/mode` returns `PRE_OPEN | LIVE | CLOSING | CLOSED | HOLIDAY | UNKNOWN` from the exchange
calendar (`config/market_calendar.json` through `MarketSessionEngine`), never from the browser clock; UNKNOWN when the
calendar is not verified for today. `SESSION_PRE_OPEN_FROM` [08:00 IST] is when PRE_OPEN starts on a trading day. The
dashboard shows it as a badge in the top bar (`alert-acks.js`). Hooks wanted in `ideas-view.js`: `docs/designs/T-283-hooks.md`.

## Early-exit warnings before the stop (T-331, R-096)

"Consider exiting before the stop: <reason>" appears on an open position's row in the monitor (and in its detail and chart
panel) when standard adverse-move evidence appears while the price is still above the rule stop: underlying beyond the
invalidation level, a 5-minute close back through VWAP / EMA20 against you, two adverse widening bars on above-average
volume, NIFTY turning against the trade, the last-exit time near, or price close to the stop with adverse closes. It is a
warning only: the rule stop is not moved, nothing is ordered, and the thresholds are UNCALIBRATED (`mia/config/early_exit.yaml`,
registered in the settings registry; `enabled: false` switches it off). Each cause fires once per position (table
`early_exit_warnings`, created idempotently, never deleted) as one quiet ACTION-tier alert `EARLY_EXIT_WARNING`, grouped by the
alert budget; a near-stop warning after the Tracker's STOP_NEAR is merged, not repeated. Causes without data (no bars, no
invalidation level) are listed under `early_exit.not_evaluated` in `/api/orchestrator/monitor`, never shown as "all clear".
The bar source must be registered once (`early_exit.set_bars_source`, see `docs/designs/T-331-early-exit.md`). Evidence of
usefulness: `python -m replay_lab.tools.early_exit_study --sessions ... --out docs/reviews/2026-10/14-early-exit-study.md`
(read-only; run it on the machine with the replay cache).

## Engine leftovers, optional filters and scanner universe (T-280, T-281, T-303, T-306; all observe-only, UNPROVEN)

Every new switch below defaults to the old behaviour. Config: `mia/config/signal_engine.yaml`; each is registered in `settings_registry.yaml`.

- **Restart (T-281).** After a mid-session restart the spool replay rebuilds minutes the REST back-fill already installed; they are
  now skipped (the Kite bar stays), so a minute is never duplicated in `rt.today`, the Parquet flush, VWAP or relative volume, and the
  forming minute is kept and closed once. A trigger found while replaying the spool that is older than `gateway.max_signal_age_min` is
  no longer dropped silently: the Gateway stores it as `STALE` (counted under `failed`) and never sends it.
- **Reconcile sample (T-281).** `reconcile.live_enabled: true` makes the engine compare, every `reconcile.every_minutes`, a rotating
  `reconcile.sample` of symbols with Kite 1m candles through its own REST helper (the same rate-limited call as the back-fill, read-only:
  nothing stored or installed changes). Result: `/health` field `reconcile` and the log event `reconcile_sample`. Default OFF (no extra
  Kite calls). Offline comparison of two bar files, no network: `python -m signal_engine.reconcile_sample --engine e.json --kite k.json
  [--out report.json] [--fail-on-mismatch]` (files: `SYMBOL -> [[ts,o,h,l,c,v]]`).
- **Candidate filters (T-303).** `candidate_filters.vwap_side | pdh_pdl | rvol` (all `enabled: false`): each is one more fail-closed trigger
  condition (unknown input = not satisfied; arming unchanged), recorded in the signal's conditions and `data_quality.filters`. Enabling
  one changes the stamped `config_hash` (with all off the hash is unchanged). Compare each off/on on identical data (not run yet):
  `python -m signal_engine.replay_report --filter-compare --out docs/reviews/2026-10/14-candidate-filters-replay.md [--sessions N]`.
- **Scanner universe (T-306).** `scanner.universe.mode: fno_all` (default, unchanged) or `liquidity_top_n` (top `top_n` stocks by average
  daily turnover over `lookback_sessions` of the nightly history; `universe.max_symbols` is not applied). Preview first, nothing is applied:
  `python -m signal_engine.universe_rank [--top-n 400] [--json]` prints the ranked list, the exclusions with reasons, the version hash and
  the difference to the current list. The list can only reach 400 if the nightly history job stores more than the F&O stocks. Switching
  the mode changes what the engine subscribes to: restart the engine, check `universe_ranked` in the log.
- **T-280:** the `INTRADAY_44EMA_PULLBACK` block was not added to `strategies.yaml`: it changes the backtest-gate cache version
  (`docs/designs/T-280-note.md`).

## Cold-start drill: does everything start and schedule itself after a launch? (T-332, R-097)

`marketmind drill coldstart` (root, WSL; nobody needs a browser) prints PASS / FAIL / WARN / SKIP per check and exits 1 on any FAIL. It checks
that every systemd service (athena, orchestrator, tracker, client, insight-data, insight, collector if enabled, aiad-api,
aiad-web) and both targets are active, every timer is armed with its next run on the documented minute (recorder 08:50, ban list 08:05/08:40/17:30,
pre-open check 08:35, nightly bundle 19:20 + 08:00, batches, insight archive, aiad warm/cool/reference, watchdog), the watchdog ran in the last
3 minutes and is not paused, every health endpoint answers, the signal engine `/health` is READY, and the Orchestrator `/health` reports
`ready` with each supervised worker running (decision scheduler heartbeat, ideas worker, picks board, contract facts, outbox/handoff workers).
On the live machine it also checks the Windows task "MarketMind Evening Study" (19:45 IST). WARN = advisory or Kite-token dependent
(e.g. websocket not connected, a timer-started batch whose last run failed); SKIP = not applicable here. It changes nothing and calls no broker.

`marketmind drill coldstart --restart` first simulates a cold start the way `Start-MarketMind.ps1` does (stop the targets and units, then
`systemctl start marketmind.target mia-athena ... marketmind-watchdog.timer`, wait for readiness, run the launch-time tasks) and then runs all
checks. It refuses on a live machine, as non-root, and inside the freeze (08:30-15:45 IST on a trading day); the watchdog is paused only while it runs.
Dev machine only. Evidence: `evidence/testing/2026-10-06/coldstart-drill.md`.

The schedule logic itself is proven on a fake clock, with no waiting: `tests/ops/test_scheduler_clockdrill.py` runs the decision scheduler,
picks board re-ranks, pre-open check, recorder, ban-list slots, engine session open/close, scanner flag, after-close batches, quiet window,
nightly bundle and evening study through a trading day, a weekend and an NSE holiday (run it in WSL from `mia/`:
`/opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider ../tests/ops/test_scheduler_clockdrill.py`). Run both after any change to
a timer, a scheduler or the calendar.

## T-335 (6 Oct 2026): idea level coherence

`stop >= entry` on option ideas seen on 6 Oct was the trailed (current) stop after target 1 / 2, not a creation bug (initial
stops were all below entry); WATCH_ONLY 0.0/0.0 rows are unpriced watches. `/api/orchestrator/ideas` now carries
`levels_valid`, `levels_issue`, `initial_stop`, `stop_trailed`; an entry card with incoherent initial levels is
`blocked_by INVALID_LEVELS` and cannot be approved (409, no override); `session_outcomes` drops R/rupees for such rows
(`summary.levels_invalid`). Stored rows are not rewritten. See `docs/designs/T-335-invalid-levels.md`.

## Two different outcome trackers (do not mix them up)
- The T-300 shadow scoreboard (signal engine, 1R / 1.5R targets walked on the underlying) records outcomes of observed
  engine signals that were never sent as ideas.
- The Picks board tracks its own listed setups to T1 / T2 / T3 or the stop on the underlying (`marketmind session report`,
  "Picks board"). Its `max_triggered_per_day` is an evidence-tracking cap, not the risk gate's `max_trades_per_day`.
Their numbers are separate evidence sets; neither approves a trade.

## Startup-schedule P1/P2 closures (R-095, 6 Oct 2026; shipped untested against a live session, verified by fake-clock tests)

- **Batch catch-up never competes with the live session.** Jobs marked `kite_heavy: true` in `mia/config/batches.yaml`
  (`minute_history`, `session_options`, `replay_universe`, `backtest_fetch`) are DEFERRED (not run, state `DEFERRED` with
  the reason) when the runner starts on a trading day between `live_window_start_ist` and `live_window_end_ist`
  (09:15-15:30 IST). DEFERRED is not final: the next run after the close runs them. Light jobs are unaffected; weekends,
  NSE holidays and 15:30+ run everything; `run --job X --force-session D` is an explicit operator override and bypasses the guard.
- **Signal engine re-warm after a late Kite login.** If `start_session` ran with no usable Kite credential, the engine
  runs the REST back-fill once (all symbols) when the credential appears later in the same session (not before 09:16, not
  after the close). Idempotent; never logs in.
- **Collector reconnect noise.** With an invalid session the collector retries every 60 s only on a trading day between
  08:30 and 15:45 IST; outside that it retries every 900 s (`MARKETMIND_COLLECTOR_IDLE_RETRY_S`).
- **Watchdog Kite-token advisory** now skips NSE holidays (`is_trading_day` in `scripts/watchdog-lib.sh`, calendar from
  `deploy/ops.conf` CALENDAR_FILE); an unreadable calendar falls back to weekdays only.
- **Session bundle day** (`session_bundle.default_day`) walks back to the last NSE trading day, so a holiday no longer
  produces an empty bundle for the holiday itself.
- **Disk-growth history**: new `marketmind-disk-guard.timer/.service` (daily 19:30 IST, Persistent, root) runs
  `scripts/disk_guard.py record`; one row per day, replaced if re-run. Installed by `install-suite.sh`, enabled by
  `post-update.sh` (needs `systemctl daemon-reload` + enable on the live machine; the next Update does this).
- **Ideas worker** credential-unavailable retry is 60 s (was 300 s); `IDEAS_CREDENTIAL_RETRY_SECONDS` overrides.

## One launcher (T-343, 6 Oct 2026)

Click **MarketMind** and nothing else needs registering. On every launch, after the stack is up, it silently and idempotently
ensures: the desktop icons (below), the scheduled tasks "MarketMind Evening Study" and "MarketMind WSL Watchdog" (live machines only,
`deploy/live-machines.txt`), and the WSL timers (`marketmind post-update --check`, fixed with `post-update` when something is
missing). Inside the freeze window (08:30-15:45 on trading days) it only checks and registers; it never updates or repairs. Each
step prints one line and is appended to `%LOCALAPPDATA%\MarketMind\launch.log`; a failing step never blocks the launch. Update
MarketMind runs the same function (`Invoke-MmEnsureRegistrations` in `scripts/MarketMind-Ops.ps1`).

| Desktop icon | Does |
|---|---|
| **MarketMind** | Launch + all registrations + the Morning Check verdict |
| **MarketMind Update** | As before (outside market hours) |
| **MarketMind Repair** | As before |
| **MarketMind Tools** | Numbered menu: Morning Check, Study session (export/import), Phone access on/off, Remote access (Tailscale) on/off, F&O ban list, Signal engine mode, Status, Build data, Fault drills. Also `MarketMind-Tools.cmd morning` etc. |

The older per-task icons are removed from the Desktop (only shortcuts pointing into this folder); LAN access has one pair of
canonical `.cmd` launchers, `Enable-LAN-Access.cmd` and `Disable-LAN-Access.cmd`.


## Remote access over Tailscale (T-304, 6 Oct 2026; not a public IP)

Use MIA from the phone anywhere (mobile data, another Wi-Fi) over a private Tailscale (WireGuard) network. There is no public IP and no router port forwarding: only devices signed in to YOUR Tailscale account can reach the PC.

1. Install Tailscale on the PC (tailscale.com/download) and on the phone (App Store / Google Play); sign in with the SAME account on both.
2. Run **MarketMind Tools > Remote access ON** (or `Enable-Remote-Access.cmd`; administrator once). It sets/keeps the same passcode as phone access.
3. Open the printed address on the phone (`http://100.x.y.z:3000` or `http://<pc>.<tailnet>.ts.net:3000`) with Tailscale switched on.
4. Plain HTTP is READ-ONLY on the phone (T-290). For read/write run `Enable-Remote-Access.cmd -Https` (uses `tailscale serve`; needs HTTPS certificates enabled in the Tailscale admin DNS page) and open `https://<pc>.<tailnet>.ts.net`.
5. **Remote access OFF** (`Disable-Remote-Access.cmd`) removes only the Tailscale port proxy, its own firewall rule (`MarketMind-RemoteAccess`, TCP 3000 from 100.64.0.0/10 only), its own `tailscale serve` and its own hosts; home Wi-Fi phone access is untouched.

Notes: without Tailscale installed and signed in the script prints these steps and changes nothing. Running Enable Phone Access resets the allowed hosts (and its proxy cleanup removes any `:3000 -> 127.0.0.1:3001` proxy): run Enable Remote Access again afterwards. Never use `tailscale funnel` (it publishes to the internet). Rationale: `docs/designs/T-304-remote-access.md`.

## Two Windows users on one PC (T-382, 6 Oct 2026)

**The fact first (Microsoft docs, verified 6 Oct 2026).** "Linux distributions installed with WSL are a per-user
installation and can't be shared with other Windows user accounts" (learn.microsoft.com/windows/wsl/setup/environment).
On the live laptop the stack was installed by the account `vasun`, so the Ubuntu-22.04 instance, the `mia`/`aiad` services,
the databases and the 24x7 logon task exist **only inside that account's WSL**. The other account has no such instance:
`wsl -l` shows nothing (or an empty new distro), `http://127.0.0.1:3000` answers nothing, and the one-click icons that
run `wsl.exe -d Ubuntu-22.04` fail there. Do not try to share or copy the distro between accounts: it is unsupported,
and two copies would mean two databases and two Kite sessions.

**Recommended setup: ONE account owns and runs the stack; the other uses it over the LAN.**

| | Owner account (`vasun`, installed WSL) | Second account (his own) |
|---|---|---|
| Starts/stops the stack, Update, Repair, Kite login | yes (logon task keeps it running 24x7) | no (no WSL instance; icons fail) |
| Opens the app | `http://localhost:3000` | `http://<laptop-LAN-IP>:3000` after **MarketMind Tools > Phone access ON** (read-only until HTTPS, T-290), or switch user to the owner account |
| Session export / study / crash report icons | yes | export/study need WSL: no; crash report runs but its WSL section says "did not answer" |
| Sees exports, crash reports, launch log, study reports | yes | yes: everything is in `C:\ProgramData\MarketMind\` (below) |
| Evening study scheduled task | registered from this account (runs only while it is signed in) | not registered |

Switching user (not signing out) keeps the owner's session and the stack alive; signing the owner out stops WSL.

**Owner record and hand-over (T-384, 7 Oct 2026).** `C:\ProgramData\MarketMind\owner.json` names the owner account
(written by the installer on the first install). In every other account the MarketMind icon opens the owner's
dashboards, and Update, Repair and the WSL watchdog refuse to start a second copy. To move the stack and all its
data to another account: in the current owner's account double-click `Move-MarketMind-Owner.cmd`, pick the account,
type MOVE (exports via `scripts/state_transfer.py` to `C:\ProgramData\MarketMind\Transfer\`, disables this copy's
units, removes its scheduled tasks); then click the MarketMind icon in the new owner's account (imports, saves the
previous data to `/var/lib/marketmind/state-backups/`, deletes the transfer file). /etc and every `.env`/token file are
never moved: enter the Kite API key/secret once in Settings > Zerodha afterwards and switch LAN/remote access on
again if it was on. Undo in the old account: `wsl -u root -- sh -c 'systemctl enable --now $(cat /var/lib/marketmind/handed-over.units)'`.
**Mirrored networking:** if WSL has no network under `networkingMode=mirrored` (seen with two accounts on one PC),
the installer switches `.wslconfig` to NAT (backup `.wslconfig.mirrored.bak`); LAN access then uses the port-proxy path.

**Shared Windows-side folder.** Every Windows-side artifact both accounts should see now lives in
`C:\ProgramData\MarketMind\` instead of one user's Desktop or `%LOCALAPPDATA%` (`scripts/MarketMind-Shared.ps1`):

| What | Shared path | Old per-user path (files are COPIED, never moved or deleted; a README is left there) |
|---|---|---|
| Session exports (`mia-<host>-<date>-<HHMM>.tgz` + `mia-<host>-<date>-latest.tgz`) | `Sessions\` | `Desktop\MarketMind-Sessions\` |
| Crash reports | `CrashReports\` | `%LOCALAPPDATA%\MarketMind\crash-report-*.txt` |
| Launch log (`launch.log`) | `Logs\` | `%LOCALAPPDATA%\MarketMind\launch.log` |
| Study report copies (`sessions\<date>-<host>\REPORT.md`, `summary.json`) | `Reports\` | (checkout `evidence\sessions\` stays the committed copy) |
| LAN diagnose files (Set-PhoneAccess, other agent) | `Diagnostics\` | — |

Permissions: a folder under `ProgramData` created by one user is readable but not writable by the other. **Repair
MarketMind** (administrator) runs `Install-DesktopLauncher.ps1` elevated, which grants `BUILTIN\Users` Modify
(`icacls ... /grant *S-1-5-32-545:(OI)(CI)M`) once on `C:\ProgramData\MarketMind`. Until that has run, the other account
reads but cannot write there; a tool that cannot write the shared folder falls back to the old per-user path with a
yellow `[WARN]` line and keeps working. Inside WSL nothing changes (one instance, one set of databases).
Per-user state that must stay per-user (desktop-icon stamp, repair/install logs, Windows Terminal fragment) stays in
`%LOCALAPPDATA%`.

**Session export never refuses.** Each export gets its own name `mia-<host>-<date>-<HHMM>.tgz`; the `-latest.tgz`
hard link (or copy) always points at the newest one. Import and Study accept either name; Study picks the newest of the day.

**Crash report without administrator.** `Crash-Report.cmd` runs as a normal user; `powercfg /requests` (admin-only)
is skipped with a one-line note. Its summary now has a block `MARKET HOURS <date> 09:15-15:30` with three explicit lines:
`Service restarts during market hours: none | YES, n event(s)` (per unit: count, what, times, from
`journalctl -u <unit> --since 09:15 --until 15:30`), `WSL restarts: none | YES, the WSL VM booted at ...` (WSL boot time from
`/proc/uptime` vs Windows boot time) and `No Windows crash in market hours` when no reboot/BugCheck/GPU/WHEA/update/sleep
event falls in the window (otherwise each event is listed). `-Date YYYY-MM-DD` reports another day; an evening update
restart (e.g. 18:26, event 19) is reported but no longer confused with an in-session crash.

## Web access survives restarts (T-383, 7 Oct 2026)

LAN access and Tailscale remote access no longer need a click after a reboot, a DHCP change or a WSL restart. On **every launch**
(step "Web access") and from the **Windows WSL watchdog after it started WSL again**, `Invoke-MmEnsureWebAccess`
(`scripts/MarketMind-Ops.ps1`) checks `/etc/mia/web-access.env`. When `MIA_WEB_ACCESS=on` it silently re-applies what changed: the
port proxy (this PC's LAN address or the WSL VM fallback address changed), the gateway bind address, IP Helper, the firewall rule,
the `mia-lan-gateway` unit, and the tailnet proxy/hosts/rule when the Tailscale address changed. Then it runs the same layer
self-test as Enable LAN Access and prints one line: `LAN access: ON http://192.168.x.y:3000 (self-test PASS)` or the failing layer.
It never prompts, never reads or changes the passcode, never asks for administrator rights.

- **Market session 09:15-15:30 IST:** the gateway may be restarted, the web client may not. A changed LAN/tailnet address needs a web
  client restart (allowed-host list), so inside the session it is only reported ("waits until after 15:30 IST"); the launch after
  15:30 applies it.
- **Administrator part (netsh, firewall, IP Helper):** done through the on-demand scheduled task `MarketMind Web Access Reapply`
  (highest privileges, no trigger, runs `Watch-MarketMindWsl.ps1 -WebAccessOnly`). It is registered by an elevated run (Repair MarketMind,
  Update MarketMind or any elevated launch); until then the line says "needs administrator once" and Enable LAN Access fixes it.
- **Layer f** (this PC opens its own LAN address) can fail only because a PC often cannot reach its own LAN IP through a port proxy. When
  layers a-e pass, f is reported as `cannot be judged from this PC: test from another device`, not FAIL (also in Enable LAN Access).
- Decisions are the pure function `Get-MmWebAccessPlan`; fake-input tests are in `scripts/tests/Test-OpsScripts.ps1`.

## Targets: the shadow study vs the paper ideas (T-448)

- `signal_engine.outcomes` scores the signal engine's OBSERVED signals on the underlying at fixed `TARGETS_R = (1.0, 1.5)`
  (the first two of `ideas.yaml options.targets_r: [1.0, 1.5, 2.33]`), with no premium and no costs (shadow evidence).
- Paper ideas and picks show their own T1-T3 from `ideas.yaml` / `picks.yaml`; the two are not the same measurement.
- Expected alert load: the alert budget in `alerts.yaml` (tiers, dedupe 300 s) was measured at most 5 interrupting alerts an
  hour on 8 Oct (T-273, verified live; board and stakeholder status doc); new-idea sounds are top-ranked only (indices + scan top 6) until 14:45; exits always sound.
