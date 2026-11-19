"""T-3829 / T-3791 / T-3823 (perf capture 18 Nov 2026: ideas' event-risk read p50 0.25 s, p95 0.76 s, asked from
inside the Trades page's reads; the portfolio risk read p50 0.46 s against 0.3 s).

Root cause: trades kept ONE event-risk answer ("the newest question"). The strategy workbench asks about the stored
strategies' underlyings and the portfolio risk card about the open legs', so in the same minute each asker threw the
other's kept answer away and nearly every page poll made a new read on ideas. Each question now keeps its own answer
for FEED_REUSE_S.

Fails on the old code: two askers taking turns made 4 reads on ideas (below: 2). No network (httpx.get is replaced),
a pinned monotonic clock, SIMULATED answers."""
from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from shared.contracts import event_risk as er
from trades import strategy_workbench as wb
from trades.strategies import FEED_REUSE_S

NOW = datetime(2026, 11, 13, 5, 0, tzinfo=timezone.utc)
ENTRY = datetime(2026, 11, 12, 4, 0, tzinfo=timezone.utc)


class _Answer:
    def __init__(self, symbols: str):
        self.symbols = symbols

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"contract": er.CONTRACT, "symbols": {s: {} for s in self.symbols.split(",")}}


@pytest.fixture()
def ideas(monkeypatch):
    calls: list[str] = []
    at = [5000.0]

    def get(url, params, timeout):
        calls.append(params["symbols"])
        return _Answer(params["symbols"])
    monkeypatch.setattr(wb.httpx, "get", get)
    monkeypatch.setattr(wb, "time", SimpleNamespace(monotonic=lambda: at[0]))   # the module's clock only
    wb._EVENT_CACHE.clear()
    yield calls, at
    wb._EVENT_CACHE.clear()


def _workbench():
    return wb.ideas_event_risk(["NIFTY"], date(2026, 11, 24), ENTRY, NOW)


def _portfolio():
    return wb.ideas_event_risk(["BANKNIFTY", "NIFTY"], date(2026, 11, 24), ENTRY, NOW)


def test_two_askers_in_the_same_minute_each_keep_their_answer(ideas):
    calls, at = ideas
    for _ in range(2):   # two page polls: the workbench read, then the portfolio risk read
        assert set(_workbench()["symbols"]) == {"NIFTY"}
        at[0] += 5
        assert set(_portfolio()["symbols"]) == {"BANKNIFTY", "NIFTY"}
        at[0] += 5
    assert calls == ["NIFTY", "BANKNIFTY,NIFTY"]            # old code: 4 reads, each asker evicting the other


def test_an_answer_is_read_again_after_its_reuse_time_and_old_ones_are_dropped(ideas):
    calls, at = ideas
    _workbench()
    _portfolio()
    at[0] += FEED_REUSE_S + 1
    _workbench()
    assert calls == ["NIFTY", "BANKNIFTY,NIFTY", "NIFTY"]
    assert len(wb._EVENT_CACHE) == 1                         # the portfolio answer was past its time: not kept
