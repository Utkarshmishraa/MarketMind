"""T-1226 (OI-addition strikes as next-day levels): a research-only study on the NSE F&O bhavcopy. SIMULATED fixture rows
only; the real files are read read-only by the CLI, never by tests."""
import io
import zipfile

from backtest.tools import oi_levels_study as oi

HEADER = ("TradDt,FinInstrmTp,TckrSymb,XpryDt,StrkPric,OptnTp,OpnPric,HghPric,LwPric,ClsPric,UndrlygPric,OpnIntrst,"
          "ChngInOpnIntrst,Rmks")


def _zip(path, lines):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("x.csv", "\n".join([HEADER, *lines]))
    path.write_bytes(buf.getvalue())


def test_day_rows_keeps_the_index_and_stock_derivatives_only(tmp_path):
    f = tmp_path / "BhavCopy_NSE_FO_0_0_0_20300102_F_0000.csv.zip"
    _zip(f, ["2030-01-02,IDO,NIFTY,2030-01-09,23100.00,CE,1,2,0.5,1,23050,1000,400,",
             "2030-01-02,STO,ABC,2030-01-30,100.00,CE,1,2,0.5,1,99,10,1,"])
    days = oi.load_days(tmp_path)
    assert list(days) == ["2030-01-02"] and [r["type"] for r in days["2030-01-02"]] == ["IDO"]
    assert days["2030-01-02"][0]["oi_add"] == 400.0


def _ido(strike, opt, oi_, add, under=23050.0, expiry="2030-01-09"):
    return {"type": "IDO", "symbol": "NIFTY", "expiry": expiry, "strike": strike, "opt": opt, "under": under,
            "oi": oi_, "oi_add": add, "open": None, "high": None, "low": None, "close": None}


def test_levels_pick_the_largest_oi_addition_the_largest_oi_and_the_round_strike():
    rows = [_ido(23100, "CE", 9000, 10), _ido(23200, "CE", 100, 800), _ido(22900, "PE", 50, 900),
            _ido(23000, "PE", 7000, 5), _ido(23300, "CE", 99999, 99999, expiry="2030-01-16")]   # later expiry ignored
    lv = oi.levels(rows, "NIFTY", 100.0)
    assert lv["resistance"] == {"round_strike": 23100.0, "max_oi_total": 23100, "max_oi_add": 23200}
    assert lv["support"] == {"round_strike": 23000.0, "max_oi_total": 23000, "max_oi_add": 22900}


def test_outcome_is_held_broke_or_no_signal():
    nxt = {"high": 23210.0, "low": 22950.0, "close": 23150.0}
    assert oi.outcome("resistance", 23200, nxt) == 1.0       # touched, closed below
    assert oi.outcome("resistance", 23100, nxt) == 0.0       # touched, closed above
    assert oi.outcome("resistance", 23300, nxt) is None      # never reached
    assert oi.outcome("support", 22900, nxt) is None


def test_held_out_days_are_counted_never_evaluated(monkeypatch):
    from backtest.tools import target_exit_study
    monkeypatch.setattr(target_exit_study, "split_for", lambda s: (list(s)[:2], list(s)[2:]))
    fut = {"type": "IDF", "symbol": "NIFTY", "expiry": "2030-01-30", "strike": None, "opt": None, "under": 23050.0,
           "oi": 0, "oi_add": 0, "open": 23000.0, "high": 23260.0, "low": 22990.0, "close": 23150.0}
    day = [_ido(23100, "CE", 9000, 10), _ido(23200, "CE", 100, 800), _ido(22900, "PE", 50, 900),
           _ido(23000, "PE", 7000, 5), fut]
    days = {f"2030-01-0{i}": [dict(r, under=23100.0) if r["type"] == "IDO" else dict(r) for r in day] for i in range(2, 7)}
    out = oi.run(days)
    assert out["held_out_days_counted_only"] == 2 and out["development_days"] == 2
    assert out["variants"]["max_oi_add"]["touched"] == 2       # 2 dev days x resistance only (support not reached)
