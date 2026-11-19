"""Owner 16 Nov 2026: the breakout/breakdown watch covers the INDICES (option_lane/expansion.py, row source
``index_expansion``, EXPERIMENTAL), both sides, each index on its own trend, never NIFTY's regime.

16 Nov 2026 (local-data/live-checks/2026-11-16-index-signal-timing.md): 26 index moves of 0.4 % or more, 6 caught; NIFTY
fell 09:55-10:45 and rose 10:45-12:10 with no index alert. The 5-minute candles below are NIFTY's recorded 16 Nov
candles 09:15-12:15 (the live lane's own bar cache); the earlier sessions are SIMULATED flat candles whose ranges are
NIFTY's measured median 5-minute range for each 15-minute slot of 9-13 Nov (the same cache). Fixed instants, mocked
bars and quotes; every option price is SIMULATED.

Fails on the code before: no option_lane.index_expansion, no expansion module, no index_expansion source in the lane."""
from __future__ import annotations

import asyncio
import itertools
from datetime import date, timedelta

import pytest

import shared.session
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import expansion, expansion_read, fire, qualify, record, runner, watch
from ideas.ideas.option_lane.types import LaneDeps
from ideas.ideas.store import IdeaStore
from ideas.tests.lane_baseline import baseline_only
from shared.contracts.bar import Bar
from shared.contracts.ideas_params import load_params
from shared.contracts.option_contract import Contract

DAY = date(2026, 11, 16)
OPENED = shared.session.session_open_at(DAY)
# NIFTY 16 Nov 2026 5-minute candles from 09:15 (open, high, low, close): the live lane's bar cache
NIFTY_16NOV = [
    (25206.15, 25309.15, 25197.5, 25250.35), (25250.8, 25268.1, 25238.1, 25244.15), (25243.15, 25256.95, 25208.7, 25231.85),
    (25232.25, 25271.95, 25231.9, 25263.55), (25264.8, 25291.05, 25257.45, 25290.55), (25291.3, 25301.15, 25282.4, 25298.45),
    (25297.9, 25320.0, 25297.45, 25314.6), (25315.35, 25333.2, 25314.15, 25326.75), (25328.0, 25337.6, 25320.6, 25320.75),
    (25321.0, 25328.15, 25289.2, 25299.55), (25300.3, 25317.5, 25283.6, 25288.95), (25289.35, 25303.2, 25275.75, 25302.0),
    (25302.45, 25309.4, 25290.8, 25297.55), (25297.7, 25305.05, 25266.95, 25271.8), (25270.65, 25287.15, 25257.9, 25262.65),
    (25263.35, 25263.45, 25214.25, 25216.55), (25216.35, 25232.05, 25212.3, 25230.55), (25230.15, 25233.0, 25212.9, 25227.2),
    (25227.65, 25229.5, 25192.15, 25218.85), (25218.55, 25219.5, 25200.15, 25206.85), (25207.2, 25229.0, 25198.25, 25227.25),
    (25227.25, 25245.1, 25220.15, 25242.05), (25242.9, 25249.25, 25226.3, 25228.05), (25227.55, 25235.9, 25218.1, 25225.35),
    (25225.2, 25235.45, 25218.6, 25225.3), (25225.3, 25228.85, 25211.7, 25224.75), (25225.1, 25225.5, 25207.5, 25220.7),
    (25220.8, 25243.45, 25215.75, 25240.8), (25241.4, 25247.05, 25220.0, 25230.9), (25231.1, 25234.4, 25217.75, 25222.0),
    (25221.95, 25225.5, 25206.95, 25215.8), (25214.75, 25237.0, 25213.45, 25235.4), (25236.95, 25257.7, 25230.7, 25255.7),
    (25256.3, 25261.05, 25242.25, 25252.6), (25252.4, 25275.5, 25249.0, 25275.5), (25276.45, 25301.45, 25276.45, 25279.5)]
# NIFTY's median 5-minute range per 15-minute slot after the open, 9-13 Nov 2026 (the same cache)
SLOT_RANGE = [78.1, 30.7, 25.3, 23.7, 28.2, 20.8, 18.1, 20.4, 20.2, 17.2, 17.2, 24.5, 26.2, 19.2, 24.0, 17.4, 20.3, 23.2,
              25.6, 21.0, 17.6, 20.6, 19.5, 20.2, 32.5]
NIFTY_T, BANK_T = 256265, 260105
EXPIRY = date(2026, 11, 24)


def _at(hh: int, mm: int, ss: int = 0):
    return OPENED.replace(hour=hh, minute=mm, second=ss)


def _cfg(**over) -> dict:
    return {**expansion.settings(load_params()), **over}


def _win():
    return fire.window(DAY, {"pick_candle_minutes": 5, "min_minutes_left": 15})


def _minutes(candles: list[tuple]) -> list[Bar]:
    """Five 1-minute bars per 5-minute candle that resample back to exactly (open, high, low, close)."""
    out = []
    for k, (o, h, low, c) in enumerate(candles):
        ts = OPENED + timedelta(minutes=5 * k)
        out += [Bar(ts, o, h, low, o, 100), *(Bar(ts + timedelta(minutes=i), o, o, o, o, 100) for i in (1, 2, 3)),
                Bar(ts + timedelta(minutes=4), o, max(o, c), min(o, c), c, 100)]
    return out


def _earlier_five(level: float = 25000.0, scale: float = 1.0) -> list[Bar]:
    """Five earlier sessions of flat 5-minute candles whose range is SLOT_RANGE of their 15-minute slot."""
    out, d = [], DAY
    for _ in range(5):
        d = shared.session.previous_session(d)
        start = shared.session.fetch_start(d)
        for k in range(75):
            r = SLOT_RANGE[k // 3] * scale
            out.append(Bar(start + timedelta(minutes=5 * k), level, level + r / 2, level - r / 2, level, 100))
    return sorted(out, key=lambda b: b.ts)


def _earlier_fifteen(step: float = 0.0, level: float = 25240.0) -> list[Bar]:
    """Ten earlier sessions of 15-minute candles: flat (no strong trend), or rising ``step`` a candle."""
    out, d, k = [], DAY, 0
    days = []
    for _ in range(10):
        d = shared.session.previous_session(d)
        days.append(d)
    for d in reversed(days):
        start = shared.session.fetch_start(d)
        for i in range(25):
            p = level + step * k
            wiggle = 6.0 if i % 2 else -6.0
            out.append(Bar(start + timedelta(minutes=15 * i), p, p + 10 + max(step, 0), p - 10, p + wiggle + step, 100))
            k += 1
    return out


def _closed_by(bars: list[Bar], at, minutes: int = 1) -> list[Bar]:
    return [b for b in bars if b.ts + timedelta(minutes=minutes) <= at]


def _found(candles: list[tuple], at, five=None, fifteen=None, **over):
    cfg = _cfg(**over)
    today = _closed_by(_minutes(candles), at)
    closed = fire.closed_candles(today, 5, OPENED, at, [])
    base = expansion.baseline(_earlier_five() if five is None else five, DAY, cfg)
    series = my_strategies.series_of(_earlier_fifteen() if fifteen is None else fifteen, today, DAY)
    trend_at = expansion_read._trend_reader("NIFTY", series, cfg)
    return expansion.hits("NIFTY", NIFTY_T, closed, base, trend_at, OPENED, cfg), closed, cfg


def _first(found, side):
    return next((h for h in found if h.side == side), None)


# -- the trigger ---------------------------------------------------------------------------------------------------

def test_the_16_nov_nifty_fall_fires_a_put_within_two_closes_of_the_break():
    found, _, _ = _found(NIFTY_16NOV, _at(10, 45))
    pe = _first(found, "PE")
    # the fall's first close under the recent swing low is the 10:25 close (25271.80 < 25288.95); the 10:30 candle
    # (range 49 = 2.4x the 10:30 slot's normal 20.8) is the expansion: the put fires on the 10:35 close
    assert pe is not None and pe.close_at == _at(10, 35) and pe.level_kind == "swing"
    assert pe.range_x >= 1.5 and pe.close_pct <= 40 and pe.level == 25262.65
    assert [h for h in found if h.side == "PE" and h.close_at < _at(10, 35)] == []


def test_the_16_nov_nifty_rise_fires_a_call():
    found, _, _ = _found(NIFTY_16NOV, _at(12, 15))
    ce = [h for h in found if h.side == "CE" and _at(10, 45) < h.close_at <= _at(12, 10)]
    assert ce and ce[0].close_at == _at(12, 0) and ce[0].level_kind == "swing"   # the 11:55 candle: 1.6x, top of range
    assert "breakout through the recent swing high" in ce[0].words()


def test_a_quiet_drift_never_fires():
    drift = [(25300.0 - 4 * k, 25300.0 - 4 * k + 6, 25300.0 - 4 * k - 6, 25300.0 - 4 * k - 4) for k in range(60)]
    found, _, _ = _found(drift, _at(14, 15))   # 240 points down through every low, each candle about half its normal
    assert found == []
    assert _found(NIFTY_16NOV, _at(12, 15), five=[])[0] == []   # no earlier sessions: no baseline, no trigger


def test_against_its_own_strong_uptrend_only_a_reversal_candle_fires():
    rising = _earlier_fifteen(step=8.0, level=25200.0 - 8.0 * 250)   # ten sessions up into today's open
    trend = expansion_read._trend_reader("NIFTY", my_strategies.series_of(rising, [], DAY), _cfg())(OPENED)
    assert trend["state"] == expansion.STRONG_UP
    # (ADX not falling is part of "strong" by default; this mocked history's ADX eases today, so that part is off here)
    found, _, _ = _found(NIFTY_16NOV, _at(10, 45), fifteen=rising, reversal_classes=[], trend_needs_rising_adx=False)
    assert _first(found, "PE") is None                          # a put against its own strong uptrend: none
    found, _, _ = _found(NIFTY_16NOV, _at(10, 45), fifteen=rising, reversal_classes=[])
    assert _first(found, "PE").trend["adx"] < _first(found, "PE").trend["adx_before"]   # a fading trend: not strong
    engulf = NIFTY_16NOV[:15] + [(25270.0, 25272.0, 25214.25, 25216.55)]   # 10:30 candle engulfs the 10:25 one
    engulf[14] = (25255.0, 25287.15, 25250.0, 25265.0)
    found, _, _ = _found(engulf, _at(10, 35), fifteen=rising, trend_needs_rising_adx=False)
    pe = _first(found, "PE")
    assert pe is not None and pe.reversal == "engulfing" and pe.trend["state"] == expansion.STRONG_UP


# -- legs, re-arms, the cap ----------------------------------------------------------------------------------------

def _hit(close_at, side="PE", level=25260.0):
    return expansion.Hit("NIFTY", NIFTY_T, side, level, "swing", close_at, level - 20, level + 10, level - 30, 2.0, 20.0,
                         10.0, {"state": expansion.NO_STRONG}, None)


def _bucket(close_at, c):
    from shared.contracts.engine_bars import Bucket
    return Bucket(close_at - timedelta(minutes=5), c, c + 5, c - 5, c, 0, ())


def test_one_alert_per_leg_a_new_leg_after_a_return_inside_and_the_cap():
    times = [_at(10, 35), _at(10, 40), _at(11, 0), _at(11, 30)]
    found = [_hit(times[0]), _hit(times[1]), _hit(times[3])]
    # back inside the first leg's level (25260) at 11:00, a new break at 11:30
    candles = [_bucket(times[0], 25240.0), _bucket(times[1], 25235.0), _bucket(times[2], 25275.0),
               _bucket(times[3], 25240.0)]
    cfg = _cfg(rearm_minutes=20)
    legs = expansion.legs(found, candles, "PE", cfg)
    assert [[h.close_at for h in leg] for leg in legs] == [[times[0], times[1]], [times[3]]]
    tid = [expansion.trigger_id(DAY, "NIFTY", "PE", t) for t in times]
    first = expansion.triggers(found, candles, {}, DAY, _at(11, 31), _win(), cfg)
    assert [t.bar_close_at for t in first] == [times[0], times[3]] and first[0].source == watch.INDEX_EXPANSION
    # alerted on the first leg: the 10:40 candle of the same leg never alerts again; the new leg does
    done = {tid[0]: "ALERTED"}
    assert [t.bar_close_at for t in expansion.triggers(found, candles, done, DAY, _at(11, 31), _win(), cfg)] == [times[3]]
    # the side's session cap (1 here): nothing after one alert
    assert expansion.triggers(found, candles, done, DAY, _at(11, 31), _win(), {**cfg, "max_per_side_session": 1}) == []
    # our own failed read on the leg's first candle: retried on its next candle (retries 1), then the leg ends
    retry = expansion.triggers(found, candles, {tid[0]: "price"}, DAY, _at(10, 41), _win(), cfg)
    assert [t.bar_close_at for t in retry] == [times[1]]
    assert expansion.triggers(found, candles, {tid[0]: "price", tid[1]: "price"}, DAY, _at(10, 41), _win(), cfg) == []
    # a quality refusal ends the leg; an alert never sent (held, never confirmed) does not count against the cap
    assert expansion.triggers(found, candles, {tid[0]: "spread"}, DAY, _at(10, 41), _win(), cfg) == []
    assert len(expansion.triggers(found, candles, {tid[0]: "NOT_SENT"}, DAY, _at(10, 41), _win(),
                                  {**cfg, "max_per_side_session": 1})) == 1
    # without the return inside, the 11:30 break stays in the first leg
    flat = candles[:2] + [_bucket(times[2], 25240.0), candles[3]]
    assert len(expansion.legs(found, flat, "PE", cfg)) == 1


def test_an_index_without_a_recorded_option_chain_is_skipped_with_a_reason():
    deps = type("D", (), {})()
    deps.index_tokens = {"NIFTY": NIFTY_T, "BANKNIFTY": BANK_T, "SENSEX50": 286729}
    deps.contracts = {"BANKNIFTY": _chain(), "SENSEX50": []}
    judged, skipped = expansion_read.roots(deps, DAY, ("NIFTY", "BANKNIFTY", "SENSEX", "SENSEX50"))
    assert judged == {"BANKNIFTY": BANK_T}
    assert skipped["NIFTYFPI"] == "no recorded option chain (not in option_lane.index_roots)"
    assert skipped["SENSEX"] == "no index spot token in the catalogue"
    assert skipped["NIFTY"] == skipped["SENSEX50"] == "no listed option contract for today"
    assert len(judged) + len(skipped) == 9   # every index root of shared/contracts/kite_names


def test_the_config_block_is_checked_and_switched():
    cfg = _cfg()
    assert cfg["maturity"] == "experimental" and expansion.label(cfg) == "EXPERIMENTAL"
    assert cfg["contract"] == {"expiry": "nearest", "strike": "atm", "steps": 0}
    params = load_params()
    block = params["option_lane"]["index_expansion"]
    for bad in ({"min_range_x": 0}, {"contract": {"expiry": "next", "strike": "atm", "steps": 0}},
                {"contract": {"expiry": "nearest", "strike": "otm", "steps": 1}}, {"reversal_classes": ["hammer"]}):
        with pytest.raises(expansion.ExpansionConfigError):
            expansion.settings({"option_lane": {"index_expansion": {**block, **bad}}})
    itm = expansion.settings({"option_lane": {"index_expansion": {**block, "contract": {
        "expiry": "nearest", "strike": "itm", "steps": 1}}}})
    assert itm["contract"]["strike"] == "itm"
    assert expansion.settings({"option_lane": {"index_expansion": {**block, "enabled": False}}}) is None


# -- the lane decides it: NIFTY's uptrend does not block a BANKNIFTY put --------------------------------------------

def _chain():
    return [Contract(f"BANKNIFTY26NOV{k}{t}", 9000 + k // 50 + (1 if t == "PE" else 0), "BANKNIFTY", EXPIRY, float(k), t,
                     30, 0.05, "NFO") for k in range(24900, 25601, 50) for t in ("CE", "PE")]


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _nifty_rising_five(at) -> list[Bar]:
    """300 closed NIFTY 5-minute candles rising steadily into ``at``: the regime classifier's uptrend."""
    out, d, k = [], DAY, 0
    days = [DAY]
    for _ in range(5):
        d = shared.session.previous_session(d)
        days.append(d)
    for d in reversed(days):
        start = shared.session.fetch_start(d)
        for i in range(75):
            p = 24000.0 + 3.0 * k
            out.append(Bar(start + timedelta(minutes=5 * i), p, p + 4, p - 2, p + 3, 1000))
            k += 1
    return [b for b in out if b.ts + timedelta(minutes=5) <= at]


def _deps(store, at, pending, mode: str = "alert") -> LaneDeps:
    ticks = itertools.count()
    clock = at + timedelta(seconds=3)
    bank_minutes = _minutes(NIFTY_16NOV)

    async def bars(token, interval, since):
        if token == NIFTY_T:
            if interval == "5m":
                return [b for b in _nifty_rising_five(at) if b.ts >= since]
            return _closed_by([b for b in _nifty_rising_five(at) if b.session == DAY], at, 5) if interval == "1m" else []
        assert token == BANK_T
        if interval == "1m":
            return [b for b in _closed_by(bank_minutes, at) if b.ts >= since]
        if interval == "5m":
            return [b for b in _earlier_five() if b.ts >= since]
        return [b for b in _earlier_fifteen() if b.ts >= since]

    async def quotes(contracts):
        return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
                                      "timestamp": (clock - timedelta(seconds=1)).isoformat(),
                                      "leg": {"bidprice": 199.0, "askPrice": 200.0, "openInterest": 300000,
                                              "bidQty": 3000, "askQty": 3000, "totalTradedVolume": 600000}}, None)
                for c in contracts}

    async def signals(_at):
        return []
    params = baseline_only(load_params())   # the scenarios off; this source on (baseline_only switches it off too)
    params["option_lane"]["index_expansion"]["enabled"] = True
    params["option_lane"]["index_expansion"]["mode"] = mode   # 17 Nov 2026: the config says paper; alert = flipped
    return LaneDeps(params=params, tokens={}, contracts={"BANKNIFTY": _chain()},
                    index_tokens={"NIFTY": NIFTY_T, "BANKNIFTY": BANK_T}, bars=bars, quote_reader=quotes,
                    watchlist=lambda day: None, prev_levels=lambda day, roots: {}, signals=signals,
                    clock=lambda: clock, monotonic=lambda: next(ticks) * 0.01, recorder=record.StoreRecorder(store),
                    pending=pending, mine=my_strategies.Settings())


def test_nifty_in_an_uptrend_does_not_block_a_banknifty_put_and_it_is_labelled_experimental(store):
    at = _at(10, 35, 2)
    assert qualify.regime_of(_nifty_rising_five(at), _at(10, 35), 260)[0] == "uptrend"
    pending: dict = {}
    results = asyncio.run(runner.run_bar_close(at, _deps(store, at, pending)))
    (result,) = [r for r in results if r.source == watch.INDEX_EXPANSION]
    assert (result.symbol, result.side, result.family) == ("BANKNIFTY", "PE", "INDEX_BREAKDOWN")
    assert result.state == "ALERTED" and result.bar_close_at == _at(10, 35)
    assert result.contract == "BANKNIFTY26NOV25200PE"     # at the money (25216.55), the lane's nearest eligible expiry
    with store.connect() as conn:
        title = conn.execute("SELECT title FROM notification_inbox WHERE category='OPTION_IDEA'").fetchone()[0]
    assert title.startswith("EXPERIMENTAL · BANKNIFTY 25200 PE")
    # one alert per leg: the next close decides nothing again
    assert [r for r in asyncio.run(runner.run_bar_close(_at(10, 36, 2), _deps(store, _at(10, 36, 2), pending)))
            if r.source == watch.INDEX_EXPANSION] == []


def test_switched_off_the_lane_is_exactly_as_before(store):
    at = _at(10, 35, 2)
    deps = _deps(store, at, {})
    deps.params = {**deps.params, "option_lane": {**deps.params["option_lane"], "index_expansion": {
        **deps.params["option_lane"]["index_expansion"], "enabled": False}}}
    assert asyncio.run(runner.run_bar_close(at, deps)) == []


# -- T-4246: an index whose bars were never readable is said once a session, not warned every close -------------------

NXT_T = 270857


def _unreadable_deps(store, at, fail: set) -> LaneDeps:
    """BANKNIFTY and NIFTYNXT50 both judged; the bars of every token in ``fail`` cannot be read."""
    deps = _deps(store, at, {})
    inner = deps.bars

    async def bars(token, interval, since):
        if token in fail:
            raise RuntimeError("bars not read")
        return [] if token == NXT_T else await inner(token, interval, since)
    chain = [Contract(f"NIFTYNXT5026NOV{k}CE", 8000 + k // 100, "NIFTYNXT50", EXPIRY, float(k), "CE", 25, 0.05, "NFO")
             for k in range(70000, 71000, 100)]
    deps.contracts = {**deps.contracts, "NIFTYNXT50": chain}
    deps.index_tokens = {**deps.index_tokens, "NIFTYNXT50": NXT_T}
    deps.bars = bars
    return deps


def _pass(deps, at, caplog):
    roots = ("NIFTY", "BANKNIFTY", "NIFTYNXT50")
    caplog.clear()
    asyncio.run(expansion_read._triggers(deps, _cfg(), roots, DAY, at, _win(), {}))
    return ([r for r in caplog.records if "bars_unreadable" in r.getMessage()],
            [r for r in caplog.records if "skipped" in r.getMessage() and "NIFTYNXT50" in r.getMessage()])


def test_an_index_that_never_had_readable_bars_is_said_once_a_session_not_warned_every_close(store, caplog):
    expansion_read._READ_OK.clear()
    expansion_read._UNREAD_SAID.clear()
    caplog.set_level("INFO")
    warned = said = 0
    for minute in (35, 40, 45, 50):    # four 5-minute closes: the old code warned on every one
        at = _at(10, minute, 2)
        w, s = _pass(_unreadable_deps(store, at, {NXT_T}), at, caplog)
        warned += len(w)
        said += len(s)
    assert warned == 0 and said == 1


def test_an_index_whose_bars_were_read_and_then_lost_still_warns(store, caplog):
    expansion_read._READ_OK.clear()
    expansion_read._UNREAD_SAID.clear()
    caplog.set_level("INFO")
    at = _at(10, 35, 2)
    w, _ = _pass(_unreadable_deps(store, at, set()), at, caplog)     # every index reads fine
    assert w == []
    at = _at(10, 40, 2)
    w, _ = _pass(_unreadable_deps(store, at, {BANK_T}), at, caplog)  # BANKNIFTY worked, now its read fails: a real fault
    assert len(w) == 1 and "BANKNIFTY" in w[0].getMessage()
