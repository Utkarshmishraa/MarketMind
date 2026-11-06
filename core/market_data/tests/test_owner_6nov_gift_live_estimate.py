"""Owner 6 Nov 2026 07:45 IST: "why gift nifty is not getting update and so my estimate prediction even though gift is
open and showing data on zerodha?". Live read: the strip's GIFT value was LIVE (24,453.5 at 07:46, -0.53 %) while the
implied open still came from the 21:30 night read (24,382.5, -0.82 %). Before the open the shown estimate now follows
the live value with the same basis; the fixed read stays as ``recorded`` (scored), and no Kite call is added."""
from market_data.gift_nifty import with_live


def recorded():
    return {"status": "OK", "label": "RESEARCH", "basis": 46.9, "previous_close": 24536.6, "gift_at": "2026-11-05T21:30:25+05:30",
            "gift_ltp": 24382.5, "implied_open": 24335.6, "implied_gap_pct": -0.819, "implied_gap_points": -201.0,
            "range_pct": [-1.178, -0.46], "read_slot": "night",
            "summary": {"sessions": 18, "label": "RESEARCH", "mean_abs_error_pct": 0.359, "mean_abs_error_points": 82.2},
            "live": {"ltp": 24453.5, "state": "LIVE", "quote_time": "2026-11-06T07:46:35+05:30"}}


def test_the_estimate_follows_the_live_gift_value_before_the_open():
    out = with_live(recorded())
    assert out["read_slot"] == "live" and out["gift_ltp"] == 24453.5
    assert out["implied_open"] == round(24453.5 - 46.9, 2)            # the same basis as the recorded read
    assert -0.6 < out["implied_gap_pct"] < -0.5                       # was -0.819 from the 21:30 read
    assert out["recorded"]["read_slot"] == "night" and out["recorded"]["implied_gap_pct"] == -0.819
    width = recorded()["range_pct"][1] - recorded()["range_pct"][0]
    assert round(out["range_pct"][1] - out["range_pct"][0], 3) == round(width, 3)
    assert "implies open" in out["line"]


def test_no_live_value_or_an_older_one_keeps_the_recorded_read():
    stale = {**recorded(), "live": {"ltp": 24453.5, "state": "CLOSED", "quote_time": "2026-11-06T07:46:35+05:30"}}
    assert with_live(stale)["read_slot"] == "night"
    older = {**recorded(), "live": {"ltp": 24453.5, "state": "LIVE", "quote_time": "2026-11-05T21:00:00+05:30"}}
    assert with_live(older)["read_slot"] == "night"
    opened = {**recorded(), "status": "OPENED"}
    assert with_live(opened) == opened
    calibrated = {**recorded(), "implied_gap_pct_raw": -0.8}
    assert with_live(calibrated)["read_slot"] == "night"
