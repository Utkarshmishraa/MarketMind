"""T-954: one Supertrend formula. market_contracts/indicators.py supertrend (T-875 formula, T-958 one implementation) owns it; the shared fixture
mia/tests/fixtures/supertrend_parity.json holds its values on SIMULATED candles, and every other copy (chart-v2 vitest,
Orchestrator dashboard node test, the server holdings pytest) is held to the same numbers. This file pins the fixture to the
server, checks the chart endpoint serves exactly that line and direction (the dashboard draws the served line), and
checks the independent research oracle agrees once both have flipped."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from pathlib import Path

from orchestrator.candles import Candle
from orchestrator.ideas.series import Bar
from market_contracts import indicators as MI
from orchestrator.option_charts import chart_projection
from replay_lab.tools import user_conditions_study as oracle

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "supertrend_parity.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
T0 = datetime(2026, 10, 1, 3, 45, tzinfo=timezone.utc)


def supertrend_series(candles, period, multiplier):
    """The shared Supertrend (market_contracts.indicators, T-958) as per-bar points (None before bar 2 x period)."""
    line, direction, crossover = MI.supertrend([c.high for c in candles], [c.low for c in candles],
                                               [c.close for c in candles], period, multiplier)
    return [None if d is None else SimpleNamespace(value=v, direction=d, crossover=x)
            for v, d, x in zip(line, direction, crossover)]


def candles(case):
    out = []
    for i, (h, l, c) in enumerate(zip(case["high"], case["low"], case["close"])):
        t = T0 + timedelta(minutes=5 * i)
        out.append(Candle(t, t + timedelta(minutes=5), case["close"][i - 1] if i else c, h, l, c, 1000, True, "5m"))
    return out


def test_the_fixture_is_the_server_formula():
    assert {c["name"] for c in CASES} >= {"t398_reversal_7_3", "random_walk_7_3", "random_walk_10_3",
                                          "t875_band_tightens_7_3"}
    for case in CASES:
        got = supertrend_series(candles(case), case["period"], case["multiplier"])
        assert len(got) == len(case["expected"])
        for i, (p, exp) in enumerate(zip(got, case["expected"])):
            if exp is None:
                assert p is None, f"{case['name']} bar {i}"
                continue
            assert abs(p.value - exp[0]) < 1e-6 and p.direction == exp[1], f"{case['name']} bar {i}"


def test_the_chart_endpoint_serves_the_server_line_and_direction_the_dashboard_draws():
    for case in (c for c in CASES if c["period"] == 7):   # chart_projection serves (7, 3)
        cs = candles(case)
        proj = chart_projection(cs, {"underlying": "NIFTY"}, "5m")
        times = [int(c.open_time.timestamp()) for c in cs]
        want = {times[i]: exp for i, exp in enumerate(case["expected"]) if exp is not None}
        assert {p["time"]: round(p["value"], 6) for p in proj["supertrend"]} == {t: round(e[0], 6) for t, e in want.items()}
        assert {s["time"]: s["supertrend_direction"] for s in proj["signals"]} == {t: e[1] for t, e in want.items()}


def test_the_research_oracle_agrees_after_the_first_common_flip():
    """user_conditions_study.supertrend stays an INDEPENDENT oracle (TradingView seeding starts DOWN); from the first bar
    where both have flipped the same way the directions are identical."""
    for case in (c for c in CASES if c["name"].startswith("random_walk")):
        bars = [Bar(c.open_time, c.open, c.high, c.low, c.close, 1000) for c in candles(case)]
        _, standard = oracle.supertrend(bars, case["period"], float(case["multiplier"]))
        ours = [e[1] if e else None for e in case["expected"]]
        start = next(i for i in range(1, len(ours)) if ours[i] is not None and ours[i - 1] is not None
                     and ours[i] != ours[i - 1] and standard[i] == ours[i])
        assert ours[start:] == standard[start:], case["name"]
