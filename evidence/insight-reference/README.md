# Insight reference and comparison evidence (T-143)

MIA's Insight now reads market data from Kite (`mia/insight_data`, :8004). The original Insight UI, still talking
to the remote Insight server (`http://137.23.42.11:8000`), is kept for comparison:

- `mia/insight-reference/` — frozen copy of the original UI, served at http://localhost:4174 (`mia-insight-reference`).
  Identical (ignoring line endings) to `D:\Projects\Project insight`, which is left untouched.
- `remote-2026-10-04/` — every GET endpoint of the remote server captured on Sun 4 Oct 22:17 IST (market closed),
  secret-looking fields redacted (`capture.py`; `index.json` has status, size and SHA-256 prefix per endpoint;
  the 6.5 MB buildup timeline is gzipped).
- `compare-<time>/` — `python -m insight_data.compare` (from `mia/`): the same endpoints from both sides, a
  `report.md` and `compare.json`. The `mia-insight-compare` timer runs it on weekdays 09:20, 09:45 and hourly
  10:15–15:15 IST.

First comparison (4 Oct, market closed, last session Thu 1 Oct):

- Indices: remote and Kite identical for NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY.
- Option chain: the remote chain is built around spot 23,240.8 while the index (both sources) is 22,421.95, so its
  ATM, PCR, max pain, walls and option prices describe a different market state; its expiry is the label
  `CURRENT` (Orchestrator's validator needs a date, so remote option evidence never qualified). Remote OI looks
  like lots (Kite reports contracts; lot 65). Strike comparison rows in the remote analytics carry placeholder-
  looking values (OI 10,000 on every strike, PE premium 5.0).
- These are closed-market captures; the market-hours comparisons decide whether the remote is only stale on
  weekends or wrong during the session.
