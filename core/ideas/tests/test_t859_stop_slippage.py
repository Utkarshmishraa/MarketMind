"""T-859: session outcomes report the stop slippage per family (R beyond -1 and rupees), basis TAPE only when a recorded
quote lies within 60 s of the stop bar, else CANDLE. SIMULATED fixtures and a SIMULATED tape only (no Kite, no orders)."""
from __future__ import annotations

from datetime import timedelta

from ideas import session_outcomes as so
from ideas.tests.test_t236_session_outcomes import ACT, CONTRACT, DAY, T1, at, by_id, make, store
from quote_tape import DESK_TAPE_FILE, QuoteTape
from option_charges import load_costs

STOP = ("STOP_HIT", "10:40", 4.2, dict(targets_hit=0, return_pct=-17.6))          # risk 5.1 - 4.2 = 0.9, lot 100
GAP = ("STOP_HIT", "10:40", 4.0, dict(targets_hit=0, return_pct=-21.6))           # candle opened through the stop
INVALID = ("STOP_HIT", "10:40", 4.6, dict(targets_hit=0, reason="UNDERLYING_INVALIDATION", return_pct=-9.8,
                                                 underlying=99.0, invalidation=99.5))
TRAIL = ("TRAILING_STOP_HIT", "10:50", 5.1, dict(targets_hit=1, return_pct=0.0))


def tape(tmp_path, quotes):
    """quotes: [(seconds after the 10:40 stop bar, bid)] for the fixture contract, recorded as KITE_WS_LIVE."""
    t = QuoteTape(tmp_path / "tapes", DESK_TAPE_FILE)
    for offset, bid in quotes:
        moment = at("10:40") + timedelta(seconds=offset)
        t.record({"tradingsymbol": CONTRACT["tradingsymbol"], "source": "KITE_WS_LIVE", "timestamp": moment.isoformat(),
                  "lot_size": 100, "leg": {"bidprice": bid, "askPrice": (bid or 0) + 0.1, "lastPrice": bid}}, moment)
    return [str(tmp_path / "tapes")]


def report(tmp_path, ideas, roots=()):
    s = store(tmp_path)
    s.save_ideas(ideas)
    so.clear_tape_cache()
    return so.build(s, DAY, load_costs(), tape_roots=list(roots))


def test_t859_tape_bid_within_60s_is_the_fill_and_family_summary_has_n_and_basis(tmp_path):
    roots = tape(tmp_path, [(-300, 4.6), (20, 4.0)])          # the nearest quote with a bid: 20 s after the stop bar
    rep = report(tmp_path, [make("S", [ACT, STOP], "CLOSED")], roots)
    s = by_id(rep)["S"]["stop_slippage"]
    assert s["basis"] == "TAPE" and s["fill"] == 4.0 and s["candle_fill"] == 4.2
    assert s["r_beyond_stop"] == 0.222 and s["rupees_beyond_stop_1_lot"] == 20.0 and s["quote"]["gap_s"] == 20.0
    assert by_id(rep)["S"]["r_multiple"] == -1.0                # the existing (candle) R is unchanged: additive only
    fam = rep["summary"]["stop_slippage"]["by_family"]["STAGED_BREAKOUT"]
    assert fam["n"] == 1 and fam["basis"] == "TAPE" and fam["n_tape"] == 1 and fam["r_beyond_stop"]["sum"] == 0.222
    assert fam["rupees_beyond_stop_1_lot"] == {"sum": 20.0, "n": 1}
    assert rep["stop_slippage_basis"]["status"] == "OK"


def test_t859_quote_outside_60s_or_without_bid_is_candle_with_the_reason(tmp_path):
    rep = report(tmp_path, [make("S", [ACT, GAP], "CLOSED")], tape(tmp_path, [(-90, 3.0), (75, 3.0)]))
    s = by_id(rep)["S"]["stop_slippage"]
    assert s["basis"] == "CANDLE" and s["fill"] == 4.0 and s["r_beyond_stop"] == 0.222   # the candle gap fill
    assert "within 60 s" in s["basis_reason"]
    rep = report(tmp_path / "b", [make("S", [ACT, STOP], "CLOSED")], tape(tmp_path / "b", [(5, None)]))
    s = by_id(rep)["S"]["stop_slippage"]
    assert s["basis"] == "CANDLE" and "no bid" in s["basis_reason"] and s["r_beyond_stop"] == 0.0
    assert rep["summary"]["stop_slippage"]["by_family"]["STAGED_BREAKOUT"]["basis"] == "CANDLE"


def test_t859_no_tape_is_candle_and_mixed_families_are_labelled(tmp_path):
    rep = report(tmp_path, [make("A", [ACT, STOP], "CLOSED"), make("B", [ACT, GAP], "CLOSED", family="OPTIONS")])
    assert by_id(rep)["A"]["stop_slippage"]["basis_reason"] == "no quote tape recorded for this session"
    assert rep["stop_slippage_basis"]["status"] == "UNAVAILABLE"
    fams = rep["summary"]["stop_slippage"]["by_family"]
    assert fams["OPTIONS"]["n"] == 1 and fams["OPTIONS"]["r_beyond_stop"]["max"] == 0.222
    assert str(fams["STAGED_BREAKOUT"]["r_beyond_stop"]["max"]) == "0.0"     # never "-0.0"
    # a contract with no taped quote beside a taped one: the family basis says MIXED
    roots = tape(tmp_path / "m", [(10, 4.1)])
    other = make("B", [ACT, GAP], "CLOSED")
    other.contract["tradingsymbol"] = "Y26OCT105CE"
    rep = report(tmp_path / "m", [make("A", [ACT, STOP], "CLOSED"), other], roots)
    fam = rep["summary"]["stop_slippage"]["by_family"]["STAGED_BREAKOUT"]
    assert (fam["n"], fam["n_tape"], fam["n_candle"], fam["basis"]) == (2, 1, 1, "MIXED")
    assert fam["r_beyond_stop"]["sum"] == round(0.111 + 0.222, 3)
    assert by_id(rep)["B"]["stop_slippage"]["basis_reason"] == "no recorded quote within 60 s of the stop bar"


def test_t3132_every_stop_exit_is_measured_a_trailing_one_too(tmp_path):
    rep = report(tmp_path, [make("WIN", [ACT, T1], "ACTIVE"), make("INV", [ACT, INVALID], "CLOSED"),
                            make("TRL", [ACT, T1, TRAIL], "CLOSED"), make("OPEN", [ACT], "ACTIVE")],
                 tape(tmp_path, [(0, 3.0)]))
    rows = by_id(rep)
    assert all(rows[i]["stop_slippage"] is None for i in ("WIN", "INV", "OPEN"))   # not stopped, or left at the bar close
    trailing = rows["TRL"]["stop_slippage"]
    assert trailing["stop_kind"] == "TRAILING_STOP_HIT" and trailing["stop"] == 5.1 and trailing["basis"] == "CANDLE"
    assert rep["summary"]["stop_slippage"]["by_family"]["STAGED_BREAKOUT"]["n"] == 1
