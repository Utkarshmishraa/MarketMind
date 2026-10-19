# Handover: Claude → Codex, Mon 19 Oct 2026 16:30 IST

Owner decision (19 Oct): Codex completes and tests the open board by **Wed 21 Oct**; **one deployment Thu 22 Oct morning,
before the 08:15 freeze**. Claude is out of capacity. Work only from the board (`docs/BOARD.md`, change it with
`python scripts/tasks.py`); every ticket carries its wave, details, acceptance and test command.

## 1. Where things stand

| Item | State |
|---|---|
| Docker (live) | web app `827f6b35` (deployed 16:17); every other service from `cc941fd1` (06:29). All 9 containers healthy. |
| `develop` | `827f6b35` + board commits, pushed. `main` = `24f178bc` (PR #77, owner merged). |
| Your 27 branches `codex/T-*-1` | merged by Claude into tip `e13e84f6` (kept, not on develop): **gate FAILED** (client vitest, 74 e2e, 32 visual). Full list: `.collaboration/logs/merge-e13e84f6-failures-20261019.txt`; logs: `local-data/gate-logs/e13e84f6/`. |
| Calendar | **Tue 20 Oct is an NSE holiday.** Wed 21 Oct is the only live session before Thursday: plan the live checks for it. |
| E: drive | owner unplugged it; the archive copy waits (ticket T-1066). |

Conflicts Claude resolved in `e13e84f6` (keep them when you rebase): `PortfolioPage.jsx` (T-1095 over T-1079),
`PersonalTradesV2.jsx` (T-1013 lane order + T-1098 `EmptyState`), `ChartV2.jsx` / `ChartV2View.jsx` (keep both
`data-trend` and your session divider).

## 2. Order of work

1. **Your own merge failures first** (wave 1, your 28 tickets): rebase each branch on develop, fix the root cause of
   each failure (most are EXISTING suites: Portfolio rupee masking on untrusted/LAN views, Dashboard/Desk UNAVAILABLE
   paths and /risk-day open risk, Insight demo-source withholding, Trades KPI tiles, AI panel duplicate text, duplicate
   "Show N more"). Then `scripts/precheck.sh all` on the combined result.
2. **Wave 1 Claude tickets** (34): listed below with what is already known.
3. Wave 2 if time; wave 3 needs live events (Wed session) or is longer work, not blocking Thursday.

## 3. Wave 1: what is already known

| Ticket | Known root cause / plan |
|---|---|
| T-1110 URGENT signals lost in Docker | signal-engine posts to `http://127.0.0.1:8001` = itself; `gateway.py` refuses non-loopback. Allow the stack's own compose service names (orchestrator) only; test the guard; proof: `engine_signals` rows in session. |
| T-1121 Charts memory (tab reached 14.9 GB) | deployed partial fix (indicator cache, update-last-bar). Add the soak test (fixture stream 5 ticks/s, 10 min, heap/process bound). Proof: a Charts tab open through Wed's session stays small (Chrome Shift+Esc). |
| T-1104 + T-951 quotes 4-8 s | Insight data service calls Kite quote ~0.67/s, shared limiter (`local-data/docker/kite-limiter/quote.next`) queues; dashboard quotes 503 after 8 s. Coalesce concurrent quote requests into one Kite call/s with a 1-2 s cache, or serve company prices from the signal engine ticks; Dashboard retries a failed refresh on the next poll. |
| T-1119 card backtest missing | Desk evidence step shows "Backtest UNAVAILABLE: not in this payload": attach the family backtest summary (n, T1 rate, net/trade, too-few qualifier) to the inbox payload. Unblocks T-935. |
| T-1120 risk & size UNAVAILABLE | lots that fit / charges / worst case missing while Kite cash is read: find the missing input; facts only, never sizing advice (D-006). |
| T-1086 pre-open grey cards | after the 06:00 day roll today's change is 0 → no colour. Carry the last session's move labelled "last session · <date>" until the first tick (Dashboard index cards + Insight dOI). |
| T-1087 softer text | `#e7eaef` → about `#cdd5df` in every token copy (globals `--text`, v2 module `--tx`, shell `--sh-tx`, alerts `--ga-tx`, desk `--dv-tx`). **Owner sees before/after screenshots of Dashboard + Insight first.** Baselines updated with that reason. |
| T-1085 + T-970 | readiness "Services healthy" prints raw ids (`athena healthy`): map to page names; T-970 closes when no "Athena" is visible anywhere. |
| T-1103 false recorder FAIL | recorder writes only on new events; check fails after 600 s of quiet. Write a heartbeat per poll; check reads it. |
| T-1112 picks STALE | picks engine read the signal engine as stale after the 11:27 WS drop; recover within a minute. |
| T-1111 slow gap refill | after a 15 s WS drop the engine refilled 219 symbols one every ~6 s (~20 min). Refill only the affected bar(s), batched at the historical limit. |
| T-1113 stale staged ideas | 16 Oct staged ideas still APPROACHING/PENDING: lapse at their session close. |
| T-976 + T-1114 exit facts | THIN card says "HARD TO EXIT" but shows only spread "OK" with no bid/ask; held legs read UNAVAILABLE from the chain → use the tick/quote feed. |
| T-1115 trailing label | a hit trailed stop must say "Trailing stop reached" with the trail history. |
| T-1048 adopt button | "Track with this plan" for a personal trade matching an idea was never built. |
| T-803 RECURRING sound | "Enable sound" not remembered across pages: investigate (preference storage + AudioContext resume on first gesture) before fixing; e2e across two pages. |
| T-994 RECURRING limiter flake | `test_two_processes_really_wait...`: a late wake followed by a grant on the fixed slot; decide spacing-from-actual-grant vs window-rate assertion; no loosened bound. |
| T-1082 AI endpoint | your switch/panels are built; build `GET /api/aiad/assist?page=&id=` in AIAD from local Qwen (`qwen3:8b` on the GPU via `host.docker.internal:11434`), cached, provider-labelled, explanation only; MIA proxies it. |
| T-927 / T-966 / T-968 Desk speed | `monitor_build_slow` p50 1.6 s (max 6.7 s), market-context 1.5-6.7 s. Profile build/annotate; keep market context warm. |
| T-1083 Docker clean start | script: trim build cache to 6 GB (`docker builder prune --keep-storage 6gb`), drop VM caches, health check; schedule needs the owner's OK. |
| T-1073 / T-971 / T-978 | proven by the 20 Oct night runs: check `local-data/snapshots/nightly.jsonl` (ok:true, DRILL_OK) and batch-health after 04:30 Tue. |
| T-1066 | archive outbox has 19 sessions (125 MB) on D:; when the owner plugs E:, run `deploy/docker/Mirror-Archive.ps1` and verify checksums + README on E:. |
| T-1122 / T-1123 trend lines | deployed; verify in Wed's session (break, redraw, main vs short). |
| T-1078, T-1116, T-1117 | small: Desk chip clipping; wording/incident/scanner-tag leftovers; watchdog storage forecast reading. |

## 4. Rules that still bind (CLAUDE.md, memory of the owner's decisions)

- **Never** call `place_order`, `modify_order` or `cancel_order`. Never read, print or commit secrets.
- **Change freeze 08:15-15:45 IST on trading days**; **no heavy runs in market hours** (no Next build, Playwright,
  precheck or gate 09:15-15:30: the live Docker stack shares this PC). Wed 21 Oct is a trading day.
- **No unverified build reaches Docker**: full gate on the exact SHA, then deploy that SHA.
- Every UI change: a Playwright e2e on mocked data with a fixed clock that fails on the old behaviour; baselines updated
  only with a stated reason after looking at them. No sleeps, silent catches or weakened assertions as fixes.
- A ticket is DONE only with a recorded live check (evidence in the board row). Tests alone = IN REVIEW.
- Colours: Dashboard and Insight are the reference; shared tokens in `app/globals.css` (results `--up` blue /
  `--down` orange; health `--ok` / `--act` / `--crit`). Never call any part of the app "Athena" on screen.
- Board only through `python scripts/tasks.py`; commit `docs/board.json` + `docs/BOARD.md` with each change.
- Cleanup is part of done: `bash scripts/cleanup-check.sh` passes; no scratch files in the repo.

## 5. Commands (also in docs/COMMANDS.md)

| Purpose | Command |
|---|---|
| Full gate (≈6-8 min) | `wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/d/MarketMind/scripts/run-gate.sh` (logs: `local-data/gate-logs/<sha>/`) |
| Deploy all | `powershell -ExecutionPolicy Bypass -Command "& 'D:\MarketMind\deploy\docker\Run-Docker.ps1' -Action up -Ref <sha>"` |
| Deploy web app only | same with `-Service client` (other containers keep running) |
| Health | `docker ps --format "{{.Names}} {{.Status}}"`; System page `http://127.0.0.1:3300/system` (tabs: checks, settings, accounts, jobs) |

Known quirks:
- **Run-Docker exit 255:** PowerShell 5.1 turns docker's stderr progress into errors (exit 255). The deploy is fine if the containers show "Started" and healthy. The nightly snapshot had the same cause (fixed today, T-1073).
- **Stale pages after a deploy:** an open browser tab keeps the old JS after a client deploy, so reload before live checks.
- **Single vitest files from the D: checkout:** copy the client plus `mia/config`, `mia/orchestrator/dashboard` and `deploy` to `/dev/shm` with node_modules linked. Running from your worktree failed on config paths (`config.calendar null`). Run the full suites inside `scripts/precheck.sh`.
- **Gate flake under load:** the limiter timing test can fail when a gate runs during market hours (T-994). Don't run gates in market hours.
- **Kite token:** it expires about 06:00. The owner logs in from System → "Open Kite login", and it returns through `https://utkarsh-1.tailfa041a.ts.net/kite-callback`.

## 6. Thursday 22 Oct deployment (before 08:15)

1. Wed after 15:45: merge everything finished into develop, run `scripts/precheck.sh all`, then the full gate on that SHA.
2. Deploy that SHA (all services) Wed night or Thu 06:30-07:45: `Run-Docker.ps1 -Action up -Ref <sha>`.
3. Live check in Chrome (owner's screen 1920x911, plus 1366x768 and 390x844): Dashboard, Desk, Trades, Insight, Charts (open a trade pair; watch memory), System tabs, Backtest, Paper ledger. Record evidence in each ticket and close DONE.
4. Open the develop → main PR for the owner (https://github.com/Utkarshmishraa/MarketMind/compare/main...develop); the owner merges.
