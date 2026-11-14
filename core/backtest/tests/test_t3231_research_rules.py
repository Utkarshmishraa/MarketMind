"""T-3231: the research rule library (backtest/research_rules.py, backtest/studies/research_rules.yaml) on mocked day bars and a fixed session.

A registry row runs its detector over its universe on development and forward sessions, the result is stored and the read model serves it; the
fired-today list carries the tier; the holdout never reaches a development run and no outcome is computed before the first forward session;
adding a rule is one row; the tier has three levels and accounts for every try; tries register once per rule version; every real study's
detector answers the one contract. Fails on the old code: there was no research rule library (the module did not exist).
"""
from __future__ import annotations

import json
import sys
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from backtest import research_rules as rr

SESSION = date(2022, 3, 1)
REGISTERED = date(2022, 1, 3)
HOLDOUT_FROM = "2021-09-01"
FIXED = lambda: datetime(2022, 3, 1, 12, 0, tzinfo=timezone.utc)   # noqa: E731


def _bars(first: date, last: date, seed: int = 7) -> list:
    """Business days with a drifting random walk; the session's own bar closes above the day before's high (a signal on SESSION)."""
    rng = np.random.default_rng(seed)
    out, price, d = [], 100.0, first
    while d <= last:
        if d.weekday() < 5:
            o = price * (1 + rng.normal(0, 0.004))
            c = o * (1 + rng.normal(0.0008, 0.012))
            h, lo = max(o, c) * (1 + abs(rng.normal(0, 0.004))), min(o, c) * (1 - abs(rng.normal(0, 0.004)))
            out.append(SimpleNamespace(session=d, open=o, high=h, low=lo, close=c, volume=1000.0))
            price = c
        d += timedelta(days=1)
    last_bar, before = out[-1], out[-2]
    last_bar.close = before.high * 1.01
    last_bar.high = max(last_bar.high, last_bar.close)
    return out


# the toy rule: a close above the day before's high, bought at the next open, out at that close; one neighbour reading ("wider")
def toy_rule(inp):
    out, d = [], inp.daily
    for k in range(1, len(d)):
        if d[k].close > d[k - 1].high and inp.scored(d[k].session):
            for reading in ("primary", "wider"):
                if not inp.wants(reading):
                    continue
                if k + 1 >= len(d):
                    out.append(rr.event("up", reading, 1, d[k].session, None, d[k - 1].high, d[k - 1].low, None, None, "OPEN"))
                    continue
                g = (d[k + 1].close / d[k + 1].open - 1) * 100
                out.append(rr.event("up", reading, 1, d[k].session, d[k + 1].session, d[k - 1].high, d[k - 1].low, None, g, "TIME", d[k + 1].open,
                                    d[k + 1].close))
    return out


toy_rule.tries = [("up", "primary"), ("up", "wider")]
SEEN: list = []


def spy_rule(inp):
    SEEN.append(inp)
    return toy_rule(inp)


spy_rule.tries = toy_rule.tries
TOY = types.ModuleType("t3231_toy")
TOY.__file__ = __file__
TOY.toy_rule, TOY.spy_rule = toy_rule, spy_rule
sys.modules["t3231_toy"] = TOY


class FakeData(rr.Data):
    def __init__(self, bars: dict, development: set[str], holdout_from: str = HOLDOUT_FROM) -> None:
        super().__init__(None, {"development": development, "holdout_from": holdout_from}, None, Path("."))
        self.bars = bars

    def symbols(self, universe):
        return {"FNO_STOCKS": ["AAA", "BBB"], "NIFTY": ["NIFTY 50"], "BANKNIFTY": ["NIFTY BANK"]}[universe]

    def daily(self, symbol):
        return self.bars[symbol]

    def nifty_daily(self):
        return self.bars["NIFTY 50"]


@pytest.fixture()
def data():
    bars = {s: _bars(date(2019, 1, 1), SESSION, seed=i) for i, s in enumerate(["AAA", "BBB", "NIFTY 50", "NIFTY BANK"])}
    dev = {b.session.isoformat() for b in bars["NIFTY 50"] if b.session.isoformat() < "2021-06-01"}
    return FakeData(bars, dev)


def _row(name="TOY_BREAK", detector="t3231_toy:toy_rule", **kw) -> dict:
    return {"name": name, "title": "Toy break of the day before's high", "ticket": "T-TEST", "source": "test", "preregistration": None,
            "detector": detector, "universe": ["FNO_STOCKS", "NIFTY"], "timeframe": "day", "sides": "long", "costs": "futures",
            "registered": REGISTERED.isoformat(), "warmup_sessions": 5, "status": "NOT CERTIFIED", **kw}


def _registry(tmp_path: Path, rows: list[dict]) -> dict:
    path = tmp_path / "research_rules.yaml"
    path.write_text(json.dumps({"schema": rr.SCHEMA, "night": {"max_minutes": 45}, "rules": rows}), encoding="utf-8")   # JSON is YAML
    return rr.load_registry(path)


def _night(tmp_path, data, registry):
    from option_charges import load_costs
    out = tmp_path / "root" / rr.OUT
    return rr.night(SESSION, data, registry=registry, costs=load_costs(), out=out, ledger=tmp_path / "trials.jsonl", now=FIXED), out


def test_the_real_registry_holds_todays_rules_and_every_detector_answers_the_contract():
    reg = rr.load_registry()
    names = {r["name"] for r in reg["rules"]}
    assert {"ORB_GROWW_NIFTY", "FLAG_POLE", "CUP_HANDLE", "DOUBLE_TOP_BOTTOM", "TREND_PULLBACK"} <= names
    for row in reg["rules"]:
        assert row["status"] == "NOT CERTIFIED"
        tries = rr.declared_tries(row)
        assert tries and all(reading for _, reading in tries) and any(reading == "primary" for _, reading in tries), row["name"]
        assert len(rr.rule_version(row)) == 12
    orb = next(r for r in reg["rules"] if r["name"] == "ORB_GROWW_NIFTY")
    assert orb["nearest_class"] == "S5_ORB"          # relates to the strategies.yaml class, no second ORB class


@pytest.mark.parametrize("change, words", [({"status": "CERTIFIED"}, "status must be"), ({"universe": ["MIDCAP"]}, "universe"),
                                            ({"preregistration": "no_such_file.json"}, "not found"), ({"nearest_class": "S9_NONE"}, "not a strategies"),
                                            ({"warmup_sessions": -1}, "warmup"), ({"detector": "no_colon"}, "module:function")])
def test_a_bad_row_is_refused_by_name(tmp_path, change, words):
    with pytest.raises(rr.RegistryError, match=words):
        _registry(tmp_path, [_row(**change)])


def test_a_registry_row_runs_is_stored_and_the_read_model_shows_it(tmp_path, data):
    body, out = _night(tmp_path, data, _registry(tmp_path, [_row()]))
    stored = json.loads((out / "latest.json").read_text(encoding="utf-8"))
    rule = stored["rules"][0]
    assert rule["state"] == "OK" and rule["status"] == "NOT CERTIFIED" and rule["development"]["symbols"] == 3
    primary = rule["development"]["lines"]["up"]["primary"]
    assert primary["all"]["n"] > 30 and set(primary["halves"]) >= {"first", "second"} and primary["years"] and primary["market"]
    assert set(primary["market"]) <= {"TREND_UP", "RANGE", "TREND_DOWN", "unknown"}
    view = rr.view(tmp_path / "root")
    assert view["state"] == "OK" and view["session"] == SESSION.isoformat() and view["status"] == "NOT CERTIFIED"
    t = view["rules"][0]["tiers"]["up"]
    assert t["tier"] in rr.TIERS and t["primary"]["n"] == primary["all"]["n"] and "t" in t["primary"] and "mean" in t["primary"]
    assert "never" in view["orders"]


def test_unrun_library_reads_unavailable(tmp_path):
    assert rr.view(tmp_path)["state"] == "UNAVAILABLE"


def test_the_fired_today_list_names_symbol_side_level_and_tier(tmp_path, data):
    body, out = _night(tmp_path, data, _registry(tmp_path, [_row()]))
    fired = json.loads((out / "fired" / f"{SESSION.isoformat()}.json").read_text(encoding="utf-8"))["fired"]
    assert {f["symbol"] for f in fired} == {"AAA", "BBB", "NIFTY 50"}     # every universe name's session bar breaks the day before's high
    for f in fired:
        assert f["label"] == "RESEARCH" and f["side"] == "long" and f["signal_day"] == SESSION.isoformat() and f["outcome"] == "OPEN"
        assert f["level"] is not None and f["tier"] in rr.TIERS and "n" in f and "mean_net_pct" in f and "t" in f
        assert f["rule"] == "TOY_BREAK"
    assert body["fired"] == fired


def test_the_holdout_never_reaches_the_detector_and_no_outcome_before_the_forward_start(tmp_path, data):
    SEEN.clear()
    _night(tmp_path, data, _registry(tmp_path, [_row(detector="t3231_toy:spy_rule")]))
    dev = [i for i in SEEN if i.readings == "all"]
    fwd = [i for i in SEEN if i.readings == "primary"]
    assert dev and fwd
    for inp in dev:
        assert inp.first_signal is None and all(b.session.isoformat() < HOLDOUT_FROM and b.session.isoformat() in data.development for b in inp.daily)
    for inp in fwd:
        assert inp.first_signal > REGISTERED and inp.daily[-1].session == SESSION
        before = [b for b in inp.daily if b.session < inp.first_signal]
        assert len(before) == 5                    # the row's warmup_sessions: look-back only
    events = [e for inp in fwd for e in toy_rule(inp)]
    assert events and min(e["signal_day"] for e in events) >= fwd[0].first_signal.isoformat()


def test_a_development_set_reaching_the_holdout_is_refused(tmp_path, data):
    data.development = data.development | {"2021-10-01"}
    with pytest.raises(rr.HoldoutReadError):
        _night(tmp_path, data, _registry(tmp_path, [_row()]))


def test_adding_a_rule_is_one_row(tmp_path, data):
    one, _ = _night(tmp_path / "a", data, _registry(tmp_path, [_row()]))
    two, _ = _night(tmp_path / "b", data, _registry(tmp_path, [_row(), _row(name="TOY_BREAK_INDEX", universe=["BANKNIFTY"])]))
    assert [r["name"] for r in two["rules"]] == ["TOY_BREAK", "TOY_BREAK_INDEX"]
    added = next(r for r in two["rules"] if r["name"] == "TOY_BREAK_INDEX")
    assert added["state"] == "OK" and added["development"]["symbols"] == 1 and added["tiers"]["up"]["tier"] in rr.TIERS
    assert two["tries_counted"] == one["tries_counted"] + 3       # the new row's 2 development tries and its 1 forward try


def test_tries_register_once_per_rule_version_and_development_is_reused(tmp_path, data):
    registry = _registry(tmp_path, [_row()])
    first, out = _night(tmp_path, data, registry)
    rows = (tmp_path / "trials.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 3 and all(json.loads(r)["source"] == "RESEARCH_RULE" for r in rows)
    second, _ = _night(tmp_path, data, registry)
    assert (tmp_path / "trials.jsonl").read_text(encoding="utf-8").splitlines() == rows
    assert second["rules"][0]["development_reused"] is True and first["rules"][0]["development_reused"] is False
    changed = _registry(tmp_path, [_row(warmup_sessions=6)])           # a changed rule is a new version: new tries
    _night(tmp_path, data, changed)
    assert len((tmp_path / "trials.jsonl").read_text(encoding="utf-8").splitlines()) == 6


def _block(n, mean, t, h1=0.1, h2=0.1):
    return {"all": {"n": n, "mean": mean, "t": t}, "halves": {"first": {"n": n // 2, "mean": h1}, "second": {"n": n // 2, "mean": h2}}}


def test_the_tier_has_three_levels_and_walk_forward_lowers_it():
    good = [{"n": 50, "mean": 0.1}] * 3
    proof = {"deflated Sharpe>=0.95": True, "out-of-sample": True, "net>=1.5x traded cost": True}
    assert rr.tier_of(_block(200, 0.2, 3.4), good, None, 0.01, None, proof)["tier"] == rr.PROVEN
    small = rr.tier_of(_block(200, 0.2, 2.3), good[:2] + [{"n": 50, "mean": -0.1}], 0.4, 0.05, None)
    assert small["tier"] == rr.SMALL_EDGE and small["reasons"]
    assert rr.tier_of(_block(200, 0.2, 3.4), good, 0.01, 0.05, None)["tier"] == rr.SMALL_EDGE        # T-3433: no proof checks, no PROVEN
    assert rr.tier_of(_block(200, 0.2, 3.4), good, 0.01, 0.05, None, {**proof, "out-of-sample": False})["tier"] == rr.SMALL_EDGE
    assert rr.tier_of(_block(200, 0.2, 2.3, h2=-0.1), good, 0.4, 0.05, None)["tier"] == rr.NO_EDGE   # one half negative
    assert rr.tier_of(_block(20, 0.2, 2.3), good, 0.4, 0.05, None)["tier"] == rr.NO_EDGE             # too few trades
    assert rr.tier_of(_block(200, 0.2, 2.3), [], 0.4, 0.05, None)["tier"] == rr.NO_EDGE              # no neighbour to agree
    lowered = rr.tier_of(_block(200, 0.2, 3.4), good, None, 0.01, {"all": {"n": 40, "mean": -0.05}}, proof)
    assert lowered["tier"] == rr.SMALL_EDGE and any("forward" in r for r in lowered["reasons"])


def test_holm_over_every_try_is_a_label_and_proven_needs_out_of_sample():
    """T-3433 C1: Holm over every counted try is shown, never a check; PROVEN needs the forward confirmation the development alone lacks."""
    result = {"name": "R", "development": {"lines": {"up": {"primary": _block(400, 0.2, 3.2), "wider": _block(400, 0.2, 3.0)}}}, "forward": {}}
    few, many = json.loads(json.dumps(result)), json.loads(json.dumps(result))
    rr.tiers([few], 1)
    rr.tiers([many], 5000)
    assert few["tiers"]["up"]["tier"] == many["tiers"]["up"]["tier"] == rr.SMALL_EDGE
    assert many["tiers"]["up"]["holm_p"] > few["tiers"]["up"]["holm_p"]
    assert "not out-of-sample t>=2 over 365+ days" in few["tiers"]["up"]["reasons"]


def test_backtest_tuning_read_carries_the_library(tmp_path, data, monkeypatch):
    """GET /api/ideas/research-loop's research_rules block is the library's view of the replay data root (ideas/research_loop.py)."""
    from ideas import research_loop
    _night(tmp_path, data, _registry(tmp_path, [_row()]))
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path / "root"))
    block = research_loop._research_rules()
    assert block["state"] == "OK" and block["rules"][0]["name"] == "TOY_BREAK" and block["fired"]
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path / "empty"))
    assert research_loop._research_rules()["state"] == "UNAVAILABLE"


def _walk(n=700, seed=3):
    bars = _bars(date(2021, 1, 1), date(2021, 1, 1) + timedelta(days=int(n * 1.45)), seed)
    return bars


@pytest.mark.parametrize("name", ["FLAG_POLE", "CUP_HANDLE", "DOUBLE_TOP_BOTTOM", "TREND_PULLBACK"])
def test_every_day_rule_detector_returns_contract_events(name):
    row = next(r for r in rr.load_registry()["rules"] if r["name"] == name)
    fn = rr.detector(row)
    bars = _walk()
    allowed = {line for line, _ in rr.declared_tries(row)}
    readings = {reading for _, reading in rr.declared_tries(row)}
    for inp in (rr.RuleInput("AAA", bars, params=row["params"]), rr.RuleInput("AAA", bars, first_signal=bars[-60].session, readings="primary",
                                                                                  params=row["params"])):
        for ev in fn(inp):
            assert ev["line"] in allowed and ev["reading"] in readings and ev["side"] in (1, -1)
            assert set(ev) >= {"signal_day", "entry_day", "level", "stop", "target", "gross_pct", "outcome"}
            assert (ev["gross_pct"] is None) == (ev["outcome"] == "OPEN")
            if inp.readings == "primary":
                assert ev["reading"] == "primary" and ev["signal_day"] >= inp.first_signal.isoformat()


def test_the_orb_detector_scores_their_rules_on_regular_sessions():
    import shared.session
    from shared.contracts.session_date import IST
    sched = shared.session.load()
    day = date(2024, 3, 5)                                   # a regular Tuesday session
    open_at = datetime.combine(day, sched.open_time(day, "CM_NONCAS", any_day=True), IST)
    close_at = datetime.combine(day, sched.close_time(day, "CM_NONCAS", any_day=True), IST)
    bars, t, px = [], open_at, 22000.0
    while t < close_at:
        k = len(bars)
        step = 6.0 if 3 <= k < 20 else 0.0                    # a quiet range for 15 minutes, then a rise that never looks back
        bars.append(SimpleNamespace(ts=t, session=day, open=px, high=px + step + 1, low=px - 1, close=px + step, volume=0))
        px += step
        t += timedelta(minutes=5)
    row = next(r for r in rr.load_registry()["rules"] if r["name"] == "ORB_GROWW_NIFTY")
    events = rr.detector(row)(rr.RuleInput("NIFTY 50", [], {day: bars}, 5, None, "primary", {}, sched))
    lines = {e["line"] for e in events}
    assert "BREAKOUT|5" in lines and "BREAKOUT|15" in lines
    br = next(e for e in events if e["line"] == "BREAKOUT|15")
    assert br["side"] == 1 and br["outcome"] == "TIME" and br["gross_pct"] > 0 and br["signal_day"] == day.isoformat()
