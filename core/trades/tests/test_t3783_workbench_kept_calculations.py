"""T-3783 / T-3821 (perf capture 17-19 Nov 2026: the strategy workbench read p50 0.15 s, p95 2.9 s against 0.3 s; the
Trades page reads it every 15 s in session).

Root cause: Kite's margin and charges calculations were kept for kite_calcs.MARGIN_SECONDS, and the first page read
after that waited for every strategy's two calculations again (0.8-1 s each through market-data), so one read in eight
was slow all session. A kept answer younger than KEPT_SERVE_SECONDS is now served at once while one background read
per leg set replaces it; only a leg set with no answer that young is calculated while the read waits.

Fails on the old code: the read after MARGIN_SECONDS made its four calculations before it answered (the count below is
8 when the read returns, not 4), and KiteReads took no ``spawn``. Every value is SIMULATED; a pinned clock, no Kite, no
network (httpx MockTransport), no threads (the background read is run by the test), no orders."""
from __future__ import annotations

import httpx

from trades import strategy_workbench as wb
from trades.kite_calcs import MARGIN_SECONDS
from trades.tests.test_t3527_strategy_workbench import CHARGES, NOW, _bull_call, _pos, _store, book  # noqa: F401


class _Kite:
    """market-data's two calculation routes: counts the reads and answers the margin it is told to."""

    def __init__(self):
        self.calls: list[str] = []
        self.final = 31000.0

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.calls.append(request.url.path)
            if request.url.path == "/api/kite/charges/legs":
                return httpx.Response(200, json=CHARGES)
            return httpx.Response(200, json={"initial": 52000.0, "final": self.final, "benefit": 21000.0, "legs": [],
                                             "fetched_at": NOW.isoformat(), "source": "KITE", "basis": "calculation"})
        return httpx.MockTransport(handler)


def _bench(book, kite):  # noqa: F811
    _bull_call(book)
    _store(book.repo, _pos("naked", side="SELL", right="CE", strike=26000, avg=20.0, ltp=18.0,
                           opened="2026-11-13T02:00:00+00:00"))
    at, behind = [1000.0], []
    reads = wb.KiteReads(transport=kite.transport(), clock=lambda: at[0], spawn=behind.append)
    return wb.Workbench(book, reads), at, behind


def _margin(body) -> float:
    return body["strategies"][0]["math"]["margin"]["final"]


def test_a_read_after_the_kept_time_answers_from_the_kept_calculations(book):  # noqa: F811
    kite = _Kite()
    bench, at, behind = _bench(book, kite)
    assert _margin(bench.read(NOW)) == 31000.0
    assert len(kite.calls) == 4 and behind == []           # nothing kept yet: 2 margin + 2 charges, waited for

    at[0] += MARGIN_SECONDS + 1
    kite.final = 33000.0
    body = bench.read(NOW)
    assert len(kite.calls) == 4                             # old code: 8, every calculation made before the answer
    assert _margin(body) == 31000.0                         # the kept answer, with Kite's own fetched_at
    assert body["strategies"][0]["math"]["margin"]["fetched_at"] == NOW.isoformat()
    assert len(behind) == 4                                 # one background read per leg set and kind

    assert _margin(bench.read(NOW)) == 31000.0
    assert len(behind) == 4 and len(kite.calls) == 4        # a read while they run starts no second one

    for job in behind:
        job()
    assert len(kite.calls) == 8
    assert _margin(bench.read(NOW)) == 33000.0              # the next page read shows the new calculation
    assert len(kite.calls) == 8 and len(behind) == 4


def test_an_answer_older_than_the_serve_time_is_calculated_while_the_read_waits(book):  # noqa: F811
    kite = _Kite()
    bench, at, behind = _bench(book, kite)
    bench.read(NOW)
    at[0] += wb.KEPT_SERVE_SECONDS + 1
    kite.final = 35000.0
    assert _margin(bench.read(NOW)) == 35000.0              # too old to show: read now, as before
    assert len(kite.calls) == 8 and behind == []


def test_the_serve_time_covers_the_page_s_slowest_poll():
    off_market_poll_seconds = 15 * 60                       # core/web/lib/poll-cadence OFF_MARKET_POLL_MS
    assert wb.KEPT_SERVE_SECONDS > off_market_poll_seconds > MARGIN_SECONDS


def test_a_background_read_that_fails_frees_its_leg_set(book):  # noqa: F811
    kite = _Kite()
    bench, at, behind = _bench(book, kite)
    bench.read(NOW)
    at[0] += MARGIN_SECONDS + 1
    bench.read(NOW)
    reads = bench.kite
    first, reads.transport = behind[0], httpx.MockTransport(lambda request: (_ for _ in ()).throw(RuntimeError("x")))
    first()                                                 # strategy_math says a transport failure as not_read
    assert len(reads._reading) == 3                         # that leg set may be read again
