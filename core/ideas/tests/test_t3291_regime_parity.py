"""T-3291 regime parity (owner 10 Nov 2026, the router's deployment blocker: "Make live classification use the same 260
closed 5-minute NIFTY bars as replay ... Request bars by count, exclude the forming candle, and use the same indicator
implementation and preprocessing"). Fixed NIFTY 1-minute snapshots (seeded, SIMULATED prices) on the real exchange
calendar (shared.session); fixed instants, no clock.

The replay path: the backtest cache's way (backtest.core.data.resample of the 1-minute bars, the WHOLE history, later
bars included) -> regime_report.intraday_regimes + IntradayRegime at the decision time (lane_matrix.label_regimes).
The live path: Kite-like 5-minute bars served only from the ``since`` the lane asks for, with the candle still forming
at the decision time, through qualify_read.nifty_regime_bars (asked by count) and qualify.regime_of.

Fails on the code before the fix: the live lane read NIFTY 5-minute bars from 7 calendar days back
(bar_reads.five_minute_start), which in the Good Friday week of 2026 holds 231 closed bars, so its EMA 200 and label came
from a different warm-up than the replay's 260; and too few bars were classified anyway instead of refused.
"""
from __future__ import annotations

import asyncio
import random
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import pytest

import shared.session
from backtest.core import regime_report as rr
from ideas.ideas import regime_window as rw
from backtest.core.data import resample
from ideas.ideas.bar_reads import five_minute_start
from ideas.ideas.option_lane import config_hash, qualify, qualify_read
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar

NIFTY = 256265
N = 260
INPUTS = ("bar_close", "candles", "close", "ema_20", "ema_50", "ema_200", "supertrend_direction", "supertrend_crossover",
          "rsi", "vwap", "atr_pct", "breadth")
MUHURAT = date(2026, 11, 8)


def _minutes(first: date, last: date, seed: int) -> list[Bar]:
    """NIFTY 1-minute bars of every session from ``first`` to ``last`` (the exchange calendar: weekends and holidays
    have none, Muhurat Sun 8 Nov 2026 trades one hour from its own open), a seeded walk with a slow wave."""
    rng, price, out, day = random.Random(seed), 24000.0, [], first
    while day <= last:
        opened = shared.session.session_open_at(day) if shared.session.may_be_session(day) else None
        if opened is not None:
            for i in range(60 if day == MUHURAT else 375):
                o = price
                price = round(price + rng.gauss(0.4 if (len(out) // 900) % 2 == 0 else -0.5, 6.0), 2)
                out.append(Bar(opened + timedelta(minutes=i), o, max(o, price) + rng.random() * 3,
                               min(o, price) - rng.random() * 3, price, 1000 + rng.randrange(500)))
        day += timedelta(days=1)
    return out


def _replay(minute: list[Bar], at: datetime) -> tuple[str, dict | None]:
    """The matrix's way: the whole cached history resampled, labelled bar by bar, read at ``at``; the inputs of that
    same window through the one preparation."""
    five = resample(minute, 5)
    labels = rr.intraday_regimes([at.astimezone(IST).date()], five_minute=five, warmup=N)
    label = rr.IntradayRegime(pair for series in labels.values() for pair in series)({"entry_at": at.isoformat()})
    window, _ = rw.classifier_window(rw.prepare(five), at, N)
    return label, (rw.classify(window)[1] if window else None)


def _live(minute: list[Bar], at: datetime) -> tuple[str, dict, list[datetime]]:
    """The lane's way: Kite's 5-minute series as of ``at`` (the last candle still forming), served from the asked
    ``since`` only, asked by count; the lane's own regime_of. Returns (gate label, inputs, every since asked)."""
    traded = resample([b for b in minute if b.ts < at], 5)
    assert traded[-1].ts + timedelta(minutes=5) > at   # the forming candle is in the feed
    asked: list[datetime] = []

    async def bars(token, interval, since):
        assert token == NIFTY and interval == "5m"
        asked.append(since)
        return [b for b in traded if b.ts >= since]
    day = at.astimezone(IST).date()
    got = asyncio.run(qualify_read.nifty_regime_bars(SimpleNamespace(bars=bars), NIFTY, day, at, N))
    words, inputs = qualify.regime_of(got, at, N)
    return inputs.get("label", "unknown"), inputs, asked


def _at(day: date, hh: int, mm: int, ss: int = 2) -> datetime:
    return datetime.combine(day, time(hh, mm, ss), IST)


CASES = {
    "a normal week": (date(2026, 10, 19), _at(date(2026, 11, 6), 11, 0)),
    "the Muhurat and 10 Nov holiday week": (date(2026, 10, 26), _at(date(2026, 11, 11), 9, 40)),
    "the Good Friday week (31 Mar and 3 Apr 2026 closed)": (date(2026, 3, 16), _at(date(2026, 4, 6), 9, 45)),
}


@pytest.mark.parametrize("name", list(CASES))
def test_live_and_replay_read_the_same_260_closed_bars_and_agree(name):
    first, at = CASES[name]
    minute = _minutes(first, at.astimezone(IST).date(), seed=len(name))
    replay_label, replay_inputs = _replay(minute, at)
    live_label, live_inputs, asked = _live(minute, at)
    assert replay_inputs is not None and live_inputs["candles"] == N
    assert {k: live_inputs[k] for k in INPUTS} == {k: replay_inputs[k] for k in INPUTS}   # every classifier input
    assert live_label == replay_label   # the final label
    last_closed = max(b.ts for b in resample(minute, 5) if b.ts + timedelta(minutes=5) <= at) + timedelta(minutes=5)
    assert live_inputs["bar_close"] == last_closed.isoformat()   # the forming candle was not read
    assert asked and all(s < at for s in asked)


def test_the_old_seven_day_window_held_fewer_bars_in_a_holiday_week():
    """Why the old live read could not match: 7 calendar days before Mon 6 Apr 2026 hold three sessions."""
    first, at = CASES["the Good Friday week (31 Mar and 3 Apr 2026 closed)"]
    minute = _minutes(first, at.astimezone(IST).date(), seed=1)
    since = five_minute_start(at.astimezone(IST).date())
    old = [b for b in resample([b for b in minute if b.ts < at], 5) if b.ts >= since]
    assert qualify.closed_bars(old, at) < N
    assert qualify.closed_bars(old, at) == 3 * 75 + 6


def test_too_few_bars_refuse_in_both_paths_and_count_them():
    """A short history (bars only from Fri 6 Nov: the Muhurat hour, Mon 9 Nov, 10 Nov closed) at Wed 11 Nov 09:40."""
    at = _at(date(2026, 11, 11), 9, 40)
    minute = _minutes(date(2026, 11, 6), date(2026, 11, 11), seed=7)
    replay_label, replay_inputs = _replay(minute, at)
    live_label, live_inputs, asked = _live(minute, at)
    assert replay_label == live_label == "unknown" and replay_inputs is None
    assert live_inputs["closed_bars"] == 75 + 12 + 75 + 5 and live_inputs["needed"] == N
    assert live_inputs["why"] == "fewer than 260 closed NIFTY 5-minute bars"
    # the walk back stopped at the bound: the oldest since asked is 30 sessions back
    assert min(asked) == shared.session.fetch_start(
        shared.session.oldest_kept_session(date(2026, 11, 11), qualify_read.REGIME_MAX_SESSIONS))
    cfg = qualify.settings(load_params())
    rule, facts = qualify.route(cfg, "unknown", live_inputs)
    verdict = qualify.refused_by_regime("unknown", facts)
    assert rule is None and not verdict.passed and verdict.failed == qualify.REGIME
    assert verdict.words == "Not alerted: fewer than 260 closed NIFTY 5-minute bars"


def test_regime_bars_is_configured_and_checked(capsys):
    cfg = qualify.settings(load_params())
    assert cfg["regime_bars"] == N
    # the post-deploy hash read prints the version every lane log row records
    assert config_hash.main([]) == 0
    assert capsys.readouterr().out.strip() == f"option_lane.qualification version={cfg['version']} regime_bars={N} " \
                                              "by_regime=on"
    block = dict(load_params()["option_lane"]["qualification"], regime_bars=10)
    with pytest.raises(qualify.QualifyConfigError, match="regime_bars"):
        qualify.settings({"option_lane": {"qualification": block}})


# ---------------------------------------------------------------------------------------------------------------------
# T-3294 (owner review 10 Nov 2026): independent expected values for each fixed snapshot. The closed-bar count is
# worked out by hand from the exchange calendar (75 five-minute bars a session, 12 in the Muhurat hour) and again from
# the 1-minute bars here (not through resample or prepare); EMA 20 / 50 / 200 come from a plain reference EMA in this
# test (SMA seed, then e += (x - e) * 2 / (n + 1)) on those independently built closes, not the code under test.

def _closed_five_minute_closes(minute: list[Bar], at: datetime) -> list[float]:
    """The 5-minute closes closed by ``at``, built here: each 1-minute bar falls in bucket (minutes since its session's
    first bar) // 5; a bucket is closed when its open + 5 minutes <= ``at``; its close is its last 1-minute close."""
    buckets: dict[datetime, float] = {}
    opened: dict[date, datetime] = {}
    for b in minute:   # oldest first
        first = opened.setdefault(b.ts.astimezone(IST).date(), b.ts)
        start = first + timedelta(minutes=5 * (int((b.ts - first).total_seconds() // 60) // 5))
        if start + timedelta(minutes=5) <= at:
            buckets[start] = b.close
    return [buckets[k] for k in sorted(buckets)]


def _ref_ema(values: list[float], n: int) -> float:
    e = sum(values[:n]) / n
    for x in values[n:]:
        e += (x - e) * 2.0 / (n + 1)
    return e


# name -> (closed 5-minute bars by the decision time, the gate label). The counts by hand:
#   a normal week: 13 full sessions 19 Oct - 5 Nov (20 Oct closed) x 75 + 21 on Fri 6 Nov to 11:00 = 996
#   the Muhurat week: 10 full sessions 26 Oct - 6 Nov x 75 + 12 (Muhurat Sun 8 Nov) + 75 (9 Nov) + 5 (11 Nov to 09:40) = 842
#   Good Friday: 12 full sessions 16 Mar - 2 Apr (26 Mar and 31 Mar closed) x 75 + 6 on Mon 6 Apr to 09:45 = 906
EXPECTED = {"a normal week": (996, "TREND_DOWN"), "the Muhurat and 10 Nov holiday week": (842, "TREND_UP"),
            "the Good Friday week (31 Mar and 3 Apr 2026 closed)": (906, "RANGE")}


@pytest.mark.parametrize("name", list(CASES))
def test_each_snapshot_has_its_independent_bar_count_emas_and_label(name):
    first, at = CASES[name]
    minute = _minutes(first, at.astimezone(IST).date(), seed=len(name))
    closes = _closed_five_minute_closes(minute, at)
    count, label = EXPECTED[name]
    assert len(closes) == count
    assert qualify.closed_bars(resample([b for b in minute if b.ts < at], 5), at) == count   # the live count agrees
    window = closes[-N:]
    live_label, live_inputs, _ = _live(minute, at)
    replay_label, replay_inputs = _replay(minute, at)
    for n in (20, 50, 200):
        want = _ref_ema(window, n)
        assert live_inputs[f"ema_{n}"] == pytest.approx(want, abs=0.006)
        assert replay_inputs[f"ema_{n}"] == pytest.approx(want, abs=0.006)
    assert live_inputs["close"] == pytest.approx(window[-1], abs=0.006)
    assert live_inputs["candles"] == replay_inputs["candles"] == N
    assert live_label == replay_label == label


def test_the_short_history_snapshot_has_its_independent_count_and_is_unknown():
    at = _at(date(2026, 11, 11), 9, 40)
    minute = _minutes(date(2026, 11, 6), date(2026, 11, 11), seed=7)
    # 75 (Fri 6 Nov) + 12 (Muhurat Sun 8 Nov) + 75 (Mon 9 Nov) + 5 (Wed 11 Nov to 09:40; 10 Nov closed) = 167 < 260
    assert len(_closed_five_minute_closes(minute, at)) == 167
    live_label, live_inputs, _ = _live(minute, at)
    replay_label, _ = _replay(minute, at)
    assert live_inputs["closed_bars"] == 167 and live_label == replay_label == "unknown"
