"""T-1548: one shared Kite historical days-per-request cap (core/config/kite_limits.yaml history_max_days, UNVALIDATED:
Kite documents no cap, https://kite.trade/docs/connect/v3/historical/). The live-chart pager and fetch_history read
it; every other fetcher's chunk size stays at or below it."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from shared.contracts import kite_history

CONFIG = Path(kite_history.__file__).resolve().parents[2] / "config"


def test_the_cap_lists_every_kite_interval_once():
    assert kite_history.HISTORY_MAX_DAYS == {"minute": 60, "3minute": 100, "5minute": 100, "10minute": 100,
                                             "15minute": 100, "30minute": 100, "60minute": 400, "day": 2000}


def test_fetch_history_reads_the_shared_cap():
    from backtest.tools import fetch_history
    assert fetch_history.MAX_DAYS is kite_history.HISTORY_MAX_DAYS


def test_every_other_fetcher_chunk_stays_within_the_cap():
    from backtest.tools import fetch_minute_history, vix_history
    cap = kite_history.HISTORY_MAX_DAYS
    assert fetch_minute_history.CHUNK_DAYS <= cap["minute"]
    assert all(days <= cap[interval] for interval, days in vix_history.CHUNK_DAYS.items())
    fetch = yaml.safe_load((CONFIG / "backtest.yaml").read_text(encoding="utf-8"))["fetch"]
    for interval, spec in fetch["intervals"].items():
        assert spec["chunk_days"] <= cap[interval], interval
    assert fetch["options"]["chunk_days"] <= cap[fetch["options"]["interval"]]
    assert fetch["futures_continuous"]["chunk_days"] <= cap["day"]   # T-3393: continuous futures are day candles


@pytest.mark.parametrize("block", [None, {"minute": 60}, {**kite_history.HISTORY_MAX_DAYS, "day": 0},
                                   {**kite_history.HISTORY_MAX_DAYS, "day": 20.5}])
def test_a_missing_or_malformed_cap_is_an_error(tmp_path, block):
    data = yaml.safe_load((CONFIG / "kite_limits.yaml").read_text(encoding="utf-8"))
    data.pop("history_max_days")
    if block is not None:
        data["history_max_days"] = block
    path = tmp_path / "kite_limits.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ValueError):
        kite_history.load_history_max_days(path)
