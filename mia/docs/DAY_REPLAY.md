# NIFTY day replay

Open the NIFTY day replay panel in the Orchestrator dashboard. Select a session
date and click **Load session from Kite**. The backend fetches NIFTY 5m candles
plus 14 calendar days of warm-up through the existing read-only Kite integration.
Only closed candles enter replay. Insufficient warm-up is reported explicitly.

The cache holds at most five sessions in memory for five minutes. It disappears
on restart; no duplicated candle warehouse is created. Recorded decisions are
queried afresh for each replay. Broker availability and configured historical-data
access are required. No live-provider call was used in the regression tests.

Official contract: https://kite.trade/docs/connect/v3/historical/

Verified authenticated retrieval: 2026-10-01 session returned 75 closed 5m candles
on 2026-10-02. An older server initially returned HTTP 404; restarting Orchestrator
loaded the endpoint. Replay now exposes closed 15m and 60m context aggregated
from the available 5m prefix, plus previous-session high/low/close. Incomplete
higher-timeframe bars are excluded. These context summaries do not replace the
configured 5m indicators or establish option-trade eligibility.

Live pipeline: 5m setup history fetch increased to 14 calendar days; 15m context
fetch increased to 30 calendar days with a 300-bar buffer and session-filtered
VWAP. Hourly EMA20 context is an explicit conservative gate: missing context or
opposing hourly trend blocks entry. This new gate is uncalibrated and requires
paper/replay validation; it is not a demonstrated profitability improvement.

Alternatively, upload a JSON file:

```json
{
  "underlying": "NIFTY",
  "session_date": "2026-10-02",
  "candles": [{
    "open_time": "2026-10-02T09:15:00+05:30",
    "close_time": "2026-10-02T09:20:00+05:30",
    "open": 25000, "high": 25010, "low": 24995,
    "close": 25005, "volume": 0
  }]
}
```

Use actual source candles. Volume zero remains zero; VWAP is unavailable without
volume. Include preceding sessions for EMA200 warm-up. Candles must be ordered,
unique and five minutes long. The API only emits the requested market session.
Replay never writes live decisions or sends notifications.

The slider reveals price history and the technical regime as known at each close.
Recorded decisions are matched to candle intervals. Download the JSON report for
analysis. The replay uses current indicator/regime calculations; configuration
and historical algorithm reconstruction are still pending.

Missing provider, option-chain and breadth history is explicitly marked. NIFTY
spot candles alone cannot establish executable option entries, option P&L or a
profitable missed trade. Those comparisons require original decision evidence,
contract history and costs. The report makes no strategy-accuracy claim.
