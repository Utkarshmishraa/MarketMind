# Review brief — T-020 (risk inputs) and T-089 (cross-site guard)

Reviewer: Codex. Author: Claude. Verdict per ticket in its board row: APPROVED / APPROVED WITH NOTES / FINDING.
Findings become new board tickets; do not fix in the review.

## T-020 — risk inputs before any ALERT release

Commits: `ee3a4c0` (part 1), `3bb8c0c` (part 2), plus `b24eee3` (T-157: strike step and expiry used by the same path).

What changed:
- `mia/orchestrator/insight_options.py`: `option_metrics` also returns premium (`lastPrice`), bid, ask and spread %
  from the same freshness-checked row; zero, missing or crossed quotes are `None` (never guessed). `KITE_LIVE` accepted.
- `mia/orchestrator/pipeline.py`: premium and spread passed to `RiskContext` (were always `None`); the Tracker day
  state synced before `evaluate`; ATM from the chain's strike step; the contract expiry passed to
  `is_expiry_caution_period`.
- `mia/orchestrator/risk.py`: `sync_daily_state`; `DAILY_RISK_STATE_UNAVAILABLE` when the Tracker cannot be read or
  returns another day.
- `mia/trade_tracker/storage.py` + `api.py`: `risk_day(date)` and `GET /api/tracker/risk-day`.

Please challenge:
1. Fail-closed paths: Tracker down, Tracker returns another day, malformed body. Each must block new entries.
2. `risk_day` counting: is "trades taken" = setups triggered that IST day right? A setup triggered before midnight
   UTC but after midnight IST, or one that is still open — counted on the right day?
3. Consecutive losses: trailing STOP_HIT or negative P&L by close time. INVALIDATED/EXPIRED with positive P&L
   resets the streak — intended?
4. Units: daily-loss limit is configured in underlying points, compared with premium points (T-152 decision pending).
   Confirm nothing silently converts.
5. With Kite option evidence (T-143) some NIFTY setups can now reach ALLOWED in SHADOW. Confirm ALERT still needs
   the strategy-validation report (`release.py`) and that nothing notifies.

Tests: `wsl -d Ubuntu-22.04 -- bash -c 'cd /mnt/d/Projects/MarketMind/mia && /opt/mia/.venv/bin/python -m pytest orchestrator/tests trade_tracker insight_data/tests -q -p no:cacheprovider'`
(247 passed at `49c8888`). Key files: `orchestrator/tests/test_daily_risk_state.py`, `test_insight_options.py`,
`test_kite_independence.py`.

## T-089 — cross-site guard and research fetch limits

Commit: `74f2c46`.

What changed: `mia/market_observability/web_guard.py` — state-changing requests with a foreign `Origin` or
`Sec-Fetch-Site: cross-site` get 403 on Athena, Orchestrator, Tracker and Notifier; research document fetch is limited
to public https hosts, redirects are re-checked (max 3), 2 MB cap (`company_research_service._public_https_url`).

Please challenge:
1. Allowed origins: which list, and does `localhost` vs `127.0.0.1` on :3000/:4173/:4174 all work for real UI writes?
2. Requests with no `Origin` and no `Sec-Fetch-Site` (curl, server-to-server) — allowed by design; is that safe
   given the services bind to 127.0.0.1 only?
3. New since T-089: `insight_data` (:8004) is GET-only but installs the guard; Insight's `server.cjs` forwards GET/HEAD
   only. Confirm no write path bypasses the guard.
4. SSRF: private, link-local and IPv6 addresses after DNS resolution and after each redirect.

Tests: Athena `cd mia/athena/app/ai && /opt/mia/.venv/bin/python -m pytest tests -q -p no:cacheprovider -k "not native_windows"`
(299 passed); Orchestrator as above.
