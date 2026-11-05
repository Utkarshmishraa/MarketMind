"""T-2431 (owner 30 Oct 2026): on a day with no Ready-to-take card the Desk says why, in one plain line counted from the
ONE take-or-watch rule (ideas/ideas/desk_action.py): today's setups by the step that stopped them.

Fails on the old code: stamp took no ``seen`` list, desk_action had no why_none and the /monitor queue carried no
why_none. Fixed clock, SIMULATED values only; no Kite, no network, no orders."""
from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest

from ideas.ideas import desk_action, monitor

T0 = datetime(2026, 10, 30, 6, 0, tzinfo=timezone.utc)   # 11:30 IST, SIMULATED
TODAY = "2026-10-30T05:30:00+00:00"                       # 11:00 IST
YESTERDAY = "2026-10-29T08:00:00+00:00"
LIMITS = {"max_spread_pct": 2.0, "min_volume_lots": 100, "min_oi_lots": 250}
PASS_CHECKS = [{"name": n, "status": "PASS"} for n in desk_action.WINDOW_CHECKS]


@pytest.fixture(autouse=True)
def _paper_switch_off(monkeypatch):
    monkeypatch.delenv("OPTION_PAPER_ONLY", raising=False)


def option(idea: str, **over) -> dict:
    """A long option entry card on which every check passes (SIMULATED); ``over`` replaces top-level keys."""
    card = {"event_id": f"ev-{idea}", "status": "PENDING_APPROVAL", "category": "OPTION_IDEA", "segment": "FNO",
            "event_at": TODAY,
            "payload": {"idea_id": idea, "event_type": "ACTIVATED", "kind": "OPTION", "side": "BUY", "price": 121.68,
                        "symbol": "SIMCO", "contract": {"tradingsymbol": "SIMCO26NOV500CE", "lot_size": 100},
                        "detail": {"stop": 100.0, "targets": [150.0]},
                        "backtest_gate": {"verdict": "ELIGIBLE", "expectancy": 420.0}},
            "liquidity": {"verdict": "OK", "bid": 122.0, "ask": 122.4, "ltp": 122.2, "spread_pct": 0.33,
                          "volume_lots": 900, "oi_lots": 1200, "reasons": [], "limits": LIMITS},
            "risk_gate": {"verdict": "PASS", "reasons": [], "checks": copy.deepcopy(PASS_CHECKS)}}
    card.update(over)
    return card


def equity_short(idea: str, ltp: float) -> dict:
    """A cash short (SELL) card: entry 500, stop 520 (SIMULATED)."""
    return {"event_id": f"ev-{idea}", "status": "PENDING_APPROVAL", "category": "STOCK_IDEA", "segment": "STOCK",
            "event_at": TODAY,
            "payload": {"idea_id": idea, "event_type": "ACTIVATED", "kind": "EQUITY", "side": "SELL", "price": 500.0,
                        "symbol": "SIMEQ", "detail": {"stop": 520.0, "targets": [470.0]},
                        "backtest_gate": {"verdict": "ELIGIBLE", "expectancy": 90.0}},
            "equity_quote": {"ltp": ltp}, "risk_gate": {"verdict": "PASS", "reasons": [], "checks": copy.deepcopy(PASS_CHECKS)}}


def too_late(card: dict) -> dict:
    card["risk_gate"]["checks"][1] = {"name": "last_entry_time", "status": "FAIL", "reason": "after 14:30 IST"}
    return card


def lanes_of_the_day() -> dict:
    held = option("H1", status="HELD_BACKTEST")
    held2 = option("H2", status="HELD_BACKTEST")
    thin = option("L1", liquidity={"verdict": "THIN", "spread_pct": 6.0, "limits": LIMITS, "reasons": ["wide"]})
    future_short = option("F1", category="FUTURE_IDEA")
    future_short["payload"].update({"kind": "FUTURE", "side": "SELL", "price": 24000.0,
                                    "detail": {"stop": 24100.0, "targets": [23800.0]}})
    future_short["liquidity"].update({"bid": 24050.0, "ask": 24052.0, "ltp": 24051.0})   # a short not yet down to 24000
    return {"items": [too_late(option("T1")), too_late(option("T2")), thin, equity_short("E1", ltp=510.0),
                      future_short],
            "blocked": [], "hard_to_exit": [],
            "held": [held, held2, option("OLD", status="HELD_BACKTEST", event_at=YESTERDAY)],
            "notices": [], "watch": [option("PLAN", category="INDEX_PLAN"), option("TEST", test=True)]}


def test_counts_today_by_the_rule_step_in_plain_words():
    seen: list = []
    takes = desk_action.stamp(lanes_of_the_day(), {}, advisory=True, seen=seen)
    assert takes == []
    out = desk_action.why_none(seen, T0)
    # yesterday's held card, the index plan and the test card are no setups of today
    assert out["setups"] == 7 and out["ready"] == 0
    assert out["counts"] == [{"reason": "held by the backtest", "count": 2},
                             {"reason": "too late to enter", "count": 2},
                             {"reason": "entry not reached yet", "count": 2},
                             {"reason": "failed liquidity", "count": 1}]
    assert out["text"] == ("7 setups today: 2 held by the backtest, 2 too late to enter, 2 entry not reached yet, "
                           "1 failed liquidity")
    for word in ("HELD_BACKTEST", "last_entry_time", "THIN", "_"):   # T-1474: no internal codes on screen
        assert word not in out["text"]


def test_short_sides_are_judged_with_their_own_signs():
    """Segment-generic: a cash short above its stop is through the stop; a short at or below its entry is ready."""
    seen: list = []
    desk_action.stamp({"items": [equity_short("S1", ltp=525.0), equity_short("S2", ltp=499.0)]}, {}, advisory=True,
                      seen=seen)
    out = desk_action.why_none(seen, T0)
    assert out["text"] == "2 setups today: 1 ready to take, 1 already through the stop"


def test_no_setups_today_is_said_plainly():
    seen: list = []
    desk_action.stamp({"held": [option("OLD", status="HELD_BACKTEST", event_at=YESTERDAY)]}, {}, advisory=True, seen=seen)
    assert desk_action.why_none(seen, T0) == {"setups": 0, "ready": 0, "counts": [], "text": "No setups today yet.",
                                              "by_lane": {}}   # T-2951: no lane has a setup
    assert desk_action.why_none([], T0)["text"] == "No setups today yet."


def test_why_groups_do_not_change_the_row_verdict():
    """The group rides beside the one rule, never on the row: the stamped rows carry no new key."""
    seen: list = []
    lanes = lanes_of_the_day()
    desk_action.stamp(lanes, {}, advisory=True, seen=seen)
    for lane in lanes.values():
        for row in lane:
            assert "why_group" not in row and "watch_group" not in row
    assert desk_action.verdict(option("V1"), "items", advisory=True)["desk_action"] == "TAKE"


class _NoStore:
    mode = "LIVE"

    def connect(self):
        raise OSError("SIMULATED: no alert store")


def test_the_monitor_build_returns_why_none_from_the_same_stamp():
    lanes = lanes_of_the_day()
    out = monitor._desk_actions(_NoStore(), lanes, T0, writes=False)
    assert out["text"].startswith("7 setups today: 2 held by the backtest")
    assert all(r["desk_action"] == "WATCH" for lane in lanes.values() for r in lane)
