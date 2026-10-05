# T-310 / T-311 / T-312 — Scanner, per-stock indicator view and the previous-close price-action filter (R-088)

User requirement (5 Oct 2026 ~23:05): "develop indicator and scanner (indicator on a particular stock, scanner applies to all
the stocks) ... price action filter implementation is important — based upon previous day closing price. Rising and falling
stocks filtering needs to be done — how to use — price movement forms (breakout/breakdown)." And: use industry-adopted
methods, do not force decisions; every threshold is a config key (UNCALIBRATED defaults). Display and observe only: nothing
here sends an alert, creates an approvable item, or places an order.

## 1. Industry-standard definitions (what the scanner computes per stock)
All price inputs are the engine's own live data (tick LTP and today's OHLC from the Kite full-mode tick; previous-day values
from the previous session's bars in the stored history). Closed-candle rules apply wherever a *confirmation* is used.
- **PDC** previous day close; **PDH / PDL** previous day high / low (previous session's bars). Unknown stays null.
- **change_pct** = (LTP - PDC) / PDC * 100; **change_abs** = LTP - PDC.
- **Rising / Falling / Flat**: Rising when change_pct >= `scanner.min_move_pct`; Falling when <= -min_move_pct; else Flat.
  A **strong** flag when |change_pct| >= `scanner.strong_move_pct`. (Gainers/losers lists on every broker terminal and
  Chartink/Sensibull-style scanners rank by this same percentage change from the previous close.)
- **gap_pct** = (today's open - PDC) / PDC * 100; **gap** tag GAP_UP / GAP_DOWN when |gap_pct| >= `scanner.gap_min_pct`.
- **Breakout / breakdown tags** (standard price-action definitions):
  - `BREAKOUT_PDH`: price has traded above PDH today (confirmed by a CLOSED 5m bar above PDH when
    `scanner.confirm_on_close` is true, else by LTP); `BREAKDOWN_PDL` mirror below PDL.
  - `ORB_UP` / `ORB_DOWN`: opening-range breakout. The opening range is the high/low of the first
    `scanner.orb_minutes` (default 15) minutes from 09:15; it is "formed" once that window has ended; ORB_UP when a closed 5m
    bar closes above the range high (LTP when confirm_on_close is false), ORB_DOWN below the range low.
  - `INSIDE`: today's range so far is entirely inside the previous day's range (no PDH/PDL break yet).
  - A stock can carry more than one tag (e.g. GAP_UP + BREAKOUT_PDH + ORB_UP); `tag` is the single primary one in the order
    BREAKOUT_PDH / BREAKDOWN_PDL, ORB_UP / ORB_DOWN, INSIDE; `tags` lists all.
- **rel_volume** (time-of-day relative volume) = today's cumulative volume so far / average cumulative volume at the same
  time of day over the previous `scanner.rvol_sessions` sessions (from stored 1-minute bars). Unknown when fewer than
  `scanner.rvol_min_sessions` sessions exist. It is an attribute, not a requirement.
- **Ranking**: Rising sorted by change_pct descending, Falling ascending; `scanner.top_n` rows each; ties by rel_volume.
- Indices (NIFTY, BANKNIFTY...) are NOT in the stock lists; they appear in `context` with the same change/gap/tags.

## 2. Price-action pre-filter for the signal engine (T-312)
Config `scanner.prefilter`: `enabled` (default true), `min_move_pct` (default = scanner.min_move_pct), `require_tag`
(default false: when true a CE candidate also needs BREAKOUT_PDH or ORB_UP, a PE candidate BREAKDOWN_PDL or ORB_DOWN).
A symbol is evaluated for the CE rules only while it is Rising (change_pct >= min_move) and for the PE rules only while it
is Falling. The engine's existing rule 4 (price vs PDC) stays; the pre-filter adds the minimum-move threshold and the
optional breakout/breakdown requirement. The decision is recorded on the signal evidence (`prefilter: {passed, change_pct,
tag}`). The state machine is unchanged apart from receiving the prefilter result as one more required condition when enabled
(unknown prefilter inputs fail closed). Replay (T-312) compares: pre-filter off / on / on + require_tag, same data, same
rules, reporting signal counts, hit rate to 1R and mean R on the underlying with Wilder/Wilson intervals; no tuning.

## 3. Data contract (engine :8005, proxied by the Orchestrator)
`GET :8005/scanner` (and `GET /api/orchestrator/scanner`):
```json
{
  "as_of": "2026-10-06T10:15:02+05:30", "session_open": true, "mode": "observe",
  "thresholds": {"min_move_pct": 0.5, "strong_move_pct": 2.0, "gap_min_pct": 0.5, "orb_minutes": 15, "confirm_on_close": true,
                 "top_n": 15, "prefilter": {"enabled": true, "require_tag": false}},
  "universe": 217, "ticking": 214, "stale": false, "reason": null,
  "context": [{"symbol": "NIFTY 50", "ltp": 22450.1, "pdc": 22380.0, "change_pct": 0.31, "gap_pct": 0.1, "tag": "INSIDE", "tags": ["INSIDE"]}],
  "counts": {"rising": 61, "falling": 47, "flat": 106, "breakout": 9, "breakdown": 6},
  "rising":  [{"symbol": "ABC", "instrument_token": 123, "ltp": 101.5, "pdc": 98.0, "change_pct": 3.57, "change_abs": 3.5,
               "strong": true, "gap_pct": 1.2, "pdh": 99.5, "pdl": 96.8, "day_high": 102.0, "day_low": 98.9,
               "orb": {"formed": true, "high": 100.2, "low": 99.0}, "rel_volume": 2.3, "tag": "BREAKOUT_PDH",
               "tags": ["GAP_UP", "BREAKOUT_PDH", "ORB_UP"], "prefilter": {"ce": true, "pe": false}, "tick_age_s": 1.2}],
  "falling": [ ... same row shape, change_pct negative ... ],
  "breakouts": ["ABC", "..."], "breakdowns": ["XYZ", "..."]
}
```
Unknown numbers are `null` (never 0). When the engine is DISABLED/DEGRADED the endpoint answers 200 with `stale: true`,
`reason` and empty lists (never an error page); the Orchestrator proxy adds `engine: "UNREACHABLE"` when :8005 is down.

`GET :8005/indicators/{symbol}` (and `GET /api/orchestrator/indicators/{symbol}`; symbol uppercased, A-Z0-9&- only, else 422;
unknown symbol 404):
```json
{
  "symbol": "ABC", "instrument_token": 123, "as_of": "...", "warm": {"5m": true, "15m": true, "60m": false},
  "price": {"ltp": 101.5, "pdc": 98.0, "pdh": 99.5, "pdl": 96.8, "change_pct": 3.57, "gap_pct": 1.2, "tag": "BREAKOUT_PDH", "tags": ["..."]},
  "tf": {"5m": {"close": 101.4, "ema9": 100.9, "ema21": 100.2, "ema44": 99.7, "ema200": 97.0, "rsi14": 62.1, "atr14": 0.84, "vol_ma20": 18000, "vwap": 100.6},
         "15m": {"close": 101.3, "ema200": 96.5, "rsi14": 64.0, "atr14": 1.3},
         "60m": {"close": 101.0, "rsi14": null}},
  "rules": {"ce": {"state": "WATCH", "conditions": [{"id": "C1a", "label": "price > 200 EMA (15m)", "ok": true, "value": 101.3}]},
            "pe": {"state": "WATCH", "conditions": []}},
  "prefilter": {"enabled": true, "ce": true, "pe": false}, "indicator_backend": "numba"
}
```
VWAP is the session VWAP computed from the stock's own 1-minute bars (cumulative price*volume / cumulative volume from
09:15); unknown when volume is unknown. All indicator values are from CLOSED bars (no forming bar), consistent with the rules.

## 4. UI (Orchestrator page; display only)
"Scanner" panel on the Orchestrator page: two lists, Rising (left) and Falling (right), top N each, columns symbol, LTP,
%chg vs PDC (colour), gap%, position vs PDH/PDL, tag chip, rel volume; a context line with NIFTY/BANKNIFTY change. Rows are
patched in place by key every 15 s (no reflow, hover-freeze like the other lists), sort order fixed between refreshes
(re-ranked only on the refresh tick and never while the pointer is over the list). Click a row: the chart dock shows that stock
and a compact "Indicators" table from /indicators/{symbol} with the CE/PE rule conditions (green/red/grey). Filter chips:
All / Breakouts / Breakdowns / Gap up / Gap down. Phone: one list at a time with a Rising/Falling toggle. Labelled
"UNPROVEN · observe-only · not alerts". textContent only; no storage of data.
