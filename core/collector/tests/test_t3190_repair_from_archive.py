"""T-3190: after a stream drop, the collector's stored 1-minute bars of a past day are corrected off-market from Kite's
candles already on disk (the minute archive the capture recovery fills), for exactly the symbols and windows the day's
capture check found lost. Dry run first and writes nothing; --apply backs each bars file up first; the archive, the
capture file and the raw capture are only read; a symbol the archive lacks is reported, never guessed. SIMULATED bars in
a temporary store; no Kite, no network."""
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pyarrow  # noqa: F401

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


def bar(sym, minute, c, v=100, source="TICKS", n=30):
    ts = datetime(2026, 11, 2, 11, 0, tzinfo=IST) + timedelta(minutes=minute)
    return Bar(sym, "1m", ts, c, c + 1, c - 1, c, v, source, n)


def _setup(tmp_path, monkeypatch):
    data, engine = tmp_path / "data", tmp_path / "engine"
    store = ParquetStore(engine)
    stock = [bar("AAA", m, 100 + m) for m in range(10) if m != 5]                 # 11:05 lost in the drop
    stock[3] = Bar("AAA", "1m", stock[3].ts_open, 103, 103.2, 102, 103, 10, "TICKS", 2)   # 11:03 partial
    store.write_bars("AAA", DAY, stock)
    store.write_bars("BBB", DAY, [bar("BBB", m, 50 + m) for m in range(10) if m != 4])
    archive = data / "minute_history" / "minute"
    archive.mkdir(parents=True)
    candles = [[(datetime(2026, 11, 2, 11, 0, tzinfo=IST) + timedelta(minutes=m)).isoformat(), 100 + m, 101 + m,
                99 + m, 100 + m, 100] for m in range(12)]
    candles.append(["2026-11-03T11:05:00+05:30", 1, 1, 1, 1, 1])                   # another day: never read
    (archive / "AAA.json").write_text(json.dumps({"symbol": "AAA", "source": "KITE_HISTORICAL", "candles": candles}))
    (data / "reconcile").mkdir()
    capture = {"session": DAY.isoformat(), "verdict": "LOSS",
               "stocks": {"lost": {"AAA": ["11:05", "11:03"], "BBB": ["11:04"]}}, "indices": {"lost": {}}}
    (data / "reconcile" / f"capture-{DAY}.json").write_text(json.dumps(capture))
    cfg = SimpleNamespace(data_root=engine, reconcile=SimpleNamespace(tolerance_pct=0.05, volume_tolerance_pct=2.0),
                          warmup=SimpleNamespace(rest_calls_per_second=3))
    monkeypatch.setattr(config, "load_config", lambda *a, **k: cfg)
    monkeypatch.setattr(instruments.IdentityBook, "for_day",
                        classmethod(lambda cls, *a, **k: SimpleNamespace(by_token={}, source="none")))
    monkeypatch.setattr(shared.data_dirs, "BACKTEST_DATA_DIR", data)
    monkeypatch.setattr(repair_bars, "datetime", fixed_clock(OFF_MARKET))
    return store, data


def test_capture_windows_are_each_symbols_first_to_last_lost_minute():
    capture = {"stocks": {"lost": {"AAA": ["11:05", "11:03"]}}, "indices": {"lost": {"NIFTY 50": ["10:00"]}},
               "stream_only": {"lost": {"CCC": ["09:20"]}}}
    assert repair_bars.capture_windows(capture) == {"AAA": ("11:03", "11:05"), "NIFTY 50": ("10:00", "10:00")}


def test_dry_run_from_the_capture_check_and_the_archive_writes_nothing(tmp_path, monkeypatch, capsys):
    store, data = _setup(tmp_path, monkeypatch)
    before = {s: store.read_bars(s, DAY) for s in ("AAA", "BBB")}
    archive_before = (data / "minute_history" / "minute" / "AAA.json").read_bytes()
    assert repair_bars.main(["--day", DAY.isoformat(), "--from-capture", "--source", "archive"]) == 1   # BBB failed
    out = capsys.readouterr().out
    assert "AAA: replace 11:03; add 11:05" in out and "DRY RUN (nothing written)" in out
    assert "BBB: FileNotFoundError" in out                     # not in the archive: reported, its bars untouched
    assert {s: store.read_bars(s, DAY) for s in ("AAA", "BBB")} == before
    assert not list(tmp_path.rglob("*.bak-t3001"))
    assert (data / "minute_history" / "minute" / "AAA.json").read_bytes() == archive_before


def test_apply_corrects_only_the_lost_window_and_backs_the_file_up(tmp_path, monkeypatch, capsys):
    store, data = _setup(tmp_path, monkeypatch)
    original = store.read_bars("AAA", DAY)
    repair_bars.main(["--day", DAY.isoformat(), "--from-capture", "--source", "archive", "--apply"])
    assert "APPLIED" in capsys.readouterr().out
    after = {b.ts_open.astimezone(IST).strftime("%H:%M"): b for b in store.read_bars("AAA", DAY)}
    assert after["11:03"].h == 104 and after["11:03"].source == "HIST"
    assert after["11:05"].c == 105 and after["11:05"].source == "HIST_BACKFILL"
    assert "11:10" not in after and "11:11" not in after              # outside the lost window: never added
    keep = {b.ts_open: b for b in original}
    for minute in ("11:00", "11:01", "11:02", "11:04", "11:06", "11:09"):
        assert after[minute] == keep[after[minute].ts_open]
    backups = list(tmp_path.rglob("*.bak-t3001"))
    assert len(backups) == 1 and "AAA" in str(backups[0])


def test_apply_inside_the_session_is_refused_and_writes_nothing(tmp_path, monkeypatch):
    store, _ = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(repair_bars, "datetime", fixed_clock(IN_SESSION))
    before = store.read_bars("AAA", DAY)
    try:
        repair_bars.main(["--day", DAY.isoformat(), "--from-capture", "--source", "archive", "--apply"])
    except SystemExit as exc:
        assert "repair_bars --apply" in str(exc)
    else:
        raise AssertionError("an --apply in session was not refused")
    assert store.read_bars("AAA", DAY) == before and not list(tmp_path.rglob("*.bak-t3001"))


def test_a_day_without_a_capture_check_is_refused(tmp_path, monkeypatch):
    _, data = _setup(tmp_path, monkeypatch)
    (data / "reconcile" / f"capture-{DAY}.json").unlink()
    try:
        repair_bars.main(["--day", DAY.isoformat(), "--from-capture", "--source", "archive"])
    except SystemExit as exc:
        assert "capture check" in str(exc)
    else:
        raise AssertionError("not refused")
