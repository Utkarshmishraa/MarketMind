"""T-4238: a recorded day through the WHOLE chain (parse -> trade book -> store -> evidence -> after the day -> report), and the live
path with a quote. Synthetic posts, fake reads, fixed clock, a store in tmp_path."""
from datetime import timedelta

import pytest
from tests import channel_synth as s
from tests.channel_synth import clock  # noqa: F401 (fixture)

from aiad.channel_watch import base_rates, store
from aiad.channel_watch.source import RecordedSource
from aiad.channel_watch.watcher import Watcher, replay_day, run_source


@pytest.fixture
def rates(clock):
    trades, context = s.audit_trades(120)
    return base_rates.build_table(trades, context, clock, "synthetic audit")


@pytest.fixture
def replayed(clock, rates, tmp_path):
    db = tmp_path / "w.sqlite3"
    report = replay_day(RecordedSource(s.day_posts()), s.FakeReaders(clock), clock, s.DAY, db=db, table=rates)
    conn = store.connect(db)
    try:
        yield report, {t["trade_id"]: t for t in store.trades_of(conn, "2026-11-19")}, conn
    finally:
        conn.close()


def test_a_replayed_day_keeps_every_post_with_its_kind_and_one_record_per_trade_life(replayed):
    report, trades, conn = replayed
    kinds = store.post_counts(conn, "2026-11-19")
    assert kinds == {"watchlist": 1, "idea": 3, "update": 3, "other": 1, "unknown": 1}
    assert set(trades) == {"C20261119-101", "C20261119-104", "C20261119-108"}
    index = trades["C20261119-101"]
    assert index["outcome"] == "book profit" and index["closed"] and index["close_price"] == 204.4 and index["watch_time"].startswith("2026-11-19T09:30")
    stock = trades["C20261119-104"]
    assert stock["outcome"] == "exit alert (no price)" and not stock["closed"]
    raw = conn.execute("SELECT text, kind, flags FROM posts WHERE post_id = '107'").fetchone()
    assert raw[0] == s.GIBBERISH and raw[1] == "unknown" and "kept raw" in raw[2]       # unknown: kept raw, flagged, never guessed


def test_the_evidence_at_the_post_maps_the_contract_reads_the_price_names_our_family_and_shows_both_records(replayed):
    _, trades, _ = replayed
    e = trades["C20261119-101"]["evidence"]
    assert e["label"] == "AI" and e["mode"] == "replay" and any("replay" in n for n in e["notes"])
    assert e["contract"]["tradingsymbol"] == "NIFTY26NOV23200CE" and e["contract"]["expiry"] == "2026-11-25"
    assert e["takeable"]["verdict"] == "TAKEABLE" and e["takeable"]["price"] == 184        # the recorded bar at the post minute, not a live quote
    assert [f["family"] for f in e["our_families"]] == ["INDEX_BREAKOUT"] and e["our_families"][0]["record"]["trades"] == 1000
    assert e["bucket"] == {"kind": "index", "side": "CE", "time": "first 30 min", "dte": "2-4 sessions", "rr": "under 1", "trend": "aligned"}
    assert e["channel_record"]["shown"]["level"] == "instrument and side"      # nobody in the synthetic audit traded this bucket
    win = e["win_chance"]
    assert win["label"] == "UNCALIBRATED" and win["decision_support_only"] is True
    assert win["channel"]["ended_up"]["n"] > 0 and win["ours"][0]["t1_rate"] == 0.3
    assert "not added together" in win["words"]


def test_a_trigger_idea_and_an_idea_with_a_worse_entry_are_told_apart(replayed):
    _, trades, _ = replayed
    stock = trades["C20261119-104"]["evidence"]["takeable"]
    assert stock["verdict"] == "ABOVE_ENTRY" and stock["above_entry_pct"] == 4.84      # the bar opened at 26 against their 24.8
    trigger = trades["C20261119-108"]["evidence"]
    assert trigger["takeable"]["verdict"] == "TRIGGER" and trigger["contract"]["state"] == "OK"


def test_after_the_day_our_bars_say_what_happened_after_their_entry(replayed):
    _, trades, _ = replayed
    index = trades["C20261119-101"]["after_day"]
    assert index["first_event"] == "target_first" and index["at_their_exit"]["close"] == 204.4 and index["label"] == "AI"
    stock = trades["C20261119-104"]["after_day"]
    assert stock["first_event"] == "stop_first" and stock["worst"]["price"] < 18
    assert trades["C20261119-108"]["after_day"]["state"] == "NOT_JUDGED"                # a trigger on the underlying


def test_the_day_report_row_counts_the_day_and_says_it_is_measured_on_n(replayed):
    report, _, conn = replayed
    assert store.report_of(conn, "2026-11-19") == report
    assert report["measured_on"] == 3 and report["label"] == "AI"
    assert report["posts"]["total"] == 9 and report["posts"]["unknown"] == 1 and report["posts"]["unknown_share"] == 0.1111
    assert report["ideas"] == {"total": 3, "index": 2, "mapped": 3}
    assert report["takeable"]["takeable_at_post"] == 1 and report["takeable"]["by_verdict"] == {"TAKEABLE": 1, "ABOVE_ENTRY": 1, "TRIGGER": 1}
    assert report["our_families_near"] == 1
    assert report["channel_outcomes"] == {"book profit": 1, "exit alert (no price)": 1, "no closing post": 1}
    assert report["channel_result"] == {"priced": 1, "ended_up": 1, "target_reached": 1}
    assert report["our_bars"]["judged"] == 2 and report["our_bars"]["target_first"] == 1 and report["our_bars"]["stop_first"] == 1
    assert report["words"] == "Measured on 3 ideas of one day: a count, not a rate worth acting on."


def test_replaying_again_changes_nothing_and_a_post_delivered_twice_is_kept_once(clock, rates, tmp_path):
    db = tmp_path / "w.sqlite3"
    first = replay_day(RecordedSource(s.day_posts()), s.FakeReaders(clock), clock, s.DAY, db=db, table=rates)
    again = replay_day(RecordedSource(s.day_posts()), s.FakeReaders(clock), clock, s.DAY, db=db, table=rates)
    assert first == again
    conn = store.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 9 and conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 3


def test_the_live_path_reads_the_quote_and_labels_a_stale_one(clock, rates, tmp_path):
    now = s.at(9, 36, 30)
    fresh = {"timestamp": (now - timedelta(seconds=4)).isoformat(), "leg": {"lastPrice": 185.0, "askPrice": 185.5}}
    readers = s.FakeReaders(clock, quote=fresh)
    w = Watcher(readers, clock, db=tmp_path / "live.sqlite3", now=lambda: now, table=rates)
    assert run_source(RecordedSource(s.day_posts()[:2]), w, lambda: False) == 2
    conn = store.connect(tmp_path / "live.sqlite3")
    e = store.trades_of(conn, "2026-11-19")[0]["evidence"]
    assert e["mode"] == "live" and e["takeable"]["verdict"] == "TAKEABLE" and e["takeable"]["price"] == 185.5 and "option_quote" in readers.calls
    readers.quote = {"timestamp": (now - timedelta(minutes=20)).isoformat(), "leg": {"lastPrice": 185.0}}
    w2 = Watcher(readers, clock, db=tmp_path / "stale.sqlite3", now=lambda: now, table=rates)
    w2.handle(s.day_posts()[1])
    stale = store.trades_of(store.connect(tmp_path / "stale.sqlite3"), "2026-11-19")[0]["evidence"]["takeable"]
    assert stale["verdict"] == "STALE" and "not live" in stale["words"]


def test_a_failed_read_is_said_in_the_evidence_and_never_filled_with_a_guess(clock, rates, tmp_path):
    now = s.at(9, 36, 30)
    readers = s.FakeReaders(clock, fail={"option_quote", "ideas_of", "family_record", "underlying_bars"})
    w = Watcher(readers, clock, db=tmp_path / "f.sqlite3", now=lambda: now, table=rates)
    w.handle(s.day_posts()[1])
    e = store.trades_of(store.connect(tmp_path / "f.sqlite3"), "2026-11-19")[0]["evidence"]
    assert e["takeable"]["verdict"] == "NO_QUOTE" and "price" not in e["takeable"]
    assert e["our_families"] is None and e["bucket"]["trend"] == "unknown"
    notes = " ".join(e["notes"])
    assert "quote not read" in notes and "our ideas not read" in notes and "underlying trend not read" in notes
    down = s.FakeReaders(clock, fail={"instruments"})
    Watcher(down, clock, db=tmp_path / "g.sqlite3", now=lambda: now, table=rates).handle(s.day_posts()[1])
    assert store.trades_of(store.connect(tmp_path / "g.sqlite3"), "2026-11-19")[0]["evidence"]["contract"]["state"] == "UNMAPPED"


def test_open_trades_are_reloaded_when_the_watcher_restarts_so_a_later_update_still_links(clock, rates, tmp_path):
    db, now = tmp_path / "r.sqlite3", s.at(9, 40)
    Watcher(s.FakeReaders(clock), clock, db=db, now=lambda: now, table=rates).handle(s.day_posts()[1])
    again = Watcher(s.FakeReaders(clock), clock, db=db, now=lambda: now, table=rates)         # a restart
    assert again.handle(s.day_posts()[2])["trade_id"] == "C20261119-101"
    assert store.trades_of(store.connect(db), "2026-11-19")[0]["target_hits"][0]["price"] == 208.8
