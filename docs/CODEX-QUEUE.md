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

## Now (in this order) — updated 9 Oct 16:10 IST (market closed; Claude ships to main after each gate)
Reviewed and accepted: T-536, T-537, T-550, T-429/T-430/T-485 evidence. T-547 moved to Claude (dashboard rebuild owns those files).
Commit rule: `git commit -m "..." -- <paths>` (new files: `git add -N` first); never leave files staged.
1. **T-556 P0 (before the Monday 12 Oct open): signal engine stale previous close.** `mia/signal_engine/service.py` ~line 646:
   the first tick's `prev_close` wins (`rt.pdc_from_tick`), but on 9 Oct the first ticks came at 08:46 IST, before Kite rolled
   the close, so 203/215 symbols got 7 Oct's close (NIFTY 22,603 instead of 22,232). Fix: only accept `t.prev_close` from a tick
   whose exchange/recv time is at or after 09:15 IST (keep the stored session close `rt.scan.levels['close']` before that);
   when `check_pdc` reports a mismatch, log it at WARNING (it is INFO today) with stored vs tick values. Tests in
   `mia/signal_engine/tests/`: a 08:46 tick with a different close leaves the stored close; a 09:15+ tick within the warn
   limit is accepted; a mismatch logs WARNING. Must fail on the old code. Run `signal_engine/tests` in the WSL venv
   (`cd /mnt/c/DONOTDELETE/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m pytest -q -p no:cacheprovider signal_engine/tests`).
   Evidence: `docs/reviews/2026-10/postsession-2026-10-09/A-signals-and-ideas.md` (finding 1).
2. **T-559 approaching alert for indices:** `mia/orchestrator/ideas/staged.py` `find_approaching` (~line 339) needs bar volume;
   index bars have none, so NIFTY (within 0.25 ATR of its trigger for 64 min on 9 Oct) never got APPROACHING. For index
   symbols (NIFTY, BANKNIFTY, FINNIFTY, SENSEX, MIDCPNIFTY) skip the volume condition; stocks unchanged. Tests in
   `mia/orchestrator/tests/` (find the existing approaching tests: grep find_approaching). Orchestrator tests in the WSL venv.
3. **T-562 docs:** correct `docs/reviews/2026-10/t538-fno-diagnosis.md` per review A (session high 22,580.75 at 14:18;
   previous-day low 22,179.90; the index plan's bearish level is the opening-range low), with a dated correction note.
Not yours: desk files, `components/dashboard-v2/*` (T-552/T-547), `mia/trade_tracker/*`, `ideas/router.py`, held T-370 files.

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
