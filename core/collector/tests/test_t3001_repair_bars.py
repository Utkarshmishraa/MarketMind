"""T-3001: the one-off repair of stored 1-minute bars of a past day's window from Kite history (2 Nov 11:03-11:07, left
partial by the stream drop). Dry run writes nothing; --apply replaces only the window's differing or missing minutes,
keeps an index's stored volume and backs the file up first. SIMULATED bars in a temporary store; no Kite, no network."""
import asyncio
from datetime import date, datetime, timedelta

import pyarrow  # noqa: F401

from collector import repair_bars
from collector.bars import IST
from collector.store import ParquetStore
from collector.types import Bar

DAY = date(2026, 11, 2)
START, END = datetime(2026, 11, 2, 11, 3, tzinfo=IST), datetime(2026, 11, 2, 11, 7, tzinfo=IST)


def bar(sym, minute, c, v=100, source="TICKS", n=30):
    ts = datetime(2026, 11, 2, 11, 0, tzinfo=IST) + timedelta(minutes=minute)
    return Bar(sym, "1m", ts, c, c + 1, c - 1, c, v, source, n)


def _store(tmp_path):
    store = ParquetStore(tmp_path)
    # minutes 0..9; 11:03 and 11:04 partial (wrong high / few ticks), 11:05 missing
    stock = [bar("AAA", m, 100 + m, n=2 if m in (3, 4) else 30) for m in range(10) if m != 5]
    stock[3] = Bar("AAA", "1m", stock[3].ts_open, 103, 103.2, 102, 103, 10, "TICKS", 2)
    store.write_bars("AAA", DAY, stock)
    index = [bar("NIFTY 50", m, 24000 + m, v=5000) for m in range(10)]
    index[4] = Bar("NIFTY 50", "1m", index[4].ts_open, 24004, 24050, 24003, 24004, 5000, "TICKS", 3)
    store.write_bars("NIFTY 50", DAY, index)
    return store


def kite(symbol):
    base = 24000 if symbol == "NIFTY 50" else 100
    return [bar(symbol, m, base + m, v=0 if symbol == "NIFTY 50" else 100, source="HIST", n=0) for m in range(0, 12)]


async def fetch(token, symbol, a, b):
    return kite(symbol)


def run(store, apply):
    return asyncio.run(repair_bars.repair(store, DAY, START, END, {"AAA": ("AAA", 1), "NIFTY_50": ("NIFTY 50", 2)},
                                          fetch, tolerance_pct=0.05, volume_tolerance_pct=2.0, apply=apply))


def test_dry_run_reports_the_window_and_writes_nothing(tmp_path):
    store = _store(tmp_path)
    before = {s: store.read_bars(s, DAY) for s in ("AAA", "NIFTY 50")}
    out = run(store, apply=False)
    assert out["symbols"]["AAA"]["replace"] == ["11:03"] and out["symbols"]["AAA"]["add"] == ["11:05"]
    assert out["symbols"]["NIFTY_50"]["replace"] == ["11:04"] and out["changed"] == 3
    assert {s: store.read_bars(s, DAY) for s in ("AAA", "NIFTY 50")} == before
    assert not list(tmp_path.rglob("*.bak-t3001"))


def test_apply_fixes_only_the_window_keeps_index_volume_and_backs_up(tmp_path):
    store = _store(tmp_path)
    run(store, apply=True)
    aaa = {b.ts_open.astimezone(IST).strftime("%H:%M"): b for b in store.read_bars("AAA", DAY)}
    assert aaa["11:03"].h == 104 and aaa["11:03"].source == "HIST"
    assert aaa["11:05"].source == "HIST_BACKFILL" and aaa["11:09"].source == "TICKS"
    assert "11:10" not in aaa                                           # Kite's minutes outside the window stay out
    nifty = {b.ts_open.astimezone(IST).strftime("%H:%M"): b for b in store.read_bars("NIFTY 50", DAY)}
    assert nifty["11:04"].h == 24005 and nifty["11:04"].v == 5000       # the index future's volume is kept
    assert len(list(tmp_path.rglob("*.bak-t3001"))) == 2
    assert run(store, apply=True)["changed"] == 0                       # a second run changes nothing


def test_today_is_refused():
    import pytest
    with pytest.raises(SystemExit, match="past day"):
        repair_bars.main(["--day", datetime.now(IST).date().isoformat(), "--from", "11:03", "--to", "11:07"])


def test_apply_is_refused_in_the_change_freeze(monkeypatch):
    """T-3001 prepared run: --apply writes live data, so it stops while the change freeze holds (fixed clock: Mon 16
    Nov 2026 10:00 IST, a session) before any store or network is touched; 20:00 the same day is allowed."""
    import pytest

    import shared.session
    real = shared.session.live_data_write_refusal
    held, quiet = datetime(2026, 11, 16, 10, 0, tzinfo=IST), datetime(2026, 11, 16, 20, 0, tzinfo=IST)
    assert real(quiet, "x") is None and "change freeze" in real(held, "x")
    monkeypatch.setattr(shared.session, "live_data_write_refusal", lambda now, what, schedule=None: real(held, what, schedule))
    with pytest.raises(SystemExit, match="change freeze"):
        repair_bars.main(["--day", "2026-11-02", "--from", "11:03", "--to", "11:07", "--source", "archive", "--apply"])
