"""T-4199 (live 20 Nov 2026: GET /api/trades/personal/day-score p95 4.5 s, 280-520 ms on every read of a past session on a copy
of the live reads): the day score, the analytics, the record by kind and the Trades view each rebuilt every closed leg's
whole view on every read. ``closed_trades`` now keeps its answer per range while the store's change marker and the costs
config version are the same (at most CLOSED_KEPT_S, a contract's expiry passes by the clock); each caller gets its own copy.
The tests COUNT the builds; they fail on the old code, which built on every read."""
from __future__ import annotations

import json
import threading
import time
from datetime import date

from trades import personal_closed
from trades.tests.test_t2241_closed_trade_file import _recorded
from trades.tests.test_t977_order_history import DAY, world  # noqa: F401 (fixture)


def _counting(tracker, monkeypatch):
    builds = []
    real = tracker._closed_trades
    monkeypatch.setattr(tracker, "_closed_trades", lambda s, e: builds.append(1) or real(s, e))
    return builds


def test_an_unchanged_store_is_built_once_for_every_caller_and_each_caller_owns_its_copy(world, monkeypatch):  # noqa: F811
    _, tracker = _recorded(world)
    builds = _counting(tracker, monkeypatch)
    first = tracker.closed_trades(DAY, DAY)
    second = tracker.closed_trades(DAY, DAY)
    assert second == first and len(builds) == 1                      # old code: a build a read
    first["items"][0]["name"] = "edited by the first caller"
    first["items"].clear()
    third = tracker.closed_trades(DAY, DAY)
    assert third == second and third["items"][0]["name"] != "edited by the first caller"
    tracker.closed_trades(DAY, date(2026, 10, 17))                   # another range is its own entry
    assert len(builds) == 2


def test_a_write_to_the_store_or_the_kept_time_running_out_builds_again(world, monkeypatch):  # noqa: F811
    repo, tracker = _recorded(world)
    clock = {"now": 1000.0}
    tracker._monotonic = lambda: clock["now"]
    builds = _counting(tracker, monkeypatch)
    tracker.closed_trades(DAY, DAY)
    with repo.connect() as conn:
        conn.execute("INSERT INTO personal_events (event_id, position_id, type, at, payload) VALUES (?,?,?,?,?)",
                     ("e-t4199", "iex", "NOTE", "2026-10-16T10:00:00+05:30", json.dumps({"event_type": "NOTE"})))
    tracker.closed_trades(DAY, DAY)
    assert len(builds) == 2                                          # the store moved: never a stale answer
    tracker.closed_trades(DAY, DAY)
    assert len(builds) == 2
    clock["now"] += personal_closed.CLOSED_KEPT_S + 1                # the clock moves what the marker cannot see
    tracker.closed_trades(DAY, DAY)
    assert len(builds) == 3
    tracker.closed_trades(DAY, date(2026, 10, 17))
    clock["now"] += personal_closed.CLOSED_KEPT_S + 1
    tracker.closed_trades(DAY, date(2026, 10, 18))
    assert list(tracker._closed_kept) == [(DAY, date(2026, 10, 18))]   # an answer past its bound is never served, so never held


def test_a_rewritten_leg_is_the_only_one_the_history_builds_again(world, monkeypatch):  # noqa: F811
    """T-4204 / T-3791 (live 9 Dec 2026: ten threads rebuilding every stored leg after each pass): only a row written
    since the last build is built again, and the answer equals a build from nothing."""
    repo, tracker = _recorded(world)
    monkeypatch.setattr(type(tracker), "_hist_cache", None)
    costs = tracker._costs_cfg()
    first = tracker._history_by_day(costs)
    built = []
    real = tracker._history_leg
    monkeypatch.setattr(tracker, "_history_leg", lambda pos, cfg: built.append(pos["id"]) or real(pos, cfg))
    assert tracker._history_by_day(costs) is first and not built
    with repo.connect() as conn:
        ident = conn.execute("SELECT id FROM personal_positions ORDER BY rowid LIMIT 1").fetchone()[0]
        conn.execute("UPDATE personal_positions SET updated_at='2026-10-16T15:00:00+00:00' WHERE id=?", (ident,))
    again = tracker._history_by_day(costs)
    assert built == [ident] and again is not first
    tracker._hist_cache = None
    assert tracker._history_by_day(costs) == again


def test_callers_that_arrive_together_wait_for_one_closed_build(world, monkeypatch):  # noqa: F811
    _, tracker = _recorded(world)
    builds, real = [], tracker._closed_trades

    def slow(start, end):
        builds.append(1)
        time.sleep(0.2)
        return real(start, end)

    monkeypatch.setattr(tracker, "_closed_trades", slow)
    threads = [threading.Thread(target=tracker.closed_trades, args=(DAY, DAY)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(builds) == 1
