"""Synthetic chronological OHLC and complete-minute coverage regressions."""
from signal_engine.bars import BarBuilder, TimeframeStack, aggregate
from signal_engine.tests.test_bars import at, table_bars, tk


def test_arrival_order_cannot_rewrite_chronological_open_close():
    builder = BarBuilder('X')
    builder.on_tick(tk('X', at(9, 15, 30), 103, 1300))
    builder.on_tick(tk('X', at(9, 15, 10), 100, 1000))
    builder.on_tick(tk('X', at(9, 15, 50), 105, 1500))
    builder.on_tick(tk('X', at(9, 15, 40), 104, 1400))
    (bar,) = builder.flush(at(9, 16, 3))
    assert (bar.o, bar.h, bar.l, bar.c) == (100, 105, 100, 105)


def test_missing_middle_minute_is_not_a_completed_aggregate():
    bars = table_bars(5)
    del bars[2]
    assert aggregate(bars, '5m') == []
    (partial,) = aggregate(bars, '5m', include_partial=True)
    assert partial.complete is False


def test_later_bucket_does_not_make_an_incomplete_bucket_complete():
    bars = table_bars(10)
    del bars[3:5]
    complete = aggregate(bars, '5m')
    assert [bar.ts_open for bar in complete] == [at(9, 20)]


def test_streaming_flush_excludes_incomplete_bucket():
    stack = TimeframeStack('X')
    for bar in table_bars(4):
        stack.add_1m(bar)
    assert stack.flush(at(9, 20, 3))['5m'] == []
    assert stack.series('5m') == []
    assert stack.incomplete_buckets['5m'] == 1


def test_seed_tail_does_not_merge_multiple_incomplete_buckets():
    bars = table_bars(12)
    del bars[2:10]
    stack = TimeframeStack('X')
    stack.seed(bars)
    assert [bar.ts_open for bar in stack.pending('5m')] == [at(9, 25), at(9, 26)]


def test_store_rejects_partial_or_higher_timeframe_in_minute_archive(tmp_path):
    import pytest
    from signal_engine.store import ParquetStore
    (partial,) = aggregate(table_bars(3), '5m', include_partial=True)
    with pytest.raises(ValueError):
        ParquetStore(tmp_path).write_bars('X', partial.ts_open.date(), [partial])
