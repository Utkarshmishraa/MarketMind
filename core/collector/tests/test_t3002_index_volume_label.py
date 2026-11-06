"""T-3002 (6 Nov trace: the stored index volume was non-zero in 800 of 842 minutes while index ticks carry none and Kite's
index volume is 0): an index's ``v`` is its nearest future's, for the rules' relative volume. It stays, and says so: the
stored file and the /bars body name the volume's source. SIMULATED bars."""
from __future__ import annotations

from datetime import date

import pytest

from collector.store import ParquetStore
from collector.tests.test_store import bars
from collector.tests.test_t1176_bars_route import at, body, make

DAY = date(2026, 10, 6)


def test_a_stored_index_day_says_its_volume_is_the_future_and_a_stock_day_says_traded(tmp_path):
    pytest.importorskip("pyarrow")
    store = ParquetStore(tmp_path)
    store.write_bars("NIFTY 50", DAY, bars("NIFTY 50"))
    store.write_bars("RELIANCE", DAY, bars("RELIANCE"))
    assert store.bars_volume_source("NIFTY 50", DAY) == "INDEX_FUTURE"
    assert store.bars_volume_source("RELIANCE", DAY) == "TRADED"
    assert store.bars_volume_source("NIFTY BANK", DAY) is None


def test_the_label_survives_a_replace_and_the_values_stay(tmp_path):
    pytest.importorskip("pyarrow")
    store = ParquetStore(tmp_path)
    store.write_bars("NIFTY 50", DAY, bars("NIFTY 50"))
    store.replace_bars("NIFTY 50", DAY, bars("NIFTY 50", n=2, base=200.0, source="HIST"))
    assert store.bars_volume_source("NIFTY 50", DAY) == "INDEX_FUTURE"
    assert [b.v for b in store.read_bars("NIFTY 50", DAY)][:3] == [10, 20, 30]


def test_a_file_from_before_the_label_is_read_by_its_symbol(tmp_path):
    pq = pytest.importorskip("pyarrow.parquet")
    store = ParquetStore(tmp_path)
    path = store.write_bars("NIFTY 50", DAY, bars("NIFTY 50"))
    table = pq.read_table(path).replace_schema_metadata(None)
    pq.write_table(table, path)
    assert store.bars_volume_source("NIFTY 50", DAY) == "INDEX_FUTURE"


def test_the_bars_body_names_the_source(tmp_path):
    eng, rt, _ = make(tmp_path, at(10, 30, 20))
    assert body(eng)[1]["volume_source"] == "TRADED"
    rt.kind = "INDEX"
    assert body(eng)[1]["volume_source"] == "INDEX_FUTURE"
