"""T-837 (owner 16 Oct: no account balance on Trades): risk-day carries the Kite cash the risk budget already read
(read-only margins), with its read time, or UNAVAILABLE with the reason. SIMULATED budgets."""
from orchestrator.risk_budget_router import account_view


def test_account_view_carries_kite_cash_and_its_time():
    budget = {"live_cash": 152340.5, "capital": {"live_cash_as_of": "2026-10-16T04:10:00+00:00", "opening_balance": 150000}}
    view = account_view(budget)
    assert view["live_cash"] == 152340.5 and view["live_cash_as_of"] == "2026-10-16T04:10:00+00:00"
    assert view["opening_balance"] == 150000 and view["unavailable"] is None
    assert "read-only" in view["source"]


def test_unknown_cash_is_unavailable_with_the_reason_never_zero():
    view = account_view({"live_cash": None, "capital": None, "unavailable": {"live_cash": "Kite margins unavailable"}})
    assert view["live_cash"] is None and view["unavailable"] == "Kite margins unavailable"
    assert account_view({})["unavailable"] == "Kite live cash unknown"
