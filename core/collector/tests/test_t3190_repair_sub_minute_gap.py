"""T-3190: a stream drop shorter than one minute leaves no minute missing (the capture check lists nothing lost) but the
minutes it touched hold only part of their ticks. ``--partial`` corrects, off-market and from Kite's candles on disk, only
the bars that sit inside Kite's candle (narrower range, less volume), adds a minute Kite has and the store does not, and
never overwrites a stored bar that is fuller than Kite's candle, nor writes a Kite candle that is not a sound bar.
SIMULATED bars in a temporary store; no Kite, no network. Fails on the old code: no --partial, no window_plan."""
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pyarrow  # noqa: F401
import pytest

import shared.data_dirs
from collector import config, instruments, repair_bars
from collector.bars import IST
from collector.store import ParquetStore
from collector.types import Bar

DAY = date(2026, 11, 2)


def fixed_clock(at: datetime):
    """repair_bars reads datetime.now(IST); a subclass whose now() is ``at`` (17 Nov: the real clock made --apply fail
    inside every session, where the change freeze refuses it)."""
    class _Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at.astimezone(tz) if tz else at
    return _Clock


OFF_MARKET = datetime(2026, 11, 3, 20, 0, tzinfo=IST)     # Tuesday evening, after the session
IN_SESSION = datetime(2026, 11, 3, 11, 0, tzinfo=IST)     # Tuesday 11:00, inside the change freeze
T0 = datetime(2026, 11, 2, 11, 0, tzinfo=IST)


def bar(minute, o, h, l, c, v, source="TICKS", n=30, sym="AAA"):
    return Bar(sym, "1m", T0 + timedelta(minutes=minute), o, h, l, c, v, source, n)


def kite():
    return [bar(m, 100, 102, 98, 101, 1000, "HIST", 0) for m in range(6)]


def stored():
    return [bar(0, 100, 102, 98, 101, 1000),          # complete: matches Kite
            bar(1, 100, 101, 99, 100.5, 400, n=9),    # a 20-second drop: inside Kite's candle -> replaced
            bar(2, 100, 103, 97, 101, 1500),          # fuller than Kite's candle (wider, more volume) -> kept
            bar(4, 100, 102, 98, 101, 1000)]          # 11:03 missing -> added; 11:05 has no stored bar either


def _fix(stored_bars, hist):
    return repair_bars.window_plan(stored_bars, hist, T0, T0 + timedelta(minutes=5), 0.05, 2.0, partial_only=True)


def test_only_a_shortened_bar_is_replaced_and_a_fuller_one_is_kept():
    fixes, kept = _fix(stored(), kite())
    by = {to.ts_open.astimezone(IST).strftime("%H:%M"): to for to in fixes}
    assert sorted(by) == ["11:01", "11:03", "11:05"]
    assert by["11:01"].source == "HIST" and by["11:01"].v == 1000 and by["11:01"].h == 102
    assert by["11:03"].source == "HIST_BACKFILL"
    assert [b.ts_open.astimezone(IST).strftime("%H:%M") for b in kept] == ["11:02"]


def test_a_kite_candle_that_is_not_a_sound_bar_is_never_written():
    hist = kite()
    hist[1] = bar(1, 100, 99, 98, 101, 1000, "HIST", 0)                   # high below the close
    hist[3] = bar(3, 0, 0, 0, 0, 0, "HIST", 0)                            # empty candle
    fixes, _ = _fix(stored(), hist)
    assert sorted(b.ts_open.astimezone(IST).strftime("%H:%M") for b in fixes) == ["11:05"]
    # the window modes keep their old reach but drop an unsound candle too
    fixes, _ = repair_bars.window_plan(stored(), hist, T0, T0 + timedelta(minutes=5), 0.05, 2.0)
    assert "11:01" not in {b.ts_open.astimezone(IST).strftime("%H:%M") for b in fixes}


def test_an_index_candle_without_volume_is_judged_on_prices_and_keeps_the_stored_volume():
    hist = [bar(0, 100, 102, 98, 101, 0, "HIST", 0, sym="NIFTY 50")]
    mine = [bar(0, 100, 101, 99, 100.5, 7000, sym="NIFTY 50")]
    fixes, kept = repair_bars.window_plan(mine, hist, T0, T0, 0.05, 2.0, partial_only=True)
    assert len(fixes) == 1 and fixes[0].v == 7000 and fixes[0].h == 102 and not kept


def _setup(tmp_path, monkeypatch):
    data, engine = tmp_path / "data", tmp_path / "engine"
    store = ParquetStore(engine)
    store.write_bars("AAA", DAY, stored())
    archive = data / "minute_history" / "minute"
    archive.mkdir(parents=True)
    candles = [[b.ts_open.isoformat(), b.o, b.h, b.l, b.c, b.v] for b in kite()]
    (archive / "AAA.json").write_text(json.dumps({"symbol": "AAA", "source": "KITE_HISTORICAL", "candles": candles}))
    cfg = SimpleNamespace(data_root=engine, reconcile=SimpleNamespace(tolerance_pct=0.05, volume_tolerance_pct=2.0),
                          warmup=SimpleNamespace(rest_calls_per_second=3))
    monkeypatch.setattr(config, "load_config", lambda *a, **k: cfg)
    monkeypatch.setattr(instruments.IdentityBook, "for_day",
                        classmethod(lambda cls, *a, **k: SimpleNamespace(by_token={}, source="none")))
    monkeypatch.setattr(shared.data_dirs, "BACKTEST_DATA_DIR", data)
    monkeypatch.setattr(repair_bars, "datetime", fixed_clock(OFF_MARKET))
    return store


def test_partial_dry_run_then_apply_from_the_archive(tmp_path, monkeypatch, capsys):
    store = _setup(tmp_path, monkeypatch)
    before = store.read_bars("AAA", DAY)
    assert repair_bars.main(["--day", DAY.isoformat(), "--partial", "--source", "archive"]) == 0
    out = capsys.readouterr().out
    assert "AAA: replace 11:01; add 11:03,11:05" in out and "kept (fuller than Kite's candle) 11:02" in out
    assert "DRY RUN" in out and store.read_bars("AAA", DAY) == before
    repair_bars.main(["--day", DAY.isoformat(), "--partial", "--source", "archive", "--apply"])
    after = {b.ts_open.astimezone(IST).strftime("%H:%M"): b for b in store.read_bars("AAA", DAY)}
    keep = {b.ts_open: b for b in before}
    assert after["11:01"].source == "HIST" and after["11:01"].v == 1000
    assert after["11:02"] == keep[after["11:02"].ts_open] and after["11:00"] == keep[after["11:00"].ts_open]
    assert len(list(tmp_path.rglob("*.bak-t3001"))) == 1


def test_partial_takes_no_window(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match="whole stored day"):
        repair_bars.main(["--day", DAY.isoformat(), "--partial", "--from", "11:00", "--to", "11:05"])
