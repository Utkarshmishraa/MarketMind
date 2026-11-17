"""T-3593: a stock's first 1-minute bar comes from Kite's SETTLED candle once it is final (shared.session finality), read
once per stock in the normal Kite lane; until then every reader says "provisional (live ticks)"; a signal already sent
keeps its levels and a later correction is a note. Each engine test fails on the old code (no first-bar read at all: the
tick-built first bar stayed in the series all day). SIMULATED bars and fetches, fixed clock; no Kite, no network."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pyarrow  # noqa: F401
import polars  # noqa: F401
import duckdb  # noqa: F401
import numba  # noqa: F401

import shared.session
from collector import bars, first_bar, scanner, service
from collector.tests.test_service import DAY, at
from collector.tests.test_t2494_gap_refill import _engine
from collector.types import Bar, Condition, Signal

OPEN = at(9, 15)
TICKS = Bar("AAA", "1m", OPEN, 100.0, 100.4, 99.9, 100.2, 9000, "TICKS", 40)        # the stream missed the auction low
KITE = Bar("AAA", "1m", OPEN, 100.0, 100.4, 99.2, 100.2, 9100, "HIST", 0)          # Kite's settled candle: low 99.20


def _rig(tmp_path, clock, candles):
    calls = []

    async def fetch(token, symbol, start, end, limiter, caller=None, log_each=True):
        calls.append((symbol, start, end, caller))
        return list(candles)
    eng, rt = _engine(tmp_path, clock, fetch)
    eng.parquet = None
    eng.session_day = DAY
    eng._mods["bars"] = SimpleNamespace(reconcile=bars.reconcile)       # the engine's own rule, not a stub
    built = []
    # later wins per minute, as service._build_series merges today's bars
    eng._build_series = lambda _sym, _history, today, *_rest: built.append(
        sorted({b.ts_open: b for b in today}.values(), key=lambda b: b.ts_open)) or object()
    rt.today = [TICKS, Bar("AAA", "1m", at(9, 16), 100.2, 100.3, 100.1, 100.2, 800, "TICKS", 9)]
    rt.scan = scanner.SymbolScan("AAA", 11, "STOCK", eng.cfg.scanner)
    index = service.SymbolRuntime("NIFTY 50", 99, "INDEX", True)
    index.stack = object()
    eng.runtimes["NIFTY 50"] = index
    return eng, rt, calls, built


async def _pass(eng, now):
    eng._first_bar_due(now)
    while eng.refill_tasks:
        await asyncio.gather(*list(eng.refill_tasks))


def test_the_first_bar_is_final_at_its_end_plus_the_one_settle_bound():
    assert shared.session.first_bar_final_at(OPEN) == OPEN + timedelta(minutes=1, seconds=shared.session.BAR_SETTLE_SECONDS)
    assert shared.session.first_bar_final_at(OPEN) == at(9, 21)


def test_kites_settled_first_candle_replaces_the_tick_built_one_once_final(tmp_path):
    clock = [at(9, 20, 59)]
    eng, rt, calls, built = _rig(tmp_path, clock, [KITE])
    asyncio.run(_pass(eng, clock[0]))
    assert calls == [] and eng.first_bar_record("AAA") is None           # not final yet: nothing read, provisional
    assert first_bar.view(eng.first_bar_record("AAA"))["basis"] == first_bar.PROVISIONAL

    clock[0] = at(9, 21, 5)
    asyncio.run(_pass(eng, clock[0]))
    # the stock only (not the index), the normal lane; T-3860: [open, open + 59 s], never the empty [open, open]
    assert calls == [("AAA", OPEN, OPEN + timedelta(seconds=59), first_bar.FIRST_BAR_CALLER)]
    (today,) = built
    assert today[0].l == 99.2 and today[0].source == "HIST"              # old code: the tick-built low 99.90 stayed
    rec = eng.first_bar_record("AAA")
    assert rec["state"] == "SETTLED" and rec["moved"] == ["l"] and rec["note"] is None   # nothing was sent before
    assert rt.scan.view(eng.cfg.scanner, clock[0].timestamp())["orb"]["first_bar"]["basis"] == first_bar.SETTLED
    asyncio.run(_pass(eng, clock[0] + timedelta(minutes=5)))
    assert len(calls) == 1                                               # read once a day


def test_no_kite_candle_yet_stays_provisional_and_is_asked_again_after_the_retry_wait(tmp_path):
    clock = [at(9, 21, 5)]
    eng, rt, calls, built = _rig(tmp_path, clock, [])
    asyncio.run(_pass(eng, clock[0]))
    rec = eng.first_bar_record("AAA")
    assert rec["state"] == "PROVISIONAL" and rec["attempts"] == 1 and built == []
    assert rt.scan.view(eng.cfg.scanner, clock[0].timestamp())["orb"]["first_bar"]["basis"] == first_bar.PROVISIONAL
    asyncio.run(_pass(eng, clock[0] + timedelta(seconds=30)))
    assert len(calls) == 1                                               # inside the retry wait
    asyncio.run(_pass(eng, clock[0] + timedelta(seconds=first_bar.RETRY_S)))
    assert len(calls) == 2


def _signal():
    return Signal(signal_id="s1", symbol="AAA", token=11, side="PE", session=DAY.isoformat(), trigger_bar=TICKS,
                  trigger_close=99.85, invalidation=100.4, pdc=None,
                  conditions=(Condition("c0", "close below the opening range", True, None, None),), config_hash="h",
                  family="S01_ORB")


def test_a_signal_sent_on_the_provisional_bar_keeps_its_levels_and_the_correction_is_a_note(tmp_path):
    clock = [at(9, 20)]
    eng, rt, _calls, _built = _rig(tmp_path, clock, [KITE])
    sent = []

    async def deliver(sig):
        sent.append(sig)
        return {"delivery": "observe"}
    eng.gateway = SimpleNamespace(deliver=deliver)
    asyncio.run(eng._deliver(_signal()))
    (sig,) = sent
    assert sig.data_quality["first_bar"]["basis"] == first_bar.PROVISIONAL                 # old code: no label
    assert sig.conditions[-1].id == "first_bar_basis" and "provisional" in sig.conditions[-1].label
    assert (sig.trigger_close, sig.invalidation) == (99.85, 100.4)

    clock[0] = at(9, 21, 5)
    asyncio.run(_pass(eng, clock[0]))
    note = eng.first_bar_record("AAA")["note"]
    assert "low 99.90 -> 99.20" in note and "keep the levels they were sent with" in note
    assert (sent[0].trigger_close, sent[0].invalidation) == (99.85, 100.4)                # never changed
    assert rt.scan.view(eng.cfg.scanner, clock[0].timestamp())["orb"]["first_bar"]["note"] == note


def test_label_and_records_are_pure():
    settled = first_bar.settle(TICKS, KITE, at(9, 21), sent=0)
    signed = first_bar.label_signal(_signal(), settled)
    assert signed.data_quality["first_bar"] == {"basis": first_bar.SETTLED, "state": "SETTLED", "note": None}
    assert "settled first candle" in signed.conditions[-1].label
    assert first_bar.settle(None, KITE, at(9, 21), sent=2)["note"] is None                 # nothing tick-built to move
    gave_up = first_bar.pending(first_bar.ATTEMPTS, "LookupError", at(9, 30))
    assert gave_up["state"] == "GAVE_UP" and not first_bar.wanted(gave_up, at(15, 0))
