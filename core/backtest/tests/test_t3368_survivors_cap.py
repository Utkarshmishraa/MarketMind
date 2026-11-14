"""T-3368 (board review 12 Nov 2026, quant-backtest F8): research stock figures use the F&O list in force on each signal day.
The shipped switch is on (point in time, unknown months dropped and counted), and with it off a FNO_STOCKS line from today's list
grades NO EDGE at most ("survivors only"); index lines are not affected."""
from __future__ import annotations

import json

from backtest import research_rules as rr


def _block(n, mean, t):
    return {"all": {"n": n, "mean": mean, "t": t}, "halves": {"first": {"n": n // 2, "mean": 0.1}, "second": {"n": n // 2, "mean": 0.1}}}


def _result(universe):
    return {"name": "R", "universe": universe, "forward": {},
            "development": {"lines": {"up": {"primary": _block(400, 0.2, 3.2), "wider": _block(400, 0.2, 3.0)}}}}


def test_a_stock_line_on_todays_list_is_survivors_only_and_capped_at_no_edge():
    on_list, survivors, index = _result(["FNO_STOCKS"]), _result(["FNO_STOCKS"]), _result(["NIFTY"])
    rr.tiers([on_list], 1)
    rr.tiers([json.loads(json.dumps(survivors))], 1)   # the default: point-in-time membership, no cap
    rr.tiers([survivors], 1, survivors=True)
    rr.tiers([index], 1, survivors=True)
    assert on_list["tiers"]["up"]["tier"] == rr.SMALL_EDGE
    assert survivors["tiers"]["up"]["tier"] == rr.NO_EDGE
    assert any(r.startswith("survivors only") for r in survivors["tiers"]["up"]["reasons"])
    assert index["tiers"]["up"]["tier"] == rr.SMALL_EDGE                      # an index line has no survivorship


def test_the_shipped_research_switch_is_point_in_time():
    from backtest.core import load_config
    from backtest.core.engine import modelled_settings
    spec = modelled_settings(load_config()).get("fo_membership") or {}
    assert spec.get("research_rules") is True
    assert "survivorship" not in rr.LABEL.split("with that switch off")[0]
