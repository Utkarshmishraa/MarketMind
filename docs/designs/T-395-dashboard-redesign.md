# T-395: Dashboard redesign, "the market at a glance"

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.
Canvas: `docs/designs/canvases/dashboard/` (`Main`, `Phone`, `States`, `Teaching`). Uses T-393 tokens and components,
the T-394 shell, and the lessons of the T-389/391/392 trader reviews. DEMO data.

## 0. Summary

1. **One question per region**, read in order:
   - "What is the market doing?" (the KPI line and indices);
   - "What is moving?" (the heatmap band, movers, sectors);
   - "What needs me?" (a desk summary with a link; no decisions here).
2. **No duplicated decision surfaces.** The research rail ("Buy research / Sell research", age-based "DO NOT CHASE")
   becomes **From the desk**. It shows your day, open risk, the counts that need you, and the top ideas to approve
   with their premium vs entry and the CHASE chip (the same rule as the desk). Approve and Reject stay on the desk.
3. **One figure per fact.** Breadth is one figure for the whole app, with its universe (A-8). The system-health dots
   move to the shell strip (T-394). The data-source strip moves to Settings → Market data sources (T-192 was dropped).
4. **Phase-aware.**
   - Pre-open: gap, VIX, the ban-list date and count, expiries with holiday shifts, events, Kite login.
   - In session: the band.
   - After close: values are labelled "last session close · date · F&O 15:40". The hard-coded 15:30 and 15:25 are
     replaced by the session schedule.
5. **Charts:** none. The heatmap is a grid of tiles with the sign and % printed. It is a ranked table in tile form,
   not a chart, at 28% of the screen height (T-385). Company research opens in a drawer with "Open in Live chart" (Q2).

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | The heatmap used ~75% of the screen (fixed at 28% in T-385, IN REVIEW) | `CURRENT_STATE.md:40`; `Dashboard.module.css:358` |
| P2 | "Buy research / Sell research" and "N buy · N sell" read as calls; "DO NOT CHASE" is decided by age, not by premium | `ResearchRail.jsx`, `KpiStrip.jsx`; trader review 7 Oct item 7 |
| P3 | Breadth shown twice with different values; a hover card covers the header after load; truncated research caveats | `04-ui-ux.md` A-8, A-9, A-11 |
| P4 | 15:30 / 15:25 hard-coded as the session end | `SignalHeatmapDashboard.jsx:31`, `KpiStrip.jsx:37`, `IndexStrip.jsx:29`; T-360 |
| P5 | No positions: the trader's own day is a single figure elsewhere (A-7) | `04-ui-ux.md:88` |
| P6 | System status dots and a data-source selector compete with the market content | `KpiStrip.jsx` System; `DataSourceSelector` (T-192 DROPPED) |
| P7 | Phone hides every hover card, so the details are lost | `Dashboard.module.css` at 700 px |

## 2. Jobs by phase

| Phase | Job | First |
|---|---|---|
| 09:00-09:15 | gap, VIX, ban list, expiries, events, Kite login | "Pre-open · before you trade" card |
| 09:15-09:30 | the opening move, without chasing | indices and movers; the desk counts are still quiet |
| In session | what moves; anything that needs me | heatmap band, movers, From the desk |
| After close | how the day ended | last-close labels with the date |

## 3. Layout

```
1366x768
┌ strip (shell) ───────────────────────────────────────────────────────────────────────────────────────┐
│ KPI line: NIFTY · India VIX · Breadth · Best/worst sector · Your day · Needs you   (each with why?)  │
├──────────────── Indices (5/12) ────────────┬────────────── Heatmap band 28 vh (7/12) ─────────────────┤
│ Index | Last | Chg | Chg % | Day range bar │ [By sector | By move] tiles: symbol + signed %         │
├──────── Movers ─────────┬──────── From the desk ────────┬──────── Sectors · breadth ────────────────┤
│ Rising | Falling        │ your day · open risk · needs you│ breadth (49 quoted) · best · worst · table│
└─────────────────────────┴─────────────────────────────────┴──────────────────────────────────────────┘
Company research: drawer (price + age, change, cited sources, "Open in Live chart", AIAD follow-up this PC only)
```

1920x1080: the same regions with more rows visible. Phone 390x844: KPIs 2 x 2, then tabs Indices / Movers / Desk;
the heatmap and research stay on the PC.

## 4. Elements and data

| Region | Content | Source | Cadence |
|---|---|---|---|
| KPI line | NIFTY (last, change vs the previous close, age); India VIX (context only, D-005); breadth (advancing/declining, n quoted); best/worst sector (equal-weighted); your day (realised net, open gross: Personal trades); needs you (desk counts) | `/api/market/indices`, constituents quotes, Tracker day, `/monitor` counts | 60 s, paused while hidden (kept) |
| Indices | Index, Last, Chg, Chg %, day-range bar with the previous-close marker; click loads the heatmap; INDIA VIX last row | `/api/broker/kite/dashboard/quotes` | 60 s |
| Heatmap band | companies of the selected index, by sector or by move; tile = symbol + signed %; tint = size and direction (blue/orange) | constituents + quotes | 60 s, batches of 50 |
| Movers | Rising / Falling, top 6, Symbol, Chg %, Sector | quotes | with the heatmap |
| From the desk | your day, open risk (T-400 rule: UNKNOWN when a stop is missing), needs you, top ideas to approve with premium vs entry, age and CHASE | `/monitor` summary, `/inbox` queue summary | with the shell status |
| Sectors | the sector table (avg %, n) | derived | — |
| Company research drawer | price and age, change, index, cited research summary with sources, "Open in Live chart", AIAD link (this PC only) | `/api/knowledge/ask` on open | on demand |

## 5. States

Quotes stale (all prices grey "as of"), Kite not logged in (membership only, never a substitute list), index without a
verified list (button disabled with the reason), scan running (progress in the desk card), after close (last-close
labels), spot frozen 15:15-15:35 (index levels greyed "frozen"), holiday (next session date), phone read-only. See
`States.dc.html`.

## 6. Teaching

"why?" on every KPI. For example, breadth: "Advancing vs declining NIFTY 50 constituents with a live quote (49 of 50
quoted). One figure for the whole app." The glossary covers India VIX (context only), breadth, previous close,
day range, and the heatmap colour ("a move, not a signal"). A 4-step tour. Learn mode OFF by default in session.

## 7. Honest wording

| Today | Instead |
|---|---|
| "Buy research / Sell research", "N buy · N sell" | From the desk: "3 to decide" with premium vs entry and CHASE |
| "DO NOT CHASE" by age | CHASE when the ask is above entry by more than `max_premium_chase_percent` (10) |
| "Session hours" from the weekday clock with 15:30 | the phase from the exchange calendar (shell) |
| "Elevated / Low" VIX words | the number, its change, "context only (D-005)" |
| "Recorded entry / Stop / Target" on research hover | on the desk only, with points, ₹/lot and R |

## 8. Performance budget

Polls unchanged at 60 s and paused while hidden; the shell status replaces the separate `/health` poll. The heatmap
quotes stay in batches of 50 with one request per batch per minute. The drawer loads research only on open. CLS 0:
tiles have a fixed height, and rows are patched in place.

## 9. Mapping (nothing dropped)

| Today | New place |
|---|---|
| Header title, purpose | shell page name; tour |
| Pills Test mode, Quotes offline, Last close, Quotes stale, session phase | shell strip and banner; States |
| Scan button "Run research scan", "Refresh research" | From the desk card ("Run research scan"); shell refresh |
| KPI VIX, Breadth, Sectors, Research, System | KPI line (Research → Needs you; System → shell strip) |
| Scan progress / error | From the desk card |
| Data sources strip + Change table | Settings → Market data sources |
| Heatmap index buttons, More indices, sector filter, Group by sector, Rank by move, notices, tiles, hover | heatmap band (hover detail → tile `aria-label` and the research drawer) |
| Indices table (+ hover details) | Indices card (hover → the drawer on click) |
| Top movers | Movers card |
| Research rail (Stocks/F&O, lists, labels, hover levels) | From the desk card + the desk |
| Company research dialog | the research drawer |

## 10. Trader's checklist

- **Decide in 10 seconds?** The dashboard decides nothing. It routes: "Needs you · 1 critical · 3 to decide" links to the desk.
- **Ages together with values?** Yes. Kite age in the strip, and "last close" labels after hours.
- **Certainty or advice?** Removed ("buy/sell research", age-based "do not chase").
- **09:16:** the opening-phase pill; the movers caveat.
- **15:20 on expiry Tuesday:** index values greyed "frozen"; the desk card shows the time exits.
- **Kite stale:** everything greys with "as of".

## 11. Open questions (5)

1. Is the heatmap band acceptable as a tile table shown by default, or should it also open on request, like a chart?
2. Should company research open in a drawer here, or route to Live chart with the research beside it?
3. Keep the "Run research scan" button on the dashboard, or only on the desk?
4. Which index should the heatmap open with: NIFTY 50 always, or the last one chosen?
5. Should "Your day" here show only the realised and open figures, or also the T-400 daily budget used?

## 12. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-395.1 | KPI line with why; Research → Needs you; System → shell | `components/dashboard/KpiStrip.jsx` | no buy/sell counts; one breadth source | vitest |
| T-395.2 | From the desk card replacing the research rail | new `components/dashboard/DeskSummary.jsx`; `ResearchRail.jsx` removed | CHASE uses the config limit | vitest |
| T-395.3 | Phase from the shell; remove the 15:30 / 15:25 literals | `SignalHeatmapDashboard.jsx`, `KpiStrip.jsx`, `IndexStrip.jsx` | grep finds no 15:30 / 930 literal | vitest + grep |
| T-395.4 | Pre-open card | new `PreOpenCard.jsx` | gap, VIX, ban-list date, expiries with holiday shift, events, Kite login | vitest |
| T-395.5 | Research drawer instead of the dialog | `MarketResearchPanel.jsx` | Esc closes; Live chart link | vitest |
| T-395.6 | Data-source selector moved to Settings *Codex* | `SignalHeatmapDashboard.jsx`, `app/settings/page.jsx` | not on the dashboard | vitest |
| T-395.7 | Phone tabs | CSS | 390x844: no horizontal scroll | e2e |
