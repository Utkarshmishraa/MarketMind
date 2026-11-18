"""T-3634: the research library scores every registered line within a week (backtest/research/night_work.py, research_rules.night).

13 Nov live run: 90.19 of 90 minutes, 35 of 1,335 lines scored. The night ran rule by rule on one CPU and every rule read every symbol's bars
again; nothing spread the heavy rules. These tests run on mocked bars with a fixed session. Fails on the old code: a symbol's bars were read
once per rule and step (here 3 rules: 9+ reads), there was no schedule, no per-rule minutes, no longer budget before a day with no session,
and no parallel workers (``backtest.research.night_work`` did not exist).
"""
from __future__ import annotations

import json
import sys
import types
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from backtest import research_rules as rr
from backtest.research import night_work as nw

SESSION = date(2022, 3, 1)
REGISTERED = date(2022, 1, 3)
FIXED = lambda: datetime(2022, 3, 1, 12, 0, tzinfo=timezone.utc)   # noqa: E731


def _bars(first: date, last: date, seed: int) -> list:
    rng = np.random.default_rng(seed)
    out, price, d = [], 100.0, first
    while d <= last:
        if d.weekday() < 5:
            o = price * (1 + rng.normal(0, 0.004))
            c = o * (1 + rng.normal(0.0008, 0.012))
            out.append(SimpleNamespace(session=d, open=o, high=max(o, c) * 1.003, low=min(o, c) * 0.997, close=c, volume=1000.0))
            price = c
        d += timedelta(days=1)
    return out


def toy_rule(inp):
    """A close above the day before's high, bought at the next open, out at that close; one neighbour reading."""
    out, d = [], inp.daily
    for k in range(1, len(d) - 1):
        if d[k].close > d[k - 1].high and inp.scored(d[k].session):
            for reading in ("primary", "wider"):
                if inp.wants(reading):
                    g = (d[k + 1].close / d[k + 1].open - 1) * 100
                    out.append(rr.event("up", reading, 1, d[k].session, d[k + 1].session, d[k - 1].high, d[k - 1].low, None, g, "TIME",
                                        d[k + 1].open, d[k + 1].close))
    return out


toy_rule.tries = [("up", "primary"), ("up", "wider")]
TOY = types.ModuleType("t3634_toy")
TOY.__file__ = __file__
TOY.toy_rule = toy_rule
sys.modules["t3634_toy"] = TOY


class CountingCache:
    """The bar cache: counts every read of a symbol's series (what the night costs)."""

    def __init__(self, bars: dict) -> None:
        self.bars_of, self.reads = bars, Counter()

    def daily(self, symbol):
        self.reads[symbol] += 1
        return self.bars_of[symbol]


class StockData(rr.Data):
    """The real Data read path (``Data.daily`` through the cache) on mocked bars; only the universe is fixed."""

    def symbols(self, universe):
        return {"FNO_STOCKS": ["AAA", "BBB"], "NIFTY": ["NIFTY 50"], "BANKNIFTY": ["NIFTY BANK"]}[universe]


@pytest.fixture()
def data():
    bars = {s: _bars(date(2019, 1, 1), SESSION, seed=i) for i, s in enumerate(["AAA", "BBB", "NIFTY 50", "NIFTY BANK"])}
    dev = {b.session.isoformat() for b in bars["NIFTY 50"] if b.session.isoformat() < "2021-06-01"}
    return StockData(CountingCache(bars), {"development": dev, "holdout_from": "2021-09-01"}, None, Path("."))


def _row(name, **kw) -> dict:
    return {"name": name, "title": name, "ticket": "T-TEST", "source": "test", "preregistration": None, "detector": "t3634_toy:toy_rule",
            "universe": ["FNO_STOCKS", "NIFTY"], "timeframe": "day", "sides": "long", "costs": "futures", "registered": REGISTERED.isoformat(),
            "warmup_sessions": 5, "status": "NOT CERTIFIED", **kw}


def _registry(tmp_path: Path, rows: list[dict], **night) -> dict:
    path = tmp_path / "research_rules.yaml"
    path.write_text(json.dumps({"schema": rr.SCHEMA, "night": {"max_minutes": 45, **night}, "rules": rows}), encoding="utf-8")
    return rr.load_registry(path)


def _night(out_root: Path, data, registry, session=SESSION):
    from option_charges import load_costs
    out = out_root / rr.OUT
    return rr.night(session, data, registry=registry, costs=load_costs(), out=out, ledger=out_root / "trials.jsonl", now=FIXED,
                    try_sources={}), out


def _strip(body: dict) -> list:
    return [{k: r.get(k) for k in ("name", "state", "development", "forward", "tiers")} for r in body["rules"]]


def test_each_symbols_bars_are_read_once_a_step_across_every_rule(tmp_path, data):
    """Old code: every rule read every symbol again for its development, warm-up, forward and digest (3 rules here: 12+ reads a stock).
    Now a stock is read once a step (digest, forward, development) however many rules read it, and NIFTY once a night."""
    rows = [_row("A_RULE"), _row("B_RULE", params={"x": 1}), _row("C_RULE", params={"x": 2})]
    body, _ = _night(tmp_path, data, _registry(tmp_path, rows))
    assert [r["state"] for r in body["rules"]] == ["OK", "OK", "OK"]
    assert data.cache.reads["AAA"] <= 3 and data.cache.reads["BBB"] <= 3, data.cache.reads
    assert data.cache.reads["NIFTY 50"] == 1, data.cache.reads


def test_an_unchanged_rule_never_reruns_its_development_and_a_second_night_reads_no_development(tmp_path, data):
    rows = [_row("A_RULE")]
    registry = _registry(tmp_path, rows)
    first, out = _night(tmp_path, data, registry)
    assert first["rules"][0]["development_reused"] is False
    data.cache.reads.clear()
    second, _ = _night(tmp_path, data, registry, SESSION)
    assert second["rules"][0]["development_reused"] is True
    assert second["work"]["schedule"]["rules_pending"] == 0
    assert second["work"]["minutes_by_rule"]["A_RULE"]["development"] == 0
    assert data.cache.reads["AAA"] == 1, "the forward step only: the digest is memoised, the development cached"


def test_the_heaviest_rule_is_spread_to_a_later_night_and_the_others_are_scored_tonight(tmp_path, data):
    """Old code: a heavy rule's development took the night and the rows behind it waited (T-3442: 119 of 123 waiting). Now each rule's
    measured cost places it: the heavy one is scheduled for a later night, the others score tonight; the whole-search FDR still counts
    every registered line (m), the waiting rule's too."""
    rows = [_row("HEAVY_1"), _row("HEAVY_2", params={"x": 3}), _row("LIGHT_1", params={"x": 1}), _row("LIGHT_2", params={"x": 2})]
    out = tmp_path / rr.OUT
    a_night = (45 - 6) * 60   # one worker, the 45-minute test budget less the whole-search reserve
    rr._write_json(out / "dev" / nw.COSTS_FILE, {"rules": {"HEAVY_1": {"symbol_seconds": 0.25 * a_night}, "HEAVY_2": {"symbol_seconds": 0.24 * a_night},
                                                          "LIGHT_1": {"symbol_seconds": 0.01}, "LIGHT_2": {"symbol_seconds": 0.01}}})
    body, _ = _night(tmp_path, data, _registry(tmp_path, rows, workers=1))
    state = {r["name"]: r["state"] for r in body["rules"]}
    assert state == {"HEAVY_1": "OK", "HEAVY_2": "WAITING_BUDGET", "LIGHT_1": "OK", "LIGHT_2": "OK"}
    later = next(r for r in body["rules"] if r["name"] == "HEAVY_2")
    assert "scheduled for night 2" in later["reason"]
    assert not (out / "dev" / "HEAVY_2").exists(), "nothing of the second heavy rule ran tonight"
    assert body["search_correction"]["fdr"]["m"] == len(rr.registered_primary_lines(_registry(tmp_path, rows))) == 4
    assert body["work"]["schedule"]["rules_pending"] == 4 and body["work"]["schedule"]["nights_to_full_coverage"] == 2


def test_a_cut_night_keeps_its_symbols_and_the_next_night_runs_only_the_rest(tmp_path, data, monkeypatch):
    rows = [_row("A_RULE")]
    registry = _registry(tmp_path, rows)
    real = nw._unit
    calls: list = []

    def cut(job):   # the budget runs out after the first symbol's development
        calls.append(job)
        if job[0] == "develop" and sum(1 for j in calls if j[0] == "develop") > 1:
            nw._CTX["deadline"] = 0.0
        return real(job)

    monkeypatch.setattr(nw, "_unit", cut)
    body, out = _night(tmp_path, data, registry)
    rule = body["rules"][0]
    assert rule["state"] == "WAITING_BUDGET" and "development 1/3" in rule["reason"]
    kept = sorted(p.name for p in (out / "dev" / "A_RULE").glob("*.json"))
    assert len(kept) == 1
    monkeypatch.setattr(nw, "_unit", real)
    calls.clear()
    developed: list = []
    real_part = rr.symbol_part
    monkeypatch.setattr(rr, "symbol_part", lambda row, d, s, *a: developed.append(s) or real_part(row, d, s, *a))
    body, _ = _night(tmp_path, data, registry)
    assert body["rules"][0]["state"] == "OK" and developed == ["BBB", "NIFTY 50"] and kept == ["AAA.json"]


def test_parallel_workers_give_the_same_figures_as_one(tmp_path, data, monkeypatch):
    # T-4058 root cause (17 Nov 2026, failed in every gate and precheck, passed alone): run_units works inline when the process
    # has another thread (fork safety), and the gate's per-test time limit (scripts/pytest_plugins/mm_test_timeout.py, T-4049)
    # runs one idle timer thread per test; so under the gate the 'parallel' night was inline. Not machine load. The timer thread
    # waits on an event and holds nothing a fork could copy locked, so it is not counted here.
    import threading
    monkeypatch.setattr(threading, "active_count",
                        lambda: sum(1 for t in threading.enumerate() if t.name != "mm-test-timeout"))
    rows = [_row("A_RULE"), _row("B_RULE", params={"x": 1}, universe=["FNO_STOCKS", "BANKNIFTY"])]
    one, _ = _night(tmp_path / "one", data, _registry(tmp_path, rows, workers=1))
    two, _ = _night(tmp_path / "two", data, _registry(tmp_path, rows, workers=2))
    assert two["work"]["workers"] == 2 and two["work"]["parallel"] is True and one["work"]["parallel"] is False
    assert _strip(two) == _strip(one)


def test_every_rule_carries_its_minutes_and_the_summary_lists_them(tmp_path, data):
    body, _ = _night(tmp_path, data, _registry(tmp_path, [_row("A_RULE"), _row("B_RULE", params={"x": 1})]))
    for r in body["rules"]:
        assert set(r["minutes"]) == {"forward", "development", "assembly"}
    work = body["work"]
    assert set(work["minutes_by_rule"]) == {"A_RULE", "B_RULE"}
    assert set(work["steps_minutes"]) == {"digests", "forward", "development"}
    assert work["schedule"]["nights_to_full_coverage"] <= nw.NIGHTS and "night" in work["schedule"]["words"]


def test_a_night_before_a_day_with_no_session_has_the_longer_budget():
    import shared.session
    sched = shared.session.load()
    night = {"max_minutes": 90, "max_minutes_off_day": 240}
    assert nw.night_minutes(date(2026, 11, 12), night, sched)[0] == 90      # Thursday: Friday is a session
    friday = nw.night_minutes(date(2026, 11, 13), night, sched)
    assert friday[0] == 240 and "2026-11-16" in friday[1]                   # Friday: no session until Monday
    assert nw.night_minutes(date(2026, 11, 13), night, sched, override=30)[0] == 30


def test_workers_come_from_the_backtest_config_and_the_container(monkeypatch):
    from backtest.core import data as bdata
    from backtest.core import incremental
    monkeypatch.setattr(incremental, "effective_cpus", lambda *a, **k: 18)
    monkeypatch.setattr(incremental, "container_memory_limit_mb", lambda: 12288.0)
    monkeypatch.setattr(bdata, "in_blackout", lambda *a, **k: False)
    config = {"parallel": {"workers": 0, "max_workers": 12, "worker_memory_mb": 768, "memory_headroom_mb": 1024}}
    assert nw.worker_total({"workers": 0}, config) == 12                       # OFF_HEAVY: 18 CPUs, 12 GB
    assert nw.worker_total({"workers": 3}, config) == 3
    assert nw.worker_total({"workers": 0}, {}) == 1                           # no backtest config (a test's data): inline


# ------------------------------------------------------------------------------------------------- the projection
# Per-symbol development CPU seconds MEASURED on the read-only copy (T-3634, 15 Nov 2026: 3 F&O stocks + NIFTY 50 + NIFTY BANK, 10 years
# of bars, old code, one CPU): 5-minute stock rules 9-21 s a symbol (EMA44_PB_FUT_BASE 21, MY_STOCK_EMA_9_20_45 13.6, MY_EMA_9_20_45 12.7,
# RETUNE 9.2), day stock rules about 1 s, index 5-minute rules 6-30 s a symbol, index day rules about 2 s. The projection takes the high
# end of each group.
MEASURED = {("stock", "5minute"): 21.0, ("stock", "day"): 1.5, ("index", "5minute"): 30.0, ("index", "day"): 2.5}
FNO_STOCKS = 220


def _library_work() -> list[tuple[str, float, bool]]:
    work = []
    for row in rr.load_registry()["rules"]:
        if row.get("unavailable"):
            continue
        stocks = FNO_STOCKS if rr.FNO_STOCKS in row["universe"] else 0
        indexes = sum(1 for u in row["universe"] if u != rr.FNO_STOCKS)
        seconds = stocks * MEASURED[("stock", row["timeframe"])] + indexes * MEASURED[("index", row["timeframe"])]
        work.append((row["name"], seconds, rr.live_alert_row(row)))
    return work


def test_the_projection_scores_every_registered_line_within_seven_nights():
    """Every registered line of the real library, at its measured cost, over the configured nights: 12 workers (OFF_HEAVY, backtest.yaml
    parallel.max_workers) and the 90-minute budget less the whole-search reserve. One worker (the old night) would need far more."""
    night = nw.settings(rr.load_registry()["night"])
    a_night = 12 * (night["max_minutes"] - night["search_minutes"]) * 60
    work = _library_work()
    sched = nw.schedule_nights(work, [a_night] * nw.NIGHTS)
    assert sched["needed"] <= nw.NIGHTS, sched["needed"]
    assert {n for names in sched["nights"] for n in names} == {n for n, _, _ in work}
    old = nw.schedule_nights(work, [(night["max_minutes"]) * 60] * nw.NIGHTS)
    assert old["needed"] > 4 * nw.NIGHTS, "one CPU, rule by rule: over a month of nights (the 13 Nov finding)"


def test_live_rows_go_first_and_the_heaviest_rules_are_spread():
    work = [("LIVE", 50.0, True), ("BIG_1", 90.0, False), ("BIG_2", 80.0, False), ("SMALL", 10.0, False)]
    sched = nw.schedule_nights(work, [100.0, 100.0, 100.0])
    assert sched["first"]["LIVE"] == 0
    assert sched["first"]["BIG_1"] != sched["first"]["BIG_2"], "two heavy rules never share a night they cannot both fit"
    assert sched["needed"] == 3 and sum(len(n) for n in sched["nights"]) == 4
    huge = nw.schedule_nights([("HUGE", 250.0, False)], [100.0])
    assert huge["nights"][:3] == [["HUGE"], ["HUGE"], ["HUGE"]] and huge["needed"] == 3   # its symbols carry over nights
