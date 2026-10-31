# T-344: India VIX history for replay

Why: the 2026-10 variant replay (docs/reviews/2026-10/16-variant-replay.md) could not test a VIX regime: no VIX series existed.

## Pieces
- `core/replay_lab/tools/vix_history.py`
  - Nightly batch job `vix_history` (after_close +47 min, trading days only, `kite_heavy: false`, `require_output`). One daily request and one 5-minute request for the session, via the same `RateLimiter` and `raise_if_session_invalid` path as `fetch_minute_history` (credentials from `orchestrator.config`, never printed).
  - Storage: `core/replay_lab/data/vix/india_vix_day.csv` and `india_vix_5minute.csv`, columns `ts_ist,open,high,low,close`, tz-aware IST. Append-only and atomic: stored timestamps are never overwritten, so reruns are idempotent and a partial back-fill resumes.
  - Validation: a bar needs 5 < every OHLC value < 100 and high >= low; otherwise it is rejected and counted (reported in the job detail), never stored.
  - Gaps: `find_gaps()` lists NSE sessions missing inside the stored daily range (holiday calendar `config/market_calendar.json`, verified year only; other years are not judged). Flagged, never filled.
  - `load_vix(date_from, date_to, interval="day"|"5minute")`: read-only; list of dicts `{ts, open, high, low, close}` or `None` when missing/empty.
  - `vix_regime(close, low=14, high=20)` -> LOW/NORMAL/HIGH. A documented option for the variants study only; `signal_variants.yaml` is unchanged and the thresholds are placeholders to validate on the data.

## First back-fill (NOT run by this change)
On the live machine after the close, with a valid Kite session:

    cd mia && python -m replay_lab.tools.vix_history --days 400

Daily candles are fetched in one chunk (limit 1900 days); 5-minute candles in 95-day chunks (about 5 requests), rate limited to 2.5/s. Kite serves 5-minute history for about 400 days; older ranges simply return nothing. Safe to rerun.

## Tests
`core/orchestrator/tests/test_vix_history_t344.py` (fake Kite via `httpx.MockTransport`): idempotence/no overwrite, bad-value rejection, gap detection, loader, regime.
