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

## Now (in this order) — updated 9 Oct 19:20 IST. Market closed; Claude ships to main after each full gate.
Done and reviewed tonight: T-556 T-559 T-562 T-569 T-571..T-584 T-593 T-594 T-595 T-516 T-517 T-504p1 (Claude fixed some gate
breaks in your tests/CSS: read commits 8e85049, 95f3aad, 9c7075a, c6cbae8 to see why).
**Before every push, run BOTH (elevated WSL works, as you found):**
- client: `wsl.exe -d Ubuntu-22.04 -u root -- bash -c "W=/tmp/cx; rm -rf $W; mkdir -p $W; cd /mnt/c/DONOTDELETE/MarketMind && git archive HEAD | tar -x -C $W; NM=/opt/marketmind/mia/athena/app/client/node_modules; C=$W/mia/athena/app/client; mkdir -p $C/node_modules; for e in $NM/* $NM/.bin; do [ -e $C/node_modules/\$(basename $e) ] || ln -sn $e $C/node_modules/\$(basename $e); done; cd $C && ./node_modules/.bin/vitest run && ./node_modules/.bin/next build"`
  (never `ln -s` into an existing node_modules: it writes inside the live install)
- python: the pytest command above for every suite you touched, plus `python -m pytest -q tests/ops` when you touch deploy/scripts.
Rules unchanged (one ticket per commit, test fails on the old code, commit by path, board row + board_summary, develop only).
1. **T-553** you ARE allowed these two files: `mia/orchestrator/dashboard/desk-review.js` (+ node test) and
   `mia/orchestrator/risk_budget_router.py` (+ pytest). Spec in the row. ~1 h
2. **T-598** stock-option E-4 rule (T-597 landed: use `mia/market_schedule.py trading_sessions_to_expiry`): no new stock-option
   ideas at < 5 trading sessions to expiry; align `exit_days_before_expiry` (ideas.yaml) with E-4; a carry notice; cite NSE
   Clearing circular 109/2018 (try the NSE archive URL; else say so) in a code comment + the row. Files: `mia/orchestrator/ideas/staged.py`
   (stock contract chooser only), `ideas.yaml`, `settings_registry.yaml`, tests. ~2 h
3. **T-449** docs: RULES-VERIFICATION.md R-14 no longer OUTDATED (verify + cite), remove 'source R-8' in
   `docs/designs/T-400-risk-and-sizing-tickets.md:206` per the row. ~30 min
4. **T-459** write the missing test `mia/tests/test_t426_no_dead_demo.js` the row names (or correct the row to the real test) so
   the acceptance can be checked. ~30 min
5. **T-441** batch state hardening: `recovery_sessions: 20` + a log per job per session as the acceptance says (files per the row;
   batch scheduler, not ideas/*). ~2 h
6. **T-447** AIAD timers (`aiad/` deploy units only) per the row. ~1 h
7. **T-367** security part: local API token for mutating Orchestrator/Athena routes per the row (design note first in the row,
   then code; Claude reviews before deploy). ~3 h
NOT yours: desk layout files (T-603 agent), `mia/orchestrator/ideas/router.py|service.py`, `replay_lab/*` (T-557), held T-370 files.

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
