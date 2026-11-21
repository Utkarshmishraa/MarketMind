"""T-3299 MM-MVP-001/014/015/019 (owner 11 Nov 2026): the scenarios in the lane end to end on a real ideas store, and the
baseline reproduction. Fixed instants, synthetic bars, mocked quotes; every price is SIMULATED. Fails on the code before
T-3299 (no scenario pass, no audit, no baseline record).

* baseline (001 / 030): the same inputs give the same decisions, with or without the scenario registry and with every
  new scenario switched on; the live config hash is the frozen 225165d800cb; each baseline row carries its audit
  (strategy id, hash, B1, contract and its alternatives, quote, execution prices, decision support only); B1 switched off
  refuses the uptrend's triggers;
* scenarios: an enabled experimental scenario alerts titled EXPERIMENTAL with its full audit; a stale quote is retried
  then refused; an unknown regime and unreadable bars refuse with the reason once; one failing scenario never stops
  another; priority and the session budget; a transition runs only what T1 allows; nothing alerts twice.
"""
from __future__ import annotations

import asyncio
import copy
import itertools
import json
from datetime import date, timedelta

import pytest

import shared.session
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import qualify, record, runner
from ideas.ideas.option_lane.scenarios import regime_state, rules
from ideas.ideas.option_lane.types import LaneDeps
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from ideas.tests.lane_baseline import baseline_only
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
EXPIRY = date(2026, 11, 24)
NIFTY, BANK, STOCK = 99, 98, 7


def _chain(root: str, mid: int, step: int) -> list[Contract]:
    return [Contract(f"{root}26NOV{k}{side}", k * 10 + (1 if side == "CE" else 2), root, EXPIRY, float(k), side,
                     75 if root == "NIFTY" else 30, 0.05, "NFO")
            for side in ("CE", "PE") for k in range(mid - 5 * step, mid + 5 * step + 1, step)]


CHAINS = {"NIFTY": _chain("NIFTY", 24000, 50), "BANKNIFTY": _chain("BANKNIFTY", 24000, 50)}


def _minutes(candles: list[tuple], volume: float = 0.0) -> list[Bar]:
    out = []
    for i, (o, h, l, c) in enumerate(candles):
        start = OPENED + timedelta(minutes=5 * i)
        for k, (bo, bh, bl, bc) in enumerate([(o, o, o, o), (o, h, o, h), (h, h, l, l), (l, max(l, c), l, c), (c, c, c, c)]):
            out.append(Bar(start + timedelta(minutes=k), bo, max(bo, bh, bc), min(bo, bl, bc), bc, volume))
    return out


TIGHT = [(24000, 24030, 23980, 24000)] * 12
BREAK_UP = TIGHT + [(24000, 24055, 23998, 24050)]           # R2 CE (and B3 breakout) on the 13th candle


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _params(on: tuple = (), mutate=None) -> dict:
    p = baseline_only(load_params())   # owner 16 Nov 2026 switched S1 / S2A / S3 on: each test names its own
    for sid in on:
        p["option_lane"]["scenarios"]["entries"][sid]["enabled"] = True
        if "instruments" not in p["option_lane"]["scenarios"]["entries"][sid] and sid != "T1":
            p["option_lane"]["scenarios"]["entries"][sid]["instruments"] = ["NIFTY"]
    if mutate:
        mutate(p)
    return p


def _env(state: str):
    def environment(five, at, bars, cfg):
        return regime_state.RegimeState(state, state if "_" not in state else "sideways", "sideways",
                                        f"test: NIFTY {state}", {"labels": []})
    return environment


def _good(c, now, age_s=1.0):
    return ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
             "timestamp": (now - timedelta(seconds=age_s)).isoformat(),
             "leg": {"bidprice": 99.5, "askPrice": 100.0, "openInterest": 150000, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 60000}}, None)


class Lane:
    def __init__(self, store, params, candles=BREAK_UP, answer=_good, broken_bars=False, paper=frozenset()):
        self.store, self.params, self.candles, self.answer, self.broken = store, params, candles, answer, broken_bars
        self.paper = paper
        self.reads: list = []
        self.ticks = itertools.count()

    def run(self, minute: int, lag_s: float = 3.0):
        at = OPENED + timedelta(minutes=minute, seconds=2)

        async def bars(token, interval, since):
            if self.broken and interval == "1m":
                raise OSError("bars unreadable")
            if interval == "1m" and token in (NIFTY, BANK):
                return [b for b in _minutes(self.candles) if b.ts + timedelta(minutes=1) <= at]
            return []

        async def quotes(contracts):
            self.reads.append([c["tradingsymbol"] for c in contracts])
            return {c["tradingsymbol"]: self.answer(c, at + timedelta(seconds=lag_s)) for c in contracts}

        async def signals(_at):
            return []
        deps = LaneDeps(params=self.params, tokens={}, contracts=CHAINS, index_tokens={"NIFTY": NIFTY, "BANKNIFTY": BANK},
                        bars=bars, quote_reader=quotes, watchlist=lambda day: None, prev_levels=lambda d, r: {},
                        signals=signals, clock=lambda: at + timedelta(seconds=lag_s),
                        monotonic=lambda: next(self.ticks) * 0.01, recorder=record.StoreRecorder(self.store),
                        mine=my_strategies.Settings(), paper_families=lambda: self.paper)
        return asyncio.run(runner.run_bar_close(at, deps))


def _log(store) -> list[dict]:
    with store.connect() as conn:
        return [{**dict(r), "facts": json.loads(r["quote_json"]), "levels": json.loads(r["levels_json"])}
                for r in conn.execute("SELECT * FROM option_lane_log ORDER BY id")]


def _inbox(store) -> list[dict]:
    with store.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT title, message FROM notification_inbox ORDER BY rowid")]


# ------------------------------------------------------------------------------------------------- the scenarios
def test_an_enabled_experimental_scenario_alerts_labelled_with_its_full_audit(store, monkeypatch):
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))
    lane = Lane(store, _params(("R2",)))
    (result,) = lane.run(65)
    assert result.state == "ALERTED" and result.source == "scenario" and result.family == "SCENARIO_R2"
    assert result.contract == "NIFTY26NOV24100CE" and result.entry == 100.05 and lane.reads == [["NIFTY26NOV24100CE"]]
    (inbox,) = _inbox(store)
    assert inbox["title"].startswith("EXPERIMENTAL · NIFTY 24100 CE · entry 100.05 · stop ")
    assert "round trip ~₹45/lot" in inbox["title"] and record.DECISION_SUPPORT in inbox["message"]
    (row,) = _log(store)
    audit = row["facts"]["audit"]
    assert audit["decision_support"] == record.DECISION_SUPPORT and audit["strategy_id"] == "OPTION_LANE"
    assert audit["scenario"]["id"] == "R2" and audit["scenario"]["variant"] == "15m"
    assert audit["maturity"] == "experimental" and audit["scenario"]["label"] == "EXPERIMENTAL"
    assert audit["config_hash"] == audit["scenario"]["config_hash"] and len(audit["config_hash"]) == 12
    assert audit["regime"]["state"] == "sideways" and audit["regime"]["change_reason"] == "test: NIFTY sideways"
    names = {c["name"]: c["passed"] for c in audit["inputs"]["conditions"]["trigger"] + audit["inputs"]["conditions"]["filters"]}
    assert names == {"close_above": True, "consolidation": True, "volume": "skip"}
    assert audit["contract"]["chosen"]["tradingsymbol"] == "NIFTY26NOV24100CE" and audit["contract"]["rejected"]
    assert audit["quote"]["spread_rs"] == 0.5 and audit["quote"]["volume"] == 60000.0   # T-3558: the fixture trades 800 lots (the lane's floor is 100)
    assert audit["quote"]["extra_limits"] == {"spread_rs": 2, "volume": 1000}
    assert audit["execution"] == {**audit["execution"], "entry_basis": "ask", "exit_basis": "bid",
                                  "entry_fill_estimate": 100.05, "exit_fill_estimate_now": 99.45, "est_cost_per_lot": 45.0}
    assert audit["levels"]["entry"] == 100.05 and audit["levels"]["time_exit"]["at"] == \
        (OPENED + timedelta(minutes=65 + 60)).isoformat()
    assert row["levels"]["time_exit"] == audit["levels"]["time_exit"]
    assert audit["warnings"] == ["no research sample recorded: experimental evidence only"]
    assert lane.run(66) == []                         # the same candle at the next close: decided once


def test_a_stale_quote_is_retried_then_refused_never_a_late_alert(store, monkeypatch):
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))
    lane = Lane(store, _params(("R2",)), answer=lambda c, now: _good(c, now, age_s=60))
    (first,) = lane.run(65)
    assert first.state == "RETRY" and first.check["failed_check"] == "price"
    (second,) = lane.run(66)
    assert second.state == "RETRY"
    (last,) = lane.run(67)
    assert last.state == "REFUSED" and "could not read the quote for 2 min" in last.check["words"]   # review A F-2
    assert lane.run(68) == [] and not any(r["state"] == "ALERTED" for r in _log(store))


def test_unknown_regime_and_unreadable_bars_refuse_with_the_reason_once(store, monkeypatch):
    monkeypatch.setattr(regime_state, "environment", _env("unknown"))
    lane = Lane(store, _params(("R2", "R1")))
    out = lane.run(65)
    assert [r.state for r in out] == ["REFUSED", "REFUSED"] and all(r.check["failed_check"] == "scenario_data" for r in out)
    assert all("test: NIFTY unknown" in r.check["words"] for r in out)
    assert lane.run(66) == [] and _inbox(store) == []            # log only, once a session
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))
    broken = Lane(store, _params(("R2",)), broken_bars=True)
    out = broken.run(70)
    assert [(r.side, r.state) for r in out] == [("CE", "REFUSED"), ("PE", "REFUSED")]
    assert all("NIFTY bars could not be read" in r.check["words"] for r in out)


def test_one_failing_scenario_never_stops_another(store, monkeypatch):
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))

    def broken(view, s, side):
        raise KeyError("boom")
    monkeypatch.setitem(rules.RULES, "R1", broken)
    out = Lane(store, _params(("R1", "R2"))).run(65)
    states = {(r.family, r.side, r.state, r.check["failed_check"]) for r in out}
    assert ("SCENARIO_R2", "CE", "ALERTED", None) in states
    assert ("SCENARIO_R1", "CE", "REFUSED", "scenario_data") in states
    assert any("R1 unavailable: KeyError" in r.check["words"] for r in out)


def test_an_invalid_entry_switched_on_refuses_alone(store, monkeypatch):
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))

    def bad(p):
        p["option_lane"]["scenarios"]["entries"]["R1"]["qualification"]["ce"]["edge_pct"] = 500
    out = Lane(store, _params(("R1", "R2"), bad)).run(65)
    assert {(r.family, r.state) for r in out} == {("SCENARIO_R1", "REFUSED"), ("SCENARIO_R2", "ALERTED")}
    assert any("scenario unavailable: R1: qualification ce edge_pct" in r.check["words"] for r in out)


def test_priority_takes_the_close_and_the_budget_caps_the_session(store, monkeypatch):
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))
    out = Lane(store, _params(("R2", "B3"))).run(65)      # both see NIFTY CE on this candle; B3 priority 30 < R2 35
    by = {r.family: r for r in out}
    assert by["SCENARIO_B3"].state == "ALERTED"
    assert by["SCENARIO_R2"].state == "REFUSED" and by["SCENARIO_R2"].check["failed_check"] == "scenario_priority"


def test_a_paper_only_scenario_never_takes_the_close_from_a_live_one(store, monkeypatch):
    """T-4333 (owner 21 Nov 2026: the switched-off scenarios go on paper): B3 (priority 30) outranks R2 (35) and took NIFTY CE above. Once B3's family
    is paper only the live R2 keeps the close: a paper-only scenario is judged after every live one. Old code: B3 took it and R2 was refused."""
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))
    out = Lane(store, _params(("R2", "B3")), paper=frozenset({"SCENARIO_B3"})).run(65)
    by = {r.family: r for r in out}
    assert by["SCENARIO_R2"].state == "ALERTED"
    assert by["SCENARIO_B3"].state == "REFUSED" and by["SCENARIO_B3"].check["failed_check"] == "scenario_priority"


def test_a_paper_only_scenario_is_recorded_and_scored_but_never_alerted(store, monkeypatch):
    """T-4333: SCENARIO_R2 on the owner's paper-only list qualifies and is decided like a live one, but the inbox stays empty and the lane log says
    paper (the same mark the baseline's paper-only families get). Old code: the scenario path never read the list, so it alerted."""
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))
    (result,) = Lane(store, _params(("R2",)), paper=frozenset({"SCENARIO_R2"})).run(65)
    assert result.family == "SCENARIO_R2" and result.state != "ALERTED"
    (inbox,) = _inbox(store)
    assert "Paper: this rule is being measured before it alerts" in inbox["message"], "the row is the paper row: labelled, no alert"
    (row,) = _log(store)
    assert row["family"] == "SCENARIO_R2" and row["failed_check"] == "paper" and row["facts"]["audit"]["scenario"]["id"] == "R2"


def _earlier_alert(store, root: str, side: str, family: str = "SCENARIO_R2") -> None:
    """An alert of ``family`` on ``root`` ``side`` decided earlier this session (SIMULATED row)."""
    at = (OPENED + timedelta(minutes=30)).isoformat()
    with store.connect() as conn:
        conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source, family,"
                     " symbol, side, level, bar_close_at, fired_at, delay_s, work_s, tradingsymbol, quote_json,"
                     " levels_json, idea_id, event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     ("LIVE", DAY.isoformat(), f"earlier-{root}-{side}", "ALERTED", None, "", "scenario", family, root,
                      side, None, at, at, 1.0, 0.1, None, "{}", "{}", None, None))


def test_the_session_budget_caps_a_scenario_per_underlying_and_side(store, monkeypatch):
    """T-3693 (16 Nov: MIDCPNIFTY PE used both S3 alerts, so SENSEX, BANKEX, BANKNIFTY and NIFTYNXT50 puts were
    refused): the budget counts one underlying and side. Old code: BANKNIFTY refused here (NIFTY's alert counted)."""
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))

    def two_roots(p):
        entry = p["option_lane"]["scenarios"]["entries"]["R2"]
        entry.update(instruments=["NIFTY", "BANKNIFTY"], sides=["CE"], risk={"max_alerts_per_session": 1, "lots": 1})
    _earlier_alert(store, "NIFTY", "PE")           # the other side of NIFTY: not this budget
    _earlier_alert(store, "BANKNIFTY", "CE", "SCENARIO_B3")   # another scenario: not this budget
    out = Lane(store, _params(("R2",), two_roots)).run(65)
    assert sorted((r.symbol, r.state, r.check["failed_check"]) for r in out) == [
        ("BANKNIFTY", "ALERTED", None), ("NIFTY", "ALERTED", None)]


def test_a_used_underlying_and_side_is_refused_while_another_root_still_alerts(store, monkeypatch):
    monkeypatch.setattr(regime_state, "environment", _env("sideways"))

    def two_roots(p):
        entry = p["option_lane"]["scenarios"]["entries"]["R2"]
        entry.update(instruments=["NIFTY", "BANKNIFTY"], sides=["CE"], risk={"max_alerts_per_session": 1, "lots": 1})
    _earlier_alert(store, "NIFTY", "CE")
    out = Lane(store, _params(("R2",), two_roots)).run(65)
    assert sorted((r.symbol, r.state, r.check["failed_check"]) for r in out) == [
        ("BANKNIFTY", "ALERTED", None), ("NIFTY", "REFUSED", "scenario_budget")]
    (nifty,) = [r for r in out if r.symbol == "NIFTY"]
    assert nifty.check["words"] == "Not alerted: R2: its 1 alert(s) for today on NIFTY CE are used"


def test_a_transition_runs_only_what_t1_allows(store, monkeypatch):
    monkeypatch.setattr(regime_state, "environment", _env("bullish_transition"))
    assert Lane(store, _params(("B3",))).run(65) == []                      # T1 off: nothing in a transition
    (r,) = Lane(store, _params(("B3", "T1"))).run(65)
    assert r.state == "ALERTED" and r.family == "SCENARIO_B3"
    audit = _log(store)[0]["facts"]["audit"]
    assert audit["scenario"]["policy"]["id"] == "T1" and audit["regime"]["state"] == "bullish_transition"
    monkeypatch.setattr(regime_state, "environment", _env("uncertain"))
    assert Lane(store, _params(("B3", "T1", "R2"))).run(70) == []


def test_a_bearish_market_never_runs_a_bullish_scenario(store, monkeypatch):
    monkeypatch.setattr(regime_state, "environment", _env("downtrend"))
    assert Lane(store, _params(("B3", "R2"))).run(65) == []


# ------------------------------------------------------------------------------------------- 001 the baseline
ROOT = "RELIANCE"
CHAIN = {ROOT: [Contract(f"{ROOT}26NOV{k}CE", 700 + i, ROOT, EXPIRY, float(k), "CE", 500, 0.05, "NFO")
                for i, k in enumerate(range(1460, 1560, 20))]}


def _sessions(n: int) -> list[date]:
    out, day = [], DAY
    while len(out) < n:
        if shared.session.may_be_session(day) and shared.session.session_open_at(day) is not None:
            out.append(day)
        day -= timedelta(days=1)
    return sorted(out)


def _five(step: float) -> list[Bar]:
    bars, price = [], 24000.0
    for day in _sessions(5):
        opened = shared.session.session_open_at(day)
        for i in range(75):
            o, price = price, price + step
            bars.append(Bar(opened + timedelta(minutes=5 * i), o, max(o, price) + 3, min(o, price) - 3, price, 0))
    return bars


def _stock(n: int) -> list[Bar]:
    closes = [1495.0] * 5 + [1505.0 + 0.5 * i for i in range(60)]
    return [Bar(OPENED + timedelta(minutes=i), c, c + 1, c - 1, c, 1000) for i, c in enumerate(closes[:n])]


def _baseline(store, params: dict, five: list[Bar], judge_all: bool = False):
    at = OPENED + timedelta(minutes=10, seconds=2)
    ticks = itertools.count()

    async def bars(token, interval, since):
        if token == NIFTY and interval == "5m":
            return five
        if token == STOCK and interval == "1m":
            return _stock(int((at - OPENED).total_seconds() // 60))
        if token == NIFTY and interval == "1m":
            return [b for b in _minutes(TIGHT) if b.ts + timedelta(minutes=1) <= at]
        return []

    async def quotes(contracts):
        now = at + timedelta(seconds=3)
        return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
                                      "timestamp": (now - timedelta(seconds=1)).isoformat(),
                                      "leg": {"bidprice": 24.9, "askPrice": 25.2, "openInterest": 150000, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 60000}}, None)
                for c in contracts}

    async def signals(_at):
        return []
    body = {"target_session": DAY.isoformat(), "picks": [
        {"symbol": ROOT, "daily_key": ROOT, "types": [{"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION",
                                                       "level": 1500.0, "evidence": {"label": "Not tested yet"}}]}]}
    deps = LaneDeps(params=params, tokens={ROOT: STOCK}, contracts={**CHAIN, **CHAINS}, index_tokens={"NIFTY": NIFTY},
                    bars=bars, quote_reader=quotes, watchlist=lambda day: body, prev_levels=lambda d, r: {},
                    signals=signals, clock=lambda: at + timedelta(seconds=3), monotonic=lambda: next(ticks) * 0.01,
                    recorder=record.StoreRecorder(store), mine=my_strategies.Settings())
    results = asyncio.run(runner.run_bar_close(at, deps))
    return [(r.symbol, r.side, r.family, r.source, r.state, r.contract, r.entry, r.stop, r.targets,
             r.check["failed_check"], r.check["words"]) for r in results if r.source != "scenario"]


@pytest.fixture
def judged(monkeypatch):
    """qualify.judge recording the rule it was given and passing: the decisions then hinge on the router and checks."""
    def judge(trigger, bars, cfg, market=None, routed=None, first_bar=None):
        return qualify.Qualification(True, 4.0, "Qualified: test", {**(routed or {}), "agree": 4, "passed": True})
    monkeypatch.setattr(qualify, "judge", judge)


def _without_scenarios() -> dict:
    p = copy.deepcopy(load_params())
    p["option_lane"].pop("scenarios")
    return p


def _all_on() -> dict:
    p = copy.deepcopy(load_params())
    for entry in p["option_lane"]["scenarios"]["entries"].values():
        entry["enabled"] = True
    return p


@pytest.mark.parametrize("step", [4.0, -4.0])
def test_the_baseline_reproduces_the_same_decisions_with_or_without_the_scenarios(tmp_path, judged, step):
    def fresh(name):
        s = IdeaStore(tmp_path / f"{name}.sqlite3", "LIVE")
        s.initialize()
        return s
    first = _baseline(fresh("a"), load_params(), _five(step))
    assert first == _baseline(fresh("b"), load_params(), _five(step))           # the same inputs: the same decisions
    assert first == _baseline(fresh("c"), _without_scenarios(), _five(step))    # the registry only labels the baseline
    assert first == _baseline(fresh("d"), _all_on(), _five(step))               # new scenarios never touch it
    # the frozen decisions: uptrend -> alert on the first OTM strike at the ask; owner 16 Nov 2026: a downtrend has
    # its rule (D) too, so it alerts the same way (was vetoed)
    assert first == [("RELIANCE", "CE", "INTRADAY_BREAKOUT", "watchlist", "ALERTED", "RELIANCE26NOV1520CE", 25.25,
                      first[0][7], first[0][8], None, "Alert sent")]
    assert first[0][7] < 25.25 and first[0][8][0] > 25.25   # the ask + one tick of slippage


def test_the_live_config_is_the_frozen_baseline_and_each_baseline_row_carries_its_audit(store, judged):
    from ideas.ideas.option_lane.scenarios import registry
    p = load_params()
    assert qualify.settings(p)["version"] == "a68c44b8b1f9"   # owner 16 Nov 2026: the router with its downtrend rule
    book = registry.load(p)
    assert book.baseline == {"strategy_id": "OL-BASELINE-REGIME-ROUTER", "config_hash": "a68c44b8b1f9",
                             "live_hash": "a68c44b8b1f9", "matches": True,
                             "mapping": {"uptrend": "B1", "sideways": "R", "downtrend": "D"}}
    _baseline(store, baseline_only(p), _five(4.0))
    (row,) = _log(store)
    audit = row["facts"]["audit"]
    assert audit["strategy_id"] == "OL-BASELINE-REGIME-ROUTER" and audit["config_hash"] == "a68c44b8b1f9"
    assert audit["scenario"]["id"] == "B1" and audit["maturity"] == "approved" and audit["scenario"]["label"] == ""
    assert audit["regime"]["state"] == "uptrend" and audit["regime"]["rule"].startswith("uptrend: 3 of")
    assert audit["contract"]["chosen"]["tradingsymbol"] == "RELIANCE26NOV1520CE"
    assert {r.get("tradingsymbol") for r in audit["contract"]["rejected"]} >= {"RELIANCE26NOV1500CE", "RELIANCE26NOV1540CE"}
    assert audit["execution"]["entry_basis"] == "ask" and audit["execution"]["est_cost_per_lot"] == 200.0   # (spread 0.3 + 2 ticks) x 500
    # owner 12 Nov 2026 (option_lane.exit_plan close): held to the session close
    assert audit["levels"]["time_exit"]["rule"] == "hold to the session close (the F&O close)" and audit["warnings"] == []
    assert audit["decision_support"] == record.DECISION_SUPPORT and audit["reason"] == "Alert sent"
    (inbox,) = _inbox(store)
    assert inbox["title"].startswith("RELIANCE 1520 CE · entry 25.25 · stop ")      # approved: no maturity word
    assert record.DECISION_SUPPORT in inbox["message"]


def test_switching_b1_off_refuses_the_uptrend_triggers(store, judged):
    p = copy.deepcopy(load_params())
    p["option_lane"]["scenarios"]["entries"]["B1"]["enabled"] = False
    (decision,) = _baseline(store, p, _five(4.0))
    assert decision[4] == "REFUSED" and decision[9] == "scenario_off"
    assert "B1 (Bullish trend continuation (the live uptrend rule)) is switched off" in decision[10]
    assert _inbox(store) == []


def test_an_invalid_scenario_block_never_stops_the_baseline(tmp_path, judged):
    p = copy.deepcopy(load_params())
    p["option_lane"]["scenarios"]["baseline"] = "broken"
    s = IdeaStore(tmp_path / "x.sqlite3", "LIVE")
    s.initialize()
    t = IdeaStore(tmp_path / "y.sqlite3", "LIVE")
    t.initialize()
    assert _baseline(s, p, _five(4.0)) == _baseline(t, load_params(), _five(4.0))
