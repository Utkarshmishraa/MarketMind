"""T-643: V1/V2/V3 on hand-built closed candles, near-misses, no look-ahead, cooldown/cap, and outcome tracking."""
from datetime import timedelta

from signal_engine.indicators import IndicatorSeries
from signal_engine.tests.ur_fixtures import DAY, bar15, history15, minutes, ruleset, t
from signal_engine.user_rules.evaluator import SymbolRules
from signal_engine.user_rules.outcomes import CLOSED, NO_ENTRY, OPEN, Trade

V1, V2, V3 = "v1_big_green_rising_ema44_15m", "v2_v1_above_opening_range_high", "v3_v1_wide_exits"


def seeded(hist, rs=None):
    sr = SymbolRules("NIFTY 50", (rs or ruleset()).rules)
    sr.seed({"15m": hist})
    return sr


def prev_atr(hist):
    s = IndicatorSeries("15m", (44,), 14, 14, 20, 3, keep=500)
    s.seed(hist)
    return s.snapshots(1)[-1].atr14


def fired(evs):
    return {e.rule_id for e in evs if e.fired}


def day_open_bars(hist):
    """Today's 09:15 / 09:30 small candles continuing the trend (no trigger), and the 1m bars of the opening range."""
    px = hist[-1].c
    b1 = bar15(DAY, 9, 15, px, px + 0.15, px - 0.1, px + 0.05)
    b2 = bar15(DAY, 9, 30, px + 0.05, px + 0.2, px - 0.05, px + 0.1)
    or_1m = minutes(DAY, t(DAY, 9, 15), [px + 0.01 * i for i in range(15)])
    return [b1, b2], or_1m


def test_v1_v2_v3_fire_on_a_big_green_candle_above_a_rising_ema():
    hist = history15(slope=0.05)
    sr = seeded(hist)
    opens, or_1m = day_open_bars(hist)
    for b in opens:
        assert not fired(sr.on_bar(b, or_1m))
    atr = sr.series[("15m", 14)].snapshots(1)[-1].atr14
    o = opens[-1].c
    big = bar15(DAY, 9, 45, o, o + 2.0 * atr + 0.01, o - 0.01, o + 2.0 * atr)        # body 2 ATR, close at the top
    evs = sr.on_bar(big, or_1m)
    assert fired(evs) == {V1, V2, V3}
    ev = next(e for e in evs if e.rule_id == V1)
    assert ev.bar_close == t(DAY, 10, 0) and ev.values["body_atr"] >= 1.5 and ev.values["ema44_slope_3"] > 0
    assert ev.values["close"] > ev.values["ema44"]
    assert next(e for e in evs if e.rule_id == V2).values["orh"] == max(b.h for b in or_1m)


def test_near_misses_do_not_fire():
    hist = history15(slope=0.05)
    opens, or_1m = day_open_bars(hist)

    def run(make):
        sr = seeded(hist)
        for b in opens:
            sr.on_bar(b, or_1m)
        atr = sr.series[("15m", 14)].snapshots(1)[-1].atr14
        return sr.on_bar(make(opens[-1].c, atr), or_1m)

    # body 1.45 x ATR (minimum 1.5)
    assert not fired(run(lambda o, a: bar15(DAY, 9, 45, o, o + 1.45 * a, o, o + 1.45 * a)))
    # close at 70 % of the range (minimum: top 25 %, i.e. 75 %)
    assert not fired(run(lambda o, a: bar15(DAY, 9, 45, o, o + 2 * a / 0.7, o - 0.0, o + 2 * a)))
    # a red candle
    assert not fired(run(lambda o, a: bar15(DAY, 9, 45, o + 2 * a, o + 2 * a, o, o)))
    # V2 only: close below the opening-range high
    sr = seeded(hist)
    for b in opens:
        sr.on_bar(b, or_1m)
    atr = sr.series[("15m", 14)].snapshots(1)[-1].atr14
    high_or = minutes(DAY, t(DAY, 9, 15), [opens[-1].c + 5.0] * 15)
    o = opens[-1].c
    assert fired(sr.on_bar(bar15(DAY, 9, 45, o, o + 2 * atr, o, o + 2 * atr), high_or)) == {V1, V3}


def test_falling_ema_and_warmup_do_not_fire():
    hist = history15(slope=-0.2, start=200.0)              # EMA44 well above price and falling
    sr = seeded(hist)
    o = hist[-1].c
    big = bar15(DAY, 9, 45, o, o + 8.0, o - 0.01, o + 7.9)  # closes above the EMA, body >> ATR
    ev = {e.rule_id: e for e in sr.on_bar(big, [])}
    assert ev[V1].values["close"] > ev[V1].values["ema44"] and ev[V1].values["ema44_slope_3"] < 0
    assert not fired(ev.values())
    short = seeded(history15()[:100])                       # 100 < 132 candles: not warm
    e = short.on_bar(bar15(DAY, 9, 45, 105, 108, 104.99, 107.9), [])
    assert not fired(e) and all(x.reason.startswith("WARMUP") for x in e)


def test_outside_active_hours_never_fires():
    hist = history15(slope=0.05)
    sr = seeded(hist)
    o = hist[-1].c
    e = sr.on_bar(bar15(DAY, 9, 15, o, o + 3, o - 0.01, o + 2.99), [])   # closes 09:30 = INDEX.open+15m: allowed
    assert fired(e) == {V1, V3}                                          # V2: the opening range is this very candle
    sr2 = seeded(hist[:-1] + [hist[-1]])
    late = bar15(DAY, 14, 45, o, o + 3, o - 0.01, o + 2.99)              # closes 15:00, after 14:45
    e2 = sr2.on_bar(late, [])
    assert not fired(e2) and all("outside active hours" in x.reason for x in e2 if x.all_true)


def _series_day(hist, n=12, body_k=2.5, mutate_after=None, seed=0):
    """n consecutive big green candles from 09:45 (each body = body_k x the ATR at that point)."""
    import random
    rnd = random.Random(seed)
    sr = seeded(hist)
    opens, or_1m = day_open_bars(hist)
    for b in opens:
        sr.on_bar(b, or_1m)
    out, o = [], opens[-1].c
    for k in range(n):
        ts = t(DAY, 9, 45) + timedelta(minutes=15 * k)
        atr = sr.series[("15m", 14)].snapshots(1)[-1].atr14
        body = body_k * atr
        if mutate_after is not None and ts >= mutate_after:
            body = rnd.uniform(-3, 3) * atr
        b = bar15(DAY, ts.hour, ts.minute, o, max(o, o + body) + 0.001, min(o, o + body) - 0.001, o + body)
        out.extend(e for e in sr.on_bar(b, or_1m))
        o = b.c
    return out, sr


def test_cooldown_and_daily_cap():
    hist = history15(slope=0.05)
    evs, sr = _series_day(hist, n=12)
    v1 = [e for e in evs if e.rule_id == V1]
    assert all(e.all_true for e in v1)                                   # every candle qualifies ...
    times = [e.bar_close.strftime("%H:%M") for e in v1 if e.fired]
    assert times == ["10:00", "11:00", "12:00"]                          # ... but 60 minutes apart
    assert any("cooldown until 11:00" in e.reason for e in v1)
    capped = ruleset(max_per_day=2, cooldown={"minutes": 0})
    sr2 = seeded(hist, capped)
    opens, or_1m = day_open_bars(hist)
    for b in opens:
        sr2.on_bar(b, or_1m)
    o, got = opens[-1].c, []
    for k in range(5):
        ts = t(DAY, 9, 45) + timedelta(minutes=15 * k)
        atr = sr2.series[("15m", 14)].snapshots(1)[-1].atr14
        b = bar15(DAY, ts.hour, ts.minute, o, o + 2.5 * atr + 0.001, o - 0.001, o + 2.5 * atr)
        got.extend(e for e in sr2.on_bar(b, or_1m) if e.rule_id == V1)
        o = b.c
    assert [e.fired for e in got] == [True, True, False, False, False]
    assert "max_per_day 2 reached" in got[2].reason
    # a new session resets the count and the cooldown
    nxt = bar15(DAY + timedelta(days=1), 9, 45, o, o + 50, o - 0.001, o + 49.99)
    assert V1 in fired(sr2.on_bar(nxt, []))


def test_no_look_ahead_future_candles_never_change_a_past_trigger():
    hist = history15(slope=0.05)
    cut = t(DAY, 11, 0)
    base, _ = _series_day(hist, n=16)
    for seed in range(5):
        other, _ = _series_day(hist, n=16, mutate_after=cut, seed=seed)
        a = [(e.rule_id, e.bar_close, e.fired, e.reason) for e in base if e.bar_open < cut]
        b = [(e.rule_id, e.bar_close, e.fired, e.reason) for e in other if e.bar_open < cut]
        assert a == b and a


def test_replayed_or_older_candle_is_ignored():
    hist = history15(slope=0.05)
    sr = seeded(hist)
    assert sr.on_bar(hist[-1], []) == []


# -- outcomes on 1-minute bars ---------------------------------------------------------------------------------------
def trade(stop_atr=1.0, targets=(1.0, 1.5)):
    return Trade("x", t(DAY, 10, 0), t(DAY, 15, 15), atr=10.0, stop_atr=stop_atr, targets_atr=targets)


def feed(tr, bars):
    for b in bars:
        tr.step(b)
    return tr


def m(hh, mm, o, h, l, c):  # noqa: E741
    from signal_engine.types import Bar
    return Bar("NIFTY 50", "1m", t(DAY, hh, mm), o, h, l, c, 0, "TICKS", 0)


def test_outcome_target_then_stop_per_target():
    tr = feed(trade(), [m(9, 59, 99, 99, 99, 99), m(10, 0, 100, 104, 99, 103), m(10, 1, 103, 111, 102, 110),
                        m(10, 2, 110, 110, 89, 90)])
    out = tr.outcome()
    assert out["entry"] == 100 and out["entry_at"] == t(DAY, 10, 0).isoformat() and out["stop"] == 90
    assert out["targets"] == [110, 115]
    assert out["results"][0]["reason"] == "target" and out["results"][0]["r"] == 1.0
    assert out["results"][1]["reason"] == "stop" and out["results"][1]["r"] == -1.0
    assert tr.status == CLOSED and out["mfe_atr"] == 1.1 and out["mae_atr"] == 1.1


def test_outcome_bar_touching_both_is_the_stop_and_gaps_fill_at_the_open():
    tr = feed(trade(targets=(1.0,)), [m(10, 0, 100, 100, 100, 100), m(10, 1, 100, 111, 89, 100)])
    assert tr.outcome()["results"][0]["reason"] == "stop"
    tr = feed(trade(targets=(1.0,)), [m(10, 0, 100, 100, 100, 100), m(10, 1, 113, 114, 112, 113)])
    assert tr.outcome()["results"][0] == {"reason": "target_gap", "exit": 113.0, "at": t(DAY, 10, 1).isoformat(),
                                          "r": 1.3}
    tr = feed(trade(targets=(1.0,)), [m(10, 0, 100, 100, 100, 100), m(10, 1, 85, 86, 84, 85)])
    assert tr.outcome()["results"][0]["reason"] == "stop_gap" and tr.outcome()["results"][0]["exit"] == 85


def test_outcome_session_end_exits_at_the_last_minute_close():
    tr = trade(stop_atr=1.5, targets=(2.0, 3.0))
    bars = [m(10, 0, 100, 100, 100, 100)] + [m(15, 14, 104, 105, 103, 104.5)]
    feed(tr, bars)
    out = tr.outcome()
    assert tr.status == CLOSED and [r["reason"] for r in out["results"]] == ["session_end", "session_end"]
    assert out["results"][0]["exit"] == 104.5 and out["results"][0]["at"] == t(DAY, 15, 15).isoformat()
    assert out["results"][0]["r"] == round(4.5 / 15, 4)
    # last bar never dispatched: finalisation uses the last bar seen
    tr2 = feed(trade(), [m(10, 0, 100, 100, 100, 100), m(13, 0, 101, 102, 100, 101.5)])
    assert tr2.status == OPEN and tr2._time_exit(None) and tr2.outcome()["results"][0]["exit"] == 101.5


def test_no_entry_when_no_bar_follows_inside_the_session():
    tr = Trade("x", t(DAY, 15, 15), t(DAY, 15, 15), 10.0, 1.0, (1.0,))
    assert tr.step(m(15, 15, 1, 1, 1, 1)) and tr.status == NO_ENTRY
