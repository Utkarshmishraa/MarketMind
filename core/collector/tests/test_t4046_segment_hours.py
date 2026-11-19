"""T-4046 (live 17 Nov 2026 15:28): the collector judged its whole stream by the stocks' hours. From the stocks' close
(15:15, the closing auction) to the F&O close (15:40) the feed was not watched, a break left no gap and no hole on any
leased contract, readiness said OFF_MARKET and the raw capture "Market closed" while futures and options traded.
Now each segment is judged in its own session (config/session_schedule.yaml through shared.session): capture is expected
while any segment of the stream trades, a contract's hole follows the F&O session, and the stocks keep their own.
Each test fails on the old code. Fixed clocks, fake ports, the committed schedule; no Kite, no network."""
import asyncio
from datetime import timezone
from types import SimpleNamespace

import pyarrow  # noqa: F401
import polars  # noqa: F401
import duckdb  # noqa: F401
import numba  # noqa: F401

from collector import collector as col, service
from collector.collector import GapEvent, GapTracker
from collector.health import readiness, segment_view
from collector.leases import ContractRuntime
from collector.raw_capture import CaptureHealth
from collector.tests.fake_ticker import FakeTicker
from collector.tests.test_service import CAL, FakeGateway, at, make_cfg, make_engine

UTC = timezone.utc


def test_the_stream_is_in_session_to_the_fno_close_not_the_stock_close():
    # 6 Oct 2026, CAS era: stocks 09:15-15:15, futures and options 09:15-15:40 (both from the schedule)
    assert col.market_open(at(15, 14).timestamp()) and col.market_open(at(15, 20).timestamp())   # old: False at 15:20
    assert col.market_open(at(15, 39, 59).timestamp()) and not col.market_open(at(15, 40).timestamp())
    assert not col.market_open(at(9, 10).timestamp())
    assert service.capture_open(at(15, 20), CAL) and not service.capture_open(at(15, 40), CAL)
    assert not service.session_open(at(15, 20), CAL)                 # the stocks' own session: bars, signals, scanner
    assert not service.capture_open(at(15, 20), {})                  # an unverified calendar fails closed


def test_a_break_after_the_stock_close_is_a_gap_with_the_fno_minutes():
    gaps = GapTracker()
    gaps.mark_lost(at(15, 20, 10).timestamp())
    event = gaps.mark_restored(at(15, 21, 40).timestamp(), ["AAA", "NIFTY26OCT24500CE"])
    assert event is not None                                         # old: None, the break left no trace
    assert event.minutes == (at(15, 20), at(15, 21))
    gaps.mark_lost(at(15, 41).timestamp())                           # after the F&O close: nothing trades
    assert gaps.mark_restored(at(15, 43).timestamp(), ["AAA"]) is None


class _Collector:
    def __init__(self, symbols):
        self.gap_open_symbols = set(symbols)

    def clear_gap(self, symbols):
        self.gap_open_symbols -= set(symbols)


def _engine(tmp_path, clock):
    eng, _port, _gw = make_engine(tmp_path, clock)
    rt = service.SymbolRuntime("AAA", 11, "STOCK", False)
    rt.stack = object()
    eng.runtimes["AAA"] = rt
    contract = ContractRuntime(900, "NIFTY26OCT24500CE", "D", at(10, 0).timestamp(), 2, 1, False)
    eng.contracts[900] = contract
    eng.collector = _Collector(("AAA", contract.symbol))
    eng.auto_backfill = True
    eng.warmup.update(state="done")
    return eng, rt, contract


def test_a_break_in_the_closing_auction_marks_the_contract_and_leaves_the_stock_whole(tmp_path):
    clock = [at(15, 21, 40)]
    eng, stock, contract = _engine(tmp_path, clock)
    event = GapEvent(at(15, 20, 10).astimezone(UTC), clock[0].astimezone(UTC), 90.0, (at(15, 20), at(15, 21)),
                     ("AAA", contract.symbol))

    async def run():
        eng._on_gap(event)
        return len(eng.refill_tasks)

    refills = asyncio.run(run())
    assert contract.bar_holes[-1] == (at(15, 20), at(15, 22))        # old: no hole, its partial minutes were served
    assert stock.bar_holes == [] and stock.gap_pending is False      # old: gated, with a hole
    assert refills == 0 and eng._refill_due == {}                    # old: a whole-day refill of every symbol
    assert eng.collector.gap_open_symbols == set()


def test_a_break_across_the_stock_close_gives_each_series_its_own_minutes(tmp_path):
    clock = [at(15, 16, 30)]
    eng, stock, contract = _engine(tmp_path, clock)
    eng.auto_backfill = False
    minutes = tuple(at(15, m) for m in (13, 14, 15, 16))
    event = GapEvent(at(15, 13, 5).astimezone(UTC), clock[0].astimezone(UTC), 205.0, minutes, ("AAA", contract.symbol))
    eng._on_gap(event)
    assert stock.bar_holes == [(at(15, 13), at(15, 15))]             # its session ended 15:15; old: to 15:17
    assert contract.bar_holes[-1] == (at(15, 13), at(15, 17))
    assert stock.gap_pending is True


def _stats(cm_age, fo_age, tick_age=0.4):
    return {"ws": {"state": "connected"}, "last_tick_age_s": tick_age,
            "capture": {"connected": True, "down_s": None, "held": False, "spool_lag_ticks": 0},
            "segments": {"CM_CAS": {"last_update_age_s": cm_age, "instruments": 221},
                         "CM_NONCAS": {"last_update_age_s": cm_age, "instruments": 280},
                         "INDEX": {"last_update_age_s": cm_age, "instruments": 6},
                         "FO": {"last_update_age_s": fo_age, "instruments": 40}}}


def _health(tmp_path, now, stats):
    eng = service.Engine(make_cfg(tmp_path), mia_root=tmp_path, port=FakeTicker(), credentials=lambda: ("k", "t"),
                         now=lambda: now, gateway=FakeGateway(), calendar=CAL, auto_backfill=False)
    eng.collector = SimpleNamespace(stats=lambda: stats, consumer_errors=0, bar_lease_max=0)
    return eng.health()


def test_readiness_in_the_closing_auction_judges_fno_and_never_calls_stocks_late(tmp_path):
    body = _health(tmp_path, at(15, 28), _stats(cm_age=780.0, fo_age=0.3))     # stocks stopped at 15:15, by design
    ready, capture = body["readiness"], body["capture"]
    assert capture["state"] == "CAPTURING" and capture["in_session"] is True   # old: OFF_MARKET
    assert ready["state"] == "READY" and ready["ticks_flowing"] is True and ready["reasons"] == []
    cm, fo = ready["segments"]["CM_CAS"], ready["segments"]["FO"]
    assert (cm["phase"], cm["judged"], cm["updates_flowing"]) == ("closing_auction", False, None)
    assert (fo["phase"], fo["judged"], fo["updates_flowing"], fo["last_update_age_s"]) == ("continuous", True, True, 0.3)
    assert "closing auction to 15:35" in ready["session_text"] and "F&O open to 15:40" in ready["session_text"]
    assert body["session_open"] is False and body["market_data_state"] == "SESSION_CLOSED"   # the stock engine's own


def test_fno_is_judged_by_its_own_updates_while_stocks_tick(tmp_path):
    ready = _health(tmp_path, at(11, 0), _stats(cm_age=0.2, fo_age=95.0))["readiness"]
    assert ready["state"] == "NOT_READY" and ready["reasons"] == ["NO_TICKS: no F&O update within the stale limit"]
    assert ready["segments"]["CM_CAS"]["updates_flowing"] is True
    quiet = _health(tmp_path, at(11, 0), _stats(cm_age=0.2, fo_age=0.2))["readiness"]
    assert quiet["state"] == "READY"
    after = _health(tmp_path, at(15, 45), _stats(cm_age=1800.0, fo_age=300.0))
    assert after["capture"]["state"] == "OFF_MARKET" and after["readiness"]["state"] == "OFF_MARKET"


def test_an_unjudged_segment_never_reports_late():
    phases = {"CM_CAS": "continuous", "CM_NONCAS": "continuous", "INDEX": "continuous", "FO": "continuous"}
    view = segment_view(_stats(cm_age=500.0, fo_age=500.0), phases, 10.0)
    assert view["CM_CAS"]["updates_flowing"] is False and view["FO"]["updates_flowing"] is False
    assert view["CM_NONCAS"]["judged"] is False and view["INDEX"]["updates_flowing"] is None
    empty = segment_view({"segments": {"FO": {"last_update_age_s": None, "instruments": 0}}}, {"FO": "continuous"}, 10.0)
    assert empty["FO"]["judged"] is False                            # nothing of it on the socket: nothing to judge
    assert readiness({"ws": {"state": "connected"}}, {"state": "CAPTURING", "in_session": True,
                                                      "ticker_connected": True, "ticks_stale": False}, view)["state"] \
        == "NOT_READY"


def test_the_raw_capture_is_judged_to_the_fno_close():
    health = CaptureHealth(clock=lambda: at(15, 28).timestamp(), in_session=col.market_open, silent_after_s=600)
    health.note(at(15, 27, 58).timestamp(), 1, [{"instrument_token": 900, "exchange_timestamp": at(15, 27, 58)}])
    view = health.view(at(15, 28).timestamp(), expected=1, subscribed={900},
                       connections=[{"state": "connected"}], spool={}, since=at(15, 27).timestamp())
    assert view["in_session"] is True and view["word"] == "Capturing"          # old: "Market closed"


def test_the_collector_counts_each_segments_own_newest_update(tmp_path):
    from collector.tests.fake_ticker import kite_tick
    from collector.tests.test_collector import drain_now, make
    clock = [at(15, 20).timestamp()]
    c, fake, _ = make(tmp_path, clock=lambda: clock[0])
    c._apply_states()
    c._supervise()
    c._apply_states()
    fake.push([kite_tick(11, at(15, 14, 59), 100.0, 10)])            # a stock, before its close
    drain_now(c, lambda t: None)
    clock[0] = at(15, 25).timestamp()
    fake.push([kite_tick(77, at(15, 25), 24000.0, 10)])              # the index future trades on
    drain_now(c, lambda t: None)
    segments = c.stats()["segments"]
    assert segments["FO"] == {"last_update_age_s": 0.0, "instruments": 1}
    assert segments["CM_CAS"] == {"last_update_age_s": 300.0, "instruments": 3}
