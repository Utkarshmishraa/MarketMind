"""T-3704 (owner 16 Nov 2026): a breakdown or breakout in ANY F&O stock reaches the owner on time (option_lane/shock.py,
found by the Next up scan of every F&O stock, decided by the lane like an evening-list row).

12 Nov 2026 PAGEIND fell from 36,335 to 33,640 in the 14:30-14:35 candle (to 32,915 by 14:37, then flat at its band)
with NIFTY +0.2 %, and the lane fired nothing: it watched only the evening list, the index roots and My strategies.
The 1-minute bars below follow PAGEIND's recorded 12 Nov tape (collector 1-minute bars, 14:30-14:34 as recorded; the
quiet morning is a SIMULATED drift). Fixed instants, mocked bars and quotes; every price is SIMULATED.

Fails on the code before T-3704: no option_lane.shock, no shock source in the lane, no NextUpScanner.shock_rows."""
from __future__ import annotations

import asyncio
import itertools
from datetime import date, timedelta

import pytest

import shared.session
from ideas.candles import Candle
from ideas.ideas import my_strategies, next_up
from ideas.ideas.index_targets import NIFTY
from ideas.ideas.option_lane import fire, record, runner, shock, watch
from ideas.ideas.option_lane.types import LaneDeps
from ideas.ideas.store import IdeaStore
from shared.contracts.bar import Bar
from shared.contracts.engine_bars import Bucket
from shared.contracts.ideas_params import load_params
from shared.contracts.option_contract import Contract
from ideas.tests.lane_baseline import baseline_only

DAY = date(2026, 11, 12)
OPENED = shared.session.session_open_at(DAY)
PREV = (37185.0, 36300.0, 36550.0)            # PAGEIND 11 Nov high, low, close (SIMULATED round values)
CRASH = 315                                   # the 14:30 minute
# PAGEIND 12 Nov 14:30-14:38 one-minute bars (open, high, low, close, volume): the recorded collector tape
RECORDED = [(36335, 36360, 35525, 35630, 2322), (35630, 35675, 34615, 34870, 4982), (34860, 34860, 34505, 34675, 3362),
            (34625, 34750, 34200, 34355, 4412), (34305, 34345, 33595, 33640, 7624), (33510, 33780, 33150, 33180, 11444),
            (33135, 33235, 32915, 33170, 12189), (33065, 33235, 32915, 32915, 9841), (32920, 33055, 32915, 32915, 5508)]
EXPIRY = date(2026, 11, 24)
CHAIN = [Contract(f"PAGEIND26NOV{k}PE", 5000 + k // 100, "PAGEIND", EXPIRY, float(k), "PE", 15, 0.05, "NFO")
         for k in range(32500, 37001, 500)]


def _cfg(**over) -> dict:
    return {**shock.settings(load_params()), **over}


def _minutes(count: int, *, flat_until: int | None = None, resume_at: int | None = None) -> list[tuple]:
    """(o, h, l, c, v) of PAGEIND's first ``count`` minutes: a quiet drift from 36,505 to about 36,350, the recorded
    crash from 14:30, then flat at 32,915 (the band) until ``flat_until`` and trading again from ``resume_at``."""
    out = []
    for i in range(count):
        if i < CRASH:
            p = 36505.0 - 0.5 * i
            out.append((p, p + 8, p - 8, p, 60 if i >= 5 else 600))
        elif i < CRASH + len(RECORDED):
            out.append(tuple(float(x) for x in RECORDED[i - CRASH]))
        elif resume_at is not None and i >= resume_at:
            out.append((32915.0, 33010.0, 32905.0, 32990.0, 3000))
        else:
            out.append((32915.0, 32915.0, 32915.0, 32915.0, 300))
    return out


def _bars(count: int, **kw) -> list[Bar]:
    return [Bar(OPENED + timedelta(minutes=i), *row) for i, row in enumerate(_minutes(count, **kw))]


def _candles(rows: list[tuple]) -> list[Bucket]:
    out = []
    for k in range(len(rows) // 5):
        part = rows[5 * k:5 * k + 5]
        out.append(Bucket(OPENED + timedelta(minutes=5 * k), part[0][0], max(r[1] for r in part),
                          min(r[2] for r in part), part[-1][3], sum(r[4] for r in part), ()))
    return out


def _detect(candles, nifty_move=0.18, **over):
    return shock.detect("PAGEIND", 11, candles, [], PREV[:2], None, nifty_move, OPENED, _cfg(**over))


def _closes(rows):
    """{candle close: shocks found on it} at every 5-minute close of ``rows``."""
    candles = _candles(rows)
    return {c.at + timedelta(minutes=5): _detect(candles[:k + 1]) for k, c in enumerate(candles)}


def _at(hh: int, mm: int, ss: int = 2):
    return OPENED.replace(hour=hh, minute=mm, second=ss)


# -- the trigger ---------------------------------------------------------------------------------------------------

def test_the_pageind_breakdown_fires_on_the_1435_close_and_nothing_before():
    found = _closes(_minutes(CRASH + 5))
    fired = {at: s for at, s in found.items() if s}
    assert list(fired) == [_at(14, 35, 0)]            # nothing at any earlier close of the day
    (pe,) = fired[_at(14, 35, 0)]
    assert (pe.side, pe.close, pe.level, pe.level_kind) == ("PE", 33640.0, 36300.0, "previous_day")
    assert pe.range_x >= 3 and pe.volume_x >= 3 and pe.close_pct <= 30 and pe.rs_pct >= 1.5
    assert pe.facts()["level_kind"] == "previous day" and "8." in f"{pe.rs_pct:.1f}"


def test_a_quiet_drift_through_the_previous_low_without_expansion_never_fires():
    rows = [(36400.0 - 3 * i, 36400.0 - 3 * i + 8, 36400.0 - 3 * i - 8, 36400.0 - 3 * i, 60 if i else 600)
            for i in range(300)]                     # walks 900 points down, through the 36,300 low, quietly
    assert not any(_closes(rows).values())
    surge = [(*r[:4], r[4] * (8 if 200 <= i < 205 else 1)) for i, r in enumerate(rows)]   # volume alone: no range
    assert not any(_closes(surge).values())


def test_the_rule_never_fires_with_nifty_falling_as_much_or_unknown():
    candles = _candles(_minutes(CRASH + 5))
    assert _detect(candles, nifty_move=-7.5) == []    # the whole market fell: not this stock's weakness
    assert _detect(candles, nifty_move=None) == []    # no NIFTY candle at that close: fails closed
    assert _detect(candles, start_after_minutes=400) == []


# -- the band hold, the retry and the caps --------------------------------------------------------------------------

def _win():
    return fire.window(DAY, {"pick_candle_minutes": 5, "min_minutes_left": 15})


def _shock(symbol="PAGEIND", token=11, side="PE", score=100.0, rs=8.0, close_at=None):
    return shock.Shock(symbol, token, side, 36300.0, "previous_day", close_at or _at(14, 35, 0), 33640.0, 36360.0,
                       33595.0, 50.0, 90.0, 1.6, rs, score)


def test_a_frozen_price_band_holds_the_row_and_it_is_judged_on_the_first_traded_minute():
    seen = {("PAGEIND", "PE"): [_shock()]}
    frozen = {11: _bars(CRASH + 26)}                  # flat at 32,915 from 14:39 to 14:40 and on
    found, held = shock.triggers(seen, frozen, {}, DAY, _at(14, 41), _win(), _cfg())
    assert found == [] and held == ["PAGEIND PE"]
    traded = {11: _bars(CRASH + 40, resume_at=CRASH + 36)}   # trades again in the 15:06 minute
    (t,) = shock.triggers(seen, traded, {}, DAY, _at(15, 8), _win(), _cfg())[0]
    assert t.bar_close_at == _at(15, 7, 0) and t.spot == 32990.0 and t.source == watch.SHOCK
    assert t.signal["shock"]["band_held_until"] == _at(15, 7, 0).isoformat()
    # not frozen at 14:35: the shock candle's own close is the trigger
    (first,) = shock.triggers(seen, {11: _bars(CRASH + 5)}, {}, DAY, _at(14, 35), _win(), _cfg())[0]
    assert first.bar_close_at == _at(14, 35, 0) and first.family == "FNO_BREAKDOWN" and first.invalidation == 36300.0


def test_one_trigger_per_stock_and_side_plus_one_retry_after_a_selection_refusal():
    first, later = _shock(), _shock(close_at=_at(14, 50, 0))
    seen = {("PAGEIND", "PE"): [first, later]}
    base = shock.trigger_id(DAY, "PAGEIND", "PE")
    retry = shock.trigger_id(DAY, "PAGEIND", "PE", 1)
    assert shock.triggers(seen, {}, {base: "ALERTED"}, DAY, _at(14, 51), _win(), _cfg())[0] == []
    (again,) = shock.triggers(seen, {}, {base: "open_cap"}, DAY, _at(14, 51), _win(), _cfg())[0]
    assert again.trigger_id == retry and again.bar_close_at == _at(14, 50, 0)
    assert shock.triggers(seen, {}, {base: "open_cap", retry: "spread"}, DAY, _at(14, 56), _win(), _cfg())[0] == []
    assert shock.triggers(seen, {}, {base: "oi"}, DAY, _at(14, 51), _win(), _cfg())[0] == []   # a final refusal


def test_the_caps_hold_per_close_per_session_and_when_the_whole_market_moves():
    seen = {(f"S{i}", "PE"): [_shock(f"S{i}", 100 + i, score=10.0 * i, rs=2.0 + i)] for i in range(6)}
    found, _ = shock.triggers(seen, {}, {}, DAY, _at(14, 36), _win(), _cfg())
    assert [t.root for t in found] == ["S5", "S4", "S3"]                 # max_per_close 3, best score first
    alerted = {shock.trigger_id(DAY, f"S{i}", "PE"): "ALERTED" for i in range(4)}
    seen.update({(f"T{i}", "PE"): [_shock(f"T{i}", 200 + i)] for i in range(4)})
    alerted.update({shock.trigger_id(DAY, f"T{i}", "PE"): "ALERTED" for i in range(4)})
    assert shock.triggers(seen, {}, alerted, DAY, _at(14, 36), _win(), _cfg())[0] == []   # 8 alerts: the session's cap
    market = {(f"M{i}", "PE"): [_shock(f"M{i}", 300 + i, score=1000.0 - i, rs=1.6 + i / 10)] for i in range(16)}
    kept, _ = shock.triggers(market, {}, {}, DAY, _at(14, 36), _win(), _cfg())
    assert [t.root for t in kept] == ["M13", "M14", "M15"]   # 16 > 15 names: the 3 largest relative moves stay


def test_the_config_block_is_checked_and_switched():
    cfg = _cfg()
    assert (cfg["min_range_x"], cfg["min_volume_x"], cfg["max_per_close"], cfg["max_per_session"]) == (3, 3, 3, 8)
    assert cfg["maturity"] == "experimental" and shock.label(cfg) == "EXPERIMENTAL"
    params = load_params()
    off = {**params, "option_lane": {**params["option_lane"], "shock": {**params["option_lane"]["shock"],
                                                                       "enabled": False}}}
    assert shock.settings(off) is None
    bad = {**params, "option_lane": {**params["option_lane"], "shock": {**params["option_lane"]["shock"],
                                                                       "min_range_x": 0}}}
    with pytest.raises(shock.ShockConfigError):
        shock.settings(bad)


# -- the scanner finds it -------------------------------------------------------------------------------------------

class _Store:
    def daily_bars_since(self, symbols, since):
        prev = shared.session.previous_session(DAY)
        ts = shared.session.session_open_at(prev)
        rows = {"PAGEIND": PREV, "NIFTY_50": (25900.0, 25700.0, 25800.0)}
        return {s: [Bar(ts, r[2], r[0], r[1], r[2], 1)] for s, r in rows.items() if s in symbols}


class _Service:
    def __init__(self):
        self.store, self.sessions = _Store(), None
        self.cache = type("C", (), {"bars": lambda self, *a: []})()
        self.option_lane = type("L", (), {"watchlist": lambda self, day: None})()

    async def catalogue(self):
        return {"PAGEIND": 11}, {"PAGEIND": CHAIN}

    async def members(self):
        return {}

    def params(self):
        return load_params()


def test_the_next_up_scan_of_every_fno_stock_keeps_the_shock_for_the_lane():
    now = {"at": OPENED}

    async def read(token, since):
        count = int((now["at"] - OPENED).total_seconds() // 60)
        rows = _minutes(count) if token == 11 else [(25800.0 + 0.1 * i,) * 4 + (0,) for i in range(count)]
        candles = [Candle(OPENED + timedelta(minutes=i), OPENED + timedelta(minutes=i + 1), *row, True, "1m")
                   for i, row in enumerate(rows) if OPENED + timedelta(minutes=i) >= since]
        return candles, OPENED, now["at"]
    scanner = next_up.NextUpScanner(_Service(), read=read)

    async def go():
        for minute in range(10, CRASH + 6, 5):
            now["at"] = OPENED + timedelta(minutes=minute)
            through = scanner.due(now["at"] + timedelta(seconds=3))
            await scanner.scan(through)
            if minute < CRASH + 5:
                assert scanner.shock_rows(DAY) == {}, minute   # nothing before the 14:35 close
    asyncio.run(go())
    (pe,) = scanner.shock_rows(DAY)[("PAGEIND", "PE")]
    assert pe.close_at == _at(14, 35, 0) and scanner.work["shocks"] == 1
    assert NIFTY.token in scanner.tapes and scanner.shock_rows(DAY + timedelta(days=1)) == {}


# -- the lane decides it like a list row ----------------------------------------------------------------------------

@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _quote(contract, now):
    return ({"tradingsymbol": contract["tradingsymbol"], "source": "KITE_WS_LIVE",
             "timestamp": (now - timedelta(seconds=1)).isoformat(),
             "leg": {"bidprice": 815.0, "askPrice": 820.0, "openInterest": 15000, "bidQty": 3000, "askQty": 3000,
                     "totalTradedVolume": 60000}}, None)


def _deps(store, at, seen, pending) -> LaneDeps:
    ticks = itertools.count()
    clock = at + timedelta(seconds=3)

    async def bars(token, interval, since):
        assert token == 11   # only the shocked stock is read (no NIFTY token here: the regime is unknown)
        return _bars(int((at - OPENED).total_seconds() // 60))

    async def quotes(contracts):
        return {c["tradingsymbol"]: _quote(c, clock) for c in contracts}

    async def signals(_at):
        return []
    return LaneDeps(params=_early_close(baseline_only(load_params())), tokens={"PAGEIND": 11}, contracts={"PAGEIND": CHAIN}, index_tokens={},
                    bars=bars, quote_reader=quotes, watchlist=lambda day: None, prev_levels=lambda day, roots: {},
                    signals=signals, clock=lambda: clock, monotonic=lambda: next(ticks) * 0.01,
                    recorder=record.StoreRecorder(store), pending=pending, mine=my_strategies.Settings(),
                    shock=lambda day: seen)


def _early_close(params: dict) -> dict:
    """The shock at 14:35 is judged on the four checks' old time limit (owner 9 Dec 2026: the shipped limit is 120 minutes)."""
    return {**params, "option_lane": {**params["option_lane"], "min_minutes_left": 15}}


def test_the_lane_alerts_the_shock_on_its_close_labelled_experimental_never_refused_for_the_regime(store):
    candles = _candles(_minutes(CRASH + 5))
    seen = {("PAGEIND", "PE"): _detect(candles)}
    pending: dict = {}
    (result,) = asyncio.run(runner.run_bar_close(_at(14, 35), _deps(store, _at(14, 35), seen, pending)))
    assert (result.source, result.side, result.family) == (watch.SHOCK, "PE", "FNO_BREAKDOWN")
    assert result.state == "ALERTED" and result.bar_close_at == _at(14, 35, 0) and result.delay_s == 5.0
    assert result.contract == "PAGEIND26NOV33500PE"      # its own rule: the strike nearest the price (ATM)
    with store.connect() as conn:
        title = conn.execute("SELECT title FROM notification_inbox WHERE category='OPTION_IDEA'").fetchone()[0]
    assert title.startswith("EXPERIMENTAL · PAGEIND 33500 PE")
    # the next close decides nothing again (one trigger per stock and side)
    assert asyncio.run(runner.run_bar_close(_at(14, 36), _deps(store, _at(14, 36), seen, pending))) == []


def test_switched_off_the_lane_is_exactly_as_before(store):
    candles = _candles(_minutes(CRASH + 5))
    deps = _deps(store, _at(14, 35), {("PAGEIND", "PE"): _detect(candles)}, {})
    deps.params = {**deps.params, "option_lane": {**deps.params["option_lane"],
                                                  "shock": {**deps.params["option_lane"]["shock"], "enabled": False}}}
    assert asyncio.run(runner.run_bar_close(_at(14, 35), deps)) == []


def test_a_shock_held_to_paper_for_no_edge_tells_the_owner_the_stock_plan_never_a_buy_call_and_follows_it(store):
    """Owner 11 Dec 2026 ("the underlying and its details like entry, stop and target"): with no studied edge the shock is
    recorded on paper and the owner gets one watch notice (sound and banner) with the stock's cash plan, then updates."""
    from ideas import alert_budget
    from ideas.alerts import facts
    from ideas.ideas import paper_only
    from ideas.ideas.option_lane import watch_follow
    seen = {("PAGEIND", "PE"): _detect(_candles(_minutes(CRASH + 5)))}
    deps = _deps(store, _at(14, 35), seen, {})
    deps.edge_gate = lambda family, grade: "no studied edge"
    (result,) = asyncio.run(runner.run_bar_close(_at(14, 35), deps))
    assert result.state == "PAPER" and result.idea_id
    (paper_row,) = store.inbox.items(category="OPTION_IDEA")
    assert facts.from_inbox(paper_row, None, _at(14, 35)) is None            # the paper option idea itself raises nothing
    (watch_row,) = store.inbox.items(category="STOCK_IDEA")
    pay = watch_row["payload"]
    plan = pay["detail"]["plan"]
    assert pay["event_type"] == paper_only.WATCH_EVENT and pay["idea_id"] == result.idea_id and pay["kind"] == "EQUITY"
    assert plan["side"] == "SELL" and plan["stop"] > plan["entry"] > plan["targets"][0] > plan["targets"][-1]
    assert 1.0 <= plan["risk_pct"] <= 2.0 and len(plan["targets"]) == 3
    assert watch_row["title"].startswith(paper_only.WATCH_LABEL) and "PAGEIND breaking down" in watch_row["title"]
    assert f"stop {plan['stop']:,.2f}" in watch_row["title"] and not pay.get("contract")
    fact = facts.from_inbox(watch_row, alert_budget.load_config(), _at(14, 35))
    assert fact is not None and fact.severity == alert_budget.ACTION and not fact.entry


def test_a_stock_whose_option_cannot_be_offered_still_gets_its_cash_plan(store):
    """Owner 12 Dec 2026: 11 Dec SWIGGY (premium 7.40), APARINDS (spread 16 %) and CUB (spread 2.8 %) all Worked and got no idea:
    a refusal for the option's spread, premium or open interest is about the instrument, so the stock's plan is told."""
    from ideas.ideas import paper_only
    seen = {("PAGEIND", "PE"): _detect(_candles(_minutes(CRASH + 5)))}
    deps = _deps(store, _at(14, 35), seen, {})

    async def wide(contracts):
        return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
                                      "timestamp": (_at(14, 35) + timedelta(seconds=2)).isoformat(),
                                      "leg": {"bidprice": 700.0, "askPrice": 900.0, "openInterest": 15000, "bidQty": 3000,
                                              "askQty": 3000, "totalTradedVolume": 60000}}, None) for c in contracts}
    deps.quote_reader = wide
    (result,) = asyncio.run(runner.run_bar_close(_at(14, 35), deps))
    assert result.state == "REFUSED" and result.check["failed_check"] == "spread"
    (row,) = store.inbox.items(category="STOCK_IDEA")
    plan = row["payload"]["detail"]["plan"]
    assert row["payload"]["event_type"] == paper_only.WATCH_EVENT and plan["side"] == "SELL"
    assert "The option was not offered" in row["message"] and row["title"].startswith(paper_only.WATCH_LABEL)


def test_the_watch_plan_follows_the_cash_price_target_one_then_the_stop_at_cost_never_twice():
    from ideas.ideas.option_lane import paper, watch_follow
    from datetime import datetime, timedelta
    from ideas.clock import IST
    from shared.contracts.bar import Bar
    plan = paper.watch_plan(200.0, 199.0, "CE", [1.0, 1.5, 2.33])
    assert plan == {"side": "BUY", "entry": 200.0, "stop": 198.0, "targets": [202.0, 203.0, 204.65], "risk_pct": 1.0}
    start = datetime(2026, 12, 11, 11, 0, tzinfo=IST)

    def bar(k, high, low, close=None):
        return Bar(start + timedelta(minutes=k), 200.0, high, low, close or (high + low) / 2, 10.0)
    bars = [bar(0, 200.5, 199.5), bar(1, 202.2, 200.2), bar(2, 201.0, 199.9), bar(3, 200.5, 199.9)]   # T1, then back to the entry
    close = start + timedelta(hours=4)
    got = watch_follow.walk(plan, bars, start, start + timedelta(minutes=10), close)
    assert [g[0] for g in got] == ["TARGET_1_HIT", "STOP_TRAILED", "STOP_HIT"] and got[2][1] == 200.0
    assert watch_follow.walk(plan, bars, start, start + timedelta(minutes=10), close) == got      # the same walk, the same rows
    assert [g[0] for g in watch_follow.walk(plan, bars[:2], start, start + timedelta(minutes=2), close)] == ["TARGET_1_HIT", "STOP_TRAILED"]
    assert [g[0] for g in watch_follow.walk(plan, [bar(0, 200.5, 197.9)], start, start + timedelta(minutes=5), close)] == ["STOP_HIT"]
    assert [g[0] for g in watch_follow.walk(plan, [bar(0, 200.5, 199.5)], start, start + timedelta(minutes=5), start + timedelta(minutes=1))] == ["TIME_EXIT"]
    assert watch_follow.walk(plan, bars, start, start, close) == []                                      # an unfinished minute counts for nothing


# -- the stocks in the Drishti news (owner 12 Dec 2026) --------------------------------------------------------------

def _news(pos, neg, neu=0):
    return {"names": {"PAGEIND": {"counts": {"positive": pos, "negative": neg, "neutral": neu},
                                  "newest_at": "2026-11-12T03:30:00+00:00"}}}


def _news_run(store, body, at=None):
    from ideas.ideas.option_lane import news_watch
    at = at or _at(14, 35)
    deps = _deps(store, at, {}, {})
    win = fire.window(DAY, deps.params["option_lane"] | {"pick_candle_minutes": 5, "min_minutes_left": 15}, deps.schedule)
    state = {"day": None, "at": None, "picks": {}, "noticed": set()}

    async def fetch(symbols, days):
        assert symbols == ["PAGEIND"] and days == 1
        return body
    first = asyncio.run(news_watch.run(deps, DAY, at, win, fetch=fetch, state=state))
    again = asyncio.run(news_watch.run(deps, DAY, at, win, fetch=fetch, state=state))
    return first, again, store.inbox.items(category="STOCK_IDEA")


def test_a_stock_with_two_net_negative_stories_gets_a_news_watch_notice_at_once_once(store):
    from ideas.ideas import paper_only
    first, again, rows = _news_run(store, _news(0, 2))
    assert (first, again) == (1, 0) and len(rows) == 1
    pay = rows[0]["payload"]; plan = pay["detail"]["plan"]
    assert pay["event_type"] == paper_only.WATCH_EVENT and plan["origin"] == "NEWS" and plan["trusted"] == "STRONG"
    assert plan["side"] == "SELL" and plan["stop"] > plan["entry"] > plan["targets"][0]
    assert "in the news (negative)" in rows[0]["title"] and "2 stories in the news, 0 positive, 2 negative" in rows[0]["message"]
    assert rows[0]["title"].startswith(paper_only.WATCH_LABEL)


def test_one_story_waits_for_the_price_to_agree_and_a_split_or_stale_read_gives_nothing(store):
    assert _news_run(store, _news(1, 0))[0] == 0                       # one positive story, the price fell: no notice
    assert _news_run(store, _news(0, 1))[0] == 1                       # one negative story and the price fell: confirmed
    assert _news_run(store, _news(2, 2))[0] == 0                       # net nothing
    stale = _news(0, 3); stale["names"]["PAGEIND"]["newest_at"] = "2026-11-11T09:00:00+00:00"   # before the previous close
    assert _news_run(store, stale)[0] == 0


def test_a_stock_on_the_evening_list_whose_news_agrees_is_noticed_on_one_story_and_a_shock_says_what_the_news_says(store):
    from ideas.ideas.option_lane import news_watch
    at = _at(14, 35)
    deps = _deps(store, at, {}, {})
    listing = {"target_session": DAY.isoformat(), "picks": [{"symbol": "PAGEIND", "types": [
        {"kind": "OPTION", "family": "FNO_BREAKDOWN", "level": 36000.0, "direction": "down", "evidence": {"label": "Small edge"}}]}]}
    deps.watchlist = lambda day: listing
    win = fire.window(DAY, deps.params["option_lane"] | {"pick_candle_minutes": 5, "min_minutes_left": 15}, deps.schedule)
    state = {"day": None, "at": None, "picks": {}, "noticed": set()}

    async def fetch(symbols, days):
        return _news(0, 1)
    assert asyncio.run(news_watch.run(deps, DAY, at, win, fetch=fetch, state=state)) == 1
    pick = state["picks"]["PAGEIND"]
    assert pick["listed"] and pick["listed"]["level"] == 36000.0
    row = store.inbox.items(category="STOCK_IDEA")[0]
    assert "Also on tonight's list" in row["message"] and row["payload"]["detail"]["plan"]["trusted"] in ("LIST+NEWS", "CONFIRMED")
    assert news_watch.news_line("PAGEIND", "PE", state) == "News agrees: 1 story in the news, 0 positive, 1 negative."
    assert news_watch.news_line("PAGEIND", "CE", state).startswith("News is against it")
    assert news_watch.news_line("NOSUCH", "CE", state) is None


def test_the_news_watch_notice_is_followed_like_a_shock_notice(store):
    from ideas.ideas.option_lane import watch_follow
    _news_run(store, _news(0, 2))
    deps = _deps(store, _at(14, 40), {}, {})
    asyncio.run(watch_follow.run(deps, DAY, _at(14, 40)))
    kinds = {r["payload"]["event_type"] for r in store.inbox.items(category="STOCK_IDEA")}
    assert "STOCK_WATCH" in kinds
