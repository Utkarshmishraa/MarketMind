"""T-824 part 1: derived ATM IV per index from a UDiFF F&O bhavcopy (SIMULATED fixture with known prices)."""
import json

from market_data.options import RISK_FREE_RATE
from shared.contracts.option_facts import bs_price
from backtest.tools import fo_bhavcopy_iv as iv

HEADER = "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst"


def _row(strike, opt, settle, expiry="2026-10-27", spot=25000.0, sym="NIFTY", tp="IDO"):
    return f"2026-10-19,2026-10-19,FO,NSE,{tp},1,,{sym},,{expiry},{expiry},{strike},{opt},X,1,1,1,1,1,1,{spot},{settle},100,0"


def _bhavcopy(tmp_path):
    years = 8 / 365.0
    ce = round(bs_price(25000, 25000, years, 0.12, RISK_FREE_RATE, "CE"), 2)    # settlement prices made with a known 12 % vol
    pe = round(bs_price(25000, 25000, years, 0.12, RISK_FREE_RATE, "PE"), 2)
    lines = [HEADER, _row(25000, "CE", ce), _row(25000, "PE", pe), _row(25100, "CE", ce - 50), _row(24900, "PE", pe - 50),
             _row(25000, "CE", 900, expiry="2026-11-24"),             # a later expiry is ignored
             _row(0, "XX", 25010, tp="IDF")]                          # a future row is ignored
    path = tmp_path / "BhavCopy_NSE_FO_0_0_0_20261019_F_0000.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_nearest_expiry_atm_iv_is_recovered_from_settlement_prices(tmp_path):
    rows = iv.daily_iv(iv.read_rows(_bhavcopy(tmp_path)))
    assert [r["index"] for r in rows] == ["NIFTY"]
    r = rows[0]
    assert (r["date"], r["expiry"], r["atm_strike"]) == ("2026-10-19", "2026-10-27", 25000.0)
    assert abs(r["iv_call"] - 12.0) < 0.2 and abs(r["iv_put"] - 12.0) < 0.2 and abs(r["iv_atm"] - 12.0) < 0.2
    assert "DERIVED" in r["source"] and r["unverified"]


def test_the_series_gets_one_row_per_index_and_day(tmp_path):
    rows = iv.daily_iv(iv.read_rows(_bhavcopy(tmp_path)))
    out = tmp_path / "iv_series"
    assert iv.append_series(rows, out) == 1 and iv.append_series(rows, out) == 0   # re-run adds nothing
    assert json.loads((out / "NIFTY.jsonl").read_text().splitlines()[0])["iv_atm"] is not None
