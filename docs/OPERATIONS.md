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
| **Enable Phone Access** / **Disable Phone Access** | Open MIA from the phone on the home Wi-Fi behind a login, or switch that off again (§11) | Once; again when the PC's Wi-Fi address changes |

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
| Training-data archive (snapshots + 1-minute bars per session, T-183) | `/var/lib/mia/insight-data/archive/YYYY-MM-DD/` |
| 1-minute bars (`fetch_minute_history`) | `/opt/mia/replay_lab/data/minute_history/` |
| Session notes and screenshots | MIA Session control (`/opt/mia/athena/app/ai/data/session/`) |
| Remote-vs-Kite comparisons | `/opt/marketmind/evidence/insight-reference/compare-*/report.md` |
| Watchdog incidents | `/var/log/marketmind/incidents` |
| Deploy history | `/var/log/mia-deploy.log`, `/var/log/marketmind-install.log` |

**Who may touch runtime data (T-215).** Every database (with its `-wal`/`-shm`), log, replay folder and cache above
belongs to the service user `mia`: directories `0750`, files `0640`, nothing world-writable. Credentials:
`/opt/mia/athena/app/ai/.env.local` is `600 mia:mia`, `/etc/mia/athena.env` and `/etc/mia/orchestrator.env` are
`640 root:mia`. Every MIA/AIAD service runs with `UMask=0027`, so new files start that way.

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
| Release gate (every push) | `wsl -d Ubuntu-22.04 -- bash /mnt/d/Projects/MarketMind/scripts/release-gate.sh HEAD` ends with RELEASE GATE PASSED | Do not push; the FAIL lines name the suite and test |
| Risk gate on approval cards (T-181) | Each pending card shows PASS / BLOCK / UNAVAILABLE with reasons; limits come from `mia/config/risk.yaml` (per trade Rs 1,500, per day Rs 2,500, reward:risk 1.5) | UNAVAILABLE "needs a live quote" is normal in phase 1; BLOCK means a limit is broken — the card is still shown |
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

## 11. Phone access on the home Wi-Fi (T-231)

MIA can be opened from the phone (or another computer) **on the same home Wi-Fi only**, behind a login screen.
Nothing is opened to the internet and every MIA service keeps listening on 127.0.0.1. This PC is unchanged:
`localhost:3000` and `localhost:8001` work exactly as before and never ask for a login.

**Switch it on** (needs administrator; a Windows permission prompt appears):

1. Make sure Windows calls the home Wi-Fi a **Private** network (Settings → Network & internet → Wi-Fi → your
   network → *Private network*). The script refuses on a Public network.
2. Run **Update MarketMind** once (outside market hours) so the installed MIA has phone access.
3. Double-click **Enable Phone Access** (or `Enable-Phone-Access.cmd` in the MarketMind folder). Type a passcode
   twice (at least 6 characters; it is hidden). Re-running later: press Enter to keep the current passcode.
4. It prints the address, e.g. `http://192.168.1.20:3000`. Open it on the phone, enter the passcode.
   The login lasts 12 hours (`MIA_WEB_SESSION_HOURS` in `/etc/mia/web-access.env`); **Log out** is in the menu.

**Switch it off:** **Disable Phone Access** removes the port proxy and the firewall rule and turns LAN access
off in MIA (the passcode hash is kept for next time).

**How it works:** Windows forwards `<PC Wi-Fi address>:3000` (port proxy, firewall rule limited to the Private
profile and the local subnet) to the MIA login gateway on `127.0.0.1:3001` (`mia-lan-gateway` service), which
passes the request to the web client. The web client asks for the login, accepts only the configured address as
Host, refuses cross-site writes and serves the Orchestrator dashboard at `/orchestrator-ui`. Only a salted
scrypt hash of the passcode is stored (`/etc/mia/web-access.json`, readable only by the MIA user); a new
passcode ends every existing login. After 5 wrong passcodes in 15 minutes the login pauses for everyone on the
Wi-Fi for up to 15 minutes (this PC is never affected).

**Good to know**

- The router may give the PC a new address (DHCP). Then the phone link stops working: run **Enable Phone
  Access** again, or reserve the PC's address in the router's DHCP settings once.
- Wi-Fi traffic is plain HTTP: someone on the same Wi-Fi could read pages and the session cookie. Use it on
  your own home network only. HTTPS with a self-signed certificate can be added later if wanted.
- Live WebSocket feeds and AIAD (:3100) are not offered over the Wi-Fi; live prices refresh through the page.
- Check: `wsl -u root -- bash -c '. /etc/mia/mia.conf; bash "$APP_DIR/scripts/web-access.sh" status'`
  and in PowerShell `netsh interface portproxy show v4tov4`.
