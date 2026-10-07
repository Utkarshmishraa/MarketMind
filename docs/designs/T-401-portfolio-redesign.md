# T-401: Portfolio redesign

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only. (T-400 is the risk and sizing design.)
Canvas: `docs/designs/canvases/portfolio/` (`Main`, `Phone`, `States`, `Teaching`). DEMO data.

## 0. Summary

1. **Two sources, never mixed.** **Kite holdings** are read-only, primary and carry their sync time. **My imported
   list** is kept in this browser and labelled "separate from Kite". Today the imported list is the main table and the
   Kite state is a banner (`lib/portfolio-broker.js`).
2. **Facts, not advice.** The following are removed (D-008, D-009, T-363):
   - "ADD AGGRESSIVELY / Buy now / EXIT / ROTATE OUT / BOOK N%";
   - "1-YEAR SCENARIO PROBABILITIES" (a fixed formula);
   - "RECOMMENDATION CONFIDENCE MODEL";
   - "AVERAGE: YES";
   - strategy win rates;
   - "Price Forecast BULLISH";
   - "institutional checks";
   - "⚡ AI" on a deterministic panel.

   What remains: weight, distance from your average, drawdown from the 52-week high, the results date, and sector.
   Analyst consensus is labelled third-party with its date.
3. **Summary in numbers:** invested, current, total P&L (₹ and %), day change, "in profit / in loss" as a **count**
   (not a "win rate"), the top-3 concentration and sector weights.
4. **Holding detail in a drawer**, facts first. The price chart is on request ("Open in Live chart"). Today the modal
   renders every section, including a 480 px chart and three Recharts panels, at once.
5. **Phone:** holdings as cards with P&L and quantity @ average; read-only.

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | Advice labels and certainty wording | `position_intelligence.py:730-748` labels; `StockAnalysisModal.jsx:196` scenario probabilities; `:765,779` win rate column (0% when missing); `page.jsx:1470` "% win rate" |
| P2 | Hard-coded probability formula fails T-371 ("no hard-coded probability in the repo") | `position_intelligence.py:609-626`; `BOARD.md:139` |
| P3 | The sizing defaults Rs 1,00,000 / 1% conflict with R-100 and T-400 | `StockDecisionPanel.jsx`; T-400 |
| P4 | The imported list (localStorage) is the main table; Kite holdings are a banner | inventory 8 Oct |
| P5 | The 1050 px minimum-width table scrolls sideways; the modal has fixed 9-12 px text | inventory; `17-ui-audit-athena.md:19` (tofu glyph in the empty state) |
| P6 | The SSE price stream is not paused while hidden; the market-hours check uses the browser clock with 15:30 | inventory; T-360 |

## 2. Layout

```
┌ strip: [Kite holdings | My imported list] · source note · prices age · Learn ──────────────────────┐
│ KPIs: Invested · Current value · Total P&L · Day change · In profit / in loss (count)              │
├ Holdings table (8/12): Instrument·sector | Qty | Avg ₹ | LTP ₹ | Invested ₹ | Current ₹ | P&L ₹ | % | Weight ┤
├ Concentration and sectors (4/12): top 3 = x% · in profit/in loss · sector weights                  │
└ Drawer: facts · third-party readings (labelled) · Open in Live chart ──────────────────────────────┘
```

## 3. Data

`GET /api/zerodha/holdings` (Kite, read-only), `GET /api/broker/kite/status`, live prices (60 s while the market is
open, from the **exchange calendar**, paused while hidden), and the SSE stream closed while hidden. `POST
/api/zerodha/portfolio/insights` is kept for the facts only, with the advice fields dropped. The drawer loads
`/api/tickers/{sym}/analysis` on open, facts only.

## 4. States

Kite not logged in, synced, unreadable; the imported list empty or loaded; market closed (prices with the session
date); live prices failed (cached with time); mutual funds skipped on import; phone. See `States.dc.html`.

## 5. Teaching

"why?" on weight, distance from average and drawdown. The glossary covers weight, drawdown from the high, average
cost, third-party consensus and "rule-based, unproven" technical readings. A 3-step tour.

## 6. Honest wording

| Today | Instead |
|---|---|
| ADD AGGRESSIVELY / Buy now / EXIT / ROTATE OUT / BUY CANDIDATE / BOOK PARTIAL | removed; facts only |
| 1-YEAR SCENARIO PROBABILITIES, RECOMMENDATION CONFIDENCE MODEL, Evidence agreement % | removed |
| Strategy scorecard Win Rate (0% when missing), StrategyPanel win rate | removed (D-008) |
| Price Forecast BULLISH | "Analyst consensus (third-party, as of date, n analysts)" |
| PORTFOLIO HEALTH: N% win rate | "In profit / in loss: 4 / 2" |
| "⚡ AI", "⚡ Run Insights" | "Facts", "Refresh facts" |
| Risk-based position size (Rs 1,00,000, 1%) | removed from Portfolio (sizing lives on the desk with T-400) |

## 7. Performance

Holdings table only (no per-row analysis on load). The drawer loads on demand. No chart until requested. Live prices
and SSE are paused while hidden.

## 8. Mapping (nothing dropped)

| Today | New place |
|---|---|
| Holdings tab: summary cards, toolbar (refresh, upload, add, filter, all/winners/losers, clear), broker banner, import messages, live-price message, status line, empty state, add form, table, footer | KPIs; source toggle; "My imported list" toolbar (upload, add, clear) only in that source; filter chips; table (Position Action column removed); States |
| Insights tab: Beta, PE, Price Forecast, Red flags, decision summary, position action cards, red-flag chips, analyst table | drawer facts (beta, PE, red flags, analyst data labelled third-party); action cards removed |
| Portfolio summary tab: best performer, biggest drag, concentration, health | Concentration and sectors card (best and worst as facts; health removed) |
| Analysis popup (Decision, Position, Price Chart, Indicators, Strategies, Fundamentals, Peers) | drawer facts + Live chart link; advice sections removed; fundamentals and peers kept |

## 9. Trader's checklist

The page carries no intraday decisions. Numbers carry units and ages. Advice and certainty are removed. Market-hours
moments: prices live while the exchange is open, with the session date after the close.

## 10. Open questions (5)

1. Keep the imported list at all, now that Kite holdings are read directly?
2. Should mutual funds appear (from the snapshot file) beside equity holdings?
3. Should technical readings (RSI, MACD, Supertrend) stay in the drawer, labelled "rule-based, unproven", or be removed?
4. Is a sector-weight view enough, or is a benchmark comparison wanted?
5. Should the backend advice labels be deleted (T-371) or only hidden in the UI first?

## 11. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-401.1 | Source toggle; Kite holdings primary | `app/portfolio/page.jsx`, `lib/portfolio-broker.js` | no mixing; sync time shown | vitest |
| T-401.2 | Remove advice, probabilities and win rates (UI) | `StockAnalysisModal.jsx`, `StockDecisionPanel.jsx`, `holdings/StrategyPanel.jsx`, page | T-363 grep clean | vitest + grep |
| T-401.3 | Remove the probability formula and advice labels (backend) | `ai/src/services/position_intelligence.py` | T-371 acceptance | pytest |
| T-401.4 | Drawer, facts first; chart via Live chart | new `components/holdings/HoldingDrawer.jsx` | no chart on open | vitest |
| T-401.5 | Prices from the exchange calendar; SSE paused while hidden *Codex* | page | zero stream while hidden | vitest |
| T-401.6 | Responsive table / phone cards | CSS | 390x844: no horizontal scroll | e2e |
