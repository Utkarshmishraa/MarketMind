# T-398 Live chart redesign: trader and UX review

Date: 8 Oct 2026. Read: `T-398-live-chart-redesign.md`, `canvases/live-chart/project/*` (Main, Phone, States, Teaching), `app/chart/page.jsx`, `lib/chart-history.js`, `lib/chart-interaction.js`, `chart_history_service.py`, `fills_basis.py`, `session_schedule.yaml`, T-361, T-364, `tokens.json`. Figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The layout is right. Trades come first in the rail, lines are read-only, there is a Premium / Underlying toggle, index VWAP reads UNAVAILABLE, "reconnect" appears only when Kite is the cause, and the ideas poll pauses while hidden. But the trade lines do not come from fills, and the freeze covers indices only. The timeframe matrix in the canvas does not match the code. The canvas chart has no text alternative, and the teaching canvas belongs to Market insight.

## 2. Must-fix

1. **Trade lines from your fills, not one "Entry".**
   - Why: §3 sources lines from "/monitor active[] summary". Main shows one ▲ "Your fill 118.20 x 65 at 11:12" (`Main.dc.html:238`). `fills_basis.py` already builds legs (FIFO): `open_avg`, `first_entry_price`, `exit_avg`, partial fills, carried legs.
   - Change:
     - read `/api/tracker/personal/positions?status=all` (basis FILLS_FIFO_V1);
     - mark every fill with side, quantity and Kite fill time, including exits and legs closed today;
     - label the line "open avg 118.20 (2 fills)" and the anchor "first entry";
     - for a carried leg, say "carried · price derived";
     - add "fills as of hh:mm".
     - draw the current stop too. The canvas text "your stop now 104.00" has no line.
2. **The freeze covers CAS stocks, the 15:15 candle and the official close.**
   - Why: `showFrozen` covers indices only (`Main.dc.html:229`). RELIANCE and stock-option underlyings look live at 15:20, yet all F&O stocks are CM_CAS (`session_schedule.yaml:74-84`).
   - Change:
     - shade 15:15–15:35 on index, CAS stock and underlying views. The zone ends at "now", not the right edge;
     - show 15:15+ candles flat or hatched, never "closed";
     - after 15:35, mark "official close 15:35" apart from "last continuous 15:15";
     - the PDC level uses the official close;
     - in the premium view, show "underlying frozen: trigger/invalidation not checkable 15:15–15:35".
3. **Timeframes match Kite and the code.**
   - Why: the canvas disables only 1m/5m/15m on MAX (`Main.dc.html:235`). The code's matrix (`chart-history.js:16-25`) offers 1D range intraday only, and MAX only day/week. The reason sits in `title` alone, which keyboard and touch users cannot see.
   - Change:
     - use `RANGE_TIMEFRAMES`;
     - set `aria-disabled` and show the reason as visible text;
     - label the button and legend "1W (built from daily)";
     - say 3m/10m/30m exist in Kite but are not offered.
4. **Forming vs closed, and an honest age.**
   - Why: today the forming Kite candle is drawn, and indicators are computed over it (`chart_history_service.py:478-489`, no closed filter). The design drops it (States) but keeps indicators on it. "last price 3 s" cannot hold with a 60 s poll and no quote fetch (`page.jsx:249`).
   - Change:
     - indicators on closed bars only (T-361);
     - legend "last closed 11:40 · 11:40–11:45 forming, not drawn";
     - the age comes from the quote timestamp and counts up;
     - amber at `quote_stale_seconds` 120 (`ideas.yaml:154`);
     - in the freeze, show FROZEN, not STALE.
5. **Indicator correctness.**
   - Why: in the Underlying view of a NIFTY option, the canvas draws volume bars (`Main.dc.html:240`, `isOpt` bypasses the index check). The VWAP note says "this instrument's own volume" (`:244`), against T-364. VWAP is also computed on day candles (`chart_history_service.py:350-363`, `:383`), where it is meaningless.
   - Change:
     - no volume and no VWAP on any index series;
     - VWAP intraday only, reset per IST session;
     - show the full current set (EMA 50/200, Bollinger, ATR, ADX, All off) until Q1 is decided.
6. **A text alternative for a canvas chart.**
   - Why: `role="img"` lists level names without prices (`:242`). Today's text level legend (`page.jsx:346-354`) is replaced by axis labels only. There is no crosshair readout.
   - Change:
     - with the chart focused, the arrow keys step the crosshair one candle at a time, and an `aria-live` line reads "11:35 O H L C V";
     - add a "Levels and last 20 candles" table toggle;
     - the aria label includes level prices.
7. **Teaching for this page.**
   - Why: the `Teaching.dc.html:102` glossary, the why-example and the ON/OFF comparison are T-392's (PCR window, OI build-up, max pain, flow agreement). §5 promises EMA, VWAP, Supertrend, RSI, ATR and ADX.
   - Change: rebuild it with those terms plus forming candle, frozen zone, open average vs first entry, and "1W built from daily".

## 3. Should-fix

- Phone (`Phone.dc.html:126-129`):
  - a close line, not candles;
  - no trade, stop or fill lines;
  - no read-only pill;
  - a fixed "5m · 1D" and a fixed "Kite 3 s".
  - Fix: show candles with the trade lines and a counting age.
- The rail shows "NIFTY 25200 CE" with no expiry, and "+₹871" without "gross, before charges".
- OPT2: "Stop 184.00" should read "Stop at entry".
- The Entry line and PDH/PDL share `--info` dashed (`:204,206`). Use a distinct style.
- Dropped versus today:
  - Fin NIFTY (`page.jsx:22`; `instruments.yaml:39`);
  - the meta line's candle count and time span;
  - the visible Refresh button.
  - Restore them or map them.
- Cadence:
  - poll by timeframe (1D/1W hourly; refetch the tail only, not the full loaded span, `page.jsx:204`);
  - refetch on `visibilitychange`.
- Q2: open on the most recent open trade, else NIFTY. Q3: futures VWAP needs the T-364 previous-day-volume rollover.

## 4. Domain and accessibility errors

- Frozen zone for indices only: `session_schedule.yaml:74-84` (CM_CAS auction; NSE/CMTR/74466).
- Timeframe matrix: `Main.dc.html:235` vs `chart-history.js:16-25`. Kite intervals per the brief.
- Volume and VWAP on the index underlying: `Main.dc.html:240,244`. The index has no volume (https://kite.trade/docs/connect/v3/websocket/, cited in `T-364-index-vwap.md`).
- Volume bars `--line2` #3a4352 on plot #12161c = **1.82:1**. Light #b8c0cb on #fbfcfd = **1.79:1**. Both are under 3:1 (WCAG 1.4.11).
- Pass: frozen label `--act` on plot 9.91:1 (light 5.77:1); axis `--dim` 6.30:1 (light 5.42:1); `--down` 7.17:1.
- Up and down candles differ by colour only. The keyboard readout (must-fix 6) is the non-colour path.
- Correct and to keep:
  - lots 65/30 (`instruments.yaml:20,35`);
  - expiries Tue 13 Oct and Tue 27 Oct;
  - (131.60−118.20)/(118.20−108.00) = +1.31 R;
  - 13.40×65 = ₹871 and −23.10×30 = −₹693;
  - "1.60 past".

## 5. Keep

- One chart instance, `setData`, no recreate, fixed height, CLS 0.
- Trades, then ideas, then indices; Ctrl K.
- Premium / Underlying, with invalidation in points.
- Index VWAP UNAVAILABLE; "reconnect" only for Kite.
- The wheel and focus rules from T-284; two-finger pan and long-press on touch.
- Read-only levels; no drawing tools (Q5).
- Ideas poll paused while hidden.
- The disclaimer.
