# Tickets for the MIA project (from AIAD's integration testing)

> Status 4 Oct 2026 (MarketMind board T-114/T-124): MIA-T-101 fixed; MIA-T-103 and MIA-T-105 done; MIA-T-104 resolved;
> MIA-T-102 to verify on live data (T-107); MIA-T-107 done as T-104. Live board: MarketMind `docs/BOARD.md`.

Raised by Claude on 3 October 2026 after running the real MIA stack beside AIAD. AIAD does not edit MIA (MIA's `AGENTS.md` rules apply), so these are written here for whoever works on MIA. Each lists what was observed, the evidence, and a suggested fix. Priority: P1 broken now, P2 limits a feature, P3 tidy-up.

Everything below was observed against the running stack on `enable-notification` (read-only requests only).

---

## MIA-T-101 (P1): `GET /api/orchestrator/paper-trades` always returns HTTP 500

- **Observed:** every call returns 500, including MIA's own dashboard's call (`GET /api/orchestrator/paper-trades?limit=200&offset=0`). The Trade Tracker behind it is healthy and answers `GET :8002/api/tracker/trades` with `{"items":[],"count":0}`.
- **Root cause (read from source):** `orchestrator/api.py` line 1082 reads `settings.trade_tracker_url`, but inside `create_app` the name `settings` is the *parameter* (default `None`, line 108); the loaded configuration is `config` (line 112). With the default argument, `settings` is `None`, so the handler raises `AttributeError` before its `try` block and the endpoint's own fallback (`TRADE_TRACKER_UNAVAILABLE`) is never reached.
- **Fix:** use `config.trade_tracker_url` (same as lines 129, 189, 207).
- **Test to add:** call the endpoint on an app created with default settings and assert 200 with `items`; and once with the tracker down, assert the `TRADE_TRACKER_UNAVAILABLE` body.
- **Why it matters:** the trade history view and any performance analytics (including AIAD's) are blind until this is fixed.

## MIA-T-102 (P2): the decision payload has no per-source prices or timestamps

- **Observed:** `GET /api/orchestrator/decision` returns `provider_results` (source, status, latency, error) and `created_at`, but no `observations` (price and observed-at per source) and `independent_live_sources` is empty. A consumer cannot tell how old each quote is, only that a source was `STALE` or `DELAYED`.
- **Impact:** AIAD judges data quality from `provider_results` plus the decision's age. That works for stale data but cannot tell "fresh quote, 5 s old" from "fresh quote, 90 s old", or measure the price gap between providers.
- **Suggested:** include `observations[]` (`source`, `price`, `observed_at`, `mode`, `status`) in the decision payload as `engine.create_decision` already builds them internally (they are in `docs/plugins/MARKET_INTEGRATION.md` section 4 of the AIAD repo as the shape AIAD expects).

## MIA-T-103 (P2): ideas cannot be fetched by trading date

- **Observed:** `GET /api/orchestrator/ideas?mode=live&limit=N` returns the latest N ideas only. There is no `session=YYYY-MM-DD` filter, and past-session replay results live in the separate replay database that cannot be read over HTTP in live mode.
- **Impact:** AIAD's daily comparison of reference (Liquide) alerts against MIA's alerts cannot cover a past day once more than N newer ideas exist; today it reported "reference only" for 30 Sep because the live store had no ideas for that date.
- **Suggested:** add an optional `session` filter (IST date) to `/ideas`, and a read-only way to fetch the stored replay ideas for a date (`/replay/ideas/report` exists but returns the report, not the ideas).

## MIA-T-104 (P2): `/health` says Insight is "unreachable" while it is serving

- **Observed:** `GET :8001/health` returned `"insight":"unreachable"` while `http://127.0.0.1:4173/` and the dashboard's `/insight` page respond 200. `GET :4173/health` returns 404.
- **Likely cause (not confirmed):** the orchestrator probes a path Standalone Insight does not serve. I did not read the probe code to confirm.
- **Suggested:** make the probe use a path the Insight server serves (the start script already treats `/` as healthy), or add `/health` to Insight.

## MIA-T-105 (P3): provider configuration reads inconsistently

- **Observed (status):** `FYERS` is reported `configured: 0, UNCONFIGURED` yet has a recent `last_success_at` and `upstream_source: "INSIGHT / NSE_LIVE"`; `ZERODHA` is `configured: 1` with `error_count: 1027`, `last_success_at: null`, last error "Source quote is older than the configured freshness limit".
- **Impact:** the status page is hard to trust: it is unclear whether FYERS is meant to be a live source or a pass-through of Insight, and ZERODHA shows a counter that only grows. Off-hours failures look the same as real outages.
- **Suggested:** label pass-through sources explicitly, and distinguish "market closed" from "provider failing" in status and counters.

## MIA-T-106 (P3, process): record when each reference alert was received

- **Observed:** `evidence/external_app/.../manifest.json` states `"capture_time_unknown": true`, and `replay_lab/reference_alerts.json` carries no alert times.
- **Impact:** without a time, no comparison can say whether MIA was early or late relative to the reference, only whether it agreed. Early/late is the most useful signal for tuning.
- **Suggested:** when a reference notification or screenshot arrives, note the time it was received (a phone notification shows it) next to the transcription, and add an `alert_at` field with a UTC offset. AIAD already accepts `alert_at` and ignores times without an offset.

## MIA-T-107 (planned, owner-gated): move MIA's AI calls to AIAD

- Remove `GET /api/orchestrator/explanation/{decision_id}/ai`, the `?narrative=true` branch of `/ideas/{idea_id}/review` and `orchestrator/local_llm.py`, and point those UI features at AIAD (`/v1/market/explain`). Do not start without the owner's go-ahead. See `docs/plugins/MARKET_INTEGRATION.md` section 1a.

---

## What is intentionally NOT a ticket

- **MIA's Liquide-derived logic stays exactly as it is** (owner decision, 3 October 2026). No ticket asks to change its parameters, staged alerts or calibration.
- Insight "unreachable", stale providers and a blocked risk gate on a Saturday are expected off-hours behaviour, not defects, except where noted above.
