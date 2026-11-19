"""T-3779: the stored usefulness record per awareness feature (backtest.research.usefulness_store). Real files under a tmp
folder, no clock (the day is passed in), no network. The old code had a pure report and nothing to read or leave behind."""
from __future__ import annotations

import json

import pytest

from backtest.research import usefulness, usefulness_store as store


def test_a_repeated_event_counts_once_and_a_trade_is_counted_by_its_latest_line(tmp_path):
    for _ in range(3):   # a retried write, a second page refresh
        store.record_event("feed", "2026-11-03", "seen", "2026-11-03T09:20:00+05:30", subject="NIFTY", base=tmp_path)
    store.record_event("feed", "2026-11-03", "seen", "2026-11-03T09:25:00+05:30", subject="BANKNIFTY", base=tmp_path)
    store.record_event("feed", "2026-11-03", "followed", "2026-11-03T09:30:00+05:30", subject="NIFTY", base=tmp_path)
    store.record_trade("t1", "2026-11-03", None, ["feed"], "2026-11-03T10:00:00+05:30", base=tmp_path)
    store.record_trade("t1", "2026-11-03", 120.5, ["feed"], "2026-11-03T15:30:00+05:30", base=tmp_path)   # graded later
    assert [e["kind"] for e in store.events(tmp_path)] == ["seen", "seen", "followed"]
    assert store.trades(tmp_path) == [{"session": "2026-11-03", "net": 120.5, "features": ["feed"]}]


def test_unknown_features_and_kinds_are_refused_not_stored(tmp_path):
    with pytest.raises(ValueError, match="unknown awareness feature"):
        store.record_event("tips", "2026-11-03", "seen", "x", base=tmp_path)
    with pytest.raises(ValueError, match="unknown event kind"):
        store.record_event("feed", "2026-11-03", "liked", "x", base=tmp_path)
    with pytest.raises(ValueError, match="unknown awareness feature"):
        store.record_trade("t1", "2026-11-03", 1.0, ["feed", "tips"], "x", base=tmp_path)
    assert store.events(tmp_path) == [] and store.trades(tmp_path) == []


def test_a_half_written_last_line_is_skipped_not_raised(tmp_path):
    store.record_event("notices", "2026-11-03", "seen", "x", subject="a", base=tmp_path)
    with open(tmp_path / "events.jsonl", "a", encoding="utf-8") as handle:
        handle.write('{"feature": "notices", "sess')   # a crash mid-append
    assert len(store.events(tmp_path)) == 1


def test_the_weekly_record_reports_the_stored_facts_and_is_written_once_per_day(tmp_path):
    for day in range(2, 12):
        store.record_event("feed", f"2026-11-{day:02d}", "seen", "x", base=tmp_path)
    for n in range(35):
        store.record_trade(f"w{n}", "2026-11-03", 50.0, ["feed"], "x", base=tmp_path)
        store.record_trade(f"o{n}", "2026-11-04", -10.0, [], "x", base=tmp_path)
    first = store.weekly_record("2026-11-14", tmp_path)
    feed = first["features"]["feed"]
    assert first["as_of"] == "2026-11-14" and first["label"] == usefulness.LABEL
    assert (feed["seen"], feed["sessions_seen"]) == (10, 10)
    assert feed["trades"]["n_with"] == 35 and feed["trades"]["n_without"] == 35 and feed["trades"]["difference"] == 60.0
    assert set(first["features"]) == set(usefulness.FEATURES)
    # more is stored the same day: the day's record stays what it was when it was made
    store.record_trade("late", "2026-11-05", 999.0, ["feed"], "x", base=tmp_path)
    assert store.weekly_record("2026-11-14", tmp_path) == first
    assert json.loads((tmp_path / "reports" / "2026-11-14.json").read_text(encoding="utf-8")) == first
    nxt = store.weekly_record("2026-11-21", tmp_path)
    assert nxt["features"]["feed"]["trades"]["n_with"] == 36
    assert [r["as_of"] for r in store.history(tmp_path)] == ["2026-11-14", "2026-11-21"]


def test_a_feature_seen_for_sixty_sessions_with_no_use_is_listed_for_review_never_removed(tmp_path):
    for n in range(60):
        store.record_event("silence card", f"s{n:03d}", "seen", "x", base=tmp_path)
    record = store.weekly_record("2026-12-01", tmp_path)
    assert record["review_due"] == ["silence card"] and "silence card" in record["features"]


def test_an_empty_store_reports_zeros_never_a_result(tmp_path):
    record = store.weekly_record("2026-11-14", tmp_path / "none")
    assert record["review_due"] == [] and all(r["seen"] == 0 and r["trades"]["difference"] is None
                                              for r in record["features"].values())


def test_the_default_location_follows_the_environment_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("MM_USEFULNESS_DIR", str(tmp_path / "u"))
    assert store.root() == tmp_path / "u"
    monkeypatch.delenv("MM_USEFULNESS_DIR")
    assert store.root().parts[-3:] == ("local-data", "research", "usefulness")
