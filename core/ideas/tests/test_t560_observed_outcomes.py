"""T-560 (post-session review 9 Oct, F9): observe-mode signals get outcomes. All 20 observed signals of 9 Oct ended
EXPIRED / SESSION_OVER_NO_SAMPLES because the board only had in-memory LTP samples. After the time exit, each signal is
now walked over 1-minute bars of its underlying (T-300 rules), stored once by the worker pass (T-953), and counted in an
"observed hit rate (n)" (the strategy register's shadow column). T-3266: the board read is deleted with the old Desk; these
tests drive the worker pass. SIMULATED bars only (no engine, no Kite, no network). Nothing here is approvable."""
import asyncio
from datetime import datetime, timedelta

import pytest

from ideas import observed_signals as ob
from ideas.ideas.store import IdeaStore
from ideas.observed_signals import IST, Bar, ObservedSignals
from ideas.signal_router import _SCHEMA
from ideas.tests.test_t333_observed_signals import EXIT_AT, add

DAY = "2026-10-06"
T0 = datetime(2026, 10, 6, 10, 25, tzinfo=IST)            # the 10:20 5m signal bar closed at 10:25
AFTER = EXIT_AT + timedelta(minutes=5)


@pytest.fixture
def live(tmp_path):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        conn.executescript(_SCHEMA)
    ob.initialize(store)   # T-948: Orchestrator startup makes the table
    return store


def flat(n=300, at=T0, price=100.0):
    return [Bar(at + timedelta(minutes=m), price, price + 0.1, price - 0.1, price) for m in range(n)]


class Bars:
    def __init__(self, series=None, error=None):
        self.series, self.error, self.calls = series or {}, error, []

    async def fetch(self, token, start, end):
        self.calls.append((token, start, end))
        if self.error:
            raise self.error
        return self.series.get(token, [])


def svc(live, now, bars):
    return ObservedSignals(live, clock=lambda: now, bars_fetch=bars.fetch,
                           window_end=lambda: EXIT_AT.timetz().replace(tzinfo=None))


def stored(live):
    with live.connect() as conn:
        return {r["signal_id"]: dict(r) for r in conn.execute("SELECT * FROM observed_signal_outcomes")}


def test_after_the_close_each_observed_signal_gets_one_stored_bar_outcome_and_a_hit_rate(live):
    add(live, "r1000001")                                         # CE 100 / stop 99 -> 1R = 101
    add(live, "st000002", side="PE", entry=100.0, stop=101.0, symbol="BANKNIFTY")
    win = flat(5) + [Bar(T0 + timedelta(minutes=5), 100.0, 101.2, 99.9, 101.1)] + flat(260, T0 + timedelta(minutes=6), 100.5)
    bars = Bars({256265: win})
    with live.connect() as conn:   # the PE signal gets its own underlying
        conn.execute("UPDATE engine_signals SET payload_json=replace(payload_json, '256265', '260105') WHERE signal_id='st000002'")
    bars.series[260105] = [Bar(T0, 100.0, 101.3, 99.9, 101.2)] + flat(260, T0 + timedelta(minutes=1))
    service = svc(live, AFTER, bars)
    assert asyncio.run(service.record_outcomes()) == 2
    rows = stored(live)
    assert rows["r1000001"]["first_event"] == "R1" and rows["r1000001"]["hit_1r"] == 1 and rows["r1000001"]["source"] == "KITE_1M_BARS"
    assert rows["st000002"]["first_event"] == "STOP" and rows["st000002"]["r_at_1r"] == -1.0
    rate = ob.hit_rate(list(rows.values()))
    assert rate["n"] == 2 and rate["hit_1r"] == 1 and rate["rate"] == 0.5 and "too few to judge (n=2" in rate["note"]
    calls = len(bars.calls)
    assert asyncio.run(service.record_outcomes()) == 0 and len(bars.calls) == calls   # final rows: never walked again


def test_the_worker_pass_records_a_closed_session_and_nothing_before_the_exit(live):
    add(live, "wk000001")
    bars = Bars({256265: flat()})
    assert asyncio.run(svc(live, AFTER, bars).record_outcomes()) == 1
    assert (stored(live)["wk000001"]["session"], stored(live)["wk000001"]["status"]) == (DAY, "COMPLETE")
    add(live, "wk000002")
    calls = len(bars.calls)
    before = svc(live, EXIT_AT - timedelta(minutes=10), bars)
    assert asyncio.run(before.record_outcomes()) == 0 and len(bars.calls) == calls   # before the exit: no fetch, no row


def test_bars_unavailable_are_retried_on_the_next_pass_never_guessed(live):
    add(live, "un000001")
    bars = Bars(error=RuntimeError("kite down"))
    service = svc(live, AFTER, bars)
    assert asyncio.run(service.record_outcomes()) == 0 and stored(live) == {}
    bars.error, bars.series = None, {256265: flat()}
    assert asyncio.run(service.record_outcomes()) == 1 and stored(live)["un000001"]["first_event"] == "TIME"


def test_t3438_logged_out_pass_reads_once_and_logs_one_line_with_the_count(live, caplog):
    """Old code (13-14 Nov before the Kite login): one warning per instrument, ~2 a second, each naming the token.
    Now the first PermissionError stops the reads, and the pass logs ONE line with the count and no instrument."""
    for i, token in enumerate((256265, 260105, 738561, 3419905)):
        add(live, f"lo00000{i}")
        with live.connect() as conn:
            conn.execute("UPDATE engine_signals SET payload_json=replace(payload_json, '256265', ?) WHERE signal_id=?",
                         (str(token), f"lo00000{i}"))
    bars = Bars(error=PermissionError("Kite login needed"))
    with caplog.at_level("WARNING", logger=ob.__name__):
        assert asyncio.run(svc(live, AFTER, bars).record_outcomes()) == 0
    assert len(bars.calls) == 1 and stored(live) == {}
    lines = [r.getMessage() for r in caplog.records if "observed_outcome_bars_unavailable" in r.getMessage()]
    assert lines == ["observed_outcome_bars_unavailable instruments=4 error=PermissionError"]
    assert not any(str(t) in lines[0] for t in (256265, 260105, 738561, 3419905))


def test_incomplete_bars_are_not_stored(live):
    add(live, "in000001")
    bars = Bars({256265: flat(30)})                               # bars stop at 10:55, long before the 14:30 exit
    assert asyncio.run(svc(live, AFTER, bars).record_outcomes()) == 0 and stored(live) == {}


def test_no_bar_source_stores_nothing(live):
    add(live, "nb000001")
    service = ObservedSignals(live, clock=lambda: AFTER, window_end=lambda: EXIT_AT.timetz().replace(tzinfo=None))
    assert asyncio.run(service.record_outcomes()) == 0 and stored(live) == {}


def test_hit_rate_counts_every_session_with_n():
    rows = [{"status": "COMPLETE", "hit_1r": 1, "first_event": "R1", "r_at_1r": 1.0}] * 5 + \
           [{"status": "COMPLETE", "hit_1r": 0, "first_event": "STOP", "r_at_1r": -1.0}] * 15 + \
           [{"status": "INVALID_RISK", "hit_1r": None}]
    rate = ob.hit_rate(rows)
    assert rate["n"] == 20 and rate["hit_1r"] == 5 and rate["rate"] == 0.25 and rate["stops"] == 15
    assert rate["mean_r_at_1r"] == -0.5 and rate["note"] is None
    assert ob.hit_rate([])["rate"] is None
