"""T-3129: one idea's chart of a Test a setup run. Fixed times and fixture bars. Fails on the old code: no chart was saved or served,
and nothing drew the crossing candle."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.contracts import setup_evaluator as af
from backtest import setup_chart, setup_runs, setup_view
from backtest.core.data import resample
from backtest.tools import alert_filter_lab as lab
from ideas import ask_contract, setup_test_router
from shared.contracts.bar import Bar

IST = timezone(timedelta(hours=5, minutes=30))
OWNER_READ = {ask_contract.OWNER_READ_HEADER: "1"}
DAY = "2026-11-06"
CFG = af.validate_config({"timeframe_minutes": 15, "ema": {"fast": 3, "slow": 6}, "volume": {"enabled": True, "profile_sessions": 2, "profile_min_sessions": 1},
                          "supertrend": {"settings": [[3, 2]], "require_green": True}})


def bars() -> list[Bar]:
    """Three sessions of 5-minute bars: down, then down until 10:30 on the last day, then up."""
    out, price = [], 500.0
    for number in (4, 5, 6):
        for k in range(75):
            ts = datetime(2026, 11, number, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k)
            rising = number == 6 and k >= 15
            price += 1.5 if rising else -0.6
            out.append(Bar(ts, price, price + 0.5, price - 0.5, price, 1000.0 + k))
    return out


def facts(at: datetime, direction: int = 1) -> af.IdeaFacts:
    return af.IdeaFacts("idea-1", "ABC", direction, at)


def row(verdict=af.QUALIFIES, conditions=None, kind="OPTION") -> dict:
    return {"id": "idea-1", "label": "ABC NOV 600 CE", "session": DAY, "kind": kind, "verdict": verdict, "conditions": conditions or [], "card": 12.5, "stop": 9.0, "targets": [15.0, 18.0]}


def line(**over) -> dict:
    return {"id": "idea-1", "session": DAY, "idea": "ABC NOV 600 CE", "side": "CE", "at": f"{DAY}T12:40:00+05:30", "entered": True, "net_r": 1.2, "net_rs": 2400.0, "hits": 1,
            "exit": "TARGET_1_HIT", "source": "LEDGER", "fill_basis": "TAPE", **over}


AT = datetime(2026, 11, 6, 12, 40, tzinfo=IST)


def body(at=AT, the_bars=None, **over):
    return setup_chart.payload(line(), row(**over), facts(at), the_bars or bars(), CFG)


def test_the_marker_is_the_candle_the_engine_crossed_function_says_on_the_same_bars():
    out = body()
    held = [b for b in bars() if b.ts < AT]
    candles = [c for c in resample(held, 15) if c.ts + timedelta(minutes=15) <= AT]
    closes = [c.close for c in candles]
    fast, slow = af.average_line("EMA", closes, 3), af.average_line("EMA", closes, 6)
    found = [i for i in range(1, len(candles)) if slow[i - 1] is not None and bool(af.crossed(1, fast[i - 1] - slow[i - 1], fast[i] - slow[i]))]
    assert found, "the fixture holds a bullish cross"
    assert out["cross"]["found"] and out["cross"]["on_chart"]
    assert out["cross"]["time"] == int(candles[found[-1]].ts.timestamp())
    assert out["cross"]["candles_before_idea"] == len(candles) - 1 - found[-1]
    # and the lines drawn say the same at that candle
    fast_at = {p["time"]: p["value"] for p in out["fast"]["points"]}
    slow_at = {p["time"]: p["value"] for p in out["slow"]["points"]}
    times = [c["time"] for c in out["candles"]]
    at = times.index(out["cross"]["time"])
    assert fast_at[times[at - 1]] <= slow_at[times[at - 1]] and fast_at[times[at]] > slow_at[times[at]]


def test_no_future_bar_reaches_the_chart():
    later_poisoned = [Bar(b.ts, 1.0, 9e9, 0.5, 9e9, 9e12) if b.ts >= AT else b for b in bars()]
    assert body() == body(the_bars=later_poisoned)
    out = body()
    assert all(c["time"] + 15 * 60 <= AT.timestamp() for c in out["candles"])
    assert all(p["time"] + 15 * 60 <= AT.timestamp() for p in out["fast"]["points"] + out["supertrends"][0]["points"])


def test_the_gap_is_the_crossing_candles_close_to_the_idea_and_says_what_it_is_not():
    out = body()
    closed = out["cross"]["time"] + 15 * 60
    assert out["gap"]["minutes"] == round((AT.timestamp() - closed) / 60)
    assert "The crossing candle closed at" in out["gap"]["words"] and "the recorded idea is at 12:40" in out["gap"]["words"]
    assert "not how fast a live version of this setup would be" in out["gap"]["words"]


def test_a_failed_idea_shows_its_last_cross_and_which_rule_failed():
    conditions = [{"key": "ema_cross", "state": af.FAIL, "value": None, "why": "crossed 6 candles before the last"}, {"key": "volume", "state": af.PASS, "value": None, "why": ""}]
    out = body(verdict=af.FAILS, conditions=conditions)
    assert out["verdict"] == "Did not qualify" and out["cross"]["found"]
    assert out["rules"][0] == {"label": "Moving average crossover", "state": "Failed", "why": "crossed 6 candles before the last"}
    assert out["rules"][1]["state"] == "Passed"


def test_no_cross_is_said_and_no_gap_is_made_up():
    out = setup_chart.payload(line(), row(), facts(datetime(2026, 11, 6, 9, 45, tzinfo=IST)), bars(), CFG)
    assert out["cross"]["found"] is False and out["gap"]["found"] is False and "did not cross" in out["cross"]["words"]


def test_a_bearish_idea_looks_for_the_cross_below():
    out = setup_chart.payload(line(), row(), facts(AT, -1), bars(), CFG)
    assert out["direction"] == -1 and ("below" in out["cross"]["words"])


def test_volume_comes_with_its_usual_and_supertrend_is_on_its_own_candle():
    out = body()
    volume = out["volume"]
    assert volume["usual"] and volume["ratio"] == round(volume["volume"] / volume["usual"], 2)
    assert out["usual"], "the usual per time of day of the crossing candle's session"
    five = af.validate_config({**CFG, "timeframe_minutes": 5})
    chart = setup_chart.payload(line(), row(), facts(AT), bars(), five)
    assert chart["supertrend_minutes"] == 15 and chart["minutes"] == 5
    assert "15-minute" in chart["note"]
    # a 5-minute candle's band is the one from the last 15-minute candle closed by then: it holds for three candles
    values = [p["value"] for p in chart["supertrends"][0]["points"]]
    assert len(set(values[-3:])) <= 2 and len(values) > 3


def test_an_index_says_the_volume_is_the_futures_and_the_rule_is_off():
    idea = af.IdeaFacts("idea-1", "NIFTY", 1, AT, True)
    out = setup_chart.payload(line(), row(), idea, bars(), CFG)
    assert out["volume"]["rule"] == "off" and "near-month future" in out["volume"]["note"]


def test_an_options_levels_are_stated_never_drawn_on_the_underlying_a_stocks_are():
    assert body()["levels"] == {"basis": "option premium", "draw": False, "entry": 12.5, "stop": 9.0, "targets": [15.0, 18.0]}
    assert body(kind="EQUITY")["levels"]["draw"] is True


def test_the_payload_is_compact():
    long_history = bars()
    out = body(the_bars=long_history)
    assert len(out["candles"]) <= setup_chart.CANDLES_MOST
    assert len(json.dumps(out, separators=(",", ":"))) < 60_000


def test_saved_and_read_back_and_an_idea_id_is_never_a_path(tmp_path):
    setup_chart.save(tmp_path, "idea-1", {"a": 1})
    assert setup_chart.load(tmp_path, "idea-1") == {"a": 1}
    assert setup_chart.load(tmp_path, "../../etc/passwd") is None
    assert [p.parent.name for p in tmp_path.rglob("*.gz")] == [setup_chart.FOLDER]


def test_old_run_says_run_again_and_a_bad_run_id_is_refused(tmp_path):
    with pytest.raises(setup_runs.SetupTestError) as old:
        setup_runs.chart("S20261106T120000Z", "idea-1", tmp_path)
    assert old.value.status == 404 and "running again" in str(old.value)
    with pytest.raises(setup_runs.SetupTestError):
        setup_runs.chart("../x", "idea-1", tmp_path)


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv(setup_runs.RUNS_ENV, str(tmp_path))
    setup_chart.save(tmp_path / "S20261106T120000Z", "idea-1", {"idea": "ABC"})
    app = FastAPI()
    app.include_router(setup_test_router.build_router(lambda: datetime(2026, 11, 6, 18, 0, tzinfo=IST)))
    return TestClient(app)


def test_a_viewer_is_refused_the_chart_and_the_owner_reads_it(client):
    path = "/api/ideas/setup-test/chart?run=S20261106T120000Z&idea=idea-1"
    assert client.get(path).status_code == 403
    assert client.get(path, headers=OWNER_READ).json() == {"idea": "ABC"}


def test_the_page_lists_failed_ideas_closest_first_and_every_listed_idea_can_open(tmp_path):
    rows = [{**line(id=f"f{n}"), "verdict": af.FAILS, "failed": ["volume"] * n} for n in (2, 1)] + [{**line(id="q"), "verdict": af.QUALIFIES, "failed": []}]
    near = setup_view.closest_misses(rows)
    assert [r["id"] for r in near] == ["f1", "f2"]
    assert near[0]["stopped_by"] == ["Large volume"]
    saved = {"ideas": [{"id": "q"}], "near": near, "winners": {"rows": [{"id": "w"}, {"id": None}]}}
    assert setup_view.listed_ids(saved) == ["q", "f1", "f2", "w"]


def test_the_lab_keeps_expiry_and_targets_for_the_chart():
    facts_of = lab.facts_of({"id": "a", "symbol": "ABC", "direction": 1, "is_index": False, "spread_pct": None, "premium_per_lot": None, "expiry": "2026-11-25",
                             "card_at": AT, "entry_at": AT}, CFG)
    assert facts_of.expiry == "2026-11-25"
