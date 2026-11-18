"""T-3480 (owner 13 Nov 2026, "optimisation required"): a backtest pool worker holds about half the memory it did, with
identical results. The old read path is rebuilt here as the reference (one timestamp dict over every parsed file, every
1-minute row turned into a Bar, one Contract object per snapshot row) and both run on the same SYNTHETIC data root
(backtest.tools.worker_memory.build; no Kite, no production data): bars, catalogue and every unit's trades, rejected
candidates and NOT_EVALUATED rows must be the same. Old code: these tests pass too (they compare values); the memory
itself is measured by ``python -m backtest.tools.worker_memory`` (backtest.yaml parallel.worker_memory_mb)."""
from __future__ import annotations

import copy
import gzip
import hashlib
import json
import random
from datetime import datetime, timezone
from pathlib import Path

import pytest

import shared.session
from backtest.core import data, incremental as inc, load_config
from backtest.core.data import Cache, CandleMerge, intraday_bars, merge_candles
from backtest.tools import worker_memory
from data_quality.validate import split_valid
from shared.contracts.option_contract import Contract
from shared.contracts.bar import bars_from_kite


def _old_merge(*sources):
    merged = {}
    for rows in sources:
        for row in rows or []:
            merged[str(row[0])] = row
    return [merged[key] for key in sorted(merged)]


def _old_candles(cache: Cache, kind: str, symbol: str) -> list[list]:
    """Cache.candles as it was before T-3480: every file parsed first, one dict merge."""
    existing = set(cache.existing_paths(kind, symbol))
    partitions = cache.partition_dir(kind, symbol)
    own = cache.own_meta(kind, symbol).get("readjusted") if (partitions / "meta.json").is_file() else None
    series, adjusted = [], []
    for p, payload in cache.payloads(kind, symbol):
        rows = payload.get("candles") or []
        if (p in existing and payload.get("readjusted")) or (own and p.parent == partitions):
            adjusted.append(rows)
        series.append(rows)
    return cache._checked(kind, symbol, cache._vix_fill(kind, symbol, _old_merge(*(adjusted or series))))


def _old_way(monkeypatch) -> None:
    monkeypatch.setattr(Cache, "candles", lambda self, kind, symbol, payloads=None: _old_candles(self, kind, symbol))
    monkeypatch.setattr(Cache, "bars", lambda self, kind, symbol: bars_from_kite(_old_candles(self, kind, symbol)))
    monkeypatch.setattr(data, "_minute_bars_besides", lambda cache, symbol, have: cache.bars("minute", symbol))
    group = data._group_contracts
    monkeypatch.setattr(data, "_group_contracts", lambda rows, pool=None: group(rows))
    monkeypatch.setattr(inc, "_release_unit_memos", lambda: None)


@pytest.fixture(scope="module")
def root(tmp_path_factory) -> Path:
    """~4 months of 1-minute / 5-minute / daily bars and 3 NFO snapshots; the last 3 sessions only in the 1-minute
    archive (they join the 5-minute series resampled), and an overlapping legacy 1-minute file (a second source)."""
    root = tmp_path_factory.mktemp("t3480")
    worker_memory.build(root, years=0.35, snapshots=3, names=6, per_name=40)
    days = worker_memory.sessions(0.35)
    folder = root / "backtest" / "5minute" / "NIFTY_50"
    for path in folder.glob("*.json.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            rows = json.load(handle)["candles"]
        cut = {d.isoformat() for d in days[-3:]}
        worker_memory._write_gz(path, {"candles": [r for r in rows if r[0][:10] not in cut]})
    with gzip.open(sorted((root / "backtest" / "minute" / "AAA").glob("*.json.gz"))[-1], "rt") as handle:
        newest = json.load(handle)["candles"]
    legacy = [list(r) for r in newest[-2000:]]
    for r in legacy[::7]:
        r[4] = round(r[4] + 0.05, 2)   # the later source (own partitions) must win on these timestamps
    (root / "minute_history" / "minute").mkdir(parents=True)
    (root / "minute_history" / "minute" / "AAA.json").write_text(json.dumps({"candles": legacy}))
    return root


def test_merge_chains_ordered_sources_and_matches_the_dict_merge_on_any_order():
    rng = random.Random(3480)
    stamps = [f"2026-01-{d:02d}T09:{m:02d}:00+0530" for d in range(1, 29) for m in range(15, 60)]
    for _ in range(200):
        sources = []
        for _ in range(rng.randint(0, 4)):
            picked = sorted(rng.sample(stamps, rng.randint(0, 40))) if rng.random() < 0.6 else \
                rng.sample(stamps, rng.randint(0, 40))
            sources.append([[s, rng.random()] for s in picked] if rng.random() < 0.9 else None)
        got = merge_candles(*sources)
        want = _old_merge(*sources)
        assert got == want and all(a is b for a, b in zip(got, want))
    years = [[[f"{y}-01-0{d}T09:15:00+0530", d] for d in range(1, 5)] for y in (2024, 2025, 2026)]
    chained = CandleMerge()
    for rows in years:
        chained.add(rows)
    assert chained.by_ts is None and chained.rows() == [r for rows in years for r in rows]   # no timestamp dict


def test_split_valid_on_rows_in_time_order_equals_the_dict_path():
    rows = []
    price = 100.0
    for d in (12, 13, 14):
        for m in range(375):
            stamp = f"2026-10-{d}T{9 + (15 + m) // 60:02d}:{(15 + m) % 60:02d}:00+0530"
            price = round(price * (1.3 if (d, m) == (13, 100) else 1.0) + 0.05, 2)
            rows.append([stamp, price, price + 0.1, price - 0.1, price, 10])
    rows[500][2] = rows[500][4] * 3            # a stray high: refused
    in_order = split_valid(rows, kind="STOCK", interval_minutes=1)
    shuffled = rows[:]
    random.Random(1).shuffle(shuffled)
    assert in_order == split_valid(shuffled + [rows[10]], kind="STOCK", interval_minutes=1)
    assert in_order[1] and len(in_order[0]) < len(rows)


def test_bars_released_from_their_rows_are_the_same_bars():
    f = float   # float(text): distinct objects, as json parses them
    rows = [["2026-10-14T09:15:00+0530", f("100.0"), f("101.5"), f("99.0"), f("101.5"), 7],
            ["2026-10-14T09:16:00+05:30", f("101.5"), f("101.5"), f("-0.0"), f("0.0"), 0],
            ["2026-10-14T09:14:00", 100, f("100.25"), 100, f("100.25"), 7]]
    want = bars_from_kite(copy.deepcopy(rows))
    handed = copy.deepcopy(rows)
    got = bars_from_kite(handed, release=True)
    assert got == want and [repr(b) for b in got] == [repr(b) for b in want]   # -0.0 stays -0.0
    assert handed == [None, None, None]
    assert want[1].high is not want[2].open and got[1].high is got[2].open   # equal numbers: one object
    assert str(got[2].low) == "-0.0" and str(got[2].close) == "0.0"   # sorted by time: the 09:14 row first


def test_cache_series_and_catalogue_equal_the_old_read_path(root):
    config = load_config()
    new = Cache(root, config)
    old_cache = Cache(root, config)
    for kind, symbol in (("minute", "AAA"), ("5minute", "NIFTY 50"), ("day", "INDIA VIX"), ("minute", "NIFTY 50")):
        assert new.bars(kind, symbol) == bars_from_kite(_old_candles(old_cache, kind, symbol))
        assert new.candles(kind, symbol) == _old_candles(old_cache, kind, symbol)
    assert new.refused == old_cache.refused and new.readjusted_symbols == old_cache.readjusted_symbols

    class Plain:   # not a Cache: intraday_bars turns the whole 1-minute archive into Bars (the old way)
        config = new.config
        bars = staticmethod(old_cache.bars)
        evening_bars = staticmethod(old_cache.evening_bars)
    for symbol, coarse in (("NIFTY 50", None), ("AAA", "15minute")):
        got = intraday_bars(new, "5minute", symbol, coarse=coarse)
        assert got == intraday_bars(Plain(), "5minute", symbol, coarse=coarse)
    assert intraday_bars(new, "5minute", "NIFTY 50")[1]   # the 1-minute-only sessions did join (the path is exercised)

    first = new.contracts(as_of=datetime(2026, 10, 16, 12, 0, tzinfo=timezone.utc))
    second = new.contracts(as_of=datetime(2026, 10, 15, 12, 0, tzinfo=timezone.utc))
    plain = {k: [Contract(c.tradingsymbol, c.instrument_token, c.underlying, c.expiry, c.strike, c.option_type,
                               c.lot_size, c.tick_size) for c in v] for k, v in first.items()}   # T-4125: the master's tick is kept
    assert first == plain and first is not second
    shared_objects = {id(c) for v in second.values() for c in v}
    assert sum(id(c) in shared_objects for v in first.values() for c in v) > 0   # one object per contract


def _digest(root: Path) -> tuple[str, int]:
    config = load_config()
    config["engine"]["real_option"] = False
    digest, trades = hashlib.sha256(), 0
    inc.init_worker(config, str(root), None, True)
    try:
        for task in worker_memory.TASKS + (("FO", "NIFTY", ["5minute"], ["MODELLED"]),):
            result = inc.run_unit(task)
            trades += len(result["trades"])
            digest.update(json.dumps({k: result[k] for k in ("trades", "rejected", "gaps", "parts")},
                                     sort_keys=True, default=str).encode())
    finally:
        shared.session.unpin()
        inc._W.clear()
    return digest.hexdigest(), trades


def test_every_unit_result_is_identical_to_the_old_read_path(root, monkeypatch):
    new, trades = _digest(root)
    assert trades, "the fixture must produce trades, or the equality proves nothing"
    with monkeypatch.context() as m:
        _old_way(m)
        old, _ = _digest(root)
    assert new == old


def test_a_unit_leaves_no_per_symbol_memo_behind(root):
    config = load_config()
    config["engine"]["real_option"] = False
    inc.init_worker(config, str(root), None, True)
    try:
        inc._W["ctx"].trial_nifty_memo = {"minute": {}}
        inc.run_unit(("EQ", "AAA"))
        assert inc._W["ctx"].cache._bands == {} and "trial_nifty_memo" not in inc._W["ctx"].__dict__
    finally:
        shared.session.unpin()
        inc._W.clear()


def test_worker_memory_setting_is_the_measured_one_and_fits_under_the_stop():
    par = load_config()["parallel"]
    limit = 12 * 1024   # the jobs container (deploy/docker/compose.yaml), the 92 % stop of backtest.core.stale_check
    workers = min(int(par["max_workers"]), inc.memory_worker_cap(load_config(), limit))
    assert workers * float(par["worker_memory_mb"]) + float(par["memory_headroom_mb"]) <= 0.92 * limit
    assert inc.memory_worker_cap(load_config(), limit) >= int(par["max_workers"])   # memory, not the cap, allows it
