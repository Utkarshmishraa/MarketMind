"""T-3291 (owner 10 Nov 2026: "too many alerts reaching the desk ... only qualified alerts reach the desk", a short list):
the options alert lane's qualification step and its short list. Fixed instants, mocked bars and quotes; every price is
SIMULATED. Fails on the code before T-3291 (no qualify module, no short list: every trigger that passed the four checks
alerted).

* the components read only candles closed by the trigger candle's close (a poisoned later bar changes nothing);
* a trending series qualifies its own side and refuses the other, with each component's reason;
* a trigger that does not qualify is REFUSED ``qualification`` in the lane log with its reasons, its quote is never read
  and the Desk gets no row for it;
* one close alerts its best score first, at most ``max_alerts_per_close``; past ``max_alerts_per_session`` the rest are
  REFUSED ``daily_list_full`` (log only); only the lane's own alerts count;
* the config fails closed on a bad value; ``enabled: false`` switches the step off.
"""
from __future__ import annotations

import asyncio
import itertools
from datetime import date, datetime, timedelta

import pytest

import shared.session
from ideas.clock import IST
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import fire, qualify, record, runner
from ideas.ideas.option_lane.types import LaneDeps
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from shared.contracts import indicators as ind
from ideas.tests.lane_baseline import baseline_only

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
EXPIRY = date(2026, 11, 24)
ROOTS = {"RELIANCE": 7, "TCS": 8, "INFY": 9}
CHAINS = {root: [Contract(f"{root}26NOV{k}CE", 100 * tok + i, root, EXPIRY, float(k), "CE", 500, 0.05, "NFO")
                 for i, k in enumerate(range(1460, 1560, 20))] for root, tok in ROOTS.items()}


def _cfg(**over) -> dict:
    """The single rule (the regime router is test_t3291_regime_router.py's subject)."""
    block = {**load_params()["option_lane"]["qualification"], "by_regime": None, **over}
    return qualify.settings({"option_lane": {"qualification": block}})


def _params(**over) -> dict:
    p = baseline_only(load_params())
    return {**p, "option_lane": {**p["option_lane"],
                                 "qualification": {**p["option_lane"]["qualification"], "by_regime": None, **over}}}


# ---------------------------------------------------------------------------------------------------- the components
def _sessions(n: int) -> list[date]:
    out, day = [], DAY - timedelta(days=1)
    while len(out) < n:
        if shared.session.may_be_session(day) and shared.session.session_open_at(day) is not None:
            out.append(day)
        day -= timedelta(days=1)
    return sorted(out)


def _trend(step: float) -> list[Bar]:
    """Closed 15-minute bars of 8 sessions moving ``step`` a bar, then today's 1-minute bars to 10:15 moving on."""
    bars, price = [], 1000.0
    for day in _sessions(8):
        opened = shared.session.session_open_at(day)
        for k in range(25):
            o, price = price, price + step
            bars.append(Bar(opened + timedelta(minutes=15 * k), o, max(o, price) + 1, min(o, price) - 1, price, 1000))
    for k in range(60):
        o, price = price, price + step / 15
        bars.append(Bar(OPENED + timedelta(minutes=k), o, max(o, price) + 0.2, min(o, price) - 0.2, price, 100))
    return bars


def _trigger(side: str, bars: list[Bar], at: datetime, level=None, grade="No edge yet") -> fire.Trigger:
    spot = [b for b in bars if b.ts < at][-1].close
    return fire.Trigger(f"t-{side}", "RELIANCE", side, "MY_X", fire.MY_STRATEGY if level is None else "watchlist", level,
                        at, spot, spot, grade)


def test_a_rising_series_qualifies_a_call_and_refuses_a_put_with_each_reason():
    bars, at = _trend(2.0), OPENED + timedelta(minutes=60)
    nifty = _trend(1.0)
    cfg = _cfg()
    call = qualify.judge(_trigger("CE", bars, at), bars, cfg, nifty)
    put = qualify.judge(_trigger("PE", bars, at), bars, cfg, nifty)
    assert call.passed and call.facts["agree"] == 4 and call.words.startswith("Qualified: 4 of 4")
    parts = call.facts["parts"]
    assert parts["adx"]["agree"] and parts["adx"]["value"] >= cfg["adx_min"]
    assert parts["breakout"]["value"] == "previous day" and parts["market"]["value"] > 0
    assert not put.passed and put.words.startswith(f"Not alerted: 0 of 4 agree (min {cfg['min_agree']})")
    assert "ADX the other side leads (DI)" in put.words and "NIFTY moving the other way" in put.words


def test_no_bar_after_the_trigger_close_is_read():
    bars, at = _trend(2.0), OPENED + timedelta(minutes=30)
    clean = qualify.components(_trigger("CE", bars, at), bars, _cfg(), bars)
    poisoned = [b if b.ts < at else Bar(b.ts, 1.0, 1e6, 0.5, 1.0, 1) for b in bars]
    assert qualify.components(_trigger("CE", bars, at), poisoned, _cfg(), poisoned) == clean


def test_a_list_rows_level_is_its_breakout_and_the_edge_reads_the_grade():
    bars, at = _trend(-2.0), OPENED + timedelta(minutes=60)
    parts = qualify.components(_trigger("CE", bars, at, level=1500.0, grade="Small edge"), bars,
                               _cfg(components=list(qualify.COMPONENTS)))
    # T-3513: true by construction, so marked as no independent confirmation (judge does not count it)
    assert parts["breakout"] == {"agree": True, "value": 1500.0, "why": "beyond the watch level", "independent": False}
    assert parts["edge"]["agree"] is True and parts["market"]["agree"] is None   # no NIFTY bars: no data, not agreeing


def test_the_settings_fail_closed_and_can_be_switched_off():
    assert qualify.settings(_params(enabled=False)) is None
    for bad in ({"min_agree": 9}, {"components": ["adx", "volume"]}, {"required": ["fisher"]}, {"ema_average": "SMA"},
                {"max_alerts_per_session": 0}, {"enabled": "yes"}):
        with pytest.raises(qualify.QualifyConfigError):
            qualify.settings(_params(**bad))


def test_no_count_limit_unless_configured_and_the_di_gap_tightens_adx():
    cfg = _cfg()
    assert cfg["max_alerts_per_session"] is None and cfg["max_alerts_per_close"] is None   # owner 11 Dec 2026: no count limit
    with pytest.raises(qualify.QualifyConfigError):
        qualify.settings(_params(min_di_gap=-1))
    bars, at = _trend(2.0), OPENED + timedelta(minutes=60)
    assert qualify.components(_trigger("CE", bars, at), bars, _cfg(min_di_gap=0))["adx"]["agree"] is True
    tight = qualify.components(_trigger("CE", bars, at), bars, _cfg(min_di_gap=99))["adx"]
    assert tight["agree"] is False and tight["why"] == "the other side leads (DI)"
    assert tight["plus_di"] > tight["minus_di"]   # the DI pair is recorded (the matrix re-scores the gap offline)


def test_with_no_limit_every_qualified_trigger_of_a_close_alerts(store, scored):
    lane = Lane(store, {"RELIANCE": 5, "TCS": 5, "INFY": 5}, {"RELIANCE": 3.0, "TCS": 4.0, "INFY": 3.5}, _params())
    scored.append(lane)
    assert {r.state for r in lane.run(10)} == {"ALERTED"} and len(_inbox(store)) == 3


def test_dmi_and_fisher_follow_the_move():
    up = [100.0 + i for i in range(40)]
    plus, minus = ind.dmi([v + 1 for v in up], [v - 1 for v in up], up, 14)
    assert plus[13] is None and plus[14] is not None and minus[-1] == 0.0 and plus[-1] > 0
    fish = ind.fisher([v + 1 for v in up], [v - 1 for v in up], 10)
    assert fish[8] is None and fish[9] is not None and fish[-1] > fish[-2] > 0
    flat = ind.fisher([5.0] * 12, [5.0] * 12, 10)
    assert flat[-1] == 0.0                                   # a flat window sits in the middle


# ---------------------------------------------------------------------------------------------------- the runner
@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _body(roots) -> dict:
    return {"target_session": DAY.isoformat(), "picks": [
        {"symbol": r, "daily_key": r, "types": [{"family": "INTRADAY_BREAKOUT", "side": "BUY", "kind": "OPTION",
                                                  "level": 1500.0, "evidence": {"label": "Not tested yet"}}]}
        for r in roots]}


def _minutes(minutes: int, cross_at: int) -> list[Bar]:
    closes = [1495.0] * cross_at + [1505.0] * 60
    return [Bar(OPENED + timedelta(minutes=i), c, c + 1, c - 1, c, 1000) for i, c in enumerate(closes[:minutes])]


class Lane:
    def __init__(self, store, crosses: dict[str, int], scores: dict[str, float], params: dict):
        self.store, self.crosses, self.scores, self.params = store, crosses, scores, params
        self.ticks, self.pending, self.read = itertools.count(), {}, []

    def run(self, minute: int):
        at = OPENED + timedelta(minutes=minute, seconds=2)
        names = {tok: root for root, tok in ROOTS.items()}

        async def bars(token, interval, since):
            if interval != "1m" or names[token] not in self.crosses:
                return []
            return _minutes(int((at - OPENED).total_seconds() // 60), self.crosses[names[token]])

        async def quotes(contracts):
            self.read += [c["tradingsymbol"] for c in contracts]
            now = at + timedelta(seconds=3)
            return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
                                          "timestamp": (now - timedelta(seconds=1)).isoformat(),
                                          "leg": {"bidprice": 24.9, "askPrice": 25.2, "openInterest": 150000, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 60000}}, None)
                    for c in contracts}

        async def signals(_at):
            return []
        deps = LaneDeps(params=self.params, tokens=dict(ROOTS), contracts=CHAINS, index_tokens={}, bars=bars,
                        quote_reader=quotes, watchlist=lambda day: _body(self.crosses), prev_levels=lambda d, r: {},
                        signals=signals, clock=lambda: at + timedelta(seconds=3),
                        monotonic=lambda: next(self.ticks) * 0.01, recorder=record.StoreRecorder(self.store),
                        pending=self.pending, mine=my_strategies.Settings())
        return asyncio.run(runner.run_bar_close(at, deps))


@pytest.fixture
def scored(monkeypatch):
    """qualify.judge answering from each Lane's ``scores`` (root -> score; below 3 does not qualify)."""
    lanes: list = []

    def judge(trigger, bars, cfg, market=None, routed=None, first_bar=None):
        score = lanes[-1].scores[trigger.root]
        ok = score >= 3
        return qualify.Qualification(ok, score, "Qualified: test" if ok else "Not alerted: 1 of 4 agree (min 3): test",
                                     {"agree": int(score)})
    monkeypatch.setattr(qualify, "judge", judge)
    return lanes


def _log(store) -> list[dict]:
    with store.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT symbol, state, failed_check, words FROM option_lane_log ORDER BY id")]


def _inbox(store) -> list[dict]:
    with store.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT symbol, status FROM notification_inbox WHERE category != 'STOCK_IDEA'")]   # the stock's watch notice (owner 12 Dec 2026) is not an option alert


def test_a_trigger_that_does_not_qualify_is_logged_and_kept_on_paper_never_on_the_desk(store, scored):
    lane = Lane(store, {"RELIANCE": 5}, {"RELIANCE": 1.0}, _params())
    scored.append(lane)
    (result,) = lane.run(10)
    assert result.state == "REFUSED" and result.check["failed_check"] == "qualification"
    # owner 11 Dec 2026 ("everything must be recorded on paper"): its quote is read and it is scored as a silent idea
    assert len(lane.read) == 1 and _inbox(store) == [] and result.entry is None
    with store.connect() as conn:
        assert conn.execute("SELECT count(*) FROM ideas").fetchone()[0] == 1
    assert _log(store) == [{"symbol": "RELIANCE", "state": "REFUSED", "failed_check": "qualification",
                            "words": "Not alerted: 1 of 4 agree (min 3): test"}]


def test_one_close_alerts_its_best_score_and_the_rest_wait_for_no_one(store, scored):
    lane = Lane(store, {"RELIANCE": 5, "TCS": 5, "INFY": 5}, {"RELIANCE": 3.02, "TCS": 4.01, "INFY": 3.5},
                _params(max_alerts_per_close=1))
    scored.append(lane)
    results = {r.symbol: r for r in lane.run(10)}
    assert results["TCS"].state == "ALERTED"
    for root in ("RELIANCE", "INFY"):
        assert results[root].state == "REFUSED" and results[root].check["failed_check"] == "daily_list_full"
        assert results[root].check["words"] == "Not alerted: 1 better-scored alert(s) on this close"
    assert [r["symbol"] for r in _inbox(store)] == ["TCS"]


def test_past_the_sessions_short_list_the_rest_are_logged_list_full(store, scored):
    lane = Lane(store, {"RELIANCE": 5, "TCS": 15}, {"RELIANCE": 3.0, "TCS": 4.0}, _params(max_alerts_per_session=1))
    scored.append(lane)
    (first,) = lane.run(10)                      # RELIANCE crosses on the 09:25 close
    (second,) = lane.run(20)                     # TCS on the 09:35 close: the list already holds one
    assert first.state == "ALERTED" and second.state == "REFUSED"
    assert second.check["words"] == "Not alerted: today's limit of 1 live idea(s) is used up; this one ranked below them"
    assert record.alerted_count(store, DAY.isoformat()) == 1 and len(_inbox(store)) == 1


def test_switched_off_every_checked_trigger_alerts_as_before(store, scored):
    lane = Lane(store, {"RELIANCE": 5, "TCS": 5}, {"RELIANCE": 0.0, "TCS": 0.0}, _params(enabled=False))
    scored.append(lane)
    assert {r.state for r in lane.run(10)} == {"ALERTED"}


def test_the_watched_contracts_are_what_each_row_would_pick_at_its_level():
    from ideas.ideas.option_lane import watch
    rows = watch.pick_rows(_body(["RELIANCE", "TCS"]), DAY.isoformat(), dict(ROOTS), {})
    got = runner.watched_contracts(rows, CHAINS, DAY, load_params(), OPENED + timedelta(minutes=5))
    assert sorted(c["tradingsymbol"] for c in got) == ["RELIANCE26NOV1520CE", "TCS26NOV1520CE"]
