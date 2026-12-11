"""T-4388: a bought option's case ends with the five facts to read before taking it, 'not known' where unmeasured."""
from __future__ import annotations

from ideas import desk_view_case as case
from ideas import family_standing as fs


def _plain(text, limit=None):
    return text


def test_an_option_case_ends_with_the_five_checks(monkeypatch):
    monkeypatch.setattr(fs, "market_today", lambda today=None: "up")
    item = {"category": "OPTION_IDEA", "symbol": "NIFTY", "liquidity": {"spread_pct": 0.4},
            "risk_1_lot": {"text": "Lose Rs 1,200 at the stop"},
            "payload": {"detail": {"confirmation": {"groups": {"d": {"label": "Direction", "verdict": "CONFIRMS"}}}},
                        "contract": {"option_type": "CE", "tradingsymbol": "NIFTY26D2225700CE"}}}
    line = case.checklist(item, _plain)
    assert line.startswith("Check: direction confirms · NIFTY trend up · option record not known · spread 0.4%")
    assert line.endswith("at the stop Lose Rs 1,200 at the stop")
    assert case.idea_case(item, _plain)["why"][-1] == line


def test_a_stock_case_has_no_option_checklist():
    assert case.checklist({"category": "STOCK_IDEA", "symbol": "ITC", "payload": {}}, _plain) is None
