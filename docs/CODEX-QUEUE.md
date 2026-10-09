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

## LANES (user 9 Oct ~22:00): Codex owns ALL Next.js UI (mia/athena/app/client: every page, shell, components) + AIAD web (aiad/apps/web)
+ the UI test suites and visual baselines; every batch passes precheck.sh and Claude reviews it before release. Claude owns the services
(Orchestrator, Athena API, Tracker, signal engine, insight_data, security, data correctness), the release gate/deploys, and the
desk v2 (:8001) until the rebuild (T-611/T-612) and the desk login (T-367) are done; then desk UI tickets move to Codex.

## MANDATORY (user 9 Oct): every UI change ships a Playwright e2e on mocked data (fails on the old code); layout changes add/update a
visual baseline (fixture data, reason stated); defects close only with the root cause in the row + a regression test the gate runs.
See CLAUDE.md 'UI testing and root-cause closure'. Also: verify in a REAL browser (click, wait for refreshes); a bug that
comes back is tagged RECURRING and investigated (shared state / data flow / which commit re-introduced it) before any fix;
every UI row has a FUNCTIONAL and a UX acceptance line.

## Now (in this order) — updated 9 Oct 21:10 IST
Reviewed: T-614 (Claude fixed 4 aiad tests that still read the deleted TradeDesk.tsx: d790331 — run the aiad suite next time),
T-615, T-617. T-367 was BLOCKED by the independent security review and REVERTED (e03a3c3): read docs/reviews/2026-10/t367-security-review.md;
the user chose a DESK LOGIN (passcode like T-231) for desk writes; Claude owns the rework (desk + auth), not Codex. Your uncommitted T-367 edits in app_factory.py and the two unit templates
are still in the working tree: do not commit them.
Your unpushed commits (c3479a7, f0ba8d3, 19d3592, 251aff2) are fine to push AFTER item 1 makes precheck pass.
1. **T-624** (your sweep found it): the two visible "0" labels on the Athena home page render at 11.25 px; raise them to the
   12 px floor at the source (find the component + CSS), no other size changes; your T-617 sweep is the regression test.
   Then `precheck.sh client` -> PASSED -> push everything. ~30 min
2. **T-625** Portfolio whitespace (quarantined): fix the root cause so the Portfolio single-screen spec passes without
   quarantine; FUNCTIONAL + UX acceptance lines in the row. ~1.5 h
3. **T-627 + T-626** repair or retire the 12 client e2e tests T-618 quarantined with test.fixme (root cause in each spec;
   T-627 row), including the three dashboard specs that still target the OLD dashboard: point them at v2 or remove duplicates of t552;
   a v2 layout break must fail a spec. ~1 h
4. **T-621** clipped/overlapping money values (Personal trades summary band, Dashboard at 1280): reproduce with Playwright at
   1280/1366/1536/1673 on fixture data, fix the shared cause (fixed-height cards, group G3 in
   docs/reviews/2026-10/ui-quality/00-baseline.md), regression spec. ~2 h
5. **T-599** then **T-601** if not done yet (chain recorder 2nd expiry; backtest weekly-contract bug).
Rules (mandatory, CLAUDE.md): real-browser verification; RECURRING tag + root-cause investigation for anything that came back;
FUNCTIONAL + UX acceptance lines; Playwright spec per UI change; precheck before push; LF only; commit by path.
NOT yours: desk files (T-611/T-612/T-619 in progress), scripts/release-gate.sh + scripts/precheck.sh + playwright.config.ts
(T-618 in progress), `mia/orchestrator/*`, held T-370 files.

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
