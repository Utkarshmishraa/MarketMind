"""T-3425: every 2024 BANKNIFTY monthly expiry the backtest's contract calendar models equals NSE's own date.

The calendar (``continuous.monthly_expiries``: config engine.contract_history expiry_calendar BANKNIFTY monthly + the
holiday walk in shared.session) dates the contract each Kite continuous-futures bar belongs to (``dated_futures``) and
each roll (``continuous``). T-3411 suspected it might be a day late. Checked 14 Nov 2026 against primary sources only:

* NSE/FAOP/60011 (28 Dec 2023), https://archives.nseindia.com/content/circulars/FAOP60011.pdf, "Revision in Expiry Day
  of NIFTY BANK (BANKNIFTY) Monthly and Quarterly Contract Cycle", retrieved 2026-11-14: Jan and Feb 2024 monthlies keep
  the last Thursday; from trade date 1 Mar 2024 last Wednesday (holiday -> previous trading day); its annexure revises
  28-Mar -> 27-Mar, 25-Apr -> 24-Apr, 30-May -> 29-May, 27-Jun -> 26-Jun, 26-Sep -> 25-Sep, 26-Dec -> 24-Dec-24.
* NSE/FAOP/65336 (29 Nov 2024), https://archives.nseindia.com/content/circulars/FAOP65336.pdf, "Revision in Expiry Day
  of Index derivatives contracts", retrieved 2026-11-14: back to the last Thursday only from EOD 1 Jan 2025 (no 2024
  contract changed).
* NSE F&O bhavcopy files of every 2024 session (archives.nseindia.com/content/historical/DERIVATIVES/2024/<MON>/
  fo<DD><MON>2024bhav.csv.zip to 5 Jul 2024, nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_<YYYYMMDD>_F_0000
  .csv.zip after; local copies in local-data/bhavcopy-inbox/fo, T-3524): the BANKNIFTY FUTIDX expiry dates listed and the
  last session each traded are exactly the twelve dates below.

Result: no 2024 date was wrong; this test keeps it so. Old code it fails on: any calendar that, e.g., applied the Wednesday
row before Mar 2024, kept Thursday after it, or moved 25 Dec 2024 to the 26th instead of the 24th."""
from __future__ import annotations

from datetime import date

from backtest.core import continuous, load_config
from backtest.core.engine import modelled_settings

NSE_2024 = [date(2024, 1, 25), date(2024, 2, 29), date(2024, 3, 27), date(2024, 4, 24), date(2024, 5, 29),
            date(2024, 6, 26), date(2024, 7, 31), date(2024, 8, 28), date(2024, 9, 25), date(2024, 10, 30),
            date(2024, 11, 27), date(2024, 12, 24)]


def test_every_2024_banknifty_monthly_expiry_is_nse_s_date():
    model = modelled_settings(load_config())
    got = continuous.monthly_expiries("BANKNIFTY", date(2024, 1, 1), date(2024, 12, 31), model)
    assert got == NSE_2024


def test_the_rows_that_date_2024_are_the_cited_circulars():
    rows = modelled_settings(load_config())["expiry_calendar"]["BANKNIFTY"]["monthly"]
    by_from = {str(r["from"]): r for r in rows}
    assert by_from["2024-03-01"]["weekday"] == 2 and "FAOP60011" in by_from["2024-03-01"]["source"]["url"]
    assert by_from["2025-01-01"]["weekday"] == 3 and "FAOP65336" in by_from["2025-01-01"]["source"]["url"]
