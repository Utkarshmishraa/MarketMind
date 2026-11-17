"""T-3201 (owner 7 Nov 2026, measured 2-6 Nov on his trades: LIQUIDITY_WORSENED 38, LIQUIDITY_IMPROVED 23, STOP_APPROACHING 18 of 137 after T-3194): a held leg's exit read is a word on its state line, a sound only when it crosses into hard to exit;
the same stop warns once. T-3199: a far backstop that rounds to nothing is a level, not a refusal. And the plain exit on every option alert. Quotes are SIMULATED, clock fixed; no Kite, no orders. Each test fails on the code before the change."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from ideas.alerts import facts, service
from ideas.alerts.facts import LIQUIDITY_WORSENED
from ideas.ideas.messages import exit_plan_line
from ideas.ideas.options import premium_levels
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.session import IST
from ideas.ideas.store import IdeaStore

T0 = datetime(2026, 11, 3, 5, 0, tzinfo=timezone.utc)   # 10:30 IST, SIMULATED
LIMITS = {"max_spread_pct": 2.0, "min_volume_lots": 1, "min_oi_lots": 1}


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def q(spread=1.0, bid=9.9, verdict="OK", reasons=()):
    return {"verdict": verdict, "bid": bid, "ask": 10.0, "spread_pct": spread, "volume_lots": 200, "oi_lots": 900, "limits": LIMITS, "as_of": T0.isoformat(), "reasons": list(reasons)}


def leg(quote):
    return {"subject": "pos:P1", "position_id": "P1", "tradingsymbol": "X26NOV100CE", "quote": quote, "fresh": True, "age_s": 1.0, "title": "SIMULATED X NOV 100 CE"}


def kinds(conn):
    return [(r[0], r[1]) for r in conn.execute("SELECT kind, state FROM alerts")]


@pytest.mark.parametrize("quote,word", [(q(1.0), "easy to exit"), (q(3.3, verdict="THIN"), "thin"), (q(1.0, verdict="THIN"), "thin"), (q(6.2, verdict="THIN"), "hard to exit"), (q(None, bid=None, verdict="NO_QUOTE", reasons=["no two-sided bid/ask in the live quote"]), "hard to exit"),
                                        (q(None, bid=None, verdict="NO_QUOTE", reasons=["contract not found in the live option chain"]), "exit read not known"), (None, "exit read not known")])
def test_the_exit_read_is_one_word(quote, word):
    assert facts.exit_read(quote, 2.0) == word


def test_a_spread_of_2_to_3_percent_on_a_2_percent_limit_makes_no_alert(store):
    """Old code: ETERNAL 2.06 %, POLYCAB 2.11 %, PERSISTENT 3.33 %: each one fired, cleared and fired again."""
    with store.connect() as conn:
        for i, spread in enumerate((2.06, 1.4, 2.11, 3.33, 1.0)):
            service.report_liquidity_in(conn, [leg(q(spread, verdict="THIN" if spread > 2 else "OK"))], T0 + timedelta(minutes=i))
        assert kinds(conn) == []


def test_low_volume_with_a_tight_spread_is_thin_not_hard_to_exit(store):
    """Old code: PERSISTENT 0.70 % spread, volume under its limit, was a Harder to exit alert."""
    with store.connect() as conn:
        service.report_liquidity_in(conn, [leg(q(0.7, verdict="THIN", reasons=["volume 76 lots below minimum"]))], T0)
        assert kinds(conn) == []


def test_crossing_into_hard_to_exit_is_one_alert_and_it_clears_in_silence(store):
    with store.connect() as conn:
        service.report_liquidity_in(conn, [leg(q(6.2, verdict="THIN"))], T0)
        service.report_liquidity_in(conn, [leg(q(4.0, verdict="THIN"))], T0 + timedelta(minutes=1))   # still over 2 x 2 x 0.9 = 3.6
        assert kinds(conn) == [(LIQUIDITY_WORSENED, "FIRING")]
        service.report_liquidity_in(conn, [leg(q(1.0))], T0 + timedelta(minutes=2))
        assert [k for k, _ in kinds(conn)] == [LIQUIDITY_WORSENED], "old code: a LIQUIDITY_IMPROVED row at this point"
        assert kinds(conn)[0][1] == "RESOLVED"


def test_a_row_of_the_position_carries_its_exit_read():
    import asyncio
    from ideas.ideas import monitor_build

    async def quotes(_contracts):
        return {"X26NOV100CE": ({"tradingsymbol": "X26NOV100CE", "source": "KITE_WS_LIVE", "timestamp": (T0 - timedelta(seconds=5)).isoformat(), "lot_size": 1000, "strike": 100.0, "option_type": "CE",
                                 "leg": {"tradingsymbol": "X26NOV100CE", "bidprice": 9.0, "askPrice": 10.0, "lastPrice": 10.0, "totalTradedVolume": 200000, "openInterest": 900000}}, None)}
    state = {"active": [{"position_id": "P1", "key": "P1", "tradingsymbol": "X26NOV100CE", "lot_size": 1000, "quantity": 1000, "side": "BUY", "ltp": 10.0, "underlying": "X"}], "pending": []}
    asyncio.run(monitor_build._exit_values(state, quotes, T0))
    assert state["active"][0]["exit_read"] == "hard to exit"    # a 10.5 % spread
    from ideas.ideas.read_views import _alerts_active_row
    assert _alerts_active_row(state["active"][0])["exit_read"] == "hard to exit"   # it reaches the Trades page's feed


def position(ltp=9.1, stop=9.0):
    return {"position_id": "P1", "key": "P1", "ltp": ltp, "avg_price": 12.0, "stop": stop, "side": "BUY", "tradingsymbol": "X26NOV100CE", "underlying": "X", "name": "SIMULATED X"}


def approaching(conn):
    return [(r[0], r[1], json.loads(r[2])["stop"]) for r in conn.execute("SELECT state, fire_no, detail_json FROM alerts WHERE kind='STOP_APPROACHING'")]


def test_the_same_stop_warns_once_a_session_and_a_moved_stop_warns_again(store):
    """Old code: PERSISTENT 114.2, NIFTY 24300 and NIFTY 24700: the same stop warned again 3 hours, 33 minutes and 26 minutes later."""
    with store.connect() as conn:
        service.report_derived_in(conn, [position()], T0)
        assert approaching(conn) == [("FIRING", 1, 9.0)]
        service.report_derived_in(conn, [position(ltp=11.5)], T0 + timedelta(minutes=5))     # away from it: clears
        assert approaching(conn)[0][0] == "RESOLVED"
        service.report_derived_in(conn, [position()], T0 + timedelta(minutes=30))            # back near the same stop
        assert approaching(conn)[0][:2] == ("RESOLVED", 1), "old code: fired again after its cooldown"
        service.report_derived_in(conn, [position(ltp=10.1, stop=10.0)], T0 + timedelta(minutes=45))   # the trail moved it: a new fact
        assert approaching(conn)[0][1:] == (2, 10.0)


# ── T-3199 ──
FAR = Contract("SIM26NOV100CE", 1, "SIM", date(2026, 11, 24), 100.0, "CE", 1000)
WHEN = datetime(2026, 11, 3, 10, 30, tzinfo=IST)


def test_a_far_backstop_that_rounds_to_nothing_is_the_premium_floor_never_a_refusal():
    """A stock at low volatility, 20 ATR below: the mapped premium rounds to zero. T-3199 old code: the route said LEVELS and no idea
    existed; T-3286 (owner 9 Nov): then it was a one-tick stop with T1 at twice the entry. Now the rule's premium floor."""
    params = load_params()
    assert premium_levels(3.0, 100.0, 70.0, FAR, WHEN, params) is None            # any other row: unchanged
    levels = premium_levels(3.0, 100.0, 70.0, FAR, WHEN, params, far_backstop=True)
    floor = round(3.0 * (1 - params["options"]["min_risk_pct"] / 100) - 0.025, 2)   # rounded down to the tick
    assert levels.stop == floor and levels.stop > 0.05
    assert levels.targets[0] == round(3.0 + (3.0 - levels.stop), 2)


def test_a_far_backstop_that_still_has_a_price_keeps_it():
    params = load_params()
    plain = premium_levels(30.0, 100.0, 95.0, FAR, WHEN, params)
    assert premium_levels(30.0, 100.0, 95.0, FAR, WHEN, params, far_backstop=True) == plain


# ── the plain exit ──
def test_the_exit_line_states_the_levels_and_the_owners_words():
    assert exit_plan_line([120.0, 140.0], 60.0) == "Plan: exit at target ₹120 or stop ₹60; holding longer is your own call."
    held = exit_plan_line([120.0], 60.0, "2026-11-10")
    assert "or the plan's end on 2026-11-10" in held and held.endswith("holding longer is your own call.")
    assert "whole premium is at risk" in exit_plan_line([6.0], 0.05)
    assert exit_plan_line([], 60.0).startswith("Plan: exit at the plan's end or stop")
