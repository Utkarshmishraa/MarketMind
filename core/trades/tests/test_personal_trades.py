"""Personal trades: the user's own positions tracked against core rule levels (mocked the server / ideas service)."""
from __future__ import annotations

import asyncio
import json
import re
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from trades.personal_routes import personal_router
from trades.personal_trades import IST, PREFIX, PersonalConfig, PersonalTracker, market_open
from trades.storage import TradeRepository

NOW = datetime(2026, 10, 5, 10, 0, tzinfo=IST)


class Upstream:
    """The server + ideas service stand-in. Records every request; only GET to the server, POST to ideas service."""

    def __init__(self):
        self.ltp, self.open, self.server_status = 52.0, True, 200
        # T-400: 1R and the daily R come from the ideas service risk budget (Kite start-of-day cash); None = 404
        self.budget: dict | None = {"one_r": 7000.0, "daily_limit_r": 3, "equity": 350000.0}
        # the underlying's LTP and ATR(14) per timeframe from the signal engine (None = unavailable)
        self.underlying: dict | None = None
        self.clock: datetime | None = None
        self.fills: list[dict] | None = None   # None: the trade-journal endpoint is unavailable (404)
        self.journal_status = "AVAILABLE"      # T-1770: NOT_CAPTURED_YET = the server has not captured fills yet
        self.positions_body: dict | None = None   # explicit the server body for scenario tests
        self.max_trades = 2
        self.calls: list[tuple[str, str, dict | None]] = []
        self.inbox: list[dict] = []

    def position(self, quantity=700):
        return {"tradingsymbol": "APLAPOLLO26OCT2140PE", "exchange": "NFO", "instrument_token": 1, "product": "NRML",
                "quantity": quantity, "overnight_quantity": 0, "average_price": 51.0, "last_price": self.ltp,
                "pnl": (self.ltp - 51.0) * quantity, "kind": "OPTION", "underlying": "APLAPOLLO",
                "expiry": "2026-10-27", "strike": 2140.0, "option_type": "PE", "lot_size": 350, "lots": 2,
                "buy_price": 51.0, "sell_price": None if quantity else 60.0, "realised": None if quantity else 6300}

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.path, body))
        if request.url.path.startswith("/api/market/option-quote/") and getattr(self, "quote", None):
            return httpx.Response(200, json=self.quote)   # T-3194: the one quote a stop read asks for
        if request.url.path == "/kite/positions":
            assert request.method == "GET"
            if self.server_status != 200:
                return httpx.Response(self.server_status, json={"detail": "Kite session not valid on this machine today (T-207)"})
            as_of = (self.clock or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
            if self.positions_body is not None:
                return httpx.Response(200, json={"status": "AVAILABLE", "as_of": as_of, **self.positions_body})
            open_rows = [self.position()] if self.open else []
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": as_of, "open": open_rows,
                                             "net": open_rows or [self.position(0)], "day": []})
        if request.url.path == "/kite/trade-journal":
            assert request.method == "GET"
            if self.fills is None:
                return httpx.Response(404)
            return httpx.Response(200, json={"status": self.journal_status, "items": self.fills})
        if request.url.path == "/api/ideas/levels":
            trail = (body or {}).get("trail_state")
            moved = bool(trail and trail.get("peak", 0) >= 55.5)
            stop = 54.25 if moved else 42.0
            return httpx.Response(200, json={
                "status": "AVAILABLE", "label": "Rule levels — decision support, not advice", "stop": 42.0,
                "targets": [60.0, 65.0, 72.0], "underlying_invalidation": 2178.0, "method": "staged.staged_levels",
                "config_version": "abc", "entry_price": 51.0,
                "trailing": {"mode": "apply", "step_r": 0.5, "lock_r": 0.75, "moved": moved, "trailing_stop": stop,
                             "state": {"peak": (trail or {}).get("peak"), "stop": stop, "trail_level": 61.0 if moved else None,
                                       "notices": 1 if moved else 0, "targets_hit": 0}},
                "risk": {"rupees_to_stop": 6300.0, "max_trades_per_day": self.max_trades, "reward_risk_t1": 1.0}})
        if request.url.path == "/api/ideas/risk-budget":
            return httpx.Response(200, json=self.budget) if self.budget is not None else httpx.Response(503)
        if request.url.path.startswith("/indicators/"):
            if self.underlying is None:
                return httpx.Response(404)
            as_of = (self.clock or datetime.now(timezone.utc)).astimezone(IST).isoformat()
            return httpx.Response(200, json={"as_of": as_of, "price": {"ltp": self.underlying["ltp"]},
                                             "tf": {tf: {"atr14": v, "close": (self.underlying.get("close") or {}).get(tf), **({"bar_at": self.underlying["bar_at"][tf]} if tf in (self.underlying.get("bar_at") or {}) else {})}
                                                    for tf, v in self.underlying["atr"].items()}})
        if request.url.path == "/api/ideas/inbox/personal-events":
            self.inbox.append(body)
            return httpx.Response(200, json={"status": "accepted", "event_id": body["event_id"]})
        return httpx.Response(404)

    def count(self, path):
        return sum(1 for _, p, _ in self.calls if p == path)


@pytest.fixture
def setup(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = Upstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler))
    return tracker, upstream, repo


def run(coro):
    return asyncio.run(coro)


def sync(upstream, tracker, now=None, **kw):
    """One poll; the mocked positions read is stamped with the same clock (the quote time of T-253)."""
    upstream.clock = now
    return tracker.sync_once(now, **kw)


def fill(side, qty, price, at, trade_id, symbol="APLAPOLLO26OCT2140PE"):
    return {"trade_id": trade_id, "order_id": trade_id, "symbol": symbol, "exchange": "NFO", "product": "NRML",
            "side": side, "quantity": qty, "price": price, "at": at.astimezone(timezone.utc).isoformat()}


def types(tracker):
    return [e["type"] for item in tracker.positions(NOW, "all")["items"] for e in item["events"]]


def test_open_levels_once_events_deduped_and_delivered(setup):
    tracker, upstream, repo = setup
    upstream.underlying = {"ltp": 2144.25, "atr": {"5m": 10.0}}
    run(sync(upstream, tracker, NOW))
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    view = tracker.positions(NOW)["items"][0]
    assert view["source"] == "PERSONAL" and view["status"] == "OPEN" and view["lots"] == 2
    assert view["levels"]["stop"] == 42.0 and view["levels"]["targets"] == [60.0, 65.0, 72.0]
    assert view["underlying_ltp"] == 2144.25
    assert view["underlying_as_of"] == (NOW + timedelta(minutes=1)).isoformat()
    assert view["underlying_source"] == "SIGNAL_ENGINE"
    assert view["underlying_reason"] is None
    assert view["levels"]["label"] == "Rule levels — decision support, not advice"
    assert view["risk"]["rupees_to_stop_at_entry"] == 6300.0 and "one_r" not in view["risk"]   # T-887: no personal 1R
    assert view["risk"]["rupees_to_stop"] == view["risk_now"]["risk_at_stop"]   # T-2844: one open risk
    assert "within_limit" not in view["risk"] and "per_trade_limit" not in view["risk"]
    # asked once per new position; T-1338: a minute later the young leg only checks whether it is linked to an idea
    levels_calls = [body for _, path, body in upstream.calls if path == "/api/ideas/levels"]
    assert [bool(body.get("plan_check")) for body in levels_calls] == [False, True]
    assert types(tracker) == ["PERSONAL_OPENED"]
    assert [e["event_type"] for e in upstream.inbox] == ["PERSONAL_OPENED"]
    event = upstream.inbox[0]
    assert event["category"] == "PERSONAL_TRADE" and event["source"] == "PERSONAL" and event["mode"] != "SHADOW"
    assert event["message"].startswith(PREFIX)
    assert {m for m, p, _ in upstream.calls if p == "/kite/positions"} == {"GET"}
    # Personal trades never enter core's own risk-day state.
    day = repo.risk_day(NOW.date().isoformat())
    assert day["trades_taken"] == 0 and day["daily_loss_rupees"] == 0


def stored_idea_link(repo, position_id: str, action: str, idea_id: str | None = None) -> None:
    """A link event the owner recorded before the link route was retired (owner 9 Nov 2026): stored rows stay read."""
    with repo.connect() as conn:
        conn.execute("INSERT INTO personal_idea_link_events(event_id, position_id, action, idea_id, recorded_at) "
                     "VALUES (?,?,?,?,?)", (uuid.uuid4().hex, position_id, action, idea_id,
                                           datetime.now(timezone.utc).isoformat()))


def test_carry_outcome_and_user_idea_link_survive_tracker_restart(setup):
    tracker, upstream, repo = setup
    run(sync(upstream, tracker, NOW))
    with repo.connect() as conn:
        stored = conn.execute("SELECT payload FROM personal_positions WHERE status='OPEN'").fetchone()
        position = json.loads(stored["payload"])
    position["carried"] = True
    position["carry_day"] = {"day": NOW.date().isoformat(), "quantity": 350, "carry_price": 51.0,
                              "prev_close": 50.0, "prev_close_source": "SIMULATED", "closed_quantity": 0,
                              "reason": None}
    with repo.connect() as conn:
        tracker._save(conn, position, NOW)
    stored_idea_link(repo, position["id"], "LINK", "idea-fixture")

    restarted = PersonalTracker(repo, tracker.cfg)
    item = restarted.positions(NOW, "all")["items"][0]

    assert item["carry_outcomes"][0]["session"] == NOW.date().isoformat()
    assert item["carry_outcomes"][0]["facts"]["carry"]["prev_close"] == 50.0
    assert item["idea_link"]["idea_id"] == "idea-fixture"


def test_option_payload_explains_unknown_underlying_quote(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))  # the mocked data collector returns 404
    view = tracker.positions(NOW)["items"][0]
    assert view["underlying_ltp"] is None
    assert view["underlying_as_of"] is None
    assert view["underlying_source"] is None
    assert view["underlying_reason"] == "data collector returned HTTP 404"


@pytest.mark.parametrize("alias,canonical", [("NIFTY", "NIFTY 50"), ("BANKNIFTY", "NIFTY BANK")])
def test_index_underlying_alias_uses_signal_engine_canonical_name(setup, alias, canonical):
    tracker, upstream, _ = setup
    upstream.underlying = {"ltp": 22550.25, "atr": {"5m": 10.0}}
    upstream.clock = NOW

    async def read():
        async with tracker._client() as client:
            return await tracker._underlying(client, alias, NOW)

    view = run(read())
    assert view["ltp"] == 22550.25
    assert view["source"] == "SIGNAL_ENGINE"
    assert unquote(upstream.calls[-1][1]) == f"/indicators/{canonical}"


class IndexEngine(Upstream):
    """T-850: a data collector that, like the real one, keys index runtimes by their Kite spot name and answers an
    unknown name with 404 UNKNOWN_SYMBOL."""

    def __init__(self, known: dict[str, float]):
        super().__init__()
        self.known = known

    def handler(self, request: httpx.Request) -> httpx.Response:
        if not request.url.path.startswith("/indicators/"):
            return super().handler(request)
        self.calls.append((request.method, request.url.path, None))
        symbol = unquote(request.url.path[len("/indicators/"):])
        if symbol not in self.known:
            return httpx.Response(404, json={"error": "UNKNOWN_SYMBOL", "symbol": symbol})
        as_of = (self.clock or datetime.now(timezone.utc)).astimezone(IST).isoformat()
        return httpx.Response(200, json={"symbol": symbol, "as_of": as_of, "price": {"ltp": self.known[symbol]},
                                         "tf": {"5m": {"atr14": 12.0}}})


def index_leg(underlying: str, tradingsymbol: str, strike: float, lot: int = 75) -> dict:
    return {"tradingsymbol": tradingsymbol, "exchange": "BFO" if underlying == "SENSEX" else "NFO", "instrument_token": 9,
            "product": "NRML", "quantity": lot, "overnight_quantity": 0, "average_price": 120.0, "last_price": 125.0,
            "pnl": 375.0, "kind": "OPTION", "underlying": underlying, "expiry": "2026-10-20", "strike": strike,
            "option_type": "CE", "lot_size": lot, "lots": 1, "buy_price": 120.0, "sell_price": None, "realised": None}


@pytest.fixture
def index_setup(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = IndexEngine({"NIFTY 50": 22987.4, "NIFTY BANK": 51234.5, "APLAPOLLO": 2144.25})
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.sync_min_seconds = "/api/ideas/inbox/personal-events", 0
    return PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler)), upstream


def _legs_view(tracker, upstream, legs):
    upstream.positions_body = {"open": legs, "net": legs, "day": []}
    run(sync(upstream, tracker, NOW))
    return {v["underlying"]: v for v in tracker.positions(NOW)["items"]}


@pytest.mark.parametrize("underlying,symbol,strike,spot", [
    ("NIFTY", "NIFTY26O2022950CE", 22950.0, 22987.4),          # the 16 Oct leg: NIFTY -> "NIFTY 50"
    ("BANKNIFTY", "BANKNIFTY26OCT51200CE", 51200.0, 51234.5),   # BANKNIFTY -> "NIFTY BANK"
])
def test_index_option_leg_gets_its_index_spot(index_setup, underlying, symbol, strike, spot):
    tracker, upstream = index_setup
    views = _legs_view(tracker, upstream, [index_leg(underlying, symbol, strike), upstream.position()])
    leg = views[underlying]
    assert leg["underlying_ltp"] == spot and leg["underlying_source"] == "SIGNAL_ENGINE"
    assert leg["underlying_reason"] is None and leg["underlying_as_of"] == NOW.isoformat()
    stock = views["APLAPOLLO"]                                  # a stock leg is unchanged: its own symbol
    assert stock["underlying_ltp"] == 2144.25 and stock["underlying_source"] == "SIGNAL_ENGINE"
    asked = {unquote(p) for _, p, _ in upstream.calls if p.startswith("/indicators/")}
    assert {"/indicators/APLAPOLLO", "/indicators/" + {"NIFTY": "NIFTY 50", "BANKNIFTY": "NIFTY BANK"}[underlying]} <= asked
    assert "/indicators/NIFTY" not in asked and "/indicators/BANKNIFTY" not in asked


@pytest.mark.parametrize("alias,spot_name", [("FINNIFTY", "NIFTY FIN SERVICE"), ("MIDCPNIFTY", "NIFTY MID SELECT"),
                                             ("SENSEX", "SENSEX"), (" nifty ", "NIFTY 50"), ("NSE:NIFTY", "NIFTY 50"),
                                             ("RELIANCE", "RELIANCE")])
def test_underlying_spot_name_is_the_shared_kite_index_map(alias, spot_name):
    from shared.contracts.kite_names import index_spot_name
    from trades.personal_config import _signal_engine_symbol
    assert index_spot_name(alias) == spot_name and _signal_engine_symbol(alias) == spot_name


def test_index_leg_the_engine_does_not_track_stays_unavailable_with_the_reason(index_setup):
    tracker, upstream = index_setup
    leg = _legs_view(tracker, upstream, [index_leg("SENSEX", "SENSEX26O2081500CE", 81500.0, lot=20)])["SENSEX"]
    assert leg["underlying_ltp"] is None and leg["underlying_as_of"] is None and leg["underlying_source"] is None
    # T-4014: an index the collector does not hold is asked of market-data's index list next; neither: both reasons
    assert leg["underlying_reason"] == ("data collector returned HTTP 404: SENSEX is not in its universe; "
                                        "market-data index list returned HTTP 404")


def test_stop_near_then_stop_hit_once_each(setup):
    """T-400 (review M2): STOP_NEAR is one ATR(5m) of the UNDERLYING from the invalidation (2178, a long PE), in
    underlying points; the old 25 %-of-risk premium threshold is gone."""
    tracker, upstream, _ = setup
    upstream.underlying = {"ltp": 2160.0, "atr": {"5m": 10.0}}      # 18 points = 1.8 ATR away: no alert
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 44.0                                              # premium near the stop: no longer an alert by itself
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    assert types(tracker) == ["PERSONAL_OPENED"]
    upstream.underlying = {"ltp": 2170.0, "atr": {"5m": 10.0}}      # 8 points = 0.8 ATR: one STOP_NEAR
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    run(sync(upstream, tracker, NOW + timedelta(minutes=2)))
    upstream.ltp = 41.5
    run(sync(upstream, tracker, NOW + timedelta(minutes=3)))
    run(sync(upstream, tracker, NOW + timedelta(minutes=4)))
    assert types(tracker) == ["PERSONAL_OPENED", "STOP_NEAR", "STOP_HIT"]
    assert [e["event_type"] for e in upstream.inbox] == ["PERSONAL_OPENED", "STOP_NEAR", "STOP_HIT"]


def test_target_and_trailing_then_close_with_net_pnl(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 61.0
    run(sync(upstream, tracker, NOW + timedelta(minutes=5)))
    run(sync(upstream, tracker, NOW + timedelta(minutes=6)))
    assert types(tracker) == ["PERSONAL_OPENED", "TARGET_1_HIT", "TRAIL_MOVED"]
    view = tracker.positions(NOW)["items"][0]
    assert view["levels"]["current_stop"] == 54.25 and view["levels"]["trailing_stop"] == 54.25
    trail_calls = [b for _, p, b in upstream.calls if p == "/api/ideas/levels" and b.get("trail_state")]
    assert len(trail_calls) == 1 and trail_calls[0]["trail_state"]["peak"] == 61.0

    upstream.open = False  # gone from net positions; the day's fills carry the exit
    upstream.fills = [fill("BUY", 700, 51.0, NOW, "t1"), fill("SELL", 700, 60.0, NOW + timedelta(minutes=29), "t2")]
    run(sync(upstream, tracker, NOW + timedelta(minutes=30)))
    assert types(tracker)[-1] == "PERSONAL_CLOSED"
    trades = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    assert len(trades) == 1
    trade = trades[0]
    assert trade["exit_price"] == 60.0 and trade["exit_price_basis"] == "FILLS_AVERAGE_EXIT"
    assert trade["gross_pnl"] == 6300.0 and trade["net_pnl"] is not None and trade["net_pnl"] < 6300.0
    assert trade["r_multiple"] == 1.0 and trade["outcome"] == "T1_BEFORE_STOP" and trade["hold_minutes"] == 29.0
    assert trade["levels_at_entry"]["stop"] == 42.0


def test_t1115_a_trailed_stop_hit_is_a_trailing_stop_hit_with_its_history(setup):
    """T-1115 (live 22 Oct NIFTY26OCT22600PE: TRAIL_MOVED 108.4 -> 147.45, then STOP_HIT 'the core rule stop 147.45',
    detail {}): the stop hit after a trail is TRAILING_STOP_HIT, says so, and carries the trail (initial stop, each move)."""
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 61.0
    run(sync(upstream, tracker, NOW + timedelta(minutes=5)))
    run(sync(upstream, tracker, NOW + timedelta(minutes=6)))
    assert types(tracker)[-1] == "TRAIL_MOVED"
    with tracker.repo.connect() as conn:   # T-3194: a trail move stays in History, it is no longer delivered as an alert
        moved = json.loads(conn.execute("SELECT payload FROM personal_events WHERE type='TRAIL_MOVED'").fetchone()[0])
    assert moved["event_type"] == "TRAIL_MOVED" and (moved["previous_stop"], moved["new_stop"]) == (42.0, 54.25)
    upstream.ltp = 54.0
    run(sync(upstream, tracker, NOW + timedelta(minutes=7)))
    run(sync(upstream, tracker, NOW + timedelta(minutes=8)))
    assert types(tracker) == ["PERSONAL_OPENED", "TARGET_1_HIT", "TRAIL_MOVED", "TRAILING_STOP_HIT"]
    hit = upstream.inbox[-1]
    assert hit["event_type"] == "TRAILING_STOP_HIT"
    assert "at or through the rule trailing stop 54.25 (trailed up from 42.00 at 10:05)" in hit["message"]
    trail = hit["detail"]["trail"]
    assert (trail["initial_stop"], trail["stop"], trail["moves"]) == (42.0, 54.25, 1)
    assert [(m["from"], m["to"]) for m in trail["history"]] == [(42.0, 54.25)]
    from ideas.alerts.facts import from_inbox
    fact = from_inbox({"event_id": hit["event_id"], "status": "ALERT_ONLY", "category": "PERSONAL_TRADE",
                       "source": "TRACKER", "payload": hit, "event_at": hit["event_timestamp"]}, None)
    assert fact.kind == "TRAILING_STOP_HIT" and fact.detail["trail"]["initial_stop"] == 42.0


def test_t1311_level_sources_keep_mias_sl_and_your_gtt_apart():
    """T-1311 (live 22 Oct KALYANKJIL26OCT530PE): core stop 4.05 / targets 8.7, 10.85, 13.3 and the owner's GTT
    STOP_TRIGGER 5.0 / TARGET_TRIGGER 11.0 are one block with two clearly labelled sides; SL is core's (trailed)."""
    from trades.personal_rules import level_sources
    pos = {"levels": {"status": "AVAILABLE", "stop": 4.05, "targets": [8.7, 10.85, 13.3], "method": "staged.staged_levels"},
           "current_stop": 4.6,
           "broker_gtt": {"status": "AVAILABLE", "as_of": "2026-10-22T06:30:00+00:00", "triggers": [
               {"label": "STOP_TRIGGER", "trigger": 5.0, "price": 4.95, "covers_position": True},
               {"label": "TARGET_TRIGGER", "trigger": 11.0, "price": 10.95, "covers_position": True}]},
           "user_plan": None}
    block = level_sources(pos)
    assert block["mia"] == {"source": "MIA_RULE", "status": "AVAILABLE", "basis": None, "method": "staged.staged_levels",
                            "stop": 4.6, "initial_stop": 4.05, "trailed": True, "stop_note": None,   # D-41: no recorded stop basis (a past leg)
                            "targets": [8.7, 10.85, 13.3]}
    assert block["yours"]["source"] == "BROKER_GTT" and (block["yours"]["gtt_stop"], block["yours"]["gtt_target"]) == (5.0, 11.0)
    assert block["yours"]["gtt_as_of"] == "2026-10-22T06:30:00+00:00" and block["yours"]["own_stop"] is None
    assert block["in_force"] == {"stop": 5.0, "source": "BROKER_GTT", "label": "your broker GTT stop"}
    no_gtt = level_sources({**pos, "broker_gtt": {"status": "NO_MATCHING_ACTIVE_EXIT", "triggers": []}})
    assert no_gtt["yours"]["gtt_stop"] is None and no_gtt["mia"]["stop"] == 4.6
    # code review 23 Oct #8: two covering triggers at the SAME level (a duplicate after a modify) are one GTT level;
    # two different ones are none (old code: None for both)
    stop = {"label": "STOP_TRIGGER", "trigger": 5.0, "price": 4.95, "covers_position": True}
    dup = level_sources({**pos, "broker_gtt": {"status": "AVAILABLE", "triggers": [stop, dict(stop)]}})
    assert dup["yours"]["gtt_stop"] == 5.0
    two = level_sources({**pos, "broker_gtt": {"status": "AVAILABLE", "triggers": [stop, {**stop, "trigger": 4.5}]}})
    assert two["yours"]["gtt_stop"] is None


def test_t2003_one_stop_in_force_owner_plan_then_gtt_then_mia_rule():
    """T-2003 (26 Oct open NIFTY 22700PE: Tracker 133.4, GTT 89.6 as the risk stop, monitor "no plan"): ONE stop by the
    owner's precedence, the same figure in level_sources.in_force and in the risk read (risk_now / day facts)."""
    from trades.personal_rules import level_sources, stop_in_force
    gtt = {"status": "AVAILABLE", "triggers": [{"label": "STOP_TRIGGER", "trigger": 89.6, "price": 89.0,
                                                "covers_position": True}]}
    rule = {"side": "BUY", "levels": {"status": "AVAILABLE", "stop": 133.4, "targets": [200.0]}, "current_stop": 133.4}
    assert stop_in_force(rule) == {"stop": 133.4, "source": "MIA_RULE", "label": "the rule stop"}
    with_gtt = {**rule, "broker_gtt": gtt}
    assert stop_in_force(with_gtt)["stop"] == 89.6 and stop_in_force(with_gtt)["source"] == "BROKER_GTT"
    planned = {**with_gtt, "user_plan": {"stop": 120.0}}
    assert stop_in_force(planned) == {"stop": 120.0, "source": "USER_PLAN", "label": "your plan stop"}
    assert level_sources(planned)["in_force"] == stop_in_force(planned)
    assert stop_in_force({"side": "BUY"}) == {"stop": None, "source": None, "label": None}


def test_t1311_the_positions_view_carries_the_level_block(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    view = tracker.positions(NOW)["items"][0]
    assert view["level_sources"]["mia"]["stop"] == view["levels"]["current_stop"] == 42.0
    assert view["level_sources"]["mia"]["targets"] == view["levels"]["targets"] == [60.0, 65.0, 72.0]


def test_t1529_a_closed_leg_carries_the_level_block_with_no_stop_in_force(setup):
    """T-1529: the chart's core stop / target lines of a closed trade came only from a fallback to the raw ``levels``
    (the view sent level_sources = None once the leg closed). The one level block now rides on closed legs too, with
    core's stop at entry and targets; nothing is IN FORCE on a closed leg."""
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    upstream.open = False
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    closed = tracker.positions(NOW, "closed")["items"][0]
    assert closed["status"] == "CLOSED"
    block = closed["level_sources"]
    assert block["mia"]["initial_stop"] == closed["levels"]["stop"] == 42.0
    assert block["mia"]["targets"] == [60.0, 65.0, 72.0]
    assert block["in_force"] is None


def test_t1115_an_untrailed_stop_hit_stays_the_plain_stop_hit(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 41.0
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    hit = upstream.inbox[-1]
    assert hit["event_type"] == "STOP_HIT" and "the rule stop 42.0" in hit["message"] and "detail" not in hit


def test_failed_read_never_closes_or_emits(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    upstream.server_status = 503
    state = run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    assert state["last_sync_status"] == "DEGRADED" and "T-207" in state["last_error"]
    assert tracker.positions(NOW)["items"][0]["status"] == "OPEN"
    assert types(tracker) == ["PERSONAL_OPENED"]


def test_levels_unavailable_is_retried_after_the_configured_wait(setup):
    tracker, upstream, _ = setup
    original = upstream.handler

    def down(request):
        if request.url.path == "/api/ideas/levels":
            upstream.calls.append((request.method, request.url.path, None))
            return httpx.Response(200, json={"status": "UNAVAILABLE", "reasons": ["underlying daily ATR unavailable"]})
        return original(request)
    tracker.transport = httpx.MockTransport(down)
    tracker.cfg.levels_retry_seconds = 300
    run(sync(upstream, tracker, NOW))
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    assert upstream.count("/api/ideas/levels") == 1
    view = tracker.positions(NOW)["items"][0]
    assert view["levels"]["status"] == "UNAVAILABLE" and view["levels"]["stop"] is None
    run(sync(upstream, tracker, NOW + timedelta(minutes=6)))
    assert upstream.count("/api/ideas/levels") == 2


def test_market_hours_from_calendar(tmp_path):
    cfg = PersonalConfig()
    cfg.calendar_path = tmp_path / "cal.json"
    cfg.calendar_path.write_text(json.dumps({"year": 2026, "sources": ["nse"], "holidays": ["2026-10-02"],
                                             "special_sessions_pending_times": []}))
    assert market_open(NOW, cfg) == (True, "OPEN")
    assert market_open(datetime(2026, 10, 2, 10, 0, tzinfo=IST), cfg)[1] == "MARKET_CLOSED_TODAY"
    assert market_open(datetime(2026, 10, 4, 10, 0, tzinfo=IST), cfg)[1] == "MARKET_CLOSED_TODAY"
    assert market_open(datetime(2026, 10, 5, 16, 0, tzinfo=IST), cfg)[1] == "OUTSIDE_SESSION_HOURS"
    assert market_open(datetime(2027, 1, 4, 10, 0, tzinfo=IST), cfg)[1] == "CALENDAR_UNVERIFIED"


def test_non_local_upstream_refused(setup):
    tracker, upstream, _ = setup
    tracker.cfg.server_base = "https://example.com"
    state = run(sync(upstream, tracker, NOW))
    assert state["last_sync_status"] == "DEGRADED" and upstream.calls == []


def test_routes_and_sync_guard(setup):
    tracker, upstream, _ = setup
    from shared.observability.web_guard import install_cross_site_guard
    app = FastAPI()
    app.include_router(personal_router(tracker))
    install_cross_site_guard(app)
    client = TestClient(app)
    assert client.post("/api/trades/personal/sync", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/trades/personal/sync").json()["last_sync_status"] == "OK"
    body = client.get("/api/trades/personal/positions").json()
    assert body["source"] == "PERSONAL" and len(body["items"]) == 1
    assert client.get("/api/trades/personal/closed", params={"from": "2026-10-01", "to": "2026-10-05"}).json()["items"] == []
    assert client.get("/api/trades/personal/closed", params={"from": "2026-10-05", "to": "2026-10-01"}).status_code == 422


def test_tracker_app_registers_personal_routes(tmp_path):
    from trades.api import create_app
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    from fastapi.routing import iter_route_contexts   # T-823: FastAPI >= 0.137 keeps included routers as a tree
    paths = {r.path for r in iter_route_contexts(create_app(repo).routes)}
    assert {"/api/trades/personal/positions", "/api/trades/personal/closed", "/api/trades/personal/sync"} <= paths


def test_outside_session_positions_and_levels_load_without_price_alerts(setup):
    """User 5 Oct: a carried position must show before the open; stop/target alerts only in session hours."""
    tracker, upstream, _ = setup
    upstream.ltp = 41.5                       # below the stop, but it is a stale off-hours price
    run(sync(upstream, tracker, NOW, price_alerts=False))
    assert types(tracker) == ["PERSONAL_OPENED"]
    item = tracker.positions(NOW)["items"][0]
    assert item["levels"]["stop"] is not None  # levels loaded off-hours
    run(sync(upstream, tracker, NOW + timedelta(minutes=1), price_alerts=True))
    assert types(tracker)[-1] == "STOP_HIT"   # in session the same price raises the alert once


def test_inbox_payload_carries_the_contract_and_average_price(setup):
    """T-218: the approval card needs the option contract and the average price, not the current premium."""
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    opened = next(e for e in upstream.inbox if e["event_type"] == "PERSONAL_OPENED")
    payload = opened.get("payload", opened)
    assert payload["avg_price"] is not None
    if payload.get("kind") == "OPTION":
        assert payload["contract"]["option_type"] in ("CE", "PE") and payload["contract"]["tradingsymbol"]


def test_a_rejected_event_does_not_block_later_ones(setup):
    """One event the inbox refuses (422) is set aside; the next event is still delivered. An outage retries."""
    tracker, upstream, repo = setup
    original = upstream.handler
    refused = {"PERSONAL_OPENED"}

    def handler(request):
        if request.url.path == "/api/ideas/inbox/personal-events":
            body = json.loads(request.content)
            if body["event_type"] in refused:
                return httpx.Response(422, json={"detail": "bad"})
        return original(request)

    tracker.transport = httpx.MockTransport(handler)
    upstream.ltp = 44.0
    upstream.underlying = {"ltp": 2170.0, "atr": {"5m": 10.0}}      # within one ATR(5m) of the invalidation 2178
    run(sync(upstream, tracker, NOW))
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    assert [e["event_type"] for e in upstream.inbox] == ["STOP_NEAR"]
    with repo.connect() as conn:
        states = dict(conn.execute("SELECT type, delivered FROM personal_events").fetchall())
    assert states["PERSONAL_OPENED"] == 2 and states["STOP_NEAR"] == 1


def test_status_filter_and_server_verdict(setup):
    """T-229: status=open|closed|all (default all, unchanged) and open_only; OPEN items carry the verdict."""
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    opened = tracker.positions(NOW, "open")["items"]
    assert len(opened) == 1 and opened[0]["status"] == "OPEN" and opened[0]["first_seen"]
    assert opened[0]["verdict"]["action"] == "HOLD" and opened[0]["verdict"]["stop"] == 42.0
    assert tracker.positions(NOW, "closed")["items"] == []
    upstream.open = False
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    assert tracker.positions(NOW, "open")["items"] == []
    closed = tracker.positions(NOW, "closed")["items"]
    assert len(closed) == 1 and closed[0]["status"] == "CLOSED" and closed[0]["verdict"] is None
    assert len(tracker.positions(NOW, "all")["items"]) == 1   # all: open plus closed today
    assert tracker.positions(NOW)["items"] == []              # T-253: the default for live views is open only
    with pytest.raises(ValueError):
        tracker.positions(NOW, "bogus")


def test_positions_route_filters(setup):
    tracker, upstream, _ = setup
    app = FastAPI()
    app.include_router(personal_router(tracker))
    client = TestClient(app)
    run(sync(upstream, tracker, ))
    assert len(client.get("/api/trades/personal/positions", params={"status": "open"}).json()["items"]) == 1
    upstream.open = False
    run(sync(upstream, tracker, ))
    assert client.get("/api/trades/personal/positions", params={"open_only": "true"}).json()["items"] == []
    assert client.get("/api/trades/personal/positions", params={"status": "open"}).json()["items"] == []
    assert client.get("/api/trades/personal/positions").json()["items"] == []   # T-253: default = open only
    assert len(client.get("/api/trades/personal/positions", params={"status": "all"}).json()["items"]) == 1
    assert client.get("/api/trades/personal/positions", params={"status": "bogus"}).status_code == 422


# ── T-253 / R-083: fills basis, legs, anchored levels, retired limit alerts, one day summary (SYNTHETIC shapes) ──
SYMBOL = "APLAPOLLO26OCT2140PE"


def kite_row(qty, avg, ltp, overnight=0, realised=None, pnl=999999.0, close=None):
    return {"close_price": close,   # T-539: Kite's previous session close (marks a carried quantity for today)
            "tradingsymbol": SYMBOL, "exchange": "NFO", "instrument_token": 1, "product": "NRML", "quantity": qty,
            "overnight_quantity": overnight, "average_price": avg, "last_price": ltp, "kind": "OPTION",
            "underlying": "APLAPOLLO", "expiry": "2026-10-27", "strike": 2140.0, "option_type": "PE", "lot_size": 350,
            "lots": qty // 350 if qty and qty % 350 == 0 else None, "pnl": pnl, "realised": realised,
            "buy_price": 777.0, "sell_price": 888.0}   # Kite's blended day averages: must never be used


def scenario(upstream, rows, fills):
    open_rows = [r for r in rows if r["quantity"]]
    upstream.positions_body = {"open": open_rows, "net": rows, "day": []}
    upstream.fills = fills


def test_reentry_is_a_new_leg_with_its_own_entry_and_the_true_average(setup):
    """Re-entry in one contract: leg 1 closed at +1,750 (sell 55 vs buy 50); leg 2 opened at 52. Kite's blended
    average (51) and day sell price (888) must not leak in. Day trades = completed legs."""
    tracker, upstream, _ = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 10, 20)]
    scenario(upstream, [kite_row(350, 51.0, 54.0)],
             [fill("BUY", 350, 50.0, t[0], "a"), fill("SELL", 350, 55.0, t[1], "b"), fill("BUY", 350, 52.0, t[2], "c")])
    run(sync(upstream, tracker, NOW + timedelta(minutes=21)))
    opened = tracker.positions(NOW, "open")
    item = opened["items"][0]
    assert item["leg_no"] == 2 and item["avg_price"] == 52.0 and item["avg_basis"] == "FILLS_FIFO_V1"
    assert item["unrealised"] == 700.0 and item["pnl"] == 700.0       # (LTP - avg) x qty, the one formula
    closed = tracker.positions(NOW, "closed")["items"]
    assert len(closed) == 1 and closed[0]["leg_no"] == 1
    assert closed[0]["entry_price"] == 50.0 and closed[0]["exit_price"] == 55.0 and closed[0]["pnl"] == 1750.0
    day = opened["day"]
    assert day["trades"] == 1 and day["open_legs"] == 1 and day["entries_today"] == 2
    assert day["realised"] == 1750.0 and day["unrealised"] == 700.0 and day["total"] == 2450.0
    assert day["entries_limit"] == 2 and day["entries_label"] == "2 entries today (limit 2)"
    # history is stored silently: only the open leg raised an event
    assert types(tracker) == ["PERSONAL_OPENED"]
    trades = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    assert [x["gross_pnl"] for x in trades] == [1750.0] and trades[0]["exit_price_basis"] == "FILLS_AVERAGE_EXIT"


def test_partial_exit_uses_fifo_and_keeps_levels_anchored_when_size_is_added(setup):
    tracker, upstream, _ = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 3, 6)]
    scenario(upstream, [kite_row(350, 51.0, 52.0)], [fill("BUY", 350, 51.0, t[0], "a")])
    run(sync(upstream, tracker, t[0]))
    before = tracker.positions(NOW)["items"][0]
    assert before["levels"]["stop"] == 42.0
    # average up: add one lot at 60; levels must not move and nothing is re-requested
    scenario(upstream, [kite_row(700, 55.5, 61.0)],
             [fill("BUY", 350, 51.0, t[0], "a"), fill("BUY", 350, 60.0, t[1], "b")])
    run(sync(upstream, tracker, t[1]))
    after = tracker.positions(NOW)["items"][0]
    assert after["avg_price"] == 55.5 and after["quantity"] == 700 and after["anchor_entry"] == 51.0
    assert after["levels"]["stop"] == 42.0 and after["levels"]["targets"] == [60.0, 65.0, 72.0]
    rule_requests = [b for _, p, b in upstream.calls if p == "/api/ideas/levels" and not b.get("trail_state")
                     and not b.get("plan_check")]   # T-1338: the young leg's linked-plan check recomputes nothing
    assert len(rule_requests) == 1 and rule_requests[0]["entry_price"] == 51.0   # asked once, anchored to entry
    # 2 lots held, stop risk per lot = (55.5-42) x 350 = 4,725: facts only (T-887: no 1R, no lot count or flag)
    assert after["sizing"] == {"risk_at_stop": 9450.0, "one_lot_risk": 4725.0}
    added = [e for e in upstream.inbox if e["event_type"] == "POSITION_ADDED"]
    assert len(added) == 1 and "Added 1 lot at 60.00" in added[0]["message"]      # T-400 H5 (INFO fact)
    # partial exit of one lot: FIFO realises against the OLDEST lot (51), not the blended average
    scenario(upstream, [kite_row(350, 55.5, 61.0)],
             [fill("BUY", 350, 51.0, t[0], "a"), fill("BUY", 350, 60.0, t[1], "b"), fill("SELL", 350, 63.0, t[2], "c")])
    run(sync(upstream, tracker, t[2]))
    item = tracker.positions(NOW)["items"][0]
    assert item["realised"] == 4200.0 and item["avg_price"] == 60.0 and item["unrealised"] == 350.0
    assert item["leg_pnl"] == 4550.0 and item["pnl"] == 350.0


def test_carried_position_uses_the_derived_carry_price_and_sign_is_right(setup):
    """Carried long 350 at 100 (Kite net average, no day fills); sold at 90 intraday -> a LOSS of 3,500, not a gain.
    The contract is flat, so the carry price is solved from Kite's `pnl`. Live Kite shape (8 Oct 2026): a flat NFO
    NRML row has realised 0.0 and the result in pnl; solving from realised gave carry price 90 and a false 0."""
    tracker, upstream, repo = setup
    t = NOW + timedelta(minutes=5)
    scenario(upstream, [kite_row(350, 100.0, 95.0, overnight=350, close=100.0)], [])
    run(sync(upstream, tracker, NOW))
    first = tracker.positions(NOW)["items"][0]
    assert first["opened_at_basis"] == "CARRIED_FROM_EARLIER_SESSION" and first["avg_price"] == 100.0
    scenario(upstream, [kite_row(0, 0.0, 90.0, overnight=350, realised=0.0, pnl=-3500.0, close=100.0)],
             [fill("SELL", 350, 90.0, t, "s")])
    run(sync(upstream, tracker, t))
    closed = tracker.positions(NOW, "closed")["items"][0]
    assert closed["realised"] == -3500.0 and closed["pnl"] == -3500.0 and closed["entry_price"] == 100.0
    assert [r["carry_basis"] for r in _stored(repo)] == ["DERIVED_FROM_KITE_PNL"]
    assert tracker.positions(NOW)["day"]["realised"] == -3500.0


def _stored(repo):
    with repo.connect() as conn:
        return [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM personal_positions")]


def _day_budget(tracker):
    return tracker.positions(NOW, "all")["day"]["budget"]


def test_leg_seen_flat_before_its_exit_fill_is_repaired_when_the_fill_arrives(setup):
    """Live 8 Oct 2026 (22600 PE, 22500 PE): The server caches the trade journal for 15 s and the Tracker polls every
    10 s, so Kite showed the contract flat while the exit fill was not yet in the journal. The leg closed with an
    unknown P&L and stayed unknown all day, so the daily budget (and lots by risk) was UNAVAILABLE. Once the fill
    arrives the leg is recomputed from fills, silently, with no second close alert."""
    tracker, upstream, _ = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6)]
    scenario(upstream, [kite_row(350, 50.0, 52.0)], [fill("BUY", 350, 50.0, t[0], "a")])
    run(sync(upstream, tracker, t[0]))
    # Kite: flat. Journal (stale cache): the exit fill is not there yet.
    scenario(upstream, [kite_row(0, 0.0, 55.0, realised=0.0, pnl=1750.0)], [fill("BUY", 350, 50.0, t[0], "a")])
    run(sync(upstream, tracker, t[1]))
    closed = tracker.positions(NOW, "closed")["items"]
    assert len(closed) == 1 and closed[0]["pnl"] is None and closed[0]["exit_price_basis"] == "LAST_POLLED_LTP"
    assert "no fills" in _day_budget(tracker)["unavailable"]["used"]
    # next poll: the journal has caught up
    scenario(upstream, [kite_row(0, 0.0, 55.0, realised=0.0, pnl=1750.0)],
             [fill("BUY", 350, 50.0, t[0], "a"), fill("SELL", 350, 55.0, t[1], "b")])
    run(sync(upstream, tracker, t[2]))
    closed = tracker.positions(NOW, "closed")["items"]
    assert len(closed) == 1                                           # repaired in place, no duplicate leg record
    assert closed[0]["realised"] == 1750.0 and closed[0]["exit_price"] == 55.0
    assert closed[0]["exit_price_basis"] == "FILLS_AVERAGE_EXIT" and closed[0]["pnl_basis"] == "FILLS_FIFO_V1"
    assert tracker.positions(NOW)["day"]["realised"] == 1750.0
    budget = _day_budget(tracker)
    assert "used" not in budget["unavailable"] and budget["realised_net"] is not None
    assert types(tracker).count("PERSONAL_CLOSED") == 1


def test_carried_leg_closed_before_its_fill_is_repaired_from_fills_and_kite_pnl(setup):
    """Live 8 Oct 2026 (22550 CE): carried long, sold at the open; the close was seen 2 s after the fill, before the
    journal had it. On repair the carry price comes from the flat row's Kite pnl (not realised, which is 0.0)."""
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 1, 2)]
    scenario(upstream, [kite_row(350, 100.0, 95.0, overnight=350, close=100.0)], [])
    run(sync(upstream, tracker, t[0]))
    scenario(upstream, [kite_row(0, 0.0, 90.0, overnight=350, realised=0.0, pnl=-3500.0, close=100.0)], [])
    run(sync(upstream, tracker, t[1]))
    assert tracker.positions(NOW, "closed")["items"][0]["pnl"] is None
    scenario(upstream, [kite_row(0, 0.0, 90.0, overnight=350, realised=0.0, pnl=-3500.0, close=100.0)],
             [fill("SELL", 350, 90.0, t[1], "s")])
    run(sync(upstream, tracker, t[2]))
    closed = tracker.positions(NOW, "closed")["items"]
    assert len(closed) == 1 and closed[0]["realised"] == -3500.0
    stored = _stored(repo)
    assert len(stored) == 1 and stored[0]["carried"] is True and stored[0]["carry_basis"] == "DERIVED_FROM_KITE_PNL"
    assert stored[0]["repaired"]["from"]["pnl_basis"] == "UNKNOWN_NO_FILLS"
    assert tracker.positions(NOW)["day"]["realised"] == -3500.0
    assert "used" not in _day_budget(tracker)["unavailable"]


def _phantom_from(record, today_close, **extra):
    """Yesterday's record of a carried contract as the old first sync left it (T-405): closed today, no fills."""
    yday = (today_close.astimezone(IST).date() - timedelta(days=1)).isoformat()
    return {**record, "id": "phantom-" + record["id"], "leg_no": 2, "carried": False, "session_date": yday,
            "first_seen": f"{yday}T09:00:00+00:00", "closed_at": today_close.isoformat(), "realised": None,
            "pnl": None, "pnl_basis": "UNKNOWN_NO_FILLS", "carry_basis": None, **extra}


def test_yesterdays_record_closed_by_mistake_is_superseded_by_todays_carried_leg(setup):
    """Live 8 Oct 2026 (22550 CE): the first sync closed the 7 Oct record with no fills, and today's carried leg
    holds the real figures. The mistaken record must not stay in today's list, where its unknown P&L kept the
    ideas service's daily budget (and lots by risk) UNAVAILABLE all session."""
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 1)]
    scenario(upstream, [kite_row(350, 100.0, 95.0, overnight=350, close=100.0)], [])
    run(sync(upstream, tracker, t[0]))
    scenario(upstream, [kite_row(0, 0.0, 90.0, overnight=350, realised=0.0, pnl=-3500.0, close=100.0)],
             [fill("SELL", 350, 90.0, t[1], "s")])
    run(sync(upstream, tracker, t[1]))
    carried = _stored(repo)[0]
    assert carried["carried"] is True and carried["realised"] == -3500.0
    phantom = _phantom_from(carried, t[0])
    with repo.connect() as conn:
        tracker._save(conn, phantom, t[1])
    body = tracker.positions(NOW, "all")
    assert [i["id"] for i in body["items"]] == [carried["id"]]
    assert body["superseded"] == [phantom["id"]]
    assert all(i["risk_inputs"].get("realised_gross") is not None for i in body["items"])
    assert body["day"]["realised"] == -3500.0


def test_an_unknown_close_without_a_carried_leg_today_still_blocks(setup):
    """Fail closed: the same unknown record with no carried leg of that contract today is NOT hidden."""
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 1)]
    scenario(upstream, [kite_row(350, 100.0, 95.0, overnight=350, close=100.0)], [])
    run(sync(upstream, tracker, t[0]))
    scenario(upstream, [kite_row(0, 0.0, 90.0, overnight=350, realised=0.0, pnl=-3500.0, close=100.0)],
             [fill("SELL", 350, 90.0, t[1], "s")])
    run(sync(upstream, tracker, t[1]))
    carried = _stored(repo)[0]
    other = _phantom_from(carried, t[0], position_key="NFO|OTHER26OCT100CE|NRML")
    with repo.connect() as conn:
        tracker._save(conn, other, t[1])
    body = tracker.positions(NOW, "all")
    assert other["id"] in [i["id"] for i in body["items"]] and body["superseded"] == []


def test_repair_needs_the_same_leg_and_otherwise_stays_unknown(setup):
    """No matching fills leg (journal still behind, or fills disagree with Kite): the leg stays unknown and the
    budget stays UNAVAILABLE (fail closed). Nothing is taken from Kite's per-contract figures for one leg."""
    tracker, upstream, _ = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 5, 6)]
    scenario(upstream, [kite_row(350, 50.0, 52.0)], [fill("BUY", 350, 50.0, t[0], "a")])
    run(sync(upstream, tracker, t[0]))
    scenario(upstream, [kite_row(0, 0.0, 55.0, realised=0.0, pnl=1750.0)], [fill("BUY", 350, 50.0, t[0], "a")])
    run(sync(upstream, tracker, t[1]))
    run(sync(upstream, tracker, t[2]))                                # journal still behind
    closed = tracker.positions(NOW, "closed")["items"]
    assert len(closed) == 1 and closed[0]["pnl"] is None
    assert "no fills" in _day_budget(tracker)["unavailable"]["used"]


def test_carried_leg_on_the_retired_kite_realised_basis_is_recomputed(setup):
    """A record stored by the old code (carry price solved from Kite realised 0.0 -> false 0 P&L) is recomputed."""
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 1)]
    scenario(upstream, [kite_row(0, 0.0, 90.0, overnight=350, realised=0.0, pnl=-3500.0, close=100.0)],
             [fill("SELL", 350, 90.0, t[0], "s")])
    run(sync(upstream, tracker, t[0]))
    with repo.connect() as conn:                                      # rewrite as the old code stored it
        row = conn.execute("SELECT id, payload FROM personal_positions").fetchone()
        old = json.loads(row["payload"])
        old.update(carry_basis="DERIVED_FROM_KITE_REALISED", realised=0.0, entry_price=90.0, avg_price=90.0)
        conn.execute("UPDATE personal_positions SET payload=? WHERE id=?", (json.dumps(old), row["id"]))
    assert tracker.positions(NOW)["day"]["realised"] == 0.0
    run(sync(upstream, tracker, t[1]))
    closed = tracker.positions(NOW, "closed")["items"]
    assert len(closed) == 1 and closed[0]["realised"] == -3500.0 and closed[0]["entry_price"] == 100.0
    assert tracker.positions(NOW)["day"]["realised"] == -3500.0


def test_fills_not_captured_yet_are_no_data_never_no_fills(setup):
    """T-1770: the trade-journal read serves stored fills; before the first capture it answers NOT_CAPTURED_YET with
    no items. That is "no data yet": figures stay unknown, the open position stays open, never "no fills" (0 / closed)."""
    tracker, upstream, _ = setup
    upstream.fills, upstream.journal_status = [], "NOT_CAPTURED_YET"
    run(sync(upstream, tracker, NOW))
    items = tracker.positions(NOW)["items"]
    assert len(items) == 1 and items[0]["status"] == "OPEN"
    assert items[0]["realised"] is None and items[0]["pnl"] is None and items[0]["pnl_basis"] == "KITE_NET_AVERAGE_NO_FILLS"
    assert tracker.positions(NOW, "closed")["items"] == []


def test_no_fills_means_unknown_pnl_never_zero_and_never_the_kite_day_average(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))                     # trade-journal 404: fills unavailable
    item = tracker.positions(NOW)["items"][0]
    assert item["avg_basis"] == "KITE_NET_AVERAGE" and item["realised"] is None
    # Without fills the blended Kite average cannot be trusted (re-entered contracts): P&L stays unknown ("—").
    assert item["pnl"] is None and item["unrealised"] is None and item["pnl_basis"] == "KITE_NET_AVERAGE_NO_FILLS"
    assert item["avg_price"] == 51.0                       # kept only as the stop/level anchor
    upstream.open = False
    run(sync(upstream, tracker, NOW + timedelta(minutes=2)))
    closed = tracker.positions(NOW, "closed")["items"][0]
    assert closed["pnl"] is None and closed["exit_price_basis"] == "LAST_POLLED_LTP"
    assert tracker.positions(NOW)["day"]["realised"] is None   # unknown stays unknown


def test_limit_stop_alerts_are_retired_and_budget_is_sizing_only(setup):
    """R-083: one lot risks 3,150 at the rule stop -> NO LIMIT_* event, no tighter stop; sizing gives the facts only
    (T-887: no 1R and no SKIP_SIZE, even when an older ideas service still serves a 1R of 3,000)."""
    tracker, upstream, _ = setup
    upstream.budget = {"one_r": 3000.0, "daily_limit_r": 3, "equity": 150000.0}
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 48.5      # below the old limit stop (48.86): nothing may fire
    run(sync(upstream, tracker, NOW + timedelta(minutes=1)))
    assert types(tracker) == ["PERSONAL_OPENED"]
    item = tracker.positions(NOW)["items"][0]
    assert item["verdict"]["action"] == "HOLD" and item["verdict"]["stop"] == 42.0     # never a tighter stop
    assert item["sizing"] == {"risk_at_stop": 6300.0, "one_lot_risk": 3150.0}


def test_stale_or_undated_quotes_raise_no_price_alert(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker, NOW))
    upstream.ltp = 41.0                                   # through the stop
    upstream.clock = NOW - timedelta(minutes=10)          # but the quote is 10 minutes old
    run(tracker.sync_once(NOW + timedelta(minutes=1)))
    assert types(tracker) == ["PERSONAL_OPENED"]
    run(sync(upstream, tracker, NOW + timedelta(minutes=2)))
    assert types(tracker)[-1] == "STOP_HIT"
    hit = [e for e in upstream.inbox if e["event_type"] == "STOP_HIT"][0]
    assert hit["latency_seconds"] == 0.0 and hit["quote_at"] and hit["emitted_at"]


# T-887: the DAILY_BUDGET_USED / DAILY_BUDGET_LOW alerts and their switch are removed with the personal daily
# budget (T-882); test_t887_no_personal_rules.py asserts that none is raised.


def test_personal_poll_reads_kite_every_3_seconds_by_default(monkeypatch):
    """Live 8 Oct 2026 ("UI shows my trades late"): the 10 s poll put fills on screen 0-10 s late (exits p50 5.8 s,
    max 10.7 s) before any UI poll. 3 s = 0.33 Kite reads/s, far under the documented 10 req/s; floor 2 s."""
    import asyncio
    from trades import personal_trades as pt
    monkeypatch.delenv("PERSONAL_TRADES_POLL_SECONDS", raising=False)
    assert pt.PersonalConfig().poll_seconds == 3
    monkeypatch.setenv("PERSONAL_TRADES_POLL_SECONDS", "0.1")
    tracker = pt.PersonalTracker(repo=None, cfg=pt.PersonalConfig())

    async def no_pass(*_a, **_k):
        return None
    monkeypatch.setattr(tracker, "session_pass", no_pass)
    monkeypatch.setattr(tracker, "offhours_pass", no_pass)
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)
        raise asyncio.CancelledError
    monkeypatch.setattr(pt.asyncio, "sleep", fake_sleep)
    try:
        asyncio.run(tracker.worker())
    except asyncio.CancelledError:
        pass
    assert slept == [pt.POLL_FLOOR_SECONDS] and pt.POLL_FLOOR_SECONDS == 2.0


def test_closed_leg_lots_are_its_quantity_over_the_lot_size_not_the_last_kite_row(setup):
    """Live 8 Oct 2026: NIFTY 13 OCT 22550 PE leg 2 closed with quantity 260, lot 65 but `lots: 1` (the server's lots of
    the last row read, after scaling out to one lot). A closed leg's lots = its quantity / lot size (here 700 / 350)."""
    tracker, upstream, repo = setup
    t = [NOW + timedelta(minutes=m) for m in (0, 3, 6, 9)]
    a, b = fill("BUY", 350, 51.0, t[0], "a"), fill("BUY", 350, 53.0, t[1], "b")
    c, d = fill("SELL", 350, 58.0, t[2], "c"), fill("SELL", 350, 60.0, t[3], "d")
    scenario(upstream, [kite_row(350, 51.0, 52.0)], [a])
    run(sync(upstream, tracker, t[0]))
    scenario(upstream, [kite_row(700, 52.0, 54.0)], [a, b])
    run(sync(upstream, tracker, t[1]))
    scenario(upstream, [kite_row(350, 52.0, 58.0)], [a, b, c])      # scaled out: The server now says lots 1
    run(sync(upstream, tracker, t[2]))
    assert tracker.positions(NOW)["items"][0]["lots"] == 1             # open: the lots held now
    scenario(upstream, [kite_row(0, 0.0, 60.0)], [a, b, c, d])
    run(sync(upstream, tracker, t[3] + timedelta(seconds=5)))
    closed = tracker.positions(NOW, "closed")["items"][0]
    assert closed["quantity"] == 700 and closed["lot_size"] == 350 and closed["max_quantity"] == 700
    assert closed["lots"] == 2
    assert [r["lots"] for r in _stored(repo)] == [2]                   # stored record repaired too
    # a stored record written by the old code (lots 1) is shown with the right count
    with repo.connect() as conn:
        row = conn.execute("SELECT id, payload FROM personal_positions").fetchone()
        payload = json.loads(row["payload"]); payload["lots"] = 1
        conn.execute("UPDATE personal_positions SET payload = ? WHERE id = ?", (json.dumps(payload), row["id"]))
    assert tracker.positions(NOW, "closed")["items"][0]["lots"] == 2
    inputs = tracker.positions(NOW, "closed")["items"][0]["risk_inputs"]
    assert inputs["charges"] is not None and inputs["charges_basis"] == "FILLS_ORDER_IDS"
    assert inputs["charges_source"].startswith("Estimate: config/costs.yaml")


def test_verdict_lists_broken_advisory_rules_instead_of_within_rules_and_keeps_the_action(setup):
    """Live 8 Oct 2026: NIFTY 22200 CE NRML bought 15:15 (after last entry 14:45, at the plan exit 15:15), one lot
    above 1R, still open after the close, showed verdict HOLD / WITHIN_RULES. Advisory only (D-006): the action stays.
    T-887: no rule is checked against a 1R any more (the personal 1R is removed), even if an old 1R is served."""
    tracker, upstream, _ = setup
    upstream.budget = {"one_r": 3000.0, "daily_limit_r": 3, "equity": 150000.0}
    entry = datetime(2026, 10, 5, 15, 15, tzinfo=IST)
    scenario(upstream, [kite_row(700, 51.0, 52.0)], [fill("BUY", 700, 51.0, entry, "late")])
    run(sync(upstream, tracker, entry + timedelta(minutes=1)))
    after_close = datetime(2026, 10, 5, 16, 30, tzinfo=IST)
    item = tracker.positions(after_close)["items"][0]
    v = item["verdict"]
    assert v["action"] == "HOLD" and v["reason"] == "RULES_BROKEN_ADVISORY"
    assert [r["rule"] for r in v["rules_broken"]] == ["late_entry"]   # T-3165: carrying is the trader's own call: a fact, never a broken rule
    assert [f["fact"] for f in v["facts"]] == ["carried_overnight_nrml"] and "your own call" in v["facts"][0]["text"]
    # T-874: the last entry is the sourced 15:15 (spot freeze), not the owner's 14:45; 15:15 itself is outside the session
    assert v["rules_broken"][0]["text"] == "entry 15:15 at or after the last entry time 15:15, at or after the plan exit 15:15"
    assert v["rules_basis"].startswith("advisory rules")
    # T-1728: the Tracker's texts are a trader's words at the source: no decision id (old: "D-001", "(D-006)") and no raw
    # status word (old risk_now text "UNKNOWN: no stop set", checked on a leg without a stop below)
    no_stop = tracker._risk_now({"side": "BUY", "avg_price": 51.0, "ltp": 52.0}, {"current_stop": None}, None)
    assert no_stop["text"] == "risk not known: no stop set"
    texts = [v["rules_basis"], no_stop["text"], *(r["text"] for r in v["rules_broken"]),
             *(r["source"] for r in v["rules_broken"])]
    assert [t for t in texts if re.search(r"\b[TD]-\d{3,}\b|\b(?:UNKNOWN|UNAVAILABLE|UNVERIFIED)\b", t)] == []
    # the same price after the close is "market closed · last price at close", never STALE
    quote = tracker.positions(after_close)["quote"]
    assert quote["state"] == "MARKET_CLOSED" and quote["label"] == "market closed · last price at close"
    assert tracker.positions(entry + timedelta(minutes=10))["quote"]["state"] == "STALE"   # in session, 9 min old


def test_clean_entry_stays_within_rules_and_trade_count_rule_is_checked():
    from trades.personal_rules import advisory_rules
    limits = {"last_entry": "14:45", "plan_exit": "15:15", "trades_per_day": 5, "guardrails_enabled": False}
    clean = {"opened_at": "2026-10-05T04:30:00+00:00", "opened_at_basis": "FIRST_FILL", "product": "MIS"}
    assert advisory_rules(clean, {"flag": None}, limits, entries_today=5, after_close=False) == []
    over = advisory_rules(clean, {"flag": None}, limits, entries_today=32, after_close=False)
    assert [r["rule"] for r in over] == ["trades_today_over_limit"]
    assert over[0]["text"] == "32 entries today, limit 5 (guardrail cards are off; shown as information)"


# ── T-2258: the positions read's per-request recompute (costs.yaml parsed per leg) and other services' shared build ──
def _counting_positions(tracker):
    calls = []
    real = tracker.positions

    def counted(now=None, status="open"):
        calls.append(status)
        return real(now, status)
    tracker.positions = counted
    return calls


def test_t2258_costs_yaml_is_parsed_once_per_content_not_per_leg(setup, monkeypatch):
    """Old code: load_costs (then backtest.outcomes, now option_charges) ran yaml.safe_load on every call (~6 ms each), once per leg view plus
    the day block, day net and budget on every positions read. Same content -> one parse; the figures are unchanged."""
    import yaml
    import config_cache
    tracker, upstream, _ = setup
    run(sync(upstream, tracker))
    config_cache.clear()
    parses = []
    real = yaml.safe_load
    costs_text = (Path(__file__).resolve().parents[2] / "config" / "costs.yaml").read_bytes()

    def counted(content, *a, **k):
        if content == costs_text or content == costs_text.decode("utf-8"):
            parses.append(1)
        return real(content, *a, **k)
    monkeypatch.setattr(yaml, "safe_load", counted)
    first = tracker.positions(None, "all")
    second = tracker.positions(None, "all")
    from option_charges import load_costs
    assert load_costs()["config_version"] == load_costs()["config_version"]
    costs_parses = len(parses)
    assert costs_parses <= 1, f"costs.yaml parsed {costs_parses} times for two positions reads (old: once per call)"
    assert first["day"]["day_net"]["value"] == second["day"]["day_net"]["value"]
    assert [i["net_since_entry"] for i in first["items"]] == [i["net_since_entry"] for i in second["items"]]


def test_t2258_other_services_share_one_positions_build_per_window(setup):
    """Old code: every service read (decisions monitor, risk-day, closed / summary pass-throughs) rebuilt the whole
    body. Now service reads of one filter share one build per PERSONAL_POSITIONS_SHARED_SECONDS (fixed clock); the
    shared body is the bytes of a per-request build. T-3833: a browser read shares the build too (old code: a build per
    browser read, p95 1,383 ms live), but past the window it waits for a new build where a service read is answered
    with the kept body."""
    from trades.wire import json_bytes
    tracker, upstream, _ = setup
    run(sync(upstream, tracker))
    clock = [1000.0]
    tracker._monotonic = lambda: clock[0]
    tracker.cfg.positions_shared_seconds = 3
    tracker._shared_market_open = lambda: True   # in session (T-3428: off-market keeps an unchanged body longer)
    calls = _counting_positions(tracker)
    app = FastAPI()
    app.include_router(personal_router(tracker))
    client = TestClient(app)
    service = {"user-agent": "python-httpx/0.27.0"}
    bodies = [client.get("/api/trades/personal/positions", params={"status": "all"}, headers=service).content
              for _ in range(4)]
    assert calls == ["all"]                      # four service reads, one build
    assert len(set(bodies)) == 1
    assert json.loads(bodies[0])["items"] and json.loads(bodies[0])["filter"] == "all"
    client.get("/api/trades/personal/positions", params={"status": "open"}, headers=service)
    assert calls == ["all", "open"]              # one build per filter
    tagged = {"x-marketmind-caller": "orchestrator-monitor", "user-agent": "python-httpx/0.27.0"}
    client.get("/api/trades/personal/positions", params={"status": "all"}, headers=tagged)
    assert calls == ["all", "open"]              # an explicit caller tag is a service too
    browser = {"user-agent": "Mozilla/5.0"}
    seen = [client.get("/api/trades/personal/positions", params={"status": "all"}, headers=browser).content
            for _ in range(2)]
    assert calls == ["all", "open"]              # T-3833: the browser shares the build (old: two more builds)
    assert seen == [bodies[0]] * 2               # and reads the very same body
    from trades.personal_views import SHARED_SERVE_STALE_S
    clock[0] += SHARED_SERVE_STALE_S             # past the serve-stale window too (T-3261): the next read waits for a build
    client.get("/api/trades/personal/positions", params={"status": "all"}, headers=service)
    assert calls[-1] == "all" and len(calls) == 3
    # the shared answer is the per-request answer's exact bytes (FastAPI's own encoding)
    raw = run(tracker.shared_positions("all"))
    assert raw == json_bytes(json.loads(raw))
    # a plan the user sets is in the very next service read
    position_id = json.loads(raw)["items"][0]["id"]
    tracker.set_plan(position_id, 40.0)
    client.get("/api/trades/personal/positions", params={"status": "all"}, headers=service)
    assert len(calls) == 4


def test_t3833_a_browser_read_past_the_window_waits_for_the_one_build_never_an_older_body(setup):
    """T-3833: past the window a service read is answered with the kept body while ONE build replaces it (T-3261); a
    browser read (``fresh``) joins that same build and gets its body, and several browser reads share it. Old code:
    every browser read ran a build of its own. Counting builds on one event loop, fixed clock."""
    tracker, upstream, _ = setup
    run(sync(upstream, tracker))
    clock = [1000.0]
    tracker._monotonic = lambda: clock[0]
    tracker.cfg.positions_shared_seconds = 3
    tracker._shared_market_open = lambda: True
    calls = _counting_positions(tracker)
    gate = threading.Event()
    real = tracker.positions

    def held(now=None, status="open"):
        if calls:
            gate.wait(10)                        # every build after the first is held until released
        return real(now, status)
    tracker.positions = held

    async def reads():
        first = await tracker.shared_positions("all")
        clock[0] += 3.5                          # past the window, inside the services' serve-stale window
        service = await asyncio.wait_for(tracker.shared_positions("all"), 2)          # at once: the kept body
        browsers = [asyncio.ensure_future(tracker.shared_positions("all", fresh=True)) for _ in range(3)]
        gate.set()
        return first, service, await asyncio.gather(*browsers)
    first, service, fresh = run(reads())
    assert service == first                      # the service read: the kept body, at once
    assert calls == ["all", "all"]               # ONE build behind the service read and the three browser reads
    # each browser read got that build's body (its own as_of), never the older kept one
    assert len(set(fresh)) == 1 and fresh[0] != first
    assert json.loads(fresh[0])["as_of"] > json.loads(first)["as_of"]


def test_t3833_a_browser_read_after_an_announced_change_is_built_after_that_change(setup):
    """The page reads again right after each change the tracker announces (a pass, a plan): inside the shared window a
    browser read takes the kept body only while nothing was announced since it was built; a service read keeps it."""
    tracker, upstream, _ = setup
    run(sync(upstream, tracker))
    clock = [1000.0]
    tracker._monotonic = lambda: clock[0]
    tracker.cfg.positions_shared_seconds = 3
    calls = _counting_positions(tracker)

    async def reads():
        first = await tracker.shared_positions("all", fresh=True)
        again = await tracker.shared_positions("all", fresh=True)    # same window, nothing announced: the kept body
        tracker.changed("sync")
        service = await tracker.shared_positions("all")               # a service read inside the window: the kept body
        after = await tracker.shared_positions("all", fresh=True)    # told of a change: a body built after it
        return first, again, service, after
    first, again, service, after = run(reads())
    assert again == first == service and calls == ["all", "all"]
    assert json.loads(after)["as_of"] > json.loads(first)["as_of"]


def test_t3261_a_service_read_after_the_window_is_answered_at_once_while_one_build_replaces_it(setup):
    """T-3261 (in-app timing 8-12 Nov: 301-500 ms against 300 ms). Old code: a service read past the 3 s window waited
    for a whole build. Counting: builds the readers waited for."""
    from trades.personal_views import SHARED_SERVE_STALE_S
    tracker, upstream, _ = setup
    run(sync(upstream, tracker))
    clock = [1000.0]
    tracker._monotonic = lambda: clock[0]
    tracker.cfg.positions_shared_seconds = 3
    calls = _counting_positions(tracker)
    gate = threading.Event()
    real = tracker.positions

    def held(now=None, status="open"):
        if calls:
            gate.wait(10)                        # a slow build (not the first), held until released
        return real(now, status)
    tracker.positions = held

    async def reads():
        first = await tracker.shared_positions("all")
        clock[0] += SHARED_SERVE_STALE_S - 1     # past the window, inside the serve-stale window
        try:
            served = await asyncio.wait_for(asyncio.gather(*(tracker.shared_positions("all") for _ in range(4))), 2)
        finally:
            gate.set()
        await tracker._shared_builds["all"]      # the ONE build behind the reads
        return first, served
    first, served = run(reads())
    assert all(body == first for body in served)  # answered at once with the kept body (its as_of says when)
    assert calls == ["all", "all"]               # one build at start, ONE behind four reads


def test_t3428_off_market_an_unchanged_body_answers_at_once_past_the_in_session_window(setup):
    """T-3428 (slow list 14 Nov 2026, Saturday 16:18 IST: service reads p50 29 ms, p95 491 ms). Old code: off-market a
    service read more than SHARED_SERVE_STALE_S after the last build waited for a whole build, though nothing changed.
    Counting: reads that waited for a (held) build. In session, or after an announced change, a read still waits."""
    from trades.personal_views import SHARED_SERVE_STALE_OFF_MARKET_S, SHARED_SERVE_STALE_S
    tracker, upstream, _ = setup
    run(sync(upstream, tracker))
    clock, market = [1000.0], [False]
    tracker._monotonic = lambda: clock[0]
    tracker._shared_market_open = lambda: market[0]
    tracker.cfg.positions_shared_seconds = 3
    calls = _counting_positions(tracker)
    gate = threading.Event()
    real = tracker.positions

    def held(now=None, status="open"):
        if len(calls) > 1:
            gate.wait(10)                        # every build after the first is slow, held until released
        return real(now, status)
    tracker.positions = held

    async def answered_at_once(step: float) -> bool:
        clock[0] += step
        try:
            await asyncio.wait_for(tracker.shared_positions("all"), 1)
            return True
        except asyncio.TimeoutError:
            return False

    async def reads():
        await tracker.shared_positions("all")
        off = await answered_at_once(SHARED_SERVE_STALE_S + 5)                 # old code: waited (False)
        await tracker._shared_builds["all"]                                     # the one background build (unheld)
        tracker.changed("sync")                                                 # a pass announced a change
        changed = await answered_at_once(SHARED_SERVE_STALE_S + 5)
        gate.set()
        await tracker._shared_builds["all"]
        gate.clear()
        market[0] = True
        in_session = await answered_at_once(SHARED_SERVE_STALE_S + 5)
        gate.set()
        await tracker._shared_builds["all"]
        gate.clear()
        market[0] = False
        too_old = await answered_at_once(SHARED_SERVE_STALE_OFF_MARKET_S + 1)
        gate.set()
        return off, changed, in_session, too_old
    assert run(reads()) == (True, False, False, False)


def test_t2258_concurrent_service_reads_wait_for_one_build(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker))
    tracker._monotonic = lambda: 50.0
    calls = _counting_positions(tracker)

    async def many():
        return await asyncio.gather(*(tracker.shared_positions("all") for _ in range(6)))
    out = run(many())
    assert calls == ["all"] and len(set(out)) == 1


def test_t2258_window_zero_builds_every_service_read(setup):
    tracker, upstream, _ = setup
    run(sync(upstream, tracker))
    tracker.cfg.positions_shared_seconds = 0
    calls = _counting_positions(tracker)
    app = FastAPI()
    app.include_router(personal_router(tracker))
    client = TestClient(app)
    for _ in range(3):
        client.get("/api/trades/personal/positions", headers={"user-agent": "python-httpx/0.27.0"})
    assert calls == ["open", "open", "open"]
