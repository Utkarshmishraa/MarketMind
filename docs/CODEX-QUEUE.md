# Codex queue — what to pick up next (kept current by Claude, the lead)

Read this file first at the start of every Codex task, then the ticket row in `docs/BOARD.md`.
Rules: `docs/CODEX-ONBOARDING.md` (ticket first, one ticket per commit, tests that fail on the old code, never
`--no-verify`, never commit during the 08:15-15:45 freeze without the lead's go-ahead, never edit a file the queue marks
as "held"). When a ticket is built: set its row IN REVIEW with the commit SHA and run `python scripts/board_summary.py`
in the same commit, then take the next item here.

## Status — updated 9 Oct 2026 12:15 IST (user: Codex works in parallel NOW, unblocked)
- Codex may commit its own tickets to develop now (commit by explicit path, never `--no-verify`, never `add -A`).
  Main / deploy stay with the lead today (hotfix lane in market hours).
- Live: ae6c65c is being gated + deployed by the lead (T-527 case scroll, T-525 desk cards). T-526 (stock option quotes)
  was rolled back at 11:40 and is being rebuilt by a Claude agent.
- LAN / phone access is PARKED by the user: skip any LAN/phone/Tailscale work.
- Held files (do not edit, other agents are in them today):
  - T-370 dead-code work: `mia/orchestrator/config.py`, `mia/orchestrator/engine.py`, `mia/orchestrator/dashboard/dashboard.js`, `archive/`
  - T-526 rebuild: `mia/insight_data/*`, `mia/orchestrator/ideas/liquidity.py`, `mia/orchestrator/ideas/router.py`,
    `mia/orchestrator/tests/conftest.py`, `mia/orchestrator/tests/test_liquidity_quote.py`
  - Desk v2 (T-525/T-529, Claude): `mia/orchestrator/dashboard/desk-*.js|css`, `mia/orchestrator/desk_watch*.py`,
    `tests/e2e/desk-v2-ui.cjs`

## Now (in this order) — updated 9 Oct 13:25 IST
Done by Codex and reviewed: T-533, T-534, T-535 (gate test updated for /fno/:path*), T-543 (no builder bug: trailing stops), T-544.
Commit rule (shared checkout): `git commit -m "..." -- <paths>` (new files: `git add -N <file>` first); never leave files staged.
1. **T-536** Open P&L disagrees on one screen (Personal trades v2: header 'Open P&L +₹578.50' vs trade file 'open profit ₹143.00'
   for the only open trade, 9 Oct ~12:05). Find the two code paths (header summary vs trade file in
   `mia/athena/app/client/components/personal-v2/*` and the Tracker fields they read: `pnl`, `unrealised`, `leg_pnl`, `day.unrealised`),
   name the basis difference (realised legs / fills vs avg / stale price) and make both show the same number with its basis named.
   Test: header open P&L == sum of open trade files for the same payload (fixture with a partly closed leg). T-532 is done, the files are free.
2. **T-537** Portfolio header contradicts every other page (T-529 F1/F2): 'UNVERIFIED', quote age UNAVAILABLE, 'mode not reported'
   while the shell shows in session / live / SHADOW; 'Kite holdings available (1)' but the table is empty. Make the Portfolio status
   read the same sources as the shell (find them in `components/shell-v2/*`) and render the Kite holding row. Files:
   `mia/athena/app/client/components/portfolio/*` (+ tests). Logic change: commit to develop, Claude ships it.
3. **T-547** Dashboard v2 'Your day' / 'Needs you' timeout (row on the board): `components/dashboard-v2/useDashV2.js` + tests.
4. **14:00 IST, read-only:** T-523 re-measure stock idea alert latency (bar close -> inbox `received_at`) for ideas after 13:45;
   write the numbers into the T-523 row (no code).
5. **After 15:45 only:** T-429 / T-430 / T-485 read-only evidence checks (see their rows).
Not yours today: desk files (T-546 in progress, BLOCKER), `mia/orchestrator/` DB/scheduler files (T-530 in progress),
`ideas/router.py`, T-539 (Claude), held T-370 files.

## Next (after "RELEASE DONE", small tickets, in this order)
1. **T-473 leftover** — the ACTIONABLE docstring in `mia/orchestrator/aiad_validation.py` (docs-only change in that file).
2. **T-459 leftover** — the desk sound note says why a chime did not play (flood mode / rate cap / merged):
   `mia/orchestrator/dashboard/alerts-fx.js` + `desk-v2.js`, test `mia/tests/test_hidden_counts.js`.
3. **T-450 leftover** — `news_history` pruning switch (`NEWS_HISTORY_DAYS`, default 0 = keep) in
   `mia/athena/app/ai/src/services/market_feed.py`, and the 5 MB `market_events` download cap in `mia/market_events/sources.py`.
4. **T-463 follow-up** — `mia/athena/app/ai/src/services/zerodha_service.py` coerces a missing `dayChangePct` to 0
   (`float(x or 0)`, lines ~105/151/166/197/239): keep it None and render "—" (only after T-370 is committed; that file
   has held edits today).
5. **T-416 / T-468** — tokens v1.1 colours for Dashboard v2, Market insight v2 and the remaining v2 modules (colours
   only; fonts were raised in T-509, do not change sizes).
6. **T-522** — home page hydration warning (React #418/#425 on /): render the clock/time text after mount; test with a headless load (see the board row).
7. **T-462** — news labels (keyword rule, publisher + "via feed", feed counts) in `mia/athena/app/client/app/news/page.jsx`.

## After 15:45 only (read-only evidence)
- **T-429 / T-430 / T-485** — the daily read-only evidence checks listed in their rows.

## RELEASE DONE
- **9d448d9 deployed 13:45 IST 9 Oct** (hotfix lane, guard OK, 0 loop stalls): T-546 desk 3 columns, T-530 stall fix + watchdog, T-531, T-532+T-541, T-545, T-538, T-542, T-544, Codex T-533/T-534/T-535 (b3771f2 deployed 13:21 was auto-rolled back by the guard during a T-530 stall).
- **41af2e2 deployed 12:40 IST 9 Oct** (hotfix lane, full gate, guard OK: 0 quote failures): T-526 load-safe stock option quotes + Codex T-450, T-416, T-468, T-459 (gate test updated for chimeSuppressionReason), T-522. Next hotfix in the gate: T-532, T-538, T-542, Codex T-533/T-534/T-535.
- **a68a0bb deployed 09:52 IST 9 Oct** (hotfix: T-512 R from average entry, T-513 one risk-at-stop, T-515 desk AI refusal, D-35 ban list fails closed, T-519). Develop commits stay open; the lead ships.
- **12348f9 deployed 09:08 IST 9 Oct** (hotfix lane, full gate passed, all post-deploy checks passed). Codex may now
  commit its own tickets to develop (no main / no deploy during 08:15-15:45; the lead ships the evening release).
