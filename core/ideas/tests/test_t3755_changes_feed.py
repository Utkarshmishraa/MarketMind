"""T-3755 slice 2: the what-changed feed's store, service, pass and route on fixture bars and a fixed clock. Information
only: nothing here gates, sizes or sounds, and no source is a real service."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas.changes import collect as C
from ideas.changes import config as cc
from ideas.changes import detectors as D
from ideas.changes import sources, worker as W
from ideas.changes.router import build_router
from ideas.changes.service import ChangesFeed
from ideas.changes.store import ChangeStore
from ideas.storage import Repository

IST = timezone(timedelta(hours=5, minutes=30))
OPEN = datetime(2026, 11, 19, 10, 0, tzinfo=IST)          # a Thursday session minute
CFG = cc.load()
NIFTY = {"name": "NIFTY 50", "root": "NIFTY"}
HIGH = {"pdh": {"value": 100.0, "break": "above", "label": "yesterday's high"}}


@pytest.fixture
def feed(tmp_path):
    store = ChangeStore(Repository(tmp_path / "o.sqlite3"))
    store.ensure()
    return ChangesFeed(store, CFG)


def bars(closes, start=OPEN):
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        out.append({"t": start + timedelta(minutes=i), "o": prev, "h": max(prev, c) + 0.5, "l": min(prev, c) - 0.5, "c": c})
        prev = c
    return out


def cross(closes, subject=NIFTY):
    return D.level_break(subject, "market", bars(closes), {"pdh": HIGH["pdh"]}, CFG)


# --- ingest: stored once, dedupe, reversal, guard ----------------------------------------------------------------------

def test_a_break_is_stored_once_and_the_same_break_again_is_not_said_inside_30_minutes(feed):
    first = cross([98.0, 99.0, 100.5])
    assert len(feed.ingest(first, OPEN)) == 1
    assert feed.ingest(first, OPEN) == []                                   # the same pass twice
    later = cross([98.0, 99.0, 100.5], NIFTY)
    later = [{**c, "at": c["at"] + timedelta(minutes=10)} for c in later]
    assert feed.ingest(later, OPEN + timedelta(minutes=10)) == []           # 10 minutes later, same side: held back
    after_window = [{**c, "at": c["at"] + timedelta(minutes=31)} for c in later]
    assert len(feed.ingest(after_window, OPEN + timedelta(minutes=31))) == 1
    assert feed.view(OPEN + timedelta(minutes=40))["count"] == 2


def test_a_reversal_inside_the_window_is_kept(feed):
    up = cross([98.0, 99.0, 100.5])
    feed.ingest(up, OPEN)
    down = [{**up[0], "direction": -1, "at": up[0]["at"] + timedelta(minutes=5)}]
    assert len(feed.ingest(down, OPEN + timedelta(minutes=5))) == 1


def test_a_headline_the_guard_refuses_is_dropped_and_never_stored(feed):
    bad = [{**cross([98.0, 99.0, 100.5])[0], "headline": "Buy NIFTY 50 now"}]
    assert feed.ingest(bad, OPEN) == []
    assert feed.view(OPEN)["status"] == "EMPTY"


def test_stored_times_are_ist_whatever_the_candidate_zone(feed):
    utc = [{**c, "at": c["at"].astimezone(timezone.utc)} for c in cross([98.0, 99.0, 100.5])]
    [item] = feed.ingest(utc, OPEN.astimezone(timezone.utc))
    assert item["at"].endswith("+05:30") and item["as_of"].endswith("+05:30")


# --- view: order, tiers, session, since -------------------------------------------------------------------------------

def test_a_position_line_sits_above_a_bigger_market_line_and_each_line_carries_its_record(feed):
    market = [{**cross([98.0, 99.0, 103.0])[0]}]                              # a far break: magnitude at the cap
    position = D.position_state({"name": "Reliance 2900 call", "position_id": "p1"}, "hold", "exit", OPEN, CFG)
    feed.ingest(market + position, OPEN)
    body = feed.view(OPEN + timedelta(minutes=1))
    assert [i["tier"] for i in body["pinned"]] == ["position", "market"]
    assert body["label"] == "UNCALIBRATED" and body["information_only"] is True and body["last_session"] is False
    line = body["pinned"][0]
    assert line["headline"] == "Reliance 2900 call changed from hold to exit"
    assert line["record"]["n"] == 0 and line["record"]["label"] == "Not enough history yet"


def test_only_the_top_five_are_pinned_and_the_rest_are_folded(feed):
    feed.ingest([{**cross([98.0, 99.0, 100.5])[0], "level": f"l{i}", "magnitude": 1.0 + i / 10} for i in range(7)], OPEN)
    body = feed.view(OPEN)
    assert len(body["pinned"]) == 5 and len(body["folded"]) == 2
    assert min(i["score"] for i in body["pinned"]) >= max(i["score"] for i in body["folded"])


def test_the_tier_filter_and_an_unknown_tier(feed):
    feed.ingest(cross([98.0, 99.0, 100.5]) + D.position_state({"name": "X", "position_id": "p"}, "hold", "exit", OPEN, CFG), OPEN)
    assert [i["tier"] for i in feed.view(OPEN, tier="position")["pinned"]] == ["position"]
    with pytest.raises(ValueError):
        feed.view(OPEN, tier="everything")


def test_off_market_the_last_session_is_served_and_said_so(feed):
    feed.ingest(cross([98.0, 99.0, 100.5]), OPEN)
    sunday = OPEN + timedelta(days=3)
    body = feed.view(sunday)
    assert body["status"] == "OK" and body["session"] == "2026-11-19" and body["last_session"] is True


def test_since_is_a_time_whatever_zone_it_is_written_in(feed):
    feed.ingest(cross([98.0, 99.0, 100.5]), OPEN)       # the item's time is 10:02 IST
    at = cross([98.0, 99.0, 100.5])[0]["at"]
    just_after = (at + timedelta(minutes=1)).astimezone(timezone.utc).isoformat()
    just_before = (at - timedelta(minutes=1)).astimezone(timezone.utc).isoformat()
    assert feed.view(OPEN, since=just_after)["count"] == 0
    assert feed.view(OPEN, since=just_before)["count"] == 1


def test_items_older_than_keep_days_are_deleted_and_their_grades_stay(feed):
    [item] = feed.ingest(cross([98.0, 99.0, 100.5]), OPEN)
    feed.store.add_grade(item["id"], D.LEVEL_BREAK, {"followed": True, "base_followed": 1, "base_n": 4}, OPEN)
    assert feed.store.prune(OPEN + timedelta(days=29), 30) == 0
    assert feed.store.prune(OPEN + timedelta(days=31), 30) == 1
    assert feed.view(OPEN + timedelta(days=31))["status"] == "EMPTY"
    assert feed.store.record(D.LEVEL_BREAK, CFG)["n"] == 1


def test_a_class_with_a_record_carries_it_on_its_next_line(feed):
    for i in range(3):
        feed.store.add_grade(f"g{i}", D.LEVEL_BREAK, {"followed": i == 0, "base_followed": 1, "base_n": 4}, OPEN)
    [item] = feed.ingest(cross([98.0, 99.0, 100.5]), OPEN)
    assert item["record"]["n"] == 3 and item["record"]["followed"] == 1
    assert "small sample" in item["record"]["label"]
    assert "no record yet" in item["why_ranked"]                    # under min_n the lift stays 1.0


# --- collect ----------------------------------------------------------------------------------------------------------

def test_index_levels_come_from_the_plans_backdrop_and_only_when_held():
    assert set(C.index_levels({"pdh": 24800.5, "pdl": 24500.0})) == {"pdh", "pdl"}
    assert C.index_levels({"pdh": None, "pdl": "x"}) == {} and C.index_levels(None) == {}
    assert C.position_state_word("book") == "book part" and C.position_state_word("WAIT") is None


# --- the pass -----------------------------------------------------------------------------------------------------------

class FakeSources(W.Sources):
    def __init__(self, series, positions, plan=None, fail=(), shares=None):
        self.series, self._positions, self._plan, self.fail, self.calls = series, positions, plan, set(fail), []
        self.shares = shares

    async def plan(self):
        self.calls.append("plan")
        if "plan" in self.fail:
            raise RuntimeError("down")
        return self._plan if self._plan is not None else {"backdrop": {"indices": {"NIFTY": {"pdh": 100.0, "pdl": 90.0}}}}

    async def index_bars(self, instrument_id, now):
        self.calls.append(f"bars {instrument_id}")
        if "bars" in self.fail:
            raise RuntimeError("down")
        return self.series.get(instrument_id)

    async def breadth(self, instrument_id):
        self.calls.append(f"breadth {instrument_id}")
        if "breadth" in self.fail:
            raise RuntimeError("down")
        return self.shares

    async def positions(self):
        self.calls.append("positions")
        if "positions" in self.fail:
            raise RuntimeError("down")
        return self._positions


def make_worker(feed, src, now):
    return W.ChangesWorker(feed, src, clock=lambda: now, index_ids=("NIFTY",), display_name=lambda i: "NIFTY 50")


def run(coro):
    return asyncio.run(coro)


def test_a_pass_in_session_stores_the_break_and_a_changed_position_but_not_a_first_sight(feed):
    now = OPEN + timedelta(minutes=2)
    legs = [{"id": "p1", "name": "NIFTY 25000 call", "action": "HOLD"}]
    src = FakeSources({"NIFTY": bars([98.0, 99.0, 100.5])}, legs)
    w = make_worker(feed, src, now)
    first = run(w.run_pass())
    assert first["stored"] == 1 and first["missing"] == []                  # the break; the first sight of p1 says nothing
    legs[0] = {**legs[0], "action": "EXIT"}
    second = run(w.run_pass())
    assert second["stored"] == 1                                            # the break is held back (dedupe); the state change is new
    heads = [i["headline"] for i in feed.view(now)["pinned"]]
    assert heads == ["NIFTY 25000 call changed from hold to exit", "NIFTY 50 broke above yesterday's high"]


def test_a_changed_position_is_named_in_the_one_contract_style_not_kites_raw_name(feed):
    """T-4309 item 3 (live 21 Nov 2026: 'NIFTY NOV 25400 CE changed from hold to exit' beside 'NIFTY Nov 25400 Call')."""
    now = OPEN + timedelta(minutes=2)
    legs = [{"id": "p1", "name": "NIFTY NOV 25400 CE", "action": "HOLD"}]
    w = make_worker(feed, FakeSources({"NIFTY": bars([98.0, 99.0])}, legs), now)
    run(w.run_pass())
    legs[0] = {**legs[0], "action": "EXIT"}
    run(w.run_pass())
    heads = [i["headline"] for i in feed.view(now)["pinned"]]
    assert "NIFTY Nov 25400 Call changed from hold to exit" in heads
    assert not any("NOV 25400 CE" in h for h in heads)


def test_a_pass_a_minute_late_still_sees_the_bar_that_crossed(feed):
    series = bars([98.0, 99.0, 100.5, 100.6, 100.7])                               # crossed on the third bar
    src = FakeSources({"NIFTY": series[:2]}, [])
    clock = {"now": OPEN + timedelta(minutes=1)}
    w = W.ChangesWorker(feed, src, clock=lambda: clock["now"], index_ids=("NIFTY",), display_name=lambda i: "NIFTY 50")
    assert run(w.run_pass())["stored"] == 0
    src.series = {"NIFTY": series}                                                  # two bars on: the crossing bar is not the newest
    clock["now"] = OPEN + timedelta(minutes=4)
    assert run(w.run_pass())["stored"] == 1


def test_the_first_pass_of_a_run_never_replays_the_mornings_breaks_as_news(feed):
    src = FakeSources({"NIFTY": bars([98.0, 99.0, 100.5, 100.6, 100.7])}, [])      # crossed three bars ago
    w = W.ChangesWorker(feed, src, clock=lambda: OPEN + timedelta(minutes=5), index_ids=("NIFTY",), display_name=lambda i: "NIFTY 50")
    assert run(w.run_pass())["stored"] == 0


def test_a_source_that_fails_leaves_its_reading_out_and_the_rest_goes_on(feed):
    now = OPEN + timedelta(minutes=2)
    src = FakeSources({"NIFTY": bars([98.0, 99.0, 100.5])}, [], fail=("positions",))
    out = run(make_worker(feed, src, now).run_pass())
    assert out["stored"] == 1 and out["missing"] == ["positions"]
    src2 = FakeSources({"NIFTY": bars([98.0, 99.0, 100.5])}, [], fail=("plan",))
    assert run(make_worker(feed, src2, now).run_pass())["stored"] == 0       # no yesterday's high: no break, never a guess


def test_off_market_no_source_is_asked(feed):
    src = FakeSources({"NIFTY": bars([98.0, 99.0, 100.5])}, [{"id": "p", "name": "x", "action": "HOLD"}])
    sunday = OPEN + timedelta(days=3, minutes=2)
    out = run(make_worker(feed, src, sunday).run_pass())
    assert out == {"at": sunday.isoformat(), "skipped": "market closed"} and src.calls == []


def test_a_breadth_turn_needs_the_new_side_held_for_its_minutes_and_a_missed_minute_says_nothing(feed):
    src = FakeSources({}, [], shares=0.4)
    clock = {"now": OPEN}
    w = W.ChangesWorker(feed, src, clock=lambda: clock["now"], index_ids=("NIFTY",), display_name=lambda i: "NIFTY 50")
    run(w.run_pass())                                                         # 40 % of the names above their day average
    src.shares = 0.6
    stored = []
    for minute in range(1, 7):
        clock["now"] = OPEN + timedelta(minutes=minute)
        stored.append(run(w.run_pass())["stored"])
    assert stored == [0, 0, 0, 0, 1, 0]                                       # the 5th minute over 50 % is the turn; the 6th is the same turn, held back
    assert [i["headline"] for i in feed.view(clock["now"])["pinned"]] == ["NIFTY 50: most names are now above their day average price"]
    # a hole in the minutes: the pass of one minute could not read the share, so the next window is not contiguous
    gap = W.ChangesWorker(feed, FakeSources({}, [], shares=0.4), clock=lambda: clock["now"], index_ids=("BANKNIFTY",),
                          display_name=lambda i: "BANK NIFTY")
    clock["now"] = OPEN + timedelta(minutes=20)
    run(gap.run_pass())
    gap.sources.shares = 0.6
    for minute in (21, 22, 24, 25, 26, 27):                                   # minute 23 never read
        clock["now"] = OPEN + timedelta(minutes=minute)
        assert run(gap.run_pass())["stored"] == 0


def test_the_index_mood_breadth_part_is_the_share_above_the_day_average_price():
    async def mood(root):
        return {"parts": [{"key": "volatility", "facts": {}}, {"key": "breadth", "facts": {"share_above_vwap_pct": 62.0}}]}

    async def no_share(root):
        return {"parts": [{"key": "breadth", "facts": {"share_above_vwap_pct": None}}]}
    assert run(sources.LiveSources(None, None, lambda i: 1, mood_fn=mood).breadth("NIFTY")) == 0.62
    assert run(sources.LiveSources(None, None, lambda i: 1, mood_fn=no_share).breadth("NIFTY")) is None
    assert run(sources.LiveSources(None, None, lambda i: 1).breadth("NIFTY")) is None


def test_a_leg_that_left_the_open_list_starts_fresh_when_it_comes_back(feed):
    now = OPEN + timedelta(minutes=2)
    src = FakeSources({}, [{"id": "p1", "name": "Leg", "action": "HOLD"}])
    w = make_worker(feed, src, now)
    run(w.run_pass())
    src._positions = []
    run(w.run_pass())
    src._positions = [{"id": "p1", "name": "Leg", "action": "EXIT"}]
    assert run(w.run_pass())["stored"] == 0                                  # first sight again: nothing said


def test_the_loop_runs_a_pass_then_waits_the_configured_seconds_and_a_failed_pass_does_not_stop_it(feed):
    now = OPEN + timedelta(minutes=2)
    w = make_worker(feed, FakeSources({}, []), now)
    waits, reports, state = [], [], {"n": 0}

    async def boom():
        raise RuntimeError("pass failed")
    real = w.run_pass

    async def flaky():
        state["n"] += 1
        return await (boom() if state["n"] == 1 else real())
    w.run_pass = flaky

    async def sleep(seconds):
        waits.append(seconds)

    run(w.worker(sleep, lambda *e: reports.append(e), stopped=lambda: len(waits) >= 2))
    assert waits == [CFG["feed"]["pass_seconds"]] * 2 and isinstance(reports[0][0], RuntimeError) and reports[1] == ()


def test_the_session_rule_is_the_schedules_not_a_clock_in_this_module():
    assert W.in_session(OPEN) is True
    assert W.in_session(OPEN.replace(hour=8)) is False                        # before the first candle opens
    assert W.in_session(OPEN + timedelta(days=3)) is False                    # a Sunday


# --- the engine's bars -------------------------------------------------------------------------------------------------

def candle(open_time, close):
    return SimpleNamespace(open_time=open_time, close_time=open_time + timedelta(minutes=1), open=close, high=close + 1, low=close - 1, close=close)


def test_engine_bars_are_stamped_with_the_minute_they_closed_and_a_lagging_series_is_not_read():
    candles = [candle((OPEN + timedelta(minutes=i)).astimezone(timezone.utc), 100.0 + i) for i in range(3)]
    now = OPEN + timedelta(minutes=3)
    out = sources.bars_of(candles, now)
    assert [b["t"] for b in out] == [OPEN + timedelta(minutes=k) for k in (1, 2, 3)] and out[0]["t"].utcoffset() == timedelta(hours=5, minutes=30)
    assert sources.bars_of(candles, now + timedelta(minutes=10)) == []        # newest bar far behind now: no read
    assert sources.bars_of([], now) == []


class _Client:
    """A stand-in for service_client(): an async context manager whose get() answers one fixed reply."""
    def __init__(self, reply):
        self.reply, self.asked = reply, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kw):
        self.asked.append(url)
        return self.reply


def test_live_sources_read_the_engines_closed_bars_of_the_indexs_token_from_the_sessions_open(monkeypatch):
    asked = {}

    class Engine:
        async def minute_bars(self, client, token, since):
            asked.update(token=token, since=since)
            return ([candle((OPEN + timedelta(minutes=i)).astimezone(timezone.utc), 100.0 + i) for i in range(3)], None, None)
    live = sources.LiveSources(None, None, lambda i: {"NIFTY": 256265}.get(i), engine=Engine())
    monkeypatch.setattr(sources, "service_client", lambda timeout: _Client(None))
    got = run(live.index_bars("NIFTY", OPEN + timedelta(minutes=3)))
    assert asked["token"] == 256265 and asked["since"].astimezone(IST).strftime("%H:%M") == "09:15"   # the session's own open (shared.session)
    assert [b["c"] for b in got] == [100.0, 101.0, 102.0]
    assert run(live.index_bars("SENSEX", OPEN)) is None                                                 # no token: no read


def test_live_sources_read_only_open_positions_with_the_verdict_word_of_each(monkeypatch):
    body = {"items": [{"id": "p1", "name": "NIFTY 25000 call", "status": "OPEN", "verdict": {"action": "HOLD"}},
                      {"id": "p2", "display_name": "Reliance", "verdict": {"action": "EXIT"}},
                      {"id": "p3", "name": "Old leg", "status": "CLOSED", "verdict": {"action": "EXIT"}}]}
    client = _Client(SimpleNamespace(status_code=200, json=lambda: body))
    monkeypatch.setattr(sources, "service_client", lambda timeout: client)
    live = sources.LiveSources(None, "http://trades:8002/", lambda i: None)
    assert run(live.positions()) == [{"id": "p1", "name": "NIFTY 25000 call", "action": "HOLD"}, {"id": "p2", "name": "Reliance", "action": "EXIT"}]
    assert client.asked == ["http://trades:8002/api/trades/personal/positions"]
    monkeypatch.setattr(sources, "service_client", lambda timeout: _Client(SimpleNamespace(status_code=503, json=lambda: {})))
    assert run(live.positions()) is None and run(sources.LiveSources(None, None, lambda i: None).positions()) is None


# --- the route ---------------------------------------------------------------------------------------------------------

def test_the_route_serves_the_view_and_refuses_a_bad_tier_or_time(feed, monkeypatch):
    feed.ingest(cross([98.0, 99.0, 100.5]), OPEN)
    monkeypatch.setattr("ideas.changes.router.clk.now", lambda tz=timezone.utc: OPEN + timedelta(minutes=5))
    app = FastAPI()
    app.include_router(build_router(feed))
    client = TestClient(app)
    ok = client.get("/api/ideas/changes")
    assert ok.status_code == 200 and ok.json()["pinned"][0]["headline"] == "NIFTY 50 broke above yesterday's high"
    assert client.get("/api/ideas/changes", params={"tier": "position"}).json()["status"] == "EMPTY"
    assert client.get("/api/ideas/changes", params={"tier": "nope"}).status_code == 422
    assert client.get("/api/ideas/changes", params={"since": "yesterday"}).status_code == 422
    assert client.get("/api/ideas/changes", params={"limit": 0}).status_code == 422


# --- the ideas service serves them -------------------------------------------------------------------------------------

def test_the_ideas_app_serves_both_reads_and_makes_their_tables_at_startup(tmp_path):
    from ideas.api import create_app
    from ideas.tests.test_runtime import make_settings
    app = create_app(make_settings(tmp_path / "o.sqlite3", insight=False))
    with TestClient(app) as client:
        feed_body = client.get("/api/ideas/changes").json()
        brief_body = client.get("/api/ideas/brief", params={"kind": "aftermarket"})
    assert feed_body["status"] == "EMPTY" and feed_body["information_only"] is True and feed_body["pinned"] == []
    assert brief_body.status_code == 200 and brief_body.json()["kind"] == "aftermarket"
    assert app.state.changes_worker is not None and app.state.brief_service is not None


# --- the pass grades what it said ---------------------------------------------------------------------------------------

def test_a_pass_grades_an_item_once_its_30_minutes_are_over_and_the_line_shows_the_record(feed):
    series = bars([98.0, 99.0, 100.5] + [100.5 + i * 0.1 for i in range(1, 35)])
    item_at = series[2]["t"]
    feed.ingest(D.level_break(NIFTY, "market", series[:3], HIGH, CFG), item_at)

    class Graded(FakeSources):
        def move_threshold(self, instrument_id, at, cfg):
            return 0.3

    early = run(make_worker(feed, Graded({"NIFTY": series[:20]}, []), series[19]["t"]).run_pass())
    assert early["graded"] == 0                                              # the 30 minutes are not over yet
    now = series[-1]["t"]
    assert run(make_worker(feed, Graded({"NIFTY": series}, []), now).run_pass())["graded"] == 1
    assert run(make_worker(feed, Graded({"NIFTY": series}, []), now).run_pass())["graded"] == 0   # once only
    [line] = [i for i in feed.view(now)["pinned"] if i["at"] == item_at.isoformat()]
    assert line["record"]["n"] == 1 and line["record"]["followed"] == 1 and line["record"]["label"].startswith("Followed 1 of 1")


def test_without_a_stored_profile_nothing_is_graded(feed):
    series = bars([98.0, 99.0, 100.5] + [101.0] * 34)
    feed.ingest(D.level_break(NIFTY, "market", series[:3], HIGH, CFG), series[2]["t"])
    assert run(make_worker(feed, FakeSources({"NIFTY": series}, []), series[-1]["t"]).run_pass())["graded"] == 0


def test_the_threshold_comes_from_the_nightly_profile_of_the_bucket_and_only_when_held():
    from ideas.changes import grading as G
    table = {"instruments": {"NIFTY 50": {"windows": {"20": {"9": {"move_pct": {"p50": 0.2, "p70": 0.31}}}}}}}
    at = datetime(2026, 11, 19, 10, 0, tzinfo=IST)          # 45 minutes after the open: bucket 9
    assert G.threshold(table, "NIFTY 50", at, CFG) == 0.31
    assert G.threshold(table, "NIFTY BANK", at, CFG) is None and G.threshold(None, "NIFTY 50", at, CFG) is None
    assert G.threshold(table, "NIFTY 50", at + timedelta(minutes=5), CFG) is None
