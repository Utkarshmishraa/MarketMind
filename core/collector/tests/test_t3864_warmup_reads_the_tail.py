"""T-3864 and the 19 Nov 2026 incident (the collector at its 1 GiB memory limit from 09:00, warm-up past the open,
loop stalls of 4-20 s, one symbol every 13-20 s): a warm-up, a gap refill or a first-bar read of ONE symbol
* parsed its whole 1-minute history file (every session ever fetched) to keep the newest ~26 sessions, and
* asked the store through a view over every stored file of every symbol and day.
Now the newest sessions come from the file's tail and the store view covers that symbol's own partitions, with the very
same bars as before. Each test fails on the old code. Synthetic files in a temp folder; no Kite, no network."""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from collector import warmup
from collector.backfill import view_bars
from collector.bars import IST
from collector.store import PART_NAME, ParquetStore
from collector.types import Bar
from collector.warmup import load_minute_history

DAYS = [d for d in (date(2026, 8, 3) + timedelta(days=i) for i in range(90)) if d.weekday() < 5]   # 65 weekdays


def _candles(day, n=375):
    t0 = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [[(t0 + timedelta(minutes=i)).strftime("%Y-%m-%dT%H:%M:%S+0530"), 100 + i, 102 + i, 99 + i, 101 + i, 10 * i]
            for i in range(n)]


def _write(path, days, **header):
    # the writer's own layout (backtest.tools.fetch_minute_history): header fields first, "candles" last
    body = {"symbol": "AAA", "kind": "STOCK", "instrument_token": 11, "interval": "minute",
            "from": days[0].isoformat(), "to": days[-1].isoformat(), "source": "KITE_HISTORICAL",
            "quality": {"refused": 0, "refused_sample": []}, **header,
            "candles": [c for d in days for c in _candles(d)]}
    path.write_text(json.dumps(body), encoding="utf-8")


def _whole(monkeypatch, *args, **kwargs):
    """The same read through the whole-file path (the behaviour before this change)."""
    with monkeypatch.context() as m:
        m.setattr(warmup, "_tail_candles", lambda *a: None)
        return load_minute_history(*args, **kwargs)


@pytest.mark.parametrize("upto, sessions", [(DAYS[-1] + timedelta(days=1), 26), (DAYS[-1], 26), (DAYS[40], 5),
                                            (DAYS[-1] + timedelta(days=1), 1), (DAYS[3], 26), (DAYS[0], 4),
                                            (DAYS[-1] + timedelta(days=1), 500)])
def test_the_tail_read_gives_the_same_bars_and_schedule_facts_as_the_whole_file(tmp_path, monkeypatch, upto, sessions):
    f = tmp_path / "AAA.json"
    _write(f, DAYS)
    seen_tail, seen_whole = {}, {}
    tail = load_minute_history(f, upto, sessions, observe=seen_tail)
    whole = _whole(monkeypatch, f, upto, sessions, observe=seen_whole)
    assert tail == whole and seen_tail == seen_whole
    assert bool(tail) == (upto > DAYS[0]) and len({b.ts_open.date() for b in tail}) <= sessions


def test_only_the_newest_sessions_are_read_and_parsed(tmp_path, monkeypatch):
    f = tmp_path / "AAA.json"
    _write(f, DAYS)
    parsed = []
    real = warmup.parse_kite_ts
    monkeypatch.setattr(warmup, "parse_kite_ts", lambda v: parsed.append(v) or real(v))
    monkeypatch.setattr(Path, "read_text", lambda *a, **k: pytest.fail("the whole history file was read"))
    bars = load_minute_history(f, DAYS[-1] + timedelta(days=1), 5)
    assert len({b.ts_open.date() for b in bars}) == 5
    assert len(parsed) < 20 * 375                    # old: all 65 sessions (24,375 candles) became Bars for 5 kept


def test_a_file_in_another_layout_is_read_whole_as_before(tmp_path, monkeypatch):
    days = DAYS[:8]
    pretty = tmp_path / "AAA.json"
    pretty.write_text(json.dumps({"candles": [c for d in days for c in _candles(d)], "symbol": "AAA"}, indent=1),
                      encoding="utf-8")
    assert load_minute_history(pretty, DAYS[8], 3) == _whole(monkeypatch, pretty, DAYS[8], 3)
    assert len({b.ts_open.date() for b in load_minute_history(pretty, DAYS[8], 3)}) == 3
    epoch = tmp_path / "BBB.json"                    # epoch stamps: the whole-file path knows them
    stamp = datetime(2026, 9, 1, 9, 15, tzinfo=IST).timestamp()
    epoch.write_text(json.dumps({"symbol": "BBB", "candles": [[stamp + 60 * i, 1, 2, 0.5, 1.5, 7] for i in range(900)]}),
                     encoding="utf-8")
    assert len(load_minute_history(epoch, date(2026, 9, 2), 1)) == 360
    assert load_minute_history(tmp_path / "missing.json", date(2026, 9, 2), 3) == []


def test_the_readjusted_mark_and_the_symbol_come_from_the_header(tmp_path):
    f = tmp_path / "X.json"
    _write(f, DAYS, readjusted={"at": "2026-10-01", "why": "split"})
    assert all(b.symbol == "AAA" for b in load_minute_history(f, DAYS[-1], 2))
    assert warmup._tail_candles(f, DAYS[-1], 2)[0]["readjusted"] == {"at": "2026-10-01", "why": "split"}


def _stored(symbol, day, n=20):
    t0 = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [Bar(symbol, "1m", t0 + timedelta(minutes=i), 50.0, 51.0, 49.0, 50.5, 7, "TICKS", 3) for i in range(n)]


def test_store_sessions_fill_the_same_gaps_through_the_tail_read(tmp_path, monkeypatch):
    f = tmp_path / "AAA.json"
    held = [d for d in DAYS if d not in (DAYS[10], DAYS[55], DAYS[60])]     # the file lacks three sessions
    _write(f, held)
    root = tmp_path / "store"
    store = ParquetStore(root)
    for day in (DAYS[10], DAYS[55], DAYS[60], DAYS[62], DAYS[-1] + timedelta(days=1)):
        store.write_bars("AAA", day, _stored("AAA", day))
    upto = DAYS[-1] + timedelta(days=3)
    tail = load_minute_history(f, upto, 12, root)
    assert tail == _whole(monkeypatch, f, upto, 12, root)
    days = {b.ts_open.date() for b in tail}
    assert DAYS[55] in days and DAYS[60] in days and DAYS[10] not in days and len(days) == 12


def test_one_symbols_store_read_opens_only_its_own_partitions(tmp_path):
    root = tmp_path / "store"
    store = ParquetStore(root)
    for day in DAYS[:3]:
        store.write_bars("AAA", day, _stored("AAA", day))
    other = root / "bars_1m" / "symbol=BBB" / f"date={DAYS[0].isoformat()}"
    other.mkdir(parents=True)
    (other / PART_NAME).write_bytes(b"not a parquet file")   # stands for every other symbol's files: never opened
    bars = view_bars(root, "AAA", max_sessions=2)             # old: the view read every file's schema and failed here
    assert {b.ts_open.date() for b in bars} == {DAYS[1], DAYS[2]} and len(bars) == 40
    assert view_bars(root, "CCC") == []
