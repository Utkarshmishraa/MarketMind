# 17 - Orchestrator page density audit (T-338, user request 6 Oct 2026)

Method: headless Chromium, real dashboard files against combined e2e mocks (harness in `evidence/private/ui-review/density/harness.cjs`, gitignored). Screenshots (same folder): `before-d-fold.png`, `before-d-full.png`, `before-m-fold.png`, `before-m-full.png`, `after-*` likewise. Mock data is SIMULATED; Triggered tab only (Evidence/Operations/Replay are other tabs).

## Problems found (before)
1. Scanner open by default: two 15-row tables added ~900 px; the page was 2225 px tall at 1366x768, most of it low-priority.
2. Top bar at 1366: the NIFTY price was clipped to "24" (tabs/badges won the space); the countdown and two "NO DATA YET" pills used ~170 px.
3. Active trades (the thing to look at first) had the same visual weight as every other card.
4. Observed-signals summary wrapped its OK badge onto a second line (wasted row).
5. Phone: engine strip wrapped to four lines (~140 px); Active trades sat below the game plan; page 2565 px tall.
6. Right column below the chart is empty on wide screens (chart dock is sticky by design, so not a defect).
7. Numbers: tabular figures were set only in some panels.

## Changes (CSS-first, all ids/selectors kept)
Spacing scale (`--sp-1..5`), tabular numerals globally, accent rail on Active trades, scanner collapsed by default (counts stay in the summary) and its lists capped at 300 px with internal scroll, top bar keeps the NIFTY quote whole (countdown and provider status text hidden below 1500 px, dots remain, details in tooltip), engine strip single-line, phone: Active trades ordered first.

## Measured (1366x768 / 390x844)
| | before | after |
|---|---|---|
| page height desktop | 2225 px | 1225 px |
| table rows visible above fold desktop | 13 | 14 |
| NIFTY price in top bar | clipped | full, with change |
| page height phone | 2565 px | 2390 px |
| horizontal overflow | none | none |

## Not done (needs owner/other files)
Daily-loss-used in the sticky bar (no data source on this page; needs an Orchestrator field); a second grid column for the queue/alerts (those panels belong to ideas-view/alert-acks owned by other agents); Operations/Replay are already on separate tabs.
