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

## Now (in this order) — updated 9 Oct 17:35 IST (about 5 hours). Market closed; Claude ships to main after each full gate.
Done and pushed by Codex (16:10-16:33): T-556, T-559, T-562, T-569, T-571..T-583. The full release gate on main runs every
Python suite on them (your environment has no WSL venv; say so in the row as you did).
**Python tests DO run here** (QA sweep 9 Oct: both venvs exist and have pytest). Use exactly:
`wsl.exe -d Ubuntu-22.04 -u root -- bash -c "cd /mnt/c/DONOTDELETE/MarketMind/mia && /opt/mia/.venv/bin/python -m pytest -q -p no:cacheprovider <path>"`
(from a sandboxed Windows account WSL may not be reachable; then say so, but try this first). Re-run your T-556, T-559, T-569,
T-572..T-575, T-578, T-580 tests this way and note the result in each row.
Rules unchanged: one ticket per commit, a test that fails on the old code, `git commit -m "..." -- <paths>`, board row IN REVIEW
+ SHA + `python scripts/board_summary.py` in the same commit, push develop only, live app read-only.
1. **T-584** live feel on the Next.js pages, one page per commit: Market insight v2, then Personal trades v2. Spec:
   `docs/reviews/2026-10/postsession-2026-10-09/C-ui-dynamism.md` items A-C (tick flash once per change, max 1/s per cell,
   day-direction colour stable; age counters, 'closed · 15:30' after the close; skeletons at final size). ~2 h
2. **T-593** (note: Claude changed `components/DevelopmentBoard.module.css` for T-600 at ebe6974; pull and re-read it first, keep the new `@media(min-width:1200px)` block) font floor: Portfolio (one 11 px leaf) and the Development page (183 leaves at 11.67 px) up to the 12 px floor;
   re-run the T-511 harness and record. ~45 min
3. **T-594** retire the second Insight copy (mia-insight-reference.service :4174 + mia-insight-compare.timer) in the deploy
   units / install-suite / readiness lists / docs; grep for any :4174 consumer first. ~1 h
4. **T-584 part 3:** Dashboard v2 live feel ONLY after `git log -1 -- mia/athena/app/client/components/dashboard-v2` shows T-552
   landed (76b92ef) and nobody else is editing it (check `git status`). ~1 h
Then the BIG tickets (user 9 Oct 17:45: keep going until the deadline; about 10 more hours):
5. **T-595** one screen per page for Market insight v2, Portfolio, Personal trades v2 (one page per commit). Pattern to copy:
   Dashboard v2 (commit 76b92ef: full-height CSS grid under the shell header, panels stretch and scroll inside, visuals not
   prose) and its test `tests/e2e/t552-dashboard-single-screen.spec.ts` (all backend calls mocked, clock fixed). Per-page grid
   sketches and the text-to-visual list: `C-ui-dynamism.md`. Never invent data; keep honest UNAVAILABLE / DEMO labels; fonts
   >= the T-509 sizes. ~4-5 h
6. **T-516** AIAD grounding check (`aiad/` only): numbers with letters attached (24500CE, Rs900, 3R, 10k, 37pts) must be
   checked, the month rule must not hide '72 may', small integers for cheap options, more date forms. One test per case from
   the re-review E-02..E-05 (`docs/reviews/2026-10/rereview-2026-10-09/`). It changes which AI answers pass: list in the row
   which of the stored recent answers flip. ~2 h
7. **T-517** security: root-run timers (watchdog, preopen-check, session-bundle, disk-guard) must not execute scripts the
   service user `mia` can rewrite: root-owned copies (or chown root:root, not group-writable) of every script a root unit runs,
   `/usr/local/bin/marketmind` root-owned, ProtectSystem/ReadWritePaths on those units; in the deploy installer
   (scripts/install-suite.sh and the unit files) + an ops test that inspects the unit files and installer. Do NOT run anything on
   the live machine; Claude deploys. ~2 h
8. **T-553** T-539 follow-ups: desk review card net incl. the carried order's charges (`mia/orchestrator/dashboard/desk-review.js`,
   node test) and /risk-day passing the Tracker's reason instead of '(no fills)' (`mia/orchestrator/risk_budget_router.py` only;
   re-read before editing). ~1 h
9. **T-504 part 1** release tooling: CalVer version (e.g. 2026.10.09-1) tagged by scripts/promote-main.sh, version shown in the
   app header (Next.js shell + desk strip), a release note per version generated from the commit log since the previous tag.
   ~2 h
NOT yours: `mia/orchestrator/*` (T-564/T-566/T-591 agents), desk files, `mia/trade_tracker/*`, `mia/signal_engine/*`
(beyond T-556), `market_observability/sqlite_pool.py`, held T-370 files.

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
