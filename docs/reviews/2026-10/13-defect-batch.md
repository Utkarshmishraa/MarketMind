# 13 - Defect batch T-292 (client part) and chart/keyboard policy T-284 / T-283 (Athena client)

Scope of this note: the Athena client (`mia/athena/app/client`). Defect ids are from
`02-functional-acceptance.md` section FT. Outcome vocabulary: **closed with evidence**, **fixed now**,
**not mine** (lives in another service; listed for its owner, not verified by running it), **re-filed**.

## T-284 / A-13 / FT-16 - wheel hijack (fixed now)

Acceptance text (`04-ui-ux.md` A-13 and section 5): plain wheel never zooms and is never consumed; Ctrl/Cmd+wheel
zooms around the pointer; Shift+wheel pans; a click focuses the chart (2 px accent outline, chip "Chart focused ·
Esc to release"), after which plain wheel zooms; first-use hint at most 3 times. Same behaviour as the Orchestrator
dashboard `MIA_CHART` (`orchestrator/dashboard/index.html`).

- New `lib/chart-interaction.js` (`chartInteractionOptions`, `wireChartInteraction`), used by
  `components/holdings/CandleChart.jsx` (was `handleScale.mouseWheel:true`) and `app/chart/page.jsx` (library
  default = wheel zoom). These are the only two `createChart` calls in the client.
- CSS for the focus outline/chip appended to `app/globals.css`.
- Tests: `tests/chart-interaction.test.js` (10 cases: options forced, plain wheel not consumed, Ctrl/Cmd zoom,
  Shift pan, click-focus, Esc, outside click, 3 s leave, hint cap, cleanup).
- Not done: on-chart zoom buttons (not stated in section 5; Ctrl+wheel, `+`/`-` keys and pinch cover zoom).

## T-283 keyboard part (Athena client)

Implemented from the spec text only. Section 5 "Keyboard": `+`/`-` zoom, Left/Right pan (both only while the chart
is focused), `R` reset, Esc releases focus. Charts are reachable with Tab (`tabindex=0`) with a visible focus ring;
typing in inputs never pans. Not implemented because the sections 4.3 / 5 / 6.4 text does not state them for the
Athena client: skip link, Esc on dialogs, arrow keys on tables, `1..4` timeframe / `F` full screen / `U` /
`A` / `C` (these are Desk keys: the Orchestrator-dashboard lane). Global `:focus-visible` outlines already exist
(`app/globals.css`).

## T-292 per-id outcomes

| Id | Where | Outcome | Evidence / change |
|---|---|---|---|
| FT-24 | Athena `session_controller` recorder check | not mine | Python (`athena/app/ai`), test file `tests/test_session_controller.py`; not touched here |
| FT-29 | Insight 501 routes | not mine | `insight_data/signals_api.py` now exists in the tree (decision / smart-money shapes); owner confirms live. The client page `app/insight/page.jsx` is only an iframe |
| FT-31 | `/chat` redirect hard-coded to 127.0.0.1:3100 | fixed now | `lib/aiad.js` `aiadBaseFor(host)`; `app/chat/page.jsx` follows the Host header (explicit `NEXT_PUBLIC_AIAD_URL` wins; hostile hosts fall back to loopback). Test `tests/defect-batch.test.js`. The 292 px overflow of the AIAD page is AIAD (not mine); AIAD itself must be reachable over the LAN for the phone |
| FT-32 | mixed time formats | fixed now | `istStamp()` in `lib/ist-format.js` ("5 Oct 2026, 05:50 pm IST"); used by `BatchWorkspace.jsx` (zone was missing), `components/sections/PageFrame.tsx` (Settings header), `ResearchWorkspace.jsx` (Research lab saved time was raw ISO). Chart crosshair already used `istDateTimeLong` (closed). `ideas-view.js:321` is the dashboard (not mine) |
| FT-33 | Settings DB size in raw bytes | not mine | produced by Athena `domain_views.py:195` ("Database Size (bytes)") |
| FT-34 | parameter validation | not mine | Orchestrator / Athena API. `orchestrator/api.py` shows 422 guards on timeframe in the current tree; owner re-checks N-09..N-15 |
| FT-35 | unknown ticker analysis 4-8.6 s | not mine | Athena ticker analysis (Python) |
| FT-38 | Operations vs health for Insight | not mine | `orchestrator/operations.py` |
| FT-39 | no option-chain provider, FYERS label | not mine | `orchestrator/insight_options.py`, `providers.py` |
| FT-40 | personal event log raw enum names | fixed now (label) / re-filed (carried date) | `eventLabel()` humanises ("Personal opened", "Stop near"); tests updated (`personal-trades.test.js`, `personal-blotter.test.jsx`). Re-filed: show the date, not only `06:20`, for a carried position needs `components/personal/OpenPositionCard.jsx:85` (`fmtTime` -> `fmtDateTime`), which is outside this task's files |
| FT-41 | small text slips on dashboard cards | not mine | `orchestrator/dashboard/*` |
| FT-42 | "n 1 · T1 100%" backtest line | not mine | `orchestrator/dashboard/ideas-view.js` |
| FT-47 | replay ideas keep raw symbols | not mine | `market_contracts/kite_names.py` and `ideas-view.js` |
| FT-50 | ban-list text asks for a hand POST | closed with evidence | `orchestrator/batch_health.py` message now points to the "Load F&O ban list" panel; the panel exists (`components/BanListPanel.jsx`, rendered in `BatchWorkspace.jsx`; `lib/batch-health.js` `banListHint`; `tests/ban-list.test.jsx`, `tests/batch-health.test.js`) |
| FT-53 | equity ideas created at the 15:30 bar | not mine | `orchestrator/ideas/equity.py` |

## Verification

Client vitest run as `scripts/release-gate.sh` does (temp copy, linked `node_modules`): 260 passed, 1 failed.
The failure is `tests/web-access.test.js` ("same-site write to a proxied service carries the loopback origin"),
caused by another workstream's concurrent edit of `lib/web-access.mjs` / `middleware.js`; not touched here.
