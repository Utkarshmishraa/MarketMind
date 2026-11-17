"""Pullback read, the trades side (owner 7 Nov 2026). Old code: no trigger, no facts, no reads table. Fixed clock, mocked
collector, market-data and ai/. SIMULATED bars and positions. Nothing here reaches an order, a gate or an approval."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from shared.contracts import ema_pullback as rule
from shared.contracts.session_date import IST
from trades import pullback_read as pr
from trades.personal_trades import PersonalTracker
from trades.storage import TradeRepository

CFG = pr.load_config()
S = rule.settings_of(CFG)
MON = datetime(2026, 11, 9, 11, 0, tzinfo=IST)   # a trading Monday, in session


def candle(at, o, h, l, c, v=100.0):
    return rule.Candle(at, o, h, l, c, v)


def rising(n=120, step=1.0, dip=0.0, start=1000.0):
    """A steady climb: EMA20 over EMA50, EMA20 rising, ATR about 3."""
    t0 = datetime(2026, 11, 6, 9, 15, tzinfo=IST)
    return [candle(t0 + timedelta(minutes=5 * i), start + i * step, start + i * step + 2, start + i * step - 1,
                   start + i * step + dip) for i in range(n)]


def falling(n=120):
    t0 = datetime(2026, 11, 6, 9, 15, tzinfo=IST)
    return [candle(t0 + timedelta(minutes=5 * i), 2000 - i, 2000 - i + 1, 2000 - i - 2, 2000 - i) for i in range(n)]


def ce(**over):
    return {"id": "p1", "position_key": "SIM|NFO|NRML", "exchange": "NFO", "kind": "OPTION", "side": "BUY", "option_type": "CE", "underlying": "SIMULATED", "strike": 1100.0,
            "expiry": "2026-11-24", "quantity": 700, "lot_size": 350, "avg_price": 40.0, "ltp": 30.0, "tradingsymbol": "SIM26NOV1100CE",
            "instrument_token": 77, "opened_at": "2026-11-09T04:00:00+00:00",
            "levels": {"inputs": {"spot": 1110.0, "implied_vol": 0.3}}, **over}


# ---- the rule ----

@pytest.mark.parametrize("leg,way", [
    ({"kind": "OPTION", "side": "BUY", "option_type": "CE"}, 1), ({"kind": "OPTION", "side": "BUY", "option_type": "PE"}, -1),
    ({"kind": "OPTION", "side": "SELL", "option_type": "CE"}, -1), ({"kind": "OPTION", "side": "SELL", "option_type": "PE"}, 1),
    ({"kind": "FUTURE", "side": "SELL"}, -1), ({"kind": "EQUITY", "side": "BUY"}, 1), ({"kind": "OPTION", "side": "BUY"}, None)])
def test_each_segment_and_side_has_its_way(leg, way):
    assert rule.gains_when_underlying(leg) == way


def test_near_the_line_in_a_trend_the_same_way_fires_with_its_failure_level():
    candles = rising()
    state = rule.line_state(candles, S)
    assert state["trend"] == 1
    hit = rule.trigger(state["line"] + 0.1, 1, candles, S)
    assert hit["failure_level"] == pytest.approx(state["line"] - 0.5 * state["atr"])
    assert abs(hit["distance_atr"]) <= 0.5


def test_it_is_mirrored_for_puts():
    candles = falling()
    state = rule.line_state(candles, S)
    assert state["trend"] == -1
    hit = rule.trigger(state["line"] - 0.1, -1, candles, S)
    assert hit["failure_level"] == pytest.approx(state["line"] + 0.5 * state["atr"])


def test_no_trigger_against_the_trend_far_from_the_line_or_on_short_history():
    candles = rising()
    state = rule.line_state(candles, S)
    assert rule.trigger(state["line"], -1, candles, S) is None                         # a put in an uptrend
    assert rule.trigger(state["line"] + state["atr"], 1, candles, S) is None           # 1 ATR away
    assert rule.trigger(state["line"], 1, candles[:40], S) is None                     # EMA50 not reached: fails closed
    assert rule.trigger(None, 1, candles, S) is None


def test_candles_are_closed_only_and_sit_on_the_session_grid():
    t0 = datetime(2026, 11, 6, 9, 15, tzinfo=IST).astimezone(timezone.utc)
    row = lambda m, c: type("R", (), dict(open_time=t0 + timedelta(minutes=m), open=c, high=c + 1, low=c - 1, close=c, volume=10))
    rows = [row(m, 100.0 + m) for m in range(8)]
    got = rule.closed_candles(rows, 5, t0 + timedelta(minutes=8))
    assert len(got) == 1 and got[0].close == 104.0 and got[0].volume == 50
    assert got[0].at.astimezone(IST).strftime("%H:%M") == "09:15"


# ---- the score ----

def score_of(session_closes, today, level=100.0, direction=1):
    days = (date(2026, 11, 9), date(2026, 11, 10), date(2026, 11, 11))
    at = datetime(2026, 11, 9, 10, 0, tzinfo=IST)
    bars = {d: [candle(at + timedelta(days=i, minutes=5 * j), c, c, c, c) for j, c in enumerate(closes)]
            for i, (d, closes) in enumerate(zip(days, session_closes))}
    prices = {d: 10.0 + i for i, d in enumerate(days) if i < len(session_closes)}
    return rule.score({"trigger_at": at, "failure_level": level, "direction": direction, "price_at_read": 12.0,
                       "lot_size": 50, "gains_when_price": "rises"}, bars, prices, days, today)


def test_a_line_that_holds_all_three_sessions_is_complete():
    out = score_of([[101], [102], [103]], date(2026, 11, 11))
    assert (out["held_day"], out["held_next"], out["held_second"], out["complete"]) == (True, True, True, True)
    assert (out["price_day_close"], out["price_second_close"]) == (10.0, 12.0)


def test_a_break_stays_broken_and_a_future_session_stays_unknown():
    out = score_of([[101, 99]], date(2026, 11, 9))
    assert (out["held_day"], out["held_next"], out["held_second"], out["complete"]) == (False, None, None, False)
    out = score_of([[101, 99], [150], [150]], date(2026, 11, 11))
    assert (out["held_next"], out["held_second"]) == (False, False)


def test_a_session_without_candles_is_unknown_never_held():
    assert score_of([[], [101], [101]], date(2026, 11, 11))["held_day"] is None


def test_a_put_breaks_upward():
    assert score_of([[99, 101]], date(2026, 11, 9), direction=-1)["held_day"] is False


# ---- the facts ----

def hit_of(direction=1):
    candles = rising() if direction == 1 else falling()
    state = rule.line_state(candles, S)
    return candles, rule.near(state, state["line"] + 0.1 * direction, direction, S)


def facts_of(pos=None, **market):
    candles, hit = hit_of()
    return pr.build_facts(pos or ce(), "5m", hit, candles, S, CFG, MON.astimezone(timezone.utc), market=market,
                          own_record={"closed": 3}, book={"open_rupees": 100.0})


def test_every_fact_is_named_and_what_is_not_held_says_so():
    facts = facts_of()
    for name in ("clock_and_line", "candle", "volume_on_dip", "depth_under_line", "nifty", "sector", "daily_trend", "weekly_trend",
                 "futures_oi", "premium_change", "time_left", "own_record", "book", "gift", "proves_it_wrong"):
        assert name in facts
    assert facts["futures_oi"]["available"] is False and facts["sector"]["available"] is False
    assert facts["nifty"]["available"] is False


def test_t3204_the_sector_is_the_stocks_industry_in_the_nse_list_or_says_why_not():
    body = {"status": "FRESH", "members": [{"symbol": "INFY", "sector": "Information Technology"}]}
    assert pr.sector_fact("INFY", body) == {"available": True, "name": "Information Technology",
                                            "source": pr.SECTOR_SOURCE, "list_status": "FRESH"}
    assert pr.sector_fact("TCS", body) == pr.not_available("TCS is not in the NIFTY 500 list")
    assert pr.sector_fact("NIFTY", body) == pr.not_available("an index has no sector")
    assert pr.sector_fact("INFY", None) == pr.not_available("the NIFTY 500 member list could not be read")


def test_whether_the_candle_closed_back_is_the_named_fact():
    assert facts_of()["candle"]["closed_back_over_line"] is True
    _, hit = hit_of()
    state = rule.line_state(rising(), S)
    low = candle(state["candle"].at, state["line"], state["line"], state["line"] - 2, state["line"] - 1)
    out = pr.build_facts(ce(), "5m", {**hit, "candle": low}, rising(), S, CFG, MON, market={}, own_record={}, book={})
    assert out["candle"]["closed_back_over_line"] is False and out["depth_under_line"]["atr"] > 0


def test_the_premium_split_adds_up_to_the_change():
    split = pr.premium_split(ce(), 1105.0, MON)
    assert split["basis"].startswith("modelled at the entry IV; approximate") and split["decay"] < 0
    assert split["price"] + split["decay"] + split["iv"] - split["entry_mismatch"] == pytest.approx(split["since_entry"], abs=0.03)


def test_no_split_without_the_entry_and_not_on_a_future():
    assert pr.premium_split(ce(levels={}), 1105.0, MON)["available"] is False
    assert pr.premium_split({"kind": "FUTURE"}, 1105.0, MON)["why"] == "not an option"


def test_volume_is_not_available_on_no_volume_never_light():
    flat = [c._replace(volume=0.0) for c in rising()]
    assert pr.volume_fact(flat, CFG, "traded")["available"] is False
    assert pr.volume_fact(rising(), CFG, "nearest future") == {"ratio_to_prior": 1.0, "falling": False, "source": "nearest future"}


def test_daily_and_weekly_trend_read_closed_candles_only():
    today = date(2026, 11, 9)
    rows = [[(today - timedelta(days=n)).isoformat() + "T00:00:00+05:30", 0, 0, 0, 3000.0 - n, 0] for n in range(1, 300)]
    rows.append([today.isoformat() + "T00:00:00+05:30", 0, 0, 0, 1.0, 0])   # today's forming candle must not count
    out = pr.day_and_week(rows, 1, today)
    assert out["daily_trend"]["same_way"] is True and out["weekly_trend"]["same_way"] is True
    assert out["daily_trend"]["last_close"] == 2999.0
    assert pr.day_and_week([], 1, today)["daily_trend"]["available"] is False


def test_add_inputs_need_every_figure_and_price_the_failure_level():
    _, hit = hit_of()
    inputs = pr.add_inputs(ce(), hit, {"open_rupees": 21000.0, "delta_rupees": 400000.0}, MON)
    assert inputs["gains_when_price"] == "rises" and inputs["price_at_failure"] < 30.0
    assert pr.add_inputs(ce(ltp=None), hit, {}, MON) is None


def test_a_sold_call_counts_against_the_rise():
    candles, hit = hit_of(-1)
    inputs = pr.add_inputs(ce(side="SELL", strike=round(hit["price"], -1)), hit, {}, MON)
    assert inputs["gains_when_price"] == "falls" and inputs["delta_rupees_per_lot"] < 0


def test_the_tested_record_is_the_one_stated_by_the_owner():
    assert "7.5 years" in CFG["tested_record"] and "86 %" in CFG["tested_record"]
    assert CFG["add_cap_lots"] <= 2


# ---- the pass, on a real repository with mocked services ----

class Services:
    """collector, market-data and ai/ as one mock. Records what ai/ was asked; ``ai`` = 'up', 'down'."""

    def __init__(self, ai="up", rows=None):
        self.ai, self.posted, self.reads, self.member_reads = ai, [], [], 0
        self.tick, self.tick_posts, self.instrument_reads = None, [], 0   # T-3204: the future's stream tick
        self.rows = rows if rows is not None else self.bars()

    @staticmethod
    def bars():
        t0 = MON.astimezone(timezone.utc) - timedelta(minutes=2000)
        return [{"ts_open": (t0 + timedelta(minutes=i)).isoformat(), "o": 1000 + i * 0.1, "h": 1001 + i * 0.1,
                 "l": 999 + i * 0.1, "c": 1000 + i * 0.1, "v": 10} for i in range(2000)]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/indicators/"):
            return httpx.Response(200, json={"instrument_token": 5})
        if path.startswith("/bars/"):
            return httpx.Response(200, json={"tf": "1m", "covers_from": None, "complete_through": MON.astimezone(timezone.utc).isoformat(), "bars": self.rows})
        if path == "/api/market/recorded":
            return httpx.Response(200, json={"bars": {"day": []}})
        if path == "/kite/dashboard/members":   # T-3204: the broker's NIFTY 500 list (SIMULATED rows)
            self.member_reads += 1
            return httpx.Response(200, json={"status": "FRESH", "members": [
                {"symbol": "SIMULATED", "sector": "Capital Goods"}, {"symbol": "OTHER", "sector": "Power"}]})
        if path == "/api/market/instruments/NFO":   # T-3204: market-data's held NFO list (SIMULATED rows)
            self.instrument_reads += 1
            return httpx.Response(200, json={"provider": "KITE", "exchange": "NFO", "instruments": [
                {"instrument_token": "901", "tradingsymbol": "SIMULATED26NOVFUT", "name": "SIMULATED", "expiry": "2026-11-24", "segment": "NFO-FUT"},
                {"instrument_token": "902", "tradingsymbol": "SIMULATED26DECFUT", "name": "SIMULATED", "expiry": "2026-12-29", "segment": "NFO-FUT"}]})
        if path == "/ticks/latest" and request.method == "POST":
            self.tick_posts.append(dict(request.url.params))
            return httpx.Response(200, json={"ws": {"state": "connected"}, "ticks": {"901": self.tick} if self.tick else {}})
        if self.ai == "down":
            raise httpx.ConnectError("refused")
        if path == "/v1/pullback/reads" and request.method == "POST":
            body = json.loads(request.content)
            self.posted.append(body)
            return httpx.Response(202, json={"read_id": body["read_id"], "state": "PENDING", "record_line": "AI record: no record yet"})
        if path == "/v1/pullback/reads":
            return httpx.Response(200, json={"reads": self.reads})
        return httpx.Response(404)


@pytest.fixture
def watch(tmp_path, monkeypatch):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    tracker = PersonalTracker(repo)
    tracker.initialize()
    monkeypatch.setenv("AIAD_URL", "http://ai:8766")
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "test-token")
    w = tracker.pullback
    w.in_session = lambda now: True
    tracker._underlying_fresh = lambda data, now: True
    real = httpx.AsyncClient
    monkeypatch.setattr(pr.httpx, "AsyncClient", lambda **kw: real(transport=w.services_transport, **kw))
    return w


def hold(watch, pos):
    with watch.tracker.repo.connect() as conn:
        now = MON.isoformat()
        conn.execute("INSERT INTO personal_positions (id, position_key, status, opened_at, first_seen, updated_at, payload) VALUES (?,?,?,?,?,?,?)",
                     (pos["id"], pos["id"], "OPEN", pos["opened_at"], now, now, json.dumps({**pos, "status": "OPEN"})))


def serve(watch, services):
    watch.services_transport = httpx.MockTransport(services)
    return services


def near_leg(services):
    frames = [rule.Candle(datetime.fromisoformat(r["ts_open"]), r["o"], r["h"], r["l"], r["c"], r["v"]) for r in services.rows]
    rows = [type("R", (), dict(open_time=c.at, open=c.open, high=c.high, low=c.low, close=c.close, volume=c.volume)) for c in frames]
    state = rule.line_state(rule.closed_candles(rows, 5, MON.astimezone(timezone.utc)), S)
    return ce(underlying_quote={"ltp": state["line"] + 0.05}, strike=round(state["line"], -1))


def run(watch, now=MON):
    return asyncio.run(watch.pass_once(now.astimezone(timezone.utc), CFG))


def rows_of(watch):
    with watch.tracker.repo.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM personal_pullback_reads ORDER BY at")]


def events_of(watch):
    with watch.tracker.repo.connect() as conn:
        return [(r["type"], json.loads(r["payload"])["message"]) for r in conn.execute("SELECT type, payload FROM personal_events ORDER BY at")]


def test_a_dip_stores_the_facts_alerts_once_and_asks_with_the_limit(watch):
    services = serve(watch, Services())
    hold(watch, near_leg(services))
    assert run(watch) == 1
    row = rows_of(watch)[0]
    assert row["state"] == "PENDING" and row["timeframe"] == "5m"
    assert json.loads(row["facts"])["candle"]["closed_back_over_line"] in (True, False)
    body = services.posted[0]
    assert body["limit_seconds"] == CFG["ai_limit_seconds"] and body["context"]["add_cap_lots"] == CFG["add_cap_lots"]
    assert body["context"]["tested_record"] == CFG["tested_record"]
    assert "token" not in json.dumps(body["context"]).lower().replace("instrument_token", "")
    kinds = events_of(watch)
    assert [k for k, _ in kinds] == [pr.PULLBACK_READ]
    assert "AI read coming, up to 120 s" in kinds[0][1] and "AI record: no record yet" in kinds[0][1]


def test_t3204_a_read_holds_the_stocks_sector_read_once_a_day(watch):
    """Owner 7 Nov 2026: the sector should be held, not 'not available' (old code: always not available)."""
    services = serve(watch, Services())
    hold(watch, near_leg(services))
    assert run(watch) == 1
    sector = json.loads(rows_of(watch)[0]["facts"])["sector"]
    assert sector["available"] is True and sector["name"] == "Capital Goods" and sector["source"] == pr.SECTOR_SOURCE
    assert services.posted[0]["context"]["facts"]["sector"]["name"] == "Capital Goods"   # what the AI is given
    with watch.tracker.repo.connect() as conn:
        conn.execute("UPDATE personal_pullback_reads SET state='READY'")
    run(watch)
    assert services.member_reads == 1   # the list is read once a day


def test_t3204_near_future_is_the_nearest_unexpired_nfo_future_of_the_root():
    rows = [{"instrument_token": "1", "tradingsymbol": "INFY26OCTFUT", "name": "INFY", "expiry": "2026-10-27", "segment": "NFO-FUT"},
            {"instrument_token": "2", "tradingsymbol": "INFY26DECFUT", "name": "INFY", "expiry": "2026-12-29", "segment": "NFO-FUT"},
            {"instrument_token": "3", "tradingsymbol": "INFY26NOVFUT", "name": "INFY", "expiry": "2026-11-24", "segment": "NFO-FUT"},
            {"instrument_token": "4", "tradingsymbol": "INFY26NOV1500CE", "name": "INFY", "expiry": "2026-11-24", "segment": "NFO-OPT"},
            {"instrument_token": "5", "tradingsymbol": "NIFTY26NOVFUT", "name": "NIFTY", "expiry": "2026-11-24", "segment": "NFO-FUT"}]
    got = pr.near_futures(rows, date(2026, 11, 9))
    assert got["INFY"] == {"token": 3, "tradingsymbol": "INFY26NOVFUT", "expiry": "2026-11-24"}
    assert pr.fut_root("NIFTY 50") == "NIFTY" and got[pr.fut_root("NIFTY 50")]["token"] == 5


def test_t3204_futures_oi_change_over_the_lookback_and_the_warning():
    contract = {"token": 3, "tradingsymbol": "INFY26NOVFUT", "expiry": "2026-11-24"}
    now = MON.astimezone(timezone.utc)
    t = now.timestamp()
    samples = [(t - 40 * 60, 1000.0, 100.0), (t - 31 * 60, 1100.0, 100.0), (t - 10 * 60, 1200.0, 99.0), (t, 1210.0, 98.0)]
    fact = pr.futures_oi_fact(contract, samples, now, 1)
    assert fact["available"] is True and fact["oi"] == 1210 and fact["contract"] == "INFY26NOVFUT"
    assert fact["change"]["oi"] == 110 and fact["change"]["since_ist"] == "10:29" and fact["change"]["pct"] == 10.0
    assert fact["change"]["future_price_pct"] == -2.0 and fact["price_against_leg_with_oi_rising"] is True
    assert pr.futures_oi_fact(contract, samples, now, -1)["price_against_leg_with_oi_rising"] is False   # a short gains
    assert pr.futures_oi_fact(contract, samples[-1:], now, 1)["change"]["available"] is False
    assert pr.futures_oi_fact(contract, [], now, 1) == pr.not_available("no open-interest tick yet for INFY26NOVFUT")
    assert pr.futures_oi_fact(None, [], now, 1)["available"] is False


def test_t3204_a_read_holds_the_futures_open_interest_sampled_from_the_stream(watch):
    """Owner 7 Nov 2026: futures OI should be held (old code: always 'futures open interest per name is not held')."""
    services = serve(watch, Services())
    pos = near_leg(services)
    hold(watch, pos)
    before = MON.astimezone(timezone.utc) - timedelta(minutes=35)

    async def sample(at, oi, ltp):
        services.tick = {"oi": oi, "ltp": ltp, "recv_epoch": at.timestamp()}
        async with pr.httpx.AsyncClient() as client:
            await watch._sample_oi(client, [pos], at)

    asyncio.run(sample(before, 50000, 1010.0))
    services.tick = {"oi": 56000, "ltp": 1000.0, "recv_epoch": MON.timestamp()}
    assert run(watch) == 1
    oi = json.loads(rows_of(watch)[0]["facts"])["futures_oi"]
    assert oi["available"] is True and oi["contract"] == "SIMULATED26NOVFUT" and oi["oi"] == 56000
    assert oi["change"]["oi"] == 6000 and oi["change"]["pct"] == 12.0 and oi["price_against_leg_with_oi_rising"] is True
    assert services.posted[0]["context"]["facts"]["futures_oi"]["oi"] == 56000   # what the AI is given
    assert {p["tokens"] for p in services.tick_posts} == {"901"} and {p["tier"] for p in services.tick_posts} == {"D"}
    assert services.instrument_reads == 1   # the list is read once a day


def test_t3204_without_the_instrument_list_the_oi_fact_says_why(watch):
    class NoList(Services):
        def __call__(self, request):
            if request.url.path == "/api/market/instruments/NFO":
                return httpx.Response(503)
            return super().__call__(request)
    services = serve(watch, NoList())
    hold(watch, near_leg(services))
    assert run(watch) == 1
    oi = json.loads(rows_of(watch)[0]["facts"])["futures_oi"]
    assert oi == pr.not_available("the NFO instrument list could not be read")


def test_a_position_with_a_read_waiting_starts_no_second_and_the_same_candle_is_read_once(watch):
    services = serve(watch, Services())
    hold(watch, near_leg(services))
    run(watch)
    assert run(watch) == 0 and len(services.posted) == 1                   # still PENDING
    with watch.tracker.repo.connect() as conn:
        conn.execute("UPDATE personal_pullback_reads SET state='READY'")
    assert run(watch) == 0 and len(services.posted) == 1                   # same candle


def test_ai_down_leaves_the_facts_standing_with_the_words(watch):
    services = serve(watch, Services(ai="down"))
    hold(watch, near_leg(services))
    assert run(watch) == 1
    row = rows_of(watch)[0]
    assert row["state"] == "NOT_AVAILABLE" and row["reason"] == pr.AI_NOT_AVAILABLE and json.loads(row["facts"])
    message = events_of(watch)[0][1]
    assert "AI record: not available" in message


def test_nothing_runs_off_market_and_a_short_history_fails_closed(watch):
    services = serve(watch, Services())
    hold(watch, near_leg(services))
    watch.in_session = lambda now: False
    assert run(watch) == 0 and rows_of(watch) == []
    watch.in_session = lambda now: True
    services.rows = services.rows[-30:]
    watch._minutes.clear()
    assert run(watch) == 0 and rows_of(watch) == []


def test_in_session_reads_the_one_session_owner():
    w = pr.PullbackWatch(tracker=None)
    assert w.in_session(MON.astimezone(timezone.utc)) is True
    assert w.in_session(datetime(2026, 11, 7, 11, 0, tzinfo=IST).astimezone(timezone.utc)) is False        # a Saturday
    assert w.in_session(datetime(2026, 11, 9, 16, 0, tzinfo=IST).astimezone(timezone.utc)) is False        # after the close


def stored(watch, read_id, read, at):
    with watch.tracker.repo.connect() as conn:
        conn.execute("INSERT INTO personal_pullback_reads (read_id, position_id, session, timeframe, candle_at, at, facts, state, read)"
                     " VALUES (?,?,?,?,?,?,?,?,?)", (read_id, "p1", "2026-11-09", "5m", at, at,
                                                     json.dumps({"proves_it_wrong": {"words": "A 5m close below 990.00"}}),
                                                     "READY" if read else "PENDING", read))


def answer(read_id, read):
    return {"read_id": read_id, "state": "READY", "read": read, "confidence": "low", "why": [], "trigger_at": read_id,
            "record_line": "AI record: 1 of 2 right, same day. Line held 1 of 2 anyway"}


def test_the_first_answer_is_quiet_and_a_change_of_read_sounds_once(watch):
    services = serve(watch, Services())
    hold(watch, ce())
    stored(watch, "r1", None, "2026-11-09T05:30:00+00:00")
    services.reads = [answer("r1", "HOLDING")]
    run(watch)
    assert events_of(watch) == []                                           # updated in place, no new alert
    assert rows_of(watch)[0]["read"] == "HOLDING"
    stored(watch, "r2", None, "2026-11-09T05:35:00+00:00")
    services.reads = [answer("r2", "HOLDING")]
    run(watch)
    assert events_of(watch) == []                                           # the same read again: no sound
    stored(watch, "r3", None, "2026-11-09T05:40:00+00:00")
    services.reads = [answer("r3", "FAILING")]
    run(watch)
    kinds = events_of(watch)
    assert [k for k, _ in kinds] == ["PULLBACK_FAILING"]
    assert "AI read changed: HOLDING to FAILING" in kinds[0][1] and "AI record: 1 of 2 right" in kinds[0][1]


def test_a_rejected_answer_keeps_its_reason_and_makes_no_alert(watch):
    services = serve(watch, Services())
    hold(watch, ce())
    stored(watch, "r1", None, "2026-11-09T05:30:00+00:00")
    services.reads = [{"read_id": "r1", "state": "REJECTED", "reason": "AI read rejected: this line cites no fact", "trigger_at": "r1"}]
    run(watch)
    row = rows_of(watch)[0]
    assert row["state"] == "REJECTED" and row["reason"].startswith("AI read rejected") and row["read"] is None
    assert events_of(watch) == []


def test_a_pending_read_ends_at_its_limit_when_ai_cannot_be_asked(watch):
    services = serve(watch, Services(ai="down"))
    hold(watch, ce())
    stored(watch, "r1", None, MON.astimezone(timezone.utc).isoformat())
    run(watch)
    assert rows_of(watch)[0]["state"] == "PENDING"
    watch.in_session = lambda now: False
    run(watch, MON + timedelta(seconds=CFG["ai_limit_seconds"] + 1))
    assert rows_of(watch)[0]["state"] == "NOT_AVAILABLE"
    assert services.ai == "down"


def test_switched_off_starts_nothing(watch, monkeypatch):
    monkeypatch.setattr(pr, "load_config", lambda: {**CFG, "enabled": False})

    async def go():
        watch.tick(MON)
        return watch._task
    assert asyncio.run(go()) is None


def test_tick_never_blocks_and_a_failing_pass_does_not_raise(watch):
    async def go():
        async def boom(now, cfg):
            raise RuntimeError("no")
        watch.pass_once = boom
        watch.tick(MON)
        assert watch._task is not None and not watch._task.done()           # returned at once, running on its own
        await watch._task
        return watch.state["last_error"]
    assert asyncio.run(go()) == "RuntimeError"


def test_the_panel_serves_what_is_stored_and_always_the_tested_record(watch):
    stored(watch, "r1", "HOLDING", "2026-11-09T05:30:00+00:00")
    with watch.tracker.repo.connect() as conn:
        body = pr.panel(conn, "p1", CFG)
        empty = pr.panel(conn, "nobody", CFG)
    assert body["label"] == "AI" and body["title"] == "Pullback read" and body["tested_record"] == CFG["tested_record"]
    assert body["reads"][0]["read"] == "HOLDING" and body["cap_label"] == "UNCALIBRATED"
    assert empty["reads"] == [] and empty["tested_record"]


def test_no_read_reaches_an_order_or_a_gate():
    source = (pr.CONFIG_PATH.parents[1] / "trades" / "pullback_read.py").read_text(encoding="utf-8")
    for word in ("place_order", "modify_order", "cancel_order", "/api/ideas/levels", "approve"):
        assert word not in source
