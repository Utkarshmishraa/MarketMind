> **Start here (9 Oct 2026):** read `docs/CODEX-QUEUE.md` first: it lists what to pick up next, what is held, and whether a release is in flight.

> **User decision 9 Oct 2026 (standing): Claude and Codex both have authority to push to `main`. Claude is away until 15 Oct. Codex owns the Codex tickets on docs/BOARD.md, may commit and push them to `develop` (syntax gate), and may release to `main` with `bash scripts/promote-main.sh` (full release gate + deploy; only outside 08:15-15:45 IST on trading days; never `--no-verify`). Run the affected test suites before every commit. Hotfixes in market hours: `docs/DEMO-DAY-RUNBOOK.md` + the hotfix lane in docs/PROCESS.md 5a. Claude reviews everything on 15 Oct.**

> **Ticket first (user, 9 Oct 2026, mandatory):** never work directly on a chat request. Every request becomes a row in `docs/BOARD.md` first (what, files, acceptance, test, owner); work the board by priority; update your row at every step (IN PROGRESS when started, IN REVIEW + commit SHA when built). Anything else you notice becomes a new TODO row, not extra code.

# Codex onboarding — MarketMind (written 8 Oct 2026 ~22:00 IST by Claude, lead)

You run on the smallest model with tight limits. Read this file, then only your ticket row in `docs/BOARD.md`.
This file supersedes `docs/handoffs/CODEX.md` (old: it says D:\ paths, that Codex commits and edits the board; both
are no longer true). Repo on the live laptop LAPTOP-33V4IGM1: `C:\DONOTDELETE\MarketMind` = WSL
`/mnt/c/DONOTDELETE/MarketMind`. Branch `product-review-2026-10` (develop = main = that branch on GitHub).

## 1. Ten rules (no exceptions; reasons in `docs/DECISIONS.md`, `docs/PROCESS.md` §9)
1. **No orders.** Never call or add code that can call `place_order`, `modify_order`, `cancel_order`. Kite is read-only.
2. **No secrets.** Never open, print, log or commit `/opt/mia/athena/app/ai/.env.local`, `/etc/mia/*.env`, tokens, `.env*`.
3. **Safe defaults stay on:** trading mode SHADOW, Orchestrator approval first, Telegram forwarding OFF, signal engine observe-only.
4. **Freeze 08:15–15:45 IST on trading days** (`deploy/ops.conf FREEZE_START=08:15`): no deploy/restart/config change. Hotfix lane (trial 8–15 Oct, `PROCESS.md` §5a) is the lead's, never yours.
5. **Release gate:** `git push` runs `.githooks/pre-push` → `scripts/release-gate.sh`. Never `--no-verify`.
6. **Push by exact SHA, deploy only what GitHub has** (`git ls-remote` shows it on main). You do neither: the lead does.
7. **Only the lead commits** and only the lead edits `docs/BOARD.md`, `docs/audit/*`. You never commit, stash, checkout, reset.
8. **D-004:** market rules (lots, expiries, timings, charges) come from primary sources (NSE/BSE/SEBI/broker) with URL + date, never from memory or the user's words. Unsure → stop and write it in your hand-back.
9. **D-006:** personal limits (trades per day, daily budget, 1R) are advisory, never gates. Alert-quality gates fail CLOSED.
10. **Honest data:** demo/replay/simulated values are labelled; a missing value is UNAVAILABLE/UNKNOWN/—, never 0.
Plumbing: logs only via `market_observability`; SQLite only via `connect_db()` / `Repository.connect()`. No trading
rule/threshold edits (`risk.yaml`, `ideas.yaml`, `costs.yaml`, …): those need the user.

## 2. What changed 7–8 Oct (git log since 7 Oct)
- **v2 pages** behind switches: desk `127.0.0.1:8001/?desk=v2`, `?dash=v2`, `?mi=v2`, `?pt=v2`, `?session=v2`, `?settings=v2`, `?shell=v2`, `?chart=v2`. User **accepted** 8 Oct ~22:00: Personal trades, Market insight, Dashboard, Session, Settings, App shell, Live chart v2 (T-391/392/394/395/396/397/398).
- Orchestrator tab is named **Desk**; `/fno /signals /analysis` redirect to the Dashboard.
- **Desk sounds:** siren/coins/chime with 5 s coalescing; new-idea chime only for index ideas + the day's top-6 scan, **none after 14:45**; exit/stop sounds always. 15:45 read-only "Today's summary"; counting basis on the day block (trade = completed leg, entry = leg opened today).
- **F&O count limits off** (gates still decide; `fno_count_limits` switch keeps old values for rollback).
- **D-001: carry allowed** (no 15:15 close; cards show gap/weekend risk and trading days to expiry). CONVERTED off: a flash stop closes and records the loss.
- **Risk per trade 1 %** (was 2 %); daily budget 3R. **T-400:** 1R from Kite start-of-day cash, lots = min(risk, cash, cap) failing closed, test limits removed.
- **T-409:** NIFTY engine is now a read-only **market-context card** on the desk (Kite single source, fail-closed integrity, no alert path). SENSEX registered in `instruments.yaml` as an INDEX (BFO, lot 20, recognised only, no scanning).
- **T-405/T-407:** a carried OPEN record becomes the day's leg (no close/reopen); `scripts/repair_carried_legs.py` audited repair (dry run default; apply needs the user).
- **T-408** no WATCH_LOST on a planned restart; **T-411** NSE downloads with a browser UA, ban-list retries 07:30–08:55; **T-413** one shared Kite limiter `/run/mia/kite-limiter`.
- **T-261/T-262:** `/health/live` + `/health/ready` with heartbeats, Restart=always; `/monitor` off the event loop with single-flight + 2 s reuse.
- **T-267** fast pass after each 1-minute close; **T-406** exit source from the order book (YOUR_ORDER / BROKER_SQUARE_OFF); **T-410** signal-engine readiness on `/health` + 30-session history bootstrap; **T-412** conditional link UPDATE keeps a user skip.
- **Local AI:** `qwen3.5:9b-q8_0` (fallback `qwen3.5:9b`), CPUWeight=20 + Nice=10, `AIAD_NUM_THREAD=6`, num_ctx 8192, one model / one request at a time, no model pulls in the freeze (`aiad/src/aiad/core/warm.py`, `scripts/install-suite.sh`).
- **Freeze now starts 08:15** (`OUTSIDE_FREEZE_WARN=false`, no night warning). `Update MarketMind` refuses commits not on GitHub; one update at a time (flock).
- Designs: tokens **v1.1** (`docs/designs/design-system/tokens.json`); UX review revisions on canvases; code follow-ups wait in T-414.

## 3. Where things live
| Service (systemd unit) | Port | Code |
|---|---|---|
| mia-athena (Kite session, quotes, news, journal) | 8000 | `mia/athena/app/ai` |
| mia-orchestrator (ideas, risk, desk at `/dashboard`) | 8001 | `mia/orchestrator` (desk JS/CSS `orchestrator/dashboard/`) |
| mia-tracker (personal trades, risk-day) | 8002 | `mia/trade_tracker` |
| mia-insight-data (chain, OI, instruments, snapshots) | 8004 | `mia/insight_data` |
| mia-collector (signal engine, observe-only) | 8005 | `mia/signal_engine` |
| mia-client (Next.js app) | 3000 | `mia/athena/app/client` (`components/*-v2/`, `tests/`); private remote access via Windows Tailscale Serve |
| mia-insight | 4173 | Kite-built Insight UI |
| aiad-api / aiad-web / Ollama | 8766 / 3100 / 11434 | `aiad/` |
- Configs: `mia/config/*.yaml` (instruments, ideas, risk, alerts, session_schedule, settings_registry), `deploy/ops.conf`, `mia/config/market_calendar.json`. Units: `mia/deploy/systemd/`, `deploy/systemd/`.
- Board `docs/BOARD.md` (read your row only). Designs `docs/designs/` (`T-393-design-system.md`, `ux-register.json`). Reviews `docs/reviews/2026-10/`. Decisions `docs/audit/2026-10/DECISION-LEDGER.md`. Rules matrix `docs/audit/2026-10/RULES-VERIFICATION.md`.

## 4. Tests (run from PowerShell; Git Bash mangles `/mnt` paths)
```powershell
# Orchestrator / Tracker / Insight / signal engine (one file: replace the folder with the file path)
wsl.exe -d Ubuntu-22.04 -- bash -c "cd /mnt/c/DONOTDELETE/MarketMind/mia && /opt/mia/.venv/bin/python -m pytest -q -p no:cacheprovider orchestrator/tests trade_tracker/tests insight_data/tests signal_engine/tests"
# Athena
wsl.exe -d Ubuntu-22.04 -- bash -c "cd /mnt/c/DONOTDELETE/MarketMind/mia/athena/app/ai && /opt/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests -k 'not native_windows'"
# Client vitest (WSL copy of vitest; Windows node_modules lacks next). One file or omit for all.
wsl.exe -d Ubuntu-22.04 -- bash -c "cd /mnt/c/DONOTDELETE/MarketMind/mia/athena/app/client && /opt/mia/athena/app/client/node_modules/.bin/vitest run tests/personal-analytics.test.jsx"
# Desk JS (node --test)
node --test mia/tests/test_t389_desk_model.js
# Ops / policy
wsl.exe -d Ubuntu-22.04 -- bash -c "cd /mnt/c/DONOTDELETE/MarketMind && /opt/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops"
# AIAD
wsl.exe -d Ubuntu-22.04 -- bash -c "cd /mnt/c/DONOTDELETE/MarketMind/aiad && PYTHONPATH=src /var/tmp/aiad-test/bin/python -m pytest -q -p no:cacheprovider tests"
```
`/opt/mia` is a link to `/opt/marketmind/mia` (the gate's venv). The full gate (~10–20 min, lead runs it on push):
`wsl -d Ubuntu-22.04 -- bash /mnt/c/DONOTDELETE/MarketMind/scripts/release-gate.sh HEAD`.

## 5. How Codex works here
1. Take only a row with **Owner Codex, Status TODO**. Tell the lead which ticket you start (the lead marks it IN PROGRESS).
2. `git status` first. Edit **only the files named in the row**; re-read a file right before editing; minimal diff.
   Other agents share the checkout: never touch, revert or format files outside your ticket.
3. Add or change a test that **fails on the old behaviour**; expected values come from the ticket/spec, not from the code.
4. Run the row's test command until green. If something outside the named files seems needed, a market fact is
   unclear, or a test fails elsewhere: **stop** and report it; do not widen the change.
5. Hand back to Claude: ticket id, files changed, the test command and its last lines of output, open questions.
   Do not commit. Claude reviews, commits, updates the board and pushes. DONE needs Claude's recorded live check on the live machine (owner 18 Oct).
