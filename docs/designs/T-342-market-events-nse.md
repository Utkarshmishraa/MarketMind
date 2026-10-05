# T-342 market_events: robust NSE downloads, last-good copy, advisory severity

- API endpoints (`nseindia.com`): home-page cookie handshake, then the API with browser-like headers (UA, Accept,
  Accept-Language, Referer). Per-request timeout 12 s; exponential backoff (2 s base, 20 s cap, +0-50 % jitter),
  numeric `Retry-After` honoured as a floor; one source never spends more than `http.max_total_seconds` (90 s) in
  retries (a Retry-After beyond the budget is not waited for). No proxies, no IP rotation. Config: `config/market_events.yaml`.
- Static ban file: 3 attempts, `retry_gap_seconds: 25` (was 90), 12 s timeout.
- Last good copy: a failed download keeps the stored events; the UNAVAILABLE reason now reads
  `<reason>; last good copy as of <date> (N day(s) old) stays in use`, `last_success_at`/`age_days` go into the result and
  the WARNING event. The ban-list consumer's staleness rule (older than N days = UNKNOWN) is unchanged.
- Severity: jobs in `ADVISORY_BATCH_JOBS` (deploy/ops.conf, env overrides) raise `batch_job_failed` at WARNING and
  batch-health reports BATCH_JOB_FAILED as WARNING (`advisory: true`); the runner exits 0 for advisory-only failures.
  Non-advisory jobs: INCIDENT, exit 1. The ban list stays its own check (FO_BAN_LIST_NOT_LOADED, paste-in fallback).
- `market_events.cli download` exits 0 when only the NSE sources fail and the job is advisory (prints a WARNING
  summary); rbi_mpc / kite_expiries failures still exit 2.
