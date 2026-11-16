"""T-2891 (live check 6 Nov 2026, off-market): the first Day review read of 5 Nov took 2.8 s, of 4 and 3 Nov over 25 s
(budget 500 ms), repeats 0.06-0.44 s.

Root cause, from the code and the 6 Nov volume copy: three things stacked. (1) recorded.session_source parsed each
underlying's WHOLE 5-minute history (8 yearly gzip files, 150 underlyings) for a session older than the last two, which
is why 3 and 4 Nov were so much slower than 5 Nov. (2) A kept body was tied to the state of those files, and the
after-close fetch rewrites every symbol's current-year file, so all kept bodies went stale every evening. (3) Only the
last completed session was ever warmed. SIMULATED bars and stores, a ManualClock, no network, no wall clock."""
from __future__ import annotations

import asyncio
import gzip
import json
import threading
from pathlib import Path

import httpx
from fastapi import FastAPI

from backtest.core import load_config, recorded
from backtest.core.coverage import holds_session
from backtest.core.data import Cache
from ideas import clock as clk
from ideas import session_outcomes_inputs as soi
from ideas import day_review as dr
from ideas import day_review_router
from ideas.tests.test_t1594_day_review import AFTER_CLOSE, NEXT_0915, ist, session, stores  # noqa: F401
from ideas.tests.test_t236_session_outcomes import DAY
from ideas.tests.test_t2891_settled_session_reads import _stamps, counting_build


def _partition(root: Path, symbol: str, year: str, days: list[str]) -> Path:
    cache = Cache(root, load_config())
    folder = cache.partition_dir("5minute", symbol)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{year}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump({"candles": [[f"{d}T09:15:00+0530", 1, 2, 0, 1, 10] for d in days]}, handle)
    return path


def test_an_old_session_is_found_without_parsing_the_whole_history(tmp_path, monkeypatch):
    _partition(tmp_path, "ABB", "2025", ["2025-12-30"])
    _partition(tmp_path, "ABB", "2026", ["2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"])
    cache = Cache(tmp_path, load_config())

    def whole_history(*_a, **_k):
        raise AssertionError("old code: every yearly file parsed for one label")
    monkeypatch.setattr(cache, "bars", whole_history)
    monkeypatch.setattr(cache, "candles", whole_history)
    from datetime import date
    assert recorded.session_source(cache, "ABB", date(2026, 11, 2), set()) == recorded.KITE
    assert recorded.session_source(cache, "ABB", date(2026, 11, 1), set()) == recorded.MISSING
    assert recorded.session_source(cache, "ABB", date(2026, 11, 1), {"ABB"}) == recorded.RECORDED_LIVE


def test_holds_session_reads_only_the_sessions_year(tmp_path):
    other = _partition(tmp_path, "ABB", "2025", ["2025-11-03"])
    _partition(tmp_path, "ABB", "2026", ["2026-11-04"])
    cache = Cache(tmp_path, load_config())
    other.write_bytes(b"not gzip")                                         # a read of this file would be skipped
    assert holds_session(cache, "5minute", "ABB", "2026-11-04") is True
    assert holds_session(cache, "5minute", "ABB", "2025-11-03") is False   # its year's file is the one read


def _kite_sources(monkeypatch, source: str = "KITE") -> None:
    monkeypatch.setattr(dr, "bar_sources", lambda symbols, day: {
        "status": "OK", "symbols": {s: {"source": source, "words": "x"} for s in symbols if s}})


def test_a_body_all_on_kite_history_survives_the_evening_rewrite_of_the_files(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    calls = counting_build(monkeypatch)
    files = {"v": "a"}
    _stamps(monkeypatch, files)
    _kite_sources(monkeypatch)
    dr.invalidate()
    with clk.use(clk.ManualClock(NEXT_0915)):
        dr.view(s, ledger, marks, DAY, costs_cfg=None)
        dr.invalidate()
        files["v"] = "b"                                                    # old code: a second build
        assert dr.view(s, ledger, marks, DAY, costs_cfg=None)["kept"]["kept"] is True
    assert len(calls) == 1
    dr.invalidate()


def test_a_body_with_a_session_not_on_kite_history_still_follows_the_files(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    calls = counting_build(monkeypatch)
    files = {"v": "a"}
    _stamps(monkeypatch, files)
    _kite_sources(monkeypatch, recorded.RECORDED_LIVE)
    dr.invalidate()
    with clk.use(clk.ManualClock(NEXT_0915)):
        dr.view(s, ledger, marks, DAY, costs_cfg=None)
        dr.invalidate()
        files["v"] = "b"                                                    # a backfill may turn it into Kite history
        dr.view(s, ledger, marks, DAY, costs_cfg=None)
    assert len(calls) == 2
    dr.invalidate()


def test_fill_keeps_earlier_sessions_off_market_once_and_builds_nothing_in_session(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    calls = counting_build(monkeypatch)
    _stamps(monkeypatch, {"v": "a"})
    _kite_sources(monkeypatch)
    dr.invalidate()
    with clk.use(clk.ManualClock(NEXT_0915)):
        assert dr.fill_kept(s, ledger, marks, NEXT_0915.date()) == 0        # the market is open: its CPU stays with it
    assert calls == []
    late = ist(NEXT_0915.date(), "16:30")
    with clk.use(clk.ManualClock(late)):
        built = dr.fill_kept(s, ledger, marks, NEXT_0915.date())
        assert built == dr.DISK_MAX_SESSIONS - 1 == len(calls) and calls[0] == DAY   # newest first, bounded
        assert dr.fill_kept(s, ledger, marks, NEXT_0915.date()) == 0        # stops at the first one already kept
        dr.invalidate()
        assert dr.view(s, ledger, marks, DAY, costs_cfg=None)["kept"]["kept"] is True
    dr.invalidate()


def test_the_default_read_fills_earlier_sessions_off_the_event_loop(tmp_path, monkeypatch):
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    monkeypatch.setattr(soi, "outcome_costs", lambda: None)
    filled, loop_thread = [], []

    def fill(_store, _ledger, _marks, latest, costs_cfg=None):
        filled.append((latest, threading.get_ident()))
    monkeypatch.setattr(dr, "fill_kept", fill)
    app = FastAPI()
    app.include_router(day_review_router.build_router(s, tmp_path / "i.sqlite3", ledger=ledger, feedback=marks))

    async def reads():
        loop_thread.append(threading.get_ident())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            one = await c.get(f"/api/ideas/day-review?session={DAY.isoformat()}")
            none_yet = len(filled)
            other = await c.get("/api/ideas/day-review")
            for _ in range(100):
                if filled:
                    break
                await asyncio.sleep(0)
                await asyncio.to_thread(lambda: None)
            return one.status_code, none_yet, other.status_code
    dr.invalidate()
    with clk.use(clk.ManualClock(AFTER_CLOSE)):
        got = asyncio.run(reads())
    assert got == (200, 0, 200)                                             # a named session's read fills nothing
    assert len(filled) == 1 and filled[0][1] != loop_thread[0]
    dr.invalidate()


def test_a_nightly_ledger_rerun_on_the_same_rows_keeps_the_past_body(tmp_path, monkeypatch):
    """Live 12 Nov 09:12: cold reads of 4-9 Nov took 1.9-3.2 s in session. The nightly ledger re-writes every earlier
    session still holding an OPEN row with a new built_at although its rows are the same; the kept body was tied to
    built_at. Old code: the read after the rerun built again (2 builds)."""
    from ideas import paper_ledger as pl
    from option_charges import load_costs
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    _stamps(monkeypatch, {"v": "a"})
    _kite_sources(monkeypatch)
    with clk.use(clk.ManualClock(AFTER_CLOSE)):
        pl.run(s, ledger, DAY, load_costs(), tape_roots=[])
    first = dr.ledger_version(ledger, DAY.isoformat())
    calls = counting_build(monkeypatch)
    dr.invalidate()
    with clk.use(clk.ManualClock(NEXT_0915)):
        dr.view(s, ledger, marks, DAY, costs_cfg=None)
    late = ist(NEXT_0915.date(), "16:30")
    with clk.use(clk.ManualClock(late)):
        pl.run(s, ledger, DAY, load_costs(), tape_roots=[])                  # the nightly rerun: same rows, new built_at
    assert first is not None and dr.ledger_version(ledger, DAY.isoformat()) == first
    assert calls[0] == DAY
    calls.clear()                                                            # the ledger run builds outcomes too
    dr.invalidate()                                                          # the night rest empties the memory
    with clk.use(clk.ManualClock(late)):
        assert dr.view(s, ledger, marks, DAY, costs_cfg=None)["kept"]["kept"] is True
    assert calls == []
    dr.invalidate()


def test_the_fill_rebuilds_a_stale_body_behind_a_fresh_one(tmp_path, monkeypatch):
    """Live 12 Nov: the fill stopped at the first session holding any kept body, so an older session whose kept body went
    stale waited for its first read in session to be rebuilt. Old code: the second fill built nothing."""
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    calls = counting_build(monkeypatch)
    _stamps(monkeypatch, {"v": "a"})
    _kite_sources(monkeypatch)
    dr.invalidate()
    late = ist(NEXT_0915.date(), "16:30")
    with clk.use(clk.ManualClock(late)):
        dr.fill_kept(s, ledger, marks, NEXT_0915.date())
        assert calls[0] == DAY
        older = calls[3]
        stale = marks.kept_body(older.isoformat())
        marks.keep_body(older.isoformat(), "an older data stamp", stale[1], stale[2])   # its data moved since
        calls.clear()
        assert dr.fill_kept(s, ledger, marks, NEXT_0915.date()) == 1
        assert calls == [older]
    dr.invalidate()


def test_a_rebuild_in_session_reuses_the_kept_bar_sources_when_their_files_are_unchanged(tmp_path, monkeypatch):
    """Live 13 Nov in session: first reads of 12 Nov 1.06 s, 11 Nov 2.22 s. A carried-over idea's new event moves the
    past session's data stamp, so the body is rebuilt; old code: the rebuild re-read every underlying's bar sources (a
    new process each time) although their files had not changed (2 reads below)."""
    s = session(tmp_path)
    ledger, marks = stores(tmp_path)
    calls = counting_build(monkeypatch)
    files = {"v": "a"}
    _stamps(monkeypatch, files)
    reads = []

    def sources(symbols, day):
        reads.append(day)
        return {"status": "OK", "symbols": {x: {"source": recorded.RECORDED_LIVE, "words": "x"} for x in symbols if x}}
    monkeypatch.setattr(dr, "bar_sources", sources)
    version = {"n": 0}
    real = s.session_version
    monkeypatch.setattr(s, "session_version", lambda iso: (*real(iso), version["n"]))
    dr.invalidate()
    with clk.use(clk.ManualClock(NEXT_0915)):
        first = dr.view(s, ledger, marks, DAY, costs_cfg=None)
        version["n"] = 1                                                    # a carried idea got an event today
        again = dr.view(s, ledger, marks, DAY, costs_cfg=None)
        assert len(calls) == 2 and len(reads) == 1                          # cards rebuilt, bar sources kept
        assert again["bar_sources"] == first["bar_sources"]
        version["n"] = 2
        files["v"] = "b"                                                    # the files moved: read them again
        dr.view(s, ledger, marks, DAY, costs_cfg=None)
        assert len(reads) == 2
    dr.invalidate()
