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
- The user selected Tailscale Serve for private remote app access; the old Wi-Fi gateway and phone passcode flow are retired.
- Held files (do not edit, other agents are in them today):
  - T-370 dead-code work: `mia/orchestrator/config.py`, `mia/orchestrator/engine.py`, `mia/orchestrator/dashboard/dashboard.js`, `archive/`
  - T-526 rebuild: `mia/insight_data/*`, `mia/orchestrator/ideas/liquidity.py`, `mia/orchestrator/ideas/router.py`,
    `mia/orchestrator/tests/conftest.py`, `mia/orchestrator/tests/test_liquidity_quote.py`
  - Desk v2 (T-525/T-529, Claude): `mia/orchestrator/dashboard/desk-*.js|css`, `mia/orchestrator/desk_watch*.py`,
    `tests/e2e/desk-v2-*-ui.cjs` (cases in `desk-v2-cases.cjs`)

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

## FIRST for Codex — 06:50 10 Oct: precheck client on 2163af6 now runs everything (T-657 + T-659 fixed the false failures)
Run `bash scripts/precheck.sh client` in WSL; logs are kept in the printed /tmp/precheck-logs.* folder. Failing (all Codex lane):
- **T-658 (P0):** vitest orchestrator-page (2) + e2e t650-orchestrator-frame times out at locator.boundingBox.
- **T-660 (P0, DATA):** T-646 regression: personal-trades-v2-layout 'closed group toggles' shows 'Closed (10) net UNKNOWN' where the
  fixture expects 'net +₹29,305.00'; t646-pnl-contract cannot find '₹220.00' (square-off charges). Closed net must come from the contract
  (net_since_entry / net_today per its basis); UNKNOWN only when the contract says unknown. Fix code or fixture with the reason.
- **T-661:** global-alert-sound: getByRole('alert') resolves to 3 elements (T-649 announce-once); exactly one live alert region.
- **T-662:** t607-personal-trades-fit list only 60% in viewport at 1280x720; t630-shell-version shows 'unversioned' not the build SHA.
- **After T-658..T-662, the verify-sweep failures (Next.js, your lane):** T-510 + T-532 (Personal trades v2 trade file uses the
  screen), T-509 (font too small; T-583 re-measure), T-529 (live-data UI audit, Next.js pages). One commit per ticket, precheck client.
- **User decisions 10 Oct 07:50 for T-414 / UI rebuilds:** every rebuilt page ships behind an on/off switch like components/*-v2/switch.js
  (research lab, portfolio, news, secondary pages, AIAD need new switches; the old page stays until the user accepts). Browser title
  becomes 'MarketMind' (app/layout.jsx:6, D-25) — small ticket, do it with T-662.
- **Visual:** 6/6 baselines differ ~1% after T-646/T-649; update ONLY after the fixes above, with the reason per image, for lead review.

## (older) FIRST for Codex — 06:45 10 Oct (lead review of T-646/T-648/T-649/T-650/T-651)
- Thanks: T-646 vitest repair verified (the 9 earlier failures pass). Release is blocked by ONE new regression:
1. **T-658 (P0)** — T-650 (2e80d87) fails 2 tests in `tests/orchestrator-page.test.jsx` (screen-reader title; the open-desk link
   href=http://127.0.0.1:8001 removed with the About bar). See the board row. Test: `npx vitest run` (full, 1308).
2. **New rule, weekend included:** before every push run the FULL client vitest (`npx vitest run`, ~1 min). Targeted checks
   are not enough; the gate runs vitest as a blocking suite. Precheck builds now work as a normal user (T-657).
3. Then the 2 advisory client e2e failures from the ea51472 gate (one toBeInViewport, one toHaveText). Note: until the next
   deploy installs @axe-core/playwright, run e2e locally with your own `npm ci` in the client folder; the gate's linked
   node_modules lacks it (T-659, lead).
4. Next UI tickets in order: T-452 (layout-shift + phone-width check), T-414 (UX review code tickets; take the first two
   listed in the row, one commit each), T-479 (duplicate phone-access icons).

## RELEASE DONE
- **ea51472 deployed 01:14 IST 10 Oct** (full gate, parallel T-642, 6m44s; all post-deploy checks passed). Ships: T-567, T-620, T-586 (server),
  T-643 (OFF), T-645, T-652 desk BUY PE labels, T-653/T-654 deploy fixes, T-656, and Codex T-628/T-629/T-630/T-631/T-632/T-639/T-641 and earlier.
  Gate note: 2 client e2e tests fail (advisory until Mon 00:00, one toBeInViewport, one toHaveText); the lead is identifying them and will
  ticket them for Codex FIRST. release-gate.sh is now the parallel gate (~7 min). Push from Windows git, never WSL git.
- **FIRST for Codex (01:20 10 Oct):** (1) T-646 (6a5b0bd/a053606) breaks 9 vitest tests on HEAD: personal-blotter (2: '−₹2,187.25',
  '+₹1,300.00'), t552-dashboard-one-screen (2: 'Realised net −₹331.96'), personal-analytics (2: 'Net today −₹611.76', '₹107.11'),
  charges-in-r (3: null instead of 600 / 'R unknown (1R not read)' / 'R: PC only'). Decide per test: fixture still in the old P&L
  shape (update the fixture to TRACKER_PNL_CONTRACT_V1) or a real regression (fix the code). No weakened assertions. T-646 stays out of
  main until `bash scripts/precheck.sh client` passes. (2) On ea51472 the gate's client e2e has 2 failing tests (one
  `toBeInViewport`, one `toHaveText`): run `bash scripts/precheck.sh client`, name them in a new board row with the root cause, fix.
- **a3a54c3 to main 16:0x IST 9 Oct** (full gate passed; deploy after the freeze): T-539 carried-leg day P&L + loss budget on today's basis, T-540, T-541, T-524. Next push: keep-alive T-507/T-549, T-555, Codex T-536/T-537/T-550.
- **9d448d9 deployed 13:45 IST 9 Oct** (hotfix lane, guard OK, 0 loop stalls): T-546 desk 3 columns, T-530 stall fix + watchdog, T-531, T-532+T-541, T-545, T-538, T-542, T-544, Codex T-533/T-534/T-535 (b3771f2 deployed 13:21 was auto-rolled back by the guard during a T-530 stall).
- **41af2e2 deployed 12:40 IST 9 Oct** (hotfix lane, full gate, guard OK: 0 quote failures): T-526 load-safe stock option quotes + Codex T-450, T-416, T-468, T-459 (gate test updated for chimeSuppressionReason), T-522. Next hotfix in the gate: T-532, T-538, T-542, Codex T-533/T-534/T-535.
- **a68a0bb deployed 09:52 IST 9 Oct** (hotfix: T-512 R from average entry, T-513 one risk-at-stop, T-515 desk AI refusal, D-35 ban list fails closed, T-519). Develop commits stay open; the lead ships.
- **12348f9 deployed 09:08 IST 9 Oct** (hotfix lane, full gate passed, all post-deploy checks passed). Codex may now
  commit its own tickets to develop (no main / no deploy during 08:15-15:45; the lead ships the evening release).
