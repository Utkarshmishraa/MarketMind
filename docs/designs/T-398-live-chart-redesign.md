# T-398: Live chart redesign (the one chart-first page)

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL**. Docs only.
Canvas: `docs/designs/canvases/live-chart/` (`Main`, `Phone`, `States`, `Teaching`). DEMO data.

## 0. Summary

1. **Chart-first.** This is the only page where a chart shows by default (user decision, 7 Oct). The chart gets the
   middle of the screen; a slim symbol rail sits on the left and indicators, levels and context on the right.
2. **Your trades and ideas first.** The symbol rail lists My trades, then Ideas, then Indices, and Ctrl K finds any
   symbol. Today there is a free-text input with no search and no personal-trade overlay (R-073 asked for it).
3. **The trade on the chart.** On a held contract the chart draws your entry, the stop recorded at entry and the
   targets as read-only lines, plus a fill marker. An option has a **Premium / Underlying** toggle, and the underlying
   view draws the trigger and the invalidation in points.
4. **Honest data.** The chart draws closed candles plus a last-price line with its age (amber "as of" when stale).
   Index charts shade 15:15-15:35 as "index frozen (closing auction)". Index VWAP reads UNAVAILABLE (D-002); a
   disabled timeframe says why (Kite's intraday history limits).
5. **Interaction kept** from T-254/T-284: the plain wheel scrolls the page, Ctrl + wheel zooms, click to focus, Esc
   releases, drag right for older candles; on touch, two fingers pan and a long-press shows the crosshair.

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | No personal-trade overlay, although R-073 asked for open personal trades to be charted | inventory 8 Oct; `BOARD.md` R-073 |
| P2 | The indicator set differs from the approved one: code has EMA 9/20/50/200 and no Supertrend, while T-174 approved EMA 7/9/20/50/100 + Supertrend (7,3) | `BOARD.md:376`; `app/chart/page.jsx` |
| P3 | Symbol entry is a bare text box (no search, no list of what you hold) | inventory |
| P4 | Any empty result says "reconnect Zerodha in Settings", even on a holiday | inventory |
| P5 | Ideas are polled every 120 s with no hidden-tab check | inventory |
| P6 | Phone: one-finger pan is off, and the "drag right" instruction is mouse-only | `chart.module.css`; inventory |
| P7 | VWAP shown for an index, where it cannot exist without volume | D-002 |

## 2. Layout

```
┌ strip: phase · Kite last-price age ─────────────────────────────────────────────────────────────────────┐
├ Symbols (240) ─┬ Toolbar: symbol · Premium|Underlying · Range 1D…MAX · Timeframe 1m…1W ─┬ Context (260) ─┤
│ MY TRADES      │ ┌───────────────────────────────────────────────────────────┐ axis    │ Indicators     │
│  NIFTY 25200CE │ │ candles · EMA lines · level lines (labels on the axis)    │         │ Levels         │
│  BNF 56500 PE  │ │ fill marker ▲ · frozen zone after 15:15 (index)           │         │ On this symbol │
│ IDEAS          │ │                                                           │         │ (trade/idea,   │
│ INDICES        │ └───────────────────────────────────────────────────────────┘         │  link to desk) │
│                │ volume pane (not for an index)                                         │                │
└────────────────┴────────────────────────────────────────────────────────────────────────┴────────────────┘
```

At 1366 the rails stay at 220/240 px and the chart is about 850 x 560. Below 1180 px the context panel moves under
the chart. Phone: symbol tabs, the chart at full width x 240 px, touch rules, last price and timeframe.

## 3. Elements and data

| Element | Source | Cadence |
|---|---|---|
| Candles (range x timeframe matrix from `lib/chart-history.js`; 1W built from 1D) | `{athena}/zerodha/candles/history` | 60 s while visible (kept); scroll-back pages by `before` (kept) |
| Last price + age | the same + quotes | with the candles |
| My trade lines (entry, stop recorded at entry, targets, fills) | Tracker positions (`/monitor active[]` summary) | with the shell status |
| Idea levels (trigger, invalidation; option ideas in underlying points) | `/api/orchestrator/ideas?mode=live` | 120 s, **paused while hidden** (new) |
| Context card (trade/idea summary; Insight largest OI for indices) | desk and Insight summaries | on symbol change |

Indicators: EMA (the set to confirm, Q1), VWAP (instrument volume only; index UNAVAILABLE), Bollinger 20,2, Volume,
RSI 14 / ATR 14 / ADX 14 panes, Supertrend (7,3) if confirmed. Levels: previous day H/L/C, opening range (15 min),
swings, 20-day and 52-week H/L, visible range, my trade, idea/pick.

## 4. States

No candles (says holiday or weekend with the next session, rather than "reconnect"), Kite not logged in (then the
reconnect hint), oldest candle reached, timeframe not offered (disabled with the reason), index after 15:15 (frozen
zone), weekly candles (indicators on 1D only), stale last price, phone touch rules. See `States.dc.html`.

## 5. Teaching

"why?" on VWAP (unavailable for an index), on each level group (what a previous-day high is, what the opening range
is), and on the fill marker. The glossary covers EMA, VWAP, Supertrend, RSI, ATR and ADX, each with "a line, not a
signal". A 5-step tour.

## 6. Honest wording

"Research and monitoring only; not a buy or sell signal" stays. "Reconnect Zerodha" appears only when Kite is the
reason. Indicator descriptions never say "bullish signal". Option charts say "premium" or "underlying" explicitly.

## 7. Performance budget

One chart instance; `setData` on symbol and timeframe change, never destroy and recreate. Candles cached per
(symbol, timeframe). The ideas poll is paused while hidden. Indicator panes are added only when toggled. CLS 0 when
toggling panes: the chart height is fixed, and panes take space inside it.

## 8. Mapping (nothing dropped)

| Today | New place |
|---|---|
| PageHeader title, purpose, meta, Refresh | shell; strip; shell refresh |
| Symbol pills NIFTY/Bank/Fin + stock input + Go | symbol rail (My trades, Ideas, Indices) + Ctrl K |
| Range buttons, timeframe buttons (with the disabled tooltip) | toolbar (kept) |
| Indicators (EMA 9/20/50/200, VWAP, Bollinger, Volume, RSI/ATR/ADX panes, All off) | Indicators card (set to confirm, Q1) |
| Level groups (previous day, opening range, swings, 20d/52w, visible range, idea/pick) | Levels card + **My trade** group (new) |
| Messages (empty window, failure, oldest reached, VWAP note, weekly note) | States (with the honest reason) |
| Meta line (symbol, interval, candles, range) | chart legend |
| Focus chip and keys | kept |
| Level legend | labels on the price axis |
| Disclaimer | footer |

## 9. Trader's checklist

- Does the chart answer "where is my trade against its stop and target" in one look? Yes: the trade lines and the
  fill marker on held contracts.
- Ages: the last price with its age; stale in amber.
- Certainty or advice: none.
- 09:16: the opening range builds until 09:30, labelled.
- 15:20 on expiry Tuesday: index chart frozen zone; option premium live to 15:40.
- Kite stale: the last-price line turns amber "as of".

## 10. Open questions (5)

1. Which EMA set: today's code (9/20/50/200) or the approved T-174 set (7/9/20/50/100 + Supertrend (7,3))?
2. Should the chart open on your most recent open trade, or on NIFTY?
3. Add NIFTY futures (price and VWAP) as a symbol now, for the frozen-spot window and an honest VWAP?
4. Should a 2x2 multi-timeframe view (1m/5m/15m/1h) be added on the desktop?
5. Should drawing tools (lines you draw yourself) exist? Proposed: no; levels stay read-only.

## 11. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-398.1 | Symbol rail with My trades / Ideas / Indices + Ctrl K search | `app/chart/page.jsx`, new `components/chart/SymbolRail.jsx` | held contracts listed first | vitest |
| T-398.2 | My-trade lines and fill markers | chart page; Tracker summary read | lines read-only; stop recorded at entry | vitest |
| T-398.3 | Premium / Underlying toggle for options | chart page | invalidation drawn in points | vitest |
| T-398.4 | Honest empty states; index VWAP UNAVAILABLE; frozen zone *Codex* | `lib/chart-history.js`, chart page | "reconnect" only when Kite is the cause | vitest |
| T-398.5 | Ideas poll paused while hidden *Codex* | chart page | zero requests while hidden | vitest |
| T-398.6 | Touch: two-finger pan, long-press crosshair | `lib/chart-interaction.js` | e2e at 390x844 | e2e |
| T-398.7 | Indicator set per the user's answer to Q1 | chart page | matches the decision | vitest |

## 12. Revision 2 (8 Oct 2026, after `docs/reviews/2026-10/ux-T-398-review.md`)

The canvas (`_tools/chart_pages.py`) now follows the review and the shipped chart v2 wording (`components/chart-v2`):

- **My trade lines come from fills** (`/api/tracker/personal/positions?status=all`, basis FILLS_FIFO_V1, plus the Kite
  trade journal): MY OPEN AVG with the fill count, MY FIRST ENTRY, a marker per fill (side, quantity, Kite fill time,
  exits too), MY STOP AT ENTRY and MY STOP NOW, "fills as of hh:mm", "carried · price derived". This replaces the §3
  row "Tracker positions (`/monitor active[]` summary)". DEMO: the 25200 CE is now 2 lots from 2 fills (avg 118.20,
  +₹1,742.00 gross = 13.40 x 130); the 56500 PE shows a leg closed today.
- **Closing auction** on index, F&O-stock (CM_CAS) and underlying views: 15:15-now shaded, 15:15+ candles hollow,
  FROZEN (not STALE), LAST CONTINUOUS 15:15 vs OFFICIAL CLOSE 15:35 after the close, PDC = official close, and in the
  premium view "underlying frozen: trigger and invalidation not checkable".
- **Timeframes** from `RANGE_TIMEFRAMES`, `aria-disabled` with the reason as visible text, "1W (built from daily)",
  3m/10m/30m footnote.
- **Forming vs closed**: indicators on closed candles only; legend "last closed 11:40 · 11:40-11:45 forming, not drawn";
  age from the Kite quote timestamp, amber at 120 s (`ideas.yaml quote_stale_seconds`).
- **Indicators**: no volume or VWAP on any index series (also an index option's underlying view); VWAP intraday only;
  the full shipped set (EMA 9/20/50/200, VWAP, Bollinger, Volume, RSI/ATR/ADX panes, All off); Supertrend disabled
  pending Q1.
- **Text alternative**: focusable chart, arrow keys step one candle with an `aria-live` OHLCV readout, a "Levels and
  last 20 candles" table, level prices in the aria label.
- **Teaching** rebuilt for this page (EMA, VWAP, Supertrend, RSI, ATR, ADX, Bollinger, forming candle, closing auction,
  official close, open average vs first entry, carried, 1W built from daily, last-price age).
- Should-fixes taken: phone candles with trade lines and a quote-time age, expiry and "gross, before charges" in the
  rail, "Stop at entry" wording, open average drawn in a distinct style from PDH/PDL, Fin NIFTY, meta line, visible
  Refresh, cadence note (60 s intraday, hourly 1D/1W, refetch on return), Q2 default (most recent open trade).
