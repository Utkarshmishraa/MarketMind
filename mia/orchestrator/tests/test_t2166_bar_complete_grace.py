"""T-2166: decisions' passes start 5 s after a bar close (pacing.bar_settle_s) while market-data stores a bar as complete
only 10 s after its end, and the decisions bar cache (T-1976) counted a bar as answered only by a read made 10 s after
its end, measured from the PASS START. A pass is limiter-bound (2 history requests/s for up to 75-150 s), so most of its
reads go out well after the 10 s; market-data stored them, yet the bar cache still treated the just-closed bar as
unanswered, and a series with no trade in it (Kite returns no bar) asked Kite for it again on the next pass.

Now: one margin, ``market_contracts.kite_history.HISTORY_COMPLETE_GRACE_SECONDS`` (mia/config/kite_limits.yaml), used by
market-data's day pieces and the bar cache (the two 10 s literals are gone); and a read counts from when it was SENT
(its history-limiter grant, ``service.HISTORY_SENT``), not from the pass start. The pass start is unchanged (moving it
to 10 s made alerts later than the 90 s target: see pacing.bar_settle_s).

Decisions' real bar read (IdeasService._bars + BarCache) over market-data's real day-piece cache (HistoryDays), one fixed
clock, a fake Kite history endpoint (SIMULATED: no network, never Kite, no sleeps)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from insight_data import history_days as hd
from market_contracts import kite_history
from orchestrator import bar_source
from orchestrator import candles as candles_mod
from orchestrator.ideas import barcache
from orchestrator.ideas import service as service_mod
from orchestrator.ideas.barcache import BarCache, completed_end
from orchestrator.ideas.pacing import PassTuning, next_bar_close
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.service import IdeasService

DAY = (2026, 10, 22)          # a Thursday session (config/market_calendar.json)
TOKEN = 7
KITE_INTERVAL = {"5m": "5minute", "15m": "15minute"}
SETTLE = timedelta(seconds=PassTuning().bar_settle_s)


def ist(hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime(*DAY, hh, mm, ss, tzinfo=IST)


class Stack:
    """Decisions' bar read on market-data's cache with one clock. ``kite`` lists every SIMULATED Kite history call;
    each decisions read is sent ``queue`` after the pass start (its wait for a history-limiter slot)."""

    def __init__(self, traded: set[datetime], queue: timedelta) -> None:
        self.now, self.queue = ist(9, 15), queue
        self.traded, self.kite = traded, []
        self.market_data = hd.HistoryDays(None, now=lambda: self.now, wall=lambda: self.now.timestamp(),
                                          quiet=lambda _now: None)
        self.decisions = SimpleNamespace(cache=BarCache(), _history=self._orchestrator_history)

    async def _fetch(self, start: datetime, end: datetime) -> list:
        self.kite.append((start, end))
        return [[ts.isoformat(), 1, 2, 0.5, 1.5, 10] for ts in sorted(self.traded)
                if start <= ts.replace(tzinfo=None) <= end]

    async def read(self, caller: str, interval: str, start: datetime, end: datetime) -> list:
        return await self.market_data.get(TOKEN, KITE_INTERVAL[interval], start, end, False, self._fetch, caller=caller)

    async def _orchestrator_history(self, token, interval, start, end, urgent=True, deadline=None):
        self.now += self.queue                              # the limiter grant, as IdeasService._history's slot
        service_mod.HISTORY_SENT.set(self.now)
        rows = await self.read("orchestrator-candles", interval, start, end)
        return [Bar(hd.bar_open(r[0]).replace(tzinfo=IST), *r[1:]) for r in rows]

    def slow_pass(self, at: datetime, interval: str) -> list[Bar]:
        self.now = at
        return asyncio.run(IdeasService._bars(self.decisions, TOKEN, interval, ist(9, 15), at))

    def chart(self, at: datetime, interval: str) -> list:
        """Another reader (the server chart) of the same closed bars."""
        self.now = at
        return asyncio.run(self.read("server-chart", interval, ist(9, 15), completed_end(interval, at)))


def _session(queue_s: float, interval: str = "15m") -> Stack:
    """Slow passes on the live grid (every 5-minute close + bar_settle_s) from 10:20 to 11:05, each read sent
    ``queue_s`` after the pass start; the chart reads the same window 2 s after each read. Traded through the 10:00 bar
    only (Kite returns no bar for the later, untraded ones)."""
    step = int(interval[:-1])
    stack = Stack({ist(9, 15) + timedelta(minutes=step * i) for i in range(60)
                   if ist(9, 15) + timedelta(minutes=step * i) <= ist(10, 0)}, timedelta(seconds=queue_s))
    at = ist(10, 15, 30)
    while True:
        at = next_bar_close(at, 5) + SETTLE
        if at > ist(11, 5, 30):
            break
        bars = stack.slow_pass(at, interval)
        assert [b.ts for b in bars] == sorted(stack.traded)
        assert len(stack.chart(stack.now + timedelta(seconds=2), interval)) == len(stack.traded)
    return stack


def test_t2166_one_complete_margin_shared_by_market_data_and_the_decisions_bar_cache():
    grace = kite_history.HISTORY_COMPLETE_GRACE_SECONDS
    assert grace == kite_history.load_history_complete_grace_seconds() == 10.0
    assert barcache.ANSWERED_GRACE == timedelta(seconds=grace)
    assert hd.HISTORY_COMPLETE_GRACE_SECONDS is grace
    assert not hasattr(hd, "COMPLETE_GRACE_SECONDS")       # the old copy is gone
    assert hd.HistoryDays(None).stats()["limits"]["complete_grace_seconds"] == grace


def test_t2166_a_read_sent_after_the_margin_answers_the_just_closed_bar_and_kite_is_asked_once():
    """15-minute series read by every 5-minute slow pass (5 s after the close), each read sent 7 s into the pass (12 s
    after the close: the limiter queue). Old: the bar cache counted from the pass start (5 s < 10 s), so 10:35, 10:50
    and 11:05 asked Kite again for the untraded bar of the previous 15 minutes (7 calls). New: 4, one per new bar."""
    stack = _session(queue_s=7.0)
    calls = stack.market_data.stats()["by_caller"]["orchestrator-candles"]["upstream_calls"]
    assert calls == 4
    # market-data held what decisions read: the chart right after a pass that read a new bar is a hit (its other
    # reads re-check recent bars after TODAY_TTL_SECONDS, market-data's late-correction rule, unchanged)
    assert stack.market_data.stats()["by_caller"]["server-chart"]["hits"] >= 7


def test_t2166_a_read_sent_inside_the_margin_still_looks_again_on_the_next_pass():
    """A read sent 1 s into the pass (6 s after the close, inside the 10 s margin) is not an answer: a bar Kite
    publishes late is still seen on the next pass (the T-1976 rule, unchanged), so the old 7 calls stay."""
    stack = _session(queue_s=1.0)
    assert stack.market_data.stats()["by_caller"]["orchestrator-candles"]["upstream_calls"] == 7


def test_t2166_without_a_sent_time_the_pass_time_counts_as_before():
    cache = BarCache()
    start, now = ist(9, 15), ist(10, 30, 5)
    window = cache.fetch_window(TOKEN, "15m", start, now)
    cache.merge(TOKEN, "15m", start, [], replace=True)
    cache.answered(TOKEN, "15m", start, window, now, None)
    assert cache.fetch_window(TOKEN, "15m", start, ist(10, 35, 5)) is not None      # looked at again
    cache.answered(TOKEN, "15m", start, window, now, now - timedelta(seconds=30))   # an earlier time never widens
    assert cache.fetch_window(TOKEN, "15m", start, ist(10, 35, 5)) is not None
    cache.answered(TOKEN, "15m", start, window, now, now + timedelta(seconds=5))    # sent 10 s after the close
    assert cache.fetch_window(TOKEN, "15m", start, ist(10, 35, 5)) is None


def test_t2166_the_history_slot_records_when_the_read_was_sent(monkeypatch):
    """IdeasService._history's limiter slot sets HISTORY_SENT to the service clock at the grant; _bars passes it on."""
    granted_at = ist(10, 30, 12)

    class Limiter:
        async def wait(self, urgent=True, deadline=None):
            service.now = granted_at                        # the grant comes 7 s after the pass start

    async def fetch(**_kwargs):
        return []
    monkeypatch.setattr(candles_mod, "fetch_zerodha_candles", fetch)
    monkeypatch.setattr(bar_source, "read_candles",
                        lambda token, interval, start, end, *, history, **_kw: history(token, interval, start, end))
    seen = []
    cache = SimpleNamespace(fetch_window=lambda *a: (ist(10, 15), ist(10, 29, 59)), merge=lambda *a, **k: None,
                            answered=lambda *a: seen.append(a[-1]), bars=lambda *a: [])
    service = SimpleNamespace(limiter=Limiter(), history_calls={"other": 0}, manager=SimpleNamespace(client=None),
                              engine_bars=None, cache=cache, now=ist(10, 30, 5))
    service.clock = lambda: service.now
    service._history = lambda *a, **k: IdeasService._history(service, *a, **k)
    asyncio.run(IdeasService._bars(service, TOKEN, "15m", ist(9, 15), ist(10, 30, 5)))
    assert seen == [granted_at]


@pytest.mark.parametrize("text", ["", "history_complete_grace_seconds: -1\n", "history_complete_grace_seconds: x\n",
                                  "history_complete_grace_seconds: true\n"])
def test_t2166_a_missing_or_bad_margin_is_an_error_never_a_guess(tmp_path, text):
    path = tmp_path / "kite_limits.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        kite_history.load_history_complete_grace_seconds(path)
