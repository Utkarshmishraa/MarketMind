"""DB audit 17 Nov 2026: the strategy workbench read took 1.7-2.5 s because every upstream read (Kite's margin and
charges calculations per strategy and per single leg through market-data, the ideas event-risk read) was made one
after another. They now run concurrently, at most KITE_CALC_SLOTS in flight (one shared limiter sized from
core/config/kite_limits.yaml), with the same answers.

Fails on the old code: the reads never overlap (a barrier of all of them breaks: max in flight 1), and there is no
shared slot limiter. Every value is SIMULATED; fixed clock, no Kite, no network (httpx MockTransport), no orders."""
from __future__ import annotations

import threading
from pathlib import Path

import httpx
import yaml

from shared.contracts import event_risk as er
from trades import strategy_workbench as wb
from trades.tests.test_t3527_strategy_workbench import CHARGES, NOW, _bull_call, _pos, _store, book  # noqa: F401

WAIT_S = 2.0   # a barrier bound, never reached when the reads overlap


class _Overlap:
    """A market-data fake that counts the reads in flight and holds each at a barrier of ``parties``."""

    def __init__(self, parties: int):
        self.barrier = threading.Barrier(parties, timeout=WAIT_S)
        self.lock = threading.Lock()
        self.now = self.most = self.calls = 0

    def meet(self) -> None:
        with self.lock:
            self.now += 1
            self.calls += 1
            self.most = max(self.most, self.now)
        try:
            self.barrier.wait()
        except threading.BrokenBarrierError:
            pass
        finally:
            with self.lock:
                self.now -= 1

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.meet()
            if request.url.path == "/api/kite/charges/legs":
                return httpx.Response(200, json=CHARGES)
            return httpx.Response(200, json={"initial": 52000.0, "final": 31000.0, "benefit": 21000.0, "legs": [],
                                             "fetched_at": NOW.isoformat(), "source": "KITE", "basis": "calculation"})
        return httpx.MockTransport(handler)


def _two_strategies(book):  # noqa: F811
    _bull_call(book)
    _store(book.repo, _pos("naked", side="SELL", right="CE", strike=26000, avg=20.0, ltp=18.0,
                           opened="2026-11-13T02:00:00+00:00"))


def test_the_upstream_reads_of_one_workbench_read_run_at_the_same_time(book):  # noqa: F811
    _two_strategies(book)
    fake = _Overlap(parties=5)   # 2 margin + 2 charges calculations + the one event read

    def events(symbols, until, since, now):
        fake.meet()
        return {"contract": er.CONTRACT, "symbols": {}, "reason": "simulated"}

    body = wb.Workbench(book, wb.KiteReads(transport=fake.transport()), events=events).read(NOW)
    assert fake.most == 5 and fake.calls == 5            # old code: one at a time (most 1), each read once
    [spread] = body["strategies"]
    [naked] = body["single_legs"]
    assert spread["math"]["margin"]["final"] == 31000.0 and spread["math"]["charges"]["total"] == 55.2
    assert naked["math"]["margin"]["state"] == "ok" and naked["math"]["charges"]["source"] == "KITE"
    assert spread["math"]["event_risk"]                     # the event read reached the strategy


def test_one_shared_slot_limiter_bounds_the_calculations_in_flight(book, monkeypatch):  # noqa: F811
    _two_strategies(book)
    monkeypatch.setattr(wb, "_KITE_CALC_SLOTS", threading.BoundedSemaphore(2))
    fake = _Overlap(parties=2)
    body = wb.Workbench(book, wb.KiteReads(transport=fake.transport())).read(NOW)
    assert fake.calls == 4 and fake.most == 2              # never more than the limiter's slots at once
    assert body["single_legs"][0]["math"]["margin"]["final"] == 31000.0


def test_the_limiter_is_sized_from_the_kite_limits_file():
    limits = yaml.safe_load((Path(wb.__file__).resolve().parents[1] / "config" / "kite_limits.yaml")
                            .read_text(encoding="utf-8"))
    assert wb.KITE_CALC_SLOTS == max(1, int(limits["families"]["other"]["target_per_second"]))


def test_a_failed_calculation_keeps_its_label_and_is_asked_once(book):  # noqa: F811
    _two_strategies(book)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(503, json={"detail": "kite_session_expired"})

    body = wb.Workbench(book, wb.KiteReads(transport=httpx.MockTransport(handler))).read(NOW)
    assert len(seen) == 4                                   # the joins reuse the kept failure, never ask again
    for part in ("margin", "charges"):
        assert body["strategies"][0]["math"][part]["state"] == "not_read"
        assert body["strategies"][0]["math"][part]["reason"] == "market-data answered 503 (kite_session_expired)"


def test_concurrent_and_one_at_a_time_reads_say_the_same(book, monkeypatch):  # noqa: F811
    _two_strategies(book)
    fake = _Overlap(parties=1)
    together = wb.Workbench(book, wb.KiteReads(transport=fake.transport())).read(NOW)
    monkeypatch.setattr(wb, "_KITE_CALC_SLOTS", threading.BoundedSemaphore(1))
    alone = wb.Workbench(book, wb.KiteReads(transport=fake.transport())).read(NOW)
    assert together == alone
