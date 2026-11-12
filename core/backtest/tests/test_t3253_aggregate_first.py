"""T-3253: the research library's aggregate-first score path (backtest/research_rules.py ``aggregate`` / ``score_aggregate``, a row's
``aggregate_first: true``). A big intraday universe (an oscillator on ~200 F&O stocks' 5-minute bars, ~20 million events per row) must not keep
its events in memory or in the per-symbol parts on disk; its figures must equal the event path's.

Fails on the old code: no aggregate path (every row kept every event, in memory and in its per-symbol parts)."""
from __future__ import annotations

import json
import random
from datetime import date, timedelta

import pytest

from backtest import research_rules as rr
from test_t3231_research_rules import FakeData, _bars, _registry, _row, SESSION  # noqa: F401 - registers the toy detector

MARKET = {}


def _trades(n=600, seed=11) -> list[dict]:
    rng = random.Random(seed)
    first = date(2018, 1, 1)
    out = []
    for i in range(n):
        day = (first + timedelta(days=rng.randrange(0, 1200))).isoformat()
        MARKET.setdefault(day, rng.choice(["TREND_UP", "RANGE", "TREND_DOWN"]))
        out.append({"line": rng.choice(["5m|long|RANGE", "day|short|TREND_UP"]), "reading": rng.choice(["primary", "hold 5"]),
                    "signal_day": day, "net_pct": round(rng.gauss(0.05, 0.8), 4), "outcome": rng.choice(["TIME", "TIME", "STOP"])})
    return out


def _clean(block):
    return json.loads(json.dumps(block))


def test_the_fold_scores_exactly_as_the_event_path():
    trades = _trades()
    half_cut = "2019-08-01"
    whole = rr.aggregate(trades, half_cut, MARKET)
    # folded symbol by symbol (in two parts, through JSON as the parts on disk are) gives the same as one fold
    parts = [json.loads(json.dumps(rr.aggregate(trades[:250], half_cut, MARKET))), json.loads(json.dumps(rr.aggregate(trades[250:], half_cut, MARKET)))]
    merged = rr.merge_aggregate(rr.merge_aggregate({}, parts[0]), parts[1])
    for line in ("5m|long|RANGE", "day|short|TREND_UP"):
        for reading in ("primary", "hold 5"):
            mine = [t for t in trades if t["line"] == line and t["reading"] == reading]
            want = _clean(rr.score(mine, half_cut, MARKET))
            for got in (rr.score_aggregate(whole.get(rr._key(line, reading)), half_cut, MARKET),
                        rr.score_aggregate(merged.get(rr._key(line, reading)), half_cut, MARKET)):
                got = _clean(got)
                for block in [("all",), ("halves", "first"), ("halves", "second")] + [("years", y) for y in want["years"]] + \
                             [("market", k) for k in want["market"]]:
                    w, g = want, got
                    for k in block:
                        w, g = w[k], g[k]
                    assert g["n"] == w["n"] and g["days"] == w["days"] and g["win_pct"] == w["win_pct"], block
                    assert g["mean"] == pytest.approx(w["mean"], abs=1e-3) and g["median"] == pytest.approx(w["median"], abs=1e-3), block
                    assert (g["t"] is None) == (w["t"] is None) and (g["t"] is None or g["t"] == pytest.approx(w["t"], abs=0.011)), block
                    assert (g["se"] is None) == (w["se"] is None) and (g["se"] is None or g["se"] == pytest.approx(w["se"], abs=1e-6)), block
                assert got["outcomes"] == want["outcomes"] and set(got["years"]) == set(want["years"]) and set(got["market"]) == set(want["market"])
                assert got["halves"]["second_from"] == half_cut


def test_an_empty_line_scores_as_the_event_path():
    assert _clean(rr.score_aggregate(None, "2019-01-01", {})) == _clean(rr.score([], "2019-01-01", {}))


def test_the_median_is_the_middle_of_the_counted_values():
    assert rr._median_of({"1.0000": 1, "2.0000": 1, "3.0000": 1}) == 2.0
    assert rr._median_of({"1.0000": 2, "3.0000": 2}) == 2.0
    assert rr._median_of({"-0.5000": 3, "4.0000": 1}) == -0.5
    assert rr._median_of({}) is None


@pytest.fixture()
def data():
    bars = {s: _bars(date(2019, 1, 1), SESSION, seed=i) for i, s in enumerate(["AAA", "BBB", "NIFTY 50", "NIFTY BANK"])}
    dev = {b.session.isoformat() for b in bars["NIFTY 50"] if b.session.isoformat() < "2021-06-01"}
    return FakeData(bars, dev)


def test_an_aggregate_first_row_keeps_no_events_and_matches_the_event_rows_figures(tmp_path, data):
    from option_charges import load_costs
    costs = load_costs()
    plain, folded = (_registry(tmp_path, [_row()])["rules"][0], _registry(tmp_path, [_row(aggregate_first=True)])["rules"][0])
    market = rr.market_of([b for b in data.nifty_daily() if b.session.isoformat() in data.development])
    want = rr.development_block(plain, data, costs, market, tmp_path / "plain", "k")
    got = rr.development_block(folded, data, costs, market, tmp_path / "folded", "k")
    assert got["signals"] == want["signals"] > 0 and got["symbols"] == want["symbols"] and "aggregate-first" in got["scored"]
    for line, readings in want["lines"].items():
        for reading, block in readings.items():
            g, w = _clean(got["lines"][line][reading]), _clean(block)
            assert g["all"]["n"] == w["all"]["n"] and g["all"]["mean"] == pytest.approx(w["all"]["mean"], abs=1e-3)
            assert g["all"]["t"] == pytest.approx(w["all"]["t"], abs=0.011) and g["outcomes"] == w["outcomes"]
    for part in (tmp_path / "folded").glob("*.json"):
        body = json.loads(part.read_text(encoding="utf-8"))
        assert "events" not in body and "aggregate" in body and body["key"] == "k"
    # a second run reads the kept folds: the same figures
    again = rr.development_block(folded, data, costs, market, tmp_path / "folded", "k")
    assert _clean(again) == _clean(got)


def test_aggregate_first_must_be_true_or_false(tmp_path):
    with pytest.raises(rr.RegistryError, match="aggregate_first"):
        _registry(tmp_path, [_row(aggregate_first="yes")])
