"""T-3014: the stock option slippage fit of backtest.tools.calibration_fits (--fits stock_slippage) on a fixed tape.

Before this change nothing fitted the half-spread of stock option quotes on the tape: the fit #1 read index chains only.
Each test fails on that tool.
"""
import json
from datetime import date, datetime, timedelta

import numpy as np
import pytest

from backtest.core import holdout_once
from backtest.tools import calibration_fits as cf

DAY = date(2026, 11, 5)


def _quote(at, bid, ask, oi=50_000.0, lot=50.0, tsym="ABC26NOV100CE", index=False, quoted=None):
    return {"ts": at, "tsym": tsym, "bid": bid, "ask": ask, "oi": oi, "lot": lot, "strike": 100.0, "index": index,
            "quoted_at": quoted, "expiry": "2026-11-23"}


def _at(h, m, s=1):
    return datetime(2026, 11, 5, h, m, s)


def test_every_grid_quote_of_a_stock_contract_counts_and_only_a_passing_one_makes_a_selectable_fill():
    per = {"ABC": [_quote(_at(10, 0), 9.95, 10.05), _quote(_at(10, 5), 9.8, 10.2)],        # passes, then fills at 2 %
           "WIDE": [_quote(_at(10, 0), 9.0, 11.0), _quote(_at(10, 5), 9.9, 10.1)],         # 20 %: fails the 1.5 % cut
           "LOWOI": [_quote(_at(10, 0), 9.95, 10.05, oi=100.0), _quote(_at(10, 5), 9.9, 10.1)],
           "NIFTY": [_quote(_at(10, 0), 9.95, 10.05, index=True)]}                         # index: not this fit
    got = cf.stock_slippage_day(per, DAY)
    assert sorted(round(r[0], 3) for r in got["SLIP_STOCK_ALL"]) == [0.5, 0.5, 1.0, 1.0, 2.0, 10.0]
    assert [round(r[0], 3) for r in got["SLIP_STOCK_SELECTABLE"]] == [2.0]
    assert got["SLIP_STOCK_ALL"][0][2] == 18                                                # days to the 23 Nov expiry


def test_one_sided_and_stale_quotes_are_counted_never_in_the_loss():
    per = {"A": [_quote(_at(10, 0), 0.0, 10.05)],
           "B": [_quote(_at(10, 0), 9.95, 10.05, quoted="2026-11-05T09:58:00+05:30")],
           "C": [_quote(_at(10, 0), 9.95, 10.05, quoted="2026-11-05T09:59:30+05:30")]}
    got = cf.stock_slippage_day(per, DAY)
    assert got["one_sided"] == 1 and got["stale"] == 1 and got["seen"] == 3 and len(got["SLIP_STOCK_ALL"]) == 1


def test_a_tape_record_keeps_the_fields_the_fit_reads():
    line = json.dumps({"r": "2026-11-05T10:00:01+05:30", "q": {
        "source": "KITE_LIVE", "tradingsymbol": "ABC26NOV100CE", "timestamp": "2026-11-05T10:00:00+05:30",
        "expiry": "2026-11-23", "lot_size": 50, "strike": 100.0,
        "leg": {"bidprice": 9.9, "askPrice": 10.1, "openInterest": 50000}}})
    q = cf.tape_quote(line)
    assert q["expiry"] == "2026-11-23" and q["quoted_at"] == "2026-11-05T10:00:00+05:30"


def test_the_minimum_is_validation_yamls_40_and_its_split_keeps_28_development():
    assert cf.min_sessions() == 40 and cf._development_size(40) == 28


def _sessions(n):
    day, out = date(2026, 10, 16), []
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


def _tape(root, sessions, half=lambda d: 0.5):
    """Fifty contracts on every grid minute of 10:00-10:30: half-spread half(session) % of a Rs 100 mid."""
    live = root / "replay-data" / "data" / "live_sessions"
    for d in sessions:
        folder = live / d.isoformat()
        folder.mkdir(parents=True)
        lines = []
        for c in range(50):
            for m in range(0, 35, 5):
                h = half(d)
                lines.append(json.dumps({"r": f"{d.isoformat()}T10:{m:02d}:01+05:30", "q": {
                    "source": "KITE_LIVE", "tradingsymbol": f"ABC{c}CE", "lot_size": 50, "strike": 100.0,
                    "expiry": "2026-12-29", "leg": {"bidprice": 100 - h, "askPrice": 100 + h, "openInterest": 50000}}}))
        (folder / "option_quotes.ndjson").write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def prereg(tmp_path):
    p = tmp_path / "prereg.json"
    p.write_text("{}", encoding="utf-8")
    return p


def test_below_the_minimum_it_fits_development_only_labelled_insufficient_and_spends_nothing(tmp_path, prereg):
    _tape(tmp_path, _sessions(15))
    got = cf.run_3(tmp_path, tmp_path / "out", prereg, holdout_once.digest(prereg), log=lambda *_: None)
    assert got["decision"] == "INSUFFICIENT" and got["sessions_available"] == 15
    assert got["split"]["holdout"] == [] and len(got["split"]["development"]) == 15
    assert "comparisons" not in got and not holdout_once.marker(prereg, tmp_path / "out").exists()
    fit = got["fits"]["SLIP_STOCK_ALL"]
    assert fit["fitted"] == 0.5 and fit["dev_error_current_0.5"] < fit["dev_error_current_0.9"]
    assert got["information"]["SLIP_STOCK_ALL"]["rupee_weighted_half_spread_pct"] == pytest.approx(0.5)


def test_at_the_minimum_it_reads_the_holdout_once_and_never_a_later_session(tmp_path, prereg):
    sessions = _sessions(41)                                                  # 16 Oct - 11 Dec: the holdout is unseen
    _tape(tmp_path, sessions, half=lambda d: 0.7)
    digest = holdout_once.digest(prereg)
    got = cf.run_3(tmp_path, tmp_path / "out", prereg, digest, log=lambda *_: None)
    assert got["sessions_available"] == 40 and sessions[-1].isoformat() not in got["sessions"]
    assert [len(got["split"][k]) for k in ("development", "embargo", "holdout")] == [28, 2, 10]
    assert set(got["comparisons"]) == {f"{p}|{c}" for p in cf.STOCK_SLIP_POPS for c in cf.STOCK_SLIP_CURRENT}
    assert got["fits"]["SLIP_STOCK_ALL"]["fitted"] == 0.7 and got["holdout_spent"] == holdout_once.digest(prereg)
    for cell in got["comparisons"].values():                                  # 0.7 fits the holdout, each current does not
        assert cell["error_fit"] < cell["error_current"] and cell["decision"] in ("RECOMMENDED", "KEEP_CURRENT")
    with pytest.raises(SystemExit, match="already spent"):
        cf.run_3(tmp_path, tmp_path / "out", prereg, digest, log=lambda *_: None)


def test_a_holdout_session_already_looked_at_is_refused(tmp_path, prereg, monkeypatch):
    monkeypatch.setattr(cf, "min_sessions", lambda: 6)
    _tape(tmp_path, _sessions(6))
    with pytest.raises(SystemExit, match="already looked at"):
        cf.run_3(tmp_path, tmp_path / "out", prereg, holdout_once.digest(prereg), log=lambda *_: None)


def test_the_tool_refuses_another_text_than_the_committed_one(tmp_path, prereg):
    assert holdout_once.digest(cf.PREREG_3) == cf.PREREG_3_DIGEST
    with pytest.raises(SystemExit, match="not the committed"):
        cf.run_3(tmp_path, tmp_path / "out", prereg, log=lambda *_: None)


def test_a_population_with_too_few_observations_is_not_fitted():
    tab = cf.stock_slip_table({"d": {"SLIP_STOCK_ALL": [(1.0, 10.0, 3)]}}, ["d"], "SLIP_STOCK_ALL")
    assert tab["counts"].sum() < cf.STOCK_SLIP_MIN_DEV_OBS and np.isclose(tab["table"][0][0], 0.95)


def test_the_command_line_runs_this_fit_and_passes_no_holdout_on(monkeypatch, tmp_path):
    got = {}
    monkeypatch.setattr(cf, "run_3", lambda data, out, holdout=True: got.update(data=data, out=out, holdout=holdout))
    assert cf.main(["--fits", "stock_slippage", "--data", str(tmp_path), "--out", str(tmp_path / "o"), "--no-holdout"]) == 0
    assert got == {"data": tmp_path, "out": tmp_path / "o", "holdout": False}
