# Client end-to-end and visual regression tests (T-618)

Every `*.spec.ts` here runs in the release gate (`scripts/release-gate.sh`, step "client e2e" and "visual
regression") and in `scripts/precheck.sh client`, through `scripts/client-e2e.sh`: the MIA production build is served
on a free port with dead backend ports and stopped on exit; `PLAYWRIGHT_BASE_URL` points the specs at that build.
(T-1225: the separate AIAD web app is retired; every AI screen is a MIA page under /ai.)

- **Test app URLs.** MIA specs use relative `page.goto('/dashboard')` paths; `playwright.config.ts` reads
  `PLAYWRIGHT_BASE_URL` (default `http://127.0.0.1:3000`, a dev server it starts). `support/env.ts` exports it.
- **No live data.** Import `test` from `./support/test`: it answers every unmocked backend request with a 503, so a
  spec cannot read live market data or live personal P&L. Mock what the page needs with `page.route`, and fix the clock
  with `page.clock.setFixedTime`.
- **Run it (WSL):** `bash scripts/precheck.sh client` runs exactly the gate's step on a clean copy of HEAD. Against a
  server you already run: `PLAYWRIGHT_BASE_URL=http://127.0.0.1:3105 npx playwright test t552`. Without
  `PLAYWRIGHT_BASE_URL`, Playwright starts (or reuses) the dev server on :3000.
- **Live audits** (`all-pages-verification.spec.ts`) call real backends and run only with
  `playwright.verification.config.ts` against an already running build; the gate ignores them.
- **Quarantine.** A test that fails on a known, ticketed defect is marked `test.fixme(..., 'T-618 quarantine ...
  repair ticket T-nnn')` with its root cause in a comment. The gate counts it as skipped and prints the count; it is
  never deleted, retried or weakened to go green. Removing the `fixme` is part of the repair ticket.

## Visual baselines

`t617-route-coverage.spec.ts` sweeps every MIA route (including /ai and /ai/news) at 1366x768 and 1673x908. It blocks service workers, fixes the clock, mocks backend responses, checks browser
errors, failed requests, HTTP errors, horizontal overflow and visible text below 12 px, and writes fixture screenshots
under the gitignored `test-results/t617/` directory. It does not fix findings; each confirmed defect gets a BOARD row.

Tests tagged `@visual` compare the viewport with a PNG in `__screenshots__/<spec>/<name>-linux.png` (Dashboard v2,
Market insight v2, Personal trades v2, Live chart, Portfolio at 1366x768 and 1673x908). They contain fixture data
only (names end in "(fixture)" or are simulated), never live P&L. Tolerance: `maxDiffPixelRatio` 0.002, justified in
`playwright.config.ts`.

A failing comparison writes `expected`, `actual` and `diff` PNGs to `test-results/`. Look at the diff first.

**Updating a baseline** is allowed only when the layout change is intended (a ticket asked for it):

- T-1080 legacy-settings-1366x768 and legacy-settings-1673x908: removed the duplicate Zerodha API Connection tab from Accounts.

1. Commit the layout change (precheck tests a clean copy of HEAD), then regenerate on Linux Chromium in WSL:
   `wsl.exe -d Ubuntu-22.04 -u root -- env UPDATE_SNAPSHOTS=1 bash /mnt/c/DONOTDELETE/MarketMind/scripts/precheck.sh client`
   It rewrites only the baselines whose comparison failed (`--update-snapshots=changed`), copies them into this
   folder and lists them (`git status`).
2. Open each new PNG next to the old one (and the `*-diff.png` of the failed run) and check that only the intended
   region changed and that only fixture data is shown. Revert any baseline your change was not meant to touch.
3. Commit the PNGs with the ticket in the message and one line per baseline saying why it changed (for example
   "T-552 dashboard-v2-1366x768: Your day tiles moved under the breadth bar"). The lead reviews it before release.

T-1095 updates the two Portfolio fixture baselines to show the Kite holdings table beside allocation with imported holdings folded when empty; the changed layout was inspected at both snapshot sizes.

Never refresh a baseline to make a red gate green, never raise the tolerance to hide a diff, and never update
baselines for a page your change did not touch (CLAUDE.md, UI testing and root-cause closure).

T-625 refreshed only the two Portfolio fixture screenshots after fixing the empty-state grid: Kite holdings and the
import empty state now share the screen, and allocation is placed closer to the holding tiles.

- `portfolio-1366x768-linux.png` — the empty import state moves beside Kite; the allocation chart sits below the tiles.
- `portfolio-1673x908-linux.png` — same two-panel layout; the taller view enlarges and places the allocation chart beside its legend.

T-621 refreshed the Dashboard and Personal Trades fixture screenshots after making large money values wrap within their
cards and giving multi-line sector names rows tall enough to remain separate. The new mocked browser cases exercise both
surfaces at 1280x720, 1366x768, 1536x730 and 1673x908; existing visual snapshots cover 1366x768 and 1673x908.

- `dashboard-v2-1366x768-linux.png` and `dashboard-v2-1673x908-linux.png` — Dashboard values no longer truncate; sector names stay inside their rows.
- `personal-trades-v2-1366x768-linux.png` and `personal-trades-v2-1673x908-linux.png` — the KPI band remains compact while long figures stay readable.

T-628 refreshed only the two Market Insight v2 fixture screenshots because the header now combines broker session and
data-source meaning into one status control. The chart, question rail, and content layout are unchanged.

- `market-insight-v2-1366x768-linux.png` — the separate `KITE_LIVE` badge and `KITE ACTIVE` link become `KITE ACTIVE · LIVE DATA`.
- `market-insight-v2-1673x908-linux.png` — the same single status control at the wider viewport.

T-629 refreshes the Session fixture screenshot because the page now uses the available shell height for its readiness
summary and primary panels; the read-only Controls table is collapsed until requested. Settings keeps its section rail
and key Kite status visible while selected content scrolls in its own panel. System arranges all 21 mocked health links in
a compact two-by-two group grid.
Development shows two ticket previews per stage, with the rest available in a collapsed list. News uses its existing
bounded feed region so filters and the newest story stay in the viewport. The mocked, fixed-time test checks Session at
1366×768, 1536×730, and 1673×908; the other five routes at 1366×768.

- `session-v2-one-screen-1366x768-linux.png` — Session readiness and both primary panels fit within one shell viewport.
- `settings-v2-one-screen-1366x768-linux.png` — the section rail, Kite status, and active connection details fit within one shell viewport.
- `system-links-one-screen-1366x768-linux.png` — all four health groups and 21 fixture services fit within one shell viewport.
- `development-board-one-screen-1366x768-linux.png` — stage counts and two preview tickets per column fit on screen; additional tickets remain accessible by expanding each stage.
- `market-news-one-screen-1366x768-linux.png` — search filters, feed freshness, and the first fixture story remain visible in the shell viewport.

T-630's mocked shell test verifies that a production build with the release SHA `abcdef123456` displays `abcdef12`
instead of the old `development` fallback. This text-only correction does not change the shell geometry, so no visual
baseline was refreshed.

T-646/T-649 review refresh: these six images were regenerated from the deterministic mocked release build after the
Tracker P&L contract and accessible alert changes. The existing six-case visual suite passes at the committed
tolerance; each image below records the visible change that justified the refresh.

- `dashboard-v2-1366x768-linux.png` — the Dashboard now shows its collapsed `Closed-leg P&L details (2)` disclosure under the realised-net tile, exposing the T-620 contract basis on request.
- `dashboard-v2-1673x908-linux.png` — the same collapsed closed-leg contract disclosure is present at the wider shell width; the daily net remains −₹331.96.
- `portfolio-1366x768-linux.png` — Portfolio now includes the collapsed Trade Tracker P&L contract disclosure and Kite total quantity, T1, and pledged tags; allocation reflects settled + T1 shares.
- `portfolio-1673x908-linux.png` — the same contract disclosure and total-share allocation appear at the wider width, with the holdings and import panels remaining in their two-column layout.
- `personal-trades-v2-1366x768-linux.png` — the KPI bases now name Tracker `pnl_today` / `charges_today`; the selected open leg's P&L is contract-backed (+₹88.00), and closed net remains +₹29,305.00.
- `personal-trades-v2-1673x908-linux.png` — the same Tracker bases and contract-backed open P&L are visible in the taller layout; the closed list and trade file remain within the shell viewport.

T-529 adds two fixture-only row snapshots after the live-data audit found that a long but valid Kite-stream freshness label
was clipped by the single-line trade metadata rule. The row now wraps that status instead of hiding its end.


- `t529-open-row-1366-linux.png` — the full “last exchange update … · stream live” detail wraps beneath the option premium at laptop width.
- `t529-open-row-1920-linux.png` — the same complete freshness detail remains visible at wide-screen width.
- `t607-personal-trades-fit.spec.ts/personal-trades-v2-1366x768-linux.png` — the selected option row grows to show the complete wrapped stream-freshness line; this replaces its clipped one-line state.
- `t607-personal-trades-fit.spec.ts/personal-trades-v2-1673x908-linux.png` — the same row detail remains complete at the wider laptop viewport.

T-668 release-blocker repair (owner authorized 11 Oct): only this baseline changes;
the other 17 visual images are retained. Warning text and the CLS threshold remain
unchanged. The eight layout cases passed eight repetitions each (64 passes).

- `t629-one-screen-pages.spec.ts/session-v2-one-screen-1366x768-linux.png` — the Session header now places machine/routine facts on the first row and the full readiness summary with controls on a stable second row. Two summary lines are reserved so loading-to-resolved failure text cannot move the controls or readiness panels; the previous 210px truncation is removed. The page still fits one screen with each panel owning its scrolling.

T-689 re-recorded the shared-shell screenshots after T-678 made visible navigation labels match canonical page names and the overflow count. Old screenshots used shortened names (Trades, Insight, Chart, News) and showed the previous active-page title placement. Review of each old/new pair confirmed the feature content and fixture values are unchanged; only the shared shell chrome moved or changed text.

T-678's owner-requested labels were later shortened to Trades, O/I Data, Charts, News, Backtest, and System Check. The 20 affected page and drawer images below were refreshed from the same mocked fixtures because each capture includes the shared header or overflow count; chart, trade, and market data geometry is unchanged.

- `t552-dashboard-single-screen.spec.ts/dashboard-v2-1366x768-linux.png` — T-678 canonical shell labels and active-page title placement at 1366px.
- `t552-dashboard-single-screen.spec.ts/dashboard-v2-1673x908-linux.png` — T-678 canonical shell labels and active-page title placement at 1673px.
- `t595-portfolio-single-screen.spec.ts/portfolio-1366x768-linux.png` — T-678 canonical shell labels and overflow count at 1366px.
- `t595-portfolio-single-screen.spec.ts/portfolio-1673x908-linux.png` — T-678 canonical shell labels and overflow count at 1673px.
- `t607-personal-trades-fit.spec.ts/personal-trades-v2-1366x768-linux.png` — T-678 canonical Personal trades tab label at 1366px.
- `t607-personal-trades-fit.spec.ts/personal-trades-v2-1673x908-linux.png` — T-678 canonical Personal trades tab label at 1673px.
- `t608-market-insight-layout.spec.ts/market-insight-v2-1366x768-linux.png` — T-678 canonical Market insight tab label at 1366px.
- `t608-market-insight-layout.spec.ts/market-insight-v2-1673x908-linux.png` — T-678 canonical Market insight tab label at 1673px.
- `t610-live-chart-layout.spec.ts/live-chart-1366x768-linux.png` — T-678 canonical Live chart tab label at 1366px.
- `t610-live-chart-layout.spec.ts/live-chart-1673x908-linux.png` — T-678 canonical Live chart tab label at 1673px.
- `t629-one-screen-pages.spec.ts/development-board-one-screen-1366x768-linux.png` — T-678 canonical Development board label and overflow count.
- `t629-one-screen-pages.spec.ts/market-news-one-screen-1366x768-linux.png` — T-678 canonical Market news tab label.
- `t629-one-screen-pages.spec.ts/session-v2-one-screen-1366x768-linux.png` — T-678 canonical Session and checks label.
- `t629-one-screen-pages.spec.ts/settings-v2-one-screen-1366x768-linux.png` — T-678 canonical Settings active-page title placement.
- `t629-one-screen-pages.spec.ts/system-links-one-screen-1366x768-linux.png` — T-678 canonical System tab label and overflow count.
- `t640-market-insight-drawers.spec.ts/chain-1280-linux.png` — T-678 canonical shell labels around the mocked option-chain drawer at 1280px.
- `t640-market-insight-drawers.spec.ts/chain-1673-linux.png` — T-678 canonical shell labels around the mocked option-chain drawer at 1673px.
- `t640-market-insight-drawers.spec.ts/confluence-1280-linux.png` — T-678 canonical shell labels around the mocked confluence drawer at 1280px.
- `t640-market-insight-drawers.spec.ts/confluence-1673-linux.png` — T-678 canonical shell labels around the mocked confluence drawer at 1673px.

T-731 updates the Live Chart fixture to show the selected option idea's underlying and option candles side by side in the center chart area. The previous modal moved both charts away from the main chart workspace; the modal is removed. New paired-chart screenshots use only mocked candles and a fixed clock.

The existing default Live Chart screenshots are also refreshed because T-731's four-index rail adds Midcap NIFTY; the prior images still showed only three indices. The default chart area and its data remain unchanged.

- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1366x768-linux.png` — the underlying chart and suggested option chart occupy equal panes in the central area at laptop width.
- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1673x908-linux.png` — the same inline pair remains readable at the wider laptop viewport.

T-734 refreshed only the two paired-chart images above after T-731's idea rail was grouped by status and trigger time. The old captures showed a flat two-idea list; the new captures show the Active, Approaching, Watch only, and Other live groups with the selected fixture's 08 Oct, 11:35 IST trigger time. The reviewed diff is confined to the Ideas rail; both chart panes and surrounding controls remain unchanged.

- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1366x768-linux.png` — laptop view now captures the intended status-grouped idea list and selected idea timestamp.
- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1673x908-linux.png` — wide view captures the same intended grouping and timestamp; chart geometry is unchanged.

T-735 changed the paired charts from two compressed columns to two full-width rows after the owner requested a vertical layout. The paired-chart test now asserts that the option chart follows the underlying chart and has the same width at desktop and phone sizes. Only these two paired-chart images changed; the single-chart baselines remain untouched.

- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1366x768-linux.png` — laptop screenshot shows the underlying chart above the full-width option chart.
- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1673x908-linux.png` — wide screenshot shows the same vertical chart order and full-width panes.

The Live Chart now shows Kite WebSocket connection state in its status row. The mocked screenshot fixture reports a connected stream with no ticks, so the image shows `WAITING FOR TICK`; it does not depend on a live Kite session. The four screenshots below are refreshed only for this visible stream-status addition; chart layout and candle fixtures are unchanged.

- `t610-live-chart-layout.spec.ts/live-chart-1366x768-linux.png` — laptop single-chart view includes the mocked stream status.
- `t610-live-chart-layout.spec.ts/live-chart-1673x908-linux.png` — wide single-chart view includes the same status.
- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1366x768-linux.png` — laptop paired charts retain their vertical layout and include the status.
- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1673x908-linux.png` — wide paired charts retain their vertical layout and include the status.

T-737 makes the chart's idea rail show the original firing time on the idea card. The two paired-chart baselines now include the fixture's “Triggered 08 Oct, 11:35 IST” label; only that idea-card text changed, while the paired charts, status row, and layout remain the same.

- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1366x768-linux.png` — laptop pair captures the selected idea's trigger timestamp beside its status.
- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1673x908-linux.png` — wide pair captures the same trigger timestamp beside its status.

T-931 replaces raw timestamps in Market Insight status details with the shared full IST stamp and adds the year to chart idea times. The reviewed images changed only in those timestamp labels; layout, fixtures and chart data are unchanged. Refreshed the two option-chain and two confluence drawer captures at 1280/1673 px, plus the paired-chart capture at 1366x768. The 1673x908 paired-chart capture still passes and needed no refresh.

- `t640-market-insight-drawers.spec.ts/chain-1280-linux.png` and `chain-1673-linux.png` — status stamp now reads `7 Oct 2026, 10:04 IST`.
- `t640-market-insight-drawers.spec.ts/confluence-1280-linux.png` and `confluence-1673-linux.png` — same shared status stamp.
- `t610-live-chart-layout.spec.ts/live-chart-option-pair-1366x768-linux.png` — the idea rail time now includes the year.

T-960's shared IST formatter also changes the selected idea's 1673x908 trigger label from `08 Oct, 11:35 IST` to
`8 Oct 2026, 11:35 IST`. I inspected the old and new captures and the diff: only that fixture timestamp changed, so this
single paired-chart baseline now records the shared formatter's current output; chart panes and layout are unchanged.

T-909 (owner 17 Oct: one sound on / off button on every page) adds the button to the shared top bar, so every baseline
that captures the header changed there and nowhere else (each old/new pair reviewed: page content and fixture values are
identical; on the one-row header the button takes about 83 px, so one page link moves into the overflow list, e.g. News
into "More (10)" at 1366 px). Refreshed: `session-research-tools` (2), `t552 dashboard-v2` (2), `t595 portfolio` (2),
`t607 personal-trades-v2` (2), `t608 market-insight-v2` (2), `t610 live-chart` and `live-chart-option-pair` (4), `t629`
one-screen pages (6), `t640 chain` and `confluence` drawers (4, the header is inside the drawer capture). All 122
comparisons passed on HEAD before the change.

T-983 moves that existing sound control and the status/help controls into the footer, leaving only the nine approved page
tabs in the top bar. The updated T-909 browser test checks the control in the footer and still verifies the same on/off,
reload, and Desk-frame behavior; no sound behavior or page data changed. I inspected the old and new Personal Trades images
at 1366x768 and 1673x908 before refreshing these two baselines: the status and secondary links now share the compact
single-line footer, and the top bar contains only page tabs. The fixture and trade content are unchanged.

- `t607-personal-trades-fit.spec.ts/personal-trades-v2-1366x768-linux.png` — records the new top-tabs and footer placement.
- `t607-personal-trades-fit.spec.ts/personal-trades-v2-1673x908-linux.png` — same shell placement at the wider size.

After reserving the compact header and footer heights in the shell content calculation, I inspected the new actual images
and diffs at both sizes. The selected-trade pane moves upward a few pixels because its available height now excludes the
footer; the footer remains a single line and the trade data and fixture are unchanged. These same two baselines are
refreshed to capture that corrected viewport allocation; no other image changed.

T-983 (18 Oct): refreshed only after reviewing every actual image and diff. The common visible change is the shell: nine
page tabs and the fixed IST clock remain in the header, and status/tools/secondary links are in the footer. Desktop bars
reserve 28 px for the header and 27 px for the footer. At phone widths, the shell uses a compact page menu, keeps the
clock in the header, shows short status labels and 44 px control targets, and moves secondary links into the page menu;
the footer reserves 205 px for those rows. The menu and shell bounds are checked at 390 px, 720 px (the OnePlus Open inner
screen), and intermediate widths from 800 to 1279 px. Page fixture data and page-specific layout are unchanged. Updated
desktop baselines:

The comfort-mode footer rule had higher specificity than the compact shell rule, leaving footer controls at 36 px and
causing the status strip to run beyond its reserved area. The shell now overrides that rule inside the footer. I reviewed
the new actuals and diffs for the dashboard, Portfolio, Trades, Insight, Charts, Session tools, System, Settings, News,
Development and T-757 trade summary. The 19 page screenshots changed at the footer because the comfort-mode controls now
fit the reserved 27 px bar; the T-757 selected summary also reflects the recovered content height. I refreshed those
captures, with the fixed-width build badge covered by a stable dark mask in the Settings screenshot.

- Dashboard: `t552-dashboard-single-screen.spec.ts/dashboard-v2-1366x768-linux.png`, `dashboard-v2-1673x908-linux.png`.
- Portfolio: `t595-portfolio-single-screen.spec.ts/portfolio-1366x768-linux.png`, `portfolio-1673x908-linux.png`.
- Insight: `t608-market-insight-layout.spec.ts/market-insight-v2-1366x768-linux.png`, `market-insight-v2-1673x908-linux.png`.
- Trades: `t607-personal-trades-fit.spec.ts/personal-trades-v2-1366x768-linux.png`, `personal-trades-v2-1673x908-linux.png`.
- Charts: `t610-live-chart-layout.spec.ts/live-chart-1366x768-linux.png`, `live-chart-1673x908-linux.png`,
  `live-chart-option-pair-1366x768-linux.png`, `live-chart-option-pair-1673x908-linux.png`.
- Session tools: `session-research-tools.spec.ts/session-research-tools-1366x768-linux.png`,
  `session-research-tools-1673x908-linux.png`.
- System, News and Development: the 1366x768 snapshots in `t629-one-screen-pages.spec.ts` for each page.
- Phone: `phone-data-first.spec.ts/dashboard-phone-data-first-linux.png` and
  `t452-layout-audit.spec.ts/chart-phone-status-linux.png`; their old header and navigation were replaced by the compact
  Pages control, with the fixed clock in the header and status/tools in the reserved footer.

The T-640 drawer screenshots at 1280 and 1673 were also refreshed after reviewing each image: the drawer and scrim now
start below the 28 px shell header and stop above the 27 px footer, so they no longer cover the clock or footer. The two
T-757 trade-summary screenshots at 1366 and 390 were refreshed after review because the fixed footer controls and phone
status rows changed the visible shell around the captured summary. Their trade data and card content remain unchanged.
No page-specific content was changed to make these images pass.


T-817: inspected the old and new images before refreshing these three dashboard baselines. The dashboard's duplicate
session pill and Learn/Tour buttons are retired; quote freshness stays, and Help opens a bounded Glossary card. VIX
and risk explanations use plain words without internal IDs. The desktop footer keeps the safety sentence verbatim;
the phone-only guidance is now accurate. The shorter toolbar moves the content upward (two desktop pixels; one phone
row). Fixtures, screenshot tolerances, retries and timeouts are unchanged.

- `t552-dashboard-single-screen.spec.ts/dashboard-v2-1366x768-linux.png`: simpler toolbar, plain VIX text, desktop safety footer.
- `t552-dashboard-single-screen.spec.ts/dashboard-v2-1673x908-linux.png`: same intentional changes at the wide size.
- `phone-data-first.spec.ts/dashboard-phone-data-first-linux.png`: removes the duplicate session phrase and local Learn/Glossary buttons, replacing them with Help; index cards move up. SHADOW and forwarding OFF remain visible.

T-587: inspected the old and new Trades images at both ticket widths. The long trade-summary paragraph is now a compact
tooltip control; the risk sentence, labelled key figures and price ladder remain visible. Only the two Trades images
below are refreshed because this selected-trade summary geometry changed; fixture data, tolerances and retries are unchanged.
The three broker-risk component images are refreshed for the same reason: they capture this summary section, whose
height shrinks when the paragraph moves into the tooltip. Their broker conversion facts and price-ladder content are unchanged.
The 390px broker-risk capture also pins the already-masked build-version badge to 70px before capture; its text width
varied between dev and production builds even though the version is outside this test's scope.

- `t607-personal-trades-fit.spec.ts/personal-trades-v2-1366x768-linux.png` — compact summary control replaces the paragraph.
- `t607-personal-trades-fit.spec.ts/personal-trades-v2-1673x908-linux.png` — same selected-trade summary change at the wider size.
- `t757-broker-risk.spec.ts/broker-risk-1366-linux-linux.png`, `broker-risk-390-linux-linux.png`, and `broker-risk-1920-linux-linux.png` — the component card uses the same compact summary control.

The dashboard unit expectations for the retired phase pill and local Learn notes now check the retained schedule phase,
frozen-price warning and Glossary instead. The shell owns Learn/Tour; the browser regressions toggle both on and off
at fixed session, closed and holiday clocks. The new close-phrase and ID guards failed against the old implementation,
as did all three initial Playwright clock cases on a production build of develop cfeab911.


T-452 (17 Oct): added `t452-layout-audit.spec.ts/chart-phone-status-linux.png` after inspecting the generated 390x844
image. This is a new baseline, not a refresh: the Chart phone status reserves the schedule-label row during hydration,
and READ-ONLY stays beside the title when the stream status changes. Initial epoch-derived session text no longer
expands the page. The existing desktop chart baselines are unchanged. The screenshot uses empty SIMULATED API fixtures,
a fixed clock and masks only the volatile release-SHA badge (as the existing phone dashboard test does). CLS <0.1,
font floor, overflow checks, retries, timeouts and pixel tolerances remain unchanged. Audit details and the red run on
develop are in `docs/reviews/2026-10/t452-cls-audit-2026-10-17.md`.

T-959: inspected the old and new Desk captures at 390, 1366 and 1920px before refreshing the three `t758-desk-data`
images. The only intended visual change is consistent spacing in age labels (`1s` becomes `1 s`, including the LTP
age); the fixture and layout are unchanged. No other baselines changed.

T-985: refreshed the Session research captures because the research-scan and service-health cards now live inside the
Services and nightly jobs card on the unified System page, beside the service directory. Added the first System-page
capture to show the shared readiness checks and the combined services area. Removed the old standalone Session, Settings,
and System-links captures because those routes now redirect to System. The fixed clock, fixture data, masked version badge,
and screenshot tolerances are unchanged.
Refreshed the 1673x908 research capture after inspection because its previous image still showed the retired Session status
label; the new System tab is the single page name. Refreshed the 1366x768 News and Development captures after inspection
because their footer no longer contains the retired System Check, Settings, and Batch jobs links; those destinations now
open the combined System page. The 1366 broker-risk capture includes the shell footer below the selected-trade summary;
its only change is removal of those same retired System links.
The compact readiness card also defers clock-derived text until hydration, preventing the server wall clock and fixed browser clock from producing different first-render dates. After asserting the page has no browser errors, the screenshot test removes only Next's development portal from the test DOM.

T-985 desktop shell captures refreshed after visual inspection: `t552-dashboard-single-screen` (1366x768, 1673x908),
`t595-portfolio-single-screen` (1366x768, 1673x908), `t607-personal-trades-fit` (1366x768, 1673x908),
`t608-market-insight-layout` (1366x768, 1673x908), and `t610-live-chart-layout` (1366x768, 1673x908).
Each of those page captures changed only because the shared footer no longer lists System Check, Settings, and Batch jobs;
those routes now redirect to System. The `t610-live-chart-layout` option-pair capture at 1366x768 changed for the same
footer reason. The production-run `t610-live-chart-layout` option-pair capture at 1673x908 was also refreshed after
inspection; its pane-stacking assertion passed in the production build, and the screenshot differs only by the retired
footer links. `session-research-tools` at 1366x768 and 1673x908 now show the combined System services card and the 12px
readiness detail text; the 1366x768 production capture also records unavailable footer status values when the precheck
runs with backend ports disabled. `t629-one-screen-pages/system-page-one-screen` at 1366x768 is the first capture of the
unified System card layout. `t757-broker-risk` at 1366x768 was also refreshed because its shell footer lost those three
retired links. Fixtures, clocks, tolerances, retries and assertions are unchanged for these captures.

T-1011 / T-1022 (18 Oct, Claude): refreshed after looking at the new images. Page names: the Dashboard readiness chip
now reads "System 5/6 · Alerts WARN → System" (was "Checks … → Session and checks"), and the Charts strip label reads
"Charts" (was "Live chart"); no data or layout change on those pages (`t552` dashboard 1366/1673 and phone,
`t610` live chart and option pair 1366/1673, `t452` phone chart). System page layout: the three cards fill the
content width (the 1500 px cap is gone), all three sections start open, each column fills the screen height, service
and job rows are one line each (`t629` system 1366, `session-research-tools` 1366/1673). Fixture data unchanged.

T-1017 / T-1020 / T-1029 (18 Oct, Claude): refreshed after looking at the new images. Dashboard (`t552` 1366/1673):
each index tile carries its day line (fixture 5-minute closes, previous close dashed) overlaid beside the price; tile
sizes, the heatmap and every other region are unchanged. Charts (`t610` live chart and option pair 1366/1673): one
compact toolbar row, narrower side panels (15% / 18%, were 23%), compact indicator chips with small (i) explanations,
the chart taking the height left after a short notes strip (no column scroll), and trend-line toggles in Levels.
Fixture data, clocks and assertions unchanged apart from the owner's 18 Oct side-panel rule in `t610`.

T-1050 / T-1051 (18 Oct, Claude): refreshed after looking at each new image. Colours and font (owner: "each page is using
different text font color... make it unified"): Portfolio (`t595` 1366/1673), Development board and System (`t629`
1366) and Session research tools (1366/1673) used the legacy olive / lime palette with Segoe UI; they now show the
design-system slate palette and IBM Plex (gain blue, loss orange, as on the Dashboard). Layout, sizes and fixture data
unchanged. Charts (`t610` live chart and option pair 1366/1673): market levels keep their axis price but draw no title
on the candles (only idea / your-trade lines are named; the 3 levels nearest the price keep an axis label), and the
notes under the chart are one row (readout, legend cut with an ellipsis, the table button, a folded "About · not a
signal"), so nothing is cut off and the chart keeps its height. `t610` now checks the folded About line instead of the
disclaimer text (that moved into it; `t1051` opens it).

T-1019 (19 Oct 2026): Performance uses three vertical card columns at 1366x768 and 1673x908,
with each desktop card independently scrollable to preserve all figures without page scrolling.
390x844 uses one scrolling column; prevent the Performance section shrinking into the footer.
The imported captures were inspected; regenerate against current develop to capture the current shell
and the corrected phone layout, then inspect before accepting. Fixed-clock SIMULATED figures only.
Accepted after inspecting all six regenerated images: T-1018 performance-tab and T-1019
performance-columns at 1366x768 and 1673x908 now show all six card headings in three
columns, using the current develop summary spacing. Their 390x844 captures retain the
single-column mobile scroller and show no footer overlap; cards are reached by scrolling.
T-1018 baselines change because its tab-switch test renders the same Performance layout.

T-1057 (19 Oct 2026): replace literal colours in StockAnalysisModal, StockDecisionPanel,
LegacySettingsPage and PortfolioPage with the Dashboard's shared semantic tokens. Gains use
--buy-text, losses --sell-text, warnings --watch-text and errors --danger. Translucent accents
use color-mix so variable colours do not inherit invalid hex opacity suffixes. New fixed-clock,
fully mocked captures cover Portfolio with imported gain/loss rows, the loaded stock popup and
its decision panel, and legacy Settings at 1366x768 and 1673x908. Existing Portfolio captures
may change where the allocation chart or older actions used literal colours. Inspect regenerated
images before acceptance; layout and all fixture amounts must remain unchanged.
Legacy Settings is retired behind the /settings -> /system redirect. Its T-1057 captures
use a browser fixture that bundles the actual LegacySettingsPage and global CSS in memory
(Vite configuration/env-file loading disabled), selects Broker Connections, and mocks every
backend request. No production route is added. Solid accent buttons use a subdued 20% tint
over --surface so --text retains readable contrast (axe caught the initial pale-blue fill).
Accepted after inspecting all six T-1057 images individually: portfolio-1366x768 and
portfolio-1673x908 preserve the SIMULATED +75 / -20 holdings, show gain blue and loss
orange, with readable tinted action buttons. stock-analysis-1366x768 and -1673x908
show the loaded decision panel, orange -1.5% day change, blue +75 holding P&L,
slate metric surfaces and amber caution text. legacy-settings-1366x768 and -1673x908
show the actual Broker Connections component on shared slate surfaces, muted text and
blue account action; UTF-8 punctuation and icon render correctly. These are new baseline
coverage for the four older components, not a refresh to hide any existing layout diff.

T-1094 (19 Oct 2026): Dashboard screenshots change only where positive “From the desk” values now include the required leading + sign; all layout and fixture values stay unchanged.
T-1057 Portfolio baselines updated after inspection: T-1095 replaces the allocation cards with a two-row Kite table and compact donut/legend; the five summary cards stay on one row. Only the 1366x768 and 1673x908 Portfolio captures changed.
T-1092 (20 Oct 2026): refreshed the 28 page captures that display the shared status strip after Kite and mode chips
changed to plain labels; inspected Dashboard and Trades examples, with fixture data and page layouts unchanged.
T-1093 (20 Oct 2026): refreshed 10 Trades captures after removing the obsolete Current page link and tinting the
Reconcile chip with its semantic state; inspected the 1366x768 Trades view, with fixture data and layout unchanged.
T-1013 baseline refresh: newest-first ordering selects the newer open leg, and the folded section now reads “History · Closed”; the T-529 freshness capture is one pixel shorter because its older row is no longer selected, while fixtures and layout assertions are unchanged.
T-1101 (20 Oct 2026): update the two paired-chart captures because index VWAP/Volume
unavailability now appears in each chip's title instead of a repeated explanation paragraph;
the chart data and layout are unchanged.
T-1109 (20 Oct 2026): update the two T-1018 Performance captures because they share the
folded cards; secondary rows now remain closed and no content hides behind card scrollbars.
T-1087 (20 Oct 2026): add fixed-clock Dashboard and Insight captures after softening the shared dark text tokens; card layout and result/health colours are unchanged.
T-1141/T-1142 (20 Oct 2026, owner-approved layout): refreshed 29 captures after the app shell moved MarketMind and the
page tabs to the left of one top bar with session, Kite, WebSocket, sound, alerts and the clock on its right, and the
footer kept mode, data source, readiness and the controls. Pages no longer repeat those chips (Dashboard System line and
"Kite indices" label, Insight session and Kite chips, Charts status row, Desk READ-ONLY and Insight chips when framed).
Charts: range and timeframe are dropdowns, indicators / level groups / Show are toolbar menus and the side panel shows the
shown session in numbers. Inspected Dashboard 1366, Charts 1673, Insight 1366, Trades Performance 390 and the phone
Dashboard: fixture data unchanged, only the shell and the listed page headers moved.
T-1143 (20 Oct 2026): System overview capture refreshed for the new Kite API use rows (three fixed rows under the
services, from a fixed SIMULATED reading so the capture never depends on when the read settles); inspected at 1366x768.
T-1141 gate follow-up (20 Oct 2026): Session research tools, paired chart panes, Insight drawers and broker stop/target
captures refreshed for the same top-bar move and the Charts toolbar menus; inspected Session tools 1366, paired panes 1366 and
broker risk 390: fixture data unchanged.
T-1143 follow-up (20 Oct 2026): the System capture is the release gate's own rendering (clean copy of HEAD); my first
refresh came from a test copy without mia/deploy, so the ban-list check lacked its 'next automatic try 17:30' line.
Owner 21 Oct 2026: Development board capture refreshed for the new one-line 'Target architecture' links above the board
(the reference for board and review meetings); inspected at 1366x768, board layout otherwise unchanged.
T-1170 (owner 21 Oct 2026, "footer and header look like they are getting cut ... and too squeezed"): from 1280 px the top
bar grows 28 -> 36 px and the footer 27 -> 28 px so every chip, tab and button sits inside them (t1170-shell-fit measures
10 pages x 9 sizes). 33 captures shift down by those 9 px: Dashboard, Insight (+ drawers), Trades, Portfolio, Charts,
Session tools, News, System, Development, broker risk. Inspected Dashboard and Insight at 1366x768: header and footer items
fully inside their bars, every page still one screen; fixture data unchanged.
T-1171 (owner 21 Oct 2026, "on mobile ... only looking good when i zoom out 50%"): on phones and short landscape screens
the page now fills the whole screen under the pinned top bar and the footer sits just below it (was pinned, 131-175 px).
Phone captures that grew by that height: Trades performance 390, Performance columns 390, broker risk 390. Inspected
Trades 390x844: more of the same content shows, nothing cut; fixture data unchanged.

T-1254 (22 Oct 2026): update the two T-1057 Portfolio captures after replacing the horizontal summary strip with the
shared StatTile/PageGrid vertical-column layout and adding the shared Sparkline's explicit no-history state. Update the
two T-595 Portfolio captures to show the empty manual-tracker label beside the trade-contract disclosure; this keeps the
read-only Kite holdings separate from the empty imported list. These are intentional presentation changes required by
the shared-primitives migration; Kite table values and stock-decision captures remain unchanged.

T-1198 (21 Oct 2026): the v1 shell, Trades, Session and Settings pages are retired (one purpose, one component).
`?shell=`, `?pt=`, `?session=` and `?settings=` no longer switch anything: every value renders the v2 page
(`t1198-v1-retired.spec.ts`). The T-1057 legacy-settings captures are gone with LegacySettingsPage (their PNGs are
orphaned until the next reviewed baseline update); System › Accounts (`components/system/AccountsView.jsx`) now
stacks the moved sections (broker accounts, holdings import, mutual funds, system status) in one column, so any capture
of `/system?view=accounts` changes. `t1012-trades-summary-copy.spec.ts` and the v1 cases of t646, t806 and t913 are
removed with the v1 components they covered.
Restructuring (owner 21-22 Oct 2026, T-1183/T-1198/T-1200): 7 captures refreshed. Telegram forwarding and the notifier row
are retired (mode pill "SHADOW · no orders", no notifier line in Service health), the System readiness card has the fixed
tile face (T-1171 follow-up), and the shell/page renames changed nothing visible otherwise. Inspected System 1366, News 1366,
Session research tools 1366: fixture data unchanged, no clipped text.
22 Oct 2026 (owner: AI admin board inside the app, News under AI; T-1217/T-1223): the top bar's News tab is now AI and News
moved to the footer, so every capture showing the top bar shifted (27 captures: Session tools, Trades performance,
Performance columns, Portfolio + stock analysis, main text token, Dashboard, Portfolio, Personal trades, Insight, Live chart,
paired panes, Development, System). The News capture is the new /ai/news board (Feed status, Knowledge (RAG) UNAVAILABLE
with AI off, pinned stories with themed links). Inspected News and System at 1366x768: fixture data unchanged.

T-1266 (22 Oct 2026): refresh only captures changed by loading settings-overview on System/Settings routes. On other pages
the shell now labels the mode UNAVAILABLE instead of showing a permanent loading placeholder; no mode is inferred or
fetched there. This intentional status-text change appears in the shared footer across page screenshots; page geometry
and fixture market data are unchanged.

T-1086 (22 Oct 2026): refresh Dashboard and Insight pre-open captures to show `last_session.close`, `change` and
`change_pct` with the source session date until today's first tick. The displayed prior-session close and signed move are
the intended visual change; validate and update only affected captures in the Linux WSL gate.

T-1097 (22 Oct 2026): refresh the News first-screen capture after defaulting the feed to India and NSE-linked stories,
adding the NSE-linked filter and placing matched symbols above each headline. These content and filter changes are the
intended layout difference; the current Linux baseline still needs validation in the WSL release checks.

T-1085 (22 Oct 2026): add the existing /health details below the System services check and use the user-facing service
names. This can increase the checked card height for a degraded service, so the fixture capture records its explained
pre-open state; the reason comes from the read response and no readiness state is inferred from the clock.

T-1278 (owner 22 Oct 2026): remove the duplicate News and AI & Data footer entries so the AI tab is the shell's only AI
entry, with News & knowledge reachable inside the AI tabs; remove the Knowledge card from Systems & AI and Backtest, keeping
one card on News & knowledge. Backtest changes from three panes to its two working panes. The T-1021 Backtest visual test
now captures both desktop sizes so the two-column layout has an explicit baseline; T-629's News capture also needs a
refresh for the changed shell links. These are intended navigation and content removals, not fixture changes.

T-1286 (owner 22 Oct 2026): System now owns the operations-board header and seven non-AI service cards; the AI page keeps
the AI service card and AI analysis only. The System screenshot changes because the replaced probe list is richer platform
health data, and the News screenshot's AI tab label changes from "Systems & AI" to "AI". Fixture values are unchanged.




T-984 (22 Oct 2026): add the paper ledger's server-scored LIVE and REPLAY cards to Backtest beside the existing nightly
and alert-replay results. The Backtest viewport now includes both separately sourced score cards; this is an intentional
content and layout change, captured with fixed mocked data in `t984-backtest-paper-evidence-1366x768-linux.png`.

T-1100 (22 Oct 2026): add fixed-clock light-theme captures for Dashboard, Insight, Trades and System at 1366x768. The
existing pages already carry representative layout tests; these captures use a closed, deterministic UNAVAILABLE fixture
for every backend read so the snapshots isolate the shared light palette without recording market or account data.

T-1085 / T-1286 integration (22 Oct 2026, Claude): `t1085-system-service-names.png` is deleted with the second half of the
T-1085 spec. It captured the System "Services and nightly jobs" probe list (GET /system/links), which T-1286 replaces
with the operations-board service cards (covered by `t1286-system-ai-single-home.spec.ts`). The Checks-tab capture
`t1085-service-labels-and-reasons.png` and its label assertions stay.

T-1291 (22 Oct 2026, regression from T-1266): pages without the settings overview take the footer mode from the
readiness read every page already polls (GET /session/today, the server's "Trading mode SHADOW" check, "Mode <MODE>").
Captures whose fixture answers /session/today with that check now show "SHADOW" where they showed "mode UNAVAILABLE";
captures whose fixture does not answer it keep "mode UNAVAILABLE". Geometry and market data are unchanged.

Integration of Codex's 22 Oct branches (Claude, 22 Oct 2026): specs follow merged behaviour, not weaker checks.
T-1286 renames System's "Services and nightly jobs" section to "Nightly jobs and research scans" (`data-system-section`
`jobs`) and opens System with the operations board, so the research card is scrolled to before its whole-card check;
T-1269's shell poll accepts only a `view: 'alerts'` body, so alert/sound specs answer that contract; T-1097's India +
NSE-linked default makes unfiltered-feed specs pick Region All, and T-629's fixture uses the server's region code `IN`.
Baselines refreshed in that integration (Linux WSL, reviewed one by one): every page capture whose footer shows the
secondary-page links changes from "Portfolio · News · AI & Data" to "Portfolio · Paper ledger" (T-1096 adds Paper
ledger, T-1278 drops the duplicate AI entries); nothing else moves in t552, t595, t607, t608, t610, t757, t1018, t1019,
t1057, t1087 and T-629 Development. Content changes: T-629 System (T-1286 operations board), T-629 News (T-1097 India +
NSE-linked default), Session research tools (T-1286 System layout). New: t1100 light-theme captures, t984 Backtest paper
evidence and the T-1278 two-column Backtest captures. The Dashboard monitor read (T-1269, own React Query key) has `retry:
false` like the page's other polls, so a failed read is UNAVAILABLE at once; it now carries the server's reason, so the
phone Dashboard and the t1100 light Dashboard captures show "Needs you / Your day: UNAVAILABLE · <reason>".

T-1324 (22 Oct 2026): new 1366x768 and 1920x1080 Desk-shell baselines reserve a separate row for the standalone link above the iframe. The mocked Desk header and controls remain fully visible and clickable; fixture data only, fixed clock. This intentional row replaces the absolute overlay that intercepted Desk clicks.

T-1330 (22 Oct 2026): footer System pill now reads server-owned operations-board overall health, matching System. Fixture captures may change from session-check counts/all-pass to DEGRADED, OK or UNAVAILABLE according to their operations-board fixture; this is an intentional correction of the displayed fact, not a layout refresh.

T-1376 (22 Oct 2026, owner request): dark/light scrollable-card fixtures capture thin theme-matched native tracks and thumbs, replacing white browser-default tracks. Overflow and wheel/keyboard/drag scrolling remain enabled. Existing page captures may change only in visible scrollbars and the width reclaimed by thin tracks.

T-1329 (22 Oct 2026): fixed-clock loaded/idle/unavailable AI-page fixtures show one authoritative model-status card and separate unavailable activity figures. The duplicate service verdict and inferred AI-off card are retired; raw timeout detail is folded. These new captures document that intentional hierarchy change.

T-1309 (22 Oct 2026, recurring investigation before fix): sparse-history pair fixtures at 1366x768 and 1568x950 now keep the requested 1D span on both charts, share the closed-candle convention and resize the follower canvas into its available panel. The intentional baselines verify both time axes remain inside their panels; no market/account data. Manual history expansion is propagated to the follower.

Release fix of Codex's 22 Oct branch (Claude, 22 Oct 2026, after gate 1be5bcea failed): baselines refreshed only where the
merged tickets changed the screen, each diff inspected. Every whole-page capture (t552, t595, t607, t608, t610 live chart,
t629 System / Development / News, t1018, t1019, t1021 Backtest, t1057, t1087, t1100 light Dashboard / Insight / Trades /
System, Session research tools, t757 broker-risk whose summary box reaches the footer): only the footer System pill moves
(T-1330: operations-board overall health, here 'System UNAVAILABLE' or the fixture's board value; the pill keeps one
width for every word, so the controls to its right sit at a fixed place). Whole-page captures now wait for the pill's
first board read to settle (support/visual shellSettled). t610 option pair: T-1331 last-price pill reads SNAPSHOT /
waiting for ticks without a live tick, the option pane meta names its source and its last closed candle, the shown
session ends at the candle's end time (T-1310), the follower canvas fills its panel (T-1309). t452 phone chart: the
ticks word left the last-price pill (T-1331, now data-stream-status), so the pill is one line. t1309 pair: the
previous session is in both panes again (T-1106 restored; the pair shares that span).
The operations-board read no longer retries (a failed read is UNAVAILABLE at once), so the Session research tools
capture shows System's 'Platform operations unavailable' box (its paused clock had kept the retry pending, a loading
skeleton) and the t757 phone capture shows the settled 'System UNAVAILABLE' pill (it raced 'System ...' before).
t1057 portfolio-1673x908: the fixture now has no live-price stream (it raced the 503 REST read), so both sizes show the
settled chip 'UNAVAILABLE · Kite WebSocket is disconnected ...' (the old 1673 capture had caught the bare word).

23 Oct 2026, T-1398 / T-1399 / T-1403 (owner approved and froze the one layout of T-1394 on 22 Oct ~20:50, "freeze it and
start building"): every page baseline changes because the shell changed on every page. The footer is gone (its items
moved to the header's right end, its ? menu and the Market & status panel); the header is one top-h line (brand, the 8
pages, this page's tabs, clock, Refresh, ?); a full-height right rail of rail-w (280 at 1366, 320 from 1600) holds the
Market & status panel (session, SHADOW, Kite, data age, open risk, NIFTY 50 / BANK NIFTY / FIN NIFTY / MIDCAP / India VIX)
and the one Alert box (the CRITICAL banner is retired). Page bodies are unchanged except the repeated displays removed by
B4b: the Dashboard's index price / change, its India VIX tile and its "Index prices" age pill (all in the panel now). The
AI board is System › AI and News › Knowledge on the one-layout template. Whole-page captures wait for the panel's and the
Alert box's first reads to settle (support/visual shellSettled); the version is no longer masked (it sits in the closed
? menu). Fixture data only, fixed clocks, no live P&L.

T-1329 on System › AI (23 Oct 2026, ui/t1394-port): new baselines t1329-ai-{loaded,idle,unavailable} capture the
`[data-page="system-ai"]` page (the old captures were of the retired /ai board). Reason: the AI screens moved onto the
one-layout template. When the activity report does not answer, the AI KPI follows the model's own check, an "Activity
figures not available" card says so, and when the model check does not answer either no "AI off" label or "Off" KPI is
shown. Fixture data only, fixed clock.

One-layout port of Dashboard, Trades and Holdings (23 Oct 2026, ui/area-dash-trades-hold): baselines re-taken on Linux
Chromium (fixture data only, SIMULATED names, fixed clock) because these pages moved to the one layout. One line per spec:

- `phone-data-first` dashboard-phone-data-first: the phone Dashboard is the one-layout KPI row and card stack.
- `t552-dashboard-single-screen` dashboard-v2-1366x768 and 1673x908: the Dashboard is the KPI strip plus the card grid.
- `t595-portfolio-single-screen` portfolio-1366x768 and 1673x908, `t1057-shared-palette` portfolio-1366x768 and 1673x908:
  Holdings is the KPI strip plus one card per Kite holding. `t1057` stock-analysis-1366x768 was re-taken in the same run
  (the shell around the popup changed).
- `t607-personal-trades-fit` personal-trades-v2-1366x768 and 1673x908: Trades is the KPI strip, the list column and the
  trade's cards; T-1441 puts "Targets & stop" first in the first column, T-1433 shortens "How the money is counted".
- `t1018-trades-tab` performance-tab-* and `t1019-ui` performance-columns-* (390, 1366, 1673): History > Performance
  sits inside the one layout.
- `t1087-main-text-token` dashboard-1366x768 and `t1100-light-theme` dashboard and trades: same move, dark and light palette.
- `t757-broker-risk` broker-risk-390, 1366, 1920: "Your plan and GTT" is now a half-height card, not a full-width box.
- `personal-trades-v2-layout` t529-open-row-*: deleted. The one-line list row (T-1348) ends its sub line with an ellipsis
  by design and keeps the whole freshness line in its tooltip; the test checks that tooltip and the unclipped LTP line in
  the trade file instead of a screenshot.

Not re-taken (other areas, still on the old layout): `t1087` insight-1366x768 and `t1100` insight and system. Card heights
are being changed centrally by the shell work: re-take these baselines again once that lands. Inventory PORT-15 (Insights)
is "the Insights card, or listed in the More card" because at 1366 the Holdings grid has no free cell for it.

## One-layout port: Options and Charts baselines (23 Oct 2026)

Fixture data only, re-taken on Linux Chromium after the one-layout UI; one line per spec:

- `t608-market-insight-layout` market-insight-v2-1366x768 / 1673x908: the Options card grid replaced the old question rail; the shell's Market panel and Alert box now show fixture data (mockShell), the cards show each answer's facts (card fit).
- `t610-live-chart-layout` live-chart-1366x768 / 1673x908 and live-chart-option-pair-1366x768 / 1673x908: the Charts page sits on the one layout (KPI strip, picker rail, Market panel and Alert box on fixture data from `support/chart-fixtures`).
- `t640-market-insight-drawers` chain-1280 / 1673 and confluence-1280 / 1673: the drawer is the shared 45 % drawer left of the right rail (was a 1,100 px overlay); the content is unchanged.
- `t1309-sparse-pair-sync` t1309-sparse-pair-1366 / 1568: the pair of chart panes is sized by the one layout (640 x 438 instead of 564 x 482); the alignment checks of the spec are unchanged.
- `t1324-standalone-link` t1324-desk-shell-1366 / 1920: the framed Desk sits under the one-layout header.
- `session-research-tools` session-research-tools-1366x768 / 1673x908: the System page on the one layout (research scans open from the Nightly jobs card in the drawer); the capture now steps the paused clock until the Market panel and Alert box have answered.

T-1432 (Options Rules · Reference labels): the rule table's labels are one line each (ellipsis plus the full text in the title), asserted in `t1432-rules-table-labels`.
T-1439 (Options first paint): KPI strip and OI ladder come from the OI read alone; the chain, decision and smart-money reads start once OI has answered. Mocked slow relay (OI 0.5 s, ATM 1.8 s): ladder 1,967 ms before, 956 ms after (`t1439-options-first-paint`).
Options cards (card fit): the Change in OI, Liquidity and cost, "<index> today" and Rules · Reference cards show the answer's facts and one small visual; each question's whole view is the card's drawer (click the title). Replaced check: "the full view is visible inside the card" is now "the card shows the facts, the drawer shows the view" in t895 / t898 / t608 / t773 / t832 / t640 / t1394-options.

## 23 Oct 2026 evening: baselines re-taken on the one-layout UI (cards grow before they scroll, T-1445 no ticking ages)

Linux Chromium, fixture data only, fixed clock; each PNG was opened and only the intended regions differ. One line per spec:

- `phone-data-first` dashboard-phone-data-first: the one-layout phone page (header with "Updated 11:41", KPI row, bottom alert bar); card ages read "STALE · 4 h" (coarse words, no seconds).
- `t1085-system-service-labels` t1085-service-labels-and-reasons: the services are System › Health cards in the one layout (the old services block is gone).
- `t1100-light-theme` light dashboard / insight / system / trades at 1366x768: the light palette on the one-layout pages (header with page tabs, KPI strip, Market panel and Alert box rail).
- `t1324-standalone-link` t1324-desk-shell-1366 and -1920: the Desk framed under the one header (page tabs, "Updated" stamp, rail).
- `t1329-ai-status` t1329-ai-loaded, -idle, -unavailable: System › AI cards after T-1445 (a fresh KPI shows no ticking age) and grow-to-fill.
- `t452-layout-audit` chart-phone-status: Charts on the phone in the one layout (KPI row, header "Updated").
- `t629-one-screen-pages` system-page, market-news and development-board one-screen: the three screens on the one layout; short cards take the rows their content needs instead of scrolling.
- `session-research-tools` 1366x768 and 1673x908: System › Health with the research-scans drawer; the spec now steps its paused clock until the shell's refused first reads settle (it used to time out waiting for the Market panel and the Alert box).

- `t629-one-screen-pages` market-news-one-screen (re-taken again, 23 Oct 20:40): News story cards became compact rows, many per card, with a `+n more` line to the drawer.

## 23 Oct 2026 night: Trades trade file (T-1472) and Dashboard index cards, baselines re-taken

Linux Chromium, fixture data only, fixed clock; each PNG was opened. One line per spec:

- `t607-personal-trades-fit` personal-trades-v2-1366x768 / 1673x908: T-1472 - Targets & stop and the result card share the first row, the ladder is one line per level with position and per-lot rupees and fills its card, "How the money is counted" is three short facts (the rest in its drawer); T-1445 ages.
- `t757-broker-risk` broker-risk-390: same "Your plan and GTT" card, its text moved by a sub-pixel because the Targets & stop card above it changed height (T-1472).
- `t552-dashboard-single-screen` dashboard-v2-1366x768 / 1673x908, `t1087-main-text-token` dashboard-1366x768, `t1100-light-theme` t1100-light-dashboard-1366x768: the NIFTY 50 / NIFTY BANK today cards declare two rows (no 141 -> 290 px jump while reading) and their day line fills the card; T-1445 ages (fresh = no chip).
- `t1057-shared-palette` portfolio-1366x768 / 1673x908, `t595-portfolio-single-screen` portfolio-1366x768 / 1673x908: Holdings after T-1445 (no "0 s" chips) and the measured card heights (the Kite holdings card overflowing its two rows by a few px takes a third row at 1673, Insights below it).
- `t1087-main-text-token` insight-1366x768, `t1100-light-theme` t1100-light-insight-1366x768, `t608-market-insight-layout` market-insight-v2-1366x768 / 1673x908: Options after T-1445 (fresh = no age chip) and the measured card heights.
- `t610-live-chart-layout` live-chart-1366x768 / 1673x908 and live-chart-option-pair-1366x768: Charts after T-1445 (the KPI "0 s" chips are gone).
- `t757-broker-risk` broker-risk-1920: same "Your plan and GTT" content; at 1920 the grid grows the card into the free rows below it (T-1394 grow-to-fill), so the element is taller.
- Re-taken again on the merged build with T-1473 plain words and the Desk risk facts (text changes on purpose: e.g. "name match" -> "mentions NIFTY", file names -> what they hold, the stop's rupees per lot in the Desk header and Levels card): `t607` personal-trades-v2-1366x768 / 1673x908, `t608` market-insight-v2-1366x768 / 1673x908, `t1087` insight-1366x768, `t1100` t1100-light-insight-1366x768, `t640-market-insight-drawers` chain and confluence 1280 / 1673, `t757` broker-risk-390 / 1920, `t758` broker-desk-1366 / 1920 / 390, `t1085-system-service-labels` t1085-service-labels-and-reasons, `t629-one-screen-pages` market-news-one-screen-1366x768.
- `t758-desk-data` broker-desk-1366 / 1920 / 390: the Desk case after the owner's 23 Oct order (Levels card first: AVG, current stop, your GTT apart; T-1311 MIA levels, T1 no longer taken from the GTT), T-1445 (no age chip) and the header with page tabs and "Updated".

## 23 Oct 2026 night: no inner scrollbar in a collapsed card (T-1513), baselines re-taken

The rule (lib/ui-core/card-scroll.js, web CardGrid, Desk case cards, ui-grid.js twin): a collapsed card never scrolls inside;
a card that cuts content fades its last line and shows "more" (Show details: the whole card in the drawer). Headless
Chromium hides scrollbars, so the old captures never showed the inner scrollbars the owner saw; the new ones differ only in
the faded last line and the "more" word on the cards that cut content. Linux Chromium, fixture data only, fixed clock;
each PNG was opened and compared with its old one:

- `t552-dashboard-single-screen` dashboard-v2-1366x768 / 1673x908, `t1087-main-text-token` dashboard-1366x768: Sectors,
  Biggest moves, the heatmap and To approve fade at the cut and show "more" (they scrolled inside).
- `t608-market-insight-layout` market-insight-v2-1366x768 / 1673x908, `t1087-main-text-token` insight-1366x768,
  `t1100-light-theme` t1100-light-insight-1366x768: the Options cards that cut content (Change in OI, Liquidity and cost,
  "<index> today", Rules · Reference, Charts, tables, other indices) fade and show "more".
- `t595-portfolio-single-screen` portfolio-1366x768, `t1057-shared-palette` portfolio-1366x768 / 1673x908: Holdings'
  Kite holdings / Portfolio summary cards fade and show "more".
- `t629-one-screen-pages` system-page-one-screen-1366x768: System › Health's Jobs card fades and shows "more".
- `t757-broker-risk` broker-risk-1366: "Your plan and GTT" shows "more" beside its GTT ON chip; its time facts are in the drawer.

T-1512 (owner 23 Oct 22:20, card details read like a dump) refreshes the three `t758-desk-data` Desk fixture baselines: the
case card facts are in the normal proportional font as phrases in words (no monospace "·" dumps, no capitals such as
UNKNOWN), the collapsed My trade card shows its key facts, and the Levels card shows the rupees per lot muted beside the price.

- `broker-desk-1366-linux.png` and `broker-desk-1920-linux.png`: My trade reads "Bought 2 (1 lot) at 10.00", "SL 8.00, Target 12.00, qty 2"; Risk is "Risk for 1 lot"; "Context: not available".
- `broker-desk-390-linux.png`: the phone boxes read "Unknown: no stop at entry", "None set" and "SL 8.00, Target 12.00, qty 2" in the normal font.

## 23 Oct 2026 late: live findings on f314c097 (popovers, page shift, clipped text), baselines re-taken

Linux Chromium, fixture data only, fixed clock; each diff and new PNG was opened and only the intended region changed.
The findings' own specs: `live-23oct-popovers`, `live-23oct-page-shift`, `live-23oct-data-fixes`, `live-23oct-clipped-text`.

- `t607-personal-trades-fit` personal-trades-v2-1366x768 / 1673x908, `t1018-trades-tab` performance-tab-1366x768 / 1673x908,
  `t1019-ui` performance-columns-1366x768 / 1673x908, `t1100-light-theme` t1100-light-trades-1366x768: the Reconcile pill is
  no longer cut in its 160 px slot ("Reconcile: UNAVAIL…" -> "Reconcile: UNAVAILABLE"); the fills-synced pill after it moves right.
- `t629-one-screen-pages` market-news-one-screen-1366x768: a pinned story row has no "Pinned" chip of its own (its card is
  titled "Pinned · 2"), so the date is never pushed off the row.
- `t1329-ai-status` t1329-ai-loaded: the AI KPI value "Ready" is whole; its change words ("SIMULATED local model") give way
  with an ellipsis instead (a KPI value is never cut, lib/ui-core/ui.css .ui-kpi-value).

T-1510 (owner 23 Oct: one paired chart, synced timeframe / window / levels, simpler controls, the Desk list on Charts)
re-takes seven fixture baselines, last, after the code and the behaviour tests were final. Each old / new pair was
inspected; only fixture data is shown.

- `t610-live-chart-layout` live-chart-1366x768 and live-chart-1673x908: the default trade now shows its NIFTY 50
  underlying pane on top of the premium chart (always paired), the toolbar is timeframe + six switches + More, the
  rail is the Desk list (My trades, Decide now, Waiting for entry ...) under the symbol search, and the rule levels
  read MIA ... / your fills YOUR ... (no "MY").
- `t610-live-chart-layout` live-chart-option-pair-1366x768 and -1673x908: the idea opens from the Desk list on its
  option (main chart, below) with the index on top; both panes share bar times, window and price-axis width.
- `t452-layout-audit` chart-phone-status: the phone toolbar wraps the six switches under the timeframe; More replaces
  the Range select and the Indicators / Levels / Show menus; the symbol search sits beside the indices.
- `t1309-sparse-pair-sync` t1309-sparse-pair-1366 and -1568: the underlying pane is on top and the option below
  (was the reverse), each title names its price unit, the sparse option carries the same bar times as the index.

T-1561 (the fail-closed release gate on the merged UI) re-takes five System baselines, last, after the header and Kite
card fixes and their behaviour tests (t1394-shell, t1394-system, t1515) passed. Linux Chromium on a clean copy of the
commit with the gate's node_modules, fixture data only, fixed clock; each diff showed only the regions below.

- `t629-one-screen-pages` system-page-one-screen-1366x768 and development-board-one-screen-1366x768,
  `t1100-light-theme` t1100-light-system-1366x768, `session-research-tools` session-research-tools-1366x768 and
  -1673x908: System's seven header tabs (Storage added by T-1516) no longer overflow the 1366 header: the page links and
  tabs draw with tighter side padding on a page with 7+ tabs, so "AI" and "Dev board" are visible again (before: cut).
- the same, except the Dev board (System › Health only): the Kite card's "Start-of-day cash" line keeps two lines from the first paint, so
  the links under it sit a few px lower and no longer jump when the risk-budget answer arrives (t1394-system CLS).

## 24 Oct 2026: System › Health Restart… (T-1519), baseline re-taken

Linux Chromium, fixture data only, fixed clock; the new PNG and its diff against develop's (T-1561 header and Kite card) were opened:

- `t629-one-screen-pages` system-page-one-screen-1366x768: the failing service cards of the fixture (Market data WARN, Jobs WARN, Web FAULT) carry a red `Restart…` button beside their state chip (T-1519, owner 23 Oct: a failing service gets restart details or a button). Nothing else changed.

T-1576 / T-1577 (lead decision 24 Oct, last web gate failure: t595 Holdings at 1673 had a 13.6 % empty band) re-takes 38
fixture baselines, last, after the code and the behaviour tests (t1576-page-help-rail, t595, t1394-trades, global-alerts)
were final. Two shared changes reach almost every capture: the floating page "?" over the bottom-right of every page is
gone (the page explanation is now "About this page" in the right rail foot beside "Checked HH:MM", so the rail's foot
line changes on every desktop capture), and the 56 px every template page reserved under its cards for that button is
gone (cards grow by 56 px at the bottom; a scrolled phone page sits 56 px higher). Linux Chromium on a disposable copy of
the merged commit, fixture data only, fixed clock; each old / new diff was checked to touch only those regions, except
the two Portfolio pairs below.

- `t595-portfolio-single-screen` portfolio-1366x768 and -1673x908, `t1057-shared-palette` portfolio-1366x768 and
  -1673x908: with nothing imported, Imported list, Insights and Portfolio summary take one row each; at 1673 the Kite
  holdings card spans all four rows with a larger allocation chart beside its legend; at 1366 cash joins the holding
  cards and Insights has its own card (was in "More (1)", with a blank cell under it). The summary is one sentence
  ("Totals appear after you add or upload holdings.", was "Portfolio summary" three times); Insights says "in the
  Imported list" (was "in the Holdings view"). Rail foot as above.
- `t552-dashboard-single-screen` dashboard-v2-1366x768 and -1673x908, `t1087-main-text-token` dashboard-1366x768 and
  insight-1366x768, `t608-market-insight-layout` market-insight-v2-1366x768 and -1673x908, `t1100-light-theme`
  t1100-light-dashboard, -insight, -system and -trades 1366x768, `t607-personal-trades-fit` personal-trades-v2-1366x768
  and -1673x908, `t629-one-screen-pages` system-page-, development-board- and market-news-one-screen-1366x768,
  `session-research-tools` session-research-tools-1366x768 and -1673x908, `t1329-ai-status` t1329-ai-idle, -loaded and
  -unavailable: the bottom cards are 56 px taller (no reserve), no floating "?", the rail foot shows "About this page".
- `t1018-trades-tab` performance-tab-1366x768 and -1673x908, `t1019-ui` performance-columns-1366x768 and -1673x908,
  `t610-live-chart-layout` live-chart-1366x768, -1673x908, live-chart-option-pair-1366x768 and -1673x908: no floating
  "?" over the page's bottom-right; the rail foot shows "About this page".
- `t1018-trades-tab` performance-tab-390x844, `t1019-ui` performance-columns-390x844: the phone page has no 56 px band
  at its end, so the scrolled view shows the list 56 px higher; the "?" over the Alerts bar is gone.
- `phone-data-first` dashboard-phone-data-first, `t452-layout-audit` chart-phone-status: the "?" over the phone's
  Alerts bar is gone (on the phone the page explanation is in the Alerts sheet's foot).
- `t757-broker-risk` broker-risk-1366 and broker-risk-1920: the plan card is 14 / 42 px taller (the grid's rows share
  the 56 px the reserve used to take).

## 24 Oct 2026: Options charts tell the truth (T-1534), four Options baselines re-taken

Linux Chromium in an isolated copy of the commit, fixture data only, fixed clock; re-taken last, after the T-1534 behaviour
spec passed at 1366x768 and 1673x908. Each new PNG and its diff against the old one were opened; only these regions changed:

- `t608-market-insight-layout` market-insight-v2-1366x768 and -1673x908, `t1087-main-text-token` insight-1366x768,
  `t1100-light-theme` t1100-light-insight-1366x768: calls and puts take the act / dec identity colours instead of the
  up / down price colours (validated with the dataviz palette checker, both themes); the OI ladder's values sit in their
  own column and its legend shows swatches drawn like the bars (outlined = largest, hatched = runner-up; it wraps at
  1673); the change-in-OI bars grow from a zero line in each side's track; the build-up rows read "Calls 3 adding" /
  "Puts 1 adding, 1 cutting, 1 other" (no glyph code, no "ATM ±2 build-up" sub-line); the IV smile (1673 only) has
  y ticks and three strike labels. Nothing else moved.
### 24 Oct 2026: Charts list lanes follow the Desk's new lanes (T-1580)

- `t610-live-chart-layout` live-chart-1366x768, -1673x908, live-chart-option-pair-1366x768 and -1673x908: the Charts
  list mirrors the Desk's lanes (T-1510), and T-1580 (lead decision 24 Oct, merge 94e06a5b, commit 4bd00f8e) renamed
  them: "Decide now" is now "Ready to take", and "Take with care" (never folded, every card that needs a written reason)
  sits directly below it, so "Waiting for entry price" moves further down the left rail. Only the left rail's lane
  headings and rows changed; the chart panes, toolbar, side panel and header are pixel-identical. Linux Chromium on a
  disposable copy of the fix commit, fixture data only, fixed clock; the old/new diff was checked to touch only the rail.
### 24 Oct 2026: Dashboard visuals finished (T-1536), two Dashboard baselines re-taken

- `t552-dashboard-single-screen` dashboard-v2-1366x768 and -1673x908: the index day lines end in a dot with the line's
  last five-minute close (25,179.3 / 56,407.2; not the live price, which stays in the Market panel); the range bar under
  them has a one-line key (low · prev close · open · now · high); the heatmap has a one-line colour key (−2 % … 0 … +2 %,
  full colour at ±2 % or more), so its tiles start one key line lower; the breadth bar has a 2 px gap between its
  segments. Linux Chromium on a disposable copy of the worktree, fixture data only, fixed clock; the new and old images
  were opened side by side and only these regions changed.
- Re-taken again after merging develop (24 Oct): develop's own T-1562 card-head rule moved the panel footer's
  "About this page" button at 1366x768 (develop alone fails this baseline by that region only); nothing else changed.

### 24 Oct 2026: chart colours from the UI tokens (T-1486), six chart baselines re-taken

Linux Chromium in a disposable copy of the change, fixture data only, fixed clock. Old and new images were opened side by
side; only line colours on the chart canvases changed, no layout moved:

- `t610-live-chart-layout` live-chart-1366x768, -1673x908, live-chart-option-pair-1366x768 and -1673x908,
  `t1309-sparse-pair-sync` t1309-sparse-pair-1366 and -1568: market levels (PDH/PDL, OR, swing, 20D/52W) are one
  neutral grey (`lineStrong`) told apart by dash pattern and name instead of six hues; the default indicators use the
  `act` / `dec` / `muted` / `lineStrong` tones at 1 px (VWAP was a 2 px yellow line); idea entry is `dec`; the session
  divider marker is `faint`, not the up-candle blue. Candles, your trade lines, labels and every panel are unchanged.

### 24 Oct 2026: release-gate leftovers on develop ed31fa29 (gate 5ea53ab9 follow-up), 22 baselines re-taken

Linux Chromium 1194 (Playwright 1.56.1) in a disposable `git archive` copy of the merged worktree, fixture data only,
fixed clock, 2 workers at low load, `--update-snapshots=changed` (exactly these 23 files changed). Each old/new pair was
compared region by region (a script lists every differing pixel outside the allowed region) before the retake:

- Rail footer only (T-1616, bf77d00d: "Checked" now fills the rail foot, so "About this page" sits at the right edge
  instead of after the text; 300-330 px in the bottom-right 280x32 corner, nothing else): `session-research-tools`
  1366x768 and 1673x908, `t1100-light-theme` dashboard / trades / system 1366x768, `t610-live-chart-layout`
  live-chart-1366x768 and live-chart-option-pair-1366x768, `t629-one-screen-pages` market-news 1366x768 (system-page:
  develop's own T-1623 / T-1624 re-take below, which already has the moved button, was kept at the merge).
- Options (T-1609, 87c4a69a; plus that footer): `t608-market-insight-layout` market-insight-v2 1366x768 and 1673x908,
  `t1087-main-text-token` insight-1366x768: the "Change in open interest today" card puts its facts and the ATM +-2
  rows side by side with a one-line key, and the ladder's "spot" label sits beside the strike column, off the CE value.
  `t1100-light-theme` insight-1366x768 also has the Near-the-money card's intended four fixed rows while the ATM +-2
  read is unavailable (793d7540, CLS 0; the state is the first row's value with its full text in the tooltip).
- Dashboard (T-1536, 350e5956): `t1087-main-text-token` dashboard-1366x768 has the heatmap's one-line colour key (plus
  the footer); `phone-data-first` dashboard-phone-data-first has the range bar's one-line key under each index day line.
- Trades (T-1479, e86a0049 / 558a4c0f: the contract name is never cut, so the selected list card wraps it to two lines
  and the rows below move down; plus the footer): `t1019-ui` performance-columns 390x844, 1366x768, 1673x908.
- `t757-broker-risk` 390 / 1366 / 1920: the "Your plan and GTT" card's text is identical; only its height (1366: 147 ->
  145 px, 1920: 691 -> 685 px, the grid row) and sub-pixel text position changed, because the trade file's other cards
  changed with T-1479 (full name in the head) and T-1537 (d16fc2e5, one price unit per ladder column).
- Development board (T-1625, f7c2038a; plus the footer): `t629-one-screen-pages` development-board-one-screen-1366x768
  says "date unknown" instead of "no dates" for tickets without a recorded status day; the longer chip wraps under
  the Blocked / area chips in the "Being built now" cards, so that column shows one card fewer.
- `t1085-system-service-labels` t1085-service-labels-and-reasons: restored, not new. The new file is byte-identical to the
  image before 9095f979; the T-1562 re-take (1 px shorter, 425x344) was not reproducible: the gate on 5ea53ab9 and this
  run both render 425x345 (6 runs alone, repeat-each, same result), so that re-take came from a different environment.

### 24 Oct 2026: the rail's data word fits its slot (T-1624) and System health tiles agree with the cards (T-1623)

- `t452-layout-audit` chart-phone-status (T-1624): the status row's data word read "Data: stre" (cut) for a stopped Kite
  stream; it now reads "No feed", whole (full words in its tooltip). Nothing else moved.
- `t629-one-screen-pages` system-page-one-screen-1366x768 (T-1623 + T-1624): the rail's "Data: st…" is now "No feed";
  the Overall tile names the slow part ("Market data", was "1 part slow"); the Nightly jobs tile is amber like the Jobs
  card's WARN (was green beside it) and the Nightly jobs card carries the same WARN chip. Cards, sizes and the other
  tiles are unchanged. The old image passes on the base 404ecbcc. Re-taken after merging develop 39f94a73: develop's
  T-1562 card-head rule moved the panel footer's "About this page" button (410 px, that region only). The t452
  /development audit, t1087, t1100, t608, t629 Development / News and phone-data-first images fail on develop alone
  too (not touched here).

### 24 Oct 2026: pages no longer move while they load (T-1648), three baselines re-taken

- `t452-layout-audit` chart-phone-status: the two thin pane separator lines low in the empty chart are gone. The
  indicator panes (RSI, ATR, ADX) used to start at a full share of the chart height and collapse on the first paint
  (that collapse moved the chart's rows and time axis on load, part of the Charts CLS 0.141 of the 387f5b60 smoke); they
  now start at the share the first paint gives them. Nothing else in the image changed.
- `t758-desk-data` broker-desk-1366 / broker-desk-1920 (framed Desk v2 case card): the Desk's tools line (Desk | Review,
  Live, Updated, ?) now keeps its usual full width from the first paint, so Desk | Review and Live sit ~90 px further
  left; before, each late part (TEST data, Updated, the Tour chip) pushed them left on load. Only that line moved.

### 24 Oct 2026: release gate 314934df, System baseline re-taken for T-1473

- `t629-one-screen-pages` system-page-one-screen-1366x768: the diff is only the two service cards whose fixture
  (support/ops-board-fixture.ts, T-1473) now has no request latency, as live: Live signals' line "p95 180 ms" is now
  the plain service name "live signal recorder", and Jobs' line is "nightly job scheduler" with p50 / p95 shown as
  "—" instead of 42 ms / 180 ms. Region-checked (actual, expected and diff images); nothing else in the image changed.

### 24 Oct 2026: one drawer in the app (T-1666), four Options drawer baselines re-taken

- `t640-market-insight-drawers` chain-1280 / chain-1673 / confluence-1280 / confluence-1673: owner 24 Oct 09:42, a
  drawer opened inside a drawer hid the data behind it. The Options chart and table drawers are no longer their own
  overlay (own head with "Close chart", a 60 % dim over the page) but the app's one drawer (`components/ui/Drawer.tsx`):
  the head is the shared one ("Close · Esc", the source line "from ... · Reference only. Kite-derived." in plain weight
  beside the title) and the width is the shared wide size, 80 % of the page area, so a column of the page stays
  readable beside it (800 px instead of 1,000 at 1280; 1,083 instead of 1,100 at 1673). The tables inside are
  unchanged and still fit without a sideways scroller (the spec's own check). Linux Chromium in a disposable copy of
  the worktree, fixture data only, fixed clock; old and new images opened side by side, only the head and the width
  changed. No other baseline changed (the page drawers keep their look).
