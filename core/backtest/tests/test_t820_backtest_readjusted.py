"""T-820: a backtest reads one consistent series. After Kite re-adjusted a symbol (the archive file carries a
'readjusted' header), the backtest's own older (unadjusted) copy is not merged in."""
import json

from backtest.core.data import Cache

ADJ = [["2026-10-15T09:15:00+0530", 50, 51, 49.5, 50.5, 1000], ["2026-10-16T09:15:00+0530", 51, 52, 50, 51.5, 900]]
OWN = [["2026-10-15T09:15:00+0530", 100, 102, 99, 101, 500], ["2026-10-14T09:15:00+0530", 98, 100, 97, 99, 400]]
# T-2806: without a re-adjustment Kite's archive is on the own copy's price level (no split between them); the halved
# ADJ prices next to the own 101 would be an unconfirmed 49 % jump the one candle check (split_valid) refuses.
SAME_LEVEL = [["2026-10-15T09:15:00+0530", 100, 102, 99, 101.5, 1000], ["2026-10-16T09:15:00+0530", 102, 103, 101, 102.5, 900]]


def _cache(tmp_path, readjusted, archived=ADJ):
    archive = tmp_path / "minute_history" / "minute" / "SPLITCO.json"
    archive.parent.mkdir(parents=True)
    archive.write_text(json.dumps({"candles": archived, **({"readjusted": {"detected_at": "2026-10-17T07:00:00+05:30"}} if readjusted else {})}))
    own = tmp_path / "backtest" / "minute" / "SPLITCO.json"
    own.parent.mkdir(parents=True)
    own.write_text(json.dumps({"candles": OWN}))
    return Cache(tmp_path, {"data": {"cache_dir": "backtest", "existing": {"minute": ["minute_history/minute/{file}.json"]}}})


def test_a_readjusted_archive_is_the_only_series(tmp_path):
    cache = _cache(tmp_path, readjusted=True)
    rows = cache.candles("minute", "SPLITCO")
    assert [r[4] for r in rows] == [50.5, 51.5]                        # no unadjusted 101 / 99
    assert cache.readjusted_symbols[("minute", "SPLITCO")].startswith("2026-10-17")


def test_without_a_readjustment_the_caches_still_merge(tmp_path):
    rows = _cache(tmp_path, readjusted=False, archived=SAME_LEVEL).candles("minute", "SPLITCO")
    assert len(rows) == 3   # 14th from the own cache, 15th own copy wins, 16th from the archive (as before T-820)
