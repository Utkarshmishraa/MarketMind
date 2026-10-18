"""Temporary partitions only: retention cannot silently destroy index research."""
from datetime import date
import pytest

from signal_engine.store import ParquetStore

LIMITS = {'ticks': 30, 'bars_1m': 400}   # T-1066: deletion only when a limit is set (the default keeps everything)


def partition(root, kind, symbol):
    p = root / kind / f'symbol={symbol}' / 'date=2016-01-01'
    p.mkdir(parents=True)
    (p / 'fact').write_text('SYNTHETIC')
    return p


def test_index_candles_outlive_tick_retention(tmp_path):
    candles = partition(tmp_path, 'bars_1m', 'NIFTY_50')
    ticks = partition(tmp_path, 'ticks', 'NIFTY_50')
    stock = partition(tmp_path, 'bars_1m', 'SYNTHETIC_STOCK')
    removed = ParquetStore(tmp_path, retention_days=LIMITS).prune(date(2026, 10, 14))
    assert candles.exists()
    assert not ticks.exists() and not stock.exists()
    assert all('bars_1m/symbol=NIFTY_50' not in path for path in removed)


def test_failed_deletion_is_not_reported_as_success(tmp_path, monkeypatch):
    import shutil
    p = partition(tmp_path, 'ticks', 'X')
    def fail(path, **kwargs):
        if not kwargs.get('ignore_errors'):
            raise OSError('SYNTHETIC disk failure')
    monkeypatch.setattr(shutil, 'rmtree', fail)
    with pytest.raises(OSError):
        ParquetStore(tmp_path, retention_days=LIMITS).prune(date(2026, 10, 14))
    assert p.exists()


def test_retention_cannot_follow_escaped_symbol_directory(tmp_path):
    root, outside = tmp_path / 'root', tmp_path / 'outside'
    outside.mkdir()
    target = outside / 'date=2016-01-01'
    target.mkdir()
    (target / 'fact').write_text('SYNTHETIC preserved')
    base = root / 'ticks'
    base.mkdir(parents=True)
    (base / 'symbol=X').symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        ParquetStore(root, retention_days=LIMITS).prune(date(2026, 10, 14))
    assert (target / 'fact').exists()


def test_t1066_by_default_nothing_is_deleted(tmp_path):
    ticks = partition(tmp_path, 'ticks', 'X')
    candles = partition(tmp_path, 'bars_1m', 'SYNTHETIC_STOCK')
    assert ParquetStore(tmp_path).prune(date(2026, 10, 14)) == []
    assert ticks.exists() and candles.exists()
