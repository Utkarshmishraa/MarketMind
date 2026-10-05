"""T-246 replay report: outcome classification, Wilson interval, determinism, sanity checks (synthetic data only)."""
from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta, timezone

import pytest

from signal_engine import replay_report as rr
from signal_engine.config import load_config
from signal_engine.types import Bar

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 9, 1, 11, 0, tzinfo=IST)


def _bar(i: int, o: float, h: float, l: float, c: float) -> Bar:
    return Bar("X", "1m", T0 + timedelta(minutes=i), o, h, l, c, 100, "HIST", 0)


def _flat(i: int, p: float = 100.0) -> Bar:
    return _bar(i, p, p + 0.1, p - 0.1, p)


# CE entry 100, invalidation 99 -> R = 1; targets 101 (1R) and 101.5 (1.5R)

def test_target_first_ce():
    bars = [_flat(0), _bar(1, 100, 101.2, 99.8, 101.0), _bar(2, 101, 101.6, 100.5, 101.5)]
    o = rr.measure_outcome("CE", 100.0, 99.0, bars)
    assert o["status"] == "OK"
    t1, t15 = o["targets"][1.0], o["targets"][1.5]
    assert (t1["outcome"], t1["r"], t1["minutes"]) == ("TARGET", 1.0, 2.0)
    assert (t15["outcome"], t15["r"], t15["minutes"]) == ("TARGET", 1.5, 3.0)
    assert o["mae_r"] == pytest.approx(-0.2) and o["mfe_r"] == pytest.approx(1.6)


def test_stop_first_ce():
    bars = [_flat(0), _bar(1, 100, 100.4, 98.9, 99.2), _bar(2, 99.2, 102.0, 99.0, 101.9)]
    o = rr.measure_outcome("CE", 100.0, 99.0, bars)
    for t in (1.0, 1.5):
        assert o["targets"][t]["outcome"] == "STOP" and o["targets"][t]["r"] == -1.0
        assert o["targets"][t]["ambiguous"] is False
    assert o["mae_r"] == -1.0 and o["minutes_to_stop"] == 2.0
    assert o["mfe_r"] == pytest.approx(0.1)           # the later rally must not count after the stop


def test_ambiguous_bar_is_stop():
    bars = [_flat(0), _bar(1, 100, 101.2, 98.9, 100.5)]   # touches the 1R target AND the stop in one minute
    o = rr.measure_outcome("CE", 100.0, 99.0, bars)
    t1 = o["targets"][1.0]
    assert t1["outcome"] == "STOP" and t1["ambiguous"] is True and t1["r"] == -1.0
    # a stop on a bar that did NOT reach the 1.5R target is clean for that target
    assert o["targets"][1.5]["ambiguous"] is False


def test_target_not_ambiguous_when_hit_on_earlier_bar_then_stop_later():
    bars = [_bar(0, 100, 101.1, 99.9, 101.0), _bar(1, 101, 101.2, 98.0, 98.5)]
    o = rr.measure_outcome("CE", 100.0, 99.0, bars)
    assert o["targets"][1.0]["outcome"] == "TARGET"
    assert o["targets"][1.5]["outcome"] == "STOP"      # 1.5R was never reached before the stop


def test_time_exit_marks_to_market():
    bars = [_flat(0), _bar(1, 100, 100.6, 99.7, 100.4), _bar(2, 100.4, 100.7, 100.1, 100.5)]
    o = rr.measure_outcome("CE", 100.0, 99.0, bars)
    for t in (1.0, 1.5):
        assert o["targets"][t]["outcome"] == "TIME"
        assert o["targets"][t]["r"] == pytest.approx(0.5)
    assert o["minutes_to_stop"] is None and o["time_exit_mtm_r"] == pytest.approx(0.5)


def test_pe_is_the_mirror():
    # PE entry 100, invalidation (pullback high) 101 -> R = 1; target 99 first
    bars = [_flat(0), _bar(1, 100, 100.3, 98.9, 99.0)]
    o = rr.measure_outcome("PE", 100.0, 101.0, bars)
    assert o["targets"][1.0]["outcome"] == "TARGET" and o["targets"][1.0]["r"] == 1.0
    bars = [_flat(0), _bar(1, 100, 101.0, 99.5, 100.2)]   # high == stop level counts as stopped
    assert rr.measure_outcome("PE", 100.0, 101.0, bars)["targets"][1.0]["outcome"] == "STOP"


def test_no_bars_and_degenerate_r_are_excluded():
    assert rr.measure_outcome("CE", 100.0, 99.0, [])["status"] == "NO_BARS"
    assert rr.measure_outcome("CE", 100.0, 100.0, [_flat(0)])["status"] == "DEGENERATE_R"
    assert rr.measure_outcome("CE", 100.0, 101.0, [_flat(0)])["status"] == "DEGENERATE_R"   # stop on the wrong side
    row = {"outcome": rr._jsonable_outcome(rr.measure_outcome("CE", 100.0, 99.0, []))}
    assert rr.summarize_outcomes([row], 1.0)["n"] == 0


def test_wilson_interval():
    assert rr.wilson(0, 0) == (None, None)
    lo, hi = rr.wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-3) and hi == pytest.approx(0.7634, abs=1e-3)
    lo, hi = rr.wilson(0, 10)
    assert lo == 0.0 and 0.2 < hi < 0.35
    lo, hi = rr.wilson(10, 10)
    assert hi == pytest.approx(1.0) and 0.65 < lo < 0.8


def test_summarize_outcomes_counts():
    mk = lambda bars: {"outcome": rr._jsonable_outcome(rr.measure_outcome("CE", 100.0, 99.0, bars))}
    rows = [mk([_bar(0, 100, 101.3, 99.9, 101.2)]),            # target
            mk([_bar(0, 100, 100.2, 98.5, 98.8)]),             # stop
            mk([_bar(0, 100, 101.2, 98.9, 100.0)]),            # ambiguous stop
            mk([_bar(0, 100, 100.4, 99.6, 100.3)])]            # time
    m = rr.summarize_outcomes(rows, 1.0)
    assert (m["n"], m["wins"], m["stops"], m["ambiguous_stops"], m["time_exits"]) == (4, 1, 2, 1, 1)
    assert m["hit_rate"] == 0.25 and m["mean_r"] == pytest.approx((1 - 1 - 1 + 0.3) / 4)


# --- synthetic multi-session history: determinism and sanity ----------------------------------------------------------
def _sessions(n: int) -> list[date]:
    d, out = date(2026, 7, 1), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _synthetic_candles(seed: int, n_sessions: int = 34) -> list[list]:
    rnd = random.Random(seed)
    price, candles = 1000.0, []
    for d in _sessions(n_sessions):
        t = datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST)
        drift = rnd.uniform(-0.0004, 0.0006)
        for _ in range(375):
            o = price
            c = o * (1 + drift + rnd.gauss(0, 0.0012))
            h = max(o, c) * (1 + abs(rnd.gauss(0, 0.0005)))
            l = min(o, c) * (1 - abs(rnd.gauss(0, 0.0005)))
            candles.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), round(o, 2), round(h, 2), round(l, 2), round(c, 2),
                            int(rnd.uniform(500, 3000)) * (5 if rnd.random() < 0.15 else 1)])
            price, t = c, t + timedelta(minutes=1)
    return candles


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture(scope="module")
def synthetic_file(tmp_path_factory):
    d = tmp_path_factory.mktemp("minute")
    (d / "SYN.json").write_text(json.dumps({"symbol": "SYN", "candles": _synthetic_candles(7)}), encoding="utf-8")
    return d


def test_run_symbol_is_deterministic_and_sane(cfg, synthetic_file):
    from signal_engine.warmup import load_minute_history
    bars = load_minute_history(synthetic_file / "SYN.json", date(2100, 1, 1))
    a = rr.run_symbol("SYN", bars, cfg)
    b = rr.run_symbol("SYN", bars, cfg)
    assert rr._digest(a) == rr._digest(b)
    assert sum(a.eval_bars.values()) > 0 and sum(a.armed.values()) > 0   # non-vacuous: the machine armed on this series
    assert a.warm_sessions and a.first_warm_session >= "2026-08-01"      # 15m EMA200 needs ~24 sessions of warm-up
    assert all(c for _, c, _ in rr.sanity_checks(a.signals, cfg))
    for s in a.signals:                                                  # every row carries all engine conditions (+ the pre-filter)
        assert set(s["conditions"]) - {"prefilter"} == set(rr.CONDITION_ORDER)
        assert all(v["ok"] is True for v in s["conditions"].values())


def test_too_short_history_yields_no_signals(cfg):
    from signal_engine.warmup import _candles_to_bars
    bars = _candles_to_bars("SYN", _synthetic_candles(3, n_sessions=10), "HIST")
    res = rr.run_symbol("SYN", bars, cfg)
    assert res.signals == [] and res.warm_sessions == []                  # never loosened: warm-up blocks everything
    assert res.blocked["WARMUP (indicator not warm)"] > 0 or sum(res.blocked.values()) == 0


def test_sessions_limit_only_restricts_evaluation(cfg, synthetic_file):
    from signal_engine.warmup import load_minute_history
    bars = load_minute_history(synthetic_file / "SYN.json", date(2100, 1, 1))
    last3 = {d.isoformat() for d in _sessions(34)[-3:]}
    res = rr.run_symbol("SYN", bars, cfg, last3)
    assert {s["session"] for s in res.signals} <= last3
    full = rr.run_symbol("SYN", bars, cfg)
    assert [s["signal_id"] for s in res.signals] == [s["signal_id"] for s in full.signals if s["session"] in last3]


def test_cli_report_is_byte_identical_twice(synthetic_file, tmp_path):
    out1, out2 = tmp_path / "a.md", tmp_path / "b.md"
    for out in (out1, out2):
        assert rr.main(["--out", str(out), "--data-dir", str(synthetic_file)]) == 0
    t1 = out1.read_bytes().replace(str(out1).encode(), b"OUT")
    assert t1 == out2.read_bytes().replace(str(out2).encode(), b"OUT") and b"\r\n" not in t1
    text = t1.decode("utf-8")
    assert "UNPROVEN" in text and "REPLAY" in text and "Wilson" in text and "Binding constraints" in text
    assert "identical" in text


def test_sanity_checks_catch_violations(cfg):
    base = {"symbol": "A", "session": "2026-09-01", "signal_id": "1"}
    ok = [{**base, "close_ist": "09:30", "close_ts": "2026-09-01T09:30:00+05:30"},
          {**base, "close_ist": "10:00", "close_ts": "2026-09-01T10:00:00+05:30", "signal_id": "2"}]
    assert all(c for _, c, _ in rr.sanity_checks(ok, cfg))
    bad = [{**base, "close_ist": "15:00", "close_ts": "2026-09-01T15:00:00+05:30"},
           {**base, "close_ist": "15:10", "close_ts": "2026-09-01T15:10:00+05:30", "signal_id": "2"}]
    res = {n: c for n, c, _ in rr.sanity_checks(bad, cfg)}
    assert not all(res.values())
