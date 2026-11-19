"""T-3779: the usefulness record per awareness feature (backtest.research.usefulness). Hand-counted fixtures on mocked snapshots;
no store, no clock. The old code had no such record."""
from __future__ import annotations

import pytest

from backtest.research import usefulness as uf


def test_a_side_under_thirty_trades_shows_no_difference():
    got = uf.compare([100.0] * 29, [0.0] * 40)
    assert got["difference"] is None and "not enough data" in got["words"] and got["n_with"] == 29 and got["mean_with"] == 100.0
    assert uf.compare([], [1.0] * 40)["mean_with"] is None


def test_the_difference_and_its_interval_are_welch_on_the_two_means():
    with_ = [100.0 + (i % 2) * 20 for i in range(40)]       # mean 110, sd about 10.13
    without = [0.0 + (i % 2) * 20 for i in range(40)]       # mean 10
    got = uf.compare(with_, without)
    assert got["difference"] == 100.0 and got["words"] == "trades with it did better"
    lo, hi = got["interval"]
    assert lo < 100.0 < hi and lo > 0
    same = uf.compare([1.0, -1.0] * 20, [1.0, -1.0] * 20)
    assert same["difference"] == 0.0 and same["words"] == "interval includes zero: no clear difference"
    worse = uf.compare([-100.0 + (i % 2) * 20 for i in range(40)], without)
    assert worse["words"] == "trades with it did worse"


def test_the_report_counts_seen_opened_followed_and_splits_trades_by_the_features_shown():
    events = ([{"feature": "feed", "session": f"2026-11-{d:02d}", "kind": "seen"} for d in range(2, 12)]
              + [{"feature": "feed", "session": "2026-11-03", "kind": "opened"}, {"feature": "feed", "session": "2026-11-03", "kind": "followed"},
                 {"feature": "feed", "session": "2026-11-03", "kind": "bogus"}])
    trades = ([{"session": "2026-11-03", "net": 50.0, "features": ["feed"]}] * 35 + [{"session": "2026-11-04", "net": -10.0, "features": []}] * 35
              + [{"session": "2026-11-05", "net": None, "features": ["feed"]}])
    got = uf.report(events, trades)
    feed = got["features"]["feed"]
    assert (feed["seen"], feed["opened"], feed["followed"], feed["sessions_seen"]) == (10, 1, 1, 10)
    assert feed["trades"]["n_with"] == 35 and feed["trades"]["n_without"] == 35 and feed["trades"]["difference"] == 60.0   # the net-less trade is out
    assert feed["review_due"] is False
    assert set(got["features"]) == set(uf.FEATURES) and got["features"]["notices"]["seen"] == 0
    assert got["features"]["notices"]["trades"]["n_with"] == 0
    assert got["label"].startswith("RESEARCH / UNCALIBRATED")


def test_a_feature_seen_for_sixty_sessions_and_never_used_is_listed_for_review_not_removed():
    days = [f"S{i:03d}" for i in range(60)]
    events = ([{"feature": "silence card", "session": d, "kind": "seen"} for d in days]
              + [{"feature": "day type", "session": d, "kind": "seen"} for d in days]
              + [{"feature": "day type", "session": days[3], "kind": "opened"}]
              + [{"feature": "notices", "session": d, "kind": "seen"} for d in days[:59]])
    got = uf.report(events, [])
    assert got["review_due"] == ["silence card"]               # day type was opened once; notices has 59 sessions only
    assert set(got["features"]) == set(uf.FEATURES)            # still reported, never dropped
