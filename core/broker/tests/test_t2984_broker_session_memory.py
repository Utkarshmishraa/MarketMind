"""T-2984: broker memory grew ~60 MB/h in session (5 Nov: 141 MB at 07:04 -> 679 MB at 15:08) and never came down.

1. The chart parsed-file cache (_PARSED) applied its 64-file cap only when a read parsed a file; the two writers
   (save_cache, remember_cache) added files without it, and one file holds up to MAX_CACHED_ROWS rows (~47 MB in
   Python). Old code: 100 charts written in session = 100 files / 300,000 rows held. Now every path keeps it within
   the file and row bounds, least recently used first (a hit keeps the hot file).
2. Every positions read (the Tracker polls every 3 s) copied the whole derivative token dict (~90,000 entries) into a
   new one; it is now looked up in place.
SIMULATED candles and Kite answers only; fixed clock, no network, no timing."""
from __future__ import annotations

import pytest

from src.services import broker_positions as bp
from src.services import instrument_catalogue as ic
from src.services import chart_history_service as svc
from tests.test_broker_positions import isolated, kite  # noqa: F401 - isolated: the positions fixture (fake env, own journal)


def _rows(n: int) -> list[dict]:
    return [{"time": 1_700_000_000 + 60 * i, "date": "2026-11-05T09:15:00+05:30", "open": 1.0, "high": 1.0,
             "low": 1.0, "close": 1.0, "volume": 0} for i in range(n)]


@pytest.fixture(autouse=True)
def _clean():
    svc._PARSED.clear()
    yield
    svc._PARSED.clear()


def _held_rows() -> int:
    return sum(len(rows) for _stamp, rows in svc._PARSED.values())


def test_written_charts_stay_within_the_parsed_cache_bounds(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "_PARSED_MAX_ROWS", 50_000)
    for k in range(100):                                       # 100 contracts charted in session, 3,000 bars each
        svc.save_cache(f"NIFTY25N06{20000 + 50 * k}CE", "minute", _rows(3_000), tmp_path)
    # old code: 100 files and 300,000 rows held (save_cache never applied the cap)
    assert len(svc._PARSED) <= svc._PARSED_MAX_FILES and _held_rows() <= 50_000
    for k in range(100):                                       # the forming-bar path keeps rows without a write
        svc.remember_cache(f"NIFTY25N06{20000 + 50 * k}CE", "minute", _rows(3_000), tmp_path)
    assert len(svc._PARSED) <= svc._PARSED_MAX_FILES and _held_rows() <= 50_000


def test_the_hot_chart_stays_parsed_and_an_evicted_one_reads_back_the_same_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "_PARSED_MAX_ROWS", 10_000)
    svc.save_cache("NIFTY", "5minute", _rows(4_000), tmp_path)
    hot = str(svc.cache_path("NIFTY", "5minute", tmp_path))
    first_cold = str(svc.cache_path("OPT0", "minute", tmp_path))
    for k in range(10):
        svc.save_cache(f"OPT{k}", "minute", _rows(2_000), tmp_path)
        assert len(svc.load_cache("NIFTY", "5minute", tmp_path)) == 4_000   # read on every page view: newest end
    assert hot in svc._PARSED and first_cold not in svc._PARSED
    assert svc.load_cache("OPT0", "minute", tmp_path) == _rows(2_000)       # parsed again from its file
    assert _held_rows() <= 10_000


class _NoCopy(dict):
    """A held token dict that may be looked up but not copied (iterated)."""

    def __iter__(self):
        raise AssertionError("the whole token dict was copied")

    def keys(self):
        raise AssertionError("the whole token dict was copied")


@pytest.mark.usefixtures("isolated")
def test_a_positions_read_looks_up_the_held_token_list_without_copying_it(monkeypatch):
    held = _NoCopy({12345: {"tradingsymbol": "RELIANCE26OCT1400CE", "name": "RELIANCE", "expiry": "2026-10-27",
                            "strike": 1400.0, "lot_size": 500, "instrument_type": "CE", "segment": "NFO-OPT"}})
    monkeypatch.setattr(ic, "instruments_for", lambda client, exchange, headers, **kw: held if exchange == "NFO" else {})
    with kite() as client:
        body = bp._read_positions(client)
    option = next(r for r in body["open"] if r.get("kind") == "OPTION")
    assert option["lot_size"] == 500 and option["strike"] == 1400 and option["lots"] == 1
