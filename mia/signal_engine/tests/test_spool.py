import os
from datetime import date, datetime, timedelta, timezone

from signal_engine.bars import BarBuilder, IST
from signal_engine.spool import (ReplayStats, SpoolWriter, mark_compacted, prune_spool, read_ack, replay_spool,
                                 replay_spool_seq, spool_size_mb)
from signal_engine.types import Tick

UTC = timezone.utc
DAY = date(2026, 10, 6)


def ticks(n=40, symbol="X", start=None):
    start = start or datetime(2026, 10, 6, 9, 15, 3, tzinfo=IST)
    out = []
    for i in range(n):
        ts = start + timedelta(seconds=17 * i)
        out.append(Tick(5, symbol, ts.astimezone(UTC), ts.astimezone(UTC) + timedelta(milliseconds=3),
                        100 + (i % 7) * 0.25, 1000 + 13 * i, 5, 99.5 if i == 0 else None))
    return out


def bars_of(tks):
    bb = BarBuilder("X")
    out = []
    for t in tks:
        out += bb.on_tick(t)
    return out, bb


def test_roundtrip_is_exact(tmp_path):
    src = ticks()
    w = SpoolWriter(tmp_path, fsync_every_s=0)
    seq = w.append_many(src)
    w.close()
    assert seq == len(src)
    assert list(replay_spool(tmp_path, DAY)) == src                       # microsecond-exact, incl. None fields


def test_truncated_last_line_is_skipped_and_writer_continues_on_a_fresh_line(tmp_path):
    src = ticks()
    w = SpoolWriter(tmp_path)
    w.append_many(src)
    w.close()
    f = next((tmp_path / "spool" / DAY.isoformat()).glob("ticks-*.ndjson"))
    data = f.read_bytes()
    f.write_bytes(data[:-25])                                             # kill -9 mid-line
    st = ReplayStats()
    got = list(replay_spool(tmp_path, DAY, st))
    assert got == src[:-1] and st.corrupt == 1
    w2 = SpoolWriter(tmp_path)                                            # restart: resumes after the last valid seq
    assert w2.append(src[-1]) == len(src)
    w2.close()
    st2 = ReplayStats()
    assert list(replay_spool(tmp_path, DAY, st2)) == src and st2.corrupt == 1


def test_replay_after_crash_gives_identical_bars_and_no_duplicates(tmp_path):
    src = ticks(200)
    direct, _ = bars_of(src)
    w = SpoolWriter(tmp_path, fsync_every_s=0)
    w.append_many(src[:120])
    w.close()                                                             # crash #1
    w = SpoolWriter(tmp_path)
    w.append_many(src[120:])
    w.close()
    again, _ = bars_of(list(replay_spool(tmp_path, DAY)))
    assert again == direct
    assert len({b.ts_open for b in again}) == len(again)                  # no duplicate minutes


def test_duplicate_or_rewound_sequences_are_dropped(tmp_path):
    src = ticks(10)
    w = SpoolWriter(tmp_path, fsync_every_s=0)
    w.append_many(src)
    w.close()
    f = next((tmp_path / "spool" / DAY.isoformat()).glob("ticks-*.ndjson"))
    f.write_bytes(f.read_bytes() * 2)                                     # whole file appended twice
    st = ReplayStats()
    assert list(replay_spool(tmp_path, DAY, st)) == src
    assert st.duplicates == 10


def test_ack_and_unacked_tail(tmp_path):
    w = SpoolWriter(tmp_path)
    src = ticks(10)
    w.ack(w.append_many(src[:6]))
    w.append_many(src[6:])                                                # written, never acked (crash window)
    w.close()
    assert read_ack(tmp_path, DAY) == 6
    tail = [t for _s, t in replay_spool_seq(tmp_path, DAY, after_seq=read_ack(tmp_path, DAY))]
    assert tail == src[6:]


def test_fsync_policy(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(os, "fsync", lambda fd: calls.append(fd))
    now = [100.0]
    w = SpoolWriter(tmp_path, fsync_every_s=1.0, clock=lambda: now[0])
    w.append(ticks(1)[0])
    assert calls == []                                                    # inside the 1 s window
    now[0] = 101.5
    w.append(ticks(2)[1])
    assert len(calls) == 1
    w0 = SpoolWriter(tmp_path / "b", fsync_every_s=0, clock=lambda: now[0])
    w0.append(ticks(1)[0]); w0.append(ticks(2)[1])
    assert len(calls) == 3                                                # every append
    w.close(); w0.close()


def test_prune_age_and_size_caps_never_delete_uncompacted_days(tmp_path):
    for d in ("2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06"):
        p = tmp_path / "spool" / d
        p.mkdir(parents=True)
        (p / "ticks-09.ndjson").write_bytes(b"x" * 2048)
    mark_compacted(tmp_path, date(2026, 10, 1))
    r = prune_spool(tmp_path, today=date(2026, 10, 6), keep_days=3)
    assert r["removed"] == ["2026-10-01"] and r["kept_uncompacted"] == ["2026-10-02"]
    mark_compacted(tmp_path, date(2026, 10, 5))
    r = prune_spool(tmp_path, today=date(2026, 10, 6), keep_days=3, max_mb=spool_size_mb(tmp_path) / 4)
    assert "2026-10-05" in r["removed"] and (tmp_path / "spool" / "2026-10-06").exists()
    assert (tmp_path / "spool" / "2026-10-02").exists() and r["over_cap"] is True
