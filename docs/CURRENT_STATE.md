# Current state — 15/16 Oct 2026 night (update this file at the end of every working session)

## HAND-OFF 16 Oct 2026 ~00:30 IST (supersedes every block below; those describe the old WSL/systemd runtime)

- **Runtime:** Docker Desktop on the PC `utkarsh-1` (WSL2 backend), data under `D:\MarketMind\local-data\docker`.
  Only the client is published (`127.0.0.1:3300`, Tailscale `https://utkarsh-1.tailfa041a.ts.net`). Deploy with
  `powershell -ExecutionPolicy Bypass -Command "& 'D:\MarketMind\deploy\docker\Run-Docker.ps1' -Action up -Service <names>"`
  (never `-File`; outside the 08:15-15:45 freeze). The old WSL/systemd stack and its launchers are not the live runtime.
- **Code:** develop is ahead of main (the owner merges develop -> main PRs; after each merge, merge main back into
  develop: the merge commit is the only difference). Full release gate PASSED on `21f05152` (15 Oct 23:10); later
  commits passed their suites and run in the next gate. Push from Windows PowerShell (WSL pushes hang on credentials).
- **Scheduled tasks (Windows, current user):** `MarketMind Docker watchdog` (every 2 min; ignores one-off run
  containers), `MarketMind nightly snapshot` (22:00 IST; result line in `local-data\snapshots\nightly.jsonl`, ok only
  with COMPLETE + DRILL_OK). Windows Time syncs to time.windows.com.
- **Check on the 16 Oct session:** T-772 NIFTY/BANKNIFTY PDH/PDL in the pre-market plan after ~09:00; T-808 option
  idea cards with source KITE_WS_LIVE; T-803 Desk sound without re-enabling; T-602 Desk case file loads evidence on open
  (/monitor bytes with pending cards); T-814 the 16 Oct 22:00 snapshot line ok=true; T-493 CONFLICT flags if engines
  disagree; T-495 India VIX line on cards (fills after the daily scan stores INDIA_VIX).
- **Rules learned 15 Oct:** never edit `scripts/release-gate.sh` during a gate; no Docker build/deploy or test runs
  during a gate (timing tests fail under load); run the whole `tests/ops` suite after adding an HTTP route.
- **Open work:** docs/BOARD.md (status block). Deferred on purpose to a non-trading day with owner review: T-367 desk
  login / write guard (design in docs/reviews/2026-10/t367-security-review.md), T-823 FastAPI/Starlette major upgrade,
  T-808 tier A broad subscriptions. Codex tickets: T-813, T-815..T-818, T-822 (T-819 blocked on an owner decision).
- **Docs of this cycle:** docs/transformation/ (STATUS-2026-10-15, DATA-RIGHTS, STORAGE-BUDGET,
  SECURITY-DEPENDENCIES-2026-10-15, LEDGER), docs/reviews/2026-10-15-dashboard-review.md, T-497 closure.


## HAND-OFF 9 Oct 2026 ~06:40 IST (superseded by the 16 Oct block above)

- **Live = e0bd300** (full gate passed, deployed 06:37). Demo check: only FAIL is the Kite login (user, after 06:00).
- **Being promoted ~06:40:** develop with T-418, T-428, T-449, T-480, T-417, T-461, T-471, T-438, T-465 (all reviewed).
  If that gate fails, main stays e0bd300; do not deploy inside 08:15-15:45 except through the hotfix lane.
- **Outage 04:05-05:11 (T-507):** WSL powered off after Repair because the owner's logon keep-alive task
  `MarketInteliAssist-WSL` is missing. A keep-alive was started at 05:19 (WMI). The user runs `Move-MarketMind-Owner.cmd`
  as administrator after 15:45. If pages stop answering: double-click `Launch-MarketMind.cmd`.
- Deferred on purpose: T-442 (AIAD reads GET /decision), T-463 (Kite holdings field semantics to verify), T-426 (with T-370).
- Board: 0 IN PROGRESS; many IN REVIEW (Claude reviews / user accepts). Codex tickets left: see docs/BOARD.md.


## HAND-OFF 9 Oct 2026 ~03:25 IST (supersedes the 01:20 block below)

- **Live = 8899fbf** (main, full gate passed, deployed 03:11, demo-check 0 FAIL / 3 pre-open WARN).
- **Being promoted at 03:25:** develop 3e50258 (pick clarity, desk tokens, 6 rehearsal fixes, audit fixes T-431 C1 /
  T-432 C6 / T-435 news, DECISIONS.md, board T-431..T-506). If that gate failed, main stays 8899fbf (stable).
- **Orchestrator audit fixes** (T-431 C2/C3, T-432 C7, T-433 gap-through-stop, T-434 loopback parsing) were being
  finished by an agent in `mia/orchestrator/*` (candles, ideas/service, signal_router, pipeline, ideas/lifecycle, the
  routers, picks, market_context, card_risk + 4 new tests). If they are still UNCOMMITTED: run
  `cd mia && python -m pytest -q orchestrator/tests`, commit only green files by explicit path, push develop, then
  `bash scripts/promote-main.sh` (outside 08:15-15:45). The 06:26 scheduled release also promotes develop.
- Do not commit the T-370 archive moves (`archive/`, the `D` rows under `mia/athena/app/ai/`) until after the session.
- Stakeholder status: `docs/reviews/2026-10/stakeholder-findings-status-2026-10-09.md`; Codex tickets T-436..T-485.


## HAND-OFF 9 Oct 2026 ~01:20 IST — live CLIENT DEMO today (read this first)

**Rules for today (user/board):** no dummy/demo/replay data on any screen while the market is live (TEST mode only
before 09:15 / after 15:30, labelled); the Orchestrator desk (v2, now the default) must be shown in action and the AI
assistant (AIAD, local qwen3.5:9b-q8_0) visibly helping. **Do not promote/deploy to main before 06:00 IST** (user).

**State:** live = 327e35e (main). develop = all demo work (syntax-checked only): desk v2 default + desk AI assistant
(explain/ask/debrief, AI chip), dummy-data gate (server-checked test mode per app), every-page critical banner + one
sound owner, live position prices from the Kite stream with on-tick stop/target alerts, give-back + 10-entry advisory,
AIAD whole-day evidence + personal summary, logs/bundle verify + Windows mirror, risk 2 % / cap 15 % (user).
Agents still running at hand-off: approve->track end-to-end verification, UX clarity of the trade file / case file,
NIFTY bias with hysteresis + rule's contract + Insight cross-check + truth checks + morning watchlist + approaching
chime + louder sound, demo readiness script (scripts/demo-readiness.sh).

**06:00 steps (lead):**
1. Commit any finished agent work (check `git status`; never commit a file another agent is still editing).
2. `bash scripts/promote-main.sh` — full release gate on develop's head (~15 min), push main, deploy. Fix any gate
   failure on develop first; never `--no-verify`.
3. Verify: `bash scripts/demo-readiness.sh` (or by hand: desk v2 at http://localhost:3000/orchestrator, AI status
   available, no TEST/DEMO markers, live prices, ban list). Model loaded 100 % GPU (`ollama ps`).
4. Freeze 08:15-15:45: only hotfixes via the hotfix lane (`marketmind update <sha> --force-reason "..."`).
5. The user logs in to Kite after 06:00; rotates the Kite API secret after 15:45.

**Push rules now:** develop = syntax-only gate (seconds); main = full gate; Update deploys GitHub main only; promote
after a major feature or at 10 commits ahead (`scripts/promote-main.sh`).

## Session of 7-8 Oct night (live laptop, Claude lead)
- **Live machine = LAPTOP-33V4IGM1, owner account "Utkarsh Mishra"** (moved from vasun on 7 Oct, T-384; vasun is a
  guest). Kite API key/secret are stored; the daily Kite login is the user's (after 06:00).
- **Deployed and on GitHub (develop = main = product-review-2026-10): `c5dabc7`** (8 Oct 04:43, gate passed, all
  verify checks passed). It contains: T-400 risk and sizing (1R from Kite start-of-day cash, lots min(risk, cash,
  cap) failing closed, daily budget from entry, test limits removed, trade R from the entry stop); desk v2 (behind
  "New desk layout" / 127.0.0.1:8001/?desk=v2, full-page; the Athena-embedded page always shows the current desk)
  with Review view, tour, after-close review; Dashboard v2 (?dash=v2), Market insight v2 (?mi=v2), Personal trades
  v2 (?pt=v2), Session control v2 (?session=v2), Settings v2 (?settings=v2); Settings security (request token never
  shown); the Orchestrator event-loop freeze fix;
  the app-shell scroll fix; the gate now runs the client production build.
- **Process:** push by exact SHA through the pre-push gate; deploy only that SHA after `git ls-remote` shows it
  (memory: deploy-only-after-push). Hotfix lane trial 8-15 Oct (docs/PROCESS.md §5a). Scheduled read-only health
  check every 15 min in market hours: task `marketmind-market-watch`.
- **Open (backlog):** AIAD answers rejected by the advice guard need a clearer message and a better prompt
  (request 447); v2 backend tickets (ban-list fetch trigger, T-391 BE1-BE6, masked Kite user id); M8 collateral check
  on the live machine; the 8 Oct early-morning "Kite token EXPIRED" readings were real, not a
  misread (checked 05:47): the token was expired at 04:45, a login at 04:49 made it valid (04:58 PASS), and Kite
  dropped that pre-06:00 session again by 05:08 (first margins SESSION_INVALID). A login before 06:00 IST does not
  last (Athena already warns about it); log in after 06:00. Athena treats only network errors, 5xx and 429 as
  "unverified", never as expired; the user's 8 Oct direction notes (docs/backlog/2026-10-08-user-direction.md) await specialist
  review after market hours.
- **Design work paused (user, 8 Oct ~02:45: build approved UI first; design resumes after 20:00).** Resume point:
  the eight review revisions (T-393/394/398/399/401/402/403/404, reviews in docs/reviews/2026-10/ux-T-<n>-review.md)
  are NOT done; only docs/designs/design-system/tokens.json v1.1 (contrast, target sizes, new status words) is done.
  Generator scripts for every canvas are in docs/designs/canvases/_tools (ds_build.py = shared CSS, *_pages.py per
  page, gen_teaching.py); re-running a page script regenerates its canvas with the new base CSS.
- **Rules from the user this session (all in memory):** knowledge comes from experts and primary sources, the
  user's feedback is information; every design gets an expert-trader review; charts only on demand except the
  Live chart page; push gate-passing work to main as it lands (never 08:15-15:45).

## Branch and builds
- **Branch:** `product-review-2026-10`. `develop`, `main` and the branch are all at `5b3d17e` on GitHub, and the
  gate passed.
- **Live machine:** it last reported `8887192` deployed, with GO on the morning check. The user is updating to
  `5b3d17e`.
- **Parked work:** git stash `bb166d72be86`, "T-368-partial + unfinished T-372/T-375 tests". It holds the
  embargoed backtest split (T-368). Its two test files have since been restored and committed. Resume with
  `git stash apply bb166d72be86` on the dev machine. The stash is local only: see `MIGRATION_CHECKLIST.md`.
- **Uncommitted:** `mia/athena/app/client/app/orchestrator/page.jsx` holds a partial edit (embed flag) from an
  agent that hit its usage limit. Review it or discard it.

## Works (verified by tests and the user on the live machine)
- **Deploy:** WSL/systemd stack, `marketmind update` with verify and rollback, watchdog, morning go/no-go, the
  nightly batch chain (11 jobs green on 6 Oct) and the evening session bundle.
- **Core flows:** Kite login on the live machine, the Orchestrator desk (SHADOW mode) and the approval inbox.
  Personal trades are captured from fills: on 6 Oct the user thanked us for the trade capture.
- **Remote app access:** the old Wi-Fi gateway and phone passcode are retired. Local use is `http://localhost:3000`;
  private remote use is the Tailscale Serve HTTPS URL documented in `docs/DOCKER-LOCAL.md`.
- **Release gate:** full suites green at `69b7a0d` and later: orchestrator, trade_tracker, insight_data and
  signal_engine 3,172 passed; athena 452; client vitest 309; ops 305; e2e 9 of 9.

## Built, awaiting the user's acceptance on the live machine (IN REVIEW)
- **UI:**
  - layered header with one clock and one refresh
  - Orchestrator desk: two-row header, icon ack/snooze, alerts-per-day cap (own-trade alerts never capped),
    alert history with CSV
  - personal trades: "No stop set" plus a Set-my-stop form, fills-based charges, a compact KPI strip and a
    Performance section
  - dashboard: KPI strip, index table, movers, Kite index names, verified constituent lists, OLD/UNTIMED fix
  - live chart: ranges 1D–MAX, scroll-back, level groups and indicators
  - Settings opens on Zerodha API Connection
- **Audit fixes:** T-360, T-362, T-365, T-369, T-372, T-374, T-375, T-377 and the trader-review must-fixes
  (`docs/reviews/2026-10-07-orchestrator-desk-trader-review.md`).

## Partially done / broken / open
- **UI items the user re-raised on 7 Oct**, with agents stopped at the weekly limit before finishing:
  - a duplicated page title inside pages (the Orchestrator tab shows "Orchestrator" again)
  - the dashboard heatmap uses ~75% of the screen
  - Settings long text is not wrapped
  - Session control is read-only rows, not real toggles
  - the Market Insight native page is not built
  - the ManualTradeJournal has no page yet
  - the Kite symbol copy can still paste garbled text (likely the clipboard API on plain-HTTP pages)
- **Tailscale access:** Docker uses Tailscale Serve as the only remote app entry point. Confirm the current Serve
  status with `tailscale serve status` when a remote device cannot resolve the private hostname.
- **"Scan status unavailable":** seen by the user; cause not yet confirmed.
- **Option tracking vs label:** option cards now say INTRADAY, exit same session, but the outcome tracking still
  runs to targets, a stop or expiry week (B-001 follow-up).
- **Stale-price banner:** it reads the open-positions list. Not yet verified that every row is a taken trade.
- **Insight materiality:** the median-change threshold may leave early-session buildup classes sparse.
- **Expiry-holiday rule:** the T-377 rule came from search summaries. Verify it against the NSE page (D-004).
- **Old lists in `config/instruments.yaml`:** stale lists remain, ignored by the shipped config.
- **T-375 findings F1–F12:** real defects marked strict xfail, listed in `docs/designs/T-375-tests.md`. Examples:
  a zero or negative stop passes the live-price check, NaN `minutes_to_close` skips close rules, liquidity fails
  open on an unreadable limit, and risk_budget accepts NaN equity.
- **Device approval for remote devices:** deferred. Its half-built code was reverted to the `1e9bddd` state.
- **The two unexplained live-machine crashes of 6 Oct (T-350):** still unclassified. The next Crash Report includes
  a market-hours block.
- **After the costs change:** `backtest_run` must be re-run (delivery NSE charge 0.00307).

## Next priorities (also in `ROADMAP.md`)
1. **The user's 7 Oct UI list.**
   - Duplicate titles, heatmap, Settings text, Session toggles, Market Insight page, journal mount.
   - Kite symbol parser and copy fix.
2. **Tailscale in mirrored mode.**
3. **T-375 xfail defects** into the gates (fail closed).
4. **T-368** backtest split from the stash, and **T-376** personal tracking audit.
5. **Option tracking** aligned with the intraday labels; the bhavcopy calibration ticket (T-378, proposed).

## Known discrepancies between docs and code (do not trust the older doc)
| Doc | Says | Reality |
|---|---|---|
| `mia/CLAUDE.md`, `mia/AGENTS.md`, `mia/SKILL.md` | work in `Market Inteli Assist` on `enable-notification`; tracker `docs/PROJECT_TRACKER.md`; "AI explanation local only" | MarketMind repo, branch above, `docs/BOARD.md`; cloud CLIs allowed via `AIAD_ANALYSIS_PROVIDERS` on opted-in machines |
| `mia/SERVICE_RESPONSIBILITIES.md` (2 Oct) | Insight is Fyers-backed; Tracker "not built"; breadth stubbed | Insight is Kite-built (`insight_data`); Tracker live with personal trades and analytics |
| Old memory and early notes | Windows launcher `start-market-stack.ps1`, venv in `athena/app/ai/.venv` | WSL-only stack, `Launch-MarketMind.cmd`, venv `/opt/marketmind/mia/.venv` |
| `README.md` | from Windows use 127.0.0.1 | localhost is the local entry point; remote access uses private Tailscale Serve |
| Morning check "YOUR LIMITS AT A GLANCE" | fixed rupee test amounts per trade and per day, and 5 trades, shown as limits | T-400: 1R (your `risk_pct` x Kite start-of-day cash, capped by `trading_capital_cap_rupees`), the daily budget (`daily_limit_r` x 1R) and the capital base, live from GET /api/orchestrator/risk-budget, or "UNAVAILABLE: Kite margins not read yet"; personal limits are advisory, not gates (D-006, T-362) |
