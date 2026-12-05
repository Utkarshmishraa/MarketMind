# Migration checklist: moving development to another Windows machine (7 Oct 2026)

## 1. Context now stored in the repository
| Topic | File |
|---|---|
| Permanent rules, navigation, workflow | `CLAUDE.md` |
| Product purpose, history, why | `README.md`, `docs/DECISIONS.md` |
| Services, boundaries, data flows, AI routing, topology, remote access | `docs/ARCHITECTURE.md` |
| What works, what is open, doc-vs-code discrepancies | `docs/CURRENT_STATE.md` |
| Decisions, rejected approaches, assumptions to revalidate | `docs/DECISIONS.md` |
| Open work, deferred items | `docs/CURRENT_STATE.md` (§4, §7) and the task database (`python scripts/tasks.py list`) |
| Agent roles, verification, release flow | `CLAUDE.md` (commands: `docs/COMMANDS.md`) |
| Tickets and requirements (R-xxx, T-xxx) | `docs/BOARD.md` |
| Operator guide, ports, data paths | `docs/OPERATIONS.md`, `README.md` |
| Process, freeze, go/no-go | `docs/PROCESS.md` |
| Forensic audit and decisions D-001..D-010 | git history: `543472879:docs/audit/2026-10/` (decisions in `docs/DECISIONS.md`) |
| Design notes per ticket | `docs/designs/` |
| Reviews | `docs/reviews/` |

Facts moved from Claude's local auto-memory into these docs:
- the live machine and dev machine roles, and the Kite one-session rule
- the release flow and the branch quirk
- the user decisions of 2, 5 and 6 Oct
- the Liquide benchmark summary
- private remote access through Tailscale Serve
- the M1 milestone
- collaboration lanes
- the frozen originals

## 2. Context still local-only on the old dev machine (RTX 2060)
| Item | Where | Action |
|---|---|---|
| Parked T-368 work (git stash) | stash `bb166d72be86` | **pushed** as branch `parked/t-368-partial` on GitHub; resume with `git checkout parked/t-368-partial -- <paths>` or cherry-pick |
| Claude auto-memory | `C:\Users\utkar\.claude\projects\D--Projects-Market-Inteli-Assist\memory\` | content summarised in the docs above; copying is optional (memory dirs are keyed by the project path, so they only load if the path matches) |
| Session transcripts | `C:\Users\utkar\.claude\projects\...\*.jsonl` | not needed; do not commit |
| Untracked evidence | `evidence/feedback/2026-10-05/session-notes-handwritten.webp`, `evidence/testing/2026-10-04/*`, `evidence/testing/2026-10-06/` | may contain personal info: copy by hand if wanted, never commit without checking |
| Private UI screenshots | `evidence/private/` (gitignored) | optional copy |
| Uncommitted partial edit | `core/web/app/ideas/page.jsx` | finish or discard before moving |
| Codex config | `C:\Users\utkar\.codex\` (contains `auth.json`) | never copy into the repo; log in again on the new machine |
| Dev WSL runtime data (DBs, caches, replay data, history) | `/opt/core/*/data`, `/var/lib/core`, `/opt/core/replay_lab/data` inside WSL | rebuildable; to keep it use **Export MarketMind Session** / **Import MarketMind Session** (`C:\ProgramData\MarketMind\Sessions`) |

## 3. Configuration to set up on the new machine

Known-good baseline of `utkarsh-1` (owner, 24 Oct 2026: "keep the setting snapshot with us for future ref"; compare
after a restart, a Windows / WSL / Docker update or a move; no secrets):
- **Windows:** 31.4 GB RAM, 24 logical CPUs. Fast Startup is on, so a true clean start is **Restart**, not Shut down.
  Docker Desktop does not start at sign-in (owner 24 Oct): start it before the market opens. Tailscale service
  Automatic (check `Get-Service Tailscale` when the address fails).
- **WSL** (`%USERPROFILE%\.wslconfig`): `[wsl2] memory=14GB, processors=22`, `[experimental] autoMemoryReclaim=dropCache`;
  Ubuntu-22.04 (tests, gates) and docker-desktop share one VM. The gate runs under a 6 GB memory cap.
- **Docker Desktop:** resource saver off; build cache capped at 4 GB (pruned daily). Container limits are in
  `deploy/docker/compose.yaml` (decisions 4 GB / 4 CPUs and jobs 6 GB / 4 CPUs are the largest); real use after a
  restart was about 0.9-1.6 GB for all eight.
- **Scheduled tasks** (`MarketMind *`): Docker watchdog every minute, hourly safety copy in session, morning check
  08:30 weekdays, after-close copy 16:10, daily cleanup 16:30 and 23:30, nightly snapshot 04:30, weekly image scan
  Sunday 10:00.
- **Memory:** 57-58 % in use right after start, 45-50 % after the first reclaim, ~63 % with the local copy running.
- Re-read the values: `Get-Content $env:USERPROFILE\.wslconfig`, `wsl.exe --version`, `tailscale serve status`,
  `Get-ScheduledTask | Where-Object TaskName -like 'MarketMind*'`, `docker system df`, `docker ps`.
- **Clone:** `git clone https://github.com/Utkarshmishraa/MarketMind.git`, then
  `git checkout develop`, then `git config core.hooksPath .githooks`.
- **Git identity:** `git config user.name` and `user.email` (the user's own).
- **Install the runtime:** Docker Desktop (WSL2 backend), then the remote-access and Kite-callback steps in `docs/OPERATIONS.md` section 11 and the deploy commands in
  `docs/COMMANDS.md` (`scripts/mm.ps1 deploy <sha>`). WSL Ubuntu-22.04 is only needed for the release gate
  (`core/scripts/bootstrap-wsl.sh`). Pull the Ollama models the machine can hold.
- **WSL networking (gate only):** `.wslconfig` mirrored mode is used on the live machine. Choose deliberately on a dev
  machine. Tailscale Serve exposes the private app entry point; the retired LAN gateway is not installed.
- **Claude Code:** sign in. Project instructions load from `CLAUDE.md`.
- **Codex:** sign in separately if it is used.
- **Second Windows user** on the same PC, if any: run
  `git config --global --add safe.directory <checkout path>` as that user.

## 4. Credentials and secrets: never commit, never copy through the repo
- **Kite API key and secret, access tokens:** `/opt/core/server/.env.local`, `/etc/marketmind/broker.env`,
  `/etc/marketmind/ideas.env`.
- **ai service-client token, cloud CLI logins:** `AI_ANALYSIS_PROVIDERS` machines only.
- **Remote access:** Tailscale account/device authorization. The retired Wi-Fi gateway and passcode files are not used.
- **Personal data:** `auth.json` files, Tailscale login, GitHub credentials, and any broker statements or
  screenshots with account data.

**A new DEV machine must never log in to Kite.** Only the live RTX 5070 Ti does: one session per API key.
Leave the dev machine's Kite unconfigured, or with an expired token.

## 5. Install and verify on the new machine
1. Windows 10 21H2+ or 11, Git, VS Code with the WSL extension, the latest NVIDIA driver (570+ for RTX 50-series),
   and Claude Code.
2. Install Docker Desktop and deploy the stack with the commands in `docs/COMMANDS.md` (`scripts/mm.ps1 deploy <sha>`).
   The WSL test environment (T-2440: the core and ai venvs on a released Python 3.11, `/opt/node`, jq and the other
   packages; idempotent, prints OK / WOULD / DONE per step) comes from
   `wsl -d Ubuntu-22.04 -u root -- bash /mnt/<drive>/<path>/MarketMind/scripts/wsl-run.sh core/scripts/bootstrap-wsl.sh`
   (add `--dry-run` first to see what it would change). The web node_modules come from `nm_for` on first use. The WSL systemd
   runtime and its launchers (`Launch-MarketMind.cmd`, `core/bootstrap.ps1`, the `marketmind` CLI) were retired on 21-22 Oct 2026.
3. Run the release gate on HEAD to prove the toolchain works. Expect PASS:
   ```powershell
   wsl -d Ubuntu-22.04 -- bash /mnt/<drive>/<path>/MarketMind/scripts/release-gate.sh HEAD
   ```
   Paths in docs use `D:\Projects\MarketMind`. Adjust if the new checkout lives elsewhere: scripts derive their
   own paths.
4. Read `CLAUDE.md`, then `docs/CURRENT_STATE.md` (§1 is the current checklist), then your tickets in the task database.

## Release-gate prerequisites in WSL (found on the reformatted PC, 15 Oct 2026)
`core/scripts/bootstrap-wsl.sh` installs them (T-2440): `jq` (without it the watchdog helpers count every holiday as a
trading day), the ai test venv at `/opt/marketmind/aiad/.venv` (the gate's `AI_PY` default) on a released Python
3.11 (Ubuntu 22.04's own `python3.11` is 3.11.0rc1, T-2297; the script takes the deadsnakes PPA's), and the core venv.
Run the gate with a full PATH that includes `/usr/sbin` (`scripts/run-gate.sh` sets it).
