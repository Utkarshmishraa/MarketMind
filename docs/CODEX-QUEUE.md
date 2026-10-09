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

## WEEKEND RELAXATION (user 10 Oct ~00:00, until Sunday 11 Oct's deep check): do NOT run the full precheck.sh before each push.
Run only the targeted tests for what you changed (e.g. `npx vitest run tests/<your file>` and the one Playwright spec you touched)
plus your new test that fails on the old code, then push to develop. Claude batches one release gate for everyone. Sunday: full
checks for all. Safety rules and commit-by-path stay.

## LANES (user 9 Oct ~22:00): Codex owns ALL Next.js UI (mia/athena/app/client: every page, shell, components) + AIAD web (aiad/apps/web)
+ the UI test suites and visual baselines; every batch passes precheck.sh and Claude reviews it before release. Claude owns the services
(Orchestrator, Athena API, Tracker, signal engine, insight_data, security, data correctness), the release gate/deploys, and the
desk v2 (:8001) until the rebuild (T-611/T-612) and the desk login (T-367) are done; then desk UI tickets move to Codex.

## MANDATORY (user 9 Oct): every UI change ships a Playwright e2e on mocked data (fails on the old code); layout changes add/update a
visual baseline (fixture data, reason stated); defects close only with the root cause in the row + a regression test the gate runs.
See CLAUDE.md 'UI testing and root-cause closure'. Also: verify in a REAL browser (click, wait for refreshes); a bug that
comes back is tagged RECURRING and investigated (shared state / data flow / which commit re-introduced it) before any fix;
every UI row has a FUNCTIONAL and a UX acceptance line.

## Now (in this order) — updated 10 Oct 00:30 IST (PC crashed at 22:06 and rebooted; everything came back)
Reviewed and accepted for release: T-624, T-625, T-626, T-627, T-599, T-601. Good work.
Rule added: do not load big local AI models or run GPU-heavy jobs (a 27B test may have caused the crash).
1. **T-621** clipped/overlapping money values (Personal trades summary band, Dashboard at 1280), shared cause (G3 fixed-height
   cards). ~2 h
2. **T-632** sweep every client route for hidden/absolutely placed elements escaping their scroll boxes (G2; the T-607 pattern),
   fix the shared cause once, add a route-wide Playwright check. ~2 h
3. **T-628** Market insight: one Kite status chip (today 'KITE_CLOSED' and 'KITE ACTIVE' side by side). ~1 h
4. **T-629** one screen per page for /session, /settings, /ux-designs, /system, /development, /news (one page per commit). ~4 h
5. **T-630** shell version tag shows the release version, not 'development'. ~45 min
6. **T-631** Personal trades range chip uses the app's unambiguous date format. ~30 min
7. **T-639** Personal trades shows the underlying spot (T-544 data is in the payload now). ~1 h
8. **T-641** Live chart: compact one-row toolbar + status strip so the chart gains height on laptop screens. ~1 h
9. **T-640** Market insight drawers and Reference sections without sideways scroll. ~2 h
10. **T-635** Dashboard v2 refresh: indices 5 s / heatmap 15 s in session, 60 s closed. ~1 h
11. **T-636** post-close 'closed · last 15:30' muted instead of amber STALE on Next.js pages. ~1 h
12. **T-637** Personal trades closed list polls every 30 s in session. ~45 min
13. **T-638** Personal trades key cards 3x2, glossary only with Learn on, '9 Sep' dates. ~45 min
14. **T-649** global alert banner text shown twice (one visible copy). ~30 min
15. **T-650** /orchestrator frame: hide the in-frame About bar, frame fills the height (Next.js side only). ~1 h
16. **T-648** accessibility pass: axe-core in Playwright per route + keyboard walkthrough; fix at the shared component. ~3 h
17. **T-651** AIAD web: one screen per tab, visual baselines for Overview and Chat. ~2 h
Done since 23:12 (reviewed): T-632, T-628, T-629 (Session, Settings, UX designs, System, News). Finish /development if still open.
Spec for every item: the board row (FUNCTIONAL + UX lines) and docs/reviews/2026-10/ui-quality/00-baseline.md. Rules: mocked
Playwright per UI change that fails on the old code, precheck.sh client before every push, LF only, one ticket per commit, commit
by path, board row IN REVIEW + SHA + board_summary, develop only. NOT yours: desk (:8001) files, services, gate scripts, T-367.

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
