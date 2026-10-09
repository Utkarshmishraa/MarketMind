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

## Now (in this order) — updated 9 Oct 16:20 IST: about 6 hours of work. Market closed; Claude ships to main after each gate.
Rules: one ticket per commit; test that fails on the old code; `git commit -m "..." -- <paths>` (new files `git add -N` first),
never leave files staged; board row IN REVIEW + SHA + `python scripts/board_summary.py` in the same commit; push develop only.
Details for T-571..T-583 are in `docs/reviews/2026-10/postsession-2026-10-09/D-status.md` (the # number in each board row).
Python tests run in the WSL venv: `cd /mnt/c/DONOTDELETE/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider <path>`.
If a runner cannot start, say so in the row (Claude runs the full gate).

P0 first (signal quality for Monday):
1. **T-556** stale previous close in `mia/signal_engine/service.py` (spec in its board row and the 16:10 notes below). ~45 min
2. **T-559** approaching alert for indices in `mia/orchestrator/ideas/staged.py` `find_approaching`. ~30 min
3. **T-562** doc corrections in `docs/reviews/2026-10/t538-fno-diagnosis.md`. ~15 min
Then, in order:
4. **T-569** context cards: cache Insight answers, serve the last good value with its age instead of 'unavailable' (find the
   market-context / nifty-context / premarket-plan routers in mia/orchestrator; re-read files before editing, other agents are in
   mia/orchestrator/ideas/*). ~45 min
5. **T-571** watchdog battery settings (`scripts/Install-WslWatchdog.ps1`). ~20 min
6. **T-572** pre-market plan VIX null (`vix_block`). ~30 min
7. **T-573** epoch-0 Kite timestamps (`kite_time` + IV guard). ~30 min
8. **T-574** WATCHLIST event price 0.0 -> null. ~20 min
9. **T-575** `nice_premium` rounding away from entry. ~30 min
10. **T-576** ideas.yaml:47 comment. ~5 min
11. **T-577** desk AI timeout alignment (`mia/orchestrator/dashboard/desk-ai.js` + its route). ~30 min
12. **T-578** past-date debrief reads that date. ~30 min
13. **T-579** watchdog token never on the curl command line (`scripts/watchdog.sh`). ~20 min
14. **T-580** one journald drop-in. ~15 min
15. **T-581** promote writes `/opt/marketmind/.deployed`. ~30 min
16. **T-582** CLAUDE.md / docs/PROCESS.md match dev-gate.sh. ~15 min
17. **T-583** read-only font-floor re-measure with the T-511 harness. ~30 min
18. **T-584** live feel on the Next.js pages, one page per commit: Market insight v2 first, then Personal trades v2
    (`components/market-insight/v2/*`, then `components/personal-v2/*` once T-532 follow-ups are done; NOT dashboard-v2 until
    T-552 lands): tick flash on the changed number only (max once a second per cell), age counters ('closed · 15:30' after the
    close), skeletons at final size instead of 'Loading…'. Spec: `docs/reviews/2026-10/postsession-2026-10-09/C-ui-dynamism.md`
    items A-C. ~1.5 h
NOT yours (other agents are editing): `mia/orchestrator/ideas/service.py|store.py|monitor.py|router.py|lifecycle.py`,
`mia/orchestrator/loop_watchdog.py`, `components/dashboard-v2/*`, `components/personal-v2/*`, desk layout files
(desk-v2.js, desk-model.js, desk-watch.*), `mia/trade_tracker/*`, held T-370 files (config.py, engine.py, dashboard.js).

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
- **a3a54c3 to main 16:0x IST 9 Oct** (full gate passed; deploy after the freeze): T-539 carried-leg day P&L + loss budget on today's basis, T-540, T-541, T-524. Next push: keep-alive T-507/T-549, T-555, Codex T-536/T-537/T-550.
- **9d448d9 deployed 13:45 IST 9 Oct** (hotfix lane, guard OK, 0 loop stalls): T-546 desk 3 columns, T-530 stall fix + watchdog, T-531, T-532+T-541, T-545, T-538, T-542, T-544, Codex T-533/T-534/T-535 (b3771f2 deployed 13:21 was auto-rolled back by the guard during a T-530 stall).
- **41af2e2 deployed 12:40 IST 9 Oct** (hotfix lane, full gate, guard OK: 0 quote failures): T-526 load-safe stock option quotes + Codex T-450, T-416, T-468, T-459 (gate test updated for chimeSuppressionReason), T-522. Next hotfix in the gate: T-532, T-538, T-542, Codex T-533/T-534/T-535.
- **a68a0bb deployed 09:52 IST 9 Oct** (hotfix: T-512 R from average entry, T-513 one risk-at-stop, T-515 desk AI refusal, D-35 ban list fails closed, T-519). Develop commits stay open; the lead ships.
- **12348f9 deployed 09:08 IST 9 Oct** (hotfix lane, full gate passed, all post-deploy checks passed). Codex may now
  commit its own tickets to develop (no main / no deploy during 08:15-15:45; the lead ships the evening release).
