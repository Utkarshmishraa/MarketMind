# T-316 / T-319 / T-320: option selection guide (information only)

Spec: `docs/reviews/2026-10/12-option-selection-research.md` section 5.3. Code: `core/orchestrator/option_guide.py`
(pure functions) and `option_guide_router.py` (HTTP, one include line in `api.py`). Config: `core/config/option_guide.yaml`,
`event_calendar.yaml` (ships empty), registry entries in `settings_registry.yaml`. Tests: `orchestrator/tests/test_option_guide.py`.

## Decisions
- Direction `BUY` = long CE, `SELL` = long PE. Candidates: ATM and one strike either side. The guide never selects or ranks.
- Greeks: Black-Scholes (European approximation, r from config) from the chain IV. IV missing, outside 5-80 % or a one-sided
  quote gives n/a for Greeks and risk; there is no fallback to an implied IV from the mid.
- Risk per lot at the technical stop = max(delta x |entry-stop| x lot, reprice at the stop level at the planned exit time)
  + round-trip costs (`costs.yaml`) + exit half-spread. The larger estimate stops an optimistic fit. MODELLED, not a quote.
- Budget = 1R available = min(1R, daily budget remaining), computed on the server from Kite start-of-day cash and your
  tracked trades (T-400, 8 Oct 2026; no ceiling, no caller-supplied clean day). Unknown -> no row FITS. Lots =
  floor(budget / risk); 0 = `DOES_NOT_FIT`.
- Days to expiry are trading days (sessions after today up to and including expiry) from `market_calendar.json`.
- IV percentile reads Insight's `snapshots.db` read-only (last snapshot per session, ATM CE/PE average). The table keeps the
  nearest expiry only, so this is a near-expiry IV history, not constant maturity: treat as indicative. Null below
  `iv_history.min_days` (20) sessions. The Orchestrator reading Insight's file is a pragmatic shortcut; an Insight HTTP
  history endpoint would be cleaner.
- Event flags come only from `event_calendar.yaml`; no date is invented. Window = today through `hold_trading_days` trading days.

## Replay table by days-to-expiry and moneyness (T-319): NOT built
Needs, for each past entry: the full chain at the entry minute and the exit minute for several expiries (to compare DTE 1, 2,
3, 5) and strikes (ITM/ATM/OTM), then costs. Missing: stored snapshots hold only the nearest expiry (so no DTE comparison),
cover at most ~30 sessions (`INSIGHT_SNAPSHOT_DAYS`) and the archive (T-183) only started 5 Oct; there is no per-expiry
chain history and no recorded outcome per strike. Needed: archive every expiry per minute (or at entry/exit minutes) for
>= 20 sessions, then replay entries against it. Until then T-319's "longer minimum" question stays open.
