"""T-3536 (review 14 Nov 2026): the tick spool (SpoolWriter.append_many) wrote with no free-space check, while the raw
capture spool stops below its own floor (min_free_mb). Now a batch is refused below the engine's disk floor
(data.disk.min_free_mb), counted (refused_disk), never written half and never raised; a refused spill counts as dropped;
the health block turns a recent refusal into DEGRADED SPOOL_DISK_REFUSED. Nothing is deleted: prune_spool still keeps
every day that was never compacted. Fake free-space reader, fixed clock, tmp dirs; no real disk is filled."""
from datetime import date
from pathlib import Path

from collector import config
from collector.collector import Collector
from collector.health import build_health
from collector.spool import SpoolWriter, prune_spool, replay_spool
from collector.tests.fake_ticker import FakeTicker, ist, kite_tick
from collector.tests.test_collector import TOKEN_VALUE, UNI, make_cfg
from collector.tests.test_spool import DAY, ticks


class Disk:
    def __init__(self, free_mb):
        self.free_mb, self.reads = free_mb, 0

    def __call__(self, _path):
        self.reads += 1
        return self.free_mb


def test_below_the_floor_a_batch_is_refused_counted_and_nothing_is_written(tmp_path):
    clock, disk = [1000.0], Disk(100.0)
    w = SpoolWriter(tmp_path, fsync_every_s=0, clock=lambda: clock[0], min_free_mb=500, free_mb=disk)
    tks = ticks(10)
    assert w.append_many(tks[:5]) == 0                       # old code: written whatever the disk
    assert w.refused_disk == 5 and w.appended == 0 and w.refusing() is True
    assert list(replay_spool(tmp_path, DAY)) == [] and not (tmp_path / "spool").exists()
    disk.free_mb = 2000.0
    assert w.append_many(tks[5:6]) == 0 and disk.reads == 1  # the free space is re-read at most every 30 s
    clock[0] += 31
    assert w.append_many(tks[5:]) == 5                       # space came back: writes resume, sequence from 1
    assert [t.volume_cum for t in replay_spool(tmp_path, DAY)] == [t.volume_cum for t in tks[5:]]
    assert w.refused_disk == 6
    clock[0] += 601
    assert w.refusing() is False                             # past the act-now window the count stays as history
    w.close()


def test_without_a_floor_the_writer_never_reads_the_disk(tmp_path):
    disk = Disk(0.0)
    w = SpoolWriter(tmp_path, fsync_every_s=0, free_mb=disk)
    assert w.append_many(ticks(3)) == 3 and disk.reads == 0 and w.refused_disk == 0
    w.close()


def test_a_refused_spill_is_counted_dropped_not_spilled(tmp_path):
    """The spill path (queue over max_queue) writes only to the spool; a refused batch reached neither disk nor bars."""
    spool = SpoolWriter(tmp_path, fsync_every_s=0, min_free_mb=500, free_mb=Disk(10.0))
    c = Collector(make_cfg(), FakeTicker(), spool, UNI, credentials=lambda: ("key", TOKEN_VALUE),
                  in_session=lambda now: True, tape_open=lambda epoch: True, poll_s=0.01, max_queue=4)
    for i in range(3):
        c._on_tick([kite_tick(11, ist(2026, 10, 6, 9, 15, i), 100.0 + i, i)] * 4)
    assert spool.refused_disk == 8 and c.spilled == 0 and c.dropped == 8   # old code: counted spilled, lost silently


def test_a_recent_refusal_degrades_health_and_names_the_count():
    raw = config.load_config().as_dict()
    raw["enabled"] = True
    cfg = config.parse_config(raw)
    common = dict(cfg=cfg, packages={p: "1" for p in ("pyarrow", "polars", "duckdb", "numba")}, universe_error=None,
                  config_error=None, session_open=False, collector=None, signals={}, cpu_guard={"ok": True},
                  warmup={"state": "done"}, clock_skew_s=0, indicator_backend="fixture", store_error=None, gateway={})
    h = build_health(disk={"low": False, "spool_refused_ticks": 42, "spool_refusing": True}, **common)
    assert h["status"] == "DEGRADED" and "SPOOL_DISK_REFUSED: 42 ticks" in h["reason"]
    h = build_health(disk={"low": False, "spool_refused_ticks": 42, "spool_refusing": False}, **common)
    assert "SPOOL_DISK_REFUSED" not in h["reason"] and h["disk"]["spool_refused_ticks"] == 42


def test_a_full_disk_never_deletes_an_uncompacted_day(tmp_path):
    w = SpoolWriter(tmp_path, fsync_every_s=0)
    w.append_many(ticks(3))
    w.close()
    out = prune_spool(tmp_path, date(2026, 12, 1), keep_days=1, max_mb=0.0)
    assert out["removed"] == [] and out["kept_uncompacted"] == [DAY.isoformat()] and out["over_cap"] is True
    assert len(list(replay_spool(tmp_path, DAY))) == 3


def test_the_engine_builds_its_spool_with_the_disk_floor():
    source = (Path(__file__).resolve().parents[1] / "service.py").read_text(encoding="utf-8")
    assert "min_free_mb=self.cfg.data.disk.min_free_mb" in source
