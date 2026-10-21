# Option alert charts

The Orchestrator dashboard provides separate CE and PE contract panels. Default views are 5m, 15m, 1h and 1D; each selector also offers 1m and 3m. Panels include EMA 7/9/20/50/100, Supertrend (7,3), RSI 14, volume and intraday session VWAP. Daily VWAP is deliberately unavailable.

Entry, premium stop and targets appear on the option premium axis. NIFTY trigger/breakdown and underlying invalidation appear separately in the contract header because they have different price units.

Click **Load sample CE / PE charts** to inspect synthetic fixtures. These are marked SIMULATED, never persisted as trading decisions and never sent outside the app. They test chart rendering and indicator structure, not strategy accuracy or historical profitability.

Real charts require a triggered alert with immutable selected-contract evidence and a valid Kite instrument token. Missing contract evidence blocks chart retrieval. Charts use closed historical candles, with a bounded cache; they are not a tick stream.

Verification: 88 Orchestrator regression tests passed, including 12 sample projections covering both option types and all six supported timeframes, plus unsupported-input rejection. JavaScript syntax validation passed. Live contract selection, complete entry handoff and real notification validation remain separate unfinished work.
