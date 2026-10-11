# T-601: weekly-index backtest refresh status

Date: 11 October 2026. The fix in `5db455e2` includes expiry day in each
modelled contract identity, preventing a later weekly from resolving to the
nearest weekly's premium series. The existing regression in
`mia/orchestrator/tests/test_backtest.py` checks distinct same-month identities
and expiry-specific pricing.

## Regression checks

Command:

```text
/opt/mia/.venv/bin/python -m pytest -q -p no:cacheprovider \
  orchestrator/tests/test_backtest.py \
  orchestrator/tests/test_backtest_gate_cache.py \
  orchestrator/tests/test_t597_dte_sessions.py
```

Result after the refresh: **54 passed, 2 dependency deprecation warnings** (7.89 s).

## Replay results

The ten-year NIFTY underlying candles were available. The blocker was a design
coupling: `modelled_trades` required an NFO snapshot at every historical session
to obtain strike spacing and lot size, even though this layer synthesizes
contracts and prices premiums from the underlying. The MODELLED layer now uses
the configured strike-spacing proxy (1% of prior close, scaled to session open)
and the current catalogue lot only as an explicitly labelled rupee scale. It
does not claim those synthetic strikes or today's lot were the historical listed
contract. REAL_OPTION continues to require point-in-time catalogues and actual
option candles.

The regression `test_t601_modelled_index_replay_does_not_require_historical_nfo_catalogue`
passes with a cache that exposes today's lot but rejects dated catalogue
requests; the old call `contracts(as_of=cutoff)` would fail that test.

The isolated NIFTY/BANKNIFTY replay ran MODELLED 5-minute and 1-minute layers
on read-only local cache links, with outputs under `/tmp`. It produced 2,774
5-minute trades over 2016-10-13 through 2026-10-01 and 541 1-minute trades over
2024-10-07 through 2026-10-01. Development net expectancy was negative in all
four family/interval groups: 5-minute PE -₹331 and CE -₹524 per lot; 1-minute
PE -₹257 and CE -₹1,219 per lot. The currently available post-calibration
holdout contained only two sessions and is too small to judge edge.

The paired T-597 DTE refresh (`MODELLED:5minute`, NIFTY + BANKNIFTY, floors 2,
3 and 5) covered 1,823 sessions and reported 453 chronological holdout sessions.
On holdout, NIFTY underlying T1 rates were 60.0%, 60.7% and 61.2% for floors 2,
3 and 5 respectively; confidence intervals include the 61.1% no-skill baseline.
All corresponding two-index modelled option net expectancies were negative
(-₹607, -₹673 and -₹651 per lot), and paired moved-contract differences included
zero. This is synthetic-option evidence only; it does not establish a profitable
contract-selection rule or justify changing the live DTE floor.

All replays used isolated temporary outputs and read-only links to local data;
no Kite fetch, order operation, app restart or persistent production write
occurred. The prior 9 Oct DTE tables remain historical and are not combined
with these results. Real historical contract selection and real-option
performance remain unavailable outside the archived live-contract period.
