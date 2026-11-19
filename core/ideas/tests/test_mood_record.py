"""T-3747: the mood's measured record: stored fixed-time reads, their outcomes, the base-rate sentence, the class
effects floor, the recorder's read points and the rebuilt history from archived chains (fixed clock, fixture data)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import shared.session

from ideas import clock as clk
from ideas.clock import IST
from ideas.mood import config as mood_config
from ideas.mood import history_job as hj
from ideas.mood import record as rec
from ideas.mood import recorder

CFG = mood_config.load()
DAY = "2026-11-16"   # a Monday, a verified trading day


def mood(label="Bearish", reading=-1):
    return {"label": label, "score": -0.5, "confidence": "3 of 5 parts",
            "parts": [{"key": "positioning", "reading": reading, "status": "OK", "reason": "x"}]}


def test_outcomes_are_the_close_and_the_next_hour_moves(tmp_path):
    store = rec.MoodStore(tmp_path / "m.sqlite3")
    store.put_read(day=DAY, point="09:30", symbol="NIFTY", basis=rec.LIVE, read_at="t", mood=mood(), spot=100.0)
    store.put_read(day=DAY, point="09:30", symbol="NIFTY", basis=rec.LIVE, read_at="t2", mood=mood("Bullish"), spot=1.0)
    assert store.has_read(DAY, "09:30", "NIFTY")
    assert store.set_close(DAY, "NIFTY", 102.0) == 1
    assert store.set_next_hour(DAY, "NIFTY", "2026-11-17", 100.98) == 1
    row = store.reads("NIFTY")[0]
    assert row["label"] == "Bearish"            # the first read of a moment is kept, never overwritten
    assert row["close_move_pct"] == 2.0 and row["next_hour_move_pct"] == -1.0
    assert row["parts"] == {"positioning": -1}


def reads(n, up, label="Bearish", point="10:15", basis=rec.LIVE):
    return [{"day": f"d{i}", "point": point, "label": label, "basis": basis, "close_move_pct": 1.0 if i < up else -1.0,
             "next_hour_move_pct": None, "parts": {"positioning": -1}} for i in range(n)]


def test_base_rate_sentence_and_its_floor():
    low = rec.base_rate(reads(12, 5), symbol="NIFTY", label="Bearish", point="10:15", min_sessions=40)
    assert not low["measured"] and low["text"].startswith("Not measured yet: 12 of the 40 sessions needed")
    full = rec.base_rate(reads(40, 13), symbol="NIFTY", label="Bearish", point="10:15", min_sessions=40)
    assert full["measured"] and full["text"] == "When the mood read Bearish at 10:15, NIFTY closed higher on 13 of 40 sessions."
    other = rec.base_rate(reads(40, 13), symbol="NIFTY", label="Bullish", point="10:15", min_sessions=40)
    assert other["sessions"] == 0 and other["text"].startswith("Not measured yet: no stored session")


def test_an_index_is_named_the_way_a_trader_says_it_never_by_its_exchange_root():
    """T-4220 (live 19 Nov 2026: 'So far NIFTYNXT50 closed higher on 0 of 2 ...' on the mood card)."""
    base = rec.base_rate(reads(2, 0, label="Neutral"), symbol="NIFTYNXT50", label="Neutral", point="10:15", min_sessions=40)
    assert base["text"] == ("Not measured yet: 2 of the 40 sessions needed (so far NIFTY Next 50 closed higher on 0 of 2 "
                            "after a Neutral read at 10:15).")
    part = rec.part_rate(reads(2, 0), symbol="MIDCPNIFTY", key="positioning", reading=-1, point="10:15", min_sessions=40,
                         name="News flow")
    assert "So far Midcap NIFTY closed higher on 0 of 2 when News flow read bearish at 10:15." in part["text"]
    assert "NIFTYNXT50" not in base["text"] and "MIDCPNIFTY" not in part["text"]


def test_part_record_and_live_wins_over_rebuilt():
    merged = rec.merge_reads(reads(3, 3), reads(5, 0, basis=rec.REBUILT))
    assert len(merged) == 5 and sum(1 for r in merged if r["basis"] == rec.LIVE) == 3
    pr = rec.part_rate(merged, symbol="NIFTY", key="positioning", reading=-2, point="10:15", min_sessions=4,
                       name="Option positioning")
    assert pr["sessions"] == 5 and pr["closed_higher"] == 3 and pr["measured"]
    assert pr["text"] == "When Option positioning read bearish at 10:15, NIFTY closed higher on 3 of 5 sessions."


def test_class_effects_say_not_enough_data_below_the_floor():
    moves = [{"event_class": "RESULTS", "same_day": 1.0, "next_day": -0.5}] * 3 + \
            [{"event_class": "ORDER_WIN", "same_day": v, "next_day": None} for v in (1.0, 2.0, -1.0)]
    out = rec.class_effects(moves, min_events=3)
    assert out["ORDER_WIN"]["median_same_day_pct"] == 1.0 and out["ORDER_WIN"]["same_day_up"] == 2
    assert rec.class_effects(moves, min_events=4)["RESULTS"] == {"status": "NOT_ENOUGH_DATA", "events": 3, "min_events": 4}


def test_read_points_come_from_the_session_schedule():
    pts = mood_config.read_points(CFG, datetime(2026, 11, 16).date())
    labels = [label for label, _ in pts]
    assert labels[:2] == ["09:30", "10:15"] and "15:00" in labels    # CM_CAS.open+15m / +60m on a 09:15 open


class FakeService:
    def __init__(self, store):
        self.cfg, self.store = CFG, store
        self.asked = []
        self.inputs = SimpleNamespace(daily_closes=lambda key: [("2026-11-13", 99.0), (DAY, 101.0), ("2026-11-17", 100.0)])

    async def index_mood(self, root):
        self.asked.append(root)
        return {**mood(), "spot": 100.0, "market_closed": False}

    async def _indices(self):
        return {"indices": [{"symbol": "NIFTY", "last": 99.0}]}


def run(coro):
    return asyncio.run(coro)


def test_recorder_stores_at_the_point_within_its_grace_only(tmp_path):
    svc = FakeService(rec.MoodStore(tmp_path / "m.sqlite3"))
    at = datetime(2026, 11, 16, 10, 20, tzinfo=IST)
    with clk.use(clk.ManualClock(at)):
        stored = run(recorder.store_reads(svc, at, shared.session.load()))
    assert "NIFTY@10:15" in stored
    assert svc.store.has_read(DAY, "10:15", "NIFTY") and not svc.store.has_read(DAY, "09:30", "NIFTY")
    late = datetime(2026, 11, 16, 10, 50, tzinfo=IST)   # 35 min after 10:15, past the 20 min grace: no back-dating
    svc2 = FakeService(rec.MoodStore(tmp_path / "n.sqlite3"))
    assert run(recorder.store_reads(svc2, late, shared.session.load())) == []


def test_recorder_fills_the_close_from_stored_day_bars_after_settle(tmp_path):
    svc = FakeService(rec.MoodStore(tmp_path / "m.sqlite3"))
    svc.store.put_read(day=DAY, point="10:15", symbol="NIFTY", basis=rec.LIVE, read_at="t", mood=mood(), spot=100.0)
    assert recorder.fill_closes(svc, datetime(2026, 11, 16, 14, 0, tzinfo=IST)) == 0     # before the close settles
    assert recorder.fill_closes(svc, datetime(2026, 11, 16, 20, 0, tzinfo=IST)) == 0     # the close settles next day
    assert recorder.fill_closes(svc, datetime(2026, 11, 17, 10, 0, tzinfo=IST)) == 1
    assert svc.store.reads("NIFTY")[0]["close_move_pct"] == 1.0


def test_news_event_moves_from_day_closes():
    closes = {"2026-11-13": 100.0, DAY: 102.0, "2026-11-17": 101.0}
    same, after = recorder.news_moves(closes, DAY)
    assert same == 2.0 and after == round((101 / 102 - 1) * 100, 3)
    assert recorder.news_moves({DAY: 1.0}, DAY) == (None, None)


def head(i, at, spot, expiry="2026-11-17", sym="NIFTY", pcr=1.4):
    # the production archive line (market_data.archive._export_snapshots): the store's id is written as snapshot_id
    return {"snapshot_id": i, "captured_at": f"{DAY}T{at}:00+05:30", "quote_time": None, "symbol": sym,
            "expiry": expiry, "source": "KITE_LIVE", "spot": spot, "atm": 100, "pcr": pcr, "pcr_atm_5": None,
            "max_pain": 100, "total_ce_oi": None, "total_pe_oi": None}


def row(sid, k, side, oi, chg, ltp, iv=18.0):
    return {"snapshot_id": sid, "strike": k, "side": side, "ltp": ltp, "oi": oi, "oi_change": chg, "volume": 10, "iv": iv}


def test_history_rebuild_picks_the_nearest_expiry_at_or_before_each_point():
    heads = [head(1, "09:29", 100.0), head(2, "09:29", 100.0, expiry="2026-11-24"), head(3, "15:29", 103.0)]
    picks = hj.pick_snapshots(heads, ["09:30", "15:00"])
    assert picks["NIFTY"]["points"]["09:30"]["snapshot_id"] == 1
    assert "15:00" not in picks["NIFTY"]["points"]     # review C2: a 09:29 chain is never the 15:00 read (recorder gap)
    assert picks["NIFTY"]["last"]["snapshot_id"] == 3
    rows = {1: [row(1, k, s, 100, 50 if s == "PE" else 5, 10.0) for k in (95, 100, 105) for s in ("CE", "PE")]}
    prev = {("NIFTY", "2026-11-17"): {(float(k), s): 12.0 for k in (95, 100, 105) for s in ("CE", "PE")}}
    built = hj.rebuild_day(DAY, heads, rows, prev, CFG, ["09:30"])
    b = built[0]
    pos = b["mood"]["parts"][0]
    assert b["spot"] == 100.0 and b["close_spot"] == 103.0
    assert pos["facts"]["votes"]["pcr"] == 1               # PCR 1.4: put-heavy (the one band)
    assert pos["facts"]["buildup"]["pe"] == "Short build-up"   # premium 12 -> 10 with OI added
    assert b["mood"]["label"] == "Not enough data"         # one part only: it feeds the part's record, not the label's


def write_archive(root, day, heads, rows):
    """One day's folder as market_data.archive writes it: gzip JSON lines and a manifest with size + sha256."""
    import gzip
    import json

    from file_integrity import sha256_file
    folder = root / day
    folder.mkdir(parents=True)
    files = {}
    for table, records in (("chain_snapshots", heads), ("chain_rows", rows), ("index_snapshots", [])):
        path = folder / f"{table}.jsonl.gz"
        with open(path, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
            for r in records:
                gz.write(json.dumps(r, sort_keys=True).encode("utf-8") + b"\n")
        files[table] = {"file": path.name, "rows": len(records), "sha256": sha256_file(path), "bytes": path.stat().st_size}
    (folder / "manifest.json").write_text(json.dumps({"date": day, "files": files}), encoding="utf-8")


def test_17nov_a_real_archive_day_is_rebuilt_from_its_snapshot_ids(tmp_path):
    # 17 Nov first live run: KeyError 'id' (the archive keeps the store's id as snapshot_id; the old fake said id)
    root = tmp_path / "archive"
    heads = [head(11, "09:29", 100.0), head(12, "09:29", 100.0, expiry="2026-11-24"), head(13, "15:29", 103.0)]
    rows = [{**row(sid, k, s, 100, 5, 10.0), "symbol": "NIFTY", "captured_at": f"{DAY}T09:29:00+05:30"}
            for sid in (11, 12) for k in (95, 100, 105) for s in ("CE", "PE")]
    write_archive(root, DAY, heads, rows)
    store = rec.MoodStore(tmp_path / "h.sqlite3")
    with open(tmp_path / "log.txt", "w") as log:
        summary = hj.run(20, CFG, archive_root=root, store=store, out=log)
    assert summary["skipped"] == [] and summary["rebuilt_days"] == [DAY] and summary["reads"] == 1
    got = store.reads("NIFTY")
    assert [(r["day"], r["point"], r["basis"]) for r in got] == [(DAY, "09:30", rec.REBUILT)]
    assert got[0]["close_move_pct"] == 3.0                  # 100 at 09:29 -> 103 at the session's last snapshot
    assert got[0]["parts"]["positioning"] is not None      # snapshot 11's chain rows were found and read


def test_archived_days_lists_dated_folders_only(tmp_path):
    for name in ("2026-11-13", "2026-11-16", "notes"):
        (tmp_path / name).mkdir()
    assert hj.archived_days(tmp_path) == ["2026-11-13", "2026-11-16"]
    assert hj.archived_days(tmp_path / "missing") == []


# ── review 17 Nov, group A ──────────────────────────────────────────────────────────────────────────────────────────

def test_a1_outcomes_are_filled_off_market_only_and_rows_are_given_up(tmp_path):
    svc = FakeService(rec.MoodStore(tmp_path / "m.sqlite3"))
    asked = []
    svc.inputs = SimpleNamespace(daily_closes=lambda key: asked.append(key) or [(DAY, 101.0)])
    svc.store.put_read(day=DAY, point="10:15", symbol="NIFTY", basis=rec.LIVE, read_at="t", mood=mood(), spot=100.0)
    svc.store.put_read(day="2026-10-01", point="10:15", symbol="NIFTY", basis=rec.LIVE, read_at="t", mood=mood(), spot=100.0)
    in_session = datetime(2026, 11, 17, 11, 0, tzinfo=IST)
    out = run(recorder.record_once(svc, in_session, shared.session.load()))
    assert out["closes"] == 0 and asked == []          # no day-bar read in session
    night = datetime(2026, 11, 17, 20, 0, tzinfo=IST)
    run(recorder.record_once(svc, night, shared.session.load()))
    assert svc.store.reads("NIFTY")[0]["close_move_pct"] == 1.0 or any(r["close_move_pct"] == 1.0 for r in svc.store.reads("NIFTY"))
    old = [r for r in svc.store.reads("NIFTY") if r["day"] == "2026-10-01"][0]
    assert old["close_move_pct"] is None               # older than give_up_sessions: never read again
    assert all(r["day"] != "2026-10-01" for r in svc.store.open_outcomes("close", recorder.give_up_day(svc, night)))


def test_a4_an_unreadable_config_is_one_line_and_no_restart_loop(caplog):
    from ideas.mood import config as mood_config
    waits = []

    async def sleep(s):
        waits.append(s)
        if len(waits) == 3:
            raise asyncio.CancelledError

    def factory():
        raise mood_config.MoodConfigError("mood config lacks weights")
    try:
        run(recorder.worker(factory, sleep=sleep))
    except asyncio.CancelledError:
        pass
    assert waits == [recorder.CONFIG_RETRY_SECONDS] * 3
    assert sum("Market mood is off" in r.getMessage() for r in caplog.records) == 1

def test_c2_a_day_without_an_archive_is_recorded_skipped_and_not_retried(tmp_path):
    root = tmp_path / "archive"
    (root / "2026-11-13").mkdir(parents=True)          # a dated folder with no verified archive
    store = rec.MoodStore(tmp_path / "h.sqlite3")
    first = hj.run(20, CFG, archive_root=root, store=store, out=open(tmp_path / "log.txt", "w"))
    assert len(first["skipped"]) == 1
    again = hj.run(20, CFG, archive_root=root, store=store, out=open(tmp_path / "log2.txt", "w"))
    assert again["skipped"] == [] and again["rebuilt_days"] == []

def test_review2_a_skipped_day_is_retried_once_its_archive_exists(tmp_path, monkeypatch):
    from shared.contracts import snapshot_archive as sa
    root = tmp_path / "archive"
    (root / "2026-11-13").mkdir(parents=True)
    store = rec.MoodStore(tmp_path / "h.sqlite3")
    assert len(hj.run(20, CFG, archive_root=root, store=store, out=open(tmp_path / "a.txt", "w"))["skipped"]) == 1
    monkeypatch.setattr(sa, "read_manifest", lambda day, r=None: {"tables": {}})    # the archive arrived
    again = hj.run(20, CFG, archive_root=root, store=store, out=open(tmp_path / "b.txt", "w"))
    assert len(again["skipped"]) == 1 and "2026-11-13" in again["skipped"][0]       # tried again (still unreadable here)

def test_t3834_the_base_rate_reads_old_rows_by_their_raw_score():
    from ideas.mood import compose as comp
    from ideas.mood import config as mood_config
    cfg = mood_config.load()
    rows = [{**r, "label": "Strongly bullish", "score": 1.0} for r in reads(3, 2, label="Strongly bullish")]
    by_word = rec.base_rate(rows, symbol="NIFTY", label="Bullish", point="10:15", min_sessions=40,
                            word_of=lambda r: comp.word_for(r.get("score"), r.get("label"), cfg))
    assert by_word["sessions"] == 3 and by_word["closed_higher"] == 2
    assert rec.base_rate(rows, symbol="NIFTY", label="Bullish", point="10:15", min_sessions=40)["sessions"] == 0
