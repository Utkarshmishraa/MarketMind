"""Owner 16 Nov 2026 ("No such restriction from now on for settings"): every index is treated as NIFTY and BANKNIFTY in
the options lane. Fixed instants, synthetic bars and mocked quotes; every price is SIMULATED. Each test fails on the
code before the change:

* a NIFTY put in a downtrend fires through the router's downtrend rule D (was: downtrend off, refused ``regime``);
* an index alert is never refused by the open cap while three stock alerts are open, and takes no slot of it (was: the
  stock alerts counted against it, refused ``open_cap``);
* an index level refused for a selection check (regime), decided late (MISSED) or whose price could not be read
  (T-3692) is tried again on a later close beyond it; one refused by a quality check (spread, OI, quality) is not (was:
  never tried again that day);
* a FINNIFTY level with no stored day candle is decided from the previous session's complete 1-minute bars (was: no
  index row, the trigger never decided).
"""
from __future__ import annotations

import asyncio
import itertools
from datetime import date, timedelta

import pytest

import shared.session
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import fire, qualify, record, runner, watch
from ideas.ideas.option_lane.types import LaneDeps
from ideas.ideas.store import IdeaStore
from ideas.tests.lane_baseline import baseline_only
from shared.contracts.bar import Bar
from ideas.tests.test_t3291_regime_router import all_regimes_on
from shared.contracts.ideas_params import load_params
from shared.contracts.option_contract import Contract

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
EXPIRY = date(2026, 11, 24)
NIFTY = 256265
HIGH, LOW = 24300.0, 24100.0          # the previous session's NIFTY high and low (the index rows' levels)
CHAIN = {"NIFTY": [Contract(f"NIFTY26NOV{k}{t}", 900 + i * 2 + (t == "PE"), "NIFTY", EXPIRY, float(k), t, 75, 0.05,
                            "NFO") for i, k in enumerate(range(23800, 24650, 50)) for t in ("CE", "PE")]}


def _sessions(n: int) -> list[date]:
    out, day = [], DAY
    while len(out) < n:
        if shared.session.may_be_session(day) and shared.session.session_open_at(day) is not None:
            out.append(day)
        day -= timedelta(days=1)
    return sorted(out)


def _five(step: float) -> list[Bar]:
    """NIFTY 5-minute bars of 5 sessions (to and including DAY) moving ``step`` a bar: the regime's input."""
    bars, price = [], 24000.0
    for day in _sessions(5):
        opened = shared.session.session_open_at(day)
        for i in range(75):
            o, price = price, price + step
            bars.append(Bar(opened + timedelta(minutes=5 * i), o, max(o, price) + 3, min(o, price) - 3, price, 0))
    return bars


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


@pytest.fixture
def judged(monkeypatch):
    """qualify.judge passing with the rule it was given (recorded): the decision then hinges on the router."""
    seen: list = []

    def judge(trigger, bars, cfg, market=None, routed=None, first_bar=None):
        seen.append(cfg)
        return qualify.Qualification(True, 4.0, "Qualified: test", {**(routed or {}), "agree": 4, "passed": True})
    monkeypatch.setattr(qualify, "judge", judge)
    return seen


class OpenStockAlerts(record.StoreRecorder):
    """The live recorder with three stock lane alerts still open (no levels recorded: the cap counts them open)."""

    def alerts(self, session):
        fired = OPENED + timedelta(minutes=2)
        return [{"trigger_id": f"stock-{i}", "symbol": s, "side": "CE", "tradingsymbol": f"{s}26NOV100CE",
                 "fired_at": fired + timedelta(minutes=i), "entry": 10.0, "stop": None, "t1": None}
                for i, s in enumerate(("RELIANCE", "TCS", "INFY"))]


def _run(store, five: list[Bar], closes: list[float], recorder=None, minute: int = 10):
    at = OPENED + timedelta(minutes=minute, seconds=2)
    ticks, read = itertools.count(), []

    async def bars(token, interval, since):
        if token == NIFTY and interval == "5m":
            return five
        if token == NIFTY and interval == "1m":
            return [Bar(OPENED + timedelta(minutes=i), c, c + 1, c - 1, c, 0)
                    for i, c in enumerate(closes[:int((at - OPENED).total_seconds() // 60)])]
        return []

    async def quotes(contracts):
        read.extend(c["tradingsymbol"] for c in contracts)
        now = at + timedelta(seconds=3)
        return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
                                      "timestamp": (now - timedelta(seconds=1)).isoformat(),
                                      "leg": {"bidprice": 84.9, "askPrice": 85.2, "openInterest": 150000,
                                              "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 60000}}, None)
                for c in contracts}

    async def signals(_at):
        return []
    deps = LaneDeps(params=baseline_only(all_regimes_on()), tokens={}, contracts=CHAIN, index_tokens={"NIFTY": NIFTY},
                    bars=bars, quote_reader=quotes, watchlist=lambda day: None,
                    prev_levels=lambda d, r: {"NIFTY": (HIGH, LOW)}, signals=signals,
                    clock=lambda: at + timedelta(seconds=3), monotonic=lambda: next(ticks) * 0.01,
                    recorder=recorder or record.StoreRecorder(store), mine=my_strategies.Settings())
    return asyncio.run(runner.run_bar_close(at, deps)), read


def test_a_downtrend_index_put_fires_through_the_d_rule(store, judged):
    falling = [24150.0] * 5 + [24050.0] * 60          # the 09:25 candle closes under the previous low
    results, read = _run(store, _five(-4.0), falling)
    (put,) = [r for r in results if r.source == watch.INDEX]
    assert put.symbol == "NIFTY" and put.side == "PE" and put.state == "ALERTED", put.check
    assert read and all(name.endswith("PE") for name in read)
    assert judged[-1]["name"].startswith("downtrend: 3 of [adx, breakout, ema, market]")
    with store.connect() as conn:
        row = conn.execute("SELECT quote_json FROM option_lane_log WHERE state='ALERTED'").fetchone()
    assert '"D"' in row[0]                              # the audit names the baseline scenario D


def test_an_index_alert_is_not_capped_by_open_stock_alerts(store, judged):
    rising = [24250.0] * 5 + [24350.0] * 60           # the 09:25 candle closes over the previous high
    results, _ = _run(store, _five(4.0), rising, recorder=OpenStockAlerts(store))
    (call,) = [r for r in results if r.source == watch.INDEX]
    assert call.symbol == "NIFTY" and call.side == "CE" and call.state == "ALERTED", call.check


FIN = 257801
FIN_CHAIN = [Contract(f"FINNIFTY26NOV{k}{t}", 1900 + i * 2 + (t == "PE"), "FINNIFTY", EXPIRY, float(k), t, 65, 0.05,
                      "NFO") for i, k in enumerate(range(27500, 28500, 50)) for t in ("CE", "PE")]


def test_a_finnifty_level_with_no_stored_day_candle_is_decided_from_the_previous_sessions_bars(store, judged):
    """Root cause (lane_check FAIL 9, 11 and 12 Nov 2026): the lane read index levels only from stored day candles, and
    the daily refresh stored none for FINNIFTY (or MIDCPNIFTY and the rest) before 13 Nov evening, so their index rows
    were never built and their triggers never decided. Now a root with no stored candle takes the previous session's
    high and low from its complete 1-minute bars, as the check's expected table does; a session with a gap gives none."""
    prev = shared.session.previous_session(DAY)
    prev_open = shared.session.session_open_at(prev)
    session_minutes = 375
    at = OPENED + timedelta(minutes=10, seconds=2)
    ticks = itertools.count()

    def fin_bars(gap: bool):
        old = [Bar(prev_open + timedelta(minutes=i), 27900.0, 27920.0 if i == 100 else 27910.0, 27800.0, 27900.0, 0)
               for i in range(session_minutes) if not (gap and i == 200)]
        today = [Bar(OPENED + timedelta(minutes=i), c, c + 1, c - 1, c, 0)
                 for i, c in enumerate(([27900.0] * 5 + [27960.0] * 60)[:int((at - OPENED).total_seconds() // 60)])]
        return old + today

    def run(gap: bool):
        runner._BAR_LEVELS.clear()

        async def bars(token, interval, since):
            if token == NIFTY and interval == "5m":
                return _five(4.0)
            if token == FIN and interval == "1m":
                return [b for b in fin_bars(gap) if b.ts >= since]
            return []

        async def quotes(contracts):
            now = at + timedelta(seconds=3)
            return {c["tradingsymbol"]: ({"tradingsymbol": c["tradingsymbol"], "source": "KITE_WS_LIVE",
                                          "timestamp": (now - timedelta(seconds=1)).isoformat(),
                                          "leg": {"bidprice": 84.9, "askPrice": 85.2, "openInterest": 150000,
                                                  "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 60000}},
                                         None) for c in contracts}

        async def signals(_at):
            return []
        deps = LaneDeps(params=baseline_only(all_regimes_on()), tokens={}, contracts={**CHAIN, "FINNIFTY": FIN_CHAIN},
                        index_tokens={"NIFTY": NIFTY, "FINNIFTY": FIN}, bars=bars, quote_reader=quotes,
                        watchlist=lambda day: None, prev_levels=lambda d, r: {}, signals=signals,
                        clock=lambda: at + timedelta(seconds=3), monotonic=lambda: next(ticks) * 0.01,
                        recorder=record.StoreRecorder(store), mine=my_strategies.Settings(), bar_levels=True)
        return [r for r in asyncio.run(runner.run_bar_close(at, deps)) if r.symbol == "FINNIFTY"]

    assert run(gap=True) == []                          # a minute missing from the previous session: no level
    (fin,) = run(gap=False)
    assert fin.source == watch.INDEX and fin.side == "CE" and fin.level == 27920.0 and fin.state == "ALERTED", fin.check
    runner._BAR_LEVELS.clear()


# ------------------------------------------------------------------------------------------------ the retry (pure)
def _win() -> fire.Window:
    return fire.window(DAY, load_params()["option_lane"])


def _row() -> watch.Row:
    return watch.Row("NIFTY", NIFTY, "PE", watch.INDEX_FAMILY["PE"], LOW, "Not graded", watch.INDEX)


def _bars(minutes: int) -> list[Bar]:
    return [Bar(OPENED + timedelta(minutes=i), 24050.0, 24051.0, 24049.0, 24050.0, 0) for i in range(minutes)]


def test_a_refused_index_level_is_tried_again_on_a_later_close_unless_a_data_check_refused_it():
    win, row = _win(), _row()
    first = fire.row_trigger(row, _bars(5), OPENED + timedelta(minutes=5, seconds=2), win, 5, DAY)
    assert first is not None and first.bar_close_at == OPENED + timedelta(minutes=5)
    later = OPENED + timedelta(minutes=15, seconds=2)
    retry = fire.row_trigger(row, _bars(15), later, win, 5, DAY, {first.trigger_id: "regime"})
    assert retry is not None and retry.trigger_id != first.trigger_id
    assert retry.bar_close_at == OPENED + timedelta(minutes=15)   # the newest closed candle beyond the level
    # its own refusal keeps the chain going; a quality, price or an alert ends it for the day
    again = fire.row_trigger(row, _bars(20), later + timedelta(minutes=5), win, 5, DAY,
                             {first.trigger_id: "regime", retry.trigger_id: "open_cap"})
    assert again is not None and again.trigger_id not in (first.trigger_id, retry.trigger_id)
    for ended in ("quality", "spread", "oi", record.ALERTED, record.NO_CONTRACT, record.NO_LEVELS):
        assert fire.row_trigger(row, _bars(15), later, win, 5, DAY, {first.trigger_id: ended}) is None
    # T-3692 (16 Nov SENSEX / BANKEX CE 09:25 MISSED, NIFTYNXT50 PE 09:30 price): a trigger the system failed (decided
    # late, or its price / quote could not be read) is tried again on the next close beyond the level; old code: None
    for failed in (record.MISSED, "price"):
        again = fire.row_trigger(row, _bars(15), later, win, 5, DAY, {first.trigger_id: failed})
        assert again is not None and again.bar_close_at == OPENED + timedelta(minutes=15), failed
        # ... while the level still holds: the newest closed candle back over a put's level gives nothing
        back = _bars(10) + [Bar(OPENED + timedelta(minutes=i), 24150.0, 24151.0, 24149.0, 24150.0, 0)
                            for i in range(10, 15)]
        assert fire.row_trigger(row, back, later, win, 5, DAY, {first.trigger_id: failed}) is None
        # and a retry that then hits a quality gate ends the chain
        assert fire.row_trigger(row, _bars(20), later + timedelta(minutes=5), win, 5, DAY,
                                {first.trigger_id: failed, again.trigger_id: "spread"}) is None
    # a scanner row keeps the old rule: decided once
    scanned = watch.Row("RELIANCE", 7, "PE", "STAGED_BREAKDOWN", LOW, "Not graded", watch.SCANNER)
    first_scanned = fire.row_trigger(scanned, _bars(5), OPENED + timedelta(minutes=5, seconds=2), win, 5, DAY)
    assert fire.row_trigger(scanned, _bars(15), later, win, 5, DAY, {first_scanned.trigger_id: "regime"}) \
        .trigger_id == first_scanned.trigger_id


def test_a_refused_evening_list_level_is_tried_again_like_an_index_level():
    """T-3703 (13 Nov PAGEIND put triggered 10:20, refused for regime, never tried again that day): an evening-list row
    retries on the same reasons and the same way as an index row; old code returned the first (decided) trigger."""
    win, later = _win(), OPENED + timedelta(minutes=15, seconds=2)
    listed = watch.Row("PAGEIND", 7, "PE", "STAGED_BREAKDOWN", LOW, "Not graded", watch.WATCHLIST)
    first = fire.row_trigger(listed, _bars(5), OPENED + timedelta(minutes=5, seconds=2), win, 5, DAY)
    for reason in ("regime", "open_cap", record.MISSED, "price"):
        retry = fire.row_trigger(listed, _bars(15), later, win, 5, DAY, {first.trigger_id: reason})
        assert retry is not None and retry.trigger_id != first.trigger_id, reason
        assert retry.bar_close_at == OPENED + timedelta(minutes=15) and retry.source == watch.WATCHLIST
        # a quality refusal of the retry ends the chain
        assert fire.row_trigger(listed, _bars(20), later + timedelta(minutes=5), win, 5, DAY,
                                {first.trigger_id: reason, retry.trigger_id: "spread"}) is None
    for ended in ("quality", "spread", "oi", record.ALERTED, record.NO_CONTRACT):
        assert fire.row_trigger(listed, _bars(15), later, win, 5, DAY, {first.trigger_id: ended}) is None
