# Machine and settings baseline — utkarsh-1, Sat 24 Oct 2026

A known-good snapshot taken after a steady day (owner, 24 Oct: "the system has been consistent for sometime now...
keep the setting snapshot with us for future ref"). Compare against it when something drifts: after a restart, a
Windows/WSL/Docker update, or a move to a new machine (`docs/MIGRATION_CHECKLIST.md`). It holds no secrets; secret
files are named only by path. Commands to re-read every value are at the end.

## Code and release state

| Item | Value |
|---|---|
| Live app | http://127.0.0.1:4000, running addc0ba2 (deployed 24 Oct 12:44 IST, lean gate + post-deploy check passed; checked in Chrome) |
| Local copy | http://localhost:3000 (`scripts\mm.ps1 dev up`, own containers `marketmind-dev-*`, never logs in to Kite) |
| Tailscale | https://utkarsh-1.tailfa041a.ts.net/ → proxy http://127.0.0.1:4000 (tailnet only) |
| `main` | 9a47277d (release PR Utkarshmishraa/MarketMind#91 merged 24 Oct 12:24 IST) |
| Data snapshot | a fresh known-good snapshot of all data was taken on demand 24 Oct ~13:05 IST (`local-data\snapshots`, restore drill included; `nightly.jsonl` has the result line) |
| GitHub branches | `main` and `develop` only |

## Windows host

| Item | Value |
|---|---|
| Machine | UTKARSH, Windows 11 Home Single Language, 31.4 GB RAM, 24 logical CPUs |
| Fast Startup | on (`HiberbootEnabled=1`): "Shut down" resumes a saved kernel, so a true clean start is **Restart** |
| Sign-in startup entries (HKCU Run) | OneDrive, LenovoVantage, Edge auto-launch; **Docker Desktop is not one of them** |
| Tailscale service | Running / Automatic. On 24 Oct it did not come up after a restart: if the address fails, `Get-Service Tailscale` first, then `Start-Service Tailscale` (admin) |

## WSL (`%USERPROFILE%\.wslconfig`, the owner's file)

```ini
[wsl2]
memory=14GB
processors=22

[experimental]
autoMemoryReclaim=dropCache
```

| Item | Value |
|---|---|
| WSL / kernel | WSL 3.0.3.0, kernel 6.18.54.1-microsoft-standard-WSL2 |
| Distros | Ubuntu-22.04 (tests, gates, scripts) and docker-desktop share one VM (MemTotal 14.3 GB) |
| Memory hand-back | free memory returns to Windows only in blocks of 128 KB (`page_reporting_order=5`); the kernel's background defragmenting is off (`compaction_proactiveness=0`). Our one reclaim step `deploy/docker/wsl-cache-drop.sh` drops page cache + kernel slab and compacts (T-1671): after every `scripts/wsl-run.sh` run and every 30 min from the watchdog |
| cgroup controllers | cpuset cpu io memory hugetlb pids rdma (the gate runs under a 6 GB memory cap) |

## Docker Desktop (`%APPDATA%\Docker\settings-store.json`)

| Item | Value |
|---|---|
| Version | Docker Engine 29.8.2, 22 CPUs / 14.6 GB visible to Docker |
| Start at sign-in | **off** (`AutoStart: false`, owner 24 Oct); start Docker Desktop before the market opens |
| Resource saver | off |
| Disk use (24 Oct) | images 9.6 GB (3.0 reclaimable), volumes 11.9 GB, build cache 5.4 GB (cap 4 GB, pruned daily) |

### Live containers (`marketmind-prod-*`, restart `unless-stopped`)

| Service | Memory limit | CPUs |
|---|---|---|
| web | 512 MB | 1 |
| server | 1 GB | 1 |
| decisions | 4 GB | 4 |
| trades | 192 MB | 1 |
| market-data | 640 MB | 1.5 |
| live-signals | 1 GB | 2 |
| jobs | 6 GB | 4 |
| ai | 1 GB | 1 |

Real use after a restart: about 0.9–1.6 GB for all eight. Data lives in Docker named volumes
`marketmind-prod-{orchestrator-state,tracker-state,insight-data-state,replay-data,server-state,server-candles,
kite-limiter,aiad-state,jobs-state,client-cache,safety}`. Host folders still mounted (everything else moved into
volumes on 22 Oct): `local-data/docker/{secrets,aiad-client,insight-session,server-state (Kite env file only),
server-candles/config,server-candles/tickers,orchestrator-state/morning-check,watchdog,archive-outbox,
restart-requests}`.

## Scheduled tasks (all `MarketMind *`, 7 since 24 Oct)

| Task | When | Job |
|---|---|---|
| Docker watchdog | every 1 min | health, restarts, memory guard + 30-min WSL reclaim, perf probe every 30 min (dev) |
| safety copy | hourly from 09:00 (in session) | copy of the live volumes into `marketmind-prod-safety` (keep 3) |
| morning check | weekdays 08:30 | go / no-go before the open |
| after-close copy | daily 16:10 | volume copy to `local-data/volume-backup` (keep 2 days) |
| daily cleanup | 16:30 and 23:30 | images, build cache, agent scratch, old worktrees |
| nightly snapshot | 04:30 | full snapshot + restore drill (keep 1) |
| weekly image scan | Sunday 10:00 | image vulnerability scan (first run 25 Oct) |

Removed 24 Oct: "WSL cache drop" (folded into the watchdog) and "session latency" (replaced by the perf probe).

## App switches (`deploy/ops.conf`, the one place; values on 24 Oct)

- Change freeze 08:15–15:45 IST on trading days (`FREEZE_START` / `FREEZE_END`).
- Watchdog: every 1 min; restart budget 3 with back-off 0 / 120 / 600 s; owner restart budget 2.
- Dev-only tooling (switch off when development ends, T-1662): `PERF_CAPTURE_ENABLED=1` (probe every 30 min, keep 48),
  `DEV_MEMORY_GUARD=1` (hold new heavy runs below 20 % free Windows memory, resume at 30 %; at most 2 heavy runs).
- Gate sizing: at most 10 jobs, 750 MB per job, 2 GB reserve, no new job below 1 GB free, 5 GB high / 6 GB max.

## Memory baseline (Windows Task Manager "in use")

| Moment | Host | vmmemWSL | Note |
|---|---|---|---|
| Right after start, Docker up | 57–58 % (18.1 GB) | 4.9 GB | 2.9 GB of it start-up file cache |
| After the first reclaim | 45–50 % | 3.2–4.3 GB | live stack + Claude + browser |
| Live + local copy running, idle | ~63 % | 7.5 GB | local copy adds ~1.5–2 GB |
| Old 16-job gate (before 24 Oct) | 76 % | 13.9 GB | why the gate is now capped |

Largest Windows users on a normal day: vmmemWSL 4–7 GB, Claude app 2.5–4.5 GB (grows with a long session),
ChatGPT ~2 GB, Windows services ~4 GB.

## Performance snapshot — working well, Sat 24 Oct 13:03 IST

Taken while 10 build agents and an on-demand data snapshot were running (so this is a busy-but-healthy reading, not idle).

| Measure | Value |
|---|---|
| Windows memory | 18.1 of 31.4 GB in use = 58 %; committed 24.2 GB |
| CPU | 23 % average over 6 s |
| Disks | C: 444 of 660 GB free; D: 155 of 293 GB free |
| vmmemWSL (Linux VM) | 5.7 GB; inside: 3.8 GB used, 1.7 GB cache, 8.5 GB free; load 2.3 / 2.2 / 3.5 |
| Kernel pools | non-paged 1.26 GB, paged 1.84 GB (non-paged ~1 GB is normal here; watch if it keeps rising) |
| Largest Windows users | vmmemWSL 5.7 GB, Claude app 2.5 GB, Windows services 1.4 GB, Chrome 0.8 GB, Defender 0.5 GB |
| Live containers | decisions 412 MB, server 243 MB, market-data 193 MB, ai 193 MB, live-signals 151 MB, web 101 MB, trades 67 MB, jobs 24 MB (all well under their limits, CPU near 0 off-market) |
| Live pages (server answer) | Options 15 ms, Development 15 ms, System 36 ms; in Chrome the Options page loads in 0.3 s with 211 KB |
| Live reads | Options signals 35-55 ms, chart history 140-320 ms, Desk inbox 160 ms warm |
| Lean release gate | 6.5 min, peak ~67 % Windows memory (old gate 7-9 min, 76 %) |

## Re-read every value

```powershell
Get-Content $env:USERPROFILE\.wslconfig
wsl.exe --version
Get-Service Tailscale; tailscale serve status
Get-ScheduledTask | Where-Object TaskName -like 'MarketMind*' | Get-ScheduledTaskInfo
docker version; docker system df; docker ps --format "{{.Names}} {{.Status}}"
Get-ItemPropertyValue 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power' HiberbootEnabled
```
