"""T-3709 (System page findings 16 Nov 2026, item 1): the collector stored ticks for 3 of the 9 index spots. Only
``universe.indices`` (NIFTY 50, NIFTY BANK, NIFTY FIN SERVICE) were in ``token_symbols()``; MIDCPNIFTY, NIFTYNXT50,
SENSEX, BANKEX, NIFTYFPI and SENSEX50 were quote-only core instruments, so their ticks were skipped (no spool, no bars)
and System > Data collection read "Not recorded". Now every index of the one index-name home
(``shared.contracts.kite_names.INDEX_SPOT_NAMES``) has its ticks stored and its 1m bars built. Cached-master fixtures
(instruments-NSE / -BSE, segment INDICES; tokens of the cached masters of 8-13 Nov 2026); no Kite, no network."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from collector import bars, collector as col, config as C, service, store, warmup
from collector.collector import Collector, Universe
from collector.spool import SpoolWriter
from shared.contracts.kite_names import INDEX_SPOT_NAMES

try:
    from .test_collector import drain_now
    from .test_watch_ticks import WatchTicker
except ImportError:                                                     # pragma: no cover
    from test_collector import drain_now
    from test_watch_ticks import WatchTicker

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 11, 17)
CAL = {"year": 2026, "sources": ["x"], "holidays": [], "special_sessions_pending_times": []}
_COLS = "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
NSE_INDICES = {"NIFTY 50": 256265, "NIFTY BANK": 260105, "NIFTY FIN SERVICE": 257801, "NIFTY MID SELECT": 288009,
               "NIFTY NEXT 50": 270857, "NIFTY FPI 150": 418825, "INDIA VIX": 264969}
BSE_INDICES = {"SENSEX": 265, "BANKEX": 274441, "SNSX50": 286729}
SENSEX = 265


def _world(tmp_path):
    hist = tmp_path / "hist"
    hist.mkdir()
    for sym in ("NIFTY 50", "NIFTY BANK", "NIFTY FIN SERVICE"):
        (hist / f"{sym.replace(' ', '_')}.json").write_text(json.dumps(
            {"symbol": sym, "kind": "INDEX", "instrument_token": NSE_INDICES[sym], "candles": []}), encoding="utf-8")
    (hist / "AARTI.json").write_text(json.dumps({"symbol": "AARTI", "kind": "STOCK", "instrument_token": 1, "candles": []}))
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "instruments-NSE-2026-11-13.csv").write_text(_COLS + "".join(
        f"{tok},0,{sym},,0,,0,0,0,EQ,INDICES,NSE\n" for sym, tok in NSE_INDICES.items()) + "1,0,AARTI,,0,,0,0.05,1,EQ,NSE,NSE\n",
        encoding="utf-8")
    (cache / "instruments-BSE-2026-11-08.csv").write_text(_COLS + "".join(
        f"{tok},0,{sym},,0,,0,0,0,EQ,INDICES,BSE\n" for sym, tok in BSE_INDICES.items()), encoding="utf-8")
    return hist, cache


def _cfg():
    return SimpleNamespace(universe=SimpleNamespace(
        indices=("NIFTY 50", "NIFTY BANK", "NIFTY FIN SERVICE"), stocks="fno_all", max_symbols=300,
        core_indices=("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX", "SENSEX50",
                      "NIFTYFPI", "INDIA VIX"), core_fno_underlyings=False))


def test_token_symbols_hold_all_nine_indices_from_the_one_index_name_home(tmp_path):
    hist, cache = _world(tmp_path)
    u = col.load_universe(_cfg(), tmp_path, cache, history_dir=hist, today=DAY)
    names = set(u.token_symbols().values())
    assert set(INDEX_SPOT_NAMES.values()) <= names                       # old code: only the 3 of universe.indices
    assert u.stream_indices == {"NIFTY MID SELECT": 288009, "NIFTY NEXT 50": 270857, "SENSEX": 265, "BANKEX": 274441,
                                "NIFTY FPI 150": 418825, "SNSX50": 286729}
    assert set(u.tokens) == {"NIFTY 50", "NIFTY BANK", "NIFTY FIN SERVICE", "AARTI"}   # the engine universe is unchanged
    # the slots: each index token once on the socket, no longer also a quote-only core instrument
    assert u.core == {"INDIA VIX": 264969}
    subs = u.subscribe_tokens()
    assert len(subs) == len(set(subs)) and set(u.stream_indices.values()) <= set(subs)
    assert len(subs) == 4 + 6 + 1                                       # universe + stream indices + VIX: same as before


def test_a_bse_index_missing_from_the_cached_master_is_a_warning_never_a_guess(tmp_path, caplog):
    hist, cache = _world(tmp_path)
    (cache / "instruments-BSE-2026-11-08.csv").unlink()
    u = col.load_universe(_cfg(), tmp_path, cache, history_dir=hist, today=DAY)
    assert set(u.stream_indices) == {"NIFTY MID SELECT", "NIFTY NEXT 50", "NIFTY FPI 150"}
    assert "stream_index_missing" in caplog.text


def _engine(tmp_path, now):
    raw = C.load_config().as_dict()
    raw["data"]["root"] = str(tmp_path / "data")
    clock = [now]
    eng = service.Engine(C.parse_config(raw), mia_root=tmp_path, now=lambda: clock[0], calendar=CAL, auto_backfill=False)
    eng._mods = {"bars": bars, "warmup": warmup}
    eng.warmup["state"] = "done"
    eng.universe = Universe({"AAA": 11}, {}, {"AAA": "STOCK"}, {}, stream_indices={"SENSEX": SENSEX})
    eng.collector = Collector(eng.cfg, WatchTicker(), SpoolWriter(tmp_path / "spool", fsync_every_s=0), eng.universe,
                              clock=lambda: clock[0].timestamp(), in_session=lambda e: True)
    eng.collector._state = "connected"
    eng._new_stream_stocks()
    return eng, clock


def _at(h, m, s=0):
    return datetime(2026, 11, 17, h, m, s, tzinfo=IST)


def test_a_sensex_tick_is_stored_and_builds_bars_not_skipped(tmp_path):
    """Capture continuity: a SENSEX packet goes spool -> sink -> ack, builds its 1m bar on the INDEX session, compacts to
    the tick folder System > Data collection reads, and its stored bars say the volume is the index's own."""
    from ideas.data_collection import index_rows, index_sessions
    eng, clock = _engine(tmp_path, _at(9, 14, 50))
    c = eng.collector
    seen = []

    def sink(t):
        seen.append(t.symbol)
        eng.on_tick(t)
    raw = lambda ts, px: {"instrument_token": SENSEX, "last_price": px, "exchange_timestamp": ts,   # noqa: E731
                          "ohlc": {"close": 81000.0}}
    for ts, px in ((_at(9, 14, 50), 81000.0), (_at(9, 15, 30), 81100.0), (_at(9, 16, 1), 81120.0)):
        clock[0] = ts
        c._on_tick([raw(ts, px)])
        drain_now(c, sink)
    assert seen == ["SENSEX"] * 3 and c.spool.last_seq == 3 and c.unknown_tokens == 0   # old code: skipped, none spooled
    rt = eng.stream_stocks[SENSEX]
    assert rt.kind == "INDEX" and rt.segment == "INDEX"
    assert [b.c for b in rt.stack.series("1m")] == [81100.0]
    assert "SENSEX" not in c.stats()["instruments"]                      # a bars-only series never degrades /health
    c.spool.sync()
    pq = store.ParquetStore(tmp_path / "root" / "market_minds")
    assert pq.compact_ticks(DAY, spool_root=tmp_path / "spool") == {"SENSEX": 3}
    held = index_sessions(tmp_path / "root")
    assert held["SENSEX"] == {DAY.isoformat(): 1}
    assert next(r for r in index_rows(held) if r["key"] == "SENSEX")["value"] != "Not recorded"
    eng.parquet = pq
    eng._write_stream_stock_bars(DAY)
    assert [b.c for b in pq.read_bars("SENSEX", DAY)] == [81100.0]
    assert pq.bars_volume_source("SENSEX", DAY) == "TRADED"              # no future's volume is joined to it


def test_every_index_tick_folder_is_the_one_data_collection_looks_for(tmp_path):
    """The store's folder name (store.safe_symbol) equals data_collection's ``symbol=<spot, spaces as _>`` for all nine."""
    from ideas.data_collection import index_sessions
    root = tmp_path / "root"
    for spot in INDEX_SPOT_NAMES.values():
        part = store.ParquetStore(root / "market_minds").part_path("ticks", spot, DAY)
        part.parent.mkdir(parents=True)
    assert all(days == {DAY.isoformat(): 1} for days in index_sessions(root).values())
