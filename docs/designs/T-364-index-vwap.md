# T-364: no volume in index calculations (decision D-002, 6 Oct 2026)

Primary source (recorded by the audit, X-data-temporal-crossexam.md / W4-EXPERT-decisions.md, read 6 Oct 2026):
Kite Connect WebSocket docs https://kite.trade/docs/connect/v3/websocket/ : the index packet (28/32 bytes) has no
volume field; the cached Kite history for token 256265 has volume 0 in 24,750 of 24,750 bars (A-001).

## Behaviour now
- **Staged ideas** (`ideas/staged.py`): `is_index_symbol()` (NIFTY*, BANKNIFTY, FINNIFTY, MIDCPNIFTY). For an index no
  VWAP is computed (even if a source reports volume) and the VWAP-side condition is not applied (interim rule D-002.2);
  the reason line reads "VWAP: not available for the index (an index has no traded volume); VWAP condition not
  applied" instead of printing the close as "session VWAP". For a stock a missing VWAP (zero volume) now FAILS the
  `require_vwap_side` condition (fail closed); the `close`-as-VWAP substitution is removed in `find_watch` and
  `find_breakout_at`.
- **NIFTY pipeline** (`pipeline.py`): VWAP and bands are forced to None for the index snapshot (5m and 15m) via
  `_without_index_vwap`; `technical.vwap_status` = "UNAVAILABLE: index has no traded volume"; no VWAP level is tracked.
- **Regime** (`regime.py`, unchanged): `price_vs_vwap = UNAVAILABLE`, VWAP vote 0, the "strong EMA but below VWAP"
  conflict cannot fire. Not redistributed.
- **Direction** (`direction.py`): the VWAP weight (20 of 85 base = 23.5 of 100) is NOT scored and NOT redistributed;
  `DirectionEvidence.unavailable_factors` states it and the attainable score (76.5). Thresholds unchanged (no tuning).
- **Forecast** (`forecast.py`): `technical_evidence.invalidation_basis` says the WATCH invalidation is the fixed
  close +/- 0.5 % fallback because VWAP is unavailable.

## Not done
- Futures-VWAP proxy (D-002.3, P2): not implemented by instruction; it also needs a FUT history backfill (D-X4).
- Historic index results are not relabelled here (lead/docs).
- Dashboard text for the new `vwap_status` / `unavailable_factors` fields (dashboard JS is out of lane).
