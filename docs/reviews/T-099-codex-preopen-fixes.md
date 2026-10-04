# T-099 review — Codex pre-open fixes of 4 Oct (MIA `ab8fc75`, running in production)

Reviewer: Claude, 4 Oct 2026. Scope: 21 files (Orchestrator credentials, Insight option evidence, release
observation status, chart/replay UI, tests). **Result: APPROVED WITH NOTES.**

## Safety checklist
- No `place_order` / `modify_order` / `cancel_order` or order endpoints added. ✔
- Credentials: read in one snapshot from Athena's saved session file; never logged or returned. Disconnect
  cannot resurrect an old pair; env values are used only when no session file exists. ✔
- Provider errors returned to the browser are generic ("Provider authentication failed", "HTTP 403"), no URLs or tokens. ✔
- Insight option evidence: symbol, live source, timestamp freshness (−5…60 s), exactly one ATM row, real
  unexpired expiry, finite non-negative OI/volume; otherwise UNAVAILABLE with the reason, recorded in the
  analysis (`insight_option_evidence`). No first-row substitution, no invented time. ✔
- Release: new `observation` block makes SHADOW monitoring visible without approving entries or notifications. ✔
- Dashboard JS: only Orchestrator chart/quote GETs with public instrument IDs; no storage of secrets. ✔
- Tests: `test_credential_refresh.py`, `test_insight_options.py`, release and chart UI tests; Orchestrator suite 221 pass.

## Notes (none block)
1. `api.py` calls the private `ProviderManager._zerodha_credentials()` from three routes → make it public (ticket T-125, Codex).
2. The option evidence validator accepts only `NIFTY`; BANKNIFTY/stock options are rejected (safe, limits coverage) → backlog T-126.
3. `/health` now says `zerodha: configured` (not `connected`); this is more honest — Athena's Kite status is the source of truth for validity.
4. The session file is re-read on every call; fine at current request rates.
