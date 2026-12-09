"""T-3291 regime router (owner 10 Nov 2026: "the system knows when to trade, which rule to use, and when to stay out").
Fixed instants, synthetic NIFTY bars and mocked quotes; every price is SIMULATED. Fails on the code before the router
(no qualify.route / regime_of / refused_by_regime, no ``regime`` check: one rule for every market).

* the config's by_regime gives each regime its rule: uptrend 3 of 4 ADX 20 DI gap 10; owner 16 Nov 2026: sideways the
  same 3 of 4 ADX 20 (was 4 of 5 with Fisher) and downtrend 3 of 4 ADX 20 DI gap 10 (was off); a regime set off still
  refuses; a missing by_regime keeps the single rule; a bad block fails closed;
* NIFTY's regime comes from the backtest's live classifier on CLOSED 5-minute bars only: a later bar changed (even the
  one forming at the trigger close) changes neither the label nor its inputs;
* in the runner: an uptrend and a sideways market each judge with their own rule, a downtrend is REFUSED ``regime``
  with the owner's words, unknown (no NIFTY bars) fails closed; every log row carries the regime, the classifier's
  inputs, the rule's name and version, the result and the refusal reason; no quote is read and no Desk row is made for
  a refused trigger.
"""
from __future__ import annotations

import asyncio
import itertools
import json
from datetime import date, timedelta

import pytest

import shared.session
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import qualify, record, runner
from ideas.ideas.option_lane.types import LaneDeps
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.tests.lane_baseline import baseline_only

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
EXPIRY = date(2026, 11, 24)
ROOT, TOKEN, NIFTY = "RELIANCE", 7, 99
CHAIN = {ROOT: [Contract(f"{ROOT}26NOV{k}CE", 700 + i, ROOT, EXPIRY, float(k), "CE", 500, 0.05, "NFO")
                for i, k in enumerate(range(1460, 1560, 20))]}


OLD_RULES = {"sideways": {"components": ["adx", "breakout", "ema", "market"], "min_agree": 3, "adx_min": 20, "min_di_gap": 0},
             "downtrend": {"components": ["adx", "breakout", "ema", "market"], "min_agree": 3, "adx_min": 20, "min_di_gap": 10}}


def all_regimes_on(p: dict | None = None) -> dict:
    """The shipped params with sideways and downtrend given the rules of 16 Nov 2026 again: the shipped file has them OFF since
    9 Dec 2026 (ideas.yaml by_regime), these tests exercise the router's rules, not the shipped choice."""
    p = p or load_params()
    q = p["option_lane"]["qualification"]
    return {**p, "option_lane": {**p["option_lane"], "qualification": {**q, "by_regime": {**q["by_regime"], **OLD_RULES}}}}


def _cfg() -> dict:
    return qualify.settings(all_regimes_on())


def _downtrend_off() -> dict:
    """The shipped params with the router's downtrend set off (the switch still exists; owner 16 Nov 2026 set it on)."""
    p = all_regimes_on()
    q = p["option_lane"]["qualification"]
    return {**p, "option_lane": {**p["option_lane"],
                                 "qualification": {**q, "by_regime": {**q["by_regime"], "downtrend": "off"}}}}


def _sessions(n: int) -> list[date]:
    out, day = [], DAY
    while len(out) < n:
        if shared.session.may_be_session(day) and shared.session.session_open_at(day) is not None:
            out.append(day)
        day -= timedelta(days=1)
    return sorted(out)


def _five(step: float) -> list[Bar]:
    """NIFTY 5-minute bars of 5 sessions (to and including DAY) moving ``step`` a bar."""
    bars, price = [], 24000.0
    for day in _sessions(5):
        opened = shared.session.session_open_at(day)
        for i in range(75):
            o, price = price, price + step
            bars.append(Bar(opened + timedelta(minutes=5 * i), o, max(o, price) + 3, min(o, price) - 3, price, 0))
    return bars


# ---------------------------------------------------------------------------------------------------- the config
def test_each_regime_has_its_rule_and_a_downtrend_or_unknown_has_none():
    cfg = _cfg()
    up, routed = qualify.route(cfg, "uptrend", {})
    assert (up["components"], up["min_agree"], up["adx_min"], up["min_di_gap"]) == (
        ("adx", "breakout", "ema", "market"), 3, 20, 10)
    assert routed["rule"] == "uptrend: 3 of [adx, breakout, ema, market], ADX 20, DI gap 10"
    side, routed = qualify.route(cfg, "sideways", {})
    assert (side["components"], side["min_agree"], side["adx_min"], side["min_di_gap"]) == (
        ("adx", "breakout", "ema", "market"), 3, 20, 0)
    down, routed = qualify.route(cfg, "downtrend", {})
    assert (down["components"], down["min_agree"], down["adx_min"], down["min_di_gap"]) == (
        ("adx", "breakout", "ema", "market"), 3, 20, 10)
    assert routed["rule"] == "downtrend: 3 of [adx, breakout, ema, market], ADX 20, DI gap 10"
    off = qualify.settings(_downtrend_off())
    assert qualify.route(off, "downtrend", {}) == (None, {"regime": "downtrend", "classifier_inputs": {},
                                                          "version": off["version"], "rule": "downtrend: off"})
    assert qualify.route(cfg, "unknown", {})[0] is None and qualify.route(cfg, None, None)[0] is None
    # the periods and the rest of the block stay the base's
    assert side["fisher_period"] == cfg["fisher_period"] and up["timeframe_minutes"] == cfg["timeframe_minutes"]


def test_without_by_regime_the_single_rule_runs_and_a_bad_block_fails_closed():
    p = load_params()
    block = dict(p["option_lane"]["qualification"])
    single = qualify.settings({"option_lane": {"qualification": {**block, "by_regime": None}}})
    assert single["by_regime"] is None and qualify.route(single, None, None)[0] is single
    assert single["version"] != _cfg()["version"]   # the version follows the configured block
    for bad in ({"uptrend": {"min_agree": 3}, "sideways": "off"},                    # a regime missing
                {**block["by_regime"], "uptrend": {"adx_period": 7}},                # not a rule key
                {**block["by_regime"], "sideways": {"min_agree": 9}},                # invalid after the merge
                {**block["by_regime"], "downtrend": "maybe"}):
        with pytest.raises(qualify.QualifyConfigError):
            qualify.settings({"option_lane": {"qualification": {**block, "by_regime": bad}}})


# ---------------------------------------------------------------------------------------------------- the classifier
def test_the_regime_reads_only_5_minute_bars_closed_at_the_trigger():
    at = OPENED + timedelta(minutes=62)            # inside the 10:15 bar: the last closed one closes 10:15
    up = _five(4.0)
    label, inputs = qualify.regime_of(up, at, 260)
    assert label == "uptrend" and inputs["label"] == "TREND_UP" and inputs["candles"] == 260
    assert inputs["bar_close"] == (OPENED + timedelta(minutes=60)).isoformat()
    assert {"close", "ema_20", "ema_50", "ema_200", "supertrend_direction", "rsi", "classifier"} <= set(inputs)
    crashed = [b if b.ts + timedelta(minutes=5) <= at else Bar(b.ts, b.open, b.open, 1.0, 2.0, 0) for b in up]
    assert crashed != up and qualify.regime_of(crashed, at, 260) == (label, inputs)   # later bars changed: same decision
    assert qualify.regime_of(_five(-4.0), at, 260)[0] == "downtrend"
    assert qualify.regime_of([], at, 260) == ("unknown", {"why": "no NIFTY 5-minute bars"})
    assert qualify.regime_of(up, OPENED - timedelta(days=30), 260)[0] == "unknown"   # nothing closed by then


# ---------------------------------------------------------------------------------------------------- the runner
@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _body() -> dict:
    return {"target_session": DAY.isoformat(), "picks": [
        {"symbol": ROOT, "daily_key": ROOT, "types": [{"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION",
                                                       "level": 1500.0, "evidence": {"label": "Not tested yet"}}]}]}


def _run(store, five: list[Bar], judged: list, minute: int = 10, params: dict | None = None):
    at = OPENED + timedelta(minutes=minute, seconds=2)
    ticks, read = itertools.count(), []

    async def bars(token, interval, since):
        if token == NIFTY and interval == "5m":
            return five
        if token == TOKEN and interval == "1m":
            closes = [1495.0] * 5 + [1505.0] * 60
            return [Bar(OPENED + timedelta(minutes=i), c, c + 1, c - 1, c, 1000)
                    for i, c in enumerate(closes[:int((at - OPENED).total_seconds() // 60)])]
        return []

    async def quotes(contracts):
        read.extend(c["tradingsymbol"] for c in contracts)
        now = at + timedelta(seconds=3)
        return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
                                      "timestamp": (now - timedelta(seconds=1)).isoformat(),
                                      "leg": {"bidprice": 24.9, "askPrice": 25.2, "openInterest": 150000, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 60000}}, None)
                for c in contracts}

    async def signals(_at):
        return []
    deps = LaneDeps(params=baseline_only(params or all_regimes_on()), tokens={ROOT: TOKEN}, contracts=CHAIN, index_tokens={"NIFTY": NIFTY},
                    bars=bars, quote_reader=quotes, watchlist=lambda day: _body(), prev_levels=lambda d, r: {},
                    signals=signals, clock=lambda: at + timedelta(seconds=3), monotonic=lambda: next(ticks) * 0.01,
                    recorder=record.StoreRecorder(store), mine=my_strategies.Settings())
    return asyncio.run(runner.run_bar_close(at, deps)), read


@pytest.fixture
def judged(monkeypatch):
    """qualify.judge passing with the rule it was given (recorded), so the test sees which rule the router chose."""
    seen: list = []

    def judge(trigger, bars, cfg, market=None, routed=None, first_bar=None):
        seen.append(cfg)
        return qualify.Qualification(True, 4.0, "Qualified: test", {**(routed or {}), "agree": 4, "passed": True})
    monkeypatch.setattr(qualify, "judge", judge)
    return seen


def _log(store) -> list[dict]:
    with store.connect() as conn:
        return [{**dict(r), "facts": json.loads(r["quote_json"])} for r in conn.execute(
            "SELECT state, failed_check, words, quote_json FROM option_lane_log ORDER BY id")]


def test_an_uptrend_judges_with_the_uptrend_rule_and_logs_why(store, judged):
    (result,), read = _run(store, _five(4.0), judged)
    assert result.state == "ALERTED" and len(read) == 1
    assert judged[-1]["min_di_gap"] == 10 and judged[-1]["min_agree"] == 3
    facts = _log(store)[0]["facts"]["qualification"]
    assert facts["regime"] == "uptrend" and facts["rule"].startswith("uptrend: 3 of")
    assert facts["version"] == _cfg()["version"] and facts["classifier_inputs"]["label"] == "TREND_UP"
    assert facts["passed"] is True


def test_a_sideways_market_judges_with_the_sideways_rule(store, judged, monkeypatch):
    monkeypatch.setattr(qualify, "regime_of", lambda five, at, bars: ("sideways", {"label": "RANGE"}))
    (result,), _ = _run(store, _five(0.0), judged)
    assert result.state == "ALERTED" and "fisher" not in judged[-1]["components"] and judged[-1]["min_agree"] == 3


def test_a_downtrend_set_off_is_refused_regime_with_the_owners_words_never_quoted_never_on_the_desk(store, judged):
    (result,), read = _run(store, _five(-4.0), judged, params=_downtrend_off())
    assert result.state == "REFUSED" and result.check["failed_check"] == "regime"
    assert result.check["words"] == "Not alerted: NIFTY in a downtrend: no tested rule makes money here"
    assert judged == [] and read == []
    (row,) = _log(store)
    assert row["failed_check"] == "regime" and row["facts"]["qualification"]["rule"] == "downtrend: off"
    assert row["facts"]["qualification"]["refusal"] == "NIFTY in a downtrend: no tested rule makes money here"
    assert row["facts"]["qualification"]["classifier_inputs"]["label"] == "TREND_DOWN"
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM notification_inbox").fetchone()[0] == 0


def test_an_unknown_regime_fails_closed(store, judged):
    (result,), read = _run(store, [], judged)
    assert result.state == "REFUSED" and result.check["failed_check"] == "regime" and read == [] and judged == []
    assert "regime is unknown" in result.check["words"]
    assert _log(store)[0]["facts"]["qualification"]["regime"] == "unknown"
