"""T-3200 (owner 7 Nov 2026): what the level really sends: a signal with no recorded premium counts, an unknown quote is shown both ways, and results or GIFT must pass a rule declared first. Rows are SIMULATED; no Kite, no store."""
from __future__ import annotations

import math

import numpy as np

from backtest.tests.test_t3200_alert_noise_search import ANY, table
from backtest.tools import alert_filter_read as r
from backtest.tools import alert_noise_search as s


def test_a_signal_with_no_recorded_premium_is_counted_with_the_contract_the_route_chose():
    routed = [{"session": "2026-10-15", "results": [
        {"status": "blocked", "reason": "NO_PREMIUM", "family": "F", "symbol": "X", "side": "CE", "close": "c1", "at": 1.0, "contract": {"tradingsymbol": "XCE", "lot": 10, "expiry": "2026-11-24"}},
        {"status": "blocked", "reason": "LEVELS", "family": "F", "symbol": "X", "side": "CE", "close": "c2", "at": 2.0, "contract": {"tradingsymbol": "XCE", "lot": 10, "expiry": "2026-11-24"}},
        {"status": "accepted", "reason": "", "family": "F", "symbol": "X", "side": "CE", "close": "c3", "at": 3.0, "contract": None}]}]
    got = r.unpriced_events(routed)
    assert [e["tradingsymbol"] for e in got] == ["XCE"] and got[0]["direction"] == 1 and math.isnan(got[0]["r3"])


def test_an_unknown_quote_fails_in_the_search_and_passes_at_the_top_of_the_range():
    t = table([{"half_spread": float("nan"), "contract": "N", "at": 0, "day": 0}, {"contract": "K", "at": 40, "day": 0}, {"half_spread": 9.0, "contract": "W", "at": 80, "day": 0}])
    masks = s.switch_values(t)
    assert [t["labels"][i] for i in s.run_candidate(t, masks, s.orders_of(t), ANY)] == ["K"]
    assert sorted(t["labels"][i] for i in r.with_unknown(t, masks, ANY)) == ["K", "N"]    # a known wide spread still fails
    assert r.liquid_share(t, masks, ANY) == 0.5
    assert [t["labels"][i] for i in r.with_unknown(t, masks, ANY, np.zeros(t["n"], dtype=bool))] == ["K"]


def _row(r_, t1, n=40, p=0.5):
    return {"later_r": r_, "later_t1": t1, "later_n": n, "control": {"p_r": p}}


def test_a_switch_passes_only_on_the_rule_declared_first():
    base = {"recorded": _row(0.0, 30), "my_strategy": _row(0.3, 40)}
    assert r.switch_passes(base, {"recorded": _row(0.1, 35, p=0.01), "my_strategy": _row(0.4, 45)}) is True
    assert r.switch_passes(base, {"recorded": _row(0.1, 35), "my_strategy": _row(0.4, 45)}) is False              # no better than random picks
    assert r.switch_passes(base, {"recorded": _row(0.1, 35, p=0.01), "my_strategy": _row(0.2, 45)}) is False      # one stream falls
    assert r.switch_passes(base, {"recorded": _row(0.1, 35, n=20, p=0.01), "my_strategy": _row(0.4, 45)}) is False   # too few


def test_the_research_read_applies_the_same_index_exemption_as_the_live_rule():
    """Old code: an index event failed the unreadable strength and volume switches in the read as it never did live."""
    t = table([{"symbol": "NIFTY", "contract": "I", "at": 0, "day": 0, "f": {"is_index": 1.0, "strength": math.nan, "vol_ratio": math.nan}},
               {"symbol": "STK", "contract": "S", "at": 0, "day": 0, "f": {"strength": math.nan, "vol_ratio": math.nan}}])
    cand = {"switches": {"spread": "half-spread <= 1.5 %", "strength": "stronger than NIFTY", "volume_ratio": "volume >= 3 x usual"}, "pick": "first", "cap": 0}
    masks = s.switch_values(t)
    assert [t["labels"][i] for i in s.run_candidate(t, masks, s.orders_of(t), cand)] == []
    exempt = {**cand, "index_exempt": ("volume_ratio", "strength")}
    assert [t["labels"][i] for i in s.run_candidate(t, masks, s.orders_of(t), exempt)] == ["I"]
    assert [t["labels"][i] for i in r.with_unknown(t, masks, exempt)] == ["I"]
    assert r.level_e()["index_exempt"] == ("volume_ratio", "strength")


def test_recorded_index_folders_are_not_listed_as_stocks(tmp_path):
    """Old code compared the spaced spot names with folder names: NIFTY_BANK and NIFTY_FIN_SERVICE were scanned as stocks."""
    minds, five = tmp_path / "minds", tmp_path / "replay" / "backtest" / "5minute"
    for name in ("NIFTY_50", "NIFTY_BANK", "NIFTY_FIN_SERVICE", "RELIANCE", "RELIANCE25NOV1400CE"):
        (minds / f"symbol={name}").mkdir(parents=True)
        (five / name).mkdir(parents=True)
    store = type("FakeStore", (), {"minds": minds, "replay": tmp_path / "replay"})()
    assert s.stock_names(store) == ["RELIANCE"]
