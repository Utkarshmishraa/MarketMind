# The server UI patterns

Written by Claude for T-077 (R-056), 3 Oct 2026. It describes the code that shipped with T-075 and T-076. Codex owns the server UI lane, and new pages should follow these patterns. Change this guide when a pattern changes.

## 1. Page header: one line, content first

Use `components/ui/PageHeader.jsx` on every page. `PageFrame` already uses it.

```jsx
<PageHeader
  title="Market news"                                  // short noun, no "SERVER / ..." eyebrow
  meta="India & global · context, not trade calls"     // ≤ 1 line: freshness or a material caveat
  status={<StatusPill tone="warn">Quotes offline</StatusPill>}   // only real, current state
  actions={<IconButton icon="refresh" label="Refresh news" busy={refreshing} onClick={reload} />}
/>
```

- Do not add an eyebrow, a two-line subtitle, or a marketing sentence. Explanations belong in hover detail or `MetricHelp`.
- Keep safety caveats when they matter. Examples: "research only", "not a recommendation", "Local Ollama only", and third-party attribution such as Insight's.
- `meta` is hidden below 700px. Do not put the only copy of a critical warning there; use a `StatusPill` or an alert.

## 2. Actions are icons with labels

`components/ui/IconButton.jsx` + `components/ui/Icon.jsx` (inline SVG, no icon dependency).

- `label` is required. It becomes the accessible name and the hover/focus tooltip, and tests should find the control by it (`getByRole('button', {name: 'Refresh news'})`).
- Use `busy` for in-flight work: the icon spins and the button disables. Do not swap the label for a "Loading…" text button.
- An `href` that starts with `http` opens in a new tab safely. Any other `href` uses Next `Link`.
- Keep text buttons for primary form actions ("Run backtest", "Save review") and for segmented choices where the words carry the meaning (Stocks / F&O, index names).
- To add an icon, add a 24×24 stroke path to `PATHS` in `Icon.jsx`. Do not add an icon library.

## 3. Compact cards, details on hover

The dashboard pattern is in `components/dashboard/KpiRow.jsx` and `HoverCard.jsx`:

- A card shows **label → one value → one muted sub-line**, plus an optional mini visual such as a split bar, status dots or a range bar. If more is needed, it goes in the hover card.
- `useHoverCard()` gives each panel **one** floating card. Call `hover.bind(content)` on any element, and it works on hover and keyboard focus. Give non-button elements `tabIndex={0}` so keyboard users get the same detail.
- Hover cards are hidden on touch widths, so anything essential must also be reachable by tap. On the dashboard, tiles and movers open the research dialog.
- Use `HoverRows` for label/value pairs. End with a muted `<small>` caveat when the data could be misread, e.g. "movement only, not a recommendation".

## 4. Data honesty in dense UI

- Never colour stale or missing data as if it were live. Heatmap tiles fade stale quotes and mark them with `•`. Missing quotes get a hatched background and "no quote".
- Never substitute data. If membership is unsupported or Kite quotes fail, say so in the panel notice and show what is real, such as membership or the Insight index levels.
- Use source time, not fetch time. When the Insight feed sends an empty `timestamp`, the UI shows "Not supplied by source".
- Colour encodes movement only. Green/red heat is not buy/sell. Research setups keep their own lifecycle labels (WATCH · NOT ENTERED, OLD / UNTIMED · DO NOT CHASE).

## 5. Layout rules

- On desktop, a page fits one viewport and panels scroll internally (`min-height: 0` all the way down; `flex: 1` on the scroll area).
- **At narrow widths, switch scroll areas to `flex: none` with a `max-height`.** A `flex: 1` (zero-basis) child inside an auto-height column collapses to 0px. That bug hid the whole mobile heatmap during T-075.
- On mobile, primary content comes first. The dashboard reorders the heatmap/movers above the KPI cards with CSS `order`.
- Put new styles in a CSS module next to the component. CSS Modules reject bare attribute selectors, so scope them (`.dash [data-dir='up']`). The legacy globals in `globals.css` (e.g. `.viewport-layout .content-wrap main>header h1`) can outrank a single module class; the shared header uses a doubled class (`.pageHeader.pageHeader`) instead of `!important`.
- Use `font-variant-numeric: tabular-nums` wherever numbers line up.

## 6. Dashboard composition (reference implementation)

`components/SignalHeatmapDashboard.jsx` composes the dashboard from these parts:

| Part | File | Source |
|---|---|---|
| Index strip: levels, intraday range bar, VIX, breadth | `dashboard/IndexStrip.jsx` | Orchestrator `/api/providers/fyers/market/indices` (Insight NSE feed, works without Kite) |
| KPI cards: universe breadth, sector leaders, research, trades, news, system | `dashboard/KpiRow.jsx` | Kite quotes via Server, Orchestrator ideas/health, Server news |
| Heatmap: every company, grouped by sector or ranked, no pagination | `dashboard/Heatmap.jsx` | Server membership + Kite quotes |
| Top 10 rising / falling with proportional bars | `dashboard/Movers.jsx` | same |
| Research rail: Stocks / F&O | `dashboard/ResearchRail.jsx` | Orchestrator `/ideas/top?n=10` |
| Polling hooks | `dashboard/useDashboardData.js` | all of the above, paused while the tab is hidden |

## 7. Verification

- Fixture specs: `tests/e2e/dashboard-redesign.spec.ts`, `dashboard-index-selection.spec.ts`, `market-desk-readability.spec.ts`. Fixtures are SIMULATED and stay in tests.
- Run them against a running server: `UI_QA_BASE_URL=http://127.0.0.1:3000 npx playwright test -c playwright.verification.config.ts`.
- A dev server on any port other than 3000 cannot reach live backends, because Server and Orchestrator CORS only allow `:3000`. Only fixture specs are meaningful there.
- Look at the screenshots, not just the pass count. Truncated symbols, collapsed panels and duplicated header facts all passed DOM assertions during T-075.
