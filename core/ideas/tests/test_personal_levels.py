"""Personal trades: core rule levels for the user's own positions (decision support only, fail closed)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas.ideas import levels as lv
from ideas.ideas.equity import flash_levels
from shared.contracts.daily_context import DailyContext
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from ideas.ideas.router import build_router
from shared.session import IST
from ideas.ideas.option_levels import atr_levels
from ideas.ideas.store import IdeaStore

PARAMS = load_params()
# A legacy risk.yaml `trading` block (removed by T-362) must never revive a limit: kept here as a stale-config fixture.
RISK = ({"trading": {"max_risk_per_trade_rupees": 999, "max_daily_loss_rupees": 999},
         "entry": {"min_risk_reward": 1.5}}, "test1234")
OPENED = datetime(2026, 10, 1, 10, 50, tzinfo=IST)


def ctx(**overrides) -> DailyContext:
    base = dict(symbol="APLAPOLLO", session=date(2026, 9, 30), open=2150, high=2190, low=2140, close=2170,
                volume=1e6, ema9=2165, ema20=2150, ema50=2100, ema200=1900, rsi=58, atr=45.0, macd_hist=-1,
                volume_ratio=1.2, avg_volume20=1e6, turnover_cr=200, hh20=2200, hh50=2250, hh252=2300, ll20=2050,
                ll50=2000, low3=2140, high3=2200, ret20=0.02, sessions=300)
    base.update(overrides)
    return DailyContext(**base)


def option_req(**over) -> dict:
    req = {"kind": "OPTION", "tradingsymbol": "APLAPOLLO26OCT2140PE", "underlying": "APLAPOLLO", "side": "BUY",
           "expiry": "2026-10-27", "strike": 2140, "option_type": "PE", "entry_price": 51.0, "quantity": 700,
           "lot_size": 350, "opened_at": OPENED.isoformat()}
    req.update(over)
    return req


def test_option_levels_reuse_the_atr_levels_and_label():
    out = lv.compute(option_req(), ctx=ctx(), spot=2159.9, spot_source="UNDERLYING_1M_CLOSE_AT_ENTRY",
                     risk=RISK, now=OPENED)
    contract = Contract("APLAPOLLO26OCT2140PE", 0, "APLAPOLLO", date(2026, 10, 27), 2140.0, "PE", 350)
    stop, targets, vol, invalidation = atr_levels(51.0, 2159.9, contract, OPENED, 45.0, PARAMS["option_levels"])
    assert out["status"] == "AVAILABLE" and out["label"] == "Rule levels — decision support, not advice"
    assert out["stop"] == stop and out["targets"] == list(targets) and out["underlying_invalidation"] == invalidation
    assert out["config_version"] == PARAMS["config_version"] and out["inputs"]["implied_vol"] == vol
    risk = out["risk"]
    assert risk["rupees_to_stop"] == round((51.0 - stop) * 700, 2) and risk["lots"] == 2
    # T-400 / T-887: no guardrail rupee limit and no 1R budget keys at all (facts only, no personal rules)
    assert not {"per_trade_limit", "daily_limit", "budget", "budget_reason", "budget_label", "one_r"} & set(risk)
    # T-1522: the risk card's reward:risk is the figure the gate check judged, on the configured basis
    assert risk["reward_risk"] == risk["checks"][0]["value"] and risk["rr_basis"] == "t1"   # no rr_basis key: T1
    assert "reward_risk_t1" not in risk
    assert [c["name"] for c in risk["checks"]] == ["risk_reward"]      # the removed helpers are gone (review M5)
    assert out["trailing"]["mode"] == PARAMS["exits"]["trailing"]["mode"]
    assert out["trailing"]["trailing_stop"] == stop and out["trailing"]["moved"] is False


def test_trailing_moves_with_the_exit_rule_and_never_down():
    first = lv.compute(option_req(), ctx=ctx(), spot=2159.9, spot_source="X", risk=RISK, now=OPENED)
    stop, targets = first["stop"], first["targets"]
    risk_r = 51.0 - stop
    trail = PARAMS["exits"]["trailing"]
    peak = 51.0 + trail["step_r"] * risk_r + 0.5
    assert peak < targets[0], "the configured trailing step lands beyond T1: this case needs a step that trails before T1"
    moved = lv.trailing_step(51.0, stop, targets, PARAMS, {"peak": peak}, OPENED)
    assert moved["moved"] is True and moved["trailing_stop"] > stop
    again = lv.trailing_step(51.0, stop, targets, PARAMS, {**moved["state"], "peak": peak}, OPENED)
    assert again["moved"] is False and again["trailing_stop"] == moved["trailing_stop"]


def test_equity_and_future_reuse_flash_levels():
    out = lv.compute({"kind": "EQUITY", "tradingsymbol": "INFY", "side": "BUY", "entry_price": 1500,
                      "quantity": 10}, ctx=ctx(symbol="INFY", atr=30), spot=None, spot_source=None,
                     risk=RISK, now=OPENED)
    target, stop = flash_levels("BUY", 1500, ctx(symbol="INFY", atr=30), PARAMS)
    assert out["status"] == "AVAILABLE" and out["targets"] == [target] and out["stop"] == stop
    assert out["trailing"]["mode"] == "not_applicable" and out["lot_size"] == 1
    short = lv.compute({"kind": "FUTURE", "underlying": "INFY", "side": "SELL", "entry_price": 1500,
                        "quantity": -400, "lot_size": 400}, ctx=ctx(atr=30), spot=None, spot_source=None,
                       risk=RISK, now=OPENED)
    assert short["status"] == "AVAILABLE" and short["stop"] > 1500 > short["targets"][0]


@pytest.mark.parametrize("req, needle", [
    (option_req(side="SELL"), "bought options only"),
    (option_req(entry_price=None), "entry_price"),
    (option_req(lot_size=None), "lot_size"),
    (option_req(strike=None), "contract fields"),
    (option_req(opened_at="2026-10-01T10:50:00"), "timezone"),
])
def test_missing_inputs_are_unavailable_with_reasons(req, needle):
    out = lv.compute(req, ctx=ctx(), spot=2159.9, spot_source="X", risk=RISK, now=OPENED)
    assert out["status"] == "UNAVAILABLE" and out["stop"] is None and out["targets"] == []
    assert any(needle in r for r in out["reasons"]), out["reasons"]


def test_no_atr_or_spot_is_unavailable_never_a_guess():
    assert lv.compute(option_req(), ctx=None, spot=2159.9, spot_source="X", risk=RISK)["status"] == "UNAVAILABLE"
    out = lv.compute(option_req(), ctx=ctx(), spot=None, spot_source=None, risk=RISK)
    assert out["status"] == "UNAVAILABLE" and any("spot" in r for r in out["reasons"])


LATE_RISK = ({"entry": {"min_risk_reward": 1.5, "last_new_entry_time_ist": "15:15"}}, "test1234")


def test_t2946_a_late_option_entry_without_spot_gets_the_same_day_premium_stop_and_the_cutoff_flag():
    """T-2946 (live 5 Nov, BRITANNIA 5050 CE bought 15:26): the spot froze at the 15:15 cut-off, so the old answer was
    UNAVAILABLE ('underlying spot at entry unavailable') and the trade had no stop at all."""
    late = datetime(2026, 10, 1, 15, 26, tzinfo=IST)
    out = lv.compute(option_req(opened_at=late.isoformat()), ctx=ctx(), spot=None, spot_source=None, risk=LATE_RISK,
                     now=late)
    opts = PARAMS["options"]
    assert out["status"] == "AVAILABLE" and out["horizon"] == "SAME_DAY" and out["reasons"] == []
    assert out["stop"] == pytest.approx(51.0 * (1 - opts["min_risk_pct"] / 100), abs=0.05) and out["stop"] < 51.0
    assert out["targets"] and all(t > 51.0 for t in out["targets"]) and out["risk"]["rupees_to_stop"] > 0
    assert out["past_cutoff"] == {"cutoff": "15:15", "entered": "15:26",
                                  "words": "entered 15:26, past the 15:15 cut-off for new entries"}
    assert "past the 15:15 cut-off" in out["method"]
    no_ctx = lv.compute(option_req(opened_at=late.isoformat()), ctx=None, spot=None, spot_source=None,
                        risk=LATE_RISK, now=late)
    assert no_ctx["status"] == "AVAILABLE", "the premium stop needs neither the spot nor the daily ATR"


def test_t2946_the_cutoff_flag_rides_on_normal_levels_and_an_earlier_entry_without_spot_stays_unavailable():
    at_cut = datetime(2026, 10, 1, 15, 15, tzinfo=IST)   # AT the boundary is outside the entry window
    with_spot = lv.compute(option_req(opened_at=at_cut.isoformat()), ctx=ctx(), spot=2159.9,
                           spot_source="UNDERLYING_1M_CLOSE_AT_ENTRY", risk=LATE_RISK, now=at_cut)
    assert with_spot["status"] == "AVAILABLE" and with_spot["past_cutoff"]["entered"] == "15:15"
    early = lv.compute(option_req(), ctx=ctx(), spot=None, spot_source=None, risk=LATE_RISK, now=OPENED)
    assert early["status"] == "UNAVAILABLE" and early["past_cutoff"] is None


class BrokenCatalogue:
    async def catalogue(self):
        raise ValueError("Kite credentials unavailable")


def _app(tmp_path, service=None):
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    service = service or SimpleNamespace(watch_market=BrokenCatalogue(), state={})
    app = FastAPI()
    app.include_router(build_router(SimpleNamespace(), service, store))
    return TestClient(app), store


def test_levels_route_fails_closed_when_kite_is_down(tmp_path):
    client, _ = _app(tmp_path)
    body = client.post("/api/ideas/levels", json=option_req()).json()
    assert body["status"] == "UNAVAILABLE" and body["label"].startswith("Rule levels")
    assert any("catalogue" in n for n in body["notes"])


def test_levels_route_uses_gathered_inputs(tmp_path, monkeypatch):
    async def fake_gather(service, req, now=None):
        return ctx(), 2159.9, "UNDERLYING_1M_CLOSE_AT_ENTRY", []
    monkeypatch.setattr(lv, "gather", fake_gather)
    client, _ = _app(tmp_path)
    body = client.post("/api/ideas/levels", json=option_req()).json()
    assert body["status"] == "AVAILABLE" and len(body["targets"]) == 3 and body["stop"] < 51.0


def test_gather_reads_daily_context_and_spot_at_entry():
    import asyncio
    from shared.contracts.bar import Bar
    days = [Bar(datetime(2026, 6, 1, 9, 15, tzinfo=IST) + timedelta(days=i), 100 + i, 103 + i, 98 + i, 101 + i, 1e5)
            for i in range(120)]

    class Store:
        bars = days
        def last_daily_session(self, key): return date(2026, 9, 30)
        def daily_bars(self, key): return self.bars
        def upsert_daily_bars(self, key, bars): raise AssertionError("no refresh expected")

    class Market:
        async def catalogue(self):
            return [{"symbol": "APLAPOLLO", "exchange": "NSE", "segment": "NSE", "instrument_token": 7,
                     "provider_symbol": "NSE:APLAPOLLO", "underlying": "APLAPOLLO"}]

    async def history(token, interval, start, end):
        assert interval == "1m" and token == 7
        return [Bar(OPENED - timedelta(minutes=2), 1, 1, 1, 2160.5, 1), Bar(OPENED - timedelta(minutes=1), 1, 1, 1, 2159.9, 1)]

    service = SimpleNamespace(watch_market=Market(), store=Store(), _history=history,
                              last_completed_session=lambda now: date(2026, 9, 30))
    found, spot, source, notes = asyncio.run(lv.gather(service, option_req(), OPENED))
    assert found is not None and found.session < OPENED.date() and found.atr > 0
    assert spot == 2159.9 and source == "UNDERLYING_1M_CLOSE_AT_ENTRY" and notes == []


def test_personal_events_filed_as_personal_trade_with_label(tmp_path):
    client, store = _app(tmp_path)
    event = {"event_id": "p1", "category": "PERSONAL_TRADE", "source": "PERSONAL", "event_type": "STOP_NEAR",
             "tradingsymbol": "APLAPOLLO26OCT2140PE", "underlying": "APLAPOLLO", "message": "Near the stop 42.",
             "event_timestamp": datetime.now(timezone.utc).isoformat()}
    ok = client.post("/api/ideas/inbox/personal-events", json=event)
    assert ok.status_code == 200 and ok.json()["status"] == "accepted"
    item = store.inbox.get("p1")
    assert item["category"] == "PERSONAL_TRADE" and item["status"] == "ALERT_ONLY"   # T-229: never pending
    assert item["message"].startswith("Your position (personal trade) — rule levels, decision support only")
    assert client.post("/api/ideas/inbox/personal-events", json=event).status_code == 200  # idempotent
    bad = client.post("/api/ideas/inbox/personal-events", json={**event, "event_id": "p2", "category": "TRADE"})
    assert bad.status_code == 422


def test_gather_uses_last_traded_price_outside_the_session_when_quotes_are_stale():
    """User 5 Oct: a carried position needs levels before the open; Kite quotes are not VALID off-session."""
    import asyncio
    from shared.contracts.bar import Bar
    days = [Bar(datetime(2026, 6, 1, 9, 15, tzinfo=IST) + timedelta(days=i), 100 + i, 103 + i, 98 + i, 101 + i, 1e5)
            for i in range(120)]

    class Store:
        bars = days
        def last_daily_session(self, key): return date(2026, 9, 30)
        def daily_bars(self, key): return self.bars
        def upsert_daily_bars(self, key, bars): raise AssertionError("no refresh expected")

    class Market:
        async def catalogue(self):
            return [{"symbol": "APLAPOLLO", "exchange": "NSE", "segment": "NSE", "instrument_token": 7,
                     "provider_symbol": "NSE:APLAPOLLO", "underlying": "APLAPOLLO"}]

    class Manager:
        async def fetch_zerodha_quotes(self, symbols):
            return [{"instrument": symbols[0], "status": "STALE", "last_price": 2150.0}]

    async def history(token, interval, start, end):
        return []

    service = SimpleNamespace(watch_market=Market(), store=Store(), _history=history, manager=Manager(),
                              last_completed_session=lambda now: date(2026, 9, 30))
    found, spot, source, notes = asyncio.run(lv.gather(service, option_req(), None))
    assert spot == 2150.0 and source == "LAST_TRADED_STALE" and any("market closed" in n for n in notes)


def test_personal_positions_passthrough_returns_open_chart_fields_only(tmp_path, monkeypatch):
    """Markets tab charts the user's own open positions (user, 5 Oct); closed rows and account fields are dropped."""
    import httpx
    body = {"as_of": "2026-10-05T07:10:00+05:30", "items": [
        {"id": "a", "tradingsymbol": "NIFTY26O0622400CE", "instrument_token": 12345, "quantity": 65, "avg_price": 152.75,
         "status": "OPEN", "pnl": 568.75, "levels": {"underlying_invalidation": 22323.88}},
        {"id": "b", "tradingsymbol": "NIFTY26O0622500PE", "instrument_token": 6789, "quantity": 0, "status": "CLOSED"}]}
    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=body) if request.url.path == "/api/trades/personal/positions"
        else httpx.Response(404)), **kw))
    store = IdeaStore(tmp_path / "ideas.sqlite3", "LIVE")
    store.initialize()
    app = FastAPI()
    app.include_router(build_router(SimpleNamespace(trade_tracker_url="http://tracker"),
                                    SimpleNamespace(watch_market=BrokenCatalogue(), state={}), store))
    data = TestClient(app).get("/api/ideas/personal/positions").json()
    assert [p["instrument_token"] for p in data["items"]] == [12345]
    assert "pnl" not in data["items"][0] and data["mode"] == "WATCH_ONLY"


def test_personal_positions_without_tracker_url_is_503(tmp_path):
    client, _ = _app(tmp_path)
    assert client.get("/api/ideas/personal/positions").status_code == 503


def test_risk_block_reports_sizing_facts_only_never_a_stop():
    """R-083: sizing is information only; the stop is unchanged. T-887 (owner 16 Oct: no personal rules): an old
    caller's 1R is ignored: no lot count, no OVER_BUDGET / SKIP_SIZE flag, no R; the rupee facts stay."""
    risk = RISK[0]
    over = lv.risk_block(50.0, 46.0, [60.0], 1050, 350, risk, "v", one_r=3000.0)   # one lot 1,400; 3 lots held
    assert over["risk_at_stop"] == 4200.0 and over["one_lot_risk"] == 1400.0 and over["rupees_to_stop_per_lot"] == 1400.0
    assert not {"lots_that_fit", "size_flag", "size_text", "budget", "one_r", "risk_at_stop_r"} & set(over)
    assert "1R" not in str(over)


def test_risk_block_ignores_a_legacy_trading_block_and_shows_no_budget_without_one_r(monkeypatch):
    """D-006 / T-400: a stale risk.yaml `trading` block never revives a limit; no 1R -> no budget, with a reason."""
    from ideas import guardrails
    monkeypatch.setattr(guardrails, "load", lambda path=None: {"enabled": False, "trades_per_day": 5})
    out = lv.risk_block(50.0, 42.0, [60.0], 350, 350, RISK[0], "v", one_r_reason="Kite margins not read yet today")
    assert out["max_trades_per_day"] is None and "size_flag" not in out and "budget" not in out   # T-887
    assert "daily_limit" not in out


def test_personal_levels_and_expiry_next_day_option_gets_same_day_premium_stop():
    """T-2003: 26 Oct NIFTY 22700PE (expiry 27 Oct = 1 session) bought 286: the staged 2-session levels put the stop
    42 % below entry (166.7) and no warning ever fired. Inside the staged expiry floor the stop is the intraday option
    rule's premium floor (options.min_risk_pct) and targets options.targets_r x R."""
    opened = datetime(2026, 10, 26, 9, 22, tzinfo=IST)
    req = option_req(tradingsymbol="NIFTY26O2722700PE", underlying="NIFTY", strike=22700, option_type="PE",
                     expiry="2026-10-27", entry_price=286.0, quantity=130, lot_size=65, opened_at=opened.isoformat())
    contract = Contract("NIFTY26O2722700PE", 0, "NIFTY", date(2026, 10, 27), 22700.0, "PE", 65)
    opts = PARAMS["options"]
    floor = 286.0 * (1 - opts["min_risk_pct"] / 100)
    # wide day (ATR 420): the old staged stop is far below the premium floor -> the floor
    out = lv.compute(req, ctx=ctx(symbol="NIFTY_50", close=22750, atr=420.0), spot=22520.0,
                     spot_source="UNDERLYING_1M_CLOSE_AT_ENTRY", risk=RISK, now=opened)
    old = atr_levels(286.0, 22520.0, contract, opened, 420.0, PARAMS["option_levels"])
    assert old is not None and old[0] < floor - 20          # the old answer: a stop far wider than the floor
    assert out["status"] == "AVAILABLE" and out["horizon"] == "SAME_DAY"
    assert out["stop"] == pytest.approx(floor, abs=0.05) and out["stop"] < 286.0
    risk = 286.0 - out["stop"]
    assert out["targets"] == [pytest.approx(286.0 + k * risk, abs=0.05) for k in opts["targets_r"]]
    assert out["underlying_invalidation"] is None and "same-day premium levels" in out["method"]
    # quiet day: a staged stop nearer than the floor is kept (never widened)
    quiet = lv.compute(req, ctx=ctx(symbol="NIFTY_50", close=22750, atr=210.0), spot=22690.0,
                       spot_source="UNDERLYING_1M_CLOSE_AT_ENTRY", risk=RISK, now=opened)
    near = atr_levels(286.0, 22690.0, contract, opened, 210.0, PARAMS["option_levels"])
    assert near[0] > floor and quiet["stop"] == near[0]


@pytest.mark.parametrize("expiry, same_day", [("2026-10-26", True), ("2026-10-28", True), ("2026-10-29", False)])
def test_personal_levels_and_expiry_floor_is_the_option_levels_floor(expiry, same_day):
    """T-2003: fewer sessions to expiry than staged.expiry_floor (3) -> same-day levels; at the floor -> staged."""
    opened = datetime(2026, 10, 26, 10, 0, tzinfo=IST)
    contract = Contract("X", 0, "NIFTY", date.fromisoformat(expiry), 22700.0, "PE", 65)
    assert lv.near_expiry(contract, opened, PARAMS) is same_day
