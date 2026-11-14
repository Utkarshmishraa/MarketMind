"""T-3400 (Account B live check 12 Nov 2026 20:03). Fixtures only, fixed values; no live account body.

1. The expired SENSEX leg (T-3398 `expired`) still served its trade file's time facts, so the web showed 'Expires today'
   and 'Plan exit in 0 min' chips on a settled contract. The file now carries no time facts for an expired leg.
2. The header read '7 open · risk not known' with the expired leg (no stop) among the open legs. The day block now
   leaves an expired leg out of the open legs and the open risk, and counts its loss at the settle price in the
   worst-case day."""
from __future__ import annotations

from shared.contracts import daily_budget
from trades import view_file

EXPIRED = {"expiry": "2026-11-12", "settle_price": 0.05, "text": "Expired 12 Nov: settled at 0.05",
           "ended_at": "2026-11-12T15:30:00+05:30"}
TIME = {"expires_today": True, "minutes_to_plan_exit": -280, "plan_exit_at": "2026-11-12T15:15+05:30",
        "mis_applies": False, "dte_trading": 0}


def test_an_expired_legs_file_has_no_time_facts():
    """Old code: the file's time block was served for the expired leg (expires_today, minutes_to_plan_exit)."""
    assert view_file.file_facts({"time_facts": TIME, "expired": EXPIRED})["time"] is None
    live = view_file.file_facts({"time_facts": TIME, "expired": None})["time"]
    assert live["expires_today"] is True and live["minutes_to_plan_exit"] == -280


def _leg(name, **extra):
    return {"status": "OPEN", "name": name, "side": "BUY", "kind": "OPTION", "exchange": "NFO",
            "tradingsymbol": "NIFTY26N1725300CE", "realised_gross": 0.0, "partial_exit_charges": 0.0,
            "entry_charges": 20.0, "avg_entry": 100.0, "open_quantity": 75, "current_stop": 90.0, **extra}


def test_an_expired_leg_is_not_an_open_leg_with_no_stop(monkeypatch):
    """Old code: the expired leg (no stop) made open_risk unknown ('n open · risk not known') and was listed."""
    monkeypatch.setattr(daily_budget, "side_charges", lambda *a, **k: 10.0)
    monkeypatch.setattr(daily_budget, "fallback_slippage", lambda *a, **k: 5.0)
    monkeypatch.setattr(daily_budget, "option_stop_slippage", lambda *a, **k: (5.0, "stop exit"))   # T-3369
    expired = _leg("SENSEX 82600 CE (settled)", exchange="BFO", tradingsymbol="SENSEX26N1282600CE", avg_entry=15.4,
                   open_quantity=60, current_stop=None, expired=True, settle_price=0.05)
    out = daily_budget.day_facts([_leg("NIFTY 25300 CE"), expired], {})
    assert [leg["name"] for leg in out["legs"]] == ["NIFTY 25300 CE"]
    assert out["open_risk"] == round(75 * 10.0 + 20 + 10 + 5, 2)          # the live leg's risk only
    # the worst-case day counts the settled loss: (0.05 - 15.4) x 60 - 20 entry - 10 exit - 5 slippage
    settled = round((15.4 - 0.05) * 60 + 20 + 10 + 5, 2)
    assert out["used"] == round(75 * 10.0 + 20 + 10 + 5 + settled, 2)
    # without the expired mark (the old input) the same leg leaves the open risk unknown
    old = daily_budget.day_facts([_leg("NIFTY 25300 CE"), {**expired, "expired": False}], {})
    assert old["open_risk"] is None and "no stop set" in old["unavailable"]["open_risk"]
