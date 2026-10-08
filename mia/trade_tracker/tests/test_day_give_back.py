"""User decision 8 Oct 2026 (second risk opinion §3, DECISION-LEDGER NOTE ~23:15): the Tracker day block shows the
give-back from today's peak realised net and an ADVISORY flag from the 10th entry (guardrails.yaml trades_per_day).
Facts only (D-006): no threshold, nothing blocked."""
from __future__ import annotations

from datetime import timedelta, timezone

import pytest

from trade_tracker import fills_basis
from trade_tracker.personal_trades import (IST, PersonalTracker, entries_advisory, entries_history, peak_give_back)
from trade_tracker.tests.test_personal_trades import NOW, setup  # noqa: F401

CHARGE = 20.0


def _leg(n, realised, opened_min, closed_min=None, day=NOW, status="CLOSED", **extra):
    opened = day + timedelta(minutes=opened_min)
    closed = day + timedelta(minutes=closed_min) if closed_min is not None else None
    return {"id": f"L{day:%d}-{n}", "position_key": f"NFO:SYM{n}", "tradingsymbol": f"SYM{n}", "exchange": "NFO",
            "status": status, "first_seen": opened.astimezone(timezone.utc).isoformat(),
            "opened_at": opened.astimezone(timezone.utc).isoformat(), "opened_at_basis": "FIRST_FILL",
            "closed_at": closed.astimezone(timezone.utc).isoformat() if closed else None,
            "session_date": day.date().isoformat(), "realised": realised, "unrealised": 0.0 if status == "CLOSED" else 150.0,
            "kind": "OPTION", "product": "NRML", "side": "BUY", "quantity": 0 if status == "CLOSED" else 75, **extra}


@pytest.fixture
def flat_charges(monkeypatch):
    """Every closed leg costs CHARGE (keeps the arithmetic visible; costs.yaml is tested elsewhere)."""
    monkeypatch.setattr(PersonalTracker, "_costs_cfg", staticmethod(lambda: {"stub": True}))
    monkeypatch.setattr(fills_basis, "leg_charges",
                        lambda pos, cfg: {"total": CHARGE if pos.get("realised") is not None else None})
    monkeypatch.setattr(PersonalTracker, "_adv_limits", {"trades_per_day": 10, "guardrails_enabled": False})
    monkeypatch.setattr(PersonalTracker, "_hist_cache", None)


def _store(tracker, legs):
    tracker.initialize()
    with tracker.repo.connect() as conn:
        for leg in legs:
            tracker._save(conn, leg, NOW)


def test_peak_then_losses_shows_the_amount_given_back(setup, flat_charges):
    tracker, _, _ = setup
    tracker.state["budget"] = {"one_r": 1000.0}
    # exits in time order: +3000, +2000 (peak +5000 at 10:40), -1500, -2500; an open leg's P&L stays separate
    _store(tracker, [_leg(1, 3020.0, 0, 30), _leg(2, 2020.0, 10, 40), _leg(3, -1480.0, 20, 50),
                     _leg(4, -2480.0, 45, 70), _leg(5, None, 75, status="OPEN")])
    day = tracker.positions(NOW + timedelta(hours=2), "all")["day"]
    assert day["peak_realised_net"] == 5000.0
    assert day["peak_realised_net_at"] == (NOW + timedelta(minutes=40)).astimezone(timezone.utc).isoformat()
    assert day["realised_net_closed"] == 1000.0 == day["closed_net"]
    assert day["given_back_from_peak"] == 4000.0 and day["given_back_from_peak_r"] == 4.0
    assert day["given_back_pct_of_peak"] == 80.0
    assert day["unrealised"] == 150.0          # open P&L shown separately, not in the give-back
    assert "CLOSED legs only" in day["give_back_basis"]


def test_peak_is_measured_in_exit_order_not_entry_order():
    legs = [{"status": "CLOSED", "realised": -500.0, "costs": 0.0, "closed_at": (NOW + timedelta(minutes=50)).isoformat()},
            {"status": "CLOSED", "realised": 800.0, "costs": 0.0, "closed_at": (NOW + timedelta(minutes=20)).isoformat()}]
    out = peak_give_back(legs, None)
    assert out["peak_realised_net"] == 800.0 and out["given_back_from_peak"] == 500.0
    assert out["given_back_from_peak_r"] is None and "1R unknown" in out["give_back_reason"]


def test_a_losing_start_has_peak_zero_and_unknown_legs_blank_every_figure():
    loss = peak_give_back([{"status": "CLOSED", "realised": -300.0, "costs": 20.0, "closed_at": NOW.isoformat()}], 1000.0)
    assert loss["peak_realised_net"] == 0.0 and loss["peak_realised_net_at"] is None
    assert loss["given_back_from_peak"] == 320.0 and loss["given_back_pct_of_peak"] is None
    unknown = peak_give_back([{"status": "CLOSED", "realised": None, "costs": None, "closed_at": NOW.isoformat()}], 1000.0)
    assert unknown["peak_realised_net"] is None and unknown["given_back_from_peak"] is None
    assert "no fills" in unknown["give_back_reason"]
    empty = peak_give_back([], 1000.0)
    assert empty["peak_realised_net"] == 0.0 and empty["given_back_from_peak"] == 0.0


def test_tenth_entry_raises_the_advisory_flag_with_the_history_from_stored_days(setup, flat_charges):
    tracker, _, _ = setup
    earlier = NOW - timedelta(days=1)
    # yesterday: 12 closed entries; entries 11 and 12 net -1000 and -500 after charges -> trades 11+ lost Rs 1,500
    past = [_leg(i, 100.0 + CHARGE, i, i + 1, day=earlier) for i in range(1, 11)]
    past += [_leg(11, -1000.0 + CHARGE, 11, 12, day=earlier), _leg(12, -500.0 + CHARGE, 12, 13, day=earlier)]
    today = [_leg(100 + i, 50.0, i, i + 1) for i in range(1, 10)]
    _store(tracker, past + today)
    day = tracker.positions(NOW + timedelta(hours=1), "all")["day"]
    adv = day["entries_advisory"]
    assert day["entries_today"] == 9 and adv["reached"] is False and adv["text"] is None
    assert adv["label"] == "9 of 10 entries today (advisory)"
    _store(tracker, [_leg(110, None, 30, status="OPEN")])
    adv = tracker.positions(NOW + timedelta(hours=1), "all")["day"]["entries_advisory"]
    assert adv["reached"] is True and adv["limit"] == 10
    assert adv["text"].startswith("10th entry today — your advisory limit is 10; trades 11+ lost ₹1,500")
    assert "on 4 Oct" in adv["text"] and "nothing is blocked" in adv["text"]
    assert adv["history"]["legs"] == 2 and adv["history"]["total_net"] == -1500.0


def test_history_is_omitted_when_not_computable_and_carried_legs_are_not_entries():
    recs = {"2026-10-04": [{"status": "CLOSED", "realised": None, "costs": None,
                            "opened_at": (NOW + timedelta(minutes=i)).isoformat()} for i in range(12)]}
    assert entries_history(recs, 10) is None
    adv = entries_advisory(11, 10, None, False)
    assert adv["text"] == "11th entry today — your advisory limit is 10. Information only: nothing is blocked."
    assert entries_advisory(3, None, None, False)["reached"] is False
    assert "carried in" in entries_advisory(3, 10, None, False)["basis"]
