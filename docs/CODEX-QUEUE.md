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

## MANDATORY (user 9 Oct): every UI change ships a Playwright e2e on mocked data (fails on the old code); layout changes add/update a
visual baseline (fixture data, reason stated); defects close only with the root cause in the row + a regression test the gate runs.
See CLAUDE.md 'UI testing and root-cause closure'. Also: verify in a REAL browser (click, wait for refreshes); a bug that
comes back is tagged RECURRING and investigated (shared state / data flow / which commit re-introduced it) before any fix;
every UI row has a FUNCTIONAL and a UX acceptance line.

## Now (in this order) — updated 9 Oct 19:40 IST. Market closed; Claude ships to main after each full gate.
Reviewed tonight: T-598 T-441 T-447 T-449 T-553 T-459 (all IN REVIEW). T-367 in progress (yours, continue after the items below).
Before every push: commit, then `wsl.exe -d Ubuntu-22.04 -u root -- bash /mnt/c/DONOTDELETE/MarketMind/scripts/precheck.sh <client|python|ops|all>`;
push only on "PRECHECK PASSED". LF line endings only. One ticket per commit, a test that fails on the old code, commit by path,
board row IN REVIEW + SHA + `python scripts/board_summary.py`, develop only.
1. **T-614** remove the AIAD 'Trade desk' tab (user decided): `aiad/apps/web` page/nav entry + its now-unused component
   (`components/TradeDesk.tsx`) and tests; KEEP the AIAD API routes the MIA desk AI calls (grep the MIA side: mia/orchestrator
   aiad_text.py / desk-ai.js for the endpoints it uses). Checks: aiad-web typecheck + aiad tests (`precheck.sh all` covers the
   release gate's aiad run? if not: `cd aiad && /opt/aiad/.venv/bin/python -m pytest -q` in WSL, and the web typecheck as the gate does). ~1 h
2. **T-615** Portfolio single-screen e2e (`tests/e2e/t595-portfolio-single-screen.spec.ts`) cannot find the holdings chart since the
   one-row header (T-607, 854dcb8): run it on 854dcb8~1 first (does it pass there?), then fix the page or the test. ~1 h
3. **T-599** chain recorder also stores the SECOND nearest expiry per index (`mia/insight_data/` recorder; snapshots.db rows for the
   2 nearest expiries) + test. ~1.5 h
4. **T-601** backtest engine bug: `mia/replay_lab/backtest/engine.py` `modelled_contracts` gives every weekly in a month the same
   name and looks contracts up by name (later weeklies priced on the nearer one). Give each weekly its own modelled identity priced
   on its own expiry + a test with two weeklies in one month. Do not re-run the long backtests; say in the row a re-run is needed. ~2 h
5. **T-617** (UI quality mission T-616, read `docs/missions/2026-10-ui-quality-mission.md` first): route-coverage Playwright
   suite on mocked data for every Athena client route + the AIAD web routes (spec in the row). Failures you find become NEW board
   rows with repro + severity; do not fix them silently inside T-617. ~4 h
6. **T-367** continue (local API token for mutating routes; design note first; Claude reviews before deploy).
NOT yours (other agents now): desk files (T-611/T-612/T-613), `mia/orchestrator/ideas/*`, components/personal-v2, market-insight,
chart-v2, shell-v2/AppShell (T-607 just landed), held T-370 files.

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
