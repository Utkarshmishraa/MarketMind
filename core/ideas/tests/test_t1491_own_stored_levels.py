"""T-1491 (owner decision 6 Nov 2026): old ideas whose re-derivation disagrees keep to their own stored levels.
Live 6 Nov: 16 ideas (e.g. OPTION 30 Oct APOLLOHOSP CE, EQUITY BREAKOUT HAL 16 Oct) conflicted on every slow pass: each
pass re-simulated past sessions under today's rules, save_ideas kept the stored idea and dropped what the pass derived,
so the idea never got its target, stop or time exit, and the warning came back on every process start.
Ideas, prices and times are SIMULATED (fixed clock via ``detected_at`` / ``now``); no Kite, no network, no orders. Each
test fails on the old code (no ideas/own_levels.py, no idea_own_levels mark, the warning on every disagreement)."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from ideas import rule_version
from ideas.ideas import own_levels
from ideas.ideas.equity import daily_contexts
from ideas.ideas.index_targets import NIFTY as NIFTY_TARGET
from ideas.ideas.lifecycle import open_idea
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.idea_rows import idea_from_stored
from ideas.ideas.store import IdeaStore
from ideas.ideas.store_schema import OWN_LEVELS_KEY
from ideas.tests.fake_kite import at_ist, build_service
from ideas.tests.test_t2014_side_cap_and_direction import _config, _screen, store  # noqa: F401

TODAY = date(2026, 11, 6)
NOW = at_ist(TODAY, "11:00")
HAL_DAY, APOLLO_DAY = date(2026, 10, 16), date(2026, 10, 30)
MONDAY = date(2026, 10, 19)
OLD_RULES, NEW_RULES = "rules-when-opened", "rules-today"
CONTRACT = {"tradingsymbol": "APOLLOHOSP26NOV7000CE", "label": "APOLLOHOSP 7000 CE", "option_type": "CE", "lot_size": 125,
            "expiry": "2026-11-24", "expiry_display": "24 Nov", "strike_display": "7000", "instrument_token": 777,
            "underlying": "APOLLOHOSP"}


def _equity(entry: float = 100.0, stop: float = 95.0, target: float = 110.0, session: date = HAL_DAY):
    return open_idea(idea_id=f"sim-hal-{session.isoformat()}", kind="EQUITY", symbol="HAL", side="BUY", family="BREAKOUT",
                     horizon="FLASH", entry=entry, entry_at=at_ist(session, "10:30"), stop=stop, targets=[target],
                     reasons=["SIMULATED"], opened_session=session, score=9.0)


def _option(entry: float = 50.0, stop: float = 40.0, targets: tuple = (60.0, 70.0, 80.0), symbol: str = "APOLLOHOSP"):
    return open_idea(idea_id="sim-apollo-ce", kind="OPTION", symbol=symbol, side="BUY", family="INTRADAY_BREAKOUT",
                     horizon="OPTION", entry=entry, entry_at=at_ist(APOLLO_DAY, "11:00"), stop=stop,
                     targets=list(targets), reasons=["SIMULATED"], opened_session=APOLLO_DAY, contract=dict(CONTRACT),
                     underlying_invalidation=None if symbol == "APOLLOHOSP" else 24000.0)


def _versions(monkeypatch, version: str) -> None:
    monkeypatch.setattr(rule_version, "versions", lambda config_dir=None: {"BREAKOUT": version,
                                                                         "INTRADAY_BREAKOUT": version})


def _kept_on_own_levels(store, monkeypatch, first, disagreeing, session: date):  # noqa: F811
    """Stored under the old rules on its own session, then a later pass under today's rules derives other levels."""
    _config(monkeypatch)
    _versions(monkeypatch, OLD_RULES)
    store.save_ideas([first], verdicts=_screen(first), detected_at=first.entry_at, live_session=session)
    _versions(monkeypatch, NEW_RULES)
    store.save_ideas([disagreeing], verdicts=_screen(disagreeing), detected_at=NOW, live_session=TODAY)
    assert store.last_save["own_levels_kept"] == [first.idea_id]
    assert store.last_save["conflicts"] == []


def _stored(store, idea_id: str) -> dict:  # noqa: F811
    return store.ideas(limit=1, idea_ids=[idea_id], events="full")[0]


def _advance(store, idea_id: str, bars: list[Bar], minutes: int, params: dict, contexts=(), now: datetime = NOW) -> list:  # noqa: F811
    idea = idea_from_stored(_stored(store, idea_id))
    new = own_levels.advance(idea, bars, minutes, now, params, contexts)
    if new:
        store.save_ideas([idea], verdicts=_screen(idea), detected_at=now, live_session=now.date(),
                         own_levels=frozenset({idea_id}))
    return new


def _params(**equity_flash) -> dict:
    params = load_params()
    params = {**params, "exits": {}}
    if equity_flash:
        params["equity"] = {**params["equity"], "flash": {**params["equity"]["flash"], **equity_flash}}
    return params


def _bar(day: date, hhmm: str, o: float, h: float, low: float, c: float) -> Bar:
    return Bar(at_ist(day, hhmm), o, h, low, c, 1000)


def _daily(until: date, count: int = 60) -> tuple:
    bars, day = [], until
    while len(bars) < count:
        if day.weekday() < 5:
            bars.append(Bar(at_ist(day, "09:15"), 100.0, 101.0, 99.0, 100.5, 100000))
        day -= timedelta(days=1)
    return daily_contexts("HAL", sorted(bars, key=lambda b: b.ts), lookback=20)


def test_a_conflicted_equity_idea_reaches_its_stored_target_once(store, monkeypatch):  # noqa: F811
    first = _equity()
    _kept_on_own_levels(store, monkeypatch, first, _equity(entry=104.0, stop=99.0, target=115.0), HAL_DAY)
    bars = [_bar(MONDAY, "09:15", 101, 104, 100, 103), _bar(MONDAY, "09:30", 103, 111, 102, 110)]  # today's rules: 115

    assert [e.type for e in _advance(store, first.idea_id, bars, 15, _params(), _daily(MONDAY))] == ["TARGET_HIT"]
    assert _advance(store, first.idea_id, bars, 15, _params(), _daily(MONDAY)) == []   # ended: nothing a second time

    row = _stored(store, first.idea_id)
    assert row["status"] == "CLOSED"
    assert [e["type"] for e in row["events"]] == ["NEW_IDEA", "TARGET_HIT"]
    assert row["entry"] == 100.0 and row["stop"] == 95.0 and row["targets"] == [110.0]   # never today's 104 / 99 / 115
    entry, hit = row["events"]
    assert (entry["price"], entry["detail"]["stop"], entry["detail"]["targets"]) == (100.0, 95.0, [110.0])
    assert hit["price"] == 110.0
    assert entry["rule_version"] == hit["rule_version"] == OLD_RULES                    # never rules-today
    assert hit["detail"][OWN_LEVELS_KEY]["rule_version"] == OLD_RULES


def test_a_conflicted_equity_idea_reaches_its_stored_stop_once_and_opens_nothing(store, monkeypatch):  # noqa: F811
    first = _equity()
    _kept_on_own_levels(store, monkeypatch, first, _equity(entry=104.0, stop=90.0), HAL_DAY)
    bars = [_bar(MONDAY, "09:15", 100, 101, 94, 94.5), _bar(MONDAY, "09:30", 94, 96, 89, 90)]    # today's stop 90 is later

    [stop] = _advance(store, first.idea_id, bars, 15, _params(), _daily(MONDAY))
    assert (stop.type, stop.price, stop.at) == ("STOP_HIT", 95.0, at_ist(MONDAY, "09:30"))
    assert _advance(store, first.idea_id, bars, 15, _params(), _daily(MONDAY)) == []
    assert [i["idea_id"] for i in store.ideas(limit=10, events="none")] == [first.idea_id]   # no follow-up idea


def test_a_conflicted_equity_idea_ends_at_its_time_limit_on_the_session_schedule(store, monkeypatch):  # noqa: F811
    first = _equity()
    _kept_on_own_levels(store, monkeypatch, first, _equity(entry=104.0), HAL_DAY)
    params = _params(max_sessions=2)
    bars = [_bar(MONDAY, "09:15", 101, 102, 100, 101)]
    during = at_ist(MONDAY, "14:00")
    assert _advance(store, first.idea_id, bars, 15, params, _daily(MONDAY), during) == []   # the close has not come
    [ended] = _advance(store, first.idea_id, bars, 15, params, _daily(MONDAY))              # its own day + Monday
    assert ended.type == "TIME_EXIT" and ended.detail["reason"] == "FLASH_TIME_LIMIT" and ended.price == 100.5


def test_a_past_session_without_its_daily_bar_waits_and_nothing_is_guessed(store, monkeypatch):  # noqa: F811
    first = _equity()
    _kept_on_own_levels(store, monkeypatch, first, _equity(entry=104.0), HAL_DAY)
    bars = [_bar(MONDAY, "09:15", 101, 102, 100, 101)]
    assert _advance(store, first.idea_id, bars, 15, _params(max_sessions=2), _daily(HAL_DAY)) == []


def test_a_conflicted_option_idea_reaches_each_stored_target_and_its_stop_once(store, monkeypatch):  # noqa: F811
    first = _option()
    _kept_on_own_levels(store, monkeypatch, first, _option(entry=30.0, stop=20.0, targets=(35.0, 40.0, 45.0)), APOLLO_DAY)
    day_bars = [_bar(APOLLO_DAY, "11:00", 50, 52, 48, 51), _bar(APOLLO_DAY, "11:05", 51, 61, 50.5, 60)]
    params = _params()

    assert [e.type for e in _advance(store, first.idea_id, day_bars, 5, params)] == ["TARGET_1_HIT"]
    day_bars += [_bar(APOLLO_DAY, "11:10", 60, 60, 49, 49.5)]
    [stop] = _advance(store, first.idea_id, day_bars, 5, params)
    assert stop.type == "TRAILING_STOP_HIT" and stop.price == 50.0    # T1 moved the stop to the stored entry
    assert _advance(store, first.idea_id, day_bars, 5, params) == []

    row = _stored(store, first.idea_id)
    assert [e["type"] for e in row["events"]] == ["NEW_IDEA", "TARGET_1_HIT", "TRAILING_STOP_HIT"]
    assert row["status"] == "CLOSED" and row["entry"] == 50.0 and row["targets"] == [60.0, 70.0, 80.0]
    assert row["events"][0]["detail"]["stop"] == 40.0                 # the entry card stays as it was sent
    assert {e["rule_version"] for e in row["events"]} == {OLD_RULES}


def test_a_conflicted_option_idea_reaches_its_stored_stop(store, monkeypatch):  # noqa: F811
    first = _option()
    _kept_on_own_levels(store, monkeypatch, first, _option(entry=30.0, stop=20.0), APOLLO_DAY)
    [stop] = _advance(store, first.idea_id, [_bar(APOLLO_DAY, "11:00", 45, 46, 39, 41)], 5, _params())
    assert (stop.type, stop.price) == ("STOP_HIT", 40.0)


def test_a_flat_plan_closes_it_at_its_own_session_plan_exit_not_days_later(store, monkeypatch):  # noqa: F811
    first = _option()
    _kept_on_own_levels(store, monkeypatch, first, _option(entry=30.0, stop=20.0), APOLLO_DAY)
    bars = [_bar(APOLLO_DAY, "13:00", 50, 52, 48, 51), _bar(date(2026, 11, 2), "09:15", 30, 31, 29, 30)]
    [flat] = _advance(store, first.idea_id, bars, 5, _params())
    assert flat.type == "TIME_EXIT" and flat.price == 51.0 and flat.at.date() == APOLLO_DAY


def test_a_closed_idea_stays_closed_and_is_never_marked(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    first = _equity()
    store.save_ideas([first], verdicts=_screen(first), detected_at=first.entry_at, live_session=HAL_DAY)
    first.status = "CLOSED"
    first.emit("TARGET_HIT", at_ist(HAL_DAY, "11:00"), 110.0, return_pct=10.0, horizon="FLASH")
    store.save_ideas([first], verdicts=_screen(first), detected_at=first.entry_at, live_session=HAL_DAY)

    other = _equity(entry=104.0)
    store.save_ideas([other], verdicts=_screen(other), detected_at=NOW, live_session=TODAY)
    assert store.last_save["terminal"] == 1 and "own_levels_kept" not in store.last_save
    assert store.own_levels_open() == []
    stored = idea_from_stored(_stored(store, first.idea_id))
    assert own_levels.advance(stored, [_bar(MONDAY, "09:15", 90, 91, 80, 85)], 15, NOW, _params(), _daily(MONDAY)) == []


def test_an_idea_ended_on_its_own_levels_leaves_the_read(store, monkeypatch):  # noqa: F811
    first = _equity()
    _kept_on_own_levels(store, monkeypatch, first, _equity(entry=104.0), HAL_DAY)
    assert [r["idea_id"] for r in store.own_levels_open()] == [first.idea_id]
    _advance(store, first.idea_id, [_bar(MONDAY, "09:15", 101, 111, 100, 110)], 15, _params(), _daily(MONDAY))
    assert store.own_levels_open() == []


def test_a_past_session_idea_that_agrees_is_untouched(store, monkeypatch):  # noqa: F811
    _config(monkeypatch)
    _versions(monkeypatch, OLD_RULES)
    first = _equity()
    store.save_ideas([first], verdicts=_screen(first), detected_at=first.entry_at, live_session=HAL_DAY)
    _versions(monkeypatch, NEW_RULES)
    same = _equity()
    same.status = "CLOSED"
    same.emit("TARGET_HIT", at_ist(MONDAY, "09:30"), 110.0, return_pct=10.0, horizon="FLASH")
    store.save_ideas([same], verdicts=_screen(same), detected_at=NOW, live_session=TODAY)
    assert "own_levels_kept" not in store.last_save and store.own_levels_open() == []
    hit = _stored(store, first.idea_id)["events"][-1]
    assert hit["type"] == "TARGET_HIT" and hit["rule_version"] == NEW_RULES and OWN_LEVELS_KEY not in hit["detail"]


def test_the_warning_stops_and_no_re_derivation_touches_a_kept_idea_even_after_a_restart(store, monkeypatch, caplog):  # noqa: F811
    first = _equity()
    with caplog.at_level(logging.INFO, logger="ideas.ideas.store"):
        _kept_on_own_levels(store, monkeypatch, first, _equity(entry=104.0), HAL_DAY)
        restarted = IdeaStore(store.database_path, "LIVE")
        restarted.initialize()
        for _ in range(3):
            again = _equity(entry=104.0)
            restarted.save_ideas([again], verdicts=_screen(again), detected_at=NOW, live_session=TODAY)
            assert restarted.last_save["conflicts"] == [] and restarted.last_save["own_levels_rederived"] == 1
        agrees = _equity()       # a later derivation that agrees and extends it adds nothing either: one writer
        agrees.status = "CLOSED"
        agrees.emit("STOP_HIT", at_ist(MONDAY, "09:30"), 95.0, return_pct=-5.0, horizon="FLASH")
        restarted.save_ideas([agrees], verdicts=_screen(agrees), detected_at=NOW, live_session=TODAY)
    said = [r.getMessage() for r in caplog.records]
    assert not [m for m in said if m.startswith("idea_history_conflict")]
    kept = [m for m in said if m.startswith("idea_own_levels_kept")]
    assert len(kept) == 1 and f"idea_id={first.idea_id}" in kept[0] and "part=levels" in kept[0]
    assert [e["type"] for e in _stored(restarted, first.idea_id)["events"]] == ["NEW_IDEA"]
    # T-3013: its past session is no longer kept open for the slow pass's saves on its account
    assert restarted.open_ids_before(TODAY) == frozenset()


def test_a_past_bar_is_recorded_but_never_alerted(store, monkeypatch):  # noqa: F811
    first = _equity()
    _kept_on_own_levels(store, monkeypatch, first, _equity(entry=104.0), HAL_DAY)
    before = {r["event_id"] for r in store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY"], limit=50)}
    [hit] = _advance(store, first.idea_id, [_bar(MONDAY, "09:15", 101, 111, 100, 110)], 15, _params(), _daily(MONDAY))
    assert store.last_save["replayed_into_live"] == 1
    rows = store.inbox.select(statuses=["PENDING_APPROVAL", "ALERT_ONLY", "LAPSED", "HELD_BACKTEST"], limit=50)
    assert hit.event_id not in {r["event_id"] for r in rows} | before


class _Pass:
    """The real slow-pass step on the fake-Kite service; the bars come from a stub cache and the fetch can be refused."""

    def __init__(self, tmp_path, monkeypatch, bars: dict, reachable: bool = True):
        self.service, _, _ = build_service(tmp_path, symbols=1, watch=0, monkeypatch=monkeypatch)
        self.bars, self.requests = bars, []
        self.service.cache = SimpleNamespace(bars=lambda token, interval, start: self.bars.get(token, []))

        async def prefetch(requests, now, urgent, deadline=None):
            self.requests += requests
            return [reachable] * len(requests)
        self.service._prefetch = prefetch

    def run(self, now: datetime = NOW) -> tuple[int, int]:
        return asyncio.run(self.service._advance_own_levels(now, {"HAL": 1, "APOLLOHOSP": 2}, _params(), 1e12))


def _seed(run: _Pass, monkeypatch, first, disagreeing, session: date) -> None:
    _kept_on_own_levels(run.service.store, monkeypatch, first, disagreeing, session)


def test_t3160_an_index_option_reads_its_spot_series_under_the_spot_name(tmp_path, monkeypatch):
    """T-3160: the card says "NIFTY", the bars are the NIFTY 50 token, and the catalogue holds no index: no spot series,
    so the invalidation exit never saw the underlying."""
    run = _Pass(tmp_path, monkeypatch, {777: [_bar(APOLLO_DAY, "11:00", 45, 46, 39, 41)],
                                        NIFTY_TARGET.token: [_bar(APOLLO_DAY, "11:00", 100, 101, 99, 100)]})
    _seed(run, monkeypatch, _option(symbol="NIFTY"), _option(entry=30.0, stop=20.0, symbol="NIFTY"), APOLLO_DAY)
    seen = []
    monkeypatch.setattr(own_levels, "advance", lambda idea, bars, minutes, now, params, contexts, spot: seen.append(spot))
    run.run()
    assert (NIFTY_TARGET.token, "5m", at_ist(APOLLO_DAY, "09:15")) in run.requests
    assert seen == [run.bars[NIFTY_TARGET.token]]


def test_the_slow_pass_step_advances_only_kept_ideas_and_records_once(tmp_path, monkeypatch):
    run = _Pass(tmp_path, monkeypatch, {777: [_bar(APOLLO_DAY, "11:00", 45, 46, 39, 41)]})
    assert run.run() == (0, 0) and run.requests == []        # no kept idea: not one request
    first = _option()
    _seed(run, monkeypatch, first, _option(entry=30.0, stop=20.0), APOLLO_DAY)
    open_count, _ = run.run()
    assert open_count == 1 and (777, "5m", at_ist(APOLLO_DAY, "09:15")) in run.requests
    row = _stored(run.service.store, first.idea_id)
    assert [e["type"] for e in row["events"]] == ["NEW_IDEA", "STOP_HIT"] and row["status"] == "CLOSED"
    assert run.run() == (0, 0)                               # ended: out of the read


def test_a_series_not_read_this_pass_waits_for_the_next_pass(tmp_path, monkeypatch):
    run = _Pass(tmp_path, monkeypatch, {777: [_bar(APOLLO_DAY, "11:00", 45, 46, 39, 41)]}, reachable=False)
    first = _option()
    _seed(run, monkeypatch, first, _option(entry=30.0, stop=20.0), APOLLO_DAY)
    assert run.run() == (1, 0)
    assert [e["type"] for e in _stored(run.service.store, first.idea_id)["events"]] == ["NEW_IDEA"]


def test_one_bad_record_never_stops_the_pass(tmp_path, monkeypatch, caplog):
    run = _Pass(tmp_path, monkeypatch, {777: [_bar(APOLLO_DAY, "11:00", 45, 46, 39, 41)]})
    first = _option()
    first.contract = {k: v for k, v in first.contract.items() if k != "expiry"}
    second = _option(entry=30.0, stop=20.0)
    _seed(run, monkeypatch, first, second, APOLLO_DAY)
    with caplog.at_level(logging.WARNING, logger="ideas.ideas.service"):
        assert run.run() == (1, 0)
    assert any(r.getMessage().startswith("idea_own_levels_failed") for r in caplog.records)
    assert [e["type"] for e in _stored(run.service.store, first.idea_id)["events"]] == ["NEW_IDEA"]


@pytest.mark.parametrize("notify, alerts", [(False, 0), (True, 1)])
def test_a_todays_exit_alerts_by_the_stored_routing_only(tmp_path, monkeypatch, notify, alerts):
    """Today's bar goes the existing way, and the budget never re-decides an old idea that was silenced on its day."""
    run = _Pass(tmp_path, monkeypatch, {1: [_bar(TODAY, "09:15", 101, 111, 100, 110)]})
    store_ = run.service.store
    yesterday = date(2026, 11, 5)
    first = _equity(session=yesterday)
    first.notify = notify
    if not notify:
        first.silent_reasons["*"] = {"reason": "session_budget", "cap": 1}
    second = _equity(entry=104.0, session=yesterday)
    second.notify = notify
    _seed(run, monkeypatch, first, second, yesterday)
    # the walk needs every close since its day: HAL's stored closes
    monkeypatch.setattr("ideas.ideas.service.daily_contexts", lambda *a, **k: _daily(TODAY))
    open_count, created = run.run()
    assert open_count == 1 and created == alerts
    row = _stored(store_, first.idea_id)
    assert row["events"][-1]["type"] == "TARGET_HIT" and row["notify"] is notify
