# Mission: UI/UX audit, root-cause fixes and regression safety for MarketMind (T-616)

Tailored from the user's generic brief (9 Oct 2026). Owners: Claude (lead, integration, heavy work) and Codex (small, well-specified
tickets via `docs/CODEX-QUEUE.md`). Board: `docs/BOARD.md` (our "Jira"). Rules in `CLAUDE.md` always win over this file.

## 1. What we are fixing
Repeated UI defects on the live laptop, fixes that came back, inconsistent pages, not enough regression coverage. Success = defects
that stay fixed, proven by automated tests that run in the release gate. It is NOT the number of tickets moved.

## 2. Our actual system (do not assume a generic stack)
| Surface | Tech | URL | Owner of fixes |
|---|---|---|---|
| Athena client (Dashboard, Personal trades, Market insight, Live chart, News, Portfolio, Session, Settings, System, Batches, Development, UX designs, Insight original, Chat, Audit, Backtesting, Ledger maintenance, Login/Kite callback, Orchestrator frame) | Next.js 14 (React), CSS modules + `app/globals.css` tokens, dark default + `data-theme='light'` | http://localhost:3000 | Claude (layout/logic), Codex (small CSS/text fixes) |
| Desk v2 (the trading desk) | Plain JS served by the Orchestrator (`mia/orchestrator/dashboard/desk-*.js|css`), no React | http://localhost:8001 | Claude only (one owner, many shared files) |
| AIAD web (Overview, Chat, History, Knowledge, Market, Registry, Repository, Requests, Storage, Admission) | Next.js + TypeScript | http://localhost:3100 | Codex (typecheck must pass) |
Back ends the UI reads: Orchestrator :8001, Athena :8000, Tracker :8002, Insight data :8004, signal engine :8005, AIAD API :8766.

## 3. What already exists (reuse; do NOT redo)
- Audits: `docs/reviews/2026-10/t529-live-ui-audit.md` (routes x 1366/1920), `postsession-2026-10-09/C-ui-dynamism.md` (live feel,
  one screen per page), `rereview-2026-10-09/` (T-511 areas), `t583-font-floor-2026-10-09.md` (font floor matrix).
- Tests: client vitest (84 files, ~1,290 tests), `mia/tests/*.js` node tests (~250, desk), browser suites `tests/e2e/*-ui.cjs` (desk)
  and `mia/athena/app/client/tests/e2e/*.spec.ts` (mocked single-screen specs: t552, t595, t607, t608, t610), the release gate
  (`scripts/release-gate.sh`) and the agent pre-check (`scripts/precheck.sh client|python|ops|all`).
- Design approval: the in-app UX designs page (`/ux-designs`) and `docs/designs/` screenshots. There is no Figma. Where no approved
  design exists, a proposal is a proposal: it goes to the user (decisions as multiple choice), it is never treated as approved.

## 4. Scope adjustments vs the generic brief
- **Removed / not applicable:** Jira (use BOARD.md), Figma, generic auth flows (we have Kite session states: logged in / expired /
  unreadable, and LAN read-only mode), order placement (never: no order execution, CLAUDE.md), notifications to external services
  (Telegram stays OFF).
- **WebSocket:** the browser does not hold a WebSocket. The desk and pages POLL; the Kite WebSocket lives server-side (signal engine,
  Tracker). Push to the desk is ticket T-586 (SSE on `/api/orchestrator/events`). Audit polling cost and stale-state handling instead.
- **React-specific checks** (re-renders, effect deps, stale closures) apply to the Next.js apps only; the desk is plain JS (check full
  re-renders, timers, listener cleanup, DOM size: T-585 hidden old dashboard has 11k nodes).
- **Visual regression:** Playwright screenshots on MOCKED/fixture data with a fixed clock (the t552 pattern). Never commit screenshots
  with live personal P&L (gitignore those folders). Baselines are proposals until the user accepts them.
- **Testing never touches the live machine's state:** read-only GETs on the live services at most; fixes run on a clean copy
  (`precheck.sh`) or the gate's throwaway Orchestrator. No restarts in the 08:15-15:45 freeze (hotfix lane excepted).
- **Trading-truth rules apply to the UI:** demo/replay/simulated data always labelled; UNAVAILABLE never shown as PASS; premium vs
  underlying always labelled; market facts from primary sources (D-004); AI answers labelled with their provider and grounded.

## 5. Trader questions every page is judged against (NIFTY / stock CE-PE intraday)
Market condition and bias; key levels; which ideas are active / pending / rejected / lapsed and why; evidence behind each idea;
entry, stop, targets, invalidation in the right unit; age and trust of every number; which positions need attention; service and
feed health. Plus the user's standing UI rules: one screen per page, visuals over prose, no wasted space, no horizontal scroll,
fonts >= 12 px, nothing important behind nested scrollers.

## 6. Phases
1. **Baseline (Claude):** run every suite on HEAD (`precheck.sh all` + desk e2e), record failures; capture route screenshots at
   1280x720, 1366x768, 1536x730 (125 % laptop), 1673x908 (live machine), 1920x1080 on fixture data; console errors and failed requests
   per route. Output: `docs/reviews/2026-10/ui-quality/00-baseline.md`.
2. **Inventory + coverage matrix (Claude + Codex):** every route, tab, modal, drawer, table, chart, form x which test covers it
   (vitest / node / e2e / none). Output: `01-inventory.md`. Codex fills the AIAD and small-page rows.
3. **Issue register, grouped by root cause:** each issue becomes a BOARD.md row (ID, route, severity P0-P3, repro, expected vs actual,
   root cause, owner, fix, related components, regression test, evidence, status). P0 = wrong trading information / misleading
   status / blocked workflow; P1 = broken primary workflow or recurring defect; P2 = inconsistency / responsive; P3 = cosmetic.
4. **Root-cause fixes in small batches** with a test that fails on the old code; no sleeps, no silent catches, no weakened assertions,
   no snapshot updates to hide a diff. Shared causes (shell, tokens, polling hooks, table component) are fixed once.
5. **Independent verification:** a reviewer agent that did not write the fix re-runs the repro and the regression test; the verify
   sweep (as on 9 Oct) proposes DONE; DONE still needs the user's acceptance on the live machine (R-086).
6. **Release readiness:** full release gate, deploy, post-deploy checks; report with verified / implemented-unverified / deferred /
   risks / unexecuted tests and objective counts.

## 7. Roles (kept small; no agents for show)
| Role | Who |
|---|---|
| Lead, integration, desk, shell, root-cause fixes, release | Claude |
| Trading UX specialist + information architecture | Claude expert agent (T-612 desk review is the first piece) |
| Performance (polling, payloads, re-renders, DOM size) | Claude agent (builds on T-566 / T-570 / T-585) |
| QA automation: route-coverage Playwright suite on mocks, console/network capture, visual baselines | Codex (spec + pattern from Claude) |
| Accessibility + responsive (keyboard, focus, contrast, 1280-1920 widths) | Codex for fixes, Claude agent for the audit |
| Independent reviewer | A fresh Claude agent per batch (never the author) |

## 7b. Three working rules (user, 9 Oct 2026 ~20:00)
1. **Actual browser interaction is required.** A reviewer or verifier must load the page in a real browser (Playwright or the
   in-app browser) at the user's sizes, click the buttons, use the keys, wait through a few refreshes and watch for flicker,
   missing data and broken charts. "The code looks correct" is never verification.
2. **Recurring bugs are their own category.** A defect that reappears is tagged `RECURRING` in its BOARD row (with the earlier
   ticket IDs). Before any fix, an investigation covers shared state, component architecture, data flow (API shape changes,
   payload diets like T-566), and deployment history (which commit re-introduced it; e.g. T-595 brought back an 11 px font that
   T-593 had fixed). The fix targets that cause; another local patch is rejected in review.
3. **UX verification is separate from functional verification.** Every UI ticket's acceptance has two lines: FUNCTIONAL
   (it works, the data is right) and UX (an intraday trader can find the meaningful signal within seconds, and can tell fresh
   from stale / live from delayed / real from simulated). A trading-UX reviewer signs the UX line; both must pass.

## 8. Definition of done (ours)
A defect closes only when: repro understood; root cause written in the row; regression test in a suite the release gate runs; browser
behaviour verified by someone other than the author; related flows re-tested; evidence + changed files in the row; and the user
accepted it on the live machine. Unknown cause = stays open, says so.

## 9. Deliverables
`docs/reviews/2026-10/ui-quality/`: 00-baseline, 01-inventory (route + coverage matrix), 02-issue-register (summary of the BOARD rows),
03-root-causes (recurring-defect analysis: why fixes came back), 04-test-suite (how to run), 05-visual-baselines, 06-trader-usability,
07-performance, 08-release-readiness (counts: discovered / fixed-verified / implemented-unverified / reopened / deferred).
