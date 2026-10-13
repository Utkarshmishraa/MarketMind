# Unverified rules, live alerts, and sample data — 13 Oct 2026

## Decision

Do not turn the Signal Engine from `observe` to `submit` or switch the Orchestrator to `ALERT`. Those switches do not
enable a safe web notification channel: `submit` can create approvable `UNPROVEN` ideas, while `ALERT` is part of the
legacy notifier/release path. Keep Telegram forwarding disabled. Web delivery should be a separate channel and must
only notify for live, fresh, correctly sourced events whose strategy family and risk/backtest checks are eligible.
Unknown, stale, simulated, or unvalidated candidates must not be promoted to actionable alerts.

The app already streams committed Orchestrator changes over same-origin SSE (`GET /api/orchestrator/events`). Its
durable inbox remains the recovery source. This in-app live update path is separate from Telegram forwarding. The
Orchestrator backtest gate is now set to `enforce`: entries with a HOLD, missing verdict, or unproven family are
recorded as held and cannot be approved; eligible entries continue through existing risk and approval checks. Its
mode change does not certify any strategy or change the gate's evidence thresholds. OS-level browser notifications
are not implemented today.

## User-proposed rules reviewed

| Rule or threshold | Evidence and current effect | Disposition |
| --- | --- | --- |
| User NIFTY C1/C2 conditions: 44 EMA + large candle, and Supertrend green on 5m + 15m | T-634 report (`docs/research/2026-10-t634-user-conditions-backtest.md`, sections 8–9) found no evidence of edge after costs on held-out data. T-643 added V1–V3 shadow evaluation; the local override could turn it on despite committed `enabled: false`. | Runtime evaluation is now locked off, including machine-local overrides. Keep the definitions and replay report as research history only. |
| Signal Engine `INTRADAY_44EMA_PULLBACK` | Separate from V1–V3. Its EMA44/RSI/candle rule and most thresholds are marked `UNCALIBRATED` in `mia/config/signal_engine.yaml`; `gateway.mode: observe` prevents inbox ideas. `submit` would create `UNPROVEN` approvable ideas. | Strategy evaluation is disabled (`rules.enabled: false`) while Kite collection, candles, indicators, and descriptive scanner continue. `/health`, `/state`, `/signals`, and `/indicators/{symbol}` report the disabled strategy status. No candidate signal is emitted until a reviewed validation promotion. |
| Scanner movement, gap, opening-range, relative-volume thresholds | Explicitly marked `UNCALIBRATED`; scanner is display/observe-only. Candidate filters are OFF. | Preserve display-only scanner; do not use these values as entry approval rules. |
| `APPROACHING` alert thresholds | `ideas.yaml` marks these as advisory/watch-only; ATR and volume thresholds are uncalibrated. | May remain a clearly labelled watch notice, never an entry alert or approvable setup. |
| Session, expiry, ban-list, quote freshness, data-integrity, and stop-side checks | Exchange/data facts or fail-closed safety constraints, not user hypotheses. | Preserve. Never loosen them to increase alert volume. |

## Sample data

The legacy Orchestrator desk exposed a “Load sample CE + PE charts” button and two deterministic sample endpoints. The
endpoints now report sample data disabled for every session, and the button and its chart-loading code are removed.
The Next.js shared demo policy now withholds simulated source payloads even after the market closes. Test fixtures,
replay datasets, and explicitly labelled research tooling remain available to tests/research; they are not live market
feeds and must not be merged into live pages.

## Safe web alert boundary

Before a strategy setup can create an actionable web alert, it needs a reviewed, matching validation report, an
`ELIGIBLE` backtest verdict, a live/fresh quote and contract, complete risk checks, and a currently valid session.
The gate now enforces this boundary; the current thresholds and cache have not been independently certified in this
review, so no claim is made that a strategy is presently eligible. T-634 is negative for the user’s EMA44/Supertrend
hypotheses, so those rules produce no actionable alert. Existing in-app SSE updates continue for committed,
eligible live inbox and position events, with Telegram forwarding off. This review did not query or change the live
machine or inspect local overrides.
