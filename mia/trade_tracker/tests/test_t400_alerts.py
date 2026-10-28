"""T-400.9 Tracker alerts for the user's own trades: design example 5 with review M1, M2 and M7, should-fixes 4 and 5.

Only three alerts interrupt (CRITICAL): STOP_HIT (also when the underlying invalidation breaks first),
DAILY_BUDGET_USED (realised net loss) and PLAN_EXIT_REACHED. STOP_NEAR, DAILY_BUDGET_LOW and PLAN_EXIT_NEAR are ACTION.
Nothing blocks anything and no order is placed.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from trade_tracker.personal_trades import ALERT_CLASS, IST, PersonalConfig, PersonalTracker
from trade_tracker.storage import TradeRepository

SYMBOL = "NIFTY2610CE25000"
NOW = datetime(2026, 10, 8, 10, 0, tzinfo=IST)     # Thursday, in session


def row(qty, ltp, product="MIS", avg=120.0):
    return {"tradingsymbol": SYMBOL, "exchange": "NFO", "instrument_token": 7, "product": product, "quantity": qty,
            "overnight_quantity": 0, "average_price": avg, "last_price": ltp, "kind": "OPTION", "underlying": "NIFTY",
            "expiry": "2026-10-13", "strike": 25000.0, "option_type": "CE", "lot_size": 65,
            "lots": qty // 65 if qty and qty % 65 == 0 else None, "realised": None}


def fill(side, price, at, tid, qty=65, product="MIS"):
    return {"trade_id": tid, "order_id": tid, "symbol": SYMBOL, "exchange": "NFO", "product": product, "side": side,
            "quantity": qty, "price": price, "at": at.astimezone(timezone.utc).isoformat()}


class Up:
    def __init__(self):
        self.server_down = False
        self.clock = NOW
        self.rows: list[dict] = []
        self.fills: list[dict] = []
        self.budget = {"one_r": 3000.0, "daily_limit_r": 3, "equity": 300000.0}
        self.spot: float | None = 25000.0
        self.atr = {"15m": 38.0}
        self.bar_close: dict = {}                 # last CLOSED bar's close per timeframe (T-2005)
        self.inbox: list[dict] = []
        self.gtts: list[dict] | None = None      # /broker/kite/gtts items (None = endpoint absent, 404)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        stamp = self.clock.astimezone(timezone.utc).isoformat()
        if path == "/broker/kite/positions":
            if self.server_down:
                return httpx.Response(503, json={"detail": "Kite session not valid on this machine today (T-207)"})
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": stamp, "day": [],
                                             "open": [r for r in self.rows if r["quantity"]], "net": self.rows})
        if path == "/broker/kite/trade-journal":
            return httpx.Response(200, json={"status": "AVAILABLE", "items": self.fills})
        if path == "/api/orchestrator/risk-budget":
            return httpx.Response(200, json=self.budget)
        if path.startswith("/indicators/"):
            if self.spot is None:
                return httpx.Response(404)
            return httpx.Response(200, json={"as_of": self.clock.isoformat(), "price": {"ltp": self.spot},
                                             "tf": {tf: {"atr14": v, "close": self.bar_close.get(tf)}
                                                    for tf, v in self.atr.items()}})
        if path == "/api/orchestrator/levels":
            return httpx.Response(200, json={
                "status": "AVAILABLE", "label": "MIA rule levels", "stop": 96.0, "targets": [150.0, 170.0, 190.0],
                "underlying_invalidation": 24940.0, "setup_timeframe": "15m", "inputs": {"spot": 25000.0},
                "method": "test", "config_version": "t", "entry_price": 120.0,
                "trailing": {"mode": "off", "trailing_stop": 96.0, "moved": False, "state": {}},
                "risk": {"rupees_to_stop": 1560.0, "reward_risk_t1": 1.25}})
        if path == "/broker/kite/gtts" and self.gtts is not None:
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": stamp, "items": self.gtts})
        if path == "/api/orchestrator/inbox/personal-events":
            self.inbox.append(json.loads(request.content))
            return httpx.Response(200, json={"status": "accepted"})
        return httpx.Response(404)

    def types(self):
        return [e["event_type"] for e in self.inbox]


@pytest.fixture
def env(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    up = Up()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/orchestrator/inbox/personal-events", 0
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(up.handler))
    return tracker, up


def poll(tracker, up, at):
    up.clock = at
    return asyncio.run(tracker.sync_once(at, price_alerts=True))


def open_b(up, ltp=121.5, product="MIS"):
    up.rows = [row(65, ltp, product)]
    up.fills = [fill("BUY", 120.0, NOW - timedelta(minutes=5), "b1", product=product)]


def test_alert_classes_only_two_interrupt():
    # T-887: DAILY_BUDGET_USED is removed with the personal daily budget; STOP_HIT and PLAN_EXIT_REACHED interrupt.
    # T-1115: a trailed stop hit is still the stop hit (its own kind TRAILING_STOP_HIT, critical in alerts.yaml too).
    assert sorted(k for k, v in ALERT_CLASS.items() if v == "CRITICAL") == ["PLAN_EXIT_REACHED", "STOP_HIT",
                                                                            "TRAILING_STOP_HIT"]


def test_example_5_stop_near_fires_once_at_one_atr_from_the_invalidation(env):
    """Invalidation 24,940, ATR(15m) 38 -> alert level 24,978: 24,990 no alert; 24,978 one STOP_NEAR; 24,970 no
    repeat. The initial distance 60 >= 38, so it is not suppressed. Underlying points against underlying ATR (M2)."""
    tracker, up = env
    open_b(up)
    poll(tracker, up, NOW)
    up.spot = 24990.0
    poll(tracker, up, NOW + timedelta(minutes=1))
    assert "STOP_NEAR" not in up.types()
    up.spot = 24978.0
    poll(tracker, up, NOW + timedelta(minutes=2))
    up.spot = 24970.0
    poll(tracker, up, NOW + timedelta(minutes=3))
    near = [e for e in up.inbox if e["event_type"] == "STOP_NEAR"]
    assert len(near) == 1
    msg = near[0]["message"]
    assert "NIFTY 24,978.00 is 38 pts (1.0 ATR 15m) from the invalidation 24,940.00" in msg
    # review M1: the loss is measured from the ENTRY 120 with entry charges, not from the LTP (was 1,724.28)
    assert "Loss if the stop fills now: ₹1,653.90 net of charges and slippage." in msg   # T-887: no R vs a 1R


def gtt_stop(trigger, price, qty=65, product="MIS"):
    return {"id": 9, "status": "active", "type": "single", "exchange": "NFO", "tradingsymbol": SYMBOL,
            "instrument_token": 7, "legs": [{"exchange": "NFO", "tradingsymbol": SYMBOL, "product": product,
                                             "transaction_type": "SELL", "quantity": qty, "trigger": trigger,
                                             "price": price}]}


def test_loss_text_is_at_the_stop_the_alert_names_not_a_farther_gtt_stop(env):
    """T-2004 (26 Oct NIFTY 22600CE leg 3: 'trailing stop 150.6' with Rs 7,009.76 = the loss at the GTT stop 120):
    a broker GTT stop at 80 farther than the MIA stop 96 must not change the loss quoted for the stop 96."""
    tracker, up = env
    up.gtts = [gtt_stop(80.0, 80.0)]
    open_b(up)
    poll(tracker, up, NOW)
    up.spot = 24978.0
    poll(tracker, up, NOW + timedelta(minutes=1))
    near = [e for e in up.inbox if e["event_type"] == "STOP_NEAR"]
    assert len(near) == 1
    assert "Loss if the stop fills now: ₹1,653.90 net of charges and slippage." in near[0]["message"]   # was 2,686.70 (GTT 80)


def test_stop_near_is_suppressed_when_the_initial_distance_was_already_below_one_atr(env):
    tracker, up = env
    up.atr = {"15m": 80.0}                       # entry distance 60 < 80: the card said TOO_TIGHT
    open_b(up)
    poll(tracker, up, NOW)
    up.spot = 24990.0
    poll(tracker, up, NOW + timedelta(minutes=1))
    assert "STOP_NEAR" not in up.types()


def test_stop_near_needs_the_setup_timeframe_atr_never_another_one(env):
    tracker, up = env
    up.atr = {"5m": 20.0}                        # the levels say 15m: a 5m ATR is never used in its place
    open_b(up)
    poll(tracker, up, NOW)
    up.spot = 24960.0
    poll(tracker, up, NOW + timedelta(minutes=1))
    assert "STOP_NEAR" not in up.types()


def test_stop_hit_fires_when_the_underlying_invalidation_breaks_before_the_premium_stop(env):
    """Should-fix 4: sized on the invalidation, so it must interrupt when the invalidation breaks first."""
    tracker, up = env
    open_b(up, ltp=101.0)
    poll(tracker, up, NOW)
    up.spot, up.bar_close = 24935.0, {"15m": 24936.0}      # T-2005: a closed 15m bar through the invalidation
    poll(tracker, up, NOW + timedelta(minutes=1))
    hits = [e for e in up.inbox if e["event_type"] == "STOP_HIT"]
    assert len(hits) == 1 and "closed a 15m bar at 24,936.00, through the underlying invalidation 24,940.00, before " \
                              "the premium stop 96.0" in hits[0]["message"]
    up.rows = [row(65, 95.5)]
    poll(tracker, up, NOW + timedelta(minutes=2))
    assert len([e for e in up.inbox if e["event_type"] == "STOP_HIT"]) == 1      # never twice per leg


def test_underlying_invalidation_touch_without_a_closed_bar_is_stop_near_not_stop_hit(env):
    """T-2005 (26 Oct IREDA 105CE: critical STOP_HIT on a 0.02-point LTP touch, premium 1.55 vs stop 1.23): an intrabar
    touch with the last closed bar still above the level is a STOP_NEAR warning; the closed bar through is STOP_HIT."""
    tracker, up = env
    open_b(up, ltp=110.0)
    poll(tracker, up, NOW)
    up.spot, up.bar_close = 24939.98, {"15m": 24952.0}
    poll(tracker, up, NOW + timedelta(minutes=1))
    assert "STOP_HIT" not in up.types()
    near = [e for e in up.inbox if e["event_type"] == "STOP_NEAR"]
    assert len(near) == 1 and "touched the invalidation 24,940.00; no 15m bar has closed through it" in near[0]["message"]
    up.bar_close = {"15m": 24938.0}
    poll(tracker, up, NOW + timedelta(minutes=15))
    assert [e for e in up.inbox if e["event_type"] == "STOP_HIT"]


def test_premium_stop_hit_still_works_when_the_spot_is_unavailable(env):
    """After 15:15 spot-based checks are UNAVAILABLE (RV-003); the premium STOP_HIT keeps working."""
    tracker, up = env
    up.spot = None
    open_b(up)
    poll(tracker, up, NOW)
    up.rows = [row(65, 95.5)]
    poll(tracker, up, NOW + timedelta(minutes=1))
    hit = [e for e in up.inbox if e["event_type"] == "STOP_HIT"][0]
    assert "at or through the MIA rule stop 96.0" in hit["message"] and "No SL-M on options" in hit["message"]


def _closed(up, legs, at):
    """legs = [(buy, sell)] round trips of one lot each, all closed by ``at``."""
    fills = []
    for i, (buy, sell) in enumerate(legs):
        fills += [fill("BUY", buy, at - timedelta(minutes=30 - 2 * i), f"b{i}"),
                  fill("SELL", sell, at - timedelta(minutes=29 - 2 * i), f"s{i}")]
    up.fills, up.rows = fills, [row(0, legs[-1][1])]


def test_example_5_day_facts_and_no_daily_budget_alerts(env):
    """A 110 -> 74 (net -2,399.65), B 120 -> 95 (net -1,687.57): realised -4,087.22. Four losses pass the old 3 R
    daily budget of 9,000 (an old 1R of 3,000 is still served): T-887, no DAILY_BUDGET_LOW / DAILY_BUDGET_USED alert
    and no remaining / R; the realised net stays a fact."""
    tracker, up = env
    at = NOW + timedelta(minutes=40)
    _closed(up, [(110.0, 74.0), (120.0, 95.0)], at)
    poll(tracker, up, at)
    day = tracker.positions(at, "all")["day"]["budget"]
    assert day["realised_net"] == -4087.22 and "remaining" not in day and "one_r" not in day
    _closed(up, [(110.0, 74.0), (120.0, 95.0), (100.0, 70.0), (100.0, 52.0)], at + timedelta(minutes=20))
    poll(tracker, up, at + timedelta(minutes=20))
    poll(tracker, up, at + timedelta(minutes=21))
    assert not {"DAILY_BUDGET_LOW", "DAILY_BUDGET_USED"} & set(up.types())


def test_daily_budget_unknown_never_fires(env):
    tracker, up = env
    up.budget = {"one_r": None, "daily_limit_r": 3}
    at = NOW + timedelta(minutes=40)
    _closed(up, [(110.0, 10.0)], at)
    poll(tracker, up, at)
    assert not {"DAILY_BUDGET_LOW", "DAILY_BUDGET_USED"} & set(up.types())


def test_plan_exit_near_and_reached_name_the_mis_square_off_for_mis_only(env):
    tracker, up = env
    open_b(up)
    poll(tracker, up, datetime(2026, 10, 8, 14, 50, tzinfo=IST))
    assert "PLAN_EXIT_NEAR" not in up.types()
    poll(tracker, up, datetime(2026, 10, 8, 14, 56, tzinfo=IST))
    poll(tracker, up, datetime(2026, 10, 8, 15, 15, tzinfo=IST))
    poll(tracker, up, datetime(2026, 10, 8, 15, 16, tzinfo=IST))
    near = [e for e in up.inbox if e["event_type"] == "PLAN_EXIT_NEAR"]
    reached = [e for e in up.inbox if e["event_type"] == "PLAN_EXIT_REACHED"]
    assert len(near) == 1 and len(reached) == 1
    assert "Plan exit 15:15 in 19 min" in near[0]["message"]
    assert "Zerodha squares off MIS F&O at 15:26 (Rs 50 + 18 % GST per order)." in near[0]["message"]
    assert "15:15 plan exit reached" in reached[0]["message"]


def test_plan_exit_never_fires_for_a_carried_nrml_position(env):
    """T-2100 (owner 28 Oct: "even if I buy monthly expiry the system tells me to exit the trade at 3:15"): an NRML
    option expiring after today is a carried plan: no PLAN_EXIT_NEAR / PLAN_EXIT_REACHED (was: both, with "overnight
    carry" text, should-fix 5). The same poll for MIS fires both (test_plan_exit_near_and_reached_name_the_mis_square_off_for_mis_only)."""
    tracker, up = env
    open_b(up, product="NRML")
    for hm in ((14, 56), (15, 15), (15, 16)):
        poll(tracker, up, datetime(2026, 10, 8, *hm, tzinfo=IST))
    assert not {"PLAN_EXIT_NEAR", "PLAN_EXIT_REACHED"} & set(up.types())


def test_open_position_view_shows_risk_from_entry_in_rupees_and_r(env):
    """Design 9.2 with review M1: risk at the stop 96 = Rs 1,653.90 = 0.55 R; R-multiple now (121.5) = +0.06."""
    tracker, up = env
    open_b(up)
    poll(tracker, up, NOW)
    item = tracker.positions(NOW)["items"][0]
    assert item["risk_now"]["risk_at_stop"] == 1653.90 and "risk_at_stop_r" not in item["risk_now"]   # T-887: no 1R
    assert item["risk_now"]["r_multiple_now"] == 0.06 and item["risk_now"]["stop"] == 96.0
    assert item["risk_inputs"]["entry_charges"] == 27.11
    assert item["time_facts"]["mis_square_off_at"] == "15:26"


def test_exit_slip_is_shown_in_rupees_and_of_the_trade_risk(env):
    """Example 5: B exits at 95.00 after the stop 96.00: Rs 65.00 slip = 0.04 of the trade's risk (1,560).
    T-887: no slip in R against a personal 1R (the old 0.02 R)."""
    tracker, up = env
    open_b(up)
    poll(tracker, up, NOW)
    up.rows = [row(65, 95.5)]
    poll(tracker, up, NOW + timedelta(minutes=1))                       # STOP_HIT
    up.rows = [row(0, 95.0)]
    up.fills = [fill("BUY", 120.0, NOW - timedelta(minutes=5), "b1"), fill("SELL", 95.0, NOW + timedelta(minutes=2), "s1")]
    poll(tracker, up, NOW + timedelta(minutes=3))
    trade = tracker.closed_trades(NOW.date(), NOW.date())["items"][0]
    assert trade["exit_slip"]["rupees"] == 65.0 and trade["exit_slip"]["of_trade_risk"] == 0.042
    assert "r" not in trade["exit_slip"] and "1R" not in trade["exit_slip"]["text"]
    assert trade["r_multiple"] == -1.04 and trade["net_pnl"] == -1687.57 and trade["r_net"] == -1.08


def test_watch_lost_once_per_outage_while_positions_are_open(env):
    """Review should-fix 12: positions unreadable (Kite session invalid) while a position is open -> one ACTION fact."""
    tracker, up = env
    open_b(up)
    poll(tracker, up, NOW)
    up.server_down = True
    poll(tracker, up, NOW + timedelta(minutes=1))
    poll(tracker, up, NOW + timedelta(minutes=2))
    lost = [e for e in up.inbox if e["event_type"] == "WATCH_LOST"]
    assert len(lost) == 1 and "NOT being watched: Kite session not valid" in lost[0]["message"]
    assert ALERT_CLASS["WATCH_LOST"] == "ACTION"
    assert tracker.positions(NOW)["items"][0]["status"] == "OPEN"          # nothing is closed on a failed read
