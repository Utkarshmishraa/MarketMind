"""T-3231 published rules (owner 13 Nov 2026 00:40): the new shared indicators (Donchian, Keltner, Heikin-Ashi, Parabolic SAR, Ichimoku),
the one trade path, every published rule on fixed bars, the session rules on the real calendar, and the registry rows against their
pre-registrations. Fixed fixtures, no data root. Fails on the old code: none of these indicators, detectors or rows existed.
"""
from __future__ import annotations

import json
import random
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.tools import published_rules as pub
from backtest.tools import published_session_rules as ses
from shared.session import IST
from shared.contracts.bar import Bar
from shared.contracts import indicators as ind

SCHEDULE = shared.session.load()


def day(d: date, o, h, low, c):
    return SimpleNamespace(session=d, open=float(o), high=float(h), low=float(low), close=float(c), volume=1.0)


def days_from(first: date, rows) -> list:
    """Bars on consecutive weekdays from ``first``: rows of (o, h, l, c)."""
    out, d = [], first
    for r in rows:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        out.append(day(d, *r))
        d += timedelta(days=1)
    return out


def flat(n, price=100.0, first=date(2018, 1, 1)):
    return days_from(first, [(price, price + 1, price - 1, price)] * n)


def inp(bars, **kw):
    return rr.RuleInput("NIFTY 50", bars, schedule=SCHEDULE, **kw)


# ------------------------------------------------------------------------------------------------- indicators, worked by hand

def test_donchian_keltner_and_ichimoku_by_hand():
    up, lo = ind.donchian([1, 3, 2, 5], [0, 1, 1, 2], 2)
    assert up == [None, 3, 3, 5] and lo == [None, 0, 1, 1]
    h, low, c = [10.0, 12.0, 11.0, 13.0], [8.0, 9.0, 9.0, 10.0], [9.0, 11.0, 10.0, 12.0]
    mid, u, d = ind.keltner(h, low, c, 2, 2, 2.0)
    e, a = ind.ema(c, 2), ind.atr(h, low, c, 2)
    assert mid == e and u[3] == pytest.approx(e[3] + 2 * a[3]) and d[3] == pytest.approx(e[3] - 2 * a[3]) and u[0] is None
    t, k, sa, sb = ind.ichimoku(h, low, 2, 3, 4)
    assert t[1] == pytest.approx((12 + 8) / 2) and k[2] == pytest.approx((12 + 8) / 2) and sb[3] == pytest.approx((13 + 8) / 2)
    assert sa[2] == pytest.approx((t[2] + k[2]) / 2) and t[0] is None and k[1] is None


def test_heikin_ashi_by_hand():
    ho, hh, hl, hc = ind.heikin_ashi([10, 11], [12, 13], [9, 10], [11, 12])
    assert hc == [10.5, 11.5] and ho == [10.5, 10.5]          # close (O+H+L+C)/4; open seeded (O+C)/2, then (prev open + prev close)/2
    assert hh == [12, 13] and hl == [9, 10]


def test_parabolic_sar_by_hand_the_stop_in_force_and_the_reversal():
    sar, d = ind.parabolic_sar([10, 11, 12, 13, 12, 11, 10], [9, 10, 11, 12, 11, 10, 9])
    # bar 1 long (11 >= 10), SAR 9 (bar 0 low), EP 10; bar 1 high 11: EP 11, AF .04, next 9.08 held under the lows 10 / 9 -> 9
    # bar 2: EP 12, AF .06 -> 9 + .06 x 3 = 9.18; bar 3: EP 13, AF .08 -> 9.18 + .08 x 3.82 = 9.4856; bar 6 low 9 reaches 10: reversal
    assert sar[:4] == [None, 9, 9, pytest.approx(9.18)] and sar[4] == pytest.approx(9.4856)
    assert sar[6] == pytest.approx(10.0) and d == [None, 1, 1, 1, 1, 1, -1]


# ------------------------------------------------------------------------------------------------- the trade path

def test_walk_takes_the_stop_before_the_target_and_the_open_through_the_stop():
    bars = flat(6)
    bars[2] = day(bars[2].session, 100, 106, 94, 100)                      # stop 95 and target 105 in one candle: the stop
    assert pub.walk(pub.Signal(0, 1, 1, 100.0, stop=95.0, target=105.0), bars) == (2, 95.0, "STOP")
    bars[2] = day(bars[2].session, 93, 99, 92, 98)                         # opens through the stop: out at the open
    assert pub.walk(pub.Signal(0, 1, 1, 100.0, stop=95.0), bars) == (2, 93.0, "STOP")
    assert pub.walk(pub.Signal(0, 1, -1, 100.0, max_hold=3), flat(6))[:2] == (3, 100.0)
    assert pub.walk(pub.Signal(0, 1, 1, 100.0), flat(3)) == (2, None, "OPEN")
    assert pub.walk(pub.Signal(0, 1, 1, 100.0, day_trade=True), flat(3)) == (1, 100.0, "CLOSE")


def test_one_trade_at_a_time_and_no_outcome_before_the_first_forward_signal():
    bars = flat(10)
    sigs = [pub.Signal(0, 1, 1, 100.0, max_hold=4), pub.Signal(2, 3, 1, 100.0, max_hold=2), pub.Signal(5, 6, 1, 100.0, max_hold=2)]
    got = pub.events(inp(bars), "day", bars, sigs, rr.PRIMARY)
    assert [e["signal_day"] for e in got] == [bars[0].session.isoformat(), bars[5].session.isoformat()]
    later = pub.events(inp(bars, first_signal=bars[3].session), "day", bars, sigs, rr.PRIMARY)
    assert [e["signal_day"] for e in later] == [bars[5].session.isoformat()]


# ------------------------------------------------------------------------------------------------- price and indicator rules

def rising(n, start=100.0, step=0.5):
    return [(start + i * step, start + i * step + 1, start + i * step - 1, start + i * step) for i in range(n)]


def test_connors_rsi2_buys_a_two_day_dip_over_the_200_sma_and_sells_over_the_5_sma():
    rows = rising(220)
    top = rows[-1][3]
    rows += [(top, top + 1, top - 4, top - 3), (top - 3, top - 2, top - 10, top - 9), (top - 9, top + 9, top - 10, top + 8)]
    bars = days_from(date(2018, 1, 1), rows)
    sigs = pub.connors_rsi2(bars, pub.RULES["connors_rsi2"].primary, 1)
    assert [s.signal for s in sigs] == [221]                               # RSI(2) <= 5 only after the second down close
    assert pub.walk(sigs[0], bars) == (222, bars[222].close, "EXIT")      # the close back over the 5 SMA
    assert pub.connors_rsi2(bars, pub.RULES["connors_rsi2"].primary, -1) == []   # never short over the 200 SMA


def test_turtle_enters_at_the_20_candle_high_and_leaves_at_the_10_candle_low():
    rows = [(100, 101, 99, 100)] * 25 + [(100.5, 103, 100, 102.5)] + [(102, 103, 101, 102)] * 3 + [(101.5, 101.6, 98, 98.5)]
    bars = days_from(date(2018, 1, 1), rows)
    p = {**pub.RULES["turtle"].primary, "stop_n": 0.0}
    sigs = pub.turtle(bars, p, 1)
    assert sigs[0].entry == 25 and sigs[0].price == 101.0                 # in at the 20-candle high (101), the open was under it
    j, price, outcome = pub.walk(sigs[0], bars)
    assert (j, price, outcome) == (29, 99.0, "STOP")                       # the 10-candle low before candle 29 is 99


def test_nr7_and_williams_breakouts_are_day_trades_at_their_levels():
    rows = [(100, 104, 96, 100)] * 6 + [(100, 101, 99, 100), (100.5, 103, 100, 102)]
    bars = days_from(date(2018, 1, 1), rows)
    longs = pub.nr7_breakout(bars, pub.RULES["nr7_breakout"].primary, 1)
    assert [(s.signal, s.entry, s.price) for s in longs] == [(6, 7, 101.0)] and pub.walk(longs[0], bars) == (7, 102.0, "CLOSE")
    assert pub.nr7_breakout(bars, pub.RULES["nr7_breakout"].primary, -1) == []          # candle 7 never trades under 99
    wb = pub.williams_breakout(bars, {"k": 0.5}, 1)
    assert [(s.entry, s.price) for s in wb] == [(7, 101.5)]               # open 100.5 + 0.5 x (101 - 99)


def test_tsmom_takes_the_sign_of_the_look_back_at_each_month_end():
    rows = rising(300)
    bars = days_from(date(2018, 1, 1), rows)
    sigs = pub.tsmom(bars, {"lookback": 252, "hold_months": 1}, 1)
    assert sigs and all(bars[s.signal].session.month != bars[s.signal + 1].session.month for s in sigs)
    assert pub.tsmom(bars, {"lookback": 252, "hold_months": 1}, -1) == []


def test_supertrend_and_psar_flip_into_a_new_trend():
    rows = [(100 - i * 0.5, 101 - i * 0.5, 99 - i * 0.5, 100 - i * 0.5) for i in range(40)] + rising(40, start=80.0, step=1.0)
    bars = days_from(date(2018, 1, 1), rows)
    assert pub.supertrend_flip(bars, pub.RULES["supertrend_flip"].primary, 1)
    longs = pub.psar_flip(bars, pub.RULES["psar_flip"].primary, 1)
    assert longs and 40 <= longs[0].signal < 45


def walk_bars(n=900, seed=5):
    rng = random.Random(seed)
    rows, price = [], 100.0
    for _ in range(n):
        o = price * (1 + rng.gauss(0, 0.004))
        c = o * (1 + rng.gauss(0.0004, 0.013))
        rows.append((o, max(o, c) * (1 + abs(rng.gauss(0, 0.004))), min(o, c) * (1 - abs(rng.gauss(0, 0.004))), c))
        price = c
    return days_from(date(2017, 1, 2), rows)


def five_minute(days: list[date], seed=2, price=100.0) -> dict:
    rng = random.Random(seed)
    out = {}
    for d in days:
        rows, at = [], datetime.combine(d, time(9, 15), IST)
        for _ in range(75):
            o = price
            c = o * (1 + rng.gauss(0, 0.002))
            rows.append(Bar(at, o, max(o, c) * 1.0005, min(o, c) * 0.9995, c, 100.0))
            price, at = c, at + timedelta(minutes=5)
        out[d] = rows
    return out


@pytest.mark.parametrize("name", sorted(pub.DETECTORS) + sorted(ses.DETECTORS))
def test_every_published_detector_answers_the_library_contract(name):
    fn = pub.DETECTORS.get(name) or ses.DETECTORS[name]
    bars = [b for b in walk_bars() if SCHEDULE.is_trading_day(b.session)]
    full = [b.session for b in bars[-60:] if SCHEDULE.session_minutes(b.session, "CM_CAS") == 375]
    intraday = five_minute(full, price=bars[-61].close)
    allowed, readings = {line for line, _ in fn.tries}, {r for _, r in fn.tries}
    for x in (inp(bars, intraday=intraday, bar_minutes=5),
              inp(bars, intraday=intraday, bar_minutes=5, first_signal=bars[-40].session, readings="primary")):
        for ev in fn(x):
            assert ev["line"] in allowed and ev["reading"] in readings and ev["side"] in (1, -1), (name, ev)
            assert (ev["gross_pct"] is None) == (ev["outcome"] == "OPEN")
            if x.readings == "primary":
                assert ev["reading"] == "primary" and ev["signal_day"] >= x.first_signal.isoformat()


# ------------------------------------------------------------------------------------------------- session rules on the real calendar

def sessions(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        if SCHEDULE.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def test_turn_of_month_is_day_minus_2_close_to_day_plus_3_close():
    ds = sessions(date(2019, 1, 21), date(2019, 2, 12))
    bars = [day(d, 100 + i, 101 + i, 99 + i, 100 + i) for i, d in enumerate(ds)]
    got = ses.turn_of_month(inp(bars), ses.RULES["turn_of_month"].primary, rr.PRIMARY)
    # January 2019 ends Thu 31: day -2 is Wed 30; February's first three sessions are 1, 4 and 5
    assert [(e["signal_day"], e["entry_price"], e["exit_price"]) for e in got] == [("2019-01-30", 107.0, 111.0)]


def test_pre_holiday_holds_into_the_last_session_before_a_weekday_holiday():
    ds = sessions(date(2019, 2, 25), date(2019, 3, 8))        # Mon 4 Mar 2019 (Mahashivratri) closed
    bars = [day(d, 100 + i, 101 + i, 99 + i, 100 + i) for i, d in enumerate(ds)]
    got = ses.pre_holiday(inp(bars), ses.RULES["pre_holiday"].primary, rr.PRIMARY)
    assert [(e["signal_day"], e["exit_price"]) for e in got] == [("2019-02-28", 104.0)]   # in at Thu 28's close, out at Fri 1's


def test_an_unknown_calendar_day_gives_no_signal():
    bars = [day(d, 100, 101, 99, 100) for d in (date(2016, 6, 27), date(2016, 6, 28), date(2016, 6, 29), date(2016, 6, 30), date(2016, 7, 1))]
    assert ses.turn_of_month(inp(bars), ses.RULES["turn_of_month"].primary, rr.PRIMARY) == []
    assert ses.overnight(inp(bars), ses.RULES["overnight"].primary, rr.PRIMARY) == []


def test_gap_fade_and_overnight_lines():
    ds = sessions(date(2019, 2, 4), date(2019, 2, 6))
    bars = [day(ds[0], 100, 101, 99, 100), day(ds[1], 101, 101.5, 99.5, 100.5), day(ds[2], 100.4, 100.6, 99, 99.2)]
    fade = ses.gap_fade(inp(bars), {"gap": 0.5}, rr.PRIMARY)
    assert [(e["line"], e["entry_price"], e["exit_price"], e["outcome"]) for e in fade] == [("day|short", 101.0, 100.0, "TARGET")]
    night = ses.overnight(inp(bars), {"after": "any"}, rr.PRIMARY)
    assert ("day|overnight", 100.0, 101.0) in [(e["line"], e["entry_price"], e["exit_price"]) for e in night]
    assert ("day|intraday", 101.0, 100.5) in [(e["line"], e["entry_price"], e["exit_price"]) for e in night]


def test_intraday_momentum_takes_the_first_half_hours_side_over_the_last_half_hour():
    ds = sessions(date(2019, 2, 4), date(2019, 2, 5))
    intraday = five_minute(ds, price=100.0)
    prev_close = intraday[ds[0]][-1].close
    x = inp([], intraday=intraday, bar_minutes=5)
    got = ses.intraday_momentum(x, {"overnight": True, "min_abs_pct": 0.0}, rr.PRIMARY)
    bars = intraday[ds[1]]
    side = 1 if bars[5].close > prev_close else -1
    assert [(e["signal_day"], e["side"]) for e in got] == [(ds[1].isoformat(), side)]
    assert got[0]["entry_price"] == pytest.approx(bars[-7].close, abs=1e-4) and got[0]["exit_price"] == pytest.approx(bars[-1].close, abs=1e-4)


def test_camarilla_breakout_and_fade_levels():
    ds = sessions(date(2019, 2, 4), date(2019, 2, 5))
    daily = [day(ds[0], 100, 110, 90, 100), day(ds[1], 100, 100, 100, 100)]   # H3 / L3 105.5 / 94.5, H4 / L4 111 / 89
    at = datetime.combine(ds[1], time(9, 15), IST)
    path = [100, 104, 106, 104.5, 104] + [104] * 65 + [112, 113, 113, 113, 113]
    rows = []
    for i, c in enumerate(path):
        o = path[i - 1] if i else 100
        rows.append(Bar(at + timedelta(minutes=5 * i), o, max(o, c), min(o, c), c, 1.0))
    x = inp(daily, intraday={ds[1]: rows}, bar_minutes=5)
    got = {e["line"]: e for e in ses.camarilla(x, {"candle": 5, "stop": True}, rr.PRIMARY)}
    assert got["fade|short"]["entry_price"] == 104.5 and got["fade|short"]["stop"] == pytest.approx(111.0)   # reached H3, closed under it
    assert got["fade|short"]["outcome"] == "STOP"                               # the run to 112 takes out H4
    assert got["breakout|long"]["entry_price"] == 112 and got["breakout|long"]["stop"] == pytest.approx(105.5)
    assert "breakout|short" not in got and "fade|long" not in got


# ------------------------------------------------------------------------------------------------- the registry

def test_every_published_row_is_registered_and_its_values_are_its_pre_registration():
    rows = [r for r in rr.load_registry()["rules"] if r["name"].startswith("PUB_")]
    assert len(rows) == 39
    for row in rows:
        rr.check_row(row)
        body = json.loads((rr.STUDIES / row["preregistration"]).read_text(encoding="utf-8"))
        rule_name = row["preregistration"][len("t3231_pub_"):-len("_preregistration.json")]
        rule = pub.RULES.get(rule_name) or ses.RULES[rule_name]
        assert body["primary"] == json.loads(json.dumps(rule.primary)) and body["neighbours_one_at_a_time"] == json.loads(json.dumps(rule.neighbours))
        assert all(s["url"].startswith("https://") and s["retrieved"] == "2026-11-13" for s in body["sources"]) and body["evidence_quality"]
        assert row["status"] == "NOT CERTIFIED" and str(row["registered"]) == "2026-11-13"
        tries = rr.declared_tries(row)
        assert tries and any(r == rr.PRIMARY for _, r in tries) and len(rr.rule_version(row)) == 12
